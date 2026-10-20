# A10 绘研交接

## RG8 六项返修与补证：F01 / F03 / R02 / R03 / R05 / P05（2026-10-18）

任务：用户继续派发的A10六项研究返修，不扩线上规则或R14。实施前局部设计已写入
[返修说明](A10-RG8-revision.md)，最终逐项来源/接口/待补边见
[机器复审件](A10-RG8-revision.json)及[字节成本](A10-RG8-costs.md)。
原接收件与U01/U02历史保留；只新增上述A10文件、本节及自己的
`outputs/sprint-20261018-a10/rg8-revision/`，不改RG8、RP作者、登记、契约、源码和基线。

本次实际纠正：F01改为Java ID#包围JNI，区分pre-density/最终输出/建议尺寸、字段/来源/有效输入身份，
补setter原尺寸、密度、截断碰撞、重入及错线程；F03拆准备/请求/worker/等待/GPU轴，
核出GL Fence等待失败后仍可能return true，Vulkan lambda宏名为operator()，不按外层函数名冒认。
R02保留marker_calls/union，缺完整业务人口/规模/覆盖/口径则unit_cost=null；
R03把共享元数据、supports收紧、低门槛计数和regex缓存分开，保持两路准入/顺序/输出。
R05统一42符号，固定BoringSSL公共SHA包装→BCM内部实现、digest/HMAC/AEAD、libcore/Gson/Moshi；
MessageDigest.doFinal在固定类中不存在，Moshi.adapter不是parse执行，未获实捕发射或构建映射的不准入。
P05固定Linux v6.6 irq/softirq/ipi字段及调用点，发现当前Builder::event未留IRQ name/ret，
保留同CPU×目标Running×scope和原覆盖，不按vector名归责。

实际调用/检查：32份固定源码正文均核Git blob SHA-1、commit:path与SHA-256；
42符号逐项清单及24设计反例（设计例不冒充已执行行为测试）。
封存Trace.h在本机Clang22.1.7编译Android arm64/armv7 IR，两目标均核出
ImageDecoder_nDecodeBitmap / allocateHardwareBitmap / onUploadHardwareBitmap / lambda operator()。
新建独立exe直接编译当前supplementary_work.cpp与interval_sets.cpp，走ABI2正式核函数→列读取，
四个内核断言：calls1→2并集仍10；同ID扩命中并集2→6。不是完整Trace→诊断链验收。
同一exe编译真实头与未改动CompactRows::append/WorkRule摘录，实测96B/96B/16B布局、
容量/来源池1,310,876 requested bytes、regex构造260/13且同搜索1040/命中60，
P05的1024行保留请求127551/182532/486851B（现状/共享名补字段/独有长名补字段）。
首轮regex未预热32B未归零断言失败与随后修正归档；最终构建/运行退出0，9个生产输入前后SHA一致。
数值是本机预热模型的allocator-requested bytes，不等于生产USS、冷启动性能或设备收益。
最终完整性、JSON/Python语法与本地链接检查见
[final-check.json](../../../outputs/sprint-20261018-a10/rg8-revision/final-check.json)。

版本/接线：无生产契约/ABI/缓存/额度变更；原supplementary ABI2复用。
固定源码→控制流/发射→原核算例/成本→六项机器复审件→本handoff已形成共享证据链，
没有新在线规则接线、旧DLL或Python业务回退。内部拟上限4096行/类、4候选/行、深度32、
来源池256KiB、额外payload硬门2MiB；公共预算映射未获准，不扩主调查。

准确所有权核对：ledger中fact_store/analysis_evidence仍RS2-2，
unit_sources/unit_supplementary_explanations仍RS2-4，unit_image_solution仍RS2-3。
A01-V04只申请Store::save等写入函数；A02-V03只申请load_sources准备循环，
均不等于IRQ解析或整文件移交；后续代码变更先由A00逐函数交接。

交A05：F02继续你独占，消费三个尺寸轴与新反例；F03缺请求/worker/API结果/Buffer代次边不据名称发动作；
R02无单位成本收益，R03不静默收紧supports；P05无driver/权限/回退证据不提供关中断/绑核动作。
交A17：消费固定版本、42符号和实际发射/构建缺口，继续处理原E01能力登记纠正及W01 P03/P04冲突；
本次未改登记或替你确认设备部署。计量公共合同交A03/M03/RP16与A00对齐。

**提交RG8复审，等待裁决**：共享文件已落地；未收到RG8/A05/A17本次回执，未改review裁决。
仍待目标设备manifest/compiler/build-id、provider/采集/符号化、真实输入身份、完整请求边、
kernel/handler/device/采集完整性和可控动作证明。正式原始合成输入→产品原生→保存读回的
正反例/预算/取消恢复验收，在研究准入及原owner实现后完成；本次不冒称该项通过。
首根因/计量/预算/取消恢复/冻结基线未变，不恢复R14、不自动开展下一任务。

## RG8 逐项 owner 接收：RP29 / RP30 / RP31.P05（2026-10-18）

### 本次实施设计与认领边界

