# A17 交接：知识库（知库）

2026-10-18。本轮只执行 `K01`。没有自动开展 `R00`/`K02`，没有派发其它 Agent，没有改
advisor、RS2 专项文件、冻结基线或原台账。所有"已实现/已验证"表述都引用已有记录，
未在本轮复跑原生构建、真实 Trace 或 4000 份性能验收。

## K01：整理现有知识条目的可执行合同

### 认领与边界

- 认领：`src/perfsage/knowledge/knowledge_coverage_matrix.json`、
  `src/perfsage/knowledge/coverage_matrix.py`、`tests/test_knowledge_coverage_matrix.py`、
  本文。其余文件只读。
- 未改：`native/unit_optimization_advisor.*`、`native/unit_optimization_knowledge.*`、
  `native/unit_optimization_evidence.*`、`native/unit_resource_solution*`、
  `native/unit_list_solution.*`、`native/unit_io_solution.*`、`native/unit_image_solution.*`、
  `native/unit_buffer_solution.*`、`docs/agent-tasks/resource-solutions-rs2/**`、
  `docs/agent-tasks/sprint-20261018/ledger.json`、`pyproject.toml`、`MANIFEST.in`。
- 本轮新文件时间戳（`Get-ChildItem ... LastWriteTime` 核对）只有上述三个代码/数据文件；
  台账 `ledger.json` 本轮未写，收尾 SHA256
  `b0d59909910600a2285bbd249af2a5c278a633166a9b7c3d52cb2028578ac5fd`（K01 未参与其内容，
  如需与 A00 交付摘要比较请由 A00 核对）。
- 前置核对：读了 G00 实际产物（[A00-handoff.md](A00-handoff.md) 的 G00 节、
  [g00-design-map.md](g00-design-map.md)）、[README](../implementation-v2/README.md)、
  [priority-and-depth](../implementation-v2/priority-and-depth.md)、
  [work-items K01](../implementation-v2/work-items.md)、
  [design-addendum D05/D16](../implementation-v2/design-addendum.md)、
  [design-inventory](../implementation-v2/design-inventory.md)、
  [并发研究清单](../implementation-v2/research-parallel-checklist.md)。
  G00 的 `ready_tasks` 含 K01；U-KNOWLEDGE（A13 协调）只限制 C11 的资产登记与分页，
  不阻止 K01 先映射现有条目，本轮未依赖该未决接口。

### 局部实施设计

**数据与职责。** 矩阵是**数据**（`knowledge_coverage_matrix.json`，`knowledge-coverage-matrix/1`），
不是第二套知识库：它只登记"已存在什么、由谁产出、谁在消费、还缺哪一步"，机制判定仍完全由
现有 C++（`unit_supplementary_explanations`/`public_mechanisms`/`decision_projection`/
`unit_optimization_advisor`/`unit_optimization_evidence`）拥有。知识数据、静态审计与
只读投影属于 A17 的既有 Python 职责（同 `evolution/applicability.py`、
`knowledge_registry.py`），本轮**不新增**任何分析计算、原生 ABI、事实字段或缓存身份。

**稳定身份。**

- topic：`RP01`–`RP32` 沿用并发研究清单编号（固定），跨切面补充行用 `X-<NAME>`
  （`X-STAGE`、`X-L2-ADAPTER`、`X-KB-ORPHAN`、`X-ASSISTANT-KB`、`X-PATTERN-CATALOG`、
  `X-FOUNDATION`）。`X-` 行不是新研究专题，只登记清单未覆盖的机制/数据归属。
- gap：`GAP.<topic>.<slug>`，`slug` 描述**缺失条件**（如
  `GAP.RP26.ffrt-ready-terminal`）。gap 解决后改 `state`，不重排、不换键；新增缺口追加。
- 机制/配方/规则：沿用代码中的 canonical id（17 个规范机制、20 个配方、`rules[]`、
  AOSP work definitions、`work_rules[]`、公开 baseline 9 机制、identity 别名与两个
  代码内直接发射 id），不另造同义 id。

**覆盖轴（可机检）。** 每个"生产者 id"必须且只能属于三类之一：配方覆盖、阶段实测、
显式无配方（`uncovered_mechanisms`，含 reason 与 kind）。这正是"当前机制与来源全有归属"的
可计算形式：新增一个一级规则而不给配方/归属时，校验器会失败并指出缺归属的 id。

**校验器。** `perfsage.knowledge.coverage_matrix`：

- `load(root=None)` → dict；`matrix_path()`；`repo_root(start=None)`。
- `validate(root=None, matrix=None)` → `list[str]` 问题列表（空表示一致）。只读、只解析
  元数据；永不在分析路径上调用。
- `summary(matrix=None)` → 计数（供测试与交接核对）。
- 读取范围固定且有界（每文件 ≤2MiB）：矩阵本身、
  `native/unit_optimization_knowledge.cpp/.h`、`native/analysis_session.cpp`、
  `native/unit_supplementary_explanations.cpp`、`native/decision_projection.cpp`、
  `native/unit_optimization_evidence.cpp`、`native/public_mechanisms.cpp`、
  `src/perfsage/knowledge/public_mechanism_baseline.json`、
  `docs/architecture-v1/optimization-patterns.md`、`src/perfsage/knowledge/*.json` 列表，
  以及 topic 引用文档/代码路径的存在性 `stat`。不读 Trace、不读 `outputs/`。
- 异常：`CoverageError`（矩阵不可读/超界/schema 不符/锚点缺失）。`validate` 把差异收成
  问题列表而不是抛出，便于一次看到全部漂移。
- 关键校验项：知识 JSON 逐项登记且文件存在；消费者文件与符号存在；配方集合、mechanisms、
  patterns、gate、二级适配器集合与 C++ 实际一致；模式 id 必须在 86 模式目录中，目录消费
  状态必须仍为"仅文档"；公开 baseline 规范 JSON 摘要与 C++ 常量一致；知识修订与原生头一致；
  RP01–RP32 齐全且 topic/gap id 稳定；状态词表封闭；`unobservable_private` 必须有对应缺口；
  声明"已接线"必须指向配方或代码引用；canonical 机制必须有 topic 或显式无配方归属。

**为什么不是 C++。** K01 没有新增任何"从 Trace 事实到根因/动作"的判定；它校验的是
知识数据与代码清单的身份一致性。把这类静态审计塞进 C++ 会重复已有解析器职责，
也违反 AGENTS 的职责划分（输入接入/知识数据/审计留在 Python，计算与决策在 C++）。

### 矩阵内容

38 行：32 个研究专题 + 6 个跨切面归属行；75 个 gap（71 open、4 个设计边界）。
状态分布（`summary()` 实测）：

| 轴 | 分布 |
| --- | --- |
| research | studied 12 / partial 23 / unstudied 3 |
| observability | observable 32 / needs_capture 6 |
| analysis | implemented 25 / partial 3 / missing 10 |
| action | wired_solution 8 / wired_proposal 7 / by_design_stage_only 3 / missing 20 |
| verification | verified_by_recorded_check 9 / unverified 29 |

**内置清单（与代码逐项核对）。** 17 个规范机制；20 个配方（其中 6 个有二级证据适配器：
`rv_incremental`、`io_access`、`image_target_size`、`buffer_release`、`capture_disable`、
`forced_sync_disable`）；`rules[]` 17 条、AOSP work definitions 13 条、`work_rules` 13 条、
标签表、公开阶段 9 机制（7 个 `proposal_role=1` 被 advisor 显式排除，不做提案）、
86 个 P 模式、10 个助手主题、16 张方案卡、26 个知识 JSON、F01–F14。

**关键发现（都可复现，见检查命令）。**

1. **26 个可提案机制没有动作配方**（另有 `function_load`/`phase_function_load`/
   `rare_function_load` 3 个泛化负载按设计不配方）。含 `cpu_supply`、`sleep_dependency`、
   `interrupt_pressure`、`gc_completion_wait`、`json_parse`/`data_serialize`/`data_sort`/
   `compression`/`crypto`/`runtime_pause`、`network_dns`/`network_tls`/`network_processing`/
   `network_wait`、全部 `harmony_*` 绘制规则、`android_monitor_wait`、`android_rv_prefetch`、
   `shader_cache_cpu`。运行时这就是 advisor audit 里的 `reviewed_solution_knowledge_missing`；
   对应 `GAP.RP21.26-mechanisms-no-recipe`，输入给 RP21/S01/S03。
2. **14 个配方只有一级候选**：`OptimizationEvidence` 对它们返回
   `semantic_evidence_adapter_not_implemented`（`native/unit_optimization_evidence.cpp`）。
   `GAP.X-L2.14-recipes-without-adapter`，输入给 S01。
3. **9 个知识 JSON 无任何消费者**：`patterns.json`、`category_relations.json`、
   `expert_playbooks.json`、`deep_read_research.json`、`android16_aosp_mechanisms.json`、
   `android16_interventions.json`、`public_cases.json`、`kernel_caller_semantics.json`、
   `file_semantics.json`。另有 5 个仅被文档引用、2 个仅测试、4 个离线工具、1 个生成产物、
   4 个生产运行时、1 个消费者损坏（见下）。`GAP.X-KB.nine-orphan-artifacts`。
4. **`android16_aosp_expansion.json` 的唯一消费者是坏的**：`scripts/sync_aosp_android16_core.py`
   从 `perfsage.aosp_source_map` 导入 `load_android16_aosp_expansion`，但
   `src/perfsage/` 下没有该模块（`GAP.X-KB.broken-aosp-source-map-consumer`）。
5. **86 个 P 模式只在文档与配方字符串里**：没有任何代码解析
   `docs/architecture-v1/optimization-patterns.md`，也没有"模式→配方/机制"反向索引；
   本轮由校验器保证配方引用的 P-id 都真实存在（`GAP.X-PATTERN.doc-only-ids`）。
6. **方案卡与配方是两条平行知识轴**：`solution_patterns.json`（13 张）与
   `harmony_solution_patterns.json`（3 张）只被
   `workbench/performance_knowledge.py::knowledge_context` 用于对话检索，类别
   （`io_blocking`/`phase_high_load`/…）与 canonical 机制/配方没有机器可读关联；
   矩阵新增 `card_category_to_canonical` 维护该映射（`GAP.X-ASSISTANT.card-recipe-not-linked`，C11）。
7. **阶段实测不是动作**：`perfsage_public_mechanism_role(id)==1` 的 7 个机制在 advisor 中被
   显式排除，所以它们没有配方是**设计边界**而不是知识缺口（已用 `design_boundary` 标出，
   不与"待实现"混算）。

### 实际修改

| 文件 | 说明 | 交付 SHA256 |
| --- | --- | --- |
| `src/perfsage/knowledge/knowledge_coverage_matrix.json` | 覆盖矩阵数据（38 topic / 75 gap / 26 artifact / 全轴清单），80,983 字节 | `d36f7806c54e36220166fbd0b83735a49cd6d28e83136101f8dba8457d125b93` |
| `src/perfsage/knowledge/coverage_matrix.py` | 加载 + 静态交叉校验 + summary；读取有界，20,165 字节 | `bc3d4e0ce4e410d06f438bf4d57fc668b4366f4f6a05c3a6f0e772c67cf2834f` |
| `tests/test_knowledge_coverage_matrix.py` | 22 项：正向一致性与 20 个定向反例（内存副本，不改仓库），7,707 字节 | `8ee4b782bf307bf174c31c9f1dde6b950e855301f5c83a93e2e9bffbbe449c66` |

矩阵在本文写作前经过一次 gap 重命名（`GAP.RP21.29-…` → `GAP.RP21.26-…`，因为 29 个无配方
机制里有 3 个是泛化负载的设计边界），上表是重命名之后的最终值。

### 接口与版本

- 新 schema：`knowledge-coverage-matrix/1`；数据修订 `knowledge-coverage/1`（**不是**
  `optimization-knowledge/*`、不是事实缓存/ABI 版本）。
- 不改：`optimization-knowledge/4-resource-solutions`、
  `public-mechanisms/9-hitrace-envelope`（规范 JSON 摘要
  `abf1654d9f4e3770a99557cd35ae22e9254e19c474c34262b79d6f8c66d0f2d2`，文件字节摘要
  `146eec7c0028127ec68a94d08bfc9f90bea74da74ae74007e3392cbf864e2e57`）、
  request/1、reduce/1、perfsage-vnext-analysis/1、repair-proposal/1、事实缓存身份、原生 ABI。
