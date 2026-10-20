# A04 溯史交接

## H01：冻结历史摘要与可比人口

### 开工核对与局部实施设计

- 本次只认领 `src/perfsage/vnext/history_snapshots.py`、`native/unit_comparison.cpp`、新增 H01 专属测试和本文。不修改 A00 ledger/公共契约/UML、A01 公共头/注册、A02 执行、V05 reduce、A03 匹配、RS2 文件；不开展 H02。
- 已完整阅读 AGENTS、implementation-v2 README/priority-and-depth；核对 H01、D03/D13、design-inventory 及架构职责。前置实际产物：A00-handoff 的 G00 与 g00-design-map（已核准语义和唯一 owner）；A03-handoff 的 M01、tests/test_frame_matching_field_audit.py（13 项真实生产路径检查，开发样本，非独立验收）。M01 不等于 M02/M03；正常帧人口已存在，不能用 findings 数作分母。
- 已有 `freeze_history(run, fingerprint, selected_run_ids, read_revisions, guard, *, require_existing=False)` 返回 revision 数组；`native-history-input/1` 字段为 schema/selected_runs/revisions/analysis_fingerprint/identity。revision 实际来自 `Catalog.selected_problem_revisions`，字段 revision_id/problem_id/run_id/signature/group；signature 是 platform/application/metric_definition/mechanism/object/rule_version/normalization。这里只读问题组，没有零问题任务的人口。
- 实际已保存结果具备 schema/run_id/status/sources/metrics/jank_detection/constraint_revision/coverage/comparison_contract/operation_frame_inventory/operation_frame_observations 等字段；是否存在逐项保留，缺字段不补造。`ResultReader.read(keys)` 复用已保存结果读取能力，不解析 Trace、不加载 findings/函数树。帧目录已包含正常/异常/未知和覆盖；metrics 保留 count=0。现有 scope、sampling、hardware 未必完整，不能将两个缺失值认成相等。
- Python 仅做 IO：同一冻结文件追加可选 `result_summaries` 和独立 `summary_identity`，保持原 revision 返回、identity 算法及旧 v1 读取兼容。首选各选定 run 的 analysis.json，缺失/损坏逐 run 记录；摘要只投影已保存字段，内容寻址 result_revision，不追 latest。恢复只读冻结文件，旧文件未冻结摘要时明确未记录，不回查当前结果。
- C++ 在 `unit_comparison.cpp::plan_comparisons` 的既有组合点处理可选 `manifest.history_summary_input`，输出 `comparison_contract.history_comparison_detail`，不改 paired/cohort、原规则或旧统计。H01 只产人口和可比维度，不计算 H02 差值。对 metrics 的硬件/刷新率/度量与单位/范围/采样/覆盖逐维分类，缺失 partial、冲突分 cohort；正常记录计入样本分母，未测数值不当零。
- 跨模块提案待 A00/A01/A02/V05 对齐：将冻结文件中的摘要信封只读传入 `manifest.history_summary_input`；reduce 必须在全局冻结输入上只计算一次或验证同一 snapshot identity，不能按 unit 相加历史分母。公共契约/UML 由 A00 合入，公共请求接线由铸核协调原 owner。本任务先完成独占实现及实际 native execute 验证，不越权改共享入口，不把独立入口通过写成控制台端到端完成。
- 异常：旧冻结 revision 身份不符沿用 NativeUnitRejected；新摘要身份损坏拒绝；单个历史结果缺失/坏 JSON/读取中变化记录不可用，不抹除其它 run；非法 run 路径拒绝越界。原 Trace 删除不妨碍已冻结摘要；新因果证据仍不可得，不尝试重建。

后续实际改动、版本、检查收据及剩余项在本节追加。

### 已实现的独占部分与接口提案（交 A00/A01/A02/V05）

1. `freeze_history` 仍返回问题修订数组，原 `native-history-input/1.identity` 计算不变。首次冻结在同一原子文件追加 `result_summaries[]` 与 `summary_identity`；一个选定 run 对应一项，零问题组也保留。result_summaries 行是 `{run_id,status:saved,summary,result_revision}`，或 `{run_id,status:unavailable,reason:saved_result_missing|saved_result_unreadable}`。读结果从 `run.parent/run_id/analysis.json`，兼容已保存的普通/启动 analysis.json；不读原 Trace，也不尝试猜测缺失结果路径。
2. `frozen_history_summary(run)` 是只读装配入口，输出 `history-summary-input/1`：`snapshot_identity,selected_runs,selected_revisions,results,status`。新快照 status=frozen；旧 /1 文件缺 result_summaries 时 status=not_recorded，results=[]，不按当前历史回填。两个读端均验证摘要身份，篡改拒绝。保存的 result_revision 是所选精简摘要的内容身份，**不同于**问题组 revision_id；不声称它等于完整 analysis.json 字节摘要或两次数据库/文件读属于同一次发布事务。
3. 精简摘要从 `ResultReader.read` 选择 schema/run_id/status/metrics/sources/jank_detection/constraint_revision/coverage/ledgers/operation_frame_inventory/comparison_contract/implementation/versions，缺项不新增。inventory 移除嵌套帧目录/操作明细；comparison_contract 只保留 schema/id/definitions/exposure/conditions 和递归 by_metric_kind。不保存 findings、函数树或每帧明细。原始正常/异常/未知帧分母保留在 inventory；metric record 样本数与帧分母分开，不能生成丢帧率。
4. `unit_comparison.cpp` 的局部 `historical_population` 由正式 `operation_analysis::plan_comparisons` 在存在 `history_summary_input` 时调用。输入可来自现有 comparison_input 或其 manifest；缺省没有新输出。结果放 `ComparisonPlan.contract.history_comparison_detail`，schema=`history-comparison-detail/1`。保持既有 paired/cohort、frame_matching、首根因、原 metric contract 和预算。
5. cohort 使用已存在的 `metric.comparison_scope` 六个坐标 product/platform/hardware/refresh_policy/scenario/collection_signature；它是现有量化比较 scope，不拿 group signature 作环境证据。另按实际数值 refresh_hz（metric.scope.refresh_hz，其次保存 jank_detection.refresh_hz，present_fence_gap 再读 fence_refresh_hz）、metric 定义/修订/单位、side、该 kind/side 的 exposure.coverage_status 分类。metric 定义/单位直接复用 C++ `metric_comparison_contract`，不复制默认 source_count 规则。产品/组件版本不作为必须相同的性能 cohort 坐标；不从当前版本推旧知识适用性。
6. 缺坐标或 coverage 非 complete：每条保留 partial/missing，identity 加 run/metric，两个缺值不合并成可比人口；已知不同坐标进入不同 cohort。每个 cohort 有 sample_count/measured_samples/normal_samples/unknown_samples/members，denominator_basis 明示 `saved_metric_records_not_frame_exposure`。count=0 是实测正常；缺值/非法数值为 null，不作为正常。startup 的实测时长为 measurement.value/unit，不据时长=0判断“正常”；当前响应 scope 生产能力仍由 R14 负责，本任务未添加响应入口。
7. 输出还保留 populations（每 run 的原帧人口/coverage）、unavailable、input_status、causal_claim=false；measurements/opportunity_changes 暂为空，并明确 `performance_differences_require_H02`。不开展 H02 差值或 O05 机会变化。遍历按 ControlView 取消；不新增查询、不消费/扩大 max_history_queries，不读存储或使用 Python 回退。

