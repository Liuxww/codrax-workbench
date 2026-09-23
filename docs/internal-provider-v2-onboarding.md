# 新Provider接口：分阶段适配与验收

只适配新入口，不修改旧生产流程。字段、单位及返回结构以[新接口契约](provider-contract-v2-draft.md)为准。公开零参数工厂create_provider()，返回同一Provider对象；该对象读取内部配置选择数据范围，PerfSage不接收版本、日期、设备或测试模型。

每阶段通过固定测试并用真实数据核对后再进入下一阶段。禁止修改测试、阈值或填充模拟数据来过验收；外部合成测试不能代替内部真实取证。字段来源不明必须问用户，不能返回空数据掩盖失败。

## 强制执行规则：每个接口逐一与用户对齐

### 增量适配：时间轴打开 Trace

复用 `load_frames` 返回行中的可选 `trace_url`，无需新增接口或改变入参。请在内部定位现有 Trace 查看器的真实 HTTP(S) 链接来源，为目标、基线全量帧涉及的每个可打开 Trace 返回链接，同侧同用例同执行同 Trace 至少一行提供即可。不能只覆盖丢帧或已匹配基线帧，因为时间轴可能包含多个 Trace 及无丢帧的基线 Trace。

验收：同次执行含多个 Trace 时全部出现在列表中；目标与基线分开；不同执行不串链接；同 Trace 多帧只显示一个入口；合并的操作片段保留所有涉及的 Trace；缺失链接不造值且不阻断分析。旧丢帧表链接可回退复用。此次仅扩展链接透传，不改变取证定位、帧统计或树提取接口。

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

list_operations无需返回operation_type，也不需要适配端转换类型。PerfSage根据合并修正后的operation_name推断类型；名称不明确或包含无法区分主次的多个动作时保留unknown。start/resume/pause/stop仍是事件而非操作类型。旧适配返回的类型仅保留作追溯，不覆盖名称推断结果。

操作修正在 PerfSage 收到完整 `list_operations()` 返回后执行，不由适配端分批过滤或预合并。两侧分别按同一 `test_case_name`、`test_case_execution_id` 处理：名称取 `&` 分隔的最后一段并去除首尾空白；同名的所有片段共用一个逻辑操作和序号，无论原始 ID、前缀、出现位置是否不同。连续 unknown/unmatched 片段的前后正常名称相同时并入该操作；前后名称不同则保留过渡片段，不强行归属，也不合并两端。全量帧、丢帧和事件通过原始 `operation_id` 继承修正后的名称、序号、类型及逻辑操作时间范围。原始 ID 和片段时间由 PerfSage 保留，无新增必传字段。逻辑时长取片段时间并集，不能把片段之间其他操作的耗时算进去。

list_operations同时返回cur_page和next_page。与用户确认这两列的真实来源及含义，未切换页面时两者相同，提取失败不补造页面。只提供cur_page，不额外适配旧模型的current_page字段；映射由PerfSage完成。验收时核对两侧各操作的页面值，并确认帧通过operation_id继承正确的页面信息。

RenderThread供给字段render_mean_cpu_supply暂不启用，允许不传或留空。当前源数据的0不能解释为供给不足；新接入层忽略该字段，不使用主线程供给代替。主线程供给及两线程的调度状态时长照常返回。

建立ProviderSession(provider)，调用list_applications、list_operations、load_case。load_case单组设置mode='optimization'，两组设置mode='difference'。确认重复调用命中本次内存缓存。

验收：选真实用例，核对两侧每次执行的全量帧数、丢帧数及实际应用分布；逐帧对账trace_id/frame_id与operation_id。保留用例中其他应用的帧。未丢帧无需caller、IO文件、优先级或OSS结论。提供真实接口位置及对账记录，敏感数据留在内网。

## V2：统计和按需转换

实现load_function_statistics、load_blocking_thread_statistics和三个convert方法。函数统计为混合表，不要求thread_role/function_tag；阻塞统计为已去重混合表，不要求线程ID。

原始载荷列：丢帧表caller_data、io_file_data、high_load_thread_data；阻塞统计表caller_data、io_file_data。不要加载时批量转换。用ProviderSession.convert(kind, raw_value)验证，kind为caller、io_file、high_load_threads。只传原始值，返回DataFrame。cpu_load是等效大核运行时长毫秒，允许大于帧长；priority超过100不能删除整条线程。

