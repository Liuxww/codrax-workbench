# 新数据接口契约（逐项确认中）

状态：新数据边界与独立入口已实现，真实数据仍待接入验收。入口为scripts/run_live_case_analysis.py；旧生产入口不变。内部适配从[分阶段接入说明](internal-provider-v2-onboarding.md)开始。当前已接通目录、按用例读取、模型转换、按帧取证、数据库统计及分阶段报告；原始载荷转换与线程区间提取已可调用，尚未全面接入自动调查节点，不能宣称所有新取证能力已经自动用于报告。

Provider自行读取配置决定数据范围。PerfSage不接收版本、日期、测试模型或设备标识作为查询条件。数据库数据优先直接返回DataFrame；内部数据来源与字段映射由提供方负责。不要求额外生成匿名编号，应用、用例、操作的名称及已有标识可以保留原值。

## 统一命名

| 字段 | 含义及关联规则 |
| --- | --- |
| `application_name` | 应用名称；用于组织展示，不用于排除其他应用在同一用例中的帧。 |
| `test_case_name` | 用例名称；两侧对应同一用例使用相同名称，不额外创造用例ID。 |
| `test_case_execution_id` | 用例的一次执行标识；两侧对应执行使用相同标识。不同执行之间不拼接时序。 |
| `operation_id` | 单侧操作实例唯一标识；帧通过此标识关联所属操作。两侧标识可以不同，不能据此跨侧匹配。 |
| `operation_name` | 原始片段名称。PerfSage在同侧、同用例、同次执行内按下述规则修正名称。 |
| `operation_index` | 原始片段序号，保持原值提供；不作为最终分析分组依据，PerfSage合并后重新编号。 |

### Trace 切分操作的归并

操作身份限定在同侧、同用例、同执行内，不要求operation_id在整侧全局唯一。目录中同身份的重复记录自动去重；名称、时间或页面冲突时记录 `stage=operation_catalog status=conflict action=keep_first` 及冲突字段和值，暂取返回首条继续分析，不阻断整轮。该冲突处理是接入降级，不代表已证明首条正确；后续可据日志定向修正数据。帧关联、分析及报告统一使用范围内的组合键，避免跨用例或执行覆盖。

提供方返回所有原始操作片段，不提前过滤或合并。PerfSage分别在 target/baseline 的同一 `test_case_name`、`test_case_execution_id` 内按 `operation_start_time_us` 排序（同时间保持输入顺序）。从首个未处理片段开始，将其与最后一个同名片段及中间所有片段合为一次操作；中间名称不另起合并区间。随后继续处理剩余片段。

例如 A/id1、xxx/id2、A/id3、B/id4，前三条归为 A，分析序号为 1，B 为 2。按合并后首次出现顺序从 1 编号。此规则有意将同次执行内的重复同名操作视为切分延续，而非独立重复操作。

接入层保留全部 `operation_id`、原始时间及耗时，原名和序号保存到 PerfSage 内部追溯字段。帧、丢帧、事件按原始 ID 关联后继承修正名称和序号。引擎只接收每个逻辑操作一条汇总记录，保留片段 ID 和区间；操作耗时取区间并集，不重复累加，也不把间隙计为执行耗时。提供方不需要增加字段或修改 Trace 查询 ID。

目标和基线独立归并；分析序号是侧内顺序，不保证两侧在缺失或新增操作时仍然语义对应。

操作元信息以修正后的list_operations为唯一来源。适配端可保持字段结构，operation_index全部返回0，operation_type、cur_page、next_page全部返回空字符串。PerfSage重新编号、推断类型，并把空页面视为未知。合并操作的当前页面取首片段，下一页面取末片段；未知不补猜。帧、丢帧、事件携带的操作名称、序号、类型、页面及操作时间字段均按原始operation_id从目录覆盖，不能用这些表中的旧值回填目录。原始ID、帧和事件自身时间、耗时及Trace身份不改动。片段起止和耗时仍以目录的原始片段为准，逻辑操作汇总使用区间并集。
| `operation_type` | 无需提供。PerfSage根据合并修正后的 `operation_name` 推断；旧适配返回的值只保留作追溯，不作为分析类型。 |
| `cur_page` | 执行操作时所在的页面，由提供方返回。 |
| `next_page` | 操作后的页面，由提供方返回；未切换页面时与cur_page相同。 |
| `operation_start_time_us` | 操作开始时间，微秒；同一次执行内参与时序分析的数据必须使用一致时间基准。 |
| `operation_duration_s` | 操作持续时间，秒。 |

所有新接口使用本表业务含义明确的通用命名，不依赖提供方数据库列名。不为区别内部字段而刻意缩写或改词；字段名偶然相同不影响接口独立性。适配层只映射字段和约定单位，保留原有数据含义，不要求两套编号。

## 第一步：应用目录

```python
provider.list_applications()
# 返回 Python 列表，例如：
[
    {"application_name": "微信"},
    {"application_name": "抖音"},
]
```

无参数，返回目标侧（单组时为当前组）应用目录。`application_name`是非空字符串。PerfSage负责排序和去重。确实无数据可返回空列表，查询失败必须抛出异常，不能伪装成空列表。

## 第二步：操作目录

```python
provider.list_operations()
# 返回 Python 字典，值为 DataFrame：
{"target": target_operations_df, "baseline": baseline_operations_df}
```

每行表示一次用例执行中的一个操作，包含：

```python
{
    "test_case_name": "浏览内容",
    "test_case_execution_id": "execution_001",
    "operation_id": "operation_target_001",
    "operation_index": 1,
    "operation_name": "打开页面",
    "cur_page": "首页",
    "next_page": "详情页",
    "operation_start_time_us": 1000000,
    "operation_duration_s": 2.5,
}
```

