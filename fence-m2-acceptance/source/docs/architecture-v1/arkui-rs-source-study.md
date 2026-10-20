# ArkUI 与 RS：源码机制、Trace 证据与应用贡献

2026-10-17。研究与后续实现依据；本轮不修改分析规则、统计、ABI 或运行配置。
固定源码：ArkUI `36e564869291f147d2675c1098dae483eca47ba5`，graphic
`0fa4396a14a9717472a45ca45f184338760f720a`。取得 51 个相关文件，核对下述入口、
点位与分支；不是全部版本、全部组件、图形驱动和商业 HarmonyOS 的穷尽审查。
文件 blob／SHA256／行数收据在 `outputs/arkui-rs-research-20261017/sources.json`。
负载与责任主体点位续查另取得 11 份文件，收据在
`outputs/arkui-rs-marker-load-20261017/sources.json`；细节与反例见第 9 节。
正文来源编号对应文末固定提交链接，源码行号以该提交为准；不能把 master 的行号混入。

## 1. 必须区分的对象与工作

| 对象／指标 | 源码含义 | 禁止的替换 |
| --- | --- | --- |
| 状态依赖 element ID | ViewPU／ViewV2 中需要执行更新函数的元素身份 | 不能当实际绘制节点数、RS node ID |
| ArkUI UINode／FrameNode | 组件树及布局、事件、绘制更新宿主，FrameNode 是其中有布局／渲染职责的一类 | 不能把全部 UINode 当有像素绘制的 FrameNode |
| dirty layout root | 本轮被调度执行布局的根，可能递归处理大量子节点 | 根数量不能代替实际 Measure／Layout 调用数 |
| dirty render root | 按页面收集、去重后进入渲染更新队列的节点 | 集合大小不能代替成功执行的 RenderTask 数 |
| RSNode | 客户端场景／属性／绘制命令对象，NodeId 为 uint64 | 不能与 ArkUI 的 int32 FrameNode ID 强行同号关联 |
| RSRenderNode／Drawable | 服务端场景状态、跨阶段同步参数和实际执行对象 | 事务已选中不代表已绘制；Drawable 被访问不代表全部子树重画 |
| Surface／Buffer | 自绘内容的生产消费载体，也存在统一渲染的显示输出 Buffer | 普通 ArkUI Canvas 节点更新不要求每节点提交一个像素 Buffer |
| 图层／显示提交 | 输出设备本次合成集合 | 图层数不能当 ArkUI 节点数；CommitLayers.size 不能代表应用个数 |

关联键分别保留：进程实例／container instance／FrameNode ID；RS NodeId 与代次；
发送方 PID／transaction index／提交代次；RS VSync 周期；queue／Buffer seq／提交实例；
display／提交批次／Fence。没有源码或采集证据的桥保持未决，不按同号、最近时间补造。

## 2. 应用到显示的主链与旁路

```mermaid
flowchart TD
  S[状态依赖变化／输入／动画回调] --> B[ArkUI Build 与属性更新]
  B --> L[Measure／Layout／几何同步]
  L --> U[渲染更新：Modifier／绘制命令记录]
  U --> T[事务封装与提交]
  T --> I[RS IPC／反序列化／接收队列]
  I --> C[RS 主线程：事务选择与命令执行]
  C --> P[场景树 Prepare／脏区／遮挡／HWC 决策]
  P --> Y[参数与 Drawable 同步]
  Y --> R[UniRender 普通绘制]
  Y --> Q[UiFirst／并行缓存任务与消费]
  P --> H[直接合成路径]
  R --> H
  Q --> R
  X[自绘 Surface：NativeWindow／视频等] --> A[Buffer Acquire 与节点状态]
  A --> P
  H --> O[输出图层／硬件任务／Repaint]
  O --> F[设备 Present 与 Fence 信号]
```

箭头是控制／数据依赖，不保证各阶段每次都有新工作，也不保证来自同一个应用更新。
应用 VSync ID、RS VSync ID、任务帧号和 Fence 序号属于不同身份空间。
单线程、同步和异步路径、直接合成、缓存消费都可能改变实际执行线程或阶段集合。

## 3. ArkUI 内部：为什么会产生工作

### 3.1 状态更新不是全树重建

ViewPU 的 `viewPropertyHasChanged` 把依赖 element ID 放入集合；从空集合首次变脏时请求更新，
不是每次属性写入都独立请求一帧。`updateDirtyElements` 按 ID 排序、先处理父级，清理删除元素，
再执行更新函数；更新中新增待处理项会继续循环。因此要分别记录状态写入次数、依赖扇出、
唯一待更新元素与实际更新函数执行次数。[A5]

ViewV2／ObserveV2 还存在 Promise 微任务、computed／monitor／UI 更新，以及按 container
调度到后续 VSync 的优化路径。不能用 ViewPU 的同步路径解释全部 V2 更新，也不能认为全部
状态计算都位于 UIVsyncTask 内。[A6][A16]

`FlushDirtyNodeUpdate` 先处理冻结解锁、属性、待删除节点，再循环 CustomNode 更新；
该版本循环上限为 3，更新中可追加 dirty node，最后还会处理 TS 更新。
`CustomNodeUpdate name:...,id:...` 是可用的实际更新实例证据；次数不等于唯一组件数。
这个“最多 3 轮”是源码版本事实，不新增成丢帧分析阈值。[A1]

CustomNode:BuildItem 还有 deadline／isTimeout 和 frameRound，超时会保存构建函数／栈，
后续继续；重复出现同一节点可能是分帧预构建，不一定是无效重建。BuildRecycle 与首次 Build
也需区分，不能为了减少调用次数建议关闭复用或强行把预构建集中到一帧。[A10][A17]

可落地调查：先找同一实例／节点的重复更新和 CPU 贡献，再查状态依赖扇出、build 中写状态、
无效更新或同步业务工作。没有属性或业务调用证据时，不生成“某个 @State 导致重建”的确定结论。

### 3.2 标脏传播、边界与队列去重

`FrameNode::MarkDirtyNode` 根据 layout／paint 标志决定测量布局还是仅渲染；
必要时向父级请求布局，在已有 dirty 标记时不重复入队。
`MarkNeedRender` 同样考虑 render boundary、已有 layout dirty，以及父级传播。[A3]

因此一个子节点变化可能最终只出现一个祖先布局任务，但该任务访问很多节点；
大量属性变化也可能合并成少量任务。优化建议应定位实际传播范围、约束及重复执行，
不能从 root 数量小推断工作少，也不能从标脏次数大推断没有去重。

### 3.3 Measure／Layout、追加布局与同步回调

