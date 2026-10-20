# A05 开方交接

## S01：补齐方案条件表与字段一致性

### 开工实施设计（2026-10-18）

只执行 S01，认领 `native/unit_optimization_advisor.cpp` 的 proposal 条件/动作投影、自己的新增方案测试及本文；不修改 portfolio、公共头、RS2 策略/验证器、知识清单、A00 台账或其他在途文件。开工已有未提交修改按当前字节增量接续，不从 HEAD 还原。

已完整阅读 AGENTS、implementation-v2 README/priority-and-depth，核对 work-items S01、D01/D15、design-inventory、架构 README/contracts/migration。实际前置：G00 的 A00-handoff/g00-design-map 已冻结单帧入口和所有权；K01 的 A17-handoff/knowledge_coverage_matrix.json 已登记20配方、6适配器与14缺适配器；U01 的 A10-handoff/coverage/analysis-contract 已交付设计，WorkEvidence与响应目标仍未实现。RS2 最新 integration-results 明确实际接线与历史486通过/1旧报告断言失败，不以起始冻结文档的“未构建”覆盖最新交接，也不将其DLL作为本任务构建。

实际入口沿 `project_optimization_advice` 两重载 → `advise` → `OptimizationEvidence::resolve` → 原专项 → `SourceSnapshotVerifier::verify_block` → `proposal`。计算与状态投影保留 C++；Python 测试仅构造公开合成输入并调用真实 ABI，不实现业务门禁。

局部实现先复用现有字段：`preconditions[].condition/status/required` 将共同身份、线程生命周期、构建、业务义务、源码内容逐项表达；仅最终 `solution.ready` 允许映射为 verified_from_bound_external_facts，候选全部保留未知，不猜测中途已通过的条件。已有 `solution_evidence_reason` 保留原验证器拒绝理由。`source_content_verified` 在候选显式 false，ready true；收益始终未知、批准/设备部署保持 false。沿原 proposal_id 的 knowledge/source/observation/root/recipe/solution.digest，不修改知识版本或哈希算法。

有意业务变化：仅已ready且实际before/after为关闭 `debug.hwui.capture_skp_enabled` 的捕获方案，kind由code更正configuration；待核验候选可能涉及回调源码，仍保留code。其余实际代码变换保留code，不因名称带资源就标resource。无新增顶层协议、C++签名、ABI、缓存或查询；条件投影和kind兼容说明交A00同步公共合同/UML（不代写公共文件）。新增机会及多范围subject由S03另行对齐，本次不启动。

异常沿原协议：可选资料缺失/类型错误由共用验证器返回具体reason；取消runtime_error继续传播；不读新Trace、不扩大预算。持久化仍由既有分析/检查点保存proposal，报告只读。验收S-A/S-B/S-C使用本次源码隔离构建，验证完整/缺构建/错source或thread、重放/迁移快照/证据变化、仅上游位置不ready、首根因与原统计不变。下文追加实际结果，不预填通过。

### 所有权核对与确认

开工读取原ledger仍显示advisor.cpp为RS2-4 protected_inflight、requested_owner=A05，RS2 contracts也仍归Agent 4；因此没有据宽泛角色直接编辑。用户本会话明确回复“已交还，A05 可修改 S01 范围”后才执行该窄范围修改。RS2策略、验证器与知识文件不在交还范围。原台账由A00登记此事实，不由本任务改写。

### 条件 → 字段 → 检查函数 → 拒绝理由

下表按当前源码核对，字段路径以finding、sources[]及其context=optimization_evidence为根。asset输入由共用读取器还原同一context。除已返回的最终ready，不对短路未执行条件宣称通过。所有配方先过C0；有二级适配器者再顺序过C1–C7及专项条件。拒绝理由是原生实际reason，不引入另一套Python规则。

