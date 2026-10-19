# A16 G02-PLATFORM-R2 交接（平台/窗口/启动验收用例局部返修）

任务：`G02-PLATFORM-R2`。只修平台/窗口/启动**验收用例接线**，不改产品投影、根因规则、
Fence/启动业务或冻结业务输出。独占写：`outputs/external-cooperation/G02-PLATFORM-R2/`
与本文件。作者目录 `tests/g02_external_platform/`、`freeze.json`、产品源、公共 conftest、
原生源、架构与台账全部只读。未构建、未加载、未调用任何原生库，未打开任何报告 HTML。

结论：R1/R2/R3 的**本地部分**已按正式返回合同与正式字段修复并在本任务目录实际执行；
19 个 native/保存投影用例仍为 `prepared_not_run`（无领航/A01 提供的 source-bound 候选绑定），
不以“组装了请求”算通过，也不影响任何冻结业务基线。

## 1. 固定输入与 SHA 核对

| 输入 | 声明 SHA256 | 实测 |
| --- | --- | --- |
| `outputs/external-cooperation/G02-PLATFORM-CASES/delivery.json` | `ff8dbbabfa32f5f2db011b3553727dba7a0b39476672ef4d87cacb38c8f73423` | 一致 |
| `outputs/sprint-20261018-a16/external-cases-review/delivery.json` | `d03ee993243eafe0541d032d6fc1031acf8a7d5acbf1d0c839b5b7a679e0b4f1` | 一致 |

- 作者交付列出的 23 个 `tests/g02_external_platform/` 文件（含 `freeze.json` 与 16 个冻结
  输入）逐字节未变；证据 `outputs/external-cooperation/G02-PLATFORM-R2/integrity-guard.json`
  （`author_files_unchanged=true`）。
- 已读 A13 停写输入 `outputs/sprint-20261018-a13/external-case-repair/partial-handoff.json`：
  `implementation_status=no_changes`、`not_written` 明确“无候选绑定/无实施代码”，因此本轮
  不把它当已批准 binding。
- 工作树本身在任务开始前已有未提交的产品/文档改动（`git status` 109 项），本任务只读它们，
  未覆盖、未回滚、未提交。

## 2. 三项返修与合同映射

### 2.1 R1：native 返回封套未被解包（P1）

**正式返回合同**（不改动）：

- 生产者 `native/analysis_unit.cpp:746-753`（execute）与 `:444-446`（reduce）返回
  `native-analysis-unit-result/1`：`schema / unit_identity / analysis_fingerprint / attempt /
  analysis / receipt / continuation / diagnostics`；`receipt` 为
  `native-analysis-unit-receipt/1`（`:713-718`），计算正文在 `analysis`。
- 消费者 `perfsage.vnext.native_result_projection.trace_result` / `mode_result` 只接受计算正文，
  缺 `status/sources/metrics/...` 即 `NativeUnitRejected`。

**缺陷**：`run_platform_cases.py` 原 `_execute` 返回 `(manifest, native_unit.execute(request))`，
三个 consumer 把外层封套当 analysis。

**修复（唯一 adapter）**：

- `_execute` 现在返回执行记录（`manifest/source/request/outcome/analysis/reference`）；
  `verify_native_outcome(request, outcome, work)` 是唯一解包点：
  1. 非 dict、`schema != native-analysis-unit-result/1`、缺 `receipt` 或缺
     `native-analysis-unit-receipt/1` → `NativeUnitRejected`；
  2. 复用**生产**封套校验器 `perfsage.vnext.native_checkpoints._save_outcome` +
     `_load_outcome`：校验 `unit_identity/analysis_fingerprint/attempt` 与请求一致、
     `receipt` 覆盖冻结 `source_identities/run_id/configuration/kind`、`analysis` 为对象且
     `execution_status|status` 为字符串、`continuation` 结构合法；并把完整封套字节落盘为
     持久收据（`work/native-unit-checkpoints/<unit>.json` + `.reference.json`）；
  3. 只返回 `analysis` 子对象，绝不把任意 dict 当 analysis。
