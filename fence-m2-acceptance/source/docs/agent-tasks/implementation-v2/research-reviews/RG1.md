# RG1 核绘制：独立研究审查

## 2026-10-18 第一阶段：作者提案读取前的独立判断（不可回写）

范围仅 RP01–RP04。本节保存时未读取 research-deliveries/RP01–RP04 正文或 JSON。已读 AGENTS.md、research-parallel-checklist.md 统一合同、priority-and-depth.md 全文、design-addendum.md D12–D16、research-reviews/README.md、R00 README 与四题 dispatch_view。审查不修改源码、作者文件、知识台账或冻结基线。accepted 仅表示研究准入；不是实现验收、产品批准、设备事实或业务收益。

当前工作区存在大量他人未提交修改；以下实现观察仅指本次读取的工作区，不能当已部署构建。公开原文读取自 outputs/aosp16-drawing-audit-20261017/sources，版本收据来自 expanded-sources.json/androidx-sources.json。未读取真实 Trace、私有源码或配置。原文选段核对和静态实现检查不是实际原生路径测试。

### 固定原始证据

- AOSP base repository=https://android.googlesource.com/platform/frameworks/base，commit=99b01a65cc4c104933788b3143285ab6bae65827。
  - core/java/android/view/ViewRootImpl.java，blob=2d62ed8c3ffc485dd4b54460eb461ad1d8e4e872，10495–10539：异步 deliverInputEvent 的 cookie 与同步带 src/eventTimeNano/id 点位不同；同步点包围 stage.deliver，不证明完成到显示的全链。
  - core/java/android/os/Looper.java，236–261：开启追踪条件下围绕 msg.target.dispatchMessage(msg) 发射；dispatch slice 不能代替 enqueue/ready/唤醒端点。
  - libs/hwui/renderthread/DrawFrameTask.cpp，blob=826d00e1f32f5fdc13b827ecfdd31a1c625e6d26，82–86、89–166：postAndWait 入队后条件等待；125–126 可以在 context->draw 之前解除 UI；159–160 是不能提前解除时的另一分支。不能把 UI 等待长度当成完整 RT 或 GPU 执行。
- AOSP native repository=https://android.googlesource.com/platform/frameworks/native，commit=2827a4a16b0340ecd07c2d5a6c89991799b362bb。
  - libs/gui/BufferQueueProducer.cpp，blob=bcf61e45ded7aa4c30dc6c63c7c50113c660bfe9，342–454：容量、shared buffer、不可阻塞、超时与条件等待分支；waitForFreeSlotThenRelock 并非独立 Trace 发射名。
  - libs/gui/BufferQueueConsumer.cpp，blob=4681c9ecbe9a57ec4e270742ff2e6b5e014acc7f，482–568：ATRACE_CALL/slot 在成功校验之前；frameNumber 过期或状态错误可返回；534–557 保存 releaseFence 后释放槽并通知。归还不要求 Fence 已 signal，也不证明呈现。
- AndroidX repository=https://android.googlesource.com/platform/frameworks/support，commit=edd8bafb328feda384a1048242a66d77f12b6699。
  - compose/runtime/runtime/src/commonMain/kotlin/androidx/compose/runtime/Recomposer.kt，blob=157ae407786aca1fb4e570fa43e330e22d95b143，604–729：外层 recompose 包含失效收集、重组、applyChanges、applyLateChanges、完成回调与初始化通知；不能把整段叫纯重组成本。
  - AndroidComposeView.android.kt blob=e1008af4b26d43355d943fbb75b61ccde2c100c6；RecyclerView.java blob=f70dd2fc1a2e077d70c5004461c9eb1a147befa5，沿用已固定来源收据，不声称所有分支重审。

### RP01：输入、消息、动画、帧前

独立结论：保留已有 input_input_handler 本地 Running 和帧前有界调查；帧前范围不是因果边。只有输入实例、目标窗口/操作、任务投递与消费及可信同源时钟能证明当前帧依赖；eventTimeNano 与 dispatch 的时间差不可直接叫队列耗时。原始同步 B/E 与异步 cookie 不能混成调用栈。相同消息名、同线程前序任务、接近 vsync 均不足以连边。

