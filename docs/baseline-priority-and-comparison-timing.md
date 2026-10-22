# 基线异常帧优先与版本对比耗时排查（2026-10-22）

用户要求基线长帧优先。本轮将实际 C++ 帧匹配改为：沿用检测器保存的
`_observed_jank`，不在匹配层另设毫秒阈值；在既有操作／事件／生命周期、时间与
身份准入后，单调一对一分配优先最大化匹配的基线异常帧数量，再按原相似度和时间
排序。没有合格异常帧时继续使用正常帧。异常帧不能单独授权对应关系。

实现复用 `perfsage_ordered_pairs`，仅对已准入异常候选的内部优化分数加上
`2 * (所选目标数 + 1)`。原始相似度在 [0,1]，所有普通分数总和不超过所选目标数，
因此一条异常候选的优先级高于普通分数总和；报告仍保存未加分的相似度。
同级候选仍执行原歧义拒绝，基线帧仍最多使用一次，保持时间单调。
没有新增调用栈树比较；既有点位集合和序列特征仍参与身份准入。
本轮改变最终分配优先级，仍计算既有正常帧候选；不宣称减少候选矩阵或已解决
现场吞吐问题。匹配组内所选目标数乘以基线候选数决定两重候选循环规模，不能
仅用 Trace 文件总数推断对比开销。

这是明确的业务变化。分析身份中的 frame_comparison_scope 升为
exact-operation-population/4，避免复用旧匹配结果；解析缓存版本、C ABI、
取证预算、半开范围与原始第一根因规则保持。冻结输出基线不重生成。

## 可确认与待确认的耗时

用户现场为内部数据：200 份 Trace、13 个 batch，版本对比约四小时，直接分析
约两小时。当前无现场日志，不能把两小时差额判定为某个具体阶段；还需区分
200 是否包含双侧、两次运行的实际 workers、缓存、检测器、预算和工具配置。

用户进一步提供每个 native unit 约 15 分钟：13 次累计约 195 分钟。如果无并发，
约占四小时的 81%；若存在并发，不能用累计值当墙钟。该信息把重点收敛到 unit
内部，而非只排查最终发布。unit 内仍须区分源加载、匹配、测量和调查。
日志标签还需区分：Python `stage=native_unit` 的生命周期覆盖原生调用之后的
tool_transport、checkpoint_write 和完成回调；它不是纯 C++ 时间。
`stage=unit_phase phase=native_execute` 才是原生调用／结果返回区间，仍含边界编码和
Python 结果解码；`[native_phase]` 才进一步描述 C++ controller 内部阶段。

已确认的代码路径：Python 负责调度和输入；C++ 单份 SYS Trace 解码是顺序执行；
同一单元的独立来源可按最多四路加载；多个 batch 按租约、内存和驻留预算准入。
多个来源加载结束后的匹配和 controller 各阶段不自动获得同等并行度。
旧共享缓存 parallel=False 仍串行隔离，不能用配置 workers 推断实际并发。

版本对比可能新增的实际工作包括：

- `plan_comparisons`：操作盘点、帧特征、目标和基线候选配对。
- `comparison_evidence`：获准的基线参考查询和比较完成。
- `comparison_measurements`：双方操作人群的基础测量。`native/unit_comparison.cpp`
  的 `measure_comparison_population` 在没有 baseline 来源时直接返回；有 baseline
  时逐一遍历获准的完整 FrameDirectory，包含正常帧，为每帧调用基础测量。统计
  细节的输出预算不会使遍历本身提前结束。该新增工作量与全部帧数有关，不能按
  已匹配长帧数估算；需要该阶段计时才能认定是否是现场主瓶颈。
- 根因／追加 scope 调查与 population 轮次：消费实际比较请求，不能将全部调查归为差异开销。
- 检查点、回执校验与最终归约：更多参考事实和报告内容增加序列化／IO／投影。
- 准入等待：memory_headroom、resident_storage，须与计算分开。
- 外部指标缺失且启用无标签回退时，可能先执行 fragment_inventory 和全局规划，随后恢复事实执行主单元；不能视为每次都重新解码。

