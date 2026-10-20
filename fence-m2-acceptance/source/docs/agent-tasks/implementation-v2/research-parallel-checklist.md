# 并发研究 Agent 派发清单

本清单补齐能力演进的前置知识生产，不是 PerfSage 分布式执行改造。预置 **32 个初始研究专题 + 8 个独立审查会话**，可以按所用工具的额度并行派发；数字来自本轮专题拆分，不是技术上限。14 个活动主角色及4个性能专项工作者负责设计、实现和集成，研究池不争用公共源码文件。不能把大量短提案当成大量已实现能力。

业务目标仅为丢帧、应用启动慢、操作响应慢。绘制为核心，所有能影响这些目标的系统/运行时/资源/业务工作都可进入研究；32题是初始拆分而非穷尽声明。所谓蒸馏，是将研究结论交付为确定性分析代码，文档和JSON提案只是中间产物。

模型分配按用户最新前提“DeepSeek v4.1等价Opus 5”调整：RP01–RP32默认用DeepSeek v4.1，承担完整探索与提案；RG1–RG8用GPT6 Astra独立审查。该等价关系不是独立测评，不继承旧模型的速度假设。研究与审查仍按原始证据和验收判断，不以模型名称或投票判真。

## 人工执行顺序

1. 先执行主清单 G00、K01 与 **R00**：知库冻结现有知识索引、源码版本、待补问题及每专题读写边界；U01的具体分析设计可与研究并行补齐，不是R00前置。已有研究可直接引用，专题只补缺口/新版本/反例。
2. 以下 RP01–RP32 均可建立独立会话并发送。共同依赖 R00 的研究包，互不等待；无可访问公开源码则先核现有材料并交缺来源清单，不触碰内部源码。
3. 八位审查 Agent 可同时建立：先凭问题和原始来源做独立核对，再接研究提案复核。每组4份滚动审，不必等32份齐全。可按负载给单专题新增审查会话，但同一产物只有一个审查owner。
4. 通过提案即时交表中实现负责人，登记原 A00 台账；无需等待全部研究结束。实现 owner 拆到现有 U/M/R/O/S/K/E 任务，不让研究 Agent 擅自改公共内核。
5. 知库合并重复与矛盾、进化关联 gap、验真维护独立工程验收。未证实提案留在研究状态，不能装入在线规则。尚在研究的专题单列，不让一批核心能力的交付等待所有研究清零，也不声称全领域研究完成。

## 统一产物和研究/审查边界

每个研究 Agent 只写 `docs/agent-tasks/implementation-v2/research-deliveries/<RP编号>.md` 和同名 `.json`。这是研究工作包，不是生产可执行配置或既有导入 schema。Markdown 写论证，JSON 使用 `research-proposal-bundle/1`，包含 topic_id、source_snapshot_refs、coverage、proposals、unresolved。每条 proposal 包含稳定 proposal_key、问题/机制/优化动作类型、fixed_source_evidence、current_implementation_refs、required_facts、causal_conditions、counterexamples、version_scope、before_after_behavior、implementation_target、budget_cost、test_cases、missing 和 duplicate_of。没有优化动作也可交事实/匹配/机制提案，不造假凑数。

检索是找来源；阅读全文和控制流才是证据核对。优先使用项目已固定的 AOSP/OpenHarmony/框架源码及官方文档，必要时查公开仓库/官方资料并保存精确版本和引用。社区材料只作线索，不能替代原始依据。公开上游不能证明内部设备兼容；不上传真实 Trace、私有源码、配置或密钥。对于已有材料，明确新增了什么，不重新抄写研究文档。

独立审查的输出为 `research-reviews/<RG编号>.md` 和同名 `.json`。先保存只基于问题/原始证据的独立判断，再接作者提案。给每项 accepted / revise / rejected / needs_evidence，逐项列依据和未决问题；accepted 只代表研究准入，不代表产品正确、方案收益或生产批准。审查者不替作者改提案，不以模型多数票判真；争议交领航/相关owner核对原始证据。

## 研究任务索引

