# A11 启研交付记录

## R13：启动端点准入与标签成熟子集（准备完成，尚未应用）

### 范围、输入与职责

本次仅接续 RG3 已独立审查的 `RP12.P01`（`RP11.P01` 为同一缺陷别名）与
`RP11.P02`；没有重做 RP09–RP12 首轮研究，没有自动实现其余提案。
已完整读取根 AGENTS.md、V2 README/priority-and-depth、R13 任务与相关架构边界，
核对 RG3.md/json、final-check、固定 OH 原文与实际 Python/C++ 生产消费者。
RG3 的 14 accepted 只是限域研究准入，并非本次全部交付。

实际源码核对：`startup_milestones.first_frame_label` 默认把未识别证据写为“首帧送显”；
`startup_native_report.project` 已保留原端点，故无需在 Python 重建端点或扩展接口。
`unit_scopes.cpp::harmony_first_application_presentation` 的 draw_re 会吞入 OH
OnDraw 两种 occlusion skip 发射记录。固定源码
`0fa4396a14a9717472a45ca45f184338760f720a` 的
`rs_surface_render_node_drawable.cpp:648–653,678–683` 在该点位后立即 return，
正常绘制点位为 695–704。使用已独审原文副本，不另拉可变主分支。

C++ 保留范围选择与端点准入，Python 只做既有事实的显示标签。两生产文件认领前
无未提交差异；没有接管 RS2、公用头、注册、解析、根因规则或其他 Agent 文件。
H01 三入口集成期间遵守 root 的生产 Python/C++ 冻结，本节产物为完整待合补丁，
不能描述为生产修复已完成。

### 局部设计与版本/接口

Python 实际字段：`first_frame_endpoint.status/kind/presentation_claim`，旧保存结果
没有 endpoint 对象时读 `milestone_evidence.first_frame`。显式 endpoint 未观测优先，
不因旧证据字符串升级。原生当前实际 kind 全集及显示：

| kind | 显示 |
| --- | --- |
| application_draw_completed_fallback | 首帧绘制完成 |
| application_QueuedBuffer_not_present_fence | 首帧提交 |
| application_RS_transaction_not_present_fence | 首帧提交 |
| application_buffer_submission_not_present_fence | 首帧提交 |
| application_swapBuffers_fallback | 首帧提交 |
| application_correlated_present_fence_wait_end | 首帧关联Fence等待结束 |
| not_observed、未知、未来 kind 或缺失 | 首帧未观测 |

`application_buffer_submission` 是现有 timestamp_source，不伪造为新 kind。
当前启动端点没有已核实、声称实际 presentation 的生产者；本次不增加虚拟呈现
kind，不凭 `presentation_claim=true` 或有 timestamp 就通用授权“送显”。
端点坐标/测量、阶段时长和原生根因不在报告层重算。

C++ 只在 draw_re 已匹配后，针对固定两种 `OnDraw[name](rect) [filterCache ]occlusion skip, id:`
后缀排除重绘候选。排除区间在 surface name 外，名称含 skip 不误伤。
普通 draw 使用字符串 find 快速门，不执行第二次 regex。原始函数事实完整保留；
所有原祖先关系、归属、同源、vsync、Fence 关联与既有回退不变。

明确业务修正示例：原先 skip-only 完整祖先链误选 wait end；修后无真实 draw 则回退
原 RS transaction 提交端点。skip 后有真实 draw 则后者可作为关联候选；没有提交和
合法 draw 保持未观测。该修正会使此前误收的端点/由其确定的启动终点恢复到原有
fallback；不是宣称“skip 没呈现/正常/失败”。已合法准入的非 skip 端点、原始第一条
根因、命名、统计和冻结基线不改。

无新增 JSON 字段、ABI、外部 schema 或事实缓存版本。实际计算行为变化的任务由
现有源码/原生 artifact 身份隔离；旧结果不批量改写，保存结果的只读标签可纠正。
跨模块文档/契约统一由 A00 合入，本 Agent 不修改共享文件。

### 实际产物和检查

