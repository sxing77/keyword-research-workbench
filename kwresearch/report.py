"""Offline Markdown, CSV, and interactive HTML exports (zero external deps)."""

import csv
import io
import json
from pathlib import Path


def csv_cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def render_csv(data: dict) -> str:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow([
        "id", "keyword", "groups", "intent", "radar_score", "hit_count",
        "is_noise", "noise_reason", "brand_risk",
    ])
    for row in data["keywords"]:
        values = [
            row["id"],
            row["keyword"],
            ",".join(row["group_ids"]),
            row["intent"],
            row["radar_score"],
            row["hit_count"],
            row["is_noise"],
            row["noise_reason"],
            row["brand_risk"],
        ]
        writer.writerow([csv_cell(v) for v in values])
    return buf.getvalue()


def render_markdown(data: dict) -> str:
    prof = data["profile"]
    qs = data["query_summary"]
    valid_total = sum(1 for k in data["keywords"] if not k["is_noise"])
    noise_total = len(data["keywords"]) - valid_total
    lines = [
        "# 免费关键词快扫报告",
        "",
        f"- 方向 / 提示：{data['prompt']}",
        f"- 市场与语言：{prof['market']} / {prof['language']} · 生成时间：{data['created_at']}",
        f"- 词池总计：有效工具候选 **{valid_total}** 个（已自动折叠非工具噪点词 {noise_total} 个）· Suggest 请求 {qs['ok']}/{qs['total']} 成功",
        "- 说明：工具意图初筛分基于 Google 联想复现与工具词意图，**不是月搜索量**；选出 1–3 个词后再查流量与谷歌前 20 名。",
        "",
        "## 各词根快扫结果",
        "",
    ]

    for g in data["groups"]:
        lines.append(f"### {g['id']} · {g['label']} (`{g['seed']}`)")
        lines.append("")
        lines.append(f"- 有效工具候选：**{g['valid_count']}** 个（折叠噪点 {g['noise_count']} 个）")
        if g["top_keywords"]:
            lines.append("- Top 候选词：" + " / ".join(f"`{kw}`" for kw in g["top_keywords"]))
        if g["available_domains"]:
            lines.append("- 🟢 未注册域名空位：" + "、".join(f"`{d}`" for d in g["available_domains"]))
        if g["very_new_domains"]:
            lines.append("- 🔥 近 60 天极新抢注：" + "、".join(f"`{d}`" for d in g["very_new_domains"]))
        if g["new_1y_domains"]:
            lines.append("- 🟡 一年内新站域名：" + "、".join(f"`{d}`" for d in g["new_1y_domains"]))
        if not (g["available_domains"] or g["very_new_domains"] or g["new_1y_domains"]):
            lines.append("- 域名信号：本次探测的候选域名均已注册超过 1 年或未查出（详见下方域名表）")
        gh = g.get("github")
        if gh:
            if gh["total_repos"] is not None:
                lines.append(
                    f"- GitHub 近 90 天：{gh['heat_label']}（总仓库 {gh['total_repos']}，近 90 天新增 {gh['recent_90d_repos']}）"
                )
            else:
                lines.append(f"- GitHub 近 90 天：未查出（{gh.get('error') or '限流/网络异常'}）")
        links = g["links"]
        lines.append(
            f"- 快速深验直达：[Google US]({links['google_serp']}) · "
            f"[Trends 30天]({links['google_trends_30d']}) · "
            f"[Trends 12月]({links['google_trends_12m']}) · "
            f"[Ahrefs 免费查量]({links['ahrefs_free']}) · "
            f"[Reddit 痛点]({links['reddit_pain']})"
        )
        lines.append("")

    if data["domains"]:
        lines += [
            "## 域名注册日期明细（官方 RDAP）",
            "",
            "| 域名 | 对应词 | 状态 | 注册日期 | 距今天数 |",
            "|---|---|---|---|---|",
        ]
        for d in data["domains"]:
            lines.append(
                f"| `{d['domain'] or d['input']}` | {d.get('keyword') or ''} | {d['label']} | {d['created'] or '-'} | {d['age_days'] if d['age_days'] is not None else '-'} |"
            )
        lines.append("")

    if qs["failed"]:
        lines += ["## 网络失败记录", ""]
        for f in qs["failed"]:
            lines.append(f"- `{f['query']}`：{f['error']}")
        lines.append("")

    lines += [
        "## 下一步建议",
        "",
        "挑出 **1–3 个最感兴趣的词**，进入入口 C 做竞品与商业化拍板：用浏览器看 Google US 前 20 名、用 `domains` 命令批量测前排独立站站龄、拆 2–3 个对标站价格页，决定做最小 MVP 还是直接放弃。",
        "",
    ]
    return "\n".join(lines)


HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Keyword Radar Workbench</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#17202a;--muted:#64748b;--line:#e2e8f0;--accent:#2563eb;--soft:#eff6ff}
*{box-sizing:border-box}
body{margin:0;font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--ink)}
.wrap{max-width:1280px;margin:0 auto;padding:24px}
header{margin-bottom:18px}
h1{font-size:22px;margin:0 0 6px}
.sub{color:var(--muted);margin:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px;margin:16px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.card h2{font-size:15px;margin:0 0 8px;display:flex;justify-content:space-between;align-items:center;gap:8px}
.badge{display:inline-block;font-size:12px;padding:2px 8px;border-radius:999px;background:var(--soft);color:var(--accent);font-weight:600}
.meta{font-size:13px;color:#334155;margin:4px 0}
.links{margin-top:10px;display:flex;flex-wrap:wrap;gap:8px;font-size:12px}
.links a{color:var(--accent);text-decoration:none;padding:2px 8px;border:1px solid #cbd5e1;border-radius:6px;background:#fff}
.links a:hover{background:var(--soft)}
.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:16px 0 10px}
input[type=text],select{font:inherit;padding:7px 10px;border:1px solid #cbd5e1;border-radius:7px;background:#fff}
input[type=text]{min-width:220px}
label.chk{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:#334155;cursor:pointer}
.count{margin-left:auto;color:var(--muted);font-size:13px}
.scroll{overflow:auto;background:#fff;border:1px solid var(--line);border-radius:10px}
table{width:100%;border-collapse:collapse}
th,td{padding:9px 12px;border-bottom:1px solid #f1f5f9;text-align:left;vertical-align:top}
th{background:#f8fafc;font-weight:600;white-space:nowrap;cursor:pointer;user-select:none}
tr.noise{color:#94a3b8;background:#fafafa}
.pill{display:inline-block;font-size:12px;padding:1px 7px;border-radius:5px;background:#f1f5f9;color:#334155}
.risk{color:#b45309;font-size:12px;font-weight:600}
.section-title{font-size:16px;margin:22px 0 10px}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>免费关键词快扫雷达</h1>
    <p class="sub" id="summary"></p>
  </header>
  <section class="grid" id="groups"></section>

  <h2 class="section-title">候选词池（按工具意图初筛分排序，非搜索量）</h2>
  <div class="bar">
    <input type="text" id="q" placeholder="搜索英文词或备注...">
    <select id="group"><option value="">全部词根组</option></select>
    <select id="intent"><option value="">全部意图</option></select>
    <label class="chk"><input type="checkbox" id="hideNoise" checked>隐藏非工具噪点词</label>
    <span class="count" id="count"></span>
  </div>
  <div class="scroll">
    <table>
      <thead><tr id="kwHead"></tr></thead>
      <tbody id="kwRows"></tbody>
    </table>
  </div>

  <h2 class="section-title">域名注册日期探测（官方 RDAP）</h2>
  <div class="scroll">
    <table>
      <thead><tr><th>域名</th><th>对应词</th><th>状态</th><th>注册日期</th><th>距今天数</th></tr></thead>
      <tbody id="domRows"></tbody>
    </table>
  </div>
</div>
<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
const data = JSON.parse(document.getElementById('payload').textContent);
const el = id => document.getElementById(id);
const validTotal = data.keywords.filter(k => !k.is_noise).length;
el('summary').textContent = `${data.prompt} · ${data.profile.market}/${data.profile.language} · 有效工具词 ${validTotal} / 总计 ${data.keywords.length} · ${data.created_at}`;

const intents = [...new Set(data.keywords.map(k => k.intent))];
for (const i of intents) {
  const o = document.createElement('option');
  o.value = i; o.textContent = i;
  el('intent').append(o);
}

for (const g of data.groups) {
  const o = document.createElement('option');
  o.value = g.id; o.textContent = `${g.id} ${g.label}`;
  el('group').append(o);

  const card = document.createElement('div');
  card.className = 'card';

  const h2 = document.createElement('h2');
  const title = document.createElement('span');
  title.textContent = `${g.id} · ${g.label}`;
  const badge = document.createElement('span');
  badge.className = 'badge';
  badge.textContent = `${g.valid_count} 个工具词`;
  h2.append(title, badge);
  card.append(h2);

  const addMeta = text => {
    const p = document.createElement('div');
    p.className = 'meta';
    p.textContent = text;
    card.append(p);
  };
  addMeta(`词根：${g.seed}`);
  if (g.available_domains.length) addMeta(`🟢 空位域名：${g.available_domains.join(', ')}`);
  if (g.very_new_domains.length) addMeta(`🔥 近60天极新：${g.very_new_domains.join(', ')}`);
  if (g.new_1y_domains.length) addMeta(`🟡 1年内新站：${g.new_1y_domains.join(', ')}`);
  if (g.github) {
    const gh = g.github;
    addMeta(gh.total_repos !== null
      ? `GitHub：${gh.heat_label}（总 ${gh.total_repos} / 近90天 ${gh.recent_90d_repos}）`
      : `GitHub：未查出`);
  }

  const linkWrap = document.createElement('div');
  linkWrap.className = 'links';
  const linkDefs = [
    ['Google US', g.links.google_serp],
    ['Trends 30天', g.links.google_trends_30d],
    ['Trends 12月', g.links.google_trends_12m],
    ['Ahrefs 免费', g.links.ahrefs_free],
    ['Reddit 痛点', g.links.reddit_pain],
  ];
  for (const [label, href] of linkDefs) {
    const a = document.createElement('a');
    a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
    a.textContent = label;
    linkWrap.append(a);
  }
  card.append(linkWrap);
  el('groups').append(card);
}

const cols = ['ID', '英文关键词', '词根组', '意图', '初筛分', '复现', '提醒/备注'];
const rowValues = r => [
  r.id,
  r.keyword,
  r.group_ids.join(', '),
  r.intent,
  r.radar_score,
  r.hit_count,
  r.is_noise ? r.noise_reason : (r.brand_risk ? '⚠ 品牌词慎注' : ''),
];
let sortIdx = 4, asc = false;

function renderKeywords() {
  const q = el('q').value.trim().toLowerCase();
  const g = el('group').value;
  const intent = el('intent').value;
  const hideNoise = el('hideNoise').checked;
  const list = data.keywords.filter(r => {
    if (hideNoise && r.is_noise) return false;
    if (g && !r.group_ids.includes(g)) return false;
    if (intent && r.intent !== intent) return false;
    if (q && !rowValues(r).join(' ').toLowerCase().includes(q)) return false;
    return true;
  });
  list.sort((a, b) => {
    const x = rowValues(a)[sortIdx], y = rowValues(b)[sortIdx];
    const cmp = (typeof x === 'number' && typeof y === 'number') ? x - y : String(x).localeCompare(String(y));
    return (asc ? 1 : -1) * cmp;
  });
  el('kwRows').replaceChildren();
  for (const r of list) {
    const tr = document.createElement('tr');
    if (r.is_noise) tr.className = 'noise';
    const vals = rowValues(r);
    vals.forEach((v, idx) => {
      const td = document.createElement('td');
      if (idx === 3) {
        const sp = document.createElement('span');
        sp.className = 'pill'; sp.textContent = v; td.append(sp);
      } else if (idx === 6 && r.brand_risk && !r.is_noise) {
        const sp = document.createElement('span');
        sp.className = 'risk'; sp.textContent = v; td.append(sp);
      } else {
        td.textContent = String(v);
      }
      tr.append(td);
    });
    el('kwRows').append(tr);
  }
  el('count').textContent = `显示 ${list.length} / ${data.keywords.length} 个词`;
}

cols.forEach((name, idx) => {
  const th = document.createElement('th');
  th.textContent = name + ' ↕';
  th.onclick = () => { asc = sortIdx === idx ? !asc : (idx === 4 || idx === 5 ? false : true); sortIdx = idx; renderKeywords(); };
  el('kwHead').append(th);
});
for (const id of ['q', 'group', 'intent', 'hideNoise']) el(id).addEventListener('input', renderKeywords);
renderKeywords();

for (const d of data.domains) {
  const tr = document.createElement('tr');
  for (const v of [d.domain || d.input, d.keyword || '', d.label, d.created || '-', d.age_days ?? '-']) {
    const td = document.createElement('td');
    td.textContent = String(v);
    tr.append(td);
  }
  el('domRows').append(tr);
}
</script>
</body>
</html>
"""


def export_radar(data: dict, out_dir: str | Path) -> dict:
    root = Path(out_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    md = render_markdown(data)
    csv_text = render_csv(data)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    html_text = HTML_TEMPLATE.replace("__PAYLOAD__", payload)

    paths = {
        "json": root / "radar.json",
        "md": root / "report.md",
        "csv": root / "keywords.csv",
        "html": root / "keywords.html",
    }
    paths["json"].write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    paths["md"].write_text(md, encoding="utf-8")
    paths["csv"].write_text(csv_text, encoding="utf-8-sig")
    paths["html"].write_text(html_text, encoding="utf-8")
    return {k: str(v) for k, v in paths.items()}
