# OH 原生帧与卓易通帧：优先链路及 Buffer 关联

实现续补：ContentPathIndex 已接通 guest 双生产者反查，并继续接入 OH NativeWindow
客户端与同步 IPC 的 Fence 调查；具体范围与验证见 [入口提案](../native-content-entry-proposals.md)。
下文完整流水线仍包含未实现设计，不表示已取得逐 Buffer 呈现或 OH 命令事务全链证明。

状态：2026-10-17，源码核对与设计，已读取 donghu.ftrace 的一条实际跨域提交链；
未修改生产实现、未完成全链路设备／生产验收。
本轮优先 OH 原生与卓易通，暂不继续扩展 Flutter／RN／WebView 专项。
承接 [共同流水线](render-pipeline-analysis-design.md) 和 [多输出续查](render-pipeline-mixed-display.md)。

## 1. 先明确两种 OH 入口

```mermaid
flowchart LR
  U[OH UI 实例 / UIVsyncTask] --> T[应用绘制命令事务]
  T --> P[IPC 接收 / 直接或异步解包]
  P --> C[RS 按索引与时间选取实际消费事务]
  C --> R[RS 渲染 / 缓存任务 / 实际直合成分支]
  N[原生 Surface 内容生产] --> Q[目标队列 FlushBuffer]
  G[卓易通 doFrame / 同帧 RenderThread] -.待证明的适配提交.-> Q
  Q --> A[RS Acquire / hold / 实际更新目标内容]
  A --> R
  R --> H[目标 output 的 CommitLayers / Repaint]
  H --> F[对应 Fence 与宿主显示机会]
```

事务可更新属性／绘制命令，Surface 可独立提交像素；二者可以共同参与一帧，不能互相当作必经阶段。
OH 原生帧不默认有 Android RenderThread。卓易通应用侧复用 Android 帧与渲染线程，
宿主直接 Buffer 消费作为优先核查路线，不要求先找到 ArkUI UIVsyncTask／MarshRSTransactionData。
若有独立 SurfaceFlinger 或额外桥接复制的真实证据，再按实际路径展开；不能凭模板补线程。

## 2. 固定公开源码和本轮范围

