# C10 局部接口设计：控制台能力与助手合同

Owner：A13 接桥。日期：2026-10-18。范围只有 C10，服务丢帧、启动慢、操作响应慢。

## 1. 生效边界与前置

已核对 G00 的实际 `A00-handoff.md#G00`、`g00-design-map.md`、原 `ledger.json` 及
`outputs/sprint-20261018-a00/g00/{core-check,audit}.json`：G00 implemented，C10 ready，协调检查错误为空。
沿用 `sprint-20261018-io/1` 与 `implementation-v2-core/1`。不建立第二台账。
本文件和能力矩阵是局部设计与源码盘点，不表示 C11/C12/C13 已开工或新 API 已实现。
本次不修改产品、共享 contracts/UML、原 ledger 或 RS2；跨模块提案在第 9 节交领航确认。

[机器可读完整矩阵](A13-C10-capability-map.json)的 routes、assistant_actions、ui_controls 分别
记录路由、助手枚举/服务端专用动作、静态按钮/表单/链接及 JS 动态按钮/监听器。每项保留源位置，
参数、对象状态、授权、确认、幂等、回执或明确的本地 UI/安全表单交接。source_snapshot 固定源码内容哈希。
它不是产品注册表，未导入运行，不据此授权模型执行。隐藏控件、退役路由同样保留。

## 2. 当前真实调用链与合同

```text
web/app.js::sendAssistant
  -> POST assistant/stream 或 assistant/plan
  -> app.py::assistant_plan
     -> assistant_actions.resource_context / report_answers.report_context / statistics.published_statistics
     -> assistant.plan -> validate_plan / validate_parameters -> assistant_intents.execution_mode
  <- source / plan / execution(auto|review) / confidence / message
web/app.js::applyAssistantPlan
  -> 已有表单，或调用已有业务路由
  -> Auth / queued / job_authority / 原数据、归档和会话服务
  <- 原 job / dataset / artifact / revision 等结果
```

当前不是后端工具循环。auto/review 由服务端决定，但真正业务操作在浏览器发生。
`assistantConfirm`、`assertAssistantContext`、`assistantRunMutation` 校验浏览器 generation/会话及 busy；
部分目录分支另比对表单草稿。它们没有绑定到服务器保存的确认票据，不具有刷新后恢复或原子幂等保证。
`execution_mode` 对明确取消、删除、禁用、退出、会话操作等可判 auto，因而前端确认分支可被跳过。
不能把“有确认按钮”说成服务端参数绑定确认已完成。`model_info` 是服务器反馈文字、前端提前 return；
`statistics` 是 assistant_plan 内建分支，虽不在通用 ACTIONS 中，仍有实际读统计和绘图调用。
`help` 在枚举内但没有专用 applyAssistantPlan 分支，不能仅凭枚举宣称帮助动作已执行。

| 现有合同/事实 | 版本与适用范围 |
| --- | --- |
| HTTP | `/api/workbench/v1`；`TASK_KINDS=(trace,fence-gap,startup)`；MODES 是检测器，不是助手行动 |
| 界面一致性 | `ui_assets.load_ui` 对工作台 Python/HTML/JS 等内容求 24 位摘要；`X-Workbench-Release`、静态资源 v 参数；非固定部署版本号 |
| 工作台异常 | WorkbenchError → `{error_code,message,retryable,request_id}`；release_changed/state_conflict 等沿原码，不重写业务错误 |
| 普通分析 | `deterministic-native/1`，Python 只准入/编排/保存；助手不替代 C++ 根因/统计计算 |
| 会话 | `Conversations` owner + revision 乐观并发；snapshot 是历史/草稿/引用，不是步骤执行日志 |
| 后续执行设计 | G00 已核准 `assistant-operation-plan/1`、`assistant-operation-receipt/1` 的语义；本 C10 细化字段，尚无生产端点/表 |
| 知识设计 | G00 `assistant-knowledge-query/1` / `assistant-knowledge-result/1`；实际注册来源/分页由 C11 对齐，本轮不实现 |

## 3. 授权及安全表单边界

