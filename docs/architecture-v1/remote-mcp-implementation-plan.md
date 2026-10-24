# codrax 远程 MCP 第一版实施方案

日期：2026-10-23。状态：待评审实施方案，未实现、未部署；不恢复暂停的架构迁移。

## 1. 目标与现状

同事在各自 Agent 中配置一个 HTTPS MCP 地址，经个人认证后，选择产品、版本和明确的测试用例，提交分析、查询进度、读取已发布结果和证据。计算集中在服务端，客户端不安装原生分析环境。

2026-10-23 范围收敛：首版仅通过版本触发，不开放单份 Trace、本机路径、文件上传或任意 dataset_ids 提交。测试用例必须显式选择至少一项；缺失、空列表及代表“全部”的特殊值均拒绝，不自动扩大到整版本分析。本节及下文版本工具契约取代早期通用数据提交设想。

本方案以当前工作树为依据，包含尚未提交的代码；实施前须固定审阅提交与在途文件所有权。架构依据为 README.md、contracts.md、migration.md 与 ../architecture-implementation.md。

已核对的实际实现：

| 位置 | 当前能力与约束 |
| --- | --- |
| workbench/app.py | FastAPI 接入；任务提交、queued、job_actions 等仍是 create_app 内部函数，不能直接作为独立应用服务复用 |
| workbench/auth.py | 个人账号、密码哈希、Cookie 会话与用户 revision；但 _member 明确采用共享工作区语义，成员角色不再限制权限，raw_read 恒为 True |
| workbench/auth.py | require_admin 目前委托 require_account；账号管理不是实际管理员权限边界；list_projects 返回全部项目 |
| workbench/worker.py | authorized 仅检查执行账号启用和项目存在，尚不检查项目成员授权 |
| workbench/scheduler.py、analysis_queues.py | 唯一 dispatcher、持久任务、small/bulk 两个逻辑队列与共用 worker 预算 |
| workbench/job_authority.py、job_intents.py | attempt、取消意图、恢复与终态裁决；不另外建立 MCP 任务状态机 |
| workbench/statistics.py、report_answers.py、artifacts.py | 已有统计、报告上下文与发布资产能力；读取能力仍需提取窄接口、分页和审查字段 |
| workbench/agent_mcp.py | 内部对话 Agent 调用外部 MCP 的客户端，不是对外 MCP Server |
| vnext/tasks.py、native_execution.py、native_unit.py、native/ | 现有业务编排及实际原生执行路径；普通分析冻结 deterministic-native/1 |

结论：可以复用计算与任务体系，但不能将现有登录接口直接包装成“已经具有项目隔离”的远程 MCP。个人认证、项目隔离和全部旁路访问需要独立验收。

## 2. 第一版范围与部署选择

第一版采用 Python MCP 接入层，与现有工作台组装在同一个服务进程中，挂载 /mcp，通过 HTTPS Streamable HTTP 对外提供服务。只启动既有一个 Scheduler。首次试运行部署独立受限实例和独立 Store；不在当前共享工作区上直接切换权限语义，也不复制现有私人输入、配置和报告。

受限实例的 Web、HTTP API、MCP、报告与原始资产下载共用同一授权策略。现有共享部署可保留 shared 模式，远程 MCP 必须配置 restricted 模式；缺少身份配置、管理员初始化或权限模式时启动失败。shared 模式不得注册 /mcp。模式是部署级显式配置，不允许由请求、模型或 Token 选择。

第一版通过现有 VersionCatalog 查询产品、版本和用例，服务端将版本选择冻结成登记数据，再沿现有版本分析链路提交。用户无须知道 dataset_id。支持单目标版本分析及目标/基线版本对比，两种模式均必须显式选择测试用例。只暴露版本来源当前实际支持的分析类型；具体枚举由现有 TASK_KINDS、MODES、来源能力和校验器共同确定，不把仅存在于目标 UML 的 response 等设计能力声明为已上线。现有控制台上传功能可保留，但不属于 MCP 首版用户流程。

第一版不开放账号/成员管理、删除、任意路径浏览、任意 URL 下载、SQL、命令执行、任意内核查询、在线 LLM 根因、自动重跑或自动恢复。预约提交、历史比较的复杂选项和 MCP 大文件上传不进入首版工具面。

