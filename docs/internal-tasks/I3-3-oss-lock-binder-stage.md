# I3-3：扩展OSS Trace查询适配器（锁、Binder、函数、阶段）

前置：I3-2已验收。

唯一目标：在既有Snapshot上增加`lock`、`binder`、`function`、`render_stage`四类只读查询。

必须：返回`available/empty/unsupported/not_extracted/error`五态；仅`empty`表达确认不存在；函数只能来自已有`frame_func_info`，阻塞线程执行函数不可虚构。

禁止：新增底层Trace解析点位；从线程名推测Binder语义；把统计数据描述为时序关系。

验收：每种操作各一条脱敏样例和单元测试；未知字段返回`unsupported`或`not_extracted`而不是空数组。