`FlushLayoutTask` 将待布局集合移出、构造 PageDirtySet，再为有效节点调用 CreateLayoutTask；
忽略安全区等延期任务与几何同步有独立处理。CreateTaskMeasure／CreateTaskLayout 点位携带
tag、self、parent、pageId、depth、约束或优先级，可用于识别任务根。[A2][A3]

`FrameNode::Measure/Layout` 及 LayoutWrapper 还有 GONE、约束不变、SkipMeasure、SkipLayout
等分支。观察到一个外层调用只证明进入该段，不证明子树所有算法实际执行。[A3][A4]

`FlushTask` 中 NeedAdditionalLayout、after-layout 回调、重入计数、安全区和单节点补充任务
可导致一轮以上布局；超过特定条件还可能请求下一帧。重复布局要区分几何过渡等预期流程、
回调再次改约束、同节点重复测量，不能一律当异常。[A2]

可落地调查：按节点／约束／轮次比较 Measure、Layout 的实际 Running 和独占贡献，
寻找反复失效的约束、反馈回路、大范围父级传播。只有具体组件／属性证据成立后，
才建议收窄状态依赖、稳定尺寸约束、减少重复布局或使用合适的懒加载／复用。

### 3.4 RenderTask、Modifier 与绘制命令记录

`FlushRenderTask N` 在每个 pageNodes 循环中打印集合大小；之后仍可能遇到空节点、销毁节点、
CreateRenderTask 返回空、任务线程条件不满足。它是“本轮队列节点数”，不是全页面节点数，
也不是成功执行任务数。该版本这里仅直接执行 MAIN_TASK／强制主线程任务，不能据任务类型
枚举就宣称其他任务已被该循环分发执行。[A2]

实际任务点位是 `FrameNode[tag][id:...][parentId:...]::RenderTask`。
PaintWrapper 更新 content／overlay／foreground modifier，并记录对应绘制内容；
RosenRenderContext 的 StartRecording／StopRecordingIfNeeded 委托 RSCanvasNode，
FinishRecording 生成 UpdateRecording 命令。这里主要是更新绘制描述，不能把墙钟当 GPU 工作。[A3][A8][A7][G16]

`SetHostNode → AddFrameNodeInfoToRsNode → RSNode::SetFrameNodeInfo` 保存 FrameNode ID／tag；
所核 SetFrameNodeInfo 只是客户端成员设置，并未在此发逐节点 Trace／事务映射记录。
内部有这份关联不等于输入 Trace 已携带它。[A7][G10]
特定图片 DFX 点位另外显式输出 FrameNode／RS node 对，不能把上述局部结论扩成
“所有 Trace 都没有这条桥”；可用条件及限制见第 9 节。[A25][A26][A27]

### 3.5 帧前与采集开关

UIVsyncTask 中包含动画、回调、输入、Build、UI 任务、Modifier、消息提交；
事件任务、V2 微任务及同步更新也可发生在它之前。研究与后续取证均覆盖与当前更新有因果关系的
帧前工作，不能只取 UIVsyncTask 子树。[A1][A6]

ACE_LAYOUT／MEASURE／BUILD 等宏各有开关；aceDebugTrace 依赖 enableDebug，
stateMgmtProfiler 依赖被初始化的实例，构建还可能去除部分诊断调用。
调试日志、FrameInfo 内存记录、Profiler 数据和实际 B/E Trace 必须分开登记。
没有细粒度节点点位时，节点数／重复次数是未知，不能写成 0。[A9][A13][A14][A15]
计数 C 与异步 S/F 可作事实证据，仍不混进主线程 B/E 同步调用栈。

## 4. RS 内部：从接收到绘制、提交

### 4.1 事务提交、反序列化、选择和执行是不同阶段

已追到具体交接：PipelineContext::FlushMessages → RosenWindow::FlushTasks →
RSUIDirector::SendMessages。无 RSUIContext 时走 RSTransactionProxy，有 context 时走
该实例的 RSTransactionHandler；后者保存 token，不能把同 PID 下多个实例的事务混成一个队列。
SendCommands 可打印 context token，但它不是未经映射就等于 ArkUI instanceID 的同一字段。
带 callback 的路径登记的是事务处理回调，不是显示完成回调。[A1][A11][G30][G31][G32]

FlushMessages 调用 Window::FlushTasks；RSTransactionProxy 管理 common／remote 事务、
线程／时间与批次索引。远程事务为空会出现 `UI skip`，还存在 HybridRender 委托分支。
UI skip 只描述此处无远程命令，不能直接输出“应用未送显”。[A1][G2]

IPC stub 可能复制 Parcel 并转交 RSUnmarshalThread；后者按发送方缓存已解析事务，
校验和流控可能导致拒绝，VSync 请求也存在不同条件。Binder service 返回不等于命令已执行。
必须分开 IPC 排队、拷贝、反序列化、等待 RS 周期、事务被选中与实际执行。[G11][G12][G17]

ConnectionProxy 还有异步请求、Parcel 拆分和发送重试；多个 Parcel／Binder 请求不自动代表
多个应用帧。空的同步事务也有提交路径，不能用命令数量为零推断没有同步语义。[G26]

ProcessCommandForUniRender 按发送方、索引处理有效集合、缓存和跳号；
`[pid:..., index:...]` 包含同步事务路由或直接处理。外层 ProcessCommandUni 包含多个应用批次，
不能全部计给当前分析应用；逐事务点位也必须检查实际同步处理分支。[G1][G3]
普通命令 payload 虽持有 nodeId，现有 Process／PrintType 没有完整逐命令节点 Trace；
这一缺口见 [既有实施记录](../native-layer-presentation.md)。

### 4.2 主线程 Prepare：并非 GPU 绘制

RSUniRenderVisitor 负责节点状态、变换、alpha、脏区、遮挡、跨屏、缓存及 HWC 等准备。
`RSUniRender::QuickPrepare:[name] nodeId[...] pid[...] nodeType[...] subTreeDirty[...]`
直接提供 Surface 身份及创建方 PID；Root Prepare 同样有 node／PID／脏状态。
相关 Prepare 是嵌套遍历，可能 SubTreeSkipPrepare，也有跨节点避免重复访问的分支。[G4]

RSNode::GenerateId／MakeNodeId 明确把创建方 PID 放在高 32 位，ExtractPid 读取它，
服务端 NodeMap 也按该 PID 分桶。因此在明确使用此协议的 NodeId 上可得到创建方 PID，
不必等待每个节点都打印注册事件。[G10][G8][G9]
但仍需区分创建者、当前窗口归属和内容生产者：SCB／Leash、远程嵌入、跨屏、guest 桥接
可能不同；PID 重用、节点代次和宿主进程不能忽略。禁止对任意十进制 ID 都套这个位域规则。

### 4.3 参数同步与线程交接