| 任务 | 会话名 | 专题 | 后续实现负责人 |
| --- | --- | --- | --- |
| RP01 | 探帧前 | 输入、消息、动画与帧前工作 | 绘研 A10 |
| RP02 | 探布局 | View、Compose、列表的重复工作 | 绘研 A10 / 开方 A05 |
| RP03 | 探渲染 | UI—RenderThread—HWUI 同步 | 绘研 A10 |
| RP04 | 探合成 | BufferQueue、SF 与实际呈现 | 绘研 A10 / 聚势 A06 |
| RP05 | 探ArkUI | ArkUI 状态更新到布局绘制 | 绘研 A10 |
| RP06 | 探RS | RS 事务、UiFirst 与异步任务 | 绘研 A10 / 聚势 A06 |
| RP07 | 探归还 | OH 队列、Buffer 代次与归还 | 绘研 A10 / 开方 A05 |
| RP08 | 探桥接 | guest、直接 Surface 与多框架桥接 | 绘研 A10 |
| RP09 | 探进程 | AOSP 进程/runtime/ART 初始化 | 启研 A11 |
| RP10 | 探初始化 | 应用生命周期、资源与首屏准备 | 启研 A11 / 开方 A05 |
| RP11 | 探Ability | OH Ability/Session 启动链 | 启研 A11 |
| RP12 | 探首屏 | 启动结束与目标内容可见性 | 启研 A11 / 溯史 A04 |
| RP13 | 探锚点 | 操作锚点、时钟与实例范围 | 对帧 A03 |
| RP14 | 探序列 | 行为序列、插入缺帧和正常基线 | 对帧 A03 |
| RP15 | 探多源 | 同操作跨 Trace 和可比人口 | 对帧 A03 / 溯史 A04 |
| RP16 | 探差异 | 工作次数、成本与等待的差异解释 | 溯史 A04 / 对帧 A03 |
| RP17 | 探重复 | 跨帧同有效输入重复计算 | 聚势 A06 / 开方 A05 |
| RP18 | 探积压 | 前驱任务与生产消费积压 | 聚势 A06 |
| RP19 | 探过期 | 跨操作遗留任务和过期工作 | 聚势 A06 / 开方 A05 |
| RP20 | 探共因 | 跨用例/应用的共同依赖 | 聚势 A06 / 溯史 A04 |
| RP21 | 探改法 | 从机制到实际代码/配置/资源改法 | 开方 A05 |
| RP22 | 探组合 | 多方案互斥、依赖和重复收益 | 开方 A05 / 聚势 A06 |
| RP23 | 探版本 | 源码增量和知识适用性 | 知库 A17 / 进化 A09 |
| RP24 | 探反例 | 独立回放、错误晋升和演进反馈 | 验真 A16 / 进化 A09 |

| RP25 | 探调度 | 调度、CPU供给与实际可运行域 | 绘研 A10 / 启研 A11 |
| RP26 | 探同步 | IPC、锁、FFRT 与同步任务 | 绘研 A10 / 启研 A11 |
| RP27 | 探数据路 | 文件系统、IO、网络与缓存路径 | 绘研 A10 / 开方 A05 |
| RP28 | 探运行时 | GC、编译、类加载与运行时行为 | 启研 A11 / 开方 A05 |
| RP29 | 探内容 | 图像、媒体、网页与其他内容生产 | 绘研 A10 / 开方 A05 |
| RP30 | 探计算 | 数据处理、序列化及通用计算路径 | 绘研 A10 / 开方 A05 |
| RP31 | 探生命周期 | 事件、服务、任务队列与生命周期 | 聚势 A06 / 启研 A11 |
| RP32 | 探响应 | 操作触发到反馈可见的Trace/日志证据 | 启研 A11 / 对帧 A03 |

## RG1：AOSP 绘制链

### RP01 发给「探帧前」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核绘制 独立审查，通过后交 绘研 A10。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探帧前」，本次只做 RP01：输入、消息、动画与帧前工作。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/aosp16-drawing-source-study.md 和 docs/architecture-v1/public-execution-source-map.md，再查实际生产代码和必要原始公开源码。
研究焦点：从输入/消息/动画到本次绘制机会的身份和责任；帧前任务为何影响当前帧，哪些只是时间相邻。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP01.md 和 RP01.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP01、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核绘制」审查。不要自动启动别的专题。
```

### RP02 发给「探布局」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核绘制 独立审查，通过后交 绘研 A10 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探布局」，本次只做 RP02：View、Compose、列表的重复工作。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/aosp16-drawing-source-study.md 和 docs/native-resource-solutions.md，再查实际生产代码和必要原始公开源码。
研究焦点：状态/内容代次、布局/绘制失效及有效输入；区分必要动画、局部更新和冗余全量工作，接续RS2不重做列表策略。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP02.md 和 RP02.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP02、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核绘制」审查。不要自动启动别的专题。
```

### RP03 发给「探渲染」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核绘制 独立审查，通过后交 绘研 A10。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探渲染」，本次只做 RP03：UI—RenderThread—HWUI 同步。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/aosp16-p1-mechanisms.md 和 docs/architecture-v1/render-pipeline-analysis-design.md，再查实际生产代码和必要原始公开源码。
研究焦点：同步依赖、实际消费、工作移位的可行条件与反例；不因postAndWait就断言整段GPU慢。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP03.md 和 RP03.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP03、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核绘制」审查。不要自动启动别的专题。
```

### RP04 发给「探合成」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核绘制 独立审查，通过后交 绘研 A10 / 聚势 A06。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探合成」，本次只做 RP04：BufferQueue、SF 与实际呈现。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/native-buffer-backpressure.md 和 docs/native-buffer-release-solution.md 和 docs/native-layer-presentation.md，再查实际生产代码和必要原始公开源码。
研究焦点：生产/消费/归还/Fence/呈现分别的身份和终点，前帧积压/背压的可核关系；不得把释放者视作整段责任者。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP04.md 和 RP04.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP04、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核绘制」审查。不要自动启动别的专题。
```

### RG1 发给「核绘制」