目录不要求应用归属字段，不按应用筛除操作。提供方不需要排序、匹配或聚合。

list_operations返回cur_page、next_page两列，不另查页面接口。PerfSage按同侧operation_id关联到帧及事件；兼容已有分析模型时在PerfSage内将cur_page映射为current_page，提供方不传双份字段。无法识别的页面保留空值或原有unknown/unmatched/待调整标记，不推测或填成其他页面；缺失页面不阻断基础分析，也不作为相同页面的证据。页面含义由真实来源确认，不能把它当作已由Trace验证的页面切换结论。

### operation_type第一版全集

此处定义PerfSage内部推断结果的固定枚举，不要求Provider返回或加工类型。PerfSage使用明确的中英文名称关键词，合并操作后统一推断并同步到帧和事件。名称归一化不代表对应专用分析算法已全部实现，旧生产契约不在这里改写。

| 值 | 含义 | 示例或边界 |
| --- | --- | --- |
| `launch` | 启动或进入被测应用 | 从桌面图标进入应用。不在这里判断冷启动或热启动。 |
| `click` | 普通点击或点按交互 | 打开应用内页面、点击按钮、切换页签；可涵盖同一操作中的重复点击。 |
| `long_press` | 长按交互 | 长按列表项打开菜单。 |
| `swipe` | 滑动或滚动交互 | 列表滚动、翻页、拖动；可涵盖一次或多次滑动。 |
| `text_input` | 文本输入或编辑 | 输入、删除、粘贴文字；不把仅打开输入框的点击自动判为输入。 |
| `back` | 返回上一级或关闭当前页面 | 返回键或返回手势，以返回意图为准，不按物理手势归为swipe。 |
| `home` | 返回桌面 | Home键或回桌面手势；不等同于back。 |
| `switch_app` | 应用之间切换 | 最近任务切换、已知的跨应用切换；不能仅凭resume事件推断。 |
| `wait` | 不执行主动输入、观察或等待 | 页面静置、等待加载、观看自动播放。等待期间仍可能有动画或后台工作。 |
| `other` | 语义已知但不在上述类型内的操作 | 缩放、旋转手势、系统设置动作等；operation_name保留具体含义。 |
| `unknown` | 无法可靠确定操作类型 | 提取失败、类型缺失或映射待确认；不得假装是other或click。 |

全集共11类。start、resume、pause、stop属于event_type，不属于operation_type；animation描述页面行为而非操作意图，不作为第一版操作类型。冷启动、热启动、卡顿、加载慢属于状态、现象或分析结论，不加入本枚举。

归类规则：名称中明确的launch/back/home/switch_app意图优先于物理输入形式click/swipe。一个操作只能有一个类型，不为分类拆分operation_id。多动作无法确定主意图时返回unknown；明确缩放等其他动作返回other。仅有“浏览内容”、生命周期、性能现象等名称时返回unknown，不根据耗时或事件猜测。不同帧继承同一操作类型。

other与unknown均允许保留数据，不删除对应帧；unknown不用于基于类型推断操作行为或证明两侧语义一致，仍可进行不依赖操作类型的统计和问题分析。名称识别规则由PerfSage维护，适配端不增加类型映射逻辑。

单组模式可省略baseline；对比模式真实查询无结果可返回空表，查询失败必须抛出异常。目标帧关联目标目录，基线帧关联基线目录；关联失败记录具体对象，不使用名称或时间推测归属。

## 第三步：丢帧数据

### 接入降级原则

full/jank关联是可降级分析步骤，不是报告生成门槛。没有候选或归属不一致的jank保留，记录 `stage=provider_association status=degraded action=retain_jank` 和具体标识；不因关联失败删除丢帧。原始full表不补数据，算法观察集可包含真实jank记录，标记 `frame_source=jank_only`，不宣称已成功关联。关联不确定时两条记录不强行合成一条，不能把观察集数量当作完整绘帧总量。重复帧记录暂保留首条并打印日志，不阻断整轮。以下旧描述中“关联失败”不再表示抛异常终止。

帧身份优先使用 `(trace_id, frame_id)`。在全量帧表内，帧号为 -1 或同一 Trace 的同一帧号对应不同线程/开始时间时，PerfSage使用 `(trace_id, thread_id, frame_start_time_us)` 生成内部分析标识；原始frame_id不改动，不要求提供方新增字段。侧别仍隔离。相同帧号、线程和开始时间的重复记录仍报重复数据异常，不静默覆盖冲突事实。

full与jank开始时间口径允许不同：同侧、相同trace_id及frame_id，时间差不超过1秒（含边界）即可关联，不要求线程ID相同。候选按绝对时间差升序进行一对一匹配，同距离按输入位置稳定排序；匹配后jank继承full内部分析标识，双方原始开始时间各自保留。不把跨表时间差当作帧号冲突。不存在未占用候选时仍记录关联失败，日志包含Trace、帧号和开始时间。

两表关联状态与取证定位能力分别判断。`@jank:` 等标识仅用于分析，不是提供方需要识别的帧号；因跨表时间或归属差异产生该标识，但原始 Trace ID＋帧号在各源表内均唯一时，PerfSage映射回原始标识调用现有统计、单帧或批量取证接口，缓存也按原始标识复用。不会仅因关联未确认而禁止取证，也不会因此将关联状态改为已确认。

