# codrax 架构迁移与团队开发计划 V1

## 2026-10-24 客户聊天公开信息收口

在 Python 受控 LLM 与资料接入边界共用公开信息策略，不改 C++ 计算或统计输出。
移除客户聊天对工程/设计研究文档及私有规则卡的访问，只保留专门的公开产品说明和公开机制。
统一公开口径、入口与历史检查、工具路径/内容检查、正文与流式检查；旧会话只做读取投影。
发行文档与源码快照改为包含公开说明，不再装配私有研究目录；同步类图职责，无新增外部配置字段。
验证覆盖两个真实HTTP入口、拒绝请求不启动MCP、不回传源码、分片输出与历史、正常报告/Trace交接。
现场 MCP 文件权限与远程资料库仍需管理员复核，代码测试不证明外部服务已完成隔离。

## 2026-10-24 追问流式与 MCP Trace 源文件

扩展 Python 受控 LLM/输入授权/Web 展示链，复用原始文件下载的路径和身份验证，不改 C++。
源文件交接工具属于输入访问和业务编排，不在 Python 重写分析内核；分析由管理员配置的同机
stdio MCP 执行。追问不暴露 codrax 任务执行器，输入准备不等于分析提交。
新增 tool_call 事件、最终 tool_calls 和可选快照字段，类图模型同步更新；旧快照保持可读。
验证包括真实HTTP首片段先于完成、工具事件失败/取消、会话切换、权限/身份和同机stdio读取
源文件摘要一致、零 codrax 分析任务。部署需配套更新服务和Web并刷新页面，MCP现场接口另验。
回退需同时回退前后端；保留对话数据，旧版本读取带 tool_calls 的快照前需回到兼容备份或先投影
去掉此可选展示字段，不删除源文件或任务数据。


## 2026-10-24 dev/ino 转换局部修复

直接修复已有 C++ unit_investigation 的文件身份查询范围为 exact；Python 继续只负责
映射工具传输和报告显示，不从文件标签另建一套请求生成规则。IO 访问上下文仍使用
等待交集，无新增接口、索引、绑定或类关系。已有 A/B 共用索引但重复查询的成本，以及
调度、工作事实和比较复用的局部审查见 `../io-identity-scope-20261024.md`。
原生新库须构建并验证实际查询、工具计划／回复和报告投影；本次不自动部署或重启。

## 2026-10-24 工具顺序等待边界

在现有 C++ 工具规划中提取 prepare／reserve／materialize，共用原排序、配额、重放和
计划验证；Python 仅排序提交预算账本，重计算在锁外进行。既有原生 owner 直接借用，
不新增线程池、调度框架或业务状态。跨语言新增瞬态动作及 tool_pipeline ABI 1，配套更新
绑定、部署能力预检、UML 与行为测试。旧 plan 入口只委托共用组合，不能静默回退。
该局部变化不授权改动分析、统计、预算或扩大到原生计算／归约优化；验证与回退见
`../tool-admission-pipeline-20261024.md`。

目录 IO 映射再从 ToolSession 拆出：任务级 DirectoryMaps 在 trace workers 启动前按目录
加载一次，原生 io_plan 与原 materialize 共用 IO 身份收集，独立于 agent 配额。IO-only
不创建预算会话；混合模式保持 agent 原始输入，最后共用 apply。新增 io_mapping ABI 1，
显式旧适配器保留，不增加线程池或全局缓存。结果、统计、预算及缓存版本保持不变；
批量、阻塞、取消、恢复和性能验证见 `../io-map-admission-20261024.md`。

## 2026-10-24 批量原生槽位分配

版本任务复现 32 槽被八个四来源单元预留、其余单元无法进入计算。Python 组合入口
复用 prepared_batches 与 C++ execution_slots 租约，按独立单元数均分、每单元至多四槽；
单元充足时每单元一槽，不再让串行内核阶段持续预留四槽。没有新增线程池、配置或 ABI。
该改动属于运行编排，不迁移或重写 C++ 分析规则。用例分组、预算、输出与统计不变；
取消、顺序准入、恢复、完成阶段和资源保护沿用原实现。验证与交付边界见
`../batch-slot-fairness-20261024.md`。

余数槽位修复：Python 组合入口按来源需求逐层分配 1..4 槽，调度器接收一次性冻结的
slot_limit(job)，在原总租约内发放，31/8 使用 7×4+3，不再只使用 24 槽；32/31 仍让
全部 31 个单元运行。C++ 原值消费 execution_slots，无内核、业务预算或缓存版本变化。
复用既有调度器与匹配的原生库；基本回归与性能边界见 ../slot-remainder-20261024.md。

## 2026-10-24 追问慢模型等待

复现已有模型配置 90/120 秒仍被 SDK 请求截成 60 秒；协调单请求至多 120 秒、
父子共用 600 秒整轮和页面 605 秒等待边界。保留四次模型、六次工具、无重试和进程清理。
受控模型与 Web 等待属于现有 Python 编排范围，不改 C++ 或分析语义，无新增外部配置字段。
部署需将现有 assistant_model.timeout_seconds 明确设为 120 并刷新网页，已有小值不被覆盖。
部署、验证和回退见 docs/workbench-common-commands.md；现场服务与真实内部模型另行验收。

## 2026-10-24 部署分析探针矩阵

探针只扩展 Python 部署编排，复用正式 HTTP/worker/C++ 分析和标准库回环版本源，
不改变业务接口或恢复 C++ 迁移任务。全部分析场景在停服前完成，逐项回执作为发布门禁。
覆盖、合成数值、原生验证与现场边界见 `../deployment-analysis-probe.md`。


## 2026-10-24 追问知识接入

追问复用平台助手的机制卡、优化检查与固定文档摘录，增加每轮自动上下文和read_knowledge。
该职责为Python受控LLM编排与公开资料读取，不迁入计算内核；不修改C++规则或缓存。
补齐源码/安装快照的文档资产与标准安装查找，避免只在源码环境有知识。
契约见contracts.md的“追问知识接入”，部署、验证和回退见
`../inquiry-knowledge-integration-20261024.md`。

## 2026-10-24 SQLite 元数据门禁回归修复

集中回归复现 Perfetto 的 stats 表在 TEMP 视图适配中被过滤，导致已存在的采集丢失
门禁拿不到事实。局部修复仍在 C++ 输入接入中，复用既有 schema 校验和累计计数逻辑。
SQLite 恢复身份补充 capture-integrity/1 能力标识，旧资产显式拒绝；文本解析身份、
ABI、事实布局、首因顺序和统计公式不变。不恢复其它迁移，不重生成冻结基线。
修复与测试纳入固定快照验收，验证完成前不部署。

## 2026-10-24 剩余根因代码补齐（定向验收通过）

调度事实观察在现有 C++ SourceQueryGeneration 内装配，复用 interval_union、调度轴和
已授权竞争候选，不新增查询框架、规则引擎或默认回退。输出只补观察和去重覆盖，不把
切出仍可运行直接归为抢占；priority_detail及范围资源详情接通同一份观察。已有
FramePresentationIndex复用TraceSourceMetadata完整性回执，约束正向呈现声明。
原首因、人口及影响统计不改，调查身份46。最新8cf30198构建的96项实际ABI回归、
两个同生产对象原生行为程序及两份本机SYS验证通过；源码、库和原始输入摘要绑定。
本轮不是4000份规模验收，未重启或切换服务；完整凭据见维护记录及G盘验证目录。

## 2026-10-24 OH 帧阶段分析局部补齐

复用 Store／ScopeQueryPort 的受控调用和调度事实、既有 exclusive-load 数值内核、
共用补充解释及完整性门禁，在 C++ `OhFrameDiagnosis` 接入 UI／RS 阶段语义、
排他状态计量和可证实的事务处理贡献；没有新增 Python 业务规则或独立分析引擎。
RS 仅根据唯一真实 RenderFrame 父调用扩展同步范围。原首因、UI 统计、ABI／解析
缓存版本和查询预算保持；新阶段解释只追加。Python／模板／JavaScript 负责保存结果
投影及显示，不重算根因。类图与行为用例同步，原生构建验收状态单独记录，不能以
静态检查或旧 DLL 的测试替代本轮新源码验收；不扩展到无关暂停迁移。

## 2026-10-24 频率范围切分的局部修复

先用已验证旧生产对象复现相邻范围切分丢失提频收益，再直接修改 C++ 调频域共用查询。
只在遍历时连接首尾相接的范围，不复制 Trace，不增加框架或另一套计量规则；保持重叠
拒绝、真实空隙、状态边界、取消和跨域参考约定。Python 只更新调查身份至45。
新增原生行为覆盖跨域迁核、连续切分、重复代表核限频及收益守恒；本轮接口未变化，
UML 类型与关系不变。Fence 原断言的核查及本机验证记录见维护记录。

## 2026-10-23 报告低风险精简

本次仅修改 Python 报告投影与发布编排：补齐启动报告的方案暂停，去掉报告中隐藏的
方案及就绪度投影；保留原生分析中的方案和全部诊断证据。对账导出改为显式调用既有
`reconciliation.build_reconciliation`，正常发布、恢复与渲染不再预生成对账包。
原生计算、缓存、完整检查点和 case 内恢复能力不变；下述 case 最终结果方案仍未实施。
对应合同见 contracts.md 的“报告方案暂停与按需对账”；验证及回退见维护记录。

## 2026-10-23 根因证据缺口的局部修复

原优先级旧失败先以已部署构建复现；修复 analysis_dependencies 的依赖见证绑定，
保留 worker 已确认具体子因。TraceSourceMetadata 在 C++ 接入已捕获 policy/sysfs 声明、
文本／SYS／数据库采集损失，并由共用查询、结论门禁约束确认结论。原生 ABI 及 v4
文件布局不变；解析身份升级至7，防止恢复旧缓存绕过新证据。范围不扩展到图形呈现、
调度策略或性能架构的其它暂停事项。本机原始 SYS 未记录明确 policy／硬件最高频，
继续标记推断，不把合成声明验证冒充设备已有此元数据。

## 2026-10-23 连续报告追问

本次职责为已发布报告读取、文本检索、受控模型编排与对话展示，保留Python；不迁移或覆盖C++事实查询和根因规则。
复用LangChain工具循环、现有ReportExcerpts、SQLite FTS5/BM25、现有spawn隔离和会话保存。
新增ReportQuerySession负责本轮索引与累计读取预算，ReportReferences登记已授权工具来源；不新增调度器、常驻进程、向量库或模型重试。
跨接口字段、读取预算变化及验证边界见contracts.md“对话连续取证与来源”；类图权威模型同步AgentQueryTools与LangChainRuntime。
2026-10-24 补齐发布期离线索引及已保存帧/线程记录过滤，见 contracts.md“超大报告与已保存帧／线程查询”；仍不能宣称新的Trace调查或未保存事实查询。

## 2026-10-23 恢复与容器输入的局部效率修复

只在既有 Python 存储恢复和输入准备职责减少工作集：resume-only验证全部codec
别名但不复制丢弃的receipt.payload；完整读取仍保持独立可变对象；容器源处理结束
释放payload/HTML原文。没有C++算法、ABI、持久协议或case匹配／恢复边界变化。
不实施case最终结果持久化方案。局部测量、真实原生对照、已复现旧测试缺口及部署／
回退见 ../batch-efficiency-small-20261023.md。

## 待实施方案：以 case 最终结果为持久化与恢复边界

本节是 07、08 验证后的设计提案，尚未实施。07、08 仍保留原完整检查点、匹配范围
与 case 内续查能力；本提案单独改变新任务的存储／恢复合同，不以压缩旧对象代替改造。
用户确认的新恢复目标为：已提交 case 直接复用结论，未提交 case 重跑，无需保存完整
case 内调查续跑状态。不为未来追问常驻完整事实；超出保存证据的调查由用户在平台助手
另行提交单 Trace 任务，追问模式本身不得提交任务。

### 当前边界与需要移除的依赖

native_execution.run_trace 当前按 test_case_name+test_case_execution_id 形成 case-batch，
最终仍交给 unit_population.compose_business_result 读取完整 analysis 组合；检查点还保存
完整 receipt 与 continuation。native_fact_retention 会为可续查观察保留关联事实，
result_retention 的工作目录名单不涵盖 native-unit-checkpoints/native-fragment-planning。
这些是代码路径线索，不能据此断言内部 109G 的组成。内部 670 Trace、原始 130G、
产物 109G 不在本机；本机 81,970,763 字节样本的字段统计仅用于设计，不代替内部测量。

报告已经从已保存的 analysis 渲染，并非重新解析整份原始 Trace；问题是保存的结果仍
夹带大量过程结构，且归并、懒加载说明资产与部分名称恢复仍消费这些结构。消费者审计
必须包含 report_publication、report/render_saved_chunks、PreparedReportFrames、
frame_explanation_assets、历史归档、下载接口和助手检索，不能只看 HTML 文件体积。

### 新持久化合同

case 的提交边界沿用冻结的匹配闭包，默认对应现有 case-batch，而不是整个同名用例，
也不是一个 worker 任意分到的几份 Trace。同一闭包内目标／基线来源必须完整；全局
fragment、marker、历史和预算计划在之前冻结，提交身份包含其摘要。若一个业务用例含
多个执行 ID，可分别提交各闭包，再聚合为同名用例统计，不扩大或缩小帧匹配范围。

| 产物 | 必需内容 | 不再持久化的内容 |
|---|---|---|
| CaseResult | 完整观察 ID、第一根因名称与原顺序、结论状态、分类、作用域与时钟、来源身份；已确定的双侧匹配 ID、状态／原因、度量差异 | 匹配搜索的全量候选对象、完整调查调用栈与重复事实树 |
| CaseStatistics | 原统计所需精确分子／分母、按来源去重贡献、分组维度、必要紧凑数值行和区间 | 为统计重新查询 Trace 的索引与全量事件 |
| CaseReportEvidence | 当前报告实际展示或展开所需的证据与轻量时间线、名称、来源定位符；同一证据按 ID 引用 | 为未提出的未来问题保留的完整事实、查询缓存、工具原始工作目录 |
| CaseCommit | 逻辑 case 身份、协议／内核身份、输入及计划摘要、各文件长度与 SHA256、状态、预算／工具记账引用 | 完整 continuation.investigation、逐项查询预算树、原始 Trace 副本 |

CaseResult 是结论数据，不是 HTML。C++ 在已有决策和取证完成处直接投影上述产物，
不在生产路径先生成旧 analysis+receipt+continuation 全对象再裁剪。Python 负责受控
文件、哈希、提交、调度和报告发布；根因、匹配、分组、统计及证据选择仍由共用 C++
规则负责。报告所需重复的 wait_chain/sleep_investigation 等只保留一个证据实体与引用，
不能只删除外层或 result 内副本而让不同消费者得到不同内容。

证据保留以实际消费者字段为依据，不先随意设置 top-K 裁掉当前可见解释。未在报告使用
的调查树默认不进入新协议。报告须用新数据离线重建全部当前可见卡片和展开内容；线程／
应用显示名称在 case 提交前冻结，报告渲染不得补读 facts 或原始来源。原始来源只保存
必要定位符，用户原件与其他任务共享来源不属于自动删除对象。

### 精确归并，不以平均数替代完整统计

跨 case 输入只允许上述结论、统计和报告证据引用。C++ 汇总器不得接收 facts 路径、
查询会话或 continuation。不能简单相加每个 case 的百分位、均值、覆盖率或影响时长：

- 计数与分母按原身份去重，重复贡献冲突仍报错；同一来源被多个单元引用不重复计数。
- 比率从全局原分子／分母计算，保留原缺失、未知、不适用与无效来源口径。
- 中位数、MAD、分位数及总体分组保留必要的精确紧凑数值／特征行，外存排序归并；
  不使用近似 sketch，不把 case 中位数再次求中位数。浮点累加顺序与原取整规则保持。
- 若影响度量使用区间并集，保留带来源、线程与时钟域的紧凑半开区间，按原规则求并集，
  不直接相加存在重叠的时长。分组代表选择、并列顺序、原始第一根因及优先级保留。
- 原全局分组／验证仍需的输入应列成明确的紧凑列，不能为省盘丢掉总体行，也不能把
  全局规则复制进 Python 或另写一套 case 聚类规则。

必要数值行可能随观察数增长，但每行仅存精确归并需要的原始量与维度，不存事实树。
最终展示模型按 case／分组有序输出，报告和导出流式消费；不能在新的最后一步又把
所有 case 证据加载为完整全局 Python dict。现有完整 analysis.json 的内部字段不应
被冒充为新协议的逐字段不变输出；对外消费者须审计、显式版本化或提供报告视图适配。

### 原子提交、恢复与释放

流程为：冻结计划 → 完成一个匹配闭包的分析／工具／报告投影 → 写私有暂存文件并
fsync → 最后原子提交 CaseCommit → 登记 case 完成 → 释放本 case 已无消费者的过程数据。
不可覆盖已有提交目录。只有提交清单及全部摘要验证通过，case 才可跳过重算。

提交前崩溃或取消的 case 重跑；清单已提交但状态库未登记的 case 经校验后收养；摘要
损坏、来源／配置／计划／内核身份变化的 case 明确作废重算，不静默复用。全局报告
发布失败只重建汇总和报告，不重算已提交 case。工具准入先记账，成功回复按稳定调用
身份复用；保留必要的紧凑准入／消费账本，避免重跑重复消耗全局预算或重复记数。

释放对象包括私有 facts、解析库、调查缓存、旧式完整单元结果、已消费 fragment 临时
数据及工具工作文件；按实际租约／引用关系释放，共享于未完成 case 的数据延后。
释放失败仅记录并可重试，不撤销已提交结论。断电矩阵覆盖暂存、fsync、提交清单、
登记完成和清理各断点。新协议不再因 continuation_observation_ids 长期保留已提交
case 的 facts；旧任务继续按原恢复合同处理，不能统一清理旧检查点。

### 实施顺序、成本与验收

1. 消费者与字段清单、统计代数和新协议冻结：逐字段标记报告／统计／身份必需性，
   把当前全局规则的必要紧凑输入列全；先用现有样本形成尺寸预算。约 1–2 人日。
2. C++ case 结果投影：复用已完成的根因与匹配，直接生成结论、精确统计和报告证据；
   仅在验证模式与旧完整输出作对照。约 3–5 人日，语义风险最高。
3. Python 原子 CaseCommit 与恢复：接实际工作流，跳过已提交 case，未提交重跑；
   预算／工具重放和崩溃测试同时完成。约 2–3 人日。
4. C++ 仅结果归并与流式报告接入：精确总体、区间、分组和历史投影，禁止读取事实；
   名称与懒加载报告资产也改从新证据生成。约 3–5 人日。
5. 租约清理与兼容验收：case 提交即回收过程文件、旧任务保持旧合同，新任务显式
   使用新协议，清理故障可重试。约 1–3 人日。

逐步收益预算如下。基线为已完成 07、08 的版本，百分比仅针对表内对应数据或阶段，
不是整个任务收益，也不是内部 109G 的实测外推。数值为待第 1 步字段审计校正的工程
目标，不可相加；成本包含对应定向验证，不含等待内网 670-source 验收。

| 步骤 | 预估收益／目标 | 主要风险 | 成本 |
|---|---|---|---|
| 1 消费者与字段合同 | 无直接提速；确定可删过程字段、精确归并输入和报告证据，得到可核验尺寸预算 | 中：遗漏懒加载、导出、历史或助手消费者会使后续误删 | 1–2 人日 |
| 2 C++ case 最终结果投影 | case 持久化结果体积目标下降 60–85%；该结果编码／写盘阶段耗时目标下降 50–80%，中低置信度 | 高：证据与结论边界、全局规则依赖、预算明细转账本，不能漏总体样本或改变首根因 | 3–5 人日 |
| 3 原子提交与 case 级恢复 | 正常任务不承诺提速；故障后跳过全部已提交 case，报告失败仅重建报告 | 中高：提交／登记／清理顺序错误、重复预算或重复工具调用、错用其他输入结论 | 2–3 人日 |
| 4 仅结果归并与流式报告 | 归并输入字节目标下降 70–95%，归并峰值目标下降 50–80%，归并耗时目标下降 30–60%，中低置信度 | 高：精确分位数、MAD、区间并集、总体分组及浮点顺序；不能重建巨大全局 dict | 3–5 人日 |
| 5 按 case 释放过程数据 | 新任务完成后不再为恢复／未来追问保留私有 facts、完整检查点与调查缓存；合格可释放集合应全部回收 | 中高：共享来源仍被未完成 case 使用、误删用户原件、旧任务恢复受损 | 1–3 人日 |

总体时间收益须按关键路径计算，而不是把各阶段百分比相加。例如，若相关编码／归并
阶段实际占墙钟 20–40%，这些阶段减少 50–70%，则整任务条件估算约减少 10–28%，
还需扣除新提交和清理开销。这里的墙钟占比尚未实测，不能拿并发累计阶段秒数直接
代入。存储最终体积也须按结论、精确行和当前可见证据测量，暂不承诺 109G 的落点。

单人顺序粗估 10–18 人日，取决于报告／历史消费者实际字段；不是已排期承诺。
后续实现需同步窄接口契约、权威 UML 和行为测试。旧存储兼容只委托共用 C++ 规则，
不保留两套独立分析规则，也不静默回退到保存完整过程对象。分布式以后可复用同一
不可变 case 产物与幂等提交，本轮不实施分布式调度。

验收应逐观察对比第一根因、名称／顺序、匹配全集与未匹配原因，逐项对比精确统计、
报告卡片及展开内容；冻结基线不重建。包含多执行 ID、双侧分布不均、重复来源、
正常／异常／无效／未知、外部工具及所有恢复断点。移走过程 facts 与查询能力后仍须
能生成同一报告；只跑完测试而没有这项隔离验证不算完成。

收益用可核验量定义：最终占用为结论、精确数值行、报告证据和清单之和，过程峰值
受活动 case／预取租约约束，不再为所有已完成 case 累积完整调查和可续查 facts。
本机小样本不能据以承诺内部 109G 降至某个固定值；先测每类字段与原生生产 case
产物，再报告 case 中位／最大尺寸、峰值 USS、归并读字节、墙钟与恢复耗时。

## 2026-10-23 方案 07、08：全局行载荷外存与分块边界

直接修改已迁移的 C++ reducer：外存化三个全局行集合、保留排序与完整冲突比较，
结束后释放聚合临时结构，移动最终全局字段以减少深复制。Python 不实现分组或根因。
C++ 结果编码器增加有界分块输出；Python 仅负责受控文件、SHA256、原子提交和事件解码。
无工具／回调的生产 Trace 单元直接形成原完整检查点，汇总结果沿分块边界进入同一
Python 投影。带工具的生产单元由显式原生结果句柄维持完整结果，同一 C++ plan/apply
驱动工具规则，最后直接分块提交检查点；Python 仅持有小头部和既有工具请求／回复。
提交回调、窗口及兼容 ABI 的既有入口保持，未新增自动回退。
最终结果对象仍需其自身内存；此轮是降低原先多个对象／字符串重叠的峰值，并非缩小
匹配总体或保证任意输出体积下的固定内存。构建、样本、临时文件和测试全部在 G 盘。

## 2026-10-23 方案 06：有界完成阶段复用计算容量

职责属于 Python 运行调度。原生整单元分析完成后释放额外计算槽位，保留一个
完成槽位供工具、检查点与回调使用。已完成检查点的复用走同一阶段通知；失败
计算不通知，由原 future 回收。新增幂等回调只描述运行资源，不承载分析规则。
初始槽位权重限制额外驻留窗口，内存、原始字节、取消和有序发布约定继续生效。
不拆分匹配单元、不迁移工具预算或改变冻结引擎／检查点身份。

## 2026-10-23 方案 05：原生候选详情按消费者需要生成

复核实际链路确认规划事实资产及转换已有复用。本轮不重复实现输入缓存；消除 C++
unit_fragments 中为被丢弃函数提前归一化，以及在冻结全局计划／正常对照路径重复汇总
线程状态的工作。仍通过同一完整候选扫描验证计划与事实，未改统计、范围或预算。
所属职责已在 C++，修改直接接入生产内核，Python 只负责验证编排。构建及验证在 G 盘。
全局目录 WriterPool 在既有 32 句柄预算内按最近使用顺序复用，避免按字典序反复关闭
正在写入的热门组。分组字节、记录次序、排序缓冲与恢复输入均不改变。

## 2026-10-22 原始输入预取和工具结果搬运

同步优化初次原生结果编码：显式能力握手与传输副本字段启用既有共享字段 codec，C++
比较并移除完整重复的收据容器后编码；接收端恢复原来的独立对象，不把传输字段写入
持久请求或扩大取证。工具 apply_updates 再按字段值返回差量。检查点读取提前释放原始
字节，JSON流编码使用更大的有界 C 编码块，输出字节对照保持。合成测量与真实原生
行为测试分别验收，不把局部编码耗时直接当作670源任务的总收益。

本次仅实现运行获取与工具传输边界优化。VersionSourceLifecycle 通过 SourcePrefetch
在计算槽位外预取原始输入，以既有单元来源清单和驻留字节限额约束生产；不提前创建
所有 Trace 的事实 Store，不改用例分组或帧候选范围。完成检查点及不完整恢复路径仍
在原 prepare 内恢复，避免投机下载和重复解码大检查点。单元内四 worker 上限保持。

C++ unit_tools 新增 apply_updates 传输投影，仍调用同一 apply 校验和业务实现；Python
只传所需上下文并合并原生字段更新，保留其他完整分析、收据、未知字段及 continuation。
不裁剪持久化业务证据，不改变缓存版本、预算、匹配规则和首因顺序。新增容量／等待／
传输独立区间日志；28 worker 的生产阻塞原因须据原始日志判定，不能以每单元4上限
推断全局4并发。验证与性能证据记录在 outputs/pipeline-transport-20261022/。

## 2026-10-22 工程集中操作 TXT 按用例名绑定

本次修改属于 Python 输入发现与清单装配，不涉及 C++ 已迁移的操作时间匹配和根因决策。
共享目录内任意非忽略路径的 `用例名_stepinfo.txt` 可被发现；按完整文件名去掉末尾
`_stepinfo.txt` 后与 Trace 原始 `用例名_执行ID/hitrace` 身份中的用例名精确匹配。
在 side、注册 root、selection_root 和 context_key 内绑定，保留多个同名文件并去重路径，
同用例各执行共用候选文件列表；实际执行归属仍由工具返回及既有身份校验确定。
匹配文件优先，原用例直属 casesteptime 与显式旧辅助输入保持兼容，inode 绑定不变。
此为有意扩展共享操作文件准入和绑定行为，不改冻结输出、缓存版本及已发布清单；
已准备数据不会自动重扫，需要重新接入才能使用新增发现规则。

## 2026-10-22 本地输入盘点与版本容量修复

沿Python输入接入／存储管理边界提取local_input_inventory，共用按本地路径去重的容量
投影；版本规划不再逐资产记录累加共享源。盘点在列表刷新、版本规划和非共享提交边界
校对确定缺失的本地输入，IO与SQL写分离，保护活跃任务／并发登记／外部路径，保留历史。
只改变缺失输入的准入、配额和展示，不改内核规则或回收真实Trace的既有策略。
同步HTTP可用性字段、require_available的明确清理豁免、权威UML与行为测试。

## 2026-10-22 18441c0a 重复依赖投影失败修复

已迁移的 C++ 单元组合入口将 Trace 双侧差异取证移到普通 population 调查完成后，
避免差异 witness 先占用尚待提升帧的依赖缓存。Python 不接管决策，不新增回退或
查询预算；C ABI、缓存版本、职责边界与冻结输出不变。补充错误阶段标签区分
frame preview、causal function、continuation 和 frame local conclusion 投影。
验证及真实任务复验见代码可维护性记录；不恢复无关改造。

## 2026-10-22 对话服务器目录定位

内部来源名称带前缀的兼容在Python来源元数据装配点完成：已登记label中的有效IPv4
仅在用户明确引用时作为别名，重名不猜测；明确来源优先装入既有30项上下文。
不新增数据库／部署字段、不迁入C++；完整名称及原路径仍使用同一验证／准备链路。

目录名到受控来源相对路径的解析属于输入接入，保留Python；ConsoleIntentRouter的
已验证计划经HTTP组合点调用shared_directories.resolve_directory_name，再交由原
登记／准备链路。同步契约、权威UML与实际HTTP到准备的行为测试；不涉及C++迁移。
只有“服务器的＋末级名”增加有界唯一定位，不改变显式相对路径或后台分析范围。

## 2026-10-22 共享目录提交身份移出 HTTP

输入接入和任务编排继续由 Python 负责。共享目录 POST 以选中数据集服务元数据
识别后台身份路径，先返回202；worker 从准备 manifest 内容摘要及 revision 缓存
分析身份，不重新访问 CIFS 的逐文件 stat，也不全局查历史目录。复用完成结果时
仍走当前 attempt 的引擎状态确认和既有发布围栏。跨模块冻结请求增加服务端
submission_identity=background-shared/1；AnalysisApplication UML 与行为测试同步。
辅助文件快照在原组合点按规范路径去重，不增第二套校验/根因规则或 C++ 包装。
不改缓存版本、预算、首因和冻结结果；未恢复其他迁移。详见
[共享提交记录](../shared-submission-performance.md)。

## 2026-10-22 操作系统资源覆盖修复

沿现有 C++ Builder → resource_measurements → 保存测量 → 原生中位数的实际调用链
修复资源覆盖证明。Builder 保留完整告警原因计数，资源测量仅在原因全部可核对且
不影响该事实族时解除全局质量告警造成的屏蔽；全局事实族与根因准入不放宽。旧的
截断质量样例不足以补证，未知／丢行保持不完整。另修 C++ ftrace 空线程名有效 TID
记录被跳过的问题，并修正 comm 中 `[` 被误当 CPU 括号。normal_control 与已匹配
baseline_frame_reference 的保存投影补传已有资源摘要，不新增查询或另一套测量。
无 Python 业务迁移、新 C ABI、缓存版本或预算变化；不自动
重写历史结果。权威 UML 的 StatisticsProjector 同步标注该局部覆盖职责。

## 2026-10-22 Sleep 未确认根因展示收敛

已迁移的 C++ grouping 展示投影在无法确认阻塞线程具体问题时，只输出已证实的
“xxx被xxx阻塞”，保留已确认下游原因和递归关系。内部原始标签仍用于既有分组，
展示不改写裁决、证据、首因顺序、计数、预算或缓存版本。Python只读取原生展示
并增加分析身份；无职责迁移、跨语言接口或类图接口变化。冻结输出不重生成。

## 2026-10-22 OH 生命周期与点击帧匹配

已迁移的 C++ 帧匹配与窗口首帧上下文共用 `oh_frame_events.h`，新增 JsUIAbility
生命周期与应用侧 DispatchTouchEvent 序列。沿用既有应用/线程准入、provider
优先级、评分和预算，不引入 Python 业务实现；详见 [范围与验证](../oh-frame-events.md)。
此次新增事件可改变帧对应，作为有意业务变化验证，不重生冻结输出。

## 2026-10-22 基线异常帧优先与对比计时

用户要求的匹配策略直接修改已迁移的 C++ match_frame_population：先按既有条件
准入，再优先选择已观测基线异常帧，继续共用单调一对一内核；正常帧作为后备。
内部排序增益不进入报告相似度；Python 只升级分析身份，解析缓存版本不变。
正式 execute_unit 增加既有阶段的 stderr 计时；Python 日志脚本只汇总观测，
不查询 Trace、不重算业务。现场内部数据未提供，不能声称已定位两小时差额。
细节与验证见 [实施记录](../baseline-priority-and-comparison-timing.md)。

## 2026-10-21 完成结果的无损共享字段与事实保留边界

Python 在存储边界对同一 outcome 的 analysis／receipt.payload 中类型和内容完全一致的
大块对象采用 native-checkpoint-shared-fields/1，不更改内核返回、业务 schema、预算或缓存版本。
C++ unit_json 的已校验文件读取在消费者之前还原字段，Python 恢复读取遵循相同协议；
旧完整文件继续读取，未知编码及无效引用明确拒绝。该修改已接实际归约／取证引用读取，
不在 Python 重做原生业务决策。

完成清理按冻结单元的来源集合保留可续查单元全部事实；仅回收已覆盖、无续查需求的来源。
未知清单或未提交续查保守保留，不清理原始输入和共享数据集。非阻塞取得 native execution
gate 后重读清单，防止与续查并发，也避免工作台 publication/native 锁顺序互等。
验证与量化结果见 docs/trace-batch-storage-audit.md；不自动批量改写已有回执。

## 2026-10-21 批量回执存储与阶段槽位

本次用户要求排查 4000 份 Trace 的串行／等待和已完成运行目录的大量存储，并停止输出
无消费者的持久字段。按既有语言门禁，修改限于 Python 调度、存储 IO 与日志：同目录
暂存后一次原子提交回执；顶层 execution-only diagnostics 不再持久化；原生组合入口
按既有来源加载四路上限预留单元槽位；保留原生算法、源身份、用例边界及所有预算。
加入只读目录统计与真实阶段占用／内存和驻留等待日志。完整 analysis、receipt、
continuation、恢复事实与速度监控均有消费者，未删除或裁剪；不恢复无关 C++ 改造。
验证与限制见 `docs/trace-batch-storage-audit.md`；合成结果不能代替现场吞吐验收。

## 2026-10-21 固定 PresentFence 预览缺轨修复

真实 OH 短窗可只在 pipeline_stage_resolution.present_fence_wait 保存 PresentFence 证明。原 raw preview 固定角色入口漏读该证明，使303原始轨道在底层即缺失；补齐原生固定角色与精确 Store 调用 pin，Python 不放宽权威名单或补画合成事件。该修复不分析303、不修改普通根因和合成门禁；行为验证须保留已有 PresentFence 原始 slice 断言。

## 2026-10-21 Fence CompThread 独立阶段调查收敛

在已迁移的 C++ ScopePlanner 中按同一所选长帧 parent 复用既有 pipeline wall interval union，只在 CompThread 严格超过应用主帧及所有已关联 render／rs_render 时创建独立 stage scope。两个现有 scope 入口使用共用本地准入，角色身份与渲染比较事实分开保存，避免同 tid 多角色或后续路径覆盖绕过门禁。

不迁入 Python 规则、不重选代表帧、不删原始 pipeline／预览事实、不抹主线程真实阻塞证据，普通帧与启动不变。该规则改变独立合成阶段的分析数量，属于有意业务变化；冻结分析 golden 不重生。原生单 TU 严格语法已检验，完整构建／官方 smoke 及真实 native→payload 行为由统一候选验收，不用旧库结果冒充已完成。

## 2026-10-21 原生预览因果路径准入与显示 DTO 收敛

在既有 `unit_investigation` 内复用一个窄投影帮助函数消费最终已保存结论。移后 frame_preview 到最终 primary／hypotheses 发布之后；窗口 raw preview 由 analysis_unit 传入既有 InvestigationResults，按真实 source／scope 绑定复用选中关系，移除其全量 wake 扫描。固定线程事实不删，optional 线程先准入再查询／物化，不以 JS 隐藏代替源头控制。

跨语言新增 `native-preview-selection/1` 权威显示合同，Python/JS 只按保存 source 和 ID 名单组合／展示。canonical 根因、调查取证、预算、取消及缓存恢复协议不变；display_evidence 不再把完整候选依赖树再次复制进显示 DTO。此为用户指定显示业务变化，旧报告显式兼容、冻结分析基线不重生。单 TU 严格语法可验证源码形状；真实 native→报告／浏览器行为仍需匹配新库验收，不把未执行的运行验证写作通过。

## 2026-10-21 雷达显式数量阈值接入既有原生检测器

`configuration.jank_detection.radar_frames_gt` 是仅适用于 `jank_event_sync` 的显式可选非负整数，0 合法。输入层把显式值同步到既有 `jank_frames_gt`；两键显式冲突拒绝。C++ 只按点位真实声明的 `jank_frames` 数量严格大于阈值准入，不从持续时间、刷新率或窗口时长推算丢帧数。Python 只校验和装配参数，不重算检测规则。

缺键或 null 归一化后不保存新键，保留旧行为和旧定义版本：AOSP 事件声明帧数严格大于既有 `jank_frames_gt`（默认6）；OH `JANK_FRAME_UNFILTERED` 仍为 filterType=0 且 skippedFrameTime 严格大于100ms，其他刷新率不改变该默认门槛。显式自定义数量时，这类仅有时长、无声明数量的 OH 点位不参与数量准入，源级诊断记录 `harmony_count_missing`，不能把100ms或刷新率转换成伪造数量。该诊断键只在显式模式出现。

帧关联、原始范围、实际 ReceiveVsync 帧数、既有严重度周期、预算、取消和恢复协议不变；默认检测器版本不升级，冻结基线不重生。自定义数量是明确业务变化，旧报告不自动改写。严格单翻译单元语法检查不等于原生行为验收，匹配原生构建和真实边界用例由统一集成阶段执行。

## 2026-10-21 最终归约回执索引仅发布元数据

NativeUnitKernel 的最终 receipt_index 投影在全部原始借用者完成后，仅按首次接受顺序
发布单元身份头和 receipt_metadata_schema=native-analysis-unit-receipt-metadata/1；
不再把完整 payload、configuration、budget_receipt 复制进最终结果。原 schema、
unit_identity、analysis_unit_identity、analysis_fingerprint、kind、run_id 和
source_identities 在存在时原样保留。索引是审计元数据，不能作为 durable receipt
重新送入 reduce；单元检查点、文件哈希、完整 analysis/receipt/continuation 及恢复
协议不变。输入校验、重复冲突顺序、首次接受顺序、取消和借用生命周期不变。
旧保存报告继续兼容，业务结论及原始证据保存在已有 canonical 字段；不裁减调查范围，
不提高传输上限。真实归约、恢复及旧新保存报告对照由本片行为测试接入联合原生构建验证，
此输出元数据变化单列，不重生冻结分析基线。

## 2026-10-21 guest 无 AOSP 主帧的窗口提示

