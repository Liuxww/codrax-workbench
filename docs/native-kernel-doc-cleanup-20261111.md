# codrax 当前内核与过时文档清理（2026-11-11）

本轮进一步核对 C++ 实现、原生调用链和旧方案，不限于前端、Python 或报告中是否出现某个栏目。完整文档直接删除，不再把这些失效方案移到另一目录继续保留；混合有效内容的两份文档则删除过期部分、保留现行契约及被知识登记引用的路径。

## 核对基准

- 本机服务健康检查：`status=ok`、`runtime_release=latest-workspace-20261111`、`release=7d837525232260fe9f6c7b3f`。
- 部署包：`G:\codrax_test\outputs\workbench-local\deployments\latest-workspace-20261111`。核对其 `perfsage_vnext.dll.build.json` 登记的 542 个构建输入文件摘要（源码、头文件及构建资料），全部与部署文件匹配；不是拿尚未部署的工作树推断运行行为。
- 原生 DLL SHA-256：`cb2446618cb6626da9a2ef1c0f3048ee5fa4e4196fa3af01f2d03485f26af024`。配对运行清单的 2012 个文件摘要在前一轮已核对。
- 结果证据复用同一服务新生成的普通帧、Fence、启动和对比报告，任务与摘要见[部署核对记录](deployed-service-doc-audit-20261111.md)。本轮只改文档，未更新服务或改写报告。

## 已删除的完整文档

| 已删除路径 | 不匹配内容 | 部署内核与调用链证据 |
| --- | --- | --- |
| `docs/deterministic-trace-investigations.md` | 将 Python `analysis.rules.analyze_observation`、`analysis.pipeline.frame_mechanism_results`、`analysis.priority` 及旧 query_snapshot／scenario_records 方案作为生产调查流程 | 部署 `analysis/rules.py` 只保留名称规范化辅助，不含 analyze_observation；pipeline.py、priority.py 不存在。实际调查在 `native/unit_investigation.cpp`，不是文档中的 Python 决策和固定查询预算链 |
| `docs/oh-rs-ordinary-frames.md` | 独立 OH RS 帧检测、计数、调查、卡片及 `oh-rs-frame-analysis/1` 合同 | 全部部署 C++ 源码／头文件中均无 `unit_oh_rs_frames`、`oh-rs-frame-analysis/1`、`oh_rs_analysis`；普通帧结果走完成帧输出，不再生产独立 RS 帧集合 |
| `docs/oh-ui-rs-root-cause-analysis.md` | 把 UI 阶段解释与已退役的独立 RS 检测及共同验收捆绑为当前能力 | UI／RS 依赖机制仍有现行原生实现，但独立 RS 生产链已删除。原文的“RS 继续独立检测”与部署相冲突，不能只改前端卡片描述继续保留该方案 |
| `docs/non-stack-marker-root-exclusion.md` | 用旧 Python 函数规则、查询／根因缓存代次和旧回归命令说明当前 C/S/F 排除 | 部署已使用 `native/marker_semantics.h::non_stack_marker`；`unit_frame_explanations.cpp:23` 等原生消费者直接复用。旧 cache 代次不是当前原生身份，旧 Python 调查入口不再存在。C/S/F 语义仍保留于当前帧机制说明及源码，不是删除该业务规则 |
| `docs/architecture-v1/batch-efficiency-plan.md` | 旧 M01–M06 迁移事务、12 小时时限、已退役 sleep_source 等 Python／C++ 过渡桥接，以及完整源会话“仍待接管”进度 | 部署中 sleep_source.py 等旧桥接已不存在；`analysis_unit.cpp:1125–1134` 直接完成原生帧结果，`native_execution.py:507–511` 发布完成帧，`publish_receipts:535–539` 拒绝旧单元检查点。旧迁移任务和阶段授权不能继续当现行执行计划；4000 份效率目标仍保留 |
| `docs/archive/2026-10/oh-frame-native-validation-20261024.md` | 绑定已删除独立 RS 流程及旧 DLL 的专项验收说明 | 属于上述旧 UI／RS 方案的配套文档，不能作为当前配对 DLL 或当前报告的验收依据。本轮删除该文档，不删除 G 盘原始运行证据或真实 Trace |