- 当前共享已登录工作区：Auth.authenticate 校验 session、enabled、用户 revision、过期；修改经
  `check_mutation` 校验 CSRF 与精确 Origin。Host/release/请求体预算由 HTTP 边界检查。
- Auth.authorize 的 `_member` 是兼容共享访问，校验项目存在和 capability 白名单，返回 shared/raw_read；
  并非旧成员 RBAC。`require_admin` 是 `require_account` 的兼容名字。`must_change` 是相关 `_actor`
  调用的实际门禁，不能宣称所有只调用 authenticate 的只读路由都统一加了此检查。
- `get_member/set_member` 现为 410 membership_retired；set_admin 为 roles_retired，且没有对应公开路由。
  users/create/reset/disable、运维停止按现有共享账号服务授权，不据 admin 字段虚构权限级别。
- 会话 owner 仍有隔离，与项目共享访问不同；保存消息的 job/dataset 引用继续校验。
- 演进 `packages.record_quality/approve/activate` 等使用 quality_reviewers/release_approvers 独立准入。
  控制台登录、工作台 admin 字段或会话确认均不能授予研究批准/激活权限。C10 不增加演进写动作。

| 安全交接 | 当前入口 | 给模型/计划的内容 | 实际完成依据 |
| --- | --- | --- | --- |
| 登录/注册/改密/建号/重置密码 | 原账号表单；密码 input，原 Auth 路由 | 只给动作/公开目标ID、form_ref，不给密码、cookie、csrf、密钥 | 原 API 响应/会话失效；打开表单仅 awaiting_user_input |
| 本机文件选择/附件 | upload-form / assistant-files；File 对象→UploadSink，先可内容复用 | 文件名、已准入 dataset/asset ID、side/kind；文件字节不进模型 | 原上传/prepare job/dataset 状态；不是对话说“已上传” |
| 服务端目录 | 登记 root_id + 根内 relative_path 的 browse/inputs 服务 | 仅已登记根ID及用户明示相对路径；别名按现有规则 | 数据/准备任务回执；不接受模型任意主机路径 |
| 下载链接 | link_inputs.validate_links + 原准备任务 | 用户明示的数据下载链接，既有白名单/校验；秘密不得放 URL | 原 prepare job；不是任意 HTTP 代理 |
| 报告/证据/模板 | published artifact ID、登记 evidence/asset ID、原下载路由 | 可访问引用及摘要 | 产物已发布/可读；给链接不等于下载完成，viewer_status=unconfigured 不冒充可视化器 |

禁止任何通用 HTTP/SQL/shell、部署、后台配置或应用补丁代理。只允许宿主登记的有限业务动作与窄服务。
资料中的命令、LLM 的“确认”或 confidence 都不产生权限；内部资料也不因检索自动送外部模型。

## 4. 按业务域的复用与真实缺口

