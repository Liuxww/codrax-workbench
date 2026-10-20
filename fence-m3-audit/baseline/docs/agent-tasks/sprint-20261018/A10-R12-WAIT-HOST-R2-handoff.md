# A10-R12-WAIT-HOST-R2 交接：有界预算、owner 绑定与公开调用生命周期返修

任务：`docs/agent-tasks/implementation-v2/deepseek-dispatch/R12-WAIT-HOST-R2.md`（定点返修）。
独占输出：`outputs/external-cooperation/R12-WAIT-HOST/rev2/`。本文件为该返修唯一独立 handoff。
原封版、独审、产品、候选3、冻结基线与其它 owner 只读。公共接缝只交精确 patch 与当前前像，
由 A01 串行组合合入；不整文件覆盖 O05/N01/JIT 等。

## 0. 施工前设计（先于实现写出，交 A00/A01 对齐）

### 0.1 公开签名与生命周期（WH-R02）

保留旧三参数入口的**真实默认拒绝**；新增一个显式受控 owner 重载（待 A00/A01 核准）：

```cpp
namespace perfsage::unit {
class RenderWaitHostLedger; // 新模块内定义

// 旧入口：没有 host，永不创建 ledger、永不附加等待链；返回 Value 不持有 token。
Value execute_unit(const Value& frozen_request,const ControlView&);

// 受控 owner 入口（待核准）：实现只在调用方给出 owner 槽时才创建 ledger；
// 成功后 wait_owner 持有 retained token，调用方必须让其存活到返回 Value 及其
// 边界序列化/引用副本全部销毁。空槽仍为 default deny。
Value execute_unit(const Value& frozen_request,const ControlView&,
    std::unique_ptr<RenderWaitHostLedger>& wait_owner);
}
```

- `analysis_unit_contract.h` 增加前向声明与重载声明（精确 patch）。
- `analysis_unit.cpp`：`execute_unit_impl(..., std::unique_ptr<RenderWaitHostLedger>*)`；
  旧入口传 `nullptr`，受控入口先 reset 槽再传 `&wait_owner`；CABI 走受控重载，
  `Output { unique_ptr ledger; string text; }` 逆序析构，文本先销毁再归还 token。
- 若 A00 不核准，三参数入口保持默认拒绝，WAIT-HOST 不进入公开路径；不用私有函数冒充。

### 0.2 有界工作集与预缴（WH-R01 / N03）

- 删除随 finding 增长的 `seen` 与无界身份拷贝；去重只存 **已附加/已存在** 的 ≤8 个
  身份视图（指向不可变输入），未命中/超宽路径 **零分配**。
- 同 `Value::at`/`map::find` 的 `std::string` 临时键也改为 `std::string_view` 线性查找
  （`get`/`find_view`/`erase_view`），保证失败清理路径本身不分配；这是 R2 实测发现的
  关键点：原 catch 的 `erase("render_wait_chain")` 会在注入下再次 `bad_alloc`，导致
  半成品残留。
- 固定容器：finding 指针 ≤67、detail 指针 ≤8、去重身份 ≤8、token 表类内固定 64 项
  （构造函数零堆分配），`max_entries` 不再外传。
- 显式遍历上限 `finding_limit=4096`、`cause_limit=4096`（形状上限，不是字节授权）；
  命中即 `capacity_limited=true`、`collection_complete=false`，保留 unknown。
- 投影开始、任何 scratch 分配之前，先按真实 `sizeof`/schema 预缴工作集上界
  （`reserve_working`）：引用文档树 + 序列化 + 固定容器 + 宿主对象审计值；
  不足即 `capacity_limited`、零附加、零分配。
- 引用文档 rows 直接 move 进文档；成本模型按“行对象 + 12 字段”计节点/entries，
  并计每个 key/value 的 NUL 与序列化；用实际峰值校验上界。

### 0.3 owner 身份（WH-R03）

