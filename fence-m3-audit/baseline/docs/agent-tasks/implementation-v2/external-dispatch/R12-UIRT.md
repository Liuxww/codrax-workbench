# R12-UIRT：绘制触发、UI/RT工作与交接

项目`F:\Pythonproject\PerfSage`。只执行本任务，并遵守本目录README的全部要求。
这是原R12的独立计算子包，不是另做一套分析引擎。

输入：work-items.md R12，D05/D12/D16，U01与U02实际接口；K01覆盖矩阵、
reviewed_research_intake中已审条目、原A10交接；M03与U02已经验收的接口。
先按固定proposal/topic与当前代码映射逐项列出可观测缺口，再实施。

职责限定：绘制触发/帧前工作、应用UI工作、UI→RenderThread交接及相关工作解释。
调度/IPC/同步等待由R12-WAIT负责。RS2已有列表、图像、IO、buffer方案不重写。
不接RP25原始点位存储/cache，不接操作响应慢。

独占实现目标建议`native/unit_render_ui_rt.cpp/.h`，只写私有staged镜像；独占测试
`tests/test_native_render_ui_rt_r12.py`及相应typed测试。若已有同名文件，先记录冲突交领航，不覆盖。
公共`analysis_unit*、unit_business*、unit_investigation*、unit_work_evidence*、
fact_store*、unit_sources*、注册/包资源`只给精确补丁，不直接写。

复用现有ScopeEvidence/工作证据/责任替换，不新增解析/复制整Trace/扩大查询预算。
postAndWait期间主线程sleep不能与RT实际执行双算。不能拿父节点墙钟或宽泛layout描述
替代解释；追加解释须有当前scope内影响时长及既有门槛，不改变原首根因/统计。
方法/版本/不可观测条件明确；没有事实的机制给精确缺口，不硬写正判。

交付多个已核可观测机制的真实接线与正反例，不能只添加一个needs_context代表整包。
先把机制→函数/字段/事件/排除条件列入局部设计；无已接受依据的提案不擅自晋升。
准备普通/窗口实际原生输入、跨线程责任、正常反例、缺调度/缺交接、预算/取消及保存读回检查。
新CPP/H必须提供build_native.py和pyproject原生资源登记补丁。

只写`outputs/external-cooperation/R12-UIRT/`和
`docs/agent-tasks/sprint-20261018/A10-R12-UIRT-handoff.md`。
最终回复任务ID、实现文件、实际hook、已执行/未执行检查、未解决接口；不要自行构建或开展下一项。
