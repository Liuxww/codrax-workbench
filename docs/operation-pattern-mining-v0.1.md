# 操作级跨帧规律与系统方案挖掘：设计 0.1

状态：数据主干对齐中。本文只固化已确认结论；开放问题不得由实现方自行猜测。

## 1. 目标与边界

下一阶段从单帧建议扩展到操作、用例、应用和版本范围，发现单帧最长项无法表达的规律破坏、累计劣化、瓶颈迁移和重复出现问题，并生成经过资源冲突检查的组合建议。

- OSS读取Trace并输出确定性事实。
- Codax Engineering负责数据访问、操作/用例映射、目标基线操作对齐、输入事件提炼和流程编排。
- PerfSage接收已确认帧根因与操作级事实，检测优化机会，不推翻帧根因。
- 全量扫描、统计、对齐、规律检测和收益建模不调用LLM。
- LLM仅解释复杂因果关系、组合候选动作和结合真实代码命中细化建议。
- 当前`perfsage_context 2.1`保持冻结，新能力使用独立`operation_context`。

## 2. 数据规模与执行模型

典型帧量级：版本百万级、应用十万级、用例万级、操作千级。

采用两遍执行：

1. 全量低成本扫描：仅使用操作表、全量基础帧、提炼事件和少量必要列，逐操作生成统计摘要与候选异常区间。
2. 候选精化：仅对高价值区间关联丢帧详细事实；只有缺失事实会改变方案分支时，才调用OSS片段接口。

禁止把百万帧转换成逐帧Python领域对象，禁止拼接两张全量目标/基线表，禁止向LLM发送全量帧或完整源码。

初版按“黄金数据”处理：必需数值字段暂定不存在空值、负数、特殊字符串或提取失败占位值。入口仍执行类型、单位、排序、操作配对和Trace覆盖等低成本不变量校验，但暂不建设复杂的数据修复与坏行容错。生产遇到真实异常后，依据结构化诊断补充规则，不提前猜测。

## 3. 输入表

初版接收目标与基线两侧同结构数据：

```python
analyze_operations(
    target_operations_df,
    baseline_operations_df,
    target_frames_df,
    baseline_frames_df,
    target_jank_df,
    baseline_jank_df,
    target_events_df,
    baseline_events_df,
    target_trace_metadata_df,
    baseline_trace_metadata_df,
)
```

操作表是一行一个操作的身份与时间边界事实源；帧、丢帧详情和事件表已有用例与操作映射，PerfSage不得根据时间戳重新判断归属。

## 4. 操作身份与配对

正式字段：

```text
test_version
test_date
app_name
test_scene_name
test_scene_trial_id
operation_ordinal
atom_scene_operation
atom_scene_operate_id
thread_id
```

- 数据提供方从原始名称正则提取`operation_ordinal`，PerfSage不维护正则。
- 目标与基线`test_scene_trial_id`一致，trial数量一致。
- 跨版本操作配对使用`app_name + test_scene_name + test_scene_trial_id + operation_ordinal`。
- `atom_scene_operate_id`是单侧无含义唯一ID，目标和基线不同，不参与相等判断。
- `thread_id`是该应用进程主线程ID；不再创建`main_thread_id`等同义字段。操作表中的值用于应用进程观察段与推断重启，帧表中的值用于生成OSS片段查询。
- 操作可能跨多个Trace，Trace切换不改变操作身份。
- 相同语义操作的多次执行先独立分析，再按操作语义聚合；始终显示出现X/Y次，不生成综合置信分。

## 5. 操作时间与Trace连续性

内部原始字段：

```text
atom_scene_operate_begin_time：微秒
atom_scene_duration：秒
```

边界归一化：

```text
operation_start_ms = atom_scene_operate_begin_time / 1000
operation_duration_ms = atom_scene_duration * 1000
operation_end_ms = operation_start_ms + operation_duration_ms
```

Trace元数据：

```text
trace_begin_time：微秒
trace_duration：秒
```

在同一`test_version + test_date`内，数据来自同一设备且不会重启，Trace时间范围连续、不重叠，`kernel_time`可以跨Trace排序。设备重启数据属于无效测试数据。内部适配获取Trace元数据时必须向用户询问现有数据访问方式，不得猜测表或私有接口。

## 6. 全量帧事实

一帧使用：

```text
function_name
thread_id：应用主线程ID
kernel_time：微秒，onVSync起点
function_cost：毫秒，从onVSync到关联RenderThread结束，包含应用侧Buffer相关处理
running_time
runnable_time
sleep_time
interrupt_sleep_time
io_cost
rt_running_time
rt_runnable_time
rt_sleep_time
rt_interrupt_sleep_time
```

所有状态时长进入PerfSage时为毫秒。`interrupt_sleep_time`表示D状态/不可中断睡眠。RenderThread当前没有`rt_io_cost`，必须标记`unsupported`，不能用0冒充。

主线程状态是在完整绘制链路窗口内经OSS清洗后的确定性统计，已排除post and wait；RenderThread状态是对应渲染任务自身统计。主线程与RenderThread可能重叠，不能相加为`function_cost`，也不能由状态和恢复doFrame结束时间。

统一60Hz考核线：`frame_budget_ms = 16.6667`。由于没有GPU Fence、SurfaceFlinger和实际Present，只能称为应用绘制链路超期，不能声称实际呈现丢帧。

丢帧身份不由`function_cost`、帧间隔或PerfSage规则推断。目标和基线分别以`trace_path_id + function_name`查询对应侧丢帧详细表：匹配到即为丢帧，未匹配到即为未丢帧。丢帧数量是正式考核指标，必须完全按该成员关系统计。`function_cost > 16.6667ms`仅表示应用绘制链路超过60Hz考核线；超期但未进入丢帧表时仍按未丢帧统计，进入丢帧表但当前耗时未超线时仍按丢帧统计。帧间隔和规律检测不得增减丢帧数。

正式考核与性能洞察维护两条互不覆盖的布尔序列：`is_jank`只来自丢帧表成员关系，`is_pipeline_overrun`只来自`function_cost > 16.6667ms`。连续超时、超时突发、尾部超时和超时覆盖率可以作为问题洞察、方案证据和前端分析点，并统计其与丢帧的交集；它们不得写回、修正或替代丢帧数量。

同一操作内按`kernel_time`排序，连续至少2帧满足`is_pipeline_overrun`时形成`consecutive_pipeline_overrun`；单帧归为`isolated_pipeline_overrun`。连续超时输出帧数、其中丢帧/未丢帧数量、各帧超线部分之和、最大`function_cost`和时间范围。超线部分之和命名为`cumulative_overrun_ms`，仅表示问题规模，不是预计优化收益。没有持续输入或页面切换证据时，只称“连续观测帧超时”，不得称“持续绘制卡顿”。

相邻帧开始间隔使用`next.kernel_time_ms - current.kernel_time_ms`计算。60Hz初版长间隔阈值固定为`1.5 * 16.6667 ≈ 25ms`。长间隔只有在已识别滑动区间、`operation_type=animation`，或点击/返回导致页面变化的切换区间内，才升级为`cadence_break`；其他情况仅记录`observed_long_frame_interval`且不得提升为性能问题。语义提取失败、`wait`、同页面普通点击、`other`和物理Trace边界两侧不得升级。帧间隔永远不推算或增减丢帧数量。

Trace边界帧可能截断且当前无标记。初版忽略少量统计误差，但不在物理Trace边界两侧检测帧间隔异常。

## 7. 丢帧详情与函数事实

目标和基线分别提供详细丢帧表，通过`trace_path_id + function_name`关联全量帧；该关联同时是丢帧身份与丢帧数量的唯一判据。全量未丢帧缺少IO等进阶事实，任何详细聚合必须携带`all_frames`、`jank_frames_only`或`queried_range`覆盖范围。

函数统计已经由OSS累计：

```text
function_name
count
running_time：函数区间内线程Running累计时长
total_time：函数墙钟累计时长，包含子调用和等待
```

部分语义函数以`UI_`和`RS_`区分应用主线程与RenderThread；此含义仅适用于`pipeline_type=android_app`。未加前缀的原始函数线程域为未知。完整反向映射不可用，核心语义词可驱动专家阶段知识，但不能冒充源码符号。

## 8. 操作语义与事件

数据提供方负责输出：

```text
current_page
operation_type
next_page
atom_scene_operation
```

`current_page == next_page`表示确认没有页面切换；不相等表示发生页面切换。任一语义字段为空、null、纯空格，或包含`unknown`、`unmatched`、`待调整`，则整个操作语义为`extraction_failed`。此时仍分析明确超期和状态差异，但不依据操作类型推断持续绘制预期，也不让LLM重新猜测。

原始input已由Codax Engineering现有规则合并并区分点击与滑动。提炼事件字段：

```text
timestamp：微秒
end_timestamp：微秒
thread_name
type
所属用例与操作字段
```

单个操作内`thread_name`足以区分事件；PerfSage不重复处理原始input。目标与基线的点击、滑动和生命周期事件由PerfSage使用事件类型、线程名和顺序确定性配对；含歧义时不得强行配对。

## 9. 按需OSS片段查询

现有内部接口接受Trace本地路径、应用主线程号、开始时间和结束时间，可读取任意片段。OSS自动识别RenderThread，并返回主线程、RenderThread、阻塞主线程的线程和Top负载线程统计。

PerfSage负责生成声明式查询计划；Codax Engineering的`OssTraceAdapter`负责解析本地路径并调用现有接口。一个候选区间只发起一次复合查询，多个规律共享结果。跨Trace区间按物理文件边界拆分。

缓存键至少包含Trace文件指纹、主线程号、时间范围、事实包和OSS提取器版本。Trace路径、源码、证据正文不得进入模型、报告或普通日志。

## 10. 应用进程与冷启动上下文

初版不接已有冷启动结论，按应用全局视角，在`test_version + test_date + app_name`范围内按时间排序全部操作。直接使用`thread_id`观察主线程号变化并推断进程重建，新线程号后的首个操作标记为冷启动上下文。Trace路径变化不切断进程时间线。

暂时假设测试框架不会主动force-stop或kill应用。输出必须标记`inferred_cold_start`与`basis=main_thread_id_transition`，不能直接归因LMKD或系统保活机制。冷启动与常驻样本分开统计。