阻塞统计表的 `io_file_data` 属于该行阻塞线程。PerfSage 在消费已选帧的阻塞统计时调用同一个 `convert_io_file_data(raw_value)`，保留线程归属后再用于分析，不解析或展示原始载荷，不与帧级 IO 重复累计。转换失败仅使该线程文件明细不可用，调度统计仍保留；失败的转换结果不缓存为成功，下次运行重试。无需新增接口或提前转换整张表。

验收：用真实非空记录与原工具逐项核对转换后的名称、次数、时长和单位；另用真实空结果检验空表。未调用convert前不得转换，再次转换同一载荷应命中缓存。不得硬编码空表代替未实现方法。

## V3：按帧和按线程区间取证

实现extract_frame_facts，自动关联主线程和RenderThread，返回各自函数树及帧唤醒树。阻塞树节点不嵌套调用树。实现extract_thread_interval_facts，按指定线程和区间返回函数树；外层回传trace_id、thread_id、start_time_us、end_time_us及function_trees。

用ProviderSession.extract_frame和extract_thread调用即可，内部不实现旧query_batch或节点ID生成。节点起止与持续时间使用微秒，五类状态时长使用毫秒。确实无节点返回空列表，提取失败抛异常，不伪装为空结果。

验收：真实丢帧、匹配到的未丢帧各选一帧核对；从真实唤醒树选一个阻塞节点，按其ID与区间提取调用栈，核对属于同一线程同一区间；再选真实高负载线程验证区间取证。两个树查询应复用一次按帧提取，不能把调度累计值拼成有先后顺序的片段。

## V4：运行报告并核验覆盖

### V3增量：同Trace批量提取与解析会话复用

先与用户确认底层是否能一次打开Trace后处理多个帧，并定位真实加载、查询、释放函数；不要猜测OSS存在批量API。随后适配 `extract_frame_facts_batch(side, trace_id, frame_ids)`，返回每帧一个既有事实对象，结构见接口契约。单帧接口可保留兼容，不改变树字段。