**共享接线待对齐，不能据此标端到端完成：**

- A00：将上述具体 envelope/字段/旧文件行为合入权威 contracts/UML，登记唯一原生全局计算挂钩。本文是具体提案/独占交付，不修改公共文档或 ledger。
- A01 与 A02：正式请求装配在原 freeze_history 后只读调用 frozen_history_summary；需显式绑定 summary snapshot identity，冻结与 continuation/checkpoint/reduce 共享同一 envelope，恢复不重读最新结果。没有历史选择时不要给原请求补新字段。
- A01 与 V05：**历史快照只全局计一次**。不能把完整历史摘要送入每个 case 后相加分母或逐 unit 重算/重复持久化。当前 plan_comparisons 挂钩供真实单元入口验证；正式批量接线前需确认全局一次计算接口（可将现有局部函数提升为窄计算入口，不能另写算法），归并在空目标/全改善时也保留历史人口，冲突 snapshot 显式拒绝。未编辑 analysis_unit_contract.h、analysis_unit.cpp、unit_population.cpp、native_execution.py/run_continuation.py。
- A02/A07：保存 native detail 后只读展示；不在 Python/报告补算 cohort/比例/根因。缺事实只限制对应人口，旧报告无字段明确未记录。startup 沿现存 analysis.json 保存格式；mode/response 执行接入仍由原 owner 确认，不能把本次 jank 单元验证冒充三入口端到端完成。

原请求/结果/ABI、事实缓存版本、problem-match/1、frame-matching/1 和冻结输出基线均未修改；新 /1 仅为附加历史摘要/人口合同提案。

### 实际构建、调用与检查收据

本节是独占实现/单元入口已验证的交付，**H01 整体仍待共享接口对齐和全局接线**；不将当前 ledger 的 design 状态自行改为完成。

实际修改仅四个仓库文件：

- `src/perfsage/vnext/history_snapshots.py`：已接原 freeze_history 调用链的摘要 IO；新增只读 frozen_history_summary。
- `native/unit_comparison.cpp`：可选历史摘要人口计算接入既有 plan_comparisons，包含实际使用的 unit_json.h 声明。
- `tests/test_history_h01.py`：24 项 H01 检查；全部使用开发/合成数据，非独立业务真值。
- 本文：设计、实际字段/异常、具体跨模块提案、收据和未完成项。

独占验证目录 `a04-h01-build/` 已局部 gitignore，不是产品依赖/部署目录。保存新 DLL、构建侧车/对象缓存、检查脚本、stdout、XML、候选核验和成本样本；没有提交真实 Trace 或私人配置。测试 ftrace 全为既有公开合成 fixture。

#### 构建与版本身份

正式构建仍调用未经本任务修改的 `scripts/build_vnext_native.py` 对应 `vnext.build_native.main`、NativeBuild 的对象/依赖/源码校验；参数为：

```powershell
python scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --output a04-h01-build/perfsage-h01.dll --cache-dir a04-h01-build/native-objects --jobs 4
```

实际最终复现入口为 `python -S a04-h01-build/build_checked.py`，stdout/stderr 见 `build-checked-final.log`。该诊断脚本仅提供环境和调用上述 main：首轮已生成的本任务 native-build-object/1 记录包含实际 VS INCLUDE/LIB/LIBPATH/PATH，显式继承同一编译环境，绕开本机阻塞的 VsDevCmd 初始化；没有改构建器、手工混链、关验证或降编译要求。每 50 秒的 faulthandler `Timeout` 是栈诊断，不是测试失败/跳过。对象、系统依赖、编译器及所有源码仍由正式 NativeBuild 重新校验。

- Windows / Python 3.8.3 / 本机 `.toolchain/LLVM/bin/clang++.exe`；`-std=c++17 -O3 -Wall -Wextra -Werror -shared`。
- **exit 0**，67 个生产 TU；39 个验证缓存命中、28 个重新编译、67 次依赖扫描，jobs=4；该轮实际耗时 **1083.338 秒**。
- 候选 `a04-h01-build/perfsage-h01.dll`，SHA256 **`d56cf47e68d84f0da4a67e40710dc5416744159a8ef990f46b0e45c782b88a2b`**。
- `.dll.build.json` 绑定 **131 项生产源/头**；`audit_candidate.py` 重算 changed=[]、artifact_matches=true，见 `candidate-audit.json`。
- `loaded-identity.json` 的实际 `native_unit.implementation_identity()` 为 **abi=1**、同一 artifact_sha256；检查脚本在测试前强制两者相等，并核 131 项当前源码。没有加载默认/旧 DLL 充数，没有 Python 求解回退，没有替换默认库或部署。

首轮构建确实失败：新增函数未包含 stable_identity 的声明头，unit_comparison.cpp 编译报 undeclared identifier；已补 unit_json.h，最终当前源码整库重建通过。其间 VS 环境脚本阻塞，栈确认停在 build_native.py::_windows_build_environment 的 subprocess.communicate；取消的诊断尝试不计通过。一次命令行引号拆解导致 pytest 报 `file not found: native`、exit 4，该轮未执行测试，不计通过，保留 io-complete.xml；随后改用 Python 参数列表启动，未改测试期望或项目 pytest 配置。

