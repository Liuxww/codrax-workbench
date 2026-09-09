# PerfSage 内部工程完整适配提示词

> 待重新核对的旧专项材料，不是执行入口。当前只按根目录 INTERNAL_AGENT_START_HERE.md 执行。本文仍含已取消的历史标识等旧要求，不能直接整篇交给内部 Agent；重新发布前须核对当前契约与 R1。保留其独立接口说明，不表示任务已完成或获准执行。

将本文件从“你负责……”开始整体复制给内部 Agent。先替换方括号占位符；模型密钥不要写进提示词、代码、提交记录或日志。

---

你负责将 PerfSage 接入现有内网丢帧分析工程。请直接阅读代码、完成实现、运行测试并给出改动报告，不要只输出设计建议。

正式适配目标使用`contracts/perfsage-context.schema.json`定义的2.1契约。1.0和2.0仅由PerfSage兼容读取，内部工程不得继续新增旧版本生产数据。

必须遵守以下冻结规则：

1. `perfsage_context`是PerfSage唯一事实源，旧平铺列只服务旧前端；冲突时报告契约错误并以JSON为准。
2. 每帧最多三个正式根因，来源只能是`rule_confirmed`或`codrax_validated`。版本对比直接使用差异根因，不与目标单帧根因混排。
3. `oss_fallback`只写入独立`fallback_root_cause`，不进入正式根因；它只能生成帧级参考建议，不能聚合或计算收益。
4. 每帧最多一条建议，使用Top1根因；Top2/3只提供约束和同动作支撑。
5. 内部`cpu_load`原始微秒必须在适配处转换为毫秒；`mean_supply`保持0至1。
6. `mean_supply`只基于线程Running区间计算。Runnable表示等待CPU，相关判断只使用Runnable时长、优先级和同窗口CPU竞争；禁止联合使用Runnable与`mean_supply`推断供给不足。
6. PerfSage补查必须经Codax Engineering批量调用OSS适配器，每批最多一轮，返回`available/empty/unsupported/not_extracted/error`。
7. 代码索引持久化且增量刷新；只围绕Top1根因检索。无权限或未命中时降级，禁止虚构代码位置。
8. 默认按配置的小批次覆盖全部具备必要证据的帧，无默认12帧上限。仅显式指定 max_model_refined_frames 正整数才限额；不得在内部自行截断。内部模式只能使用内网模型；公网模式只允许公开或合成数据并必须失败关闭。
9. 普通日志记录阶段、状态、耗时、数量和错误码，不记录Trace、源码、内部URL、Codrax原文或密钥。
10. 生成`analysis_manifest`并使用`analysis_id + frame_key`贯穿裁决、建议、日志和ReportData。

已知路径：

```text
内部主工程：[INTERNAL_ENGINEERING_ROOT]
PerfSage源码：[PERFSAGE_ROOT]
Android W源码根目录（可为多个）：[ANDROID_W_SOURCE_ROOTS]
内网模型配置文件：[PERFSAGE_INTERNAL_CONFIG]
```

开始实施前必须完整读取以下三个文件，三者必须与本提示词一起提供给内部Agent：

```text
[PERFSAGE_ROOT]/examples/perfsage_context_internal.json
[PERFSAGE_ROOT]/contracts/perfsage-context.schema.json
[PERFSAGE_ROOT]/docs/code-index.md
```

### 冲突处理优先级

当本提示词、示例字段和内网真实工程存在冲突时，按以下顺序处理：

1. 内网现有字段名、数据结构、单位和已经稳定运行的业务语义优先。
2. 本次双方已确认的映射语义其次，例如`function_name`、`frame_func_info`、`main_thread_blocked_function`、`blocking_threads[].cost`、`mean_supply`和`io_file`。
3. PerfSage示例及旧版兼容字段最后。

不得为了匹配外部示例而在内网重复生产同义字段，不得伪造内网无法提供的数据。发现冲突时，在PerfSage边界适配层做最小映射，并在最终报告中列出“内网字段→PerfSage字段、单位、空值语义”；不要直接修改已经稳定的上游数据库和Codrax字段。如果某个嵌套结构本提示词未掌握完整，以内网真实结构原样透传，并只补充安全的读取适配。

所有代码、Trace、DataFrame、Codrax原始回答、根因证据和源码片段都属于内网数据，禁止上传公网。不得调用外部DeepSeek或其他公网模型。若某些系统组件源码无权限且本地根本不存在，必须标记“源码不可用/待内部确认”，只能给机制级推测，禁止编造文件、类、函数、行号或精确参数。