- [ ] 已建立独立判断　[ ] 已滚动复核本组提案
- 推荐模型：GPT6 Astra。可与研究并行启动，逐份复核；研究专题为 RP01、RP02、RP03、RP04。

```text
项目 F:\Pythonproject\PerfSage。你是独立研究审查 Agent「核绘制」，范围 RG1：AOSP 绘制链，只审 RP01、RP02、RP03、RP04。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md 的统一合同、priority-and-depth.md、design-addendum.md D12–D16 和 R00 对应来源/问题包。先仅凭问题、原始来源及当前代码形成独立判断，保存到 docs/agent-tasks/implementation-v2/research-reviews/RG1.md；此阶段不读取作者提案结论。完成后逐份读取本组 research-deliveries，核对源码版本、身份、因果、不可观测边、反例、当前实现和新方案条件。
每个 proposal_key 给 accepted/revise/rejected/needs_evidence、具体依据、重复/冲突及需补字段。特别拒绝时间相邻当因果、阶段名当改法、正常帧排除出人口、上游位置冒充当前构建修改点、影响量冒充收益。accepted 只代表研究准入，不能批准产品或伪造业务真值。
只追加自己的 RG1.md 与 RG1.json，不改作者提案、源码和冻结基线。每审完一个可用专题立即回复产物与接收owner，交知库去重/登记，不必等本组全部齐；待作者补证时可审其他已到产物。不自动写代码或发布。
```

## RG2：OH 与宿主桥接

### RP05 发给「探ArkUI」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核鸿蒙 独立审查，通过后交 绘研 A10。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探ArkUI」，本次只做 RP05：ArkUI 状态更新到布局绘制。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/arkui-rs-source-study.md，再查实际生产代码和必要原始公开源码。
研究焦点：状态标脏、节点/组件代次、命令生成与实际Trace能力；给重复工作/增量更新的条件和反例。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP05.md 和 RP05.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP05、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核鸿蒙」审查。不要自动启动别的专题。
```

### RP06 发给「探RS」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核鸿蒙 独立审查，通过后交 绘研 A10 / 聚势 A06。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探RS」，本次只做 RP06：RS 事务、UiFirst 与异步任务。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/render-pipeline-mixed-display.md 和 docs/native-guest-rs-link-audit.md，再查实际生产代码和必要原始公开源码。
研究焦点：事务/节点/任务身份、Prepare/处理/缓存/合成边界；同node多任务不得强配。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP06.md 和 RP06.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP06、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核鸿蒙」审查。不要自动启动别的专题。
```

### RP07 发给「探归还」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核鸿蒙 独立审查，通过后交 绘研 A10 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探归还」，本次只做 RP07：OH 队列、Buffer 代次与归还。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/native-buffer-release-solution.md 和 docs/architecture-v1/oh-guest-native-frame-chain.md，再查实际生产代码和必要原始公开源码。
研究焦点：Acquire/Release真实代次、资源最后使用与合法提前归还条件，缺点位给精确要求；保留既有Fence。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP07.md 和 RP07.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP07、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核鸿蒙」审查。不要自动启动别的专题。
```

### RP08 发给「探桥接」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核鸿蒙 独立审查，通过后交 绘研 A10。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探桥接」，本次只做 RP08：guest、直接 Surface 与多框架桥接。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/oh-guest-native-frame-chain.md 和 docs/architecture-v1/oh-flutter-frame-association.md 和 docs/architecture-v1/oh-rnoh-frame-association.md 和 docs/architecture-v1/oh-webview-frame-association.md，再查实际生产代码和必要原始公开源码。
研究焦点：普通OH与guest路径、Flutter/RNOH/ArkWeb实际已知桥接；分入口标出缺边，不以同名函数拼假链。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP08.md 和 RP08.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP08、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核鸿蒙」审查。不要自动启动别的专题。
```

### RG2 发给「核鸿蒙」

- [ ] 已建立独立判断　[ ] 已滚动复核本组提案
- 推荐模型：GPT6 Astra。可与研究并行启动，逐份复核；研究专题为 RP05、RP06、RP07、RP08。

```text
项目 F:\Pythonproject\PerfSage。你是独立研究审查 Agent「核鸿蒙」，范围 RG2：OH 与宿主桥接，只审 RP05、RP06、RP07、RP08。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md 的统一合同、priority-and-depth.md、design-addendum.md D12–D16 和 R00 对应来源/问题包。先仅凭问题、原始来源及当前代码形成独立判断，保存到 docs/agent-tasks/implementation-v2/research-reviews/RG2.md；此阶段不读取作者提案结论。完成后逐份读取本组 research-deliveries，核对源码版本、身份、因果、不可观测边、反例、当前实现和新方案条件。
每个 proposal_key 给 accepted/revise/rejected/needs_evidence、具体依据、重复/冲突及需补字段。特别拒绝时间相邻当因果、阶段名当改法、正常帧排除出人口、上游位置冒充当前构建修改点、影响量冒充收益。accepted 只代表研究准入，不能批准产品或伪造业务真值。
只追加自己的 RG2.md 与 RG2.json，不改作者提案、源码和冻结基线。每审完一个可用专题立即回复产物与接收owner，交知库去重/登记，不必等本组全部齐；待作者补证时可审其他已到产物。不自动写代码或发布。
```