## 11. 第一批确定性规律

低成本全量层至少覆盖：

- 严格按丢帧表成员关系统计的丢帧数量、连续丢帧与丢帧突发簇。
- 与丢帧身份相互独立的应用绘制链路超过16.6667ms指标。
- 帧节奏中断；只有存在持续绘制语义或事件证据时才升级，普通无帧区间不等同丢帧。
- 主线程Running/Runnable/Sleep/D/IO变化。
- RenderThread Running/Runnable/Sleep/D变化。
- 主线程与RenderThread瓶颈迁移。
- 目标相对基线的尾部恶化、累计小劣化和规律破坏。
- 多次trial中的重复出现次数。
- 应用进程重建及冷启动上下文变化。

详细层负责关联已有根因、函数热点、IO、阻塞线程与整机Top负载，并组织事实、统计关联和待验证假设三级因果链。

## 12. 前端模板

操作级报告采用可打包目录，支持直接以`file://`双击打开，不依赖服务器、fetch、ES Module或网络资源：

```text
report/
  index.html
  manifest.js
  assets/report.js
  assets/report.css
  data/overview.js
  data/app_<key>.js
  data/scene_<key>.js
  data/operation_<key>.js
```

数据以普通脚本调用`window.PerfSageReport.registerChunk()`注册，按页面动态加载。概览展示版本级高影响规律与组合建议；应用页增加进程存活/冷启动时间线；用例页展示跨trial复现；操作页展示压缩帧时间轴、锚点、异常区间、资源差异、因果链与组合建议；帧页反向链接其所属规律。

报告不包含百万帧原始数据。操作时间轴保存压缩桶、异常点和代表帧。完整原始数据保留在数据库和OSS侧。

## 13. 已知开放项

- `operation_type`保留内部原值，并通过版本化映射识别`launch/click/swipe/back/animation/wait/other`。合法但未识别的值保留为`raw:<normalized_type>`且不驱动持续绘制推断；包含第8节失败标记时按整个语义提取失败处理。
- 第一批算法阈值已在第6、15至19和24节确定；新增机制阈值必须进入版本化专家规则并有独立用例，不允许散落在业务代码中。
- OSS初版预算采用第22.5节默认值，待内网至少30个成功样本后人工校准。
- 前端初版采用第27节分片与时间桶限制，待目标内网机器基准后再确定交互时延SLA。

上述校准项不阻塞0.1实现，也不得由内部Agent临时猜测并改写协议。

## 14. 结构化诊断日志

百万级分析禁止逐帧打印。默认记录以下阶段事件：

```text
operation_pipeline_start
input_inventory
ordering_validation
trace_coverage_validation
operation_pairing
full_scan_progress
full_scan_complete
pattern_candidate_summary
detail_join
oss_query_plan
oss_query_execution
causal_chain_build
solution_portfolio_build
report_chunk_write
operation_pipeline_complete
```

日志字段仅允许：阶段、状态、行数、操作数、候选数、查询数、缓存命中数、耗时、内存估计、稳定原因码和哈希化局部标识。默认禁止记录应用/用例/操作名称、Trace路径、线程名、IO文件、函数列表、证据正文、提示词、模型回答和源码内容。

`full_scan_progress`按可配置操作数量或时间间隔输出，不按帧输出。每次OSS查询记录计划原因、时间范围长度、请求事实类型、缓存状态和结果数量，但不记录本地路径与事实正文。最终报告manifest保存一次脱敏运行摘要，用于区分输入、扫描、查询、方案或前端阶段失败。

## 15. 算法选择原则

算法必须直接回答一个业务问题，不能为了使用高级算法而增加复杂度。初版优先使用业界常见且可复核的经验分布统计、阈值超越率、游程编码、成对差值和稳健位置统计：

- 丢帧身份与数量：只做丢帧表成员匹配，不使用统计推断。
- 60Hz超时：固定阈值比较与连续布尔游程编码，时间复杂度O(n)。
- 帧节奏：在明确持续绘制区间内比较相邻`kernel_time`，25ms阈值来自60Hz周期中点，而非训练得到的异常分数。
- 单次操作分布：使用实际观测值的nearest-rank经验分位数，避免线性插值产生不存在的“虚拟帧耗时”。至少10帧才报告P90，至少20帧才报告P95，至少100帧才报告P99；小样本使用中位数、最大值和Top实际帧。
- 目标/基线：同trial、同操作做成对差值；帧数不同时同时报告绝对数量和比例，不强行帧对帧匹配。
- 跨trial：1–10个小样本只报告X/Y次、每对差值和差值中位数，不使用依赖大样本或正态假设的t检验。
- 时间规律：先按操作和已确认事件区段分段，再做线性游程与局部汇总；初版不使用无法直接解释证据链的Isolation Forest、神经网络异常检测或无约束DTW。

所有规律结果必须输出`method`、实际阈值、样本数、目标/基线原始摘要和限制条件。不得只输出一个综合异常分数。后续只有真实评测集证明简单方法无法覆盖的重要模式时，才引入变点检测、分布距离或其他更复杂算法，并单独说明增益。

### 耗时分布初版

每个操作实例输出帧数、丢帧数、60Hz超时数、最小值、中位数、最大值，以及满足样本量时的P90/P95/P99。目标与基线按`test_scene_trial_id + operation_ordinal`比较每个可用指标。P95上升用于描述高耗时尾部扩大；P50基本不变而P95上升表示尾部恶化；P50与P95同时上升表示整体分布右移。最大值只选择代表帧，不单独决定规律。跨trial提升规则在复现规律章节统一定义。

## 16. 主线程与RenderThread状态分析

主线程`running_time/runnable_time/sleep_time/interrupt_sleep_time/io_cost`五项互斥；RenderThread当前四项互斥且IO不可用。每帧分别计算：

```text
main_observed_state_ms = running + runnable + sleep + D + IO
rt_observed_state_ms = rt_running + rt_runnable + rt_sleep + rt_D
state_share = state_ms / 同线程observed_state_ms
```

分母为0时占比输出null。占比只描述该线程已观测状态构成，不能当作整帧墙钟占比。主线程与RenderThread可能重叠，禁止将两侧状态相加为`function_cost`。

每个操作、每条线程分别输出状态总量、每帧中位数、满足样本量时的P90/P95、线程内状态占比、非零帧数和超过基线P95的目标帧数。目标/基线帧数可能不同，因此必须同时显示总量、每帧分布和非零帧比例；只显示总量会把出帧数量变化误认为单帧状态劣化。

状态语义固定为：

- Running上升：已观测线程计算/执行工作增加；若需区分业务计算与供给，继续关联函数和`mean_supply`。
- Runnable上升：线程等待CPU调度增加；不得使用只在Running期间计算的`mean_supply`解释。
- Sleep上升：线程等待增加；具体等待对象必须由阻塞线程、Binder、锁或代码事实确认。
- D上升：不可中断等待增加；精化查询必须请求`caller`，没有caller时不得猜测内核责任。
- 主线程IO上升：IO等待增加；精化查询必须请求`io_file`，文件缺失时不得输出缓存、删除或异步化的具体对象。
- RenderThread无IO字段：状态为unsupported，不能以0参与比较。

初版不为五态合成“线程异常分数”。每个状态独立输出实际目标、基线和差值。基线P95只作为经验参照线：统计目标有多少帧超过该线，不把一次超过自动认定为新根因。跨trial方向一致性、丢帧交集和已有根因共同决定是否提升为方案候选。

操作级累计时长命名为`frame_attributed_state_ms`：它是逐帧归属统计之和，流水线帧可能在墙钟时间上重叠，因此不得称为整机CPU占用时间。OSS对候选时间片段重新查询得到的非重叠区间统计，才可以标记为`queried_range_state_ms`。

## 17. 状态构成变化与瓶颈迁移

初版为每个目标/基线操作构建九维状态签名：

```text
main.running
main.runnable
main.sleep
main.d
main.io
render.running
render.runnable
render.sleep
render.d
```

签名同时保留每帧中位数、P95、非零帧比例、线程内状态占比和丢帧交集。不得将九维压缩成异常分数，也不得将主线程与RenderThread状态总量相加。

分析分两级：

1. `state_composition_shift`：只陈述状态排序、占比和实际时长变化。例如“目标主线程Runnable中位数增加1.8ms，RenderThread Running保持稳定”。任何单次操作均可输出这一事实层结果。
2. `bottleneck_migration_candidate`：只有同时满足下列条件才升级：应用绘制链路P95或丢帧数没有相应优化；一个已有负担分量明确下降；另一个不同线程或状态分量明确上升；并且新分量得到多个trial相同方向变化，或与正式根因/OSS详细事实一致。

迁移分三种：

- `intra_thread_state_shift`：同一线程从Running转向Runnable、Sleep、D或IO等状态构成变化。
- `cross_thread_location_shift`：负担从主线程移动到RenderThread或反向移动。
- `mechanism_shift_candidate`：正式根因类别分布与状态事实共同变化，例如历史IO下降但目标CPU调度等待上升。

“最大状态”本身不是根因。Running通常天然较大，状态占比接近、帧数变化、线程并行和操作阶段差异都可能造成排序变化。结果必须输出迁移前后完整状态向量、实际差值、trial支持数、丢帧交集、关联`root_cause_id`及反例事实。没有正式根因或重复证据时只保留`state_composition_shift`，不得生成代码级责任结论。

状态到类别只用于检索已有证据，不能反向创造根因：Runnable可检索调度/优先级证据，Sleep可检索同步等待/Binder/锁，D请求`caller`，IO请求`io_file`，Running请求函数热点与Running期间`mean_supply`。是否形成具体类别仍以Codax Engineering传入的正式根因为准。

## 18. 目标/基线累计差异模式

操作级目标与基线完全配对，但操作内全量帧不强求一一匹配。初版不使用DTW伪造帧对应关系，而是按整个操作及已确认事件区段比较经验分布、丢帧、60Hz超时和线程状态。

### 18.1 数量效应与单帧成本效应

逐帧`function_cost`之和命名为`frame_attributed_pipeline_ms`，仅表示帧归属工作规模，不是操作墙钟耗时。目标/基线累计差异使用对称两因子分解：

