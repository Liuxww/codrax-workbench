# O05-NORMAL-HISTORY-R2：原作者定点修复正常对照与预算

交原 DeepSeek O05 会话接续，领航不接管模块内部开发。只服务丢帧/应用启动。
先读本目录 README、AGENTS、原 O05 任务书、当前原台账及以下固定独立裁决。

## 固定输入和所有权

- 原作者 `outputs/external-cooperation/O05-NORMAL-HISTORY/delivery.json` SHA
  `c98c9a2d2afeecdbce34fe908568e8ed0c336ceb256b31fb869aa8f076771f22`，原15项不改。
- 独立裁决 `outputs/external-cooperation/G02-O05-NORMAL-HISTORY-REVIEW/delivery.json` SHA
  `3b986cc72f57c5639332b3ba7e2b6b9815b6c9fec5b8ade460951199894ad0a8`；
  独立交接 `docs/agent-tasks/sprint-20261018/A16-O05-NORMAL-HISTORY-review-handoff.md` SHA
  `473f064e02b38ee3b1788ac51eb91651d1f106be3aba116e9be3dad8d16f7d64`。
  逐项位置与最小反例读该包 `review.md`、`decisions.json`、`native-run-004/`，不要猜review.json。
  独立最小TU实际27项：21通过6失败；另有实际分配探针失败，不能把exit1说成整体通过。

独占 `outputs/external-cooperation/O05-NORMAL-HISTORY/rev2/` 与
`docs/agent-tasks/sprint-20261018/A06-O05-NORMAL-HISTORY-R2-handoff.md`。
以原固定实现后像为基底，保留三类机会、原模式/直接证据、零与缺测、完整必要条件反证、
解释变化和足额幂等行为。原作者sealed、独审、正式源码、公共头、RS2、架构、ledger只读。
公共接线给精确delta及前后SHA，A01唯一合入；当前候选3不等待该下一批返修。

## 逐项关闭

1. **R01**：全局归并先改注解再检查预算，拒绝时留下未授权状态。
   作者设计并实现真实授权前置与异常/取消原子性，失败不发布半成品；不抬额度或从JSON授权。
2. **R02**：正常工作缺少语义、对照未全检查时仍晋升supported_pattern和complete。
   明确模式存在/异常特有两个主张的语义与状态；coverage逐必要条件计，未知不补0或完整。
3. **R03**：一个work落入多个合法normal scope，被最后control覆盖，排列改变判定。
   规范多scope关联与证据合成，保留所有合法归属/歧义，输入/完成顺序不改变规范结果。
4. **R04**：同Trace/执行身份不能证明有效输入、负载、冷热或版本能力等维度equal。
   只以真实已保存测量/合同认定可比；缺维度列missing，不因同批/同执行推断。
5. **R05**：分配探针新增live requested峰值123424 B，host derived仅余16384 B，
   own低报7896 B。真实核算索引/字符串/树/局部及保留副本同时存活，授权先于分配。
   明确这是分配观测而非USS；交窄typed host签名给A00/A01，不增加第二套预算系统。
6. **R06**：生产hook丢audit。沿真实execute_unit/reduce_receipts到compose/save/restore，
   保存候选逐条件覆盖、未检查/截断/取消与解释变化，报告只读；不能只修独立函数结果。
7. **R07**：设计签名与实际实现不符。同步本人handoff的真实函数/字段/异常和接线patch；
   对跨模块版本变化提领航核准，不静默兼容多个独立规则。

当前正式 `unit_population.cpp` 已是候选3 `e6ca08ac…`，原作者补丁前像 `f61edfe5…` 已漂移。
不得强套或覆盖startup/报告/预算成果；保原固定patch并额外交当前正式前像的精确rebase，
声明叠加关系。不能为了适配移除原R13/U02/V05接缝或更新冻结输出。

## 验收与密封

复放27原生契约与单列分配反例，保留旧失败。覆盖缺语义、未全检查、同执行不同冷热/负载、
重叠scope排列、其他机制并存、真实反证、未知/0、预算前置、取消/恢复与保存读回。
独审已撤回的omitted_work装配问题不重复当产品缺陷；防御性恶意输入与raw真实生产分开登记。
允许独占最小O3/Werror TU实际执行；禁止产品整库、旧默认DLL、服务变更、Python反证求解。
正式链未执行如实prepared_not_run，不用手造最终结论或作者自报替代独立验收。
按README交完整files字典、输入SHA、delta/前后像、实际命令/成本、handoff、delivery与stopped双SHA。
原独审者只复验本修订；不重写旧裁决，不宣称业务收益或整个O05完成。
