# Codrax 控制台常用命令：仅 systemd + Nginx

在Linux项目根目录由root执行。项目固定位置，更新必须保留整个runtime和私人配置。

```bash
# 首次全新安装（替换实际IP），自动编译并验证 C++，外部默认80端口
python3 start.py --server-ip 192.168.1.100

# 已有systemd部署覆盖源码后的安全更新（备份、编译 C++、重启）
python3 update.py

# 跳过工作区数据备份升级（保留小型配置和旧 C++ 库副本）
python3 update.py --no-backup

# 状态、日常启停及日志
systemctl status perfsage --no-pager
systemctl status nginx --no-pager
systemctl start perfsage
systemctl stop perfsage
journalctl -u perfsage -n 100 --no-pager
tail -f runtime/logs/service.log
```

首次安装无需交互初始化账号，网页默认账号 `guest`、密码 `guest123`。构建及原生 smoke、
服务账号加载检查均通过后才启动服务；日志保留在 `runtime/build/deployments/<本次部署>/build.log`。
系统需预装 C++17 的 g++ 或 clang++，与 Python/venv、Nginx 等基础依赖。

浏览器访问 `http://服务器IP`；首次若指定 `--public-port 8080`，访问 `http://服务器IP:8080`。
8765仅为回环后端端口，不能用作Nginx外部端口。关闭SSH后继续运行，已启用systemd的服务开机自启。
update有活动任务时拒绝停服；手动systemctl stop/restart前自行确认任务结束。
update 备份使用不压缩 ZIP，并在扫描时剪枝已完成任务的可重建缓存目录；保留数据库、
报告、分析结果、证据及未完成任务的恢复数据；原始 Trace 不进入 update 备份，原文件留在原处。
登记为 Trace 的上传 ZIP/HTML/其他载荷也排除，未登记的常见 Trace 后缀按文件识别；
已登记为结论证据或辅助数据的文件保留，不仅凭后缀误删证据。只有明确完成、结果已落盘、
缓存为任务独享时才排除；部分完成、失败、取消、旧共享缓存或身份不明时仍保留。
非原始 Trace 的登记数据或报告产物也保留。备份清单记录 policy、excluded、raw_trace_references，
数据库保留原始数据登记和来源，备份过程不删除或修改原文件。更新在原项目运行时仍使用原始数据。
该备份不是包含 Trace 的独立灾备：restore 到新工作区后，未包含的 Trace 标为不可用；
需重新接入原数据再续跑，不自动授权或读取工作区之外的旧路径。
仍保留的托管文件需要读取和校验，请预留其总大小对应的空间。终端和 update.log 显示扫描文件数、
数据库快照页数、写入百分比、MiB、文件数及写入速度；扫描阶段没有虚构百分比。
普通 backup --full 仍默认压缩、保持完整范围，旧 ZIP 及恢复接口兼容。
备份与恢复不再采用 8 GiB 固定字节上限，按目标磁盘实际可用空间检查；终端显示
预计所需空间、可用空间及文件数。空间不足报 backup_disk_space_insufficient 或
restore_disk_space_insufficient，并包含所需/可用 GiB 与目标目录。
10 万文件及 32 MiB 清单的格式/复杂度保护保留，文件数超限单独报 backup_file_count_exceeded。
部署配置另备份到 runtime/build/updates/<本次更新>/config.before，访问受更新目录权限限制；
恢复部署配置时需与 runtime/backups 中的数据 ZIP 配套，restore 命令只恢复数据工作区。
update每次编译 C++，需要服务器已安装 g++ 或 clang++（支持 C++17）。备份后在项目内
runtime/build/updates 中编译并检查新库能否加载，再替换 build/libperfsage_vnext.so；
编译或加载失败不启动服务，旧库保留。更新日志在该次更新目录的 update.log，
旧库副本为 libperfsage_vnext.so.before（原来有库时）。无需额外执行编译或重启命令。
项目内runtime不迁走，/etc只登记系统服务与Nginx链接。
缺少服务登记、配置与原项目不符或残留独立模式时，不删除runtime、不清空账号强行重新部署。

console.py、stop.py、start_user.py及独立前后台启动器均已删除，请勿继续使用旧压缩包里的入口。
root start.py/update.py只是同一systemd入口的薄包装，deploy/workbench-linux/migrate.py仅处理旧系统布局的数据迁移。

