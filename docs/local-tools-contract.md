# codrax 本地辅助脚本契约

版本查询与 Trace 下载已接通，见 [内部 Agent 本地版本工具适配指南](internal-agent-version-local-tools-guide.md)。它复用下述 request/result 文件调用约定，但使用独立 `perfsage-version-source/1` 消息，不走 records 解析。配置 version_source.transport=local 后，工作台按需调用 `local_tools/version_source.py`，无需另外启动服务；辅助脚本的分析调用名单仍按本文约定。

正式 vNext 入口可不传 provider。内部把脚本放在项目根目录的 `local_tools/`
（此目录不纳入 Git），或运行时用 `--tool-dir` 指定其他目录。codrax 用当前
Python 解释器执行脚本；每个脚本都接受 `--request-json PATH --result-json PATH`。
脚本必须将 UTF-8 JSON 写到结果路径，退出码为 0。标准输出不是数据接口。

`scope_catalog.py` 按分析数据目录返回完整的操作执行序列。同一目录、同一目标/基线侧导入时只调用一次，codrax 根据当前数据时间区间匹配序列，不要求工具逐 Trace 判断操作归属。请求如下：

共享工程目录允许集中存放 `用例名_stepinfo.txt`，文件不必位于用例目录内。
主程序在同一侧、注册根、所选工程目录及上下文内按文件名精确匹配用例名，把匹配的全部
文件作为 `operation_files` 传入各执行目录的请求；同一用例多个执行可以共用 TXT。
只有后缀匹配忽略大小写，用例名保留大小写、下划线和前导零。工具仍须返回文件中的
用例名、执行 ID、操作名、起止时间和时间域；文件名绑定不替代返回身份校验。
旧用例内 casesteptime 文件与显式旧辅助输入继续兼容；inode 输入沿用目录绑定。

返回列表必须包含目录中的全部执行 ID，保留前导零，并与用例目录身份一致。目录级操作通常不要填写 `source_id`：不能将 `sources[0].source_id` 复制到其他 Trace 或其他执行的操作记录上。只有操作确实专属于某份 Trace 时才绑定其 source_id。相同用例／执行出现在多个辅助目录时，各目录操作分别归属，不能跨目录借用。操作页展示不再使用目标故障操作白名单；正常目标也保留基础帧事实参与操作对比。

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

`side` 是 `target` 或 `baseline`，由 codrax 从 `--baseline` 判断；
`scope_catalog.py` 的请求中 `sources` 是该目录、该侧的 Trace 上下文清单，输出不需要重复 `side`、Trace 路径或帧号。操作开始结束时间单位为微秒。可用 `time_domain: "unix"` 返回北京时间经 UTC+8 转为 Unix 时间戳的序列；也兼容 `time_domain: "trace"` 的原 Trace 时间轴。未声明时，2000 年以后的 Unix 微秒值识别为 `unix`，其余沿用旧 `trace` 口径；建议明确声明，避免单位误用。多个 Trace 的开机累计时间不同，不能直接混用。

鸿蒙文件名中 `@` 前的 14 位日期按北京时间读取，表示采集开始的墙钟时间；`@` 后的数字不当作时间，也不从中推算开机时刻。帧本来的开机累计时间不改写。转换关系为 `帧 Unix 时间 = 采集开始 Unix 时间 + (帧 Trace 时间 - 采集开始 Trace 时间)`。

Trace 的 `trace_event_clock_sync` 可提供事件时间和 `realtime_ts`（Unix 毫秒）的直接配对，各 Trace 独立对齐；同步点冲突时保留不可对齐。窄事实接口也接受已核实的 `capture_start_ns`，与文件名开始时间配对，文件名只有秒精度时匹配会计入该不确定区间。按当前用户明确的采集约定，没有同步点和 capture_start_ns 时，将文件名北京时间与本 Trace 的 first_ns 配对，记录 origin=filename_and_first_observed_event、contract=filename-first-event/2；Trace Streamer 路径的 first_ns 来自 trace_range.start_ts，必须与帧 ts 处于同一内核时钟域。各执行与各 Trace 分别换算，不能把首周期的偏移用于后续 Trace。此处说明现有实现，本次操作覆盖修复不改变时钟规则。