RSDrawFrame 有同步、单线程、异步模式。异步模式 RenderFrame 在 Sync、部分准备和
任务投递之后 UnblockMainThread，然后才 Render；等待结束不等于绘制完成。
Sync 还会处理 pending nodes、SkipSync、UiFirst 与参数交换。[G5]

公开版本 UniRender runner 名为 RSUniRenderThread，硬件 runner 名为 RSHardwareThread；
RS 主线程使用当前线程 runner。RSMainThread 的类名、Watchdog 名称不能当 Linux comm。
实际设备 CompThread_0、RSUniRenderThre 等名称作为适配证据，结合所在进程和点位识别角色，
不把一个公开版本的线程名强加给所有设备。[G1][G6][G7]

### 4.4 普通 UniRender、裁剪与缓存

Render 调用屏幕／场景根 Drawable。屏幕路径可能等待输出 Buffer、RequestFrame、
合并历史脏区、裁剪、绘制，最后 Flush／PostProcess；屏幕输出请求失败也可提前返回。[G6][G13]

Surface OnDraw 含 name、node ID、alpha、当前／历史脏区和可见区域；不同 skip 点位与正式
OnDraw 必须区分。其内部可能自绘 Buffer、普通子树、缓存图像、离屏、滤镜和 UiFirst。
Canvas Drawable 还检查 ShouldPaint、遮挡、并行任务及缓存策略；基础 OnDraw 执行 background、
content、children、foreground。不能仅凭 OnDraw 名称认定“全量重绘”。[G14][G15][G18]

缓存需要区分生成／更新、命中消费、失效、禁用、资源回收；更新与消费可以位于不同帧。
多个连续更新会触发特定禁用分支，但这不是对所有节点建议开启缓存的理由。
建议需结合实际复用率、更新频率、生成成本、内存和效果正确性。[G18]

### 4.5 UiFirst 与子线程

RSSubThread::DrawableCache 与 RsSubThreadCache::SubDraw 提供节点身份；SubDraw 有自身脏区
和处理计数。主线程消费缓存时，缺缓存可能等待节点任务，也可能按 canSkipWait 返回 false。
必须关联任务代次、状态和消费帧，不能同 node ID 就把任意历史子线程工作归给本帧。[G19][G20][G21]

统计工作在哪帧执行、缓存在哪帧被使用、哪个等待实际阻塞关键路径，是三个问题。
缓存复用不会让历史生成耗时重新成为本帧 CPU；主线程等待和子线程实际工作也不简单相加。
SUBTREE_PARALLEL_ENABLE 对应其他并行路径，完整扩展任务协议未在本轮取得，单独保留缺口。

### 4.6 直接合成、硬件线程与呈现

满足具体状态条件时 DoDirectComposition 可绕过常规树遍历／UniRender；无新内容、冻结屏幕、
捕获及其他条件又有不同分支。因此缺少普通 Render 不能直接认为 RS 未处理更新。[G1]

CommitLayers 点位携带 rate、now、VSync、图层集合大小／名称，但后续仍检查输出有效性和
shouldDropFrame 才执行 Repaint。ReleaseLayers 的 release fence 与显示 present fence 不同；
任务提交、Repaint 返回、监测线程等待结束也不直接等于该内容的硬件呈现时刻。[G7]
逐内容的真实呈现仍需要同显示／同批次／Fence 信号及可见性事实，沿既有设计保留未决。

## 5. 节点数量：可计算什么

| 观测 | 本轮核对的准确口径 | 后续计量约束 |
| --- | --- | --- |
| CustomNodeUpdate | 实际执行的更新调用 | 记录调用次数与唯一 ID；不能反推出所有状态写入 |
| CreateTaskMeasure／CreateTaskLayout | 任务根节点和一次任务阶段 | 不能与子级 Measure／Layout 重复相加 |
| Measure／Layout | 在对应 Trace 开关下观测到的节点访问及 skip | 分别保留执行、跳过、重复访问和缺覆盖 |
| FlushRenderTask N | 每页面每批的队列集合大小 | 保留原始批次数；不能跨轮求和当唯一节点数 |
| FrameNode[...]::RenderTask | 实际任务执行 | 节点键带进程实例／container；没有映射不拼 RS ID |
| RS 主窗口 ProcessedNodes | 主窗口分支清零、执行子树后读取的计数 | 按外层 Surface／RS 周期归属；不是全屏固定总数 |
| SubDraw totalSurfaces／totalNodes | 子任务中清零、DrawUifirstContentChildren 后读取 | 单独保留子任务代次，不能当全屏数量或重新计入缓存消费 |
| RSNodeStats::ReportRSNodeLimitExceeded | 有节点门限、上报时间节流的总量及 Top 窗口统计 | 不是每帧都会有，缺失不能当节点为零或未超限 |

后面三项的关键实现分别在 Surface OnDraw:791–854、SubDraw:790–838、RSNodeStats:49–103。
基础 Drawable 的 totalProcessed 递增发生在部分剔除检查之前，Canvas 的 processed 递增在其
处理尾部；一个全局 atomic、一个 thread_local，计数口径不相同，也不是对 node ID 做唯一去重。
并行、嵌套主窗口和缓存分支还需核对重置边界，不能将数字直接命名为“真正像素绘制节点”。[G14][G18][G20][G22][G23]

## 6. 不同应用对同一 RS 帧的贡献

### 6.1 先确定显示帧、工作实例和归属

以 display／RS 周期／输出提交实例建范围，而不是在整个 Trace 上按线程名求和。
工作键至少包含执行线程、源点位引用、节点／事务／任务代次；多显示与重试分别留实例。
归属依次使用实际工作上的节点／发送方字段、确定的父子或窗口映射、标准 node 创建方 PID。
创建者与业务内容归属分别保存，不能以应用名称字符串或 node 高位覆盖明确的跨进程生产事实。

逐事务执行、QuickPrepare、Surface OnDraw、带身份的子任务可提供不同粒度的工作边界。
普通事务未输出节点 payload 时，可以归属已明确的发送方事务工作，却不能制造其具体节点集合。
没有细粒度命令执行点时，只能给该批执行阶段的归属，不能把等待同步队列也当命令 CPU。

### 6.2 独占 CPU、经过时长与丢帧影响分开

对应用 a、阶段 p、线程 t，定义按已观测调用栈切分后的互不重叠工作区间 E(a,p,t)：

`CPU(a,p) = Σt duration(union(E(a,p,t)) ∩ Running(t))`

切分时使用最内层可确定归属；同一应用嵌套只计一次，已明确属于另一应用的子调用归子应用，
父节点自己的准备／遍历成本仍归父节点；跨应用子树身份不明的部分留未归属，不能默认继承。
阶段也采用最内层排他分类，避免 Prepare 与它包含的缓存／子节点工作重复。

