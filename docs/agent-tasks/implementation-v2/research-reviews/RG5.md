# RG5 核跨帧独立研究审查

## 第一阶段：未读 RP17–RP20 作者提案的独立检查清单

本阶段只读 AGENTS、V2 主线与 D12–D16、统一研究合同、R00 固定来源/问题包、现有生产实现及固定公开源文件。未读取作者 MD/JSON。该阶段正文冻结于 outputs/sprint-20261018-rg5/auto-review/phase1.md，SHA256 见 phase1-receipt.json；后续只能追加审查，不回写本清单。

1. RP17：跨帧重复必须是同 physical execution、work kind、对象存活实例、有效内容/配置代次、真实目标/消费者的多次不同执行。相同函数名、相同图片 URL、节点 ID 或帧阶段均不足；输入变化、可变对象、独立副作用、权限/配置/上下文不同均为反例。重复关系与可缓存/可合并动作分开。现有 unit_image_solution.cpp::decoder_reuse 只准入同线程相邻完整 decode，并要求资源/内容/目标请求代次与失效核验；unit_io_solution.cpp::io_reuse 已有同打开代次同范围成功 pread 复用，mm_file 不能证明 offset/bytes/系统调用。跨帧发现要复用这些门禁而非复制。
2. RP18：固定 AOSP BufferQueueProducer::waitForFreeSlotThenRelock 的真实控制流有 abandoned、max dequeued、共享 Buffer、WOULD_BLOCK、timeout、多 Buffer 等不同分支；dequeue 时间长不等于消费端过慢。释放后的真实唤醒、queue+buffer+代次与线程生命周期才可连边。现有 unit_buffer_dependencies.cpp 已做队列身份与 acquire/release 代次校验，status=generation_observed 不等于呈现已证明；多受害帧使用同责任区间并集，不能把各帧等待相加成可节省收益。正常短突发、调度延迟及无当前消费者均须独立处理。
3. RP19：Handler::removeCallbacksAndMessages 只删除尚在队列的匹配项，不能证明已执行回调被终止；BlockingRunnable timeout 返回 false 没有停止 mTask。后台/跨操作工作不等于无效。必须观测请求/目标代次、失效/取消、任务阶段、存活订阅和必要收尾；旧请求的提交拒绝与真正少做计算分开。Handler token=null 广泛删除和 equals 匹配的风险必须保留。
4. RP20：同组件只说明共享实现/修改点，不证明共享物理服务/资源实例，更不证明共同瓶颈。不同 Trace/boot 不拼物理链。需要独立 victim→dependency 关系、资源生命周期、版本/工作负载/冷热对照与覆盖证明。OH RSMainThread 的 pid/index/cached 命令序列是进程/事务局部事实；它可以由于合法同步/DVSync延迟暂存，不能见 cached 就判过期或积压异常。
5. 所有任务必须保留正常/未知人口、半开区间、固定预算、取消/恢复、来源/版本和责任区间；首根因及原计数不变。候选/实施条件/已实施/收益分别表达。现有单帧建议汇总不等于 D14 跨帧 detector。
6. 工程验收计划必须含不同代次/同名资源、已失效但仍有消费者、合法清理、短突发、队列错配、跨采集、覆盖缺失、预算截断、输入/完成顺序稳定等反例。不能要求只有真实设备阳性才研究准入，也不能以合成测试等价实际收益。

独立已核原始文件：AOSP base commit 99b01a65cc4c104933788b3143285ab6bae65827 的 Handler.java 全文与 dispatch/enqueue/remove/postAndWait 控制流；AOSP native commit 2827a4a16b0340ecd07c2d5a6c89991799b362bb 的 BufferQueueProducer.cpp 全文及 wait/dequeue 分支；OH graphic commit 0fa4396a14a9717472a45ca45f184338760f720a 的 rs_main_thread.cpp 全文及缓存命令/事务索引分支。提取正文逐一计算 Git blob SHA1，并与 commit:path rev-parse 比较，另外保存 SHA256。MessageQueue.java 在上述 base commit 不存在：记录精确缺口，未从旧版本/名称推断其实现。完整收据 phase1-source-receipts.json。

研究准入实现 owner：跨范围发现 A06；动作条件 A05；历史比较 A04；公共头/注册 A01。RG5 只审查，不改源码/作者/台账，不编译、不发布。

## 滚动裁决：RP18.P02 — revise

独立原始证据已足够判定须修改规则，不是仅缺真实样本。源码绑定：OH surface commit `173b05e1bd01657f1743e97bf24427a3855e7e15`，`surface/src/buffer_queue.cpp`，blob `53a1f1cfa74068d5a55a71aa45595c73c1e5aa20`，正文 SHA256 `326700c6e6cfabf3b9a2bcb94cd88c91bee832b7d3d92acd69347abaedcf4361`，341–360、378–416、1529–1548 行；AOSP native commit `2827a4a16b0340ecd07c2d5a6c89991799b362bb`，`libs/gui/BufferQueueProducer.cpp`，blob `bcf61e45ded7aa4c30dc6c63c7c50113c660bfe9`，正文 SHA256 `5486f236decd9db98e89bb23c9f726f374f38bbc613979f4c3befea27671cd2b`，342–455 行。实际正文及 commit:path 核验存于 `outputs/sprint-20261018-rg5/auto-review/source-verification.json` 与 `external-source-binding.json`。

- RP18.md 的 sustained_backlog 分支允许“同队列 release 或容量增大”；short_burst_or_throttle 又把“扩容唤醒”当充分条件。先持续积压、后扩容的单例会同时命中，判定不互斥。
- AOSP `TIMED_OUT` 可以来自长期没有可用 Buffer 的 wait_for，不能反证积压，也不能证明正常或可消除。OH timeout 后仍检查 freeList 和实际占用，不能单凭超时归正常。
- “仅一次等待且短于相邻 doFrame 实际间隔”不证明正常：该间隔本身可能已丢帧，5ms 等待也可能把 30ms 的工作帧推到 33ms 之外。等待影响与正常性必须分开。
- `maxDequeuedBufferCount` 是生产者 dequeued 限制，不是完整队列容量；OH cache 占用、dirty 深度和 free 数也不能替代。缺完整采集与初值时仍未知，不能正向填正常。

最小 R2 任务交 A06 接收的新研究者：只重写该规则的互斥描述状态及独立正常性/异常特有/动作可消除命题。固定上述版本和源码，保留“持续至超时”“先积压后扩容”“短等待但错过期限”“未知占用/缺采集”“WOULD_BLOCK 与成功提交不同”五类反例。不改用户原 RP18.md/json，不扩取证/阈值/预算，不把等待短或结束当作充分反证；已有 bufferqueue_wait 首根因和统计保持。产物为独立 R2，仍须独立审查和真实原生工程验证。

