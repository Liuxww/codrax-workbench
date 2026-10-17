# 窗口与续查一致性集成交接

日期：2026-10-16。本文记录开发完成项；构建、集中回归及最终可用性由主 Agent 验收，
不能把新增测试文件视为测试已通过。本次没有重生成冻结分析基线。

## 已修复的生产差异

- `native/unit_scopes.cpp` 在显式线程、Fence 和 Excel 启动分派前检查物理事件边界。
  与旧 `_outside_window_result` 相同：`end <= first_event` 或
  `start > last_event` 才完全在 Trace 外。最后事件是时间点，不能用 `start >= last`
  排除包含该事件的窗口。只拒绝完全窗外，不把部分交叠窗口裁短。
- 完全窗外记录保留原输入行，返回 `outside_trace` 及 `trace_bounds_ms`，不创建查询 scope。
  无有效事件的来源保留 `skipped_invalid_source`、`skipped_invalid=true`，避免泛化为普通失败。
  对应 `unit_population.cpp` 投影由 population Agent 集成。
- 有效区间未找到应用帧仍保留观察及 `no_frame` 决策；不是正常、已排除或充分解释。
  决策随 resolution 保存，零 scope 时仍可由投影消费。
- Excel 启动保留用户窗口起点，终点保持输入结束时间；另保存
  `application_start_ns` / `activation_ns` 作为 Trace 内启动工作证据。
  原生先前将 1000–1500 ms 缩成 1100–1500 ms，遗漏前段取证；这不是有意业务变化。
  修正后完整时长为 500 ms。旧 Python `_discover_in_window` 已明确保留 Excel 起点。
- 保留此前的冻结 `window` 行和派生观测分离补丁，以及 dependency query 的真实
  source SHA / observation ID / 精确 scope 校验。
- 接入 population Agent 的 `plan_unlabelled_scopes` 组合点：显式 rows/local_scopes
  完成后、启动 milestone 投影前调用。该模块仍应自行排除已有范围的来源及显式窗口。

## 预算与错误边界

`unit_sources.cpp` 将文本、官方 Trace Streamer 导出各明确预算触发点改为类型化异常。
`mapped_input.h` 区分大小越限和空文件；普通打不开、格式损坏仍保持错误，不能按预算吞掉。
来源预算返回 `status=budget_exhausted`、`error_code=parse_budget_exhausted`，不冒充无效
Trace 跳过。零事件/空输入维持 `skipped_invalid`，预算耗尽不设置该标志。

SYS 事实构建 ABI 1 不改函数参数和成功码；增加错误返回码 `3` 表示明确预算越限，
原有普通错误为 `1`。`unit_sources` 将 `3` 转为同一类型化预算错误。既有判断 `rc != 0`
的调用方继续拒绝错误，不依靠任意异常文本包含 budget 来猜测类别。

## 续查账本与兼容投影

`unit_continuation.cpp` 保留 strict query/source/observation/精确范围与内核身份、代次和
grant ledger。取消未提交新账本；未选中的观测复用既有结果；同一授权幂等；无前沿不能再授权。

修复一个完整性缺口：原 receipt fingerprint 没有绑定 `effective_budget`、`visited`
及独立投影的 `frontier`。现在将它们与既有 wait_graphs/completed/quality_gaps 一起绑定，
防止修改预算或可恢复前沿后继续使用旧收据。schema 不变；构建产物身份继续隔离旧内核。

`unit_investigation.cpp` 仅在结果投影恢复旧 public 图字段：从已算出的根 scope Sleep
分段图提取并去重 nodes/edges，保留 status/truncated/frontier，不再重新做宽范围查询。
`dependency_continuation` 增 query_identity / effective_budget，public `continuation` 增旧
`perfsage-vnext-continuation/1` 字段及结构化 partial_reasons。public token 与 strict native
receipt token 相同，source_snapshot 取实际 acquired dependency snapshot，不用虚构 SHA。
调度层可按 observation_id 关联 native receipt 验证保存结果，不能仅相信可编辑的显示字段。

