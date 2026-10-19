# A10-R12-IO-UNION-R2 handoff（原作者定点返修）

任务：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-IO-UNION-R2.md`。
返修依据：独审 `G02-R12-IO-UNION-REVIEW`（3 accepted / 4 revise / 2 needs_evidence）。
**本文件不是复核结论、不是生产批准、不是业务收益。**

状态：`stopped`。作者已封版，等原独审者复验与领航统一验收。未联系独审者或领航、未收批准。

## 1. 固定输入（已逐一核对）

| 输入 | SHA256 | 结果 |
| --- | --- | --- |
| R1 最终作者 `R12-IO-UNION/delivery.json` | `0f3d0ab7…fc648` | 匹配，未写 |
| 独审 `G02-R12-IO-UNION-REVIEW/delivery.json` | `4161ef98…9be4b` | 匹配，未写 |
| 独审 `A16-R12-IO-UNION-review-handoff.md` | `fa108cfb…150106a` | 匹配，未写 |
| `native/analysis_evidence.cpp`（生产者前像） | `a5c4dec3…6f1bd3` | 匹配，未写 |
| `native/unit_comparison.cpp`（消费者前像） | `31b79d2f…f5d56` | 匹配，未写 |

R1 从未合入，因此 **R2 的每个 patch 仍相对同一份未改动前像**生成；`inputs.json` 记录被取代的
R1 后像 SHA 供对照。只写 `rev2/` 与本 handoff；R1 封版、独审、候选3、RS2、冻结基线只读。

## 2. 逐条关闭（真实函数/字段/单位）

### IO-R01 未闭合/畸形被旧过滤吞掉 → 现在由模块看见原始行

`analysis_evidence.cpp` 的三条来源分支改为：`intersect_scopes(...)` 结果存为局部 `spans`
**一次**，旧累加循环原样遍历它，循环外**每条原始行调用一次** `note_io_request(raw_start,
raw_end,issuer,process,line,spans)`。未闭合/零长/负 start 不再被 `continue` 吞掉——旧 service
sum 行为不变（无片段即不累加），但新增量收到原始 `start_ns/end_ns` 并自行判定：

| 原始行 | 模块判定 | 结果 |
| --- | --- | --- |
| `end_ns<0`（未闭合） | `unclosed_request_count`；`start` 早于窗口终点才阻断 | 值仍给（下界），`complete=false`、`bounds=lower` |
| `end_ns==start_ns`（零长）/`end_ns<start_ns` | `malformed_request_count`（`start` 落在窗口内才阻断） | 同上 |
| `start_ns<0` | 位置不可定位 → 一律 `malformed` 阻断 | 同上 |
| 合法但整段在窗口外 | `outside_request_count`，不计请求、不阻断 | 窗口内仍是精确 0 |

**请求身份**：`request_count` 每条原始请求 +1；`fragment_count` 另计裁剪片段；
单请求跨两 scope → `request_count=1 / fragment_count=2 / duplicate=0`（R1 是 2/1）。

### IO-R04 新增 O(S²) 重复扫描 → 去掉

- 模块**不再持有也不再扫描 scopes**：`Window.scopes` 改为**借用指针**（`const std::vector<Span>*`，
  不复制），`add()` 只按调用方已裁剪的片段常数入队；`inside_window()` 用二分 O(log S) 且仅用于
  未闭合/畸形行的窗口判定。
- `add()` 的预算准入是 O(1) 计数比较，两个缓冲一次预留，不再逐片段重扫。

真实 producer 实测（同请求集、同 scope 集，5 轮中位）：

| scopes / 跨全部 scope 的请求 | 旧（前像） | 新增量（R2） | 比值 | R1 同期比值 |
| --- | --- | --- | --- | --- |
| 128 / 8 | 65.1 µs | 298.5 µs | 2.08× | — |
| 1024 / 8 | 162.5 µs | 1216.4 µs | 3.03× | — |
| 4096 / 8 | 1723.9 µs | 4877.4 µs | **2.83×** | **31.3×** |
| 4096 / 1 | 252.7 µs | 469.1 µs | 1.73× | — |

1024→4096（片段数 ×4）新增量只涨约 4.0×，是 O(F log F)（排序+并集），不是 O(S²)。
未缩取证范围、未丢请求换速度。

### IO-R02 消费者独立准入

`resource_delta` 的并集分支现在**逐项**校验（任一不满足 → 不给精确差值，旧 8 字段 delta/status 不变）：

1. `resource_coverage_complete`（requested/known/unknown/complete 一致）；
2. `measurement=="io-window-occupancy-union/1"`；
3. `measurement_version` 存在、整数、`==1`；
4. `unit=="ns"`；
5. `basis=="half_open_interval_union"`、`bounds=="exact"`、`omission=="none"`；
6. 阻断计数存在、整数、全 0：`unclosed/malformed/unidentified/rejected_source/
   rejected_thread/rejected_process/process_unverified`；
7. `duplicate/outside/request/fragment` 计数存在且非负；
8. `process_generation ∈ {no_process_fact, window_map_match}`，或 `none` 且 `request_count==0`；
9. summary 值 `int64` 类型（非 null/浮点/身份整数）、`0 ≤ value ≤ requested_ns ≤ 9007199254740991`。

### IO-R03 缺失归属不得 complete

`unit_io_occupancy` 的进程代次状态：`none | no_process_fact | window_map_match | unverified |
conflict`。行带 pid 而窗口 pid 未知 → `unverified`，**保留片段但阻断 complete**；双方已知且不同 →
`conflict`（拒收该行 + 阻断）；相等 → `window_map_match`；来源不带 pid → `no_process_fact`。
complete 只接受 `no_process_fact|window_map_match`（以及零请求时的 `none`）。**不声称 incarnation**：
pid 相等只说明与本窗口记录一致。真实反例（Store 无 tid→pid 映射、file_io 行 pid=999）现为
`unverified` + `partial`，并集值 20 作为下界保留。

### IO-N01 预算/取消/真实峰值

- **取消先于分配**：`Accumulator` 构造第一步检查 `cancelled`，命中即返回且**零分配**、零
  `operator new`（实测预取消 5000 请求：`peak=0`、`allocation_calls=0`；R1 为 167,149 B）。
- **可信预付端口**：`analysis_evidence.h` 新增 `IoOccupancyScratch{bytes}` 与
  `resource_measurements_with_io_occupancy(...)`；原 `resource_measurements(...)` 签名与输出保持，
  以**未授权**调用（新增量 `null`、`omission="scratch_unauthorized"`、旧 sum 不变）。
- **模块预付**：`Accumulator::required_bytes(fragments) = fragments × 64 B`（span 缓冲 16×容量
  ≤2k、identity 缓冲 8×容量 ≤2k、并集输出 16×k 的最坏值）；增长按页 `take()` 记入同一额度，
  整窗生命周期内持有、`Accumulator` 析构即释放。
- **真实峰值**（global new/new[] 计量，3 轮中位，`live_after` 全部 0）：

| case | 授权字节 | 峰值 requested | 分配次数 | add µs | finish（构树）µs | 结果 |
| --- | --- | --- | --- | --- | --- | --- |
| 65536 请求（授权） | 4,194,304 | 2,621,557 | 23 | 2675.5 | 2720.1 | measured/complete，union 131073 |
| 65537（超一） | 4,194,304 | 1,835,125 | 22 | 2665.4 | 0.0 | `omission=budget`，未发布 |
| 5000（预取消） | 320,000 | **0** | **0** | 26.1 | 0.1 | `omission=cancelled` |
| 5000（未授权） | 0 | **0** | **0** | 26.0 | 0.0 | `omission=scratch_unauthorized` |
| 5000（授权 1000） | 64,000 | 28,405 | 10 | 62.0 | 0.0 | `omission=budget` |

**授权来源未由作者捏造**：`UnitQueryPort::execute` 路径今天没有任何宿主预付额度
（`ControlView` 原只有 `cancelled/workers`，`ScopeRequest` 无额度，`execute_unit` 无
`EvidenceMemoryReservation` 参数）。因此本包交付：

- `analysis_unit_contract.h`：`ControlView.io_occupancy_scratch_bytes`（**0 = 未授权**）；
- `unit_investigation.cpp`：调用点把它传成 `IoOccupancyScratch.bytes`；
- **填充该字段 = A00/A01 的组合授权决定**（从 unit 级可信预付额度切一段，或新批基础计量额度）。
  作者没有从保存 JSON、物理内存、内部 cap 或 U02 既有许可借造授权；生产填充未做，故本包
  **不声称 IO-N01 已以生产授权关闭**，只关闭其可复验部分（取消先查、端口、峰值、释放、省略语义）。

## 3. 新增/变更字段（均在既有对象内，schema/ABI/cache 不变）

`resource_measurements.coverage.io_duration_union_ns` 追加：
`unit`、`request_count`、`fragment_count`、`duplicate_request_count`、`unclosed_request_count`、
`malformed_request_count`、`unidentified_request_count`、`outside_request_count`、
`rejected_source/thread/process_count`、`process_unverified/no_fact/matched_count`、
`process_generation`、`scratch_bytes`、`scratch_used_bytes`、`omission`（新增
`scratch_unauthorized`）。

计量名 `io-window-occupancy-union/1`、`measurement_version=1`、`native-resource-measurements/1`、
旧 8 字段与旧差值、缓存版本、公共 C ABI 均不变。保存仍走既有不透明路径
（`run_publication.py:39`），Python 不计算并集、不判可比性；当前报告仍未消费该字段（如实注明）。

## 4. 实际执行（passed）

`clang 22.1.7`，`-std=c++17 -O3 -Wall -Wextra -Werror`，隔离 `rev2/build/frozen`（37 份冻结
头/源），四个二进制：harness/bench × old/new。未构建产品整库、未加载旧 DLL、未改服务。

| 命令 | 结果 |
| --- | --- |
| `prepare_staged.py` | 17 个精确 patch（7 改动 + 10 新增） |
| `git apply --check`（17 个，工作树未改） | 全部通过 |
| `build_native_tu.py` | 16 次构建步骤，四二进制 exit 0，无 `/FORCE:UNRESOLVED` 可达泄漏 |
| `check_native.py` | **220 项通过 / 0 失败**，45 场景，**28 个旧字段共同 case** 逐字段相同 |
| `check_cost.py` | **32 项通过 / 0 失败** |
| `pytest test_native_io_occupancy_r2.py` | 8 passed |

**独审 19 项要求**的原名回放（`overlap_legacy20_union15`、`nested_union60_old70`、
`touch_half_open_no_overlap`、`duplicate_union10_old20`、`empty_known0`、`partial_lower`、
`file_io_priority15`、`bio_priority12`、`unavailable_stays_null`、`cancel_throws`、
`old_delta10_new_delta5`）全部保持；**原 8 个失败项**现全部通过：

- `unclosed_cannot_complete`：legacy 0（旧行为）、union 0 下界、`unclosed=1`、`complete=false`；
- `zero_duration_cannot_complete` / `negative_start_cannot_complete`：`malformed=1`、非精确；
- `raw_request_count_not_fragment_count`：1 请求 / 2 片段 / 0 duplicate；
- `unknown_process_cannot_complete`：`unverified`、`complete=false`、值 20 保留下界；
- `version999_no_exact_delta` / `malformed_coverage_cannot_complete` /
  `null_measurement_cannot_complete`：并集差值 `null`，旧差值 `+10` 不变。

附加独立反例：`partial_bounds_no_delta`、`wrong_unit_no_delta`、`process_unverified_no_delta`、
`unclosed_coverage_no_delta`、`float/negative/over-requested` 值、`rejected_process_no_delta`
——全部并集差值 `null` 且旧差值不变；`legacy_document_without_additive` 旧差值仍 `+10`。

## 5. 失败/未跑（如实保留）

`failed`（保留于 `delivery.json.known_failures_kept`）：
`R2-U1` 首次链接缺 store shim 与按变体 harness，构建的「可达符号不得未解析」检查把它当硬失败拦下；
`R2-U2` 首轮两条断言算错（未授权分配把请求构造算进去；单请求跨两 scope 的并集应为裁剪后的 20ns）；
`R2-U3` 空窗口因 `process_generation=none` 被判 partial（模块与消费者两侧已修，`empty_known0` 恢复精确 0）；
`R2-U4` 首轮 bench 把 plain 与 additive 轮次交织，导致 plain 路径被干扰（117.8→578.8 µs）并把稳定性
检查判失败；改为 plain 轮次先跑完、5 轮中位 + 记录比值上限；
`R2-U5` 早期 pytest 生成 `.pytest_cache`，已删除并在文件清单中按名排除。

`prepared_not_run`：产品整库/CABI→保存→全局归约→恢复/安装链（IO-N02，本包未改）、真实 Trace/
设备并行 IO、报告页消费、部署重启、冻结基线重生、独立复验与统一原生验收、真实业务收益。
**4000 份吞吐不外推**：本轮数据全为合成输入单机 5 轮中位。

## 6. 交 A00/A01 的精确合同（未实现部分）

1. **授权来源（IO-N01）**：`ControlView.io_occupancy_scratch_bytes` 的填充者与来源。
   建议：由 unit 组合处（`execute_unit`）从**已核准的基础计量额度**切出，按
   `Accumulator::required_bytes(预计片段数)` 预付；禁止用保存 JSON、物理可用内存、内部 cap
   或 U02 既有许可充当。未填充时行为已验证：只省略新增量、旧值不变。
2. **进程代次事实（IO-R03）**：建议 public-lifecycle 事实 owner 在
   `native/unit_lifecycle_facts.h::LifecycleFactsSource::query` 的既有输出追加
   `{thread_id, process_id, process_generation, generation_known}`，供 `Window/Request` 使用；
   在它落地前附加量只声明 `window_map_match|no_process_fact`，不声明 incarnation。
3. **注册/合入**：`build_native.py`/`pyproject.toml` 两个 patch 与 R1 相同（模块名不变），
   由 A01 按当前前像与其他待审模块接缝合入；**合入必须 `git -c core.autocrlf=false apply`**
   （本机全局 `autocrlf=true`，仓库内 LF/CRLF 混存；`evidence/patch-verification.json` 记录了
   两种策略下的重放 SHA）。

## 7. 制品

`outputs/external-cooperation/R12-IO-UNION/rev2/`：`delivery.json`、`writer-status.json`、
`inputs.json`、`implementation-design.md`、`README.md`、`prepare_staged.py`、
`build_native_tu.py`、`check_native.py`、`check_cost.py`、`seal_delivery.py`、
`stage-receipt.json`、`preimages/`、`staged/`、`patches/`、`build/`、`evidence/`。

密封时对 **17 个 patch** 全部做了独立重放：应用到私有前像副本后与 staged 后像逐字节相同
（`evidence/patch-verification.json`），并对工作树 `git apply --check` 全通过。
文件清单不含 `.pytest_cache`/`__pycache__`/`work/`。作者与审查分离，本会话未自评通过。
