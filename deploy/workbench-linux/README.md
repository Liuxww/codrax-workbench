# codrax workbench 的 systemd 与 Nginx 部署

Linux、Python3.10+，由 root 安装和更新，服务本身由专用系统账号 `perfsage`运行。
已删除 console.py、独立前后台运行器、普通账号 start_user.py、对应部署测试；不要再运行这些入口。
不改变分析功能、原账号、任务数据或私人工具配置。

## 当前架构

浏览器 → Nginx外部HTTP端口（默认80） → 127.0.0.1:8765 → Python控制台及分析调度。
systemd负责后台进程、异常重启、开机启动；关闭终端和SSH不影响服务。
项目内 runtime 保留环境、账号、数据、配置、日志、备份；/etc 只登记指向项目配置的服务/代理链接。
系统服务登记不能省略，但不在 /etc 创建应用runtime。项目根目录不要移动。

## 多盘存储配置

`deployment-assistant.example.json` 提供完整 `storage` 示例。先确认挂载和服务账号读写权限，
再将其中的 `storage` 对象加入实际 `runtime/config/deployment.json` 顶层，保留已有配置。
首次安装生成的配置仍使用现有目录布局；多盘配置由运维按实际挂载显式启用。

| 配置 | 示例位置 | 内容 |
|---|---|---|
| 现有 `--workspace` | 项目 `runtime/data`，建议项目位于 `/home` 所在盘 | 服务 DB、任务租约、服务日志及项目控制元数据 |
| `storage.traces` | `/data/codrax/traces` | 版本任务下载的 Trace 临时缓存 |
| `storage.shared_traces` | `/data/codrax/shared-traces` | 执行期间 `case-inputs` 内的 Trace 工作副本，例如从 CIFS 复制的副本 |
| `storage.checkpoints` | `/data_ext/codrax/checkpoints` | native unit checkpoint、planning results |
| `storage.results` | `/data_ext2/codrax/results` | completed-frames、最终 JSON/报告、执行目录、stage catalog/events 及 Workbench 报告发布快照 |

示例每文件系统设备限制 1 个结果 writer，内存队列最多 32 个 unit、2 GiB 对象估算，
不新增 spool。代理 spool 由代理单独配置，`storage` 不改变 `--workspace` 或自动迁移旧数据。
启用前停止派发并等待现有 worker 退出，更新代码和配置后按现有方式重启。
路径及 writer 配额首次保存后被冻结，后续变更须停机显式迁移；备份须同时覆盖控制目录和各数据根。
现有部署可以首次添加 `storage.shared_traces`，由服务账号在已挂载的数据盘创建每任务子目录。
新任务从该盘读写工作副本，容量也按该盘计算。运行过的任务按其已冻结路径恢复。
追踪副本与结果目录应在独立设备上，避免两者争用同一设备的 I/O。
`queue_units`/`queue_bytes` 可调整，仅影响之后冻结的新任务，不改正在运行或恢复中的任务。

设置 `storage.results` 后，新发布的 Workbench 快照写入该盘的
`<项目执行命名空间>/summary-reports/<任务 ID>/`，已有报告继续使用数据库登记的路径。
服务在任务空闲时回收新旧位置中已被替换且无活动读取的快照。部署时保留原控制目录和结果盘，
已有的报告登记无需迁移。回退上一版时继续挂载同一结果盘，使已登记的新路径仍可读取。

任务完成或部分完成时，若发布快照中的 HTML、`analysis.json` 与引擎文件内容一致，
同一文件系统内优先使用硬链接。两个路径共享文件数据，更新时须用临时文件原子替换，避免原地改写。
发布时重绘且内容不同的 HTML、运行中的预览仍独立保存。跨盘或无法创建硬链接时保留独立文件。
发布日志的 `linked_report_bytes` 记录本次共享的 HTML 和分析文件字节数。已有快照不自动转换。

`limits.unit_prepare_workers` 独立控制 unit 输入准备，默认 16，可设 8/16 做整批对照，范围 1～64。
它不同于任务准备的 `prepare_workers`、source 下载的 `download_workers` 和计算的 `workers`。
服务派发时按任务获配宽度封顶，避免多任务时准备线程脱离任务额度无限叠加；准备线程不占计算槽。
仅合并示例中的新字段，保留现有计算、下载及 writer 配额。准备不占计算槽，但仍受原始输入字节预算约束。
完成队列未显式设置 unit 数时，默认覆盖一波输入准备；字节上限默认仍为 256 MiB，示例的 2 GiB 须按可用内存显式启用。
队列满时仍背压；不提前删除原始输入或归还尚在使用的字节额度，不新增 spool。
`source_prepare_steps` 每个 unit 输出一次分步耗时：获取、staging、校验、容器解码、写出、转换及官方导出。
`validation_s` 包含在 `staging_s` 内，不能重复相加；这些是墙钟耗时，不是 CPU 占比。