## 第二阶段：逐项独立裁决

第一阶段冻结后才读取作者四组 MD/JSON，共 **25 项**。裁决：{'revise': 9, 'accepted': 14, 'needs_evidence': 2}。accepted 仅为下列有限研究准入，不等于实现、可实施动作、工程验收、生产批准或收益。

已独立取得 **28/28** 个固定 commit 上游正文，重算 Git blob，25 项由本地 commit:path 树绑定，另 3 项由官方固定 URL/元数据绑定；83 组作者引用摘录及行范围均实际匹配。摘录匹配不代替控制流判断。RG5 没有编译或执行原生路径，不会把本次研究核查写成工程通过。

RP20 的八个 source SHA256 与真实固定 blob 正文不符，独立正确值和原值均保存在 author-source-digests.json；所有 blob 身份及相关正文已独立重核。因此有限源码机制仍可审查，但登记不得传播错误 SHA，后续新 R2 需修正元数据。Linux filemap v6.6 仍是未固定 commit 的背景来源，不作为本审查设备版本证明。

| proposal_key | 裁决 | 唯一实现 owner | 有限范围 / 返工要点 |
| --- | --- | --- | --- |
| RP17.work-instance-identity.v1 | revise | A06 | 身份分层方向正确，嵌套不等于同一次执行 |
| RP17.cross-frame-repeat-detector.v1 | revise | A06 | 重复关系、异常特有和可省工作必须分别判定 |
| RP17.reuse-feasibility-gate.v1 | accepted | A05 | 有限准入复用安全前提，沿用既有资源合同 |
| RP17.existing-same-frame-reuse.v1 | accepted | A05 | 已有同帧相邻复用，登记复用而不重复开发 |
| RP17.rejected-name-level-repeat.v1 | accepted | A06 | 准入反推断护栏，缺身份不是真实机制已反证 |
| RP18.P01 | accepted | A06 | OH RequestBuffer 容量/保留槽可选事实 |
| RP18.P02 | revise | A06 | 短等待、超时和扩容都不是正常或可消除的充分反证 |
| RP18.P03 | accepted | A06 | 多受害观测的等待/已核持有区间分别求并集 |
| RP18.P04 | needs_evidence | A06 | 硬件闸门源码成立，当前 waiter/batch 因果桥未证明 |
| RP18.P05 | accepted | A06 | 有限准入计数轨结构缺口，深度不等于服务率 |
| RP18.P06 | accepted | A06 | 现有同队列释放依赖与等待核算直接复用 |
| RP19.F01 | revise | A06 | VRI tag 不是实例；恢复日志不是交付端点 |
| RP19.F02 | revise | A06 | delay 到期是允许执行，不是工作过期 |
| RP19.M03 | revise | A06 | 过期、已执行、未交付和可删除不能共用一个门 |
| RP19.E04 | accepted | A06 | 有限登记固定路径无消费者计数发射，不推断全平台永久不可观测 |
| RP19.R05 | accepted | A06 | 进程线程身份与现有组合点复用，不新增并行求解框架 |
| RP20.existing-same-mechanism-clustering.v1 | accepted | A06 | 现有机制聚类可复用，不能充当共同根因证明 |
| RP20.existing-rs-transaction-identity.v1 | accepted | A06 | 已有事务选择状态可复用，仅证明选择观察 |
| RP20.shared-instance-identity-catalogue.v1 | revise | A06 | 共享实例目录必须补 Binder 实际接收端及生命周期 |
| RP20.cross-scope-relation-taxonomy.v1 | accepted | A06 | 三类关系互不推导的附加合同 |
| RP20.common-bottleneck-conditions.v1 | revise | A06 | 共享选择、时间包含与相关性不能证明共同瓶颈 |
| RP20.shared-change-point-grouping.v1 | accepted | A05 | 仅对已核实际修改位置做动作共同审阅分组 |
| RP20.cross-scope-dedup-and-denominator.v1 | revise | A06 | 去重身份与已知人口不能因覆盖不全被丢弃 |
| RP20.reject-cooccurrence-and-name-identity.v1 | accepted | A06 | 准入五条不足以证明因果的反例护栏 |
| RP20.aosp-shared-service-facts.gap.v1 | needs_evidence | A06 | 服务器内部机制仍需精确补源，不把专题路径限制当永久不可观测 |

### RP17.work-instance-identity.v1：revise

- 准入范围：暂不整体准入；可复用工作类型、对象/内容/目标未知分层，不授权实例合并。
- 依据：同名与尺寸不能识别有效输入这一缺口成立；但 causal_conditions 与 V04 将嵌套和同帧两次子调用当一次执行，混同运行区间并集与执行次数。两个不同 source_call_id 即使嵌套也可能是递归或两次真实工作。
- 不准入：不准入“嵌套就是同一执行”“两次子调用按并集计一次”；不将 findings 文案绑定作为新事实主入口。
- 真实消费者：native/unit_frame_work_facts.cpp::frame_work_facts；unit_image_solution.cpp::decoder_reuse；unit_io_solution.cpp::io_reuse；unit_business.cpp::physical_execution_identity；unit_operations.cpp::frame_operation_keys。
- 责任与下一步：A06；独立 R2 修正实例去重和未知维度，随后 A06 对齐 U02 只读 WorkEvidenceView；不新造第二套对象身份层。
- 反例：同父节点内两个不同调用各执行一次，次数必须为 2，Running 可按同轴并集另算。；同一调用在两帧被重复投影，原始调用身份相同，才合并引用。；同 TID 跨出生代次不能视为同一线程。
- 最小 R2 问题：分别定义原始执行身份、重复投影身份、内容等价键、区间并集；证明哪类嵌套可去重，哪类必须保留次数。
- 固定来源 / 范围：AOSP base 99b01a65cc4c104933788b3143285ab6bae65827 libs/hwui/jni/ImageDecoder.cpp:251-258,357；androidx edd8bafb328feda384a1048242a66d77f12b6699 RecyclerView.java:7981-8024；当前 frame_work_facts 的 source_call 映射。
- 必须保留反例：一个父调用中两次不同 source_call 的子工作，与同一调用重复投影各一例。

### RP17.cross-frame-repeat-detector.v1：revise