- 待合补丁：`outputs/sprint-20261018-a11/r13-endpoints/endpoint-admission.patch`。
- 逐文件前后 SHA 与换行：同目录 `prepared.json`；`.proposed` 保留完整可复核内容。
- `prepare_patch.py` 仅生成独占输出，不写生产文件。
- 新独占测试：`tests/test_startup_endpoint_admission_r13.py`，32 例；包括新旧保存
  标签、显式 unknown 优先、未来 claim 拒绝、阶段只读、raw OH skip-only/
  skip+draw/普通 draw/名称含 skip/祖先缺边/无提交未知、原生预取消。
  原生用例强制显式候选 DLL 及 build.json/current unit_scopes SHA，禁止默认旧库。
- 已运行 `runtime/venv/Scripts/python.exe -S .../prepare_patch.py`。
- 已运行 `runtime/venv/Scripts/python.exe -S .../check_prepared.py`：22 项拟议标签
  检查、4 项 Python regex 静态交叉核对、新测试 AST、生产两文件 SHA 未变，通过。
  明确 **cpp_executed=false / native_called=false**，不以此替代修后原生验收。
- 拟议只读标签局部成本：100000 次调用 7 轮中位数 0.04304s；只是此主机辅助
  微测，不代表端到端 Trace 吞吐。新 C++ 分支实际成本待当前候选构建后核对。
- `git diff --check -- tests/test_startup_endpoint_admission_r13.py` 通过。

### 未完成与下一步

root 已核准上述限域与措辞，待 H01 集成解除生产冻结后由 root 放行 CAS 应用两文件；
然后统一构建新候选，实际执行上述原生与只读标签/旧结果检查，再由独立验证者复核。
目前未应用、未构建、未使用 DLL 宣称修后通过、未部署/替换默认库/重启服务。
RG3 其余 21 项并不因此失败，仍由其独立裁决和后续任务接续。


## R13：闭合审计与复用启动人口修复私有暂存（尚未原生执行）

接续 A00 派发，仅认领 outputs/sprint-20261018-a11/r13-closure/ 和本交接追加。
已核当前工作树、原台账、AGENTS、架构相关合同、V2 范围/R13/D12/D15/D16、RG3 与
登记 revision 12。现有首帧端点/OH skip 修复实际已经集成，不重复实现；原节“尚未应用”
是历史状态，现已由原台账的 CAS/构建/独审记录取代，不回写旧记录。

交付 closure-audit.md / audit.json：12 个实际函数生产消费映射，18 文件 SHA，
物理核对当前 104r2 DLL 与 134 个 native 构建来源；只读哈希检查，没有加载/运行库。
f086 独立 22 项中选出 7 个 R13 标签/端点场景，保留历史候选身份；当前 scopes/
population/contract 已不同，不能冒充当前独立验收。104r2 作者 287 通过单列。
研究条目 24 项（14 accepted、7 revise、3 needs_evidence），不是全机制已实施证明。

静态确认实际缺陷：auto_startup_scopes OH 全线程 has_start 删除所有 OnForeground，
后续复用启动可能丢人口。经 A00 精确授权，只准备 scopes 私有 patch/proposed：
Foreground 只有实际同步 parent 链证明嵌套于 OnStart，或共享同一完整
HandleLaunchAbility## 调用实例且恰有一个更早 OnStart 时才去重。不同调用/组件/
周期、坏父链、异步、无身份、Start 歧义保留；不凭同名或邻近，不将类型写成热/温。
当前生产文件未修改；正式公共应用仍由 A01 CAS。9 个 raw 独占回归已通过 AST，
未执行、未构建，无默认库/部署/服务操作，不把静态检查说成原生验收。

prepared.json 记录 source 前像 3421937672776b6cc9fb7b3b0f18b3a33044f7fc4d20943e9208e29be53fbcf9，
私有后像 bd96643e4a1a43e581c78c8346df6570db50edbe33f3882257fc99bc43594769，保留 CRLF。
现有 ABI/cache/schema 不改变，新实现 artifact 身份按原约定隔离。

没有把一个 seed 修复当作 R13 全关。F03/P02/P04 分别登记真实未实施字段与窄设计：
已物化 pre-main 同代次引用；既有 FramePresentationIndex 的 presented 附加端点；
AMS 同生命周期 seq/outcome 的有界索引。原 first_frame_endpoint/范围/首根因/测量
均不改，缺事实/身份/版本保持未知；ScopePlan 尚无共享派生字节账本接入，需要
A00/A01 明确内部固定额度/计费，population 公共接线交 A01、报告交 A07。AOSP
startActivityInner 最近时间选择也登记为未证请求关联，未在本次窄补丁扩动。