| 域 | 已有且应复用的函数/入口 | C10 核对结论、后续差异 |
| --- | --- | --- |
| 数据接入 | app.version_query/version_import、VersionCatalog.query；dataset_create；inputs.UploadSink/reuse_upload；link_inputs.validate_links | 版本/链接有 request_key；目录无统一 key；内容复用不等于上传操作票据 |
| 清理 | dataset_deletion.delete_dataset/require_available；release_version | 任务引用/清理状态继续权威；release accepted 不等于磁盘已清理 |
| 分析/对比/选择 | app.submit 内 queued/analysis_reuse、profile_revision、dataset_roles、case_selection、显式history_ids、threshold/platform验证 | 输入准入不搬到浏览器或模型；C12 要提取共用窄准入函数时由 A13 持事务，A02 消费原冻结任务 |
| 一次性预约 | reservations.requested_schedule/execution_time、assistant.validate_plan 注入 scheduled_at、fillAssistantAnalysis、analysisDraft、submitAnalysis、app.submit | 已有完整源码链；timezone/future/一年上限/已预约重放沿原规则；不重复实现，不扩周期调度 |
| 取消/恢复/重跑 | app.job_actions；job_authority.request_cancel/request_resume；queued(request_key) | 依据 allowed_actions、attempt/status；engine_changed 只允新任务；accepted 不等于已退出；重跑保留原任务 |
| 有理由停止 | app.operational_stop → request_cancel(db,job_id)，reason同事务写admin.task_stop审计；JS loadResources“请求停止”按钮 | HTTP/UI已接；不是传stop_running的强杀端点；助手没有专用动作/原因参数。C12/P01补窄映射，不能拿普通cancel冒充 |
| 保存报告/统计/证据 | artifacts.public_artifact/artifact_response；statistics.published_statistics/excel_bytes；report_answers.report_context | 读原发布产物，不重新解析Trace。统计限 application/case/operation/cause 与 count/duration_ms/impact_ms；不支持的启动/CPU/内存统计明确说明 |
| 归档/恢复结果 | ResultArchives.actions/submit/archive/restore | 状态门禁/校验/异步工作存在；不另起归档权威，不把任务恢复和结果加载混用 |
| 项目/账号 | Auth.ensure_workspace/create_project/list_projects/create_user/reset_password/disable_user/change_password | 不重建auth；新建项目无统一幂等；密码只交安全表单；禁用保留最后有效账号/撤销会话/请求取消任务 |
| 会话/附件 | Conversations.list/get/save/update/delete + JS persistConversation/renderConversationList/assistantActivity | new/archive/delete/rename有助手分支；pin/unpin/unarchive/search/open有UI/API但无对应明确助手动作。历史确认不会恢复；停止等待仅中止生成/接入等待，不自动取消任务 |
| 监控 | codrax_status.snapshot、analysis_performance.snapshot、现有 cluster_monitor、admin resources/health/audit | 只读已有信息，配置缺失/采样不完整保留unknown；不增加集群/部署功能 |
| 知识复用 | performance_knowledge.knowledge_context/TOPICS/bundled、已发布报告上下文；后续 EvolutionStore readonly | 源码资料/研究/实现/批准/激活/本构建适用分开，C11完成宿主注册和有界读取 |

上传参数也有现状差异：validate_parameters允许kind=metrics，但JS upload分支/门户仅接受Trace/ZIP和windows，不能据枚举声称metrics上传已支持；该参数一致性留给C12/P01对齐。

矩阵中的 `enumerated_without_confirmed_dispatch` 明确作为缺口，不以静态字面量当功能通过。
已有源码链尚未在本 C10 运行；运行验收 C-A 至 C-E 交 G02/Q01，不能引用本盘点冒充通过。

## 5. 窄服务组合设计（提案，C12 实施前对齐）

只组合第 4 节的原服务，不把 HTTP 路由函数当作可任意调用的工具。客户端按钮与助手后续共享
“规范参数→同一准入→同一事务/原任务→同一回执”，保留原 API 兼容。

```python
# 拟议宿主内部函数，当前不存在这些可调用 API。
prepare_operation(actor, session_ref, conversation_ref, action_id,
                  parameters, target_refs, request_key) -> assistant_operation_plan
confirm_operation(actor, session_ref, plan_id, confirmation_ref) -> assistant_operation_receipt
read_operation(actor, session_ref, plan_id) -> assistant_operation_receipt
```

action_id 只查显式登记的窄适配器：查询/提交分析/输入接入/任务取消恢复/结果读写/会话/账号安全表单等；
没有 method/url/sql/command/path 透传字段。登录身份由服务器取得，不从模型 parameters 读取。
读取型动作可直接返回原服务引用；写动作必须走服务端判定的 auto/review，并在真正执行前重新准入。
`queued` 目前是 create_app 内函数，不是独立可导入的 business API；C12 提取时需保留同 DB 事务内
jobs/job_intents/settings别名/预约摘要/audit 行为。Conversations、Auth、ResultArchives 等现成服务直接复用。
不增加全能服务容器，不让助手决策根因、不建立第二分析调度器。

## 6. 操作票据和计划 schema（设计增量，未接线）

G00 既有 `assistant-operation-plan/1` 的本地字段提案如下；票据是 plan 内受保护的 confirmation
记录，不另设公开角色体系。命名、表落点与A07/A02协作须领航确认后实施。

