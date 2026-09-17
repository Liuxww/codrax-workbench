# 新版统一分析底座：当前可运行范围

本模块是独立、可选的新入口，不修改旧生产流程。它尚不是整套替代工程。

## 已实现

- `AnalysisState`：按数据集隔离SQLite、目标丢帧台账、节点缓存、有限决策记录。
- `AnalysisTaskGraph`：注册节点及合法后继、确定性路由、候选选择、最多两次且新证据才允许的决策、停止与缓存恢复。
- `estimate_impact`：现象和根因共用的100ms收益口径；未知、部分可估算和0分开；非关键路径贡献不接受。
- `UnifiedCaseAnalyzer`：先按trial/操作隔离轻扫，输出帧量、送显及帧间隔概况，再仅对定位范围中的目标丢帧及可靠配对基线取证；为目标每个丢帧生成后续处理计划。未取证帧不当作阴性。
- 新入口的静态路由由策略边指定，步骤不能返回下一节点；旧任务图协议保留兼容。查不到结果不再固定换另一棵树，未解释帧不直接分流Codrax。
- 同一事实跨问题复用并持久化。接口失败不缓存成永久成功，恢复接口后可重新取证。
- 点击/滑动与生命周期分别给出异常帧所在区间；不同线程事件不混用，同时间冲突不猜测顺序。只有粗层范围时仍保留粗层现象。
- 可选`saved_fact_provider`与现有Trace Provider共用`capabilities/query_batch`协议。优先读取已有事实，只有not_extracted/unsupported才补取；empty不补取，error保留诊断。本功能未实现实际数据库查询。
- 新事实缓存同时保留原始树、来源及派生特征；请求不再要求提取端过滤短节点。旧的仅特征缓存不会冒充完整原树缓存。
- 多指标方向扫描：主线程与渲染线程分别观察运行、runnable、sleep、D、IO与供给；多个方向同时保留，按实际命中帧选函数树/唤醒树。不因总帧长增加就固定查函数树。没有可靠基线或指标缺失时不补零；已有根因标签不直接控制路由。
- 发现具体调用/等待特征后，对同用例同操作各trial的目标丢帧扩大核查。相同特征只核查一次，记录命中、未命中、无法判断及分trial计数，三类之和等于候选数。不同操作名/类型不混用；缺少可靠基线不查询、不当作阴性；正常帧只列轻扫数量。不受旧128次探索预算截断。
- 扩大核查仅确认特征存在，不代表根因相同。保留发现位置与跨trial范围，收益仍要求独立证明可消减贡献；不能把函数时长直接当可优化时长。
- 完整函数树的实例可用于区分调用次数与平均单次耗时；同函数不同变化会拆分成员帧与排查建议。次数/单次的对称分解严格还原总耗时差，保留负向抵消项，不冒充根因或可优化收益。等待增加仅在同线程原始调度片段完整覆盖调用区间时判断；不为此自动追加Trace查询。
- `CaseAnalysisBatch`：不同应用/用例的独立分析器并行运行；默认8个用例工作线程，Trace与已有事实访问分别限流，可配置为1。每个用例粗扫后立即保存scan.json，完成后保存analysis.json，单一发布者更新批次索引。失败不删除已保存阶段，不影响其他用例。
- 旧生产默认入口不变；新入口不把OSS标签直接当成最终根因。

## 独立运行

```bash
python scripts/run_unified_case_demo.py
```

对比三类明确标注的模拟原始数据：

```bash
python scripts/run_unified_case_demo.py --scenario unchanged
python scripts/run_unified_case_demo.py --scenario workload
python scripts/run_unified_case_demo.py --scenario mixed
```

unchanged沿用旧演示（调度状态无差异，但总帧时长有差异），预期保留现象而不固定取证；workload构造运行时长变化，mixed构造负载、等待、IO变化。后两种结果及SQLite使用对应场景后缀隔离，均由实际分析逻辑生成。

方向筛选的初版门槛在`DirectionPolicy`：差异时长至少1ms且达到基线20%；供给下降至少0.05且两侧都有正running时长。单组时长至少1ms；单组供给不设凭空的绝对低供给标准。这里是可配置的探索门槛，不是显著性检验或根因证明；每条测量保留threshold。低于门槛不代表无问题，所有丢帧仍保留后续计划。

使用明确标注的模拟原始数据和事实树，输出 `outputs/unified_case_demo.json`、`outputs/unified_case_demo.sqlite3`。
再次运行应复用节点与事实，不重复取证；输出trace_queries仅表示本次请求数。
JSON中的frame_plan是待执行计划，不是“所有帧已解释”的声明；台账pending必须保留。

