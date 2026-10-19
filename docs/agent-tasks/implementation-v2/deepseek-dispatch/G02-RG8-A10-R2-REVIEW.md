# G02-RG8-A10-R2-REVIEW：六项研究返修独立复审

先完整读本目录README。你必须与A10作者分离；只审F01/F03/R02/R03返修与R05/P05补证，
不重复RP01–RP32初始探索，不重写原RG8裁决，不激活在线规则。

## 固定输入

- `docs/agent-tasks/sprint-20261018/A10-RG8-revision.md`：
  `0bad69ce73927ff295bcf8122d2464093f1c8a2a4e84ba84071fdf3b02120978`。
- `docs/agent-tasks/sprint-20261018/A10-RG8-costs.md`：
  `f171812dc31bdeb212b31c4cf20e350fb512db4b3f998dd890ce73f7e8fffb32`。
- `outputs/sprint-20261018-a10/rg8-revision/final-check.json`：
  `5d474cf16f7491cb6304395103b46ef66c4e598ea1f79a76f037d2bc4cb60114`。
- 同目录source-receipts.json：`97bdbc202b2eae31105fd6fd3a1239249d81e3ba2fcaaff415bed34bb56e53f0`；
  probe-receipt.json：`8216fa144141d2185bc30be569dc543b830b6bc4dd129d1dc9943513f92fd922`。
- 原 `research-reviews/RG8.md/json`、A10-RG8-intake及固定source-anchors/symbol-inventory/counterexample-contract。

## 独占输出

只写 `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/` 和
`docs/agent-tasks/sprint-20261018/A16-RG8-A10-R2-review-handoff.md`。
交review.md/json、逐项裁决及必要独立元数据检查；不写原RG8、研究库/注册表、作者材料或产品。

## 必审内容

对照原revise/needs_evidence，逐项判断新增固定源码/发射控制流/版本是否真的补齐；
核正文与commit/path/blob/实际bytes，缺原文不能由作者自报或final-check.passed代替。
32份来源/42符号只是覆盖清单，不是32机制已实现。平台/构建映射不足须留unknown。

- ImageDecoder准备/早失败与实际上传边界不可混为整段上传。
- IRQ/shared handler/名字、端点、调度语义按固定实际发射核对，不把缺记录判无中断。
- 两路regex生命周期与准入规则分开；共享字符串表不自动消除每次构造成本，也不能改旧匹配。
- marker次数不充当完整业务执行数来算单位成本；必要正常/负例与不适用分别记录。
- 成本核包含对象、容量、候选池/来源池及高基数字符串，分别说明宿主/目标ABI。
  作者的96B/16B和1024行三组数据只在实际测量范围成立，不能继续称总量≤192B。

本阶段只查已有收据/源码与可执行纯元数据校验，不运行exe、不重编译产品/探针。
对尚需新原生/设备证据给精确要求，不伪造复测。不因研究准入就产生确定根因或可省时长。
分别给accepted/revise/needs_evidence和limited accepted_scope、精确可实施消费者与未决接口。
原研究、代码、工程验证、发布及真实收益分开；无修改业务代码的授权。
按公共协议密封并停写，领航核验后交A17登记及原实现owner，不自行实施。