只沿已正确的平台选择结果修本窗提示：guest/aosp 未匹配时保存未找到应用帧；
已准入其他 producer 独立提交时优先保应用未送显的本窗业务标签及具体事实。
OH-only+guest/aosp、doFrame+guest、OH+harmony 及无帧有独立 producer 的真实 ABI
控制场景用于后续集成验证。无新平台识别／帧算法、RenderThread 最大空段规则或
逐 Buffer 呈现结论；普通帧、启动和已有明确根因保持。

## 2026-10-21 Fence 独立提交场景的本窗进度名称

window population 原生出口补充窄业务分类：窗前主帧 end==本窗 start 不算本窗 UI
绘制；原 unknown 且同源其他应用线程提交已关联当前 Fence 批次时，本窗名称为应用
未送显。保留独立 producer 说明及 presentation/causal=false；未增加事实查询、
预算或逐 Buffer 呈现推断。无独立证据、只有未关联提交、当前 UI 帧重叠和已有明确
根因均保持旧结论。此为有意的窗口现象名称变化，不重生冻结分析基线。

## 2026-10-21 Fence planner非producer路径回归

c628扩展bounded Fence内容观察后，正常fence_frame_pipeline路径进入提交汇总，而该路径
合法地没有producer。原producer.at读取触发bad_variant并拒绝任务。共同汇总入口现在先验证
路径与producer对象，只汇总真实提交，保原路径、计数、取消与无因果声明。原生混合路径反例
及真实long/no_frame/short execute→receipt→reduce→report验证覆盖；不修改Trace或构造调用。


## 2026-10-21 原生启动预览接入证据聚焦

原生启动project保留通用source_kind，但新增明确的只读展示profile供共用JS消费。
修复此前startup页面使用vnext_frame_facts绕过启动聚焦、全部wake关联线程被展示的
接口缺口；phase视图同步保留顶层保存标记，避免无cost时清空关键call。只改报告
投影/展示，不新增原生计算或扫描范围。真实b060保存结果重放从42线程/44轨/3512
事件/64关系收束到主线程和已保存桌面端点，makeApplication及原始bindApplication
父调用保留；无保存root关系不画箭头。受控正例验证明确rootwake及真实端点保留，
普通/Fence与旧startup行为回归保持。07-history同步ReportProjector展示契约成员。

## 2026-10-21 两侧完整版本列表准备

ConsoleIntentRouter在明确的“两列表对比”语法上保留完整version_name及产品字段；
ConsoleCommand仅为version sources复用每侧2组/总4组的既有上限。ConsoleActionExecutor
先完成所有metadata校验，再分别登记target/baseline dataset，等两侧ready才沿现有
确认门禁进入一个analysis。会话局部准备状态保存两侧独立幂等key及已确认dataset，
不再让单个versionImportPending覆盖另一side的重试身份；不新增调度器/数据库表。
行为测试覆盖完整label/方向/超限、真实HTTP两dataset全部groups/分页纳入与单次jobs
排队、浏览器元数据失败零登记、侧失败重试、准备未就绪、会话改变与并发重复请求。
01-application类图同步，原生及冻结分析golden不变。

## 2026-10-21 blocker状态证据与无函数退化

受控b1实际unit API先复现：IO完整无文件已有supported正路径不改；只增加29167ns未知
即因child.guard被全挡；无函数完整Running88ms为unknown。另保D无锁不升锁、large
unknown/排除/线程约束/零深度反例。实现仅blocker正证据guard、共用native出口的已算
状态窄摘要、线程工作观察共用工厂/拒绝顺序及parent绑定，Python消费保存字段。
不新增扫描、预算、缓存版本、调度线程或C ABI；实际新库构建和回归须在video最终树
三方合并后唯一构建，未构建前不能将Python投影通过称为原生完成。
DependencyInvestigator/NativeFrameLocalConclusion成员与04-kernel图同步。

## 2026-10-21 优先级方向与父方 witness 接线

计算修复直接落在 C++：SourceEntry 只保存可信上下文解析结果，EvidencePacket 与
生命周期查询借用不可变方向；Store 不变。复用既有 priority/inversion 计算和
预算，只修 OH/guest 大数高、AOSP 小数高的方向及父 witness 的结果投影；不在
Python 重新判优先级。没有恢复无关迁移，不增加原生 ABI 字段或事实缓存版本。
语义缺证据保持 unknown；事实恢复可跨不同明确任务平台复用，但执行请求/实现
身份必须按原门禁变化。新增行为用例不替换冻结输出基线。

## 2026-10-21 首次发布证据登记避免完整result加载

Python发布编排改用ResultReader.iter_scope_descriptors，不再为了_scope_index完整
read_result。复用ijson和已有索引/局部_hydrate，不增加JSON词法解析器或原生规则。
仅ResultReader只读窄接口和publish_job证据登记接线变化；首次有trace才一次投影，
不是每unit加载问题。全局config每unit重复属于后续原生协议事项，本片没有处理。
普通/fence-gap/startup及no_frame/raw/receipt嵌套、pool重复引用、未引用池表、坏索引
与身份变化均以旧_scope_index(read_result)和真实SQLite发布行为验证，不改冻结golden。
07-history类图同步新增成员；不改变结果文件内容或生产预算。

## 2026-10-21 有界稳定性回归入口

新增受控SQLite竞争、lease回收冲突、实际子进程低内存保护、取消/退出恢复、原生
检查点完整性、原生完成后发布MemoryError/ENOSPC回滚及再次发布、四Trace完整报告
链路测试入口。原始失败收据保留；HTTP写锁到期500与lease回收continue超期限分别
在HTTP错误投影和既有租约循环修复。不延长SQLite等待、不吞事务体错误、不改变
分析结论、原生库、生产预算或缓存身份。Windows长路径输入失败单独保留为未解决
兼容限制，不用短测试路径宣称已经修复。见[回归入口](../stability-acceptance.md)。

## 2026-10-20 版本下载登记与来源释放的短writer

UploadSink只抽取request快照构建职责，版本/链接登记在锁外生成大型JSON，项目容量门禁与
数据集发布门禁内由短CAS事务新鲜复核并原子登记。release_item复用原数据集门禁，
_mark_pending/_finalize_pending分别在锁外解析/编码request和manifest，写锁内只做身份、
引用、原文CAS与更新；不重排pending→unlink→final。正常同dataset提交避免CAS风暴，
非协作元数据更新最多8次新鲜重算后明确可重试失败，无丢sources/manifest、无重复rename。
下载仍并行，门禁顺序capacity→dataset→SQL；所有dataset持有者无反向capacity获取。
这是Python运行/输入持久化的局部优化，不改变C++、事实、预算、原始输入或恢复身份。

2026-10-24 复现并移除 UploadSink.finish → require_available 的 writer 内全量 request
解码。锁外快照额外返回缺失输入标志；锁内共用 require_available_state 校验最新删除状态，
完整原文 CAS 匹配后再应用标志。非协作更新导致的缺失／恢复必须重建快照；删除、attempt、
取消、配额和发布顺序保留。版本和链接下载共用该路径，不引入新的 C++ 职责或迁移版本。

2026-10-24 stream64 是原生结果传输的增量能力，复用既有 serializer／callback／spool。
保留原 ABI 与旧入口上限，Python 流式路径显式协商新能力并绑定新入口，不增加静默回退。
原生实现及 Python 接线已在工作树出现，本轮在保留并行修改的基础上补充累计计数保护、
跨 INT_MAX 的有界块接收回归和独立原生计数边界用例。按用户要求先落代码，不等待当前
构建；新 DLL、真实大于 2 GiB 的原生链路及输出对照验收待完成，不宣称已验证可部署。

后续补齐接收端与检查点完整性：先复现短写／非整数回执 3 项失败和检查点／兼容 spool
短写覆盖旧文件 2 项失败，再共用窄写入检查修复。native_stream_capacity_limits 纳入
现有 --smoke-tests，包含生产序列化器真实超过 2 GiB 的输出、旧上限拒绝、块大小、
取消及 writer 失败测试；新旧 C ABI 另做完整输出字节对照。有效输出、schema／缓存、
预算及统计不变。仍复用现有 staged_binary／spool／serializer，不增加发布框架。

## 2026-10-20 SQLite 写锁准入的 Python 3.8 兼容

Store.db 的写锁准入在旧 Python SQLite 异常不提供 sqlite_errorcode 时，精确识别 SQLite
标准锁消息，复用既有100ms轮询、30s总界与取消检查。新版数值错误码仍优先，其他错误、
事务体及 commit 不重放。不迁移分析职责，不改变接口、schema、缓存或资产释放协议。
受控真实SQLite验证原生单元完成后的 source_preparation → VersionSourceLifecycle →
release_item 第二写事务与另一真实持锁者竞争后正常完成；并发释放、取消、失败恢复及原
写锁准入测试保留。该兼容修复不等于已经确认线上长持锁方；继续依现有 long_transaction
与 lock_timeout 收据核查，不在本小修夹带 request/manifest CAS 优化或延长超时。

## 2026-10-20 reduce 重复组装收敛

规约比较、去重与 Value 组装均已在 C++ 内核，本次直接优化既有实现，不新增 Python
业务替代。消除第二个及以后 unit 被通用循环立即跳过字段的临时全树克隆；通用数组和
profile.frames 复用行序号索引，结构比较保规范数值拼写与精确碰撞确认。完整文件校验、
专属全局规约、输出字段、顺序／冲突语义及预算不变。未将输入窄化偷换为删除取证数据。
该变更不修改跨语言职责或持久契约；进度观察的独立接口变更见对应条目和类图。

## 2026-10-20 Fence M2 事实复核：区间索引、时间域与身份

修正诊断账本的三处缺口，仍只登记事实候选，不进入 M3/M4/M5：

- FT/commit 改为既有索引内部的按 Source 惰性区间定位（start 排序 + max-end 树），
  窗前开始的长跨/开区间行不会漏，输出 cap 不再掩盖全扫描；present_signals 按 Source
  一次排序、窗口 lower_bound 取片，cap 达到即停。`scan` 收据暴露实际检查行数。实测
  FT 304→4、commit 203→1、信号 1→1/0。`off` 不建这些缓存。
- present_signals 的 signal_ns 是 Trace 事件时间，改记 `clock_kind=trace`、
  `time_domain=unknown`、`timestamp_semantics=trace_event_time`；
  `role=presentation_tick` 仅作配置声明的候选（`role_basis`），没有 display 时钟映射时
  不产生 observed opportunity，渲染/rate/wait-return 不造机会。
- `frame_timeline_ref` 加 actual/expected 表域，两表同 id 不冲突；FT 覆盖没有真实收据时
  只给 partial/coverage=null，不拿 store.first/last 冒充整段采集；导入失败/空表
  unavailable。真实事实族 complete 收据保持。

验收：账本 + Fence 端点 45 passed，官方 smoke 16/16 exit 0，产物 sha `a10d1114…`；
图册生成/落盘仍为未完成项，见 handoff。

## 2026-10-20 Fence M2 呈现与覆盖事实接线

诊断账本接入既有 `FramePresentationIndex.window_facts`、`ContentPathIndex.commit_facts`、
`fact_family_coverage` 与 `present_signals`，全部在 C++ 内部组合，不新增 7 列 C ABI、
Python 重算或服务容器。`plan_scopes` 在 diagnose 下按 Source 缓存 FrameTimeline 索引，
多窗口复用，不逐窗重建；commit/信号按窗口有界读取。`off` 不新增扫描、旧字段不变，
`diagnose` 只追加，`on` 仍拒绝。

FrameTimeline 只投影真实 token/时间/来源/域/层候选与 source 限定、跨窗稳定的
`frame_timeline_ref`；重复 token+layer 标 ambiguous，不按最近时间强配；
`presentation_claim=false`、`delivery_eligible=false`，不产出 M3 presented_associated。
commit 读取已采集的 batch/vsync/now/size/Names/zorder；`names_complete` 只表示列表完整，
`layer_identity_complete` 恒 false，截断/缺失不能证明某层未换代，重复同名只是 ambiguous
候选。coverage 复用事实族实际收据（binder/present_signals/thread_lifecycle 及 FT 的
capability），整族 complete 不冒充 marker-specific 完整。

观测机会只来自同 display 的显式非虚拟 tick，保留 clock_kind/role/time_domain 且
`delivery_eligible=false`；rate-only 仍 estimated 且 opportunities 为空，渲染 tick、
wait-return 和 VRR/direct scanout 不造机会；requests 仍归 M4。验收为真实 analysis-unit
API 38 passed、原生 smoke 16/16 exit 0；图册生成已验证但落盘仍受限，见 handoff。

## 2026-10-20 Fence M2 提交关联与截断修正

账本不再把窗口起点当作代次边界。`BufferDependencyIndex::buffer_lifecycle` 每行新增来源内
`previous_release_ns` 与 `prior_generation_unresolved`（由全索引派生，不随窗口或行截断
改变）；`ContentPathIndex::flush_candidates` 提供同一 queue+sequence 的来源内精确 flush
计数和有界行。只有下界可信且来源内该区间恰有一条 flush 时才建立提交关联，
`submit_evidence_ref` 指向该行；窗外候选、多条候选、前一代未归还/歧义或缺少下界一律
`unresolved`，窗口内唯一不再当作来源内唯一。层仍只是候选观察组，不声明 PID/queue
生命周期复用，M3 不得把 candidate 当稳定层。

间隔 `fence_wait_pairs` 的截断现在并入账本 `truncated` 并写入 `truncated_scopes`
（`limit=32`、`affected_rows=null`，未提供精确遗漏数）。生命周期截断保留精确
`omitted_rows`；`queue_generations` 只报告 cap，`affected_rows=null` 并使用 `limit=128`，
不再把 cap 填成遗漏数。真实 API 反例覆盖同代跨窗关联不变、窗外候选、未证前界、
前代在窗外仍提供下界、生命周期/flush/interval 截断，M2 账本与 Fence 端点共 31 passed；
原生 smoke 16/16 exit 0。图册在任务临时目录用现有生成器与
`outputs/excel-window-template/node_modules/@viz-js/viz` 渲染通过；落盘 `docs/` 受限，
见 handoff 未完成项。

## 2026-10-20 Fence M2 Buffer 账本接线

M2 诊断账本在既有 `plan_scopes` 组合点按 Source 惰性持有一次只读
`BufferDependencyIndex`，消费 `buffer_lifecycle` 的观测 acquire/release 代次，删除
`unit_presentation_ledger.cpp` 窗口内 `flush_by_sequence` 的提交身份判定。`off` 不构建
也不查询生命周期事实，`diagnose` 只追加账本，`on` 仍拒绝；旧业务字段、预算与统计不变。

资源、层候选与提交代次保持独立：层 `instance_id` 含 source/pid/queue/锚点，`(pid,queue)`
锚点不证明稳定层，缺生命周期只能 candidate/unresolved；提交代次用访问器的 source 稳定
身份，flush 只在同 queue+sequence 且有界区间内唯一时才作为提交观测绑定，acquire 之后的
flush 不倒绑，submitted-only 保留为候选事实；未被消费的 release 只作资源归还事件，
不产生呈现结论。访问器查询成本为 O(资源数 × log 代次 + 输出)，128 行截断有收据，
不等同缺事件。FT/fact_family_coverage/commit 接入与 M3 判定留下一段。

行为验收见 `tests/test_native_presentation_ledger_m2.py` 与既有
`tests/native_analysis_dependencies_smoke.cpp`；产物与日志见 `tmp/fence-m2-handoff.md`。

## 2026-10-20 Fence M2 共享 Buffer 代次窗口事实

在已迁移的 `BufferDependencyIndex` 内新增只读窄访问器 `buffer_lifecycle`（不新增 C ABI、
ReleaseBuffer 解析器或缓存版本），复用既有 Acquire/Release 标记与 `thread_lifecycles`，
输出 source 稳定的代次与原始 release 事实，供 M2 账本后续消费。本轮**未接线账本**，
模式链与既有等待根因、预算和统计不变。

窗口严格半开，保留窗前 acquire／窗后或无 release 的持有代次；同刻且 SQLite row id
无可信顺序时保留事实并标 ambiguous；未被代次消费的 release 以 release-only 原始事实
输出；`eligible_rows`/`omitted_rows` 按唯一事实精确计数。代次索引按 Source 在首次
diagnose 查询时惰性派生，取消或异常不发布部分索引，off 调查不承担新扫描或内存。
行为测试扩展既有 `tests/native_analysis_dependencies_smoke.cpp`，实际结果与产物源码
身份见 `tmp/fence-m2-handoff.md`。

## 2026-10-19 SYS 标记前缀

额外 JSON 前缀定位放入已迁移的 sys_decoder，共用实际全事实与元数据补充调用链。
Python 只装配 mmap／窄 ABI 和定位后的流位置，既有兼容解码器共用同一原生定位，
不复制头搜索或业务规则。正常容器及原根因计量保持；前缀解析属于明确输入兼容
变化，新增 ABI、契约与类图同步，真实文件只读验证，不提交真实 Trace。

## 2026-10-19 指定应用分析与概览检查回执

应用输入、冻结和报告发布保留 Python／前端；范围准入、尾缀匹配、歧义及负面检查
在 C++ ScopePlanner 的实际调用链实现。命中应用问题才裁切范围，未命中保持默认结果
并追加逐来源回执；不恢复无关迁移。研究资料和报告摘录的受控检索仅供 LLM 二次问答，
不增加 Python 根因判定，不将资料中的目标设计当作已经实施。

## 2026-10-19 按请求限速下的分块接入

新增 Python workbench.upload_sessions 负责 HTTP 分块传输和回执，组合既有 UploadSink
容量预留、全文摘要和原子资产发布。属于输入接入职责，不涉及已规划 C++ 查询/根因职责。
普通上传入口保留；浏览器大文件实际切换至四路 4 MiB 分块，拒绝失败后静默回退成整份重传。
settings 保存服务签发的会话身份及已确认索引，重启后可补传；不迁移数据库版本，不改变
既有任务预算、恢复与缓存版本。UploadSink 新增受控 reopen_reserved，契约及 application /
runtime 类图从 uml-model.json 同步生成。旧孤立 .part 不自动回收，旧入口不支持刷新恢复。

## 2026-10-19 Fence 整份 Trace 应用负载选择

直接在已迁移的 C++ ScopePlanner 实现按来源／平台一次计算的应用主线程 Running
负载选择，排除明确 AOSP 系统线程，并接通反查、时间回退与生产者范围约束。Python
仅保存和展示原生决策；显式 TID 保持优先，未找到选定应用帧时不借其他应用。
实际 ABI 行为测试覆盖窗口外负载、系统线程、非主线程、同量、空候选和跨来源隔离。

## 2026-10-19 启动响应与证据图修复

桌面响应端点在 C++ ScopePlanner 的实际启动调用链中补齐；不恢复已删除的 Python
送显匹配器。鸿蒙复用现有 Render／Commit／Fence 证明并约束到桌面事务
实际消费的 RS 周期；Android 使用唯一桌面进程的明确 swap 兜底。Python 只适配已存
端点并复用共用结论标记，前端只显示显式结论关系。原始首因、预算和缓存版本不变。
新增端点字段与示意图以 contracts.md 和 uml-model.json 为准。

## 2026-10-19 Fence 报告质量修复

原生证据投影补齐锁等待规范影响字段，ContentPathIndex 保存已选 Fence 等待事实；
Python／前端仅修正最后一步的五条展示上限、未明确合并、BufferQueue 摘要及 IO 身份
投影，并恢复 Fence 上下文泳道。字段所有权不迁至 Python，不扩展取证范围或预算。
锁影响缺键误计零是授权缺陷修复；不重生冻结基线，不改原首因名称和检测统计。

## 2026-10-19 Fence 应用与 RS 整体调查

在既有 C++ ContentPathIndex／ScopePlanner 接通选定 Fence 批次的合成工作，以及
Harmony 同 RS 进程唯一 vsync 周期的主线程／渲染阶段；复用原事务选择语法和实际
命令区间约束应用关联，按来源缓存紧凑映射。此需求直接修改原生范围与准入，不在
Python 复制、绕过或补判关联。普通入口原首因不变，Fence 新增阶段调查为授权业务变化。
Python 只投影新增阶段已保存结论；维持一窗口一列表、影响降序与原上限，不恢复暂停迁移。

## 2026-10-19 多帧结论恢复统一列表

用户要求撤回逐帧展开。此次仅调整 Python 报告投影与前端：保存的多帧结论接回既有
列表，复用共用结论归并；多帧列表最终按实测影响稳定降序排列并同步证据 rank。
不改 C++ 根因判定、不新增调查、迁移、上限、阈值或统计口径；单帧顺序保留。

## 2026-10-19 线程流水线长帧调查准入

用户新增 RenderThread/CompThread 参与的固定阈值和相对周边异常兜底，后者必须严格
超过半阈值。职责由 C++ ScopePlanner 与已有 WindowSubmissionIndex 的窄事实接口承担；
并行去重、同帧身份、周边基线和准入均在 C++，Python 仅展示依据。超出主线程 doFrame
边界的完整阶段任务接入既有根因查询；不把该准入改成已证明的 Fence 责任或重启暂停任务。

## 2026-10-19 Fence 正确帧的逐帧取证展示

用户现场确认 Fence 33ms 检测、窗口含多个正确帧 ID。原生已保存多帧的补充取证，但
报告只投影单个代表长帧，短帧集合丢失这些明细；本轮只读投影补齐逐帧展示，保留窗口
原首因与统计。另修正 C++ 显式 TID 的 Fence 入口跳过时间回退，查询仍走共用根因内核。
不把无关联的帧内问题改成已证实 Fence 责任，不恢复暂停任务、不重生冻结输出。

## 2026-10-19 独立首帧端点展示

239c139d 的报告修复仅消费原生已保存端点；Python 投影区分分段耗时与自启动起点耗时，
前端展示 time_origin 和缺证据 reason。未新增内核职责或恢复暂停任务；原分析输出、
缓存版本、首根因及阶段统计不变。回归覆盖已知／未知端点和原分段语义。

## 2026-10-18 用户授权后的自动接续

本节取代下文 G00 交付时“仅人工派发后续”的当前执行限制，历史验收记录保留。
领航按原台账依赖自动安排真实子 Agent，模型与推理设置继承父会话，不另建进度表。
用户手动启动 RP01–RP32 首轮研究；自动调度复用已有产物，只接后续独立审查、补证、
二次探索、实现、集成与独立工程验收。作者与审查者分离，不按自报完成登记通过。
原所有权、RS2 交还和五条主线边界不变；不因此自动发布/部署/重启或启用暂停外围任务。
新增权限、涉密资料、重大业务取舍与扩大范围仍交用户确认。

## 2026-10-18 实施协调与历史门禁取代关系

[A00 台账](../agent-tasks/sprint-20261018/ledger.json) 是本周唯一状态表；
[首轮 IO](../agent-tasks/sprint-20261018/io-freeze.md) 与
[集成交付检查](../agent-tasks/sprint-20261018/integration-checklist.md) 约束跨模块交付证据。
A00 只协调与维护契约／模型，A01 独占原生公共接线，A02/A07/A13/A14 各接自己的正式层。
其它编号尚未交本轮文件认领，不以任务包或上一轮 handoff 自动授予覆盖脏文件的权限。

下文旧日期的“待完成原生迁移”“暂留 oracle”和独立 CLI 分工是历史进度；已被
当前控制台单入口、完整原生决策和 Python 接入／编排／报告边界取代。不得恢复旧求解器。
但 runtime 生产接管、隔离补丁闭环、业务观测导入仍需实际交付，不能因目标类图存在就
认定已实现。RS2 资源方案保持原在途交接和冻结接口。P5/P6 保留，冻结输出不重生成。

本周先交独占文件及窄接口，A00 先记必要字段合同，A01 后接实际生产调用，A16 独立验收。
A12 新输入为设计合同；A05 已有候选／可实施方案与 A09/A15 的实施／收益收据分开。
本轮 A00 只做文档／台账检查，无 C++ 修改、总构建、部署、服务重启或数据删除。

G00 将45个实施子任务和32个初始研究/8个独立审查登记于原角色台账；执行 DAG 只读
subtasks.depends_on，ready_tasks 是可人工分派清单。五条主线只服务丢帧、启动慢和响应慢，
[设计映射](../agent-tasks/sprint-20261018/g00-design-map.md) 核准 D00–D18 的生产/消费边界。
B/T/X/Z/C01/C02/P02移出当前派发，旧成果/契约保留；P4不作任何前置。V02–V05独立接续，
公共头/注册A01合入，RS2原编辑权及缓存裁决不转移。成熟子集可滚动集成，不等待研究池清零。
响应增量沿trace显式目标/授权范围，R14→C12→N02→P01负责原生→准入→保存→展示，缺省旧行为。
本次核准只改变协调与设计，不声明新计算/端点/持久化已完成；实际实施仍须构建/行为证据。

## 2026-10-17 BR1 Buffer背压归还方案

现有原生BufferDependencyIndex增加窄的代次／释放前事实接口，OptimizationEvidence
委托纯计算BufferReleaseSolution，复用源码核验和统一建议投影；普通帧、Fence、启动
及已有参与线程共用。不引入平台专用根因规则或Python调度，不将消费者工作加到原等待。
实际Acquire／Release、最后CPU使用绑定、独立工作与正确Fence合同全部满足后才给出
具体重排计划；其余明确一级。外部源码合同不是原生独立证明设备，真实收益待验证。
实现、未覆盖输入及集中验收见[BR1记录](../native-buffer-release-solution.md)。

## 2026-10-17 OA2证据适配与二级方案

已有C++advisor增加窄的OptimizationEvidence依赖，复用源描述中的冻结外部事实，
验证责任线程／生存期、已核组件版本、运行义务及启用源码hash／表达式，接通捕获和
额外GPU同步的具体改法；不增加配方、不重做根因或在Python判断条件。二级方案带
实际启用位置、变换、生效与回退，仍需人工实施和收益验证。设备映射来自采集方，
未附资料或不符合版本的真实数据仍只输出一级。实现、信任边界和本轮集中验收见
[记录](../native-optimization-advice.md)，不得把OA1结果视为OA2验收。

## 2026-10-17 Fence 时间回退修复

C++ ScopePlanner 保留既有时间匹配器，补齐“关联无可分析帧”的回退和 Buffer 关联命中后的
候选优先级；Python 只完整投影保存结论／调查证据，兼容 ms 时长与缺失值，不扩充根因规则。
该回退是用户指定的找帧策略，不是原生 ABI 缺失的静默回退。集中验收记录见维护文档。
同帧参与线程的已有支持结论在原生共用补充投影接出；ConclusionMerge ABI 4 借用标题，
由 C++ 统一占位分类防止未知首条吞掉确定结论。Python 只传入标题／身份并消费返回的归并计划，
不更改原始首条对象、预算、根因准入及统计；升级须同时替换代码和原生库，无 ABI 3 回退。

## 2026-10-17 卓易通／AOSP优化候选接线 OA1

公共C++结论准入后接入离线审查知识与优化候选判定，普通帧、Fence、启动及归并共用；
不在Python扩优化决策，不维护平台专用根因规则。报告仅增加独立候选区，不更改原首条。
二级方案是研究目的，一级解释为资料不足退化；当前有20种有条件改法，尚缺实际业务
条件及设备修改位置适配，不能标成完整二级或86项模式完成。验收与剩余项见
[实施记录](../native-optimization-advice.md)，所有修改后集中构建验证。

## 2026-10-17 六层优化范式设计

新增14类范式、86个模式及当前C++结论的逐项映射，作为外部源码研究→机制诊断→
可实施方案→效果验证的统一设计依据；详见 [模式目录](optimization-patterns.md)、
[结论边界](optimization-conclusion-mapping.md)。本轮没有实现迁移或生产代码变化。
后续按真实纵向案例接通共用原生适用判定、位置／动作与验证，再扩展跨帧和同质版本人口；
不先扩Python规则，不按平台／范围复制业务，也不为模式增加独立类／配置／根因ID。
原首条与统计、预算、缓存及恢复保持；当前阶段事实和局部建议不等于完整优化闭环。

## 2026-10-17 帧根因与原报告证据绑定

帧封套分类、贡献线程补查和窗口身份／范围证据在 C++ 修正，Python 仅装配既有报告字段；
不恢复已退役 Python 求解器。原始实际工作、检测及责任区间保留，帧封套退出根因为明确
业务纠错；未准入等待只进入原结论详情。原生配对接回保存资产与报告，不改匹配算法。
211 项集中回归、11 组烟测、7 组前端检查和真实任务 59949604／2ba27644 通过；具体未知
边界与产物身份记录在 [维护记录](../code-maintainability-review.md)。保持原模板，尚未部署。

## 2026-10-17 卓易通／AOSP Buffer 背压责任链

新增原生 BufferDependencyIndex 与共用补充投影，沿 UnitQueryPort／既有依赖调查接线。
复用已有预算和子根因，不建立另一套唤醒引擎。资源释放关联与整段延迟责任、呈现分开。
unsigned 队列、身份冲突、预算、取消、联合线程和三入口按契约验证；集中验收结果记录于
[专项文档](../native-buffer-backpressure.md)。不覆盖原首条，不更新冻结基线，不改变事实缓存身份。

## 2026-10-17 启动报告与单组状态修复

计算迁移不授权替换既有报告模板。原生启动保存结果通过窄数据适配复用原三页模板，
Python 不恢复启动根因、比较或统计求解；追加的报告计量与同业务统计由 C++ 生成。
single_dataset 不进行不适用的差值完整性验证，真实调度／调查缺口仍保持 PARTIAL。
接口、原始根因和阶段口径见 contracts.md；10 组原生烟测、157 项相关回归及真实任务
3f0322f6 独立生产 ABI 验证通过，原报告资产未覆盖。候选库尚未部署，需部署后手动重跑任务。

## 2026-10-17 卓易通 RS 反查审查

完整 Binder 服务链反查取消固定跳数截断，保留取消／防循环及既有严格身份条件。
原生范围规划保存可选关联断点诊断，缺失不变为未提交或正常；不修改 Python 根因决策。
donghu_tieba_frame 的 76795 无本次 RT 提交点，不能强行对应更早 RS 批次；
已补队列内成功消费序号、DoFlush 替代和精确 Fence 嵌套的硬件提交上下文；
资源释放等待与缺明确 Fence 身份支路仍未完整接通，见 [边界与验收](../native-guest-rs-link-audit.md)。

## 2026-10-17 AOSP 16 P1 续补

依照固定源码点位，沿 P0 共用调查／补充组合点补资源、读回、图形强制同步、Shader 缓存、
列表预取、Compose 布局和本地输入处理；原首条与统计责任区间不变，建议带固定源码和验证条件。
FrameTimeline 可选合成字段原生入库并在唯一关联层保留，不能均摊共享成本或替代目标可见性。
数据库缓存新增明确的字段投影身份，文本／SYS 不变；没有 Python 分析回退或新调度限制。
实施及仍未接通的 flow／GPU 执行／物理输出见 [P1 记录](aosp16-p1-mechanisms.md)。
本轮所有修改后集中构建与验证，结果记于该记录，不以原型或名称命中宣称整个 P1 完成。
验收：新 DLL 构建与 10 组原生烟测、170 项相关回归通过；P0 对照样例原始首条完整对象、
检测指标、分组、人口／计数账本、影响分配与调度状态一致。源码摘要与产物身份核对通过；
真实设备未知率、批量吞吐和剩余 P1 仍未验收，详见专项记录。

## 2026-10-17 控制台入口收敛

独立分析 CLI 与旧内部主控／Provider V2 流程退役。清理按职责与替代证据实施，保留最新运行编排及 P5/P6 知识演进；目标设计尚未接线的状态不等于旧废弃代码。当前实现入口见 `../architecture-implementation.md`，Luna 原始研究见 `../research/luna/README.md`。

原生单元继续承担计算，Python 保留输入校验、任务与工具编排、存储读写及报告。旧求解器配套测试随接口退役，独立的原生与控制台行为验证继续保留，冻结基线不重新生成。代码快照、依赖和退役清单位于 `outputs/console-only-retirement-20261017/`。

## 2026-10-17 AOSP 16 P0 局部落地