- 准入范围：无单帧 proposal 仍做跨帧发现、缺身份保持未知的方向成立；当前判定表需修订。
- 依据：same_input 的真实重复并不会因存在必要副作用自动变成未重复；预取存在也不能直接证明后续 bind 一定只是消费。GapWorker 的缓存分支须由 holder.isBound/isInvalid 和后续命中/失效核验。作者将 side effect/prefetch 作为 pattern refuted，与“不判可复用”的测试混用。
- 不准入：不准入“看见预取就否定重复”；不把正常对照有同模式视为直接重复关系不存在；不混用 refuted 与未观测。
- 真实消费者：GapWorker.java:279-315；RecyclerView.java:7981-8024；unit_business.cpp::project_native_frame_explanations；unit_population.cpp 中已有 cross_frame_patterns 是独立机制聚合。
- 责任与下一步：A06；R2 分开 same_input_repeat、abnormal_specific、reuse_feasible 三个命题；A06/O04 基于 U02 数据开发并保留未知人口。
- 反例：同键确实执行两次但每次必须通知：重复关系可成立，可省工作不成立。；预取后失效导致合法重绑，与缓存命中后不重绑必须区分。；正常帧同样重复只能反驳异常特有主张。
- 最小 R2 问题：给三个独立命题逐条件四态表；核 GapWorker 缓存/池/失效/后续消费控制流，不以预取名字作为充分反证。
- 固定来源 / 范围：androidx edd8bafb328feda384a1048242a66d77f12b6699 GapWorker.java:279-315，RecyclerView.java:6978-6996,7981-8024。
- 必须保留反例：同键两次且有必要副作用；预取成功命中；预取后数据失效重绑；正常对照重复。

### RP17.reuse-feasibility-gate.v1：accepted

- 准入范围：仅准入内容/配置/请求代次、目标、生命周期、失效、副作用、可变性、发布与有界容量逐条件门禁；缺项保持 needs_evidence。
- 依据：固定 ResourcesImpl 的 density 缓存分支、theme/mutate 和 generation 传递，以及现有 image/IO 合同均证明这些门禁有实际消费者。
- 不准入：不准入通用自动缓存动作，不认定任何设备已具备内容身份；源码无失效事件不等于完整采集证明无失效。
- 真实消费者：ResourcesImpl.java:591-595,723,763-773,804-808,847-878；native/unit_image_solution.cpp::decoder_reuse；unit_io_solution.cpp::reviewed_semantics/io_reuse。
- 责任与下一步：A05；A05 在现有 SolutionEvidence/OptimizationEvidence 组合点承接；A06 只传候选引用与有来源的条件，不扩充 Python 判定。
- 反例：配置代次变化需要重建；共享 Drawable 对象不 mutate 会相互影响。；文件同 dev/ino 不证明同打开代次/读取范围/返回值。；跨线程无发布关系保持未知。

### RP17.existing-same-frame-reuse.v1：accepted

- 准入范围：仅登记当前原生相邻完整调用绑定与二级方案门禁。
- 依据：实际 decoder_reuse 要求 same_thread_adjacent_calls_only，IO 同打开代次和成功范围合同已在真实生产 prepare_* 入口调用；研究侧无需重造。
- 不准入：不扩成跨帧缓存，不将历史测试收据写为本轮原生验收通过。
- 真实消费者：native/unit_image_solution.cpp::prepare_image_change/decoder_reuse；unit_io_solution.cpp::prepare_io_change/io_reuse/io_adjacent_merge。
- 责任与下一步：A05；A17 去重登记；A05/A06 引用既有能力，不新增相同实现。
- 反例：同名但缺审查合同会拒绝；跨帧调用不属于既有相邻复用范围。

### RP17.rejected-name-level-repeat.v1：accepted

- 准入范围：仅准入“名称/尺寸/dev+ino/框架存在缓存不足以证明重复或浪费”的反例集合。
- 依据：ImageDecoder 点位只有输出尺寸，RecyclerView bind 点位只有 type，mm_file 不含成功读取范围。
- 不准入：作者 proposed 中的 refuted 只可否定名称即证明这条推断；不能把真实重复机制标为已排除。
- 真实消费者：ImageDecoder.cpp:251-258,357；RecyclerView.java:7991-7995；native/unit_io_solution.cpp 注释与 reviewed_semantics。
- 责任与下一步：A06；A06 将这些用作未知/拒绝晋升反例；A17 登记政策护栏，不写名称级 detector。
- 反例：两帧相同尺寸但图片内容不同；同 ino 仅发生页缓存事件；缓存因密度不同合法 miss。

### RP18.P01：accepted

- 准入范围：只解析固定同一完整 RequestBuffer marker 中唯一 queueSize/reserveSlotNum 十进制字段，输出已观测参数或 unknown。
- 依据：固定 surface buffer_queue.cpp:378-416 的实际发射含两个参数；有效容量谓词使用 bufferQueueSize_-detachReserveSlotNum_。参数在 lock 内发射，但不能证明整个等待期间容量不变。
- 不准入：不由容量推队列已满；不把 cache 占用、dirty 深度、free 数混为同一量；不扩到 AOSP。
- 真实消费者：surface buffer_queue.cpp:298-302,341-360,378-416；native/unit_buffer_dependencies.cpp::Marker/Data。
- 责任与下一步：A06；A06 在既有 buffer-backpressure/1 加可选事实；精确字段/未知/整数范围交 A00/A01，公共解析所有权不由研究接管。
- 反例：同名表面夹带重复 queueSize 键应拒绝；截断未知；reserve 超容量未知；等待中 SetQueueSize 改变容量。

### RP18.P02：revise

- 准入范围：当前四态判定不得实现；保留不同平台谓词及明确缺占用/释放原因的事实清单。
- 依据：扩容同时在 sustained 的 B 条件与 short_burst 的充分条件中；TIMED_OUT 常因持续无可用 Buffer，不能证明正常；一次等待小于相邻 doFrame 间隔仍可能导致当前帧超限。OH 容量是 cache 配额，AOSP maxDequeued 不是整队列容量。相邻 doFrame 实际间隔也可能本身已丢帧，不能充当固定周期。
- 不准入：不准入“超时/WOULD_BLOCK/扩容 ⇒ 正常”“短于 doFrame 间隔 ⇒ 非异常”；不以短突发直接反证可消除性。
- 真实消费者：BufferQueueProducer.cpp:342-455；surface buffer_queue.cpp:341-360,378-416,1529-1548；现有 producer_wait_union。
- 责任与下一步：A06；R2 重写互斥的描述状态与独立异常/动作命题；缺覆盖/有效占用时保留 unknown，不产生正常结果。
- 反例：生产者等待至超时且消费者长期不归还，仍是持续压力。；扩容结束此前跨两帧积压，不能同时被判正常短突发。；5ms 等待使 30ms 工作帧超过 33ms，即使等待小于相邻 doFrame 间隔也可能有贡献。
- 最小 R2 问题：依据真实退出结果与闭合容量/占用观测，构造互斥的持续/短时/未知描述；把正常性、异常特有、动作可消除分开。
- 固定来源 / 范围：OH surface 173b05e1bd01657f1743e97bf24427a3855e7e15 surface/src/buffer_queue.cpp:341-360,378-416,1529-1548；AOSP native 2827a4a16b0340ecd07c2d5a6c89991799b362bb libs/gui/BufferQueueProducer.cpp:342-455。
- 必须保留反例：持续至超时；先积压后扩容；短等待但错过期限；未采集完整占用；非阻塞返回与实际成功提交分开。

