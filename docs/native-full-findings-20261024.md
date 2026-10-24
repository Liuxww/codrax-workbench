# 完整 findings 与候选缓存外排：2026-10-24

正式 Trace 流式归约已将完整 findings 和 supplementary Candidate 缓存移出整批常驻对象。最终输出直接逐行读取完整证据，不在编码前恢复整个数组。已完成真实 C++ ABI 成功输出、冻结分组、取消/失败恢复与兼容检查；没有部署，也没有进行 4000 份实际批次验收。

## 实现与复用

参考 [DuckDB 的流式与外排设计](https://duckdb.org/2024/07/09/memory-management)、[Arrow C++ IPC 的 RecordBatchReader 边界](https://arrow.apache.org/docs/dev/cpp/ipc.html)，底层直接复用已有 `ReductionRowMap`、64 KiB JSON writer、取消和 OS 私有临时文件生命周期。当前处理的是不透明的完整 JSON 证据，缺口在业务消费者的整批返回接口；无需为此增加关系查询引擎或 Arrow 部署依赖。

- `FindingRowReader` / `FindingRowEditor` 是同步读取、按行修改的窄契约。原数组调用通过 adapter 使用同一业务实现；没有复制根因、统计或解释规则。
- `ReductionFindings` 在 compose 合并时保存完整行。内存仅保留结构哈希与顺序索引；哈希碰撞读取完整内容核验。第一批内部重复项、后续去重、相同 ID 不同证据及原始顺序均保留。
- 分组投影只保留身份、范围、计数和由原规则计算的特征、标签、签名。根因目录按原排序逐行读取完整原因；历史身份由原 `history_candidate_identity` 在完整行上计算，避免每个历史版本重读完整证据。投影字段不进入最终 findings。
- 公共解释与帧工作解释接收同一个读取契约。复现率、正常帧 phase 参照仍来自完整人口；baseline ID 映射保存行位置，按需读取最后匹配行。没有逐条独立求解替代全局计算。
- 有工作目录时，Candidate 的全部 15 个成员写入既有行存储，当前消费时才解码。结构化绑定使未来新增成员在未同步缓存表示时编译失败，避免标记、区间或组件证据静默丢失。重复 ID 仍按原最后写入语义处理。无工作目录的有界/显式内存调用保留原 typed Candidate 缓存，避免增加单元执行的 Value 编解码和元数据开销。
- 原始 finding 行不可变；后续修改只保存变化的顶层字段及删除字段，避免每轮重写原始完整帧事实。读取时合并私有更新。存储延迟创建，保留原工作目录验证和错误优先顺序。
- 原生边界持有行存储直到 writer 完成。JSON 编码直接读取各行，保持块大小、累计字节计数、取消、异常所有权及原 JSON 结构；编码失败时私有文件关闭，原回执不变。

启用边界为：Trace、注册文件回执、运行工作目录、流式 writer 和原有未压缩的 reduce 传输。显式物化/embedded 接口及窗口、启动等其他结果形态保持既有入口。缺失或非数组 findings 的兼容行为与混合输入拒绝顺序保留；这不是遇到文件失败后回退到内存。文件失败直接中止，不改变分析预算、缓存版本或持久化协议。

## 检查与证据

证据统一位于 `G:/codrax_test/outputs/global-findings-20261024/`。

| 证据 | 结果与范围 |
| --- | --- |
| `focused/results.json` | 4 个真实 C++ 专项程序通过：完整行/共享解释/流式 ABI、冻结分组 oracle、dirty-layout、受控回执及行存储 I/O。 |
| `validation-final.json` | 最新代码 14 个成功/兼容场景通过，包括完整 ABI 输出相等、原始 scope/history 元数据、同名未知扩展字段、1/2 回执的缺失/null/对象/数字/空数组、工作目录错误及验证顺序。 |
| 完整 ABI 场景内部断言 | 5 个阶段取消、writer 失败、关闭后 workspace 无私有文件、重新运行恢复完整结果；完整证据、未知字段、大整数身份、Unicode、负零与顺序保留。 |
| `native_grouping_oracle_smoke` | 既有冻结夹具不变；新增紧凑投影与完整人口的整个分组结果严格相等检查。 |
| `candidate-cache-final-results.json` | 保留原 typed 缓存后重新编译并对照原 typed 路径与外排路径：完整 ABI/history、冻结分组、dirty-layout 三个专项通过，避免同一缓存适配错误同时影响 oracle 和新路径。 |
| `python.xml` | 发布/外排、架构和包装回归 45 passed、1 deselected。安装态原生 projection 用例未计为通过，新的原生实现由上述真实 C++ ABI 专项验证。 |
| `syntax.json`、各次 compile/checks | 相关 C++ 翻译单元检查/编译通过；最新改动另有 `shape-final-checks.json`、`validation-final-checks.json` 和对象哈希清单。 |

最终补充：184 类权威 UML 模型导出通过；`architecture-final.xml` 为模型更新后的 20 项架构检查通过，不与 `python.xml` 中同名用例重复累计。`final-tested-sources.json` 核对本次生产修改与已测试源码，最后的 typed Candidate 缓存调整另有 `candidate-cache-final-compile.json`，其源码哈希与工作树一致。

专项复用此前冻结源码的已校验对象，并重新编译所有变化的生产单元；关键跨模块结构头保持一致，新增 reader 与 transport 接口在实际调用链中运行。该证据是实际原生行为验证，不是 Python 回退，也不代替完整发行构建或 Linux 安装态验收。

此前后台整库 smoke 在 `native_analysis_unit_query_smoke.cpp:50` 的 `ready_origin == wakeup` 断言失败，随后构建清理还出现 WinError 5。日志保留在上一轮 `global-reduce-20261024/explanation-spill/build.log`。该记录属于历史构建；后续统一构建修正无效的 wake kind 0 夹具为 kind 1，保留原 wakeup 行为断言，27 项 smoke 通过。最新 DLL 的独立验证见下节。

## 最新完整 DLL 验证

证据位于 `G:/codrax_test/outputs/verify-latest-findings-20261024/`，汇总为 `verification-summary.json`。验证对象为 `unified-kernel-batch-20261024-01/build/perfsage_vnext.dll`，SHA256 为 `8cf30198e941346e8ad6b88a8713314cfd2ecd2df5d1f365b79cdf873e6690f3`。验证前后全部 176 个原生源码/头文件均与构建清单匹配；stream64、stream 和 transport 能力均为 ABI 1。

- `compatible-runtime.xml`：13 个相关 Python 回归模块共 155 passed，3 个 JUnit `record_property` 格式警告。包含实际 DLL 的 checkpoint→归约→外排投影对照，以及取消、输入快照、传输边界、包装和架构检查。进程树采样峰值 USS 为 150.4 MiB，未触发资源限制，退出后进程树已停止。
- `rich-ffi-compatible.json`：实际 DLL 归约 4 个合成注册回执、5 条完整 finding；流式与物化的完整结果相等，输出 417,644 字节、最大块 65,536 字节。编码前观察到 2 个私有外排文件；5 个阶段取消、writer 原始异常保留、文件清理、重跑恢复和输入 SHA256 不变均通过。
- `residency-memory.json`、`residency-disk.json`：最新 DLL 单次处理 128 个合成注册回执，`execution_slots=1`。两条路径输出均为 32,242,334 字节，SHA256 均为 `185ef2b184f4df010fb7c5904de3fa59ef04b6f15cf170e6f8e9c469567569dd`。编码前 USS 为 54.2 / 13.4 MiB，进程峰值 RSS 为 111.7 / 26.1 MiB，调用及输出摘要耗时为 3.77 / 5.68 秒（物化 / 外排）。该测量包含 Python 和 DLL 的进程开销，无大 JSON 的 Python 解码；单次合成输入不能推算真实 Trace 吞吐或目标服务器容量。

本轮发现独立的 Windows 运行库兼容阻塞：默认测试解释器基于 Anaconda，DLL 加载时解析到 `E:/Anaconda3/MSVCP140.dll` 14.16.27012.6，实际归约和 checkpoint 均可访问冲突。相同 DLL、相同输入在独立 C++ 进程中成功；Python 在加载 DLL 前显式加载系统运行库 `C:/Windows/System32/msvcp140.dll` 14.42.34438.0 后也成功。原生异常探针的首个故障地址位于旧运行库。`regression.log`、`default-runtime-repro.log` 保留失败证据，以上通过结果明确依赖 `runtime-shim/sitecustomize.py` 的测试进程预加载。这不是产品加载器修复，不能据此宣称默认 Anaconda 环境或服务部署可用。

本轮只验证已有构建，没有修改生产代码或冻结基线，也没有切换部署、重启服务。后续应统一受支持的 C++ 运行库加载环境，并在真实服务进程复核；4000 份真实 Trace、16 worker、Linux 与目标服务器磁盘性能仍未验收。

## 实际原生归约链的小规模测量

`native-reduction-residency.json` 调用实际 observed 物化入口与 stream64 入口，输入为 32/128 个注册文件回执，每回执一条合成 finding，`execution_slots=1`。在 `output_encoding` 回调暂停采样，完成时再次暂停并读取进程到该点的峰值 RSS；stream64 writer 只累计字节、不保留整块 JSON。两个模式输出字节数一致、私有文件清理通过。该测量用于验证实际接线，不是只有存储组件被调用。

| 回执数 | 物化入口：编码前 USS | 流式入口：编码前 USS | 物化入口：到完成峰值 RSS | 流式入口：到完成峰值 RSS |
| --- | ---: | ---: | ---: | ---: |
| 32 | 13.50 MiB | 3.02 MiB | 35.05 MiB | 9.94 MiB |
| 128 | 48.72 MiB | 4.82 MiB | 99.04 MiB | 12.43 MiB |

128 回执输出均为 32,242,334 字节；本次到完成的单次观察时间约 2.64 秒与 7.76 秒，外排与重复 JSON 解码存在明显成本。时间包括启动和两次采样暂停，不是控制缓存/重复采样的吞吐基准；不得将其当作真实 Trace 总耗时或目标服务器预测，也没有宣称速度提升。后续性能重点是减少重复完整行解码，再核实目标机磁盘吞吐。

这是合成注册回执的原生归约专项，不包含真实 Trace 解析、Python/服务整体常驻内存或 16 worker 并发。两个入口均使用当前共享规则；该比较隔离根 findings 物化与流式持有的差异，不是对过去整库版本的全面性能比较。

## 行存储组件测量

`residency-final.json` 使用独立原生进程、合成完整 finding、相同生成逻辑，在 READY 点测量驻留 USS。磁盘路径还保留实际分组投影，不将完整原因/未知证据放入投影。先前一轮数据也保留在 `residency.json`。

| 合成行数 | 完整数组驻留 USS | 磁盘行与分组投影 USS |
| --- | ---: | ---: |
| 32 | 8.86 MiB | 1.22 MiB |
| 128 | 33.24 MiB | 1.85 MiB |

这是行存储专项，不是完整归约、Trace 分析或目标服务器峰值；不包含 OS 可回收文件缓存。磁盘准备路径额外执行结构哈希、分组投影与编码，两个准备阶段工作量不同；其 `seconds_to_ready` 不能作为整个归约的速度比较。

全局内存仍包含单个当前单元/若干当前行、必要索引、特征投影和其他统计输出，不是 O(1)，也不是整个全局结果均已外排。窗口/启动/独立 RS 等嵌套结果形态不在这次根 findings 改造范围。磁盘需容纳完整私有行、更新、候选/解释中间结果及原有流式暂存；服务器磁盘类型、吞吐、随机 IOPS 和可用空间仍缺少实测。不得用本专项外推 4000 份的耗时或机器峰值。

## 发布与回退

新增头文件已纳入原生来源完整性检查，专项加入现有 smoke 注册；包仍使用原生源码通配闭包。发布前完成配套完整构建、现有 query smoke 失败定位、安装态调用链及小批实际数据内存/耗时对照，然后再做目标服务器容量判断。没有自动重启或打开报告。

回退恢复配套原生库与本轮 reader/存储/编码接入；不修改数据库、冻结输入或已保存分析，不 reset 共享工作树，不覆盖其他未提交工作。
