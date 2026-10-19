# A10-R12-IMAGE-IDENTITY-R2 handoff：IMG-R1..R4 返修

状态：**作者侧返修 + 冻结副本最小原生验证完成，已停写，等待独立复验与领航统一原生验收。**
本件是 `R12-IMAGE-IDENTITY` 返修的唯一独占 handoff；不改旧 sealed、不改审查包、
不改正式源码/公共头/台账/冻结基线，不构建产品整库，不加载旧/默认 DLL。

固定输入：
- 原交付 `outputs/external-cooperation/R12-IMAGE-IDENTITY/delivery.json`
  `37a05c80…970dc9`（56 文件仍逐字节匹配，`check_metadata.py` 已核）
- 独立审查 `outputs/external-cooperation/G02-IMAGE-IDENTITY-REVIEW/delivery.json`
  `153024d9…07d068`，以及其绑定的 `review.md`、`review.json`、`independent-checks.json`

## 0. 逐项返修一览

| 编号 | 原问题 | 本件处理 | 关键证据 |
| --- | --- | --- | --- |
| IMG-R1 | 完整链被过早标为 bound；measured 直接父算了不用 | `Status::partial` + `StageEdges`；四条边逐条核直接父/同线程/完整 B/E/半开包含；`bound` 需四条边全成立；measured 必须是 JNI 直接子 | `outer_outside`、`outer_conflicting_duplicate`、`measured_not_direct_child`、`r2_outer_missing` 全部 `partial`；`complete` 仍 `bound` |
| IMG-R2 | 同引用冲突投影未参与歧义；只取首条；跨源/错线程未隔离 | 同一父 id 的全部投影（≤16）按绑定相关字段整组比较，冲突即 `ambiguous`；外层同组比较；错线程行隔离；异源组件整棵隔离；结果与投影顺序无关 | `identity_incomplete_duplicate` 与 `r2_parent_conflict_prepended` 同判；`r2_parent_position_conflict`？→ambiguous；`r2_other_thread_same_id`→bound+隔离1；`r2_cross_source_parent_isolated`→unbound+隔离1组件 |
| IMG-R3 | 13 次分配、4096 行扫成 8192、成本声明不实、host 预算未接线 | 单次遍历；加载期静态键表 + 共享 regex 门预热 → `bind` 0 分配/0B/0驻留；名称长度上限前置；`annotate` 真实成本单列；HOST grant 接口以提案交 A00/A01（未应用，默认拒绝已验证） | `rows_scanned=4096`（4096 行）、4097（溢出如实记）；`cold_first_bind=0`；`annotate` 81 次/6824B/5696B 驻留；提案编译通过且未准入时 37 用例仍 exit 0、摘要 0 个 |
| IMG-R4 | prepared 夹具多注入一条链、JNI 起止不符、顶层未闭合 | wrapper 只围绕**既有默认** JNI 打开外层+`ID#` 并补两条 `E`；合同绑定不变；AST 再发射检查平衡与精确绑定；取消只作 envelope 级且注明不作原生证据 | `check_image_identity_fixture.py` 24 项全过，`exact_expected_binding_present=true`，复用帧 1.01→1.08 / 1.09→1.17 一致 |

审查者的 66 项断言（59 过 / 7 失败）现全部通过；`check_r2.py` 逐条重跑。

## 1. 实际函数、字段与单位

模块 `native/unit_image_decode_identity.{h,cpp}`：

| 函数 | 输入 | 输出 |
| --- | --- | --- |
| `parse_marker(string_view)` | 已归一化 marker 名（借用） | `ParseResult{prefix,complete,error,Marker}`；名称 >2048 B 在解析前拒绝 |
| `bind(finding, tid, decode_call, measured_call, control)` | 既有紧凑 finding、线程、被绑定的 JNI 行、既有实测输出行、`ControlView` | `Evidence{status,gap,tid,marker,edges,stage_chain,measured_direct_child,outer_stage_bound,effective_*,隔离/扫描计数}` |
| `annotate(evidence, change, refs, live_evidence, key)` | 上述 evidence 与消费者输出 | 追加有界摘要 + 1 个 EvidenceRef；`absent` 不写 |
| `status_name` / `stage_chain_name` | 枚举/边 | 稳定 token |

- 时间单位：ns，半开 `[start_ns,end_ns)`。
- 尺寸：像素（正 int32）。
- `observed_desired_*`：`ID#` 打开时的 pre-density desired；未打印 dw/dh 时等于 encoded。
- 三轴：`field_complete` / `source_complete` / `effective_input_identity_known`（恒 false + 缺口码）。
- 位置引用：`thread_id`、`start_ns`、`end_ns`、`source_lines[begin,end]`（原始范围回指，不落 src 原文）。
- 版本：`java-image-decoder-identity/1`；既有 L2 输入合同、native ABI、缓存版本、首根因/顺序/计数/预算不变。

