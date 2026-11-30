"""Optional paid metrics with per-run Decimal budgets and durable reservations.

No credentials are accessed until explicit paid authorization passes. Requests
are never retried automatically: uncertain billing blocks further paid work.
"""

import base64
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
import time
import uuid

from .storage import WorkflowError, event, now, require_selection, selected_keywords

ENDPOINTS = {
    "volume": "/v3/keywords_data/google_ads/search_volume/live",
    "overview": "/v3/dataforseo_labs/google/keyword_overview/live",
}


def money(value, *, positive=False):
    if isinstance(value, bool) or value is None:
        raise WorkflowError("金额应为有限十进制数。")
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise WorkflowError("金额格式无效。") from exc
    if not amount.is_finite() or amount < 0 or (positive and amount <= 0):
        raise WorkflowError("金额必须有限且非负；预算与预留额须大于0。")
    return amount


def accounting(data):
    settled = Decimal("0")
    reserved = Decimal("0")
    for entry in data["payment"]["ledger"]:
        if entry["status"] in ("pending", "uncertain"):
            reserved += money(entry["reserved_usd"])
        else:
            settled += money(entry["actual_usd"])
    return {"spent_usd": str(settled), "reserved_usd": str(reserved),
            "committed_usd": str(settled + reserved)}


def authorize(data, *, provider, budget, message, kinds=("volume",)):
    require_selection(data)
    if provider not in ("dataforseo", "glasser") or not message.strip():
        raise WorkflowError("必须记录用户明确授权的通道、预算和原话。")
    amount = money(budget, positive=True)
    if not kinds or not set(kinds).issubset(ENDPOINTS):
        raise WorkflowError("授权查量类型必须是 volume / overview。")
    if amount < money(accounting(data)["committed_usd"]):
        raise WorkflowError("新总预算不能低于本轮已花费与未结算预留。")
    data["payment"]["mode"] = "paid"
    data["payment"]["authorization"] = {"provider": provider, "budget_usd": str(amount),
        "user_message": message, "kinds": list(kinds), "selection_revision": data["selection_revision"], "at": now()}
    event(data, "authorize_paid", provider=provider, budget_usd=str(amount), user_message=message)


def gate(data):
    require_selection(data)
    policy = data["payment"]
    auth = policy.get("authorization")
    if policy["mode"] != "paid" or not auth or not auth.get("user_message") or auth.get("selection_revision") != data["selection_revision"]:
        raise WorkflowError("默认免费：先取得本轮选词范围内的付费通道和预算授权。已有密钥不代表授权。")
    if any(e["status"] in ("pending", "uncertain") for e in policy["ledger"]):
        raise WorkflowError("已有未结算请求。先核对同一请求账单，禁止重发或新建付费请求。")
    return auth


def credentials(provider, env_file=None):
    values = {}
    if env_file:
        from pathlib import Path
        for line in Path(env_file).read_text(encoding="utf-8-sig").splitlines():
            if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip("\"'")
    def get(name):
        return os.environ.get(name) or values.get(name)
    if provider == "dataforseo":
        login, password = get("DATAFORSEO_LOGIN"), get("DATAFORSEO_PASSWORD")
        if not login or not password:
            raise WorkflowError("缺少 DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD；未发请求。")
        token = base64.b64encode((login + ":" + password).encode()).decode()
        return {"Authorization": "Basic " + token}
    key = get("GLASSER_API_KEY")
    if not key:
        raise WorkflowError("缺少 GLASSER_API_KEY；未发请求。")
    return {"Authorization": "Bearer " + key}


