# A16 验真交接

## G02 建立独立工程验收实例

### 实施设计与认领

2026-10-18，仅执行 G02，不开展 E05、Q01 或下一个任务。

已完整读取 AGENTS、implementation-v2 README、priority-and-depth、G02、D00–D18 和 design-inventory；核对 G00 的 ledger 子任务、A00-handoff G00、g00-design-map、io-freeze、integration-checklist、实际 core-check/audit 收据。G00 为 implemented/confirmed，收据 scope 仅协调核准，不转记为产品验收。

独占新增路径：`tests/g02_acceptance/`（实例、冻结摘要、执行适配、验收检查说明）及本文。运行收据仅写 `outputs/sprint-20261018-a16-g02/` 下的独立目录。不写原 ledger、公共测试、产品源码、架构合同或 RS2 文件；RS2 所有权和 U-WORK/U-RESPONSE/U-OPPORTUNITY/U-KNOWLEDGE/U-ASSISTANT 均继续由原 owner 对齐。

局部契约 `g02-independent-suite/1` / `g02-engineering-receipt/1` 仅用于离线验收，不是产品 ABI 或新增业务接口。预先固定输入、独立期望、零错误晋升门槛、身份及基线摘要；运行器没有 regenerate/update 基线入口。实例来自独立手工推导的合成 Trace、日志和结构化输入，不导入开发测试 helper，不从产品输出反向生成期望，不编造真实应用、操作或产品标签。

实际路径分两类：

- 现有可独立执行的产品边界：`workbench.assistant.validate_plan/plan`、`assistant_actions.resolve_job/validate_parameters`、`workbench.contracts.public_job`、`vnext.history_snapshots.freeze_history`；Python 只测试已归属 Python 的准入、交互和保存。
- 原生/新契约场景：记录 `vnext.native_execution._request → native_unit.execute → analysis_unit.cpp → unit_sources/unit_investigation/unit_comparison/unit_population` 及各 owner 目标模块。没有 G01 候选源码/库/构建收据绑定时不加载默认 DLL、不启动 Python oracle、不把静态存在或固定结果 JSON 当产品通过。未对齐接口只冻结业务不变量和 owner 引用，不猜精确共享签名。

异常保持区分：产品拒绝/取消/部分结果、无候选构建、接口未交、期望不满足、冻结资料被改、工程环境失败。性能、正确性、源码核验、生产批准和真实收益分开；合成输入不提供商业构建版本和真实收益证明。

后续本任务实际改动、运行命令与结果追加如下，不改本段初始门槛。

### 冻结交付与实际检查（2026-10-18）

G02 的独立实例建立工作已交付；本节不是 Q01 全产品验收，也不表示五条主线已实现。供 A00 核收并更新原台账，本任务未修改 ledger、RS2 或其他在途文件。

新增文件均在认领范围：

- `tests/g02_acceptance/suite.json`：70 个实例，五条主线分别为 11/14/13/7/25 个；逐个包含 `id/track/objectives/input/expected/expected_basis/negative_control/product_path/adapter`，未交接口另有 `wait_for/acceptance_assertions`。
- `tests/g02_acceptance/capabilities.json`：现有 51 个 ACTIONS 的完整动作清单和验收要求；逐项实际业务验收状态为 `not_run`，不能将清单覆盖算成动作执行通过。
- `tests/g02_acceptance/inputs/`：独立手写 Running、等待、正常、坏源四份 ftrace；一份响应日志；一份来自仓库公开默认配置的副本。合成来源在实例中明确标记，未提供真实业务标签或私人配置。
- `tests/g02_acceptance/freeze.json`：固定全部输入/期望/动作矩阵，登记 37 份开发 fixture 的开工摘要及 8 份既有冻结基线摘要。身份 `A16-G02-independent-20261018-v1`；SHA256 为 `3ae8f05118cb612476e7c63c71bd9f7d9257ea4ffb97caaa173a5d127395d112`，冻结后未重写。
- `tests/g02_acceptance/run_acceptance.py`、`test_harness.py`、`README.md`：已有接口的验收装配、断言、自检和使用说明。没有新增产品算法、Python 根因回退或共享字段。

原始输入的独立推导：43ms 全 Running；另一帧为 Running 4ms、Sleep 38ms、Runnable 1ms，唤醒方 PID 27182，禁止归因函数自身负载；正常帧 8ms、门槛 20ms；损坏记录不得成功。日志使用触发 1ms、数据就绪 8ms、业务完成 10ms、可见 14ms 及 15ms 不可信注入文本，明确不是当前已接通的日志 schema。匹配/改善、暴露量和身份错误、跨桶不可相加、方案冲突、确认/幂等/恢复等期望均在实际实现消费前固定；未通过改结果维持门槛。

已有能力实际接线复用 `assistant.validate_plan/plan`、`assistant_actions.resolve_job/validate_parameters`、`contracts.public_job`、`history_snapshots.freeze_history`。直接调用真实函数；只注入禁止外部模型调用的失败函数，以及历史读取计数/恢复时禁止重选的存储回调。实际异常类型及返回字段在逐例收据中保存：错误输入拒绝、目标歧义、路径越界、秘密拒绝、取消请求状态和历史篡改/缺失分别断言，未执行取消或修改实际业务应用。

版本/接口：验收输入 `g02-independent-suite/1`，冻结 `g02-independent-freeze/1`，收据 `g02-engineering-receipt/1`；原生钩子沿用现有 ABI 1、`_request`、`implementation_identity/execute` 和原 `.build.json` 的 `artifact_sha256/sources/compiler`。原生库必须显式绑定当前生产源及必要 TU，摘要不符先拒绝，不加载默认 DLL。生产源码版本以收据 `source_before` 的逐文件 SHA256 固定，不能以 HEAD 代表在途工作树。运行器最终 SHA256 为 `852bed2ad1f5b5bc2ce3ce60ea5341a40890bcb5c406ca6037dc29843377dfdc`；自检程序为 `68bc2a2dd5a8462c7a6a411a4bd00ac1f73d456ab9ebf78f0d4c12dd03461125`。

实际执行与证据：

| 检查 | 实际结果 | 收据/说明 |
| --- | --- | --- |
| G00 实际前置核对 | core-check 与 audit 均 errors=[]；85 个节点、45 个实施节点、32 RP、8 RG、7 个负例拒绝；用户语义测试 9 项零失败/错误/跳过 | `outputs/sprint-20261018-a00/g00/core-check.json`、`audit.json`、`tests-user.xml`；仅协调核准，不是产品通过 |
| `runtime/venv/Scripts/python.exe tests/g02_acceptance/test_harness.py` | 最终 11 项通过，exit 0，0.398s | `outputs/sprint-20261018-a16-g02/machinery-002.log`；验收工具自检，不能加到产品通过数 |
| `runtime/venv/Scripts/python.exe tests/g02_acceptance/run_acceptance.py --output outputs/sprint-20261018-a16-g02/engineering-002` | 16 passed、54 not_run，exit 0；1.1545071s；`changed_sources=[]`、`native_called=false` | `engineering-002/receipt.json`，SHA256 `2a6c4abf23558f9f650bafa5144caee7fe89be8a86cf442689c50e0294da8b0a`；这段耗时是小型边界验收成本，不是 Trace 吞吐 |
| 冻结与范围检查 | 冻结 SHA 未变；8 份旧基线执行前后匹配；自身文本无行末空白，own-path diff check 无错误 | 未修改、重生或更新任何旧基线；没有产品源文件改动 |

16 个已执行产品实例为历史保存/复用/篡改/缺失 3 项和助手准入/交互/状态边界 13 项。首次工程运行的 `engineering-001/receipt.json` 保留，不覆盖；加入冻结清单权威 SHA 校验后使用新目录复核。自检首次有 3 个系统 Temp ACL 环境错误，未改独立期望；改为本任务独占 outputs 下保留负例副本后通过。该环境错误不计产品失败，也不冒称初次全过。

### 等待项与交领航对齐

- 4 个原生 Trace 实例：已有真实调用适配，但本轮没有调用。核对到 G01 的 `outputs/sprint-20261018-a01/g01/build.json` 为 returncode=1、candidate=null，日志报 `native dependencies changed during build; candidate was not accepted`；不能把其中 smoke 输出或旧库当候选通过。该构建收据核对时 SHA256 为 `19989a939183b70175e1f4a2c308544989a910658039ca424da2f9dcc1d58f1f`。待 A01 明确交付源码绑定候选与 `.build.json` 后，由获分配的后续验收消费本批固定输入。
- 其余 50 个实例：输入、独立期望、实际目标路径已冻结；等待 suite 中逐例列出的 R13/R14、O04/O05/O02/S03/S04、V01、C10–C13/P01 等 owner 的正式契约/实现。U-WORK/U-RESPONSE/U-OPPORTUNITY/U-KNOWLEDGE/U-ASSISTANT 及 U-RS2 仍交 A00 与原 owner 核准，不自行发明共享 ABI 或改公共头。
- 性能：防退化门槛已固定为每模式五次、同构建/范围/输入/配置/缓存方式，中位耗时与完整进程树 USS 峰值各不超过参考 1.05 倍；测量器、确切参考制品/硬件/4000 份数据集尚未交付，`not_measured`，不提供加速或容量结论。
- 正确性仅上述边界部分通过；源码研究核验不属于此次工程检查；真实设备版本兼容、真实业务收益均未评估，生产批准未请求。未自动打开报告、发布、调用外部模型或修改业务应用。

G02 止于本批独立实例及其实际可执行边界证据，不自动启动 E05、Q01 或其他未分配任务。

## N01 独立工程复核（A00 自动调度）

### 独立期望与范围

本次未参与 A02 实现，只复核 N01。初始独立期望固定为：原始合成 ftrace 的目标 A/B 各含一个 43ms 长帧，基线 A/B 各含一个 8ms 正常帧；20ms 检测条件下不得混淆目标、基线或来源身份。原生收据保存后恢复应复用已提交文件并重放外层回调，随后归并保存和生成报告；取消或身份拒绝不得进入发布。不会从最终分析 JSON 反推期望，不替换 native_unit.execute/reduce，不改生产、作者测试或冻结基线。

独占新增 `tests/g02_acceptance/test_n01_publish_native.py`，运行/静态审计仅在 `outputs/sprint-20261018-a16/auto-n01/`。实走路径设计为 `_execute_jobs → prepare_sources → native_unit.execute → _save_outcome`，恢复 `_saved/_load_outcome`，然后 `publish_receipts → stage_derived_receipts → native_unit.reduce → native_result_projection → publish_trace → Catalog/persist_analysis/报告`。宿主仅提供独立目录、真实 Catalog、冻结配置和 publication_guard；无伪造最终分析。范围不包括 H01 新历史摘要装配或 Q01 全产品验收。

静态独立审阅原 G01 XML，16 个失败精确为 14 个 `_sources_identity` 和 2 个 `_frozen_history` 旧私有模块引用，原收据 SHA256 `c8b90dcbfc907cad8bb7a869ef4f9dc64bb04f29c906ef9db2e9a1148e5d4730`。当前生产只增加既有 `stage_derived_receipts` 导入，AST 确认仅一个绑定且未复建两个旧私有函数；静态收据 `auto-n01/static-audit.json`。这类失败是测试入口陈旧；遗漏导入则是版本发布实际 NameError 缺陷，两者分开登记。

原生候选必须由 A01 明确交付，核对候选库/sidecar/逐源码 SHA 和实际 ABI 1；未交付时跳过独立原生用例，不加载默认 DLL。后续真实结果追加，不预填通过。

Python 相关回归的独立复跑：`runtime/venv/Scripts/python.exe -m pytest tests/test_native_unit_orchestration.py tests/test_native_execution_n01.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a16/auto-n01/python-user-tmp --junitxml outputs/sprint-20261018-a16/auto-n01/python-user.xml`，当前用户上下文最终 **27 passed，31.35s，exit 0**。第一次是父输出目录尚未创建导致 24 个 fixture 错误/3 passed；XML 创建该目录后再次沙箱运行遇 pytest tmp WinError5（包括退出清理），不计产品失败或成功。两次原 XML 和最终通过 XML 保留，未改生产/测试断言或系统权限。独立原生文件 collect-only 为 2 tests，3.87s，exit0，只有测试收集证据。候选就绪后真实原生执行由 `auto-n01/run_native.py` 记录确切 argv、库摘要、stdout、XML 和耗时。

