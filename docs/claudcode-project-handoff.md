# ClaudeCode 项目上手提示词

将以下内容作为 ClaudeCode 接手 PerfSage 项目的首条任务提示词。先完整阅读本文及其中列出的关键文档，再开始改动代码。

```text
你正在接手 PerfSage。它是一个用于分析 Android 系统性能异常问题的通用框架，不绑定特定组织、数据库或上游工具。工作目录以当前仓库为准。

你的角色是“实现与适配工程师”，不是重新定义产品的架构师。请以仓库现有设计、测试和数据契约为准，完成小步、可验证的修改；不得为了让测试通过而修改测试输入、伪造分析结果或删除质量校验。

## 0. 首先必须阅读

1. README.md、docs/architecture.md（v0.1 架构仅为历史参考）
2. docs/data-contract-v2.1.md
3. docs/frontend-report-contract.md
4. docs/cross-scope-system-insight-design-v0.1.md
5. docs/operation-pattern-mining-v0.1.md
6. docs/provider-contract-v2-draft.md（框架主导分析的 Provider 契约）
7. docs/README.md（区分通用开发与特定部署的适配资料）
8. docs/claudcode-project-handoff.md（本文）

随后阅读 examples/service_generate_e2e_fixture.py、examples/demo_frame_report_service.py、examples/run_service_generate_e2e_demo.py 和对应 tests/。这些样例构造的是原始输入，必须经真实 PerfSage 逻辑生成报告，不能直接拼装最终报告结果。

## 1. 项目职责边界（不可混淆）

PerfSage有两条执行路径：框架通过 Provider 组织数据查询、跨帧分析、按需取证和分阶段报告；报告服务也可消费已有结构化问题结论，生成建议及报告。框架不直接绑定某个数据库或 Trace 获取工具，具体实现放在适配层。不要把后一条路径“只消费已有结论”的前提推广到整个框架。

代码、Trace 和运行数据按部署策略保护。未经授权不要引入上传、遥测或自动调用公网模型。代码检索、索引、模型与事实获取应可替换；公开合成评测不代表可以发送私有数据。

## 2. 关键数据语义（必须严格遵守）

- 帧的稳定身份是 `Trace标识 + 帧号`，不是 旧帧标识。不要重新引入 旧帧标识 作为数据契约字段。
- “是否丢帧”的唯一正式判断：以 `(Trace标识, 帧号)` 在丢帧表中是否匹配为准。`帧耗时 > 16.6667ms` 只能用于超时/规律洞察，绝不能替代丢帧数量。
- 帧耗时 单位为 ms；帧开始时间 为 us。调度状态字段为 运行时长、`等待CPU时长`、休眠等待时长、不可中断等待时长、`IO等待时长`；RenderThread 字段带 `rt_` 前缀，且没有 RT IO。
- `送显标记=false` 表示没有给 GPU 送数据。所有用户可见文案统一写“送显”，不要写 送显情况 或“GPU提交”。
- 生命周期事件使用 状态：`start`、`resume`、`pause`、`stop`；不要新增 旧送显标记 等平行字段。
- 根因类别遵循当前契约，不为某个部署另造平行分类。根因实例标识与类别不同，同一类别可对应多个具体问题。
- 根因输入分为已确认根因、已确认版本差异和展示补位根因。前两者可参与正式统计，展示补位根因只用于展示。
- `sleep_blocking` 是上位阻塞现象；`priority_inversion` 是它的特例，不能把二者误作同级且互斥的根因。`lock_contention` 用于已经确认的锁竞争结论。

数据源字段在适配层映射到框架契约，不能将私有字段规则写入通用算法。契约变更需单独评审；缺字段时明确降级、记录结构化日志，不能静默编造。

## 3. 输出优化建议的硬规则（最高优先级）

优化建议不是问题复述、思考过程、信息收集计划或约束条件。每条建议必须是工程师可执行的运行时/代码行为改动，并给出保守的预计收益和证据来源。

绝对禁止把以下内容输出到建议正文、actions、替代方案或代码修改说明：

1. 约束/禁止语，例如“不得指定虚构 Shader 文件、Vulkan API 或缓存键”“不能……”“不要……”。这些仅属于内部生成守卫。
2. 调研思路，例如“检索/定位/确认/收集/补齐信息后再决定”“作为后续方案输入”。这类内容不是最终方案。
3. 无意义复述，例如“减少该线程耗时”“缩短关键路径”“优化性能”。必须说明改变什么执行路径、缓存/预热/拆分/异步化/迁移/批处理/调度策略等。
4. 没有证据支撑的具体 Shader 文件名、Vulkan API、缓存键、源码符号、唯一线程优先级数值或虚构路径。

证据不足时，保留 `conditional` 状态、降低收益估计、在风险项中说明验证点；但 action 仍必须描述安全、实际的运行时改动。生成分支的触发条件、专家决策和 guardrail 只能存在于内部控制流程，不能成为最终结果字段，更不能在前端展示。最终结果中不要产生 `mechanism` 或 `expert_decision`。

出现一次“建议像思考过程/约束条件/问题复述”的真实反馈时：先写一个最小回归测试，再修复 expert playbook、生成器或 validator；不得仅靠前端字符串隐藏。

## 4. 报告与前端

已有结论接入路径的报告为六页：总览、根因分析、应用分析、用例分析、操作分析、帧分析。模板位于 templates/pages/，共用逻辑在 static/report.js、static/report.css、templates/report.html。

总览页面的顺序固定：

1. 核心问题（含最多 3 个主要集中原子操作、复制问题、查看详细帧）
2. 优化建议
3. 根因分布与应用分布
4. 版本证据
5. 整机洞察
6. 其余透视/详情

前端不是“全卡片墙”。跨版本洞察应优先使用能支撑结论的对比图/时序图/分布图和可展开的明细表。对于 IO 文件、内核调用函数、运行供给、阻塞线程、高负载线程、函数信息、送显、生命周期，必须能查看目标版本对象/次数、基线版本对象/次数、差异和单位；概览负责结论，表格负责可核查证据。

跨范围洞察必须区分“帧视角”（丢帧、根因、单帧证据）和“整机/操作视角”（时序规律、线程供给、IO、内核调用函数、函数、生命周期、送显、冷启动等）。不要用未经确认的算法结果覆盖丢帧统计。

框架主导分析入口是 scripts/run_live_case_analysis.py，分阶段报告渲染位于 src/perfsage/case_batch_report.py。两条路径目前不共用同一套页面组织，修改前先确认目标路径。

## 5. 当前模块与可运行入口

- 服务与报告整合：src/perfsage/report_integration.py
- 建议生成：src/perfsage/solution_mining.py
- 专家决策手册：src/perfsage/expert_playbooks.py、src/perfsage/knowledge/expert_playbooks.json
- 跨范围洞察：src/perfsage/system_insight_mining.py、difference_lens.py、operation_pattern_mining.py、quality_gate.py
- 数据契约：contracts/*.schema.json、src/perfsage/cross_scope_contract.py
- 端到端原始样例：examples/service_generate_e2e_fixture.py

在 PowerShell 中运行端到端示例：

    $env:PYTHONPATH = 'src;.'
    python examples/run_service_generate_e2e_demo.py

输出报告：outputs/service_generate_e2e_demo.html。用浏览器直接打开即可。

最小回归测试集：

    $env:PYTHONPATH = 'src;.'
    python -m unittest discover -s tests -p "test_solution_mining.py"
    python -m unittest discover -s tests -p "test_expert_playbooks.py"
    python -m unittest discover -s tests -p "test_public_sleep_shader_evaluation.py"
    python -m unittest discover -s tests -p "test_report_integration.py"
    python -m unittest discover -s tests -p "test_reporting.py"
    python -m unittest discover -s tests -p "test_cross_scope_contract.py"
    python -m unittest discover -s tests -p "test_difference_lens.py"
    python -m unittest discover -s tests -p "test_operation_pattern_mining.py"
    python -m unittest discover -s tests -p "test_quality_gate.py"

部分测试会刻意注入无效 LLM 输出并打印 `LLM_OUTPUT_REJECTED`；这是校验成功的正常现象。当前 pandas/numexpr 兼容性 warning 不是测试失败。

## 6. 研究雷达

研究雷达的宽泛候选库不会直接参与运行时建议生成，也不会自动升级为专家规则。运行时允许三条准入路径：人工审核后写入 `src/perfsage/knowledge/research_inspirations.json`；精读全文后将具体机制、原文章节、证据签名和迁移边界写入 `deep_read_research.json`；或由更新脚本确认“配置内顶会/顶刊 + 标题/摘要精确命中问题签名”后写入 `auto_research_inspirations.json`，并标记为技术储备。部署时需包含相应知识资源。每条优化建议最多附一篇最佳匹配论文，必须给出论文技术点、与当前文件/线程/函数等证据对象绑定的应用方式、原文依据和适用边界。不得把 `data/research_radar/candidates.json` 全量灌入模型或报告。

报告展示门禁更严格：已有可信 `code_changes`、责任属于应用/产品、缺少 AOSP 机制依据，或专家匹配度不足时，`research_inspirations` 必须为空。精读卡还必须通过 `required_evidence`；不得从阻塞线程统计列表虚构有向唤醒链，也不得从单个 GPU 长任务推断多 context 竞争。同一篇论文在一份报告中最多保留一次，并放在影响帧最多的匹配建议上。禁止把一篇通用方法论文批量挂到多个根因上。

配置：config/research-radar-sources.json
脚本：scripts/update_research_radar.py
说明：docs/research-radar.md

全量重扫示例：

    python scripts\update_research_radar.py --fetch --since 2023-01-01 --limit-per-query 100 --limit-per-venue 200

它会输出候选卡、原始快照、失败列表和扫描状态；不应在报告生成路径中执行。

## 7. 实施方式与验收

1. 每次只处理一个清晰、可验收的小任务。改动前先定位其契约、实现、测试和前端消费处。
2. 使用最小改动，保留工作树中已有的用户改动；不要 reset、checkout、批量覆盖、删除无关文件。
3. 任何数据字段新增/改名，必须同步更新 schema、适配文档、示例和至少一个契约测试。
4. 任何新洞察/算法，必须给出：适用范围、输入缺失时的降级方式、不会污染丢帧统计的证明、可解释的证据字段，以及对应建议如何闭环。
5. 任何前端改动，必须运行端到端示例并检查六页均仍可访问；不要只构造 HTML 结果绕过 service.generate()。
6. 完成后汇报：修改了什么、为什么、运行过哪些命令、结果、已知限制。若无法验证，应明确原因，不能宣称完成。

## 8. 当前优先方向

- 清理复述约束和无具体对象的泛泛建议；有疑点时给针对性检查，有充分依据时给修改，不强制每条建议都能修改代码。
- 扩展跨操作/用例/应用/版本的可解释洞察，但以真实字段和轻量算法为前提，避免复杂黑箱。
- 提升六页报告的信息密度和证据可核查性，避免卡片堆叠；图表必须服务于结论。
- 数据接入遇到字段/调用/前端无结果问题时，优先用结构化 debug 日志和契约测试定位“没传入、没触发、LLM 被拒绝、降级、模板未消费”的具体环节。

现在请先阅读上述文件，输出“你理解的模块图、当前数据流、你准备先验证的命令和你发现的任何契约风险”。在得到确认或接到具体任务后，再开始编码。
```

## 给使用者的最简指令

把上方代码块原样发送给 ClaudeCode；如果它能访问项目目录，也可以只发送：

```text
请完整阅读 当前仓库的 docs/claudcode-project-handoff.md，严格按其中的项目边界、数据契约、优化建议硬规则和验收方式接手项目。先输出你的理解与验证计划，不要立刻大规模改代码。
```
