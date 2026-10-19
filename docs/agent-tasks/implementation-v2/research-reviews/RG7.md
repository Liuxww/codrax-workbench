# RG7 independent phase 1 (sealed before reading RP25-RP28 proposals)

Scope: jank, startup delay, interaction latency only. No native execution or Trace replay has been performed. Source-body verification is limited to the exact bodies listed as body_verified in phase1-source-snapshot.json; unavailability is not full-source verification. The local kernel HEAD is an explicit public upstream reference, not a device-build mapping or proof that the old multi-file lock inventory is a whole-repository commit.

## RP25 scheduler / supply

sched.h wakeup and switch fields preserve preemption/run-state distinction. fair.c capacity and throttling branches demonstrate that a machine-wide idle CPU is not sufficient proof that a task can execute there. Actual production analysis_evidence resource_measurements and unit_investigation use measured state intersections; decision_projection selects major states. Running CPU work, Runnable delay, sleep and wall duration must remain separate. A positive dependency requires task lifetime, allowed CPU/cpuset/quota domain and observed runnable intervals, with capture coverage. Negative examples: sleeping task on idle system; runnable task excluded from the idle CPUs; low frequency during no work; background competitor not overlapping admissible domain. No default priority/frequency/affinity change can follow merely from a root-cause label.

## RP26 IPC / locks / FFRT

Fixed IPCThreadState.cpp explicitly treats BR_TRANSACTION_COMPLETE differently from BR_REPLY, and synchronous versus TF_ONE_WAY paths differ. A send->received pair proves delivery only, not synchronous round-trip completion. Existing public_lifecycle resolve_binder already requires sent, received, reply-send and reply-receive plus process/thread incarnation, direction, uniqueness and nested-stack integrity. Reuse it; do not add a second name-based matcher. Missing reply is unknown, not a slow server proof. Counterexamples: one-way transaction with COMPLETE before server execution; nested reverse callback; repeated transaction number across process incarnation; transaction failure.

Existing FFRT producer consumer code retains submission/execution/wake/block markers by process incarnation and gid. Its own comment correctly states CoWake precedes Ready/TransferTask and may be fast-path with no enqueue. Therefore wake timestamp is not scheduler-ready timestamp, coroutine yield is not task terminal completion, gid/string proximity cannot establish producer->consumer data dependency. Missing upstream full ready/completion emitter bodies remains a gap, not a new rule.

Existing lock source construction requires explicit owner marker, same-process thread lifetimes, observed sleep and unique owner wake. Generic futex name or waker identity alone does not establish lock owner/hold interval; ART runtime owner ID needs namespace mapping, and normal pthread mutex differs from PI owner marker. Same lock name is not object identity. Counterexamples: condition-variable futex; TID reuse; duplicate wake; changed owner between sampled marker and wait exit.

## RP27 IO / network

Fixed fs/read_write.c ksys_pread64 calls fdget, validates position and FMODE_PREAD, invokes vfs_read and returns actual ret. Request length is not returned bytes or physical IO. Existing unit_io_solution already demands immutable regular-file generation, read range/result and error/side-effect semantics; reuse existing RS2 producer gate. Exact dev/ino alone cannot prove open-file incarnation or unchanged contents. Counterexamples: fd reuse, same inode changed contents, short read/EOF/error, cached read with CPU-only work, mmap minor fault without disk access. A page-cache event is not physical device request or consumer use.

analysis_evidence network_kind and actual wait intersections are existing coarse mechanisms. Without request/connection generation, client version, consumer and capture support, repeated Socket/SSL function names cannot prove duplicate network work or safe reuse. A missing event family is unavailable, not zero/normal. No TTL/security/cancellation semantics may be removed.

## RP28 runtime

Current gc_kind distinguishes collector execution, wait-for-completion and subphases; supplementary_mask includes allocation and safepoint markers, but this alone does not identify all-mutator stop interval. Runtime upstream GC full bodies unavailable in the bounded phase-1 probe; this limits later adjudication until verified. Required axes: exact STW start/end versus concurrent worker Running, waiting mutator state, runtime instance/collector cycle, allocation site, request/consumer dependency. Counterexamples: concurrent collector CPU while target runs normally; normal necessary class initialization under a startup dependency; background JIT not on target path; compile interrupted/retried; required allocation lifetime versus safely reusable object. Never classify all GC/compilation/load as removable work or sum nested phase wall times.

## implementation boundary

Mechanism measurement and dependency decisions stay in existing native analysis_evidence/public_lifecycle/unit_investigation and shared WorkEvidence evidence; solutions reuse unit_*_solution composition and source-verification gates. Python performs authorized admission, persistence and report projection only. Research acceptance is not implementation, native acceptance, deployment or verified benefit. Original first cause/order/counts remain intact. RS2 and active production edits are read-only.


# 第二阶段：RP25–RP28 逐项裁决

四份作者 revision 1，共 27 项；{"revise": 12, "accepted": 13, "needs_evidence": 2}。accepted 仅为下述窄范围研究准入；不是作者整包获批、实现通过、部署批准或收益验证。所有作者 MD/JSON 在审查前后逐字节未变。第一阶段正文和快照摘要保持不变。

已成功读取并校验 57 份去重原始源码正文（具体 commit:path、Git blob、SHA256 见独占 original-body-inventory.json）。Git 懒取失败与 GitHub OH kernel 404 收据保留；后续固定 Gitiles/GitCode/官方 GitHub 原文成功读取单独记录，未将失败 pin 核验冒充全文核验。正文已取出不等于所有分支已研究；本轮只核逐项列出的控制流。

唯一写 owner 按项目职责指定，A17 登记；A01 维护公共头/注册，RS2 原文件 owner 不转移。新列/字段/版本仍是待实施合同，不在本审查里发明 API。缺设备样本不阻止合成工程验收，真实业务由用户检查。

## RP25.P1 — revise — A10

Runnable 处置判别：竞争饱和 / 存在空档 / 允许集内空档 / 覆盖不足