| 条件 | 实际字段 | 现有检查位置 | 主要拒绝理由/反例 |
| --- | --- | --- | --- |
| C0 原生诊断与业务范围 | finding.scope.platform、scope_identity.observation平台、side/source_id/observation_id/start_ns/end_ns；primary_conclusion/hypotheses/native_frame_explanations的status/source/is_llm_candidate/impact_kind/impact_duration_ns、root_cause_id/root_cause_thread_id、constraints.exclude_mechanisms | advisor::platform_supported/eligible/canonical/excluded/advise，conclusion_impact_threshold；阶段role排除 | platform_or_population_not_in_scope、observation_or_source_identity_missing、invalid_scope；无支持诊断不生成；无配方reviewed_solution_knowledge_missing；估计/LLM/基线不借实测门槛 |
| C1 原生专项见证 | native_frame_work_facts.functions及frame_components/aosp_frame_context_components：tid/name/start/end、marker_complete、scheduler_coverage_complete、is_async、states_ns.running；buffer_backpressure.episodes.release_links及producer thread | advisor::evidence_for/observed/gate | pattern_specific_witness_missing；其它线程同名、async、无调度覆盖、其它队列释放不能借用；measured_work门不额外要求函数 |
| C2 来源与证据绑定 | sources.source_id/sha256；context.schema/source_id/trace_sha256；optimization_evidence_asset.schema/path/bytes/sha256及binding | OptimizationEvidence::resolve_checked | solution_evidence_missing、source_identity_ambiguous、trace_evidence_identity_mismatch、evidence_inline_and_asset_ambiguous、evidence_frozen_asset_source_mismatch、evidence_frozen_asset_unavailable_or_changed；仅approved/ready布尔无效 |
| C3 线程代次与半开范围 | finding.thread_identity.status=single_incarnation、incarnations[0].incarnation；context.scope.thread_id/incarnation/start_ns/end_ns | evidence::incarnation/resolve_checked（递归组件线程） | evidence_scope_or_thread_lifetime_mismatch；tid重用、错线程或证据未覆盖finding区间 |
| C4 构建/版本/采集域 | context.build.schema/example_only/components[].component/repository/commit/mapping_evidence/capture.format/namespace | resolve_checked | component_build_unverified、component_build_ambiguous、reviewed_component_mapping_missing；固定upstream commit不等于设备映射，IO application允许实际已映射commit |
| C5 业务完成义务 | context.intent.kind=interactive_rendering、required_outputs恰为display、evidence_ref | resolve_checked | diagnostic_output_or_completion_contract_unknown；捕获本身是目标或混有SKP义务不晋升。当前启动/操作可复用已有finding，不宣称新interaction_latency端点已实现 |
| C6 专项语义/真实启用路径 | 下表6种适配器；debug类context.setting.origin/process_snapshot、name/kind/value/evidence_ref及picture_callback | resolve_checked → prepare_resource_change/prepare_buffer_release_change | actual_enablement_path_unknown；未实现适配器直接semantic_evidence_adapter_not_implemented，不继续臆测其它门已通过 |
| C7 实际位置与源码内容 | context.change_site或enablement_site.repository/commit/path/symbol/mapping_evidence/line/snapshot_path/sha256；专项change.before | resolve_checked → SourceSnapshotVerifier::verify_block | actual_change_location_missing、application_change_site_build_mismatch、code_snapshot_unavailable_changed_or_oversized、enablement_line_not_found、enablement_expression_not_reviewed、buffer_change_block_not_reviewed、source_block_lexical_form_unsupported；只给upstream发射点/注释/旧字节不可ready |

`resolve`把out_of_range/bad_variant_access/invalid_argument分别投影external_evidence_integer_out_of_range/external_evidence_type_invalid/external_evidence_invalid；取消runtime_error不被捕获为普通缺口。源码symbol仍是caller_attested_not_ast_verified；source_content_verified不证明设备实际部署。

### 20配方与三类目标/机制逐项映射

目标列“帧/启/响”指这些机制若已在相应真实finding被准入时的适用方向，不是额外支持声明；“响”仍限现有操作/帧范围，显式interaction_latency待R14。所有行复用C0与既有requirement/exclusion/verification/risk；不新增新机会检测条件。6条二级的C2–C7共同字段见上表，14条只有候选保留未知。