线程区间也支持可选批量方法 `extract_thread_interval_facts_batch(side, trace_id, intervals)`：每项 interval 是 `thread_id/start_time_us/end_time_us`，返回每区间一个原有单区间事实对象，完整定义见 [线程区间批量契约](provider-contract-v2-draft.md#同一-trace-的线程区间批量提取可选增量优先使用)。两个批量方法分别逐项确认和适配，不改变旧方法。PerfSage 已在实际线程深入分析路径收集本轮请求，同侧同 Trace 一起提交、不同 Trace 并行；不只是提供一个未接线的方法。

真实验收：选同一Trace至少三帧，同时请求函数树及唤醒树，确认一次批量调用、一次底层加载；逐帧与原工具核对。再次查询这些帧应命中PerfSage事实缓存；增加一帧只提交新增帧，并验证底层解析会话复用。目标/基线同名Trace不能混用。人为模拟失败仅用于外部测试，内网验收使用真实失败记录并确认报错不填空、不污染成功缓存。不要为了通过验收篡改测试或伪造加载次数。

日志关注 `stage=trace_batch` 的 requested_frames/cached_frames/extraction_frames，以及 `provider_call method=extract_frame_facts_batch` 和心跳。底层实际打开次数需由适配层记录，不能只凭PerfSage接口调用次数宣称Trace仅解析一次。后续决策的按线程区间查询也复用同一解析会话，明确并发保护、内存上限和释放时机。

线程区间增量验收：同 Trace 选两个线程及同线程的两个不同区间，与逐条真实结果对账；输入重复区间只提取一次，重叠区间仍分别返回，顺序变化不影响关联。确认同 Trace 一次底层加载，不同 Trace 能并行，目标/基线同名 Trace 不串用，并发不超过原有全局上限。再次查询命中缓存，新增区间只提交新增项。日志看 `provider_request` 中 `extract_thread_interval_facts_batch` 的实际 intervals，以及 `stage=trace_cache kind=thread` 的 `requested_intervals/memory_hits/disk_hits/extraction_intervals`；缺少批量方法时使用旧接口，记录 `legacy_single_interval_fallback`，不要宣称已实现批量解析。批次失败不自动重新逐条提取，成功缓存保留，未成功项可重跑。

### 成功帧事实持久缓存：重跑不重复取证

线程区间唤醒树增量需逐项与用户确认真实获取方式：单条及批量结果增加 `wakeup_trees`，复用帧取证的树形结构，但根节点是请求线程及完整请求范围。参见 [增量契约](provider-contract-v2-draft.md#线程区间唤醒树增量启动与帧深入分析共用) 和 [样例](../examples/provider_thread_interval_facts_example.json)。不得用测试样例、固定空树通过验收。

真实验收至少覆盖：无阻塞的根节点空 children；多个阻塞点；同线程重复阻塞；多级链；不同线程和不同区间混合批次；累计状态缺失不补零；失败不伪造空结果。逐项对照原工具的线程、阻塞起点和时长。旧缓存缺少唤醒树时会提示 `WAKEUP_TREES_MISSING`，需定向失效旧线程缓存再验证新返回；缺失只兼容旧调用，不代表增量验收通过。无需新增调度切换起止时间字段。

在 PerfSage 的 `config/perfsage.local.json` 中增加以下独立配置段，保留原有其他配置；将示例值换成 Provider 当前实际数据范围的版本和测试日期：

```json
{
  "trace_fact_cache": {
    "directory": "cache/trace-facts",
    "target": {"test_version": "目标实际版本", "test_date": "2026-09-22"},
    "baseline": {"test_version": "基线实际版本", "test_date": "2026-09-21"}
  }
}
```

- 缓存身份为侧别、`test_version`、`test_date`、`trace_id`、原始 `frame_id`；名称精确区分，版本/日期变化必须同步配置。提供方已确认这组身份可唯一确定帧，不能在同一身份下替换 Trace 内容。日期作为标识原样使用，不由 PerfSage 根据文件修改时间猜测。
- 单组数据只配置 target；对比数据分别配置两侧。此配置只用于缓存隔离，不改变 Provider 内部的数据查询范围，也不新增接口入参或返回字段。
- 原始函数树、唤醒树等成功帧事实校验后立即落盘，不等待报告完成。重跑同一用例、切换阶段或修改上层分析逻辑，均可复用事实并重新分析，不直接沿用旧结论。仅新增帧会再次提取；线程区间事实按相同线程及精确时间范围单独缓存。
- 缺少某一侧的版本或日期时，该侧降为本轮缓存并打印 `status=run_only`，不阻止报告，但不能跨运行复用。未配置 directory 时，使用 `--output` 根目录下的 `trace_fact_cache/`；配置中的相对路径相对于 PerfSage 项目根目录。目录应位于可靠本地磁盘，工作进程共享此目录，不建议放不支持文件锁的网络存储。
- 同一用例内不同分析步骤及同数据重跑是主要复用场景，不假设不同用例共享帧。文件锁防止并发的同身份请求重复提取；持锁进程退出后系统释放锁。等待有心跳，默认最长等待 30 分钟，超时记录失败，不私自另发一份重复解析请求。
- 失败或不合约的结果不写成成功缓存；后续重跑仍会重试。成功且确实无节点的结果可缓存。损坏缓存会记录异常并重新取证；丢失、损坏或尚未落盘的数据无法承诺不再提取。
- `stage=trace_cache` 输出每批 `requested_frames / memory_hits / disk_hits / extraction_frames`。命中示例：`requested_frames=20 memory_hits=0 disk_hits=20 extraction_frames=0`，这批不会调用帧提取接口。运行目录的 `trace_cache.json` 和最终返回的 `trace_cache` 记录实际路径及来源身份。
- 默认不自动清理成功缓存。若修复了提供方提取逻辑，导致同一帧的原始事实需要重新提取，应明确清理受影响的事实缓存；仅更新分析逻辑不需要清理。

内部验收：用同一配置和真实小用例运行两次，第二次确认帧提取接口调用数为零（前提是没有新增取证帧/区间），报告仍重新计算；新增帧只提取新增项。分别改变版本、日期，验证不会命中原缓存。不要通过填错版本/日期来强行复用。

固定回归：

```text
python -m pytest tests/test_provider_v2.py tests/test_progressive_facts.py tests/test_case_analysis_batch.py -q
python -m pytest tests/test_thread_interval_batch.py tests/test_trace_fact_cache.py tests/test_provider_trace_parallel.py tests/test_thread_work_followup.py -q
```

真实Provider：

```text
python scripts/run_live_case_analysis.py --provider-root "<模块所在目录>" --module "<适配模块名>" --workers 1
```

接口稳定后可省略workers参数，默认8。不传用例筛选时分析配置范围内全部用例；可用下述 `--test-case-name` 只运行一个用例，无需应用过滤或dataset-id。auto模式下，操作目录含baseline键即按两组处理；单组省略该键，或明确传--mode optimization。查询失败不能伪装为单组模式。模块必须提供create_provider()；没有demo回退，不调用Codrax或LLM。

### 可选用例筛选

在正式入口追加一个 `--test-case-name "用例名称"`，按操作目录中的 `test_case_name` 精确匹配，可与阶段及并发参数一起使用：

```text
python scripts/run_live_case_analysis.py --provider-root "<模块所在目录>" --module "<适配模块名>" --test-case-name "用例名称" --stage first --workers 1
```

Python 调用对应 `run(provider, output, test_case_name="用例名称", stage="first")`；`test_case_name=None` 或省略该参数时保持全部用例。指定名称未命中时立即报错，不回退到全量分析。

筛选由 PerfSage 入口完成，不改变 `create_provider()` 或任何 Provider 方法签名，内部无需新增适配。`list_applications()` 和 `list_operations()` 仍枚举配置范围内的全目录；入口随后在 `load_jank_frames()`、`load_frames()` 前筛选，只加载所选用例的帧、事件及后续取证数据。所选用例的全部执行、目标/基线及跨应用帧都保留，不按执行批次或应用进一步缩减。

### 多核服务器并行运行

已完成接入、准备启用并行提速时，将 [内部 Agent 并发兼容性检查提示词](internal-provider-performance-check-prompt.md) 交给适配 Agent，逐项检查，不重新适配全部字段。

旧命令继续使用线程模式，不会把现有 provider 对象传入子进程。先按上述提示词完成串行与低并发的真实小样本对账；通过并获得用户批准后，64 核、128 GB 服务器可使用下面的配置，阶段仍按需要选择：

```text
python scripts/run_live_case_analysis.py --provider-root "<模块所在目录>" --module "<适配模块名>" --stage first --case-executor process --case-workers 8 --workers 16
```

- `--case-executor process`：用例在独立进程中分析，Python 的匹配/扫描可以利用多核。每个工作进程通过原有零参数 `create_provider()` 创建自己的实例与连接，不要求新接口，不复制父进程数据库连接。工厂必须可重复创建，读取同一份稳定配置；不要在工厂内自动清空共享目录或启动整套分析。
- `--case-workers 8`：最多同时加载、分析 8 个用例。确认实际内存、数据库连接和 Trace 解析开销后可增加至 16；不要仅按 CPU 核数把所有用例一次加载。
- `--workers 16`：所有用例共享最多 16 个并发取证调用（整帧 Trace、线程区间、函数/阻塞统计），不是每用例再各开 16 个实际查询。同 Trace 仍批量查询、成功事实缓存复用；不同 Trace 可以并行。
- 保留 `--case-executor thread --case-workers 1 --workers 1` 用于兼容性排查。这里的并发数是 PerfSage 的调用上限，不包含 provider 自己额外启动的线程/进程；如底层解析会开很多线程，需共同控制总量。
- 数据库统计使用原有 `frames=[...]` 参数每批最多 128 帧。批量出错则有界逐帧补查；返回遗漏某帧时先单独确认，不将适配端仅处理第一条造成的遗漏当成空结果。无新字段或新接口。
- 进度完成行提供 `load_seconds / prepare_seconds / analysis_seconds / total_seconds`；同一数据小样本对比这些耗时和峰值内存后再扩大并行度。总耗时依赖真实数据规模、数据库、Trace 存储和提供方实现，不能用本地单元测试推算整轮固定耗时。

结果位于outputs/live_case_analysis/本次运行标识/report.html，是总览、根因、应用、用例、操作、帧分析六页报告，不是用例链接列表。最终控制台JSON的report_path给出准确路径。index.html另保留逐用例进度索引；每个用例内部保存阶段报告及acceptance.json，单用例失败不删除已完成报告。

六页合并复用本次已查询的数据，不再次调用Provider，不调用演示数据。report_inputs.json仅保存报告所需的标准字段和分析结果，不保存待转换的原始载荷。--stage first输出第一阶段结果；--stage all额外执行当前逐帧复核，两者均使用同一六页模板。该接线不额外启动旧生产流程的模型建议生成。更新后沿用现有create_provider()和启动命令，无须新增适配接口。已有旧运行的链接列表不会自动变为六页报告。

真实验收：打开最终report_path，确认六个页面；与本轮查询对账目标/基线丢帧数、应用及用例归属，抽查帧号、匹配关系、Trace链接和证据。外部自动测试不代表真实根因正确。检查控制台异常与进度日志，原始载荷不打印。

验收同时满足：真实源数据对账、阶段文件存在、每用例acceptance.json为PASS、目标丢帧身份无遗漏无重复。PASS仅证明结构与覆盖，不证明根因准确性；未解释问题保留为现象。

## 当前边界

### 唤醒树适配更新：根节点与事件分开

先与用户确认实际提取范围，再依照 `provider-contract-v2-draft.md` 的当前定义适配：主线程/RenderThread各自最多一个完整范围根节点，使用 `start_time_us + end_time_us`；每次阻塞放入 `children`，使用 `start_time_us + blocked_duration_us`。调度统计始终属于当前节点线程在当前区间内的状态。同一阻塞线程多次出现不得合并。

旧“每次主线程阻塞一个根节点”的结构不再是新Provider入口契约，不能用旧根节点的时长猜测整帧范围。缺少根节点结束时间时日志会指出具体字段，应查询真实范围而非填零。函数树和数据库累计统计接口不变；旧低层TraceQuery格式保持兼容，由PerfSage桥接层转换新结构。

完整示例：`examples/provider_wakeup_forest_example.json`。验收检查：根节点整体统计不进入依赖计数；重复阻塞事件保留各自区间；下钻线程查询使用子节点真实ID及区间；越界子节点、重复线程根节点与旧根节点格式明确报错。必须用真实提取结果核验，不能复制示例通过验收。

### Provider 卡顿定位日志

同步代码后，正式入口自动将进度打印到控制台，无需改 Provider 签名。每次调用有 `call_id`、接口名和脱敏 `scope_id`，长调用每 30 秒打印 `event=heartbeat`。

| phase | 当前在做什么 | 排查位置 |
| --- | --- | --- |
| `waiting_for_same_request` | 等待相同请求的前一次执行释放锁 | 找同 method/scope_id 的另一个 call_id |
| `provider_execution` | 已进入适配接口，尚未返回 | 数据库查询、数据读取或适配层 DataFrame 组装 |
| `provider_returned` | 接口已返回，记录结果类型、行数、列数 | 若行数异常大，核对数据范围是否正确应用 |
| `dataframe_to_records` | DataFrame 正在转换成记录 | PerfSage 转换耗时及进程内存 |
| `required_field_validation` | 清洗缺失值、检查必填字段 | 每 10000 行记录处理进度 |
| `scope_and_value_validation` | 校验归属、重复帧、单位/数值约束 | 每 10000 行记录处理与保留行数 |
| `validation_complete` | 校验完成，准备缓存和返回 | 后续用例组装与分析阶段 |

心跳含总耗时、当前步骤耗时、已有行数进度，以及 `waiting_at` 调用位置（文件名:行号:函数名，最多8层）。位置是当时的 Python 栈采样，不是完整数据库执行计划；不打印局部变量、源码文本或 DataFrame 内容。异常输出 `failure_at` 和异常类型；契约错误另外打印具体字段和规则。接口自身的数据库错误详情仍由适配端在受控环境中记录。

心跳表示监控线程仍可运行，不等于工作线程有进展，不会自动重试、取消或强杀接口。若原生调用长时间占用 GIL，Python 心跳也可能延迟；不能仅凭没有心跳断言进程已退出。排障时提供同一 call_id 的开始、最后进度、两条心跳或失败日志即可，勿附带原始数据或密钥。

- 转换接口和线程区间提取已可独立调用、测试；自动分析节点尚未全面使用这些能力，不能宣称已经自动检查所有caller、IO文件和高负载线程调用栈。
- 新入口复用现有分析器及独立分阶段报告，不替换旧六页生产报告。
- 未验证真实内网数据，完成上述验收后才能认为适配完成。
- 内部工程主导的既有生产报告接口保留。PerfSage主导分析只有run_live_case_analysis.py一个正式入口，使用create_provider()；该脚本旧版的两个工厂、dataset-id等参数已被替换，不再作为另一套启动方式。
## 可选运行阶段

同一个正式入口支持选择运行深度，不增加 Provider 接口或数据字段：

```powershell
python scripts/run_live_case_analysis.py --provider-root "适配模块目录" --module "适配模块名" --stage first
python scripts/run_live_case_analysis.py --provider-root "适配模块目录" --module "适配模块名" --stage all
```

- `first`：完整运行应用、用例、操作粒度的跨帧分析，包括基础查询、帧匹配、宏观扫描、按需查询统计与提取 Trace、特征核查、影响范围与建议汇总，之后生成报告。只跳过后续逐帧分析阶段，不缩减一阶段的取证能力。耗时仍受数据库和 Trace 提取影响，不能承诺固定秒数。
- `all`：执行相同的一阶段，再执行逐帧复核与反馈。默认仍为 `all`，不改变已有调用行为。Python 调用对应 `run(provider, output, stage='first')`。
- 一阶段保留全部目标丢帧的待分析清单，但不宣称已解释全部丢帧；没有取证支撑的异常仅作为现象，不编造根因和收益。
- 两种模式均生成 HTML、阶段 JSON 和 `acceptance.json`。一阶段验收扫描数量与待分析帧标识覆盖；完整模式仍要求逐帧结果和反馈，不能以一阶段通过替代完整验收。
- 当前每次调用创建独立运行目录。`--stage all` 是完整运行，不是续接上次 `first` 的恢复命令。

内部阶段验收：先用真实数据运行 `--stage first`，核对基础查询正常、需要时仍会调用 Trace 取证接口、未启动逐帧复核、源丢帧集合与 `analysis.json` 中 `frame_plan` 完全一致、报告存在且验收通过；再按需运行 `--stage all`，检查逐帧结果覆盖。一阶段的取证调用数不是零才算通过，也不能强制每组数据都调用 Trace，应以实际命中的分析方向为准。不能构造空数据绕过验收。

## 历史问题回查（包含在一阶段，不增加 Provider 接口）

每次新入口运行，将一阶段的问题与可执行判据保存到输出根目录的 `problem_history.sqlite3`（不是随机运行子目录）。报告与日志中的 `archive_id` 是应用/用例级问题档案标识。通过 `--history-database 路径` 可指定固定数据库位置。

- 提供基线时：基线的帧、丢帧、操作、事件内容与以前目标数据完整指纹一致，自动载入对应历史问题档案。行顺序不影响指纹；内容变化会造成安全的缓存未命中，不根据应用/用例名猜测数据身份。
- 人工选择历史：原命令追加 `--history-id 档案ID`，可重复指定多个。标识不存在直接报错。显式选择但本次没有成功分析对应应用/用例时，在报告入口列出“无法核查”，不能当作已解决。
- 不需要新增查询接口或传版本、日期等数据范围字段。回查仍使用已约定的 Trace 提取接口。
- 历史快照库 `HistoryStore` 的数据集ID与本节问题档案ID不是同一种标识；旧库没有可执行问题判据，不能自动迁移成“已核查”。需用新入口分析一次建立档案。

首版支持精确调用路径和等待双方特征的历史回查，独立于本次异常 TOP/发现列表。优化模式复用原有次数/时长判据；差异模式保存旧基线的参照值，判断当前是否仍超过旧参照，不能用“与本次基线差异为零”推断历史问题消失。历史参照值有波动时按上下界保守判断，中间区域保留未知。

报告增加“历史问题跟踪”图表与详情：仍存在（同一特征）、本次未检出、无法判断；历史影响帧数、当前命中帧数、未完成核查数和预期收益。未知收益不填零。不把历史特征命中升级为相同根因，不复制旧收益。普通帧只做轻量扫描，回查范围是同语义操作中的目标丢帧，故“未检出”不等于彻底修复。没有可执行判据的旧现象/根因仍列出，明确无法判断；不按标题或类别硬匹配。

内部真实数据验收（逐项完成，不修改测试构造结果）：

1. 固定数据库路径跑一次 `--stage first`，确认保存档案、记录ID。
2. 显式选择该ID再运行真实数据，核对每条历史问题均有核查结果；需取证时能观察 `history_problem_recheck` 日志。
3. 将以前目标数据原样作为本次基线，确认 `selected_by=baseline_exact_content` 自动关联；不同数据不能误命中。
4. 选择真实取证失败或场景未覆盖的样本，确认输出无法判断；不得传空树伪装完整取证。
5. 对“仍存在”和“未检出”各人工复核对应帧及原始树；这项真实复核不能由外部合成用例替代。

外部回归：`python -m pytest tests/test_problem_history.py tests/test_provider_v2.py tests/test_live_case_audit.py -q`。演示：`python examples/run_problem_history_demo.py`，从合成帧及原始树走实际分析和回查逻辑生成报告。
# 操作片段归并补充

`list_operations` 返回未经合并、未经筛除的原始片段；原始 `operation_id` 和 `operation_index` 均照常返回。PerfSage在同侧、同用例、同次执行内按开始时间排序，将同名首尾及中间片段归并，重新计算分析序号，并按原始 ID 同步帧和事件归属。不要在适配侧执行这套算法。详细规则见 `provider-contract-v2-draft.md` 的“Trace 切分操作的归并”。
