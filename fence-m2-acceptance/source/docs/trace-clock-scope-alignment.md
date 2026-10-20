# 鸿蒙采集时间与操作序列对齐

2026-10-05 按用户澄清实现：`trace_20251005080000@123456-999.sys` 中前面的日期是开始抓取的北京时间，后缀数字没有时间含义；不是设备开机时刻。解析日期固定使用 UTC+8，不依赖运行电脑时区。帧的 `start_ns/end_ns` 保留开机累计时间，根因、查询窗口和帧影响统计不改为墙钟时间。

换算需要配对锚点：`frame_unix = capture_start_unix + frame_trace - capture_start_trace`。Trace 内的单个开机累计值本身无法给出设备开机的北京时间。`trace_clock.py` 提供窄的锚点和换算接口，入口装配到每个来源，再由 `local_tools.apply_scopes` 匹配操作。目录调用次数、顺序、侧别及半开区间语义保持兼容。

处理边界：

- `trace_event_clock_sync` 的事件 Trace 时间和 `realtime_ts` Unix 毫秒可直接配对；多同步点的偏移区间冲突时不使用单一偏移。锚点只保留偏移极值，避免复制大批事件。文本、原生快速索引及按窗口加载使用共享的锚点逻辑；窗口之外的时钟锚点也会保留。
- 窄事实接口收到已核实的 `capture_start_ns` 时，可与文件名时间配对。文件名秒精度产生不足 1 秒的不确定区间，只有整个可能帧区间均被操作包含时才写入确定 `scope`。
- 按用户明确的采集约定，仅有文件名及 first_ns 时，当前实现以二者配对，记录 `filename_and_first_observed_event` 与 `filename-first-event/2`，不额外扩大操作窗口。Trace Streamer 接入将 `trace_range.start_ts` 作为 first_ns；需要其与帧时间同域。不同 Trace 分别建立偏移，不复用首周期偏移。本次多执行覆盖修复没有改变该时钟实现。
- 无锚点、格式错误、跨操作边界、冲突范围不强行归属。不同来源分别对齐，不据此逐帧配对。原工具 Trace 微秒序列仍可用 `time_domain: "trace"`；北京时间转换后的 Unix 微秒用 `time_domain: "unix"`。未声明的现代 Unix 微秒自动识别，建议工具明确声明。

同步事件的单位与实际封装依据 [OpenHarmony MarkClockSync 源码](https://github.com/openharmony/hiviewdfx_hitrace/blob/master/utils/common_utils.cpp#L76-L120)：函数向 trace_marker 写入 Unix 毫秒，也可能另写 parent_ts。实现兼容 `print`、`tracing_mark_write`、`trace_marker` 内的同步载荷与独立事件；仅有 parent_ts 不当作墙钟锚点。普通 B/E 函数名包含同步文字也不产生锚点。

缓存与旧输出：解析器版本更新到 `trace-parser/20-clock-sync-anchors`，重读事实以保存时钟锚点，避免旧缓存缺字段。原生库增加保留 `trace_event_clock_sync`，需要重编译；旧库没有此事件时安全保留候选。本次测试的独立库在 `outputs/current-quality/native-clock/perfsage_vnext.dll`，没有覆盖已有 `build` 库。历史报告不自动改写；重新分析会增加来源 `clock_alignment` 与逐帧 `scope_alignment`，可验证的 Unix 操作序列将补充用例/操作标签；根因和影响耗时的原 Trace 时间轴保持不变。

复现（仓库根目录，现有 Anaconda Python/Windows Clang 工具链）：

```powershell
python scripts/build_vnext_native.py --output outputs/current-quality/native-clock/perfsage_vnext.dll
$env:PERFSAGE_NATIVE_LIBRARY='F:\Pythonproject\PerfSage\outputs\current-quality\native-clock\perfsage_vnext.dll'
python -m pytest -q tests/test_trace_clock_scopes.py tests/test_vnext_local_tools.py tests/test_function_frame_contracts.py tests/test_evidence_capabilities.py --tb=short --junitxml=outputs/current-quality/trace-clock-final.xml
python -m pytest -q tests/test_native_trace.py tests/test_sys_trace.py tests/test_sys_ordered_decoding.py --tb=short --junitxml=outputs/current-quality/trace-clock-native-regression.xml
python scripts/accept_native_values.py --library outputs/current-quality/native-clock/perfsage_vnext.dll --output outputs/current-quality/trace-clock-native-values
```

专项与相关契约 44 passed；新增时钟测试覆盖文件名 UTC+8/无效日期/非时间后缀、完整帧覆盖、秒精度边界、无锚点、同步冲突、候选隔离、常量空间保留迟到冲突以及正式双 Trace 导入、三种解析模式、四种同步载荷形式及暖缓存重放。原生与 SYS 回归另含新增的 parent_ts/普通函数伪锚点负例，为 88 passed、6 failed；失败均为既有原生状态列表与 Python 元组的精确容器断言，保留原失败。8 项原生合成场景的数值及顺序规范化对照通过，不冒充精确容器测试通过。额外查询契约运行仍有既有冻结摘要失败，其人工构造输入不含本次时钟锚点，不更新冻结基线。日志及 XML 在 `outputs/current-quality/trace-clock-*.log/xml`。未使用私人 Trace，商用设备时间锚点与操作日志的真实关联仍待验证。

最终加强非法/重复 realtime_ts 检查后，单独时钟测试 29 passed，产物为 `trace-clock-unit-final.log/xml`；与前述矩阵有重叠，不累加测试数量。
