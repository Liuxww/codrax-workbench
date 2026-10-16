# 原生分析完整迁移：三 Agent 实施设计

> 后续分工已修订为四个不重叠任务，按 docs/agent-tasks/native-parallel-index.md
> 和 native-parallel-contract.md 执行。原生返回计算结论及有界证据；Python 负责
> 结果信封、任务图及报告装配。主接线进度见 native-parallel-main-delivery.md。
> 本文历史分工和报告字段归属若有冲突，以以上修订为准。

日期：2026-10-16。状态：待实施的统一设计，不是功能完成记录。

本轮由用户将三个任务分给独立 Agent，主 Agent 不再自行启动子 Agent。
三个 Agent 必须在同一源码版本上遵循本设计；主 Agent 负责接口协调、实际生产接线、
统一构建、集中验收和旧路径删除。不要以独立模块完成替代整条链路完成。

## 1. 完成目标和已有基础

完成后的两个入口是控制台和 `scripts/run_trace_vnext.py`，共用同一计算入口。
Python 冻结一个粗粒度分析单元后，只调用一次原生执行接口，得到可以发布的结论、
展示证据和恢复收据。原生调用期间不回到 Python 选择帧、查询事实、归属操作、
调查等待链、选择根因、匹配基线或计算影响。多个单元的全局统计也由原生汇总完成。

允许留在 Python 的职责：上传／共享／版本数据接入，下载和外部转换工具的进程管理，
读取用户 Excel／操作文件及冻结输入，任务和资源调度，已有授权和取消请求，
持久化／恢复／发布栅栏，显式历史选择与存储，受控外部模型调用和 HTML 展示。
读取输入记录不等于计算其帧归属；外部转换不等于保留 Python 事实构建状态机。

现有可复用基础：

- `native/fact_store.*`、`sys_decoder.cpp`：SYS 原生事实、只读视图、持久事实格式。
- `native/analysis_session.*`：ABI 2 显式窗口原型，不是生产整单元接口。
- `native/analysis_evidence.*`：选中作用域的证据 packet。
- `native/analysis_dependencies.*`：原生等待链和 postAndWait 分区；分区尚未接通完整帧流程。
- 既有 frame／mechanism／supplementary／scenario／pair／sequence／fence 数值内核。

已完成的验收仅为显式窗口：141 passed / 1 failed，失败是完整迁移门禁。
两份真实 SYS 的首根因指定字段和窗口统计一致，不是完整报告等价。
详见 [已有集成记录](native-analysis-integration-handoff.md)。

## 2. 原生调用粒度

分析单元沿用现有 `case_batches` 和冻结的比较候选边界，不重新按任意 Trace 数切分。
通常为同用例、同执行身份以及原比较契约所需的目标／基线来源集合。
没有可靠执行身份时，继续保留既有不可拆分的候选集合，不能为并发伪造身份。

目标 A/B 和基线 A/B 的数据组身份保留。不同次采集不强行逐帧配对。
单元内部包含所有必要的检测和基础帧盘点，不能因目标无 jank 或不在问题操作白名单
而遗漏操作对比所需的正常帧。深度取证仍遵守原冻结预算，不扩大为所有帧深查。

完整任务的跨语言计算次数应为：N 个未完成分析单元各一次执行，加必要的原生派生
结果汇总；恢复时只执行未完成单元。不是每个线程／帧／证据请求调用一次 Python 绑定。
读取最终结果、释放句柄、读取进度或提交取消不计作新的分析计算。

## 3. 职责和文件归属