### RP18.P03：accepted

- 准入范围：有限准入同 source/side/execution/clock/metric/queue-generation 的观测去重、半开等待并集与已核 pre-release 范围引用。
- 依据：现有 investigate/release_facts 已提供 wait_intervals、generation_id 和 evidence_ranges；跨 finding 必须先解决范围重叠。无需第二条资源调查链。
- 不准入：“responsibility”只能表示已核资源持有/交接范围，不证明整段由该消费者造成或可消除；不能把 [acquire.end,release.start] 全部算因果责任；不能将不同线程 CPU 轴做一个墙钟并集。
- 真实消费者：native/unit_buffer_dependencies.cpp::BufferDependencyIndex::investigate/release_facts；D02/D14；现有 generation_id 与 producer_wait_union。
- 责任与下一步：A06；A06/O04 消费现有引用，使用与 U02 相同的 source+side+observation 去重；不足区间保持 union_ns=null。
- 反例：两个窗口 finding 时间重叠只能求一次并集；不同 generation 分桶。；持有期间必要工作不等于浪费；两线程相同时间段不能把 CPU 核算并成一个轴。

### RP18.P04：needs_evidence

- 准入范围：允许登记 WaitHardwareThreadTaskExecute 的 predicate/timeout/build guard 和 Notify 事件；尚不准入帧级闸门归因。
- 依据：固定源码 wait_until/notify_one/unExecuteTaskNum-- 均成立，但 DoDirectComposition 内睡眠加硬件线程邻接 notify 不足以证明睡的是该条件变量，更不证明同一 vsync 批承担积压；wait 函数没有独立身份点。
- 不准入：不准入时间邻近/同批即 waiter 绑定，不从 notify_one 推实际唤醒对象，不把完成返调用视为真实 fence 呈现。
- 真实消费者：rs_main_thread.cpp:2539-2543,3182-3199；rs_hardware_thread.cpp:265-375；现有 sleep dependency 事实。
- 责任与下一步：A06；R2 仅补可读 waiter→notify→predicate 的最窄观测桥；桥确实不可得则保持 source-known / frame-unknown，而不是扩大查询或改新根因。
- 反例：同一 DoDirectComposition 中另一个等待恰被同硬件线程唤醒。；wait_until 超时后继续；采集缺 notify；notify 发生但 predicate 仍不满足而继续等待。
- 最小 R2 问题：当前固定 Trace 点位/调用栈/调度边能否唯一绑定 hardwareThreadTaskCond_ 等待与实际 predicate 成功？CommitLayers vsyncId 与通知是否同任务而非仅邻近？
- 固定来源 / 范围：OH graphic 0fa4396a14a9717472a45ca45f184338760f720a rs_main_thread.cpp:2539-2543,3182-3199；rs_hardware_thread.cpp:265-375。
- 必须保留反例：另一条件变量等待同硬件线程唤醒；notify 后 predicate 失败；超时；一个批次通知解除另一个批次排队。

### RP18.P05：accepted

- 准入范围：登记 C 事件当前 value 粘在 name 而无类型化时间线，且按表面名发射不能唯一定位 queue 的真实缺口；仅准入采集/格式设计问题包。
- 依据：fact_store.cpp 的 C 分支及启动 instant 消费者确无队列深度链；OH dirtyList/AOSP mQueue 的含义与采样分支不同，必须保持未知和事件来源。
- 不准入：不批准修改事实/缓存格式；不把同名轨相加成队列深度；不由未经成功/完整采集证明的 release 调用计数算 service rate；深度轨也不自动给服务率。
- 真实消费者：surface buffer_queue.cpp:791,832,926；BufferQueueProducer.cpp:1196；native/fact_store.cpp C 分支；unit_scopes.cpp instant_markers 消费。
- 责任与下一步：A06；A06 提精确窄时间线或只读派生设计，A01 决定已迁移解析落点并经 A00 对齐格式/版本/容量；先复用保留的 raw C 信息。
- 反例：同名两队列；采集未开 tag；稀疏边沿采样缺初值；release 调用提前返回失败。

### RP18.P06：accepted

- 准入范围：只登记当前同队列 release-wakeup、冲突降级、等待并集与不认定 presentation/delay owner 的既有边界。
- 依据：当前生产代码明确保留队列身份不明和无唯一释放端点，worker conclusions 为 reference_only，不重复加等待。
- 不准入：不声称所有 AOSP 点位可证同队列；不将既有 Release 函数本身视为成功归还；不重复实现 bufferqueue_wait。
- 真实消费者：native/unit_buffer_dependencies.cpp::investigate/release_facts/buffer_dependency_explanations。
- 责任与下一步：A06；A17 与 RP04/RP07/BR1 去重，A06 只消费既有事实。
- 反例：错队列、缺 seq、线程代次不明或裸 AOSP release marker 不能晋升。

### RP19.F01：revise

- 准入范围：精确取消/不可见/息屏事件及边沿抑制可作为解释事实；当前身份和交付判定不能准入。
- 依据：setTag() 只取窗口标题按点号分割后的末段，同进程同线程可有两个同标题 VRI；pid/tid incarnation 不能消歧。Draw frame after cancel 在 performDraw 前发射，后者可返回 false，故后随日志不证明内容已交付。普通 traceBegin/End 也非保证同一个时钟 tick，不能一律当精确零时长。
- 不准入：不准入 mTag=唯一 ViewRoot 实例；不准入 Draw frame after cancel=成功绘制/提交/呈现；不把无后续日志判取消次数或正常。
- 真实消费者：ViewRootImpl.java:1899-1903,4443-4489,13155-13163；Choreographer.java:907-910；当前 instant_markers 与 frame_work_facts 严格正区间。
- 责任与下一步：A06；R2 纠正身份/端点及 instant vs短切片语义；即使无实例桥也可先输出来源事件，必须标 target_identity=unknown，不跨事件拼链。
- 反例：同一个 UI 线程同时创建两份相同窗口标题，mTag 完全相同。；Draw frame after cancel 后 performDraw=false，未产生提交。；连续取消日志被边沿压缩；Trace.begin/end 时钟可推进。
- 最小 R2 问题：setTag 只保留标题末段时，何种真实现有对象 token 能区分两 ViewRoot？恢复日志与实际 performDraw/submit 端点如何分层？Trace.instant 与 traceMessage 的原始编码分别是什么？
- 固定来源 / 范围：AOSP base 99b01a65cc4c104933788b3143285ab6bae65827 core/java/android/view/ViewRootImpl.java:1899-1903,4458-4488,13155-13163；Choreographer.java:907-910。
- 必须保留反例：同进程/线程/标题的双窗口；恢复日志后 performDraw=false；缺 VIEW tag；连续取消只一条边沿日志。

