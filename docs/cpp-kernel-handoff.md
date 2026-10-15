# C++ 调查内核交接

本轮只收尾事实交付与调查入口、遗留代码和测试引用清理、验证及本地服务切换。后续改造交给下一位维护者；不自动继续扩展。原 12 小时截止时间为北京时间 2026 年 10 月 15 日 08 时 37 分，没有重新计时。

2026-10-15 用户已重新授权继续 architecture-v1，并明确补充 P4／P5／P6 框架。当前后续可用内核为 `build/perfsage-source-session-20261015.dll`：InvestigationSource ABI 1／SleepExecution ABI 2 将线程映射与源索引登记从每次调查前移到事实代际。上文仍作为前轮交接记录保留。源会话的 23 组事实及根因对照全等，新增行为测试 7 passed；集中组合的 9 项上游旧断言失败已用固定旧 DLL 复现。

真实双 Trace 当前完成 24 结果、12 目标丢帧、5 匹配，171.749 秒；历史对照有三处已有诊断文本追加及并行功能改动的概览口径变化，其余字段类别相等，未重写基线。局部 3003 线程／100 次源准备中位 7.442→0.653 秒，不外推整任务收益。后续确认没有活跃任务、原生能力检查通过后，本地服务已启动并切换到该新库，health／新版首页通过；未启用 P4 集群运行器。下面旧 DLL 描述保留为前轮历史记录，当前部署以本段及 migration.md 为准。

## 已落地边界

- `native/trace_engine.h` 与 `native/trace_engine.cpp`：QuerySession 共享线程索引；SleepExecution ABI 1 在 C++ 内完成等待链规划、预算控制及选中上游窗口的状态、调用栈和竞争线程数值查询。结果列由 C++ 持有，通过 `perfsage_sleep_source_take_fact` 转移一次所有权。
- `src/perfsage/analysis/sleep_source.py`：注册源与线程映射，调用 `perfsage_sleep_source_execute`，接收独立结果列。Python 不再递归计算等待链或者重复运行交付范围的数值查询。
- `src/perfsage/trace_pipeline_vnext.py`：`query_snapshot` 的内部 `_native_source_batches` 接收交付事实；`_project_sleep_facts` 只补充证据身份和展示数据。旧 `_sleep_scope_facts` 已删除。未使用的 Python 聚合算法移到 `tests/sleep_aggregation_reference.py`，生产代码无法用它回退。
- Frame ABI 11 在批量帧调用中执行五类调度状态根因裁决。`rules.py` 与 `verdict_projection.py` 展示裁决，不恢复已删除的 `_analyze_running`、`_analyze_sleep` 等求解器。`paired.py` 消费双帧原始数据裁决，解释不了仍回退目标分析。

源事实交付与最终帧裁决是两个阶段的原生调用，不是完整 Trace 从解析到报告一次调用。Python 仍承担业务编排、事实标识整理、文本解释和报告发布；没有达到所有处理都在 C++ 的状态。完整 Trace 的长期会话与全外存汇总也不能据本轮交付认定完成。

## 内核及本地运行

已实际编译的 Windows 内核是 `build/perfsage-investigation-delivery-20261014.dll`。Frame ABI 为 11，MeasuredFrame 为 5，PairedFrame 为 6，QuerySession 与 SleepExecution 均为 1。`src/perfsage/vnext/doctor.py` 检查源调查执行能力。

本地控制台地址为 `http://127.0.0.1:8765/`，服务使用 `outputs/workbench-local/service` 的原有配置和数据库，解释器为 `outputs/workbench-local/venv/Scripts/python.exe`，`PYTHONPATH=src`。服务环境的 `PERFSAGE_NATIVE_LIBRARY` 和 `PERFSAGE_INTERVAL_LIBRARY` 都显式指向上述 DLL，不能误认为默认 DLL 已经同步替换。

部署源码后须重新运行 `scripts/build_vnext_native.py` 构建对应平台内核。旧 DLL 不具备新增 ABI，不能与新适配器混用。原本地重启辅助脚本是 `outputs/workbench-local/restart-chat-service.py`，它检查活跃任务、仅停止身份匹配的本项目服务，不重置工作区或账号。

## 验证记录

主链路集中验证 86 项通过，覆盖批量帧、启动双帧、上游等待链、预算、取消、查询会话和事实交付。补充修复验证 26 项通过，包括交付事实不得再次进入 Python 数值查询、双帧状态调查顺序和供给影响时长。

遗留测试整理后的广泛回归为 128 项通过、3 项失败；其中双帧测试误把 Python 展示回调顺序当作 C++ 调查顺序，已改为检查内核返回的调查顺序并通过补充验证。下列两项冻结全输出哈希仍不一致，保留原 JSON 与断言，未重新生成基线，也未隐藏失败：

- `tests/test_dependency_allocation_contracts.py::test_complete_dependency_outputs_match_pre_refactor_baseline`，首次差异为 `sleep/linux_sched_lower_number_is_higher/110/120/0`。
- `tests/test_state_decision_contracts.py::test_complete_outputs_match_pre_refactor_rules`，首次差异为 `running/paired_no_irq_increment`。

此前裁决迁移已发现解释文字变化，但以上两项完整差异尚未逐字段核对；不能断言只影响文字。退役的是切换到已删除 Python 私有求解器的比较测试；Running、IO 守恒、范围、身份及输入不变性检查保留并改为原生入口。

两份现有 QQ 音乐 Trace 的完整对比成功：24 条结果、12 条目标丢帧、5 条匹配。与 `outputs/investigation-module-final-20261014/conclusions.json` 相比，7 类分析结果与 7 类报告投影全部一致；比较器按既有约定排除目录生成的 problem ID。记录位于 `outputs/investigation-delivery-final-20261014/measurement.json`，运行目录为其下的 `20261014-223024-6dd269b4`。

本次分析及报告耗时 374.43 秒，导入 20.62 秒，采样峰值进程树 RSS 约 1.0 GiB。此前样例约 115 秒，但运行期间缓存、机器负载和 IO 条件未受控，本次没有证明端到端提速，不能给出收益百分比。此次根因计算阶段约 1.6 秒；记录中的线程名恢复累计约 66 秒、报告生成约 77 秒，解析和输入拷贝也占明显时间。4000 份效率目标没有在本地验证，由用户在正式环境执行。

## 接手注意事项

架构契约与 UML 已补充源调查交付，权威模型是 `docs/architecture-v1/uml-model.json`，本轮仅重生成 `04-kernel` 类图。当前工作区还有其他窗口的修改和提交；`window_inputs.py` 等非本轮变动必须保留，`.claude` 私人目录不要纳入提交。不提交真实 Trace、输出工作区或私人服务配置。

接手先核对上述两项历史哈希差异与正式环境效率反馈，再决定下一轮范围。不要因为哈希失败重生成冻结答案，不要重新添加已删除的 Python 计算分支，也不要把这次模块收尾等同于最初全部架构迁移目标达成。
