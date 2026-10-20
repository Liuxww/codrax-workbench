# A10-R12-IMAGE-IDENTITY-R3 handoff：R2-F01..F03 返修

状态：**作者侧返修 + 冻结副本最小原生验证完成，已停写，等待独立复验与领航统一原生验收。**
本件只处理 `G02-IMAGE-IDENTITY-R2-REVIEW` 的 R2-F01/F02/F03；不重做已接受的
IMG-R1/R4、零分配 bind、单次扫描与旧 L2 行为。

固定输入：
- R2 交付 `outputs/external-cooperation/R12-IMAGE-IDENTITY-R2/delivery.json`
  `bfad6f2d…19fbe89e`（93 文件仍逐字节匹配）
- R2 独审 `outputs/external-cooperation/G02-IMAGE-IDENTITY-R2-REVIEW/delivery.json`
  `006bffed…a153143`（`review.md`/`review.json`/`additional-checks.json`/`check_additional.py`
  为绑定依据；`frozen/tests/{edge_cases,proposal_cost_probe}.cpp` 逐字复现其探针）

## 0. 逐项处理

| 编号 | 原问题 | 处理 | 证据 |
| --- | --- | --- | --- |
| R2-F01 | 同 id 改名/缺 name 的投影在名称过滤阶段被丢弃，冲突未参与判定 | 单次遍历建立本域 id 索引（≤4096）；父关系按 id 收齐全部投影；外层按 id+祖先+名称收齐并用 `count(outer_id)==collected` 证明完整性；签名比较含缺失 name；错线程/异源隔离 | `r3_renamed_outer_appended/prepended` → `partial/outer_projection_conflict`；`r3_renamed_outer_outside_window_prepended` → `partial/outer_projection_unresolved`；`r3_missing_name_parent_*` → `ambiguous/parent_projection_conflict`；`r3_wrong_thread_renamed_parent` → `bound`+隔离1；`total_scan_4096` 仍 4096 |
| R2-F02 | 来源缺证明仍判 bound，嵌套默认继承 | `source_proof_verified` 要求 root 与每个被读投影显式同源；缺声明不继承并计数；`bound` 追加该条件，否则 `partial/source_proof_missing`；不读 `thread_incarnation`、不造线程规则 | `r3_root_source_unproven`、`r3_nested_source_unproven` → `partial/source_proof_missing`；`r3_nested_source_declared_same` → `bound`；`r3_nested_source_declared_other` → `unbound`+隔离1 |
| R2-F03 | 提案在 `summary_bytes=0` 仍建树、`rows=0`/`denied` 仍扫描、命名/文档不一致 | `HostGrant` 先扣减后工作：`bind` 未准入 **0 行**；`annotate` 预留不足 **0 分配 0 字段**；一份 grant 只够一次观测/一份摘要；重试需新 grant；额度来源限定既有信封；文档纠正为“私有副本已编译运行但未应用”，命名统一 | `evidence/proposal-check.json` 22 项：零行/拒绝/null 均 `rows_scanned=0`；`{4096,0,true}` → 不建树；`{4096,8192,true}` → 写一次、驻留 6208≤8192；单 grant 双 reuse 第二次拒绝；双 grant 均写；新 grant 重试成功；释放 0 |

## 1. 实际函数/字段与单位（未变部分从略）

`bind(finding, tid, decode_call, measured_call, control)` → `Evidence`，新增字段：
`source_proof_verified`、`root_source_declared`、`projections_without_source`、
`index_rows`、`outer_projections_seen`；`rows_scanned` 仍是单次遍历行数（ns 单位、
半开窗口、像素尺寸语义均未变）。

落盘新增（既有 `code_changes`/`solution_evidence_refs` 内，未改 advisor）：
`stage_edges`、`stage_chain`、`budget.{index_rows,outer_projections,source_proof_verified,
root_source_declared,projections_without_source}`。仍不落原始 src 文本，不改
`proposal_id`/digest/首根因/统计/缓存。

## 2. 生产 → 消费 → 保存

与 R2 相同的 7 个 hunk：`bind_decode` → `bind`，`decoder_target`/`decoder_reuse` →
`annotate`，既有 advisor 落盘；本件未改调用点、未改 `unit_optimization_advisor.cpp`。

## 3. 异常、边界与反例

- 取消：`ControlView::cancelled`，入口 + 每行 `poll`，抛既有
  `runtime_error("resource solution cancelled")`。
- `absent` 不写字段；`partial/ambiguous/truncated` 只追加缺口，`ready/reason` 不变。
- 错线程投影隔离（不参与歧义）；异源组件整棵隔离；同源重复投影仍可 bound。
- 缺失 name/改名/窗口外的前置投影都不得被当作“无关行”。
- 来源缺证明 → 最多 `partial`；不设默认继承。

## 4. 预算、成本与 host 接线