## 原四项 Fence 失败的性质

| 旧测试 | 失败断言 | 与当前授权边界的关系 |
| --- | --- | --- |
| `test_cpp_selects_long_or_multi_path_from_real_frame_work[False-typical_long_frame]` | optional 反向链选择器应选 typical_long_frame | 该合成链的长应用工作早于延迟的呈现 gap；不能因为任意其他 hop 长就证明典型应用长帧。测试与同文件“gap 外长 slice 仅为上下文”断言相冲突。保留低层链路可选辅助职责，应用优先的生产取帧用实际 ABI 另验。 |
| `test_typical_frame_does_not_discard_other_anomalous_intervals` | 只有 hops、没有应用身份仍选 typical_long_frame | 任意链路 hop 时长不等于应用长帧；缺应用范围的输入不能晋升为典型应用帧。异常区间仍应保留，不能因模式变化删除观测。 |
| `test_actual_window_flow_and_single_report_entry[False]` | 典型长帧场景 frame_count 应为 2 | 该用例调用旧 Python `_analyze_one_trace` 并注入查询。应用优先、典型长帧作为代表后，数量口径与旧反向全链不同；应验证一个窗口一个报告项、保留代表和其他有效事实，而不能恢复 RS 强制反推。 |
| `test_actual_window_flow_and_single_report_entry[True]` | 多短帧 mode 应为 fence_frame | 当前用户明确恢复应用侧多短帧/长帧，`short_frames` 是有效路径；不能以旧枚举迫使恢复强制链路分析。 |

上述是旧测试的语义冲突分析，不是“删除失败测试即可通过”的授权。尤其单窗口报告项、
未关联线程不加入、有效帧不算缺失、其他异常范围不能被抹掉等约束仍须在生产 ABI 回归保留。
两项 `test_window_failed_reporting` 注入不再被调用的 `_analyze_one_trace` 不能验证当前入口；
新的真实输入窗口测试覆盖实际 invalid/outside 路径，不能只放宽状态断言。

## 新验收文件

### 全局片段规划的有界接线

总集成追加 `analysis_unit.cpp` 粗粒度 acquisition/planning 入口：普通 ABI request 的
`planning_mode=fragment_inventory` 仅在 `kind=trace` 可用。加载当前批来源后直接调用
`collect_fragment_candidates`，返回标准 `native-analysis-unit-result/1`，其中
`analysis.fragment_candidates` 是紧凑摘要，`continuation.assets` 是可复用事实资产；
`diagnostics.scopes=0`，没有执行范围查询或根因求解。返回后释放本批 Store。

同一 execute JSON ABI 识别 `native-fragment-plan-request/1`，调用
`plan_fragment_catalogues` 并直接返回 `native-fragment-plan/1`。输入为带
`path/sha256/bytes` 的 `catalog_refs`、预算和项目内 `work_directory`；不需要所有来源
的 Store 或复制 Trace。候选收集、全局 MAD 规划和计划应用由 population Agent 的
`unit_fragments.cpp` 实现；主 Agent 负责 Python 两阶段业务编排、checkpoint 与缓存寿命。
标准整单元分析的其他阶段保持不变，不允许把 inventory 收据直接当完整分析结论。

`tests/test_native_window_oracle_parity.py` 使用合成输入与真实生产 ABI，无 Python 求解 mock：

- 显式/隐式线程的首末事件半开边界、非法区间、无事件输入、有效区间未找到应用帧；
- Excel 启动完整范围、单独生命周期锚点、同等候选歧义与 source recovery；
- 取消后恢复，1 节点图追加授权、重复执行幂等、与足额单次图事实对照；
- token、预算、visited、frontier、精确 scope 篡改拒绝，以及 stale/skipped 代次、非法授权；
- 文本、原生 SYS、官方导出三个解析器的真实事件预算状态。

由主 Agent 在最终库上集中运行：

