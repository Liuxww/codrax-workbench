# 设计补充与接口约定

> 当前执行范围修订（2026-10-18，用户明确指示）：只考虑丢帧与应用启动；操作响应慢暂停。R14不派发，相关objective／反馈范围／响应指标的实现与验收不作为其他任务前置；历史设计与产物保留。操作身份、帧归属和跨操作对比仍服务丢帧／启动，并未取消。依赖与状态以原ledger为准。


本页是对 [A00 I01–I07](../sprint-20261018/io-freeze.md) 和现有架构契约的增量设计。标为“已有”的来自工作树核对；标为“新增”的是本轮实施要求，尚未宣称产品已支持。G00 负责把必要增量合入权威契约及 UML；不另建台账，不修改 RS2 已冻结的函数和所有权。各实施任务再补实际函数／字段映射即可开发，无须重新制定业务含义。

当前五条主线以 [业务优先级与深度](priority-and-depth.md) 为准，仅服务丢帧、应用启动慢、操作响应慢。D12–D18 补充核心能力；D02 仅为下游 portfolio，不代表全部机会发现；D06 锁包仅为回归基线；D04 配置重构、D07–D10 均移出当前派发范围，保留设计不删除成果。

## D00 公共数据、身份与兼容

已有的主流程是：来源与请求冻结 → 原生整单元 → 保存结果／检查点 → 发布 → 报告只读。D12/D14 所需事实在正式分析阶段借用既有会话、索引和冻结预算有界取得；诊断、跨帧候选和方案由该阶段共用 C++ 计算后保存。禁止的是报告/发布阶段再读 Trace 或重新判根因，不是禁止分析阶段增加已设计的取证。

| 对象 | 权威与身份 | 本轮约定 |
| --- | --- | --- |
| 观测 | 现有 source/observation/physical execution、测量与解释修订 | 同一观测重放不增加人口；不同真实采集不能仅凭文件内容相同合并 |
| 来源 | source_id 及原来源身份约定 | 不强迫所有来源 sha256 改为内容散列；ObjectRef.checksum 则继续要求内容摘要 |
| 诊断 | 现有 finding 内主结论／假设／解释及各自定位引用 | 原始首条、次序、统计和范围保持；追加方案不产生新丢帧 |
| 方案 | 当前 proposal_id 算法含知识、source、observation、根因、配方及solution.digest | 不改现有ID算法；重读旧结果不按新知识重算 |
| 快照 | history_snapshots 的 selected_runs/revisions/identity/fingerprint | 每次比较及报告读同一快照；缺版本信息不能默认相等 |
| 执行 | request revision、attempt、预算及取消身份 | 重试不重分配语义单元和预算；只有当前授权执行可发布 |

新增可选字段缺失时，读端显示未记录／未知；数值0只表示确实测得0。新增语义用独立投影版本或新对象schema标识，不借结构重构改旧字段。单位为内部纳秒整数、接口定义明确的微秒或毫秒；报告转换单位但不重新计算影响。

跨进程传小描述与引用。新附加计算在当前有界数据上运行并服从 ControlView 取消；不复制整 Trace，不引入无上限额外查询。局部计算完成不自动意味着预算、驻留或存储释放。

## D01 建议、条件与实施结果

**已有入口**：`project_optimization_advice(findings, control, sources)`；已有 `repair-proposal/1`，保留字段和 ID。外部证据走 OptimizationEvidence → 已有专项 → SourceSnapshotVerifier；RS2专项返回ready不等于最终准入。

| 当前事实 | 方案输出 | 后续动作 |
| --- | --- | --- |
| 原生诊断准入失败／阶段角色／无支持机制 | 沿用原空方案与 audit reason | 不因有知识配方而制造诊断 |
| 诊断成立，具体方案前提尚缺 | candidate / conditions_required / research_level=1 | 列出缺什么、如何补，不称可直接实施 |
| 已有门禁全部满足 | proposed / ready_for_implementation / research_level=2 | 展示实际变换和证据，收益仍未验证 |
| 已生成或应用补丁 | 原方案不改；附加实施收据引用 | 分别展示生成、应用、检查结果 |
| 人工确认真实收益 | 独立业务验证引用 | 与候选、技术检查分开展示 |

本轮具体增量：逐配方记录“必需条件→实际字段→检查位置→拒绝理由→反例”，不用统一模糊approved字段代替。版本、线程生命周期、范围、原生见证、业务义务、实际修改位置及源码内容分别检查；可选资料缺失不终止主分析，取消仍中断。已知外部事实是采集方担保，不冒充工具独立证明设备运行状态。

验收 S-A：同一方案完整资料可proposed；删构建映射或改source/线程则不能晋升；主根因不变。S-B：相同输入重放proposal_id一致；知识或证据摘要变化产生新方案，旧结果保持。S-C：仅上游发射点不能成为实际修改位置。

## D02 批量机会：分组、影响、排序

**已有入口**：`optimization_portfolio(analysis, control)` 已真实调用。保留 `optimization-portfolio/1.groups` 的当前 recipe/root 分组、顺序及旧计数语义。新增 `opportunity_view` 可选对象，`schema=optimization-opportunity-view/1`，由同一 C++ 入口计算，Python和报告只保存／投影。旧groups不是新视图的第二套可演进规则，只保持已冻结输出兼容。

### 输入与当前有效集合

从当前 analysis 的普通 findings、window details、startup findings 取已有 proposals。成员最小引用为 `proposal_id/source_id/observation_id/finding_ref`，finding_ref为该结果内JSON Pointer，不是本机路径；持久化时由N02绑定所属result_ref。测量／解释修订可选，旧结果缺失时标 `revision_metadata_unavailable`，不伪造修订，也不因此丢弃有效成员。