| 负责人 | 计算职责 | 可编辑的主要实现 | 不负责的共享入口 |
| --- | --- | --- | --- |
| Agent 1 | 原生输入事实、自动范围与帧目录 | `fact_store.*`、`sys_decoder.cpp`、`trace_lexer.cpp`，新增 `unit_sources.*`、`unit_scopes.*` | 不改 `analysis_session.*`、Python engine／CLI／workbench、构建清单 |
| Agent 2 | 紧凑查询、联合线程、根因与补充调查、结论投影 | `analysis_evidence.*`、`analysis_dependencies.*`，新增 `unit_investigation.*`、`unit_verdict_projection.*` | 不改 `analysis_session.*`、Agent 1/3 的模块、Python 入口、构建清单 |
| Agent 3 | 操作／版本匹配、代表选择、逐样本验证、分组与统计 | 新增 `unit_comparison.*`、`unit_population.*`、`unit_operations.*` | 不改 `analysis_session.*`、解析器、证据／根因模块、Python 入口、构建清单 |
| 主 Agent | 统一内部契约、原生单元控制器、公开 ABI、生产入口、缓存与恢复、发布、最终验收 | `analysis_unit_contract.h`、`analysis_unit.*`、`analysis_session.*`、Python 薄绑定及入口、构建／安装清单、架构契约／图、集中测试 | 不另写与三个 Agent 并行演进的业务规则 |

已有 numeric kernel 如确需修改，先把准确文件名、原因和影响范围交主 Agent 协调归属。
不能让两个 Agent 同时编辑 `frame_engine.cpp`、`trace_engine.cpp` 或其他共享规则文件。
尽量从已有组合点接入，不能复制规则来避开文件冲突。

Python 旧计算模块先保留为显式 oracle。不得在各 Agent 完成局部模块时自行删除。
主 Agent 确认生产可达、完整对照通过且无消费者后统一删除被替代部分。
输入、运行、历史存储、报告布局等合法 Python 职责不随文件一起误删。

## 4. 统一接口与数据责任

主 Agent 落地 `native/analysis_unit_contract.h`，三个 Agent 依赖它，不各自定义另一套
Source／Observation／Receipt。接口变更先交主 Agent 更新本节及共享头文件，不能靠
类型强转、临时 JSON 中转或 Python 补算接通。

### 4.1 外部请求与返回

新增独立版本的整单元 ABI，不把现有显式窗口 ABI 2 的含义偷偷改变：

```cpp
int perfsage_analysis_unit_abi(); // 1
int perfsage_execute_analysis_unit(
    const char* request_utf8, size_t request_size,
    const uint32_t* cancelled, PerfsageAnalysisUnitResult* output);
int perfsage_reduce_analysis_units(
    const char* request_utf8, size_t request_size,
    const uint32_t* cancelled, PerfsageAnalysisUnitResult* output);
void perfsage_analysis_unit_result_free(void* owner);
```

请求是冻结的输入描述，不含预先计算的帧、查询结果或根因。沿用现有 import／任务快照
中的来源描述、配置、外部 metrics、Excel 行、local_scopes、comparison_context、
辅助元数据引用、约束和显式历史选择；原有字段含义、身份和顺序不得改变。
新增 envelope 的 schema 为 `native-analysis-unit-request/1`，至少包括：

| 字段 | 内容／所有者 |
| --- | --- |
| `unit_identity`、`analysis_fingerprint`、`attempt` | 主 Agent 从现有任务／单元身份冻结；不能用批次序号替代观测身份 |
| `manifest` | 该单元原有 sources／metrics／local_scopes／comparison_context／config 等冻结输入；不是 raw Trace 字典 |
| `kind`、`rows` | 原有 trace／fence-window／startup 模式与输入行；Excel 直接提供窗口，不能增加第二套窗口输入 |
| `budget_receipt` | 既有预算身份与已提交消费；没有时沿用原新任务初始语义 |
| `input_assets` | 已准备的本地 Trace／官方工具 DB／辅助输入引用及身份；不传执行代码 |

返回 envelope schema 为 `native-analysis-unit-result/1`：

- `analysis`：原有对应入口的业务结果字段；字段名、首根因、顺序、统计语义保持。
- `receipt`：恢复和跨单元汇总所需的完整派生收据及已有预算消费，不含原生指针。
- `continuation`：未完成调查所需的原有 frontier、身份、覆盖、预算及事实资产引用。
- `diagnostics`：阶段耗时、质量、资源和未完成原因；不作为业务结论支持证据。

外层 schema 是传输版本，不更改现有业务缓存版本或冻结报告协议。
新结果句柄使用自己的释放函数，不能交给显式窗口 ABI 2 的结果释放器。
预算、语义版本和输入身份进入原有缓存／恢复身份；不得因路径相同复用另一侧结果。
取消、输入无效和不可重试错误不发布半个成功结果；原来允许逐来源部分失败的模式
继续返回相同粒度的明确失败记录，不能将有效兄弟来源一起伪装成正常或全部丢弃。