#### 行为检查与真实调用

```powershell
python a04-h01-build/run_checks.py --io
python a04-h01-build/run_checks.py
python -S a04-h01-build/audit_candidate.py
python a04-h01-build/check_cost.py
git diff --check -- native/unit_comparison.cpp src/perfsage/vnext/history_snapshots.py
```

- IO 独立检查：**13 passed，5.32 秒**；`io-verified.log/xml`。包括去重后的显式选择、非空 revision payload 不追 latest、旧 v1 快照不回填、摘要篡改及单个扩展字段被删除时拒绝、结果损坏/缺失局部隔离、路径边界。
- 同一新候选的完整相关检查：**25 passed，12.36 秒**；`tests-final.log/xml`。其中 H01 为 24 项，另复用 `test_native_complete_comparison.py` 的正式双侧比较。只有旧 pytest 的 junit_family 弃用提示，没有 skip/xfail，也没有改冻结基线。
- 原生实际链是 `_request(manifest含显式history_summary_input)` → `native_unit.execute` → `perfsage_execute_analysis_unit` → `execute_unit` → `plan_comparisons` → `historical_population` → `analysis.comparison_contract.history_comparison_detail`，不是 monkeypatch native 或手造最终比较输出。
- **H-A**：真实原生生成 count=0 的分析结果 → `write_result` 索引保存 → 原 freeze_history 读取/冻结 → 显式装配回同一新 native 入口；结果仍有 normal_samples=sample_count=1，缺实际硬件/采样等资料时为 partial。另用已保存合成摘要核完整 10 帧人口不从 findings 生成；metric records 与帧分母分列。
- **H-B**：修改 reader 返回的新 revision、增加新的历史任务、删除选定原结果后，require_existing 恢复仍读原 revision/summary；reader 不再调用，旧文件字节不变，改变显式选择拒绝。
- **H-D**：上述真实原生零异常结果的原 ftrace 删除后，仍可读取并重新投影冻结摘要；另外删除原 analysis.json 后也可读冻结摘要。causal_claim=false，未查询历史 Trace 或重新构造因果。
- 可比人口反例：硬件/刷新策略/实际 Hz/场景/采样/metric 修订/覆盖变化分人口；两侧同缺硬件不因 null==null 合并；未测值为 null/unknown_samples，不能变正常或零；一个历史 run 不可用不抹掉其它完整人口；cohort ID/成员不随结果输入顺序改变。
- 行为对照：同一候选、同一当前 source/配置，关闭摘要输入与显式空摘要输入相比，原 comparison_contract（除新增字段）、metrics、ledgers、operation_frame_inventory、groups 和所有首条 primary_conclusion **完全相同**。不改原配对基数、正常/异常口径、取证范围或预算。
- 指定生产文件的 `git diff --check` 通过，只有 Git 的 LF→CRLF 提示。

#### 局部成本与边界

`cost.json` 绑定同一候选/合成当前 Trace/配置，预热后分别执行三次实际 `_request/execute` 整调用，历史为 1 与 1000 条保存 metric records；不是纯内核计时，也未核各缓存层命中：

| 历史记录数 | 三次调用 ms | 中位数 ms | 输入/附加结果 JSON bytes |
| --- | --- | --- | --- |
| 1 | 65.941 / 449.437 / 308.894 | 308.894 | 1194 / 1268 |
| 1000 | 344.804 / 972.530 / 1253.718 | 972.530 | 441537 / 127043 |

所有次数均核对实际 native sample_count，未少算/采样。样本波动大，只记录局部调用成本与序列化规模，不宣称性能提速、线性增长、4000 份 Trace 达标或真实业务收益；未测 USS/RSS。正常路径无历史摘要时不增加该计算；未来批量必须全局一次消费，不能 N 个 unit 重算/重复保存。

### 最终未完成/等待项

- **A00**：核准本节精确接口、持久化/恢复/归并语义并合入 contracts/UML/原 ledger；本文不冒充已对齐确认。
- **A01/A02/V05**：冻结 envelope 的正式请求、continuation、checkpoint 和全局一次原生计算/归并接线仍未交还本任务编辑。当前 IO 已在原 freeze_history 生效，原生 plan_comparisons 的显式输入链已实跑；控制台自动装配和多单元/空目标全局历史保存尚未接，不能记 H01 产品端到端完成。
- **A02/A07 与响应原 owner**：三入口保存/报告读回按上述公共接线统一消费；startup 的现有 analysis.json 可读取，但本次未跑 startup/新响应 scope 的端到端。缺 per-scope 环境/覆盖只保留原帧人口，不能把混合全局帧计数冒充完整可比 cohort；新响应度量/端点合同以 R14 实际交付为准。
- **H02/M03/O05 不自动开展**：差值、双侧工作分解、解释变化和机会变化未在本任务实现；真实业务效果、独立 G02/Q01 和 4000 份规模验收未冒称通过。没有发布、重启、自动打开报告、改实际业务应用或恢复暂停任务。

收尾再次执行候选审计 **exit 0**（`candidate-audit-final.log`）：131 项源/头 changed=[]、产物 SHA256 与实际加载身份一致；25 项通过后未再修改生产源码或测试。最终精确工作树落点仍仅为上述四个文件，公共在途文件未由本任务改写。

## H01 窄返工：损坏历史结果的读取异常隔离

### 局部实施设计（2026-10-18）