`elapsed(a,p) = duration(union(可归属工作墙钟区间))` 是经过时间；
并行线程 CPU 可以超过经过时间，两者均不是丢帧延迟。关键路径影响必须另外关联截止点和
真实依赖，排除可并行／已提前完成／旧内容复用的工作，不把名义刷新周期当全部应用 deadline。

各状态分别保留：Running、Runnable、Sleep、D／IO、Unknown。
等待可解释主线程或 RS 帧的延后，但不是等待者 CPU 工作；子线程等待链共用既有根因规则。
原因未决、状态未知与归属未知是三种缺口，不互相替代。

### 6.3 不强分共享成本，也不能丢掉它

同显示的屏幕级脏区合并、跨窗口遮挡、全屏滤镜、输出 Buffer 获取、GPU submit、
公共合成、驱动与设备等待可能跨应用共享。除非有明确工作身份和合理的因果模型，否则保留
shared／unattributed。不能按应用数、节点数、脏区面积或事务字节比例折成“精确贡献”。

GPUResourceTag／RSTagTracker 是资源标签或诊断线索，不自动提供每应用 GPU 执行时间。
需要 GPU job／时间戳／上下文与显示批次等实际证据；CPU OnDraw 时间不能当 GPU 时间。

报告应给应用各阶段 CPU、可观测经过时间、等待原因、共享成本、未归属成本与覆盖率。
覆盖率分母使用同一阶段／同一线程集合的可观测 Running，并保证 assigned＋shared＋unattributed
完整且不重复；Unknown 调度与丢失 Trace 单列，不能通过丢掉未知部分让归属率变高。

应用 A 的缓存可能本帧继续显示而没有新 CPU；应用 B 可以完成大量工作但未进入本次输出。
因此“应用参与呈现”“本帧 CPU 贡献”“导致本帧延迟”必须分别输出。

## 7. 当前 PerfSage 能力对照与实施顺序

| 优先级 | 当前事实 | 待实施内容 |
| --- | --- | --- |
| P0 | public_mechanisms.cpp 有 FlushLayout／FlushRender 的实际 Running 机制；补充规则有脏更新、文本、列表、自定义 Build、动画 | 建立统一的节点／批次／轮次事实及开关覆盖；修正仅靠阶段名无法解释具体工作的缺口 |
| P0 | unit_scopes.cpp 已有 QuickPrepare owner 解析，用于 OH 启动的局部链路 | 将节点／创建者／窗口／内容生产者归属提取成共用原生索引，不复制启动／Fence／普通帧各一套 |
| P0 | ContentPathIndex 有直接 Buffer→消费节点→同周期绘制证据 | 补充命令节点的可观测工作与排他计量；缺 payload 映射仍未决，不承诺所有事务到节点闭环 |
| P0 | 有共用调度、等待根因和线程调查 | 增加按 RS 帧、应用、阶段的工作贡献投影，独占 Running、等待与关键路径分开 |
| P0 | OH 启动 helper 已明确 timestamp_source=present_fence_wait_end、presentation_claim=false | 将端点角色与能力检查收敛为共用接口，保持这些限制，不能让后续展示将该观测误称物理 signal；不改变原启动统计 |
| P0 | 当前启动 draw_re 与 ContentPathIndex 的节点绘制表达式仍可匹配含 occlusion skip 的点位 | 统一正式绘制、skip、缓存消费等事件分类，增加与真实发射格式对应的负例；节点工作观测不自动晋升呈现 |
| P0 | 启动 helper 的 Render 正则要求冒号后直接跟数字，固定源码 Render 点位有空格 | 共用 HiTrace 名称与字段解析，验证空格变体；不依赖点位字符串的偶然一致 |
| P1 | 一般调用事实能保留相关点位，但尚无统一节点数量口径 | 接入各类计数的不同重置域、节点去重和重复工作机制，避免节点名称带数字拆分统计 |
| P1 | UiFirst／缓存的部分公开控制流已核对 | 任务提交→执行→完成→缓存代次→消费帧关联；再分析等待、重复生成、无效缓存、失效传播 |
| P1 | 显示／Fence 关联已有局部实现 | 补设备的多输出与直接合成身份，不把无普通 Render 当应用未送显 |
| P2 | 文本／列表／图片／动画有部分现有机制 | 深入各组件专有算法、资源解码／上传与具体业务调用，产出可落地代码修改位置和收益验证 |

所有新事实、索引、计量与机制均在 C++；Python 保留输入、调度、持久化和报告。
优先复用 Store／FactIndex／ScopePlanner／ContentPathIndex／既有根因调查。
本节是后续实施次序，不声称已新增接口／类或完成生产接线，不恢复无关全量迁移。
首条根因及原统计不覆盖；节点数、次数与影响时长进入详情；按原共同结论 ID 去重。

上述两项匹配问题来自本轮静态代码与发射器对照，尚未运行实际反例验证，
不据此宣称已有报告全部错误。修复需补集中行为验证，不能悄悄调整冻结输出。
另须留意公开 ProcessCommand 逐事务点位的 index 使用 `%d`；采集已经截断的身份不能由
解析器恢复完整 uint64，负数也不能无条件按某个平台宽度纠正。须核对字段声明和设备协议，
保留源字段能力与歧义，优先使用完整身份记录。[G1]

### 后续机制必须能支持具体优化

| 问题方向 | 必须先有的证据 | 可以落到代码的优化与复核 |
| --- | --- | --- |
| 状态依赖扇出／重复更新 | 组件／元素身份、依赖变化、更新次数及独占 Running | 缩小真实依赖、避免 build 内写状态；比较同操作更新范围与画面正确性 |
| 大范围布局传播 | 任务根、祖先关系、约束变化、Measure／Layout 工作 | 稳定不必要变化的约束、收窄更新范围；不能随意更改框架 boundary |
| 同帧反复布局 | 同节点／约束／轮次及追加来源 | 排查 after-layout 改尺寸的反馈；先排除预期过渡／安全区逻辑 |
| 组件 Build 昂贵 | 实际 Build／业务工作，区分预构建、复用与首次构建 | 延迟非必要工作、合理懒加载／复用；验证状态一致性与预构建截止 |
| 事务量或拷贝／解析昂贵 | 本次 sender／context／事务实例、大小／命令与执行状态 | 减少无效属性／绘制描述更新；不能单凭字节多建议合并跨实例事务 |
| Prepare 工作大 | 实际节点／脏传播、Running、跳过覆盖 | 找持续变脏的具体节点／属性；不从 subTreeDirty 单个标志推断整树实际重算 |
| 缓存反复生成 | 同节点生成／命中／失效代次、独占 CPU、复用频率及内存 | 稳定失效源或评估是否值得缓存；不泛化为全部开启缓存 |
| 滤镜／离屏成本 | 确认实际分支与对象、CPU 或独立 GPU 证据 | 缩小效果范围／变化区域、减少不必要效果更新，验证视觉一致性 |
| UiFirst 等待／任务积压 | 本次任务就绪／执行／完成、消费及 deadline | 区分调度、生成过慢、旧缓存和缺缓存；不先建议增加并发或调优先级 |
| 屏幕输出／硬件提交慢 | 明确 output／队列、Repaint／drop／Fence 和等待依赖 | 调查输出 Buffer 周转与驱动；共享等待不强行归给绘制节点最多的应用 |

