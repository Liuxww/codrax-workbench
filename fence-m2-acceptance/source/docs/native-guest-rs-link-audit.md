# 卓易通到 RS 关联：断点诊断与多路径边界

2026-10-17。本文区分实际实现、样例事实和待接通路径；不把关联缺失转换成应用未送显。

## 本次实现

`ContentPathIndex::reverse_fence` 继续借用不可变事实索引，返回生产任务；新增可选
`Value* diagnostics` 输出。没有新 Python 调度或中间事实投影，也没有更改 C ABI。
`ScopePlanner` 保存到 `analysis.json` 的
`window_calculations[i].frame_decision.content_link_diagnostics`。

`guest-rs-link-audit/1` 包含 status、reason、linked_producer_count、rejected_candidates、
输入半开区间及 lookback、application_filter。`absence_proven` 与 `presentation_claim`
固定为 false：没有关联和合成批次关联均不足以证明应用未提交或逐 Buffer 及时呈现。
诊断不进入根因数组，不改首条根因、统计身份或优先级。部分生产者成功时 status=linked，
仍保留其他候选的失败计数，不表示全量覆盖。

早退 reason 按实际阶段区分：窗口中无 PresentFence 等待、显示域歧义、缺进程或 fence
身份、提交端 fence 无匹配、合成任务缺失或歧义、CommitLayers 缺失或歧义、无同周期消费。
`no_proven_producer_for_selected_batch` 的 rejected_candidates 继续区分 queue/sequence
代次无 Flush、目标不在 Names 批次、Binder 服务区间或完整回包缺失、应用身份不符等。
这些代码是诊断标识，不是用户根因名称；不得作为应用未送显的正向条件。

修复：原 producer 反查循环最多检查三个节点，实际只能走完两层 Binder 后找到生产者。
现在沿有限的完整同步服务事实追溯，逐步检查取消并以 `(tid,timestamp)` 防循环；
不设与样机拓扑绑定的跳数上限。原来的同步服务完整性、时间包含、队列／序号、进程、
周期、批次和应用身份约束保留。缺回包仍未知，不改用最近线程或单纯唤醒关系补造 Buffer 链。

## 两份本机样例的观察

真实 Trace 只读，不纳入仓库；测试合成对应的契约，不复制真实数据。

- donghu.ftrace：原样例 RenderThread 17597，经两层 Binder 到 RS，
  queue=8005819041440 / sequence=526713654，仍可关联到消费、合成批次与 Fence 350352。
- donghu_tieba_frame.ftrace 的 76795：onVsync 在 34579.470992，doFrame 开始在
  34579.590312，相差 119.320 ms。DrawFrames 59891 在 .593310–.594255，
  可见 syncFrameState、prepareTree、query；这次完整调用中未见 QueueBuffer／交换提交。
  片段中唯一 CommitLayers 位于 .471107，在 doFrame 开始之前；不能关联给本帧。
  片段没有先前样例的 FlushBuffer／AcquireBuffer success／PresentFence 等待链，
  且硬件线程为 RSHardwareThread，不是 CompThread。其他线程的媒体 queueBuffer 活动
  只证明该处队列操作，不能据此认定目标 Surface 已送显或本次雷达为误报。

由此不能认定远端所有未连通帧都是固定跳数问题，也不能把 doFrame 与 RS 强行一一匹配。
没有提交的绘制请求、独立内容更新、缺少采集点位及尚不支持的输出支路必须区分。

## 多路径组合的优先级与缺口

| 路径 | 可以确认的关系 | 当前边界 |
| --- | --- | --- |
| queue / sequence / cycle / batch + 完整 Binder | 生产任务到消费及合成批次 | 已接通；本次修复多中转追溯，保留呈现未知 |
| AcquireBuffer 内的 acquire buffer sequence | 不依赖 RsDebug 的成功取出见证 | 本次补入；序号须严格嵌套于同线程 queueId 调用，保留 RS 周期和批次约束；与 debug 去重，冲突不选其中之一 |
| DoFlushBuffer queueId / seq | 提交入口的替代点位 | 本次补入；嵌套 Flush／DoFlush 合为同代次，单独出现仍要求后续成功消费及完整生产者关联 |
| 精确 DrawFrames / doFrame 帧身份 | 主线程与 RT 工作归属 | 已接通；不证明每次 DrawFrames 都提交新 Buffer |
| SurfaceView / BLAST、EGL、NativeWindow 独立生产 | 真实生产任务与提交方式 | 已有观测；到 RS 仍需对应 Buffer 身份，不能凭线程名证明目标可见 |
| QueueBuffer / dequeue 等待 → 多级唤醒 → 下游释放者 | Buffer 背压的等待依赖候选 | 公共 dependency / wait_graph 已有递归调查；还需明确队列资源与释放点证据组合，不能将 observed_wakeup_source 自动升级为同 Buffer 因果或呈现关系 |
| RSHardwareThread / 统一渲染输出 | 另一种 RS 提交支路 | 本次按 CommitLayers 点位识别，不依赖 comm；缺 ProcessComposerFrame 时要求匹配的 PresentFence_ 身份严格嵌套于唯一 CommitLayers 调用。只有 Present Fence 数字或缺等待端身份时仍未接通 |
| 标准 FrameTimeline 的关联身份 | 已适配来源的帧与实际呈现事实 | 已有适配边界；不能把 AOSP token 与卓易通宿主 VSync、Buffer seq 混用 |

