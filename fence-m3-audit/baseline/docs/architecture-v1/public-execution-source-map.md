# 丢帧与应用启动慢：端到端源码、Trace 点位与优化链路

E02，2026-10-16。属于 [外部优化闭环](external-optimization-loop.md) 的第一步源码
研究及实现审计，不是全部源文件、设备版本或优化方案的完成声明。读取固定 Git
正文和选定函数控制流；源码清单不等于已经验证每个分支。原文保存在忽略的
`outputs/external-knowledge-e02/sources/`，不提交上游源码、真实 Trace 或私人配置。

后续整体复核见 [帧流水线源码与 Trace 完整性审查](render-pipeline-source-audit.md)：
已补 RS 包装发射器与同步交接、提交／Fence 监测、AOSP FrameTimeline、ArkWeb 聚合输出和
首次 screen commit 边界，修订点位语义；仅设计，不代表生产路径已接通。
再续查的周期／交付、UiFirst、RS→SCB session→AbilityRecord 通知、RNOH listener、
Flutter 外部输入与 Blink 核心点位见 [流水线续查及设备证据清单](render-pipeline-source-continuation.md)。
后续 [DVSync／混合绘制／多显示核对](render-pipeline-mixed-display.md) 记录扩展来源检索，
补 PlatformView 输入、Software／Vulkan 输出、缓存／离线回退及 OH／AOSP display 分支；
区分代码内字段与实际发射字段，不把局部成功或虚拟输出当物理呈现。
最新主线见 [OH 原生与卓易通优先核对](oh-guest-native-frame-chain.md)：
补多实例命令发送／分 parcel／异步解包／缓存消费及 NativeWindow→队列→RS node 的 Buffer 关联线索，
卓易通优先查直接 Buffer 路线，公共机制不替代实际适配层实例证明。
补充 [AOSP 内容更新机制](aosp-content-update-paths.md)：RT 自驱、独立输出、图层属性／系统动画、
sideband／shared／远程内容与 TextureView 分段语义；无新 UI 帧／无新 Buffer 都不能单独判无可视更新。

## 固定版本与实际研究边界

| 组件 | 精确提交 | 本轮主要读取 |
| --- | --- | --- |
| AOSP frameworks/base，android-16.0.0_r1 | 99b01a65cc4c104933788b3143285ab6bae65827 | Trace.java、JNI、Choreographer、ViewRootImpl、ThreadedRenderer、DrawFrameTask、ActivityThread、ActivityMetricsLogger、ActivityTaskSupervisor、ProcessList、生命周期事务项 |
| AOSP frameworks/native | 2827a4a16b0340ecd07c2d5a6c89991799b362bb | Surface、BufferQueueProducer、SurfaceFlinger；不能据此声称已完整研究驱动及全部合成实现 |
| OH HiTrace | 0f54bbf905b0cb7323577d281f015d65e0a91487 | hitrace_meter.cpp 的同步／异步格式、级别／标签、发射开关 |
| OH ArkUI | 36e564869291f147d2675c1098dae483eca47ba5 | ace_trace.h、OHOS adapter、PipelineContext、UITaskScheduler |
| OH graphic | 0fa4396a14a9717472a45ca45f184338760f720a | RS 宏、VSyncReceiver、RSRenderThread、事务代理、RSMainThread、RSHardwareThread |
| OH ability_runtime，OpenHarmony-6.0-Release | cd6063a90b273f4364a97ade0e306596e7d2042b | AMS、UIAbilityLifecycleManager、AbilityRecord、AppMgrServiceInner、MainThread、UIAbilityImpl |
| OH window_manager，OpenHarmony-6.0-Release | 3d609461bd21e7f3ca13128dc8ffc7e91e02699a | VsyncStation、选定 SceneSession／WindowScene 实现；后两份仅盘点和桥接审计，不称全量控制流研究 |

后两仓此前不在本地镜像，本轮通过公开 Git 获取并冻结上述提交。OpenHarmony 的
6.0 分支名只作获取入口；分析和引用使用具体 commit，不将分支 HEAD 作为在线版本。
公开实现不能证明商业 HarmonyOS、卓易通 guest／host 桥或实际设备固件完全等价。