## RG3：启动责任与优化

### RP09 发给「探进程」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核启动 独立审查，通过后交 启研 A11。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探进程」，本次只做 RP09：AOSP 进程/runtime/ART 初始化。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/public-execution-source-map.md 和 docs/external-knowledge-iterations.md，再查实际生产代码和必要原始公开源码。
研究焦点：冷温热分支、JIT/AppImage和真实必要工作；识别可观测的重复或关键同步，不泛化建议关闭JIT。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP09.md 和 RP09.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP09、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核启动」审查。不要自动启动别的专题。
```

### RP10 发给「探初始化」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核启动 独立审查，通过后交 启研 A11 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探初始化」，本次只做 RP10：应用生命周期、资源与首屏准备。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/external-optimization-loop.md 和 docs/native-resource-solutions.md，再查实际生产代码和必要原始公开源码。
研究焦点：初始化/类加载/资源/同步请求的依赖与消费者；延后或并行的正确性和可修改位置。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP10.md 和 RP10.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP10、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核启动」审查。不要自动启动别的专题。
```

### RP11 发给「探Ability」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核启动 独立审查，通过后交 启研 A11。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探Ability」，本次只做 RP11：OH Ability/Session 启动链。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/render-pipeline-source-continuation.md 和 docs/architecture-v1/render-pipeline-source-audit.md，再查实际生产代码和必要原始公开源码。
研究焦点：进程/Ability/Session/窗口的实例桥接、复用、多窗口和首内容；回调不是呈现证明。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP11.md 和 RP11.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP11、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核启动」审查。不要自动启动别的专题。
```

### RP12 发给「探首屏」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核启动 独立审查，通过后交 启研 A11 / 溯史 A04。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探首屏」，本次只做 RP12：启动结束与目标内容可见性。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/content-target-jank-design.md 和 docs/native-layer-presentation.md，再查实际生产代码和必要原始公开源码。
研究焦点：启动结束/首次提交/首帧/fully drawn/实际呈现的不同语义，给起止对比和未完成状态合同。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP12.md 和 RP12.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP12、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核启动」审查。不要自动启动别的专题。
```

### RG3 发给「核启动」

- [] 已建立独立判断　[] 已滚动复核本组提案
- 推荐模型：GPT6 Astra。可与研究并行启动，逐份复核；研究专题为 RP09、RP10、RP11、RP12。

```text
项目 F:\Pythonproject\PerfSage。你是独立研究审查 Agent「核启动」，范围 RG3：启动责任与优化，只审 RP09、RP10、RP11、RP12。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md 的统一合同、priority-and-depth.md、design-addendum.md D12–D16 和 R00 对应来源/问题包。先仅凭问题、原始来源及当前代码形成独立判断，保存到 docs/agent-tasks/implementation-v2/research-reviews/RG3.md；此阶段不读取作者提案结论。完成后逐份读取本组 research-deliveries，核对源码版本、身份、因果、不可观测边、反例、当前实现和新方案条件。
每个 proposal_key 给 accepted/revise/rejected/needs_evidence、具体依据、重复/冲突及需补字段。特别拒绝时间相邻当因果、阶段名当改法、正常帧排除出人口、上游位置冒充当前构建修改点、影响量冒充收益。accepted 只代表研究准入，不能批准产品或伪造业务真值。
只追加自己的 RG3.md 与 RG3.json，不改作者提案、源码和冻结基线。每审完一个可用专题立即回复产物与接收owner，交知库去重/登记，不必等本组全部齐；待作者补证时可审其他已到产物。不自动写代码或发布。
```

## RG4：匹配和数据对比

### RP13 发给「探锚点」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核对比 独立审查，通过后交 对帧 A03。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探锚点」，本次只做 RP13：操作锚点、时钟与实例范围。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/contracts.md 和 docs/architecture-v1/migration.md，再查实际生产代码和必要原始公开源码。
研究焦点：点击/操作/事件锚点可靠性、时钟不确定度、同名不同执行、跨操作排除；不要只凭绝对时间匹配。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP13.md 和 RP13.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP13、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核对比」审查。不要自动启动别的专题。
```

### RP14 发给「探序列」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核对比 独立审查，通过后交 对帧 A03。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探序列」，本次只做 RP14：行为序列、插入缺帧和正常基线。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/contracts.md 和 docs/architecture-v1/README.md，再查实际生产代码和必要原始公开源码。
研究焦点：核对现有匹配代价/特征、歧义与拒绝、保序配对基数；传统模型仅在现有支持和版本合同内建议。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP14.md 和 RP14.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP14、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核对比」审查。不要自动启动别的专题。
```

### RP15 发给「探多源」