裁决：CPU 状态分轴与覆盖门正确，但 competition_saturated 对 every CPU observed 作全称判断，没有冻结全 CPU/在线域；allowed mask 也不是完整可运行域。idle_overlap==0 既可能是实际饱和，也可能是未采到某在线 CPU、IRQ/迁移/配额或非该任务可用域。不能把该分类直接写成已证竞争。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：在线 CPU0/1 中只采到忙碌 CPU0，CPU1 空闲；或 allowed={0,1} 但 CPU1 被隔离。两例都不能晋升 competition_saturated/可用供给。

生产消费者：native/unit_constraint_facts.cpp::ConstraintFactsSource；native/unit_investigation.cpp::resource/runnable scope metadata；native/unit_supplementary_explanations.cpp::affinity_causes。

独立正向实例（待原生验收）：冻结在线域={0,1}、完整状态及 idle 覆盖、目标 Runnable、两核同时有非目标 Running：记录实测 busy overlap；没有配额/调度域仍不称饥饿。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:include/trace/events/sched.h:[140, 260] (blob 6558b3f511a024d1cab21ef76b1931de4fcb3bea)；05abe5cb2815cc7a2ebb64669a347884db467f6d:include/trace/events/rtg.h:[1, 75] (blob e447301300c3323eb8ece0f0e13571ba9e3e8170)

后续：R2 分离 observed_busy、domain_complete、eligible_cpu_set 和 contention 因果；明确全域、热插拔、离线、quota/调度类的覆盖来源。阈值仅作候选筛选，不作缺失域的补值。

## RP25.P2 — revise — A10

注册 sched_stat_wait 作为 Runnable 延迟的内核累计量交叉核对

裁决：sched_stat_wait 是发生记账时发出的 delay 量，不是有起止身份的窗口区间。提案自己承认 delay 可跨窗，却仍要求 clipped to query ranges，并与窗内 Runnable 求和强制 1ms/10% 对齐；这会把窗外等待误算为当前缺口。event header 不能证明各调度类/迁移下的累计边界。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：窗口 [100,110)，t=105 发出 delay=30ms，主要等待始于窗外；把 30ms 与窗内最多 10ms 比较将制造 mismatch。样本在窗外结束时，窗内真实等待又会被漏掉。

生产消费者：native/event_decode_registry.h::analysis_events；native/trace_lexer.cpp::scheduler_facts；native/unit_constraint_facts.cpp。

独立正向实例（待原生验收）：提供同 incarnation、完整计账 span 和一条 delay，且 span 完全在范围内：可作同轴交叉核对，不因存在该事件命名竞争者。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:include/trace/events/sched.h:[429, 473] (blob 6558b3f511a024d1cab21ef76b1931de4fcb3bea)；1973ed3d1d63de48b259fa652033c9b5f39502f7:kernel/sched/fair.c:[1140, 1245] (blob 3b199480f1a558d4554deca3be77f4d5d8c3f469)

后续：核固定 kernel/sched/stats.h 和实际 update_stats_wait_end 调用/迁移分支，定义 sample_time、accounting span、重置与任务代次。没有可恢复区间时只报告原样本和不可比，禁止窗口裁剪及确定性 mismatch。

## RP25.P3 — accepted — A10

迁移与唤醒放置事实：sched_migrate_task 注册 + sched_wakeup prio/target_cpu 解析

裁决：固定 sched.h 直接给出 orig_cpu/dest_cpu、prio 与 target_cpu；现有解码没有完整投影。事实补充可复用现有调度状态机，不需要创建另一套调度归因。

准入范围：仅准入 sched_migrate_task 与 wakeup prio/target_cpu 的附加原始放置事实、精确任务代次和覆盖记录；允许集冲突输出数据不一致。迁移次数/目标差异只为线索，不准入默认 4 次即异常或自动改亲和性。

独立反例：正常负载均衡连续迁移四次，或唤醒后合法迁移到另一核；只能记录事件，不判 placement defect。

生产消费者：native/trace_lexer.cpp::parse_scheduler_fields/scheduler_facts；native/sys_decoder.cpp；native/unit_constraint_facts.cpp。

独立正向实例（待原生验收）：同任务 t=10 wakeup target_cpu=0、t=11 migrate 0→1、t=12 在1运行：保留三个事实，放置改变本身不是故障。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:include/trace/events/sched.h:[140, 310] (blob 6558b3f511a024d1cab21ef76b1931de4fcb3bea)

后续：A10 提出紧凑可选事实，A01 对齐两种解析器/事实版本与公共注册；核完整/缺事件/重排/进程代次/预算测试。

## RP25.P4 — revise — A10

OH 6.6 RTG/帧 RTG/core_ctl 事实作为设计内行为的排除条件

裁决：RTG 配置/发射条件值得保留，但“elapsed<max_vload_time 就排除提频缺陷”不符合 calc_frame_vload：vtime<=max_time 的一部分已有正 vload，且 min_util/boost/FORCE 分支独立生效。单个 on_rq/on_cpu 采样也不能覆盖整段 Runnable 或证明纯政策原因。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：以归一化 FRAME_MAX_VLOAD=1024、max_time=16、vtime=8 为合成实例，factor=72、vload=448，并非设计零负载；位于 max_time 内不能自动排除供给问题。FORCE 更新不受 NORMAL 间隔限制；实例不声称当前设备配置值。

生产消费者：native/unit_supplementary_explanations.cpp::frequency_causes/affinity_causes；native/unit_constraint_facts.cpp；native/event_decode_registry.h。

独立正向实例（待原生验收）：完整捕获一次 NORMAL 更新早于已知 interval、且无 FORCE/boost 请求：仅解释这一更新为何未触发；不反证整帧供给不足。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/rtg/frame_rtg.c:[788, 853] (blob 79db645228c42352e8e49847f09d79b67fdd6bfd)；05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/rtg/frame_rtg.h:[37, 48] (blob 6bb25fa20721d300ace04fb60c9e5d2ae7e29e8c)；05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/rtg/rtg.c:[896, 914] (blob be95c1e816d58c5d14e9957c0370f58fe3de6b08)

