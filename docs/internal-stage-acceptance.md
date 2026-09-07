# 内部实现分阶段黑盒验收

> 旧专项验收参考，非当前 R1 门禁。旧文件导出、模型次数和审计标识要求不覆盖用户新约定；仅在重新核对并发布对应阶段后使用。当前验收见 internal-r1-adaptation.md。

## 强制规则

每个阶段完成后，Codax Engineering必须增加并运行内部自动化测试。测试必须调用该阶段的真实生产入口，并将结果导出为：

```text
codax_engineering/artifacts/perfsage-acceptance/stage0.json
...
codax_engineering/artifacts/perfsage-acceptance/stage7.json
```

禁止人工填写验收JSON、在测试中直接写死PASS、绕过生产入口构造期望结果。验收JSON只能由测试根据真实返回值生成，并保留内部测试命令、退出码和用例日志。涉密正文不得进入JSON，只保留脱敏ID、状态、计数、相对路径和布尔结果。

每阶段必须同时满足：

1. Codax Engineering自己的阶段测试全部通过；
2. 在PerfSage目录运行黑盒验收器返回PASS；
3. 将测试命令、测试输出和`stageN.json`交给用户验收；
4. 未通过时停止，不执行下一阶段提示词。

统一验收命令：

```powershell
python run.py verify-internal-stage --stage N --artifacts ..\codax_engineering\artifacts\perfsage-acceptance
```

## 固定用例

| 阶段 | 必须执行的真实场景 | 黑盒产物重点 |
|---|---|---|
| 0 | 只读定位OSS、Codrax、后校验、版本匹配、版本差异、最终DataFrame、报告生成和模板 | 每个点都有真实文件与符号；`code_modified=false` |
| 1 | `formal_top3`、`empty`、`fallback_only`、`codrax_validated` | 2.1 Schema、五态可用性、来源、补位隔离、单位和JSON优先级 |
| 2 | `formal_frame`、`fallback_frame`、`model_timeout`、`hierarchy_sort` | 一帧一建议、确定性兜底、补位不聚合、五层页面 |
| 3 | `io`、`thread_state`、`lock`、`binder`、`function`、`render_stage`、`dedup` | 五态、一次批查、重复查询只执行一次 |
| 4 | 12类映射、未知类别、pending卡、verified卡 | 无第二套类别、未知降级、审核门禁 |
| 5 | 3–5个真实脱敏锚点，含命中、未找到或无权限 | 真实位置、无猜测、索引复用、不导出源码正文 |
| 6 | `internal_endpoint`、`public_endpoint_rejected`、`model_timeout`、`manifest_link` | 端点隔离、失败降级、一次模型调用、审计关联和日志安全 |
| 7 | 20帧开发集、10帧保留集 | 集合隔离、稳定性、人工可细化率、零虚构事实/源码 |

字段级判断由`perfsage.internal_acceptance.verify_internal_stage`负责。验收器失败会返回单一明确原因，内部Agent必须修复真实实现或测试数据生成逻辑，不得降低验收条件。
