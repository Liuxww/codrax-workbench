# 文档导航与维护规则

## 项目说明：讲能力和原理，不定义内部字段

仓库首页、架构、设计、路线图、知识手册和外部开发上手说明使用业务概念描述帧、场景、线程、文件和供给，不列内部字段名、字段映射或内部载荷示例。算法、单位、模块和源码引用可以保留。实际文件路径不属于字段声明，不为隐藏名称而改坏链接。

- [项目首页](../README.md)
- [架构](architecture-v0.1.md)
- [操作规律设计](operation-pattern-mining-v0.1.md)
- [跨层级洞察设计](cross-scope-system-insight-design-v0.1.md)
- [渐进式跨帧诊断旁路](progressive-cross-frame-diagnosis-v0.1.md)（首版已实现，等待真实双 Provider 门禁）
- [单用例主动诊断](single-test-case-active-diagnosis-v0.1.md)（全量轻扫、假设排序、代表帧取证与全量影响计数）
- [本地历史数据与跨版本比较](historical-comparison-store-v0.1.md)（显式选择、本地保存、禁止自动上传）
- [跨版本帧对齐引擎](cross-version-frame-alignment-v0.1.md)（保序对齐、歧义拒绝、先 shadow 后接管）
- [知识来源](official-knowledge-sources.md)
- [按需Trace取证与事实回灌设计](trace-evidence-feedback-design-v0.1.md)（PerfSage侧核心闭环已实现）

这些说明不构成新增接口，不允许适配 Agent 从中文概念另造字段。

## 适配资料：集中保留接口、字段和验收约定

当前唯一执行入口为 [内部 Agent 启动说明](../INTERNAL_AGENT_START_HERE.md)。当前 R0 已完成，R1 未确认完成。

- 当前任务：[R1 真实接入验收](internal-r1-adaptation.md)。
- 当前新增数据链：先执行[操作数据分批接入](internal-operation-pattern-mining-adaptation.md)，再执行[跨帧诊断旁路适配与真实门禁](internal-progressive-cross-frame-adaptation.md)。后者是`frame_call_tree/frame_wakeup_tree`的唯一Trace Provider说明。
- [旧R1-T说明](internal-trace-provider-adaptation.md)仅保留追溯，旧`function_aggregate/io_file`接口不得用于本轮实现。
- 正式报告调用：[从真实数据到 HTML](internal-report-entry-adaptation.md)。
- 持续有效的契约：[单帧数据](data-contract-v2.1.md)、[基线证据](baseline-evidence-contract.md)、[前端数据](frontend-report-contract.md)。机器契约见仓库 contracts/。
- 分类适配：[分类路由](category-routing-rules.md)、[类别及上下文约定](recommendation-taxonomy-v1.md)。冲突以当前机器契约及 R1 为准。
- 模型范围、接口边界、合成回归和真实展示验收已合并进上面的正式报告调用文档，不另设第二份报告接入入口。
- [Trace取证回灌接入契约](internal-trace-evidence-feedback-contract-draft.md)：说明Provider边界、事实族和状态语义；实际执行步骤以R1-T为准。
- 其他以 internal- 开头的文档、内部任务目录和专项适配验收文档均属于适配材料，允许保留必要字段；不因文件存在就自动授权执行。

## 阶段完成后的清理

1. 只有用户确认对应阶段真实验收完成后，才将其任务标为完成；单元测试通过或 HTML 生成成功不等于内部适配完成。
2. 对已完成阶段，核对旧提示词是否仍包含独立接口约定、故障处理或回归要求；仍有用的内容先合并到持续维护的契约/验收文档。
3. 删除被完全替代且没有独立用途的旧适配文档，同时更新所有引用。不得只改名存档，让内部 Agent 继续误读。
4. 删除前确认 Git 已跟踪且存在可恢复版本；未跟踪或尚未提交的独有内容先保存到正式文档，不直接丢弃。
5. 当前没有 R1 完成确认，因此保留 R1 和相关验收材料。旧 I/D 任务不执行，待逐项确认是否仍有用途后清理，不将“R0 完成”推断为所有旧任务完成。
6. 根目录旧增量入口仅保留短链接兼容，不再保留冲突的任务正文。若以后确认不再有任何引用，可一并删除。

清理完成应说明删除了哪些文件、内容迁移位置和恢复方式。契约与长期回归要求不随一次适配结束而删除。