本次接收用户明确交来的11项：5项限定accepted、4项revise、2项needs_evidence。
只写本节、`A10-RG8-intake.md`、`A10-RG8-intake.json`及
`outputs/sprint-20261018-a10/rg8-intake/`下的本次证据/静态核对材料。
不修改RG8/RP作者产物、A05/A17交接、原台账、知识登记、公共契约、RS2/源码/测试或冻结基线。
不因专题owner接管fact_store、unit_sources或他人图片/方案模块；不恢复R14。

实际接缝：图片沿`prepare_image_change → prepare_resource_change →
OptimizationEvidence::resolve_checked/SourceSnapshotVerifier::verify_block`复用；
网页/媒体只读`ContentPathIndex`生产者和目标范围；数据沿原
`supplementary_mask`与`function_work_causes`/`supplementary_work`两路分别核；
中断复用`analysis_evidence`同CPU/目标Running交集与原裁决，不新增解析或内核规则。

读取RG8顶层历史及append_only_rounds，按最后一条同proposal_key裁决构成当前视图；
封存实际审查/作者/生产锚点摘要，另读取现有reviewed_decisions登记快照供A17对账。
accepted只接限定复用/补证边界；revise/needs_evidence只交逐项返修设计与缺失资料。
与A05通过此独占接收件给出具体字段、反例与owner边界；不代写其F02/A01/R01。
所有新增规则、拒绝条件、符号匹配和成本投影仍未准入在线路径，后续实际计算/解析
须共用C++且经原始合成输入→正式原生路径验收，不能以本次静态核对替代。

### 交付结果

已完成本次11项的**owner接收与局部返修设计**，没有将返修/待证提案晋升为accepted或在线规则。
详见[A10-RG8-intake.md](A10-RG8-intake.md)与[A10-RG8-intake.json](A10-RG8-intake.json)。

- 实际叠加RG8顶层历史与append_only_rounds：最后裁决轮4、追加完整性轮5；
  绑定当前作者MD/JSON摘要。限定5 accepted、4 revise、2 needs_evidence，每项唯一owner仍A10。
- 实际查询既有`research_pool.reviewed_decisions(owner='A10',snapshot=固定路径)`，
  封存snapshot `d28a561aeba4506c47d07d5702919e34701d2acdd6b1b0eaba4d95fc08d77a42`、
  revision12、A10范围40项至本次`registered-view.json`。这是原登记视图，不是本次向A17写入了11项。
- E01已经提供K01陈旧note的当前代码证据：ImageDecoder target/reuse、BitmapFactory采样、
  image_target_size路由和最终源码验证均存在；设备部署、当前DLL验证与收益未知，三项原gap不关闭。
- W01发现实际交叉引用冲突：RP08.P03是RNOH，RP08.P04才是ArkWeb。本次保留原引用，
  交A17/RG8核对，不静默替换键或据此声称P04已获准入。
- F01/F03、R02/R03补齐逐条件返修稿；R04/R05/P05及媒体/网页给出具体来源/构建/目标身份/成本请求。
  八条反例按RG8限缩，未审Skia等依赖保持未知。A05的A01/F02/R01仍由A05独占。
- 与A05的协作件已放共享交接：before-desired/pre-density、measured-output-before、proposed-target-after
  分开；新旧目标不同不自动拒绝；marker比值不供动作/收益；纯共享表不暗中收紧准入。
  供A17接收登记纠正证据和P03/P04冲突请求。当前工具清单没有跨聊天发送能力，未发送消息，
  也未收到两方对此件的确认，不能写成跨owner对齐完成。

实际检查：

```powershell
& runtime/venv/Scripts/python.exe -u outputs/sprint-20261018-a10/rg8-intake/check_intake.py
```

`check.json`记录errors=[]，11项作者摘要/owner/最后裁决/实际源码锚点核对通过；
6个元数据破坏反例均被拒绝（错owner、accepted冒充在线批准、作者摘要错配、假原生通过、
静默换P03/P04、恢复R14）。另封存两个离线算例：10ms同工作加内层marker后并集仍10、
calls1→2而比值10→5；同json_parse ID扩命中[3,7)后原[0,2)并集2→6。
这不是原始Trace→内核业务验收，也不是新的Python根因实现。

证据位于`outputs/sprint-20261018-a10/rg8-intake/{check.json,registered-view.json,
logic-counterexamples.json}`，核对脚本只用于元数据/源文件，不在生产调用链。
读取本地固定ImageDecoder Git正文的一次尝试在15秒超时；未取得新正文、没有继续构建或
用不固定网页代替，也不声称blob缺失/所有版本不可观测。lambda宏名/真实字节成本、frameworks/av、
OH media、Chromium/ArkWeb、摘要/AEAD库与kernel/handler依然待具体补证。

本次无C++/Python产品代码、RS2/原作者/知识/公共合同/UML/台账/冻结输出改动，
没有新查询、新DLL/旧DLL加载、重型基准、部署、报告打开或业务应用修改。
后续工程实现须另行准入并由原始合成输入走正式原生链验证，不能只构造diagnosis。
不恢复R14，不自动开展未分配任务。

## U01：冻结三类问题分析的覆盖与取证合同

### 开工实施设计与所有权（2026-10-18）

