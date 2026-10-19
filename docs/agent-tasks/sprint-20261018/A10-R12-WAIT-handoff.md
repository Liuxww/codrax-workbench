# R12-WAIT 独占交接

## 开工实施设计

只写 `outputs/external-cooperation/R12-WAIT/` 与本文。公共代码、架构、台账、
RS2 和 R12-UIRT 不写；不构建、加载、替换 DLL，不部署或重启。

先复用 `LifecycleFactsSource::query_bounded → scenario_causes →
perfsage_analyze_scenarios → investigated_causes →
project_native_frame_explanations`。现有 IPC 四端点/actor、锁 owner/wakeup、
任务显式 await_result 与五状态的原生规则不重写。`analysis_dependencies`
的 Sleep 来源调查、Binder 包装层父调用策略、UI/RT 责任分割继续使用现实现。

本任务私有 C++ 模块只把已选定场景记录的生命周期边界投影到追加解释详情：
IPC service 不是最终业务叶子，锁 sampled owner/wake 不是全段持锁，任务缺 ready/
terminal 不补造。直接接收 scenario 内核选择的原记录，不按名称、时间或跨线程 TID
重新关联；不计算新的根因或影响。查询额度零，输出有界，缺覆盖/代次/预算仍未知。
正式挂钩、构建/安装资源登记和 contracts/UML 同步只交 CAS patch。

独占测试准备 typed 原生边界与正式 execute/保存/恢复用例；本轮只执行纯元数据、
补丁和 Python AST 检查，原生检查统一标 `prepared_not_run`。最终证据与未决项在
本任务 delivery.json 密封；不是生产完成或独立验收声明。

## 封版交付

实际实现：`outputs/external-cooperation/R12-WAIT/staged/native/unit_render_wait_chain.cpp/.h`。
仅补既有场景解释的有界生命周期详情，不新建等待求解器。正式插入点为
`scenario_causes` 处理 `perfsage_analyze_scenarios` 返回行的循环，直接传入原
`record_index` 对应记录；新增字段为 `investigation_detail.render_wait_chain`。
同一个 `RenderWaitChainBudget` 由 supplementary 调用贯穿原场景和 Sleep 递归。

复用三组真实机制：四端点/actor同步IPC，显式owner/唯一wake锁链，显式task
await_result及其Running/Runnable/IO/D与上游Sleep调查。canonical名称、原阈值、
父调用策略、UI/RT责任分割、原首因和统计不变。FFRT block/wake本身不证明ready、
terminal或await；Binder service含协议/嵌套等待，不当纯业务叶子。
缺覆盖/错误代次保持partial，反证与机制充分检查恒不由新投影宣布。

正式保存接点复用 `project_native_frame_explanations → finding → receipt.payload →
_save_outcome/_load_outcome → reduce → 只读报告详情`。本轮只交精确接线patch，
正式源码并未调用本次新模块。测试中的端到端正例也全部未运行。

公共5文件补丁、前后像和逐文件SHA见
`outputs/external-cooperation/R12-WAIT/patch-manifest.json`：
unit_supplementary_explanations.cpp、build_native.py、pyproject.toml、contracts.md、
uml-model.json。两个新增CPP/H的正式构建和安装资源登记都在补丁中。
不得用整份postimage覆盖共享源；并发变化须领航重新CAS/窄合并。

实际执行：固定研究快照查询成功，ID为
`d28a561aeba4506c47d07d5702919e34701d2acdd6b1b0eaba4d95fc08d77a42`，
A10筛选40项（不是40项已实现能力）；30份完整字节输入登记SHA。已审研究限定边界、
K01与当前生产hook分别保存，accepted不变成实现/验收/批准。
`verify_metadata.py` 的8项纯IO/AST/补丁/资源登记检查通过，0失败、0跳过；
其日志和收据位于独占 `evidence/`。补丁按已捕获前像逐字节还原后像，
负例篡改前像被拒绝。历史104r2/U02/RS2不作本次新源码通过证据。

独占预备检查：`staged/tests/test_native_render_wait_chain_r12.py`（typed IPC/锁/
场景内核、原始ftrace execute/保存恢复/归并、Fence/启动接线、错误事务/代次/
缺wake/缺reply/oneway/半开边界/预算/取消）以及
`staged/tests/native_render_wait_chain_r12.cpp`（窄投影边界及共享详情限额）。
均 `prepared_not_run`。启动用例是既有无IPC控制的保存/接线检查，
没有启动正向等待真值，不能冒称覆盖。C++未编译，未加载任何DLL。

契约为待核准的 `render-wait-chain-context/1`。每次 supplementary 最多8条，
每条16KiB保守局部预留（含归并存活副本），最多4个128字节primitive refs、
2个已有worker scope；耗尽null/not_recorded，额外查询0。128KiB是新增可选详情的
保守局部上界，尚无驻留实测，不是共享8MiB授权或USS证据。没有全量扫描/两两匹配/
新索引，不复制函数树，不把worker或UI/RT重叠量累加。原ABI和事实/解析/查询/
知识版本不变，新源码摘要沿原implementation身份隔离结果。

