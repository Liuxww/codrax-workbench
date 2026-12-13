# codrax job 日志进度

## 默认日志和性能诊断

任务默认输出整体进度、关键原生阶段的起止与耗时、报告发布状态以及失败信息。原生子步骤
默认省略立即打印的起点和短步骤的成功结束。达到约 5 秒的间隔且计数实际推进时才打印
`running`，执行至少 5 秒的步骤结束时打印 `step_completed`，失败始终打印 `step_failed`。

需要排查性能时，在启动服务或独立分析进程前设置 `PERFSAGE_PERFORMANCE_DIAGNOSTICS=1`。
这会开启原生阶段及加载线程 CPU、缺页和块读取诊断、原生与 Python 进程内存采样，以及
完整的原生子步骤起止。进程内存诊断开关独立于任务的内存准入、资源限制及取消。
发布默认精简日志需要配套更新 Python 和原生库并重启服务。回退使用上一套配套运行时。

## 预分析调度观测

使用同一任务从分析开始到结束的现有日志。在有脚本的机器上运行以下命令即可打印调度摘要。无需开启性能诊断，无需访问 Trace、数据库或配置。

```sh
python3 -B scripts/summarize_comparison_timing.py --scheduling-only /path/to/job.log
```

按 `run_id` 和执行轮次读取，分开看 `fragment_inventory` 清点与 `native_unit` 正式计算。同一任务重跑另列一轮。缺少结束记录时显示 `incomplete`，旧日志没有的观测值不补零。日志轮转时按时间顺序传入多个文件。

1. **先看能否分满。** `allocated_workers` 为传入的 worker 数，`capacity` 为调度器本轮容量。`jobs` 是单元数，`total_traces` 按 source_id 去重，`max_sources` 是最大单元的来源数。`case_groups`、`shared_groups`、`unassigned_groups` 分别统计单一用例身份、跨身份和无归属组。`unassigned_sources` 为无归属组的来源总数。没有归属标签的任务（如逐来源清点）不计入这三类。
2. **区分上限、预留和获授。** `main_ceiling` 是所有组同时就绪时主计算的理论槽数上限，不含收尾。若容量 48、只有一个无归属组、上限 8，先核对用例与执行身份。`peak_reserved_slots` 来自本地预留，`peak_granted`、`mean_granted` 来自实际计算许可，包含投影、工具和收尾。无共享池时统计本地许可。`native_grants` 按每次主计算实得的槽数统计次数，不含复用结果。不同峰值不一定发生在同一时刻。
3. **检查阻止补位的条件。** `admission_wait_seconds` 是调度器有待准入任务时记录的等待原因和秒数。`compute_slots` 表示本地计算槽不足，满载时属于正常排队。`prepare_workers` 表示分析执行线程池繁忙，`source_prefetch` 表示原始输入未就绪，`source_prepare` 表示等待输入准备。`resident_storage` 表示输入驻留预算限制，`memory_headroom` 表示内存准入拒绝。`ordered_head`、`completion_priority` 和 `completion_backpressure` 分别指顺序约束、收尾优先和未消费结果反压。
4. **检查共享池和尾部。** `wait_slot_s` 累加成功申请的请求槽数乘申请耗时，含通信，`max_wait_s` 是其中最长单次等待。多个请求可能重叠，不能直接从墙钟时间扣除。最后一个 unit 开始执行时切分前段和尾段。比较 `before_tail_mean_granted` 与 `tail_mean_granted`，再对照各自的 `mean_cpu_cores`。一组任务可能几乎全程都处于尾段。CPU 来自当前分析进程，包括辅助线程，不含独立子进程。已获授很多槽但进程 CPU 低，只能确认两者有差距，不能据此断定是磁盘、锁还是串行计算。

本轮复用 `case_admission` 和 `execution_window` 行。阶段编号在 `analysis_progress` 的轮次边界输出，墙钟时间在 `execution_window` 输出。未新增逐 Trace 观测数据、采样线程或文件。鸿蒙、卓易通和 Android 共用这条调度路径。上线需更新 Python 包及配套恢复兼容清单，重启对应 worker 后观察新任务。回退使用更新前的配套版本，无需迁移数据。

## 2026-11-11：单元分析完成后的定位日志

`analysis_progress status=completed` 只表示本轮单元结束。随后新增同步阶段日志：
`analysis_finalize` 标出发布锁获取与收据写入；`inode_path_prepare` 标出请求收集
和路径加载，`inode_path_collect` 在每个 unit 读取前输出身份、序号及记录数；
`inode_path_file` 标出当前文件、
文件序号、请求数、已读字节、解析事件数和命中数。字节数是解析器已读取的流位置，
包含预读，不表示已完成路径匹配，也不是任务百分比；不额外 stat 或扫描文件获取分母。

`frame_card_case` 区分各 unit 的元数据与记录读取；`frame_card_publication` 区分
读取、概览聚合、报告装配、页面分布、操作对比和启动对比；`analysis_publish` 区分
标记准备、统计提交和报告发布。各阶段开始即输出，正常／异常退出记录 completed／failed
与耗时。复用 PhaseProgress 同步模式，不新增线程；实际计数推进每约 5 秒限频输出，
单个阻塞调用期间不输出心跳，最后的 running 阶段用于定位阻塞边界。

本次仅改 Python 编排及展示适配日志，不改 C++、分析结果、缓存或取消策略。部署更新
以上 Python 模块并按既有流程重启服务；已经运行的进程不会自动获得日志。回退仅恢复
这次日志增量，保留其他修改；现有配套原生库要求保持。

