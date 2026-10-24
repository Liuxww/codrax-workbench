# 最新构建修改验证（2026-10-24）

最新原生构建与修复后的配套源码验证通过。本轮没有部署或重启服务，没有重生成冻结基线，没有改变根因顺序、统计口径或原生分析规则。

## 验收身份与范围

- 原生 DLL：`G:/codrax_test/outputs/unified-kernel-batch-20261024-01/build/perfsage_vnext.dll`。
- SHA-256：`8cf30198e941346e8ad6b88a8713314cfd2ecd2df5d1f365b79cdf873e6690f3`。
- 核实既有 82 个生产对象、27 组原生 smoke 的构建日志、源码快照和测试源码哈希；176 个原生源码／头文件与构建记录一致。本轮使用该 DLL，没有重新编译 C++。
- 相对前次 b52315dd 验收快照的 23 个原生文件变化已纳入，包括 OH 依赖、全量 finding、归约及流式传输相关实现。具体清单见 verification.json。
- 修改涉及的回归范围为 103 个 Python 模块，单次修复后完整执行 **1278 passed、0 failed、0 skipped**；不是仓库全部历史测试的执行声明。
- 报告前端重新执行 17/17 通过；保存报告只读回放一致，没有重开 Trace 或重新执行分析。
- 17 份既有 fixture JSON（包含 8 份冻结输出／保存解释基线）在快照和工作树中均保持原 SHA。

来源驻留、淘汰、恢复、取消重试、损坏资产修复及启动证据租约继续通过真实原生调用验证。运行编排覆盖调度、短事务、租约、发布授权和进程清理，线程异常按错误检查。

## 验证发现及修复

第一轮隔离快照为 1261 passed、4 failed：两项原生部署门禁要求原构建回执中的绝对源码路径；一项报告诊断需要 Git 历史。三项均在原源码上下文复测通过，没有改断言或放松门禁。另一项八路下载的十秒屏障超时，在 49 项定向复验和后续两次完整执行中均未复现。保留原日志；未延长超时，也不把它宣称为已修复的生产缺陷，稳定触发条件尚未确定。

第二轮原源码上下文为 1264 passed、1 failed：终止心跳进程后，控制查询遇到 SQLite disk I/O error，抢先于异步心跳错误通知。原失败数据库的 integrity_check 为 ok；没有据此认定事实数据损坏。

进一步用真实 Trace 调用、主动延迟心跳监控通知，确定性复现旧代码未拒绝发布的问题（heartbeat-red/pytest.xml，DID NOT RAISE RuntimeError）。因此修复的是已确认的宿主授权竞态，而不是靠吞掉 SQLite 错误通过测试：

- TaskHeartbeat.check 复用标准 Popen.poll，同步检查非零退出，不依赖监控线程先获调度。
- 取消和发布共用只读租约检查；SQLite 错误后再次检查心跳，保留原始异常链。
- 正常 inactive 退出继续由 owner、cancel、status、lease 决定；健康心跳的 SQLite 原始错误保持同一异常对象。
- 没有新增进程或重试机制，没有调整超时、租约、预算、原生 ABI 或分析策略。

修复位于 task_heartbeat.py、window_tasks.py；新增延迟通知和健康心跳下数据库错误保留的行为测试。53 项定向验证通过后，再完成 103 模块整轮回归。契约、迁移说明、UML 权威模型及应用视图同步，生成器验证通过。

## 最终证据与边界

本轮证据目录：`G:/codrax_test/outputs/latest-build-review-20261024-01`。

- verification.json：最终全部检查通过；source-hashes.json 与 source-context-before-hashes.json 绑定固定快照及实际运行源码、测试，执行后无运行文件漂移。
- post-repair-full/pytest.xml：1278 项完整结果；resources.json：退出码 0、进程树清理确认、采样完整、无资源保护越界。
- javascript-results.json、real-comparison.json、frozen-check.json：前端、保存报告、冻结哈希结果。
- regression、full-source-context、heartbeat-red、source-context-retest、heartbeat-green：首轮失败、二轮失败、确定性复现和修复复验均原样保留。failure-investigation.json 单列分类及未复现的时限波动。
- heartbeat-repair-files.json：本次修复及契约文件哈希；原生 DLL 与构建回执保持原样。

并行变化只剩若干文档差异，已列在 verification.json；实际执行的源码和测试没有漂移。本轮没有重跑真实 SYS 批量吞吐或现场验证，不能用回归结果外推 4000 份 Trace 的性能。

本次 Python 修复尚未部署，现有服务无需回退。后续部署须将这两处宿主修改与原生库及运行清单配套核验，不能只替换 DLL。如需撤回源码修复，应只逆向撤销本次补丁并核对并行修改；原对应实现保存在统一构建 source 快照中，不能重置整棵工作树。