实际检查：python -X utf8 -S r13-closure/prepare.py（精确前像/私有后像、AST、生产未变）；
python -X utf8 -S r13-closure/audit.py（上述映射/研究唯一键/来源 SHA/旧 XML readback）。
未运行 native/性能，当前收益/工程闭合均不宣称通过。剩余：root 审批精确谓词，A01
集中候选构建与实际正反例、独立复核；F03/P02/P04 合同/容量对齐后分别实现并验证。
R14 与全研究池结束不作本项无限前置。唯一台账由 A00 更新。


### R13：已接受 F03/P02/P04 的私有 C++ 实现与完整接线候选（继续，未原生验收）

按 A00 后续明确授权，已完成 unit_startup_observations.cpp/.h 私有实现，不停在设计：
F03 借已有同主进程/明确创建/同代次 pre-main 引用；P02 复用已验证 FrameTimeline
frame/layer 实际 row/upid，附独立 first_present_endpoint，不改旧首帧/范围；P04 核
同 source/system_server 代次、唯一 seq、完整 async cookie、显式包名和唯一启动，
保存实际系统 outcome，不覆盖 startup_type。缺 birth/缺闭合/复用歧义保持 unknown；
OH 对无已核 AOSP 生产者的附件明确不适用，未知平台仍未知。fully-drawn 只有包名
没有请求身份，明确 unknown；不假装该不可观测边已经打通。

摘要 schema startup-evidence/1 与 startup-evidence-summary/1。A00 已原则核准内部
64KiB derived/16KiB strings，处于旧8MiB/256KiB共用限额之内。模块在旧 U02 完成后，
只接 typed host completed reservation，再预付每个附加树；返回 own reservation。
控制器经窄头 unit_work_evidence_budget.h 的真实 own 输出组合，不读 JSON 预算。
字段、实际函数/状态/异常/度量/预算和成本证明列 implementation-design.md。
设计最大形状成本见 cost-witness.json（88 Value/1467B key+string，预付95/2048）；
这不是原生 sizeof、运行性能或业务收益证明，实际集中验收仍必需。

已补真实 global 早期 clone 缺口：matching_legacy_analysis 与 accepted receipt 在
复制前逐字段排除新增附件/汇总，原旧字段及正常人口完整保留。原 registered unit
引用/身份经既有 authoritative 验证后，afterU02 逐附件实际节点/字符串预付、按最终
startup ID/source/原起止/唯一 unit owner 借用查回并克隆。冲突不拼，缺失/截断
显式 eligible/retained/omitted，旧无附件路径不产生虚拟已检查字段。不在 Python
计算；不复制大 Trace/函数树，不把缓存/报告层变成另一套调查。

integration-prepared.json 含4个公共文件精确前后 SHA/patch：analysis_unit.cpp、
unit_population.cpp、build_native.py、pyproject.toml。A01 统一合入与 H02/O04
共用 host 出口，不分别覆盖这些全文件 proposal；模块私有后像封在 delivery.json。
报告公共文件未改：原 startup_native_report.project 自然保留行附件，A07 只读显示。
当前业务范围依 A00 最新授权为丢帧/应用启动，不展开 R14 响应慢，不以它作前置。

准备的作者测试为9个 OH raw 人口场景、17个 raw/SQLite→native/save/reduce/read-only
附件场景及独占同生产对象 C++预算/取消/legacy/冲突断言。Python测试只装配输入、
调用、存储和显示断言；没有新 Python 求解。对新作者用例，执行前已把错误的
read_metadata() 改为真实 read() 后再给项目 projection（前者排除 findings）；
保留 reader-interface-fix.patch 和前版，不改原期望/产品/冻结基线。
未实际执行这些 native 测试或编译，本轮没有 runtime/USS/性能通过声明。

额外发现外部源码漂移：封版静态前像检查失败，生产 unit_scopes.cpp 已成为私有
proposed 的 bd9664… 后像；本作者没有写生产，root明确尚无授权/CAS收据。
原 prepared/audit 证据不改，source-drift.json 如实记录 writing actor unknown，
不能自行标正式已应用，集中构建需 A00 先核归属。其余4公共 proposal 的前像检查
独立记录；公共文件的真实并发写入应由 A01 重整精确 CAS。

