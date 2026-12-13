# 来源与轻量化重组说明

本仓库为本地独立实现，不修改上游仓库。2026-12-13 从重型两轮审计状态机瘦身为**轻量三入口工作台**（入口 A 发散 / 入口 B 免费快扫 / 入口 C 竞品拍板），仅保留 3 个核心 CLI 命令（`radar` / `domains` / `paid-volume`）。

| 来源 | 本地参考位置 | 吸收的精华 |
|---|---|---|
| MicroSaaS Keyword Radar / Albert0919 | `D:\skillhub\microsaas-keyword-radar` | 意图后缀并发扩词、品牌词提醒、官方 RDAP 域名站龄探测与 GitHub 90 天热度交叉印证；MIT 许可保留在 `third_party/microsaas-keyword-radar.LICENSE`。 |
| English Keyword Research | `D:\giteeWorkspace\english-keyword-research` | 没目标时的真实痛点发散思路（社区求助、差评缺口、平台规则变化、工具站目录）与“不编造数据、区分真实需求与假设”的核查底线。 |
| Money Keywords | `D:\giteeWorkspace\money-keywords` | 近期新东西信号漏斗、谷歌前 20 名看 1 年内新站专门页、对标站定价与 sitemap 拆解、10 分制 Go/No-Go 拍板标准，以及可选 Glasser/DataForSEO 付费查量。 |