- 不新增 Python→C++ 或 C++→Python 接口；矩阵只被 Python 知识与审计代码读取。

### 真实调用

- 现有生产调用链未变：`native_execution → native_unit → analysis_unit.cpp →
  unit_business/unit_investigation/unit_population → unit_optimization_advisor →
  unit_optimization_evidence → 专项方案`。矩阵**不在**该链上，也不应进入。
- 已接线：`tests/test_knowledge_coverage_matrix.py` 通过
  `perfsage.knowledge.coverage_matrix` 实际加载包内 JSON 并校验（import 路径与打包
  `package-data perfsage = knowledge/*.json` 一致）。
- 尚未接线：R00（派发研究包）、U01（取证合同）、K02（合入知识）、C11（知识查询）都还没有
  读取该矩阵的代码；矩阵的消费方式是 `load()`/`validate()`/`summary()` 加 `r00_dispatch_rule`、
  `u01_selection_rule`、每行 `u01: include|defer`、每个 gap 的 `next` 字段。这是**已知未接线**，
  不用"矩阵存在"冒充研究或实现完成。

### 实际检查

环境：Windows；项目维护解释器 `runtime/venv/Scripts/python.exe`（Python 3.12.14、
jsonschema 4.26.0）。命令均在仓库根目录。

```powershell
# 1) 覆盖矩阵与代码/知识清单一致（0 问题）
& 'runtime/venv/Scripts/python.exe' -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import coverage_matrix as m;print(len(m.validate()))"
# 2) 本人测试（22 passed）
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider
# 3) 相关既有测试（知识注册表/助手知识/IR 契约/架构盘点）
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_knowledge_registry.py tests/test_workbench_performance_knowledge.py tests/test_analysis_ir_contract.py tests/test_repository_architecture_inventory.py -q -p no:cacheprovider
```

结果：

1. `validate()` → **0** 个问题；`summary()` → 38 topic、75 gap（71 open）、20 recipe、
   26 artifact、9 stage、29 uncovered。
2. `tests/test_knowledge_coverage_matrix.py` → **22 passed（2.47 s）**。正向 2 项
   （全量一致、六类已记录 L2 归属）+ 20 个反例：未知状态、重复 topic、缺 RP32、删配方、
   配方机制漂移、配方模式漂移/未知模式、机制无归属、虚构机制、阶段机制被配方覆盖、
   生产数据无消费者、缺文件、消费者符号不存在、baseline 摘要变更、知识修订变更、gap kind
   非法、gap-topic 错配、声称已接线却无配方/引用、缺文档引用、矩阵不可读。反例全部用内存
   副本，不写仓库。
3. 相关既有测试：`tests/test_knowledge_registry.py` + `tests/test_workbench_performance_knowledge.py`
   + 本人测试合跑 **42 passed（3.07 s）**；`tests/test_analysis_ir_contract.py` 单独
   **16 passed（1.24 s）**；`tests/test_repository_architecture_inventory.py` 与该批同跑通过
   （含 `test_vnext_packaging` 的那次运行是 25 passed / 1 failed，唯一失败为下述打包声明缺口）。

**未计入通过的项（环境/归属，不是 K01 代码失败，也未改其期望）：**

- `tests/test_vnext_packaging.py::test_packaging_declares_entry_assets_and_native_sources`
  失败：`pyproject.toml` 的 `"share/perfsage/native"` 清单缺 9 个已有原生源
  （`unit_buffer_solution.cpp`、`unit_image_solution.cpp`、`unit_io_solution.cpp`、
  `unit_list_solution.cpp`、`unit_optimization_advisor.cpp`、`unit_optimization_evidence.cpp`、
  `unit_optimization_knowledge.cpp`、`unit_resource_solution.cpp`、
  `unit_source_verification.cpp`）。这是本轮之前就存在的打包声明缺口，属 A01/G01 构建与
  打包范围（K01 未改 `pyproject.toml`）。
- `tests/test_sprint_20261018_a00.py` 8 项通过、1 项 error：`pytest` 临时目录在 Windows
  沙箱下无法 `mkdir/listdir`（与 A00 handoff 记录的同类环境问题一致），非断言失败；
  K01 未改台账。
- 系统 `Anaconda python 3.8` 的 `jsonschema` 过旧，`test_analysis_ir_contract.py` 无法收集；
  换项目维护解释器后 16 项通过，属环境差异。

### 成本

- `validate()` 一次（load + 10 个有界元数据文件读取 + 包目录列举 + 文档存在性 `stat`）：
  本机 5 次重复取最小 **0.0569 s**（含矩阵自身读取；读取上限每文件 2 MiB）。
- 矩阵 JSON 80,983 字节，随 wheel 打包；运行时不加载，不进入分析热路径，不占 Trace 预算。
- 本轮未构建原生、未跑产品回归、真实 Trace 或 4000 份性能验收；因此不声明任何性能收益。

### 剩余项与归属

| 剩余项 | 归属 | 说明 |
| --- | --- | --- |
| 26 个机制无动作配方 | RP21 → S01/S03 | 每个机制需要 change target、before/after 与验证条件；矩阵已给 gap id 与 `next` |
| 14 个配方无二级证据适配器 | S01 | 需按配方给出证据合同，由 A05 提、A01/A02 确认 |
| 9 个孤儿知识 JSON + 1 个坏消费者 | A17（K02）/A01 | K02 决定保留（补消费者/标离线）或归档；`aosp_source_map` loader 归属需确认 |
| 86 模式目录无代码解析/反向索引 | A17（K02） | 若要做模式→配方索引，需先确认消费方（S01/K02） |
| 方案卡与配方未关联 | C11 | 矩阵已维护映射，C11 决定是否落到数据里 |
| R00/U01 尚未读取矩阵 | R00/U01 | `load()`/`rules` 字段已就绪；R00 派发前应先跑 `validate()` |
| 打包清单缺 9 个原生源 | A01（G01） | 本轮发现，未改 `pyproject.toml` |
| F14 三方框架覆盖未开始、419 个源码分块未研究 | R00/RP08 | 沿用 foundation plan 自述，不复制结论 |
| 响应慢范围（`interaction_latency`）未实现 | R14/C12/N02/P01 | 仅在 `GAP.RP32.*` 登记缺口；不声称已支持 |

### 交给 R00 / U01 的输入

- R00：按 `r00_dispatch_rule` 只派发 `research!=studied` 或存在 open 且非
  `design_boundary` 缺口的专题。当前实测 **36 个专题需要定向研究，2 个（`RP03`、`X-STAGE`）
  已 studied 且只有设计边界缺口，不得重读全部源码**。每个专题已给 `docs`、`code`、
  `mechanisms`、`rules`、`gaps[].missing/required_facts`、`owner`、`reviewer`。
- U01：按 `u01_selection_rule`，`action.state ∈ {wired_solution, wired_proposal}` 且
  `analysis.state ∈ {implemented, partial}` 的行可作为取证合同对象：当前
  **15 行 include**（`RP02 RP03 RP04 RP06 RP07 RP09 RP12 RP21 RP25 RP26 RP27 RP28 RP29
  X-STAGE X-L2-ADAPTER`），其余 23 行只登记事实与缺口，不生成动作；
  `by_design_stage_only` 只登记阶段事实，不得当动作。
- K02：合入研究结果时按 gap id 追加/关闭，不重排；新机制先补 `axes` 归属与消费者，
  再跑 `validate()`；未解决的缺口保持 open，不用文档更新代替实现。

**交接结论：** K01 只交付"现有条目到实际消费者的可执行映射 + 可机检一致性"，没有新增
分析能力、没有改共享内核、没有接线生产；`R00`、`U01`、`K02` 仍需各自派发。

## R00：冻结并发研究包并派发研究池

2026-10-18。本轮只执行 `R00`。没有派发其它 Agent 会话、没有调用模型、没有新建分布式任务；
研究仍由用户按 [research-parallel-checklist.md](../implementation-v2/research-parallel-checklist.md)
逐条建立会话。没有改产品源码、冻结基线或台账；台账变化交领航（A00）。

### 认领与前置核对

- 认领：`src/perfsage/knowledge/research_pool_index.json`、
  `src/perfsage/knowledge/research_pool.py`、`tests/test_research_pool_index.py`、
  `docs/agent-tasks/implementation-v2/research-pool/README.md`、
  `docs/agent-tasks/implementation-v2/research-deliveries/README.md`、
  `docs/agent-tasks/implementation-v2/research-reviews/README.md`、本文 R00 节。
- 为让 R00 索引有归属，在 K01 矩阵 `artifacts` 追加 1 行（`offline_tool`，
  消费者 `research_pool.py`）：artifact 26→27，矩阵摘要
  `d36f7806…` → `d95bbbd5aedc5c8eb5509f9896e55e7c4752a98d05bd998ece4bf71b7bdde24e`。
  K01 节里记录的旧摘要与 26 是**R00 之前**的状态，以此处为准。
- 前置核对：读了 G00 实际产物（[A00-handoff.md](A00-handoff.md) G00 节、
  [g00-design-map.md](g00-design-map.md)）与 K01 实际产物（本文 K01 节、覆盖矩阵及其校验器）；
  原台账 `A17.subtasks` 已登记 32 个 RP + 8 个 RG 及其 handoff 路径，但
  `research-deliveries/`、`research-reviews/` 目录当时不存在——本轮建立目录与规则。
  `ready_tasks` 仍是 `G01 G02 K01 M01 C10`（A00 尚未更新 K01/R00 交付），本轮不改台账。

### 局部实施设计

**职责。** R00 冻结"研究要什么"：问题、三类业务目标、固定来源与版本、既有结论、缺口、
读写边界、独立审查人、实现 owner、唯一产物路径。专题的问题与缺口**不复制** K01，
一律引用 K01 的 topic/gap id；R00 只补研究执行所需的来源与边界。它不派发运行时任务、
不写产品代码、不产生根因或方案。

**数据。** `research_pool_index.json`（`research-pool-index/1`、`research-pool/1`）包含：

- `business_objectives`：`jank`/`startup`/`interaction_latency`（只有这三类）。
- `prerequisites` + `frozen_at.k01_matrix_sha256`：绑定 G00/K01/清单与矩阵摘要。
- `source_catalog`（17）：每项 `id/repository/pin/pin_kind/paths/pinned_by/mirror`；
  `pin_kind` 为 `commit`/`tag`/`baseline_inventory`/`mirror`；`commit` 必须 40 位；
  有 `mirror` 的必须是真实存在的本地镜像（14 个镜像本轮逐个 `Test-Path` 核对存在）。
- `document_sources`（15）：官方/标准文档，只作语义参考，明确"不是版本证据"。
- `source_gaps`（10）：缺来源的精确输入（如 androidx.compose.ui 无 fixed commit、
  ability_runtime/window_manager 只有分支引用、MediaCodec/OkHttp/Chromium 未入目录、
  设备构建与设备内核事实不可公开取得），并绑定 `blocks` 专题。
- `review_groups`（8）：RG 名称/范围/4 个专题/唯一产物路径。
- `topics`（32）：`question`、`objectives`、`sources`+`documents`+`project_refs`、
  `existing{k01_refs, conclusion}`、`gaps`、`owner`、`reviewer`、`deliverable`、
  `checklist_anchor`；没有上游来源的 6 个专题（RP13/14/15/16/22/24）显式写 `no_upstream_source` 与原因。
- `dispatch_rules`（10 条）+ `handoff_rules`：写边界、只读边界、不复读、缺来源、
  去重、归并、滚动交接、设备事实禁用、处置词表（`needs_context`/`no_observable_rule`/
  `rejected_claims`/`implemented`）。

**子题。** 子题身份直接用 K01 的稳定 gap id：`subquestions()` 把每个缺口投影成
"问题=missing、required_facts、disposition_expected、next_task"。因此"专题可继续拆子题"
不需要新增编号体系；K02 追加缺口时专题自动多一个子题，R00 索引只需更新 `gaps` 列表并通过校验。

