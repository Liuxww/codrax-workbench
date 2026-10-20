# A02「通路」交接

## N01：核对执行链并修复现有阻塞

### 实施设计与认领（2026-10-18）

本次只执行 N01，继承父 Agent 模型和推理强度，不派发子任务。已读根 AGENTS、架构/契约、V2 README/priority/N01、原台账、A01交接和 auto-intake/acceptance-intake.json；初始工作树包含 RS2、A04历史比较、A05方案、A09演进等未提交成果，均保留。A00已核准窄修改：native_execution.py 的派生收据导入、旧编排测试迁移、独立 N01 测试及本文。其余生产源码只读，不接管 C++、公共头、RS2、历史摘要实现或 N02。

实际执行链：workbench.worker.execute_job → tasks.execute_task → engine.analyze_run → native_execution.run_trace → _execute_jobs → native_unit.execute；结果经 native_checkpoints._save_outcome 保存，_reduce → native_unit.reduce → native_result_projection → run_publication；版本/用例归并由 engine.publish_derived_run → publish_case_receipts → native_execution.publish_receipts → native_checkpoints.stage_derived_receipts → _reduce → 发布。Python负责输入、调度、身份、持久化及发布，事实查询/匹配/决策/统计保留C++。

输入输出沿用 native-analysis-unit request/result/receipt/reference/reduce /1 及 perfsage-vnext-analysis/1；无新增业务字段、缓存或ABI版本。恢复按冻结请求/来源/内核身份、稳定分析owner和预算收据处理；完成单元仅重放外层回调，partial/failed/cancelled不作为成功复用。取消/身份拒绝不发布。来源失败和预算未完成不得变零或正常。

G01扩展失败分两类：G01原收据的16项失败精确拆分为：14个旧测试在fixture调用已迁出的 execution._sources_identity；2个历史测试使用已迁出的 execution._frozen_history。迁至实际 native_checkpoints._sources_identity 和 history_snapshots.freeze_history，保留所有原行为断言，不重建私有别名、不修改冻结JSON。正式路径另确认 publish_receipts 调用了 stage_derived_receipts 却未导入，产生真实 NameError；只补正确导入。

新增 tests/test_native_execution_n01.py 覆盖实际派生收据落盘、摘要/字节、现有_reduce封装、历史/排除来源转发、部分完成发布及重复路径稳定；取消/拒绝不发布；实际调度/检查点回调重放、不重新获取来源、execution_slots、未完成恢复和预算保留。内核execute/reduce边界使用显式替身，这些是Python编排行为检查，不冒充原生算法或最新源码构建验收。

修改一次集中完成后统一运行相关检查。G01固定快照有原生smoke证据，但当前unit_comparison/advisor漂移，本轮不借旧DLL宣称最新树通过；原生新构建/独立验收交A01/A00统一安排。以下追加真实运行结果，不预填通过。

### N01 集中检查结果与交付边界

本轮实际产品修改只有 `src/perfsage/vnext/native_execution.py:17` 补充既有 `stage_derived_receipts` 导入。其它三份认领产物为 `tests/test_native_unit_orchestration.py`（迁移实际模块引用）、`tests/test_native_execution_n01.py`（8个独立编排行为实例）和本文。没有修改C++、RS2、公共头、历史实现、任务准入、scheduler/job_authority、冻结JSON、默认库或业务规则。

核对 A01 的 `outputs/sprint-20261018-a01/g01/stable-20261018/entry-tests-user.xml`：原16失败精确为14项 `_sources_identity`、2项 `_frozen_history`；原文件共19项。不是16+2。修正测试入口后所有原断言保留，原核验能力没有因私有接口迁出而退役。

实际集中执行（argv/cwd/耗时见独占JSON）：

```powershell
$env:PYTHONPATH="$PWD/src;$PWD/tests"
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& .\runtime\venv\Scripts\python.exe -m pytest tests/test_native_unit_orchestration.py tests/test_native_execution_n01.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a02/n01/orchestration-user-tmp --junitxml outputs/sprint-20261018-a02/n01/orchestration-user.xml
```

- 当前用户运行：**27 passed，pytest 36.11秒，外层75.414秒，exit0**。19个原编排实例和8个新增实例均通过。
- 首次沙箱运行有3项无临时目录的实例通过，其余24项在pytest临时目录遇WinError5；最终清理也被ACL拒绝，exit1、外层118.793秒。`orchestration.log/json/xml`保留环境失败，不算产品断言验收。重跑使用新的独占 `orchestration-user-tmp`，未修改系统权限或删除旧目录。
- `git diff --check -- src/perfsage/vnext/native_execution.py tests/test_native_unit_orchestration.py` exit0；仅Git的LF→CRLF提示，无空白错误。
- 收据：`outputs/sprint-20261018-a02/n01/orchestration-user.json/.log/.xml`，源码/测试摘要见同目录 `delivery.json`；初始台账/契约核对脚本 `read_context.py` 与改动脚本仅为本机审计，不是产品依赖。

局部成本：产品仅恢复对既有模块符号的引用，无新增事实/Trace读取、序列化阶段或查询；新增用例实际执行一次派生收据写入及重复覆盖同一确定目的文件，未产生多份派生路径。以上时间是本机工程测试成本，不能外推批量原生吞吐、内存或4000份效果。

**本次工程交付为窄编排修复及27项Python边界检查通过。** 显式替身只替代native execute/reduce边界；真实派生文件、完整性摘要、现有调度/检查点/恢复/投影/发布回调实际执行。本轮不构建、不加载旧DLL、不声称当前树原生版本聚合验收已完成；A01统一稳定当前C++并提供候选后，由独立A16复核真实原生版本聚合及其它正式入口。真实业务效果由用户验证，工程集成不能以此免除。

其余接口提醒：A04在途`frozen_history_summary/history-summary-input/1`消费者接线需按H01交接对齐；当前已有selected_history冻结接口可读。此提醒不是本次27项覆盖的新能力，不越权改A04或扩大N02。唯一台账由A00登记；本任务到此结项，不自动开展V01/N02或下一项。


## N01-WINDOW-TRACE-ALIAS：显式窗口来源别名修复

### 局部实施设计与认领（2026-10-18）

A00仅授权 mode_execution.py 的 run_rows 别名装配及直接共用窄辅助、新 tests/test_native_mode_source_aliases_n01.py、独占 outputs/sprint-20261018-a02/window-alias-fix/ 与本文追加。已读 AGENTS、N01、A02/A16交接及正式窗口契约；工作树现有 RS2 freeze_sources 接线和其他修改全部保留。不修改 C++、公共合同、冻结测试、A16独立测试、window_inputs 或优化证据模块。

实际字段链：validate_window_rows 返回唯一正整数 row 与规范 trace、start_ms/end_ms、application_name 等；acquire_traces 保留 row，删除 trace，并增加 trace_key=SHA256(原 trace UTF8)前16位、确定 local_trace、download_cache_hit。scan 根据确定 local_trace 生成 source_id/path/sha256；freeze_sources 以 source.path 和显式 aliases 查询 source_contexts。当前 run_rows 从 acquired row 读取已退役 trace 字段产生 KeyError，Fence/显式startup都未进入原生。

