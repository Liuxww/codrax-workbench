# 任务 4：资源对比、群体验证、历史复查与全局归并

> 本次有效分工：必须同时遵守 [接口冻结](native-parallel-contract.md)。与旧任务文档冲突
> 时以本文件和接口冻结为准。只修改下列所属文件；共享头、控制器、Python、构建清单
> 与公共文档由主 Agent 维护。不要启动子 Agent、提交代码或运行构建/测试。


先读 [总分工](native-parallel-index.md)；不启动子 Agent、不构建/执行测试。

## 独占文件

native/unit_comparison.cpp、unit_population.cpp、unit_operations.cpp/.h、
unit_operations_detail.h；可新增 native/unit_history.cpp/.h 和测试。
不改查询/根因、解析/范围、共享头、unit_business、控制器/Python。

## 必须完成

- 原始状态/函数/资源测量对比：消费接口冻结中任务 2 提供的 metadata.resource_measurements，
  对照 engine 的原资源摘要/差异、paired 规则，缺失保持 unknown。不能因 current
  ScopeEvidence 没列而永远写 unavailable_scope_evidence_contract。
- 完整 shallow/representative/deep 预算：当前原始 scopes 全部 all/deep 不代表
  与旧预算等价。给主控制器明确基础测量范围与 deep 请求计划，消费任务 2 提供
  的追加调查结果；正常反例必须真正进入逐机制/跨帧验证。浅测量不是机制完整检查。
- 对照 hypothesis_validation、cross_frame、cross_frame_anomaly、population_discovery、
  grouping/aggregation 和 impact_attribution，完成跨帧模式候选、正常反例/相对风险、
  旧 groups/formal_groups/scope_views/coverage 及模式影响字段。机制身份、行为、
  业务标签、严重程度分离；同名不同机制不合并，同机制跨操作可聚合；避免全量两两比较。
- 支持、反证、未检查、证据不足、不适用按针对当前机制的取证收据区分；不能靠
  另一机制成立或“深查调用成功”排除当前机制。多机制支持、重叠影响按观测去重，
  LLM 候选不进入确定性影响。保留未验证成员/离群与未知转移。
- 操作全集与问题重点视图区分，多个执行 ID 的全部正常/异常/未测帧保留；原有
  operation_frame_observations 与跨执行时序/操作级对比输出完整，不只保留 inventory 摘要。
- 显式历史：消费 manifest 已冻结的 selected_history。对照 history_review.py 和
  problem_identity，输出 selected-history-review/1 与原持久化收据。通过 next_requests
  请求有预算的历史调查，并消费共用调查结果；不在 reducer 按同名猜结论、不自动
  选择历史、不将本轮没发现当修复，不覆盖旧修订/血缘。
- 生产 outcome 引用、旧 case-checkpoint 派生 codec、重复/冲突、来源顺序、目标/基线
  身份及 lineage 完整核验。只有 excluded_sources、无有效单元也要由真实失败输入
  保留失败/部分计算结果，再由 Python 装配报告，不以正常空结果收尾。
- 全局群体统计必须从原样本重建，不能保留第一分片 dictionaries 或仅放
  unit_business_contributions。主 Agent 的 project_business_result 负责比较契约/账本，
  不复制此算法；窗口/启动的计算归并仍由 C++ 负责；模式结果包装和任务图由主 Agent 在 Python 装配。

## 交付

新增多机制/真实反证/缺覆盖、正常控制、规则升级与历史不可比、多执行操作、跨单元
中位数/影响去重、旧派生 codec、无有效来源、重复冲突的测试源码，不运行。写
native-parallel-4-delivery.md：输入/输出和请求交接示例、预算、原 schema 字段映射，
以及尚未实现项；不能将局部 API 存在或语法通过说成完整迁移。


## 文件和交付隔离（本次有效约束）

只新增自己的 `tests/test_native_parallel_4_*.py`、`tests/native_parallel_4_*.cpp`
及 `tests/fixtures/native_parallel/4/` 合成样例；不要修改已有共享测试、真实 Trace、
私人配置、冻结 baseline、其他任务的 delivery 或维护记录。

交付仅写 `docs/agent-tasks/native-parallel-4-delivery.md`，必须包含：

- 修改/新增的精确文件清单、实现的行为、未实现功能（不能用“待验收”代替未实现）。
- 使用/实现的冻结接口、字段例子、错误/未知/预算/取消语义、interface_requests（如有）。
- 新测试和 fixture 清单、建议主 Agent 运行的命令；明确本阶段尚未构建或执行测试。
- 完成后停止修改所属文件，等待主 Agent 统一集成。不要擅自扩大文件归属。


## 补充计算归属

窗口解释覆盖、启动各阶段的跨执行/目标基线数值汇总属于本任务的 C++ 统计职责；
实际帧与启动里程碑由任务 1 提供，根因由任务 2 提供。仅输出完整计算数据；
工作台 JSON 外层/任务图/HTML/回调序列化由主 Agent 在 Python 完成。
