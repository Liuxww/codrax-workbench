# P5/P6 外部知识直接迭代记录

外部由当前 Codex 对话直接核对公开固定源码、修改现有 C++ 并集中验证；内部受限
环境的模型研究脚本和 Agent 交接不属于此流程。每轮记录实际审查范围，不以镜像
数量、文件扫描数或提案数量替代已实现能力。开发测试不等于独立评测或生产批准。

## 2026-10-17：Buffer实际代次与二级归还 BR1

固定OH Acquire、Release、Reuse、NativeWindow和SyncFence实际源码，确认可传递未就绪
release Fence归还；SyncFence::Wait没有所需独立点位，不发明信号事件。原生增加真实
队列／Buffer代次及已有依赖范围内的释放前调用，联合实际源码hash和审查方担保的
最后CPU使用、Fence覆盖、独立工作与错误合同，给出原样传递同一Fence的具体重排方案。
不增加模板、根因ID或Python分析，原根因和等待统计不变，资料不足仍一级。
62模块／12组smoke、254项ABI与报告、20项架构和6组JS检查通过；18场景同源及上一版
严格对照、2份真实窗口对照通过。真实数据未晋升，尚无实机收益证明；局部单元成本
上升如实记录。收据、信任边界及AOSP等剩余缺口见[BR1记录](native-buffer-release-solution.md)。

## 2026-10-17：已有候选推进为二级方案 OA2

不增加20种配方库存，针对缺少启用入口和正确性条件继续研究。固定AOSP Properties
源码确认GPU强制等待不是公开setprop／overrideProperty入口，纠正旧改法的模糊配置说法；
SKP捕获则有实际属性读取，且回调分支必须排除。新增窄C++外部事实核验：来源hash、
责任线程／生命周期、构建映射、运行输出义务、进程快照和启用源码hash／精确表达式。
证据完整时已有捕获／GPU同步方案输出实际行、前后变换、生效／恢复与验证，条件未知
仍一级；不从上游点位直接猜设备修改位置。映射与运行合同由采集方担保，原生只验证
内容与观测一致性，不冒充独立设备认证。没有执行设备命令或改变原根因／统计。
本轮61模块／12组原生smoke、232项实际ABI与报告、20项架构和6组JS检查通过；
13场景同源对照及2份真实窗口对照通过。首轮失败及修复、局部新增开销和仍缺实机
正向真值等限制见[实施记录](native-optimization-advice.md)，不沿用OA1验收数字。

## 2026-10-17：卓易通／AOSP优化候选 OA1

用户将研究限定为原因解释／解决方案两级，二级为目的、一级为资料不足退化。
复读已固定RecyclerView、ViewRootImpl、SkiaPipeline、EglManager和OH释放源码，定向
补官方图片、线程／锁、SQLite、启动／编译及连接复用资料，收敛20种具体改法。
共用C++只消费已准入诊断和已有事实，检查模式特定见证，不增加递归／预算；普通帧、
Fence、启动和归并共享，原原因与统计不变。Python／JS只持久化和排版原生候选。
业务必要性、排除与实际位置未知保持一级，未实现最终二级自动晋升，不承诺收益。
集中构建12组smoke、197项实际ABI／报告验证、7场景同源严格对照与2份真实窗口对照通过；
原根因／预算／统计不变。具体收据、局部开销及未接入最终二级业务证据的剩余项见
[实施记录](native-optimization-advice.md)，不视为86项完成或真实优化收益已验证。

## 2026-10-17：六层优化范式与现有结论映射（仅设计）

盘点当前C++核心状态、网络、supplementary、public阶段、Running家族、绘制／Buffer、
别名／动态包装及提交／未知出口。形成 [14类／86个模式](architecture-v1/optimization-patterns.md)
与 [逐项对应](architecture-v1/optimization-conclusion-mapping.md)，逐项补适用证据、排除、
代码变换和验证，统一单帧到跨版本的身份／分母／去重／收益口径。
仅修改文档并进行覆盖／链接核验；未构建或运行分析测试，未实现新建议、改代码／配置或部署。
不增加根因ID，不替换原第一根因，现有未知／阶段／提交不被强制包装为可实施方案。
本轮无运行时类和ABI变化，因此不改UML类型模型；设计不视为86项能力已实现。

## 2026-10-17：卓易通／AOSP Buffer 背压责任链

继续复读固定 BufferQueueProducer／Consumer、Surface、OH Request／Release 及硬件提交源码。
明确没有独立发射的函数名、不含队列身份的 slot、释放与呈现边界；共用 C++ 复用既有预算图，
补原始唤醒核验、同队列释放、子调查引用和实测等待并集。公共 bufferqueue_wait ID 不按平台拆分，
原首条和统计保持；建议指向消费持有周期、释放后移工作及归还路径，缺证据不承诺收益。
修改后集中构建／真实 ABI 验收和剩余 GPU／资源代次边界见 [实施记录](native-buffer-backpressure.md)。

## 2026-10-17：卓易通 Buffer 消费关联续补

由 donghu_tieba_frame 的 76795 暴露的单链依赖继续审查固定 OH 源码：
BufferQueue 的成功取出序号、DoFlush 与 Release 通知、硬件线程 CommitLayers／ReleaseLayers。
已在共用 ContentPathIndex 补入两类提交／消费见证、精确 Fence 嵌套的硬件上下文，
修复 Binder 多中转截断并保存原生断点诊断；保留缺失未知与原始根因统计。
尚未完成资源释放与特定阻塞等待的因果准入、旧式 Present Fence 数字身份及逐 Buffer 可见呈现。
集中构建、行为对照与样例结果见 [关联审查](native-guest-rs-link-audit.md)。
没有内部模型研究流程，没有将两份真实样例推广成所有设备已覆盖。

## 2026-10-17：AOSP 16 P1 资源、图形同步与合成观测

继续核对 P0 已固定的 AOSP／AndroidX 正文，并从官方 Gitiles 取得固定 ShaderCache 与
Perfetto 表定义，记录 SHA256／Git blob；先核真实发射、同步／异步、等待和成功分支。
补具体本地工作与优化方向，不把 flush 当 GPU 执行、cache store 当编译、async 输入当栈。
FrameTimeline 的 client／GPU／Bufferless 元数据只作有界观测，不均摊应用成本。
实现位于同一 C++ 补充链，保留原首条与统计；剩余 flow／GPU job／物理显示和目标可见性
明确单列，未宣称 P1 全量完成。详见 [本轮记录](architecture-v1/aosp16-p1-mechanisms.md)。
完成全部修改后集中构建、三入口回归和旧 DLL 对照，不恢复正在退役的 Python 决策代码。
验收已完成：73 份来源身份、17 条精确发射断言，C++ 构建与 10 组原生烟测、170 项回归通过。
首次集中回归发现旧解码后缀把已排除的等待墙钟重新计入；修复为 typed 点位独占 CPU 计量，
保留失败日志并增加门槛负例。P0 对照的原始首条完整对象、指标、统计账本和状态一致。
没有更新冻结基线，未宣称真实设备未知率或批量性能已经改善；剩余 P1 仍单列。

## 2026-10-17：AOSP 16 P0 共用原生链落地