当前实现：native/aosp_markers.h::input_delivery 严格核带字段的名称；unit_investigation 已有有界帧前取证；P1 文档明确输入 flow 保留与完整队列端点尚未接通。新提案应给 input occurrence 生命周期与 enqueue/ready/dispatch 字段的实际发射、解析和消费者。GAP.RP01.input-occurrence-identity / enqueue-ready-dispatch / pre-frame-causal 不能因扩大标签匹配关闭。反例：其他窗口输入、取消/合并消息、必要动画、帧前工作没有当前帧消费者。

### RP02：View、Compose、列表

独立结论：多次 traversal、布局、recompose、RV bind 是工作观测，不等于同有效输入冗余；必要动画、约束/字体/密度/方向变化、列表结构变化均可使重复必要。需要对象生命周期、内容/状态代次、完整布局 key、真实消费者和副作用，才能讨论缓存或合并更新。正常帧必须留在冻结人口；缺身份只交补证。

当前实现：unit_supplementary_explanations.cpp:635–671 已按唯一应用帧把独立 traversal 回调分组、去嵌套并量 Running；aosp_markers.h 已分开 Compose animation/recompose。RS2 列表二级方案不可重做。R00 的 SRC-GAP.compose 与现有 androidx-sources.json 存在目录粒度差异：公开参考 commit 已固定，但实际 APK 构建映射与 Snapshot/state 身份仍缺；不能把它们都描述成没有公开源码，也不能反过来声称设备版本已知。traversal_updates、text_reuse 的二级动作必须有实际 change_site 前后像及语义证据。

### RP03：UI—RT—HWUI

独立结论：现有阶段事实充分支持保留设计边界，不能直接生成“优化 postAndWait / syncFrameState”配方。UI 解阻与 RT draw 结束不同；同任务关联仍需唯一身份，提前解阻后 RT 尾部不是 UI 等待。移位须明确真实可控代码、对象所有权、同步/错误路径、提交消费者与正确性条件；没有这些只能研究候选。

当前实现：native/public_mechanisms.cpp:52–57 将 aosp_render_sync_wait/aosp_render_state_sync 标为 stage；119–120 要求关联帧与 UI/RT 角色；141–142 等待只取 Sleep，其他阶段只取 Running；unit_optimization_advisor.cpp:213 拒绝 stage 直接成方案。不得声称测量覆盖全部等待状态或 GPU。GAP.RP03.stage-no-action 是 by_design，不应用新增同义规则“修复”。反例：RT 排队/调度、CPU 同步工作、无绘制分支、早解阻、正常同步、其他窗口同 ID 歧义。

### RP04：队列、SF、Fence、呈现

独立结论：queue 生命周期 + Buffer 代次 + 成功状态 + Fence 身份/依赖 + layer/display 身份分别必要。裸 releaseBuffer/slot 点不能证明 AOSP 同队列成功归还；实际唤醒相关不等于释放者整段责任。释放可携带未 signal Fence，不可提前丢弃或替换 Fence。队列空闲、消费完成、应用 ready、显示呈现和目标内容可见是不同终点。

当前实现：BufferDependencyIndex/BR1 已有同队列释放链与 OH 有条件二级归还；native-layer-presentation.md 已记录 FrameTimeline 唯一显示关联及 unresolved 目标可见性。多输出需保留合法一对多输出与完整代次，不能通过最近时间、同名层或 display token 冒充物理 display ID。任何改进不得覆盖原首根因或把多受害帧等待重复累计。GAP.RP04.multi-output-association / queue-layer-fence-identity 仍需实际采集与适配字段。无目标内容、遮挡或物理输出证据不能批准“正常呈现”。影响交集不是可兑现收益。

### 共用准入与交接

只准入明确的事实/机制边界或带完整前提的研究候选。新事实/关联/计量计算进入共用 C++，Python 只装配、编排、持久化和投影；不在本审查实现代码。未来工程须验证三入口、真实原生路径、正反/缺证/版本不适用、预算/取消/恢复及性能。预算缺上限或截断覆盖不明须补齐，不能扫描更多正常帧却称保持预算。实现 owner：RP01/RP03→绘研 A10；RP02→绘研 A10/开方 A05；RP04→绘研 A10/聚势 A06。知库 A17 按机制+缺条件+版本域+事实能力去重登记；本文件不代写台账。


## 第二阶段滚动复核 1：RP03（2026-10-18）