修复只在输入装配边界关联：按唯一 row 找回 validated原始行，同时核对既有 trace_key，形成 local_trace→去重原始 trace 的别名列表；一个来源对应多个原始URL/路径时全部保留，不按文件stem、末条或首条猜测。每个原始行必须恰好获得一个acquired映射，同一个原始trace不可映射不同本地资产；缺失、重复、hash不符或歧义以不含原始路径/URL的 NativeUnitRejected 拒绝。原始输入顺序、窗口范围、来源角色、预算、取消、分析规则及恢复指纹算法均不变；不在 prepared row 恢复 trace 字段。既有 freeze_sources 负责不同别名证据冲突的 unavailable 语义，不在此吞掉或合并冲突。

复用 native-mode-import/1、native-analysis-unit/1 和 optimization-evidence-asset/1，不增加字段或缓存版本。有效输入仍冻结相同原始input_rows及prepared rows，只修复到达既有冻结过程的缺陷。仅计算每个唯一原始trace的短摘要并线性关联元数据，不读取Trace内容、不增加查询或序列化整份事实。局部测试实际调用 run_rows 和真实 acquire/scan/freeze_sources，在最后执行边界用显式停止端口隔离；这不是原生验收。真实7项持久化验收由A16以固定候选独立复跑。


### N01-WINDOW-TRACE-ALIAS 实施结果与实际检查

唯一产品修改是 mode_execution.py：新增私有 `_window_source_aliases(input_rows, prepared)`，在 acquire_traces 后、scan 前建立原始来源对应，原 freeze_sources 调用改传实际 aliases。没有向 acquired row 加回 trace，没有改变 scanner/native 请求/根因/预算/发布。原在途 RS2 的证据冻结与指纹条件增量全部保留。

编号依据已核对：window_inputs.validate_window_rows 在现有输入准入中强制本次列表的 row 唯一正整数（缺省按索引生成），acquire_traces 保留此编号和顺序；helper只将其作为这次已验证请求内的关联键，不作为跨表、跨数据集的永久身份。它额外核对原trace的trace_key；多个原始位置可归同一content-addressed资产并完整保留别名。别名指向相互冲突的显式证据时，既有freeze_sources保存 evidence_source_context_ambiguous/unavailable，不自行选择。

新增 tests/test_native_mode_source_aliases_n01.py 共15项，实际调用run_rows→validate_window_rows→acquire_traces→scan→freeze_sources→_request，并保存native-mode-import.json；在_execute_jobs用显式停止端口结束，不伪造分析/发布。HTTP仅替换传输BytesIO，下载、摘要、content-addressed发布、索引以及别名取证仍跑实际产品代码。覆盖两种mode的本地相对path/URL、同源三个非递增编号窗口[5,2,9]、完整冻结输入顺序和side、同名不同目录的来源隔离、同内容双URL去重/第二别名证据/证据冲突、缺失/重复/陌生row/丢key/错key/同原址分裂等六种错误映射、无显式证据时旧指纹一致，以及凭据不进入普通日志和下载索引。恢复重入保持相同冻结内容、证据资产字节和mtime。

集中检查：新15项加原19项编排和8项N01共 **42 passed，12.33秒，0 failed/errors/skipped**；外层24.168秒、exit0。当前用户上下文使用新的独占checks-user-tmp，未更改ACL或旧测试断言；确切argv和当前源摘要见 checks-user.json，stdout/XML分别 checks-user.log/xml。运行前后产品及新增测试SHA一致；git diff --check限定两个文件exit0。

局部成本：真实helper处理预先分配的4000个合成来源/12000窗口，7次中位 **57.655ms**，单次tracemalloc峰值 **2,767,384 bytes**（不含预分配输入）；只处理元数据，无Trace读取/原生调用。见local-cost.json与measure_aliases.py。此为关联辅助的局部成本，不是4000份Trace吞吐或端到端内存验收。

版本没有变化：沿用native-mode-import/1、native-analysis-unit-request/1及optimization-evidence-asset/1。源码mode_execution.py SHA256=`badb1e522eed4f9e768a3d7d7edfe1c3cf1520627df9772da8ab82b97eca16d2`；新增测试SHA256=`eba5fc1968a4896e59939f43773fca0d7dd45f5fc1f71831065e5f3276f8d324`。源码稳定已通知A00；候选仍由A01/A16绑定f05c4a…，本任务不构建、不加载默认库、不部署或重启。

**等待项：**A16复跑原7项真实native模式/保存/恢复验收。本文42项只证明Python输入装配和原编排没有回归，不替代原生验收，不据此关闭N01所有入口。没有修改A16测试、公共契约、ledger、window_inputs、优化证据模块、冻结基线、C++或其它owner文件；后续只由A00调度，不自动开展N02/R14/H01。


## H01 — 正式 Python 冻结摘要、全局装配与恢复（A00 窄交还）

### 局部实施设计及真实接线

本次不改 C++、公共合同、UML、台账或冻结输出。已读 AGENTS、架构和 V2 H01/N01、
A04/A01 交接及 U-HISTORY assembly_findings，保护原脏工作树。A00 明确交还
history_snapshots/native_execution/run_continuation/mode_execution，另核准 engine 两处
freeze_history partial 以及 worker.submit_analysis 的历史授权块；所有其它职责不接管。

已有接口复用：显式 history_ids 经同项目 completed/partial job 与 archive 状态授权，
worker 从 published artifacts 中按已保存 request.kind 选 exact analysis.json（trace）或
result.json（mode），仅将注册 path/sha256 放入内部 configuration.history_result_refs。
服务配置或客户端遗留 refs 先清空；无已授权 history_ids 不生成 refs。没有注册文件为 null，
不猜目录、文件名或 latest。_controlled 边界错误继续传播；仅 input_unavailable 且原因为
FileNotFoundError 的已删除注册文件归为 missing。worker 不再额外全量 hash 历史结果。

freeze_history 新可选 result_refs=None 保留原签名调用兼容。显式 map 必须精确覆盖所选
run ID；首次冻结读取注册结果，核 SHA 一次、读前/后文件身份，内容改变或读取中替换/删除
明确拒绝；预先已删除/未注册分别 unavailable，不恢复猜测路径。模式原结果缺 run_id 时，
仅冻结元数据投影绑定已授权 engine_run_id 并记录 provenance=from_registered_artifact；
原文件不改，有错误 run_id 直接拒绝。摘要字段、正常零与 null 原样保留，人口仍由 C++ 算。

engine 两处原 freeze_history partial 传 refs；trace、derived 发布、Fence/启动窗口和自动启动
仅全局 _reduce 的 frozen_input.history_summary_input 接入同一冻结 envelope。逐 case 请求
不带摘要，不重算历史人口；新 native-unit-order 追加 history_summary_identity，恢复/续查
核同一 snapshot。无历史不加输入字段、order 字段或更改旧指纹算法。旧 /1 快照缺摘要为
not_recorded，不补 live；已冻结结果恢复不重读 refs/原历史文件，也不重选 revision。

native-history-input/1、history-summary-input/1、request/1、reduce/1、ABI/缓存版本保持。
新内部 refs 是授权 IO locator，不是事实、问题修订或因果证明。正式结果/报告沿原保存发布。
新增独占 tests/test_history_assembly_h01.py，真实 native execute/reduce 委托而不伪造输出。
设计、CAS 前后摘要及精确补丁在 outputs/sprint-20261018-a02/h01-assembly/。

### 已发现的范围限制（不能据此声称完整历史问题复查）