| recipe_id | canonical机制（精确现有ID） | 目标 | 必需专项字段/检查函数/实际拒绝理由；反例 |
| --- | --- | --- | --- |
| rv_incremental | android_rv_bind,android_rv_create | 帧/启/响 | C1=RV FullInvalidate；context.list_update.schema/evidence_ref、old_items/new_items及身份/内容/副作用/代次语义由prepare_list_change核；list_update_contract_missing、list_full_invalidation_binding_missing、list_bind_create_work_not_core_inside_invalidation、list_identity_effects_or_generation_unknown、list_bind_or_identity_semantics_unknown；整个集合确实改变/身份不稳定不合并 |
| image_target_size | image_decode | 帧/启/响 | context.image_decoder_target/image_decoder_reuse/bitmap_sampling（固定优先级），prepare_image_change核decode绑定、源/目标像素、配置与使用义务；BitmapFactory /1与ImageDecoder合同各走原分支；image_decoder_sampling_contract_missing、bound_image_decode_not_core_work、image_decoder_use_or_geometry_unknown、image_decoder_target_not_a_downscale等；需要原像素/改变色彩或后续放大不晋升 |
| text_reuse | text_layout | 帧/启/响 | requirement=文本/宽度/字体/语言/样式等价与失效；resolve_checked无适配器，semantic_evidence_adapter_not_implemented；可变span/字号改变不能复用 |
| traversal_updates | android_repeated_traversal,compose_layout,compose_recomposition | 帧/启/响 | requirement=同节点/状态与保留必要中间事件；同上未适配；动画/真实约束变化不是可消工作 |
| readback_defer | graphics_readback_cpu,graphics_readback_wait,graphics_readback_fence_wait,image_encode | 帧/启/响 | requirement=目标不依赖结果、可安全移出且不join；同上未适配；截图/保存本身是目标不延后 |
| texture_reuse | texture_upload,graphics_context_creation,shader_compile | 帧/启/响 | requirement=内容/context代次等价；同上未适配；context丢失/首次必要创建不当重复 |
| buffer_release | bufferqueue_wait | 帧/启/响 | C1=同队列release；context.buffer_release的schema/evidence_ref/queue_id/buffer_sequence/acquire/release/last_use/independent_work与last_use_semantics/fence_protocol/work_effects/error_contract由prepare_buffer_release_change核；buffer_source_contract_missing、last_use_fence_or_independence_not_reviewed、native_same_buffer_generation_missing、pre_release_call_evidence_truncated、last_use_or_independent_work_not_observed_in_order、independent_work_not_on_observed_producer_wait；仍有借用/CPU/GPU义务不能提前归还 |
| capture_disable | graphics_capture | 帧/启/响 | C1=endCapture；setting.name=debug.hwui.capture_skp_enabled、kind=system_property、picture_callback=absent；resolve_checked，actual_enablement_path_unknown；SKP为目标被C5拒绝；ready实际动作是配置关闭 |
| forced_sync_disable | gpu_completion_wait | 帧/启/响 | C1=Finishing GPU work；setting.name=Properties::waitForGpuCompletion、kind=native_assignment；resolve_checked，actual_enablement_path_unknown；正常Fence/必要业务同步不能移除；实际动作为原生赋值代码 |
| binder_batch | binder_wait,harmony_ipc_wait | 帧/启/响 | requirement=请求/权限/顺序和可控服务端、可合并往返；无适配器，semantic_evidence_adapter_not_implemented；依赖请求不能批处理。harmony平台当前被C0拦截，不将机制列存在视为OH入口支持 |
| lock_scope | lock_contention,java_monitor,art_runtime_lock,mixed_java_locks | 帧/启/响 | requirement=真实owner/锁/代码、快照版本与原子性；同上未适配；采样owner/重入未知不能移动 |
| io_access | io_blocking,memory_page_fault | 帧/启/响 | context.pread_reuse由prepare_io_change核schema/evidence_ref/file_generation/dev/ino、两次原生有序调用、访问偏移/长度/返回值、结果/错误语义；native_io_file_identity_missing、native_ordered_io_call_bindings_missing、bound_repeat_read_not_core_io_work、io_exact_successful_repeat_range_missing或io_exact_successful_adjacent_range_missing、io_file_generation_effects_or_errors_unknown；/2只合并同不可变打开代次相邻范围，mm_file不能代替pread |
| database_plan | database_query | 帧/启/响 | requirement=查询/参数/规模/实际计划及更新代价；无适配器，同上reason；全量扫描可能更优，不按名字加索引 |
| transaction_scope | database_lock,database_commit,storage_sync | 帧/启/响 | requirement=事务与失败恢复/持久性边界；同上未适配；每次必须持久不可合并提交 |
| allocation_lifetime | gc_pause,gc_execution,object_allocation,memory_direct_reclaim,memory_reclaim | 帧/启/响 | requirement=分配来源/所有权与合法生命周期；同上未适配；仍有异步借用或运行时缓存不能释放；只服务目标延迟，不扩内存产品 |
| startup_initialization | class_loading,jit_compile,art_app_image_update_cpu | 启/帧/响首次使用 | requirement=首内容不依赖、初始化顺序/错误和Profile构建适用；同上未适配；必要provider/安全初始化不移动 |
| scheduler_isolation | cpu_scheduling_delay,priority_insufficiency,cpu_affinity_wait | 帧/启/响 | requirement=实际队列/配置/权限和可修改限制；同上未适配；无就绪事实/温控必需不推断可用CPU |
| priority_dependency | priority_inversion | 帧/启/响 | requirement=等待对象/调度类/命名空间/权限；同上未适配；优先级不可比不能替换同步原语 |
| network_reuse | network_connect | 帧/启/响 | requirement=有效目标、重复建连、客户端复用与隔离；同上未适配；切网/服务端关闭不强行复用 |
| input_critical_path | input_input_handler,network_response_wait,network_transfer | 响/帧/启内容交付 | requirement=必要目标与附属义务可分；同上未适配；完整结果/安全/排序本为目标不可删 |

各配方的`requirement/exclusion`直接来自reviewed_recipes，条件表不替代实际适配器。K01的GAP.X-L2.14-recipes-without-adapter继续开放，新增机会条件属于S03；本任务不扩充这14种业务能力。

### 接口与兼容增量交领航

两重载签名、SolutionEvidence、repair-proposal/1及proposal_id输入完全不变；知识仍optimization-knowledge/4-resource-solutions，事实/解析/ABI版本不变。实际新增是既有preconditions数组的5个condition值：trace_evidence_binding、thread_lifetime_and_scope、reviewed_build_mapping、business_completion_contract、source_content；字段形状仍condition/status/required。candidate的source_content_verified现在显式false，ready沿原true。保持原3个unresolved_gaps聚合ID兼容：semantic_eligibility包括来源/代次/构建/业务义务，actual_change_location包括实际位置及源码内容，exclusions_absent包括专项反例；不将新增条件行当成新的策略或单独的部分通过证明。

有意业务变化仅ready capture_disable的kind=configuration（精确before/after是setprop属性关闭）；其它code不变，资源配方实际生成的是代码变换，未新增resource kind。静态核对static/report.js和startup_report.py按条件status/required及code_changes.activation消费，未按proposal.kind枚举分派；legacy适配器保留原生结果，不新增报告计算。A00接收本文精确字段/业务变化后同步contracts/UML及台账，A07/其它消费者按既有数组投影复核；本任务不取得公共文档编辑权。