## 1. 最终目标与职责边界

本提示词中的内部主工程正式称为`Codax Engineering`（当前项目名`codax_engineering`）。它不是简单调用壳，而是拥有跨版本分析语义和最终根因裁决权的系统工程。保持现有稳定链路，在Codax Engineering完成最终帧结论后接入PerfSage：

```text
单帧小Trace → OSS前置规则分析和确定性事实
  → OSS已知：Codax Engineering接收规则根因
  → OSS未知：Codax Engineering调度Codrax分析
  → Codax Engineering对Codrax结果后校验、剔除、修正
  → Codrax校验后为空时由Codax Engineering用规则根因补充
  → 版本对比时由Codax Engineering完成相同含义帧匹配
  → Codax Engineering完成目标/基线帧差异分析结论
  → OSS根因仅在前端展示数量不足时补位
  → Codax Engineering形成最终全量帧DataFrame和perfsage_context
  → PerfSage生成逐帧优化建议、相同建议归并结果和版本总结
  → 构建现有ReportData
  → attach_solution_portfolio
  → FrameReportService/Jinja生成自包含离线HTML
```

职责必须严格区分：

- OSS只负责单帧Trace的前置规则分析、确定性根因和事实提取，不负责版本匹配或版本差异结论。
- Codrax只负责OSS规则覆盖外的单帧未知问题，输出候选根因和证据。
- Codax Engineering负责流程编排、Codrax后校验、最终根因裁决、版本间相同含义帧匹配、版本间帧差异分析、最终输入装配、ReportData和HTML生成。
- PerfSage负责根据每帧已经确认的分析结论生成一条优化建议、估算该帧可优化时长，并把相同建议归并为跨帧建议。
- Python负责确定性统计、影响范围、收益区间、层级归属和排序；Qwen不得重新统计DataFrame中的数值。
- 前端只展示ReportData，不调用模型、不重新推导业务结论，最终HTML必须可完全离线打开。
- 内部Agent在Codax Engineering项目中完成真实数据映射、权限内源码路径、四方接口适配和最终上线。

当前称为“优化建议”，不要在前端称为“PerfSage方案”或暗示已经形成可直接上线的完整方案。

## 2. 修改前必须先定位并汇报的代码

先只读检查内部工程，给出真实文件路径、类名和函数名，再开始修改：

1. Codax Engineering的单版本、版本对比和报告生成总入口。
2. OSS单帧结果接收及已知/未知路由入口。
3. Codrax单帧任务创建和调用入口。
4. Codrax JSON解析入口。
5. Codrax根因后校验、剔除、修正、规则补充入口。
6. 版本间相同含义帧匹配入口、唯一关联键和匹配原因生成位置。
7. 目标/基线帧差异分析及最大差异结论生成位置。
8. 最终全量帧DataFrame和`perfsage_context`生成位置。
9. 应用汇总DataFrame生成位置。
10. `FrameReportService`及其`generate(frame_df, app_summary_df, ...)`真实签名。
11. ReportData构建完成且进入Jinja渲染前的位置。
12. 内网Qwen统一客户端或OpenAI-compatible调用封装。
13. 现有HTML模板、CSS、JavaScript以及资源内嵌方式。
14. 现有统一丢帧阈值的来源。

若内部代码事实与本提示词中的示例名称不同，以真实代码为准，但不得改变下面定义的数据语义。不要重写已经稳定工作的Codrax调度、后校验、DataFrame统计和报告生成链路。

## 3. PerfSage放置和导入方式

默认将PerfSage与内部主工程平级放置，保持两个工程边界独立：

```text
[INTERNAL_WORKSPACE_ROOT]/
  codax_engineering/
  PerfSage/
```

此时：

```text
[INTERNAL_ENGINEERING_ROOT] = [INTERNAL_WORKSPACE_ROOT]/codax_engineering
[PERFSAGE_ROOT] = [INTERNAL_WORKSPACE_ROOT]/PerfSage
```

只有内部依赖管理制度明确要求源码必须随主工程归档时，才可选择`[INTERNAL_ENGINEERING_ROOT]/third_party/PerfSage`。无论采用哪种布局，都不要复制散落的单个文件，必须保留`src/perfsage`、`templates`、`static`、`contracts`和`knowledge`之间的相对关系。

导入方式选择一种即可：

