# 主控制器集成 IO 补充（2026-10-16，待集中验收）

本文件早期的三模块拆分已由 native-parallel-index.md 的四任务拆分替代。
接口冲突时以 native-parallel-contract.md 为准。原生负责全部计算结论及有界证据；
Python 可装配结果信封、原始输入行、任务审计图及报告，不要求 C++ 生成完整工作台
协议。下文“完整业务 schema”指计算字段完整，不要求原生生成 engine、report_contract
或 task_graph；主接线进度见 native-parallel-main-delivery.md。

本文件是 `native/analysis_unit_contract.h` 的配套约定。主 Agent 不替三个模块补写
计算规则。文件存在和 ABI 导出均不表示通过生产验收。三个 Agent 的接口验收须
覆盖下列实际请求，不能只验证自行构造的局部参数。

## 输入与资源

`native_execution.py` → `native_unit.py` → `analysis_unit.cpp`，每个完整业务单元一次
调用。跨单元派生结果再由 C++ reduce，一次调用不指整批 4000 份必须同时驻留内存。

- `load_sources` 收到原始 `manifest.sources` 和 `input_assets`。前者保留逻辑身份、
  原路径、目标/基线、用例和执行 ID；后者按 source_id 提供真实工作文件路径、format、
  状态、身份和 `cache_directory`。不能忽略 asset 后重开逻辑路径。
- `SourceEntry.descriptor` 必须保留原 source_id 和顺序；失败来源也返回一项。
  可恢复原生事实由 `recovery_asset` 返回，至少有 source_id、path、format 和原身份。
  恢复时该资产原样传回 input_assets，必须核验事实代次，不能再套用 raw parser。
- `ControlView.workers` 是调度器已租给当前单元的槽位，同一个配置上限，不是第二套
  并发配置。预算通过同一个 `Value& budget` 传递，续查恢复原收据，不能重置消耗。
- 各 policy 参数是冻结的完整 configuration；原有各命名配置读取自己的子键。
  保留命名空间 `_native_execution={unit_identity,continuation,continuation_request}`。
  validate_population 额外收到该命名空间的 round（从 0 开始）和 last_round。
- plan_scopes / plan_comparisons 的输入是展开后的 manifest，额外有 kind、rows、
  continuation、continuation_request。自动启动 kind=startup 且 rows=[]；Excel rows
  保留原始行序，指定窗口属于原观测范围，不能用拓展取证范围替换它。
- continuation 形状 `{previous:<上次 outcome.continuation>,completed_analysis:<上次结果>}`。
  增量调查额外 `continuation_request={additional_nodes,observation_ids,generation}`；
  相同提交身份恢复不能重复授予预算。
- Excel 的原 allow_partial 通过 `_native_window_execution.allow_partial` 传入；
  失败来源、未检查、未知状态由原生结果保留。不得吞异常后构造正常窗口。

## 单元结果职责

主控制器调用 A→B 测量→C 比较→B 调查→C 验证；补证只在 C++ 内经 ScopeQueryPort
进行。C 返回 complete 表示本轮流程终态，包括证据不足、预算耗尽等终态；它不表示
检查充分或机制支持。最后一轮必须返回真实终态，不能通过设 coverage=true 收尾。

原始范围以 all profile 测量后，B 的根调查在一个单元内只执行一次。后续 C 验证轮次
仅增加其明确要求的对照证据，不重复扣除相同根的依赖节点预算。相同来源、线程、
profile、身份与精确半开区间的请求只登记一次；不可用查询也保留一次真实尝试，
不能通过重复请求隐式补预算。若未来需要修改原范围或根调查策略，必须显式修订计划，
不能复用此不变范围约定。

主控制器在首次测量前冻结指标观测身份：沿现有 stable_id('observation',
[metric_id, source_id, location_index, start_ns, end_ns, tid]) 计算，不直接把 metric_id
当作一帧的身份。非指标窗口仍保留自己的原始身份。整数身份的原生哈希按 Python
规范 JSON 编码；不接受浮点测量作为隐含身份参数。来源与目标／基线归属单独核验。

unit_finding_projection.h 只投影已计算的 finding 与来源、指标、范围、对比元数据；
不查询事实或选择根因。内部 scope_identity 与原始证据保留，hypotheses 顺序不变。
该投影补齐身份和基本结果信封，不代表函数、时序图、启动分段等全部明细已经等价。

- 普通 trace 的固定字段 sources、metrics、findings、decisions、optimizations、
  comparison_contract 由控制器分别取 A/B/C 结果。B.analysis_fields 和
  C.analysis_fields 提供其余字段，键必须互斥，重复生产者会明确报错。