S-B保持旧身份语义：已准入资料的语义digest变化使proposal_id变化；snapshot_path搬迁不影响digest。未准入资料沿旧空solution.digest生成candidate，不新增对不可信原始输入的哈希身份，不能把候选拒绝理由变化说成二级事实已绑定。

### 静态与前置核对证据

U01实际u01-analysis-contract/1、coverage/1及check.json已读取，check.errors=[]；新增查询启用额度仍0，S01不调用拟议WorkEvidence。K01现有axes.recipes的20个ID逐项在本文表中找到，6个l2_adapter=true，missing_recipes=[]；本机condition-table-check.json保存静态收据，不能作为二级动作通过证明。

本次改动前advisor源码SHA256为7f5545a5200549044b18a89621e23453f3b1ae900d8517cabaabbaf61b78f497，与G01正式manifest中对应源摘要完全相同；改后为6dcec9d9fd570d25be32e1d347388fef32ec43da03f29e064ba05f4c24eddaf7。既有未提交增量原样保留；Git总diff包含旧改动，不把其90行新增全算作S01。当前S01仅增加5条件行、candidate源码核验布尔与精确已绑定动作kind投影。

### 构建过程中的未通过记录

所有候选均隔离在outputs/sprint-20261018-a05/s01，不替换默认库。开工预构建与一次工具链初始化尝试已主动停止：前者在认领确认后需纳入本次源码，后者停在VsDevCmd。初次预构建曾复用A01内容寻址对象缓存；停止后复制对象到A05独占缓存，最终构建只在本任务目录重验对象和真实依赖，不清理或覆盖他人缓存。

显式本机MSVC/SDK环境后的build-verified.log：67生产模块全部编译完成、无编译错误，但build_native.py:162的source_snapshot门禁拒绝（sources/headers changed during build），exit 1，未链接/执行smoke、未接受DLL。没有把编译通过当候选通过，也没有关闭门禁或替换旧库。首轮起始快照在builder内存中，失败不导出manifest，故不冒充已精确定位其变化时点；随后最新对象依赖与当前原生源码核对build-drift.json为空，不能倒推首轮无漂移。G01对照另有unit_comparison.cpp在途差异，已单列g01-source-differences.json，不将其差异直接当作首轮具体漂移时间证据。

重试先保存131项retry-source-before.json，再以相同正式入口/编译参数/独占缓存构建perfsage-s01-retry.dll，保留build-retry.log，后续追加实际门禁结果。

### 正式原生门禁结果

重试实际exit 0，14组正式原生smoke全部执行通过；库与测试使用同一批生产对象。候选为outputs/sprint-20261018-a05/s01/perfsage-s01-retry.dll，SHA256=9b69bd028ba1ba718aa8952b5ae76f3b573b4735b13126bd50169e1a80f11708。旁置.build.json与native-acceptance-binding.json记录131项源/头摘要、编译器/参数/产物：当前源码不匹配0，测试副本与正式获准库字节摘要相等。生产67对象逐项重新扫描与校验后命中，14测试对象本轮实际编译，仍重新链接并运行全部smoke，不复用旧DLL或测试通过记录。C++17/O3/Wall/Wextra/Werror保持，测试O2/UNDEBUG；builder耗时1212.447秒，仅为本机开发构建成本，不是Trace吞吐。

为并行验证，先复制本轮新链接库为独占perfsage-s01-check-copy.dll并记录test-copy-identity.json；当时标记not_yet_accepted，不提前计通过。最终正式候选与该副本摘要一致且门禁exit 0后，才将其Python ABI检查计入验收。严格S01 10项已通过（26.52秒），tests-strict.log/xml保留。

首次完整方案测试停在既有test_generated_io_change_preserves_success_short_read_and_error_fallback调用VsDevCmd，原tests.log只到45%，无最终通过结果，主动停止、exit -1，不计成功。保留该轮临时目录与日志；向新测试进程提供相同本机MSVC/SDK环境后，以新basetemp完整重跑原6文件/原断言（包含该IO代码编译及三类短读/错误检查），不删用例、不修改共享测试。重跑记录tests-env.log/xml。

### 最终实际检查与真实接线

