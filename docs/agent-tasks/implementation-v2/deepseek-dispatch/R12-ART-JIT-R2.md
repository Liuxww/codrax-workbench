# R12-ART-JIT-R2：原作者关闭独审反例

这是既有 JIT 任务的定点返修，不是新研究或新机制。交原 DeepSeek 作者；先读 AGENTS、原任务书、RG7/RP28.P06、原台账与以下独审。只服务丢帧和启动。

固定作者 delivery `outputs/external-cooperation/R12-ART-JIT/delivery.json` SHA `0b633e059689e6e36c410007c358b172ca8c0996edd38e4cd424cc2fbeb99f1c`；独审 `outputs/external-cooperation/G02-ART-JIT-REVIEW/delivery.json` SHA `57c28c2c38e6551a55caa6667724bfd22b2f1f847af2e88c4bd7fc3020a1fb52`，独审 handoff SHA `e64778642dde30825e0c472efa1b2b66aa1e053999680a3ce3b86cd33fd07107`。root 已核158项及明确停写。

只写 `outputs/external-cooperation/R12-ART-JIT/rev2/` 与 `docs/agent-tasks/sprint-20261018/A11-R12-ART-JIT-R2-handoff.md`。原作者/独审封版、产品、候选3、RS2、台账和冻结预期只读；公共修改交精确 delta/前后 SHA，A01唯一合入。

1. **IR01 必修**：独审两真实反例分别删除 `result.functions[0].thread_id`、同时删除 `complete/marker_complete`，仍误报15ms JIT。`slices` 默认 true / 帧线程不能充当新候选的证明。只在 JIT 窄接点保留并验证显式已知同线程、完整同步点位与 marker 完整性；缺失/非法证据留原始证据，不输出该 JIT 原因。不要全局修改其他规则的旧默认值。正常 fresh 生产者会显式提供这些字段，不夸大为全量正常输入缺字段。
2. **IR02 必修记录**：同15-finding输入实际 allocations 26538→33398（+6860），累计 requested bytes 1673726→2318823（+645097B）。旧 handoff 的2.16→2.64MB不符。保原日志并在新交接纠正，说明中间 Slice/Running vector/Candidate/merge 的成本，累计分配不等于峰值/RSS。容量拒绝前双方7次分配是既有行为，不扩大修改预算框架。
3. **IR03 最小公共接线**：A00核准沿既有 `perfsage` 无状态 helper 落 `native/art_jit_marker.h`。正式 pyproject 的 native data-files 是显式表，须交新增该头的精确 patch，不能只依赖 build_native 的glob。A01统一与其他待合注册组合，刷新新源绑定并验证安装态头文件；不新增.cpp/ABI/端点。

独占副本中实际 O3/Werror 原生复验两反例及原19项、187 strict接受集、Running并集/半开区间/同线程/取消/原首因顺序计数；不改冻结期望。正例仍能输出，缺证不支持，不加跨线程猜测。保存/报告/整库未跑如实记 prepared_not_run。给可复用独审命令与同输入局部成本；封版 files 字典、delivery/handoff SHA和 stopped，完成即停，原独审者复验。