## 首次新部署

在完整源码项目根目录，由root执行（替换实际IP）：

```bash
python3 start.py --server-ip 192.168.1.100
```

非私网公司IPv4加 `--allow-company-ip`。默认外部端口80，也可 `--public-port 8080`。
外部端口不能用8765，它是内部后端端口；浏览器访问 `http://服务器IP` 或 `http://服务器IP:8080`。
需要系统已有 nginx、systemctl、sudo、python3/venv、支持 C++17 的 g++ 或 clang++ 及安装脚本提示的基础工具；脚本不自动开放防火墙。
Ubuntu/Debian 可先安装：`sudo apt install python3 python3-venv nginx sudo build-essential`。
首次自动安装第三方依赖，以增量构建编译 C++ 内核、运行原生 smoke 测试，并分别以构建用户和
服务账号 `perfsage`检查动态库加载，通过后才启动服务、核验 Nginx 配置与后端 HTTP 健康。
无需运行 init，也不再提示输入账号或密码；打开网页直接使用默认账号 `guest`、密码 `guest123`，
或在页面自行注册。默认身份在首次正确登录时创建；已有同名账号的密码和停用状态不被覆盖。
构建记录保留在 `runtime/build/deployments/<本次部署>/build.log`，对象缓存复用
`runtime/build/native-cache`，通过验证后发布至 `build/libperfsage_vnext.so`。
编译、smoke 或加载失败不启动服务；保留数据、旧库和日志，修复原因后可重新执行同一命令。
已有完整部署重复 start 不重新安装或编译；若首次部署未完成或原生库缺失，会继续构建验证。
启动或健康检查失败会停止后端，不将失败部署报告为成功。源码升级仍使用 update.py。
本命令完成控制台和原生内核部署；外部 Codrax、版本数据工具及凭据仍按既有配置接入，
不会下载工具、复制私人配置或承诺仅凭 HTTP 健康检查即可完成实际 Trace 分析。
离线环境加 `--wheelhouse /path/to/wheels`。直接运行 workbench 源码，部署时无需构建或安装 wheel。

## 安装 deployment.json 中配置的 MCP（stdio）

先在服务器的 deployment.json 配置所需 MCP，再在服务器项目根目录执行：

```bash
sudo python3 deploy/workbench-linux/install_mcp.py

# 全部配置的 stdio MCP 验证通过后重启；先等待当前分析任务结束
sudo python3 deploy/workbench-linux/install_mcp.py --restart
```

脚本从 systemd 当前 ExecStart 的 `--deployment` 读取配置，服务名默认 `perfsage.service`。
可用 `--service 实际服务名.service` 或 `--deployment /实际路径/deployment.json` 指定。
不固定任何 MCP 包名、服务名称或工具白名单，不新增或改写 MCP 配置，不启用原先关闭的助手。
原配置中的 command、args、cwd、env、allowed_tools 和凭据原样保留，配置文件字节不变。
旧脚本的 `--apply`、`--docs` 已移除，防止继续按固定 Filesystem 配置安装。

需要 Linux、Python 3.10+、systemd-run、tar/xz，以及对应包源网络。
当前不再安装或调用 bubblewrap；MCP 直接使用服务账号的宿主文件权限，不提供 OS 文件隔离。
平台助手和追问暂时关闭知识检索及文档自动注入，报告查询与已配置 MCP 保留。
脚本使用临时 systemd 服务复用当前服务的 User/Group、WorkingDirectory、UMask、
Environment 和 EnvironmentFile，使用实际服务 Python（含固定发布代次）与已有
`agent_mcp.tools_for_turn` 完成初始化和工具白名单验证。配置的 env 占位符在该环境展开；
不打印命令参数或凭据。临时服务设置 RuntimeMaxSec 和 control-group 清理边界。

- `npx` / `npm exec`：按原 args 下载并运行配置的 npm 包。缺少启动器时，将独立
  Node.js 24（校验 SHA256，支持 x86_64/ARM64）安装到 `runtime/tools/mcp/node`，
  在现有服务 PATH 使用的 `runtime/tools` 创建 node/npm/npx 链接。
- `uvx` / `uv tool run`（或 uv run）：按原 args 由 uv 准备配置的包/项目。
  缺少启动器时，在 `runtime/tools/mcp/uv-venv` 隔离安装 uv 并链接到 `runtime/tools`。
- 已存在的可执行文件直接使用原命令验证。任意自定义程序、Python 模块、Node 脚本
  缺失时，配置若没有包来源就无法自动下载；脚本明确报出对应 MCP 的缺失程序或初始化错误，
  不将可执行文件名猜成 PyPI/npm 包名。已识别启动器使用绝对路径且缺失时，在配置指定
  的原路径创建指向独立运行时的链接；已有文件或不同链接不覆盖，配置路径不重写。