- 完整回归：159 passed，154.19秒，exit 0（tests-env.log/xml）；6文件为本人的test_native_advisor_s01.py及既有test_native_optimization_advisor.py、test_native_optimization_evidence.py、test_native_resource_solutions.py、test_native_buffer_release_solution.py、test_native_resource_integration_rs2.py。包含6种已有二级适配器的正向/缺条件/反例、普通帧/Fence/启动、原首根因与统计保持。强化断言的S01独占10项另复验10 passed，26.52秒，也已包含在最终159项中，不加总成169个独立案例。
- S-A：删构建mapping_evidence、错source、错thread/incarnation、缺实际位置、业务输出义务冲突均保持candidate/conditions_required、source_content_verified=false；所有未最终准入的条件保持unknown。完整资料按原最终门禁proposed/ready。完整primary_conclusion/hypotheses与测量相等；既有资源测试还逐字段比较metrics/groups/formal_groups/ledgers/frame_inventory/impact_attribution/jank_detection等统计。
- S-B：相同输入重放完整proposal相等；snapshot_path搬迁不换ID；已准入intent证据引用变更改变solution_evidence_digest/proposal_id，旧保存对象不变。知识版本与原ID算法未改。新旧原生库4场景的proposal_id/readiness一致。
- S-C：仅上游参考时无code_changes/实际位置；提供上游ATRACE发射字节及匹配hash，也因不是实际启用表达式返回enablement_expression_not_reviewed，保持一级。component_locations仍将upstream_reference与已核验enablement/resource/consumer位置分角色。
- 实际调用：项目Python仅装配公开合成ftrace与外部合同，经既有_request → native_unit.execute → C++整单元/共享根因 → project_optimization_advice/OptimizationEvidence/专项/SourceSnapshotVerifier → proposal投影；无Python根因/方案回退。comparison-after.json记录加载正式获准库及实际ABI unit=1 / merge=4 / session=2。
- 4场景各重复3次：AOSP capture普通帧、guest capture Fence、AOSP capture启动、AOSP forced_sync普通帧。严格比较所有finding移除proposal后的全部字段（含根因/测量/范围/调查/预算审计），均相等；proposal除5项条件、候选显式源码核验布尔及有意kind变化外其余字段均相等。comparison-before/after.json/log保留。G01库只作改动前对照，不作本次完成库；advisor源摘要与改前一致，另有unit_comparison.cpp差异，不称全源码相同。
- node tests/report_optimization_proposals.test.cjs：exit 0，候选渲染、来源链接与转义通过。git diff --check -- native/unit_optimization_advisor.cpp：exit 0；LF/CRLF提示不是业务失败。新增文档/测试另做UTF-8及行尾检查，不修改冻结基线。

### 实际检查命令与收据

仓库根目录，维护解释器runtime/venv/Scripts/python.exe（3.12.14）。完整日志/manifest/源码快照/ABI结果在本机忽略目录outputs/sprint-20261018-a05/s01/，不是产品输入或进度权威。工具链环境取该目录toolchain-environment.json中的既有本机MSVC/SDK值，只注入本次进程，不改系统/服务配置。

构建实际argv：runtime/venv/Scripts/python.exe scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --jobs 4 --cache-dir outputs/sprint-20261018-a05/s01/native-cache --output outputs/sprint-20261018-a05/s01/perfsage-s01-retry.dll。

完整回归实际argv：runtime/venv/Scripts/python.exe -m pytest tests/test_native_advisor_s01.py tests/test_native_optimization_advisor.py tests/test_native_optimization_evidence.py tests/test_native_resource_solutions.py tests/test_native_buffer_release_solution.py tests/test_native_resource_integration_rs2.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a05/s01/pytest-s01-env-user --junitxml outputs/sprint-20261018-a05/s01/tests-env.xml。

实际进程环境：PYTHONPATH指向仓库src与tests；PERFSAGE_NATIVE_LIBRARY与PERFSAGE_INTERVAL_LIBRARY均显式指向本轮perfsage-s01-check-copy.dll；PYTHONUTF8=1、PYTHONDONTWRITEBYTECODE=1。该副本与正式获准库SHA256一致（native-acceptance-binding.json），不可用其它DLL补位。重放另选basetemp/日志/候选名，保留原收据。

前后对照命令：runtime/venv/Scripts/python.exe outputs/sprint-20261018-a05/s01/compare_s01.py before outputs/sprint-20261018-a01/g01/stable-20261018/candidate/perfsage-g01.dll；再以after及outputs/sprint-20261018-a05/s01/perfsage-s01-retry.dll执行。辅助脚本只构造公开输入、调用真实ABI、比较保存结果与计时，不实现根因/方案规则。

### 成本与剩余项

cost-observation.json保留同路径4合成单元各3次的原始秒值/中位数、proposal字节增量及实际audit。新库中位数约0.2723/0.8115/0.2980/0.1432秒，旧对照约0.2352/1.1774/0.6501/0.2968秒；主机并行负载不同，且另有unit_comparison源码差异，不是提速或性能无回归证明，不外推4000份。4个已ready方案紧凑JSON分别增加962/962/962/953字节，新增固定条件元数据，不复制大型Trace。实际audit.additional_queries/additional_budget_consumed均0；原预算未扩大。未测进程树USS、4000份吞吐或实际业务改码收益。

S01自己的实现及局部原生检查已完成。交付仅三处：native/unit_optimization_advisor.cpp的proposal投影、本人的tests/test_native_advisor_s01.py、本文；公共头/绑定/RS2策略/验证器/知识/报告/冻结基线未修改。原生签名、ABI、事实/解析/知识版本保持；唯一有意业务变化是实际捕获属性关闭方案kind=configuration。

等待A00据本文同步精确条件词汇/kind语义到公共contracts/UML、更新原ledger并登记用户交还的advisor.cpp窄写权；消费方复核仍走既有proposal投影。现有14个无二级适配器的配方继续candidate，不计能力完成；新机会条件/多范围身份由S03另行对齐，显式interaction_latency由R14等原owner推进，本次不启动。独立G02/Q01与真实业务收益不由本开发用例替代；未自动发布/部署/修改业务应用/打开报告或开展下一任务。

