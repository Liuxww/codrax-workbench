# codrax 报告回归失败逐项核查

本轮处理报告精简后列出的 18 项既有失败，不重生成冻结基线，不调整根因、优先级、
取证范围或统计口径。分类为 10 项过时展示／结果断言、5 项合成输入身份冲突、
2 项测试替身接口过时、1 项实际展示术语缺陷。

## 18 项处理记录

表中用例名称均对应 `tests/` 中的原失败；改名的用例保留原名以便追踪。

| 编号 | 原失败用例 | 分类 | 查明的原因与处理 |
| --- | --- | --- | --- |
| 1 | `test_reporting::test_overview_uses_plain_priority_investigation_title` | 过时断言 | 标题已由 JavaScript 按数据生成，不再写死于总览模板。检查实际生成调用及标题。 |
| 2 | `test_reporting::test_overview_uses_ranked_priority_table_instead_of_bubble_chart` | 过时断言 | 总览当前展示操作分布；保留优先级表及排序信息检查，验证操作分布宿主。 |
| 3 | `test_reporting::test_priority_insights_show_problem_and_action_not_algorithm_jargon` | 过时断言 | 引号形式及已移除的说明文字改变，不代表行为丢失。保留问题、检查方向、视角表及未知状态的实际检查。 |
| 4 | `test_reporting::test_renders_self_contained_report` | 过时断言 | 显式文档标题原样使用，方案容器已暂停。验证内嵌数据、资源、当前根因宿主及方案容器不存在。 |
| 5 | `test_reporting::test_six_page_template_has_full_unified_scope_dashboard_hosts` | 过时断言 | 独立用例页已撤下。检查应用、操作宿主及用例宿主不存在。 |
| 6 | `test_reporting::test_six_page_template_has_operation_analysis_pages` | 过时断言 | 当前导航为总览、根因、应用、操作、帧五页。逐页检查导航与页面，并检查旧用例页不存在。 |
| 7 | `test_reporting::test_target_worse_than_baseline_is_always_called_degradation` | 实际展示缺陷 | 两条历史／帧比较提示残留“退化”。统一为“劣化”，保留该术语回归门禁。 |
| 8 | `test_native_optimization_advisor::test_guest_buffer_resource_chain_admits_same_recipe_in_both_paths[trace]` | 合成输入冲突 | 唤醒事件 `comm=app` 覆盖了既有应用线程名。使用同一线程的真实夹具名称；保留原方案、队列、影响计量断言。 |
| 9 | 同上 `[fence-gap]` | 合成输入冲突 | 同一生成器的问题。修正后验证 Fence 使用相同的原生准入及资源链。 |
| 10 | `test_native_optimization_advisor::test_bare_aosp_release_cannot_generate_same_queue_change` | 合成输入冲突 | 应用身份冲突使原用例未进入预期分析。修正后继续要求无方案且明确记录队列见证缺口。 |
| 11 | `test_native_optimization_advisor::test_async_or_below_threshold_work_cannot_borrow_wall_time[options1]` | 合成输入冲突 | `comm=thread` 与已知应用身份矛盾。修正后 2 ms Running 仍低于 10 ms 帧范围门槛，不能借用等待时间生成方案。 |
| 12 | `test_native_optimization_evidence::test_fence_and_startup_use_same_evidence_admission[fence-gap-guest]` | 合成输入冲突 | 共用 Buffer 夹具的主线程／RenderThread 唤醒身份不一致。修正后仍由原生核验线程、构建、源码及启用证据，保持二级准入断言。 |
| 13 | `test_window_phenomenon_primary_report::test_short_frame_work_cannot_outrank_saved_window_phenomenon[none]` | 过时断言 | 现有短帧路径明确使用 `window` 调查，不请求帧根因。检查原始 4 ms 工作、空帧根因、窗口首条结论、100% 分布及 HTML 中的可展开调用证据。 |
| 14 | 同上 `[last]` | 过时断言 | 同一窗口调查合同；保留“前序帧未送显”首条结论和单区间计数。 |
| 15 | 同上 `[drawn-last]` | 过时断言 | 同一窗口调查合同；不得把已测量短帧工作升级为确定高负载根因。 |
| 16 | `test_vnext_io_conversion::test_directory_map_device_and_hex_inode_matching[False]` | 测试替身接口过时 | `_execute` 已接收 `cancel_check`，替身漏参数导致被识别为转换失败。补齐窄接口；设备隔离、十六进制 inode 及未映射断言保留。 |
| 17 | 同上 `[True]` | 测试替身接口过时 | 同上，同时验证带 schema 的映射响应。 |
| 18 | `test_vnext_io_conversion::test_engine_runs_io_conversion_before_investigation_and_records_task` | 过时断言 | 文件名进入保存的转换事实及报告投影，不改写内核 `reason`。检查原首因、`dev 8:0 ino 42`、20 ms 影响、保存的 `catalog.db`、任务图、显式对账及 HTML。 |