后续：R2 按实际分段公式、min/max/boost、FORCE/NORMAL、有效配置与每次发射范围推导；只把直接观测的设计行为作为局部解释，不能用配置存在反证实际异常。

## RP25.P5 — needs_evidence — A05

cpu_supply 的 P09.06 条件配方与拒绝清单

裁决：负载先行、拒绝锁高频/关闭温控合理；具体 RTG min_util/margin/sched_cycle 或 AOSP uclamp/task-profile 动作仍缺实际构建、策略最大供给/配置所有权和作用点。还继承 P4 过宽排除条件，不能从 cpu_supply 原因直接晋级可实施方案。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：同样低频来自合法热限制，或设备不含该 RTG ioctl；修改配置既不可用也可能损害持续性能。

生产消费者：native/unit_optimization_knowledge.cpp::recipes；native/unit_optimization_advisor.cpp::advise；native/unit_source_verification.cpp。

独立正向实例（待原生验收）：授权版本和配置前像齐备、既有供给诊断有效、已排除策略上限且有具体工作证据：可审方案候选；收益仍未验证。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/rtg/rtg_ctrl.c:[55, 105] (blob 164f1b2373b9a2afbf190fe445bf500ab0e0a35b)；05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/rtg/rtg.c:[896, 914] (blob be95c1e816d58c5d14e9957c0370f58fe3de6b08)

后续：补固定 userspace 策略生产者/合法参数/前像、设备映射的导入合同和 P4 修订。先允许 explanation+missing，不要要求真实设备效果才能研究，也不要把参考 ioctl 当当前修改点。

## RP25.P6 — revise — A05

调度类建议的第二级适配器契约（候选动作或确定性拒绝）

裁决：纯附加动作门与稳定拒绝原因可复用现有方案准入；但把 benefit_unverified 与缺配置权限等原因并列为拒绝，混淆候选/已具实施条件/已实施/收益验证四层，且 site_ref=unknown 不可同时声称动作条件齐备。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：已具合法修改位置与完整正确性条件、尚未实施的候选当然没有实测收益；不能仅因 benefit_unverified 拒绝候选，也不能因此标 ready。

生产消费者：native/unit_optimization_advisor.cpp::advise；native/unit_optimization_evidence.cpp；native/unit_optimization_knowledge.h。

独立正向实例（待原生验收）：合法配置位置、前后行为与全部正确性门齐备、尚未实施：candidate/实施条件与 benefit_unverified 分开。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/rtg/rtg_ctrl.c:[55, 105] (blob 164f1b2373b9a2afbf190fe445bf500ab0e0a35b)

后续：R2 对齐 repair-proposal/1 既有状态和 D15，不建第二候选生命周期；明确 action readiness 与 benefit 状态正交，位置未知只保留方向。

## RP25.P7 — revise — A10

调度声明平台准入表与 next_info 来源未知门

裁决：guest 绘制平台与宿主调度域分离正确，但“AOSP: RTG/core_ctl claims impossible”以应用平台代替内核能力；vendor Android 也可能有相关内核扩展。next_info 来源未知不能仅标一个 provenance_unknown 就继续作政策已证事实。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：AOSP 应用运行于有 RTG 扩展的宿主，和 OH 应用运行于未启用 RTG 的内核，不能凭 UI 平台作相反全称断言。

生产消费者：native/unit_investigation.cpp::constraint_context/policy assembly；native/unit_constraint_facts.cpp；native/unit_verdict_projection.cpp。

独立正向实例（待原生验收）：guest 绘制身份=AOSP、已验证 host kernel producer=OH RTG：绘制与宿主调度各用自身版本/捕获门。

原文依据：05abe5cb2815cc7a2ebb64669a347884db467f6d:kernel/sched/Makefile:[1, 38] (blob 3a6c3878cb7dc395a7ed56dacb7d6cd2af05d6ee)；05abe5cb2815cc7a2ebb64669a347884db467f6d:include/trace/events/sched.h:[140, 260] (blob 6558b3f511a024d1cab21ef76b1931de4fcb3bea)

后续：R2 使用 host_kernel/fact_producer/capture/version 能力作为调度准入，应用平台只限定绘制规则。未知 next_info 只保留原始观测，不新增确证政策结论；原冻结阈值调整须另列业务修订。

## RP26.P01 — accepted — A10

单向事务纳入只读观测，完成语义显式化为驱动完成未观测

裁决：IPCThreadState 的 TF_ONE_WAY 分支和 BR_TRANSACTION_COMPLETE/BR_REPLY 控制流可核；public_lifecycle 已有方向/代次/冲突拒绝组合点，应直接复用。

准入范围：仅准入严格身份下的单向 send→receive 流量观测，driver_completion_unobserved/remote_business=unproven；不进入同步 callers、不产生等待或业务完成时间。

独立反例：发送驱动 COMPLETE 早于服务器执行业务；单向接收也可能排队很久，均不证明远端完成。相同事务号不同 incarnation 不配对。

生产消费者：native/public_lifecycle.cpp::resolve_binder；native/unit_lifecycle_facts.cpp::query_bounded；native/fact_store.cpp::binder event facts。

独立正向实例（待原生验收）：同 source、进程/线程代次及唯一事务，TF_ONE_WAY、send10→receive20：只得 delivered 观察，driver/business completion 未知，无 wait。

原文依据：2827a4a16b0340ecd07c2d5a6c89991799b362bb:libs/binder/IPCThreadState.cpp:[880, 945] (blob 1c1b6f30a428d46fa26d541de4a361d9440dee30)；2827a4a16b0340ecd07c2d5a6c89991799b362bb:libs/binder/IPCThreadState.cpp:[1094, 1163] (blob 1c1b6f30a428d46fa26d541de4a361d9440dee30)

后续：A10 用已有 typed lifecycle identity 输出独立附加列；新增公开列/ABI 由 A01/A00 明确，原 12 列/同步输出不变，实际原生正反例后交验。