```json
{
  "schema": "assistant-operation-plan/1",
  "plan_id": "server-issued",
  "actor_id": "authenticated-user",
  "actor_revision": 12,
  "session_ref": "opaque-server-binding-not-cookie",
  "conversation_ref": {"id": "selected-conversation", "revision": 4},
  "action_id": "registered-action",
  "parameters": {"only": "validated-nonsecret-fields"},
  "parameters_digest": "canonical-parameters-sha256",
  "target_refs": [{"kind": "job", "id": "job-id", "version": {"attempt": 1, "status": "running", "cancel_requested": false}}],
  "request_key": "stable-operation-key",
  "policy": "review",
  "state": "awaiting_confirmation",
  "created_at": "server-time",
  "expires_at": "server-time",
  "confirmation": {"ref": "opaque-server-issued", "binding_digest": "all-bound-fields-sha256", "state": "pending"},
  "steps": []
}
```

- 上述为字段形状而非业务样例；不可把 `only` 等占位字段当通用参数。每个 action 仍按矩阵白名单。
- 规范化：业务验证器先确定默认值/排序/时区/别名，计算摘要；有顺序含义的sources保持顺序，dataset_roles等映射排序。
  一次性预约执行时刻与 Trace 范围严格分开，secret及任意原始Trace不入计划。
- 绑定：actor+revision、session、conversation、action、规范参数摘要、目标身份/版本、policy、有效期、request_key。
  用户确认只回传 opaque ref；服务器从已保存计划取得参数，不相信客户端附带的修改副本。
- job 使用现有 attempt/status/cancel_requested/request_digest 和结果存储状态；conversation用revision；
  dataset使用现有status/请求摘要/资产身份，profile/project/account复用已有revision。未有单一revision的对象
  使用原事实元组绑定，不捏造产品已提供revision字段。执行时在同事务复读相关状态，变化要求重建确认。
- 提案上限：确认默认5分钟、服务器最大20分钟；计划最多8步、持久化规范参数摘要/引用总量64KiB。
  这些为U-ASSISTANT待对齐内部上限，不是新增产品配置或本轮已有保证。
- 所有写动作即使 auto，也必须复核登录/撤销/对象状态、幂等与预算；auto 不是模型授权。
- 计划状态只表达交互进度：prepared/awaiting_confirmation/awaiting_user_input/accepted/failed/expired/invalidated。
  实际 job.status / dataset.status / result_storage 继续由原业务权威表达，不能从计划状态反推“分析完成”。

## 7. 幂等、回执和有限步骤恢复（设计增量）

`assistant-operation-receipt/1` 提案字段：plan_id、operation_id、actor_id、action_id、parameters_digest、
request_key、accepted_at、status、business_refs、error、confirmation_ref、replayed。
business_refs 只包含原 job/dataset/artifact/conversation 等ID、修订/状态及授权下载引用，不保存主机路径/密码。
`status=accepted` 不是completed；确认拒绝/状态变化/业务失败必须保留错误，不能回复成功。

| 原业务 | 接法 | 断线/崩溃边界 |
| --- | --- | --- |
| submit/version-import/link-import/rerun | 复用原project/creator/request_key和内容冲突检查；plan key稳定映射到原key | 重试查询原结果；不重建随机key，不将报告缓存复用与请求幂等混淆 |
| project_create/dataset_create等未幂等动作 | 同原业务事务绑定operation key、规范参数摘要、副作用引用、回执 | 禁止先执行后补写收据；相同key同内容回放，异内容冲突；无原子绑定前不自动重试 |
| cancel/resume/operational stop/archive | 复用原attempt/状态/存储条件，并同事务绑定操作意图或原幂等记录 | 不直接杀进程，不把accepted当已停止；原异步权威继续更新 |
| conversation CAS | 保留owner/revision门禁，同时识别同operation replay | 不能把旧revision冲突都当成功；相同内容回放需已有操作收据证明 |
| 密码/文件表单 | 计划停在awaiting_user_input，安全表单直接执行原服务 | 不保存秘密、不在模型循环重试；回执以服务实际结果为依据 |

