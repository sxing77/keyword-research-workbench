"""First round only: observed suggestions and explicitly labelled hypotheses.

Intent suffix expansion is adapted from MicroSaaS Keyword Radar (MIT).
See third_party/microsaas-keyword-radar.LICENSE.
"""

from concurrent.futures import ThreadPoolExecutor
import re
from urllib.parse import urlencode

from .storage import WorkflowError, now

SUFFIXES = ("", "online", "free", "tool", "api", "pricing", "alternative", "batch")
GENERIC = {"ai", "youtube", "google", "free", "online", "tool", "tools", "app", "software",
           "the", "a", "an", "for", "and", "to", "of", "how", "get", "best", "with", "without",
           "from", "by", "on", "in", "my", "no", "not", "is", "can"}
ALIASES = ({"transcript", "transcripts", "subtitle", "subtitles", "caption", "captions", "srt", "vtt"},
           {"extract", "extractor", "extraction"}, {"convert", "converter", "conversion"},
           {"generate", "generator", "generation"}, {"download", "downloader", "export"},
           {"translate", "translator", "translation"}, {"batch", "bulk"})


def normalize(text):
    return " ".join(str(text).strip().lower().split())


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def canonical_tokens(text):
    result = tokens(text) - GENERIC
    for family in ALIASES:
        if result.intersection(family):
            result.difference_update(family)
            result.add(sorted(family)[0])
    return result


def is_relevant(keyword, seed):
    source, target = tokens(seed), tokens(keyword)
    anchors = source - GENERIC
    expanded = set(target)
    for family in ALIASES:
        if target.intersection(family):
            expanded.update(family)
    if anchors:
        return bool(anchors.intersection(expanded))
    # Broad roots remain broad; do not accept an arbitrary shared brand token.
    return source.issubset(target)


def classify(keyword):
    t = tokens(keyword)
    if t.intersection({"pricing", "price", "cost", "credits", "subscription"}):
        return "价格与额度"
    if t.intersection({"api", "sdk", "integration", "automation"}):
        return "API与自动化"
    if t.intersection({"alternative", "alternatives", "vs", "comparison", "review"}):
        return "替代与对比"
    if t.intersection({"how", "tutorial", "workflow", "github"}):
        return "教程与工作流"
    if t.intersection({"free"}):
        return "免费工具需求"
    return "工具与任务"


def expand(store, client, *, prompt, seeds, profile=None, shortlist=6, workers=4):
    if not prompt.strip() or not seeds:
        raise WorkflowError("需要原始提示词及至少一个英文词根。由 Agent 从提示词提炼词根。")
    if not 1 <= len(seeds) <= 8 or not 1 <= shortlist <= 8:
        raise WorkflowError("单轮支持 1–8 个词根及 1–8 个精选组。")
    roots = []
    for spec in seeds:
        spec = {"seed": spec} if isinstance(spec, str) else dict(spec)
        seed = normalize(spec.get("seed", ""))
        if not seed or len(seed) > 100 or not re.search(r"[a-z]", seed):
            raise WorkflowError("每个词根应是有效英文短语，长度不超过100字符。")
        if seed in [r["seed"] for r in roots]:
            continue
        roots.append({"id": "G%03d" % (len(roots) + 1), "seed": seed,
                      "label": str(spec.get("label") or seed), "recommended": False})
    profile = {"market": "US", "language": "en", **(profile or {})}
    if not re.fullmatch(r"[A-Za-z]{2}", profile["market"]) or not re.fullmatch(r"[A-Za-z-]{2,10}", profile["language"]):
        raise WorkflowError("market 使用两位地区代码，language 使用语言代码。")
    queries = [{"id": "Q%03d" % (i * len(SUFFIXES) + j + 1), "group_id": root["id"],
                "query": normalize(root["seed"] + " " + suffix)}
               for i, root in enumerate(roots) for j, suffix in enumerate(SUFFIXES)]
    def fetch(q):
        url = "https://suggestqueries.google.com/complete/search?" + urlencode({
            "client": "firefox", "hl": profile["language"], "gl": profile["market"].lower(), "q": q["query"]})
        result = client.request(url)
        data = result["data"]
        if result["status"] == "ok" and not (isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list)):
            result.update(status="unavailable", error="unexpected_suggest_schema")
        result["query"] = q["query"]
        return result
    with ThreadPoolExecutor(max_workers=min(6, max(1, workers))) as pool:
        responses = list(pool.map(fetch, queries))
    words = {}
    def add(kw, root, origin):
        kw = normalize(kw)
        if not kw:
            return
        row = words.setdefault(kw, {"keyword": kw, "group_ids": [], "origins": [],
                                   "relevant": False, "intent": classify(kw), "monthly_volume": None,
                                   "cpc_usd": None, "metrics_source": None})
        row["origins"].append(origin)
        if is_relevant(kw, root["seed"]):
            row["relevant"] = True
            if root["id"] not in row["group_ids"]:
                row["group_ids"].append(root["id"])
    for q, response in zip(queries, responses):
        artifact = store.artifact("suggest", response)
        q.update(status=response["status"], error=response["error"], artifact=artifact)
        root = next(r for r in roots if r["id"] == q["group_id"])
        if response["status"] == "ok":
            for kw in response["data"][1]:
                if isinstance(kw, str):
                    add(kw, root, {"kind": "google_suggest", "query_id": q["id"], "artifact": artifact})
    for root in roots:
        add(root["seed"], root, {"kind": "research_hypothesis", "note": "用户方向经研究者归一化的词根，非搜索量证据"})
    # Choosing API must not silently include every generic transcript query.
    anchors = {root["id"]: canonical_tokens(root["seed"]) for root in roots}
    shared = {token for parts in anchors.values() for token in parts
              if sum(token in other for other in anchors.values()) >= max(2, len(roots) // 2 + 1)}
    for row in words.values():
        row_tokens = canonical_tokens(row["keyword"])
        row["group_ids"] = [root["id"] for root in roots
            if is_relevant(row["keyword"], root["seed"])
            and (anchors[root["id"]] - shared).issubset(row_tokens)
            and (tokens(root["seed"]) & {"without", "no", "not"}).issubset(tokens(row["keyword"]))]
        row["relevant"] = bool(row["group_ids"])
    rows = sorted(words.values(), key=lambda r: (not r["relevant"], -len({x.get("query_id") for x in r["origins"] if x["kind"] == "google_suggest"}), r["keyword"]))
    for i, row in enumerate(rows, 1):
        row["id"] = "K%04d" % i
        row["observed"] = any(x["kind"] == "google_suggest" for x in row["origins"])
        row["review_note"] = "待第二轮验证；联想不代表搜索量" if row["relevant"] else "疑似偏题，完整词池保留，默认不验证"
    for root in roots:
        root["observed_count"] = sum(root["id"] in r["group_ids"] and r["observed"] for r in rows)
    recommended = sorted(roots, key=lambda r: (-r["observed_count"], r["id"]))[:shortlist]
    for root in recommended:
        root["recommended"] = True
        root["reason"] = "优先供用户选词；按可观察候选覆盖排序，不是商业机会评分"
    return {"schema_version": "1.0", "created_at": now(), "updated_at": now(),
            "prompt": prompt, "profile": profile, "phase": "awaiting_selection", "groups": roots,
            "keywords": rows, "queries": queries, "selection": None, "selection_revision": 0,
            "payment": {"mode": "free", "authorization": None, "ledger": []},
            "evidence": [], "assessments": [], "signals": {}, "events": [],
            "gaps": ["搜索量、CPC、用户需求、真实排名和付费空间均未验证。"]}