先按proposal_id与内容摘要去重；相同ID不同正文是冲突。同一观测的不同根因／配方可并存，不属于修订冲突。上游已选择的有效修订照用；只有存在明确同口径修订且互斥、没有可用替代关系时输出revision_conflict，不能任选最后一条。缺观测身份的条目记入excluded reasons。成员增加不会改变机制组ID。

### 新视图字段

| 字段 | 类型／确定语义 |
| --- | --- |
| policy_revision | 固定 opportunity-grouping/1；改变分组／排序语义须新修订 |
| snapshot_identity | 当前冻结结果／历史输入的身份；缺少时标未记录，不伪造历史快照 |
| groups[] | 下述机制组与修改对象子组，按group_id稳定存储 |
| ordered_group_ids[] | 独立排序视图，不重排旧portfolio.groups |
| excluded[] | 输入引用和reason，展示未计入原因 |
| complete | 仅表示本次已选择输入消费完整，不表示覆盖全网或所有问题 |

机制组 `group_id=stable_identity(policy_revision, recipe_id, canonical_root_id)`，成员、次数和排序不参与ID。它表示同机制／配方，`shared_defect_proven=false`。不同知识版本分别保留成员适用范围，不能自动拼成一条可执行修改。

修改对象子组只接受已核验可改位置，首版以repository+commit作为组件版本坐标，component_id有则保留但不强造。key包含repository/commit/path/symbol、规范化code_changes摘要和location.sha256所指的已核验源码前像摘要；缺必要项则不建该子组。不同版本、位置或动作分开；同一修改位置也只表示可共同审阅的动作，不自动证明同一缺陷。不能用unknown作为跨应用共同修改点。

每组包含 `group_id/group_kind/recipe_id/root_cause_id/member_refs/change_groups/business_scopes/missing_dimensions/coverage/impact/ranking_basis`。member_refs使用已保存proposal与观测定位，不复制函数树。业务scope保留产品、版本、应用、用例及操作实际身份；名称仅展示。

### 计量规则

- `observation_count` 按(source_id, observation_id)去重；`source_count`按source去重。操作数量只有完整操作身份时提供，缺失单列。它们不回写原丢帧分母。
- 比例只有已有权威人口引用、同metric／selection／scope且覆盖完整时计算；否则ratio=null和reason。分母不从“有方案的观测”生成。
- 只有 `impact_basis.observed_contribution_ns` 标量时，保留成员摘要，`union_ns=null, status=intervals_unavailable`；不把最大值或相加值冒充并集。
- 有明确原生贡献区间时，按物理执行、source、clock domain、责任线程及生命周期、metric axis分区，对半开区间做并集。每桶输出union_ns及覆盖，不跨不同时间轴直接合并。CPU工作与等待/端到端延迟分别输出。
- 首版不生成跨桶“总可优化收益”；`estimated_gain_ns=null`。各组可重叠，组间影响也不可直接相加。

默认排序固定为：有ready方案优先 → 唯一观测数降序 → group_id字典序。`ranking_basis`明确这是处理顺序而非收益估计。按影响排序只在用户选定同计量桶、各组均有完整区间时启用，否则返回不可排序原因；不创建混合AI价值分数。

验收 O-A：一个proposal在三个入口重复出现，只留一个成员。O-B：同机制不同位置产生两个修改子组；上游参考不建修改子组。O-C：同桶[0,10)、[5,15)并集15；不同执行保留两桶，不合成15。O-D：只有标量时union未知。O-E：交换输入顺序，成员身份与排序不变。O-F：重复观测／修订冲突不扩大人口。

## D03 帧匹配与历史比较

匹配继续输出 `perfsage-vnext-frame-matching/1`，保持 baseline_jank / baseline_normal / unmatched，以及score、quality、reasons、match_basis、pair_difference、baseline引用。score不是准确率。`FrameMatchPlan` 借用事实，控制器按references测量，不能用缺失基线代填正常。

先核对字段从匹配到保存再到报告的丢失位置，再修算法真实缺口。跨操作不能强配；保留已有正式保序配对基数、插入短帧与歧义候选。equivalent_baseline_frame_keys是候选列表，不等于多条正式对应；改变配对基数须另行设计，不能借展示改算法。

历史复用 `freeze_history` 的 `native-history-input/1`，不新建HistoryStore同名空壳。Python读取选定已保存摘要并冻结revision；C++完成可比性涉及的数值计算、差值及机会变化。目标／基线比较和历史机制趋势是不同维度，输出分别标明。

新增附加 `history_comparison_detail` 逻辑字段：`snapshot_identity, selected_runs, selected_revisions, cohorts, measurements, opportunity_changes, limitations`；具体放入现有comparison结果，A04在实施设计映射实际字段，不能改变现有paired/cohort状态含义。cohort按硬件、刷新率、检测/单位、范围/采样、覆盖划分；缺关键条件标incomparable或partial，不默认兼容。产品版本允许不同，组件版本约束用于解释适用性而非强制所有性能比较同版本。

只有双侧明确实测且单位/范围可比才输出差值。基线零且目标非零：绝对差可用、比例null，reason=zero_baseline；未测量：绝对差也未知。机会变化区分观测变化、知识/策略变化、方案准备状态变化，不把新知识解释更多写成性能变差。

验收 H-A：无丢帧样本仍保留分母。H-B：恢复后新增历史任务不进入旧快照。H-C：知识变化而测量相同，输出解释变化非性能变化。H-D：原Trace已删除，摘要可读但新增因果证据不可得。M-A：同分歧义、插入短帧、未测基线分别保留原语义。