剩余：root核准字段/预算代码与公共接线、解决scopes写入归属，A01集中正式候选；
独立人验证实际 C++ 路径、同次/复用启动和预算反例、逐原始字段不变、global与
正式报告保存/恢复、相关局部成本。AOSP startActivityInner 最近时间选择的具体
影响字段已单列未决接口，不借新附件覆盖原判断，不自动扩成其他分析入口整改。
唯一台账仍由 A00 更新；不部署、不替换默认库、不重启、不删除用户数据。

## R14：RG8 响应链研究交接收件（实现保持暂停）

2026-10-18，启研 A11 接收用户转交的 RG8 裁决。依据最新用户指示及 V2
README、priority-and-depth 的当前范围修订，本次仅保留研究约束，不恢复 R14，
不将其 objective、反馈范围、响应指标或验收设为其他任务前置。研究依据为
`docs/agent-tasks/implementation-v2/research-reviews/RG8.md` 与配套 `RG8.json`；
本次已读取 MD 中 RP32 原裁决及后续复核确认，不修改作者或审查产物。

### 限定接收与返修约束

- RP32.F04 accepted 仅为必要隔离门复用：同来源摘要、同物理执行、同可信时钟；
  同 source 不能证明同请求/响应。同一合法 trace 时间域无需强加 wall-clock 映射。
  复用既有 Unix 边界换算及 uncertainty 审计，不改算法。
- RP32.F01 revise：`interaction-scope-ref/1` 是 schema 版本，不是授权快照。
  来源摘要、操作目录/测量修订、授权边界、恢复引用须共同绑定，不能只按
  source_id+operation_id 读取当前目录。缺省请求指纹与输出不变；名称/最近操作
  不作兜底。正式编码和跨模块合同尚未对齐，不宣称 API 可用。
- RP32.F03 revise：删除同进程唯一无目标帧、最后任意日志作为响应下界的候选规则。
  真实反馈100ms、后台日志900ms不能导出900ms下界。必须证明操作目标内容到
  同实例实际呈现；`presentation_claim=true` 仍不等于目标可见。业务完成、提交、
  Fence signal、成功同 Fence 等待返回的上界、实际呈现分别保留；缺证仅保留
  已观测区间/candidate，latency 未知。下界须有同请求必要依赖或完整覆盖下目标
  仍 pending 的有向证明，窗口结束不能冒充反馈。
- RP32.M01 revise：先修 F01/F03，再讨论 `interaction-latency/1` 附加合成。
  完整 eligible/measured/unknown/omitted 人口及覆盖不足时不得声称整窗无 jank；
  至少一帧 measured 且零 anomaly 不充分。逐请求响应延迟分别保存，只有同一
  work 贡献可聚合去重。线程返回/IPC reply 须有 request-result/consumer 语义
  才能称 result_ready；未知不填零。

RP32.F02 输入关联归 A03，RP32.O01 动作门归 A05；RP31.P01/P02 仅复用 A06
现有局部生命周期观测，不补造启动目标、消费者或完成事实。以上 revise 均未因
本次收件准入在线规则。未来如另获恢复授权，仍沿 trace 既有权威及共享 C++
组合点计算，Python 只做契约允许的适配/保存/投影；C12/N02/P01 接口交 A00
对齐，公共头/注册交 A01，最终控制台端到端归 I01/Q01，不另建任务权威。

### 本次实际改动、检查与剩余项

仅追加本 R14 收件小节。已完整读取 AGENTS.md、V2 README 与 priority-and-depth，
读取 RG8 对上述逐项裁决及复核、现有 A11/R13 交付记录，并检查工作树既有修改。
保留 R13 私有候选“未原生验收”状态，不将历史候选/只读证据算作 R14 前置通过。
本次因最新明确暂停指示未继续 U01/U02/M03/R13 的 R14 实施前置验收，也未开展
R14 函数/字段/异常/版本实施设计、共享接口变更或代码修改。

已接线：本次无新增生产接线。无构建、DLL 加载、原生正反例、性能/Trace 检查、
发布或收益验证；未运行测试，不以研究逻辑反例冒充实际原生测试。ABI、缓存、
请求/结果 schema、冻结基线、首根因、统计、预算、取消/恢复均未由本次改动。
剩余项为 F01/F03/M01 研究返修及未来明确恢复后的前置核验、合同对齐、原生
实现/正反例与集成；仅登记，不自行启动，不阻塞其他当前任务。A00 ledger、
RS2 及其他在途文件所有权不变。