trace 与 mode 当前原 Catalog 分处 workspace/e/catalog.sqlite 和 workspace/catalog.sqlite。
本次人口摘要可通过授权 artifact 跨布局读取，但 selected_problem_revisions 仍沿现有当前
Catalog 能力；跨布局空数组不能声称已核无问题，不能用 summary 伪造 revision。A00 已登记
revision source 覆盖未决合同。实际原生 unit_population.cpp 的 selected_history_review.status
仅以选择/待查/重试判 checked，project_group_history 在无候选时可能给 new；没有目录覆盖
证明的跨 Catalog 请求存在真实“空修订被当完整”的风险，已即时交 A00/A04/A01，不在 Python
覆盖内核判断。本任务交付人口链，不将这部分计入完整历史问题复查验收。

### 集中检查记录（继续追加最终结果）

首轮集中 112 项，104 passed / 8 failed，pytest 102.73 秒、runner 105.267 秒；native 131 源
和本次 6 Python 文件无漂移。6 项失败来自本次新测试的 task completed 快回执读法及 Windows
UTF-8 显式编码遗漏，2 项是新增 derived 装配不必要依赖 context.config。后者已改为取原有
context.manifest.config，保持窄输入接口；旧测试、冻结基线未改。首轮日志/XML 完整保留。


### 最终作者交付与工程证据

已按 A00 核准完成实际六个生产 Python 文件接线，未再等待交接或遗留 pending_owner_approval。
第二轮原集中组 **112 passed / 0 failed / 0 skipped**，pytest 106.60 秒、runner 108.904 秒。
随后发现的注册结果读取异常中替换完整性问题做窄修：解析失败分支也核末次身份，且取消、
NativeUnitRejected、TimeoutError、RuntimeError（预算）、MemoryError、KeyboardInterrupt
优先原样传播，不被 finally 文件检测替换。直接必要组 **46 passed**，pytest 13.00 秒、
runner 15.622 秒；不机械重复整个 112 组，保留不同固定源码收据及前后 SHA。

新增真正续查正例沿 tasks.submit_trace_task/execute_task 创建原始 wakeup 链，
engine.continue_investigation→continue_run→原生 execute→global reduce→原保存发布，
实际 generation 2，图节点 **1→3、frontier 0**，历史文件已删除仍复用同一冻结快照、
历史人口及 finding 数不倍增。加强精确 1/3/0 断言后单项 **1 passed，10.26 秒**。
这与原来的无 frontier 拒绝检查分别记录，未将拒绝冒充原生续查。

另补正式版本派生路径：两目标 A/B 加两基线 A/B 原始 ftrace→两份实际 native receipt→
engine.publish_derived_run→publish_case_receipts→publish_receipts→同一 native global reduce→
analysis/report 保存读回。**1 passed，4.22 秒**；当前帧人口 4，历史 metric 样本 2、
正常 1、未知 1，两份历史 frame 人口各 10，不因两个 case 翻倍。本任务独占新测试累计
31 个参数化场景；总组与增量组含重叠，不将不同轮次 passed 数累加为独立覆盖率。

所有运行显式绑定 A01 新候选 perfsage-h01-global.dll，SHA256
9fee1662bf36f3ecfc8c3413ed1f2804fa601f8bd6150c4afcb820d893a530dd，build sidecar
7d56c462e334fb3f8eadb793ff01d1466c06fca73e1fbdaeb99139b342abf8f7，ABI 1。
每轮核 131 原生源/头及本次 6 Python 前后无漂移；无旧 DLL/Python 回退、默认替换或部署。
只用当前用户全新独占 pytest basetemp，未改 ACL。git diff --check 对本次范围通过。

局部成本为合成历史摘要 IO 的 5 次分布，不是 Trace 吞吐或 OS 冷缓存。1/100 个所选摘要
首次冻结中位 53.917/476.323ms，已冻结恢复中位 1.016/3.072ms；输入 179/17990 bytes，
Python traced peak 1269609/1210886 bytes。没有过程树 USS 测量，机器收据明确 null。
冻结只做注册结果一次 SHA；恢复不重读原结果。没有新增事实查询或额外调查预算。

最终收据 outputs/sprint-20261018-a02/h01-assembly/delivery.json，相关
checks-1..6.json/xml/log、source-before/after.json、implementation-final.patch、
cost.json、continuation-proof.json 均保留。最终补丁以首次认领的真实脏字节重建、6 个旧 SHA
逐个核验，未用 Git HEAD 覆盖旧在途改动。design.json 已同步真实六文件范围和已获批准边界。

交还：本任务人口摘要接线已实现并完成作者真实原生检查，等待 A00 独立验收。A04 的
revision_catalog 跨目录覆盖修复仍为另一项真实缺口，不能把本轮通过称完整问题复查已验收；
已交 A00 按本次最终 SHA 重基其窄补丁。A07 只读展示另行接续。未跑真实业务、HTTP 浏览器
或 4000 份规模，不自动部署/发布、重启、开报告、修改实际业务应用；不开展下一任务。

## V01 — 真实原生基准：局部实施设计

A00本次独占授权 scripts/workbench_benchmark.py、新 tests/test_workbench_native_benchmark_v01.py、本文追加及 outputs/sprint-20261018-a02/v01。先核AGENTS、架构边界、V2优先级/V01/D17、原交接/台账及dirty工作树；不触src/native/公共测试或RS2。脚本认领前SHA256为5a3f36b6ec1574bf45fd14cbf68777b3747bb0d6437a7c039068214db9c6d923。

修复旧HTTP基准backend=python为cpp，保留原入口兼容。新增workbench-native-baseline/1：每次独占合成输入，显式候选DLL及build sidecar哈希/源清单、配置和输入摘要、独立子进程重复测量。生产create_run→engine._analyze_run→native_execution→native_unit.execute/reduce→checkpoint→publish_trace真实执行，不借旧Python求解器。benchmark对既有边界加本进程计时，不改输入、返回或生产源码。

四类路径分开：新run且无fact的冷解析（不声称OS冷缓存）；由原生保存的完整recovery_asset重新execute的fact恢复；保留原检查点、仅将本基准自己的analysis.json移入阶段档案后engine resume重归并；完整结果及report存在的engine resume。最后者不计解析吞吐。每次完整原生请求/返回及归并结果保存于独占目录，原始第一根因/计数核对，不重生成冻结基线。事实恢复不伪造旧预算或修改结果使其可恢复。

共享process_resources.sample_tree采样真实worker子树USS、测量完整性、未测进程和采样次数；未采样/不可读保持null，RSS仅诊断而非USS替代。worker外observer不计入分析子树，冷进程启动另列。已有原生diagnostics只有整体elapsed及每source recovery_status，parse/index/matching/investigation细阶段时间为null/not_recorded，不把execute总时长重命名为解析。后续轻量原生计时交A01，不越权接管V02–V05。真实4000/USS峰值精确性/真实业务收益不属本小样本验收。

错误保留类型及退出码、超时只终止本基准自建worker树；候选或源身份不符拒绝，不静默使用默认库。新基准schema独立，不改native ABI、事实缓存代际或业务结果合同。

### V01 实施结果、集中验收及交还

实际修改 scripts/workbench_benchmark.py，新增 tests/test_workbench_native_benchmark_v01.py；没有修改任何src/native、原公共测试或冻结输出。旧HTTP入口改cpp并增加共享USS观测，原3项HTTP/调度/保留测试原样通过。新增原生CLI默认显式--native-library，拒绝缺构建清单、产物/源摘要不符、旧工作区、单次重复和NaN/Infinity预算；不替换默认库。workbench-native-baseline/1和workbench-native-trial/1均为基准产物版本，不改生产ABI/缓存。

