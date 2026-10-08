# W00 实现契约与所有权

**当前访问模型已按用户后续要求改为全部登录用户共享。** 本文下方的成员隔离和管理员权限描述是早期实施记录；当前合同以 [共享访问](workbench-shared-access.md) 为准。数据库旧角色保留为历史，不参与限制。

本次按 W00—W06 实现本机工作台；W07 仅配置模板与工具，不开放网络。新模块集中在 perfsage/workbench，不读取开发者配置或真实 Trace。

公共前缀 `/api/workbench/v1`。公开用户 ID、项目 ID、数据修订 ID、任务 ID 使用独立随机身份；engine_request_id 在 HTTP 接受事务中固定，engine_run_id 只从 task facade 获取；owner 仍为引擎租约身份。浏览器只发送登记 ID、相对路径、分析选择，不接收内部路径/owner/原始配置。

service.sqlite schema=1 由 storage.Store.initialize 独占装配，在同一事务创建服务表及 user_version；新版本失败不覆盖旧库。不直接修改引擎表。操作通过 Store.db(write=True) 原子提交，读取投影不轮询引擎。所有模块使用 storage 中表名/字段。成员修改带 revision；jobs.cancel_requested 为持久意图，不能被状态投影清除。

模块接口：auth.Auth(store, on_revoke=None) 提供 create_user(username,password,admin=False,must_change=False)、login(username,password,rate_key)、authenticate(token)、logout(token)、authorize(user,project_id,capability)、create_project(user,name,admin_user_id)、set_member(user,project_id,user_id,role,raw_read,revision)、disable_user(user,user_id)、reset_password；返回 user 字典不得含密码。登录返回 token/csrf/user，Cookie 由 HTTP 组合。权限错误使用 contracts.WorkbenchError。撤权先与服务任务取消意图同事务保存，再窄通知调度器。

inputs 提供安全 resolve_relative(root,relative)、stream upload 的落盘/完成登记，及 prepare_dataset(store,dataset_id,cancelled) 后台准备器，返回小型 immutable manifest；manifest.entries 的字段为 asset_id/path/name/sha256/size/side/kind/root_id/relative_path。上传暂存由 HTTP 流式写入，完成才能成为 dataset 记录；准备器再次校验授权路径和内容，窗口使用登记资产 ID，Excel 解码复用既有 window_inputs，不下载 URL。

scheduler.Scheduler(store,limits=None) 的 start/tick/stop/notify_revocation 控制唯一派发器；worker 根据 job.kind='prepare'/'analysis' 执行，准备走 inputs，分析只走 vnext.tasks。HTTP 先保存 jobs 和 frozen request 返回202。任务分析请求含 dataset_ids/profile_id/profile_revision/kind/mode/windows/history_ids；配置完整修订冻结进 request.configuration，绝不读取私有默认。请求幂等键三元组 project_id/creator/request_key，同键不同摘要409。已完成清单在 submit 前保存，恢复按 engine_request_id 查公开任务映射。迟到 run 依持久 cancel 意图补取消。engine 请求 lookup 为 D02 必要窄扩展。

W00 负责 storage/contracts/app/cli/artifacts/静态资产/打包及集成验收；W01 仅 auth.py 与认证测试；W02 仅 inputs.py 与输入测试；W03 仅 scheduler.py/worker.py/processes.py 及调度测试，另串行完成 task facade lookup 扩展。各文件不交叉写入，共享报告文件只由集成环节串行接线。

错误体 error_code/message/retryable/request_id；401未登录，404越权或资源不存在，409修订/幂等冲突，422语义错误，429限速，507容量不足。report.read 不赋予 raw_trace.read；平台管理员无隐含项目读权。报告在线响应 CSP sandbox allow-scripts、禁止共享缓存，下载附件；宿主桥只接受登记 evidence ID 与每次装载随机标识。

独立合成验收：两个用户项目；不同内容 Trace/普通、Fence、startup；目录1000文件仅测接入，独立 Trace规模测吞吐；取消/交接崩溃/迟到映射/撤权/备份恢复/安装包分别验证，不以 fixture 或请求成功代替执行。所有产物位于 ignored outputs/workbench-*。先记可用环境与失败，再记录执行结果，不更新冻结分析基线。

## 最终接线与运行边界

分析引擎的受管工作区使用 `service_root/e/<project_id 的 SHA-256 前16位>`，内部 run 目录仍由 task facade 管理；这是避免 Windows 长路径的存储映射，不是公开项目身份。服务库不直接写引擎状态。facade 仅增加公开 `lookup(request_id)` 和 `lease_active(run_id)` 能力；独立工作台目录不参与分析源码修订摘要，既有分析模块的真正变更仍会使旧冻结任务拒绝恢复。

产物发布调用 `publish_job(store, job, ..., attempt=attempt)`，在同一事务核对当前尝试、running 状态、引擎完成状态、取消意图和执行主体权限。恢复主体保存在 `projection.resume_actor`，撤权检查使用当前执行主体。引擎完成但输入准备存在错误时，服务投影保留 `partial` 与错误数量，不把未处理输入记为成功。

在线报告使用既有渲染器；访问投影删除本机路径导航和原始 evidence_refs，下载 JSON 同样做权限投影。原始分析文件及统计不变。HTML 下载保持原文件字节；在线 HTML 的 CSP 与 iframe 均为 `sandbox allow-scripts`，不授予同源权限。证据桥仅接受本次 load_id 与已登记 evidence_id；缺范围或查看器时返回明确降级状态，不能推定定位成功。原始资产下载还需 `raw_trace.read`，下载前再次核对冻结清单和内容摘要。

新增运维 CLI：`init` 交互初始化、`reset-admin` 停服后交互恢复、`add-root` 显式审批本机来源、`add-profile` 登记完整配置的新修订、`doctor`、`backup/restore`。浏览器不传入磁盘路径或完整可执行配置；历史只允许显式选择本项目已完成任务 ID。`serve --deployment` 读取运维专属 `workbench-deployment/1` 白名单配置，仍只绑定 `127.0.0.1`。

验收和复现入口见 [工作台使用与验收记录](workbench-acceptance.md)。

名称字段（name/title/resolved_title及 *_name/*_names）按分析值保留，即使看起来像绝对路径也不截短；文件导航字段另行清除。在线报告仍由既有渲染器把名称作为文本转义，不为名称创建文件访问能力。

任务平台复查补充：准备中也可提交 cancel/管理员 stop，cancel_requested 表示持久意图，确认进程退出后才成为 cancelled。详情 GET 增加 attempts（最新20条，仅number/phase/status/started/finished/reason）和 attempts_truncated；旧客户端可忽略新增字段。前端详情与附件随轮询更新，并提供 rerun 新任务动作；恢复沿用原运行，重跑另建身份。详细边界见 [平台查缺补漏](workbench-platform-gap-audit.md)。
