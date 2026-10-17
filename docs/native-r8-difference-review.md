# R8 与旧 Python 输出的 90 处差异复核

2026-10-17。输入为已保存的同批两份 SYS 对照，原始严格差异未修改，完整记录在
`outputs/parity-integration-20261016/real-sys/audit.json`。本表逐项解释，不是忽略名单，
也不把“新增字段”当成实现正确的证明。修复后的 R11 结果见下文及
`native-parity-r11-acceptance.md`，真实非零丢帧仍需人工对照。

这两份 SYS 在冻结配置下没有检出丢帧，不能证明非零根因的一致性；预算、操作匹配、
候选与正式统计、窗口、启动及恢复需独立行为测试。已知旧 Python 丢失未闭合父节点下
已闭合后代的事实缺陷另见 `native-open-marker-descendant-fix.md`，不得删除完整原生事实来追平。

用户人工验证中的服务固定使用 R8，不替换其 DLL。达到业务输出一致、既有冻结输出验收
及实际调用链通过之前，保留旧 Python 分析 oracle；不能因为删除旧代码方便而放宽测试。

后续集中验收又发现两个组合边界缺陷：已追加参考／对照从浅查升级时需要保持跨轮稳定
范围身份并同步替换自身记录；仅含解析资产的恢复输入不能充当曾执行依赖调查的证明。
两者均按实际职责修复，不放宽其他身份冲突，也不把失败升级计为深查完成。
首轮候选回归为 404 passed / 23 failed / 2 skipped，完整结果位于
`outputs/parity-integration-20261017-r9/central-tests.log`，失败逐项处理，尚未宣布一致或删除旧路径。

R11 已补齐原来的全部旧字段遗漏，旧字段缺失数为 0。严格 JSON 比较仍为 false：
完整 143 项差异保存在 `real-sys-r11/complete-differences.json`，逐项分类和共享业务检查
保存在同目录 `comparison-review.json`。数量增加来自恢复来源能力摘要后展开的完整性、
未知计数、实际后端及新增盘点字段，不能把原始差异数量当作缺陷数量。
Binder 端点／filemap 使用实际事实数；未记录的原始事件／完成配对数量保持 null，不能
从端点或区间数量推算。闭合后代函数新增 2,811 条是已单独验证的旧解析缺陷修复。

集中回归 444 passed / 1 failed / 2 skipped；唯一失败是混淆了“已验证签名输入的分组投影”
和“尚缺完整检查的全量验证”，已拆开职责。随后人口专项 21 passed，9 组原生检查全部
通过（新增检查直接按原冻结分组期望核验），原冻结文件未修改。另版本 HTTP 流程
3 passed，包括 100 对 100 Trace；安装态原生 execute/reduce 与报告验证通过。
两份 SYS 新链路 77.95 秒、峰值 1,330,098,176 字节；旧 341.31 秒记录未重跑。
本轮真实样本均为零检出丢帧，不能用空结论证明真实根因一致，因此旧 Python oracle
及当前人工验证的 R8 服务仍保留，本轮不宣称已完成所有真实数据等价验证。

