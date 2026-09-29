# 外部时间区间分析输入

丢帧区间和应用启动使用两份独立的 `.xlsx`。两份表至少使用相同的三列：

| 列名 | 含义 |
| --- | --- |
| Trace路径 | 本地 Trace 文件路径、HTTP(S) 下载地址，或单元格超链接 |
| 开始时间 | 该 Trace 时间轴上的微秒时间戳，含起点 |
| 结束时间 | 同一 Trace 时间轴上的微秒时间戳，不含终点，须大于开始时间 |
| 应用名（可选） | 每行的应用名称；不用于猜测 Trace 进程名或线程名 |

若 Excel 没有「应用名」列，通过命令的 `--app-name` 给整批区间指定应用名。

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

第一版会对区间内观测到的 doFrame 逐帧复用既有确定性根因分析，多个候选帧
在区间级按结论汇总；窗口内没有可用 doFrame 时转向活跃线程事实。由于
“应用名”不是包名且不能对应 Trace 线程，报告把线程归属标记为未验证。
没有进程、buffer 或明确绘帧链路证据时，不能把某个候选线程的行为断言为
该应用导致 Fence 间隔的原因。
