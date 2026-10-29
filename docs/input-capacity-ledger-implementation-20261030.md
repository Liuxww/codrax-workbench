# 输入容量账本与下载发布实现

schema 8 已接入实际输入、发布、取消、删除和恢复链路。它在止血版 e8eb3a31 的独立
Trace 完成回执之上，移除项目容量文件锁和逐次全量容量盘点。Linux 现场尚未部署验收。
这部分是 Python 接入与存储编排，不改 C++ 分析内核或冻结的分析输出。

## 发布行为

- 项目计数、路径计费、资产引用、持久预留和缺失输入标志存入 SQLite，复用现有
  `Store.db(write=True)` / `BEGIN IMMEDIATE`，不引入新服务、定时线程或租约。
- 已知大小先持久预留，再下载；写块不打开 SQL writer。未知大小先申请 8 MiB 分段，
  空间不足时尝试当前块实际所需的额度。外部工具不能逐块受控，启动前预留声明大小或
  上传大小上限，并绑定现有工具 PID/进程组。这是明确的写前准入语义变化。
- fsync、工具传输和哈希在数据库写事务之外。finish 只持数据集删除门禁及短 SQL 事务，
  核对当前状态、标量配额和缺失输入标志，将预留与资产/完成回执在同一事务内转换。
  不再获取项目 `publication.lock`，不遍历 uploads，不全量汇总项目资产。
- 分析期 on_analysis Trace 使用 schema 7 引入的独立完成回执，不读回再写回越来越大的
  dataset request JSON；其他原有登记模式继续使用自己的兼容登记协议。
- 资产和数据集的计费投影由 SQL 触发器同步维护。业务写连接必须经过 Store.db 的 UDF
  初始化。直接上传物理字节、其他托管资产路径去重和共享根排除沿用原计费边界。

## 取消、失败与恢复

预留在真实字节删除成功、确认缺失或转换为已登记资产后才释放。不可用、删除中、删除
失败状态不会提前退款。ZIP 先预留整个展开额度，成员登记在一个事务里消费预留。
任务删除先立 deleting 状态，磁盘清理成功才标记 cleaned；失败可重试。

下载取消先关闭 writer、删除自身未发布字节，再以零等待事务退款。若 SQLite writer 正忙，
保留已收费预留与零字节 `.capacity.cancelled` 标记，现有启动/任务入口重放清理。
标记只是清理意图，不是额度权威；不能为完成退款再次等待原来的数据库锁。
中断恰好发生在提交后时，abort 会核对已登记资产，防止删除已经发布的字节。

恢复只扫描未完成预留，用既有 PID 身份和外部进程组判断存活。存活 writer、持久 HTTP
会话，以及工具启动与身份登记之间的不确定交接均保留额度；不靠半小时等过期时长回收。
doctor 输出 `used_bytes`、`reserved_bytes`、`available_files` 和
`unconfirmed_external_owners`。最后一项非零时须先核实外部工具已停止，再人工处理对应
预留；禁止在可能存活的写入进程旁直接删锁或清账。

完整备份携带有效 receiving HTTP 会话的 part；普通瞬时下载 part 继续不作为可恢复会话。
恢复在目标落点重建计费投影并重绑会话，不清理源工作区；元数据备份等缺失 part 的会话
转为 cancelled，可重新发起。未删除成功的原工作区数据仍保持原计费。

## 验证证据

新增测试覆盖多进程抢额度不超售、真实子进程 os._exit 在 part/rename/ZIP 窗口中断、
存活外部 writer、HTTP 保留与备份恢复、失败 unlink、提交后 abort、共享路径、迁移和回退。
真实 SQLite writer 争用分别验证发布等待及额度准入等待期间取消；取消返回后回放退款。
已有 43 路并发下载回执测试也纳入组合验证。

本机 G 盘合成文件增长测量：

| 历史文件数 | 单次 finish 的 uploads 文件 stat | SQL 执行事件（含触发器） |
| --- | ---: | ---: |
| 1 | 0 | 26 |
| 1,001 | 0 | 26 |
| 4,001 | 0 | 26 |
| 32,001 | 0 | 26 |

证据为 `G:/codrax_test/outputs/input-capacity-sql-work-20261030.json`。此前从空目录开始的
0/1,000/4,000/32,000 文件测量，同样全部 stat=0，见
`G:/codrax_test/outputs/input-capacity-ledger-growth-20261030.json`。
冷迁移仍需一次性遍历历史数据；其长事务日志不能算作单次发布耗时。插桩时间受本机并行
负载影响，不作为 Linux 吞吐量或 82 GB 真实数据运行时间预测。

可复现测量（在项目环境运行，输出路径必须在工作树外）：

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='F:\Pythonproject\PerfSage\src'
G:\codrax_test\langchain\venv\Scripts\python.exe -B scripts/benchmark_input_capacity.py `
  --counts 0 1000 4000 32000 `
  --workspace G:/codrax_test/tmp/capacity-ledger-new-run `
  --output G:/codrax_test/outputs/capacity-ledger-new-run.json
```