## D04 保存、报告与配置

保存附加对象沿 native result → checkpoint/run_store → publication → report；来源输入、内核和知识修订绑定现有请求身份。恢复使用冻结内容；不得读取当前源码填充旧方案。报告只展示上述状态、排序及未知，可从机会下钻proposal、diagnosis与观测。旧结果缺新视图显示未记录，不强制重新分析。

配置首版只收敛输入和解释，不改有效配置求值规则。沿 `configuration.load_configuration` 的默认→用户→显式覆盖，字典递归合并、数组替换；新任务沿 deterministic_configuration，旧任务恢复原快照。新增配置目录条目为 `key/type/default_source/consumer/semantic_or_deployment/visibility/validation_message`，key必须有实际读取位置。

UI只编辑被允许的业务字段；隐藏高级字段保留原值，不能用表单空值清除它们。部署限额不混入用户策略，workers保持已有部署权威。提交时展示脱敏有效值及来源，profile_revision与configuration仍冻结，不新增独立配置数据库。

验收 P-A：保存→修改本地知识→报告读回不变。P-B：旧报告无新字段正常显示；未知收益不显示0。C-A：高级字段隐藏后仍生效，数组覆盖不变。C-B：不同检测器阈值分别验证，旧任务不吃新默认值。

## D05 知识与源码研究

知识沿当前Recipe、mechanism baseline和applicability，不重建平行知识库。每个研究题绑定 `question_id, component/commit, existing_mechanism, missing_condition, required_facts, positive_example, negative_example, implementation_target`。读取固定源码正文和官方文档，来源字段沿现有repository/commit/blob/path/line_range/exact_excerpt。

研究结论有三种可交付：已有规则足够且提供调用证明；新增可观测机制或可执行条件并实现；缺事实且给出明确采集/接口要求。纯点位存在不证明因果，源码研究量不作为完成条件。

A10主绘制，A11主启动；与RS2交叉的列表／图片／IO只接既有策略接口。A17先把现有条目映射到实际消费者，再接新增条目。知识选择必须匹配组件、精确版本与采集语义；缺映射只能上游参考。条目更新产生新知识身份，不改旧分析结果。

验收 K-A：未知商业构建不能冒充公开版本匹配。K-B：相同固定知识重放一致。R-A：阶段执行存在但缺关键路径时不能输出确定改法；正反例均走真实C++接口。

## D06 能力演进

三条路径分开：公共核心能力由开发Agent改共享C++并统一构建；私有扩展沿 `implementation.prepare/verify` 且其SDK/loader未实现边界保留；应用补丁走D07。公共核心能力不依赖私有扩展SDK或应用补丁执行器。

现有锁handler包作为兼容回归基线，不再作为能力演进完成标准。D16 规定分析、匹配、跨帧策略和建议知识的显式制品/验证适配；未知handler仍先进入明确开发任务，实际实现与验证完成后才晋级，不能塞进锁包通过检查，也不能只转交任务便声称新能力已完成。

新增 `gap-delivery-link/1` 是离线关联产物，字段为 `gap_ref, research_question, source_evidence_refs, candidate_id?, implementation_target, disposition, reason, package_id?, evaluation_id?, delivery_ref?, unresolved_gaps[]`。disposition复用 needs_context / no_observable_rule / rejected_claims / implemented；implemented必须绑定实际实现和验证记录。复用现有store的不可变资产能力保存，具体表/目录映射在E01设计中确定，不另造在线规则库。

source_verified、research_complete、implementation_complete、evaluation passed、quality accepted、approved、activated独立投影。研究分片complete仍只表示既有研究完成，不改语义。`stage/evaluate`、`record_quality/approve/activate/freeze`沿现有顺序，审批绑定内容；技术通过不自填独立质量报告。

恢复固定commit、研究包及候选摘要；同输入重复关联幂等，失败重试保留旧attempt；换源码/制品/验收输入后旧evaluation失效。通道CAS及新任务冻结既有snapshot；在途任务继续原快照。首版不要求多handler运行时loader。

验收 E-A：研究到一半HEAD改变，恢复仍用原commit。E-B：来源核验通过但缺owner事实，仍needs_context。E-C：技术通过不能自动production批准。E-D：旧generation激活失败；回退到已批准包后旧任务仍读原快照。

## D07 应用补丁首版

新功能只实现一种有明确前后源码的机械变换。输入为既有ready方案引用及摘要、目标仓库/精确base_commit、相对路径和preimage hash、已核验修改位置、expected before/after、隔离样例工作区、操作者提供的check argv。上游参考或未核实位置返回ineligible/needs_source。

新增 `repair-execution-receipt/1`：`receipt_id, attempt_id, proposal_id, proposal_digest, base_commit, preimage_digests, patch_id, patch_digest, workspace_ref, apply_status, checks[], verification_status, log_refs, rollback_ref, business_validation_ref?`。patch身份绑定proposal摘要、基线和diff；状态为 needs_source / ineligible / generated / apply_failed / check_failed / checks_passed，取消另记cancelled。checks保留argv摘要、退出码、日志和实际产物，不从LLM文字读取可执行命令。

needs_source/ineligible等未生成补丁的分支，base_commit/preimage/patch/workspace/rollback等未取得字段可为null，checks=[]；generated及后续状态必须具备patch_id/patch_digest和已核验前像。相同生成输入patch_id稳定，每次应用/检查重试使用独立attempt_id并追加不可变receipt，保留旧失败；同attempt的传输重放返回原收据，不能把失败覆盖成通过。

