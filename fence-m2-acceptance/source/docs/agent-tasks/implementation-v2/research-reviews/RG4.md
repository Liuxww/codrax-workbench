# RG4 独立审查：匹配与数据对比

## 第一阶段：独立判断（冻结后不重写）

2026-10-18。此节形成时未读取 RP13–RP16 作者提案；先读 AGENTS、架构 contracts、V2 README、priority-and-depth、研究统一合同和 RG4 问题，以及下列正式实现。研究准入、代码实施、原生验证、发布批准和真实收益分别记录。

1. 操作身份必须包含应用、用例、执行及操作坐标；side 是人口标签，source 是采集定位，两者不应强行成为跨版本业务操作身份。`native/unit_operations.cpp::operation_identity/build_operation_inventory` 已将完整坐标下 provider operation_id 排除，逐源归一化同目录操作。不能因同名、目录接近或时间相邻跨执行强配。
2. `src/perfsage/trace_clock.py::source_clock_alignment` 明确实现 `filename-first-event/2`：文件名 @ 前北京时间与首个事件锚定的合同是已有业务约定，不可仅凭公开时间精度推翻；显式同步点与 capture_start 分支保留各自不确定度。`unit_operations.cpp::normalized_bound_ns` 处理 Unix 微秒和时钟偏移，区间需完整容纳应用帧，跨界/无锚点/等优候选分别保留。研究需区分实际合同与待新增外部测量保证。
3. 正式帧匹配合同是单调、无交叉、无重复占用的对应，不允许因传统 DTW 支持多对一而改基数。`native/sequence_matching.cpp::perfsage_ordered_pairs` 对角步同时消耗左右各一个；平分保留既有 left/up/diagonal 次序。候选评分只排序，不是标注准确率；长帧或丢帧只是辅助先验，不能授权匹配。
4. `native/unit_frame_matching.cpp::match_frames` 按完整操作人口或既有显式双 Trace 隔离路径准备双方帧，正常基线也是候选；业务坐标存在时不得泛化无 scope 配对。目标丢帧找不到可信基线保持 unmatched，不改为 baseline_normal。不同采集物理帧身份不能合并成一帧。
5. `native/unit_operations.cpp::build_operation_inventory` 保存正常/异常/未测量及归属失败原因；重点问题 focus 与帧全集应分开。总体人口/源覆盖证明与已调查 findings 数量不能互代，缺失不等于正常或零。
6. `native/unit_comparison.cpp::complete_measurement/compare_functions/complete_frame_comparisons` 仅在双侧完整覆盖时形成状态/函数增量。调用次数、Running、独占 Running、wall 各自有定义，父子重叠不能相加；CPU 执行增多、排队及阻塞应分列。跨版本差值不证明代码变更因果；测量变化、知识变化、源码变化分开。
7. 历史比较只读冻结摘要；已有 `historical_population` 明确指标记录分母与完整帧人口分列，缺硬件、刷新率、采集或覆盖坐标不能因为 null==null 组成可比 cohort。该函数存在不等于全局挂钩已接线。原首根因与统计不得被新比较解释覆盖。

第一阶段生产源码和合同 SHA 及冻结正文 SHA 保存于本组诊断目录 `outputs/sprint-20261018-rg4/auto-review/phase1.json`。后续滚动裁决只追加，不重写此节。


## 第二阶段：滚动复核（修订 1）

RP15 在首阶段冻结后由用户手动产物到齐，本组直接复用，未重做首轮研究。现已复核 RP13–RP16 全部 33 项；18 accepted、11 revise、4 needs_evidence。accepted 仅在逐项限域内准入。

第一阶段函数名中的泛称 match_frames / compare_functions，实际对应 plan_frame_matches / function_differences；这是符号定位澄清，不改变冻结判断。

核证 79 个本地来源条目、104 组正文证据，全部可读，显式 excerpt 均存在于当前正文。作者旧 SHA 原样保存；unit_sources 的 RS2 身份缓存及 unit_comparison/unit_population 的 A01 全局历史挂钩为已授权在途变化，逐函数核对当前正文，未将 HEAD 充作未提交版本证明。作者测试只作线索，未当本审查独立原生验收。