上述 Buffer、Fence、捕获和低 CPU 工作夹具另用产生历史失败的 `ab50655e` 原生库
对照验证，修正输入身份后得到相同的准入／拒绝结果。短帧的窗口调查行为在该旧库上
也相同；没有通过新内核行为或调整门槛掩盖原测试问题。

## 扩大验证与实际 C++ 修复

- 当前 `SourceSet::loaded()` 返回 `SourceLease`，启动证据代码仍保存 `SourceEntry*`，
  首次原生构建复现类型错误。改为持有 `optional<SourceLease>`，让后续来源扫描和读取
  证据期间保持租约。没有复制 Trace、改决策、加预算或引入回退。
- 新增八来源启动用例，超出四个驻留槽；将实际保留证据的来源放到扫描前端，验证后续
  来源接入后的证据及已验证事实恢复。遵守原来的 `retained/omitted` 附加证据预算，
  不要求预算外记录凭空拥有附加元数据。
- 扩大测试发现的冷／恢复 `saved/reused` 只在明确的诊断镜像路径校验后排除比较，
  其余完整结果继续严格比较。持久化测试按 `durable_outcome` 合同只排除顶层执行诊断。
- 另两个启动夹具原工作仅 8 ms、8.2 ms，低于既有启动绝对 10 ms 门槛：文本正例改用
  实际 16 ms 工作；Buffer 负例检查 8.2 ms 见证保留而不获准为根因。未改变门槛。
- 扩大的 Fence 正例原窗口在帧完成前结束，无法选择该完整帧；补齐明确应用／线程并
  让合成窗口包含该帧完成点。不修改实际范围选择规则。
- 旧 `root_empty_panels.test.cjs` 单独抽取函数但未提供功能开关。补齐关闭状态，验证
  暂停时有内容也不展示；另保留显式开启下的旧渲染器和未知计数检查。
- 同期新增资源索引 smoke 的 vector 循环值复制被 `-Werror` 拒绝，改用常量引用；
  随后的原生中止定位为夹具漏初始化 IO 数组（`bad variant access`）。采用工作区已
  补齐初始化的夹具复核，不修改资源索引算法，不放宽 JSON 等价或半开区间断言。

## 验证及复现

产物均位于 `G:\codrax_test\outputs\failure-closure-18-20261023`，使用 G 盘 Python、
LLVM、原生库、对象缓存、pytest 缓存及临时目录。最终结果见该目录 `verification.json`。

最终固定快照验证：原 18 项逐项通过；Python 414 passed、JavaScript 17/17、
原生 smoke 24/24。真实保存结果只读回放的保留报告数据完整一致，原分析与显示
快照哈希不变；这不是重新分析真实 Trace 或现场部署验证。

工作区存在同期 C++ 修改，首次构建因源码变化被构建器拒绝。后续采用经过哈希核验的
固定源码快照，清单为 `source-snapshot.json`，库及源码绑定为
`perfsage_vnext.dll.build.json`。扩大验证中观察到的同期启动归并证据修复纳入最终快照
后重新构建验证；不能用先前库的通过结果代替最终源码验证。

验证结束时，工作区的 `native/unit_source_residency.h`、`native/unit_sources.cpp`
又出现同期后续改动，未纳入本次已验证快照。上述通过结果仅对应保存的源码绑定；
不能据此宣称包含这两处后续改动的整个工作区已经通过原生回归。未覆盖项保留原样，
不为本任务继续扩大修复范围。

冻结报告文件仅做读取及哈希复核，未改写或重新生成：

- `report_adapter_refactor_golden.json`：`052d5da6afdc2a14967e72b20c63470410c61b6cbc22423d0fa06155e9049243`
- `report_saved_explanations_4539b29.json`：`c0426385dfccc377f623280f09a0fda95fe5d8945b5f27c948754cd2626d6aaa`

未部署、未重启服务、未自动打开或批量改写报告。发布仍使用既有成套部署及来源核验；
无数据库或分析结果迁移。源码回退仅撤销本次对应行，保留其他未提交修改；服务回退
按既有配套发布目录切换。