- 三个既有 consumer 保持原样被复用（`trace_result`、`mode_result(fence-gap)`、
  `mode_result(startup)`）；新增 `work/native-envelope-audit.json` 与 receipt 行
  `native_envelope`（封套 schema、unit_identity、attempt、receipt run_id/kind、analysis 键与
  摘要、reference），保留原封套身份，且不向 per-case view 添加迎合性断言。

**反例证据**（`evidence/harness-r2.json` 的 `adapter_checks`）：

- `native_envelope_contract`：用**声明为构造的**封套走正式校验器成功解包，同时证明
  `trace_result(envelope)`、`mode_result(envelope,'fence-gap')`、`mode_result(envelope,'startup')`
  仍被正式 consumer 拒绝（即原 R1 缺陷确实会被拦下，而不是靠绕 validator 让测试继续）。
- `native_envelope_rejections`：8 类错误封套全部拒绝——非对象、错 schema、缺 receipt、
  缺 analysis、analysis 无 status、unit_identity 不符、attempt 不符、receipt 源身份被改。
- 以上均为 adapter 合同证据：`fabricated_documents=true, native_evidence=false`，
  不计入 19 项原生通过。

### 2.2 R2：视图缺字段与类型冲突（P2）

逐项从**原始合成输入**和**正式权威字段**核取，未删断言、未在 view 内推根因、未制造正常状态、
未改产品。字段映射（旧 → 新）：

| 用例 | 旧键/旧取值 | 新键/新取值 | 权威来源 |
| --- | --- | --- | --- |
| `FENCE-THREAD-GENERATION` | 视图无 `present_fence_gap_start/end/duration`，主比较 `view.get(key)=None` 必败 | `present_fence_gap_start=1050000000`、`present_fence_gap_end=1150000000`、`present_fence_gap_duration=100000000`（整数，bool 被拒） | 生产字段 `window.frame_decision.present_fence_gap.{start_ns,end_ns,duration_ns}`（`native/unit_scopes.cpp:1306-1307`）；输入侧由 `fence_thread_generation.ftrace` 中两次相邻 `Waiting for PresentFence_1 20/21` 的**返回时刻** 1.05s/1.15s 独立推导 |
| 同上（新增交叉核） | 无 | `present_fence_gap_input_endpoints=[1050000000,1150000000]`、`present_fence_gap_matches_input=true` | 原始 Trace 字节（`present_fence_input_gap()`）；产品 gap 与输入端点不一致即失败 |
| `FENCE-HALF-OPEN-BOUNDARY` | `excluded_frame_identity_absent: 6203`（把 6203 整数与 `6203 not in identities` 的 bool 混比，必不相等） | `excluded_frame_identity: 6203`（身份参数）**与** `excluded_frame_identity_absent: true`（布尔断言）分字段 | 输入侧：`fence_boundary.ftrace` 中唯一**恰好起始于排他右端点 110ms** 的帧就是 6203（`excluded_boundary_identity()`）；半开语义不变（`end==start` 记为 prior，`start==end` 排除） |
| `STARTUP-FOCUS-ONLY-UNRESOLVED` | 无 `resolution_statuses`；`association_statuses` 从 startup 行取，但 `startup_count` 期望 0 → 必败 | `resolution_statuses: ["guest_focus_candidate_requires_unique_desktop_association"]`、`resolution_association_statuses: ["unmatched"]`（本用例的 `association_statuses` 键**改名**为 `resolution_association_statuses`，语义移出 startup 行） | 生产 `analysis.external_frame_resolution`（`native/unit_scopes.cpp:2363-2365`，经 `native/analysis_unit.cpp:627` 合入结果）；`mode_result('startup')` 原样保留该字段，`native_preview_projection` 不裁剪 |

约束与反例：

- 读取器均在字段缺失/类型错/自相矛盾时抛 `AdapterContractViolation`，不静默返回 `None`：
  gap 缺 `duration_ns`、`duration != end-start`、端点字符串/bool、两个窗口各带 gap、
  `external_frame_resolution` 缺失/非数组/行非对象/无 status/空 status/association 非字符串。
- `present_fence_gap_matches_input` 在跳变用例（serial 20→22）为 `None`，因此该用例不声明
  输入端点期望（跳变时内核本就按不连续回退，`present_fence_gap_absent=true` 保持）。
