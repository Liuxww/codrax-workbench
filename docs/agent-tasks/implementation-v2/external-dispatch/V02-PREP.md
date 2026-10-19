# V02-PREP：索引峰值专项候选

项目`F:\Pythonproject\PerfSage`。完整遵守本目录README；只做本子任务。
这是V02可提前的独立开发入口，不代表V01完成或V02正式验收放行。

输入：AGENTS、D17、work-items V01/V02、A01/V02现有handoff及ledger。
实际热点`native/unit_investigation.cpp::SourceQueryGeneration`构造中
`packed_states/state_tids/state_ptrs/lengths`及StateAxes注册、IO索引初始化。
先固定函数前像、事实列所有权、查询消费者、异常和取消语义，确认热点后才改。

只做这个构造器与直接索引生命周期的私有镜像候选和独占测试；不改load_sources、
Store读写、reduce_receipts、业务根因、全局预算、解析白名单或公共ABI。
借用数据生命周期须覆盖全部查询；延迟索引只建一次，失败/取消不发布半成品。
不能为少占内存丢事实、改查询顺序或增加重复查询。

独占`outputs/external-cooperation/V02-PREP/`与
`docs/agent-tasks/sprint-20261018/A01-V02-PREP-handoff.md`。
实现放staged/native/unit_investigation.cpp，精确标记函数补丁；测试建议
tests/native_index_generation_v02_external.cpp、tests/test_index_generation_v02_external.py。
公共头/注册只提最小补丁给铸核。禁止直接写生产、构建或替换DLL。

交实际可编译候选、生命周期/调用路径、独立正反例、前后复制量/复杂度和测量命令。
只允许无构建检查；实际USS/耗时/原生等价未执行写prepared_not_run。
V01数据与源码稳定后由总控安排同输入对照，不把静态少复制当已提速。

密封delivery.json及独占handoff后停止；不自动开展V02其他职责。
