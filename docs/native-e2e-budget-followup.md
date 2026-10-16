# 2026-10-16 预算接线修复与真实 SYS 性能复测

最新验收要求已恢复为：事实与分析一致性通过后才能通知整体可用。本轮事件白名单
已接入并完成真实完整事实对照，但启动报告、可选工具接线和全结果兼容仍有未关闭项；
下文早先“暂缓一致性”的记录只描述当时范围，不代表当前交付门槛降低。

## SYS事件白名单最终验收（2026-10-16）

唯一事件登记表及扩展方式见[SYS事件载荷白名单](sys-event-decode-registry.md)。
保留现有完整事实及所有质量缺口；新增统计只属于构建诊断，保存/恢复协议不变。
两个六列函数接口分开解释；函数摘要的完整性依据逐调用unknown覆盖，不再使用
eligible calls非零代替。续查使用稳定analysis_unit_identity，新的checkpoint身份
不再导致合法依赖token被拒绝，原检查点保持不变。

六组原生smoke通过；集中套件198 passed / 3 failed / 1 skipped（144.03秒），
修正补充读取的第二道筛选复用同一登记表后，70项相关回归通过（15.07秒）。
日志分别为`build-event-whitelist-registered-supplement.log`、
`event-whitelist-recheck.log`、`event-whitelist-final-focused.log`。
Windows缺符号链接权限跳过1项。失败未删除或改预期：

- 自动启动报告仍缺legacy evidence_end_us等完整展示字段。
- 显式旧session的whole_case_comparison/supplementary_investigation门禁仍为false；
  它不是新的完整unit入口，不能改标志冒充能力。
- 安装态完整流程中Codrax/IO工具产物缺失；续查、ZIP和转换流程已实际通过。

第一份SYS：2,840,204事件、32,907质量记录均保留，365,624,845字节完整事实文件
与改造前逐字节相同，SHA-256为
`8ef2360b7c0b3a259209f52983909cced988af08a767c8b963ff55ee886e359f`。
载荷跳过203,471条；完整事实构建加落盘57.0761秒、峰值1,570,025,472字节。
该单阶段实测属于`b23dd7f55d5605a7fd441e667cbccb45b146505570a3f67e8b09e3d4c98742b4`
候选；后续只统一了官方metadata-only路径的重复筛选，不能替换成另一哈希的计时。
产物：`cpp-first-sys-facts-whitelist/`。

第二份SYS：最终库与改造前原生库分别在独立进程完整构建、落盘，311,039,931
字节事实文件逐字节相同，SHA-256为
`bc9865d58ed2df10211307da26a11ad6d52d89d57eddad9fbecd80e9406ad3ea`。
保留2,341,843事件，载荷跳过172,415条；原生旧/新分别41.9979/44.7353秒，
峰值1,472,954,368/1,343,430,656字节。此顺序before→after的单次事实实验不是
受控冷缓存，不据此声称白名单单独提速。产物：`second-sys-whitelist-facts/audit.json`。

两份合计375,886/5,182,047（约7.25%）事件跳过无用载荷；其余现有消费者仍需要
解码。真实源存在质量缺口，事实相同不等于调度/因果覆盖完整。
最终库SHA-256为`f96fc11b3fc9079bcd093f1e114a8990e8a29d1b2afdbd27c6aaa470d5f4928e`，
构建参数和源码哈希保存于库的`.dll.build.json`。未覆盖运行服务的DLL。

最终库又单独复测第一份SYS：构建28.5251秒、落盘7.0668秒，共35.5919秒，峰值
1,569,943,552字节，事实SHA-256仍与原文件相同；见
`cpp-first-sys-facts-whitelist-final/audit.json`和
`event-whitelist-final-first-facts-comparison.json`。同一原始解析链路此前测得57.08秒，
说明本机计时存在明显波动；不选择最快一次来声称白名单稳定提速。

最后两SYS实际生产入口（完整导入至报告，workers=1，雷达，无模型）结果如下：

| 链路 | 完整耗时 | 峰值进程树RSS |
| --- | ---: | ---: |
| 已记录的旧混合链路（TS关闭，不重跑） | 341.3126 s | 2,472,300,544 B |
| 同输入已记录的TS导出加既有完整分析链路 | 149.4141 s | 1,005,498,368 B |
| 白名单前C++首次候选 | 106.9943 s | 2,793,365,504 B |
| 最终白名单候选 | 115.3221 s | 2,663,321,600 B |

