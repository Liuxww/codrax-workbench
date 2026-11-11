# 卓易通／AOSP：面向解决方案的原生知识接线

文档定位：公开源码研究与 OA1/OA2 历史接线记录，不是当前部署报告的优化建议清单。
配方数量、接口存在或历史测试通过，不代表本轮报告已经生成对应建议、可修改业务代码或已验证收益。
当前原生方案载荷与文字总结的区别见[报告契约](frontend-report-contract.md)，本轮报告证据见[部署核对记录](deployed-service-doc-audit-20261111.md)。

后续[BR1 Buffer归还方案](native-buffer-release-solution.md)接通已有buffer_release的代次和
源码合同准入，配方仍20种；不替代本页OA1／OA2历史验收或声明AOSP裸点位已足够。

2026-10-17，OA1。依据 [14类范式](architecture-v1/optimization-patterns.md) 与
[结论映射](architecture-v1/optimization-conclusion-mapping.md)。本轮是首批原生接线，
不是86项模式、所有输入格式、实际业务修改位置和优化效果全部完成。

## 研究只有两级

| 级别 | 目标与准入 | 输出 |
| --- | --- | --- |
| 一级：解释原因 | 原生机制与实测贡献已经支持，但业务必要性、反例或真实代码位置不足 | 保留原原因；登记阻止二级的具体缺口，可以附有明确前提的方案候选，但不称可实施最终方案 |
| 二级：给出解决方案 | 原因、可改变因素、实际修改对象、正确性条件及验证计划齐备 | 具体前后行为、实际位置、适用／排除、风险／验证；实施后实测收益另行记录，二级本身不等于已验证改善 |

二级是研究目的，一级是资料不足的退化；方案候选、实施、验证是交付状态，不另创第三级研究。
研究围绕阻止方案成立的缺口补公开源码／文档，不能以新增点位、仓库数量或模板数量作为完成标准。
OA1及未附外部事实的当前采集通常没有业务源码与输入等价性，候选的`research_level=1`、`target_research_level=2`，
`status=candidate`、`readiness=conditions_required`。本轮不伪造全部前提通过或设备源码映射，
OA1尚没有二级证据适配器。后续OA2已接通下述两种有完整外部事实时的二级准入，
不再把所有方案固定在一级；其余模式仍不能声称完整二级闭环。

## OA2：先补齐已有候选的实施证据

2026-10-17，不增加配方数量。优先接通`capture_disable`与`forced_sync_disable`，因为
公开源码可以明确区分额外诊断行为和正常绘制协议。Buffer释放的最后使用点、列表变化
必要性、图片尺寸等无法从现有Trace独立证明，继续保留一级；不把未知改成满足。

重新获取固定AOSP commit `99b01a65cc4c104933788b3143285ab6bae65827`的Properties.cpp／.h
及CanvasContext.cpp，与已有EglManager／SkiaPipeline对照，收据位于
`outputs/optimization-advice-oa2-20261017/research-receipt.json`。原JNI文件路径404如实保留，
不作为证据。本轮修正：Properties.cpp第94行默认`waitForGpuCompletion=false`，
Properties.h第305行注明仅供测试；Properties::overrideProperty第207—237行没有这个入口，
**不能推荐不存在的debug.hwui.wait_for_gpu_completion属性，也不能用setWaitForPresent替代**。
EglManager第622行仅在该原生字段为真时额外fence，正常交换继续保留。

| 已有候选 | 二级方案的具体动作 | 尚缺条件时 |
| --- | --- | --- |
| 绘制捕获 | 在已核验的启用脚本行将`setprop debug.hwui.capture_skp_enabled true`改为`false`；重建目标进程使Properties::load读取新值；实验结束恢复旧值 | 构建未知、任务需要SKP／截图、回调存在或启用位置不符时仍一级 |
| 额外GPU同步 | 在实际启用者源码行将`Properties::waitForGpuCompletion = true;`改为`false;`，重建对应构建并重启进程；不改EGL／Vulkan正常Fence或呈现协议 | 仅普通Fence、无原生赋值位置、必要测试输出未排除、构建不匹配时仍一级 |