真实路径：冷运行create_run→engine._analyze_run→native_execution→execute→原_save_outcome→reduce→publish_trace/原报告；fact恢复使用上一原生continuation.assets，重新execute/save/reduce并调用相同publish_trace；检查点恢复仅归档本基准自己的外层analysis.json，原engine resume实际复用不可变单元收据、再次reduce及发布；完整结果恢复实际engine resume且execute/reduce为0，analysis/report的SHA和mtime不变。独占小样本2/7帧、各两份不同内容Trace、各两次重复，实际 **16 execute / 12 reduce**；共4个trial、16个缓存路径。四trial的checkpoint归并全字段相等；fact恢复唯一差异分别15/15/45/45个严格schema路径的recovery_status saved→reused。完整逐叶diff和native_output_equal=false保留，明确native_business_equal=true，不删除source_status/diagnostics子树。路径、来源ID、其它值或错误阶段的差异仍失败。

发现并交A00/A01修复真实生产残留：native_execution.run_trace读取已有native-unit-order.json调用_document但漏导入。首轮当前用户集中组4次实际复现NameError，2 failed/8 passed（60.75秒）；A01经A00精确交还只增加既有_document导入，SHA由59dabe124915b4d40f1bfbf4d0457d775c6e57436c08cae40e81a7933dec7020到f2cc88f34163ebcdb10c1bf7cd3a2601547ae1176e34a1e5b51422e28b7905f3。其修复收据位于A01/m02-budget-integration/recovery-import-fix.json。V01没有在benchmark注入helper绕过缺陷。

原始失败/修正历史完整保留：benchmark-first.json在sandbox的生产TemporaryDirectory遇WinError5，未更改ACL；checks-user首轮为上述真实NameError；checks-user2为1 failed/9 passed（74.24秒），严格比对只拦到缓存审计变化；经A00核准增加严格逐叶分类及反例，checks-user3为16 passed（71.00秒）。最后修正基准环境中遗留的HTTP采样说明，明确实际observer 20ms，并补非有限预算拒绝。最终固定源码集中组 **20 passed / 0 failed / 0 errors / 0 skipped，75.72秒**，仅一条既有Starlette弃用警告。没有将不同轮次passed相加当覆盖率。

最终命令（项目根目录；PowerShell，独占新basetemp）：

```powershell
$env:PYTHONPATH="$PWD/src;$PWD/tests"
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:PERFSAGE_NATIVE_LIBRARY="$PWD/outputs/sprint-20261018-a01/mature-integration/r2/candidate/perfsage-mature-r2.dll"
& .\runtime\venv\Scripts\python.exe -m pytest tests/test_workbench_native_benchmark_v01.py tests/test_workbench_benchmark.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a02/v01/checks-user4-tmp --junitxml outputs/sprint-20261018-a02/v01/checks-user4.xml
```

独立复跑基准（换一个不存在/空的工作区；不自动执行下例）：

```powershell
& .\runtime\venv\Scripts\python.exe scripts/workbench_benchmark.py --mode native --source --native-library outputs/sprint-20261018-a01/mature-integration/r2/candidate/perfsage-mature-r2.dll --workspace outputs/sprint-20261018-a02/v01/repro-new --output outputs/sprint-20261018-a02/v01/repro-new.json --sizes 2,7 --trace-files 2 --repeats 2 --timeout-seconds 120
```

候选实际为f0867e7691bcea46873857a82b8a576d50d5d49396329484c23cab952e0eba3e，build sidecar为4cb9c87af7b9f64eed41a83fd00a8233f7ea3b919ec04c01d563656b05a5de46。每个trial实际导入Python文件前后核验；最终120个实际使用Python文件及132个候选原生源无漂移。此为本轮基准来源绑定，不是原417全树冻结继续有效。脚本最终SHA37c401b0279de4cfbaa58d48f5e21883d591fb5d7b5b60b1666f0aa696f991ac；新增测试SHA32ed8feb612ecd984ed3bc734fdbe5d26cc11967c8bf1dfb85f6173569f12135。git diff --check限定范围通过（只有Git LF/CRLF提示）。

局部成本（含实际发布和基准诊断存档；每项两次，不取最优）：2帧/Trace的冷/fact/checkpoint/整结果中位分别约2258.57/2154.09/1496.56/24.96ms；7帧/Trace约3672.56/3083.85/2259.81/51.67ms。USS实采峰值四trial为55,934,976/55,717,888/95,375,360/95,571,968 bytes，采样219/221/334/300次，观测到的进程均可读；未观测瞬态进程和采样间隙峰值不因此已证明。20ms是observer空闲间隔，实际间隔含采样和读进度成本，原timestamp全保留。

这些不是纯解析耗时：首次冷运行还含首次报告模块加载；诊断JSON存档自身每阶段约0.10–0.53秒，另列diagnostic_archive_seconds，native调用边界计时不含其事后存档。外层时间包含该成本，不据此宣称缓存纯提速。临时空间仅各阶段边界逻辑文件字节，硬链接按路径重复计，不称物理占用/精确峰值。没有专属硬件隔离，没有OS冷缓存控制，也没比较真实SYS/TraceStreamer或4000份。

共享USS使用perfsage.process_resources.sample_tree，不可读/未采样保持null，不用RSS代替；报告复用吞吐保持null。原生parse/fact_restore/index/matching/investigation细分计时仍为null/not_recorded，native_stage_breakdown_complete=false。已核原生诊断仅整体elapsed和source recovery状态，缺口及A01建议见native-timing-gap.md；没有为补字段越权改公共native。

**交付成熟子集，不声称V01完整阶段基线完成。** 真实普通任务取消恢复全矩阵、USS精确高水位、真实规模/业务收益、V02–V05优化和细阶段计时仍未验收；本次budget测试只真实终止本基准自建worker，不冒充内核in-flight cancel。工程独立复核交A00；不部署、不替换默认库、不重启服务、不打开报告、不接续下一任务。最终作者收据为outputs/sprint-20261018-a02/v01/delivery.json，native-baseline.json/cost.json、所有四轮log/XML、原始native请求对应结果和完整diff均在同一独占子树。

### V01 同批窄返工：M02 unit资产定位（staged交接，尚未合入）

A00交还新6c候选首轮132项122pass/10fail中的V01单项；其它9项仍归A03。认领范围保持原benchmark/本新增测试/本文追加及独占m02-audit-relocation目录，不接管native/src/原冻结测试。已保护A01成本/418组合只读记录，产品benchmark仍SHA37c401...、测试仍32ed8f...，没有写入暂存补丁。

真实资产核查：global matching_audit持有两份单位native-analysis-unit-reference/1，fact_restore确实保存新的原生outcome到另一checkpoint目录。每单位analysis只变既有7个saved→reused缓存叶，receipt和continuation完全一致；原生diagnostics只变elapsed和source recovery状态。全局多出四个ref path/SHA叶及六个matching/work共享成本叶；checkpoint仍全字段相等，原完整diff和native_output_equal=false保留。

