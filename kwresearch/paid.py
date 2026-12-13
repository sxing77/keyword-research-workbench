"""Optional, strictly opt-in paid search volume / CPC lookup (DataForSEO or Glasser).

Never invoked by radar or domains. Requires explicit provider + budget approval.
Never auto-retries on uncertain network errors; never echoes credentials.
"""

import base64
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import time
import uuid

from .transport import HttpClient, RadarError, now_iso

ENDPOINTS = {
    "volume": "/v3/keywords_data/google_ads/search_volume/live",
    "overview": "/v3/dataforseo_labs/google/keyword_overview/live",
    "traffic": "/v3/dataforseo_labs/google/bulk_traffic_estimation/live",
}


def parse_usd(value, *, positive: bool = False) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise RadarError("金额必须是有效数字。")
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise RadarError("金额格式无效。") from exc
    if not amount.is_finite() or amount < 0 or (positive and amount <= 0):
        raise RadarError("金额必须为有限非负数（预算需大于 0）。")
    return amount


def load_credentials(provider: str, env_file: str | None = None) -> dict:
    values = {}
    if env_file:
        for line in Path(env_file).read_text(encoding="utf-8-sig").splitlines():
            if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip("\"'")

    def _get(name: str):
        return os.environ.get(name) or values.get(name)

    if provider == "dataforseo":
        login, password = _get("DATAFORSEO_LOGIN"), _get("DATAFORSEO_PASSWORD")
        if not login or not password:
            raise RadarError("缺少 DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD，未发送付费请求。")
        token = base64.b64encode(f"{login}:{password}".encode()).decode()
        return {"Authorization": "Basic " + token}

    key = _get("GLASSER_API_KEY")
    if not key:
        raise RadarError("缺少 GLASSER_API_KEY，未发送付费请求。")
    return {"Authorization": "Bearer " + key}


def inspect_glasser_price(contract: dict) -> Decimal:
    for key in ("price_usd", "price"):
        val = contract.get(key)
        if isinstance(val, (str, int, float)) and not isinstance(val, bool):
            return parse_usd(val)
        if isinstance(val, dict):
            for sub in ("usd", "amount_usd", "price_usd"):
                if sub in val:
                    return parse_usd(val[sub])
    raise RadarError("无法识别 Glasser 报价结构，已中止，未创建付费任务。")


def parse_provider_metrics(payload: dict, kind: str, keywords: list[str]) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("status_code") != 20000:
        raise RadarError("供应商未返回成功状态（不将失败记为 0）。")
    tasks = payload.get("tasks") or []
    if not tasks or any(t.get("status_code") != 20000 for t in tasks):
        raise RadarError("查量任务执行失败。")
    items = [r for t in tasks for r in (t.get("result") or [])]
    if kind in ("overview", "traffic"):
        items = [it for r in items for it in (r.get("items") or [])]

    if kind == "traffic":
        found = {}
        for item in items:
            target = str(item.get("target") or "").strip().lower()
            if target not in keywords:
                continue
            organic = (item.get("metrics") or {}).get("organic") or {}
            paid = (item.get("metrics") or {}).get("paid") or {}
            found[target] = {
                "domain": target,
                "monthly_organic_etv": organic.get("etv"),
                "organic_keywords": organic.get("count"),
                "monthly_paid_etv": paid.get("etv"),
                "status": "known" if organic.get("etv") is not None else "not_covered",
            }
        return [
            found.get(dom, {
                "domain": dom, "monthly_organic_etv": None, "organic_keywords": None,
                "monthly_paid_etv": None, "status": "not_covered",
            })
            for dom in keywords
        ]

    found = {}
    for item in items:
        kw = str(item.get("keyword") or "").strip().lower()
        if kw not in keywords:
            continue
        info = item if kind == "volume" else (item.get("keyword_info") or {})
        found[kw] = {
            "keyword": kw,
            "monthly_volume": info.get("search_volume"),
            "cpc_usd": info.get("cpc"),
            "difficulty": (item.get("keyword_properties") or {}).get("keyword_difficulty"),
            "clickstream_volume": (item.get("keyword_info_normalized_with_clickstream") or {}).get("search_volume"),
            "monthly_searches": info.get("monthly_searches"),
            "status": "known" if info.get("search_volume") is not None else "not_covered",
        }
    return [
        found.get(kw, {
            "keyword": kw, "monthly_volume": None, "cpc_usd": None,
            "difficulty": None, "clickstream_volume": None, "monthly_searches": None,
            "status": "not_covered",
        })
        for kw in keywords
    ]


