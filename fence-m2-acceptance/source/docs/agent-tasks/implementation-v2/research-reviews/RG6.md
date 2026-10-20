# RG6 核方案：可执行方案与演进质量

## 第一阶段：先验独立判断（未读取 RP21–RP24 提案）

2026-10-18。本阶段只读固定问题包、架构及生产源码和公开固定原文，不读取作者提案内容。作者文件仅做字节摘要。原始阶段封存于 outputs/sprint-20261018-rg6/auto-review/phase1.md，SHA 见 phase1-receipt.json；后续审查不得改写本段。

1. 动作准入：native/unit_optimization_advisor.cpp 的 advise → OptimizationEvidence.resolve_checked → SourceSnapshotVerifier.verify_block 已是真实组合点。六种既有二级适配 rv_incremental/io_access/image_target_size/buffer_release/capture_disable/forced_sync_disable 应复用，不因 86 模式或 26 缺配方机械凑建议。原始支持根因、候选方案、ready、实施及收益各自不同。未出现真实源码/语义身份时继续 conditions_required；上游版本映射或相同函数名不能代替实际启用前像。
2. 已独立核验 AOSP 固定 commit 99b01a65… ViewRootImpl.java 的 mTraversalScheduled 已合并调度，新增框架“去重开关”会重复已有能力；EglManager.cpp swapBuffers 只有 waitForGpuCompletion 分支发射 Finishing GPU work 并额外 fence，不能删除正常 eglSwapBuffersWithDamageKHR 或呈现 Fence。两份全文由 git show 取得、git commit:path blob 与自算 Git blob 一致，SHA256 保存在 phase1-source-receipt.json。
3. 已核验 OH graphic 固定 commit 0fa4396… RSMainThread::ReleaseAllNodesBuffer：硬件分支保留 preBufferReleaseFence 后投递释放，普通分支委托 RSBaseRenderUtil。函数名/阶段长不等于可提前释放；真实生命周期、最后使用及同一 Fence 必须成立，不能把上游源码位置称为本次业务改点。
4. 组合缺口是真实的：optimization_portfolio 仅按 recipe_id/root_cause_id 聚合去重 proposal，标 causal_claim=false/shared_defect_proven=false、收益 null；不是兼容性求解器。后续 S04 必须基于同前像、动作目标、实际工作实例建立互斥/依赖/未知。工作时间重叠既不充分证明同一工作也不充分证明互斥；度量轴、源/执行、线程代次和责任路径须一致。贡献并集不是干预收益，多方案收益不能相加。
5. 版本知识：applicability.matches 已要求精确组件 repository/commit/capture 和 mapping_evidence，未知商业构建保守拒绝；不得用公开一致性绕过。source_workspace._generation/_inventory 已冻结未完代次、按 Git diff 枚举改动，源码分片/删除有账；定向研究应复用而非重建全仓扫描。仅同 blob 不证明跨文件依赖、采集和 build mapping 不变。
6. gaps.observe 已有机制/缺失条件/版本域/事实能力四轴去重；reviewed_research 也有不可变审查快照和生产状态分离。新增适用增量只能追加、不能改旧任务；研究准入不能关闭实现/效果缺口。
7. P6 生产已有 pipeline 的源码快照、可信 argv 检查、packages 的精确制品/评测/独立质量/授权激活/冻结。四类制品适配仍须实际消费者/原生实现，不能只复用锁 handler 假装全部完成；反例真值不能从开发者输出生成。RP24 尚未收到，不标失败或代写。

本次不构建、不执行 Trace、不调用模型、不发布、不改生产/作者/共享知识/冻结基线。没有设备业务效果或原生验收声明。各已成熟条目允许滚动准入，不等待 RP24。

## 第二阶段：已收专题逐项裁决