具体函数/字段/异常/版本及独占IO边界见outputs/sprint-20261018-a02/v01/m02-audit-relocation/design.md。暂存新增_classify_native_result_pair，保留原classify_native_differences签名/旧f086行为；真实_save_outcome返回后登记每阶段refs。只有当前trial-owned规范目录内无symlink/junction的已登记文件可读，精确校验section、schema、implementation/request/fingerprint/unit/source、原始bytes/SHA及完整单位analysis。错误、缺资产、未知版本/范围/状态/计数保留not_established/不等，不追加内核授权或改业务结果。

成本只验证已由原生给出的固定关系与cap，不实现C++allocator：prepaid等于matching reserve，total等于prepaid加不变own，shared≤8MiB/256KiB、matching≤512KiB/64KiB；同组引用路径UTF8总长度差-50，对应四份字符串delta=-200、derived=8×string=-1600。同步伪造prepaid/total但不绑定真实路径delta的反例失败。所有其它work/audit字段完整比较，不能忽略整树。NativeUnitRejected实际继承ValueError（MRO实测），坏SHA/bytes/UTF8/schema被窄捕获为not_established，MemoryError/KeyboardInterrupt/取消不吞。

暂存只读检查：对A01已有四组真实6c单位资产完整校验均通过，每组约0.13–0.31秒；不重新Trace分析、不产生新的execute/reduce调用。新34个独占IO反例/正例 **34 passed /0 failed/errors/skipped，pytest12.36秒**（XML12.286）。包括真实单位资产双位置、错path/SHA、逃逸/链接、错section/schema/revision、wrong request/implementation/source、坏reference/rawbytes/UTF8/schema、同unit异根因/scope/end/source/continuation、计数/status/order、布尔成本/overcap/own/prepaid/total错关联/伪相关联、未知成本字段和全局首根因变化。它们是暂存IO分类器检查，不是新的正式原生四缓存验收。

密封产物staged-delivery.json SHA=c0b063f1c9c9bbf9480db06b677157f92d231860ceef74ce37a3b5a7a6b4ca17；benchmark.patch SHA=8b0bcb5ab0443bb6e57dd456f36466bf393cacb260c5b4d67c50a082b97121fa；tests.patch SHA=015464b1397bb8be41b57124b3c50dd577f1b8455552d0aacba73bdaf41fe73a。候选实际6c1ab84ff915f1c3957cbb69c57e6f32d85f03256f6614b80aa390fd37f7f6c9及132个原生源无漂移。没有沿用旧418来源声称新组合通过。

等待A00核准一次合入后，才写两个认领产品/测试文件并集中跑原20项+新增反例+新6c实际四缓存。原f086、A01首轮失败/XML/原始资产全部保留。不自动开展下一项、重建C++、部署、替换库或重启服务。


## R12-RP25-CACHE：point-only缓存／恢复独立契约复核

本次仅私有技术复核，未改src/native/tests/台账/公共契约/版本常量/默认库；6c429正在独立验收的冻结组合未动。A10原样点设计manifest SHA=b9f82918cb30416602fd9b2fb7518b5ca04441d69dcf1438082b66364808444d已按字节核对，RG7-RP25-R2仅原样点/default not_comparable边界保留，无完整span、数值比较、根因或影响变化。

产物：outputs/sprint-20261018-a02/rp25-cache-contract/review.md、proposed-contract.json、test-matrix.json、input-bindings.json、audit_private.py、check-results.json与delivery.json（SHA=9a804905209e8450169c00806ca94de08876c53c3eb74830d4bfe08b331a709d）。正文登记真实window_tasks→engine→native_execution→unit_sources→Store保存/恢复，以及checkpoint/revision/报告读取和两类清理现链。

关键结论：Python facts21/parser22只进analysis fingerprint；native恢复另以native-fact-parser/2的parser_generation=5／wire_generation=4校验。仅升Python不够。建议原生parser_generation6、Pythonfacts22/parser23、registry诊断/3，精确后缀待A00核准后另外派发；wire4/ABI1/adapter3/filename-first-event2/StageCache不乱升。raw源身份／side／case-execution保持，SYS ordinal绑定decoder修订+原byte定位；依赖外部clock proof的缓存派生值若被引入必须另绑定proof，不能借墙钟对齐冒rq-clock。

CompactRows可无损保存int64/null/精确十进制字符串，不用IdentityInteger；这仅是表示能力，不是恢复已通过。新族必须先Array初始化、配持久小descriptor/coverage/cap并用共用C++语义validator在save/load验证。Store.project的初始metadata复制和compact展开都要排除全族；metadata_family全物化不可用于热查询。全族是source事实驻留，Scope有界复制才进入现shared derived预算；Python仅身份/IO/编排，不实现数值验证。旧缺族not_recorded，不能变零/正常/已排除。

未决接口与owner：A01/A10明确先full-native text/SYS还是同步export supplement（当前metadata_only提前跳过analysis-only，且move列表无新族及sidecar）；A10/A01落实clock/cap/invalid descriptor、C++validator、有界查询与结果中durable point refs；A00核公共文件交还及版本后缀，A02仅后续获派两常量更新。v4旧读兼容不代表旧DLL语义支持新点；完成旧任务/报告只读不自动重解析，旧非终态冻结请求变化仍EngineChangedError。partial/cancel恢复与成功后清理依原owner，不能为省缓存遗失最终证据。

实际检查命令：runtime/venv/Scripts/python.exe outputs/sprint-20261018-a02/rp25-cache-contract/audit_private.py；16项私有静态合同/结构检查通过，28个引用文件guard无漂移，本机脚本约0.009s（不是解析性能）。24项完整生产负例/正例矩阵明确not_run，覆盖u64边界、缺族旧cache、新代际伪标、source/clock/ordinal/profile、cap/取消/截断、清理后读取、supplement和旧分析不变。未构建/运行新原生、未执行真实恢复验收、不重跑V01。仅完成本获派复核，等待root统一对齐后正式派实施。


## V01-M03-RELOCATION：M03真实资产／独立预缴的窄定位分类适配（仅暂存）

按A00获派只拟benchmark和本轮已有独占test文件，未生产CAS、未改native/旧strict cache classifier/冻结基线/默认库/服务。生产前像仍7e973781606ddc562c1ee911b673a2b3b1302ffba0e7f5a12b1d6647f8ffd84a、tests517964e8955dae6feac35721f99189d9790fa8f0308a0f555bf82b189b0c42bb。A03final b23474c…/计算body59cd136…、A01final873a448…/population8a3deda…/contractec3105b…按原字节绑定，未把preliminary manifest当最终批准件。

实施设计和暂存补丁：outputs/sprint-20261018-a02/m03-relocation/design.md、benchmark.patch、tests.patch、manifest.json（SHA=83b6fe2095600db8194822b6c03a7acdb51bbddcccc0ded8216ae5e6fb66a0c8）。新_measurement_relocation_proof只接现强IO验证后已读unit outcomes、registry、pathdelta与implementation，复用owned/canonical/无链接路径+原始bytes/SHA+receipt/unit/request/source/全analysis校验；M03资产section必须真实存在且binding相同、unit_summary与真实单位population逐字段对照、global pair payload与单位真实pair多重集完整相等，所有global人口/覆盖/范围/status/计数/数值/未知字段不忽略。

实际缺口：旧shared_prepaid==M02audit门会拒绝新M03合法结果。现暂存改为严格shared_prepaid==M02 audit+独立M03 measurement；own不变/total精确sum/共享8MiB-256KiB及两个子cap保持。A01/A03对最终实码均确认：相同保留ref/pair/coverage的真实path UTF8差ΔL，M03 string delta8ΔL、derived32ΔL；M02仍原4ΔL/32ΔL。只校验固定差值等式，不重写原生allocator/基础预缴/匹配/测量/统计算法，不从saved JSON取得预算授权。所有diff与native_output_equal=false保持，checkpoint仍完整相等；无M03时旧行为保留。