以上是证据到建议的准入条件；没有这些证据，只保留对应阶段和缺口。
对比须固定同操作／内容需求／显示模式，分开 CPU 节省、关键路径改善、内存变化与结果正确性。

## 8. 研究尚未闭合的边界与验收要求

公开源码可继续核对：完整 SUBTREE_PARALLEL 扩展与全部任务协议、全部 OPINC／滤镜／HWC 决策、
资源上传／着色器／驱动内部、旧 ArkUI pipeline、全部文本／图片／列表组件、全部 V2 互操作与回收路径。
本轮只核入口和关键分支，未以文件数量声称这些专项已研究完整。

必须设备对照：实际 OS／graphic／ArkUI 提交与编译宏、HiTrace 类别与细粒度开关、
FrameNode→RS node 可采集映射、任务代次／参数交付、SCB／guest 内容业务归属、真实 GPU 工作、
显示模式／DVSync 扩展、输出批次与 signal、操作需求／目标可见性。公开 OH 不代表商业系统完全同实现。

后续实现应一次性修改后集中验证：正常与多轮布局、队列含无效节点、跨进程子树、同应用多个窗口、
同节点多个任务代次、缓存生成与跨帧消费、直接合成、并行 CPU 超过墙钟、wait 与执行重叠、
计数缺失／截断、节点 uint64 溢出、PID 重用、多显示、取消／预算及现有冻结输出。
本轮只做源码与文档校验，不运行构建／分析回归，不将上一轮 254 项通过当作本轮新能力验收。

## 9. 点位细节：如何表征业务负载与责任主体

本节是后续原生实现的证据规格，不是已经接入的规则或新增运行配置。
每个点位须同时审查格式化参数的实际变量、宏的词法作用域、所在执行分支、
节点／请求实例和采集开关；仅看名称不能决定工作含义或影响时长。

### 9.1 先判定点位的计时范围

| 类型 | 已核例子 | 可用于什么 |
| --- | --- | --- |
| 主要操作区间 | CreateTaskMeasure／Layout、FrameNode RenderTask、正式 Surface OnDraw、UpdateCacheSurface | 在已覆盖的调用范围内交叉 Running、计算独占 CPU；仍需处理前置未覆盖工作 |
| 函数中段到退出 | TextLayoutAlgorithm::MeasureContent | 该 marker 前已完成约束／样式构造、MeasureChildren 与重建检查；不是完整函数时长 |
| 条件块内的参数点 | 文本构造函数、CreateParagraphAndLayout、ReLayoutParagraphs 的部分 ACE_TEXT 点 | 宏在 if 块内，离开块就结束，主要携带参数，实际段落构造／布局在块外继续；不能据此度量该函数 CPU |
| 工作后的计数点 | QuickPrepareScreenRenderNode childNumber、主窗口 total ProcessedNodes、SubDraw totalNodes、Animate 的数量／PID 汇总 | 读工作量及归属线索，实际耗时取对应外层工作，不能取这个短 B/E 的持续时间 |
| 异步交付／回调阶段 | PerformDownload、DownloadImageSuccess | 发起任务和处理返回数据的工作；异步时不代表完整网络传输区间 |
| 分支状态点 | ImageAnimator waitForCache、缓存命中／跳过 | 仅证明状态分支；名字含 wait 不证明线程实际阻塞 |

上述区分来自宏作用域及实际调用位置，不以 Trace 的 B/E、函数名或观察到的长度替代。
尤其“短点位中的负载参数很大”可以触发向外调查，不能把整个外层 Running 都算给该参数。
需有唯一业务上下文、实际执行分支和可解释工作范围；其他无点位覆盖 Running 仍单列未知。

### 9.2 ArkUI 点位字段与计量

| 点位及固定源码位置 | 字段的实际含义 | 负载表征、主体与限制 |
| --- | --- | --- |
| UIVsyncTask，A1:746 | timestamp／vsyncID／instanceID | UI 工作实例及容器锚点；不是业务量；帧前事件／V2 微任务不能漏掉 |
| CustomNodeUpdate，A1:546 | JSViewName、节点 ID | 按实例统计唯一节点、实际更新次数／Running；名字非唯一，也不是业务源码文件行号 |
| CustomNode:BuildItem，A10:72 | self／parent／frameRound／reuseId／parentCustomNode | 组件构建、复用和分帧延续线索；frameRound 递增可代表预构建超时延续，不直接判定重复构建浪费 |
| CreateTaskMeasure／CreateTaskLayout，A3:2258/2271 | 任务根 self、祖先 FrameNode、pageId、depth、约束／优先级 | 调度根的工作量；不能把根与后代耗时相加；parent 的具体祖先获取模式按源码保留 |
| Measure／Layout，A3:4822/4970 | tag／self／parent／key，key 来自 inspector ID | 定位实际组件实例和重复访问；key 可为空，tag 不是组件唯一身份；Skip 分支单列 |
| FlushRenderTask N，A2:240 | 该页面本批 dirtyRenderNodes 集合大小 | 候选队列工作量，不是成功任务数；实际成本看执行的 FrameNode RenderTask |
| TextLayoutAlgorithm 构造，A20:63 | styleUid／isSpanStringMode／size | size 是传入 spans 元素数；点位在 if 内，不包围构造处理 |
| TextLayoutAlgorithm::MeasureContent，A20:112 | id=host FrameNode ID；size=spans_ 分组数；needReCreateParagraph | 与构造函数同名 size 的口径不同，不是字符／行数；重建标志只表示选择线索，不证明成功重建 |
| CreateParagraphAndLayout，A20:504 | Len=content.length()、约束、字体、重建／重排标志 | Len 为 UTF-16 code unit 数，不是 glyph 数；此参数点在 if 内；需另外验证 CreateParagraph／LayoutParagraphs 实际分支及成本 |
| ReLayoutParagraphs，A20:471 | 打印名 id 实际取临时 TextStyle 的 styleUid | 不能把所有名为 id 的参数都当 FrameNode ID；真实段落遍历在后面执行 |
| AdaptMinTextSize，A20:553 | Length=当前文本 UTF-16 长度 | 可调查自适应字号搜索／多次段落处理；该 if 外的作用域覆盖后续流程，仍需区分提前返回 |
| MeasureListItem／Group，A21:1203–1252 | currentIndex 与当前 startPos／endPos | 数字是索引／几何位置；parent List／dataset 代次下统计访问次数、唯一索引和实际 Measure；GetListItem 等前置成本可能在 marker 前 |
| Builder:BuildLazyItem，A22:41/936 | index，分别位于 GetChildByIndex 和 CacheItem | 同名 marker 覆盖即时构建和缓存预构建，需按父上下文区分；缓存命中直接返回时可能没有 Build marker |
| List predict v2／predict Item，A21:2452/2465 | 预构建任务及其索引 | 有 deadline 和剩余项后续投递；stackFromEnd／itemStartIndex 还会转换索引；不能只看 index 推断业务稳定 key |

