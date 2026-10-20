# R12-WAIT：绘制相关调度、IPC与同步等待

项目`F:\Pythonproject\PerfSage`。只执行本任务，并遵守本目录README的全部要求。
这是原R12独立子包，不覆盖R12-UIRT的触发/绘制工作逻辑。

输入：work-items.md R12，D05/D12/D16，U01/U02、现有等待图/调度/唤醒/IPC事实；
已接受研究及K01映射，原A10/RS2交接。先核现有机制/证据，避免复制已实现规则。

职责限定：可影响丢帧或启动的调度等待、IPC/同步依赖及阻塞方工作解释。
UI/RT自身工作/交接由R12-UIRT负责；RS2的列表/图片/IO/buffer方案与原始点位/cache不接管。
不新增操作响应慢业务、不修改模型/外部应用。

独占目标建议`native/unit_render_wait_chain.cpp/.h`及
`tests/test_native_render_wait_chain_r12.py`/typed测试，放私有staged镜像。
公共根因、取证、事实、索引与注册源码只交精确patch，不直接改。

必须沿已核同一请求/事务/任务/线程生命周期连接，不以同名或时间接近强连；
binder transaction不能当最终业务叶子，复用已实现父节点策略。
Running CPU、Runnable和等待分开，不以长墙钟判高负载；不重复计UI/RT重叠责任。
反证须针对该机制的充分检查，其他机制成立不排除本机制；缺边/缺覆盖/预算耗尽保持未知。
追加结论复用既有影响时长准入、canonical名称和首根因约束，不另建求解器。

交多个已接受且可观测机制的实际输入/消费/追加解释/保存hook，正常反例、错误事务/
线程代次、缺唤醒、部分取证、取消/预算均有独占原生预备检查。局部成本给有界查询/
驻留的实际算法边界，不做全量两两或重复构建索引；原生执行等集中窗口。
新CPP/H附正式构建和安装资源登记补丁。

只写`outputs/external-cooperation/R12-WAIT/`和
`docs/agent-tasks/sprint-20261018/A10-R12-WAIT-handoff.md`。
最终回复任务ID、实现文件、实际hook、已执行/未执行检查、未解决接口；不自派下项。