**代码。** `src/perfsage/knowledge/research_pool.py`：`repo_root/index_path/load/topic/
group_of/source/subquestions/boundary_for/dispatch_view/validate/summary`。
读取有界（每文件 ≤4 MiB）：索引、K01 矩阵、`native/unit_optimization_knowledge.cpp`
（仅用于定位仓库根）、来源镜像存在性、`project_refs`/文档存在性。异常 `PoolError`
（不可读/超界/schema 不符）。`validate` 把差异收成问题列表（含"专题无审查组""组覆盖不足"
这类结构错误），不抛给分析路径。`group_of` 仍保留（供 dispatch_view），但校验改为按
topic→groups 映射，避免单个数据错误中断整轮校验。

**为什么在 Python。** R00 只做知识/派发元数据与静态一致性校验，没有从 Trace 事实到根因/
动作的判定；与 K01 同属 A17 的知识层职责。没有新增 C++ ABI、事实字段、预算或缓存身份。

### 矩阵与冻结内容

- 32 专题：jank 26 个、startup 18 个、interaction_latency 16 个（可多目标）；
  66 个可派发缺口 = K01 中全部 RP 专题缺口（含 4 个 `by_design` 设计边界）。
- 来源：9 个 commit 固定（aosp-base/aosp-native/aosp-art/androidx-recyclerview/
  oh-graphic/oh-graphic-surface/oh-arkui/oh-ffrt/oh-ipc）、5 个锁基线清单
  （aosp-bionic/aosp-kernel/oh-runtime/oh-musl/oh-kernel，baseline_id
  `552a2b4dc75ac63014ffe7d7380c445055ea0dba0f19b3fe17df5967604edc74`）、
  1 个 tag（linux v6.6 参考，非设备内核）、2 个仅镜像（oh-hitrace/oh-smartperf，
  引用时必须冻结实际 commit/blob）。
- 8 个审查组与 4 专题一一对应，和 checklist 的 RG 分组、ledger 的 handoff 路径一致。

### 实际修改

| 文件 | 说明 | 交付 SHA256 |
| --- | --- | --- |
| `src/perfsage/knowledge/research_pool_index.json` | 冻结研究池（32 专题/8 组/17 来源/15 文档/10 来源缺口），51,308 字节 | `c09453d88cf7bc27858c2171a1b57c4d87f1e4978eb4ab1e877f57664cf35b21` |
| `src/perfsage/knowledge/research_pool.py` | 加载/校验/派发视图，19,210 字节 | `44b8c9f9a0c4db7f6a1aa59efddb008bd79ee695c78d046136e062a5a5fcce86` |
| `tests/test_research_pool_index.py` | 26 项（正向 6 + 20 反例），8,202 字节 | `2238e8bcbcd9ae05870100f368a67c5d9b8e32dbe364f4815b699724b9dddecd` |
| `docs/agent-tasks/implementation-v2/research-pool/README.md` | 导航 + 来源目录 + 32 专题表 + 规则，17,727 字节 | `8063cd45b5bacc902eea3257ff39149913c279f07dd197d86e2a860152daf1ec` |
| `docs/agent-tasks/implementation-v2/research-deliveries/README.md` | 研究产物命名/内容/写边界（建立位置） | `9def876aa155d4192d0b6efb6d16e6f8a1514054f2a5f2f6183aa9c92e729e4e` |
| `docs/agent-tasks/implementation-v2/research-reviews/README.md` | 审查产物两阶段/拒绝项/写边界（建立位置） | `f20886084366a7194423330e6006e2126495cbac96e19dfed5e2ad4f8d852d45` |
| `src/perfsage/knowledge/knowledge_coverage_matrix.json` | K01 矩阵追加 1 行 artifact 登记 R00 索引（26→27） | `d95bbbd5aedc5c8eb5509f9896e55e7c4752a98d05bd998ece4bf71b7bdde24e` |

未创建任何 `RPnn.*` 或 `RGx.*` 研究/审查文件——目录里只有规则说明，避免把"位置已建"写成
"研究已完成"。

### 接口与版本

- 新 schema：`research-pool-index/1`，数据修订 `research-pool/1`（不是分析、事实、缓存或 ABI 版本）。
- 复用 K01：`coverage_matrix.load()/MATRIX_FILE`；R00 校验 K01 摘要、topic/gap 存在性与
  "open 缺口不得漏派"。
- 不改：`optimization-knowledge/4-resource-solutions`、`public-mechanisms/9-hitrace-envelope`、
  request/1、reduce/1、repair-proposal/1、research-proposal-bundle/1（沿用清单既有合同）、
  事实缓存、原生 ABI、冻结输出。
- 不新增 Python→C++ 接口；进程内只有 Python 知识/派发元数据。

### 真实调用

- 已接线（进程内、可复跑）：`tests/test_research_pool_index.py` 通过
  `perfsage.knowledge.research_pool` 真实加载包内索引，调用
  `validate()`、`subquestions()`、`boundary_for()`、`dispatch_view()`、`summary()`；
  `dispatch_view(idx, k01.load(), 'RP26')` 实际输出
  `R00-RP26 / RG7 核系统 / owner A10 / 6 个来源 / 4 个子题 / 写入 2 个 RP26 路径 / 禁止项 6 条`。
- 现有生产分析链未变（`native_execution → native_unit → analysis_unit.cpp → 各 unit`）；
  研究池不在该链上，也不应进入。
- **未接线**：研究派发仍是人工按清单建会话；没有 Agent 调度器、模型调用或分布式任务。
  研究产物目录与审查目录的读取方在其诞生前不存在，本轮只建立位置与规则。

### 实际检查

环境：Windows；`runtime/venv/Scripts/python.exe`（Python 3.12.14）。仓库根目录执行。

```powershell
# 1) 研究池与 K01/来源/产物位置一致（0 问题）
& 'runtime/venv/Scripts/python.exe' -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import research_pool as p;print(len(p.validate()))"
# 2) 本人测试（26 passed）
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_research_pool_index.py -q -p no:cacheprovider
# 3) 与 K01/既有知识测试合跑（26+22+20 = 68 passed）
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py tests/test_knowledge_registry.py tests/test_workbench_performance_knowledge.py -q -p no:cacheprovider
```

结果：

1. `validate()` → **0** 个问题。`summary()` → 32 topic、8 组、17 来源、15 文档、10 来源缺口、
   66 可派发缺口、6 个无上游专题、目标分布 jank 26 / startup 18 / interaction_latency 16。
2. `tests/test_research_pool_index.py` → **26 passed（1.28 s）**。正向 6 项：与 K01/来源/交付
   位置一致、计数与目标分布、80 条产物路径唯一、`dispatch_view` 自洽、子题用稳定 gap id、
   已 studied 的设计边界专题不按复读派发、open 缺口全部派发。20 个反例：重复专题、缺专题、
   审查人不匹配、交付路径非规范、未知来源、commit 非 40 位、镜像不存在、项目引用缺失、
   未知 K01 缺口、open 缺口漏派、组不足 4 题、专题被多组覆盖、来源缺口绑定未知专题、
   冻结摘要变更、派发规则缺失、处置词表变更、目标越界、`k01_refs` 未知、索引不可读。
3. 与 K01/知识测试合跑 **68 passed（4.92 s）**；K01 矩阵在其自身新 artifact 行下仍 **0 问题**
   （`summary()['artifacts']=27`）。

**本轮发现但未改（归属他处）：**

- `docs/native-rs-transaction-selection.md` 在 architecture README 中被引用但**文件不存在**
  （A00 `reference-review.md` 记录的失效链接之一）。R00 侧已改用
  `docs/native-guest-rs-link-audit.md` + `render-pipeline-mixed-display.md`，不新建空文件。
- 台账 `ready_tasks` 仍为 `G01 G02 K01 M01 C10`，A00 需要登记 K01 已交付并放行 R00/后续；
  本轮未改 `ledger.json`。

### 成本

- `validate()` 一次（load 索引 + load K01 矩阵 + 17 个来源镜像与项目引用存在性检查）：
  5 次重复取最小 **0.0686 s**；`dispatch_view('RP26')` **0.0082 s**。
- 索引 51,308 字节，随 wheel 打包但运行时不加载；不进入分析热路径，不占 Trace 预算。
- 本轮未构建原生、未跑产品回归/真实 Trace/4000 份验收，不声明性能收益。

### 剩余项与归属

| 剩余项 | 归属 | 说明 |
| --- | --- | --- |
| 台账登记 K01 已交付、R00 放行 | A00（领航） | `ready_tasks` 与 `A17.subtasks` 状态需更新；本轮不改台账 |
| 10 个来源缺口 | A17 + 用户/构建方 | compose/ability/window/system-core/inputflinger/media/network/三方框架需固定 commit；设备构建与设备内核需授权提供 |
| 32 个研究产物 + 8 份审查尚未产生 | 用户派发 RP/RG 会话 | 位置与规则已就绪；无产物时不得写"已研究/已通过" |
| 派发执行器 | 不在本轮范围 | 仍人工建会话；不新增调度器/模型调用/分布式任务 |
| 研究池与 K01 的双向更新 | A17（K02） | K02 追加缺口后需更新 R00 `gaps` 并重跑校验；摘要漂移会被校验器拦下 |
| F14 三方框架覆盖未开始、419 个源码分块未研究 | RP08 / R00 后续 | 沿用 foundation plan 自述，不用"已冻结来源"冒充覆盖完成 |
| 响应慢范围（`interaction_latency`）未实现 | R14/C12/N02/P01 | R00 只在 RP32 派发证据缺口，不声称已支持 |
| 打包清单缺 9 个原生源（K01 已记录） | A01（G01） | R00 未改 `pyproject.toml`；研究池索引在 `knowledge/*.json` 覆盖内 |

### 给派发者的最小操作

1. 先跑 `validate()`；非 0 不派发（说明 K01/来源/位置已漂移）。
2. 按清单逐个建会话，把 `dispatch_view` 的输出（问题、目标、来源、子题、边界、审查人、
   产物路径）连同清单里对应 RP 的原文一起发出。
3. 研究产物只写 `research-deliveries/RPnn.md|json`；审查只写 `research-reviews/RGx.md|json`。
4. 单提案 accepted 即交 `owner` 实现，不等全组；`implemented` 必须绑定真实代码与独立正反例。

**交接结论：** R00 只交付"冻结的研究包 + 来源索引 + 可机检一致性 + 产物位置"，没有派发
运行、没有研究结论、没有改产品代码；`RP01–RP32` 研究与 `RG1–RG8` 审查仍需用户按清单派发，
之后由 K02 合入知识。

## RG1 第一批接收：15 项裁决登记与逐项交接

2026-10-18。本轮只做**接收登记与交接**：读取
`research-reviews/RG1.md`、`RG1.json` 与 `research-deliveries/RP01–RP04.*`，核对并登记
15 项裁决，不自动批准、不发布、不改产品代码，不修改 RG1 或作者的产物，不改台账。

### 核对结果

- 来源：RG1.json `review_rounds[0..3]`（RP03→RP02→RP01→RP04），`verification_addenda`
  含 15 项 bundle 一致性检查（`all_author_proposal_keys_covered_once=true`）。
- 计数核对：**15 项 = accepted 3 + revise 2 + needs_evidence 10**，与交接说明一致；
  我另用脚本从 RP01–RP04 作者 JSON 重算 `proposal_key` 集合（15 个），与裁决集合逐一相等，
  无遗漏/重复/多出。
- 3 项 accepted：`RP03.P01.preserve-stage-only`、`RP02.rs2-list-reuse.v1`、`RP04.P01`。
- 2 项 revise：`RP01.F01`、`RP04.P02`（分别退回 RP01、RP04）。
- 10 项 needs_evidence：RP03.P02/P03、RP02.view-effective-input/compose-phase-input/
  text-layout-key、RP01.F02/M01/O01、RP04.P03/P04。
- 边界核对：15 项全部 `product_approved=false`、`benefit_validated=false`；
  RG1 明确 accepted 只表示研究准入。本接收同样不声明实现、验收或收益。

### 作者产物版本（关键：revise 已出现 rev2，但未经复核）