- 本次只执行 U01，写入本交接及同目录 `A10-U01-analysis-contract.md`、`A10-U01-coverage.json` 和本任务静态核对收据；不实施 U02/R12/R13/R14。
- 输入依据：完整阅读根 AGENTS、implementation-v2/README、priority-and-depth；核对 work-items/U01、design-addendum/D12/D16、design-inventory、G00 映射及 K01 实际产物。公共 contracts/UML/ledger 由 A00 合入，公共原生头由 A01 合入；RS2、V02 等在途所有权优先。
- 实际职责映射：`native_execution._request/_execute_jobs` → `native_unit.execute` → `analysis_unit.cpp::execute_unit` → `plan_scopes/measure_scopes/investigate_scopes` → `unit_business.cpp::project_native_frame_explanations` → 既有保存/只读发布。U01 只登记这条链的实际函数与字段，不新增计算路径。
- 局部设计：逐个登记生产结论 ID/动态族、四类 scope、所需事实与身份、有向依赖、反例、可观测但未接线及私有缺边；复用 `ScopeDescriptor/ScopeEvidence/ScopeRequest/ScopeQueryPort` 的半开 ns 与 lifetime。提出附加 `analysis-depth-summary/1`、只读紧凑 WorkEvidence 及窄动作映射，交 U-WORK/A00 对齐；不将设计名称视为已注册 API。
- 分支/异常：身份或时钟不可靠时不连边；非关键工作不转为可消减延迟；缺采集/不支持/预算/取消/冲突分开；未知动作只生成待办。新维度内部上限须在设计中给出，未对齐前启用额度为零，不借结构重构扩大主调查。
- 持久化：只设计保存摘要、必要关系和 EvidenceRef，不复制逐事件 Trace/函数树；复用现有分析/检查点发布边界，最终字段位置须 A01/A02/A07 消费确认。
- 版本：设计文件采用 `u01-analysis-contract/1` 与 `u01-analysis-coverage/1`；不得修改现有 request/reduce/analysis/repair-proposal、事实缓存、ABI、知识版本或冻结输出。
- 验收：完整链、缺边、错身份、时间相邻无依赖、非关键路径、预算/取消均有独立设计实例；静态核对实际符号/锚点、机制清单、K01 引用和责任 owner。U01 不用旧 DLL、Python oracle 或文档例子冒充原生行为验收。

### 前置实际核对

- G00：A00-handoff 的 G00 节、g00-design-map、core-check.json/audit.json/tests-user.xml 均存在；core-check.errors=[]。该收据只证明协调检查，不证明本次业务实现。
- K01：A17-handoff/K01 及 `knowledge_coverage_matrix.json`、`coverage_matrix.py`、测试文件均存在。台账仍显示 K01 design/awaiting_handoff，与实际交付不同；交 A00 登记，不由 A10 改台账或自称前置已在台账完成。
- 本次实际运行 K01 `validate()` 检出 1 项漂移：新增 `src/perfsage/knowledge/research_pool_index.json` 尚未登记到 K01 artifact 清单。保留原件；U01 绑定实际摘要并记录该项，不把 K01 历史 0 问题直接引用为当前通过。

### 收尾记录

### 最终交付与实际修改

本次完成 **U01 的覆盖盘点与局部合同设计交付**；公共接口仍待 U-WORK 消费确认，不宣称 U02 或后续机制实现完成。

| 产物 | 实际内容 |
| --- | --- |
| [A10-U01-analysis-contract.md](A10-U01-analysis-contract.md) | 实际入口/原生调用、四范围边界、WorkEvidence列/身份/生命周期/CSR关系、两生产签名及WorkIdentityView、summary状态/人口/持久化、9种窄动作、已有预算及新增内部上限、6个机制包、8条商业/框架/呈现缺边、11个设计验收例 |
| [A10-U01-coverage.json](A10-U01-coverage.json) | 109个结论ID/别名/动态族/提交与未知出口条目（**不是109种已支持根因**）；完整覆盖实际17核心ID、17 Rule、13 AOSP Definition、13 WorkRule，保留公开阶段/额外族；13组事实/身份/方向/反例合同；75个K01原gap逐项给实际接缝、唯一主实现owner与协作方；4个本次局部接口缺口，17组研究源码pin、70项实际来源文件摘要 |
| [A10-U01-audit.py](A10-U01-audit.py) | 只读源文件与本任务元数据的静态审计；负例验证遗漏既有ID、误报响应已实现、缺owner、虚授查询额度、设计例冒充原生通过、缺事实身份合同和漏gap均被拒绝。不在生产/分析热路径加载 |
| [A10-U01-check.json](A10-U01-check.json) | 静态核对收据、计数、负例、在途源码漂移及本合同/覆盖/审计摘要 |
| 本文 | 开工设计、前置差异、真实调用、检查和待对齐接口 |

K01首次检查的研究索引制品漂移随后由上游并发修改解决：再次validate为0问题，制品清单由交接历史的26项变为当前27项；A10没有修改K01文件。原台账的K01仍为design/awaiting_handoff，需A00登记实际产物，不能因其字段过时忽略实际交接。研究池32题目已存在，初查没有RP/RG交付，不把题目当已审查的新机制输入。