```text
Nt, Nb = 目标/基线帧数
Mt, Mb = 目标/基线每帧平均function_cost

count_effect_ms = (Nt - Nb) * (Mt + Mb) / 2
per_frame_cost_effect_ms = (Mt - Mb) * (Nt + Nb) / 2

target_total - baseline_total
= count_effect_ms + per_frame_cost_effect_ms
```

该分解是代数恒等式，不依赖帧匹配，并对目标或基线作为参照保持对称。`count_effect_ms`解释出帧数量/业务行为变化，`per_frame_cost_effect_ms`解释单帧成本变化。两者分别展示实际值，不合成分数：

- 主要为数量效应：先作为绘制行为变化，不直接要求降低单帧代码耗时。
- 单帧成本效应为正：支持性能劣化方向，即使每一帧只增加少量耗时也能累计暴露。
- 两者同时为正：说明既增加出帧量，又增加单帧成本，方案必须区分业务行为和性能实现。
- 总量增长但单帧成本效应为负：不能误判成单帧性能劣化。

同样的分解可以独立用于主线程和RenderThread各状态，但不得跨线程相加为墙钟耗时。

### 18.2 分布形态

使用nearest-rank经验分位点比较可用的P25、P50、P75、P90、P95和P99，并输出完整差值向量：

```text
quantile_delta[q] = target_quantile[q] - baseline_quantile[q]
```

- 中心及高位多个分位点同向上升：`broad_distribution_shift_observation`，表示广泛小劣化，而非由单个极端帧造成。
- P50附近稳定而P90/P95上升：`tail_shift_observation`。
- 主要只有最大值上升：保留极端代表帧，不提升为分布规律。
- 分位点方向混合：原样展示，不能强行归纳成整体劣化。

初版不对分位点差异做显著性p值检验，因为同一操作的帧存在时序相关，百万样本还会让极小但无工程意义的差异得到极小p值。是否提升为稳定规律由同trial配对方向、跨trial复现、丢帧交集和绝对毫秒影响共同判断。

### 18.3 超时负担与丢帧

每个操作/区段独立输出：

```text
jank_count                         只来自丢帧表
pipeline_overrun_count             function_cost超过16.6667ms的帧数
pipeline_overrun_rate              overrun_count / frame_count
frame_attributed_overrun_ms        各帧超线部分之和
consecutive_overrun_run_lengths    连续超时游程长度
```

目标/基线同时展示数量和比例，防止帧数变化掩盖真实方向。`frame_attributed_overrun_ms`是问题规模，不是预计优化收益；任何分布或累计差异都不得改写正式`jank_count`。

## 19. 跨trial复现与用例级提升

每个`test_scene_trial_id`中的目标/基线操作先独立形成成对观察，再按`app_name + test_scene_name + operation_ordinal + atom_scene_operation`聚合。一个trial无论包含多少异常帧，对“是否复现”的支持次数最多计1；帧数和毫秒影响另行累计。

### 19.1 每对trial方向

每个规律在每对trial中固定归为：

```text
regressed       目标相对基线劣化
improved        目标相对基线优化
unchanged       差异处于工程容差内
not_comparable  所需语义、样本量或事实不足
```

丢帧数使用整数差值，不设毫秒容差。连续超时、节奏破坏等布尔/计数规律同时比较是否出现、覆盖帧数和实际问题规模。连续耗时指标使用可配置`practical_delta_ms`区分微小抖动与工程变化，初版默认0.5ms；该值约为60Hz帧预算的3%，足以过滤微秒级Trace扰动但不会掩盖连续多帧的小劣化。报告必须输出实际阈值，内部可基于真实评测集调整。

### 19.2 小样本复现结论

跨trial不执行t检验或依赖大样本近似的显著性检验。始终输出：

```text
eligible_trial_count
regressed_trial_count
improved_trial_count
unchanged_trial_count
not_comparable_trial_count
paired_deltas
median_paired_delta
```

用例级提升规则：

- 只有1个可比较trial：保留操作实例观察，不声称稳定复现。
- 至少2个trial劣化且没有优化trial：提升为`repeated_regression`，展示X/Y次。
- 劣化次数多于优化次数、但存在优化反例：提升为`mixed_regression_observation`，可以进入用例洞察，但不能单凭这一项生成高置信系统方案。
- 优化次数不少于劣化次数：不提升为劣化规律；优化事实必须保留，防止只展示负例。
- `not_comparable`不进入方向分母，但必须单独显示，不能当作未发生或基本不变。

该规则没有综合置信分。`repeated_regression`表示“至少两次且没有方向相反的配对证据”，不是统计学概率声明。

### 19.3 规模与复现分离

输出中保持三个正交维度：

```text
复现范围：劣化trial数 / 可比较trial数
影响范围：丢帧数、超时帧数、涉及操作数
影响规模：实际毫秒差异、累计超线规模、状态差异
```

排序先使用丢帧影响帧数，再使用受影响trial数和实际毫秒规模作为并列说明；不得将三个维度相乘或加权成自造分数。帧数量效应和单帧成本效应继续分开，避免“重复出现更多绘制帧”被误写成“每帧代码都劣化”。

## 20. 层级提升、合并与前端去重

必须分开两个概念：

```text
analysis_scope   结论被事实证明能够影响的真实范围
display_scope    前端为了突出高影响问题而展示的位置
```

高影响应用级问题可以出现在概览页，但`analysis_scope`仍为app，不能因此宣称为版本通用问题。

### 20.1 真实作用域

以受影响实例的最小共同语义层级确定作用域：

- 只影响一个具体帧：`frame`。
- 同一操作语义在一个或多个trial出现：`atom_operation`。
- 同一用例内多个不同操作出现同机制与同解决动作：`test_scene`。
- 同一应用内多个不同用例出现：`app`。
- 多个不同应用出现：`version`。

trial是重复执行维度，不因trial数量增加而自动从操作提升到用例。只有跨不同操作、用例或应用实体，才提升对应层级。

### 20.2 两类指纹

规律洞察与解决方案不能使用同一个文本键合并：

```text
pattern_fingerprint
= pattern_type + thread_domain + observed_state_or_stage
 + formal_category_if_available + responsibility_domain

solution_fingerprint
= code_strategy_or_action_type + target_component
 + target_resource_or_semantic_object + preconditions
```

指纹使用结构化字段，不比较LLM措辞。`root_cause_id`始终独立保留用于追踪，不放入合并指纹；不同根因实例允许支撑同一个方案。

### 20.3 允许合并

只有满足以下条件才允许把多个操作的建议合并并提升：

- 变化方向一致。
- 机制事实兼容。
- `solution_fingerprint`一致。
- 前置条件不冲突。
- 责任域一致或明确属于同一系统公共层。
- 不存在优化trial或其他明确反证；存在反证时保留为混合洞察，不生成高置信提升方案。

同一category但修改线程、IO文件、函数或生命周期不同，不得仅因类别相同而合并。不同category只有在真实解决动作完全一致且类别关系允许时才可合并；例如`priority_inversion`与普通`sleep_blocking`不能自动合并成“提高优先级”。

### 20.4 计量去重

- 受影响帧按`trace_path_id + function_name`去重。
- 一个帧同时支撑多个规律时，丢帧数在每张规律卡内可以分别显示，但版本总数只能计算一次。
- 相同解决动作跨帧合并后才允许累计覆盖帧数；同一帧的多个候选收益不得相加。
- 同一trial中的多个异常帧对复现次数最多贡献1。
- 父级卡片使用子级唯一实例集合重新计算指标，不能把各子卡片展示数字直接相加。

### 20.5 前端唯一卡片

每个合并后的结论生成一个`canonical_insight_id`或`canonical_solution_id`，完整卡片只在真实作用域页面保存一次：

- 子页面显示“已提升至上级”的简短引用和跳转。
- 上级页面显示完整聚合卡片及代表性子实例。
- 概览页可展示按丢帧影响数排序的Top卡片，但必须显示真实作用域标签。
- 点击卡片可沿应用→用例→操作→代表帧下钻，不能复制出多张口径不同的卡片。

同层排序固定为：丢帧影响帧数降序、受影响实体数降序、实际毫秒规模降序；只作为字典序排序键，不加权成综合分数。没有丢帧但存在连续超时的洞察排在丢帧方案之后，并明确标记为性能风险而非考核丢帧。

## 21. 应用进程存活与冷启动上下文

在`test_version + test_date + app_name`范围内，将全部用例和操作按`atom_scene_operate_begin_time`排序，忽略物理Trace切换，对应用主线程号执行游程编码：

```text
111, 111, 222, 222, 111
→ process_instance_run 1: tid=111
→ process_instance_run 2: tid=222
→ process_instance_run 3: tid=111（线程号复用也视为新的观察段）
```

首个观察段标记`initial_observed_process_context`，不凭线程号判断测试开始前是否发生冷启动。后续每次线程号变化形成`inferred_process_restart`，新观察段的第一个操作形成`inferred_cold_start_context`。

### 21.1 确定性事实与推断边界

确定性事实：操作顺序、每个操作的应用主线程号、线程号变化点、变化前后操作、对应trial和丢帧/超时数据。

受限推断：线程号变化表示应用进程重建，当前假设测试框架不会主动force-stop/kill/清数据。结果必须携带：

```text
classification = inferred_cold_start
basis = main_thread_id_transition
expected_reset_excluded = false
known_limitation = test_harness_reset_events_not_connected
```

线程号变化不能单独证明LMKD、内存压力、崩溃、应用主动退出或宿主保活策略异常。线程号没有变化也不能完全排除极低概率的ID复用；游程而非去重集合用于降低复用误判。

### 21.2 目标/基线比较

每个应用分别输出：

```text
observed_process_run_count
inferred_restart_count
operations_after_restart
jank_frames_in_first_post_restart_operation
pipeline_overruns_in_first_post_restart_operation
first_post_restart_operation_cost_delta
```

再利用已配对的trial与操作判断：同一个目标操作是否处于线程号变化后的首操作，而基线对应操作是否不是。目标额外重启时形成`retention_regression_observation`，真实作用域为app；即使进入概览页也不得标成版本通用机制。

初版只把进程变化后的第一个操作视为直接冷启动上下文。后续操作即使出现JIT/Shader/IO，也只有在时间和正式证据支撑时才关联，不能固定把若干后续操作都算成冷启动影响。