检查：35项新合成合同body的真实checkpoint文件IO（不是新native产物）+34项旧真实6c保存资产IO = **69 passed /0 fail/error/skip**，pytest16.77秒/XML16.685秒。git apply --check --whitespace=error-all两个暂存patch通过，两个暂存Python compile通过，原classify_native_differences AST完全未变，8前像与5最终body hash核对通过。新反例含错path/SHA/section/schema/未知field/数量顺序/status/覆盖/人口/实际pair/数值/范围/端点/source/根因/新unitpayload，即使重算SHA仍不等；预算bool/overcap/livecopy/非法sum/伪correlatedcost/M02-M03交换/own变化都不放行。旧NaN/USS语义不改。

首轮默认沙箱pytest临时目录WinError5，目录/记录保留，未改ACL；第二轮68pass1fail为自己暂存optional证明诊断return贴错函数，XML及原staged源保留，修正后集中69全通过。此项属于真实文件IO分类验证，native execute=0、未载新DLL/重算Trace，不冒充新候选四缓存通过。

待A00审查exactpatch后A01统一CAS、形成新组合guard并集中运行新candidate实际四缓存；未知rawdiff仍拒绝分类，届时按证据窄返工。A01已通知native134真实O3候选构建中，本次不修改其生产源码、不触发重建；旧6c20/172及已有独立证据全部保留。获派暂存任务完成即停写，未自动开展后续。


## M03-PACKAGE-CHECK：当前源码wheel与-I私有安装检查

仅outputs/sprint-20261018-a02/m03-package-check内离线打包/安装/资源核对，无C++编译/加载、default环境/DLL更换、服务或生产源码变更。复用A17已有rev12离线staging手法，但本次重新复制当前481个准确源/声明文件；旧rev12 wheel不充当新TU验证。runtime venv无setuptools、系统Anaconda setuptools依赖损坏的已知探测不计通过；实际打包使用本机已有bundled Python3.12.14/setuptools84/wheel0.48/pip26.2.1，--no-index --no-deps --no-build-isolation，私有TEMP、私有source staging，安装用runtime venv pip --target私有target。无网络下载。

wheel SHA=c663c4e6322d890f3daae032c9570d996028ad501ad2c7871997ec48b9b2982e，2007678 bytes，484实际成员；479声明安装资源和源码逐一bytes/SHA一致，全部134 native源成员存在。-I从outside cwd明确插入私有target，实际build_native._source_directory返回target/share/perfsage/native，解析该安装模块真实common/unit registry得到69个CPP、65个local include闭包头；新增unit_comparison_frame_work.cpp/.h均包含。paired_frame_report/legacy_report_adapter真实从target导入，templates/pages/overview.html和static/report.js存在且SHA一致。全部19个已导入perfsage模块均来自target，无repo src回落；无DLL/真实Trace/数据库进入wheel。

--target的数据文件落target下，因此仅在隔离probe内将sys.prefix设为该私有install prefix以模拟正常prefix安装，不改产品resolver/默认解释器；第三方依赖复用现runtime，不宣称hermetic。源码前后481个guard均无漂移；scripts/workbench_benchmark.py不进wheel，本轮其后独立CAS不冒报package漂移。资源检查无发现缺失，未给公共补丁。

可复现命令：runtime/venv/Scripts/python.exe outputs/sprint-20261018-a02/m03-package-check/check_package.py（需全新私有staging路径；命令数组和分阶段耗时见commands.json）；本次命令、日志、完整zip成员、installed SHA、guard和receipt均已保存。manifest.json SHA=b12a6f25e1a4bbec425e62915bcdcc39733c2da9a72c4499504982415961fbbc。只证明打包/真实安装态资源完整性，native execute=0、不取代A01新candidate和A16独立验收；完成此获派检查后按root新指令处理relocation rev2。


### V01-M03-RELOCATION rev2：按A16独立裁决修复验证附加驻留（仅新暂存）

A16 review SHA111fb9afcb445bd7ad16396721df7a40b097567572b8a82e21c5ccc0dce13c37实际拒绝原83b6暂存：unit_outcomes累积所有单位正文，69项正确性通过不能抵消内存缺陷。原manifest/patch/检查/失败及独立lifetime-1.json保持，不覆盖、不声称原版可合入。新产物在outputs/sprint-20261018-a02/m03-relocation/rev2/，manifest SHA=0c8353a75a8efb46267468b2ef0d04b42fca29180a1adf246c7bdbcd89d7e314。生产前像7e973/517964仍未改，native134/新3bc-6eec候选及服务不触碰。

新实际函数拆为_measurement_relocation_context（只借已输入global refs/pairs，bounded索引）、_validate_measurement_relocation_unit（原audit循环内对当前oa/ob即时核本单位binding/summary/完整pair多重集，不让outcome/measurement子树逃逸）、_measurement_relocation_finish（最后核完整检查次数+精确成本delta）。原单位强IO与全analysis/cache叶/diagnostics校验保持；每pair末显式del oa,ob，下一单位第一读前释放旧pair，既不积全量也不瞬留3根，无第二遍IO。所有原全diff/coverage/population/status/count/unknown/根因/数值检查，M02/M03独立delta与U02 exactsum不变；strict classifier和pair classifier两函数AST都完全相同。

集中真实文件IO：原35新M03+34旧真实6c资产+新增多单位寿命/附加内存=**70passed/0failure-error-skip**，pytest16.92秒/XML16.834秒，两个patch git apply --check --whitespace=error-all通过、staged compile、8前像guard通过。新寿命测试为合成合同body真实checkpoint文件，未执行native：2/16 units各2phase，每文件1MiB相同无关正文，真实loader4/32次，每份仅一次；每次loader和unit验证入口最多当前2完整根、返回0根。文件总量4,204,294→33,634,508B，预先常驻global/registry对象估计31,196→149,618B单列；验证附加tracemalloc峰4,244,687→4,305,391B（+60,704B），没有随正文总和线性增长。是Python额外分配/弱引用生命周期指标，不冒充USS/RSS/native峰/4000份结论；same unit解码需要的正常当前pair临时空间不被隐藏。

本轮新候选实际四缓存rawdiff仍未得到，0native execute/reduce/load；等待root/A16独立复核rev2，核准后A01另行CAS两文件、捕获新组合guard再集中执行。当前仅此返工已交，不自动生产写、不重编原生或开展未派任务。


### V01-M03-RELOCATION rev3：数量门先于逐单位索引分配（仅暂存）

按A00转A16 R2窄修；rev2/70项证据、rev1/A16R1均保留，新产物outputs/sprint-20261018-a02/m03-relocation/rev3/manifest.json SHA=e9340c9819072c373f530227b7fd22af2901b004c9c16beff22f3029185be36a。产品相对rev2仅将原len(refs)>1024/len(pairs)>512*1024三行拒绝移到clean_refs/by_unit构造前，既有结构/覆盖预检后先拒绝任意超限保存输入，不改threshold/正常行为/其它逻辑。精确差见rev2-to-rev3.patch。

