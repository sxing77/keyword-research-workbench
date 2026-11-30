# 可选付费通道

默认免费。authorize-paid只记录许可，metrics才查询已选组的真实联想词；范围变化撤销旧授权。不扫描其他项目.env、不自动重试失败请求、不自动换供应商。

授权默认仅包含volume；用户明确允许overview时使用authorize-paid --kinds volume,overview。允许一种查询不自动授权另一种。

## DataForSEO

环境变量DATAFORSEO_LOGIN、DATAFORSEO_PASSWORD，或明确指定metrics --env-file。首版付费仅US/en，其他市场明确拒绝。

支持[Search Volume Live](https://docs.dataforseo.com/v3/keywords_data/google_ads/search_volume/live/)（最多1000词）和[Keyword Overview Live](https://docs.dataforseo.com/v3/dataforseo_labs/google/keyword_overview/live/)（最多700词，开启点击流，关闭SERP）。不会静默截断词表。

代码预算基准：volume每批0.09美元；overview为(0.02 + 0.0001 × 词数) × 2。这是2026-11-30开发时核对的估算，非实时价格承诺；使用前检查[官方价格](https://dataforseo.com/pricing)。记录实际cost，未知不写0。

## Glasser

环境变量GLASSER_API_KEY。兼容HTTP inspect/run接口：inspect取得输入schema、报价和版本，再创建run，保存Idempotency-Key和provider_run_id，短时轮询同一运行。

只识别array/object输入以及明确USD报价；支持price_usd/price及常见USD对象字段。报价未知或超过预留时拒绝创建，不猜价格。契约变化时更新适配器，参考[官方说明](https://glasser.ai/SKILL.md)。

首版支持inline output。若返回延迟下载文件或尚未结算，保留同一运行记录，从原运行获取响应/账单后核对或导入，不创建第二个运行。本次开发未使用真实密钥，不执行收费联调；两通道只通过mock契约测试。

## 预算与中断

预算是本轮总额，Decimal运算；发请求前持久化pending预留，并用跨进程写锁避免同时花同一余额。超时/供应商未报告金额时标uncertain，禁止新付费请求；重启不释放预留。

按实际账单结算，任务失败也可能收费。实际金额超过请求预留时关闭后续付费。这里是客户端发请求前检查，不是供应商强制限价；报价变化或异常收费仍可能使账单高于预留。

脱敏回执放进本轮目录后核对原请求：

```text
python scripts/research.py reconcile --run <本轮目录> --entry-id <原请求id> --actual-usd <账单金额> --receipt evidence/<回执文件> --message <核对说明>
```

只记录账单，不退费、不重发，也不声称自动验证账单真实性。set-free关闭未来付费但保留历史账单。原始响应不保存Authorization或密钥；含隐私的运行目录不提交Git。