MCP 包获取和运行均在服务账户下，由 npx/uv 自身管理缓存，通常位于该服务 HOME；
已有 command/env 指定的包版本、包源与缓存设置继续生效。npx 首次安装时仅在探针
内存副本中补充默认 npm_config_yes=true，避免交互确认，不写入配置。
首次包下载与初始化每个 MCP 默认最多 600 秒，可用 `--install-timeout 秒数` 调整；
应用正常对话的 timeout/timeouts 不改变。任一 MCP 失败或安装期间配置发生变化时不重启。
此脚本不修改配置、不替换已有系统 Node/Python，也不修改固定发布代次；不需要配置回退，默认不重启。
无需另建 MCP 常驻服务，codrax 每轮通过 stdio 启动并清理它。

完成后在网页重试追问，以验证完整模型调用链。此部署的应用标准输出和错误输出
均在 `runtime/logs/service.log`，不只在 journal；实时排查用：

```bash
tail -f runtime/logs/service.log
```

## 服务器本地源码闲时自动更新

此功能默认关闭。适用于 Linux 上已有的 systemd 固定代次部署。管理员把新源码或解压后的
发布包放到原项目目录，保留整个 `runtime/`。无需 Git。定时任务以 root 身份执行项目中的
更新代码，请仅在受信任的管理员可写入源码和部署脚本的目录启用。依赖仍使用现有 pip 配置，
离线环境请配置下文的 wheelhouse。

GitHub 的 Download ZIP 和 `git archive --format=zip -o ../workbench.zip HEAD` 导出的源码
在 `src/perfsage/workbench/ui_assets.py` 中带有提交标记。覆盖解压时优先使用包内标记，
不依赖服务器上的 Git 或旧目录的 `.git`。侧栏显示源提交号和本次构建的 UTC 日期，
无法识别解压后手动修改的文件。旧源码包如果没有提交标记或发布回执，仍会显示“Git 未知”。

更新前可在项目根目录只读核对源码的提交号。更新成功后，侧栏应显示该提交号的前 8 位。
若仍显示旧版本，请用 `python3 update.py --auto-logs` 检查新版本是否已通过验收并切换。

```bash
python3 -c 'import pathlib,runpy; print(runpy.run_path("src/perfsage/workbench/ui_assets.py")["workbench_version"](pathlib.Path.cwd(), building=True)["workbench_revision"])'
```

首次启用请确认没有运行或排队任务，在项目根目录执行

```bash
sudo python3 update.py --enable-auto
```

该命令立即执行一次完整更新，跳过工作区 ZIP，切换时服务短暂不可用。停服前验证候选版本和
自动更新服务和定时器。新版服务通过健康检查并确认支持闲时更新后，脚本安装本项目的自动更新服务和定时器模板、
设置开机自启并检查状态。看到“闲时自动更新已启用”即完成。重复执行会再次完整更新。
如果更新成功但定时器启用失败，命令返回非零并打印日志路径，已通过健康检查的服务继续运行。

定时检查使用执行 `--enable-auto` 时的 Python 解释器绝对路径，保留虚拟环境入口。
请选择长期可用、仅受信任管理员可修改的 Python 3.10+。例如，系统默认 Python 较旧时，
可执行 `sudo /opt/python3.11/bin/python3.11 update.py --enable-auto`，请替换为实际路径。
查状态和日志时也要手动指定合适的 Python。原先已启用的定时任务需用新版部署文件重新执行
`--enable-auto` 才会切换解释器。以后更换或回退解释器也使用同一命令。

离线环境可改用以下命令，将路径替换为服务器上已备齐依赖的目录

```bash
sudo python3 update.py --enable-auto --wheelhouse /srv/workbench-wheels
```

脚本将绝对路径保存到 `runtime/config/auto-update-wheelhouse`，后续检查沿用。
再次执行 `--enable-auto` 时省略 `--wheelhouse` 会恢复默认 pip 配置。

在项目根目录管理自动更新。以下命令各自独立，不会触发部署。

```bash
# 查看开机自启、定时器运行状态、上次和下次触发时间，以及本轮是否仍在执行
sudo python3 update.py --auto-status

# 查看当前项目自动更新的最近 60 条日志
sudo python3 update.py --auto-logs

# 从最近 100 条开始实时查看，按 Ctrl+C 退出
sudo python3 update.py --auto-logs --lines 100 --follow

# 关闭后续自动检查并取消开机自启，保留已运行的服务与本轮更新
sudo python3 update.py --disable-auto
```

