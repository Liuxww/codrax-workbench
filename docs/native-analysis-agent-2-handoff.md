# Agent 2 原生查询与调查交接

## 2026-10-16 远端丢帧任务 unexpected index 跟进

用户报告丢帧入口在 `native_unit.py:94` 抛出 `NativeUnitRejected: unexpected index`，
确认后面没有其他文字。本机没有该任务的 Trace/请求，现有输入尚未复现，不能据此
认定与 Binder work=2 注册拒绝相同，也不能只凭标准库错误文字认定具体 Value 字段。
Python 此行只转发 C++ 返回的错误；未在 Python 增加空结果、正常结果或求解回退。

`analysis_unit.cpp` 已补充 native 阶段上下文：找帧、观测身份、索引、测量、匹配、根因
调查、补充调查、群体验证、结果投影中的标准异常携带 `native unit stage=<stage>`，
保留原始错误原因和失败返回码。bad_variant_access 和 out_of_range 有明确类型标签；
bad_alloc 和取消仍按原专用类别透传，不能包装成普通拒绝。

验证使用 `outputs/unit-error-context/perfsage_intervals.dll`：全部 43 个生产 C++ 源文件
以 Clang C++17、`-O2 -Wall -Wextra -Werror` 构建，未链接旧 core 对象；构建时校验
原生源文件/头文件快照。后续阶段诊断调整仅重编 analysis_unit 并核验其余快照一致。
`tests/test_native_unit_error_context.py`、`tests/test_native_unit_sources_production.py`、
`tests/test_native_unit_boundary.py` 共 **20 passed**。新增真实 ABI 回归验证有效丢帧可以
产出等待上下文和已初始化 result 信封；错误配置会保留原因并显示 plan_scopes 阶段。
边界套件含受控 Python callable 测试，不把它当作真实数据或原生取消端到端验收。

**交给集成阶段的未决项：**真实任务这次 `unexpected index` 的具体根因仍未确定。
需要实际运行库更新后返回的 stage、原始错误及对应任务范围，或可复现的合成请求；
据此缩小到具体阶段/字段再修复。现有通过只证明本机合成路径和错误传递，不证明远端
真实问题已消失。此前 result 尚未创建时写入 kernel_wait_context 的问题当前已修复，
新增回归覆盖该结果投影顺序；不要把它无证据地套用为所有 unexpected index 的根因。

日期：2026-10-16

本文记录 Agent 2 已交付的局部实现、验证边界及需集成阶段继续处理的问题。它不是
迁移完成声明，也不改变 `production_ready=false`、冻结输出基线或现有 Python oracle。

## 本轮负责范围

Agent 2 修改范围为：

- `native/analysis_evidence.h/.cpp`
- `native/analysis_dependencies.h/.cpp`
- `native/unit_investigation.h/.cpp`
- `native/unit_verdict_projection.h/.cpp`
- `tests/native_analysis_unit_query_smoke.cpp`

未修改 `analysis_session.cpp`、生产 Python 入口、共享契约、事实存储、SYS 解码器、
其他 Agent 的源文件或构建清单。集成阶段需要的跨边界调整列在下文。

## 已完成的局部工作

- `make_scope_queries`、`measure_scopes`、`investigate_scopes` 已落在
  `native/unit_investigation.cpp`，查询结果持有原生紧凑列；查询对时间范围维持半开区间，
  来源查询索引按 Trace 事实存储复用，并在查询和证据构造中检查取消。
- 调查通过现有 frame、mechanism、supplementary、sleep dependency 和公共机制内核，
  没有在 Python 重新构造事实。配对差异查找已修复为按原始差异名称聚合，不再误用
  遮蔽的局部名称集合。
- 主线程 / RenderThread 联合调查已接入本地调查实现；按 postAndWait 工作责任转换，
  在具备精确关联证据时把工作交给 RenderThread，不把主线程等待再累加成 Render 工作。
  不完整关联继续保留为未知。
- `analysis_evidence.*` 提供紧凑 `IoSourceIndex`，只消费原生 `filemap_events` 中的
  `mm_filemap_add_to_page_cache` 点位，按发起线程及命中范围筛选，并把原始 `dev`、
  `ino_text` 投影到证据。即使没有路径映射，也可以形成 `dev <major:minor> ino <raw>`
  标签。此路径不依赖 Trace Streamer 的文件 IO/BIO 表；不要为本任务增加 Trace Streamer
  IO 表接线。
