# AOSP／OH／卓易通帧分析流水线与共用角色设计

状态：设计稿，2026-10-17。用户本轮要求只完成设计；未实现、未构建、未测试。
本轮已经撤回开始尝试的原生实现，不代表下文能力已接入生产。
本设计从属于 README、contracts、migration 和 public-execution-source-map；不替代现有契约。

整体核对及优先级见 [流水线源码与 Trace 完整性审查](render-pipeline-source-audit.md)。
ArkUI 更新／节点工作与 RS 多应用归属的机制及计量设计见
[ArkUI 与 RS 源码研究](arkui-rs-source-study.md)，不将节点个数折算为应用耗时。
该审查补充 RS 同步交接、硬件任务／Fence、AOSP FrameTimeline、ArkWeb 聚合输出与启动端点，
并区分源码已证实、未发射身份和设备待验证；不代表这些能力已经实现。
继续补核的 VSync 交付／模拟恢复、UiFirst 缓存、session 首内容通知、框架发射和
单独设备证据清单见 [流水线续查](render-pipeline-source-continuation.md)。
DVSync 来源检索、PlatformView／Software／Vulkan、缓存离线及多显示分支见
[混合绘制与多显示续查](render-pipeline-mixed-display.md)。该续查约束本设计的子图组合：
区分输入纹理、XComponent 输出与节点纹理导出；空 Hybrid／Overlay 接口不造提交；
按目标输出分开物理呈现、虚拟 Surface 消费、策略 skip 和缓存复用。
离线失败可回原图层，同一内容服务多个输出时复用共同证据，不能重复归属工作。
当前优先补 OH 原生帧与卓易通帧，详见 [优先链路与直接 Buffer 关联](oh-guest-native-frame-chain.md)。
OH 命令事务与独立 Surface 提交分别建子图；卓易通优先核查直接 Buffer→宿主 RS 的路线，
不强求 ArkUI 事务或 SurfaceFlinger。queueId／Buffer seq／node 可提供身份线索，
缺映射时保留现有设备时间候选与局部调查，不将候选升级为私有桥确证。
donghu 已补核帧 641527 的消费属于 RS 475885，目标 Surface 参与该周期提交，
该提交 Repaint 的子调用与等待以 PresentFence_0 350352 配对；相邻 475886 对应 350353。
这是提交批次与 Fence 观测的确定关联；具体 Buffer 到硬件图层的提交快照、精确 signal 仍有缺口。
建层可与前批提交重叠，禁止按 Fence 前最近建层强配；直合成允许 UniRender PostProcess 和 CompThread 重绘分支。
独立 SurfaceView 的代码证明、目标操作／内容需求／可见呈现准入见
[目标内容丢帧设计](content-target-jank-design.md)。应用无新 doFrame 不能单独作为应用未送显的充分条件；
其他内容支路仍在提交也不能独自证明当前操作无卡顿。
其他 AOSP 更新机制与已核发射位置见 [AOSP 内容路径](aosp-content-update-paths.md)：
RT_ONLY、原生输出、媒体／相机、无 Buffer 的属性事务／窗口动画、特殊流／共享消费与远程嵌入
组合到相同角色，不新增平台／API 专属根因；输入纹理、目标内容、状态更新和实际呈现分别关联。
最新两项明确需求见 [目标准入设计第 7 节](content-target-jank-design.md)：
卓易通 Fence 从目标批次／RS 消费反查 UI 或独立生产者；AOSP／guest 雷达先保留主线程标记，
再验证当前操作的目标内容，确证及时可见时以实际线程和路径说明送显方式，
例如“VOutle2-V15 线程通过 SurfaceView／BLAST 独立送显”（非视觉卡顿）；共用分类 ID 聚合统计。
正常分类不作为异常根因追加，不能只凭其他线程提交排除卡顿；原始检测／首条与新验证统计分开保存。

## 1. 要解决的问题

按 AOSP、OH、卓易通建立不同流水线模板，组合可复用角色，使用同一套根因规则。
普通帧、Fence 窗口和启动首帧复用这些模板：先关联身份和依赖，再定位延迟，最后执行调查。
用户可以只调查应用、只调查系统图形侧，或组合其中阶段。
裁切改变调查根节点集合，不改变原始丢帧检测、启动端点和统计定义。
不能通过复制应用规则形成 RS 主线程、UniRender、CompThread 三套根因实现。

### 当前代码核对