真实数据直接调用：

```python
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer

state = AnalysisState(state_path, dataset_identity)
runner = UnifiedCaseAnalyzer(state, trace_provider,
    mode="difference", fact_version="1", interaction_matching=True,
    saved_fact_provider=saved_fact_provider)  # 可选；与trace_provider同一协议
result = runner.run(one_case_context)
```

state_path和dataset_identity由PerfSage运行配置负责，不得把不同版本对比混为同一数据集。
one_case_context和trace_provider沿用已约定数据结构，不要求重做逐帧契约。
示例脚本中的process_name=main仅是模拟数据对应模拟事件线程名；真实数据必须使用真实process_name，不能复制固定值。

## 当前限制，不能宣称已完成

1. 根因解释专项节点仍待丰富；当前事实差异是现象，不自动升级为根因。树形耗时不自动当作可靠的帧可消减贡献，所以示例收益可能“暂无法估算”。
2. 全版数据库入口、Trace下载切分及Codrax真实调用/后校验接线尚未接入。frame_plan不表示已经执行；可选第二阶段执行器已实现，默认不开启。review_frames=True仅复核已存在的事实，不冒充根因分析。
3. 新批次入口已提供独立HTML阶段预览（按应用/用例/操作展示），但尚未接入旧六页生产模板及完整两阶段报告。不得用此简化预览替换旧生产HTML。
4. 任务图支持注入有限选择器，但当前确定性的示例路径不需要模型；尚未接通生产模型选择客户端和调用硬超时。
5. 不同根因解释同一现象的关系模型仍待专项节点落地；不能只按特征签名合并根因。
6. 现阶段缓存失效以节点版本、数据指纹及事实提取版本为依据；需要维护版本标识。百万帧容量/性能尚未实测。
7. 单用例内trial/操作基础扫描已接入并行依赖图，使用批次共享scan_workers线程池；汇总依赖全部扫描完成。独立扫描成功即缓存，失败仅阻断其依赖，修复后复用其他范围缓存。深度取证分支仍串行；这不是全分析流程的并行DAG。不承诺纯Python CPU计算因线程而加速。
8. 当前完成trial/操作隔离、异常帧的点击/生命周期区间定位、多指标方向路由及同操作丢帧特征扩大核查；尚非从所有子区间独立发现异常。完整数据库接线、跨指标因果解释仍待实施。不能把本次修正称为完整的宏观指挥引擎。
9. `trace_query_count`当前是查询请求计数，包含已有事实访问，不等于实际Trace重读次数；具体来源查看`fact_access`日志的source及缓存中的source。切换已有事实数据内容时需更新fact_version，避免旧缓存遮蔽新事实。

## 验收命令

```bash
python -m pytest tests/test_unified_analysis_core.py tests/test_unified_case_analysis.py tests/test_interaction_alignment.py tests/test_frame_alignment.py tests/test_active_diagnosis.py -q
```

模拟测试仅证明机制，不代替真实验收。内网无需立即新增接口，后续数据库与Codrax接线时逐项确认真实函数、参数和返回结构。

## 用例级并发与阶段输出（新入口）

函数变化质量对照：`python scripts/run_function_change_demo.py`。输入为同名函数的原始调用/唤醒树，三种情况总耗时均为4→8ms，分别是次数增加、单次变长、单次等待增加，另有不完整树对照。输出`outputs/function_change_quality_demo.html`及原始数据/分析JSON。独立专项对照与全链路验收不同，不宣称真实内部样本已通过。

```bash
python scripts/run_case_batch_demo.py
```

模拟两份用例，运行真实分析逻辑，输出`outputs/case_batch_demo/<数据集指纹>/index.json`、`report.html`及各用例scan.json、analysis.json。每次保存阶段后统一更新离线HTML，浏览器刷新即可看到已保存结果；不需要服务端或外网资源。只统计本次已有阶段，未纳入用例不计零，不显示失败横幅。此预览不是旧六页生产模板。

展示遵循“图抓重点、表查详情”：应用使用共享零点和比例的基线/目标丢帧条形图；用例内使用丢帧增减图识别变化最大的执行/操作。图最多8项，表保留全部数据；缺少基线不画作0。图表与表格使用同一份阶段分析产物，不额外编造结论。

