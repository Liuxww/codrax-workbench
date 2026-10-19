# A06-O05-NORMAL-HISTORY-R3-zero-budget 交接：零剩余额度窄修正（增量补充）

依据 A00 裁决 `docs/agent-tasks/implementation-v2/deepseek-dispatch/O05-NORMAL-HISTORY-R3-zero-budget-decision.md`
（SHA `24eb3193…3a867a`）。R3 已按该裁决密封（delivery `0c1e7bac…`、handoff `d9ba2eef…`），
裁决要求“已密封则先保留该包，用新的增量目录和独占交接补充，不覆盖旧封版”，故本目录只含该窄修正。
本文件不是独立验收，也不是新开发任务；原 R1/R2/R3 证据与失败记录保持原样。

## 1. 固定输入

| 输入 | SHA256 | 实测 |
|---|---|---|
| `O05-NORMAL-HISTORY-R3/delivery.json` | `0c1e7bac0ce0a32a71cff4d233655e3ddd4a1511215950812e2e293721cfd98c` | 一致 |
| `A06-O05-NORMAL-HISTORY-R3-handoff.md` | `d9ba2eefae2fb686b7e21770b8828764cea687f4f942fadb788090b42404ffef` | 一致（裁决引用的读取 SHA 相同） |
| 零预算裁决 | `24eb3193964e822aebd10bcacd5a68929634989dec5b8d7b940251175c3a867a` | 一致 |
| 接线前像 | `analysis_unit.cpp 67d9a54e…`、`unit_population.cpp e6ca08ac…` | 未漂移 |

## 2. 改动（唯一）

`ReportShape::omitted` 由“返回空 Object”改为**返回无值**：`audit_document` 首行与两个入口的早返回
都改为 `Value()`。组合点本来就只在 `!audit.null()` 时插叶，因此**两个公共补丁一字未改**，
可直接复用 R3 的精确补丁（本目录 `patches/` 为其逐字节副本，前像/后像 SHA 均已复核）。

后果：
- 零额度与一字节额度**不再分配任何字节**（实测 peak 0；R3 为 208 B）；
- `opportunity_validation` 叶不被插入，读取端按 `not_recorded`；
- 不构造“未记录”对象、不输出数字、不输出负数、不增加最低额度、不借用其他配额。

其余判定、正常性、多归属、可比性、提交原子性、报表形状选择沿用 R3 未改。

## 3. 三个合同边界与两条入口扫掠（真实调用）

`staged/tests/zero_budget_boundaries.cpp`：本目录自建 test-only `operator new` 观察器
（记录新增同时存活请求，不是 USS/RSS），对单元与全局两个入口各扫 0/1/1024/4096/8192/16384/65536：

| 边界 | 余量 | 结果 |
|---|---|---|
| 零 | 0 B | 无审计值、peak 0、own 0、文档逐字节不变、不插叶 |
| 一字节 | 1 B | 无审计值、peak 0、文档不变、不插叶 |
| 刚好容纳 | 4096 → `compact`；65536 → `full` | 有值、peak ≤ allowance、叶插入并本地序列化往返 |

结果：**全部 PASS**（含 `shape_selection_is_monotonic`、`absent_leaf_is_not_recorded`、
`absent_leaf_not_inserted`、`present_leaf_roundtrips`）。实测峰值：unit 2648/3528/4936/35288，
global 2648/3072/4480/34832，均 ≤ 对应允许值。

## 4. 冻结探针的两处消费假设冲突（按裁决保留失败）

(b) 下两个冻结探针在打印收据前终止（`-1073740791`，stdout 0 字节），原因是它们对缺失叶调用
`Value::at(…)`（对非 Object 抛 `bad_variant_access`）：

1. `legacy/extended_probe.cpp::fresh_annotations_budget_atomic`（1 字节额度仍取 `capacity_limited`）；
2. `allocations_v3.cpp` 的 `both_envelopes_exhausted`（取 `report_reserved_bytes`）。

按裁决**保留原文、不修复、不改冻结基线**。为回收其余用例，`staged/tests/frozen_rehost_after_abort.cpp`
直接调用冻结的 `basics()`、`incomplete_checks()`、`ordering()`，并按原文重放三个 budget/history 用例
（排除会解引用缺失叶的那一个）：**18 通过 / 2 失败**，两个失败就是既有语义纠正
（`normal_counterexample_separate_claim`、`overlapping_control_scope_order_stable`：`refuted`→`needs_evidence`），
与 R3 密封记录一致。R3（空 Object）下的完整 27 项 21/6 仍以 R3 收据为准，本增量不重写。