RP21–RP23 共19个唯一 proposal_key：9 accepted、8 revise、2 needs_evidence、0 rejected。accepted 均仅限下述 research 准入子集；无原生构建/Trace/产品正确性/收益/批准声明。RP24 尚未收到，RG6状态为 `partial_adjudication_awaiting_manual_RP24`；已收三专题全部逐项审完，可以独立交接。

独立检查：RP21五份固定AOSP全文均重新取自本地公开Git对象，commit:path→blob、自算Git blob与SHA256一致；相关发射/提前返回/正常同步边界已读。RP23七pin全部独立ls-tree匹配，只验证引用元数据，不假称新机制正文或商业构建兼容。RP22以项目工作树为原始来源，无上游机制新主张。107个唯一项目引用/作者摘要组合中72个有声明SHA，4个已漂移：analysis_unit.cpp、contracts.md、coverage_matrix.py、research_pool.py；已重读当前实际消费者，不当成作者错误或旧构建验收。其余明细见 `reference-audit.json`。

来源引用精度：RP21五个exact_excerpt中Properties.cpp/.h两条含省略号，并非可按原样导入的完整字面片段；独立正文和所列范围见 `source-range-audit.json`。不使用这些缩写作为SourceVerifier的逐行通过证明。RP23将20条配方写成22条且称全部参考带commit不正确；以本次 actual recipes[] 为准。

### RP21.P01 — accepted

**唯一接收owner**：A17

**准入范围**：仅准入三个旧别名已委托规范 ID 配方的静态复用记录；新增版本化 K02 记录，不改 R00 冻结初始缺口或声称设备已具备动作。

**依据/裁决**：decision_projection 的别名→perfsage_conclusion_identity→advisor canonical→配方精确匹配完整链可读，java_monitor/gc_pause 已有配方。作者“别名表证明生产确实发射”不成立：接受别名可处理，不证明真实输入频次或本次适用。

**不准入**：不因别名归一关闭内容/实际修改位置/二级适配缺口；不把 lock_kind 覆盖分支无条件抹掉。

**实际消费者**：native/decision_projection.cpp::conclusion_mechanism；native/decision_projection.cpp::perfsage_conclusion_identity；native/unit_optimization_advisor.cpp::canonical/advise；native/unit_optimization_knowledge.cpp::recipes

**反例**：android_monitor_wait + lock_kind=art_runtime_lock 最终可变 art_runtime_lock，不必永为 java_monitor。；未知变体 java_monitor_wait 不能自动新增别名。

**缺口**：本次没有真实原生输入/输出验收，保留工程验证待办。

**下一步**：A17 追加已有能力去重条目；A05 如需动态特征化沿实际 native 入口验证，无须重写别名。

### RP21.P02 — accepted

**唯一接收owner**：A05

**准入范围**：仅准入当前 harmony/openharmony 被 advisor 平台短路的生产缺口定位，按具体已审机制实施；不准入全平台放开。

**依据/裁决**：platform_supported 与 advise 的早退实际存在，unit_scopes 的显式 harmony 生产者存在。这是当前范围中的实现缺口，五条主线已包含 OH，不能仅以“等待新的业务准入”无限搁置；但去掉早退仍不能补齐各机制配方/身份。

**不准入**：不将九机制全记已覆盖、不删除 no_action_recipe 缺口、不准入 AOSP 配方套 OH，不把 OH support 作为需要新权限才能研究的门禁。

**实际消费者**：native/unit_optimization_advisor.cpp::platform_supported/advise；native/unit_scopes.cpp::frame/startup observation production

**反例**：guest 在允许集不等于纯 OH 已准入。；完整外部事实不能绕过当前平台短路；单独放开平台也不等于动作条件齐备。

**缺口**：各 OH 机制的适用配方/节点、Buffer 或 task 身份仍按对应研究确认。

**下一步**：A05 复用 RG2 已审机制逐项提出平台+证据合同；A17 记录多层缺口，公共平台接口交 A00/A01。

### RP21.P03 — revise