方案只输出人工审阅的精确变换、生效／恢复和正确性／性能验证，不执行命令，不修改设备
或应用源码，不把已测等待时长当可节省时间。二级仍未实施、未验证收益、不自动授权发布。

### 外部证据输入与信任边界

复用原生完整单元manifest的`sources[].optimization_evidence`可选数据，不增加CLI参数、
全局配置或Python求解。`unit_optimization_evidence`仅负责验证外部事实与源码快照；
advisor仍复用原机制与线程准入，普通帧、Fence、启动共用。Python传原manifest，报告投影
原生presentation字段，不决定研究级别。没有该数据时保持OA1行为，不额外读文件。

输入`schema=optimization-evidence/1`必须包含：

- `source_id`与`trace_sha256`：精确绑定当前来源，不能跨Trace借用。
- `scope={thread_id,incarnation,start_ns,end_ns}`：半开有效范围覆盖本finding，线程及
  生命周期必须与原生实际责任线程一致；已有完整同步点位仍为必要条件。
- `build`：复用`codrax-component-build/1`，components中唯一hwui，repository为
  `https://android.googlesource.com/platform/frameworks/base`，commit精确为上述已审查版本，
  非空mapping_evidence，capture为`{format:atrace,namespace:application}`。示例构建不准入。
- `intent={kind:interactive_rendering,required_outputs:[display],evidence_ref:…}`：明确闭合
  本任务完成义务，仅显示；若有捕获／测试输出或合同未知不能晋升。
- `setting`：`origin=process_snapshot`、非空evidence_ref、`value=true`；捕获为
  `kind=system_property,name=debug.hwui.capture_skp_enabled,picture_callback=absent`；
  同步为`kind=native_assignment,name=Properties::waitForGpuCompletion`。
- `enablement_site`：repository、40位commit、相对path、symbol、正整数line、mapping_evidence、
  本地不可变`snapshot_path`及其sha256。C++读取实际文件并校验字节哈希、行号及上述精确
  启用表达式；注释行、其他表达式、丢失／变更文件拒绝晋升。内容不复制到分析结果。

构建映射、运行合同和进程快照是**采集／集成方提供并担保的外部事实**，不是C++独立
认证了设备。代码哈希只证明所提供文件的内容一致，不证明其部署到设备；任意JSON布尔
`approved/ready/research_level`不能晋升。输出`evidence_trust`和`applicability`明确这一边界，
`device_source_location_verified=false`保持不变；调用方应将证据绑定及文件hash纳入冻结输入，
不得用示例清单替代实机事实。当前控制台没有自动采集这些额外业务／设备事实的工具。

完整证据通过后`research_level=2,status=proposed,readiness=ready_for_implementation`，
`source_content_verified=true`；输出实际修改位置、code_changes、solution_evidence_refs／digest。
未知项清空仅限上述导入合同的适用域，不能泛化为所有设备。证据变化产生新的候选身份，
不改变根因身份；二级优先展示，但原第一条根因及其统计不变。

缺失、冲突、错误或源码读取失败只降为一级并记录具体拒绝理由，不令核心分析失败；取消
仍中断。只读普通文件，每份上限1MiB，单次投影内容缓存上限16MiB／1024条，不查询额外
Trace，不复制大型事实。保存报告重放无需重新读取源码或重跑分析。

### OA2集中验收

所有修改后集中构建及验证，收据位于`outputs/optimization-advice-oa2-20261017/`：

