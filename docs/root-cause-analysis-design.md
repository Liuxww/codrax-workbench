# 当前根因模板与分析过程设计

核对日期：2026-10-19；核对时 HEAD 为 `1d6f0566c862241039e284d7d3a916b054b4d9fd`，另包含工作区在途修改。本文描述当前工作区可见的源码与契约，供规则维护、分析结果解释和后续开发使用。文中的示例均为合成数据，不含真实 Trace。

## 1. 文档范围与依据

这里的“根因模板”指确定性机制的输出结构、标题规则、证据条件和计量边界，不是 LLM 提示词，也不是仅用于排版的 HTML 模板。

当前产品入口为 Codrax 工作台；普通任务采用 `deterministic-native/1`。Python 负责输入接入、业务与运行编排、持久化及报告发布，C++ 负责事实、范围计算、匹配、根因和比较计算。`src/perfsage/analysis` 仍保留标签、绑定和结果投影等共用模块，不能据目录名称认为根因决策仍由 Python 实现。旧 `analysis.rules.analyze_observation` 等入口已退役，历史文档中的调用名不能作为新开发接点。

依据优先级：项目约束 → 当前接口契约与实际调用链 → 实现记录 → 历史说明。主要入口：

- [项目约束](../AGENTS.md)。
- [当前实现架构](architecture-implementation.md)、[Python 分析退役边界](python-analysis-retirement.md)。
- [架构目标](architecture-v1/README.md)、[接口契约](architecture-v1/contracts.md)、[迁移计划](architecture-v1/migration.md)。
- [影响时长与准入](conclusion-impact-admission.md)、[结论族及优化映射](architecture-v1/optimization-conclusion-mapping.md)。

核对时工作区已有未提交的 C++、契约及报告修改。本文反映源码可见行为，不代表这些修改已通过统一候选构建、真实数据回放或部署验收；交付状态以 [A00 台账](agent-tasks/sprint-20261018/ledger.json)及对应验证记录为准。本文只新增说明文档，不更改规则、接口、UML、配置、缓存版本或冻结基线。

## 2. 核心不变量

| 约束 | 设计含义 |
| --- | --- |
| 保留原始第一条根因 | 原名称、顺序和统计身份保持；新增调查追加解释，不能借报告投影替换内核裁决 |
| 各入口共用根因机制 | 普通帧、Fence、启动和操作范围区别在范围、事实与比较上下文，不各建一套机制 |
| 区分测量、诊断和优化 | 看见阶段耗时不等于确认机制，确认机制不等于已有可实施改法或已验证收益 |
| 缺失保持未知 | 未测量不填零，未检查不当反证，没有 owner 不猜线程，缺呈现证据不判正常 |
| 标题稳定 | 次数、时长、线程实例、对象身份放详情；动态族保留稳定公共机制身份 |
| 时间范围为半开区间 | 使用同一 Trace 时间域的纳秒 `[start_ns, end_ns)`；相邻区间不重复计量 |
| 确定性与可恢复 | 同一冻结输入、配置、实现、知识与预算计划应给出一致裁决；重试不补充预算 |
| 报告只读 | HTML、Python 报告适配和浏览器展示已有结果，不查询 Trace、不重新判因 |

“第一条”指原始确定性结果的顺序与统计锚点。报告可以按既有规则展示已支持的原始状态分支，但不得回写原始主结论，也不能用补充解释晋升替代它。新增流水线兜底路线有单独的既有阶段首因选择规则，见第 7 节。

## 3. 职责与调用链

```mermaid
flowchart TD
    A[工作台请求与输入准备 Python] --> B[冻结请求 配置 身份 预算]
    B --> C[原生单元执行与检查点 Python]
    C --> D[加载或恢复事实 C++]
    D --> E[范围规划与基础测量]
    E --> F[比较规划与补充取证]
    F --> G[共用帧与等待依赖内核]
    G --> H[具体机制与补充解释]
    H --> I[覆盖验证与有界追加调查]
    I --> J[原生归并 统计 结果收据]
    J --> K[结果持久化与发布 Python]
    K --> L[报告投影与证据展示]
```

此图表示单元内的逻辑过程，不意味着所有任务只有一次跨语言调用，也不表示每个步骤都需要独立类。追加调查可能产生多轮精确查询，但不能重放已裁决根范围来重复消耗依赖预算。

