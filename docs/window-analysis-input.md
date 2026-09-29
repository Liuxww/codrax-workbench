# 外部时间区间分析输入

丢帧区间和应用启动使用两份独立的 `.xlsx`。两份表至少使用相同的三列：

| 列名 | 含义 |
| --- | --- |
| Trace路径 | 本地 Trace 文件路径、HTTP(S) 下载地址，或单元格超链接 |
| 开始时间 | 该 Trace 时间轴上的毫秒时间戳，含起点；允许小数 |
| 结束时间 | 同一 Trace 时间轴上的毫秒时间戳，不含终点，须大于开始时间 |
| 应用名（可选） | 每行的应用名称；不用于猜测 Trace 进程名或线程名 |

若 Excel 没有「应用名」列，通过命令的 `--app-name` 给整批区间指定应用名。
也可使用 `开始时间(ms)`／`结束时间(ms)` 或 `start_ms`／`end_ms` 作为列名。
二进制 `.sys` 内部为纳秒时间轴，PerfSage 会将 Excel 毫秒值乘以 1,000,000
后再匹配，不要求用户预先换算。

每行是一段待调查时间窗口，不代表一帧，也不直接计入丢帧数。一个 Trace
可以有多行。若单元格既有显示文字又有超链接，以超链接地址为准。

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
下载索引只保存 URL 哈希，不保存可能含访问令牌的完整地址。不同 URL 即使
指向同一文件，在首次取得内容前不能安全地认定相同；相同内容下载后以
SHA-256 合并存储。

原生 `.sys` 使用现有解析器。其他二进制 Trace 格式沿用 vNext 的
`trace_conversion` 配置：需要在 `--config` 指定转换器及其版本，不会
假定未知二进制格式可直接解析。

Fence 区间是外部观测到的时间窗，不一定覆盖造成该间隔的整帧。分析会向前
回看至少 200 ms、至多 1 s（区间越长，回看范围相应扩大），查找最近的
前序绘帧，并对候选帧的完整时段复用帧内根因分析。前序候选与区间内绘帧
分别计数，不将前序帧直接认定为致因帧。报告按总览、根因、应用、帧分析
四页展示，已支持的帧内结论复用既有关键 Trace 图组件。

“应用未绘帧”“应用未送显”目前仅作为待核实的区间现象：前者要求区间内
未观测到 doFrame；后者还要求 Trace 其他时段确有 PresentFence 送显信号，
但该区间没有。由于“应用名”不是包名且不能对应 Trace 线程，且尚无
应用 buffer 与送显点位的确定关联，不会把这些现象或前序帧的行为直接
断言为该应用造成 Fence 间隔的根因。
# 体验影响判断

PresentFence 间隔、帧长和帧内根因不等于用户一定看到了卡顿。丢帧区间分析会单独给出 `experience_impact`；没有足够证据时为 `undetermined`，不会把缺少打点解释为“无影响”。报告仅突出有明确低可感知依据的区间，帧内原因仍照常保留。

- Trace 显式标记 `FIRST_DRAW_FRAME`：窗口首次绘制通常不造成动画跳帧，标为“通常低可感知影响”。这不能排除启动响应变慢。
- Trace 显式标记孤立的 `PredictionError`：显示预测偏差通常不易察觉；同区间存在多个候选帧时不作此判断。
- 触摸后的首帧（`ACTION_DOWN` 等）、无 `doFrame`、区间无送显信号：均**不自动判定无影响**。触摸响应延迟、静态画面和应用未送显需要进一步区分。

以后若能取得可靠的窗口可见性、遮挡、屏幕状态和内容更新证据，才可增加后台/被遮挡/静态内容等低影响规则；不能仅靠生命周期或应用名猜测。

依据：[Android FrameMetrics 首绘帧说明](https://developer.android.com/reference/android/view/FrameMetrics)、[Perfetto FrameTimeline 中 PredictionError 与 BufferStuffing 的说明](https://perfetto.dev/docs/data-sources/frametimeline)。其中 BufferStuffing 虽可能保持画面流畅，但会增加输入延迟，不能归为“无体验影响”。