- [1] 已发送　[1] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核对比 独立审查，通过后交 对帧 A03 / 溯史 A04。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探多源」，本次只做 RP15：同操作跨 Trace 和可比人口。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/external-optimization-loop.md 和 docs/architecture-v1/contracts.md，再查实际生产代码和必要原始公开源码。
研究焦点：操作多次执行、多Trace分片、目标/基线普通帧人口、去重及抽样；物理身份不跨采集合并。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP15.md 和 RP15.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP15、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核对比」审查。不要自动启动别的专题。
```

### RP16 发给「探差异」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核对比 独立审查，通过后交 溯史 A04 / 对帧 A03。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探差异」，本次只做 RP16：工作次数、成本与等待的差异解释。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/optimization-conclusion-mapping.md 和 docs/architecture-v1/optimization-patterns.md，再查实际生产代码和必要原始公开源码。
研究焦点：同负载工作次数/单位成本/等待结构/冷热状态/长尾；测量变化、知识变化、源码变化独立，给反证。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP16.md 和 RP16.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP16、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核对比」审查。不要自动启动别的专题。
```

### RG4 发给「核对比」

- [ ] 已建立独立判断　[ ] 已滚动复核本组提案
- 推荐模型：GPT6 Astra。可与研究并行启动，逐份复核；研究专题为 RP13、RP14、RP15、RP16。

```text
项目 F:\Pythonproject\PerfSage。你是独立研究审查 Agent「核对比」，范围 RG4：匹配和数据对比，只审 RP13、RP14、RP15、RP16。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md 的统一合同、priority-and-depth.md、design-addendum.md D12–D16 和 R00 对应来源/问题包。先仅凭问题、原始来源及当前代码形成独立判断，保存到 docs/agent-tasks/implementation-v2/research-reviews/RG4.md；此阶段不读取作者提案结论。完成后逐份读取本组 research-deliveries，核对源码版本、身份、因果、不可观测边、反例、当前实现和新方案条件。
每个 proposal_key 给 accepted/revise/rejected/needs_evidence、具体依据、重复/冲突及需补字段。特别拒绝时间相邻当因果、阶段名当改法、正常帧排除出人口、上游位置冒充当前构建修改点、影响量冒充收益。accepted 只代表研究准入，不能批准产品或伪造业务真值。
只追加自己的 RG4.md 与 RG4.json，不改作者提案、源码和冻结基线。每审完一个可用专题立即回复产物与接收owner，交知库去重/登记，不必等本组全部齐；待作者补证时可审其他已到产物。不自动写代码或发布。
```

## RG5：新机会发现

### RP17 发给「探重复」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核跨帧 独立审查，通过后交 聚势 A06 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探重复」，本次只做 RP17：跨帧同有效输入重复计算。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/optimization-patterns.md 和 docs/native-resource-solutions.md，再查实际生产代码和必要原始公开源码。
研究焦点：以对象生命周期/内容代次/目标/消费者建立真实重复，给缓存/合并/增量更新前提及副作用反例。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP17.md 和 RP17.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP17、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核跨帧」审查。不要自动启动别的专题。
```

### RP18 发给「探积压」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核跨帧 独立审查，通过后交 聚势 A06。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探积压」，本次只做 RP18：前驱任务与生产消费积压。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/native-buffer-backpressure.md 和 docs/architecture-v1/external-optimization-loop.md，再查实际生产代码和必要原始公开源码。
研究焦点：同queue/task/buffer显式依赖与积压传递，正常短突发反例，多受害帧单责任计量。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP18.md 和 RP18.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP18、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核跨帧」审查。不要自动启动别的专题。
```

### RP19 发给「探过期」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核跨帧 独立审查，通过后交 聚势 A06 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探过期」，本次只做 RP19：跨操作遗留任务和过期工作。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/optimization-patterns.md 和 docs/architecture-v1/external-optimization-loop.md，再查实际生产代码和必要原始公开源码。
研究焦点：同执行的请求/目标代次、订阅和取消，仍有消费者/必要清理反例；不把后台任务一律判无效。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP19.md 和 RP19.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP19、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核跨帧」审查。不要自动启动别的专题。
```

### RP20 发给「探共因」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核跨帧 独立审查，通过后交 聚势 A06 / 溯史 A04。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探共因」，本次只做 RP20：跨用例/应用的共同依赖。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/optimization-patterns.md 和 docs/architecture-v1/optimization-conclusion-mapping.md，再查实际生产代码和必要原始公开源码。
研究焦点：共同服务/资源/组件身份与不同负载，区分同机制聚类、共享修改点和共同物理瓶颈；避免同时间卡顿即因果。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP20.md 和 RP20.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP20、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核跨帧」审查。不要自动启动别的专题。
```

### RG5 发给「核跨帧」

- [ ] 已建立独立判断　[ ] 已滚动复核本组提案
- 推荐模型：GPT6 Astra。可与研究并行启动，逐份复核；研究专题为 RP17、RP18、RP19、RP20。