def parse_metrics(payload, kind, keywords):
    if not isinstance(payload, dict) or payload.get("status_code") != 20000:
        raise WorkflowError("查量供应商未返回成功状态；不能把失败记成零。")
    tasks = payload.get("tasks") or []
    if not tasks or any(t.get("status_code") != 20000 for t in tasks):
        raise WorkflowError("查量任务未成功；请查看本轮原始记录。")
    items = [r for t in tasks for r in (t.get("result") or [])]
    if kind == "overview":
        items = [item for r in items for item in (r.get("items") or [])]
    found = {}
    for item in items:
        kw = str(item.get("keyword") or "").strip().lower()
        if kw not in keywords:
            continue
        info = item if kind == "volume" else (item.get("keyword_info") or {})
        found[kw] = {"monthly_volume": info.get("search_volume"), "cpc_usd": info.get("cpc"),
                     "monthly_searches": info.get("monthly_searches"),
                     "clickstream_volume": (item.get("keyword_info_normalized_with_clickstream") or {}).get("search_volume"),
                     "difficulty": (item.get("keyword_properties") or {}).get("keyword_difficulty"),
                     "status": "known" if info.get("search_volume") is not None else "not_covered",
                     "basis": "tool_estimate"}
    return {kw: found.get(kw, {"monthly_volume": None, "cpc_usd": None, "status": "not_covered", "basis": "tool_estimate"}) for kw in keywords}


def inspect_price(contract):
    """Fail closed on an unfamiliar price contract rather than guessing a charge."""
    for name in ("price_usd", "price"):
        value = contract.get(name)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            return money(value)
        if isinstance(value, dict):
            for key in ("usd", "amount_usd", "price_usd"):
                if key in value:
                    return money(value[key])
    raise WorkflowError("Glasser 当前报价结构无法确认；未创建付费运行，请先核对 inspect 契约。")