```text
方案A：内部构建系统把 [PERFSAGE_ROOT]/src 加入Python模块搜索路径
方案B：在内网环境执行 python -m pip install -e "[PERFSAGE_ROOT][report]"
```

不得在业务代码中反复修改`sys.path`，不得使用写死到个人电脑的绝对路径。

## 4. 内网模型配置：只用配置文件

不要通过环境变量配置模型。创建不提交密钥的内网配置文件，例如：

```json
{
  "model": {
    "endpoint": "http://[INTERNAL_QWEN_ENDPOINT]/v1/chat/completions",
    "name": "[INTERNAL_QWEN3_6_35B_MODEL_NAME]",
    "api_key": "[OPTIONAL_INTERNAL_KEY]",
    "timeout_seconds": 180,
    "max_tokens": 8000,
    "external": false
  },
  "workflow": {
    "max_code_anchors": 5,
    "max_source_queries": 3,
    "max_call_graph_queries": 3,
    "max_config_queries": 2,
    "max_source_lines": 200,
    "context_char_budget": 30000,
    "max_model_retries": 1
  }
}
```

加载方式：

```python
from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient

settings = Settings.from_file(PERFSAGE_INTERNAL_CONFIG)
assert settings.external_model is False
model_client = OpenAICompatibleClient(settings)
```

如果内部协议不是OpenAI Chat Completions，适配`perfsage.model.ModelClient.generate_json(messages)`，不要把内部SDK侵入PerfSage核心流程。

## 5. Codrax结构化结果

生产调用Codrax时使用本次单帧任务唯一的必达输出文件：

```text
--root-causes-out <unique_root_causes_json_path>
```

优先复用：

```python
from perfsage.codrax_contract import load_codrax_root_causes

artifact = load_codrax_root_causes(unique_root_causes_json_path)
```

正确处理envelope：

- `status=available`：读取`trace_root_causes.schema_version=2`和动态`root_causes[]`。
- `status=unavailable`：保存`reason_code`，不能解释为“该帧没有根因”。
- 保留Codrax原始JSON用于审计，不得用后校验结果覆盖原始文件。

建议为每帧保留：

```text
codrax_root_cause_status
codrax_root_cause_reason_code
codrax_root_causes_json
codrax_root_cause_count
```

## 6. 全量帧DataFrame输入契约

一行代表一个目标版本丢帧。一个目标帧在本表只出现一次，并通过目标Trace标识和目标帧函数标识关联其他DataFrame。

新增数据只允许打包到单列`perfsage_context`，值为符合`contracts/perfsage-context.schema.json`的JSON对象或JSON字符串。PerfSage已经负责把该结构转换成内部帧模型；内部工程不要再为Trace点位、阻塞线程、IO文件等新增大量平铺列。报告显示和多表关联所需的原有列可以继续保留。迁移期间若JSON与旧列同时存在，`perfsage_context`始终优先；旧列仅用于旧前端兼容和对照排查，不得覆盖JSON。发现同义字段值冲突时必须记录契约错误，不允许静默选择旧列。

实施前必须完整读取`examples/perfsage_context_internal.json`，并严格按该样例构造每帧输入。一个帧只有一个`perfsage_context`；三个根因统一放入`root_causes[]`，不得创建`perfsage_context_1..3`。根因专属的Trace点位、调用栈、IO文件、阻塞线程和高负载线程放入对应`root_causes[N].context`；确实适用于整帧且无法归属单个根因的信息才放入顶层`diagnostic_context`。根因不足三条时缩短数组，不得填空对象。

内部没有`trace_points`和`call_stack_functions`字段，不得为了PerfSage新增。将内部已有`frame_func_info`原样放入`root_causes[].context.frame_func_info`；其中是主线程和渲染线程执行的函数、运行时长与总时长。PerfSage从其中真实存在的函数名以及根因证据提取源码锚点。字段只够定位入口时允许有限检索；无权限源码检索不到时明确降级。

`root_causes[].context.main_thread_blocked_function`表示“主线程被阻塞时，主线程正在执行的函数”，不是阻塞线程执行的函数。当前只提供一个值，使用单数字符串。`blocking_threads[]`表示所有阻塞过主线程的线程统计：`cost`是累计阻塞主线程总时长；调度状态使用内网已有`running_time/runnable_time/sleep_time/d_time/io_time`；同时可提供`io_file`、`caller`、`priority`、`mean_supply`和等待锁。内部目前没有阻塞线程通用的`executing_function`，禁止生成或推断该字段；但当某线程`d_time`为其最长状态时，`caller`有特定语义：它是持锁线程当时正在执行的内核函数，必须传递，用作内核工作类型和源码检索线索。