### 真实调用与已接线边界

- **本次真实执行的是设计审计**：本任务audit读取实际C++声明、结论映射、K01矩阵和研究索引，生成/核对本任务覆盖JSON及收据；K01测试实际加载其元数据校验器。没有新增产品查询/根因/ABI或生产调用。
- **复用的生产链是源码核对**：`native_execution._request/_execute_jobs` → 根包 `native_unit.execute` → `analysis_unit.cpp::execute_unit` → `plan_scopes` / `measure_scopes` / `investigate_scopes` → `project_native_frame_explanations` → 既有保存与只读报告。普通/窗口/启动已有共同入口；operation_bindings已有，显式响应慢objective及端点结果尚未接线。
- `ScopeEvidence` 的9/6/2/3/6宽借用列、names、lifetime、coverage/fact_family_status和原生query profiles已有；WorkIdentityView/WorkEvidenceView、collect_work_evidence/project_analysis_depth及两个新summary位置均为本次提案，不能导入调用。
- 新动作是宿主登记提案，未知动作只产待办。原query端口并无全单元调用计数，LifecycleFactsSource的used每次query重置；新增支线启用次数固定0，待对齐后才实施，不借旧256节点/IO截断容量扩预算。
- 具体当前异常也已核对：UnitQueryPort::execute对非零query状态统一runtime_error，不能擅自假设status=2已单独映射取消；生命周期/整单元取消传播由后续U02/N01检查。本次不修公共或在途文件。

### 版本／接口提交

- 本任务设计：`u01-analysis-contract/1`、`u01-analysis-coverage/1`、`u01-static-design-check/1`。
- 提交领航的待接入语义：`analysis-depth-summary/1`、内部`work-evidence-view/1`、必要摘要`work-evidence-summary/1`；拟存`analysis.analysis_depth_summary/work_evidence_summary`，消费者未对齐前不是生产schema。
- 保持原request/1、reduce/1、analysis/1、repair-proposal/1、`optimization-knowledge/4-resource-solutions`、`public-mechanisms/9-hitrace-envelope`、原生ABI、事实缓存和冻结基线。本次没有构建/加载/替换DLL，也未以Python业务回退验收。
- **U-WORK待对齐**：A00统一合contracts/UML/ledger；A01确认公共头/实际构建、源代际与寿命；A06确认work身份和跨范围消费；A11确认启动/响应范围；A02确认保存/恢复与结果位置；A07确认只读投影。RS2/V02相关接缝交原owner合入。提案在本handoff和局部合同，不覆盖公共文件。

### 实际检查与结果

仓库根目录，维护解释器 `runtime/venv/Scripts/python.exe`：

```powershell
& runtime/venv/Scripts/python.exe docs/agent-tasks/sprint-20261018/A10-U01-audit.py
& runtime/venv/Scripts/python.exe -m pytest tests/test_knowledge_coverage_matrix.py -q -p no:cacheprovider
git diff --check -- docs/agent-tasks/sprint-20261018/A10-handoff.md docs/agent-tasks/sprint-20261018/A10-U01-analysis-contract.md docs/agent-tasks/sprint-20261018/A10-U01-audit.py docs/agent-tasks/sprint-20261018/A10-U01-coverage.json docs/agent-tasks/sprint-20261018/A10-U01-check.json
```

- 正式静态审计：errors=[]；109条、75gap、13合同profile、70项来源文件摘要、11设计例；7个负例全部拒绝。收据区分并发源码漂移，最后结果以A10-U01-check.json为准；不重生成产品冻结基线。
- K01既有测试实际 **22 passed，1.89秒**；稍后validate再次返回空问题集。不是C++或Trace分析验收。
- 初版本地审计发现自身锚点不精确：work_rules实际是vector而非数组、foundation-status实际是CLI分支而非同名函数；已按源码修正。设计边界的空required_facts明确为不适用，不伪造缺失事实；商业桥另补实际所需身份。未改被检查的业务代码或测试期望。
- 文档、JSON、源码锚点与空白检查仅说明设计一致性；11个设计例尚待后续真实原生用例实现。未跑产品/全仓回归、原生构建、真实Trace、4000份性能或商业兼容性验收。
- 新增文件不计入普通git diff，因此另以Python逐项检查本任务5个文件的UTF-8、JSON解析、审计脚本语法、末尾换行、行尾空白和相对文档链接，结果空错误列表；`git status --short -- docs/agent-tasks/sprint-20261018/A10*`只列本任务5项未跟踪交付，未暂存或提交。

### 成本、剩余与交接

本次成本只来自有界仓库元数据/源码读取、静态清单及测试，不改变Trace解析/查询/运行驻留或资源配置，不声明性能收益。覆盖文件是设计清单，不是逐事件WorkEvidence；实际WorkEvidence按8MiB派生列/256KiB新字符串等内部设计上限，未对齐的新事实查询额度0，均尚未实现。

