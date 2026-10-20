# RG3 独立审查：启动责任与优化

## 第一阶段（不可重写）

在读取 RP09–RP12 作者提案前保存；本阶段只读取 R00 问题、已有架构与固定原文和当前消费者。

规范 JSON 摘要：`900bf3ea10e7cb4bdb0ee1262270e6269d19cca6245c87b163d40c48ed2777d8`；冻结原件 `outputs/sprint-20261018-rg3/auto-review/phase1-frozen.json`。

- **I01 / RP09**：冷温热必须依赖进程是否存在、Activity 新建/附着、启动结果与启动实例；bindApplication 缺失不是热启动证明。 依据：ActivityMetricsLogger.java:334-352, native/unit_scopes.cpp:auto_startup_scopes。反例：采集在 bind 后开始、进程重启或 Activity 重建，单点有无不能区分。
- **I02 / RP09**：既有 JIT/AppImage Running 并集规则应复用。阶段不是编译成功、必要性、IO 或可安全禁用的证明。 依据：compiler/jit/jit_compiler.cc:176-221, runtime/class_linker.cc:1752-1785, native/public_mechanisms.cpp:35-46,128-147。反例：后台 JIT 与启动重叠却无依赖；AppImage 更新提前失败或属必要修补。
- **I03 / RP10**：provider 安装先于 Application.onCreate；初始化延后/并行必须证明首内容消费者和副作用/线程安全，不能仅因父阶段长就建议挪走。 依据：ActivityThread.java:7786-7837。反例：首屏 provider 查询或必须主线程的初始化依赖；restricted backup 分支不装 providers。
- **I04 / RP11**：Ability、session persistentId、RS node 与进程各有生命周期，不能按包名和时间最近物理配对；BufferAvailableCallback 是注册回调且复用可不重发。 依据：window_scene.cpp:43-79, scene_session_manager.cpp:9138-9182, ui_ability_lifecycle_manager.cpp:3635-3650。反例：多窗口同包、session 复用、通知早退、异步投递失败/缺注册映射。
- **I05 / RP12**：windows drawn、fully drawn、提交、呈现和窗口截止分别表达；ReportingFullyDrawn slice 长度不是 TTFD；已可见启动会取消 windows-drawn 测量。 依据：ActivityMetricsLogger.java:716-719,840-854,1321-1364。反例：可见热启动、fully drawn 早到并排队到 windows drawn；窗口未关联目标 layer。
- **I06 / RP12**：当前自动/显式窗口保留 first_frame_endpoint.kind 和 presentation_claim=false 等回退语义，应复用；缺提交/目标呈现保持未知，不以窗口结束或末日志升级成功。 依据：native/unit_scopes.cpp:auto_guest_startup_scopes, native/unit_scopes.cpp:window_startup_candidates, native/unit_presentation.cpp。反例：只有 swapBuffers 或 RS 事务结束；用户窗结束但没有绘制端点。
- **I07 / all**：阶段墙钟不等于 CPU 成本，影响不等于收益；所有新方案仅追加，不替代首根因，不修改冻结统计。 依据：AGENTS.md, docs/architecture-v1/contracts.md。反例：不同线程并行工作双计、必要工作取消、版本身份缺失。

AOSP 四份原文逐个核 Git blob 与 SHA；OH 三份原文已实读且 SHA 匹配既有固定来源清单，commit/blob 的独立解析留到对照阶段。源码可发生不证明本次发生。研究准入、实现、原生验收、生产批准及真实收益分开。未使用真实 Trace、未修改业务源码或冻结基线。

## 第二阶段（滚动追加）

尚未读取作者正文，待逐项复核。

### 第一批可实施限域

RP11.P01 / RP12.P01 合并一次投影修复；RP11.P02 在原生现有启动端点拒绝 skip 行作为重绘证据。均不需等待设备真值才可写工程正反例，accepted 不代表真实原生已经验收。精确理由与其余项将继续追加。

#### RP11.P01 — accepted

真实调用 first_frame_label 对swapBuffers、wait end、not_observed、未来kind均返回首帧送显，已由独立 local-probe 执行证实。

限域：与 RP12.P01 合并一次修投影：已知提交/绘制/相关等待分别标注；未知默认未观测；只有可信呈现合同才能称送显。

owner：A11；消费者：A07, A04, A17；落点：src/perfsage/startup_milestones.py::first_frame_label、src/perfsage/startup_native_report.py::project。

