# A16 O05-NORMAL-HISTORY 独立验收交接

任务：G02-O05-NORMAL-HISTORY-REVIEW；2026-10-18；只服务丢帧与启动。结论 **revise**，不接受当前固定修订合入。
本会话不是DeepSeek作者，未参与其实现；仅对固定交付独立验收。已核AGENTS、架构相关边界、
priority与原ledger所有权；RS2和A01候选3冻结保留，无跨模块修改或额外派发。

固定作者delivery SHA `c98c9a2d2afeecdbce34fe908568e8ed0c336ceb256b31fb869aa8f076771f22`，15项+5固定输入及stopped delivery/handoff双SHA均匹配；
`intake.json`保存100项输入快照，包含实际native依赖和原ledger。作者文件未写。

实际复用：C++ `validate_cross_frame_opportunities(Value&,OpportunityComparisonInputs,
ControlView,prepaid,own)` 与 `reduce_opportunity_validation`，读取O04 /1候选、U02 typed view及
depth/work摘要、H02/M03 /1冻结比较，新增字段仍`candidate.comparison_evidence`、`o05/1`。
时间/调用使用int64 ns和物理source/side/tid/call/bounds，shared derived/string仍8MiB/256KiB。
实际生产接点只是作者staged `execute_unit`和`reduce_receipts`补丁；未声称整库已接通。

独立O3/Werror私有最小TU，真实模块+冻结fact_store/unit_json，无产品构建、DLL/Python回退。
最终 `native-run-004/extended_probe-run.stdout`：27项 **21通过/6失败**，exit1。
三类机会均有独立C++调用；原模式/证据、缺测/零、必要条件反证、无新查询、解释变化及
充足预算幂等通过。首轮16/7、后续17/6各收据保留；局部omitted_work设置漏view标记的指控撤回，
仅修测试装配后通过。防御不一致输入单列，不冒充raw生产失败。

关键返工：R01全局修改先于预算校验；R02正常语义/未检查仍supported+complete；
R03 work多scope归属被最后control覆盖导致乱序改判；R04同执行误写冷热/负载等维度equal；
R05索引实际新增峰值123424 B，host derived只余16384 B，own低报7896 B；
R06生产hook丢audit；R07设计签名不符。逐项状态、位置、复现与精确返工见review.md/decisions.json。
分配观测是新增live requested字节，**不是USS**；该探针exit1单列，不合并到27项。

两个补丁严格往返通过，但unit_population当前前像e6ca08ac…已与作者f61edfe5…不同，不能直接套用。
当前候选3不含此下一批模块，本审查不阻塞它。返修/跨模块登记与正式接线仍由A00/A01和原owner处理。
本会话未改产品、作者、ledger、旧基线或原审查；8份原G02冻结基线当前摘要核符。

产物只在`outputs/external-cooperation/G02-O05-NORMAL-HISTORY-REVIEW/`及本文：design/intake、独立probe与构建脚本、
100项输入快照、四轮实际收据、补丁检查、checks/decisions/review、delivery/files字典与stop双SHA。
真实命令、编译器/源码/对象/制品SHA见native-run-004/{commands,bindings}.json。

待验：N01同快照入口证据、全局覆盖/逐候选join、rebase后正式新CABI与保存/报告/恢复、运行中取消、
实际进程树USS/规模性能和真实设备收益。没有源码研究/ASAN/真实收益、生产批准或部署声明。
性能、正确性、源码核验与收益分别记录。密封后即停写，不替作者补丁后自验、不自派后续、未跨会话发消息。
