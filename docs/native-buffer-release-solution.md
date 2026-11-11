# Buffer背压：实际代次与二级归还方案

文档定位：BR1 的机制研究、准入设计与历史接线记录，不作为当前部署已经提供业务修改方案或收益的证明。
普通帧、Fence、启动的本轮输出分别以服务报告为准；方案载荷与文字总结的现行边界见
[报告契约](frontend-report-contract.md)和[部署核对记录](deployed-service-doc-audit-20261111.md)。

2026-10-17，BR1。复用已有`bufferqueue_wait`和BufferDependencyIndex，不新增根因ID或
第二套阻塞分析。普通帧、Fence、启动及已有递归取证共用原生接线。

## 源码核对及关键修正

按固定OH版本`173b05e1bd01657f1743e97bf24427a3855e7e15`实际下载复核：

| 文件／位置 | 事实与边界 |
| --- | --- |
| [buffer_queue.cpp#L903](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/buffer_queue.cpp#L903) | AcquireBuffer外层含name／queueId，成功分支嵌套`acquire buffer sequence:`。必须按真实父子栈配对；仅外层不证明获得哪个Buffer |
| 同文件#L1118 | 合法已获取／已附着状态下才发ReleaseBuffer name／queueId／seq；保存或合并传入Fence，然后推入freeList并通知。可以携带未发信号的Fence归还，不能要求GPU已完成 |
| 同文件#L298、#L340、#L536 | 条件可能因空闲槽、容量或消费者状态改变而满足；ReuseBuffer返回所保存的Fence。释放通知不是整个等待的唯一责任证明 |
| [native_window.cpp#L197](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/native_window.cpp#L197) | 请求后将release Fence复制给调用方；返回Buffer不等于可立即覆盖其像素 |
| [sync_fence.cpp#L65](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/sync_fence/src/sync_fence.cpp#L65) | Wait直接poll，固定源码没有独立同名Trace。不能虚构SyncFence等待点位或从Release结束推导信号时间 |
| [AOSP BufferQueueConsumer.cpp#482](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/libs/gui/BufferQueueConsumer.cpp#482) | 保存releaseFence再释放槽并通知；裸releaseBuffer／slot点位缺队列与frameNumber成功证据，不据此构造AOSP同Buffer代次 |

OH源文件下载收据在`outputs/buffer-solution-20261017/research-receipt.json`。AOSP GitHub
镜像路径404、浏览工具固定页不可达如实保留；继续核对前轮相同固定版本的本地源码，
不改用HEAD或第三方解释。BufferQueue源码sha256为
`326700c6e6cfabf3b9a2bcb94cd88c91bee832b7d3d92acd69347abaedcf4361`。

## 原生事实与责任边界

在已有同队列释放唤醒的基础上，增加独立可选事实
`native_frame_work_facts.buffer_release_facts`，旧buffer_backpressure／首根因／统计不变：

1. 宿主进程＋uint64队列ID＋uint32 Buffer sequence，匹配真实Acquire父子点位和首次后续
   Release；Acquire点位来源作为代次身份的一部分。排除重叠、同时间歧义、重复获取无归还、
   中间释放、未闭合／异步点位和已知线程生命周期冲突；不把seq当帧号。
2. Acquire可以是其他消费线程，仍须同宿主队列。代次只证明所观察的获取／归还历史，
   不宣称整个Trace无丢事件，不证明屏幕已呈现，也不自动认定释放者造成全部等待。
3. 释放前工作仅采自已有依赖图准入的释放线程和已有worker贡献范围，与当前分析范围
   取交；不新增递归或查询预算。只读Store引用，不复制Trace、不回到Python编排。
   每次最多保留128条闭合调用与其调度覆盖／Running；截断或缺覆盖不得晋升。
4. 原生点位只能证明调用发生。`last_cpu_use`和`release_fence_coverage`默认仍unknown，
   不凭函数名猜最后使用、不把Fence未观察到当作已就绪。

## 二级准入及具体变换

复用`sources[].optimization_evidence`、原生OptimizationEvidence源码完整性核验；
新增窄的纯计算`prepare_buffer_release_change`，不增加模板数量。

除了既有来源hash、生产者线程／生存期／有效范围及任务输出合同，要求：

- 精确构建映射：component=`graphic_surface`、repository为上述OH仓库、固定commit、
  capture=`{format:atrace,namespace:host}`及非空mapping_evidence。未知版本不晋升。
- `buffer_release.schema=buffer-release-contract/1`、queue_id／buffer_sequence、
  acquire／release必须逐字段等于实际原生proof（线程、时间、名称、原始行号）。
- last_use与independent_work的名称／纳秒区间必须唯一命中实际代次的释放前调用，
  顺序为最后使用→独立工作→释放，完整调度覆盖，独立工作实测Running为正并与
  原生产者等待相交；交集仅作参考，不计入原根因或当作节省时间。
- 外部源码审查合同：`last_use_semantics=submission_complete_no_later_cpu_access`，
  `fence_protocol=forward_covering_release_fence`，
  `work_effects=no_buffer_fence_or_ordering_dependencies`，
  `error_contract=release_once_same_fence_on_all_paths`，非空evidence_ref。
  这些语义由采集／源码审查方担保；C++不能仅凭Trace验证GPU Fence覆盖、隐藏引用和
  全部错误路径。没有可信合同仍一级，普通approved布尔值无效。
- change_site复用实际源码位置／hash／本地不可变快照，必须包含三个相邻有效语句。
  当前只支持简单标识符形式的`submit_function(buffer_expression, fence_expression);`、
  `work_function();`、`consumer->ReleaseBuffer(buffer_expression, fence_expression);`；
  C++核对源码字节与表达式，拒绝注释、字符串、替换Fence或复杂控制流。其他语言／
  接口／分支保持一级，不靠文本模板宣称完整数据流证明。

具体方案保留第一句不变，仅交换后两句。Buffer和Fence表达式逐字保留，不删除正常
同步、不传InvalidFence、不盲目增加Buffer，也不要求Fence在Release之前发信号。
输出实际文件／行号、精确前后代码、生效／恢复及验证条件，仍不执行修改或批准发布。

二级是在所提供构建和资源／效果合同成立的域内可实施，`device_source_location_verified`
仍false；不是独立设备认证，也不是实测收益。所有外部合同缺失／冲突、源码不可读或
核验失败只保留一级及明确理由，不使核心分析失败；取消仍中断。

## 验证及未完成项

全部修改后集中构建及测试，产物及收据在`outputs/buffer-solution-20261017/`，未部署。

| 验收 | 结果 |
| --- | --- |
| 标准原生构建 | 62个生产模块、12组smoke通过，严格C++17／O3／Wall／Wextra／Werror，源码一致性门禁通过；271.15秒，`build.log` |
| 实际单元ABI与报告 | 254项通过，95.99秒；`pytest.log`。新增普通帧／RT联合／Fence／启动二级正例和缺Acquire、错序号、中间释放、无归还重复获取、异步工作、无源码合同、错误Fence及源码hash等反例 |
| 原生建议模块同源对照 | 61个生产对象字节不变，仅将advisor替换为显式测试shim；18场景的完整原primary／hypotheses／旧补充、状态／责任／时序、预算和统计一致；`comparison.json` |
| 上一版OA2对照 | 使用原OA2真实DLL复跑相同18场景，与本版的上述原结论和统计严格相等。5个BR1完整证据场景由一级推进到二级；`previous-comparison.json`，未改冻结输出 |
| 两份现有真实ftrace | donghu／donghu_tieba_frame分别3／1个窗口finding的原窗口事实、目录、结论、预算和统计保持一致；资料不足，两份均无二级方案，未伪造真实正向真值；`real-comparison.json` |
| 架构与发布投影 | 20项架构测试、6组JS检查通过；UML130类，04内核图同步；保存结果渲染不新增求解 |
| 局部性能 | 5轮交替执行18个小型合成单元，与上一版OA2比较，各项中位数合计本版2.8962秒、上版2.6142秒，增加约282ms；5个Buffer场景单项增加约36.8—75.4ms。含文件／缓存／调度波动，不能宣称零开销或外推4000份吞吐；`cost-previous.json`。同源关建议模块合计2.3595／2.6493秒的反向波动也保留，不宣称加速；`cost.json` |

候选库sha256为`449308c89f1e64e74911e66d97f81348f31dea3f85186d179b4293de9e956e83`，
性能检查时全部原生源码与构建manifest一致。本轮没有失败测试需要修改预期。

没有真实设备正向样本／源码合同或实际业务补丁，不能宣称已经验证提前归还的真实改善。
即使提前归还，瓶颈仍可能转移至同一release Fence；验证必须检查目标实际呈现和总延迟，
不能将观察到的工作／等待交集当作可节省时间。

AOSP裸点位的队列／frameNumber及成功状态不足，Attach／Detach、批量获取、共享Buffer、
跨进程别名映射、未采集Fence信号、复杂源码数据流与自动审查合同采集尚未完成。
这些分支保持未知，不伪造代次或晋升。列表、IO和图片二级适配本轮未扩展。