### 4.2 内部类型与函数边界

内部重用 `facts::Store` 的只读 typed view 和既有 packed query 列。
`SourceSet` 持有事实与解析期索引的原生所有权；Agent 2 的查询 session 持有查询索引，
并且不得比被借用的 SourceSet 活得更久。`ScopePlan` 只持有范围与身份。
全量帧目录使用 `FrameDirectoryRow` 紧凑列／字典，`frame_inventory` 仅存摘要与覆盖；
不能为每个正常帧先构造大型 Value 字典。`detection_state=-1` 保留未测／未知，不能
通过默认布尔 false 归入正常。多线程责任范围的查询按实际线程分别提交。
范围计划须包含旧流程实际需要的基础测量，不能把深查代表计划当基础测量白名单。
完整目录、基础测量和深查三者分别保存：仅需帧边界的操作盘点可读取紧凑目录，
需要调度／资源证据的比较项按原策略测量；不能为了保留目录而让所有正常帧都深查。
`ScopeEvidence` 持有紧凑列／名称字典及生命周期，不构造整份 raw JSON。
`ComparisonPlan` 只含匹配状态、原始测量、差异及取证请求，不裁决根因。
`InvestigationResults` 含已裁决根因、追加解释及逐机制取证收据。
`UnitReceipt` 是可持久化派生结果，不携带 Trace 事件全集或进程内句柄。

以下是责任签名；具体参数类型在共享头文件中冻结，不能把完整服务容器传给模块：

| 模块 | 输入 | 输出 | 负责人 |
| --- | --- | --- | --- |
| `load_sources` | 来源／准备资产描述、解析预算、取消视图 | `SourceSet`；逐来源诊断 | 1 |
| `plan_scopes` | 只读来源、冻结模式／metrics／窗口、范围策略 | `ScopePlan`；帧目录、检测和关联状态 | 1 |
| `measure_scopes` | 只读来源、范围计划、查询策略、预算 | `ScopeEvidence`；原始测量与覆盖 | 2 |
| `plan_comparisons` | 范围、测量、比较契约和 local_scopes | `ComparisonPlan`；操作绑定和深查计划 | 3 |
| `investigate_scopes` | 原生查询窄接口、范围／比较计划、分析策略、预算 | `InvestigationResults`；结论与收据 | 2 |
| `validate_population` | 测量、调查结果、窄查询接口、验证策略／预算 | 逐样本验证、分组、影响和单元派生收据 | 3 |
| `reduce_receipts` | 有序有效收据、冻结全局策略、显式历史证据 | 全任务分组／操作对比／统计和覆盖 | 3 |
| `execute_unit` | 外部冻结请求、取消视图 | 完整外部返回 | 主 Agent |

函数边界是 C++ 内部模块调用，不是 Python 分阶段 API。迭代补证、残差代表选择、
等待链递归和再次验证均由原生单元控制器推进。Agent 3 如需补证，只提交结构化请求到
Agent 2 的窄查询接口，不能反过来调用 Python engine 或读取报告字符串判因。

### 4.3 字段生产者与消费顺序

| 数据 | 唯一生产者 | 后续消费者 |
| --- | --- | --- |
| 来源事实／能力／时钟锚点／质量 | 1 | 1/2/3 只读 |
| 自动帧目录、窗口候选、启动里程碑范围 | 1 | 2/3 |
| 调度／函数／资源原始测量、完整覆盖 | 2 | 3 比较；2 规则 |
| 操作绑定、比较匹配、差异、代表计划 | 3 | 2 调查 |
| postAndWait 责任分区及实际证据范围 | 2 | 2 规则；3 去重归因 |
| 原始首根因、补充解释、取证收据 | 2 | 3 验证和聚合 |
| 逐样本验证、解释覆盖、影响、分组 | 3 | 主 Agent 只发布 |
| 最终检查点身份、提交栅栏、恢复调度 | 主 Agent | 原生单元读取冻结恢复描述 |