## 已剔除的过期方案正文

同时从 contracts、migration 和维护记录中删除 9 节已被替代的独立 RS／跨帧／过渡选择器实现说明，并删除迁移记录中两段旧 phase_work Python 接线描述。保留较新的“已删除”边界记录，避免同一契约继续并列声称这些生产链仍存在。UML 权威模型已无对应独立 RS／phase_work／rare_work 类型引用，本轮无需修改或重新生成类图。

| 文档 | 删除或修正的内容 | 保留理由与现行边界 |
| --- | --- | --- |
| [帧机制说明](frame-mechanism-trace-map.md) | 固定三槽位、原首因恒为展示第一条，以及旧的 Python 调查链／独立 RS 帧机制清单 | 改为当前 C++ 调查、排他 Running、等待依赖、非栈标记及报告边界。该路径仍被 mechanism_registry 的证据来源引用；保留原登记行号对应的中断、锁、IO／回收说明，不改知识登记或业务规则 |
| [结论到范式映射](architecture-v1/optimization-conclusion-mapping.md) | `unit_frame_explanations` 生产 rare_work／phase_work 的说明，旧生产路由及固定机制库存数量 | `decision_projection.cpp:29、31` 只保留旧 ID 归一；`unit_frame_explanations.cpp:89–141` 为排他工作测量，没有上述结论生产者。此文仍被知识覆盖、研究池和原始研究交付引用，保留有效映射，不修改研究证据或其摘要 |

当前常规帧报告投影上限为五条（`report_conclusions.py:6、61`），并保留既有供给必显规则。该数字属于报告投影，不能冒充 C++ 根因数量上限。原始主根因保存与报告按展示首条聚合是两层契约，不能据报告排序反改原始内核结论。

## 核对后保留的实现与设计

- **应用帧中的 RS 依赖事实保留**：Buffer、事务、渲染阶段和已证明的唤醒／等待依赖不等同于已删除的独立 RS 异常帧生产链。
- **原生优化与资源方案实现保留**：部署仍包含 `unit_optimization_advisor`、`unit_optimization_evidence`、`unit_resource_solution`、`unit_list_solution`、`unit_io_solution` 等组件。未在报告展示不能证明内核删除，不据此删除对应全部研究。
- **M2 诊断账本保留**：`unit_scopes.cpp:1921` 仍调用 `build_presentation_ledger`；同文件 `4794` 拒绝 M5 前的 `mode=on`。M3/M4/M5 仍是未验收目标，不把它们写为当前已实现的呈现／需求判定。
- **非栈标记语义保留**：删除旧 Python 实施文档不改变 C/S/F／异步生命周期与同步函数分开的原生规则，也不丢弃真实同步子调用。
- **既有事实和兼容接口保留**：`unit_lifecycle_facts` 仍适配 scenario_records；FindingRowReader、ReductionFindings 等仍在内核，不能因普通帧改走完成帧发布就将全部相关 ABI 或事实判为已删除。
- **架构契约和 UML 权威源保留**：本次未变更跨语言接口、计算职责或规则，不以文档删除触发新一轮内核迁移。

## 检查与边界

删除引用已从现行导航、契约、迁移及维护记录转到本清理说明，并明确标为旧文档删除说明；不把新的清理记录伪装成旧专项的验收报告。研究交付、审查和 Luna 原始证据保持不变。

检查通过：6 个删除路径均不存在；824 处本地 Markdown 链接扫描未新增断链；现行清理说明、两份修正文档和导航链接可用，54 处既有历史断链未扩大。`git diff --check`、UML JSON 解析、知识登记来源行号及研究／知识登记文件未改动检查均通过。

本轮为文档／设计清理：源码摘要及原生调用链核对属于静态证据；前一轮同部署四类真实数据报告属于运行证据。没有重新构建 C++、执行新性能对照或新增 Linux／4000 份／现场验收，也没有修改内核、Python 业务、知识登记、缓存身份或冻结输出。

回退仅撤销本轮文档修改和删除，保留其他工作树改动；服务无需更新或重启。