已逐份读取 RP03.md / RP03.json revision 1，核对五份上游原文及实际生产接线。16个不同项目文件的作者 sha256 与本次读取一致。CanvasContext.cpp:1084–1095 的 waitOnFences 确为 CommonPool futures；RenderNode.cpp:227–283/303–324/393–405 的状态同步、引用更新和销毁，以及 DeferredLayerUpdater.cpp:143–174 的最新输入消费，支持作者反例。没有运行当前原生构建；作者报告的19 failed/1 passed不能移记为通过。

| proposal_key | 裁决 | 依据、冲突与补项 |
| --- | --- | --- |
| RP03.P01.preserve-stage-only | accepted | 仅接受已有边界的研究复核。DrawFrameTask:125/159 两条解阻分支与 public_mechanisms:119–142、advisor:213 一致；UI Sleep、RT Running 分轴，非GPU/呈现事实。与 K01 两条阶段项重复，知库合并，GAP.RP03.stage-no-action 保持 by_design；不新增配方。后续工程补当前构建真实路径回归，不能由本裁决关闭运行态缺口。 |
| RP03.P02.verify-production-stage-context | needs_evidence | 静态疑点成立：unit_investigation:870 清空 component.frame_links；unit_verdict_projection:369–378 仅从 links 取 frame/render 且 main=scope.tid；android_frame_scope 在递归后追加。尚不能断言所有正式路径都缺失或该修法必需。补同源码摘要构建、原始合成 atrace/sched 输入、正式 native_unit 保存读回、独立阶段预期量与无缺口反例；保留低贡献/缺调度合法不输出。还须检查责任分区查询是否已去掉主线程Sleep，单补身份是否足够。与已有RT尾部调查重叠，禁止第二次扫描/重新计费。 |
| RP03.P03.consumer-constrained-work-shift | needs_evidence | 消费者约束与反例有原文支持，但仍无一个具体可控工作、实际应用 change_site/前像、同代次消费与正确性证明；不能把纯准备范型当可实施动作。补公开最小可审实例、可观测输入/消费桥、线程及副作用合同、停止/回退条件、正常对照和实际开销。与RS2资源移位和D15共用动作条件归并，不把HWUI上游位置当设备修改点；estimated_gain_ns=null 正确保留。 |

接收：知库 A17 登记/去重；绘研 A10 接 P01 边界复用与 P02 补证；P03 由 A10/开方 A05 接定向证据需求。当前没有可直接执行的新优化动作。会话消息工具本次不可用，交接通过本产物及即时回复呈交，未声称已经写入知识库或收件人确认。

## 第二阶段滚动复核 2：RP02（2026-10-18）

已读 RP02 两文件 revision 1。七份上游 blob/SHA256、21处短摘录行范围全部吻合。独立复读 ViewRootImpl:3047–3055 的请求合并与5072–5131单scope第二轮、View:28290–28319 instant/失效传播、Owner:1517–1547两个同名重载、RecyclerView:2202–2237多来源FullInvalidate及StaticLayout:709–770参数/发射范围。实际 resolve_checked 明确没有 traversal_updates/text_reuse adapter；列表模块真实接线已存在。未运行新构建或应用变换，RS2历史486通过/1标题失败仍是历史。

| proposal_key | 裁决 | 依据、重复/冲突与补项 |
| --- | --- | --- |
| RP02.view-effective-input.v1 | needs_evidence | 请求/执行/输入不同的边界正确；新事实和setter保护仍缺可采集关系。补最小公开原始node/失效/执行发射合同及实际C++消费者，完整保护谓词、初始化/环境失效与副作用前后例、条目/字节上限。唯一帧/线程不是同root，layout内部第二轮不能只按标签数证明。与traversal_updates、D14/RP17身份合同归并；不新增第二套重复发现器。 |
| RP02.compose-phase-input.v1 | needs_evidence | 上游入口支持阶段不等于纯重组、同名Owner可能仅回调；尚未核observer/delegate及实际依赖发射，不能视作完整可实现规则。补固定版本SnapshotStateObserver/MeasureAndLayoutDelegate局部控制流、最小scope/state/失效可观测桥、输入保留与原生消费者。公开commit可交A17纠正来源目录，APK runtime/ui/compiler映射仍unknown；不凭父点生成remember等动作。 |
| RP02.text-layout-key.v1 | needs_evidence | 完整键必要性成立，但清单只是下界，未有一个受支持实际创建入口及可验证参数闭包。补公开wrapper/源码前像、完整输入闭包、不可变依赖/owner/失效与消费者、窄核验语法及目标端换行/度量/绘制反例。与text_layout/text_reuse归并；同字符串、Builder复用、可变DynamicLayout均不足。 |
| RP02.rs2-list-reuse.v1 | accepted | 仅准入既有能力复用/反例记录。unit_list_solution:207–230真实绑定FullInvalidate与内部bind/create Running、外部代次/观察者合同并保留/1、/2；FullInvalidate多来源与rootBind/payload反例成立。duplicate_of=rv_incremental、RS2:list-update-contract/2，不重复开发、不删除零变化通知。未证应用映射、自动采集和收益仍缺；不将历史标题失败或三个新adapter gap改成已通过。 |

