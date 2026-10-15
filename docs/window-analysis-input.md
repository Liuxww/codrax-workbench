# 外部时间区间分析输入

当前版本恢复加入鸿蒙侧关联取证之前的 Fence 路径：从窗口和前序应用标记发现长帧；其余按 PresentFence 等待／信号的原有规则关联前序应用帧。长帧走主线程＋RenderThread 的共同分析；短帧走绘制、提交和连续区间分析，不以单短帧替代整个序列。保持两刷新周期阈值（60 Hz 为 33.333334 ms）及每窗口一个帧页条目。不再主动追加 render_service、RSUniRender、CompThread 根因取证，也不要求 RS 倒序完整链；原有真实唤醒／阻塞依赖调查不因此删减。等待返回上界、等待切片与硬件信号时间仍分别注明。

时序图使用原应用侧事实及已观测 PresentFence；主线程和同帧号 RenderThread 沿原路径展示，未观测线程不补画。上一版的系统关联线程扩展已退出当前入口，旧结果保留兼容展示。

新报告的概览只按每帧首条结论（该帧影响最大的已准入机制）去重聚合问题，原首条结论、原统计另行保留；帧页每个结论列表（单帧分析／目标帧根因、差异分析）按已量化影响时长降序并重新编号，帧证据图编号同步。每帧仍可保留多个机制，但概览只计数首条，同一丢帧不重复计数；分布图每个观测只归入一个已量化的主要机制。未知耗时不当作零，模型候选和仅有关联的解释不计为确认影响，也不提升为首条。已知 Shader 编译机制统一显示“Shader 编译”，等待 Shader 完成保持独立机制；线程与原文保留详情。统计标记为 supported-mechanism-overview/1，旧结果没有该标记时继续旧口径，需新建分析任务查看这一版。

丢帧区间和应用启动使用两份独立的 `.xlsx`。两份表至少使用相同的三列：
`--kind fence-gap` 与 `--kind startup` 走同一个 Excel 读取器，表头、单位、
超链接和可选维度完全一致；仅分析流程和报告内容由 `--kind` 区分。

`url` 和 Trace 链接列支持纯文本、Excel 单元格超链接及
`HYPERLINK("地址", "显示文字")`（也支持分号分隔参数）。读取后只传递
真实地址字符串，保留查询参数、百分号编码和片段；不会将显示文字或公式
传给下载及报告跳转，也不会改写上传的 Excel。引用其他单元格或拼接表达式的
动态公式不执行，会指出行号并要求将计算后的地址粘贴为纯文本。

`--kind startup` 不把区间当成一帧做根因分析。Excel 起止时间界定启动范围；
PerfSage 在该范围内从文本 Trace 或 `.sys` 的统一事实中查找应用进程、
主线程、启动处理、绘帧及同进程首个 Buffer 提交，不要求区间内必须出现
launcher 抬手点位。只有具体点位可核实时才生成响应代理、首帧提交里程碑，
并复用启动分析原有的聚合、逐次详情、主线程及关键依赖线程时序。
Excel 结束时间仅作为观察区间结束，不冒充应用启动完成。已定位应用但缺少
首个 Buffer 提交时仍分析已观测到的启动过程，首帧明确标为未观测。一个区间
内出现多个同等可信应用，或完全无法定位应用时，该行在“未完成分析”中注明
原因，不猜测应用身份或改按帧分析。没有基线输入时只展示单组启动事实，不生成
目标／基线差值。

| 列名 | 含义 |
| --- | --- |
| Trace路径 | 本地 Trace 文件路径、HTTP(S) 下载地址，或单元格超链接 |
| 开始时间 | 该 Trace 时间轴上的毫秒时间戳，含起点；允许小数 |
| 结束时间 | 同一 Trace 时间轴上的毫秒时间戳，不含终点，须大于开始时间 |
| 应用名（可选） | 每行的应用名称；不用于猜测 Trace 进程名或线程名 |
| 用例（可选） | 测试用例名称，进入报告的用例维度 |
| 操作（可选） | 操作名称，进入报告的操作维度 |
| url（可选） | 报告“打开 Trace”使用的原始链接；可与下载用的 Trace 路径不同 |

若 Excel 没有「应用名」列，通过命令的 `--app-name` 给整批区间指定应用名。
也可使用 `开始时间(ms)`／`结束时间(ms)` 或 `start_ms`／`end_ms` 作为列名。
二进制 `.sys` 内部为纳秒时间轴，PerfSage 会将 Excel 毫秒值乘以 1,000,000
后再匹配，不要求用户预先换算。