| 剩余项 | owner与明确边界 |
| --- | --- |
| 登记K01实际交付、U01证据与公共合同/UML消费确认 | A00；不由A10改权威台账 |
| WorkEvidence/summary生产与既有事实接缝 | A10/U02，公共挂钩A01，生产保存A02；本次没有自动开工 |
| startup预算名字/计量及取消传播的实际整链核对 | A11/R13、A10/U02、A02/N01；不以默认数值相同视为额度已接线 |
| 已可观测的具体绘制/启动/响应机制增量 | A10/R12、A11/R13/R14；复用现有规则，缺口按矩阵稳定ID交研究/实现，不重做已有能力 |
| guest双域、queue/RS/硬件/可见端点、Flutter/RNOH/ArkWeb逐边身份 | 局部合同第7节逐边给RP与实现owner；商业适配缺证据则保留未知，不硬连 |
| 正反例从原始输入到新原生调用及性能 | 对应实现owner → A01/I01、A16/Q01；本次仅设计例，不宣称工程/真实收益已验证 |

U01到此交付，不自动推进U02/R12或其它未分配任务，不增加时间规划、分布式或外围任务。

## U02：共同工作证据与分析完整度（实施接续）

### 本次认领、实施设计与已有成果复用

由领航实际派发 U02，不是 RP 首轮研究，也不重做 U01。已完整读取根 AGENTS、架构 README、implementation-v2 README/priority-and-depth；核对 U02/D12/D16、U01 局部合同与覆盖、实际原生列生产方、原 ledger 的 U-WORK 与 RS2 文件所有权。公共头、组合、归并与构建注册交 A01/领航，A10 不写保护中的 RS2、公共合同、UML 或原台账。

本次通过 `research_pool.reviewed_decisions(owner='A10', snapshot=固定制品路径)` 实际查询已审成果，绑定 snapshot `78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15`、revision 3、26 项，原响应保存至 `outputs/sprint-20261018-a10/u02/review-input.json`。只复用已审边界和缺口，不把 accepted 变成实现/原生通过/业务批准，不启动 RP01–RP32 或 R12/R13。

实施设计位于 `outputs/sprint-20261018-a10/u02/implementation-design.md`。已依据实际源码完成可编译目标的 C++ 实现草稿及公共接线 patch；**仍在领航指定的 C++ 源冻结期，未写生产 C++、未构建，以下不是已完成原生验收的声明**。

- 原生 `ScopeEvidence` 的 9/6/2 列是实际 `trace_engine` 与 `unit_investigation` 生产的调用、五状态加未知、范围/原调用编号；仅借用已有列和其 `shared_ptr`，不再解析、查询或按函数名称发明机制。
- `WorkIdentityView` 只持有组合入口投影的小型不可变身份对象及寿命；不传 SourceSet/Store/QueryPort/完整 manifest。unit/source/TID/原调用编号仅为单元内工作定位，source generation、线程 incarnation、对象/内容/Buffer 代次缺失明确 null，不能用于跨执行合并或因果拼链。
- 已有 wake graph 边保留 `causal_claim=false`，父子调用只保留 contains，不当作 dependency；责任链通过原 decision ID、覆盖及 continuation 引用，不复制整个函数树/等待树。
- 完整度逐观测 source/side/observation 去重，保留该观测所有必需 scope 的明细，一个支持 scope 不能掩盖另一个未查 scope。未枚举完整的 exact counts 为 null，保留已知 lower_bound；旧首根因、顺序、帧计数、影响统计不修改。
- 正常基础人口直接复用原 `frame_inventory` 的 measured-normal/unmeasured 计数，`examined=null`，不把识别为正常当作正常机制反证已检查。正常控制 scope 也需原完整覆盖/义务收据才记 examined。
- 首轮新增查询额度固定 0。每 scope 256 work/512 edge、每单元 8192 work/16384 总边、派生 8MiB/字符串 256KiB；保留原冻结顺序、预算和取消标记，容量到达为 partial，不缩原人口。恢复沿既有检查点，旧收据无新摘要为 not_recorded/unknown，不回读 Trace 补齐。

### 待合入的精确文件、接口与真实调用

| 文件 | A10 本次内容及所有权 |
| --- | --- |
| `outputs/sprint-20261018-a10/u02/staged/unit_work_evidence.cpp` | 独占私有计算实现，待解除冻结后 CAS 新增至 `native/unit_work_evidence.cpp`；当前不是生产调用 |
| 同目录 `work_evidence_declarations.h` | 公共头增量提案，交 A01，不能作为另一个生产头引入 |
| `outputs/sprint-20261018-a10/u02/public-integration.patch` | 4 个公共文件精确 patch：analysis_unit_contract.h、analysis_unit.cpp、unit_population.cpp、build_native.py；只交 patch，不代写 |
| `public-patch-inputs.json` | 公共输入 SHA，合入前必须核对，不覆盖他人增量 |
| `tests/test_native_work_evidence_u02.py` | 本任务专属 raw/native/保存/恢复/未知/容量/模式测试；不改原冻结测试 |
| `tests/native_work_evidence_u02.cpp` | 本任务专属原生烟测；真实原生查询列 + 附加投影边界测试，手造的已审 decision 收据仅测投影，不冒充根因规则的独立正例 |