- 本次仅认领 `history_snapshots.py`、原 H01 测试、本文及独占 `outputs/sprint-20261018-a04/h01-corruption-fix/`；保护当前工作树其它未提交成果，不改 ResultReader、C++、公共契约/UML/台账或冻结基线，不开展 H02/全局接线。
- 真实故障为 `freeze_history` → `_saved_summaries` → `ResultReader.read(HISTORY_SUMMARY_FIELDS)` → `_skeleton` → `ijson.parse` 抛出 `ijson.common.IncompleteJSONError`（属于 JSONError，而非 ValueError）。普通 JSON 解码异常原已被 ValueError 覆盖。复用现有 reader，不重写解析、不扩展读取范围。
- 在摘要 IO 的局部异常元组中兼容可选 ijson 的公开 `JSONError`；没有该可选依赖时保留普通 JSON 路径。缺失结果仍为 `saved_result_missing`，损坏为 `saved_result_unreadable`，逐项记录 unavailable，保留其它明确选择的正常结果及其内容身份。不把不可读当零或正常。
- 控制流异常继续传播：显式保留 NativeUnitRejected，取消、预算/超时、KeyboardInterrupt 等不转 unavailable；原快照完整性验证仍在读取隔离边界外。写盘仍沿 `guard()` 内 atomic_json 保存 `native-history-input.json`，取消不提交部分冻结文件；旧快照不从当前结果回填、不追 latest。
- `native-history-input/1`、`history-summary-input/1`、ABI/缓存版本与原身份算法不变。全部局部代码完成后集中验证：原失败、完整 H01、ResultReader 直接 IO、普通/流式损坏隔离、取消/拒绝传播、旧快照与篡改；原生检查明确加载 A01 当前候选并核源码，另记录摘要 IO 局部成本。

### 返工实际改动与检查结果

- `_saved_summaries` 局部复用可选 ijson 公开 `JSONError`；无 ijson 仍沿 ResultReader 的 stdlib JSON 路径。没有改 reader 或重写解析。显式重新抛 `NativeUnitRejected`（ValueError 子类）与 `TimeoutError`（OSError 子类），避免将拒绝或预算超时误标为损坏历史。其余取消、内存和中断异常自然传播；正常摘要/身份/返回顺序不变。
- 新增 13 项 H01 参数化检查：两种读取路径各三类损坏载荷（语法错、截断、非法编码），同时保留前后正常历史及缺失项，坏文件后来恢复也不回填冻结快照；另有 6 类控制/资源异常传播及提交前取消不留部分快照。原 24 项断言未删除或降级，冻结基线未修改。
- 一次完成局部代码后集中运行 `runtime/venv/Scripts/python.exe outputs/sprint-20261018-a04/h01-corruption-fix/run_checks.py current-user`：完整 H01 **37** 项、ResultReader 直接 IO **15** 项、正式双侧原生比较 **1** 项，合计 **53 passed，17.87 秒**；Python runner 包含调用/收据阶段 **19.350 秒**，exit 0。无 skip/xfail，无模拟原生执行。
- 原失败 `test_missing_and_corrupt_results_are_local_to_selected_run` 已通过。旧快照不回填、删除历史后恢复不追 latest、摘要篡改/单字段删除拒绝、正常历史计分母及未知不变零的既有 H01 行为全部通过。实际原生链继续使用 `_request` → `native_unit.execute` → `plan_comparisons`；正式双侧比较也由同一候选执行。
- 显式加载 A01 正式候选 `outputs/sprint-20261018-a01/g01/auto-refresh/attempt-1/candidate/perfsage-g01.dll`，SHA256 **`f05c4a629b8904e7f38f73cc09bf19d5e3d436a52111da0953d598404ad83f22`**，实际 `implementation_identity` 为 ABI 1/相同摘要。检查前后均核 build.json 的 **131** 项当前原生源/头，changed=[]；没有默认旧库、Python 求解回退或重新编译需求。
- 沙箱首轮有 **52 项 tmp ACL setup 错误、1 passed**，随后 pytest sessionfinish 又遇 basetemp `WinError 5`；完整失败 stdout/XML 保留为 `checks-sandbox.log/xml`，不计产品通过。重跑使用当前用户及全新独占 `pytest-current-user`，未改 ACL、测试断言或环境基线。
- 局部成本收据 `cost.json`：三次中位数空选择 **216.141ms**，20 正常历史加 1 损坏历史 **319.645ms**。测量包含摘要读取、原子冻结和冻结读回，没有读取 Trace；不构成旧代码性能对比、内核提速或 4000 份规模达标证明。
- 最终收据为独占目录下 `delivery.json`、`checks-current-user.json/xml/log`、`candidate-audit-before.json`、`cost.json`；记录当前源码/测试/交接摘要、实际加载候选和检查结果。仅修改三份认领仓库文件；未改 C++、ResultReader、公共契约/UML/台账或其它 Agent 文件。未部署、替换默认库、重启服务或打开报告。

本窄返工已完成并交总控独立验收。H01 全局一次归并接线、N02/报告消费以及 H02 仍按原 owner/接口对齐推进，本次没有承诺或擅自开展；真实业务效果由用户验证。
## H01 — 历史修订目录覆盖证明（窄缺陷，暂存交付，未应用）

本节为 A00 明确派发的 `a04_history_revision_coverage` 接续，不开展 H02。
完整读取 AGENTS、架构/V2约束、原 H01/A02交接和台账，并核对真实 Catalog、
freeze_history、validate_population、project_group_history、reduce_receipts 调用。
当前生产 9fee 候选守卫和 A02 在途六文件保持不变；本任务没有修改生产源码、
公共头/注册、ledger、冻结输出、默认 DLL 或服务，也没有部署/重启/用户数据操作。

### 真实缺陷及局部设计

`Catalog.selected_problem_revisions` 的空数组无法区分“已发布零问题”与“所选 run 不在此
Catalog”；trace 在 workspace/e/catalog.sqlite，mode 在 workspace/catalog.sqlite。
已授权 artifact 中的结果人口可跨布局读取，但不能证明问题修订目录已枚举完整。
原 C++ 逐单元与全局 history_reviews 仅因无 pending 即 checked，组投影无候选即 new，
这三处都存在假充分风险。Catalog 的 read-only 连接原本不保留显式读事务，不能把多次
SELECT 称为同一快照。完整实施设计见
`outputs/sprint-20261018-a04/revision-coverage/design.md`。

拟议新增 `Catalog.selected_problem_revision_snapshot(ids)` 在既有迁移预步骤之后，
显式 read-only BEGIN 内读取最新 revisions、run、analyze/complete stage。旧 list 接口
委托共用读取；不复制查询规则。返回 `history-revision-catalog/1`，精确字段为
catalog_id、selected_runs、revisions、runs；每 run 保存实际 run_record/status/updated、
analysis_stage 与 publication_stage 的 status/artifact/updated、revision_ids、
revision_records[revision_id/created]。Python 只提供原样存储观测，不判断业务完整。

