# 运行期数据库锁现场处置

当前现场报告 service.sqlite 写入锁超时和后台清理 cleanup_catalog_changed；后者是
目录持续变化时的保守清理拒绝，不足以认定前者的持锁者。尚未取得持锁 PID，不能承诺
单靠重启或暂停清理根治，也不应绕过清理的所有权检查。

在 Linux 项目根目录、仍处于卡住状态时执行：

```bash
git fetch origin codex/core-only-cleanup
git show FETCH_HEAD:deploy/workbench-linux/diagnose_database_locks.py | sudo python3 - --workspace "$PWD/runtime/data" > /tmp/codrax-db-locks.txt
```

脚本无应用导入，三次只读采样间隔两秒，结合 /proc/locks 的数据库及 SHM inode
识别锁持有者和等待者。采集 PID、comm、wchan、io、可读的内核 stack、只读任务状态、
systemd 状态和有界错误日志上下文；不采集进程环境、配置内容或完整命令行。SQLite
连接 mode=ro，等待 0.2 秒，不执行 BEGIN IMMEDIATE 或日志模式切换。只读 SQLite
在系统需要时仍可能接触 WAL 共享内存，不能视作取证镜像工具。

三次快照没有看到锁不代表没有历史或瞬时竞争；必须结合 traceback 与慢事务日志。
受 /proc 权限、PID 命名空间或文件系统锁实现限制时会报告不可读，脚本不尝试绕过。

若服务确实停滞，保留报告后可通过 `sudo systemctl restart perfsage` 临时释放服务
进程拥有的锁。使用 systemd 管理进程树，不按名字批量 kill，也不删除 SQLite、WAL、
SHM 或 publication.lock。重启会中断活动任务，需按控制台状态恢复需要恢复的任务；
不得据一次启动成功宣布根治。其他进程持锁或慢事务仍存在时重启未必有效。

不需为执行脚本再跑 update 或切换正在运行的发布。最终修复须据快照确定持锁路径与
事务，再验证相应批量、慢操作、取消和恢复场景。

本地四项测试通过：Linux 锁文本/inode 匹配（Windows 模拟设备号）、WAL writer 活动
期间只读采样、缺失库不创建、日志上下文有界。没有现场 Linux /proc 验收结果。
脚本是新增独立管理工具，无应用接口、类图、数据库或分析语义变化；回退移除本提交。
