# 三平台帧卡根因名称与证据对照

基准为分级改动前的 `6389da1f`。对照范围为单帧、匹配帧差异、依赖线程和帧内专项调查。鸿蒙 UI 和 RS 分开，RS 主线程和渲染线程合看。安卓及卓易通应用主线程和渲染线程合看。安卓点位在卓易通只使用实际可见的客体证据，宿主 RS 按鸿蒙口径。凡标为“按采集”的项目均需本平台自己的点位。

## 分级路径逐项对照

| 分级字段或本次曾用名 | 修改前名称或性质 | 现在的标题和证据 |
|---|---|---|
| function_load | 函数或阶段名＋高负载 | 高负载·原名。保留排他 Running、等效大核、调用次数和原函数表 |
| thread_high_load | 线程名＋高负载 | 高负载·原线程结论。无函数时不编造函数 |
| unknown_cpu_execution | 未知CPU执行耗时(函数覆盖不足) | 有原记录时保留覆盖说明 |
| 未标记执行、未对应负载变化 | 未定位执行 | 保留原线程或未知执行记录，未确认原因及角色写入证据 |
| cpu_supply | 供给不足 | 保留原供给比例、调查、缺失和估算说明 |
| 核型损失、高算力核繁忙 | 高算力核被占用 | 供给不足·高算力核被占用。保留允许核及占用证据 |
| 可迁核时间内的核簇损失 | 未迁大核 | 供给不足·未迁大核。保留原估算口径 |
| 低算力核运行、仅有核簇总量 | 核簇供给损失是证据 | 供给不足。不能由低算力核运行推出未迁大核 |
| 升频滞后 | 提频慢 | 供给不足·提频慢。沿用 frequency_ramp_delay |
| 持续低频、其他频率损失 | 持续低频运行、频率损失是证据 | 供给不足。未确认的限频和提频慢不补猜 |
| 其他限频 | 限频 | 供给不足·限频。保留调频域、频率上限及调查记录 |
| 温控限频 | 温控频率上限限制 | 供给不足·限频·温控频率上限限制。只用有温控来源的记录 |
| ipa_limit | 限频的来源 | 供给不足·限频·IPA 限频。新增来源细分，不能代替功耗限制 |
| priority_insufficient | 优先级不足 | 供给不足·优先级不足，保留原优先级和 Runnable |
| priority_inversion | 优先级反转 | 同步等待·原阻塞关系，优先级反转 |
| preempted | CPU调度延迟 | 供给不足·CPU调度延迟·被抢占后等待。新增细分，切入线程和直接重叠留在证据 |
| wake_queue | CPU调度延迟 | 供给不足·CPU调度延迟·唤醒后排队。新增细分 |
| 其他就绪等待、优先级未知、就绪等待汇总 | CPU调度延迟 | 供给不足·CPU调度延迟。缺优先级不能判定为抢占或优先级不足 |
| interrupt_pressure | 原中断调查 | 不把占用时间直接算成调度延迟，保留原中断证据 |
| 长 IO、短 IO、频繁小 IO、IO 长度未知 | xxx线程IO阻塞 | 同步等待·原线程IO阻塞。按当前 IO 合计排位，保留文件、次数及 dev/ino |
| lock_contention | Java锁竞争、Java Monitor锁竞争或调用方锁竞争 | 同步等待·原关系或原锁名，保留锁事件、持锁方及等待并集 |
| art_runtime_lock | ART 加锁名和锁竞争 | 保留原 ART 锁组和事件，不合并不同锁对象 |
| sleep_dependency、synchronous_wait | 等待方被依赖方阻塞，原原因 | 同步等待·原关系。优先核对贡献线程与原机制 |
| blocker_load、blocker_io_wait | 原线程高负载或线程IO阻塞 | 同步等待·原关系，原因仍归等待方 |
| blocker_ 供给各分支 | 原关系及供给不足、提频慢、限频、CPU调度延迟等 | 复用同一依赖线程的结论。汇总证据仅标注一次 |
| 未展开、遍历截断、线程交接、依赖环、依赖有歧义 | 原因待确认 | 记录停止位置，保留剪枝和未判明时间 |
| 运行算力未知、缺少状态、不可中断等待、状态未知 | 状态观测 | 原因待确认，证据说明缺失或状态，不强判 IO |
| 共同父级、仅比较总量 | 可比范围 | 保留可比较的父级，差异证据列出双侧数值。不得复用单侧原因 |