最终库两来源observed、任务succeeded，一次execute、一次reduce，禁止Python中间
求解。相较已记录TS完整链路本次少22.82%，相较341.31秒旧记录少66.21%；相较
106.99秒原生首次候选，本次慢7.78%、RSS少4.66%。白名单首轮完整任务87.1990秒、
最终115.3221秒，且原始读取分支逻辑相同；这是单次新进程/未驱逐OS缓存实测，
不能推导因果提速或保证无耗时回归。RSS仍约2.48 GiB，高于TS链路，不宣称内存
问题已经解决。两份在当前雷达配置无达阈值问题帧，不能作为深度根因吞吐或4000份
规模验收。

与白名单首轮业务结果相比，最终结果仅有reconciliation产物路径变化（既有总耗时、
stage_metrics另属仪表数据）。相较上一内存候选另有两项已明确修正：公开主归因由
array恢复为既有dict契约；新增实际解码诊断与稳定分析身份。完整旧Python JSON
比较仍不等价，`audit.equivalent=false`和完整差异保留，不能把业务字段未变化、
真实事实逐字节相同或任务成功当作所有兼容问题都已关闭。

产物：`real-sys-event-whitelist-final/audit.json`、
`event-whitelist-final-native-comparison.json`及
`event-whitelist-native-result-comparison.json`；第一轮87.20秒记录保存在
`real-sys-event-whitelist/`，未覆盖为更好看的数字。整体仍未达到可用门禁。

复现最终端到端：使用本文末的`verify_native_unit_production.py`命令，将输出改为
新目录，并继续提供`--oracle-audit outputs/e2e-effects-20261016/real-sys/audit.json`，
只运行新原生链路。完整事实比对可用仓库工具（显式旧原生库或保留的事实文件，
不重跑旧Python分析）：

```powershell
$env:PYTHONPATH='src'
outputs/workbench-local/venv/Scripts/python.exe scripts/verify_sys_event_whitelist.py `
  'F:/Pythonproject/trace/record_trace_20260929102121@141-174197374.sys' `
  'F:/Pythonproject/trace/record_trace_20260929102143@163-243352058.sys' `
  --library outputs/native-source-integration-20261016/perfsage_intervals.dll `
  --reference-facts outputs/e2e-effects-20261016/cpp-first-sys-facts/complete.psfacts `
    outputs/e2e-effects-20261016/second-sys-whitelist-facts/before.psfacts `
  --output outputs/e2e-effects-20261016/facts-reproduce-new
```

输出目录必须不存在，防止覆盖历史收据。该工具通过真实子进程测试，小型合成SYS
完整文件对照通过；测试命令初次误写fixture路径的失败日志也保留，纠正路径后通过。
所有原始真实输入仍在仓库外，仅测试产物在outputs，不提交真实Trace或私有配置。

本轮性能已实测，完整结果等价未通过。用户随后明确要求先交付性能比较，结果一致性
后续处理；此记录不能作为迁移全部验收完成、删除 oracle 或替换运行服务的依据。
用户明确要求：等一致性验收通过后删除原 Python 求解路径。届时同时移除显式 oracle
及其生产可达分支，不保留第二套规则；输入接入、任务编排、受控 LLM 与报告发布
仍属于 Python。当前未满足删除门槛，未提前删除。

## 修复内容

- C++ 来源装载与事实恢复身份统一读取 `budgets.max_events_per_trace`；字节上限读取
  `budgets.max_trace_bytes`。窄解析客户端的旧字段只在对应运行预算缺省时使用。
- 函数详情按真实六列含义投影，修复 inclusive_running/exclusive_wall 错位。
- 未选中调度状态的检查收据不再单独创建业务机制结论；已有机制验证仍可使用检查。
- 当前 source_id 不再被准备数据的 ID 别名映射误标为未解析；未知显式 ID 不猜其他来源。
- 操作去重包含来源和目标/基线身份，避免 AB 组及重复执行覆盖；跨单元按来源汇总帧数。
- 主归因帧数从有效归并收据读取，不读已 move 的数组；机制名称保留函数高负载名称。
- 启动内层 schema 不覆盖外层分析协议；未指定平台时进入真实平台找帧分支，避免把
  同一次 AOSP 启动又登记成 guest 启动。缺调度证据仍保留 partial。
- 保留输入原始格式与转换来源；记录真实完整单元的缓存命中/重算原因。

输入/输出装配仍在 Python；解析、事实、索引及结论计算在 C++ 单元中完成。
本轮未配置模型或官方转换，不以调用成功冒充原因已验证。