完整说明见 [systemd唯一部署方式](../deploy/workbench-linux/README.md)。

历史报告可迁移到挂载的大容量服务器，用时加载回来，无需重新分析；配置与操作见 [历史结果归档与加载](workbench-result-archives.md)。

## 任务进度与启动分析

任务管理列表及详情自动刷新当前阶段与完成数量。进度属于当前阶段，不是整项任务的估算百分比；解析按 Trace 数量、启动按已完成启动次数显示，尚无总量时不显示百分比。

数据接入与分析使用独立执行槽，同项目或同账号的分析不会占用接入槽。仍遵守同一数据集占用保护、内存预算和取消／恢复约定。

创建任务选择「应用启动分析」后不再选择故障识别方式：Excel 数据按时间窗分析，非 Excel 数据走雷达自动识别启动。启动任务仅向用户提供 HTML 报告；analysis.json 和 result.json 留作内部渲染及恢复，不列出、不提供下载。命令行原有本地产物不受该控制台策略影响。
时间窗 Excel 下载模板包含可选的 `url` 列，用于填写原始 Trace 查看链接；`Trace文件` 仍用于定位输入文件，开始/结束时间仍以毫秒填写。旧的六列 Excel 继续兼容。控制台已有链接脱敏策略不因模板新增列而改变。
# 全局分析并发配额

控制台部署配置的 `limits.workers` 是所有分析任务共享的 Trace worker 上限。
例如 `"limits": {"workers": 16}`。未显式设置时按 CPU 数量的四分之一取整，
最少 1、最多 16；64 核服务器默认 16。旧配置显式写入的 workers 仍优先，
`max_tasks` 字段为部署文件兼容而保留，但不再限制分析任务数。

前端不设置第二个 worker 数：控制台新建任务统一使用部署配置的 `limits.workers`，分析配置里的旧 workers 值不再构成单独限制。例如部署配置为 32，默认或自定义分析都使用这份服务总额度。实际运行按 Trace 数量、剩余额度及队列公平份额分配，多任务共享额度，不会每个任务各开32份。更新代码并重启后新建任务生效；已提交任务保留冻结配置和原恢复约定。日志只显示当前分配数量，不再显示“任务请求上限”。

新任务按部署额度、可并行 Trace / 时间窗数量、
剩余额度和当前队列的公平份额分配，分配值持久化于任务 projection 的
`allocated_workers`，交给引擎执行；不修改用户原始请求。
同项目、同用户不再笼统互斥，版本数据所有权和取消、恢复检查仍保留。
已有引擎运行恢复时沿用原分配，服务重启后仍存活的进程占用也会计入预算。

当前配额在任务退出后释放，不对已运行引擎热调整 workers，也不因等待
Codrax 而提前释放可能仍会使用的分析配额。队列公平分配发生在任务启动时。
数据接入继续独立调度；总进程树内存达到预算时暂停启动新的分析任务。

同一服务的 Codrax 调用按可执行文件路径共享端点锁，每个路径最多并发 2 次，
不随分析任务数相乘。等待锁可取消，进程退出自动释放锁。


原生库编译与更新缓存说明见 [原生构建](native-build.md)。Linux `update.py` 自动
并行、按真实头文件依赖增量构建，复用项目内 `runtime/build/native-cache`；
编译、load-check、备份和健康检查要求保持不变。

### 删除接入的数据

登录后进入“数据接入 → 已接入数据”，按数据名称、来源、状态确认后点击“删除”。上传文件和版本获取的数据会清理平台独占的本地输入副本；共享目录只移除平台登记，不删除共享源文件。其他数据集仍在使用的本地文件继续保留。历史任务、结论和报告不删除。

正在排队、准备或分析的数据不能删除，需先停止相关任务。删除后依赖原输入的任务不能续跑或重新分析；重新接入数据后创建新任务。清理失败显示“重试删除”，服务中断留下的删除计划可以“继续删除”；这两种状态均不能用于分析。版本数据不再有工作台级名额，删除或“放弃并清理”只影响该份数据自身。

接口为 `DELETE /api/workbench/v1/datasets/{dataset_id}`，沿用登录和 CSRF 验证，不新增角色权限。删除保留数据修订和审计记录；已有安装无需额外数据库迁移。部署端更新代码后运行既有 `update.py`，服务加载更新后刷新页面。