- 查询 smoke 的合成策略配置已补齐为帧投影要求的规范字段，scope observation 明确带有
  `observation_id`、`trace_id` 和 `investigation_plan`；IO 用例覆盖路径缺失时的 `dev/ino`
  输出。
- 依赖调查 continuation 保留剩余 frontier、观测身份、预算和取消结果；不足证据仍返回
  incomplete/unknown，不伪造支持、排除或反证。

## 验证结果与限制

- 清除临时调试输出后，Agent 2 五个 C++ 源文件及查询 smoke 使用 Clang C++17、
  `-O2 -Wall -Wextra -Werror` 全新编译，随后链接并运行
  `native_analysis_unit_query_smoke`，结果为 **native analysis unit query smoke tests passed**。
- 局部可执行文件为
  `outputs/agent2-validation/debug/native-analysis-unit-query-final.exe`。链接使用了工作区
  缓存的其余 native core 对象；这不是全仓 clean build，也不是生产目标的调用链验收。
- 此前混用本地旧对象运行曾出现 `std::bad_variant_access`。具体 `Value` 字段未确认；
  全新编译全部 Agent 2 对象及 smoke 后未复现，因此这次异常只记录为本地旧对象与新测试
  不一致造成的验证问题，不作为已定位的产品代码缺陷。集成阶段仍需在干净构建目录复核。
- 严格编译还发现 `analysis_evidence.cpp` 字符串比较警告，已改为 `std::string::compare`；
  修正后的全量局部编译和链接 smoke 通过。
- 使用独立构建的原生 SYS parser DLL 运行 `tests/test_sys_filemap.py`：**7 passed**。
  其中 `sys_filemap.extract` 通过 `perfsage_sys_filemap_scan` 调用 C++ 扫描器，验证
  filemap 事件顺序、原始十六进制 inode 格式、偏移、损坏输入和预算。测试还覆盖了
  Python 层把结果补入私有 SQLite 导出及查询投影；它没有证明原生 SYS 事实构建直接把
  scanner 结果写入 `facts::Store`，也不等同于 Agent 2 完整调查的端到端验证。
- 查询 smoke 仅覆盖合成输入和局部 query/investigate 接口；不能代替冻结 Python oracle 的
  字段级输出等价验收或生产 C++ 调用链验收。
- `tests/native_parallel_2_investigation.cpp` 通过当前独立语法检查，但尚未完成链接和行为运行。
  该文件不在 Agent 2 所有权内；集成阶段需将它和完整依赖 smoke 一起纳入最终构建及行为验收。
- 完整生产库尚未完成一次可用的集中构建和行为等价验收；没有证明生产 Python 入口已
  实际调用本模块，也没有证明冻结分析结果、启动 / Fence 字段或完整报告 schema 与旧
  oracle 等价。

## 交给集成阶段的问题

### 1. 复核 smoke 的干净构建稳定性

Agent 2 查询 smoke 已通过全新重编。首次失败发生于本地旧对象和新 smoke 混合链接；未能
确定具体 `Value` 字段，因此不把它误记为已定位的代码缺陷。集成阶段请在全新构建目录重跑
同一 smoke，确认 CMake/生产目标实际编入的源文件和这里的实现一致。

### 2. 保留大 inode 的精确身份直到调查投影

Agent 2 的 `EvidencePacket` 能在 `ino` 数值为空但 `ino_text` 存在时输出原始 inode 文本；
但解析/事实入库路径仍可能提前拒绝大于 `INT64_MAX` 的 inode：

- `native/fact_store.cpp` 的文本 `mm_filemap_add_to_page_cache` 路径把 `ino` 解析到
  `std::int64_t`。
- `native/unit_sources.cpp` 的原生事实导入在保存 `ino_text` 前也把 inode 收窄到有符号
  `I`，并拒绝超过 `INT64_MAX` 的值。

集成阶段应与事实/解析模块负责人协调：保留 `perfsage_sys_filemap_scan` 给出的 `uint64`
inode 原始位模式及格式化的十六进制 `ino_text`，把扫描结果直接接入原生事实存储；可选
有符号数值字段只在 `INT64_MAX` 范围内填写。`fact_store.cpp` 的文本事件 builder 同样应
避免把可保留的原始身份强制收窄为 `int64_t`。不能因数值字段溢出而丢弃该 IO 文件身份或
整个 Trace。测试需覆盖大于 `INT64_MAX` 的 inode 从原生 SYS 扫描、事实构建、持久化/恢复
到最终 `dev/ino` 证据的完整链路。不要把 scanner 的文件身份绕回 Python SQLite/Trace
Streamer 再导入 C++，也不要改成 Trace Streamer IO/BIO 表查询。