- RG1 裁决针对的是四份产物的 **author_revision 1**（RG1.json 的 `author_revision` 字段）。
- 接收时实际观察：`RP02`、`RP03` 仍是 revision 1（未变）；`RP01` 已是 **revision 2**（5:30 写入）、
  `RP04` bundle 已是 **revision 2**（5:28 写入），都晚于 RG1 的 5:05 审查——作者显然已按两条
  revise 要求出了新版本。
- 因此本接收**只登记 revision 1 的裁决**：rev2 内容未被本接收认可，也未被 RG1 复核；
  两条 revise 仍是"已退回、待复核"，不能算已关闭。
- 接收记录固定了四份产物的 `json_sha256`/`md_sha256` 与 `reviewed_revision`/`observed_revision`。
  之后任何改动都会让 `validate()` 报 `author artifact changed since reception; RG re-review required`，
  强制更新接收记录或触发 RG 复核，**不会静默把新内容当已审**。
- A00 台账已在 5:37 更新（`ready_tasks` 含 `RP02`、`RP03`，不含 `RP01`/`RP04`），与本接收记录的状态一致；
  本接收不改台账，只登记归属。

### 登记位置与做法

- 数据：`src/perfsage/knowledge/research_pool_index.json` 新增 `review_reception`
  （`review-reception/1`，不升 `research-pool/1` 包冻结版本）：逐项 `decision/duplicate_of/
  kb_links/candidate_gap/engineering_evidence_outstanding/primary_owner/evidence_type/
  reception`，加 9 个去重组、2 条修订要求、1 个优先交接、2 个候选缺口。
- 代码：`research_pool.py` 新增 `receipts/receipt_decisions/dedupe_groups/revision_requests/
  priority_handoffs` 与 `_validate_reception`；校验裁决集合与作者 JSON 完全一致、
  计数、accepted 的 duplicate_of、needs_evidence 去重覆盖、组内单一主负责人、
  revise 必须有修订要求、优先级交接目标与 owner、候选缺口归属、审批/收益必须为 false。
- 测试：`tests/test_research_pool_index.py` 由 26 项增至 **44 项**（新增 18 项接收检查与反例）。
- **K01 覆盖矩阵未变**：3 项 accepted 都是既有知识/实现（列表二级、阶段边界、BR1 归还），
  K01 对应行与新缺口状态不改；accepted 不关闭任何缺口。2 个疑似新缺口只登记为
  `candidate_gap`，由 K02 决定是否写入 K01。

### accepted 三项：关联既有知识/实现，仍缺的工程证据

| 裁决 | 关联（duplicate_of） | K01 关联 | 仍缺的工程证据 | 主负责人 |
| --- | --- | --- | --- | --- |
| RP03.P01.preserve-stage-only | `K01:aosp_render_sync_wait`、`K01:aosp_render_state_sync` | `GAP.RP03.stage-no-action`（by_design） | 当前构建真实路径回归（本次未运行）；设备/GPU 观测与收益未验证 | A10 |
| RP02.rs2-list-reuse.v1 | `K01:rv_incremental`、`RS2:list-update-contract/2` | `GAP.RP02.compose-no-recipe`、`traversal-no-l2-adapter`、`text-reuse-no-l2-adapter` | 应用观察者语义/自动采集/设备映射；RS2 历史报告标题失败与三个 adapter 缺口不因准入通过；真实收益未验证 | A10 |
| RP04.P01 | `K01:bufferqueue_wait`、`K01:buffer_release`、`BR1:native-buffer-release-solution.md` | `GAP.RP04.multi-output-association`、`queue-layer-fence-identity` | 当前构建/运行态与设备资源效果未验证（Trace 不能自证外部资源效果）；普通 AOSP slot 缺成功同队列帧代次 | A10 |

这三项**不新增实现**、不重开发、不写收益；只作为"已有能力足够"的研究证据。

### revise 两项：退回 RP01 / RP04 的修订要求

**RP01.F01（退回 RP01「探帧前」）**

1. 补结构化 `observable_edges`：发射→采集保留→原生适配→消费者，逐边标
   `source-only`/`observed`/`unknown`。
2. 把 `representative_input`（被选中的 FrameInfo ID）与 `consumed_inputs`（该帧全部实际输入）
   分域，各自证据与 unknown；不得用一个选中 ID 枚举全部消费输入。
3. `InputEventAssigner`/`ViewFrameInfo`/ID 语义要能独立复核正文（本轮 S09–S11 固定 Git 超时未复核，
   不得用作者摘录代替原文）。
4. 原始 B/E、S/F 位型与 32 位边界/冲突夹具走正式消费者；帧归属与呈现分开
   （不得用 MOVE 序号证明物理帧身份、不得用异步完成证明呈现）。
5. 复用 `input_input_handler` 与 `existing:event_frame_identity_consumer`，但不得把现有消费者
   说成已接通。
   `close_when`：五项均有可引用位置，或明确标注不可得并相应降级；修订后 revision 递增重交 RG1。

**RP04.P02（退回 RP04「探合成」）**

1. 先明确支持的队列分配器域与替换契约，再判断是否构成受支持输入缺陷
   （固定工厂是正 PID 左移 32 位 + 计数器，本轮无高位触发证明）。
2. 审计 `queue_id` 全部消费者与保存恢复（JSON/JS/Python/持久化），尤其 `>2^53` 且仍 `≤INT64_MAX`。
3. 选定有效性/身份表示与显式兼容方案，不得静默改数值/字符串形状；原 signed 域逐项对照。
4. 补原始上界夹具、低域等价、真实原生构建与解析/索引成本；设备高边界/越界/异宿主/错代次留 owner。
   `close_when`：支持域与兼容方案先固定，再给局部修复或明确判定为设计约束；修订后重交 RG1。

### needs_evidence 十项：按机制+缺条件+版本域+事实能力去重与单一主负责人

9 个去重组覆盖 10 项（组内共享同一机制/缺失条件/版本域/事实能力与同一主负责人）：

| 去重组 | 成员 | 机制 | 缺条件（K01/候选） | 版本域 | 事实能力 | 证据类型 | 主负责人 | 下一任务 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DEDUPE.stage-production-context | RP03.P02 | 阶段上下文接线 | `GAP.RP03.production-stage-context`（候选） | AOSP base 99b01a65 + public-mechanisms/9 | frame_links/android_frame_scope/main=scope.tid | 原生行为验证 | **A10** | U01 |
| DEDUPE.consumer-constrained-work-shift | RP03.P03、RP01.O01 | 阶段/输入消费者移位 | `GAP.RP21.upstream-reference-not-site`、`GAP.RP03.stage-no-action`、`GAP.RP01.input-occurrence-identity` | AOSP base 99b01a65 | work 实例+ready/consumer 边+change_site | 方案条件 | **A05** | S03 |
| DEDUPE.compose-phase-input | RP02.compose-phase-input.v1 | Compose 阶段/输入 | `GAP.RP02.compose-no-recipe` | androidx support edd8bafb（APK 映射未知） | SnapshotStateObserver/Delegate 采集边+scope/state | 原始来源补证 | **A10** | R12 |
| DEDUPE.view-effective-input | RP02.view-effective-input.v1 | 重复遍历/同有效输入 | `GAP.RP02.traversal-no-l2-adapter`、`GAP.RP17.cross-frame-session-identity` | AOSP base 99b01a65 | 失效发射+setter guard+同输入身份 | 原始来源补证 | **A10** | U02 |
| DEDUPE.text-layout-key | RP02.text-layout-key.v1 | 文本布局复用 | `GAP.RP02.text-reuse-no-l2-adapter` | AOSP base 99b01a65（StaticLayout） | 参数闭包+前像+窄校验语法 | 方案条件 | **A05** | S01 |
| DEDUPE.input-send-due-dispatch | RP01.F02 | 输入分段 | `GAP.RP01.enqueue-ready-dispatch` | AOSP base 99b01a65 | 公开 flow/args/track schema+队列/进程代次 | 原始来源补证 | **A10** | R12 |
| DEDUPE.pre-frame-relation | RP01.M01 | 帧前关系投影 | `GAP.RP01.pre-frame-causal` | AOSP base 99b01a65 + 补充解释 | 消息实例+发布/eligible 下界+占用重叠 | 原始来源补证 | **A10** | U02 |
| DEDUPE.multi-output-present-fence | RP04.P03 | 逐输出呈现/Fence | `GAP.RP04.multi-output-association`、`queue-layer-fence-identity` | aosp-native 2827a4a1 + oh-graphic 0fa4396a | 每输出 Fence 图+queue/layer/output 代次 | 原始来源补证 | **A10** | U01 |
| DEDUPE.predecessor-backlog | RP04.P04 | 前驱积压 | `GAP.RP18.short-burst-counterexample`、`GAP.RP04.predecessor-backlog-bridge`（候选） | oh-graphic 0fa4396a / aosp-native 2827a4a1 | 前驱代次→work/frame 桥+占用/就绪 | 跨帧证据 | **A06** | O04 |

依赖关系（不是重复）：`RP01.M01` 需要 `RP01.F02` 的导出字段事实；`RP02.view-effective-input`
与 RP17 共享同有效输入身份合同；`RP04.P04` 与 RP18/O04 是同一积压机制的不同范围，
按去重组交接给 A06，不做第二次实现。

### 优先交接：RP03.P02 生产阶段上下文疑点 → 绘研 A10

按交接要求，先证实再改代码：

1. **同源码摘要构建**：用与当前源码一致的摘要构建候选库，记录源码/依赖/产物摘要与保存路径。
2. **原始合成输入**：以原始合成 atrace/sched（不手造最终 facts）覆盖正例、反例、缺调度、低贡献、无缺口。
3. **正式 native_unit**：经 `vnext/native_execution` 入口执行，不是单元测试或自造 facts。
4. **保存读回**：结果落盘后读回确认，附独立阶段预期量（不引用作者或审查给出的期望值）。
5. 附带检查：责任分区是否已去掉主线程 Sleep、单补身份是否足够；三入口（普通帧/Fence/启动）、
   预算/取消/恢复；不放宽唯一帧/线程身份门禁；不重复扫描或新开子预算。
6. 未证实前**不修改代码**；未证实则关闭疑点并只保留现有阶段事实。

状态：`awaiting_owner_ack`。本交接通过本文与 RG1 产物呈交，**未声称收件人已确认**。

### 台账与所有权

- 未改 `ledger.json`、RG1 产物、RP01–RP04 产物、产品源码、冻结基线。
- 台账需要 A00 记录：K01 已交付、R00 已交付、RG1 第一批已登记（含 15 项裁决、
  待办归属：A10 8 项＝需证 6 + 修订 2、A05 3 项、A06 1 项）；并决定 2 个候选缺口是否写入 K01（K02）。
- 未自动批准、未发布、未标收益；RG1 的 `accepted` 只进了研究准入登记。

### 实际检查

```powershell
# 研究池 + 接收登记一致（0 问题）
& 'runtime/venv/Scripts/python.exe' -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import research_pool as p;print(len(p.validate()))"
# 本人测试（44 passed）
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_research_pool_index.py -q -p no:cacheprovider
# 与 K01/知识测试合跑
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py tests/test_knowledge_registry.py tests/test_workbench_performance_knowledge.py -q -p no:cacheprovider
```

结果：`validate()` → **0** 问题；`tests/test_research_pool_index.py` → **48 passed（5.57 s）**；
`summary()` → 1 个接收批次、15 项裁决（3/2/10）、9 个去重组、2 条修订要求、1 个优先交接。
接收校验同时重算作者 `proposal_key` 集合并要求与裁决集合完全一致，防止漏登/多登；
并核对四份作者产物的固定 SHA256 与 revision 漂移说明。

### 剩余项

| 剩余项 | 归属 | 说明 |
| --- | --- | --- |
| RP01.F01、RP04.P02 修订重交 | RP01/RP04 研究者 → RG1 | 修订要求已列出；作者已出 rev2（RP01 5:30、RP04 5:28），**未经 RG1 复核**，本轮不代改作者产物、不认可 rev2 |
| RP03.P02 生产阶段上下文证实 | A10（绘研） | 六步验证 + 不改代码直到证实；状态待确认 |
| 8 项来源/动作证据 | A10/A05 按去重组 | 各组已有单一主负责人与下一任务 |
| RP04.P04 前驱积压 | A06 | 与 RP18/O04 去重，按跨帧证据推进 |
| 2 个候选缺口 | K02（A17） | `GAP.RP03.production-stage-context`、`GAP.RP04.predecessor-backlog-bridge` 是否写入 K01 |
| 台账登记 | A00（领航） | K01/R00/RG1 接收与 5 项待办归属 |
| 其余 RG（RG2–RG8） | 用户派发 | 不等待其它组完成，本批已独立登记 |