freeze_history 新可选 read_revision_catalog 回调只在首次冻结调用，以同一存储快照提供
修订和目录。原 native-history-input/1 文件原子追加 revision_catalog 及独立
revision_catalog_identity；旧 revision identity 和 summary identity 不改。新增
frozen_history_catalog/history_catalog_input 只读校验，旧无证明为 not_recorded，不补 live。
新 order 绑定 history_revision_catalog_identity，防止新字段同时被删除后伪装旧快照。
新目录信封在 case/global manifest 中名为 selected_history_catalog，完整人口摘要仍只给
全局 reduce，不复制进每 case。A02四runtime文件的精确提案已按其最终 source-after.json
SHA重基，全部仍在独占 outputs/proposed 内，编辑权和最终合入由 A00/A02 接回。

C++ 私有共用 history_catalog_coverage 检查全部显式 run 一一对应、逐 run 修订ID集合与
冻结 revisions 完全相等、run/analyze/complete 实际状态同终态，并校验有限水位满足
revision.created <= analyze.updated <= complete.updated <= run.updated，发布 artifact 非空。
允许 succeeded/completed/partial 的**已保存目录枚举**，不把 partial 解释成 Trace 或机制
充分检查。旧 complete 之后新 revision 已提交但尚未重新发布，水位不通过，不能 checked。
无新表、端点、业务大框架或跨介质原子提交声明。缺任何所选目录覆盖，顶级无 pending 时
为 unknown；原 pending/cancel/预算优先级保留。known/compatible/ambiguous 正证据不降级；
原 new/incompatible 整体判断在缺覆盖时为 unknown，候选内部已有差异仍保存。
new 仅指已完整枚举的**所选历史目录**中没有匹配，不是新性能退化或机制反证。

新增 `history-revision-catalog-coverage/1` 保存目录覆盖状态；组内仅存紧凑 status/complete/
snapshot_identity 引用，避免每组复制所有选中 run 明细。requested history 顶级另带
status_scope=catalog_coverage_and_review_attempts、absence_is_not_resolution=true，明确
checked 只表示目录覆盖及原复查尝试已结束。原每 revision payload.mechanism_check.complete
仍为 false，目录 complete 不升级机制充分性；无适用观测仍 insufficient/
applicable_observation_missing，不生成 normal/refuted/resolved。无历史选择不加新字段，
不改原始首根因、帧人口、丢帧计数、预算、request/1、reduce/1、原生 ABI 或事实缓存版本。

### 下游与真实接线核对

已只读核对 src/static 中 history_reviews、history.status、previous_runs、history_identity
消费者。run_publication 仅验证并原样保存顶级状态，problem_review 仍只登记原 per-revision
supported/insufficient；未发现报告/助手将 unknown 默认转 new/checked 的映射，本缺陷无需
越权改 A07。旧未调用 Catalog.annotate_history→problem_identity.match 仍有旧 Python
new 判断，但正式链没有调用方；本任务未恢复、调用或重写该退役路径。

### 暂存文件与实际检查

- 独占新测试：`tests/test_history_revision_coverage_h01.py`。
- 完整7文件拟议diff、LF完整文件、baseline/proposed SHA清单：
  `outputs/sprint-20261018-a04/revision-coverage/revision-coverage.patch`、
  `proposed/`、`patch-manifest.json`。生产3处职责实现及A02四runtime接线均未应用。
- `apply_staged.py` 默认只做SHA只读核验；应用必须负责人释放当前守卫后显式 `--apply`，
  `--only` 可限制原owner文件，保留原换行，任一源漂移先拒绝，不覆盖其它未提交修改。
- 最终 staged 6份Python AST检查通过；C++暂存完整TU实际运行
  `.toolchain/LLVM/bin/clang++.exe -std=c++17 -O3 -Wall -Wextra -Werror -I native -fsyntax-only .../proposed/native/unit_population.cpp`
  exit0，见 native-syntax-final.log。这只是严格语法检查，不冒充链接或原生行为验收。
- 真实SQLite/原子冻结/恢复IO：**14 passed，0 failed/errors/skipped，pytest 19.96秒**；
  使用 H01_REVISION_COVERAGE_STAGED 明确加载暂存 IO 文件，`-k 'not test_native_'`。
  覆盖合法空目录、缺run/跨布局、两run仅一有目录、显式同事务、恢复不追live、旧快照不补、
  篡改、取消/预算和新修订越过旧发布水位。见 io-user-final.log/xml。
- 首轮沙箱 pytest basetemp 的 WinError5 环境错误完整保留；随后当前用户新独占目录的
  1 failed/13 passed 是新增测试误计 BEGIN 前既有迁移检查SELECT，已收紧观察范围。
  最终14过；未改产品/旧测试断言/冻结基线消除失败。
- 同一新测试中另有 **11项真实原生用例待合入后执行**：要求显式新候选及源/库摘要守卫，
  实际 raw ftrace→native execute→durable receipt→reduce，检查新/旧/缺/部分目录、
  水位、正匹配、取消、集合篡改及无历史默认输出；没有使用旧DLL/默认库跑成“通过”。
- 100个显式run/1000条修订、7次本地SQLite暖读中位：原list 14.51ms，新snapshot 30.44ms，
  新list 22.55ms；额外Python峰约397KB。没有读Trace；只是局部元数据新增成本，非原生
  规模吞吐或4000份验收，见 local-cost.json。此前成本脚本根路径及AST脚本默认GBK问题
  已仅修正独占检查工具，产品不受影响。
- `delivery.json` 记录7生产文件与baseline SHA全相同、各产物摘要及明确未应用状态。

**等待项：**负责人在 A16/9fee 当前验证结束后审批应用；A01/原owner统一新候选构建；
执行并独立核验11项原生用例、相关编排矩阵及最终真实保存/恢复读回。当前交付是可执行
暂存补丁与真实IO证据，不能记为产品缺陷已修复或 H01 全部验收通过。真实业务效果由用户
验收；本任务不自动接 H02、外围任务或下一项。

## H01 — c55集中验收5失败分类及单TU返修提案

