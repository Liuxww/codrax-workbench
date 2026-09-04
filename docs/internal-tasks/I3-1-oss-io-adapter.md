# I3-1：实现最小OSS Trace查询适配器（仅IO）

前置：I2-2已验收。

唯一目标：用现有OSS单帧Snapshot包装`TraceContextProvider`，只实现`io`事实的`aggregate by path`查询。

必须：读取PerfSage的`TraceQuery/TraceQueryResult`契约；支持`available/empty/unsupported/not_extracted/error`；返回fact_id、来源、单位、提取器版本和帧范围；同一Snapshot不重复解析。

禁止：重写OSS解析、使用eval、把unsupported伪装为空数组。

验收：至少5个单测覆盖五态；同一查询指纹只触发一次底层读取；真实脱敏IO样例能返回毫秒/次数单位。