**唯一接收owner**：A05

**准入范围**：暂不准入 T1–T4 作为通用二级门禁；可保留六个现有适配器的边界盘点。

**依据/裁决**：≤4096 字节/≤15 个换行是现有词法源码块适配器的工程上限，不是所有可实施方案的必要业务条件；D15 允许配置/资源、跨位置行为与人工维护者实施。由六适配器外推 lock_scope 永远不可实施、数据库不是纯计算、56 模式只缺采集和授权均证据过强。D12 明确要求内容/对象/队列字段，不能说设计不包含。

**不准入**：不增加静态 l2_admissible=false 封死未来能力；不把未研究、未接入、不适用混为一类。

**实际消费者**：native/unit_source_verification.cpp::verify_block；native/unit_optimization_evidence.cpp::resolve_checked；native/unit_resource_solution.cpp::prepare_resource_change；docs/agent-tasks/implementation-v2/design-addendum.md::D12/D15

**反例**：受控配置动作可由维护者可信 argv 实施，不要求自动生成单语句 C++ 变换。；跨位置移出临界区可有明确前后行为/不变量，不应仅因超16行永久拒绝。

**缺口**：需纠正通用门禁外推与 D12 字段/未研究状态；逐机制补实际动作条件，不能只重贴模板。

**下一步**：作者改为逐机制当前适配器缺口与可证伪条件，标 T1–T4 是当前受限 adapter 能力；A05 复核后按成熟子集实施。

### RP21.P04 — accepted

**唯一接收owner**：A05

**准入范围**：准入上游引用增加明确角色、固定 pin/正文核验状态的附加元数据；复用原 site gate。

**依据/裁决**：proposal 仅解析 /+/ 确有缺口。但 buffer_release 的 GitHub /blob/<40hex>/ 已固定，解析不支持不等于 reference_pinned=false；官方文档也不能仅因 URL 稳定就变成固定源码。当前 20 条配方不是 RP23 所称22条。

**不准入**：不准入作者“buffer_release 必须未固定”的负例；不凭任意40位 URL 宣称 blob 已核；不把 site 的 caller_attested symbol 当 AST。

**实际消费者**：native/unit_optimization_advisor.cpp::proposal location；native/unit_optimization_knowledge.cpp::buffer/recycler/capture/gpu/layout/jit/binder constants

**反例**：GitHub固定 commit 解析失败仍应是已声明 pin、未解析，不能谎称未固定。；官方网页只支持一般语义，不证明设备构建或本次改变位置。

**缺口**：新增字段精确合同与 reference 状态词汇待 A05/A00 对齐，原生检查尚未执行。

**下一步**：A05 用类型化 source/doc、pin_declared/pin_verified/parse_status 或等价窄字段实现；A17 复用已审来源；无需为所有 docs 链接强补源码。

### RP21.P05 — needs_evidence

**唯一接收owner**：A05

**准入范围**：保留 resolver 差异为待特征化问题，不改建议准入。

**依据/裁决**：两段 resolver 静态不同可证；尚无已授权正式生产路径生成全部标签缺失且仅形状可用的实例。随意手造 finding 只能证明函数条件不同，不能证明真实入口漏洞；不得因此扩张默认推断。

**不准入**：不把标签缺失默认成 AOSP，不用推断平台改变旧根因或直接放行 ready。

**实际消费者**：native/unit_optimization_advisor.cpp::platform_supported；native/unit_supplementary_explanations.cpp::platform；native/unit_scopes.cpp

**反例**：若所有正式观测显式写平台，静态分歧不是现存任务缺陷。；纯 OH 的显式标签不能由 doFrame 形状覆写。

**缺口**：缺正式 producer 可达实例和保持平台约束的预期行为。

**下一步**：A05 从 scope producer→序列化→advisor 实际链做特征化；若不可达，登记无需修复；若可达先细分 audit reason 再核准行为。