| 项 | 实测 |
| --- | --- |
| 扫描 | 单次；4096 行 → 4096；4097 → 如实 4097 + `truncated` |
| id 索引 | 4096×8 = **32768 B 固定栈**，无堆分配 |
| `bind` | 冷/热/冲突均 0 分配 / 0 B / 0 B 驻留 |
| `annotate` | 91 次分配 / 7432 B 累计 / **6208 B 驻留**；缺口 4768 B；释放后 0 |
| 加载期 | main 前 104 次分配（静态键表 + regex 预热） |
| `sizeof(Evidence/Marker/Value)` | 256 / 112 / 40 B |

内部上限（rows 4096 / 关系 16 / 嵌套 32 / 名称 2048 / finding 嵌套 8）**不是**配额授权。
host grant 只在 `proposals/`（未应用）：见 R2-F03。32 KiB 栈索引是否改 caller-owned
缓冲需 A00 决定；本件如实计入成本。

## 5. 验证记录

真实命令与逐步退出码：`run-checks-receipt.json`（7 步全 0）、`build-receipt.json`、
`evidence/{native-checks,fixture-sanity,proposal-check,metadata-checks}.json`。

**passed**：old/new/cold 三可执行文件编译运行 `exit 0`；`check_r3.py` 48 场景
**628 项全过**（含审查者 66 项、R2 的 422 项语义、R3 的 F01/F02/F03 断言）；
fixture 24 项；proposal 22 项（含 consumer 编译与默认拒绝）；metadata **111 项**
（R1/R2 sealed 仍匹配、9 份补丁可重放、`git apply --check` 通过）。

**failed（保留）**：R3-F1 metadata 常量查错文件；R3-F2 探针 payload 包装导致 KeyError；
R3-F3 首版错误要求 `grant_rows_left==0`；R3-F4 旧“chain=full ⇔ bound”不变量在引入
来源证明后失效（已拆成两条）；R3-F5 PowerShell 替换把 `` `n `` 写进 C++（已修）。
详见 `review-response.md`。

**prepared_not_run**：产品整库/正式 CABI、Store→frame_work_facts 桥（审查者 raw bridge
未在本件重跑；R3 未改原生解析输入路径，IMG-R4 已 accepted）、最终
`SourceSnapshotVerifier`→advisor 规范化 proposalId/save/readback/report、真实 host
debit/release/retry、在飞取消、真实设备/Trace/USS/4000 份、收益、独立复验。

## 6. 交 A00/A01 的接口增量（不写公共头）

1. **host grant**（提案）：`image_decode_identity::HostGrant{rows,summary_bytes,admitted}`
   + `summary_reservation_bytes()`；`bind` 扫描前扣行、`annotate` 构树前扣字节；
   一份 grant 一次观测/一份摘要；重试需新 grant；额度必须来自既有可选证据信封
   （8MiB derived / 256KiB strings）或 A01 另行核准，不新增公共额度。
   需 A01 决定装配点与观测身份绑定，A00 决定预留值（当前声明 8192 B，实测驻留 6208 B）。
2. **注册**：`build_native.py` `unit_names` 与 `pyproject.toml` `share/perfsage/native`
   加新模块（补丁在 `patches/`，基线 SHA 见 `stage-receipt.json`）。
3. **来源证明依赖**：每个被读投影必须显式声明 `source_id`；同一 finding 的组件投影由
   `unit_investigation.cpp` 产生并带该字段（静态核对），需产品原生验收确认。
4. **身份域**：`id/parent_id` 仅相等比较（下标/行号）；若 A00 改域需同步。
5. **栈索引**：`bind` 固定 32768 B 栈空间；若 A00 提供 caller-owned 预缴缓冲，
   可移出栈并纳入同一额度记账。

## 7. 交 A17 / A05

- A17：部署构建上 `ImageDecoder#decodeBitmap`/`ID#`/`ImageDecoder_nDecodeBitmap`/
  `Decoding %dx%d bitmap` 的实际发射集与 RESOURCES tag 仍 unknown；
  `java-image-decoder-identity/1` 是否登记由 A17 决定；`effective_input_identity_known`
  必须保持 false 直到有独立内容/代次证明。
- A05/F02：三轴可见但四格消费规则未实现；`partial`/`source_proof_missing` 的展示语义
  需 A05 确认（当前只是新增字段）。

## 8. 已知未完成项

1. 产品端到端（构建→真实 ABI→保存→读回→报告）未运行。
2. host grant 未接线，只有提案。
3. 同 id 改名且窗口不包含 decode 的前置投影只降为 `outer_projection_unresolved`，
   不给出逐条签名。
4. 原始 B/E 桥未在本件重跑（审查者负责其 harness；本件未改解析输入路径）。
5. 独立复验、领航统一原生验收、真实收益由领航安排。

## 9. 停写

写完本文件与 `delivery.json`、`writer-status.json` 后即停写：不覆盖任何旧 sealed 或
独审包，不改台账/正式源码/公共头/共享交接/冻结预期，不开展下一项，不自行宣布通过。
