# PerfSage 本地辅助脚本契约

正式 vNext 入口可不传 provider。内部把脚本放在项目根目录的 `local_tools/`
（此目录不纳入 Git），或运行时用 `--tool-dir` 指定其他目录。PerfSage 用当前
Python 解释器执行脚本；每个脚本都接受 `--request-json PATH --result-json PATH`。
脚本必须将 UTF-8 JSON 写到结果路径，退出码为 0。标准输出不是数据接口。

普通输入来自 `run` / `import` 的 Trace 路径。`scope_catalog.py` 每次只处理
一份 Trace；PerfSage 分别调用目标与基线 Trace，并在请求中给出上下文：

```json
{
  "schema": "perfsage-local-tool/1",
  "jank_mode": "external",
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
`scope_catalog.py` 的请求中 `sources` 始终只有一项，输出不需要重复 `side`
或 Trace 路径。所有时间均为该 Trace 时间轴上的微秒。
`external_jank.py` 仍可收到整轮多份 Trace 的清单。每个结果文件均使用
`{"schema":"perfsage-local-tool/1","records":[...]}`。

## 脚本名称与返回记录

| 脚本 | 调用时机 | `records` 内容 |
| --- | --- | --- |
| `scope_catalog.py` | 每份 Trace 导入时调用一次 | 每条只需 `test_case_name`, `execution_id`, `operation_name`, `start_us`, `end_us`。PerfSage 注入目标/基线和 Trace 身份，并按同一用例执行中的首次出现顺序计算操作序号。同一次操作跨多段时返回多条。 |
| `external_jank.py` | 仅 `jank_mode=external` | 每条是一帧：`side`, `trace_id`, `trace_path`（推荐）, `frame_id`, `frame_start_time_us`, `frame_duration_ms`, `thread_id`；可选 `application_name`, `test_case_name`, `test_case_execution_id`, `operation_name`, `operation_index`, `operation_type`。一条只算影响一帧。 |
| `io_file_map.py` | 解析完 Trace 后，发现 dev/ino 时批量调用 | 采用下述 IO 批量转换契约。脚本可以自己读取内部生成的映射文件，不需把映射表复制给 PerfSage。 |

IO 脚本请求采用现有 `perfsage-io-conversion-request/1`：`records` 每条包含
`conversion_id`, `source_id`, `trace_id`, `source_sha256`,
`raw_identity:{"dev":"...","ino":...}` 以及 `occurrences`。脚本返回：

```json
{
  "schema": "perfsage-io-conversion-result/1",
  "records": [{
    "conversion_id": "请求中的 conversion_id",
    "status": "mapped",
    "mapped": {"display_name": "实际文件名"}
  }]
}
```

例如 `scope_catalog.py` 可返回：

```json
{"schema":"perfsage-local-tool/1","records":[
  {"test_case_name":"用例A","execution_id":"执行1","operation_name":"浏览内容",
   "start_us":1000000,"end_us":2400000}
]}
```

无法唯一映射的 IO 记录返回 `unresolved` 或 `ambiguous`，不要猜测文件名。
`io_file_map.py` 每轮实际调用，不缓存映射结果，保证内部映射文件更新后生效。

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