帧号为 -1、同一源表内同一 Trace＋帧号对应多个线程/时间定位，或内部分析标识无法还原时，标记 `FRAME_LOCATOR_REQUIRED`，保留该帧已有数据，不调用可能查错数据的帧号取证/统计接口。日志包含原始帧号、分析标识和具体 reason。此类失败及单帧接口异常逐帧隔离，不丢弃同批其他帧的成功结果；失败不缓存为成功，后续运行仍可重试。按线程和起始时间查询整帧的接口适配尚未约定，不能把线程区间事实冒充完整帧证据。现有接口和入参无需调整。

```python
provider.load_jank_frames(
    side="target",
    test_case_name="浏览内容",
    test_case_execution_ids=["execution_001", "execution_002"],
)
```

返回DataFrame，每行一帧丢帧。side为target或baseline；具体数据范围由Provider配置决定。查询指定用例及执行批次内所有应用的丢帧，不加应用过滤。内部不聚合、不匹配、不判断异常。真实查询无数据可返回空表，查询失败抛出异常。

已确认的列如下，字段仅映射已有数据，不重新编号：

| 字段 | 含义 |
| --- | --- |
| `trace_id` | 所属Trace标识。 |
| `frame_id` | 帧标识，与trace_id组合唯一定位一帧（在各自数据侧内）。 |
| `application_name` | 实际发生丢帧的应用名称。 |
| `test_case_name` | 所属用例名称。 |
| `test_case_execution_id` | 所属用例执行批次。 |
| `operation_id` | 所属操作实例，通过本字段关联同侧操作目录。 |
| `frame_start_time_us` | 帧开始时间，微秒。 |
| `frame_duration_ms` | 帧耗时，毫秒；沿用已约定的onvsync至渲染线程结束边界，不包含SurfaceFlinger送显完成。 |
| `process_name` | 进程名称，用于关联交互事件中的线程名称。 |
| `thread_id` | 应用主线程ID。 |
| `running_time_ms` | 主线程实际运行时长，毫秒。 |
| `runnable_time_ms` | 主线程等待CPU调度时长，毫秒。 |
| `sleep_time_ms` | 主线程Sleep状态时长，毫秒。 |
| `uninterruptible_sleep_time_ms` | 主线程D状态时长，毫秒。 |
| `io_wait_time_ms` | 提供方单独划分的IO状态时长，毫秒，不自行解释为整机CPU iowait。 |
| `mean_cpu_supply` | 主线程Running期间平均算力供给，1表示大核满供给，无量纲。 |
| `oss_cause` | 内部加工好的OSS原始结论文本；已分析但原因未知时统一返回字符串`未知`。 |
| `trace_url` | 所属 Trace 的 HTTP(S) 打开链接，直接透传；全量帧与丢帧表均支持，目标和基线均适用。不用于取证定位或下载，缺失不阻断分析。 |

调度状态与供给直接随丢帧表返回，不增加接口。沿用已有统计口径，不要求重新计算或强制状态时长之和等于帧长；缺失值不能填成0。状态最长不能单独作为已确认根因。

PerfSage不区分OSS二级、三级结论，也不要求oss_is_unknown字段。结论选择由内部完成，PerfSage将oss_cause作为参考；`未知`表示已分析但无法解释，空值表示数据缺失，二者不得混用。

这张表仅提供丢帧清单及已有事实，宏观分析仍需全量帧，不能仅凭丢帧数据判断整体规律。

## 第四步：全量帧轻量数据

```python
provider.load_frames(
    side="target",
    test_case_name="浏览内容",
    test_case_execution_ids=["execution_001", "execution_002"],
)
```

返回DataFrame，包含指定用例及执行批次内所有应用的帧（丢帧和未丢帧），不加应用过滤。按用例分批读取，不一次读取全版本数据。

已确认可以提供以下列，含义与丢帧表相同：

- 身份及归属：trace_id、frame_id、application_name、test_case_name、test_case_execution_id、operation_id。
- 定位及耗时：process_name、thread_id、frame_start_time_us、frame_duration_ms。
- 主线程调度及供给：running_time_ms、runnable_time_ms、sleep_time_ms、uninterruptible_sleep_time_ms、io_wait_time_ms、mean_cpu_supply。
- is_display：是否向GPU送数据；false表示未送数据，不代表屏幕最终显示状态。

全量帧也可提供全部六个调度及供给字段。缺失值不填0，is_display缺失不填false。不要求提供oss_cause、函数树、阻塞线程或IO文件等重数据。

PerfSage按执行批次隔离时序，再按操作细分。是否丢帧通过同侧trace_id与frame_id组合匹配丢帧表确定，不用帧耗时或间隔重新定义丢帧。

### 帧级数据的主线程与RenderThread区分

所有帧相关数据由提供方自动关联应用主线程和RenderThread，PerfSage不负责查找RenderThread。按帧取证通过side、trace_id、frame_id定位，不要求调用方提供渲染线程ID。

丢帧表与全量帧表保留主线程已约定字段，同时以render_前缀提供RenderThread对应字段：

| 主线程字段 | RenderThread字段 |
| --- | --- |
| `thread_id` | `render_thread_id` |
| `running_time_ms` | `render_running_time_ms` |
| `runnable_time_ms` | `render_runnable_time_ms` |
| `sleep_time_ms` | `render_sleep_time_ms` |
| `uninterruptible_sleep_time_ms` | `render_uninterruptible_sleep_time_ms` |
| `io_wait_time_ms` | `render_io_wait_time_ms` |
| `mean_cpu_supply` | `render_mean_cpu_supply`（暂时禁用） |

对应数据有则返回，缺失留空，不要求补算或填零，尤其不强制要求渲染线程IO或线程ID必有值。主线程和渲染线程保留各自统计范围，不混合累计；原有frame_duration_ms仍使用已约定的帧结束边界，不因增加render_字段而改变含义，也不根据两线程运行时长之和计算帧长。