补丁生成可独立于演进发布运行。A09可以引用收据，但不能把应用检查通过当公共能力包验收。源码只在独立样例工作区应用；失败保留diff和日志，前像不匹配拒绝，不修改用户实际应用工作树。回退在该隔离区核验后像后恢复限定文件，不递归清理宽泛目录。

checks_passed只表示技术检查通过，原方案status不改。真实收益由用户另附验证引用，报告展示状态而不自算收益。

验收 X-A：位置仅upstream_reference不产补丁。X-B：前像变化拒绝应用，原文件不动。X-C：构建失败保留补丁与日志。X-D：重复相同请求patch_id稳定，技术通过仍显示收益未验证。

## D08 业务观测与Trace关联

输入沿A00 I06 `codrax-business-observations/1`，不另改字段。首版JSON小批次，沿当前1MiB请求上限；超过明确拒绝并由客户端拆批，不静默截断。记录身份=batch_id+record_id，相同文本不同record_id不合并。

### 解析与候选范围

Python验证格式、授权与引用存在性，将合法引用解析为 `{job_id,dataset_id?,source_id?,observation_id?}`。source/observation短ID若对应多个可访问结果且没有job/dataset锚点，返回ambiguous_reference；不得全库任选。越权或不存在的引用返回统一不可用，不泄漏其他项目身份。

无显式引用的记录照常保存，关联为unlinked/missing_search_scope。首版只在显式job/dataset/source所限定的已发布结果中找候选，不全网扫描，也不从差评文本推断应用或场景。显式observation/source引用给direct_reference，但必须标明粒度，source命中不等于其中某个根因命中。

候选计算由C++完成，拟新增窄内部函数：`Value associate_business_observations(const Value& normalized_records, const Value& candidate_snapshot, const ControlView&)`。这是设计签名，A01通过正式计算边界接入，A12负责实现；Python不做时间交集、相似度或候选排序。输入为有界结构化记录和已授权候选摘要，不含整Trace、凭据或对话文本。

规则优先级：引用／context明确冲突→conflicting；合法精确引用且不冲突→direct_reference；job/dataset范围内application_id加scenario或用例/操作身份均匹配、其余双方已知维度不冲突→scenario_candidate；否则unlinked。缺必要维度保持missing。文本不参与首版算法，无相似度分数或伪概率。

trace_ns只在同source内比较；unix_us与trace_ns没有可信映射则clock_mapping_missing，不按上传时间转换。直接身份关联不要求有时间，但缺时钟映射时不声明时间吻合。场景候选双方给出时间且不可换算时保留候选并标time_unverified；有可比时间且明确不交则排除。半开相邻区间不相交。

### 输出与保存

新增 `business-association-result/1`：`batch_id, revision, input_digest, candidate_snapshot_refs, algorithm_revision, records[], coverage, complete, causal_claim=false`；每行 `record_id, status, method, links[], basis_refs, missing, conflicts, coverage, complete`，link包含规范复合引用、relation_level、matched_dimensions、time_status及causal_claim=false。status为linked/candidate/conflicting/unlinked；method为direct_reference/scenario_candidate或null。links按方法及复合ID稳定排序。

固定快照内按复合ID枚举候选，首版内部上限为每批10000候选、候选摘要8MiB、100000次记录/候选比较，每记录最多100条link；不是新增用户配置。coverage含examined_candidates、comparisons、candidate_limit、comparison_limit、total_candidates（未知为null）、exhausted、links_truncated。到达上限即停止并complete=false；未穷尽写missing=candidate_scope_not_exhausted，扫描内无命中可为unlinked但不能解释为完整范围无关联。确定性遍历及固定快照使同请求重试获得相同覆盖；取消/异常与正常有界截断分别表达。不同业务记录的覆盖分别保留，不能用批级完整替代逐条完整。

保存分为不可变导入批次、逐条校验记录、追加关联修订；复用workbench存储与资产设施，新增必要表由B01明确DDL和索引后通过既有迁移机制建立。唯一键 `(project,actor,import_key)`；同内容返回原批次，不同内容409。导入格式错误整批拒绝；格式正确但单条业务引用不可用作为逐条状态保存。

新增设计端点（由A13接入，尚非现有API）：`POST /projects/{project}/business-observations` 导入；`GET /business-observations/{batch_id}` 读批次；`POST /business-observations/{batch_id}/associations` 带request_key和expected_revision建立修订；`GET /business-observations/{batch_id}/associations/{revision}` 读固定结果。均挂现有API_PREFIX、会话、CSRF/Origin与授权。首版计算有界同步，提交前短事务复核授权与expected_revision；需要长作业时另行复用任务执行契约，不在HTTP内无界运行。

关联request_key作用域为(project,actor,batch_id)。client_request_digest只绑定客户显式请求（含expected_revision），evaluation_digest另绑定批次输入、算法及服务端首次冻结候选；不能用重试时最新候选改变客户幂等摘要。先校验授权并查幂等记录：同key同客户请求返回原快照/结果，不再选择新候选或要求旧revision仍为最新；同key不同客户请求409。首次revision从0开始，成功CAS追加为1；之后按前值递增，竞争者失败不覆盖旧记录。计算失败保留重试记录，同key重试仍用原冻结候选。提交线性化点为最终短事务；若提交前收到并确认取消标志则拒绝提交，提交后断线不撤销成功。当前没有新增取消API，不能承诺浏览器断开必然取消；客户端用同key查询/重放取得实际结果。

原业务metric保留单位及sample_count；没有定义分母就不算故障率，不跨记录相加人口。源删除不删已保存关联，显示evidence_unavailable且不提供失效下载。真实业务数据由用户适配。