| 能力 | 当前代码事实 | 缺口 |
| --- | --- | --- |
| 原生单次生产调用 | analysis_unit.cpp 内完成 plan_scopes→measure_scopes→比较→investigate_scopes→投影 | 目前在统一调查策略构造前就测量原始 scopes；阶段选择必须前移到测量计划生成前，不能只在报告隐藏结论 |
| 应用联合调查 | unit_investigation.cpp 的 query_joint_frame_evidence 接通 Android 同帧 RenderThread 和 postAndWait 责任转交 | Harmony 分支明确返回 not_applicable，不能据此认定 OH 后续线程已进入联合调查 |
| Fence 反向关联 | fence_chain.cpp 已有应用、RS、统一渲染、合成与 Fence 标记及反向链；unit_scopes.cpp 用 application_range 选择应用帧 | 关联内核有角色，不等于生产调查逐个分析了角色；窗口范围选择不能代替完整阶段计划 |
| OH 事务关联 | unit_scopes.cpp 的 harmony_frame_details 使用事务标记关联 RS 消费位置，保存 rs_command_start_ns、rs_frame_start/end_ns | 保存时间字段不是拥有完整的阶段身份、调查结果和阻塞责任链 |
| 共用根因 | frame_engine、trace_engine、EvidencePacket、analysis_dependencies 已提供状态和机制调查 | 应接收新的阶段 scopes；不能新建 compthread_root_cause 等并行规则 |
| 多线程结果 | unit_investigation.cpp 当前 frame_components 主要承载 Android render 子结果及状态 | 需要区分应用渲染、RS 主线程、RS 渲染、合成提交与真正阻塞者，不能统称 render |
| 结论合并 | append_frame_unique 与共享结论 ID 已有合并入口 | 新阶段须保留作用对象和证据、延续首条根因与同帧去重；不能简单合并名称或重复相加耗时 |
| 控制台 | 创建任务接收平台、分析类型、强度等，worker 冻结配置后提交 | 尚无本设计的统一阶段选择、选择身份和按阶段覆盖状态 |
| AOSP 应用侧 | analysis_dependencies 已有 find_render_thread、plan_post_and_wait；生产调查已调用 | 需纳入共用角色计划，保留无完整交接时的独立测量语义，不把所有重叠都判为交接 |
| AOSP／guest 系统侧 | fence_chain 已识别 SurfaceFlinger、swap、RS 和提交角色；部分关系使用时间候选 | 现有候选不证明 guest／host 桥接；不能据该内核存在就宣称整个生产链已接通 |

上述为当前工作区代码盘点，不是完整生产行为验收。

## 2. 线程、阶段、点位必须分开

| 逻辑阶段 | 线程归属与识别 | 典型点位及边界 |
| --- | --- | --- |
| 应用工作 | 应用 UI／主线程；Android 渲染线程按真实同帧关联加入 | OH UIVsyncTask、WM ReceiveVsync／OnVsyncEvent；Android doFrame、DrawFrames；不同平台不能套同一线程模型 |
| RS 事务处理 | render_service 中实际执行事务处理的线程；主线程以进程／线程身份验证 | RSMainThread 是类名；ProcessCommandUni／DoComposition 是点位，不能当线程名 |
| RS 统一渲染 | 实际执行统一渲染任务的线程 | 常见 RSUniRenderThread 名称及 Render vsyncId；短线程名只是显示限制，必须回到 TID、进程和实例 |
| 合成提交 | 实际执行目标图层提交的线程 | 设备 CompThread 与公开 RSHardwareThread 只能通过点位和来源适配确认，不能仅因职责接近就等同；CommitLayers 是阶段点位 |
| 呈现观测 | PresentFence 关联的显示输出与提交实例 | 等待所在的线程不是显示硬件本身；等待结束不表示整个等待区间都在做 CPU 工作 |

公开统一渲染路径中，OH 应用不要求存在 Android 式 RenderThread。
应用侧 RSRenderThread 与服务端 RSUniRenderThread 不是同一角色。
AcquireBuffer 取到图形队列的 Buffer 通常在目标 CommitLayers 前；释放与可复用由相关同步证据决定。
不能从 CommitLayers 出现推断 Repaint 成功、Fence 完成或物理送显。

已补核 RSDrawFrame 包装层的 `Render vsyncId`；RS PostAndWait 有同步、异步、单线程模式，
异步路径解锁主线程后仍会 Render。直合成可绕过 UniRender 实际绘制。
PresentFence 的监测等待、真实 signal 和后续历史时间戳读取分别保留；
任务结束、等待结束或首次 screen commit 回调均不自动证明应用内容已呈现。
UiFirst 可将实际绘制分发给 RSSubThread 缓存任务，并在完成处理后解除首内容通知等待；
它是 rs_render 的分支，不是另一套根因规则。nodeId 还需任务代次和实际缓存消费关系。
UIVsyncTask 的 UINT64_MAX 可表示模拟恢复；ReceiveVsync expectedEnd 与 ArkUI Idle deadline
分别是接收层计算和 Idle 预算，不能当硬件呈现截止。连接分频、消息覆盖和 DVSync 转发需分开。

## 3. OH 链路示意：流水线是执行图，不是固定线程串联

```mermaid
flowchart LR
  T[输入或启动触发] --> A[应用生命周期与 UI 工作]
  A --> B[应用提交或渲染事务]
  B --> C[RS 事务接收与消费]
  C --> D[RS 统一渲染]
  D --> E[合成提交]
  E --> F[显示呈现证据]
  B -.直接图层等实际路径.-> E
  A -.已证明的等待.-> W[锁 Binder FFRT IO 等责任线程]
  C -.已证明的等待.-> W
  D -.已证明的等待.-> W
  E -.已证明的等待.-> W
```

箭头是待依据事实建立的关系，不表示每个 Trace 都具备全部阶段。
同一呈现可包含多应用／图层；同一应用可有多个实例和 Surface；一个 Buffer 可被重复呈现。
绘制、事务处理和提交可重叠，不能按线程顺序硬切成不重叠墙钟区间。
卓易通的 Android 帧到宿主 OH 的桥接只使用已确认的设备适配证据；上游 OH 资料不能证明其私有桥实现。

### 关联准入

- 原始身份包含 source、时钟域、进程／线程生命周期、调用引用；裸 TID 或 vsyncId 不全局唯一。
- 应用帧→事务：实际父子／提交关系及完整事务身份；事务消费通过发送方 PID 与完整索引关联。
- RS→渲染→提交：同 RS 实例、实际 VSync／任务身份及次序；有多个合法候选时保留歧义。
- Buffer 跨队列：区分 Surface／队列、Buffer／slot／提交序号，不能将复用 Buffer 当同一次提交。
- 提交→呈现：显示输出、Fence 身份与对应提交；保留旧 Buffer 重复呈现、丢弃提交及缺失端点。
- 父子关系、显式事务、Buffer 生命周期、调度唤醒、Fence 同步分别是不同边类型；不得互相替代。
- 时间相邻、同名或相同数字只能提供候选。现有设备启发式保持原有适用边界和置信标签，不能升级为确定边。
- 缺失一个阶段不否定已确认的其他阶段；只分析能够独立关联的部分，缺口继续保留。

