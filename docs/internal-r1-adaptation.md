# R1：当前内存数据接入与真实运行验收

你是内部 Codax Engineering 适配 Agent。R0 已经完成，只执行本任务。本文优先于旧 I/D 任务和旧 R1 提示，不要重跑 R0，不要进入 R2。

## 1. 本轮不做的事情

不建设历史存储或按任务查询；不传 analysis_id；不导出快照、不保存原始输入、不做快照哈希审批。只传 blocking_threads，禁止重复传 wakeup_blocking_threads。不改 PerfSage 源码、测试或模板，不用合成数据作为真实接入验收。

## 2. 复用 R0 的真实入口

在已确认的“后校验完成 → 当前 frame_df → 报告调用”位置加薄适配，已符合契约的代码不重写。不擅自推测内部函数名称。已有字段保持原样，在一个边界映射到 PerfSage。

输入形式仍为每行 perfsage_context 的 DataFrame；每个 context 遵守 contracts/perfsage-context.schema.json 2.1。analysis_id 不传。每帧由 trace_path_id + function_name 唯一标识，不新增 frame_id。

完整结构参考 `examples/perfsage_context_v21_complete.json`；该文件只用于理解结构和自动化契约回归，生产适配必须填入当前真实数据，禁止复制样例值通过验收。

blocking_threads 是所有已识别出的直接/间接阻塞主线程的线程统计对象列表。thread_name、cost 必需；cost 为累计阻塞主线程时长（ms）。其余实际能提供的状态时长、priority、mean_supply、io_file、caller、waiting_lock 一并传，不能只传线程名。顺序不是唤醒关系；缺失不填0。

high_load_threads 每项只传 thread_name 和 cpu_load；cpu_load 是当前帧区间内按算力折算的等效大核运行时长，内部原始 us 必须在适配边界转换为 ms。不传 running_time，不把 cpu_load 当作0至1比例。io_file 每项只传 path 和 count，不传单个文件的 extensions。多余字段会被2.1契约拒绝，不得捕获后删除字段冒充通过。

availability 按真实执行状态填写：成功有记录 available；成功确认无记录 empty；未执行 not_extracted；不支持 unsupported；执行失败 error。无法判断时先询问用户，禁止统一填 available/empty。

匹配基线的数据放 comparison.baseline_context，使用 frame_func_info、blocking_threads、io_file 等相同结构；调度汇总在 comparison.baseline_metrics。来源必须是实际匹配基线帧，不复制目标数据或按比例推算。参见 baseline-evidence-contract.md。未匹配按既有 comparison 契约表达。

## 3. 在当前调用链中验收（推荐，不要求额外查询接口）

```python
from perfsage.live_contract_acceptance import verify_live_payload

# current_contexts 从当前生产 frame_df 的 perfsage_context 列取得；
# 原为 JSON 字符串时先按现有逻辑解析，不重新生成结论。
result = verify_live_payload({"contexts": current_contexts})
```

该函数在内存中检查严格契约、唯一帧键和 PerfSage 实际消费数量，不写文件、不调用模型。失败抛出 LiveAcceptanceError；本机结构化日志会逐条记录 context_index（从0开始）、context_number（从1开始）、精确到缺失/多余字段的 json_path、rule_code、expected、actual_type 和 remediation，但不会记录真实字段值。`reason_code`与具体`rule_code`保持一致。对外异常仍使用脱敏错误码；排查时必须读取它前面的`stage=input_contract_validation`日志，不得只上报 CONTEXT_INVALID，也不要捕获异常后继续报告 PASS。

例如缺少应用名时必须能够直接看到`json_path=$.scene.app_name`、`rule_code=REQUIRED_FIELD_MISSING`和“从真实上游数据补充”的修复动作；非法JSON必须输出`json_path=$.perfsage_context`、`rule_code=INVALID_JSON`，不能把解析失败转换为空对象后继续。日志给出的修复动作只用于定位真实数据生产逻辑，禁止为通过门禁填充样例、占位符或无依据默认值。