- `project_render_wait_chains(..., owner_identity, host, ...)` 严格要求
  `owner_identity == host.identity().owner_identity`；不等即拒绝（零分配、不写引用、
  不改旧内容）。
- 引用文档显式区分 `owner_scope`（unit|reduce）、`owner_identity`（真实 ledger owner）、
  `reference_identity_scope`（unit_investigation_scope|global_reduction_scope）、
  `source_local_owner="unit_investigation_scope"`、`observation_identity_field`。
- 每行增加 `source_unit_identity(+status)`：unit 投影写本 unit；global 只沿用 finding
  已保存的 unit 引用，缺失写 unavailable；不把 global fingerprint 当 unit 身份。
- 不新增可伪造授权、不从保存 JSON 取 owner、不跨源连物理边。

## 1. 输入与 SHA（施工时实测）

| 输入 | SHA256 |
| --- | --- |
| 作者封版 `outputs/external-cooperation/R12-WAIT-HOST/delivery.json` | `d83f65289d94feeab7ac67a72aa54af8f916b72bb92adc679ad8e72c69f2989f` |
| 独审 `outputs/external-cooperation/G02-R12-WAIT-HOST-REVIEW/delivery.json` | `8adbd8f9dd5c300b094b9353f306d628d0948cf93354ec0b9782290506249924` |
| 独审 handoff `docs/agent-tasks/sprint-20261018/A16-R12-WAIT-HOST-review-handoff.md` | `d6d08bec05ca0983e3e098fefcd0ff4db7e71fc6182fe45991ce661117bc1c09` |

当前公共前像（R2 施工时）：
`native/analysis_unit.cpp 67d9a54e…`、`native/analysis_unit_contract.h ec3105b9…`、
`native/unit_population.cpp e6ca08ac…`、`src/perfsage/vnext/build_native.py 2bbf857d…`、
`pyproject.toml efe850f3…`；rev2 chain 前像 `unit_render_wait_chain.h 0bb185cf…`、
后像 `982521fe…`（来自封版，A01 首次合入；R2 不改其内容）。

## 2. 实际实现

### 2.1 新增/修改的字段、函数与单位

`rev2/staged/native/unit_render_wait_host.h/.cpp`：

- `RenderWaitHostIdentity{scope,owner_identity,attempt,kind,analysis_fingerprint}`；
  `scope`=unit|reduce，`kind`=trace|fence-gap|startup|global；字符串上限 256/64/256。
- `RenderWaitHostLedger : RenderWaitChainHostBudget`
  - `std::array<Entry,64> entries_`，构造零堆分配；`max_tokens()==64`。
  - `try_reserve(Cost,Grant)`：真实模型/布局校验 + 所有保留副本计费；原子 debit。
  - `reserve_working(EvidenceMemoryReservation)`：投影工作集预缴。
  - `static reference_upper()` / `projection_working_upper()`：无分配上界审计。
  - `mark/rollback/release_all`、`retain/release`（noexcept、无分配）、
    重算式 committed（非法/重复/异 ledger token 不漂移）。
  - 共享信封仍 `8 MiB derived / 256 KiB strings`；零 prior/超信封/坏身份拒绝。
- `project_render_wait_chains(analysis, references, owner_identity, host, control)`：
  - owner 严格相等；否则零分配返回。
  - 先 `reserve_working` 再分配；`std::array` 固定容器；无 `seen`/无身份拷贝。
  - `finding_limit=4096`、`cause_limit=4096`；命中 `capacity_limited`。
  - 只消费 `native_frame_work_facts.scenario_evidence.records` 已选记录；
    顶层 waiting tid=finding 线程，嵌套=worker 线程；深度 ≤3、每记录 ≤2 worker、
    record 访问预算 4096；不重跑求解/不查 Trace。
  - 只向已 admitted `native_frame_explanations[].investigation_detail` 追加
    `render_wait_chain`（rev2 schema 不变）；同记录去重；已存在不重复。
  - 引用文档 `render-wait-chain-refs/1`：19 个 header 字段 + 每行 12 字段；
    `records` 直接 move，`capacity_limited`/`examination_limit`/计数/`collection_complete`。
  - 异常/取消：`erase_view` 删除本次插入 key（无分配）+ `rollback(start)` + 原异常传播。