- `fence_view`/`startup_view` 已从 native 执行中抽出，可用**声明为构造**的已保存文档组合测试
  （`saved_view_composition`），断言的仍是 suite 里原有的期望值。
- 未删任何旧断言：`present_fence_gap_absent`、`present_fence_gap_durations`、
  `association_statuses`（对确有 startup 行的用例）、`analysis_interval_absent` 等全部保留。

### 2.3 R3：执行源、版本与来源变更拒绝（本地部分）

`freeze()` 仍只固定 16 输入 + 4 只读既有基线（未改）。新增的执行源台账与守卫：

- **实际调用的 Python 装配/报告源**：`main()` 以导入增量为准，运行后列出**实际被调用**的模块
  → 路径 + SHA256（本次 20 个，见 `runs/run-004/receipt.json` 的
  `execution_sources.python`）。示例（与独审 `inspected-product-inputs.json` 的物理 SHA 一致）：
  `perfsage.native_unit` `16fc4982…`、`perfsage.vnext.window_tasks` `767bda15…`、
  `perfsage.vnext.window_inputs` `c4451d19…`。
- **候选运行时才会被调用的消费者**（本轮未执行，仅登记当前字节，不当已绑定）：

  | 消费源 | 当前 SHA256 | 字节 |
  | --- | --- | --- |
  | `src/perfsage/vnext/native_execution.py` | `f2cc88f34163ebcdb10c1bf7cd3a2601547ae1176e34a1e5b51422e28b7905f3` | 21726 |
  | `src/perfsage/vnext/native_checkpoints.py` | `ac3a4bbed9f63d8f9ec1884d95eff32aab024ba7895151ced053fa06af548200` | 9022 |
  | `src/perfsage/vnext/native_result_projection.py` | `93a16a89529bd1f42fa35b4f430cca8037329b8a2700240b90f87c840fe9f0ba` | 8530 |
  | `src/perfsage/vnext/native_preview_projection.py` | `16981515bee9841e985852d827767f0ded7dff8cc1bc67f4854cda2061eed247` | 2211 |
  | `src/perfsage/vnext/result_store.py` | `57269f5b250b065adc659958ff623979cb1f4299fe2d9fd91e4f1887cfe048fd` | 16444 |
  | `src/perfsage/vnext/frame_explanation_assets.py` | `58b39259b9a417fcc2c64b62465ce163964912c960bfb17fdd4520525622a1a2` | 10070 |
  | `src/perfsage/vnext/external_report.py` | `b97e01ad3c0b3100bdc13c0ef26e0d918ab6de36ae9ad299825364f8d315a60e` | 7514 |
  | `src/perfsage/vnext/legacy_report_adapter.py` | `1c3148f5efc3ba32a2368cd5a1ca3faf4af1e80a7b06df72db483a4f451a72c5` | 99812 |
  | `src/perfsage/vnext/window_report.py` | `39198c706a6a34fcc0d9aa3c2ca5af2922885de39102a2a8b5f5cd54e12ecbeb` | 23238 |
  | `src/perfsage/vnext/trace_display_names.py` | `84ad576a1bbbdc92cbd432aca8516e3f70d5de769213305353744d21ff8370b3` | 8147 |
  | `src/perfsage/vnext/publication_metadata.py` | `4abb6bede610f2dbe66920dba69fa0380f322ac6583a9ac5f5ca7ca0be5f8924` | 3911 |
  | `src/perfsage/vnext/task_graph.py` | `fb3b2baf365a00b82ad5c0fa43bcf02324453ec6a3089223d52ae8e3e5c8c0f8` | 11175 |
  | `src/perfsage/startup_report.py` | `a4b7f841a2c6777be9c592e82d03bf53ad440f374cb42ce6ea77d45f4a76b6fc` | 52808 |
  | `src/perfsage/reporting.py` | `cbac88055380db5094a407bdd71603d91eee997230eccc0e360148f0b2a0b5b4` | 11417 |
  | `src/perfsage/trace_thread_names.py` | `8d92b786a983f6f4bea240211b2a54b416ffc2ebeccfdafb163ef0905ce58e1f` | 2563 |
  | `src/perfsage/interval_ops.py` | `59a4edf862c404ffd7d4310ffd452fdfe598e9d49cac6e268d6cdd9d7869e9e8` | 21003 |
  | `src/perfsage/native_library.py` | `ba2062bfdd7e0eeec3111b29f4c9d5358ae3b5ab21f21196b847ce7c3ab74eb2` | 1325 |

  这些源一旦在候选运行中被导入，就会自动进入 `execution_sources.python`（导入增量），
  并纳入 286 个产品源的前后守卫；无候选时它们不出现在“实际调用”清单里。