### 3. 完成业务投影与证据收据的等价性

当前 `project_frame` 已输出基础状态、机制、原因、运行函数、优先级、D 状态、IO、等待和
补充字段，但 Agent 2 全量契约仍未覆盖以下方面：

- 旧 Python 首根因的完整名称、顺序、详情、reason、候选影响和 evidence refs 字段等价；
- Fence 的 `window_calculations` 与启动的 `startup_calculations`、各分段和
  `execution_summary` 的原业务 schema；
- 每个机制真实的支持、反证、未检查、不适用和证据不足收据；收据范围、事实覆盖、预算、
  缺口及作用域身份必须准确；
- 普通帧、窗口、启动、操作和配对路径的联合线程工作责任与差异根因行为等价；
- 恢复、续查、取消和预算续接在真实整单元入口中的原语义。

`native/unit_investigation.cpp` 中的 `diagnostics.limitations` 仍是未完成门禁的显式记录。
集成 Agent 应按 `docs/agent-tasks/native-completion-agent-2.md`、共享 contract 和冻结
oracle 逐项验收，不得通过删除 limitation、写入固定 coverage 或静默使用 Python 回退来
标记完成。

### 4. 把 C++ filemap scanner 接入原生事实构建

`native/sys_decoder.cpp` 已导出窄接口 `perfsage_sys_filemap_scan` 并返回 C++
`SysFilemap` 数组；目前 `src/perfsage/sys_filemap.py` 消费该 ABI，再由 Python 将行补入
私有 SQLite supplement。Agent 2 的 `IoSourceIndex` 只读 `facts::Store` 中的
`filemap_events`，不会调用 Python，也不会读取 SQLite。集成阶段要把 scanner 结果在 C++
事实构建路径内转为 `filemap_events`，并确认其来源身份、原始 offset、`dev/ino_text`、
folio 页数、顺序、预算、取消和所有权均保留。Trace Streamer 没有本需求所需的 IO 文件
映射，不为它添加 IO/BIO 表查询或 fallback。

### 5. 在共享代码完成后做生产调用链构建

Agent 2 未拥有 `analysis_session.cpp`、`unit_sources.cpp`、`unit_scopes.cpp`、共享头文件、
构建配置或 Python 入口。本轮只验证了 Agent 2 模块的局部语法与 parser 的 filemap 行为；
未完成共享构建、安装态调用、全 schema 对照和实际业务报告测试。集成阶段需：

1. 核对 Agent 1/3 与控制器的接口、事实类型、生命周期及链接清单；
2. 一次构建最终候选原生库，并运行实际单元入口，而非只链接局部 smoke；
3. 对旧 oracle 执行冻结输出/字段级对照，所有差异须解释；
4. 单独验证包含 filemap IO 的真实或受控 SYS 输入、路径映射缺失、超范围 inode、半开
   区间边界、预算耗尽和取消；
5. 明确记录仍未实现的事实类型和输入格式，不把局部编译或 7 个 parser 测试报告成完整
   C++ 分析迁移完成。

### 6. 未覆盖或尚未证明的事实类型与输入格式

| 输入/事实 | 当前状态 | 集成阶段要补的验证 |
| --- | --- | --- |
| 原生内存 `facts::Store` 中的调度状态、函数调用、唤醒和点位 | Agent 2 query/investigate 接口读取这些紧凑事实；synthetic smoke 通过 | 用生产事实构建结果验证原始顺序、半开范围、缺失覆盖和时间精度 |
| 文本 Trace 的 `mm_filemap_add_to_page_cache` | Agent 2 IO 证据索引能消费 `filemap_events`；文本事实 builder 的 inode 仍有 signed `int64` 收窄风险 | 用无路径映射及大于 `INT64_MAX` 的 ino 验证到报告详情的 `dev/ino` |
| HarmonyOS SYS filemap 扫描 | `perfsage_sys_filemap_scan` C++ ABI 有独立 parser 测试；扫描结果尚未由原生事实构建直接写入 `facts::Store` | 将 scanner 输出原生接到 Store，保留顺序、原始 offset、uint64/raw inode、预算、取消及所有权 |
| Trace Streamer filemap/IO/BIO | 不作为本功能输入；用户确认 Trace Streamer 没有所需 IO 文件身份 | 不接其 IO/BIO 表，不用 Python SQLite 或 Trace Streamer 回退补事实 |
| Trace Streamer 或其他 Perfetto 导出格式的 filemap | 未证明能提供等价的 `dev/ino` 原始身份；当前 Agent 2 只查 Store 的 filemap 事实 | 明确标为 unavailable/unknown，或由集成阶段确认确有可靠原生事实源后再接入；不得伪造路径 |
| Startup/Fence/operation 的完整原始计算与输出字段 | 当前 query/investigate 局部输出不等于旧 Python 全量 schema | 按冻结 oracle 逐字段比较范围、计算、首根因、详情、统计及预算/恢复语义 |