| 检查 | 本轮结果 |
| --- | --- |
| 生产C++构建 | 61个模块、12组原生smoke通过，严格C++17／O3／Wall／Wextra／Werror；`build-final.log`，131.237秒。最终源码快照检查通过 |
| 实际ABI与报告 | 232项通过，101.44秒；`pytest-final.log`。含两种二级方案、普通帧AOSP／卓易通、卓易通Fence、启动、未知／错位／回调／必要输出／构建／代码hash／注释／heredoc／文件缺失和上限、快照迁移身份以及原有回归 |
| 首轮失败与修复 | 首轮226通过／2失败的日志保留。Fence暴露guest未归一到Android公共补充规则，已修复guest／zhuoyitong别名，不另建规则、不修改原首根因；启动样例因已有RT取证边界裁切后不足10%门槛，延长合法测试工作使其在原范围内达标，未扩大生产取证范围或降低门槛 |
| 同源关闭建议模块对照 | 60个生产对象保持字节一致，只替换advisor为显式测试shim。13场景的完整原主结论、hypotheses、既有补充、状态／责任／时序、预算和统计相等；6个完整外部事实场景产生二级方案，其余无资料场景仍一级；`comparison.json`及`enabled-oracle.json` |
| 两份既有真实ftrace | donghu／donghu_tieba_frame的3／1条窗口finding，完整原窗口事实／目录／结论／统计在同源对照下相等；两者无二级输入资料，方案均0条。没有虚构真实正向效果；`real-comparison.json` |
| 文档与前端 | 20项架构契约检查、6组JavaScript检查通过；UML129类、04／06视图同步。来源／状态／生效步骤均转义；报告重放不重新取证 |
| 局部成本 | 5轮交替执行，13个小型合成单元的各项中位数合计启用1.2434秒／禁用1.1189秒，增加约124.5ms；6个带二级输入的场景单项差值约-5.6至31.9ms，含调度／缓存波动。不能宣称无开销，也不用于4000份吞吐估计；`cost.json`。两份真实窗口单次启用1.681／0.314秒、禁用1.719／0.318秒，仅兼容验证，不宣称加速 |

最终候选库SHA256：`4376040450bbaf4ed5a062b18b01e8f62ad13b654b746ac175e0175ae7b75c4c`；
成本检查时全部原生源码与构建manifest一致。首次构建已通过所有smoke，但临时测试exe
被Windows占用导致清理失败，未取得完整收据；失败日志保留，重建后取得完整收据。
测试构建脚本仅对清理PermissionError作有界重试，不削弱编译／行为／源码一致性检查。

仍未完成：没有真实设备正向二级真值、实际业务补丁与收益验证；当前控制台尚不自动
采集构建／业务合同和启用者源码快照。上述二级是在所提供外部事实成立的域内可实施，
不是只靠Trace自动确认所有条件。未更换默认库、部署服务或更新冻结输出。

### 下一批按方案阻塞证据推进

| 优先级／已有候选 | 已有证据 | 必须补齐的具体事实及原因 |
| --- | --- | --- |
| P0 Buffer释放 | 同队列／序号、真实释放与多级唤醒、等待贡献 | 该Buffer最后一次合法使用、release Fence真实就绪以及启用者可移动工作；ReleaseBuffer调用不证明整个等待由释放线程造成，也不证明尚可提前归还。不能把“增大buffer数”作为无条件修复 |
| P1 列表差量 | RV FullInvalidate和绑定／创建实测CPU | 相同执行的新旧item身份／内容变更集合、结构变化及观察者副作用合同、真实notify调用位置；公开源码不能证明本次数据仅局部改变 |
| P1 IO访问 | 原IO贡献、文件或dev／ino | 该操作的访问区间、模式／持久化义务与实际调用者；细碎IO并不证明相邻／重复，也不能盲目去掉fsync |
| P1 图片／文本复用 | 实测解码／排版与源码机制 | 源和目标尺寸、内容与配置代次、完整复用键、真实请求构造位置；仅同名点位不足以证明重复或允许降采样 |

下一轮应先获取这些事实或研究其实际发射／获取路径，再扩准入，不能以增加模板或将
调用方的普通`approved=true`作为缺失证据的替代。

## 接入与职责

`unit_optimization_knowledge.h/.cpp`只保存离线审查的20种改法、适用条件、反例、验证和参考来源。
它是优化策略知识，不重新识别根因。`unit_optimization_advisor.h/.cpp`只消费已准入的原生诊断和
已取得的有界事实，复用`perfsage_conclusion_identity`，不解析Trace、不查新事实、不展开唤醒图。
`project_native_frame_explanations`完成原结论准入后统一接入，普通帧、Fence和启动复用；
归并任务用同一投影重算候选。最终portfolio由原生对已保存引用分组。