关键原文入口：[AOSP Choreographer](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/core/java/android/view/Choreographer.java#999)、
[AOSP 启动追踪](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/services/core/java/com/android/server/wm/ActivityMetricsLogger.java#210)、
[OH HiTrace 发射器](https://github.com/openharmony/hiviewdfx_hitrace/blob/0f54bbf905b0cb7323577d281f015d65e0a91487/interfaces/native/innerkits/src/hitrace_meter.cpp#L605)、
[OH MainThread](https://github.com/openharmony/ability_ability_runtime/blob/cd6063a90b273f4364a97ade0e306596e7d2042b/frameworks/native/appkit/app/main_thread.cpp#L733)。

## 先从点位发射器理解事件

| 入口与源码位置 | 发射语义 | 分析限制 |
| --- | --- | --- |
| Trace.java traceBegin／traceEnd／asyncTraceBegin；JNI android_os_Trace.cpp:30–102 | JNI 清洗名称中的换行与竖线，限制 Java 名称长度，再交 tracing_perfetto；同步、异步、计数入口分开 | 不假定代码里的字符串与抓取名称逐字相同；不假定所有 AOSP 版本都直接写同一种文本 B/E，需核对采集／导出链 |
| HiTrace FmtSyncBeginRecord:605–635 | B/E 同步区间；H: 前缀，有效 HiTraceId 时插入 `[chain,span,parent]#`，可附级别、标签和 customArgs | 原始名称与元数据保留；同步栈按真实线程与端点构建，链路 ID 本身不证明等待或工作归属 |
| HiTrace FmtAsyncBeginRecord／FmtOtherTypeRecord:637–706 | S/F 名称及 cookie，C 计数；同样可有链路、级别和自定义字段 | S/F 不画成同步调用栈，cookie 不是帧号或 FFRT gid；C 计数不能计算函数执行时长 |
| HiTrace AddHitraceMeterMarker:719–763，ParseTagBits:791–845 | 发射受 tag、级别、PID、FD 等条件控制；D/I/C/M 是输出级别，tag 用两位十进制的位位置编码 | 级别 C 与原始事件类型 C 不同；没有某点位不能推出代码没执行；截断与损坏不补造事实 |
| ArkUI ace_trace.h:29–80、adapter/ohos/osal/ace_trace.cpp:27–98 | ACE scoped 宏经 RAII 与 StartTrace/FinishTrace；commercial 与普通标签不同，layout/event/image 等有独立开关 | 子点位缺失可能由开关造成，不能将父阶段所有 Running 分给唯一可见子函数 |
| graphic utils/log/rs_trace.h:22–32 | RS_TRACE_FUNC／NAME／FMT、异步与计数最终委托 HiTrace | 宏展开、作用域和动态参数共同决定语义，不能把所有含 Render 的名称当同类根因 |

本轮 P0 修复复用零拷贝 `hitrace_name` 视图，让已审核公共机制和 FFRT 解析器理解合法
封套；不改事实名称、原始事件、线程、父子关系或持久格式。其他扫描器及异步端点
仍按原实现，必须单独核对后接入，不能把该局部修复称为全链路格式支持完成。

## 丢帧：AOSP 代码与点位

```mermaid
flowchart LR
  A[输入 消息 动画 业务工作] --> B[scheduleTraversals / postCallback]
  B --> C[收到VSync并调度doFrame]
  C --> D[input animation insets_animation traversal commit]
  D --> E[ViewRoot measure layout draw]
  E --> F[ThreadedRenderer记录 / postAndWait]
  F --> G[RenderThread DrawFrames / syncFrameState]
  G --> H[Surface / BufferQueue / GPU提交]
  H --> I[SurfaceFlinger commit latch composite]
  I --> J[显示合成与present结果]
```

此图是源码调用／数据流轮廓，箭头不是已经从某份 Trace 验证的因果边；GPU、驱动、
HAL 和物理显示末端仍需其实现及完成事件。同步边、队列边和数据消费边不能混同。

| 点位／路径 | 本轮核对的实际工作和分支 | 对归因及优化的要求 |
| --- | --- | --- |
| scheduleTraversals，ViewRootImpl:3047–3084 | mTraversalScheduled 合并待执行遍历；插同步屏障，向 Choreographer 投递 traversal callback | requestLayout 次数不能直接等于遍历次数；“再加一个合并标志”可能重复现有优化，须查实际跨帧重复触发源 |
| Choreographer#doFrame id，Choreographer:999–1118 | callback 开始时计算 jitter，可能重同步、因未调度／FPSDivisor／回退时间提前返回；原始／重同步时间线和 deadline 有区别 | 帧前阻塞可能导致本次已晚；短 doFrame 不排除掉帧，单有 doFrame 不证明有 buffer 或送显；resynced 子点不是另一帧 |
| input／animation／insets_animation／traversal／commit，:280–283、:1101–1190 | 按 callback 类型取出当前到期工作，再执行 callback 链 | 名称是 callback 类别，不是所有输入、动画或系统合成；commit callback 不等于 GPU／HWC 提交 |
| measure／layout，ViewRootImpl:4996、5072–5129 | 调用业务 View 测量／布局；layout 内可能因布局期间 requestLayout 再测量和布局，二次请求可投下一帧 | 需要请求者／节点及实际重复工作证据才能建议修改触发点；一个 layout slice 内也可能有两次布局，不能只数 slice |
| draw、Record View#draw()，ViewRootImpl:5481、ThreadedRenderer:699–755 | 生成／更新渲染记录并交接；分支可能跳绘或无需更新 | 不能把 UI draw 当 GPU 执行；查 display list 更新、真实子调用和资源处理再提方案 |
| postAndWait，DrawFrameTask:82–87 | 在锁下投递 RenderThread run，并在条件变量上等待 | 等待工作转交给已关联 RenderThread；不把主线程等待再计作一次工作，不建议无条件删同步 |
| DrawFrames id／syncFrameState，:90–166、:169–216 | 同帧状态同步；canUnblockUiThread 时可在 context.draw 前唤醒 UI；跳绘分支仍可 flush 上传并 waitOnFences | 等待结束不等于 DrawFrames／GPU 完成；必须分析同帧及实际责任区间，不简单叠加两线程墙钟 |
| dequeueBuffer，Surface:623、BufferQueueProducer:342–467、477–596 | 找空闲 slot，可能分配／重配；阻塞、非阻塞 WOULD_BLOCK 和超时分支不同 | 等待空槽不直接证明 GPU 慢；先确认消费者、slot／queue、release／acquire fence 和实际调度等待 |
| queueBuffer，BufferQueueProducer:983 起 | 校验 slot 和状态，入队、通知，队列计数是计数事件 | 生产不等于消费或显示；不能仅按 swapBuffers 或调用次数计算有多少帧送显 |
| SurfaceFlinger commit／composite／postComposition，:2691、2839、3090 起 | 提交处理、latch／合成、后续呈现统计分开，可能 commit 而不 composite | 需要 layer、buffer、frame timeline、display 和 present 证据；父阶段耗时不自动等于应用受影响量 |

## 丢帧：OpenHarmony 代码与点位

Flutter 自绘制在 OH 上的线程与内容交接不能直接套 ArkUI 的事务路线。
后续固定源码核对见 [OH Flutter 帧关联设计](oh-flutter-frame-association.md)：
frame_number 连接 UI 与 Raster，队列与 Buffer 生命周期连接内容消费；仅为设计补充，未接入生产。

RNOH 普通组件通过 ArkUI 节点接宿主事务，不能强制套 Flutter 的自绘 Buffer 路线，见
[RNOH 固定源码与关联](oh-rnoh-frame-association.md)。OH WebView／ArkWeb 分别核对普通 Surface、
Texture 与增强初始化，见 [网页内容到 RS](oh-webview-frame-association.md)；
OH Graphics.Pipeline 的 trace_id 可连接部分内容阶段，不能自动跨成系统 Buffer 身份。
两项均只补设计，设备版本映射、缺失身份与生产实现仍须按门禁验证。

```mermaid
flowchart LR
  A[WM VsyncStation / VSyncReceiver] --> B[ArkUI UIVsyncTask]
  B --> C[动画 输入 Build 布局 渲染任务]
  C --> D[FlushMessages / RSTransactionProxy]
  D --> E[RS事务接收与消费]
  E --> F[统一渲染及硬件任务投递]
  F --> G[CommitLayers / Repaint或drop]
  G --> H[Fence / 显示完成证据待关联]
```

| 点位／路径 | 实际语义和边界 | 优化研究方向 |
| --- | --- | --- |
| OnVsyncCallback timestamp:frameCount，VsyncStation:181–205 | 收到回调后移动／清空已登记 callbacks，再依次调用；时间参数不等于每个子任务的实际开始 | 查 callback 延后、队列身份和 UI 接收；不能直接把 WM 回调墙钟称为应用计算 |
| UIVsyncTask[timestamp][vsyncID][instanceID]，PipelineContext:738–842 | 顺序执行延迟任务、动画、输入、build、UITaskScheduler、后置工作和消息提交 | 保留 instance 与 vsync；同 VSync 多实例合法，长帧来源可在 layout 之外或帧前 |
| FlushDirtyNodeUpdate／CustomNodeUpdate，:513 起 | 脏属性、删除、业务自定义节点更新等 | 需节点／业务变更及重复更新证据；不能从父阶段断言节点过多 |
| UITaskScheduler::FlushTask，ui_task_scheduler:299 起 | 布局、几何同步、渲染等调度，含条件分支 | 上下文是准入证据，不能把阶段包含关系当作可删同步 |
| FlushLayoutTask／FlushRenderTask，:129 起、:229 起 | 分页脏节点集合、任务创建与执行，空集合／销毁节点／平台配置可跳过 | 现有集合已做部分去重，建议应指向不必要的业务变更、重复构建或具体子任务，而不是泛称增加去重 |
| UI skip，RSTransactionProxy:160–207 | 没有 renderServiceClient 或 remote transaction 为空就提前返回；另一条 client 的 transaction 可能已经提交 | UI skip 不等于应用异常或所有路径没提交，更不证明丢帧；结合目标送显需求与身份判断 |
| RSMainThread::ProcessCommandUni [PID,index]，:1372–1443 | 获取有效事务前已做缓存／排序／索引检查；点位内消费已取得的事务及同步事务分支 | 不是统称反序列化；PID/index 需真实同批关联，等待前序事务需额外证据 |
| RSRenderThread::OnVsync，rs_render_thread:383–399 | 注册帧事件、更新 timestamp，只有 activeWindowCnt 为正才执行 mainFunc | 点位出现不保证该应用完成渲染；此 client RenderThread 也不能仅因线程名等同设备 CompThread |
| CommitLayers rate/now/vsyncId，RSHardwareThread:265–321 | 已投递的硬件 task 中配置输出；可能 drop，无效 device 时不 Repaint，随后释放层 | `now` 来自 param.frameTimestamp，不是应拿来替换 Trace 时间轴的“当前时刻”；点位出现不证明 Repaint、Fence 完成或物理呈现 |

`Waiting for PresentFence_0` 的确切生产文件及设备 CompThread／vsync 桥在以上选定
公开文件中没有得到完整证明。保留现有设备适配和原始观测，不删除它们，也不把
公开 CommitLayers 的存在升级为所有 vendor Fence ID、输出和 buffer 的完整关联。

## 应用启动：源码链路和可观测阶段

### AOSP

启动请求／intent 解析 → Activity 启动与进程创建或复用 → app attach／bind →
Application／providers → Activity 创建／启动／恢复 → 窗口与首次 traversal →
UI／RenderThread → BufferQueue／SurfaceFlinger → 实际呈现。每个箭头需要代码
调用及该次观测的身份；热启动可能跳过创建和 bind，不能强套冷启动流程。

| 点位／实现 | 语义 | 必须补的边界 |
| --- | --- | --- |
| resolveIntent，ActivityTaskSupervisor:767–797 | intent 解析；不是从用户点击到首帧的整个启动 | 需要 caller／目标 activity／用户及 launch identity |
| realStartActivityLocked，ActivityTaskSupervisor:808–843、1021–1052 | 旧 Activity 尚未暂停完毕时返回并延后；条件满足后才构造 LaunchActivityItem 并调度事务 | 启动慢可源于前一个应用的生命周期，不能只分析新应用；该分支没有单独同名 scoped 点位，必须证明实际暂停状态和启动实例 |
| Start proc:，ProcessList:2431–2617 | 进程启动请求路径及其分支 | 不等于 app main 已开始；Zygote／attach 的跨进程完整桥仍需补证 |
| ActivityThreadMain，ActivityThread:9019 起 | app 线程入口的准备作用域 | 不包含后续 Looper 全部生命周期工作，不能把它结尾当启动完成 |
| bindApplication，:2539–2550 → handleBindApplication:7516 起 | 主线程消息执行；后者含 runtime／资源／Application 初始化、providers 与 Application.onCreate | bindApplication 不是单独的 Application.onCreate；函数缺失不自动判热启动 |
| activityStart，LaunchActivityItem.java:216–223 | 创建 ActivityClientRecord 并委托 handleLaunchActivity；不是 StartActivityItem 的 onStart 边界 | 不能仅凭 Start 字样标成纯 onStart；需进一步沿实际业务调用定位创建成本 |
| startActivityItem，StartActivityItem.java:49–51；activityResume，ResumeActivityItem.java:72–75 | 分别委托 handleStartActivity 和 handleResumeActivity，目标生命周期分开 | activityResume 返回不是用户已经看到窗口；onCreate、onStart、onResume 与图形完成分别统计 |
| launchingActivity#seq，ActivityMetricsLogger:210–260 | 解析前创建异步序列，结束后用 instant 说明 failed/canceled/completed 等状态 | 结束本身不能证明成功；seq、状态和目标包需关联，不仅按包名最近时间 |
| launching: package，:1683–1702 | 带 realtime 低位 cookie 的异步追踪；完成或取消都会 stopLaunchTrace | cookie 有截断和复用边界，不能据同名或 end 自动认为首帧送显；不将 elapsedRealtime 与 Trace 纳秒直接混算 |
| notifyWindowsDrawn／fully drawn／图形端点 | 窗口绘制、可交互内容报告和物理呈现属于不同定义 | TTID、TTFD、buffer 提交、draw 结束、present 各自保留；本轮未完整审查 fully-drawn 与显示驱动路径 |

### OpenHarmony

StartAbility → AMS 检查与路由 → UIAbilityLifecycleManager/AbilityRecord → AppMgr
创建或复用进程 → app scheduler 投递 → MainThread 初始化与 AbilityStage／Ability →
前台／窗口 → ArkUI 首次 UI 帧 → RS 事务、渲染、提交及呈现。

| 实现与点位 | 本轮正文确认 | 对慢启动建议的影响 |
| --- | --- | --- |
| AbilityManagerService 的 __PRETTY_FUNCTION__ scoped 点位 | 存在多个入口／重载、检查及提前返回 | 必须识别实际入口和分支；字符串像 StartAbility 不证明能力已成功启动 |
| UIAbilityLifecycleManager::StartUIAbility:190 起，AbilityRecord::LoadAbility:346 起 | session／ability 记录、进程与状态迁移路径 | 场景／ability token／record 与进程不能凭时间最近关联；本轮未补齐所有 IPC proxy 与 SCB 桥 |
| AppMgrServiceInner::LoadAbility:870–1053 | appRecord 缺失时走创建和加载，存在时可走复用／缓存／预加载分支 | 不能仅凭某个初始化点有无判冷／温／热；要核对缓存、预加载和真实进程生命周期 |
| ScheduleLaunchApplication:733–752，ScheduleLaunchAbility:805–840 | 打点包围创建并 PostTask，不覆盖之后的 Handle 执行；PostTask 也可能失败 | Schedule 结束到 Handle 开始的间隙不能直接定为 CPU 调度延迟；先证明同任务、队列和主线程当时的状态 |
| HandleLaunchApplication:1477–1940，HandleLaunchAbility:2473 起 | app 上下文、bundle／模块／runtime 初始化与能力加载；多处提前返回；后者名称可拼 bundle | 单个父点位不能定位是哪项初始化成本，不能建议删掉必要 provider/runtime 初始化 |
| UIAbilityImpl::HandleAbilityTransaction:167 起，Foreground:566–588 | 状态迁移和 OnForeground，静默前台／窗口回调及返回路径不同 | 生命周期执行与窗口前台、首帧呈现不能合并为一个完成事件 |

appspawn 进程创建内部、完整 SCB／窗口生命周期、Ark 及页面加载到首个目标 surface 的
身份链、first-frame notifier 到显示完成的桥仍未完整研究，不以已获取 ability 仓库
替代这些缺口。guest／宿主启动只保留既有捕获证据，不宣称已从公开代码证明商业桥。

## 与 PerfSage 现有实现逐项对照

| 链路环节 | 实际实现落点 | 本轮结论 |
| --- | --- | --- |
| 解析／事实 | trace_lexer、sys_decoder、fact_store；官方 DB 适配 | B/E、S/F、C 分型及原始元数据已存在；fact_store 旧 tag 清理主要识别 M/I，其他级别和 custom 字段需单独审计，不能静默改事实 |
| 帧／Fence | unit_scopes、fence_chain、frame_engine | 已有应用／渲染／合成关联、帧前工作及窗口；部分识别仍依赖无链路前缀名称，P0 还需按消费者迁移到共享名称视图 |
| 等待／线程调查 | analysis_dependencies、public_lifecycle、公共 scenario 内核 | 已有预算、递归、事务／任务身份和责任区间；本轮补公共机制及 FFRT 的合法 HiTrace 名称封套，不放宽真实身份与缺证据门禁 |
| 启动发现 | unit_scopes 的 AOSP／guest／窗口启动分支 | AOSP 自动分支以 activityStart 为入口并要求后续 resume + QueuedBuffer，resume-only 热启动覆盖仍有缺口；显式窗口／guest 路径不能代替该分支验收。部分端点明确 presentation_claim=false，不是源码级 launch/取消状态链的完整实现 |
| 启动阶段 | startup_flow_from_milestones、unit_population | 能按里程碑切分／聚合；边界间时长不是所命名函数的纯执行，也不证明跨边界等待身份 |
| 机制与源码指导 | public_mechanisms、analysis_evidence、unit_verdict_projection、知识表 | 已有确定性状态交集和版本出处；阶段指导不能冒充已验证的修改位置或收益 |
| 优化方案 | 既有 RepairAdvisor 目标及部分指导字段 | 缺通用可执行条件、实际代码路径定位、反例、提案持久化和优化收益验收；这是主要能力缺口，不靠增加点位词表解决 |
| 跨范围 | 操作／用例／应用／版本统计与帧匹配已存在 | 尚不能据相同机制名自动形成跨范围因果或共同可修改位置；历史只存结果时按保留证据限制复核 |

## 能落地的建议应从哪里来

| 场景 | 支持建议前必须具备 | 具体修改方向与已有代码限制 | 验证 |
| --- | --- | --- | --- |
| AOSP 布局期间反复请求布局 | 请求者 View／业务调用位置、同次 layout 的有效请求及二次执行；仅 layout 耗时不足 | 在实际请求者改动布局阶段的状态写入，比较一次性属性更新或安全的后续帧更新；不是给 scheduleTraversals 重复加去重，那里已有 mTraversalScheduled | 布局正确、焦点／触摸与动画行为、二次 pass 和关键路径 Running 是否下降；延迟一帧的视觉风险 |
| OH 同一业务更新引起重复 build/layout | instance／节点／操作身份、实际业务写入及跨帧重复，排除必要动画 | 在状态写入／绑定或节点构建点减少无效更新，评估已有脏集合去重；不能笼统建议在 UITaskScheduler 再加 set | 同质操作、节点输出、build/layout CPU、内存及更新时效 |
| 启动初始化阻塞首帧 | 明确 Application/provider 或 OH Handle 子任务、首帧依赖和调用位置 | 仅对首帧前不依赖的实际工作评估惰性、缓存或调整顺序；不删除必要组件，不把所有初始化改成异步 | 冷／温／热和进程恢复分别验证；首帧／完整可用时间、竞态和首个操作延迟 |
| 上一个应用的 pause 门槛拖延新应用启动 | 旧应用 Activity／主线程、实际 pause 请求和完成、目标 launch 实例及系统状态 | 对旧应用 onPause 中已证实的无关重工作评估移出该同步生命周期；不能只修改新应用，也不能无条件异步化生命周期 | 前后应用状态、资源释放和导航正确性；从启动请求到真实呈现而非只比新进程内耗时 |
| BufferQueue 回压 | queue／layer／slot／buffer、消费者完成及等待证据 | 先定位消费变慢还是生产过量，再评估具体提交节奏、生命周期或消费路径；不直接增加 buffer 数掩盖延迟 | 延迟与队列深度、内存、掉帧、输入响应及多输出正确性 |
| postAndWait／跨进程服务等待 | 实际同帧／同事务责任链、服务端工作和临界路径 | 修改被证实占用路径的具体重复工作／同步边；若只是 CPU 调度则按状态处理，不能无条件删除同步或提升优先级 | 线程安全、顺序、服务协议；等待有效并集与端到端观测同时对照 |

上述是源码导出的条件性修改路径，不是任何真实 Trace 已满足这些条件的声明。
缺实际请求者／版本／依赖证据时输出定向取证计划；不得用泛化模板伪装可实施方案。

## 补齐优先级与本轮交付

| 优先级 | 缺口与验收结果 |
| --- | --- |
| P0，先防错误归因 | 合法 Trace 发射封套和采集完整性；身份／时钟／完成端点；不把 Schedule 结束、取消、提交或阶段存在当完成。本轮先补已审核公共机制与 FFRT 名称视图，其余消费者分批对照 |
| P0，打通一条实际责任链 | 从触发到目标应用帧／启动，再到真实依赖和显示证据；缺桥保留未知，保留现有主根因与统计，不用新启发式覆盖 |
| P1，方案适用条件 | 为已确认根因接入代码路径、具体动作、前提／反例、作用区间、风险与验证；先用一个真实问题贯通，不能拿阶段识别通过替代建议效果 |
| P1，多范围复用 | 通过统一事实和诊断身份聚合同质操作／用例／应用／版本；可比测量与差异因果分开，已删除事实不补造 |
| P2，扩展专项覆盖 | 在前述链路上补 GC、IO、网络、图片、任务／锁等缺口，再独立验收与发布；不恢复内部模型脚本或 Agent 交接流程 |

按代码落点拆出的下一批任务，不能只改一个分析入口：

| 编号 | 具体落点与当前状态 | 验收边界 |
| --- | --- | --- |
| G01 | public_mechanisms／ffrt_markers 共用 HiTrace 名称视图，本轮已写入 | 正常裸名不变；合法链头及 D/I/C/M、UTF-8 保真；损坏、歧义、异步、缺状态和跨进程不晋升 |
| G02 | unit_scopes、fence_chain、transaction_identity 等其余名称消费者；待逐项接入 | 原始帧／事务 ID、半开范围和返回顺序保持；不能顺手按时间最近重关联，必须集中跨入口对照 |
| G03 | unit_scopes 启动自动发现与来源事实；尚未完成 launch seq/cookie/status 与 resume-only 热启动路径 | 冷／温／热、复用、重启、取消、同包并发和 cookie 截断；Trace.instant 的官方导出及文本表达需先核对，不能拿 counter 当成功状态 |
| G04 | analysis_dependencies／EvidencePacket 到源码路径与优化条件，尚未完整接通 | 证明 Schedule→Handle、同帧交接或同事务服务责任后，才解释队列／服务等待；未知仍保留，不因类名相同合并 |
| G05 | RepairAdvisor 设计、原生建议准入和结果资产，尚未形成通用闭环 | 一条具体位置及前后行为的方案贯通多范围身份、反例、正确性与性能复验；阶段 CPU 识别不算该项通过 |

原有 ABI 布局、事实格式、预算和冻结基线保持；兼容入口新增原生批量名称候选接口，
替换会漏证据的 Python 前缀预筛，选出候选后仍由原生严格验证，不将预筛当身份结论。
知识表升级 public-mechanisms/9-hitrace-envelope，
匹配新增合法封套是本轮有意的能力变化，第一条根因及旧格式输出规则不改。构建与
集中行为／性能验证结果统一记入 [外部迭代记录](../external-knowledge-iterations.md)。