### 21.3 精化与方案边界

只有同时满足“目标出现基线没有的线程号变化”和“首操作存在丢帧或应用绘制链路劣化”，才进入高价值候选。按需关联首操作已有的GC、JIT、Shader、IO、CPU竞争、阻塞线程和函数事实；缺失且会改变方案时才调用OSS片段查询。

- 有JIT/Profile证据：进入Profile交付、预编译或代码缓存分支。
- 有Shader编译证据：进入构建期产物、有限预热或变体缓存分支。
- 有IO文件证据：按文件语义决定缓存、批处理、剔除或异步边界。
- 有内存回收高负载证据：提示内存压力与回收竞争方向，但没有死亡原因时仍不能声称LMKD杀进程。
- 只有线程号变化：输出“获取进程死亡原因/主动退出证据”的诊断动作，禁止泛化为“加强保活”或直接调高进程优先级。

### 21.4 前端

应用页显示目标/基线进程观察段时间线、线程号变化点、跨越的用例/操作、首个冷启动上下文及其丢帧/超时影响。默认显示脱敏进程实例序号而非真实线程号；调试模式才显示哈希化线程标识。卡片明确标注“根据主线程号变化推断，暂未排除测试框架主动重置”。

## 22. OSS按需精化与执行预算

全量扫描只使用数据库事实。OSS重读Trace的唯一理由是“当前缺失事实会在两个或多个实质不同的解决动作之间改变选择”；仅为了让描述更丰富、增加引用或提高文案具体度，不得触发查询。

### 22.1 查询资格

候选必须同时满足：

- 已完成全量低成本扫描和已有丢帧详细事实关联。
- 当前候选存在明确`missing_decision_facts`。
- 每个缺失事实对应至少两个不同方案分支或一个安全禁止条件。
- 查询区间、应用主线程号和物理Trace文件均可确定。
- 相同缓存键尚无成功结果。

查询优先级不用综合分数，按以下层级和字典序执行：

1. 丢帧且跨trial重复、缺失决定性事实。
2. 丢帧影响帧数较多、但尚未形成重复规律。
3. 没有丢帧但连续超时或节奏破坏跨trial重复。
4. 单次、无丢帧的性能风险默认不重读Trace。

同层依次按丢帧影响帧数、受影响trial数、实际毫秒规模排序。任一指标只作排序键，不加权。

### 22.2 事实缺口到查询目的

```text
Running增长
→ 函数热点、Running期间mean_supply、Top负载线程

Runnable增长
→ Top负载线程、关键阻塞线程优先级和调度状态

Sleep增长
→ 阻塞线程集合、锁/Binder/等待上下文

D增长
→ blocking thread caller及相关内核等待事实

IO增长
→ io_file、次数和调用上下文

RenderThread增长
→ UI/RS函数统计、Shader、Buffer和已有GPU事件

冷启动上下文恶化
→ IO、GC/JIT/Shader、函数热点和Top负载线程
```

查询结果只能细化解决方案，不允许修改Codax Engineering给出的正式根因或丢帧身份。

### 22.3 最小查询区间

- 连续超时/丢帧游程：第一帧开始前一个60Hz预算至最后一帧RenderThread结束后一个预算。
- 节奏破坏：前一帧开始前一个预算至后一帧RenderThread结束后一个预算。
- 尾部/广泛分布变化：先选择一个跨trial重复的代表区间，不读取整个操作。
- 冷启动上下文：先读取首个操作中丢帧或超时密集区间，不默认读取整个冷启动。

区间被操作边界裁剪，并按物理Trace覆盖范围拆分。相同主线程、相同事实包且重叠或间隔不超过一个60Hz预算的区间先合并，再调用OSS。合并后结果对应真实查询范围，不重复累计重叠时间。

### 22.4 渐进式代表样本

同一个`pattern_fingerprint`不一次查询全部trial：

1. 先选择接近该规律配对差值中位数的代表区间，避免最坏离群点代表全部样本。
2. 若结果填满决定性事实并与已有详细帧证据一致，停止追加查询。
3. 若代表区间结果为空、冲突或只能解释该单次样本，再选择影响最大的区间进行第二次查询。
4. 仍不一致时保留混合规律和各自分支，不继续无限扩样，也不让LLM强行统一。

### 22.5 预算、缓存与失败

运行配置提供：

```text
max_trace_query_count
max_trace_query_total_range_ms
max_trace_query_wall_time_ms
max_parallel_trace_queries
```

任一预算到达即停止新查询，未执行候选标记`budget_skipped`并保留已有确定性洞察。查询失败只允许一次由适配器判断为可重试的技术重试；输入、无权限、文件缺失和unsupported不重试。

缓存键包含Trace文件指纹、主线程号、查询时间范围、事实包版本和OSS提取器版本。成功、empty、unsupported可缓存；临时error不作为长期缓存。缓存只保存结构化事实，不复制整份Trace。

已知内网100ms和1秒典型片段的单次提取均在30秒内。初版采用以下保守默认值：

```text
max_trace_query_count = 12
max_trace_query_total_range_ms = 6000
max_trace_query_wall_time_ms = 180000
max_parallel_trace_queries = 2
single_trace_query_timeout_ms = 30000
```

该配置允许最坏情况下两路并发、六批查询在约3分钟内结束；查询数量与总区间任一先到即停止。这里不假设耗时与区间长度线性相关，总区间预算用于限制读取Trace的范围和结果规模，墙钟预算用于限制流水线延迟。

30秒是当前已知上界而非永久经验值。每次运行记录脱敏的查询耗时分布和超时数量；积累至少30个成功样本后，由离线维护任务建议新的P90/P95预算，必须经人工确认后修改配置，运行时不得自适应放大预算。单次超时按技术失败处理，只在适配器确认瞬时故障时重试一次；重试也计入查询数和墙钟预算。

无论预算多少，模型不得决定是否查询、查询路径或时间范围。

## 23. 可审计因果链与优化动作决策

操作级规律不能直接从“某项指标上升”跳到“修改某段代码”。PerfSage先用确定性规则构建一条可审计的候选因果链，再决定是否已经具备输出动作的条件。LLM只能解释或补全措辞，不能创建不存在的事实节点和因果边。

### 23.1 四层节点

每条候选链固定分为四层：

```text
observation       原始或统计事实
mechanism         已被Android机制、正式根因或OSS事实支持的解释
decision_fact     区分不同优化动作所需的关键事实
action            带对象、位置、前置条件和副作用的可执行建议
```

示例：

```text
observation:
  目标版本连续5帧主线程runnable_time增长，基线无同类增长
  同一操作3/3个trial复现，丢帧影响8帧

mechanism:
  UI线程在绘制关键窗口内已就绪但未获得CPU

decision_fact:
  同窗口Top CPU负载线程、竞争线程责任域、线程优先级

action:
  尚未查询前不得直接写“提高UI线程优先级”或“压低某线程优先级”
```

每层必须引用上游结构化ID，不能只保存自然语言：

```text
observation_ids[]
mechanism_rule_id
supporting_root_cause_ids[]
decision_fact_ids[]
action_template_id
```

`root_cause_id`只用于追踪Codax Engineering最终根因。规律自身仍以`pattern_fingerprint`聚合，动作仍以`solution_fingerprint`聚合。

### 23.2 证据强度而非综合置信分

不生成0到100的“AI置信度”。每条边只记录离散证据来源：

- `measured`：输入表或OSS直接测得的确定性事实。
- `rule_confirmed`：由明确、可测试的PerfSage规则推出。
- `root_supported`：由Codax Engineering给出的最终根因支撑。
- `source_supported`：由已登记的AOSP源码、官方文档或案例机制支撑。
- `model_hypothesis`：LLM提出但尚未被事实验证的候选解释。

`model_hypothesis`不能单独生成动作，只能形成待验证分支。前端不得把它和确定性结论使用相同视觉等级。

链的状态只有以下几种：

```text
actionable
needs_trace_fact
needs_code_location
hypothesis_only
contradicted
budget_skipped
unsupported
```

状态由规则决定，不由LLM自报。存在明确反证时使用`contradicted`并保留反证，不允许模型忽略优化trial或相反状态变化。

### 23.3 机制边的允许来源

初版只允许以下来源创建`observation -> mechanism`边：

1. Codax Engineering传入的最终根因及其`perfsage_category`。
2. PerfSage内置、带版本号和单元测试的专家决策规则。
3. OSS按需查询返回的确定性事实。
4. 已登记的AOSP源码机制卡、Android/HarmonyOS官方资料或已审核案例。

LLM可以从候选资料中选择最相关的机制说明，但不能自行把一次相关性写成确定因果。例如：

- `runnable_time`上升只证明就绪等待增加，不自动证明优先级反转。
- 主线程`sleep_time`上升只证明等待增加，不自动证明Binder、锁或某个业务线程是直接阻塞者。
- `interrupt_sleep_time`上升只证明D状态累计增加；没有`caller`时不能声称具体内核等待原因。
- `io_cost`上升但没有`io_file`时，只能进入IO定位分支，不能直接建议缓存某个文件。
- RenderThread耗时增长但没有Shader、Buffer或GPU事实时，不能把问题固定归类为Shader编译或GPU耗时。
- 主线程号变化只形成推断冷启动上下文，不证明LMKD或保活策略异常。

### 23.4 动作完整性门禁

一条建议只有同时具备以下字段才可以进入`actionable`：

```text
action_type             具体动作类型
target_object           线程、函数、文件、锁、编译产物或组件
change_location         已知代码位置、配置位置，或明确的待定位边界
implementation_steps    可执行步骤
preconditions           适用前提
expected_effect_ms       预计优化时长或可解释区间
affected_jank_frames    按丢帧身份计算的影响帧集合/数量
side_effects             功耗、内存、吞吐、公平性、稳定性等风险
verification_checks     实施后应观察的指标；初版不要求真机验证结果
evidence_refs            输入事实、根因、源码/文档/案例引用
```

其中`change_location`允许初版为“需在给定组件代码路径内定位”的受限状态，但这种结果必须标为`needs_code_location`，不能伪装成代码级建议。没有明确`target_object`时禁止输出“降低负载”“减少耗时”“优化关键路径”“合理调整优先级”等泛化句式。