## RP26.P02 — revise — A10

FFRT R/F 异步端点只做观测关联：就绪标记不派生排队延迟，完成标记不宣称终态

裁决：不把 R 当 ready、F 当业务完成的方向正确，但 F>=末段执行结束的关联条件与真实控制流相反。CoStart 的 FFRT_TASK_BEGIN/END 包住协程 Execute；Execute 内先发 F，再 FINISH/切回，F 正常处于最后一段执行切片内部。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：提交10、R20、执行[30,100)、F90 是合法协程顺序，作者谓词拒绝；把 F 放到110 反而可能是错误关联。skip 分支也发 F，不能补造执行成功。

生产消费者：native/ffrt_markers.h；native/public_lifecycle.cpp::task_context/async observations；native/unit_lifecycle_facts.cpp。

独立正向实例（待原生验收）：合法协程提交10、R20、执行[30,100)、F90：F 属末段内部观察，执行体/终态/业务完成分开，不能按现提案过滤。

原文依据：8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:src/eu/co_routine.cpp:[262, 276] (blob 6eaa144537bb73f13116e1e4811c129a2fd7cc9a)；8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:src/eu/co_routine.cpp:[438, 475] (blob 6eaa144537bb73f13116e1e4811c129a2fd7cc9a)；8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:src/tm/cpu_task.cpp:[86, 124] (blob bfa1f941b3e4a1d28a1f588cf9abbc25463f8f3f)；8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:include/dfx/trace/ffrt_trace.h:[278, 294] (blob 00ab510f4874f680c6f63bd7634da9453f12e9aa)

后续：R2 分协程/非协程/skip/Executor 画真实调用和发射嵌套；明确 R/F 是异步 END 观测而非完整 S/F 生命周期。重做 F 范围和唯一关联，保留缺终态/捕获未知。

## RP26.P03 — accepted — A10

阻塞标记、等待区间与 legacy 模式：复用既有拒绝规则并固化反例

裁决：固定 mutex/wait_queue/sdependence/co_routine 和 ipc legacy 分支可核。当前 public_lifecycle 与 public_mechanisms 已将这些 marker/context 限定为观察证据，不能为新任务复制规则。

准入范围：准入现有 FFRT block-site 非等待/非 owner、CoWake 非 ready、执行时长非 CPU 的复用记录及反例；零新增归因规则。

独立反例：legacy IPC 的 worker Sleep 在执行切片内部、无 FFBK；dep marker 后直接 return；两者都不能由 marker 计等待或由缺 marker 判正常。

生产消费者：native/public_lifecycle.cpp::perfsage_public_lifecycle_source/task_context；native/ffrt_markers.h；native/public_mechanisms.cpp。

独立正向实例（待原生验收）：dep 单点后返回、随后真实任务执行：只保留 block-site 观察；legacy IPC 执行段内的 Sleep/D 仍需 typed 依赖。

原文依据：8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:src/dm/sdependence_manager.cpp:[140, 182] (blob 7e2d58258539233c1bcf0722e0880d3311c9ea30)；8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:src/sync/mutex.cpp:[228, 253] (blob 0d76938d4e4a4d0c64689753f77224b4ab773ad3)；8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:src/ipc/ipc.cpp:[20, 57] (blob d11de51b07ec49c150b483ba25fc923e4ebfde75)；8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b:include/tm/cpu_task.h:[102, 120] (blob bce68404994e8d802bd5bbf990b7321c28b765d2)

后续：A10 只补独立实际原生行为检查和必要事实注记，已有拒绝行为通过即可交证据。不得把研究作者的 implemented 标签当本轮原生验证。

## RP26.P04 — accepted — A10

OH IPC 生产者作用域身份与名称种类区分，符号名必须有配对证据

裁决：固定 proxy/stub 发射 SendRequest:/OnRemoteRequest:，RPC tag/ENABLE_IPC_TRACE 与 HiTrace CS/CR/SR/SS 分支可核。现有 OH_IPC_WAIT 只匹配符号名，binder_context.pairs 读取不能凭空获得生产者。

准入范围：准入 IPC 生产者作用域名与符号名分型及调用点元数据；只计已观测等待，完整同步责任仍需现有 typed 配对。descriptor/handle/proxy addr/code 不是跨进程服务对象全局身份。

独立反例：descriptor 含下划线、同 code 不同 proxy、单向有接收无回复、RPC tag 关闭，都不得产生同步往返或“无 IPC”结论。

生产消费者：native/unit_supplementary_explanations.cpp::OH_IPC_WAIT/rules；native/public_lifecycle.cpp::resolve_binder；native/unit_lifecycle_facts.cpp。

独立正向实例（待原生验收）：完整 SendRequest:desc_with_under_7_addr_3，同进程代次且同步 flags/完整 lifecycle 配对：解析调用元数据，等待只取实测状态交集。

原文依据：aa4cde3ae634c4ddb030fcfd39a9e964e33a684c:ipc/native/src/core/framework/source/ipc_object_proxy.cpp:[184, 211] (blob 96427d3265fd95865a5be3d427956a6d56f31de3)；aa4cde3ae634c4ddb030fcfd39a9e964e33a684c:ipc/native/src/core/framework/source/ipc_object_proxy.cpp:[1180, 1191] (blob 96427d3265fd95865a5be3d427956a6d56f31de3)；aa4cde3ae634c4ddb030fcfd39a9e964e33a684c:ipc/native/src/core/invoker/source/hitrace_invoker.cpp:[33, 103] (blob c39c19b6f7af9a64c9dbbe3418a9c4b8b6a4ef5b)

后续：A10 从右侧按真实格式取字段并保留原文，地址作为进程代次内 opaque token；复用 lifecycle 已验证配对，不能新建最近邻 matcher。未知 flags 不推同步。

## RP26.P05 — accepted — A05

lock_scope 的 L2 适配器：用已观测争用点交叉校验导入的源码位置