未解决接口/验收：领航/A01核准新增可选字段及局部内存预留、与R12-UIRT共享文件
窄合并；集中构建和所有原生用例、保存恢复、旧新行为对照、成本/驻留实测；
启动正向等待样本及真实设备收益未验证。RP26单向观测新增ABI/可选code/target字段
和RP25原样点/cache未在本包实现，仍是明确接口/其他owner边界；不借本包宣称全部
accepted研究已落地。FFRT ready/terminal、跨guest/host身份和通用futex owner缺事实
保持未知，不自行扩大任务。

本次交付为私有候选与复用证据，非原生验收完成。领航负责核准、统一集成和原台账。
最终delivery的files为独占路径→SHA256字典，固定输入单列inputs；最后写
writer-status.json绑定delivery与本文SHA并停写，不自派后续项。

## R12-WAIT revision2：WAIT-IR01 最小返工，宿主接线仍 pending

本次按领航派回，只在原作者rev2目录返工并向本文追加，不改UIRT、公共生产/构建、
原ledger或独审结论。原delivery b7bff3…及所有旧非handoff制品保持原样；本文旧正文
按原9df55c…SHA存rev2/preimages/A10-R12-WAIT-handoff.md，保留历史绑定。新修订
由rev2/delivery.json与rev2/writer-status.json绑定，旧root stop不代表新修订完成。

已完整读固定独审review.md/delivery及A01 batch-integration-prep REV2的
r12-hook-review、budget-state-chain、typed U02 own头和unit/global真实组合位置。
认可WAIT-IR01：旧16KiB常量没有消费宿主额度，不能称真实预缴；旧8条只约束形状。

实施边界见rev2/interface-proposal.md。新私有CPP/H候选：RenderWaitChainBudget
默认无host，构树前返回null；caller只在非null时增加key，因此没有真实授权时不分配
附件/新增key。删除16KiB×8字节授权含义，保留8条形状上限与单pass递归共用。
有界string_view与Object≤64字段借用预检，统计Value/map/array/key/text/serialized
成本请求；候选布局使用sizeof、allocator余量和临时/escape副本，尚未实测/核准。

提出窄HostBudget::try_reserve(cost,grant) / retain(grant) / release(grant)签名。
只有真实宿主扣减remaining后返回非零token+足够debit才能构树；无host/不足返回null。
异常RAII回滚并传播，成功retain转交宿主持有到所有真实副本/scratch销毁后显式release；
helper或supplementary返回不自动释放。retained_reservation带出真实host debit累计，
不从JSON/用户字段/本地常量制造额度。接口及成本模型均待A00/A01核准，**没有生产
HostBudget实现，也没有把128KiB移为任何宿主授权**。

原hook在旧业务投影早期，早于M02/M03/U02完成额度；A01当前真实可用位置是
unit completed_optional_reservation/global completed_reservation。不得先吃旧U02、
提高总额、重跑场景/根因或重新查Trace。早期默认入口维持禁用，直到A01证明真实
grant与旧优先级/全部副本归属。晚期若需稳定selected-record/path引用也待对齐，
本作者不猜测/实现新的公共locator。global旧附件必须在copy之前排除或真实预约，
不能先复制后strip；这部分明确pending A01，本修订不关闭WAIT-IR01。

交4份精确revision1-staged→rev2-staged override（CPP/H、conditional caller、typed
测试），另增4例fresh-native default-deny raw测试；不是当前公共前像，领航/A01须
重基后窄合并。schema仍render-wait-chain-context/1，ABI/缓存/原取证/根因和统计不改；
有意缺陷修正仅为“未获授权时不生成新增附件”。默认入口现在无正向附件，是安全
pending状态，不能对原positive附件断言宣称通过。旧读端不回读Trace补齐。

实际只执行prepare_rev2.py/check_rev2.py的纯IO/AST/精确patch/元数据检查，详见
rev2/checks.json和日志；无C++构建、库加载或原生执行。新typed mock host准备了
no-host/deny零heap、恰够/用尽、短grant、bad_alloc、宿主预约异常、预约后取消、共享
8条及宿主最终release；mock不等于真实宿主授权。全部C++、raw、递归/global/窗口/
启动/保存恢复、旧输出逐叶和真实成本检查prepared_not_run，由A01统一窗口和原独审复验。

剩余：A01确认上述窄签名并实现真实remaining/token/release、原优先级、global
copy-before-admit及成本模型实际ABI核验；A00交原独审按新hash复验。只交作者返工
候选，不自审WAIT、不改UIRT、不自行部署/重启/替换DLL，不自派下一项。封版后停写。