共用原生阶段视图修正 Compose 动画误分类、支持实际 RV holder／inflate 标签，并按 Running
并集计量；实际 traversal 只统计独立回调，不把测量布局嵌套当重复遍历。普通帧、Fence 和启动
调用同补充生产器。主线程帧前和唯一关联 RT 尾部以独立上下文范围查询和调查，保留原始首条、
责任分配和统计；缺前帧／歧义／预算缺口保持未知。接口边界见 contracts.md。
全部修改后集中构建、生产 ABI 行为和性能对照；结果记入专项研究及迭代记录，不更新冻结基线。
验收：C++ 构建与 10 组烟测、111 项回归通过；合成样例的新旧检测指标／分组／调度和原始
首条字段／既有证据一致，只追加关联线程证据。未测真实未知率或批量吞吐，详见
[实施验收](aosp16-drawing-source-study.md#9-p0-实施与集中验收)。

## 2026-10-17 内容提交范围汇总接入

提交计数和路径分组由既有 C++ ContentPathIndex 组合点完成，普通雷达与 Fence
都走实际原生范围装配；Python 仅追加保存的补充结论，前端不再单列内容更新通路。
不从“提交／合成批次关联”推断“未丢帧”，完整逐 Buffer 及时呈现验证仍待接通。
字段与边界见 contracts.md；不恢复无关迁移，不重生成冻结基线。

## 2026-10-17 FrameTimeline 与消费节点

新增原生 FramePresentationIndex，标准 Perfetto SQLite 数据库入口与共用 ScopePlanner 实际接线；
同源身份／时钟验证和节点工作取证在 C++ 完成，Python 仅投影可选呈现字段，根因仍为同一套。
原始 Perfetto protobuf、普通 OH 命令事务缺 node Trace 的桥、操作目标可见性仍未完成；
明确记录，不用 Python 回退或时间猜配掩盖。源码、契约、测试范围见
[图层与呈现实施记录](../native-layer-presentation.md)。

## 2026-10-17 统一 OH 事务选择与 Fence 身份

普通帧、Fence 和补充证据不再各自用括号匹配推断事务选择，改为共同 C++ 选择语法；
保持泛用元组接口，ProcessCommand 语义分流在原生完成。补齐 uint64、多事务、半开范围与
提交代次约束，合法 HiTrace 发射封套贯通帧目录和 Fence。根因引擎及原统计不另建实现。
源码依据、业务纠错边界与集中验收见 [续补记录](../native-guest-rs-link-audit.md)。

## 2026-10-17 继续接通 OH 自绘与 AOSP 原生交换

在已有 ContentPathIndex 组合点接入 NativeWindowFlushBuffer，同步 IPC 反查与
RS 消费／合成关联仍为一套实现，harmony／openharmony Fence 共用实际生产线程调查。
AOSP／guest radar 增加非主线程 EGL 提交观测，明确不从相邻 onDrawFrame 猜 GLSurfaceView 身份。
共享 HiTrace 语义名称解析，修正当前关联器尚未接入名称封套的遗漏。
源码依据、提案边界及集中验证结果见 [本轮提案](content-target-jank-design.md)。
没有恢复无关全量迁移，也未宣称 OH 命令事务、目标可见性或物理呈现验证完成。

## 2026-10-17 Fence 双生产者与 radar 内容更新通路

局部接入 ContentPathIndex：Fence 以 queue／seq／RS 周期／批次及成对 Binder service 反查
窗口 UI 或独立生产任务，再交给原根因调查。radar 共用索引，原始检测、首条与计数保留。
契约及未完成边界见 [接口契约](contracts.md)：独立提交可观测，完整目标及可见呈现缺证据时
保持 unresolved，正向“非视觉卡顿”分类尚未完成；不能把提交通路接入等同于呈现验证完成。
实现不迁回 Python；生产 ABI、原生 smoke 与真实 donghu 只读验证在修改集中完成后运行，
具体结果见本轮迭代记录，不更新冻结输出或原始事实格式。

## 2026-10-16 E02 源码发射与执行链优先

实际读取固定 AOSP／OpenHarmony 源码并补齐公开 ability_runtime、window_manager
镜像，梳理发射宏、丢帧和启动的路径／分支／观测边界，见
[源码与点位链路](public-execution-source-map.md)。不把取得文件等同全量机制研究，
也不把上游角色名称等同设备线程或商业桥实现。

本轮先修 P0：公共机制和 FFRT 共享合法 HiTrace 名称封套视图；不更改事实，不复制
业务规则或由 Python 补算。其他帧／启动扫描器、异步端点字段和完整身份链仍需逐项
对照，不放宽为按时间最近强配。接着优先打通触发／启动实例到帧、依赖及呈现的实际
链路，然后给已支持根因增加具体修改条件、反例、风险和验证；最后扩展专项与跨范围
优化归因。集中构建、行为对照及性能记录见外部迭代记录，未自动激活或部署。

## 2026-10-16 原生一致性集成与旧路径删除门槛

本轮补实际生产控制器的逐帧基线参考、全局片段规划、未知分组、窗口与续查契约，
计算均在C++，Python保留输入／快照／发布职责。统一构建后集中跑生产ABI、入口、
恢复与冻结结果对照。旧两份SYS的341.3125785秒基准只复用，不重跑。
已有已知差异或任何行为门禁失败时不删除oracle；不能靠更新冻结基线或忽略业务字段通过。
未标注采用候选盘点／全局磁盘规划／有界批次分析，不代表大目录内存规模验收已完成。


## 2026-10-16 外部直接知识迭代第一轮

后续实施顺序按 [外部优化闭环](external-optimization-loop.md)：先研究丢帧与应用启动
两条端到端源码链，再落实跨帧、跨操作、跨用例、跨应用与跨版本证据／方案契约；
通过真实纵向问题的可落地建议和对照优化验证后扩展专项。E01 ART 阶段识别仅是取证
基础，不是该闭环完成，也不以扩充解释点位代替有用的修改建议。

按用户授权采用 Codex 直接核对、研究、实现和集中验证，不启动内部模型、研究脚本
或其他 Agent。现有能力及剩余缺口、固定 ART 源码依据与验证记录集中维护在
`../external-knowledge-iterations.md`，不将扫描或源码核验视为完整能力交付。

本轮补齐共享 public_mechanisms → EvidencePacket → 原生整单元补充判定的
JIT compiling 与 AppImage:Updating Running 解释。保留旧公共机制编码、原始首条
根因、预算和冻结基线；知识表单独升级并绑定新原生摘要。Python 不增加业务规则。
未实现独立验收集发布闭环、设备构建映射、通用私有扩展宿主或全部公开机制覆盖，
不据本轮交付将 P5/P6 标为完成。集中构建和测试结果见迭代记录。

## 2026-10-16 操作归属迁移缺口

恢复旧 Python 的目录级多来源资格与区间选择行为。Python 继续负责目录业务身份装配，
C++ 负责来源索引、逐来源时钟转换及全量帧归属；报告与比较复用同一绑定，不维护两套规则。
真实内网数据不可访问，使用多采集/多执行/目标基线及 Python oracle 的合成生产 ABI 对照。
历史结论不自动重写，更新原生库后显式重跑任务以重新生成操作归属和比较结果。

## 2026-10-16 Fence 窗口观测身份补齐

Excel Fence/卓易通窗口在 C++ 展开应用帧后，统一控制器只给指标范围绑定观测身份，
导致依赖调查拒绝非指标范围。本次在已有绑定阶段补齐确定性身份，未将规则移回 Python。
旧失败任务状态不重写；升级原生库后重新提交或显式重跑。ABI 形状与类关系不变，
新行为测试通过生产 ABI、事实恢复与 Excel→窗口执行→报告完整路径验收。

## 2026-10-16 普通帧报告迁移缺口

平台准入、精确 RenderThread 关联及责任区间仍由 C++ 负责；Python 不新增补查或
静默分析回退。原生补回无 postAndWait 时的旧版精确渲染回调取证，完整交接继续排除
主线程对应等待。原生提供有界原始预览事实及逐线程调度字段，Python 装配前端预览
格式、相对时间、显示标签并发布；非计算密集的报告格式职责不迁入 C++。
相关行为、真实 SYS 复现与验收产物记录在维护记录；不得以缩略图可显示代替根因一致性验收。

## 2026-10-16 原生默认与一致性验收继续

打包默认配置关闭 Trace Streamer；控制台新任务准入将旧 profile 的官方解析开关
归一为关闭，CLI 使用相同原生默认。恢复不改写既有任务配置，显式官方工具对照入口保留。
诊断 backend 使用 native_cpp_sys，不再将 C++ 原生读取标记为 legacy_sys 或安装警告。
本次未更换服务正在加载的 DLL、未重启服务，升级后新进程使用新默认。

外部工具的计划、排序、预算与候选应用在 C++；Python 只传输和保存恢复账本。
启动报告展示原生已计算的里程碑，IO 文件身份只补充已有请求。六组生产对象 smoke
和集中测试是必要门槛，尚未验收时不以新代码存在证明替换完成。

已确认的剩余差异：旧逐帧比较的行为/位置双路径及正常基线参考，不能用操作级 cohort
匹配替代；旧 unlabelled fragment 规划与新完整事实 inventory 也不是同一统计定义。
须继续迁移实际算法并对照，不能补空字段、重命名算法或重生成冻结输出来消除差异。


## 2026-10-16 内存排查与可用版本门槛

本轮先在 C++ 事实收尾消除 Binder 事件及待配对发送的整行复制，并及时释放已经
转移的线程临时行；不改事实格式、ABI、规则或取证范围，既有类图无需增加组件。
官方导出行身份兼容修复接受零行 ID，恢复验证同步修正，文本源行号仍要求正值。
实测内存与耗时记录在 `docs/native-e2e-budget-followup.md`。内存降低本身不代表
完整集成可用；启动报告、可选工具和全结果一致性缺口通过前，不宣布整体替换完成，
不移除显式 Python oracle，也不要求用户用真实环境替代未完成的本地验收。

## 2026-10-16 真实 SYS 端到端修复验收

旧两份 SYS 同配置、单 worker 的完整运行基准已冻结在
`outputs/e2e-effects-20261016/real-sys/audit.json`：341.3125785 秒，进程树采样
峰值 RSS 2,472,300,544 字节。按用户要求不再重跑旧链路，修复后用
`verify_native_unit_production.py --oracle-audit` 复用其结果与统计，只重跑 C++。
早先原生 39.8482759 秒是预算超限失败，不能计作提速。

本次修正预算接线、函数列投影、启动信封冲突、操作来源映射/去重、跨单元帧数和
主归因帧数；计算归属保持 C++，Python 仅改接入和输出装配。集中构建与验收结果
另见 `outputs/e2e-effects-20261016/`；未通过的完整输出差异不得靠更新冻结基线消除。

## 主控制器与生产接线进度（2026-10-16，未整体验收）

主 Agent 新增 analysis_unit/unit_json 和 native_unit/native_execution，实际 engine、
window_tasks、Excel/自动启动与续查已写入同一个原生执行边界。Python 旧求解暂存为
显式私有 oracle，待完整行为对照后统一删除，新生产路径无默认求解回退。

三个模块交付还须满足 [实际 IO](../agent-tasks/sprint-20261018/io-freeze.md)：
包括物理资产/官方数据库、恢复事实、续查资格、完整窗口/启动与旧业务 schema、
收据文件归并。文件存在不代表这些职责已经完成。主文件严格语法检查通过；新增
边界与恢复测试尚未运行，按用户要求等模块齐备后集中构建、行为、安装、报告与性能
验收。未更新默认库或重启服务，也未消除原有迁移门禁。

## 内部源码统一运行入口（2026-10-16）

现有14个AOSP／鸿蒙bare镜像按public_source_run_order.json逐仓执行，详见docs/public-source-research-runbook.md。命令可不提供新配置文件，直接用--source-root MIRROR --workspace OUTSIDE_CORE --model-config config/perfsage.local.json；浅／部分镜像需要时显式加--materialize补齐固定commit的源码对象。每仓独立覆盖账本，先拿提案交给Agent审视和实施，不自动运行模型代码或同时展开全部仓库。

新增`scripts/research_source_workspace.py --config /data/codrax-research.json`，配置source_root及llm endpoint/model/api_key_env即可。默认状态与Agent目录位于配置同级research-state中，必须在源码根目录之外；这也确保源码ZIP覆盖不影响研究账本。一次运行持续到所选正文研究完成或遇门禁，--limit N限制本次调用量并保留断点；同一命令恢复原快照，完成后下一次运行才捕获新commit增量。--retry-failed是显式再次收费授权，不抹除旧失败。进程级文件锁防重复运行，退出／崩溃由OS释放。

输出generation、各组件commits、文件／分片统计、outcomes及handoff路径。source-handoffs保存代次与删除变更交接，private/agent-tasks保存复用现有契约的逐提案任务包；source_chunks.task记录对应关系。研究状态码0为完成、2为仍待处理，其他异常保持原账本供修复后恢复。此入口为离线Python IO与受控LLM编排，不增加C++数值逻辑、变更在线根因或启动任何服务。API必须是内网允许访问地址；HTTPS默认，HTTP只有显式allow_http=true才允许。

## 2026-10-16 原生完整单元迁移的实施分工（设计，待实施）

用户自行向三个 Agent 分配任务，主 Agent 不启动子 Agent。以
[完整迁移设计](../architecture-implementation.md) 和
`native/analysis_unit_contract.h` 为统一边界：Agent 1 事实／范围，Agent 2 查询／调查，
Agent 3 操作／比较／验证／统计，主 Agent 控制器／两个生产入口／生命周期／统一验收。
分别可使用 `docs/agent-tasks/native-completion-agent-{1,2,3}.md`，主 Agent 的义务见
`docs/agent-tasks/native-completion-main.md`。共享文件由主 Agent 管理，不能多方覆盖。

本批只冻结设计和接口声明，不声称原生整单元或生产切换已经实现。三个模块齐备后
集中构建和验收；旧 Python 计算路径须在实际替换和验证后统一删除，不保留默认静默
回退，也不将合法接入、调度、存储、报告职责一并删除。

## 首次锁机制基线：实际研究和实现（2026-10-16，替代先做增量的顺序）

用户授权取消离线研究每日上限：本轮CONFIG的`llm.daily_calls`和`llm.daily_token_reservations`均为JSON `null`，不是设置极大整数。仍按有限批次推进研究，保持单次请求／超时限制、失败记录、源码证据门禁与人工实施核验。仅此离线配置改变，在线配置及初始化模板默认预算不变。

鸿蒙后续复用同一工作区和manifest，不重扫或复制源码：`run_lock_baseline.py --config CONFIG --baseline-id BASELINE --research --context-file CONTEXT.json`。CONTEXT只含`packet_ids`与`question`，引用已盘点片段，不能提供新的源码位置／版本或模型命令。原失败和超额不清账，每日预算按显式配置执行。八片段FFRT上下文研究已实际返回提案，经Codex复核实现`oh_ffrt_lock_context_v1`；musl两片段重锁研究只确认无可用owner发射，并登记缺口。Ark 63行头文件最初由Codex直接核验；取消日限额后已补齐该头文件和RuntimeLockHolder实现的两次真实模型研究，均不增加未经观测的GC或持锁推断。

新增库需要重新构建；`deliver_lock_baseline.py`支持受宿主固定注册的OH FFRT与Bionic两个新handler，按handler选择实际原生正反例和局部性能检查，不执行提案中的命令。OH复核输入为`src/perfsage/knowledge/oh_lock_context_agent_review.json`，缺口账本为`oh_lock_baseline_gaps.json`。新增能力只有精确FFRT组件映射与对应制品／代码快照通过后启用，旧legacy和其他组件包不启用；无自动服务切换。它改善锁调用后的任务恢复证据，不声称已经找出鸿蒙锁持有者或所有锁等待根因。

以下先建立当前源码基线，不需要上游发生变化。初次执行用`--init`并为七个组件提供`--repository ID=/本地/固定版本.git`；ID及源码范围见`src/perfsage/knowledge/lock_baseline_plan.json`。初始化解析本地HEAD为具体commit，不把HEAD写成在线适用版本；已存在配置拒绝覆盖。公开仓库获取由操作员显式完成，`--materialize`只准备计划选中的Git普通blob。

```bash
python scripts/run_lock_baseline.py --config /data/lock-baseline/config.json --init --repository aosp-art=/repos/art.git --repository aosp-bionic=/repos/bionic.git --repository oh-runtime=/repos/ark.git --repository oh-musl=/repos/musl.git --repository oh-ffrt=/repos/ffrt.git --repository aosp-kernel=/repos/android-kernel.git --repository oh-kernel=/repos/oh-kernel.git --materialize
python scripts/run_lock_baseline.py --config /data/lock-baseline/config.json --baseline-id BASELINE --research --model-config /opt/codrax/config/perfsage.local.json --research-limit 4
```

研究入口复用codrax当前model配置，密钥仅在该进程短暂环境中使用，不写入公开配置、研究包或控制台日志；每次调用沿用预算账本。`--research-path`可限定本轮研究专题，不把其他行标为已研究。模型基线/3返回证据编号，宿主补全固定源码信息，再进入既有SourceVerifier。源码核验成功的提案交给外部Codex实现Agent，不能跳过行为审查直接发布。

本轮实际闭环是Bionic PI锁等待新增handler，而非旧ART包重新发布：读取现有源码 → 当前配置DeepSeek研究 → 源码门禁 → Codex审查并纠正不充分推断 → 修改共享C++调查入口 → 构建独立库 → 统一根因调用链正反例及局部性能检查 → 保存绑定研究的交付收据。

```bash
python scripts/deliver_lock_baseline.py --config /data/lock-baseline/config.json --baseline-id BASELINE --candidate-id RESEARCH_CANDIDATE --review-file /path/to/review.json --library /path/to/actually-built-kernel.so
```

交付脚本不生成代码，不执行模型提供的命令；实际代码由外部Codex在受用户授权的开发流程中实现。检查命令固定为宿主脚本，缺少新原生符号、源码绑定或行为验证会失败。旧ART库不能用来验收该新增能力。public包仍为待审批，部署需真实组件构建映射及既有审批门禁，未自动修改服务。后续初始基线任务继续使用同一manifest，不切成“只研究差异”。全选定源码覆盖不代表所有锁机制完成研究，更不代表所有商用版本适用。

## P5/P6 锁机制流水线（2026-10-16）

以下保留最初pilot阶段记录，不代表随后首次基线的新增Bionic交付：该阶段停止扩充内核，只实现离线编排、版本范围、不可变知识/制品资产和运行组合门禁。沿用scanner/research/SourceVerifier/store/implementation检查能力，增加pipeline、packages、applicability及runtime窄边界。锁机制已有C++handler，不重复生成计算代码；未知能力必须交接受控实现，不能把研究JSON当作新算法。该阶段原生二进制未修改，实际调用仍由既有source/scenario内核执行。

锁pilot先用已审核公开ART材料机械导入、实际原生三类检查、待审批收据，再以测试状态验证staging审批/激活/版本选择/回退；未配置外部Agent和真实质量验收，不声称自主写新内核或自动生产发布。治理快照经业务装配附输入身份并进入缓存版本，在线不实时调研/扫描。内部插件SDK和跨版本历史结果检索不是本轮交付。

### 锁机制流水线操作入口

首次准备/检查（Windows使用项目Python的完整路径替代python；Linux同一入口）：

```sh
python scripts/run_lock_evolution.py --workspace /data/codrax-evolution --source-repo /repos/aosp-art.git --library /opt/codrax/build/libperfsage.so
```

仓库必须含已审核ART commit与blob；默认不联网取源码、不调用模型、不批准发布。输出config、candidate/package/evaluation ID及待审批或失败状态。再次执行复用源码库存及同一包的验收；工作树已变化会生成新的独立候选副本，不拿旧收据冒充新版本。首次旧方案因其他窗口改源导致验收过期的失败记录保留；现在在独立content-addressed code-snapshots中检查，原工作树继续开发不影响已冻结副本。复制范围仅public core的src/native、脚本与Python测试，不复制Trace、工作区数据库、凭据配置或虚拟环境。检查命令、制品、源及冻结验收副本变化仍拒绝。

外部Luna仍可使用已有export-research导出包、import-proposals核验，再pipeline-stage；内部API开启后，once/watch会把research/2结构化结果直接接到同一pipeline，不需人工再次导入。config的llm提供endpoint、model和api_key_env；密钥放环境，不写提案或交付包。沿用每日调用/预留token上限，失败不退额度、不自动无限重试。无变化blob不研究；脚本能处理的已有handler打包不消耗模型token。未知handler输出implementation-requests，不执行提案中的代码/命令，可用原prepare-implementation交给隔离内部Agent；现有私有SDK尚未接通时返回接口请求，不能说成已自动生成可用新内核。

使用同一个配置文件操作（将ID替换为实际输出）：

```sh
bash scripts/run_capability_evolution.sh pipeline-evaluate /data/codrax-evolution/config.json --package-id PACKAGE
bash scripts/run_capability_evolution.sh package-approve /data/codrax-evolution/config.json --package-id PACKAGE --evaluation-id EVALUATION --actor REVIEWER --channel staging
bash scripts/run_capability_evolution.sh package-activate /data/codrax-evolution/config.json --package-id PACKAGE --actor REVIEWER --channel staging --expected-generation 0
bash scripts/run_capability_evolution.sh package-freeze /data/codrax-evolution/config.json --channel staging
```

REVIEWER须由操作员加入release_approvers，默认空列表，脚本不会自行添加审批人。staging用于受控验收；production在本pilot中因没有独立质量验收而拒绝批准，不能把回归通过当作机制因果正确的独立证明。`pipeline-evaluate --force`只用于明确重跑失败检查，不修改冻结答案；改变验收输入需重新stage。

正式质量验收由quality_reviewers中的授权复核人通过`package-record-quality --package-id PACKAGE --evaluation-id EVALUATION --actor QA_REVIEWER --quality-report FILE`登记。报告schema为codrax-independent-quality/1，必须包含package_id、evaluation_id、kernel_digest、core_snapshot、holdout_manifest_sha256、ground_truth_sha256、developer_corpus_sha256、disjointness_evidence_sha256、verdict=accepted和limitations数组。散列引用应指向真实留出集、真值与不重叠证据，不上传原始涉密数据。程序只核验绑定、格式和授权；外部结论真实性由复核人负责，不包装成自动独立验证。本轮未提供或代填真实报告，默认质量复核人也为空。

在freeze前补齐操作员构建清单，例如：

```json
{
  "component_builds": {
    "weekly-build-1": {
      "schema": "codrax-component-build/1",
      "components": [{
        "component": "aosp.art",
        "repository": "https://android.googlesource.com/platform/art",
        "commit": "ed6c006bd06ae060bd9698fd2cb25c4865512ec3",
        "mapping_evidence": "实际构建清单的受信引用，不是产品版本号推测",
        "capture": {"tid_namespace": "linux_tid"}
      }]
    }
  },
  "source_builds": {"替换为已登记原Trace的64位内容SHA256": "weekly-build-1"}
}
```

这是结构示例，不证明真实设备使用该源码；未获得真实构建/采集证据不要照抄启用。一个构建可含多个组件，各自映射；两个产品或周版本不能凭名字互认。对旧版本可保留多项已审核commit及对应验收，或将作业送到对应旧快照与制品；新内核散列变化也须重新验收，不能仅改配置声称兼容。

部署主控与全部worker使用package-freeze输出的**同一文件引用**设置`PERFSAGE_EVOLUTION_SNAPSHOT`，并使用该评估绑定的Python候选版本与原生制品。不会在当前运行中热读通道latest；激活新包/回退后为新进程生成对应快照，再正常部署切换。源身份由接入/缓存装配传入，窗口水合和启动共用，不接受前端提交eligible或任意build_id覆盖。没有构建映射只审计缺口，基础分析仍可运行。

回退/停用同样要指定读到的通道代次：

```sh
bash scripts/run_capability_evolution.sh package-activate /data/codrax-evolution/config.json --deactivate --actor REVIEWER --channel staging --expected-generation 1
bash scripts/run_capability_evolution.sh package-freeze /data/codrax-evolution/config.json --channel staging
```

后台沿用原`run_capability_evolution.sh start CONFIG ENV_FILE`的独立Linux服务；本次未启动后台服务或改动控制台部署。API未配置、未知handler、独立质量真值或审批未完成时会停在对应状态，不伪造“全部演进完成”。

## 原生分析会话单次执行（2026-10-16，进行中）

Agent 1 集成批次：SYS／事实构建仍由同一 C++ Builder 完成，原生会话和证据装配改用
Store 的只读借用接口；PSFACT3 校验、PSFACT2 兼容及已注册索引寿命以行为测试核对。
验证包含解析器错误经一次 execute 传出、UTF-8 替换后根因名称、保存／重开后的查询
一致性、取消后再次执行、关闭句柄保护。Agent 2 文件不在本批次构建／调用范围。

分工中第 3／5 项：新增 `analysis_evidence` 负责原生证据装配，直接复用共用帧内核，
包括 Java monitor、D caller、IO 文件权重、优先级时长、同 CPU 中断、GC／网络 marker、
13 类函数补充机制及公开机制。单次执行内部消费这些结果，Python 不参与取证调度。
当前只有显式线程窗口接通，尚不能替代控制台／CLI 的整个分析单元，未删除 Python
生产路径。测试与性能结果须以本轮实际产物记录为准，不沿用旧通过数量。

给其他 Agent 的接口边界：解析 Agent 继续拥有 fact_store／SYS 事实语义；依赖 Agent
以独立 analysis_dependencies 模块提供原生源查询与依赖结果；集成在 analysis_session
装配。集成本轮仅在 SYS 新增事实段外加参考构建宏，在 fact_store 的暂未使用 helper
加 maybe_unused，均不改变解析行为。不要覆盖其他人在这两份文件中的改动。

本次用户明确要求：Python 保留大颗粒度任务编排，输入进入一次 C++ 执行后，
到结构化结论产出不再经过 Python 的分析步骤编排。迁移的正式落点为原生分析会话，
内部复用已有源查询、帧、依赖调查、对应与统计内核，不以 Python 外层函数包装替代。
原生事实导出／分阶段查询 API 仅供事实对照和内部模块验证，不能据此启用新生产路径。

已经写入但尚待完整验收：SYS 容器元数据及事件解析、五态连续性、marker 栈、
异步端点、IO 分类、资源配对、生命周期和持久事实存储；高频 wake／priority／频率
使用紧凑数值记录。正在整合一次执行、共享索引和结论交付。C++ ModelPort 预留受控
模型决策的窄接口；真实模型传输与行为验收不属于已完成能力。

切换门禁：全事实逐族一致，原始结论／追加顺序／影响统计一致，普通帧、Fence、
启动、操作及双侧对比都走实际单次调用，预算／取消／恢复不回到 Python 中间求解；
同两份真实 SYS 的隔离进程耗时与 RSS 对比留证。当前不宣称迁移完成，不改冻结答案，
不因支持范围不足静默回退或缩减事实，不自动替换服务。

## 锁等待链闭环（2026-10-16）

沿已迁移public_lifecycle增加紧凑锁索引，C++一次注册解析marker并校验进程／线程生命周期、真实调度等待及owner唤醒，Python共用原查询队列交付owner事实。场景内核增加lock family而不是伪装成IPC／task；共用investigation tree调查Running、Runnable、IO及上游锁／IPC。原始首根因保留，仅追加有界解释。修改Sleep子事实交付的禁止场景重入标记传播，避免锁循环通过旧唤醒取证路径反复开启预算。没有扩大为全量调查引擎重写，也不自动恢复无关架构任务。

## 操作多执行覆盖修复（2026-10-15）

local_tools 保留既有身份和时间规则，补全已提供操作目录的隔离；operation_display 是有界报告选择器，不承担帧匹配、根因或统计计算。operation_report 与 case_checkpoint 共用该选择器及覆盖契约，正常目标的基础解析事实保留至执行批次的操作对比完成，仍跳过根因深查，再统一释放。报告保留全部执行目录而非仅保留有展示帧的执行。原生内核未改；已有计数合并继续调用原生 diagnostic_counters。详见 contracts.md 同日章节的业务变化与收据兼容边界。

## Luna R03 端点补充的实际接通（2026-10-15）

通过已固定的HiTrace 0f54bbf905b0cb7323577d281f015d65e0a91487和官方Gitee SmartPerf c21254d8454983973be49ccf67953899c41bd467核验3项提案36段源码，输入矩阵39段外部源码一致。核验只读取配置仓库，提案仍不自动发布。codrax的两项旧工作树引用单独对照，不以其旧blob证明当前代码。

本轮落点：trace_lexer原有扫描保留原始S/F；官方adapter补回cookie/来源；Source输入装配交给C++ create_observed及有界异步观察查询，再进入共用scenario evidence和FFRT解释上下文。没有在Python重写配对或gid映射，也没有从callstack反推孤立F。版本化解析和分析身份分别升级，旧结果不重写。原生SDK/后台晋级、二进制端点直接提取、通用ready/terminal规则不属于本轮交付。

## SYS 原生 filemap 补取与速度边界（2026-10-15）

针对官方 SQLite 缺少 mm_filemap payload 的真实缺口，局部扩展现有 native/sys_decoder.cpp，不重造另一套调度、帧或根因引擎。旧解码器仍逐事件生成文本字段、全事件排序，并由 Python 构造语义对象；新窄路径仅保留文件身份事实，页遍历和排序落在 C++，Python 只装配元数据、写私有导出表和投影窗口查询。原 ABI 2 保留，新增独立 filemap ABI 1；没有静默 Python 替代实现。官方源码尚未构建验证，未修改或替换 bundled Trace Streamer。

真实 SYS 验收必须同时比较选中事件的时间/线程/CPU/dev/ino/order 哈希及耗时，明确 OS 缓存未控制，官方全量导出与窄扫描工作量不同。`scripts/benchmark_sys_filemap.py` 提供隔离子进程和逐文件留证，不将补取速度冒充完整 Trace 解析或端到端报告速度。默认库和服务不自动替换。

## Luna R03 补充研究的局部落地（2026-10-15）

四项提案16段原文和观察矩阵25段固定源码核验一致。源码未证明新的通用ready/terminal/wait-owner协议，故不生成这些确定性根因。本次只扩展C++的FFBK调用点观察，依托现有源注册/共用查询和FFRT解释投影；原始第一根因、查询预算、状态测量及生命周期列保持，新增窄block-sites accessor与UML同步。public机制版本升为6，解析缓存不变。原始异步endpoint的保留与映射需要先固定HiTrace/TraceStreamer输出契约，不将此缺口用Python推测补齐。

## FFRT 分段执行与唤醒观察上下文（2026-10-15）

沿覆盖账本 F03 增加原生任务上下文访问器，不扩大为通用扩展加载或全量迁移。FFWK 解析与执行标记共用 C++ 解析器，源注册计算进程内任务的上一执行段及片段间观察标记；Python 只投影，实际共用查询和 public CPU 解释携带该信息。多个标记保留计数而不指定一个，既有输入与第一根因不变。分析机制版本升为 5，解析缓存不变；部署需重建内核。

尚不能证明逐任务 Ready、最终完成及等待对象。补充研究交接见 luna-r03-lifecycle-addendum.json，已列明提供给 Luna 的文件、源码版本、问题和四份交付物；等待研究不阻止其他已核验公开机制继续实施，不自动运行模型或发布新库。

## 核心 IO 分支及文件折算明细可见性（2026-10-15）

保留已在 C++ 计算的 IO 文件分摊，修复原 Running 待确认遮蔽 supported IO 分支的报告选择。results._display_hypothesis 统一普通／窗口／启动的已确认分支展示，已确认原主根因始终优先；窗口保存 original_hypothesis 审计并恢复 IO 已计贡献。scheduler_state_explanations 和主根因投影把既有 io_detail 传到每条结论，前端只显示路径／原始身份、次数及折算影响，不再因补充身份丢失其他文件表。仅业务结果投影和证据展示改变，未增加 Python 根因规则、未重算原生数值、未更改 ABI／事实缓存，也不重生成冻结输出。

## IPC 等待链与 FFRT 生命周期源索引（2026-10-15）

新增 public_lifecycle C++ 模块，不要求外部工具预先生成 IPC scenario_records：从已有 Binder 原始事件推导可证明的四端点与等待交集，再复用现有 scenario 调查和根因规则。FFRT 点位识别提取到共用 ffrt_markers.h，普通／executor 执行与生命周期采用同一身份解析。Python 新增仅为源字段装配、句柄生命周期、结果投影和预算内查询队列；删除 collect_evidence 中两套重复的 worker 查询装配，复用单一物化 helper。

本次属于新的追加调查业务能力，不改变第一条根因、旧显式记录次序或总查询预算；分析身份升级 public-mechanisms/4-lifecycle，解析缓存不变。FFRT ready／terminal 点、缺失 actor 生命周期和驱动完成事件仍不推测补齐。不恢复无关迁移，也不自动更换运行服务。

## R02/R03 原生落地（2026-10-15）

将 FFRT 执行 Running 贡献追加到现有 C++ public mechanisms，把 IPC 原始 flags 交给 scenario ABI 2 裁决，不在 Python 实现单向位判定。继续使用现有批量调查树，首条根因与既有无 flags 行为保留。内部实现任务包同步写入实际 ABI 及 schema 资源名，仍明确 private SDK 未实现，不能将公共数值 ABI 当作可动态加载插件接口。

验证采用正向、反向、缺失证据、原生整帧调用和显式旧库数值对照；现有两份 Trace 的有界 32 范围仅验证原六类机制保持一致，不代表完整报告或新机制真实命中。原生测量采用 scripts/verify_public_native_regression.py；不重写冻结答案、不自动切换运行服务。公开覆盖账本按子机制记录交付，不把整个 IPC／FFRT 主题标为完成。

## P5/P6 公开基石优先与内部交接（2026-10-15）

不恢复无关全量迁移。公开与内部演进使用同框架、隔离实例，线上仍是单一主内核加获准扩展。公开覆盖账本 public_foundation_plan.json 的 14 个主题作为有限可审计范围，不能以一轮 R01 宣称完成。

实施次序：先持续补全公开高频关键路径（送显、IPC、FFRT、锁、启动、完整性），每项完成源码、观测、反例、原生决策与验收；并行提供内部交接脚本、命名空间和 IR 约束。之后实现原生扩展 SDK、隔离宿主及批准制品注册，验证确定性和故障隔离；最后接独立验收与受控激活。未经接通验证的 manifest 不能进入线上。

本轮交付了离线 IR 准入、私有实现任务包、Linux 验证入口、覆盖账本以及三项 IPC/FFRT 固定源码候选。运行检查尚不是独立验收；SDK／在线加载／发布闭环未完成。内部 Agent 在该阶段可审核提案和开发独立模块，不能假装已能从线上核心调用。公开候选与内部候选分别记录，不修改冻结输出，不把内部源码放入外部发行包。

## Fence 有界生产者范围与帧前根因（2026-10-15）

按 donghu 场景将 Fence 范围推进为 ABI 2：起始锚前两个真实 Fence 结束是回溯下限，未找到起点应用帧仍保留终点帧；禁止越界候选及帧前补查。已有忙碌间隔准入局部迁入 C++ perfsage_busy_frame_scope，鸿蒙交付周期不足以归因时仍调查范围内明确忙碌帧前工作，不被多短帧降级。RenderThread 需精确匹配才联合 CompThread 根因；无匹配时主线程独立分析。多短帧的终端／前序未提交分类迁入 perfsage_window_submissions，Python 统一消费并投影证据。此为用户指定的范围、长帧优先和解释分类业务变化，不重生成冻结基线、不扩大非窗口业务或恢复演进任务。

## 离线研究交接门禁落地（2026-10-15）

研究增量可导出给 Luna，完整提案可通过 CLI 导入服务端配置的仓库进行固定源码与原文行号核验；合格候选等待人工因果/行为审查，不进入在线内核。Python IO/编排实现复用 EvolutionStore，不新增并行知识服务。18 项测试通过，R01 4 项/80 条证据实际导入和重复去重通过，无模型调用/发布；入口用法见 README 的“Luna 提案交接与离线证据门禁”。下一门禁仍是独立行为测试和批准，不是把 source_verified 当作机制已验证。本轮不展开版本管理，不自动部署或启动后台。

## 原 9 项 Fence 回归的收尾（2026-10-15）

已在共用 C++ marker 分类器取消对 rate 必填的错误假设，保留 exact CommitLayers/vsyncId 和 CompThread_ 约束。由遗漏前驱造成的 8 项窗口/帧前工作断言以及 1 项旧内容复用断言恢复，原有测试未改；新增 5 项反例与缺 rate 用例。reverse_fence_chain 共 22 项通过。扩大统一验证 154/156 通过，剩余两项旧问题及修复前库对照记录见 code-maintainability-review 同日章节，不宣称全量通过。分析收据使用 fence-association/2-optional-rate；服务尚未切换。

## R01 调研交付与接入（2026-10-15）

首批与补充研究的可验证部分已接入共用原生机制路径：共享事务批次严格解析、RS 硬件提交阶段 CPU 测量、离线源码定位和条件化调查指导。无需在线即时调研，保留既有设备格式和第一根因。源码核验 30 文件/80 摘录吻合；新库 105 项集中回归通过。已有 Fence 套件的 9 项失败在旧库对照也存在，不据此扩大本轮或宣称全链路验收完成。详见 code-maintainability-review 同日记录及补充目录中的 codex-implementation.json。服务未切换。

## 单帧结论按统一 ID 收敛（2026-10-15）

按用户最新要求将原 `(scope, root_cause_id)` 改为单帧内 `root_cause_id` 唯一。ConclusionMerge ABI 3 在 C++ 内跨归属、请求、锁组和不完整 marker 收敛同 ID；通用根因升级后再次闭包归并并扁平化 owner。Python 仅装配公共 ID、恢复证据和多来源详情，移除 Java 锁及窗口报告的独立预合并／过滤规则。公开根因别名继续由同一原生注册表维护，规范化结果不能被旧 state_hypothesis 覆盖。固定首根因名称、顺序及已计影响不变，不累加重叠测量，不重生成冻结输出；本次按 ID 减少行数为显式业务变化。模型候选仍单列，来源归属保留为详情，不据标签合并推断新增因果关系。部署须重新构建原生库，旧 ABI 明确拒绝。

## 2026-10-15 工作台大小分析队列

`analysis_queues` 为 Python 调度准入策略；`worker_capacity.analysis_trace_count` 只统计冻结输入观测。Scheduler 沿现有 jobs、启动门与 allocated_workers 装配两个逻辑队列，不新增服务或配置。阈值为部署 workers 两倍；小任务优先但保留大任务推进容量。运行中的分配及恢复契约不变，未知输入保守归大队列。具体份额和旧满额任务限制见 contracts.md 同日章节。不涉及 C++ 内核迁移或冻结分析输出变化。

## 操作整体帧匹配与基础展示（2026-10-15）

本次局部迁移匹配候选接纳与新证据排序到 sequence_matching.cpp 的 perfsage_operation_candidates，Python operation_frame_matching 仅打包轻量证据、绑定和恢复标签；原特征查询、事件事实、既有相似性及单调分配继续使用共享组合点，不引入新的 Python 接纳规则或默认回退。版本／共享入口共用 case execution 里的匹配，不按 Trace 切分。同业务身份的来源片段、正常基线、未丢帧目标上下文共同纳入；修复执行 ID 别名遗漏和跨来源重复帧号定位。

分析政策升级使旧匹配收据不被冒充复用，解析版本不变。修复全局 case 汇总丢失帧匹配契约；保留已作出的决定及原第一根因，不重新推理。操作页合并同操作各片段为每执行一张双侧图；三类页面共享展示样式，应用／用例／操作对比统计口径不变。真实数据的匹配改善须重新分析验证；旧保存结果可重渲染查看样式，不能据此声称新匹配效果。

## P5/P6 Luna 提案交接（2026-10-15）

按最新决定暂停继续编写分析功能，先固定研究与实现边界。Codex 负责架构、研究任务包、提案核验与最终 C++ 实现；Luna 只研究版本化公开源码、补充证据和提出可证伪机制，不直接修改生产仓库或自行发布。交接文件为 `p5-p6-luna-research-plan.json`，来源目录为 `src/perfsage/knowledge/public_research_sources.json`。

处理顺序：冻结版本与任务包 → 脚本筛选增量、符号及调用上下文 → Luna 分批返回提案 → Codex 逐项核对源码、事实可得性与反例 → 批准实施范围 → C++ 实现 → 单模块集中行为/性能验证 → 显式发布新版本。自动扫描和提案可以后台持续运行；实现、晋级与部署不是无人值守动作。一次只研究一个机制族，避免全仓反复送模型。

第一批：绘制/送显依赖身份、等待/唤醒与 IPC；第二批：任务执行/FFRT、GC、启动/生命周期；第三批：日志/三方框架及跨版本轻量摘要。每项可独立交付，不等待全量知识完备。P5/P6 不承诺收集到所有商业实现或秘密机制；无法公开证明的部分单列缺口，不猜测补齐。

本次暂停点：首批五种公开机制及薄绑定已写入、v3 原生库已构建；增量研究与预算模块已有初步实现。原生机制、共用调查回归及离线研究合计 59 项集中测试通过；不等于全量真实数据或生产端到端验证。独立发布评测器、通用代码候选编译/晋级、生产 Linux 后台服务实机验证尚未完成，不得标作 P5/P6 完成。在线新任务确定性准入是本轮新增行为，其完整控制台集成仍待验收；服务尚未切换到新库。

## 基线全量检测恢复（2026-10-15）

按用户收敛范围，仅取消基线输入跳过及基线指标按目标问题操作裁剪；不实现跨版本匹配索引或免解析复用。目标正常的深查剪枝与基线支撑角色保留，检测和数值归约继续走现有实现。接纳政策升级 target-demand/2 并进入 analysis fingerprint，拒绝旧部分测量 case 收据误复用。最终指标与报告继续按现有结果存储保留，任务工作缓存仍在成功发布后清理，不改暂停／失败恢复和外部数据所有权。

## 统一集群／Agent 监控及效率统计（2026-10-15）

按用户要求合并两个入口，统一“集群监控”页下展示效率概览、计算节点、Agent 状态。旧 codrax 意图仅做导航归一，不保留重复 UI。新增登录保护的 performance API；工作台仅统计分析任务，最终尝试去重，平均执行耗时包含已结束重试；runtime 新计时投影与 claim／commit 同事务记录，重试或重复确认不重复计数。控制台任务／小时、集群单元／分钟、Agent 调用／分钟明确分离；真实 Trace/h 尚未采集，不做比例猜测。

Python 仅处理运行元数据、SQL 聚合和前端展示，未改分析规则或 C++ ABI。SQLite／HTTP 组合 6 passed（11.30 秒），统一页面 DOM／分页／指标口径和既有完整 UI 行为通过。原 UI 测试期望旧 Agent 页标题导致一次失败，按用户明确的导航变更修改该项断言，其余原断言不变；冻结分析基线未改。PostgreSQL 投影／计时验证另见 outputs/postgres-source-verification-20261015/cluster-efficiency-proof.xml。生产控制台集群切换、真实 Trace 吞吐及五机性能尚未验收，服务未重启。

## P4 集群监控页（2026-10-15）

控制台新增独立集群监控导航／页面和登录保护的 cluster/nodes API；ClusterMonitor 从原 runtime node／grant／unit 只读投影，分页并限制每节点工作明细，不新增第二任务权威。节点心跳单独存储，Temporal run_worker 上下文定期上报 CPU、内存和整机网络吞吐；单纯注册保持未知、超时保持资源占用、心跳不解除隔离。Python 职责为运行监控／SQL／展示，没有分析规则或 C++ ABI 变化。

CLI 可经 PERFSAGE_CLUSTER_MONITOR_DSN 只读接入 P4 PostgreSQL，不初始化表或连接正式库。当前未配置时页面显示尚未接入，不伪装已运行集群。部署需配套 Worker 初始化、只读账号及驱动；没有自动重启服务。用户手册、接口与 110 类权威 UML 已同步。

SQLite 投影测试、HTTP 登录／错误脱敏、前端节点卡片／分页／过期指标测试通过；PostgreSQL 投影与 Temporal SDK 组合 10 passed（11.41 秒），临时数据库已停止；遥测缺失不影响心跳 1 passed（0.88 秒）。证据 outputs/cluster-monitor-proof-v2.xml、cluster-monitor-proof.xml、cluster-heartbeat-proof.xml，以及 outputs/postgres-source-verification-20261015/cluster-monitor-proof.xml。既有完整 UI 行为脚本通过；第一次执行缺少脚本要求的 app.js 参数，修正命令后通过，未修改原断言。首次节点投影测试未声明内存额度导致 claim 拒绝，仅修正 fixture 并断言 claim 成功，未放宽资源契约。仅 DOM 行为验证，未进行真实浏览器视觉验收或真实多机吞吐测试。

## P4 独立调查执行接通（2026-10-15）

新增 runtime.deepening / deepening_source / deepening_executor / deepening_child：独立任务按方案／授权配置幂等登记，一帧一工作单元；固定观察身份绑定预算。节点只复制选中源，直接索引读取已提交 analysis 的选中帧前置分析，复用已有 Codrax 请求、prompt 与结果适配；不重新解析 Trace。实际受控子进程及模型孙进程沿现有 ProcessWorkExecutor / ProcessTree 运行，取消先停止准备与进程树，再回收私有输入。原 CAS／共享源不删除。

共享模型健康账本新增 profile 绑定、观察唯一执行结果和熔断表；同域／同配置跨任务累积已知结果，三个至少 1200 秒的超时且占比至少一半时，原子拒绝后续 reserved 消费。重放不重复计数、不改写历史执行结果；既有在途调用继续收尾。不将模型候选直接发布为已验证根因，也不改确定性报告或冻结输出。计算规则仍复用已有 C++；新增 Python 仅负责输入 IO、SQL 运行控制和受控工具调用，无新数值规则或原生 ABI 变化。

验证：独立任务注册 3 passed（7.05 秒）；源物化／索引选择 2 passed（10.27 秒）；真实模型传输 fixture 1 passed（5.90 秒）；深化组合 8 passed（33.78 秒）；新增模型孙进程取消及原有进程测试组合 4 passed / 1 failed（24.16 秒），唯一失败为原 0.3 秒租约测试未等到启动标记，隔离重跑原断言 1 passed（4.15 秒）。取消测试首次发现 Windows Job 已停但继承日志句柄短暂未关闭，ProcessWorkExecutor 仅对 winerror 32 在已证明停止后有界重试，未删除失败时不释放存储额度。源测试首次两个失败为合成 source ID 不符合 source- 前缀契约，仅修正 fixture 未放宽规则。PostgreSQL 最终 3 passed（23.03 秒），临时服务已停止。证据 outputs/runtime-deepening-all.xml、runtime-deepening-stop-v2.xml、runtime-deepening-stop-isolated.xml，及 outputs/postgres-source-verification-20261015/deepening-execution-proof.xml。

阶段边界：真实进程测试使用确定性本地端点，不是模型效果或生产数据验收。执行器目前绑定单份冻结方案，生产多任务组合、源 CAS 清理后的授权重新获取、显式熔断复位、独立盲审、因果验证及结果修订发布仍待实现；因此不启用现有多单元模型配置，不把 P4 或全部架构标为完成。P4 控制台单一权威与 Linux 实机停止证明仍需验收，随后推进 P5 历史／代码／智能、P6 受控演进。

部署条件已确认：用户有现有 PostgreSQL；Temporal 与共享存储需由本项目交付部署指导。当前只做本机临时服务验证，没有获取正式凭据、连接正式数据库或更改现有服务。后续先交付可配置组合及验证，再提供统一入口的部署步骤；不能仅提供目标拓扑就宣称部署完成。原唯一消费接口收尾复验 6 passed（13.44 秒），outputs/runtime-deepening-consumption-final.xml；接口新增可选 profile 未破坏旧调用路径。02-runtime 的 109 类校验和生成通过，Fontconfig 缓存目录警告未影响生成。

## 多用例选择（2026-10-15）

单用例输入选择扩展为 test_case_names，selected_cases 统一解释新数组和历史标量，接入版本下载与延迟计划、覆盖缓存、共享目录筛选、worker 需求、操作／窗口过滤和详情投影。保持未指定时全量行为及旧任务兼容；新数组排序冻结以保持选择顺序无关的幂等。范围编排留在 Python，不扩充 C++ 根因规则或改变统计口径。

## 大型版本映射的响应头等待（2026-10-15）

共享 HTTP 下载入口增加窄 urllib HTTP/HTTPS transport handlers，在连接完成及响应头返回两个边界切换 socket 超时。修复服务端生成大型 io-map.json 超过一分钟就失败的问题；不增加用户配置，继续使用现有 download_seconds 总预算和响应体空闲保护，保持流式 sink、不整文件读入内存。

## 共享目录准备 IO 优化（2026-10-15）

目录发现提取到 input_scan，以准备任务已分配 workers 并发目录 IO，复用 DirEntry 属性，保留清单顺序、后续授权和身份校验。扫描进度展示已扫描目录／文件累计数，取消缺少总量依据的 ETA。不改变分析规则、缓存身份或原生 ABI；此职责属于 Python 输入接入。

## 鸿蒙 VSync 交付判定与窗口图（2026-10-15）

本次用户明确要求的业务变化：卓易通按错过鸿蒙 VSync 的交付链判定，替代应用 B/E 固定两帧时长。DeliveryCycle ABI 1 在 native/fence_chain.cpp 接收应用和 RenderThread 就绪、精确匹配的 CompThread、present 锚点及只读 marker catalogue，按进程＋vsyncId 确认唯一 RS 接收流，计数实际观测的两个错过机会。`rate` 不产生虚构 VSync，Android doFrame 只用作应用帧身份；无鸿蒙时钟证据保留区间调查，不强行继承旧单帧结论。纯 AOSP 原有选择语义保留。反向链的旧按 slice 固定阈值选择长帧规则也移除，复用同一个交付内核，避免入口漏改。

CompThread 只接受 `commitlayers rate:`，完整范围继续并入原共享根因查询。窗口图无论长帧还是多短帧均取完整观察区间及有界候选上下文；不再被长帧图、帧前图或链路阶段图替换成局部视图。主要线程按主线程、RenderThread、CompThread、present fence 排列，按需的因果线程随后出现。独立 selection_events 用青色虚线标出命中帧／异常 fence；红色等编号实线仅表达根因证据。报告投影保留这两个通道，原单帧根因和补充证据可以叠加在完整图上。

这是范围／判定业务变化，旧的无鸿蒙 VSync、仅大毫秒数判长帧的用例不能继续作为新预期；同名 CommitLayers 辅助点位也不再组成帧。冻结 fixture 不更新，不部署或自动打开报告；服务需要使用新构建的原生库后重新分析。

严格构建 build/perfsage-harmony-vsync-delivery-20261015.dll，并显式绑定该库验证：235 passed（14.82 秒）。新用例覆盖短应用帧与 CompThread 跨两个实际信号、变周期、恰好按时完成、延迟回调与 now 时间、同 vsyncId 去重和冲突拒绝、多流／进程歧义、整批原子输出、长帧与多短帧的完整窗口、四类泳道顺序、两个独立标记通道，以及 CompThread 的实际原生根因进入报告。JS 定位标记／顺序测试、既有 Trace 图交互及语法验证通过，109 类／04-kernel 图生成验证通过。结果为 outputs/harmony-delivery-verified-tests.xml。

235 项集中验证排除了原有冻结报告哈希检查和一个无鸿蒙时钟却期望按大毫秒数进入单帧根因的旧测试；未修改这两项或黄金 fixture。首轮扩展中的旧反向链断言还依赖不带 rate 的 CommitLayers 或固定 slice 阈值，未作为新判定的通过依据，不能据此声称整个历史测试集合通过。新原生与报告路径以补充的业务行为测试单独验证。32 个合成交付行／三个实际 VSync、复用 catalogue 的 100 次热调用中位 1.05 ms，仅为判定绑定开销，排除解析与图查询，不代表真实 Trace 端到端耗时；记录 outputs/harmony-delivery-benchmark.json。没有真实远端数据回放、服务切换或自动打开报告。

## P4 冻结调查的唯一消费（2026-10-15）

InvestigationConsumption 接通已登记的调查预留与可信准备／执行窄接口。runtime_investigation_item 与方案同事务登记；独立深化单元持有当前资源 grant 才能消费。源字节在事务外校验，开始调用前原子登记 running；重复运行仅复用同执行身份的 complete 对象。确认丢失或取消保持不确定，不自动再次调用，不回收已消费调查额度。根因计算、预算排序继续使用现有 C++，本模块只处理 Python 运行编排和数据库权威。

集中 SQLite／原生预算测试 8 passed（14.80 秒），临时 PostgreSQL 重放／并发／取消 3 passed（9.96 秒），数据库已停止；02-runtime 模型 109 类校验通过。第一次集中检查的 6 项有 1 项因未指定新原生库而失败，指定已构建 candidate-order-v2 后通过，未修改业务断言或冻结输出。证据 outputs/runtime-investigation-consumption-proof-v2.xml、outputs/postgres-source-verification-20261015/investigation-consumption-proof.xml。

这是执行权威组件验收，不是生产模型闭环：默认节点执行器尚不支持 frame-deepening，源重获取及私有物化、受控模型进程／超时熔断、深化结果修订发布仍待接入。现有多单元模型门禁未解除，控制台未切换集群，P4 尚未完成；随后才进入 P5 智能与历史及 P6 受控演进。本次未修改分析规则、未运行真实 4000 份数据、未重启服务。

## 确定性与补充结论合并（2026-10-15）

新增 ConclusionMerge ABI 2，native/decision_projection.cpp 统一维护公开根因 ID 的别名与归属判定，并负责证据子集与分组裁决；analysis/conclusion_merge.py 只编码实际线程关联、证据身份及投影。确定性与补充结论共用 (root_cause_scope, root_cause_id) 去重键；帧参与线程与上游阻塞依赖分别保留，同类型同 ID 的多线程、多请求或锁位置汇入详情，未知关联维持保守证据规则。Java 锁预合并也必须比较归属，不能先混合两类再尝试恢复。

append_explanations 同时清理已有列表与新增条目，原 evidence_dedup 的 Python 子集规则删除并委托共用原生计划。普通帧、Fence、启动、对比报告与问题汇总共用 ID 注册表；帧内具体补充机制保留至与首根因共同合并，不在提前抑制阶段丢失其规范 ID。原首条名称、顺序、测量和统计口径保留；公开 ID 归一为本次用户明确要求的业务变化，旧 ID 在 original_root_cause_id 可追溯。接口、类图及行为测试同步，需要重建原生库及重新分析，旧报告不会自动重算，不更新冻结基线。

实际严格构建 build/perfsage-conclusion-registry-final-20261015.dll，显式绑定新库集中验证 261 passed（33.69 秒）；覆盖普通帧、启动、递归阻塞、RenderThread／CompThread 归属、Java 锁位置、对比结果、外部报告摘要、操作汇总及线程名投影。JS 语法通过；权威模型 109 类／04-kernel 图生成验证通过。32 条合成结论合并为四个“机制＋归属”组，保留全部 32 个 marker，100 次热调用中位 4.42 ms，仅代表结论组合开销，不是完整 Trace 或规模性能结果。证据为 outputs/conclusion-registry-verified-tests.xml、outputs/conclusion-scopes-benchmark.json。

扩展旧批量对比测试 34 项中仍有 25 failed、7 passed、2 skipped；撤去本次 paired 投影改动的内存参考运行，逐项状态和错误首行完全一致。操作端到端测试另有既有观测列表为空失败，改用本次之前的 CompThread 库仍得到同一失败；该路径尚未产生丢帧观测，未进入结论合并。对照记录 outputs/conclusion-existing-failure-comparison.json。最终集中验证排除了这条端到端检查和原有冻结报告哈希检查，未改它们的断言或冻结 fixture，不能据此声称全项目测试已通过。服务和默认原生库未切换，未自动打开报告。

## 窗口 Fence 接入 CompThread（2026-10-15）

按本次需求，在既有主线程＋RenderThread 联合帧上接入精确反向关联的 CompThread。关联与歧义处理位于 native/fence_chain.cpp 的 FrameComposition ABI 1，Python 只传范围、装配共同事实并投影；不可变索引由 FactQueryIndex 持有，避免每个窗口重新扫描整源链路。窗口查询把匹配范围交给共用 frame_scope，不输出另一个独立帧或另起关联线程根因页。类图 ScopePlanner 的联合输入、注册和匹配方法同步权威模型。更新需要重新编译原生库并重新创建分析；旧报告不会自动补分析。

实际构建 build/perfsage-frame-composition-session-20261015.dll；最终集中 87 passed（9.74 秒），覆盖 CompThread 成为该帧根因、无 RenderThread、独占身份、完整频率时间线、短帧多帧图片解释、原生批次原子性、并发索引复用及恢复不运输句柄。JS 分线程调度表行为与语法校验通过，109 类／04-kernel 图生成验证通过。100 帧／1200 marker 的合成匹配首次注册＋查询 43.89 ms，100 次复用查询中位 0.36 ms／批；这是关联阶段验证，不是完整 Trace 或规模性能结论。服务与默认库未切换。

广泛旧窗口测试为 30 passed／38 failed；关闭本次 composition_scopes 接入的独立参考运行得到相同 68 项状态与逐项失败消息，记录 outputs/frame-composition-window-comparison.json，不更新旧断言或黄金基线。额外非栈检查中仍有既有 blocked_function_id 缺省字段断言失败，本次未改该规则。专项结果及性能分别位于 outputs/frame-composition-delivery-tests.xml 与 outputs/frame-composition-benchmark.json；不能据此声称整个历史测试集合已通过。

## 当前整模块重写 调查与裁决

2026-10-15 冻结语义预留方案：coordinator.freeze_investigation 接通 InvestigationPlans，以已冻结人口和已提交小候选对象为输入。复用 C++ Counter、DelegationBudget、DelegationOrder，按原 unit／batch 次序推进前缀人口与已预留数，固定 observation／source 集合；政策、版本和域绑定。读取未知／超限候选、混合准入版本或阈值、与请求不一致比例、已经启用模型的旧完整分析均拒绝，避免未知既有委托被当零。

方案为 codrax-investigation-plan/1，SQL 外写有界对象后，runtime_investigation_plan 短事务核对请求／取消／域和已冻结人口，策略或内容不能在相同修订内替换。新路径明确采用 reservation 语义：源验证失败不临时换人；与旧 live delegate 的先验证源再选择不同，不改变旧入口行为，而是未来并发的固定集合契约。当前只预留，不执行、不消费。

真实原生人口／冻结／报告等 4 passed（25.03 秒）；非空候选原生顺序、前缀额度和权限／取消等 2 passed（2.62 秒），最终引用域补验 2 passed（2.45 秒）；SQLite／PostgreSQL 6 passed（11.18 秒），临时库已停止。前缀样例人口 11、9，比例 .1，第一片选两项、第二片额度零，总预留二；真实两 Trace 都已被确定性证据解释，预留为零但不伪造缺失候选。证据 runtime-investigation-plan-proof.xml、runtime-investigation-plan-contract.xml、runtime-investigation-plan-final.xml、postgres-source-verification-20261015/investigation-plan-proof.xml。

未重建或更改数值库，使用既有 candidate-order-v2 实际原生调用，完整帧测量及 result 对照保持。未更新服务或缓存版本。源重获取／校验、唯一消费、全局熔断及完整工作流／控制台接通仍待；本轮没有解除多节点模型门禁，也不是完整 P4／P5／P6 交付。

2026-10-15 候选排序原生接管：现有 delegate 删除 Python sort，调用 DelegationOrder ABI 1，原 count／正时长／observation ID 顺序及完全相同键的稳定性保留。通用通道处理任意宽整数及混合浮点，int64 常见路径使用 NumPy 连续列、字符串 blob＋offsets 和 C++ string_view，uint64 正差避免时间跨度溢出。空集直接早停，无默认 Python 排序回退；Doctor 能力已接通。

严格构建首版 candidate-order DLL，44 passed／50.06 秒；发现含手工字符串打包的首版 2000 候选／100 次微基准 2.179 秒，慢于 Python 0.745 秒，因此没有宣称提速。随后严格构建 build/perfsage-candidate-order-20261015-v2.dll，紧凑通道集中 45 passed（47.75 秒），绑定优化后 13 passed（8.73 秒）。验证随机排序 oracle、100 位整数、浮点小数、大整数与 float 比较、Unicode、稳定同键、int64 跨度溢出边界、原比例预算／超时行为及实际新库两 Trace 汇总完整 result 不变。

最终交错 7 轮、每轮 2000 候选×20 次的中位耗时：原路径 0.14542 秒、原生含装配 0.11137 秒（约原耗时 76.6%）。样本波动明显，只是排序微基准，不外推整任务；通用宽数值通道更重，但不降低精度。脚本 outputs/candidate-order-20261015/benchmark.py。证据 runtime-candidate-order-proof.xml、runtime-candidate-order-v2-proof.xml、runtime-candidate-order-binding.xml。旧冻结 JSON 未修改，预算／准入规则不变。跨节点冻结分配、源重获取、受控消费与其他 P4／P5／P6 尚未完成。

本地运行交付：两次更新都经无活动任务和监听身份检查，最终已加载 v2 DLL 环境，实际监听 PID 66532，Health ok／release 810e46837737b45b7f44ff2a。最终更新仅停止旧空闲 PID 66212，不取消任务，未切换 jobs 主权威到 runtime／Temporal。UML 04-kernel 109 类验证通过。

2026-10-15 独立委托候选事实：受控 receipt 交付在已有事实与调查之后复用同一 _delegation_eligibility，按原准入规则保存 audit／身份／排序字段；不改 findings、不重复 C++ 根因，不启模型或暂存源。只取两个准入阈值，不调用可执行路径解析。candidate_facts 与 schema case-candidates/1 小对象绑定完整 receipt；首次发布对照原头部，后续小对象读取验证冻结目标归属和 observation 唯一性。语义准入一律标 requires_source_validation，不承诺源可用。

首轮原 Codrax 行为及实际新库原生交付等 53 passed（41.58 秒）；最终交付／篡改／恢复 27 passed（25.41 秒）；不解析 executable path 的补验 6 passed（2.32 秒）。记录 outputs/runtime-candidate-facts-proof.xml、runtime-candidate-facts-final.xml、runtime-candidate-facts-noio.xml。实际两目标 Trace 的测量、top／causal function、完整 result 与汇总前一致，小对象回读不打开大 receipt；baseline 不进入候选，政策未知和 metadata 超限不视为空成功。

正常恢复只选 header 必要字段，跳过候选元数据；旧无索引格式仍为原显式读兼容。候选裸事实超 7 MiB 标 unavailable，不令主报告失败，外部对象仍限 8 MiB。未改数值库、缓存或冻结预期，未切换服务。冻结候选选择／配额、源重获取与消费、全局熔断及其他 P4／P5／P6 待完成；多节点模型门禁保留。

2026-10-15 任务人口不可变快照：PopulationSnapshots 由 coordinator.freeze_population 装配，读取全部 complete 的已提交小投影，C++ Counter 汇总人口，绑定请求 ref／revision 及完整 Trace commit ID／内容摘要，写 codrax-population-snapshot/1。对象 IO 在 SQL 外，runtime_population 短事务复核封存计划、完整提交、域、取消和既有快照。子集、反序、其他请求和取消均拒绝；相同证据幂等，主报告提交不改变测量快照。再次读取只校验已保存快照的身份／SHA，不重扫分片。

首轮集中 21 passed（25.44 秒）；最终 SQLite／PostgreSQL 权威与快照 21 passed（40.85 秒），临时数据库已停止；实际原生两 Trace 冻结、缓存读取、主报告完成后相同引用 1 passed（26.34 秒），完整帧 result 对照保持。对象写入期间插入取消写事务成功，随后快照发布被拒绝且无登记；源读取被限制为小对象。证据 outputs/runtime-population-snapshot-proof.xml、postgres-source-verification-20261015/population-proof.xml、runtime-population-snapshot-cache.xml。UML 02-runtime 109 类验证通过。

未改数值内核、缓存版本或冻结输出，使用既有 budget-ledger 库；未切换生产调度。这只是测量人口快照，不是候选或调查额度分配；冻结候选／稳定配额／受控消费、全局超时状态和其他 P4／P5／P6 仍待，模型多单元门禁保留。

2026-10-15 独立人口事实与轻量提交：case_population 从事实层 selected_target_jank_metrics 经现有 C++ Counter 归并生成 model_population，与可选 delegate 是否启用无关；旧 delegation／前缀预算保持原值。完整检测的 target_no_jank 可记录零，unconfirmed／失败／不支持保持未完整测量；旧头部缺字段为 not_recorded，不补成零，不推断未解析基线。

节点额外交付 codrax-case-population/1 小对象，绑定完整 receipt ref、batch、fingerprint；首次 PublicationService 仍校验大收据 SHA 并逐字段对照人口。之后 CommittedCaseResults.populations 只读已提交 manifest、索引、小投影，核对封存目标 ID／SHA 顺序，不打开大收据或 Trace。结果／报告及缓存版本不变；此是共享预算的实际事实交付，尚无跨节点冻结分配，不解除多单元模型门禁。

集中最终 56 passed／1 failed（27.49 秒），其中人口交付 33 项及实际原生两 Trace 全 result 对照通过；唯一失败为原等待链测试 spy 未转发早已存在的 _native_source_batches 参数。只补 **options 转发、保持原断言后，索引 24 passed（1.96 秒）。记录 outputs/runtime-measured-population-delivery.xml 与 runtime-population-index-final.xml；前期 29 项人口头部验证记录 runtime-measured-population-proof.xml。首次新增小投影验证期间发现并行修改把三行 investigation_session 初始化误放在 composition_index 的 return 后；只移回构造函数，保留该窗口的合成索引新增能力。没有重写冻结预期。

实际 proof 阻止 ObjectStore.open 接收 codrax-case-receipt/1，预算人口仍读回两份 complete／target_jank=1；首次投影内容／域／来源篡改均拒绝。UML 02-runtime 109 类验证通过。数值内核未修改，复用已构建 budget-ledger DLL；未重启服务或切换主权威。剩余冻结分配／受控调查消费、baseline-only 测量、P4 控制台接入与 P5／P6 未完成。

2026-10-15 P4 大 DAG 与结果提交快照：修复汇总单元把 2000 条依赖当作 64 KiB RPC 主体而无法登记的问题。仅 result-assembly 持久 DAG 允许 8 MiB，移除依赖后的执行主体仍限 64 KiB；其他阶段完整 64 KiB 不变，现有引用 envelope 不扩大。父依赖按 512 身份页查询任务／ordinal，维持原依赖次序的错误优先级，边以 executemany 同事务写入，PostgreSQL 使用 cursor pipeline。稳定身份、descriptor 摘要、封存和 claim 屏障不变。

result_snapshot 用一条 SQL 语句冻结 task 与有序 unit／commit 引用，CommittedCaseResults 删除逐单元独立查询，避免 N+1 连接和多语句混读修订。对象 IO 仍在 SQL 之后。集中 SQLite／PostgreSQL／权威／收据 34 passed（45.99 秒），临时 PostgreSQL 已正常关闭；实际新预算库的 Trace 分片汇总和 2000 边小 envelope 等 5 passed（34.88 秒）。边界补验最终 6 passed（5.15 秒），不放宽其他阶段／主体上限，8 MiB 越界拒绝。中途两个 setup error 为 pytest 自动生成超长参数 ID，改为短 ID 后全过，未改业务断言。

记录 outputs/postgres-source-verification-20261015/large-plan-proof.xml、runtime-large-plan-native-proof.xml、runtime-large-plan-limits-final.xml。2000 提交／3 次 metadata-only 对照完全相同，旧独立读取 16.5424 秒，新 snapshot 0.8779 秒（约 18.84 倍）；脚本 outputs/large-plan-20261015/benchmark.py。不将元数据基准外推到整体分析。UML 02-runtime 109 类验证通过；未改 C++ 数值代码、无需重建库，未切换生产调度权威。跨节点冻结调查预算、baseline-only 测量、控制台接入及 P5／P6 仍未完成。

2026-10-15 委托预算统一数值与前缀记账：DelegationHistory 已接入 _analyze_case_batches，按消费顺序增量推进 population／admitted，不再每个批次扫描所有历史 header；恢复时重放同一头部。累计和使用原 DiagnosticCounters，delegate 的目标人口和额度接通 C++ DelegationBudget ABI 1；双精度乘法和 ceil 后做任意宽整数正差额，不收窄到 int64。比例、候选排序、缓存命中和 admitted 口径、超时熔断不变，不依据完成先后分配预算。

严格 C++17／O3／Wall／Wextra／Werror 构建 build/perfsage-budget-ledger-20261015.dll，Doctor delegation_budget 能力检查通过。集中 22 passed（32.02 秒）：原比例委托、真实子进程直接 binary 交付、超时熔断、大整数／浮点次序、quota Python oracle 对照、NaN／Inf 与异常优先级、增量及恢复前缀全等、使用新库的实际两目标 Trace 分片与统一汇总完整 result 对照。记录 outputs/runtime-budget-ledger-proof.xml。类图 04-kernel 109 类验证通过。

4000 receipt 元数据基准从历史重复扫描 6.0236 秒降至增量 0.1641 秒（约 36.72 倍），每个前缀结果完全一致；脚本 outputs/budget-ledger-20261015/benchmark.py。该数值只描述预算记账，不能外推整 Trace 任务收益。未重写冻结基线、未替换服务库。

重要未完成项：这是本机有序预算的实际内核接通，不是跨节点完整 BudgetLedger。多工作单元模型门禁仍保留；待集中候选人口与冻结分配、持久引用、调查消费和全局熔断状态完成后再解除。不能临时平分比例或复制全部预算来宣称 P4 交付。其他 P4／P5／P6 门禁不变。

随后本地空闲运行库更新：restart-chat-service.py 两次检查无活动任务、确认 workspace／8765 进程身份并保留参数及环境后，将本地监听进程更新到 budget-ledger DLL；Health ok，release 810e46837737b45b7f44ff2a，实际监听 PID 64976 的两项 native 环境路径均核对一致。停止的旧空闲服务 PID 59324，没有取消分析任务。这里仅更新现有控制台和计算库，不是把 jobs 主权威切到 runtime／Temporal；正式集群接入仍未完成。

2026-10-15 P4 单元内多收据交付：引擎在实际有序消费之后保存 case-receipt-order/1，节点不按 glob 或 hash 文件名排序。多收据对象引用移入 codrax-case-receipt-index/1（4096 条／8 MiB 有界），主结果仍仅传小引用并保持 64 KiB 限制；已有 inline 单份保持原数据读取。CommittedCaseResults 按工作单元的 frozen inputs 连续切片核对全部 source ID／side／SHA-256，结束必须覆盖准确；统一报告展平有序引用、复用原 combine／C++ 统计。不拆改变业务范围，不重新解析或调查，不修改预算。

集中 14 passed（64.46 秒）：实际一单元、两目标 Trace、执行 worker=1 生成两内部分片，节点删除后从引用读回，统一报告 coverage 和汇总前后帧身份、测量、top／causal function、完整 result 相同；重放不启动分析。兼验单份、无事件 Trace 和不支持格式原门禁。补验 13 passed（3.62 秒）：有序 index、跨域、混合 inline/index、重复、空索引、源反序及缺源拒绝；raw ObjectRef 对应文件不存在仍能读派生收据，未重新打开 Trace。证据 outputs/runtime-multi-receipt-proof.xml 与 runtime-multi-receipt-contract.xml。类图 109 类校验通过。C++ 数值代码未改，使用已验证 result-assembly 库；未切换生产服务。

前轮多 receipt 门禁已在有新索引的受控 Trace 单元上解除；旧无顺序多文件不猜测修复，需新任务。节点写方和汇总读方应共同支持 index/1。剩余 baseline-only 基础测量、共享调查预算、控制台权威／真实集群部署等 P4 门禁以及 P5／P6 仍未完成。

2026-10-15 P4 无用例整体 Trace 收据：trace-analysis 请求 capture_case_receipt，整体路径复用 pack／write_checkpoint 保存已经完成的事实与调查；普通 facade 默认不增加写入，engine-analysis 仍按原约定。成功 resume 的派生交付需要同指纹单收据；已有 case-batches 路径不变。无用例目标／基线现在可以进入原统一汇总，不重新解析、查询或运行根因。已声明但不支持的格式保持失败，不伪造成无丢帧；可读取格式但没有有效事件沿 InvalidTraceError 统计无效数量。

开发验证记录：首次把 unknown_text 当作无事件 Trace 的合成测试预期不正确，随后改为分别验证不支持格式和已识别 ftrace 的无事件输入，未改变输入分类或冻结业务输出。最初集中 3 passed／2 failed；后续有效及不支持输入通过，无事件及原准备元数据入口补验 2 passed（23.81 秒）。长 Windows 工作根的原准备入口失败，短工作根通过，长路径约束未在本轮全面修复，不据此声称无条件生产验收。

最终集中 3 passed（34.79 秒），记录 outputs/runtime-unassigned-receipt-delivery.xml；实际已构建 result-assembly 原生库参与分析。有效输入的汇总前后 source／observation／metric 身份、测量、top／causal function 和完整 result 全等；无事件输入覆盖 2 源且 invalid_traces=2、没有 findings；unsupported 格式没有提交，节点私有目录释放；重放只返回已有提交。类图 109 类验证通过，C++ 数值代码未改、无需重建该已验证库，未切换服务；多 receipt 单元、baseline-only 测量、共享调查预算和控制台权威等门禁仍待，P5／P6 未开始。

2026-10-15 P4 工作流持续补位：删除 CodraxAnalysisWorkflow 的整页 gather 屏障，身份到 Activity handle 的有界映射在任一完成时消费、重查和补位；dispatch_limit 由部署 inspect 传入，实际集群额度仍以仓库 grant 为准。失败和取消先排空所有在途，再以停止证明终态；continue-as-new 停止接纳并排空后续接。查询期间到达的取消 notice 不清掉，信号始终只是数据库复核提示。

集中真实 Temporal 服务＋两套 Worker／SQLite 调度 12 passed（92.03 秒）；SDK 竞态与续接补验 9 passed（9.01 秒）。真实执行中第 0 单元主动等待第 2 单元开始，验证后续补位确实早于慢单元结束；全 6 单元只提交一次，取消在途没有提交。记录 outputs/runtime-temporal-continuous-proof.xml、runtime-continuous-sdk-final.xml。数字计算内核未改，未重写冻结分析预期；本轮工作流命令序列变化，旧生产历史须版本化或排空，不能据新历史回放宣称旧版兼容。工作台主权威未切换，剩余 P4、P5／P6 未完成。

新版本完成和取消两条真实 RPC 历史均通过 SDK Replayer，统一服务补验 1 passed（37.85 秒），证据 outputs/runtime-temporal-continuous-replay.xml。图册 02-runtime 109 类校验通过。这里验证的是持续补位的真实调度／回放；计算 fixture 为受控元数据结果，实际 C++ 计算及数值结果对照继续沿用上一轮独立验证，不能混称此测试包含真实 Trace 效率验证。

2026-10-15 P4 原始对象生命周期 PostgreSQL 补验：独立临时 PostgreSQL 中运行与 SQLite 相同的回收、复用、迟到快照竞争以及 commit／stop-proof 门禁，连同提交权威共 20 passed（26.28 秒）。证据 outputs/postgres-source-verification-20261015/proof.xml；独立服务已正常关闭。此项补齐前文 PostgreSQL 未验收状态，不等于真实共享挂载文件锁已验收，也未切换工作台主调度权威。

2026-10-15 P4 持久调度索引：登记单元同事务保存 ordinal 和依赖边，旧计划仅初始化时投影一次；轮询删除全计划 descriptor 解码，按依赖 anti-join 返回额度内就绪身份，claim 不再逐依赖 SQL 查询。Python 只负责运行 metadata；C++ 计算、预算、冻结输出及工作台生产入口未改。

集中 28 passed（91.62 秒），覆盖 SQLite／PostgreSQL 同一行为、实际 Temporal SDK Activity／sandbox、提交权威；临时数据库已关闭，UML 109 类验证通过。记录 outputs/postgres-source-verification-20261015/dispatch-proof.xml。2000 单元／100 次／16 身份页的 SQLite metadata-only 对照：旧解码路径 25.974 秒，索引完整 snapshot 0.625 秒，约 41.56 倍；顺序输出一致。脚本 outputs/runtime-dispatch-index-20261015/benchmark.py。此非实际 Trace 处理收益，不能外推到整任务；生产唯一权威组合、全局调查预算和剩余 P4 门禁仍未完成，P5／P6 未开始。

2026-10-15 P4 受控原始对象回收：新增 ManagedSources 的准备／单元 pins 和对象级门，Source2 独立物理命名空间；上传发布、复用、回收均在同一对象门下，SQL 不含字节复制或删除。计划封存并校验 unit descriptor 后转交 pins，稳定对象顺序避免跨计划写锁反序。Worker 和 coordinator 显式组合回收；单元提交及全部 stop receipts 后释放，其他消费者继续保护对象。旧 Source1、结果和外部共享源不参与删除；未装配生命周期的 Source2 拒绝计划登记。

集中 18 passed（82.16 秒），复用补验 4 passed（4.82 秒），封存核对／锁序最终补验 5 passed（30.17 秒）。实际两用例原生链路：第一单元完成原始对象仍存在，最后消费者完成后原始对象删除，之后统一报告仍生成且 coverage=4；同字节 result/1 别名保留。验证准备 pin、删除退出 SQL、失败重投、迟到回收与重新上传竞争、已回收引用拒绝复用。记录 outputs/runtime-managed-input-proof.xml、runtime-managed-input-reuse.xml、runtime-managed-input-final.xml。未改 C++ 或冻结结果，未切换控制台；新生命周期仅当前 Windows 本地／SQLite 行为验证，真实共享挂载／PostgreSQL、未知准备 owner 的证明回收及其他 P4 门禁仍待。

2026-10-15 P4 统一报告单元收尾：plan/2 增加依赖全部用例的 result-assembly；旧计划重新登记，不兼容追加。依赖提交使用单次查询及引用对象，启动 envelope 保存完整描述摘要但不含大边列表，节点核对还原后才消费。原 _analyze_case_batches 报告收尾提取为 publish_case_receipts，节点 publish_derived_run 复用同一外存 evidence／combine／原生统计／报告路径，未增加第二套分组或逐帧调查。

严格构建 build/perfsage-result-assembly-20261015.dll，operation inventory 的计数及正差额迁入 DiagnosticCounters。最终集中 19 passed（73.49 秒），2000 依赖边的真实小 envelope 补验 1 passed（2.26 秒）。实际两路用例子进程并发后统一报告单元生成一份报告；最终单元未提交时任务完成被拒绝，重放提交不启动计算，所有节点 grant／目录释放。与原整体任务对照：coverage、case_batch_execution、观测集合、帧／指标身份、测量、top／causal function 及完整 result 相同，含可选基线字段存在性检查。记录 outputs/runtime-result-assembly-delivery.xml、outputs/runtime-assembly-envelope.xml，合成报告 outputs/result-assembly-review-20261015/codrax-report.html（未自动打开）。

修复记录：首次汇总已成功生成原生 succeeded 报告，但任务边界误判为未完成，按已有 facade 语义映射 completed；对照测试曾误假定 baseline support 都有 measurement，修为存在性和值同时一致，并未修改业务结果。源 scope 与规范化配置引用交付完整。未重写冻结基线，未替换服务库。共享调查预算、baseline-only 测量、不可聚合非法输入、源对象保留／回收及控制台集群权威仍待，不能据合成确定性链路声称全面生产交付。

2026-10-15 统一结果的 C++ 计数归并：新增 DiagnosticCounters ABI 1，_extend_diagnostics 删除 Python 的 counter／ineligible_reasons 相加，改为单次小型列式归并；大整数不收窄，混合浮点保持相加次序及输出类型。列表、状态及其他元数据仍为原投影，coverage_ratio 显示舍入未变。尚未接入统一报告收尾，不把该内核宣称为整体汇总完成。

严格构建 build/perfsage-result-reduction-20261015.dll（C++17／O3／Wall／Wextra／Werror），集中 15 passed（53.11 秒），覆盖超过 int64 的有符号整数、浮点次序、增量诊断、真实两用例 C++ 子进程及派生资产读回。Doctor 新 ABI 能力检查通过，原冻结结果未重写；安装源码列表和标准构建入口已加入新 CPP。记录 outputs/runtime-result-reduction-proof.xml。未替换服务运行库；旧库缺新增能力需重建，不能拿旧库回退测试当作验收。下一步仍为现有装配／C++ 统计投影的整体报告阶段。

2026-10-15 P4 派生用例事实持久交付：analysis_child 将原单批次 indexed case-checkpoint/1 流式保存为 codrax-case-receipt/1，结果清单标 internal；PublicationService 校验 SHA-256、域、schema、header 身份和可见性。CommittedCaseResults 按 semantic_ordinal 懒读已提交 shard，核对 source ID／side／SHA-256 人口和顺序，复用原 ReceiptReference 解码，不读 Trace或新增统计规则。旧多批次文件不按 hash 文件名排序冒充业务顺序。

集中 15 passed（57.33 秒）：真实两用例 C++ 子进程及三种节点入口通过，节点目录删除后读回两个完整派生 receipt，双侧与用例归属正确；丢失、跨域、错误可见性及 header 拒绝。记录 outputs/runtime-case-result-proof.xml。未改数值内核或冻结输出；内部 case receipts 在最终统一报告提交后的引用清理仍待。下一优先项为复用现有结果装配并将涉及的数值归并留在 C++，目前未形成一个最终版本报告或切换生产控制台。

2026-10-15 P4 不可变用例计划组合：新增 runtime.work_planner.WorkPlanner，冻结 configuration、计划修订、注册源清单和 prepared_ref，plan 只读 TaskRecord 请求引用。共享 prepared_inputs 验证提取为 validate_prepared，供规划与节点读取共用；未复制根因或时间归属规则。source_batches 保留精确执行身份、目标／基线同单元、共享／未知分组语义；索引式 scope ownership 一次定位，coverage／maps 按键截取。ExecutionCoordinator.register_prepared_plan 将实际计划登记封存，重放保持单元 ID 和次序。

集中 29 passed／1 skipped（36.15 秒）：覆盖冻结后配置修改不改变计划、源别名与操作归属、重复计划、明确拒绝多单元外部调查预算复制及 baseline-only 批次；两份用例单元通过真实受控 C++ 子进程同时执行，结果包含两用例 launch 范围，节点工作区删除且非零存储 grants 全 released。记录 outputs/runtime-work-planner-proof.xml；符号链接用例仍因主机权限跳过。没有变更计算内核或冻结分析预期、没有启用生产集群。

未完成门禁：全局调查预算适配、baseline-only 基础测量、多个单元结果的统一统计／报告、中心源对象保留与回收、workbench jobs 与 runtime／Temporal 唯一权威组合。当前验证只支持已准备的确定性用例计划，不能声称通用版本任务已完整上线；P5／P6 保持后续顺序。

2026-10-15 P4 grant 独占节点驻留：NodeAnalysisCommand 在开门前登记 NodeWorkspaceStore 所有权，analysis_child 在读源前验证 workspace marker；ProcessWorkExecutor 的既有整树停止证明之后执行 release_storage，按 owner／epoch／grant 精确核对并拒绝链接后删除节点副本、DB 与过程文件。不删除共享源、内容对象或外部 engine-analysis 工作区，外部引擎存储不虚假释放。持久小型 release 记录支持重复查询。

集中 31 passed／1 skipped（58.87 秒），随后非零存储 grant 补验 7 passed／1 skipped（37.06 秒）。真实原生子进程交付结果后，节点工作区不存在；analysis 从对象存储实际读取，完整帧 result／continuation 对照保持，操作／inode 元数据用例仍通过。1 MiB 节点存储 grant 确认归零并 released；外部已冻结引擎任务的同额度保持占用。验证 owner 变化、marker 变化、重复注册、未知 workspace 拒绝清理。符号链接测试因主机不授予创建权限而跳过，不记为通过；Windows Job 整树停止沿前轮实际路径测试。记录 outputs/runtime-node-storage-proof.xml 与 outputs/runtime-node-storage-grant.xml。

本轮未修改 C++ 计算、未重建数值库、未改冻结结果或重启生产。下一优先项为生产工作单元规划／准备产物装配、中心源对象的引用保留／回收、控制台单一权威与 Temporal 组合；跨单元预算和 Linux 实际停止证明仍需验收，P5／P6 不提前展开。

2026-10-15 P4 准备产物节点消费：新增 runtime.prepared_inputs，codrax-trace-unit/3 增加准备元数据引用，contexts 准确覆盖注册源；复用成功 coverage／既有 scopes，规范化 inode maps 按注册源定位并流式校验拷贝。analysis_child → submit_trace_task → create_run 的 acquisition_metadata 属于节点输入装配，未写回 analysis_config；原默认入口仍使用原 config source_contexts／prepared_local_tools，未迁移数值规则。节点不调用目录准备工具，不扫描原共享 stepinfo／inode 目录。

集中验证最终 37 passed（59.83 秒）：实际受控子进程、已构建 source-session C++ 内核、三种输入描述版本、原工作台 prepare、注册身份及运行额度。带 metadata 的合成丢帧归属到 QQMusic／001／启动，原操作索引与 trace 时间域保留，scope_catalog 成功复用 1 个目录、所有来源为 prepared，规范化 map 被实际挂入源；冻结配置未增加节点路径。拒绝缺上下文、失败覆盖、外目录 scope、重复 map 和目录／用例名矛盾。记录 outputs/runtime-prepared-inputs-final2.xml；UML 02-runtime 109 类校验通过。

前轮失败分开记录：新测试错用了只在日志出现而不持久化的 queried_directories 字段，修为检查实际持久 prepared 标志及复用目录；一次在测试执行期间调整源码触发合法 engine changed 保护，源码稳定后集中通过；正式 case-cache 深路径仍受既有 Windows 限制，测试节点工作根改为短路径，没有改变业务预期或冻结结果。未重新构建数值库、未重启生产服务。元数据引用的生产装配与全局工作单元计划、节点驻留释放、Temporal 控制台切换仍待，不据该消费链验证宣称 P4 全部完成。

2026-10-15 P4 稳定观测身份接通：codrax-trace-unit/2 保留注册 source_id，物化交付源绑定；tasks.submit_trace_task 及 create_run 在内容 SHA-256／角色验证后装配注册身份，不写入 analysis_config。vnext.source_bindings 属于输入身份装配，不增加 Python 分析规则。绑定准确覆盖输入且不可重复，不把相同内容的不同采集合为一次。v1 未注册入口和未传绑定的原路径保持原行为。

集中验证 22 passed（34.98 秒），含实际受控子进程／已构建 C++ 内核和原路径双次分析。相同注册观测的 source_id、observation_id、metric_id、measurement、top_function、causal_function 及完整 result（含 continuation）全等；原配置 workers=8、实际 grant=1 保持。两份真实生成的 import manifest 调用现有 _analysis_fingerprint 对照一致，未改其计算公式。独立不同节点物化路径不同但绑定一致，同字节两次采集不合并。记录 outputs/runtime-source-bindings-proof.xml。未修改冻结结果或重建数值库；下一门禁为正式用例／操作／inode 元数据、源计划及存储释放／生产控制器组合，控制台未切换。

2026-10-15 P4 节点引用输入交付：source_materialization 对单个 sealed Trace 单元的对象源执行安全文件名／访问域校验、grant 独占目录创建及同次拷贝 SHA-256 校验；analysis_child 的 trace-analysis 实际调用现有 submit_trace_task／execute_task 和原生内核，仍将报告与 internal 分析资产交付引用。配置 workers=8、实际 grant=1 的真实受控子进程完成一条合成丢帧。集中 16 passed（26.12 秒），旧本地冻结任务入口继续通过；两条入口现有合成输出的测量、帧范围、函数选择及完整 result 对照验证另行执行。类图 02-runtime 校验通过。未构建新的数值库，使用已验证的 source-session DLL；源和配置未经重写，源文件不删除。初轮失败定位到既有 Windows 引擎深目录读取，随后扩展路径与普通路径的产物身份比较也暴露不一致，节点 IO 修复后在短测试根集中通过；不宣称全引擎任意深路径已支持。

实际对照：测量、时长、帧范围、线程、函数选择全等；result 的五状态、函数证据、等待／Binder／唤醒链及因果判断全等。continuation 的 query_id、dependency_fingerprint、source_id、metric_id 因新本地路径不同而改变，其范围、SHA-256、预算和完成覆盖一致。因此不能宣称完整结果／身份全等；正式跨节点重试前必须接入稳定观测与源身份，不能用内容散列合并不同真实采集。

该交付覆盖独立 Trace 工作单元，不是整个版本拆分的完成声明。正式用例／操作／inode 元数据和源计划接入、稳定源身份、节点存储释放证明、生产控制器与 Temporal 组合仍待；不把有元数据的版本输入转换成此精简单元而丢失分析层级。验证 outputs/runtime-materialization-final3.xml，生产控制台未切换或重启。

2026-10-15 P4 控制台持久通知：新增 workbench.job_intents，普通登记、恢复、取消与通知在 jobs 同一事务；attempt 认领原子确认 start。schema 4→5 保留原任务并补齐旧通知，启动取消对账仅执行一次；每轮用索引有界读取未确认 cancel，删除原全历史扫描。取消运输与文件／引擎 IO 均在服务 SQL 事务外，失败通知公平重投。集中 81 项通过（67.81 秒），包含原取消后迟到引擎映射用例，未改变该断言；公平重投及迁移补验 7 项通过（7.89 秒）。类图权威模型更新并生成 02-runtime（109 类校验通过）。未修改内核规则或冻结结果，未启用集群运行器；节点物化／工作单元控制器切换仍是 P4 下一优先项，P5／P6 保持顺序。验证记录 outputs/workbench-intents-final.xml 与 outputs/workbench-intents-fairness.xml。

2026-10-15 继续架构实施：源调查登记升级为 InvestigationSource ABI 1／SleepExecution ABI 2。FactQueryIndex 为不可变 states、functions、wakes 代际持有独立调查会话；C++ 保存线程映射并共享查询索引，调用只运输窗口、祖先链和预算。删除按根线程重建全源上下文的 `_source_contexts` 路径，普通 QuerySession 的变化不会驱逐调查会话。无函数源直接使用等待图状态，查询、预算与结果独立。

严格构建 `build/perfsage-source-session-20261015.dll`，集中组合 64 passed／9 failed；9 项上游诊断旧断言用固定旧 DLL 和独立 ABI-1 运输适配复现为同样失败，未修改断言。新增代际、线程切换、并发、空函数及非法登记测试最终 7 passed。23 组完整事实和根因与旧 DLL 全等。3003 线程、100 次已预热源准备三轮中位 7.442→0.653 秒，包含每次源身份校验；这是源登记复用收益，不是整任务倍率。

现有 QQ 双 Trace 全流程完成，24 结果／12 目标丢帧／5 匹配，耗时 171.749 秒。相对历史产物，分析差异仅为三处已有诊断文字追加，概览受并行窗口已授权的主要问题聚类口径变更影响；其余分析六类和报告六类全等。原产物和冻结断言保留，不把该完整运行记为全部字段相等或稳定提速。记录在 `outputs/source-session-real-20261015-v2`，源模块对照在 `outputs/source-session-verification-20261015`。

用户本次明确将 P4 持久集群、P5 智能与历史、P6 受控演进纳入框架实施。按依赖顺序推进：先持久工作单元／提交权威与工作流适配，再调查隔离／历史资产快照，最后组件代码知识／独立评估及受控发布。既有 M01–M06 的效率和清理工作继续作为主链路基础；框架代码、实际组合点和运行验收分别记录，不能把框架存在当作集群或 4000 份时限已验收。

2026-10-15 P4 基础模块：新增 runtime 的引用／工作单元契约、SQL 提交权威、outbox、租约／额度隔离、内容寻址对象存储、WorkerActivity 与 PublicationService，以及计划封存协调入口。对象 IO 不在事务内，列表读取消除 N+1 查询。Temporal 客户端适配和 PostgreSQL 适配已编写；cluster 为可选依赖，不要求本地工作台安装。这一阶段仍未接管 workbench 的 jobs 权威，也未提供实际 Temporal workflow／节点执行器；不能启用双权威并行写入。下一优先项是控制台唯一提交权威迁移、实际节点执行／工作流及基础设施验证，之后才进入 P5/P6。当前本机缺少 temporalio、psycopg 及服务器端运行环境，后者尚未实测。

集中行为验证：`tests/test_runtime_commit_authority.py` 与 `tests/test_runtime_artifact_delivery.py` 共 14 项通过（18.55 秒）。覆盖任务／提交丢确认、取消与发布互斥、24 单元跨两节点争用全局 4 worker、计算释放但驻留保留、过期 owner 与节点隔离、防止未封存计划运行／提前发布、同任务依赖、访问域、流式内容对象损坏拒绝、outbox 重投和已提交工作单元复用。首次运行因 pytest 临时目录父路径缺失未进入业务测试，创建验证目录后运行；未修改冻结 Trace 输出基线。该测试调用真实 SQLite、对象文件与提交链，计算执行器使用 fixture，不代表实际原生任务已接入该持久链。本轮未重启控制台、未改变既有 jobs 状态或清理历史数据。

2026-10-15 P4 实际 SDK 推进：新增 temporal_workflow 与 temporal_activities，run_worker 是显式 Worker 组合入口；继承部署 workers、支持停止检查、继续新运行、封存计划与已提交单元复用。隔离目录安装并验证 SDK，不修改原 Python 3.8 控制台环境。最新本地／SDK 集中验证 21 项通过（22.92 秒），真实 Temporal CLI 1.9.1／Server 1.32 的 RPC 验证通过：两个独立 Worker Runtime、6 单元唯一提交、重复启动及运行中取消，取消单元没有提交。计算执行器仍为 fixture，不能宣称实际 Trace 分布式分析完成。PostgreSQL 17.11 本机临时服务的最终同一提交契约 14 项通过（16.96 秒），包括终态／outbox 新条目。临时服务仅绑定 127.0.0.1，测试结束停止，不安装系统服务。初次 RPC 发现 SDK 的下载目录和同 Runtime 多 Worker 限制，按真实 API 修正；Windows 文件长路径与 pg_ctl 继承输出管道问题分别修复，后者仅在生成的验证工具中。PowerShell Start-Process -Wait 等待服务器进程树导致第二次包装等待，确认身份后结束包装、直接执行测试并停止数据库；未把等待当作 SQL 失败或重复启动活跃服务。未改冻结分析输出。

P4 仍待：控制台唯一任务权威与提交／取消／发布组合切换；版本／共享源的节点物化、节点身份及共享事实引用、故障恢复与驻留转移验收；Linux 停止证明。新 runtime 不能与旧 jobs 各自裁决同一任务，也不能在这些门禁之前称集群已交付。P5／P6 保持下一阶段顺序，不因 SDK 验证通过提前展开。

2026-10-15 控制台迁移的生产提交边界：新增 job_authority，共享真实 jobs 表的取消／完成裁决；删除 worker.finish 原事务计算／写入路径，API、资源监控及停服取消共用 attempt／终态保护。publish_job 现在可将产物及 evidence、jobs 和 attempts 的最终状态原子提交，worker 与服务恢复已实际调用，不新增第二份任务状态数据库。输入质量摘要移到发布事务前，None／拒绝不能被 worker 当作成功；缺报告的成功 ack 拒绝提交。Native completed／partial 收据不再被迟到取消修改。此为 Python 运行及发布责任，没有修改 C++ 分析算法。

首次状态／调度组合 53 项通过。原子发布扩展组合 74 passed／2 failed，失败来自下载测试桩仍返回 None；按新明确接受返回契约改为 True，未改下载或分析结果断言。最终集中验证 64 passed（112.62 秒），记录 outputs/workbench-authority-final.xml；新增故障注入检查 artifact 插入与最终状态同时回滚，覆盖文件 hashing 期间取消、成功但无报告、迟到资源采样和完成引擎迟到取消。完整控制台 durable 控制器与所有状态 transition 尚未替代，当前仍保持 jobs 唯一权威，不启用 runtime_task 对同一任务裁决。权限审核超时的一次执行未启动，只重试一次，不把审核超时当作测试失败。

验证后本地控制台通过原授权运维辅助入口重新加载：确认无活跃任务、保留原参数和数据；真实监听 PID 58240 的原生环境路径正确，health 及新版首页通过（release 0f531e408172c234b681afa3）。没有开启新的 runtime_task 状态库或 Temporal 运行器。该记录只证明当前原子发布及取消保护代码已加载，非完整集群接入或大批量性能验收。

2026-10-15 控制台生命周期整模块替代：job_authority 接管 begin_attempt、bind_process、process exit、launch failure、队列拒绝、服务恢复、显式 resume 与恢复发布门控；Scheduler 删除这些状态／PID 写入 SQL，active 保存实际 attempt。旧树退出不再用新行的 attempt 投影状态；失去行所有权只清理已登记的旧树。只有当进程登记仍有效才开门，取消／换代中的启动不会运行。恢复和迟到结果不覆盖终态、显式恢复队列或新尝试。该模块为 Python OS／运行编排，不修改 C++ 分析。

阶段集中验证 54 passed、补齐队列／恢复后 56 passed；带真实 HTTP 入口的扩展组合 116 passed／1 failed（298.69 秒），唯一失败为旧 assistant plan 用例期望 execution=auto，而当前确认弹窗流程返回 review，原断言保留。没有改该测试或分析基线来宣称全绿。最后恢复发布门控补验 53 passed（46.35 秒），记录 outputs/workbench-lifecycle-recovery-proof.xml；调度器引用审计无剩余 status／pid 更新 SQL。当前仅沿用 jobs 单一权威，尚未把整个控制台调度替换成持久 work-unit／outbox 控制器；P4 节点物化／身份与驻留迁移、Linux 真实验收仍待，P5／P6 不提前展开。

2026-10-15 P4 部署计算额度接通：WorkLease 带实际 claim 的 workers，ProcessWorkExecutor 生成私有 envelope，analysis_child 将 execution_workers 交给 tasks；Trace scan／local tools 使用 runtime_workers，分析使用现有运行覆盖参数，Fence／两种启动入口同时覆盖准备与分析池。不改冻结配置、缓存／预算身份或 C++ 计算；窗口独立 32 上限改为现有引擎单元上限 64，默认未提供覆盖的调用仍保留原下载参数。停止后不再在 executor 中保留已结束的进程对象。该部分是 Python 运行与输入 IO 编排，未修改内核算法。

集中验证最终 42 项通过（57.50 秒）：四种任务族覆盖、非法 grant 无副作用、claim／renew worker 一致、真实原生子进程（profile workers=8、实际 grant=1）产生一条丢帧并保持 import.config 的 workers=8、进程树／取消、产物完整性、持久提交及窗口协议。更广组合为 41 passed／1 failed：原 test_trace_task_runs_existing_engine_on_raw_synthetic_events 使用 app-main，已提交 HEAD 的 application_frame_thread_name 包名规则明确排除此名称；当前输出因此无 metrics。没有改该断言或输入以掩盖失败，也没有改应用筛选规则。新增原生用例使用合法 com.demo.app。记录 outputs/runtime-workers-proof.xml 与 outputs/runtime-grant-final.xml；不将局部调用路径验证当作 4000 份吞吐验收。

2026-10-15 P4 真实计算执行器：ProcessWorkExecutor 使用既有 ProcessTree 的受控启动门，Windows 增加 Job ActiveProcesses 查询并验证整个树的停止。analysis_child 接收冻结引擎任务的单个引用，调用现有任务 facade／C++ 计算路径，不重新实现规则，流式保存报告与分析结果并返回结果集引用。PublicationService 进一步校验所有结果集成员，不仅校验清单本身。原始输入和外部引擎工作区不由 launcher scratch 清理；存储释放默认需要独立证明。该部分为 Python 业务与 OS 运行责任，未修改 C++ 算法或冻结输出；实际原生路径使用前轮已严格构建的 source-session DLL。

集中验证 23 项通过（33.04 秒）：真实子进程提交、提前取消 tombstone、Windows 孙进程随 Job 停止、取消不提交、持久裁决／对象存储及缺失／跨域／错误可见性成员拒绝；合成 AOSP Trace 经真实任务 facade 和原生内核生成 1 条丢帧结果、报告及 internal 分析资产，原始 Trace 保持不变。第一次验证发现停止证明重查已关闭 Job，修复为复用已证实停止的计算轴、允许存储轴继续等待；第二次失败为验证用例错误假定 result.json／嵌套 analysis，改为按公开 artifacts 读取索引式 analysis.json 的 findings，未重生成冻结基线。验证 XML：outputs/runtime-owned-native-final.xml。实际 Temporal RPC 前轮使用 fixture，这一轮实际 C++ 子进程独立验证；两者整体结合及控制台尚未切换，不能合并宣称实际分布式 Trace 任务已验收。

本地可用内核交付：确认 service.sqlite 无活跃任务、原生 doctor 的计算能力全部存在后，使用原授权辅助入口启动本地控制台，加载 `build/perfsage-source-session-20261015.dll`（InvestigationSource ABI 1／SleepExecution ABI 2）；health 与新版对话首页通过。P4 集群运行器未启用，未改现有配置、账号和历史。此切换仅交付前轮已构建与真实 Trace 验证的源会话模块，不声称 P4 完整接入或 4000 份时限验收。

启动核对纠正：最初辅助脚本只识别绝对 workspace 参数，把另一个相对路径启动服务的 health 误认作新进程已就绪。随后按 cwd 解析相对路径、核对真实监听进程及两项原生库环境变量；不把启动包装 PID 作为服务 PID。当前已确认监听 PID 49732 的库路径正确，health／新版首页通过。相对路径服务使用的解释器缺依赖，恢复到项目内已验证解释器；辅助脚本新增停止前依赖预检并保持既有服务参数，未升级控制台环境或启用 cluster。账号、请求和结果数据库未重置。辅助脚本仍是 outputs 下的本地运维工具，不作为新的生产部署方式。

整帧、等待链和双帧共用 Frame Engine ABI 11 的最终五状态裁决。Python rules 删除旧状态策略、函数排名／选择、等待递归、供给推算及 IO 分配／排序计算；verdict_projection 仅恢复已计算的标签和细节。paired 删除分步测量、候选重算、贡献相减、重排／预算分配及回退重试，直接展示组合内核的裁决。源事实查询仍是独立准备阶段，不能据此宣称整个 Trace 从输入到报告只跨一次边界。

实际构建 build/perfsage-investigation-module-20261014.dll。一次集中验证修正遗留接线问题后，六模块63 passed（6.45 s），包含原始数据双帧、单次等待链决策、批次顺序、启动对比、渲染交接及源会话。handoff 覆盖率测试改为检验 C++ 准入的 incomplete_scheduler_coverage，不恢复已删除计算函数；工作台旧兼容导出清除。已有双 Trace 完整运行115.1121秒，24结果／12目标丢帧／5匹配；24条主根因的状态、机制、支持状态、函数和测量全部一致，完整双帧 comparison 一致。发现明细差异只涉及22处reason文字，包含Running描述措辞和未知阻塞的诊断摘要简化；六项报告投影一致，帧详情因上述文字不同而未完全相等。冻结结果未重写。前轮123.0381秒与本轮计时未隔离系统负载／缓存，不认定稳定提速。默认库与服务未替换，4000份性能及完整历史测试集合尚未验收。

## 窗口下载去除独立 16 并发上限（2026-10-14）

按用户配置控制窗口 Trace 获取，删除 `window_inputs.py` 中 1–16 的独立拒绝条件；下载编排保留 Python。函数签名、返回与跨语言接口不变，无新增类图类型。用 32 个相互等待的合成下载验证实际同时执行能力，并保留去重、预算和取消回归；不扩大为解析／计算并发策略变更。

## 当前整模块重写 源事实模块

按用户最新授权采用整模块实现和一次集中验收，不继续逐函数迁移。源事实模块使用 QuerySession ABI 1，一次接收全部可注册线程的窗口；C++ 内部完成状态、函数和竞争线程测量，Python 恢复来源与标签。原逐线程联合查询的生产分支删除；明确不支持的数据仍走既有独立参考域，原生能力不匹配报错要求重建。会话共享不可变线程索引，结果独立拥有数字列，跨进程恢复不运输句柄。FactIndex 的 open_query_session 与 query_source_batch 同步权威 UML；模块只是整个调查引擎的事实入口，不认定完整帧调查已结束。

实际构建 build/perfsage-source-session-20261014.dll；源事实、代际、等待链和上游查询集中组合 59 passed（7.24 s），包含禁止调用原逐线程查询、数字列对照、先释放适配器／会话及批量错误不发布部分结果。没有再次运行完整 Trace，也不宣称额外端到端提速。服务和默认库尚未替换。

## 当前修正：按版本操作缺失可诊断（2026-10-14）

原文件名传递、失败准备结果复用和延迟来源的工具目录修复落在工作台输入与任务装配；逐帧诊断附着现有 `local_tools.apply_scopes`，不扩充匹配业务规则，不把日志迁入计算内核。准备覆盖状态为新增可选字段，旧输入兼容成功覆盖；新输入保留失败事实，允许按已注册工具重新获取。修改契约与 MetadataPreparation 类图同步；现场定位步骤见 `docs/workbench-internal-version-adapter-guide.md` 的操作缺失诊断节。

## 当前局部迁移：主线程／渲染线程责任路径（2026-10-14）

本次按用户要求改变完整 postAndWait 的分析口径：把该段主线程调度替换为同帧 RenderThread 调度。点位识别、完整性与帧边界验证、并集、半开区间划分落在 `native/decision_projection.cpp::perfsage_frame_handoff`；`analysis/frame_handoff_kernel.py` 仅装配绑定，`analysis/frame_scope.py` 查询归属区间并组合共用根因输入。没有完整交接的既有行为不变，不恢复其他暂停中的内核迁移。

帧展示与根因取证使用独立字段，帧展示保留主线程原始状态；双侧覆盖、函数负载、等待和场景分析使用责任路径。内核为新增导出，更新时需要重新编译，旧 DLL/SO 不能运行新路径。已完成历史结果不自动重新分析。行为测试见 `tests/test_frame_handoff.py`，合成测试不能替代真实平台 Trace 验收。

## 2026-10-15 修正：Fence 反向定位分析范围

用户指定：分析范围不再按窗口起点往前推固定毫秒（3×刷新周期，60 Hz 为 50 ms），改由超阈值的 PresentFence 间隔反向定位应用主线程帧范围；固定回看只在没有合成链路打点时保留。这是用户指定的业务变化，只在真实生效的路径上追加，候选选择、长短帧模式与首条根因不动。

实现落点：新增窄内核 `native/fence_chain.cpp::perfsage_fence_application_range`，把合成帧与 Fence 的配对（原内联在 `perfsage_reverse_fence_chains` 中）抽成共用静态实现 `link_present_fence`，两个内核共用标记角色分类 `classify_marker`，不复制第二套规则；Python 侧 `analysis/fence_chain.py` 只做目录装配与十二列解码，`window_analysis.py::_select_window_scope` 用派生区间替换 `start_ns-lookback_ns` 作为发现区间，并写入 `frame_scope_source`／`frame_scope` 供审计。RS 逆链、`resolve` 的 24 列输出、`impact_order`、`explanation_coverage` 与 `reverse_chains` 投影分支保持未接入，不因本次改动恢复。

验证：`perfsage_fence_chain_abi` 保持 6，24 列布局不变；新增符号并入 doctor 独立能力位，旧库明确报错要求重编译。新增 `tests/test_fence_application_range.py` 做原生与 Python 行为对照（100 组随机用例）及状态码边界；`tests/window_pipeline_refactor_golden.json` 的 `fence_gap` 用例没有 `CommitLayers`，必然走兜底，冻结基线不重新生成。既有 fence／window 测试失败集在本次改动前后逐条一致。真实 Trace 效果待用户侧验收。

## 当前修正：恢复系统扩展前的 Fence 与新版概览（2026-10-14）

用户反馈前两次链路改造效果下降，当前窗口入口恢复应用侧 PresentFence 等待／信号关联和长帧／多短帧分析，不再主动追加鸿蒙侧系统线程。相关决策按 AGENTS 约束迁入窄 C++ 旧 Fence 接口，保留原语义；不通过直接覆盖旧文件撤销其他修复。此前端点／扩展链说明仅保留历史及旧结果兼容用途。

概览试行 supported-mechanism-overview/1：新分析写入该报告标记，概览以每帧首条结论（该帧影响最大的已准入机制）去重形成问题列表，分布每观测仅选最大已量化机制。帧页每个结论列表（单帧分析／目标帧根因、差异分析）按已量化影响时长降序并重新编号，帧证据图编号同步；确定性首条结论的名称、旧统计、原文、事实和确认账本保留，未量化和未确认的解释不提升为首条。旧数据没有新标记时仍输出旧报告契约，不更新冻结基线。新增原生统计只处理紧凑测量头部，Python 做来源准入、规范标签和发布。更新需重编译并创建新分析，已有报告不自动重写；真实数据效果仍需验收。

## 2026-10-14 后续修正：恢复应用侧主分析

用户撤销端点链路主导分析方案。当前入口由 Fence 倒序定位应用范围，之后恢复原长帧／多短帧分析。主线程＋RenderThread 联合事实与首根因保留；能匹配同一应用帧的其他线程作为附加证据合并到这一帧，未匹配则不关联、不降低状态。下节端点方案只保留已实现内核／旧结果兼容说明，不再描述当前主入口。新增窄 C++ 匹配接口，无 Python 近邻匹配决策；部署需重编译。已完成报告需新任务重新生成，冻结基线不更新。

## 2026-10-14 窗口 Fence 业务修正

Fence Chain ABI 由 2 升为 6（输出 22→24 列），部署必须重新编译原生库；旧库明确报告需重编译，不增加 Python 静默替代。新增原生窗口选择、间隔贡献排名和解释覆盖率入口，Python 仅装配事实、安排共用根因查询和投影报告。CompThread 改为结束时间落入半开窗口，报告改为每窗口一个条目；未关联帧及窗口外前序 Fence 端点仍保留。卓易通改为 CompThread 直接回溯 AOSP，不经 RS 两线程；前后关联点完整时，各线程按自身前后切片结束时间连续取证，不裁剪到观测窗口。典型长帧为重点代表，不能丢弃中间其他短帧、长帧及非绘制工作。原找帧兜底命中同样为 found，不降级。共用根因组合点不建立另一套规则。

这是用户指定的业务变化：边界盘点、窗口主结论、页面数量和解释统计会变化，不属于结构输出不变迁移。事实缓存 schema 和单阶段根因规则不变，已有已发布报告不自动重写，需重新提交分析；旧报告缺少覆盖字段保留证据不足，不为展示重新调查。冻结输出基线不重新生成。UML 权威源同步 ScopePlanner 和 StatisticsProjector 的真实职责；Python 输入、预算、取消、恢复和发布不迁入 C++。

优先解决 4000 Trace 的端到端处理效率。以现有行为契约为基线，逐步替换职责，不先重写整个工作台，也不将全部 Agent 与演进能力列为上线前置条件。

2026-10-14 增量实现：常见阶段的高负载解释复用 analysis/phase_work.py 的正常帧紧凑统计与单项选择。frame_mechanism_results 共用入口接入；持久报告准备在原 cohort 扫描中汇总并传入 phase_work_references，避免每个目标批重复遍历普通帧。首根因、查询范围、预算、缓存 schema 和暂停的内核迁移保持既有约定；新增补充结论属于明确业务能力变化，通过行为测试验证，不重生成冻结基线。

同日纠正新增策略的实现边界：低函数覆盖的阻塞线程退化及阶段子函数加权选择已进入 native/decision_projection.cpp；analysis/supplementary_decision.py 只提供原生绑定和显式旧库 oracle，sparse_blocker.py / phase_work.py 准备事实并投影选中结果。Python 仍有其他兼容规则与补充策略，不能将本次两个入口称为全部根因迁移完成。独立新库、默认库、Python 3.8／3.12 分别验证，原始首结论不变；没有恢复其他暂停的迁移阶段。

2026-10-14 下载写锁优化：VersionSourceLifecycle 的既有并发 acquire 通过 version_transfer 选择 UploadSink 的只读流容量检查；链接下载复用同一模式。逐块下载不再申请服务 SQLite 写事务，最终 publish 事务重新校验容量及 attempt。直接上传保留原串行约定；没有增加调度器或 C++ IO 编排，保持 Python 负责接入与运行、C++ 负责分析计算的边界。

## 现有代码到目标边界

2026-10-14 候选数值跨层收尾：合并双帧ABI 6在原调用输出五状态主机制来源，支持域直接使用原始候选贡献／上界，不再从投影重算等待或GC量、再拼NumPy表核对。删除_same_candidate_rows；来源或数量不对应时恢复记账并走原完整调查，不混用部分槽位。零贡献回退与上游优先级-only贡献由C++保持原口径，新库构建后六模块91 passed，现有5对帧完整结论全等。中位22.94／22.28 ms收益很小，不称明显提速。整帧10、测量绑定5、准入2与缓存版本不变，部署需重编译；默认库及服务未替换，源会话与整体门禁未完成。

2026-10-14 双帧头部计算收尾：Pair Admission ABI 2 以原始起止时间和状态量代替旧时长输入，在同次准入返回两侧时长、总差及五状态差。paired、paired_facts 与合并帧直接复用，不在准入之后再次计算；普通独立测量与未支持输入继续原完整参考约定。原18列输入／13列输出原生实现已替换，doctor和绑定需ABI 2。新库实际构建后六模块86 passed，现有5对帧与独立准入参考的完整输出全等。该对照中位23.97／19.66 ms，不是旧ABI逐项隔离测速，也不代表完整Trace任务吞吐。源会话和剩余门禁仍未完成，服务与默认库未替换。

2026-10-14 上游函数装配收尾：trace_pipeline_vnext 的 Running 阻塞线程无 Sleep 后继时，仅准备一次最终函数身份视图并交给事实合并；删除被覆盖中间树的构造，混合 Sleep／Running 继续保留调查身份和递归路径。数值合并仍交既有 C++，函数 ID／call_identity 等业务展示身份留在 Python。相关五模块 94 passed；现有 Trace 派生事实 15 个作用域、537 条函数完整装配全等，交替七轮中位 13.20→10.96 ms。此为局部准备验证，完整源会话和整体门禁未完成，服务及默认库不变。

2026-10-14 双帧投影收尾：paired 直接消费合并内核／独立整帧批次的首分支投影，不再重复进入相同根因入口；保留其他状态调查和完整依赖节点解释，以既有作用域身份防止变化约束的复用。删除无调用的 _leaf_function_load 旧别名及兼容导出，未删仍被实际入口使用的独占统计。相关七模块组合 84 passed，现有 5 对帧完整结论全等；投影次数从 3 降到 2，交替七轮中位耗时 20.07 ms 对 22.39 ms，未证明稳定性能收益。不改变 C++ ABI 或默认库／服务，完整源会话与剩余四文件迁移仍未完成。

2026-10-14 等待函数定位收尾：DependencyInvestigator.locate_blocked_calls 通过 perfsage_blocked_leaves_many 对一个作用域的全部已选等待区间一次定位；源列借用，上游合并的合法单线程函数只解码一次。节点树、包装穿透、子区间并集和 Binder 父节点由 C++ 复用，旧单区间原生符号删除，Python 单区间入口委托同一实现。递归事实交付也批量提交已选区间，短 Sleep 过滤、查询次序和预算保持。最终等待链与双帧相关组合 89 passed；现有事实 15 个作用域／116 个等待区间选择全等，批量定位中位耗时 27.08 ms，对照逐区间调用 269.94 ms。这是定位阶段收益，不是完整任务或 4000 份规模验收；四个主链路文件的剩余迁移清单保持，不增加新优化方向。

2026-10-14 中断差值收尾：测量绑定／合并双帧ABI 5通过三列资源身份连接直接绑定原Running调查，删除调用前的Python中断差值预计算。既有数值、键归一化与正增量判据保持，整帧ABI 10不变，部署须重编译。代码、契约及行为验证同步，不以此局部步骤代替完整源会话或规模验收。

2026-10-14 根因诊断统计收尾：整帧ABI 10在原调用内返回函数完整性计数和已知状态总量，等待链投影通过BlockerEvidence窄字段借用结果，不重复扫描；标记解码和文字恢复仍为Python职责。双帧绑定／合并ABI保持4，不改变取证、预算或输出，部署需重编译。

2026-10-14 上游事实数字合并：FactMaterializer.merge_disjoint_scope_numbers在既有_sleep_scope_facts事实交付后调用一次C++归约／排序，替代_merge_interval_results内状态、优先级及竞争贡献等Python算术。保留函数身份、证据装配、首次元数据、超界精确域及原查询预算，不把此准备步骤称为整源会话已完成。

2026-10-14 阻塞线程网络见证迁移：合并双帧ABI 4沿用测量绑定ABI 4，扩展17项机制排除轴，把同次网络输出接入等待链贡献与最终裁决。有效主结论优先、原网络输出顺序和身份／调度守卫保持；只删除该已支持域因网络见证回到Python再提交裁决的路径。没有改变查询、预算或持久版本，部署需重编译。

2026-10-14 资源差值同次交付：测量绑定ABI 4／合并双帧ABI 3直接读取已测量资源槽位并返回差值，替代返回后的数值拼列和第二次提交。函数与资源整数比较在原测量／调查调用内完成，Python只恢复身份和字段；无调查分支及不支持数值域保持独立完整测量。默认公开资源投影不变，部署需重编译；完整递归事实交付仍未迁完。

2026-10-14 合并双帧复用函数比较：测量绑定ABI 3／合并双帧ABI 2直接交付四轴、差值和排序，Python不再重新提交函数差值，最终函数见证也复用同一排序。完整资源投影仍单独有界，不称为全部一次调用。部署需重编译；缓存身份、输入顺序、预算和取消边界不变。

2026-10-14 进度与容量收敛：ProgressWriter 与 JobProgressSnapshot 对应 workbench/job_progress.py，运行进度以 attempt 隔离的 worker／monitor 文件快照接入 worker、Scheduler 和控制台投影；不再写服务数据库，最终快照合入状态事务。IO／编码失败是非致命遥测告警。02-runtime、01-application 同步该实际窄组合点，组件仅接收目录及任务身份。容量以 limits.workers 为唯一 worker 权威，prepare／analysis 共享额度，下载／扫描／解析／本地工具去除独立固定 8／16 上限；max_parse_workers 只保留兼容别名。解析去掉 Trace 大小预测预留和额外百分比上限，继续依据真实 USS 与配置预算。上述均属 Python runtime／输入 IO 编排，不涉及 C++ Trace 计算责任；输出规则、取证和缓存身份不变，运行策略有意变更单独验证。旧并行下载的 HTTP 到达顺序不属于返回顺序契约，恢复测试核对次数和最后补下载；acquire 返回源顺序仍保留。

2026-10-14 双帧测量投影收尾：paired_facts 的函数整数增量和影响排序、资源整数增量迁入 pair_admission.cpp 的批量投影。普通测量与合并帧均直接借用共用 measurement_columns，不先生成中间函数字典；异常数值保留既定精确参考。删除重复列提取包装和旧逐对投影回调参数。频率标量及帧头差值、候选组织和递归事实交付仍未全部迁完，不将该步称为四个主文件全部完成。

2026-10-14 进程树内存修复：按本节 workbench/scheduler.py 与 worker.py 的 runtime／infrastructure 归属，保留 Python OS 观测与运行策略，不迁入 Trace 的 C++ 计算内核。ProcessResourceSampler 对应 process_resources.sample_tree，ProcessTree 和 ParserAdmission 共用 USS 观测；Scheduler 的预算取消、新任务准入和解析准入同步切换，RSS 不再用于判定。旧 max_tree_rss_bytes 字段及 RSS 诊断保留兼容，新增 USS 峰值与采样完整性；Windows Job 保留所有权和进程数限制，提交内存硬限制退出，由 USS watchdog 共用口径。02-runtime 类图同步实际共享组合点，行为测试覆盖共享映射、真实 USS 超限、子进程数、读取权限和取消宽限期。

当前M04组合点为analysis.paired_frame_kernel：配对整帧ABI 1一次执行双侧测量、整帧、候选贡献及最终裁决，测量绑定沿用ABI 2资源轴。core和frame_kernel提供共用的准备／投影接口；Python恢复文字和证据位置，支持域不再提交一次最终裁决，也不保留过渡的测量整帧分支。原准入前移，排除配对不再复制函数列表或测量明细，混合批只编码通过准入的双侧事实。不修改版本级双侧基础统计。该步没有增加服务或公共配置；未支持调查域、递归源事实和完整KernelSession仍按原计划收敛。

| 现有实现 | 目标责任 | 迁移方式 |
| --- | --- | --- |
| workbench/app.py、operations.py、assistant.py | presentation／application | Web 与自然语言共用 AnalysisApplication，分离理解与副作用 |
| workbench/scheduler.py、worker_capacity.py、worker.py | runtime／infrastructure | 保留当前取消和进度行为，收敛全局资源与持久工作单元 |
| vnext/engine.py、run_pipeline.py、window_tasks.py | application／runtime | 提取 WorkPlanner 与阶段活动；现有入口委托同一协调实现 |
| importer、local_tools、version/shared providers | application／ingestion | 元数据前置，传 ManifestRef，按需获取 Trace |
| trace_pipeline_vnext.py、trace_streamer 适配 | ingestion／facts | 保留官方工具与原生兜底，统一质量、身份、时钟与紧凑事实 |
| analysis/*_kernel.py、native/frame_engine.* | KernelClientPort／native | 薄适配，统一会话与 batch，不重新翻译已验证机制规则 |
| rules.py、explanations.py、paired.py | native 规则／依赖／差异模块 | 行为对照逐分支迁移；旧 Python 仅显式 oracle／回退 |
| matching、marker history、sequence kernels | native MatchingEngine | 特征和推理高效执行，离线学习独立版本化 |
| codrax_runner、llm_runner、report_answers | investigation | 统一受控工具和状态；深化与独立审查不混用输入 |
| result_store、population_evidence、aggregation | history／publication | 紧凑资产与外存汇总，报告不重复调查 |
| report、legacy_report_adapter、archives | publication／infrastructure | 只读结果投影；发布与安全清理独立 |
| knowledge、官方代码映射、历史案例 | knowledge | 版本关联与访问域，逐步增加演进和修复建议 |

这些是职责映射，不是立即移动所有文件的指令。先按边界提取与验证，再调整目录。不能仅把大函数拆成很多包装类就声称完成架构。

## 实施顺序与阶段门禁

| 阶段 | 交付 | 验收后才进入下一阶段 |
| --- | --- | --- |
| P0 契约与测量 | 冻结范围／身份／结果及预算契约，建立端到端性能基线 | 基线异常目标完全改善样例；部署 profile、阶段剖析、固定输出与取消恢复可重复 |
| P1 统一工作单元 | 元数据前置、双侧基础测量、目标问题深查、有界流水线 | 改并发／完成顺序／重试保持调查计划；同单元预算幂等；按字节背压 |
| P2 内核会话 | 只读紧凑事实、索引复用、统一 batch、减少重复打包 | 结果一致；CPU 与驻留额度分开；native 取消与 watchdog 停止可用 |
| P3 外存产物 | 增量资产、修订、查询快照、发布状态与安全清理 | 不重复计数；晚到解释不改变旧快照；报告不分析；崩溃可恢复 |
| P4 持久集群 | Temporal／PostgreSQL 权威协调、节点亲和与故障重试 | 丢确认／取消发布竞态／失联隔离均正确；旧 owner 无法提交或虚假释放容量 |
| P5 智能与历史 | 深化／旁路、组件代码、历史轻量比较 | 可执行因果条件；盲审防派生结论泄漏；缺组件映射只限制相关解释 |
| P6 受控演进 | 独立验收集、冻结门槛、绑定批准、知识／策略／模型发布 | 兼容与正确性分别评估；批准不可挪用；可回退且不重写答案 |

单机 P1 至 P3 使用与 P4 相同的工作单元与引用契约；若 P4 适配先完成，可提前启用，仍不能用框架升级代替吞吐验收。上线门禁是主链路真实规模耗时与正确性，不是完成某个类或部署了集群。

## 团队开发规则

### 新增与修改的实现语言门禁

本节与根目录 `AGENTS.md` 的 Python / C++ 落点规则一致，适用于新增功能、缺陷修复和性能优化。
实施前依据架构契约、迁移计划与实际调用链确认职责归属，不能仅按当前文件语言选择修改位置。

| 所涉及职责的状态 | 本次变更必须完成的工作 |
| --- | --- |
| 已完成 C++ 改造 | 直接修改 C++ 实现；Python 只做必要的绑定、装配、编排与投影调整，不覆盖内核决策 |
| 尚未改造，但已规划进入 C++ 内核 | 同步迁移本次涉及的职责，在 C++ 实现新要求并接入实际调用链；不得仅扩充 Python 后推迟迁移 |
| 未规划进入 C++ 内核 | 保留 Python 实现，不把接入、业务与运行编排、受控 LLM 调用或报告发布强行迁入 C++ |

混合职责分别落到所属层，边界不明确时先澄清契约。局部迁移是当前需求实现的一部分，
不意味着自动恢复无关暂停阶段或启动全量重构。既有阶段门禁及预算、取消、恢复、缓存和冻结输出约束继续有效。

验收必须区分迁移的行为等价性与新需求的有意业务变化。涉及 C++ 时构建并验证真实原生调用路径、
行为对照及相关性能，不能用 Python 回退测试或未被调用的原生实现代替验收；无法验证时明确记录未完成项。
Python 兼容实现仅按既有显式 oracle／回退约定保留，不新增默认静默回退或两套独立演进的规则。
跨语言接口变化同步契约、UML 权威模型与行为测试。

### 通用开发与验收约束

- 每个领域指定负责人，负责边界、契约测试和兼容性；不限制其他成员提交修改。
- 变更前区分结构、性能、业务与安全变更。业务语义变更单独说明，不夹带在 C++ 搬迁里。
- 跨域变更更新 UML 权威模型、契约和 ADR，再更改实现；生成图由同一模型更新。
- 测试分为接口替换测试、内核行为测试、原始样本对照、分布式故障测试和规模性能测试。
- 控制面与内核可以按版本独立发布，能力与 ABI 明确握手，不因同名符号存在就认定兼容。
- 兼容实现有迁移范围、观测指标和退出条件；不得长期保留入口各自漂移的规则。
- composition root 装配基础设施，模块内禁止服务定位器、可变全局单例与反向导入。
- 不自动提交真实 Trace、私人配置、密钥或企业代码知识；文档例子只使用合成身份。

## 待冻结的运行决策

业务已指定单机 4000 份量级对比 <=8 小时为上线底线，理想为分布式 2–4 小时，越快越好。端到端计时包含排队与全部必需阶段，不能只统计计算时间。

指定硬件、数据字节与事件规模、冷热缓存、并发负载、磁盘／内存预算、集群共享存储、Python 运行时与离线依赖、模型数据出域政策仍需冻结。配置入口为 performance-profile.json。尚未完整的环境配置不影响先实现契约，但不能据此宣布性能验收完成。

acceptance-cases.json 将评审项映射为实现验收场景。仓库设计一致性测试只检查文档模型与样例，没有执行目标调度器或内核，不能替代将来的行为和真实规模测试。

用户已在设计评审后授权以控制台为主分模块执行效率重构。当前进度与每模块替代、验收、旧实现清理见 batch-efficiency-plan.md；不得把计划中的后续能力当作已经实施。

当前P2数值状态组合点为FactQueryIndex.state_source：规范五状态源在C++拥有不可变轴，Running、等待图及后续函数上下文共享同一代际。StateSource包装只装配输入、能力和生命周期，根因及统计仍在原共同模块；跨进程只传事实，不传源句柄。独立Running保留非规范状态声明用途，旧等待源重复状态登记已删除。此步骤消除登记复制，不代表Python事实展开、递归交付或完整KernelSession已迁移。

等待链组合点现为analysis.sleep_source：DependencyInvestigator.plan_sleep_chain通过Sleep源ABI 1在共享等待图上一次规划全链，替代旧递归交付回调。事实管线注入窄query能力，按原节点／区间次序一次交付辅助事实，再恢复标签；计划释放早于查询、共享预算只在成功后提交。此步没有接管辅助机制的所有计算，也没有合并三个双帧计算阶段，不能代替完整KernelSession或跨并发一致性验收。

窗口扩展组合点为fact_generation.reuse_generation及FactQueryIndex.fork_unchanged；仅同一不可变适配器的类型化事实可跨代际保留引用，不迁移调查决策。状态源ABI 2使用perfsage_state_source_update同步复用前代轴及登记变化轴，旧冷登记接口删除；初次也委托此入口。对象来源证明不进入事实字段或持久结果，Python装配和C++共享拥有者边界保持。

首次状态列组合点为prepared_states.StateColumnsBuilder：NumPy收集已装配数值，C++准备ABI 1验证并交付独立只读轴，PreparedStateTarget只提供存在性及原子安装。interval_ops的私有预备构造借用该轴，公开构造继续完整验证；state_buffer_kernel支持只读输入。只接管状态列准备，不表示字典事实装配、函数／事件编码或完整整帧调查已迁移。

### HTTP 直链接入的当前组合点

workbench/link_inputs.py 对应类图 LinkInputAcquisition，app.download-links 仅验证/登记，worker 的 prepare 分支执行下载后委托 common preparation；version_path_downloads.download_url 与 UploadSink.finish(dataset_context=...) 是共用传输和带 attempt 栅栏的发布接口。未将 HTTP 下载加入分析决策，也未改变普通 Trace、窗口或确定性规则。已有版本下载保留 version_context 兼容接口，普通上传和共享目录无需迁移；新增字段存于原 request，无新增数据库表。
### 当前结果保留实现

共享目录发现/准备继续位于 workbench.inputs，共用 source_identity 的 immutable_shared/1：新准备的已注册兼容根原始 Trace 也走现有元数据身份分支，不重新定义文件身份。共享目录 trace 准备的路径准入收敛到 hitrace 直属 .sys、casesteptime 直属 *_stepinfo.txt 原始操作文件与原有 inode 辅助识别（目录名/后缀大小写不敏感）；StepInfo 派生目录不作新共享扫描 raw 来源。casesteptime 归属 case 父目录并按 side 隔离，原显式 StepInfo、本地/version/frozen manifest 与 importer 兼容保留。InputProgress 投影三类唯一发现数，不改清单上下文或最终处理项；扫描遍历量仅保留诊断日志。PreparationStage 复用 worker stderr/现有 attempt log 记录阶段起止、限频进展、耗时和缓存/失败/取消；没有新后台线程。collect 仅新增可选等待观察回调，操作解析规则不变。CIFS 返回的 OSError 归为可重试输入不可用，不发布不完整发现清单。旧已发布内容身份与取消/恢复约定保留；内核 D 状态不能由 Python 异常转换解除。

丢帧版本任务已将输入获取接入既有 case_scheduler/engine 用例执行组合点：window_tasks.submit_source_plan 冻结小型源计划，run_pipeline.AnalysisContext 注入 BatchSourceLifecycle，workbench.VersionSourceLifecycle 拥有下载与原始资产回收。调度器预留 worker/驻留字节，检查点提交并关闭查询后再释放原始资产；旧版本准备继续委托同一 version_transfer.acquire_item。只接通 Trace 丢帧入口，不代表启动、独立窗口或分布式资源租约改造已完成。

result_retention.working_targets/clean_completed_run 是各入口共用的独占文件规则；workbench/result_cleanup_plan.py 只提供所有权与完成证明，result_cleanup.py 负责重新验证、共享派生数据脱离和后台回收，Scheduler 只触发独立维护线程。类图 RetentionService 同步计划/执行边界。任务执行 facade 的可选 defer_retention 用于宿主最终状态，未引入配置系统或不同分析规则。迁移旧共享缓存采用证明后回收，未知/未完成消费者继续保留，不能直接把整个工作区当作可删除缓存。

2026-10-20 清理空工作路径优化：已完成运行没有独占/共享候选时提前跳过整树证明；共享候选不存在时不先读取运行清单。同一轮仅复用项目工作区定位，不复用删除证明；实际副作用前的完整防链接、输入/活跃状态与数据库快照复核保持原样。后台冷却从维护结束计时，停止检查位于清理项边界。没有新表、持久清理状态、C++ 接口或类图依赖变化；受控 103 个空闲结果目录验证不遍历保留检查点，新增工作仍能回收。

对话控制台实现映射：ConsoleIntentRouter = workbench/assistant_intents.py，资源绑定与字段契约保持在 assistant_actions.py，assistant.py 组合 builtin / model 回答；ConsoleActionExecutor = web/app.js 的 applyAssistantPlan / assistantRunMutation / runAssistantAnalysis。自动执行只移除已明确指令的二次 UI 确认，继续委托原分析、输入、任务与账号 API。01-application 类图同步逻辑值与模块，未为图中的名称增加包装类。模型声明不得授权执行，根因规则、取证、预算与缓存版本无迁移；任务操作、来源解析、取消/会话与 API 权限行为测试是上线门禁。

### 服务写事务边界审计（2026-10-14）

UploadSink 的项目容量串行化改用独立文件锁，字节写入与目录扫描退出服务写事务。dataset_deletion 与 version_lifecycle 共享数据集文件锁，按快照复核、不可用标记、事务外清理和短事务结果登记执行。VersionInputRelease 模块共用于用例释放和 acquire_item 的中断释放恢复；类图 02-runtime 同步该真实组合点。共享缓存先取得引擎锁并验证文件，服务事务只复核登记快照和原子脱离；报告证据的编码移到事务外并批量发布。未接管分析决策或改变冻结输出，未新增表、部署参数、线程池或延长数据库等待时限。

并发行为验证通过主动暂停 unlink、flush、目录扫描与共享所有权证明，要求另一个服务写事务在暂停期间完成；同时覆盖不可用标记、中断释放后的重新获取、清理失败重试、共享别名以及恢复／新输入登记时放弃旧清理计划。清理未完成的展开资产继续计入容量是独立的可靠性修复，使用既有配额回归验证，不重生成冻结分析基线。

### Binder 包装层归属修正（2026-10-14）

后续高负载校验将调查版本升为 42-running-load-evidence：纯等待／零 Running 的函数在阈值为 0 时仍为证据不足，调用次数单独增加不支持高负载。普通非零 Running 判定及首根因顺序不变，墙钟详情仍保留。需重新编译原生库；已发布报告不自动改变。

更新需重新编译 C++ 内核；旧库缺少 perfsage_function_wrapper_abi 时，Binder 范围显式回退 Python 参考实现。调查决策版本从 40 升为 41-binder-caller-attribution，使新调查不复用旧事务根因。事实缓存及存储 schema 不变，已发布报告不自动重写。重新分析后，原 Binder transaction 叶子名称改为有效父调用，父调用的独占耗时包含事务包装层自身贡献，独立真实子调用仍分开计量；父调用缺失时该函数根因保留未明确状态。非 Binder 的规则优先级、名称及统计不变。此项属于明确的业务修正，不更新冻结基线来掩盖失败。
# 窗口找帧兼容补充（2026-10-14）

窗口合成链路没有可分析帧时接回原应用帧查找；两种命中同样为 found，不以兜底身份降低取证状态。原帧选择决策局部迁入 native/fence_chain.cpp，原 Python 选择保留为显式测试 oracle，不在运行路径静默替代内核。需重新编译原生库。已发布报告不自动重写，重新分析后才产生新找帧状态；本次没有更新冻结基线。

### 2026-10-14 多线程用例准备的 spawn 解析池

Python 运行编排在进入 prepared_batches 前创建一个显式 spawn 的 ProcessPoolExecutor，容量使用任务已经分配的 workers；AnalysisContext.parse_executor 只暴露 ParseExecution.submit。用例准备线程借用同一池，按原用例槽位预约提交，包含单 Trace 用例；不在这些线程内创建嵌套进程池，不依赖平台默认 fork 或 GIL 锁。池跨用例、解析分块和目标／基线复用，先排空准备线程及查询资源，再关闭解析池。未进入用例流水线的兼容入口也显式 spawn，单 worker 保持原进程内路径。共享池的 SYS 结果使用既有 store reference，避免在队列中序列化完整 Trace。

不增加并发阈值或启动方式配置；不改事实、取证范围、结果顺序、缓存身份、取消检查及既有 BrokenProcessPool 重试约定。故障涉及 Python 进程生命周期，不属于 C++ 根因计算迁移。

### 2026-10-14 非单一身份 batch 的剩余容量补位

prepared_batches 不再用 case_identities 数量判断是否独占全部 workers。使用独立运行缓存、parallel=True 的 batch 按 min(剩余容量, Trace 数量) 预约槽位，不拆开共享用例／未知身份 batch 的比较作用域；有空闲继续接纳后续 batch。按版本的 source plan 和共享目录的 run 缓存入口共用此实现。已就绪事实仍持有原驻留槽位，字节预算仍约束接纳；消费、预算推进、检查点和清理次序保留。旧共享缓存 parallel=False 保留串行隔离。

此为用户授权的运行准入策略变化，原先 ambiguous batch 独占／串行屏障断言更新为补位行为测试，未重生成冻结分析基线。只修改 Python 调度职责，不改变 C++ 根因、比较范围、缓存版本或取消／失败资源回收契约。本次解决身份数量造成的空闲容量不接纳，不宣称串行检测、分块屏障或按顺序调查已全部消除。

### 2026-10-14 批量入口持续补位与计算／驻留分离

当前实现 supersedes 前述“已就绪事实占用计算 worker 直至消费”的描述。prepared_batches 的单一 coordinator 在准备计算完成后归还计算槽位、继续接纳后续 batch；文件驻留字节仍到有序释放时才归还。接纳同时检查既有实际 USS 预算，不增加预估内存比例或固定 ready 数上限。未知大小的原字节准入约定保留。消费、外部预算推进、检查点与清理按输入顺序；取消等待周期检查，退出先停止接纳、排空生产者、释放未消费资源。

_prepare_case_execution 在取证后执行 _calculate_run_roots，借用运行所有者的 root executor；RootCalculations 只保存现有计算结果和缓存／策略身份，不复制整份 Trace。_investigate_run_evidence 消费该结果，外部 LLM／Codrax、决策登记及验证仍保留既有顺序和预算。C++ 根因与既有检测规则未修改，Python 只改变运行编排；不新增 Python 数值规则或默认静默回退。

解析按单个来源滚动获取、拷贝、提交共享 spawn 池与补位，删除整块等待；SYS 使用既有存储引用，不经队列复制完整事实。版本来源通过现有 acquire([source]) 逐份获取，已下载来源可立即进入解析；实际来源头部回填到 case manifest，释放仍受原身份／attempt 栅栏保护。独立 Trace 的既有 jank detector 并行调度，别名借用按事实身份排他，指标和来源结果仍按输入次序装配。bounded_results 按完成补位、按输入顺序交付，保留同源互斥、错误与取消；完成结果占用的是结果存储，不再占计算许可。

新任务选中后使用当前可用 worker 与实际需求分配，不再按队列长度提前平分并冻结。既有运行／恢复任务的冻结 worker 配置仍保留，全局容量始终 limits.workers。目录输入未知文件数不再被单个目录描述限制为一 worker；prepare_dataset 与 prepared_metadata 接受内部 workers 分配，候选身份检查、操作及独立目录 map 提取共用容量，输出和发布顺序保持。目录枚举仍保持授权及稳定遍历语义。

已知大小版本文件在下载前、项目容量锁下预约一次预期字节，私有 part.capacity.json 保存该文件承诺；_disk_usage 计实际文件及剩余承诺，不重复计费。下载块无 SQL、目录扫描或共享写锁，文件完成后原短事务重新校验并发布资产。未知大小下载和普通上传沿用原检查。发布／中止后清理承诺；已无 part 所有者的迟到承诺不计容量，清理失败只告警，不删除已发布资产。预约不是新持久数据库表或逐块进度写库。

OutputSizeSampler 将可选报告目录统计移出 dispatcher，按 attempt 隔离、同一任务仅一个扫描在途，使用最后有效值；首次／失败明确未测量，不因辅助 IO 卡住取消及其他任务调度。已配置输出配额在实际观测返回后继续执行。所有本次接口变化只涉及 Python runtime／输入 IO；事实／分析缓存版本、冻结输出及第一条根因口径不变。

补充准入约定：队列长度不再限制新分析任务的计算 grant；准备任务涉及慢目录／工具 IO，仍按独立待办公平共享空闲容量，防止一个目录阻塞其他路径。逐 Trace 拷贝只预检自己的 namespace 和已解析祖先，不递归枚举其他正在释放的 namespace，保持链接拒绝和外部输入保护。

### 2026-10-14 调查交付收尾

等待链数值事实交付已合并到 SleepExecution ABI 1；删除 _sleep_scope_facts 的递归查询与预算控制计算。_project_sleep_facts 保留证据整理，Frame ABI 11 保留整体根因和双帧裁决。旧 Python 私有求解器的切换测试已退役，Running、IO 守恒、共享范围和取消测试转向实际原生入口。冻结 JSON 基线不重写，旧全输出哈希断言与当前投影的差异需单独核对，不能据实际 Trace 主结果一致宣称历史全部测试通过。

本轮结束后不继续扩展迁移；生产 4000 份验证由用户执行。交接入口为 docs/cpp-kernel-handoff.md。

### 2026-10-15 版本接入取消工作台级占用

workbench.version_lifecycle 的全局数据集租约（settings 的 version-dataset-lease）删除：登记不再互斥，任意多份版本数据集并存；claim 收敛为 adopt_for_cleanup 只保留清理策略，check_job 保留逐数据集可用性、同一数据集不得并发两个未终态任务，以及一次分析最多引用两份。逐数据集清理生命周期（PublicationGate、写事务内状态复核、共享路径保护）与按用例下载／释放链路不变；contracts.md 的 BatchSourceLifecycle／VersionSourceLifecycle 与租约无关，uml-model 不需要改动，只更新 workbench-version-source-runtime.md 的接口与容量描述。清理扫描改为任务创建时写 version_cleanup.awaiting_job 标记、每轮有界处理、启动时对无标记数据一次性对账。prepared_metadata 的来源身份由 (side,item_id) 改为 (selection_id,item_id)，角色不再充当来源身份；coverage／statuses 的 (side,directory) 键与分析投影不变。version_group_selection 的 1–4 组契约未收紧，控制台新建固定以 side='target' 作为兼容默认值。未新增数据库迁移、表、部署参数或并发配置，未修改冻结分析输出。

2026-10-15 局部业务变更：Running 高负载函数不足门槛时，原生 sparse clue 扩展为具体特殊点位补充解释，不再只支持覆盖率不超过 1% 的有限 API。复用现有 whole-frame 原生调用和三列结果，未新增 Python 决策或默认回退。普通帧、窗口、启动共用 scheduler_state_explanations；补充解释不覆盖其他状态的确定性根因。该规则为有意业务变化，不更新冻结输出基线。

补齐 Top1 Running 超过 60% 时的关联取证：查询计划预取占比至少 10% 的其他核心状态证据，Running 无充分函数归因才启用原生备用状态选择；最多三个状态，不提升占比约 2% 的 Runnable。新增原生 capability 为必需构建能力，不能只用旧 DLL 验证 Python。已有明确 Running 根因的选态行为保留。

2026-10-15 修正上轮 Running 补充展示：移除通用特殊点位根因，新增 C++ 全部已测量函数组的明确 API 机制聚合，原始诊断与高负载第一根因保留。IO filemap 改为整帧同线程关联，原始 dev/ino 不依赖路径映射；IO 状态是否存在与文件证据是否可得分开裁决。该变更有意改变此前因 filemap 不在 IO 小区间内而无法归因的结果，不更新冻结基线。官方 eBPF IO 表能力已核实并记录，当前 SQLite 适配器的表接入仍不在已完成能力中。

2026-10-15 官方文件 IO 接入完成：Python 仅负责已公开 SQLite 表结构解码、输入取证和结果投影，fd 生命周期局部迁入 C++ 并接入实际调用链。复用既有 IO 分摊及根因规则，不新增官方/文本两套根因决策。事实与查询业务缓存版本显式升级；官方导出缓存保持。能力边界与源码/行为验证见 contracts.md 的同日 Trace Streamer 文件 IO 接入说明。

2026-10-15 F05：共同锁补充解释的点位分类和 owner 字段解析整批迁入 C++，删除 java_lock_events/java_lock_owners 中对应正则；Python 保留字段投影、分组及既有活动记录展示。本轮不迁移无关的缩略图布局，也未新增私有扩展或完整 futex 所有权推断。AOSP 16 源码核验纠正 monitor 数字身份的错误命名，作为明确的元数据业务变化测试，不更改冻结根因预期。


2026-10-16 依赖交付集成：SleepExecution 的原生贡献区间和查询结果接入
`analysis_session` 的证据 packet。等待图按 Trace 代际注册一次；根窗口与依赖调查借用
相同线程索引，取消或失败不发布半初始化索引。多段 Sleep 的聚合成员索引按原始排名
校验，避免误判为不可用。空调度窗口保持未知，不访问未计算的函数选择结果。
`candidate_impact_ns` 保留原 Python 投影语义，已支持详情的测得影响不写入该候选字段。

验收补正：原生对照 fixture 必须提供 thread_id/start_ns/end_ns；只提供 result 的旧
fixture 会被完整内核输入校验拒绝，不能把 unsupported_scope 用作首根因基线。
基准脚本明确是 SYS 解析加显式窗口对照，未提供生产全任务计时或受控冷缓存结果。
完整用例对比、补充调查收据和实际生产入口仍为未完成门禁，不通过标记开关消除失败。

2026-10-16 主接线继续开发：生产 engine/window_tasks/CLI 委托同一 native_execution，
新增 Python 纯结果装配端，绑定原始行、审计图和报告协议；计算字段仍由 C++ 提供。
窗口/自动启动输入准备进入执行锁，有序收据与崩溃后回调重放接入恢复路径。显式
历史修订冻结复用，模型候选/总体摘要在跨进程传输时绑定原生父收据，不重算事实。
UML 权威源同步记录边界；图册派生文件与全部代码在四任务合并后统一生成、构建及
验收。本轮未运行测试；主交接见 docs/agent-tasks/native-parallel-main-delivery.md。

2026-10-16 来源交接补缺：新增原生 unit_clock，按原 filename-first-event/2 生成锚点。
Unix 微秒范围改为整数换算并保留非零不确定度的保守包含语义。官方导出准备传入
工具/配置及原始 SYS 身份；原生元数据扫描补充缺失事实，并持久化到原 generation 4
资产，未升级缓存/格式版本。窗口行、Fence 找帧决策和启动里程碑接入计算投影。
开发完成后集中构建独立候选库；验收日志位于 outputs/native-source-integration-*，
不以交接文档中的历史构建失败或旧库成功状态代替本轮结果。

2026-10-16 SYS载荷登记：`native/event_decode_registry.h`统一声明现有事件消费者，
解码计划在格式读取完成后生成，主分析与官方补充两道筛选均使用同一登记结果。
未注册事件只跳过字段map/body构造，原验证、时钟锚点、身份和质量问题保留；
没有修改事实generation或缓存版本。`decode_statistics`是非持久的构建诊断，恢复
读取不能伪造零计数。详见[事件扩展指南](../sys-event-decode-registry.md)。

本轮同步修复函数摘要六列布局的解释、测量覆盖判定，以及续查检查点与稳定分析
身份混淆。新身份字段可选，旧收据按原unit_identity读取；新检查点不覆盖旧判断。
实际生产库完成构建、六组smoke及70项相关验收；此前集中回归198通过、3失败、
1跳过，残留启动报告、旧session迁移门禁和工具接线缺口仍未关闭。不能仅凭白名单
事实一致或单次提速宣称完整迁移/整体可用，未删除oracle，未更换冻结输出。


2026-10-16 稳定性补缺：显式启动窗口的应用定位及时间范围兼容字段在 C++ 实现，
不放宽自动启动检测，也不增加 Python 分析回退。此项仅闭合窗口定位缺口，不代表
全部历史行为/位置匹配、正常基线参考和报告一致性验收通过。真实环境报错需要
按原生构建身份、任务日志及失败阶段逐项复现，不能将旧故障注入失效视为通过。


2026-10-16 集中差分验收发现报告发布仍调用旧 Python 追加分析，以及正常控制组
准入、窗口提交判断和应用资源 lens 的迁移缺口。本轮补齐实际生产接线，保留旧
oracle 作为验收输入；在原生构建、真实 ABI、业务输出及资源对照门槛通过前不删除。
首轮旧构建主回归为 229 通过、50 失败，其中共用续查空字段、比较参考查询顺序
及报告二次求解是已定位的集中失败来源；该结果不是新修订版本验收结论。

2026-10-17 将 R8 同批 SYS 的 90 个严格差异逐项分类，详见
`../native-r8-difference-review.md`。本轮补齐预算实际准入／授权升级、正式验证统计、
来源摘要和报告保存数据依赖，并将 probe 的事实读取迁入原生。旧 Python oracle
仍保留，须在候选原生构建、非零根因行为、窗口／启动／续查、版本多执行／正常帧、
原冻结报告及同批 SYS 对照通过后删除。不能通过将来源真实后端伪造为旧后端、
省略审计字段、重新生成冻结摘要或丢弃正确闭合后代事实来宣称一致。


### 2026-10-17 Python 旧控制器退役

用户确认真实分析结果整体可用后，删除 engine 的普通运行、分批汇总、续查 oracle
完整入口及八个专用辅助函数。生产两入口保持 native_execution 的原生单元／归并
协议；不改变根因、输入范围、缓存版本及恢复读端。历史基准改为只读保存结果，
不再提供执行 Python oracle 的开关。测试迁至实际 execute/reduce 与发布边界。
详见 [删除边界与验收](../python-analysis-retirement.md)。此记录取代此前“暂留旧
完整控制器”的阶段门禁；被测试／兼容消费者引用的其他模块须按依赖继续清理，
不声称整个 analysis 包已经删除。

第二批退役窗口／自动启动／Excel 启动的三个旧执行控制器（299 行）。历史失败
逐项按当前执行策略、原生结果和实际恢复边界复核；禁止将缺调度事实、未观测呈现
或来源解析失败更改为充分检查来通过测试。详见 python-analysis-retirement.md 的
15 项复核表。Python 继续负责输入、运行配额、受控工具、发布与报告。

第三批移除旧 Python 分阶段求解、窗口阶段注入和 provider-only 启动执行；
兼容窗口入口委托 native_execution，报告 HTML 与求解模块分离。
旧阶段专用测试按明确接口清单退役，保留原生业务冻结对照，并在全部修改结束后
执行完整 tests 收集与回归、报告 JavaScript、UML 和安装态检查。不能用历史定向
通过数替代本批完整结果。详见 python-analysis-retirement.md 第三批记录。

### 2026-10-18 RS1资源方案准入

接通共用C++ ResourceSolution：列表内容快照比较、精确重复pread访问合同与目标像素采样，统一真实源码块校验；不是Python迁移或另起分析入口。实施与未完成边界见[资源方案](../native-resource-solutions.md)，验收仅以该记录集中结果为准。

### 2026-10-18 RS2并行开发起始拆分

Agent 4将三个现有策略移至独占C++模块，旧入口只组合并接入标准生产源列表，共用
纯辅助函数不承担Trace查询/根因决策。三专项接口和完整context语义冻结，编辑权
交给列表/IO/图片Agent；公共规则、证据核验与最终接线仍由集成负责人统一维护。
详见[冻结说明](../agent-tasks/resource-solutions-rs2/interface-freeze.md)。未运行构建/回归，
待专项交付后集中验证，不能以移动代码认定能力补齐或满足最终迁移门禁。

### 2026-10-18 Agent 4独立证据接入增量

在现有输入边界接入显式外部资料，冻结为紧凑源码/收据引用；原生按需核对同字节hash
与来源绑定，最终资格仍在共用C++。SourceSnapshotVerifier独立源码读取/词法块检查，
不承担事实查询或根因；专项接口及所有权不变。普通/窗口/启动输入复用同一模块，
没有新的Python分析调度或静默回退，也未替换默认库。
详见[实现与限制](../agent-tasks/resource-solutions-rs2/evidence-intake.md)。新增测试待三个
专项交付后集中执行；没有设备业务正向真值，不宣称实际二级方案效果已验证。

### 2026-10-18 RS2专项集中集成

三份handoff齐备后接通IO原生索引及新族覆盖，登记两个原生smoke，并统一验证列表/IO/
图片及显式资料接入。旧统计投影与新精确请求事实分开；真实Trace初次对照暴露的
io_intervals/quality_count变化已单独修复并保留首次失败记录，不通过更新基线消除差异。
新事实要求升级fact/parser缓存身份，存储generation和旧结果读端保持；这不是Python
回退或新增Python事实。验收及残留边界见[RS2集成记录](../agent-tasks/resource-solutions-rs2/integration-results.md)。

### 2026-10-19 Fence 选中长帧与请求唤醒链

范围选择及 RequestNextVSync 关联直接修改既有 C++ ContentPathIndex、
WindowSubmissionIndex 和 ScopePlan 调用链，Python 只投影已保存事实。
用户确认长帧只分析所选帧与已关联阶段，独立帧和未关联 RS 批次不再进入长帧查询；
短帧窗口保持原行为。这是明确业务范围变化，不重生成冻结输出基线。

### 2026-10-19 启动实测贡献独立准入

窗口桌面关联修复直接接入 C++ ScopePlan：窗口兜底与显式线程共享现有点击来源、
桌面响应解析及同源双向唯一匹配，自动卓易通入口委托相同匹配函数。裁剪窗口保留
已检出启动的关联，范围与根因规则不变；补齐明确的失败／歧义状态。Python 只加
窗口前响应的解释文字。此为缺失关联证据的业务修复，不恢复其他迁移或重写旧结果。

直接修改已迁移的 C++ 调查、等待分支及结论合并组合点，启动以 10 ms 实测
贡献判断，帧仍为范围 10%；Python 仅增加原因文字。C++ 内部依赖请求携带
目标门槛，旧 C ABI 帧布局与默认行为保持。没有复制 Python 规则或扩展无关迁移。
这是用户授权的业务变化，66.181 ms 的充分证据可由 insufficient 变为 supported；
原始名称、顺序及贡献测量保持，冻结基线不重生成。旧任务重分析才采用新准入。

启动下钻补充直接修改 C++ VerdictProjection：在既有独占负载排序上附加有界调用
路径、叶子／自身负载与源引用；不复制函数计量或等待算法。共享原生 Sleep 调查
中的阻塞线程同样返回明细。Python 发布保留全部状态的已保存窄证据并渲染，
不增加第二套 Runnable、唤醒链、锁或 IO 决策。新增字段契约、UML 和生产 ABI
行为测试同步；普通帧输出保持，不重生成冻结基线。

### 2026-10-19 Fence 最终展示首条汇总与 IO 未知计数

报告层只读取最终排序／截断结果作为 Fence 总览输入，数值累计继续使用既有 C++
problem_totals；普通帧旧口径保留。IO 对象取证和计数已在原生内核，直接修改
unit_verdict_projection 的缺失 count 投影及共用原生说明，不增加 Python 事实查询
或计数回退。无对象时 count=null 是明确业务质量修正，不重生成冻结基线。


### 2026-10-19 Fence 严格前驱边界与已匹配帧范围

直接修改已迁移的 C++ ContentPathIndex、WindowSubmissionIndex 与 ScopePlanner：
逐来源借用紧凑事实索引，组合唯一 Fence ID、请求后下一 RS 周期和 vsyncId 关联。
末端使用末个 Fence.end，根因查询按匹配阶段自身边界执行；Python 仅投影缩略图。
新字段与缺证据策略见 contracts.md 同日 Fence 窗口契约；实际生产 ABI 合成行为测试
覆盖无请求、有 IPC、中间时间近邻干扰、身份断链、OH 四阶段和末个 Fence 完整时段。
不恢复其他暂停改造，不引入 Python 业务回退，不重生冻结基线。


### 2026-10-20 Fence 窗口端点间隔修正（M1）

直接修改已迁移的 C++：`ContentPathIndex.match_fence_window` 增加只读
`endpoint_facts`（相邻、序号连续、两端序号），不改边界、匹配与选帧；
`ScopePlanner.add_explicit_row` 的边界路径从 `start_fence.end_ns` 取间隔起点，
仅在相邻且连续时产出 `present_fence_gap`，否则记
`present_fence_gap_absent`；反向内核与 `fence_boundary` 不变。契约见
contracts.md 同日条目，行为测试 `tests/test_native_fence_gap_endpoints.py`
覆盖相邻、多周期、首尾同一 Fence、未闭合/缺失端点、覆盖率喂入与首因保留。
真实 donghu 两个既有窗口回放：相邻窗口 36.355→33.284 ms，跨三 Fence 窗口
不再产出单间隔；两窗口均为 `no_frame` 且无首因。未重新生成冻结基线，未提交
真实 Trace 或私人配置。


### 2026-10-20 指定应用启动回退修复

直接修改已迁移的 C++ ScopePlanner：先发现默认启动，再应用公共应用选择；
公共选择覆盖继承的旧硬过滤入口。窗口候选优先使用共用包名匹配，失败则保留默认
启动；观测应用身份与用户窗口标签分离，工作候选沿已有原生索引、范围和排序。
Python 不实现回退或补造启动结果。实际 ABI 与报告发布测试覆盖不存在应用、
窗口自动识别标签、继承硬过滤、应用存在线索但无启动、中文别名及已有默认启动。


### 2026-10-20 版本批次完成后的汇总内存修复

直接修改已迁移的 C++ operation_analysis::reduce_receipts 及其业务投影组合点，
消除完整业务分析副本常驻，延后完整回执输出构造至所有原始证据借用者完成之后，
在最终发布阶段释放／转移本次调用独占结果；不恢复其他改造。Python 仅处理 JSON
传输所有权和现有 PhaseProgress 日志，不重新实现版本统计，不增加静默回退。
契约、KernelSession UML 与实际原生调用行为／内存对照同步。真实服务的 5000 秒
故障输入尚未提供；合成验证不得冒充该生产任务或 4000 份 Trace 性能验收。


### 2026-10-20 持久化／发布重复内存消除

按职责保留 Python：原生 outcome／派生回执通过有界 JSON 传输、私有磁盘暂存和既有
原子发布保存；结果索引保存／字段更新分段编码，报告仅读必需元数据，回执文件完整
保留。共用小块探测从 artifact_io 提取到 json_stream；不移植业务规则、不改 C++ ABI、
预算、缓存版本或分析范围。ResultReader 排除字段契约、权威 UML、行为与 USS 对照
同步；旧格式转换仍保留全部元数据，原生结果识别不因投影裁剪而改变。

2026-10-20 版本源完成下载后的服务写锁冲突：职责为 Python 输入发布和元数据准入，
保留 Python。Store 对 WAL／BEGIN 的 BUSY、LOCKED 采用统一 30 秒有界重试，
每次 SQLite 等待不超过 100 毫秒；版本传输将取消检查传入 UploadSink.finish，
等待时保留已下载字节，不重放事务体或重新传输。补充长事务和超限诊断。
不新增 C++ 职责、ABI、数据库 schema 或分析缓存修订；契约与 UploadSink UML 同步。


### 2026-10-20 归约回执读取的租约接线与并发验证

基于 97653d6 的增量去重索引基线，只并发已保存 native unit 回执的独立读取/摘要/解析
和逐回执身份验证；C++ 有界窗口复用 ControlView，Python 传递已租执行参数。所有引用
验证后才进行原串行全局计算；不重写归约器，不并发业务/首因决策，不迁入 Python 规则。
正常生产装配最多 2 worker 且不超过实际租约；C++ 保留硬上限 4 与 64 MiB raw 预读
窗口，超大/未知输入串行处理。4 路对照有明显慢样本，因此本轮不将 4 路作为生产额度；
不改变内容预算、缓存版本或恢复身份。标准构建增加 controlled receipt IO smoke；
行为覆盖结果/输入不变、跨 pass 错误优先序、租约、UTF-8 边界、原生处理中取消与线程回收。
是否启用以同输入真实 API 重复实测净收益和峰值内存为准，不能外推真实 1000 Trace。

### 2026-10-20 既有原生来源加载利用单元租约

来源解析和事实恢复已经归属 C++；在 `load_sources` 内提取共用单源实现并有界调度，
不迁回 Python，不恢复早期解析池。最多四个独立来源、1 GiB 原始输入窗口，受已租
ControlView.workers 约束；共享缓存目标、读写相交、未知大小及 SQLite export 保留串行。
每源事实 owner 与原范围消费生命周期保持，按输入顺序收回状态/异常，取消后 join。
这不是全链并行：Python 准备转换、根因与全局归约不在本次变更中；不改变公共接口签名、
ABI、结果、缓存版本、调查预算或业务分组。运行上限不能等同于事实内存准入证明。

## 2026-10-20 原生 reduce 可观测进度（非业务输出）

`perfsage_reduce_analysis_units_observed` 是 ABI 1 的可选窄扩展；旧四参数入口与
结果 schema 保持不变。新增入口只接收同步、串行、`noexcept` 的进度回调与借用
context，回调不会在 receipt 读取子线程调用，不取得分析或 Trace 查询能力。
`ControlView` 借用本次调用独有的 `ReductionProgress`；没有全局状态或缓存变化。

生产 `_reduce` 经 `native_unit.reduce(..., progress=PhaseProgress.observe)` 进入扩展。
回调只传固定阶段名与五个 uint64 计数：`verified_units`、`reduced_units`、
`total_units`、`verified_checkpoint_bytes`、`checkpoint_bytes`。计数单位是按原顺序
提交的**输入引用**，合法重复引用也计数；不冒充去重后的业务 `unit_count`。
第一 pass 校验/解析并提交引用后才增加 verified，第二 pass 完成该引用业务合并
（或确认同一合法重复）后才增加 reduced；失败引用不计为完成。嵌入式兼容 fixture
没有文件字节，其 verified 只表示原接收 pass 已完成，不代替第二 pass 的业务校验。
bytes 只求和已登记原生文件引用的非负声明大小，验证成功后才计为 verified bytes；
不是实际 USS/RSS、IO 采样量或剩余计算量。异常/未知字节不推断，uint64 溢出饱和。

阶段为 receipt_validation、unit_reduction、global_reduction、comparison_measurements、
work_evidence、business_projection、可选 history_projection、explanation_projection、
output_encoding、native_completed，绑定再报告 result_decoding。全局阶段仍可能耗时，
即使 reduced_units == total_units 也不代表最终报告完成。阶段切换记录上一阶段实测
phase_elapsed_s；原 10 秒 heartbeat 仅重复最近计数与当前阶段耗时，不虚增进度。
不为进度重新遍历/序列化大树，不写业务 JSON、manifest、checkpoint 或缓存身份。

回调仅更新有锁的小进度 payload；ctypes 持有 callback 直到调用及取消 join 完成，
进入回调时取得 GIL。Python 回调异常由 wrapper 捕获并置既有取消旗，等待所有原生
线程结束、释放结果后在调用者抛回原异常，不被 ctypes 吞掉或跨 C++ 展开。已有
原生库缺扩展时显式拒绝该观察调用，不静默伪造进度。默认无 observer 的旧调用不变。

### 2026-10-20 Excel 窗口直接绑定与独立汇总

用户明确窗口的用例/操作归属由 Excel 给定，逐窗独立，不做跨 Trace 分析。改动位于已有
C++ comparison/controller/population 组合点，不增加 Python 根因实现或新的策略框架。
窗口的 ComparisonPlan 仅保存 row+source 的窄直接绑定，复用原 finding 和 window detail
消费者，跳过全量操作目录/帧归属及比较人口。窗口 population 只投影已有调查；归约在
相同验证/来源所有权/重复冲突门禁后转入原有逐窗原序合并及统计，不再做跨窗口判因。
原半开区间、ms→ns、时钟事实、帧/Fence/wakeup/调用链、原首因及事实缓存版本保留。
重叠窗口同帧仍分别保留 Excel 标签和观察身份；缺列不猜。普通 trace/operation/startup
旧路径保持。窗口通用人口/自动归属字段的删除是此明确业务修正，不是冻结输出等价重构；
需真实 native 与 run_rows 发布/恢复、干扰目录/baseline、旧比较及成本证据独立验收。


## 成熟窗口规则恢复与原生补齐（独立候选，待验收）

规则对照为 39e508e（2026-10-12 用户稳定口径）及 9b8f131（完整旧生产链最后版本），
不是已经迁移后的 0767d80；不整库回滚、不恢复无关 Fence 扩展。端点选择、已验收的
reduce/内存/并发改进保留。先按既有刷新率阈值和完整应用帧或合法流水线工作判长短帧。
短帧固有的 function_load 仅保留详情；未证明对实际空档有贡献时不升级为窗口首因。

WindowSubmissionIndex 保留已选同源应用帧的未提交、首次提交前的未提交前缀及空绘制
观察；非前缀缺提交不生成前序序列。同进程归属、帧号、调用闭合、已采集范围及实质工作
反例继续校验。观察不是目标全集供给缺失或实际 buffer 呈现证明；不再用未装配的全目标
证据清空这些成熟局部事实。报告投影保存的原生结论，不新建 Python 根因实现。

FrameExperienceIndex 借用不可变 Store，在窗口组合点按源复用紧凑索引。优先级及四字段
结果与既有 experience_impact 纯规则 oracle 对照；真实 FIRST_DRAW、同线程事件后首帧、
DOWN 后 200ms 内 1–3 次 MOVE 且无 UP 分别归类。操作名称不参与证明，取消和半开区间
保持；Python 仅规范化和展示。原生构建必须包含该实际生产源及 smoke，不接受回退代验。

前序补充只针对选中的真实长帧，使用同源同线程最近 preceding doFrame，区分已覆盖区间
与未覆盖 gap。未闭合前序标记保留 unchecked。额外 gap 通过同一事实查询和根因实现，
图表上下文为 [previous.end,current.end)；只向 window.pre_frame_analysis / explanations
追加，不把补充 finding 混入原帧计数、首因或空档贡献统计。共享预算与取消继续生效。
按相关线程一次建立紧凑目录索引，避免对每窗口全帧扫描。

窗口覆盖诊断区分 expected_scopes 为空（window_scope_unavailable）与来源或观察 ID 任一
缺失（window_scope_identity_incomplete）。身份取绑定后原始 observation 和显式验证过的
来源绑定；冲突报错，不以行号、路径或随机 ID 猜补。有效帧探针的首次、恢复和 reduce
身份完整；真实环境所报缺失链路尚无样本证实，不能宣称所有 scope 都曾丢失来源。


完整窗口恢复的策略快照只保存规则参数和执行身份；analysis_policy 及其派生
supplementary_policy 中 _native_execution.continuation 为固定空对象。真实恢复状态
仍由 unit outcome 的 continuation、source assets 和预算收据承载，续查请求及其身份
继续验证。原生结果投影在组合快照时排除正文，不能先完整复制上一轮分析后再删除。
这是已复现递归结果膨胀的修复，不改变事实、首因、查询预算、缓存版本或恢复令牌。

事实完整性边界：当前 ftrace Store 会丢弃未闭合函数而只记录源级 open_markers，
因此不能从结束窗口补造这些调用或声称可定位它们。raw_trace_window 给出
source_open_marker_count 与 source_gap=unclosed_source_markers_not_localized_in_fact_store，
显示 partial；已有存储函数才携带真实 closed/open 与原始边界。函数/状态显示截断时
observed_event_count_exact=false，observed_event_count 是已选候选的下界，不冒充全量。

消费者仅接受已声明 native-frame-preview-facts/1 与
context_kind=requested_window_raw_facts；未知 raw schema/context_kind 明确拒绝。
旧收据没有 raw 字段时沿既有显式兼容路径保留已有事实，不从解释摘要补造函数。

发布仅在 window_calculations 中序列化 raw_trace_window 一次；内部 plan resolution
仍供组合使用，外部 external_frame_resolution 投影精确排除此大字段，直接复制其余
字段，既不先深拷贝整个 raw 再删除，也不改变非 Fence 分析发布逻辑。
# 窗口相对时间输入接入（2026-10-21）

Python 负责自然语言 Decimal 与 basis 输入、HTTP/UI/worker 承接；C++ ScopePlanner 在同次已加载 Store 上唯一解析 relative/local/auto 域，将共享 resolved row 交现有选帧和 raw 预览。移除 relative_window_origin_required 临时阻断，不新增 Python Trace 扫描或第二解析规则。无 basis 旧 Excel/API 仍 local。行为验证覆盖 HTTP 排队精确字段→实际 worker 装配→native 窗口、不同 source 原点、歧义/溢出拒绝及失败后缓存恢复；冻结分析基线不重生。


2026-10-21：帧内工作观测与版本差异分域。C++ 在调查最终 scope/约束检查后，复用
已计算绝对内核结果生成 native-frame-local-conclusion/1；真实无 work 调用时可基于
完整 Running 追加线程级执行观测，真实函数支持仍优先。relative hypotheses、
validation 审计、原首因和群组统计不变。Python 只验证显式授权身份并投影可选
frame_local_observation；逐帧展示明确不是版本新增耗时，缺新字段不提升旧审计。
此为授权的业务展示变化，冻结分析 golden 不重生成；需真实原生 scope/生产 ABI
和报告链反例验证，不以 Python 人工补字段证明原生已实现。

2026-10-21 来源准备组合修复：已准入 case 的 sources 一次委托现有
BatchSourceLifecycle.acquire 批量接口，恢复其冻结工作池的实际下载并发。
职责仍是 Python 输入接入编排；不新增 C++ 业务或重复下载器，不改事实/统计，
不提高 worker、原始字节驻留或解析预算。行为核验覆盖真实 HTTP 重叠、顺序、
单源失败/恢复、取消与真实原生结果对照。

2026-10-21：原始窗口底图在同一80函数预算内先保真实应用frame原call、已观察renderer/
composition关键call与祖先，再填有界上下文。复用既有FrameDirectory和ContentPathIndex，
不按低depth无界扫描函数。WindowPreviewSeeds只为当前ScopePlan内部紧凑索引，不持久化
索引对象；raw独立投影window_application_observations，明确temporal-overlap、非Fence呈现。

同一预览查询增加有界前窗：已保存闭合key-call/边界original_start作seed，最多既有
3刷新周期且硬限100ms并夹Store.first；无seed不扩。analysis_range保原分析窗，display_range
与旧raw.start/end是实际查询/clip范围，单位ns、源原生绝对时间；origin单独保存。
analysis窗口既有wake端点先占预算，再填prefix；不增加查询、线程/函数/状态/wake上限、
根因调查或缓存版本，不改候选帧/no_frame/统计。未知原始调用或未闭合缺口不可补造。
每thread截断/祖先缺口可见，不以不展示判断无绘制；原Fence关联/首因/统计保持。

2026-10-21 窗口消费者展示修正：原生有界原始底图保持；Comp→Present 显示顺序
来自保存角色/marker 身份，箭头仅选择已支持根因引用的真实同源关系。
原生 analysis_range/display_range 分别消费，不让黄色分析范围随显示前窗扩大。
Python/JS 只投影排序、精确引用和坐标，不重新查询 Trace、恢复栈或判定根因。
旧无前窗收据保持原显示范围，新增前窗查询由原生独立交付；当前更改不改变分析
首因、统计、Fence 起止选择或采集预算。普通帧/启动既有关系策略保持。

2026-10-21 根因证据展示范围修复：Python/JS 只读保留机制检查的来源、线程、
半开区间、原检查状态和覆盖；缺独立子范围时明确归原观测，不能将主线程缺口
套用阻塞线程的完整子调查。已保存支持链的状态覆盖和函数点位数量分开展示，
不同机制/范围的同原因码不合并。已有首条结论和统计不变；不重新生成冻结基线。
原生嵌套标签/签名、平台优先级语义与离线建议组合属于独立 C++ 修复，不在此
Python 展示片重判或补正式 group。验证包括旧支持结论保留、跨 source/线程范围、
真实保存结果逐条读回与前端页入口挂载；无新增 Trace 查询、原生构建或缓存代次。
同片UX增量将内部原因码/实现诊断转入限量结构化日志，用户仅见实际对象、状态与
受限范围；整来源质量计数不能当作当前窗口损坏，也不据此要求重采。此前36项
范围修复候选保存在独立 frozen-scope 全源码快照，便于单独验收和回溯。


2026-10-21 应用消费片：复用现有报告投影，按显式应用身份将保存证据挂回应用卡。
总结只消费原概览定位统计，资源重点只消费保存差异/覆盖；无基线不比较，当前应用
冗余列隐藏且明细20行分页。明确OH帧卡隐藏Android渲染线程，原事实/轨迹不变。
公开时间ms格式化与内部缺口采集面板移出不改变内核决策/统计/原始analysis；旧无
app_name目录不靠显示label猜绑定，旧未知平台保留原显示。冻结分析golden未重生。


2026-10-21 窗口报告组合片：显式window builder仅隐藏用例/操作独立页，详情仍保留其
上下文。委托既有保存证据投影，复用普通根因模板；窗口计数与Trace来源计数分单位，
没有新事实查询/原生构建/分析重算，普通帧和版本对比页面不变。


2026-10-21 工作台对话状态窄修：任务弹层选择改用detailJob，selectedJob仅为会话报告
上下文。开关助手不再通过closeJobDetail清掉报告引用，数据只读请求不再隐式弹详情。
generation/revision及可见页守卫保留，poll不重开手动关闭的层；真实生产handlers的
流式/非流式三轮、晚响应、切会话、快照恢复与注销行为均核验，另做生产HTML浏览器QA。

2026-10-21: Native cause identity/display slice. C++ binds saved wait segments to
saved original calls and records blocked_subject; canonical metadata stripping
and supported nested signatures share a bounded helper. An additive narrow
root_cause_categories directory groups same mechanism/object across applications
with exact cause refs and observation-union app counts. Existing verdict order,
impact/metric accounting remain; independently admitted supplemental causes remain
parallel. Dirty-component names/local IDs belong to details. Existing recipes
follow complete saved blocker unions and retain conditional readiness. Python
only consumes native title/schema and refs, without call reconstruction or title
deduplication. Actual native ABI and official smoke tests must cover saved-call
binding, missing/mixed identities, cross-app cause isolation, volatile IDs versus
semantic digits, nested recipes, cancellation and unknown fallback. Frozen golden
files are not regenerated; intentional display changes are verified separately.

The display directory resolves a supported dependency to its terminal root.
The category mechanism/object belong to that root, not to the blocked caller.
cause_ref.path is empty for a direct cause, otherwise the explicit bounded
slash path sleep_detail/root_cause repeated for each supported dependency.
field/index/id still locate the outer saved cause; the consumer follows path
to the exact supported root. Per-frame full blocked-function titles and formal
legacy groups are preserved. Known different lock IDs/addresses remain distinct
and source-scoped; categories never claim runtime identity across sources.
All newly attached nested recipe scopes remain conditional until an adapter
explicitly consumes the saved disjoint union; parent-scope adapters cannot
authorize a ready change for a child union.

#### Root category consumer, 2026-10-21

Pure report projection now joins the native category directory to exact saved
causes and renders one cause-bound card with application distribution, phenomenon,
impact range and available conditional advice. Original findings/groups/statistics
remain unchanged. A real tiny two-application execute → durable receipt → reduce
→ indexed ResultReader → report path verifies the join; negative contracts cover
source isolation, missing refs, nested cause paths and unrelated same-frame advice.
This does not migrate grouping into Python. Old directories remain compatible;
synthetic window identities await explicit native membership rather than heuristic
joins. New directory results require the matching native producer stage.
# 2026-10-21 Fence window category domain

Additive producer/consumer contract, not a new root policy: `unit_population`
records compact membership at the existing long-frame/gap-primary admission
points; final Fence reduce invokes shared `unit_grouping` category construction.
Exact source/observation/scope identity is rebased after merge. The window count
domain is distinct from ordinary target-observation counts, while the ordinary
cause signatures, path bounds, object/source separation and impact union remain
shared. Original window conclusions and no-frame observations are preserved via
saved refs even when no formal causal category is admitted.

Python/JS consume this explicit domain without duplicating category or admission
rules. Legacy receipts stay compatible. Native grouping smoke and real
execute->durable receipt->reduce->mode_result->shared-report behavior must pass
against the matching built library before this change is accepted. Pure interface
tests alone do not certify the producer. Frozen output goldens are not regenerated.


### Video content preview participants (2026-10-21)

The production native path now consumes already observed ContentPathIndex proofs as
display participants in both ordinary jank and requested Fence raw previews. The
application-frame association, root engine and presentation gates are unchanged.
Fence no-frame windows may append an independent observed-submission summary; it is
not an application-wide presented/not-presented verdict. Exact Store positions, source
namespace and original parent/open/clip bounds are carried across the native/Python
boundary; Python does not reparse Trace or reconstruct a stack. Existing preview caps,
source identity and cancellation/recovery apply. Behavioral validation covers an actual
one-submission 34ms window, the ordinary four-submission 128ms scope, foreign-source
proof rejection, SQLite rowid/index separation and explicit cap omissions.

The no_frame positive-submission display classification is an intentional business
change requested by the user: the top window text names the observed application
subthread's Buffer submission instead of a generic unknown. It does not claim actual
presentation or a causal explanation for the Fence gap. Negative, foreign-process and
short-frame behavior remains unchanged.

The retained short-frame regression fixture exposed an existing app-wide negative
summary despite a saved exact independent queue/sequence/Fence batch chain. This is
an intentional display correction, not a frame-boundary change: a prior submission
is labeled as prior, in-window count remains zero and specific supported first causes
retain priority. Source ownership, sequence and original time references are required.
# 2026-10-21 Bounded result-cleanup sweep work

Replace repeated target-by-all-protected-path parent-chain scans with an immutable
ancestor index and reuse it only within a same-connection data_version proof.
Service completion/owner gates still reread per run; shared final detach retains
catalog admission and atomic SQL snapshot verification. Directory enumeration
replaces fixed-name stat/glob fanout on idle results. No native responsibility or
analysis output changes. Synthetic scale tests cover cold/idle sweeps, equivalent
target ordering, recreated work, fresh registration, resume, mid-read commits and
bounded continuously-changing catalogs; the original shared-race/failure tests
remain required.


### Optional dependency priority witness safety (2026-10-21)

Saved dependency records may omit parent priority_relation when the prepared frame
has no auxiliary priority witness, the child is unavailable, or the existing
parent wait-kernel branch is not applicable. Binding must not dereference that
optional value as an object. Only an explicit applied native priority relation
may replace the local child mechanism. Missing worker result or blocker-state
observation likewise remains optional. Original root/hypothesis order, known local
child cause, contribution and impact remain unchanged; no default priority policy
or causal witness is fabricated. The common public analyze_dependencies path is
tested with a real Sleep query and saved sleep_dependency projection without an
auxiliary witness, plus unavailable child. Frozen baselines are not regenerated.

### ABI result-copy safety gate (2026-10-21)

The Python transport now validates ownership and the common signed-C-int result
length before ctypes copying, with exactly-once native release. Controlled
invalid-descriptor tests never allocate or dereference GiB buffers; legal small
results exercise the real copy/JSON path and the existing native reduce API.
Oversize rejection is a safety gate, not a claim to solve upstream result growth.
The ABI, kernel, frozen analysis baselines and default fallback remain unchanged.

### ABI result transport safety, 2026-10-21

The native unit/reduce publisher now uses a single-pass bounded sink sharing the
existing Value JSON codec. Ordinary Value::json remains byte-compatible; the
boundary rejects encoded output above INT_MAX before an overflowing append and
checks cancellation while scanning long strings. Python copy-length validation
is an independent boundary defense, not a reason to accept a multi-GiB buffer.
No root rules, receipt fields, query budgets, cache identity, result schema or
ABI version changes. A legitimate oversized result is not labelled corruption.

Acceptance requires official query/population smoke cases covering frozen JSON
bytes, controls/UTF-8/numbers, exact/small limits, overflow arithmetic without GiB
allocation, and real ordinary/observed reduce through the same internal boundary.
Cancellation at output_encoding must return 5, not native_completed, release a
small error owner safely and recover to the unchanged normal result. Small-limit
rejection must return 2 with no partial payload. The limit does not solve source
field duplication or bound the native Value tree; input/output thinning remains
a separate measured performance task. Local 1/4MiB codec microbenchmarks do not
establish end-to-end speed or memory savings. Frozen analysis goldens stay intact.

### Running texture upload classification (2026-10-21)

The existing sparse Running C ABI preserves family codes 1 media, 2 graphics API,
3 graphics buffer, 4 image decoding, 5 audio, and 6 generic marker. It appends code
7 for known texture-upload API/marker names: glTexImage2D, glTexSubImage2D,
texImage, texSubImage, Texture upload, texture_upload and HardwareBitmapUploader.
Matching remains case-insensitive with existing identifier boundaries. Code 7
can only match before the first parenthesized/bracketed/braced argument segment;
another API's parameter containing texture_upload is not an upload witness.
Generic GL draw/Vulkan calls keep family 2. Family 6 remains a non-causal marker
and is explicitly excluded when aggregating known measured Running work.

Native aggregation uses eight indexed totals, skips slot 6, and appends 7 after
the previous 1..5 order. Existing ties, admission threshold, exclusivity, signed
paired deltas, input validation and unknown Running allocation are unchanged.
The output buffer and C ABI signatures do not change. Native and Python projection
maps both expose texture_upload / 纹理上传耗时; sparse clue remains a candidate,
with causal_claim=false and no inferred impact. A supported aggregate accounts
only for observed exclusive CPU Running (or its measured paired delta), not GPU
execution, DMA transfer, submission completion or unrecorded work. Original Trace
function names/IDs/bounds and primary function-load ordering remain intact.

Tests cover sparse and aggregate real C ABI, complete-unit native projection,
generic family 6 exclusion, old draw/Vulkan classifications, embedded parameter
negatives and signed paired input. Intentional business-label correction:
Texture upload(98) was graphics_api; it is now texture_upload. Frozen analysis
goldens are not regenerated, and no cache version or query scope is changed.

### Conclusion title numeric-data presentation (2026-10-21)

The common native conclusion display projection removes digits and adjacent
numeric parameter separators from final user-facing titles. Declared volatile
marker metadata is removed first. Raw function/thread names, original hypotheses,
mechanism and object signatures, admission, ordering, frame counts and measured
durations remain intact in saved details. Root-category titles use the same
presentation helper; numeric text removal does not merge distinct API identities.
This is an intentional title-format change, not a Trace or root-decision rewrite.
Official native grouping checks cover dynamic IDs, numeric worker names, raw
evidence preservation and repeated projection; frozen goldens are not regenerated.


#### Display-number cleanup completion

The final native title producer strips complete numeric parameter segments with
an iterative balanced-delimiter scan, then consumes numeric/exponent/unit tokens
once from each recognized number start. Known metadata key/value fragments are
removed only from display text. No new whole-number regex search/backtracking is
introduced; the final adjacent numeric/punctuation run is appended or skipped
once, including a no-digit 10k delimiter run. Existing raw-function metadata
normalization is unchanged. Non-numeric meaningful parentheses are retained.
Counts/durations/Hz and their empty parameter shells never become native title
text; original summary/reason/name/count/impact/signature/group identity stay raw.

The final native window conclusion also receives the existing
native-root-cause-display/1 envelope, including native_content_submission summary.
Python's common hypothesis-title projection honors a valid matching saved display
**after** impact_admission rejection and before source-specific window/codrax
summary fallback. Without native saved metadata, old source-specific behavior
remains explicitly compatible. Python does not generate or clean business titles.
This is a display correction, not a changed root, status, ordering or grouping.
The old formal grouping cause/features remain audit identities; new native cause
category titles and ordinary/window hypothesis displays share the cleanup entry.

Official native tests cover raw preservation, numeric units/parameters, blocked
worker name, ordinary/window summary, no-digit idempotence and 10k numeric and
bracket runs, with elapsed time recorded. Native execution is pending the unified
single build; pure Python tests prove metadata priority and admission safety.

### Fence 绘制空白局部观察（2026-10-21）

本片不恢复全量迁移。C++ `collect_frames` 复用原有 source 遍历保留帧完整性门禁；
`add_explicit_row` 在完整主帧目录既有有序遍历计算有界区间并集，产出
`window-application-drawing/1`。`unit_population` 在现有整窗现象优先级后加入
“应用长时间未绘制”，保留原 short_frames 与每帧首因。函数族未完整、覆盖不足、
缺身份、未闭合／无帧号等不推断缺失。此为明确新增的业务观察，非结构重构等价宣称；
不改变普通帧、启动、根因规则、预算、查询、缓存版本、原始事件与冻结分析基线。
实际原生 ABI、收据规约、payload/HTML、连续覆盖/缺口/partial/open/跨 source/cap
反例必须在联合候选构建后验证，本独立候选尚未构建，不宣称能力已上线。

### Fence cause mark presentation closure (2026-10-21)

The raw Trace branch now keeps final cause-number legend metadata instead of
returning only call marks. The renderer retains each scoped rank/range, replacing
an unnumbered single-color dot and minimum-rank collapse with numbered overlays on
existing events. Root-wakeup references reuse the already saved root graph and
exact recorded edge matcher; unknown membership is not promoted to rank 1. No
native computation, range/budget, query, cache identity, first cause or root count
changes. New controlled full-window payload and browser DOM tests cover one root,
two ranks/two spans on one call, foreign source/identity, unlocated explicit range,
saved wake chain and nonzero original coordinates. Frozen analysis goldens stay.


### 2026-10-21 版本准备输入显式留存

版本数据集正常完成、取消或失败均不隐含删除已下载 Trace、操作/inode 辅助文件、manifest 或可用资产。`VersionSourceLifecycle.release` 仅完成已有 case working-set 释放与进度；任务终态由既有逐数据集 job 准入解除占用，不增加全局租约。用户可后续选择 B 或重新选择 A，`acquire_item` 仍校验已保存大小及 SHA 后复用，不重复下载。留存字节继续计入真实磁盘配额，容量不足明确失败，不隐式淘汰其他用例输入。

`version_cleanup_policy=explicit_release` 替代 `after_completed_analysis`；旧 awaiting_job、取消审计、旧策略不再授权自动 unlink。scheduler 仅为明确 `version_abandoned=true` 的 release-version 请求安排有界清理；显式 delete-dataset 路径、路径保护、活动 job/进程复核及文件门禁不变。旧自动整数据集清理已部分执行的 cleaning/failed 保持不可用，停止自动重试，不将剩余未验证文件恢复可用；用户可显式释放再准备，已删除字节不能由升级恢复。

旧逐 case `version_release_pending` 在下一获取时按同一 dataset 文件门禁恢复：文件存在须在 SQL writer 外通过既有稳定文件指纹/SHA 校验，再短 CAS 检查 request/manifest/asset、当前 attempt/cancel 后清待删标记并恢复 availability；文件已被旧进程删除则只收尾该失效引用，按既有观察 hash 下载重建，不继续 unlink。损坏、改源、取消、过期 attempt 均明确拒绝且不误删或标为可用。普通 case 完成不取得 SQLite 连接；JSON、哈希、传输和文件删除不在 SQL 写锁内。此为输入生命周期业务修正，不改变分析结论、范围、首因统计、native/cache/ABI。

Cleanup candidate selection first filters for the version_abandoned key in SQL, then decodes each selected request once. Key presence is not deletion authority: exact boolean true, actual version_groups and non-released status remain required. Stable ordering and the existing eight-dataset batch bound are preserved; ordinary retained inventories do not undergo Python JSON decoding on each cleanup tick.


### Fence scope identity compression acceptance (2026-10-21)


Fence scope planning freezes the decision exactly at the former per-scope
`observation.frame_decision = decision` assignment point. One native-owned
`shared_ptr<const FrozenPlannedDecision>` stores the full Value and cached
content reference per planned window. Native scope clones share that immutable
owner; three existing policy readers borrow its full Value through
`planned_frame_decision`. Replanning creates a new owner. Subsequent public
window coverage enrichment is outside this planned-snapshot identity domain.

Only Fence identity observations omit `frame_decision`; they retain every other
observation member and add the opaque string
`frame_decision_ref = fence-planned-decision/1/sha256:<64 lowercase hex digits>`.
The digest covers the existing native canonical `Value::json()` representation
of the exact frozen snapshot. It is computed once per planned window, not once
per exported identity. Canonical `window_calculations[].frame_decision` stays
complete and follows its existing later enrichment. No facts, scopes, frame
selection, first-cause ordering, statistics, query budgets or transport cap change.

Every identity constructor, promotion/continuation guard and exact comparison
uses the same canonical helper. A legacy full identity is equivalent to its
compact peer only in a known Fence context (native owner, explicit Fence
purpose/kind, or a validated compact peer). A legal window row need not repeat
its task kind. Full plus ref must agree; changed decisions, source/row identity,
foreign references, malformed refs and non-object identity wrappers reject
safely. Ordinary/startup identities with no Fence context remain unchanged.
No JSON input can manufacture a trusted native shared owner.

The internal window saved-scope binding digest is versioned as
`fence-window-scope-ref/2`; category admission refs and their consumers use this
same canonical identity. This intentional internal ref change is distinct from
formal business group/category IDs, window IDs and source/observation IDs,
which must remain unchanged. A unique complete saved-scope join is still
required; no title/time-based or foreign-ref fallback is introduced.

Normal new execute -> new reduce uses compact identities throughout. Existing
implementation/source identity checks still invalidate/recompute old-kernel
file references; no cross-kernel resume bypass is added. Old full saved-report
identities remain readable and normalize for authorization. The low-level
embedded legacy-receipt fixture path may retain full identity views in its
output: this slice does not promise full compression of that compatibility
path or in-place recovery of an old failed large job. The INT_MAX transport
protection remains authoritative for every path.


## 2026-10-21 Trace 打开链接配置

下载来源映射和部署 URL 前缀属于 Python 接入／报告发布职责，不规划进入 C++。
新增 workbench.trace_links 共用投影，版本下载与链接投影共用 path_download_url，
覆盖 Excel 窗口、下载直链、ZIP 和版本 source plan。未恢复暂停迁移，冻结分析输出不变。


## 2026-10-21 Fence 正向时间找帧恢复

按保存的 `39e508e` window_analysis/window_application 函数恢复窗口局部选择，仍由 C++ 执行：
3 周期半开时间候选、256 预算／最长重叠保留／最近 prior 补余、唯一候选／窗口焦点／交集 Running
排名和零／并列未解决。Running 查询保原微秒向外取整；唯一有意修正旧切片 `prior[-0:]` 的预算失守。
只缓存 source 紧凑区间与 focus 引用，不以全 Trace Running 缓存窗口应用。显式配置应用／TID 优先，
无帧不清除显式意图借另一应用，row 显示标签契约不变。

时间帧构成准入集，管线／buffer 关联仅按确切帧身份补充，不删除其他时间帧或准入预算外应用帧；
撤回后加的 pipeline absolute／relative 晋级，主代表仍由既有 callback／frame-start-gap selector 决定。
保 previous.end→current.end 分析区间、原始 frame bounds 和独立精确 Fence 边界；不新增匹配回退算法。
Python 只投影保存结果，普通帧／启动与共用根因不改。源码先行发布与后续构建／实际 ABI 验收分开标注，
单 TU 严格语法检查不能代替运行验证。


## 2026-10-21 Fence 提交分类修正

仍在 C++ WindowSubmissionIndex／共用提交分类器修复：完整无提交才 application_not_submitted；
末帧提交加任一明确前序缺失为 preceding_not_submitted，并保存全部非连续缺失帧；部分已提交不能
被末帧缺失或额外未关联 marker 抹掉。窗口 raw markers 与候选 matched markers 分开保留，
不将历史全 Trace marker_available 误作本窗判据，不引入新的全局覆盖降级策略。

window population 只从所选长帧／明确所属 stage 取长帧 primary，保已有 insufficient 详情；
独立 child 提交保事实，不再触发 no_frame／unknown-long 的应用未送显覆盖。短帧保存显式 native
未知／正提交主结论，关闭报告 legacy no-swap 再推导；drawing-gap 原优先级保留。
presentation_claim=false，不把 swap 升级为显示已呈现。源码先行交付，不宣称未运行的 ABI／完整构建通过。

### 2026-10-21：工具检查点发布去除热路径租约写锁

- 确认 `native_tools -> publication_guard -> Catalog.db` 的竞争是检查点发布续租，
  不是纯日志写入。沿用任务文件门禁和只读控制字段校验，将续租集中在可靠 heartbeat。
- 日志仅在 `run_store.append_event` 局部降级；不全局吞 `Catalog.db` 或结果写入异常，
  不修改 C++ 分析规则、预算、事实缓存身份和冻结分析基线。
- 行为测试使用真实 WAL writer 占锁验证检查点仍能发布，同时验证取消、owner 替换、
  到期租约和必要数据库错误仍会阻止非法完成；另测日志失败后的编排完成状态。

### 2026-10-21：Fence 正向应用帧的窗口结束边界

- 正向候选仅接纳真实结束时间不晚于用户窗口结束的应用帧；结束时间相等允许，超出 1 ns 也排除。
- 过滤先于候选上限、应用选择和长短帧选择，不把越界帧裁短为完整帧；既有三周期回看、source/平台/线程身份、Fence 端点与查询预算保持。
- 原始预览仍可按既有规则明确裁片，预览裁片不等于可进入分析的完整候选帧；普通帧与启动规则不变。

### 2026-10-21：Fence 长短帧调查分流

- 内核以保存的 frame_decision.kind 为准：short_frames 仅投影已有调度测量、调用与原始预览，委托既有窗口绘制／提交规则输出结论，不进入单帧长帧根因调查。
- long_frame 保留选中长帧及准入关联阶段的原根因规则，不附加短帧绘制／提交结论；候选短帧仍可作为原始上下文保存。
- 报告按内核长短分支投影；旧多短帧保存包中的逐帧高负载不再追加为窗口结论。不改普通帧、启动、候选范围、缓存版本、查询预算或原始预览身份。
- 复用现有测量／预览投影，无新跨语言字段或类；以实际原生长短混合与同 Trace 多窗口行为验证。

### 2026-10-21：Fence 展示首条汇总与无虚线缩略图

- 总览复用每个区间最终展示的首条结论，长短帧同口径每区间一次；按展示结论汇总并验证数量守恒，不重新调查或排序根因。
- Fence 图只保留黄色分析区间、原始事件、已定位实线根因标记及真实实线关系；删除虚线装饰，不改普通帧与启动样式。
- 两项均为既有保存结果的报告／前端投影；仍复用原生计数，不增加内核业务规则、查询范围、预算或缓存修订。实际 SVG 与混合窗口报告验证，冻结基线不重生。

## 2026-10-21 内存观测落点

原生计算阶段采样落在 analysis_unit.cpp，平台读取和无业务依赖的诊断封装在 unit_memory_observation.h；Python memory_observation.py 仅负责进程观测，native_unit.py 与 native_execution.py 在既有编排边界调用。没有 Python 重实现原生计算、接口变化或业务类迁移；不恢复暂停的底层改造。指标语义与局限见 contracts.md 的分阶段进程内存观测。


### 2026-10-22 操作资源表局部原生统计

操作资源由逐帧详情改成每个操作一张多帧中位数表。统计职责接入现有 decision_projection.cpp 窄数值内核，resource_sample_statistics.py 仅绑定；operation_resource_summary.py 装配去重已保存样本并格式化，不实现中位数或差异算法。用户明确改变显示口径；既有取证和分析输出保持，未恢复无关迁移。生产库须含 perfsage_resource_sample_medians；不以 Python/JS 计算作兼容回退。


### 2026-10-22 报告逐执行统计与资产输入

报告接线新增C++已保存操作清单汇总窄ABI；Python只编码已有来源、明确应用/操作范围、保存的物理执行身份，不复刻物理执行规则。原生计算和实际绑定已构建验证，既有canonical分析输出不修改。报告显示修复跨应用混合、只含丢帧操作与函数observed状态/无observation_id等断点。历史结果不重生；缺标签/缺资源事实保留未知。原生库默认路径同步了经验证的新库，旧库另行备份，未停止或重启正在执行的任务。

### 2026-10-22 Fence 单阶段长帧准入

修改已迁移的 C++ ScopePlanner 实际调用链：主线程长帧优先；否则以已有关联
pipeline_work 中单个 DrawFrame／CompThread 阶段的实际时长触发 long_frame。
保留主帧身份和已有阶段取证，拒绝多个短阶段累计与相对离群晋级。Python 仅投影。
契约及 UML 权威模型同步；实际构建、原生行为与性能验证结果在本次维护记录中保存。
不恢复其他暂停改造，不重生成冻结基线，不替换其他未提交工作。

### 2026-10-22 操作事件展示接线

生命周期/输入识别继续归C++既有帧匹配事实模块，提取共用 observed_events 供操作清单投影使用；按来源/应用缓存紧凑事件，避免逐操作重扫Trace函数。操作事件经原生execute/reduce进入保存结果，Python publication仅绘制双侧真实时间标记；不恢复Python事件识别与跨帧匹配算法，不改变缓存身份、根因顺序或原分析统计。

### 2026-10-22 目标丢帧操作的计算与保存范围

按用户要求，操作范围筛选落实在C++全局归约及保存清单准入掩码，Python只编码范围、绑定已有测量和报告展示。合并重复/冲突事实后再筛选，目标未知与基线单侧异常不授权操作准入，跨分片基线待全局归约后决定。命中操作内正常上下文仍保留；完整来源目录及共用根因语义不改变。历史结果只读报告也经原生掩码筛选后才计算操作统计；前端操作分布和资源投影同步收窄。


### 正常帧按需求保留轻量数据（2026-10-22）

`target-operation-demand/1` 在 C++ 绑定帧身份后、构建查询端口前，复用操作半开区间关联，确定逐操作取证需求。已确认目标操作无丢帧时，对应基线仅保留检测计数与必要的紧凑身份，不进行根因查询、工作统计、匹配特征补充和详细时间线投影。目标正常帧只投影前端所需的身份、线程、时间、时长、检测状态与操作范围，不进行函数、调度或资源的逐帧详细测量及正常对照调查；外部明确选定的异常观察保留。

混合 batch 中，目标异常操作继续走共享根因规则及必要基线取证；目标缺失、未知检测状态、操作不可观测不能证明正常。完整 FrameDirectory 不裁剪或重排，丢帧计数保持检测事实，未请求详细测量以 count_only/unmeasured 表达，不伪造 observed 或零成本。纯计数来源延迟创建调度与 I/O 查询索引，实际查询时仍遵循原预算、取消和身份约定。Trace 解码及检测所需事实读取仍然存在。该需求是有意业务变化，不改变异常操作第一根因及其顺序。Python 仅增加运行指纹，不重新决定取证需求。


### 2026-10-22 总览同名问题展示合并

问题清单以完整问题名称与指标种类作为展示身份，关键证据及应用/用例/操作不再拆分同名条目；不同证据按原顺序去重并保留，范围名称汇集展示。仅存在一个条目时原样保留既有计数。需要合并时按保存的 metric_id（缺失时 observation_id）委托既有 C++ project_counts 按展示组去重并累计原始整数 count，再使用同指标分母投影占比；冲突计数报错，不静默择一。Python 只装配展示分组与成员映射，不增加内核规则。保留第一条 issue_id、原始标题、前三个代表帧；不修改分析 groups、逐帧结论、progressive 或根因目录。对外 issue_list 字段格式不变，evidence_summary 支持换行并继续转义。

## 2026-10-22 指定应用窗口未命中时恢复默认分析

ScopePlanner 在 C++ 的实际 Fence 范围选择入口优先指定应用；无对应可分析帧时，复用未指定应用的有界时间候选和窗口自动排名，继续分析默认应用。显式 TID 约束不变。保留原生 application_check 说明未命中及 default_analysis，不以未找到结束。普通帧和启动沿既有选择及回退逻辑；无跨语言 ABI 或缓存版本变化，不恢复无关迁移，不重生冻结基线。

## 2026-10-22 已提交 Buffer 未关联 Fence 的业务结论

WindowSubmissionIndex 在 C++ 将既有 submitted／buffer_submitted_fence_cause_unlinked
兜底名称改为应用未送显；PopulationBuilder 的详情保存明确的提交与 Fence 关联缺口。
不改变提交事实、调查范围、长帧与已有进度优先级；Python 只装配分析身份及投影已存结论。
无职责迁移、跨语言 ABI 或类图接口变化；冻结输出不重生，真实原生与报告行为验证见维护记录。


### 2026-10-22 报告双版本根因与差异总结

新增只读 JSON 请求/结果 native-report-version-comparison/1，通过既有 ABI 1 execute 边界调用 grouping::project_version_categories；Python native_unit.report_versions 仅校验 schema、装配已保存 scope/身份/原因与预期丢帧数，不传 result、Trace 时间序列或重新查询 Trace。C++ 复用现有 root_categories 的原因准入、具体对象签名及标题，不在 Python 按名称重建根因规则。结果 rows 提供 id/title/mechanism、目标/基线完整数量与 observed 下界、delta、applications/operations 双侧分布；coverage 包含 expected/observed/explained/complete。计数按 side/source/observation 去重；多个原因可关联同帧，不相加为总体。只有某侧保存观测数量等于其预期数量且每个观测至少有已准入原因时，该侧完整计数可用，否则保留 null 和已定位下界；任一侧不完整时 delta=null，不认定新增、消失或改善。原始结论、顺序、分析 groups、已有分类目录和缓存语义均不修改。

实际报告 _render_projected 与演示模板共用该入口。根因页展示双侧数量/差值/变化以及按应用和操作的双侧分布，含基线独有类别；绑定仅按原生类别 ID，不按显示标题合并不同对象。根因总体表每页5项。窗口报告计数域保持独立，不将窗口按普通帧比较。应用摘要改用完整 category.application_distribution，位置仅用于例示，不以全局 Top 操作推导应用总数；应用操作对比复用已保存的原生目标丢帧操作统计。资源及函数总结直接格式化已有原生中位数/差值，不再次聚合或作因果认定，保留缺失/覆盖不完整状态。操作时序图先展示，各执行筛选和目标丢帧保留规则不变。

## 2026-10-22 Fence 同帧最长 CompThread 的阈值衔接

C++ ScopePlanner 在阶段提升与独立调查入口共用按精确父帧懒计算的墙钟成本。
CompThread 使用显示一周期门槛，必须严格慢于主帧及所有已关联渲染线程；
非最长与相等情形仍只关注应用／渲染。渲染角色别名共用同一规则，补通 OH rs_render。
不改变 IPC／时间关联、主帧优先级、预览事实与原真实阻塞链调查，不新增 Python 业务实现。
pipeline_selection 使用既有字段保存实际触发阈值；接口和类图结构未变，模型说明同步。
新业务身份 display-period-slowest/1 与解析缓存分离；实际原生对照、边界及性能记录见维护记录。

该只读结果还返回内部 target_categories，用原生精确 cause_ref 恢复旧保存结果的类别详情；Python 继续使用既有 resolve_cause 校验，不按标题拼接证据。完成绑定后从公开 ReportView 去掉内部目录，避免重复嵌入全部成员索引。coverage.unclassified_observed 明确未归入可比根因的已保存观测。仅含 Trace 内锁地址且另一侧无法对应的类别标为 unmatched_trace_local_object，缺少侧数量和 delta 保持 null，不输出新增/消失结论；跨侧即使 source_id/observation_id 相同也分别保留身份。


### 2026-10-22 基线丢帧独立完成根因分析

双版本根因/应用分布需要基线全体已检测丢帧的证据，不能以目标代表帧或是否配对作为基线根因的准入条件。此需求有意调整此前 target-operation-demand/1 的取证裁剪：基线检测异常帧及外部明确的基线 jank 范围不再降为 count_only，原始基线 jank scope 保留；原生 build_population_plans 将所有基线 jank 身份纳入既有 representative_fact_ids，由共用 investigate_scopes 执行完整规则。复用已测量 scope，不为准入重复查询或创建第二条业务 finding。正常基线仍按既有需求和配对预算处理；操作详情及操作统计仍只保留目标有丢帧的操作，根因/应用使用独立保留的全体基线 findings。

原有每帧解释查询预算、取消、数据缺失与检测范围约束继续生效；完整准入不保证原因已证实，证据不足仍为待确认。未被原始检测/范围/材料化预算保留的帧不能由报告阶段补出；历史结果须重新分析才能获得缺失根因。新增计算主要为此前仅计数或浅分析的基线丢帧查询和共享根因分析，不是所有正常基线帧。缓存身份继续包含实际原生 artifact_sha256，旧结果不覆写。

### 2026-10-22 操作基线帧跨分片展示修复

操作测量表接线修复（同日）：publication 复用原生已计算的完整函数排他 Running，
不再只从已支持根因选取函数；保存报告摘要同步保留紧凑函数测量。锁表识别原生 caller
字段。统计仍调用既有 C++ medians，不修改内核决策、预算、缓存或根因顺序；无需新增
计算迁移及跨语言字段。行为测试覆盖实际原生 execute、保存后重读与 IO/锁嵌套等待。
IO 与应用页共用 saved_io_objects，补齐阻塞状态、state_hypothesis、合并解释和
io_objects，脱敏身份同步覆盖。专项 20 passed，证据 outputs/operation-measurement-final-tests.xml。

已迁移的操作库存投影直接修正 native/unit_operations.cpp：已关联基线的轻量帧记录不随 count_only 被提前丢弃，最终展示准入仍由全局归约决定。Python 不补造帧、不重查 Trace。跨分片行为测试覆盖同操作正常目标/基线所在分片无查询、另一分片发现目标丢帧后基线时序仍完整；既有无目标故障操作排除保持。无新增跨语言接口或迁移范围。


### 2026-10-22 操作帧统计与轻量基线展示修正

操作帧判定状态与详细取证状态分别投影。正常、丢帧、待确认是 detection_state 的互斥分类；总帧数等于三者之和。count_only 仅表示不进行逐帧详细取证，不能因此把已判定正常的帧标为待确认。100帧、2帧丢帧且没有未知判定时显示98正常、2丢帧、0待确认；若另有23帧判定未知，则显示75正常、2丢帧、23待确认。丢帧率分母继续使用正常加丢帧，不改变检测规则或已有根因。

C++ operation_frame_observations 的已关联帧同时保留目标与基线的轻量边界、身份和判定，不依赖 comparison_detail_required；深分析、查询账本与预算不随展示扩张。Python报告对旧保存结果仅从 operation_frame_inventory.operations[].frames 投影缺失帧，按来源、线程、帧号、调用及半开区间完整身份去重，保留已有展示行；不读取Trace、不运行检测或补做取证。操作汇总来源绑定使用完整操作清单，不以时序图保留的来源集合裁剪已有原生计数。整份报告包含其他操作/未关联帧，操作表仍使用既有目标丢帧操作范围，不能直接要求两者总数相同。schema、ABI、事实缓存及冻结输出不变。


报告绑定来源可用性时，明确失败或不可用的来源不以0帧/0丢帧计入执行汇总；partial 来源仍保留已保存的有效分类数量，并由已有未知帧字段表达判定缺口。


## 2026-10-22 已匹配帧的调度差异根因（有意业务变化）

普通 Trace 的可信 frame_match（baseline_normal / baseline_jank）在原始单帧调查后，
由 C++ append_frame_differences 对具体目标帧及 baseline_frame_reference 调用共用调查内核。
调用内 witness 模式复用事实 owner、函数测量、供给反事实、优先级及等待链规则；
不读取已发布结论来判定差异，不生成预览或执行上下文扩张。Python 只按单帧标题和详情
模板投影原生比较结论。新增 comparison.investigation.schema=native-frame-difference/1，
causes、state_deltas_ns、state_order、minimum_difference_ns 与配对观察身份持久保存。
原始第一根因、hypotheses、验证与总体统计保留；新增差异不进入原根因统计。

按五状态正增量降序调查，相等按原五状态顺序。取消 10%／1ms 解释门槛，仅要求正整数
纳秒差异；不要求所有状态都劣化或整帧净耗时差大于某比例。Running 先对目标完整墙钟
做满供给反事实，包含非 Running 时间，只以该帧真实 threshold_ms 判定是否仍丢帧；
基线缺频率点不否定目标供给事实。不能消除丢帧时按同名完整函数的排他 Running 正差
选择最大者，排除帧外壳与 Binder 传输包装。Runnable 优先比较同优先级语义下实际
优先级变化，否则比较 Runnable 期间竞争线程的 Running 增量；不使用整个帧窗口负载
代替。Sleep 比较锁等待及已验证唤醒依赖的阻塞贡献；IO 按文件，D 按 caller 对比。
结论名称复用单帧模板，时长和次数进入详情。

已匹配基线帧中没有目标观测点时，该点基线值按 0 比较，包括函数、锁、IO、竞争线程
及阻塞线程；缺一类点位不取消其他已知轴。整份基线来源／作用域不可用、身份不明或
约束排除仍显式记录，不虚构匹配。未知频率不能证明供给不足，未知优先级不能当作
优先级 0。差异原因由原生内核写入 causes，报告不因该字段原先未接通而静默回退。
这不是结构重构的输出等价声明，冻结 golden 不重写。ABI、事实缓存版本和既有查询
预算保持；新增生产源及打包清单必须同步，实际原生构建／smoke／ftrace 回放验收。


差异等待证明复用 deep-query/1 的原身份和已完成预算收据；缓存命中不保证再次调用
root.project。配对witness在这种情况下只刷新本地1ns数值内核并绑定原始等待证明，
不领取新图预算，不读取报告结论或将空回调结果当成零状态。差异cause在更换机制／
文件／线程后重建signature_key，不能沿用绝对排名首项的签名；关联组件身份歧义
不当作基线缺点零值。详情模板的显式impact_override_ns只用于投影已保存差异影响，
默认单帧格式保持；原生阈值及判断仍在C++。



## 2026-10-23 检查点体积与有界原生汇总（方案 01／02）

后续方案 03 在存储边界增加 v2 预算引用：确认两处 budget_receipt 完整相同后仅保存 receipt
中的一份，Python 恢复与 C++ verified reader 各自严格解码，归并视图保持不展开恢复预算。
旧无 codec／v1 文件继续读取，完整冲突比较保留预算内容；传输 v1、分析输出、匹配范围、
预算、事实缓存版本和 ABI 不变。不是等待树裁剪或全局对象池，也不自动改写旧资产。
新 Python 写端必须配套新原生读端发布；测试、构建、临时文件与真实样本副本全部位于 G 盘。

新增离线 checkpoint_profile 与 profile_native_checkpoints.py：64 KiB 缓冲、合并数组路径、
限制字段表，统计原始 UTF-8 字节跨度及精确重复候选。超出所选深度的后代仅作结构扫描，
不解码为 Python 大对象。用户提供目录各一份 Trace 经实际内核产生约 100 MB 检查点、
11 条 findings；analysis 约 54.8 MB，continuation 约 27.2 MB，receipt 约 18.0 MB，
其中两处 budget_receipt 各 18.0 MB 字节完全相同。此为小样本，不代表服务器 355 MB 的分布。

native/unit_reduction_inputs.cpp 接入 unit_population 的正式多单元 Trace 已登记文件路径。
先完成原来的所有输入验证，再按单元归并；完整输入仅保存在私有自动删除快照中，后续
按字段读取。正向证据只驻留其原消费者需要的字段，完整重复冲突通过不可变行位置核对。
完全相同的已验证快照逐块比较后可复用相等结论；不同字节仍执行原完整业务比较。
原始校验优先级、顺序、预算、匹配范围、持久检查点、continuation 和恢复收据不变。
单输入及嵌入／派生收据、startup/window 保留原所有权契约；不新增失败后静默回退。

只消除完整单元输入的批量驻留，不承诺最终结果／全局统计自身恒定内存。临时磁盘需求
与检查点总字节数相关，IO 与多次选择性读取有成本；生产 670／4000 份仍需实际验收。
类图、契约、构建源清单和安装包源清单同步；默认库及服务不自动替换。
最终构建／行为对照／内存结果和既有失败复现记录见
outputs/reduce-memory-20261023/verification.json，不重生成冻结输出。


## 对话接入收敛（2026-10-23）

LibreChat试验接入已移除，不再部署独立聊天平台。仅提供平台助手、追问模式，保留原任务
入口及只读进程隔离。旧会话按兼容投影打开，不删除数据库；旧部署键忽略，不激活旧服务。

LangChain 接线属于 Python 输入接入、受控模型调用和已发布报告查询，不涉及 C++ 职责迁移。
复用原助手的定位、参数校验和操作建议；追问不暴露任务草稿或执行能力。LangChain依赖是
Python3.10+的可选agent组；Linux update只在私人配置启用时安装，不提高项目本体最低版本。
保留原助手；LibreChat代码接入已清理，不删除私人数据库。
用户明确4000份吞吐不属于本次对话框接入验收。并行调查改为每轮受限spawn子进程，
父进程保留鉴权与窄工具回调，子进程不依赖分析调度器；不因此开展生产批量任务验收。

stdio MCP属于Python受控工具接入，不涉及C++迁移。配置/会话归属agent_mcp，图执行仍在
agent_chat，进程所有权由agent_process负责；沿用只读声明、命名保护和总预算。
按用户要求，allowed_tools改为可选：省略时发现全部工具（每服务最多128个，超出明确失败），
提供时保持原严格名单校验；不据工具名或annotations猜测权限。此为有意的接入策略变化，
不变更分析内核、codrax追问任务提交边界或进程资源预算。
第三方命令及实际工具名单尚未提供，本次仅验证本地合成Python/Node MCP，不安装第三方服务。


方案 01／02 最终本机验收：Windows 原生构建及源快照校验通过；263 项组合用例、24 项
恢复／编排用例通过，另 7 项原有失败在旧库复现，冻结预期未重生成。32 单元合成输入
峰值 RSS 325.1→42.0 MB（约降 87.1%）；实际双侧样本的重复收据回放 1549.5→804.8 MB
（约降 48.1%），完整结果与已保存旧库输出一致。回放不是两个独立用例，不外推为
670 份生产收益；记录中的耗时未隔离整机负载。旧库产物目录在工作中被清理，最终对照
明确使用此前保存的原完整结果和峰值记录，不重建输出基线。最终原生库保存在 build 下
带 artifact SHA 前缀的独立文件，未替换默认库、未重启服务、未调整 worker 配置。
详细证明：outputs/reduce-memory-20261023/verification.json。

2026-10-23 窗口／Trace 任务心跳：TaskHeartbeat 在领取租约前启动仅传递控制信息的
Python 子进程，续租与分析解释器 GIL 隔离；保留 live-owner CAS、原租约时限、锁竞争
重试、取消／接管和过期发布约束。父进程 EOF、正常及异常退出均关闭控制管道并回收
续租进程；子进程非正常退出显式失败。此为 Python 运行编排修复，不迁移分析规则、
不修改原生 ABI 或输出／缓存版本。受控 GIL 阻塞测试在 Git HEAD 旧实现复现
task lease expired during heartbeat，新实现通过；现场原始任务仅确认租约过期，
未据此断言所有过期都由 GIL 引起。正在进行固定源码快照的批量 Trace 验证，未部署。

2026-10-23 首次续租确认：TaskHeartbeat 在分析前立即续租，事务提交后才确认对应
run_id；父进程限时等待确认，未确认、退出或错误均不能进入分析。取消／接管仍沿用
权威状态检查。独立进程优先使用当前源码根目录，失败附带续租次数、重试、写锁等待、
调度延迟和时钟偏移；不修改原生 ABI、租约期限、过期拒绝发布或分析输出。
新增两项行为测试在已推送旧版本失败、修复后通过；心跳／协议／取消 22 项、实际
原生来源／检查点回归 12 项通过。Linux 现场约 300 秒过期尚未取得时序证据，未宣称
已定位全部原因。真实 32 路径批次触及 4 GiB 内存上限，批量验收仍未通过。

2026-10-23 慢数据库续租：现场 elapsed=226、since_renewal=20、remaining=-86.423、
renewals=2 且无竞争重试，暴露提交／关闭后仍把过期续租计为成功的缺口。心跳改用
专用持久连接与显式短事务，仅该连接禁用自动 WAL 检查点；SELECT 后刷新时间，提交后
立即拒绝已过期租约，并保留上轮数据库耗时。该职责仍属 Python 运行编排，不涉及
C++ 内核迁移、ABI 或缓存变化。受控真实 SQLite 慢关闭／慢提交测试在 9ccb4e6 均失败，
修复后心跳／协议／取消 24 项通过。现场具体阻塞阶段仍不能从旧字段判定，不将 WAL
检查点认定为已证实的唯一原因；慢提交超过租约仍必须失败，不恢复过期租约。

2026-10-23 心跳 WAL 同步策略：现场 last_commit_s=130、last_update_s=0.008、
last_lease_remaining_s=-10.1，明确阻塞发生在提交阶段；用户确认本机机械盘或云盘。
采用 SQLite 既有 WAL/NORMAL，仅作用于续租连接；非 WAL 明确拒绝，领取／取消／终态
继续原持久化方式。断电可能丢失最近续租并更早过期，owner 接管及发布保护不变。
这是 Python 运行编排持久化策略的有意变更，不涉及 C++ 规则、ABI、输出或缓存版本。
FULL 同步等待模型在 0ab94f2 复现 committed 过期；新策略的 38 项组合回归通过。
尚未实测 Linux 内核同步调用或现场存储故障，不能将提交耗时等同已证实的 fsync 耗时。


2026-10-23 CPU 频率业务修正：域识别、代表核限频传播、各域参考频率与互斥影响归因
在 C++ CpuFrequencyDomains 内完成。SourceQueryGeneration 源内装配，普通/启动/Fence/操作
调查与依赖线程借用共同 bounded frequency_supply；旧内核会话也使用同一归一化频率列。
Python 仅更新调查身份与构建清单，未实现备用决策。普通范围补回非 Running 墙钟；
后续原生行为、实际 SYS 数据及性能验收记录见 code-maintainability-review.md。
不恢复其他暂停迁移，不改数值 ABI，不重新生成冻结基线。

## 2026-10-23：报告交付优先的局部修复

已接入现有 workbench worker、Trace 与窗口/启动执行：先冻结截止策略，计算截止时
复用有效检查点归并；单条输入失败保留覆盖信息；失败诊断报告可登记但不提升任务状态。
复用现有原生流式传输，业务根因/统计仍在 C++。这不是 Temporal 控制台组合完成的声明。
本次没有改变原生计算实现、原生 ABI、冻结分析基线或缓存版本，不恢复其他暂停迁移。

资源阶段增加独立停止定时器、已观察后代跟踪和未知 USS 时的准入暂停。后续仍需处理
单个业务单元全部 Store 的常驻峰值、最终 DOM 与大报告内存，并在目标 Linux 上验收。
验证数据、部署及回退说明见 docs/stability-performance-memory-review-20261023.md。

## 2026-10-23 报告门禁收口后继续批次 B

历史完整报告基线保持原件；测试先验证当前展示的两个精确差异，再映射为历史视图。
不通过全局忽略字段、xfail 或重生成样例消除差异，反例覆盖名称、顺序、类型、时长等。

批次 B 首轮已沿既有 Python 控制面修复：引擎映射登记委托 job_authority 的 attempt
门禁；数据库与关闭步骤的二次失败保留原始操作原因。Linux 原生发布复用原构建回执，
校验完整源清单并配对发布／回退；启动增加实际服务环境下的来源、原生选择和 ABI 校验。
未修改 C++ 或跨语言协议、根因、预算、缓存和恢复身份，不恢复暂停的整体迁移。
完整 Python／依赖／静态资源不可变发布、成套回退与目标 Linux 验收仍待后续批次 B
实施；本轮门禁不能冒充这些能力已经完成。权威模型的应用类说明同步。

## 2026-10-23 显式版本清理不阻塞调度

将 `Scheduler.tick` 中同步版本删除接入现有 `ResultCleanup` 后台 sweep，复用标准库
线程及原维护生命周期；保留 8 个/轮、轮末 60 秒间隔，增加失败候选公平轮转与逐步停止。
显式授权、gate 内重读、写事务快照复核和先 tombstone 后删除的边界不变。单文件 IO
仍可能缓慢，修复保证它不占用 dispatcher guard，不以延长取消超时或增加重试掩盖阻塞。

生产改动只涉及 `workbench/scheduler.py`、`result_cleanup.py`、`version_lifecycle.py`，
无 C++ 职责、ABI、分析协议或数据库迁移；无需原生重建。发布时按既有部署流程配套更新
这三个 Python 模块并在维护窗口重启服务，不在本轮自动部署。回退恢复三模块上一配套
版本；新增清理元数据由旧代码兼容忽略，未删除输入仍受原授权检查，已完成删除不可撤销。
删除结果和 `cleanup_pending` 应在目标现场复核；本机 9 项专项通过仅为工程行为验收，
真实规模和目标 Linux 尚未验收。详细证据见维护记录同名小节。


## 2026-10-23 非 Fence OH RS 独立帧分析

新增 unit_oh_rs_frames 原生事实选择和独立结果人口，在 analysis_unit 原 UI 分析之后
复用既有查询会话、预算和 investigate_scopes。UI 统计及根因优先级不改；RS 有自己的
周期身份、异常阶段、应用集合／未知和诊断。跨单元专用归并，Python 无新增根因规则。
部署需重建原生库，保持旧库用于回退，不自动替换服务库。范围与验收见
[OH 普通 UI／RS 帧](../oh-rs-ordinary-frames.md)。

## 2026-10-23 已保存启动统计的只读投影

启动统计接入现有统计 API、助手和 Web／Excel 展示，复用 `ResultReader`、现有原生结果
与 openpyxl；Python 只投影 cohort 身份、计数及五个已保存中位数。实际保存的部分或未知
身份原样保留，不补猜七字段，不合并中位数，不将未观测置零。原生去重和分组职责不变，
不迁入新业务规则，不恢复暂停迁移；本项无需 C++ 构建、结果重算或历史数据迁移。

部署按既有流程配套更新统计服务代码与 Web 资源并重启，回退恢复本次展示增量的上一
配套版本，不改写已保存结果。9 个唯一 Python 用例及 Node 展示检查通过，仅验收合成
已保存结果的投影、权限／完整性门禁与导出；真实 Trace、4000 份吞吐、真实浏览器及
目标 Linux 尚未验收。证据及自然语言耗时误路由的先失败后修复记录见维护记录同名节。

## 2026-10-23 Trace 最终结果驻留边界与发行完整性

原生已提供流式归约，但 Python 接收后完整构造 findings，仍随结果人口增长。
本轮在正式 Trace 路径接入 ijson 逐行解码、既有临时 JSON 行存储、窄工作流摘要和
既有索引发布器；保持 C++ 决策与公开默认接口。该项属于 Python 传输／投影／发布职责，
不新增 Python 分析规则、不恢复无关迁移。只有 findings 外排，原生计算、其他元数据、
最大单行及磁盘 IO 仍需独立控制，不能据此宣布 4000 份任务全部达标。

安装资源复用 setuptools 的 native/*.cpp 与 native/*.h 模式，并以实际编译计划及
本地 include 闭包防止发行物缺源。隔离 wheel 安装已从固定的 169 个原生文件完成
80 个生产翻译单元的冷构建及真实原生小验证；该 wheel 是打包验证快照，早于本轮最终
Python 外排修改，不是所有工作树增量的最终发布包。完整证据见本轮能力审查。

部署须从最终审定源码重新制作配套发布物，并使用现有服务环境及原生库门禁；临时文件
继续使用受控运行目录，Windows 本机设为 G 盘。回退恢复上一配套发布物，无缓存版本、
结果协议或数据库迁移；不要整体回退共享工作树。性能取舍须按完整保存链路复核，
正式 4000 份验收仍须使用真实数据、目标内存上限与截止时间。

## 2026-10-24 原生容量修复代码先行

按用户要求先修改、不等待完整构建：C++ 新增独立 stream64 协商入口，Python 正式
流式路径显式要求该能力；原有整块和 stream ABI 1 保持 INT_MAX 保护。合并已消费的
批次数组使用标准 move，解释辅助人口提前释放；业务投影增加细分阶段观测。
这些是传输和对象所有权收敛，完整全局结果的有界驻留尚未完成，不恢复无关迁移。

跨语言代码、契约及权威 UML 已同步；修改后原生构建、实际行为与性能验收仍待完成，
不能用语法检查替代。部署必须配套更新绑定和原生库；回退使用上一配套版本，无数据库
或保存结果迁移。详见 [原生结果容量修复](../native-stream-capacity-20261024.md)。


## 2026-10-23 七项风险修复迁移边界

本轮局部 C++ 迁移包括多源事实驻留管理、启动文件回执按需消费和资源测量时间索引；
输入配额、租约传播和上传存储索引仍归 Python 编排/存储职责。SourceLease 替代事实裸借用，
回收时销毁 source-local 查询索引，来源身份与全量分析人口不变；不恢复无关暂停任务。

发布使用配套 Python wheel 与原生库；native/*.cpp、native/*.h 包含构建所需闭包，必须
从隔离安装目录实际构建后再验证。不要用源码目录兜底代替发行物检查。Windows 输出、
构建缓存、临时目录、合成 Trace 和 pytest 缓存均在 G:\codrax_test。

服务存储新增 schema 6（上传索引与完成分块压缩）。部署前停接新任务、等待/取消在途
上传并退出服务，对数据库及运行目录备份；新版本启动在事务内完成迁移。失败会回滚，
不得绕过版本门禁或让旧新服务同时写同一数据库。此步骤未自动对本机服务执行。

回退时先停止服务，用本轮新代码连接目标数据库，在一个事务内执行
perfsage.workbench.upload_session_storage.restore_legacy(connection)，成功提交后再恢复
上一配套 Python/原生发布物；该函数展开原有 received 列表、清除索引标记并恢复 schema 5。
也可在服务关闭后恢复部署前数据库和运行目录备份。不要整体回退共享工作树或删除用户
未提交修改。测试环境的 round-trip 回归不能替代生产数据库备份与现场验证。


## 2026-10-24 批次 B：固定发布代次与回退

部署、依赖装配及发布保持 Python 职责，不改变分析、展示、预算、缓存或恢复协议。
release_runtime 仅复制 src、native、templates、static、docs、部署脚本与 pyproject 元数据；
复制前后核对完整输入摘要，发生源码漂移即拒绝。既有 retired-source 仅在候选副本中
按原清单归档，原工作树不被清理。配置、原始输入、数据库、缓存和运行产物不复制进候选。
每代在 runtime/releases 下使用独立 venv，复用现有依赖安装器、pip 缓存与原生构建器；
构建回执、全部依赖／模板／静态资源摘要和解释器身份保存于只读代次。服务 ExecStart
固定到该代次，运行数据与私有配置仍在原位置，更新不再原地覆盖活动代码或依赖。

候选在停止服务前，以实际服务解释器和账号完成非空合成任务、报告读取、原生 owned
plan/apply、流式检查点及显式取消恢复；验收收据必须匹配源码、解释器、原生路径和摘要。
OS 文件锁排斥并发更新。启动复验完整文件清单、Python 来源／prefix、最终原生选择及
ABI；健康检查必须返回候选 UI 身份。unit 原子切换，操作员钩子与配置路径保留。
候选准备失败不停止旧服务；固定代次切换失败恢复原 unit 与原完整代次，回退失败保留
最初原因及异常因果链。无可验证旧固定代次的首次／旧可变部署只恢复 unit 并保持停止，
不能宣称复原了升级前已被覆盖的源码。回退不还原数据库或跨内核复用检查点。
Linux systemd 账号、权限与现场存储验收单列；Windows 编排测试不能代替现场证明。

## 2026-10-24：本机版本批量验证修复

本轮只修改 Python 元数据事务与运行截止预留，职责属于存储和调度。原生计算、ABI、
冻结输出和缓存版本不变，没有恢复其他迁移。内部辅助函数不增加跨语言字段或新组件。
引擎指纹变化后使用新任务验证，不重绑旧任务或修改其冻结身份。实际批次、回归及
剩余限制见 docs/version-batch-validation-20261024.md。

### 批次 B 后续代码收尾：候选依赖和工具验收

requirements(project, deployment=...) 的元数据由固定候选提供；可选私有配置位置只
决定既有 agent 依赖开关，默认调用行为不变。安装器不再在复制后读取原工作树 pyproject。
发布探针按 I/O plan.records 检查任务，以空/非空 codrax 合成计划分别验证 owned 和
现有 JSON 传输；完整保存结果严格比较，同时保持原第一根因与影响归因。
启动门禁与当前 Python 调用链一致，要求 stream64 ABI、execute/reduce stream64 和
owned checkpoint64；缺失时明确拒绝，不降级或静默回退。旧库缺 stream64 的实际验证
失败不等于代码回归通过；按本次指示不等待构建，配套原生与 Linux 现场验收仍单列。
## 2026-10-24：解释中间人口外排

后续已接入完整根 findings 与 Candidate 外排：正式 Trace 流式归约的完整行、候选及解释存于现有私有行存储，业务规则通过同步 reader/editor 与数组 adapter 共用，最终流编码直接消费各行。历史身份和分组特征由原规则在完整行上生成，私有投影不进入输出。该阶段已运行真实原生 ABI/冻结分组/取消恢复/形状兼容专项；不代表发行构建、所有嵌套结果或 4000 份现场验收完成。最新状态见 `docs/native-full-findings-20261024.md`，下文是前一阶段记录。

已将 common/work/audit 的逐行 sink 接入正式 C++ workspace 归约；原物化 API 保留并调用相同规则。复用 ReductionRowMap、现有 JSON stream 和临时文件生命周期，没有新增数据库或重型框架。完整 findings、Candidate 缓存及最终输出物化仍是后续边界。本项只收敛局部内存，不代替 4000 份验收；完整构建不作为编辑前置条件，发布仍须完成原生行为及容量验证。详见 `docs/native-explanation-spill-20261024.md`。

# 2026-10-24：OH 帧事务与 UiFirst 补充链

新增事实提取直接位于 C++ `unit_oh_frame_dependencies`，普通 UI 调查和独立 RS 调查在保存前调用；Python 继续只投影报告。现有首因决策、原 UI 统计和查询预算不变。保存原生回执携带补充事实，旧回执缺失时保持缺失。支持确证的事务身份边与跨 composition 延后；UiFirst 缺缓存任务代次及队列缺前驱时只保存观察，不构造因果。当前阶段完成源码、契约、类图及用例，按用户要求不等待构建，实际新库行为和性能验收仍待完成。

## 2026-10-24：统一构建部署后的控制链修复

集成已完成的原生改造，固定源码并通过同生产对象的原生 smoke 后，使用配套 Python/DLL
验证和部署。本聊天新增修复只涉及 Python 调度：映射登记被拒绝与租约不可观察是两回事，
同一次任务需保留只读租约检查和晚到取消，同时保持终态不可重绑、替代 attempt 不受旧观察
影响。复用 jobs 权威及既有取消通道，不另建调度框架，不改变 C++ 计算职责或分析基线。
批测覆盖完整、部分、失败诊断报告，并包含发布索引和 HTTP 可查看性；详细证据见
`G:/codrax_test/outputs/unified-kernel-batch-20261024-01`。


## 2026-10-24 update 全链检查

此次仅修改 Python 部署与备份编排：剔除旧环境残留、按候选依赖创建隔离解释器、验证账号路径和原生选择、在停服前验证 JSON/unit、冻结源生后端代次健康身份，并保留备份前数据库版本。不迁移 C++ 职责、不恢复暂停任务，不修改冻结分析输出。完整步骤、验证和数据库回退边界见 ../update-deployment-audit-20261024.md；Linux 现场验证不能由 Windows 回归替代。


## 2026-10-24 job 日志同步进度

Python ExecutionTiming 复用已有锁维护本轮 unit/source 完成数，生产 prepare 成功/失败和恢复分支共用该入口；C++ ExecutionProgress 在既有控制器切换点输出开始/结束，既有循环输出真实计数，不把 Trace 业务规则搬回 Python。归并使用既有回调的同步模式，报告只增加开始/结束日志。没有新心跳/监控线程，不修改预算、优先级、结果/缓存版本、C ABI 或恢复约定。模型和 02-runtime/04-kernel 视图同步诊断边界，具体验证与部署见 ../job-log-progress.md。

## 2026-10-24 封存代次的统计持久化修复

纯产品只读发布验收复现比较分析写源码 runtime 的 SQLite 错误。默认统计由 serve 组合入口绑定工作区，显式配置保持优先；更新停服后复制旧默认 SQLite 并保留源文件，随后备份，目标存在不覆盖。探针隔离统计到临时目录；备份/恢复包括统计元数据，规则与 ABI 不迁移、不变更。旧恢复器可能拒绝新增根元数据成员，应使用配套新恢复器，回退旧代码需要时用既有显式统计路径指向已恢复数据。

## 2026-10-24 独立 RS 帧规划的平台提前准入

`unit_oh_rs_frames::has_oh_rs_frame_sources(SourceSet, configuration)` 仅检查已有 descriptor，复用既有 enabled_source 平台规则（版本侧配置优先于全局配置，再取来源声明）。analysis_unit 在进入 oh_rs_frame_planning 前使用该检查；全体来源不适用时不进入阶段。planner 对混合来源逐条先筛选再 acquire，避免排除来源触发事实重新驻留。

guest／AOSP 不增加独立 OH RS 人口，harmony／all 与既有来源回退语义保持不变。此变更不关闭卓易通已有送显链 RS 依赖调查，不改 UI 帧、首因、统计、预算、缓存或 C ABI；Python 不增加平台决策。内部接口及内核类图同步。

## 2026-10-24 单用例驻留局部回退

移除 load_sources 自动把四路解析上限用作驻留容量的启用代码；完成事实及查询索引
随单元存活，C++ 计算／结果规则不变。保留显式 SourceResidency、10 点后的元数据
修复、槽位、stream64、有界归约和 guest RS 适用性。Python 共用预备映射配置投影，
修复旧 IO 模式仍进工具准入的入口。没有新框架、后台任务、内存预算或默认静默回退。
配套原生构建、生命周期和组合回归见 ../oct23-residency-rollback-20261024.md。
