# codrax 任务 1531d6e1 内存截止调查

## 已确认失败

任务 `job-8c5a2c88b52d46e59fa36ffc1531d6e1` 的原生日志确认：
在 `work_evidence` 阶段触发 `DeliveryCutoffReached(reason=memory_pressure)`。
服务树 USS 为 3,870,945,280 bytes，超过 4 GiB 预算的 90% 截止线
3,865,470,566 bytes；不是交付时间截止。两份来源尚未提交单元检查点，
最终 `completed_units=0`，任务失败。进程 `exit_0` 不代表分析成功。

## 修改边界

在 C++ `execute_analysis_unit` 的 Trace 路径中，U02/O04/R13 和最后一次
事实查询结束后，先释放借用视图、查询列、O04 最后一个 lease 和身份视图中的
事实所有者，再释放完整 Trace Store。最终业务／解释投影只使用已拥有的 Value。
仍有独立 OH RS 查询的路径保留原有生命周期，不提前释放。

来源描述、诊断、恢复资产、原始 Trace 和所有分析范围／规则／顺序保留。
复用既有 shared_ptr 生命周期，无新调度、重试、预算配置或 Python 内核回退；
不提高内存截止线。没有跨语言接口、ABI 或缓存身份变化，无类图关系变更。

## 验证与交付

验证产物放在 `G:\codrax_test\outputs\failure-1531d6e1`；不提交真实数据。

- 使用 G 盘 Clang 与增量缓存构建生产 DLL，并以同一批生产对象运行
  30 个原生 smoke 程序，全部通过，包含取消、恢复、来源驻留和大流式传输。
- 相关实际原生路径回归：78 passed、7 failed。使用原部署 DLL 重跑失败范围，
  相同 7 项失败复现：6 项仍断言旧 `report.html` 文件名，1 项仍断言清理后
  恢复文件为伪造字节长度。本次没有修改这些测试或重置冻结基线。
- 原任务两份输入分别为 447,222,101 和 220,407,962 bytes，复用原 import
  配置、来源顺序、1 个执行槽和同一输出资产目录，前后各执行一次完整原生
  单元并流式保存检查点；两次均正常返回。旧原生源码与修改前一致。
- 单分析进程峰值 USS：3,638,153,216 → 3,362,930,688 bytes，下降约 7.56%。
  最后事实查询后的 RSS：3,249,651,712 → 2,212,818,944 bytes，释放
  1,036,832,768 bytes。该采样不含现有服务进程树，不能当作原任务现场恢复验收。
- 检查点全字段比较共 116 处差异：115 处为
  `resource_measurements.runnable_contention.elapsed_ns` 执行计时，1 处为
  `analysis.comparison_contract.comparison_measurements.binding.implementation_revision`
  的新 DLL SHA256。其他业务、首因、顺序、范围、证据和恢复字段相同。
- 墙钟为 404.58 → 282.17 秒；本机负载与文件缓存不同，且各仅一次，
  不据此宣称吞吐提升。未验收完整服务发布、4000 Trace 或 Linux 现场。

当前尚未部署、重启服务或恢复原任务；原任务仍处于失败状态。

部署须使用验证过的配对源码与 DLL；回退恢复原配对 release。
旧任务冻结了原生身份，新 DLL 的可恢复性仍须由既有版本门禁判断，
不能改写旧身份或直接覆盖活动服务 DLL。

## 2026-10-27 第 2 次尝试

服务数据库与 `job-8c5a2c88b52d46e59fa36ffc1531d6e1-2.log` 确认，
第 2 次尝试约 4 秒后以 `analysis_engine_changed` 失败。异常发生在
`execute_window_task` 的冻结引擎身份校验，尚未进入原生分析；不能将这次
失败解释为内存修复无效，也不能把第 1 次尝试遗留的进度当成本次执行结果。

当前服务环境指向 `thumbnail-without-frequency-marks-20261026` release，
实际 DLL SHA256 为 `30e6f91d87e13ea0cbc658d84dd3344573cdf4e02a845bbf9001275ba2b8f462`；
此前内存修复候选为 `197bd95b7b9f8e924589504f03b13ae5985ed7554cb37756bfd588bb54b9da19`，
尚未加载到该服务。两个问题须分别处理：部署修复版解决内存生命周期问题，
使用新任务冻结新的引擎身份解决不兼容恢复问题，不放宽旧任务的版本门禁。