| 职责 | 当前主要落点 | 输入与输出边界 |
| --- | --- | --- |
| 产品接入及运行 | `workbench`；`vnext/tasks.py`、`window_tasks.py`、`engine.py` | 请求、输入快照、任务状态、取消／恢复和产物发布 |
| 输入 IO 与原生装配 | `vnext/source_preparation.py`、`vnext/native_execution.py`、`native_unit.py` | 源资产引用、原生请求、收据及检查点；不重做分析 |
| 单元组合入口 | `native/analysis_unit.cpp` | 校验请求，依次组合源、范围、查询、比较、调查、验证与投影 |
| 来源与范围 | `native/unit_sources.cpp`、`unit_scopes.cpp`、`unit_window_submission.cpp` | 只读事实、帧与窗口身份、范围计划、候选和诊断 |
| 事实与依赖查询 | `native/analysis_session.cpp`、`analysis_evidence.cpp`、`analysis_dependencies.cpp` | 精确线程／区间查询、覆盖、事件与依赖证据 |
| 根因裁决 | `native/frame_engine.cpp`、`analysis_core.cpp`、`decision_projection.cpp` | 已测量列、候选与约束 → 五状态和等待链裁决 |
| 调查及机制解释 | `native/unit_investigation.cpp`、`mechanism_investigation.cpp`、`scenario_investigation.cpp` | 原生事实与已证明关联 → 机制、依赖、缺口和检查记录 |
| 补充归并与统计 | `native/unit_supplementary_explanations.cpp`、`unit_population.cpp`、`unit_comparison.cpp` | 已有裁决和范围血缘 → 准入解释、统计和比较结果 |
| 展示 | `vnext/legacy_report_adapter.py`、`window_report.py`、`root_cause_report.py` | 已保存结果 → 页面；不扩大调查范围或修改支持状态 |

路径除标有 `native/` 的项目外，相对 `src/perfsage/`。模块协作依赖窄事实／查询契约；不向策略传入完整工作台或通用服务容器。

## 4. 根因结果模板

### 4.1 三层结构

根因结果不是只有“名称＋解释”两个字符串，至少需区分以下层次：

| 层次 | 典型字段 | 用途 |
| --- | --- | --- |
| 分析对象 finding | `scope_identity`、`thread_id`、`start_ns`、`end_ns`、`states_ns`、`unknown_ns`、`query_coverage` | 说明分析的是谁、哪一段、事实覆盖如何 |
| 根因 hypothesis | `mechanism`、`root_cause_id`、`status`、`reason`、`observed_ns`、`impact_duration_ns`、机制详情 | 说明机制、成立程度、实际贡献和依据 |
| 业务及报告投影 | `root_cause`、`evidence`、`supplementary`、来源／范围归属和成员引用 | 保留稳定标题、可读证据与下钻；服务聚类和报告 |

`unit_verdict_projection.cpp` 的 finding 包含 `primary_conclusion`、有序 `hypotheses`、`native_scheduler_selection` 等。业务封装随后补齐来源、观测和指标身份。报告中的 `root_cause` 标题不要求原始核心 hypothesis 同时存有同名字段；不要把不同层的字段拼成一个新的强制接口。

### 4.2 关键字段语义

| 字段 | 含义与限制 |
| --- | --- |
| `scope_identity` | 当前原生范围身份，含序号、来源索引、线程、端点与 observation；不能仅靠相同 TID 或帧号跨源关联 |
| `source_id`／`observation_id`／`metric_id` | 外层来源、观测、指标身份；身份由相应生产方维护，展示层不得重建 |
| `mechanism`／`root_cause_id` | 机制及统计／归并身份；别名和包装按共用原生规则归一 |
| `status` | 当前机制的检查或支持状态；其含义受当前层的 schema 约束 |
| `reason`／`evidence` | 原因码、可读说明或结构证据；不能仅凭说明文本重新判断因果 |
| `observed_ns` | 当前分支已观测状态时长，不等于可优化耗时 |
| `candidate_impact_ns` | 候选解释量；不能因非零而替代实测、已准入贡献 |
| `impact_duration_ns`／`impact_ns` | 对应层已经计算的实测贡献；字段名因结果层而异，未量化不能补零 |
| `impact_threshold_ns`／`impact_admission`／`impact_ratio` | 已保存的影响门槛、准入及占比；不是所有早期生产器都会生成完整字段 |
| `signature_key` | 已有规则生成的具体机制对象签名，例如函数、caller 或线程／文件；同机制 ID 不证明同一缺陷 |
| `supplementary` | 追加解释标记；不得参与原首条根因的替换 |
| `root_cause_scope` | 如 `frame_thread`、`blocking_dependency`、`unresolved`，说明责任来源，不是新根因类型 |
| `function_detail`／`wait_detail`／`io_detail`／`sleep_detail` | 不同机制的详情；Sleep 可继续引用上游根因，缺字段保持未知 |
| `native_scheduler_selection` | 原生选中状态、份额、完整分支及 60%／80% 选择参数，供审计与只读投影 |