### S01 自动接续核对：复用已有实现，不重做（2026-10-18）

本次仅接续 checklist 步骤20 S01。重新读取根约束、架构/迁移相关合同、D01/D15、K01、原台账及RS2冻结/交接。台账S01仍in_progress，因此核对的是未完成的接收/验收，不把原作者实现再写一次。父总控明确当前r2集中回归包含V01四缓存测量，本工作未启动竞争编译、CABI执行或性能测试；源码/公共头/测试/知识/策略/默认库均未改动。

实际源核对：advisor.cpp仍为`6dcec9d9fd570d25be32e1d347388fef32ec43da03f29e064ba05f4c24eddaf7`，既有S01测试仍为`413de11e00a6140f7740c2d4a05cb6236c500804a2a3d20b349c3def6a051384`。15个方案/知识/共用证据/列表/图片/IO/Buffer/源码核验/门槛相关文件与原S01正式构建记录均逐字相同，也全部被当前r2 sidecar绑定。当前134项原生源/头与r2构建摘要无漂移；r2库为`1041003f6631584adae8863ac3c625ec20bd10ec993e65d415ae3fbf231f90b9`，sidecar为`55d342a32e9e786b353b043798a5ef62e822f90ddeddbabd02595e538053ffaa`。

只读检查脚本：`runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a05/s01-followup/audit_s01.py`，实际121项通过、0失败。输出`source-audit.json`逐项保存20配方机制/模式与K01相等、6条真实二级路由/14条明确缺适配器、五条件、ID/候选/收益/根因/预算边界、现有普通/窗口/启动消费者和构建绑定。121是静态/产物一致性检查数，不是121个原生业务用例。未使用Python重建条件准入或求解规则。

真实调用继续是`unit_business.cpp::project_native_frame_explanations`尾部的`project_optimization_advice(analysis["findings"],control,manifest.sources)`，经`advise`逐诊断/配方门控，交`OptimizationEvidence::resolve_checked`，已有六适配器和SourceSnapshotVerifier最终决定ready。`proposal`仅投影该最终结果。普通/窗口/启动消费沿共用业务投影；20条机制的“帧/启/响”映射是已准入finding中的方向，不代表缺失的显式响应端点已经接通。未实现适配器在读取外部source前返回具体unknown reason，不能由caller提供ready/approved布尔升级。

复用实际检查而非重跑：原`tests-env.xml`为159 passed/0 failed/0 errors/0 skipped（XML suite 152.363秒）；原`tests-strict.xml`为10 passed，包含于159中，不相加（XML suite 17.421秒）。固定stdout另记159 passed in 154.19s、10 passed in 26.52s；与XML时长不同，本文分别按产物引用，未推定差异原因或覆盖旧资料。159是原S01库的作者行为检查，不冒充当前r2已重跑159项。当前r2的`build-3.log`实际执行了advisor原生smoke，输出“native optimization recipes, gates, unknown fallback, identity, budgets and non-additive grouping passed”；15组总smoke中的该组是真实当前对象执行，但不能替代当前r2全部S-A/B/C独立验收。

未发现需要本次新增业务代码的S01缺口。已将仍待A00同步的精确公共合同文字放在`outputs/sprint-20261018-a05/s01-followup/contract-addendum-for-A00.md`，只补既有五condition、source_content_verified及ready捕获动作kind=configuration的语义，不直接改公共契约/UML。旧proposal ID、知识版本`optimization-knowledge/4-resource-solutions`、分析/事实/解析/ABI均不改。资源/验证器仍归RS2，不据“当前文件相同”取得其写权。

成本复用原`cost-observation.json`：每条方案固定增加953–962字节条件元数据，实际additional_queries和additional_budget_consumed为0；原4场景×3次为未控制并行负载的开发观察，不作吞吐提速或真实规模结论。此次只读审计无新增Trace读取、事件解析或条件查询。

交总控独立验收：直接复核当前r2精确绑定和已有S-A/B/C断言，在最终基准结束后安排最小当前库实例即可；不能以本作者自报或静态121项直接标整体验收通过。S02/S03/S04不在本次派发内，未开展。14条未具二级适配器、显式response scope入口、真实业务收益分别仍由原任务承担。没有替换默认库、重启、发布、自动打开报告或修改实际应用。

## S02：接收在途方案并核对建议集成（2026-10-18）

### 接续设计与实际所有权

S01已由总控独立验收并登记implemented后，正式接续checklist步骤21 S02。本次只核已交接的advisor调用点，不取得RS2三个策略、事实库、共享Evidence/SourceSnapshotVerifier或公共头/注册的写权。完整核读三份原owner handoff、interface-freeze、evidence-intake、最终integration-results和BR1记录；早期“未接线/未运行”已由原集成owner的后续实际结果更新，不能只摘早期文字判失败，也不抹掉历史487项中1个报告标题断言失败。