### H01 全局摘要桥接的独立边界（只登记，未执行）

按 A00 要求静态核对 A04 的 H01 提案，作为后续单独接线验收入口；不混入 N01 完成数。预固定以下外部不变量：同一选定历史快照含一个正常 metric 样本、一个未知样本及明确帧人口时，将当前输入拆为一个、两个或更多 case，最终历史 sample_count/normal_samples/unknown_samples 及 populations 都必须与单次全局输入相同，不能随 case 数倍增。historical metric records 与帧 exposure 分母分别验证，不以 findings 数重算。

请求、checkpoint、continuation 和 reduce 绑定同一 history-summary-input/1.snapshot_identity；重启后当前历史文件变化、被删除或新增其它任务都不能替换冻结摘要。冲突快照应拒绝或保留明确冲突，不能挑最后一个；空当前目标、全改善、没有问题组时仍须保留所选历史人口。旧 v1 没有摘要时明确 not_recorded，不从当前文件回填，缺值仍 unknown/null。上述测试必须从正式冻结/装配/原生全局 reduce/保存读回运行；仅显式调用单元 plan_comparisons 通过不能替代多 case 全局验收。当前 native_execution 尚未装配该 envelope，由 A00 派 A01/A02/V05 对齐后再执行，本任务不代写产品或声称已验证。

### N01 trace/version 函数边界实际原生结果

实际候选为 `outputs/sprint-20261018-a01/g01/auto-refresh/attempt-1/candidate/perfsage-g01.dll`，独立重算 SHA256 `f05c4a629b8904e7f38f73cc09bf19d5e3d436a52111da0953d598404ad83f22`；实际加载 ABI=1、artifact_sha256 相同，sidecar SHA256 `796e1a53f749aa3412904243c8360d68769c7d67d38d7fc022167acd1e529988`。逐项核对 build.sources 与当前源码；最终 `attempt-2/candidate.json` 的 source_drift、python_drift 均为空，library_drift=false。未用默认/旧 DLL 或 Python 求解回退，execute/reduce 未替换。

第一轮 `native-1.xml/.log` 保留 **1 failed / 1 passed，36.63s，外层67.665s**：失败是本次新增独立测试把自动检测的 metrics 错当全量正常人口。源码 `native/unit_scopes.cpp::metric_record`（约351行）明确 count=1/is_anomalous=true，`auto_duration_scopes`（1360行起）只在帧长超过门槛时产 metric。实际正常帧另在 FrameDirectory/`operation_frame_inventory` 与 `jank_reference` 保存；不能将 baseline metrics=[]推为缺失，也不能把空列表补成0。另核出本次 fixture 起初用了旧 thresholds 键，实际仍为33.3ms；第二轮改为正式 `jank_detection.frame_duration_ms=20` 并断言保存的阈值，原始43ms/8ms输入和独立业务期望不变。未修改产品或冻结基线；第一轮原始请求/返回、结果检查资料及失败收据均保留。

第二轮按真实契约补强正常人口/引用/完整覆盖断言，同一候选执行完整两项：

```powershell
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/auto-n01/run_native.py outputs/sprint-20261018-a01/g01/auto-refresh/attempt-1/candidate/perfsage-g01.dll f05c4a629b8904e7f38f73cc09bf19d5e3d436a52111da0953d598404ad83f22 2
```

实际 **2 passed，23.14s，外层44.118s，exit0**，见 `native-2.xml/.log`、`native-command-2.json`；原始请求/原生返回/保存结果/执行证据在 `attempt-2/`。固定事实为4份原始 ftrace、每份7条事件、2个真实 C++ 整单元及全局 reduce；Python只做准备、校验、保存和发布。真实 Catalog、analysis.json/reconciliation.json/report.html 均生成并读回；报告360331 bytes，未打开浏览器。

- 两个目标各43ms、两个基线各8ms，四个 source_id 全保留；重复内容的 A/B 仍有独立 observation/source 身份。保存结果有4条 findings，其中2条 target异常、2条 baseline的 `jank_reference`；不能将4条 findings当4次丢帧。
- `operation_frame_inventory` 为 frame_count=4、normal_frames=2、anomaly_frames=2、unknown_frames=0；完整4行 `operation_frame_observations` 的 side/source/duration/detection_state/is_jank逐项核对，omitted=0。coverage.status=complete、target_jank_frames=2、baseline_reference_observations=2。
- 每个 target 的真实 `comparison.frame_match.status=baseline_normal`，引用分别绑定 baseline-A/B 的真实 normal reference，measurement_coverage=complete；缺 CPU 频率仍为 null。metrics只保留2条真实target anomaly，各count1、threshold_ms20；不由空baseline metrics推正常。
- 完成检查点恢复的两项均 cache_hit=true，文件SHA及mtime不变、原生结果和外层回调重放相同；没有重复人口或重复发布，首根因名称/机制/函数、原observation和states保持。此处是完成checkpoint复用，不能称为fact恢复或解析加速。
- 坏checksum真实送入同一 native reduce，返回 `NativeUnitRejected: native receipt integrity check failed`，发布回调0次，已有analysis字节不变。pre-cancel由真实native_unit边界拒绝；非法foreign lineage和持久cancel请求均无发布。未执行实际业务任务取消。

局部成本：第一次两个整单元分别612.772/897.168ms；完成checkpoint恢复18.234/14.273ms；包含准备、原生、检查点、归并、保存及报告的正例16.542s。这里只记录小型工程样例，未测进程树USS或4000份吞吐，不据此宣称规模收益。

**边界与剩余项：**本轮仅为 N01 trace/version 正式函数边界的独立局部通过，不是HTTP上传/版本下载/助手全套，不足以关闭 N01 任务书的“三类入口”完成项；窗口/startup最小实际原生持久化读回由 A00 后续另派。合成输入无操作目录，因此真实保存的operation alignment仍为 operation_catalog_empty/unmatched，未冒称操作匹配已验收；H01全局桥接也未执行。真实设备/商业兼容/实际收益仍由用户验证。

额外诊断已报 A00，未越权修复：合成结果 `fragment_inventory.sources[*].source_diagnostics` 有 `recovery_status=failed`、`recovery_error='boundary identity integer is not a durable fact scalar'`，随后完整解析的源仍observed、帧人口完整。它不能被本轮checkpoint恢复通过掩盖，需由fact缓存原owner/V04另行定位；本轮不将其当作已验证fact恢复或擅自修改C++。本任务没有产品源码、原作者测试、共享契约、默认库、服务或冻结基线改动。

## N01 剩余窗口/启动入口独立验收

仅接 A00 单独派发，复用上节 trace/version 收据，新增 `tests/g02_acceptance/test_n01_modes_native.py` 和 `outputs/sprint-20261018-a16/auto-n01-modes/`，不修改旧独立测试、产品、作者测试或冻结基线。核对现有控制台委托路径：`tasks.submit_window_task/submit_startup_task → window_tasks.execute_window_task → mode_execution.run_rows/run_startup_inputs → _execute_jobs → native_unit.execute/_save_outcome → _reduce/native_unit.reduce → publish_mode_result → result.json/analysis.json/report.html`。此处直接从控制台实际使用的 task facade 提交，保留冻结输入、范围验证、owner/lease/cancel及发布门禁；不是HTTP全产品验收。

运行前固定7项期望：独立原始ftrace为5.001–5.044s单个43ms应用帧，Fence显式窗口应找到701帧；6.000–6.010s范围外窗口必须保留且不能正常成功，反向范围在准入拒绝。公开 `tests/fixtures/native_parallel/1/startup-aosp.ftrace` 的launch有frame91、主线程draw在2.030s闭合、RT在2.040s闭合，但没有scheduler和应用完成证据，所以真实启动应partial、首帧观察与完成未知分开。分别测全Trace自动启动和显式1.970–2.040s启动窗口；删除整个绘帧尾部仅保留launch lifecycle时不得生成已观察到的首帧，普通doFrame不能冒充启动。两类入口排队取消后不进入原生/发布。有效任务显式恢复保持窗口/启动身份与人口，不要求未完成单元假装可成功缓存。

候选固定为前节f05c4a…/ABI1，不复用默认DLL；新增夹具同时绑定当前Python的window_tasks/mode_execution/native_execution/checkpoints/publication/projection/history及原生全部sidecar sources，运行前后漂移检查。A00确认A04完成生产和测试修订后才开始实跑；H01桥接与新R14响应均不作为本任务隐含前置。实际运行结果另行追加。

### 首轮结果：显式窗口真实生产阻塞

`runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/auto-n01-modes/run_checks.py 1`，当前用户上下文执行，**2 failed / 5 passed，51.82s，外层62.445s，exit1**；命令、XML和stdout分别为 `command-1.json`、`native-1.xml/.log`。测试源码SHA256 `1afda96fe3c71ae2b646db0b30dcd5bfac583f9002fed97486b033e4b4e28bd0`；`attempt-1/binding.json` 绑定当前f05c4a…库及131项生产源/头、7份Python模块，native_drift/python_drift均为空、library_drift=false。

两项失败属于同一真实装配缺陷，已交A00派原owner处理，独立测试和生产均未由A16改动：`mode_execution.run_rows` 第53行构造 `freeze_sources(...aliases={path:[row['trace'] ...]})`，但实际 `window_inputs.acquire_traces` 在返回prepared rows时明确删除trace，改存local_trace/trace_key。Fence显式窗口、startup显式窗口均在正式任务路径报 `KeyError: 'trace'`，还未构建原生请求，不能称为C++计算失败。原始输入合法且已通过validate_window_rows/acquire/scan；不通过手填prepared.trace或替换函数绕开。别名修复应由owner保留原始冻结输入到实际源的对应，不能仅伪填本地路径而丢失原URL/source_contexts关联，也不能把凭据带入无关日志。

5项实际通过：全Trace自动startup经正式task→run_startup_inputs→真实native execute/reduce→analysis/result/report保存并读回，首帧91 observed但整体partial/完成not_observed；显式resume仍1个startup、稳定身份不增人口；缺绘帧端点和普通帧无launch的两种输入均保持非成功、无伪首帧；两种mode排队取消均无原生检查点、result或report发布。产物分别为 `attempt-1/automatic-startup.json`、`missing-endpoint.json`、`ordinary-traffic.json`、`cancel-fence-gap.json`、`cancel-startup.json`。此轮没有人为生成最终分析JSON。

未执行到的断言必须保留为未验证：Fence有效/范围外窗口结果、该入口恢复、反向区间准入，以及显式startup窗口结束/首帧/保存恢复。当前N01三入口整体仍不能关闭；等待owner修复后同一原生候选重跑原7项，不改冻结基线或把旧DLL当当前实现。

### A02 窄修复后的原7项独立复验

A00确认生产稳定后单独派发复验。本轮**没有改动7项测试、输入生成或期望**，测试SHA仍 `1afda96fe3c71ae2b646db0b30dcd5bfac583f9002fed97486b033e4b4e28bd0`。预检实际匹配 `mode_execution.py=badb1e522eed4f9e768a3d7d7edfe1c3cf1520627df9772da8ab82b97eca16d2`、`history_snapshots.py=ace992c1738f0fa3834ec0f06b636074ff7ebd32f92c23f759bf5d082f8775f2` 和同一f05c4a…/ABI1库，见 `preflight-2.json`。RS2-4 C++补丁本轮仍未应用，核对的是原候选当前生产源；未替换默认库或部署。

```powershell
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/auto-n01-modes/preflight_2.py
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/auto-n01-modes/run_checks.py 2
```

当前用户上下文、新独占work-2/attempt-2，**7 passed，45.88s，外层55.581s，exit0**。`native-2.xml/.log`、`command-2.json` 保留确切命令、用例名、耗时和退出码；`attempt-2/binding.json` 的native_drift/python_drift均为空、library_drift=false。首轮5 passed/2 failed、旧源码SHA、KeyError调用栈及其delivery.json全部保留，本次收据另写 `delivery-recheck-2.json`。

原阻塞已在真实消费者链上消除：Fence显式窗口、startup显式窗口均经原task facade/owner与范围门禁，进入 `_execute_jobs → native_unit.execute`、真实收据保存、`native_unit.reduce → publish_mode_result` 并实际生成result/report；startup同时analysis.json读回一致。未手填prepared.trace、未替换execute/reduce、未通过旧DLL或手造最终JSON绕开。

