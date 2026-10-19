# A10-R12-WAIT-HOST 交接：等待链真实预算并接入生产预算与结果链路

任务：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-WAIT-HOST.md`。
独占输出：`outputs/external-cooperation/R12-WAIT-HOST/`。本文件为该任务唯一独立 handoff。
范围只服务丢帧与应用启动；不恢复操作响应慢，不改 RS2、正式源码、公共头/注册、ledger、架构或其他 handoff。

## 1. 固定输入与 SHA 核验

逐项实测 SHA256（与任务书一致，未按聊天描述重建）：

| 输入 | SHA256 |
| --- | --- |
| `outputs/external-cooperation/R12-WAIT/rev2/delivery.json` | `7b47126483dabd111d21447b078ea3141bdc2d1800bffaf0af13ceac7a1b62d6` |
| `outputs/sprint-20261018-a16/wait-rev2-review/delivery.json` | `058dcbb148acb86974853636848e38038d922f60ab39d9261fc821300d4151fd` |
| `native/unit_work_evidence_budget.h` | `f5076c6e2f8884fc7517740f55e2174ad55ddde7d490e7d318c0ae1ce78de2af` |
| `native/analysis_unit.cpp` | `67d9a54e35463686bb26594886f4c9882104197aed05649f0117bb05f41cf84f` |

其余只读输入（rev2 staged 候选、独审 `review.md`、`interface-proposal.md`、`unit_population.cpp`、
`unit_render_ui_rt.*`、`unit_work_evidence.cpp`、`unit_supplementary_explanations.cpp`、
`pyproject.toml`、`build_native.py`、contract/`fact_store.h` 等）已复制到
`outputs/external-cooperation/R12-WAIT-HOST/inputs/` 并固定，逐项 SHA 见
`evidence/inputs.json`。原 rev2、产品源码、公共头/注册、ledger、架构和其他 handoff 均未改写。

## 2. 实际发现与候选修订

### 2.1 rev2 候选在本 ABI 下不可编译

按 `.toolchain/LLVM/bin/clang++.exe -std=c++17 -O3 -Wall -Wextra -Werror` 实际编译
`unit_render_wait_chain.cpp`，其
`static_assert(std::is_nothrow_move_constructible<Value>::value, ...)` 失败：
MSVC STL（14.51.36231）的 `std::map` 移动构造函数要分配 sentinel，未标 `noexcept`，
因此 `Value` 的移动不是 nothrow。rev2 只做过 prepare/metadata 检查，没有编译过该候选。

最小精确 patch（`patches/native__unit_render_wait_chain.cpp.patch`）只替换该断言为
`std::is_move_constructible`，并把真正不变量写清楚：任何已准入 grant 必须可撤销；
调用方在构树或返回移动失败时回滚整个投影，host ledger 只在全部输出副本销毁后才归还字节。
没有放宽预算、范围、因果或输出语义。修订后该候选 `-O3 -Werror` 编译通过。

### 2.2 不采用 rev2 的早期 scenario_causes 附件

独审与 A01 预检都指出：rev2 把 `render_wait_chain_context` 放在 M02/M03→U02→O04/R13
之前，且只传一个局部 8 条上限，没有真实共享宿主 prior，会与“先完成原有消费者”冲突。
本包改为**晚期追加投影**：原 U02/O04/R13/renderUI/startup 全部完成后，用真实完成预约
作为宿主 prior，再对**已选中**的调查记录执行同一 rev2 生产者。rev2 模块本身逐字复用
（除上述可移植断言 patch）；`unit_supplementary_explanations.cpp` 的 rev2 早期 override
**不应用**，由本晚期接点取代，未另建同名预算系统。

## 3. 真实 host 设计（新增模块 `native/unit_render_wait_host.{h,cpp}`）

### 3.1 类型、字段、单位

- `RenderWaitHostIdentity{scope,owner_identity,attempt,kind,analysis_fingerprint}`：
  仅由原生调用点从已校验请求/控制器状态构造；`scope` 为 `unit|reduce`，
  `kind` 为 `trace|fence-gap|startup|global`。字符串上限 256/64/256。
- `RenderWaitRetention{analysis_trees=1,serialized_copies=1}`：**副本条数**，不是字节常量。
- `RenderWaitHostMark{entries,committed}`：可撤销准入点。
- `RenderWaitHostLedger : RenderWaitChainHostBudget`：
  - `prior_` = 真实宿主完成预约（`EvidenceMemoryReservation`，derived bytes / string bytes）。
  - 共享上限仍是 `8*1024*1024` derived bytes、`256*1024` string bytes（与
    `combine_evidence_reservations()` 同一信封，测试用 `combine` 边界行为核对同步）。
  - token 表容量 64，在构造函数一次 reserve；`retain`/`release` 为 `noexcept` 且不分配。
  - 计数：`granted_`、`references_`、`retained_`、`released_`、`rejected_`；`consistent_` 标记内部一致。

`try_reserve(Cost,Grant)`（唯一可失败准入）：

1. 拒绝非真实成本请求：`value_nodes/map_entries/text_bytes/one_tree/serialized_upper_bytes`
   为 0，`local_peak` 小于 `one_tree`，或 `one_tree.string_bytes<text_bytes`。
2. 用本 TU 实际编译布局校验候选模型：`layout_lower_bound()` 由
   `sizeof(facts::Value)`、`sizeof(std::pair<const std::string,Value>)`、3 个树指针、
   `sizeof(facts::Object/Array)` 拼出真实下界；模型小于下界即拒绝（“模型未验证”）。
   同一 `sizeof` 在本机为 `Value=40`、`std::string=32`、`pair=72`。
   序列化下界另按 `2*text+8*value_nodes` 校验。
3. 计费真实保留副本：`local_peak`（构树临时/escaped scratch）
   `+ analysis_trees*one_tree + serialized_copies*serialized_upper_bytes`（derived），
   `+ analysis_trees*one_tree.string_bytes + serialized_copies*text_bytes`（strings）。
4. 用减法核真实剩余 `envelope-committed`，不足即拒绝；全部溢出用 `multiply/add` 显式拒绝。
5. 原子记账：先建 entry 再 `recompute_committed()`；拒绝路径无任何 debit/entry。
6. token = `mix(epoch(identity^this) ^ seq)`，非零，绑定 unit/reducer attempt/pass 身份；
   同一 token 值不能跨 ledger 生效（成员表校验）。

`retain(grant)`：仅接受本 ledger 的 grant token，`reserved→retained`，不改变 committed；
`release(grant)`：`reserved`（未 retain）或 `retained`（全部副本已销毁后由宿主调用）都归还；
重复、陈旧、伪造或他 ledger 的 token 均为 no-op，不泄露也不重复扣减。
`rollback(mark)` 只归还 `[mark,end)`，`release_all()` 由 ledger 析构调用；
`recompute_committed()` 用 `prior + 所有未 released entry` 重算，防止增量减错/下溢。

`reserve_reference(EvidenceMemoryReservation)`：为回执/结果里的**有界引用文档**单独预缴，
上限由 schema 固定宽度（≤8 行 × 3 个 ≤128 字节身份 + 固定 key/value + 序列化）推导；
不足则整个可选投影省略（不会“只有正文没有必需副本”）。

### 3.2 生命周期、异常回滚与销毁边界

- 单位路径：U02 project → O04 discover → startup（如启用）→ renderUI（如启用）→
  **创建 ledger（prior=completed_optional_reservation）** → 晚期等待链投影 →
  `completed_optional_reservation = combine(completed, projection.reservation)`。
  ledger 通过内部 `execute_unit_impl(..., wait_host&)` 交给 ABI `Output`：
  `Output` 成员声明为 `{std::unique_ptr<RenderWaitHostLedger> wait_host; std::string text;}`，
  逆序析构先销毁序列化文本（最后一份保留副本），再销毁 ledger 归还 token。
- `publish` 先 `text=value.json()`（可能失败），成功后才把 ledger move 进 `Output`；
  序列化失败时 ledger 仍在 boundary 局部，栈展开先销毁 `Value` 树/文本，再销毁 ledger。
- 全局路径：先跑**未改动**的 `reduce_receipts(...,&completed)`（其既有 UIRT 接缝在复制前
  过滤 unit 局部附件）；成功后才创建全局 ledger（scope=reduce、owner=analysis_fingerprint、
  kind=global）并投影，`reduce_receipts_with_wait_host` 把 ledger 交回 boundary 的同一 `Output`。
- 投影中取消/异常：RAII `PendingGrant` 先回滚未 retain 的 grant；投影自身 catch 会删除
  本次插入的 `render_wait_chain` key（tracking 表在首次准入前 reserve），再 `rollback(mark)`
  释放 reference 与已 retain grant，然后原异常继续传播。取消不会留下半成品。
- 未授权/无余额/零 prior：`try_reserve` 返回 false，调用方不创建 detail key、不改旧根因、
  不扩大查询；`RenderWaitChainBudget` 仍为 rev2 的默认拒绝形状。

### 3.3 新增解释的输入、范围与 10% 门槛

`project_render_wait_chains(analysis, references, owner_identity, ledger, control)`：

- 只读取 finding 已保存的 `native_frame_work_facts.scenario_evidence.records`
  （或 `result`），按 `investigation_detail.id` **有界定位**：顶层记录 waiting tid 取
  finding 线程，`worker_results` 嵌套记录取该 worker 线程；深度 ≤3、每层 ≤256 记录、
  每记录 ≤2 worker、总访问预算 4096；不重跑场景内核、不查 Trace、不按名字/相邻时间重选。
- 只对已进入 `native_frame_explanations` 的 cause（已过原有帧长 10% 门槛与去重）追加；
  同一 finding 的同一记录只解释一次（`observation_id|record_id` 去重）；已存在 context 不重复。
- 输出仍是 rev2 的 `render-wait-chain-context/1`，放在
  `investigation_detail.render_wait_chain`；`causal_claim/refutation/presentation_claim=false`，
  `impact_accounting=context_only_not_additive`，保留 `reference_scope=current_scenario_node`
  和源局部 `record_ordinal`。缺边/缺代次/缺覆盖时 rev2 生产者给 `partial` 与 unknown，不制造因果。
- `startup` 的 kind 优先把上下文放进 `startup_calculations.findings`（报告实际读取的位置），
  再是 `findings`/`scope_findings`；普通/窗口则相反；`window_calculations[].findings` 作为次要来源。
- 同时写 `references["render_wait_chain_refs"]`：`render-wait-chain-refs/1`、
  `identity_scope=unit_investigation_scope`、owner identity、`context_limit=8`、
  `additional_queries=0`、≤8 条 `{observation_id,root_cause_id,thread_id,record_id,
  record_family,record_ordinal,waiting_tid,context_status,reference_scope,context_ref}`、
  count/examined/omitted/deduplicated/unknown/collection_complete。单位路径写入 unit receipt
  payload；全局路径写入 global result。它是**有界引用**，不是第二份正文，也不冒充 global 身份。

### 3.4 unit/global 身份与保存/恢复

- token 绑定 `scope/owner/attempt/kind/fingerprint + ledger 实例`；unit token 在 global ledger
  上 `release`/`retain` 均为 no-op，无法退款或冒领。
- 全局投影从**已保存并已校验**的 unit 分析 facts 重新生成上下文（没有 QueryPort 可调），
  不重新调查；对再次归并的已投影结果幂等（首次投影后 `attached=0`，不重复计费）。
- 全局结果保留 unit 作用域的 `render_wait_chain_refs`；unit 局部正文在既有
  `copy_without_unit_render_metadata`/`matching_legacy_analysis` 接缝**复制前**被跳过，
  不是“复制后再 strip”。

## 4. 精确接线与改动

公共 C++ 签名不变：`Value execute_unit(const Value&,const ControlView&)` 仍存在且无 host
（默认拒绝）；新增的是同 TU 内部 `execute_unit_impl` 和另一个新命名函数
`reduce_receipts_with_wait_host`（声明在新增独立头，定义由 `unit_population.cpp` patch 提供）。
新文件不进入现有公共头。A01 合入时需同步注册新 CPP/H（`build_native.py` 与 `pyproject.toml`
patch 已给）。

| 对象 | 改动 | 位置 |
| --- | --- | --- |
| `native/analysis_unit.cpp` | include；`execute_unit_impl` 引入；晚期等待链投影；`Output` ledger 生命周期；reduce 走 `reduce_receipts_with_wait_host` | `append_completed_render_ui_rt` 之后、receipt 构造之前；`boundary` |
| `native/unit_population.cpp` | 新增 `reduce_receipts_with_wait_host`：先原 4 参 reduce，再真实全局投影，返回 completed/ledger | 文件尾 `namespace perfsage::unit` |
| `native/unit_render_wait_chain.cpp` | 只替换不可移植的 `static_assert` | rev2 候选第 107–108 行 |
| `native/unit_render_wait_host.h/.cpp` | 新增真实 host + 晚期投影 + 全局投影入口 | 新文件 |
| `src/perfsage/vnext/build_native.py` | `unit_names` 增加 `unit_render_wait_chain.cpp`,`unit_render_wait_host.cpp` | 约 107 行 |
| `pyproject.toml` | `share/perfsage/native` 增加 4 个新文件 | 第 56 行附近 |

精确 patch、前后像与 SHA 见 `delivery.json` 的 `overrides`；全部 patch 已用
`evidence/verify_patches.py` 从 preimage 逐字节重放为 staged postimage（5/5）。

## 5. 实际执行与结果

编译器：`.toolchain/LLVM/bin/clang++.exe`（clang 22.1.7，MSVC 14.51 STL）。

1. `-O3 -Wall -Wextra -Werror` 编译并在本机运行交付 harness
   （`staged/tests/native_render_wait_host_r12.cpp` + 交付候选 postimage + 交付新模块）：
   `WAIT-HOST checks=107 failures=0`，exit 0。日志 `evidence/native_render_wait_host_r12.log`。
2. 同一 flag 的只编译集成检查（不是原生运行、也不冒充整库通过）：
   patched `analysis_unit.cpp`、patched `unit_population.cpp`、新模块、候选各 exit 0。
   使用私有冻结的产品头集合（`native/*.h` 当时逐字节副本）；
   命令与退出码见 `evidence/commands.json`。
3. 精确 patch 回放 5/5 通过（`evidence/verify_patches.py`，exit 0）。
4. 同输入局部资源（私有 TU 进程，合成 fixture，3 次）：
   elapsed ≈ 1.29–1.46 s，peak working set ≈ 6252 KiB（`evidence/local-resource.json`，psapi PeakWorkingSetSize）。
   **不是**产品 RSS/USS、不是真实 Trace 端到端测时。

覆盖到的验收点（模块级真实原生调用）：

- 真实 host 准入与拒绝：真实 prior、零 prior、无效身份、超出信封、正常/不足余额；模型
  低于实际布局、空/畸形/溢出成本请求均拒绝，拒绝后 committed 与 available 不变。
- 预算边界：debit ≥ `local_peak + 保留树 + 序列化`；串也按副本计；实测 envelope 内。
- 原 U02 优先：ledger 只在 U02/O04/R13/renderUI 完成后创建，prior=实际 completed；
  WAIT 只消费剩余，不减少/改写 prior；`combine` 后仍在共享上限。
- 错误/取消后回滚：pre-cancel 传播且无附件；构树后冲突异常使插入的 key 删除、
  reference+grant 全部归还、ledger 一致。
- 两个保留副本销毁前不释放：投影后 retained≥1、released=0；删除一份副本后仍不释放；
  两份副本处理后 `release_all` 精确回到 prior。
- 重复调用：第二次 `attached=0`、`deduplicated=1`、reservation=0，不重复计费。
- 未知依赖/线程复用：`multiple_incarnations` 且 `unknown_ns>0` 的记录输出 `partial`、
  `thread_lifetime=unknown`；缺记录不制造 context，计入 `unknown`。
- unit/global 身份隔离：两 ledger token 不同；unit token 在 global 上 release 不退款。
- 同帧其他机制并存、原根因/计数不变：只追加 detail key；删除该 key 后原 analysis 逐字节相等；
  cause 数、首根因、rank 不变；并发机制（第二个 cause）不被触碰。
- 保存恢复无重新调查：投影后重复投影幂等且输出逐字节稳定；该路径没有任何 QueryPort/查询入参。
- 非等待链 family（resource_limit）与无 admitted cause 的 finding 不投影。
- 首根因/10% 门槛/排序/计数：投影只遍历已 admitted 的 `native_frame_explanations`，
  不新增/替换 cause。

## 6. 未执行 / 边界（如实记录）

- 未做产品整库构建、未生成/替换默认 DLL、未加载旧 DLL、未改服务/部署/ACL/报告。
- 未运行控制器级真实原生端到端：真实 Trace 的 unit 执行→保存收据→global reduce→保存/恢复
  （需 A01 合入 patch 与注册后统一构建）；`prepared_not_run`。
- 未做进程级 allocation-failure 注入（私有 harness 的多窗口注入在测试脚手架里不稳定，
  不把其观测当模块结论）；回滚由确定性 mark/rollback、pre-cancel、post-attachment
  reference 冲突覆盖。`prepared_not_run`。
- 未测产品 RSS/USS、4000 Trace 效率、真实业务效果；本次只记录私有 TU harness 的局部资源。
- 跨源无公共时钟不连物理边：本包不新建物理边；context 仅沿用记录内已有引用/区间。
- 未做独立复验；作者测试不代替领航安排的独立验收。
- rev2 早期 `unit_supplementary_explanations.cpp` override、rev2 tests、其他 rev2 staging
  未合入本包；由 A00/A01 决定是保留作历史还是在新接点后废弃。

## 7. 停止与交付绑定

本 handoff 与 `outputs/external-cooperation/R12-WAIT-HOST/delivery.json` 由最后写入的
`writer-status.json` 绑定；写完即停，不派下一项，不改 root ledger。
