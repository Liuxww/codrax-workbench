# codrax workbench 文档导航

本页列出使用和开发入口。阶段记录与历史任务单独列在下方；旧记录中的“当前”、待办和验收状态只代表当时，不自动成为本轮开发要求。

现行功能核对以正在运行的部署服务为准，分析结果以该服务新生成并发布的报告为准。工作树、目标设计和旧报告不能单独证明当前行为；本轮证据与限制见[部署核对记录](deployed-service-doc-audit-20261111.md)。

## 使用与运维

- [控制台手册](codrax-console-user-guide.md)
- [Linux 部署](../deploy/workbench-linux/README.md)与[常用命令](workbench-common-commands.md)
- [版本源适配](workbench-internal-version-adapter-guide.md)、[版本工具契约](workbench-version-source-contract.md)、[本地工具契约](local-tools-contract.md)
- [Excel 窗口](workbench-excel-windows.md)、[时钟与操作对齐](trace-clock-scope-alignment.md)
- [上传排障](production-upload-troubleshooting.md)、[版本获取与恢复](workbench-version-source-runtime.md)、[结果归档](workbench-result-archives.md)
- [后台帧匹配 API](backend-frame-matching-api.md)

## 开发与契约

- [实现架构与历史演进](architecture-implementation.md)与[架构契约、迁移及 UML](architecture-v1/README.md)
- [根因模板与分析过程设计](root-cause-analysis-design.md)
- [前端报告契约](frontend-report-contract.md)、[根因语义展示](root-cause-semantic-display.md)
- [原生构建](native-build.md)、[事件白名单](sys-event-decode-registry.md)
- [当前内核与过时文档删除清单](native-kernel-doc-cleanup-20261111.md)
- [P5/P6 知识与源码演进](architecture-v1/README.md)、[研究适配](source-workspace-research.md)
- [维护记录](code-maintainability-review.md)

## 历史与研究

- [2026-10 阶段实施、故障与验收记录](archive/2026-10/README.md)：归档不改变原始证据与未完成边界，不作为现行部署指南。
- [历史协作任务与研究证据](agent-tasks/README.md)：保留研究绑定、接口冻结和交接路径，不自动恢复旧任务。
- [Luna 研究交付](research/luna/README.md)：源码研究和测试向量，实际接入状态以契约与实现为准。

维护时，使用手册、有效接口和设计保留在相应主题目录；一次性实施与验收快照放入 `archive/<年月>/`。仅删除已退役且无有效消费者的原型或临时文件，不因记录较旧就删除测量、失败或研究证据。

产品入口只保留控制台，独立分析 CLI 与旧 Provider 主控已经退役；最新架构的 P5/P6 知识自演进、源码研究、验收与发布能力保留。设计文档中的未来能力不代表已经实现。
