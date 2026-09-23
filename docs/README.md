# PerfSage 文档导航

PerfSage 是面向 Android 系统性能异常的分析智能体，产品方向是理解数据组织维度并自主选择分析路径。项目说明描述这一定位及当前能力边界；具体数据模型、字段映射和执行流程属于接口与实现说明，不定义产品必须遵循的业务层级。

## 从这里开始

| 文档 | 用途 |
| --- | --- |
| [项目首页](../README.md) | 自主性能分析智能体的产品愿景与最终形态 |
| [智能体设计](architecture.md) | 自主发现、推理、取证、验证、建议和经验积累 |
| [当前实现架构](architecture-implementation.md) | 现有执行路径、技术边界及尚未实现的能力 |
| [开发上手说明](claudcode-project-handoff.md) | 开发者或编码助手接手项目的检查与验证方式 |
| [路线图](roadmap-todo.md) | 持续改进方向，不是能力完成证明 |
| [批量分析 Agent 定位与集成决策](batch-analysis-agent-decisions.md) | 批量洞察、按需专项协作与受控开源复用；第一批分布比较已接入 |
| [v0.1 历史架构](architecture-v0.1.md) | 早期建议生成子系统的历史设计，不是当前框架总架构 |

## 领域算法与实现参考

以下文档描述已有领域实现或阶段设计，其中的数据粒度不是智能体的通用组织模型。

- [统一分析任务图](unified-analysis-task-graph-design-v0.1.md)
- [优先分析主要问题与长尾剪枝](analysis-focus.md)
- [分布比较组件与验收](distribution-analysis.md)：SciPy 可选依赖、长尾变化、失败降级和微基准。
- [多任务分析与自适应报告设计 v1](adaptive-analysis-and-report-design-v1.md)：已确认、待实现；统一对象入口，固定总览/问题清单/问题详情，其他洞察视图按数据生成。
- [多平台、任务驱动的性能分析架构 v2](platform-task-analysis-architecture-v2.md)：待确认设计提案；平台、对象、指标与数据组织解耦，涵盖启动和帧间隔场景，不代表新能力已实现。
- [单用例主动分析](single-test-case-active-diagnosis-v0.1.md)
- [操作规律分析](operation-pattern-mining-v0.1.md)
- [跨层级系统洞察](cross-scope-system-insight-design-v0.1.md)
- [渐进式跨帧分析](progressive-cross-frame-diagnosis-v0.1.md)
- [跨版本帧对齐](cross-version-frame-alignment-v0.1.md)
- [本地历史数据比较](historical-comparison-store-v0.1.md)
- [按需 Trace 取证与回灌](trace-evidence-feedback-design-v0.1.md)
- [局部 Trace 证据展示](local-trace-view-v1.md)、[操作证据时间轴](operation-evidence-timeline.md)

版本化设计文档包含阶段性方案，不能单凭文档推断所有功能已上线。当前行为需对照源码、测试及适用范围。

## 接口与接入

- [已有建议与报告服务使用说明](report-service-usage.md)：具体配置、命令与既有输入模型，已从项目首页分离。

- 框架主导分析：入口 `scripts/run_live_case_analysis.py`，接口见 [Provider 契约](provider-contract-v2-draft.md)。
- 已有结论与报告服务：[单帧数据契约](data-contract-v2.1.md)、[基线证据](baseline-evidence-contract.md)、[前端报告契约](frontend-report-contract.md)。
- [根因类别与建议上下文](recommendation-taxonomy-v1.md)、[分类路由](category-routing-rules.md)。
- 机器可读契约位于 `contracts/`，示例位于 `examples/`，回归测试位于 `tests/`。

仓库保留的 `internal-*` 文档和根目录 `INTERNAL_AGENT_*` 文件是特定部署的接入工作资料，不是使用 PerfSage 必须依赖的上游系统，也不是通用开发入口。进行该部署的适配时才读取其启动说明，不能混用旧阶段任务和当前接口。通用介绍不复述特定部署的角色分工、私有字段或数据库结构。

## 知识、建议与验证

- [Android 机制与干预知识](android-mechanism-intervention-knowledge.md)
- [官方知识来源](official-knowledge-sources.md)、[Android 16 AOSP 源码证据](android16-aosp-source-evidence.md)
- [优化偏好](optimization-preference-policy.md)、各 `expert-playbook-*.md` 专家手册
- [工程案例库](case-library.md)、[研究雷达](research-radar.md)、[建议引用规则](step-reference-policy.md)
- [公开与合成评测](external-evaluation.md)、[评测候选来源](public-evaluation-candidates.md)、[代码级建议验收](code-level-evaluation.md)

知识卡和论文是参考依据，不是当前设备问题的直接证据。合成测试通过不代表真实数据效果或实际收益已验证。

## 环境与维护

- [Linux 环境准备](linux-environment-setup.md)
- [源码索引](code-index.md)
- [日志与排障](debug-logging.md)

维护文档时区分当前架构、历史设计、接口契约与部署任务。改动接口需同步代码、契约和测试；调整项目定位不得顺带更改稳定接口。已废止的 I 阶段任务、旧黑盒阶段验收和被 Provider v2 替代的接入草案已清理，历史内容可从 Git 恢复。仍服务于既有生产链路的维护文档保留；新接入只按根目录启动说明读取 Provider v2 文档，不混用旧任务。删除旧任务不表示旧任务已通过真实验收。