A00派发接续，只读生产 AGENTS/原交接与 A01 mature-integration 的 checks-1.log/xml/json，
并通过真实子Agent消息向A01核对候选与案例。c55明确候选为 perfsage-mature.dll，SHA256
`c55ac58dfaea44ff987b3f4c90b094473516b7112c38aee4e3823c6478a56c95`。
A01原73项66passed/7failed及所有原失败均保留；本任务只负责其中5项H01，另外U02 Fence
恢复与R13首帧字段由原owner处理。生产native/src始终冻结，无A04应用、构建、旧DLL回退
或默认库替换。独占产物为 outputs/sprint-20261018-a04/revision-coverage/failure-review/。

**四空目录状态失败是真实产品缺陷。** 正式 analysis_unit.cpp:execute_unit 把
range_input=manifest直接传给plan_comparisons/build_population_plans；后者仅selected_history
读端接受direct，其config/selected runs/catalog/run_id只从nested manifest读，导致所选run
从unit计划消失。真实c55两形状探针读取/解析同一合成raw Trace、实际execute、保存收据和
global reduce：direct的unit=not_requested但global=checked；wrapped同正文则unit/global
均checked；nested manifest=[]原来被静默吞为not_requested。这不是fixture“不适配”，
原checked/unknown断言保留。A00核准同TU规范化一个manifest视图，并拒绝显式非object。

**正历史用例的旧fixture缺前提，同时发现两处独立产品漏洞。** 原自动帧没有机制
rule_version，不能把Catalog回落的adaptive分组版本冒充机制版本，因此只在本人新测试
提供真实外部metric携带固定合成机制rule_version，并独立保留缺版本/显式null/unknown
必须insufficient的反例；不弱化known、首根因或计数断言。显式版本仍真实保存在
scope_identity.observation.metric与analysis.metrics，但业务finding平面未投影它；
history_candidate_identity只读平面因此丢版本。A00核准从严格相符的已冻结原观测恢复，
要求原observation/source/thread/start/end与finding相符，平面真正缺字段才用原值；显式
null/unknown不补已知，不从group.revision/normalization猜机制版本，原candidate/saved
identity优先级不变。

另一个独立漏洞在history请求producer：沿用root observation_id却把purpose改history_review，
RS2的investigate_requested_scopes正确拒绝requested_identity_conflicts_with_existing_root。
即使修复direct/wrapped输入并补显式版本，c55仍pending/insufficient；不得为历史放宽RS2。
最终同TU提案生成history-review-observation/1独立稳定ID，绑定run/evidence snapshot/
catalog snapshot/revision/原obs/原scope；保存history_original_observation_id以及现有
original_scope_identity/original_observation，selected=false。消费端严格验证原scope/source/
thread/ranges/revision/hash后回连原obs；finding仍按exact request_identity匹配；checked与
原历史预算仍按物理原obs盘点，重复恢复/不同revision不以同一root ID冲突。旧显式请求保留
旧解释，不静默升级历史。无新表、端点、原生ABI或缓存版本变化。

发布与统计排除真实位置已核：analysis_unit.cpp:594-602依原scope/reference/control身份，
将新review放validation_findings而非business_findings；unit_work_evidence.cpp:361-365只
允许额外normal_control/baseline_frame_reference进入U02，history scope被排除；population
原有history_review不进入materialized deep facts/原target IDs。既有复查抑制逻辑保留null
影响量及causal=false，producer额外selected=false。本人positive断言增强为distinct review
ID、严格原scope回连、validation-only、首根因列表相同、U02 segments及eligible不变，等待
新库行为验证；静态排除点不冒充已运行通过。

**实际检查：**本人26项在真实c55集中复核为21passed/5failed，pytest38.73s；四状态失败与
正历史版本前提失败真实保留，后者是新增强断言暴露投影丢字段。新增null/unknown两负例
另跑2passed，pytest4.79s（非新补丁验收）。本人测试仅修显式UTF8读取、合法已冻结版本
fixture并增上述反例/强断言；未改旧冻结基线或他人测试。全部源/候选前后SHA守卫无漂移。
two-shapes.json/log保存实际direct/wrapped/非法wrapper和versioned复查冲突证据。
最后完整staged TU用C++17/O3/Wall/Wextra/Werror实际syntax exit0，未链接/执行新算法。

**精确交接：**failure-review/native-history-consumption.patch为最终三修单TU，
native-history-consumption-two-fix.patch保留前一评审版本；native-fix-manifest.json记录
native/unit_population.cpp before SHA `e05d3925e8c5ce055d4ad9cc78cb4f6ce00468ad835162b41c3fff7bafdb7768`，
LF after `eec3538b8fe63fbbd0f67f7736a5b8117b4383c58d36c3d2d1f6c86d131547d4`，
生产CRLF after `59d75f7ee927e05c5c1dd8b97eb08b97ee9d2e6dc5f207a19ce75158d6f60ac4`。
最终patch SHA `e4cce2bf460c53ff7e4991a512b58bd4f1ebc95884387f9bcefc3eb8b8cdc0c0`。
classification.md为逐案分类，delivery.json绑定候选、源守卫、测试/XML、最终补丁和待验项。
算法owner仍A04，仅精确补丁由A00委托A01 CAS合入统一新候选；RS2编辑权不动。

本轮已停止检查和写入并释放并发槽。**待验：**新候选统一构建后实际执行三修、28项本人
用例和独立工程检查，核原生复查恢复去重、版本保留、原始首根因/人口/影响不变及unknown
边界。当前不能说5失败已修复或H01通过。后续只按A00新的followup接回，不自动构建或H02。

## H01 — 步骤14收口审计与最小补验交接（未执行原生）

接A00明确派发，只读审计AGENTS、architecture-v1 README/contracts/migration、implementation-v2 README/priority/H01/D03/D13/design-inventory、原台账和现生产。保护534项当前候选源冻结；本轮只新增独占 `outputs/sprint-20261018-a04/h01-closure/` 及本节，未改生产src/native/tests/公共文档/台账，没有C ABI调用、构建、性能或部署。

