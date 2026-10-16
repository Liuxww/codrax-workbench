# SYS 解析性能排查（2026-10-16）

## 结论与范围

当前自有 SYS 路径并不是完整的 C++ 事实解析器：C++ 解码、生成事件字段文本，
Python 逐事件接收并构建调度、调用栈及其他事实和索引。两份真实 SYS 的隔离测量中，
事实构建用时约为官方 Trace Streamer 导出数据库的 1.9 倍和 2.1 倍，
但该路径内部的 C++ 解码调用仅占总用时约 4%。首要问题是原生迁移边界及逐事件交付，
不是已有证据证明 C++ 二进制读取比官方慢。

Trace Streamer 同样构建事实与索引；不能拿我们的纯解码与它的完整导出比较并宣称更快。
本次没有修改分析实现、原生 ABI、缓存版本、预算或冻结输出，没有切换运行服务。
结论限于 SYS 路径，不外推到文本 ftrace 的 compact 原生索引路径。

## 实测

环境：Windows 10，Python 3.8.3 64 位，8 个逻辑处理器；每项隔离子进程顺序执行，
官方工具使用 Windows 的 `-tn 1 -l E`，每次导出新数据库。OS 缓存未控制，
每阶段每文件仅一次，不能作为 Linux 部署性能或冷盘吞吐承诺。
使用 `build/perfsage-public-lock-markers-20261015.dll`，未重建或替换内核。

| 阶段（累计耗时） | 样本 1，158,501,497 字节 | 样本 2，130,768,750 字节 |
| --- | ---: | ---: |
| 自有 C++ 批量解码，不逐条接收或构建事实 | 3.13 s | 3.12 s |
| 自有 C++ 解码 + Python 接收全部事件 | 22.64 s | 24.83 s |
| 自有 TextTraceSession 完整事实构建 | 70.82 s | 67.74 s |
| 上一行中 C++ batch 调用的累计时间 | 2.44 s | 2.46 s |
| 官方工具构建事实并导出 SQLite | 37.43 s | 31.80 s |
| 自有三种测量各自的已识别事件数量 | 2,840,204 | 2,341,843 |

这些行是独立运行的累计时间，不是可直接相加的分段；两行相减只能估算额外成本。
事实阶段除原生 open/format/batch/close 及 Python 元数据读取以外的时间分别为
68.28 s、65.16 s，包含 Python 转换、事实/索引构建、模式导入等，
并未将剩余时间全部精确归入某个函数。元数据读取约 0.02 s，native open 约 0.09 s。

100 ms 采样的进程树 RSS 峰值：自有事实阶段约 1183/993 MiB，
官方导出约 914/724 MiB。RSS 可能重复计入共享页，不是 USS 或精确内存峰值。

官方导出包含事实构建和落盘，但不包含 PerfSage 的导出校验、文件映射补取、
后续窗口查询；自有 facts 测量包含 TextTraceSession 建索引，但不包含后续 snapshot
展开和阶段缓存序列化。两者事实能力也不完全一致，本次没有证明输出完全等价，
没有测量完整 CLI、4000 份 Trace、热应用缓存或并发吞吐。

原始测量、阶段日志和新导出数据库保存在本地产物目录
`outputs/sys-parse-stages-20261016/`，汇总为 `result.json`；真实输入与数据库不提交。

## 原因及源码证据

1. **解码后仍逐事件经过 Python。** `native_sys.iter_records` 对每条 Row 调用
   `ctypes.string_at(...).decode(...)`，调度字段再 split、zip、构造字典并做语义转换，
   随后产出 Python 元组。ABI 已按 4096 条批处理，并非每事件一次 FFI 调用；
   单纯增加 batch_size 不会消除数百万次 Python 转换。
2. **SYS 的事实状态机没有走完整原生构建。** `native_trace.trace_records` 的
   direct_sys 分支把 scheduler/markers 标为 fallback，交由 TextTraceSession
   的 Python 循环构造事实；末尾还为各线程建立 StateIndex。
   这解释了为什么 lexer_backend=cpp 并不代表全部解析工作都在 C++。
3. **边界存在文本往返。** `native/sys_decoder.cpp` 的 Reader::decode 为通用事件
   构造字段名/值 vector，将整数转字符串，再拼接 key=value；调度字段另存一份
   NUL 分隔文本，Python 再还原结构。字段查找、字符串分配及双份格式化也是可改进点，
   但本次原生调用只有约 2.5 s，不能将其列为总耗时的第一原因。
4. **事实交付策略不同。** 官方路径在原生进程构建事实并持久化数据库，PerfSage
   通过 TraceStreamerIndex 按所需范围读取；自有 SYS 路径先全量生成 Python 事实，
   snapshot 后续还会展开调用树并交付阶段缓存。官方不是“不构建事实”，
   而是避免把全量原始事件送到 Python 再构建。

当前通用解码器排序的是页目录，并通过堆合并事件；不是先保存并排序全部事件对象。
已有维护记录中“全事件排序”的描述不应作为本次瓶颈依据。
官方编译选项未在本次核验；自有标准构建脚本使用 clang/GCC `-O3` 或 MSVC `/O2`，
不能在没有测量证据时归因为 Debug 编译。

## 实际入口与部署诊断

`vnext.engine._snapshot_source` 对 openharmony_sys 先尝试官方 prepare/discovery，
工具不可用或抛出 TraceStreamerError 时进入自有路径。检查日志：

```text
stage=parse backend=trace_streamer status=fallback next_backend=perfsage_native
stage=parse backend=perfsage_native status=running
```

有第一条时，整个 parse 耗时还可能包含官方失败尝试；当前测量刻意隔离了两条路径，
不能把失败尝试的时间算成自有 C++ 解码时间。缓存命中也需分开比较：
官方已有数据库的复用和自有首次解析不是公平对照。

## 后续优化顺序

1. 沿既有事实/内核契约将 SYS 调度与 marker 事实构建接入 C++，复用已有原生构建器，
   不另建一套 Python 规则。交付紧凑数值列与字符串字典，避免事件文本往返。
2. 在源级原生会话/索引保留完整事实，Python 按窗口和事实族获取所需数据。
   不能为提速删除操作页所需的非 Jank 基础帧或其他执行的事实。
3. 再优化 C++ format 预编译、字段偏移缓存和字符串分配；此项当前收益上限较小。
4. 同字段、同事件顺序、同预算和半开区间进行事实对照，再测事实就绪及端到端时间、
   内存和并发吞吐；保留缺失/损坏诊断，不能用少解析事实换取表面提速。

增加 Python 线程、只调 batch_size 或先优化页排序都没有解决已测出的主要开销。
消除当前边界开销有明显空间，但不能据此承诺达到 3 秒完整解析。

## 复现

从仓库根目录执行，输出目录必须是新目录，防止复用官方导出缓存。
替换两个真实输入路径，不必将输入拷入仓库：

```powershell
$env:PYTHONPATH='src'
outputs/workbench-local/venv/Scripts/python.exe scripts/benchmark_sys_parse_stages.py `
  'D:/traces/sample-1.sys' 'D:/traces/sample-2.sys' `
  --native build/perfsage-public-lock-markers-20261015.dll `
  --output outputs/sys-parse-stages-new
```

需要 psutil；Linux 可换为部署虚拟环境 Python 和实际 `.so` 路径。
Linux 官方命令不传 Windows 的 `-tn`，线程数由该工具自身实现决定。
`--modes` 可重排测量顺序，以检查 OS 缓存和运行波动。