- **原生源**：`NATIVE_UNITS` 六个必需 TU；完整原生闭包来自候选构建收据
  `sources`（path→SHA）；无候选时 `execution_sources.native=null`、
  `native_binding="absent: no lead/A01 source-bound candidate was supplied"`。
  本轮登记的当前字节（不等于已绑定，候选收据必须自带同次构建哈希）：

  | 必需 TU | 当前 SHA256 | 字节 |
  | --- | --- | --- |
  | `native/analysis_unit.cpp` | `d997c57b0fdc142b6869ba6536a763187b838bbbf1d641372bab0fc227fbd56a` | 53294 |
  | `native/unit_scopes.cpp` | `bd96643e4a1a43e581c78c8346df6570db50edbe33f3882257fc99bc43594769` | 232898 |
  | `native/unit_investigation.cpp` | `356c397e2d416001e8243b9c4c5e69808ddb68769624ea2b2f945814bd05dc4b` | 228900 |
  | `native/fence_chain.cpp` | `b57a3784e68f76036c544fd6f66e8432ca3daf89baf26881bd544ac689a4601a` | 46460 |
  | `native/analysis_dependencies.cpp` | `24ab6416f9dd148310c07b8519de4a905c1682227745e888003cf98e546ab3b4` | 64248 |
  | `native/unit_population.cpp` | `8a3dedae552b2def6f8ddebcbd09f129b97995e00b382f734e8f812c60322962` | 381050 |
- **版本**：`perfsage.__version__=0.1.0`、`ENGINE_VERSION=vnext-r5/1`、
  `REPORT_VERSION=vnext-report/1`、`native_analysis_unit_abi` 与
  `perfsage_conclusion_merge_abi` 仅在真正给出候选时探测（本轮为 `null`，不冒充）。
- **来源变更拒绝（保留并扩展）**：运行前对 `src/perfsage/**.py`（286 个）做快照，运行后再算；
  任一变化 → 已通过用例改判 `invalidated_source_changed`（附 `changed_baselines`/
  `changed_sources`），进程退出码非零。`invalidated_sources()` 由 `source_change_rejection`
  检查用真实 ROOT 实际调用验证（含“伪造摘要→必判变更”“缺失路径→必判变更”）。
- **候选绑定接口（留给领航/A01，不发明批准标志）**：`verify_candidate` 除原有
  “拒默认 DLL / 字节与收据一致 / 六必需 TU 存在 / 每个源当前 SHA 一致”外，现在要求
  构建收据必须给出**非空完整原生闭包**，并新增“**已加载实现身份**必须等于收据 artifact
  SHA256”的检查（`native_unit.implementation_identity()`，仅在提供候选时执行）；
  收据记录 `implementation_identity`、`required_units`、全闭包 path→SHA。
  没有 lead/A01 提供的 delivery/corpus/expectations + 完整源闭包绑定时，
  19 项原生/保存投影仍 `prepared_not_run`；本轮未把“组装请求”记为通过。

## 3. 实际执行与证据

命令（工作目录为仓库根）：

```powershell
# 1) 15 项原 harness + 9 项新增 adapter 合同检查（全部不触发 native）
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/reverify.py harness `
  --output outputs/external-cooperation/G02-PLATFORM-R2/evidence/harness-r2.json

# 2) 5 个正式入口/校验用例 + 19 项 prepared_not_run（无候选）
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/reverify.py entries `
  --output outputs/external-cooperation/G02-PLATFORM-R2/runs/run-004

# 3) 精确 patch 与前后 SHA；并把它应用到作者原字节的 scratch 副本上验证
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/make_patch.py --verify

# 4) 输入/只读边界复核
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/integrity_guard.py
```

