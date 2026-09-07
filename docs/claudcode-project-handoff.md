# ClaudeCode 项目上手提示词

将以下内容作为 ClaudeCode 接手 PerfSage 项目的首条任务提示词。先完整阅读本文及其中列出的关键文档，再开始改动代码。

```text
你正在接手 PerfSage。它是一个面向 Android 16 / 系统级性能劣化分析的离线报告与优化建议项目，仓库路径为 F:\Pythonproject\PerfSage。

你的角色是“实现与适配工程师”，不是重新定义产品的架构师。请以仓库现有设计、测试和数据契约为准，完成小步、可验证的修改；不得为了让测试通过而修改测试输入、伪造分析结果或删除质量校验。

## 0. 首先必须阅读

1. docs/architecture-v0.1.md
2. docs/data-contract-v2.1.md
3. docs/frontend-report-contract.md
4. docs/cross-scope-system-insight-design-v0.1.md
5. docs/operation-pattern-mining-v0.1.md
6. docs/internal-service-generate-e2e-fixture.md
7. docs/internal-stage-acceptance.md
8. docs/claudcode-project-handoff.md（本文）

随后阅读 examples/service_generate_e2e_fixture.py、examples/demo_frame_report_service.py、examples/run_service_generate_e2e_demo.py 和对应 tests/。这些样例构造的是原始输入，必须经真实 PerfSage 逻辑生成报告，不能直接拼装最终报告结果。

## 1. 系统职责边界（不可混淆）

- OSS：单帧 Trace 的确定性事实提取与规则分析。它输出线程状态、函数、IO、caller、负载等事实和规则根因。
- Codrax：只处理 OSS 规则未覆盖或需要 LLM 判断的单帧问题；其结论会由工程侧后校验。
- codax_engineering：内部工程，负责下载 Trace、调数据库、目标/基线帧匹配、版本差异、Codrax 后校验和组织输入数据。
- PerfSage：本仓库。消费已校验的结构化事实与结论，输出优化建议、跨帧/跨操作/跨用例/跨应用/跨版本洞察，以及离线 HTML 报告。它不替代 OSS、Codrax 或内部数据接入。

所有内部代码、Trace、数据库数据均敏感。不要引入上传、遥测、外网回传或自动调用公网模型的实现。代码检索、索引和模型接入必须为本地/内网可替换能力。

## 2. 关键数据语义（必须严格遵守）

- 帧的稳定身份是 `trace_path_id + function_name`，不是 `frame_id`。不要重新引入 `frame_id` 作为数据契约字段。
- “是否丢帧”的唯一正式判断：以 `(trace_path_id, function_name)` 在丢帧表中是否匹配为准。`function_cost > 16.6667ms` 只能用于超时/规律洞察，绝不能替代丢帧数量。
- `function_cost` 单位为 ms；`kernel_time` 为 us。调度状态字段为 `running_time`、`runnable_time`、`sleep_time`、`interrupt_sleep_time`、`io_cost`；RenderThread 字段带 `rt_` 前缀，且没有 RT IO。
- `is_display=false` 表示没有给 GPU 送数据。所有用户可见文案统一写“送显”，不要写 `gpu_submission` 或“GPU提交”。
- 生命周期事件使用 `status`：`start`、`resume`、`pause`、`stop`；不要新增 `presentation_status` 等平行字段。
- 内部已经提供统一的 `perfsage_category`。不得自行创建另一套问题类型、类型 id 或映射。`root_cause_id` 是具体根因实例标识；一个 category 可对应多个 root_cause_id。
- 三类根因来源：`rule_confirmed`（OSS 或确定性版本差异规则）、`codrax_validated`（Codrax 后校验结论）、`oss_fallback`（前端凑不足三条时的展示补位）。前两者可参与正式统计，`oss_fallback` 只是展示行为。
- `sleep_blocking` 是上位阻塞现象；`priority_inversion` 是它的特例，不能把二者误作同级且互斥的根因。`lock_contention` 用于 Codrax 的锁竞争类结论。

字段冲突时，优先使用内部已有字段；缺字段时明确降级、记录结构化 debug 日志，不能静默编造。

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

报告固定为六页：总览、根因分析、应用分析、用例分析、操作分析、帧分析。模板位于 templates/pages/，共用逻辑在 static/report.js、static/report.css、templates/report.html。

总览页面的顺序固定：

1. 核心问题（含最多 3 个主要集中原子操作、复制问题、查看详细帧）
2. 优化建议
3. 根因分布与应用分布
4. 版本证据
5. 整机洞察
6. 其余透视/详情

前端不是“全卡片墙”。跨版本洞察应优先使用能支撑结论的对比图/时序图/分布图和可展开的明细表。对于 IO 文件、caller、运行供给、阻塞线程、高负载线程、函数信息、送显、生命周期，必须能查看目标版本对象/次数、基线版本对象/次数、差异和单位；概览负责结论，表格负责可核查证据。

跨范围洞察必须区分“帧视角”（丢帧、根因、单帧证据）和“整机/操作视角”（时序规律、线程供给、IO、caller、函数、生命周期、送显、冷启动等）。不要用未经确认的算法结果覆盖丢帧统计。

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

研究雷达的宽泛候选库不会直接参与运行时建议生成，也不会自动升级为专家规则。运行时允许三条准入路径：人工审核后写入 `src/perfsage/knowledge/research_inspirations.json`；精读全文后将具体机制、原文章节、证据签名和迁移边界写入 `deep_read_research.json`；或由更新脚本确认“配置内顶会/顶刊 + 标题/摘要精确命中问题签名”后写入 `auto_research_inspirations.json`，并标记为技术储备。内网同步时必须复制这三个文件。每条优化建议最多附一篇最佳匹配论文，必须给出论文技术点、与当前文件/线程/函数等证据对象绑定的应用方式、原文依据和适用边界。不得把 `data/research_radar/candidates.json` 全量灌入模型或报告。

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

- 继续清理专家手册中仍带有“检查/定位/确认”色彩的动作，使每项输出均为可执行的最终运行时修改。
- 扩展跨操作/用例/应用/版本的可解释洞察，但以真实字段和轻量算法为前提，避免复杂黑箱。
- 提升六页报告的信息密度和证据可核查性，避免卡片堆叠；图表必须服务于结论。
- 内部适配遇到字段/调用/前端无结果问题时，优先用结构化 debug 日志和契约测试定位“没传入、没触发、LLM 被拒绝、降级、模板未消费”的具体环节。

现在请先阅读上述文件，输出“你理解的模块图、当前数据流、你准备先验证的命令和你发现的任何契约风险”。在得到确认或接到具体任务后，再开始编码。
```

## 给使用者的最简指令

把上方代码块原样发送给 ClaudeCode；如果它能访问项目目录，也可以只发送：

```text
请完整阅读 F:\Pythonproject\PerfSage\docs\claudcode-project-handoff.md，严格按其中的项目边界、数据契约、优化建议硬规则和验收方式接手项目。先输出你的理解与验证计划，不要立刻大规模改代码。
```
