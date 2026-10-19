# Buffer 背压责任链：卓易通与 AOSP

后续代次、最后CPU使用／独立工作与正确Fence的二级实现见
[BR1记录](native-buffer-release-solution.md)。释放可携带未就绪的Fence；不能将“GPU未完成”
一概当成禁止归还的条件，也不从Release结束推导Fence信号时间。

2026-10-17。共用 C++ 局部实现；不是对所有设备的 Buffer 生命周期或 GPU 执行覆盖声明。

## 固定公开源码核对

本轮在线工具访问源码镜像失败，继续复读已有固定 Git blob 收据及实际源码选段，不用第三方文章替代。

| 来源 | 实际点位与控制流 | 分析边界 |
| --- | --- | --- |
| [OH buffer_queue.cpp](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/buffer_queue.cpp#L343)：343–360、378–418 | RequestBuffer 的队列点位包含 name、uint64 queueId、容量／保留槽；阻塞重用先等待条件，再重新取 freeList | 调用里也可能有分配、互斥等等待；仅凭 RequestBuffer 或长 QueueBuffer 不能证明队列容量耗尽 |
| 同文件：1118–1150 | 验证已获取／已附着状态后才发 ReleaseBuffer name / queueId / seq，归还或删除，通知 request／attach 等待者 | 同队列实际释放与通知可以解释一次等待解除，不证明释放者造成整段等待，不表示已显示 |
| [AOSP BufferQueueProducer.cpp](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/libs/gui/BufferQueueProducer.cpp#342)：342–473、477 起 | dequeueBuffer 内循环选择空闲槽；容量、异步／不可阻塞、超时与释放通道分支不同；还有分配等待 | waitForFreeSlotThenRelock 是源码函数名，当前固定版本没有独立同名 Trace，不能发明点位 |
| [BufferQueueConsumer.cpp](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/libs/gui/BufferQueueConsumer.cpp#482)：482–568 | releaseBuffer 的 ATRACE_CALL／slot 在校验前；校验 frameNumber／状态，更新槽，通知生产者 | bare releaseBuffer 与 slot 不能跨队列配对；错误／过期槽可提前返回。实际唤醒在该调用内也只作释放调用相关观测，不能自动当同队列证明 |
| [Surface.cpp](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/libs/gui/Surface.cpp#622)：622–715 | dequeueBuffer 交给 IGBP，返回 Buffer 和 Fence；HWC release monitor 另外跟踪 Fence | 监测线程的 Fence 事件不是 RT 在该 Fence 上等待的证据，不能把时间重叠当 GPU 执行或释放依赖 |
| [OH 硬件任务](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp#L265)：265–333 | CommitLayers / 条件 Repaint / ReleaseLayers / 通知屏幕 Buffer 与主线程 | CompThread／硬件线程角色需实际点位；通知主线程可执行和某个 Buffer 可复用不是同一种资源关系 |

OH BufferQueue 原文 SHA256：`326700c6e6cfabf3b9a2bcb94cd88c91bee832b7d3d92acd69347abaedcf4361`。
AOSP Producer 原文 SHA256：`5486f236decd9db98e89bb23c9f726f374f38bbc613979f4c3befea27671cd2b`。
其余文件继续按既有 sources.json／review-manifest.json 的固定版本核对。

## 已接通的证据链

生产调用内的实际 Sleep／D／IO 区间 → 已有预算内递归唤醒图 → 逐边原始 sched_wakeup 核验 →
中转 RequestBuffer 队列身份 → 唤醒时刻所在的释放调用 → 现有子调查的调度／工作根因。

`BufferDependencyIndex` 在同一 Source 的 UnitQueryPort 内惰性创建，索引只持有关闭同步函数引用、
队列身份与前缀结束时间；无等待候选不创建索引。源码 facts／raw Trace 不复制或回流 Python。
root／RT 联合调查、Fence 窗口、启动与递归依赖共用这一事实接口，Python 不决策。

证据分级：

- **实测 API 等待**：完整同步生产调用内与实际责任范围相交的等待并集。不是调用墙钟。
- **释放调用相关观测**：已有图的实际唤醒落在释放调用内部，保留完整中间边。AOSP bare 点位仍缺队列身份。
- **同队列释放唤醒**：还要求当前唤醒对象完整 RequestBuffer 包含等待起点与唤醒，唯一的宿主进程＋queueId
  与释放者吻合；queueId 保留完整 unsigned 十进制，不能当 guest PID／slot／frame ID。
- **延迟责任**：读取已有 blocker_ranking 的原生子结论，不新增第二套根因规则。释放者不是整段等待的自动责任者。

不得通过另一条最近释放、同名队列、相同 slot 或 CompThread 高负载来补造资源身份。队列冲突、
未关闭点位、异步标记、跨生命周期歧义、缺原始唤醒、区间结束边界和预算前沿均保持未知。
没有新预算或隐式加深调查；现有图没展开的线程不额外读取释放点位。缺图时仍保留实测等待与取证缺口。

## 结果与计量

`findings[].native_frame_work_facts.buffer_backpressure` 为可选 `buffer-backpressure/1`：
producer_markers、wait_ns、wait_intervals_ns、episodes、dependency_budget_truncated、accounting。
episodes 保存 path、release_links、worker_states、worker_conclusions 和 gaps。
`delay_owner_claim`／`presentation_claim` 固定 false；子结论的贡献只作引用，不能叠加到等待。

补充解释沿用 **bufferqueue_wait / BufferQueue 等待阻塞提交**，不产生按平台拆分的结论 ID。
按共用贡献门槛准入，并由既有统一归并去重。已有宽泛点位解释合为证据，影响量使用生产者实测等待并集。
名称不含次数和时长。原始首条根因及检测、计数、责任分区、统计字段不改变。
建议包含公开源码位置、缩短消费持有周期／移出释放后非关键工作／检查异常归还路径和验证条件；
没有证据时只建议补取必要分支信息，不直接建议增加 Buffer 数或提高线程优先级。

接口不新增 C ABI 参数；事实格式与 parser/cache identity 不变。分析实现身份仍由库摘要区分。
预算、取消、Source 生命周期与恢复沿用现有语义；Source 索引不持久化，恢复从同事实资产按需重建。

## 集中验收

全部修改后集中构建和实际生产 ABI 验证：**160 项通过（57.30 秒）**，其中本轮新增 21 项；
构建器的 **11 组原生烟测通过**。验收包括多级链、unsigned 队列、冲突、缺释放／唤醒、
半开边界、同时间原始顺序、异步／无等待、RT 转交、普通帧／Fence／启动三入口、
排除约束、既有深度预算与事实资产重开。既有烟测覆盖取消、资源释放及续查恢复。
没有更新冻结基线。新增测试位于 `tests/test_native_buffer_backpressure.py`。

构建时其他窗口继续修改源文件，构建器曾按完整性门禁拒绝发布；没有关闭校验。
最终从捕获的完整源码快照集中构建，验证 130 个输入文件摘要，验收结束时与工作区相同。
候选库 `outputs/buffer-backpressure-20261017/perfsage.dll`，SHA256：
`42140e2a436eb820651d4208f40931dd67e9ba989a7593e30dba34efb4e6425b`。
这是完整原生 ABI 的隔离候选库，未替换部署库、重启服务或自动打开报告。

行为对照使用同一批生产对象，另行链接仅禁用本模块的**显式测试对照库**，不作为生产回退。
卓易通、AOSP、Fence 和 RT 四例，移除新增可选证据包后，完整 primary、预算消耗、调度分布、
责任区间、统计与账本完全一致；普通帧／Fence 还在同库中验证机制排除不改变首条和统计。
实际报告渲染函数已验证能展示原生建议及固定源码位置。
收据：`comparison-current.json`、`neutral-oracle-manifest.json`、`pytest-release.log`、
`build-release.log`，均位于上述 outputs 目录。

旧库对照不能宣称全等：当前源码中既有 RT 分类在旧制品的 `function_load / insufficient` 与
当前的 `unknown / insufficient` 之间存在差异，机制账本随之变化；旧版缺少成功子调查，
当前阻塞者详情和实际预算计费也不同。这些差异在禁用本轮模块的同源对照库中仍存在，
已单独保存为 `historical-inherited-drift.json`，未通过更新冻结预期或回退其他窗口改动消除。

集中烟测还暴露并修复共用依赖路径的三处既有问题：缺失／非对象的阻塞事实保持未知，
不能触发 variant 异常；SourceQuery 第三列按 bool 提交竞争查询，而非误用 profile=5；
贡献线程调用 frame kernel 前初始化 wait_facts，避免取证被整体拒绝并停留于旧续查代次。
这些修复复用原有预算和递归接口，没有另开调查预算。`unit_population.cpp` 另修正既有未定义
整数哨兵，使缺失时间不能证明覆盖；没有改变有效时间的业务规则。

两份现有真实 ftrace 只读核验：donghu 指定窗口得到 0.456 ms 的实测生产调用等待，但缺少
合格释放链，且不足准入门槛，不输出背压根因；tieba 窗口没有合格候选，不补造链路。
两份输入的首条及统计与同源禁用对照一致。运行约 2.89／0.49 秒，对照约 2.56／0.46 秒，
单次有界样本不能作为端到端吞吐或稳定性能开销结论。没有真实设备同队列释放阳性验收；
正向多级责任链目前由完整原生路径的合成测试证明。

尚未覆盖：没有队列身份的 AOSP 标准 Trace 的同队列确定性证明、私有桥接资源映射、未采集的
释放点位、GPU job 与真实 Fence 执行、完整 Buffer 获取到释放代次／目标图层逐 Buffer 可见呈现，
以及批量获取／归还、attach／detach 等尚未获得完整观测契约的分支。
这些缺口不能通过扩大唤醒归因或时间匹配掩盖。