```powershell
$env:PYTHONPATH='F:\Pythonproject\PerfSage\src'
runtime/venv/Scripts/python.exe -m pytest tests/test_native_window_oracle_parity.py tests/test_native_parallel_1_sources_scopes.py tests/test_native_frame_report_parity.py tests/test_native_parallel_3_continuation.py -q
```

还需既有六组 C++ smoke（含 `native_parallel_3_continuation.cpp`）与控制台/CLI 集成回归。
本机无内网真实数据，不据此宣称真实大规模窗口完全一致。未删除任何旧 Python 求解路径，
清理门由主 Agent 在统一比较通过后执行。

## 集中验收发现的补修（2026-10-16）

第一轮指定四文件集中运行实际为 **70 failed / 49 passed，181.82 s**，日志
`outputs/parity-integration-window-tests.log`。不能宣称该轮通过。主要生产首因已修：
public continuation 投影在尚未装配 scope_identity 时对 null 调 `.at()`，导致
`investigate_scopes bad_variant_access`；改为既有安全 member 访问，不降低身份约束。
新测试自身有两处把非 Trace 模式的 `scope_findings` 错写为 `findings`，已修字段名，
保留“无查询/无原因”断言。旧 Python 窗口测试还包含被当前应用 package comm 规则
排除的 main/app-main 合成输入，不能据此恢复宽泛线程匹配，也不能更新冻结输出消除失败。

原生短帧窗口尚未迁移旧 Buffer 提交观察是另一项真实缺口。新增
`unit_window_submission.h/.cpp` 的源级只读索引；按来源构建一次，借用 Store 函数指针，
候选按进程/帧 ID 和线程缩小，swap marker 必须包含在匹配 RenderThread 帧范围内。
复用既有 `perfsage_window_submissions` 分类内核；无帧号的窗口 swap 只保留为上下文，
不能冒充候选帧已提交。恢复“应用未送显”“前序帧未送显”“应用未绘制”等应用进度观察，
**不声明 Fence 间隔根因，不创建 confirmed finding 或影响贡献**。
`unit_scopes` 保存 window_submission，`unit_population` 只投影这些已经计算的字段；
已支持的确定性根因优先。新用例使用真实包名 comm，覆盖同进程、其他 PID、错误帧号、
缺帧号、重复恢复、先前空帧和 Excel 正式入口到报告。

操作目录也不能作为显式取证窗口。旧 Python `apply_local_scopes` 只给已有观测绑定业务：
现在 local_scopes 的业务目录行不再自动创建 explicit_window/deep scope；原显式
analysis_interval、typed window/startup 和无业务标签的显式区间继续 dispatch。
目录仍完整传给匹配/盘点，新增 operation_catalogue_binding_only_rows 诊断。

两阶段 inventory 后事实恢复曾丢转换来源元数据。恢复资产现在保留 conversion、
archive_member、adapter_caveats、trace_streamer_identity，来源原始 path/format 不改成
转换输出或 .psfacts。新增真实 ABI 资产往返测试。

另按主 Agent 要求实际执行同一 `fact-scope-complete.ftrace` 的旧 Python oracle：
单目标 frame_duration 无业务目录时最终仅 1 条 jank/deep finding，normal control
不能额外进入该场景结果；产物 `outputs/parity-integration-20261016/controls-oracle/summary.json`，
日志 `controls-oracle.log`、可复现脚本 `check_controls_oracle.py`。正常控制 gate 由
population Agent 修复，未通过改宽 len(findings) 断言处理。

## 帧工作事实窄投影补齐

新增 `unit_frame_work_facts.h/.cpp`：`frame_work_facts(Store, ScopeDescriptor,
ScopeEvidence, ControlView)` 只投影已经完成的 bounded query 列，不重新求根因。
返回 `functions`、`scheduler_transitions`、`resource_context`；原始 call/parent
身份使用 Store 函数索引，SQLite 来源沿用 row id。每个 call 分别保留 scheduler
coverage 与 marker completeness、异步标记、原始行号和局部状态区间，未知不得填成
已覆盖。Running 区间复用 query 结果，并从局部 scheduler 行补真实 CPU/来源行。