### RP22.F01.action-identity-vs-root-cause.v1 — revise

**唯一接收owner**：A05

**准入范围**：接受 recipe+root 分多行这一事实，不准入同配方即同动作的归并规则。

**依据/裁决**：现有分组键可证；但 lock_scope 对两个真实锁对象/业务调用可能要求两个不同修改，同 recipe、同 finding、多根因不能证明单一动作。作者要求非 ready 两根因共享 action_identity 的正例混淆类别与实际动作。

**不准入**：不把 groups.length 解释为实施动作数；不只凭 recipe/root 去重实际动作。

**实际消费者**：native/unit_optimization_advisor.cpp::optimization_portfolio/proposal；native/decision_projection.cpp::perfsage_conclusion_identity

**反例**：同 recipe 对不同文件两把锁要两项不同动作。；同前像相同 after、相同实施合同在多观测出现才可去重为一个实际动作。

**缺口**：缺实际目标/前后像动作身份，需改测试与 action_identity 合同。

**下一步**：定义 recipe_family_identity 与 bound_action_identity 分层；后者绑定真实对象/版本/前像+后像/意图，再由 A05 实现、A06 提供实际 work refs。

### RP22.F02.no-computed-union.v1 — accepted

**唯一接收owner**：A05

**准入范围**：准入实际 proposal/work 关系的非相加影响附加产物；有完整同轴身份才算责任贡献并集，否则 unknown。

**依据/裁决**：当前 advisor 同规范根因取最大、portfolio 收益 null；没有跨 proposal 工作交集计算属实。可借用 U02 工作引用，保留旧主根因与影响值。既有 null 已避免系统自动求和，不应夸大成现存已发布双计缺陷。

**不准入**：影响并集不是可消除工作或净收益；区间重叠不是同一调用/同对象证明；无完整跨度不得推断无重叠。

**实际消费者**：native/unit_optimization_advisor.cpp::advise/optimization_portfolio；native/unit_investigation.cpp::frame_responsibility；native/unit_supplementary_explanations.cpp::unite/span_rows

**反例**：不同线程同墙钟重叠的 CPU 工作不是同一工作。；等待原因和父等待引用同一责任区间不能加两次。

**缺口**：跨 proposal 被消除 work 的生产引用与覆盖尚未接线；本审查不验证收益。

**下一步**：A05 按 D15 S04 接收 A06/U02 的同源/执行/时钟/代次/度量轴与区间，输出 overlapping_work_refs 和缺口，保留 estimated_gain=null。

### RP22.F03.cause-interval-identity.v1 — accepted

**唯一接收owner**：A05

**准入范围**：仅准入已核 supplementary 两族的范围陷阱及 cause-specific intervals 借用要求；完整提取器待逐族证据合同。

**依据/裁决**：linked_stage_causes 与 public_mechanisms/network cause 的 start/end 确实复用 finding，而 investigation_detail.intervals 来自 unite(spans)，用 scope 范围当工作会造假重叠。

**不准入**：不把 ownership_intervals 当每个 cause 的跨度；不以通过 marker_complete 的任意 marker 自动代替该 cause 的被消除工作；未逐族证明的 primary/hypotheses 保持 unknown。

**实际消费者**：native/unit_supplementary_explanations.cpp::linked_stage_causes；native/unit_supplementary_explanations.cpp::public_mechanisms/network cause construction；native/unit_investigation.cpp::ownership_intervals

**反例**：两 cause 各工作段不相交但 finding 相同，结果不可判100%重叠。；整帧 main/RT ownership 分区不是该具体锁或 IO 的工作区间。

**缺口**：primary/hypotheses 全部 detail 家族的区间语义与覆盖仍需映射。

**下一步**：A05 明确逐 cause 家族的 interval/axis/coverage adapter，A06 对齐 WorkEvidenceView；缺字段不回退 finding 范围，不新增查询。