## 3.1 三条流水线，角色复用，根因规则唯一

流水线描述参与角色、允许的连接和适用证据，不拥有 Running、IO 或锁竞争规则。
角色描述阶段职责和查询边界，不硬编码某个 TID 或线程名；同一角色可以有多个实例。
模板按实际 Trace 装配为执行图后再做范围选择、预算和调查，不能假定每段都存在。

| 流水线 ID | 对象 | 角色连接轮廓 |
| --- | --- | --- |
| aosp | Android 原生应用 | 窗口 UI 的主线程／RenderThread，与独立 Surface 生产者并联，按实际路径进入系统合成／提交→呈现 |
| oh | OH 原生应用 | 应用 UI→RS 事务处理→RS 统一渲染→合成提交→呈现 |
| guest | 卓易通内 Android 应用 | 窗口 UI／RenderThread 与独立 Surface 生产者并联→已验证的桥接路径→宿主 OH 图形链路→呈现 |

这些箭头都需要实际关系证据，不强制每帧经过全部角色。它们是分析模板，不要求引入新的工作流引擎、
独立线程池或每份 Trace 的串行阶段屏障。GPU 是通过任务、队列和同步事实连接的资源工作，
不能虚构为普通 CPU 线程；GPU 原生证据不足时不根据 Fence 墙钟推算 GPU 执行时间。
图中主线程→渲染是窗口 UI 的示意支路，不是所有内容的必经链。
独立 Surface、RT 自驱、远程内容可从实际任务接入；图层属性事务可没有新像素 Buffer；
sideband／shared 必须有模式及实际同步／输出证据，不能凭缺普通帧点位补成正常。

```mermaid
flowchart TB
  subgraph AOSP流水线
    A1[应用主线程] --> A2[应用渲染]
    A2 --> A3[SurfaceFlinger]
    A3 --> A4[显示提交]
    A4 --> A5[呈现]
  end
  subgraph OH流水线
    O1[应用UI] --> O2[RS事务]
    O2 --> O3[RS统一渲染]
    O3 --> O4[显示提交]
    O4 --> O5[呈现]
  end
  subgraph 卓易通流水线
    G1[应用主线程] --> G2[应用渲染]
    G2 --> G3[桥接子图：按已验证路径展开]
    G3 --> G4[宿主RS或已确认的图层消费入口]
    G4 --> G5[显示提交]
    G5 --> G6[呈现]
  end
```

### 共用角色目录

| 稳定角色／阶段 ID | 复用范围 | 职责 |
| --- | --- | --- |
| application | 三种平台 | 应用 UI／主线程、帧前与生命周期工作，以及按目标内容关联的独立生产任务；不要求每项任务都有 doFrame |
| application_render | AOSP、卓易通；OH 仅限实际存在的应用渲染路径 | 同进程真实渲染任务和主线程交接；OH 统一渲染不默认创建该角色 |
| system_composition | AOSP；卓易通有已确认的独立 SurfaceFlinger 时 | 目标 layer／buffer 的系统消费与合成，不等同 OH RS 事务处理 |
| compat_bridge | 卓易通 | 已证明输入输出关系的兼容桥接任务；只有关联边而没有执行任务时，不生成假线程或执行耗时 |
| rs_command | OH、卓易通宿主侧 | 事务接收、消费及渲染状态更新 |
| rs_render | OH、卓易通宿主侧 | 实际统一渲染任务 |
| composition | 三种平台 | 显示提交；AOSP HAL／提交任务与 OH 硬件提交分别适配 |
| presentation | 三种平台 | 呈现端点、重复呈现及同步观测；等待任务用实际线程的共同规则分析 |

角色共用不代表同一个线程、Buffer 队列或 ID 空间。同一物理线程可承载多个角色，
例如 SurfaceFlinger 的合成和提交；按实际调用与任务划分工作，不重复计入整段线程时间。

### AOSP 流水线

1. 主线程覆盖帧前非空闲工作及 doFrame 内 input、animation、traversal 等实际执行。
   doFrame 短不证明生产及时；等待下一次 VSync 的正常空闲不算帧前高负载。
2. RenderThread 复用同进程同帧关联和 postAndWait 责任计划。
   仅扣除已证明的主线程等待责任；UI 提前被唤醒不代表渲染或 GPU 完成。
3. 应用到 SurfaceFlinger 通过窗口／layer、队列和提交实例关联，不凭时间最近确证。
   dequeueBuffer 空槽等待、queueBuffer 提交、latch／acquire 消费分别保存。
4. SurfaceFlinger 的 commit、latch、composite、postComposition 不是同一端点；
   保留 commit 未 composite、旧 Buffer 重复呈现、多输出和消费缺失等分支。
5. swapBuffers 只作提交线索之一；同帧没有提交、提交后未消费、消费后呈现晚分开。
   不用全线程调用次数认定目标帧已送显。
6. Android 的 VSync／FrameTimeline 与显示时间线保持原定义，不套用 OH vsyncId；
   doFrame 中的 commit callback 不等于硬件提交。

补核的 HWUI frameTimelineInfo→BLAST 同 frameNumber 事务→SurfaceFrame／DisplayFrame 链见
[整体源码审查](render-pipeline-source-audit.md)。
FrameTimeline 专用数据源与 B/E／instant 事实分开检查能力；未采集时不从调用名补造完整时间线。