频率与频率限制只通过 typed point timeline 的二分定位取精确离散 ranges，保留窗口前
carry point 语义；不扫描/序列化整份 Trace。top running 直接投影 query 生成的 metadata。
`max_observed_cpu_frequency` 是整份来源的最大值，只在 query metadata 已提供时复制，
不能用窗口局部最大值冒充。调度切换复用既有 `perfsage_scheduler_patterns` 数值内核，
逐精确贡献区间统计，跨未知孔洞不得制造切换。NextInfo 尚无已确认的兼容目标字段，
本 helper 不生成猜测值。新模块由主集成加入构建及实际帧投影，集中构建/测试仍由主 Agent 执行。

### 生命周期事实接线（后续补修）

`unit_lifecycle_facts.h/.cpp` 新增 `LifecycleFactsSource`，由 SourceQueryGeneration
持有并在需要该 fact family 时懒构造一次。复用既有 public_lifecycle C++ producer；
query 接受精确 `ThreadRange` 列表，逐区间查询、按同 identity 合并 relationship，
不恢复已排除的 postAndWait 时间。Binder typed identity、原始事件行、FFRT 执行观察、
S/F 原始端点和原生已构建的 Binder endpoint pairs 沿用实际来源，不用函数名重建因果。
worker 取证遵循跨区间总 8 次、记录总 256 条；按关系限定范围读取 scheduler/functions，
函数 prefix-max 索引按首次访问的 worker 构建，不复制全 Trace。
frequency cap records 保留前后限制值、CPU 归属、来源行和严格下降证据。

按旧 `evolution.runtime.permits_lock(None, ...)` 契约，core 无 binding 模式默认启用 ART
owner/wake 证明，复用 `perfsage_public_lifecycle_add_locks`，不能以“缺授权”为由漏掉
既有能力。Pthread PI 与 FFRT lock context 不擅自开启。当前 native manifest 没有已验证
evolution binding 通道；显式 binding 部署仍属待验收，后续由 Python 可信编排提供窄
capability receipt，不把部署签名验证迁进内核。

worker 嵌套 lifecycle 复用同一 source，ancestor identity 排除和共享 query 预算限制
循环/重复调查；默认最大深度 3（`explanation_max_depth`），query 预算采用旧名称
`max_explanation_queries` 默认 8/clamp32，没有 `_max_explanation_queries` 隐式别名。
没有 ready 的 FFRT 仅列 task_lifecycles，不伪造 task_dependency_wait 或 queue delay。
新增合成完整 Binder request/reply 与 core ART owner/wake 的实际 ABI 测试检查 worker、
identity、来源行和有界 worker 函数/状态；本 Agent 未单独构建或宣称通过。

## r2 集中验收实际结果

使用 `outputs/parity-integration-20261016/build-r2/perfsage.dll`，六文件实际
**49 failed / 55 passed，36.53 s**，完整日志
`outputs/parity-integration-window-r2-tests.log`。默认 ART 与 frame_work_facts 新 ABI
用例通过。失败分类：33 处共享 investigation nullable comparison 崩溃（主集成修复）；
7 处 explicit outside/invalid window 被全 Trace 自动检测产生额外 scope（本 Agent 已
在 plan_scopes 将普通自动 detector 限定 trace kind）；1 个新增 Excel 用例缺合法 app_name
和 1 个 Binder 合成缺 sched_wakeup（补完整输入，没有降低断言）；1 处 normal controls
validation 投影待 population 对照；4 个旧反向 Fence 链期待；2 个旧 Python hook mock
失效，其中 empty .ftrace 在扫描时被标 unknown_text/unsupported 导致无法到原生 invalid
分类，属于接入实际缺口，已交主 Agent，不能只删除断言。

`test_window_failed_reporting` 的 invalid/outside 用例已移除不再调用的 Python mock，
outside 使用真实 [100,200]ms Trace 与窗口外输入，保留报告 unknown/coverage 断言。
上述补修尚待下一次统一构建验证，不将 r2 记录改成通过。

