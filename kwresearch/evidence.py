"""Evidence-linked decisions. Structural checks do not establish source truth."""

import copy
from datetime import datetime
import hashlib
import math
from urllib.parse import urlsplit

from .storage import WorkflowError, require_selection

DIMENSIONS = ("demand", "gap", "acquisition", "monetization", "feasibility")
NAMES = {"demand": "需求", "gap": "剩余空间", "acquisition": "获客", "monetization": "付费依据", "feasibility": "实现负担"}
SOURCE_TYPES = {"user_problem", "official_product", "official_pricing", "buyer_self_report",
                "verified_transaction", "browser_serp", "keyword_metric", "product_test", "technical_doc",
                "user_trial", "synthetic", "vendor_claim", "researcher_note"}


def valid_date(value):
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def validate_evidence(e, store, selected):
    if not isinstance(e, dict):
        raise WorkflowError("证据必须是对象。")
    if not isinstance(e.get("id"), str) or not e["id"].strip():
        raise WorkflowError("证据缺少唯一 id。")
    if e.get("source_type") not in SOURCE_TYPES:
        raise WorkflowError("未知证据来源类型。")
    gids = e.get("group_ids")
    if not isinstance(gids, list) or not gids or not set(gids).issubset(selected):
        raise WorkflowError("证据只能关联本轮已选择的组。")
    if e.get("read_status") not in ("full", "excerpt_only", "unavailable", "provided_file"):
        raise WorkflowError("read_status 无效。")
    if e.get("source_date") is not None and not valid_date(e["source_date"]):
        raise WorkflowError("source_date 应为 ISO 日期或 null。")
    if not valid_date(e.get("retrieved_at")):
        raise WorkflowError("retrieved_at 应为实际读取时间。")
    if not isinstance(e.get("observation"), str) or not e["observation"].strip():
        raise WorkflowError("证据需要实际观察记录。")
    if e.get("url"):
        url = urlsplit(e["url"])
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
            raise WorkflowError("证据 URL 无效。")
    elif not e.get("artifact"):
        raise WorkflowError("证据需要链接或本轮文件定位。")
    if e.get("read_status") in ("full", "provided_file"):
        path = store.local_file(e.get("artifact"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if e.get("artifact_sha256") not in (None, digest):
            raise WorkflowError("证据文件哈希不匹配。")
        e["artifact_sha256"] = digest
    if e["source_type"] == "browser_serp":
        if e.get("collection_method") != "browser":
            raise WorkflowError("排名证据只接受浏览器采集，不接受搜索工具/API名次。")
        if not e.get("query") or not e.get("market") or not e.get("language"):
            raise WorkflowError("排名必须记录查询词、地区和语言。")
        rows = e.get("results")
        if not isinstance(rows, list) or not rows or len(rows) > 20:
            raise WorkflowError("排名需要实际读到的1–20条自然结果。")
        positions = []
        for row in rows:
            if not isinstance(row, dict) or type(row.get("position")) is not int or not 1 <= row["position"] <= 20:
                raise WorkflowError("自然结果 position 无效。")
            if not isinstance(row.get("url"), str) or urlsplit(row["url"]).scheme not in ("http", "https"):
                raise WorkflowError("自然结果缺少 URL。")
            positions.append(row["position"])
        if len(set(positions)) != len(positions):
            raise WorkflowError("自然结果名次重复；不能自行补齐或重编号。")
    if e["source_type"] == "keyword_metric":
        if not e.get("keyword") or not e.get("market") or e.get("basis") not in ("tool_estimate", "free_tool_range", "trend_relative"):
            raise WorkflowError("词量证据需要精确关键词、地区及数据口径。")
        for name in ("monthly_volume", "cpc_usd", "difficulty"):
            value = e.get(name)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                raise WorkflowError("未知指标使用 null；已知指标必须是有限非负数。")
        if e["basis"] == "trend_relative" and any(e.get(k) is not None for k in ("monthly_volume", "cpc_usd")):
            raise WorkflowError("趋势热度不能冒充精确月量或 CPC。")
        if e["basis"] == "free_tool_range":
            if e.get("monthly_volume") is not None or not isinstance(e.get("monthly_volume_range"), str):
                raise WorkflowError("免费档位应记录 monthly_volume_range，不能写成精确月量。")
    if e["source_type"] in ("user_trial", "product_test"):
        for field in ("input_description", "baseline", "actual_output"):
            if not e.get(field):
                raise WorkflowError("执行证据缺少 " + field)
        if e.get("executed") is not True:
            raise WorkflowError("未执行测试不能作为实际结果。")


def validate_assessment(a, evidence, selected):
    if not isinstance(a, dict) or a.get("group_id") not in selected:
        raise WorkflowError("评估只能对应已选择的词组。")
    checks = a.get("checks")
    if not isinstance(checks, dict) or set(checks) != set(DIMENSIONS):
        raise WorkflowError("评估必须分别记录需求、空间、获客、付费、实现五项。")
    for dimension, check in checks.items():
        if not isinstance(check, dict) or check.get("status") not in ("supported", "refuted", "unknown"):
            raise WorkflowError("判断状态只能是 supported/refuted/unknown。")
        if not isinstance(check.get("reason"), str) or not check["reason"].strip():
            raise WorkflowError("每项判断都需要理由。")
        refs = check.get("evidence_ids", [])
        if not isinstance(refs, list) or any(r not in evidence for r in refs):
            raise WorkflowError("判断引用了不存在的证据。")
        sources = [evidence[r] for r in refs]
        if any(a["group_id"] not in s["group_ids"] for s in sources):
            raise WorkflowError("不能用另一词组的证据支持当前组。")
        if check["status"] == "unknown":
            continue
        if not sources or any(s["read_status"] not in ("full", "provided_file") or s["source_type"] == "synthetic" for s in sources):
            raise WorkflowError("确定性判断必须引用已读取且非合成的原始证据。")
        types = {s["source_type"] for s in sources}
        needed = {
            "demand": {"user_problem", "user_trial", "verified_transaction"},
            "gap": {"official_product", "product_test", "user_trial"},
            "acquisition": {"browser_serp"},
            "monetization": {"official_pricing", "buyer_self_report", "verified_transaction", "user_trial"},
            "feasibility": {"technical_doc", "product_test", "user_trial"},
        }[dimension]
        if not types.intersection(needed):
            raise WorkflowError(NAMES[dimension] + "判断的证据类型不足，不能用其他指标顶替。")
        if dimension == "acquisition" and any(s.get("complete") is not True for s in sources if s["source_type"] == "browser_serp"):
            raise WorkflowError("部分排名记录不能给出确定的获客判断。")
    if not isinstance(a.get("counterarguments"), list) or not a["counterarguments"]:
        raise WorkflowError("评估必须记录反证或明确未完成的反证检查。")


def merge_bundle(data, bundle, store):
    require_selection(data)
    if not isinstance(bundle, dict) or not set(bundle).issubset({"evidence", "assessments"}):
        raise WorkflowError("证据包只接受 evidence 与 assessments。")
    result = copy.deepcopy(data)
    selected = set(data["selection"]["group_ids"])
    mapping = {e["id"]: e for e in result["evidence"]}
    rows = bundle.get("evidence", [])
    if not isinstance(rows, list):
        raise WorkflowError("evidence 应为列表。")
    for row in rows:
        row = copy.deepcopy(row)
        validate_evidence(row, store, selected)
        if row["id"] in mapping and row != mapping[row["id"]]:
            raise WorkflowError("证据 id 已存在且内容不同；修订时使用新 id。")
        mapping[row["id"]] = row
    result["evidence"] = list(mapping.values())
    for e in mapping.values():
        if e["source_type"] != "keyword_metric" or e["read_status"] not in ("full", "provided_file"):
            continue
        if str(e["market"]).upper() != result["profile"]["market"]:
            raise WorkflowError("词量证据的地区与本轮不一致。")
        for row in result["keywords"]:
            if row["keyword"] == e["keyword"].strip().lower() and set(e["group_ids"]).intersection(row["group_ids"]):
                if e["basis"] != "trend_relative":
                    for key in ("monthly_volume", "monthly_volume_range", "cpc_usd", "difficulty"):
                        row[key] = e.get(key)
                    row["metrics_source"] = {"evidence_id": e["id"], "retrieved_at": e["retrieved_at"], "basis": e["basis"]}
    incoming = bundle.get("assessments", [])
    if not isinstance(incoming, list):
        raise WorkflowError("assessments 应为列表。")
    assessments = {a["group_id"]: a for a in result["assessments"]}
    for a in incoming:
        validate_assessment(a, mapping, selected)
        assessments[a["group_id"]] = a
    result["assessments"] = list(assessments.values())
    # Revalidate retained assessments too: no evidence update can silently weaken them.
    for a in result["assessments"]:
        validate_assessment(a, mapping, selected)
    return result


def decision(assessment):
    if not assessment:
        return "证据不足"
    states = [assessment["checks"][d]["status"] for d in DIMENSIONS]
    if "refuted" in states:
        return "暂不建议做"
    if all(s == "supported" for s in states):
        return "值得做下一步小验证"
    return "证据不足"


def audit(data, store):
    errors = []
    for q in data.get("queries", []):
        try:
            store.local_file(q.get("artifact"))
        except WorkflowError as exc:
            errors.append(str(exc))
    selected = set((data.get("selection") or {}).get("group_ids", []))
    mapping = {}
    for e in data.get("evidence", []):
        try:
            validate_evidence(copy.deepcopy(e), store, selected)
            if e["id"] in mapping:
                raise WorkflowError("证据 id 重复。")
            mapping[e["id"]] = e
        except (WorkflowError, TypeError, KeyError) as exc:
            errors.append(str(exc))
    for a in data.get("assessments", []):
        try:
            validate_assessment(a, mapping, selected)
        except (WorkflowError, TypeError, KeyError) as exc:
            errors.append(str(exc))
    if data.get("phase") in ("selected", "verified") and not selected:
        errors.append("验证阶段缺少用户选词记录。")
    return errors