本次检查目标是整个调用关系是否把实际finding、责任线程、完整外部context、原生witnesses、取消及最终源码核验交齐。没有改变配方、根因、事实或预算。若缺口属于RS2，应交原owner而不是在advisor重写策略；此次逐项核对未发现需要源码补丁的传参/审计缺口。

### 精确生产链与字段

| 实际生产方/调用 | 参数/字段 | 消费及最终状态 |
| --- | --- | --- |
| run_admission.create_run / mode_execution.run_rows → freeze_sources | 显式source_contexts、真实source_id/sha256、完整合同及授权源码字节；普通/窗口/启动别名按原入口核验 | 冻结optimization-evidence-asset/1；frozen只是接入状态，不是ready |
| native_execution._request → unit_business::project_native_frame_explanations → project_optimization_advice | 原manifest完整sources；actual findings、原生已准入diagnosis.thread_id、原有半开范围 | advise不再选线程，调用external.resolve(recipe.identity,finding,diagnosis.thread_id,Value(refs),control) |
| OptimizationEvidence::resolve_checked → prepare_resource_change | 整个context借用；finding、tid、control原样传递 | rv_incremental→prepare_list_change；image_target_size→prepare_image_change；io_access→prepare_io_change，非子文档/非另建规则 |
| BR1分支 → prepare_buffer_release_change | 真实同队列/同Buffer代次witnesses及完整context、control | 专项ready只表示资源语义和变换准备好，不跳过最终源码核验 |
| OptimizationEvidence → SourceSnapshotVerifier::verify_block | change_site或enablement_site、专项实际before、原shell/transformation标志、control | 来源/hash/线程代次/构建/业务义务先核，源码hash/行号/有效代码块最后核；其后才out.ready=true |
| proposal → native_optimization_proposals/native_optimization_audit | solution.reason、digest、location/change/refs、ready | 保留solution_evidence_reason、original proposal_id与research/readiness；source_content_verified不等于设备部署或已改善；additional_queries/budget_consumed仍0 |

三个专项及BR1均经同一最终验证器；读入冻结asset失败/来源冲突、缺合同、错source/线程保持candidate及原理由，不将专项准备好当最终ready。`resolve`只捕获可选资料的out_of_range/bad_variant_access/invalid_argument，取消runtime_error不吞成缺证据；源码读取和策略循环沿既有poll。未追加Python准入或求解。

契约沿`rs2-resource-interfaces/1`、`optimization-evidence/1`、`optimization-evidence-asset/1`、`repair-proposal/1`及现有列表/IO的/1与/2、图片/BR1各/1分支。没有新签名/字段/版本需要公共文件合入。当前17个advisor/策略/头/最终核验文件均与S01正式构建相同；与RS2最终库相同16个，唯一差异是S01已独立验收的advisor五条件/源码布尔/capturekind投影，不能说整个文件集合与旧RS2完全一致。

### 实际证据和最小待执行检查

只读命令：`runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a05/s02/audit_s02.py`。188项源码/产物核对通过、0失败；记录当前134项原生source无漂移、精确r2库`1041003f6631584adae8863ac3c625ec20bd10ec993e65d415ae3fbf231f90b9`和sidecar`55d342a32e9e786b353b043798a5ef62e822f90ddeddbabd02595e538053ffaa`、各route真实行号。188是静态/产物检查数，不是原生业务用例数。

原S01作者159项真实CABI结果复用，不重跑、不与strict10子集相加，不冒充本轮独立检查；这些覆盖三专项完整/缺条件/错线程、BR1、普通/窗口/启动及首根因/统计保持。RS2原统一集成487项中486过/1旧报告标题断言失败继续原样记录。当前r2 build-3.log实际执行advisor、list_solution_rs2_unit和native_io_solution_rs2_index三组原生smoke；其中advisor/list/IO测试含原生取消检查，但不能据此声称全部新版图片/BR1矩阵已独立复验。

当前库最小补验已暂存`outputs/sprint-20261018-a05/s02/staged/tests/test_solution_integration_s02.py`，**尚未运行**。4个参数化案例分别覆盖列表、BitmapFactory、pread、BR1；每例5次实际CABI计划调用：完整、缺外部合同、错source、错线程、原生preset取消，共计划16次正常返回+4次直接CABI取消。完整/各拒绝出口严格对比primary/hypotheses及metrics/groups/formal_groups/ledgers/frame_inventory/impact_attribution/jank_detection。完整方案的upstream_reference与verified_resource_change_site/verified_consumer_handoff_site分开，估计收益仍null、发布批准false。

取消补验特意不使用`cancelled=lambda:True`后误称已经进入C++：当前Python包装在调用前就短路。暂存测试直接按既有CABI签名传已置位uint32 flag并要求原生return_code=5，保存请求和原始返回，释放原生result.owner。它验证C++入口取消，不声称在飞取消或命中特定专项内部poll；内部poll另有上方当前同对象smoke证据。测试只是传入公开合成数据/调用/断言，不实现方案判断。

此时总控A16独立功能Gate后还有A02paired性能独占，按总控指示未启动编译、CABI或基准，避免干扰阶段时延/USS。建议总控让独立审查者在串行GO后直接执行最小现库矩阵，避免作者先跑后独立重复相同20次；本作者不据静态核对自行关S02。新测试只是私有待验收材料，未写入生产tests或改现有冻结基线。