后续关联器应组合多条带类型的证据路径，复用统一根因调查：Buffer 身份回答“谁消费了哪个
提交”，等待链回答“为什么生产者不能继续”。多个路径指向同一实例时合并，冲突保持歧义；
唤醒链不能代替 Buffer 身份。释放者的工作与 RT 等待按公共责任区间记账，不能简单相加。

P0：补齐资源等待语义与释放证据组合，并核对只有 Present Fence 数字的分支身份。
P1：完善独立内容的目标 Surface 有效期、消费与输出验证。均不得仅为提高关联率放宽身份。

## 固定公开源码依据

复读已有固定源码收据；本轮网页镜像访问返回 cache miss，没有以第三方文章替代源码。

- [BufferQueue](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/buffer_queue.cpp#L903)：903–928 成功 Pop 后才输出 acquire buffer sequence 并置 ACQUIRED；662–708 / 836–853 为两层 Flush；1118–1150 置 RELEASED、加入 freeList 并通知等待者；343–360 等待后重新取 freeList。
- [硬件提交任务](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp#L265)：265–333 输出 CommitLayers，携带 frameTimestamp／vsyncId／图层名；Repaint 后 ReleaseLayers，再通知屏幕 Buffer 与主线程。允许跳过 Repaint，故 CommitLayers 本身不证明新内容呈现。
- [RS 消费](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/render_thread/rs_base_render_util.cpp#L970)：成功获取后仍可 hold，故 acquire 不改为呈现见证；acquireTimeStamp 参数可走 CONSUME_DIRECTLY，不能总要求等于 RS VSync 参数。

队列成功点位回答“取出了哪个 Buffer”，RS debug 补 node。新路径仍保留目标可见性、
逐 Buffer 呈现的未知状态。不能把相同序号、单纯时间接近或释放通知当作完整呈现关系。

## 集中验证

修改结束后集中构建与测试；新增契约测试在 `tests/test_guest_rs_link_diagnostics.py`，
覆盖两／三／五跳中转、断回包、错误序号、缺 fence、缺周期、消费点位替代／冲突、
Flush 去重、硬件提交严格嵌套及部分成功的未知语义。

验收结果：

- 新 DLL 构建完成，10 组原生烟测通过，含缺失、边界、取消、预算与递归调查。
- 134 项相关 pytest 通过（85.21 秒），调用新 DLL 的实际整单元 ABI，无 Python 解析回退。
- 两份真实样例的新旧指标、分组、人口／计数账本、影响分配、调度状态与原始首条业务对象一致；
  首条包含的范围观察收据只增加 content_link_diagnostics、acquire_queue、composition_context。
  对照脚本只允许这三个新增字段，不更新冻结基线。
- donghu 保留原 queue／sequence／两级 Binder 关系；tieba 本片段明确返回
  present_fence_wait_not_observed_in_window，absence_proven=false，未强行创建关系。
- 构建用时 215.811 秒，生产 TU 复用 54、编译 3；构建后源码摘要与构建快照一致。
  DLL SHA256 为 `99254d5c656bafce43e4825b2e49f5e3812540e9ec749e33274dbdd9f10dc829`。
  产物与验证记录在 `outputs/guest-rs-link-audit-20261017/`，未部署或自动打开报告。

小样例在并行测试负载下新库分别约 6.65／0.65 秒，旧库约 2.49／0.63 秒；结束并行测试后
顺序复查旧库约 2.22／0.52 秒、新库约 2.36／0.86 秒。单次小样例不足以量化吞吐回归，
不能据此宣称速度持平或加速。未验收大型数据吞吐、未知设备关联率，也没有完成上述
资源释放因果与缺身份的硬件输出支路。紧凑索引只持有函数引用，不增加 Python 事实投影。