### r2 旧期待的逐项处理

`partial_scheduler` 按保存的旧 oracle 实测改成 `validation_findings` 为空；仍保留
唯一 finding、Running=50ms、unknown=50ms 和正证据支持断言。没有增加控制查询。

4 个 Fence 失败不通过恢复用户撤销的倒推路径修复：

- 可选 `select_window` 的 reverse catalogue 只有 composition gap/应用 slice，未提供
  已验证 delivery cycles；其应用帧结束于 180ms，呈现 gap 为 [250,350]ms。固定 70ms
  marker 不足以判 typical_long_frame，保留 anomalous gap、选择链和 composition 库存，
  明确断言 multi_frame/无 representative。
- 仅给匿名 `hops` 两段长度的用例同样没有可验证应用/交付身份；改为不得产生 typical
  claim，但仍必须保留两段异常、200ns gap union 和 selected_chains=[0,1]。
- 实际应用优先窗口的长帧分支只分析代表帧，frame_count=1，不能再把两条倒推 chain
  都算报告帧；仍断言应用侧入口、排除未关联鸿蒙线程和单报告条目。
- 实际短帧分支是 short_frames 而非旧 fence_frame 类型，仍保留两帧、shallow 路径、
  单报告条目和线程范围约束。

这些是迁移期合成行为断言的契约修正；没有重生成冻结输出，也未修改 Fence 内核规则。

## r3 结果与窗口任务状态补修

指定七文件使用 build-r3 实际 **5 failed / 101 passed，44.22s**，日志
`outputs/parity-integration-window-r3-tests.log`。全部新增生产窗口、恢复、Binder、ART
与 closed-descendant 用例通过；剩余两个直接 `_analyze_one_trace` 测试继续依赖已淘汰
Python 调查路径，现改成真实原生 joint 长帧/两短帧输入，保留代表帧、合并渲染线程、
单报告条目和应用侧范围断言，不再演进 Python 决策。

三个 failed-reporting 中，空 Trace 本来就应跳过，不能拿它替代 parse failure；失败用例
现提供真实 malformed binary。另两项暴露窗口业务状态丢失：纯 outside 曾被普通执行
成功状态覆盖。新增原生 `window_execution_status`，单元和归并统一按实际窗口状态计算
completed/partial/failed/cancelled；纯 outside 为 failed，混合为 partial，invalid skip
为 completed，并按来源去重 `trace_count`/`invalid_traces`。Python `mode_result` 仅读取
该计算字段作为既有 public Fence status，保留 `execution_status` 审计。没有改变帧选择、
原始异常、根因或覆盖率。新增实际 ABI 的全 outside/混合/全有效状态矩阵。

R4 补修尚未构建验证，不能将 r3 记为全通过。

## 最终窗口集中验收（2026-10-17）

使用 build-r4 DLL 加最终 Python 报告/路径修复，指定七文件实际 **109 passed，30.78s**：
`outputs/parity-integration-window-r4-report-final-tests.log`，独立 basetemp
`outputs/parity-integration-20261016/window-r4-report-final-tests`。没有跳过/放宽 chart
断言；长帧、短帧、真实 Excel、窗口状态矩阵、invalid 去重、取消/恢复、Binder、默认
ART、closed descendants 和 Windows 长路径均由这组实际调用覆盖。

此前 r4 还发现并修复报告投影丢缩略图：无可选反向链的原生窗口从已保存 bounded
`details.result.frame_trace_window` 拼接展示；原生 finding 顶层身份与 oracle 嵌套 frame
身份都只作格式适配，不查询 Trace、不再调查、不推导新关联。测试保留完整 native
envelope，避免误走旧 Python 解释入口。Windows artifact 目录创建也使用既有
`_native_path`，没有缩短测试路径规避 WinError206。

本记录仅证明上述七文件与 build-r4 的集中结果；不代替主 Agent 的其他套件、更新后
DLL 验证、真实性能和真实环境验收。