### RP22.O01.exclusivity-by-preimage.v1 — revise

**唯一接收owner**：A05

**准入范围**：保留精确验证过前像为必要定位依据，不准入同前像即互斥。

**依据/裁决**：正例说同 repository/commit/path/line/sha256/before 即 mutually_exclusive，但反例承认相同 after 是同一动作，二者直接矛盾。还遗漏多块部分重叠、相同文件不同快照、配置实际作用对象/进程代次。

**不准入**：不把“不同before”统一当无冲突；不同版本应不可比，同快照交叠不同片段可能冲突。无依据保持 compatible_unknown。

**实际消费者**：native/unit_source_verification.cpp::verify_block；native/unit_optimization_evidence.cpp::resolve_checked；native/unit_resource_solution_support.h::ready

**反例**：同before同after是重复，不是互斥。；同文件两处不同源码块仍可能重叠或有业务依赖；不重叠也不证明可组合。

**缺口**：缺完整前后像/目标/多块交叠与配置作用域判据，作者正反例需一致。

**下一步**：加入 duplicate_action（同目标+前后像+实施合同）、mutually_exclusive（同前像不同不相容后像）、requires 经具体依赖证明、unknown；S04 核准后实现，限制成对复杂度。

### RP22.O02.buffer-release-vs-readback-defer-ordering.v1 — needs_evidence

**唯一接收owner**：A05

**准入范围**：只保留释放后重排需要真实资源/生命周期证明的调查风险，当前不产具体 requires satisfied/refuted。

**依据/裁决**：现有 readback_defer 无该代次生产者，queue_id+sequence 还需 source/执行/生命周期。正例“未引用”在缺完整使用证明时不可推 absence；负例同代次区间相交也不充分证明不可组合，可能读回先完成再 release，或合法 GPU Fence 继续覆盖。

**不准入**：不由同帧/同线程/相邻时间建立依赖；不因候选两配方同时存在就写硬依赖边；不要求 release Fence 立即发信号。

**实际消费者**：native/unit_optimization_knowledge.cpp::buffer_release/readback_defer；native/unit_optimization_advisor.cpp::release_refs；native/unit_buffer_solution.cpp

**反例**：同代次但 readback 在 release 前完成可合法。；GPU 已提交且 release Fence 正确覆盖，不必 CPU 主动等 GPU 完成。

**缺口**：缺 readback work→buffer generation 的正式关系及完整使用/生命周期证明。

**下一步**：A05 与 A06/U02 登记 work→buffer 使用/最后使用/重排后顺序的缺事实；有实际 producer 与正反例后重审，先保持 compatible_unknown。

### RP22.O03.opposing-direction-limitations.v1 — accepted

**唯一接收owner**：A05

**准入范围**：仅准入从既有配方风险引用的可能资源权衡与验证提醒，status=needs_measurement、实测方向未知。

**依据/裁决**：缓存/预热/延迟初始化可能改变驻留、GC、启动与后续成本，现有配方与 D15 有原文依据，可复用无须新机制查询。作者正例“direction 取文本”必须限“潜在风险方向”，不能等同本次实测方向。

**不准入**：不自动互斥、不按两个 recipe 名判本次共同对象、不推百分比/净收益/综合排序分。

**实际消费者**：native/unit_optimization_knowledge.cpp::image_target_size/allocation_lifetime/texture_reuse/startup_initialization；docs/architecture-v1/optimization-patterns.md::7

**反例**：小缓存可能减少分配与 GC，不是必然增加 GC。；预热和延迟初始化不同模块可共存，不能按名称判冲突。

**缺口**：本次无实测方向与幅度；用户业务效果和工程实现另验。

**下一步**：A05 将风险来源与适用对象/指标分别保存；实测方向 null/unknown，正反控制齐备再晋升；A07 仅投影。

### RP22.M01.portfolio-action-identity-and-consumer.v1 — revise

