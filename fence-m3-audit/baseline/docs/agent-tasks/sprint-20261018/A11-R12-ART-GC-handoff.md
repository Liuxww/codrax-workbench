# A11 启研交付记录：R12-ART-GC

任务书：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-ART-GC.md`。
本条目只记录本包，不改根台账，不声明整个 R12/R13 完成。作者证据交独立工作者验收。

## R12-ART-GC：单帧 GC 执行/等待并存与 STW 分解证据（隔离交付，未合入）

### 范围、输入与职责

固定输入开工前与封版前各核一次，全部匹配：

| 输入 | SHA256 |
| --- | --- |
| `docs/agent-tasks/implementation-v2/research-reviews/RG7.json` | `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727` |
| `docs/agent-tasks/implementation-v2/research-deliveries/RP28.json` | `a8124dc997d8f9e8d11fbd48a14b1d1002855c8a35c7c60f8eb01157964ff585` |
| `native/analysis_evidence.cpp` | `a5c4dec3412130a8807f7a64b540e6a052736bf1d2811033bb01f2bd446f1bd3` |
| `native/analysis_evidence.h` | `541c4f825882001455ba7dfdb35c9f7a022d8218fcec6430353c50b5079b5d1c` |
| `native/mechanism_investigation.cpp` | `dea97260587bf9008ea350bf20f01c46e321999faa060097fa633f0c4976fb7d` |
| `native/unit_verdict_projection.cpp` | `2d5d9bd553e0ed72de00daf52525e65e00aee0b0777a1af655105bc372187fc1` |
| `src/perfsage/vnext/build_native.py` | `2bbf857d65acb8c6dd1e70b2036df0f8cf652ed1c0bf6fcd9db374408c34999a` |
| `pyproject.toml` | `efe850f35318d26fa734603ddc811f34f58cdace9b4f5814b6b10b126ab5d0e7` |

开工 `git status` 已检查，未提交成果与 RS2 全部保留；本包只读这些文件，未写入。

只实现已准入 RP28.P01（GC 外层名字命名空间补全）与 RP28.P02（STW 窗口独立事实与
NON_STW 区间差）。RP28.P03/P04/P05 是 `revise`，未实现：不生成 `affected_tids`、
不做跨线程归因、不改 OH ArkTS GC。

产物全在 `outputs/external-cooperation/R12-ART-GC/`，本文件是唯一额外写入。

### 局部设计与版本/接口

职责划分与落点见 `outputs/external-cooperation/R12-ART-GC/implementation-design.md`。
要点：

- 新模块 `native/unit_art_gc_observations.{h,cpp}`（`namespace perfsage`）：
  `art_gc_role`、`art_gc_pause_kind`、`art_gc_stack_containment`、`observe_art_gc`。
  零 Store 查询、零根因决策、零第二套区间规则。
- 生产端 `analysis_evidence.cpp`：`gc_kind` 委托共享名字视图；一次名字分类追加
  `pause` 字段；`EvidencePacket` 追加 `gc_outers`（5 宽）、`gc_pauses`（7 宽）、
  `gc_outer_sources`、`gc_coverage`；父链包含证明在既有 per-call 循环之后的独立
  小循环内完成；`project()` 写出 `evidence.art_gc_observation`。
- 内核 `mechanism_investigation.cpp::gc`：执行/等待分别并集、分别写 `columns[0]`；
  旧的 waits 为空分支诊断保持原样。
- 判定 `unit_verdict_projection.cpp`：既有 GC 结论 detail 追加 `decomposition`，
  不加影响、不加结论、不改首因。
- 新 schema `art-gc-observation/1`；单位 `ns`，区间半开 `[start,end)`。
- 公共 ABI、缓存版本、解析/事实/知识缓存身份不变。

**待 A00/A01 核准**：字段名与 schema、`perfsage` 命名空间落点、`decomposition` 同时
挂到 `gc_execution` 与 `gc_completion_wait` 两处、限额 4096/16/16。

### 实际改动

九个 patch（`patch-manifest.json` 有前像/后像 SHA、字节数、change_class）：

| 仓库路径 | 类别 |
| --- | --- |
| `native/unit_art_gc_observations.h` | 新文件 |
| `native/unit_art_gc_observations.cpp` | 新文件 |
| `tests/native_art_gc_observations_r12.cpp` | 新文件（harness，非产品测试目录） |
| `native/analysis_evidence.h` | hook |
| `native/analysis_evidence.cpp` | hook |
| `native/mechanism_investigation.cpp` | hook |
| `native/unit_verdict_projection.cpp` | hook |
| `src/perfsage/vnext/build_native.py` | hook（`unit_names` 追加一个模块） |
| `pyproject.toml` | hook（`share/perfsage/native` 追加两文件） |

### 检查命令与结果

`passed`（本轮实际执行）：

1. `python outputs/external-cooperation/R12-ART-GC/build_native_tu.py`
   —— 冻结私有副本 + `.toolchain/LLVM/bin/clang++.exe -std=c++17 -O3 -Wall
   -Wextra -Werror`。同一 harness 分别链接 `mechanism_investigation.cpp` 前像（`old`）
   与补丁后版本（`new`），两个变体各自 build exit 0、run exit 0、`failures=0`。
   用例 69 个：67 个逐字节相同，仅
   `mechanism.wait_and_execution`、`mechanism.three_axes` 按预期变化（同帧等待存在时
   恢复执行证据）。断言 `changed_matches_expected=true`。
2. `-fsyntax-only`（同 flags）：`analysis_evidence.cpp`、`unit_verdict_projection.cpp`、
   `mechanism_investigation.cpp` 全部 exit 0。
3. `python outputs/external-cooperation/R12-ART-GC/make_patches.py`：9 个 patch 生成，
   并校验前像与当前工作树一致。
4. `python outputs/external-cooperation/R12-ART-GC/verify_metadata.py`：JSON 解析、
   patch → 后像重建、SHA、files 完整性与大小写格式全部通过。
5. 相同重复输入的本地耗时/进程峰值：`evidence/local-peak.json`，两变体峰值
   6.05–6.23 MB 无差异。**不宣称业务收益。**

用例覆盖（对应任务书"必须实际检查"逐项）：真实各 collector/cause 名称与伪名称、旧
拼写回归；纯执行、纯等待、同帧二者共存；嵌套两个暂停并集（10+10→20，NON_STW 80）；
GC 100 / 暂停 10 / Running 12 三轴分开；只有 `Suspending mutator threads`；错线程、
进程内索引复用、假父、缺结束；无 W 仍未知（`stw_total_ns`/`non_stw` 为 `null`）；预算
截断与取消；旧输出不变与预期新增解释分别断言。

`failed`：无。

`skipped`：无。

`prepared_not_run`：

- 产品整库构建与新模块安装（未构建、未替换默认库、未部署）。
- 真实 Trace 回放、真实设备发射覆盖与采集完整性。
- 报告保存/恢复端到端与 checkpoint/reduce 往返（接点已定位到既有
  `finding.evidence` + `result_store`/`result_writer` 池化路径，但未在真实结果上跑）。
- 4000 份 Trace 单机吞吐。
- `unit_supplementary_explanations.cpp` 的展示 hook（属 A01/A07 编辑权，本包未改）。

环境问题与保留记录：`outputs/external-cooperation/R12-ART-GC/staged/` 的
`build_native.py` 与 `pyproject.toml` 曾被 PowerShell `Set-Content -Encoding utf8`
写入 UTF-8 BOM，导致 patch 首行出现伪字符；已剥离 BOM 并从最终字节重新生成
patch、重新构建。过程未删除任何历史证据，最终 `build-receipt.json` 对应最终字节。

### 未完成与下一步

1. A00/A01 核准字段名、schema、命名空间落点与限额，然后按
   `outputs/external-cooperation/R12-ART-GC/README.md` 的顺序窄合入。
2. 合入后在新候选上重做：真实 Trace 的 `gc_execution`/`gc_completion_wait` 首因、
   顺序、计数、影响对照；保存/恢复；预算与取消；旧冻结基线输出不变。
3. 独立工作者复验：本 handoff 的作者证据不作为验收结论；真实业务效果由用户验证。
4. RP28.P03/P04/P05 仍未实现，不作为本包前置，也不随本包放行。
