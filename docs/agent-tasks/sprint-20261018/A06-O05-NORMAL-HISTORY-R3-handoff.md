# A06-O05-NORMAL-HISTORY-R3 交接：R2 独审六项收敛返修

任务依据：`docs/agent-tasks/implementation-v2/deepseek-dispatch/O05-NORMAL-HISTORY-R3.md`。
只返修既有 O05；同一原 DeepSeek 作者写同一模块。范围仍只服务丢帧与应用启动，操作响应慢暂停。
未改产品源码、公共头、正式构建输入、架构/UML、原 ledger、冻结测试或基线；未构建产品整库、
未加载任何 DLL、未部署/打开报告。R1/R2 交付、两份独审目录、N01/WAIT 挂点均只读。

## 1. 固定输入核验

| 固定输入 | 声明 SHA256 | 实测 |
|---|---|---|
| `outputs/external-cooperation/O05-NORMAL-HISTORY-R2/delivery.json` | `47fefb76…f3df0c` | 一致 |
| `outputs/external-cooperation/G02-O05-NORMAL-HISTORY-R2-REVIEW/delivery.json` | `12f6d434…9bba6` | 一致 |
| R2 独审 handoff | `eb7b4970…d69d5` | 一致 |
| `outputs/sprint-20261018-a00/auto-intake/o05-r2-independent-review-fixed-intake.json` | `07c4903b…c4e05f` | 一致 |

核对了 R2 独审 `decisions.json`（1 accepted / 6 revise / 4 needs_evidence）、`review.md`、
`checks.json`、`wiring-checks.json`、`extra-premises.json` 与 `build/` 收据。R2 路径开工时无既有交付。
接线前像与 R2 相同、本轮未漂移：`analysis_unit.cpp 67d9a54e…`、`unit_population.cpp e6ca08ac…`。

## 2. 设计（先写后改，见 `staged/design-r3.md`）

实际接口未变：`OpportunityComparisonInputs` + 两个入口；无 `global_depth_summary`（R07 已 accepted，不重写）。
R3 改动集中在判定前置、正常性、多归属基数、维度证据、提交原子性、报表形状与审计叶。

## 3. 六项修复与真实结果

| 项 | 修复 | 真实调用 | 结果 |
|---|---|---|---|
| R01 异常原子性 | 暂存阶段完成全部可抛分配（整份候选替换节点）；提交只用 `std::map::swap`（`static_assert(is_nothrow_swappable<Object>)`）；**报表在提交之前构建** | 独审 `allocations_v3 fault` 扫掠；作者 `r01_refusal_is_atomic` | 注入 **858** 次 `bad_alloc`：**858 捕获、atomic=true、文档改动 0**、异常后仍可 `json()`（R2 为第 460 次失败后 `bad variant access`） |
| R02 正常性与完成证明 | 六前置先算：正常人口（记录且 `eligible>0`+覆盖证明）、U02 `normal_control_scopes`（`examined==eligible`）、O04 逐模式扫描证明+候选自身扫描完整、观测正常性、归属未截断、维度完整；`control` 不再等于正常 | 独审 `additional_v2` 12 项、`refined_controls` 4 项；作者两组 R02 用例 | 缺证的分支全部 `needs_evidence` 并具名；`refined_controls` **4/4**；`anomalous/unknown baseline` 均不再反证 |
| R03 多归属 | 截断作为判定前置（先于 `seen`）；重复计数按**真实 WorkKey**，不按 `work_instance` 别名 | 作者 `r03_ownership_and_alias`；独审两项 | 5 个重叠观测 → `needs_evidence`+`normal_work_ownership_capacity_limited`；同一物理调用的两个别名只算 1 个工作，不产生见证 |
| R04 比较前置 | `workload/thermal_state/version` 仅在**双侧、逐观测、绑定**证据下为 `equal`；当前无此生产者 → 恒 `unknown`；声明字符串只进 `declared_only`；`product+platform+collection_signature` 不当版本；`analysis_fingerprint` 只作人口身份闸门（不一致→`not_comparable`） | 作者 `r04_dimensions_need_bound_evidence`；独审 `partial_dimensions_must_gate_refutation`、`proposed_presence_is_not_dimension_equality` | 维度不完整即**不得**确定反证；声明字符串存在仍 `needs_evidence`。**当前 `refuted`/`supported_pattern` 不可达**，O05 只给具名缺口（等 N01 合同） |
| R05 实际内存 | 三种报表形状（full 20480 B / compact 3072 B / omitted）先准入；工作集、候选表、索引、逐候选注解上限、替换树均先 `take`；全程饱和算术；删除 unreserved 披露；永不输出负数 | 独审 `allocations_v3 budgets` 12 档 + 双封套耗尽；`memory_probe`；作者 `r05_report_shapes_follow_the_allowance` | derived 越界 **8→2**（仅 derived 余量**恰好 0** 的 208 B 空 Object 头节点）；`report_reserved_bytes` 不再为负；`memory_probe` peak 3528 ≤ 16384、own 5192/640 |
| R06 审计叶 | **撤回**对 `candidate.coverage`/`missing` 的改写，不动已有 `capacity_limited`；只存可选叶 `analysis.opportunity_validation`（单元）/ `result.opportunity_validation`（全局），move 自 validator 返回值，叶内含 `identity`、`control_examination`、`scan_proof`、`index_capacity`、`missing`、`report_reserved_bytes`、`own_*` | 作者 `replay_patch_cases` **5/5**；两个补丁严格往返 **6/6**；两个 patched 单元 `-fsyntax-only -Werror` | 候选字段（含 coverage/missing/status）逐字节不变；已有 `capacity_limited=true` 保持；叶缺省=not_recorded；Python 只读 |