组合与失败项复验按用例去重后：347 通过、2 项既有失败、1 项跳过（本机账号无符号链接
创建权限）。这不是一次全部通过的测试运行。汇总为
`G:/codrax_test/outputs/input-capacity-validation-combined-20261030.json`；原组合报告为
`G:/codrax_test/outputs/input-capacity-final-20261030.xml`，集中复验为
`input-capacity-final-fixes-20261030.xml`、`input-capacity-stream-invariant-20261030.xml`。
额外导出仅含待提交代码的 G 盘快照，排除同工作树的其他未提交改动：关键行为与工具链路
去重后 51 项通过，见 `input-capacity-isolated-20261030.xml` 和
`input-capacity-isolated-tool-20261030.xml`。前一轮有 5 项因快照无默认原生库而在服务创建
前失败；后一轮显式加载 G 盘原生库，11 项真实工具链路全部通过，未使用 Python 回退。
该库是前述行为验证所用既有二进制的原样副本，SHA256 为
`bac7150141bd41df1172715d3e106db7c0aab71153f594ca7b91f7b32daf0ee1`；
记录在 `input-capacity-validation-native-20261030/artifact.json`，不声称重建了 C++。
部署及架构检查、删除与备份检查、取消与 HTTP 恢复的分组报告位于同目录，分别为
`input-capacity-deploy-20261030.xml`、`input-capacity-deletion2-20261030.xml`、
`input-capacity-refund-20261030.xml`。分组有交集，不能把通过数量相加。

旧测试 `test_unlink_keeps_writer_free_and_input_unavailable[version]` 预期无显式放弃标志
也自动释放版本输入；`test_acquisition_recovers_interrupted_release_before_redownload`
预期删除仍完整的缓存并重新下载。两者与既有保留策略不符，在内存载入 d11e7e52 的
释放、获取与生命周期原实现后也复现相同失败，报告为
`input-capacity-baseline2-20261030.xml`。不为使测试通过而改变该策略。

UML 权威源已更新；从仅含本次改动的索引模型导出的应用/运行时 SVG 和 PlantUML 在
`G:/codrax_test/docs/input-capacity-ledger-20261030/`，两份图的节点、边与接口校验均通过。

这些是本机合成/行为/部署逻辑检查，尚无此次变更的 Linux 现场、真实 Trace 全链路验收。

## 部署和离线回退

1. 按既有更新流程备份工作区，停止接入并等待任务和外部下载停止；只切换服务进程不足以
   停止遗留工具写入。保留原 release 和工作区备份。
2. 使用更新后的 Linux update.py。它停旧服务后先用候选 release 运行 doctor，离线完成
   schema 7→8 盘点并核对投影，输出迁移阶段；随后才启动候选服务和原 60 秒健康检查。
   无需延长 publication 锁或健康检查超时。迁移后还会重查配置及 unit，避免覆盖运维变更。
3. 查看 doctor 额度与未确认工具计数；以现场相同两个 on_analysis dataset、43 路下载验证
   完成回执、容量上限、取消和重启恢复。确认每次发布不再发生历史全集扫描或大 JSON 回写。
   以上现场步骤尚未代执行，本机无法 SSH 到服务。

若 doctor 显示不确定交接，须停掉全部相关 writer/工具并人工确认对应 part；仅确认原 worker
PID 已退出不足以证明工具停止。使用新代码离线、限定单个项目及实际 part 路径解除该条
交接保护后，交给已有恢复器验证路径、删除字节和退款：

```python
from perfsage.workbench.storage import Store
from perfsage.workbench.input_capacity import key, recover_stopped_writers
store = Store('/actual/project/runtime/data')
project_id = 'actual_project_id'
confirmed_part_path = store.root / 'projects' / project_id / 'uploads' / 'actual_part_name.part'
with store.db(write=True) as db:  # 先检查对应预留；全部 writer/工具必须已停止
    db.execute('UPDATE input_capacity_reservations SET external_owner=0, persistent=0, '
               'cleanup_requested=1, owner_pid=NULL, owner_identity=NULL, external_group=NULL '
               'WHERE project_id=? AND part_path=? AND external_owner=2',
               (project_id, key(confirmed_part_path)))
recover_stopped_writers(store, project_id)
```

若已经升级 schema，更新器切回旧 unit 不能自动降级数据库。回退到止血版 schema 7
必须停止所有服务/worker/外部工具，在**新代码环境**离线执行（替换工作区真实路径）：

```python
from perfsage.workbench.storage import Store
from perfsage.workbench.input_capacity import restore_legacy

store = Store('/actual/project/runtime/data')
with store.db(write=True) as db:
    restore_legacy(db)
```

该操作导出仍存在 part 的有效预留到旧 `.capacity.json` 协议并将 schema 退至 7；之后
启动 e8eb3a31/d11e7e52 等 schema 7 版本。不要在切回前再调用新版本 initialize，以免
重新升级。更早 schema 的回退使用对应 upload_session_storage/version_trace_receipts
离线导出链。若无法确认迁移状态或工具存活，保留停机和备份，先排查而非直接清账。