一级分组“高负载”“同步等待”及三个有专门判据的细分“IPA 限频”“被抢占后等待”“唤醒后排队”属于新增展示层级。线程名、函数名、调用方、GC 等待位置及证据中的动态对象均以当次结论为准。缺少可确认的依赖关系时，“阻塞线程供给不足”等仅说明已识别的类型。

## 原专项与平台结论逐项核对

下表列出分级前的名称模板及其依赖分支短名。两列分别沿用各自的原始输出。同名异义和同一标识在不同点位的不同标题均由原记录决定。没有独立分级时长的调查保持原证据性质，不按同名函数或排序位置补入 TOP5。

- 专项执行证据按同帧原调用起始行和线程核对。单一对应时可用原名及证据，多调用只能作为汇总证据。缺少关联时不把整组时间归给一个函数。
- 等待或依赖证据保留原对象、锁组、文件、调用或依赖链。资源证据保留覆盖范围、估算依据和调查详情。仅有时间重叠的阶段上下文不计入独占贡献。
- 本表是源码对照，不能据此认定实测样本命中了每种专项。差异项只取已匹配帧对的差异记录，参考帧不出差异根因。

| 标识 | 点位 | 原名称或模板 | 原依赖短名 | 保留内容 |
|---|---|---|---|---|
| `shader_compile` | 按采集 | Shader 编译 | Shader 编译 | 专项执行证据 |
| `gc_pause` | 按采集 | GC 停顿阻塞绘帧 | GC 停顿 | 等待或依赖证据 |
| `jit_compile` | 按采集 | JIT 编译占用关键帧 / JIT编译CPU执行 | JIT 编译 | 专项执行证据 |
| `image_decode` | 按采集 | 图片解码 | 图片解码 | 专项执行证据 |
| `image_encode` | 按采集 | 图片编码 | 图片编码 | 专项执行证据 |
| `texture_upload` | 按采集 | 纹理上传占用关键帧 | 纹理上传 | 专项执行证据 |
| `memory_reclaim` | 按采集 | 内存回收/缺页阻塞关键帧 | 内存回收/缺页 | 专项执行证据 |
| `android_monitor_wait` | 安卓点位 | Java Monitor 锁等待阻塞绘帧 | Java Monitor 锁等待 | 等待或依赖证据 |
| `compose_recomposition` | 安卓点位 | Compose 重组占用关键帧 | Compose 重组 | 专项执行证据 |
| `class_loading` | 安卓点位 | 类加载占用关键帧 | 类加载 | 专项执行证据 |
| `android_rv_bind` | 安卓点位 | RecyclerView 列表项绑定占用关键帧 | RecyclerView 列表项绑定 | 专项执行证据 |
| `android_rv_create` | 安卓点位 | 视图创建/布局膨胀占用关键帧 | 视图创建/布局膨胀 | 专项执行证据 |
| `bufferqueue_wait` | 安卓点位 | BufferQueue 等待阻塞提交 | BufferQueue 等待 | 等待或依赖证据 |
| `harmony_page_load` | 鸿蒙 | 页面路由与代码加载 | 页面路由/代码加载 | 专项执行证据 |
| `harmony_rs_marshal` | 鸿蒙 | 渲染指令打包与发送 | 渲染指令打包/发送 | 专项执行证据 |
| `harmony_ffrt_wait` | 鸿蒙 | FFRT 任务等待阻塞关键帧 | FFRT 任务等待 | 等待或依赖证据 |
| `graphics_readback_cpu` | 安卓点位 | 图形读回占用关键帧 | — | 专项执行证据 |
| `graphics_readback_wait` | 安卓点位 | 图形读回同步等待 | — | 等待或依赖证据 |
| `graphics_readback_fence_wait` | 安卓点位 | 图形读回等待源 Buffer | — | 等待或依赖证据 |
| `gpu_completion_wait` | 安卓点位 | 强制等待 GPU 完成 | — | 等待或依赖证据 |
| `text_layout` | 安卓点位 | 文本排版占用关键帧 | — | 专项执行证据 |
| `android_rv_prefetch` | 安卓点位 | 列表预取占用关键帧 | — | 专项执行证据 |
| `compose_layout` | 安卓点位 | Compose 测量布局占用关键帧 | — | 专项执行证据 |
| `graphics_context_creation` | 安卓点位 | 图形上下文创建占用关键帧 | — | 专项执行证据 |
| `graphics_capture` | 安卓点位 | 绘制调试捕获占用关键帧 | — | 专项执行证据 |
| `input_input_handler` | 按采集 | 输入事件处理耗时 | — | 专项执行证据 |
| `shader_cache_cpu` | 安卓点位 | Shader 缓存处理占用关键帧 | — | 专项执行证据 |
| `network_dns` | 按采集 | DNS解析耗时 | — | 专项执行证据 |
| `network_connect` | 按采集 | 网络连接建立耗时 | — | 专项执行证据 |
| `network_tls` | 按采集 | TLS握手耗时 | — | 专项执行证据 |
| `network_response_wait` | 按采集 | 网络响应等待 | — | 等待或依赖证据 |
| `network_transfer` | 按采集 | 网络响应接收耗时 | — | 专项执行证据 |
| `network_processing` | 按采集 | 网络响应处理耗时 | — | 专项执行证据 |
| `network_wait` | 按采集 | 网络等待阻塞关键路径 | — | 等待或依赖证据 |
| `database_query` | 按采集 | 数据库执行耗时 | — | 专项执行证据 |
| `database_lock` | 按采集 | 数据库连接或锁等待 | — | 等待或依赖证据 |
| `storage_sync` | 按采集 | 文件持久化等待 | — | 等待或依赖证据 |
| `database_commit` | 按采集 | 数据库事务提交耗时 | — | 专项执行证据 |
| `json_parse` | 按采集 | JSON解析耗时 | — | 专项执行证据 |
| `data_serialize` | 按采集 | 数据序列化耗时 | — | 专项执行证据 |
| `compression` | 按采集 | 数据压缩或解压耗时 | — | 专项执行证据 |
| `crypto` | 按采集 | 加解密计算耗时 | — | 专项执行证据 |
| `data_sort` | 按采集 | 数据排序耗时 | — | 专项执行证据 |
| `object_allocation` | 按采集 | 对象分配耗时 | — | 专项执行证据 |
| `runtime_pause` | 按采集 | 运行时暂停等待 | — | 等待或依赖证据 |
| `memory_page_fault` | 按采集 | 缺页处理耗时 | — | 专项执行证据 |
| `memory_direct_reclaim` | 按采集 | 直接内存回收耗时 | — | 专项执行证据 |
| `aosp_render_sync_wait` | 安卓点位 | UI与渲染线程同步等待 | — | 等待或依赖证据 |
| `aosp_render_state_sync` | 安卓点位 | UI与渲染线程状态同步执行 | — | 专项执行证据 |
| `oh_ui_layout_execution` | 鸿蒙 | UI布局任务 | — | 专项执行证据 |
| `oh_ui_render_task_execution` | 鸿蒙 | UI渲染更新任务 | — | 专项执行证据 |
| `oh_rs_command_execution` | 鸿蒙 | RS渲染指令 | — | 专项执行证据 |
| `oh_hardware_commit_execution` | 鸿蒙 | 硬件层提交 | — | 专项执行证据 |
| `oh_ffrt_executor_cpu` | 鸿蒙 | FFRT任务 | — | 专项执行证据 |
| `art_app_image_update_cpu` | 安卓点位 | 应用镜像更新CPU执行 | — | 专项执行证据 |
| `presentation_gpu` | 按采集 | GPU关键路径执行耗时 | — | 阶段上下文 |
| `presentation_composition` | 按采集 | 合成处理耗时 | — | 阶段上下文 |
| `presentation_display` | 按采集 | 显示端等待 | — | 阶段上下文 |
| `presentation_render` | 按采集 | 渲染线程处理耗时 | — | 阶段上下文 |
| `presentation_app_draw` | 按采集 | 应用绘制耗时 | — | 阶段上下文 |
| `input_input_queue` | 按采集 | 输入事件排队等待 | — | 阶段上下文 |
| `input_input_dispatch` | 按采集 | 输入事件分发耗时 | — | 阶段上下文 |
| `android_repeated_traversal` | 安卓点位 | 布局请求触发重复遍历 / 布局请求引发长时间遍历 / 重复遍历占用关键帧 | 重复布局遍历 | 专项执行证据 |
| `harmony_dirty_layout` | 鸿蒙 | 脏节点刷新后的布局 | 脏节点刷新及布局 | 专项执行证据 |
| `harmony_text_measure` | 鸿蒙 | 文本内容测量 | 文本测量 | 专项执行证据 |
| `harmony_lazy_build` | 鸿蒙 | 列表项构建与测量 | 列表项构建/测量 | 专项执行证据 |
| `harmony_custom_build` | 鸿蒙 | 自定义组件构建 / 构建…组件高负载 | 自定义组件构建 | 专项执行证据 |
| `harmony_animation` | 鸿蒙 | UI动画计算 | 动画计算 | 专项执行证据 |
| `harmony_buffer_wait` | 鸿蒙 | Buffer/Fence 等待阻塞合成 | Buffer/Fence 等待 | 等待或依赖证据 |
| `gc_execution` | 按采集 | GC执行耗时 | — | 专项执行证据 |
| `gc_completion_wait` | 按采集 | 等待GC完成 / GC完成等待 | — | 等待或依赖证据 |
| `runtime_gc_pause` | 按采集 | 运行时GC暂停 | — | 阶段上下文 |
| `resource_power_cap` | 按采集 | 功耗频率上限限制 | — | 资源证据 |
| `resource_cpu_quota` | 按采集 | CPU配额限制等待 | — | 资源证据 |
| `cpu_affinity_capacity_limit` | 按采集 | CPU亲和限制下的低容量核运行 | — | 资源证据 |
| `cpu_affinity_wait` | 按采集 | CPU亲和限制下的调度等待 | — | 资源证据 |
| `kernel_irq_*` | 按采集 | IRQ … 占用关键线程所在 CPU | — | 资源证据 |
| `scheduler_repeated_*` | 按采集 | 沿用对应锁组名 | — | 等待或依赖证据 |
| `scheduler_state_*` | 按采集 | 沿用已确认的状态分支结论 | — | 等待或依赖证据 |
| `d_wakeup_dependency_*` | 按采集 | D 等待唤醒链：线程，原根因 | — | 专项执行证据 |
| `blocker_*` | 按采集 | 依赖线程＋原专项名 | — | 等待或依赖证据 |
| `content_submission_observed` | 按采集 | 独立视频层持续呈现等原观测 | — | 阶段上下文 |

