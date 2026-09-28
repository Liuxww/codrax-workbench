# PerfSage 原生 Trace 提取（第一阶段）

`perfsage.native_trace` 直接读取 UTF-8 文本 ftrace/atrace，也支持 gzip 压缩的同类文本、包含明确 `trace-data` script 的 systrace HTML，以及仅含一个上述有效载荷的受限 ZIP 容器，不依赖内部 provider。vNext 的状态、函数、唤醒、Binder、IO、频率与中断事实均从该索引提取；外部接口只需继续提供业务指标及其 Trace 定位。它不是完整的跨格式帧识别器。

## 已实现

- `sched_switch` + `sched_wakeup` / `sched_wakeup_new` / `sched_waking` 重建 Running、Runnable、Sleep、D 状态区间；`sched_waking` 与随后重复的 wakeup 不会伪造第二段等待边。
- 同步 `B|pid|name` / `E` marker 函数树，按事件头 TID 维护调用栈。内部时间戳使用整数纳秒，接口时间单位为微秒。
- 函数内状态时长来自调度区间交集。覆盖不完整时只返回 `observed_state_lower_bounds_ms` 和未知时长，不伪造精确状态字段。
- 唤醒来源图沿等待区间递归查询来源线程状态，携带 switch-out / wakeup 行号、等待区间和唤醒时间。`causal_claim=false`：唤醒发出线程可能处于中断上下文，不能直接认定为阻塞者。
- 解析 `sched_pi_setprio`、CPU 频点、`sched_blocked_reason`、typed Binder 端点和 block IO issue/complete；只在事务 ID 唯一且顺序成立时配对 Binder，且不把端点配对冒充等待 owner。
- 记录 `sched_process_fork/task_newtask` 与 `sched_process_exit/free` 的线程生命周期；查询跨越同一 TID 的多个 incarnation 时标记身份冲突并停止根因升级。
- 对完整的 frame-like marker 生成轻量 FrameTimeline；相邻 span 只记时序，明确不声明因果。
- 同一 Trace 建索引后重复查询；会话按路径、大小、修改时间缓存，默认最多保留两个会话。首次加载串行加锁，复用后查询只读。
- 输入损坏、缺失唤醒、未闭合 marker 记录 `perfsage.pipeline` 日志。每个 Trace 保留前 20 条详细质量问题及全部问题计数；区间响应另有未知时长。
- 可选的 C++17 扫描层在一次遍历中批量完成物理行切分、标准 ftrace 头、整数纳秒时间戳、TID、CPU、事件名和 body 边界提取，并将高频 `sched_switch`、`sched_wakeup(_new)`、`sched_waking` 及同步／异步 marker 的严格字段直接写入同一列式行数组。对连续且字段完整的输入，原生层还在同一次扫描中直接重建 Running、Runnable、Sleep、D 区间、唤醒等待边以及同步／异步 marker 函数树；发现损坏行、时钟回退、缺失唤醒、marker 身份歧义或连续性冲突时，对应语义分支整体回退 Python，不混合两套不完整结论。Binder、IO、中断等其余因果规则仍由可审查的 Python 状态机处理。NumPy/C++ 区间算子批量计算状态时长、竞争线程覆盖和函数窗口稀疏相交。指定原生后端失败会显式报错，不伪装成加速运行。

EOF 不补齐事件。缺少唤醒事件时，Sleep/D 到 switch-in 之间无法分离等待和就绪，整段保持未知。格式损坏会切断当前连续性，但保留已经闭合的事实。

## 命令行

在仓库根目录 PowerShell 执行：

```powershell
python scripts/query_native_trace.py C:/traces/example.trace --thread-id 1201 --start-us 10000000 --end-us 10021000 --wakeup-chain --output result.json
```

使用 Trace 原始时钟，不能传入时间轴折叠后的显示坐标。

构建并启用项目自有的原生加速库：

```powershell
python scripts/build_vnext_native.py --compiler C:\path\to\cl.exe --output build\perfsage_vnext.dll
$env:PERFSAGE_NATIVE_LIBRARY=(Resolve-Path build\perfsage_vnext.dll).Path
$env:PERFSAGE_INTERVAL_LIBRARY=$env:PERFSAGE_NATIVE_LIBRARY
python scripts/run_trace_vnext.py run D:\traces --backend cpp --workspace outputs\vnext
```

构建脚本同时支持 MSVC、GCC 与 Clang。编译器路径由部署环境明确提供，项目不会依赖 Codrax 私有工具链。未设置原生库时默认使用 Python 词法层与 NumPy 算子。

当前可复现热点基准（合成数据、操作系统文件缓存未清理）中，2 万函数区间 × 2 千查询窗口的稀疏相交，C++ 相对 NumPy 约 3.25 倍；8 万事件、约 5.94 MiB 文本 Trace 的“扫描 + 调度语义 + marker 函数树”端到端建会话，在两次同轮五次中位对照里约为纯 Python 的 1.37～1.60 倍。绝对耗时会随机器负载明显波动，因此以同轮相对值为准。该结果不把尚未原生化的 Binder、IO、中断状态机冒充完整 C++ Trace 引擎。