已在 `G:\codrax_test\outputs\failure-1531d6e1\retry-20261027\paired-release`
准备独立候选：沿用当前服务的 Python、配置和其他原生源码，只配入上述已验证的
内存修复及对应 DLL。构建清单中的全部原生源码／头文件摘要逐项相符，
既有 `verify-runtime.py` 的 649 文件配对校验通过（包含报告模板、静态资源）。
原任务、服务配置与运行服务均未修改。

隔离验证使用原任务冻结的目标／基线输入和分析配置、1 个执行槽、4 GiB
解析／计算预算，执行实际引擎任务入口。两份 Trace 均完成，原生单元检查点
161,996,595 bytes 已提交并通过完整性校验，汇总完成。
计算期间独立观察到进程树 USS 峰值 3,392,282,624 bytes，低于
3,865,470,566 bytes 截止线；该观察从输入接入后开始，不包含现有在线服务。
首次报告生成因隔离包漏带模板／静态资源失败，已补齐包并刷新清单，
使用相同冻结身份的既有显式恢复流程继续验证，不能将此前失败记为报告通过。
补齐后恢复验证已完成：引擎任务 `0755e35983ed454290f6ce37bd5c25c5`
最终状态 `completed`，`invalid_traces=0`，`analysis.json` 和
`codrax-report.html` 均已生成；恢复日志确认复用成功分析结果，报告生成
15.141 秒。这里只确认隔离引擎任务与报告生成通过，未确认在线任务登记、
服务重启、在线发布或原任务已恢复。

待切换环境保存为同目录 `proposed-service-environment.json`，原环境副本为
`rollback-service-environment.json`。部署时须确认服务无活动任务，再切换环境，
使用 `G:\codrax_test\start-service.py` 启动并检查健康状态，按原参数新建分析任务。
回退时恢复原环境副本并使用同一启动器。不得覆盖活动 DLL 或篡改旧任务身份。

## 2026-10-27 本机服务切换与实际重跑

用户明确授权后，确认没有活动任务，保存服务数据库快照和原环境副本，
使用上述配对候选切换服务环境，经既有 `G:\codrax_test\start-service.py`
重启。新服务 PID 91864，`/health` 返回 `status=ok`。

通过已登录的本机工作台对原任务执行“重新分析（新任务）”，新任务为
`job-6035c9cd3fb846d2912d4852f01bf5c8`，引擎运行 ID 为
`a11271219706445cae18c0beb75fbe22`。新旧任务请求逐字段相同，原失败任务保留。
实际分析进程 PID 45664 的内存映射确认加载候选 DLL，文件摘要为
`197bd95b7b9f8e924589504f03b13ae5985ed7554cb37756bfd588bb54b9da19`，
并非仅依据环境变量推定已加载。服务仍使用原有 4 GiB 预算。

切换、参数比对、运行库映射与实际重跑的证据保存在上述产物目录的
`service-switch-result.json`、`online-rerun-submission.json`、
`online-runtime-proof.json` 和 `online-rerun-monitor.log` 中。

实际重跑已完成：任务及第 1 次尝试均为 `completed`，`error_code=null`，
引擎结果 `status=succeeded`；两份输入的身份、顺序、角色与实际装配配置均与
原任务相同，`analyzed=2`、`failed=0`、`invalid_traces=0`、
`budget_exhausted=0`，1/1 原生单元完成。任务监控耗时 618.031 秒，
记录的分析进程树峰值 USS 为 3,007,299,584 bytes，预算仍为
4,294,967,296 bytes。日志确认 `trace_facts_released` 实际执行。

`analysis.json`（74,053,656 bytes）、`codrax-report.html`（2,260,749 bytes）
及报告查询索引（208,896 bytes）均登记为 `published`，实际文件 SHA256 与
登记值逐项一致。报告 artifact 为 `art-3704cca693eb4a9da3bfa996fb64b59b`。
结束后服务健康检查正常，活动任务数为 0，原任务仍保留失败状态。
最终核验记录见 `online-rerun-result.json`、`online-final-verification.json`，
工作台完成状态截图为 `online-rerun-completed.png`。

执行与发布成功不表示根因全部解释：报告覆盖统计仍为 `status=partial`，
11 个目标异常帧中 `explained_target_frames=0`、`unexplained_target_frames=11`。
本次未扩展根因规则或改写覆盖统计；该分析解释缺口保留为后续问题。
