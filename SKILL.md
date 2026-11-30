---
name: keyword-research-workbench
description: 两轮英文关键词与工具站机会研究。先根据提示词免费扩词，交付完整词池和精选需求组并等待选择；第二轮核查用户原文、替代方案、真实搜索结果和商业空间。默认免费，仅凭明确通道与预算授权启用付费查量。
---

# Keyword Research Workbench

本文件所在目录为项目根目录，程序入口是 `<项目>/scripts/research.py`，Python 3.10+标准库运行。每轮使用独立 `runs/<方向>-<日期>/`，不覆盖历史轮次。Agent负责理解自然语言和原文研究；脚本不内置模型API。

## 第一轮：扩词后等待

1. 保留原始提示词，明确任务、人群、实现能力和市场；默认US/en，缺背景时声明假设。提炼通常5–8个互补英文词根，过窄时允许更少。按实际任务扩展格式、批量、迁移、API、价格、替代等维度，不把某次行业经验固定为通用模板。
2. 保存词根JSON，例如 `[{"seed":"youtube transcript","label":"读取现有字幕"}]`。研究者整理的英文词根是待验证假设，不能冒充真实搜索词。
3. 执行：

```text
python <项目>/scripts/research.py expand --run <本轮目录> --prompt <用户原话> --seeds-file <词根JSON>
```

程序只调用免费Google Suggest，保存逐请求原始响应并生成run.json、keywords.html、keywords.csv、report.md。精确重复去重，同义表达保留，偏题词保留并标记。联想复现次数不是搜索量。

4. 读取实际产物，交付**完整词池文件＋精选需求组**。说明用户、任务、来源和疑点，区分真实联想与研究者假设。展示程序返回的default_validation_groups（最多3组）及中文名，说明只回复“继续”时验证这些组。
5. **第一轮到此停止，等待第二轮用户消息。** 不查域名、不跑GitHub、不深查竞品、不付费。不得把第一轮原话伪造为第二轮选词消息。

## 第二轮：按选定范围验证

先执行status恢复实际状态。用户改方向时重新扩词并再次等待；选词时记录原话，不偷偷扩大范围：

```text
python <项目>/scripts/research.py select --run <本轮目录> --groups G001,G003 --message <第二轮用户原话>
python <项目>/scripts/research.py verify --run <本轮目录>
```

用户只说“继续”时，用select --continue-recommended --message <原话>。select不发网络请求，并撤销旧范围付费授权。verify永远免费，不会因为已经有密钥或授权就自行查量。

verify只自动查询域名登记和GitHub活动，输出research-plan.json。**信号探测不等于完成需求验证。** 用宿主可用的免费搜索和浏览器继续完成：

- 读取用户任务原帖与必要回复，确认作者角色、时间、问题是否已解决。推广和厂商声明不作为真人需求。
- 核对官方当前功能、竞品和清单/表格/手工等简单替代，找仍未满足的具体条件。
- 在可用真实浏览器中核对Google自然结果，保留查询、地区、语言、实际名次和页面/截图。搜索工具或SERP接口顺序不能冒充排名；不补齐或重编号漏读结果。浏览器不可用时继续其他研究，获客项留未知。
- Ahrefs免费页面只记精确匹配词及地区的档位；Trends只记相对热度。档位不取中间值，趋势不伪造成精确月量。不可用就写缺口，不自动付费。
- 读竞品当前免费额度、公开价格和收费对象。价格页、购买自述、真实成交分别标注，不能互相替代。
- 按用户能力评估开发、维护、平台依赖和单位运行成本。测试前定义输入和基线，执行后保存实际输出；合成演练不写真人效果。

将决定性原文摘录、页面/截图、执行记录保存到本轮evidence/。按[证据格式](references/evidence-format.md)生成、填写、导入证据包：

```text
python <项目>/scripts/research.py evidence-template --run <本轮目录> --out <新证据包JSON>
python <项目>/scripts/research.py import-evidence --run <本轮目录> --file <证据包JSON>
python <项目>/scripts/research.py check --run <本轮目录>
```

模板初始全unknown，不制造证据。缺失项保留unknown/null，不用0代替。决定性判断重读来源，记录反证和停止条件，不硬凑推荐数。

## 默认免费与付费授权

先有第二轮选择，再有明确的通道、范围和本轮总预算授权，才能执行authorize-paid和metrics。第二轮已明确授权时记录原话执行，不重复问；没有通道或预算就继续免费研究，不替用户填写许可。密钥存在不是付款授权。

```text
python <项目>/scripts/research.py authorize-paid --run <本轮目录> --provider dataforseo --budget-usd 1.00 --message <明确授权原话>
python <项目>/scripts/research.py metrics --run <本轮目录> --kind volume --reserve-usd 0.10
```

DataForSEO直连与Glasser契约、报价和预留规则见[付费通道](references/paid-providers.md)。凭证只从环境变量或明确指定的--env-file读取，不搜索其他项目，不在聊天或日志打印密钥。本Skill不授权充值、注册、发布或联系他人。

请求前持久化预算预留。超时/费用不明时禁止新请求，不自动重试、不换供应商。保留原请求和运行编号，核对同一运行账单后再reconcile；禁止用新请求代替恢复。set-free随时关闭后续付费。

## 结果交付

report重新导出词表和报告。按需求、剩余空间、获客、付费依据、实现负担五项列支持证据、反证和未知；结论区分**值得做下一步小验证／暂不建议做／证据不足**。没有决定性证据就不能包装成通过。

对话中交代做到哪一层、仍缺什么、最小下一步及停止条件，链接HTML/CSV/报告并报实际费用。程序校验、API成功和AI复核均不代表真实用户或商业验证成功。