## 两份真实 SYS 的测量

输入分别为 158,501,497 和 130,768,750 字节。Windows 10 x64、Python 3.8.3，
workers=1，jank_event_sync（雷达），模型与 Trace Streamer 关闭。两次使用相同
文件、配置与完整入口（导入到报告），均新进程；未清 OS 缓存，不称为受控冷缓存。

| 指标 | 已保存旧混合链路 | 修复后 C++ 链路 |
| --- | ---: | ---: |
| 完成状态 | succeeded | succeeded |
| 端到端耗时 | 341.3125785 s | 106.9942652 s |
| 进程树采样峰值 RSS | 2,472,300,544 B | 2,793,365,504 B |
| RSS（GiB） | 2.303 | 2.601 |

耗时减少 234.3183133 秒（68.6521%），速度为旧链路的 3.1900 倍。
RSS 增加 321,064,960 字节（12.9865%），本轮没有实现内存下降。

只重跑了 C++。旧 341.3125785 秒及结果直接复用先前成功审计，没有重新执行旧链路。
原生探针禁止进入 Python 中间求解，实际记录一次 execute、一次 reduce。
C++ execute 内部耗时 95.8721503 秒，其余时间包含导入、原生归并与报告发布等开销；
不能把单元内部时间直接与旧端到端时间计算提速。

原生来源收据识别事件分别为 2,840,204、2,341,843，均超过原先错误的 100 万上限。
两链路本轮均没有达雷达阈值的 metrics/findings；因此该测量主要反映完整解析、检测
与报告开销，不代表大量问题帧的深度根因调查吞吐，更不能证明全事实/全结果等价。
源质量问题及未导入的事实族仍有 partial/unavailable，不包装为完整证明。

20 ms 采样可能遗漏瞬时峰值，RSS 也不是独占物理内存。未测试 Linux、并发或
4000 Trace；未覆盖运行服务的默认 DLL，未自动打开报告。

## Trace Streamer 历史记录与比较边界

| 日期/记录 | 工作量 | 官方执行/导出 | 完整任务 |
| --- | --- | ---: | ---: |
| 10-15 single-a-worker1 | 单份 158.5 MB SYS，1 worker，2000 findings | 43.484 s；官方准备 52.266 s | 210.562156 s |
| 10-15 single-a-native | 同单份 SYS，32 workers，2000 findings | 32.625 s；官方准备 40.593 s | 194.0874748 s |
| 10-16 隔离官方导出 | 本轮同两份 SYS，各新数据库 | 37.4253926 + 31.8017015 = 69.2270941 s | 未测后续分析/报告 |

210.562156 → 106.9942652 数字相减约 49.2%，但工作量和配置不同，不能宣称
“相对 Trace Streamer 完整链路提速 50%”。69.2270941 秒只包括事实构建与数据库
导出，不能直接和本轮端到端相减。完成下面新增对照前，只能对比341.31 → 106.99。

### 随后完成的同配置 Trace Streamer 对照与单源事实阶段

为避免历史210秒任务口径不同，本轮新增同两文件、同雷达配置、1 worker、关闭模型、
新工作区和新官方导出的完整测量。仅启用官方工具，未重跑原341秒无TS基准。

| 完整路径 | 完成状态 | 总耗时 | 进程树峰值 RSS |
| --- | --- | ---: | ---: |
| 直接 C++ 事实/分析＋Python IO/报告 | succeeded | 106.9942652 s | 2,793,365,504 B（2.601 GiB） |
| Trace Streamer＋现有 Python 适配/分析/报告 | succeeded | 149.4140781 s | 1,005,498,368 B（0.936 GiB） |

完整链路耗时减少42.4198129秒（28.3908%），速度1.3965倍；直接C++峰值RSS为
TS现有链路的2.7781倍。两条均0个达雷达阈值的metrics/findings，不外推繁重根因调查。
官方日志确认两次official_prepare完成、没有fallback；audit.official_path_verified=true。
结果一致性按用户要求后续处理，不将该性能对比当作等价验收。

另外尝试过“TS＋新C++数据库导入”的路径：官方导出成功，但C++导入拒绝
`official Trace Streamer thread-state row is out of range`，两来源失败。
该次95.6385901秒和1,005,703,168字节RSS只作故障记录，绝不计作提速。
因此149.4140781秒明确使用原有支持的官方适配器，不能标成TS＋完整C++导入成功。