新增refs1025及pairs524289两项局部合同负例，引用对象GuardedReference在任意unit_identity索引访问时即AssertionError计数；实际要求原capacity ValueError且访问0，证明O(N)逐unit索引前拒绝，不伪称零分配。无native执行。原70 IO/lifetime检查全部原样保留，集中**72passed/0failure-error-skip**，pytest18.04秒/XML17.950秒；两classifier AST仍与生产前像相同，stagedcompile、两个patch git apply --check --whitespace=error-all和8输入guard通过。寿命仍当前pair≤2根、每文件一次IO，未恢复全量正文缓存。

生产benchmark前像7e973…/tests517964…未写，native134/newcandidate/default库/服务不动。等待A16 finalrev3独立审查及root精确批准后A01只CAS两目标；新candidate四缓存实际rawdiff仍未验证，不由本地IO过关代替。当前窄返工已密封即停写，无新任务启动。


## V01-M03-PROGRESS-IO：真实Windows进度替换失败窄修（暂存）

A01真实attempt2最后trial在progress.json.tmp→progress.json的os.replace WinError5失败；原489119…manifest/stderr/trial和已完成cold输出未修改，与早先pytest目录ACL setup失败区分。原finally写finished不代表trial成功。无句柄跟踪，不断言唯一原因或把全部5都叫race。reader-only的CreateFileW share7尝试实际14项12pass2fail；F盘NTFS下原HANDLE/CRT fd及MoveFileEx仍5，原错误材料保留，不交假修。

root核准替代为专用_write_progress：generic _write与parent原20ms read_text及所有分析/分类逻辑不改。仅Windows+progress.json+PermissionError5/32+filename/filename2精确.tmp→该目标才6次retry，sleep5/10/20/40/80ms共最大155ms，warning可见；非rename创建/写入/其它路径/代码/平台一次失败，persistent最后原异常抛出，取消/MemoryError不吞。只替worker三处进度调用，不重跑native或结果写入。进度写在原phase计时前，退避由parent端到端wall计入，不称parse提速。

产物outputs/sprint-20261018-a02/m03-progress-io/rev2/manifest.json SHA=056b03baeef761fdfba4790ace8dd4ebb2bdd7774a84b57d5640b5f77332ed54，包含独立script patch和新test建议（未写production）。前像8bc643…，IO-only后像65ebea62279482fc817b6bdc950cdc4aedece46cbce3477baa8d095e875daa53。15项真实Windows/错误资格/取消检查全部通过，47.52秒；11项纯错误资格后为Linux测试可移植性明确mock平台（真实4函数AST不变）另重跑11pass，不计成26独立场景。5000次原20ms sampler压力原writer34失败/18.2066s，专用0失败/22.5190s；父read原有OSError fallback仍102/95次，真实说明未称全采样完整。无争用500写median原3.4036ms/新3.16975ms，仅噪声成本记录，不宣称speedup。真实持读句柄释放后成功，持续持有/只读属性仍6次失败；纯模拟ACL等创建失败不重试。

两classifier/generic_write等AST未改，五输入guard无漂移、patch --check通过，0native分析/默认库/服务/ACL变更。等待root/A16独立审查IO-only后CAS；新paired-baseline在第二独立patch链另核，不用旧all-target四cache冒M03迁址验收。

进度IO交付收据勘误：最终manifest SHA=cd6e9b03310de4d5ec4aaa5e89a0c5032ed0e79587a63cd03d030a09ca0b877c；初始未交审manifest误录XML47.437秒，实际XML为47.397秒，已由checks-final读取纠正，原056b03…收据保存在manifest-initial-unsealed.json。代码、日志、测试均未改。

## V01-M03-PAIRED-BASELINE：真实双侧调用补齐（暂存、未最终四缓存验收）

A00核准窄增量：run_native_benchmark末尾新增baseline_trace_files=0，worker spec可选baseline_inputs/source_bindings，present-only传现engine.create_run(...,baseline=...,source_bindings=...)。默认不新增kwargs/spec字段，不改single-side文件或统计；target/base按现benchmark_<execution>/hitrace路径合法分组，准确source_id/sha/side绑定。Python仅输入/IO/基准编排，配对与M03仍真实C++产生，不能伪造pair或放宽覆盖/预算。

产物outputs/sprint-20261018-a02/m03-paired-baseline/manifest.json SHA=75b95598d39830a44ccebdd4dfa70fe579dbff384afa64518682b072a89a572b。精确script前像为已独审IO-only65ebea…，后像f03e69c1ecc9ce2caa9a2fe1fd64fb7b18e4c3ad1a255a2827bed2b6d024bc32；新增独占建议tests/test_workbench_native_benchmark_paired_inputs.py SHA53e8da4cc847c2ad821f96ea03410fa5e50cb1e9d21c27f9474bae59981118b8（未写production）。设计列函数、字段、异常、原版本兼容、接线及A/B预登记实验。没有新增CLI或修改缓存身份版本。

局部10项通过（最终pytest3.36秒/XML3.281秒，0fail/error/skip）：合法双侧bindings与case分组、仅传存在kwargs、坏count准入、默认生成spec与65ebea前像归一化字节相等。建议公共9项不依赖旧outputs，第10项为作者私有前像比较。mock只检查transport/准入，不认证native结果。两patch git apply --check --whitespace=error-all通过（首次新test末尾空白包装被拒已记录并修）；AST只改worker与runner，strictclassifier、progress retry、genericwrite与全部其它函数不变。

真实3bc旧候选冷shape首轮已有2unit返回，publisher临时目录WinError5，原失败保留；另正常用户新独占shape-3bc-2真实2execute+reduce+publish成功3.5020551秒，当时134源guard未漂移。目标4帧/基线4帧，总8；unit合计4pair但global只留3、omitted1，unitrefs1/eligible2。这是容量/未覆盖证据，不能称完整M03四cache。check_capacity直接核真实reduce与unit SHA，完整保留原输出，实际metadata proof拒绝not_established/measurement_reference_population_incomplete，0新增native调用，约0.206ms；同raw两端仅测试保守拒绝，不是迁址成功或等价证明。

opt-in报告单列两侧metrics、baseline字节/数量及真实M03 schema/pair/ref/section/完整性/省略；target吞吐仍用原target分母，绝不把含baseline8帧作target8。真实非空M03pair与verified资产迁址为额外完成条件；fullleafdiff/native_output_equal=false/checkpoint全字段规则未放宽。source parse/index等无细计时仍null/not_recorded。

A/B实验先登记再实施：A新固定候选sizes=(1,),2target2baseline,repeats2,worker1的完整引用四缓存；B保留frame2容量负例。等待A16独审、A00核准及A01 CAS和最终GO，A仍未执行，不以3bc旧shape冒新候选验收。未改生产/原断言/native/defaultDLL/服务/冻结基线；本任务密封停写，后续由总控派发。

### V01-M03-PAIRED-BASELINE rev2：独审R1未知侧别门（暂存）

原f03/75b95598…密封版、10项检查、3bc容量反例及A/B计划全部保留。根据A00转A16独审R1，仅paired观察分支先明确验证metrics为list[dict]，严格target/base计数，缺键/None/非法side均入unknown_side_metrics；每phase metrics检查额外要求unknown==0。即使两侧计数已足够，额外未知也不能通过。非法container/row明确失败，不推断side，不改默认single-side或原target吞吐公式。

