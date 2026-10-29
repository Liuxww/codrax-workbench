# 分析阶段 Trace 发布止血

现场报告为两个 on_analysis 版本数据集、43 个获取线程竞争项目 upload-capacity 锁，
历史资产约 3.2 万行、400 份下载约 82 GB，long_transaction 从 2.8 秒增长至 15 秒。
这些是用户提供的 Linux 现场证据，本地没有获得该现场数据库和原始日志。

## 改动与边界

- 分析生命周期在真正下载 unit 输入后，以独立索引完成记录登记 asset、对象键、上下文和
  verification。冻结选择 request 不再逐 Trace 更新。重复对象发布拒绝并清理当前文件。
- 已存在的旧 JSON 完成记录继续复用，新记录通过 `(dataset_id, object_key)` 查询，重启后
  不重复下载；报告下载链接可查询两种记录。数据集资产列表和整数据集释放仍读取 assets。
- 容量路径去重／求和下推 SQLite，避免取出全项目路径再在 Python 创建 Path 求和。
  容量扫描、项目锁、数据集删除锁及完整配额校验保留，不增加超时或重试。
- 只改 Python 发布／运行编排，不涉及 C++ 规则和原生 ABI，无须重建原生计算库。

## 部署

1. 停止接收新任务，让服务和全部 worker 停止；保留当前任务恢复信息，不删除锁或 Trace。
2. 使用既有工作区备份命令备份 service.sqlite；完整部署本批源码，沿既有 Linux 更新流程
   保留配套原生库及运行时 manifest，不单独拷入一个 inputs.py。
3. 新服务启动时 Store.initialize 从 schema 6 加入空 version_trace_receipts 表并升级到 7。
   不遍历或重写已有大 request，不移动真实文件。
4. 恢复受影响任务，先确认已有下载复用，再观察 43 路下载的发布耗时、锁超时及 long_transaction。

更新命令仍为仓库根目录的 `sudo python3 deploy/workbench-linux/update.py`。
该更新器会拒绝活动／排队任务；先通过工作台取消受影响任务并等待 worker 停止，升级后
使用既有显式恢复入口，不直接修改 jobs 状态。若新服务已升级数据库却健康检查失败，
更新器自动切回旧 unit 仍可能因 schema 7 拒绝启动，应按下节先降级数据库再启动旧版。

没有内网主机访问与部署证据，不能将本地合成验证表述为 Linux 已恢复。

## 回退

必须先停止新服务和全部 worker。使用当前新版代码，在工作区数据库的一次事务中调用
`version_trace_receipts.restore_legacy(db)`，再启动旧 schema 6 版本。该步骤将新完成记录
恢复到 request 的 sources、version_completed、version_verification，再删除新表并降级；
事务失败全部回滚。不要直接启动拒绝 schema 7 的旧服务，也不要只还原旧数据库而遗失
部署后新增的完成记录。需要回退更老的 schema 时继续沿原有回退流程执行。

以下在停服后执行，路径替换为实际工作区，解释器及 PYTHONPATH 必须来自新版部署：

```python
import sqlite3
from perfsage.workbench.version_trace_receipts import restore_legacy

db = sqlite3.connect('/actual/runtime/data/service.sqlite')
db.row_factory = sqlite3.Row
try:
    db.execute('BEGIN IMMEDIATE')
    restored = restore_legacy(db)
    db.commit()
    print('restored_receipts=', restored)
except BaseException:
    db.rollback()
    raise
finally:
    db.close()
```

## 验证

最终完成记录／报告链接／上传回退组合 28 项通过。合成 43 路同时发布、32002 条存量
资产、4981698 字节冻结 request，全部登记完成、没有 UPDATE dataset request；包含提交
但不含 writer 准入等待的事务时间为 0.160–0.556 秒。这是 Windows 本机的合成测量，
不是 Linux 同环境 A/B，也不代表 82 GB 现场吞吐或整个 finish 耗时。
覆盖取消／attempt 变更、数据集删除、重复发布、额度复核、持久化复用及离线回退。

上传／容量／报告链接／架构组合 103 项通过、1 项跳过。发布／恢复／部署最终组合
105 项通过、2 项失败；2 项分别为无预留的 200 MiB 流在 10 秒内未完成、旧配额用例
未提供现在要求的用例选择。使用 HEAD 中改前的 storage、inputs、inventory、transfer
及 lifecycle 在内存对照执行，相同失败均复现，没有修改这些测试的时限或业务断言。

更广初轮 195 项通过、20 项失败、1 项跳过，其中新完成记录断言与 schema 7 合法性
两项已按明确存储变更修订并通过。其他失败还包括旧 lifecycle 测试缺 prefetcher、调用
已移除的 _prepare_assets，以及文本 Trace 被当前原生库的 SYS-only 配置拒绝。
代表的 lifecycle 缺字段与完整文本流水线用例均在改前代码下复现相同错误，不扩展本次
修复范围。没有真实 SYS 全流程或 Linux 部署验收通过的证据。

报告位于 G:/codrax_test/outputs/version-publication-{final,ancillary,receipts-final,baseline,native-baseline}-20261029.xml。

## 后续根治

容量预留、发布结算与删除释放改为共享事务中的增量记账，再移除下载完成的项目文件锁。
必须覆盖普通上传、未知大小下载、共享路径去重、取消、崩溃恢复和历史对账，不能直接
把容量扫描移到锁外使用过期值。本批保留这些保护，优先解除大 JSON 长事务。