状态中的 `enabled` 表示已设置开机自启，`active (waiting)` 表示正在等待下次触发。
`--auto-logs` 读取该项目自动更新服务的 systemd 日志，已关闭定时器时也可查阅。
手动执行更新的详细记录见本次构建目录下的 `update.log`。

启用约 1 分钟后首次检查，此后每次检查结束约 5 分钟再查。可用
`sudo python3 update.py --auto` 立即执行一轮相同检查。检查和手动更新共用部署锁。

- 从本机 `/health` 读取实际提供服务的 `runtime_release`，包含热更新后的 Web 代次。
  对比发布快照所含源码、原生源码、模板、静态资源、部署脚本、项目元数据和随包文档的
  文件名与内容。缓存、旧构建产物、清单中已退役的文件和私人配置变化不会单独触发部署。
- 有已接收、排队（含预约）、待执行、准备中、运行中、停止中任务，或待转任务的分析请求、
  结果归档与恢复、总结回放时暂缓。连续两次空闲检查发现相同差异后，执行完整更新，
  跳过工作区 ZIP。候选依赖、原生编译和发布验收期间仍可接收任务。
- 停服前重新核对源码和任务。仍有写请求（含流式响应）或新任务时让本轮更新退出。
  切换期间新写请求会收到可重试的 HTTP 503，重启时服务短暂不可用。健康检查通过后才记为成功。
- 构建或验收失败保留运行服务。相同运行代次和源码组合发生更新错误后暂停重复构建，
  查阅日志和 `runtime/build/auto-update.json` 中记录的目录。修复源码后自动重新观察，
  若只修复环境，可手动执行 `sudo python3 update.py --full --no-backup`。
  停服后的失败遵循下文完整更新的回退约定。保留配置与原 unit，未备份工作区数据。

暂停或回退前执行 `sudo python3 update.py --disable-auto`。如果提示本轮仍在执行，
用 `sudo python3 update.py --auto-status` 确认本轮结束后再替换源码。
回退时恢复上一版配套源码并手动完整更新。仅恢复已安装的定时器、不重新部署时可执行

```bash
sudo systemctl enable --now "$(systemd-escape --path --template=perfsage-update@.timer "$(pwd -P)")"
```

## 已有 systemd 部署更新

codrax agent 接线后的候选验收使用私有的 CLI 协议替身，验证三档分流、启动及版本/Fence
总结，并核对实际原生分析和在线报告；不调用生产模型或改写 deployment 配置。
失败详情包含场景名称和 worker 原始异常，保存在本次更新的 acceptance.json 中。
探针会核对规划、复核、操作小结和版本总结。双侧帧数持平的合成样本没有选中深入调查的操作，
单版本两条合成用例没有真实的瓶颈确认和系统资源样本。这四个场景允许工作台标记为部分完成，
须同时满足引擎完成、输入无错、规划成功、最终复核缺口与样本精确对应。其他失败仍阻止切换。

保留整个 runtime、内部脚本及私人配置，覆盖替换源码后，默认只尝试热更新。
健康检查通过并完成切换后，终端打印“热更新成功”。无法切换时打印“无法热更新”和原因，
返回非零退出码，不自动停服。当前版本不支持、配置或共享源码不兼容时，在安装依赖和编译前退出。
热更新保留调度器，不生成工作区数据 ZIP。需要完整更新时，先等待任务结束。

源码预检一次列出与固定调度器不兼容的全部文件。热更新用固定版本的基础 Python 创建
独立环境，以其 `requirements.lock` 约束安装，仍执行 `pip check`、依赖锁对比和封存校验。
使用离线包目录时，需备齐锁定版本。依赖升级留给显式完整更新。

部分帧分析、操作小结、版本预分析和报告读取改动需要跨版本验收。允许参加该验收的
文件在 `online_update.py` 中列出，包含新引入的 `operation_forecast.py`。版本下载模块
仅允许工作进程的采集类和配套装饰器导入变化，调度器判定版本归属的代码必须保持一致。
候选服务先完成全部合成场景，并从单、双版本报告读回操作小结。随后使用固定版本的
解释器、源码和原生库读取候选验收目录的合成任务，核对冻结请求、版本归属、运行 ID、
结果文件和恢复发布状态。结果保存在该验收目录的 `dispatcher.json`，与两个版本及待验文件
逐项匹配后才可试切换。该检查不在业务库创建任务。

调度、工作进程入口、存储及任务协议等共享代码更改仍需完整更新。试切换未通过健康
检查时沿用上一次已提交的版本。已切换成功后需要回退时，用上一版源码重新执行更新，
保持现有 runtime 和私人配置，仍须通过相同门禁。