### 4.3 状态模板

以下是各层会出现的状态集合，不要求每个 schema 接受全部值。

| 状态 | 对用户的含义 | 统计与解释约束 |
| --- | --- | --- |
| `supported` | 当前范围有匹配正向证据 | 仍需检查量化准入、归属及适用范围；不自动证明代码改法 |
| `candidate` | 候选机制尚需验证 | 不计入已确认影响 |
| `insufficient` | 证据、覆盖或量化不足 | 保留已知测量与缺口，不当反证 |
| `refuted` | 对具体样本和机制存在反证 | 仅对保存的检查范围有效，不扩展为全局排除 |
| `not_applicable` | 检查前提不适用 | 不是“检查通过”或“正常” |
| `not_checked`／`unassessed`／`unchecked` | 尚未检查或未完成评估 | 不根据其他机制成立来排除它 |
| `not_established` | 阶段证据尚未建立因果 | 常用于宽阶段证据，不当具体根因 |

不完整调度覆盖下，已有明确正向见证可以保留局部支持；缺失事实不能用于证明机制不存在。验证矩阵和报告需要分别披露覆盖缺口。

### 4.4 标题和详情模板

| 类型 | 当前标题规则／含义 | 详情至少保留 |
| --- | --- | --- |
| 函数负载 | `{函数名}高负载` | exclusive Running、次数、来源调用、比较增量与未解释部分 |
| CPU 供给 | `供给不足` | 供给模型输入、所在 CPU、频率／容量上下文与原生计算量 |
| 优先级 | `优先级不足`／`优先级反转`／`CPU调度延迟` | 调度语义、目标／阻塞方优先级、Runnable 与实际依赖 |
| 锁竞争 | `{规范化 caller 或线程}锁竞争` | 锁／caller、等待范围、owner 已知程度和贡献 |
| IO | `{规范化线程名}IO阻塞` | 实测 IO 状态、文件身份可用性、次数和影响 |
| 同步等待 | `{被阻塞函数}被{阻塞线程}阻塞，{上游结论}` | 等待对象、关联证明、贡献上限及子根因；上游未知时明确待确认 |
| 未知 | `原因待确认`等既有未知展示 | 已知状态、未准入证据、所缺事实和停止原因 |
| 具体补充机制 | 使用该机制已有稳定标题 | 具体点位、对象、区间、调度归属、实测贡献及源码适用边界 |

线程实例号和 caller 地址偏移按已有展示规则规范化；原始整数线程身份与证据引用不随显示名改变。标题不新增“调用 N 次”“影响 N ms”等动态数值。

## 5. 当前根因机制目录

### 5.1 核心内核的 17 个机制编号

以下为 `unit_investigation.cpp`／`unit_verdict_projection.cpp` 的核心机制数组。它不是所有补充解释的完整数量，也不意味着每个机制都能在任意 Trace 中获得充分证据。