`reverify.py` 只做一件事：把 staged 模块的三个路径全局重绑到（仓库根、作者只读
`inputs/`、本任务 `runs/`）。**不改**作者 CLI 的 OUTPUT_ROOT 门（该门只允许作者目录，故不
直接在作者目录跑 CLI，也不往作者目录写），不跳过任何 freeze/assert/期望。

| 类别 | 数量 | 结果 |
| --- | --- | --- |
| 原 15 项 harness（名称与断言未改） | 15 | 全通过（`evidence/harness-r2.json`） |
| 新增 adapter 合同检查（非 native 证据） | 9 | 全通过 |
| 原 5 项正式入口/校验（4 提交入口 + 1 窗口负例） | 5 | 全通过（`runs/run-004/receipt.json`） |
| native/保存投影用例 | 19 | `prepared_not_run`（无 source-bound 候选） |

保留的失败/环境问题（未用后次成功覆盖）：

1. 独审记录的首次 2 项 `TemporaryDirectory` `WinError 5` ACL 环境失败仍有效（
   `outputs/sprint-20261018-a16/external-cases-review/platform-harness-checks.json`），
   本轮未重跑、未改 ACL；本机以普通用户在本任务目录复跑同一 15 项全部通过。
2. 本轮首次 `saved_view_composition` 失败：
   `AssertionError {'anchor_thread_ids': ([500], [])}` —— 构造的已保存文档漏了窗口
   `fence_markers`。这是**用例夹具**不完整，不是产品缺陷；已在 staged harness 补齐，
   并用 `evidence/reproduce_fixture_failure.py` 以同一代码复现该失败，
   记录 `evidence/saved-view-fixture-failure.json`。
3. 本轮首次 entries 运行 `runs/run-001`：`execution_sources.python_count=0`
   （`product_root()` 在 import 期固化，重绑 ROOT 后失效）——adapter 台账自身缺陷，已改为
   运行时解析；`run-001` 原样保留，最终运行是 `runs/run-004`。
   `runs/run-002`、`runs/run-003` 是修复过程中的中间成功运行（runner 摘要不同），仅作历史，
   最终证据以 `runs/run-004` 与 `evidence/harness-r2.json` 为准。

未跑（明确）：19 项 native/保存投影真实执行；任何候选构建/加载/调用；
`native_analysis_unit_abi`/`perfsage_conclusion_merge_abi` 探测；真实设备/版本；
性能；生产批准；业务收益。

## 4. 精确 patch 与前后 SHA

作者原目录未改；修订以 staged 镜像给出，并附精确 patch
`outputs/external-cooperation/G02-PLATFORM-R2/G02-PLATFORM-R2.patch`
（`patch-manifest.json` 记录前后 SHA 与字节数）：

| 文件 | 修订前 SHA256 | 修订后 SHA256 |
| --- | --- | --- |
| `tests/g02_external_platform/run_platform_cases.py` | `22cf002e1c68e7854a97dce17f12da0820e156928424e8027351cf6b07545abb` | `2fdfd34bc2abc2aa03c8ff18ddf51caf5f3285d8d2c587de30985e3e833140ac` |
| `tests/g02_external_platform/test_platform_harness.py` | `8dce300f0700f2ca90c315acc7cfb323a24e2003e2a840fe39fcc500b6bed6d0` | `e604b97c375b320e402b617a28c5f38cc5df97d28b754d13a403622ffb0d4432` |
| `tests/g02_external_platform/suite.json` | `e17371d12362bfe301ae827f0d8425c55f5ad362ca76313a2b76dc0e821c1360` | `7880c75efab3671635f596c4845ca0cf4b93282f65befc6226890de037063964` |

`make_patch.py --verify` 在 scratch 副本（作者原字节）上 `git -c core.autocrlf=false apply`
→ 三个文件 SHA 与 staged 完全一致（`evidence/patch-check.json: all_match=true`）。
staged 其余 3 个文件（`freeze.json`、`generate_inputs.py`、`make_freeze.py`）与作者逐字节相同。
应用方式：`git apply outputs/external-cooperation/G02-PLATFORM-R2/G02-PLATFORM-R2.patch`
（需 `core.autocrlf=false`，语料与作者树均为 LF）。