```text
项目 F:\Pythonproject\PerfSage。你是独立研究审查 Agent「核跨帧」，范围 RG5：新机会发现，只审 RP17、RP18、RP19、RP20。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md 的统一合同、priority-and-depth.md、design-addendum.md D12–D16 和 R00 对应来源/问题包。先仅凭问题、原始来源及当前代码形成独立判断，保存到 docs/agent-tasks/implementation-v2/research-reviews/RG5.md；此阶段不读取作者提案结论。完成后逐份读取本组 research-deliveries，核对源码版本、身份、因果、不可观测边、反例、当前实现和新方案条件。
每个 proposal_key 给 accepted/revise/rejected/needs_evidence、具体依据、重复/冲突及需补字段。特别拒绝时间相邻当因果、阶段名当改法、正常帧排除出人口、上游位置冒充当前构建修改点、影响量冒充收益。accepted 只代表研究准入，不能批准产品或伪造业务真值。
只追加自己的 RG5.md 与 RG5.json，不改作者提案、源码和冻结基线。每审完一个可用专题立即回复产物与接收owner，交知库去重/登记，不必等本组全部齐；待作者补证时可审其他已到产物。不自动写代码或发布。
```

## RG6：可执行方案和演进质量

### RP21 发给「探改法」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核方案 独立审查，通过后交 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探改法」，本次只做 RP21：从机制到实际代码/配置/资源改法。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/native-optimization-advice.md 和 docs/architecture-v1/optimization-patterns.md 和 docs/architecture-v1/optimization-conclusion-mapping.md，再查实际生产代码和必要原始公开源码。
研究焦点：盘点现有配方和86模式缺口，逐项动作、前后行为、条件/反例、实际位置与upstream reference分开；不按模式数凑建议。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP21.md 和 RP21.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP21、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核方案」审查。不要自动启动别的专题。
```

### RP22 发给「探组合」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核方案 独立审查，通过后交 开方 A05 / 聚势 A06。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探组合」，本次只做 RP22：多方案互斥、依赖和重复收益。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/optimization-patterns.md 和 docs/architecture-v1/external-optimization-loop.md，再查实际生产代码和必要原始公开源码。
研究焦点：同修改前像/工作实例、缓存与生命周期/异步顺序等组合风险；可共存未知不能当可组合。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP22.md 和 RP22.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP22、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核方案」审查。不要自动启动别的专题。
```