公共提案签名：`collect_work_evidence(ScopePlan, EvidenceSet, InvestigationResults, WorkIdentityView, ControlView)`；`project_work_evidence(WorkEvidenceView, ControlView)`；`reduce_work_evidence(vector<WorkEvidenceSummaryRef>, frozen_population_ref, ControlView)`。均为 const 借用或小描述，不拥有/执行查询。

预定正式接线：`execute_unit` 原最终根因/解释投影后生产同代 `analysis.analysis_depth_summary/work_evidence_summary`，同值进入 `receipt.payload`；原 reducer 在已经验证且去重的 unit 上借用摘要指针归并，仅全局保存 immutable-unit-receipt 定位和有界计数，不复制所有 case 工作列。Python 现有 checkpoint、Trace/mode 结果投影保留附加字典；不增加 Python 计算。O04 将借 C++ 视图消费，N02/P01 后续接公开保存/展示，不在报告阶段读取 Trace。

版本为待实施附加 `analysis-depth-summary/1`、`work-evidence-summary/1`；不改原 request/result/receipt、ABI、事实/解析/知识版本。输入列错宽、非法范围/原调用身份、不相符 unit 摘要沿既有 native exception 拒绝；缺证据与预算未执行保留未知，不当作输入损坏。`supported/partial/unexplained` 仅表示本次调查完整度，不覆盖原诊断支持状态或升级方案成熟度。

### 当前实际检查与等待

- 已实际执行新 Python 测试 AST 语法解析，通过；固定研究快照查询成功；公共 patch 4 个锚点唯一并绑定源码 SHA。
- `native/unit_work_evidence.cpp` 当前不存在，生产 C++ 未写入；**新 C++ 未构建、原生烟测及 raw native 测试尚未执行**，没有旧 DLL/Python 回退通过记录。
- 待领航核准上述公共 patch、解除 H01 验收期间的源冻结，A01 合公共接缝；随后 A10 应用独占源并完成本任务实际构建/调用/保存恢复/局部成本。用户真实业务效果与生产批准不由合成测试代替。

本任务仍在进行，不以草稿和测试文件生成代替 U02 验收，不自动开展 R12/R13/R14。


### U02 最终受控集成交付（替代上文草案中的 owned identity / 冻结等待说明）

H01 源冻结已由领航解除；本次仍遵从唯一集成人 A01 要求，只交 staging，生产CPP未写入。最终实现设计以 `outputs/sprint-20261018-a10/u02/implementation-design.md` 为准，精确CAS及文件摘要见同目录 `final-manifest.json`；公共patch只用窄锚点合入，禁止整份 `.proposed` 覆盖。`unit_population.cpp` 前像已重基 A04/R13 合入后的 `0f595ec02b43d928113e6051ad7046a3e4f93f70814db72a7b1483c1880adbc7`。

- `WorkIdentityView::Source` 现为同步 `const Value* descriptor` 借用和底层fact token。descriptor真正寿命由execute_unit本地SourceSet保证，source.owner不拥有descriptor；collect/project/receipt挂接完成前SourceSet不可销毁，视图不可逃逸/缓存。不复制大型任意metadata，无查询能力下传。unit身份限unit/source/policy小描述，未知代际、执行和时钟不编造。
- 来源引用表在组合入口构造前按三份预缴、exact reserve；超限设置identity_table_limited并返回有界partial，原业务分析不抛弃。collect派生列/映射也先预缴，8MiB含峰值两份Value及各存活引用；小文本256字节，新字符串256KiB，单对摘要1MiB。global表≤8192并传reference_table_limited，原完整receipt_index/人口不变。
- population_coverage三态完全由原冻结目录/计算/已准入scope证明；不从成功status推complete。input_window与frame_observation分单位，缺完整同单位对账时requested/enumerated/not_examined为null+reason。outside/unresolved/未准入未检查；automatic startup覆盖not_recorded。
- eligible为可去重已枚举观测；examined明确仅“至少一scope实际测量且调查”，不能消费为机制fully_checked。required scope遗漏/截断时supported等lower_bound=null。measured_normal不当作正常机制检查，examined仍null；已有正常控制scope须真实完整覆盖/义务证明。hypotheses超过32显式capacity gap，不能遗漏第33项冲突后误supported。
- execute_unit预定在原主因/解释之后追加analysis_depth_summary与work_evidence_summary，同代receipt.payload一copy一move；global在原seen与source_unit_owner准入后借用immutable resolved_value中的摘要，未再造去重体系。原首根因、顺序、匹配、统计不改。Python已有保存/恢复/投影实际接缝保留新字段，不增加Python计算。
- 新增独立 `packaging.patch` 仅在pyproject原生源库存加入unit_work_evidence.cpp，绑定当前前像SHA，保留RS2在途源注册。公共patch4文件与私有新源均由A01受控合入；A10未碰公共/RS2生产文件。

实际检查：固定已审研究快照查询成功；最终公共锚点唯一、前像SHA一致；最终同正文严格 `clang++ -std=c++17 -Wall -Wextra -Werror -fsyntax-only` 与Python AST结果以 `staged-syntax-release.json` 为准。语法不是原生执行，不宣称性能收益。未构建DLL、未执行新专属pytest/native烟测、未做wheel安装态验证；这些交统一候选后续验收，不能用旧DLL/Python回退替代。