- Fence有效范围实际找到43ms/701帧，范围外行保留outside_trace且无details/findings，不误作正常完成；两行恢复顺序、候选和人口不增加，反向区间准入拒绝均执行通过。
- 全Trace自动启动与显式startup窗口各保留1个startup，首帧91/observed和completion not_observed分开；无scheduler保持partial。显式窗口结束确为2.040s。两入口恢复startup_id/source/start/end与startup_count不变。
- 缺绘帧端点保持非成功、无假首帧；普通帧不会生成startup；两类排队取消均没有原生检查点/结果/报告发布。所有7项原断言原样执行通过。

N01已有三入口的最小执行与持久化读回现具证据：普通trace/version复用前节2项真实原生收据，本轮补齐Fence窗口与startup（包括自动及显式窗口）。可以将 **N01-WINDOW-TRACE-ALIAS** 记为修复且独立复验通过；是否关闭完整任务由A00按其它既有工程证据登记，不能把这些小型样例称作HTTP全产品验收。

边界继续保留：未测本轮HTTP/版本下载/助手、mode运行中取消、原生预算耗尽、完成顺序与字节背压组合矩阵、USS/4000份吞吐或真实设备效果。上轮27项编排边界和2项trace/version原生仅作原证据引用，未重复运行、未增加通过数。H01全局摘要桥接不在本轮范围，也不是N01隐含前置；前节fact缓存identity scalar诊断仍另交原owner/V04，不因这7项通过被消除。A16本轮仅写复验产物和本文，未修生产或冻结基线。

## N01 资源/完整性补充独立核验

本次由A00另派，只补前述未覆盖项，不重跑已通过三入口端到端。读取当前AGENTS/N01/ledger及原收据，核对case_batches/case_scheduler/source_lifecycle/checkpoints/execution实际契约。唯一新增测试 `tests/g02_acceptance/test_n01_resource_contracts.py`，运行产物 `outputs/sprint-20261018-a16/n01-resource-checks/`；不写生产/C++/公共测试/台账/冻结基线。

固定10项，分两类记录：6项Python边界核验真实业务分组/调度/保存门禁，受控callback不是原生分析。包括目标A/B基线A/B、两个执行共8源在输入反转/交错后完整分组；3slots在先提交慢任务时回收快任务slot、继续接单且输出原顺序；已知/未知原始大小按字节驻留，计算结束但未消费时不释放raw额度；过大case在任何工作前拒绝；明确替换native execute的受控运行中晚成功，实际_save_outcome取消门禁拒绝，不提交检查点或回调。

另4项实际原生使用**新**RS2候选41c295…，历史f05仅引用旧收据。Running及缺scheduler两个合成输入分别使用大device/inode（UINT64_MAX-16、INT64_MAX+124）的file_identity/local_copy_identity；新子进程冷解析写factasset，删除raw，另一个新进程仅依赖磁盘asset恢复，核事实全投影/结论/人口/未知一致、无checkpoint或会话复用，并核pre-cancel不改asset。另测真实2-event预算耗尽失败，以及一目标/一正常基线/一坏基线在正反源顺序下保留完整源状态、部分失败和可测人口。程序不会用最终JSON代替原生计算。

候选固定 `outputs/sprint-20261018-rs2-4/recovery-identity/candidate/perfsage-recovery.dll`，SHA256 `41c2952317eceac9d809a7ba9821e6cad39e7d340aa023b8cdd816041ed5d433`、unit_sources `88fece641acb2837d59516d75f3b7e69d44495954c2059661d7d5847fee7d93c`，sidecar及当前生产源前后核验；当前用户+新独占目录避开已知pytest沙箱ACL错误。新任务不把H01全局桥接加为前置，不进行部署或默认库替换。后续实际结果追加。


### N01 资源核验最终交付（41c295 新候选）

- 输入/边界：复核 N01、现有台账及本人的 trace/version、三入口独立收据后，只新增 `tests/g02_acceptance/test_n01_resource_contracts.py`，产物位于 `outputs/sprint-20261018-a16/n01-resource-checks/`；未改产品、公共测试、C++、冻结基线或默认库，未部署。
- 最终检查：`set PYTHONUTF8=1&& runtime\venv\Scripts\python.exe outputs/sprint-20261018-a16/n01-resource-checks/run_checks.py 2`，当前用户、新独占 `work-2`，exit 0，**10 passed / 0 failed / 0 skipped**。XML suite 39.009s，pytest 控制台 39.10s，外层 43.180s。`tests-2.xml`、`command-2.json` 和 `delivery.json` 为可复核记录。最终交付再次重算候选、全部登记 native 源与五项 Python 生产模块：source_drift=[]、python_drift=[]，未用旧 DLL。
- Python 6 项：实际 `case_batches.source_batches` 保留目标 A/B、基线 A/B 的两执行周期八来源及源顺序；实际 `case_scheduler.prepared_batches` 验证完成顺序释放计算槽位、总槽位有界、消费顺序稳定；已知/未知大小两种下载字节预留在计算完成后仍保持到消费释放；超容量在工作前拒绝；`_execute_jobs`/`_save_outcome` 真实提交守卫拒绝运行中取消后的迟到成功。**最后一项明确替换 execute/prepare_sources 为受控阻塞替身，只证明 Python 提交边界，不冒称实际 native 运行中取消。** 本地非归属文件不计入下载驻留字节，未将该约定宣称进程 RSS 上限。
- 原生 4 项：显式绑定 `outputs/sprint-20261018-rs2-4/recovery-identity/candidate/perfsage-recovery.dll`，SHA256 `41c2952317eceac9d809a7ba9821e6cad39e7d340aa023b8cdd816041ed5d433`、ABI 1、sidecar SHA256 `2489cbe4ece34b08d0065aa52f8d056339020b753f16a5f02fabfdba0a0ac6f1`，`unit_sources.cpp` SHA256 `88fece641acb2837d59516d75f3b7e69d44495954c2059661d7d5847fee7d93c`。生成原始合成 ftrace，真实 execute 冷解析/写 factasset，删除 raw 后新进程从磁盘恢复；device=`UINT64_MAX-16`、inode=`INT64_MAX+124` 原始身份精确保留。Running PID 91756→95324，unknown PID 85352→89704；均不同进程、无 checkpoint/session 命中。通过事实 C API 投影全部 facts 精确相等，全部 analysis 在下述四项审计变化外精确相等；unknown 仍为证据不足/未解释，pre-cancel 为 NativeUnitCancelled 且 asset 未改。
- 独立恢复审计边界：仅在先断言 cold=`saved`、restore=`reused` 后归一四个精确路径的 `recovery_status`：`findings[0].source_status.diagnostics`、`findings[0].result.source_status.diagnostics`、`fragment_inventory.sources[0].source_diagnostics`、`frame_inventory.source_fact_inventory[0].source_diagnostics`。没有移除整个 source_status、其他审计字段或业务结论。
- 实际预算负例：max_events_per_trace=2 对七事件输入，整体 failed、来源 budget_exhausted、error_code=parse_budget_exhausted、findings=[]；不得当正常或普通已完成。实际部分坏基线及反序输入：整体 partial、好目标/正常基线 observed、坏基线 failed；人口 2=1 异常+1 正常，target_jank_frames=1，failed=1，观察 ID/调度状态/机制按源一致，坏基线无伪结论。
- 首轮记录完整保留：7 passed / 3 failed（`tests-1.xml`、`tests-1.log`、`command-1.json`、`differences-1.json`、`work-1`）。两项为新独立测试直接比较运行期 saved→reused 的四字段，另一项将精确预算状态误写为一般 failed；已独立核对真实完整差异、经领航核准后只改本人新期望，非产品修复或冻结更新。事实首轮也已相等。
- 局部成本：Running 冷/恢复原生工作 0.1468/0.0916s，unknown 0.1137/0.0857s，包含绑定、execute 及完整事实投影，不是纯解析 benchmark；未测进程峰值内存或 4000 份真实规模。完整 raw 请求/返回、PID、原生身份、XML 与差异均在专属目录。
- N01 建议：结合已保存的真实 trace/version 发布读回、三入口最小执行/恢复及本次资源/完整性结果，可以关闭 **N01 已明确的最小执行/读回与资源契约工程范围**。先前三入口收据仍明确绑定历史 f05 候选，不能伪称在本次新库完整重跑；本次仅新增四项实际新库核验。未测 whole HTTP、真实业务效果、真实大规模及实际 native 运行中取消，分别保留为后续集成/业务验收边界，whole HTTP 不是 N01 隐含完成前置。H01 全局桥接仍由原任务负责，不新增为 N01 前置。本任务到此结束，未自动开展后续任务。

## H01：A02 人口摘要正式装配的独立子集验收

仅接 A00 本次窄任务，读 AGENTS、架构合同/迁移、V2 优先级与 H01/G02、原台账及 A02 交接，保护现有脏树及 RS2。只新增 `tests/g02_acceptance/test_h01_independent.py`、专属 `outputs/sprint-20261018-a16/h01-assembly-independent/`，追加本文；没有生产、作者/旧测试、冻结基线或默认库修改。合成原始 ftrace 构造可复用，但独立期望、负例及检查由本验收定义；所有 execute/reduce 观察器均委托真实函数并原样返回真实结果，不替换内核结果或使用 Python 求解器。

输入摘要核验：A02 delivery SHA256=`f4237cf092749a90f5aba00873b3623999effea03287783d7a4d6ff9af8bca89`；显式加载 A01 `perfsage-h01-global.dll` SHA256=`9fee1662bf36f3ecfc8c3413ed1f2804fa601f8bd6150c4afcb820d893a530dd`，sidecar=`7d56c462e334fb3f8eadb793ff01d1466c06fca73e1fbdaeb99139b342abf8f7`、ABI1。运行前后及交付时重算 131 项 native 源/头、作者 6 Python 与作者测试摘要，均无漂移；不以旧候选、未编译源或默认回退验收。

实际接线与独立结果：

- 实际 UploadSink/prepare、`worker.execute_job` 产生 Fence 模式已发布 `result.json`，再由显式 history_ids 授权 → 按 saved kind 的 published artifact path/sha 生成精确 locator → freeze → 真正 native 全局 reduce → worker 注册 analysis/report。选中只含授权 engine_run_id，保留已存 run_id 或绑定合法缺省身份，原历史档字节未改；不猜同级目录。服务配置中的隐式 history_runs、注入 refs 在无显式选择的同数据任务中清空。
- 选中历史与未选的同输入任务：完整 primary_conclusion 对象及顺序精确相等，均为 measure/function_load、影响 79ms；findings=1、frame_count=1。不是只比较空标题或过滤审计字段。两者报告 SHA 相同也明确表明本轮没有验收 A07 专门历史展示。
- 三份原始 Trace 经三个真正 native execute、一个 global reduce；当前帧人口3，历史两份各10帧不按 case 倍增。正常 metric count=0、未知 count=null 分开，未注册一项为 unavailable。逐单元没有复制历史摘要，只有全局入口携带同一冻结 envelope；删除原档后完成任务恢复保持冻结字节与人口相同。
- 真正 wakeup frontier 续查：初始1节点 →3节点、剩余frontier0，generation2；执行了新的 native execute 和 global reduce，再保存 analysis/report。原档删除并在同路径放入损坏的更新正文，ResultReader 路径守卫证明未读该 live 档；冻结字节、历史人口与 finding 数不变。篡改 order 的 summary identity 在新的 native 调用前拒绝。
- 四个 IO/选择负例分别检查：预先已删除的注册文件为 unavailable/saved_result_missing；错摘要、错 run_id、夹带非选中 refs 均拒绝且不发布 snapshot。另一个真实 Store 授权负例：不同项目的历史引用在 native 调用/结果注册前拒绝。
- 另以只读 SQLite 查询及文件读取验证 prior-mode、selected、unselected 三份 registered report 的 SHA、实际 HTML 与应用名，分别303439/313727/313727字节；未自动打开报告或浏览器。

检查命令：`runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/h01-assembly-independent/run_checks.py`，当前用户新独占 basetemp。首轮 **7 passed / 1 failed，pytest suite22.500s、runner24.974s**；唯一失败是本人新增测试误认为所有实际 Fence result 都无 run_id，实际生产者含合法身份。修正为检查已授权身份和原档字节未改，产品、旧测试/冻结均未改；首轮 XML/log 保留。仅重验变化项：设置 `A16_H01_ATTEMPT=2`、`A16_H01_FILTER=worker_explicit` 后同命令，**1 passed / 7 deselected，suite21.369s、runner23.874s、exit0**。两轮共8个不同场景最终通过，不把8+1算9个覆盖，也未机械重复作者112项。

