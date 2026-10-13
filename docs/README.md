# PerfSage 文档导航

当前使用和开发统一以 vnext 为准。旧入口代码可能保留兼容能力，但不再作为正式接入路径。设计、实现与验收记录不能互相替代。

## 使用与接入

| 文档 | 用途 |
| --- | --- |
| [Codrax 控制台用户使用手册](codrax-console-user-guide.md) | 浏览器操作、数据接入、分析配置、版本对比、报告、统计及常见提示 |
| [vnext 使用说明](perfsage-vnext-usage.md) | 安装、文件与目录分析、窗口、恢复及排障 |
| [配置说明](../config/README.md) | 用户覆盖项、默认值与加载顺序 |
| [窗口输入](window-analysis-input.md) | Fence 和启动窗口 |
| [本地工具契约](local-tools-contract.md) | 目录级操作序列与 IO 映射 |
| [脚本适配说明](internal-local-tools-adaptation-prompt.md) | 当前本地工具的接入 |
| [Trace 统一事实层](trace-ingestion-architecture.md) | 文本、压缩容器及二进制转换 |
| [原生 Trace 提取](native-trace.md) | 解析、索引及质量边界 |
| [Codrax 单帧协作](codrax-frame-handoff.md) | 有界取证与结果校验 |

## 架构与维护

- [开发目标架构与 UML V1](architecture-v1/README.md)、[离线 UML 图册](architecture-v1/index.html)：Python 编排、C++ 内核、集群流水线及后续能力的设计契约；待检视冻结，不代表当前实现。
- [当前实现架构](architecture-implementation.md)、[开发上手](claudcode-project-handoff.md)。
- [vnext 设计](perfsage-vnext-design.md)、[调查决策与历史证据](investigation-decision-upgrade-design.md)：设计背景不替代当前行为。
- [专家分析能力设计](perfsage-agentic-analysis-design.md)、[Agent 执行任务](perfsage-agentic-analysis-tasks.md)：后续能力目标、优先级、依赖和独立验收。
- [自建多用户工作台方案](perfsage-workbench-design.md)、[工作台实施任务](perfsage-workbench-tasks.md)：账号项目、数据与任务托管、证据访问、本机试部署及内网开放；当前为设计，尚未实施。
- [公共分析维护](shared-analysis-maintenance.md)、[可维护性记录](code-maintainability-review.md)、[后续事项](roadmap-todo.md)。
- [产品目标](architecture.md)、[项目首页](../README.md)：目标不代表全部能力已实现。

## 分析与展示

- [确定性 Trace 调查](deterministic-trace-investigations.md)、[网络根因](network-root-cause-analysis.md)。
- [分析回退机制](analysis-fallback.md)、[Codrax Trace 参考边界](codrax-trace-reference-vnext.md)。
- [帧机制证据](frame-mechanism-trace-map.md)、[共享帧匹配](internal-interaction-matching-v1.md)。
- [报告投影约定](frontend-report-contract.md)。
- [OpenHarmony Trace 语义](openharmony-trace-semantics.md)、[平台知识边界](platform-knowledge-base.md)。

## 契约与知识参考

机器可读契约位于 `contracts/`。当前接入以使用说明和本地工具契约为准。
[单帧结构](data-contract-v2.1.md)、[基线证据](baseline-evidence-contract.md)、[类别路由](category-routing-rules.md)和[建议标签](recommendation-taxonomy-v1.md)保留共享结构与兼容投影语义，不要求实现旧报告服务或旧 Provider。

[Android 机制](android-mechanism-intervention-knowledge.md)、[官方来源](official-knowledge-sources.md)、[AOSP 源码](android16-aosp-source-evidence.md)、各 `expert-playbook-*.md`、[优化偏好](optimization-preference-policy.md)、[案例库](case-library.md)、[引用规则](step-reference-policy.md)与[研究雷达](research-radar.md)是知识参考。资源存在不代表 vnext 自动调用所有能力，也不能代替当前 Trace 的因果证据。

## 验证记录

- [工作台使用与当前验收](workbench-acceptance.md)、[工作台契约](workbench-contracts.md)及[工作台回归失败核对](workbench-regression-audit.md)。
- [工作台任务平台查缺补漏](workbench-platform-gap-audit.md)：提交、进度、取消/恢复、重跑、报告与成熟平台的差距。
- [工作台当前共享访问合同](workbench-shared-access.md)：保留登录身份，移除角色和项目成员权限。
- [Linux内网HTTP门户部署](../deploy/workbench-linux/README.md)：部署时填IP，安装脚本、systemd、Nginx及验收/备份。
- [vnext 实现状态](perfsage-vnext-implementation-status.md)。
- [vnext 验收对账](perfsage-vnext-acceptance-audit.md)。
- [真实 Trace 验证](perfsage-vnext-real-trace-validation.md)。

按各记录的日期和样本范围解读；最新结构回归见维护记录。合成测试不替代真实验收。

旧架构、Provider 适配、阶段任务、报告服务和演示说明已清理，可从 Git 追溯。文档清理不删除兼容代码，不修改分析行为，也不表示历史验收通过。
