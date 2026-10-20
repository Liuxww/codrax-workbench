# G02-R13-REVIEW：启动私有实现的独立代码/接口审查

项目`F:\Pythonproject\PerfSage`。你是独立审查者，不是R13作者；只完成本项，
遵守本目录README全部要求。此项不代替后续真实C++构建/原生验收。

输入：原R13任务/D05/D12/D16、A11交接及
`outputs/sprint-20261018-a11/r13-closure/delivery.json`
SHA `5fe2fd1be96f829242e03c6563627cf1ab8c091a60c9a49b2bf0ade22850a616`。
完整核implementation-design、新unit_startup_observations.cpp/.h、global预付/复制排除/
构建/包资源hook、9个OH人口回归、17个附件用例及typed断言。

当前生产unit_scopes.cpp被其他会话改成与作者私有OH修复相同的后像，root未安排该CAS。
必须保留来源未归属事实，不能据文件已在就说已构建/通过；不能回滚别人源码。
用户确认仍有外部C++写入，禁止编译/加载候选/改默认库或服务。

重点核：

- 多次OnForeground仅同实际同步parent/完整launch实例去重，不能按整线程/同名/时间近吞人口。
- pre_main必须同进程/线程代次与真实创建authority；first_observed_event不是进程创建证明。
- first_present只消费已核FrameTimeline身份；绘制/提交/物理呈现/目标内容可见分开，缺事实未知。
- AMS cookie/seq/system_server代次/包名/唯一启动归属必须完整，fully-drawn缺请求关联不硬连。
- 旧首帧端点/scope/根因/统计不被附件改写；新原生字段仅事实，不冒新因果/正常结论。
- afterU02使用真实host reservation；global在复制附件前排除，不是先复制后strip；逐节点/
  字符串预缴，候选裁剪/缺数据不变正常；取消/资源异常不吞。
- legacy无附件路径与原数据一致；同unit重复/不同source冲突/保存恢复/报告只读消费真实。

可写独占静态/metadata检查与新的独立反例期望。必须逐证据区分static-proven、
prepared_not_run、actual；不要以作者测试数/自报或旧104r2 DLL代替新代码验收。
问题给精确文件/函数/输入、实际影响和最小修订建议，回原作者，不帮作者改产品或弱化测试。

只写`outputs/external-cooperation/G02-R13-REVIEW/`及
`docs/agent-tasks/sprint-20261018/A16-R13-review-handoff.md`，不写A11/A16主handoff。
最终密封裁决accepted_staged/revise/needs_evidence、逐项证据/边界与后续实际原生命令。
