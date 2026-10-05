# 公共分析逻辑维护约定

普通丢帧、窗口丢帧、启动等待和操作依赖分析的公共实现放在
`src/perfsage/analysis/`，不新增配置文件或改变既有输出契约。

入口维护边界见[代码可维护性检视](code-maintainability-review.md)。配置共用
`vnext.configuration`，命令共用 `vnext.commands`；禁止重新依赖引擎私有配置实现。

| 模块 | 唯一维护职责 |
| --- | --- |
| `rules.py` | 调度状态、阻塞链、CPU 供给、函数负载、锁和 IO 的确定性根因 |
| `priority.py` | 优先级数值方向、依赖线程的优先级反转 / 调度延迟判定 |
| `network.py` | 公共网络阶段计时、关键路径关联、同步网络调用等待和独立请求泳道 |
| `explanations.py` | 跨入口的补充调查、按需取证、递归解释、证据门槛和图示；禁止替换第一条 |
| `startup_explanations.py` | 启动范围与预算适配，保留既有阶段和统计标题 |
| `provider_wait.py` | 旧 Provider 依赖状态的兼容解释与上游遍历；优先级判定共用 `priority.py` |
| `mechanisms.py` | 帧内、连续区间的机制识别，以及启动耗时的名称分类 |
| `pipeline.py` | 公共分析入口、入口兼容策略、补充机制的批量分析 |
| `results.py` | 结论标签、展示原因选择、启动等待详情及影响时长 |
| `labels.py` | 所有入口共用的根因名称映射；保留已有 caller 展示归一化差异 |

输入适配器继续负责选择帧、Fence 关联、窗口边界、启动阶段、预算与查询参数。
底层事实查询仍共用 `trace_pipeline_vnext.query_snapshot`，不复制查询实现。
报告适配器消费公共层返回的机制结果，并负责已有报告契约与图形坐标投影。
旧 `vnext.investigation` 和 `vnext.frame_mechanisms` 保留兼容导出，不能在其中添加规则实现。
旧 `wait_change` 保留操作对比和聚合，依赖状态解释使用公共层导出，不能另写判定分支。

## 本次保持不变的兼容行为

- 普通帧使用已校验的 `analysis_policy`。
- 窗口使用 `analysis_policy`，并以非空 `thresholds` 覆盖；Fence 的供给阈值仍由入口按刷新周期设置。
- 启动等待继续使用 `thresholds`，保留既有默认配置回退和查询预算。
- 原始 sched_switch 使用其显式优先级语义；旧 Provider 使用高数值代表高优先级，且保留原有 0..100 有效范围。
- 帧内与连续区间使用同一编解码候选识别实现，但保留原有取证完整性、排名、文案和影响时长口径。
- 启动耗时名称分类保留原有模式和顺序，不把名称匹配擅自升级为确定性根因。

这些是显式的输入兼容策略，不是新的默认判断标准。统一策略会改变输出，应另行修改并验证，不能混入结构重构。

## 后续修改方式

新增或修改根因时，在公共层实现一次；输入入口只传入事实、范围和策略。
新增场景使用[确定性调查流程](deterministic-trace-investigations.md)，追加解释，不能提升为第一条统计根因。
帧内编解码和帧间编解码共享 `_image_codec_candidate`，修改识别规则时不分别改窗口和普通帧。
启动阶段划分仍留在 `startup_flow`；阶段内名称分类、等待根因及影响计算在公共层修改。
修改确定性规则时按原约定更新 `INVESTIGATION_VERSION`；本次输出等价重构保留版本，继续兼容现有缓存。

`test_shared_analysis_pipeline.py` 检查各入口共用实现及禁止重复规则定义。
`test_analysis_output_compatibility.py` 对照重构前冻结的完整输出摘要，覆盖调度状态、不同优先级语义、
帧报告、连续区间编解码、启动等待和旧 Provider 优先级边界。
基线文件不能因重构测试失败而重新生成；先定位输出变化。
有意修改行为时需审查基线变化，并运行普通帧、窗口、启动及操作分析回归。