取消扫掠：600 个注入位置 **600 次观察到取消、0 次部分写入**（R2 为 438/600、162 次末轮后成功）。

## 4. 独审 27 项与 14 新项的逐条回放（探针一字未改）

- 原 27 项：**21 通过**，6 项按批准语义变化——4 项是 R02/R04 收紧导致的**有意业务纠正**
  （冻结 World 没有逐模式扫描证明与逐观测可比性，命中不再确定反证）；2 项是 1 字节/双封套耗尽时
  **按 A00 合同省略可选叶**，断言仍要求存在报表。文档未变这一半仍然成立。
- 新增 12 项：**10 通过**；剩 2 项是**补丁级**用例，它们跑的是 R2 的投影片段（会改候选），
  R3 已把该片段替换为“只加叶”，用同一断言重放 **5/5 通过**（`replay_patch_cases`）。
- 补测 4 项：**4/4 通过**。
- 冻结期望、旧探针、旧收据均未修改；本目录 `audit-inputs/` 只读复制并在 `delivery.json` 记录 SHA。

## 5. 状态分类

- **passed**：模块 `-O3 -Wall -Wextra -Werror` 编译；作者 R3 组；`refined_controls` 4/4；`additional_v2` 10/12（剩 2 为补丁级）；补丁重放 5/5；`memory_probe`；`budgets` 12 档中 10 档达标；`cancel` 600/600；`fault` 858/858 原子；两个 patched 单元语法；补丁往返 6/6；`build_and_run.cmd` 8 步全通过。
- **failed（保留，不用后次成功覆盖）**：
  1. R3 首版把注解树与工作集建在准入之前——分配扫掠发现，改为先 `take` 再构造。
  2. R3 首版报表在提交之后构建——`fault` 扫掠在 611 位置发现 1 次文档改动，改为“报表先、提交后”。
  3. 全局补全误用 `map::emplace`，已有注解未被覆盖——`global_monotonic_preserves_claim` 暴露，改 `insert_or_assign`。
  4. `Reasons`/`Paths` 构造即分配容器头节点——零额度扫掠发现，改为不建 set、先定形状再建结构。
  5. 原 27 的 6 项差异（4 语义 + 2 合同）如实保留，未改期望。
- **needs_evidence / 冲突交 root**：
  1. **恰好 0 的 derived 余量**：非空 `audit` 至少需要一个 `std::map` 头节点（实测 208 B）。可选：(a) 接受非空空对象；(b) 返回 null 叶并在消费端按 not_recorded 处理。作者选 (a)，不编造数字、不输出负数。请 root 裁定。
  2. 上述 2 项 legacy 1 字节断言与该合同直接冲突，按任务书“保首失败并给精确冲突”处理。
- **prepared_not_run**：产品整库构建/真实 CABI/正式保存读回/报告/恢复（N02）；真实 Trace、规模、收益、USS（N03）；多线程中途取消（N03）；H02/M03 逐候选 join 与 global 正常人口（N04）；A01 批次集成。
- 本轮未重跑作者 ASAN（R2 已跑通），也不以它代替整链证据。

## 6. 未完成与仍属他人

- **N01**：`workload/thermal_state/version` 的逐观测双侧合同仍未核准；因此确定反证/支持当前不可达，
  O05 只降级。已按要求把最小合同写在 `repair-results.json` 与设计文档，不私造字段、不扩开发范围。
- **N02**：正式 CABI、保存/读回、报告、恢复由 A01 在获准批次验证；本轮只有局部最小编译/调用与
  局部 JSON 读回。补丁须按 `patch-manifest.json` 的前像复核后应用。
- **N03/N04**：真实效果、USS、多线程取消、逐候选 join 保持待验，不冒称已达。
- `contracts.md`/UML 的叶登记由领航合入；本任务不改架构文档。

## 7. 交付与停写

交付物见 `delivery.json`（完整仓库相对路径 → 小写 SHA256，只列本任务输出与新 handoff）。
`repair-results.json` 按 R01–R06 记录位置、复现输入、真实调用、结果、语义变化、证据与剩余 owner；
另列旧期望差异、交 root 的冲突与作者过程中自身引入并修复的缺陷。密封 `writer-status.json` 后停写。

## 8. 复现

`outputs/external-cooperation/O05-NORMAL-HISTORY-R3/build_and_run.cmd` 八步全通过：
严格编译 → 作者 R3 组 → 探针对象 → 独审行为探针 → 分配/取消/异常扫掠 → 补丁重放 →
两个 patched 单元语法 → 补丁往返。全部在自己目录内构建，不建整库、不加载 DLL。