裁决：现有锁边明确是 sampled_owner_and_observed_wake_not_interval_long_lock_ownership；可复用该边界和 source-verification，不另建 holder 归因。缩小锁域仍需具体受保护不变量及前后代码语义。

准入范围：仅准入用实际锁 marker 的 blocking_from/wait_location 与受控导入源码前像作位置交叉核验；结果只能是已核位置事实。不能仅凭 sampled owner+唤醒晋级完整锁优化 ready。

独立反例：采样 owner 在期间换人，或真实争用点匹配但临界区内工作不可移出；位置命中仍不证明方案可实施。

生产消费者：native/public_lifecycle.cpp::add_observed_locks；native/unit_lifecycle_facts.cpp::lock records；native/unit_optimization_evidence.cpp；native/unit_source_verification.cpp。

独立正向实例（待原生验收）：观测 blocking_from 位置与导入 commit/path/line/前像匹配：只晋级位置核验；缩锁域的语义门另验。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/monitor.cc:[402, 510] (blob 7aba2a4504bc7c560197d6a0b1ba05107a8b1bc1)

后续：A05 对齐 RS2 现有 optimization-evidence 源码核验，只追加位置证据，动作正确性门继续使用既有门；不得接管 RS2 在途文件。

## RP26.P06 — accepted — A10

binder_batch 前置：补齐 IPC 调用点身份与同服务往返证据

裁决：内核 binder.c 和用户态 transact 中 code、target/flags 与同步/单向分支真实存在，当前生命周期组合可承接；send→received 不是 request→reply RTT。

准入范围：仅准入同次 typed Binder 事务 code/目标节点/handle/flags 的可选原始身份与调用计数；调用序列、协议语义不全时不产 binder_batch 动作。

独立反例：code=1 的两个服务、同步与单向混用、对象 handle 复用，不能合为同一业务调用或可批处理。

生产消费者：native/fact_store.cpp::binder facts；native/unit_sources.cpp；native/public_lifecycle.cpp::resolve_binder；native/unit_lifecycle_facts.cpp。

独立正向实例（待原生验收）：同一完整请求/回复事务的 code=3/handle=7 保留：调用计数1；服务协议未导入时无 batch 方案。

原文依据：2827a4a16b0340ecd07c2d5a6c89991799b362bb:libs/binder/IPCThreadState.cpp:[878, 943] (blob 1c1b6f30a428d46fa26d541de4a361d9440dee30)；1973ed3d1d63de48b259fa652033c9b5f39502f7:drivers/android/binder.c:[3250, 3360] (blob d6e9e83b5da85c9fb789f0f8dc8a20288fa8c0a7)

后续：A10/A01 对齐事实/解码可选列及版本，不让官方 DB 缺字段变零。A05 另审服务协议、顺序、部分失败与幂等再准入动作。

## RP27.F01 — accepted — A05

文件打开代次与 dev/ino 绑定的唯一性

裁决：unit_io_solution::file_observed 当前为任一 dev/ino 命中；加强负向守门可复用现有 RS2 门和冻结调用。pread 的 fdget/vfs_read 返回与 BitmapFactory dup 共享描述说明 fd 数字/路径不是完整代次。

准入范围：仅准入既有已绑定读调用/外部 reviewed semantics 之上的否决检查：观测候选歧义、close/reopen 或代次未知阻止 L2。唯一 dev/ino/page-cache add 不能作为读文件/调用因果的充分证明。

独立反例：函数内仅文件 A 发生 readahead add，而真正 pread 文件 B 走纯缓存；只有一个 add 候选也不能把 B 认成 A。

生产消费者：native/unit_io_solution.cpp::file_observed/io_reuse；native/fact_store.cpp::descriptor/filemap facts。

独立正向实例（待原生验收）：已经受控合同证明两次 pread 同不可变 open generation、调用绑定精确且无歧义：复用既有门；额外 filemap 候选只作交叉核对。

原文依据：1973ed3d1d63de48b259fa652033c9b5f39502f7:fs/read_write.c:[752, 787] (blob 537ece0e563804c5662cfea7df71545547f3c1fc)；99b01a65cc4c104933788b3143285ab6bae65827:libs/hwui/jni/BitmapFactory.cpp:[687, 740] (blob 8b43f1db84af0c36ed20b346e5637d9612128686)

后续：A05 与 RS2 原 owner 对齐必要负向门；正向身份仍由精确 source_call/open generation/受控合同证明。不得把 add 唯一性或 path_resolution 单值当充分身份证据。

## RP27.F02 — revise — A10

IO 服务、库内 CPU 与页缓存有效性的三分口径

裁决：分离 CPU/等待/物理请求正确，但“该 tid 发起或完成的 block 请求”不成立：完成常在 IRQ/kworker，上下文 TID 不等于请求 owner。请求服务区间与目标 IO 状态相交也不自动证明依赖。block_requests 是设计字段，当前事实入口实际是 io_intervals/file_io/bio_latency。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：IRQ 线程完成多个进程的 IO，或 readahead 请求与目标不依赖的等待相交；按完成 TID/时间相交会串归属。

生产消费者：native/analysis_evidence.cpp::resource_measurements；native/fact_store.cpp::bio/file IO facts；native/unit_frame_work_facts.cpp。

独立正向实例（待原生验收）：请求 token+issuer incarnation+issue/complete 及目标显式依赖齐备：服务区间与责任等待分别量化，再按同轴并集。

原文依据：1973ed3d1d63de48b259fa652033c9b5f39502f7:fs/read_write.c:[752, 787] (blob 537ece0e563804c5662cfea7df71545547f3c1fc)

后续：R2 先映射现有紧凑请求 issuer/request-incarnation/complete 的真实生产字段，缺身份只报独立观察并集。分别输出 request service 与责任等待交集，不能称可省 IO/收益。

## RP27.F03 — accepted — A10

io_duration_ns 按请求求和在并行 IO 下高估窗口占用