重复工作要按进程实例／container、父 List／组件、节点／数据代次和操作匹配。
同一个数值 index 在不同列表或数据更新前后不是同一条业务数据；缺稳定 key 时明确只能定位
“此列表当时的该索引”，不能宣称同一业务项被反复创建。

### 9.3 图片链路提供特定的节点映射，但不能偷换解码／等待

ImagePattern::CreateImageDfxConfig（A26:853–864）取 host ID、accessibility ID、
renderContext->GetNodeId；RosenRenderContext 的实现返回 RSNode::GetId（A27:164），
基础 RenderContext 默认返回 0（A28:782）。因此在实际 Rosen 后端、字段有效并且生命周期一致时，
这类点位可提供 **FrameNode→具体 RS node** 的显式桥，优于时间／名称猜测。

ImageDfxConfig 的序列化前缀是
`[nodeId-accessibilityId-canvasNodeId-srcType]-[src]`（A25:99–126）。
前两个字段可为负值，CanvasNodeId 默认 uint64(-1)，GetNodeId 还可能返回 0；
二者都不能被解码成真实 owner PID。解析须按有符号／无符号字段边界读取，
不能直接用连字符 split；保留原始字段及来源。src 在构造配置时被截断，不能当全局唯一请求 key。

| 点位 | 业务与工作含义 | 归属／成本边界 |
| --- | --- | --- |
| CreateImageObj（A24:173） | 加载图片数据、构造对象／元信息；SVG 可构造 DOM | 有 DFX 节点桥，但不是“一定像素解码”；按状态分析 CPU／IO／其他等待 |
| StartDecoding（A26:653） | 选择目标尺寸、质量、HDR 等，并请求 MakeCanvasImageIfNeed | 请求不保证实际解码：存在缓存、重复请求与异步执行；缺解码执行证据不能计为解码时长 |
| PerformDownload（A24:348） | 查网络图片缓存并发起加载 | 包围该发起函数；异步返回时不是整个下载耗时，也不单独证明 socket 正在等待 |
| DownloadImageSuccess（A24:364） | 回调中处理已返回的数据；%zu 是 imageData 字节数 | 回调 CPU 可以归属，不能当网络传输 CPU／耗时；失败／空数据分支仍需检查 |
| ImageAnimator waitForCache（A26:2401） | 缓存尚未完成的分支提示 | 此处没有条件变量等待，点位后离开该分支；不能生成“该线程因缓存 Sleep” |
| ImageAnimator useCache（A26:2388） | 使用已加载缓存并更换子节点／重建上下文树 | 命中缓存仍有工作，不能归零；应测实际更新与后续布局，而不是认为重新解码 |

ImageProvider::RegisterTask 把相同 key 的多个 context 放进同一任务（A24:230–245），
后续请求可能仅登记回调；还可能注册失败／取消。DFX 配置常对应发起执行的请求，
不能因此推断所有消费者都已输出。内部 task key／context 若没有被采集，完整扇出保持未知。
同一任务 CPU 在全局只计一次；各依赖帧的等待影响分别保留，不能将两者相加当总消耗。

这补充了第 3.4 节的普遍映射缺口，但不意味着普通事务 payload、全部图片节点或真实设备
已经具备该桥。本轮只核源码发射，尚未做设备采集与生产解析验证。

### 9.4 RS 点位字段与责任边界

| 点位及位置 | 真正表示什么 | 如何使用、不能推出什么 |
| --- | --- | --- |
| ProcessCommandUni / [pid,index]，G1:1416/1425 | 选中批次／发送方事务，可能同步路由 | sender 是请求来源；实际执行与节点对象另核，外层多应用总耗时不能归一个 sender |
| QuickPrepare Surface／Root，G4:1096/3262 | 节点、创建方 PID、类型、subTreeDirty 与实际 Prepare 分支 | 提供准备工作归属与脏传播线索；dirty=true 不是全子树都处理、也不代表 GPU 高负载 |
| QuickPrepareScreen childNumber，G4:903 | 该屏周期中 QuickPrepareChildren 的非空 child 访问递增计数（G4:1827/1847） | 不是屏幕直属孩子数，也不是唯一 node 数；在工作后打印，计时取外层 Prepare |
| Surface OnDraw，G14:695 | node、矩形、alpha、preSub、当前／历史脏区及可见区域 | 形式化区分正式工作与 skip；矩形是空间线索，不是实际像素操作数，历史脏区受 Buffer age 等影响 |
| CheckUpdateCache，G18:870 | updateTimes 取节点缓存更新 map，type／changed／size 是决策输入 | 不是本帧更新次数、也不是已经执行重建的证明；还存在冻结、尺寸变化、滤镜等分支 |
| UpdateCacheSurface / with filter，G18:231/250 | 实际进入缓存生成／更新路径，携带 node ID | 宏所在分支包围 UpdateCacheSurface 调用，可测 CPU；父 OnDraw 与缓存子调用排他计量 |
| DisableCache by continuous update，G18:212 | 连续更新满足该缓存策略的禁用分支 | “>3”是特定版本策略，不能变成通用性能门限；还需历史生成／命中与具体失效源 |
| SubDraw / totalNodes，G20:798/833 | 前者包围任务绘制，后者是其后计数 | node／任务代次归属，工作 CPU 取外层；跨帧缓存消费不再次计算生成 CPU |
| Animate，G1:3466 | 动画遍历／值更新与相关决策 | 实际执行者是 RS，动画请求创建方和目标节点可能不同，不能只归给 RS 进程 |
| Animate [nodeSize,totalAnimationSize]，G1:3545 | nodeSize 取遍历前集合；totalAnimationSize 遍历中在排除部分节点后累加 | 不是实际求值次数，也不是相同分母；在工作之后打印，不能用其短区间计算动画 CPU |
| Animate from pid，G1:3542；G33:134 | 带条件的 PID 汇总；GetAnimationPid 仅取 manager 第一个动画 ID 的高位 | 可作来源候选，不能视为全部来源、唯一责任应用或按 PID 平均拆分时长 |
| DumpAnimations size，G33:38 | 调试 dump 的动画集合大小 | 不是本帧动画执行工作；禁止仅靠名字／size 归为动画高负载 |
| CommitLayers，G7:286 | 本显示提交批次、rate、now、VSync、layers.size | size 不是应用数，仍可能 drop／无效输出；不按图层数摊公共合成和设备等待 |