按上一轮固定公开源码的优先级实现，无内部研究脚本或 Agent 交接：真实 RV／inflate 标签、
Compose 动画误分类、同帧独立 traversal、帧前工作与唯一 RT 尾部调查，普通帧／Fence／启动
共用生产器和准入。根因 ID 复用，原始首条字段、优先级及统计口径保持，新增证据和结论追加。
修复集中验收发现的缺失 function_detail 读取异常、原始 Fence／启动无 metric_kind 的漏接入、
正常 traversal 跨帧误累计。没有恢复其他 Agent 正在删除的旧 Python 决策代码。

C++ 构建、10 组原生烟测、111 项原生 ABI／报告／架构回归通过；同一合成输入新旧 DLL
的检测指标、分组、调度及原首条字段／既有证据相等，只追加两项 thread_evidence。
详见 [专项实施验收](architecture-v1/aosp16-drawing-source-study.md#9-p0-实施与集中验收)。
未用合成样例宣称真实未知率下降，未更新冻结基线；P1/P2 和设备呈现证据仍按原缺口保留。

## 2026-10-17：AOSP 16 完整绘制链与现有归因差距

按用户最高优先级请求，范围覆盖输入／帧前、View／Compose／列表、HWUI／资源／GPU、
BufferQueue／BLAST／SF／HWC／呈现及独立更新，不以 draw-VRI 或用户列出的点位为边界。
固定 Android 16 r1 base／native，取得并校验 67 份源码材料；另固定 support 提交核对四份组件源码，
不把 AndroidX 与系统版本混同。材料数仅为来源收据，不代表全文件或全链验收。
结果见 [专项审查](architecture-v1/aosp16-drawing-source-study.md)：确认 measure／layout／traversal、
新 RV holder 标签的匹配缺口及 Compose 动画被宽前缀误当重组；同时确认 draw-VRI 的通用
阶段识别和 frameTimelineInfo 已局部存在，避免重复造轮子或误报完全缺失。
记录 UI 提前解除等待后的 RT 尾部、同 VSync 多窗口、跳绘制、追踪库双后端与非主线程输出边界。
补核输入派发 channel／event ID 与队列计数、NDK callback、StaticLayout、资源文件标签与 native
ImageDecoder 的真实点位及作用域，分清计数、资源标签、实际 IO 文件和部分函数区间。
本轮只修改研究文档，未改生产代码、根因 ID／顺序、ABI、冻结基线；不宣称用户未知帧已复现或修复。
集中校验：71 份内容身份／UTF-8、16 条精确源码行和当前 C++ regex 的 12 条探针行为通过；
探针确认六个对应规则未识别标签及 Compose 动画误分类，也纠正了最初对 Compose 漏匹配的假设。
未构建生产内核，未运行真实 AOSP16、全链行为或性能回归，未宣称未知率已经改善。

## 2026-10-17：ArkUI／RS 点位负载与责任主体续查

继续研究，未改生产实现。新增固定源码 11 份，连同主链 51 份共 62 份 Git blob／SHA256
与引用校验，另检查 31 个点位／字段的精确源码行。细节合入
[研究文档第 9 节](architecture-v1/arkui-rs-source-study.md#9-点位细节如何表征业务负载与责任主体)。
核对宏词法作用域：函数中段、if 内参数点与尾计数不能冒充完整工作区间。
明确文本 size／id 在不同点位的不同变量、列表索引与预构建上下文、动画数量／PID 汇总的不完整性。
追通 ImagePattern→ImageDfxConfig→Provider 与 Rosen GetNodeId 的特定 FrameNode／RS node 显式桥；
该发现补充上一轮通用映射缺口，默认 ID／截断 src／共享任务仍保留未知。
确认 StartDecoding 不保证实际解码、waitForCache 分支没有真实阻塞、图片请求可去重共享。
负载分工作量、排他 CPU、可比单价与关键路径影响，责任分对象、触发、执行、阻塞与共享服务；
未根据名称或比例强分未知成本。来源和文档校验通过；未构建、未跑分析回归、未做设备覆盖验收。

## 2026-10-17：ArkUI 与 RS 内部机制专项研究

按用户要求先研究，不扩充生产规则。固定 ArkUI 36e5648、graphic 0fa4396，
取得并核对 51 个相关文件的 Git blob／SHA256，具体审查入口和未审分支在
[源码机制记录](architecture-v1/arkui-rs-source-study.md) 中逐项列明。
区分状态元素、布局／渲染队列根、实际节点访问、RS 主窗口／UiFirst 子任务计数；
核对 FrameNode→RS node 仅客户端保存的映射、标准 node 创建 PID、事务／Prepare／Sync／Draw／
缓存／直接合成／硬件提交分支，定义排他 CPU、等待、共享成本及关键路径影响的不同口径。
记录现有点位分类、空格解析及共用节点索引的优先缺口，不将静态风险当已复现故障。
只做来源、引用和文档校验，未改原生实现，未构建或跑分析回归；没有新增生产能力或设备验收声明。

## 2026-10-17：图层节点与 FrameTimeline 呈现验证

核对 OH payload Process／PrintType 与 Acquire／OnDraw，AOSP FrameTimeline 发射端点，
以及 Perfetto 官方表和包解析。直接 Buffer 接到成功 Acquire 的具体 node，并保留同 RS 周期的
节点工作；普通 OH 命令未发 node payload 身份，明确未决及最小补点要求，不按 PID／时间猜图层。
原生 SQLite 入口增加标准 Perfetto 导出适配，FrameTimeline 紧凑持久化，
新 FramePresentationIndex 实际接 ScopePlanner；C++ 验证 token／进程／图层／端点，
报告投影图层呈现证据。应用 ready、显示 Actual end、Expected 工作截止分别保存。
共享根因和原统计不变；上游呈现分类不直接生成机制根因，不排除操作卡顿。

原始 Perfetto protobuf、普通命令缺失身份、操作目标可见性仍未完成；
可选表损坏保留诊断而不使核心分析失效，取消／预算不被吞掉。
全部修改后集中验证，结果记入 [实施说明](native-layer-presentation.md)，不修改私人配置或部署服务。

集中验证完成：稳定源码构建和 10 组原生 smoke 通过，254 项契约／行为／报告／打包测试通过
（97.64 s，退出 0）。donghu 两条真实生产路径新增具体 RS node，生产身份及原根因决策字段一致。
FrameTimeline 目前仅有标准表契约样本验证，无真实 AOSP 设备数据；原始 protobuf、普通 OH
事务缺失的 node 身份及操作目标可见性仍明确未完成。日志／收据在 outputs/layer-presentation-20261017/。

## 2026-10-17：共同事务选择、多事务与 Fence 名称续补

优先核对 rs_main_thread.cpp 的选择／cache／skip／有效集合和同步处理；
skip 对应当前事务可能进入有效集合，不将其称为已丢弃，也不等同普通顺序消费完成。
增加共享 RsTransactionSelection，Fence、普通 OH 帧、原生补充及兼容导出共用；
保留 full uint64 与所有同帧提交、代次、半开范围、歧义及取消。原根因与统计不另维护一套。
继续补 HiTrace 帧／Fence 识别、越界数字降未知及完整包名过滤；无 OH 帧时跳过无效全源事务扫描。
实现和剩余设备证据见 [续补文档](native-rs-transaction-selection.md)，集中验证结果随后记录。

集中验证已完成：当前源码构建、10 组原生 smoke 与 226 项测试通过（50.24 s，退出 0）。
覆盖普通帧／Fence／原生补充与报告以及所有新身份边界。donghu 实际 UI 和独立 SurfaceView
的 producer／queue／seq 均保持正确，仍不声称物理呈现；每版各 3 次中位耗时分别为
UI 2.055→1.546 s、SurfaceView 1.510→1.234 s，小样本不用于外推批量收益。
收据、日志、源码摘要位于 outputs/rs-selection-20261017/。初次头文件独立引用错误已修复，
最终完整构建成功；源码材料匹配既有固定提取摘要，额外 Git 复查超时如实记入收据。
没有切换服务库、更新冻结输出或宣称剩余呈现／OH 图层桥能力已完成。

## 2026-10-17：继续落地 OH NativeWindow 与 AOSP EGL 入口

核对固定 graphic_surface 的 NativeWindowFlushBuffer／ProducerSurface::FlushBuffer、
AOSP eglApi.cpp 与 GLSurfaceView.java。在线固定链接部分未取得，使用现有固定公开 Git blob
核对实际发射和前后顺序；没有依据二手搜索摘要推断商业桥。
[本轮提案](native-content-entry-proposals.md) 列出已实现及仍欠缺部分。

现有 ContentPathIndex 接入 OH NativeWindow 同步 IPC 提交反查，Fence 对 harmony／openharmony
启用同一关联器；AOSP／guest radar 增加有实际嵌套 queueBuffer 的非主线程 EGL 路径。
共用 hitrace_name 保留原始事实，并防 custom 字段伪造函数身份；没有另建平台根因规则。
NativeWindow 只有调用不证明提交成功，前方 onDrawFrame 不凭时间相邻接入 EGL，
实际消费也不声称已呈现。没有覆盖原始雷达首条根因或统计。

测试集中运行后在提案补充实际结果；OH NativeWindow 真机路径仍待设备样本验收，
目标可见性、逐内容硬件呈现、OH 命令事务全链等尚未完成，不以本次局部接入宣称全部实现。

集中验证已完成：当前源码构建及 10 组原生 smoke 通过，生产 ABI／窗口／报告相关
89 项测试通过（20.19 s，退出 0；系统旧 pytest 临时目录退出清理有权限警告，日志保留）。
donghu 两个实际窗口均保持原生产者与 queue／seq，未声称已呈现；每版各 3 次耗时样本
与源码摘要在 outputs/content-entry-followup-20261017/，小样本不用于外推大批量性能。
具体数值和未覆盖边界见提案。未切换运行中的服务库。

## 2026-10-17：接入原生双生产者关联，呈现分类保留未决

新增 native/unit_content_paths.h/.cpp，借用 Store 构建紧凑服务区间、queue／seq／cycle 索引。
同步 Binder 反向匹配请求／回复 service 栈，缺回复或桥接不猜配；Fence 按批次内 Fence key、
CommitLayers 周期及消费实例反查生产者，UI 用确切 DrawFrames 身份回到 doFrame，
独立 SurfaceView 无 doFrame 也可进入现有公共根因调查。候选限定上下文和应用，保持半开区间及取消。
雷达共用关联器，新增 target_content_presented 候选身份，展示实际线程与 SurfaceView／BLAST 提交路径。
不能从提交证明操作目标及时可见，当前状态为 independent_submission_observed／unresolved，
**正向非视觉卡顿分类仍未完成**。没有另建 Python 决策或以候选覆写原始根因、检测和统计。
UI 无提交且存在独立内容时收窄应用整体未送显的断言，不用独立视频抵消已知长帧根因。

同步契约、迁移、UML 编辑源；新建 native_content_paths smoke 和生产 ABI 测试。
验证结果集中运行后补录，不以代码存在或编译通过宣称全功能完成。

用户随后确认收紧应用未送显的准入：共用 TargetSupplyEvidence 门禁，缺目标、更新需求、全生产者覆盖
或截止机会时，保留 UI 候选观测，不再外推整个应用；已提交转下游，末帧未确证呈现时不称前序帧未送显。
新路径的 native_window_conclusion 直接投影，修复报告兼容层空 swap 再次推断的问题。
此为明确授权的业务变化，调整对应非冻结行为断言；不更新冻结输出。

集中验证结果：

- Clang、C++17、原优化／告警参数构建通过；10 组原生 smoke 全部通过，含多目标关联保留、
  错误序号／周期、缺 Binder 回复、同进程普通窗口不误判、供给四项准入、半开边界与取消。
- 7 个相关 Python 测试文件共 **85 passed（28.84 s）**；生产 ABI、雷达原根因／计数保留、
  新字段到报告、窗口供给纠错、历史／失败报告覆盖。记录位于
  `outputs/content-paths-20261017/pytest-validated.log` 和同目录 JUnit XML。
- 只读 donghu.ftrace 两个窗口：UI 路径反查到 RenderThread 17597，queue 8005819041440／seq 526713654；
  独立路径反查到 19050，queue 8005819041453／seq 526713679。均经 Binder service、消费周期及提交批次关联，
  不宣称逐 Buffer 已及时可见；结果位于同目录 `real-trace-results.json`。
- 期间其他会话仍修改原生文件，活目录构建被源码代次校验正确拒绝；改用可核验冻结副本。
  最终 `validation-scope.json` 核对所有当前原生文件与验证副本一致，没有覆盖其他会话修改。
  一次构建在 smoke 已通过后遇到 Windows 临时 exe 清理拒绝；隔离验证脚本仅对其自有目录重试清理，
  后续完整构建退出成功，未修改生产构建器或跳过任何编译／测试／发布校验。
  最终验证库为 `outputs/content-paths-20261017/perfsage_vnext-validated.dll`，旁有源码摘要及构建清单。

仍未完成／未覆盖：完整操作目标集合、可见性和逐内容及时呈现事实的原生适配，
因此正向“非视觉卡顿”分类及完整供给见证的自动取得尚未实现；不能把候选分类 ID 当正常结论。
当前反查适配同步 Binder guest 桥，one-way／缺回复、无法确定实例或多显示歧义保留未知；
Buffer／queue 身份超出有符号 64 位范围也不猜配。独立 GL、远程 Surface、sideband 等其他设计路径
没有因为通用 queueBuffer 可见就宣称全部接通；应用显示名也不能代替确切进程／包名身份。
没有把 donghu 片段录为正常黄金基线，没有提交真实 Trace、修改私人配置或自动打开报告。

## 2026-10-17：送显分类明确线程与实际更新路径

按用户修订 [目标内容设计第 7.3 节](architecture-v1/content-target-jank-design.md)，
不再将“目标内容正常呈现”作为报告标题，改为实际生产线程与已证实更新方式，
例如“VOutle2-V15 线程通过 SurfaceView／BLAST 独立送显”。补充 RT 自驱动画、独立 GL、
SurfaceControl 事务模板；BLAST 本身不证明独立生产，仍需完整目标准入。
线程／路径展示不改变共享分类 ID，同记录去重、总览按稳定身份聚合，
次数、耗时和 TID 放在详情。下方前一轮的泛化名称由本轮替代。
同步 README 和流水线设计；仅改设计文档，不修改生产代码或接口。

## 2026-10-17：明确 Fence 双生产者与雷达正常呈现分类

按用户明确的两项需求，扩展 [目标内容设计第 7 节](architecture-v1/content-target-jank-design.md)：
guest Fence 由输出／CompThread 批次反查 RS 消费、queue／代次与实际生产者，兼容 UI／RT 和
独立内容任务，不要求每条支路有主线程 doFrame；多支路／旧内容复用仍分代、共用规则。
AOSP／guest 雷达在原始主线程标记定位后增加操作目标验证，确证目标按需求及时可见才输出
共享分类“目标内容正常呈现”、拟定 ID target_content_presented，标注非视觉卡顿，
不把正常状态当作异常根因追加。仅 Queue／Flush／Acquire、目标不确定或可见呈现缺证据都不能宣告正常。

只读核对当前 native/unit_scopes 的 jank_event_sync／containing_frame、trace_marker authority 与
Harmony 雷达分支，保持 guest 平台来源边界。新验证不删除原始标记、首条根因或严重度值，
明确正常／确认异常／未决记录与原始检出不同口径，记录数不能从 jank_frames 相减重算丢帧。
后续策略／结果定义版本、缓存、报告分类及原生行为对照均列为待实现，不改当前接口／缓存。

同步主设计、README、OH／guest 主线和源码审查。仍沿用用户此前只设计的要求，
没有修改生产代码、共享契约类型或 UML；全部修订后集中检查文档，未构建或运行实现测试。

## 2026-10-17：补齐其他 AOSP 内容更新机制的设计

新增 [AOSP 内容更新路径](architecture-v1/aosp-content-update-paths.md)，同步主设计、目标准入、
源码地图与缺口清单。读取固定 AOSP base／native 的选定函数，仍只有文档变化，未改生产实现。

补 RT postFrameCallback→MODE_RT_ONLY／prepareAndDraw、动态图像 delay／generation；
GLSurfaceView 连续／按需线程、Canvas 软件／硬件提交、Vulkan ANativeWindow queue；
SurfaceControl 显式 Buffer 与无 Buffer 的属性更新、系统 SurfaceAnimationRunner 的 leash／事务；
sideband、shared／autoRefresh、SurfacePackage 远程内容。
TextureView listener 在该版本 updateLayer／invalidate，实际输入与 HWUI 输出分开，
不能照搬独立 SurfaceView 的呈现结论，也不能忽略 RT_ONLY 的实际路径。

MediaCodec 和 Camera 补目标 Surface／时间戳／重复请求接口与可组合的 producer 类型，
明确本轮没有研究完整媒体服务、codec、Camera HAL 或厂商 sideband 每帧实现；
公开服务未审范围与实际设备映射／采集证据分别列出，不宣称已经全链支持。

设计将像素 Buffer、图层状态与特殊流／重复消费证据分别关联到同一个目标内容计划，
不为每个 API 建规则，不以没有 doFrame 或 queue 就认定应用未送显，
也不以 stream 存在／autoRefresh=true 认定新内容及时。跨入口共用原生准入与机制，统计不静默重算。
完成全部修订后集中检查文档和来源摘要；无 ABI／UML 类型／配置改动，未构建或运行实现测试。

## 2026-10-17：独立 SurfaceView 与目标内容准入，仅设计

新增 [按操作、目标内容与呈现判断丢帧](architecture-v1/content-target-jank-design.md)，同步主设计、
OH／guest 主线、源码审查和缺口清单；生产者由单一主线程／RenderThread 轮廓扩展为实际内容支路的组合设计。
读取固定 AOSP SurfaceView.java 的独立绘制／生命周期、Surface 与 BLAST handle 交接，
复读 BufferQueueProducer 的有序 onFrameAvailable、BLAST 的获取／setBuffer／apply 与同步等待分支。
代码证明独立 Surface 内容提交不必重新经过主线程 doFrame，但几何／生命周期与同步事务仍可依赖 UI。

复核 donghu 的两个主线程 doFrame 开始之间仍有多次 TID 19050 SurfaceView 回调，
已有一条回调经两跳 Binder 到 RS queue／node 与 475886／350353 的批次关联。
没有把该事实宣称为视频全程流畅，也没有用未核实的操作意图、可见性或精确 signal 补足缺口。

设计将“操作需求→目标内容集合→生产／消费／提交→可见呈现”作为统一计划和结论准入，
保留多窗口、UI 控件＋视频共同响应、正常低速内容／静态／暂停、遮挡／变换及证据不足的区别。
无新 doFrame 不足以判应用未送显；无关视频更新不能抵消当前 UI 操作卡顿。
当前 unit_window_submission 的同帧 RenderThread 证据只覆盖 UI 候选，待在共用 C++ 组合点扩展，
不在报告改文案或 Python 重建事实。将来修正误判的业务变化须单独行为验收，冻结基线不自动更新。

本轮仅修改设计文档及忽略目录的研究收据，无生产接口／UML 类型／代码或统计变更。
完成全部修订后集中检查链接、格式和来源摘要；未构建、未运行实现测试、未自动打开报告。

## 2026-10-17：donghu 消费继续追到 CompThread／Fence，仅设计

直接沿前轮帧 641527 的 queueId 8005819041440、seq 526713654、node 45719926866518 读取真实 Trace，
更新 [主线设计第 5 节](architecture-v1/oh-guest-native-frame-chain.md)。
按宿主真实 TID 的 B/E 嵌套确认：目标 Acquire 在 RS ReceiveVsync 475885／now 13762984526155 的
DoComposition 内；DoDirectComposition 经 UniRender PostProcess 给该 node 建层，
screen 0 的延迟提交带相同 frameTimestamp。CompThread_0 的 475885 批次列出目标 Surface，
该批 Repaint 内发出 PresentFence_0 350352，与同进程同 key 等待对应，等待结束在 13763.007335s。

明确分层：提交批次→Fence 观测有调用／身份依据；建层／提交未再次输出目标 seq，
设备“复用已有 layer”的 Buffer 更新实现未取得，不能宣称逐 Buffer 硬件呈现已确证。
等待结束不当精确 signal；历史 RecordMergedPresentTime 与环形下标也不当当前 Fence 时间／编号。
复读公开 direct composition、LayerInfo 的 Buffer／Fence 传递、硬件任务捕获、两次 commit 与历史 Fence 读取，
不把公共新建 layer 实现覆盖到设备的复用分支。

实际反例：475886 在前批 Repaint 尚未结束时已再次建同 node 的层，最终对应 350353；
因此最近时间／同名／nodeId 均不能独立分代。直合成 PostProcess 与 CompThread 内 Redraw 同时出现，
不能声称直合成没有其他线程工作或没有 GPU／混合回退；重提不计两次呈现。
未将其他 Surface 的 DrawLayer／vkImage 或旧 seq 的 Release 当作目标新 Buffer 的上屏证明。

本轮不改生产代码、接口、UML、统计和冻结输出，不运行实现测试或报告。
人工研究辅助与所选区间收据保存在 outputs/oh-guest-native-20261017/，不复制或提交完整真实 Trace。
全部文档修改后集中检查链接、格式和既有来源摘要；后续实现验收样例已同步补入设计。
继续核对用户指定的 TID 19050：应用进程内的独立 SurfaceView 生产／提交支路，
onFrameAvailable 发射对应 BLASTBufferQueue 的 BBQ_TRACE；f／a 是更新前的可获取／已获取计数，
不能因 f=0 判断没有新帧。其 frame=64 经两跳 Binder 提交另一 queue／node，在 RS 475886 被取出；
与 RenderThread 的窗口内容区分，不绑定最近 doFrame。“视频输出线程”保留为上下文推断，未取得创建栈或播放器实现。

## 2026-10-17：OH 原生与卓易通主线优先，仅设计

按用户调整优先级，新建 [两条主线与直接 Buffer 关联](architecture-v1/oh-guest-native-frame-chain.md)，
同步主设计、README、源码地图、审查与第 7 节待办。只改文档，不修改生产代码或冻结输出。

固定 OH graphic／surface，核对 SendCommands 普通／实例 handler、事务分 parcel 与异步 IPC、
直接／异步解包、缓存索引／时间条件及实际消费。ProcessCommandUni 中 cache／skip to 身份不能
直接当已消费；Parcel 内字段不能假设完整进入 Trace。当前关联仅取候选与联合调查 helper 对 OH
返回 not_applicable 的边界均记入待实现项，不把源码盘点当生产缺陷已修复或全路径不支持。

直接 Buffer 线索补到 NativeWindow→ProducerSurface→BufferQueue Flush／Acquire→RS node，
明确 queueId、seq、提交代次、timestamp、parentNodeId 和 hold／update／drop 的区别。
卓易通优先验证直接宿主 Buffer 路线，不强求 ArkUI 事务或独立 SF；
公共机制证明不能替代 Android 本次绘制→宿主本次提交的私有映射，时间候选仍保留原边界。
搜索未取得可核对的卓易通图形适配正文，未将第三方介绍或同名用户页当实现证据。
随后按用户指定读取实际 donghu.ftrace 的 13762.984223s：该次是
RenderThread 17597→8037 的 IPC 41243→RS IPC 45174 的 Dequeue／Attach 链，
有 12146082／12146083 的请求接收与对应回复，不只是唤醒时间邻近。
同一 DrawFrames 641527 内还找到 QueueBuffer→8037 IPC 8638→RS IPC 11842 的
12146086／12146087 链，Flush queueId 8005819041440／seq 526713654，
后续 RS 同 queue Acquire 及 node／seq 相符。文档据此把该局部关系从待验证提升为已有真实证据，
未把 Attach 当 Flush，也未宣称最终 Commit／Present 已证明；没有提交或复制真实 Trace。

用户 350350→350351／641508 例子列入待真实数据验收约定：有界前推、帧前工作、
无对应 RenderThread 不强挂最近合成任务、长帧优先及两类未送显区分；本轮没有重跑真实 Trace。
后续根因共用原生规则，首条／统计、半开区间、预算和取消恢复保持。
新增原文和摘要在 outputs/oh-guest-native-20261017/，完成所有修改后集中检查文档和收据，
未构建、未运行实现测试，不自动打开报告。

## 2026-10-17：DVSync 来源、混合绘制和多显示续查，仅设计

新增 [专项续查](architecture-v1/render-pipeline-mixed-display.md)，同步主设计、源码地图、
Flutter 专项、优先级表和上一轮第 7 节。按要求只研究与修订文档，未修改生产代码、
ABI、配置、UML 类型、统计、首条根因或冻结输出；没有构建或运行实现测试。

优先检索 DVSync 对应扩展正文：固定官方 OH 6.0 发布清单及其 include，复核外部依赖边界，
搜索公开索引和候选仓库。仍未取得扩展正文；网页工具访问失败不当作 404，
该清单未列出也不证明其他产品清单或渠道不存在，不认定闭源，不猜内部延期／截止策略。

固定 Flutter 移植层核对 PlatformView Texture Layer→BuilderNode／NodeContainer→输入纹理，
区分 XComponent 输出类型与节点导出类型；部分 Hybrid／Overlay 接口为空，
CreateExternalViewEmbedder 返回 nullptr，不能照搬 Android 的完整混合链。
补 Software NativeWindow 请求／复制／Flush 与 Vulkan／Impeller Surface／Acquire／presentKHR，
记录错误／重建、期望时间偏移与身份未发射边界，不强配 Buffer sequence。

OH 补 UiFirst completed cache 交换／Draw／清除回调、独立快照复用，
镜像／虚拟扩展的 processor 选择、skip／pause、Surface Flush 与资源 Fence 合并；
HPAE 离线任务投递／等待／超时／处理失败回原图层，动态库正文仍未取得。
AOSP 补按 display 读取 Fence、虚拟输出 HWC／非 HAL 分支、Mixed scratch 释放和 sink queue／cancel。
主动策略、缓存复用与实际迟交分开，不按阶段或框架复制根因，也不叠加等待与责任线程耗时。

原文与逐文件收据在 outputs/pipeline-mixed-display-20261017/，含一次错误的 EmbeddingNodeController
目录及修正；一次跨目录 Git grep 等待过久已终止，随后按明确文件读取，未以该查询无输出作反证。
完成全部文档修订后集中检查本轮文档链接、格式、逐文件摘要与检索记录。
输出 Texture 消费终点、全部多 view／释放／热插拔、RN 其他架构与启动分支仍属公开研究待办；
设备构建、真实身份与 signal、guest 私有桥和业务栈仍单列设备证据。

## 2026-10-17：按优先级续查 VSync、首内容与框架，仅设计

详见 [流水线续查](architecture-v1/render-pipeline-source-continuation.md)，同步优先级表、
主设计和各框架专项；将必须依赖设备／对应构建的证据与公开代码仍待审查分成两张清单。
没有修改生产代码、ABI、UML 类型、配置、首条根因、缓存或冻结统计，没有构建和实现测试。

直接读取固定公开 Git：补 HGM／generator／连接分频、覆盖最早消息、receiver 只取最新、
DVSync 延期调用边界；expectedEnd 与 ArkUI OnIdle deadline 不当作硬件目标截止，
UINT64_MAX 的恢复 VSync 不当真实帧号。所选构建引用 graphic_2d_ext 的 DVSync 实现，
当前来源未取得该扩展，不据此宣称所有公开渠道都无代码或猜其内部策略。

补 RS Prepare→异步 BufferAvailable→SCB persistentId→AbilityRecord／首帧观察者，
及 UiFirst 起始窗等待→node 缓存任务→子线程 DONE／SKIPPED→完成缓存处理；
WaitNodeTask 超时、内部帧计数和未写入 Trace 的代次保持原语义，不当物理送显。
RNOH listener 的 cookie 是名称哈希，忽略历史 telemetry 时间，动画 tick 也不保留宿主 ID。
Flutter 补外部纹理输入、旧图复用／后台排空、实际 Surface 工厂与预热回调；不把输入队列当输出。

修正前轮 Blink 读取缺口：取得独立 OH chromium_third_party 的 132_trunk 固定提交
9479d8cd8a815d97f8cca91441b913ad84aa60f0，核对 Document／LocalFrameView／widget 的
核心发射与 Blink→cc 接口。该参考与 Chromium src 分别固定，未验证同一设备组合。
END 参数与 PROTO／DevTools 结构不默认完整保留到 HiTrace，生命周期点位不是网页业务栈。
复读 AOSP 已可见 launch 测量取消、windows drawn 与 fully drawn，未改统计端点。

原文、逐文件摘要、失败与路径修正记录在 outputs/pipeline-continuation-20261017/。
读取文件不是全分支验收；对应扩展、完整输出后端／混合绘制、多显示／离线、全部启动复用与
具体业务修改证据仍列为待办。商业桥、实际采集映射、时钟及显示 signal 列入单独设备证据清单。

## 2026-10-17：全部流水线缺口审查与共用链补证，仅设计

新增 [源码与 Trace 完整性审查](architecture-v1/render-pipeline-source-audit.md)，
按影响端到端身份、责任划分和显示端点的程度排序三种宿主与三种框架的缺口，
直接读取固定 Git 参考的发射器和交接控制流。没有内部模型或 Agent 研究流程。
本轮不改生产代码、ABI、UML 类型、缓存／预算或首条根因与统计，不构建、不运行实现测试。

重要补证：Render vsyncId 位于 RSDrawFrame 包装层；RS 异步 PostAndWait 在 Render 前解锁，
另有同步和单线程模式。硬件参数区分直合成与 UniRender 来源；Fence tracker 的投递、
等待与真实 signal 不是同一个时间，快路／超时／历史读取须分别保留。
AOSP 追加 HWUI frameTimelineInfo、BLAST 同帧号事务、SurfaceFrame／DisplayFrame 与专用
Perfetto 数据源；不能将数据源字段假设为普通文本 Trace 已有。
ArkWeb 补聚合列表、内容 ID 与输出 swap_trace_id，确认 FinishBufferSwap 发射在 Present 之前。
OH screen 首次 commit 通知在 Repaint 前发起，后台回调时间不是应用首内容呈现。

沿用各专项文档的精确公开提交，选定正文、摘要及失败尝试保存在
outputs/pipeline-audit-20261017/。错误路径尝试保留，后续通过树路径修正；
获取文件数不代表全分支审查。商业 guest 桥、设备 deadline／DVSync、输入采集能力、
RN 宿主消费和框架输出到系统 Buffer 等缺口仍明确列出，不因源码路径存在声称已完成设备关联。

## 2026-10-17：RNOH 与 OH WebView／ArkWeb 帧链核对，仅设计

按用户要求直接读取公开 Git 固定提交并补设计，没有启动内部模型或 Agent。
新增 [RNOH 更新—挂载—RS](architecture-v1/oh-rnoh-frame-association.md) 与
[ArkWeb 内容—Buffer—RS](architecture-v1/oh-webview-frame-association.md)，同步流水线、源码链与阅读入口。
未修改生产代码、ABI、根因、缓存、冻结输出或私人配置，未构建、未运行实现测试。

RNOH 固定 c30634fcb16be57ea2045065bac4078f1119cf60（包声明 0.72.131），
web_webview 固定 ab5003e525708c593a37c9e60a7d17da27351671，
OH Chromium 132_trunk 固定 283607357123a4a8a9b83b6cd12f8b9d9238058a，
ArkUI 复用固定 36e564869291f147d2675c1098dae483eca47ba5 并读取 Web 宿主文件。
这是分别固定的公开参考，不是同设备构建证明；逐文件读取、失败与摘要清单位于
outputs/oh-rn-web-source-review-20261017/。仅核对相关发射和交接范围，不声称全文件全分支审查。

确认 RNOH NAPI 主 runner 与真实 JS 线程、HiTrace 条件、成功 revision、拆分／跨帧挂载和
ArkUI 节点入口；随机任务号与代码内 transaction 身份不能当完整帧 ID。
确认 ArkWeb OHOS_TRACE_EVENT 的 Graphics.Pipeline 参数及 EGL NativeWindow 接入，
WITH_FLOW 的 HiTrace 分支可省略 flow 身份；Texture 在应用侧消费 Buffer 再记录到宿主，
与普通 RSSurfaceNode 路线分开。ConsumeWebBuffer 的点位不能覆盖之前的 fence 等待。

尚未完成：设备构建映射、RN revision 到宿主消费的可采集身份、ArkWeb 输出帧到 Buffer 的
完整对应、Blink 发射器、增强 Surface 全链及全部渲染后端。缺失路径读取失败保留为缺口，
不以时间相邻或线程名填成确定边。共同根因、阶段裁切与预算继续遵循主设计，未宣称生产支持。

## 2026-10-17：OH Flutter 移植层帧链核对，仅设计

按用户要求只核对源码并补充设计，没有修改生产代码、ABI、根因名称、缓存或冻结基线，
未构建、未运行实现测试。详细来源、发射位置、关联条件及缺口见
[OH Flutter UI—Raster—RS 帧关联](architecture-v1/oh-flutter-frame-association.md)。

通过 Git 直接读取 OH 引擎固定提交 390e77283b80eb2708e0bb56d076fa9942727c29，
以及分别固定的维护者文档、graphic_surface、graphic_2d。保留 30 份选定源码／文档正文及
SHA-256 清单于 outputs/oh-flutter-source-review-20261017/review-manifest.json。
只审查了列出的发射器与关键交接范围，不把文件数量视为完整全分支审查，也未运行内部研究 Agent。

确认 OH 直接调用 HiTrace、frame_number 随 FrameItem 从 UI 进入 Raster、
系统队列同时提供 queueId 和 Buffer sequence。Flutter 自绘内容不能强制经过 ArkUI 的事务提交路径。
ReuseBuffer 不是成功提交；RS 时间连续的人工观察约定不能替代确定性关联。
Release 不能一概视为没有 OH Trace；view_id、帧结束时间和完整 flow 数据也不能假设全部写入 sys。
设备构建映射、GL／Vulkan 驱动链、全部混合绘制分支与实际分析接线仍未完成。

## E02：2026-10-16，先研究发射器和端到端执行链

详细结果见 [丢帧／启动源码与点位链路](architecture-v1/public-execution-source-map.md)。
实际取得固定提交的 36 个选定公开源码正文，读取发射宏和关键函数分支；不是 36 份
文件均完成全分支审查，也不是全部公开软件研究完成。原 Git blob、行数、摘要及
点位位置记在 `outputs/external-knowledge-e02/*source-manifest.json`，正文在 sources。
修正早先路径盘点缺口：新增公开 ability_runtime 与 window_manager 固定提交；
RSMainThread 首次读取超时后重试成功，错误路径与失败记录保留，未以失败当作无点位。

关键发现：postAndWait 可能早于 DrawFrames 完成解除；ScheduleLaunchApplication
只 PostTask；launching 异步终点可能取消；activityStart 来自 LaunchActivityItem，
startActivityItem 才调用 handleStartActivity；CommitLayers 的 now 来自 frameTimestamp
且可跳过 Repaint；traversal／脏集合已有去重。由此记录实际修改位置、前提和反例，
不产出“所有阶段异步／再加一层去重”等没有依据的通用优化。

先落地 P0 发射封套缺口：新增 native/hitrace_name.h 的借用视图，公共机制与
FFRT 共享同一实现；识别合法 H:／三段链 ID／D-I-C-M 级别与十进制 tag，损坏或
多个尾界歧义不猜测。原始名称、引用、事实和线程保留，链 ID 不造等待关系。
FFRT gid／进程生命周期、完整调用、状态交集及未知端点门禁不变。pyproject 原生
文件清单只追加必需头文件，保留其中其他未提交条目。知识表版本升级为
public-mechanisms/9-hitrace-envelope，库摘要绑定；Python 未新增分析规则。

集中测试首次实际执行 234 passed／1 failed；新增失败暴露旧兼容 Source 的 Python
startswith 预筛丢弃合法封套，已将传输候选选择委托原生批量 function_mask。只传唯一
名称和读取候选字节，严格任务身份仍由既有 C++ 处理；保留异常候选的旧输入校验，
不复制 Python 规则或隐藏失败。该增补接口已同步契约、FactIndex 和原生行为测试。

本轮没有修改帧／启动选择算法、首次根因与统计定义，没有接通通用 RepairAdvisor。
优先级以源码链记录为准：接着补身份／端点和真实责任链，再补建议适用条件及验证，
再扩展专项和跨范围。生命周期名称相似、时间相邻、阶段耗时大都不直接产生优化结论。
原生内部视图和增补批量接口不改变既有调用布局或类关系，无需新增 UML 服务或容器。

### 集中验证

代码和架构更新后集中验证，证据在 `outputs/external-knowledge-e02/`：

- 当前工作区优化构建的各文件可编译，但连续在发布前检测到源码代际变化而拒绝
  接受制品；其中一次包含本轮消除重复封套解析的修正，不把代际拒绝误称编译成功。
- 冻结工作区快照 `ba13a61411ad1e74c34dfff1c07872e5c33cf638940b6a6a06c5b828aef1abe3`
  后确认并行新增的 unit_supplementary_explanations.cpp:225 编译失败：`{&first,&extra}`
  的 Value*／const Value* 无法推导同一 initializer_list。未修改该他人文件；集成时可
  将该容器显式声明为 const Value* 数组。当前整个工作区未通过本轮集成验收。
- 采用 E01 已验证的 43 源完整原生单元，覆盖本轮 public_mechanisms、public_lifecycle
  和相应头文件重建，Clang C++17/O2/Wall/Wextra/Werror 构建成功。制品及所有源码
  摘要在 perfsage_intervals.dll.build.json；不是仅测试一个替身 C++ 函数，也不代表
  上述并行新增模块已验收。生产 ABI 的新补充判定与原首条保留用例真实调用该库。
- 首次十组实际执行 234 passed／1 failed，新增失败保留在 native-validation.xml；
  修复 Python 传输预筛后，最终同组加原生原子 mask 用例为 **236 passed**，
  记录 final-validation.xml。覆盖旧机制、FFRT/IPC/锁上下文、源码新机制、SYS 合成
  输入、实际整单元、名称原文与 UTF-8、损坏／歧义、缺证据和输入验证；不是全项目
  或真实设备优化收益验收。04-kernel 类图重生成，123 类结构校验通过。
- 初始十一组收集被本机 psutil Python／Windows 二进制不匹配阻断，报缺 heap_info，
  记录 validation.xml。依赖该组件的 test_async_observations 本轮未执行；尝试独立
  目录安装未获得可用依赖，未修改全局环境，网络安装等待已停止。未以假模块或
  Python 分析回退绕过该问题。
- 同 Clang O3 的独立公共查询前后对照：旧裸格式输出完全一致，新增合法封套输出与
  对应裸格式完全一致。1010 个函数、每轮 100 次、九轮交错，中位数旧版 0.016305 秒、
  新版裸格式 0.014379 秒、新版封套格式 0.022620 秒；波动较大，不据此宣称端到端
  提速。记录 public-envelope-performance.json。正式实现每轮遍历每个函数只解析
  一次封套，避免在各规则内重复解析；未新增逐事件 Python/原生往返。

未更新冻结输出、私人配置、默认原生库或服务，未启用发布。实际设备、商业
guest／host 桥、appspawn、显示驱动和独立收益真值仍未覆盖，已在源码链逐项列出。
不以源码研究、隔离构建或开发测试宣布分析和优化建议闭环完成。

## E01：2026-10-16，能力核对与 ART 阶段证据

用户后续明确：先梳理从代码研究开始的丢帧／启动完整链路，覆盖跨帧、操作、用例、
应用与版本，以可落地优化方案和代码修改建议为目标。以
[外部优化闭环](architecture-v1/external-optimization-loop.md) 为后续实施依据。
本轮两项 ART 变更仅为已写入的取证基础，暂停继续堆叠专项点位；不把阶段解释当作
可实施方案或优化已完成。目标类图与验收案例同步补充，但不冒充已实现生产接口。

### 现有实现与缺口

| 方向 | 当前实现核对 | 剩余边界 |
| --- | --- | --- |
| 绘制／送显 | public_mechanisms 的 UI/RenderThread、ArkUI、RS、硬件提交阶段；fence_chain 关联 | 同一上游不证明设备版本；跨输出与合法一对多需实际身份 |
| IPC | public_lifecycle 原始事务、同步／单向、嵌套端点与公共依赖调查 | 驱动完成事件、丢失证明、设备生产者版本映射 |
| FFRT | gid／进程生命周期、执行、锁恢复上下文、阻塞标签、异步原始观测 | ready／完成端点不充分，标签不是依赖边；缺真实正例验收 |
| GC／锁 | analysis_evidence 的 GC 状态交集；源限定 owner／等待／唤醒调查 | ART/Ark 版本差异、整个区间持锁证明和真实设备验证 |
| IO／网络／处理 | 原生 filemap dev/ino 与文件影响估计，D 等待，DNS/TLS 等及补充工作核算 | 事件不等于读盘；请求身份、FD 生命周期、同步关键路径仍需逐项审查 |
| JIT | 旧 Python 规则识别通用 JitCompile 等；生产原生公共机制没有 ART 实际发射字符串 | 本轮新增精确阶段 CPU 解释；不推断旁线程造成卡顿 |
| 类／镜像 | 通用类加载名称不能覆盖 ART AppImage 发射点 | 本轮仅补 Update 阶段；类加载、校验、初始化不能混同 |
| P6 发布 | 已有候选／资产／批准及锁试点 | 全量独立因果验收、影子验证及通用发布闭环仍未完成 |

本表是选定实现边界的审查，不是所有文件或全部机制的完整覆盖结论。

### 固定源码证据

本地只读镜像 `outputs/public-code-baseline-20261015/aosp-art.git`，精确提交
`ed6c006bd06ae060bd9698fd2cb25c4865512ec3`（android-16.0.0_r1）。实际读取正文：

| 文件／blob | 已核对的生产条件 |
| --- | --- |
| compiler/jit/jit_compiler.cc / 4ae3cd1f88b605012d49fabc87e1e17bbe1b4663 | CompileMethod 的 SCOPED_TRACE 带方法、kind 和 dex；作用域含编译及可能的 TrimMaps，不能称纯编译器耗时 |
| runtime/jit/jit.cc | CompileMethod 调用及 JIT 线程池；不能以后台 JIT 与主线程重叠证明因果 |
| runtime/class_linker.cc / b14eaae51b6df81d003f62157dcf868005e261a7 | Update 中 AppImage:Updating，包含位置修补、DexCache 注册和字符串处理，可能提前失败 |
| libartbase/base/systrace.h / c42fe86737c917b4734023c67152dd9cd7eb6e3b | SCOPED_TRACE 经 PaletteTraceBegin/End 发射同步区间，受采集开关影响 |

来源：[ART JIT](https://android.googlesource.com/platform/art/+/ed6c006bd06ae060bd9698fd2cb25c4865512ec3/compiler/jit/jit_compiler.cc)、
[ART ClassLinker](https://android.googlesource.com/platform/art/+/ed6c006bd06ae060bd9698fd2cb25c4865512ec3/runtime/class_linker.cc)。
网页工具无法打开上述固定提交页面，本轮依据为本地 Git 的精确 commit/blob 正文，
不是搜索摘要或对 master 的推断。没有新增商业鸿蒙或设备构建版本等价承诺。

### 实现与判定边界

- `native/public_mechanisms.cpp` 复用既有半开交集和区间并集计量，追加两个稳定编码；
  同一线程、完整同步点位和 Running 才支持。状态缺失保持无支持证据。
- `native/analysis_evidence.cpp` 将原生结果接入共用证据；原生整单元继续经现有
  `unit_verdict_projection.cpp` 追加判定和收据，原始首根因保持原位置。
- 注册表 `public-mechanisms/8-art-execution` 固定源码与指导，内核摘要绑定。
  `jit_compile` 共享既有结论 ID；AppImage 单列阶段，不冒充图片解码或所有类加载。
- 不新增 Python 匹配、事实重建、静默回退、运行配置或中间 Trace 复制。
  公共结构／ABI 无变化，类关系无变化，复用已有 EvidencePacket 公共机制访问接口。

### 集中验证

修改完成后集中验证，产物均在 `outputs/external-knowledge-e01/`：

- 当前工作区完整构建失败：其他未提交修改的 `unit_investigation.cpp` 缺少
  stable_identity 声明，且有一处 value_int 少参数。没有修改或覆盖该共享文件。
- 固定已提交代码 `ae15b4914361137c81a7f9ac8ec66510b18e78f8` 的全部 43 个生产
  C++ 源文件，仅覆盖本轮 public_mechanisms.cpp／analysis_evidence.cpp，Clang
  C++17、O2、Wall/Wextra/Werror 构建隔离库成功。提交、各文件摘要和制品摘要见
  `perfsage_intervals.dll.build.json`。这不是含其他未提交修改的整工作区验收。
  验证期间共享 analysis_evidence.cpp 又收到其他修改（竞争线程 Running 查询改为
  有界 seek），已保留；它不包含在上述固定验证库中，本轮新增公共机制接线未变化。
- 集中八个测试文件：114 passed、1 failed，记录 `validation.xml`。失败是已有
  `test_native_finding_retains_metric_location_identity_and_root_order` 要求
  validation_hypotheses 与 hypotheses 全等；同一固定提交不含本轮改动的原版库
  实际重建并复现相同失败，见 `oracle-validation.xml`。原断言保留，不宣称全绿。
- 最后新增机制与架构契约组合：53 passed，记录 `final-validation.xml`。其中机制
  33 项覆盖正例、非CPU、缺调度、不完整／异步、其他线程、错误名称、区间并集、
  SYS 合成输入、生产整单元及保存判定报告投影；20 项为设计结构检查，不是优化
  建议生产实现或真实设备验收。05/06 UML 源与 SVG/PNG 重生成，119 类校验通过。
- 原版／本轮库的七种旧机制紧凑返回列完全一致。1008 个函数、每轮 100 次调用、
  七轮交错微基准，中位数原版 0.011085 秒，本轮 0.012511 秒，增加约 14 微秒／
  调用；样本波动较大，仅为新增匹配的局部成本，不外推端到端速度。记录
  `oracle-performance.json`。没有开展 4000 份或真实设备性能验收。

无真实设备 JIT/AppImage 阳性 Trace、设备组件映射或独立优化收益真值；新增阶段
证据不等于已经获得可实施优化方案。未激活发布、重启服务、修改冻结输出或私人配置。

### 下一轮优先项

先按架构新要求研究丢帧与启动的端到端执行／依赖源码链，再落实跨帧、操作、用例、
应用和版本的因果、优化条件及收益契约。选有足够证据的问题打通可实施方案与验证，
之后才按收益扩展 IPC、FFRT、GC、调度及 IO 专题。无法证明的继续保留未知，私有
机制或接口不足明确记录，不用名称猜测把覆盖账本标为完成。

## 2026-10-18 RS1：列表、IO、图片的原生二级变换

针对FullInvalidate首次布局歧义、mm_file不含pread参数、decodeBitmap不含目标像素三类阻塞证据重新获取固定公开源码，新增ResourceSolution计算内容变化区间/精确重复访问/安全采样并校验真实业务源码。未增加模板，不改原首根因及统计。源码收据和集中验收见[实施记录](native-resource-solutions.md)。

## 2026-10-18 RS2：Agent 4共享证据与源码核验

补齐已有生产source_contexts到共用原生OptimizationEvidence的显式资料冻结链路，未以
Python生成业务事实。对照[C++翻译阶段](https://eel.is/c++draft/lex.phases)及
[Java词法规则](https://docs.oracle.com/javase/specs/jls/se21/html/jls-3.html#jls-3.3)，
源码物理行匹配不足以证明有效语句：共享核验保守拒绝续行、Unicode转义、文本块和
未支持的条件分支，不声称完整AST或运行部署证明。原首根因与统计不变。
代码/接口/限制见[接入记录](agent-tasks/resource-solutions-rs2/evidence-intake.md)；测试
尚未运行，三个专项交付后统一构建和验证，没有新增实机效果结论。

## 2026-10-18 RS2：专项交付统一集成

收齐列表/IO/图片源码研究与实现，接入稳定身份列表差量、连续读取的失败回退、实测
ImageDecoder尺寸及相邻解码复用；仍要求一级机制和外部业务语义，不以新模板代表
新能力。新IO请求事实独立于旧测量投影，真实Trace暴露的统计/质量差异修复后复验。
源码依据引用专项research，生产输入、实际测试、旧库对照及未完成项见
[集中集成记录](agent-tasks/resource-solutions-rs2/integration-results.md)。无真实设备正向
收益证明，不推断跨帧缓存、可变文件或不可观测责任关系。
