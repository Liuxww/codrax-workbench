# A16-H02-R2 数值独立复核交接（G02-H02-R2-REVIEW）

## 任务与边界

- 任务：`docs/agent-tasks/implementation-v2/external-dispatch/G02-H02-R2-REVIEW.md`，只做 H02-R2 数值独立复核。
- 固定输入：`outputs/sprint-20261018-a04/h02/rev2/delivery.json`，
  SHA256 `b6737008c7cb1b4dabadb4148ca13ddae3f520b020ee3e9e9ba3973d7426268a`（复核开始时重算一致）。
- 复核者与 A04 作者分离；未修改作者代码、作者测试、产品/原生源码、公共契约、UML、ledger、冻结基线或默认配置；
  未编译、未替换 DLL、未重启/部署、未打开报告、未写真实 Trace。
- 只写 `outputs/external-cooperation/G02-H02-R2-REVIEW/` 与本文件，完成后停写释放槽。
- R1 预算指控已由 A16 撤回；本轮不重新提出、不要求任何预算返工。rev2 也不含预算/公式/header/授权/取消改动。

## 总体裁决

**`accepted_staged_pending_actual_native_evidence`：rev2 暂存修订在静态源码/字节级可接受，无 `revise` 项。**
逐项裁决见 `outputs/external-cooperation/G02-H02-R2-REVIEW/delivery.json`：
12 项 `accepted_staged`，2 项 `needs_evidence`（原生构建/CABI/typed/成本；int64 字面与新状态的下游消费/契约登记）。

密封 delivery SHA256：`37692dd0b9b4254bff24484b06763ec645df2d51a83d5eb07be3af4cd40d4663`。

## 独立核实结果（静态/模型，87/87 通过）

1. **完整性**：rev2 声明的 11 个制品、原 44 个制品、override manifest 的 base/staged/patch 三组 SHA 全部一致；
   `handoff_sha256` 指向当前 `A04-handoff.md`，`independent_review_sha256`/`R2_evidence_sha256` 指向 A16 原证据
   （`53480d2a…`、`0bf74c32…`）。原 44 项逐字节保留。
2. **最小差分**：用独立严格 unified-diff 应用器把三个 patch 从 base 重放到 rev2，结果逐字节相等
   （生产 cpp 3 hunk、Python 测试 1 个追加 hunk、typed 测试 5 hunk）；覆盖清单只列这三个暂存文件，
   全部在 `h02/rev2/staged/` 下，无产品/公共/默认配置写入（manifest state=`not_applied_not_built`）。
3. **数值来源**：H02 jank 读冻结 `metric.count`、startup 读 `metric.measurement.value`；这正是
   `native/unit_comparison.cpp::historical_population` 生成 `member.value` 时用的同一冻结字段，
   而 `member.value` 只是 `number()` 转 double 的展示投影。新代码对端点不再调用 `number()`、不再读 member.value。
4. **未绕过 H01**：数值只在既有 `status=="comparable"` 分支计算；cohort/member 存在性、cohort 状态、
   维度完整/一致、metric_kind、定义/单位、jank exposure 校验全部保留（相关函数与 base 逐字节相同）。
5. **I/I 精确性**：先做带溢出检查的 int64 减法，方向/变化按精确整数差；`|Δ|<=2^53` 保留原安全浮点 JSON 表示，
   更宽差保留 int64 字面；relative 是显式 binary64 近似。相邻 `2^53/2^53+1` 恢复为 +1/increased
   （旧 member 路径会得 0/unchanged）。
6. **unsafe mixed**：整数端点 >2^53 → `numeric_precision_unavailable`、两差 null、change unknown，
   同时保留有限原始端点；整数 <=2^53 才精确混算（`mixed_exact_integer_saved_binary64`）。
   按策略，>2^53 即使可精确表示（如 2^53+2）也保守判未知，不会静默舍入。
7. **F/F 与无效值**：有限非负 saved_binary64 差值 + 近似比例，无 TwoSum/十进制框架；
   负值/NaN/Inf/missing 保持 `measurement_unavailable`，不派生 0/正常/未变化。
8. **零基线与比例溢出**：零基线保留绝对差、比例 null；比例非有限只置比例 null，先前写入的有限绝对差与方向保留。
   `relative_precision_unavailable`（比例下溢 0）在非负 int64/binary64 端点下不可达（最小非零比例约 1.08e-19），
   仅为防御分支，不要求修改。
9. **契约**：输出 schema 仍 `history-comparison-differences/1`，唯一新增为附加值 `numeric_basis`；
   输入/ABI1/缓存/冻结基线未变；H02 不产出/重排 findings 或根因字段。
10. **旧测试保留**：原 35 个 Python CABI 用例、25 条 typed 断言（含重数）、10 个 typed 组全部保留；
    新增 20 Python + 13 typed（合计 55/23）均为 `prepared_not_run`。typed fixture 补真实 `count 0/10`、
    缺测用例同时清 raw count 与 member，属恢复真实 H01 输出的保真修复，未放宽断言。
