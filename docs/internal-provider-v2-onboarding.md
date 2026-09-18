# 新Provider接口：分阶段适配与验收

只适配新入口，不修改旧生产流程。字段、单位及返回结构以[新接口契约](provider-contract-v2-draft.md)为准。公开零参数工厂create_provider()，返回同一Provider对象；该对象读取内部配置选择数据范围，PerfSage不接收版本、日期、设备或测试模型。

每阶段通过固定测试并用真实数据核对后再进入下一阶段。禁止修改测试、阈值或填充模拟数据来过验收；外部合成测试不能代替内部真实取证。字段来源不明必须问用户，不能返回空数据掩盖失败。

## 强制执行规则：每个接口逐一与用户对齐

V1～V4只是验收分组，不是一次实现一组接口的授权。**每次只推进一个接口，先确认适配方法，再编码，再真实验收；用户明确确认当前接口完成后，才进入下一个。** 不得一次列出所有接口的问题让用户批量回答，不得因为契约字段已确定就跳过真实来源确认。

对每个接口执行以下流程，已有实现也必须按此核验，但不要重写已确认正确的代码：

1. **只读定位**：查阅现有内部代码，找到候选查询、转换或提取函数；没有证据时说明未找到，不编造函数名，不先写实现。
2. **与用户确认适配方法**：展示当前接口的一份简短方案：真实模块/函数、调用参数从哪里取、现有返回结构、每个返回字段的来源及单位、需要的最小转换。只询问当前接口的不确定点，按用户指导修正。
3. **等待确认再实现**：用户明确同意当前调用方式和字段映射后，只修改当前接口及其必要的局部测试。不得顺带实现下一接口；来源未知的字段不能先填None、0、空表或样例值以求跑通。契约明确允许缺失的可选字段，也应先说明真实不可用情况。
4. **真实数据核验**：使用用户确认的真实数据范围调用接口，对照已有工具/查询结果核对身份、归属、数量和单位。模拟测试可以验证程序边界，但不能代替真实验收。后续接口尚未适配时只做当前接口局部测试，不用假Provider或空实现凑齐全流程。
5. **提交结果并等待验收**：说明实际调用位置、完成的映射、真实样本范围、对账结果、测试命令/退出码和未覆盖项。询问用户是否确认该接口完成；未确认、出现差异或验证失败时停在当前接口，不进入下一接口。

每次开始对齐时采用下面的简短表达，而不是泛泛询问“能否提供数据”：

> 当前只适配 `<接口名>`，用途是 `<用途>`。我查到候选实现 `<真实模块/函数或未找到>`，准备按 `<参数来源与调用方式>` 调用；返回字段按 `<来源字段→契约字段及单位>` 映射。当前需要你确认的是 `<本接口的具体疑点>`。确认前我不修改该接口。

在内网维护逐接口验收记录：接口名、来源已确认、映射已确认、实现状态、真实验证结果、用户验收结论、待解决事项。真实模块位置、数据库字段映射及样本信息只保留在内网，不回传或提交到外部仓库。记录本身不等于测试通过，不预填“已确认”。若后续改变已确认的来源、单位或映射，重新与用户对齐该接口，不擅自修正含义。

### 逐接口推进顺序

| 顺序 | 接口 | 当前接口需要对齐的重点 |
| --- | --- | --- |
| 0 | `create_provider()` | 内部配置如何加载，现有对象如何复用；不重新实现配置系统。 |
| 1 | `list_applications()` | 应用目录真实来源、应用名称口径。 |
| 2 | `list_operations()` | 用例、执行批次、操作标识与顺序、类型及时间单位。 |
| 3 | `load_jank_frames()` | 丢帧表真实查询、跨应用保留、OSS结论、调度数据和原始载荷来源。 |
| 4 | `load_frames()` | 全量帧轻量查询、主/渲染线程字段、送显含义、与丢帧表身份一致。 |
| 5 | `load_events()` | 已合并交互与生命周期数据、事件类型映射、归属和时间基准。 |
| 6 | `load_function_statistics()` | 已有混合函数统计来源、次数和总耗时/Running单位，不强拆线程。 |
| 7 | `load_blocking_thread_statistics()` | 已混合去重的阻塞统计来源、时长口径及附属原始载荷，不假定有线程ID。 |
| 8 | `convert_caller_data()` | 复用真实转换逻辑，原始值到caller_name/duration_us。 |
| 9 | `convert_io_file_data()` | 文件名称及计次含义，不把出现次数猜成实际磁盘IO次数。 |
| 10 | `convert_high_load_threads()` | 身份字段、cgroup、优先级方向、等效大核负载及单位。 |
| 11 | `extract_frame_facts()` | 帧定位与两线程关联、函数树/唤醒树真实提取、节点时间语义、失败行为。 |
| 12 | `extract_thread_interval_facts()` | 指定线程及区间如何提取真实调用树，不从累计时长倒推区间。 |

