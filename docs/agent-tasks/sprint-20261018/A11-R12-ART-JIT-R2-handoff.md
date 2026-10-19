# A11 启研 R2 交付记录：R12-ART-JIT-R2

任务书：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-ART-JIT-R2.md`
（本文件与 rev2 目录是本轮唯一写入）。原任务书
`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-ART-JIT.md` 的准入范围不变：
只有 RP28.P06，只服务丢帧与启动。

本条是既有 JIT 任务的定点返修，不是新研究：关闭独审
`G02-ART-JIT-REVIEW` 的 IR01（必修）、IR02（必修记录）、IR03（最小公共接线）。
独审者结论仍是 `revise` 之后的复验对象；本文件不声明独立验收通过，不改根台账。

## 固定输入（开工与封版各核一次，全部匹配）

| 输入 | SHA256 |
| --- | --- |
| 作者 rev1 `outputs/external-cooperation/R12-ART-JIT/delivery.json` | `0b633e059689e6e36c410007c358b172ca8c0996edd38e4cd424cc2fbeb99f1c` |
| 作者 rev1 `docs/agent-tasks/sprint-20261018/A11-R12-ART-JIT-handoff.md` | `59f8212219e605b9d1a56329814eab6f0cb23d02d9894cdd112c83fdd20d4feb` |
| 独审 `outputs/external-cooperation/G02-ART-JIT-REVIEW/delivery.json` | `57c28c2c38e6551a55caa6667724bfd22b2f1f847af2e88c4bd7fc3020a1fb52` |
| 独审 `docs/agent-tasks/sprint-20261018/A16-ART-JIT-review-handoff.md` | `e64778642dde30825e0c472efa1b2b66aa1e053999680a3ce3b86cd33fd07107` |
| `docs/agent-tasks/implementation-v2/research-reviews/RG7.json` | `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727` |
| `docs/agent-tasks/implementation-v2/research-deliveries/RP28.json` | `a8124dc997d8f9e8d11fbd48a14b1d1002855c8a35c7c60f8eb01157964ff585` |
| `native/public_mechanisms.cpp`（rev2 不变） | `a7c9713a58c534107f45d06e78087475ed65c12edfd671f247f18da13525c290` |
| `native/unit_supplementary_explanations.cpp`（产品前像） | `75e44446cf300013567fcb74c74ab4cafde804b1693477cf50f06603981425fe` |
| `pyproject.toml` | `efe850f35318d26fa734603ddc811f34f58cdace9b4f5814b6b10b126ab5d0e7` |
| `docs/agent-tasks/sprint-20261018/ledger.json`（只读） | 封版时按实际读取值记入 delivery |

开工 `git status` 已检查：他人未提交修改与 RS2 全部保持；本轮只读产品/公共文件，
未写任何公共源码、候选、台账或他人产物。rev2 的
`native/unit_supplementary_explanations.cpp` 由 **rev1 后像** `f7effbc8…` 经 3 处定向替换
派生（`stage-receipt.json` 记录每条锚点与结构性检查），因此 R2 改动面等于
显式证据收口本身，不含其他重排。

## IR01 必修：缺失证据不再成为 JIT 证明（已修）

**缺陷**：`slices()` 把缺失的 `complete`/`marker_complete` 默认成 `true`（原 173–174），
`thread_id` 缺失时跳过线程比较（180–181）并用 finding 线程补齐（196）；rev1 的
`art_jit_candidates()` 直接消费该推断。独审两个真实反例（删除
`result.functions[0].thread_id`；同时删除 `complete`/`marker_complete`）在 rev1 上
仍产出 15 ms JIT。

**修复（窄接点）**：

- `struct Slice` 新增 `thread_explicit`、`complete_explicit`、`sync_explicit`（默认
  `false`，默认值不是证据）。
- `slices()` 按载荷真实类型填写：`thread_id` 必须为显式 int64 且等于被分析线程；
  `complete`/`marker_complete` 必须都是显式 `bool true`；`async_marker` 必须显式
  `bool false`。**其余规则的旧默认值与缺失 tid 的旧过滤一行未改**
  （`old_slice_defaults_kept`、`old_absent_tid_filter_kept` 均为 true）。
- `art_jit_candidates()` 只在三个证据位齐全时才可能成候选；缺失/非法取证只保留
  原始 `result.functions` 证据，不输出该 JIT 原因（`input_preserved` 全为 true）。
- 不新增跨线程推断、不改解析器/根因词表、不改冻结预期；正例仍输出。

**实测（三变体、同一 harness）**：

| 用例 | rev1 | rev2 | 期望 |
| --- | --- | --- | --- |
| 独审 `missing_tid` | `[15000000]` | `[]` | 缺失同线程身份不支持 |
| 独审 `missing_complete` | `[15000000]` | `[]` | 缺失完整/marker 不支持 |
| 同类 `missing_async` | `[15000000]` | `[]` | 缺失同步标记不支持 |
| 同类 `non_bool_complete`（`complete=1`） | `[15000000]` | `[]` | 非法类型不支持 |
| `string_tid` | `[]` | `[]` | 既有拒绝保持 |
| `strict_only_tid` / `strict_only_complete` | `[15000000]` | `[15000000]` | 严格分支正例仍输出 |

15 条作者用例在 rev1 与 rev2 之间 `causes` 逐字节一致（`author_cases_unchanged`），
`marker_abi` 的 11 个名字判定与 `jit_role` 也三方一致，说明修复只落在未携带显式证据的边界。

## IR02 必修：成本记录纠正（已在本文纠正）

旧 rev1 handoff 写 “分配字节 2.16 MB → 2.64 MB（+0.48 MB）”，与封版 JSONL、独审
`independent-cost.json` 不符。**正确记录**（同 15-findings 语料，读数为封版 JSONL 与
rev2 复跑同时复核）：

| 指标 | preimage | patched(rev1) | 增量 |
| --- | --- | --- | --- |
| 分配次数 | 26 538 | 33 398 | **+6 860** |
| 累计请求字节 | 1 673 726 | 2 318 823 | **+645 097** |

- 成本来源：同一帧多一条候选 → 额外的 `Slice` 拷贝、`Running`/`Span` 向量、
  `Candidate` 结构与 `trace_markers`/`contribution_intervals` 投影，再经既有
  `merge_frame_explanations`/`perfsage_merge_conclusions` 合一；因此分配次数上升，
  但结论仍是 1 条、影响不翻倍、无新增 Store 查询、无 Trace 重解析。
- **累计请求字节不是峰值/RSS，也不是最终原因数**；本轮未测 RSS。
- rev2 复跑：分配次数仍 `33 398`（未变），累计字节 `2 319 239`（比 rev1 **+416 B**，
  即 52 次 Slice 拷贝 × 8 B 对齐）；review 语料 `2 170 884 → 2 171 140`（+256 B = 32 × 8 B）。
- `producer_ns` 中位（7 次）：preimage 10.94 ms / rev1 11.52 ms / rev2 12.94 ms；
  共享机器上的微小样本，**不作吞吐结论**。
- 容量拒绝前双方 7 次分配在 preimage/rev1/rev2 三方一致：既有行为，**未扩大预算框架**，
  也没有把容量拒绝当作 host memory prepayment。

## IR03 最小公共接线：安装态头文件注册（已交 patch）

`build_native.py::_source_snapshot()` 的 `native.glob('*.h')` 只影响源代次摘要；
正式安装清单是 `pyproject.toml:56` 的 `share/perfsage/native` 显式表。rev2 交精确 patch：

```
-"native/ffrt_markers.h", "native/hitrace_name.h"
+"native/ffrt_markers.h", "native/art_jit_marker.h", "native/hitrace_name.h"
```

验证（`build-receipt.json` → `packaging`）：只改 1 行、行数不变、144 条目、顺序保持
（`order_preserved`）、`added == ["native/art_jit_marker.h"]`、`removed == []`；
邻位为 `native/ffrt_markers.h` / `native/hitrace_name.h`。未新增 `.cpp`/ABI/端点/注册。
安装态 wheel 与安装后头文件存在性属 A01 合入后验证，本轮记 `prepared_not_run`。
注意：工作树 `pyproject.toml` 为 LF，`git apply` 在 `core.autocrlf=true` 下会把补丁行物化为
CRLF；提交 blob 相同（`evidence/patch-apply.json` 的 `line_ending_only` 记录）。

## 实际改动（精确 patch 与前后 SHA，A01 唯一合入）

| 仓库路径 | 类别 | 前像 SHA256 | 后像 SHA256 | 与 rev1 关系 |
| --- | --- | --- | --- | --- |
| `native/art_jit_marker.h` | 新文件 | — | `0ae28314020945fa2d7d60359e8036ece35f8a96d5c49b41a372da14e38483b8` | patch 与 rev1 字节相同 |
| `native/public_mechanisms.cpp` | 委托 | `a7c9713a58c534107f45d06e78087475ed65c12edfd671f247f18da13525c290` | `65b223d0e27af21bebc87c7e0340d3c5561aa28b5e5b30a5d207ae55b6be2048` | patch 与 rev1 字节相同 |
| `native/unit_supplementary_explanations.cpp` | IR01 | `75e44446cf300013567fcb74c74ab4cafde804b1693477cf50f06603981425fe` | `22587b67bc6b2d17f98556dc3f40a61181365a178fece196a64f5fa33a684e1a` | 取代 rev1 `f7effbc8…` |
| `pyproject.toml` | IR03 | `efe850f35318d26fa734603ddc811f34f58cdace9b4f5814b6b10b126ab5d0e7` | `0e0d86512295dacedf14b9ff8a30f45ab139020d5e4f5eaf55aaa9f595594519` | rev1 未包含 |

- `patches/` 四条规定 patch（`native__art_jit_marker.h.patch` `102d9b79…`、
  `native__public_mechanisms.cpp.patch` `e8022f0f…`、
  `native__unit_supplementary_explanations.cpp.patch` `8aa5e62b…`、
  `pyproject.toml.patch` `04e088b8…`）全部 `git apply --check` 通过（exit 0）。
- 另交 `patches/r2-delta__unit_supplementary_explanations.cpp.patch`
  （`78b2c07d…`，61 行，rev1 后像 → rev2 后像），供独审只看增量。
- `verify_patches_r2.py` 在临时仓库实套：3 个 native 文件字节一致，`pyproject.toml`
  内容一致（仅行尾物化差异），delta 套用后与 rev2 后像一致；仓库工作树未被修改。

## 本地原生验收（真实 O3/Werror 编译与执行）

- 编译器 `.toolchain/LLVM/bin/clang++.exe`（clang 22.1.7），
  `-std=c++17 -O3 -Wall -Wextra -Werror`；三变体（preimage / rev1 / rev2）
  同一 harness、同一冻结输入；作者 main 重命名复用，独审反例与 187 名矩阵为新增代码。
- 6 个被改/前像 TU 各自 `-c` 通过；链接 preimage 150 s / rev1 109 s / rev2 119 s
  （共享机器，单次值不作结论）。
- 每次运行 45 行，5 次重复输出一致（`local_cost`、`review_cohort_cost` 除外）。
- `check_native_r2.py`：**30 项检查，rev2 失败 0**。覆盖并保持：
  17 项独审预期（Running 并集/重复切片、半开区间两端、异线程、缺 Running、
  marker 不完整、显式 async、3 ms 与 10% 精确门槛、严格分支 2.5 ms、
  两入口一条结论、startup、两个 IR01 反例）；
  取消仍 `analysis cancelled`；容量不足仍 `status=3`、缓冲不部分写、拒绝前 7 次分配；
  首因载体（`count=7`、`KEEP_PRIMARY`）与 `rank` 保留；作者 15 例与 rev1 逐字节一致。
- **187 名边界矩阵**（独审原集：6×6×5 组合 + 7 个畸形/裸名）：helper 差异 0、
  `needs_states` 差异 0；另有 4 个额外裸名单独报告（合计 191）。
- 未改冻结预期；首根因/顺序/计数与半开区间语义保持。

## 状态清单（passed / failed / skipped / prepared_not_run）

- passed：固定输入（含封版 rev1/独审两份 delivery 与 handoff）开工与封版两次核对；
  三变体编译/链接/执行；30 项检查 0 失败；两个 IR01 反例 `[15000000] → []` 且两项同类
  负例同时收口；严格分支正例仍 `[15000000]`；作者用例 rev1↔rev2 一致；187 名矩阵零差异；
  取消/容量/首因/半开区间保持；四条 patch 应用校验 + 临时仓库实套一致；R2 delta 可重放；
  `pyproject.toml` 仅一行安装清单变化且顺序保持。
- failed：无最终失败。过程性环境问题如实保留：R2 harness 曾对生产者返回的 Object 误用
  `Value::items()`（`bad_variant_access` 中止），改为按对象条目计数后复跑；
  `build_native_r2.py` 曾编译到陈旧的冻结 harness 副本，改为编译前从 `staged/` 刷新；
  Python 3.9 无 `tomllib`，安装清单数组改用 `json.loads` 解析并如实标注未做整文件 TOML 解析；
  独审 187 名集合保持原样，额外 4 个裸名单独列出。
- skipped：`pytest` 原生套件（`tests/test_public_art_execution.py` 等需产品库 DLL，任务书禁止）；
  真实设备 Trace 回放（无授权）。
- prepared_not_run：产品整库构建、新库集成、候选3 源绑定刷新、安装 wheel 与安装态头文件
  验证、完整 native-unit 发布/恢复/报告链、真实业务收益。
- 不做：跨线程 JIT 归因、TrimMaps 根因、其他平台编译器语义、Python 名字规则、在线 LLM、
  冻结期望变更、预算框架扩张。

## 可复用独审命令与同输入成本

```powershell
python outputs/external-cooperation/R12-ART-JIT/rev2/prepare_staged_r2.py
python outputs/external-cooperation/R12-ART-JIT/rev2/build_native_r2.py
python outputs/external-cooperation/R12-ART-JIT/rev2/check_native_r2.py
python outputs/external-cooperation/R12-ART-JIT/rev2/measure_local_cost_r2.py
python outputs/external-cooperation/R12-ART-JIT/rev2/make_patches_r2.py
python outputs/external-cooperation/R12-ART-JIT/rev2/verify_patches_r2.py
```

证据入口：`build/out/r12_art_jit_r2_{preimage,rev1,rev2}.jsonl`、
`evidence/native-checks.json`、`evidence/cost-record.json`、
`evidence/local-cost.json`、`evidence/patch-apply.json`、`build-receipt.json`。
同输入局部成本见上文 IR02 表与 `evidence/cost-record.json`（含 rev1/独审数字对照）。

## 移交与停止

1. A01 唯一合入四条 patch；合入后刷新源代次绑定并验证安装态头文件存在
   （`share/perfsage/native/art_jit_marker.h`）。
2. 原独审者按本文件与 rev2 证据复验 IR01/IR02/IR03；本文件文字不替代实测。
3. 与 GC 包（`native/unit_art_gc_observations.*`）无文件重叠；本轮未改
   `analysis_evidence.cpp`/`mechanism_investigation.cpp`/`unit_verdict_projection.cpp`。
4. 本包写完 `rev2/delivery.json` 与 `rev2/writer-status.json` 后停写，不自行开展下一任务。

停止声明：`writer-status.json` 绑定最终 `delivery.json` 与本文 SHA，状态 `stopped`。