基础测量在比较前完成；差异根因在比较后计算。不能先算绝对根因，再以 Python 覆盖
为相对根因。启动根因、启动里程碑比较和窗口结果分别由 2／3／主 Agent 的发布适配负责，
不能成为三个 Agent 都遗漏的特殊入口。

查询的范围、profile、来源和预算必须校验。`ScopeRequest.ranges` 是同一来源、同一
tid 的多个半开区间，不能带另一线程的范围冒充同一查询；联合线程由 Agent 2 在原生
模块内组合。ScopeEvidence 的列宽沿用既有内核 ABI，名称字典借用须有相同生命周期。
`budget_state` 只记录原有预算语义，不能顺手引入新预算池或改变每窗口／任务的共享规则。

## 5. 必须保持的业务行为

1. 所有时间使用原 ns／us 精度和半开区间；真实时钟锚点、文件名规则和原有回退优先级
   保持，不把 `@` 后数字解释为时间，不假定第一事件等同真实采集开始的证明。
2. Fence 恢复既有应用侧选帧优先顺序及原兜底，两者找到均属有效；关联失败不抹掉
   呈现异常。联合线程按已有平台规则和 postAndWait 责任转移，不相加主线程 Sleep。
3. 根因阈值、候选顺序、Binder 父归因、Running 高负载含义、非栈 marker 排除均保持。
   首根因名称、顺序和候选影响字段沿用既有规则，不借迁移修正业务口径。
4. 多机制可以并存。支持、反证、未检查、证据不足、不适用分开；反证必须是当前机制
   的完整检查结果，不能因另一机制成立或缺少覆盖证明就给出反证／充分检查。
5. 操作帧全集与问题操作展示分开；保留正常、未验证、离群和不可比样本，不能只剩一个
   执行 ID。按观测身份去重影响，不能把被关联的线程或多组数据重复相加。
6. LLM／Codrax 引用证据不等于因果已证实；新增结果只追加解释或独立候选，不覆盖
   首根因、不进入已确认影响统计。预留现有受控接口，不在本轮接任意代码执行。
7. 事实能力缺失、预算耗尽、解析失败、关联不明和统计未覆盖均明确保留未知／缺口；
   不能补零当正常，不能把未调查当排除。规则升级另行变更，不更新冻结基线消除失败。

## 6. 主 Agent 的实际生产接线

主 Agent 必须同时完成以下调用链，而不是只新增导出函数：

```text
控制台 submit/execute_window_task ─┐
                                ├─ 冻结单元／准备输入／复用有效收据
run_trace_vnext → vnext CLI ──────┘             │
                                              ▼
                  Python 薄绑定 → C++ execute_analysis_unit
                                      │
                         1 来源／范围 → 2 测量 → 3 匹配
                                      │
                         2 调查 ↔ 3 补证／逐样本验证
                                      │
                              完整结论＋派生收据
                                      ▼
                   Python 原子保存／恢复／发布栅栏
                                      │
                          C++ reduce_analysis_units
                                      ▼
                  既有报告／历史存储／下载／任务状态
```

窗口 Fence、自动 Fence、普通 Trace 和启动任务都必须接通。不能只更换
`_calculate_run_roots`，却保留 Python `_prepare_run_facts`／`_extract_run_evidence`
负责计算。也不能保留 `publish_case_receipts` 中的 Python 分组和验证，仅把最终数字
送 C++ 相加。报告展示只消费已经计算好的字段，不重开 Trace 隐式补证。

保留现有来源获取／工作集释放、配置 worker 上限、预算身份、部分失败粒度、
检查点提交、取消和 owner/attempt 栅栏。不添加新的 worker 概念或私自改变调度通道。
缓存缺 ABI 必须报明确错误，不静默调用旧 Python 求解；参考路径只显式用于 oracle。
已完成派生收据可复用；未完成且需要恢复的原事实／索引按既有保留规则处理。

旧任务缺少新 envelope 时，由主 Agent 做数据协议适配或给出明确版本不兼容，不能
以旧任务为理由默认重进旧 Python 计算链。不可将两套独立演进的生产求解器长期并存。
现有 ABI 2 原型测试与新的生产验收入口应明确区分：完整迁移门禁须验证新的实际入口，
不能把原型的 coverage 值改为 true 来消除失败；也不能删除门禁而无替代的完整行为检查。