新密封outputs/sprint-20261018-a02/m03-paired-baseline/rev2/manifest.json SHA75192fc64cccb892ff6c434ee6efa8b6d494f6042dc54abb4b9f6c7a0b46393d；精确script65ebea…→c8342e26d91fd6a41629d7362462fe9c119db41370313eaceb973e5671052e6e，新增建议test SHAf5f87c30fdd00f119a814dbd6b6c7489cd998893732a5fc68fe183d1986ec201，生产未写。rev1-to-rev2.patch只含窄修，正式benchmark.patch仍相对已验IO-only65ebea，两个patch --check通过。相对f03只有worker AST变化，runner/strictclassifier/progress/其它函数完全不变。

原10兼容+新14局部反例24passed，pytest6.00秒/XML5.899秒，0fail/error/skip；公共建议23项不带作者旧outputs依赖。新增检查执行真实worker观察及metrics门的AST，属输出观察合同，非native执行。首轮测试AST选择器误选checks分支造成14NameError/10原通过，原checks-1保留；只修test selector后通过，产品修订前后不变。

本轮0native调用、不重做已保存容量proof、不改预算/冻结/服务。未知/省略保持失败或not_established。等待A16复核、A00批准/A01 CAS及新候选完整A实验GO；密封后停写。

### V01-M03 正式双侧A/B：完整四缓存实测失败已封存（停测释放机器）

A00最终GO后严格沿bfda97f0…计划执行A：size1、2target+2baseline、repeats2、worker1、四cache，真实生产benchmark c8342e26…与DLL1041003f…/sidecar55d342…，134native及Python/报告合计467源前后SHA完全一致。正常用户权限运行，19.7683141秒，无环境异常，无额外重跑；机器benchmark已退出，无其他性能实验继续。

实际2repeats×4phase全terminal succeeded/cache路径/双侧metrics2+2/unknown0/真实非空M03pairs/checkpoint整字段相等都通过。**A未通过**：每次global unitrefs1/eligible2、omitted_units1、unit_refs_complete=false；每unit1pair/global2pair/omitted_pair0，说明有pair不代表资产引用完整。fact_restore各36leaf full diff，native_output_equal=false/native_business_equal=false、real_M03_asset_relocation=false，proof仍not_established/measurement_reference_population_incomplete，未改classifier或抬cap。cold reservation394794/57904、fact393994/57704仅原样诊断，不据此擅自定位是哪项cap；具体引用保留由A00/A01/A03核查。

耗时repeat0 cold2.6071/fact1.7482/checkpoint1.5900/reuse0.0231秒；repeat1 2.3756/1.5568/1.3193/0.0201秒。目标吞吐只用2目标帧；基线2帧与字节另列。阶段采样USS均完整但reuse仅各1样本，峰值约46.47–57.84MiB，保留原bytes与采样限制，不称精确OS峰值/4000规模或收益已验证。缺producer的native细分timers仍null/not_recorded，整体execute不冒parse。

B保留原3bc frame2全部原件，当前classifier只读核原reduce+unitSHA后仍not_established，0新增native，不缩样本或绕省略。另明确现benchmark没有持久化原始execute/reduce请求payload（仅worker内state）；现有spec/import/order/reference及request_identity全部保留，但不伪装成原始请求。A00决定是否另派证据记录增量。

真实产物outputs/sprint-20261018-a02/m03-paired-baseline/final-a-attempt-1/manifest.json SHA01b0696f6bc026a28a234c6dfe6c6f053bd49950ba69ee1063e80b4cd7a21672（102文件/20,632,950字节），report.md SHA06d5f205e575c6c93ce21fec1216ab3539929d48a5fbc1e48a421b1090bca556，含raw returns、资产SHA/双侧manifest、full diff、USSsamples及A/B评估。追加交接后停测，等待独立复核及总控后续指派；未写生产源码/tests/native/默认库/服务/冻结基线。

### V01-INPUT-PROOF：实际请求有界旁录已暂存，C补充证明仅设计

A00正式A失败后明确派发，只写outputs/sprint-20261018-a02/v01-input-proof及本交接。原A01b0696f…失败和B原not_established未改/未重跑；不调低M03表示计费、不抬65536stringcap、不造refs。A03诊断68384>65536/derived460546<524288仅记录来源，不在Python重算业务预算。

核真实生产缝为native_execution._execute_jobs/_reduce→native_unit.execute/reduce→_invoke→CABI。暂存_measure_boundaries在真实args[0]前流式保存原调用对象，不重建spec；标注**Python参数快照≠CABI encoded buffer**。实际包装者/其_invoke的module/qualname/source SHA/code SHA、已验证actual candidate小身份、returned/raised、原前后request SHA/unchanged、原return SHA分别绑定；仅登记不等于成功，fake callable/真execute配fake_invoke不登记成功原生来源。普通证据错误not_recorded仍调用原callee一次，原返回/异常对象不被普通旁录错误替换；MemoryError/KeyboardInterrupt/NativeUnitCancelled继续传播。

旁录工程cap每请求8MiB、每phase64MiB（部分失败也预留）、1024calls、65536nodes、depth64、container4096、string65536chars、int4096bit；先结构/完整字节预检再open。4096字符chunk流写，不保留全请求副本/Trace图，post再流hash确认未变；只有深度路径set等有界额外内存。原native elapsed仅callee，pre/post旁录单列，端到端不扣成本，post属于原diagnostic_archive_seconds子集不可重复相加。现状态增量只将worker actualimpl放入私有观察state。

已封manifest outputs/sprint-20261018-a02/v01-input-proof/manifest.json SHAe0d39d0686c7d90d8ea7d2c96129625a27cef97402de82992b7c06e28bf173a9。2targets仅建议：benchmark c8342e26…→acfcccfc789da64d9489f45d1d1ddfd70ca97965a0723488664ef9fbf6e7834a；新增tests/test_workbench_native_request_capture_v01.py SHAaa80d580f628922f0cff23a6d49e8b50ba9a0d62660e03847f8eab9ef98f7408。生产未写。默认spec/generator/runner/target吞吐/strictclassifier/progress全AST相同，worker去掉新增state implementation后AST完全相同，2patch --check通过。

局部最终30passed（pytest2.13/XML2.041秒）、原10 default/spec/准入兼容通过（4.21/XML4.100秒），0fail/error/skip。真实私有文件IO+fakecallee只证明工程边界，0CABI/不冒原生成功；registered realwrapper仅登记不执行。输入预驻留262186/4194972字节，tracemalloc额外峰值116840/116900字节，含posthash成本0.0171863/0.1851247秒；这不是USS、实际分析耗时或4000收益，原23/27/28局部迭代材料仍在。

C-proof-proposal.md提案仅供A00/A01/A03审：成功真实reduce请求内完整严格input refs及execute/source/config/impl/unit绑定、逐资产wholeanalysis和全globalpair无遗漏/歧义证据才可能建立独立补充证明；summary仍partial，原unit_refs_complete=false/population语义不改，不回填A。M02和M03只针对各自实际retained refs验证物理path差成本（不能把全部input delta套给只有1ref的M03），不复刻预算算法/信saved budget。严格旧classifier/checkpoint等价不动，新proof未实现；proof-negative-cases.json的28项明确NOT_RUN，不能计为通过。

待A00批准证据语义、A01/A03核原生消费完整性和计费关系、独立审查capture后才可CAS；C完整输入proof/真实同内容2target2baseline补充试验均未获新GO/未跑。未构建/写业务native/API/默认库/服务/冻结基线；密封停写。
