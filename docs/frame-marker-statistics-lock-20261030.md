# 帧标记历史统计 SQLite 锁修复

`frame_marker_statistics.py` 的 observe 在共享的
`frame-marker-statistics.sqlite` 写入 batches/counts。它独立于服务元数据库和
输入容量数据库；调整 publication.lock 无法解决这里的锁冲突。

原实现使用默认回滚日志；sqlite3 连接的事务上下文退出只提交/回滚，不关闭连接。
特别是 snapshot_for_matching 的显式 BEGIN 在返回后可能继续保留读事务，直到连接
被垃圾回收，阻塞 observe 的提交。各个 unit 完成时写入也会竞争同一 SQLite writer。
现场仅提供行号与错误，尚未获取现场持锁连接，不能据此认定其唯一原因。

本次复用 SQLite WAL，所有内部连接显式关闭，异常也关闭；observe 在准备好 Python
行数据后，每个 app/role 批次通过 BEGIN IMMEDIATE 获取 writer，再原子写入去重
回执和计数。一个批次失败会一起回滚，已完成的其他批次由既有 digest 去重避免重记。
全帧统计、摘要算法、稀有度、已冻结的匹配输入、原生规则和公开接口不变。
这是 Python 历史存储生命周期修复，无跨语言契约、类关系或数据表变更。

43 线程冷启动实测发现首次 WAL 转换有时绕过 SQLite busy_timeout 立即返回 BUSY，
因此仅初始化转换阶段在原有 30 秒边界内等待锁释放，不重放统计事务，不增加整体
重试策略。后续 SQL 错误保留原异常与因果信息，日志增加操作名和数据库绝对路径。
既有历史只读失败返回空历史的行为保持不变，但现在会记录异常。

## 验证

- 修复前连接关闭测试失败：snapshot 返回后仍可用所捕获连接执行 SQL。
- 原代码保持一个活动读快照时，后续 observe 提交复现 database is locked；复现
  仅将 SQLite 等待缩短至 0.1 秒，SQL 与事务逻辑均使用修复前原代码。
- 修复后 68 项回归通过，覆盖长读事务期间写入、43 线程冷启动、四进程写入、重复
  observe 不重复计数、触发器制造失败后的回执与计数共同回滚、原有标记边界。
- 本次未变更 C++，未宣称现场接受或完整任务吞吐验证通过。

## 部署与回退

停止所有使用同一统计库的旧 worker，更新本次 Python 代码再统一启动。首次写入
自动启用 WAL，无需删除统计库。数据库须在支持 SQLite WAL 共享内存与文件锁的
本地磁盘；Trace 可以继续位于共享目录。错误日志的 path 可确认真正统计库位置。
本机环境无法访问现场服务，本次没有远程部署。

回退时停止全部 worker，备份数据库连同存在的 -wal/-shm，再回退本提交。不要在
运行期间删除 SQLite 数据库、-wal 或 -shm 文件。需要迁移数据库时使用 SQLite
backup API，或停服并完成 WAL checkpoint 后再复制。