接收：知库 A17 登记RS2复用及Compose公开来源纠偏；绘研 A10/开方 A05 接三项定向补证；U01/G00接事实接口与预算约束。当前可用产物是既有能力复用与明确反例边界，不是新的ready动作。

## 第二阶段滚动复核 3：RP01（2026-10-18）

已读RP01两文件revision 1，11个项目引用摘要与本次工作区一致。同步deliverInputEvent的位型/异步cookie、Looper与Combined MQ发射控制流分别核对，不把显式关系消费者当原始导入。CombinedMessageQueue:234–256只提供message_queue_send/flow/what/delay；原生unit_sources的现有family列表没有证明MQ flow/FrameInfo输入字段已经接通。部分新增源文件不在既有展开快照，固定Git读取超时且官方/GitHub固定网页不可达；未成功复核的正文不算已核，详见最终核验补记。

| proposal_key | 裁决 | 依据、重复/冲突与补项 |
| --- | --- | --- |
| RP01.F01 | revise | 窄解析输入字段及拒绝MOVE序号配帧方向合理，但须明确FrameInfo选中ID是代表性归属，不自动枚举这一帧全部实际消费输入；一条选中ID不能补出其余MOVE的物理消费边。补observable_edges结构、representative_input与consumed_inputs分域及各自证据/unknown。InputEventAssigner/ViewFrameInfo及ID随机/复制语义须提供可独立复核正文；再给原始B/E、S/F、32位边界/冲突到正式消费者的夹具，帧归属与呈现分开。与input_input_handler及existing:event_frame_identity_consumer复用，不把现有消费者说成已接通。 |
| RP01.F02 | needs_evidence | send/receive/due/eligible/Runnable的区分成立，拒绝send作为enqueue-complete。实际flow/args/track导出schema、命名空间和保存恢复仍未核；补一个固定公开导出结构及完整原始输入→C++消费者路径、进程/队列代次、flow回绕/丢事件/异常/直接dispatch反例。补结构化observable_edges；缺ready/发布事实不计算纯排队或调度延迟。与RP31消息生命周期、RP25调度证据边界由A17协调去重。 |
| RP01.M01 | needs_evidence | 当前query_aosp_frame_context:967仅在唯一帧/purpose=jank补帧前，2506的preceding_application_frame是范围关系；与作者区分一致。新排他延误仍依赖F02未接通的发布/eligible事实；成功enqueue返回也不必等于某个未来时刻仍处于队列，需以唯一receive/完整性及占用区间给下界。补同Looper消息实例、发布下界、屏障可执行性、目标/消费者及原始反例；改变旧supported补充必须单列业务变化，不能回改首条/冻结基线。 |
| RP01.O01 | needs_evidence | input_critical_path已有条件候选可复用，但推进二级仍缺一个实际可控工作、真实构建/修改前像、首反馈与完整义务/消费者/错误取消证明。保留candidate/conditions_required和收益null；不把阶段名、上游行号、线程切换或请求次数当改法。与RP03.P03同消费者安全移位条件重叠，跨帧重复/过期交RP17/RP19，不另造模板或检测器。 |

接收：知库 A17 登记F01修订及F02/M01/O01缺证；绘研 A10接事实与关系补证，O01由A10/开方A05衔接S03。可用结论是拒绝时间邻近、MOVE序号和send时间偷换因果边界；四条均未作为新在线规则准入。

## 第二阶段滚动复核 4：RP04（2026-10-18）

已读RP04两文件revision 1。直接复算S01–S09九份公开原文blob/SHA256均吻合；S10/S11固定graphic.git读取超时，本次不算独立重核成功。Output:1652–1687明确取本次输出释放Fence处理前Buffer并可能merge client-target Fence；SurfaceFlinger:3271–3311逐输出收集却只将pacesetter Fence交FrameTimeline，足以反驳把标准记录推广为全输出成功。ContentPathIndex真实signed capture和queue键、FramePresentationIndex的唯一显示/层门禁已核。新原生实现、设备观测和收益均未执行。