纯说明文档（如本 README）的变更可以热更新。`src/perfsage/vnext/guides/` 下的
Markdown 提示词可新增或修改。切换成功后，首次启动的任务读取新版本提示词，
运行中和已绑定版本的续跑任务沿用原版本。删除或改名会触发兼容性检查，
请先核对代码引用。若同时修改了调度器等共享代码，仍需完整更新。

已有的帧报告投影（`report_html_projection.py`）、账本和问题概览、报告适配、
操作行为报告、版本小结及对应的分析指纹（`run_identity.py`）可一起热更新。
切换后，新任务使用新版本的报告逻辑和指纹，已绑定版本的续跑任务沿用原版本。
新增、删除或改名仍会拦截。兼容性始终与上次完整更新保留的调度器版本比较，
即使当前 Web 已经切换，也要检查自上次完整更新以来的所有变更。

已有的 `release_probe.py`、`release_probe_service.py`、`acceptance-sys.json` 和
`native_deployment.py` 可随候选版本热更新，新增、删除或改名仍会触发兼容性拦截。
切换前必须用候选版本完成原生接口检查和全部验收场景，保留的服务沿用原版本的启动前检查。

```bash
python3 update.py
```

需要停服时，按备份需求选择一条完整更新命令。

```bash
python3 update.py --full
python3 update.py --full --no-backup
```

更新后检查服务状态。

```bash
systemctl status perfsage --no-pager
systemctl status nginx --no-pager
```

完整更新核验项目归属和活动任务，在独立发布代次中装配依赖、编译 C++ 并验收，通过后重新检查活动任务，停服、备份并切换 unit，再启动和检查后端健康。
预检会核对已登记的存储布局。已经启用外置数据根的工作区无法用单目录 ZIP 完整备份，
带备份的完整更新会在停服前提示并退出。请先为控制目录和所有外置数据根完成一致备份，再使用
`python3 update.py --full --no-backup`。该选项不会跳过存储布局和授权检查。
`--full --no-backup` 跳过工作区扫描、数据库快照和数据 ZIP 打包，保留已有备份和回退副本。
完整更新默认执行备份，编译失败时保持旧服务运行。
更新备份保留数据库、报告、分析结果、证据和未完成任务的恢复数据，使用不压缩 ZIP；
原始 Trace（含登记为 Trace 的上传 ZIP/HTML）不打包，原文件不修改、不删除，更新后仍在原处使用。
来源信息保存在数据库及清单 raw_trace_references 中；结论证据和辅助文件按登记用途保留，
未登记文件按常见 Trace 后缀识别。恢复到新工作区时，未包含的原始 Trace 标为不可用，需重新接入后续跑；
不会把缺失输入当作可用，也不自动打开工作区之外的旧路径。普通完整备份仍包含原始 Trace。
明确已完成且结果已落盘的任务独享缓存按既有完成清理规则排除，扫描前剪枝目录，不读取其内容；
部分完成、失败、取消、身份不明、旧共享缓存及登记的非原始 Trace 数据/报告内容继续保留。
清单中的 policy/excluded 记录选择范围，不删除原始文件。已保留文件仍完整读写并做 SHA-256 校验。
部署配置另外复制到本次更新目录的 config.before（目录权限限制访问）；restore 只恢复数据工作区，
恢复部署配置需与该目录的配置副本配套。终端和 update.log 每秒显示
当前阶段进度：扫描文件数、数据库快照页数，或已写入字节/总字节、百分比、文件数及 MiB/s。
扫描尚未完成时不显示预计总量；完成后显示最终统计。普通 backup 默认压缩不变，恢复兼容两种 ZIP。
固定 8 GiB 字节限制已移除：备份按目标磁盘可用空间检查，计入 ZIP/清单开销，恢复按解压后大小检查。
容量阶段输出预计所需 GiB、可用 GiB、文件数；不足时错误包含目标目录及所需/可用空间。
文件数超出 10 万单独报 backup_file_count_exceeded，不再与字节空间错误混为一项。
清单仍受 32 MiB 格式保护，重复成员、越界路径、校验不符和无效数据库仍拒绝恢复。
服务器需安装支持 C++17 的 g++ 或 clang++。只需执行上述 update 命令，无需单独编译或重启。
新库在 runtime/build/updates 的本次更新目录编译，加载检查通过后发布至候选代次的 build/libperfsage_vnext.so；
替换前检查必需的 interval/unit/transport/stream ABI 和流式、owned outcome 入口；已有库启动时也在服务账号下检查。不匹配时错误指明库路径与失败入口，保留旧库并停止更新。