**唯一接收owner**：A05

**准入范围**：认可 portfolio 已生成而可视消费缺口；不准入将现有 group 直接重命名为同一动作。

**依据/裁决**：startup_native_report 对 owned findings 提案展开，真实 portfolio 组合点已存在，应补消费而非重做。但当前 group 可含多个不同实际目标；一 group 一个 action_identity 和跨根因强同一测试不能成立。

**不准入**：不让报告 Python 求解相容性或合并 finding；不把 recipe_only identity 显示为一项可实施动作。

**实际消费者**：native/unit_optimization_advisor.cpp::optimization_portfolio；native/analysis_unit.cpp::execute portfolio composition；native/unit_business.cpp::business_projection；src/perfsage/startup_native_report.py::project；src/perfsage/startup_report.py::optimization_proposals_markup

**反例**：同 recipe 多观测不同业务源码位置可包含多个真实动作。；单动作多观测不得被报告再次计作多个丢帧或收益。

**缺口**：精确分组层级/绑定动作与 report consumer 合同未对齐。

**下一步**：A05 先修 F01/O01 的身份与 relations 合同；交 A07 窄报告补丁（原报告owner），ready 子集可独立接线，不等待全部研究。

### RP23.P01.version-domain-dedup-implemented — accepted

**唯一接收owner**：A09

**准入范围**：复用 gaps.observe 四轴与固定 source/counterexample 追加请求；无第二去重存储。

**依据/裁决**：当前 observe 对 identity_fields digest、同源已知反例复用、新源或新反例创建 parent_request_id 的源码链可读；K02 reviewed_research 也有四轴不可变准入元数据。作者没有运行工程测试，审查不代写已通过。

**不准入**：不声称相似文字自动归一，不将 accepted 研究登记等同 implemented/quality/activation。

**实际消费者**：src/perfsage/evolution/gaps.py::observe/research_requests/link；src/perfsage/knowledge/reviewed_research.py::dedupe_key/register_batch/query

**反例**：同机制新版本源或新反例必须追加研究修订。；措辞/出现位置变化不能强迫重研；缺授权 source_snapshot 不得加入。

**缺口**：本次未运行 gaps 工程验收；登记时引用既有独立收据，不能凭此标新能力通过。

**下一步**：A09/A17 登记已有能力，后续仅补规范版本词汇与实际消费者；保留历史ID和旧冻结请求。

### RP23.P02.canonical-version-identity — accepted

**唯一接收owner**：A17

**准入范围**：仅准入新版本化元数据规范形与受服务端固定别名映射；旧自由文本保留 legacy_unparsed。

**依据/裁决**：gaps._strings 仅排序去重文本，语义相同版本的不同文本会形成不同身份。规范化需可逆到冻结目录，不能泛化 URL 前缀或接受用户自报别名。

**不准入**：不放宽 applicability.matches，不重写 R00/旧gap_id/旧任务，不把公开镜像地址视为商业构建映射。

**实际消费者**：src/perfsage/evolution/gaps.py::_strings/observe；src/perfsage/knowledge/research_pool.py；src/perfsage/evolution/applicability.py::matches

**反例**：frameworks/base 与 frameworks/av 不能前缀归一。；同commit不同采集语义/设备映射不能因仓库别名被合并适用。

**缺口**：新词汇/schema/未知与旧文本迁移的精确兼容接口仍需 A17/A09 对齐。

**下一步**：A17 明确 typed component/repository/commit/capture 域和别名版本；A09 消费新元数据，A00 对齐迁移合同，新旧状态显式分开。

### RP23.P03.delivery-source-domain-gate — revise

**唯一接收owner**：A17

**准入范围**：保留接收端来源域/ pin/schema 校验方向；不准入只有现有17仓白名单的硬拒绝规则。