每行是一段待调查时间窗口，不代表一帧，也不直接计入丢帧数；报告的帧详情页
以一行窗口对应一个详情项展示，卡片标题为“区间：开始～结束 ms”，卡片内的
“帧 ID”列出该区间涉及的 Trace 帧标识；多帧会并列显示，不再用 Excel 行号
充当帧 ID。一个 Trace 可以有多行。若单元格既有显示文字
又有超链接，以超链接地址为准。

Linux 运行示例：

```bash
python scripts/run_trace_vnext.py run-windows fence_windows.xlsx \
  --kind fence-gap --app-name '阅读器' --workspace outputs/fence-windows --backend cpp \
  --download-workers 4 --workers 2

python scripts/run_trace_vnext.py run-windows startup_windows.xlsx \
  --kind startup --app-name '阅读器' --workspace outputs/startup-windows --backend cpp
```

结果位于指定 workspace 的 `report.html` 和 `result.json`。下载缓存放在
`trace-downloads/`，同一 URL 在一次运行中只请求一次，后续运行复用已完成的文件。
`--kind fence-gap` 的命令行输出包含 `diagnostic_reasons` 计数，`result.json`
每个区间包含 `diagnostic_reason`。例如 `scheduler_evidence_missing` 是选到
长帧但没有调度状态，`frame_cause_not_supported` 是取得状态后未满足确定性根因
证据条件，`application_renderthread_unmatched` 是短帧组无法确认同进程渲染线程，
`buffer_submitted_fence_cause_unlinked` 是已看到提交但缺少解释 Fence 间隔的关联
证据。这些是排查分类，不作为根因显示在报告中。
长帧／Fence 关联帧未确认根因时，帧详情补充“未明确原因”；`diagnostic_detail`
及 `unresolved_diagnostics` 保留对应线程的实际分析失败原因。已定位阻塞线程
但无法确认其根因时，`hypothesis.sleep_detail.root_cause` 保存阻塞线程的子结论，
`sleep_detail.analysis_diagnostic` 保存子分支失败原因、归属阻塞区间的调度状态、
被排除的自身 Sleep、函数总数、完整函数数及函数负载门槛。
外层 `hypothesis.function` 为 null 只表示没有在当前线程形成确定性函数负载结论，
不能据此判断 Trace 没有函数信息。诊断区间仅取唤醒关系归属的阻塞贡献区间，
不会将阻塞线程整段 Trace 中的工作全算入该帧。
下载索引只保存 URL 哈希，不保存可能含访问令牌的完整地址。不同 URL 即使
指向同一文件，在首次取得内容前不能安全地认定相同；相同内容下载后以
SHA-256 合并存储。

原生 `.sys` 使用现有解析器。其他二进制 Trace 格式沿用 vNext 的
`trace_conversion` 配置：需要在 `--config` 指定转换器及其版本，不会
假定未知二进制格式可直接解析。

Fence 区间是外部观测到的时间窗，不一定覆盖造成该间隔的整帧。分析范围
优先由超阈值的 PresentFence 间隔反向定位：同一 CompThread 上相邻两条
PresentFence 端点的结束时间间隔严格超过两个刷新周期（60 Hz 为 33.333334 ms），
且显示号相同、序号连续时，这两条端点构成分析时间窗。锚点按 Fence 点位的
开始时间取——窗口开始端点之前开始时间最晚的一个点位为起点锚，窗口结束
端点之前的为终点锚；每个锚点向上回溯到它所属的合成帧，再以该合成帧的
开始时间为界取结束时间不晚于它的最近一条应用帧，两端帧之间的区间即为
分析范围。反向定位只在有 `CompThread_` 合成打点时可做；
没有合成标记、锚点前无应用帧或序号不连续时，退回按窗口起点往前推
3 个刷新周期（60 Hz 为 50 ms）的固定回看，来源记录在
`frame_decision.frame_scope_source`（`fence_reverse_range`／`fixed_lookback_fallback`）
与 `frame_decision.frame_scope`。若该范围内存在严格超过两个刷新周期的
绘帧，选择最长的一帧复用原有帧内根因分析；否则把短帧作为一组，
不逐帧输出缺调度证据，
转而查看 RenderThread 的 `eglSwapBuffers`／`swapBuffers` 打点。多行窗口分别
作为报告帧详情页的一项，复用现有的总览、根因、应用、帧分析导航和样式。
长帧卡片的调度状态只取被选中的应用帧／帧间隔，不以 RenderThread 的状态
替代；没有选中长帧时不展示逐帧调度状态。回看解析可包含更多帧，但长帧
候选仅取紧邻区间前的最多三帧及区间内帧，避免较早的无关间隔遮蔽当前
短帧组的未绘制、未提交或已提交 Buffer 等分析。

