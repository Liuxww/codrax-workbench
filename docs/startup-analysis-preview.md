# Android 启动分析第一版

实现范围：聚合对比发现差异 → 逐次核查 → 每次目标启动详情。不影响原丢帧流程。
Provider 只负责返回启动里程碑、所属主线程和 Trace 路径。正式与模拟路径都由 PerfSage
读取 Trace 并提取函数、调度状态、Binder 与依赖线程事实，不消费 Provider 生成的详细事实。
Trace 读取已复用 vNext 的统一事实引擎：同一解析版本、内容寻址阶段缓存、C++ 紧凑索引、
大 Trace 窗口化物化及统一函数/调度/Binder 事实模型，不再使用启动专属轻量解析链。

## 快速看效果

```powershell
python scripts/demo_startup_analysis.py --output outputs/startup_aggregate_sample --workers 4
```

生成 `report.html`、`analysis.json`、模拟 ftrace 和 vNext 原始事实缓存。模拟数据明确标识，
覆盖两个应用、多次冷温热路径、额外调用、局部等待、整体更快但局部增加。
第一版暂时独立启动报告，不挤入原丢帧六页。

## 真实接入（新增可选启动扩展，不是已有接口已适配声明）

同一入口按任务选择：

```powershell
python scripts/run_live_case_analysis.py --analysis-type startup --module YOUR_MODULE --provider-root YOUR_PATH --output outputs/startup --workers 4
```

启动分支调用 `create_provider(analysis_type='startup')`，然后调用一次 `scan_startups()`。
后者读取配置并轻量扫描，返回 list[dict] 或 DataFrame。丢帧分支保持原有无参工厂和调用顺序。
PerfSage 按标准化后的 `trace_path` 去重，同一 Trace 只解析一次；一份 Trace 中的多次启动在
内存事实上分别裁剪，避免重复读取。Trace 读取或解析失败时该启动不进入聚合，错误显式保留，
不回退调用 Provider 详细事实接口，也不把失败数据当作零。

| 字段 | 含义 |
|---|---|
| side | target / baseline；无基线时只返回 target |
| trace_id | 当前集合中 Trace 标识 |
| trace_path | PerfSage 可读取的 Trace 路径；必填 |
| startup_id | 一份 Trace 内的启动实例标识，可含多次启动 |
| thread_id | 此次启动应用主线程 TID，正整数；Android 主线程同时作为进程 leader 使用 |
| application_name | 可选；缺失时由 PerfSage 从主线程名推导 |
| start_us | 点击抬手时间，Trace 内微秒时间轴 |
| response_us | 桌面图标开始运动时间，同一时间轴 |
| first_frame_us | 应用首帧全屏送显时间，不等于内容加载完成 |
| complete_us | 页面内容加载完成时间，可为 None |