后续：复用现有kind/timestamp_source/presentation_claim，不为修标签强制重建端点。信号成功本身也不证明目标内容可见。

#### RP11.P02 — accepted

OnDraw 原文648-653和678-683明确在skip点位后return；当前draw_re可吞这些形态。独立源码核对及pattern探针支持拒绝其作为本帧真实重绘证据。

限域：在原生既有启动端点中严格区分已核skip/真实绘制形态；保留skip事实与原有回退，禁止skip=>无呈现/正常/失败推论。

owner：A11；消费者：A10, A01, A17；落点：native/unit_scopes.cpp::harmony_first_application_presentation。

后续：应真实执行新C++正反例：skip同完整祖先链不产生draw端点、正常OnDraw不误伤、缺边回退；这是后续实施验收，不以设备缺样阻止修复。

#### RP12.P01 — accepted

与 RP11.P01 为同一个实际投影缺陷。现有端点已包含足够等级字段；不必把新增endpoint_class当修复前置。

限域：主登记键RP12.P01；RP11.P01为别名。投影fail-closed；有跨消费者需求时C++可另加附加等级，但不重算端点/统计。

owner：A11；消费者：A07, A04, A17；落点：src/perfsage/startup_milestones.py::first_frame_label、native/unit_population.cpp::build_startup_calculations。

后续：A00/A11记录展示措辞有意变化；A07只投影，若新增scope_end_basis由生产方定义兼容可选字段。

#### RP09.F01 — revise

启动事实与冷热类型不能混用：进程在请求前已存在只证明 process_reused；activityStart 不能证明 newActivityCreated。ActivityMetricsLogger:334-352 还检查 attachedToProcess 和启动结果。Start proc 以 processName 命名，包名相同不是跨进程实例桥。

反例：同包进程复用但 Activity 已存在；第二次启动误用旧 bind；采集晚起。

owner：A11；消费者：A04, A03, A07；落点：native/unit_scopes.cpp::auto_startup_scopes、native/unit_population.cpp::build_startup_calculations。

下一步/补证：用 AMS 显式 completed-cold/warm/hot 等结果或已验证进程+Activity 代次；process_reused 与 warm 分开；不因 Start proc 缺失判类型。

#### RP09.M01 — revise

AppImage 阶段族的控制分支不等价。class_linker.cc:2344 的 UpdateCodeItemAndNterp 无 app_image 守卫，却被提议并入 art_app_image_update_cpu；不能用标题/前缀提升镜像专属主张。

反例：只有 UpdateCodeItemAndNterp 的 boot image；Verify 缺失的 user 构建。

owner：A11；消费者：A10, A17；落点：native/public_mechanisms.cpp::art_app_image_update、native/analysis_evidence.cpp。

下一步/补证：拆出共享 boot/app 阶段或增加正向 app_image 上下文；精确列真实拼写及 debug/校验守卫；Running 并集、旧 Updating 输出保持。

#### RP09.M02 — revise

正则与原文不一致：Register(Existing)?DexFile? 不匹配 RegisterExistingDexCache；原文4642的 __FUNCTION__ 位于 InitializeDexCache，并非提案写的 RegisterDexFile。描述符形状也不证明 ART 来源。

反例：应用自定义 Lcom/foo/Bar;；DexCache 初始化不是类初始化；错误发射前缀。

owner：A11；消费者：A10, A17；落点：native/unit_supplementary_explanations.cpp、native/aosp_markers.h。

下一步/补证：改成真实 DefineClass/ RegisterExistingDexCache/InitializeDexCache 语义，定义发射来源或已核调用上下文；名称冲突保持候选/未知；原旧规则不可直接删。

#### RP09.F02 — accepted

jit.cc:665-681、1086-1090、1437-1447 证实默认任务池与同步 first-use 分支；public_mechanisms 当前同线程 Running 限制正确。

准入限域：复用既有 jit_compile，同一已授权源内追加有界的其他线程已观测/未归因诊断；不扩大责任范围。

反例：后台 JIT 与启动时间重叠但没有依赖边；泛名 CompileMethod。

owner：A11；消费者：A10, A17；落点：native/public_mechanisms.cpp、native/unit_supplementary_explanations.cpp。

下一步/补证：不要求新规则；若加诊断，必须给 examined/omitted/coverage，不能全源逐帧重复扫描。

#### RP09.F03 — accepted