除上述表格外，完整机制反证、逐机制证据收据和 native continuation 恢复也仍未完成生产入口验收；
缺失事实必须保留 unknown/insufficient，不能默认为没有该机制或已被排除。

## 最终状态

Agent 2 的局部查询/调查接口及 synthetic smoke 已编译、链接并通过；SYS filemap scanner
的独立 Python 包装测试也通过。原生 SYS 事实构建接线、完整旧输出等价、启动/Fence 原始
报告 schema、机制反证收据、生产入口链接和干净生产构建仍未完成。因此本模块不能切为生产
默认实现。请集成阶段优先处理第 2、4、5 节所列共享边界，并按第 3 节的输出契约补齐
行为验收；未完成项不能通过 Python 回退、固定 coverage 或删除 limitations 关闭。

## Integration follow-up: all four deliveries (2026-10-16)

### Later regression follow-up: Binder registration (2026-10-16)

`unit_investigation.cpp` 的线程注册报错 2 有一个可直接复现的原因：适配器按现有
function measurement 契约生成 Binder `work=2`，但 `trace_engine.cpp::register_thread`
仍拒绝 `work>1`。现已把注册校验对齐为 0/1/2，查询继续原样传递类型，非法值和非布尔
marker_complete 仍拒绝。注册失败日志补充 source_id、tid、函数数和状态位置。

集中重编 trace_engine、unit_investigation、unit_verdict_projection、analysis_evidence、
analysis_dependencies、unit_continuation、unit_json、fact_store、sys_decoder 和两个测试，
Clang C++17 `-O2 -Wall -Wextra -Werror` 通过。其余 core 对象使用工作区缓存，本次不声明
完成全仓 clean build。`tests/native_trace_work_registration.cpp` 验证独立/共享注册、
work 类型透传、非法值、原生 make_scope_queries 到实际测量；修改前在合法类型 2 注册
失败，修改后全部通过，包装层 inclusive 保留、exclusive 为零，子函数仍正常归因。

首次集中运行时，`tests/native_analysis_unit_query_smoke.cpp` 抛出 `bad variant access`
（退出 2）。仅替换回 Git HEAD 修改前的 trace_engine、其他对象完全相同时也报同错，
确认它与 Binder work=2 接受修复独立。随后共享工作区另一项修复移除了在尚未创建的
`finding.result` 上写 kernel_wait_context 的语句；本轮保留该修改并重编
unit_investigation（源 SHA256 E4049A2E84F9E09B78DBEF3F2D50CC05E660AC491BFCEF9A19A7161DB8EF1EAD，
编译前后校验一致）。最终 `registration.exe` 和 `query-smoke.exe` 均通过。
产物位于 `outputs/binder-work-registration/`；其中 `query-smoke-before.exe` 属于结果
投影修复前的历史复现，不代表当前代码。该综合 smoke 异常不再列为本轮未决项。

### Earlier combined-delivery notes

The source handoff and all four parallel deliveries have been inspected together.
The current controller calls execute_dependency_investigation and persists actual
per-observation receipts/eligible IDs; the delivery's earlier direct-call warning
is historical. Production build smoke targets now link the same native objects
for tasks 1–4, with no local ABI stubs.

The shared numeric filemap decoder is used directly by SYS fact construction and
the selective scanner. Original uint64 inode text/bit identity, dev, folio size,
byte offset and ordering survive facts and recovery. Official-export preparation
supplements filemap directly from the prepared original SYS; it does not depend on
Python SQLite supplementation. Optional signed inode is null above INT64_MAX.

Fence investigation now produces per-window contribution receipts for the native
population reducer. Only observed endpoint gaps provide a gap budget; incomplete
checks retain insufficient coverage. Existing fallback-found application frames
remain found, without fabricating presentation association. Exact contribution
and incomplete-evidence synthetic assertions are part of the unified tests.

Final build, production-path tests, output differences and timing/RSS results must
be read from the consolidated integration verification record, not inferred from
these implementation notes. The Python oracle remains explicit until parity is
accepted; no default silent fallback was added.