### 成本、未完成及交接

本次无产品源码修改、无新查询/Trace读取/索引/大对象复制，成本仍复用S01固定条件元数据及RS2已记录的局部开发观察；不外推4000份或声称真实收益。S02不扩14条尚无二级适配器、不补RT generic→typed根因、不拓展响应端点或自动业务采集。真实设备完整事实/源码合同与真实收益仍待用户；这些边界不等同本次接线缺陷。

已交`source-audit.json`、最小待执行矩阵、原owner与当前r2绑定及本节。**剩余：独立执行/裁决最小当前库矩阵后由A00登记S02**；未部署/替换默认库/重启/打开报告。S03及其他任务未获本次派发，未自动开展。

## S01 补充：RG8 方案条件收件与返修（2026-10-18）

用户本轮逐键交接已收到。绑定RG8当前决定修订4及完整性修订5（不是顶层历史修订1），审查MD SHA e1eb39da0d1330375dba4e09faf57f374a5ef76e2703c29c3c04a3a800e58913、JSON SHA 83e3c1c9f5f1994ea1a2ce824e19dd8895d921c1cdab61a6353f43296a275257。产物为 [A05-RG8-conditions.md](A05-RG8-conditions.md) 与同名JSON，含4条逐键动作/位置与前像/前后行为/正确性/验证/回退/缺项，及R01五类两路径正反例。本次是S01条件材料补充，不宣称S03已派发或完成，不改变前述S02待验收状态。

限定接收 RP29.A01.readback-consumer-gate.v1 与 RP32.O01：前者仅复用readback_defer的必要目标/真实消费者/不立即join/错误取消资源义务门，缺源帧生命周期或合法控制流与回退不ready，截图本身是目标不移出；后者只复用input_critical_path条件，触发/端点/责任段/消费者及必要与附属义务缺一均不晋级。均为L1材料；未准入新contract、L2或响应端点。已有丢帧/启动不等待暂停R14。

RP29.F02.decoder-target-trace-crosscheck.v1 保持revise：将 observed_desired_before（旧listener后/pre_density）、measured_output_before（旧实际输出）、proposed_target_after（新目标）分开。现有rewrite_literal_target_size先按已测旧输出构造旧字面量并核实际源码，再按新目标核尺寸/比例/使用等条件；旧540×960→新270×480是现有模板允许方向，不加新旧相等门。“无dw/dh=未setter”“已setter=已最优”两断言撤回；密度与裁剪关系未证即未知。F01发射/解析归A10，本轮对Java正文仅引用RG8已审结论，没有假称独立重读。新拒绝规则或模板扩展须另列业务变化并交原专项owner/A00对齐，返修尚未研究准入。

RP30.R01保持revise：撤回calls≥2驱动重复动作及统一repeated_work门的设计，区分同有效输入重复消除与必要工作成本优化。前者核输入/对象/配置/请求代次、完整执行、消费者、副作用、确切可省工作和实际位置；后者核完整一次工作、规模、算法/参数与可控实现，不能遗漏单次大工作机会。五类各列正反条件；wrapper/递归、不同payload、流式token、分块密码更新均不能按marker次数视为重复。实际缺producer/来源/前像时只列补证；不新增五配方，不改database_plan/allocation_lifetime或统计。

实际核读链：advisor::eligible/advise/gate→OptimizationEvidence::resolve/resolve_checked→proposal；图片decoder_target模板；supplementary_work::record的markers.push_back(row[0])及区间并集；SourceSnapshotVerifier::verify_block。后者现支持最多16行/4096字节前像且核≤1MiB源码hash，不以“只能单行”作为阻塞。接口版本仍repair-proposal/1、optimization-knowledge/4-resource-solutions、optimization-evidence/1及既有image-decoder-target-size-contract/1；条件文档概念不是新ABI字段。读回/输入仍返回semantic_evidence_adapter_not_implemented，五类无配方仍reviewed_solution_knowledge_missing。未知及收益null，proposal ID、ready门和首根因没有产品改动。

实际执行：Node文档核对 outputs/sprint-20261018-a05/rg8/audit_rg8.mjs（export audit(root)，通过node_repl导入调用），119项静态检查通过、0失败；覆盖4键最后裁决/owner、作者6份摘要绑定、动作要素、5类正反例双产物一致性、17输入字节不变、UTF8/尾换行/空白。收据static-check.json。119不是原生/Trace测试；没有新真实原生调用、构建、性能或收益验收，未拿S01历史159项充抵返修。

本轮仅新增A05两份条件产物并追加本节，未编辑产品源码/RS2策略或验证器、作者/审查产物、公共契约/UML/知识/台账及冻结基线。RP29.E01/M01/W01/X01和RP30.R04仅限证据/反例/补证复用，不推出通用缓存、纹理复用、codec或网页内部动作。剩余为RG8/原作者复审F02/R01、A10与专项owner补真实事实与位置及正式原始合成输入→当前原生路径矩阵；不是已获准上线的实现。R14不恢复，无发布/改真实应用/打开报告，不自动开展下一任务。
