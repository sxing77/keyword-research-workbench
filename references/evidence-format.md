# 证据包格式

顶层只有evidence与assessments两个列表。evidence-template生成全unknown评估，不生成假证据。校验器检查文件、哈希、关联和来源类型；不能独立证明内容真实或判断正确。

## evidence字段

| 字段 | 要求 |
|---|---|
| id | 本轮唯一非空；修改已入库内容时用新id |
| group_ids | 已选组号列表 |
| source_type | user_problem / official_product / official_pricing / buyer_self_report / verified_transaction / browser_serp / keyword_metric / product_test / technical_doc / user_trial / synthetic / vendor_claim / researcher_note |
| url | 实际读取的HTTP(S)来源；本地材料可不填 |
| artifact | 本轮目录内相对路径；full/provided_file必填 |
| source_date | 发布/更新时间，ISO日期；未知null |
| retrieved_at | 实际读取时间，ISO格式 |
| read_status | full / excerpt_only / unavailable / provided_file |
| observation | 实际观察；转述和研究者推断需分清 |
| artifact_sha256 | 导入时计算；之后改文件会被检查发现 |

摘要不能支持确定性判断；synthetic不能支持市场判断。价格页只证明公开报价，GitHub/域名仅是辅助线索。

## assessments字段

每项需要reason及evidence_ids。模板结构：

```json
{
  "group_id": "G001",
  "checks": {
    "demand": {"status":"unknown","reason":"尚未读取用户原文","evidence_ids":[]},
    "gap": {"status":"unknown","reason":"尚未核对当前替代","evidence_ids":[]},
    "acquisition": {"status":"unknown","reason":"尚未核对真实排名","evidence_ids":[]},
    "monetization": {"status":"unknown","reason":"尚未核对收费对象","evidence_ids":[]},
    "feasibility": {"status":"unknown","reason":"尚未评估运行成本","evidence_ids":[]}
  },
  "counterarguments": ["尚未完成反证检索"],
  "next_step": "先补齐决定性原文。"
}
```

确定性status为supported或refuted，必须引用本组已完整读取且非合成的证据。五项分别要求：

- demand：user_problem / user_trial / verified_transaction。
- gap：official_product / product_test / user_trial。
- acquisition：browser_serp。
- monetization：official_pricing / buyer_self_report / verified_transaction / user_trial。
- feasibility：technical_doc / product_test / user_trial。

五项全部supported才建议下一步小验证；任一refuted为暂不建议做；其余为证据不足。字段达标只是结构门槛，研究者仍要复核材料是否支持判断、来源是否独立，不生成成功率。

## 排名、指标及执行证据

browser_serp需要collection_method="browser"、query、market、language、complete=true（确实完成观察才填写）、results列表。每项含实际position（1–20）与url，不补位。部分排名不支持确定获客判断。程序校验元信息，无法自动证明采集方式，须保留页面/截图供复核。

keyword_metric需要keyword（与词表完全一致）、market和basis：

- free_tool_range：monthly_volume=null，monthly_volume_range为页面原样档位，如100-999。
- tool_estimate：monthly_volume、cpc_usd、difficulty为有限非负数或null，并说明来源口径。
- trend_relative：observation记录相对热度，monthly_volume/cpc_usd必须null。

地区必须一致；只回填本组精确匹配词；同义表达不累加搜索量。

product_test/user_trial需executed=true、input_description、baseline、actual_output及真实产物。没有执行的测试不能记录实际效果。构造输入应标synthetic，不得改类型冒充真人试用；节时、复用、付款未测时保留未知。