def fetch_paid_volume(
    keywords: list[str],
    *,
    provider: str,
    budget_usd: str,
    auth_note: str,
    kind: str = "volume",
    env_file: str | None = None,
    client: HttpClient | None = None,
) -> dict:
    if provider not in ("dataforseo", "glasser"):
        raise RadarError("provider 仅支持 dataforseo 或 glasser。")
    if kind not in ENDPOINTS:
        raise RadarError("kind 仅支持 volume、overview 或 traffic。")
    if not auth_note or not auth_note.strip():
        raise RadarError("必须提供用户明确的付费授权说明（--auth-note）。")

    budget = parse_usd(budget_usd, positive=True)
    words = sorted({str(w).strip().lower() for w in keywords if str(w).strip()})
    limit = 1000 if kind in ("volume", "traffic") else 700
    if not words or len(words) > limit or any(len(w) > 80 or len(w.split()) > 10 for w in words):
        raise RadarError(f"输入列表为空或超出接口限制（最多 {limit} 条，单条 ≤80 字符）。")

    if kind == "volume":
        baseline = Decimal("0.09")
    elif kind == "traffic":
        baseline = Decimal("0.03") + Decimal("0.0001") * len(words)
    else:
        baseline = (Decimal("0.02") + Decimal("0.0001") * len(words)) * 2
    if budget < baseline:
        raise RadarError(f"预算 ${budget} 低于参考成本估算 ${baseline}，已取消，未发请求。")

    headers = load_credentials(provider, env_file=env_file)
    client = client or HttpClient()
    run_id = uuid.uuid4().hex
    auth_ticket = {"authorized": True, "provider": provider, "run_id": run_id}
    if kind == "traffic":
        body = [{"location_code": 2840, "language_code": "en", "targets": words}]
    else:
        body = [{"location_code": 2840, "language_code": "en", "keywords": words}]
        if kind == "overview":
            body[0].update(include_clickstream_data=True, include_serp_info=False)

    def _call(url: str, payload=None, extra_headers=None):
        resp = client.request(
            url,
            payload=payload,
            headers={**headers, **(extra_headers or {})},
            paid_auth=auth_ticket,
            timeout=45,
        )
        if resp["status"] != "ok":
            raise RadarError(f"付费请求失败（{resp['error']}）；为防重复扣费已中止，不自动重试。")
        return resp["data"]

    provider_run_id = None
    if provider == "dataforseo":
        output = _call("https://api.dataforseo.com" + ENDPOINTS[kind], body)
        actual_cost = output.get("cost") if isinstance(output, dict) else None
    else:
        inspect = _call(
            "https://api.glasser.ai/v1/endpoints/inspect",
            {"provider": "dataforseo", "endpoint": ENDPOINTS[kind]},
        )
        schema = inspect.get("input_schema") or {}
        if schema.get("type") not in ("array", "object"):
            raise RadarError("Glasser 返回未知输入格式，已中止。")
        quote = inspect_glasser_price(inspect)
        if quote > budget:
            raise RadarError(f"Glasser 报价 ${quote} 超过预算 ${budget}，已中止。")
        payload = {
            "provider": "dataforseo",
            "endpoint": ENDPOINTS[kind],
            "input": body[0] if schema["type"] == "object" else body,
        }
        if inspect.get("endpoint_version") is not None:
            payload["endpoint_version"] = inspect["endpoint_version"]
        run = _call("https://api.glasser.ai/v1/runs", payload, {"Idempotency-Key": run_id})
        provider_run_id = run.get("id")
        deadline = time.monotonic() + 30
        while run.get("status") in ("QUEUED", "RUNNING") and provider_run_id and time.monotonic() < deadline:
            time.sleep(2)
            run = _call("https://api.glasser.ai/v1/runs/" + provider_run_id)
        if run.get("status") != "COMPLETED":
            raise RadarError(f"Glasser 运行未完成（状态：{run.get('status')}，run_id={provider_run_id}），请核对账单，勿重复提交。")
        actual_cost = run.get("charge_usd")
        output = run.get("output")
        if isinstance(output, list):
            output = {"status_code": 20000, "tasks": [{"status_code": 20000, "result": output}]}

    metrics = parse_provider_metrics(output, kind, words)
    return {
        "provider": provider,
        "kind": kind,
        "market": "US",
        "language": "en",
        "retrieved_at": now_iso(),
        "auth_note": auth_note,
        "budget_usd": str(budget),
        "actual_usd": str(parse_usd(actual_cost)) if actual_cost is not None else None,
        "provider_run_id": provider_run_id,
        "metrics": metrics,
    }
