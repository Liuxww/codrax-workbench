# A11 启研交付记录：R12-ART-GC-R2

任务书：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-ART-GC-R2.md`。
本条目只记录本轮返修，不改根台账，不声明整个 R12/R13 通过。作者不自行准入。

## R12-ART-GC-R2：关闭 GC 名字与覆盖缺陷（隔离交付，未合入）

### 范围、输入与所有权

固定输入开工前与封版前各核一次，全部匹配：

| 输入 | SHA256 |
| --- | --- |
| `outputs/external-cooperation/R12-ART-GC/delivery.json`（rev1 封版） | `01d58c85387c0ce7d30c8f9f73844a60e4c43df3b4ca9f364237481a251351e1` |
| `outputs/external-cooperation/G02-ART-GC-REVIEW/delivery.json` | `225f4de1c377b6afafb0ca7748a6502f0053c35a6432d230e3f7af21839c5e73` |
| `docs/agent-tasks/sprint-20261018/A16-ART-GC-review-handoff.md` | `7a725150fbf7b4049e4d4608c1313b36208b9a07b56882351b5ff862cb48cfe2` |
| `docs/agent-tasks/implementation-v2/research-reviews/RG7.json` | `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727` |
| `docs/agent-tasks/implementation-v2/research-deliveries/RP28.json` | `a8124dc997d8f9e8d11fbd48a14b1d1002855c8a35c7c60f8eb01157964ff585` |
| `native/analysis_evidence.cpp`（旧 `gc_kind` 提取来源） | `a5c4dec3412130a8807f7a64b540e6a052736bf1d2811033bb01f2bd446f1bd3` |

只写 `outputs/external-cooperation/R12-ART-GC/rev2/` 与本文件。rev1 的 53 项制品、
公共 `native/`、`build_native.py`、`pyproject.toml`、RS2、独审包、台账、冻结基线
全部只读；`verify_metadata.py` 逐项复核 rev1 封版 SHA 未变。

### 局部设计与版本/接口

见 `outputs/external-cooperation/R12-ART-GC/rev2/implementation-design.md`。要点：

- **F01**：`kCauses` 改为 `PrettyCause` 的 18 个返回字面，`kGcCauseAddRemoveSystemWeakHolder`
  对应 `SystemWeakHolder`（`AddRemoveAppImageSpace` 是唯一保留 `AddRemove` 前缀的字面）。
- **F02**：`art_gc_role` 保留前像 icase 外层正则为独立第 2 段，新闭集（大小写敏感）
  只做追加；阶段名与 completion wait 逐字不动。
- **F03**：`EvidencePacket::ArtGcCoverageInput` 六标志默认 `false`；`build()` 由
  `store.open_markers==0 && store.quality_count==0`、窗口落在 `[first,last]`、
  `tid>0`、函数表与行数已知来肯定绑定；缺失则总量 `null`。
- **F04**：`ArtGcPauseRow` 增 `collection`（`>=0` 证明到的外层行号 /
  `-1` 未知 / `-2` 仅测试适配器按包含推断）；生产端由 `art_gc_stack_outer`
  取最近外层后映射行号。观察器逐 collection 记账，任一缺暂停 →
  `stw_total_ns`/`non_stw` 为 `null`，新增 `collections[]` 与
  `collection_pause_absent`。
- **F05**：生产暂停块移除 `gc_label>=0` 门，改用共享名字视图 `code(gc_markers,name)`；
  非 ScopedPause 行以 `excluded_pauses[]`（名称/区间/引用/理由）保留，不计入 STW、
  不新增归因。
- **E02**：准入时按 1024 外层 / 4096 暂停截断；`project()` 用 `ArtGcColumnView`
  借用 flat 列，不再复制 typed 行；输出内容相关 `summary_bytes_bound`。

**待 A00/A01 核准**：`art-gc-observation/1` 新字段名（`collections[]`、
`excluded_pauses[]`、`bounds.*`）、`perfsage` 命名空间落点、`decomposition` 双挂点、
限额 4096/1024/16/16/16、typed 列约 328 KiB 驻留申请。

### 实际改动（相对 rev1 after-image）

| 仓库路径 | 类别 | 字节 |
| --- | --- | --- |
| `native/unit_art_gc_observations.h` | hook | 见 `patch-manifest.json` |
| `native/unit_art_gc_observations.cpp` | hook | 同上 |
| `native/analysis_evidence.h` | hook | 同上 |
| `native/analysis_evidence.cpp` | hook | 同上 |
| `tests/native_art_gc_observations_r2.cpp` | 新文件（harness） | 同上 |
| `tests/native_art_gc_chain_r2.cpp` | 新文件（E01 链路） | 同上 |
| `tests/native_art_gc_roundtrip_r2.py` | 新文件（保存/恢复） | 同上 |

**无 delta**：`native/mechanism_investigation.cpp`（已接受的两轴修复逐字保留）、
`native/unit_verdict_projection.cpp`、`src/perfsage/vnext/build_native.py`、
`pyproject.toml`。

### 检查命令与结果

`passed`（本轮实际执行，均在冻结私有副本）：

1. `python outputs/external-cooperation/R12-ART-GC/rev2/build_native_tu.py`
   —— `-std=c++17 -O3 -Wall -Wextra -Werror` 编译 33 个生产 TU（机制/帧内核子集，
   非产品整库）+ 3 个 harness，0 失败。
2. 独立用例集 31 项（含审阅方 19 首轮 + 4 补轮，用例名与断言逐条照抄）：
   rev2 变体全部 `contract_satisfied=true`；old/new 两变体**仅**
   `mixed independent axes` 不同（`b: 0 → 12`），`changed_matches_expected=true`。
   逐项覆盖审阅方 8 个失败：`SystemWeakHolder` 识别、枚举后缀拒绝、三个旧 icase
   正例、第二 collection 无 W → `null`、生产默认 coverage → `unknown`、
   `producer retains excluded cause witness`（生产块原文编译后 1 行 9 宽）、
   `output list truncation disclosed`。
3. `chain.exe`（E01，exit 0）：真实
   `Store → EvidencePacket → perfsage_analyze_frames → project → project_frame → Value::json()`。
   clean fixture：`coverage.status=complete`、`stw_observed_ns=20000000`、
   `stw_total_ns=20000000`、`non_stw.ns=280000000`、`collections=1`、
   `excluded_pauses=1`、`gc` 数组同时含 `gc_completion_wait` 与 `gc_execution`、
   GC 结论 detail 带 `decomposition`、实测编码字节 ≤ `summary_bytes_bound`。
   multi fixture：两段保存、总量 `null`、已观测下界仍在。damaged：缺 E → 总量
   `null`。cancelled：不产出。
4. `native_art_gc_roundtrip_r2.py`（exit 0）：既有 `result_writer.write_indexed` /
   `ResultReader.iter_findings` 往返 17/17 通过，digest 与 `gc` 轴顺序、首结论身份
   保持。
5. `verify_metadata.py`：JSON 解析、patch → 后像重建、前后 SHA、rev1 封版未变、
   files 完整性全部通过。
6. 相同重复内核输入 20000 次 × 3 轮：old 66.9–77.6 ms、new 63.5–115.0 ms（含一轮
   抖动）。rev2 内核与 rev1 逐字相同；审阅方公开基准 134819200 ns / 188296700 ns
   仅作局部参考，**不外推** 4000 份吞吐或业务收益。

`failed`：无。

`skipped`：无。

`prepared_not_run`：

- 产品整库构建、安装态、默认库替换与部署。
- 真实 Trace 回放、真实设备发射覆盖与采集完整性。
- 报告端到端与 checkpoint/reduce 往返（本地只跑了结果保存/读回）。
- 4000 份 Trace 单机吞吐。
- `unit_supplementary_explanations.cpp` 的展示 hook（A01/A07 编辑权）。

环境问题与保留记录（不覆盖）：本轮首次 `chain.exe` 因把 `native/*.cpp` 与冻结头
混编产生 ODR 违规（`analysis_session.cpp` 用引号包含解析到仓库头，与冻结头布局
不一致）而崩溃；改为**全部 TU 从冻结目录编译**后消失。该失败保留在此，最终
`build-receipt.json` 对应全冻结构建。另一轮 `chain.exe` 在 cancelled 用例因未捕获
`std::runtime_error` 而异常退出，已加 `try/catch` 并保留记录。

### 未完成与下一步

1. A00/A01 核准新字段名、命名空间、双挂点、限额与驻留申请，然后按
   `rev2/README.md` 顺序窄合入；`mechanism_investigation.cpp` 等四个文件保持 rev1。
2. 合入后在新候选上重做真实 Trace 的首因/顺序/计数、保存恢复、预算与取消、
   旧冻结基线不变；本轮 `chain.exe` 不能替代产品整库与真实设备验收。
3. 独立审阅者复验本轮；作者证据不作为准入结论。真实业务效果由用户验证。
4. RP28.P03/P04/P05 仍未实现，不随本包放行。