源码依据复用 [源码与点位链路](public-execution-source-map.md) 中对 Choreographer、
DrawFrameTask、Surface／BufferQueueProducer 和 SurfaceFlinger 的固定源码审查。
公开参考不是设备完整埋点或厂商实现已验证的证明。

### 卓易通流水线与桥接分支

应用侧复用 AOSP 的 application、application_render 和主渲染责任计划；
宿主侧复用 OH 的 rs_command、rs_render、composition、presentation。
跨环境桥接只增加关联适配组合点，不重新实现两端根因规则。

下列是按证据选择的拓扑，不代表已经确认卓易通的私有实现：

| 已观测情况 | 装配方式 |
| --- | --- |
| Android 应用→独立 SurfaceFlinger→宿主图形侧 | 复用 system_composition；必须有目标 layer／buffer 从 guest 消费到 host 提交的映射 |
| Android 提交→宿主图层／队列入口 | 不人为补 SurfaceFlinger，按桥接身份接入实际消费或提交阶段 |
| 只看到应用和宿主 CompThread／PresentFence | 两侧分别作局部调查；跨环境边为 unresolved，不按同名或最近时间拼完整链 |

guest 与 host 的 PID、TID、VSync、Buffer 和 Fence 身份分域，即使数字相等也不自动关联。
独立时钟域先验证转换及误差；没有映射时不能直接比较时间。
不据公开 OH 机制推断卓易通直接共用同一个 BufferQueue、零拷贝或没有额外队列。
本项目卓易通场景继续按宿主 OH 错过 VSync 判定丢帧；Android 长帧是生产迟到的取证线索，
不额外计一次宿主丢帧。guest 内部呈现成功不替代 host 呈现成功。

### 不同帧分析方式如何组合流水线

| 入口 | 范围选择 | 后续执行 |
| --- | --- | --- |
| 普通长帧 | 定位目标帧并纳入既有规则准入的帧前工作 | 装配平台流水线，调查所选角色 |
| Fence 窗口 | 从目标输出的 Fence 反找提交与生产候选；保留现有向前最多三帧的边界策略 | 同一平台流水线，不再建 Fence 专属 RS／CompThread 根因规则 |
| 多短帧 | 保留窗口内生产、提交、消费序列和旧 Buffer 复用 | 多帧供给解释，不能把短 doFrame 强行当长帧 |
| 启动首帧 | 启动实例与生命周期→内容生产→目标平台送显 | 相同角色与机制；请求、绘制、提交、呈现端点分别保留 |

窗口优先采用能够解释真实延迟的长帧根因；只有短帧再解释多帧供给与送显。
该判定先选当前操作需要更新的目标内容，窗口 UI 和独立 SurfaceView 可同时存在；
不把全部内容强配最近 doFrame，也不以无关图层更新满足当前操作。
独立支路的正向生产／消费证据必须进入统一准入；只有目标需求和对应证据足够时，才判断目标未绘制／未送显。
“应用未送显”和“末帧已送显但前序帧未送显”分开。没有匹配 RenderThread 时不制造一个，
仍可调查主线程帧前／帧内工作，但不能仅因缺 RenderThread 就断言未送显。

平台模板只提供角色、关系及目标显示机会；范围选择器只定位目标，不决定机制结论。
所有角色进入同一事实查询、状态选择、机制决策、依赖递归、结论去重和统计投影。
同一机制事实输入不能因为流水线名称不同而得到另一套规则结果。

## 3.2 Flutter、React Native、WebView：组合应用侧子流水线

这三类框架有公开代码和文档。OH Flutter 已补充固定公开提交的移植层与点位审查，见
[UI→Raster→Buffer→RS 关联设计](oh-flutter-frame-association.md)；尚未完成设备版本映射或实现验收。
RNOH 与 OH WebView／ArkWeb 已补固定公开源码和发射器审查，分别见
[RNOH 更新—挂载—RS](oh-rnoh-frame-association.md) 与
[ArkWeb 内容—Buffer—RS](oh-webview-frame-association.md)。
三者均为关联设计，不代表当前 PerfSage 已支持完整框架归因。
后续实现仍需固定设备对应提交、核对编译开关、事件格式和实际采集能力。

平台与绘制框架是两个维度，不生成 AOSP×OH×guest×每个框架的一组重复根因规则。
使用三个宿主流水线模板，加可组合的框架子图；同一应用可有原生、Flutter、RN、WebView 混合页面。
框架识别应落实到实例／窗口／Surface／内容子树，而不是检测到一个库就将整份 Trace 标成某种框架。

| 框架子流水线 | 工作角色与交接 | 接到宿主的位置 | 重点问题 |
| --- | --- | --- | --- |
| Flutter | 帧调度→UI 的动画／build／layout／paint→场景交接→Raster→提交 | 实际 Embedder／Surface 路径；Android 接入应用显示链，OH 按移植层接入 | UI 工作迟到、Raster 工作、任务队列回压、资源处理及嵌入原生视图 |
| React Native | JS 更新→Render／Commit／布局→Mount→平台原生视图更新 | Android 进入原生 UI／HWUI；OH 按 RNOH 的真实适配链 | JS 长任务、布局、重复更新、挂载批次、原生模块同步等待 |
| WebView／ArkWeb | 页面脚本／样式／布局／paint→合成与光栅任务→内容提交→宿主嵌入与呈现 | Android WebView 的实际 HWUI／Surface 接口；OH ArkWeb 的组件／Surface 接口 | 页面主线程长任务、布局与绘制、光栅任务、合成等待、宿主同步及资源依赖 |