针对用户要求单独比较第一份文件的38.09秒，另起独立进程调用生产同一
`perfsage_sys_facts_build`，完整构建后调用原生Store.save，未逐事件投影到Python。
等待上面TS完整任务结束后才启动，避免同时争用CPU/磁盘。

| 第一份158.5 MB SYS的事实构建及落盘 | 时间 |
| --- | ---: |
| C++完整事实构建 | 30.5200506 s |
| C++原生事实文件落盘 | 6.4517644 s |
| C++合计 | 36.9718150 s |
| 同轮前一次TS官方导出 | 38.094 s |
| 本轮现有TS链路的官方导出 | 37.469 s |

对38.094秒只减少1.122185秒（约2.95%）；对37.469秒只减少0.497185秒（约1.33%）。
这属于接近的单次测量，不能声称稳定的显著解析提速。没有把纯解码3秒拿来比较。
原生事实保留2,840,204事件，365,624,845字节落盘，峰值RSS1,766,924,288字节；
保留32,907条质量问题。PSFACT与SQLite存储格式及事实族不同，仍需做完整事实等价
核验，不能只凭事件数量认为同等能力。

新增产物均位于`outputs/e2e-effects-20261016/`：
`real-sys-streamer-classic/audit.json`、`real-sys-streamer/audit.json`（失败导入）、
`cpp-first-sys-facts/audit.json`、`measure_streamer_route.py`、`measure_cpp_facts.py`。
相应测量脚本分别运行`measure_streamer_route.py oracle`与`measure_cpp_facts.py`；
后者等待官方完整链路审计落盘后启动。输入保持原位置，未覆盖或提交真实输入。

历史原始记录：`outputs/sys-concurrency-measure-20261015/single-a-worker1.json`、
`single-a-native.json`；隔离导出：`outputs/sys-parse-stages-20261016/result.json`。
此次整理副本为 `outputs/e2e-effects-20261016/historical-streamer-comparison.json`。

## 2026-10-16 内存排查补充

158.5 MB 的同一份 SYS，其完整事实文件为365,624,845字节。按文件的二进制
元数据结构计数，不把事件投影到Python：中断区间299,287条、filemap 137,876条、
Binder事件118,532条、CPU idle区间130,418条。这些家族当前大量使用
`Value::Object`/`std::map`节点、字段名和字符串分配，常驻内存不能按原始文件大小
估算；完整C++本身不保证比官方SQLite查询链路省内存。不能删除事实换取低RSS。

此次C++修正：Binder配对改用只读指针排列和指针待配对队列，保留公开事件顺序及
歧义；线程函数转移完成即释放中间行容器，预留恰当的输出容量。未改事实格式、
缓存版本或根因规则。对同一输入重新完整构建、落盘，SHA-256与原事实文件相同，
2,840,204事件和32,907质量问题全部保留。

| 同输入独立进程，完整事实构建及落盘 | 原候选 | 内存修正候选 |
| --- | ---: | ---: |
| 峰值RSS | 1,766,924,288 B | 1,570,013,184 B |
| GiB | 1.646 | 1.462 |
| 构建与落盘耗时 | 36.971815 s | 56.3009038 s |

单次峰值RSS减少11.14%；此次耗时增加，**不据此宣称本轮提速**。这不是冷缓存
实验，也不是整个工作台任务的内存降幅；端到端单独记录。进程峰值包含映射页、
分配器和原生事实，不能等同泄漏或Python对象大小。

同两份SYS的实际入口复测（一次execute、一次reduce，无Python中间计算）：
任务succeeded，两来源observed；峰值RSS 2,793,365,504→2,663,735,296字节，
减少4.64%；耗时106.9942652→127.7745497秒。与上一原生候选全结果逐项比较，
只有elapsed/stage telemetry及task_graph中的reconciliation产物路径不同，其他
业务字段相同。仍是零达阈值metrics场景，不能代表深度根因负载。对旧341.31秒
基准仅复用原记录，没有重跑。产物为`real-sys-memory-followup/audit.json`和
`memory-e2e-comparison.json`；此次脚本退出1仍表示与旧Python全JSON不等价，
不是把运行提前失败当成成功。

另修复真实官方数据库导入的误拒绝：两份thread_state均存在合法ID=0，其中一份
callstack也从0开始。只对`sqlite_row_id`允许0，源文本行号仍要求正值，负ID拒绝。
零ID的事实落盘恢复纳入实际原生测试；不统一加一改变证据身份。
回放保留的官方数据库（不重新导出）又定位到sched_slice与其他家族的同类检查，
统一按官方非负行身份修正，Binder接收行也接受0；该回放失败记录保留，后续成功
复测不能覆盖它。