**接收结论：** RG1 第一批 15 项裁决已核对并登记（3 accepted 关联既有能力、2 项退回修订、
10 项去重后指定单一主负责人），RP03.P02 已优先交 A10 并明确"未证实不改代码"；
未自动批准/发布，未改他人文件与台账，`U01`/`K02` 仍需各自派发。

## K02 成熟子集：RG1/RG2 不可变研究准入登记（2026-10-18）

### 局部实施设计与边界

只接收已经独立审查的 RG1 原15项、RP01/RP04 两项 revision2、RG2 的15项。
研究者的 RP01–RP32 首轮任务由用户手动派发，本次不修改作者产物、不重建首轮包，
不启动其余研究，也不将本子集标为整个 K02 完成。原 `research_pool_index.json`、
`knowledge_coverage_matrix.json` 文件与原 `dispatch_view` / `receipt_decisions` 保持不变。

Python 在这里仅负责有界知识元数据、固定版本登记、持久化与读取；不判断 Trace，
不新增根因规则，不改 C++、RS2、配方、报告、助手、台账或冻结基线。

新增 `reviewed_research.py` 的 `load/validate/append_batch/register_batch/query`：
`reviewed-research-intake/1` 独立保存历史批次与规范内容 SHA256；`register_batch`
显式引用 previous，不设置全局 latest 指针，临时文件 fsync 后以同目录独占硬链接
原子发布内容地址。相同批次/修订同正文幂等；异正文先拒绝，旧修订不可追加覆盖新修订。
并发分支各自返回快照路径，只有显式追加才能形成合并快照，不声称已经合并全局最新。
异常使用 `ReviewIntakeError`，损坏、超限、未知状态和身份冲突不会变成空结果或成功。

`research_pool.reviewed_decisions(root=None, owner=None, decision=None, latest=True,
snapshot=None)` 是现有研究池的真实查询接点，委托上述 loader。返回
`reviewed-research-query/1` 信封：固定 `snapshot_id/revision`、投影 `filters`、
筛选后条目数 `total` 与完整 `decisions`。`latest` 仅取指定快照内部的最后显式修订，
不读取磁盘上的“最新”研究。读取限制 1MiB/256 条元数据；本批32条历史事件足够，
不增加分页或插件框架。包内 JSON 沿已有 `knowledge/*.json` 打包，不另改发布配置。

逐条字段绑定 `proposal_key/topic/owner/author_revision/author_bindings/review_bindings`，
原裁决 `accepted/revise/needs_evidence/rejected` 映射独立 `research_state`；
accepted 仅映射 `research_accepted`，`implementation_state=not_assessed`、
`native_validation=not_run`、`release_approved=false`、`benefit=null` 分开。
`accepted_scope/not_admitted/missing_evidence/consumer_refs/contract_gaps/next_action`
保留审查准许的有限子集、缺事实与精确现有/拟议消费点，不把整提案转为可实施。
机制、缺条件、版本域、事实能力四维形成 `dedupe_key`；仅完整四维相同才去重，
框架名称相近、阶段重叠或已有代码不能充当重复判断或原生验收。

`verify_bindings(snapshot, root)` 仅显式核对当前工作区，历史作者摘要漂移标
`historical_or_changed`，缺失标 `unavailable`，不会改写旧收据。普通查询不追读
作者正文，也不自动重新解释旧裁决。原 RP01/RP04 rev1 实际摘要保留；rev2另记。

### 当前资产与实际消费者

包内资产 `src/perfsage/knowledge/reviewed_research_intake.json` 固定快照：
`78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15`，revision=3。
32 是**历史裁决事件数**，不是32个专题已经研究/审查完成；当前仅覆盖 RP01–RP08。
当前30个 proposal：13项研究准入、17项缺证；RG1原3项只复用既有能力；
RP01.F01 / RP04.P02 的 rev2 仍 needs_evidence，full-uint64 域未证明。

真实保存恢复收据在 `outputs/sprint-20261018-a17/reviewed-intake/snapshots/`，
每批通过 `register_batch` 保存并从实际文件 `load/query` 读回，与包内快照逐值相等。
`query-all.json/query-latest.json` 为实际查询结果，不是另一份任务进度表。
A00 已核准窄查询返回及不可变分支语义，按该查询继续派发；本次不修改全局台账。

工程检查结果及最终摘要在本节后续追加，不以资产生成或本说明代替验收。

### 集中检查与交付结果

- 已完成。新增 `coverage_matrix.artifacts(matrix=None, root=None)` 静态补充登记视图，
  修订为 `reviewed-research-intake/1`，由 `validate/summary` 实际消费。
  原 `load()` 返回原始矩阵，矩阵/池索引 SHA 均不变；补充资产仍按精确路径、
  实际消费者、重复声明与不存在文件检查，扫描到文件不等于自动登记。
- 17个新测试、48个原研究池测试、22个原覆盖矩阵测试，合计 **87 passed，6.59s**。
  覆盖真实loader/query往返、相同review重放、同ID异正文原子拒绝、修订追加保留历史、
  并发显式分支、未知/缺事实不变零或已实施、rejected裁决保存、非法状态/损坏快照拒绝。
- `final-check.json`：两份冻结JSON逐字节不变；移除唯一新增查询函数后，
  `research_pool.py` 摘要精确还原原始 `113f6632a2e4759ed37b86bf1174a75625f1d97bc95c1eb04b5262825d88cefd`。
  通过同一原实现分别计算32个 `dispatch_view` 并逐项相等，旧15项接收查询相等。
  全部32包规范摘要为 `abc7e5dacda12c95637ffbad50267147585e36a20d2cf984205e92f05d74faf1`。
  当前 K01 / R00 validate 均返回空问题列表，原冻结基线未改。
- 实际元数据开销：资产131636 bytes，完整查询100次合计1.4884962s，
  每次约14.885ms；这是本机有界知识读取成本，不是原生分析或4000份Trace吞吐。
  本任务不改计算代码，不需/不声称完成原生行为验收。
- `verify_bindings` 实际检查中仅4个原作者rev1摘要与当前rev2正文不同，
  均为 RP01/RP04 的 MD/JSON；历史绑定保留，当前review与当前作者绑定匹配。
- 首次沙箱运行出现已知 WinError 5 临时目录ACL错误，未计通过。
  当前用户首次完整运行85 passed/1 failed，准确拦住新知识资产未登记；
  经上述补充登记视图修正后，同样三个测试文件在独占目录集中重跑87通过。
  未修改ACL、测试预期或冻结基线来消除失败。

可复现命令（只读查询不需要真实Trace）：

```powershell
runtime/venv/Scripts/python.exe -m pytest tests/test_reviewed_research_intake.py tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a17/reviewed-intake/pytest-user-2 --junitxml outputs/sprint-20261018-a17/reviewed-intake/pytest-user-2.xml
runtime/venv/Scripts/python.exe -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import research_pool; q=research_pool.reviewed_decisions(owner='A10',decision='accepted');print(q['snapshot_id'],q['revision'],q['total'])"
```

结果与独占资产目录：`outputs/sprint-20261018-a17/reviewed-intake/`，包括
`pytest-user-2.log/.xml`、`final-check.json`、`binding-check.json`、
`query-all.json`、`query-latest.json`、三份内容地址快照、源/审查摘要的 `delivery.json`。
旧失败日志仍保留。元数据读写不会加载或激活线上规则，也不会重读Trace。
本仓运行环境没有安装 `perfsage`，直接无源码路径的 `python -c` 得到
`ModuleNotFoundError`；上面的显式 `src` 查询与 pytest 的既有 pythonpath 配置才是
本轮已验证入口，不声称已经完成安装态或控制台端到端接线。

### 未完成与后续责任

本任务完成的是 K02 已审成熟子集的登记/保存/恢复/查询，不关闭整个 K02。
后续工程由 A00 查询固定快照后按唯一owner派发，未在此自动实施：

- A10/A01：U-WORK、有限源/采集/typed refs合同；RP01代表输入与全消费集合仍分域。
- A10/A01/A02/A07：RP04.P02有符号域精确身份增量的合同/保存/报告，完整uint64另行论证。
- A10/A05：RP07连续性反例真实native重放、逐配方纯OH准入；不扩大平台总白名单。
- A10/A01：Flutter本地UI/Raster完整帧号与attempt，RNOH/ArkWeb仅有限阶段事实，缺桥未知。
- A05/A06：受约束工作移位、重复工作、前驱积压和具体动作；不重复BR1或旧stage规则。
- A16及各实现owner：原始合成输入→真实native→保存读回、预算/取消/恢复和局部成本，
  现有研究准入不替代这些验收；设备兼容与实际业务收益交用户。
- A00负责台账与公共合同/UML接续。本次未改ledger、公共契约、服务或默认库，
  未部署、重启、打开报告、读取私密Trace或自动开展下一任务。

## K02 接续：RG3 / RG4 不可变研究准入登记（2026-10-18）

### 实施设计、所有权与既有契约复用

仅接收已完成独立审查的 RG3 24 项、RG4 33 项，不重复首轮 RP09–RP16 研究，
不修改作者或裁决、不更改原始32个派发包、池索引及覆盖矩阵。A00 已核准下述
窄语义增量；本任务不修改总台账、公共契约、UML、RS2、分析规则或原生库。

沿既有 `reviewed_research.register_batch(directory, batch, previous=None)` 真实保存：
显式 previous 为原 RG1/RG2 revision3，先追加 RG3、再显式引用其结果追加 RG4。
同批次/修订重复登记返回同一内容地址；异正文在落盘前拒绝。两份新内容地址资产
保存在本任务 `outputs/sprint-20261018-a17/rg34-intake/snapshots/`，包内默认资产
更新到 revision5。原前三批逐值完全相等，未覆盖原批次/修订与裁决历史。

既有 `load(path=None)` / `query(snapshot=None, *, owner=None, decision=None,
latest=True)` 增加**固定ID**读取：仅64位小写十六进制 `str` 解释为内容ID。
它只验证当前包内资产后，在其 append-only 批次前缀中按原规范 SHA256 查找。
每个候选前缀借用批次，不逐前缀 deepcopy；只在验证 seal 与匹配返回时复制。
没有匹配时报 `ReviewIntakeError('unknown fixed review snapshot id: ...')`，
不会返回空集、扫描磁盘最新项或猜测分支。显式 `Path`（即使文件名是64位摘要）
和 dict 仍维持原路径/值行为；不在当前前缀中的并发分支须传原内容文件路径。
`None` 仍读取包内固定默认，不引入可变 latest 指针。1MiB / 256事件硬限不变。

`research_pool.reviewed_decisions(...)` 原签名及委托实现完全复用，未新增第二查询层。
研究元数据格式仍 `reviewed-research-intake/1`、查询格式仍
`reviewed-research-query/1`，不是事实、分析缓存、ABI 或在线规则版本变化。

原校验要求所有裁决 `accepted_scope` 为真，不能忠实保存 RG3/RG4 的 null/空串。
本轮仅修正该项：字段必须存在，只有 accepted 必须非空；revise / needs_evidence /
rejected 保留审查原值。其余必填、状态隔离、身份、字节/记录上限不放松。
新测试验证 accepted 空值拒绝、非 accepted 原值逐项保存、缺字段及缺 not_admitted
仍拒绝，不用虚构“准入范围”填充未知。

### 实际输入、产物与查询接线

- RG3 `.md/.json`、独立 `final-check` 与 A00 收件中 JSON SHA 均实际核对；
  8份作者绑定及 proposal-key 集合完全一致。35份 RG3 原始正文逐份重算 SHA256
  和 Git blob；保留原审查记录的 commit:path 解析超时，不把 blob 核对称为所有
  commit:path 命令成功。未重做源码正文审查或裁决。