## 7. 实施与交付顺序

1. 主 Agent 先冻结共享头文件、输入 envelope、原输出 fixture 和接口字段责任。
   三个 Agent 先回报现有职责映射与接口缺项，存在缺项时由主 Agent 一处修订。
2. 三个 Agent 按归属实现完整模块，编写行为对照样例和调用检测，不自行运行全仓验收。
   可做编译／链接检查来排除接口错误，但不能宣称完成生产等价。
3. Agent 1 先交来源和范围接口，Agent 2/3 随后交查询／比较／调查／汇总接口。
   不用虚构零结果、空列表、固定 supported 或 TODO 分支充当依赖实现。
4. 主 Agent 接通真实控制器、两个入口及所有模式，补齐取消／恢复／收据／发布适配，
   同步 CMake、构建脚本、wheel 原生源码资产、doctor 和架构类图。
5. 三个模块和生产接线全部完成后，统一构建并集中验收。发现失败先归因后修复，
   只针对必要修复复测；不靠改冻结 baseline、跳过用例或填写完成标记放行。
6. 主 Agent 删除确认无消费者的旧 Python 计算实现，并再次检查入口确实只走新路径。
   删除后发生的新失败须解决；不能保留隐式回退来使测试通过。

每个 Agent 交付必须列出：改动文件、真实实现入口及其调用方式、输入输出契约、
保留的既有语义、测试样例位置、需要主 Agent 接线的准确位置、已知缺项。
“没有运行统一验收”如实标记，不能写成“全部通过”。共享文件变更需求单独列出。

## 8. 集中验收与上线门禁

| 验收 | 必须证明的内容 |
| --- | --- |
| 实际入口 | 控制台与脚本、自动／Excel／启动／Fence／续查均调用新单元接口；禁用 Python 中间计算函数后仍成功 |
| 完整行为 | 原首根因名称／顺序／详情、追加结论、机制收据、操作、分组、覆盖率、影响、完整报告业务字段等价；不能只比较首根因 5 个字段 |
| 事实 | 支持格式逐族事实、时间精度、异常流、生命周期、缺事件、缺字段及未知状态保持 |
| 联合范围 | 多短帧／典型长帧、主／渲染责任转移、关联失败、平台差异及旧兜底范围均保持 |
| 操作与版本 | 多执行 ID、目标 AB／基线 AB、正常反例、不明操作、未测基线、不可比及观测去重 |
| 生命周期 | 预算耗尽、调用中取消、进程崩溃、恢复、重复提交、并发、迟到结果与发布栅栏 |
| 安装与部署 | 从 wheel 安装并构建实际原生库；Windows 当前开发环境和可用 Linux 环境分别记录 |
| 性能与规模 | 同批不同内容、不同规模 Trace 的完整任务耗时、进程峰值内存、吞吐、读写与缓存；4000 份规模目标按已冻结环境另验 |

只移除明确允许的运行噪声字段，例如墙钟、进程 ID、资源采样时间。原输出 fixture
在改造前冻结并保留来源版本；不可把业务差异加入忽略列表。报告页面文本与统计字段
也要检查，不能仅用 JSON 可解析或 CLI 返回码为 0 代替结论等价。

前轮真实窗口数字不能外推为完整任务收益。冷缓存必须记录实际清理／隔离方法；
不能用新目录、SHA256 预读或新进程冒充 OS 冷缓存。缓存命中与否分别留证。
Linux、商业环境或实际规模无法运行时列为待验，不称为完成对应环境的验收。

### 交付提示词

生产实际输入、结果字段归属、收据文件引用与续查数据形状见
[主控制器集成 IO 补充](agent-tasks/native-completion-integration-io.md)。
模块交付必须覆盖该协议，不能只对内嵌局部数据通过 smoke。

- [Agent 1：事实与范围](agent-tasks/native-completion-agent-1.md)
- [Agent 2：查询与调查](agent-tasks/native-completion-agent-2.md)
- [Agent 3：比较、操作与统计](agent-tasks/native-completion-agent-3.md)

主 Agent 负责把各交付与本设计逐项核对；任何未满足项仍是整项任务未完成。