必填时间缺失/倒序直接记错，不猜测。失败实例不作为成功缓存，其他实例继续。
完成时间缺失，公共阶段统计只到首帧，PerfSage 继续观察首帧后最多 2 秒；不补造超出 Trace 的数据，不称其为启动完成时间。
标签非必需，点位组合识别是 fallback 证据，不以单个长函数判断冷热。
缺少采样点不能证明工作从未执行。公开依据：
[AOSP](https://android.googlesource.com/platform/frameworks/base/+/master/services/core/java/com/android/server/wm/ActivityMetricsLaunchObserver.java)、
[Perfetto](https://github.com/google/perfetto/blob/main/src/trace_processor/perfetto_sql/stdlib/android/startup/startups.sql)。

## 分析口径

- 同应用先比较全体，不因启动类型改变而丢弃数据；每次核查有同类型基线则参考同类。
- 按阶段、线程角色、调用路径聚合实际点位；每次启动统计后再跨实例计算，样本数量不同不直接比总和。
- 出现比例、次数、耗时均可形成差异。目标总耗时降低也继续寻找局部增加。
- 耗时默认展示门槛为增加 2 ms 且 10%；不是统计显著性标准。少数实例超过门槛也保留。
- 影响次数指实际满足核查条件的目标启动，不是目标启动总数。现阶段仅为点位差异涉及范围，不是已证明的因果影响。
- 无函数事实为缺失，不作零值样本。有点位事实的样本中缺少某点位表示“未观察到该点位”，不是代码未执行的证明。
- 总耗时为区间并集，不累加递归重叠；各点位/父子函数成本不相加为收益。第一版不计算未经证明的启动可恢复收益。
- 调度状态是事实。Runnable 增加不是 CPU 抢占原因已确认，Sleep 增加不是某线程阻塞原因已确认。

## 报告与性能

总览、问题清单、所有目标启动详情。单次时间轴只画真实样本；基线参考按类型和路径重合度选择，
不按耗时接近程度选取。所有差异仍使用整组统计，不以参考样例替代总体。
相同毫秒刻度，分别以开始为零，不拉伸到相同长度。主线程/RenderThread 独立轨道。
聚合画像不伪装成一次真实时序。

启动报告直接内嵌现有 `static/report.css`，复用帧分析的导航、字体、表格和卡片视觉规则。
详情的堆叠块来自 PerfSage 按实际调用边界推导的非重叠执行片段：同线程优先展示最深的完整调用，
未覆盖的区间保留为“未定位片段”，不冒充等待、IO 或某个已确认阶段。
响应、首帧、内容加载完成只画虚线里程碑，不作为堆叠阶段；并行线程分别展示。
该细分仍为可观测调用级阶段，不代表已恢复完整业务语义或已确认启动关键路径。

### 关键依赖线程（第一版支持范围）

主线程、RenderThread、关键依赖线程分轨显示，共用一个时间原点和毫秒刻度。
依赖线程默认按主线程实际 Sleep/D 阻塞时间降序，展示不少于 2 ms 且占主线程等待时间至少 10% 的前 3 个。
保留筛选计数，不把被裁剪线程计为未发生；缺少调用点位仍保留线程及已确认等待区间。

当前支持同步 Binder 的直接依赖：关联唯一请求发送/接收、服务线程回复/调用线程接收回复，
再与主线程真实调度等待区间求交。异步 Binder、缺失回复、歧义关联不认定为阻塞方；
单独 sched_wakeup 不能证明该唤醒线程造成整段阻塞。等待时长不等于依赖线程 CPU 执行时长。
线程名和时间轴标签分栏，窄屏横向滚动，不缩放挤压文字。
字段依据：[Android Binder Trace事件](https://android.googlesource.com/kernel/common/+/refs/heads/android-mainline/drivers/android/binder_trace.h)。

不同 Trace 使用进程池并发解析，`--workers` 控制上限，建议先 4。同 Trace 的全部启动共享一次解析结果。
解析缓存按 Trace 内容、vNext 事实版本、原生解析器版本和限制配置寻址；Trace 内容或解析器版本变化时自动失效，失败解析不缓存。
大 Trace 首次构建一次 `.psidx` 紧凑索引，随后只物化该 Trace 中所有启动窗口的并集，不把完整 Trace 的 Python 对象常驻内存。
更新分析逻辑但解析器未变化时可复用原始事实。
真实百份大 Trace 的内存和运行时间尚待测量。

调度区间、函数树与同步 Binder 依赖均由 PerfSage 从 Trace 重建。累计状态用于完整函数调用的对比；
函数跨阶段或被区间截断时不按比例分摊状态。无法建立唯一 Binder 或唤醒关系时不虚构依赖。
RenderThread 和其他关键依赖线程由 Trace 线程与依赖关系识别，不要求扫描接口额外返回。

## 启动耗时分解

每次启动增加 `time_budget`：以主线程时间轴为唯一计时轴，按最深完整函数、调度状态和已确认同步 Binder 依赖切分互不重叠的片段。
依赖线程仅在主线程真实阻塞且服务处理区间内补充函数与调度状态；不将后台并行工作或嵌套函数重复累加。
缺少点位、调度信息或确定依赖关系时保留未归因片段。函数内 Sleep、Runnable 本身不能证明锁、IO、抢占或限频原因。

目标的 `latency_comparisons` 分别对首帧和可比较的启动完成时间输出分解。
优先使用同类型基线集合，否则使用全部基线；使用基线各片段均值，使全部片段差值之和等于本次目标与同一基线集合的总耗时差值。
这里的均值分解与总览中位数指标不同，不混用口径。正负差值均保留，报告主要展示绝对差值至少 2 ms 的片段。
这属于主线程观测耗时分解，并非完整启动关键路径证明或可优化收益。
基线存在可用函数数据但没有对应工作时，该工作按 0 参与统计；全部可用基线均无该工作时标记“目标新增”。部分基线没有对应工作时，这些零值样本仍参与统计。
未提供基线、提取失败或完全没有可用函数证据时不当作零值基线。该判断依赖提取结果真实有效，无法仅凭点位缺失识别静默漏采。
`expected_benefit_ms` 保持空值。RenderThread 独立执行不纳入主线程耗时分解，除非有明确主线程等待关系。

## 下一步验收边界

先用少量真实 ftrace 检查语法覆盖、进程/线程映射、点位和调度区间；不以模拟通过代替真实适配验收。
尚未实现：同步 Binder 以外的通用依赖线程自动追踪、完整递归唤醒树、基于关键路径的启动收益估算、
启动时间点自动提取（由扫描接口负责）、任意 Trace 格式兼容。
