# RG8：业务生命周期与操作响应独立审查

独立先验已在读取作者提案前封存于 `outputs/sprint-20261018-rg8/auto-review/phase1.md`；原文重新核验与 417 个生产文件只读快照同目录。先验内容、SHA 与收件状态见后续 JSON。RP29/RP30 尚未收到，保持用户手动首轮待收；先滚动审 RP31/RP32，不将缺件算失败或代做。

accepted 仅表示限定研究准入，不代表代码实现、实际原生路径验证、发布或收益。当前审查只写 RG8 独占文件，不修改作者、源码、知识、台账、冻结输出或其他交接。

## 逐项裁决（修订 1）

已收 RP31/RP32 共12项：4 accepted、6 revise、2 needs_evidence、0 rejected。两份作者产物均修订1，双产物摘要与JSON逐项绑定；RP29/RP30保持首轮手动待收。

固定原文：14条引用/13份去重正文全部重新计算Git blob及SHA并核commit:path，另先验5份和ActivityThread原文已核。设备irq原文未提供；官方[Perfetto clock文档](https://perfetto.dev/docs/concepts/clock-sync)仅支撑时钟域语义，不证明设备映射。作者RP31多条exact_excerpt实际为说明文字，本审查保留该缺陷记录，没有重写作者；下述准入依独立核验的实际原文与现有生产实现，不能把元数据核验替代正文。

| 提案 | 裁决 | 唯一实现owner | 准入或返修重点 |
|---|---|---|---|
| RP31.P01 | accepted | A06 | 仅复用现有 scenario_evidence 的 task_lifecycles/async_observations/records/endpoint_pairs/audit 观测和限制；不新增第二套身份/生命周期规则。 |
| RP31.P02 | accepted | A06 | 仅准入 FFRT wake为观测上下文、不能当ready/enqueue/terminal的既有边界及复用记录；不新增队列延迟规则。 |
| RP31.P03 | revise | A06 | Choreographer mFrameScheduled只是是否已安排一个帧调度机会，doCallbacks:1136–1184可运行多个不同action/token回调；vsyncId不是业务request/content generation。unit_continuation generation是PerfSage预算续查代次，不能证明应用目标过期。UITaskScheduler按dirty node安排必要layout，不发应用请求替代/消费者终止事实。 |
| RP31.P04 | revise | A03 | unit_frame_matching.cpp:255–273只把Activity*作为匹配特征，事件不含Activity/window实例；没有Stop→所有后帧应排除的规则。ActivityThread.java:5962–6078对指定ActivityClientRecord stop、单独updateVisibility，之后仍执行QueuedWork.waitToFinish。一个Activity Stop不证明同进程其他窗口、转场/已提交帧或必要工作不属于已授权操作。 |
| RP31.P05 | needs_evidence | A10 | 当前analysis_evidence.cpp确实按同CPU/目标Running/scope交集统计interrupt，coverage完整度另列；decision_projection阈值存在，复用即可。作者没有固定设备irq原文/handler映射，不能把“唯一缺口”当完整调查，也没有量化新增逐行字段驻留。中断分支与数据接入应交A10，不以RP31主题owner接管fact_store。 |
| RP31.P06 | needs_evidence | A06 | 现有async解码确实只保留pid/name/signed cookie和端点观察，不产生alarm/job/subscription业务身份。HiTrace原文已独立核，但通知/作业/订阅producer原文未提供。保留缺口合理，尚不能变成机制实现。 |
| RP32.F01 | revise | A11 | 沿trace显式objective、缺省不补字段、使用既有operation identity方向正确；但revision=interaction-scope-ref/1只是schema，不绑定已授权操作目录/测量修订。operation_id包含用例执行等业务坐标，仍可在操作时间/目标被修订后保持同字符串。仅source_id+operation_id查当前inventory可能静默换scope，且当前unit_operation inventory在plan_comparisons生成，输入授权与持久引用不能猜。 |
| RP32.F02 | revise | A03 | 可复用input_delivery名字合法性并分离同步dispatch边界/eventTimeNanos时钟，但独一条同步mark在窗口内不证明该事件触发授权操作。作者对InputEventAssigner.java:31–42第一序列误读：DOWN→VSYNC1→MOVE1→MOVE2→VSYNC2中VSYNC2归MOVE2；只有第二序列在首vsync前的MOVE1/2未归帧。ViewRootImpl同步deliver与异步finishInputEvent也不是同一个处理完成边界。 |
| RP32.F03 | revise | A11 | 当前FramePresentationIndex::validate即使presentation_claim=true仍保留target_validation=operation_target_visibility_unresolved，证明图形层呈现不等于本次操作目标可见。D7将同进程唯一无目标关联帧或最后任意事实算lower_bound不成立；任意后续后台事实可以远晚于真实反馈。Fence等待结束至多是成功同fence signal的上界，不能作为同一有序“强弱阶梯”的精确present时间。 |
| RP32.F04 | accepted | A11 | 仅准入同源/同执行/同clock的必要隔离门，以及既有Unix操作边界换算与uncertainty审计的复用；不声称这些条件单独足以得到响应。 |
| RP32.M01 | revise | A11 | 附加interaction-latency/1结果族、原根因不变和未知不填零方向可复用；当前合成继承F03伪下界。D8“至少一个measured且零anomaly”也不能证明整个窗无jank，窗口还可有unmeasured/未枚举。把多scope独立响应延迟按时间并集去重会混同独立请求；只能对同work贡献聚合去重。D4同线程返回/任意IPC reply缺request-result语义不能称result_ready。 |
| RP32.O01 | accepted | A05 | 仅准入现有input_critical_path配方的正确性门和待证动作条件复用；端点/具体段/必要与附属义务未证明时不晋级，收益留空。 |

### RP31.P01 · accepted · A06

public_lifecycle.cpp:232–283 已用(pid,process_incarnation,gid)和唯一 submission/非重叠 run建立任务观测；unit_lifecycle_facts.cpp:213–254 保留 readiness/completion=unobserved、causal_claim=false，frame_work_facts 真实透传。六份固定原文已重新核正文与commit:path。作者把完整D12目标/消费者/队列代次也视为已取得并不成立，准入仅是已有局部事实复用。

限定接收：仅复用现有 scenario_evidence 的 task_lifecycles/async_observations/records/endpoint_pairs/audit 观测和限制；不新增第二套身份/生命周期规则。

不准入：不承认共同WorkEvidence全部字段已实现；不把source-local public-ffrt:N跨源当永久任务身份；不授权新根因、无消费者/已过期判断；不将原文中的S/F变成函数根因。

反例：同gid跨进程/代次不能合并；原始S/F缺epoch不能自补。；没有订阅、目标代次和队列transition不代表它们不存在。

实际消费/拟接线：native/public_lifecycle.cpp::task_context construction；native/unit_lifecycle_facts.cpp::LifecycleFactsSource::query；native/unit_frame_work_facts.cpp::frame_work_facts；native/unit_supplementary_explanations.cpp::scenario detail consumers

缺口：完整目标/消费者/队列代次不是既有ABI输出；新消费者须保存source与执行引用。

### RP31.P02 · accepted · A06

FFRT co_routine.cpp:494–501 fast-path跳过本次状态迁移；550–565先FFRT_WAKE_TRACER再Ready/TransferTask。task_base.h:136说明gid在进程内唯一。现有C++对此显式保留unobserved。作者“fast path任务从未入队”不能泛化：本次恢复不迁移不证明任务一生从未入队。

限定接收：仅准入 FFRT wake为观测上下文、不能当ready/enqueue/terminal的既有边界及复用记录；不新增队列延迟规则。

不准入：不把wake→execute或submission→execute叫纯排队，不把run片段结束叫任务terminal；不将fast-path等同从未提交/从未入队。

反例：原先已提交/排过队的协程本次fast-resume无需再次入队。；两个wake保留count和缺唯一wake，不任选一个。

实际消费/拟接线：native/public_lifecycle.cpp:259–281；native/unit_lifecycle_facts.cpp:213–254

缺口：真实ready/enqueue/消费/terminal未生产；若要积压需新事实合同。

### RP31.P03 · revise · A06

Choreographer mFrameScheduled只是是否已安排一个帧调度机会，doCallbacks:1136–1184可运行多个不同action/token回调；vsyncId不是业务request/content generation。unit_continuation generation是PerfSage预算续查代次，不能证明应用目标过期。UITaskScheduler按dirty node安排必要layout，不发应用请求替代/消费者终止事实。

不准入：不准按mFrameScheduled/vsync或续查generation造replacement_ref、旧工作可移除、可省时长/延迟收益。

反例：同一个vsync内多个不同消费者回调均必需；更新输入存在但旧结果仍被共享消费者使用。；取消后还须Buffer/Fence归还、持久化、注销或错误通知。

实际消费/拟接线：native/unit_lifecycle_facts.cpp（未来新增关系生产需合同）；native/unit_optimization_advisor.cpp（未来动作消费者）；native/unit_work_evidence.cpp（当前目标/代次未知）

缺口：request/target生命周期及有效内容代次producer；替代/取消实际生效、安全点、订阅/消费者和必要收尾证明

最小二次问题：只围绕固定Choreographer.java:842–844/1128–1184/1592–1655及OH ui_task_scheduler.cpp:129–155/229–246，区分帧调度合并与业务generation；给出真正生成请求代次/替代/消费者事实的固定producer。若无则只交候选与精确缺口。至少验证同vsync多必需callback、已出队后取消、旧代仍有消费者、必要收尾四反例。

### RP31.P04 · revise · A03

unit_frame_matching.cpp:255–273只把Activity*作为匹配特征，事件不含Activity/window实例；没有Stop→所有后帧应排除的规则。ActivityThread.java:5962–6078对指定ActivityClientRecord stop、单独updateVisibility，之后仍执行QueuedWork.waitToFinish。一个Activity Stop不证明同进程其他窗口、转场/已提交帧或必要工作不属于已授权操作。

不准入：不以Stop/Resume名称重写已授权操作窗口；不对所有帧或同进程其他Activity全量排除；Pause不等于不可见。

反例：同进程A Stop、B继续显示和响应；只有无token的ActivityStop无法区分。；Stop后必要持久化/已提交Buffer呈现仍可发生。

实际消费/拟接线：native/unit_frame_matching.cpp::annotate_events；native/unit_operations.cpp::build_operation_inventory

缺口：Activity/window/target生命周期身份与可见性；操作显式授权边界

最小二次问题：固定ActivityThread.java:5962–6078和当前annotate_events，去掉Stop后全排除。以真实Activity/window token及consumer/operation scope为条件，说明同进程双Activity、转场在途帧、Pause仍可见、必要收尾怎样保持未知或有效。仅时间同点重复不能代替全实例歧义处理。

### RP31.P05 · needs_evidence · A10

当前analysis_evidence.cpp确实按同CPU/目标Running/scope交集统计interrupt，coverage完整度另列；decision_projection阈值存在，复用即可。作者没有固定设备irq原文/handler映射，不能把“唯一缺口”当完整调查，也没有量化新增逐行字段驻留。中断分支与数据接入应交A10，不以RP31主题owner接管fact_store。

不准入：不准自动关中断/绑核；不按vector名称推设备责任或只以delta>0证明可优化；不宣称新增字段无驻留成本。

反例：同vector可由不同设备/handler共享；软中断嵌套、丢entry/exit或不完整采集使精确贡献未知。；必须触发的tick/IPI和唤醒链不等于可安全合并/降频。

实际消费/拟接线：native/fact_store.cpp::interrupt_intervals producer；native/analysis_evidence.cpp:238–265/679–700；native/decision_projection.cpp::perfsage_running_branch；native/unit_sources.cpp::interrupt_payload export capability

缺口：固定kernel commit:path/tracepoint字段；handler/device映射与捕获完整性；必要触发约束、真实动作位置/验证和按行字节成本

最小二次问题：补固定irq/softirq/ipi发射源及同vector多handler/丢端点反例；列出现有完整/partial覆盖分别允许的观测与动作，不改旧阈值；说明解析、事实持久化/版本、A10消费与内存上限。

### RP31.P06 · needs_evidence · A06

现有async解码确实只保留pid/name/signed cookie和端点观察，不产生alarm/job/subscription业务身份。HiTrace原文已独立核，但通知/作业/订阅producer原文未提供。保留缺口合理，尚不能变成机制实现。

不准入：不按marker名称或cookie猜业务id；取消事件存在本身也不证明过期或无消费者；缺F端点不等于取消。

反例：订阅取消后必须投递终止通知；共享job仍有另一个消费者；采集裁剪导致F缺失。

实际消费/拟接线：native/public_lifecycle.cpp::decode_endpoint；native/unit_lifecycle_facts.cpp::async_observations

缺口：alarm/job/notification/work固定发射源；执行/请求代次、订阅和消费者集合完整性；取消生效与必要收尾事实

最小二次问题：只补该业务身份producer的固定commit:path/字段、作用域与采集覆盖，不再重做HiTrace格式；明确取消请求≠生效，subscriber身份可得≠消费者全集已证空。

### RP32.F01 · revise · A11

沿trace显式objective、缺省不补字段、使用既有operation identity方向正确；但revision=interaction-scope-ref/1只是schema，不绑定已授权操作目录/测量修订。operation_id包含用例执行等业务坐标，仍可在操作时间/目标被修订后保持同字符串。仅source_id+operation_id查当前inventory可能静默换scope，且当前unit_operation inventory在plan_comparisons生成，输入授权与持久引用不能猜。

不准入：不按名称/最近操作/末条日志兜底，不把静态schema当scope revision；不在未对齐U-RESPONSE时宣布该编码已可生产调用。

反例：同source内业务operation key相同但目录修订把边界20–40改为60–100，旧确认ref不得选择新窗。；同操作身份存在冲突窗口时必须歧义，不能只按map覆盖。

实际消费/拟接线：native/analysis_unit.cpp::validate_request/execute_unit；native/unit_operations.cpp::operation_identity/build_operation_inventory；src/perfsage/vnext/native_execution.py::unit request assembly；src/perfsage/vnext/run_identity.py；src/perfsage/workbench/contracts.py

缺口：canonical scope revision/授权引用编码及恢复绑定U-RESPONSE；R14/A11、C12/A13、N02/A02、P01/A07各自生产/消费位置

最小二次问题：保留kind=trace旧默认，给出绑定冻结manifest/source身份及真实operation scope修订的引用；schema revision与业务revision分字段。说明已授权冻结引用如何从提交进入native并保存/恢复；缺/冲突/陈旧拒绝或局部未知。只由A11主合同，A13准入、A02保存、A07报告，公共头注册交A01；不新增任务类型。

### RP32.F02 · revise · A03

可复用input_delivery名字合法性并分离同步dispatch边界/eventTimeNanos时钟，但独一条同步mark在窗口内不证明该事件触发授权操作。作者对InputEventAssigner.java:31–42第一序列误读：DOWN→VSYNC1→MOVE1→MOVE2→VSYNC2中VSYNC2归MOVE2；只有第二序列在首vsync前的MOVE1/2未归帧。ViewRootImpl同步deliver与异步finishInputEvent也不是同一个处理完成边界。

不准入：不以时间唯一性、应用名子串、同进程或随机input id单独证明operation trigger/input→frame；不将同步span end当异步输入完成或可见。

反例：两个手势在同scope、只有一个被采集，唯一mark仍可能不是请求；同id跨生命周期冲突。；固定源码第一序列MOVE2明确归VSYNC2；第二序列MOVE1/2不归任何帧。

实际消费/拟接线：native/aosp_markers.h::input_delivery；native/unit_frame_matching.cpp::annotate_events；native/unit_sources.cpp::import_frame_timeline_rows；native/unit_lifecycle_facts.cpp（相关观察）

缺口：输入/operation/目标真实关联与捕获覆盖；FrameInfo INPUT_EVENT_ID实际导出尚缺；MONOTONIC→trace clock映射仅在真的提供时可用

最小二次问题：逐行重核InputEventAssigner.java:23–84和ViewRootImpl.java:10468–10572，更正两序列；分别输出同步dispatch/异步finish/显式operation trigger。给出唯一但无关mark、丢失其他input、重复id、同线程后台事件四反例；先复用RP01输入事实，不能重建另一套帧归属。

### RP32.F03 · revise · A11

当前FramePresentationIndex::validate即使presentation_claim=true仍保留target_validation=operation_target_visibility_unresolved，证明图形层呈现不等于本次操作目标可见。D7将同进程唯一无目标关联帧或最后任意事实算lower_bound不成立；任意后续后台事实可以远晚于真实反馈。Fence等待结束至多是成功同fence signal的上界，不能作为同一有序“强弱阶梯”的精确present时间。

不准入：不输出弱关联响应下界，不用last_observed_evidence_ns替代缺终点，不将present/等待/提交统一成同种延迟。

反例：响应20ms已显示但未采集，唯一无关视频帧100ms：声称响应>=100ms为假。；真实响应30ms、后台IPC900ms结束：last observed lower bound=900ms为假。；fence signal40ms、等待返回60ms：返回不是40ms实际信号，也不能当精确反馈时间。

实际消费/拟接线：native/unit_presentation.cpp::FramePresentationIndex::validate；native/unit_scopes.cpp::presentation boundary/startup endpoint producers；native/unit_window_submission.cpp::target supply gaps

缺口：操作目标内容/层/输入到实际呈现的同实例关系；有方向的因果后继证明才允许下界；成功wait及同fence关联证明，物理可见性仍独立未知

最小二次问题：重写D6/D7/F03-N1/N5：无真实目标关联则latency=null，只记录candidate或observed span。给下界必须证明目标反馈在该事实之后（同request的必要依赖或明确pending且覆盖完整），不能靠时间次序。分别保留submission/draw/signal/wait-return bound与实际present字段和反例，不排序替代。

### RP32.F04 · accepted · A11

unit_operations.cpp:24–71只对Unix边界要求aligned并沿现有规则扣结束不确定度；trace域值本身无需wall-clock对齐。FramePresentation要求perfetto_trace_time，原始eventTimeNano另外成域。官方Perfetto时钟文档说明显式clock graph，不授权跨采集同名时钟相减。F04的同source⇒observed须收窄为必要条件，与F03目标证据共同检查。

限定接收：仅准入同源/同执行/同clock的必要隔离门，以及既有Unix操作边界换算与uncertainty审计的复用；不声称这些条件单独足以得到响应。

不准入：不拒绝没有wall-clock映射但同一已知trace域的合法输入；不因同source/同名clock就关联不同请求；不将当前固定换算策略改成新时钟算法。

反例：同source内两个无关请求仍不能拼链；两采集同名Trace时间不是同轴。；同源trace timestamp合法且无Unix输入时，缺北京时间锚点不应废除区间。

实际消费/拟接线：native/unit_operations.cpp::normalized_bound_ns；native/unit_clock.cpp::clock alignment producer；native/unit_presentation.cpp::FramePresentationIndex；native/unit_sources.cpp::frame_timeline clock import

缺口：响应端点关系仍受F01/F03返修约束；实际设备clock/capture语义未知

### RP32.M01 · revise · A11

附加interaction-latency/1结果族、原根因不变和未知不填零方向可复用；当前合成继承F03伪下界。D8“至少一个measured且零anomaly”也不能证明整个窗无jank，窗口还可有unmeasured/未枚举。把多scope独立响应延迟按时间并集去重会混同独立请求；只能对同work贡献聚合去重。D4同线程返回/任意IPC reply缺request-result语义不能称result_ready。

不准入：不把部分测量当窗口正常，不因return/IPC回复存在就说业务结果就绪；不抹掉两个真实响应的独立延迟，不把processing到first owned frame gap叫已证关键等待。

反例：一个正常measured帧加一个unmeasured长帧不能输出no_jank_in_window。；触发后无关IPC先回复、真正结果仍在等待；同线程return后async工作继续。；两个独立响应都耗100ms且完全重叠，逐请求延迟各100ms，非删除一个。

实际消费/拟接线：native/analysis_unit.cpp::result projection；native/unit_work_evidence.cpp::population coverage；native/unit_lifecycle_facts.cpp::await_result records；src/perfsage/vnext/operation_report.py（未来只读投影）

缺口：F01/F03修订合同；完整人口/测量覆盖与partial语义；result_ready的request/consumer语义；工作贡献去重与逐请求latency分母区分

最小二次问题：重写D3/D4/D7/D8和结果schema：迟到/缺失端点null；完整eligible/measured/unknown/omitted证据不足不得窗口正常；result_ready须绑定同request必要结果。独立latency逐请求保留，只有汇总同work贡献才并集。给明确上下界方向及旧根因/统计不变测试，native计算、Python保存/报告。

### RP32.O01 · accepted · A05

unit_optimization_knowledge.cpp:214–223已明确同事件/请求真实消费者、必要内容/附属义务、部分交付正确性及网络等待非客户端全可省；advisor现有eligible/evidence gate不接模型自由根因。本提案可以作为S03条件要求复用，无需发明模板/根因或自动应用修改。现有advisor尚未消费interaction_latency，新接线仍需U-OPPORTUNITY/R14具体输入。

限定接收：仅准入现有input_critical_path配方的正确性门和待证动作条件复用；端点/具体段/必要与附属义务未证明时不晋级，收益留空。

不准入：不因研究accepted就称ready/implemented，不按函数名或父区间影响冒充收益；不伪造diagnosis/finding来满足advisor；端点缺失只限制本响应动作，不反过来抹掉独立已证事实。

反例：完整结果本就是业务目标或顺序/持久性要求，不能拆首内容。；两个动作去除同一段工作不能相加收益。

实际消费/拟接线：native/unit_optimization_knowledge.cpp::input_critical_path；native/unit_optimization_advisor.cpp::eligible/evidence_for/advise；native/unit_optimization_evidence.cpp（实际语义门）

缺口：R14实际响应段/范围引用消费者合同；实际可控修改位置、前像、验证/回滚和业务必要性

## 接线与边界

沿现有 trace 增加显式 objective/已授权scope引用是待实施合同，不是当前能力。R14/A11牵头原生合同/响应结果，C12/A13准入助手、N02/A02请求保存恢复、P01/A07表单报告；A03只接共享输入/操作范围事实，A06接生命周期/过期候选，A10负责中断计算事实，A05负责动作门。公共头/注册归A01。没有新增任务类型、在线LLM根因路径或Python求解器，没有接管RS2。研究收件/本文生成不等于以上代码已接线。

已有public lifecycle及clock/input recipe子集只登记复用，不能重复实现；跨范围缺consumer/generation/target证据仍未知，不能以另一个机制支持判本机制已排除。RP31/RP32均未运行原生、未读取Trace、未做工程/业务验收、未发布，无收益数据。原首根因、统计和冻结输出未改。

## 实际检查与产物

只读检查覆盖作者绑定、固定原文、逐项完整性、单owner、源快照不变性与JSON/Markdown裁决一致。运行命令：`runtime/venv/Scripts/python.exe outputs/sprint-20261018-rg8/auto-review/prepare_phase1.py`、`verify_sources.py`、`write_review.py`、`check_review.py`。最后检查收据见 `outputs/sprint-20261018-rg8/auto-review/final-check.json`。这不是原生行为测试，也没有构建或加载旧/新DLL。

## 2026-10-18 RG8 补全复核：作者提案读取前的独立判断

本轮在既有 RG8.md/JSON 后追加，不改既有裁决。读取既有内容前，路径检索已意外显示旧 RG8 的若干摘要，故不声称对旧裁决完全盲审；本轮尚未打开 RP29–RP32 作者产物。以下结论依据 R00 问题包、原始公开源码及当前工作树独立形成，后续不按作者结论重写。

已完整读取 AGENTS.md、统一产物合同、priority-and-depth.md、D12–D16；调用 research_pool.dispatch_view 分别核对 R00-RP29/30/31/32。当前工作树有大量既有修改，只读。用户本次指定三类目标，故审查保留 interaction_latency 的研究判断；不恢复文档中暂停的 R14 实现/验收。

1. RP29：R00 的 decoder-identity 不能继续笼统标为未实现。当前 native/unit_image_solution.cpp 的 bind_decode/decoder_target/decoder_reuse 已核绑定 JNI 调用、实际像素和同代次键；新增提案应区分复用既有实现与仍缺消费者/纹理/readback/媒体覆盖。AOSP base 99b01a65cc4c104933788b3143285ab6bae65827，libs/hwui/jni/ImageDecoder.cpp（blob 90fd3d87cba7f2a256bc3a56bef2b28b82a5bb83）:258 的 ATRACE_CALL 和 :357–358 的 Decoding 尺寸/具体 decode 是已核发射条件；尺寸不能替代资源身份、业务使用或目标像素。CanvasContext.cpp（blob d5ac99389d877f4b6742e6cbfbcdcdf68dbbeebc）:545–572 可绕过 UI 重绘续帧，:566–569 用 mGenerationID 校验延时任务。正常动画和低帧率内容不是重复浪费。TextureView.java:927–930 回调只有 updateLayer/invalidate，不能作为实际显示终点。媒体 releaseOutputBuffer(render=true)、普通 Surface 提交与可见呈现分开。
2. RP30：native/unit_supplementary_explanations.cpp:2870–2893 已有 JSON/序列化/压缩/加密/排序/分配规则；native/unit_optimization_knowledge.cpp 有 database_plan、transaction_scope、allocation_lifetime。名称命中和 Running 只支持实际一级工作解释，不能据此承诺缓存、换算法或移动线程的收益。还需输入/工作量、有效输出、调用点、事务/安全/排序约束以及消费者。固定 AOSP SQLiteConnection.java 的 executeForCursorWindow:1023 起经 acquirePreparedStatement、绑定和取消路径执行；OperationLog:1697–1700 仅在 TRACE_TAG_DATABASE 启用时发 asyncTraceBegin，:1789–1792 配对结束。async span 不能直接作为同步栈/CPU 成本，SQL 发生不证明缺索引。
3. RP31：固定 Handler.java（blob eaecd34b9d75850f183e646e89e9e606f831cc08）:774–790，executeOrSendMessage 同 Looper 直接 dispatch，否则 enqueue；msg.target 与异步标记参与入队，不能所有事件一概要求排队。:745–748 明确 front-of-queue 可破坏公平/顺序。固定提交下 core/java/android/os/MessageQueue.java 路径不存在，后续必须核实际 legacy/新实现变体，不能凭常见路径固定证据。通知/订阅/旧任务需真实 owner、实例、目标代次、取消确认及仍存消费者；清理、持久化、必须有序副作用反驳“过期即可删”。中断只是 R00 已知缺口之一，不代表本题全覆盖。
4. RP32：finish/回调返回/请求就绪/提交/呈现分别建边；跨采集即使业务相同也不能当同次物理执行。native/unit_work_evidence.cpp:101–115 明确保留 source-local 身份，clock_alignment、consumer/target/generation 多为 null；不能将这些缺失补造为已验证链。native/unit_scopes.cpp 已有启动端点的 not_observed/response_ns=null，缺反馈终点只能给有依据的已观测区间；只有能证明目标在观测截止仍未满足才给响应下界，不能拿最后日志或任意窗口末尾替代。启动首帧与业务反馈可见也不互换。

确定性接入门槛：沿已有共享 C++ 查询/规则/建议组合点，Python 仅装配与投影；每个新规则需相同身份的正例、错代次/时间近邻/必要工作反例、缺事实/版本不适用、预算和取消测试。已有一级解释不得重复实现，新增机制、候选或 L2 方案分别登记。源码可发生、本次已观测、推断、未知分开；未读取真实 Trace，不声称本次发生或实测收益。

以上原始文件通过固定本地公开镜像 git show 和公开源码缓存读取，未联网、未访问私有数据、未构建、未运行产品分析。本轮下一阶段才读取作者提案，逐 proposal_key 裁决；accepted 仅为限定研究准入，不是产品正确/发布批准。


### 滚动裁决 RP30.R04 · accepted（限定研究准入）

仅准入发射/符号/版本三组补证清单，复用 R00 缺口；不准入新规则或覆盖完成。依据 native/unit_supplementary_explanations.cpp:2870–2893、2923–2955 与 native/supplementary_work.cpp:73–91：名称分类依赖真实同步完整调用和状态交集。内联/混淆/未采集不能判没有执行，comparator 可见不证明排序全成本。长期不可得仅限制特定构建/采集能力，不能对所有版本断言 no_observable_rule。

即时交接条目位于 JSON append_only_rounds[0].reviews：知库 A17 登记细化缺口，绘研 A10 核发射/版本，开方 A05 保留条件不足。当前工具无跨聊天发送接口，状态 ready_for_handoff_transport_unavailable，尚未发送或收到确认，不代写 owner 文件。收益 null、未构建/原生验证/激活。


## RP29 滚动收件与限定准入（修订 3）

先前未收状态保留为历史。工作期间 RP29.json 到达，随后 RP29.md 到达，现按双产物 revision 1 绑定：MD SHA256 327d7549492a09e3093564e0728271b635434c5ced75a66a07a824ff650f4de2；JSON SHA256 3b444573f187cca35d0f4d9a4e77b6b5c3dcf16773b81c84c9edfccfc23acdc6。已独立读取原始 ImageDecoder/HardwareBitmapUploader/Readback/ShaderCache 控制流，不能把作者自报 implemented 当当前验收。

### RP29.E01.existing-image-capability.v1 · accepted · A10

准入：仅准入当前工作树已有 ImageDecoder 目标尺寸/相邻复用和 BitmapFactory 采样的复用证据；A17 可据此纠正 K01 陈旧 note。

依据：unit_image_solution.cpp::bind_decode/decoder_target/decoder_reuse/prepare_image_change 已核；unit_resource_solution.cpp::prepare_resource_change 实际分发 image_target_size，unit_optimization_evidence.cpp 核构建/intent/源码前像。JNI :258,:357 和 hwui/ImageDecoder.h:54-56 支撑输出像素语义。

不准入：不证明目标设备已部署、这次发生或历史测试当前仍通过；不关闭整个 decoder-identity/texture/readback 缺口；不准入 F01/F02/F03。

反例：同名不同内容/配置不能复用。；输出像素不是 codec 采样像素，像素比不是 CPU 收益。

缺口/去重：设备构建映射与当前原生验证另行核对。；existing image_target_size + image-decode-reuse-contract/1。

### RP29.A01.readback-consumer-gate.v1 · accepted · A05

准入：仅准入既有 readback_defer 的消费者/必要目标/不立即 join/错误取消资源义务门及缺证停止；仍为 L1 条件材料。

依据：Readback.cpp:58-100 在获取/校验源后才等待 Fence，错误或超时提前返回；RenderProxy 调度与应用消费者分别核；unit_optimization_knowledge.cpp::readback_defer 已有必要/附属义务，unit_resource_solution.cpp 目前无对应 L2 分发。

不准入：不准入 graphics-readback-defer-contract/1 或 ready 实现，不认可 SourceSnapshotVerifier 只能验证单行的笼统断言（现有调用为 verify_block）；不自动新增预算维度。

反例：截图/保存就是用户目标时不可移出。；后台化后立即 join 不缩短目标链。；sync_wait 可以源无效/超时且没有像素输出。

缺口/去重：真实消费者、所需输出、源帧生命周期、合法动作前后控制流及回退。；existing readback_defer / GAP.RP29.no-l2-texture-readback。

### RP29.M01.media-codec-coverage-declaration.v1 · accepted · A10

准入：仅准入当前媒体 codec 内部覆盖缺口及拒绝从 Java 提交推 codec 成本/呈现的边界；继续补固定 frameworks/av/OH media 来源。

依据：已核 MediaCodec 接口与 aosp-content-update-paths；releaseOutputBuffer(render=true) 只请求渲染，不证明显示。unit_content_paths.cpp::describe 仅给 production evidence，presentation_claim=false/target_validation=unresolved。

不准入：不把缺来源解释为设备不能观测；不认定全媒体已研究；不把排队提交和 codec 服务/硬件执行视为同段。

反例：切 Surface/重建 codec 不能按名称合并。；未采 video 不等于没发生视频工作。

缺口/去重：frameworks/av/OH media 精确版本、点位、实际 codec 与目标 Surface 代次映射。；R00 SRC-GAP.media / GAP.RP29.media-pipeline-coverage。

### RP29.W01.web-content-producer-only.v1 · accepted · A10

准入：仅准入框架内部未知时复用内容生产者事实和定向目标范围；与 RP08.P03 交知库按具体机制/缺条件合并。

依据：unit_content_paths.cpp::describe 已按真实提交分型而保留 presentation_claim=false；TextureView.java:927-930 的 updateLayer/invalidate 不证明宿主采样或显示；跨进程须按子 Surface/Layer 而非宿主 PID。

不准入：不准入“只能 Surface 输出”的全框架结论，不关闭内部网页研究；不使用纯 queue/EGL/通知串联无实际依赖的目标。

反例：宿主无 doFrame 而嵌入内容更新。；TextureView 输入已到而宿主输出未采样。

缺口/去重：Chromium/ArkWeb 固定版本、桥接/进程/目标 Surface 映射。；RP08.P03 / SRC-GAP.third-party-ui。

### RP29.X01.rejected-claims.v1 · accepted · A10

准入：仅准入八条禁止从名称推出主因/缓存未命中/纯 codec 像素/GPU 成本/编译/媒体执行的反例清单。

依据：HardwareBitmapUploader.cpp:188-225 混合 runSync 与 Fence 等待；Readback.cpp:93-100 可超时放弃；ShaderCache.cpp:106-107 是 load 发射，不证明编译；ImageDecoder.h:54-56 是最终输出尺寸。

不准入：不准入“本 pin 无任何框架编译点位，故只能应用/厂商自埋”的全仓/依赖结论；未核 Skia 等依赖时只能限制本次所审文件。名称仍须真实来源/同步完整性与实例核验。

反例：只有 ShaderCache::store 不证明编译。；只有 sync_wait 不证明 GPU 慢。；两次同名解码不证明相同有效输入。

缺口/去重：image_encode 发射器及未审依赖仍需固定原文。；既有优化 E/X 与 RP29.E01/RP29.A01 的限制，登记为反例不新增规则。

五条可用提案已即时形成 A17/A10/A05 交接条目（JSON append_only_rounds 修订3）；发送工具不可用，未发送/未获确认。准入仅复用、门禁或缺口/反例，不是新内核能力、工程验收或发布批准。


## 本轮其余逐项裁决（修订 4）

四组作者双产物已收到，逐 proposal_key 核齐。RP29 8、RP30 5、RP31 6、RP32 6，共25项。当前限定准入10、返修12、待证3、拒绝0。RP29.X01 是“拒绝错误断言”的提案，接受其反例清单不等于 decision=rejected。

顶层 JSON 的修订1收件/计数/裁决是历史，原样保留。新增内容在 append_only_rounds；按修订顺序以最后 proposal_key 组成当前视图，不把12条复核确认计成12个新增能力。

### RP29.F01.image-decoder-trace-identity.v1 · revise · A10

判断：原文 ID# 可提取来源/当时尺寸，但不能支持作者的 setter/完整输入身份结论。ImageDecoder.java:2117-2122 仅按 desired!=encoded 决定是否写 dw/dh；setter(原尺寸)同样不写。:1860-1865 先建立 ID# 再 computeDensity，:1949-1952 仍可改变目标。Markdown §5.3 的 bound_decode 包含 ID# 判定方向与 JSON/真实 Java→JNI 包含链相反。

原始依据：AOSP base@99b01a65cc4c104933788b3143285ab6bae65827 graphics/java/android/graphics/ImageDecoder.java blob 419929a390072169e3aa6c0b4167d54426d38a97:1179-1187,1857-1865,1905-1953,2109-2153；native/unit_image_solution.cpp::bind_decode；RP29.md §5.3 / RP29.json F01

反例：显式 setTargetSize(encoded_w,encoded_h) 无 dw/dh。；资源密度调整发生在 ID# 之后。；同 URI 内容变化/截断碰撞不等于同有效输入。；ID# 在 JNI 外层，不是 JNI 内层。

缺口：字段完整/来源完整/有效输入身份必须分开；没有资源代次仍 unknown。；≤192 字节必须计容器/字符串/多候选；取消与截断按现有预算。

返修/停止条件：纠正包含方向和“未设尺寸”表述，标明 pre_density 阶段。；补 setter=原尺寸、密度变化、截断同名/嵌套重入反例；共享严格 C++ 解析器并保留旧度量/统计。

重复/冲突：未另设重复实现；共享组合点和输出契约仍须遵守。

### RP29.F02.decoder-target-trace-crosscheck.v1 · revise · A05

判断：合同 target_width/height 是拟修改后的目标；trace dw/dh 是旧调用 listener 后的状态，不能要求两者相等。现有 decoder_target 支持 rewrite_literal_target_size，before 用实测旧输出、after 用更小的新目标，并由源码前像核验绑定。同一调用 dw=540×960 且输出相同，改为270×480 是该模板支持的合法方向；作者却一律拒绝。另继承 F01 的无 dw/dh/setter 和密度误读。

原始依据：native/unit_image_solution.cpp::decoder_target（rewrite_literal_target_size）；native/unit_optimization_evidence.cpp::OptimizationEvidence::resolve_checked / verify_block；ImageDecoder.java@99b01a65cc4c104933788b3143285ab6bae65827:1860-1865,2117-2122

反例：旧540×960→新270×480不等并不矛盾。；新目标等于当前输出已被旧门拒绝，不需要虚构收益=0测量。

缺口：明确 observed_desired_before、measured_output_before、proposed_target_after 三者与密度/裁剪关系。

返修/停止条件：按模板核旧前像/参数一致性，再核新目标合法性；不能用新旧尺寸不等作为拒绝条件。；不把“已设置”当已最优，收益保持未知；新拒绝条件属业务变化单列验收。

重复/冲突：未另设重复实现；共享组合点和输出契约仍须遵守。

### RP29.F03.texture-upload-caller-witness.v1 · revise · A10

判断：allocateHardwareBitmap 的调用侧准备可观测，但不能整段映射为现有 texture_upload。固定源码:448-465 包含格式判定、转换、分配和提前失败，:470 才上传；即使从未进入上传也会有外层段。当前 typed 标题为“纹理上传占用关键帧”，仅补 detail 不能消除错误分类。原文 Vulkan 的 ATRACE_CALL 位于 lambda(:247-248)，作者把函数名直接认定 onUploadHardwareBitmap 也需核宏展开。

原始依据：HardwareBitmapUploader.cpp@99b01a65cc4c104933788b3143285ab6bae65827 blob 236c3736816e0b5962294200b4e795110043d673:187-225,244-274,442-475；native/aosp_markers.h::work；native/unit_supplementary_explanations.cpp::definitions / aosp_work_candidates

反例：format.valid=false 或分配失败，无上传，仍有 allocate 段。；makeHwCompatible 的 CPU 不是纯上传。；仅上传线程活动不能按邻近拼到调用者。

缺口：真实跨线程请求/等待关系；pipeline 与业务实例；宏展开的实际发射名。

返修/停止条件：拆清准备事实与实际上传机制，不能用更宽外层段覆盖旧类型。；补格式/分配失败、同调用嵌套去重、错线程、Vulkan/GL、预算/取消；成本与等待分轴，不估 GPU 收益。

重复/冲突：未另设重复实现；共享组合点和输出契约仍须遵守。

### RP30.R01 · revise · A05

判断：补条件材料的方向合理，但 calls 是命中 marker 数，不是同有效输入的完整业务执行数。supplementary_work.cpp 的 markers.push_back(row[0]) 不按载荷/副作用/外内层去重；wrapper+递归、两个不同 payload、逐 token 或分块密码更新均可≥2且必要。统一 repeated_work 门也会漏掉只执行一次但算法/规模可优化的排序或压缩。

原始依据：native/supplementary_work.cpp:73-112（record/emit）；native/unit_supplementary_explanations.cpp::function_work_causes；native/unit_optimization_advisor.cpp::Diagnosis / gate；docs/architecture-v1/design-addendum.md（正确依据实际为 docs/agent-tasks/implementation-v2/design-addendum.md::D14,D15）

反例：一组输入对应 wrapper+inner 两条 marker。；两个输入各解析一次。；一次大排序仍可能有可实施算法优化。；加密分块多次 Update 保持必要流语义。

缺口：输入/对象/请求代次、完整执行边界、消费者、可省工作、具体可控位置；S01-S03缺全文/行号。

返修/停止条件：分开重复消除与必要工作成本优化，各用其事实门；没有身份只产定向补证，不因≥2生成重复动作。；为五类分别给正反例与真实原始输入→原生结果测试，不只手造 admitted diagnosis。

重复/冲突：复用既有 D14 同有效输入规则与 database_plan/allocation_lifetime，不另造同名重复判定

### RP30.R02 · revise · A10

判断：impact 是所有命中调用与状态交集的区间并集；calls 是命中 marker 数，分子去重而分母没有业务执行身份，不能直接命名为 unit_cost。逻辑反例已执行：单 marker[0,10) union=10、calls=1→10；同一工作增加内层[2,8)后 union仍10、calls=2→5，实际工作未改善。窗口裁剪还会混入不完整业务执行。

原始依据：native/supplementary_work.cpp::record / emit；native/unit_supplementary_explanations.cpp::function_work_causes；docs/agent-tasks/implementation-v2/design-addendum.md::D13

反例：嵌套 marker 使所谓单次成本减半。；相同业务执行被不同范围裁剪。；相同比值也可能同时改变规模和算法。

缺口：同质完整业务次数、inclusive/exclusive口径、规模/字节/元素、观测覆盖、来源与执行代次。

返修/停止条件：可保留原 calls 和 union impact 附加投影；只有独立执行计数与同口径成本成立才输出单位成本。；补嵌套/递归/裁剪/异负载/缺覆盖测试；未知值 null，不新增归因。

重复/冲突：与 RP16/M03 的次数-成本事实合同协同，不独立演进第二口径

### RP30.R03 · revise · A10

判断：共享 C++ 分类表可研究，但“结构重构输出等价”与“把 A 收紧到 B、减少 supports”互相冲突。当前 A 是 stack&&original.closed，B 使用 marker_complete/非栈/同线程条件；两个消费者的输入与语义不是天然同一数值。抽表不等于共享编译后的 regex；B 在每次 function_work_causes 中 patterns.emplace_back，不能承诺构造从26恒定降到13。新增低门槛诊断计数也是输出结构变化。

原始依据：native/analysis_evidence.cpp::supplementary_mask（70-86）及 stack&&original.closed 分支；native/unit_supplementary_explanations.cpp::function_work_causes（2915-2936）；native/unit_verdict_projection.cpp::append_supports；AGENTS.md::结构重构不改输出

反例：原始closed但裁剪完整度不同，两路支持结果可不同。；只搬字符串表仍各自构造regex。

缺口：逐路准入/计量/输出等价契约，低门槛计数单列结构需求，真实构造/驻留成本。

返修/停止条件：先仅共享原样元数据，保持各路准入/排序/预算；有意收紧另列业务提案和前后差异。；不重录冻结基线；用真实两入口及不完整/async/错线程反例验证替换性。

重复/冲突：未另设重复实现；共享组合点和输出契约仍须遵守。

### RP30.R05 · needs_evidence · A10

判断：S01-S03 只有固定 blob/短声明而无作者行号；本轮可独立核 commit:path 的三条 blob 身份，原文网页均读取失败，未确认完整发射控制流。crypto 的摘要/AEAD 无对应固定依赖源码。MD 还包含 Gson.fromJson/Moshi.adapter，而 JSON 没有这两项；adapter 创建不自动证明解析。旧 ID 不变的测试预期可直接反驳：原 JSON.parse[0,2)再命中新 JsonReader[3,7)后 json_parse union由2变6。新增同类符号不一定新增ID，而会改现有ID计量。

原始依据：native/unit_supplementary_explanations.cpp::work_rules / function_work_causes；native/analysis_evidence.cpp::supplementary_mask；RP30.md §7 R05 与 RP30.json::RP30.R05；AOSP base@99b01a65cc4c104933788b3143285ab6bae65827 JsonReader blob38439ca0b52f6387f0111c8254fd7ac6c455a67b / JsonWriter blob1075d4b028e3293b9de4b89e0d1b4b18f7bae3b3 / Parcel blob8a64dd67ace9f0ecb39a3a26835689c1cfe7b6b1（仅身份已核）

反例：新旧符号同帧命中同ID，旧calls/impact会增加。；peek/flush/close/adapter 需要核缓存/IO/构建分支，名称不足以定义纯解析/序列化成本。；扩大正则仍有每次 regex_search 和潜在构造成本。

缺口：逐符号原始源码/发射/构建/方法语义、边界及负例；摘要/AEAD对应库固定版本；MD/JSON统一。

返修/停止条件：先随 R04 补可观测契约，再按证实的符号子集提业务变更。；准确列旧ID数值可能变化的范围，不能要求“只新增ID”；完整旧路径无新增命中时才要求逐值等价。

重复/冲突：RP30.R04 的后续，不重复把缺口登记当已实现规则

## RP31 / RP32 原裁决复核确认

12条作者双产物 SHA 与修订1绑定完全相同，保留原决定与限定准入范围。14条引用的公开原文字节已逐份重算 Git blob/SHA（13个唯一正文）；正文一致不证明本次发生。以下为当前控制流复核及反例，完整旧理由仍在上文/JSON历史。

| proposal_key | decision | owner | 本轮复核依据/反例 |
|---|---|---|---|
| RP31.P01 | accepted | A06 | 原生 source-local FFRT 观测复用成立；target/consumer/generation 仍不能补齐。 |
| RP31.P02 | accepted | A06 | 已重新读取 FFRT co_routine.cpp:494-501,550-565；fast path 仅本次跳过迁移，不说明任务一生没入队；wake发射早于Ready/TransferTask。 |
| RP31.P03 | revise | A06 | Choreographer:1136-1184 一次调度可运行多个action/token；vsyncId不是请求代次；unit_continuation 的generation是分析续查代次。另 CanvasContext:566-569 可证框架旧回调保护模式，但不提供本次应用取消/消费者事实。 |
| RP31.P04 | revise | A03 | Stop不能一概排除后帧。ActivityThread 对指定ActivityClientRecord stop并独立更新可见性，仍执行必要 QueuedWork.waitToFinish；同进程其他窗口/转场/已提交内容可属于授权操作。当前锚点代码位置已变为annotate_events，不按历史行号猜。 |
| RP31.P05 | needs_evidence | A10 | 保留既有同CPU/目标Running交集测量；来源字段/设备irq正文和可控策略仍缺。重复观测/配对差只能限制退化主张，不能给所有诊断增加新前置。 |
| RP31.P06 | needs_evidence | A06 | 只有async S/F端点观测，不能由cookie/名称/缺F推出alarm/job/subscription业务身份或取消；id+时刻也不能单独建立因果依赖。通知/作业producer原文仍缺。 |
| RP32.F01 | revise | A11 | schema修订不是授权scope快照；source_id+operation_id 仍需绑定来源摘要、测量/目录修订和授权范围，防止同字符串操作静默换边界。默认指纹继续不变，R14实现仍暂停。 |
| RP32.F02 | revise | A03 | 唯一同步输入落窗内仍不证明触发该目标。已读 InputEventAssigner:31-42：第一序列VSYNC2归MOVE2，作者将MOVE1/2全说成不归帧错误；eventTimeNanos独立uptime时钟，不能直接减trace时间。 |
| RP32.F03 | revise | A11 | 维持返修：唯一无目标帧或最后日志不构成响应下界。例真实反馈100ms、后台日志900ms，按最后日志给900ms下界即假；真实反馈40ms、无关视频80ms也不是80ms下界。FramePresentationIndex 即使claim=true仍operation_target_visibility_unresolved。 |
| RP32.F04 | accepted | A11 | 限定准入隔离门与既有时钟换算复用不变；同source只是必要检查之一，必须同摘要/物理执行/时钟且端点有关。跨源可信映射的未来扩展不由此自动禁止或授权。 |
| RP32.M01 | revise | A11 | 返修同F03伪下界；至少一帧measured且0 anomaly不能证明整个窗无jank。两独立请求响应延迟分别保留，不按墙钟并集合并；只有同一work贡献能去重。IPC reply/线程返回也需业务请求-结果语义才是result_ready。 |
| RP32.O01 | accepted | A05 | 限定准入既有input_critical_path正确性门和待证条件；不准入新的响应端点/段规则。端点/消费者未证不晋级，收益null；该限制不得反过来让现有丢帧/启动功能等待暂停R14。 |

## 适用范围、精度与交接

所有机制仅服务丢帧/启动慢/响应慢的证据与确定性条件；研究可以保留响应链设计，不恢复暂停的R14，不令其他功能等待它。源码、采集出现、依赖成立、动作可实施、实际收益各自核验。没有真实Trace/业务收益，不以影响量替代收益。

新增实现仍由A10/A05/A06/A11/A03各自owner沿已有C++查询/解析/候选/建议组合点接入，Python只装配投影；本轮无产品修改/原生构建/回归/激活，逻辑算例不是实际原生调用验收。需用原始合成Trace/日志→正式原生路径，覆盖同身份正例、错代次/近邻/必要工作反例、缺事实、版本不适用、预算/取消/恢复，保持首根因与冻结统计。

精度更正：前述RP29.E01条目中prepare_change是描述性误名，实际为native/unit_optimization_evidence.cpp::OptimizationEvidence::resolve_checked（:45起）；RP30.R01依据中的design-addendum实际位于docs/agent-tasks/implementation-v2/。历史行号可能因在途工作树变化而漂移，本轮JSON附17份实际消费者文件SHA，优先以符号/摘要定位。没有改作者引用。RP30三份上游只核commit:path blob；网页多次读取失败，不将短声明、blob身份或失败请求当完整控制流核验。

联网说明更正：独立阶段“未联网”不是底层网络审计；早期git show未禁promisor，不能排除Git自动取源尝试。后续源码读取设置GIT_NO_LAZY_FETCH=1；公开网页工具后续请求失败，无取得正文，不据此补证。

A17接收所有逐键裁决及作者/审查修订绑定，去重时使用机制/缺条件/版本域/事实能力；accepted只登记限定范围。A10/A05接RP29/RP30，A06/A11接RP31，A11/A03接RP32（具体owner逐项已列）；争议按本文件精确反例和原文核，不投票。所有可用提案已滚动记交接，当前会话无跨聊天发送接口，状态ready_for_handoff_transport_unavailable：尚未发送、未写他人handoff/共享知识/台账、未收到确认；旧K02历史登记不由本轮覆盖。


静态完整性核验通过：25个当前proposal_key与四组作者产物逐键相等，作者双摘要未变化，全部键在MD/JSON可定位；历史JSON按原CRLF重建SHA与619229f6…完全相等，历史MD字节前缀SHA与e5dd85da…完全相等。首轮校验按LF重建导致误报，校验纠正后通过，未改历史正文。10 accepted / 12 revise / 3 needs_evidence / 0 rejected；原文14条引用字节复核均匹配。未做原生/Trace/收益验证，交接工具不可用，未发送。

## A05 固定双产物返修复审（修订6；仅 F02 / R01）

用户指定的 A05-RG8-conditions.md 与 A05-RG8-conditions.json 原始字节 SHA256 均匹配：

- MD：b2bf34f3fdc6320421621d112723eac90446ea89e64e5c349851127b3f550501
- JSON：104c75fd681009ec8d4c740221a5d2e928f47b43fa44c4be8c5bd61723e4a926

来源目录为 docs/agent-tasks/sprint-20261018/。A05列出的17个只读输入摘要也全部匹配，包括追加前RG8双产物、原作者双产物与相关C++文件。该检查只证明字节绑定一致，不证明原生行为或收益；本轮只复审两个key，其余23项不变。

| proposal_key | 原裁决 | 本次裁决 | 限定范围 |
|---|---|---|---|
| RP29.F02.decoder-target-trace-crosscheck.v1 | revise | accepted | 仅接收语义纠错及既有模板复用，不准入新交叉核验规则/拒绝门/L2。 |
| RP30.R01 | revise | revise | 次数门已撤回、两路径和反例规格已补；具体事实、消费者与实际位置未齐。 |

### RP29.F02.decoder-target-trace-crosscheck.v1 · accepted（严格限定）

A05 MD:50–94和JSON:152–187已区分旧listener后、密度前的observed_desired_before、绑定旧输出measured_output_before与拟修改proposed_target_after，撤回新target必须等于旧dw/dh的错误门。当前decoder_target::rewrite_literal_target_size以decode.width/height生成旧before，以新width/height生成after；正确旧540×960前像→新270×480不因新旧不同拒绝。setter(encoded)可无dw/dh、ID#外层包含JNI、computeDensity后续可变尺寸的误读已纠正。

依据：A05 MD:50–94、JSON:152–187；native/unit_image_solution.cpp:141–211（before旧输出参数:192–193，after新目标:194–195）；native/unit_optimization_evidence.cpp:137–153；native/unit_source_verification.cpp:63–112。ImageDecoder.java的setter/密度/包含关系复用本组修订4已核固定原文：base commit 99b01a65cc4c104933788b3143285ab6bae65827、blob 419929a390072169e3aa6c0b4167d54426d38a97，范围1179–1187、1857–1865、1905–1953、2109–2153；本轮未再次取得上游全文。

静态核对矩阵（没有执行native）：

| 条件 | 审查预期 |
|---|---|
| 旧输出540×960、旧模板前像/参数匹配，新目标270×480，其他既有门满足 | 可沿既有rewrite模板，不因新旧尺寸不同误拒。 |
| 新目标等于旧输出540×960 | 保留既有 image_decoder_target_not_a_downscale。 |
| 旧源码前像参数、位置或摘要不符 | 最终verify_block不能绕过，不输出ready。 |
| setter(encoded)无dw/dh，或ID#后computeDensity改变输出 | 不推未setter，不混同旧desired/旧输出/新目标；关系未证保留未知。 |

核验顺序是先审旧绑定、模板前像/旧参数，再审新目标的逻辑条件，不是对当前C++执行次序的改动。现有resolve_checked先prepare_resource_change(:139)，再verify_block(:149–151)，最后设置对外ready(:153)。prepared状态不能绕过最终源码门。

限定准入：仅接收A05修订1对F02的语义纠错、旧前像/旧参数与新目标的独立核对要求、以及既有decoder_target模板复用；不新增trace交叉核验规则、拒绝门、公共字段、合同或模板支持范围。

剩余缺口：F01/A10严格解析、pre_density阶段、同调用包含、歧义/截断的实际事实接口；F01仍为revise。；特定密度/方向/裁剪下旧desired与旧输出的可核关系，不明确时不扩模板。；实际应用调用构建/源码前像、消费者、目标像素与质量依据。；未来若新增交叉核验行为，需专项owner/A00明确业务契约，再独立完成原始合成输入→正式native正反、缺事实、版本、预算/取消/恢复验收。

该决定不使原RP29作者F02旧版全文或F01由revise晋级，不准入新公共字段、合同、模板扩域、新拒绝条件或实际修改。540→270只是静态条件核对，未作原生验收，收益null。

### RP30.R01 · revise（纠错已接收，具体事实/位置未齐）

A05 MD:66–79、96–110和JSON:189–264明确撤回calls≥2及统一repeated_work门，拆开重复消除与允许单次大工作的必要成本优化，补五类正反条件；这些纠错已接收。但location仍是待查业务调用描述，missing承认producer/边界/消费者/副作用/可省工作或成本位置未取得；五条data_cases没有可定位源码/发射/实际变换依据。列出所需事实不等于补齐事实，仍不足以形成五类确定性动作配方。维持revise的原因是具体事实/位置仍缺，而不是本轮未跑原生或没有真实私人Trace。

依据：A05 MD:66–79、96–110，JSON:189–264；native/supplementary_work.cpp:25–35、73–112；native/unit_optimization_advisor.cpp:104–121、246–264；native/unit_optimization_knowledge.h:7–27；原D14/D15合同。当前Gate没有repeated_work，五类无配方时仍是reviewed_solution_knowledge_missing，这只是静态现状，不是新能力验收。

| 原返修条件 | A05本次材料 | 剩余缺口 |
|---|---|---|
| 输入摘要/内容、对象、配置、请求代次 | 要求已列，无具体事实引用 | 需可核来源、同实例关系与实际源码位置 |
| 完整业务执行边界、嵌套/裁剪与覆盖 | 要求已列，无具体事实引用 | 需可核来源、同实例关系与实际源码位置 |
| 真实消费者及必要输出 | 要求已列，无具体事实引用 | 需可核来源、同实例关系与实际源码位置 |
| 错误、安全、协议、顺序与副作用义务 | 要求已列，无具体事实引用 | 需可核来源、同实例关系与实际源码位置 |
| 确切可省执行或必要工作可控成本 | 要求已列，无具体事实引用 | 需可核来源、同实例关系与实际源码位置 |
| 实际调用方repo/commit/path/symbol/前像及映射 | 要求已列，无具体事实引用 | 需可核来源、同实例关系与实际源码位置 |
| 五类重复与必要成本正反条件 | 五类正反条件已补 | 仍为规格，需绑定实际来源及执行 |

五类反例方向已补：JSON wrapper/不同payload/token；序列化对象快照/权限/协议；排序集合/比较器/稳定全序及单次TopK；压缩字典代次/分块；密码Update/Final、nonce、防重放、权限与审计。每类仍只有条件示例，缺具体事实producer、业务消费者及可控前像，不能凭“同输入可省”或“规模大”生成动作。

后续要求：A05/A10逐机制补可定位事实和变换依据，可滚动交付，不等五类全齐。；缺来源/采集按具体版本和事实能力列补证，不将缺证或无配方包装成覆盖完成。；沿D14/D15及已有database_plan/allocation_lifetime复用，不新增同名次数规则；补齐后再逐条件复审。

维持revise不是要求研究前已经完成所有原生实现，也不要求提交真实私人Trace；缺的是原裁决要求的具体事实、机制和变换依据。后续工程完成时再独立验证原始合成输入→正式C++路径的正反例、缺事实、版本、预算/取消/恢复。

### 保留范围与验证边界

A01/O01保持原accepted限定L1及全部缺口，不重开裁决，不批准新合同、L2适配器或新响应端点/段规则。R14继续暂停，现有丢帧/启动能力不等待它。只追加RG8自身MD/JSON，不修改A05、RP作者、产品源码、台账、冻结基线或共享知识；未构建、未运行原生/Trace/性能验收、未发布，影响不是收益。

当前25个key有效视图为11 accepted、11 revise、3 needs_evidence、0 rejected；F02的新增accepted仅为上述狭窄scope。旧修订与原作者绑定保留；A17接收时应绑定A05本次双摘要，不能把原作者F02旧版全文当已通过。本轮未向其他会话发送消息。
