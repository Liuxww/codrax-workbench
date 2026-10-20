# V03-PREP：单机租用槽位与来源准备专项

项目`F:\Pythonproject\PerfSage`。遵守本目录README；只做V03提前开发子集。
V01仍是V03正式性能验收前置，不新增workers概念或分布式能力。

实际入口：native/unit_sources.cpp::load_sources，
src/perfsage/vnext/case_scheduler.py::prepared_batches，
source_preparation.py::prepare_sources/release_sources与
workbench/worker_capacity.py::allocated_workers/worker_demand。
读D17/当前租用装配，列实际execution_slots流向、来源内存准入和失败释放点。

私有候选只解决已租容量内来源准备并行或闲置许可归还；先选择有证据的最小一种。
单元的目标/基线/用例不能拆乱；source/错误输出保序、取消排空、失败释放、
任务worker总上限和冻结内存/调查预算不变。不接版本下载、双管道或新调度服务。
计算留C++，Python只容量生命周期；不通过Python并发执行内核分析决策。

只写outputs/external-cooperation/V03-PREP/与
docs/agent-tasks/sprint-20261018/A02-V03-PREP-handoff.md。
load_sources函数体和上述Python函数仅staged镜像精确补丁，不改生产或公共头。
不改fact_store/SourceQueryGeneration/归并函数；资源公共装配交原owner合并。
独占测试tests/test_source_capacity_v03_external.py与typed对应，覆盖成功/失败/
取消排空/输出保序/许可不泄漏；纯Python生命周期测试可执行，原生测试仅准备。

交真实调用候选、输入输出与异常、容量算式/高水位、前后像和可复现性能命令。
禁止构建/旧DLL替代验证/放宽资源上限；最终提速与等价等V01及集中原生验收。
密封delivery.json与handoff后停止。
