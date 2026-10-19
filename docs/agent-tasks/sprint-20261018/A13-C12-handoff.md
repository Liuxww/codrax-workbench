# A13-C12 独占交接（部分候选，未宣称 C12 完成）

任务：external-dispatch/C12；日期：2026-10-18。产品与测试只保存
`outputs/external-cooperation/C12/staged/`，公共文件只交精确前后像 patch；不修改正式源码、
其他会话交付、原 ledger、正式 contracts/UML。不构建、替换 DLL、启动服务、运行真实分析、
请求外部模型或打开报告。响应慢/R14 暂停；C11、C13 没有认领。

## 实施设计、既有能力核对与边界

先读取根 AGENTS、同目录 README/C12、V2 README/priority/work-item/D18、架构 README/
contracts/migration，核原台账、C10 完整矩阵/接口设计/原 handoff、N01 所在 A02 handoff。
初始 git status 有大量其他 owner 脏修改，未覆盖。固定输入及当前内容 SHA 见 inputs.json；
capability-audit.json 保留完整 C10 原矩阵及 C12 的已接/继承只读/安全表单/缺口清单，
不把 C10 静态覆盖或旧 104r2 当本候选验收。

职责是 Python 业务编排、授权、持久化，不涉及 C++ 计算迁移。共用原 Auth、Conversations、
queued、job_authority、link_inputs、analysis_reuse、版本准入、审计/取消/预约/冻结实现。
分析输入校验从 submit 原代码提取一次，prepare 与实际提交共同消费，未重写 Trace 业务规则。

完整设计和**具体待核准事务提案**在 interface-proposal.md：无 DDL、新表或外层事务，
只提议用 settings 的 assistant-operation-c12:sha256([actor_id,request_key]) 保存票据/回执。
Guard.check 在原业务写事务前复核；Guard.finish 与原业务副作用同连接同事务提交/回滚。
该命名空间、公共挂点、字段与 UI 消费仍需 A00 核准后由唯一集成人 CAS，当前没有核准收据。
架构契约/迁移/UML 仅交 staged 精确 patch；权威源和正式图册未修改/未重绘。

## 实际实现与调用

新增 assistant_execution.py：Action(normalize/snapshot/apply/readback)、Execution、Guard。
服务器登记写动作均为 review；模型 execution/confidence/approved/资料引用不能授予权限。
票据绑定 actor/revision、原 session digest、动作、规范参数、原目标版本、请求键和300秒期限；
会话退出/账号禁用/原票据取消/目标变更拒绝执行。参数/结果分别64KiB，不保存密码、cookie、
Trace 或秘密。正常查询不变成执行工具；不创建第二业务任务或角色系统。

原业务事务内原子保存回执；同键同内容回读原结果，异内容409。已提交回执仍可读当前业务状态，
receipt.status=accepted 绝不等同 analysis completed、任务已停止或文件已清理。
登录会话绑定已实现；跨页面 conversation 取消由 UI generation/选中会话复核和显式 cancel API 承接，
尚无 C13 持久步骤/刷新恢复界面，不能声称全部会话取消语义已闭合。

实际已登记11个业务动作：create_project/import_directory/import_links/submit_analysis/
cancel/resume/rerun/stop_job/disable_account/update_conversation/delete_conversation。
Auth.create_project/disable_user、Conversations.update/delete 原服务增加可选原事务 guard。
app 的 dataset_business/links_business/submit_business/control_business/stop_business 为原按钮
与新助手共同消费的同一实现；不是用 Request/HTTP/SQL 代理调用原路由。

assistant_plan → 原 plan/validate_plan/validate_parameters grounding → bind_execution_plan →
Execution.prepare → UI review/confirmation → 原 business/Auth/Conversations → 原事务 receipt →
Execution.read → 原 jobs/datasets/conversation/account 状态。call-sites.json 固定真实函数/行号/文件SHA。
本机 TestClient 实际跑过内建“创建项目”计划到状态读回，以及丢帧/启动/Fence三类真实准入/原任务意图；
任务止于 queued/attempt0，未运行分析。

HTTP 仍是 /api/workbench/v1；新增固定 operations/prepare/review/execute/read/cancel。
内部组合版本 assistant-execution-c12/1，计划 assistant-operation-plan/1、回执 assistant-operation-receipt/1。
当前实际字段为 action/parameters/target_refs/request_key/policy/state/expires_at、receipt.result，
不假称 C10 的 action_id/business_refs/finite steps 已被 C13/P01 消费或批准；跨模块兼容需 A00 定稿。
schema 的最终字段对齐未完成，不应直接将本候选视为生产 schema/1 契约已冻结。

