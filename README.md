# Keyword Research Workbench

将免费扩词、需求证据研究与可选付费查量接成两轮对话。Python 3.10+，零第三方运行时依赖。对话入口为[SKILL.md](SKILL.md)，程序入口为scripts/research.py。

第一轮返回完整词池和精选需求组，等待用户；第二轮记录用户选择后才验证。默认免费，即使环境已有密钥也不会自动付费。

## 对话使用

让Agent读取本项目SKILL.md，然后说：

> 用这个Skill研究YouTube字幕提取工具，先免费扩词，给完整词池和精选组，等我选后再验证。

Agent负责理解提示词、提炼英文词根和阅读原文；Python负责采集、状态、预算、证据校验和导出。没有隐藏的模型API调用，也没有把规则扩词包装成自动需求验证。

项目已包含Skill入口和agents元信息，放在D:\skillhub；不自动改动宿主全局技能目录或其他项目。

## 命令行

从项目目录运行，也支持脚本绝对路径：

```powershell
python scripts/research.py expand --run runs/youtube-demo --prompt "YouTube字幕工具，先免费扩词" --seed "youtube transcript" --seed "youtube subtitle downloader" --seed "youtube transcript api"
```

生成run.json、可排序筛选的keywords.html、Excel可读keywords.csv、report.md和evidence/中的原始响应。成功无结果与网络失败分别记录；研究假设、真实联想、疑似偏题分别标注。默认精选最多6组，继续时验证的最多3组在首轮报告中明示。

此时停止等待第二轮。用户说“验证第一和第三组，免费”后：

```powershell
python scripts/research.py select --run runs/youtube-demo --groups G001,G003 --message "验证第一和第三组，免费"
python scripts/research.py verify --run runs/youtube-demo
python scripts/research.py plan --run runs/youtube-demo
```

免费verify只探测域名登记和GitHub信号，输出研究计划。Agent继续阅读用户原文、真实排名、竞品和技术资料，完成证据核查。浏览器不可用则保留获客缺口，不把搜索工具名次写成真实排名。

把实际来源摘录、截图、测试输出放到本轮evidence/，填写证据包：

```powershell
python scripts/research.py evidence-template --run runs/youtube-demo --out runs/youtube-demo/evidence-bundle.json
python scripts/research.py import-evidence --run runs/youtube-demo --file runs/youtube-demo/evidence-bundle.json
python scripts/research.py check --run runs/youtube-demo
python scripts/research.py report --run runs/youtube-demo
```

模板初始全unknown，不是市场证据。[证据格式](references/evidence-format.md)解释字段及判断条件。结果区分值得做下一步小验证、暂不建议做、证据不足。检查通过不证明来源真实或商业成立。

## 可选付费

先取得第二轮的明确授权，再记录通道和本轮总预算。命令示例本身不是用户授权，“继续”不代表允许收费。

```powershell
python scripts/research.py authorize-paid --run runs/youtube-demo --provider dataforseo --budget-usd 1.00 --message "用户本轮明确授权的原话"
python scripts/research.py metrics --run runs/youtube-demo --kind volume --reserve-usd 0.10
```

支持DataForSEO和Glasser兼容网关；凭证来自环境变量或明确指定的--env-file。详见[付费通道与预算](references/paid-providers.md)。本次开发未做真实收费联调；付费分支使用mock契约测试，免费联网测试不读取付费凭证。

## 恢复与测试

```powershell
python scripts/research.py status --run runs/youtube-demo
python -B -m unittest discover -s tests -v
```

状态和花费均绑定本轮目录，不依赖shell工作目录。并发写入由.run.lock阻止；异常退出后先确认原进程已结束再移除中断锁，未结算账单不会因删锁消失。

首版入口为Agent对话和CLI，结果为离线交互HTML，没有本地HTTP工作台或后台队列。来源与复用边界见[PROVENANCE.md](PROVENANCE.md)。