## 5. 其它实测（同模块、同一构建）

| 套件 | 结果 |
|---|---|
| R3 作者套件（本目录 staged 副本） | **通过**（含报表形状、拒绝原子性、四类前置、多归属、别名、维度、候选不变） |
| `replay_patch_cases`（叶语义：只在有值时插入） | **5/5 通过** |
| `memory_probe`（16 KiB 余量） | 通过，`within_derived_allowance=true` |
| `refined_controls`（4 项更忠实对照） | **4/4 通过** |
| `additional_v2`（12 项） | 10 通过 / 2 失败（两项仍是 R2 投影片段级用例，R3 已用叶重放替代，见 R3 收据） |
| `allocations_v3 cancel` | 600 个注入位置 **600 观察到取消、0 部分写入**，passed |
| `allocations_v3 fault` | 注入 **858** 次 `bad_alloc`，**858 捕获、atomic=true、文档改动 0** |
| 补丁严格往返 | **6/6** |
| 两个 patched 单元 `-fsyntax-only -Werror` | 通过（补丁与 R3 逐字节相同） |

## 6. 状态分类

- **passed**：模块 `-O3 -Werror` 编译；三边界与两入口扫掠；R3 作者套件；叶重放 5/5；memory；refined 4/4；
  cancel 600/600；fault 858/858 原子；补丁往返 6/6；两个 patched 单元语法。
- **failed（保留，不用后次成功覆盖）**：
  1. `legacy/extended_probe.cpp` 与 `allocations_v3 budgets` 在 (b) 下于打印前终止（消费方对缺失叶的
     `at()` 假设），已记录退出码与 0 字节 stdout；
  2. 冻结用例中 2 项语义纠正仍为失败（R02/R04 收紧，与 R3 一致）；
  3. `additional_v2` 的 2 项补丁级用例仍失败（其片段是 R2 的投影，R3 已撤回）。
- **格式提示（不改旧封版）**：R2/R3 的 `delivery.json` 由 PowerShell 5.1 `Set-Content -Encoding utf8`
  写入，带 UTF-8 BOM；按字节 `json.loads` 的消费方需用 `utf-8-sig`（`Get-FileHash` 与
  `ConvertFrom-Json` 不受影响）。本增量所有 JSON 均无 BOM。
- **prepared_not_run**：产品整库构建/真实 CABI/生产保存读回/报告/恢复（N02）；真实 Trace、规模、收益、
  USS（N03）；多线程中途取消（N03）；H02/M03 逐候选 join 与 global 正常人口（N04）。
- **不可达（如实）**：`refuted`/`supported_pattern` 仍缺逐观测负载/冷热/版本证据（N01），只有
  `unknown/needs_evidence`。这是能力限制，不是“检查已完成”。

## 7. 复现

```
# 模块严格编译（产品同款）
clang++ -std=c++17 -O3 -Wall -Wextra -Werror -I native -I <inc>/staged/native \
        -c <inc>/staged/native/unit_opportunity_validation.cpp
# 三边界与两入口扫掠
clang++ ... <inc>/staged/tests/zero_budget_boundaries.cpp <objs> -o boundaries.exe && boundaries.exe
# 冻结用例重承载（排除会解引用缺失叶的那一个）
clang++ ... <inc>/staged/tests/frozen_rehost_after_abort.cpp <objs> -o rehost.exe && rehost.exe
# 其余：R3 作者套件、replay_patch_cases、memory/refined/additional_v2、alloc cancel|fault、verify_patches.py
```
一键脚本见 `build_and_run.cmd`。全部在本目录内构建，不建整库、不加载 DLL、不改产品源码。

## 8. 交付与停写

`delivery.json` 列本增量全部输出与新 handoff（完整仓库相对路径 → 小写 SHA256）；
`repair-results.json` 记录本次裁决项的改动、真实调用、三边界、冲突与剩余项。
密封 `writer-status.json` 后停写，不覆盖 R1/R2/R3 封版，不修改产品/台账/冻结基线。