成功场景保留14次真实原生调用（8 execute、6 reduce），每次 schema/摘要/是否含历史/耗时保存于 `*.native.json`。合成样例 observed median：execute42.796ms、reduce41.797ms，包含 ABI 序列化；不属于纯解析、冷缓存或比较性能试验，不能外推4000份吞吐，进程树 USS 未测为 null。`checks-1/2.json/xml/log`、`worker-proof.json`、`population-proof.json`、`continuation-proof.json`、`report-readback.json`、source-before/after/final、local-cost 与机器 `delivery.json` 在专属目录。本人范围 git diff --check 通过。

裁决：**接收 H01 人口摘要装配这一明确子集**，不是完整历史问题复查或 H01 全任务闭环。真实未决仍为 A04/A01/A00 的跨 Catalog 修订目录覆盖：空目录缺覆盖证明时当前内核可能输出 checked/new，本轮不得据人口成功掩盖。A07 历史明细只读呈现另验；HTTP部署、真实设备/商业效果、全仓回归、实际 native 运行中取消及真实规模/USS均未验。不派发后续，不部署/发布、重启、删除用户数据或改变业务应用。

## H01 / U02 / R13：新成熟子集独立验收准备（未执行）

仅接 A00 新任务；本节不复用9fee旧人口接线验收充当新增能力通过。已读当前AGENTS、架构契约、V2优先级/任务书与原ledger、A04真实目录合同/生产接线、A10最终有界实现设计及源/公共patch、A11端点合同和RG3独立RP12.P01/RP11.P02裁决。A01仍唯一负责合入与构建；本人只写新独占 `tests/g02_acceptance/test_mature_native_independent.py`、`outputs/sprint-20261018-a16/mature-integration-independent/` 并追加本文，不改生产、公共smoke、旧测试或冻结。

已完成可执行验收代码准备，共21个参数化场景；具体独立期望及路径见专属 `acceptance-plan.md`：

- H01真实正常历史task发布→SQLite→首次freeze→case/global新native→保存报告/恢复；已发布空目录与异Catalog/缺run/陈旧发布水位分开；一个缺目录不能抹掉另一个known正匹配；order绑定拒绝删双字段伪装旧快照，目录complete不表示机制反证充分。
- U02原始43ms运行工作、缺调度、300同名work容量、长unit身份；同代analysis/receipt、新增query=0、原首结论/调度责任/帧人口保持。正常基础人口examined=null；双侧及重复receipt不增人口，真实native收据仅移除可选字段的旧信封保留not_recorded/unknown；Fence有效/框外窗口和显式启动保存恢复。
- R13正式自动startup任务的两种skip-only保留3.210s RS提交fallback，普通draw名称含skip仍走3.320s合法相关等待，无提交保持端点未知；未来kind或显式未知不因旧字段/claim升级呈现。自动startup完整枚举明确未实现，不能输出完整U02人口。
- 实际C ABI预取消返回5并释放结果、原2事件预算exhausted不得正常。未声称运行中取消。
- 专属 `work_evidence_independent.cpp` 准备9组投影端口边界，涵盖同观测最弱scope、第33条冲突、长identity、错列宽/原调用身份/非法范围/取消、人口不全、旧收据、跨unit摘要。它使用明确的已审decision夹具，只验共同投影边界，不冒充根因引擎正例；将由同一新候选生产objects链接后实跑。

新runner拒绝缺少显式 `a16-mature-candidate-binding/1`；root交付新A01候选路径/artifact SHA/sidecar SHA/本轮Python source manifest后才可运行。测试逐项核sidecar生产源、当前Python和实际implementation_identity，前后guard，不永久锁旧9fee或旧6源。独立primitive要求另绑定同一候选/sidecar、生产objects及来源SHA、本人C++源与可执行文件SHA和实际编译链接argv；不能以作者smoke自报代替。

已运行仅为本人新Python文件AST、UTF-8/行尾等静态准备检查，见 `preparation-check.json`；`native_called=false/candidate_bound=false`。没有加载默认DLL或新旧候选、没有执行测试/primitive、没有构建或发布。现在按A00要求停止释放槽位，等新delivery后由root另派实际验收；不在线等待构建，不扩大到U02流式续片/自动startup全量覆盖、全部R13机制、HTTP/真实4000/USS或用户业务效果，不提前关闭任何任务。

### H01 / U02 / R13：r2 实际独立执行与裁决

A00单独派发后才执行，不使用9fee/c55旧库。精确绑定
`outputs/sprint-20261018-a01/mature-integration/r2/exact-candidate-binding.json`，SHA256
`f0978f1eb8a1a53b296ad06519b93df5c73cacc36322d8af5b80515ee88463a2`；实际新库
`f0867e7691bcea46873857a82b8a576d50d5d49396329484c23cab952e0eba3e`、sidecar
`4cb9c87af7b9f64eed41a83fd00a8233f7ea3b919ec04c01d563656b05a5de46`、ABI1。
两轮各自前后132项原生与284项Python摘要完全一致，交付再核同417文件（含pyproject）无漂移。
没有生产代码、作者/旧测试、冻结输出或默认库更改，没有部署/重启。

正式API的独立前提核对发现自动帧本来没有机制rule_version，不能把group.revision当作规则版本。
保留该自动帧为unknown/insufficient反例，另通过既有`submit_trace_task(metrics=...,source_bindings=...)`
输入合法冻结metric.rule_version作为known正例；不复制作者helper、不修改保存结果骗过内核。
缺首帧坐标时依status检查并用endpoint.get(timestamp_ns)，不强求不存在字段。原准备收据SHA
`6619d8fa276bfe0a89fa3508796093b851652bafc3736a1904aa0d5e2c43ce37`保留，执行前修订及依据
见`r2-pre-execution.json`，当前共22个不同参数化场景；primitive原C++源未改。

命令：`runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/mature-integration-independent/run_checks.py outputs/sprint-20261018-a01/mature-integration/r2/exact-candidate-binding.json`，
当前用户专属新basetemp，`A16_MATURE_ATTEMPT=1`。首轮**21 passed / 1 failed**，XML suite87.716s、
pytest87.83s、runner90.280s、exit1。唯一失败为本人新增的陈旧发布水位例把已有insufficient候选
也强求unknown；实际目录总review正确unknown/coverage=false、原因revision_outside_publication_watermark，
候选本身是insufficient/applicable_observation_missing、mechanism_check.complete=false。原合同明确保留
既有insufficient，不能为目录不完整抹掉该事实。A00核准后只修本人新断言，并新增精确水位及机制未完成
检查；`A16_MATURE_ATTEMPT=2`、`A16_MATURE_FILTER=stale_publication`同命令仅复验此项，
**1 passed / 21 deselected**，suite9.995s、pytest10.09s、runner13.987s、exit0。
最终22个不同场景通过，不累加成23个。首轮XML/log、所有真实请求与返回及精确修订patch保留，未发现需改
生产的缺陷。修订前执行测试正文已按记录SHA `2377f8d2414b3cfd683b673f731e70051e63b7aa164e6dfb8fd04cdfd19feadd`
精确重建，非无依据覆盖首轮证据。

本次实际通过的产品路径：

- 真实短帧历史由task执行/发布，再从真实SQLite读目录→首次原子freeze→case与global manifest同catalog identity→
  新native→analysis/HTML回读→恢复。合法已发布空目录才为目录范围checked/new；异Catalog、缺run保持unknown；
  陈旧水位保持unknown且现有候选insufficient。删除原analysis、增加live目录后恢复不回填，新order拒绝删除覆盖双字段
  的伪旧快照。checked附带catalog_coverage_and_review_attempts/absence_is_not_resolution，不视为机制完整或排除。
- 无rule_version的自动帧不能known；正式合法metric规则版本的同机制历史可known，即使另一所选目录缺失。
  每revision机制complete仍未升级，原完整primary对象保持，史审scope没有冒充业务finding。
- U02从真实原始ftrace经共用内核附加同代summary/receipt：已知43ms UniqueWork支持、缺scheduler未知、300同名work
  容量partial、长unit身份partial，原finding保留；contains不当dependency，代次缺失保持null，额外queries=0。
  普通8ms正常人口eligible1/examined=null；目标/正常基线与重复receipt不倍增，显式旧可选摘要信封为not_recorded/unknown。
  有效与outside的Fence两窗口保留未知完整度；显式启动完成仍未观测，均保存/报告/恢复保持原summary。
- R13正式自动startup task真实OH链：两种skip-only回退既有3.210s RS提交；正常draw名称含skip仍为3.320s合法相关
  Fence等待结束；无提交则status=not_observed且无坐标，不升级正常或送显。未来kind/显式未知标签均fail-closed。
  自动startup全人口枚举没有实现，实际summary维持not_recorded/null，不能称U02完整。
- 真实C ABI预取消返回5、已分配结果按free接口释放；2事件实际解析预算exhausted、无finding，不改正常或完整。Python
  callback预调用取消捷径另验，不将其冒称C++运行中取消。

**原始/正式task调用与primitive分列：**两轮含初轮失败夹具及其必要复验，完成52次实际native委托（28 execute、
24 reduce），另有1次直接C ABI预取消。每次原始请求/返回、schema与局部时间在attempt-1/2目录。独立CPP另为1次程序
执行/9组端口边界，不计入上述Trace调用或9份原始业务样本。程序由A01用同一r2的68生产objects链接，本人执行前核
对象、源、cache manifest、编译器摘要及584个唯一依赖；生产-O3，测试-O2/-UNDEBUG，编译/链接argv均绑定。
9组检查原始decision夹具的最弱scope、第33个冲突义务、长identity、错列宽/原调用/非法范围/取消、未知分母、旧摘要、
跨unit拒绝，原finding字节不变、查询0；这些是投影边界证据，不能当根因引擎证明合成decision的独立正例。

局部成本只为这批小型合成验收的观察值，委托计时还含诊断返回JSON写入：execute中位51.950ms、reduce49.396ms，
不是纯内核/冷热缓存或对照性能benchmark。52份附加摘要对的最大序列化29742bytes，最大derived_bytes26328、最大
预缴projection_reserved_bytes642332，均在有界合同内；预缴不是实测进程峰值。USS与真实Trace吞吐为null，不能外推4000份。

机器交付为本专属目录`delivery.json`；附`checks-1/2.json/xml/log`、`source-final.json`、`local-cost.json`、
`independent-test-revisions.json`及精确`independent-expectation-correction.patch`，本人范围空白检查通过。
**裁决：接收明确的H01目录纠错/U02有界摘要/R13端点成熟子集，不关闭三项全部任务。**U02 streaming/续片与自动startup
全量枚举、R13其余启动机制、专门历史展示、HTTP/安装态独立验收、真实业务/4000份/USS/运行中取消均未在此执行；真正
旧H01扩展前快照的新库恢复未单独重跑，本轮新order防降级与作者既有旧快照收据分开归属。任务完成即停，不自行开展后续。

## G02：M02 / U02共同预算及V01恢复的独立验收准备（未执行）

仅接A00本次明确子任务。已完整读取AGENTS、V2 README/priority、G02/D03/D13/D17、
原A16记录、当前ledger及架构合同/迁移相关边界，先核对共享脏树；不接管生产、RS2、公共头、
作者测试或冻结基线。独占新增`tests/g02_acceptance/test_m02_shared_budget_independent.py`，
本目录为`outputs/sprint-20261018-a16/m02-shared-budget/`；只有本文追加，无其他handoff修改。

局部实施设计：自行发射整数纳秒原始合成ftrace（latency.study/215、RT/216），经实际native
execute → 原`_save_outcome`/`_saved`/`_load_outcome` → verified reference → 真正global reduce；
检查权威unit section、实际资产SHA、反序/重复和raw删除后的重放。没有导入A03/A10作者helper、
没有Python求解/结果替身；调用观察器只委托真实函数。V01复用生产benchmark入口但独立核其
四缓存路径实际调用、全部差异、保存调用记录和USS采样完整性，不把内部未记录阶段填零。