验收 B-A：重复同key幂等，不同内容409。B-B：同文本两个record_id保留两条。B-C：同场景只candidate，直接引用也causal_claim=false。B-D：歧义短ID不任选、跨项目不能读取。B-E：跨source trace_ns不可直接比；[0,10)与[10,20)不交。B-F：缺分母无比率，源过期只影响证据可取性。

## D09 外部入口

已有工作台提交／查询／动作／artifact接口直接复用。实际认证为会话cookie和mutation的CSRF/Origin，不能假设已有Bearer API Key。薄客户端封装登录态注入、request_key重试、状态轮询、已发布artifact获取；不得自行读服务文件路径。

MCP/机器人先选择一种本地薄适配，函数是submit_analysis、get_analysis_status、list_report_artifacts、download_report，委托既有HTTP客户端。不必两种平台同时接入。公司平台凭据缺失时，交本地端到端调用与平台字段映射即可；不增加第二套用户/任务/状态库。

验收 T-A：提交重试只一个job。T-B：cancel accepted不显示进程已停止。T-C：partial/failed保持原状态，不展示未发布报告。T-D：越权artifact不可下载，凭据不出现在报告或日志。

## D10 双worker与任务权威（暂缓，不派发）

用户已明确分布式计算先不做。下述设计只作将来恢复时的参考，Z01–Z03 和 A14 不属于当前活动范围，也不是其他任务的前置。当前继续使用现有本地 jobs 权威和单机并发，不新增 execution_binding 后端切换。恢复本节需另有明确任务。

已有runtime WorkUnit/ObjectRef/lease/StopReceipt及result-assembly复用。首版选择 jobs/job_authority 为唯一用户任务权威，runtime为该任务attempt下的工作单元执行层。新增冻结execution_binding至少含 `job_id, attempt, control_revision, request_digest, backend, runtime_task_id`；local/runtime二选一，旧attempt不能切换后端。

| 动作 | 权威／事务要求 |
| --- | --- |
| 提交与启动 | 现有jobs及intents；绑定backend后只有选中的执行器消费 |
| claim/renew/commit | runtime单元租约；同提交门复核父attempt/control_revision、取消和授权 |
| 取消 | jobs先登记取消意图，再通知runtime；不能只改变UI状态 |
| 停止与释放 | 沿StopReceipt区分计算停止、内存释放、存储释放 |
| 汇总 | 原case receipts按冻结顺序交现有原生reduce，不相加分报告 |
| 发布 | 仅原publish_job核对当前绑定并提交artifact/jobs/attempts；runtime completed不等于用户成功 |

首版元数据使用同一可事务存储的现有适配；Z01必须列出实际函数及事务共享方式，不能假定工作台SQLite与runtime PostgreSQL跨库原子。若现有repo不能共用事务，先实现窄事务适配，再接控制台；独立双worker演练可以先完成。分布式数据库迁移不是默认前置。

恢复继续沿原job权威：仅登记resume意图时不预先增加attempt，实际begin_attempt时才创建新的execution_binding/runtime_task。已终态或取消的runtime task不能重开；相同attempt的start重放只复用原绑定。新attempt可按原校验复用已提交检查点，但旧runtime_task/lease/fence不能跨绑定提交、释放新额度或发布新结果。

幂等unit_id、fence_epoch和冻结预算沿原契约。baseline-only、多单元在线模型等现有不支持计划继续明确拒绝，不能为演示漏基线。跨节点只传引用，节点本地物化，保持source/操作/人口。

验收 Z-A：两个worker争同单元仅一份有效提交。Z-B：旧epoch、父取消或旧attempt拒绝迟到提交。Z-C：子进程仍活不能释放计算／内存。Z-D：汇总无报告不能用户成功；重复发布不重复资产。同机双worker与真正跨机联调分别记录。

## D11 设计就绪与变更

G00核准的是本页语义和映射，消费方需在自己的handoff确认能消费，不要求用户逐条审设计。模块只缺局部函数名或存储位置时由负责人选定并记录，不能把例行实现选择变成阻塞；缺影响业务含义的字段则提交具体变更单。

每份变更单包含 producer/consumers、旧新字段、单位与身份、缺失/冲突、顺序、版本、恢复与性能影响、输入输出例。A00合入权威契约和UML后该分支实施；现有可并行部分继续推进。无时间门禁，只以依赖产物和实际检查结果决定下一步。

## D12 问题分析覆盖与紧凑工作证据

所有机制研究绑定 analysis_objective：frame_jank / startup_delay / interaction_latency。响应慢沿操作触发→请求/任务→结果就绪→可见反馈的真实身份链；业务完成、内容提交与实际呈现分别记录。无反馈端点只能报告已观测区间或下界，不能拿最后一条日志、函数返回或窗口结束伪造用户感知延迟。跨Trace/日志需可信实例和时钟映射，缺少时不物理拼链；新增响应范围和结果为显式业务增量，不改原丢帧/启动指标。

生产接入设计增量：保留现有task_kind=trace，增加可选analysis_objective=interaction_latency与response_scope_refs（现有已授权operation/observation范围引用）；缺省沿旧trace语义，不引入新调度器或自动猜起止点。R14定义/实现范围核验和interaction-latency/1附加结果，C12接准入及助手动作，N02接正式native请求/保存，P01接表单/对话选项/报告，I01/Q01验整个提交到发布链。当前TASK_KINDS仍只有trace/fence-gap/startup，不能将本设计说成现成功能。U02只需先验已有入口与响应共同事实接口，不能以尚未完成的R14作为自身验收前提。