11. **旧行为不变**：44 项逐字节；预算 header 预留、身份/授权/校验循环、记账与输出尾部逐字节相同；
    预算/授权/取消/身份 token 重数与 `check_cancelled` 调用点不变；无新增 include。首次根因与统计未受本 diff 影响。

## 精确反例（prepared_not_run）

- 相邻 `9007199254740992 -> 9007199254740993`：期望 `measured / absolute 1 / increased /
  int64_delta_exact_relative_binary64`，且 H01 member 两值仍为 `9007199254740992.0`；
  若出现 0/unchanged 或读取 member.value 即为缺陷复现。
- int64 极值：`MAX-1 -> MAX` 为 +1；`MAX -> 0` 为 `-9223372036854775807`（int 字面，decreased）。
- 零基线 `0 -> MAX`：`zero_baseline`、绝对差 `MAX`（int 字面）、比例 null、increased。
- unsafe mixed 双向：`numeric_precision_unavailable`、两差 null、change unknown、原始端点保留。
- safe mixed `2^53 vs +2 float`：+2、`mixed_exact_integer_saved_binary64`。
- 策略阈值 `2^53+2 vs +4 float`（均可精确表示）：仍为 `numeric_precision_unavailable`（A00 授权取舍）。
- F/F `4.5 -> 6.0`：1.5、`saved_binary64`；`1e-300 -> 1e300`：`relative_overflow`、绝对差有限保留、比例 null。
- 负值/缺 count/缺 value：`measurement_unavailable`、两差 null、change unknown。
- 无 pairs：不产生 H02 对象、预约为 0；header 未预付抛异常；取消抛 `analysis cancelled` 且预约为 0。

反例文件：`prepared_cabi_counterexample.py`（真实 C ABI 归约入口，并拒绝仍记录 pre-R2 cpp SHA 的候选）
与 `prepared_compute_seam_counterexample.cpp`（含“旧 member 投影为 0”的反例守卫）。二者均未编译/未运行。

## 未执行（不冒充通过）

C++ 语法编译、候选构建/链接与安装资源、`perfsage_reduce_analysis_units` 实际 CABI 调用（作者 55 组与本复核反例）、
23 个 typed 组、真实保存/读回投影与报告消费、局部耗时/内存、默认库/服务/部署。作者 `static-checks.json`
同样记录 `not_run`、0 构建、0 原生调用、0 IO 重跑。旧 12 项独立 IO 未重跑。

## 交付与证据

| 文件 | SHA256 |
|---|---|
| `outputs/external-cooperation/G02-H02-R2-REVIEW/delivery.json` | `37692dd0b9b4254bff24484b06763ec645df2d51a83d5eb07be3af4cd40d4663` |
| `…/G02-H02-R2-REVIEW/README.md` | `26f4b5d8a05fee21498a52aae38cbf361c3593f616bf789618500afc3ba89ac9` |
| `…/G02-H02-R2-REVIEW/static-review.py` | `f76bfe630f0bd55a7be816b001473c27ea781ca38eb95c52ebcf263caf0851f0` |
| `…/G02-H02-R2-REVIEW/static-review.json` | `6736df670f6c1a5b01f4e3e082846ab3e60486a4158eaf93fc38401aad5cccbf` |
| `…/G02-H02-R2-REVIEW/numeric-model.py` | `4edaa70daddd5ff6ac077cb344ec7d509ef60799e783a46770d351e00e3efe7d` |
| `…/G02-H02-R2-REVIEW/numeric-model.json` | `db110102f08e5ad829fb2ec05a09eb4c0ceba0d558214b6f61669fa3e51b4d44` |
| `…/G02-H02-R2-REVIEW/prepared_cabi_counterexample.py` | `52180e720d3745592f434653804a4d6a4928f4f387a7b2baaf012575d8ba4f39` |
| `…/G02-H02-R2-REVIEW/prepared_compute_seam_counterexample.cpp` | `7f5c829b5e5faf648302055281340a013f9cd8e18d60467a6b018f7451fbe2e1` |

- `static-review.py` 87 项检查全部通过；`numeric-model.py` 20/20 边界用例与期望一致，并与作者 typed 5 例、
  Python 10 个值交叉一致。二者都只是静态/模型证据，不是原生通过证明。
- 本目录另有 `delivery.json` 记录逐项裁决、固定输入/证据 SHA 与 `pinned_sources`（本轮读到的源码 SHA；
  工作树其它会话仍在改 C++，不把它当冻结候选）。

## 剩余与交还

1. A01 在源码所有权稳定后，按 override-manifest 应用这三个暂存覆盖并统一构建；
2. 在真实新候选上执行作者 55 CABI/23 typed 与本目录两份 prepared 反例，记录实际投影/成本；
3. A00/A01 在合入时登记附加值 `numeric_basis` 与新增状态/int64 字面的消费约束（P01/报告不得 coerce 成 float）；
4. A16/A00 独立接受后才算 H02-R2 完成；本文件只交复核结论，不自行接后续任务。

本交接与 `delivery.json` 密封后停止写入。
