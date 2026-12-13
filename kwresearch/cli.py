"""Lightweight 3-command CLI: radar (free 15s scan), domains (RDAP age check), paid-volume (opt-in)."""

import argparse
import json
from pathlib import Path

from .paid import fetch_paid_volume
from .radar import check_domains, run_radar
from .report import export_radar
from .transport import HttpClient, RadarError


def _read_lines_or_json(path: str) -> list:
    raw = Path(path).read_text(encoding="utf-8-sig").strip()
    if raw.startswith("["):
        data = json.loads(raw)
        if not isinstance(data, list):
            raise RadarError("JSON 文件内容必须是数组。")
        return data
    return [line.strip() for line in raw.splitlines() if line.strip() and not line.strip().startswith("#")]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="轻量英文关键词与工具站雷达：免费快扫（radar）、域名站龄批查（domains）、可选付费查量（paid-volume）。"
    )
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("radar", help="免费快扫：Suggest 意图扩词 + 噪点清洗 + 官方 RDAP 域名空位/站龄 + GitHub 90天热度")
    c.add_argument("--run", required=True, help="本次输出目录（如 runs/my-topic-2026-12-13）")
    c.add_argument("--seed", action="append", default=[], help="英文词根，可重复传入（1-8个）")
    c.add_argument("--seeds-file", help='词根文件（JSON数组如 [{"seed":"...","label":"中文名"}] 或每行一个词根）')
    c.add_argument("--prompt", default="", help="可选：本次方向简述")
    c.add_argument("--market", default="US", help="两位地区代码，默认 US")
    c.add_argument("--language", default="en", help="语言代码，默认 en")
    c.add_argument("--tlds", default="com,ai", help="要探测的域名后缀，逗号分隔，默认 com,ai")
    c.add_argument("--domain-limit", type=int, default=4, help="每个词根组额外探测几个高意图词域名（0-15），默认 4")
    c.add_argument("--no-github", action="store_true", help="跳过 GitHub 90 天热度查询")

    d = sub.add_parser("domains", help="批量查询域名注册日期、站龄与 Tranco 全球流量层级（支持直接传完整 URL）")
    d.add_argument("--domain", action="append", default=[], help="域名或完整 URL，可重复传入")
    d.add_argument("--file", help="每行一个域名/URL 或 JSON 数组文件")
    d.add_argument("--no-traffic", action="store_true", help="跳过 Tranco 免费流量排名查询")
    d.add_argument("--out", help="可选：保存 JSON 结果到文件")

    v = sub.add_parser("paid-volume", help="可选付费查量/整站流量估算（仅在用户明确授权通道和预算后使用）")
    v.add_argument("--provider", choices=("glasser", "dataforseo"), required=True)
    v.add_argument("--budget-usd", required=True, help="本次最高预算（美元）")
    v.add_argument("--auth-note", required=True, help="记录用户明确授权付费的原话或说明")
    v.add_argument("--kind", choices=("volume", "overview", "traffic"), default="volume")
    v.add_argument("--keyword", action="append", default=[], help="英文关键词（kind=traffic 时传域名），可重复传入")
    v.add_argument("--keywords-file", help="每行一个词/域名或 JSON 数组文件")
    v.add_argument("--env-file", help="可选：显式指定 .env 凭证文件")
    v.add_argument("--out", help="可选：保存结果 JSON 到文件")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    client = HttpClient()
    try:
        if args.command == "radar":
            seeds = list(args.seed)
            if args.seeds_file:
                seeds.extend(_read_lines_or_json(args.seeds_file))
            tlds = tuple(t.strip().lower().lstrip(".") for t in args.tlds.split(",") if t.strip())
            data = run_radar(
                seeds,
                prompt=args.prompt,
                market=args.market,
                language=args.language,
                tlds=tlds,
                domain_limit=args.domain_limit,
                include_github=not args.no_github,
                client=client,
            )
            files = export_radar(data, args.run)
            summary = {
                "run": str(Path(args.run).resolve()),
                "files": files,
                "valid_keywords": sum(1 for k in data["keywords"] if not k["is_noise"]),
                "noise_keywords": sum(1 for k in data["keywords"] if k["is_noise"]),
                "groups": [
                    {
                        "id": g["id"],
                        "label": g["label"],
                        "seed": g["seed"],
                        "valid_count": g["valid_count"],
                        "top_keywords": g["top_keywords"][:5],
                        "available_domains": g["available_domains"],
                        "very_new_domains": g["very_new_domains"],
                        "github": (g["github"] or {}).get("heat_label") if g.get("github") else None,
                    }
                    for g in data["groups"]
                ],
                "failed_queries": len(data["query_summary"]["failed"]),
            }
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0

        if args.command == "domains":
            targets = list(args.domain)
            if args.file:
                targets.extend(_read_lines_or_json(args.file))
            if not targets:
                raise RadarError("请通过 --domain 或 --file 提供至少一个域名或 URL。")
            results = check_domains(targets, client=client, include_traffic=not args.no_traffic, tranco_delay=1.1)
            output = {
                "total": len(results),
                "very_new_60d": sum(1 for r in results if r["bucket"] == "very_new_60d"),
                "new_1y": sum(1 for r in results if r["bucket"] in ("very_new_60d", "new_1y")),
                "available": sum(1 for r in results if r["bucket"] == "available"),
                "in_tranco": sum(1 for r in results if r.get("tranco_rank") is not None),
                "domains": results,
            }
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0

        if args.command == "paid-volume":
            keywords = list(args.keyword)
            if args.keywords_file:
                keywords.extend(_read_lines_or_json(args.keywords_file))
            result = fetch_paid_volume(
                keywords,
                provider=args.provider,
                budget_usd=args.budget_usd,
                auth_note=args.auth_note,
                kind=args.kind,
                env_file=args.env_file,
                client=client,
            )
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

    except (RadarError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc), "command": args.command}, ensure_ascii=False))
        return 1
    return 0