Python只传递保存候选给普通帧／Fence／启动报告；JS和启动HTML只排版，不按根因名选择模式、
补证、修改支持状态或估计收益。没有增加配置项、模型调用、生产回退、服务部署或应用源码修改。

## 首批覆盖与明确剩余项

| 配方 | 已关联的机制／关键证据 | 具体改法与仍需确认 |
| --- | --- | --- |
| rv_incremental | android_rv_bind／create且同责任事实存在完整实际Running的RV FullInvalidate | 差量列表更新；还需局部变化、item身份和业务更新调用方 |
| image_target_size | 已准入图片解码CPU | 按目标尺寸和有效键准备图片；尺寸、版本、质量及复用前提未知则仍一级 |
| text_reuse | 文本布局CPU | 完整内容／约束键复用；不能仅凭点位认定重复 |
| traversal_updates | 已支持重复遍历／Compose工作 | 在实际状态写入源合并有效更新；不在已有mTraversalScheduled上再造去重 |
| readback_defer | 实际读回CPU／等待或图片编码 | 仅非必要附属结果移出关键路径；用户就是截图／保存则不适用 |
| texture_reuse | 实际纹理／context／shader工作 | 复用同内容及上下文代次的资源；真实丢失和必要首次创建排除 |
| buffer_release | bufferqueue_wait且已有图核验同队列释放唤醒 | 最后合法使用后归还，再做无关工作；仍须证明可移动工作，不能归因释放者全部等待 |
| capture_disable | 已准入graphics_capture和完整endCapture | 关闭本次非必要捕获入口；捕获是目标时排除 |
| forced_sync_disable | 已准入gpu_completion_wait和完整Finishing GPU work | 只检查额外调试等待；不能删正常Fence同步 |
| binder_batch | 实际Binder／宿主IPC同步依赖 | 合并同权限域可合并往返；单次必要调用不强推批量 |
| lock_scope | 已支持锁／Monitor／ART／mixed类型 | 锁内快照、锁外独立工作、校验后短提交；必须有owner与原子性证据 |
| io_access | IO／缺页已有实测且准入 | 按路径或dev／ino定位读取、合并合法相邻访问；缺文件不能抑制原IO原因 |
| database_plan | 查询实测机制 | 依据实际计划和规模选择索引／访问结构；不因慢就断言缺索引 |
| transaction_scope | 数据库锁、commit、storage sync | 外部IO移出写事务、合法提交边界合并；持久性不可牺牲 |
| allocation_lifetime | GC／分配／直接回收等已支持机制 | 消除确证临时对象、收缩引用或驻留峰值；无分配／存活来源不能称泄漏 |
| startup_initialization | class_loading／JIT／AppImage实际工作 | 必要性驱动延迟或适用构建准备；不关闭JIT，不把AppImage当图片 |
| scheduler_isolation | 调度延迟、优先级不足、亲和等待 | 解除实际队列／错误资源域限制；不另设workers上限或盲目加线程 |
| priority_dependency | 原生优先级反转 | 改实际依赖或合法优先级关系；不要求额外同CPU抢占才保留原诊断 |
| network_reuse | network_connect实测机制 | 依据实际客户端复用及响应流约定；HttpURLConnection参考不等全部网络栈 |
| input_critical_path | 输入处理或网络响应／传输依赖 | 必要与附属结果分离；不能让函数早返回冒充目标早完成 |

这20种配方只覆盖其已列模式，不是14类的全部实现。通用function_load、network_wait、
宽阶段、独立提交和未知不硬套方案；其他缺审查的具体机制记`reviewed_solution_knowledge_missing`。
P07流水化、P13截止／质量、重试放大、SIMD／无锁、泄漏等还缺相应可改因素证据，本轮不启用。
OH原生ArkUI／RS独立诊断不纳入本轮平台准入；卓易通应用沿AOSP应用侧机制及已证实宿主依赖共用。

