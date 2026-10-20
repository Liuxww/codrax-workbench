# O05-NORMAL-HISTORY：将正常对照和历史反证落实到 C++

这是业务实现任务，不是研究或单独写测试。先读本目录README、AGENTS、work-items O05、
design-addendum D13/D14、架构契约及唯一ledger。只服务丢帧和启动。
当前5小时可验证候选仍由A01集成；本任务属于下一批独立开发，不改其构建输入。

## 固定输入及所有权

- O04已审规则：`outputs/sprint-20261018-a06/o04/rev3/staged/native/unit_cross_frame_opportunities.cpp`，
  SHA `3395bbc20235f7d4b72b0fa43f2829246e7b27e08d36d574cc6d5b01963db9f3`；
  原头 `outputs/sprint-20261018-a06/o04/staged/native/unit_cross_frame_opportunities.h`，
  SHA `53ac1a71da9641383488c0aec262b01683a5bdade1ac5697d2f62b396abd1c21`。
- H02修订 `outputs/sprint-20261018-a04/h02/rev2/delivery.json`，
  SHA `b6737008c7cb1b4dabadb4148ca13ddae3f520b020ee3e9e9ba3973d7426268a`；
  独审 `outputs/external-cooperation/G02-H02-R2-REVIEW/delivery.json`，
  SHA `37692dd0b9b4254bff24484b06763ec645df2d51a83d5eb07be3af4cd40d4663`。
- 集成参考 `outputs/sprint-20261018-a01/batch-integration-prep/rev4-v05/delivery.json`，
  SHA `6d5ec102b3327ecbe447308ed81676b2515949ee136724a324b9f41f85ad5a1c`。
  M03/U02及原机会字段从这些真实生产者核取，不手造另一个人口。

只写 `outputs/external-cooperation/O05-NORMAL-HISTORY/` 和
`docs/agent-tasks/sprint-20261018/A06-O05-NORMAL-HISTORY-handoff.md`。
独占新模块镜像 `native/unit_opportunity_validation.cpp/.h` 及独占测试。
O04/H02/U02/analysis_unit/unit_population/build_native只给精确接线patch，
不直接改它们、公共头、RS2或正式源码；公共集成仍A01。不要接O06或方案生成。

## 必须实现的业务

1. 在C++消费真实O04候选、U02正常/异常工作摘要、可选M03/H02冻结对照，
   以已有来源/执行/操作/工作身份建立有界索引，避免全量两两比较。
   检查相同工作种类、有效输入、负载、冷热状态、版本和事实能力是否可比。
2. 分开“模式存在”和“该模式为异常特有”两个主张。正常样本存在同模式可反驳后者，
   不能抹掉已证实的重复执行/物理依赖。发现其他机制不构成本机制反证；
   只有针对当前必要条件的完整检查才能把候选判refuted。
3. 缺正常人口、工作量/冷热状态、能力覆盖或历史测量时保持unknown/needs_evidence；
   不把未测样本算正常或0。拆开次数、CPU成本和等待，不用墙钟代替Running。
   同测量而规则/知识变化记interpretation_changed，不声称性能退化。
4. 复用cross-frame-opportunities/1及原candidate_id、pattern_id、直接证据和影响口径。
   G00核准的附加字段为可选`comparison_evidence`：validator_revision、claim、status、
   comparison_ref、comparability、coverage、evidence_refs、missing、interpretation_changed。
   coverage含eligible/examined/unknown/omitted/complete，未知数量为null。
   status明确区分supported_pattern/needs_evidence/refuted/not_evaluated；
   该字段的反证不得自动覆盖原候选“模式存在”的状态。
5. 以借用只读视图/引用传参，不搬Trace或重复解析。host传入真实typed prepaid、
   返回自身reservation；不从保存JSON造授权，不提高现有共享预算或添加用户配置。
   预算/取消/未检查项明确，完成顺序和输入顺序不改变规范结果。
6. 交实际接入discover/reduce之后、compose/save之前的精确调用补丁。
   unit/global人口、对照引用和重复收据要分开；报告阶段不重新调查。
   保存读回只装配新附加字段，Python不得实现对照/反证算法。

## 验收与交付

实际C++正反例：同负载正常反例、不同负载不可比、缺覆盖、真实必要条件反证、
另一机制并存、零测量与缺测量、策略变化、重复输入、乱序、预算和取消。
有直接证据但无基线的候选仍保留；旧首根因/计数/异常人口/基线不改。

先写简短实际函数/字段映射即实现，不先产长篇研究。允许在自己的冻结复制目录内
编译并执行最小原生TU，实际链接新模块；保持O3/Werror，不用桩重写算法冒充。
不得编译产品整库、加载旧/默认DLL、改正式源码或服务；整库新候选由A01统一。
无法局部构建则如实prepared_not_run，不能用Python测试代替。
交源码、精确patch/前后SHA、真实命令/结果和局部成本；不生成大量重复协调材料。
按README交delivery/files字典、独占handoff、stopped双SHA即停写。后续由独立会话验收。