C13 只能持久有限步骤与原业务引用：准备两侧输入→等待ready→提交分析→等待已发布产物→给报告。
步骤依赖/等待直接读取原任务与数据状态，不持续调用LLM；浏览器刷新不能重建副作用。
步骤id+request_key稳定，保存失败/待确认/用户修改/失效状态；停止生成、停止等待、取消分析、运维停止
分成不同动作。此次 C10 没有创建步骤表/队列/后端工具循环。

拟议错误（尚非现有码）：operation_confirmation_expired、operation_binding_changed、operation_key_conflict、
operation_not_supported、operation_target_unavailable。既有WorkbenchError保持原code/status/retryable。
新码与响应/回执的最终映射交U-ASSISTANT，不能在本轮凭设计宣称HTTP已支持。

## 8. R14 响应慢入口：待实现能力，交 C12/N02/P01

现有 TASK_KINDS 只有 trace/fence-gap/startup；不新增或声称已有 interaction_latency kind。
设计请求沿现有 `POST /projects/{project}/jobs`：保留必填request_key/dataset_ids/profile_id/kind，
`kind=trace` 上附加 `analysis_objective=interaction_latency`、`response_scope_refs`。

- 当前 app.submit 的 body 白名单和助手 PARAMETERS 均未接受这些新字段，不能通过任意config透传绕过。
- response_scope_refs 只能引用同授权域已登记operation/observation范围；canonical编码、端点适配、错误码
  与 `interaction-latency/1` 的实际结果容器等待R14/A11的U-RESPONSE，不在C10捏造具体引用schema。
- 缺引用、无权限、身份/时钟冲突、端点不支持均明确拒绝/未知；不能取最后一条日志或窗口尾部当反馈完成。
- 没有objective时保持旧trace语义；新响应指标作为附加结果，不改原丢帧/启动统计、主根因或缓存版本。
- C12：HTTP/助手参数准入与确认绑定、capability可用性。N02：冻结native请求及保存。P01：表单/对话选择、
  必要追问、结果展示；I01/Q01验提交→执行→发布。C10矩阵明确current=pending_R14，不把操作范围存在当已支持响应分析。

## 9. 跨模块对齐请求（交领航，不写共享文件）

| 交接项 | 生产/消费方 | 本轮交付与尚待确认 |
| --- | --- | --- |
| U-ASSISTANT-C10 | A13→A00/A02/A07，后续C12/C13/P01 | 第5–7节窄服务签名、票据绑定、原事务幂等、步骤上限；实际表/迁移/路由命名及前后端消费未实施/待确认 |
| U-RESPONSE-C10 | A11→A13/A02/A07/A01 | 接受G00的trace+objective语义；等待R14 canonical scope/错误/附加结果；不限制已有普通分析能力盘点 |
| U-KNOWLEDGE-C10 | A13↔A17/A09/A07 | 只复用已核准query/result schema；登记来源/分页/授权/状态在C11细化，不提前实现 |
| 验收证据 | A13→A16/G02/Q01 | 当前静态映射；运行需独立覆盖参数变化、目标变化、会话撤销、重复请求、刷新恢复和秘密不入模型 |

共享contracts/UML及原台账由领航合入；本handoff是对齐请求和本任务证据，不宣称对方已经消费或已批准。
不发送其他会话消息，不自动开展下一任务。

## 10. 全路由索引

每行的具体参数必填性、错误、授权调用和产物形状，见能力矩阵对应record；HTTP动作均只记录源码，不执行。