当前更新会在 `runtime/releases/<更新代次>` 固定源码、依赖和配套原生库；候选构建及验收
通过后才切换。只有完整更新会停止旧服务。实际库位于该代次的 `build/libperfsage_vnext.so`，不应只查看
项目根目录的旧 `build`。热更新保留原 unit。完整更新后，服务 unit 中的 ExecStart、ExecStartPre 和最后一个 EnvironmentFile
共同指向该代次；`native-runtime.env` 随发布清单校验，固定源码路径、两个原生库变量及
原生启用状态，覆盖 `model.env` 中残留的旧路径。私人模型配置继续保留，子 worker 继承
相同绑定。验收探针使用同一组路径；启动日志的 `native_validation` 输出库路径、源码根、
SHA-256 和 stream64 ABI，便于核对构建与实际加载。

### 核对追问实际加载的版本

如果所有帧的 `query_trace` 都在 `report_index` 报 `near ">>": syntax error`，
失败点是选帧时的来源清单查询，尚未读取 Trace。按上文运行 `python3 update.py`，
从工作台的 `/health` 读取 `runtime_release` 并与更新成功输出的新代次核对。
热更新会保留调度器，执行 `git pull` 或单独重启旧 unit 都不能证明请求使用了新代码。
在项目根目录将下方的代次替换为该响应值，检查对应文件及本次日志。

```bash
release=实际代次
grep -nE 'json.loads\(row\[0\]\).*entries|->>' "runtime/releases/$release/src/perfsage/workbench/report_index.py"
journalctl -u perfsage --since '10 min ago' --no-pager | grep -E 'trace_selection_failed|trace_access_failed|trace_native_failed|query_trace_failed|agent_turn_failed'
```

新代次选帧从任务清单读取 entries，使用 Python 核验来源，无需升级系统 SQLite 或重建报告。
在同一张帧卡追问指定线程的前 20 ms 各核运行时间，确认工具返回的区间长 20,000,000 ns。
若要回退，使用前一配套版本的源码与原生库按原更新流程重新发布。

若更新后仍报“原生64位分块结果能力未编入运行库”，先核对
`systemctl cat perfsage` 和 `journalctl -u perfsage -n 100 --no-pager` 中的上述身份。
部署此修复后仍从项目根目录运行 `python3 update.py`，无需另行手工复制库。
候选失败不切换旧服务；切换失败恢复原 unit，只有已验证的旧固定代次才自动重启。

原生构建清单包含顶层 C++ 源码／头文件和 `native/boost/` 下的全部随附文件，
部署预检使用同一范围并逐文件核对 SHA-256。旧校验器只统计顶层文件，会把合法的
Boost 依赖误报为 `native build source inventory differs from project`；需更新部署脚本
后重新运行 `python3 update.py`。修复后若仍不一致，错误中的 `missing_from_receipt`
和 `unexpected_in_receipt` 会列出前五项路径及总数，用于定位不同目录或覆盖残留。

已有工作区升级时，候选版本在停止旧服务前执行只读共享目录预检。也可使用已加载候选代码的
Python 在项目根目录单独检查。

```sh
python -m perfsage.workbench.cli --workspace runtime/data check-deployment --deployment runtime/config/deployment.json
```

预检输出 `datasets` 和 `jobs`。独立命令默认严格检查，有失效登记时以非零状态退出。
更新脚本自动传入 `--warn-stale-registrations`，只对历史登记失效告警并继续部署。
默认备份模式还会传入 `--check-full-backup`。终端和本次更新目录的 `update.log` 保留影响明细。
配置非法、数据库读取失败、存储布局冲突和候选验收失败仍会阻止切换。

- `import_root_disabled` 表示目录未获当前配置许可。核对原目录 ID、所属项目和路径，只有授权仍有效时才恢复。
- `import_root_changed` 表示登记缺失、项目、路径或版本不符。若只是候选配置误改，先纠正配置。
  已切换过路径、登记版本已变化时须重新接入，改回路径不会复活旧版本。

更新不会删除历史登记或扩展授权。服务继续拦截依赖失效输入的分析、重跑和恢复；
只复用已验证的发布证据且无需原始输入的恢复沿用既有规则。文件是否在线由任务实际读取时检查。

从 master 目录直接覆盖 cleanup ZIP 时，ZIP 不会删除旧原生文件。更新流程会在
构建新发布候选前，将已明确移除的 cross-frame opportunities、OH RS frames、
work evidence、OH frame dependencies 及配套头文件（共九个文件）归档到本次更新目录的 `retired-source/native/`，
再从候选中移除；原安装目录和 `runtime/data` 不因此改变。清理仅允许登记的精确路径，
不会放宽为删除任意原生源码。若仍显示这些文件 `missing_from_receipt`，请同时更新
`source_runtime.py` 和 `retired-source.json` 后重新执行 update。

