# 卓易通／AOSP：面向解决方案的原生知识接线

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
当前采集通常没有业务源码与输入等价性，候选的`research_level=1`、`target_research_level=2`，
`status=candidate`、`readiness=conditions_required`。本轮不伪造全部前提通过或设备源码映射，
**尚没有自动晋升最终二级方案的设备证据适配器**。不能把本轮称为完整二级闭环。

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

## 集中验收

全部修改完成后集中构建、原生烟测、实际单元ABI、报告投影、同源禁用模块对照和局部成本核验。
结果待填；未通过或未执行项目必须保留。没有真实业务补丁及效果真值时不能声称二级优化已成功。