已有独立实测 `outputs/real-trace-timing-20261022-run2/measurement.md` 是单份
447 MB 文本 Trace，完整运行 121.39 秒：load_sources 28.39 秒，初始及追加调查
20.67 秒，结果投影 6.72 秒；检查点 16.49 秒、归约与 Python 投影 16.00 秒，
发布／对账／报告 15.83 秒。该样本没有双侧对比，不能外推现场差额。

## 现场无需提供原始数据

新构建的正式 `execute_unit` 在既有阶段边界输出 `[native_phase]`，包含 unit、
phase、completed/failed 与 elapsed_ms；重复轮次分别记录，不修改结果或检查点。
日志必须同时收集 Python 日志和原生 stderr。

## 本机实际原生验证

候选 `outputs/baseline-long-priority-20261022/perfsage.dll` 严格构建了 75 个生产
翻译单元，20 组同生产对象 smoke 全部通过。显式绑定该库的相关回归为
56 passed（最后复核 50.65 秒，含较高分正常帧对照）；没有切换服务默认库。原工作区同时有其他任务修改，
构建使用独立固定源码快照，避免编译中依赖变化；不覆盖其他修改。

相同 447 MB 文本输入以两个独立 source 身份进入实际 C++ unit，分别作为两个
直接分析来源与 target/baseline 来源；两种模式均分配两个槽位，配置与预算相同，
不清理 OS 文件缓存、不隔离整机其他负载。该同内容双侧样本只能说明代码路径，
不是现场两个不同版本／200 份输入的替代。

默认轮次的直接分析完整成功，22 scopes／22 findings，原生调用与 Python 返回
137.78 秒，进程 CPU 153.89 秒。双侧模式在后续 investigate_requested_scopes
遇到 `conflicting incremental explanation receipts identity`，未完整成功；
不能提供该轮完整对比总时长，也未据此宣称现场存在同一错误。

失败前的已完成阶段对照（秒）：

| 阶段 | 直接分析 | 双侧对比 |
| --- | ---: | ---: |
| load_sources | 53.027 | 48.521 |
| plan_comparisons | 0.127 | 15.241 |
| comparison_evidence | 0.226 | 0.947 |
| comparison_measurements | 0.00015 | 1.685 |
| investigate_scopes | 8.915 | 12.124 |

该样本配对规划的额外成本明确，全帧基础测量不是已完成阶段中的最大新增项；
后续追加调查也有显著耗时且发生失败，不能只用此表认定整个任务的主瓶颈。
原始观测在忽略目录中的 default-rounds-stage-performance.json 和 tmp 对照日志，
不提交真实 Trace、事实缓存或私人配置。另尝试双方都 max_rounds=1 的相同配置，
直接分析成功（270.57 秒、CPU 274.44 秒），双侧仍在追加调查遇到相同收据冲突。
这个自比较样本未形成完整端到端双模式对照，不能作为现场两倍耗时的复现，
也不能据此认定冲突由本次优先级修改引入或是现场错误。生产默认轮次不改，
不同轮次结果不可混算；未将失败测试或未完成测量写成通过。

## 日志汇总命令

```bash
python scripts/summarize_comparison_timing.py /path/to/combined-service.log
```

脚本逐行读取日志，只输出聚合计时，不读取 Trace、回执、配置或报告。
`unit.*` 是外围准备／execute／检查点，`native.*` 是 execute 内部阶段，
`reduce.*` 是原有归约 progress 的已完成阶段。native 已包含在 execute 中，不能相加。
多 batch 的 work_seconds 是累计工作时间，不能视为端到端墙钟；结合
execution_windows_seconds、max_call_seconds、已有 execution_occupancy 的
peak_units 与预留槽位检查是否并行。等待时间也可能与其他 batch 计算重叠。