帧标识字段固定为`frame_key.trace_path_id`和`frame_key.function_name`，不使用`frame_id`。IO文件字段固定为`root_causes[].context.io_file`；它虽然使用单数名称，但值是数组，每项只包含`path`和`count`，用于表达多个文件及各自出现次数。内部无法提供单个文件的附加属性，因此不得传递`io_file[].extensions`。

高负载线程的正式字段为`high_load_threads[]`，每项只传`thread_name`和`cpu_load`（额外标识只能放入`extensions`），不传`running_time`。`cpu_load`表示当前帧范围内按算力折算的等效大核运行时长；内部原始值为微秒，必须在适配层转换为毫秒后再传入PerfSage。字段名沿用内部通用概念，不改为`cpu_load_ms`；不得将该值按0至1比例解释。`cpu_scheduling_delay`必须把`availability.high_load_threads`设为`available`并提供至少一项、最多Top5；当前没有高负载线程执行函数时只传真实线程名和`cpu_load`，不得虚构函数。

以下为迁移期必须兼容的现有字段，不再作为新增接口：

```text
trace_path_id
matched_trace_path_id
function_name
matched_function_name
app_name
test_scene_name
atom_scene_operation
function_cost
matched_function_cost
matched_status
match_reason
trace_url
base_trace_url
special_mechanism
oss_cause_1..3
codrax_cause_1..3
evidence_1..3
codrax_original_answer
running
runnable
sleep
d
io
```

字段语义：

- `function_cost`和`matched_function_cost`单位为毫秒。
- `running/runnable/sleep/d/io`是目标帧基础调度状态时长，单位为毫秒。
- `matched_status`取值为`基线丢帧`、`基线未丢帧`或`未匹配`。
- `special_mechanism`当前为`"|".join(...)`字符串，例如`首诊|shader影响3ms`。
- `trace_url/base_trace_url`是内部后端生成的Trace跳转URL。
- 正式拼写必须使用`function_name`、`matched_function_name`、`function_cost`、`matched_function_cost`。PerfSage可兼容历史`fucntion`误拼，但新代码不得继续产生误拼字段。

在现有后校验结束后，为最终Top 3根因补充以下机器可计算字段：

```text
codrax_impact_ms_1..3
root_cause_id_1..3
perfsage_category_1..3
cause_source_1..3
```

规则：

- `codrax_cause_N`和`evidence_N`仍是前端最终展示根因及证据。
- `codrax_impact_ms_N`必须是数值毫秒；原证据末尾的`（影响时差xxxms）`可保留，但统计优先读取独立数值列。
- `root_cause_id_N`直接使用内部数据库已有稳定ID。PerfSage不得生成、映射或维护第二套问题类型ID。
- `perfsage_category_N`直接使用Codrax与PerfSage统一后的类别。不得再传`codrax_category_N`，不得配置`category_aliases`或进行二次类别映射。
- `cause_source_N`只能是：
  - `rule_confirmed`：确定性规则直接确认，或Codrax校验后为空时由规则补充；
  - `codrax_validated`：Codrax输出经后校验后保留或修正；
  - `oss_fallback`：只因展示根因数量不足而补位。
- `rule_confirmed`和`codrax_validated`可驱动优化建议。
- `oss_fallback`没有可靠证据或归因耗时时保持空，只用于展示，绝不能单独生成正式优化建议。
- 每个cause独立计数为影响该帧，但同一帧多个根因的归因时长可能重叠，禁止直接相加后宣称全部可消除。

应用汇总DataFrame是另一张表，包含每个应用及“全部应用”的丢帧数、目标/基线差值、Top 5根因计数和现有单次LLM总结。现有`app_summary`总结质量较差且当前未使用：不要把该自然语言总结当作PerfSage证据，也不要继续调用旧Qwen总结来覆盖PerfSage的版本总结；其中可靠的结构化计数可继续供原报告使用。

定义唯一帧键并写入ReportData中的每条帧：

```python
frame_key = str(trace_path_id) + "::" + str(function_name)
```

不得只用显示帧号关联，因为相同帧号可能存在于不同Trace文件。

## 7. PerfSage调用位置与代码检索

在全量帧DataFrame完成后、ReportData构建前调用：

