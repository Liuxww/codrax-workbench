# C/S/F 点位不参与函数根因

2026-10-05 按用户要求修正业务判定。C 是计数器事件，S/F 是异步生命周期；其跨度不能当成当前线程同步函数的执行或阻塞耗时。共享 `trace_markers` 按解析器语义字段及兼容 `print C/S/F`、`C/S/F|...` 名称识别，原始事实仍保留。调度、频率和资源事实的既有取证不改变。

普通帧、操作及 Fence 使用的共享函数规则排除这些点位；独占耗时计算不会扣除标记跨度，但仍扣除标记包装下的真实同步子调用。阻塞函数、Java 锁竞争、启动特征/时间预算和候选分组同样过滤。只有标记而无同步函数证据时保持证据不足，不变成正常或已解释；缺少函数名的阻塞关系仍可以按有效调度事实调查。

函数核算模块保持无查询/决策依赖，由根因规则传入窄的调用资格判断。兼容 `local_trace` 的原有导入接口；各入口共用同一语义判断，不在报告层删除错误结论。

查询版本为 `trace-query/15-non-stack-marker-exclusion`，根因缓存版本为 `deterministic-investigation/32-non-stack-marker-exclusion`；启动完成记录身份包含新的标记策略版本。旧原始事实可以读取，旧查询、根因缓存和启动完成记录不会直接作为本版判定重放。旧报告不自动改写，需要重新分析生成；若旧首因来自 C/S/F，新的首因会改为真实同步函数或证据不足，其确认影响统计随新结果重新计算。无这些点位的根因名称和顺序保持不变。

复现命令（仓库根目录，Python/pytest 既有环境）：

```powershell
python -m pytest -q tests/test_non_stack_root_exclusion.py tests/test_function_frame_contracts.py tests/test_sleep_blocked_function.py tests/test_state_decision_contracts.py tests/test_local_trace.py tests/test_network_analysis.py tests/test_startup_analysis.py tests/test_startup_checkpoint.py --tb=short --junitxml=outputs/current-quality/non-stack-roots.xml
python -m pytest -q tests/test_vnext_frame_mechanisms.py tests/test_vnext_window_analysis.py tests/test_startup_wait_analysis.py --tb=short --junitxml=outputs/current-quality/non-stack-entrypoints.xml
python outputs/current-quality/audit-marker-free-golden.py
```

第一组为 128 passed、1 failed，第二组入口回归为 100 passed。新增 19 项点位行为测试全部通过，包括 C/S/F 名称/语义字段、异步解析、暖缓存 JSON 重放、真实子调用、只有标记的未知结果、旧阻塞名称/身份和启动特征。唯一失败为既有 `test_complete_outputs_match_pre_refactor_rules`：冻结摘要缺少此前增加的 `blocked_function_id: null`。审计全部 24 个无标记样例，关闭本次过滤没有任何输出差异；仅省略该旧摘要缺失的字段后全部匹配。审计只读取冻结摘要，没有更新它。产物为 `outputs/current-quality/non-stack-roots.log`、XML 和 `marker-free-golden-audit.json`；额外入口回归见 `non-stack-entrypoints.log`/XML。本批未使用私人 Trace 或真实模型。