**依据/裁决**：统一任务明确允许必要原始公开来源，R00 自己列有未纳入镜像的来源缺口；冻结目录只描述当前已固定集合，不等于永远只允许原17仓。Out-of-catalog 新公开固定源应 pending catalog extension/待独立核验，不等同私密域违规。单靠无Git字符串不能证明 commit:path/blob 对应。

**不准入**：不把官方网页当正文pin；不把同basename来源当设备事实；不让一次错误终止其余topic。

**实际消费者**：src/perfsage/evolution/review.py::SourceVerifier.verify；src/perfsage/knowledge/research_pool.py::_validate_reception；docs/agent-tasks/implementation-v2/research-parallel-checklist.md::统一合同

**反例**：新固定公共 ability_runtime 来源可合法补缺，不应因原目录缺失被判涉密/无效。；catalog 内任意commit字符串仍可能无对应path/blob，字符串匹配不够。

**缺口**：来源扩展与访问域规则/验证状态需拆分；修正“现有全部作者来源必通过”的测试。

**下一步**：A17 设计 source_domain、catalog_match、pin_declared、pin_verified、extension_pending 分轴；显式拓展固定公共来源交 A00，复用 SourceVerifier，不双维护 Git。

### RP23.P04.knowledge-pin-resolution — accepted

**唯一接收owner**：A17

**准入范围**：仅准入离线固定知识 pin/嵌入字面量一致性检查；已有检查复用，缺镜像明确 unavailable。

**依据/裁决**：7个 baseline commit:path→blob 已由本次独立 ls-tree 全匹配；native baseline 常量与嵌入字面量已有运行时验证，可将确定性只读断言前置。RP23“22条配方全部带commit”错误：实际20条，多条参考为官方文档URL，应分别记类型而不是让全部通过固定源码检查。

**不准入**：不把元数据pin审计当正文机制审查、设备兼容、实现/收益验收；不自动改常量/知识/默认库；不自动lazy fetch。

**实际消费者**：src/perfsage/knowledge/coverage_matrix.py::validate；native/unit_supplementary_explanations.cpp::baseline verification；native/public_mechanisms.cpp::perfsage_public_mechanisms_baseline；src/perfsage/evolution/review.py::SourceVerifier

**反例**：固定doc URL没有仓库blob应 not_applicable_to_source_pin，而非假通过或全局失败。；pin解析成功不能代替文章所述机制/控制流成立。

**缺口**：离线检查具体适配/未解析状态仍待实现；本次7pin只证元数据。

**下一步**：A17 在既有验证器加入分类型显式检查，A01 仅评估构建阶段接点；先修计数/引用类型和检查输入身份，保留原首根因/缓存合同。

### RP23.P05.upstream-staleness-targeted-reopen — revise

**唯一接收owner**：A09

**准入范围**：接受 citations 文本 changed/removed/unavailable 审计，不准入“未变blob即无需重开任何相关研究”。

**依据/裁决**：同path同blob在相同取码规则下正文和行号相同；作者反例“同blob行号仍会因无关编辑移动”不成立。反之 header/macro/capture/调用方依赖变化会改变适用性，作者虽列反例，after 的零重研规则未覆盖它。

**不准入**：current只能是 cited_text_unchanged，不能称 mechanism_current/build_applicable；缺依赖清单不能当依赖未变。

**实际消费者**：src/perfsage/evolution/source_workspace.py::_inventory；src/perfsage/evolution/gaps.py::observe；src/perfsage/evolution/scanner.py::scan

**反例**：.cpp blob不变但条件编译头或调用方生命周期变了，应重核受影响行为。；仅注释改变可触发文本复核，不自动宣称机制变更或性能回归。

**缺口**：需明确文本新鲜度与机制/采集/构建依赖状态，不遗漏跨文件重开条件。

**下一步**：A09 复用 source_workspace 的 diff/deletion与gaps.observe，冻结依赖/采集/策略摘要；正文不变复用文本审读，行为适用检查与定向重开独立保存。