固定 ZygoteInit:976-989 与 RuntimeInit:376-394 证实子进程 pre-main 切片闭合；ActivityThreadMain 另有边界，不等于后续 Looper 生命周期。

准入限域：仅保存已经物化、同进程同代次的 ZygoteInit/ActivityThreadMain 附加引用，标记窗内外，不加入 scope、原阶段时长和责任。

反例：zygote 自身同名片；pid 复用；把窗外 AppImage 自动归到当前启动。

owner：A11；消费者：A07, A17；落点：native/unit_scopes.cpp::auto_startup_scopes、native/unit_population.cpp::build_startup_calculations。

下一步/补证：复用现有里程碑/附加证据，不为窗外注解新增事实查询或预算；没有进程锚就 unknown。

#### RP09.O01 — needs_evidence

ART 有 app image/profile 相关实现不证明目标应用的官方 profile 安装/生成/命中流程与安全优化位置；当前引用没有把动作桥到准确构建能力和消费者。

反例：首装无 profile、APK 更新失效、后台准备只把代价移到首操作。

owner：A11；消费者：A05, A17；落点：native/unit_optimization_knowledge.cpp::startup_initialization。

下一步/补证：A11/A05补官方安装/构建动作、版本与失效条件及 first consumer；公开合成工程可先做，不以真实设备收益作为所有开发的前置。

#### RP09.R01 — accepted

已有源码与公共机制边界足够拒绝关闭 JIT、用更新名断言IO、缺点位即无工作等过度推断。

准入限域：登记排除错误推论的负向准入约束，复用现有规则；不是新增已确认根因或新的动作。

反例：后台 JIT 同时出现、AppImage 提前失败、采集类别未开。

owner：A11；消费者：A05, A17；落点：native/public_mechanisms.cpp、native/unit_optimization_advisor.cpp。

下一步/补证：不重复实现既有同线程/Running约束；补证只针对尚未覆盖的反例。

#### RP10.F01 — accepted

ActivityThread:7790 以 null instrumentation 调 makeApplication，providers 在7830 onCreate之前；LoadedApk:1415-1511 中缓存可早退，有 instrumentation 时函数本身又可调用onCreate，因此只允许绑定 bind 路径的结论。

准入限域：复用 scope/里程碑能力，追加完整 makeApplication/initializeJavaContextClassLoader 事实和发射者条件；不把通用 makeApplication 一概称不含onCreate。

反例：非null instrumentation 路径含onCreate；缓存早退；应用自定义同名Trace。

owner：A11；消费者：A07, A17；落点：native/unit_scopes.cpp::startup_flow_from_milestones、native/unit_scopes.cpp::auto_startup_scopes。

下一步/补证：新注解与旧 startup_flow/统计分开；如确需重新切阶段，另列有意输出变化，不能以结构优化掩盖。

#### RP10.M02 — revise

采集完整也不能由 bind/activityStart 两个名称推出 cold/warm/hot 一致性。声明 cold+bind 可能仅说明起点选择，原始元数据仍必须保留。

反例：旧 bind 在同Trace；窗口从 bind 后开始；进程预加载但Activity新建。

owner：A11；消费者：A04, A03, A17；落点：native/unit_population.cpp::build_startup_calculations。

下一步/补证：与 RP09.F01/RP12.P04 共用显式启动结果/进程与Activity代次证据；定义冲突双方和未知/不适用边界，禁止覆盖 cohort/startup_type。

#### RP10.F03 — revise

固定 ART 名称缺口属实，但 5ms 是候选最低门槛而非最高值；多个类加载片段可累积超过10%，不能据此说无法准入或移除已支持 vendor/应用显式点位。

反例：秒级启动中500ms已观测class_loading；很多短调用累计过阈值；vendor真实同名发射。

owner：A11；消费者：A10, A17；落点：native/unit_supplementary_explanations.cpp、native/unit_optimization_knowledge.cpp::startup_initialization。

下一步/补证：删除“10%使其无法准入”的普遍断言；与 RP09.M02 统一真实名称和出处，验证Running/墙钟语义变化。

#### RP10.C04 — revise

方向符合既有RS2二级合同，但 first_consumer 如何证明首内容前未使用、变换类型/初始化顺序/错误与生命周期的不变量尚无机器可核结构；把声明字段齐全就 ready 存在越权风险。