```text
个人 Agent --HTTPS/Bearer--> /mcp 协议适配
                              |
                        认证主体 + 委托范围
                              |
Web/HTTP ----------------> 共用应用用例 + RestrictedAuthorization
                              |
                     jobs / job_intents / audit
                              |
                     既有 Scheduler / Worker
                              |
                 vnext/tasks -> native_execution
                              |
                     native_unit -> C++ 内核
                              |
                既有发布流程 -> 有界结果/证据查询
```

## 3. 第一版工具契约

所有工具使用结构化 inputSchema/outputSchema，拒绝未知字段。ID 是服务端登记标识；工具不接受 actor、role、权限声明、worker 数量、配置路径、native 库路径和 shell 命令。下表是拟实施契约，不代表当前已有同名 API。

| 工具 | 核心输入 | 返回内容 | 权限 |
| --- | --- | --- | --- |
| get_capabilities | 无 | 工具版本、可用分析枚举、参数限制、部署支持的功能 | 已认证 |
| list_projects | cursor、limit | 当前主体可见项目与有效能力 | project.read |
| list_products | project_id、cursor、limit | 授权版本来源中的产品 ID、名称和查询引用 | dataset.read |
| list_versions | project_id、产品查询引用、product_id、cursor、limit | 版本 ID、显示版本号、revision 和查询引用 | dataset.read |
| list_test_cases | project_id、product_id、target_version 引用、可选 baseline_version 引用、cursor、limit | 精确用例名称、各侧可用性、可选择状态和选择快照引用 | dataset.read |
| list_analysis_profiles | project_id、cursor、limit | 可用 profile_id、revision、名称、允许的分析选项；不返回原始配置 | task.submit |
| list_analyses | project_id、cursor、limit、可选 status | 可见任务 ID、名称、创建者、阶段、allowed_actions | task.read |
| submit_version_analysis | project_id、request_key、product_id、target_version 引用、test_case_names 非空数组、选择快照引用、profile_id、kind；可选 baseline_version 引用/mode/应用名/既有阈值/analysis_intensity | job_id、原任务状态、reused、status 查询参数、当前 allowed_actions | task.submit + 服务端受限版本登记能力 |
| get_analysis_status | job_id | 原始 status、attempt、阶段/进度、覆盖限制、error_code、allowed_actions | task.read |
| get_analysis_result | job_id、section、cursor、limit、可选既有统计过滤 | 已发布 summary/findings/statistics/artifacts 中一种结构化投影，证据 ID 与结果修订标识 | report.read |
| get_evidence | job_id、evidence_id | 已登记的范围、摘要、来源及受控查看入口；不重新解析 Trace | evidence.read |
| cancel_analysis | job_id | 已接受的取消意图、job_id 与最新可见状态 | task.submit + 任务创建者；项目负责人可取消项目内任务 |

get_analysis_result 的 section 枚举固定为 summary、findings、statistics、artifacts；不接受任意查询表达式。findings 的顺序、根因名称和统计完全来自既有结果。get_evidence 首版只承诺当前已存证据摘要；更深层结构化证据只有在已有持久产物支持时增加，不能借此重算或调用模型补齐。

列表默认 20、最大 100 项；单次结构化工具输出建议上限 256 KiB。通过分页和明确 truncated/next_cursor 处理超限，不静默丢失根因或统计；单条超大证据返回摘要与受控获取入口。分页游标绑定主体、过滤参数与结果修订；权限变化后重新鉴权，不能依靠旧游标继续读。

submit_version_analysis 请求示例（版本引用来自查询结果，不能只凭可能重名的显示版本号提交）：

```json
{
  "project_id": "<已授权项目 ID>",
  "request_key": "<客户端本次意图的稳定唯一键>",
  "product_id": "<产品 ID>",
  "target_version": {"version_id": "<目标版本 ID>", "query_id": "<目录查询引用>"},
  "baseline_version": {"version_id": "<基线版本 ID>", "query_id": "<目录查询引用>"},
  "selection_snapshot_id": "<用例选择快照引用>",
  "test_case_names": ["<明确选择的测试用例名称>"],
  "profile_id": "<服务端配置 ID>",
  "kind": "trace",
  "analysis_intensity": "medium"
}
```

服务端内部生成 dataset_ids/dataset_roles；用户不能借这些内部字段绕过版本与用例限定。版本号先在指定产品内解析为稳定 version_id；重名或歧义时返回候选，要求用户选择。用例目录复用 VersionCatalog lookup 与 case_selection 的 execution_identity/choices，保留原始用例身份，不按文件名猜测。