U01 对现有生产结论族及普通帧/窗口/启动入口逐项登记：支持的平台和输入、根因/追加解释、实际查询与调用点、所需身份/状态/范围、反例、未观测边及实现缺口。优先级由业务影响证据、现有可观测性、跨入口复用确定；无真实频次时明确未知，不伪造排序。覆盖表必须含实际已支持项，不能只列准备新增项。

新增 `analysis-depth-summary/1` 附加产物包含冻结 population_ref、各 scope 的既有诊断引用、responsibility_path_refs、supported/partial/unexplained 状态、missing_facts、missing_relations、unsupported_rules、budget_limited 和 conflicting_evidence。状态是调查完整度，不改原首根因或 supported 的既有含义。数量按固定观测去重，未知不得算已解决。

跨帧计算的内部 `WorkEvidenceView` 是紧凑只读列/引用，不是逐事件 JSON。至少保留 source/physical_execution/clock、operation/observation、work_instance、work_kind、对象生命周期与内容代次、任务/队列/Buffer 身份、真实目标/消费者、度量轴和半开区间、关系证据、版本与覆盖。缺身份记 unknown，名称不是身份，未观测不是不存在。落盘只存必要摘要、关系和 EvidenceRef，不复制 Trace/函数树。

U02 将已有等待图、调用关系、调度和资源事实接成上述共同证据；新增局部事实计算落 C++。定向补证使用宿主登记的窄 query/action ID 和既有范围/预算，未知动作只产待办，不能执行模型 SQL 或自由命令。同一请求按冻结稳定次序准入，取消/预算到达形成 partial，不扩大原始主调查范围或改变旧统计。若新业务确需新增取证范围/预算，由 G00 单列业务契约修订，不能伪装结构重构。

验收 U-A：普通/窗口/启动共享机制和身份，首结论不变。U-B：完整链、缺边、错生命周期、时间相邻无依赖、非关键路径均有例子。U-C：预算/取消产生未完成原因，重复执行不扩大人口。U-D：新增证据在原生正式路径生成，发布读回不查询 Trace。

## D13 匹配驱动的双侧对比

M01/M02 不限字段修复，必须覆盖事件锚点、操作边界、行为序列、插入/缺失帧、歧义、同操作多 Trace 和正常基线。正式配对基数/保序约定不变；跨 Trace 是同质业务对应，不制造跨采集物理时间轴。阈值和已有特征版本有意变化须单列业务修订与独立对照，不把提高匹配数当提高准确率。

M03 在已有双侧测量及差异入口输出固定比较引用、两侧 scope/measurement revision、可比维度、匹配方法/歧义、双侧测量可用性及差异。工作分解分别呈现次数、实测工作量、单位成本、Running/Runnable/等待组成；单位成本只有相同工作种类、有效计数和负载可比时提供，不能以父函数墙钟代替 CPU 成本。增加计数与单次变慢分开，不构造无法观测的乘法归因。完整分布存在才算长尾分位数，不对各批 P95 再平均。

性能测量差、机制解释差、代码版本差是三个证据层。代码 diff 或新知识解释更多不能单独证明性能退化原因。H02 的基础性能/历史比较不等待 O03；跨帧机会变化由 O05 后续追加独立修订，不回改旧快照。

验收 M-B：同操作包含正常/异常帧，任意完成顺序匹配/测量不变；错误操作不强配。M-C：目标已无异常但基线有异常，仍能显示改善；缺基线不填零。M-D：同工作次数增加与单位成本增加分别可见；不可比负载不判原因。M-E：歧义拒绝与匹配覆盖均有统计，score 不称准确率。

## D14 真正的跨帧机会发现

新增 `cross-frame-opportunities/1`，在原生分析/归并阶段消费 D12 WorkEvidenceView、正常与异常观测的冻结基础人口、可选 M03/H02 对照；不依赖已有 proposal。计算后 S03 生成合格方案，D02 再汇总。不得形成“先有方案才能发现机会”的循环。

每个候选含 candidate_id、detector_revision、pattern_id、population_ref、scope/member/work_refs、relation_evidence、preconditions、counterevidence、missing、coverage、impact_basis、comparison_ref、status。ID 绑定固定快照、规则和规范成员身份；一个候选可有多个后续方案，proposal_id 算法保持现状。跨帧机会候选不是自动确认的根因或可实施动作；不强造虚构单帧 finding。需要新正式业务诊断时走已有共用机制准入并单列业务变化。

O04 首批实现三类不同事实结构，不是三条文案：

1. **同有效输入重复工作**：按工作种类、对象生命周期、内容/状态代次和真实目标比较重复执行。缺有效输入身份时只列待查；同名不同输入不合并。输出可复用性要另查副作用、失效和消费者，不能直接建议缓存。
2. **前驱积压传递**：按同 queue/task/buffer 的入队/就绪/执行/消费/归还和显式依赖连边，说明前序工作如何影响后帧。没有关系证据的时间相邻不连边；多受害帧保留多引用，责任区间去重，正常短突发和持续积压分开。
3. **跨操作遗留/过期工作**：按同执行的操作/请求/目标代次与取消/订阅/消费者事实找旧任务。缺业务必要性只能候选；必要清理或仍有消费者不得判可删除。不把不同采集串成物理链。

三类均使用现有共享查询/机制和 RS2 已交证据，不重写资源专项。新增证据未接通的类别必须记缺实现/缺采集，不能用其他类别通过替代。

O05 做同质正常对照和跨版本工作结构核对，检查模式在正常帧是否同样存在、负载/冷热状态是否一致。对照可以反驳“异常特有”主张，但缺基线不抹除直接证据支持的重复/依赖关系。给出 supported_pattern/needs_evidence/refuted 的候选状态及逐条件依据，不给无校准置信概率。历史机会变化需要双方相同策略和事实能力；否则标 interpretation_changed/not_comparable。