### RP19.F02：revise

- 准入范围：布局跨帧、延期义务与清理的源码反例有价值；不得按当前条件写 expired 规则。
- 依据：ProcessDelayTasks 只保留 timeStamp+delay>now 的任务，并执行其余任务。该时间是最早可执行时间，不是有效期结束；post-deadline execution 被作者称 expired 属相反语义。此外 FlushTask 达轮数 break 后仍运行 FlushAllSingleNodeTasks/FlushRenderTask，不能仅凭 break 认定帧末还有同节点待办；空谓词的存在不证明它发进 Trace。
- 不准入：不准入到期即过期、看到 RequestFrame/轮数上限就认定实际遗留；不能把源码 bool 方法当已采集事实。
- 真实消费者：pipeline_context.cpp:974-994；ui_task_scheduler.cpp:299-337,339-370,437-446；现有 public_mechanisms UI 阶段。
- 责任与下一步：A06；R2 将 release_time/expiry/deadline 分开；核完整 FlushTask 尾部与 dirty 集合发射，再给能从现有事实证明的最小 carry-over 子集。
- 反例：delay=100ms，101ms 执行是合法到期执行。；达到布局轮数后尾部 single-node flush 处理完相关节点。；上一帧和下一帧同名 FlushLayoutTask 可能处理不同节点。
- 最小 R2 问题：证明 delayedTasks 的时间是 not-before 而不是 expiry；核布局轮数退出后的全部尾部清理/刷新与可观测节点转移，不把未发射集合状态当已观测。
- 固定来源 / 范围：OH ArkUI 36e564869291f147d2675c1098dae483eca47ba5 frameworks/core/pipeline_ng/pipeline_context.cpp:974-994；ui_task_scheduler.cpp:299-370,437-446。
- 必须保留反例：到期后合法执行；轮数退出但尾部已完成；同名不同节点；仅 RequestFrame 而无待办。

### RP19.M03：revise

- 准入范围：四条否定判据可复用；当前正向身份及过期/删除合并条件需修订。
- 依据：继承 F01 的 VRI 标题身份错误；OH 同 vsyncID 会排除真实跨代替换，而与 target instance 生命周期不是同一概念。未执行/未交付不等价：旧代可能做了必要前置工作、结果未显示但仍有其他消费者；没有执行也不能捏造已耗时影响。
- 不准入：不准入 same tag 即同目标、旧未交付即已可删除、没有执行却有实测浪费影响；新 Gate 不能只靠字符串事实晋升。
- 真实消费者：unit_lifecycle_facts.cpp::thread_identity 仅进程/线程；unit_optimization_advisor.cpp::gate；ViewRootImpl setTag/取消分支；pipeline_context 延迟义务。
- 责任与下一步：A06；R2 拆 target/request generation、执行结果、交付结果、consumer 与 cleanup 完成各条件；A06 产候选，A05 另做动作准入。
- 反例：旧请求未显示但做了必须持久化；共享消费者仍在；同标题双窗口；未执行工作影响只能未知/零观测而非正收益。
- 最小 R2 问题：以真实 target 生命周期与不同 request generation 建替代关系，分别判 stale result、avoidable execution、safe cancellation，并说明每个状态需要什么原始事实。
- 固定来源 / 范围：上述 ViewRootImpl.java:1899-1903,4458-4488；ArkUI pipeline_context.cpp:590-602,974-994；现有 lifecycle 与 advisor gate。
- 必须保留反例：旧结果未呈现但有消费者/清理/持久化义务；旧任务未执行；同目标跨 vsync；不同目标同 tag。

### RP19.E04：accepted

- 准入范围：只准入所核 Handler/LegacyMessageQueue/ArkUI 回调路径没有发布业务订阅/消费者数的缺口与缺事实保持未知原则。
- 依据：逐函数源码无相应 emitter，MQ TRACE 常量 false；现有进程/线程身份不能补出业务消费者。
- 不准入：不宣布所有设备/框架永久无此事实；不自动新增采集、不修改业务应用；不由无后续工作推 subscriber_count=0。
- 真实消费者：Handler.java:624-634,854-855,923-924；LegacyMessageQueue/MessageQueue.java:56,898-1037；ui_task_scheduler.cpp:453-523。
- 责任与下一步：A06；A17 登记版本/路径限定的 no_observable_rule；A06 缺计数保持 needs_evidence；新 emitter 另由 A00 核准权限和合同。
- 反例：消息消失可能已执行；RemoveScheduleTask 单调 ID 不是业务代次；未开计数不等于无消息。

### RP19.R05：accepted

- 准入范围：仅登记进程/线程 incarnation、跨范围引用及已有补充解释组合点；框架请求合并无需再提无证据防抖。
- 依据：生产 lifecycle、supplementary_work 和 advisor gate 确已存在；AOSP traversal/frameScheduled 与 ArkUI dirty 标志已有去重。
- 不准入：这些能力不等于目标对象/请求/订阅身份已齐备；Python cross_frame 签名辅助函数不能成为新原生 detector 或回退路径。
- 真实消费者：native/unit_lifecycle_facts.cpp；unit_optimization_advisor.cpp::scope_ref/gate；supplementary_work.cpp；当前已迁移 unit_grouping。
- 责任与下一步：A06；A17 按局部已有能力登记；A06/A05 复用 C++ 组合点；缺的业务身份仍由修订后的 F01/M03 定义。
- 反例：同 TID 的生命周期已核不代表同窗口；主控 continuation generation 不是设备请求 generation。

### RP20.existing-same-mechanism-clustering.v1：accepted

- 准入范围：有限登记 unit_grouping 已有组、scope_views、正常反例降级及 portfolio 的非因果标记。
- 依据：实际 fold_groups 采用 mechanism 与选中特征 exact match，counterexamples 降级 supported→candidate；它未证明同缺陷或共同物理瓶颈。
- 不准入：不把聚类 counterexample 自动解释为当前机制已被完整反证；不认定 existing group 含 shared_defect_proven 字段（该 false 声明在 portfolio）。
- 真实消费者：native/unit_grouping.cpp::fold_groups/counterexamples/scope_views；unit_optimization_advisor.cpp::optimization_portfolio；legacy_report_adapter.py 正式投影。
- 责任与下一步：A06；A06 引用 group.id 与实际字段；A17 去重登记；无需重写聚类。
- 反例：两应用同一机制各自在本地线程发生；相同组是聚类而不是共同服务实例。