```python
from perfsage.solution_mining import SolutionMiningWorkflow

workflow = SolutionMiningWorkflow(model_client, settings)
portfolio = workflow.run(
    frame_df,
    jank_threshold_ms=JANK_THRESHOLD_MS,
    report_context={
        "target_version": target_version if target_version_available else "",
        "baseline_version": baseline_version if baseline_version_available else "",
    },
    code_roots=ANDROID_W_SOURCE_ROOTS,
    code_index_path=PERFSAGE_CODE_INDEX_PATH,
)
```

要求：

- `JANK_THRESHOLD_MS`直接使用内部现有统一阈值，不在PerfSage复制第二套阈值。
- 配置一个受保护、跨进程保留的`code_index_path`。生产环境优先在报告流程之外用`python run.py index-code --code-root <源码根> --index <索引路径>`预建索引；若索引不存在，PerfSage会在首次报告中自动构建并持续打印`code_index_build`进度。后续应出现`code_index_cache status=hit`且不得重复构建。代码版本变化后显式运行同一命令增量刷新。
- 运行配置设置`model_concurrency=8`和`cpu_concurrency=8`。模型适配器的`generate_json(messages)`必须允许同一客户端实例被多个线程并发调用，不得使用未加锁的共享请求体、响应体或会话状态；每次调用的响应元数据必须线程隔离。不得在内部把并发重新串行化后仍宣称已启用并发。模型仍返回完整JSON，不改成流式响应。
- 调用方传一个或多个Android W源码根路径和同一份索引路径。PerfSage先按符号索引定位定义，未命中时再用ripgrep按需检索局部代码。
- 不得预读取、拼接或发送整个Android代码仓。
- 默认排除测试、benchmark、sample、demo、fuzz、mock、`out`、`.git`、`.repo`和`prebuilts`等非生产目录；限制锚点数、命中数、片段行数和总字符预算。
- 找不到源码时保留`missing_code_context`，输出机制级建议及需要内部补充的信息；不得伪造源码位置。
- 有源码命中时保留方案中的`code_changes`并原样传入报告数据。每项包含`source_id`、`change_type`、`target_symbol`、`change_summary`、`implementation_sketch`、`preconditions`、`confidence`，以及PerfSage根据源码命中回填的`location`和`location_basis`。内部不得让模型自行覆盖`location.relative_path`或行号。
- `code_changes`当前是代码修改蓝图，不是自动应用的补丁；内部实现Agent必须再次读取对应源码、确认前置条件后才能修改代码。
- 无权限组件因为本地不存在而无法检索是正常状态，不应让整个批次失败。
- 存在源码命中时，建议必须引用真实`source_id`，否则确定性校验拒绝该输出。
- 全量DataFrame通常为100至1500行且直接在内存中传递。Python先在每帧内部聚合根因，模型只精炼归因耗时最高的有限帧；其余帧使用确定性模式卡建议。禁止把完整DataFrame、`codrax_original_answer`全集或全部未裁剪证据直接发给Qwen。

## 8. 逐帧建议、相同建议归并与收益计算

必须实现以下语义，不能只为少量全局问题生成建议：

1. 每个具有`rule_confirmed`或`codrax_validated`有效分析结论的帧，应获得一条与该帧主分析结论对应的优化建议。
2. 同一帧存在多个根因时，优先使用该帧现有分析结果中的第一根因；若第一根因证据不足，再选择下一条具备证据和归因耗时的根因。
3. 多帧产生相同修改机制和修改目标时复用同一个`solution_id`，不得仅因帧号不同重复生成不同建议。
4. 同一建议的影响范围是去重后的`affected_frame_keys`数量：

```text
evidence_summary.affected_frame_keys[]
evidence_summary.affected_frames
```

5. 同一建议的每帧预计优化时长必须单独保存：

```text
estimated_result.per_frame_optimizable_ms[frame_key].low
estimated_result.per_frame_optimizable_ms[frame_key].high
```

6. 总体`optimizable_ms.low/high`可用于更高层级汇总，但不得直接复制到每一帧。
7. 每帧只能展示一条建议。如果多个已归并建议命中同一帧，优先匹配该帧第一分析根因；仍相同时选择整体影响帧数更多的建议，并保持稳定顺序。
8. 可优化时长使用归因耗时乘以优化模式卡允许的保守恢复比例区间。不得把归因耗时直接当作100%可优化时长。
9. `function_cost - optimizable_ms < JANK_THRESHOLD_MS`才计为预计完全解决；该统计只用于总览或更高层级，不在帧卡展示。
10. 模型返回空、漏帧或校验失败时，必须使用`perfsage_category`对应模式卡生成保守帧级建议；缺少归因耗时时预计时长保持空，但帧级建议仍展示。