普通运行的阶段边界定义在 `vnext.run_pipeline`，调度与各阶段实现留在 `vnext.engine`。
阶段依次负责解析、事实准备、证据提取、根因调查、验证及结果构造、持久化。
新增流程放在对应阶段，不能在主调度函数重建根因分支，也不能通过阶段上下文
绕开公共分析入口。结果容器保留原始事实引用，不在阶段之间复制大型时间序列。
取消、失败、恢复与解析池重试的边界由 `test_run_pipeline.py` 固定。

SOLID 是整个项目的长期约束，见根目录 `AGENTS.md`。公共事实查询由
`trace_pipeline_vnext.query_snapshot` 统一装配；`fact_query` 定义最小批量
interval 查询与证据收集协议，不依赖引擎或报告。各证据族通过有序收集器
组合，新增证据不得在普通帧、窗口和启动入口各自实现一份。
`test_fact_query_contracts.py` 固定查询的完整输出，并验证实现替换和扩展
不改变已有事实。已有 profile、预算、时间边界及返回顺序必须保持兼容。

窗口的阶段与能力契约定义在 `vnext.window_pipeline`，组合入口仍为
`window_analysis._analyze_one_trace`。范围选择只生成候选和查询计划；
取证仍使用公共 `FactsQuery`，根因仍调用公共 `analysis.pipeline`。
候选排序不拼图，`window_projection` 只投影已有结论和证据，不能调用
解析、事实查询或根因推断。显示字段变化在投影模块修改，不在各分析
入口各写一份。排序、连续区间取证、体验分类的顺序保留。
`test_window_pipeline.py` 固定完整输出并检查上述依赖边界。

### 报告投影维护

旧六页报告通过 `legacy_report_adapter.adapt` 组合公共补充解释与独立投影。
修改结论展示、总览统计或图示时，分别维护对应 `_project_*`、`_aggregate_*`
函数；根因规则仍只在 `analysis` 修改。`report_models` 是报告阶段契约，
不应加入查询、解析或存储能力。原始第一条及统计口径继续保持。
报告完整输出冻结在 `tests/fixtures/report_adapter_refactor_golden.json`，
并由 `test_report_adapter_contracts.py` 验证；不能为结构重构更新基线。

### 公共状态策略维护

`analysis.rules` 的五个 `_analyze_*` 状态策略只处理已收集的事实，
`StateEvidence` / `StateDecision` 是统一调用和结果契约。新增或调整证据判定
在公共策略中修改，不在普通、窗口、启动入口再写一份。
保留前置短路、状态选择、Running 的供给/中断/函数优先顺序及 Sleep 递归
约束；网络只补充解释，建议和审计记录不重新决定第一条根因。
冻结基线 `tests/fixtures/state_decision_refactor_golden.json` 来自修改前实现，
结构调整不能为通过回归而重新生成。

### 阻塞依赖与 IO 记账维护

Sleep 递归准备、相对优先级解释与诊断详情分别维护；递归仍委托公共根因
入口，不能重新在窗口或启动路径实现。不要将缺失优先级事实解释为已知方向。
IO 整理、区间分摊和文件排序分开：未知文件事件也占用分摊预算，重复区间
按请求去重，次数仍按请求计数，整数余数不能丢失。文件元数据在整理阶段
汇总，不重新逐文件扫描完整事件列表。
完整兼容基线 `tests/fixtures/dependency_allocation_refactor_golden.json`
来自本轮修改前实现，结构重构不能为通过回归而重新生成。

### Running 与区间图示维护

供给判断、函数候选排序和贡献门槛分别维护；不能改变供给/中断/函数的先后
顺序。`FunctionLoadCandidates` 接续已有独占负载，不复制 Trace 或重新查询。
区间图示的线程计划、批量事实查询、Fence 间隔收集和纯投影分别维护。
`project_interval_chart` 不接收 raw Trace，不应加入查询、解析或根因判断。
保留无轨道短路、查询范围、轨道引用和仅长 Fence 红框的规则，已有完整输出
冻结基线继续作为普通/窗口/启动/报告共用行为的约束。