当前提供方RenderThread供给计算有误，render_mean_cpu_supply暂时禁用：允许省略或留空，即使返回0或其他数值，新入口也不将其映射到分析模型，不进行该指标的比较、展示或供给不足判断。不是把0改成有效值或用主线程供给代替。主线程mean_cpu_supply和RenderThread五类调度时长不受影响。后续修复数据口径并确认后再启用。

按帧临时取证的函数树区分所属线程，通过外层main_thread、render_thread容器明确。数据库已有的函数累计统计是例外：主线程与RenderThread数据已混合且无法拆开，不要求线程归属字段，不根据函数名猜测归属。

## 第五步：交互与生命周期事件

```python
provider.load_events(
    side="target",
    test_case_name="浏览内容",
    test_case_execution_ids=["execution_001", "execution_002"],
)
```

返回DataFrame，每行一个事件。点击、滑动和生命周期放在同一张表，不增加事件类型查询参数，不按应用过滤。

| 字段 | 含义 |
| --- | --- |
| `test_case_name` | 所属用例。 |
| `test_case_execution_id` | 所属执行批次。 |
| `operation_id` | 所属操作实例标识。 |
| `thread_name` | 事件对应线程名称。 |
| `thread_id` | 事件对应线程ID。 |
| `event_type` | click、swipe、start、resume、pause、stop；分别表示点击、滑动和生命周期状态。 |
| `event_start_time_us` | 事件开始时间，微秒。 |
| `event_end_time_us` | 事件结束时间，微秒；仅有时间点的事件留空，不虚构结束时间。 |

点击、滑动使用提供方已有的合并结果，不要求重新处理原始触摸事件。内部只映射字段及事件类型，不计算点击序号、不划分区间。PerfSage在每次用例执行的每个操作内，按线程归属排序；点击和滑动分别计数，生命周期独立划分区间。不同执行之间不拼接时间线。

## Trace链接与取证职责

不增加独立Trace定位查询接口，不要求提供trace_path。复用 `load_frames`、`load_jank_frames` 返回行的可选 `trace_url` 字段，不修改方法签名。内部提供方应在全量帧表中为每个可打开的 Trace 提供链接（同侧、同用例、同次执行、同 `trace_id` 至少一行有值即可，也可每行重复），覆盖无丢帧的基线 Trace；链接应能打开整个 Trace，不能依赖帧匹配成功。真实链接来源由内部适配工程确定，不得根据 ID 猜测或拼接。

每次执行的帧耗时时间轴右上角提供“打开 Trace”列表，按目标/基线、`trace_id` 去重，包含该时间轴涉及的多个 Trace，点击在新标签页打开。旧提供方仅在丢帧表返回链接时，同侧同用例同执行同 Trace 可复用；缺失链接的 Trace 显示“未提供链接”，不阻断分析。单帧报告仍使用已有 `trace_url`，缺失时不显示单帧打开按钮。

取证时内部负责按trace_id定位、下载、切分并读取文件，PerfSage不依赖报告链接取证。取证请求所需线程、时间范围等字段随后单独对齐，不在本步骤新增要求。

PerfSage临时取证的Trace不要求提供打开链接。报告只选取支撑对应结论的关键数据，以类似Trace的线程轨道、函数片段及关系连线呈现，不恢复完整Trace浏览器。图绑定对应问题及帧或区间，显示真实时间范围；有真实起止时间才画时序，有明确唤醒或阻塞关系才画关系连线，不从累计统计推导时间位置或因果关系。仅有统计数据时用统计图表，不伪造时序。图中数据与结论引用的证据保持一致。

## 第六步：数据库函数调用统计

```python
provider.load_function_statistics(
    side="target",
    frames=[{"trace_id": "trace_001", "frame_id": "frame_001"}],
)
```

读取数据库已有统计，返回一张DataFrame，每行一个已有函数统计项。主线程与RenderThread数据已经混合，无法拆分；不要求thread_role、function_tag、线程ID或分线程表，不从函数名称或前缀猜测线程归属。内部不筛TOP、不再次聚合或重建调用树。

| 字段 | 含义 |
| --- | --- |
| `trace_id` | 所属Trace标识。 |
| `frame_id` | 所属帧标识。 |
| `function_name` | 函数名称。 |
| `call_count` | 已有统计的调用次数。 |
| `total_time_ms` | 已有统计的累计总耗时，毫秒。 |
| `running_time_ms` | 已有统计的累计实际运行时长，毫秒。 |

本接口不要求Runnable、Sleep、D或IO时长。这不改变临时提取函数树的节点契约：原始函数树仍按线程返回，并可提供五类状态时长。

PerfSage可基于这些统计筛选热点和比较变化，但不能据此断言耗时属于主线程或RenderThread，不能将混合函数累计时长当作帧长或可消除的净影响时长。需要线程归属、嵌套关系或时序证据时，再按帧临时取证。

## 第七步：数据库阻塞线程统计

```python
provider.load_blocking_thread_statistics(
    side="target",
    frames=[{"trace_id": "trace_001", "frame_id": "frame_001"}],
)
# 返回一张DataFrame：blocking_threads_df
```

内部现有阻塞线程统计已将主线程和RenderThread相关数据混合在一张表中并完成去重，保持原样返回。不要求分成两张表，也不要求新增被阻塞方归属列。PerfSage按整帧使用这些统计，不根据线程名推测阻塞的是主线程还是RenderThread。原始树可以分开，不能将统计表的混合形式套用于树结构。

表中一行是某帧中的一个已去重阻塞线程统计项，核心列为：