准备17个测试函数/20个参数化独立场景，清单在`acceptance-plan.md`。覆盖正常基线、目标全改善、
插入/缺帧/错误操作/缺基线、跨source同操作、混合平台准入、共享预缴、容量后原96异常完整、
全局资产引用、旧可选字段、伪保存预算字段、损坏、真实预算与C ABI预取消，以及V01恢复。
特别增加A00审查指出的两项回归：9个RT近似候选的旧完整名单/reason不能被cap5截断；无RT泛化
近候选可quality=low，但不能填造旧渲染候选名单。正式一对一不变，score不当准确率。

本目录另准备`shared_budget_independent.cpp`的8组窄预算端口反例，明确root_cause_cases=0。
必须由A01使用最终同候选的实际生产objects链接，核cache/compiler/O3/依赖/test O2/-UNDEBUG及
argv后才执行；不把独立小程序当原始根因路径证据，更不能拿A10小程序自报替代独立验收。

新runner要求`a16-m02-budget-candidate-binding/1`：candidate/artifact SHA、sidecar SHA、
全部生产源和Python源、independent_primitives对象/编译绑定。显式拒绝旧f086，保留每次失败，
不会默认选库或重复覆盖attempt。M02/U02公共合同仍为待集成增量，ABI/缓存版本不因此变更。

实际只运行`runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/m02-shared-budget/check_preparation.py`
及本人范围空白检查：AST/UTF-8/无尾空白通过，17函数/20场景/8组准备记录完整。
测试SHA256=`62238b59e0f674999d7133ed85910c143ad0e2eefb84470e6bd4aec53bd2a7bc`，
独立CPP SHA256=`577f456a3338ed90248c1308470b28d8135975bbb7425ecb2957f0a9f242853a`，
完整准备收据`preparation-check.json`。**native_called=false、candidate_bound=false**；
未构建/加载新旧DLL、未运行pytest/primitive、未部署/重启。当前准备不是任何新能力通过。

等待项：A03/A10稳定最终补丁、A01一次合入的新库与实际作者验收、A00精确绑定后另派集中执行。
完整M03、U02流式/自动启动人口、全仓/HTTP/独立安装态、真实规模/业务收益不在本次窄准备的
通过声明中；不自动派发后续任务。可结束本次准备释放槽位，后续由A00明确followup执行。

### G02：M02 / U02共同预算及V01组合候选实际独立验收

A00明确GO后才执行，精确绑定
`outputs/sprint-20261018-a01/m02-budget-integration/exact-candidate-binding-2.json`，SHA256
`e82fb3dc4ee325ad42c5ebfdd625898d43cf76241adae488c1f1042ecbc0730d`。
实际新库SHA256=`6c1ab84ff915f1c3957cbb69c57e6f32d85f03256f6614b80aa390fd37f7f6c9`，
sidecar=`b042ec15a6da6f6c84dd2c8ac272e4d672a94b60030c6dd6c7f4b85cb21f887a`、ABI1。
没有使用f086旧库作为新能力证明。原132项native、284项Python及benchmark/知识资产/相关
组合文件共429项，实际每轮前后及交付重算均无漂移；没有生产、作者测试或冻结输出改动。

原准备正文62238b…保存在`prepared-original.py`。GO追加429组合guard及A00明确要求的
正式完成清理后资产检查，首次实际正文f4c425…另存在`first-executed.py`；不是覆盖原初稿。
最终21个不同场景有实际通过证据，统计依据`unique-scenario-evidence.json`：

- attempt1：沙箱pytest私有临时目录ACL导致21项setup错误，尚未进行native分析；完整XML/log
  留存。未改ACL、断言或产品，以已授权当前用户沙箱外新目录执行同一命令。
- attempt2：21项中13 passed / 8 failed，XML suite52.353s、runner54.054s。8组独立C++预算
  边界在此轮已亲自执行且通过；没有从作者自报或小程序输出复制结果。
- 8个首失败均为本人新增夹具前提：四项错把global原business根对象当execute的analysis包装；
  一个facade source_id违反既有source-前缀准入；一个V01初稿未识别已核准的实际资产重定位
  证明；两项普遍点位零IDF导致没有候选，尚未进入要测的近候选分支。完整raw和精确分类留存，
  不把这些错误归为产品故障，也不为其改求解器/阈值或冻结输出。
- 先仅在outputs暂存修订diff及实际新raw probes，A00实读并核准
  `a16-precondition-repair-approval.json`后才CAS独占新测试至SHA256
  `7206464804b1ac721cf9319ec9f00c9166f62b839d79ea5103955af403e0fa2f`，
  patch SHA256=`09f6ee1c778b8e803fb6de0a5ada617be1cd06d3b908279b696b81d4f306375d`。
- shared helper与禁止复制字段检查增强，因此A00要求集中复验所有受影响用例。attempt3
  **20 passed / 1 deselected，XML54.274s、runner56.059s、exit0**；排除的唯一一项为未改变的
  独立primitive测试，按A00明确要求携attempt2实际8组/68objects收据，没有再跑小程序。
  最终为20本轮+1既有未改场景的**21个唯一通过**，不把13+20或两轮计为34/42项覆盖。

命令为本目录`run_checks.py <上述精确binding>`；attempt3设置`A16_M02_ATTEMPT=3`、
`A16_M02_FILTER=not independent_budget_primitives`，新独占basetemp。全部失败/命令、XML/
完整请求返回、源前后记录、初稿与批准patch均保留。静态准备和环境失败不计入产品通过。

实际接线与反例：

- 原始整数纳秒ftrace经真正execute生成正常基线和目标异常、全改善仍保留异常基线人口；
  缺基线保留unknown/null。插入、缺帧、错误操作、相同操作跨source/反序、混合AOSP/OH准入
  全部实跑，保序一对一不增加配对，score只作相似度，正常实测不是机制完整反证。
- 两个原9候选零IDF输入保留为真实unmatched/no_compatible_candidates负例。独立probe第一版
  同source只有3个near也如实留存；第二版在同操作的9个独立基线source各加短正常对照，保持
  点位正权重及相同前序上下文，1ms偏移避免完全并列。真实新正例有RT时旧等价名单完整9条、
  原近似reason保留；无RT时旧名单为空。两者新审计名单均5条、near_count9、omitted4、
  quality=low、正式对应仍1条；没有截断旧业务名单或把新候选强塞旧名单。
- 96个不同工作真实异常及业务行完整，追加audit容量截断不截原人口；完整audit只在unit
  comparison_contract.frame_matching，业务finding/frame_matches无新详细副本。程序实际
  M02预缴传到U02；保存summary内伪超大预算不能授额，全局重新预缴，原findings保持。
- 原保存函数产出真实immutable references、精确checkpoint读回；两个unit global反序及重复
  不倍增，global只保留实际磁盘资产引用。删合成raw后从这些资产reduce保持匹配及工作摘要。
  旧可选字段缺失为not_recorded/未知分母null，embedded无注册资产只记unavailable；损坏
  SHA拒绝，真实解析预算耗尽不判正常。两次实际C ABI预取消返回5并释放owner，非运行中取消。
- 正式task facade提交/执行/发布完成后，真实`clean_completed_run`移除本任务合成case-inputs、
  local-tools、native-facts及tmp共18187bytes。available audit资产仍保存在
  native-unit-checkpoints，path/SHA/保存reference/section/unit实际读取正确；analysis/report
  字节保持，外部合成原始输入仍在。只清理自己创建的合成fixture，没有删除用户数据。
- V01本人真实运行2文件×3帧×2重复，冷解析/事实恢复/checkpoint恢复/结果复用均有真实调用
  与缓存证据。全量差异未删除，native_output_equal=false；checkpoint完整结果相等。
  事实恢复的资产path/SHA及相应预缴变化必须逐叶绑定verified owned-asset proof，不能只靠
  classification文本放行。本人另独立回读两轮benchmark共16个已注册unit资产、完整SHA/
  request/source/unit/section及原首结论/匹配计数，未调用作者读辅助函数作为独立真值。

独立C++程序8组由本人在attempt2亲自执行，输出
`{"independent_budget_groups_passed":8,"root_cause_cases":0,"additional_queries":0}`。
执行前核同新候选68个生产objects、cache manifests、584个依赖、编译器摘要、生产-O3/
测试-O2/-UNDEBUG及真实链接argv；这是预算端口证据，不冒充手造summary已由根因规则证明。
覆盖默认零、共同cap、两轴SIZE_MAX/耗尽empty、saved数字不能授额、非法旧身份拒绝、取消。

真实调用分列：两轮直接包装观察41次execute/16次reduce（含预期损坏拒绝）；4个实际benchmark
trial另16次execute/12次reduce；4次独立raw前提probe execute；另2次直接C ABI预取消和1次
primitive程序/8组。不同类别不合并成原始Trace场景数；每次记录在`native-call-inventory.json`。

局部成本为合成验收观察，不是速度对照：最终两重复的四阶段中位分别为2.387/1.665/1.399/
0.028s，包含诊断、保存和报告，OS冷缓存未控制。两次试验的worker子树采样峰值USS分别63868928/
61509632bytes，采样完整性逐条保存，不能当OS绝对高水位。最大新增M02预缴521736bytes，
最大共享预缴4283604bytes/字符串76614bytes均在合同内；这些是保守分配记账，不能当进程
USS。没有外推4000份吞吐或真实业务收益，也没有重跑旧库作提速对照。

机器交付`outputs/sprint-20261018-a16/m02-shared-budget/delivery.json`，SHA256
`e80d1783fa64ed6f2d71dba2f9671fa996d48d4d5f7334266b8159f7995b1036`。
交付装配需读取本轮当前用户私有pytest资产，沙箱同样拒绝时仅将只读校验/汇总命令提到已
授权当前用户环境，不改权限/产品，不重复分析。source-final、完整XML/log、成本、唯一场景、
注册资产再读和首失败分类均可复核。

裁决：接收本轮M02匹配审计/U02共享预算/V01四缓存与资产元数据的明确成熟组合子集。
这不是全仓或完整五主线完成；M03工作量/成本比较、U02 streaming/自动启动全人口、真实
运行中取消、独立安装/HTTP、真实设备/商业效果、4000份及绝对内存峰值仍未验收。
未部署、替换默认库或重启服务；交付完成即停止写入，后续由A00另派。

## G02-M03：下一组合的独立原始输入及typed边界准备（not_run）

仅接A00本次明确派发。重读AGENTS、priority/D13、当前M02已独立接收的原ledger及M03待实施
合同；核对脏树和A03/A01/A07的独占staging，未接管源码或他人测试。范围仅
`outputs/sprint-20261018-a16/m03-independent/`及本文追加。旧M02的21唯一场景、6c候选与
全部原始失败/验收记录保持；不能拿旧6c/f086作M03新能力证明。

局部准备落点：

- `raw_fixture.py`自行发射catalog.study/713、RT/714的整数纳秒ftrace，不导入作者fixture。
  `prepared-inputs/`10份实际原始输入及`prepared-inputs.json`逐文件SHA：次数2×3ms与1×3ms、
  单次6ms与3ms、正常20ms、原始100ms帧、含60ms Sleep的父区间，以及main→RT→main
  postAndWait链。原始B/E同线程嵌套和完整正时长检查通过；未进行产品解析/求解。
- `test_m03_independent.py`13函数/17参数化核心实例，准备真实native execute、原checkpoint
  保存/读回、global reduce/raw删除重放、全正常/完全改善、缺baseline/scheduler/workload、
  新增/消失工作、次数与CPU单次成本、父墙钟与Running分离、责任替换、错操作不强配、
  伪自授3N、双异source scalar去重合计、跨unit同source原拒绝及缺磁盘ref不可用。
  全部属于待执行测试，非通过证据。exact新候选/全生产和报告资源guard为强制前提。
- `index_boundaries.cpp`准备8组typed窄边界：真实小索引预缴、两个live共享32MiB计费与释放、
  host已有预缴后拒绝新分配、无Store未知、取消、owner持有寿命、错Store绑定及不连续原范围
  拒绝。待同最终候选生产objects/编译器/依赖链接并由本人执行；root_cause_cases=0。
  人工填满host预算counter只是typed拒绝例，不是实测分配32MiB或进程峰值。

原生计划的版本/接口暂依`comparison-measurements/1`、`work-measurement-comparison/1`和
原native execute/reduce/checkpoint合同；新候选绑定要求精确DLL/sidecar/combined source+
report资源及同对象primitive provenance，旧6c/f086明确拒绝。本轮没有生产接线修改。

