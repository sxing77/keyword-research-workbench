"""Offline HTML/CSV/Markdown exports. External strings are never HTML code."""

import csv
import html
import io
import json

from .evidence import DIMENSIONS, NAMES, audit, decision
from .paid import accounting
from .storage import WorkflowError


def csv_cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def csv_report(data):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["id", "keyword", "groups", "intent", "source", "relevant", "monthly_volume", "cpc_usd", "note"])
    for row in data["keywords"]:
        values = [row["id"], row["keyword"], ",".join(row["group_ids"]), row["intent"],
                  "google_suggest" if row["observed"] else "research_hypothesis", row["relevant"],
                  row.get("monthly_volume_range") or row["monthly_volume"], row["cpc_usd"], row["review_note"]]
        writer.writerow([csv_cell(v) for v in values])
    return buf.getvalue()


def markdown_report(data):
    lines = ["# Keyword Research Workbench", "", "提示词：" + data["prompt"], "",
             "阶段：" + data["phase"], "", "## 精选需求组", ""]
    for group in data["groups"]:
        if group["recommended"]:
            lines.append(f"- {group['id']} · {group['label']} · 词根 `{group['seed']}` · 观察到 {group['observed_count']} 个关联联想词")
    if not data["selection"]:
        defaults = ", ".join(data["default_validation_group_ids"])
        lines += ["", "第一轮到此停止。请选组、补充或排除需求；仅回复“继续”时验证：" + defaults,
                  "", "完整词池见同目录 HTML / CSV。联想、研究者假设和偏题词均保留并标注。"]
    else:
        lines += ["", "第二轮用户消息：" + data["selection"]["user_message"], "", "## 验证结论", ""]
        mapping = {a["group_id"]: a for a in data["assessments"]}
        for gid in data["selection"]["group_ids"]:
            group = next(g for g in data["groups"] if g["id"] == gid)
            a = mapping.get(gid)
            lines += [f"### {gid} · {group['label']}：{decision(a)}", ""]
            for dim in DIMENSIONS:
                c = a["checks"][dim] if a else {"status": "unknown", "reason": "尚未完成原文与证据核查", "evidence_ids": []}
                lines.append(f"- {NAMES[dim]}：{c['status']}；{c['reason']}；证据：{', '.join(c.get('evidence_ids', [])) or '无'}")
            lines += ["- 反证：" + "；".join(a["counterarguments"] if a else ["尚未完成"]),
                      "- 下一步：" + ((a or {}).get("next_step") or "补齐决定性来源；不据当前材料直接立项。"), ""]
    costs = accounting(data)
    lines += ["", "## 费用与边界", "", f"执行模式：{data['payment']['mode']}；已确认费用 {costs['spent_usd']} 美元；未结算预留 {costs['reserved_usd']} 美元。",
              "", "原文存在、时间、内容真实性仍需研究者复核。结构检查、API成功和AI判断均不代表商业成立。",
              "域名注册日期不是站点上线日；GitHub活动不是需求或付费证据；公开价格不代表成交。",
              "", "## 来源", ""]
    for e in data["evidence"]:
        lines += [f"- {e['id']} · {e['source_type']} · {e['read_status']} · {e['retrieved_at']} · {e.get('url') or e.get('artifact')}",
                  "  观察：" + e["observation"]]
    for q in data["queries"]:
        if q["status"] != "ok":
            lines.append(f"- 查询缺口 {q['id']} `{q['query']}`：{q['error']}；原始记录 {q['artifact']}")
    return "\n".join(lines) + "\n"