```python
from perfsage.case_analysis_batch import CaseAnalysisBatch, CaseJob

runner = CaseAnalysisBatch(state_path, output_dir, dataset_identity,
    trace_provider, saved_fact_provider=saved_fact_provider,
    workers=8, trace_workers=8, saved_workers=8, scan_workers=8,
    analyzer_options={"mode": "difference", "fact_version": "1"})
result = runner.run([
    CaseJob("case-a", load_case_a),
    CaseJob("case-b", load_case_b),
])
```

load_case_a/load_case_b是应用代码传入的无参数加载函数，返回原有单用例context，并非要求内网实现这些固定名称。先传轻量任务描述，工作线程有空位才加载全量帧；不会把所有用例的帧表预先读进来。接口已有线程安全假设需要实测，不安全时将对应并发设为1。

每用例状态及缓存由数据集身份+case_id隔离；未启用第二阶段时目标丢帧台账仍是pending，不能把一阶段分析完成说成逐帧根因已完成。重新运行复用节点与事实缓存，但仍会加载输入以核对数据身份；不承诺免数据库查询。旧阶段路径可在previous_stages访问，不作为本次完成计数。

## 可选第二阶段执行（2026-09-17）

`CaseAnalysisBatch(..., review_frames=True, frame_workers=8)`启用内置事实复核，共享批次线程池，不为每用例另开线程池。每帧完成保存缓存，更新frames.json和HTML；异常在控制台显示frame_key、route、异常类型及堆栈。只复用该帧核查所得事实，不把跨帧现象升级为根因。

`frame_handlers={route: callable}`是外部代码扩展点，不是要求内网实现新远端接口。callable(plan, row)返回字典：status为phenomenon或explained，evidence为列表；explained还必须包含非空root_causes。调用失败标记failed，不影响其他帧；未配置的route保留pending。Codrax不由内置复核器自动调用。

这层结构校验不是因果真实性校验，Codrax处理器必须在既有后校验完成后返回explained。尚未对真实Codrax接线做验收，不要为了通过执行器校验填入虚构证据。

## 历史参考的可选接入

构造`CaseHistoryReference(HistoryStore(history_path), selected_dataset_ids)`，作为`analyzer_options`中的`history_reference`传入批次入口。ID顺序由用户指定；不自动选择历史，不自动清理，不联网。历史库继续使用已有导入/删除脚本。

同一trial、同一操作的指标才比较；缺失历史不当零。帧耗时中位数、丢帧数、未送显数可筛查历史异常，且仅作现象。当前用于本地历史数据库接口，不增加数据提供方字段。真实运行需保证历史和当前沿用已经约定的执行ID含义。

## 等待链细分（无需新增适配字段）

已取回的frame_wakeup_tree原始树及scheduler_slices用于区分依赖线程执行、等待CPU、Sleep、D、IO和等待次数的变化。已自动接入UnifiedCaseAnalyzer，沿用当前树契约。
依赖区间以外的片段不累计；有状态缺口时保留累计等待事实，不强行补零。不同变化机制拆成不同现象，各自核算实际命中帧，不继承父问题全部影响范围。新增依赖要求完整基线树证明确实不存在该依赖；没有基线不叫新增。
演示入口：`python scripts/run_wait_change_demo.py`。这是外部模拟数据回归，不能替代内部真实树验收。

函数调用树的完整children现已用于直接子调用对比，无需新增字段。相同measure增长若分别落在measureText和calculateChildBounds，将拆成不同现象，并显示对应子调用次数、耗时变化。重叠或越界子调用不用于耗时拆分；没有更细打点的部分不猜测CPU耗时。运行`python scripts/run_function_change_demo.py`可查看新增两组原始树对照。

## Codrax与后校验（两个接口，已确认边界）

PerfSage的`CodraxFrameHandler(state, analyze, post_validate, analysis_version='1', validation_version='1')`包装两个独立的Python可调用对象。不是要求现有内网函数改名，而是适配层将其签名映射到：

- `analyze(plan, row)`返回可序列化的Codrax原始结果，不能是None。
- `post_validate(raw, plan, row)`返回后校验结果，必须包含与请求一致的frame_key、status、evidence；status为explained时还要有非空root_causes。现有根因字段仍保留在root_causes每项中，不要求改名或重分类。

原始结果先缓存，后校验成功再缓存最终结果。后校验抛异常只会使该帧失败，不重复已成功的Codrax调用；更新validation_version只失效校验缓存，更新analysis_version会失效原分析。执行器自动将这两个版本纳入最终帧缓存失效规则。

当前完成外部执行包装与故障回归，尚未完成真实接口验收。自动触发边界已确认：先进行确定性事实复核；仍未解释时，只有OSS未知或有明确反证证明参考结论矛盾，才允许调用Codrax。缺少证据不等于结论矛盾。