### RP20.existing-rs-transaction-identity.v1：accepted

- 准入范围：准入实际 transaction_identities/rs_transaction_selection 与 scopes 的五态选择事实；selected/deferred/index_skip 不等价执行。
- 依据：固定源码与生产 parser 均区分 selected/cache/skip，空选择只表示名字没身份。同步事务仍可在选择后交 ProcessSyncRSTransactionData。
- 不准入：明确不准入 RP20 MD 的“skip to 丢当前命令”说法；不证明跨重启 pid/index 永久唯一、事务到节点、执行完成或呈现。作者错误 SHA256 不可传播，使用本审查独立值并单列元数据返工。
- 真实消费者：native/transaction_identity.h::rs_transaction_selection；unit_scopes.cpp:748-886；rs_main_thread.cpp:1330-1367,1420-1435。
- 责任与下一步：A06；A06 直接消费现有选择状态；独立 R2 修正文档 skip 控制流与八项 source SHA，不能因此改旧 parser 的正确边界。
- 反例：curIndex 跳号后 continue，for 自增后当前事务可被 move 到 effective；选中后仍可同步等待。；source 内 pid/index 重复或多实例冲突应保留 ambiguous。
- 最小 R2 问题：只修正 skip to 的完整循环语义和来源摘要，不重做现有选择解析。
- 固定来源 / 范围：OH graphic 0fa4396a14a9717472a45ca45f184338760f720a rs_main_thread.cpp:1330-1367,1420-1435；RG5 author-source-digests.json 的八个真实 SHA。
- 必须保留反例：lastIndex=3,curIndex=5 且超等待阈值，跟踪 continue→迭代器→move 范围，再走同步事务分支。

### RP20.shared-instance-identity-catalogue.v1：revise

- 准入范围：保留资源分类目录的方向；当前所列元组不足以作为共享实例合并键。
- 依据：dest_thread 可为 0，只说明未指定接收线程；typed_binder_endpoint_pair 另有实际 receiver_tid。reply 是事务方向，不是稳定对象身份，也不证明 request/reply 往返。pid/tid 和 RS index 都需要作用域与生命周期，layer_name 是标签，node 高位 pid 不等于当前内容归属。
- 不准入：不准入 (dest_proc,dest_thread,reply) 直接共享端点；不由 label 或 display token 认定物理实体；不同业务 physical_execution 不能冒充 boot identity。
- 真实消费者：native/fact_store.cpp binder_pairs:send/received；unit_lifecycle_facts.cpp；unit_buffer_dependencies.cpp::release_facts；transaction_identity.h；unit_business.cpp::physical_execution_identity。
- 责任与下一步：A06；R2 对每类资源给已观测 locator 与物理 identity 两列、有效域/出生代次/缺失冲突；A06 仅合并足证类。
- 反例：两个事务 dest_thread=0 却由不同 receiver_tid 执行。；pid/tid 重用；同标题两 layer；相同 pid/index 不同 RS/应用生命周期。
- 最小 R2 问题：对照实际 binder_pairs 字段与 lifecycle，定义每类实体最小身份；明确业务执行 key 与 boot/source/clock 不是同一身份。
- 固定来源 / 范围：当前 native/fact_store.cpp:819-847，unit_lifecycle_facts.cpp，unit_business.cpp::physical_execution_identity；固定 OH rs_transaction_data.h。
- 必须保留反例：未指定接收线程；请求/回包方向；进程线程复用；label 碰撞；跨用例同物理服务但业务 key 不同。

### RP20.cross-scope-relation-taxonomy.v1：accepted

- 准入范围：仅准入 same_mechanism、same_change_object、common_physical_dependency 分开记录、各自证据与 unknown 的概念合同；前两类可先用成熟事实。
- 依据：现有 grouping、verified location 和原子依赖是不同消费者，独立引用不会把同机制自动升级为物理因果。
- 不准入：不批准尚有漏洞的 C3 瓶颈谓词；物理关系无可靠桥保持 unknown；不能要求所有研究齐备才交机制或改点关系子集。
- 真实消费者：unit_grouping.cpp；unit_optimization_advisor.cpp::optimization_portfolio；unit_optimization_evidence.cpp::prepare_optimization_evidence。
- 责任与下一步：A06；A06 对齐 D14/D15 附加视图与 U02 的窄输入，A00/A01 只在精确字段就绪后合公共合同。
- 反例：同机制但不同实例；同修改点但不同缺陷；共享实例有多个客户端但未观察到拥塞。

### RP20.common-bottleneck-conditions.v1：revise

- 准入范围：当前 C1–C5 不准入因果规则；可保留共享实例活动和客户端观测为候选证据。
- 依据：C3(a) 多 client 活动+Runnable/Sleep 仍可能独立；C3(b) deferred 可由合法 DVSync 延迟/index gap 导致，interval 同向变化仍仅相关；C3(c) 当前 typed_binder_endpoint_pair 是 send→received 运输端点，不是同步 request→reply RTT，不能包含服务执行作为该证明。MD 把 skip to 说成丢当前命令也被后续 move 控制流否定。
- 不准入：不准入时间重叠、同向变化、同 batch 或 reply flag 直接证明共同排队/饱和；不把 marsh_start→command_start 当纯服务队列等待。
- 真实消费者：native/fact_store.cpp:819-847；rs_main_thread.cpp:1330-1367,1420-1435；rs_render_service_connection_proxy.cpp:151-169；vsync_distributor.cpp::GetRsDelayTime。
- 责任与下一步：A06；独立 R2 明确 dependency_observed、shared_contention_candidate、bottleneck_supported 的不同必要证据；缺 waiter/排队桥不晋升。
- 反例：并发客户端共享线程但没有互相等待；deferred 仅是 UI command delay。；binder_received 早于服务方法执行，运输区间不能覆盖执行。；skip 后当前事务进 effective，并可进入 sync 再等待。
- 最小 R2 问题：实际现有事实能否闭合 victim→资源/服务等待→阻塞者活动→解除？严格区分 send/receive、同步 RTT、server execution 和 deferred/index_skip。
- 固定来源 / 范围：当前 fact_store.cpp:819-847；OH graphic 0fa4396a14a9717472a45ca45f184338760f720a rs_main_thread.cpp:1308-1435；rs_render_service_connection_proxy.cpp:151-169；vsync_distributor.cpp:1745-1751。
- 必须保留反例：合法 DVSync deferred；客户端序号缺口；无相互等待的共享线程；send-receive 后才执行；skip 后进入 effective 再 sync。

### RP20.shared-change-point-grouping.v1：accepted