**已接线核对：**精确授权注册locator→freeze_history→summary/catalog独立身份→native_execution/mode_execution/run_continuation→仅global frozen_input.history_summary_input→共用C++ frozen_history_population/historical_population→已保存comparison_contract。Catalog显式事务/发布水位、direct/nested manifest、独立review observation及未知rule_version保护已存在；不重复实现。正常metric样本与frame exposure分母独立，缺硬件/刷新/度量/范围/采样/覆盖不能因null相等变可比。exception仍区分单档损坏unavailable与取消/超时/资源/身份拒绝，不改变原首根因、预算、计数或半开范围。接口继续native-history-input/1、history-summary-input/1、history-revision-catalog/1、history-comparison-detail/1，ABI1，未更改缓存版本。

**证据分开归属：**9fee独立8场景仅人口装配；f086独立22场景是H01/U02/R13混合成熟子集，包含H01目录/冻结版本消费，不能全计H01。当前104r2/55d作者287项中确切28项H01目录检查已核XML。只读核定当前binding SHA296987a26a1976ab5e06eb3e06cec0a5d0feb677d5b1f61b6c114e4cb2b05d85，534项combined_sources无漂移，candidate/sidecar摘要匹配；不把旧库收据冒充当前完整验收。

**精确剩余：**旧快照Python读端和手造not_recorded envelope原生读端各有证据，但尚缺它们串联经过当前104原生global归并。暂存1项真实生产函数桥接测试：合法扩展前`/1`格式合成文件→freeze_history(require_existing)→history_reduction_input→_reduce(C++ global)→write_result/ResultReader，禁止live读、文件原字节不变、not_recorded不补零或人口。它是合成旧格式兼容输入，不声称来自旧发行版实际档案。该测试显式绑定库/侧车/534源、ABI与实际库SHA，前后核验，不用默认库。另列已有8函数/11参数化最小检查选择器，总提议12项，均未在本轮执行，等待A00释放功能/性能独占并派独立者。

**不越界阻塞：**H02差值/知识解释变化归H02/A04；自动机制版本生产归R12/A10+公共A01；历史专门视图归P01/A07；响应入口归R14/C12/N02/P01。现自动rule_version未知继续insufficient，不用adaptive分组版本填补；这些未来生产能力不作为无限阻塞H01 H-A/B/D的前置。整项H01当前不标完成，A16独立裁决后A00登记。

**实际检查：**`python -X utf8 outputs/sprint-20261018-a04/h01-closure/audit.py` exit0；核534 source hashes/库侧车/binding、实际XML28目录作者用例全通过，生产函数/字段位置映射齐全；新测试只AST解析通过，0原生调用/0构建/0性能。只读rg发现既有pytest临时目录ACL拒绝，未改ACL，未把未读旧档案宣称为旧发行版回放证据。独占closure-scope.md及closure-audit.json列版本/异常/生产消费者、H-A/B/D/可比性映射、最小选择器和逐项实际责任人。delivery.json密封SHA；本轮按A00要求停写释放槽，不自行开展H02。



## H02：局部实施设计与认领（独立核准待接线）

接A00明确派发，本轮只执行H02，保护534项候选源码、RS2和其它在途修改。完整读取AGENTS、implementation-v2 README/priority、H02/D03/D13、原H01交接与台账，并核H01当前104r2独立12场景接受收据。只修改独占 `outputs/sprint-20261018-a04/h02/` 和本节，不直接写公共unit_comparison/头/注册、Python IO、报告、台账或冻结基线。

实际生产路径为freeze_history→history-summary-input/1→global frozen_input→frozen_history_population→historical_population→comparison_contract.history_comparison_detail→既有保存/读回。H01现函数保留cohorts/正常分母，但measurements为空且明确performance_differences_require_H02；不是已有差值能力。selected_runs及其顺序无目标/基线或时间方向授权，不能暗选末条/字典序做基线。精确函数字段、原文件hash、异常/版本/成本设计见独占local-design.json。

已向领航提出显式冻结comparison_pairs的跨层最小合同，缺省pairing_not_requested；A02只负责授权/冻结/转发，差值计算在独占新增C++模块，A01把窄hook合入原historical_population，P01只读投影。相同完整H01坐标的记录算显式arithmetic_mean_saved_metric_records；任一缺测不填零，基线0保留绝对差但比例null；知识/实现版本差独立，不能单独写性能劣化或恢复已删Trace的因果。最多32对/256行，不全量两两比较；共享派生预算接口待领航对齐。尚未构建/调用原生，不冒称H02交付或独立通过。


### H02 暂存交付：显式冻结观测对、独立版本解释与共享预算

**范围与设计核准：**按A00后续确认，本轮只服务丢帧和应用启动，操作响应暂缓；不以R14作为本交付前置。最初local-design.json的均值提案已被否决，最终为精确单条已保存观测对，不做均值/P95聚合、分母换算或同名/时间自动配对。新可选request.history_comparison_pairs每条严格为comparison_id、baseline/target（各run_id/result_revision/metric_id），最多32对、单字段≤256 UTF8字节、键值文本总量≤12KiB。必须来自已授权history_ids映射后的engine_run_id与冻结摘要唯一result_revision/metric，缺省无pairs完全不改变旧bytes/identity/reuse键。pair_identity独立hash规范pairs，组合snapshot再绑定旧summary_identity；旧快照不能补新pairs，也不追live。精确实现设计见implementation-design.json，旧提案历史保留。

**暂存代码与实际接线位置：**独占unit_history_differences.cpp/.h借用H01已生成人口与冻结摘要，唯一忽略的比较坐标为side角色标签，其余硬件/刷新/定义/单位/范围/采样/覆盖完整相同；jank还检查相同正execution_count及已声明capture_seconds。C++直接取原观测值，0基线保留absolute_difference、relative_difference=null；缺测/不可比保持null/unknown，知识/组件/实现/rule版本变化只列解释版本轴，不重建根因、删除Trace的因果或称实测劣化。输出为独立comparison_contract.history_comparison_differences（history-comparison-differences/1），不覆盖H01 cohorts/分母、原根因、计数或M03结果。Python补丁仅授权引用/规范化/冻结/保存/恢复/转发，报告P01只读新兄弟字段，不重算。

