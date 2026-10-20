# A10-R12-IO-UNION 交付 handoff（作者视图）

任务：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-IO-UNION.md`
（SHA `2a6205b69eabbb5035fe24e5f5ca5161ca161634d4fa55899e1d5667e742e339`，与台账
`dispatch_reservation.task_book_sha256` 一致）。
实现依据：RG7 `RP27.F03` accepted（研究准入）。**本文件不是领航核准、不是独立验收、不是业务收益。**

状态：`stopped`。作者已交付，等领航核准接口/集成与独立复验。未联系领航、未收批准。

## 1. 固定输入（已核对 SHA）

| 输入 | SHA256 | 结果 |
| --- | --- | --- |
| `docs/agent-tasks/implementation-v2/research-reviews/RG7.json` | `54ad61be…82693727` | 匹配 |
| `docs/agent-tasks/implementation-v2/research-deliveries/RP27.json` | `24bbfed0…0f30d313` | 匹配 |
| `native/analysis_evidence.cpp`（真实生产者） | `a5c4dec3…6f1bd3` | 匹配 |
| `native/unit_comparison.cpp`（真实消费者） | `31b79d2f…f5d56` | 匹配 |

四个固定输入复制到 `preimages/` 后开发；未追随统一候选后像，未改写工作树。

## 2. 真实函数 / 字段 / 单位 / 版本

单位一律纳秒（`*_ns`），半开区间 `[start,end)`，`int64`，沿用 `kMaxExact=9007199254740991`。

**生产者** `native/analysis_evidence.cpp::resource_measurements`（L101-359，真实函数）

- 既有 `summary.io_duration_ns` / `coverage.io_duration_ns`：逐请求交集求和，值、含义、统计、
  比较**一字未改**（patch 里对应累加语句原样保留）。
- 新增 `summary.io_duration_union_ns`：同来源家族、同 tid、同 scope、同样裁剪后的请求区间的
  半开并集时长。缺测 → `null`；完整观测的 0 → `0`。
- 新增 `coverage.io_duration_union_ns`：复用既有 `coverage()` 生成
  `status/requested_ns/known_ns/unknown_ns/complete/evidence_refs`，再加
  `measurement="io-window-occupancy-union/1"`、`measurement_version=1`、
  `basis="half_open_interval_union"`、`bounds="exact"|"lower"`、`source`、
  `overlap_observed`、`request_count`、`duplicate_request_count`、
  `unclosed_request_count`、`malformed_request_count`、`unidentified_request_count`、
  `rejected_source_count`、`rejected_thread_count`、`rejected_process_count`、`omission`。
- schema 字符串仍为 `native-resource-measurements/1`；未新增 schema、未改公共头、未改 ABI。

**消费者** `native/unit_comparison.cpp::resource_delta`（L244-345，真实函数）

- `kResourceFields` 仍 8 项，整体 `status` 仍按 8 项计数 → 旧 saved unit 比较不降级。
- 新增 `delta.io_duration_union_delta_ns`（其余 delta 键缺失时同样预置 `null`）与
  `coverage.io_duration_union_ns={status,complete,target,baselines}`。
- 新差值只在双侧并集覆盖**独立**完整（先复用 `resource_coverage_complete`，再要求
  `measurement` 版本、`omission=="none"`、`bounds=="exact"`、
  `unclosed/rejected_source/rejected_process` 全 0）时给出。
- 既有标量差值算术抽成单一实现 `scalar_difference(...)`，旧四个标量分支改为调用它；
  45 个场景的旧字段逐字节等价（见 §5 差异对照）。

**新模块** `native/unit_io_occupancy.{h,cpp}`（独占新增，`perfsage::io_occupancy`）

`requested_ns`、`union_ns`、`overlap_observed` 与上列计数；`kSpanLimit=65536`（≈1 MiB 瞬时
跨度，内部边界，不是宿主预算）。模块不收 `facts::Value`、不碰 Trace、不判定根因/收益/可比性。

## 3. 生产 → 消费 → 保存/恢复/报告的接点

| 环节 | 接点 | 本任务处理 |
| --- | --- | --- |
| 事实 | `fact_store`：`io_intervals` 行 / `file_io_events` / `bio_latency_events`（均带行身份） | 只读，不改存储格式、不新增家族 |
| 生产 | `resource_measurements` 三条既有累加语句旁各加一次入队，旧累加不动 | 精确 patch |
| 调用方 | `native/unit_investigation.cpp:588` → `metadata.resource_measurements` | 无需改（同一对象内新增键） |
| 消费 | `unit_comparison.cpp::resource_delta`，经 L697-700 / L845-848 写入 `resource_delta*` | 精确 patch |
| 保存 | `src/perfsage/vnext/run_publication.py:39` `write_json(run/'analysis.json', result)` 不透明落盘 | 无需改：新键随既有对象保存 |
| 恢复/报告 | `src/` 与 `tests/` 全仓无 `io_duration`/`io_duration_delta_ns` 字段名（已 `grep` 核对）；报告未投影该字段 | 无需改；本任务不新增报告消费，不改 Python 计算 |

结论：**Python 保存投影无改动**，并附接点说明；不新增静默回退、不建第二套规则。

## 4. 异常与边界（模块）

- 模块对**数据问题**不抛异常，只返回显式 `Omission`
  （`source_unknown/unavailable/budget/cancelled/overflow/invalid_window`）——因为附加量绝不能
  让旧的 `io_duration_ns` 失败。
- 唯一异常是 API 误用：`finish()` 之后 `add()` 抛 `std::logic_error`（已测）。
- 生产者的既有限制（`tid<=0`、scope 非空/有序/不相交/半开/覆盖 `kMaxExact`）保持不变，且是
  模块窗口校验的超集 → 模块不引入新失败模式。取消仍由原 `check_cancelled` 在函数末尾抛出，
  语义不变（已测 `producer_cancelled`）。
- 未闭合（`end<0`）与畸形（`end<=start`）不入并集并阻断完整；重复行身份不改并集、不阻断；
  无行身份入并集但阻断完整。

## 5. 实际执行（passed）

环境：`clang version 22.1.7`（`.toolchain/LLVM/bin/clang++.exe`，target
`x86_64-pc-windows-msvc`），标志 `-std=c++17 -O3 -Wall -Wextra -Werror`。
隔离目录 `build/frozen` 只含 33 份冻结头/源副本；未构建产品整库、未加载旧默认 DLL、
未改服务/部署、未打开报告。

| 命令 | 结果 |
| --- | --- |
| `prepare_staged.py` | 12 个精确 patch（4 个改动 + 8 个新增）+ 8 个新文件镜像；`stage-receipt.json`；旧文件前后 SHA 齐备 |
| `git apply --check`（12 个 patch，工作树未改） | 全部通过 |
| `build_native_tu.py` | 16 次构建步骤（13 次编译，其中 4 个共享 TU 按变体重复编译；2 个变体链接；bench 编译与链接），两变体 exit 0 |
| `r12_io_union_old.exe` / `_new.exe` | 各 45 场景 exit 0，`RESULT ok`，stderr 为空 |
| `check_native.py` | **315 项通过 / 0 失败**，覆盖 45 场景（`evidence/native-checks.json`） |
| `pytest tests/test_native_io_occupancy_r12.py` | 7 passed |
| `measure_local_cost.py` | 见 §6（`evidence/local-cost.json`） |

覆盖到的验证项（全部实际原生运行，不是只测最终 JSON）：

- 重叠 `[0,10)`+`[5,15)`：旧服务和 **20** 保留，新并集 **15**，`overlap_observed=true`；
- 嵌套 `[0,100)`+`[10,20)`：旧 110 / 新 100；相接 `[0,10)`+`[10,20)`：两者都 20 且不算重叠；
- 窗口裁剪 `[0,150)`+`[120,260)` 裁到 `[100,200)`：旧 130 / 新 100；
- 合法空观测：`0` + `complete=true`（不是 `null`）；来源不可用：`null`（不是 `0`）；
- 缺事件/未闭合请求（`end<0`）、畸形区间：不入并集、只给下界；
- 来源族优先级：`io_intervals`→`file_io`→`bio_latency` 与旧判定同义，只允许一个家族；
  混入其他家族 → 拒收并阻断完整；
- tid 代次隔离（其他 tid 拒收，不并集）；进程代次隔离（双方已知且不同 → 拒收并阻断完整）；
- 旧 `io_duration_ns`/`io_duration_delta_ns` 与全部旧 coverage/delta/status 在 45 场景中
  与 preimage **逐字节一致**；
- `complete` 与 `partial` 比较：一侧 partial → 新差值 `null`；旧字段 partial 但新字段完整时
  新差值仍给出（独立计量依据）；缺失新字段（旧 saved unit）→ 新差值 `null` 且旧比较不变；
- 重复输入（并集不变、计重复）、乱序（结果与有序一致）、溢出/精确域
  （`9007199254740991`）、预算（超限 → `omission=budget` 且旧值保留）、取消；
- 保存读回：`Value::json` 落盘后 `null` 与整数精度保持（pytest 7 项 + 原生 JSON 断言）。

## 6. 同输入局部耗时/峰值（`evidence/local-cost.json`）

模块单独二进制，2000 窗口 × 256 请求（每 5 条重叠一次），5 次重复：
`elapsed ≈ 30.0 ms`（≈15.0 µs/窗口、≈58.6 ns/请求），进程峰值 `≈5.7 MB`。
`old` vs `new` 完整 harness（同输入同场景）中位耗时 1.215 s vs 1.135 s、峰值
6.30 MB vs 6.24 MB（+24 KiB，在噪声内）——**不宣称提速或退化**，harness 差异由进程启动
与既有测量主导。未在真实 Trace 上测，不构成业务收益。

## 7. 失败 / 未跑（如实保留）

`failed`：

- `R12-IO-U1` 首轮 `measure_local_cost.py` 用管道捕获子进程输出，Windows 匿名管道缓冲
  只有几 KB → 子进程写满后阻塞，5 分钟无进展。已改为重定向到文件并保留本次失败记录；
  不计入通过。
- `R12-IO-U2` 首轮 `build_native_tu.py` 中 `old` 变体的 probe 列表误留空，链接靠
  `/FORCE:UNRESOLVED` 掩盖了未定义的 `resource_delta_probe`，运行时段错误
  （exit `0xC0000005`）。已修正并把「可达符号不得出现在未解析列表」写成构建硬检查；
  旧失败输出不覆盖、不作为证据。
- `R12-IO-U3` 首轮 9 项断言失败中，5 项是作者期望算错（嵌套 120 应为 110、file_io/bio
  优先级的 complete 应为 true、重复请求 request_count 应为 3），另 1 项所需场景原不存在
  （旧字段完整/新字段不完整）→ 新增 `producer_unidentified_source_line` 场景。修正后
  315/0；修正前的失败清单保留在会话记录与本节。

`prepared_not_run`：

- 产品整库/正式候选构建、默认 DLL 替换与加载、旧库对照；
- 真实 Trace / 真实采集 / 设备上的并行 IO 样本（`RP27.F03` 的 `missing` 仍成立）；
- 报告页面消费、部署、重启、冻结输出基线重生；
- 独立复验与领航统一原生验收；真实业务收益验证。

## 8. 交领航裁决的接口/集成事项

1. **新增公共字段签名**（`summary.io_duration_union_ns`、
   `coverage.io_duration_union_ns` 的附加键、`delta.io_duration_union_delta_ns`、
   `coverage.io_duration_union_ns`）——按任务书「新增公共接口、coverage/版本签名在 handoff
   提给领航核准，不私自改公共 ABI」。本任务**未改**公共头与 ABI。
2. **冻结输出声明**：新增键会改变原生资源摘要 JSON 字节。
   `tests/fixtures/native_parallel/2/resource_measurements_*.json` 与
   `tests/g02_acceptance/freeze.json` 登记的冻结制品**未重新生成**；
   `tests/test_native_parallel_2_resource_fixture.py` 断言的是静态夹具键集，不会因生产者
   新增键而失败；任何「活体输出 vs 冻结期望」的对照须由 A00/A01 单列业务修订。
3. **注册接线**：`src/perfsage/vnext/build_native.py`（unit 源列表追加
   `unit_io_occupancy.cpp`）与 `pyproject.toml`（package-data 追加两文件）由精确 patch 提供，
   合入归唯一 A01。
   **合入时必须显式关闭换行转换**：本机全局 git 配置 `core.autocrlf=true`，而仓库内
   `native/unit_comparison.cpp` 等文件是 LF、`native/analysis_evidence.cpp` /
   `native/fact_store.cpp` 是 CRLF。patch 字节即仓库字节，请用
   `git -c core.autocrlf=false apply <patch>`，否则 LF 文件会被写成 CRLF 并与后像 SHA 不符。
   `evidence/patch-verification.json` 记录了两种策略下的重放 SHA：`autocrlf=false` 与 staged
   逐字节一致，`autocrlf=true` 会被转换（已实测，记录为环境注意事项）。
4. **进程代次判定的实测风险**：`file_io` 行自带 `process_id`，生产者用
   `store.process_id(tid)` 作窗口进程。若真实官方导入的 pid 与 ftrace 调度进程表不一致，
   并集会出现 `rejected_process_count>0` 并保持 `partial`（保守、可见、不改旧值）。
   真实样本上应确认该一致性；未确认前不作为缺陷也不放宽。
5. **预算**：模块 `kSpanLimit=65536` 是内部有界缓冲，不是宿主预算；与 M03/共同 8MiB 预算
   无关，未新增预算维度。若 A00/A01 要求与冻结预算显式绑定，该签名待核准。

## 9. 交付制品（全部为本会话独占输出）

`outputs/external-cooperation/R12-IO-UNION/`：
`delivery.json`、`writer-status.json`、`inputs.json`、`implementation-design.md`、`README.md`、
`prepare_staged.py`、`build_native_tu.py`、`check_native.py`、`measure_local_cost.py`、
`seal_delivery.py`、`stage-receipt.json`、`preimages/`、`staged/`、`patches/`、`build/`、
`evidence/`。

`seal_delivery.py` 在密封时对**每个** patch 做了独立重放：把 patch 应用到私有 preimage 副本，
要求结果与 staged 后像逐字节相同（12/12 通过），并对工作树做 `git apply --check`（12/12 通过）。
证据在 `evidence/patch-verification.json`。

作者与审查分离：本会话只做作者侧实现与作者侧验证，未自评通过，未改台账/契约/UML/冻结基线，
未提交真实 Trace 或私人配置，未覆盖他人未提交修改。