测试用例准入规则：test_case_names 必填、非空、去重后仍至少一项；仅接受目录中确切存在且可分析的用例。单版本要求目标侧存在；对比首版要求每个所选用例在两侧均有可分析 Trace，list_test_cases 显示双方可用性并标明缺失原因。不满足时返回 test_case_unavailable，不静默丢弃、不把缺失侧当零。没有用例元数据则拒绝提交，提示补齐来源元数据，不退化为整版本分析。全部用例也须逐项明确列出，不提供 all/* 等绕过值。

现有 case_selection.selected_cases 在字段缺失时代表全部用例，因此必选约束必须在共用版本提交用例的服务端入口显式执行，不能只靠 MCP schema 或提示词。该约束是本次新版本提交入口的业务准入要求，不改旧任务快照、旧入口的历史兼容语义和内核规则。窗口、下载、用例规划与既有过滤继续共用实现。

用例选择绑定项目、产品、双侧版本及 revision、目录快照与确切名称。登记前验证并冻结选择；后台准备、实际下载和分析再核对冻结集合，限定实际 Trace 获取与分析范围为所选用例，允许按既有契约获取必要共享辅助元数据。目录过期且尚未受理时返回 selection_expired 要求重新选择；版本来源变化不得静默换用其他数据。

版本登记与分析提交复用现有 replay_registration、queued 和请求摘要，不假装多个步骤天然处于同一事务。以 project + actor + request_key 保持一个版本提交意图，冻结完整规范化请求摘要，并记录登记数据与分析任务引用；重试继续同一意图，登记成功而任务未创建时续接，不重复登记/重复计算。元数据准备未完成则由持久意图续接任务创建，只有登记数据不返回“分析已提交”；首次响应返回可查询的 submission_id 和 pending_preparation，任务创建后关联 job_id。意图仅维护提交步骤，不拥有第二套分析运行/终态状态。幂等回放先查询已受理意图，不能因原目录快照过期拒绝已成功提交的重试。同键异参返回 idempotency_conflict。业务复用保留现有缓存身份、引擎版本、报告验证及输入完整性检查；不新增 MCP 专用计算缓存。

get_analysis_status 额外接受 submission_id/job_id 二选一，前者在创建任务前查询准备状态，任务创建后投影原 job 状态。list_analyses 返回本人的待提交意图及可见分析任务，并明确区分；失败登记/准备记录可追溯，不伪装成正在分析。

工具错误统一投影既有 WorkbenchError，包含 code、message、retryable、request_id；必要时附 retry_after。协议错误、认证失败与业务失败按 SDK 的协议规则区分，不能把失败包装成成功结论。无权限的对象读取采用统一 not_found，列表和总数也按授权过滤。

## 4. 个人认证

正式首版采用 OAuth Authorization Code + PKCE S256。codrax 是资源服务器，授权服务器优先使用公司现有身份设施；目前仓库不能证明该设施存在。身份设施选型、目标 Agent 的 OAuth 能力是实施阶段必须核实的接入依赖。无现成设施时部署成熟的独立授权服务器，不在 MCP 适配器中手写完整 OAuth 服务。

流程：

1. Agent 连接 HTTPS /mcp；401 通过 WWW-Authenticate 指向受保护资源元数据，再发现受信授权服务器。
2. 浏览器完成人员登录及授权，展示客户端名称、项目范围、读取/提交/取消权限。授权码绑定 PKCE 与已登记的 redirect URI。
3. Agent 用授权码换取专用于 codrax 的 Access Token；刷新凭据只保存在客户端凭据存储和授权服务器。
4. codrax 校验 issuer、签名/有效算法、audience/resource、有效期及 scope；不能仅解码 JWT。issuer + sub 映射到本地用户 ID，不按模型传入用户名或未经验证的 email 自动绑定。
5. 每次工具调用重新检查本地 enabled、must_change、账号授权版本、委托是否撤销和项目权限。协议会话不替代身份认证。

建议 Access Token 10 分钟；本地委托记录包含 grant_id、issuer、sub、本地 user_id、client_id、有效 scopes、项目集合、有效期、撤销时间和授权 revision。采用可校验的委托 ID 与 Token 绑定，或对接授权服务器 introspection；仅有可长期离线验证的 JWT 不足以实现即时撤销。本地权限/委托查询首版不跨请求缓存。Token 和刷新凭据不得写入日志、任务快照、Trace 元数据或模型上下文。

拟定 scopes：perfsage.read、perfsage.analyze、perfsage.cancel、perfsage.raw.read。第一版工具不返回原始 Trace，默认不申请 raw scope。即便 Token 有 scope，也必须同时通过本地项目授权及委托项目限制。客户端注册首批采用受控登记，验证目标 Agent 实际支持的注册方式；不宣称所有个人 Agent 均能零配置使用。

保留 Web Cookie + CSRF 的验证边界；MCP 使用独立 Bearer 验证路径。禁止把 Bearer 随意转成共享 Cookie、接受 URL 查询参数 Token 或将凭据转发给分析子进程。浏览器打开报告仍需本人 Web 登录与同一项目授权；Agent 读取结构化内容直接走 MCP。首版不提供免鉴权报告链接。

个人 Token 到期、退出 Agent 或撤销某个客户端委托，只阻止后续调用；已接受的任务继续由服务器托管。账号禁用或项目分析权撤回则沿既有持久取消路径终止其执行，语义见下一节。两者不可混淆。

## 5. 权限与隔离

有效权限 = 有效个人身份 ∩ OAuth scope ∩ 委托项目集合 ∩ 当前项目成员能力 ∩ 资源归属/状态约束。客户端提供的 project_id 只是选择条件；job/dataset/evidence/artifact 的项目归属必须从数据库解析并交叉验证。

restricted 模式建议按已有 members 表的 viewer、analyst、admin 枚举建立以下明确映射，旧行不自动恢复为有效授权：

| 角色 | 能力 |
| --- | --- |
| viewer | 项目内数据元信息、任务状态、已发布报告、摘要证据 |
| analyst | viewer 能力 + 提交分析 + 取消本人任务 |
| 项目 admin | analyst 能力 + 项目成员管理 + 取消本项目任务 |
| 平台运维管理员 | 受控账号管理及部署运维；不因运维身份默认获得所有项目原始 Trace |

raw_trace.read 必须同时具备成员 raw_read 标志和本次委托 raw scope；证据摘要、统计等也做字段审查，不能只隐藏 asset_id 而泄露未授权文件内容。项目成员共享项目内报告；若需要“同项目每个人也互不可见”，另建私有项目，首版不引入任务级 ACL。

必须同步完成以下隔离，不能只在 /mcp 外层检查一次：

- list_projects、全局 jobs/datasets/history 列表、助手上下文、统计、日志和搜索按主体过滤，避免旁路暴露名称、总数和摘要。
- 所有对象 ID 访问核验实际 project_id；evidence 必须同时属于指定 job，artifact 必须属于已授权任务；跨项目拼装输入、profile 和历史引用一律拒绝。
- Web、下载、在线报告、上传、共享目录/版本数据入口及账号/密码/成员管理使用共用 restricted 策略。require_admin 的共享兼容实现不能作为管理员门禁。
- 服务部署不暴露可绕过鉴权的静态报告目录或对象存储桶；下载每次鉴权。已有跨项目内容缓存命中只用于内部计算复用，不授予项目外的登记对象和结果访问权。
- 数据、结果和缓存继续使用受控项目路径与内容身份；不得将服务端路径、工具配置、凭据和内部命令行返回 Agent。

首次上线通过独立运维初始化流程创建平台管理员并核验每个用户/项目的成员表；关闭默认 guest 与不受控自注册。已有共享数据未来迁入受限实例时需先制作并审核授权清单，默认不授予未登记成员；本方案不直接更改现有共享服务。

授权检查时点包括工具入口、提交事务、任务开始/恢复、发布前。worker.authorized 接入相同窄授权函数；撤销账号或项目分析能力时，同一事务写授权版本与既有 job_intents 取消意图，调度通知仅用于唤醒。执行中 Worker 按既有取消检查点响应，发布事务再次校验，取消延迟不等于允许迟到发布。仅撤销报告读取权不取消任务，但立即拒绝读取。

## 6. 共用任务与内核的实施方法

先从 app.py 按行为边界提取以下窄应用用例，让原 HTTP 路由委托，再加入 MCP：

- AnalysisSubmission：完整复用请求校验、用例选择、窗口规范化、输入盘点、profile 冻结、deterministic_configuration、submission_identity、报告复用检查、幂等与 queued 的事务语义。其前的 VersionAnalysisSubmission 共用 VersionCatalog、version_group_selection、版本登记/准备与版本执行单元规划，负责必选用例、版本引用冻结和持久提交步骤；不在 MCP 工具函数复制现有 version-import 路由逻辑。
- AnalysisControl：共用 allowed_actions、请求取消/恢复的状态检查及 job_authority。MCP 首版只暴露 cancel，不开放 resume/rerun。
- AnalysisQueries：共用列表、状态/进度、已发布统计、结论和资产/证据投影。依赖只读存储与发布产物读取能力，不持有调度或任意执行能力。
- RestrictedAuthorization 与 TokenAuthenticator：分别负责当前本地资源授权和外部身份验证；在组合入口装配，不把 FastAPI Request 或通用服务容器传给分析策略。

这是有限的用例提取，不要求把目标 UML 所有类型一次实现，不建设动态插件框架。get_analysis_result 优先读取现有结构化发布产物与 published_statistics；不能用内部 Agent 的自然语言问答路径或 HTML 字符串抓取代替稳定结果契约。若结论只存在既有报告上下文，提取确定性的只读投影，不产生新根因或统计口径。

持久执行仍是 jobs + job_intents -> Scheduler -> Worker -> vnext/tasks -> native_execution/native_unit -> 实际 C++ 内核 -> 既有发布 -> job_authority。MCP 提交成功条件是持久事务已提交；通知失败也不丢任务。MCP 连接取消只结束本次请求，显式 cancel_analysis 才写业务取消意图。提交响应丢失后按 request_key 重试。

沿用 small/bulk 分类、项目/账号轮转、workers/解析/内存/磁盘预算、attempt fencing、原检查点与恢复规则。Token 的 client_id 不变成独立调度用户，防止同一账号用多个 Agent 争抢配额。入口做有界速率限制和查询并发限制；超限明确返回 busy/retry_after，不新建一个执行队列，不增加内部 workers。统计与报告读取放在线程池并限制读取/输出预算，不能阻塞 ASGI 事件循环或解析完整 Trace。

本次功能属于 Python 接入、授权、编排和结果投影，不增加 C++ 根因职责，不改变 ABI、缓存版本、优先级、范围、分析预算和冻结输出。若实施中发现工具需要新增计算能力，按 migration.md 局部迁入/修改 C++ 并接通真实调用链，另列业务差异；不得在 Python 补一套内核规则。

## 7. 文件与接口变更

以下新增路径是拟定落点，实施前核对既有组合点与在途文件所有权：

| 位置 | 变更 |
| --- | --- |
| workbench/analysis_submission.py、version_analysis_submission.py | 从 app.py 提取提交及版本登记用例；版本+必选用例准入、持久幂等续接及小型依赖契约 |
| workbench/analysis_control.py、analysis_queries.py | 共用控制与查询投影 |
| workbench/authorization.py | restricted 项目能力和资源授权；shared 兼容策略显式隔离 |
| workbench/mcp_auth.py | 受信授权服务器适配、Token 验证、主体映射与委托撤销 |
| workbench/mcp_server.py、mcp_tools.py | 协议生命周期、严格工具 schema、结果/错误映射 |
| workbench/app.py、cli.py、deployment.py | composition root 装配、部署模式、/mcp 与元数据配置 |
| workbench/auth.py、worker.py、storage.py | 身份复用、权限门禁、最小持久结构迁移和恢复/发布再鉴权 |
| pyproject.toml | MCP 服务依赖独立于内部 LangChain agent extras；核实当前 Python >=3.8 与 SDK 实际版本兼容性 |
| contracts.md、migration.md、uml-model.json | 工具/认证/隔离/异步/错误契约、实施顺序、实际类型与依赖；生成受影响类图 |
| ../code-maintainability-review.md | 实施记录、验证证据与仍未交付项 |

持久结构至少覆盖外部身份映射、客户端委托与撤销、平台运维权限；优先复用 members 但必须明确 restricted 模式的授权来源与 revision。具体 schema/迁移版本随实现提交，升级前备份，不能仅因旧 members 行存在就认为权限已经生效。审计关联 request_id、user_id、client_id/grant_id、项目、工具、业务对象、结果和耗时，不记录 Token、完整工具输入或 Trace 内容。

MCP SDK 版本需与首批目标 Agent 协商版本一起冻结，不照搬内部 agent extras 中的依赖钉死。SDK 若不支持项目当前 Python 下限，应明确服务部署的最低 Python 版本或升级范围，并验证安装；不可先写入一个不可安装的依赖组合。

## 8. 实施顺序与验收

1. 冻结契约：确认首批 Agent、注册方式、身份设施、受限实例数据范围；将本方案的正式接口同步到 contracts/migration/UML。上述内容未确认前可以做行为提取与测试，不能部署一个伪装成隔离的共享入口。
2. 提取共用用例：HTTP 仍走同一路径，提交/取消/查询行为对照通过；不改输出基线。
3. 完成受限身份与权限：OAuth、主体映射、委托、所有 Web/API/下载旁路、worker 和发布检查；先通过双账号双项目隔离验证。
4. 加入 12 个 MCP 工具：协议、schema、分页、有界投影、审计、幂等与限流；与 HTTP 共用应用服务。首版仅版本分析，强制明确测试用例。
5. 独立实例试运行：使用合成/获授权数据；至少两个同事账号和两类实际 Agent 验证登录、提交、断线、查询与撤销。正式接入逐批开放。

验收清单：

- 缺失/空白/空列表/重复/通配符用例、未知用例、对比单侧缺失、版本歧义、选择快照过期和来源 revision 变化均覆盖；拒绝前不得下载未选 Trace 或启动分析。显式多选只获取和分析冻结用例及必要辅助资料。
- 版本登记成功后服务崩溃、元数据准备失败、创建分析任务前后断线、目录快照过期后的已受理重试均能追溯/续接；同一提交意图不得产生重复分析。
- 同项目允许共享结果；跨项目列表、数量、任务、profile、数据、证据、artifact、Web 报告和下载均不能越权；直接构造 ID、嵌套引用、旧游标和并发撤权均覆盖。
- 普通用户不能重置他人密码、禁用他人账号或修改项目授权；仅隐藏 MCP 工具不算通过。
- Token 错签名/issuer/audience、过期、委托撤销、用户禁用均被拒绝；同一工具每次调用独立鉴权。Token 到期不杀已受理任务；撤销项目分析权触发持久取消并阻止发布。
- 相同 request_key 的并发/响应丢失重试只产生同一业务结果；同键异参冲突。客户端断线、服务重启、取消竞态及恢复遵守现有 attempt 和终态权威。
- 同一冻结输入、配置、内核和预算，经 HTTP 与 MCP 提交得到相同根因顺序、统计、范围与证据；不重生成冻结基线。明确区分业务结果复用和独立计算对照。
- 构建并验证真实 C++ 调用链，运行既有行为对照与有代表性的性能样例；不能以 Python fallback 通过代替验证。纯接入改动也须证明没有绕过 native。
- 10/50 个并发客户端提交/轮询的分级负载试验，核验请求预算、单 dispatcher、全局 worker/内存上限与队列公平；使用同一机器/库/数据对比直连与 MCP 的排队时间、计算耗时和服务开销。4000 Trace 的 8 小时目标是既有业务验收目标，不因 MCP 接入宣称已达成。
- 建议查询目标：已缓存状态查询 p95 < 500ms（10 并发客户端的明确测试配置）；提交含盘点与身份检查，单独记录耗时，不用入口性能指标掩盖准备成本。完整报告查询必须证明读取/响应预算有效。
- Windows 构建、测试、临时文件、缓存、运行数据与验证结果均显式放 G:\codrax_test 对应子目录；Python 禁止 F 盘 pycache，pytest cache/basetemp 指向 G 盘，原生验证使用 G 盘工具链及库。服务用 G:\codrax_test\start-service.py；不自动打开报告，不提交真实 Trace 或私人配置。

回滚：先停止新 MCP 提交并撤销委托/关闭路由，已有 jobs 由原调度继续托管；不回滚任务记录、不删产物、不强杀内核。授权 schema 迁移采用前向兼容停用方式；受限实例不得为回滚而改为 shared。当前共享生产实例不受试运行切换影响。

## 9. 协议依据

- [MCP 远程服务说明](https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/remote-servers.mdx)：远程服务使用 Streamable HTTP。
- [MCP 授权规范](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/authorization/index.mdx)：资源服务器、发现和 Token 授权边界；实现时固定目标协议版本并验证客户端兼容。
- [RFC 9728](https://www.rfc-editor.org/rfc/rfc9728.html)：OAuth 受保护资源元数据。

OAuth Token 时长、角色映射、输出上限、独立受限实例及性能阈值是本方案建议，不能理解为规范强制要求或当前项目已实现能力。