裁决：resource_measurements 确实逐 io/file_io/bio 区间累加交集，重叠请求和嵌套 file I/O 会重复计量。直接替换旧量是业务变化，本轮不准入；新增 union 量可独立说明重叠。

准入范围：准入明确区分请求服务时间和窗口占用的附加 io_duration_union_ns；保留既有 io_duration_ns 值、旧统计/比较行为，另列新计量契约。

独立反例：两条请求区间 [0,10)、[5,15)，服务和20、并集15；未知 coverage 下 union 不是完整窗口 IO，不能当精确对比值。

生产消费者：native/analysis_evidence.cpp::resource_measurements；native/unit_comparison.cpp::resource comparison。

独立正向实例（待原生验收）：请求 [0,10)、[5,15) 同轴：旧服务和20保留，新增 union15，coverage 完整才参与新计量比较。

原文依据：当前生产代码静态核对；不额外声称缺失的上游客户端或设备证据已核。

后续：A10 复用 interval_union、同轴身份与来源族优先级；A04 比较消费新字段前单独对齐 coverage/计量版本。测试保留旧值并验证有界 union，不重生成冻结基线。

## RP27.M01 — revise — A10

网络证据分级与等待／处理分离（附加字段，不改冻结量）

裁决：附加证据等级/状态分解合理，但 N1 只把 D/IO 当网络等待，漏掉普通 socket 条件等待的 S；同一 marker 可同时 Running、Runnable、Sleep、D/IO，不能强制互斥加工/等待或改变原根因路由。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：SocketInputStream.read 内 2ms Running+20ms Sleep 等待网络数据，无 D/IO；作者分类既不能正确报告等待，又可能误判 processing。

生产消费者：native/analysis_evidence.cpp::network_kind/EvidencePacket::build；native/mechanism_investigation.cpp::network；native/unit_supplementary_explanations.cpp。

独立正向实例（待原生验收）：同一请求 marker 含 Running2+Sleep20+Runnable3：三轴分别显示，不能用单一 wait/processing 分类替代。

原文依据：当前生产代码静态核对；不额外声称缺失的上游客户端或设备证据已核。

后续：R2 保留五状态向量与 measured 现口径，状态不直接等于远端等待原因。用实际请求/连接端点证明业务等待，混合成本分列；没有覆盖记未知，不新建互斥分类。

## RP27.A01 — accepted — A05

network_reuse 的机器可检准入（无目标身份不产出复用建议）

裁决：现有 network_kind 只识别调用种类，不能证明同 host/连接；advisor 配方和 source-verification 可承接窄合同，不需在线模型推断或第二根因路径。

准入范围：准入网络连接复用的机器可检身份/语义缺口门：无目标、连接代次、合法复用与客户端前像时只能解释/候选缺条件，不晋级实际变换。不能删除一般待查方向。

独立反例：同名 connect 不同目标、服务端主动关闭、证书/切网/会话变化，均可能是必要新连接。相同 host 也不等于同一可复用会话。

生产消费者：native/analysis_evidence.cpp::network_kind；native/unit_optimization_knowledge.cpp::recipes；native/unit_optimization_evidence.cpp；native/unit_source_verification.cpp。

独立正向实例（待原生验收）：同连接目标/代次和客户端版本、池位置前像、消费/失效/错误语义全部经审：仅候选具体连接复用；未实施不报收益。

原文依据：当前生产代码静态核对；不额外声称缺失的上游客户端或设备证据已核。

后续：A05 将合同映射到既有 optimization-evidence/repair-proposal 门并对齐 A00，明确 candidate/ready/收益分层；客户端版本未知只阻止特定动作，不阻止已证网络观察。

## RP27.A02 — revise — A05

不可重排／不可合并的机器可检排除（pread-reuse-contract/3）

裁决：短读/错误/不可寻址/持久性必须保留，但提案以 pwrite 的 O_APPEND 行为限制 pread，并把共享描述偏移作为显式 pread 的普遍反例，混淆读写和显式/隐式偏移。pread 不消费或更新共享 f_pos，dup/他方 lseek 本身不使 pread 不安全。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：不可变普通文件，以 O_APPEND 打开的 fd 上两次相同 pread，或 dup 后其他线程只 lseek；pread 的显式 offset 语义仍成立。缓存可否复用仍需内容代次、错误和副作用合同。

生产消费者：native/unit_io_solution.cpp::reviewed_semantics/io_reuse/io_batch。

独立正向实例（待原生验收）：同不可变普通文件的显式 pread、完整返回和错误语义已审：另一共享 fd 仅 lseek 不改变该 pread 的位置语义。

原文依据：1973ed3d1d63de48b259fa652033c9b5f39502f7:fs/read_write.c:[752, 787] (blob 537ece0e563804c5662cfea7df71545547f3c1fc)；99b01a65cc4c104933788b3143285ab6bae65827:libs/hwui/jni/BitmapFactory.cpp:[694, 737] (blob 8b43f1db84af0c36ed20b346e5637d9612128686)

后续：R2 分 read/lseek/pread/pwrite 与访问模式，引用固定 fs/read_write.c 和实际 VFS 控制流；不要增加无关全局禁止。保留不可变/完整返回/异常一致/消费者语义的现有 RS2 条件。

## RP27.U01 — needs_evidence — A02

Trace 与日志联合条件：当前无日志通道，只登记接入条件

裁决：无日志通道与可信时钟映射是有效缺口；尚无具体日志生产格式/来源或正式接入引用，不能把通用 boot_id+offset 设计当已实现或默认扩展输入。StrictMode 文档也不能证明实际设备覆盖。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：同 boot 的两个日志源使用不同 clock/缓冲时间，固定 offset 不足；跨 boot 同 pid/文件名更不得物理拼链。

生产消费者：src/perfsage/importer.py；src/perfsage/window_inputs.py；native/unit_business.cpp::physical_execution_identity。

独立正向实例（待原生验收）：显式授权日志实例有 boot/进程代次及有界误差时钟映射：只保存可比交集；无反馈端点仍只给观测范围/下界。