| 机制 ID | 含义／常见入口 | 关键证据与边界 |
| --- | --- | --- |
| `function_load` | Running 函数负载 | 已测 exclusive Running 和有效函数选择，不能将未覆盖时间归给最高函数 |
| `cpu_supply` | CPU 供给不足 | 共享供给计算成立，不能只见低频就判因 |
| `lock_contention` | Java 锁或 D 状态锁等待 | 与实际等待关联的锁／caller；D 状态本身不能证明某个锁 |
| `sleep_dependency` | Sleep 上游依赖根因 | 已证明阻塞关系、真实贡献和上游裁决 |
| `io_blocking` | IO 阻塞 | IO 调度状态可证明等待；文件缺失时保留机制并明确文件未知 |
| `priority_insufficiency` | 当前线程优先级不足 | 有效优先级语义与原生 Runnable 分支条件 |
| `gc_completion_wait` | GC 完成等待 | 相关线程的真实暂停／等待，不以后台并发 GC 代替 |
| `cpu_scheduling_delay` | Runnable 调度延迟 | 已测就绪未运行；具体优化仍需另查资源／调度条件 |
| `interrupt_pressure` | 同 CPU 中断影响 | 实际 CPU 交集、中断量和比较条件 |
| `priority_inversion` | 依赖线程优先级反转 | 既有依赖链及等待方／执行方优先级判定，不从线程名推断 |
| `network_connect` | 网络连接 | 真实请求、连接阶段与关键范围贡献 |
| `network_dns` | DNS 解析 | 真实请求／解析身份和阶段证据 |
| `network_processing` | 网络相关本地处理 | 实际处理 CPU，不等于带宽不足 |
| `network_response_wait` | 响应等待 | 同请求端点与关键依赖；客户端等待不定位远端具体函数 |
| `network_tls` | TLS 握手 | 会话／握手证据，不据此默认关闭安全检查 |
| `network_transfer` | 网络传输 | 实际传输阶段；不能仅凭名称判带宽瓶颈 |
| `network_wait` | 网络通用等待 | 保留未细分阶段，不虚构具体网络原因 |

### 5.2 共享补充解释族

| 方向 | 当前命名族举例 | 进入确定结论前的边界 |
| --- | --- | --- |
| 数据与存储 | `database_query`、`database_lock`、`database_commit`、`storage_sync`、`json_parse`、`data_serialize`、`compression`、`crypto`、`data_sort` | 同步工作、实际状态贡献与目标关联；不能仅由函数名推出具体数据库或算法改法 |
| 内存与运行时 | `object_allocation`、`memory_page_fault`、`memory_direct_reclaim`、`gc_pause`、`jit_compile`、`class_loading`、`art_app_image_update_cpu` | 分清暂停、后台执行、缺页／回收和 AppImage 更新；不能统一当 IO 或 GC |
| 图像与图形 | `image_decode`、`image_encode`、`texture_upload`、`shader_compile`、`shader_cache_cpu`、`graphics_api_work`、`graphics_buffer_work` | 具体 CPU／等待见证；CPU 标记不证明 GPU 执行或目标可见呈现 |
| Android UI | `android_repeated_traversal`、`android_rv_bind`、`android_rv_create`、`android_rv_prefetch`、`compose_recomposition`、`compose_layout`、`text_layout`、`input_input_handler` | 明确同步调用和实际工作；次数多不自动等于重复无效工作 |
| OH UI | `harmony_dirty_layout`、`harmony_text_measure`、`harmony_lazy_build`、`harmony_custom_build`、`harmony_animation`、`harmony_page_load`、`harmony_rs_marshal` | 节点／事务／UI 上下文和真实贡献；RS 命令执行不等于反序列化 |
| IPC 与异步 | `binder_wait`、`harmony_ipc_wait`、`harmony_ffrt_wait` | 唯一请求／任务身份与等待关系；提交、就绪、排队、执行和完成分别取证 |
| Buffer 与同步 | `bufferqueue_wait`、`harmony_buffer_wait`、`graphics_readback_wait`、`graphics_readback_fence_wait`、`gpu_completion_wait` | 真实队列／Fence／唤醒关联；释放线程不自动承担整段背压责任 |
| 其他具体工作 | `graphics_readback_cpu`、`graphics_context_creation`、`graphics_capture`、`media_codec`、`audio_processing` | 具体工作来源与职责；是否可优化需要另外核验业务目的 |
| 动态工作族 | `rare_work_<hash>`、`phase_work_<hash>`、`sparse_blocker_running_<hash>` | 罕见性、阶段位置和稀疏点位只解释已量化部分，不扩大为整段责任 |

此表用于理解主要族，不替代逐 ID 注册表或声称实现覆盖完整。具体别名、动态族、包装与能力缺口见[逐项映射](architecture-v1/optimization-conclusion-mapping.md)。

### 5.3 阶段证据与包装身份

以下七项在公共机制内核中为 stage 角色，只保留 `stage_measurement / not_established` 证据，不单独生成新的补充根因：

