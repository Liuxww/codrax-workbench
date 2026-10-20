# A11 启研交付记录：R12-ART-JIT

任务书：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-ART-JIT.md`
（SHA `5ed13543f3fa87f16d138c7e3062eff3d24aad9bff2c838e1fa0a5f3baec5676`，与台账登记一致）。
本文件只记录本包；不改根台账，不声明整个 R12/R13 完成，不代替独立验收。

## 范围、输入与责任

开工前与封版前各核一次，全部匹配：

| 输入 | SHA256 |
| --- | --- |
| `docs/agent-tasks/implementation-v2/research-reviews/RG7.json` | `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727` |
| `docs/agent-tasks/implementation-v2/research-deliveries/RP28.json` | `a8124dc997d8f9e8d11fbd48a14b1d1002855c8a35c7c60f8eb01157964ff585` |
| `native/public_mechanisms.cpp` | `a7c9713a58c534107f45d06e78087475ed65c12edfd671f247f18da13525c290` |
| `native/unit_supplementary_explanations.cpp` | `75e44446cf300013567fcb74c74ab4cafde804b1693477cf50f06603981425fe` |
| `docs/agent-tasks/sprint-20261018/ledger.json`（只读） | `94a8f8d268e6797d4348b64f8eb5360eb2e82324333d7d7b789dd81fcad6741d` |

开工 `git status` 已检查：仓库有他人未提交修改，全部保持原样，本包未写任何产品文件。
只实现 RG7 准入的 RP28.P06；RP28.P03/P04/P05 是 `revise`，未实现：
不造 `affected_tids`、不做跨线程 JIT 归因、不改 OH/其他平台编译器语义、不建 TrimMaps 根因。

产物全在 `outputs/external-cooperation/R12-ART-JIT/`，本文件是唯一额外写入。
公共 `.cpp`/头/构建/版本资料只交精确 patch，正式合入与公共头写权归 A01。

## 实施设计（实际函数/字段/单位）

- 新 `native/art_jit_marker.h`（`namespace perfsage`）：
  `struct ArtJitMarker {bool execution; std::string_view method, kind, dex;}` +
  `inline ArtJitMarker art_jit_marker(std::string_view)`。
  无状态、零分配，三个字段按字面分隔符 `" (kind="`、`") from "` 切分，
  **不按空格切分**（PrettyMethod/dex location 可含空格、`)`、`/`）。
  不解析 kind 数值语义（OSR/baseline/optimized 单位成本不可混算，本轮不做）。
- `native/public_mechanisms.cpp::art_jit_execution`（35–44）改为委托该 helper。
  调用点 `perfsage_public_mechanisms_needs_states`（:62）与规则 7（:134）不动；
  接受集合与原实现逐字节等价（`build/out/*.jsonl` 的 `marker`/`observed` 两版完全一致）。
- `native/unit_supplementary_explanations.cpp`：
  删除 `rules[]` 的 `jit_compile` 项（原 320–323，裸名 + 墙钟）；
  新增 `art_jit_candidates(std::vector<Candidate>&, const std::vector<Slice>&)`，
  在 `candidates()` 内 `std::vector<Candidate> out;` 之后调用。
  条件：`perfsage::art_jit_marker(row.name).execution`（完整 method/kind/dex）、
  `slices()` 已有的同线程 + `complete` + `marker_complete` + 非 stack/async；
  计量：`row.running`（`state_intervals_ns.running` 半开区间）并集，单位 ns；
  门槛：保留原 3 ms 规则门槛 + 既有 `ceil(帧长 10%)`（`conclusion_impact.h`，半开区间）；
  输出：沿用 `candidate()` 的 `id/title/family/source`（`jit_compile` /
  “JIT 编译占用关键帧” / `runtime_compile` / 原 `guide` 来源），
  `impact=measured=Running 并集`、`contribution_intervals`、`measurement="running"`。
- 边界：`blocker_` 前缀重命名、`blocker_labels`、`work_titles` 均不动（沿用既有展示逻辑）；
  未新增字段、未改 ABI、未改缓存版本、未改 5 状态向量与半开区间语义。
- 版本影响：`build_native.py::_source_snapshot()` 用 `native.glob('*.h')` 收录所有头，
  新增 `native/art_jit_marker.h` 会改变源代次摘要；**需 A01 合入后刷新候选源绑定**。
  未新增 `.cpp`，不需要 `unit_names` 或 `pyproject.toml` 变更。

**待 A00/A01 核准**：`native/art_jit_marker.h` 的落点与命名空间、helper 名称
（`perfsage::art_jit_marker` / `ArtJitMarker`）是否符合公共头命名约定；本包不自行合入。

## 生产 → 消费 → 保存接点（已逐一追到代码）

1. `analysis_evidence.cpp:722` 用 `perfsage_public_mechanisms_needs_states` 决定是否采集状态；
   `EvidencePacket::public_explanations`（:1024–1059）调 `perfsage_public_mechanisms`
   （`public_mechanisms.cpp:90`，JIT 规则 7 在 :134），产出
   `mechanism="jit_compile"`、`impact_ns`=同线程 Running 并集、`evidence_kind="mechanism_witness"`。
2. `analysis_session.cpp:271` 写 `evidence.public_mechanisms`；`unit_verdict_projection.cpp:377`
   使用同一来源。
3. `unit_supplementary_explanations.cpp:3402–3413` 消费该族 → `public_cause()`（2452–2549）
   → `investigated_causes()`（3393）→ `merge_frame_explanations()`（2196）
   → `perfsage_merge_conclusions`（`decision_projection.cpp:61`，按 mechanism 身份合一，
   `source` 取首个输入，详情/`trace_markers`/`code_provenance` 合并）。
4. 同一 finding 的补充候选：`candidates()`（521）→ `art_jit_candidates()` → `mechanism_causes()`
   （2378，先 impact 降序、family 去重、最多 2 条）→ 同一 `merge_frame_explanations`。
5. `unit_business.cpp:225-284` 合并三路补充来源、按 `ceil(帧长 10%)` 准入（:249–276），
   写 `finding.native_frame_explanations`（:278）；`analysis_unit.cpp:570/690` 调用该投影，
   该结果即持久化单元输出，只读恢复不再重算；`unit_optimization_advisor.cpp:241` 读取
   `{hypotheses, native_frame_explanations}`。
6. 同一工作不重复输出：两入口在 `perfsage_merge_conclusions` 按 `jit_compile` 身份合一，
   影响不求和（重复切片按区间并集），`public_cause()` 把 witness 归一为与候选同样的
   4 字段 marker，因此 `trace_markers` 也不重复（用例 1/12 实测 markers=1/2）。

## 实际改动（patch 前后 SHA，正式合入归 A01）

| 仓库路径 | 类别 | 前像 SHA256 | 后像 SHA256 |
| --- | --- | --- | --- |
| `native/art_jit_marker.h` | 新文件（47 行） | —（不存在） | `0ae28314020945fa2d7d60359e8036ece35f8a96d5c49b41a372da14e38483b8` |
| `native/public_mechanisms.cpp` | 委托改动 | `a7c9713a58c534107f45d06e78087475ed65c12edfd671f247f18da13525c290` | `65b223d0e27af21bebc87c7e0340d3c5561aa28b5e5b30a5d207ae55b6be2048` |
| `native/unit_supplementary_explanations.cpp` | 定点修改 | `75e44446cf300013567fcb74c74ab4cafde804b1693477cf50f06603981425fe` | `f7effbc8173ad350b006e7bf01c3decf1ddf16be8220e63cce03b59b02012deb` |

- 三个 patch 在 `patches/`，`patch-manifest.json` 记录前后像 SHA 与
  `git apply --check --whitespace=nowarn` 结果（三条 exit 0）。
- `verify_patches.py` 在 `work/apply-check/` 临时仓库实际套用，套用后三个文件与 `staged/` 镜像
  SHA256 完全一致（`evidence/patch-apply.json`），因此 A01 按 patch 合入即等于被验收的源码。
- 仓库工作树未被本包修改（`git apply `只作用于临时目录）。

## 本地原生验收（真实编译与执行，非元数据检查）

命令与完整记录：`prepare_staged.py` → `build_native_tu.py` → `check_native.py` →
`measure_local_cost.py` → `make_patches.py` → `verify_patches.py`。
编译器 `.toolchain/LLVM/bin/clang++.exe`（clang 22.1.7），
`-std=c++17 -O3 -Wall -Wextra -Werror`；preimage 与 patched 各自由冻结副本编译、链接、执行。
实际执行到的产品代码：`perfsage_public_mechanisms`（含 `_needs_states` / `_role` / `_baseline`）、
`perfsage::unit::supplementary_frame_explanations` 及其内部 `candidates` / `art_jit_candidates` /
`mechanism_causes` / `investigated_causes` / `function_work_causes` / `public_cause` /
`merge_frame_explanations`、`perfsage_merge_conclusions`、`perfsage_conclusion_identity`、
`perfsage_conclusion_placeholder`、`perfsage_prioritize_impacts`、真实的
`perfsage_analyze_supplementary_work`（`function_work_causes` 每次都会调用）、
以及真实的 `fact_store`/`unit_json`（`Value::json`、`valid_utf8`、`parse_json`、`sha256_bytes`，
后者用于校验编译期登记的 public-mechanism 注册表）。
仅链接、本用例未到达的产品 TU/导出：`scenario_investigation.cpp`（`scenario_causes` 在无
`scenario_evidence.records` 时提前返回）、`frequency_queries.cpp`、`function_load.cpp`
（稀疏阻塞分支在无 `top_blocker` 时提前退出，且 `classify_lock` 对非锁 id 提前返回，
故 `perfsage_lock_markers`/`perfsage_select_sparse_blocker_work` 未执行）。
只为“本用例不会到达”的产品符号提供了测试替身（`exclusive_frame_work`、
`application_frame_identity`、`perfsage_trace_thread_register`、`perfsage_state_source_update`），
替身被调用即 abort，用来反证用例不依赖它们。

覆盖与结果（`evidence/native-checks.json`，19 项，patched 全通过，preimage 反向预期亦符合）：

- 真实完整名称（`JIT compiling void com.demo.App.draw() (kind=optimized) from /data/app/…/base.apk`）：
  两入口都在 → **1 条** `jit_compile`，影响 28 ms，`code_provenance.commit=ed6c006b…`，
  `trace_markers` 不重复；无 public 证据的同一帧 → patched 1 条、preimage 0 条。
- 含空格方法与 dex（`draw(int, java.lang.String)`、`/data/app/My App/base.apk`）：
  helper 解析出三段；patched 1 条 18 ms、preimage 0 条。
- 缺 kind / 缺 from：两版都 0 条。
- 裸 `art::jit::JitCompiler::CompileMethod`、`JitCompiler`：preimage 各 1 条 **50 ms 墙钟**，
  patched 0 条（误收撤销；原始点位仍在 `result.functions` 原始证据中，未删除）。
- 只墙钟长（50 ms 墙钟 / 2 ms Running）：两版 0 条；5 ms Running 版本 patched 1 条 **5 ms**。
- 异线程时间重叠（JIT 在 tid 200，帧 tid 100）：两版 0 条（`pass`）。
- 缺结束（`complete=false`）：两版 0 条。
- 重复两入口 / 重复切片：1 条结论，影响 28 ms（并集，不翻倍）。
- 10% 帧门槛：8 ms Running / 200 ms 帧（门槛 20 ms）→ 两版 0 条。
- 首根因/排序/计数：`image_decode`(55 ms, rank2) 在前、`jit_compile` 在后，两版一致。
- 取消：`ControlView.cancelled=1` 时 `runtime_error: analysis cancelled`，两版一致。
- 预算：容量不足返回 `status=3`、`written`>容量、缓冲 4 个槽位全部未被写入，两版一致。

真实局部数字（`evidence/local-cost.json`，7 次运行）：

| 指标 | preimage | patched |
| --- | --- | --- |
| producer 时间中位（15 finding 一批） | 11.51 ms | 14.53 ms |
| producer 分配次数（7 次完全一致） | 26 538 | 33 398（+6 860） |
| producer 分配字节（7 次完全一致） | 2.16 MB | 2.64 MB |
| TU 编译中位（`unit_supplementary_explanations`） | 55.0 s | 46.1 s（同变体 44.9–56.3 s 波动） |

同一机器 `build-receipt.json` 的单次编译值分别为 7.2–74.9 s 与 10.9–61.5 s、整链接
155–210 s 与 171–191 s，波动足以吞掉编译差异，故编译耗时不算成本结论。

墙钟受共享机器干扰，只作参考；确定可比的结论是分配次数/字节的增量，来自“同一帧多一条
经既有合并点的候选”，不新增 Store 查询、不重解析 Trace、不改变结论条数与影响值。

## 状态清单（passed / failed / skipped / prepared_not_run）

- passed：三个 patch `git apply --check`；临时仓库实套后字节一致；4 个被改/前像 TU `-c` 通过；
  两个二进制链接并执行；19 项行为检查（含反向预期）；取消、预算、10% 门槛、首根因、
  异线程、缺结束等既有合同保持；`marker`/`observed` 两版逐字段一致（严格分支未变）。
- failed：无最终失败。过程性环境问题如实保留：首次链接缺 `Value::json`/`valid_utf8`
  （补真实 `fact_store.cpp`）、缺两个 trace 注册符号（改测试替身）、
  `subprocess` 默认 GBK 解码中文 stdout 报错（改 UTF-8 `encoding`）；
  一次 patched TU 编译出现 119 s（同变体后续 29–47 s），按机器负载噪声记录，不覆盖前次。
- skipped：`pytest` 原生套件（`tests/test_public_art_execution.py` 等）——需产品库/DLL，
  任务书禁止，未运行、未用旧 DLL 代替。
- prepared_not_run：产品整库构建、默认库替换、部署、重启服务、打开报告、真实 Trace 回放、
  真实设备收益验证、跨线程 JIT 归因（未准入）。

## 未完成项与移交

1. 正式合入、公共头命名核准、`native/art_jit_marker.h` 源代次绑定刷新归 A01；
   本包不写公共文件、不改台账。
2. 与 GC 包（`R12-ART-GC`：`native/unit_art_gc_observations.*`）无文件重叠；
   本包不改 `analysis_evidence.cpp`/`mechanism_investigation.cpp`/`unit_verdict_projection.cpp`。
3. 独立验收者可用 `build/out/*.jsonl` 与 `evidence/native-checks.json` 直接复核；
   若期望变更，请重跑第 7 节命令并对比 SHA，不要以本文件文字代替实测。
4. 真实业务效果仍由用户验证；本包不声明收益、不声明 R12/R13 完成。

停止声明：本包写完 `delivery.json` 与 `writer-status.json` 后停写，不自行开展下一任务。