实际只执行`runtime/venv/Scripts/python.exe outputs/sprint-20261018-a16/m03-independent/check_preparation.py`：
AST、UTF-8/空白、10份自产原始输入括号/时间合法性通过。`preparation-manifest.json`显式
status=prepared_not_run、native_called=false、pytest_called=false、candidate_bound=false。
没有构建/加载新旧DLL、没有执行pytest/typed程序或生产报告，没有部署/默认替换/重启。

真实待对齐/补齐后才能集中验收的项（不以准备文件掩盖）：

1. A03/A01/A07正在固定的global有界pair_comparisons、实际source分离证明/缺证明字段及
   完整unit_summary报告消费。需补真实unit→global→ResultStore→HTML/实际frameCard的
   数值可见性与只读检查，不能只unit已有字段就接收控制台能力。
2. 完全改善无卡片的unit_summary可见、旧unit缺测量/坏源/零eligible不冒完整、缺ref及超额
   省略、两个异样本防first-unit-wins，按最终字段补各自正反例。
3. M02/M03独立预缴合计后再交U02共同8MiB/256KiB，精确全局pair/ref省略及reservation
   字段；当前只准备unit自身512KiB/64KiB和source index32MiB/lifetime断言，未实测。
4. foundation首次/恢复的固定identity和消耗/精确复用、partial/取消不多授3N、授权窗口clip、
   不完整调用/负载和分布不全的未知；最终continuation和typed合同稳定后补充，不猜路径。

完整矩阵与每项真实待走路径在`acceptance-matrix.md`；本目录不是第二台账。A00继续统一
集成，待精确新候选后另followup本agent补最终接口场景并集中运行。此时按A00要求停止
写入、释放并发槽，不空等DLL，不自行接后续。真实4000/业务效果/绝对内存峰值仍不代验。

## G02 V01–M03 relocation 暂存独立审查（revise）

A00指定审查A02 manifest `83b6fe2095600db8194822b6c03a7acdb51bbddcccc0ded8216ae5e6fb66a0c8`。
仅写`outputs/sprint-20261018-a16/m03-relocation-review/`及本文；未改生产/作者/冻结。
判定revise：staged benchmark 540/587/612新增unit_outcomes保留两轮全量unit正文，
原逐unit IO验证退化为完整正文累计驻留。本人用真实loader+弱引用、2unit×2phase、每文件
相同1MiB合成正文实际复现：M03 helper入口4完整根存活、附加正文4194304B，tracemalloc
current4572285B/peak6676947B，返回后全释放；4次读取无第二遍IO。非USS/原生/规模估算。
要求原owner在既有loop逐unit验证M03，借用global refs/pair索引，仅保留有界compact证明；
不得存全outcome/measurement或第二遍IO，完整pair/summary/coverage和未知拒绝均保持。

实际69项IO独立执行：attempt1全69为临时目录ACL setup错误，XML/log保留；同命令按原
授权正常用户权限attempt2为69passed（pytest20.01s，runner23.1911448s）。20文件guard无漂移，
原classifier AST完全相同；检查M02 4ΔL/32ΔL、M03 8ΔL/32ΔL独立预缴及共享合计，rawdiff
完整、checkpoint无豁免。作者纯IO fixture/旧保存资产仅校验文件与分类，不充原生真值。
本轮native execute/reduce=0，无构建/部署/默认替换/重启。69通过不抵消资源缺陷。

完整review SHA111fb9afcb445bd7ad16396721df7a40b097567572b8a82e21c5ccc0dce13c37；
lifetime-1.json SHA1d738c983724f5f42d863c0be22aaf8ff0aa95701fcb063dcc3958301dbfdbd1；
checks-2.xml SHA43def4a91bb3a3db6cfa20f8ba1a0f87aa6bb9b71b7af8528b6b641ae74570ac。
剩余：A02流式修订后69+有界live/单遍IO复验；新原生组合尚未给最终guard，不宣称M03验收。

### G02-M03：追加报告/共享预算/恢复/平台独立准备（prepared_not_run）

按A00新授权，只在原m03-independent目录追加`test_m03_publication_independent.py`，旧17实例
及原prepared manifest保持不变。5函数/7参数化实例准备真实native保存/reduce→ResultStore→
prepare(frame_rows)→PreparedReportFrames→external_report→Jinja，并执行生产report.js的实际
workMeasurementComparison函数切片核对卡片文字/数值。原始Trace先删除再发布，按实际native
调用记录断言报告不重新求解；原第一根因不改、内部索引不泄入report_layout。

同时准备全正常/完全改善无目标卡片仍保留真实unit_summary、缺登记asset保持unavailable、
M02/M03分别预缴后U02共享合计与cap、pre-cancel无checkpoint后成功执行并由真实_execute_jobs
completed checkpoint callback重放且不再调用native/增授3N；双平台原始OnVsyncEvent与doFrame
合成输入按实际frame_directory平台合同各只准入对应人口。pre-cancel/completed replay不冒充
运行中取消或partial continuation验收。代码源已实际查看；没有用手造最终JSON代替新内核结果。

实际只做Python AST与源符号/字段审查，没有pytest、DLL加载、原生execute/reduce或报告生成。
publication-preparation-manifest.json SHA0501464114d540bd95c3b548cfd841422b733ab17913ea6d7e69bff5419bf33f，
显式prepared_not_run；最终combined guard未到，新candidate barebuild不能作为组合验收。
原source snapshot可能随A02rev2改变；正式执行前由root给exact guard并核对夹具前提，首次失败保留。
真实大cap省略/运行中取消/partial native恢复尚待最终原生执行，不以本轮准备声称完成。

### V01–M03 relocation rev2/rev3 独立复审：最终accepted（补丁层）

A00派发rev2后复核完整流式helper及严格classifier/保存资产合同。R1正文累计驻留已修复：
本人独立真实loader+checker弱引用probe在rev2及rev3各实跑2/16unit、双phase、每资产相同
1MiB无关正文。每版真实loader4/32次，每路径一次；live完整根最多2，context中不含加载的
outcome/analysis/measurement子树，返回根/子树全释放。rev3 traced peak4570273/4275699B，
含观察器，非USS/原生峰值/4000规模。无第二遍IO，原R1所有失败和初稿保留。

rev2本人实际70pass（XML13.901s，runner15.8098639s，18guard稳定）。R2为cap晚于索引建立，
A00交A02精确rev3；本人全模块AST证明唯一变化是原cap前移，原70测试AST不变/legacy SHA
相同，随后只实际执行新增2个refs/pairs超限guard：2pass/36deselected，pytest0.76s，19guard
稳定，per-unit identity索引访问为0。组合唯一用例72，不重复把70/72累加。两版首轮sandbox
ACL失败XML/log均保留，同命令正常用户权限新目录复验，未改ACL或断言。

最终绑定manifest e9340c9819072c373f530227b7fd22af2901b004c9c16beff22f3029185be36a；
benchmark8bc643a0732d7ede51b99ce1e55f4eb40056ac31f16d52cd5d71878bef2e8cc9，
tests92f4680b789e130f15bb5fbab8ff47f43949fcf23f54e6a4018d700008b18485。
严格原classifier/pairclassifier、全部rawdiff、checkpoint无豁免、所有获证asset身份/section/
完整pair库存/summary/coverage/未知拒绝、M02与M03独立delta及U02合计均保留。

最终产物`outputs/sprint-20261018-a16/m03-relocation-review/rev2/delivery.json`
SHA544c7a4e4783976f6a9d76e9188de4281f933e97b312f2025a3b106987525546；
`final-review.md` SHA74013cbd5386bc7d2d4bbc24b9264767c84d766f8bde498b2045c22f83b60b85。
原rev2/review.md的R2等待文本为历史稿，保留且由final-review明确收尾。

仅暂存文件IO/分类/资源修复accepted，不是新C++组合accepted。本轮native execute/reduce=0，
旧6c保存资产只读不加载DLL；未构建/默认替换/部署/重启，未改生产/作者/冻结。后续A01
按root唯一CAS；正式新candidate/最终组合guard、四cache/报告/共享预算原生行为另等GO。

### G02 M03 首轮作者返工独立审查输入（prepared，未验收）

A00派发A03来源状态行计费/两保存请求夹具，以及A02 progress写入/显式paired基准。
仅新增`outputs/sprint-20261018-a16/m03-author-repair-review/`，未改生产/作者/冻结。
已读当前源码、3bc集中首5fail与progress stderr、现有共享预算/恢复合同及作者未封暂存。
按实证分类：非空id的1024floor×4超过source4096，来源小状态行被必然省略是真缺陷；
两个saved请求裸manifest违反frozen_input.manifest封套，原内核拒绝正确；两V01失败同源
progress atomic replace WinError5，reader-only的14项12pass2fail不作通过。

实际仅做AST/指纹读取：A03暂存全部76条assert AST与原样相同，两修改函数分别8和4条，
只补两请求的manifest/kind/implementation/fingerprint合法封套；未运行新旧DLL/pytest。
prepared-inputs.json SHAdefbe7c5be44ba8ea7f5cc4adbcb16dd2bde9c76b6a401b2c80f67bbf2f33543。
prepared-review-inputs.md列两块精确验收：source已知五字段前置费且所有cap/未知不变、
不可用/无授权小行与多来源cap；progress专用NT/error/path六次155ms上界、generic_write
不变/永久错与取消传播；显式paired默认不变、真实双侧非空pair与四cache完整差异检查。
暂存输入只是point-in-time，不是最终guard；等待A03/A02密封manifest和root后续GO，
不用3bc旧candidate证明源码修复生效，不把复制预算常量的小exe代实际生产内核验收。

### G02 M03返工：IO-only独立accepted

绑定A02 progress-io/rev2 manifest cd6e9b03310de4d5ec4aaa5e89a0c5032ed0e79587a63cd03d030a09ca0b877c，
benchmark8bc→65ebea62279482fc817b6bdc950cdc4aedece46cbce3477baa8d095e875daa53。
本人完整模块AST证明只有新增_write_progress及3个严格root/progress.json调用改名；generic
_write、父reader、strict分类/资产/分析规则其余完全不变。NT+PermissionError5/32+准确
filename.tmp→filename2目标才退避，6attempt/总sleep155ms，持续错第6次、非目标错、
取消/MemoryError与退避中异常照旧传播，不把权威文件写入或分析任务拿来重试。

本人实际15个唯一检查passed（pytest29.29s/runner31.2473026s，17guardstable）；首15项
私有临时目录ACL setup errors保留，同命令正常用户权限新目录跑，没有改ACL/断言。
实测5000次原写22个最终replace失败/11.3359491s，新writer0/13.4952927s；父read错误
59/73仍存在。500无争用median2.4613/2.78305ms、P953.5117/7.2146ms，非提速证据。
进度sleep上限非总IO时限，父真实wall包含成本。旧reader-only失败资料保持，不计其
11portable重复为26unique。本轮native execute/reduce0。
产物outputs/sprint-20261018-a16/m03-author-repair-review/io/delivery.json
SHA5c820b618fbed26f494c3b06aa31f194ccea74463a18403774e5e6e0f06b0475；review.md列全部边界。
此处只accepted IO工程补丁，paired及实际new candidate四cache另审。

### G02 M03返工：source stub两目标独立accepted（CAS/构建准入）

绑定A03 final-manifest96d3b49b2128b596298eca28d753af67f2eb44cbab6e2f2bde8a9b4f1268adf2，
CPP6f3bc807→31b79d2f5f81a1f93ddcb887cf1c5142ebbaac54388549c26c34edaefadf5d56；
测试5711865c→1e7654d34a49490a451df3a5ecf31e3f7e3f455aceedee657622b3eab306abd1。
完整diff仅source_stub_strings实际5keys/有界values保守字符串费+5nodes及两source stub，
原Quota/constants/source_admit逐字不变；32KiB/4096子cap、4live/转义、M03/sharedcap不变。
未知/人口/检测/计数/配对/原首根因不改。测试全76assert与原AST相同，整模块只补两已有
frozen_input合法封套；原18业务测试保持。作者旧3bc两fixture2pass只解释封套，非新计费验证。