HTML = '''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Keyword Research Workbench</title><style>
:root{font:15px/1.6 system-ui;background:#f5f7fa;color:#182230}body{max-width:1320px;margin:auto;padding:28px}h1{font-size:26px;margin:0}p{margin:6px 0 18px}.card{background:white;border:1px solid #dce3ea;padding:18px;border-radius:12px;margin:14px 0}.groups{display:flex;flex-wrap:wrap;gap:8px}.tag{border:1px solid #c9d8e8;border-radius:6px;padding:8px}.bar{display:flex;gap:10px;flex-wrap:wrap;margin:15px 0}input,select{font:inherit;padding:8px;border:1px solid #bbc8d6;border-radius:6px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;background:white}th,td{padding:9px 12px;border-bottom:1px solid #e4e9ef;text-align:left;vertical-align:top}th{cursor:pointer;white-space:nowrap;background:#eaf0f6}.muted{color:#64748b}pre{white-space:pre-wrap;word-break:break-word;font:14px/1.7 system-ui}a{color:#165ac0}.warn{color:#995000}</style></head>
<body><h1>Keyword Research Workbench</h1><p id="summary"></p>
<section class="card"><b>精选需求组</b><div id="groups" class="groups"></div><p id="next"></p></section>
<div class="bar"><input id="q" placeholder="筛选完整词池"><select id="group"><option value="">全部组</option></select><select id="source"><option value="">全部来源</option><option value="observed">实际联想</option><option value="hypothesis">研究者假设</option><option value="offtopic">疑似偏题</option></select><span id="count"></span></div>
<div class="scroll"><table><thead><tr id="head"></tr></thead><tbody id="rows"></tbody></table></div>
<section class="card"><b>验证、证据与费用</b><pre id="report"></pre></section>
<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
const data=JSON.parse(document.getElementById('payload').textContent),run=data.run;
const el=id=>document.getElementById(id);let sort=0,asc=true;
el('summary').textContent=run.prompt+' · '+run.profile.market+'/'+run.profile.language+' · '+run.phase;
for(const g of run.groups){const o=document.createElement('option');o.value=g.id;o.textContent=g.id+' '+g.label;el('group').append(o);if(g.recommended){const t=document.createElement('span');t.className='tag';t.textContent=g.id+' · '+g.label+' · '+g.observed_count+' 个联想';el('groups').append(t)}}
el('next').textContent=run.selection?'已选：'+run.selection.group_ids.join(', ')+'；没有证据的指标保留未知。':'第一轮已结束，请选组后再验证。只说“继续”时验证：'+run.default_validation_group_ids.join(', ');
el('report').textContent=data.report;
const names=['ID','英文词','需求组','意图','来源','月搜索量','CPC 美元','备注'];
const fields=r=>[r.id,r.keyword,r.group_ids.join(', '),r.intent,r.observed?'Google 联想':'研究者假设',r.monthly_volume_range??r.monthly_volume??'未知',r.cpc_usd??'未知',r.review_note];
function render(){const text=el('q').value.toLowerCase(),g=el('group').value,s=el('source').value;const list=run.keywords.filter(r=>fields(r).join(' ').toLowerCase().includes(text)&&(!g||r.group_ids.includes(g))&&(!s||(s==='observed'&&r.observed)||(s==='hypothesis'&&!r.observed)||(s==='offtopic'&&!r.relevant)));
list.sort((a,b)=>{const x=fields(a)[sort],y=fields(b)[sort];return (asc?1:-1)*(typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y)))});el('rows').replaceChildren();for(const r of list){const tr=document.createElement('tr');if(!r.relevant)tr.className='muted';for(const v of fields(r)){const td=document.createElement('td');td.textContent=String(v);tr.append(td)}el('rows').append(tr)}el('count').textContent=list.length+' / '+run.keywords.length+' 个候选';}
names.forEach((n,i)=>{const th=document.createElement('th');th.textContent=n+' ↕';th.onclick=()=>{asc=sort===i?!asc:true;sort=i;render()};el('head').append(th)});for(const id of ['q','group','source'])el(id).addEventListener('input',render);render();
</script></body></html>'''


def export_reports(data, store):
    errors = audit(data, store)
    if errors:
        raise WorkflowError("证据检查未通过：" + "; ".join(errors))
    report = markdown_report(data)
    payload = json.dumps({"run": data, "report": report}, ensure_ascii=False, allow_nan=False)
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    for filename, text in (("keywords.html", HTML.replace("__PAYLOAD__", payload)),
                           ("keywords.csv", csv_report(data)), ("report.md", report)):
        (store.root / filename).write_text(text, encoding="utf-8-sig" if filename.endswith(".csv") else "utf-8")