批量调度本身同样重要：`outputs/vnext-hotpath-batched.json` 的 200 个窗口样例中，一次批量查询相对逐窗口重复查询约快 16.23 倍。vNext 因此按 Trace 批量执行浅层窗口、线程排名和未命中的深查窗口，再将结果写回单窗口缓存；不能只提高并发数而继续重复建索引。

日常快速基准默认仅用 10 个窗口对照，避免故意逐窗口重算的旧路径拖慢开发；需要复现 200 窗口压力对照时使用 `python scripts/benchmark_vnext_hotpaths.py --window-query-cap 200 --output outputs/vnext-hotpath-batched.json`。压力对照用于量化批处理收益，不属于日常回归。

## 旧流程的可选桥接

在构造 `ProviderSession` 前包装现有 provider：

```python
from perfsage.native_trace import NativeThreadTraceProvider
from perfsage.provider_v2 import ProviderSession

provider = NativeThreadTraceProvider(existing_provider, {
    ('target', 'target-trace-id'): 'C:/traces/target.trace',
    ('baseline', 'baseline-trace-id'): 'C:/traces/baseline.trace',
})
session = ProviderSession(provider)
facts = session.extract_thread(
    side='target', trace_id='target-trace-id', thread_id=1201,
    start_time_us=10000000, end_time_us=10021000,
)
```

这段包装只用于旧流程逐步迁移。vNext 正式入口不调用 `provider_v2`：数据库、帧列表等业务信息通过独立指标导入契约进入；Trace 事实由 PerfSage 自己提取。旧桥接中的路径映射必须显式包含 side，未配置不会串用另一版本。线程 ID 和区间参数目前需要整数，批量请求共用一次加载。

返回的 `wakeup_source_graph` 是证据图，不是现有 `wakeup_trees` 所要求的阻塞依赖树，因此不填充该字段。现有验证器会记录缺少依赖树的提示，同时保留函数分析。上层根因分析尚未消费这个来源图；这阶段没有宣称已完成锁/Binder 根因闭环。

## 性能和预算

输入扫描与索引构建需要 O(E + S log S + F log F + W log W) 时间、O(E) 内存上界，其中 E 为事件数，S/F/W 为状态、函数和唤醒记录数。排序按线程进行。区间状态合计使用前缀和与二分查询；函数窗口关联使用受内存上限约束的 NumPy 分块或 C++ sweep-line，不建立全量笛卡尔结果。输出状态切片额外消耗 O(K)。

默认输入上限 256 MiB、100 万事件、单行 64 KiB、marker 嵌套 128 层。唤醒图默认深度 8、节点和边分别最多 256；达到图预算会显式返回 `truncated=true`。大文件可在 `TraceSessionPool` 传入输入预算。

文本 Trace 已提供 `build_compact_trace_index()`：C++ 单次顺序扫描持续维护跨读取块的调度状态、唤醒等待边和同步／异步 marker 栈，并原子发布 `psidx/2` 紧凑磁盘索引。索引为固定宽度、无指针格式，Python 通过 mmap 按线程和时间窗口读取，不需要先把整个输入或全部事件转换成 Python 对象。局部损坏只切断受影响的 CPU／线程／marker 栈，并记录 `quality_issues`；不会让完整大 Trace 回退到 Python。索引同时保存 IO、频点、优先级、Binder、线程生命周期和中断的原始资源事件，后续加工仍由 PerfSage 的确定性规则负责。

vNext 正式入口会通过 `ensure_compact_trace_index()` 自动管理索引，键包含 Trace SHA-256、解析器版本、原生库身份和单行预算。同一索引使用排他锁只构建一次，其他进程等待并复用；内容或解析实现变化会得到新索引。`scripts/build_trace_index.py` 仅用于调试和预热，不是正常运行前置步骤。当前不超过 64 MiB 的普通文本 Trace 可直接从 `psidx/2` 生成完整兼容事实；更大 Trace 使用 `compact_discovery_snapshot()` 只保留候选帧／阶段 marker，任务图确定窗口后，`query_snapshot()` 再从 mmap 索引一次批量提取这些窗口覆盖的状态、函数、优先级、IO、Binder 和中断事实。旧根因规则不需要感知数据来自全量或窗口化索引。

## 边界与后续