- 准入范围：只准入同 verified role、repository/commit/path/symbol/line/前像及规范化变换的共同审阅分组；不改 proposal_id。
- 依据：prepare_optimization_evidence 已在 source content 核验通过后产生 verified_*_site，而 upstream_reference 明确不是设备修改点。
- 不准入：同一个组不等于同缺陷/可同时实施/收益可相加；不能仅凭路径相同合并，不通过 wildcard role 接受任意字符串。
- 真实消费者：native/unit_optimization_evidence.cpp:140-177；unit_source_verification.cpp::verify_source_block；unit_optimization_advisor.cpp。
- 责任与下一步：A05；A05 对齐实际已登记 role 枚举与变换摘要，A06 用只读分组引用；A17 去重，不新建源码读取路径。
- 反例：同路径不同 commit/前像必须分组；上游参考不建组；两动作删除同一工作不能双计收益。

### RP20.cross-scope-dedup-and-denominator.v1：revise

- 准入范围：区间分轴、跨采集不求物理并集、未知比率为 null 方向可用；人口条件需修订。
- 依据：提案仅 (source,observation) 未证明跨 target/baseline/source namespace 的唯一性；应复用当前冻结人口权威身份。更关键 causal_conditions 的 population comes only from complete denominators 会丢弃部分/未知人口；完整覆盖是比率可计算条件，不能成为人口是否存在的条件。
- 不准入：不准入覆盖不全即不记人口、不以 observation 文本跨侧合并、不把跨线程 CPU 当墙钟轴并集；业务执行 key 不是同一 boot 的证明。
- 真实消费者：D12/D14 冻结 population_ref；当前 unit_population 盘点与 U02 观测身份；unit_business.cpp::physical_execution_identity。
- 责任与下一步：A06；R2 直接引用权威源/侧/观测身份；已观测数、eligible 未知、omitted、complete 和 ratio 分开；A04 校对比较语义。
- 反例：同一 Trace 同时当 target 与 baseline；相同 observation 文本不同 source/side。；只检查 3/5 样本仍必须保留 5 的人口与 2 未查，不能退成只剩 3。；多个资源代次或度量轴不能相加成一个影响。
- 最小 R2 问题：对照当前冻结 population identity 定义去重，明确已知人口、未知未查与比率分母覆盖的不同字段和可空语义。
- 固定来源 / 范围：当前 native/unit_population.cpp population_identity/reduce_receipts、unit_business.cpp::physical_execution_identity；D12/D14 与 U02 合同。
- 必须保留反例：同 Trace 双侧引用；部分检查；重复 receipt；一个观测属于三关系；跨线程 CPU 与跨采集并集。

### RP20.reject-cooccurrence-and-name-identity.v1：accepted

- 准入范围：仅准入同时间/名称/根因组不足以证明共同实例/瓶颈以及共享合成不分摊的约束。
- 依据：canonical_thread 会折叠编号，RS 客户端状态、正常反例和 presentation 禁令支持不晋升规则。
- 不准入：不能把未知假设记为真实 refuted；单客户端不能证明多客户端争用，但仍可存在独立服务瓶颈。不得因 RP20 错误 skip 解释更改正确 parser。
- 真实消费者：native/unit_grouping.cpp::canonical_thread；unit_optimization_advisor.cpp::optimization_portfolio；unit_presentation.cpp attribution boundary。
- 责任与下一步：A06；A06 以 negative/admission guard 承接；A17 登记，后续独立工程测试验证不晋升。
- 反例：两 CompThread 同族不同实例；同缺陷名在两独立进程发生；共享服务一次等待不是全责任证明。

### RP20.aosp-shared-service-facts.gap.v1：needs_evidence

- 准入范围：登记服务器内部队列/锁、接口 code、设备版本的精确缺口；现有客户端端点继续可用。
- 依据：作者已明确只做客户端观察，合理；但整个 aosp-base 仓并非没有 system_server，R00 topic include 列表不是整个仓的能力证明，SRC-GAP.aosp-core 指 system/core 也不能统括 framework 服务。所需新增 fixed path 必须按候选服务确定，避免无界重研。
- 不准入：不准入 AOSP 共享服务永久不可得；不由当前缺目标服务源证明 absence；不自动扩大到全系统。
- 真实消费者：当前 binder_pairs 与 client-side wait；R00 aosp-base pin 99b01a65cc4c104933788b3143285ab6bae65827。
- 责任与下一步：A06；A17/A06 在新 R2 包只列最窄具体服务/接口/发射文件和所需事实；若无可观测桥则保持该项 unknown，其他成熟关系不等待。
- 反例：aosp-base services 下可能有目标实现，但尚未读不等于不存在。；客户端合法引用 Binder 目的进程不证明内部队列饱和。
- 最小 R2 问题：选现有事实已经指出的一个共享服务，给准确服务实现/接口/发射 commit:path；区分“本题未包含”“未读到”“确无 emitter”，不做泛化新研究。
- 固定来源 / 范围：R00 aosp-base 99b01a65cc4c104933788b3143285ab6bae65827；如确需 frameworks/native，由 A17 固定最窄扩展路径。
- 必须保留反例：有服务实现但无任务身份 emitter；有端点无同步 RTT；接口 code 未绑定设备版本。

## 交接及未决接口

A17/K02 按 proposal_key、版本、缺失条件和事实能力登记，不修改初次 RP17–RP20 文件；返工由领航派给新研究者写独立 R2 产物，再由独立审查者核验。研究池问题与实现/验证分别登记，不以作者自报完成为验收。
A06/O04 可先承接 RP18.P01 可选容量事实、P03 观测区间计量及其他已成熟只读子集，不等待本组全部返工。A05 接复用安全前提和实际修改点分组，A04 校对比较覆盖/计量。公共头、注册、编译由 A01；RG5 不占源码文件。
未知不是正常、未检查不是反证。正常对照可反驳异常特有主张，但不抹掉直接证据支持的重复/依赖。实例/工作/执行次数与区间并集不同；不能把必要任务、timeout、扩容或没有日志当成可删除工作的证明。
工程待办：新候选实际 C++ 调用、保存/恢复/报告读回、预算取消与独立正反例、局部成本检查均交实现和验真，不由本审查宣称完成。设备版本/采集与真实收益仍未知。

## 实际检查与写边界

