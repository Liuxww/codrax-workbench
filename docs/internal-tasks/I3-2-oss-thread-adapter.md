# I3-2：扩展OSS Trace查询适配器（线程与调度）

前置：I3-1已验收。

唯一目标：增加`thread_state`查询，覆盖阻塞线程调度时长、priority、mean_supply和high_load_threads。

必须：`cpu_load`从us转ms；`mean_supply`保留0至1且仅表示Running期间供给，禁止用于Runnable分析；wakeup统计不得描述为有向唤醒链。

禁止：新增底层Trace点位；不支持字段必须返回unsupported/not_extracted。

验收：优先级翻转和CPU竞争各有一条脱敏样例；单位、空值和Top5排序有测试。