| 阶段 ID | 观测内容 |
| --- | --- |
| `aosp_render_sync_wait` | `postAndWait` 同步等待阶段 |
| `aosp_render_state_sync` | `syncFrameState` 渲染状态同步 |
| `oh_ui_layout_execution` | OH UI 布局任务 |
| `oh_ui_render_task_execution` | OH UI 渲染任务 |
| `oh_rs_command_execution` | RS 命令执行 |
| `oh_hardware_commit_execution` | 硬件提交阶段 |
| `oh_ffrt_executor_cpu` | FFRT 执行器 CPU 阶段 |

原始确定性函数分类仍可引用这些函数名；阶段证据不能排除其内部具体解码、编译、脏节点布局等机制。`blocker_`、`pre_frame:`、`paired_`、`fence_stage:` 等包装表达范围或依赖上下文，不各创建一套根因规则。`gc_completion_wait` 等公共展示别名的归一不能抹掉原始执行／等待证据差异。

## 6. 单个范围的根因分析过程

### 6.1 身份、范围和事实准备

1. Python 冻结请求、输入角色、来源身份、配置、实现及预算引用，并取得输入资产。
2. 原生单元校验 `native-analysis-unit-request/1`。当前单元 kind 为 `trace`、`fence-gap`、`startup`；操作归属及交互指标不意味着已有第四种单元 kind。
3. 原生加载或恢复源事实，保留输入顺序，建立共享索引；恢复不能把不兼容解析代次或实现身份视作有效命中。
4. 规划具体线程、帧、窗口和比较范围。Fence 观测、应用帧工作、启动整段及启动阶段不能混用分母或端点。
5. 查询五类状态、未知时长、同步函数、CPU／频率、等待与文件等事实，同时返回覆盖。B/E 调用区间与 C/S/F 计数／异步端点按各自语义解释。

### 6.2 五类状态与选择

内部稳定状态顺序为 `running`、`runnable`、`sleep`、`d`、`io`。测量中保留 `unknown_ns`，不能把未覆盖区间补成任一已知状态。

原生按正时长降序稳定排序，份额分母使用至少覆盖分析范围及已测状态／未知总量的时长。共用选择规则为：

- 第一项份额**严格大于 60%**：选择一项。
- 否则，前两项累计份额**严格大于 80%**：选择最多两项。
- 否则选择最多三项，实际数量不超过正时长状态数。

恰好 60% 或 80% 不满足对应的严格比较。原主状态保持在首位，其他选中状态随后追加。主要 Running 无充分解释时，可按既有 fallback 纳入达到分母 10% 的其他显著状态，最多仍为三项，避免隐藏真实等待。

有基线时，共用内核还使用调度状态增量和配对证据；没有正向增量的分支不能强行解释业务劣化。单侧占用与双侧差异是两种上下文，不能把“目标耗时较高”直接当作“该机制导致版本劣化”。

### 6.3 分状态裁决

| 状态 | 既有分析方向与优先关系 | 不能跨越的证据边界 |
| --- | --- | --- |
| Running | 供给不足 → 同 CPU 中断影响 → exclusive 函数工作 | 不凭墙钟父函数占用认定具体工作；未解释 Running 保持未知或线索 |
| Runnable | 当前优先级分支，否则 CPU 调度延迟；依赖链中另判优先级反转 | 使用真实优先级语义，不能由线程名或同 CPU 猜测 |
| Sleep | 检查 Java 锁及已证明等待依赖，按内核计划递归上游 | 唤醒关系不是根因本身；小锁不应阻断符合条件的后续依赖调查 |
| D | 使用与 D 区间关联的 caller／锁等待证据 | 仅 D 增加、没有可关联 caller 时不能确认具体锁 |
| IO | 已测 IO 状态及文件关联细化 | 没有文件身份不抹掉已证明 IO 等待，也不能虚构文件 |

Running 的中断分支还保留既有分支阈值与配对增量条件；统一 10% 是结论准入门槛，不替代各机制原有内部判定。函数候选排序、供给模型和配对贡献均由内核计算，Python 不能二次排名或覆盖。

### 6.4 等待依赖调查