### 通过 Trace 下载链接接入

登录后进入“数据接入”，接入方式选“下载链接”，每行填写一个 HTTP/HTTPS 直链并提交“下载并准备”。接入时不选择数据用途。链接必须能从服务机器访问；支持现有 Trace 格式和 ZIP，不接受需要网页登录或重定向的分享页。带查询参数的直链可用，查询串不参与取名。每条链接的文件名默认取自 URL 末段；末段不是合法 Trace 文件名时（例如 …/download?id=1 或 …/dl/）才需要填写文件名，该字段只对单链接生效，多条链接只能逐条提交或改用带文件名的链接。是否按压缩包处理只由文件名后缀决定：以 `.zip` 结尾才展开，链接本身以 `.zip` 结尾时无需手填；指向压缩包却没有 `.zip` 结尾的名字会按单个 Trace 处理并报格式错误。

数据准备任务由现有调度器执行：下载至服务工作区 projects/<project>/uploads，校验、解压和准备后在创建分析时选择该数据。任务管理展示下载文件计数与当前文件已下载 MiB。用途在“新建分析”中为每份数据指定；两侧数据可分别创建后一起选择分析。失败或取消后使用原准备任务“恢复”；已下载完整的文件会验证后复用，未完成文件重新下载。下载完成不是分析完成。

链接接入的数据可在“已接入数据”删除，按平台托管输入清理，保留历史任务与报告；活动任务需先停止。链接可能含签名参数，服务内部为恢复保留冻结 URL，公开列表仅显示文件名。

内部接口：POST /api/workbench/v1/projects/{project}/download-links，JSON 为 {"request_key":"调用方唯一键","links":[{"url":"http://server/files/a.ftrace","side":"target"}]}。name 可选，side 默认 target；重复 request_key 的同一选择返回原任务，不同选择返回 idempotency_conflict。沿用登录、CSRF、项目容量、文件大小、文件数与任务预算；不引入新服务或下载配置。

### 分析完成后的自动清理

无需新增配置。控制台在报告成功发布、最终任务状态为 completed、执行进程退出后，后台周期检查并清理该任务独占的解析缓存、索引、取证缓存、检查点和临时文件；首次检查在调度器启动后，后续间隔约 60 秒。CLI/原生任务在完成提交后使用同一独占文件清理规则。结论 JSON、报告、输入身份、历史与必要任务记录保留；不会自动删除上传或共享源 Trace。

partial、failed、cancelled、recovery_required、queued/running 均保留恢复所需数据；文件存在或引擎完成不代替控制台最终完成。控制台调用 execute_task(..., defer_retention=True)，使准备缺失造成的最终 partial 不提前丢失检查点。

旧共享缓存只在所有相关控制台任务及两层引擎目录的运行均完成、无活动租约、结果可确认、输入/报告未引用待删目录、无未登记运行目录时回收。任何未知或不满足条件的引用都会保留。核对与改名受服务与引擎事务保护，待删数据转入工作区 tmp/result-retention 的专属目录后后台删除，避免递归删除阻塞调度；崩溃或权限失败留下的待删数据会重试。现存但无法证明归属的目录不自动删除。

独占清理回执位于运行目录 result-retention.json（removed_bytes、removed、status）；旧共享缓存脱离记录在服务审计 results.derived_work_detached。清理失败不改变结论或任务状态，不把部分完成升级为已完成。更新服务后也会检查既有已完成任务，无需重新分析。Linux 实际释放空间仍需在部署环境核对。


### 上传途中连接中断

“上传连接中断”表示浏览器没有拿到完整响应，不等于服务更新，也不说明服务一定退出。
先保留页面中已完成的附件，恢复连接后重试；系统先核对 SHA-256 复用已接收文件，
不会自动重发上传。前端发送字节进度不等于服务端已落盘的字节数。
在项目根目录核对 `sudo journalctl -u perfsage -n 80 --no-pager`、
`sudo tail -n 80 runtime/logs/service.log` 和
`sudo tail -n 80 runtime/logs/nginx-error.log`。
服务日志中的 `stage=upload_stream status=interrupted` 含 request_id、received_bytes 和
error_type/code，可区分客户端断开与明确的容量/会话错误。若服务被系统杀死，还需检查
内核 OOM 记录；没有日志时不要仅凭上传百分比修改容量、超时或关闭版本校验。