预计优化时长必须由可归因影响时长、目标/基线差值或保守可消除比例计算，并记录计算依据。多个候选动作覆盖同一帧时不得相加；上限不得超过该帧当前可归因影响时长，且不能保证等同于端到端帧时长收益。

### 23.5 安全否决与替代分支

高风险动作必须先经过机制特定否决条件：

- 调整线程优先级：必须识别直接或间接阻塞链中的线程角色，并检查是否可能把优先级反转传递给下一低优先级依赖线程；缺少链路时优先给出缩短临界区、拆分同步依赖或调度组检查，而不是直接给数值。
- 压制Top负载线程：必须确认责任域和与关键操作的时间重叠；系统关键线程、内存回收或渲染依赖线程不能仅凭CPU高负载被降级。
- IO缓存/剔除：必须有`io_file`语义和一致性要求；未知文件不得建议永久缓存或删除，优先给出批处理、异步边界或按需读取的条件化分支。
- 锁修改：没有锁对象或`caller`时不得建议替换具体锁实现；可先建议缩短持锁区、移出IO或计算，但必须指出待代码定位对象。
- Shader预热/缓存：必须说明产物生命周期、机型/GPU适用范围和缓存失效边界，不能无条件全量预热导致启动、存储或内存劣化。
- Binder并行化：必须确认调用独立性、顺序约束和服务端容量；否则只能建议减少同步往返、合并请求或移出绘制关键窗口。

一个动作被否决不等于洞察被丢弃。系统应保留观察和机制，转入风险更低的替代动作，或标为`needs_trace_fact`/`needs_code_location`。

### 23.6 LLM在因果链中的边界

一次候选批次尽量只调用一次LLM，输入为经过裁剪的结构化因果链、允许引用的知识片段和可用代码命中。LLM负责：

- 在规则允许的动作模板中选择和组合实施步骤。
- 根据文件名、函数语义、线程角色和场景补充具体处理方式。
- 解释为什么该动作能影响当前观察，以及为什么没有选择其他分支。
- 把AOSP源码、官方资料、历史案例和论文思想转成与当前对象相关的工程表述。

LLM不得：

- 改写丢帧身份、根因来源、影响帧集合和统计值。
- 自创`perfsage_category`、`root_cause_id`、线程关系、文件语义或源码命中。
- 在缺少决定事实时跳过门禁直接输出唯一结论。
- 用自然语言声称通过门禁；最终状态由确定性校验器重算。

模型输出解析失败、动作缺字段或触发禁用短语时，保留确定性洞察并降级为`needs_trace_fact`、`needs_code_location`或模板化诊断动作；不得随机出现“有时有建议、有时为空”。

### 23.7 前端呈现

操作页的“规律洞察”与“优化建议”分区展示：

- 先展示丢帧数、超时模式、跨trial复现和目标/基线差异。
- 再展示因果链：观察事实 → 机制解释 → 决定事实 → 优化动作。
- 每个箭头可展开查看证据来源和反证。
- `actionable`展示完整动作；`needs_trace_fact`展示缺什么事实以及计划查询什么；`needs_code_location`展示建议方向和需定位的代码边界；`hypothesis_only`只进入“待验证假设”。
- 源码、官方资料、案例、论文分别标注来源类型，不把论文启发写成已经验证的Android实现事实。

应用、用例和版本页只显示按第20节提升后的唯一方案卡片；点击后回到操作级因果链和代表帧，确保上层结论可追溯。

## 24. 事件锚点分段与操作内部比较

目标和基线操作已经按第4节一一配对，但两侧帧数量通常不同，不能按第N帧强行匹配。初版使用“语义事件锚点 + 区段统计”比较操作内部阶段，不做无约束DTW，也不为没有锚点的区段伪造帧对应关系。

### 24.1 事件规范化

Codax Engineering继续负责把原始input合并成点击或滑动，并保留生命周期事件。PerfSage只做轻量规范化：

```text
event_semantic_key
= canonical_event_type + thread_name
```

`canonical_event_type`来自可配置映射表，至少能保留现有点击、滑动和生命周期类型；未识别值规范为空白/大小写后作为`raw:<normalized_type>`保留，不能丢弃，也不能由LLM猜成已知类型。原始`type`始终保存在调试证据中，但不得进入普通日志。

同一操作内按`timestamp`、`end_timestamp`和稳定输入顺序排序。事件持续时间使用`max(0, end_timestamp - timestamp)`，只作为事实；初版不因为持续时间接近就认定两个语义不同事件相同。

### 24.2 单调锚点匹配

对已配对操作的目标/基线事件键序列计算最长公共子序列（LCS）。选择LCS的原因是：事件数量远小于帧数量、目标和基线允许插入或缺失事件、又必须保持时序单调；它比时间距离最近邻更不容易把生命周期事件跨阶段错配。

重复键可能产生多条等长LCS。初版采用以下门禁：

1. 在目标和基线各自只出现一次的相同键，直接成为唯一锚点。
2. 重复键只有在其前后已确认唯一锚点之间、且按局部出现顺序能够形成唯一单调配对时才匹配。
3. 若存在多个同等有效配对，相关事件全部标记`ambiguous_repeat`，不强行选取任意一条路径。
4. 单侧多出的事件标记`target_only_event`或`baseline_only_event`，它本身是行为差异，不自动解释为性能劣化。

算法输出必须保留：

```text
matched_anchor_count
target_only_event_count
baseline_only_event_count
ambiguous_event_count
event_alignment_status
```

`event_alignment_status`取`fully_aligned`、`partially_aligned`、`no_common_anchor`或`semantic_extraction_failed`。不生成连续置信分。

### 24.3 区段边界

使用匹配锚点把每侧操作独立切成同语义区段：

```text
operation_start -> anchor_1_start
anchor_1_start -> anchor_2_start
...
last_anchor_start -> operation_end
```

事件自身有持续时间时，同时保留`anchor_active_interval=[timestamp,end_timestamp]`，但主分段仍使用锚点开始时间，避免目标和基线事件持续时间不同造成空洞或重叠。每个区段由左右锚点的语义键命名，不依赖绝对时间或第几帧。

帧已经有操作归属；区段内帧再根据`kernel_time`落入对应时间范围。跨边界帧按onVSync起点唯一归属，不拆分一帧的`function_cost`和线程状态。边界规则必须在目标和基线一致。

没有共同锚点时，整个操作只有一个`whole_operation`区段；可以比较操作总体分布，但不能声称异常发生在点击后、resume前或某个生命周期阶段。

### 24.4 区段比较

每个已配对区段复用第16至19节的统计：

- 丢帧数与丢帧率。
- 应用绘制链路超时数、连续超时游程和累计超线规模。
- `function_cost`的样本数、中位数、允许报告的经验分位数与最大值。
- 主线程和RenderThread各状态的绝对量、同线程状态占比和目标/基线差异。
- 函数、根因、IO、阻塞线程等仅在其覆盖范围明确时关联。

区段时长差异与区段内帧数差异必须使用第18.1节的数量效应/单帧成本效应分解，不能把“页面多绘制了若干帧”和“每帧劣化”混为一类。目标单侧新增事件导致的区段没有可比基线时，标记`behavioral_structure_change`，只与相邻可比区段共同呈现，不计算虚构的性能差值。

### 24.5 允许升级的事件规律

初版只创建以下可审计规律：

- `post_input_regression`：已匹配点击/滑动锚点后的同语义区段发生重复劣化。
- `lifecycle_segment_regression`：相同生命周期锚点之间的区段重复劣化。
- `event_sequence_change`：目标/基线出现稳定的事件新增、缺失或顺序变化；这是行为结构变化，不自动等于性能问题。
- `regression_localized_by_anchor`：操作总体劣化可被一个或少数已匹配区段解释，其他区段无同方向变化。
- `regression_spans_segments`：多个连续区段同向劣化，不能把责任压缩到单一事件。

“可被区段解释”不使用随意比例。初版输出各区段对操作总`function_cost`差异的实际贡献和丢帧影响，若单一区段贡献最大但不足以覆盖全部差异，只称`dominant_segment`，不写“唯一根因”。

事件规律只定位异常发生的语义窗口。它不能替代正式根因；进入优化动作前仍需第23节的机制证据与门禁。

### 24.6 复杂度与降级

事件已由上游合并，单操作事件数应远小于帧数。LCS时间/空间复杂度按事件数计算；实现使用滚动数组求长度并只为小事件序列保留回溯信息。若事件数超过配置上限，不进行二次原始事件聚类，降级为唯一键锚点匹配，并记录`event_alignment_degraded=event_count_limit`。

事件语义提取失败、无共同锚点或重复事件歧义不会阻断全操作统计。前端明确显示当前使用“事件区段比较”还是“仅整体比较”，避免用户把降级结果误解为已经精确定位到业务阶段。

## 25. 收益建模、动作冲突与组合方案

PerfSage不能把每条建议的“预计优化时长”简单相加。初版采用可解释的反事实收益模型：以同trial基线、已归因影响时长和帧预算为边界，先对单动作建模，再做重叠去重和冲突检查。该结果是仿真估计，不是真机验证结论。

### 25.1 单动作收益边界

每个动作必须声明它改变的可观测量：

```text
effect_target
= thread_domain + metric_or_component + affected_interval_or_frames
```

例如“将某文件读取移出UI绘制窗口”作用于主线程IO等待，“缩短某锁临界区”作用于已识别阻塞区间，“复用Shader编译产物”作用于有Shader编译事实的RenderThread区间。没有`effect_target`的动作不能进入收益计算。

对有可比基线且两侧机制语义一致的操作，优先使用基线反事实：

```text
avoidable_component_delta_ms
= max(0, target_component_ms - baseline_component_ms)

recoverable_upper_bound_ms
= min(attributed_impact_ms, avoidable_component_delta_ms)
```

这里的component必须与动作一致，不能用总帧差替代未知的IO、锁、Runnable或Shader分量。若只有分布统计而没有帧级对应，收益在操作/区段级计算，不伪造逐帧收益。

没有可比基线时，只允许使用根因或OSS给出的`attributed_impact_ms`作为理论上限；不能默认这部分能够100%消除。没有历史案例校准前，输出：

```text
modeled_saving_upper_bound_ms
modeled_saving_basis
calibration_status = uncalibrated
```