原文依据：当前生产代码静态核对；不额外声称缺失的上游客户端或设备证据已核。

后续：A02 配合 R14/C12/N02 给显式授权日志输入与时钟映射的窄合同，再交独立审查；当前 A17 仅登记缺口，不因日志缺失否定已有直接 Trace 证据。

## RP28.P01 — accepted — A11

ART GC 外层标记名空间补全

裁决：garbage_collector Run 的 PrettyCause+GetName+GC、gc_cause 闭集及 semispace/young/partial/sticky 构造已核；现有 gc_kind 词表覆盖不足。需与共用名字视图一致。

准入范围：准入固定 ART 版本的 cause/collector 外层发射名字扩展和同线程实测 Running 事实；不是所有 GC 墙钟=STW，也不是新增可删 GC 方案。

独立反例：必要 Explicit GC、并发 GC worker、阶段名相似或损坏截断都不能直接视为目标帧停顿；同名不同周期保留。

生产消费者：native/analysis_evidence.cpp::gc_kind/EvidencePacket::build；native/mechanism_investigation.cpp::gc。

独立正向实例（待原生验收）：完整 Alloc young concurrent copying GC，目标线程 Running 12ms：识别 GC 执行事实12ms，不能称外层墙钟都是 STW。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/collector/garbage_collector.cc:[188, 235] (blob 14556c5a27df7d2d9b0da6a7fc2e55a295f46fb7)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/gc_cause.cc:[29, 54] (blob ec213e50e8d1db53b363f2f5863e6d750ead07fe)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/collector/semi_space.cc:[78, 86] (blob 9ec44fa765a404980815756f9585da0eb49c7aef)

后续：A11 复用 gc_kind/机制组合，保留等待、执行、STW 分轴及旧首因。完整原生 trace-name 正反例和预算/缺状态验收后再实施结论变化。

## RP28.P02 — accepted — A11

STW 窗口独立事实与「非 STW 部分」

裁决：ThreadList::SuspendAll 先完成挂起/独占 mutator lock 再 ATraceBegin，ResumeAll 开头结束；ScopedPause 的 RegisterPause 与 trace 端点不同。此独立事实能阻止整个 GC 区间被称作停顿。

准入范围：仅准入同发射线程、完整 B/E、真实 GC 父调用下的 Mutator threads suspended 区间与 NON_STW 区间差事实；NON_STW 不是 CPU，也不据此自动列 affected_tids。

独立反例：Suspending mutator threads 是到达暂停阶段；无 W 不证明无 GC/无停顿；O 的非暂停部分可包含 Sleep/IO，不是并发 GC CPU。

生产消费者：native/analysis_evidence.cpp::gc_kind/EvidencePacket::build；native/mechanism_investigation.cpp::gc；native/unit_verdict_projection.cpp::GC details。

独立正向实例（待原生验收）：同 collector GC外层[0,100)、完整 W=[20,30)：STW窗口事实10、NON_STW90，后者不是CPU；不产生 affected_tid。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/thread_list.cc:[867, 925] (blob 60e3d727f3202b77dbd9b33c32f981b1c8d9077b)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/thread_list.cc:[1053, 1074] (blob 60e3d727f3202b77dbd9b33c32f981b1c8d9077b)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/collector/garbage_collector.cc:[415, 438] (blob 14556c5a27df7d2d9b0da6a7fc2e55a295f46fb7)

后续：A11 使用既有原始调用身份和半开并集，追加事实/coverage；P04 的线程受影响归因未通过，不作本项前置也不得随本项放行。

## RP28.P03 — revise — A11

谁在跑 GC：cause→执行身份与重复触发

裁决：解析发射 cause 与多次 GC attempt 是可用事实；但 Background cause 就把 Running 从应用关键帧成本排除不成立。递归分析到真正阻塞目标的 daemon 时，background collector 仍可能是关键依赖。cause 是触发语义，不替代目标依赖/责任证明。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：应用 WaitForGcToComplete 等待正在跑的 Background GC，递归进入 HeapTaskDaemon；将该 Running 一律排除会丢失已证责任。反过来同时间背景 GC、应用独立运行时也不能全算影响。

生产消费者：native/analysis_evidence.cpp::gc_kind；native/mechanism_investigation.cpp::gc；native/unit_investigation.cpp::dependency investigations。

独立正向实例（待原生验收）：Alloc cause 在实际分配线程同步执行，保留 source_call 与GC attempt；是否阻塞关键路径另查既有责任关系。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/heap.cc:[1978, 2031] (blob dcb25a08d72c477a892a49f1dbab09661d58b2ed)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/heap.cc:[3686, 3731] (blob dcb25a08d72c477a892a49f1dbab09661d58b2ed)

后续：R2 分触发原因、执行线程角色、等待者/被等周期与责任路径，保留原始 attempt/source_call 身份；Background 只描述 cause，是否关键由现有显式依赖裁定。

## RP28.P04 — revise — A11

runtime/stop_the_world 的 L2 适配器

裁决：调度状态在 STW 两端发生跳变，仍不是运行时挂起身份/等待原因证明。GC 发射线程自身也不会因自己发出的 SuspendAll 被暂停；把同发射线程标 gc_stw_same_thread 的 affected_tid 会把收集器工作与受害者混淆。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：线程恰好因 IO/条件变量在同一时间睡眠/唤醒，或者 collector 在 W 内持续 Running；两者都满足某些边界/同 tid 条件，却不能写 waiting_thread_id+relationship.kind=gc_pause。

生产消费者：native/unit_lifecycle_facts.cpp::query_bounded；native/unit_supplementary_explanations.cpp::runtime dependency consumer。

独立正向实例（待原生验收）：只有真正运行时同周期挂起/恢复身份和目标线程状态证据完整，才可考虑 affected_tid；仅同tid或调度边界对齐保持未证。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/thread_list.cc:[867, 955] (blob 60e3d727f3202b77dbd9b33c32f981b1c8d9077b)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/gc/collector/garbage_collector.cc:[415, 438] (blob 14556c5a27df7d2d9b0da6a7fc2e55a295f46fb7)

