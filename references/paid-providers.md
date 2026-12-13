# 可选付费查量通道（`paid-volume`）

本工具默认全免费（`radar` 与 `domains` 永远免费）。只有在入口 C 中，用户**明确同意付费**并指定了通道与预算后，才调用 `paid-volume` 获取精确月搜索量与 CPC（仅支持 `US/en`）。

## 支持的两种通道

| 通道 | 适用场景 | 凭证环境变量（或 `--env-file`） | 说明 |
|---|---|---|---|
| **Glasser** | 推荐按次小额试用，免 $50 起充 | `GLASSER_API_KEY` | 先调 `/v1/endpoints/inspect` 核对报价，报价超过 `--budget-usd` 自动中止，不创建付费任务 |
| **DataForSEO 直连** | 长期大批量查量/查整站流量 | `DATAFORSEO_LOGIN` + `DATAFORSEO_PASSWORD` | 支持 `volume`（最多 1000 词，基准 ~$0.09/批）、`overview`（最多 700 词，含点击流与难度）与 `traffic`（最多 1000 个域名，批量查整站月自然流量估算 ETV） |

## 调用示例

```powershell
python scripts/research.py paid-volume `
  --provider glasser `
  --budget-usd 0.50 `
  --auth-note "用户确认使用 Glasser 查这 5 个词，预算 0.5 美元" `
  --keyword "pore clogging checker" `
  --keyword "json video prompt generator" `
  --out runs/demo/paid-volume.json
```

## 安全底线
- 必须显式传入 `--budget-usd` 与 `--auth-note`；预算低于基准估算或 Glasser 报价时直接拒绝，不发请求。
- 不自动扫描其他项目的 `.env`，仅读环境变量或显式传入的 `--env-file`。
- 网络异常或状态未完成时**绝不自动重试**，防止重复扣费；不在日志或终端输出任何密钥。
