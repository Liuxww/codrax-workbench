# G02-R12-WAIT-REVIEW：等待机制子包独立审查

项目`F:\Pythonproject\PerfSage`。本项由已完成R13固定审查的独立会话承接，
不是重派R12-WAIT开发；不要修改其产品/测试或自己的R13封存材料。
遵守根AGENTS、架构合同、本目录README，当前只做丢帧和应用启动。

固定输入outputs/external-cooperation/R12-WAIT/delivery.json，SHA
b7bff3af2a9c3852ed26cee58991f2517452b5167d5594a41309620d8fd828c5；
独占handoff A10-R12-WAIT-handoff.md，SHA
9df55c793193e776ba2da367ad5a9dc0069cd1b9127a94d71e137c92a1fe6121。
原作者8项metadata通过，typed/raw/保存恢复/窗口启动/成本全prepared_not_run。
领航已核32项独占制品及绑定stop；仍不是产品/原生验收。

实际实现复用LifecycleFactsSource::query_bounded→scenario_causes→
perfsage_analyze_scenarios→investigated_causes→project_native_frame_explanations；
新增unit_render_wait_chain.cpp/.h只为真实已选record追加
investigation_detail.render_wait_chain，不得按名称/时间另选记录。

审查重点：

- 已有IPC四端点/actor、锁owner/wakeup、任务五状态规则的真实生产消费是否复用；
  复用能力与新增投影分别计交付，不能把40项研究筛选计40项机制实现。
- exact record_index/线程代次/请求/事务、oneway/缺reply/缺wake/错PID/缺覆盖均保未知；
  当前投影不能声称充分反证/已确认因果，Binder service非业务叶子。
- Running/Runnable/等待、UI/RT替代责任不重叠；仅追加详情，不改变首根因/阈值/
  排序/计数/影响时长；父调用策略、半开边界与真实window/startup链保存恢复兼容。
- RenderWaitChainBudget随supplementary→scenario→Sleep递归共用，不能递归重置；
  8条/每条16KiB局部预留须有真实对象/副本/生命周期依据，并明确与既有输出和
  derived预算的关系，不能凭新独立128KiB额度认为已获授权。缺预算拒绝附加详情仍未知，
  不重试扩查询、不吞取消/内存异常。字段/contract补丁仅待核准，公共代码未合入。
- API/构建资源/包路径与实际签名可编译性；新增typed/raw测试是否能命中真正生产hook，
  启动负控不能替代正向等待真值；保存/归并/报告是否原本会裁掉该字段。

只写outputs/external-cooperation/G02-R12-WAIT-REVIEW/与
docs/agent-tasks/sprint-20261018/A16-R12-WAIT-review-handoff.md。
可执行独占纯IO/AST/补丁/metadata反例；禁止C++构建/加载旧DLL/运行原生/改服务。
新原生反例标prepared_not_run，缺陷给准确函数/输入/可达性与最小建议。
不得帮作者改规则/弱化期望，不重生冻结输出，不自动接下一任务。
交accepted_staged/revise/needs_evidence逐项裁决，按README最终密封与writer-status停写。