## 2. 生产 → 消费 → 保存

```
advisor::advise → OptimizationEvidence::resolve(_checked)   （未改）
  → prepare_resource_change → prepare_image_change          （未改签名/优先级）
  → bind_decode                                             （补丁：调用 bind）
  → decoder_target / decoder_reuse                          （补丁：调用 annotate）
  → proposal()["code_changes"] / ["solution_evidence_refs"] （未改，既有落盘）
```

消费者补丁 7 个 hunk（前像 `6e5efc4c…3d88a0`，后像见 `stage-receipt.json`）。保存形态：
`code_changes[0].decode_identity(_first/_second)` + `solution_evidence_refs[]`
（`kind=java_image_decoder_identity_marker`），新增 `stage_chain`/`stage_edges` 与
`budget` 计数；不落原始 src、不进 `solution_evidence_digest`，`proposal_id` 不变。

## 3. 异常、边界与反例

- 取消：`ControlView::cancelled`，入口 + 每行 `poll`，抛既有
  `runtime_error("resource solution cancelled")`。
- `absent`：什么都不写（旧 evidence 逐字节不变）。
- `partial/ambiguous/malformed/truncated/unbound/indirect`：只追加缺口摘要，
  **不改变** `ready/reason`，不晋升、不降级。
- 错线程/异源：隔离并在 `budget` 里计数，不参与歧义、不跨源拼接。
- 投影冲突：整组比较（name/parent/complete/coverage/async/窗口/source_lines），
  前置或后置结果相同。
- 重入：内层 JNI 的直接父是内层 `ID#`，取内层；外层只计 `nesting_depth`。
- Drawable/动画分支：既有 API 门拒绝，本模块不被调用。
- 缺 dw/dh：只说明当时 desired==encoded，不推断 setter；摘要无 `setter_*` 字段。
- URI 可见前缀相同：两个不同输入得到同一可见文本且 `source_complete=false`。

## 4. 预算、取消与成本（实测）

| 项 | 结果 |
| --- | --- |
| 扫描 | 单次遍历；4096 行 → `rows_scanned=4096`；4097 行 → 如实 4097 + `truncated` |
| 内部上限 | rows 4096 / 关系记录 16 / 嵌套 32 / 名称 2048 B / finding 嵌套 8 |
| `bind` 分配 | 冷启动、热路径、冲突路径均 **0 次 / 0 B / 0 B 驻留** |
| `annotate` | 81 次分配 / 6824 B 累计 / **5696 B 驻留**；缺口摘要 4256 B；释放后 0 |
| 加载期一次性 | main 之前 104 次分配（静态键表 + 共享 non-stack regex 预热 + 测试全局） |
| `sizeof(Evidence/Marker/Value)` | 232 / 112 / 40 B |

**不声称**：5696 B 等于机制总成本、单行 ≤192 B、已获预算授权；序列化/归并副本、
分配器元数据、页提交、USS、目标 Android ABI 均未测。

host 预算：`proposals/host-budget-interface.md`（准入点、prepaid 扣减、`!admitted`
不写、释放、不得调高上限、与 R12-WAIT 提案合并）+ `host_budget_contract.h` +
4 份精确 diff。`check_proposal.py` 在私有副本重放并编译通过；未准入时 37 个用例仍
`exit 0` 且 identity 摘要 0 个。**未应用、未改公共头、未获授权。**

## 5. 验证记录（passed / failed / skipped / prepared_not_run）

真实命令与逐步退出码：`run-checks-receipt.json`（7 步全 0）、`build-receipt.json`、
`evidence/{native-checks,fixture-sanity,metadata-checks,proposal-check}.json`。

**passed（实际执行）**

1. 冻结副本最小 TU：old（前像消费者）、new（后像 + 新模块）、new `cold` 三个可执行
   文件均 `exit 0`；`-std=c++17 -O3 -Wall -Wextra -Werror`。
2. `check_r2.py`：37 个用例 / **422 项全过**。含审查者 66 项断言（原 7 项失败已修）、
   24 个共享用例的新旧 `ready/reason/change(-identity)/refs(-identity)` 完全相同、
   10 个 R2 反例、分配/驻留探针、阶段不变量、无原文/无 setter 断言。
3. `check_image_identity_fixture.py`：24 项全过；单帧/复用帧平衡，
   `exact_expected_binding_present=true`，wrapper 只新增两个已审 marker。
4. `check_proposal.py`：提案 4 份 diff 可重放、编译通过、运行 `exit 0`、
   默认拒绝产生 0 个摘要。