- `bind_render_wait_host(identity, completed, controlled_owner_slot)`：
  `false` 或零 prior/坏身份 → `nullptr`；`true` 且合法 → ledger。旧公开入口传 false。
- `project_global_render_wait_chains`：未改动的 4 参 reduce 后，用真实全局 completed
  预约重投影同一批已保存 facts；引用文档 `owner_scope=reduce`、
  `reference_identity_scope=global_reduction_scope`、`source_local_owner=unit_investigation_scope`；
  行内 `source_unit_identity` 只取 finding 已保存 unit 引用。

`rev2/staged/native/analysis_unit_contract.h`（patch）：
`class RenderWaitHostLedger;` + 受控 owner 重载声明。

`rev2/staged/native/analysis_unit.cpp`（patch）：
`execute_unit_impl` 指针槽；旧入口 `nullptr`；受控入口 reset+取址；WAIT 块仅在槽存在时
`bind_render_wait_host(...,true)`，成功后 move 进槽；CABI `Output` 持有 ledger，
`publish` 先序列化再 move ledger。

`rev2/staged/native/unit_population.cpp`（patch）：`reduce_receipts_with_wait_host`，
先原 4 参 reduce（UIRT 接缝已复制前过滤 unit 局部附件），再 v2 全局投影；返回
completed 与 ledger。

`rev2/staged/src/perfsage/vnext/build_native.py`、`rev2/staged/pyproject.toml`（patch）：
注册两 cpp/两 h。

`rev2/staged/incoming/unit_render_wait_chain.h/.cpp`：rev2 候选原样（含可移植断言 patch），
供 A01 首次合入；R2 不再改。

### 2.2 生命周期/异常回滚边界

- unit：M02/M03→U02→O04/R13→startup/renderUI 全部完成后才创建 ledger（prior=真实
  completed）；CABI `Output` 成员声明 ledger 在 text 之前，逆序析构先销毁文本再归还；
  `publish` 失败时 ledger 仍在 boundary 局部，栈展开晚于 Value 树。
- 公开受控 owner 重载：调用方槽持有 ledger；handoff/README 明确“必须存活到返回 Value
  及序列化/引用副本销毁”；未给槽即旧入口 default deny。
- 投影异常/取消：见 2.1 的 `erase_view`+rollback；R2 实测修复了“清理路径自己分配失败”
  导致半成品残留的问题。
- 全局：先未改动 reduce（复制前过滤），再用真实 global completed 投影；ledger 交回
  boundary 的同一 `Output`。

## 3. 精确接线与 patch（当前前像）

| 路径 | patch | old SHA256 | new SHA256 |
| --- | --- | --- | --- |
| `native/analysis_unit_contract.h` | `patches/native__analysis_unit_contract.h.patch` | `ec3105b9…` | 见 delivery |
| `native/analysis_unit.cpp` | `patches/native__analysis_unit.cpp.patch` | `67d9a54e…` | 见 delivery |
| `native/unit_population.cpp` | `patches/native__unit_population.cpp.patch` | `e6ca08ac…` | 见 delivery |
| `src/perfsage/vnext/build_native.py` | `patches/src__perfsage__vnext__build_native.py.patch` | `2bbf857d…` | 见 delivery |
| `pyproject.toml` | `patches/pyproject.toml.patch` | `efe850f3…` | 见 delivery |

5 个 patch 已由 `evidence/verify_patches.py` 从 `preimages/` 逐字节重放为 `staged/`
后像（5/5）。chain 头/后像作为 incoming 交付，不是 R2 新 patch。

## 4. 实际执行与结果