完成0～5后做V1联合核验；完成6～10后做V2联合核验；完成11～12后做V3联合核验。联合核验不替代逐接口确认。全部接口验收后才进行V4端到端报告验收。

## V1：目录和基础表

实现list_applications、list_operations、load_frames、load_jank_frames、load_events。数据库表直接返回DataFrame，空表保留约定列；事件混合返回，不加类型查询参数。按用例和执行批次查询所有应用，不按应用筛除帧。帧按同侧operation_id关联目录，关联失败不得按名称或时间猜测。

建立ProviderSession(provider)，调用list_applications、list_operations、load_case。load_case单组设置mode='optimization'，两组设置mode='difference'。确认重复调用命中本次内存缓存。

验收：选真实用例，核对两侧每次执行的全量帧数、丢帧数及实际应用分布；逐帧对账trace_id/frame_id与operation_id。保留用例中其他应用的帧。未丢帧无需caller、IO文件、优先级或OSS结论。提供真实接口位置及对账记录，敏感数据留在内网。

## V2：统计和按需转换

实现load_function_statistics、load_blocking_thread_statistics和三个convert方法。函数统计为混合表，不要求thread_role/function_tag；阻塞统计为已去重混合表，不要求线程ID。

原始载荷列：丢帧表caller_data、io_file_data、high_load_thread_data；阻塞统计表caller_data、io_file_data。不要加载时批量转换。用ProviderSession.convert(kind, raw_value)验证，kind为caller、io_file、high_load_threads。只传原始值，返回DataFrame。cpu_load是等效大核运行时长毫秒，允许大于帧长；priority超过100不能删除整条线程。

验收：用真实非空记录与原工具逐项核对转换后的名称、次数、时长和单位；另用真实空结果检验空表。未调用convert前不得转换，再次转换同一载荷应命中缓存。不得硬编码空表代替未实现方法。

## V3：按帧和按线程区间取证

实现extract_frame_facts，自动关联主线程和RenderThread，返回各自函数树及帧唤醒树。阻塞树节点不嵌套调用树。实现extract_thread_interval_facts，按指定线程和区间返回函数树；外层回传trace_id、thread_id、start_time_us、end_time_us及function_trees。

用ProviderSession.extract_frame和extract_thread调用即可，内部不实现旧query_batch或节点ID生成。节点起止与持续时间使用微秒，五类状态时长使用毫秒。确实无节点返回空列表，提取失败抛异常，不伪装为空结果。

验收：真实丢帧、匹配到的未丢帧各选一帧核对；从真实唤醒树选一个阻塞节点，按其ID与区间提取调用栈，核对属于同一线程同一区间；再选真实高负载线程验证区间取证。两个树查询应复用一次按帧提取，不能把调度累计值拼成有先后顺序的片段。

## V4：运行报告并核验覆盖

固定回归：

```text
python -m pytest tests/test_provider_v2.py tests/test_progressive_facts.py tests/test_case_analysis_batch.py -q
```

真实Provider：

```text
python scripts/run_live_case_analysis.py --provider-root "<模块所在目录>" --module "<适配模块名>" --workers 1
```

接口稳定后可省略workers参数，默认8。无需应用/用例过滤或dataset-id。auto模式下，操作目录含baseline键即按两组处理；单组省略该键，或明确传--mode optimization。查询失败不能伪装为单组模式。模块必须提供create_provider()；没有demo回退，不调用Codrax或LLM。

结果位于outputs/live_case_analysis/本次运行标识/report.html。每个用例内部保存阶段报告及acceptance.json；入口目录逐用例更新索引，单用例失败不删除已完成报告。检查控制台provider_call、provider_scope、provider_contract和case_batch日志，日志给出接口、对象范围及字段规则，原始载荷不打印。

验收同时满足：真实源数据对账、阶段文件存在、每用例acceptance.json为PASS、目标丢帧身份无遗漏无重复。PASS仅证明结构与覆盖，不证明根因准确性；未解释问题保留为现象。

## 当前边界

- 转换接口和线程区间提取已可独立调用、测试；自动分析节点尚未全面使用这些能力，不能宣称已经自动检查所有caller、IO文件和高负载线程调用栈。
- 新入口复用现有分析器及独立分阶段报告，不替换旧六页生产报告。
- 未验证真实内网数据，完成上述验收后才能认为适配完成。
- 内部工程主导的既有生产报告接口保留。PerfSage主导分析只有run_live_case_analysis.py一个正式入口，使用create_provider()；该脚本旧版的两个工厂、dataset-id等参数已被替换，不再作为另一套启动方式。