反例：安全/provider必须首用；位置哈希正确但模块首帧前被消费；成本转移首操作。

owner：A05；消费者：A11, A01, A17；落点：native/unit_optimization_evidence.cpp、native/unit_source_verification.cpp、proposed native/unit_startup_solution.cpp/.h。

下一步/补证：先限一个可验证动作（如可延后可选模块），给精确效应/消费者/失效/目标代次及拒绝矩阵；复用 SourceBlockVerifier 和现有ready门。公开合成正例可用于开发，不强求真实冷启动样本作前置。

#### RP10.F05 — accepted

LoadedApk 已核路径的资源操作在聚合片内，没有各自独立点位；父片差值不能当资源函数CPU/IO实测。不能扩成所有资源路径均无点位。

准入限域：复用资源事实与既有归因约束，只登记选定路径的观测分辨率；不造资源耗时数值或新规则。

反例：应用自定义资源Trace、vendor扩展、无访问范围的dev/ino。

owner：A11；消费者：A05, A17；落点：native/unit_resource_solution.cpp、native/unit_io_solution.cpp。

下一步/补证：IO身份/访问范围/真实消费者齐全才附专项解释；候选或未知不能写成已排除资源问题。

#### RP10.M06 — accepted

ActivityThread 先发布provider，LoadedApk 的 notifyPackageUse/addPackageDependency 有明确分支；事务存在不证明等待，更不等于整段应用CPU。

准入限域：复用现有 IPC/wait witness 和Running计量；本轮不建启动专用Binder判因规则，也不宣称所有事务同步。

反例：oneway调用；同名无matching事务；server工作双算到appCPU。

owner：A11；消费者：A10, A17；落点：native/public_lifecycle.cpp、native/unit_supplementary_explanations.cpp。

下一步/补证：若以后做同步结论，补 AIDL/oneway、实际事务代次和等待/回复边；本次负向归因约束无需等真实样本。

#### RP11.P03 — revise

Tracker queued/signaled 两个计数器都受fast path影响，已存在待处理fence时插入fast path可使后续Loop所读序号错位；局部唯一+没看到has-signaled不能证明计数器初值/生命周期一致。设备PresentFence_<d>又不等于公开Present Fence。

反例：两个pending中插入已signal；Trace开始前有队列积压；并发TrackFence；重复serial。

owner：A11；消费者：A10, A01, A17；落点：native/unit_scopes.cpp::harmony_first_application_presentation、shared fence producer contract。

下一步/补证：与RP07/RP04对齐实际producer/tracker生命周期和稳定fence/task身份；必须有真实域映射或完整捕获的已证counter状态。捕获缺口不等于没有fast path。

#### RP11.P04 — accepted

已实读 callback proxy、WindowScene、SCB 和 AbilityRecord 通知链：注册/屏幕广播/持久session/Ability信息各域不同，现无足够发射桥能按名字组成实例因果。

准入限域：登记选定固定版本的不可观测边与拒绝清单，复用既有未知；不新增通知根因或把所有OH版本概括为永无身份。

反例：同pid多窗口、sticky session、广播多个pid、点位发射后早退。

owner：A11；消费者：A17, A03；落点：native/unit_scopes.cpp::auto_startup_scopes、src/perfsage/knowledge/research_pool.py。

下一步/补证：A17按机制+缺失边+版本去重；后续获得注册/生命周期/日志身份时单独补桥。

#### RP11.P05 — needs_evidence

现有代码确在同pid多个owned node中选最早wait；缺session/window-role到node生命周期桥，最早不等于本次目标主窗首内容。

反例：子窗/起始窗先呈现；session复用不重发通知。

owner：A11；消费者：A03, A17；落点：native/unit_scopes.cpp::harmony_first_application_presentation。

下一步/补证：A11会同RP32/A03提供显式目标window/session授权范围和可验证映射；可先做公开合成多节点拒绝，不要求访问私密设备。

#### RP12.E01 — accepted

实际源码已有fallback优先级、FrameTimeline验证、未完成里程碑和混合端点聚合保护；独立复核只证实代码结构，未把作者read_not_run测试当已通过。

准入限域：已有能力复用，无需重写启动引擎；标签误称问题单列P01，不能把整条显示语义称已正确。

反例：FrameTimeline呈现不等于目标可见；缺端点非正常。

owner：A11；消费者：A17, A04；落点：native/unit_scopes.cpp::aosp_first_frame_endpoint、native/unit_presentation.cpp::FramePresentationIndex::validate、src/perfsage/startup_milestones.py。

