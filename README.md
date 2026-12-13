# Keyword Research Workbench（轻量三入口版）

面向个人开发者与出海工具站的**轻量英文关键词选题工作台**。Python 3.10+ 零第三方依赖，对话入口为 [SKILL.md](SKILL.md)，脚本入口为 [scripts/research.py](scripts/research.py)。

## 三个独立入口（按需切入，不强制走全程）

1. **入口 A · 无目标发散找方向**：只说“我想做工具站，没目标”，Agent 按 [references/idea-sources.md](references/idea-sources.md) 从近期新热点与真实痛点发散出 5–8 个具体窄切口与英文词根。
2. **入口 B · 15 秒免费快扫雷达（`radar`）**：一条命令并发跑完 Google Suggest 扩词 + 噪点清洗 + 官方 RDAP 域名空位/新站探测 + GitHub 近 90 天热度，生成离线可筛选的 `keywords.html`、`keywords.csv` 与 `report.md`。
3. **入口 C · 竞品、市场数据与拍板（`domains` + 可选 `paid-volume`）**：针对选出的 1–3 个词，用真实浏览器看谷歌前 20 名并用 `domains` 批量查前排站龄、拆 2–3 个对标站价格页，按 10 分制给出**值得做最小 MVP / 可备选 / 直接劝退**。

## 命令行速查（仅 3 个子命令）

### 1. 免费快扫雷达（`radar`）

```powershell
python scripts/research.py radar `
  --run runs/demo-2026-12-13 `
  --prompt "图片与视频提示词工具" `
  --seed "json video prompt" `
  --seed "pore clogging checker"
```

### 2. 批量查竞品/候选域名站龄（`domains`）

直接传入域名或从谷歌前 20 名复制的完整 URL，一键识别未注册空位、近 60 天极新站、1 年内新站与老域名：

```powershell
python scripts/research.py domains `
  --domain "https://example.com/tool" `
  --domain "mynewtool.ai"
```

### 3. 可选付费精确查量（`paid-volume`，默认不调用）

仅在用户明确授权通道与预算后使用（详见 [references/paid-providers.md](references/paid-providers.md)）：

```powershell
python scripts/research.py paid-volume `
  --provider glasser `
  --budget-usd 0.50 `
  --auth-note "用户明确授权使用 Glasser，预算 0.5 美元" `
  --keyword "json video prompt"
```

## 运行测试

```powershell
python -B -m unittest discover -s tests -v
```

来源说明与开源许可见 [PROVENANCE.md](PROVENANCE.md) 与 [third_party/microsaas-keyword-radar.LICENSE](third_party/microsaas-keyword-radar.LICENSE)。