表中是职责轮廓，不是固定线程顺序或已确认的设备点位名称：

- Flutter 的 UI、Raster、Platform 是角色；线程可能合并，不能要求一定存在四个专用线程。
  Raster 发出 GPU 工作不等于自身 CPU 墙钟都是 GPU 执行。PlatformView 混合绘制需要保留另一支原生视图链。
- RN 旧架构与 Fabric 分别适配；Fabric 的 Render／Commit／Mount 是阶段，Commit 不是硬件提交。
  不能假定 Render／Commit 永远在 JS 线程；高优先级同步路径可在 UI 线程执行。
  原生动画可能不逐帧经过 JS；没有 JS 更新不证明没有新呈现。
- WebView 通常涉及多个进程／线程，但以实际版本为准；Blink 布局／绘制与 Compositor／Raster 不是一个角色。
  合成滚动或动画可复用内容，不必每个显示帧都执行 JS 或重新布局。
  Chromium 的 CompositorFrame、Surface 标识与系统图形 Surface／Buffer 身份不能混同。
- Flutter 内嵌 WebView、RN 内嵌 WebView 等场景按真实父子实例连接子图，不能重复计整段嵌入与被嵌入工作。

### OH 已核对的接入分支

| 子图 | 接入宿主 RS 的路线 | 已确认的关联边界 |
| --- | --- | --- |
| RNOH Fabric／CAPI | RN 成功更新→拆分／挂载任务→ArkTS 或 CAPI 节点→ArkUI 实际消费更新→宿主事务→RS | RN surfaceId 是组件树身份，不是 BufferQueue；部分随机 taskId 会在拆分批次复用，revision 与宿主消费的完整 Trace 映射仍待验证 |
| ArkWeb 普通 Surface | cc／Viz→实际输出→NativeWindow→目标队列 Flush→RS 消费→实际渲染／硬件合成 | OH Graphics.Pipeline 显式写 trace_id；跨输出到系统 Buffer 的映射不能仅靠 SwapBuffers 的尺寸和时间 |
| ArkWeb SYNC_RENDER／Texture | 同一内容生产→应用 IConsumerSurface 消费→DrawSurfaceBuffer→宿主记录／事务→RS | 应用侧 Acquire 不等于 RS 消费；ConsumeWebBuffer 点位在 acquire fence 等待后才开始 |
| ArkWeb 增强 Surface | 增强初始化信息→实际 window／队列→对应消费者 | 公开代码确认有独立分支，本轮尚未核定完整身份映射，不能套普通 Surface 的确定链 |

RNOH 不默认有独立 Raster 或 Android RenderThread；ArkWeb 不默认每个内容帧都更新宿主布局。
RN commit／网页 commit／RS 事务／CommitLayers 是不同阶段，不能只按词名合并。
ArkWeb 的部分 WITH_FLOW 宏在 HiTrace 分支省略 flow ID，只有明确写入名称参数的 trace_id 才是
该来源可用身份；浏览器 Perfetto 的完整 flow 不能默认视为 sys 已有事实。
补核的 SurfaceAggregation 使用内容 trace_id，SendBufferSwap／FinishBufferSwap／SwapBufferAck
使用显示交换 swap_trace_id；两者之间需要实际聚合映射，不按相同数字连接。
FinishBufferSwap 发射在 output device Present 之前，不能作显示完成端点。
多对多提交、内容复用和跨帧批次由共同关联图表达，机制规则不随框架复制。

### 公开研究入口

以下链接确认代码可查，不声称已固定到测试设备使用的引擎版本：