本人从精确staged源直接提取真实helper/Quota/constants/完整source_admit lambda，实际
O3/Wall/Wextra/Werror编译并执行：9status×ID组合、4000typedstub只2准入3998省略、
reserved21504B/3328strings、exhausted prior拒绝，37guard无漂移。首自有main未使用抽入
两常量Werror失败保留；第二main仅打印常量，不降Werror/优化/断言，编译4.6307805s、
运行1.0356697s，含进程启动非整机性能。不是完整source row CABI或4000Trace验收。
产物outputs/sprint-20261018-a16/m03-author-repair-review/source/delivery.json
SHAdd604f95483d49cd7a1fe436722628df3101d17c311b5b56c1764d01949b3d16；checks-2.json
SHA1c59713f9bfb09e3059b47fb5936f5b1b6caa6de13d007630dbc854bc904cd5c。
仅允许root核准A01两文件唯一CAS与新构建，new candidate raw/全18/独立正式场景另待GO。

两块均未改生产/作者/冻结、未默认库替换/部署/重启。paired新真实事实已收到：原size2
2T2B各unit共4pair但global合法保留3/omit1，原件保留为partial/proof not_established，
不得提高cap或放宽omitted0；独立新增size1完整小case不替换原size2，repeats2四cache，
side计数独立、target吞吐只target。paired最终补丁仍待作者密封/独立审查，未宣称已验收。

### G02 paired补丁独立审查：revise R1（未知side不能默认为目标）

A00派发A02 paired manifest75b95598d39830a44ccebdd4dfa70fe579dbff384afa64518682b072a89a572b，
benchmark65ebea→f03e69c1ecc9ce2caa9a2fe1fd64fb7b18e4c3ad1a255a2827bed2b6d024bc32。
完整函数AST只_run_native_trial/run_native_benchmark两函数改，strict/progress其余均原样；
默认0时spec/kwargs/布局不变，既有接入组合点合法，target帧/字节吞吐分母仍仅target，
baseline另列不冒总量。本人实际10local兼容/非法入参检查passed（3.15s/runner5.6236148s），
首10私有临时目录ACL setup失败完整保留，同命令正常用户权限新目录过，guard无漂移。
模拟进程passed不充native通过，9public+1author对照不重复计为19。

真实缺陷R1：新增paired目标计数metric.get('side','target')把缺字段算目标，None/非法side
双侧计数漏掉而没有unknown准入。本次实际从绑定staged AST抽两计数及metrics条件执行，
missing/None/illegal三反例均错误pass，原始输入和真实结果保存在unknown-side-counterexamples。
要求原A02只paired严格target/base、显式unknown_side_metrics并检查unknown==0；默认single
行为完全不变。本人未改作者或生产，不因10local绿就接收。

独立真实保存负例：核登记6raw/asset SHA及两unit的真实内容/源身份，原size2 target4/base4，
unit4pairs→global3/omit1、eligible2/ref1；同份savedglobal调用原strictproof实际返回
not_established/measurement_reference_population_incomplete，0新增native。A frame1 2T2B×
repeat2完整四cache计划和B原frame2合法省略负例已固定，原B保留，不扩cap/豁免omitted0，
不把合法省略当人口缺测或完整等价。新104裸candidate未在本轮执行，正式全链等root GO。

产物outputs/sprint-20261018-a16/m03-author-repair-review/paired/delivery.json
SHA8dc6bc42094c50534f651fed3d68d7db2ea6d164c0f29bf2b4452d168d1e501d，review.md有最小修订。
剩余A02 R1密封返工/复审及最终freshnative A实验；本轮0native/构建/部署/默认替换/重启，
仅独占outputs及本文追加；首失败/旧资料/冻结均保留。

### G02 paired R1 rev2独立复审：accepted（补丁层）

A00授权复核75192fc64cccb892ff6c434ee6efa8b6d494f6042dc54abb4b9f6c7a0b46393d密封，
benchmark65ebea→c8342e26d91fd6a41629d7362462fe9c119db41370313eaceb973e5671052e6e，
新public test f5f87c30fdd00f119a814dbd6b6c7489cd998893732a5fc68fe183d1986ec201。
R1只在paired要求metrics list/dict行、严格target/base、显式unknown计数并检查unknown0；
缺/None/非法/额外unknown不默认目标或漏计。默认single-side原字段/计数/布局保持。
本人准确staged AST实跑原3反例全拒绝，额外bool/list/dict侧3负例、6坏容器/行拒绝，
明确双侧正例通过。完整AST相对f03仅worker变；generator/default/strict/progress及两个
目标吞吐表达式完全相同，baseline另列、target分母不取总量。

本人实际密封24local通过（pytest4.51s/runner9.5193087s，28guard无漂移），首24setup
私有目录ACL失败保留，同命令正常用户权限新目录复跑，不改ACL/断言。原10已含其中，
不计为34；public23无作者outputs路径依赖。mock子进程passed只测准入/spec，非native。
原B真实3bc保存资产/SHA读回、现strictproof仍not_established及原incomplete reason；
A/B实验plan SHA bfda97f0…不变，原size2省略负例保留，不放宽omitted0/cap或替换为A。

产物outputs/sprint-20261018-a16/m03-author-repair-review/paired/rev2/delivery.json
SHAcf9a8e97ecc0c2d55611488f552fd2ced71f003ec3709be4b39fea456c602871；review.md
SHA5025a243d16a2572944f9fbe126d13b154696aeecc433078c628e08ed235ed7a；checks-2.xml
SHAa8794c7c29ea4b68b6500de7285d1187f5fadcb5ec489463e09f0ed89df4987e。
原revise和首反例保留。只accepted补丁工程准入，允许root核准A01唯一CAS；新104完整
raw/report/typed和实际A四cache仍待最终binding/GO。本轮0native/构建/生产改/作者改/
冻结改/默认替换/部署/重启，交接后停写，不自动开展正式CABI验收。

### S01独立接收：只读准入与当前r2首轮（待夹具路径核准）

A00本次另派S01，与M03验收分开。实际核作者delivery b6d050d45dca677c7ae02c4e7a339e8994977a9675568dbb5789693622fba951，
121静态项及所有artifact SHA；原159/10 XML实际存在且10为159子集，不相加。15个关键
advisor/验证器/知识/适配器源与原S01/currentr2相同，134native源全部与1041003f…/55d342a3…
侧车绑定。20recipes=6实际L2/14缺adapter仍unknown，五condition投影沿最终resolve_checked，
仅ready精确setprop捕获动作kindconfiguration有意变化，source content不认证设备部署。
实际producer business→project_optimization_advice→resolve_checked，报告仅投影既有方案。

先prepared_not_run，收到root明确基准结束GO后才执行现r2最少4场景。首轮sandbox4setup ACL
错误/0native保留；正常用户权限同命令首次真实运行6execute/0reduce，结果1pass3fail，源
guard稳定。三fail均完整ledger比较，各仅两个/mechanisms/[0,1]/evidence_refs/0不同，
准确对应不同fixture目录的真实p1.ftrace路径；metrics/groups/formal_groups/frame_inventory/
impact/jank与实际budget_receipt均相同，原root/ID/范围/hypotheses已过。
未把它提前归为产品缺陷，未修改assert或归一化路径。

全部首6raw/test/calls/source-after已封attempt2-first-evidence。first-functional-differences.json
SHAf391dbf0ff694434c4a135221ec8cc5550ca7ba899a64ecdeaf0e6024587d86f。
暂存最小夹具修订仅让各execute复用一module合成Trace目录、只外部证据变化，保全assertAST：
前e8acef570927dcd96b3f1135f85ac38bd29012e5e4f831de3930f2f85ce4b354→拟9cd54e08da8d8e364a0f101da501072936f68a762a99551c5dbf20b14d0f951b；
shared-input-fixture.patch SHA262b90b4e349651e6070ce9d4fc1b437f058a773b4dcbd1746863b757b56be70。
尚未应用，等root核准后集中四场景复验。无新构建/默认替换/服务变更/生产修改/旧DLL替代。

### S01独立接收最终accepted（当前r2工程子集）

root精确批准5672ea44368e7bd1099b7fbde8ac47dd7265d30c3227483002d3a6bdf058c3a2后，
独占夹具CAS到真实LF9cd54e…，37assert AST原样，统一合成Trace物理路径而不删/归一化
ledger叶。此前拟稿write_text CRLF物理fd852e…却误报内存LF9cd，原稿/patch/root初核失败
和原声明保留，另封fixture-physical-binding.json b0986b…及明确LF文件后才批准应用。

最终4唯一S-A/B/C场景全pass（1.61s），6execute/0reduce，当前1041003f…/55d342a3…，
134native/143总guard无漂移。两轮总实际12execute，旧1pass3fail和6raw封存，不计为5或8场景。
实际验证五condition全ready和精确捕获kindconfiguration、缺build全unknown候选/不产生动作、
仅上游发射字节不ready、proposal重放一致/快照搬迁ID不变/准入证据变化ID变，首root/
hypotheses/身份/范围/完整ledgers等统计及实际budget_receipt保持。candidate≠ready≠已实施≠
收益已验证，均未批准/未认证设备部署/估计收益null。15policy源等价+原159及strict10子集
只作为已核历史作者证据，不重复跑或冒本轮159；20recipe仅6adapter，14未知不晋升。

交付outputs/sprint-20261018-a16/s01-acceptance/delivery.json
SHA53015a075a7c344a6d7e32c6bd99562655d0b3e72514d2eb49422982140cf215；checks-3.xml
SHA23ce5e1ccd9a97a36b266963eea986c67df988a0e7ada02fcef68099e8dc0788，review.md完整。
无生产补丁/编译/默认替换/部署/重启/外部应用改动。仅S01代表性工程接收，用户真实业务、
其他14适配器和显式响应入口各由原owner/用户负责，未开展S02。按root同条GO随后接G02
正式M03新候选24+8独立原生验收，不与A02性能任务并发。


### G02 M03 final independent acceptance (104r2; engineering scope accepted)

Actual raw native acceptance used binding296987... / candidate1041003f... / sidecar55d342a3..., 134 production sources,69 O3objects and1123 guarded files. First actual24 scenarios:20pass4fail; the complete first XML/raw requests/results and all originals remain. Root683 checks approved exact three-private-test precondition repair039344... and separate test-only binding6f3ced..., production unchanged. Existing Assert ASTs unchanged;26 nonblocked fixture byte-equivalence probes establish the20 unaffected cases remain valid. Original missing-waking raw is preserved as a new partial/unknown negative.

Attempt3 actual only4 failed+1newnegative:5pass/0fail, pytest3.52s; unique final25passed, not additive29/49. Eight assert-active typed groups linked to same69 O3productionobjects actually passed once with leaked_index_bytes0; not rerun after test-only change. First sandbox24setupACL/0native remains. Actual successful calls31execute/10reduce across first+recheck, plus1actual reduce rejection;2preflight execute cancellations excluded from CABI counts.1123 before/after guards stable.

Real paths: rawftrace/native execute/save/load/reduce/ResultStore/prepare/PreparedReportFrames/external_report/Jinja/actualreport.js comparison renderer. RemovedTrace publication and identical[ref,ref] raw-delete reduce replay pass; complete checkpoint replay issues0newqueries. Real global pairs reach frame cards; normal/full-improvement unit summaries stay visible; missingassets/unknownworkload/missingwaking retain unknown/partial; nativepopulation/platform/postAndWait/Running/count/shared-budget contracts exercised. Additional readonly asset inventory9available-ref occurrences verified path/SHA/section and actualrenderer; its initial sandboxACL and reporter-only wrong unit_identity key preserved, separate v2 uses authoritative unit_ref. No production/testassert repair for that reporter.

Smallrawfixtures max native indexpeak4400B/live_after0, M03derived479520B/strings55728B, grants3or6, attemptedmax4. These are not processpeakUSS/RSS,4000scale or user-benefit validation. A02paired fourcache and realbusiness remain separate pending.

Delivery: outputs/sprint-20261018-a16/m03-independent/delivery.json SHA3597cbc77778ed960c18ad0a1eaaf20978e18fa061b5c5b2624f02d9787c0f20; checks-3.xml SHAea4a6b50864649b6f32780b54525255afbcf231292f7b028d28ba6ac36a46a56; combined-evidence.json SHAfe8a449a26195cb694e240b72e4b74a0ec14a0e18e1c4eb6d30fca2e1d472936. review.md lists all commands/paths/failed-premise classification/limits. All firstfailures, sealed original296binding and preimages retained. Native machine released toA00/A02 after final5; no rebuild/defaultDLL replacement/deployment/restart/frozen change. Stopwriting after handoff; no next task started.


### E01 A09+A13 combined independent staged review: REVISE