### RP23 发给「探版本」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核方案 独立审查，通过后交 知库 A17 / 进化 A09。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探版本」，本次只做 RP23：源码增量和知识适用性。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/README.md 和 docs/source-workspace-research.md，再查实际生产代码和必要原始公开源码。
研究焦点：固定源码/代码发射/版本映射变化如何触发定向重研究，公开与内部访问域隔离，未变blob不全量重复。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP23.md 和 RP23.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP23、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核方案」审查。不要自动启动别的专题。
```

### RP24 发给「探反例」

- [ ] 已发送　[ ] 已收到研究产物　[ ] 已经独立审查
- 推荐模型：GPT6 Astra；需要源码控制流、机制反例和可实现条件推导。纯来源索引/字段整理可另交 Flash，但不能以其整理产物替代本任务的机制核验。
- 等待：R00 对应研究包。交给：核方案 独立审查，通过后交 验真 A16 / 进化 A09。

```text
项目 F:\Pythonproject\PerfSage。你是研究 Agent「探反例」，本次只做 RP24：独立回放、错误晋升和演进反馈。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md 的统一产物合同，以及 design-addendum.md D12–D16。读取 R00 交接中本专题固定来源/问题包；优先核对 docs/architecture-v1/contracts.md 和 docs/architecture-v1/optimization-patterns.md 和 docs/architecture-v1/README.md，再查实际生产代码和必要原始公开源码。
研究焦点：分析/匹配/机会/方案各类反例与未标注边界、正确性和兼容分评、制品摘要与批准失效；不读开发结论生成标准答案。
先列已有可靠结论和真正缺口，固定 repository/commit/blob/位置，核对实际控制流/点位发射和本项目消费者；区分源码可发生、本次可观测、假设与未知。产出可证伪的事实/机制/匹配或优化提案，给必要条件、反例、缺事实、实际C++落点和正反测试，不只写检索综述。不要求发明新结论，已有能力充分时给证据与不必重复开发结论。
只写 docs/agent-tasks/implementation-v2/research-deliveries/RP24.md 和 RP24.json，遵守 research-proposal-bundle/1 研究合同，不编辑产品源码、共享知识、台账、冻结基线或其他Agent产物。不使用真实Trace或私密资料，不调用内网LLM，不执行发布。
最终回复：RP24、固定来源、提案清单、与已有能力的增量、证据/反例、缺口、产物路径，交「核方案」审查。不要自动启动别的专题。
```

### RG6 发给「核方案」

- [ ] 已建立独立判断　[ ] 已滚动复核本组提案
- 推荐模型：GPT6 Astra。可与研究并行启动，逐份复核；研究专题为 RP21、RP22、RP23、RP24。

```text
项目 F:\Pythonproject\PerfSage。你是独立研究审查 Agent「核方案」，范围 RG6：可执行方案和演进质量，只审 RP21、RP22、RP23、RP24。
完整阅读 AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md 的统一合同、priority-and-depth.md、design-addendum.md D12–D16 和 R00 对应来源/问题包。先仅凭问题、原始来源及当前代码形成独立判断，保存到 docs/agent-tasks/implementation-v2/research-reviews/RG6.md；此阶段不读取作者提案结论。完成后逐份读取本组 research-deliveries，核对源码版本、身份、因果、不可观测边、反例、当前实现和新方案条件。
每个 proposal_key 给 accepted/revise/rejected/needs_evidence、具体依据、重复/冲突及需补字段。特别拒绝时间相邻当因果、阶段名当改法、正常帧排除出人口、上游位置冒充当前构建修改点、影响量冒充收益。accepted 只代表研究准入，不能批准产品或伪造业务真值。
只追加自己的 RG6.md 与 RG6.json，不改作者提案、源码和冻结基线。每审完一个可用专题立即回复产物与接收owner，交知库去重/登记，不必等本组全部齐；待作者补证时可审其他已到产物。不自动写代码或发布。
```

## 规模继续扩大时

R00 可按具体 repository/commit、已确认调用链切片或反例族继续拆题，使用 RPxx 子编号和独占文件；共享上下游接口由原研究owner合并。不要把同一问题原封不动发给几十人重复搜索，也不要机械按文件数拆断因果链。可用并发量由实际模型/网络/机器额度决定；批次内来源固定，检索结果复用。新增研究会话不意味着允许新增产品子系统或扩大到功耗/内存独立业务。

## RG7：系统及运行时共同机制

### RP25 发给「探调度」

- [ ] 已发送　[ ] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核系统，实现交绘研 A10 / 启研 A11。

```text
项目 F:\Pythonproject\PerfSage。你是「探调度」，只执行研究任务RP25：调度、CPU供给与实际可运行域。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/optimization-conclusion-mapping.md 和 docs/architecture-v1/contracts.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：丢帧/启动/响应关键线程的就绪、调度、频率、亲和及负载；区分相关性/供给不足与真实可控条件，不建功耗平台。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP25.md和RP25.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP25产物/增量/缺口给「核系统」审查，通过后由绘研 A10 / 启研 A11写确定性代码并验收。
```

### RP26 发给「探同步」

- [ ] 已发送　[ ] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核系统，实现交绘研 A10 / 启研 A11。

```text
项目 F:\Pythonproject\PerfSage。你是「探同步」，只执行研究任务RP26：IPC、锁、FFRT 与同步任务。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/optimization-conclusion-mapping.md 和 docs/architecture-v1/public-execution-source-map.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：Binder/锁对象与owner/FFRT任务生命周期和等待依赖；核对完整身份、唤醒边和必要同步，不能futex名即判锁。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP26.md和RP26.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP26产物/增量/缺口给「核系统」审查，通过后由绘研 A10 / 启研 A11写确定性代码并验收。
```

### RP27 发给「探数据路」

- [ ] 已发送　[ ] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核系统，实现交绘研 A10 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是「探数据路」，只执行研究任务RP27：文件系统、IO、网络与缓存路径。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/native-resource-solutions.md 和 docs/architecture-v1/optimization-patterns.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：资源访问/数据加载如何延迟三类目标，文件和请求身份、缓存一致性/重复访问、请求与消费者；Trace与日志联合条件。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP27.md和RP27.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP27产物/增量/缺口给「核系统」审查，通过后由绘研 A10 / 开方 A05写确定性代码并验收。
```

### RP28 发给「探运行时」

- [ ] 已发送　[ ] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核系统，实现交启研 A11 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是「探运行时」，只执行研究任务RP28：GC、编译、类加载与运行时行为。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/public-execution-source-map.md 和 docs/architecture-v1/optimization-conclusion-mapping.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：AOSP/OH实际运行时的分配/GC/编译/装载及应用必要工作；区分STW/并发工作/重复触发和首屏关键路径。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP28.md和RP28.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP28产物/增量/缺口给「核系统」审查，通过后由启研 A11 / 开方 A05写确定性代码并验收。
```

### RG7 发给「核系统」

- [ ] 独立判断已保存　[ ] 已滚动复核
- 模型：GPT6 Astra；本组RP25、RP26、RP27、RP28。

```text
项目F:\Pythonproject\PerfSage。你是独立研究审查「核系统」，范围RG7：系统及运行时共同机制，只审RP25、RP26、RP27、RP28。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md统一合同、priority-and-depth.md及D12–D16。先凭R00问题包、原始来源与实际代码做独立核对，保存research-reviews/RG7.md，再读本组作者提案，避免先接受其结论。
逐proposal_key给accepted/revise/rejected/needs_evidence及原始依据、反例/缺口/重复冲突，确认服务丢帧/启动慢/响应慢且可转确定性代码。源码存在不证明本次发生，时间近邻不证明因果，解释不等于方案，影响不等于收益。accepted只代表研究准入，不是产品正确或发布批准。
只追加docs/agent-tasks/implementation-v2/research-reviews/RG7.md和RG7.json，不改作者文件/产品代码/冻结基线。每审完可用提案立即交知库与对应实现owner，不必等全部研究到齐；争议给精确证据，不以投票决定。
```

## RG8：业务工作与响应链

### RP29 发给「探内容」

- [1] 已发送　[1] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核响应，实现交绘研 A10 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是「探内容」，只执行研究任务RP29：图像、媒体、网页与其他内容生产。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/aosp-content-update-paths.md 和 docs/native-resource-solutions.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：解码/上传/媒体/网页内容更新的工作量、缓存、目标内容和真实消费者，如何影响帧/首屏/交互；不要独立扩成媒体产品。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP29.md和RP29.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP29产物/增量/缺口给「核响应」审查，通过后由绘研 A10 / 开方 A05写确定性代码并验收。
```

