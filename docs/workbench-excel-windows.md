# Excel 时间窗上传

在“数据接入 → 上传文件”下载 Excel 时间窗模板。Excel 接入只上传 `.xlsx` 窗口表；Trace 接入上传 Trace 或 ZIP，不要求两种文件同时上传。Excel 内填写服务可访问的 Trace 路径、HTTP(S) 链接或已登记资产引用。

模板第一张表“时间窗”参与导入，第二张表提供填写说明和示例。模板没有预填分析行，直接上传空模板会报无有效窗口，避免示例进入真实分析。

| 列 | 要求 |
| --- | --- |
| Trace文件 | 必填。服务可访问的本地路径、HTTP(S) 链接，或已登记资产的文件名／ZIP 内相对路径；资产引用必须唯一匹配 |
| 应用名 | 必填。被调查应用名称 |
| 开始时间(ms) | 必填。Trace 内时间坐标，非负数，允许小数 |
| 结束时间(ms) | 必填。严格大于开始时间 |
| 用例名、操作名 | 可选。保持行上的业务标签 |

窗口采用半开区间 `[开始时间, 结束时间)`。手机开机累计时间若以秒提供，乘以 1000 后填写；不填北京时间、Unix 时间戳或 Excel 日期，不从文件名推算窗口。每行一个窗口，支持同一 Trace 多行和多个 Trace，空行忽略。

提交分析时选择窗口表数据集及 Fence 或启动分析。引用已登记 Trace 时可同时选择对应数据集；直接路径和下载链接由输入接入处理。同名且无法唯一匹配时报告歧义，不选择第一个文件。窗口来自 Excel，不额外填写窗口 JSON。

时间窗丢帧分析按"相邻两个 Fence 结束时间之差"判定故障，超过阈值即算一条。该阈值默认是两倍刷新周期（60 Hz 下 33.3 ms），现在可以按任务覆盖：请求字段 `fence_gap_threshold_ms`（不小于 1 ms），对应分析配置 `jank_detection.fence_gap_ms`。不传时与改动前完全一致；它只影响这一处比较，帧窗口判定与 Fence 帧选择仍用刷新周期。

模板通过登录后的 `GET /api/workbench/v1/templates/windows.xlsx` 下载，随 wheel 分发。解析复用 `vnext.window_inputs`，工作台保留相对引用用于登记资产匹配；独立分析 CLI 已退役。原有历史任务及根因规则不变。

验证命令：

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest tests/test_workbench_excel_windows.py tests/test_workbench_inputs.py tests/test_workbench_scheduler.py tests/test_workbench_web.py tests/test_vnext_window_inputs.py -q
node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js
```