成熟度：**U02仍partial / staged_for_controlled_integration**。本轮仅成熟有界单摘要子集；流式下一片/后续人口完整投影、自动startup完整枚举覆盖未实现，均独立列为未完。溢出保留原完整findings/receipt引用、原冻结人口与unknown库存，明确supplemental_projection_partial。待A01正式合入/构建后，由领航派作者原生行为及独立验收，覆盖raw正反/缺边/预算/取消/恢复、normal人口、global所有权拒绝、实际保存、安装源库存/导入和局部成本。本交接不自动开展R12/R13或其它任务。


### U02 × M02 共享预缴：极窄接续交付

领航在f086成熟有界子集独立验收后另派此项，只处理新增matching audit与U02共享内存/字符串额度，不自动开展R12、流式分片或自动startup。已完整核对AGENTS、现行公共合同/U01、原U02及A03 m02/design/capacity/patch；通过真实子Agent消息直接与A03对齐producer/consumer，未由用户转发。

实际代码与局部设计暂存在 `outputs/sprint-20261018-a10/u02/m02-budget/`。公共窄合同为 `EvidenceMemoryReservation{derived_bytes,string_bytes}`，置于ComparisonPlan之前；A03原生plan_frame_matches → FrameMatchPlan.audit_reservation → plan_comparisons → ComparisonPlan.audit_reservation → execute_unit的WorkIdentityView.prior_reservation。A10 collect/project和global reduce显式消费同8MiB/256KiB剩余额度，reduce末参数缺省空；M02子上限512KiB/64KiB，不新增配置或查询，不相信保存JSON自报预算。

旧 `derived_bytes` / `projection_reserved_bytes` / `serialized_upper_bound_bytes` 含义保持。default0不增空字段，非0才分列own/shared prepaid/shared total，都是保守reserved而不是USS。先预缴再分配，字符串独立扣减；非法/极端耗尽到固定头也无法准入时附加返回空Object，沿保存缺字段not_recorded/unknown，不抛合法原分析，也不造0/正常。既有取消、坏来源/列/区间拒绝保留，原主因、事实、统计/预算不改。

已发现真实global接缝：compose_business_result复制首unit，必须在global摘要缺失时去掉继承的两U02字段，不能冒充全局完整度。A10交独立窄composition建议patch，A03交global一次程序预缴先于U02消费的顺序patch；不能各unit8MiB相加或提前clone全量analyses。SourceSet/loader/既有不可变输入驻留不冒称属于本派生cap。

新独占 `tests/native_work_evidence_shared_budget.cpp` 实际运行预算投影/归并；小exe直接编译新C++TU和原TU重命名对照，仅复用原fact_store Value::json精确实现。零预算逐字段、共享扣减/耗尽、字符串独立耗尽、旧收据、取消和非法输入均有真实行为检查，最终完整输出/时间/哈希以 `behavior-check.json` 为准。不修改生产native/src、已接收作者/独立测试、冻结基线或其它handoff；未构建大库、部署、替换默认库或重启。

正式原生producer传播/global clone副本核算、受控合入及整链新候选/独立验收待A01/A16，不能以这个小exe代替。精确preimage/patch SHA/remaining见本目录final-manifest.json；局部设计见design.md。权威合同/UML与原台账由领航同步，不另建进度表。


### RP25.P2 rev2：原样点设计与可执行适配探针（非生产实现）

领航依据RG7-RP25-R2 limited accepted派发本最小切片。已读取AGENTS、当前契约/台账所有权、作者RP25-R2双产物、独立RG7-RP25-R2双产物及root 79项errors=[]准入收据；绑定审查MD `b9603fae…` / JSON `49b8c3b0…` 和作者精确摘要。尊重RS2、A01 native132冻结；本轮只写 `outputs/sprint-20261018-a10/rp25-points/` 与本交接追加，没有生产源码/公共头/registry/已有测试/冻结/台账/DLL修改。

精确设计见该目录design.md，生产函数/前像/owner见patch-boundaries.json，读取绑定见input-bindings.json。已实核text build_text_facts的physical_line/line_start和lexer原offset、SYS Cursor的record/length及Reader unsigned field、FactStore compact metadata/save/load、UnitQueryPort来源寿命与原预算/取消。最窄方向不扩整个Event/lexer ABI：text/SYS入口对该点保留一次原header consume，再调用共用C++原样point decoder/append；target取payload pid，header common_pid/emitter单列；非法点不得落入sched_* scheduler_damage，也不observe(payload目标)伪造生命期。

合法点即使task incarnation未知也保留null。delay≤signed保留精确整数，合法u64超signed保留exact decimal/rawref与out_of_range；不用float/0。当前accounting_span=null、not_observable、comparison_status=not_comparable、window_wait_ns=null。不做timestamp-delay、剪裁/分摊/求和、相邻差分、竞争者/饥饿归因、机制充分检查或影响统计。