本轮生产对象六组smoke通过，定向回归77 passed。产物：
`build-memory-followup.log`、`memory-followup-regression.log`、
`memory-followup-comparison.json`、`cpp-first-sys-facts-memory/audit.json`、
`cpp-first-sys-facts/family-sizes.json`；全部在前述outputs目录。
候选DLL哈希为`848fda62ecd7202761017293c1656309b82982748d88817910c0d86043b09266`。
仍不能称整体可用版本：下述启动报告和可选工具/全输出等价缺口继续有效，未切换服务。

补齐官方各家族的零ID校验后再次构建，六组smoke及同组77项回归再次通过
（17.89秒），`build-memory-final.log`、`memory-final-regression.log`。
最终候选哈希为`02de9033cd407d048d8413d38625cec2eeeeed3ab22a60f6bcb4ac8ca694bb5f`。
上表内存/耗时属于前一个明确哈希的候选，最终构建的事实收尾对象未再改动，
但不能把前一候选的实测哈希写成最终构建哈希。官方保留数据库的最后回放单独记载，
其耗时受并行回归影响，仅验收导入行为，不作为新性能对比。
最终回放两份保留的真实官方数据库均succeeded/observed，
`fact_format=openharmony_sys_export`，一次完整C++execute，无Python事实或默认回退。
`official-import-memory-final/audit.json`与`outcome.json`保存结果；112.4603933秒
只包含保留数据库导入、原始元数据补充、完整分析与落盘，不含官方导出/完整报告，
因此不能与106.99秒或149.41秒端到端直接算提速。前次失败的
`official-import-memory-followup/`仍原样保留。由此关闭零行ID的真实导入缺口，
尚未关闭全输出一致性和启动/可选工具缺口。

## 前轮验收状态及产物

- 最终生产对象的六组 C++ smoke 全部通过，日志 `build-accepted.log`。
- 集中回归第二轮 158 passed / 2 failed；修复自动启动重复分支后定向 38 passed / 1 failed。
  新增预算、函数列、当前来源映射、四组数据16帧/两个执行ID及主归因计数用例通过。
- 自动启动已返回真实启动，但其任务/报告装配仍因 `evidence_end_us` 字段缺失失败，
  尚未宣布该入口整体修好。既有完整工作流测试仍暴露 ZIP、可选 Codrax/IO 及续查
  接线/兼容缺口；没有删除、跳过、改成 xfail 或刷新冻结基线。
- 纯输出装配与架构检查 30 passed，119 类/8 视图 UML 生成校验通过。
- 本轮真实 SYS succeeded；完整 JSON 对照仍不等价，按用户最新要求暂缓。

测试和审计均在 `outputs/e2e-effects-20261016/`：
`final-regression.log`、`accepted-regression.log`、`build-accepted.log`、
`real-sys-fixed/audit.json`、`real-sys-fixed/native/native-execute-1.json`。
原结果报告位于 `real-sys-fixed/native/workspace/audit/report.html`。

候选 DLL：`outputs/native-source-integration-20261016/perfsage_intervals.dll`，SHA-256
`3e95efb15756560951be4c791f810c3cf2e48b8dd4abeeff2c73154dc06734e2`。
其 `.dll.build.json` 保存实际源码/头文件哈希和构建参数。

复测命令（仓库根目录，Python 使用项目 venv；下面绝不执行旧 oracle）：

```powershell
$env:PYTHONPATH='src'
outputs/workbench-local/venv/Scripts/python.exe scripts/verify_native_unit_production.py `
  'F:/Pythonproject/trace/record_trace_20260929102121@141-174197374.sys' `
  --baseline 'F:/Pythonproject/trace/record_trace_20260929102143@163-243352058.sys' `
  --library outputs/native-source-integration-20261016/perfsage_intervals.dll `
  --config outputs/e2e-effects-20261016/real-sys-config.json --workers 1 `
  --oracle-audit outputs/e2e-effects-20261016/real-sys/audit.json `
  --output outputs/e2e-effects-20261016/real-sys-reproduce-new
```

退出码 1 在本次表示完整结果差异；必须同时检查 audit.runs 中任务状态，不能把
进程 exit_code=0 或 success=true 当作任务 succeeded，更不能把提前失败计为提速。