- B.continuation 必须有 `eligible_observation_ids: string[]`，无可续查内容也要返回
  空列表。Python 只用这个原生声明派发单元，不遍历 finding 推断可续查性。
- Fence/启动：B/C 的 analysis_fields 合在一起必须包含原有窗口/启动的全部计算
  字段。流程 execution_status 与机制验证 status 分开；启动的业务 status 及汇总放在
  startup_calculations，Fence 的逐行计算放在 window_calculations。不能把通用
  population 字段当成窗口报告返回。
  启动保留 schema_version=startup-preview-1、PASS/PARTIAL/FAIL；Fence 保留
  kind=fence-gap、windows 及原状态。启动兼容入口还需由原生提供 execution_summary
  的 startup_count/finding_count/cache_hits，Python 不重算这些计数。
- 如保留启动 on_record 存储接口，receipt.payload.startup_decisions 需包含
  `[{record:<原记录>,decision:<startup_checkpoint.encode_decision 的无损格式>}]`。
  Python 仅解码存储，不重新构建判定。

## 原生归并的真实输入

调用 `perfsage_reduce_analysis_units` 的外层：

```json
{"schema":"native-analysis-unit-reduce/1","receipts":[
  {"schema":"native-analysis-unit-reference/1","path":".../unit.json",
   "sha256":"64位小写十六进制","bytes":123,
   "unit_identity":"...","analysis_fingerprint":"...",
   "run_id":"...","implementation":{"abi":1,"artifact_sha256":"..."},"source_identities":[]}
],"frozen_input":{"manifest":{},"kind":"trace","analysis_fingerprint":"...",
 "implementation":{},"excluded_sources":[]}}
```

- Agent 3 必须通过 `unit_json.h` 的 `read_verified_receipt(reference)` 一次读入并校验
  同一批字节，再处理 outcome.receipt 和 outcome.analysis。不能只接收内嵌 receipt。
- outcome 文件 schema=native-analysis-unit-result/1。主控制器 receipt.payload 是
  C.population.receipt，完整业务结果在 outcome.analysis。不能从统计收据猜回完整
  finding、线程明细、报告字段。跨单元计算由 C++ 完成，不交还 Python。
- receipt 同时保存原 run_id 与冻结 configuration。跨子任务发布的 receipt_lineage
  显式声明各单元原分析指纹、实现、来源与 run_id；归并器核对原记录及当前配置，
  不把子任务原身份改写成父任务身份。没有已提交血缘时仍要求原分析指纹相同。
- 原生核验 ref/outcome 的单元、分析指纹、源身份与 frozen_input 一致；去重和排序
  按冻结计划处理。空 refs 加 excluded_sources 也要输出原有部分失败结果。
- 兼容既有分批发布的派生收据，另有 schema=native-derived-receipt-reference/1、
  codec=case-checkpoint-receipt/1 的文件引用。该文件是原有派生 receipt 无损 JSON，
  不能静默忽略；未支持须明确拒绝，不能走 Python 归并。
- 返回值是完整业务 analysis 对象，保留原 schema、顺序、统计和 report_contract。
  trace schema 必须是 perfsage-vnext-analysis/1，而不是内部 population-reduction
  schema；缺少 findings、ledgers、task_graph 等原字段会被发布前契约校验拒绝。
  trace 要返回 manifest.run_id、请求 analysis_fingerprint。续查 frozen_input 另有
  continuation_request 和 prior_result（仅原结果元数据），必须返回对应
  analysis_generation，保留其他单元结论和有效事实。

自动启动兼容参数位于 configuration._native_startup_execution，包含 application、
synthetic、trace_cache、stop_at_first_frame；startup_association 原键不变。官方导出成功
时 input_asset.format=openharmony_sys_export，path 是 SQLite；导出失败则记录
official_export_failure/official_export_diagnostic，沿既有显式原生兜底读取 raw SYS。
不能在不支持官方 SQLite 时静默当作本次请求未配置官方来源。

## 当前集成缺口记录

主控制器已接线但尚未通过完整构建/行为验收。初次检查模块时观察到：
unit_population 的 reduce 尚只接受内嵌收据；unit_investigation 未填续查资格；
unit_sources 未填 recovery_asset。以上是需要模块负责者完成的接口事项，不是允许
主控制器伪造缺省值的理由。官方 TraceStreamer 配置、窗口/启动各配置和旧 schema
完整性仍须逐项对照原实现，不能因局部 smoke 通过宣称迁移完成。