## 字段与归一

`findings[].native_optimization_proposals[]`是可选`repair-proposal/1`：
稳定proposal_id、knowledge_revision、原root_cause_id／diagnosis_refs、scope_refs、pattern_ids、
目标／策略／修改对象／前后行为、逐项preconditions、反例、验证／风险／回退、源码参考及影响依据。
原诊断未改；同一规范根因的多个原生来源合为一个配方候选，refs保留。
候选的收益未知为null，observed_contribution仅引用诊断最大已测影响，不把重复来源求和。
实际设备源码位置和授权固定false，不能从输入附加布尔值晋升为已验证方案。

`native_optimization_audit`记录一级退化的条件／知识缺口、拒绝的特定模式和零新增查询／预算。
不足门槛、candidate／insufficient、估计影响、模型来源、用户排除和宽阶段不能凭候选升根因。
对需要特定点位的模式还核对完整同步函数和调度覆盖；异步／counter不作为栈工作。
该audit不新增报告“缺口”标题，也不把没有候选当分析失败。

`native_optimization_portfolio`为`optimization-portfolio/1`：按配方与规范ID聚合唯一候选引用，
保留来源、观测和现有业务身份。计数仅为已观察到的候选诊断数，不是全量丢帧分母；
无共同缺陷、跨帧物理依赖、跨应用竞争或版本回归因果声明，不推算收益。
缺少业务身份不按相同名称强行拼接；原统计、双侧全量测量和历史结果保留协议继续使用。

## 公开知识复核与针对性研究

复用前轮已经固定的点位源码和锁／等待证据，不走内部脚本派发／Agent交接或在线模型。
本轮在线固定源码镜像访问失败时复读已有相同commit缓存，不改用未固定HEAD。