**公共所有权与最小合入：**所有生产源仍未改。io-patch-manifest.json列7个Python源原hash/精确提案（A02 history/engine/mode/continuation/worker/reuse，A13 app准入必须与E01当前钩子owner-merge）；native-hook-proposal.json列2个公共CPP、build_native.py显式source tuple及pyproject.toml显式安装资源补丁。新增共享窄头unit_work_evidence_budget.h归A01，原四参U02入口委托同一五参实现回传host own reservation；不改analysis_unit_contract.h，避免为此让全部TU重编。被替代的大头补丁已移至superseded/common-contract-header，不得应用。新增CPP/H/窄头共3份资源均列入pyproject提案，不以源码态可构建冒充安装态可用。

**预算/取消与真实同时存活：**仅显式pairs预付有界状态header和规范化hash临时字符串，仍计入8MiB/256KiB shared封顶；不新增未计费控制元数据例外。M02自身公式不改，M03前组合header，并为仍live的host work_summary_refs容量预留；M03→U02原顺序和U02公式不变，U02原meter随后计caller表一次。新五参出口在fixed_header_fits早退前亦回传真实meter，不会{}→0再次mint额度。H02在outer（inner返回/caller临时表释放后）只使用真实累计host prior的剩余额度，保守保留峰值计费，容量不足仍保存capacity_limited/partial、requested/omitted/reason。无pairs不启用这些新预留或H02输出；新显式模式会减少其余可选元数据额度，是本功能有意局部语义，非放大预算。取消走同一ControlView，资源异常不转正常。A01/独审必须核其它view/borrowed表的live边界，这些计费不是进程USS/RSS证明。

**已实际检查：**check_io.py 2在最终IO暂存源上完成21项作者检查（0.2512327秒，含8类非法引用、UTF8字段/总文本上限、无pairs旧快照bytes/envelope逐字一致、身份分层、删除旧摘要后的冻结恢复、不追live、旧快照不得补pairs、tamper拒绝）；首轮19项收据保留。所有11个既有生产文件原hash仍一致，全部暂存Python通过AST；TOML解析且3个新native资源齐全，两个typed JSON输入有效。35个真实CABI场景和10组typed C++边界仅prepared_not_run，0构建、0原生调用；不把旧104r2当作已实现H02或用Python回退验证。native测试覆盖startup真实duration单位、0基线、缺测、正常样本、显式跨side、知识变化、分母变化、未知坐标、非法身份、容量显式遗漏及保存读回；typed补独立满配额状态/取消/U02空输出live引用计费与4/5参等价。

**剩余/等待：**A00独立设计复审→A01 exact公共合入/同批真实构建→当前原生路径行为/局部成本及安装资源检查→A16独立验收→台账；P01仅消费保存字段。尚无当前H02产品端到端/真实业务/USS或4000份结论，没有默认库、服务、部署、发布、报告打开或冻结基线变动。仅交本H02，不自动开展其它任务。


### H02-R2：独立审查确认的数值精度边界返工（rev2暂存）

依据A16最终delivery-reconciled.json（53480d2a063b00d0f3096886c1ad572997dc7cc197e3cc4c2a73aa497e41ec93）与R2-static-numeric.json（0bf74c32cac275630f96fe286e9392b0511208e1daecefbacf8504c45e061d5b），只修R2。R1因遗漏原M03的16KiB/4KiB保底已撤回，本轮没有为R1改预算、公式、公共hook、IO或旧断言。原44个制品已逐SHA核验保留，所有改动仅在独占h02/rev2及本节；仍禁止构建/CAS/native，不触其它会话在途CPP。

**实际修正与契约：**H01 member.value原本把int64投影为double，不能从它找回9007199254740992和9007199254740993的差1。H02继续借用原H01 cohort/member作人口及可比性授权，数值改借冻结metric.count（jank）或metric.measurement.value（startup），不改H01生产输出。I/I先做有溢出检查的整数减法，方向按整数，安全≤2^53绝对差保留原可精确的浮点JSON表示，宽绝对差保留int64字面；原typed端点保持I，不先转double。relative允许明确binary64近似，零基线比例null，比例溢出只让比例未知，不抹掉已知绝对差。mixed仅整数≤2^53允许精确转binary64，其余numeric_precision_unavailable/两差null/方向unknown。F/F按A00明确核准保留有限非负saved_binary64语义，不新增TwoSum或十进制严格框架；缺测/非法/负数/NaN/Inf保持未知。新增numeric_basis说明整数绝对差与binary64派生的界限，history-comparison-differences/1仅增字段，输入/ABI1/H01身份/缓存及冻结基线不变。详见rev2/numeric-policy.json。

**最小差分与旧检查保留：**rev2/override-manifest.json只覆盖新增H02 CPP及两个专属测试，列原/新SHA和精确diff；原公共/包注册补丁全部沿用，不改analysis_unit_contract大头。原35 CABI测试函数AST完整保留；原10 typed组的25条assert文本/重数保留。typed fixture补真实raw count0/10；原缺测例同时清raw count与member，保持相同未知断言，防止只修改展示值却把有效raw当缺测。新增20个CABI数值场景（jank/startup分别覆盖相邻>2^53、int64最大边界、零基线、unsafe/safe mixed、有限float、负数与比例溢出），新增13个typed边界含NaN/Inf。

**实际检查与未运行：**rev2/verify_rev2.py只执行静态/语法/摘要检查，0.0696789秒：原44制品SHA不变，预算/授权/header/取消相关旧源码段逐字相同，旧Python AST与typed断言保留，新Python AST及typed JSON语法通过。55 CABI场景和23 typed组均prepared_not_run；0构建、0CABI/native、0CAS、0已过IO重跑。不把静态counterexample或作者准备数冒充实际原生通过，不用旧104r2或Python重算补结果。数值部分新增常数成本/少量标量存储，不增加查询或Trace复制；实际局部耗时/内存仍待稳定源码后的同候选检查。

**交还：**A00/A16先独立复核R2→A01待源码所有权稳定后用rev2三份覆盖原暂存并统一构建→55/23实际原生及相关等价/成本/安装验证→独立接受后登记。原独审12 IO和作者21 IO无需重复。响应暂缓不作本任务前置，没有默认库、服务、发布、报告打开或真实用户数据变动。此返工暂存交付后停写释放槽，不自行接下项。