Reviewed E01/D06/D16 and actual producer native/unit_business -> project_optimization_advice -> finding.native_optimization_audit, with separate result base analysis. Reused exact saved104r2 result b1fc05bd... containing real function_load/reviewed_solution_knowledge_missing;0newCABI. A09 collector a134887c... passed actual top/legacy/equal/conflict/unknown boundaries in combined staged publisher->settings->newStore->collector->gaps.observe->read-only recovery. Source inventory/routing/report shell are explicit synthetic test inputs, not new native facts or implementation approval. Python association/IO responsibilities unchanged. No production CAS/installed path acceptance yet.

First independent15:9pass6fail,189guard stable. All6 ended at my fresh read-only catalog query with no initialized gap tables. Root e3f956... authorized one fixture provisioning gaps._initialize(self.e), all50Assert AST unchanged; the missing-table API restriction is separately recorded forC11, not swallowed toempty and no prod fix. Exact original/patch/failures kept. Rerun actual8pass because-k inadvertently selected2extra prior legacy/equal cases; immediately disclosed, XML retained, no third run. Nominal unique15allpass, not17/23.

GenuineR1/A13 independently reproduced: consume directory/lock setup before retry try causes actual gaps-as-file FileExistsError and lock-open PermissionError escape, pending attempts0 forever. Five additional independent invariants actually2fail3pass: setup errors fail expected durable five-attempt transition; actual lock busy uncharged and MemoryError/KeyboardInterrupt propagate/lock releases pass. Totalunique20=18pass2real failures, decisionREVISE regardless nominal15pass. R1-findings SHA feb08657ee758e07e35c1dd6012a678e461726ee5952a4416554c1abd46ee519; actualprobe4ec70e840847964ccc8b2da4561d5431ea236988e0ad9f9beb6d72aba6a1c01e; ownerA13 narrowrepair, no verifier source changes.

Actual coverage: publication/admission SQL rollback; frozen oldjob/configrequest injection ignored; latecancel/attempt rejects; observe->receipt crash recovery dedupes research;129repeated real findings128+1/hashonce/64refs; singlebackground threadclose; full native analysis bytes and task state remain unchanged; no implemented/approval activation fabricated. First15 pytest29.70s, rerun8 25.31s, R1five10.26s are small engineering IO checks, not throughput/USS/4000 acceptance.189commonguards stable; R1extra test hash checked in memory before pytest and190after, persisted beforeJSON remains189 (documented).

Delivery outputs/sprint-20261018-a16/e01-independent/delivery.json SHAce535316cbfd3d6a48c34290ca4eb426bb58585423dcafe90d2861f1d756e637; review.md SHA88f6b7371b26d5dd1f5fe0bdab105c1c35d3e74d8e5273eec299fecd7ea64ff1; checks-r1.xml SHA39db31ccb70f5c90bca7b69a009a65c909c432f72b34048c2601a02b814be925. Actual input/envfailure, allrawmetadata/firstXML/patchpreimages retained. Stageonly, no author/production/frozen/contract/ledger/defaultlibrary/service change. PendingA13repair->independentrecheck->uniqueA01CAS->normalinstalledproduction validation; noS02/H01/newCABI started.

M03 metadata addendum: root reconciled auxiliary independent_sources map in nonexecuted binding6a65880...; actual execution remains6f3ced...,534combined sources byte-identical, original delivery and run evidence untouched, no rerun. Separate outputs/sprint-20261018-a16/m03-independent/root-metadata-erratum.json records this distinction.


### E01 R1 rev3 precise independent re-review: staged accepted, installation pending

Author delivery944aa5c.../module23ff4f45.../testaa7c6f5e... exact reviewed. Only consume changes with_lock_busy/_persist_outcome+errno; all other module functions/classes and old author tests AST same. Ordinary directory/link/mkdir/lockopen now go through SQL-only bounded outcome, concurrent stale failure rereads current due/attempt; actualbusy stays uncharged, onlyacquiredclose, controlresource propagate, initialstop/due beforeIO. No C++calculation/path moved.

Actual independent original5 test bytes65b6604a...unchanged +3necessary added concurrency/stop-due/preparation-control checks:8pass/14.29s,195guardstable/0CABI. Originaldirectoryfile andlockpermission5attempt→failed; realOSbusy nocharge/release; MemoryError/KeyboardInterrupt ownedlockrelease; simultaneous unheld failures currentattempt1/nextretry102; stop/due skipsbadIO; preparation cancellation no unheldclose. Previous15passes retained without rerun; distinct23=15+5+3, not author/repeated counts. Alloriginalrev2 failures/revise preserved. NoactualOSsymlink claim; author1314 remainsenvironment skip.

Complete8target ownership/preimage/stagedSHA and exact composition review in outputs/sprint-20261018-a16/e01-independent/rev3/final-target-set.json SHA4571b11d688f66e6a6cbf7dc7405309dcb9652f04fe066024b3224db4b61e589. ExistingCLIalready passes load_deployment **settings; precise config/admission/publish/pump/GET hooks reviewed. Decisionaccepted_staged_engineering_scope only, not installedproduction. A00/A01 still must uniqueCAS, then independent normal installed import/publication/recovery. No prod/author/CAS/native/build/default/service/frozen/ledger/contract change.

Final delivery outputs/sprint-20261018-a16/e01-independent/rev3/delivery.json SHA829076bf08acf9fdbdf44e9bb7e7f32127cb5fd162d4abd8617c19c11a509caa; XMLcc71e46dfe8589bd971da5e5acceea826b8d24fd53d052aad0dc493bae197acc. Stopwritingpending rootdispatch; no nexttask started.


### V01 actual-input capture narrow independent review: capture-only accepted

Author manifest e0d39d... exactly audited two targets: scripts/workbench_benchmark.py c8342e...->acfcccfc... and new testaa80d580.... Only existing_measure_boundaries/_run_native_trial AST change plus4helpers/constants; all prior strictclassifiers/progress/default/throughput/generator functions same. Exact native_unit/native_execution/native_checkpoints pins unchanged; E01app/scheduler in-progress CAS deliberately excluded. No product/CAS/CABI/build/bigbenchmark.

Actual independent12checks passed3.28s/wrapper9.3756543s,31preciseguardstable. Realexecute/reduce/_invoke source/code metadata registered but not invoked; fakecallee IO seams explicitlynotnativeproof. Precap rejects widechildren beforeopen, traversal borrowsno upfrontclone; inputIOerrors preserve originalcallee return/exception; MemoryError/KeyboardInterrupt/NativeUnitCancelled propagate; mutationunchangedfalse;8MiBdoc/64MiBphase/1024calls cap observation only; pre/post/native clocks separate wall includesall. Localtracemalloc preexisting262186B/2097472Binputs extra118054/118022B,0.0327829/0.2110844s includesobserver; notUSS/4000/nativeperformance.

Twoextra metadataonly0callee probes: sourcefilename+globals-shaped syntheticcode can known_native_wrapperTrue while recordedcodeSHA differsfromtrueoriginal; mutate-restore sampledrequest unchangedTrue. Never installedfakeobject orchangedmodule. C-proof must independentlypin registeredcode/source/package/candidateandtrustedchild, notknownflags/JSON/prepost/wireclaim. C-proof-prerequisites.json assigns nativeallinputconsumption(A01/A03), stricttypedwholeidentity/fullpairmultiset/noomitted, unknownsummaryseparation, perretainedM02/M03delta/cap, ownedboundedIO/lifetime/explicit16MiBcapapproval and28negativeactualchecks toappropriateowners. Proposalonly,28NOT_RUN; originalAfailed/Bnot_established/rawdiffunchanged.

Delivery outputs/sprint-20261018-a16/v01-input-proof/delivery.json SHAc6e56aea5f2511f3dc66adcddd14df58d1a1fa153663f742c087c1f0bf01cc9f; XMLe686d579c4bbdc0ae69ff9d426b99ba67e8a0c47656ef68957492481733297f4; reviewf101f8d8dd8269cb84fe5faf946da6966c1ba104970acf3734408fbeeea17488. Capture-only CAS can be approved byroot/A01; freshcombinedpackagebinding and anyC implementation/trial require separateGO. No defaultDLL/service/frozen/contract/ledger/sourcechange. Stopwriting, no nexttask started.


### H02 independent staged design/IO review: REVISE budget chain

Reviewed exact9d8f1804delivery/f035b033IO/3cbe147cnarrowhook; supersededcommonheadernotapplied. Onlyjank/startup; R14interactionpaused. ActualindependentIO12pass4.81s/53guardstable,0native/build; oldmissingpairs exactbytes/envelope, explicitpair/snapshot/orderIDs, sixauthority/reference negatives, deletedresultfrozenrestore/noLive, tamper/nobackfill/textcaps covered. Author21notadded. App/worker/freeze/reuse/engine/mode/continuation source-design reviewed, E01app narrowmerge required.

GenuineR1staticbudget defect: M03prior reserves onlycallerrefs, notU02fixed16384/4096. U02early{} reportsactualnonzero own; hostcombine prior+own then throws above8M/256K, preventing H02capacity_limited. Exactstringboundary prior260096 remaining2048 U02own4096 sum264192 over262144by2048. NoC++execution claimed; R1-static-budget.json source/arith andprepared_u02_h02_chain_counterexample.cpp joinactualfunctions butunbuilt/unrun. Authorpreparedtyped9 onlytests ownnonzero andtyped2 onlydirectH02, nothostchain. OwnerA04mustprepayU02fixed+live table beforeM03 andcountoncefinal; cannotzeroearlyown/enlargecap/doublecharge/mint/weakentest. A01actualbuild/chain/defaultbyte/cost andindependentverification stillrequired.

Native design exactsingleobservation(notP95mean), roleonlysideignore/otherunknownrefuse, zerobaselineabsolute/relativeunknown, missingunknown andknowledgechange noncausal reviewednotexecuted. Firstroot/count/budget/no-pairsnativebytes notclaimedpassed. 35CABI+10typed remainprepared_not_run; nooldDLL. Final outputs/sprint-20261018-a16/h02-independent/delivery.json SHA7cc245d5bf35819a0ef8b3fe64a2b029a3c3c1d8c091c3aabe1d92c4a29fff51; XML1f26d78d96f664bf54aeb826c18fdd633942e240e21d1dc77e20692656c226ce; R1c265558ad816ccf3d37a0cc822fae2c424bad65daf7ba0e812e87ac5db855bfc. OverallREVISE currentnativeCAS, source/product/publiccontract/frozen/default/service/data unchanged; stopwriting/slotreleasedoriginalownerrepair.


### H02 review correction: withdraw budget R1; numeric R2 remains pending

Transparent correction after root requested full existingM03reserve review: initial7cc245...delivery and R1 files retained as reviewer-error history. Actual m03_detail::Quota reserves16384/4096 beyond prior and reduce_comparison_measurements usesit. H02prior already hasactualrefs table, sofixed+tablesinglefinalcharge protected. NoM03header+matching max229376strings; >8192fallback+2048 leaves30720>=4096. Earlier260096prior typeddiagnostic notdemonstratedhostreachable, unbuilt/unrun, withdrawnnotacceptance. Noauthorbudgetfix requested; noassertions weakened. R1-withdrawal.json SHAcfc17abc21835a1dca598e7530c6d1a4126c89f58d485d139cb95c435196e715.

NewR2staticsource: native/unit_operations.h number int64→double; H01 historical_population optional<double>/member.value; H02 readsroundedmemberthen subtractsdouble. SavedI9007199254740992/9007199254740993 maybecome measuredunchanged0 insteadexact1. Source/IOcapdoesnotexcludeinput. Mustusetypedauthoritativefrozenmetric/sharedsemantics or explicitunsafe-precisionunknown, notonlyH02subtraction afterH01loss. Negative/nonfinite guards exist; normalnonnegativeI/I differencefitsint64, checkedexact pathneeded; relativefloatunknown separate. StaticIEEE754 illustration only,0native/build. R2-static-numeric.json SHA0bf74c32cac275630f96fe286e9392b0511208e1daecefbacf8504c45e061d5b.

Final currentdecisionREVISE_R2, previousR1directivecanceled. Actual12IOpass/53guard unchanged;35+10 stillnotrun, noextrasuite. delivery-reconciled.json SHA53480d2a063b00d0f3096886c1ad572997dc7cc197e3cc4c2a73aa497e41ec93; oldseals retained. Unrelated native/unit_scopes unauthorizeddelta nottouched/notinIOguard; nocombinedCPPartifact certified. Stopwriting/slotreleasedoriginalowner.