RSFilter.cpp 主要是滤镜对象工厂／描述接口，不能从 CreateBlurFilter 次数或半径就给出 GPU
执行成本。需要继续沿实际 Drawable、离屏／缓存与 GPU 证据调查；效果类型仅是业务需求线索。[G34]

### 9.5 表征负载必须同时保留四组量

1. **实际工作量 W**：唯一业务对象、调用／访问次数、任务批次、重复次数、可观测文本／资源大小。
   每项带单位与计数域；未观测不是 0，多个不同口径不能拼成总节点数。
2. **实际执行成本 C**：排他区间与 Running 相交；主／子线程去重，单次与聚合分别给出。
   阶段墙钟、Runnable／Sleep／IO 和缺覆盖 Running 单列，不用 W 按比例分配未知 CPU。
3. **可比单价 c**：同类实际工作在相同业务／约束／缓存／版本条件下的 CPU 分布。
   `c=C/N` 仅在 N 确实对应同一批有计时覆盖的操作时成立；不能拿队列根数除全部布局 CPU。
4. **关键路径影响 I**：是否延迟本次更新截止点、参数交付、提交或目标内容呈现。
   工作 CPU、依赖等待与显示延迟分别输出；“CPU 占比高”不自动证明造成丢帧。

高负载的判断优先基于实际可用 deadline、可解释影响，以及同操作／目标内容下的对照分布；
没有基线或可靠 deadline 时给出观测量和机制证据，不发明全平台通用的节点数／毫秒门限。
节点量显著增加且单价接近对照，可以描述工作量增加；数量接近但单价明显增加，要调查
具体算法／约束／缓存状态及运行环境；阶段大部分是等待，则沿依赖分析，不叫计算高负载。
单价变化也可能来自 CPU 频率、核型、内存和 Trace 覆盖差异，不能只据比值认定框架算法退化。

需要解释总 CPU 差异时，只有同构操作、完整计时与计数域一致，才能写 `C=N*c` 并拆分
数量变化和单位成本变化。对异构节点按组件／阶段／约束分组；不加一个任意的“次数×时长”
权重分数来替代真实工作贡献。片段点位仅能提示机制时继续保留其他状态根因，不能屏蔽 IO 等
更能解释该帧的结论；也不能把未覆盖 Running 全部补给点位中看起来最特殊的函数。

### 9.6 责任主体是有证据的多个角色

| 角色 | 证据与能回答的问题 |
| --- | --- |
| 内容／业务对象 | 应用与窗口／container、FrameNode／RS node、可用 inspector key、列表及数据代次／资源请求；确定“哪块内容” |
| 触发方 | 状态依赖变化、具体 setter／事务 sender、动画来源、图片请求；确定“谁发起”；缺业务栈不能编造属性名／源码行号 |
| 执行方 | 实际 thread／process 与任务实例、Running；确定“谁消耗 CPU”，如 UniRender 代应用绘制 |
| 阻塞方 | 确定等待／任务／锁／IO 依赖的对端与工作；确定“等待谁”，不靠 thread 名或同区间负载猜因果 |
| 共享服务／未知 | 同屏公共合成、共享图片任务、未映射子树、驱动／GPU／设备；保留共享或未归属，不强选一个应用 |

归属链要保留源点位引用和映射方式：直接打印身份优先，其次明确生命周期／父子／请求关系；
只有版本协议明确时才用 NodeId 创建 PID。名称只能帮助展示；相邻时间只能提供候选。
重复映射、截断 src、默认 ID、进程／节点重用和缺 container／任务代次都要降低到部分或未决。
一个节点已归属应用，不等于已证明该应用错误；还需具体机制、异常对照和可修改位置。

可输出的结论示例（名称稳定、不含数字）：

- “列表项构建占用关键帧”：详情指出应用／List／业务项定位能力、即时或预构建、唯一项与次数、CPU
  和相同操作对照；有证据再建议稳定 key、缩小组件更新、调整预构建；不能单凭 index 直接建议修改 key。
- “文本段落重建占用布局”：详情保留真实节点、重建实际分支与覆盖区间、文本单位和约束；
  缺生成／布局耗时只能追加重建线索，不能把短参数点升级为本帧主根因。
- “渲染缓存反复更新”：详情保留 RS node、创建方／内容方、缓存代次、生成与命中、CPU 和失效源；
  缺属性变更证据时建议排查，不能凭 cacheChanged 指定某一业务属性负责。

建议最终应落到已观测组件／请求／RS 节点及其机制，说明可调整位置、适用前提和验证指标。
公有框架的执行函数位置可以给出；业务源码文件／行号只有额外符号、组件元数据或调用栈存在时
才给出。共享根因 ID、首条根因及统计口径保持；本节研究结论不自动成为新根因或生产变更。

### 9.7 后续接入顺序与验证边界

先在共用 C++ 语义解析中区分计时区间／参数点／尾计数／状态分支，按来源字段定义读取身份；
再以既有节点与任务索引接入图片显式节点桥、列表／文本业务上下文和缓存代次；
最后增加排他工作贡献与有证据的负载解释，不维护另一套独立根因规则。
优先反例：同名不同 scope、同名 size／id 不同变量、waitForCache 无阻塞、重建参数点很短、
图片请求去重／取消、src 截断／负值／MAX 节点、不同 List 相同 index、动画 PID 列表不完整、
尾计数不能替代计时、其他状态主导耗时。集中修改后集中测试，不更新冻结输出。

本轮仅源码研究和文档／引用校验，新增 11 份固定文件含 Git blob 与 SHA256 收据。
首次补取超时后重试成功，未改固定版本；没有真实设备 Trace 的字段覆盖／解码执行／GPU 验证，
未修改生产实现，也未运行分析构建或回归测试。

## 固定源码索引

下列链接精确到本轮 Git blob 对应提交；本地副本与摘要在研究缓存中。