def paid_metrics(data, store, client, *, kind="volume", reserve_usd="0.10", env_file=None):
    if kind not in ENDPOINTS:
        raise WorkflowError("只支持 volume / overview，不提供付费 SERP 替代真实排名。")
    auth = gate(data)  # Before credentials, inspection, or any network traffic.
    if kind not in auth.get("kinds", ["volume"]):
        raise WorkflowError("当前授权未包含这种查量类型。")
    if data["profile"]["market"] != "US" or data["profile"]["language"] != "en":
        raise WorkflowError("首版付费查量只支持 US/en，避免静默错用地区。")
    words = sorted({r["keyword"] for r in selected_keywords(data) if r["observed"]})
    limit = 1000 if kind == "volume" else 700
    if not words or len(words) > limit or any(len(w) > 80 or len(w.split()) > 10 for w in words):
        raise WorkflowError("选定词为空或超过接口限制；请缩小选词范围，不静默截断。")
    fingerprint = hashlib.sha256(json.dumps([auth["provider"], kind, words, data["selection_revision"]]).encode()).hexdigest()
    previous = next((e for e in data["payment"]["ledger"] if e.get("fingerprint") == fingerprint and e.get("metrics")), None)
    if previous:
        return {"cached": True, "entry_id": previous["id"], "metrics": previous["metrics"]}
    reserve = money(reserve_usd, positive=True)
    # An estimate is not a provider-enforced price cap. Reserve conservatively.
    baseline = Decimal("0.09") if kind == "volume" else (Decimal("0.02") + Decimal("0.0001") * len(words)) * 2
    if reserve < baseline:
        raise WorkflowError("请求预留低于当前基准估算，请先核对报价并提高预留额。")
    if money(accounting(data)["committed_usd"]) + reserve > money(auth["budget_usd"]):
        raise WorkflowError("本轮剩余预算不足，未发付费请求。")
    headers = credentials(auth["provider"], env_file)
    entry = {"id": uuid.uuid4().hex, "provider": auth["provider"], "kind": kind,
             "fingerprint": fingerprint, "reserved_usd": str(reserve), "actual_usd": None,
             "status": "pending", "started_at": now(), "artifacts": [], "metrics": None,
             "execution_dispatched": False}
    data["payment"]["ledger"].append(entry)
    store.save(data)  # Durable before send: crash/restart cannot reset a reservation.
    ticket = {"authorized": True, "provider": auth["provider"], "entry_id": entry["id"]}
    body = [{"location_code": 2840, "language_code": "en", "keywords": words}]
    if kind == "overview":
        body[0].update(include_clickstream_data=True, include_serp_info=False)
    def request(url, payload=None, extra=None):
        response = client.request(url, payload=payload, headers={**headers, **(extra or {})}, reservation=ticket, timeout=45)
        entry["artifacts"].append(store.artifact("paid-response", response))
        store.save(data)
        if response["status"] != "ok":
            raise WorkflowError("付费请求未得到可确认响应；保留预算预留，禁止自动重试。")
        return response["data"]
    try:
        if auth["provider"] == "dataforseo":
            entry["execution_dispatched"] = True
            store.save(data)
            output = request("https://api.dataforseo.com" + ENDPOINTS[kind], body)
            actual = output.get("cost") if isinstance(output, dict) else None
        else:
            inspect = request("https://api.glasser.ai/v1/endpoints/inspect", {"provider": "dataforseo", "endpoint": ENDPOINTS[kind]})
            schema = inspect.get("input_schema", {})
            if schema.get("type") not in ("array", "object"):
                raise WorkflowError("Glasser 返回未知输入契约；未创建运行，不猜测提交格式。")
            quote = inspect_price(inspect)
            entry["quoted_price_usd"] = str(quote)
            if quote > reserve:
                raise WorkflowError("Glasser 当前报价超过本次预留，未创建付费运行。")
            payload = {"provider": "dataforseo", "endpoint": ENDPOINTS[kind],
                       "input": body[0] if schema["type"] == "object" else body}
            if inspect.get("endpoint_version") is not None:
                payload["endpoint_version"] = inspect["endpoint_version"]
            entry["execution_dispatched"] = True
            store.save(data)
            run = request("https://api.glasser.ai/v1/runs", payload, {"Idempotency-Key": entry["id"]})
            entry["provider_run_id"] = run.get("id")
            store.save(data)
            deadline = time.monotonic() + 30
            while run.get("status") in ("QUEUED", "RUNNING") and run.get("id") and time.monotonic() < deadline:
                time.sleep(2)
                run = request("https://api.glasser.ai/v1/runs/" + run["id"])
            if run.get("status") not in ("COMPLETED", "FAILED", "STOPPED"):
                raise WorkflowError("Glasser 尚未结算，保留同一运行编号；不得再次创建。")
            actual = run.get("charge_usd")
            output = run.get("output")
            if run.get("status") != "COMPLETED":
                output = None
            if isinstance(output, list):
                output = {"status_code": 20000, "tasks": [{"status_code": 20000, "result": output}]}
        if actual is None:
            raise WorkflowError("供应商未报告费用；保留预留额，先核对账单。")
        entry.update(actual_usd=str(money(actual)), status="settled", settled_at=now())
        if money(actual) > reserve:
            data["payment"]["mode"] = "free"
            data["gaps"].append("供应商实际收费超过请求预留；已关闭付费，需核对报价和授权。")
        store.save(data)  # Even a failed provider task may have incurred a charge.
        metrics = parse_metrics(output, kind, words)
        entry["metrics"] = metrics
        for row in data["keywords"]:
            if row["keyword"] in metrics:
                row.update(metrics[row["keyword"]], metrics_source={"entry_id": entry["id"], "artifacts": entry["artifacts"]})
        event(data, "paid_metrics", entry_id=entry["id"], actual_usd=entry["actual_usd"])
        store.save(data)
        return {"cached": False, "entry_id": entry["id"], "metrics": metrics}
    except Exception as exc:
        if entry["status"] == "pending":
            if entry["execution_dispatched"]:
                entry["status"] = "uncertain"
            else:
                entry.update(status="settled", actual_usd="0", settled_at=now())
        entry["error"] = str(exc) if isinstance(exc, WorkflowError) else type(exc).__name__
        store.save(data)
        raise WorkflowError(entry["error"]) from exc


def reconcile(data, store, *, entry_id, actual_usd, receipt, message):
    if not message.strip():
        raise WorkflowError("核对费用需要说明。")
    store.local_file(receipt)
    entry = next((e for e in data["payment"]["ledger"] if e["id"] == entry_id), None)
    if not entry or entry["status"] not in ("pending", "uncertain"):
        raise WorkflowError("只能核对未结算的原请求。")
    entry.update(status="reconciled", actual_usd=str(money(actual_usd)), receipt=receipt,
                 reconciliation_note=message, settled_at=now())
    event(data, "reconcile_charge", entry_id=entry_id, user_message=message)