| 字段 | 含义 |
| --- | --- |
| `trace_id`、`frame_id` | 所属帧。 |
| `thread_name` | 阻塞线程名称。 |
| `blocked_time_ms` | 已有统计返回的该线程累计阻塞时长，毫秒；保留内部统计口径，不重新合并两类线程的数据。 |
| `running_time_ms` | 该阻塞线程在所统计区间内的Running时长，毫秒。 |
| `runnable_time_ms` | 同范围Runnable时长，毫秒。 |
| `sleep_time_ms` | 同范围Sleep时长，毫秒。 |
| `uninterruptible_sleep_time_ms` | 同范围D状态时长，毫秒。 |
| `io_wait_time_ms` | 同范围提供方单独划分的IO状态时长，毫秒。 |
| `priority` | 调度优先级，数值越大优先级越高；100为优先级分析上限，超过100跳过该线程的优先级判断。不是nice值。 |
| `mean_cpu_supply` | Running期间平均算力供给。 |

以上核心数据已确认可提供。阻塞线程统计表当前无法提供线程ID，不要求新增；需要定位具体线程时先按帧提取唤醒树，从节点取得线程ID与真实区间，不仅靠线程名猜测身份。caller与IO文件是每个阻塞线程记录中的附属数据：内部提供转换接口，PerfSage仅在需要分析相应线程的caller或IO文件时调用，取得DataFrame后再分析。不要求将这些附属数据预先展开为阻塞线程表的多行，避免重复计算线程累计时长。

caller的原始表示可包含函数名及微秒时长，但该表示不是PerfSage需要解析的公共契约。caller和IO文件的原始结构均由内部转换接口处理；PerfSage不拆字符串、不猜分隔符、不自行反序列化。原始统计表不转换，PerfSage按需调用，并在同一次分析中缓存复用转换结果。转换接口只接收对应字段原始值，不要求整条线程或帧记录，签名见下文。

caller转换接口返回DataFrame，已确认两列：

| 字段 | 含义 |
| --- | --- |
| `caller_name` | 内核函数名称。 |
| `duration_us` | 对应时长，微秒。 |

所属帧及线程由调用上下文确定，不必在返回表中重复；内部只转换已有数据，不筛选TOP或重新分析。

IO文件转换接口同样按需调用，返回DataFrame，已确认两列：

| 字段 | 含义 |
| --- | --- |
| `file_name` | 文件名称或路径，保留已有值。 |
| `access_count` | 现有统计记录的次数。 |

不要求扩展名、读写类型、字节数或单文件耗时，所属帧及线程由调用上下文确定。access_count的细分统计口径尚未明确，暂称统计次数，不擅自解释为读写系统调用次数或实际磁盘IO次数。

本接口返回已有累计统计，不要求每次阻塞的时间点或唤醒关系，不要求TOP筛选。内部已完成记录去重，PerfSage不再按主线程和RenderThread重复合并。记录去重不代表各阻塞时段互不重叠，不能把不同线程的累计时长直接相加作为整帧净影响时长；只有累计统计时不推测重叠区间或伪造关系。

## 随丢帧记录返回的高负载线程数据

高负载线程原始数据随丢帧表一起返回，不新增load_high_load_threads查询接口，不要求提前转换。PerfSage需要分析某帧的高负载线程时调用内部转换接口，取得DataFrame后自行排序及分析；同一次分析中缓存复用转换结果，不解析原始结构。

该数据的所属帧由调用上下文确定，转换表不必重复trace_id或frame_id。原始数据放在丢帧表high_load_thread_data列；转换接口签名已确认，见下文。已确认可返回以下列：

| 字段 | 含义 |
| --- | --- |
| `process_name` | 进程名称。 |
| `process_id` | 进程号。 |
| `thread_name` | 线程名称。 |
| `thread_id` | 线程号。 |
| `cgroup` | 已有的控制组信息，保留原值；具体表示形式待确认，不自行推断调度策略。 |
| `priority` | 提供方的调度优先级，数值越大优先级越高；100为本契约优先级分析上限，超过100不分析优先级问题。不是nice值。 |
| `cpu_load` | 等效大核运行时长，统一为毫秒。 |

不要求running_time，也不设置cpu_load小于帧长的约束，不将此值混同于mean_cpu_supply。不按线程名合并不同线程，进程号和线程号仅在对应数据范围内用于身份区分，不作为跨版本稳定匹配标识。

高负载线程与阻塞线程统计的priority均按提供方确认的上述同一口径解释，不套用其他系统原始优先级的数值方向。priority大于100时，只跳过该线程的优先级判断，仍保留其负载、阻塞及资源竞争证据；不截断到100、不删除线程、不视为数据错误。缺失值不补0。优先级本身不能单独证明优先级反转，仍需等待关系及调度证据。

## 丢帧主线程附加数据及可用范围

主线程也可提供优先级、caller和IO文件数据。caller和IO文件沿用按需转换方式：原始值随丢帧记录返回，PerfSage调用对应转换接口后处理DataFrame，不解析原始格式。

这些主线程附加信息仅丢帧可提供。未丢帧记录，包括匹配到的未丢帧基线，不要求提供，不将不可用解释为优先级0、无caller或无IO活动，也不因此拒绝报告。不能将已有临时取证接口擅自视为能够补齐这些数据，特别是不承诺临时提取IO文件。

主线程优先级直接返回数值，沿用阻塞线程、高负载线程同一口径：数值越大优先级越高，超过100跳过优先级判断，仍保留其他事实分析。不新增优先级转换接口。承载列定为：丢帧表priority、caller_data、io_file_data、high_load_thread_data；阻塞线程统计表caller_data、io_file_data。原始值不做序列化或解析，不能要求只支持字符串。缺少载荷时不擅自构造空值去调用转换接口。