| 对象 | 第一方公开来源 | 下一步源码审查重点 |
| --- | --- | --- |
| Flutter | [引擎架构](https://github.com/flutter/flutter/blob/master/docs/about/The-Engine-architecture.md)、[Flutter 帧生命周期](https://github.com/flutter/flutter/wiki/Life-of-a-Flutter-Frame)、[WidgetsBinding.drawFrame](https://api.flutter.dev/flutter/widgets/WidgetsBinding/drawFrame.html) | Animator::BeginFrame／Render、Rasterizer::Draw、帧身份／flow 与任务队列、Surface 提交；Skia／Impeller 及线程合并分支 |
| Flutter OH | [迁移后的 OH Flutter Engine](https://gitcode.com/openharmony-tpc/flutter_engine)、[维护者示例文档](https://gitcode.com/CPF-Flutter/flutter_samples) | 已核对选定提交的线程、HiTrace、frame_number 交接与 Buffer 消费；详情及未覆盖路径见专项设计，不能直接使用 Android 适配结论 |
| RN | [Render／Commit／Mount](https://reactnative.dev/architecture/render-pipeline)、[线程模型](https://reactnative.dev/architecture/threading-model)、[ShadowTree 源码](https://github.com/react/react-native/blob/main/packages/react-native/ReactCommon/react/renderer/mounting/ShadowTree.cpp) | 架构版本、surface／revision／批次、调度和挂载、重试与同步模块；逐项验证 Trace 发射 |
| RN OH | [OpenHarmony-SIG RNOH](https://gitcode.com/openharmony-sig/ohos_react_native) | 已核对选定 0.72.131 的 runner、HiTrace、Fabric／CAPI 挂载与 ArkUI 节点；详细身份与未覆盖路径见 RNOH 专项设计 |
| Android WebView | [Chromium BrowserViewRenderer 源码](https://github.com/chromium/chromium/blob/main/android_webview/browser/gfx/browser_view_renderer.cc) | 页面内容到宿主绘制的身份与生命周期；进一步审查 Blink、cc、Viz、GPU 及 DrawFunctor 等版本相关路径 |
| OH WebView | [OpenHarmony web_webview](https://github.com/openharmony/web_webview)、[OH Chromium](https://gitcode.com/openharmony-tpc/chromium_src) | 已核对选定 NWeb／cc／Viz／EGL、OH HiTrace 和 ArkUI Surface／Texture 分支；设备版本、Blink 与输出到 Buffer 身份缺口见专项设计 |

### 能解释到什么粒度

1. 只有系统调度与少量框架点位：可以分析实际线程的 Running、Runnable、Sleep、D／IO、
   锁和依赖，但不能只凭线程名命名某个 Dart／JS 函数或“重复 build”。
2. 框架完整阶段与身份可用：可定位 UI／Raster、RN Commit／Mount、网页布局／光栅等阶段及交接，
   以 frame／flow／surface／revision 等实际身份连接；没有因果 ID 时仅保留候选。
3. 有调用栈、符号、组件或页面任务证据：再给出具体方法／组件／更新源的修改建议和适用条件。
   Dart／JS 调用栈、Hermes／V8／Dart 运行时证据可能需要专门采集；系统 ftrace 不自动包含这些信息。

先盘点输入事实能力与采集开关，不把框架自带 Timeline／Chrome Trace／Perfetto 数据默认视为已进入 sys／ftrace。
必要的补充证据按现有接入契约关联时钟和身份，不在 Python 重建事实，不通过默认回退伪装支持。
Debug、Profile、Release 的点位与开销不同，比较必须保持构建和采集条件可比。

### 子流水线如何选择与复用

用户仍选择应用侧、系统图形侧或自定义阶段；框架子图归属应用侧，不增加每个框架一套顶层参数。
application 内区分平台主线程和框架更新任务，application_render 内区分 Raster、平台绘制及内容渲染角色；
跨进程网页任务仍可属于应用内容子图，归属不能仅凭进程边界决定。
若一个框架的子阶段横跨现有两类角色，按实际任务分别归属，不能整条子图强塞同一个线程范围。
前端可在自定义范围中展开已识别的框架子阶段；正式开放时须冻结子阶段选择契约及缓存身份，
不擅自在当前八角色数组中加入临时框架字符串。

同一框架任务可由多个显示帧引用，帧关系是多对多，不按每个 VSync 复制一次业务工作和根因影响。
框架适配只构建角色、工作范围、版本出处与关系；IO、调度、锁、GC／JIT 等实际机制仍复用共同内核。
缺少 JS 业务证据时保留“该任务运行耗时／调度等待”的可证实结论，不能直接建议修改某个组件。
可落地建议需要重复更新、真实调用、资源依赖或关键交接证据，并附功能风险和同口径复验。

待实施验收增加：Flutter 线程合并／无新场景／PlatformView；RN Fabric／旧架构／UI 同步路径／原生动画；
WebView 合成滚动／多 renderer／宿主重复消费；跨框架嵌套、缺 Timeline、版本差异与局部证据保留。

## 4. 三个范围，各负其责

| 范围 | 用途 | 能否越过用户选择 |
| --- | --- | --- |
| 关联范围 | 构造必要的帧、事务、Buffer、Fence 身份和阶段关系 | 可以读取必要的上下游最小身份；不自动触发其根因调查 |
| 调查范围 | 选定阶段的实际工作区间与被证明的依赖责任区间 | 根阶段严格遵循选择；依赖续查遵循下面的停止规则 |
| 展示范围 | 将所选阶段和解释其关系所需的少量上下文画清楚 | 可显示灰色上下文；必须标注未调查，不输出未选阶段根因 |

先有链路身份和阶段计划，再确定事实查询 profile；禁止先跑全链路再过滤输出冒充裁切。
解析和事实完整性仍按原契约，阶段选择不等于丢弃解析事实或制作另一份不完整缓存。

### 依赖越界规则

默认调查“所选阶段及其必要依赖”：例如仅选 RS，RS 被 Binder 服务阻塞时可以调查服务端。
但不能借依赖之名遍历未选择的整条应用流程；每条续查必须有已证明的等待边并使用同一预算。
若责任工作属于明确未选择的流程阶段，到达该边界即停止，保留实际等待与上游责任指向，
记录 stopped_by_selection；若只是外部锁 owner／服务线程，则允许在依赖预算内解释。
前端用固定说明表达此规则，不再增加“无限追踪”等开关。

## 5. 前端选择与请求快照

创建任务新增一个“分析链路”入口，默认完整链路，提供清楚的快捷选项：

| 模式 | 用户看到的含义 | 调查根阶段 |
| --- | --- | --- |
| 完整链路 | 当前平台的应用到显示路径 | 所有适用角色 |
| 仅应用侧 | 应用主线程与实际应用渲染任务 | application、application_render |
| 仅系统图形侧 | AOSP 的 SurfaceFlinger 侧；OH 的 RS 侧；卓易通已观测桥接及宿主侧 | 模板适用的 system_composition、compat_bridge、rs_command、rs_render、composition、presentation |
| 仅 RS 侧 | 分析 RS 事务、统一渲染、合成提交及送显证据 | rs_command、rs_render、composition、presentation |
| 自定义 | 展开复选框，组合上述阶段 | 所选集合，至少一个 |

“完整链路”不宣称尚未接通的启动协调、驱动或私有桥已经有证据；每段独立显示覆盖。
启动任务的 application 包括现有生命周期／初始化及首帧前工作，而不只截取 doFrame。
系统启动协调是可见的上下文及已有依赖调查；未来独立根阶段需另行契约验收，不能偷归入应用。

候选请求字段统一为 analysis_stages 数组，元素仅为共用角色目录中的八个稳定 ID。
这是设计稿的范围扩充，没有已发布字段需要迁移；不维护旧五阶段与新八阶段两套语义。
预设只是前端快捷选择，后端不维护第二套模式与阶段的业务分支。
省略字段为完整链路，保存默认完整意图及每侧平台解析出的实际角色集合。
显式数组按固定顺序规范化；拒绝空集合、重复项、未知 ID 及错误类型，不将少选自动补为完整。
前端按平台展示适用角色；纯 AOSP 的快捷项为系统图形侧，不显示“仅 RS 侧”。
两组对比使用相同选择意图；默认完整在不同平台可展开为不同角色，并分别披露。
显式集合按相同角色定义执行，不适用的一侧不补零；不新增两套选择参数。
保存规范化选择至任务快照、重试／恢复请求、结果身份及报告摘要。
对话创建任务使用同一请求入口及验证契约，不自行拼出另一种执行计划。
Python 只做输入校验、传入和持久化；平台适用性、阶段关联和执行计划由 C++ 决定。

不适用与缺证据区分：Android 原生任务可以没有 OH RS 阶段，返回 not_applicable；
OH／卓易通本应存在但没有采集到关联则为 insufficient_evidence，不能显示“无问题”。

## 6. 原生执行与接口边界

继续一次调用原生完整分析单元，内部按下面顺序装配：

1. 读取事实与检测指标，保留全量基线和原始指标口径。
2. 复用帧／事务／Buffer／Fence 关联能力构造紧凑执行图。
3. 根据所选阶段生成调查计划、明确停止边界和每段覆盖状态。
4. 通过 ScopeQueryPort 按计划查询状态、调用、IO 和依赖事实。
5. 各个已选阶段委托相同的 investigate_scopes／frame_engine／analysis_dependencies；不回 Python。
6. 合并结论与影响证据，生成阶段覆盖、责任链、统计和 Trace 缩略图事实。
7. Python 持久化和发布结果，不重算阶段关联或根因。

下面是设计概念，不要求一概新增业务类：

| 概念接口 | 最小输入／输出 | 复用与约束 |
| --- | --- | --- |
| StageSelection | 稳定阶段 ID 集合 | 不包含根因规则、阈值或线程名配置 |
| 执行图索引 | Store 借用视图→阶段引用与类型化关系 | 复用 fence_chain、transaction_identity、既有平台适配；统一 marker 语义，禁止各入口复制正则 |
| 阶段计划 | 平台模板装配的执行图＋StageSelection＋原 ScopePlan→所选 scopes 与关联缺口 | 普通帧、窗口、启动都委托这里，不每个入口再建一套关联 |
| 单阶段调查 | ScopeDescriptor＋ScopeQueryPort＋预算→现有 InvestigationResults | 不接收完整服务容器；平台关联策略不参与根因决策 |
| 结果合并 | 原首条根因、阶段结果、依赖关系→确定性顺序与证据 | 共享根因 ID；作用对象与归属明确；不依靠报告文字判定 |

新增阶段状态至少区分 selected／not_selected、linked／ambiguous／unavailable、
measured／partial／not_checked，以及停止原因；不要将几个不同维度挤进一个 success。
接口正式落地时同步 contracts、权威 UML 模型、绑定与生产行为测试；本稿不改运行 ABI。

## 7. 各阶段怎样共用根因规则

所有线程都先按既有状态占比与核心问题选择规则分支，再交给共同机制调查：
Running、Runnable、Sleep、D／IO 以及实际机制证据。状态选择阈值不因角色另设一套。

| 阶段侧重点 | 共同规则怎样应用 | 不允许的推断 |
| --- | --- | --- |
| RS 主线程 | 分开事务就绪、命令执行与等待；追具体调用、锁、Binder、IO 和调度 | 仅凭 ProcessCommand 名字称为反序列化；把其他应用的共享工作全算到目标应用 |
| UniRender | 分开准备、实际绘制、资源和同步等待，追 GPU 提交相关责任 | 把 slice 墙钟全部算成 CPU 或 GPU；只凭名称断言纹理上传 |
| CompThread | 先区分上游交付晚、自己 Runnable、提交内部等待和提交后呈现晚 | 将空闲间隙计成排队；将 PresentFence 长等待直接判为该线程计算慢 |
| 应用 | 保留帧前工作和 doFrame；有真实 RenderThread 交接时调用既有责任转交 | 为 OH 凭空补一个 Android RenderThread；把主线程 postAndWait 与执行工作重复累计 |

某阶段有可确认机制，但无法证明它导致这次错过周期时，保留“阶段局部发现”，
不得晋升为确定的端到端丢帧原因。因果关联不足不抹掉已有 IO／调度等局部证据。

## 8. 延迟、影响与首条根因

分别保存阶段墙钟、各调度状态、实际机制影响区间，以及对呈现／启动端点的已证明影响。
使用半开区间；嵌套调用按现有独占／并集规则；多线程重叠时不能把 Running 简单相加当端到端收益。
应用迟交、RS 队列迟启动、GPU 未就绪和显示呈现晚是不同候选原因，须分别有对应证据。
错过 VSync 使用真实目标显示机会及相关提交身份；不得固定 slice 时长替代呈现判断。

默认完整模式保留既有首条根因、名称、优先级和统计；新阶段先追加，不能覆盖原条目。
显式裁切是新的调查范围：未选阶段不生成根因或“待确认”占位；首条为所选范围内按既有规则产生的结论。
这不是改写历史完整报告；新范围单独标注，不能与完整报告的根因分布混成同一统计口径。
即使首条保留，其他阶段解释更多影响时，也应单列有据可查的结论及详情，不挤入第一条。

同一帧同一 root_cause_id 只保留一个顶层条目，多个阶段的证据归并为线程明细。
归并记录中保留应用／RS 自身问题与阻塞它们的责任线程，不能因 ID 相同抹掉对象与依赖边。
标题不含次数和时长；阶段身份、次数、时长、文件路径或 dev／ino 放入详情。
无法归属到目标应用的共享 RS 负载不按应用比例分摊，也不能承诺相同幅度的优化收益。

## 9. 展示、统计与缓存

- 报告摘要展示实际调查范围；按平台显示应用主线程、应用渲染、SurfaceFlinger／桥接、RS 主线程、UniRender、合成和呈现，保留真实线程名与 TID。
- 原始调用点位与线程名分开，S／F／C 不混入 B／E 调用栈。
- 跨线程关系显示为事务、Buffer 交接、唤醒、等待或 Fence；不画未经证明的泛化箭头。
- 展示整个解析出的分析区间，必要上下文灰显。只分析 RS 时不把灰显应用泳道标为已调查。
- 缺证据和未选择是覆盖信息，不是新根因；不在“区间：…”下面重复输出原因待确认。
- 丢帧总量、应用／用例／操作／版本变化保持原检测口径；根因分布注明选择范围。
- 对比阶段指标仅在相同阶段定义与测量端点下比较；跨平台缺失阶段不补零。
- 原始事实缓存身份不因阶段选择变化；分析结果与报告缓存必须包含规范化选择及实际策略版本。
- 修改选择后重新生成调查计划，不能复用不匹配的结果；重试复用同一预算身份和已完成证据。
- 历史仅保留结果时不能扩展未知阶段调查；提示证据不足，不重新构造不存在的中间事实。

## 10. 性能、预算、取消与恢复

执行图和线程索引按 source／事实 generation 构建一次，借用紧凑列和调用引用，不序列化整份 Trace。
按身份建立索引，禁止逐帧扫描全部事务或全部线程；阶段调查只查询所需的精确区间。
同一阶段实例被多个帧引用时，复用证据及其覆盖收据，按各自关联单独投影；不重复消耗调查预算。
预算包含所有阶段及递归依赖，不能通过创建子调查把节点／深度／查询预算重置。
阶段缺预算时保留已得到的正向证据和明确 frontier；恢复只执行未完成计划，不覆盖旧首条。
取消在索引、批量关联、事实查询与依赖展开中检查；使用现有取消类型／协议，不把取消降为普通未知。
并发仍遵循 limits.workers 和现有会话所有权，不新增阶段串行屏障、独立限流或线程池套线程池。
裁切预期减少调查成本，不承诺省掉完整解析时间，更不能因此减少事实完整性。

## 11. 实施顺序与集中验收

本轮止于设计，以下均为待实施：

1. 先冻结阶段集合、边类型、裁切／越界、统计和首条保留契约；同步权威 UML。
2. 整理共用 marker 和平台关联适配，形成一次构建的紧凑执行图；保留设备启发式边界。
3. 在测量前生成统一阶段计划，接入现有根因和依赖内核，补覆盖及预算收据。
4. 接通前端、API、对话、worker 快照、恢复与结果缓存身份；报告只投影原生结果。
5. 完成全部修改后集中构建与测试，不逐小步反复跑测试；冻结基线不更新。

集中验收必须覆盖：

| 类别 | 必须验证的行为 |
| --- | --- |
| 默认行为 | 普通帧、Fence 窗口、启动首条及指标等价；新增阶段解释可独立追溯，不覆盖首条 |
| 阶段选择 | 三个平台的完整、应用、系统图形侧、RS、任意合法组合；未选阶段不发根调查请求；必要身份关联允许读取 |
| 流水线复用 | AOSP 与 guest 应用角色等价；OH 与 guest 宿主角色等价；同一机制事实输入不因模板名使用不同规则 |
| AOSP 特例 | postAndWait 提前返回、无 RenderThread、多 Surface、slot 复用、队列回压、commit 未 composite、重复呈现 |
| 卓易通特例 | 有／无独立 SurfaceFlinger、桥接缺失、两域同号、时钟映射缺失、宿主 VSync 判定和不重复计数 |
| 关联边界 | 跨进程同号、VSync 重复、事务索引复用、UTF-8／封套、缺端点／损坏、歧义、重复呈现与多图层 |
| 责任划分 | 应用迟交、RS 自身慢、UniRender 等待、CompThread 提交慢、呈现晚可区分；不重复计量 |
| 共用机制 | 三种 RS 角色分别触发 Running／Runnable／Sleep／D／IO；同一证据进入相同规则产生相同机制 ID |
| 等待调查 | 锁 owner、Binder、FFRT、IO 文件或 dev／ino；越界停止、循环、深度／节点预算沿用现有语义 |
| 未知语义 | 未选、缺失、不适用、预算耗尽、取消、恢复分别验证；局部正证据不被全局缺口抹掉 |
| 对比统计 | 同操作跨 Trace、用例／应用／版本口径不变；同范围比较与不同范围拒绝混统 |
| 性能资源 | 索引一次构建、同实例复用、无大型事实复制；真实 native 路径测量开销与内存 |
| 发布边界 | 新配置穿透前端→任务→C++→报告；默认不静默回 Python，不自动部署或打开报告 |

验收以实际原生生产入口、行为对照和相关性能为准，不能用编译成功或单个合成函数测试替代。