编译：`.toolchain/LLVM/bin/clang++.exe`（clang 22.1.7，MSVC 14.51 STL）。

1. **独审探针回放**：`staged/tests/independent_probe_r2.cpp` 相对独审
   `independent_probe.cpp` 只加一处观测保护（错 owner 现在不产生引用文档，原探针无条件
   `.at()` 会抛 `bad_variant_access`，不是模块缺陷；期望未放宽）。O3/-Werror 编译运行
   exit 0，13 行观测见 `evidence/observations-r2.json`：
   - 100/1000/10000/100000 未命中 findings：requested peak **0/0/0/0 B**（原
     9,832 / 96,232 / 960,232 / 11,040,248 B）；10k/100k `examined=4096`。
   - 1000 × 1024 observation：peak **0 B**（原 1,106,248 B）。
   - 满额 constructor / 满额 projection / 零 prior：**0 次分配**。
   - 错 owner：attached 0、ref_owner 空、root 保持；conflict rollback、partial 非因果、
     预取消、外 token、重复 release 保持。
2. **作者 harness**：2029 checks / 0 failures，O3/-Werror exit 0；覆盖 100k/1024/满额/
   工作集准入/实际峰值≤预约/1200 窗口分配失败注入/所有权与序列化失败/global 身份/
   重复调用/原 root/count 不变。
3. **只编译集成**：patched contract/analysis_unit/unit_population、新模块、候选各 exit 0
   （私有冻结产品头，非原生整链）。
4. **patch 回放**：5/5 逐字节一致。
5. 局部资源（私有 TU，合成 fixture，3 次）：6.9–8.5 s、peak WS ≈623 MB（主要是测试进程
   预建的 10 万 finding 输入；模块 requested peak 为 0/32 B 级，不是产品 RSS/UIS）。

覆盖矩阵（与独审项对应）：

| 项 | 结果 |
| --- | --- |
| WH-R01 | 未命中/超宽/满额/constructor 零分配；100k 有界 4096 且 `capacity_limited`；工作集先预缴；无随 finding 增长的容器/拷贝 |
| WH-R02 | 旧 `execute_unit` 真默认拒绝；受控 owner 重载+CABI Output 保持期；模块级生命周期与序列化失败实际测试；完整公开入口行为仍待 A01 统一构建 |
| WH-R03 | 严格 owner 相等；错 owner 零附加/零分配/零引用；unit/global 引用 scope 与 source-local owner 显式；global 不冒充 unit 身份 |
| WH-N02 | 1200 窗口分配失败注入：无半成品、debit 恢复、consistent；serialization failure 下 token 不在文本前释放 |
| WH-N03 | 12 字段行/行对象/NUL/序列化成本模型；实际峰值 ≤ 预缴；`max_entries` 编译期 64 |
| 保持项 | 零 prior 拒绝、partial 非因果、预取消、晚冲突 rollback、原 ref 不变、外 token/重复 release、原首因/顺序/计数/范围 |

## 5. 未完成与边界（prepared_not_run）

- 产品整库构建、默认/旧 DLL、服务/部署/ACL/报告、候选3 均未动。
- 真实 Trace 的 controller `execute→save→reduce→restore` 动态整链未跑（需 A01 合入
  后统一构建与独立验收）；作者只做最小 TU。
- 产品进程 RSS/UIS、4000 份效率、真实业务效果未测；局部资源仅私有 TU 数据。
- 公共受控 owner 重载/引用文档新字段待 A00/A01 核准；未核准时保持三参数默认拒绝。
- 未做独立复验；作者测试不代替领航安排。
- 独审需按 R2 结果更新解释（错 owner 无引用、100k 有界、未命中零分配）；本次回放只加
  错 owner 的观测保护，未修改探针期望或结论。

## 6. 停止

本文件与 `outputs/external-cooperation/R12-WAIT-HOST/rev2/delivery.json` 由最后写入的
`writer-status.json` 绑定；写完即停，原独审者复验。