## 按需转换接口（已确认）

```python
provider.convert_caller_data(raw_value)
# DataFrame列：caller_name、duration_us

provider.convert_io_file_data(raw_value)
# DataFrame列：file_name、access_count

provider.convert_high_load_threads(raw_value)
# DataFrame列：process_name、process_id、thread_name、thread_id、
#              cgroup、priority、cpu_load
```

三个接口都只接收对应字段的原始值，足以完成转换。不要求整条线程记录或帧记录，不重复查询数据库或提取Trace。PerfSage原样传值，不推断其编码格式。返回DataFrame遵循前文已确认列和单位。

真正无记录时返回具有约定列的空DataFrame，转换失败抛出异常，不以空表掩盖错误。PerfSage调用时保留帧和线程上下文，以便日志定位失败对象；原始载荷不需要写入日志。按需转换，不在加载统计表时全量转换；同一次分析内复用结果。

## 按帧临时取证（已确认）

```python
provider.extract_frame_facts(
    side="target",
    trace_id="trace_001",
    frame_id="frame_001",
)
```

内部定位帧范围并自动匹配应用主线程和RenderThread。PerfSage不需要预先提供RenderThread ID。一次返回两类线程的函数树和该帧唤醒关系树，结构为：

```python
{
    "trace_id": "trace_001",
    "frame_id": "frame_001",
    "main_thread": {
        "thread_id": 123,
        "thread_name": "应用主线程",
        "function_trees": [],
    },
    "render_thread": {
        "thread_id": 456,
        "thread_name": "RenderThread",
        "function_trees": [],
    },
    "wakeup_trees": [],
}
```

上述空列表仅说明容器结构，不是验收数据，也不能代替提取失败。函数树可有多个顶层节点。成功提取且确实没有对应节点时返回空列表；Trace不存在、读取失败或提取异常必须抛出异常，不能以空树冒充成功。PerfSage记录对应帧、接口和错误，保留已有分析结果，不因单帧取证失败推倒整批任务；提取失败不作为无异常或无根因的证据。

### 同一 Trace 批量提取（优先使用）

提供方可增加以下方法；PerfSage检测到后优先调用，否则兼容已有单帧方法并记录 `legacy_single_frame_fallback`：

```python
provider.extract_frame_facts_batch(
    side="target", trace_id="trace_001", frame_ids=["frame_001", "frame_002"]
) -> list[dict]
```

每个返回项与 `extract_frame_facts` 完全相同，包含 trace_id、frame_id、main_thread、render_thread、wakeup_trees。不依赖返回顺序，必须覆盖所有请求帧，不得重复、漏项或混入其他Trace。成功但无节点使用帧对象中的空树；读取失败抛异常，不以空列表冒充整批成功。

同一轮取证按 `(side, trace_id)` 分组，重复帧与同帧两种树合并；已缓存成功帧不再提交。目标与基线即使trace_id相同也不合批。一个Trace批次失败不影响其他Trace批次；失败结果不缓存成成功，不自动逐帧重读失败批次。批次内任一返回不合约则该批次不发布成功结果，修正后可重新调用。

**提取器必须在一次批量调用中只加载/解析一次Trace，再处理所有frame_ids；不能内部循环调用每次重新加载Trace的旧方法。** 后续轮次才发现的新帧或指定线程区间仍可能再次调用提供方，因此提供方应复用已打开的Trace解析会话（以真实数据范围、side及trace身份隔离，限制缓存数量/内存并在退出或淘汰时释放）。PerfSage仅缓存事实，不掌握提取器句柄；批量接口并不承诺整个运行期间同一Trace绝不重新打开。不要跨数据范围误复用缓存。