P01 精确 UI patch：只有确认点击才取得 challenge，challenge 不进入历史或模型；参数展示取原 proposal；
取消按钮调用服务端取消。缺服务器绑定票据的助手写草案阻止自动副作用并提示原业务表单。
这是有意的授权行为变化，尚未覆盖全部业务 UI；原普通按钮继续共享业务函数，但所有旧按钮尚未改为票据工作流。
密码、建号/重置密码、文件选择只交原安全表单，模型不接收这些秘密。

## 实际作者检查与失败保留

- checks-1.log：pytest mode700 临时目录出现 WinError5，30项 setup 错误并在清理阶段失败；无有效通过结果。
  未修 ACL，改用 C12 内普通独占工作区。
- checks-2.log/XML：30项 setup 错误，作者夹具将 native_unit 写成错误模块路径；修为真实 perfsage.native_unit。
- checks-3.log：无完成结果，长时间无可见进度后由作者中止；不计通过。
- diagnose.py：独占工作区最小真实 Store/Auth/TestClient prepare 返回200；不计算 Trace。
- checks-4.xml/log：**38 passed / 0 failed / 0 errors / 0 skipped**，pytest报告377.59秒。
  覆盖规范参数、改参/换目标、同键异动作/异内容、断线新Execution读回、同键并发、票据取消/过期/
  退出/禁用/换登录会话、job attempt/status/control_revision/cancel变化、提交前后竞态、无效CSRF/Origin、
  模型伪批准、未登记动作、跨owner会话拒绝、同事务回执失败回滚、原任务意图、带原因停止、根禁用、
  profile变化、链接仅登记、三类分析仅准入，以及原按钮兼容。硬禁止 native_unit._invoke；引擎 revision/
  静态资源仅为无原生探测的测试桩，未代替业务/Auth/SQL事务。
- ui-checks.log：node --test 的子进程 spawn 被环境 EPERM 拒绝；没有冒充通过。
  ui-checks-2.log：同一测试文件由 Node 单进程运行，**4 passed / 0 failed / 0 skipped**。
  覆盖点击前无challenge、原参数/键消费、取消不执行、换会话拒绝、无票据模型写动作不执行。
  是脚本合同测试，不是浏览器端到端通过。
- static-checks.json/log：逐文件旧SHA匹配、候选SHA匹配、unified patch git apply --check、
  Python3.8语法/内存编译、JavaScript syntax及 UML 类型/边引用检查；未运行 UML 渲染/原生构建。
  第一轮只有新增测试末尾空白行被 whitespace=error-all 拒绝，原静态JSON/log保留为attempt1；
  仅删除EOF多余空白后复查，whitespace-fix.json证明测试AST完全相同，不重复计数或重跑业务检查。
- local-cost.json：10,000条无关settings下20次真实API读回，1.874697秒，
  EXPLAIN 使用 settings 主键 SEARCH。无Trace读取/原生计算；不是8小时时限、4000份吞吐/USS或收益证明。

新模块、源镜像、测试、patch、前像和日志均由 delivery.json.files 固定SHA。
原源码未应用 patch，正式部署/原生/产品/独立验收均未执行。作者检查不代替 A00/A16 复审。

## 未完成与交领航的具体事项

1. A00 核准具体 settings/Guard/字段与 schema 兼容；正式共享契约、UML 和唯一 CAS。不能直接覆盖 staged 整文件。
2. import_version 的名称/组/原目录快照选择、source_comparison 多步准备，以及 archive/load-results、
   delete_job/delete_dataset/release_version 的原多事务/异步接缝没有接入新原子票据；不以包装路由假装完成。
   ResultArchives 现有事务到 pool.submit 间窗口及删除 tombstone/清理的意图/回执语义需原 owner 与领航定稿。
3. 原会话助手别名 new/archive/rename 等和全部旧按钮票据消费未完成；已注册 update/delete API 子集与
   原 C10 完整能力覆盖不是同一完成范围。安全表单真实浏览器承接尚待 P01 验证。
4. C13 持久有限步骤、刷新恢复 UI、全部业务 UI 和稳定原生候选提交到正式发布链尚未验收；
   准备命令/正反例在 delivery.validation_plan，prepared_not_run 不算通过。R14/interaction仍不接。
5. 新操作元数据保留/容量策略、参数+目标引用合计上限、长字符串规范化与域校验的完整prepare前置，
   以及已完成任务的 history/artifact 更细结果修订绑定，需 A00 在批准完整C12前一并审查；
   本实现只已强制参数/结果各64KiB、job运行/控制修订及原业务执行前校验。

**因此本次是可运行且已检查的部分暂存候选，不是整个 C12 完成。** 完成封版后停写；
writer-status.json 最后绑定本 handoff 与 delivery 的最终SHA。仅等待领航核准/复审或明确返工，
不自行接C11/C13、不自动集成/部署/重启/替换DLL、不修改原台账。
