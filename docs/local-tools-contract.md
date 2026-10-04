# PerfSage 本地辅助脚本契约

正式 vNext 入口可不传 provider。内部把脚本放在项目根目录的 `local_tools/`
（此目录不纳入 Git），或运行时用 `--tool-dir` 指定其他目录。PerfSage 用当前
Python 解释器执行脚本；每个脚本都接受 `--request-json PATH --result-json PATH`。
脚本必须将 UTF-8 JSON 写到结果路径，退出码为 0。标准输出不是数据接口。

`scope_catalog.py` 按分析数据目录返回完整的操作执行序列。同一目录、同一目标/基线侧导入时只调用一次，PerfSage 根据当前数据时间区间匹配序列，不要求工具逐 Trace 判断操作归属。请求如下：

```json
{
  "schema": "perfsage-local-tool/1",
  "jank_mode": "external",
  "data_directory": "/absolute/path/to/case-data",
  "side": "target",
  "sources": [{
    "source_id": "source-...",
    "side": "target",
    "trace_path": "/absolute/path/to/a.ftrace",
    "trace_id": "a.ftrace",
    "sha256": "..."
  }]
}
```

`side` 是 `target` 或 `baseline`，由 PerfSage 从 `--baseline` 判断；
`scope_catalog.py` 的请求中 `sources` 是该目录、该侧的 Trace 上下文清单，输出不需要重复 `side`、Trace 路径或帧号。操作开始结束时间必须与当前分析数据使用同一时间轴，单位为微秒；不同 Trace 若使用不同起点，工具应先给出同一时间轴上的序列，不能直接混用相对时间。
`external_jank.py` 仍可收到整轮多份 Trace 的清单。每个结果文件均使用
`{"schema":"perfsage-local-tool/1","records":[...]}`。

## 脚本名称与返回记录

| 脚本 | 调用时机 | `records` 内容 |
| --- | --- | --- |
| `scope_catalog.py` | 每个数据目录、每侧导入时调用一次 | 返回操作执行序列。每条包含 `test_case_name`, `execution_id`, `operation_name`, `start_us`, `end_us`。PerfSage 自行按时间匹配当前数据的用例和操作；完整序列保存在本次运行中，后续查序列不重复调用工具。 |
| `external_jank.py` | 仅 `jank_mode=external` | 每条是一帧：`side`, `trace_id`, `trace_path`（推荐）, `frame_id`, `frame_start_time_us`, `frame_duration_ms`, `thread_id`；可选 `application_name`, `test_case_name`, `test_case_execution_id`, `operation_name`, `operation_index`, `operation_type`。一条只算影响一帧。 |
| `io_file_map.py` | 发现 dev/ino 后，同一运行每个数据目录加载一次 | 直接返回 `dev:{ino:file}` 字典，PerfSage 本地查询。 |

IO 脚本请求及兼容旧协议详见 [vNext 使用文档](perfsage-vnext-usage.md#io-文件身份转换可选)。新请求为 `{"schema":"perfsage-io-map-request/1","data_directory":"...","semantic_version":"..."}`，脚本直接返回：

```json
{"123:456":{"0x123":"ddd.jpg"}}
```

例如 `scope_catalog.py` 可直接返回以下执行序列，也兼容原有 `{"schema":"perfsage-local-tool/1","records":[...]}` 外层：

```json
[
  {"test_case_name":"用例A","execution_id":"执行1","operation_name":"浏览内容",
   "start_us":1000000,"end_us":2400000},
  {"test_case_name":"用例A","execution_id":"执行1","operation_name":"打开详情",
   "start_us":2400000,"end_us":3000000}
]
```

PerfSage 使用 `[start_us,end_us)` 区间匹配；当前数据有结束时间时要求完整包含。跨操作边界、同一区间有冲突归属、目录或目标/基线侧不同，均不强行归属。IO 查不到键时记录 `unresolved`，不猜测文件名；同一运行复用完整映射，新的运行重新加载。

## 失败与降级

- 缺少脚本：记录 `not_installed`，不阻塞 Trace 分析。
- 非零退出、超时（单脚本默认 120 秒）、结果文件缺失或格式错误：记录
  `failed`，主流程继续；错误写入日志及该轮 `import.json.local_tool_status`。
- `external_jank.py` 失败时仍保持 `external` 模式，不切到帧长或帧间隔，
  因而可能没有可分析的丢帧；这比悄悄更改丢帧口径安全。
- 点击、滑动和应用生命周期由 PerfSage 从应用线程上的
  `ACTION_DOWN/MOVE/UP`、`ActivityStart/Resume/Pause/Stop` 标记提取；
  同时兼容 `ActivityPasue` 拼写。不调用本地脚本；缺少标记时不使用该锚点，
  亦不拿线程生灭冒充应用生命周期。
  用例/操作范围缺失时报告按
  Trace 可识别的维度组织；IO 映射失败时保留 dev/ino。

例如：

```bash
python scripts/run_trace_vnext.py run /data/traces \
  --jank-mode frame_duration --tool-dir /opt/perfsage-local-tools \
  --workspace outputs/real-run
```

内部数据路径、字段映射和文件名解析逻辑都留在这些本地脚本里，PerfSage
只接收以上脱敏后的结果。应用启动的时间点文件沿用独立的启动入口，不应
混入丢帧帧号或 IO 映射接口。