| proposal_key | 裁决 | 依据、重复/冲突与补项 |
| --- | --- | --- |
| RP04.P01 | accepted | 只准入已有BQ/BR1局部复用。BQC点在成功校验前、OH合法Release可保存未signal Fence，支持原分级和原样Fence提前交接条件；不认定释放者整段责任。duplicate_of=K01:bufferqueue_wait、K01:buffer_release、BR1，不增规则。外部最后使用/资源效果合同仍须可信；本次未复跑、不批准任何新设备动作或收益。 |
| RP04.P02 | revise | signed parser与uint64声明域差异成立，但固定工厂是正PID左移32位+计数器，没有高位触发证明。先明确支持域/替换契约，再决定局部修复；不能登记为设备已发生缺陷。补queue_id全部消费者/保存恢复审计，尤其JSON/JS在2^53以上且仍在signed域内的精确性；IdentityInteger保留数字形状不独自证明消费者无损。选定有效性/身份表示和兼容方案，原signed域逐项对照；真实原生高边界/越界/异宿主/错代次及成本测试留给owner。 |
| RP04.P03 | needs_evidence | 逐输出合同方向有源证据，但仍无完整采集schema、queue/layer/output代次、Fence角色/dup/merge/signal桥。补受控公开构建与有界原始夹具、限定子集的LayerFE/HWC/virtual分支协议、事件丢失/预算完整性；S10/S11需可复核正文。现有标准SQLite呈现复用，目标可见仍unknown；不删唯一性门禁，不复制pacesetter时刻，不把上游参考变当前设备改点。 |
| RP04.P04 | needs_evidence | 单窗口资源边不等于前业务帧积压。补代次→前驱work/frame精确桥、实际阻塞谓词/容量/就绪与连续性、正常+异常冻结人口、候选条目/字节预算和原始输入→原生候选正反例。与RP18/O04按机制+缺条件+版本/事实能力去重；同queue/seq、Stuffing或长调用均不能补因果。一前驱多受害保留引用并去重责任区间，不将等待和worker工作相加作收益。 |

接收：知库 A17 登记BR1复用、类型域修订及两项缺证；绘研 A10接身份/呈现与支持域核对，聚势 A06接P04并与RP18去重。标准显示记录和合法同Fence归还可复用；完整逐输出/前帧背压及新动作未准入产品。

## 最终核验补记（追加，不改第一阶段判断）

- 15个作者proposal_key均在MD/JSON各裁决一次，无缺项/额外项/重复：accepted 3、revise 2、needs_evidence 10。未发现需整体rejected的作者提案；必须拒绝的推断已逐条登记，不能因没有rejected整项就放宽这些边界。
- accepted仅为RP03.P01阶段边界、RP02.rs2-list-reuse.v1列表复用、RP04.P01归还复用；均不要求重复开发。其余保留研究/补证，不上线、不改冻结首条和统计、不报告新收益。
- RP01固定源S01–S08、S12–S14共11份blob/SHA256及短摘录复核成功；S09 InputEvent.java、S10 InputEventAssigner.java、S11 ViewFrameInfo.java固定Git读取超时，官方与raw GitHub固定网页访问也失败。ID随机/复制、代表ID选择及FrameInfo赋值不能算本次独立原文核验成功，保留补证；不拿作者摘录代替原文。
- RP01所有proposal还须补结构化observable_edges（发射→采集保留→原生适配→消费者，逐边source-only/observed/unknown），不能只在正文或required_facts隐含。F01/F02新增事实字段/资产格式若需parser/cache身份变化，须显式业务契约修订；既有预算/身份不变和新能力版本化分别说明，不能让旧缓存静默遮蔽新事实。
- RP02七份源/21处摘录吻合、17个项目文件摘要无漂移；RP03五份源/16处摘录吻合、16个不同项目文件摘要无漂移；RP04九份直接原文吻合，S10/S11 OH RS两份超时未重核。项目工作树可能继续变化，后续消费必须重新核摘要，不用HEAD替代未提交字节。
- 全程只创作/追加自己的RG1.md与RG1.json。未构建/修改产品、作者提案或冻结基线，未读取真实Trace/私有资料，未发布。静态/产物检查不能代替原生工程验收。
- 交知库A17按机制+缺条件+版本域+事实能力去重登记；A10接本组事实/机制，A05接View/文本/移位动作条件，A06接队列积压并与RP18衔接。当前没有会话发送工具，因此交接停留于可引用产物与逐题即时回复；登记完成和接收确认均未声称发生。

