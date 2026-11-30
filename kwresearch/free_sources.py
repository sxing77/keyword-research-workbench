"""Free second-round signals. RDAP endpoint mapping adapted from Radar (MIT)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import re
from urllib.parse import quote, urlencode

RDAP = {
    "com": "https://rdap.verisign.com/com/v1/domain/",
    "net": "https://rdap.verisign.com/net/v1/domain/",
    "ai": "https://rdap.identitydigital.services/rdap/domain/",
    "io": "https://rdap.identitydigital.services/rdap/domain/",
    "org": "https://rdap.publicinterestregistry.org/rdap/domain/",
    "app": "https://pubapi.registry.google/rdap/domain/",
    "dev": "https://pubapi.registry.google/rdap/domain/",
}


def domain_signal(client, domain, store, today=None):
    suffix = domain.rsplit(".", 1)[-1]
    response = client.request(RDAP[suffix] + quote(domain))
    status, created, age = "unknown", None, None
    if response["status"] == "ok" and isinstance(response["data"], dict):
        payload = response["data"]
        events = payload.get("events") if isinstance(payload.get("events"), list) else []
        valid_events = [e for e in events if isinstance(e, dict)]
        if payload.get("objectClassName") == "domain" or payload.get("ldhName") or any(e.get("eventAction") == "registration" for e in valid_events):
            status = "registered"
        else:
            response.update(status="unavailable", error="unexpected_rdap_schema")
        for event in valid_events:
            if event.get("eventAction") == "registration":
                try:
                    dt = date.fromisoformat(event.get("eventDate", "")[:10])
                    age = ((today or date.today()) - dt).days
                    if age < 0:
                        age = None
                    else:
                        created = dt.isoformat()
                except (TypeError, ValueError):
                    pass
                break
    elif response["http_status"] == 404:
        status = "not_found_at_registry"
    artifact = store.artifact("rdap", response)
    return {"domain": domain, "status": status, "created": created, "age_days": age,
            "new_within_year": age is not None and age <= 365,
            "very_new_within_60_days": age is not None and age <= 60,
            "artifact": artifact, "retrieved_at": response["retrieved_at"],
            "limitation": "登记日期不是网站上线日；未发现登记记录需注册商复核；未查旧存档，不据此判断竞争。"}


def github_signal(client, seed, store, today=None):
    since = ((today or date.today()) - timedelta(days=90)).isoformat()
    outputs, artifacts = [], []
    for query in ('"' + seed + '"', '"' + seed + '" created:>' + since):
        response = client.request("https://api.github.com/search/repositories?" + urlencode({
            "q": query, "sort": "stars", "per_page": 5}))
        artifact = store.artifact("github", response)
        artifacts.append(artifact)
        data = response["data"]
        if response["status"] != "ok" or not isinstance(data, dict) or type(data.get("total_count")) is not int or data["total_count"] < 0:
            outputs.append(None)
        else:
            outputs.append(data)
    total = outputs[0]["total_count"] if outputs[0] is not None else None
    recent = outputs[1]["total_count"] if outputs[1] is not None else None
    complete = all(x is not None and not x.get("incomplete_results", False) for x in outputs)
    ratio = round(recent / total * 100, 1) if complete and total and recent is not None and 0 <= recent <= total else None
    return {"query": seed, "since": since, "status": "ok" if complete else "incomplete_or_unavailable",
            "total_repos": total, "recent_repos": recent, "recent_share_pct": ratio, "artifacts": artifacts,
            "limitation": "同主题仓库创建占比，仅作开发者活动线索，不是搜索量、星数增长或用户付费证据。"}


def collect_signals(data, store, client, tlds=("com", "ai"), domain_limit=3, include_github=True):
    from .storage import WorkflowError, selected_keywords
    if not tlds or any(t not in RDAP for t in tlds) or not 0 <= domain_limit <= 20:
        raise WorkflowError("只支持已配置的 RDAP 后缀；domain-limit 为0–20。")
    rows = selected_keywords(data)
    targets = []
    for group_id in data["selection"]["group_ids"]:
        candidates = [r for r in rows if group_id in r["group_ids"]]
        for row in candidates[:domain_limit]:
            slug = re.sub(r"[^a-z0-9]", "", row["keyword"])
            if 4 <= len(slug) <= 63:
                for tld in dict.fromkeys(tlds):
                    domain = slug + "." + tld
                    if domain not in targets:
                        targets.append(domain)
    with ThreadPoolExecutor(max_workers=4) as pool:
        domains = list(pool.map(lambda d: domain_signal(client, d, store), targets))
    github = {}
    if include_github:
        for group in data["groups"]:
            if group["id"] in data["selection"]["group_ids"]:
                github[group["id"]] = github_signal(client, group["seed"], store)
    return {"domains": domains, "github": github}


def research_plan(data):
    plan = []
    for group in data["groups"]:
        if group["id"] not in data["selection"]["group_ids"]:
            continue
        seed = group["seed"]
        query = urlencode({"q": seed, "gl": data["profile"]["market"].lower(), "hl": "en"})
        plan.append({"group_id": group["id"], "seed": seed,
                     "google_pages": ["https://www.google.com/search?" + query,
                                      "https://www.google.com/search?" + query + "&start=10"],
                     "ahrefs": "https://ahrefs.com/keyword-generator/?" + urlencode({"country": data["profile"]["market"].lower(), "input": seed}),
                     "trends": "https://trends.google.com/trends/explore?" + urlencode({"q": seed, "geo": data["profile"]["market"], "date": "today 1-m"}),
                     "user_problem_queries": [seed + ' "manually"', seed + ' "alternative"', seed + ' "batch"'],
                     "checks": ["读取用户原帖及回复，检查是否已解决", "核对官方功能、简单替代及竞品当前限制",
                                "浏览器读取实际自然结果并留原始记录；搜索工具结果不作为排名",
                                "记录免费额度与收费对象；公开价格不当作成交", "评估实现和维护负担"]})
    return plan