不得伪造一个精确点估计。前端可显示“理论可优化上限”，不能写“预计一定优化Xms”。当后续历史方案提供改前/改后测量数据后，再按同类动作、组件、场景和设备条件形成经验比例区间。

### 25.2 帧级与操作级仿真

存在帧级影响区间时，对每个受影响帧只计算一次去重后的节省：

```text
simulated_pipeline_cost_ms
= max(0, function_cost - deduplicated_modeled_saving_ms)
```

输出当前与仿真后的`is_pipeline_overrun`、连续超时游程和预算余量。正式`is_jank`及丢帧数量保持原值；仿真只可输出`projected_budget_crossing`，禁止写成“可解决N个丢帧”。

只有操作/区段聚合收益时，输出总量、每帧均值和分位数反事实，不把总量平均分配回每一帧。数量效应与单帧成本效应继续分离；减少不必要绘制帧只能作用于数量效应，优化单帧代码只能作用于单帧成本效应。

### 25.3 重叠去重

动作间通过`effect_target`和实际影响帧/区间判断重叠：

- 不同动作声称消除同一段已归因时长：视为完全重叠，只取较保守上限，不相加。
- 一个动作是另一个动作的实现手段，例如“移出关键窗口”和“异步读取同一文件”：视为替代关系，不相加。
- 两个动作作用于同一帧但不同、可同时存在的分量：可以分别计算，但总节省受该帧可归因影响时长和`function_cost`约束。
- 只有操作级聚合数据、无法证明分量独立：默认视为可能重叠，组合收益区间采用保守上界，不做直接求和。

每个组合必须输出`overlap_groups`与去重说明，不能只展示最终数字。

### 25.4 冲突维度

动作模板必须声明资源变化与约束：

```text
cpu_demand
memory_footprint
io_volume
storage_footprint
power_thermal
scheduler_fairness
startup_latency
steady_state_latency
throughput
correctness_ordering
component_ownership
```

值不做综合打分，只取`decrease`、`neutral`、`increase`、`unknown`，并附条件。确定性冲突表至少覆盖：

- 提高线程优先级 vs 其他关键线程的调度公平性与优先级传递。
- 预热/预编译 vs 启动时延、CPU峰值、功耗和热约束。
- 内存缓存 vs 内存占用、GC压力和进程存活风险。
- IO批处理/延迟写回 vs 峰值IO、数据持久性和生命周期边界。
- 增加并行度 vs CPU竞争、锁竞争、服务端容量和顺序语义。
- 减少绘制/合并更新 vs 视觉一致性、输入响应和动画语义。
- Shader产物缓存 vs GPU/驱动兼容、存储空间和失效策略。

`unknown`不是无冲突；关键维度未知时组合状态为`needs_constraint_check`。

### 25.5 组合流程

初版不使用加权分数、黑盒优化器或自动求“全局最优”。候选动作数量有限，按以下确定性流程生成组合：

1. 删除未通过第23.4节完整性门禁的动作；它们作为诊断待办保留。
2. 使用`solution_fingerprint`合并完全相同动作并重新计算唯一影响集合。
3. 根据25.3建立重叠组，根据25.4建立冲突边和前置依赖边。
4. 删除被另一个动作严格支配的候选：相同作用对象与前提下，收益上界不更高且副作用更多。
5. 先选覆盖丢帧最多、无硬冲突的动作；并列时依次看受影响实体数、可归因毫秒规模和改动范围是否更小。
6. 追加与已选动作无冲突、能覆盖新影响集合的动作。
7. 对互斥动作分别形成A/B替代方案，不擅自选择需要业务权衡的一方。

这不是数学意义的最优解声明，而是可解释的冲突约束贪心基线。只有评测证明候选规模和依赖关系使该方法明显漏掉高收益组合时，才考虑整数规划；届时目标函数也必须由业务明确，而不是由PerfSage自造权重。

### 25.6 组合输出

一份组合方案至少包括：

```text
portfolio_id
included_action_ids[]
alternative_action_groups[]
dependency_order[]
unique_affected_jank_frames
unique_affected_pipeline_overrun_frames
modeled_saving_upper_bound_ms
projected_budget_crossings
overlap_deductions[]
conflicts_and_tradeoffs[]
required_constraint_checks[]
source_and_code_refs[]
modeling_limitations[]
```

实施顺序优先安排可验证、风险低且为后续动作提供信息的改动。例如先缩短已定位临界区，再评估是否仍需优先级调整；先做有限Shader产物命中验证，再决定扩大预热范围。顺序是依赖和风险控制结果，不等同于按预计收益从大到小。

前端同时显示：覆盖多少丢帧事实、预计能让多少应用绘制链路样本回到60Hz预算、理论节省上限、关键副作用和无法判定的约束。三者口径必须分开。

## 26. 操作级源码检索与修改蓝图

现有帧级`LocalCodeWorkspace + SQLite CodeIndex`继续复用，但检索粒度从“每帧Top1根因”提升为“每个唯一方案候选一次”。同一`solution_fingerprint`覆盖的帧、trial和操作先合并证据，再生成一个源码检索计划，避免相同问题重复扫描大型Android代码仓和重复调用模型。

### 26.1 两类源码证据严格分离

```text
internal_source_hit
  内部允许代码根目录中的真实命中，可支撑内部相对路径、符号和修改蓝图

upstream_reference_hit
  PerfSage内置Android 16 AOSP核心源码命中，只支撑机制解释和上游修改参考
```

内部代码未命中时，AOSP源码不能冒充内部代码位置。此时可以输出“Android 16上游机制位于某文件/符号，建议在内部对应实现或改造层定位”的迁移蓝图，状态为`needs_code_location`。若内部实现命中，则优先引用内部`source_id`，并可同时引用AOSP说明它与标准流程的关系。

HarmonyOS公开资料或以后接入的鸿蒙源码只能进入独立`platform_profile`；当前`pipeline_type=android_app`不得把Android与Harmony符号混成同一真实调用链。

### 26.2 锚点来源与可靠等级

源码锚点按以下顺序提取和排序：

1. 已有代码片段、调用栈或`caller`中的精确路径与符号。
2. `frame_func_info`中未被语义映射的原始函数名。
3. 阻塞主线程函数、锁对象、Binder接口或服务名中的精确符号。
4. `io_file`的文件基名、目录语义与对应读写调用上下文。
5. `UI_`/`RS_`阶段语义通过已审核的Android 16机制卡映射到一组候选AOSP入口。
6. category、线程名或自然语言证据中的关键词只作为最后的缩小范围线索。

第5项是候选映射，不是精确命中。例如`UI_Measure`能够召回View测量流程相关入口，但不能声称Trace中的点位必然等于某个AOSP符号。第6项不能单独生成代码级修改。

每个锚点记录：

```text
anchor_value
anchor_kind
anchor_origin_id
anchor_reliability = exact | semantic_mapping | weak_keyword
thread_domain
component_hint
```

### 26.3 检索计划

对一个唯一方案候选按以下步骤检索：

1. 使用持久化CodeIndex查精确路径、类型和符号定义。
2. 在同文件或同组件内查有限引用点和调用者/被调者。
3. 结合`thread_domain`、操作事件区段和机制卡淘汰线程域不符的同名符号。
4. 索引无命中时，在允许根目录执行有界`rg`兜底；仍无命中即停止，不升级到无界全仓扫描。
5. 对语义阶段并行查询内置AOSP索引，作为机制参考或内部实现比对基准。

默认只保留最相关的4段内部代码和2段AOSP参考，每段命中行前后12行；需要理解完整控制流时允许围绕同一符号扩展一次，但总模型上下文仍受现有30,000字符预算限制。检索器先按结构化证据裁剪，不能让模型从数百个命中中自行寻找答案。

### 26.4 消歧规则

同名命中使用可解释的字典序筛选：

1. 精确相对路径或组件命中。
2. 符号定义优先于普通文本引用。
3. 与观察线程域相符。
4. 与操作阶段机制卡相符。
5. 出现在已有调用栈邻接符号附近。
6. 生产代码优先，测试、样例、生成物和预编译目录默认排除。

筛选后仍存在多个不同责任域的同等候选时，保留最多3个并标记`ambiguous_code_location`，不得随意取第一条。模型可以分别解释候选，但不能把它们拼成一条虚构调用链。

### 26.5 代码修改蓝图门禁

只有内部源码真实命中且满足以下条件时，动作具体程度才能标为`code`：

- `source_id`来自本次允许代码根目录和当前索引版本。
- 修改目标符号确实出现在引用片段中。
- 代码中的线程/调用方向与Trace事实不冲突。
- 修改动作对应第23节已通过门禁的机制分支。
- 能描述修改前后的控制流、数据流或同步边界，而不是只改一行表象参数。
- 明确列出生命周期、一致性、并发、内存、功耗或调度副作用。

蓝图输出：

```text
source_id
target_symbol
change_kind
before_behavior
after_behavior
implementation_sketch
required_callers_or_callees
threading_and_lifecycle_constraints
fallback_or_rollback
evidence_refs
```

`relative_path`和行号由PerfSage根据`source_id`回填，模型不得生成。片段不足以理解修改安全性时降级为`needs_code_context`，并精确说明还需哪个符号、调用者或配置；不能输出看似完整但无法审查的伪补丁。

### 26.6 操作级共享与缓存

源码检索键包含：

```text
code_index_id
solution_fingerprint
sorted_anchor_fingerprints
platform_profile
retrieval_policy_version
```

不同帧和操作形成相同方案候选且锚点集合未发生实质变化时共享命中。新增更可靠锚点时生成新键重新检索；单纯增加受影响帧数只更新收益与范围，不重复读代码。

索引增量刷新沿用`size + mtime_ns`，分析报告记录`code_index_id`和检索策略版本。缓存保存结构化命中与受限片段；内部源码缓存、索引和报告中的代码引用均按涉密产物管理，任何外部模型模式必须失败关闭。

### 26.7 模型调用方式

只有通过因果链门禁且获得有效候选代码片段的方案才进入代码精炼。一个`solution_fingerprint`最多一次模型调用；输入为：

- 去重后的操作规律和代表帧事实。
- 已确认机制与反证。
- 真实内部代码命中、必要AOSP参考。
- 允许的动作模板、风险清单和输出Schema。