日志仍写入工作区 `logs/<job_id>-<attempt>.log`，不新增监控服务、日志心跳或线程。实际推进时才限频输出，单次阻塞调用期间不会伪造进度。

当前普通帧报告先做单元分析，再发布完成帧记录（`frame_card_publication`），按需生成操作／版本总结，最后生成报告。不能将旧的“全局归并 2/3”作为每个任务必经的阶段；阶段编号也不是耗时百分比。发布成功仍以工作台任务终态和 artifacts 登记为准。2026-11-11 的实际日志与报告见[部署核对记录](deployed-service-doc-audit-20261111.md)。

```text
stage=analysis_progress status=running ... execution_pass=native_unit stage_index=1 stage_total=3 phase=unit_analysis unit=case-xxx completed_units=12 total_units=100 completed_traces=24 total_traces=200 active_units=4 failed_units=0
[native_phase] unit="case-xxx" phase=operation_detail_demand status=started ... phase_scope=unit phase_index=5 phase_total=12 ...
[native_phase] unit="case-xxx" phase=operation_detail_demand status=running ... step=frame_operation_binding finished=80000 total=120000 count_unit=frames progress_known=true
stage=frame_card_publication status=running ... units=100 workers=4
stage=frame_card_publication status=completed ... units=100 workers=4
stage=operation_agent_summary status=completed ... operation_id=operation-xxx
stage=report_generation status=running ... stage_index=3 stage_total=3
stage=report_generation status=completed ... stage_index=3 stage_total=3
```

以上数值是格式示例。unit 完成数按完成原生计算、检查点和相关回调的实际返回计数，包含恢复复用；失败不计完成。Trace 按同一 execution_pass 的 source_id 去重，并等全部相关 unit 完成后计一次。它表示处理完毕，不保证输入有效或调查结论成功。fragment_inventory 与 native_unit 是独立轮次，不能相加。阶段和内部步骤的分母不同，不能直接算任务时间百分比。

原生阶段共有 12 个里程碑组，精确步骤保留在 phase 字段；inventory/probe 只有前四组。可选组可能跳过，补充调查可能重复。stage_index 属于分析流水线，phase_index 属于当前 unit，不混用。无法计数的步骤显示 finished=unknown total=unknown；有总数的排序等步骤可能只有开始和完成两次推进。step_completed 只表示内部计数步骤结束，phase completed 只表示该原生阶段结束。

本次只扩充诊断输出，不改分析规则、范围、顺序、统计、预算、结果或缓存版本。原有任务租约心跳保留。

部署须同时携带本次 Python 源码和配套新原生库；旧 DLL 不会凭 Python 更新获得内部进度。先在隔离目录构建与验证，替换完整配套代次后再重启服务；回退使用先前完整配套代次，不混搭 Python/DLL，不覆盖运行中的库。已运行的远端旧进程不会自动获得新日志。本机候选路径、摘要与验证结果在交付记录中给出，Windows 验证不能代替 Linux 现场验证。

## 历史验证（2026-10-24，不作为当前部署验收）

- 固定源码快照和候选：`G:\codrax_test\outputs\job-progress-20261024-v1\snapshot`、同目录 `perfsage_vnext.dll`；SHA-256：`e10ffd760f45ae62515e5b5cb747caef846a4326cb820fe847208d789e0e3e1f`。`build2.log` 记录 28 个原生 smoke（含同步日志/异常计数、取消及 stream64 容量）；此前新增测试的 Windows tmpfile 编译错误已修复，生产对象未改。
- 使用服务实际的 `G:\codrax_test\langchain\venv\Scripts\python.exe`（3.12）运行定向测试：136 通过、5 个窗口既有断言失败。旧 DLL 对照同样 5 失败、14 通过；失败涉及 frame_count 和 details，不改规则、不重生成断言。旧 Anaconda 测试解释器出现访问异常，不能作为服务环境的验收结果；原始日志分别保留。
- 普通 Trace、双侧对比、Fence、启动四个合成输入，新旧 DLL 各执行三次；只排除 diagnostics.elapsed_ms，保留所有其余输出，四组完整 JSON SHA-256 全相同。`baseline-service-comparison-summary.json` 和 `candidate-service-comparison-summary.json` 保存摘要与计时。小样本中位耗时分别为 68.7→98.5、119.1→131.1、66.9→100.0、121.9→179.6 毫秒；新增日志存在 I/O 成本，这些小样本不是大 Trace 性能验收。
- 实际三 Trace 导入→单元分析→检查点→归并→报告链路成功，`job-proof.log` 直接显示 units 0/2→2/2、traces 0/3→3/3、阶段 1/3→2/3→3/3。实际批量与检查点恢复复用测试通过；共享 source_id 和失败项计数、同步模式不创建线程/监控锁均有回归。
- 验证结束时发现快照之后的并行原生编辑：analysis_unit.cpp、unit_comparison.cpp、unit_fragments.cpp、unit_frame_matching.cpp、unit_investigation.cpp、unit_operations.cpp、unit_population.cpp、unit_scopes.cpp、unit_source_probe.cpp。上述后续编辑没有进入该候选，不以该 DLL 声称当前混合工作树已验证；部署若包含这些编辑，须重新冻结和构建。没有更新本机/远端服务，没有进行 Linux 或现场大数据验证。
