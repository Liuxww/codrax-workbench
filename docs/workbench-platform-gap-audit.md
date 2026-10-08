# 工作台任务平台查缺补漏

后续用户明确去掉权限系统、保留登录；本文原“项目权限/原始Trace另授权”已由 [当前共享访问合同](workbench-shared-access.md) 替代，其他功能缺口仍按本页记录。

2026-10-06。审查范围：当前工作台提交、任务进度、取消、恢复、重跑、在线报告和附件下载。代码审查与合成测试不代表真实团队部署验收。本次没有改分析规则、冻结输出、缓存身份或历史选择规则，也没有向正式用户项目写测试数据。

对照采用 [GitLab Jobs API](https://docs.gitlab.com/api/jobs/)、[GitLab 任务产物](https://docs.gitlab.com/ci/jobs/job_artifacts/) 和 [Kubernetes Job 生命周期](https://kubernetes.io/docs/concepts/workloads/controllers/job/) 的公开合同：操作由状态和权限决定；停止意图与进程真正退出分开；重试具有可追踪身份；产物访问受权限控制。PerfSage 的恢复还须遵守自己的原 run/request/冻结配置/累计预算合同，不能直接套用 CI 的新执行重试语义。

## 核心功能现状

|功能|实现与验收边界|
|---|---|
|提交|HTTP 202 后后台准备和分析；冻结输入/配置，服务持久保存请求；同请求键不同内容 409；UI 禁止并发点击，相同表单在当前会话中重复提交沿用原键。跨整页重载的提交键未持久化，响应不明时先查看任务中心，不盲目重提交。|
|进度|分页轮询任务和数据集；本次补上已打开详情的轮询，包括报告发布；显示阶段、本次耗时、采样内存和最新 20 次执行尝试。暂无可靠逐阶段总工作量、百分比、ETA，不伪造。服务执行结束不等于调查覆盖充分。|
|终止|排队、准备、执行均可提交持久取消意图；后台协作取消，超宽限时终止受管进程树；迟到发布受当前尝试/取消/授权校验限制。本次修复 preparing 不能取消/管理员停止的缺陷，并隐藏已经请求停止的重复取消操作。|
|恢复|失败、取消、失联须用户明确恢复；保留原运行/请求/配置/预算，输入变化或协议不兼容可拒绝；原租约存活期间继续等待，不宣称即时恢复。三类真实早期 worker 崩溃与运行中取消恢复已有合成验收；深度取证中间检查点与迁移后续跑待验。|
|重跑|后端已有 rerun，本次接入“重新分析（新任务）”按钮；保留原任务和报告，新服务任务/引擎请求身份；重复点击/响应丢失重试沿用新任务请求键。下一次独立重跑从新任务发起。|
|报告|按发布状态与读权限列举附件，HTML 在线使用沙箱，JSON 下载做路径访问投影；保留原首因名称、顺序、数值。部分完成与预算缺口仍在结果内；取消/失败可能没有报告，证据不足的已完成分析可以发布缺口报告。|
|运维|唯一派发器、公平排队、进程树/资源上限、会话和成员撤权、审计、停服备份与新工作区恢复已有实现。平台运维停止不授予项目报告读权。|

## 本次修复及验证

1. preparing 状态曾不在普通 cancel 和管理员 stop 允许范围，数据准备进行中无法从平台终止。补齐 accepted/queued/ready/preparing/running；管理员活动列表同时包含 stopping。收到取消意图仍保留当前状态，直到后台确认退出，不直接设 cancelled。
2. 详情曾只在点击时获取，列表变更却不更新已打开详情/附件。详情跟随轮询；请求加项目世代、选中任务和详情修订校验，旧响应不能覆盖新选择。详情与附件获取后一起更新。
3. 后端 rerun 未在 UI 提供；补按钮并明确新任务语义。相同表单成功后也保留请求键，避免误双提交；登出或切换项目清除内存请求身份。
4. 增加有界 attempts 只读投影，字段限定 number/phase/status/started/finished/reason，不公开 PID/进程身份/命令/日志路径。只显示最新 20 次并声明截断。
5. 状态详情明确停止尚未确认、部分输入未完成、completed 不代表覆盖充分；资源值是本次尝试的采样，不能当整项调查进度。

HTTP 测试覆盖五种可取消状态、取消意图持久且不能提前 resume、preparing 管理员停止、22 次尝试的截断与身份隐藏，以及 completed/partial/failed/cancelled/recovery_required 五种状态重跑：旧记录不变，新运行请求身份、冻结请求保留、重复请求返回同一新任务。真实 app.js 在 Node 中执行 DOM/网络替身测试，覆盖详情轮询到报告发布、下载链接、停止反馈、乱序响应、重跑丢失响应/双击以及成功后同表单幂等；这是 UI 行为测试，不替代真实浏览器布局和文件上传验收。

实测：全工作台 **136 passed/1 skipped，123.11秒**（唯一skip仍为symlink权限）；随后增加五种重跑终态测试，针对性源码 **26 passed，33.85秒**，隔离安装包 **26 passed，36.42秒**。没有再次重跑整仓或规模测试，也没有改写旧失败记录。安装包 SHA-256：`D627773187DBF4C5D949E0285B83E12E4BC82EC1E26CD96FBB2E1248A95AFF2D`。

复验命令（同现有隔离venv依赖，Node仅测试时需要）：

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q tests/test_workbench_app.py tests/test_workbench_web.py --tb=short
node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js
# 安装到独立目录，不替换正在运行的用户环境；重做时使用新的target目录。
.\outputs\workbench-local\venv\Scripts\python.exe -m pip install --no-deps --target outputs/workbench-platform-package-new outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl
$env:PYTHONPATH = 'F:\Pythonproject\PerfSage\outputs\workbench-platform-package-new'
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q -o pythonpath= tests/test_workbench_app.py tests/test_workbench_web.py --tb=short
Remove-Item Env:PYTHONPATH
```

## 与成熟平台仍有差距

|优先级|尚缺能力|后续需要的合同或验收|
|---|---|---|
|P1|浏览器上传暂停/中断/分片续传与字节进度|目前按完成文件数计进度，单文件失败重传；需要独立上传身份、分片摘要和幂等完成，不能和分析 checkpoint 混为一谈。|
|P1|跨页面重载的提交响应不明恢复|目前请求键仅驻留内存；需要账号/项目隔离、最小请求身份持久化与服务查询对账，不保存私人 Trace/配置或凭证到浏览器。|
|P1|可下载的脱敏任务诊断、完整操作时间线|目前服务日志仅运维本机，UI 是有界执行尝试；需要逐字段脱敏、权限、分页和保留策略，不能直接把进程日志暴露给项目成员。|
|P1|产物整包、离线自包含检查、下载中断续传|当前逐附件下载；HTML 离线依赖须按报告类型核验，不能假定下载 HTML 即完整离线报告。大附件需验证 Range/中断与校验语义；JSON 权限投影摘要不等于原文件摘要。|
|P1|产物保留、归档/清理、容量预警|当前容量限制和备份已有，未提供团队级 TTL/归档恢复/受控清理；不能未经用户授权自动删除历史或冻结证据。|
|P1|真实恢复/发布验收|深度检查点崩溃、真实 Trace/模型/工具/查看器、现代运行时、代理 TLS、多机客户端仍待验，既有全仓和原生失败没有消失。|
|P2|服务端搜索/筛选、任务名称/标签、队列位置/等待原因|目前分页身份列表；需要稳定过滤合同，不能把局部加载的列表误说成全量搜索。公平队列暂不能给固定排队序号或 ETA。|
|P2|完成通知、批量操作、团队仪表盘|目前轮询与单任务操作；需要明确通知渠道授权、批量结果和逐项权限/幂等，不主动发送外部消息。|

本次构建新 wheel，但不热替换正在运行的正式服务及其 worker。安装新版本前先等待任务结束并停服，更新后原命令启动、刷新页面；不需要重新初始化账号。测试产物见 `outputs/workbench-local/workbench-platform-audit.xml`、`workbench-platform-installed.xml`；旧验收记录分别保留，不能把旧测量算成本次重测。