| # | 原始路径 | 分类 | 处理／验收边界 |
| -- | -- | -- | -- |
| 1 | `/analysis_execution_contract` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 2 | `/analysis_fingerprint` | 预期身份／路径差异 | 配置、内核和运行目录身份不同，不能伪造为旧身份；根因内容仍独立逐项比较。 |
| 3 | `/baseline_source_count` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 4 | `/case_batch_execution` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 5 | `/comparison_contract/frame_matching/algorithm` | 匹配契约需核验 | 算法标识可变化；匹配范围不可变。已修复混合有／无业务身份的兜底边界偏差，实际 ABI 对照已通过。 |
| 6 | `/comparison_contract/frame_matching/baseline_references` | 匹配契约需核验 | 算法标识可变化；匹配范围不可变。已修复混合有／无业务身份的兜底边界偏差，实际 ABI 对照已通过。 |
| 7 | `/comparison_contract/frame_matching/limitations` | 匹配契约需核验 | 算法标识可变化；匹配范围不可变。已修复混合有／无业务身份的兜底边界偏差，实际 ABI 对照已通过。 |
| 8 | `/comparison_contract/frame_matching/limitations/0` | 匹配契约需核验 | 算法标识可变化；匹配范围不可变。已修复混合有／无业务身份的兜底边界偏差，实际 ABI 对照已通过。 |
| 9 | `/comparison_contract/frame_matching/marker_profiles` | 匹配契约需核验 | 算法标识可变化；匹配范围不可变。已修复混合有／无业务身份的兜底边界偏差，实际 ABI 对照已通过。 |
| 10 | `/comparison_contract/frame_operation_populations` | 真实兼容字段遗漏 | 恢复基于既有规范化操作目录的 frame_operation_populations / frame_source_pairs；不重新两两匹配。 |
| 11 | `/comparison_contract/frame_source_pairs` | 真实兼容字段遗漏 | 恢复基于既有规范化操作目录的 frame_operation_populations / frame_source_pairs；不重新两两匹配。 |
| 12 | `/coverage/comparison_gaps` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 13 | `/coverage/explained_target_frames` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 14 | `/coverage/known_scope_frames` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 15 | `/coverage/query_gaps` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 16 | `/coverage/ratio` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 17 | `/coverage/status` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 18 | `/coverage/target_jank_frames` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 19 | `/coverage/unexplained_target_frames` | 新增覆盖审计 | 计数仅消费正式验证结果；unknown、缺查询或缺比较覆盖不得变为正常。候选混入正式解释统计的问题另见45、46。 |
| 20 | `/deep_investigation_plan/base_measurement_plan` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 21 | `/deep_investigation_plan/baseline_reference_ids` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 22 | `/deep_investigation_plan/deep_observations` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 23 | `/deep_investigation_plan/deep_request_plan` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 24 | `/deep_investigation_plan/history_dataset_id` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 25 | `/deep_investigation_plan/history_evidence_snapshot` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 26 | `/deep_investigation_plan/initial_query_count` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 27 | `/deep_investigation_plan/investigation_population_ids` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 28 | `/deep_investigation_plan/materialized_fact_ids` | 真实计划语义遗漏 | 恢复 materialized_fact_ids、实际 rounds、supported_representative_ids、validation_target_ids；执行后回执驱动，禁止由最终状态虚构轮次。 |
| 29 | `/deep_investigation_plan/materialized_validation_observation_ids` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 30 | `/deep_investigation_plan/max_normal_control_frames_per_source` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 31 | `/deep_investigation_plan/max_representatives_per_group` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 32 | `/deep_investigation_plan/normal_control_ids` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 33 | `/deep_investigation_plan/representative_population` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 34 | `/deep_investigation_plan/rounds` | 真实计划语义遗漏 | 恢复 materialized_fact_ids、实际 rounds、supported_representative_ids、validation_target_ids；执行后回执驱动，禁止由最终状态虚构轮次。 |
| 35 | `/deep_investigation_plan/selected_history` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 36 | `/deep_investigation_plan/selected_history_query_budget` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 37 | `/deep_investigation_plan/selected_history_runs` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 38 | `/deep_investigation_plan/status` | 新增计划／取证审计 | 字段新增不证明预算正确。已发现初次深查越过代表预算，修为原生实际准入与授权升级；失败尝试不计物化完成。 |
| 39 | `/deep_investigation_plan/supported_representative_ids` | 真实计划语义遗漏 | 恢复 materialized_fact_ids、实际 rounds、supported_representative_ids、validation_target_ids；执行后回执驱动，禁止由最终状态虚构轮次。 |
| 40 | `/deep_investigation_plan/validation_target_ids` | 真实计划语义遗漏 | 恢复 materialized_fact_ids、实际 rounds、supported_representative_ids、validation_target_ids；执行后回执驱动，禁止由最终状态虚构轮次。 |
| 41 | `/execution_status` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 42 | `/fragment_inventory/sources` | 新增事实清单 | 保存来源／帧／操作帧全集和测量；全集含正常与未验证观测，不能仅投影问题操作。核对事实完整性及逐来源范围。 |
| 43 | `/frame_inventory` | 新增事实清单 | 保存来源／帧／操作帧全集和测量；全集含正常与未验证观测，不能仅投影问题操作。核对事实完整性及逐来源范围。 |
| 44 | `/history_reviews` | 新增验证审计 | 历史、正常反例、签名完整性、状态及无键收据仅按实际证据记录；不能用字段存在宣告验证完成。 |
| 45 | `/hypothesis_validation/candidate_explained_target_frames` | 真实候选／正式统计缺陷 | 恢复候选诊断，并只让 validation_complete 的独立机制进入正式解释和影响统计；其他机制支持不能反证当前机制。 |
| 46 | `/hypothesis_validation/candidate_unexplained_target_observation_ids` | 真实候选／正式统计缺陷 | 恢复候选诊断，并只让 validation_complete 的独立机制进入正式解释和影响统计；其他机制支持不能反证当前机制。 |
| 47 | `/hypothesis_validation/normal_control_matrix` | 新增验证审计 | 历史、正常反例、签名完整性、状态及无键收据仅按实际证据记录；不能用字段存在宣告验证完成。 |
| 48 | `/hypothesis_validation/signature_catalogue_complete` | 新增验证审计 | 历史、正常反例、签名完整性、状态及无键收据仅按实际证据记录；不能用字段存在宣告验证完成。 |
| 49 | `/hypothesis_validation/status` | 新增验证审计 | 历史、正常反例、签名完整性、状态及无键收据仅按实际证据记录；不能用字段存在宣告验证完成。 |
| 50 | `/hypothesis_validation/unkeyed_receipts` | 新增验证审计 | 历史、正常反例、签名完整性、状态及无键收据仅按实际证据记录；不能用字段存在宣告验证完成。 |
| 51 | `/impact_attribution/unexplained_target_observation_ids` | 新增未解释／选择审计 | 保留未解释身份、证据不足和代表选择依据；不增加已确认影响。 |
| 52 | `/limitations` | 真实限制说明缺失 | 发布实际原生覆盖与共用流程限制；不照搬旧文本解析器或未支持锁的常量。缺库存仍显式 unavailable。 |
| 53 | `/native_scope_measurements` | 新增事实清单 | 保存来源／帧／操作帧全集和测量；全集含正常与未验证观测，不能仅投影问题操作。核对事实完整性及逐来源范围。 |
| 54 | `/normal_control_matrix` | 新增验证审计 | 历史、正常反例、签名完整性、状态及无键收据仅按实际证据记录；不能用字段存在宣告验证完成。 |
| 55 | `/operation_comparisons` | 新增操作对比输出 | 按完整操作帧集比较，各采集分别计时，物理执行按数据组＋用例＋执行去重；不能由相同执行编号强行合并。 |
| 56 | `/operation_execution_comparisons` | 新增操作对比输出 | 按完整操作帧集比较，各采集分别计时，物理执行按数据组＋用例＋执行去重；不能由相同执行编号强行合并。 |
| 57 | `/operation_frame_inventory` | 新增事实清单 | 保存来源／帧／操作帧全集和测量；全集含正常与未验证观测，不能仅投影问题操作。核对事实完整性及逐来源范围。 |
| 58 | `/operation_frame_observations` | 新增事实清单 | 保存来源／帧／操作帧全集和测量；全集含正常与未验证观测，不能仅投影问题操作。核对事实完整性及逐来源范围。 |
| 59 | `/pattern_impact_attribution/status` | 新增未解释／选择审计 | 保留未解释身份、证据不足和代表选择依据；不增加已确认影响。 |
| 60 | `/receipt_index` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 61 | `/representative_plan/selection_basis` | 新增未解释／选择审计 | 保留未解释身份、证据不足和代表选择依据；不增加已确认影响。 |
| 62 | `/representative_plan/status` | 新增未解释／选择审计 | 保留未解释身份、证据不足和代表选择依据；不增加已确认影响。 |
| 63 | `/source_identities` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 64 | `/sources/0/analysis_skipped` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 65 | `/sources/0/dependency_source_snapshot` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 66 | `/sources/0/dfx_evidence_requirements` | 真实采集建议遗漏 | Python 发布层复用平台知识标签建议；建议不作为已采集或已证明因果的证据。 |
| 67 | `/sources/0/fact_format` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 68 | `/sources/0/jank_detection/incomplete_markers` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 69 | `/sources/0/jank_detection/reason` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 70 | `/sources/0/jank_detection/status` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 71 | `/sources/0/root_cause_analysis_skipped` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 72 | `/sources/1/adapter_caveats` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 73 | `/sources/1/analysis_role` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 74 | `/sources/1/archive_member` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 75 | `/sources/1/dependency_source_snapshot` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 76 | `/sources/1/dfx_evidence_requirements` | 真实采集建议遗漏 | Python 发布层复用平台知识标签建议；建议不作为已采集或已证明因果的证据。 |
| 77 | `/sources/1/extractor_backend` | 真实后端身份遗漏 | 恢复真实 cpp_fact_store 后端名称，不伪装为 Python 或 TraceStreamer。 |
| 78 | `/sources/1/fact_capabilities` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 79 | `/sources/1/fact_format` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 80 | `/sources/1/frame_applications` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 81 | `/sources/1/jank_detection/incomplete_markers` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 82 | `/sources/1/jank_detection/reason` | 真实来源摘要遗漏 | 从既有紧凑事实／帧库存恢复来源角色、应用、能力、无雷达事件原因及兼容跳过标记；缺记录不编造零或充分检查。 |
| 83 | `/sources/1/jank_detection/status` | 新增来源审计 | 保存依赖快照、格式、不完整标记、检测状态与精确根因跳过原因；保留基础帧解析，跳过根因不等于没有帧。 |
| 84 | `/sources/1/marker_backend` | 真实后端身份遗漏 | 恢复真实 cpp_fact_store 后端名称，不伪装为 Python 或 TraceStreamer。 |
| 85 | `/sources/1/scheduler_backend` | 真实后端身份遗漏 | 恢复真实 cpp_fact_store 后端名称，不伪装为 Python 或 TraceStreamer。 |
| 86 | `/target_source_count` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 87 | `/task_graph/nodes/20/artifact` | 预期身份／路径差异 | 配置、内核和运行目录身份不同，不能伪造为旧身份；根因内容仍独立逐项比较。 |
| 88 | `/unit_count` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 89 | `/units` | 新增运行审计 | 保留执行、来源、收据身份；不作为已验证机制或影响统计依据。 |
| 90 | `/validation_findings` | 新增验证观测 | 验证、基线和对照观测与目标影响分开，不计为新增已确认目标帧。 |
