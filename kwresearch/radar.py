"""Free 15-second keyword radar: Google Suggest + noise cleaning + RDAP domain age + GitHub momentum.

Intent suffix expansion and official RDAP mapping adapted from MicroSaaS Keyword Radar (MIT).
See third_party/microsaas-keyword-radar.LICENSE.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import re
import time
from urllib.parse import quote, urlencode, urlsplit

from .transport import HttpClient, RadarError, now_iso

INTENT_SUFFIXES = (
    "",
    "generator",
    "online",
    "free",
    "tool",
    "api",
    "pricing",
    "alternative",
    "batch",
)

RDAP_ENDPOINTS = {
    "com": "https://rdap.verisign.com/com/v1/domain/",
    "net": "https://rdap.verisign.com/net/v1/domain/",
    "ai": "https://rdap.identitydigital.services/rdap/domain/",
    "io": "https://rdap.identitydigital.services/rdap/domain/",
    "tools": "https://rdap.identitydigital.services/rdap/domain/",
    "org": "https://rdap.publicinterestregistry.org/rdap/domain/",
    "app": "https://pubapi.registry.google/rdap/domain/",
    "dev": "https://pubapi.registry.google/rdap/domain/",
    "page": "https://pubapi.registry.google/rdap/domain/",
}

STOPWORDS = {
    "a", "an", "the", "for", "and", "or", "to", "of", "in", "on", "at", "by",
    "from", "with", "without", "my", "your", "best", "top", "new", "ai",
    "free", "online", "tool", "tools", "app", "software", "website", "site",
}

NOISE_PREFIXES = (
    "what is ", "what are ", "what does ", "who is ", "who made ", "who owns ",
    "why does ", "why do ", "why is ", "when did ", "when was ",
    "how do i get rid of ", "how to delete ", "how to cancel ", "how to turn off ",
    "how to fix ", "can you ", "does ", "is there ",
)

NOISE_PHRASES = (
    "not working", "customer service", "phone number", "stock price",
    "wikipedia", "definition", "meaning", "salary", "jobs", "careers",
    "sign in", "log in", "login", "forgot password", "down today",
)

TOOL_WORDS = {
    "generator", "maker", "creator", "builder", "converter", "checker",
    "calculator", "editor", "extractor", "downloader", "compressor",
    "enhancer", "upscaler", "translator", "parser", "formatter", "validator",
    "tester", "simulator", "viewer", "splitter", "merger", "cleaner",
    "remover", "optimizer", "analyzer", "detector", "finder", "tracker",
    "planner", "estimator", "online", "tool", "tools", "app", "studio",
    "playground", "webapp",
}
PAID_API_WORDS = {"pricing", "price", "cost", "credits", "plan", "subscription", "api", "sdk", "webhook", "integration", "automation"}
COMPARE_WORDS = {"alternative", "alternatives", "vs", "comparison", "compare", "review", "reviews"}
BATCH_WORDS = {"batch", "bulk", "multiple"}
FORMAT_WORDS = {"csv", "json", "pdf", "svg", "png", "mp4", "srt", "vtt", "markdown", "excel"}
BATCH_FORMAT_WORDS = BATCH_WORDS | FORMAT_WORDS
FREE_WORDS = {"free", "unlimited"}
WORKFLOW_WORDS = {"how", "tutorial", "guide", "workflow", "template", "templates", "prompt", "prompts", "github", "python", "script"}
HIGH_INTENT_WORDS = TOOL_WORDS | PAID_API_WORDS | COMPARE_WORDS | BATCH_FORMAT_WORDS | FREE_WORDS | WORKFLOW_WORDS


def normalize_text(text: str) -> str:
    return " ".join(str(text).strip().lower().split())


def tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def stem_token(token: str) -> str:
    if len(token) >= 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) >= 5 and token.endswith("es") and not token.endswith(("tes", "nes", "les", "res", "ves")):
        return token[:-2]
    if len(token) >= 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def stemmed_tokens(text: str) -> set[str]:
    return {stem_token(t) for t in tokenize(text)}


def detect_noise(keyword: str) -> tuple[bool, str]:
    kw = normalize_text(keyword)
    for prefix in NOISE_PREFIXES:
        if kw.startswith(prefix):
            return True, f"问答/排障类词（{prefix.strip()}）"
    for phrase in NOISE_PHRASES:
        if phrase in kw:
            return True, f"非工具意图（{phrase}）"
    return False, ""


def classify_intent(keyword: str) -> str:
    t = tokenize(keyword)
    if t & PAID_API_WORDS:
        return "付费/API"
    if t & COMPARE_WORDS:
        return "对比/替代"
    if t & BATCH_WORDS:
        return "批量/格式"
    if t & TOOL_WORDS:
        return "工具/在线站"
    if t & FORMAT_WORDS:
        return "批量/格式"
    if t & WORKFLOW_WORDS:
        return "教程/工作流"
    if t & FREE_WORDS:
        return "免费需求"
    return "泛需求/其他"


def is_brand_risk(keyword: str, seed: str) -> bool:
    kw_tokens = tokenize(keyword)
    seed_tokens = tokenize(seed)
    extra = kw_tokens - seed_tokens - {"ai", "app", "official", "download", "website", "site"}
    return len(extra) == 0 and not (kw_tokens & TOOL_WORDS)


def matches_seed(keyword: str, seed: str) -> bool:
    seed_stems = stemmed_tokens(seed)
    kw_stems = stemmed_tokens(keyword)
    anchors = {s for s in seed_stems if s not in STOPWORDS}
    if anchors:
        return len(anchors & kw_stems) >= min(2, len(anchors))
    return seed_stems.issubset(kw_stems)


def score_candidate(keyword: str, hit_count: int, is_noise: bool) -> int:
    if is_noise:
        return 5
    tokens = tokenize(keyword)
    matched = tokens & HIGH_INTENT_WORDS
    score = 20
    score += min(hit_count * 12, 36)
    score += min(len(matched) * 14, 34)
    if 2 <= len(tokens) <= 5:
        score += 10
    elif len(tokens) > 7:
        score -= 8
    return max(0, min(100, score))


def extract_domain(raw: str) -> str:
    text = str(raw).strip().lower()
    if not text:
        return ""
    if "://" in text:
        host = (urlsplit(text).hostname or "").strip(".")
    else:
        host = text.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].strip(".")
    if host.startswith("www."):
        host = host[4:]
    # Strip multi-level subdomains down to apex for standard two-label TLDs
    parts = [p for p in host.split(".") if p]
    if len(parts) < 2:
        return ""
    if len(parts) > 2 and parts[-1] in RDAP_ENDPOINTS:
        host = ".".join(parts[-2:])
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        return ""
    return host


def domain_status_label(bucket: str) -> str:
    return {
        "available": "🟢 未注册空位",
        "very_new_60d": "🔥 极新抢注 (≤60天)",
        "new_1y": "🟡 一年内新站 (≤365天)",
        "aged": "🔴 老域名 (>1年)",
        "unknown": "⚪ 未查出",
    }.get(bucket, "⚪ 未查出")


def traffic_tier_label(rank: int | None, error: str | None = None) -> str:
    if error:
        return f"⚠ 未查出（{error}）"
    if rank is None:
        return "⚪ 未入 Tranco 榜（小站/流量较低）"
    if rank <= 100_000:
        return f"🔥 头部大站 (Tranco #{rank:,})"
    if rank <= 500_000:
        return f"🟢 显著活跃流量 (Tranco #{rank:,})"
    if rank <= 1_500_000:
        return f"🟡 稳定可观测流量 (Tranco #{rank:,})"
    return f"🔹 长尾收录流量 (Tranco #{rank:,})"


def traffic_links(domain: str) -> dict:
    return {
        "similarweb": f"https://www.similarweb.com/website/{quote(domain)}/",
        "semrush": f"https://www.semrush.com/website/{quote(domain)}/overview/",
        "ahrefs_traffic": "https://ahrefs.com/traffic-checker/?" + urlencode({"input": domain, "mode": "subdomains"}),
    }


def probe_tranco(client: HttpClient, domain: str) -> dict:
    resp = client.request(f"https://tranco-list.eu/api/ranks/domain/{quote(domain)}")
    rank, rank_date, error = None, None, resp["error"]
    if resp["status"] == "ok" and isinstance(resp["data"], dict):
        ranks = resp["data"].get("ranks")
        if isinstance(ranks, list) and ranks and isinstance(ranks[0], dict):
            val = ranks[0].get("rank")
            if isinstance(val, int) and val > 0:
                rank = val
                rank_date = ranks[0].get("date")
        error = None
    return {
        "tranco_rank": rank,
        "tranco_date": rank_date,
        "traffic_tier": traffic_tier_label(rank, error=error),
        "traffic_error": error,
        "traffic_links": traffic_links(domain),
    }


def probe_domain(client: HttpClient, raw_domain: str, today: date | None = None, include_traffic: bool = False) -> dict:
    domain = extract_domain(raw_domain)
    if not domain:
        return {
            "input": raw_domain,
            "domain": None,
            "bucket": "unknown",
            "label": domain_status_label("unknown"),
            "created": None,
            "age_days": None,
            "error": "invalid_domain",
        }
    tld = domain.rsplit(".", 1)[-1]
    endpoint = RDAP_ENDPOINTS.get(tld)
    if not endpoint:
        result = {
            "input": raw_domain,
            "domain": domain,
            "bucket": "unknown",
            "label": domain_status_label("unknown"),
            "created": None,
            "age_days": None,
            "error": f"unsupported_tld_{tld}",
        }
        if include_traffic:
            result.update(probe_tranco(client, domain))
        return result

    resp = client.request(endpoint + quote(domain))
    bucket, created, age_days, error = "unknown", None, None, resp["error"]

    if resp["status"] == "ok" and isinstance(resp["data"], dict):
        payload = resp["data"]
        events = [e for e in (payload.get("events") or []) if isinstance(e, dict)]
        for ev in events:
            if ev.get("eventAction") == "registration":
                try:
                    dt = date.fromisoformat(str(ev.get("eventDate", ""))[:10])
                    age = ((today or date.today()) - dt).days
                    if age >= 0:
                        created = dt.isoformat()
                        age_days = age
                except ValueError:
                    pass
                break
        if age_days is not None:
            if age_days <= 60:
                bucket = "very_new_60d"
            elif age_days <= 365:
                bucket = "new_1y"
            else:
                bucket = "aged"
            error = None
        elif payload.get("objectClassName") == "domain" or payload.get("ldhName"):
            bucket = "aged"
            error = "registration_date_missing"
        else:
            error = "unexpected_rdap_schema"
    elif resp["http_status"] == 404:
        bucket = "available"
        error = None

    result = {
        "input": raw_domain,
        "domain": domain,
        "bucket": bucket,
        "label": domain_status_label(bucket),
        "created": created,
        "age_days": age_days,
        "error": error,
        "retrieved_at": resp["retrieved_at"],
    }
    if include_traffic:
        result.update(probe_tranco(client, domain))
    return result


def check_domains(
    domains: list[str],
    client: HttpClient | None = None,
    workers: int = 4,
    today: date | None = None,
    include_traffic: bool = False,
    tranco_delay: float = 0.0,
) -> list[dict]:
    client = client or HttpClient()
    cleaned = []
    seen = set()
    for raw in domains:
        dom = extract_domain(raw)
        key = dom or str(raw).strip()
        if key and key not in seen:
            seen.add(key)
            cleaned.append(raw)
    if not cleaned:
        return []
    with ThreadPoolExecutor(max_workers=min(6, max(1, workers))) as pool:
        results = list(pool.map(lambda d: probe_domain(client, d, today=today, include_traffic=False), cleaned))
    if include_traffic:
        # Query Tranco sequentially with polite spacing to avoid HTTP 429 rate limits.
        for idx, row in enumerate(results):
            if not row.get("domain"):
                continue
            if idx > 0 and tranco_delay > 0:
                time.sleep(tranco_delay)
            row.update(probe_tranco(client, row["domain"]))
    return results


def github_momentum(client: HttpClient, seed: str, today: date | None = None) -> dict:
    since = ((today or date.today()) - timedelta(days=90)).isoformat()
    counts = []
    errors = []
    for query in (f'"{seed}"', f'"{seed}" created:>{since}'):
        url = "https://api.github.com/search/repositories?" + urlencode({
            "q": query, "sort": "stars", "per_page": 3,
        })
        resp = client.request(url)
        data = resp["data"]
        if resp["status"] == "ok" and isinstance(data, dict) and isinstance(data.get("total_count"), int):
            counts.append(data["total_count"])
        else:
            counts.append(None)
            errors.append(resp["error"] or "invalid_github_response")
    total, recent = counts[0], counts[1]
    pct = round(recent / total * 100, 1) if (total and recent is not None and 0 <= recent <= total) else None
    if total is None or recent is None:
        heat = "未查出"
    elif total == 0:
        heat = "暂无开源仓库"
    elif pct is not None and pct >= 25:
        heat = f"🔥 高热升温（近90天占 {pct}%）"
    elif pct is not None and pct >= 10:
        heat = f"🟡 稳定活跃（近90天占 {pct}%）"
    else:
        heat = f"⚪ 成熟/偏冷（近90天占 {pct or 0}%）"
    return {
        "query": seed,
        "since": since,
        "total_repos": total,
        "recent_90d_repos": recent,
        "recent_share_pct": pct,
        "heat_label": heat,
        "error": "; ".join(errors) if errors else None,
    }


def quick_links(seed: str, market: str = "US", language: str = "en") -> dict:
    gl = market.lower()
    return {
        "google_serp": "https://www.google.com/search?" + urlencode({"q": seed, "gl": gl, "hl": language}),
        "google_trends_30d": "https://trends.google.com/trends/explore?" + urlencode({"q": seed, "geo": market.upper(), "date": "today 1-m"}),
        "google_trends_12m": "https://trends.google.com/trends/explore?" + urlencode({"q": seed, "geo": market.upper(), "date": "today 12-m"}),
        "ahrefs_free": "https://ahrefs.com/keyword-generator/?" + urlencode({"country": gl, "input": seed}),
        "reddit_pain": "https://www.google.com/search?" + urlencode({
            "q": f'site:reddit.com "{seed}" (manually OR alternative OR batch OR "would pay")',
            "gl": gl,
            "hl": language,
        }),
    }


def run_radar(
    seeds: list,
    *,
    prompt: str = "",
    market: str = "US",
    language: str = "en",
    tlds: tuple[str, ...] = ("com", "ai"),
    domain_limit: int = 4,
    include_github: bool = True,
    workers: int = 6,
    client: HttpClient | None = None,
    today: date | None = None,
) -> dict:
    if not seeds or not 1 <= len(seeds) <= 8:
        raise RadarError("单次快扫支持 1–8 个英文词根。")
    if not re.fullmatch(r"[A-Za-z]{2}", market) or not re.fullmatch(r"[A-Za-z-]{2,10}", language):
        raise RadarError("market 需为两位地区代码（如 US），language 需为语言代码（如 en）。")
    tlds = tuple(dict.fromkeys(t.strip().lower().lstrip(".") for t in tlds if t.strip()))
    if domain_limit < 0 or domain_limit > 15:
        raise RadarError("domain-limit 需在 0–15 之间。")
    if domain_limit > 0 and any(t not in RDAP_ENDPOINTS for t in tlds):
        supported = ", ".join(sorted(RDAP_ENDPOINTS))
        raise RadarError(f"不支持的域名后缀；支持：{supported}")

    client = client or HttpClient()
    groups = []
    seen_seeds = set()
    for spec in seeds:
        item = {"seed": spec} if isinstance(spec, str) else dict(spec)
        seed = normalize_text(item.get("seed", ""))
        if not seed or len(seed) > 100 or not re.search(r"[a-z]", seed):
            raise RadarError(f"词根应为有效英文短语：{spec}")
        if seed in seen_seeds:
            continue
        seen_seeds.add(seed)
        gid = f"G{len(groups) + 1:02d}"
        groups.append({
            "id": gid,
            "seed": seed,
            "label": str(item.get("label") or seed),
            "links": quick_links(seed, market=market, language=language),
        })

    # Build deduplicated Suggest queries (skip redundant suffixes already present in the seed)
    queries = []
    for g in groups:
        seed_words = tokenize(g["seed"])
        for suffix in INTENT_SUFFIXES:
            if suffix and suffix in seed_words:
                continue
            q = normalize_text(f"{g['seed']} {suffix}")
            queries.append({"group_id": g["id"], "seed": g["seed"], "query": q})

    def _fetch_suggest(qobj: dict) -> dict:
        url = "https://suggestqueries.google.com/complete/search?" + urlencode({
            "client": "firefox", "hl": language.lower(), "gl": market.lower(), "q": qobj["query"],
        })
        resp = client.request(url)
        suggestions = []
        if resp["status"] == "ok" and isinstance(resp["data"], list) and len(resp["data"]) >= 2 and isinstance(resp["data"][1], list):
            suggestions = [normalize_text(x) for x in resp["data"][1] if isinstance(x, str) and normalize_text(x)]
        return {**qobj, "status": resp["status"], "error": resp["error"], "suggestions": suggestions}

    with ThreadPoolExecutor(max_workers=min(6, max(1, workers))) as pool:
        query_results = list(pool.map(_fetch_suggest, queries))

    words: dict[str, dict] = {}
    for qr in query_results:
        for kw in qr["suggestions"]:
            row = words.setdefault(kw, {
                "keyword": kw,
                "group_ids": [],
                "hit_queries": set(),
                "observed": True,
                "is_noise": False,
                "noise_reason": "",
                "intent": classify_intent(kw),
                "brand_risk": False,
                "radar_score": 0,
            })
            row["hit_queries"].add(qr["query"])
            if matches_seed(kw, qr["seed"]) and qr["group_id"] not in row["group_ids"]:
                row["group_ids"].append(qr["group_id"])

    # Assign any unmatched suggestion to its originating group as noise so nothing silently vanishes
    group_by_id = {g["id"]: g for g in groups}
    for qr in query_results:
        for kw in qr["suggestions"]:
            row = words[kw]
            if not row["group_ids"]:
                row["group_ids"].append(qr["group_id"])
                row["is_noise"] = True
                row["noise_reason"] = "与词根偏题"

    rows = []
    for row in words.values():
        noise, reason = detect_noise(row["keyword"])
        if noise and not row["is_noise"]:
            row["is_noise"] = True
            row["noise_reason"] = reason
        hit_count = len(row["hit_queries"])
        row["hit_count"] = hit_count
        del row["hit_queries"]
        primary_seed = group_by_id[row["group_ids"][0]]["seed"]
        row["brand_risk"] = is_brand_risk(row["keyword"], primary_seed)
        row["radar_score"] = score_candidate(row["keyword"], hit_count, row["is_noise"])
        rows.append(row)

    rows.sort(key=lambda r: (r["is_noise"], -r["radar_score"], -r["hit_count"], r["keyword"]))
    for idx, row in enumerate(rows, 1):
        row["id"] = f"K{idx:03d}"

    # Pick domain probe targets: seed slug + top clean tool keywords per group
    domain_targets = []
    target_meta: dict[str, dict] = {}
    if domain_limit > 0 and tlds:
        for g in groups:
            clean_for_group = [r for r in rows if g["id"] in r["group_ids"] and not r["is_noise"]]
            candidates = [g["seed"]] + [r["keyword"] for r in clean_for_group[:domain_limit]]
            seen_slugs = set()
            for kw in candidates:
                slug = re.sub(r"[^a-z0-9]", "", kw.lower())
                if not (4 <= len(slug) <= 45) or slug in seen_slugs:
                    continue
                seen_slugs.add(slug)
                for tld in tlds:
                    dom = f"{slug}.{tld}"
                    if dom not in target_meta:
                        domain_targets.append(dom)
                        target_meta[dom] = {"group_id": g["id"], "keyword": kw}

    domain_results = check_domains(domain_targets, client=client, workers=min(4, workers), today=today)
    for d in domain_results:
        meta = target_meta.get(d["domain"] or d["input"], {})
        d["group_id"] = meta.get("group_id")
        d["keyword"] = meta.get("keyword")

    # GitHub 90-day momentum per group
    github_by_group = {}
    if include_github:
        for g in groups:
            github_by_group[g["id"]] = github_momentum(client, g["seed"], today=today)

    # Summarize per group
    for g in groups:
        gid = g["id"]
        g_clean = [r for r in rows if gid in r["group_ids"] and not r["is_noise"]]
        g_noise = [r for r in rows if gid in r["group_ids"] and r["is_noise"]]
        g_doms = [d for d in domain_results if d.get("group_id") == gid]
        g["valid_count"] = len(g_clean)
        g["noise_count"] = len(g_noise)
        g["top_keywords"] = [r["keyword"] for r in g_clean[:8]]
        g["available_domains"] = [d["domain"] for d in g_doms if d["bucket"] == "available"]
        g["very_new_domains"] = [
            f"{d['domain']} ({d['created']}, {d['age_days']}天)"
            for d in g_doms if d["bucket"] == "very_new_60d"
        ]
        g["new_1y_domains"] = [
            f"{d['domain']} ({d['created']}, {d['age_days']}天)"
            for d in g_doms if d["bucket"] == "new_1y"
        ]
        g["github"] = github_by_group.get(gid)

    failed_queries = [
        {"query": qr["query"], "error": qr["error"]}
        for qr in query_results if qr["status"] != "ok"
    ]

    return {
        "schema_version": "2.0",
        "created_at": now_iso(),
        "prompt": prompt or ", ".join(g["seed"] for g in groups),
        "profile": {"market": market.upper(), "language": language.lower()},
        "groups": groups,
        "keywords": rows,
        "domains": domain_results,
        "query_summary": {
            "total": len(query_results),
            "ok": len(query_results) - len(failed_queries),
            "failed": failed_queries,
        },
    }