下一步/补证：后续工程验收复用原测试且执行新候选；此次不加载旧DLL冒充native通过。

#### RP12.P02 — accepted

plan_scopes 已复用每source FramePresentationIndex 并给scope附逐frame验证；build_startup_calculations未提取其首个已验证SurfaceFrame显示端点。

准入限域：仅追加独立 first_present_endpoint，消费既有presented=true事实与scope所属frame/layer实例；保留原first_frame_endpoint和全部范围/测量。

反例：起始窗/其他Surface；复用token；ready/present非法；无FrameTimeline。

owner：A11；消费者：A10, A07, A04, A17；落点：native/unit_scopes.cpp::plan_scopes presentation loop、native/unit_population.cpp::build_startup_calculations、src/perfsage/startup_native_report.py::project。

下一步/补证：明确观察端点可晚于旧scope结束但不得因此扩大责任/查询；Dropped/歧义/缺事实保持unknown；不得标目标首内容可见。

#### RP12.P03 — accepted

complete_ns没有自动生产者，现有门不会伪造完成数值；新增显式未知状态可防止后续拿window end代替业务完成。

准入限域：可追加 completion_status=not_observed 与独立 scope_end_basis；external_window_end只作为观察边界，不成为完成已观测状态。目标内容可见另保留unknown。

反例：只给窗口结束；仅fully drawn；complete_ns存在但证据not_observed。

owner：A11；消费者：A07, A04, A17；落点：native/unit_scopes.cpp observation assembly、native/unit_population.cpp::build_startup_calculations、src/perfsage/startup_native_report.py::project。

下一步/补证：无新生产者不出observed完成；现有null/数值字段与统计不动；新旧状态按单独字段投影，禁止混用。

#### RP12.P04 — accepted

ActivityMetricsLogger:219-260有seq+outcome，1683-1701是transition trace而非精确windowsDrawn；1321-1364可能延后处理fully-drawn，trace起点是处理时间。引文范围三处错位，不影响读取正确原文后的有限准入。

准入限域：仅先保存AMS原始seq/outcome、包名、类别和reportFullyDrawn处理锚；windows_drawn_proxy保持unknown，除非有明确notifyWindowsDrawn依据。不是app最初声明时间或物理呈现。

反例：transition完成≠windows drawn；早到fully drawn被延后；跨包合并；已可见cancel；缺类别。

owner：A11；消费者：A03, A04, A07, A17；落点：native/unit_scopes.cpp::auto_startup_scopes、native/fact_store.cpp async/instant metadata、src/perfsage/startup_native_report.py::project。

下一步/补证：与RP09.F01共用一次源级索引，记录cancel/failed/same-process/relaunch；seq生命周期和同包并发歧义必须拒绝；不用realtime cookie当永久身份。

#### RP12.P05 — needs_evidence

公开graphic tracker名为Present Fence，消费名为PresentFence_<display>，后者的device显示域/序号/wait结果桥尚不成立；wait结束本身不证明物理signal或目标可见。

反例：timeout、batch drop、device命名差异、计数器域错配。

owner：A11；消费者：A10, A17；落点：native/unit_scopes.cpp::harmony_first_application_presentation。

下一步/补证：A11/A10补确切发射者、显示/对象代次及成功/超时语义；公开源码已足够支持负向约束，无需为此编造新规则。

### 原文与当前消费者核对

35份去重固定原文均取得正文，并核算 Git blob 与 SHA256；首次本地读取5份失败后仅做一次定向固定 commit raw URL补取，五份均成功。多数本地 commit:path 的6秒复核超时仍保留原始状态，未伪称全部完成本地树解析；阶段一四份AOSP读取已独立成功，OH对应已有独立来源清单SHA也已核对。完整来源：`outputs/sprint-20261018-rg3/auto-review/source-verification-final.json`。