## 本轮报告回放

使用既有真实 Trace 的保存结果和新版帧卡脚本逐卡核对。旧证据统计只计算具备分级数据、原证据文本非空且非状态补充的记录。复用要求原证据文本出现在对应帧卡的正文或标明范围的汇总证据中。这个数量与时长覆盖率分开统计。

| 样本 | 单帧 | 匹配差异 | 旧证据 | 复用原文 | 未列入 TOP5 |
|---|---:|---:|---:|---:|---|
| 卓易通 | 6 | 1 | 15 | 12 | 3 条独立视频层呈现观测 |
| 安卓 | 4 | 0 | 5 | 5 | 无 |
| 鸿蒙 | 253 | 23 | 247 | 238 | 9 条 RS 主线程与同帧渲染线程交接记录 |

原记录仍保留在分析数据中。独立视频层呈现没有相应的互斥帧时长，RS 同帧交接不能再按外部依赖线程阻塞计一次。此次回放没有重新采集 Trace，安卓差异帧和缺少真实命中的专项不作现场验证结论。

## 核对入口

- [原结论命名及阻塞关系](../../native/unit_grouping.cpp) 和 [专项调查、资源证据及平台规则](../../native/unit_supplementary_explanations.cpp)
- [原函数和供给证据](../../src/perfsage/analysis/results.py) 和 [导出字段](../../src/perfsage/report_html_projection.py)
- [单帧及帧对计算](../../native/frame_attribution.cpp) 和 [帧卡投影](../../static/report.js)

分级贡献与原调查估算值可能不同。统一用分级贡献排序，先核对全量互斥微秒和帧长或有符号帧长差，再截取 TOP5。证据不参与二次分摊。
