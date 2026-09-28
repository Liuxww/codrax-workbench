# Trace 输入与统一事实层

PerfSage 分析逻辑只消费 `perfsage-trace-facts/1`，不直接依赖输入容器。

```text
文本 ftrace/atrace ── PerfSage 流式解析器 ─┐
HiTrace .sys ── 官方转换器 ── 文本 Trace ─┼─ perfsage-trace-facts/1 ─ 分析与报告
.htrace/Perfetto ── 官方转换器 ── 文本 Trace┘
```

## 当前可用路径

- 文本、gzip 文本、systrace HTML、受限 ZIP：PerfSage 直接读取。
- 二进制：配置官方外部转换器输出 `text_ftrace`，再进入与原生文本输入完全
  相同的解析、缓存、分析和报告链路。PerfSage 不建设二进制协议解码器。
- 已存在的 `normalized_facts_json` 外部适配能力可以保留兼容，但不是当前
  二进制接入主路线，也不扩展为 PerfSage 自有解码实现。
- 没有真实二进制样本时，不对 `.sys`、`.htrace` 的协议进行猜测。

统一事实 JSON 使用信封：

```json
{
  "schema": "perfsage-trace-facts/1",
  "facts": {
    "event_count": 2,
    "first_ns": 1000000000,
    "last_ns": 1010000000,
    "thread_names": {"10": "main"},
    "states": {"10": [[1000000000, 1010000000, "running", 1, 2, 0]]}
  }
}
```

未出现的事件族允许省略，PerfSage 只补空容器，不补造事件。时间倒退、错误
类型、未知 schema 和无效 JSON 会在写入成功缓存前被拒绝。

## 二进制转换配置

```json
{
  "trace_conversion": {
    "enabled": true,
    "semantic_version": "openharmony-streamer-adapter/1",
    "output_format": "normalized_facts_json",
    "timeout_seconds": 600,
    "executable": "C:/tools/perfsage-streamer-adapter.exe",
    "args": ["--input", "{input_path}", "--output", "{output_path}"],
    "extensions": [".sys", ".htrace"]
  }
}
```

这里的 executable 是“Streamer 到统一事实”的适配程序，不是假定官方
Streamer 本身能够直接输出该 JSON。适配器版本参与缓存身份，升级后不会误用
旧结果。

## 首次解析性能基线

下面的命令不读写 PerfSage 解析/结果缓存；它仍会受到操作系统文件缓存影响：

```powershell
python scripts/run_trace_vnext.py trace-benchmark D:\traces `
  --backend numpy `
  --repeat 1 `
  --max-trace-bytes 1073741824 `
  --max-events 20000000 `
  --output outputs\trace-cold-benchmark.json
```

使用 C++ 文本扫描器时先构建并设置 `PERFSAGE_NATIVE_LIBRARY`，再将 backend
改为 `cpp`。结果包含每个来源的事件数、解析后端、耗时、MiB/s 和 events/s。

```powershell
python scripts\build_vnext_native.py
$env:PERFSAGE_NATIVE_LIBRARY=(Resolve-Path build\perfsage_vnext.dll).Path
python scripts\run_trace_vnext.py doctor --require-native
```

Linux 默认产物为 `build/libperfsage_vnext.so`。正式批量分析首先完成文本路径
验收；二进制适配不会替代这一交付门。当前实现按文件使用进程池解析，导入期
的哈希与格式探测使用最多 8 个线程，并在直接文本解析的同一次文件扫描中计算
完整性 SHA-256，避免解析结束后再次读取整份文件。

## 得到真实二进制样本后的顺序

1. 用官方工具确认样本可读并保存工具版本。
2. 配置官方转换器输出文本 Trace，并与官方查看器中的事件数量和关键时间点对账。
3. 记录二进制转换耗时、文本磁盘放大率和 PerfSage 文本解析耗时。
4. 性能优化仅针对转换后的文本扫描、事实构建和后续计算；不在 PerfSage 内
   重写厂商或 Perfetto 二进制解码协议。