## 5. 未解决项与产品接口

1. **19 项 native/保存投影仍未执行**：需要领航/A01 提供完整 source-bound 候选
   （库 + 同次构建 `.build.json`，收据须覆盖 `analysis_unit.cpp`、`unit_scopes.cpp`、
   `unit_investigation.cpp`、`fence_chain.cpp`、`analysis_dependencies.cpp`、
   `unit_population.cpp` 的完整闭包）。在此之前 `prepared_not_run` 不是通过。
2. **R3 公共绑定仍缺**：本轮只完成本地台账/守卫/加载身份检查；
   “root 批准的完整源集合 + delivery/corpus/expectations + Python/报告消费源绑定”
   由领航/A01 提供，本任务未发明批准标志或跳过开关。
3. **“主线程无法识别”独立负例仍缺**：独审判为 needs_evidence，本轮不新增场景
   （任务书要求不扩范围、不增加响应慢场景），保持原 `DEGRADED-MISSING-SCHEDULING`
   语义（明确无调度事实的同名应用输入）。需原作者补独立输入。
4. **postAndWait 的原始帧范围/身份精确比较仍缺**：目前以
   `frame_raw_retained = top_function 非空` 近似；精确字段（如
   `frame_decision.candidate_frames[].{frame_identity,start_ns,end_ns}`、
   `analysis_frame_range`、`frame_responsibility.ownership_intervals`）需原作者确认
   产品接口后补断言，本任务不臆造字段、不改产品来迎合现有结果。
   现状：`FENCE-POST-AND-WAIT-*` 的数值（25ms/25ms、50ms/25ms）与
   `responsibility_owners/accounting` 断言保留。
5. **保存投影用例**还需当前结论身份 ABI（`perfsage_conclusion_merge_abi==4`），
   只有真实候选能证明。
6. 本轮不判断产品缺陷：R1 是测试 adapter 缺陷；R2 三处是视图取字段/类型接错；
   R3 是绑定与台账缺口。真实 native 行为仍待统一候选执行。

## 6. 独立复验命令

```powershell
# 复算固定输入
Get-FileHash outputs/external-cooperation/G02-PLATFORM-CASES/delivery.json -Algorithm SHA256
Get-FileHash outputs/sprint-20261018-a16/external-cases-review/delivery.json -Algorithm SHA256

# 只读边界 + 作者字节未变 + staged 只有 3 个文件被改
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/integrity_guard.py

# 15 项原 harness + 9 项 adapter 合同检查
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/reverify.py harness `
  --output outputs/external-cooperation/G02-PLATFORM-R2/evidence/harness-r2.json

# 5 项正式入口（新目录名）
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/reverify.py entries `
  --output outputs/external-cooperation/G02-PLATFORM-R2/runs/run-005

# patch 复验（作者原字节 → staged 字节）
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/make_patch.py --verify
```

候选稳定后（由领航执行，本任务不执行）：

```powershell
.\runtime\venv\Scripts\python.exe -X utf8 outputs/external-cooperation/G02-PLATFORM-R2/reverify.py entries `
  --output outputs/external-cooperation/G02-PLATFORM-R2/runs/candidate-<new> `
  --native-library <G01候选库> --build-receipt <同次构建的.build.json>
```

预期：19 项由 `prepared_not_run` 变为真实结果；全绿需 24/24，且 receipt 的
`execution_sources.native` 变成完整闭包、`versions.native_analysis_unit_abi=1`。

## 7. 只读与密封

- 未写：产品 `src/`、`native/`、`tests/g02_external_platform/`、公共 `tests/conftest.py`、
  `tests/g02_acceptance/freeze.json`、冻结报告、默认 DLL、`ledger.json`、架构契约与 UML、
  其他会话的 handoff/输出。
- 未做：构建、DLL 加载、native 调用、ACL 修改、服务/默认库替换、打开报告、提交真实 Trace。
- 交付与状态：`outputs/external-cooperation/G02-PLATFORM-R2/delivery.json` 与
  `writer-status.json`（含 delivery/handoff 最终 SHA256），写完即停写，等原独审者复验。