Qwen只负责建议的机制、修改目标、实施方向、风险和验证计划。Python负责根因引用校验、帧集合、影响范围、收益区间、页面层级和最终排序。

## 9. 排序和展示层级

禁止生成、传递或展示`56.15分`、综合优先级分等人工合成概念。

同一层级的优化建议只按`affected_frames`从高到低排序；影响帧数相同时保持原始稳定顺序。不得让模型决定最终排序。

建议必须先在帧级生成；只有修改机制和修改目标相同的帧级建议才能自下而上归并，归并后的真实影响范围决定层级：

```text
solutions.overview[]
solutions.app[app_name][]
solutions.test_scene[app_name::test_scene_name][]
solutions.atom_operation[app_name::test_scene_name::atom_scene_operation][]
solutions.frame[frame_key][]
```

- 相同建议实际跨应用后才进入总览，不能仅因根因名称相同直接提升。
- 仅影响单应用的建议进入应用层。
- 仅影响单测试用例的建议进入测试用例层。
- 仅影响单原子操作的建议进入原子操作层。
- 每条受影响帧都通过`affected_frame_keys`获得一条投影后的帧级建议。
- 不得为了让建议可见而把局部建议错误提升到总览。

## 10. 接入现有ReportData

在现有ReportData构建完成、进入Jinja渲染之前调用：

```python
from perfsage.report_integration import attach_solution_portfolio

report_data = attach_solution_portfolio(report_data, portfolio)
```

该调用只挂接PerfSage数据，不重新计算现有总览、应用汇总、帧匹配和调度统计。

必须保证`report_data["frame"]["items"][]`中的每条目标帧包含与PerfSage一致的`frame_key`。最终新增/消费字段为：

```text
report_data.solution_status
report_data.solution_summary
report_data.solution_warnings
report_data.solutions
report_data.overview.optimization_solutions
report_data.frame.items[].frame_key
```

优先保持旧调用完全兼容：

```text
FrameReportService.generate(frame_df, app_summary_df, ...) -> html_path
```

可增加可选构造参数或关键字参数，例如模型配置、源码根路径和开关；旧调用方不传PerfSage参数时仍必须生成原报告。

## 11. 前端必须同步适配

仅把JSON挂到ReportData不算完成。对照并等价合并以下文件：

```text
[PERFSAGE_ROOT]/templates/report.html
[PERFSAGE_ROOT]/templates/pages/overview.html
[PERFSAGE_ROOT]/templates/pages/frame.html
[PERFSAGE_ROOT]/static/report.css
[PERFSAGE_ROOT]/static/report.js
```

生产运行时只使用内部工程现有的FrameReportService和内部模板目录。PerfSage中的模板、CSS和JavaScript是外部维护的上游参考实现，不作为生产运行时的第二套模板，也不要让代码根据环境在两套模板之间切换。

内部Agent应把PerfSage新增的DOM、CSS和JavaScript合并到内部工程模板中。不要盲目整文件覆盖内部工程已经完成的数据映射和页面逻辑；合并后由内部工程自己的Jinja入口生成最终HTML，并确保最终HTML中只有一个正确闭合的公共IIFE。

### 11.1 总览页

保留DOM入口：

```text
solutionSummary
solutionCount
solutionList
```

显示规则：

- 区域名称使用“优化建议”，不要显示“PerfSage方案”。
- 显示版本级`solution_summary`。
- 显示跨应用/系统级建议数量。
- 建议卡可显示标题、机制、根因、影响帧数、预计可优化时长、预计完全解决帧数和最多三个主要改动步骤。
- 不显示任何人工评分。
- 建议严格按影响帧数降序。
- 优化建议卡片与上下卡片统一使用18px纵向间距。
- 没有总览级建议时显示明确空状态，不伪造建议。

### 11.2 帧分析页

每张帧卡按以下顺序渲染：

```text
目标/基线帧信息与指标
  → 差异分析（已匹配）或单帧分析（未匹配）
  → 优化建议
```

帧级UI必须保持轻量，因为帧分析信息很多：