后续：R2 给出真正 mutator/runtime-state/同周期 suspend 等身份发射器和现有消费者要求；无该证据只传 P02 全局暂停窗口事实，不填 affected_tids、不生成依赖边。

## RP28.P05 — revise — A11

OH ArkTS GC 与等待标记

裁决：OH FullGC 结构化名字和 WaitGCFinished 源码可核，但 IsInBackground 是 heap 当前前后台状态，GCReason 是另一个字段；IsInBackground1 不能推出 background 触发，更不能与用户操作触发互斥。采集阈值已知也不足以由无 FullGC 推出无其他 collector/无 GC。

准入范围：本版本不准入实现，保留已有成果，按下项定向修改/补证。

独立反例：应用处于后台时仍可因 ALLOCATION_FAILED/显式请求 GC；名字同时包含 IsInBackground1 和独立 GCReason。CMC/其他 collector/缺 tag/截断仍会缺该点。

生产消费者：native/analysis_evidence.cpp::gc_kind/EvidencePacket::build；native/unit_supplementary_explanations.cpp。

独立正向实例（待原生验收）：FullGC::RunPhases;GCReason<n>;IsInBackground1：分别保存原因值与后台状态，不能推两者互斥。

原文依据：35b51e259efb5e5e6f762250c7add4941ceae757:ecmascript/mem/full_gc.cpp:[30, 52] (blob 0d259170c7c3d94ae283fb4995a2cf0994a7c5f7)；35b51e259efb5e5e6f762250c7add4941ceae757:ecmascript/mem/heap.cpp:[1266, 1320] (blob 93e332b1108d339b8edc20ad43950548e82c4442)；35b51e259efb5e5e6f762250c7add4941ceae757:ecmascript/mem/heap.cpp:[375, 397] (blob 93e332b1108d339b8edc20ad43950548e82c4442)

后续：R2 独立保留 gc_reason/process_background_state/敏感状态，逐字段绑定实际 enum 版本；缺失/截断 unknown。补 CMC/非 FullGC 发射覆盖前不得形成负向 GC 完整检查。

## RP28.P06 — accepted — A11

JIT 观测边界与 TrimMaps 不可观测

裁决：固定 JitCompiler::CompileMethod 的确发真实三段名，现有 supplementary 正则匹配裸 JitCompiler/CompileMethod 而漏该名字；public_mechanisms 已有正确组合点可复用。TrimMaps 仍在外层 JIT 切片内，不能称不在已测成本里。

准入范围：准入 JIT compiling <method> (kind=...) from <dex> 的同线程/完整切片/Running 规则一致化；TrimMaps 没有独立 atrace，不单建 TrimMaps 根因。

独立反例：JIT 编译失败仍发切片；method/dex 名含空格；后台非依赖 JIT 不计目标帧影响。外层 Running 包含整理，不能把它称纯机器码生成成本。

生产消费者：native/public_mechanisms.cpp::art_jit_execution；native/unit_supplementary_explanations.cpp::work_rules；native/unit_investigation.cpp。

独立正向实例（待原生验收）：完整 JIT compiling method (kind=1) from dex，目标同线程 Running8ms：归并为一条JIT执行事实，包含外层TrimMaps成本但无独立TrimMaps结论。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:compiler/jit/jit_compiler.cc:[176, 222] (blob 4ae3cd1f88b605012d49fabc87e1e17bbe1b4663)

后续：A11 对齐同一个名字识别/测量组合，避免复制两套规则；新旧输出差异作为有意修复单列，保留原首因并独立实际原生验收。

## RP28.P07 — accepted — A11

类加载观测边界

裁决：DefineClass 的 descriptor 切片位于 CanLoadClasses 提前返回之后，AppImage:Updating 包含失败分支。裸 ClassLoader.loadClass/dex2oat 不足以当该版本 ART 点位，粗阶段不能代替有效类/loader/dex 身份。

准入范围：仅准入 class-load 发射语义分层、AppImage 粗阶段和描述符形式的低层事实边界；描述符/名字匹配本身不产根因，不全称排除其他合法符号型采集。

独立反例：dex-cache 命中无 DefineClass marker；业务自定义名也可能长得像类描述符；采样符号和 B/E 生产者类型不同，不可混用或静默删除合法既有证据。

生产消费者：native/public_mechanisms.cpp::art_app_image_update_cpu；native/unit_supplementary_explanations.cpp::class_loading；native/analysis_evidence.cpp。

独立正向实例（待原生验收）：完整 AppImage:Updating 中 Running7ms、最终返回false：保留7ms粗阶段观察，不宣称加载成功；descriptor仅作低层事实。

原文依据：ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/class_linker.cc:[1753, 1775] (blob b14eaae51b6df81d003f62157dcf868005e261a7)；ed6c006bd06ae060bd9698fd2cb25c4865512ec3:runtime/class_linker.cc:[3565, 3586] (blob b14eaae51b6df81d003f62157dcf868005e261a7)

后续：A11 复用 producer-name/观测类型门，追加事实边界；若收紧现行 class_loading 规则，另列业务变化、保持冻结基线并做旧输入分类对照。

## 实际检查与保留边界

- 27 个 proposal_key 与四份作者 JSON 精确集合一致，无重复/漏项；MD/JSON 的裁决从同一显式记录生成。

- 作者 8 文件 SHA、第一阶段正文与来源快照摘要保持不变；当前生产 9 文件只读快照逐字节核对。

- 固定原文正文按 Git blob 格式计算 SHA1，Git commit:path 批量返回的 blob 或固定 commit 官方 URL 与声明 blob/SHA256 相互校验；失败探测单列，不升级为成功。

- 只读源码/反例检查不是 C++ 行为测试：未构建、未调用原生、未跑 Trace、未发布、未验证收益。

- 后续 R2 由领航调度，研究者与审查者继续分离；本会话不写作者提案、产品、知识表、台账或其他交接。