计算范围、候选容量及字节上限使用冻结现有额度；若现有预算没有对应维度，由 U01/G00 明确内部上限及摘要，再接实现，不添多组用户配置。截断保留 examined/eligible/unknown/omitted 和 complete=false；不隐瞒没扫描的正常帧。输入和完成顺序变化结果稳定。

验收 O-G：无任何单帧 proposal 也检出跨帧候选。O-H：同名不同资源/变更代次/必要动画/清理不误判可删。O-I：同根因但无物理依赖不连边，多后帧共用前驱不重复算影响。O-J：正常样本反例可否定候选，缺对照仅限制比较主张。O-K：三类各有正例、反例、缺事实、取消/预算和真实原生调用，不以固定 JSON 代替取证。

## D15 从机会生成可实施动作

S03 把 D14 候选通过已有建议组合点接入，共用证据、源码和版本核验。复用 repair-proposal/1 与最终 ready 门禁；新增 opportunity_refs/work_refs/comparison_refs 和多观测 scope_refs 为附加关联，原 proposal_id 不随意改。来源不足不能虚构 diagnosis_id，新增多范围准入须由 G00 明确到既有对象/接口的兼容映射后实现。

每条候选方案需形成“必要工作/可消除工作 → 本次实际机制 → 动作 → 正确性条件”。重复工作分别核对缓存/批处理/增量更新的有效期和副作用；积压核对减少工作、缩短持有或合法重排，不能默认加 Buffer；过期任务核对可取消阶段、消费者和必要收尾。方案须绑定实际可控版本/位置和前后行为，或明确配置/资源动作；未知只能给定向补证计划。

S04 输出附加 `optimization-action-plan/1`：plan_id、candidate/proposal_refs、mutually_exclusive、requires、overlapping_work_refs、verification_plan、rollback_plan、limitations。冲突基于实际修改位置/前像、动作目标与被消除工作；同机制不自动冲突。缺依据则 compatible_unknown，不把多方案收益相加。方案选择依据可实施性、同口径实测覆盖和风险明确展示，不制造综合 AI 收益分。

verification_plan 至少含固定操作/负载/版本、正确性不变量、可观测性能指标、需控制变量、正反例、停止条件和回退；实际检查命令由维护者提供可信 argv，不执行模型文本。当前交付是方案和验证设计，不自动修改应用、建 PR 或上线；X 支线不是方案生成前置。

验收 S-D：有现象无身份/源码映射不能 ready。S-E：跨帧重复工作可形成一个实际变换覆盖多个成员，无方案的候选仍保留缺口。S-F：两个动作移除同一段工作不能双计收益；互斥动作可审阅但不当成同时实施。S-G：每种已支持机会都有可实施/被反驳/缺条件路径；上游参考不是实际修改位置，收益验证状态独立。

## D16 知识生产与多类别演进

前置知识生产使用 [并发研究派发清单](research-parallel-checklist.md)：按固定源码/机制链专题拆分研究 Agent，独立审查、去重并产生可实施提案，不让一两个固定角色串行检索全部知识。研究 Agent 只拥有自己的产物，不同时修改共享内核；通过的提案交现有实现 owner。公开直接迭代不强制走内部模型导入工具。

每份提案最小材料：proposal_key/question_id、源码 repository/commit/blob/path/lines 及发射/控制流语义、当前实现差距、required_facts/observable_edges、机制和动作条件、反例、适用版本、C++/Python边界、成本/预算、测试正反例、未观测边及重复候选引用。每条事实区分源码已核、Trace 已观测、推断、未知；源文一致不等于因果成立。研究包与私有数据/凭据隔离。

E01 根据未解问题、反证、缺方案和评测退化产生稳定 gap，引导定向研究；去重键包含机制、缺失条件、版本域和事实能力，不能只按自然语言相似。源码未变化且问题未变化不重复全量研究，新增版本/反例只重开受影响专题。研究量不代表完成质量。

E04 保留既有 stage/evaluate/quality/approve/activate/freeze，增加宿主明确登记的四类制品/验证适配：分析规则、匹配策略（含现有确定性算法，不要求训练新模型）、跨帧发现策略、建议条件/知识。每类绑定实际源码/内核/知识/特征/输入输出/配对或计量契约和消费者。新 C++ 能力由新核心制品交付，不做运行时任意插件 loader；声明类别不等于已经支持。候选不能提供可自动执行的命令或修改验收库。

E05 在开发样本外的固定只读实例上比较旧新制品：结论正确性、错误晋升、匹配与拒绝、跨帧漏检/误报、可实施建议、未知/覆盖、运行成本；缺标签只能记录无法判定，不能生成质量通过。开发与独立样本身份、门槛和摘要先固定。至少验证已有锁基线、实际匹配策略、一个非锁跨帧机制和独立知识/条件变更；每类都能拒绝缺消费者或缺原生实现的假制品。

失败形成具体反例和 gap，不只是状态 failed。有意业务变化与不变量回归分别列出，旧冻结基线不能重生成。任何源码/内核/知识/语料/门槛摘要变化使旧评估失效。工程隔离演练使用 test-only 批准，真实生产激活仍须正式授权；不因有自动评测即自动发布。

验收 E-E：非锁能力有实际生产调用、制品及独立正反例，不冒充锁包。E-F：四类登记/验证/拒绝路径分别成立，匹配策略不要求先训练模型。E-G：回放发现误报进入缺口；改摘要旧批准失效。E-H：新任务用新快照，旧任务不变，回退保留历史；真实收益与生产审批不由合成测试代替。