模型返回后，PerfSage重新验证`source_id`、符号、证据、动作完整性和禁用表述。失败时保留确定性机制建议与真实代码命中，状态降级而不是整条建议消失。

## 27. 离线前端数据模型与性能约束

报告继续是可直接双击的目录，不引入本地服务器。百万级原始帧只参与生成阶段计算；浏览器只接收层级摘要、压缩时间轴、正式异常集合和代表帧。

### 27.1 页面层级

```text
overview
  -> app
    -> test_scene
      -> atom_operation
        -> representative_frame
```

- 概览页：丢帧总量、目标/基线差异、高影响唯一方案、跨应用规律和运行诊断摘要。
- 应用页：应用级规律、方案、进程观察段、推断重启/冷启动上下文和用例分布。
- 用例页：1–10个trial成对结果、复现/反例、不同操作间的瓶颈迁移。
- 操作页：事件锚点、区段对比、压缩帧时间轴、丢帧/超时交集、因果链、动作及组合方案。
- 帧页：只展示被选为代表帧或已有丢帧详情的帧，并反向链接所有支撑规律与唯一方案。

上层卡片不复制自然语言内容。通过`canonical_insight_id`和`canonical_solution_id`引用真实作用域中的唯一对象；前端根据manifest解析跳转。

### 27.2 文件与分片

使用经典脚本注册，不使用`fetch`、ES Module、远程字体、CDN或网络API：

```text
report/
  index.html
  manifest.js
  assets/report.js
  assets/report.css
  data/overview.js
  data/app_<shard>.js
  data/scene_<shard>.js
  data/operation_<shard>.js
  data/frame_<shard>.js
```

manifest保存实体ID到分片文件的映射。页面导航时动态插入普通`<script>`，分片执行：

```text
window.PerfSageReport.registerChunk(chunk_type, chunk_id, payload)
```

分片名使用稳定哈希，不包含应用、用例、操作、Trace或线程名。生成器按序列化后UTF-8字节数切片，默认单文件软上限2MiB、硬上限5MiB；单个实体超过软上限时独占分片，超过硬上限时继续拆分其时间轴与证据列表。文件数量不是固定每操作一份，避免数千个小文件拖慢复制和杀毒扫描。

### 27.3 多分辨率帧时间轴

操作页不保存全部普通帧点。生成阶段按操作时间范围构建最多600个等宽时间桶，每桶保存：

```text
start_ms / end_ms
frame_count
jank_count
pipeline_overrun_count
function_cost_min / median / eligible_p95 / max
main_state_sums
rt_state_sums
representative_max_frame_ref
```

等宽时间桶能保留真实时间空洞和事件位置，比按固定帧数分桶更适合发现节奏破坏。分位数继续使用nearest-rank实际观测值；样本不足时不填P95。

以下点独立于桶永久保留，不会被平均吞掉：

- 丢帧表命中的帧。
- 连续超时游程的首帧、末帧和最大耗时帧。
- cadence break两侧帧。
- 目标/基线差异贡献最大的有限代表帧。
- OSS按需查询区间关联的代表帧。

正式计数始终来自生成阶段完整集合。前端保存的代表点只是下钻样本，必须显示`representative_only=true`和完整计数，不能通过当前加载的点数反算总丢帧。

### 27.4 区段与trial比较组件

操作页默认同时显示目标和基线，不画伪造的逐帧连线：

- 顶部为匹配事件锚点与目标/基线独有事件。
- 中部为两侧同语义区段的耗时分布、丢帧、超时和线程状态对比。
- 下部为各trial配对差值，明确显示优化、劣化、不变和不可比。

存在多个trial时默认显示差值中位数和X/Y复现，用户可展开每个trial；不使用雷达图或综合健康分。状态构成使用同线程百分比和绝对毫秒并列显示，主线程与RenderThread不堆叠成同一100%。

### 27.5 因果链与方案组件

每张方案卡按照第23节顺序显示：

```text
观察事实
→ 机制解释
→ 缺失/已满足的决定事实
→ 优化动作或待定位动作
→ 理论收益边界
→ 冲突与副作用
→ 源码/文档/案例/论文引用
```

状态使用固定文案：`可进入工程评审`、`需补Trace事实`、`需定位内部代码`、`待验证假设`、`存在反证`、`查询预算跳过`、`当前不支持`。不得把模型的自报置信度显示为进度条。

代码引用只显示内部相对路径、符号和行号，绝对根路径不进入报告。AOSP参考明确标注“Android 16上游参考”；论文标注“技术启发，未证明适用于当前实现”。

### 27.6 浏览器资源门禁

报告生成后运行离线静态门禁：

- `index.html`及首屏资源不包含任何百万帧明细。
- manifest和overview脚本各不超过2MiB软上限。
- 任一分片不超过5MiB硬上限。
- 首屏DOM节点默认不超过2000；长列表必须分页或虚拟化。
- 单次只加载当前页及一个相邻导航层级的数据，页面切换后可释放未固定的大时间轴对象。
- 所有资源引用为报告目录内相对路径；扫描并拒绝`http://`、`https://`、`fetch(`和外部字体。
- 内容插入使用文本节点或统一转义，禁止把应用名、证据或模型文本直接拼入`innerHTML`。

运行时捕获manifest缺失、分片加载失败、Schema版本不兼容和渲染异常，显示可定位的阶段/分片哈希与恢复建议，但不显示敏感实体内容。原始分析结果仍应独立保存，前端失败不得导致PerfSage重新调用LLM或OSS。

### 27.7 初版验收数据规模

前端模板至少用合成数据验证：

```text
1,000,000 full-frame input summaries
100,000 frames in one app
10,000 frames in one test scene
1,000 frames in one operation
10 paired trials
12 unique promoted solutions
```

门禁关注生成物大小、分片正确性、正式计数一致性、直接`file://`打开、页面下钻和浏览器无报错。加载耗时受内网机器与安全软件影响，首版不写死毫秒SLA；记录实际基准后再确定P90交互时延标准。

## 28. 单一输入容器与输出契约

内部调用不再传递10个位置参数。Codax Engineering构造一个JSON形状的Python mapping，表值直接使用DataFrame；这样既能集中审查字段，又避免把百万帧序列化成巨大JSON文本。

```python
operation_context = {
    "schema_version": "operation_context/0.1",
    "analysis": {
        "analysis_run_id": "...",
        "pipeline_type": "android_app",
        "frame_budget_ms": 16.6667,
    },
    "target": {
        "operations": target_operations_df,
        "frames": target_frames_df,
        "jank_frames": target_jank_df,
        "events": target_events_df,
        "trace_metadata": target_trace_metadata_df,
    },
    "baseline": {
        "operations": baseline_operations_df,
        "frames": baseline_frames_df,
        "jank_frames": baseline_jank_df,
        "events": baseline_events_df,
        "trace_metadata": baseline_trace_metadata_df,
    },
}

result = operation_pattern_mining.analyze(operation_context)
```

该对象是“JSON形状”而不是要求执行`json.dumps`。DataFrame、OSS适配器、代码索引等运行时对象不得被转成字符串塞入JSON。运行服务和配置通过PerfSage构造参数注入，避免业务数据与执行权限混在一起。

### 28.1 公共映射字段

操作、帧、丢帧和事件表均使用Codax Engineering已经提供的公共映射字段：

```text
test_version
test_date
app_name
test_scene_name
test_scene_trial_id
operation_ordinal
atom_scene_operation
atom_scene_operate_id
```

目标与基线使用相同字段名，不增加`target_`或`matched_`前缀。目标/基线身份由其所在容器决定。额外列允许保留并透传给内部调试，但PerfSage只读取已登记字段；同义拼写和隐式别名不得悄悄兼容，应在Codax Engineering适配层统一。

### 28.2 各表初版必需字段

`operations`：

```text
公共映射字段
thread_id
atom_scene_operate_begin_time
atom_scene_duration
current_page
operation_type
next_page
```

`frames`：

```text
公共映射字段
trace_path_id
function_name
thread_id
kernel_time
function_cost
running_time
runnable_time
sleep_time
interrupt_sleep_time
io_cost
rt_running_time
rt_runnable_time
rt_sleep_time
rt_interrupt_sleep_time
```

`jank_frames`：

```text
公共映射字段
trace_path_id
function_name
最终perfsage_context 2.1根因与详细事实载荷
```

丢帧表中的`trace_path_id + function_name`仍是丢帧成员关系的唯一判据。根因载荷继续复用已经冻结并通过测试的`perfsage_context 2.1`，本阶段不复制出第二套根因Schema，也不重新裁决Codax Engineering结果。

`events`：

```text
公共映射字段
timestamp
end_timestamp
thread_name
type
```

`trace_metadata`：

```text
test_version
test_date
trace_path_id
trace_begin_time
trace_duration
```

Trace本地路径不作为普通表字段进入报告或日志。`OssTraceAdapter`根据`trace_path_id`调用内部现有访问方式解析路径；内部适配时必须向用户确认实际接口。

### 28.3 单位契约

进入PerfSage时不再猜单位：

```text
微秒：kernel_time, atom_scene_operate_begin_time, timestamp,
      end_timestamp, trace_begin_time
秒：  atom_scene_duration, trace_duration
毫秒：function_cost以及全部主线程/RenderThread状态时长
```

`thread_id`保持整数或可无损规范化的整数字符串，同一列不得混入线程名。`function_name`是现有帧身份字段，不因为名称像函数而转换成调用栈。

### 28.4 入口校验和失败边界

入口先完成Schema与低成本不变量校验，再开始百万帧扫描：

- schema版本受支持。
- target/baseline五张表存在且类型正确。
- 必需字段无缺失、单位声明固定。
- 目标和基线操作配对键唯一。
- 帧按约定稳定排序；未排序直接返回具体错误，不在PerfSage内部悄悄复制并重排百万行。
- 每条丢帧成员键在对应侧全量帧表中可关联。
- `thread_id`在操作表与所属帧中一致；真实异常时记录冲突，不任取一方。
- Trace覆盖能够解释候选OSS区间。

入口失败返回结构化`contract_error`，不调用OSS、代码检索或LLM。错误只包含表名、字段名、计数、原因码和哈希化样本键，不回显敏感值。

### 28.5 输出主结构

