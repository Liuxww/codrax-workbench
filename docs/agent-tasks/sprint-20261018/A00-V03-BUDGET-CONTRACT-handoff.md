# A00/A01定点诊断交接：V03-R1现有内存合同

任务ID：V03-R1-BUDGET-CONTRACT。仅检查原V03候选的内存准入依据，不开发并行器，不接管A02-V03/RS2，不改源码、配置、契约/UML、ledger、默认库、ACL或服务。本交接仅服务丢帧/应用启动现有生产路径。

## 输入与核对

完整读取AGENTS；读取D17/V03任务、priority、当前ledger/RS2边界及现有实现。固定外部作者delivery d4878a834b8189509eef03b5bd842bf20a66acbc1b956f81ccc107aa0e088ea0，独审delivery a27c94c32a6fba3875c5fb27cc67ed7b51b0c573cdb0124c637e6b36db4787e6。实际unit_sources.cpp仍88fece64…，与作者私有前像一致；私有候选3ff4b5cf…没有应用。43个阅读输入按path→SHA登记，其中26生产文件与此前已批准E01源码绑定一致。原有dirty成果全部保护，不将diff列表归为本诊断修改。

## 可直接使用的决议

现有worker lease是CPU槽位；residency_limit是受管raw文件存储；max_trace/events/record是每源输入/事件/字段上限；memory_headroom/parse_admission是采样USS和独立OS slot锁。没有覆盖decoder/Store/SQLite/恢复全部临时分配存活区间的可信字节上界，也没有原子字节消费接线。不能由width<=workers直接推出内存合同保持。

建议当前保留load_sources原串行，不合入无条件并行候选。A00已回执采用此当前安全决议；保留候选研究成果，不阻塞无关H02/O04/R13可用子集。这里不声称实测超限、不声称输入在数学上无限，不把串行+USS watchdog误称硬内存保证。不新增配置/JSONbool许可/估计乘数，不恢复已移除的Trace×16预留，不挪用M02/M03/U02的8MiB derived/256KiB string预算。

## 实际检查与接线

仅执行check_existing_contract.py的11项真实生产准入/纯IO小检查：local1TiB无acquisition_ref且cap1返回0；owned11B/cap10抛SourceCapacityError；known3+5返回8；未知大小保留raw cap；None不构造RAM额度。实际memory_headroom在同一注入99/100B、available1B采样连续三次true，无字节扣减；等预算/available0拒绝，无memory budget沿原true。实际parse_admission.admit用2个真实OS lock permit，可在同一1B余量传感值下同时进入，正常finally释放。值是依赖注入以验证接口语义，不是机器内存采样、native执行或性能测量。没有模拟解析/并发算法。

真实函数/字段/单位/生命周期详见function-field-map.json与review.md：native_execution::_execute_jobs→prepared_batches→execution_slots→execute_unit/ControlView；源Store直到SourceSet销毁，Reader/Builder/finish排序暂存及SQLite可重叠；Store::load没有max_trace/events/record参数，已有FactInput长度/完整性保护不能等同部署内存预付。SYS header formats/pages在event计数之前构建。未来如变动allocator/恢复/事实，仍需原RS2精确移交；本次没有新增待实施公共字段。

异常保持原parse_budget_exhausted/unsupported/failed及取消重抛；整unit取消、已完成fact/unit恢复、原始缓存身份/顺序继续原合同。无逐decoder checkpoint、不吞取消、不让未知变正常。parser_generation5/fact_store_generation4、wire4等均未变。R2顺序/排空文案、R3制品协议及路径独立性仍原A02返工项，本诊断不冒充完成。

## 产物与状态

独占 outputs/sprint-20261018-a00/v03-budget-contract-check/。review.md为结论，contract-decision.json为机器可读决议，function-field-map.json列实际接缝，probe-results.json保留11项观察，inputs-before-finalization.json/inputs-after-finalization.json绑定阅读源码；delivery.json为path→SHA字典，writer-status.json最后写stopped并绑定最终delivery/handoff双SHA。无原生构建/库加载/调用、无服务/ACL动作、无性能或V03完成宣称。完成后停止写入，不自派下一任务。