| 来源 | 本轮核对与方案边界 |
| --- | --- |
| [RecyclerView固定源码](https://android.googlesource.com/platform/frameworks/support/+/edd8bafb328feda384a1048242a66d77f12b6699/recyclerview/recyclerview/src/main/java/androidx/recyclerview/widget/RecyclerView.java#2195) | FullInvalidate涵盖数据集变化路径；不是只凭bind次数证明应局部更新 |
| [ViewRootImpl固定源码](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/core/java/android/view/ViewRootImpl.java#3047) | 已有调度合并；改法指向真实业务触发，不重复添加框架标志 |
| [SkiaPipeline固定源码](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/pipeline/skia/SkiaPipeline.cpp#301) | endCapture在非None捕获后执行；可走回调或序列化，部分保存已有后台化，不建议再盲目后台化 |
| [EglManager固定源码](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/renderthread/EglManager.cpp#621) | Properties::waitForGpuCompletion分支才额外fence；普通交换和同步不能删除 |
| [OH释放源码与收据](native-buffer-backpressure.md) | 同队列释放只证明解除关系；最后使用及可移动工作是二级仍需补齐的条件 |
| [Android绘制优化](https://developer.android.com/topic/performance/issues/render) | 核对全量列表失效、布局变化及具体绑定工作，方案仍需业务身份 |
| [图片准备](https://developer.android.com/topic/performance/graphics/load-bitmap) | 目标尺寸影响解码选择，不能从decoder名虚构实际尺寸 |
| [阻塞与锁调查](https://developer.android.com/topic/performance/anrs/diagnose-and-fix-anrs) | 客户端等待要追服务端；锁等待要看owner，不能一律删同步 |
| [SQLite计划](https://www.sqlite.org/eqp.html)、[Android SQLite实践](https://developer.android.com/topic/performance/sqlite-performance-best-practices) | 计划用于检验扫描／索引，输出格式非稳定API；事务改法保留数据语义 |
| [内存管理](https://developer.android.com/topic/performance/memory-overview)、[线程管理](https://developer.android.com/topic/performance/threads) | 分配／驻留与后台干扰分别取证，不把GC或Runnable名称直接变补丁 |
| [启动调查](https://developer.android.com/topic/performance/appstartup/analysis-optimization)、[编译准备](https://developer.android.com/topic/performance/baselineprofiles/overview) | 必要性、首次使用和构建适用分别验证，不承诺固定比例收益 |
| [HttpURLConnection契约](https://developer.android.com/reference/java/net/HttpURLConnection) | 单个请求实例不能作为多次请求的可复用对象；复用指客户端支持的底层连接／连接池，须正确消费和释放响应 |

## OA1历史集中验收

全部修改完成后集中构建、原生烟测、实际单元ABI、报告投影、同源禁用模块对照和局部成本核验。

2026-10-17 完成首批验收；产物和收据在本机 `outputs/optimization-advice-20261017/`，
不包含提交到仓库的真实Trace，也未切换服务或默认库。

| 检查 | 结果与证据边界 |
| --- | --- |
| 标准C++17生产构建 | 60个生产模块、12组原生smoke全部通过；`build-release.log`。编译采用现有O3／Wall／Wextra／Werror，未降低源码快照完整性检查 |
| 实际单元ABI及报告 | 197项通过，59.26秒；`pytest.log`。覆盖普通帧／Fence／启动、Buffer背压、内容与呈现、AOSP P0／P1、取消／续查／预算、归并和保存报告 |
| 原生规则反例 | 完整／不完整和异步点位、低贡献、估计影响、模型来源、排除条件、未知、基线、缺观测身份、错误平台、不同责任线程／不同生产者、取消、稳定身份及去重均通过；不借用其他参与线程证据 |
| 同源严格对照 | 59个生产对象保持字节不变，仅用显式测试shim禁用advisor；7场景的整份primary、hypotheses、既有解释、状态、责任／时序、预算收据和统计相等。新增候选为图片、文本、捕获、卓易通普通帧、卓易通Fence、启动各1条，缺同队列证据的AOSP释放为0条；`comparison.json`。不是新旧历史实现的全量等价证明 |
| 两份现有真实ftrace | donghu／donghu_tieba_frame只读复跑，分别3／1条窗口finding；除新增可选字段外，完整窗口事实、帧目录、结论及统计相等。两者候选均为0，不伪造业务等价性或正向方案真值；`real-comparison.json` |
| 报告JavaScript | 6组通过，包含候选字段、原结论布局、LLM候选、关键证据、R01来源和分线程调度表；`report-js.log`。保存数据渲染不重新分析，HTML／链接转义已验证 |
| UML | 权威模型128类检查通过，04／06视图已同步 |
| 局部成本 | 5轮交替执行启用／禁用库，7个合成单元场景的各项中位数合计0.5563／0.5063秒，增加约50ms。单项Fence约0.1453／0.1102秒；不能宣称无开销或用此外推大批吞吐。两份真实窗口单次启用耗时1.271／0.231秒，禁用1.418／0.235秒，含预热／缓存波动，不宣称加速；`cost.json`及`*-real-timings.json` |

库SHA256为`a7fad64f7ef107100031c495ca02d6773bb2396fd0961f895eed0a8a0ab436cd`；
成本检查时全部原生源码与构建manifest一致。初次恢复构建因期间修复源码触发完整性拒绝，
失败日志保留；最终源码稳定后重新构建并通过。没有更新冻结输出基线。

OA1时点未完成：没有实际业务源码／设备构建映射和输入等价性证据接入，不能自动输出
最终二级方案；未实施业务补丁，未验证真实改善；没有验收4000份吞吐、完整控制台部署、
所有86模式或OH原生ArkUI／RS方案。后续应针对已命中候选补齐其列明条件与实际修改位置，
通过后再生成最终方案，不能用增加模板数量代替证据闭环。

## RS1列表、IO和图片续补（2026-10-18）

[资源方案](native-resource-solutions.md)在原20种配方内接通rv_incremental/io_access/image_target_size的有界C++计算与源码变换。前文“尚无此类二级适配”的阶段说明由该续补替代；没有外部业务事实时仍一级，不表示通用列表diff/任意IO/图片缓存已完成。
