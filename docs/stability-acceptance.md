# 有界稳定性回归

入口只创建自己的临时 Store、合成输入和子进程。必须传入与源码匹配的实际原生库；
不启动生产服务，不打开报告，不读写生产数据库。实际子进程场景通过 psutil 采样
64MiB 受控分配并由 32MiB USS 预算保护，不制造主机 OOM。

使用服务 venv 的 Python。本轮实测 Windows/Python 3.8.3、psutil 6.1.1，没有实测
Linux/Python 3.10。FastAPI/TestClient 和项目依赖须可用。源码与已编库的 exact-build
门禁必须保留。输出目录和 scratch 必须新建或为空，建议短路径。Windows MAX_PATH
下较长 workspace 会使输入 capacity 临时文件失败；此限制尚未修复。

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
python tools/run_stability_acceptance.py `
  --native-library C:/matching-build/perfsage_vnext.dll `
  --output C:/stability/results/run1 --scratch C:/stability/scratch/run1 `
  --profile quick
```

缺少真实 psutil/Jinja 等隔离依赖时可重复传 `--dependency-path`。不要注入资源 shim。
完整 quick 当前 13 场景，逐场独立 pytest 进程；每场默认 90 秒，四 Trace 完整流程
150 秒。入口记录逐测试断言、真实树 RSS、CPU、耗时和清理。失败返回非零并保留
pytest.log、JUnit、evidence 和 resources.json。

```powershell
python tools/run_stability_acceptance.py `
  --native-library C:/matching-build/perfsage_vnext.dll `
  --output C:/stability/results/stress1 --scratch C:/stability/scratch/stress1 `
  --profile bounded-stress `
  --only sqlite_process_retry,sqlite_deadline_and_cancel,acquire_release_prepare_race,cache_reclaim_deadline,memory_protection,publication_memory_disk_recovery
```

压力档把选定的同一接口场景重复三次，不放大 Trace 或同时复制大树。拥有树 RSS
上限 1GiB、文件占用 500MiB；系统 available 低于 10% 即停止自己的场景。
`--owned-root` 可把隔离源码/收据也纳入占用核算。只终止本轮创建且 PID/create_time
一致的进程。cleanup 的 leaked_owned_pids 非空视为失败。

| 场景 | 实际边界 | 核心断言 |
|---|---|---|
| sqlite_process_retry | 独立SQLite持锁进程、上传、prepare | >100ms锁释放后完整登记一次 |
| sqlite_deadline_and_cancel | 真实锁、HTTP、原始异常、取消 | 有界503可重试；事务体不重放；同名重试仅1资产 |
| acquire_release_prepare_race | SQLite线程、实际acquire/release/upload/prepare | 不丢新来源、有效兄弟和两阶段释放协议 |
| cache_reclaim_deadline | 真实租约文件、强制持续替换 | ready后算法限时；恢复获取；错误token不释放 |
| launch_cancel_progress | 实际queue/request_cancel/begin_attempt | 选中后取消仍返回/释放guard，后续任务可入场 |
| memory_protection | 实际ProcessTree、psutil、受控分配 | 真实USS超预算→取消整树和诊断 |
| worker_exit_resume | 实际退出17、Store job authority | 非完成状态，明确resume后才能重新排队 |
| native_checkpoint_corruption | 实际native结果、检查点 | 破坏拒绝，恢复原字节后身份/结果相同 |
| native_cancel_resume | 实际多case native | 取消后复用已提交单元，最终报告生成 |
| publication_memory_disk_recovery | native/报告完成+SQL发布事务故障注入 | 0半登记artifact；明确恢复完成且新增native调用0 |
| report_required_atomicity | service SQL artifact事务、受控引擎结果 | 缺报告不能completed；失败回滚登记 |
| version_four_trace_e2e | 受控目录/本机HTTP下载→prepare→native→reduce→报告 | 2目标+2基线/操作身份和完整发布 |
| failed_source_sibling_recovery | 实际输入准备、受控provider（不执行native） | 有效兄弟保留、错误清单，重试恢复且不重下有效源 |

内存场景同时复用已有worker槽位测试；槽位测试的受控launch不冒充真实OOM场景。
MemoryError/ENOSPC为提交点注入，不是耗尽主机内存或磁盘。lease的强制替换是明确
故障条件，不声称生产现场已自然重现。单机受控通过不等于4000份Trace或多人负载验收。
