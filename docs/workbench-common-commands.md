# Codrax 控制台常用命令：仅 systemd + Nginx

在Linux项目根目录由root执行。项目固定位置，更新必须保留整个runtime和私人配置。

```bash
# 首次全新安装（替换实际IP），外部默认80端口
python3 start.py --server-ip 192.168.1.100

# 已有systemd部署覆盖源码后的安全更新（备份、编译 C++、重启）
python3 update.py

# 状态、日常启停及日志
systemctl status perfsage --no-pager
systemctl status nginx --no-pager
systemctl start perfsage
systemctl stop perfsage
journalctl -u perfsage -n 100 --no-pager
tail -f runtime/logs/service.log
```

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

数据接入与分析使用独立执行槽，同项目或同账号的分析不会占用接入槽。仍遵守版本保留容量、同一数据集占用保护、内存预算和取消／恢复约定。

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
