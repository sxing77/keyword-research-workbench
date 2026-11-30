"""State transitions shared by the conversational skill and CLI."""

import copy

from .evidence import DIMENSIONS, audit, merge_bundle
from .expansion import expand
from .free_sources import collect_signals, research_plan
from .report import export_reports
from .storage import WorkflowError, event, now, require_selection, write_json


def create_run(store, client, **kwargs):
    with store.lock():
        if store.path.exists():
            raise WorkflowError("该目录已有调研记录，请使用新目录或继续现有轮次。")
        data = expand(store, client, **kwargs)
        data["default_validation_group_ids"] = [g["id"] for g in data["groups"] if g["recommended"]][:3]
        event(data, "expanded", query_count=len(data["queries"]))
        store.save(data)
        export_reports(data, store)
        return data


def select_groups(data, group_ids, message):
    if not isinstance(message, str) or not message.strip():
        raise WorkflowError("须记录第二轮用户原话，不允许替用户自动选择。")
    if not isinstance(group_ids, list) or not group_ids or not set(group_ids).issubset({g["id"] for g in data["groups"]}):
        raise WorkflowError("必须选择现有组号。")
    if data["selection"]:
        data.setdefault("selection_history", []).append({"selection": data["selection"],
            "assessments": data["assessments"], "evidence": data["evidence"], "signals": data["signals"]})
    data["selection_revision"] += 1
    data["selection"] = {"group_ids": list(dict.fromkeys(group_ids)), "user_message": message, "at": now()}
    data["phase"] = "selected"
    data["assessments"], data["evidence"], data["signals"] = [], [], {}
    # A different scope never inherits an earlier spending authorization.
    data["payment"].update(mode="free", authorization=None)
    event(data, "selected", group_ids=group_ids, user_message=message)
    return data


def verify_free(data, store, client, **kwargs):
    require_selection(data)
    data["signals"] = collect_signals(data, store, client, **kwargs)
    write_json(store.root / "research-plan.json", research_plan(data))
    data["phase"] = "verified"
    data["gaps"] = ["免费接口已探测；用户原文、真实排名、竞品和可行性仍需逐项读取和导入证据。"]
    event(data, "free_signals_collected")
    return data


def import_bundle(data, store, bundle):
    updated = merge_bundle(data, bundle, store)
    updated["phase"] = "verified"
    event(updated, "evidence_imported", evidence_count=len(updated["evidence"]))
    return updated


def evidence_template(data):
    require_selection(data)
    return {"evidence": [], "assessments": [{"group_id": gid, "checks": {
        d: {"status": "unknown", "reason": "尚未完成该项核查", "evidence_ids": []} for d in DIMENSIONS},
        "counterarguments": ["尚未完成反证检索"], "next_step": "先按 research-plan.json 阅读来源并保存本轮证据。"}
        for gid in data["selection"]["group_ids"]]}