### RP23.P06.incremental-text-reuse — revise

**唯一接收owner**：A09

**准入范围**：保留相同文本/采样策略的可审计复用，不准入仅hunk交集或同blob重命名即零模型/语义重审。

**依据/裁决**：source_workspace 的 changed-file 全64行分块、commit进入chunk digest属实，存在可优化重复读。但行1定义宏改变后文语义，rename可能改变 include/构建/反射路径；仅逐块相同文本不能完成问题依赖审查。现有 scanner 自身已传 diff，不能统称所有路径整文件重研。

**不准入**：不把复用全文证据当新commit已行为审查，不篡改旧 request/source_ref，也不因跳过模型删掉 eligible/unknown。

**实际消费者**：src/perfsage/evolution/source_workspace.py::_inventory；src/perfsage/evolution/scanner.py::scan；src/perfsage/evolution/research.py::research；src/perfsage/evolution/review.py::SourceVerifier

**反例**：130行文件首行宏变更可影响第2/3块，不能无条件复用语义结论。；同blob移动目录使 include/构建规则变化，不能无条件0新研究请求。

**缺口**：文本缓存身份与依赖审查分离、预算/恢复语义和实测节省尚未给出。

**下一步**：A09 先定义 reused_text、dependency_review_required、reverified_provenance 三状态及依赖失效；补宏/头/rename上下文反例与离线实际成本后重审，沿既有分块/扫描器接线。

### RP23.P07.analysis-identity-baseline-digest — revise

**唯一接收owner**：A09

**准入范围**：登记局部 fingerprint 使用版本字符串事实；暂不准入改缓存身份方案。

**依据/裁决**：_analysis_fingerprint 直接读baseline.version可证，但window_tasks._engine_revision还含Python源摘要与native implementation_identity，native_unit/检查点也绑定实现。需要完整实际复用链才能判漏洞。提案说摘要追加不替换旧版本，测试却要求仅版本字符串变化时fingerprint不变，自相矛盾。

**不准入**：不静默改缓存版本、不重建冻结基线、不用只看一字段声称所有旧结果可错复用；不把业务修订写成零成本重构。

**实际消费者**：src/perfsage/vnext/run_identity.py::_analysis_fingerprint；src/perfsage/vnext/window_tasks.py::_engine_revision；src/perfsage/native_unit.py::implementation_identity；src/perfsage/analysis/public_mechanisms.py::_verified_baseline

**反例**：保留版本字段再加摘要时，仅版本字段变化仍应不同fingerprint。；native implementation摘要改变已令相关恢复键失效的路径，不能再当未保护漏洞。

**缺口**：缺正式跨入口复用漏洞证明、兼容迁移与一致的正反测试。

**下一步**：A09 提交全入口身份/fastpath/resume调用图与同内容变版本/同版本变内容反例；A00/A01/A02 核准后才实施必要增量，无新并行缓存层。

## 未解决接口与滚动接收

- `S04-action-identity`，owner A05：recipe family/bound action identity；duplicate/conflict/unknown以及配置作用域待核准。
- `S04-work-interval`，owner A05：逐cause区间/度量轴/身份/覆盖；primary未知不能以finding替代。
- `K02-version-domain`，owner A17：typed新版本词汇与legacy_unparsed；不能改冻结R00。
- `E01-dependency-reopen`，owner A09：text_reuse不代表跨文件/采集/构建适用复审完成。
- `E05-RP24`，owner A16：用户初轮RP24未收到，不失败不代写。

A17可登记本次19条完整历史裁决，9条成熟子集可按owner独立推进；revise由总控派原作者修订并再次独立审查，needs_evidence只补精确缺事实。A16/E05保留RP24未收到状态。不得把本文件作为生产批准或文件所有权转移。

没有修改生产、作者、知识资产、唯一台账、冻结基线；没有构建、运行Trace、发布、替换默认库或重启服务。
