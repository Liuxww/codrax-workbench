# A16 — G02-EXTERNAL-CASES-R2-REVIEW

状态：独立复验已交付；VERSION=revise，PLATFORM局部=accepted_staged；真实原生及公共候选绑定=needs_evidence。未集成、未发布。

## 固定输入与范围

- VERSION-R2 delivery：`621dc2fbf417fe502ef0ff8cc42d1207a16418adc29e409176f28e1c99dd35eb`。
- PLATFORM-R2 delivery：`8878d42711454a0835531de57ca13b24c5819bb931069fe87803b3addf109a74`。
- 原独审 delivery：`d03ee993243eafe0541d032d6fc1031acf8a7d5acbf1d0c839b5b7a679e0b4f1`。
- 仅复核原8项（含VERSION-E1）；两作者74/40文件、stop与delivery/handoff双绑定均匹配。未改作者、RS2、脏树业务源码、原台账、公共测试或业务冻结基线。

## 产物与裁决

独占根：`outputs/sprint-20261018-a16/external-cases-r2-review/`。
主报告 `review.md`，结构化 `review.json`，接收清单 `delivery.json`（完整files字典），`writer-status.json`绑定本交接和delivery。

原项：VERSION-R1/R3、PLATFORM-R1/R2与R3局部修复可接收为staged。VERSION-R4及PLATFORM公共绑定仍归领航/A01，缺真实候选不得放宽guard。VERSION-E1资产门局部证据已补，但原生恢复及全量输出一致性仍待验。

唯一主要返修：V07的合法fixture只有count=3，第二prior run没有metrics；`history_cohort_expectations`将无cohort成员的run叫zero；新零值测试只检查expected布尔。独审通过正式 `validate_metric` / `read_metric_bundle` 实际证明count=0可准入。需作者追加真实零值输入并通过正式metrics参数进入历史结果，断言零是measured、缺失是unavailable、零分母不产出比率；保留现有非零/缺失证据和原场景。不得只调sample计数或伪造analysis。

审计附注：v2 supersedes中的3ae8f051...实际是共同G02 seal，VERSION-v1实际freeze为8cc543b6...；原v1物理不变，后续修订宜改清字段命名。full-resume宽异常捕获不能证明指定source snapshot拒绝原因，实跑需核精确错误。

## 接口与真实执行

- VERSION原生入口仍是正式 `create_run → analyze_run → native_unit`，8组未运行。操作已实际从 `acquisition_metadata.prepared_local_tools` 送达import manifest；原生逐帧匹配未在本审运行。
- PLATFORM `_execute → verify_native_outcome → _save_outcome/_load_outcome → analysis → trace_result/mode_result`已在测试适配器接通；实际纯IO存盘/解包/身份错误拒绝执行，fabricated envelope仅为测试输入。
- Fence字段读取 `windows[].frame_decision.present_fence_gap`；focus缺失读取 `external_frame_resolution`，与生产C++写入字段核对。无root cause计算移回Python。
- 新guard覆盖286个Python/report源的前后漂移，候选原生全闭包与outer delivery/corpus的公共绑定尚待领航/A01，不是允许任意candidate。

## 实际检查

- VERSION隔离副本31/31通过，9.87s；保留原20测试函数。
- PLATFORM首轮24检查20通过、4个Windows TemporaryDirectory WinError5；原样重试仍4环境失败，收据保留，不改ACL。
- 在自有普通mkdir临时上下文运行相同4个函数全部通过（明确IO环境适配，非原环境全通过）；包括18份正式request装配及真实保存/读取8种拒绝反例。
- PLATFORM实际Python提交/校验5通过，19原生/投影prepared；286源与4冻结输出前后无漂移。
- VERSION原44文件与8业务输出不变；v2 45封存文件匹配、25源精确匹配；35/36 raw不变，V03仅添加右边界排除帧53。PLATFORM16原输入与4业务输出不变、24case与原15检查保留。
- native builds/loads/calls=0；没有旧DLL、HTTP、服务、真实Trace或业务应用操作。

## 剩余与责任人

1. VERSION外部作者：V07定点返修；原封存及本轮revise记录保留。
2. 领航/A01：公共绑定、后续新库及8/19原生接收；不批准bool跳过源漂移。
3. 后续独立验证者：真实恢复资产/原生完整结果/成本，精确full-resume拒绝原因；工程准备通过不等于用户业务验收。
4. 原环境4项临时目录权限失败仍存在；本审只提供独立普通IO补证，不改ACL。

本任务已停止写入；无自动后续派发。完整摘要与检查限于本交接和独占目录，无新增台账。