原生快速索引与大文件窗口模式同样保存时钟同步锚点；更新原生代码后应重新构建库（`python scripts/build_vnext_native.py`）。旧库缺少此事件时安全降级为候选，不强行归属。解析缓存版本已更新，原始 Trace 区间、查询预算和根因规则保持原口径。
`external_jank.py` 仍可收到整轮多份 Trace 的清单。每个结果文件均使用
`{"schema":"perfsage-local-tool/1","records":[...]}`。

## 脚本名称与返回记录

| 脚本 | 调用时机 | `records` 内容 |
| --- | --- | --- |
| `scope_catalog.py` | 每个数据目录、每侧导入时调用一次 | 返回操作执行序列。每条包含 `test_case_name`, `execution_id`, `operation_name`, `start_us`, `end_us`。codrax 自行按时间匹配当前数据的用例和操作；完整序列保存在本次运行中，后续查序列不重复调用工具。 |
| `external_jank.py` | 仅 `jank_mode=external` | 每条是一帧：`side`, `trace_id`, `trace_path`（推荐）, `frame_id`, `frame_start_time_us`, `frame_duration_ms`, `thread_id`；可选 `application_name`, `test_case_name`, `test_case_execution_id`, `operation_name`, `operation_index`, `operation_type`。一条只算影响一帧。 |
| `io_file_map.py` | 发现 dev/ino 后，同一运行每个数据目录加载一次 | 直接返回 `dev:{ino:file}` 字典，codrax 本地查询。 |

IO 脚本的目录请求与逐条转换协议见本节及下文示例；适配入口见[本地脚本适配说明](internal-local-tools-adaptation-prompt.md)。目录请求为 `{"schema":"perfsage-io-map-request/1","data_directory":"...","semantic_version":"..."}`，脚本直接返回：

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

codrax 使用 `[start_us,end_us)` 区间匹配；当前数据有结束时间时要求完整包含。跨操作边界、同一区间有冲突归属、目录或目标/基线侧不同，均不强行归属。IO 查不到键时记录 `unresolved`，不猜测文件名；同一运行复用完整映射，新的运行重新加载。

## 失败与降级

- 缺少脚本：记录 `not_installed`，不阻塞 Trace 分析。
- 非零退出、超时（单脚本默认 120 秒）、结果文件缺失或格式错误：记录
  `failed`，主流程继续；错误写入日志及该轮 `import.json.local_tool_status`。
- `external_jank.py` 失败时仍保持 `external` 模式，不切到帧长或帧间隔，
  因而可能没有可分析的丢帧；这比悄悄更改丢帧口径安全。
- 点击、滑动和应用生命周期由 codrax 从应用线程上的
  `ACTION_DOWN/MOVE/UP`、`ActivityStart/Resume/Pause/Stop` 标记提取；
  同时兼容 `ActivityPasue` 拼写。不调用本地脚本；缺少标记时不使用该锚点，
  亦不拿线程生灭冒充应用生命周期。
  用例/操作范围缺失时报告按
  Trace 可识别的维度组织；IO 映射失败时保留 dev/ino。

当前产品入口为工作台。在任务的 `configuration.local_tool_directory` 指定脚本目录，
通过工作台提交小批量数据，检查本轮 `import.json.local_tool_status` 和工具结果。
独立分析 CLI 已退役；不再使用 `run` 或 `--tool-dir` 作为部署接口。

内部数据路径、字段映射和文件名解析逻辑都留在这些本地脚本里，codrax
只接收以上脱敏后的结果。应用启动的时间点文件沿用独立的启动入口，不应
混入丢帧帧号或 IO 映射接口。