### 独占函数和帧关联维护

独占函数计算在 `analysis.function_load`，兼容入口保留在 `rules`。
保留不完整子节点扣减、区间并集、缺少 Running 区间的回退和只对次数去重的
口径；这些不应在不同入口再次实现。冻结基线为
`tests/fixtures/function_load_refactor_golden.json`。
帧关联分别收集因果责任区间和唯一同进程 DrawFrames 帧号的函数事实。
借用已计算函数，测量通过批内共享的 interval 能力执行，图示依赖列表只投影
原有顺序，不推断新关联。完整查询基线和帧边界测试用于防止入口漏改。

### 批量与恢复取证维护

函数交集计划、竞争区间计划与竞争线程测量分别维护；查询顺序和位置回填
不能改变，operator 继续在批内复用。compact 覆盖计划不打开索引，实际读取
由窄 reader 适配；扩展失败保留已有覆盖和事实对象。
恢复请求保留原线程/范围/预算/前沿，图查询在 Sleep 收集组合处装配。
不能重启根节点、修改 token/generation 或扩大查询 profile 来掩盖事实缺口。
`test_batch_resume_contracts.py` 与已有 compact、前沿和 engine 恢复测试共同
验证边界，所有冻结基线继续保留。

### 继续运行维护

普通运行与 continue 的相对/绝对假设构建共用
`engine._observation_hypotheses`，规则仍只在公共分析层维护。
continue 的选择、源/token 校验与查询、重算、聚合、发布分别编排。
不要把解析失败改成根因，不要改变源检查、事实加载和 token 校验的顺序。
源事实按 source_id 复用，原图引用与每个观察的追加预算保持独立。

取消或发布前失败保留上一代分析；再次 continue 可复用已完成的查询。
报告失败保留已发布的新一代，可单独 render 修复，不能为了原子化而回滚。
未选择的前沿可以保留全局 limitation，但不把成功完成的指定继续标为 partial。
`test_continuation_workflow.py` 固定这些边界；不要自动打开报告。

### 事实准备维护

指标来源、源清单、片段规划、延迟查询计划、查询执行与基线帧关联分别维护。
一轮运行只保留一种 jank 来源；外部帧定位前后都执行既有线程排除。
源清单借用 raw 与测量对象，浅缓存仅依赖定位进该源的指标，不能退回按
同 side 的全部指标构建依赖。未标注片段先做全局紧凑规划再查询。

浅观察和正常对照保持两个独立缓存阶段，仅在二者均 cold 且 compact
尚未 hydration 时共享查询；空列表是有效命中，任一 cohort 为空保留
原独立任务。组合处装配查询能力和批量缓存接口，不在缓存或展示层推断根因。
基线缺失源跳过，但原纳秒帧范围及微秒最小窗口保留。
`test_fact_preparation.py` 和已有真实 compact 集成、局部缓存失效测试
固定这些约定；所有冻结基线保持原样。

### 正式验证和统计投影维护

总体验证先筛选完成的假设身份，候选假设和完整矩阵仍保留用于诊断。
正式覆盖与影响归因使用完成假设的矩阵；candidate 覆盖字段保留旧计算。
分组保存所有选中的目标异常，正式分组是独立子集，批量提示不能截断。
不能通过正式投影重排或替换 finding 原始第一条统计根因。

普通运行和 continue 共用目标异常/跨帧排序，其历史筛选差异保持显式。
状态、验收、覆盖、限制及结果组装只投影已计算证据，不能重新查询或判定根因。
`test_run_validation.py`、完整输出基线、故障恢复和继续运行等价对照固定
这些边界；结构重构不能通过重建基线改变统计口径。
