"""Explicit commands: expand -> user selection -> free verification -> evidence."""

import argparse
import json
from pathlib import Path

from . import paid
from .evidence import audit, decision
from .free_sources import research_plan
from .report import export_reports
from .storage import RunStore, WorkflowError, event, read_json, write_json
from .transport import HttpClient
from .workflow import create_run, evidence_template, import_bundle, select_groups, verify_free


def parser():
    p = argparse.ArgumentParser(description="两轮关键词调研：先返回完整词池和精选组，用户选择后验证；默认免费。")
    sub = p.add_subparsers(dest="command", required=True)
    def command(name, help):
        c = sub.add_parser(name, help=help)
        c.add_argument("--run", required=True, help="本轮独立目录")
        return c
    c = command("expand", "第一轮：只扩词，结束后等待用户选择")
    c.add_argument("--prompt", required=True)
    c.add_argument("--seed", action="append", default=[])
    c.add_argument("--seeds-file", help='JSON列表，如 [{"seed":"...","label":"中文需求组"}]')
    c.add_argument("--market", default="US")
    c.add_argument("--language", default="en")
    c.add_argument("--shortlist", type=int, default=6)
    c = command("select", "记录第二轮用户选择；不自动启动验证")
    scope = c.add_mutually_exclusive_group(required=True)
    scope.add_argument("--groups", help="逗号分隔组号")
    scope.add_argument("--continue-recommended", action="store_true", help="用户说继续时，选第一轮明示的默认组")
    c.add_argument("--message", required=True, help="用户第二轮原话")
    c = command("verify", "第二轮免费探测，输出后续原文核查计划；不调用付费接口")
    c.add_argument("--tlds", default="com,ai")
    c.add_argument("--domain-limit", type=int, default=3)
    c.add_argument("--no-github", action="store_true")
    command("status", "查看阶段、组号、缺口、费用")
    command("plan", "输出用户选词范围内的免费研究计划")
    c = command("evidence-template", "生成五项未知的证据包模板，不生成伪证据")
    c.add_argument("--out", required=True)
    c = command("import-evidence", "校验证据与反证后导入")
    c.add_argument("--file", required=True)
    command("check", "核对证据文件、哈希、关联及阶段")
    command("report", "重建完整词池及验证报告")
    c = command("authorize-paid", "只记录明确的通道和本轮总预算授权，不发送请求")
    c.add_argument("--provider", choices=("dataforseo", "glasser"), required=True)
    c.add_argument("--budget-usd", required=True)
    c.add_argument("--message", required=True)
    c.add_argument("--kinds", default="volume", help="授权查量类型，默认volume；逗号分隔")
    command("set-free", "撤销后续付费权限；历史账单与未结算预留保留")
    c = command("metrics", "显式执行已授权的付费查量；无授权直接拒绝")
    c.add_argument("--kind", choices=("volume", "overview"), default="volume")
    c.add_argument("--reserve-usd", default="0.10", help="本次保守预留额，先核对供应商当前报价")
    c.add_argument("--env-file", help="可选凭证文件，不搜索其他项目或上级目录")
    c = command("reconcile", "用本地账单记录核对同一未结算请求，不重发请求")
    c.add_argument("--entry-id", required=True)
    c.add_argument("--actual-usd", required=True)
    c.add_argument("--receipt", required=True, help="本轮目录中的脱敏账单文件相对路径")
    c.add_argument("--message", required=True)
    return p


def summarize(data, store):
    return {"run": str(store.root), "phase": data["phase"], "mode": data["payment"]["mode"],
            "keywords": len(data["keywords"]), "observed": sum(k["observed"] for k in data["keywords"]),
            "selected_groups": (data["selection"] or {}).get("group_ids", []),
            "recommended_groups": [{"id": g["id"], "label": g["label"], "observed": g["observed_count"]} for g in data["groups"] if g["recommended"]],
            "default_validation_groups": data["default_validation_group_ids"], "cost": paid.accounting(data),
            "decisions": {a["group_id"]: decision(a) for a in data["assessments"]},
            "gaps": data["gaps"], "html": str(store.root / "keywords.html")}


def main(argv=None):
    args = parser().parse_args(argv)
    store = RunStore(args.run)
    client = HttpClient()
    try:
        if args.command == "expand":
            seeds = read_json(args.seeds_file) if args.seeds_file else args.seed
            data = create_run(store, client, prompt=args.prompt, seeds=seeds,
                              profile={"market": args.market.upper(), "language": args.language.lower()}, shortlist=args.shortlist)
            result = summarize(data, store)
        else:
            with store.lock():
                data = store.load()
                result = None
                if args.command == "select":
                    groups = data["default_validation_group_ids"] if args.continue_recommended else [g.strip() for g in args.groups.split(",") if g.strip()]
                    select_groups(data, groups, args.message)
                elif args.command == "verify":
                    verify_free(data, store, client, tlds=tuple(t.strip().lower().lstrip(".") for t in args.tlds.split(",")),
                                domain_limit=args.domain_limit, include_github=not args.no_github)
                elif args.command == "import-evidence":
                    data = import_bundle(data, store, read_json(args.file))
                elif args.command == "authorize-paid":
                    paid.authorize(data, provider=args.provider, budget=args.budget_usd, message=args.message,
                                   kinds=[x.strip() for x in args.kinds.split(",") if x.strip()])
                elif args.command == "set-free":
                    data["payment"].update(mode="free", authorization=None)
                    event(data, "set_free")
                elif args.command == "metrics":
                    try:
                        result = paid.paid_metrics(data, store, client, kind=args.kind, reserve_usd=args.reserve_usd, env_file=args.env_file)
                    except WorkflowError:
                        # Billing can settle even when the data task fails; do not leave a stale zero-cost report.
                        export_reports(store.load(), store)
                        raise
                    result = {"cached": result["cached"], "entry_id": result["entry_id"], "keywords": len(result["metrics"]), "cost": paid.accounting(data)}
                elif args.command == "reconcile":
                    paid.reconcile(data, store, entry_id=args.entry_id, actual_usd=args.actual_usd, receipt=args.receipt, message=args.message)
                elif args.command == "evidence-template":
                    if Path(args.out).exists():
                        raise WorkflowError("目标模板文件已存在，请指定新文件以保留已写证据。")
                    write_json(args.out, evidence_template(data))
                elif args.command == "plan":
                    from .storage import require_selection
                    require_selection(data)
                    result = research_plan(data)
                elif args.command == "check":
                    errors = audit(data, store)
                    print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False))
                    return 1 if errors else 0
                if args.command not in ("status", "plan", "evidence-template"):
                    store.save(data)
                    export_reports(data, store)
                if result is None:
                    result = summarize(data, store)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (WorkflowError, OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"error": str(exc), "command": args.command}, ensure_ascii=False))
        return 1