应用帧未超过两个刷新周期时，仍检查观测区间内严格超过两个刷新周期的
PresentFence 等待或相邻完成时间间隔。同一显示、同一线程的 Fence 才能配对；
带 Fence ID 的记录要求 ID 连续。定位长间隔后，从当前 Fence 等待起点向前
选择最近的完整应用帧，复用帧内根因分析及同进程 RenderThread 查询。
显式 PresentFence 信号则从当前信号时间向前查找。`frame_decision.kind`
为 `fence_frame`，保留 `present_fence_gap` 和时间关联依据；应用帧本身仍可为短帧，
报告帧时长及调度状态使用该应用帧的真实范围。

触摸事件按所选应用帧核对，包含帧前最多 200 ms 的同线程历史。按触摸初始阶段
口径，ACTION_DOWN 后前 1～3 次 ACTION_MOVE、尚未出现 ACTION_UP 的关联帧
展示“点击首帧”及 MOVE 次数。该结论保留为触摸场景说明；若已有确定性帧内根因，
根因照常显示。只有触摸场景而没有确定性耗时原因时，诊断为
`fence_frame_context_observed`，报告保留点击首帧说明，不将其标为已证实的耗时根因。

按当前业务口径，同进程 RenderThread 的 `swapBuffers` 视为应用侧送显。若确认
该 RenderThread 而区间内没有 `swapBuffers`，报告写“应用未送显”；这仍不等于
已解释为什么没有送显。若线程归属不明，则不下这个结论。这里的“应用侧送显”
不等同于硬件 present；有 `swapBuffers` 而 fence 间隔仍长，需要看后续证据。
没有 `doFrame` 只说明该区间未观测到绘帧。Excel“应用名”不直接映射到进程。

候选应用帧有帧号时，提交次数按该帧号匹配同进程 RenderThread 的
`DrawFrames <帧号>`（也支持 `DrawFrame`／`syncAndDrawFrame`），只统计匹配
RenderThread 帧范围内的 `swapBuffers`。区间里其他帧的提交不计入候选帧，
不能根据提交时间落在哪个 doFrame 之后就认为该 doFrame 已提交。
`renderthread_submission.frame_submissions` 保存每帧的 RenderThread 匹配节点、
状态和提交次数；`markers` 是候选帧的关联提交，`window_markers` 仅为同进程
区间提交背景。若 Trace 有提交但 RenderThread 缺少可匹配帧号，报告说明
“候选帧提交状态待确认”，诊断为 `render_frame_id_unavailable`。
# 体验影响判断

PresentFence 间隔、帧长和帧内根因不等于用户一定看到了卡顿。丢帧区间分析会单独给出 `experience_impact`；没有足够证据时为 `undetermined`，不会把缺少打点解释为“无影响”。报告仅突出有明确低可感知依据的区间，帧内原因仍照常保留。

- Trace 显式标记 `FIRST_DRAW_FRAME`：窗口首次绘制通常不造成动画跳帧，标为“通常低可感知影响”。这不能排除启动响应变慢。
- Trace 显式标记孤立的 `PredictionError`：显示预测偏差通常不易察觉；同区间存在多个候选帧时不作此判断。
- 触摸后的首帧（`ACTION_DOWN` 等）、无 `doFrame`、区间无送显信号：均**不自动判定无影响**。触摸响应延迟、静态画面和应用未送显需要进一步区分。
- Excel 提供操作名，且同一绘帧线程中能找到该操作事件与其后的第一帧时，报告标注“某操作后的第一帧”；这属于体验上下文，不自动判为无影响，因为响应延迟仍可能被感知。

以后若能取得可靠的窗口可见性、遮挡、屏幕状态和内容更新证据，才可增加后台/被遮挡/静态内容等低影响规则；不能仅靠生命周期或应用名猜测。

依据：[Android FrameMetrics 首绘帧说明](https://developer.android.com/reference/android/view/FrameMetrics)、[Perfetto FrameTimeline 中 PredictionError 与 BufferStuffing 的说明](https://perfetto.dev/docs/data-sources/frametimeline)。其中 BufferStuffing 虽可能保持画面流畅，但会增加输入延迟，不能归为“无体验影响”。
# 窗口找帧兼容说明（2026-10-14）

应用帧可以由 Fence 倒序链路定位，也可以由原应用标记查找；均进入同一长帧／多短帧分析。找到帧就显示已找到，不因附加链路缺失而标为取证不足。根因支持状态由共用规则根据事实输出，关联线程只能追加解释；每个窗口仍只占一个帧页条目。