拟复用Store平面CompactRows族，超signed decimal字符串避免IdentityInteger触发全Value fallback；现v4 metadata wire可复用，事实/解析cache内容身份仍必须A00/A01/A02升修订，新号未自行指定。Store.project须不展开新增全源点表，query借event_rows/小row refs，不能逐帧复制。现ConstraintFactsSource.query缺next_info会早退，新点source需独立组合，不能放其后丢合法样本。rawoffset+原ordinal在source/capture/decoder身份下去重，重放保留事实幂等；同payload不同原记录仍分别保留；cap外未枚举唯一eligible/omitted为unknown，不能将处理尝试计数冒充唯一人口。

实际小原生探针 `probe.cpp` include原样trace_lexer.cpp与sys_decoder.cpp，定义PERFSAGE_REFERENCE_PARSERS_ONLY排除SYS FactBuilder主体，只调用真实lexer/Reader/typed数字；新point adapter/池仍独占prototype，未注册/调用Store.append/save/load或正式ScopeEvidence。首轮自身auto同声明类型错误保留attempt-1源码精确SHA `5cb137b2…` /build.log/receipt，未为通过而修改生产。成功attempt-2严格O2/Wall/Wextra/Werror编译链接14.969s，执行0.688s，source_drift=[]。

已执行断言：原始text重复两行和4096字节SYS页内两ring记录，各保留两个相同payload不同原事件；原记录重放幂等；header999与payload123分开；0/INT64_MAX/INT64_MAX+1/UINT64_MAX精确；负数/超u64/缺失/重复/坏字段、typed schema错误、raw身份冲突、cap及取消。时钟/代次未知仍留原样点；打印默认不可比/null。当前编译Point=192字节、含map节点保守预缴328字节/点，32KiB示例池预缴32472字节，10000次text lexer+adapter6779us；只是本地小成本/预约，不是USS、完整解析、4000份吞吐或正式O3内核验收。

未完成/待责任人：A01与RS2核准公共点schema、typed/registry/Store接缝；A02/A01确定cache/recovery身份修订与原始文件清理后rawref可用性；A10后续获派才做正式point source；A00另派新候选实际text/SYS FactBuilder、旧缓存/取消恢复/无新增调度影响与独立验证。真实设备/采集/业务效果未知；完整span/rq clock/reset epoch目前无生产者，保持禁用。不因这些未决扩展阻塞已准入点子集，也不自动开展下一任务。

### U02 当前候选闭环核对（领航接续派发）

本轮只接续 U02 的已有能力和缺口核对。完整读取 AGENTS、V2 README/priority/U02/D12、
原 U01/U02、架构及 RS2 冻结说明；已核对当前 dirty 工作树和原台账，不修改任何产品源码、
公共合同/头/注册、台账、RS2 或他人的交接。设计和 source audit 位于
`outputs/sprint-20261018-a10/u02-closure/closure-design.md`、`source-audit.json`。

实际逐项核准 104r2 候选 SHA `1041003f6631584adae8863ac3c625ec20bd10ec993e65d415ae3fbf231f90b9`、
sidecar `55d342a32e9e786b353b043798a5ef62e822f90ddeddbabd02595e538053ffaa`，
534 个冻结来源和 134 个原生构建来源一致。10 个相关生产文件登记实际函数/行号/SHA，
U-A 至 U-D 逐项列 producer、consumer、字段、异常、版本、现有证据和剩余项。

正式链仍为 `_execute_jobs → native_unit.execute → execute_unit` 原调查/业务解释后追加
`collect_work_evidence/project_work_evidence → receipt.payload`，普通/窗口/启动共用；
global 的 `reduce_work_evidence` 在既有去重/来源归属准入、M02/M03 预缴后消费。
Python `_save_outcome/_load_outcome`、mode/trace projection、publication、ResultReader
只保留和读取结果，不求解、不重新查 Trace。两个摘要 /1、request/result/receipt /1、ABI1、
事实缓存/预算和原首根因统计没有因本次审计而改变。

复用证据已实际核验：历史 f086 独立 22 场景及 9 组边界，6c 共享预算 21 场景及 8 组；
当前 104r2 作者 287 套件 XML 内 **9 个 U02 场景通过**。历史与当前计算/组合源存在差异，
不能把旧通过称作当前独立调用；保存/恢复/投影/报告 5 个 Python 源与历史 SHA 相同。
审计初次把 9 项误计为 10，已保留审计失败说明，只修审计脚本计数，无产品测试/冻结改动。

`minimal-checks.json` 与 `run_minimal.py` 提供原 A16 独立断言的 8 场景最小刷新，
仅适配当前 exact binding 和输出目录，不重做全部历史验收；先等领航原生执行窗口 GO。
已准备不等于通过，本次 native 调用/构建均为 0；不使用旧 DLL 或 Python 求解回退。

未决边界：自动 startup 完整人口仍 not_recorded，后续流式 shard 未实施；对象/线程代次和
跨源真实依赖缺生产者时保留 null/unknown，不假装已实现生命周期解析。R14 响应端到端归
R14/C12/N02/P01，不作 U02 前置。无新产品缺陷定位；本轮不为凑改动重写成熟实现。
领航负责独立最小验收和原台账登记；这些未实现扩展和真实数据效果分别表达，不扩大当前任务。