## 第二阶段滚动复核 5：RP01/RP04 修订2（2026-10-18）

本轮由未参与作者修订的独立审查者复核。保留第一阶段及原15项revision1裁决；本节与JSON `revision2_reviews`独立绑定author_revision=2，只新增F01、P02两项修订裁决。RP02/RP03不重审、不改判。accepted仍仅为研究准入，不能推导产品批准或业务收益。

| 作者产物 | 本轮读取字节 SHA256 |
| --- | --- |
| RP01.md | 7089adc0db3f62f3b0e70e4a4fd42a981315fbf90b7099f9ff38851348bf594c |
| RP01.json | b6add47a60afb30bf4cb2ed38c93cd4bc371d0e771fc03f49bee8b64c160a7d4 |
| RP04.md | b8dbe7465a334ee057b4d641b5d5f8ae1405a2c4a0798e669f82631a3f440326 |
| RP04.json | 6d971c29c0ae5e4396ea3a6c43c43f8b49d6fb87382bd14a78420224a1b2d66f |

| proposal_key | author_revision | 裁决 | 已核边界与后续 |
| --- | --- | --- | --- |
| RP01.F01 | 2 | needs_evidence | 修订已明确handling occurrence、代表输入、完整消费集合和呈现分别表达；14条observable_edges列出发射/采集/适配/消费者，capture均未知；代表输入不能直接注入旧event_frame_identity强因果消费者。S09–S11全文本轮未独立取得，作者pack提取及摘要不能算审查者原文核验成功；实际FrameInfo导出schema与selected-input→消费者合同也未冻结。这两项是真实研究准入缺口。A10/A01可先接窄接口细化，input_input_handler同步Running属于既有复用，不重做。30项测试明确未执行；原始B/E/S/F→正式native→保存读回、位型/生命周期/partial/缓存验证是后续工程验收，不单独成为研究准入的循环前置。 |
| RP04.P02 | 2 | needs_evidence | 独立实际正文核实：unit_json.cpp::Parser仅在file_identity/local_copy_identity子树允许超I64的IdentityInteger；fact_store.h::integer拒绝、text不提取该类型；fact_store.cpp::put_value/validate_value禁止持久化；ContentPathIndex用signed I作queue键且输出numeric queue_id，BufferDependencyIndex现用字符串。故IdentityInteger不是通用队列修复方案。可交A10/A01局部设计**保持现支持域、保留旧queue_id、增量exact queue_id_decimal**，由A02/A07接保存/报告。整体uint64扩域仍缺支持分配器/GetRealPid/build合同，消费者/能力/恢复身份也须对齐；不能称已证设备高位缺陷。原生边界、保存恢复和成本检查是后续工程验收，不因未实现就无限退回研究。 |

RP01.F02/M01/O01继续沿原needs_evidence：消息导出flow/args/track与eligible/发布事实、前驱因果桥、实际可控修改点/业务义务分别缺失。RP04.P01保留原accepted（既有归还能力复用）、P03/P04保留原needs_evidence；这些是引用历史状态，不新增裁决或重算原15项统计。

本轮没有独立取得S09–S11完整原blob，也没有新增远程抓取或大型pack提取成果，不关闭该源核验缺口。作者Python/Node六边界内存例只读到产物记录，审查者未重跑；不登记为独立或原生通过。2^53精确性风险须与实际queue消费者误用、支持域扩张及设备已发生问题分开；String(已舍入Number)不能还原原身份。未构建、修改或执行产品，没有读真实Trace或私密配置、没有发布。

交领航：A17可登记两项修订仍需证据及其已成熟边界；A10/A01承接有限适配/decimal合同细化，跨模块保存报告由A02/A07接续。没有新产品规则或优化动作可以据本次审查直接上线。原生工程验收和用户真实业务验证保持独立。

实际文档检查通过：JSON解析、历史15项唯一键及3 accepted/2 revise/10 needs_evidence未变、修订2恰好2项needs_evidence、4份作者产物SHA256重新计算吻合、MD/JSON裁决及摘要绑定一致、RP01实际observable_edges=14。检查只证明产物一致性，不证明新原生能力或设备效果；S09–S11独立全文核验未完成。