官方[FrameTimeline 文档](https://perfetto.dev/docs/data-sources/frametimeline)已独立读取，只用于区分帧工作与实际呈现/输入延迟，不证明设备构建兼容。

### RP13

#### RP13.F01 — accepted

操作锚点与时钟拒绝规则已成立，不需要新增跨采集绝对时间匹配

- Owner：A03；登记：A17。
- 限域准入：仅登记已实现的来源内操作容纳、同步点相交拒绝和操作人口对应；复用现有计算。
- 独立判断：操作/执行坐标及半开区间和冲突同步点拒绝均在正式 C++ 正文成立；相对特征与原始绝对时间不同，不能笼统声称完全不用时钟。
- 不准入：不证明任意多片段同 boot、不批准新增绝对轴，也不把源码存在当真实采集已发生。
- 真实生产/消费：native/unit_operations.cpp::operation_identity,normalized_bound_ns,build_operation_inventory; native/unit_clock.cpp::source_clock_alignment; native/unit_frame_matching.cpp::plan_frame_matches
- 下一步与缺口：A17按已有能力登记；A03复用，原生边界反例由既有验证或后续独立测试证明，不重写规则。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

#### RP13.F02 — accepted

缺失 uncertainty_ns 必须按未知处理，不能当作精确

- Owner：A03/A07；登记：A17。
- 限域准入：仅修正实际报告 operation_origins 对缺失 uncertainty_ns 的精确性误认，使其与当前 C++ 一致。
- 独立判断：operation_report.py:99-108 实际导入 operation_origins；Python missing 默认0，C++ missing 默认-1，差异可直接核证。所有原生 aligned 生产分支本身都有 uncertainty，因此这是保存/兼容显示风险，不是当前所有帧未匹配的根因。
- 不准入：不扩展无人消费的 operation_populations，不恢复 Python 求解；不以测试旧预期为由修改冻结输出。
- 真实生产/消费：src/perfsage/vnext/operation_report.py::previews -> frame_comparison_scope.py::operation_origins; native/unit_frame_matching.cpp::plan_frame_matches
- 下一步与缺口：A03/A07按报告落点接 explicit non-bool integer zero 验证，并补 missing/None/bool/negative 与 explicit0；跨报告合同变更交A00，不擅称无需版本。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

#### RP13.F03 — revise

导出时钟证据类与映射覆盖收据，区分锚点错误和帧不在操作内

- Owner：A03/A01；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：origin分类和每源 mapped-window 覆盖诊断有用；但 consumable_as_absolute=false 与 filename-first-event/2 已授权匹配分支混在同一“只追加”提案，字段会诱导消费者改变判定。窗口不重叠也不能确诊锚点错误。
- 不准入：不得借诊断字段撤销文件名约定、改变 uncertainty 或给合法目录级跨Trace窗口报故障。
- 真实生产/消费：native/unit_clock.cpp::source_clock_alignment -> native/unit_operations.cpp::build_operation_inventory alignment receipts
- 下一步与缺口：拆成 origin/evidence_class 与 range_relation 的纯审计，保留现有匹配；明确not_observed不等于clock_error，绝对轴策略另交F04。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

#### RP13.F04 — needs_evidence

多来源片段是否可使用绝对轴必须由证据类决定，而不是由 uncertainty 恰为 0 决定

- Owner：A03/A00；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：同侧多来源的零不确定度门确实控制共同轴；但把非sync来源退到raw内核轴不能保证同boot，作者自身反例已说明会对跨boot产生回归。没有boot身份消费者和授权替代策略。
- 不准入：不批准改变filename-first-event/2、默认raw同boot或逐片段归零，不把更多配对当准确率。
- 真实生产/消费：native/unit_frame_matching.cpp::plan_frame_matches populate/origins; src/perfsage/vnext/frame_comparison_scope.py::operation_origins
- 下一步与缺口：A03提供同boot/跨boot/mixed三类可观测身份和反例，A00核准业务策略/版本后实现；先沿现有约定。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

#### RP13.F05 — accepted

操作实例键与同身份多区间拒绝：先把区间作为实例身份暴露出来

- Owner：A03/A01；登记：A17。
- 限域准入：仅暴露单源同业务身份多区间的实例/碰撞审计，保留原业务身份、去重和匹配结果。
- 独立判断：records[{source_index,identity}]=&record 确实最后覆盖；operation inventory 又可保留不同区间。完整catalog通常已生成不同ordinal，风险主要在显式local_scopes/兼容观测，需准确限定。
- 不准入：不自动拆业务执行、不拒绝全部同名操作、不把跨source同操作当碰撞；F05b改变origin/准入尚未放行。
- 真实生产/消费：native/unit_operations.cpp::build_operation_inventory -> native/unit_frame_matching.cpp::plan_frame_matches records/origins
- 下一步与缺口：A03实现只读 multi_interval_identities/实例引用；公共OperationRecord字段由A01合入。正反例：同源异区间、重复同区间、跨源同操作；后续准入变更另审。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

#### RP13.F06 — accepted

time_domain 的声明与量级推断必须在收据中可区分

- Owner：A03/A02；登记：A17。
- 限域准入：time_domain声明/量级推断 provenance 收据，原转换和准入保持。
- 独立判断：native normalized_bound_ns 有量级推断；正式 local_tools._scope_rows 会先补写 time_domain，原生仅看最终字段不能还原“用户声明”。必须由该输入生产方保存 provenance 再投影。
- 不准入：不把量级推断改为硬拒绝；不把原生见到time_domain就声称调用方显式声明。
- 真实生产/消费：src/perfsage/vnext/local_tools.py::_scope_rows -> native/unit_operations.cpp::normalized_bound_ns/build_operation_inventory
- 下一步与缺口：A02保留 declared/inferred 来源，A03输出逐source收据；先对齐可选输入字段与保存/恢复，再实现，缺旧provenance为not_recorded。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

#### RP13.F07 — revise

点击锚点只有采集内序号，frame_gap 已算但未用：先报告序号错位，再决定是否纳入准入

- Owner：A03；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：frame_gap确实只生成未消费，交互序号也为采集内；但仅凭frame_gap差无法证明序号错位，且作者称gesture豁免保留与 similarity 内完整anchor比较相冲突。
- 不准入：不把帧数差当错位证据，不默认丢帧导致输入变化，不新增hard gate。
- 真实生产/消费：native/unit_frame_matching.cpp::interaction_compatible,similarity,annotate_events; native/sequence_matching.cpp::perfsage_operation_candidates
- 下一步与缺口：先与RP14.P03合并，精确记已有ordinal mismatch/gesture不同分支；新增 suspected 判据需独立事件身份/反例，不能只加容差。
- 作者固定摘要：MD `a06e77837cb5b8060a02836a08c0502e0f143f54984bebed59034bbf256c6422`；JSON `7ff220c16c8b98400abc8c37a4598cc16eb13fa61e2a7368dca4c233042cc4b7`。

### RP14

#### RP14.P01.identity-coverage — accepted

身份分按“存在的组件”归一：覆盖度不进分母，单侧点位经归一化是惩罚

- Owner：A03；登记：A17。
- 限域准入：追加实际可用相似度组件数及单侧权重摘要，不改aggregate、得分、门槛和配对。
- 独立判断：aggregate只归一存在组件；cosine/LCS分母含单侧权重。稀疏证据可有高分，单侧特征也确会降低分数，不能将“不能独立建立身份”误写为“没有惩罚”。
- 不准入：coverage不是准确率/概率，不从现有局部组件数推断原始事件覆盖。
- 真实生产/消费：native/unit_frame_matching.cpp::aggregate,cosine,sequence_similarity,similarity,match_frame_population -> plan_frame_matches publication
- 下一步与缺口：A03沿M02 similarity_components扩充可选审计并接白名单/归并；保留score逐位，稀疏/单侧/双侧反例。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P02.ambiguity-publication — revise

歧义带、原因枚举与 alternatives 的 off-by-one

- Owner：A03；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：近分alternatives存在角色与是否含自身的不对称，但 size()>1 不能孤立称off-by-one：原设计可能包含自身；直接改quality/原因和候选资格会改变输出。ranked含valid但未admitted者，不能全当可信替代。
- 不准入：不允许不可准入或顺序冲突候选进入等价集合，不以近分证明物理同帧，也不解除保序1:1。
- 真实生产/消费：native/unit_frame_matching.cpp::match_frame_population ranked/ambiguous/alternatives and plan_frame_matches publication
- 下一步与缺口：拆纯ambiguity审计与质量/门变更，明确alternative是否含chosen、仅finite admitted候选及stable排序，给main/render/OH对称反例；与RP15.P01统一。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P03.ordinal-semantics — accepted

交互序号是硬门禁、生命周期序号只丢证据：先补原因，再单列业务修订

- Owner：A03；登记：A17。
- 限域准入：只放行step1：保留当前兼容性，暴露 interaction_ordinal_mismatch / semantic_identity_mismatch / phase_kind_mismatch 的实际拒绝路径。
- 独立判断：phase只比较kind，interaction入口允许gesture但similarity再次完整比较；现有代码路径可核实不一致。可先精确说明而不以召回为名松绑。
- 不准入：step2同kind跨ordinal对应、删除gesture检查或修改门槛未批准；生命周期软证据缺失不写成硬拒绝。
- 真实生产/消费：native/unit_frame_matching.cpp::semantic_compatible,phase_compatible,interaction_compatible,similarity,match_frame_population -> plan_frame_matches
- 下一步与缺口：A03附加有界拒绝计数/原因且穿过发布白名单，保留原reason兼容；其余门变更需配对标注反例与合同/指纹修订。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P04.unmeasured-baseline-slot — revise

未测量基线帧参与 1:1 名额，发布层才丢弃：可能产生假 unmatched

- Owner：A03；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：未测detection_state<0帧进入候选，选中后发布continue确实可见。其未知不能改为normal；所谓“假unmatched”需与可信身份无可信测量分开。作者norev中的measured_fallback重新选择配对，仍是业务变化。
- 不准入：不删除未知人口、不偷偷重跑DP/占用别人的名额，不用“无需修订”批准fallback。
- 真实生产/消费：native/unit_frame_matching.cpp::prepare_frames,match_frame_population,plan_frame_matches detection_state filter
- 下一步与缺口：先只发布selected_baseline_unmeasured、基线身份与未知测量原因；保留缺原因状态。fallback/候选过滤须单独版本与1:1冲突反例。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P05.capture-coverage-guard — revise

采集覆盖守卫用双侧“最近标记距离”比较，会丢弃已配对的正常基线

- Owner：A03；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：当前target选帧前最近生命周期点，baseline选至bs.last的最近点，时间基准不对称，静态反例成立；但作者建议无法配对标记就保留匹配会放宽截断守卫，未证明覆盖。
- 不准入：不因正文有相同行为就把截断或不同生命周期人口判为正常基线，不把时间近似当同事件。
- 真实生产/消费：native/unit_frame_matching.cpp::plan_frame_matches baseline_capture_not_covered guard
- 下一步与缺口：A03明确frame所属生命周期实例及capture末界：截断、再次resume、无事件、未知覆盖四例；先诊断原因，守卫替代策略与版本单独对齐。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P06.group-history-order — accepted

组间 marker 历史逐组回灌，使结果依赖无关组的顺序/存在

- Owner：A03；登记：A17。
- 限域准入：修复组间本轮回灌影响后续组的非冻结输入；本次profile只作为输出，匹配各组只读冻结history。
- 独立判断：group循环中match_frame_population后立即 effective_frame_marker_history，再供下组；prepare在历史frames>=32使用旧计数，存在顺序敏感通道。静态证据充分支持局部实现，不必等真实频率调查。
- 不准入：不删除跨运行学习、不重写旧冻结结果，不声称修复前后配对必完全相同。
- 真实生产/消费：native/unit_frame_matching.cpp::prepare,plan_frame_matches; native/unit_frame_explanations.cpp::effective_frame_marker_history; history_snapshots.freeze_marker_history
- 下一步与缺口：A03拆frozen matching history与本轮profile accumulation，输入交换/增删无关组/单组回归；属于有意稳定性修复，记录matching版本/指纹兼容，不更新冻结基线消错。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P07.algorithm-version-token — revise

发布 algorithm 恒为 exact_operation_frame_correspondence/3，真实匹配器版本 dual_route_frame_correspondence/2 不可见

- Owner：A03/A00；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：outer exact_operation_frame_correspondence/3与inner dual_route_frame_correspondence/2可分别描述人口装配和匹配器，不应简单强制同一字符串；实际问题是inner版本/参数未发布且merge只核outer。
- 不准入：不覆盖旧algorithm字符串破坏兼容，不把版本改名当匹配结果改善。
- 真实生产/消费：native/unit_frame_matching.cpp::match_frame_population/plan_frame_matches; native/unit_population.cpp::merge_unit_frame_contracts; run_identity.analysis fingerprint
- 下一步与缺口：保留outer并新增明确matcher_detail{name,revision,parameters}，双方对齐冲突检测、旧缺字段not_recorded、指纹变化。公共合入A01/归并原owner。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P08.traditional-model-boundary — accepted

现有 DP 已是单调最大权一一匹配 + 加权 LCS；拒绝 Hungarian/DTW/无标签校准

- Owner：A03；登记：A17。
- 限域准入：复用现有单调一一最大权DP和weighted LCS；score仍为相似度，拒绝无标签准确率声明。
- 独立判断：sequence_matching.cpp对角步同时减少i/j；交叉矩阵不能取两条交叉边。Hungarian/常规DTW不是保持该基数合同的替换。
- 不准入：不将DP给定分数最优称业务准确，不新增模型族或线上学习。
- 真实生产/消费：native/sequence_matching.cpp::perfsage_ordered_pairs,perfsage_weighted_lcs -> native/unit_frame_matching.cpp::match_frame_population
- 下一步与缺口：A17登记复用；A03/G02保留插入/缺失/交叉/歧义/同一基线重复占用反例即可，无重复算法实现。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

#### RP14.P09.pair-work-observability — accepted

发布配对工作量计数（examined/compatible/valid/selected），不改预算

- Owner：A03/A01；登记：A17。
- 限域准入：有界输出examined/compatible/admitted/selected/DP尺寸等工作量摘要，不改候选人口、预算或取消顺序。
- 独立判断：matching逐目标全baseline检查，保存scores/facts和steps；comparison candidates上限不是该n×m工作量上限。静态复杂度成立，实际性能数值尚未知。
- 不准入：不把逻辑pair数称耗时/吞吐，不擅加预算或剪枝、不输出每一pair大型日志。
- 真实生产/消费：native/unit_frame_matching.cpp::match_frame_population; native/sequence_matching.cpp::perfsage_ordered_pairs
- 下一步与缺口：A03记录紧凑计数/overflow安全，A01公共若需声明合入；2×3、空人口、取消与合并去重检查，性能由V01独立测。
- 作者固定摘要：MD `caf3c1ba77f87b68773b284c2e86ab243ba41e2d2130358ee1740052a32a1727`；JSON `4eaf86c178b37d002a10a9efb3b36d23049a251695e2b2b36421981aafa4314f`。

### RP15

#### RP15.P01.cross-capture-equivalent-rejection — needs_evidence

跨采集等价基线帧被 1:1 歧义整体拒绝：同操作多采集反而更少对应

- Owner：A03/A00；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：相同score/time可触发整体歧义拒绝，更多capture不保证更多可信对应；跨capture同分也不证明同物理帧或可交换同一业务位置。默认择一是产品取舍，不是“不改基数”就能放行。
- 不准入：不以稳定排序消除歧义，不给多个物理frame同一confirmed绑定，注册顺序不得冒充可信依据。
- 真实生产/消费：native/unit_frame_matching.cpp::match_frame_population ambiguous/scores -> perfsage_ordered_pairs
- 下一步与缺口：A03与RP14.P02联合提供等价候选合同、同capture/跨capture/重复动作独立反例；A00核准默认择一或保留歧义，需显式matching修订。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P02.pair-catalogue-application-key — accepted

公共配对目录 identity 只有 4 字段（丢 application），与合同 914 和 operation_identity 不一致

- Owner：A03/A01；登记：A17。
- 限域准入：只修候选目录的应用坐标完整性：原四字段可保兼容子键，另存显式完整population身份与字段定义。
- 独立判断：project_frame_pairing_catalogue key_for仅四字段，resolved另有application，baseline_populations仍按四字段聚集，静态跨app候选混合成立；实际frame matcher用app分组因此不能称已跨app确认匹配。
- 不准入：不改原四字段解释或恢复Python匹配，不声称该未消费候选目录已污染确定根因。
- 真实生产/消费：native/unit_population.cpp::project_frame_pairing_catalogue -> saved comparison_contract.frame_source_pairs/frame_operation_populations (currently audit-only)
- 下一步与缺口：A03定义完整key、跨app拆分/未知，A01按归并所有权合入；源码检索目前无正式frame_source_pairs读取方，优先只做元数据合同一致性。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P03.pair-match-reconciliation — accepted

pair 目录声明 N 对、frame_matching 0 匹配：缺少对账字段

- Owner：A03/A07；登记：A17。
- 限域准入：候选域与真实匹配结果显式分列、引用对账；未知关系保持未记录，不重算匹配。
- 独立判断：目录pairs由候选operation identity独立生成，frame_matching最多每目标一个；当前目录函数注释已称input audit，消费者更需保留此语义。源码检索未见报告读frame_source_pairs，因此不能宣称现有报告正在把它当已匹配。
- 不准入：候选笛卡尔pair数不是匹配分母，不逐candidate重复计同目标/引用，不强制未知对账为0。
- 真实生产/消费：native/unit_population.cpp::project_frame_pairing_catalogue + frame_matching.rows/baseline_references -> saved comparison_contract; operation_report only if new explicit audit consumer
- 下一步与缺口：A03先添加candidate_domain_only与稳定候选引用；真实match引用关联由唯一C++生产，A07只读；缺match映射not_recorded。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P04.comparable-dimensions — revise

可比人口两套定义互不一致，且都缺 operation/version/range/detection rule

- Owner：A03/A04/A00；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：比较strata与历史metric-record cohort是不同统计层，维度数不同不自行证明缺陷。作者把完整execution/version/range都设相等可将应比较的不同版本、不同执行全部拆开；当前缺事实拒绝与样本聚合也不是两套互替规则。
- 不准入：不能以统一表名为由将C++人口计算移回Python，不能把target/baseline版本必须相同作为比较前提，也不强等绝对时间窗。
- 真实生产/消费：native/unit_comparison.cpp::historical_population; native/unit_business.cpp::metric_comparison_contract; src/perfsage/vnext/comparison_scope.py frozen descriptor adapter
- 下一步与缺口：A04区分不变量条件/对比变量/成员身份/归一化范围/测量定义，按jank/startup/interaction确定必需字段与旧摘要missing策略，再由A00冻结窄合同。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P05.history-population-wiring — accepted

历史可比人口已实现但生产未装配 history_summary_input

- Owner：A04/A01/A02；登记：A17。
- 限域准入：复用H01已有冻结摘要，按已核准合同在全局reduce一次接线，作为已有在途工作登记。
- 独立判断：作者指出的旧缺口成立，但root已授权A01薄委托/全局hook，当前源码SHA已变化，不能再次认领或按旧快照重复实现。freeze/read/纯C++summary人口职责正确。
- 不准入：不得逐case复制并相加历史分母，不能将局部C++函数存在写成控制台已验收。
- 真实生产/消费：history_snapshots.frozen_history_summary -> native_execution/run_continuation frozen_input -> native/unit_population.cpp global reduce -> unit_comparison.cpp::frozen_history_population (A01 in-flight)
- 下一步与缺口：交原H01 owner接续，等本次正式构建和1/2/N case、空目标、改善、旧/坏摘要独立验证；不是新任务。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P06.execution-identity-captures — accepted

执行身份不含 capture 成员：重跑与片段不可区分，执行次数不可审计

- Owner：A03/A04/A07；登记：A17。
- 限域准入：仅附加已登记来源成员、count与identity_basis；现有physical_execution_identity和执行计数不变。
- 独立判断：group/directory分支故意聚合一个执行的多片段，缺capture成员影响审计而不是身份必然错误。source fallback与group场景应分别验证。
- 不准入：不以source数等于实际全部采集数，不推断重复execution id是重跑；captures_complete必须有已登记人口完整性证明。
- 真实生产/消费：native/unit_business.cpp::physical_execution_identity; native/unit_source_projection.cpp::project_source_summary -> operation_report.py::_focus
- 下一步与缺口：A03/A04给稳定去重source成员与registered_population basis，A07只展示；group/directory/source、增量与恢复反例，未知完整性不补true。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P07.cross-capture-alignment-basis — needs_evidence

跨采集对齐 basis 未发布；mixed/unaligned 时用 trace 域 operation start 拼轴

- Owner：A03/A00；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：未发布origin策略是真缺口，可先走F03审计；但mixed/unaligned自动逐片段归零或只比行为会改变正式相对位置与插入/缺帧合同。raw trace轴可能同boot有效，也可能跨boot无意义，当前不能猜。
- 不准入：不静默逐片段归零，不将同操作跨capture建立物理等待边，不把最大不确定度0误认所有字段已测。
- 真实生产/消费：native/unit_frame_matching.cpp::plan_frame_matches populate; frame_comparison_scope.operation_origins -> operation_report
- 下一步与缺口：与RP13.F04去重；A03先给alignment_basis审计与实际boot可观测身份，再交A00策略/版本决策。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P08.normal-control-sampling-denominator — accepted

正常对照等距采样只发布选中数，缺 candidate/omitted/complete

- Owner：A03/A01；登记：A17。
- 限域准入：追加同源正常对照候选/选中/省略及deterministic_evenly_spaced采样摘要，保留原预算与选择。
- 独立判断：normal_control_observations确实等距选取有限对照；control_status可能unlabelled，而coverage.normal_control_observations统计jank_control类型，不能全称已验证正常。
- 不准入：不能把所有control称normal_verified，采样complete仅表示该冻结候选全集是否全取，不是Trace全事件或所有应用完整。
- 真实生产/消费：native/unit_fragments.cpp::normal_control_observations -> native/unit_business.cpp coverage projection; actual complete frame_inventory separate
- 下一步与缺口：A03/A01区分candidate/selected/measured/normal_verified/unlabelled与omitted；0预算、无候选、部分阈值、恢复/多unit去重反例。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

#### RP15.P09.dedup-conflict-tests — accepted

去重/冲突路径已实现但缺独立测试（不重复开发）

- Owner：A16/A03；登记：A17。
- 限域准入：复用既有冲突/去重实现，补独立可达行为检查，测试范围先去重盘点。
- 独立判断：source_counts冲突拒绝、frame correspondence冲突拒绝、源跨unit拒绝及观测冲突unknown路径正文存在；文本grep未见错误字符串不等于没有任何测试覆盖。
- 不准入：不能把“没有该字符串”当零测试证据，不改现有冲突规则或扩大删除代码，不跳过真实原生reduce。
- 真实生产/消费：native/unit_population.cpp::merge operation/frame inventories, merge_unit_frame_contracts, global source uniqueness -> native reduce
- 下一步与缺口：A16/G02盘点实际测试输入覆盖后补最少正反例，当前DLL与源码匹配执行，冲突不发布、幂等不重复、unknown不转正常。
- 作者固定摘要：MD `c43211b4b2f193fd9967fde0fdc373e3495bd23859f48612bb04ab94c2147c38`；JSON `6c64d3f394a902f60fbf636b425c87d35f025cfe6c7b56776bf42c0bc9d290f0`。

### RP16

#### RP16.P01 — accepted

现有次数/成本/等待/冷热/长尾计量面清单（复用，不重做）

- Owner：A04/A03；登记：A17。
- 限域准入：只登记已有计量/差值能力并直接复用；不新增平行查询或Python算法。
- 独立判断：analysis_core measure_function_scopes确实产生六列；unit_comparison function_differences取完整scope的每列中位并输出calls/Running/独占/wall。仅函数存在不代表完整成本/等待解释已上线。
- 不准入：calls为输入调用行累计，不能未经去重合同称业务调用次数；Running/wall不能互代；无数据非0。
- 真实生产/消费：native/analysis_core.cpp::measure_function_scopes -> native/unit_comparison.cpp::function_differences -> comparison.function_deltas
- 下一步与缺口：A17复用登记，A04补各列事实口径与来源；实测成本/统计推断另由P02等推进。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P02 — revise

单位成本派生与 count/cost 轴分类

- Owner：A04/A03/A01；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：按每基线自身Running/calls派生再聚合方向正确；但calls当前逐scope调用行累计，并非已证明去重业务调用。同名不同重载/任务、递归、裁剪分片均影响单位。新public纯函数也不必增加ABI才能在现有C++比较组合。
- 不准入：不以wall/calls称CPU单位成本，不用中位Running/中位calls替代比值中位，不将calls=0/缺覆盖补0成本。
- 真实生产/消费：native/analysis_core.cpp::measure_function_scopes; native/unit_comparison.cpp::function_differences; query scope source-call identity
- 下一步与缺口：A04先明确行计数/去重来源与canonical工作身份、角色和分母，使用原始各baseline行；轴判定只附加测量，公共声明由A01。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P03 — accepted

次数增加成为可见轴，但不提升为 CPU 归因

- Owner：A04/A03；登记：A17。
- 限域准入：只追加已测调用行次数增加的非因果描述，保留insufficient状态、原影响/首根因。
- 独立判断：function_differences已有call_delta，perfsage_select_function的paired行需正Running增量才成为CPU增量候选；次数变化本身不能说明重复、浪费或CPU原因。
- 不准入：不改choose_state/selection主决策，不生成“重复工作”结论，不以counterexample采集重复为确定事实。
- 真实生产/消费：native/unit_comparison.cpp::function_differences -> saved comparison additive count-axis; native/decision_projection.cpp::perfsage_select_function existing gate unchanged
- 下一步与缺口：A04在比较附加字段表达并由A03报告消费；优先不扩通用select_function ABI。加次数增但Running不增/不同输入/采集重复/缺覆盖反例。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P04 — revise

等待结构差异输出与状态一致性不变量

- Owner：A04；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：状态结构与coverage自洽检查应复用，但作者以scope wall直接核多线程/交接union并不总成立；wait=runnable+sleep+d+io需先确认五状态分区及缺blocked reason时的投影规则，不能把正常idle自动视为拖慢。
- 不准入：不能多线程时长相加再与单线程wall比较，不能由汇总delta创建实际等待因果边；unknown不转sleep或io。
- 真实生产/消费：native/unit_comparison.cpp::complete_measurement,measured_states,state_delta_ns; joint handoff scope/range coverage
- 下一步与缺口：A04区分requested range union、effective worker partitions和duration denominator，给单线程/多线程/交接/裁剪/unknown输入，定义只读wait_structure而不改原阈值。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P05 — revise

负载可比门：冷热与资源条件决定能否称 CPU 成本变化

- Owner：A04/A03；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：资源变化应限制单位成本解释；但频率/限频中位数与竞争/idle汇总相等不能证明同负载、同热状态，summary measured也不能替代相关字段coverage。作者不引阈值而用“差非0”判定可能把量化噪声当不可比。
- 不准入：不得资源中位相等就comparable，不把未知热状态/输入/频率补齐，不改根因或标记降频为已证实热因。
- 真实生产/消费：native/unit_comparison.cpp::resource_delta/resource_coverage_complete -> optional load comparability evidence
- 下一步与缺口：A04先限定observed_resource_difference/unknown_resource_conditions；同负载需工作身份与必要配置证据，字段级partial保留，数值容差若引入另经合同审定。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P06 — revise

长尾分位数与最少样本、禁止分批再平均

- Owner：A04；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：单cohort pooled样本分位、samples_basis、禁止批次分位平均均正确；20/100固定样本门不是普适统计有效性保证，作者n=3时“无信息”的绝对表述不成立。当前metric_ledgers多数输入为执行计数，不能叫帧延迟。
- 不准入：不据n>=20/100宣称显著或可信，不混合不同单位/人口，不用单Trace分布外推真实4000份达标。
- 真实生产/消费：native/unit_business.cpp::distribution,metric_ledgers -> legacy_report_adapter saved-only projection
- 下一步与缺口：A04先确定statistic/unit/samples_basis和finite样本规则，明确描述性分位估计方法与unknown；样本门由局部设计核准，不直接写死研究建议。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P07 — accepted

三层证据（测量/知识/源码）显式分离

- Owner：A04/A00；登记：A17。
- 限域准入：H02按测量、解释/知识、源码构建三层分别登记已知变化与missing，不做跨层因果。
- 独立判断：现有metric definition/revision、run fingerprint/解释版本与显式来源描述可分别承载；真实设备构建缺失不妨碍先表达unknown，不能用源码HEAD/Trace文件名代替设备版本。
- 不准入：不增加综合置信分，不将规则版本改名视为性能退化，不自动读取私有设备构建或源码。
- 真实生产/消费：native/unit_comparison.cpp saved/history comparison; native/unit_source_projection.cpp descriptor whitelist; run_identity frozen versions -> H02 result
- 下一步与缺口：A04复用既有H02，A00对齐实际输入字段/固定摘要和旧结果兼容；测量与解释同时变化保留两层，不互相覆盖。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

#### RP16.P08 — needs_evidence

残差内核：接线或明确弃用（决策项）

- Owner：A04/A06/A01；登记：A17。
- 限域准入：尚未放行实现。
- 独立判断：正文确认perfsage_analyze_paired_frames/6及decide_pairs只互调且当前生产调查没有外部调用；paired_functions第三列固定0也属事实。但这不授权在研究审查中直接接入旧残差决策或删除，完整marker证据来源和当前内核组合尚缺。
- 不准入：不恢复已退役Python/旧ABI编排、不把函数自测称正式接线，不在无完整覆盖时宣布已全部解释；不得仅因暂未调用删除P5/P6需要的能力。
- 真实生产/消费：native/frame_engine.cpp::perfsage_analyze_paired_frames; native/analysis_core.cpp::perfsage_decide_pairs; native/unit_investigation.cpp paired_functions
- 下一步与缺口：A04/A06先明确当前H02/O04残差与该ABI语义关系，A01核实际调用/声明，选最小现有内核组合并给独立partial残差测试后再决定复用或退役。
- 作者固定摘要：MD `a4e68c303214bb8e80465d36d287e092542948731720dd7c25a821872fc56c75`；JSON `204277fca0c2620308fbb1f76691b06ed126347b417fe185f2e2ef0ba26fac28`。

## 核证与交接边界

现有正常、异常、未测量人口、候选目录、真正配对、完整覆盖、已调查样本分别保留；不以配对量/相似度冒充准确率，不以无测量冒充零。

成熟纯审计子集可按原 owner 滚动实现；公共头/注册及归并窄挂钩仍由 A01/现有专项 owner 合入。RP15.P05 直接归既有 H01，禁止与 A01/A02 在途重叠。P4 不作前置。

本组只改 RG4.md/JSON 和本组 outputs 诊断；未改作者、业务源码、共享合同、台账、冻结基线，未构建或执行新原生库、未读真实 Trace、未发布/重启。局部工程/原生及真实业务效果分别待原 owner、A16 与用户验证，不把研究裁决冒充通过。

完整机器裁决、逐组源码摘要/区间收据、跨专题去重、未决接口及验证声明见 RG4.json 和 outputs/sprint-20261018-rg4/auto-review/{phase1,source-audit,final-check}.json。