- RG4 同样核对 MD/JSON、final-check、A00收件及8份作者绑定；79项原源码审计
  收据实际比对：70项仍匹配，9项记录已有在途修改（重复引用共4个文件：
  unit_population.cpp、unit_scopes.cpp、history_snapshots.py、contracts.md）。
  原审查与作者不回写，不把当前源码变化当作已重新验证工程实现。
- 两组全部57项 `decision/accepted_scope/not_admitted/next_action` 与原裁决逐值相等。
  多 owner 的首项仅作为登记主 owner，原 `review_owner` 与其余
  `secondary_owners` 完整保留，不授予越权文件写入。
- 每项独立记录 mechanism / missing_condition / version_domain / fact_capability
  四轴摘要，保留作者版本域及审查 cross_topic_dedup。RP11.P01 / RP12.P01 以同一
  四轴键记录同一投影修复；不同提案原裁决仍分开，不因共用名称自动并案。
- accepted 仅为受限研究准入；`implementation_state=not_assessed`、
  `native_validation=not_run`、`release_approved=false`、`benefit=null`，
  运行适用性未知与采集未观测独立保存。新32项 accepted 不代表32项代码已实现。
- RG2 HiTrace 正文补齐的 A00 独立收件只作为本任务输入摘要的元数据链接；
  RG2原裁决、有限准入与历史缺口不修改。

固定快照：

- 原 revision3：`78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15`。
- 新 revision4：`ddcff4b2cfa32f8adcbacd7d726b2ab0c0c8aa6fdebc617820d384f683eb2b90`。
- 新 revision5：`26fc1e5be265ee602ac1ebd27d6c6cc7bbc44071f98d8f24bbae2a3615842e25`。

当前默认89条历史裁决事件、87个当前 proposal（45 accepted、18 revise、
24 needs_evidence）。覆盖 RP01–RP16；不代表 RP01–RP32 全部审完。
旧精确ID实际读回32条历史事件/30个 proposal，与原资产逐值一致。

真实 `reviewed_decisions()` 查询写入 `query-all.json/query-latest.json`；
`query-dispatch-view.json` 由同一保存后 loader 按 owner + accepted 过滤，供 A00
继续派发有限子集，未自行启动实现。该视图不是第二任务进度表。

### 集中工程检查与成本

```powershell
runtime/venv/Scripts/python.exe -m pytest tests/test_reviewed_research_rg34.py tests/test_reviewed_research_intake.py tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a17/rg34-intake/pytest-user-1 --junitxml outputs/sprint-20261018-a17/rg34-intake/pytest-user-1.xml
runtime/venv/Scripts/python.exe -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import research_pool; print(research_pool.reviewed_decisions(snapshot='78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15')['total'])"
```

**104 passed，8.31s**，其中本任务新17项；原87项断言保持，原测试中绑定
revision3/32/30/3个快照的场景仅显式传原快照ID，未更新计数或安全断言掩盖失败。
这是获准的研究元数据版本输入适配，不修改分析输出冻结基线。

覆盖：默认新快照/旧ID读取、57项原裁决一致、保存恢复、批次重复幂等、异正文
拒绝、非前缀分支需明确路径、未知ID不读同名文件、Path语义、调用方修改隔离、
只复制命中前缀、整资产身份校验、scope准入及其它必填约束、真实owner查询。
未发生产品测试失败；登记脚本初次因 RG4 作者摘要形状与 RG3 不同而中断，
在默认资产写入前即拒绝。脚本显式归一这两种已核作者元数据后重复登记成功，
已生成的 RG3 内容地址被幂等复用，不曾暴露部分写入的默认资产。

`final-check.json` 复核原研究池/矩阵和两个查询消费者文件 SHA 逐字节不变；
原32包规范摘要仍 `abc7e5dacda12c95637ffbad50267147585e36a20d2cf984205e92f05d74faf1`，
原接收投影仍15项；K01/R00 validate 均无问题。原历史4份 RP01/RP04 rev1
作者 SHA 漂移保留，不覆盖历史。`git diff --check` 对本次源代码与测试变更通过。

资产395120 bytes。实际50次查询平均：默认43.33ms、旧精确ID50.00ms、
新精确ID103.84ms、未知ID拒绝47.61ms。固定ID最多扫描已验证资产的批次前缀，
当前5批，硬上限256批/256事件；不扫描作者正文、源码目录或 Trace。
这些是元数据读入/验证/hash/投影成本，不是原生速度、进程内存或4000 Trace吞吐。

### 修改文件与剩余边界

生产变更仅 `src/perfsage/knowledge/reviewed_research.py` 与
`reviewed_research_intake.json`；测试仅新 `tests/test_reviewed_research_rg34.py`
和获 A00 窄交接的原 `tests/test_reviewed_research_intake.py` 历史输入；本交接追加。
可复现登记脚本及输入/源码摘要、查询/成本、检查XML、内容地址与 delivery
均在 `outputs/sprint-20261018-a17/rg34-intake/`。

本次登记/保存/恢复/查询已完成，K02全量仍未关闭。A00继续负责独立验收、
公共合同/UML同步及依赖派发；RG5–RG8和作者补证/代码实现另按原owner推进。
旧分支不在包内前缀时须提供明确资产路径；当前不建全局分支目录。
未运行原生测试，因为本次不涉及计算；不得把本轮104通过当C++、业务效果、
安装态或完整控制台链路验收。未改服务、默认库、外部业务应用或真实用户数据。

## K02 接续：RG5–RG8 成熟裁决不可变登记（2026-10-18）

### 实施设计与范围

只登记 A00 已实际收件的6批增量，复用现有 `register_batch/load/query` 与
`research_pool.reviewed_decisions`。不改任何生产 Python 函数、状态校验、字段算法、
原始32包/池索引/覆盖矩阵、作者提案、审查裁决、C++、RS2 或分析冻结基线。
生产变更仅默认 `reviewed_research_intake.json`，原计算/ABI/事实缓存不变。

输入先验证再写默认资产：RG5 原25项来自不可变 `revisions/RG5-r1.md|json`；
R2只从 `revisions/RG5-r2.json::revision2_reviews` 取 RP18.P02 单项；
R3只从当前 `RG5.json::revision3_reviews` 取同键单项。逐值核对当前文件的旧25项
与R1归档、旧R2与R2归档相等，并重算归档MD/JSON SHA。六批显式前驱依次为：

1. RG5 revision1：25项（14 accepted、9 revise、2 needs_evidence）。
2. RG5 revision2：RP18.P02 author_revision2，revise。
3. RG5 revision3：RP18.P02 author_revision3，有限 accepted。
4. RG6 revision1：仅收到 RP21–RP23 的19项（9/8/2）；RP24待首轮提交。
5. RG7 revision1：27项（13/12/2）。
6. RG8 revision1：仅收到 RP31/RP32 的12项（4/6/2）；RP29/RP30待首轮提交。

RG8 在 A00 `rg8-partial-intake.json` 实际出现且 `errors=[]` 后才登记。
所有批次用原 `register_batch` 保存内容地址文件，再由实际 `load` 和
`reviewed_decisions(snapshot=保存路径)` 读回，最终默认资产指向核验过的固定快照。
未来缺稿追加应只追加新收到裁决，不重复旧条目；缺稿不生成失败或虚构提案。

旧 `78b449...` revision3 与 `26fc1e...` revision5 仍通过原精确ID读取，
旧5批、89条历史事件/87项当前提案逐值不变。原先研究查询参数、未知ID拒绝、
内容身份、1MiB/256事件上限和显式并发分支语义全部复用，无新元数据框架。
现有 API 是有界整份元数据查询，没有分页/取消参数；本任务未伪称已实现这些API。
中断只验证原子发布前取消不会留下成功对象/改默认，不建立新的运行调度机制。

### 准入、来源与实际消费

- 85条新增裁决事件，83个新增 proposal；RP18.P02 R1→R2→R3 为
  revise→revise→accepted，三条各有作者版本与审查版本绑定。R3范围严格是
  来源绑定、完整覆盖、显式bool `isBatch=false` 的OH普通非batch断言；
  batch只对该普通规则不适用，不等于机制整体不适用，不抹去局部wait/release事实。
  完整 provenance_requirements 保留，实际typed adapter仍未由本登记实现。
- 非accepted的 `accepted_scope` null/空串原样保留；所有准入范围/下一步与原裁决
  逐值相等。RG7原审查没有独立not_admitted字段，登记其 `preserved_invariants`
  原值并显式标记 `not_admitted_basis=review.preserved_invariants`，不虚构原裁决。
- 每项保存四轴身份、原owner、研究准入与实现/原生/发布/收益独立状态。
  `implementation_state=not_assessed/native_validation=not_run/release_approved=false/
  benefit=null` 不因已有能力复用或f086工程通过而自动改为通过；原审查状态另保留。
- 每批真实固定查询后产生独占 `dispatch-<序号>-<RG>-r<修订>.json`，
  给 A10/A11/A03/A04/A05/A06/A13 分别保留 primary、primary_accepted、secondary。
  secondary从原审查明确角色提及中提取，附原文依据，与primary查询分开；
  不因primary过滤漏掉RP32.F01的A13合同责任，也不以角色提及授予文件写权限。
- 源码依据保留commit/blob/正文摘要/作者版本/审查摘要及收据链接。
  对列出的固定正文实际重算103份文件绑定，SHA/Git blob均相符，非全仓源码复审。
  RG6部分pin只证明元数据；RG8 kernel库存与Perfetto未固定正文两项不晋级原文核验。
  真实设备/采集适用性仍未知，缺稿仍由用户首轮任务提供。

首轮集中检查 **118 passed / 1 failed（20.74s）** 拦住真实元数据映射问题：
RG5原审查收据既保留作者错误 `sha256`，也提供独立正确 `actual_sha256`。
初版直接复制前者进入验证来源字段，容易让消费者再次使用错误值。
修正后验证来源的规范 `sha256` 取实际 `actual_sha256`，原错值保留
`declared_sha256`，8条作者声明错误各自保留（实际8个不同路径/8组摘要对，
不把它们伪记为其它数量）。不改作者/审查原收据，不把作者错误覆盖正确来源。

原未接受候选 `a27e06b256938fd331e5001307c69c44cf60801971e4cb3951ea4f3567fb941e`
及其6个内容地址对象、首轮XML、首轮快照链仍保留。修正以原26快照为明确previous
形成新分支；没有在旧内容地址对象中覆盖同batch同revision异正文。
最终默认包资产为受控候选更新，不回写原26/78或旧失败对象。

### 结果、版本与产物

最终固定快照：
`150ec762deda3f602a747f054b33436e473b0a57d29b86def5944609171dec20`，revision11。
174条历史事件、170个当前 proposal：86 accepted、52 revise、32 needs_evidence。
覆盖29个已收到专题，RP24/RP29/RP30未收不算失败；K02全量未关闭。
这些数量是研究准入，不是已实施能力数量。

完整6段快照链、每批条目数、每批实际角色查询、原/新规范快照、来源及所有检查
在 `outputs/sprint-20261018-a17/rg5678-intake/`。`snapshot-chain.json` 为保存链，
不是第二进度表；总台账仍归A00。

**集中检查：121 passed，0 failed / errors / skipped，21.05s。**
包括本任务新17项与原104项。旧RG3/RG4测试将历史输入显式固定为26快照，
原89/87/5等断言不改；clone成本检查的外层revision从实际输入读取，仍验证
只有验证seal及命中前缀各一次复制。旧分析冻结基线未更新。

```powershell
runtime/venv/Scripts/python.exe -m pytest tests/test_reviewed_research_rg5678.py tests/test_reviewed_research_rg34.py tests/test_reviewed_research_intake.py tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a17/rg5678-intake/pytest-user-2 --junitxml outputs/sprint-20261018-a17/rg5678-intake/pytest-user-2.xml
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a17/rg5678-intake/register_rg5678.py
```

新检查覆盖6批精确输入、R1/R2/R3谱系、partial缺稿、错误/实际摘要分轴、
每批保存/读取/幂等、同修订异正文拒绝、并发分支不混合、原子发布前中断、
未知snapshot、硬限、不追读作者/审查正文和primary/secondary隔离。
原32包规范摘要仍 `abc7e5dacda12c95637ffbad50267147585e36a20d2cf984205e92f05d74faf1`，
原15项接收投影不变，K01/R00 validate均无问题。