- 支持 gzip 压缩文本 atrace、显式 `trace-data` 的 systrace HTML，以及仅含一个文本／HTML Trace 有效载荷的 ZIP。ZIP 不落盘解压；压缩包大小、成员数、解压后总量均受预算约束，多 Trace 歧义、加密成员和不支持的载荷会明确拒绝。HTML/ZIP 证据行号对应提取后的 ftrace 载荷，而非容器物理行。尚不支持 Perfetto protobuf 或 HiTrace 二进制。
- Running 表示调度上 CPU 时长，尚未扣除 IRQ/softirq，也不等于函数独占 CPU 成本。
- `sched_switch` 只产生原始 D 区间；随后仅使用相同 PID 的 `sched_blocked_reason` 拆分该次阻塞，`io_wait=1` 的区间归入 IO，其余保留为 D，同一区间不会重复计时。D caller 仍是等待点证据，不伪造锁 owner。
- IO 文件身份仅采集相同 PID、IO 区间内的 `mm_filemap_add_to_page_cache.dev + ino`，再交由可配置转换器映射文件名或路径。`block_rq_issue/complete` 首版不参与文件归因。
- 若唤醒线程名符合 `udk-irq-<数字>`，且被唤醒线程在该次唤醒前处于完整 Sleep 区间，则将整个 Sleep 区间重标为 IO；其他调度状态不受影响。
- Binder 当前只有唯一 typed 端点配对；未实现锁 owner、IO 请求到文件路径归属，以及基于平台调度语义的优先级因果判定。
- 若 Trace 没有生命周期事件，只能从首次观测事件建立下界，不能证明捕获前的线程身份；跨 CPU 的源事件必须足以维持线程时间因果顺序，检测到回退或连续性异常会拒绝或降级，不静默排序后推断因果。
- 尚未完成真实业务 Trace 的端到端丢帧根因验收；单元测试和参考样例只能验证已覆盖的边界。

## Codrax 参考

参考本机 `F:/codrax/codrax/internal/tracequery/` 下的 `parse.go`、`admitted_text_lines.go`、`scheduler_fields_strict.go`、`scheduler_order.go`、`wakeup_edge_census.go`、`binder_pairing.go`，以及 `F:/codrax/tracequery_refactored/` 的接口模型、样例与测试设计。

采纳的设计原则是严格字段、完整物理行准入、证据连续性、完整查询范围、显式预算、唤醒与阻塞因果分离。此模块为 PerfSage 自有 Python/C++ 实现，不链接 Codrax，也不声称具备其全部格式覆盖。
## Large text Trace benchmark

Use three sizes for different feedback loops. The generated traces repeat a
timestamp-shifted source and therefore validate throughput and memory only;
they are not causal/root-cause ground truth.

```powershell
python scripts\build_large_trace_fixture.py <source.ftrace> outputs\trace-benchmark `
  --sizes-mb 50,200,400

python scripts\benchmark_trace_ingestion.py `
  --suite-dir outputs\trace-benchmark `
  --native-library build\perfsage_vnext.dll `
  --backend cpp `
  --mode compact `
  --output outputs\trace-benchmark\benchmark.json
```

- 50 MiB: per-change regression run.
- 200 MiB: standard throughput and peak-memory benchmark.
- 400 MiB: stability/pressure run after the 200 MiB case passes.

Every input is parsed in a fresh child process, so PerfSage caches cannot turn
the benchmark into a cache-hit measurement. The OS page cache is reported as
uncontrolled rather than incorrectly described as cold.

2026-09-27 在当前 Windows 开发机、已安装的 Clang/MSVC 运行库和拼接吞吐样例上，包含资源事件的 `psidx/2` 首次进程结果为：50.21 MiB / 0.80 s / 43.7 MiB 峰值，401.67 MiB / 6.55 s / 205.4 MiB 峰值，时间／数据线性比为 1.02。样例 marker 本身不平衡，因此这些数字只证明读取、闭合与索引吞吐，不证明根因语义正确；结果文件位于 `outputs/trace_benchmark_suite/benchmark_compact_v2.json`。

把紧凑索引重新全量展开成旧 Python 事实结构并不是最终架构：50 MiB 约 12.56 s / 226 MiB，200 MiB 约 58.37 s / 843 MiB。该结果明确证明后续必须由任务图先读取轻量聚合事实，再只对异常窗口展开调度、函数和资源明细；不能把 C++ 解析变快误报为完整分析已经变快。

窗口化浅层发现的首次进程基准（含索引构建）为：50 MiB 4.04 s / 49.2 MiB，200 MiB 12.12 s / 146.1 MiB，400 MiB 29.87 s / 249.6 MiB；50→400 MiB 的时间／数据线性比约 0.92。结果见 `outputs/trace_benchmark_suite/benchmark_compact_discovery.json`。后续优化目标不再是文本扫描，而是减少候选 marker 数量并把全局资源统计也下沉成 C++ 聚合表。

2026-09-27 的后续边界调整已经完成两项。第一，线程状态总时长和资源事件计数由 C++ 从紧凑索引直接聚合，Python 只把它们作为整份 Trace 的非因果筛选信号；局部根因仍必须读取选中窗口。第二，C++ 只生成唯一函数名目录并按名称偏移批量过滤完整函数区，Android 绘帧名称、启动名称或其他领域词表由版本化 Python `function_candidate_policy` 决定。新增领域不需要修改 C++ ABI，修改策略版本会使解析／候选缓存正确失效。

同一吞吐样例在候选扫描下沉后，首次进程发现阶段为：50.21 MiB / 1.02 s / 52.3 MiB 峰值，200.84 MiB / 4.19 s / 146.2 MiB 峰值，吞吐约 48～49 MiB/s。结果见 `outputs/trace_benchmark_suite/benchmark_cpp_native_candidates_50_200.json`。操作系统页缓存仍不可控，因此这些数字用于同机回归，不作为跨机器承诺。