```mermaid
flowchart TD
    A[当前线程 Sleep] --> B[已测锁与等待事实]
    B --> C{已有合法上游关联与范围}
    C -->|否| D[保留未知和缺失原因]
    C -->|是| E[按共享预算查询阻塞线程]
    E --> F[共用五状态内核分析上游]
    F --> G[将子根因贡献限制在实际阻塞贡献内]
    G --> H[保存依赖证明 子根因 与停止原因]
```

递归带祖先链、循环保护、节点／深度额度和取消检查。执行方没有函数点位时，有效调度事实仍可进入共用分析；只能声明工作内容未知，不能据空函数数组推断没有工作。

当前局部修复还规定：普通非 joint 路线中，已有合法子节点与正 blocker 贡献，且 Java 锁低于当前范围 10% 门槛时，小锁证据保留，但不能独占 Sleep 分支截断子链。显著锁、joint 比较及缺合法范围时的既有优先级保持；构建与回放状态见当前契约和台账。

子根因影响不得超出实际阻塞贡献；父等待、子执行以及多层父子函数不能简单相加。Buffer 背压还需要区分队列释放观测与延迟责任，不能把释放线程的全部工作都算到当前帧。

### 6.5 具体机制、量化与最终准入

具体工作、网络、GC、FFRT、IPC、资源和图形机制使用共用证据契约接入。每条机制分别检查对象身份、关系、完整性、状态交集、用户约束与预算，不通过其他机制成立来互相排除。

统一结论影响门槛由 `native/conclusion_impact.h` 定义：

```text
scope_duration_ns = end_ns - start_ns
impact_threshold_ns = ceil(scope_duration_ns / 10)
```

例如 33ms 范围门槛为 3.3ms，300ms 为 30ms；没有固定 1ms 或 10ms 下限。门槛分母是本次实际送入内核的分析范围，不能改用各参与线程自身点位长度。

1. 原始状态结论保留身份与测量；实测贡献不足门槛时为 `insufficient / measured_impact_below_frame_threshold`，并非反证。
2. 补充解释在原生归并后再次核验实测影响、约束及归属。候选估计不能充当实测贡献，缺失量化不是 0ms。
3. 未准入补充行可保留于 `native_frame_explanation_evidence`。部分生产器更早就有门槛，因此该数组不是全部微小点位的库存。
4. 原始主结论保持首位，补充解释可按已保存影响排序。粗状态与细机制存在覆盖关系，不能相加为解释覆盖或优化收益。
5. 源码参考只证明公开机制依据，不自动证明设备构建映射、当前调用归属或改法有效。

## 7. 不同分析入口如何复用

| 入口 | 范围和主流程 | 特有边界 |
| --- | --- | --- |
| 普通帧 | 应用帧及已证明相关阶段 → 共用状态和依赖内核 → 具体解释 | 不仅限制在 doFrame 内；扩展需有真实关联与既有预算 |
| Fence 窗口 | 先按身份反查应用帧；不足时使用既有时间回退，再分析实际候选帧 | 显式 TID 限定候选线程，不能直接把 Fence 区间当应用工作范围 |
| 多短帧窗口 | 保存窗口结论和逐候选帧已有证据 | 不将每个短帧强行视作独立异常；逐帧补充证据不累计为 Fence 原因或异常数量 |
| 启动 | 启动范围、真实阶段端点、主线程及已证明依赖／关联渲染线程 → 共用机制 | 整段结论与阶段指标分开，缺阶段端点保留未知，不能按阶段复制整段影响 |
| 操作与响应 | 使用明确操作归属、时间对齐和已实现指标／范围，复用相同机制 | 新 response 输入、跨操作因果等能力按契约逐项确认，不由目标类图推断已实现 |
| 版本比较 | 双侧基础测量、范围／帧匹配、增量和覆盖验证 → 共用比较与根因 | 匹配仅提供对应关系；不等于工作可比证明或跨版本因果 |

### 7.1 Fence 与同帧流水线的当前增量

2026-10-19 契约及工作区包含以下行为，不能泛化为完整端到端呈现能力：