- `99b01a65cc4c104933788b3143285ab6bae65827` / `services/core/java/com/android/server/am/ProcessList.java`；blob `ad47e67b93327b2ee04a190a2ad09da199eb8f7a`；SHA256 `2faefc787442d6f54c801cf21609d9319d932b39aae8156c0e5c34577b70f62e`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/android/app/servertransaction/LaunchActivityItem.java`；blob `f2e7a4fcd50bce468ae6ea46a254bec842926098`；SHA256 `378c94a9bf36c8611a8f11ebef98350d9ebc3289cb209a1ca0ea65fd2cb417d1`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/android/app/servertransaction/ResumeActivityItem.java`；blob `a28791f6684e0bd1daea3315397af0f7164468fc`；SHA256 `965e06a04fa6779d76e38067117e5e6ae2f5728f2811d86913b9bb32bd870bfa`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/android/app/ActivityThread.java`；blob `4987624be71997c03c4061b9e1eaff1998559c7f`；SHA256 `a096f6bd38a1e632a3226bee4673cd7c0f13384ad04e4e66ed49d402d17603f5`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/com/android/internal/os/ZygoteInit.java`；blob `38dc198fa9f8e78bfb22ca3a5196b2d874408ac1`；SHA256 `d1b0d7bbd54f83ca2da8647c512a793e640f3a5f98cf44df30e16dcba591e49f`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/com/android/internal/os/RuntimeInit.java`；blob `f6de3459a1f585b2618f26933ff06ed3b964913c`；SHA256 `b59b91706f2d809ec3aa37bc081d67ea064140bbede78fec569d83026647764a`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `cmds/app_process/app_main.cpp`；blob `4e41f2c1ac35aeb7fca364daf496d4f675011a2d`；SHA256 `50e38aed3d9debefc075c5644306eeea17c335a0b1d37c4166a3685772a2d1d3`。
- `ed6c006bd06ae060bd9698fd2cb25c4865512ec3` / `compiler/jit/jit_compiler.cc`；blob `4ae3cd1f88b605012d49fabc87e1e17bbe1b4663`；SHA256 `03880f79625df1cc3c713375497f27c1d17a51725e1b333822e15d97c37a2a47`。
- `ed6c006bd06ae060bd9698fd2cb25c4865512ec3` / `runtime/jit/jit.cc`；blob `a399cafcf4684e980c1ae48560ed4c3c3ccb5789`；SHA256 `612ef8149e1a030e16bf4a2b95a95ecf31cba3b58f3b933bdc554bd6af33a4c6`。
- `ed6c006bd06ae060bd9698fd2cb25c4865512ec3` / `runtime/class_linker.cc`；blob `b14eaae51b6df81d003f62157dcf868005e261a7`；SHA256 `17b7b002b230136f5f40d49cfad0316b9dbcda52dc5a5f2a5ad9629680289b88`。
- `ed6c006bd06ae060bd9698fd2cb25c4865512ec3` / `libartbase/base/systrace.h`；blob `c42fe86737c917b4734023c67152dd9cd7eb6e3b`；SHA256 `f78fa10ee483ca16be120c33e63d0e6f59d373a2baf4f1cfc911e3bbf42d5263`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/android/os/Trace.java`；blob `bf4c4d16fe19adee7675e87ade6116c55eeae436`；SHA256 `f042085c63c05a905a67cf52162dddd73eb28265b30a70f43d022b48265cc53a`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/android/app/LoadedApk.java`；blob `d0949ad86e04d913c9d446110e3ea8c92f051c15`；SHA256 `eaee4a6d91ebe9e6d2e609d6a41f6f9a2b89daedd37397a818d4e0e2440de9a6`。
- `0f54bbf905b0cb7323577d281f015d65e0a91487` / `interfaces/native/innerkits/src/hitrace_meter.cpp`；blob `00bd11bb3d2835820cf709daa035bfa72047a6a7`；SHA256 `40f04095a9a5ea5791e9a71e2d6758ecab4f495e885eded6dfaee8e032cecac0`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service/core/pipeline/main_thread/rs_uni_render_visitor.cpp`；blob `54c715fe15e6b1406cf045c2334cbe6c62856d43`；SHA256 `ba13a5c1e4ff393a976295f568598d10e6ffa9c5af8bbb39b501604542e21c5e`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service_base/src/pipeline/rs_surface_render_node.cpp`；blob `93c844e33871285c3b2a0abd9bff69da1877022c`；SHA256 `c36f75a1a255e11ab4a500ccc816e651ba16e555ddd510acab7f13d034a8d7dd`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service/core/drawable/rs_surface_render_node_drawable.cpp`；blob `b3caf4e461e37039a56cdf5a2c89a28a55dd9105`；SHA256 `0a6b3166d63cc12343fccaf16820e43cb53566b706573e3c690aafc4f86d2cde`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service_base/src/ipc_callbacks/buffer_available_callback_proxy.cpp`；blob `05ca180a626f32d8a39fa66c1743f176ebfaf645`；SHA256 `11b5b3831f4fe5398c9112c4c99be7a053e80791af1d701ed453f797b5c0b6ac`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service_base/src/gfx/first_frame_notifier/rs_first_frame_notifier.cpp`；blob `869f5a0ceb9fca0843a94dc4ccdc5e914babaa32`；SHA256 `71370da2db1e293ddc16d477018f8e8eeca5c5b5a751a08e7b5007f7760f4d76`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service_base/include/common/rs_common_def.h`；blob `97b641719832a2b46085f2634899ccb66b8201c6`；SHA256 `6776d436c24801e6b84c33426b75ca8ecc4b8e7eab6b481688be17700ab2ba4f`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/composer/hdi_backend/src/hdi_backend.cpp`；blob `b183c00f91746bb73f87183ec08c0bd28c61bda6`；SHA256 `9cd720263461d2844f7b6539a7bbd617588bcd2fa6326da2b5e7250c4cde9371`。
- `173b05e1bd01657f1743e97bf24427a3855e7e15` / `sync_fence/src/sync_fence_tracker.cpp`；blob `1fefcdf21fca2caceff0006f22b20bbf59a24b08`；SHA256 `7ae8bbc696728db5227bae048ff52f0df1b1b182bebfdcee52dfef163a55c19e`。
- `36e564869291f147d2675c1098dae483eca47ba5` / `frameworks/core/components_ng/pattern/window_scene/scene/window_scene.cpp`；blob `eceae1b51d68f19eda3753b130429806ff0beca7`；SHA256 `ac334d305e69ce42a706c56773ed2b3d7f5b1df60f54c945d34ae3f7b998b8c1`。
- `cd6063a90b273f4364a97ade0e306596e7d2042b` / `frameworks/native/appkit/app/main_thread.cpp`；blob `8be19d6b03461eade677cd446859c364141b2472`；SHA256 `752b406800ca5dea0d38951479379b9019785f9885b9bc0f535fa7ec55144f87`。
- `cd6063a90b273f4364a97ade0e306596e7d2042b` / `services/abilitymgr/src/scene_board/ui_ability_lifecycle_manager.cpp`；blob `09df17c22fbe995cd9084eb472cf27e4488a9ded`；SHA256 `a622f1ed89bd4bbece4cd210adb633cbc9b859b32f3a13d76531cba114f9c51e`。
- `cd6063a90b273f4364a97ade0e306596e7d2042b` / `services/abilitymgr/src/ability_first_frame_state_observer_manager.cpp`；blob `6cca42aa3fff2525bf433a8672873fece1b171c7`；SHA256 `ab6fb8fad05cf8bc964dfa280fda2d9a3730d94c05c8f7e29e76df8acaa3e9f8`。
- `3d609461bd21e7f3ca13128dc8ffc7e91e02699a` / `window_scene/session_manager/src/scene_session_manager.cpp`；blob `3ed8adaf5c8df781babc5b73438d2f3f1682fb9a`；SHA256 `566f357b99def661c5bed40daf8774ca0a0d563b45a0fb4ccfffce3bc73240e5`。
- `3d609461bd21e7f3ca13128dc8ffc7e91e02699a` / `window_scene/session/host/src/session.cpp`；blob `23fdd529fba68352efa1504bfbbbd45e1d3e1fc4`；SHA256 `8c7e7599fdac938ac3bfa563865deb9b3e632e6561d9e06c8c94e6c05f6e9e35`。
- `3d609461bd21e7f3ca13128dc8ffc7e91e02699a` / `wm/src/window_scene_session_impl.cpp`；blob `376c4603110bee0136ba6c7487ecbaae83fff4db`；SHA256 `608e5a1c01fb6a88322a1a3809837de50caee8e78f3d5316fa9e0b535dcd0bad`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `core/java/android/view/Choreographer.java`；blob `3a2ec91b3b2074319673d10fc34047c893f4757d`；SHA256 `cce0388dee10e9c2ddb24ff50fc4c2c211d1f7d74d3085dcd4ca38518cbd6545`。
- `99b01a65cc4c104933788b3143285ab6bae65827` / `services/core/java/com/android/server/wm/ActivityMetricsLogger.java`；blob `e2b47b92f232c3dcc5eed3586610918db31b14fc`；SHA256 `d93278486970ae56f065132f8845facd87e4f5ca499c3c643d0f5809c54f3294`。
- `2827a4a16b0340ecd07c2d5a6c89991799b362bb` / `services/surfaceflinger/FrameTimeline/FrameTimeline.cpp`；blob `51d4078987328907d10aba8c63cf08f5c09ada1b`；SHA256 `8878dbf1e95b9023a56026a3f319c0b763bd1ef878c4fe511a45bc084147be2a`。
- `2827a4a16b0340ecd07c2d5a6c89991799b362bb` / `libs/gui/BLASTBufferQueue.cpp`；blob `5b0f21de917d38ca2429ec132080e4ecd15a6542`；SHA256 `47fa264627943dfba111b5e50b074adcfcb64a4257045b772e9f874617ea009b`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service/core/pipeline/render_thread/rs_draw_frame.cpp`；blob `e09bf58a7847041265a2607771ea820e90198d9d`；SHA256 `1a23cb745b1bd93b3a86c2e817c6fd7033793b9010b4108409de7dd14ef55073`。
- `0fa4396a14a9717472a45ca45f184338760f720a` / `rosen/modules/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp`；blob `8041e3a5d23e656e15c1d7d96cf6ee04428b62e1`；SHA256 `ea1d6899a0e0daa3f206000ec0dc18dc55aa3f82f523b8f93f1658363a045a85`。

生产引用31条（topic/path/作者摘要）：28条相同；另3条都指向 `native/unit_population.cpp`，作者摘要 `cbef83f…`，当前 `82169bb…`。已重读当前启动投影的原端点和complete准入分支，不覆盖在途改动，不声称整个文件未变。引用收据 `production-refs.json`。

精确引文复核 55 项；2项提供的范围没有包含全文中实际存在的摘录，属于引用定位问题：

- `RP12.P04` / `S02` / `services/core/java/com/android/server/wm/ActivityMetricsLogger.java`，原范围 `[[716, 719], [840, 855], [1072, 1079], [1321, 1367]]`；全文存在=True。AMS准确相关区间按本审查219–260、1321–1364、1683–1701核对；不改作者文件。
- `RP12.P04` / `S03` / `services/core/java/com/android/server/wm/ActivityMetricsLogger.java`，原范围 `[[216, 226], [229, 260], [1683, 1701]]`；全文存在=True。AMS准确相关区间按本审查219–260、1321–1364、1683–1701核对；不改作者文件。

### 登记、去重和未决接口

- 24项唯一裁决：14 accepted、7 revise、0 rejected、3 needs_evidence。accepted严格限定上述子集，既有能力可复用；不代表整个提案、实现、原生验证、上线批准或业务收益。
- A17按同机制/缺条件/版本/事实能力去重登记；RP11.P01作为RP12.P01别名，只实现一次标签修复；RP09.M02/RP10.F03合并真实类加载发射者修订；RP09.F01/RP10.M02复用RP12.P04的源级AMS证据，不另造一套冷热规则。
- RG3-U01：A11生产，A07/A04消费，A00对齐可选端点注解与展示措辞。先复用已有kind/claim，不设新增endpoint_class为修复前置。
- RG3-U02：A05负责单一初始化动作的消费者/副作用/错误/失效合同，A11核初始化事实，A01合公共声明，A00对齐。尚不允许“字段齐全就ready”。
- RG3-U03：A11/A10负责真实Fence域及session/window→node实例桥，A03参与身份；缺桥保持未知，不能以缺设备阻塞已公开证实的标签和skip修复。

### 实际检查和边界

实际执行当前Python标签函数7种输入：swapBuffers、buffer submission、wait end、not_observed、未知kind均返回“首帧送显”，构成真实投影缺陷。读C++正则在Python中对3种合成形态作静态交叉核对：真实OnDraw与两种skip都匹配；这不是原生运行验收。探针收据 `outputs/sprint-20261018-rg3/auto-review/local-probe.json`。首次辅助脚本按GBK读C++失败，改UTF-8重跑，未改产品文件或断言。

未构建/加载任何DLL，未执行产品端到端或真实Trace，不把作者read_not_run测试当通过，不批准发布。原生修复的实际编译/调用、正反例、影响及成本由owner实施并交独立验证。未编辑作者、业务源码、共享台账/契约/知识或冻结基线。第一阶段原文未重写。
