# OH React Native：更新、挂载与 RS 的帧关联设计

状态：2026-10-17 固定公开源码核对；仅设计，未接入分析、未做设备验收。
从属于 [共用流水线](render-pipeline-analysis-design.md)，与 Flutter、WebView 子图组合，
不增加独立根因引擎或顶层平台枚举。
宿主 RS 三种交接模式、Fence 与显示端点的进一步核对见
[整体源码审查](render-pipeline-source-audit.md)；这些共同语义不在 RNOH 重写一套。

## 1. 版本与实际审查范围

本次直接读取 [RNOH 固定提交](https://gitcode.com/openharmony-sig/ohos_react_native/tree/c30634fcb16be57ea2045065bac4078f1119cf60)
`c30634fcb16be57ea2045065bac4078f1119cf60`，来自 master；
`react-native-harmony/package.json:2–3` 标识 `@rnoh/react-native-harmony`、`0.72.131`。
不是该仓库默认 main 的另一代实现，也不代表所有 RNOH 版本。

下文路径前缀 C 为 `tester/harmony/react_native_openharmony/src/main/cpp/`。
核对 TaskExecutor、任务 runner、ShadowTree、SchedulerDelegate、MountingManagerCAPI、
ArkUINode、ArkUISurface、HiTrace 适配及构建条件的相关范围。
系统端沿用 [OH 固定源码链](public-execution-source-map.md) 的 ArkUI、RS 和 Surface 参考，
分别固定来源不代表已经验证它们组成同一设备构建。

正文及逐文件摘要位于忽略目录 `outputs/oh-rn-web-source-review-20261017/`。
失败路径保留为 unavailable；未取得文件不等于组件没有该能力。
以下源码链是选定 Fabric／CAPI 实现；旧架构、其他运行时和第三方组件还需独立能力检查。

## 2. 线程与角色

| 工作 | 已确认实现 | 分析归属 |
| --- | --- | --- |
| 平台主线程任务 | C/RNOH/TaskExecutor/TaskExecutor.cpp 创建 `NapiTaskRunner("RNOH_MAIN", mainEnv)`；NapiTaskRunner.cpp:18–29 借用该 env 的 loop 和当前线程 | application；RNOH_MAIN 是 runner 标签，不能据此要求系统线程也叫此名 |
| RN JS | 同一构造创建 `ThreadTaskRunner("RNOH_JS")`；ThreadTaskRunner.cpp:20–32 创建线程并调用 pthread_setname_np | application 的 JS 工作；仍核对 TID、进程生命周期与实例，线程名不是帧关联 |
| 背景／worker | RNOH_BACKGROUND 按开关创建，worker runner 由外部传入；部分 mutation 创建可交 FFRT | 只有实际任务／依赖关联才纳入，不给每帧默认追加这些线程 |
| 挂载与原生节点更新 | SchedulerDelegate 将 mutation 工作投主线程；MountingManagerCAPI 可分别进入 ArkTS 和 CAPI 组件 | application 的平台挂载子阶段；不是独立 Raster 线程 |
| ArkUI 后续与 RS | 节点变更进入 ArkUI；后续事务、RS 渲染和显示按宿主链调查 | 复用 rs_command、rs_render、composition、presentation；不制造 Android RenderThread |

Render／Commit 的执行线程以实际调用为准，不固定为 JS 线程。
`EventLoopTaskRunner.cpp:32–46` 的异步路径先入队，sync 在当前线程可直接执行，
否则进入等待；不能把投递函数 slice 当作接收侧全部工作或把名字直接当等待边。

## 3. Trace 发射、阶段与身份

`C/third-party/rn/ReactCommon/cxxreact/SystraceSection.h:9–61` 和
`C/third-party/rn/ReactCommon/react/renderer/debug/SystraceSection.h:9–62` 按编译宏选择实现；
WITH_HITRACE_SYSTRACE 分支使用 `C/patches/react_native_core/extras/HiTraceSystraceSection.h:13–29`，
将 name 和各参数用流直接拼接，构造／析构调用 OH_HiTrace_StartTrace／FinishTrace。
参数间没有自动添加统一分隔符。CMakeLists.txt:533 起有条件链接 HiTrace 库，
不能从源码有 SystraceSection 就认定所有发布包均开启该分支；其他宏优先分支和运行采集条件也要核对。

| 点位／实现位置 | 能说明什么 | 不能据此推断 |
| --- | --- | --- |
| `ShadowTree::commit`、`ShadowTree::tryCommit`，C/third-party/rn/ReactCommon/react/renderer/mounting/ShadowTree.cpp:300、321 | 一次提交及尝试；tryCommit 内 layoutIfNeeded、版本检查、revision 更新、随后 mount | 尝试可能取消／重试；点位本身未输出 surface／revision，不能把每次 tryCommit 算成显示帧 |
| `#RNOH::SchedulerDelegate::schedulerDidFinishTransaction`，C/RNOH/SchedulerDelegate.cpp:515–545 | pullTransaction，投递主线程；部分后续任务可经 NextFrameDispatcher | 此 slice 结束不表示挂载或送显结束 |
| `#RNOH::TaskExecutor::runTask t<n>` 与 `...::runningTask t<n>`，同文件:531–534、693–715 | 部分调度路径共用随机 taskId，连接一个批次的发起与执行候选 | 同号可覆盖多个拆分任务，随机数不保证唯一；不是 transaction number、VSync 或显示帧号 |
| `#RNOH::SchedulerDelegate::onNextFrame`，同文件:538–545 | 明确存在后续帧投递分支 | 该点位未直接输出目标 VSync 身份 |
| `#RNOH::MountingManager::doMount`、`...::arkdidMount size = <n>`、`...::didMount size = <n>`，C/RNOH/MountingManagerCAPI.cpp:59–80 | ArkTS 挂载、过滤后的 ArkTS mutation 批次和总 mutation 批次 | size 是 mutation 数，不是绘制帧数、Buffer 数或送显次数 |
| `#RNOH::TaskRunner::task`，C/RNOH/TaskExecutor/EventLoopTaskRunner.cpp:99–103 | runner 取出执行的任务范围 | 无 taskId，不能仅按相邻次序确定任意跨线程交接 |
| `#RNOH::RNInstanceCAPI::onUITick`，C/RNOH/RNInstanceCAPI.cpp:351–355 | 调用 scheduler.animationTick | 参数 recentVSyncTimestamp 在此未使用、未写入名称；不能假设已有可关联 vsyncId |

SchedulerDelegate 的 transaction->getNumber()／getSurfaceId() 是代码内身份；
所核对的这些名称没有将它们完整编码到 Trace。后续已核对 OHReactMarkerListener 与
RNOHAppNapiBridge 注册分支，详见 [续查](render-pipeline-source-continuation.md)：
WITH_HITRACE_REACT_MARKER 开启时可发 `ReactMarker::FABRIC_COMMIT`／LAYOUT 等异步事件，
与 Systrace 编译开关不同；cookie 是名称哈希而非批次号。
listener 不使用传入的历史 telemetry timestamp，不能用事后发射位置或长度还原原工作耗时。
UITicker／onUITick 路径也不保留完整宿主 vsyncId，不能按 tick 序号补造关联。

## 4. 到 RS 的子图与准入

```mermaid
flowchart LR
  J[JS或同步更新任务] --> C[ShadowTree尝试与成功revision]
  C --> M[事务差分与挂载任务]
  M --> N[ArkTS或CAPI节点变更]
  N --> U[ArkUI实际消费更新的UI工作]
  U --> T[宿主RS事务提交与消费]
  T --> R[RS统一渲染]
  R --> H[硬件提交及呈现]
  M -.可跨下一帧或FFRT.-> M
```

实线表示源码支持的执行路线，不能因此声称每条边都有可用 Trace 身份。
`C/RNOH/arkui/ArkUISurface.cpp:71–84、134–141` 以 RN surfaceId 注册 SurfaceHandler、
创建 RootView 并将其 ArkUI 根节点加到 NodeContent；这不是 graphic_surface 的 BufferQueue。
`ArkUINode.cpp:216–250` 用 NativeNodeApi markDirty、setAttribute 更新节点，
MountingManagerCAPI.cpp:307–314 有 insertChild 与原生测量脏标记。
因此普通 RN 视图走 ArkUI 节点与宿主渲染链，不能强制插入 RN 自有 SwapBuffers 或 Raster。

分段身份要求：

1. RN 实例生命周期＋RN surfaceId＋成功 revision／transaction；区分取消、重试、合并、拆分。
   代码中存在但 Trace 未发出的身份不能补造。随机 taskId 只在已验证路径、完整端点、无冲突的有限范围内辅助关联。
2. mutation／组件 tag→实际 ArkUI 根节点与宿主实例；tag、节点 handle、RS nodeId 分属不同命名空间，
   需要真实映射与生命周期，不能按数值相等连接。
3. 更新在哪次 ArkUI 工作被消费，依据节点更新和实际任务／事务交接；一批更新可跨帧，
   多次 RN 更新也可汇入一次宿主绘制。挂载结束后的最近 UIVsyncTask 只能是候选。
4. 宿主提交→RS 消费继续使用既有发送方、事务、任务和节点身份；RS→提交→呈现复用 OH 规则。
   不把 RN revision 与 RS vsyncId、CommitLayers 或 PresentFence ID 直接相等匹配。
5. RN 内嵌 WebView、视频或 XComponent 时在组件实例处接相应内容子图，
   以实际 Surface／Buffer 消费关联，不把它们混成 RN 节点提交的一条单线。

任一断点保留局部已证实工作与未知边，不按“时间最近”确证整链。
原生动画可没有当帧 JS 更新；不能把所有显示周期的缺 JS 点位判为 JS 供给不足。

## 5. 根因与可落地建议

所有角色复用同一 CPU、IO、锁、运行时、资源和依赖调查；保留原始第一条根因及统计口径。
同一更新被多个帧引用时不复制其耗时，主线程等待与责任线程执行不简单相加。

| 已取得的关键证据 | 可提出的修改方向 | 必须保留的限制 |
| --- | --- | --- |
| 同实例重复更新同组件、真实 JS／组件调用与无效 mutation | 定位具体更新源，合并业务更新或减少无效 props／布局变化，再比相同操作 | 仅 didMount size 大不足以建议 memo 或删除更新 |
| 挂载批次迟到并跨过所需显示机会，组件创建／布局占主要责任 | 定位该组件的创建、布局或资源路径，按实际依赖调整初始化与关键内容顺序 | 所选实现已有拆分和 FFRT 分支，不能泛泛再建议“所有挂载异步化” |
| 具体同步模块或锁的 owner 与等待链 | 修改实际阻塞调用／临界区，说明线程亲和性和数据一致性风险 | 缺 owner 或调用栈不能命名具体业务方法；不无条件删除同步 |
| RN 更新及时而宿主消费或 RS 后续迟到 | 对已关联宿主阶段给出同一套规则建议 | 不因 RN 是框架就将系统延迟归为 JS 问题 |

## 6. 待实施门禁与未覆盖

先绑定设备包／构建宏并检查事实能力，再建立实例、批次、节点和宿主关系，最后进入共同调查。
仍缺真实设备中 RN surface／revision→ArkUI 消费→RS 事务的完整可采集映射验证，
OHReactMarkerListener 的发射已核对；Hermes／JSVM 的 JS 栈、旧架构及全部组件仍未逐一覆盖。
这些是后续证据与适配缺口，不是已实现支持或可默认补全的数据。

实施后集中验收：同任务号冲突、跨帧拆分、多 RN 实例、UI 同步更新、取消／重试、
无 JS 的原生动画、嵌套 WebView、缺宏／缺端点、仅应用／仅 RS 裁切、共同根因去重与预算取消。
本轮没有修改 ABI、事实契约、UML 类型或生产规则，不运行实现测试。