- 原 doFrame 固定阈值路线优先；未命中时，同帧已关联主线程、RenderThread 和合成／提交阶段墙钟区间取并集，不能相加重叠耗时。
- 流水线可按既有固定阈值进入 long_frame；相对异常还须严格大于半阈值，有至少 3 个同线程／同进程／同已观测阶段集合的完整周边帧，达到其中位数 1.5 倍且增加至少 2ms。每侧最多 4 个、最多一秒内对照，不能为对照帧额外生成根因查询或检测计数。
- `frame_decision.pipeline_selection` 保存依据、区间、阶段集合及周边测量。超出主帧的关联阶段按 `fence_pipeline_stage` 进入同一查询／根因内核；不覆盖原 doFrame 时长或代表帧身份。
- 新流水线兜底路线的窗口首因，从所选帧及其阶段已支持首因中按已量化影响降序选择，同量保持原序；不相加贡献。原固定阈值路线首因不变。
- `target.application_frame_evidence` 只投影已有候选帧明细，固定标记 `fence_causal_claim=false`；缺明细保持未记录。

Buffer 提交、Fence 批次关联和逐 Buffer 目标可见呈现是不同证据强度。当前提交路径仍可保存 `presentation_claim=false`、`visual_jank_disposition=unresolved`；不能把关联成功写成确定已显示或确定丢帧。

### 7.2 启动阶段展示

已有受支持的应用首帧端点但缺响应边界时，报告可以只读展示“自启动开始至首帧观测端点”，标记 `observed_from_start`；不得改称“桌面送显至应用首帧”。首帧提交、绘制完成、Fence 等待结束和完整内容完成也不能互换。真实阶段齐全时沿用原分段口径。

## 8. 聚类、比较和报告

统计与根因解释分别保留血缘。异常／丢帧总数不依赖是否得到合格根因；finding 是被选择调查的集合，不能代替全量帧分母。目标零丢帧不等于可以省掉基线测量，未测基线不能按零输出完整净差。

原生归一机制别名、对象签名和动态包装；同一帧去重仍需保留多个真实线程、请求或锁组的详情。应用、用例、操作和版本上的汇总必须使用明确归属；批次级证据不能复制为每个子范围自己的结论。

根因报告通过 `root_cause_report.project_root_cause_evidence` 读取已有分组、逐帧结论、`hypothesis-validation/1` 检查和方案投影，生成 `root-cause-evidence/1`：

| 投影部分 | 内容 |
| --- | --- |
| `cases` | 原问题分组身份与顺序 |
| `samples` | 按观测身份关联的对象、影响、机制检查和缺口 |
| `scope_views` | 明确的应用／用例／操作范围目录，不是新聚类或全量统计 |

当前根因页有界展示最多 200 组、每范围 6 个样本、每样本 12 条检查、全页 4096 个唯一详情；省略需披露，不由展示子集估算总体。反证、不适用、未检查和证据不足分别展示，不能从静态 registry 的缺事件要求推断本次实际缺事件或最可能根因。

报告缩略图只使用已保存调度和真实唤醒端点；预览截断不等于求解事实被排除。处理建议只呈现已有原生准入且明确位置、变更和验证的方案；根因成立不自动授权源码修改或证明收益。

## 9. 合成示例：从状态到可发布结论

设某应用帧范围为 `[0, 50ms)`，测量为 Running 34ms、Runnable 10ms、Sleep 6ms，覆盖完整。以下是说明流程的合成条件，不是项目真实分析结果。

1. Running 为 68%，严格超过 60%，原始状态选择以 Running 为主。
2. 已有事实不满足供给与中断优先分支；函数选择内核支持 `decodeBitmap` 的 exclusive Running 26ms。
3. 当前范围统一门槛为 5ms，26ms 达到门槛。原始标题为 `decodeBitmap高负载`，次数与 26ms 放详情。
4. 若解码机制另有充分点位、状态及对象见证，可追加具体解码解释；父状态与解码贡献可能覆盖同一段时间，不能相加成 52ms。
5. 若函数点位只能解释 2ms，不能把剩余 32ms 归给它。原始 Running 可保持不充分，并按 fallback 检查达到 10% 的等待状态；不在报告层改选一个“看起来最像”的根因。

以下仅展示核心 hypothesis 的部分字段，不是可直接提交的原生请求，也不是新增 schema：

```json
{
  "mechanism": "function_load",
  "root_cause_id": "function_load",
  "status": "supported",
  "scheduler_state": "running",
  "observed_ns": 34000000,
  "impact_duration_ns": 26000000,
  "impact_threshold_ns": 5000000,
  "function": "decodeBitmap",
  "function_detail": {
    "name": "decodeBitmap",
    "exclusive_running_ns": 26000000,
    "calls": 4
  }
}
```