- 每帧最多显示一条优化建议。
- 只显示建议标题、简短机制说明和“预计优化时长 low～high ms”。
- 不显示影响帧数、预计完全解决帧数、评分、根因徽标和步骤清单。
- 模型失败或漏帧时渲染确定性模式卡的保守建议；缺少预计时长时仅隐藏时长字段。
- 使用`report_data.solutions.frame[frame_key]`关联，绝不能仅用显示帧号。

### 11.3 离线约束

- 最终仍输出一个自包含HTML。
- CSS和JavaScript内嵌，业务数据只通过Jinja2 `tojson`序列化。
- 不引用公网CDN，不增加实时聊天、WebSocket或后台服务依赖。
- 保留现有Trace URL跳转能力。

## 12. 失败隔离和日志

数据契约错误失败关闭，能力执行错误失败降级：

1. 数据契约错误必须停止本次新报告生成；不得将错误数据转换成空值后继续，也不得用旧HTML冒充本次结果。
2. 每条契约错误必须记录`context_index`（从0开始）、便于人工阅读的`context_number`（从1开始）、`json_path`、`rule_code`和可执行的`rule`说明；例如`AVAILABLE_REQUIRES_DATA`。不得只记录`CONTEXT_INVALID`。
3. 模型超时、连接错误、空返回、JSON解析失败、建议校验失败和源码检索失败允许降级，记录批次标识、失败阶段、错误类型、耗时和重试次数。
4. 日志不得记录Trace全文、源码全文、内部路径或URL、根因/证据原文、性能数值、API Key或完整DataFrame。
5. 模型最多按配置重试一次；失败后不要无限循环。
6. 能力降级时保留原ReportData并继续生成HTML。
7. 模型失败时写入降级原因；无源码时使用`generation_source=deterministic_pattern`，真实源码与确定性机制足以生成代码级初稿时使用`generation_source=deterministic_code_pattern`。两种情况都必须保持帧级建议可用。
8. 不得用模型自由文本伪造成功建议；确定性兜底只能来自已审核模式卡。
9. 单个源码根不可访问时跳过该根并记录警告，不影响其他可访问组件。

## 13. 必须增加的测试

至少覆盖：

1. `rule_confirmed`和`codrax_validated`进入建议生成。
2. 仅有`oss_fallback`时返回`NEED_MORE_EVIDENCE`，不生成正式建议。
3. 独立`codrax_impact_ms_N`优先于证据文本解析。
4. 历史证据中的`影响时长/影响时差 xxxms`仍可兼容。
5. 同帧多个根因不直接相加，收益输出上下界。
6. `frame_key`由`trace_path_id::function_name`稳定生成，并能跨表关联。
7. 每个有可靠分析的帧最多挂接一条建议。
8. 同一`solution_id`覆盖多帧时，`affected_frames`按去重帧键计算。
9. 同一建议投影到不同帧时，各自使用`per_frame_optimizable_ms[frame_key]`，不能使用总收益。
10. 多条建议命中同帧时优先匹配该帧第一分析根因，再按影响帧数稳定选择。
11. 跨应用建议进入overview，单应用/测试用例/原子操作建议不错误进入overview。
12. 同层级建议按`affected_frames`降序，输出和HTML中不存在人工评分。
13. Qwen返回未知`root_cause_id + frame_key`、重复引用、非法恢复比例或虚假source_id时被拒绝并最多重试一次，随后确定性降级。
14. 提供源码根但没有锚点或没有权限时返回警告，不编造源码位置。
15. PerfSage调用失败时原HTML仍能生成。
16. 原有`FrameReportService.generate`调用保持兼容。
17. 使用100至1500行合成数据验证聚合耗时和模型输入大小有界，不把完整DataFrame直接发送给Qwen。
18. 根因分析页可见证据感知筛选后的根因级建议卡；总览页不得重复展示单项根因建议，只展示系统性关注与排查方向。
19. 帧HTML中的优化建议位于分析结果下方，且只显示标题、说明和预计优化时长。
20. 每个具有正式根因的帧恰好出现一条建议；模型失败场景也不能缺失。
21. 使用浏览器打开离线HTML，控制台无JavaScript错误。
22. 使用`examples/perfsage_context_internal.json`对应结构完成一帧三根因解析；验证`frame_func_info`没有被改写，`main_thread_blocked_function`没有被误认为阻塞线程函数。
23. 验证阻塞线程只使用内网真实字段；`cost`、各调度状态时长、`priority`、`mean_supply`、`io_file`和`caller`正确进入模型输入，输出中不存在伪造的`executing_function`。
24. 至少选择一条含真实`frame_func_info`且权限内能找到源码的内部脱敏测试帧，确认生成的`code_changes.location`指向真实文件和行号；再选择一条无权限源码帧，确认只降级、不编造位置。
25. 模型正常、模型空输出、模型非法JSON和模型超时四种情况均完成测试；每个正式根因帧仍有一条帧级建议，且源码充分时允许`deterministic_code_pattern`兜底。