| 编号 | 文件（固定提交） |
| --- | --- |
| A1 | [pipeline_context.cpp][A1] |
| A2 | [ui_task_scheduler.cpp][A2] |
| A3 | [frame_node.cpp][A3] |
| A4 | [layout_wrapper_node.cpp][A4] |
| A5 | [pu_view.ts][A5] |
| A6 | [v2_change_observation.ts][A6] |
| A7 | [rosen_render_context.cpp][A7] |
| A8 | [paint_wrapper.cpp][A8] |
| A9 | [ace_trace.h][A9] |
| A10 | [custom_node.cpp][A10] |
| A11 | [rosen_window.cpp][A11] |
| A12 | [ui_node.cpp][A12] |
| A13 | [state_mgmt_dfx.ts][A13] |
| A14 | [state_mgmt_profiler.ts][A14] |
| A15 | [disableProfiler.js][A15] |
| A16 | [v2_view.ts][A16] |
| A17 | [custom_node_base.cpp][A17] |
| A18 | [state_mgmt_console_trace.ts][A18] |
| A19 | [disableLogs.js][A19] |
| G1 | [rs_main_thread.cpp][G1] |
| G2 | [rs_transaction_proxy.cpp][G2] |
| G3 | [rs_transaction_data.cpp][G3] |
| G4 | [rs_uni_render_visitor.cpp][G4] |
| G5 | [rs_draw_frame.cpp][G5] |
| G6 | [rs_uni_render_thread.cpp][G6] |
| G7 | [rs_hardware_thread.cpp][G7] |
| G8 | [rs_common_def.h][G8] |
| G9 | [rs_render_node_map.cpp][G9] |
| G10 | [rs_node.cpp][G10] |
| G11 | [rs_render_service_connection_stub.cpp][G11] |
| G12 | [rs_unmarshal_thread.cpp][G12] |
| G13 | [rs_screen_render_node_drawable.cpp][G13] |
| G14 | [rs_surface_render_node_drawable.cpp][G14] |
| G15 | [rs_canvas_render_node_drawable.cpp][G15] |
| G16 | [rs_canvas_node.cpp][G16] |
| G17 | [rs_render_service_connection.cpp][G17] |
| G18 | [rs_render_node_drawable.cpp][G18] |
| G19 | [rs_uifirst_manager.cpp][G19] |
| G20 | [rs_sub_thread_cache.cpp][G20] |
| G21 | [rs_sub_thread.cpp][G21] |
| G22 | [rs_node_stats.cpp][G22] |
| G23 | [rs_render_node_drawable.h][G23] |
| G24 | [rs_node_stats.h][G24] |
| G25 | [rs_render_service_client.cpp][G25] |
| G26 | [rs_render_service_connection_proxy.cpp][G26] |
| G27 | [rs_uni_render_processor.cpp][G27] |
| G28 | [rs_base_render_util.cpp][G28] |
| G29 | [rs_command.h][G29] |
| G30 | [rs_ui_director.cpp][G30] |
| G31 | [rs_ui_context.cpp][G31] |
| G32 | [rs_transaction_handler.cpp][G32] |
| A20 | [text_layout_algorithm.cpp][A20] |
| A21 | [list_layout_algorithm.cpp][A21] |
| A22 | [lazy_for_each_builder.cpp][A22] |
| A23 | [image_loading_context.cpp][A23] |
| A24 | [image_provider.cpp][A24] |
| A25 | [image_dfx.h][A25] |
| A26 | [image_pattern.cpp][A26] |
| A27 | [rosen_render_context.h][A27] |
| A28 | [render_context.h][A28] |
| G33 | [rs_animation_manager.cpp][G33] |
| G34 | [rs_filter.cpp][G34] |

[A1]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/pipeline_ng/pipeline_context.cpp
[A2]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/pipeline_ng/ui_task_scheduler.cpp
[A3]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/base/frame_node.cpp
[A4]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/layout/layout_wrapper_node.cpp
[A5]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/src/lib/partial_update/pu_view.ts
[A6]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/src/lib/v2/v2_change_observation.ts
[A7]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/render/adapter/rosen_render_context.cpp
[A8]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/render/paint_wrapper.cpp
[A9]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/base/log/ace_trace.h
[A10]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/custom/custom_node.cpp
[A11]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/render/adapter/rosen_window.cpp
[A12]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/base/ui_node.cpp
[A13]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/src/lib/common/state_mgmt_dfx.ts
[A14]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/src/lib/common/state_mgmt_profiler.ts
[A15]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/disableProfiler.js
[A16]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/src/lib/v2/v2_view.ts
[A17]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/custom/custom_node_base.cpp
[A18]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/src/lib/common/state_mgmt_console_trace.ts
[A19]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/bridge/declarative_frontend/state_mgmt/disableLogs.js
[G1]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp
[G2]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/transaction/rs_transaction_proxy.cpp
[G3]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/transaction/rs_transaction_data.cpp
[G4]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_uni_render_visitor.cpp
[G5]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/render_thread/rs_draw_frame.cpp
[G6]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/render_thread/rs_uni_render_thread.cpp
[G7]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp
[G8]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/include/common/rs_common_def.h
[G9]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/pipeline/rs_render_node_map.cpp
[G10]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_client/core/ui/rs_node.cpp
[G11]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/transaction/rs_render_service_connection_stub.cpp
[G12]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/transaction/rs_unmarshal_thread.cpp
[G13]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/drawable/rs_screen_render_node_drawable.cpp
[G14]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/drawable/rs_surface_render_node_drawable.cpp
[G15]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/drawable/rs_canvas_render_node_drawable.cpp
[G16]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_client/core/ui/rs_canvas_node.cpp
[G17]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_render_service_connection.cpp
[G18]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/drawable/rs_render_node_drawable.cpp
[G19]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/feature/uifirst/rs_uifirst_manager.cpp
[G20]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/feature/uifirst/rs_sub_thread_cache.cpp
[G21]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/feature/uifirst/rs_sub_thread.cpp
[G22]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/platform/ohos/rs_node_stats.cpp
[G23]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/drawable/rs_render_node_drawable.h
[G24]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/include/platform/ohos/rs_node_stats.h
[G25]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/platform/ohos/rs_render_service_client.cpp
[G26]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/platform/ohos/rs_render_service_connection_proxy.cpp
[G27]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/render_thread/rs_uni_render_processor.cpp
[G28]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/render_thread/rs_base_render_util.cpp
[G29]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/include/command/rs_command.h
[G30]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_client/core/ui/rs_ui_director.cpp
[G31]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_client/core/ui/rs_ui_context.cpp
[G32]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/transaction/rs_transaction_handler.cpp
[A20]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/text/text_layout_algorithm.cpp
[A21]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/list/list_layout_algorithm.cpp
[A22]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/syntax/lazy_for_each_builder.cpp
[A23]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/image_provider/image_loading_context.cpp
[A24]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/image_provider/image_provider.cpp
[A25]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/image/image_dfx.h
[A26]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/image/image_pattern.cpp
[A27]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/render/adapter/rosen_render_context.h
[A28]: https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/render/render_context.h
[G33]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/animation/rs_animation_manager.cpp
[G34]: https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service_base/src/render/rs_filter.cpp