作者八文件前后 SHA 完全相同，第一阶段正文与 SHA 未变；25 个键与输入集合完全一致，无漏项、重复或新增作者键。只有 RG5.md/json 与 outputs/sprint-20261018-rg5/auto-review/* 被本审查写入。详细验证及摘要见 final-check.json。

## RP18.P02 第二次独立审查（author_revision=2）

仅复核 RP18-R2，不重审原25项。原 RG5 revision1 字节已分别保存为 `revisions/RG5-r1.md`（SHA256 `019e8b7287704874511e21d5959d9d147242f728b258d72804ad5079d1fe020f`）和 `revisions/RG5-r1.json`（`5ae298cb0a72ff50bd3e912123bcf2ef2e4dcb123ecadf95dbddb66819e1a3dc`），不覆盖旧裁决。原JSON的revision=1、reviews25项和第一阶段所有值不改，新增修订独立记录。

**裁决：revise（剩余为明确的OH非batch适用域守卫，不是重做三轴设计）**。唯一实施owner：A06。

已实质纠正的成熟子集：队列状态/目标异常与正常性/动作条件及收益分别表达；扩容前后的blocked和ready分段保留；超时、短等待、一次等待都不正向判正常；OH `GSERROR_NO_BUFFER` 不冒充 `TIMED_OUT`；缺占用/初态/事件覆盖保持unknown，局部释放证据仍可保存；只有完整已查区间才能反证该局部请求阻塞命题；动作仍走真实同代次、最后使用、独立工作和同Fence门禁。这些护栏可先交A06局部设计，不等待无关研究，不代表整个OH状态规则已通过。

**剩余源码反例**：固定OH commit `173b05e1bd01657f1743e97bf24427a3855e7e15`，`surface/src/buffer_queue.cpp`，blob `53a1f1cfa74068d5a55a71aa45595c73c1e5aa20`，原始正文SHA256 `326700c6e6cfabf3b9a2bcb94cd88c91bee832b7d3d92acd69347abaedcf4361`。269–286行允许设置 `isBatch_`，且 `RequestBufferCheckStatus()` 对batch直接成功；341–357行只有 `!GetStatusLocked() && !isBatch_` 才返回NO_CONSUMER。137–152行中匹配配置且不是保留last-flushed的free buffer可以成功复用。因此batch=true、status=false、存在匹配可用free时，源码不无条件不可用；R2未携带batch状态，却由 `!alive` 一概输出unavailable。源级错误可直接修正，不能以缺真实设备样本含糊记needs_evidence。

最小修订只需二选一：①明确只支持已证明的普通非batch调用，未知/其他分支保留unknown；②若要支持batch，显式加入isBatch及真实分支身份，并复核上述两个守卫。不要扩大成所有批量API研究或改已成熟三轴合同。`request_condition_ready`只描述条件，不证明成功请求/queue/呈现；批量适用域也不能靠其他机制命中来补。

独立实际检查：重新核两份固定源正文的Git blob与SHA及关键控制流、当前C++真实消费者和既有动作门禁。独占只读逻辑探针13例，12例与修订一致，1例暴露上述batch反例；没有运行作者main，没有改作者4872组收据，也未把它们算作独立通过。探针只用于研究谓词对照，不是原生构建/Trace测试。收据 `outputs/sprint-20261018-rg5/rp18-r2-review/independent-checks.json`；源证据 `source-receipt.json`。

尚未实施：类型化占用/初值/返回与覆盖适配、字段与冻结cap映射、正式原生调用/保存恢复/报告、独立成本检查及用户真实效果。未改源码、作者、旧台账、知识、冻结基线或默认库，未发布。由领航派后续修订/登记/实现，本审查到此停止。

## RP18.P02 第三次独立审查（author_revision=3）

**裁决：accepted，仅限明确的OH普通非batch适用域与unknown护栏。**唯一实现owner为A06，登记owner为A17。原25项、revision2_reviews/verification和第一阶段所有值不变；此前RG5-r2.md/json已逐字节归档于revisions，SHA分别为 `dcf90adbb47c1f53b258a9ed47354c154e61072682a398a6dd6755a4b1223a7a` / `955e1e8addcdd686553edf4bcf256a3ad83c3dc7b1dd489741b97d3069356f21`。

读R3之前，已先保存独立判据 `outputs/sprint-20261018-rg5/rp18-r3-review/preread-criteria.json`（SHA256 `c182daebc2f9db571060d9a016ba5c4a46d493a765ee1d113d51cd69f5bbab41`），约束同来源/队列实例/范围、模式变化覆盖、缺失不默认false、batch不进入正常反例。然后核R3正文/机器合同及同一固定上游两处batch守卫。

来源仍为OH surface commit `173b05e1bd01657f1743e97bf24427a3855e7e15`，`surface/src/buffer_queue.cpp`，blob `53a1f1cfa74068d5a55a71aa45595c73c1e5aa20`，正文SHA256 `326700c6e6cfabf3b9a2bcb94cd88c91bee832b7d3d92acd69347abaedcf4361`。269–286行普通检查允许batch早返回；341–357行只有普通false-status才拒绝，137–152行匹配free可重用。R3前置模式准入后，已证batch+false status+匹配free不再被普通规则错误判unavailable，而是仅本条not_applicable；已证非batch false-status仍保留原始拒绝语义。旧R2独立反例和12/13收据不改、不抹平。

模式证明须真实绑定component/build、source/boot/namespace、进程/队列生命周期、request/segment和配置代次；缺/null/0/字符串、错实例或不覆盖当前区间均unknown。只有入口采样不能跨条件等待填满整个区间，因为wait释放mutex期间SetBatchHandle可能改变状态。已证转换分段；转换缺口或batch/unknown段阻止整请求普通状态断言，但局部wait/release证据保留，不能把排除适用段算正常或0影响。

R3明确承认SetBatchHandle无模式发射、标准RequestBuffer名不带isBatch，源码pin/API名/缺少batch日志均不证明运行时模式。其模式证明形式是待实施契约，没有谎称实际typed adapter已经存在。模式已证明也不补齐占用/初值/返回/端点/因果覆盖，request_condition_ready仍不等于成功请求、queue、Fence或呈现。R2已成熟的三轴分离、扩容保留前段、超时/短等不判正常、NO_BUFFER不冒充TIMED_OUT和既有动作门禁继续保留。

实际独立检查：14条行为小样例和8条“任一绑定维度未证则source_bound=false”的边界探针，共22/22；同时核R3 required_facts确实要求上述各维和完整模式转换覆盖。未实现的绑定适配没有被假装验证：探针输入是研究合同的已证明前提，不是host可相信的原始bool。没有运行作者main、没有重写作者216组合收据，不把数量当原生验收；没有运行C++/真实Trace或改变产品。独占收据 `rp18-r3-review/independent-checks.json` 与 `source-receipt.json`。

未决实际工作：可信模式/状态/初值/返回与采集覆盖适配、字段/冻结cap精确映射、正式新构建原生路径、保存恢复/全局归并/报告读回、原结论/计数/预算不变和局部成本工程验收。缺适配时维持旧观测等待事实加unknown；不为该研究扩大范围、增加预算或全面调查batch。accepted只代表本修订研究准入，实施、生产批准、设备兼容和收益仍分别未验证。交领航登记/派发，本审查到此停止。