cleanup 覆盖升级还会归档已删除的 Python 模块、JS 和模板；master 对照清单登记的
32 个运行文件均从候选中清理，原安装目录保留。旧 `native/build`、`CMakeFiles` 和
顶层编译产物不复制到新代次。部署 ZIP 包含发布脚本、全部 Boost 随附文件及运行文档。
验收使用最终帧卡片，不再读取已删除的 `metrics`／旧比较契约；包含 SYS 二进制对比，
在真实原生调用边界按当前默认策略检查窗口参数并输出 `Acceptance facts: ... native_window_margin_ms=200`。
`large_window_inputs` 用超过 8 MiB 的合成文本 Trace 分别执行文件分块读取和压缩快照读取，
核对两条路径的分析结果及 90 ms 目标帧。启动前还会检查窗口输入和快照接口是否齐全。
若提示 `native request did not enable 500ms frame windows`，说明验收脚本仍写死旧值；
更新配套的 `release_probe_service.py` 后重跑原更新命令，不能将生产窗口改回 500 或跳过验收。
只有全部验收通过才进入旧服务停机和发布切换。若更新终端仍报 `release_probe_service`
读取 `metrics`，说明执行的验收脚本仍是旧版本，应核对是否覆盖了 `deploy/workbench-linux`。
若在 `verify_trace_result` 的 `assert len(rows)==targets` 报错，核对验收脚本是否已按
`side=='target'` 筛选目标帧：新结果保留基线卡片，全部 `findings` 数量不等于目标帧数。
更新 `release_probe_service.py` 后重新执行原更新命令，仍须通过全部验收后才能切换服务，
不要删除或跳过断言；此修复只调整验收口径，不需要修改原生计算。
若在 `SYNTHETIC_DIRECT_SUMMARY in response.body` 报错，旧模拟响应只有总结文字、没有问题项。
操作总结会依据保存事实重建摘要，因而不会保留该模拟标记。更新配套验收脚本后重新执行原更新命令；
新模拟响应引用实际输入中的目标帧和根因，并检查问题详情已进入报告，仍保留发布内容断言。
若版本对比仍要求 `function_load` / `measure` 的 30 ms 差异，验收预期仍是旧规则。
合成基线 60 ms 本身属于丢帧，新规则应检查 `baseline_jank_not_compared`、空差异和
双侧自身根因；请更新配套验收脚本后重新执行更新，不要恢复旧差异计算来通过验收。
基线丢帧列表仅展示 `metric_kind=jank` 且 count>0 的正式记录；`jank_reference`
配对引用可能同样 count=1，但不属于额外丢帧。若基线卡片多于统计，更新 Python 报告
投影并重启服务/worker，再重新打开在线报告或下载；已下载的旧 HTML 须重新生成。
本修复不改原生检测、匹配及统计，无需重跑 Trace；回退恢复该报告投影文件并重启。
根因分布使用双侧展示首因类别的并集；基线独有类别保留目标 0 帧，未明确首因归入
“原因待确认”，不把缺失根因认定为已确认。图例和“其他”包含这些基线数量，饼图仍按
目标数量绘制。统计复用既有 C++ 整数投影，不重新分析 Trace。更新 Python 投影与
`static/report.js` 并重启后，保存了完整基线卡片的旧任务可重新打开在线报告或下载修正；
旧 HTML 须重新下载。回退同时恢复上述投影与静态脚本并重启，保留任务数据。
操作总结回答校验失败时，在 worker 日志搜索 `stage=direct_summary status=validation_failed`。
`kind=validation` 包含 run_id、操作、facts/merge 阶段、模型/缓存来源、逐项错误与根因/
证据帧的目标基线归属；同一 call_id 的 `kind=response_chunk` 按 chunk_index 从 0
开始拼接为完整模型回答。日志不包含请求配置、凭据或请求头。更新 Python 并重启
worker 后新执行的总结才会打印；历史失败的回答无法补回。校验、超时和重试规则不变。
操作总结 /15 修复独立基线卡片根因被窄格式覆盖和函数身份丢失；完整身份的配对丢帧
基线补入统计并与独立帧去重。根因缺失不再显示“未观测到同类问题”，改为事实不完整。
日志搜索 `stage=operation_summary_facts` 查看基线预期帧数、已保存帧数及根因缺失帧数。
更新 Python 并重启服务/worker，新建任务生成 /15 总结；不复用旧 /14 总结，旧 HTML
不会自动修复。完整修复还包含基线单帧原生补充准入，须配套重建并发布 C++ 库；
回退须同时恢复 Python 与原生库并重启，保留历史产物。
复制部署脚本时，在扫描、计算摘要和复制前排除 `deploy/workbench-linux/runtime`；
旧 usermode 虚拟环境及其 `lib64` 链接不属于发布源码，原目录与私人数据保留。
如需人工回退，停止服务后使用本次更新目录的 `perfsage.service.before` 恢复原 unit，
确认对应发布目录完整并通过原启动门禁，再 daemon-reload 和启动；不要只回退 `.so`。
候选编译或加载失败不停止旧服务、不修改旧代次。更新目录保留 update.log；切换时保存原 unit 和配置供回退。
失败保留数据、日志与备份，不宣称恢复旧源码，不误停其他项目服务。
同一项目相同内容的unit副本可备份后修复登记；不自动覆盖不同的服务配置。
只有独立模式runtime但没有systemd登记时，不会清空runtime强行重装，需先确认恢复原服务配置及权限。
之前独立模式若已改写地址为8765，应核对原Nginx外部地址与备份配置；不要把8765配置误用于Nginx。