完整产物还需范围、来源、查询覆盖、原始事件、预算及版本血缘。上述数值不能单独证明减少解码次数、降低图片尺寸或改为异步是正确方案，这些需要业务输入和正确性条件。

## 10. 预算、缓存与效率约束

- 源事实和时间序列保持紧凑结构，同源索引／会话尽量复用，阶段间传递只读视图或紧凑引用，不复制、序列化大型 Trace。
- 查询身份包含准确来源、范围、线程、配置／实现与依赖上下文；相同内容不自动合并为同一次采集。
- 请求、预算收据与 continuation 一起恢复；重复的不可变查询不能修复缺失事实，也不能补充额度。
- 取消、深度／节点耗尽、覆盖不足和未完成分别保存停止原因；有界输出不伪装成完整调查。
- `analysis_unit.cpp` 当前人口调查轮次默认 3，可由合法 `iterative_analysis.max_rounds` 冻结配置调整；这不是依赖深度或额外查询额度，不能混用。
- 4000 份 Trace 的目标是单机 8 小时内，理想分布式 2–4 小时；这属于目标验收要求，不能由局部测试或单次速度推断已达标。

## 11. 当前边界与后续变更规则

| 已在当前代码／契约中存在 | 不能据此宣称完成 |
| --- | --- |
| C++ 共用状态裁决、依赖调查、机制计量与原生分析单元 | 所有采集格式、厂商点位和设备均具备完整事实 |
| 多入口共用机制、局部提交链和 Fence 关联 | 任意内容逐 Buffer 可见呈现、完整 GPU 因果链 |
| 有界工作证据、局部跨帧机会与部分建议生产代码 | 通用跨操作／跨应用因果、全部优化模式自动实施 |
| 离线源码知识、候选、评估与发布边界 | 普通任务在线 LLM 根因，或模型结论可覆盖确定性首因 |
| 运行端口、检查点及局部持久执行能力 | 控制台已切换完整分布式权威，或 4000 份吞吐已验收 |

新增／修改机制需先确认职责落点：已迁移内核直接修改 C++；已规划进入内核的职责随需求局部迁移；输入、运行、LLM 控制和发布等责任保留 Python。不得用 Python 临时业务规则覆盖内核或增加默认静默回退。

跨模块接口变化同时更新 [contracts.md](architecture-v1/contracts.md)、[UML 权威模型](architecture-v1/uml-model.json)和行为测试。规则业务变化须独立说明；结构重构不能改变输出、优先级、范围、预算或缓存身份。冻结基线不因回归失败重生。

## 12. 核验与维护入口

本文为静态设计梳理，未运行 C++ 构建、分析回归或真实 Trace，也未自动打开报告。以下是后续实现变更应选择的既有验证入口，不代表本次测试通过：

| 验证主题 | 现有入口 |
| --- | --- |
| 单元边界、真实源与编排 | `tests/test_native_unit_boundary.py`、`test_native_unit_sources_production.py`、`test_native_unit_orchestration.py` |
| 准入与阶段证据 | `tests/test_native_conclusion_orthogonality.py` |
| 帧、窗口和人口结果对照 | `tests/test_native_frame_report_parity.py`、`test_native_window_oracle_parity.py`、`test_native_population_oracle_parity.py` |
| 匹配与工作证据 | `tests/test_native_frame_matching_m02.py`、`test_native_work_evidence_u02.py` |
| 启动与根因投影 | `tests/test_native_startup_report_contract.py`、`test_startup_phase_status_projection.py`、`test_root_cause_report.py` |
| 当天在途行为 | `tests/test_native_fence_time_fallback.py`、`test_native_pipeline_long_frame.py`、`report_application_frame_evidence.test.cjs`；以实际候选构建与台账为准 |

涉及 C++ 的交付须实际构建并执行新原生调用路径，做行为对照及相关性能检查；仅 Python 投影测试或固定旧 DLL 通过不能证明新源码正确。现有测试失败与未完成项分别记录，不通过修改旧断言或输出基线掩盖。

进一步阅读：[前端投影约定](frontend-report-contract.md)、[帧机制与 Trace 映射](frame-mechanism-trace-map.md)、[Buffer 背压责任链](native-buffer-backpressure.md)、[原生构建](native-build.md)、[运行与改造记录](code-maintainability-review.md)。