使用`CodraxEligibilityPolicy.from_oss_contract()`沿用已确认字段，不新增分类字段：

- 参考结论优先读取`cause_3`，缺失、空字符串、空白或NaN时读取`cause_2`。
- 未知判定独立检查`cause_2`是否包含`未知`，不因`cause_3`有内容而跳过。
- 空值不自动视为未知；仅`cause_3`包含`未知`也不触发未知分支。
- 确定性分析已解释的帧不再调用Codrax。

将`codrax_handler=CodraxFrameHandler(...)`和`codrax_policy=CodraxEligibilityPolicy.from_oss_contract()`同时传给`CaseAnalysisBatch`即可启用路由。两个参数必须一起配置；未配置仍沿用原流程。确认矛盾的自动检测尚需专项节点补充，不能把一般耗时变化直接标成矛盾。

适配必须确认真实函数、参数、返回值，不得用模拟结果替代真实接口验收。用真实记录分别验收：cause_2含未知且cause_3非空、已知原因、空原因、确定性已解释；核对frame_routing日志和真实Codrax调用记录，前者仅在仍未解释时触发，其余不因未知规则触发。执行`tests/test_frame_routing.py`和`tests/test_codrax_execution.py`进行外部回归；这些模拟测试不替代上述真实验收。

模型候选选择器：`CandidateSelector(configured_model_client)`，沿用既有generate_json模型客户端和连接配置。返回值只能是`{"selected_step":"已注册ID"}`或`{"selected_step":null}`，后者表示无法选择；不能返回根因。候选仅一个时由任务图直接执行，不调用模型。证据过长会拒绝发送，不静默截断。

限制：已完成用例间并发及用例内基础范围扫描的并行依赖图；深度取证与解释尚未迁移完整并行DAG，也没有跨用例相同查询合并或线程调用硬超时。scan_workers是整个批次共用的扫描线程数，不是每用例各开8个；用例调度池与扫描池分开，避免父任务占满同一池等待子任务导致死锁。心跳每15秒打印进度，并不代表阻塞的外部服务仍有进展。请勿同时在不同进程中向同一数据集输出目录运行两个批次。

## 后校验根因接入现有建议生成器

批次入口新增可选参数`advice_workflow_factory`与`advice_version`。前者是无参数工厂，每次返回一个已配置的`SolutionMiningWorkflow`；不是要求内网新增远端接口。配置路径、模型、源码及索引仍使用PerfSage原有配置，不重新适配。第一版建议使用关闭模型精炼的已有配置先验收确定性链路，避免这一接入隐式扩大模型调用。

```python
# make_configured_workflow是应用侧已有配置装配函数，不是固定接口名。
runner = CaseAnalysisBatch(
    state_path, output_dir, dataset_identity, trace_provider,
    codrax_handler=codrax_handler,
    codrax_policy=CodraxEligibilityPolicy.from_oss_contract(),
    advice_workflow_factory=make_configured_workflow,
    advice_version="knowledge-and-config-v1",
)
```

只对explained结果生成建议，保留原有每帧主建议机制，不保证每个次级根因都有建议。输入仅来自后校验root_causes和该帧已有元数据；缺少root_cause_id、perfsage_category等必要信息时输出`stage=frame_advice`异常日志，不编造标识。适配层无需生成建议。

生成器返回的建议必须引用当前帧的已校验根因，否则整次建议返回被拒绝；已确认根因仍保留。建议异常不缓存成成功，下次运行可重试。成功的逐帧分析单独缓存，修改advice_version不会重做分析；输入、分析处理器版本或第一阶段问题证据变化时，分析缓存才失效。修改建议知识、建议配置或建议代码版本时更新advice_version；修改分析实现时更新frame_handler_version。Codrax原始结果和后校验还有各自缓存。

当前每个路由的生成器串行调用，避免共享可变状态；不同用例/路由仍可并行。未启用工厂不调用生成器，也不会自动选择外网模型。报告只统计实际拥有建议的成员；同组其他帧不自动套用建议，收益仍沿用理想消除贡献的统计，不能把建议生成当作收益实测。

验收：`python -m pytest tests/test_frame_advice.py tests/test_frame_feedback.py tests/test_case_analysis_batch.py -q`。测试包含真实SolutionMiningWorkflow在无模型精炼模式下生成建议、跨帧引用拒绝、现象不生成根因建议以及建议覆盖范围不外推；内部还需对真实后校验返回值执行相同链路。