## 日常管理

操作与版本总结共用的模型客户端随工作台安装。MCP 依赖随已启用的 agent 配置安装。

曾安装试验版 LibreChat 的服务器，应停用其专用 `perfsage-librechat`、`perfsage-chat-mongo`
服务，并移除原安装器标记的 `perfsage.service.d/20-librechat.conf` 启动关联后执行
`systemctl daemon-reload`；不要操作共享 MongoDB 或删除私人数据库。旧部署 JSON 的
`librechat` 字段会被忽略，后续配置维护时可移除。未安装试验版的服务器无需此步骤。

```bash
systemctl start perfsage
systemctl stop perfsage
systemctl restart perfsage
journalctl -u perfsage -n 100 --no-pager
tail -n 100 runtime/logs/service.log
tail -n 100 runtime/logs/nginx-error.log
```

stop/restart前自行等待任务结束；systemctl本身没有应用活动任务保护，安全更新用update.py。
后端自检可执行（Host替换为deployment.json中的allowed_hosts值，需包含外部非80端口）：

```bash
curl --noproxy '*' -H 'Host: 192.168.1.100' http://127.0.0.1:8765/health
```

不要在客户端浏览器直接访问后端8765。部署只有通过健康检查才视为后端就绪，端口被防火墙/网络拦截仍需现场验证。

## 运行文件

- runtime/config：deployment.json、model.env、perfsage.service、perfsage.nginx.conf。
- runtime/data：账号库、任务、输入Trace、报告、缓存及临时数据。
- runtime/venv：Python环境与第三方依赖。
- runtime/tools：明确登记的外部工具；私人配置不擅自迁移。
- runtime/logs：服务和代理日志；runtime/backups：更新的数据备份。

窗口、Trace 和启动任务的任务库为各执行工作区的 `window-tasks.sqlite`。升级前暂停提交、
等待活动 worker 退出并备份数据库。新版本首次执行任务写入时复制旧 `catalog.sqlite` 的
`window_task` 表。仍有有效旧租约时，等待其到期后再尝试。升级窗口内须停用旧版 worker。
回退前再次停服并备份两个数据库。若新版本已经写过任务状态，须在离线事务里将独立库的
`window_task` 全量同步回旧 catalog（保留其他表），然后归档独立库及其 WAL/SHM，才可启动旧版。
- runtime/build：更新记录、依赖缓存与临时目录。

root只负责运维，workbench 分析与 codrax agent 调用以 `perfsage` 账号运行，需要该账号可读的明确配置。不要使用root的私人HOME替代服务配置。
旧 /opt /var 部署仅通过 deploy/workbench-linux/migrate.py 明确迁移至项目内runtime，不属于另一套启动方式。
迁移保留旧文件，恢复后需重新登录、核对授权目录及历史检查点。已有数据不得重新初始化替代迁移。
当前回归为本地模拟和渲染检查，真实Linux服务、账号权限及防火墙仍需现场验收。


Trace 查看链接可在 `runtime/config/deployment.json` 配置：

```json
"trace_open_url_prefix": "https://viewer.example/#!/?url="
```

版本 Trace 优先使用 `URL 前缀 + trace_path`。OBS 路径中的空格及参数特殊字符由工作台编码。缺少 `trace_path` 时，普通文件沿用 `file_path`，ZIP 沿用已有归档下载链接。内部工具返回值和现场验收见[版本 Trace 查看链接适配](../../docs/internal-agent-version-trace-viewer-adaptation.md)。
例如下载地址为 `https://files.example/a.sys`，则打开
`https://viewer.example/#!/?url=https://files.example/a.sys`。
包括按版本获取、直链下载和 Excel 窗口中的 HTTP(S) Trace 链接，目标和基线均适用。
前缀须包含需要的 `?url=` 等分隔符。直链下载 URL 原样追加。
空字符串或省略配置保留现有行为；此配置不改变实际下载请求。在线与下载 HTML 同步生效。
旧报告已有映射且冻结目录、当前下载配置仍可匹配时，刷新或重新下载报告即可恢复原始路径，无需重新分析。压缩包成员无独立源路径时保留下载地址。查看器须支持原始路径参数。