正式入口现支持成功原始帧事实的持久缓存。跨运行身份使用侧别、`test_version`、`test_date`、`trace_id` 和原始 `frame_id`；前两个数据范围字段由用户在 PerfSage 本地配置的 target/baseline 中分别填写，不增加 Provider 参数。读取缓存后仍按当前契约校验，事实用于重新分析而非复用旧结论。完整配置、失败重试及日志见 [成功帧事实缓存](internal-provider-v2-onboarding.md#成功帧事实持久缓存重跑不重复取证)。缺少版本或日期的侧别只能本轮复用，不能仅凭 Trace ID 跨数据范围读取旧事实。

### 函数树节点

每次函数调用保留一个节点，不合并同名调用。每个节点均可提供以下字段：

| 字段 | 含义 |
| --- | --- |
| `function_name` | 函数或Trace点位名称。 |
| `start_time_us` | 本次调用开始时间，微秒。 |
| `duration_us` | 本次调用总时长，微秒，包含子调用。 |
| `children` | 直接子调用节点列表，递归使用同一结构。 |
| `running_time_ms` | 本次调用范围内Running时长，毫秒。 |
| `runnable_time_ms` | 本次调用范围内Runnable时长，毫秒。 |
| `sleep_time_ms` | 本次调用范围内Sleep时长，毫秒。 |
| `uninterruptible_sleep_time_ms` | 本次调用范围内D状态时长，毫秒。 |
| `io_wait_time_ms` | 本次调用范围内提供方单独划分的IO状态时长，毫秒。 |

调用次数、节点深度和父子关系均由PerfSage遍历树计算，提供方不增加这些字段。调度状态时长由提供方返回，不能仅根据函数嵌套关系推测。累计耗时按指定线程和时间范围统计，父子调用包含关系不得误算为互不重叠的时间；缺失状态数据不补0。

### 唤醒关系树：线程范围根节点与阻塞事件子节点（当前约定）

`wakeup_trees` 是根节点列表。主线程、RenderThread 各自最多一个根节点，根节点保存该线程在整个选定分析范围内的调度统计。根节点不是一次阻塞事件，不再按每次阻塞创建主线程根节点。

根节点字段：`thread_id`、`thread_name`、`start_time_us`、`end_time_us`、`children`，以及可用的五类调度状态时长。起止时间单位微秒，`end_time_us` 必须大于开始时间；不传 `blocked_duration_us`。根节点调度统计覆盖整个分析范围，可包含 Running、Runnable、Sleep、D、IO，不计为阻塞依赖的耗时或次数。

每个子节点表示“这个线程在指定时刻阻塞父节点线程的一次事件”。`start_time_us` 和 `blocked_duration_us` 描述该关系的真实区间；调度状态属于子节点线程在此区间内的状态，而不是父线程状态，也不是子线程整帧统计。

同一线程多次阻塞父线程时分别保留多个 child，线程ID可以重复；不能合并为一个累计节点。更深层 children 只追溯当前节点区间内发生的等待关系。子区间必须位于父区间内。不同子区间可重叠，不能直接相加得出整帧净影响；累计状态也不能伪造为时序片段。

超出当前区间或丢失唤醒关系时停止，分支终止不等于已找到最终根因。第一版不额外要求终止原因标志。完整非空示例见 [provider_wakeup_forest_example.json](../examples/provider_wakeup_forest_example.json)。

唤醒树节点不默认嵌套function_trees。先分析关系及节点调度状态，确需了解某个阻塞线程执行内容时，才按节点线程ID与真实时间范围调用线程区间取证。按帧取证返回的主线程和RenderThread函数树仍保留，此处仅取消为每个阻塞树节点预先提取调用树的要求。

非根节点字段如下（五类调度字段可缺失，不能补零；其余为必填）：

| 字段 | 含义 |
| --- | --- |
| `thread_id` | 当前节点对应线程ID。 |
| `thread_name` | 当前节点对应线程名称。 |
| `start_time_us` | 本次阻塞片段开始时间，微秒。 |
| `blocked_duration_us` | 当前节点线程阻塞父线程的本次持续时长，微秒，不是当前线程自身Sleep时长，也不是多次事件累计值。 |
| `children` | 本次阻塞继续追溯到的上游节点列表，递归使用同一结构。 |
| `running_time_ms` | 该节点对应时间范围内Running时长，毫秒。 |
| `runnable_time_ms` | 该节点对应时间范围内Runnable时长，毫秒。 |
| `sleep_time_ms` | 该节点对应时间范围内Sleep时长，毫秒。 |
| `uninterruptible_sleep_time_ms` | 该节点对应时间范围内D状态时长，毫秒。 |
| `io_wait_time_ms` | 该节点对应时间范围内提供方单独划分的IO状态时长，毫秒。 |

节点级调度统计只能说明该片段内各状态累计时长，不能进一步虚构各状态的具体起止时间或排列顺序。实际返回的关系和时间用于关键证据轨道展示；不补造中断处的关系。PerfSage自行计算层级、出现次数和累计量，注意重叠片段不能直接相加作为净影响时长。

## 按线程区间取证（保留）

该能力保留在第一版，服务两个按需深入场景：高负载线程具体在执行什么；分析阻塞树后发现某个节点需要进一步查看调用栈。不默认遍历所有线程发起取证，也不用它替代数据库已有统计查询。

```python
provider.extract_thread_interval_facts(
    side="target",
    trace_id="trace_001",
    thread_id=123,
    start_time_us=1000000,
    end_time_us=1100000,
)
```

查询指定线程在指定真实时间区间的函数树及唤醒关系树，复用前文树结构。保留选定区间内的完整函数层级，由PerfSage筛选用于分析和展示；不要求提取整份Trace所有调用，也不要求内部按场景裁剪。返回字典包含原样回传的trace_id、thread_id、start_time_us、end_time_us，以及function_trees、wakeup_trees列表；回传字段用于校验数据归属，不要求额外计算。

### 线程区间唤醒树增量（启动与帧深入分析共用）

单区间与批量接口的每项结果均增加 `wakeup_trees`，不改变入参。列表恰有一个根节点，表示本次查询的线程，而非固定主线程或 RenderThread。根节点 `thread_id/start_time_us/end_time_us` 与请求相同，包含线程名和可提供的区间累计调度时长。根节点不使用 `blocked_duration_us`。

children 中每个节点表示阻塞父线程的一次事件，包含 `thread_id/thread_name/start_time_us/blocked_duration_us/children` 及可用累计调度时长。递归、重复阻塞、区间包含、重叠去重语义沿用上文唤醒树；不要求嵌套函数树，PerfSage后续按需取阻塞线程函数。

成功查询但无阻塞：返回根节点且 `children: []`，不能用缺失字段或空森林代替。未提取/无法提取：过渡期省略 `wakeup_trees` 并记录原因，PerfSage打印 `WAKEUP_TREES_MISSING`、保留函数分析，不解释为没有阻塞；新适配验收不接受缺失字段。提取失败应报错，不伪造空树。`null` 与空列表均不是有效的新契约返回。

示例见 [线程区间双树样例](../examples/provider_thread_interval_facts_example.json)。累计状态时长不是状态切换起止时间；本次不新增调度时序字段。旧缓存缺少该字段会发出缺口日志，不自动重复解析；适配完成后需定向失效旧线程事实缓存再做真实验收。

阻塞节点Running较长且执行内容不明时可选择查函数；Runnable较长优先检查调度竞争，继续等待时优先沿阻塞树追溯。上述是选择取证方向的依据，不把单个状态最长直接当作根因。前端只展示支撑结论的关键路径及函数，不展开全部原始树。

阻塞表只有累计统计时，不将blocked_time_ms当作连续区间，不根据累计耗时倒推开始时间。可从已有唤醒树节点取得线程ID及真实区间；或在只有帧范围时查询该线程的帧内调用栈，但不得将整个帧范围内所有函数归为已证实的阻塞原因。数据不足以定位线程或时间范围时明确保留缺口，不猜测。

### 同一 Trace 的线程区间批量提取（可选增量，优先使用）

```python
provider.extract_thread_interval_facts_batch(
    side="target",
    trace_id="trace_001",
    intervals=[
        {"thread_id": 123, "start_time_us": 1000000, "end_time_us": 1100000},
        {"thread_id": 456, "start_time_us": 1020000, "end_time_us": 1080000},
    ],
)
```

`intervals` 为列表，每项仅包含已有单区间接口的线程 ID、开始及结束时间；时间单位仍为微秒，结束必须晚于开始。可包含同一线程的多个区间，也可包含不同线程；不合并重叠区间，不把多个区间扩成一个大范围。提供方不需要接收帧号或 PerfSage 生成的请求 ID。

返回 Python `list[dict]`，每项沿用单区间结构：`trace_id`、`thread_id`、`start_time_us`、`end_time_us`、`function_trees`、`wakeup_trees`。按四个定位字段关联，不依赖返回顺序。例如下列仅用于说明结构，不得用作真实验收：

```python
[
    {
        "trace_id": "trace_001", "thread_id": 123,
        "start_time_us": 1000000, "end_time_us": 1100000,
        "wakeup_trees": [{"thread_id":123,"thread_name":"MainThread","start_time_us":1000000,"end_time_us":1100000,"children":[]}],
        "function_trees": [
            {"function_name": "prepareContent", "start_time_us": 1010000,
             "duration_us": 20000, "running_time_ms": 18, "children": []}
        ],
    },
    {
        "trace_id": "trace_001", "thread_id": 456,
        "wakeup_trees": [{"thread_id":456,"thread_name":"Worker","start_time_us":1020000,"end_time_us":1080000,"children":[]}],
        "start_time_us": 1020000, "end_time_us": 1080000,
        "function_trees": [
            {"function_name": "decodeResource", "start_time_us": 1030000,
             "duration_us": 10000, "running_time_ms": 8, "children": []}
        ],
    },
]
```

必须覆盖所有请求的去重区间，不能重复、漏项、改动范围或混入其他 Trace。成功但无函数节点时保留完整定位字段并返回空 `function_trees`；唤醒树仍返回查询线程根节点。失败抛异常，不返回空列表伪装整批成功。调度时长无法获取时省略，不能补零。

PerfSage 先收集本轮各问题已经确定的线程取证请求，去重并按 `(side, trace_id)` 分组；不同组并行，共享现有 `--workers` 全局取证上限，不额外扩大并发。版本/日期、侧别及线程精确区间缓存命中的请求不会提交；同一 Trace 的剩余区间在本轮一次批量提交。后续新发现的区间可以另发批次，不能预先虚构尚未需要的查询。

提供方必须让一个批次共用一次真实 Trace 加载/解析，再依次或安全并行查询这些区间；不得在方法内循环执行每次重新打开 Trace 的旧接口。按帧和线程区间提取可以共用安全的解析会话，但需保护并发和生命周期。

检测不到该批量方法时，PerfSage 使用已有 `extract_thread_interval_facts` 逐区间兼容，并记录 `legacy_single_interval_fallback`。检测到批量方法但调用/校验失败时，不自动逐区间重读整个失败批次；失败区间不缓存为成功，不影响其他 Trace 批次及已有成功缓存。重跑时仍会重试未成功区间。

## 第一版不接Codrax

本轮不调用Codrax，不增加其Markdown结果解析和专属后校验接口。基于已有数据库数据及OSS参考结论发现问题，按需用Trace函数树、唤醒树等事实验证；能确认原因时输出根因及建议，无法确认时保留异常现象、证据、影响范围和具体核查点，不伪造根因。该边界不改变现有生产流程。

## 实现边界与后续事项

- 丢帧接口以上字段已确认；其他可选字段继续逐项对齐，不额外推定必填列。
- 基础表和分析阶段结果仍使用独立的本次运行命名空间。已成功提取的原始 Trace 帧/线程区间事实，在配置版本及日期后可跨运行复用；否则只本轮复用。每个用例完成后释放其内存数据，不删除已落盘的成功事实。Provider 仍隐藏查询范围，用户必须保证缓存版本/日期与实际数据一致，不能因 SQLite、用例名称或 Trace ID 相同就误读其他范围。
- 现有分析器仍以实际应用及用例分组。桥接层先查询用例内所有应用数据，再按实际应用分派，不根据应用目录过滤跨应用帧。跨应用联合因果推断不在本次桥接实现中。
- 旧引擎所需节点ID由PerfSage生成。节点调度累计值独立保留，不生成虚假调度片段。第一版沿用暂不提供截断标记的约定，不能声称已检测所有上游缺失。
- 优先级适用性检查已提供公共函数，既有全部建议规则尚未逐一迁移，不宣称所有历史路径已采用新口径。
- 新接口实现时由PerfSage处理与既有分析模型的转换，不要求提供方同时传两套字段。
- 内部工程主导的旧生产报告接口不变。PerfSage主导分析统一使用run_live_case_analysis.py及本文契约，不另设并列启动脚本；原脚本早期的两个工厂和dataset-id参数不再适用。