### RP30 发给「探计算」

- [1] 已发送　[1] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核响应，实现交绘研 A10 / 开方 A05。

```text
项目 F:\Pythonproject\PerfSage。你是「探计算」，只执行研究任务RP30：数据处理、序列化及通用计算路径。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/optimization-patterns.md 和 docs/architecture-v1/optimization-conclusion-mapping.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：集合/数据结构/序列化/查询/事务/加密等可观测应用和系统工作，工作规模/次数/单位成本与业务依赖，按三类延迟目标筛选。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP30.md和RP30.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP30产物/增量/缺口给「核响应」审查，通过后由绘研 A10 / 开方 A05写确定性代码并验收。
```

### RP31 发给「探生命周期」

- [1] 已发送　[1] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核响应，实现交聚势 A06 / 启研 A11。

```text
项目 F:\Pythonproject\PerfSage。你是「探生命周期」，只执行研究任务RP31：事件、服务、任务队列与生命周期。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/external-optimization-loop.md 和 docs/architecture-v1/optimization-patterns.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：通知/定时器/后台任务/订阅/页面生命周期对当前操作的影响，必要清理和消费者反例，目标代次与取消语义。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP31.md和RP31.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP31产物/增量/缺口给「核响应」审查，通过后由聚势 A06 / 启研 A11写确定性代码并验收。
```

### RP32 发给「探响应」

- [1] 已发送　[1] 已交研究　[ ] 已独立审查
- 模型：GPT6 Astra。等待R00对应研究包；审查交核响应，实现交启研 A11 / 对帧 A03。

```text
项目 F:\Pythonproject\PerfSage。你是「探响应」，只执行研究任务RP32：操作触发到反馈可见的Trace/日志证据。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/README.md、priority-and-depth.md、research-parallel-checklist.md统一合同及design-addendum.md D12–D16。读取R00固定来源包；先核对docs/architecture-v1/content-target-jank-design.md 和 docs/architecture-v1/contracts.md 和 docs/architecture-v1/external-optimization-loop.md及实际生产代码，再检索必要原始公开源码/官方文档。
重点：用户输入/请求→处理与等待→结果就绪→实际可见反馈；跨Trace/日志实例与时钟、缺终点下界、流畅但慢响应；把专家排查步骤转成可执行事实查询和判定。全部结论服务丢帧/启动慢/操作响应慢。把强Agent的排查方法落实为可编程的事实查询、条件、排除、停止条件与优化条件，不只总结性能术语。固定源码版本/点位/控制流与日志语义，区分已观测/仅源码可能/未知。复用已有研究和代码，明确新提案的增量，已有能力充分可提供证据结项。
只写docs/agent-tasks/implementation-v2/research-deliveries/RP32.md和RP32.json，遵守research-proposal-bundle/1。每提案有原始依据、适用版本、required_facts、机制/动作条件、反例、实际C++落点、正反测试、成本和缺口；无证据不凑规则。
不写共享源码/台账/其他Agent文件，不访问真实Trace/私有源码/配置，不自动发布。最后交RP32产物/增量/缺口给「核响应」审查，通过后由启研 A11 / 对帧 A03写确定性代码并验收。
```

### RG8 发给「核响应」

- [1] 独立判断已保存　[ ] 已滚动复核
- 模型：GPT6 Astra；本组RP29、RP30、RP31、RP32。

```text
项目F:\Pythonproject\PerfSage。你是独立研究审查「核响应」，范围RG8：业务工作与响应链，只审RP29、RP30、RP31、RP32。
完整阅读AGENTS.md、docs/agent-tasks/implementation-v2/research-parallel-checklist.md统一合同、priority-and-depth.md及D12–D16。先凭R00问题包、原始来源与实际代码做独立核对，保存research-reviews/RG8.md，再读本组作者提案，避免先接受其结论。
逐proposal_key给accepted/revise/rejected/needs_evidence及原始依据、反例/缺口/重复冲突，确认服务丢帧/启动慢/响应慢且可转确定性代码。源码存在不证明本次发生，时间近邻不证明因果，解释不等于方案，影响不等于收益。accepted只代表研究准入，不是产品正确或发布批准。
只追加docs/agent-tasks/implementation-v2/research-reviews/RG8.md和RG8.json，不改作者文件/产品代码/冻结基线。每审完可用提案立即交知库与对应实现owner，不必等全部研究到齐；争议给精确证据，不以投票决定。
```