## D17 单机分析效率与内存

当前主路径以 native_execution → src/perfsage/native_unit.py → native/analysis_unit.cpp → unit_sources/unit_investigation/unit_population 为准；analysis_session.cpp 的 migration_validation_only 不作为生产吞吐基准。已有checkpoint、fact恢复、事件过滤、USS准入和完成补位继续复用，不重复开发。

V01 修正真实阶段及测量：workbench_benchmark 旧parse阶段计数/RSS与当前native_unit/USS有口径差异。冷解析、事实缓存恢复、checkpoint恢复、整结果复用分别测；来源准备、解析/恢复、索引、匹配、调查、归并、保存分别归属实际计时。进程树USS必须有采样完整性；未测不是0，不能将共享内存重复计费，也不能把所有平台都宣称精确USS。记录构建/数据/配置/缓存及重复测量，不只取最快一次。

随后按实际剖析修复四个已有代码切口：

- V02：unit_investigation 的 SourceQueryGeneration 全量scheduler打包/StateAxes/IO索引初始化，量化并减少多副本和非必要提前建立；保留索引身份、查询完整性和取消时不发布半初始化句柄。
- V03：case_scheduler 授予execution_slots但原生load_sources逐源执行的容量兑现；先测实际利用，再在租用额度内并行独立准备或归还不使用的许可。source顺序、失败优先级、业务比较范围、预算决策顺序保持；不通过拆散用例/两侧提速，不提高内存限额。
- V04：fact_store::Store::save 写完再checksum_prefix全文件读取的重复IO，改写入时计算同一checksum；v4字节格式/footer/generation/原子提交不变，读端完整性校验不削弱。
- V05：unit_population::reduce_receipts 对outcome/resolved/receipt/analysis/seen全文/business_analyses的多副本驻留，按原顺序消费、减少复制或借用已有外存引用；保留冲突/坏收据的判定与完整输出，不把最终结果大小下限宣称成常量内存。

以上是已发现的候选切口，不是已实测收益。每项需要同构建前后输出等价、真实原生路径、取消/错误/恢复检查和局部成本对照；整体收益由组合实跑给出。4000份≤8小时沿已有performance-profile，硬件/输入未冻结时只报告实际样例，不声称规模目标通过。真实数据验证仍由用户同步进行。

## D18 研究复用与控制台操作助手

当前是 assistant/plan 或 assistant/stream 产生受限动作，web/app.js 前端调用业务API；不是已存在后端工具循环。performance_knowledge 使用TOPICS与bundled knowledge，尚未统一查询研究候选/实现/发布。当前auth是共享已登录工作区，不是角色RBAC；本任务不得恢复已退役角色系统。演进release_approvers/quality_reviewers单独检查，控制台登录不能授予发布权。

C10 从app.py路由、web/app.js交互和assistant_actions三方生成完整capability map：实际动作/参数/范围/状态/授权/确认/幂等/结果引用。包括数据准备与删除、分析选择与预约、任务查询/取消/恢复/重跑/有理由停止、报告/证据/统计/归档、项目/账户现有操作、对话和附件、现有监控读取。安全表单可承接文件选择/密码等，秘密不进模型；部署shell、任意SQL/HTTP、后台配置及研究批准不因“完全控制”隐含开放。

C11 使用服务端登记的只读知识源：已发布/适用知识、版本化研究产物、实现交接和研究状态。复用EvolutionStore readonly及现有知识接口；candidate_summaries无分页不能直接全库灌模型，应提供有界页/摘要。输入只允许查询/资产ID/明确过滤，不能模型指定主机路径。输出绑定来源、commit/知识与内核摘要、状态、适用性、缺口；研究中/源码核验/已实现/开发验证/独立验收/批准/激活/对本构建适用分别保留。旧任务解释读旧快照。资料内命令仅为文本，不授予执行权限；内部来源继承授权域，不自动送外部模型。

C12 让按钮与对话共用窄业务服务，服务器决定auto/review而非模型。引入轻量操作计划/确认/收据，绑定actor、会话、动作、规范参数摘要、目标身份/修订、有效期及request_key。执行前复核登录/对象状态；参数或目标变化确认失效。已有jobs/version-import等幂等复用；目录导入/创建项目等未幂等动作补同key重放与不同内容冲突，不能自动重试出重复副作用。取消/删除/运维停止等依服务端策略确认，秘密仍走安全表单。实际业务状态只来自原任务/资产权威。

C13 在同一操作计划下记录有限步骤和job/dataset/artifact引用：准备两侧数据→等待就绪→提交分析→等待发布→给报告。步骤可恢复、有明确失败/用户修改/待确认状态，不建立第二套分析调度器。不依赖浏览器内存维持真实执行；普通等待轮询不反复调用LLM。停止聊天回复与取消分析分别处理，不能混用。报告仅返回已发布artifact，cancel accepted不等于进程停止。前端由呈证接入统一进度/确认/知识来源视图，不复制一套执行逻辑。

验收 C-A：每项当前控制台业务能力有真实调用或安全表单交接，按钮/对话同行为。C-B：未发布研究不能说成在线能力，引用只读且抗指令注入。C-C：改参数/目标、退出登录、禁用账号后旧确认不执行；断线重放不重复。C-D：刷新恢复不重新提交，步骤失败不说成功，停止生成不误取消任务。C-E：演进审批权限与普通控制台权限不混同，敏感信息不入模型/日志。G02/Q01独立生成上述正反例，不能只测三条常见命令。