- G：[graphic_2d 0fa4396a14a9717472a45ca45f184338760f720a](https://github.com/openharmony/graphic_graphic_2d/tree/0fa4396a14a9717472a45ca45f184338760f720a)，下文路径前缀 rosen/modules/。
- S：[graphic_surface 173b05e1bd01657f1743e97bf24427a3855e7e15](https://github.com/openharmony/graphic_graphic_surface/tree/173b05e1bd01657f1743e97bf24427a3855e7e15)，路径前缀 surface/src/。
- K：[ArkUI 36e564869291f147d2675c1098dae483eca47ba5](https://github.com/openharmony/arkui_ace_engine/tree/36e564869291f147d2675c1098dae483eca47ba5)，复读 PipelineContext 的帧与提交边界。
- Android doFrame／postAndWait／DrawFrames 的固定参考沿用 [源码地图](public-execution-source-map.md)；不将公开 Android 版本当作卓易通设备版本。

新增原文与摘要在 outputs/oh-guest-native-20261017/，复读材料沿用前轮固定收据。
只核对下列调用／字段／分支；尚未取得卓易通适配层源码。
下文第 4 节已有 donghu 的实际 IPC／提交／消费样例，但不能外推所有卓易通拓扑、
共享队列、零拷贝、无 SurfaceFlinger 或完整 Frame ID 跨域映射都已证明。

## 3. OH 命令路径：应用实例到 RS 实际消费

| 交接 | 实际来源与发射 | 应用到分析的限制 |
| --- | --- | --- |
| 应用 UI | K/frameworks/core/pipeline_ng/pipeline_context.cpp:738–754 的 UIVsyncTask[timestamp:...][vsyncID:...][instanceID:...]；FlushMessages():1104 起可因 freeze 提前返回 | instanceID、原始 VSync 参数和调用引用共同保留；短任务不能排除帧前非空闲工作，恢复模拟信号不能算真实显示机会 |
| 发送命令 | G/render_service_client/core/ui/rs_ui_director.cpp:548–607；普通 SendCommands 与带 rsUIContext token 的多实例分支，分别交 Proxy 或实例 transaction handler | rsUIContext token 不是 PID、nodeId 或 frameId；callback 发出不等于硬件呈现 |
| 事务分流 | G/render_service_base/src/transaction/rs_transaction_proxy.cpp:160–205 先提交 common client，再处理 remote；UI skip 可在 common 已发后出现；HybridRender 分支转 callback | 不以 UI skip 推断应用没有所有输出；HybridRender 是图形事务模式，不等同 Flutter Hybrid Composition |
| 实例 handler | 同目录 rs_transaction_handler.cpp:146–185，携带 token／timestamp／tid；可转 HybridRender callback，没有 remote 内容时直接返回 | 与 Proxy 不能只按名字合并；handler 的空 remote 返回没有同样的 UI skip 发射；其 timestamp 取 max 的逻辑也不能假设等于原始 UI 回调参数 |
| IPC 提交 | G/render_service_base/src/platform/ohos/rs_render_service_connection_proxy.cpp:47–102，Uni 模式分 parcel 推进 index，TF_ASYNC 发送，失败可重试；:154–159 发 MarshRSTransactionData cmdCount／transactionFlag:[pid,index]／timestamp，VK 分支另含 tid | 一个 UI 帧可能对应多个 index；Marsh 是序列化区间，不覆盖所有 SendRequest／重试，不等于接收或消费；cmdCount 不直接作已执行节点数 |
| 事务数据 | G/render_service_base/src/transaction/rs_transaction_data.cpp:178–188 序列化 token、timestamp、pid、uint64 index、syncId 等；:45–56 解包会限制过远的未来 timestamp | Parcel 有的字段未必发进 Trace；timestamp 是调度／内容参数，不拿它替代 slice 实际开始，异常限制也会影响纯时间匹配 |
| 接收／解包 | G/render_service/core/transaction/rs_render_service_connection_stub.cpp:440–512，Recv Parcel Size／fdCnt；普通／ashmem、直接解包／RSUnmarshalThread 分支 | 接收点不含完整事务身份；不能只按 Parcel 大小配发送方；需要 IPC 任务边或后续完整身份 |
| 异步解包完成 | 同目录 rs_unmarshal_thread.cpp:87–158，ParseTransactionData 后按 sendingPid 缓存，可能丢弃，RequestNextVSync 与 NotifyUnmarshalTask；G/render_service/core/pipeline/main_thread/rs_render_service_connection.cpp:357–380 还有单帧合成分流 | 解包队列是可调查责任工作，不能全部归 RS 主线程；缓存入队、请求 VSync、被真正消费分别表示 |
| RS 消费选择 | G/render_service/core/pipeline/main_thread/rs_main_thread.cpp:1313–1369 按 index、timestamp 与延迟条件选取，可能 cache、等待缺失前序或 skip to；:1416–1440 才在 ProcessCommandUni 中处理选定事务／同步事务 | 完整 uint64 index；cache [pid,index]、skip to[pid,index] 不是普通实际消费标记；不能把名字里所有方括号统一当作已执行事务 |

最小链不是“同 timestamp 串起来”，而是 UI 实例／调用→实际发送的事务集合→接收／解包→
该批次在 RS 中真正消费→参数交接／目标内容→渲染或直合成→目标 output。
允许一对多、多对一、跨回调延后消费；时间与层级用于约束候选，不覆盖明确身份冲突。

## 4. 直接 Buffer 路径确实有公开可查的关联线索

这是卓易通当前最值得优先验证的路线，也适用于 OH 自绘 Surface。

| 层级 | 公开已有点位／字段 | 可以连接到什么 |
| --- | --- | --- |
| NativeWindow | S/native_window.cpp:228–265 的 NativeWindowFlushBuffer；构造 uiTimestamp、desiredPresentTimestamp 和输入 Fence，再交 ProducerSurface | 仅方法区间没有 queueId／seq；要继续找内部队列或 IPC 事件，不能光凭这一个名称配帧 |
| ProducerSurface | S/producer_surface.cpp:311–333 用 buffer->GetSeqNum() 调 producer FlushBuffer；随后 Track acquire Fence | 输入 acquire Fence 不是输出 present Fence；错误返回与成功分开，不能从调用出现认定提交成功 |
| 队列提交 | S/buffer_queue.cpp:662–708 的 FlushBuffer name:... queueId:... sequence:...；:836 起的 DoFlushBuffer name:... queueId:... seq:... | queueId＋seq＋本次提交代次提供宿主队列内部身份；进入函数后仍可因校验、listener 等失败；成功消费可为前序提交提供正向佐证 |
| 队列消费 | 同文件:903–926 的 AcquireBuffer name:... queueId:...，嵌套 acquire buffer sequence:... desiredPresentTimestamp:... isAotuTimestamp:...；:930 起有带 PresentTimestamp 的入口 | 从真实调用层级组合 queueId 与 seq，不在全 Trace 按裸 seq 合并；嵌套选取的 Buffer 还需区分是否仅为 drop 处理 |
| 未到消费时机／丢弃 | 同文件:949–979 的 Acquire no buffer ready、DropBuffer name:... queueId:... buffer seq:... desiredPresentTimestamp:... acquire expectPresentTimestamp:... | 已提交但尚未 ready、策略丢弃与从未提交是三类事实；DropBuffer 也不是硬件屏丢帧计数 |
| RS node 消费 | G/render_service/core/pipeline/render_thread/rs_base_render_util.cpp:1016–1020 的 RsDebug surfaceHandler(id: nodeId) AcquireBuffer success, parentNodeId=..., acquireTimeStamp=..., buffer timestamp=..., seq=... | 把已选 Buffer 与 RS node／parent node 联系；进一步用同一任务、调用层级或已确认的 consumer 映射连接 queueId，不能只凭 seq 相等跨进程配 |
| RS 更新 | 同文件:1034–1053 可能先 hold，随后才 ConsumeAndUpdateBuffer；G/render_service_base/src/pipeline/rs_surface_handler.cpp:55–90 更新当前／前序 Buffer、Fence、timestamp、seqNum 并标记本轮 consumed | Acquire success 可能是暂存，不直接等于本轮更新；无新 Buffer 时可保留旧内容，不能自动判异常 |

跨进程时 FlushBuffer 不一定嵌套在应用 RenderThread 的 B/E 下：
S/buffer_client_producer.cpp:282–304 将 sequence、Fence、config 经 BUFFER_PRODUCER_FLUSH_BUFFER 发出，
S/buffer_queue_producer.cpp:307–336 接收并转发，:1319–1330 调用 BufferQueue。
实际 queueId／sequence 点位可能在服务端 IPC 线程，必须按 Binder 请求／接收与返回、实际调用工作连接，
不能因线程不同遗漏该帧提交，也不能只凭一条唤醒边认定是哪种 IPC 方法。

S/buffer_queue.cpp:73–77 中 queue uniqueId 由创建进程标识与局部计数组成。
这能辅助识别队列来源，但不能拿其高位直接推断为 Android guest PID，跨域 PID 映射未证实。
seq 来自 SurfaceBuffer，不是 Android doFrame 号，也不是每次 Flush 都递增的帧号；
同 Buffer 可复用，必须用 Request／Flush／Acquire／Release 生命周期区分提交代次。

### 卓易通按什么顺序串联

1. 定位 Android 应用实例、doFrame 和同帧 DrawFrames；postAndWait 只转交已证明的等待责任。
2. 查 RenderThread 提交的调用子树与相关 IPC，优先找直接嵌套的宿主 FlushBuffer 及 queueId／sequence。
   若提交在其他线程，要求实际任务／IPC／共享对象映射，不因名称相似直接选最近 Binder。
3. 在同队列生命周期内找该次提交对应的 Acquire；再连接 RS 的 node 消费／hold／更新。
4. 从目标 node 沿实际 RS 参数／图层关系连接 UniRender 或 direct composition、目标 CommitLayers 和 Fence。
5. 若私有层复制／重建 Buffer，旧 seq 不再适用；需要输入到输出对象的映射。没有映射时分别保留两端调查，
   仍可使用现有设备适配的时间候选定位问题范围，但标明“时间候选”，不提升成 Buffer 身份确证。

所以“直接提交 Buffer”有可落地的关联入口，不必强求一段 ArkUI 命令事务。
尚未证明的关键边是 Android 本次绘制→哪一个宿主队列提交，以及目标 node→哪次输出提交；
公开源码能证明中间机制与字段，不能代替设备中这两条实例边。
如果真实 Trace 的 FlushBuffer 就在同帧 RenderThread 调用子树里且 queueId／seq 齐全，
可显著缩小前一条边的缺口；若只有 swapBuffers 与一堆 RS 消费，则仍只能形成候选。

### 实际 donghu 核对：13762.984223s 的关系已不只是时间候选

只读取用户指定的 F:/Pythonproject/trace/donghu.ftrace，没有运行分析引擎、复制或提交真实 Trace。
以下为核对结果摘要；本例是帧 641527，不是前述 641508。

| 时间（s）／事实 | 对应身份与含义 |
| --- | --- |
| 13762.982535，DrawFrames 641527 | RenderThread TID 17597；同线程 :983917 进入 eglSwapBuffersWithDamageKHR，:984082 进入 ProducerSurfaceDelegator::DequeueBuffer slot 0 |
| 13762.984106→.984147 | RenderThread 17597 发 Binder transaction 12146082 到进程 8037；OS_IPC_16_41243 接收相同 ID，执行 ProducerDelegator::DequeueBuffer slot 0 |
| 13762.984217→.984243 | 41243 发 transaction 12146083 到 RS 1864；.984223 唤醒 45174；OS_IPC_14_45174 接收相同 ID，.984298 执行 AttachBuffer |
| 13762.984333→.984420 | RS 回复 12146084 回 41243；后者回复 12146085 回 RenderThread 17597。与请求、接收、唤醒共同形成同步调用链 |
| 13762.984432→.984485 | 同 RenderThread 执行 ProducerSurfaceDelegator::QueueBuffer slot 0，发 transaction 12146086；进程 8037 的 OS_IPC_2_8638 收到后执行 ProducerDelegator::QueueBuffer slot 0 |
| 13762.984502→.984540 | 8638 发 transaction 12146087；RS OS_IPC_10_11842 接收相同 ID，执行 FlushBuffer／DoFlushBuffer，queueId 8005819041440、sequence 526713654，Surface 名为 ShellAssistantAnco_200097Surface |
| 13762.985453→.985505 | RS 主线程在同 queueId 的 AcquireBuffer 下选择 sequence 526713654；紧接着 surfaceHandler node 45719926866518／parent 45719926866517 报 Acquire success、同 seq |

因此可确证两类局部关系：该次 Dequeue／Attach 的 IPC 调用依赖，以及同一绘制内 QueueBuffer→
宿主中介→RS 目标队列提交→目标 Buffer 被 RS 取出的链。
13762.984223s 本身属于 Attach，不是提交；真正 Flush 由另一条 RS IPC 线程完成。
中介进程 8037 有实际 ProducerDelegator 点位，不将它凭空命名为 SurfaceFlinger，也不将其省略成直接调用 RS。

真实数据中的 host 调度 TGID 为 17267，而应用 print B 的进程字段为 37722；
这两类标识同时存在，不可把 print PID 无规则覆盖调度身份或把两域数字当全局一致。
本样例使用真实 TID、同帧调用、明确 transaction 收发和目标队列／seq 关联。
后续已继续核对到 RS 周期、目标图层参与的 CommitLayers 批次和对应 PresentFence 观测，见第 5.1 节。
逐 Buffer 的最终硬件呈现身份、精确 signal 时间与 8037 内部是否复制 Buffer 仍不能从唤醒或提交直接推出。

后续原生关联的优先级据此提升：先复用已有 Binder 调查能力建立请求任务边，
再把 task 内的 Queue／Flush 与 queue 生命周期接到 RS node，缺真实身份时才保留时间候选。
不能只画唤醒箭头而丢失 Dequeue／Attach／Queue／Flush 的动作区别。

### ShellAssistantAnco 计数变为 1 的含义

S/buffer_queue.cpp:812–832 在成功入 dirtyList 后以队列 name 发 C 计数，值为 dirtyList_.size()；
:908–926 在 Acquire 从 dirtyList 取出后再次发同名计数。因此它表示该队列已提交但尚未被取走的
Buffer 数量，不是送显标志、空闲 Buffer 数量或累计提交次数。
donghu 中本次 QueueBuffer 后 .984565 的 ShellAssistantAnco_200097Surface 为 1，
同 queueId／seq 的 Acquire 后 .985477 为 0，与此语义一致。
“成功入队一项”在无并发消费时使队列长度增加一；仅原来为 0 时才变为 1，
积压可大于 1、失败可能不入队，立即消费或采集缺失也会改变可见序列，不能硬编码 QueueBuffer 必然对应 C=1。
计数只作队列状态佐证；帧关联仍优先用事务、queueId、seq 和提交代次。
同名队列会使只按计数名称配对产生歧义，且 C 点位继续不绘制成主线程 B/E 调用栈。

## 5. RS 到 CompThread／Fence：两种入口复用同一段

RS 主线程事务处理、UniRender 同步／异步交接、UiFirst 缓存与离线回退、direct composition、
多输出和实际硬件任务沿用 [源码审查](render-pipeline-source-audit.md) 与 [多显示续查](render-pipeline-mixed-display.md)。
无需为 OH 原生和卓易通各写一套 RS 根因。

G/RSMainThread::ConsumeAndUpdateAllNodes():1578–1644 还存在子线程正处理目标节点时跳过 acquire、
IsSurfaceConsumerNeedSkip、独立视频消费等条件。要调查具体 node／content，不能把整个 RS 回调工作独占算给一个应用。
G/rs_base_render_util.cpp:890–927 的 DropFrame 是按队列积压条件额外 Acquire／Release，
G/drawable/rs_surface_render_node_drawable.cpp:608–627 有 clone、SkipDraw 与镜像跳过；
既不能把出现这些点位算为显示丢帧，也不能把它们都当作从未生产。

设备 CompThread_ 与公开 RSHardwareThread 按对应发射器／实际点位适配，仍不只按线程名等同。
CommitLayers 的 now、vsyncId、Fence tracker 序号、Buffer seq 是不同域；
等待结束、真实 signal、硬件任务完成分开，最终错过显示机会按宿主 OH 目标输出判断。
DVSync 对应正文仍未取得，不能从调用边界猜算法；已有局部根因继续分析。

### 5.1 donghu 帧 641527：消费到提交批次及 Fence 的实际核对

本次沿 queueId 8005819041440、seq 526713654、node 45719926866518 继续追查。
仅按真实线程的 B/E 重建下表调用层级，C／S／F 不入同步栈；使用原始十进制时间转整数纳秒。
忽略目录的 inspect_presentation.py／presentation-spans.json 保存所选区间的核对收据，
它只是人工研究辅助，不是生产解析器或实现测试，也没有复制完整 Trace。

| 实际时间／位置 | 已观测事实 | 能建立的关系 |
| --- | --- | --- |
| 13762.984872，原 Trace 第 22294 行 | RS ReceiveVsync 的 now=13762984526155、vsyncId=475885；DoComposition 为其真实子调用 | 锁定 RS 周期实例，不能把 now 当实际进入时间 |
| 13762.985453–.985505，第 22423–22434 行 | 同 DoComposition 内，目标 queue Acquire 下选 seq 526713654，随后目标 node／parent 报相同 seq | 本次 Buffer 获取属于 RS 周期 475885，不是按最近回调猜测 |
| 13762.986973–.987701，第 22584–22661 行 | RS 主线程进入 DoDirectComposition；.987026 唤醒 UniRender；UniRender 的 DoDirectComposition PostProcess 为 .987106–.987633 | 观测到直合成的跨线程 PostProcess，不要求另有普通 Render vsyncId 绘制段 |
| 13762.987224，第 22602 行 | 同一个 PostProcess 内 Create use exist layer，node 45719926866518、name ShellAssistantAnco_200097Surface | 目标 node／Surface 进入该次建层流程；该点位没有再次发 Buffer seq |
| 13762.987543–.987624，第 22636–22644 行 | UniRender CommitLayers screenId:0；嵌套 CalculateDelayTime 带 frameTimestamp=13762984526155、delayTime=7、expectCommitTime=13762994656698 | 连接提交调度的输出与周期参数；7 是此点位的延迟参数，不能将其整段解释为 Runnable 等待 |
| 13762.994915–13763.004981，第 23466–24145 行 | CompThread_0／TID 2955 的 ProcessComposerFrame screenId:0；嵌套 CommitLayers 的 now=13762984526155、vsyncId=475885，Names 包含目标 Surface／zorder 1 | 目标 Surface 参加周期 475885、screen 0 的提交批次；不是将应用 641527 与宿主 475885 裸号配对 |
| 13762.995105–13763.004235，第 23486–24116 行 | 该 CommitLayers 内 Repaint；含两次 CommitAndGetReleaseFence，中间有 Redraw、FrameBuffer 提交／Acquire | 是实际提交／重绘流程，不能只凭 DoDirectComposition 就声称完全没有 GPU／混合回退；FrameBuffer seq 122193888 不是应用 seq 526713654 |
| 13763.003887–.003928，第 24065–24068 行 | 同 CompThread 的 PresentFence_0 350352 是上述 Repaint 的真实子调用 | 提交批次 475885／screen 0→Fence 观测 key 0:350352，按调用归属确证，不按最近时间 |
| 13763.003980–.007335，第 24072–24284 行 | RS 同进程的 PresentFence_0／TID 17085 等待 Waiting for PresentFence_0 350352；.007267 有 dpu_gfx_primary 唤醒 | 同 key 的跟踪等待可与提交侧配对；等待结束是观测端点，唤醒不能替代精确硬件 signal 值或等待成功返回码 |

当前结论分层如下，不能只保留一个笼统的“整链确定”标签：

- **已有直接身份／调用证据**：应用 DrawFrames→两跳 Binder→目标队列 Flush→同 queue／seq Acquire；
  Acquire→RS 周期 475885；该周期提交批次的目标 Surface 成员；批次 Repaint→350352→同 key 等待。
- **有较强上下文支持但缺逐 Buffer 的提交快照**：Acquire 的 seq 526713654→Create use exist layer→
  本批次硬件层中具体 Buffer。node、Surface、周期与提交参数一致，但建层／提交点未发同一个 seq 或原生对象身份；
  对应设备“复用已有 layer 时如何更新 Buffer”的实现也未取得，不能凭名字断言使用旧 Buffer 或新 Buffer。
- **仍未证实**：这个 Buffer 的精确物理显示时间、等待返回码、8037 是否复制／重建 Buffer，以及所有其他帧的同样映射。
  本轮没有在上述已审范围中找到补齐它们的实例字段；缺字段不是目标 Buffer 未显示的反证。

本批 .997120 的 DrawLayerWithParams 指向另一条 SurfaceView Surface，不能拿它的 vkImage bufferId
证明目标 ShellAssistantAnco_200097Surface 的 Buffer 已被 GPU 绘制；.004743 释放的也是旧 seq 526713652，
不是本次新 seq 526713654。图层同批参与、资源释放与新内容物理呈现分别记录。

因此，在**周期／提交批次与 Fence 观测层面可以建立确定关联**，并可以把 350352 作为本次目标图层
参与提交的呈现观测端点；不能升级为已经精确证明“seq 526713654 在 .007335 上屏”。
若报告展示候选目标 Buffer 到该提交的边，应保留上述缺口与来源，不把整条已知链全部降为时间候选，
也不让最后一个缺口抹掉应用、RS 或提交线程的局部根因。

### 5.2 已核对的反例：最近时间会串到下一批提交

本次 CompThread 475885 的 Repaint 尚未结束时，RS 已处理下一周期 475886：
UniRender .997852 再次 Create use exist layer 同 node，.998116 再次 CommitLayers screenId:0，
其 CalculateDelayTime 的 frameTimestamp=13762995618426。
对应 CompThread 提交实际到 13763.006498 才开始，发出的是 PresentFence_0 350353，
等待区间为 13763.015330–.018398。两批都列出同一个 Surface。

所以，取“350352 前最近一次建层”会误选下一周期；按 Surface 名、nodeId 或线程名同样不能分代。
设计要求先按 source／RS 实例、周期参数、screen／提交任务与真实 B/E 包含关系区分批次，
再按同进程 Fence key 连接等待；不把两个批次拼成一个长帧或重复统计同一应用产出。

Repaint 内还出现 HdiOutput::RecordMergedPresentTime 13762929354375 和 presentFenceIndex_=1。
公开 G/composer/hdi_backend/src/hdi_output.cpp:620–653 读取 thirdFrameAheadPresentFence_，
随后轮换 historicalPresentfences_；不能因这些点位靠近 350352 就拿该历史时间作当前 Fence signal，
也不能把环形下标 1 当 Fence 序号 350352。

### 5.3 对照公开源码后的设计补充与验收

G/render_service/core/pipeline/main_thread/rs_main_thread.cpp:2546–2571 在直合成时为节点建层，
离线成功可能使用替代 Buffer；:2582–2595 区分投 UniRender 同步 PostProcess 与当前线程直接 PostProcess。
G/render_service/core/pipeline/render_thread/rs_uni_render_processor.cpp:138–177、241–258
从 params／consumer 取 Buffer 和 acquireFence，创建 HdiLayerInfo、记录 nodeId 并 SetBuffer；
G/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp:247–266 捕获 output、layers、RefreshRateParam，
:307–319 设置图层、按实际条件 Repaint，再 ReleaseLayers。
这些公共路径解释对象如何传递，但设备的 Create use exist layer 发射未在这些已读函数中对应到，
不借用公共版本的“新建 layer”规则强行补齐设备“复用 layer”的 Buffer 身份。

G/composer/hdi_backend/src/hdi_backend.cpp:184–240 的 Repaint 允许首次提交后准备／再次提交，
随后跟踪 fbFence；本例两次 CommitAndGetReleaseFence 与该分支轮廓一致，不能当两次成功呈现。
公开 Surface/sync_fence/src/sync_fence_tracker.cpp:236–265 的等待可能失败并仍结束 Trace，
设备编号发射器版本也未完全等价验证，因此保留等待观测与真实 signal／结果的边界。

后续原生设计增加：

1. 图层成员边与 Buffer 实例边分开。Names 可证明本批成员，不能替代 queue／seq／提交代次快照。
2. 直合成仍可有 UniRender 的 PostProcess 和 CompThread 内重绘；只调查实际工作，不强加普通 Render 阶段。
3. 调度参数中的 frameTimestamp 与执行开始分别存；任务主动延后、Runnable 等待、执行耗时不混算。
4. 同一提交内的准备／验证／重提保留子步骤，最终只连接该批实际发出的 Fence，不按方法调用次数累计丢帧。
5. 有界索引优先匹配明确身份与任务包含关系；跨批重叠不通过“最近一次”强行确定，未知不补为正常。
6. 最小补证是目标设备的 layer 复用实现或带 node／queue／seq／generation／submit 的快照，
   以及同 key Fence 的返回码／真实 signal；已有字段足够时直接复用，不默认要求新增采集。

将本例及相邻 475886／350353 加入待实施集中验收：完整批次映射、不串下一批、重复使用旧内容、
提交重试、同名多 Surface、缺 seq 快照、Fence 超时／已完成快路／历史 timestamp 均分别验证。
本轮没有改 C++／Python、绑定、接口、UML、根因优先级、统计或冻结输出，没有运行实现测试。

### 5.4 独立 SurfaceView：TID 19050 的 onFrameAvailable

用户指定的 VOutle2-V15／TID 19050 在 donghu 的 sched_switch／wakeup 中有该 comm，
部分事件行首显示 Reade2-V17；身份按同一 Trace 的 TID／生命周期追踪，不按两个显示名称拆线程。
host 调度 TGID 17267、应用 print PID 37722 与前述应用一致。它不是 RS 线程，也不是 RenderThread 17597。
已证实的职责是该 SurfaceView 的生产／队列提交；名称、VDecod2 交互与约 33ms 内容节奏支持
“视频输出工作线程”的判断，但没有线程创建栈／播放器源码，不指定具体实现类或声称正在做解码。

该样例同时暴露了名称来源问题：行首名称表在容器线程上会给出占位名（如 `ttmp-idle`）或与
内核 comm 不一致的标签（本文件 321 个有调度 comm 的 TID 中 33 个不一致），而查看器展示的
是 sched comm。文本 ftrace 的线程名因此以同 TID 的 `prev_comm`／`next_comm`／wakeup `comm`
为准，行首名只在没有调度记录时回退；两者冲突只影响显示，不改变 TID／进程身份、统计或根因。

同一帧的普通帧结论也会在范围内逐个 PresentFence 反查并复用第 5 节链路：641508 的 4 次提交
中 3 次（`PresentFence_0` 350347／350348／350350）可关联到 475876／475878／475881 批次，
第 4 次（.958530）的 350351 在 128 ms 窗口结束后 7.7 ms。该关联仍只是批次证据，
`presentation_claim` 保持 false，逐 Buffer 及时呈现不因此成立。

固定 AOSP native/libs/gui/BLASTBufferQueue.cpp:90–92 的 BBQ_TRACE 用函数名、mName、
mNumFrameAvailable、mNumAcquired 生成 onFrameAvailable - ... (f:...,a:...)；
:751–801 在锁内先发 Trace，随后才增加 mNumFrameAvailable；:596、614 在成功获取后更新两个计数，
:526–536 在释放回调中减少 mNumAcquired。因此 f:0,a:1 是进入时的待获取／已获取尚未释放状态，
不是没有新帧、帧号或丢帧量，也不是 OH dirtyList 计数。
BLAST callback 的执行线程可以是实际生产调用线程，不能因 callback 名字就创建独立消费者线程。

真实片段：19050 在 13762.990748 queueBuffer，.990841 onFrameAvailable，
.990898 acquireNextBufferLocked ... frame=64；.992081 ProducerSurfaceDelegator::QueueBuffer
携带 mWindowId=200097、mSurfaceViewId=162014756339724。
随后 Binder 12146101 到中介 8037／41243，12146102 到 RS 1864／45174，
.992382 FlushBuffer 的 queueId=8005819041453、seq=526713679，
.996253 RS node=45719926866545／parent=45719926866544 报相同 seq，属于 RS 475886 回调。
其中 BLAST frame=64、Buffer seq、应用 doFrame ID、宿主 VSync 都不能互相代替。

这是与前述应用窗口 queueId=8005819041440／node=45719926866518 不同的内容队列；
同一次显示提交可同时包含窗口 UI 与 SurfaceView，不能把视频帧强挂到最近 doFrame。
同 Buffer seq 还在更早片段出现过，必须按此次 Flush／Acquire 生命周期分代，不能只按 seq 去重。
已知支路仍复用 application 的内容生产任务、桥接、RS 与提交角色和共同根因，不扩展为独立的视频根因引擎。
该支路已结合 SurfaceView／BufferQueueProducer／BLAST 的控制流纳入
[按操作、目标内容与呈现判断丢帧](content-target-jank-design.md)：
无新 doFrame 不等于应用未送显，视频继续播放也不等于点击／滑动正常；
按目标集合、内容需求、可见呈现与证据覆盖决定结论，缺实例映射不当已证明正常。

### 5.5 FlushBuffer 到 RS 请求／消费：常规通知路径

公开 G/render_service/core/pipeline/main_thread/rs_render_service_connection.cpp:522–524
为 Surface 注册 RSRenderServiceListener；S/buffer_queue.cpp:699–703 在 DoFlushBuffer 成功后
CallConsumerListener，:645–658 同步调用 listener 的 OnBufferAvailable。
G/同 main_thread 目录的 rs_render_service_listener.cpp:35–85 增加 available Buffer、处理通知和特殊分支；
:87–106 常规 SetBufferInfo 后调用 RequestNextVSync(selfdrawing／UrgentSelfdrawing)。
因此远程 Flush 的接收 IPC 线程中出现 rs_RequestNextVSync 有明确调用路径，不是仅时间相邻。

donghu 的 UI Buffer：RS IPC 11842 在 .984538 Flush、.984566 CallConsumerListener、
.984585 rs_RequestNextVSync，随后 RS 475885 中获取目标 Buffer；
SurfaceView Buffer：RS IPC 45174 在 .992382 Flush、.992592 CallConsumerListener、
.992635 rs_RequestNextVSync，RS .995902 收到 475886，.996253 获取其目标 node／seq。
这支持两种生产者都经宿主队列通知 RS 调度的共同模型。

RequestNextVSync 是请求调度，不是这个 Buffer 的呈现凭据，也不是请求与显示机会一对一的身份。
同一次 RS 回调可处理多个队列／通知；还存在 ForceRefresh、FastCompose 等监听器分支。
Buffer 可能尚未 ready、被 hold／丢弃／替换，或提交任务延后；实际输出仍需 Commit／Fence 证据。
本例 SurfaceView 的 475886 提交在 13763.006498，Fence 350353 的等待结束为 .018398；
不能把请求后的第一个 ReceiveVsync 或 Acquire 时刻写成实际物理送显时间。
Fence 的双生产者反查与 AOSP／guest 雷达的新增正常分类，统一按
[内容目标准入第 7 节](content-target-jank-design.md) 组合；单条请求／提交不能作为正常分类依据。

## 6. 保留现有 Fence 窗口选帧和长帧优先约定

以用户提供的 350350→350351／641508 场景作为待真实数据验收样例，以下是设计约定，
不是本轮重跑该 Trace 后得到的结果：

- 窗口两端分别向前找 start 严格早于该端点的最近目标 Fence，先限定同一输出与序列域。
- 按设备确认的 Fence key 回找 CommitLayers；若有明确的内容／Buffer 身份先用身份，缺少时保留原有时间候选策略。
- 从右锚点的提交反找候选末应用帧；向前调查不早于原约定的三帧边界。
  对左锚点找不到应用生产的情况，前推到左锚点前两次 Fence 对应的结束时刻作为下界，
  不无限向 Trace 开头搜索；有合规应用帧时按既定策略取其起点。
- 根因范围含帧前非空闲工作与帧内工作；不能只提取 doFrame 下调用栈，不能因 doFrame 很短就全部降为多短帧。
- 该例若主线程帧前＋帧内存在显著责任工作，且没有同帧 RenderThread，不制造 RenderThread，
  也不将最近的 CompThread 工作硬挂为该应用帧的渲染根因。所选 RS 范围可单独调查已确认的宿主工作。
- 有真实 RenderThread／宿主内容关联时带入相应责任阶段；缺失、歧义、未选择各自保留。
- 长帧或帧前工作能解释实际延迟时优先调查；只有多短帧时才给生产／消费序列解释。
  “应用未送显”与“末应用帧送显而前序帧未送显”分开；缺 RenderThread 或缺一次 swap 不单独作为未送显确证。
- Trace 缩略图展示整个确认区间；应用帧／命中 Fence 的范围标记与根因标记分开；
  Fence 红框只标超过既定两帧机会门限的间隔，其他线程按真实关系加入。

时间候选策略是工程选区策略，不冒充源码证明的跨域对象映射；
完善身份关系不能擅自改变既有首条结论、丢帧口径或被冻结行为。

## 7. 当前实现缺口与优先顺序

本轮只读当前工作区，未修改下列实现；单个函数盘点不等于完整生产验收。

| 优先级 | 当前证据／缺口 | 后续应在共用原生组合点完成 |
| --- | --- | --- |
| P0 | native/unit_scopes.cpp harmony_frame_details 按 WM／OnVsyncEvent now、Marsh timestamp 选一个候选；收集 ProcessCommand 名称内方括号身份 | 多实例／多 parcel 集合关联；UIVsyncTask 入口与其他入口共享；cache／skip to／实际消费分类，不能无条件取第一条 |
| P0 | native/fence_chain.cpp classify_marker 的应用名称识别集中于 WM／doFrame；现有反向链主要靠 frameId、事务、VSync 和设备时间策略 | 补 OH UI 实例、直接 Buffer 生命周期与 node 证据接入；保留原有候选边性质，不让名称差异复制整套链路 |
| P0 | 现有 Fence 角色关联存在，不证明 guest 绘制到宿主 queue 的桥已确证；本轮未见该反向链消费上述 queueId／seq／node 字段 | 用直接 Buffer 路线优先关联卓易通；仅在已证明的 topology 中加入 SF／复制桥，跨域同号不配 |
| P0 | native/unit_investigation.cpp:675 起的 query_joint_frame_evidence 明确对 harmony 返回 not_applicable；当前 helper 主要承担 Android 同帧 RenderThread | 建立所选 OH／guest 阶段的统一调查计划，让实际 RS 主线程／UniRender／CompThread 进入共同规则；这不等于声称所有其他入口都没有 RS 能力 |
| P1 | 缺少目标 node 内容新鲜度与提交成功／hold／更新／丢弃的统一证据投影 | 不把旧 Buffer、策略丢弃、未 ready、无需求更新或缺点位统称未送显；显式区分事实与因果候选 |
| P1 | 共享 RS 工作与目标应用之间可能多对多 | 证据只查询／存引用一次，按依赖投影；不把整段 RS Running 或等待跨应用重复相加 |

优先顺序为：OH UI／事务与直接 Surface 身份→卓易通直接 Buffer 关联→
两者共用的 RS／输出阶段调查→长帧及窗口一致性→源码可定位的优化建议。
第三方框架完整覆盖排在这两条主线之后，DVSync 来源继续列为明确缺口，不阻断已知链路。

## 8. 从根因走到可以修改的代码

| 证据成立 | 应追查／修改的位置 | 不能直接下的建议 |
| --- | --- | --- |
| UI 帧前或帧内 Running 长且机制／具体节点证据足够 | 实际业务回调、重复节点更新、布局／资源路径，关联 K 的 FlushVsync／UITaskScheduler 子任务 | 只有父阶段不能命名业务函数；薄点位不能吸收所有未覆盖 Running，IO 等其他有效结论仍输出 |
| 事务生产或解包／消费迟到 | 对应 SendCommands、序列化／IPC 任务、RSUnmarshalThread 实际责任、前序 index 与消费条件 | 不凭 cmdCount／Recv Parcel Size 就建议改 Binder、取消排序或强制提前消费 |
| 空槽等待／生产被回压 | 同一 queue 的 Request→Flush→Acquire→Release 与 Fence，定位真正持有／消费迟到者 | 不因 swapBuffers 长就建议增 Buffer 数量或认定 GPU 慢 |
| Buffer 已提交但延后或被丢弃 | 对应期望时间、新旧内容、消费条件与生产节奏；追到实际设置参数或重复生产源 | 策略 DropBuffer 不是自动应关闭的功能，先验证它是否影响目标内容 |
| RS Render／Cache／Comp 工作拖慢关键路径 | 目标 node 的真正绘制／缓存任务、共享服务或实际设备调用，继续共同 CPU／调度／IO／锁机制 | 不因阶段名常见就只给高负载现象，也不在无对应库源码时虚构内部函数优化 |

缺少具体业务函数时，建议止于可验证的机制与责任对象，并列出取得修改位置所需的最小证据；
不能把不确定建议写成承诺收益。首条根因保留，共用 root_cause_id 合并同帧重复项，细节记录阶段与责任者。

后续集中验收包含：OH 多实例同 VSync、多个 parcel／延后消费、cache／skip to 不当实际消费、
事务与 Surface 并存、guest 直接队列／额外桥两种拓扑、seq 复用与失败 Flush、
hold／DropBuffer／无 ready／旧内容、缺 RenderThread、长帧在帧前、窗口三帧边界、
多输出同号以及普通帧／Fence／启动共用机制与首条统计等价。
本轮仅集中检查文档及来源收据，不运行实现测试、不自动打开报告。