建议执行：

```powershell
cd [PERFSAGE_ROOT]
node --check static\report.js
$env:PYTHONPATH='src'
日常字段适配和单任务修改先运行快速验收：

```bash
python scripts/run_tests.py
```

一个阶段全部完成、修改代码索引/方案挖掘主流程或最终交付前，再运行完整回归：

```bash
python scripts/run_tests.py --full
```
```

同时运行内部主工程已有的报告回归测试和一个100至1500帧的脱敏/合成批次端到端测试。

## 14. 完成标准和最终回复格式

不要以“代码已写但未运行”结束。完成后回复必须包含：

1. 修改后的真实调用链。
2. 改动文件列表及每个文件的职责。
3. 新增DataFrame字段、生成位置和空值语义。
4. `frame_key`在DataFrame、ReportData和PerfSage结果中的映射位置。
5. PerfSage调用位置、Qwen适配位置和配置文件路径；隐藏API Key。
6. Android源码根配置及无权限源码的降级行为。
7. 逐帧建议生成、相同建议归并、影响范围和每帧收益的实现说明。
8. 总览和帧分析前端适配位置。
9. 实际执行的测试命令、通过数量和失败项。
10. 一份完全脱敏的示例：单帧输入、分析结论、帧级建议、同建议多帧归并结果和最终ReportData片段。
11. 尚未完成、存在风险或需要人工确认的事项。

## 15. 禁止事项

- 禁止上传任何内部代码、Trace、DataFrame、URL、Codrax原始回答或证据到公网。
- 禁止调用公网模型处理内部数据。
- 禁止改写已经通过的Codrax后校验结论。
- 禁止让OSS补位独立驱动正式建议。
- 禁止把归因耗时直接当作全部可优化时长。
- 禁止编造源码符号、代码路径、行号、精确调度优先级、线程数、缓存容量、TTL或绑核参数。
- 禁止生成或展示由模型自由判断的主观评分。允许并必须透传PerfSage确定性生成的`recommendation_priority`，其分解项只能来自证据匹配、版本差异、影响范围、证据特异性、代码锚点及明确扣分项。
- 根因级建议按`recommendation_priority.score`排序，默认最多5条；帧级建议仍保证每帧最多一条，不能因未入选根因级建议而删除。
- `solution_fingerprint`必须包含实际证据对象；禁止仅按`perfsage_category`或专家分支聚合。必须保留`report_selection.reason`和`overview.root_cause_solution_candidates`用于排查候选为何未显示。
- 禁止只接后端JSON而遗漏HTML/CSS/JavaScript适配。
- 禁止为显示方便把局部建议错误提升到总览。
- 禁止破坏现有离线报告、Trace跳转和旧调用兼容性。
- 禁止为了让测试通过而删除原有业务逻辑或降低校验标准。

## 16. 优化案例库适配

1. 默认使用`[PERFSAGE_ROOT]/src/perfsage/knowledge/public_cases.json`；若存在内部组合库，则由配置给出绝对路径并通过`CaseLibrary.from_file`加载，禁止复制出多份失去同步关系的模板。
2. 内部长文只能在内网执行`[PERFSAGE_ROOT]/scripts/extract_solution_cases.py`，模型配置必须指向内网Qwen；禁止把内部方案、源码或Trace发送给DeepSeek等公网模型。
3. 提炼结果先保存为`pending`审核文件。只有人工确认后改成`verified`的案例才允许进入方案生成，`pending`和`rejected`必须被检索层过滤。
4. 每个方案若复用历史案例，保留真实`case_refs`；不得把历史收益直接写成当前版本收益，当前预计优化时长仍由帧归因耗时和恢复比例计算。
5. 案例库缺失、损坏或没有命中时，降级使用原有模式卡和当前证据继续生成，不得阻断报告。

开始执行：先输出第2节要求的真实代码定位结果，再实施最小改动，完成全部测试后按第14节汇报。

---