如果现有自动化必须命令行启动，可在内部提供 `def fetch_frame_contexts() -> dict` 无参桥接函数，正常执行一次真实生产流程，返回 `{"contexts": current_contexts}`。它不是历史查询、不是全局缓存，也不读取样例文件。模块名由内部真实工程路径决定。

```text
python ../PerfSage/scripts/run_live_contract_gate.py --engineering-root . --module <内部真实桥接模块>
```

两种方式任选其一，不要求为了验收创建第二套业务接口。契约验收不调用模型。正式报告接入必须阅读 [从真实数据到 HTML 的调用方式](internal-report-entry-adaptation.md)，采用一次 generate() 的完整入口，不在原有模型调用之外重复增加工作流。报告接入需同时完成该文档的真实验收清单。

## 4. 本阶段用例和通过条件

| 编号 | 使用的数据/执行方式 | 必须检查 |
|---|---|---|
| R1-A | 当前真实生产对比数据 | 契约通过，输入帧数等于消费数，没有重复键 |
| R1-B | 同次运行的适配前源数据与适配后数据，在内存中对照 | 帧键集合相同；逐帧核对目标/匹配基线帧号、场景、根因ID/类别/来源/证据/归因时长；换算单位逐项核对，不只比较总条数 |
| R1-C | 实际存在的匹配与未匹配样本 | 基线丢帧、基线未丢帧、未匹配三种情况分别正确，不伪造缺少的分支 |
| R1-D | 实际提取状态 | 未提取和空结果可追溯到真实调用状态；blocking_threads 唯一，基线事实不复制目标 |
| R1-E | PerfSage 已提供的自动化异常测试 | 缺字段、重复帧、证据变更等测试通过；它们只验证门禁，不能替代 A–D |

```text
python -m pytest tests/test_contract_v21.py tests/test_live_contract_acceptance.py tests/test_comparison_facts.py -q
```

上述 pytest 命令在 PerfSage 目录、已安装项目的环境运行。它使用合成单元数据，不能作为真实适配完成证明。不得修改这些测试来通过。

R1-B 的字段映射对账由内部沿 R0 已确认的实际源字段实现，必须调用真实生产适配代码。不能将适配后的数据复制为 expected 再比较自己。若已有独立转换预期，可在同次内存中调用 verify_live_payload(actual, expected) 逐字段比较；不要求文件保存。

R1-C/D 若本次没有真实样本，记录具体未覆盖分支，状态为“部分通过/待验收”，不能构造生产样本补齐或宣称全部通过。源码和数据来源仍需用户抽查，任何程序 PASS 都不独立证明数据库来源真实。

## 5. 提交结果并停止

若出现`CONTEXT_INVALID`，先处理同一次控制台输出中所有`stage=input_contract_validation`事件，按`context_number → json_path → rule_code → expected/actual_type → remediation`逐条修复。若出现`PERFSAGE_CONSUMPTION_FAILED`，保留`stage=perfsage_consumption`的JSON日志：`DUPLICATE_FRAME_KEY`会给出冲突的两个context位置，`ROOT_CAUSE_CATEGORY_CONFLICT`会给出冲突的两个根因类别位置；其他内部异常使用`exception_type`和`code_locations`定位PerfSage消费层。只在内网核对原始值，不通过改类别、修改真实帧键或丢弃帧绕过校验。该日志不包含输入值，无需打印整个DataFrame或原始异常正文。

只提交脱敏结果：实际接入文件/符号、映射修改项、运行命令或调用位置、退出码、源帧数/传入帧数/消费帧数、覆盖分支、未覆盖项、待确认问题。不得附真实证据正文或全量输入。verify_live_payload 的 PASS 仅表示契约消费通过；其 source_comparison_performed=false 时，必须另行完成 R1-B，不能称已自动核对源数据。

A–E完成后继续执行独立的 [R1-T：按需Trace取证Provider适配](internal-trace-provider-adaptation.md)。R1与R1-T均完成并经用户确认后，本阶段才算验收通过。发生契约表达不了真实业务的情况，报给用户和外部，不修改 PerfSage 或测试来绕过。