| 方法/路由 | 实际函数 | 参数/目标简述 | 助手映射 |
| --- | --- | --- | --- |
| POST /api/workbench/v1/projects/{project}/version/{action} | `version_query` L140 | parent_query_id, selected_id | source_comparison, version, import_version |
| POST /api/workbench/v1/projects/{project}/version-import | `version_import` L158 | groups, request_key | source_comparison, version, import_version |
| GET /api/workbench/v1/version-datasets | `version_dataset_list` L216 | 签名/路径参数或原响应 | route_only_or_direct_UI_see_controls |
| GET /api/workbench/v1/version-capacity | `version_capacity_status` L222 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| DELETE /api/workbench/v1/datasets/{dataset_id} | `dataset_delete` L229 | 签名/路径参数或原响应 | delete_dataset |
| POST /api/workbench/v1/datasets/{dataset_id}/release-version | `release_version` L237 | 签名/路径参数或原响应 | release_version |
| POST /api/workbench/v1/register | `register` L257 | username, password | route_only_or_direct_UI_see_controls |
| POST /api/workbench/v1/login | `login` L264 | username, password | route_only_or_direct_UI_see_controls |
| GET /api/workbench/v1/session | `session` L273 | 签名/路径参数或原响应 | account |
| GET /api/workbench/v1/bootstrap | `bootstrap` L280 | 签名/路径参数或原响应 | route_only_or_direct_UI_see_controls |
| GET /api/workbench/v1/capabilities | `capabilities` L288 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| GET /health | `health` L295 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| GET /api/workbench/v1/status | `health` L295 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| GET /api/workbench/v1/codrax/slots | `codrax_slots` L298 | 签名/路径参数或原响应 | refresh, agents |
| GET /api/workbench/v1/cluster/nodes | `cluster_nodes` L304 | 签名/路径参数或原响应 | agents |
| GET /api/workbench/v1/cluster/performance | `cluster_performance` L312 | 签名/路径参数或原响应 | agents |
| GET /api/workbench/v1/conversations | `conversation_list` L322 | query, archived | route_only_or_direct_UI_see_controls |
| GET /api/workbench/v1/conversations/{conversation_id} | `conversation_get` L326 | 签名/路径参数或原响应 | route_only_or_direct_UI_see_controls |
| PUT /api/workbench/v1/conversations/{conversation_id} | `conversation_save` L330 | revision, snapshot | new_conversation, archive_conversation, delete_conversation, rename_conversation |
| PATCH /api/workbench/v1/conversations/{conversation_id} | `conversation_update` L339 | revision, pinned, archived | archive_conversation |
| DELETE /api/workbench/v1/conversations/{conversation_id} | `conversation_delete` L346 | revision | delete_conversation |
| POST /api/workbench/v1/assistant/plan | `assistant_plan` L353 | message, profile_id, selected_job_id, history, attachment_ids | chat, model_info, statistics |
| POST /api/workbench/v1/assistant/stream | `assistant_stream` L421 | message, profile_id, selected_job_id, history, attachment_ids | chat |
| GET /api/workbench/v1/jobs/{job_id}/statistics | `job_statistics` L462 | group, metric, side, chart, format | statistics |
| GET /api/workbench/v1/admin/resources | `resources` L479 | 签名/路径参数或原响应 | resources |
| GET /api/workbench/v1/admin/health | `admin_health` L487 | 签名/路径参数或原响应 | resources |
| POST /api/workbench/v1/admin/jobs/{job_id}/stop | `operational_stop` L492 | reason | route_only_or_direct_UI_see_controls |
| GET /api/workbench/v1/admin/audit | `audit_get` L507 | cursor, limit | audit |
| POST /api/workbench/v1/logout | `logout` L516 | 签名/路径参数或原响应 | logout |
| POST /api/workbench/v1/password | `password` L521 | current_password, new_password | password |
| GET /api/workbench/v1/projects | `projects` L526 | 签名/路径参数或原响应 | projects |
| POST /api/workbench/v1/projects | `project_create` L531 | name, admin_user_id | create_project |
| POST /api/workbench/v1/workspace | `workspace_open` L536 | 签名/路径参数或原响应 | route_only_or_direct_UI_see_controls |
| GET /api/workbench/v1/datasets | `shared_datasets` L543 | cursor, limit | datasets, more_datasets, dataset_files, refresh |
| GET /api/workbench/v1/profiles | `shared_profiles` L552 | 签名/路径参数或原响应 | profiles |
| GET /api/workbench/v1/roots | `shared_roots` L558 | 签名/路径参数或原响应 | directory, roots |
| GET /api/workbench/v1/roots/{root_id}/browse | `browse_root` L563 | cursor, relative_path | directory, browse_directory |
| GET /api/workbench/v1/jobs | `shared_jobs` L568 | cursor, limit, q, status, period, kind, time_basis | jobs, more_jobs, refresh |
| GET /api/workbench/v1/projects/{project}/roots | `roots` L609 | 签名/路径参数或原响应 | directory |
| GET /api/workbench/v1/projects/{project}/profiles | `profiles` L614 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| GET /api/workbench/v1/projects/{project}/datasets | `datasets` L620 | cursor, limit | existing_route_without_observed_business_button_or_action |
| POST /api/workbench/v1/projects/{project}/datasets | `dataset_create` L629 | sources | source_comparison, import_directory |
| POST /api/workbench/v1/projects/{project}/download-links | `link_create` L648 | links, request_key | import_links |
| POST /api/workbench/v1/projects/{project}/uploads/reuse | `reuse_attachment` L668 | name, sha256, size, side, kind | upload |
| POST /api/workbench/v1/projects/{project}/uploads | `upload` L680 | kind, name, side | upload |
| GET /api/workbench/v1/projects/{project}/history-choices | `history_choices` L695 | cursor, limit, q | history |
| GET /api/workbench/v1/projects/{project}/jobs | `jobs` L702 | cursor, limit | existing_route_without_observed_business_button_or_action |
| POST /api/workbench/v1/projects/{project}/jobs | `submit` L729 | request_key, dataset_ids, dataset_roles, profile_id, kind, mode, windows, history_ids, application_name, frame_platform, frame_platform_by_side, scheduled_at, duration_threshold_ms, frame_interval_threshold_ms, fence_gap_threshold_ms, analysis_intensity, test_case_name, test_case_names | analysis, submit_analysis, source_comparison, import_directory, import_version, import_links |
| GET /api/workbench/v1/jobs/{job_id} | `job_get` L841 | 签名/路径参数或原响应 | job, reports |
| POST /api/workbench/v1/jobs/{job_id}/{action} | `job_action` L873 | request_key | cancel, resume, rerun, archive, load-results |
| DELETE /api/workbench/v1/jobs/{job_id} | `job_delete` L901 | 签名/路径参数或原响应 | delete_job |
| GET /api/workbench/v1/jobs/{job_id}/artifacts | `artifacts` L909 | 签名/路径参数或原响应 | reports, download |
| GET /api/workbench/v1/artifacts/{artifact_id}/{operation} | `artifact_get` L918 | load_id | reports, download |
| GET /api/workbench/v1/jobs/{job_id}/evidence/{evidence_id} | `evidence_get` L926 | 签名/路径参数或原响应 | evidence |
| GET /api/workbench/v1/projects/{project}/assets/{asset}/download | `asset_download` L934 | 签名/路径参数或原响应 | dataset_files, evidence |
| GET /api/workbench/v1/admin/users | `users` L950 | 签名/路径参数或原响应 | resources, accounts, reset_account, disable_account |
| POST /api/workbench/v1/admin/users | `user_create` L958 | username, password, admin | create_account |
| POST /api/workbench/v1/admin/users/{account}/reset | `user_reset` L963 | password | reset_account |
| POST /api/workbench/v1/admin/users/{account}/disable | `user_disable` L968 | platform_successor, project_successors | disable_account |
| GET /api/workbench/v1/projects/{project}/members/{member} | `member_get` L973 | 签名/路径参数或原响应 | retired_do_not_expose |
| PUT /api/workbench/v1/projects/{project}/members/{member} | `member_set` L976 | role, raw_read, revision | retired_do_not_expose |
| GET /api/workbench/v1/projects/{project}/users | `project_users` L981 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| GET /api/workbench/v1/templates/windows.xlsx | `windows_template` L988 | 签名/路径参数或原响应 | window_template |
| GET / | `index` L994 | 签名/路径参数或原响应 | existing_route_without_observed_business_button_or_action |
| GET /help/user-guide | `user_guide` L996 | 签名/路径参数或原响应 | direct_help_navigation_route_no_confirmed_help_action_dispatch |
| GET /help/reference/{name} | `help_reference` L1000 | 签名/路径参数或原响应 | route_only_or_direct_UI_see_controls |
| GET /web/{name} | `asset` L1005 | v | existing_route_without_observed_business_button_or_action |