5. `check_metadata.py`：**95 项全过**（固定输入 5 项、旧 sealed 56 文件仍匹配、
   8 份 patch 重放=后像、`git apply --check` 通过、模块质量、回执/输入一致）。

**failed（真实发生并保留）**

| id | 现象 | 处理 |
| --- | --- | --- |
| R2-F1 | 首次 new 可执行文件在全部用例后 `0xC0000409` | 探针对 Object 调 `items()` 抛 `bad_variant_access`；改为读 Object，崩溃轮输出未作证据 |
| R2-F2 | 冷启动首次 bind 95 次分配 | 共享 non-stack regex 首次构造；改为加载期预热，冷启动 0，并把加载成本单列 |
| R2-F3 | `r2_measured_outside_window` 到不了模块 | 旧门已拒绝该形态；用例删除，measured 边由 `measured_not_direct_child` 覆盖 |
| R2-F4 | `gap_probe` 首次把 bind+annotate 计入 bind（65 次） | 探针计时点修正；错误数字未用作证据 |
| R2-F5 | 两个文件被 Windows PowerShell 写入 BOM，`ast.parse` 失败 | `strip_bom.py` 归一化 + `bom-receipt.json` |
| R2-F6 | Python `desired pair` 用例被旧门先拒；"非直接父"用例实际不可达 | 显式指定 target；改为"缺外层 span"的真实 partial 形态 |

**skipped**：无（未跳过任何断言；未用 `-Werror` 关闭或预处理器绕过）。

**prepared_not_run（明确未执行）**

- 产品整库构建、默认/旧 DLL 替换与加载；
- 产品 pytest ABI 路径（`staged/tests/test_native_image_decode_identity_r12.py`，8 个用例）；
- 真实 Trace / 设备采集、部署构建上的实际发射面；
- 最终 `SourceSnapshotVerifier`→advisor 序列化与保存读回；
- 在飞取消/恢复、host 额度真正扣减与释放；
- 报告打开、部署、重启、冻结基线重生成；
- 独立复验、领航统一原生验收、真实收益。

## 6. 交 A00/A01 的接口增量（不写公共头）

1. **新 TU 注册**：`build_native.py` 的 `unit_names` 加
   `'unit_image_decode_identity.cpp'`；`pyproject.toml` 的
   `share/perfsage/native` 加两个新文件名。补丁在 `patches/`，基线 SHA 见
   `stage-receipt.json`。
2. **host grant 接口**（提案，未应用）：`HostGrant{rows,summary_bytes,admitted}`，
   `bind/annotate` 以 `nullptr` 默认拒绝，`VisitLimit` 只能降低内部上限；
   需要 A00/A01 决定扣减点、预算值、与 R12-WAIT 提案是否合并。
3. **身份域**：`functions[].id`/`parent_id` 只做同域相等比较（非 sqlite 下标、sqlite 行号）；
   若改为不透明/跨源统一编号需同步。
4. **来源域**：`source_id` 是当前唯一可核的来源域字段；缺失时
   `source_domain_verified=false`（不假装跨源已隔离）。
5. **残余可见性**：同 id 但改了名字的另一条投影不可见（有界扫描的显式限制），
   已在 review-response 记录，不静默取首条。

## 7. 交 A17 / A05 的事项

- A17：base pin→libutils/capture manifest、部署编译器/build-id、部署构建上
  `ImageDecoder#decodeBitmap`/`ID#`/`ImageDecoder_nDecodeBitmap`/`Decoding %dx%d bitmap`
  的实际发射集与 RESOURCES tag 仍 unknown；`java-image-decoder-identity/1` 是否登记
  由 A17 决定。`effective_input_identity_known` 必须保持 false 直到有独立内容/代次证明。
- A05/F02：`observed_desired_before`（pre-density）、`measured_output`、
  `proposed_target_after` 三轴可见，但四格消费规则未实现；若采用
  `image_decoder_target_contradicts_trace` 等需另行评审。
- A05：旧 540×960 对 270×480 的合法差异仍由既有实现保留。

## 8. 已知未完成项

1. 产品端到端（构建→真实 ABI→保存→读回→报告）未运行，prepared 用例未执行。
2. host 预算未接线，只有提案；摘要 5696 B 的预算值待 A00 决定。
3. 同 id 改名投影、异源但未声明 `source_id` 的组件无法核（记录为显式限制）。
4. 产品 ABI 上 `partial` 的显示/保存语义需 A05 确认（当前只是新增字段）。
5. 独立复验、A01 窄合并、统一原生验收、真实收益由领航安排。

## 9. 停写

本文件与本件 `delivery.json`、`writer-status.json` 写完后即停写：不覆盖旧 sealed /
审查包，不改台账，不开展下一项，不自行联系领航。
