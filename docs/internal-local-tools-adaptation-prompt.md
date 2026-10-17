# 内部本地脚本适配提示词

请在内部环境为 PerfSage 实现两个独立 Python 脚本，并放在项目根目录的
`local_tools/`；也可以在工作台分析请求的 `configuration.local_tool_directory` 中
指定目录。`local_tools/` 已被 Git 忽略。内部原始操作表、IO 映射文件可以保留在
内部任意可读路径，由脚本读取；PerfSage 不直接读取这些文件。不要提交内部
数据、凭证或真实路径。

完整协议以 [local-tools-contract.md](local-tools-contract.md) 为准。两个脚本都由
PerfSage 当前 Python 解释器执行，接收 `--request-json PATH --result-json PATH`，
将 UTF-8 JSON 写到指定结果文件，成功退出码为 0；不要把标准输出当作接口。

## 1. `scope_catalog.py`

每个数据目录、目标／基线侧只调用一次；请求包含 `data_directory`、`side`，
`sources` 可有多份 Trace，含 `side`、`trace_path`、`trace_id`、`source_id`、`sha256`。
返回该目录该侧的完整操作执行序列，PerfSage 按各 Trace 的时间轴分别匹配，每条输出：

```json
{"schema":"perfsage-local-tool/1","records":[
  {"test_case_name":"用例A","execution_id":"执行1",
   "operation_name":"浏览内容","time_domain":"unix",
   "start_us":1759622401000000,"end_us":1759622404000000}
]}
```

北京时间按 UTC+8 转为 Unix 微秒，声明 `time_domain: "unix"`，不要将开机累计
微秒当成 Unix 微秒。旧 Trace 时间序列仍可声明 `time_domain: "trace"`。
文件名前 `@` 的日期是采集开始的北京时间，后面的数字不是时间，工具不从中
推算开机时刻；PerfSage 负责验证时钟对齐，只有第一条事件时保存近似候选。
`end_us` 必须大于 `start_us`。跨段的同一
操作可返回多条原始区间；不要在脚本中推断操作序号、操作类型、应用名，
也不要重复 `side` 或 Trace 路径。PerfSage 负责注入目标／基线身份、计算
操作序号并将范围关联到帧。

## 2. `io_file_map.py`

PerfSage 解析 Trace 后批量传入 `perfsage-io-conversion-request/1`。逐条读取
`conversion_id`、`source_sha256`、`trace_id`、`raw_identity.dev` 和
`raw_identity.ino`，用内部映射文件查找唯一文件。不能只按 `ino` 查，避免
跨设备或跨 Trace 串号。返回示例：

```json
{"schema":"perfsage-io-conversion-result/1","records":[
  {"conversion_id":"原请求中的 ID","status":"mapped",
   "mapped":{"display_name":"实际文件名"}}
]}
```

找不到返回 `unresolved`，匹配多项返回 `ambiguous`；不得编造文件名。IO
脚本每轮实际调用，不沿用旧映射缓存。请覆盖同一批次多个 dev/ino、重复
dev/ino、未知映射、歧义映射和 UTF-8 文件名的测试。

## 验收与入口边界

通过工作台创建小批量 Trace 分析任务，核对运行目录中的
`local-tools/*.json`、`import.json.local_tool_status` 以及 IO 转换汇总。
脚本缺失、失败或超时不应阻塞 Trace 主分析；`external_jank.py` 是另一个
独立脚本，不属于本次两项适配。

Excel 窗口任务直接保留表内的用例、操作及窗口，不以工具返回范围替换用户窗口。
工具适配必须使用实际会产生调用的 Trace 数据任务验收，并检查每项工具状态和产物；
不能仅凭最终生成报告，就宣称操作目录或 IO 文件名已经成功接入。
