# 来源与融合范围

创建日期：2026-11-30。独立本地融合实现，不修改三个来源仓库，不代表上游作者发布联合版本。

| 来源 | 本地版本 | 采用内容 |
|---|---|---|
| MicroSaaS Keyword Radar / Albert0919 | D:\skillhub\microsaas-keyword-radar，02b8c01 | 采用意图后缀扩词和官方RDAP映射，重写来源追踪、错误处理及分组；MIT署名保留在third_party。 |
| English Keyword Research | D:\giteeWorkspace\english-keyword-research，基于1a34a4f的本地增强版 | 参考需求原文、替代核查、反证及分层验证，重新实现证据契约和校验器，不复制原包全文或validate_results.py。其自身也有第三方来源，不声称本项目原创其内容。 |
| Money Keywords | D:\giteeWorkspace\money-keywords，包标注1.2.0 | 参考先扩后筛、真实搜索结果、商业判断及付费查量，按官方API文档重新实现，不复制dfs.py和原包细则全文。 |

English和Money未见明确开放许可，未将其原包并入，也不为其重新授予许可。Radar衍生部分保留原MIT许可；本项目其余新代码暂未指定对外发布许可，当前按用户要求本地使用。

关键变化：第一轮awaiting_selection门槛；默认免费与付费权限分离；请求前预算预留及中断保护；未知/真实零/接口失败分开；原始响应可追溯；五项判断关联证据而不输出虚构商业评分。

第三方接口可能限流或变更契约。mock测试只证明程序在给定契约下的行为，不声明真实收费账号已联通。