```text
OperationMiningResult
  manifest
  contract_diagnostics
  operation_pair_summaries
  canonical_insights
  canonical_solutions
  solution_portfolios
  oss_query_diagnostics
  code_retrieval_diagnostics
  report_package_manifest
```

- `manifest`：输入版本指纹、算法/规则/知识/代码索引/模型版本、预算与运行耗时。
- `operation_pair_summaries`：每对trial操作及其区段、统计和规律引用，不复制全量帧。
- `canonical_insights`：第20节去重后的规律、真实作用域、事实、反证和代表帧。
- `canonical_solutions`：第23与26节门禁后的动作、收益、风险、证据及代码蓝图。
- `solution_portfolios`：第25节冲突约束组合和替代分支。
- 两类diagnostics：只保存状态、计数、耗时、原因码和缓存命中，不保存敏感正文。
- `report_package_manifest`：离线前端目录、Schema版本、分片哈希与实体路由。

输出中的每个对象使用PerfSage生成的稳定运行内ID，但不新增问题类别ID。`perfsage_category`继续作为统一类别，`root_cause_id`继续追踪输入根因；规律、方案和组合分别使用`canonical_insight_id`、`canonical_solution_id`与`portfolio_id`表达对象身份。

### 28.6 可重复生成

在输入指纹、配置、规则版本、知识库版本、代码索引版本和模型输出相同的情况下，排序、ID、候选选择、OSS计划、收益计算与前端分片必须一致。LLM文本变化不能改变正式计数、作用域、影响集合、门禁状态和排序键。

模型未调用、超时或返回非法结果时，输出结构仍完整：确定性规律保留，方案按缺失原因降级，报告仍可打开并明确显示停止在哪一层。

## 29. 分阶段实施与最小验收集

该阶段实现必须拆成小任务。每阶段只引入一类行为，跑通本阶段快速门禁后才能进入下一阶段；现有完整回归只在契约、主流程、源码检索和最终交付四个里程碑执行，不要求每个小任务重复运行122项测试。

### S0：契约与合成数据

实现第28节单一输入容器、Schema检查和小/中/百万级合成数据生成器。

最小验收：

1. 缺少`thread_id`或字段拼写错误在扫描前返回`contract_error`。
2. 未排序帧被明确拒绝，不静默复制排序。
3. target/baseline同名列不会串侧。
4. 日志与错误不包含应用名、Trace路径、线程名和证据正文。

### S1：全量扫描与正式计数

实现操作分组、丢帧成员匹配、60Hz超时、游程、经验分位数、线程状态和累计差异分解，全程不调用OSS或LLM。

最小验收：

1. 丢帧表成员关系与输出丢帧数完全一致，超时与帧间隔不能改变计数。
2. 连续2帧超时形成游程，单帧只形成孤立超时。
3. 数量效应加单帧成本效应严格等于总耗时差。
4. 主线程与RenderThread状态不跨线程相加，`rt_io_cost`保持unsupported。

### S2：事件区段与跨trial规律

实现第24节事件规范化、无歧义LCS锚点、区段统计及第19节trial复现规则。

最小验收：

1. 唯一事件正确匹配并保持单调顺序。
2. 重复事件存在多解时标记`ambiguous_repeat`，不任取一组。
3. 无锚点时只比较whole_operation，不输出伪阶段定位。
4. 2次劣化且无优化可提升；存在优化反例时只能形成混合观察。

### S3：层级提升与冷启动上下文

实现第20至21节稳定指纹、真实作用域、去重引用以及基于`thread_id`游程的进程上下文。

最小验收：

1. 多trial同一操作仍是atom_operation，不错误提升到test_scene。
2. 同category但不同目标对象不合并。
3. 应用主线程ID变化形成推断重启，首个观察线程不计为重启。
4. Trace切换但`thread_id`不变时不形成重启。

### S4：OSS查询计划

实现第22节资格、区间合并、优先顺序、缓存和预算，不先接真实OSS；用可控Fake Adapter验证计划。

最小验收：

1. 缺失事实不改变动作分支时查询数为0。
2. 重叠/相邻区间合并，跨Trace边界拆分。
3. 达到12次、6秒范围或3分钟墙钟任一预算即停止并标记`budget_skipped`。
4. 缓存命中不重复调用，错误类型遵守一次重试边界。

### S5：因果链与确定性动作门禁

实现第23节节点、边、状态和动作完整性校验，先关闭真实LLM。

最小验收：

1. “降低负载/减少耗时/优化关键路径”因缺少对象与实施步骤被拒绝。
2. Runnable增长不能独自产生优先级反转结论。
3. IO无文件、D无caller、Sleep无阻塞者时进入对应缺失事实状态。
4. 有反证的规律不能成为确定性唯一动作。

### S6：源码检索与模型精炼

复用现有索引并实现第26节方案级共享检索、内部/AOSP来源隔离和一次可选LLM精炼。

最小验收：

1. 相同`solution_fingerprint`跨多个帧只检索和精炼一次。
2. 只有AOSP命中时状态为`needs_code_location`，不得输出内部路径。
3. 模型引用不存在`source_id`或符号时被拒绝，确定性建议仍保留。
4. 外部模型配置遇到内部源码或内部数据时失败关闭。

### S7：收益与组合方案

实现第25节反事实上限、影响集合去重、冲突图、严格支配删除和可解释贪心组合。

最小验收：

1. 同一归因区间的两个动作收益不相加。
2. 无基线、无校准案例时只输出理论上限，不伪造精确预计值。
3. projected budget crossing不修改丢帧数量。
4. 缓存与预热、优先级与调度公平性等冲突能够形成替代方案。

### S8：离线前端

实现第27节分片、路由、时间桶、因果链和方案展示。

最小验收：

1. 合成百万帧输入生成的报告能够直接以`file://`打开。
2. 丢帧总数与S1完全一致，不从代表点反算。
3. 分片不超过硬上限且无网络资源、`fetch`或ES Module。
4. 模型为空、OSS预算跳过和代码未命中时，页面仍展示对应降级状态。

### 29.1 测试组织

上述32条是验收行为，不要求机械地创建32个独立测试函数。优先建设8个端到端场景fixture，每个fixture在多个阶段复用断言；阶段快速门禁只运行受影响fixture，最终再运行现有全量回归和百万级前端压力用例。任何阶段不得通过删除断言、改成只检查“不抛异常”或用Mock固定最终答案来过门禁。

## 30. 模型调用预算与批量精炼

内网模型可能排队数分钟，因此模型调用不能随操作、帧、规律或方案数量线性增长。0.1默认：

```text
max_model_calls_per_report = 1
max_refined_solutions = 12
max_code_refined_solutions = 4
model_context_char_budget = 30000
```

模型完全可关闭。关闭、超时、空结果或非法JSON都不影响确定性扫描、规律、门禁、收益上限、源码命中和前端报告。

### 30.1 调用前处理

确定性流程先完成：

1. 全量扫描、区段比较和跨trial复现。
2. 真实作用域提升与`solution_fingerprint`去重。
3. OSS按需精化和代码检索。
4. 动作模板选择、收益上限、冲突与缺失事实状态。
5. 按丢帧影响帧数、受影响实体数、实际毫秒规模字典序选出最多12条值得精炼的唯一方案。

没有进入前12的方案仍输出完整确定性结果，只标记`model_refinement=not_selected_by_budget`，不能消失。

### 30.2 上下文分配

30,000字符按以下优先级分配：

1. 输出Schema、禁止项和全局真机/安全约束。
2. 每条方案的结构化事实、动作模板、反证和缺失状态。
3. 最多4条高影响代码候选的内部片段与AOSP参考。
4. 历史案例和论文摘要，只在与具体机制匹配时加入。

每条候选先获得最小事实预算，再为高影响候选增加代码或知识片段，避免第一条耗尽全部上下文。裁剪只删除辅助说明，不能删除正式计数、作用域、决定事实、反证和`source_id`。

### 30.3 单次批量请求

一次请求包含带稳定`canonical_solution_id`的候选数组。模型必须逐项返回，同一ID最多一条结果，不能新增、删除、合并或改名。模型只补充：

- 因果解释的工程化表达。
- 已允许动作模板内的具体实施步骤。
- 真实代码命中对应的修改蓝图。
- 已提供引用与当前问题的关联说明。
- 风险、替代分支和工程审查要点。

模型不返回正式计数、收益数值、作用域、排序、类别和状态；这些均由PerfSage保留或重算。

### 30.4 部分成功

模型只返回部分ID或某些条目校验失败时，逐条应用成功结果，其他条目保留确定性版本并记录稳定原因码。禁止因为一条非法结果丢弃整个批次，也禁止为缺失ID再发第二次补偿调用。

若一次请求因上下文限制无法容纳12条，确定性裁剪到实际可容纳数量并记录`model_refinement=context_budget_skipped`；初版不拆成多批。这样报告规模扩大不会增加模型交互次数。

### 30.5 结果稳定性

模型文本不参与`pattern_fingerprint`、`solution_fingerprint`、影响集合、收益、冲突图和前端排序。相同输入即使模型措辞不同，也只能改变说明与实施草图，不能造成“这次有方案、下次没有方案”。

## 31. 统计证据图（0.1 已实现）

操作级的结论不能只展示某一帧或一个最大值。每个目标/基线操作对都从该操作的**全量帧**派生以下互补证据；不新增内网输入字段：

1. 帧耗时时序图：定位异常出现的位置、连续超时游程和丢帧点。
2. Tukey 箱线图：展示最小值、Q1、中位数、Q3、1.5×IQR 须线及离群帧数，证明劣化是中心、波动还是长尾问题。
3. ECDF（经验累积分布）：纵轴为`function_cost <= x`的帧占比，显式画出`16.6667ms`预算线，并给出预算内帧的精确数量/比例差。

时序展示最多保留240点（并强制保留丢帧）；ECDF最多渲染约100个阶梯点，但四分位、须线、离群数和预算内比例始终由完整帧集合计算。图形抽样绝不参与丢帧、超时或规律结论的计算。

应用页和根因页不把不同操作的耗时分布混成一个箱线图：操作语义不同，混合后会制造没有统计含义的“总体分布”。跨操作只使用丢帧/超时计数对比；需要分布证据时下钻到用例中的具体操作对。