### 真实隔离安装与局部成本

实际复用本机bundled Python3.12（setuptools84/wheel0.48），按现有pyproject与
MANIFEST在独占source staging离线构建wheel，`pip --no-index --no-deps --target`
安装到本任务目录；不替换默认环境。清除PYTHONPATH/PYTHONHOME，使用 `-I`
并在非源码目录加载安装路径，实际核验默认170项、旧26的87项、旧78的30项、
owner过滤与未知ID拒绝；确认模块 `__file__` 属于隔离target。
wheel内知识资产SHA与源文件一致。

```powershell
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a17/rg5678-intake/check_installed_query.py
```

安装态知识查询已通过，收据 `package/receipt.json`、`commands.json`、
`installed-query.log`。原venv无setuptools、系统Anaconda依赖损坏的探测不计成功；
首次沙箱pip临时目录WinError5完整保留为 `package/wheel-sandbox-1.log`，
改由当前用户/项目内独占TEMP再执行离线构建安装，未修改ACL或下载依赖。
这仅证明打包/安装态知识查询，不代表控制台端到端或原生执行验收。

资产916269 bytes，仍小于1048576硬限（余132307 bytes），174事件小于256。
每组10次实际查询平均：默认87.10ms、旧78为68.66ms、旧26为102.69ms、
新固定ID为186.75ms、未知拒绝113.94ms。未增加额度、分页框架或全局缓存；
这是有界元数据开销，不是Trace吞吐或实际业务收益。

### 文件与剩余项

生产只改 `src/perfsage/knowledge/reviewed_research_intake.json`；
`reviewed_research.py/research_pool.py/coverage_matrix.py` 原字节不变。
测试新增 `tests/test_reviewed_research_rg5678.py`，仅适配原owner的
`tests/test_reviewed_research_rg34.py` 历史输入；原intake测试未改。
本交接追加，台账/公共合同/UML/业务源码未接管。

A00后续独立验证并按保存查询派发成熟子集。RG6/RG8缺稿、未决适用域/typed事实/
动作条件/责任合同仍归各研究与实现owner，当前不自动开展下一任务。
未部署、重启、替换默认库、打开报告或修改实际业务应用；未把首轮失败或缺事实
改写为成功，未声称本任务运行了C++分析或真实设备效果已验证。

## K02 滚动登记：RP25.P2 revision2 原样点有限准入（2026-10-18）

### 实施设计与精确边界

输入只为 `RP25-R2.md/json` 和独立 `RG7-RP25-R2.md/json`，四份实际SHA先与
A00交接逐字节核验；A00独立79项检查见其 `rp25-r2-review-intake.json`，本任务
不冒充重新完成源码研究或原生验收。先保存前像，实际原资产为916269 bytes，
SHA `3a978014f82daf26ed0e54acfd415af06b91e17efc9310842e7af828061cbae1`，
revision11，固定ID `150ec762deda3f602a747f054b33436e473b0a57d29b86def5944609171dec20`。

复用现 `reviewed_research.append_batch/register_batch/load/query` 和
`research_pool.reviewed_decisions`，不改任何模块、API、1MiB或256记录硬限。
新增唯一批次 `batch_id=RG7-RP25-R2/revision=2/review_group=RG7`，唯一提案
`RP25.P2/author_revision=2`；旧rev1 revise与原作者/审查SHA、全部11批及旧快照保留。
规范内容地址保存后实际读回，校验资产前像未被并发修改才原子替换默认包内资产。
同ID同正文沿既有接口幂等，异正文拒绝，未知固定ID保持错误，不查最新研究。

准入仅有界原样点及原事件/载荷目标/emitter/clock/u64精确引用；
`admitted_fact_defaults={accounting_span:null, comparison_status:not_comparable,
window_wait_ns:null}` 是**待实施合同默认值**，不是已解析出的事实。
不启用完整span、窗口裁剪/分摊、相邻差分、点数/样本和等待人口、固定阈值mismatch、
因果/竞争者/饥饿推断、机制反证或收益。未知task lifetime可保留点，不能比较。

四维身份采用 sched-stat-wait + 缺完整span生产者 + 两个精确内核commit/所审路径域 +
原样点事实能力，与旧错误比较提案不同，原旧键不回写。`source_evidence`保留26条
逐路径来源范围与摘要；`consumer_refs`保存实际既有未注册点及拟议C++消费位置，
`contract_gaps`保留审查原始七项未决，包括历史登记待办I4，不将其误当当前全未完成。
当前生产者尚无sched_stat_wait注册；新事实与持久化/解析版本由A10/A01/A02/A00对齐，
不在Python写解析或求解。`research_state=research_accepted`，实现not_assessed、
原生not_run、发布false、收益null、实际构建/采集未知，均分列。

产物只写本批asset、新 `tests/test_reviewed_research_rp25_r2.py`、本交接及
`outputs/sprint-20261018-a17/rp25-r2/`。独占输出保留前像、唯一batch、
内容地址快照、精确绑定、检查及后续隔离wheel安装查询收据；不改旧tests/索引/公共合同。
原RG5678默认11断言已过时，按A00指示仅生成窄patch于outputs供负责人审阅，
将查询固定旧snapshot而保留174/170/86/52/32所有断言，不自行应用。

### 阶段检查与真实首失败记录

独占7项新测试先通过（4.56s）。A00随后审阅上述旧测试patch，核对前像、patch与
候选SHA且所有原assert AST不变，授权唯一CAS首函数固定旧11快照。
批准收据在 `outputs/sprint-20261018-a00/auto-intake/rp25-snapshot11-test-approval.json`。
实际按该SHA应用后，正式asset与所有产品/tests停写并通知A00/A01。

集中原121项加新7项的第一次结果为 **126 passed / 2 failed，24.56s**，
完整保存 `pytest-user-2.log/.xml`，不抹除也不计通过。两处均是同一旧元数据测试
仍隐式绑定default，而默认已正确追加第12批：逐批保存函数原固定6个批次却遍历
默认7个；只读查询函数原accepted=86却查询最新87。新7项及真实登记/保存均通过。

范围说明：第一次只审阅并固定首函数，是我静态检查遗漏同文件另外两个default依赖，
不是用户环境问题。真实集中回归暴露后已报告A00，不扩大源码/asset/API改动。
按要求仅在私有outputs暂存第二窄patch、原字节和候选文件：
`freeze_remaining_rg5678_snapshot11.patch`、`remaining-before-test-rg5678.py`、
`remaining-candidate-test-rg5678.py`，尚待A00审阅后授权再写正式tests。
原6/86及所有数值、幂等/冲突/保存检查保留；逐批保存最终等值断言右侧
`load()`也需显式固定SNAPSHOT11，与该函数输入一致，不能拿旧6批与最新12批比较。
这只是研究元数据历史身份输入修正，不是更新分析冻结基线。

实际隔离wheel已离线构建/安装成功：479个现有打包输入，wheel SHA
`526d60ad8827c834ae54bc1c481d92c28ba4fa53475ebb729e01cb129459661f`。
清除PYTHONPATH/PYTHONHOME，`-I`从非源码目录加载私有target，确认模块实际位于
安装目录，新12/旧11/旧5/旧3固定快照、RP25原revise与新accepted、三个不可比默认值、
未知ID拒绝及实施/原生/发布/收益不晋升均通过。资产在wheel内的SHA与源资产一致。
仅证明安装态知识查询，不是完整控制台或native执行验收；无默认环境改动。

### 最终集中结果与剩余项

A00审阅第二窄patch后授权3个查询输入固定到旧SNAPSHOT11，批准收据为
`rp25-remaining-test-approval.json`。其中保存后的完整状态等值断言指定同旧snapshot，
没有放松比较；原6/86及其它数值、原分析冻结输出未改。
第一次私有候选CAS因CRLF字节与已批准LF摘要不同而被工具守卫拒绝，正式文件未写；
随后误跑旧输入为126 passed/2 failed、28.77s，另存 `pytest-user-3.log/.xml`。
这次工具使用错误不计最终通过，也不归咎产品。等待该轮结束后，才按批准的LF bytes
精确CAS，并验证正式SHA与恰3处输入替换，再启动真正最终检查。

**最终：128 passed，0 failed / errors / skipped，25.67s。**
收据 `pytest-user-4.xml/.log`。这表示128个不同用例一次集中通过，不累计此前重复运行。
正式旧研究测试最终SHA为
`e9f0c49c85ff67492016543ffd934e74cc25f7f396c34821fe2259f5a710cf1f`，
完整前像和CAS差异保存在本轮独占输出；其它旧tests不改。

```powershell
runtime/venv/Scripts/python.exe -m pytest tests/test_reviewed_research_rp25_r2.py tests/test_reviewed_research_rg5678.py tests/test_reviewed_research_rg34.py tests/test_reviewed_research_intake.py tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a17/rp25-r2/pytest-user-4 --junitxml outputs/sprint-20261018-a17/rp25-r2/pytest-user-4.xml
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a17/rp25-r2/check_installed_query.py
```

最终资产942787 bytes，SHA
`28f34d268d05e56cd36020dd8b0e35ce144c92d60b9effeef573b6ba169f29ac`，
revision12，固定快照
`d28a561aeba4506c47d07d5702919e34701d2acdd6b1b0eaba4d95fc08d77a42`。
175条历史事件、170个当前proposal：87 accepted、51 revise、32 needs_evidence，
不是175项已实现能力，也不是全32专题闭合。旧150ec/26fc/78b固定快照仍查询成功。
1MiB硬限余105789 bytes；记录175<256。metadata三次查询合计：默认0.24997s、
旧11固定ID0.49294s、新12固定ID0.54028s；非Trace热路径或规模性能验收。

三模块 `reviewed_research/research_pool/coverage_matrix`、原池索引、原覆盖矩阵
SHA与前像一致；原32派发包摘要仍
`abc7e5dacda12c95637ffbad50267147585e36a20d2cf984205e92f05d74faf1`，
K01/R00 validate均无错误。未增加读取额度、全局缓存、注册框架或线上激活规则。

真实调用：A00通过 `research_pool.reviewed_decisions` 的固定快照与owner筛选
继续派发；当前同一路径从已安装wheel实际读出新准入及旧revise。
A00另独立完成源码43项核对与隔离安装态13项核对；最终128项XML交A00登记，
不以本Agent自报代替总控验收。

本批交付完成的是不可变研究登记，不关闭全K02。A10负责有界原样点局部实施设计，
A01负责公共字段/注册与原生接线，A02负责版本/保存恢复，A00负责合同与台账；
完整span生产者仍缺证，保持accounting_span/window_wait_ns为null、不可比较。
真实新C++路径、text/SYS/overflow/RT-DL/缺证/取消恢复、原调度根因统计及相关成本
另由实施owner与独立验收者完成；实际设备/业务效果仍未知，不自动取私密资料。
本任务源码asset及tests均已停写，交付 `outputs/sprint-20261018-a17/rp25-r2/delivery.json`。
未部署、替换默认库、打开报告、改业务应用或自动开展后续任务。

## RG8 完整视图接收：25 项限定裁决登记（2026-10-18）

用户手动转发 RG8「核响应」审查；此前审查会话未发送交接、未写共享知识或台账。
本轮只做**登记、归并重复与缺口**：不改 RG8 或作者产物，不写 K02 资产与台账，
不自动批准、不发布。

### 读取方式：历史收件 ≠ 当前视图

- 顶层 `revision=1` 的 `received_topics`/`counts`/`reviews` 是**保留历史**：只收到
  RP31/RP32 的 12 项（4/6/2），`reviewed_proposal_count=12`。
- 依次读 `append_only_rounds` 并以每个 `proposal_key` 的**最后一个**裁决组成当前视图：
  - revision 2：RP30.R04（1 项，accepted）；
  - revision 3：RP29 五条（E01/A01/M01/W01/X01，均 accepted）；
  - revision 4：其余 19 项，完成**全量 25 项**（10/12/3）；
  - revision 5：静态完整性收据（unique 25、counts 10/12/0/3、all keys covered、
    `original_source_rechecks=14`、native/trace not_run、release_approved=false、
    无裁决变化）；
  - **revision 6**（用户转发后到达，`kind=A05_fixed_submission_two_key_rereview`）：
    仅重审 2 键——`RP29.F02` revise→accepted、`RP30.R01` 维持 revise，其余 23 项按
    `all_other_proposal_decisions="unchanged_23_entries"` 保持；当前 11/11/3。