## 当前文档用途清单

| 分组 | 保留文档 | 用途与阅读边界 |
|---|---|---|
| 当前接入 | `internal-r1-adaptation.md`、`internal-operation-pattern-mining-adaptation.md`、`internal-progressive-cross-frame-adaptation.md`、`internal-report-entry-adaptation.md` | 当前数据来源验收、分批用例数据、树形Trace取证与正式服务调用，按启动入口执行；旧Trace Provider说明不执行 |
| 持续契约 | `data-contract-v2.1.md`、`baseline-evidence-contract.md`、`frontend-report-contract.md`、`category-routing-rules.md`、`recommendation-taxonomy-v1.md` | 字段、语义和分类参考；冲突以当前契约及已确认约定为准 |
| 架构与规划 | `architecture-v0.1.md`、`operation-pattern-mining-v0.1.md`、`cross-scope-system-insight-design-v0.1.md`、`progressive-cross-frame-diagnosis-v0.1.md`、`historical-comparison-store-v0.1.md`、`cross-version-frame-alignment-v0.1.md`、`roadmap-todo.md` | 机制、算法和待办方向；渐进式跨帧诊断、本地历史比较和跨版本帧对齐的一周旁路初版已实现，启用前仍须通过真实Provider门禁 |
| 开发与环境 | `claudcode-project-handoff.md`、`linux-environment-setup.md`、`debug-logging.md`、`code-index.md` | 外部开发、环境、日志和代码索引操作，不产生新的内部字段 |
| 专家机制 | 所有 `expert-playbook-*.md`、`optimization-preference-policy.md` | 分支原理与优化偏好；真实规则以代码和知识卡为准 |
| 知识与引用 | `official-knowledge-sources.md`、`android16-aosp-source-evidence.md`、`case-library.md`、`research-radar.md`、`step-reference-policy.md` | 知识来源、维护流程及引用边界，各自不替代其他主题 |
| 证据展示 | `local-trace-view-v1.md`、`operation-evidence-timeline.md` | 帧级原始证据与操作/用例统计时间轴的不同适用范围 |
| 外部评测 | `external-evaluation.md`、`public-evaluation-candidates.md`、`code-level-evaluation.md` | 分别说明运行、案例来源与选择、代码定位验收；不能当真实接入凭证 |
| 日志专项适配 | `internal-progress-logging.md` | 内网日志采集配置与真实心跳验收 |
| 待重新发布的专项 | `internal-agent-integration-prompt.md`、`internal-agent-recommendation-taxonomy-prompt.md`、`internal-agent-case-library-adaptation-prompt.md`、`internal-operation-pattern-mining-adaptation.md`、`internal-stage-acceptance.md`、`internal-tasks/`、`internal-delta-tasks/` | 仍有独立接口/验收内容，完成状态未确认；保留用于核对，不直接执行。重新发布前核对已取消的要求和当前代码 |

## 本轮删除与内容去向（2026-09-08）

| 已删除文档 | 原因与保留位置 |
|---|---|
| `report-production-entry.md` | 重复正式入口；模型范围、样本边界、证据关联和回归并入当前报告接入文档 |
| `internal-agent-frontend-followup-prompt.md` | 旧指令要求复制模板，且展示结构过期；当前报告文档保留可见性、空状态和真实验收要求 |
| `internal-service-generate-e2e-fixture.md` | 旧服务签名和固定样例数量过期；当前报告文档区分正式入口与合成演示，源码和测试保留 |
| `test-operation-page-adaptation.md` | 旧布局要求过期；有效的范围隔离、时间原点和不造数据要求并入当前报告验收 |
| `changes-since-615dd65.md` | 历史增量含旧模型限额和过期统计；当前能力参考源码、专题文档及任务入口 |
| `delivery-v1.md` | 重复交付入口和过期版本说明；项目首页、当前入口与本文取代 |
| `execution-plan.md` | 旧执行顺序和完成状态混杂；当前入口决定任务，路线图保留待验收与后续方向，专项要求仍保留 |
| `internal-live-adaptation.md` | 仅重复 R0 状态与 R1 链接；当前根目录入口和 R1 已完整覆盖 |

以上文件均有 Git 历史，必要时可从清理前版本恢复；不要为查历史重新发布旧指令。没有删除测试、样例、机器契约或未确认完成的专项任务。