- 计数核对：**25 = accepted 11 + revise 11 + needs_evidence 3**（rejected 0，revision 6 视图；
  revision 4 当时为 10/12/3，差异全部来自 F02 的再审）；我用脚本从 RP29–RP32 作者 JSON
  重算 `proposal_key` 集合（8+5+6+6=25），与当前视图逐一相等。
- 绑定：`RG8.md` sha256 `26ce4440…`、`RG8.json` sha256 `282de1c6…`（14:19 字节，覆盖到 revision 5）；
  K02 首轮绑定的是更早字节 `e5dd85da…`/`619229f6…`，属历史，不复用。
  作者四包均 `revision=1`，`md/json` SHA 与 RG8 `author_bindings` 全部相符。

### 限定 accepted 十项（只登记复用，不建第二套规则）

| 裁决 | 登记范围（仅此） | 明确不关闭 | 主负责人 |
| --- | --- | --- | --- |
| RP29.E01.existing-image-capability.v1 | 已有 ImageDecoder 目标尺寸、相邻复用与 BitmapFactory 采样证据 | `decoder-identity`/`texture`/`readback` 三缺口；设备映射与本次发生未证 | A10 |
| RP29.A01.readback-consumer-gate.v1 | readback_defer 的消费者/必要目标/不立即 join/错误取消资源义务门，仍为 L1 条件材料 | 不建 `graphics-readback-defer-contract/1`；不认“只能验证单行” | A05 |
| RP29.M01.media-codec-coverage-declaration.v1 | 媒体内部覆盖缺口，Java 提交 ≠ codec 成本/呈现 | 不认定全媒体已研究；缺来源 ≠ 设备不能观测 | A10 |
| RP29.W01.web-content-producer-only.v1 | 内容生产者事实与定向目标范围 | 不关闭网页内部研究；不认“只能 Surface 输出” | A10（与 RP08.P03 归并） |
| RP29.X01.rejected-claims.v1 | 八条错误推断的反例清单 | 不接受“所有框架编译点位都不存在”的全仓结论 | A10 |
| RP29.F02.decoder-target-trace-crosscheck.v1 | A05 修订 1 的语义纠错、旧前像/旧参数与新目标独立核对要求、既有 decoder_target 模板复用（revision 6 由 revise 转 accepted） | 不新增 trace 交叉规则/拒绝门/公共字段/合同/模板范围；F01 仍 revise；不使旧版全文或解析器晋级 | A05 |
| RP30.R04 | 发射、符号、构建版本三组补证清单 | 复用 R00 缺口；不登记新检测规则、不关闭覆盖 | A10 |
| RP31.P01 | 现有 `scenario_evidence` 的局部观测与限制 | 不宣称完整目标/消费者/代次已取得 | A06 |
| RP31.P02 | wake ≠ ready/enqueue/terminal 的边界 | 不新增队列延迟规则 | A06 |
| RP32.F04 | 同源/同执行/同钟必要隔离门与既有边界换算复用 | 条件不足以证明响应；端点受 F01/F03 约束 | A11 |
| RP32.O01 | `input_critical_path` 正确性门 | 端点/具体段/业务义务未证时不晋级，收益为空 | A05 |

十项全部 `product_approved=false`、`benefit_validated=false`；`stages` 逐项记录
研究准入 limited/not_admitted、代码实现 none、原生验证 not_run、发布批准 none、真实收益 none。

### revision 6：两键再审（转发后到达，不覆盖历史）

- 来源：`RG8.json::append_only_rounds[4]`，`kind=A05_fixed_submission_two_key_rereview`，
  `scope` 仅 `RP29.F02`、`RP30.R01`；`preserved_decisions` 保留早先有限准入的原范围，
  `all_other_proposal_decisions="unchanged_23_entries"`。
- 输入绑定：再审读取的 RG8.md/json 为 `e1eb39da…`/`83e3c1c9…`（revision 5 字节）；
  A05 修订 1 提交 `A05-RG8-conditions.md/json` 为 `b2bf34f3…`/`104c75fd…`，
  `submission_hashes_match_user=true`、A05 记录输入 17/17 相符。
- 结果：`RP29.F02` revise→**accepted**（范围仅语义纠错+独立核对要求+模板复用），
  `RP30.R01` 维持 revise（纠错已接收，但事实/位置仍缺）。
- `scope_guard`：不批新合同、不批新 L2、R14 仍暂停、未改产品代码/台账/冻结基线、未发布；
  `verification`：静态文档与当前源码复核，native/trace/perf 均 not_run、benefit=null。
- 我先前的登记只到 revision 4；本轮按“最后裁决”把 F02 改为 accepted 并保留其
  `history={revision:4, decision:revise}`，不删除旧裁决，也不把旧版全文晋级。

### revise 十一项：全部退回

| 退回项 | 主负责人 | 主要修订要求（`must_not` 已在数据中逐项记录） |
| --- | --- | --- |
| RP29.F01.image-decoder-trace-identity.v1 | A10 | 字段/来源/有效输入身份分开；纠正方向与“未设尺寸”表述；setter=原尺寸、密度、截断同名/重入反例；≤192 字节计容器 |
| RP29.F03.texture-upload-caller-witness.v1 | A10 | 拆准备事实与实际上传；补格式/分配失败、嵌套去重、错线程、Vulkan/GL；成本与等待分轴 |
| RP30.R01 | A05 | 分开重复消除与必要工作成本；五类各给正反例与真实输入→原生测试；不得因次数≥2 生成动作 |
| RP30.R02 | A10 | 仅独立执行计数+同口径成本可给单位成本；补嵌套/递归/裁剪/异负载/缺覆盖；未知为 null |
| RP30.R03 | A10 | 先仅共享原样元数据，保持各路准入/排序/预算；真实两入口与不完整/async/错线程反例 |
| RP31.P03 | A06 | 补 request/target 生命周期与内容代次 producer、替代/取消生效、安全点与必要收尾 |
| RP31.P04 | A03 | 补 Activity/window/target 生命周期身份与可见性、操作显式授权边界 |
| RP32.F01 | A11 | 补 canonical scope revision/授权引用编码，绑定 U-RESPONSE 与各消费位置 |
| RP32.F02 | A03 | 补输入/operation/目标真实关联与捕获覆盖；同步 span end ≠ 异步输入完成 |
| RP32.F03 | A11 | 补操作目标到实际呈现的同实例关系；缺终点不给伪下界；物理可见性独立未知 |
| RP32.M01 | A11 | 等 F01/F03 合同；补人口/覆盖/partial、result_ready 语义、工作贡献去重与分母区分 |

### needs_evidence 三项：四轴去重与单一主负责人

沿用 K02 的 `dedupe_key = sha256(canonical{mechanism,missing_condition,version_domain,fact_capability})`，
不另造身份：

| 去重组 | 成员 | 四轴要点 | dedupe_key | 主负责人 |
| --- | --- | --- | --- | --- |
| DEDUPE.data-symbol-expansion | RP30.R05 | 符号源码/发射/构建/语义/负例；`fixed-originals-and-working-tree-RG8-20261018`；read-only 源 | `6efc7192…` | A10（依赖 R04） |
| DEDUPE.interrupt-attribution | RP31.P05 | kernel `commit:path`/tracepoint、handler/device 映射、动作位置与逐行成本 | `b0d4ff17…` | A10 |
| DEDUPE.lifecycle-identity | RP31.P06 | alarm/job/notification/work 发射源、执行/请求代次、订阅与消费集合 | `2a465482…` | A06 |

### 重复归并与旧登记复用

- **W01 ↔ RP08.P03**：按“内容生产者事实 + 具体机制/缺条件”归并（`merge_with`），
  不关闭网页内部研究；RP08 侧仍在 RG2 域内，不重复登记。
- **R05 → R04**：R05 是 R04 补证清单的后续，不是第二条覆盖规则；只登记依赖。
- **RP29.F01/F02/F03** 同属解码身份族，各自退回、共享严格解析器，不合并为一条。
- **旧登记复用**：K02 已把 RG8 r1 的 RP31/RP32 12 项登记进
  `reviewed_research_intake.json`（batch `RG8-independent-reviewed-intake`，revision 1，
  含四轴 `dedupe_key`）。本轮这 12 项标 `prior_intake` 只做**复核**，不重写；
  RP29 的 8 项 + RP30 的 5 项是首次登记，K02 资产还没有，**待 K02 追加**（本任务不写该资产）。
- 兼容性：`receipt_decisions()` 默认仍返回**冻结首轮 15 项**（K02 冻结基线）；
  `round='all'` / `all_receipt_decisions()` 返回 40 项。K02 的冻结投影测试保持通过。

### K01 陈旧 note 纠正（不关闭缺口）

- `RP29` note 由“仅 BitmapFactory 采样是 L2；ImageDecoder 等只有 L1”更正为：
  BitmapFactory 采样与 **ImageDecoder 目标尺寸/相邻复用已是现有 L2 证据**
  （`image-decoder-target-size-contract/1`、`image-decode-reuse-contract/1`；
  RG8 `RP29.E01` 仅登记复用），纹理复用、读回延后与参数/资源代次仍只有 L1。
- `GAP.RP29.decoder-identity` 保持 **open**，`missing` 改为“参数集/资源代次与设备映射
  （目标尺寸与相邻复用已有 L2 证据，但参数闭包、资源代次与设备构建仍缺）”。
- K01 新摘要 `20b9eaddd1d7902af1119befe6a0cb8b63a91bd1d32e3972890522275ae2236c`；
  R00 `frozen_at.k01_matrix_sha256` 已同步。

### 精度与来源纠正（RG8 记录，未改作者文件）

- `RP29.E01` 的 `prepare_change` 名称以实际 `OptimizationEvidence::resolve_checked`
  （`native/unit_optimization_evidence.cpp`）为准。
- `RP30.R01` 引用的 `architecture-v1/design-addendum.md` 不存在，正确路径为
  `docs/agent-tasks/implementation-v2/design-addendum.md`。
- 历史 `current_implementation` 行号只对旧工作树有效，以符号与所附 SHA 为准。
- 独立判断段的“未联网”仅指当时未主动调用网页工具；早期 `git show` 未禁用 promisor，
  之后显式 `GIT_NO_LAZY_FETCH=1`；后续网页请求失败且无正文，**失败请求不计证据**。

### 未改与剩余项

- 未改：`RG8.md/json`、`RP29–RP32` 作者产物、K02 的 `reviewed_research_intake.json`、
  `ledger.json`、产品源码与冻结基线；未部署、未打开报告、未自动开展后续任务。
- 剩余：11 项退回待 RG8 复核；3 项 needs_evidence 待证据；RP29/RP30 的 13 项（含 F02
  的 revision 6 结果）待 K02 追加进不可变资产；A00 台账登记（RG8 当前视图 25 项、
  13 项首登、12 项复核、F02 由 revise 转 accepted）。

### 实际检查

```powershell
runtime/venv/Scripts/python.exe -m pytest tests/test_research_pool_index.py tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider
runtime/venv/Scripts/python.exe -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import research_pool as p;print(len(p.validate()))"
```

结果：`validate()` → **0**；`test_research_pool_index.py` → **66 passed**；
与 K01 合跑 **88 passed**；K02 冻结投影 3 项 **passed**。
K02 的 intake 全套在本会话另有 10 个 `tmp_path` 权限错误（sandbox 临时目录 ACL，
非本任务代码问题；A00 侧同样记录过该环境问题）。

**接收结论：** RG8 当前视图 25 项（11 accepted / 11 revise / 3 needs，含转发后到达的
revision 6 两键再审）已按“限定 accepted、逐项退回、四轴去重、旧登记复用”登记；
11 项 accepted 均限定范围且不关闭缺口，11 项退回与 3 项待证各有单一主负责人；
K01 陈旧 note 已纠正而缺口未关闭；未自动批准/发布，未改他人文件与台账。
