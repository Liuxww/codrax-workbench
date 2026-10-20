# Codrax R01 补充研究：绘制与送显机制

## 执行摘要

本目录只补充核验 codex-review.json 指定的 R01 A/B/C/D 项与后续 code_guidance 要求。固定 commit 复用本地只读 Git 缓存。未修改生产代码、上一轮研究文件或分析输出；未运行行为测试。合成向量是待实现规格，机制仍是 Codex 待复核候选。

关键修正：固定 AOSP 路径不止 Surface 默认实现。ViewRootImpl 在有效 SurfaceControl 下创建 BLASTBufferQueue，将其 Surface 转入 VRI Surface；ThreadedRenderer/HardwareRenderer 再把 Surface 交给 RenderProxy 与 CanvasContext。CanvasContext 从绑定的 ANativeWindow 读取 queue-local nextFrameNumber，并把它和 FrameTimeline vsyncId 一起送入 native-window setter。Surface 从成功 connect/queue 的 QueueBufferOutput 维护同一 nextFrameNumber，BufferQueueProducer 将当前帧号写入 BufferItem；该桥仅在同一 Surface/队列生命周期内成立。BLAST 的 BBQSurface 覆写 setFrameTimelineInfo，将 frameNumber/vsyncId 暂存，并只在 acquire 的 BufferItem.frameNumber 精确相等时写入同一 SurfaceControl.Transaction。Transaction 同时携带 queue buffer frameNumber/producerId，SurfaceFlinger 再将 FrameTimelineInfo 传给 Layer。Surface.cpp 默认实现返回 BAD_VALUE 仍成立，但不能据此排除 BLAST 覆写路径。Trace 中的 CanvasContext/BLAST marker 证明元数据配对尝试，不证明 queue 成功、SF 已接收、合成或面板已呈现。

## 对 codex-review.json 的逐项回应

| review 项 | 状态 | 本轮处理 |
|---|---|---|
| AOSP 同 ID 多条 DrawFrames 的多窗口/上下文可能性 | 已解决（源码语义）；运行事实待验证 | 同一精确 vsyncId 关联为 cohort，允许一对多/多对多；有 surface/context 字段才细化到窗口，无字段不按最近时间选一条。旧 T04 过强的 ambiguous 预期被修正。 |
| AOSP Surface BAD_VALUE 之外的实际通路 | 已解决（固定源码链）；设备/Trace 传递仍待验证 | 补入 VRI→BLAST Surface→ThreadedRenderer/RenderProxy→CanvasContext→BBQSurface override→frameNumber 精确匹配→Transaction buffer/timeline→SF Layer。CanvasContext nextFrameNumber 到 BufferItem 的身份只在同一队列生命周期内有效；调用与 setter 返回都不当作送显成功。 |
| generation 字段不是普遍必需 | 已解决（规则修正） | 精确键及替代证据分别说明；BufferQueue frameNumber 受 Surface/producer/queue 生命周期约束。多窗口及多输出作为 cohort 成员保留；缺稳定队列身份时退回 cohort 或无法关联，不强制 Trace 必须含所有 generation。 |
| OH MarshRSTransactionData 与 ProcessCommandUni | 部分解决 | 保留 PerfSage 的设备格式 [pid,index] 候选桥；源码证明 ProcessCommandUni 可输出多组按 PID 选择的 flags。固定上游未找到 MarshRSTransactionData 发射宏，应用到 RS 端到端源码关系仍未证明；添加严格 tuple 解析错误规格。 |
| OH ReceiveVsync、CompThread、PresentFence | 部分解决 | 固定 RS 源码证明 OnVsync(frameCount)→HGM/render params→硬件 task 的 vsyncId，按屏幕选择 Output，并异步投递 CommitLayers。三个 Trace 发射源/线程名映射仍未找到。 |
| AOSP E-A07…E-A10、exact_excerpt、搜索范围、测试状态 | 已解决（follow-up 副本） | chains.md 中 Producer=E-A07、Consumer=E-A08、SurfaceFlinger=E-A09、Fence=E-A10。摘录拆为连续原文；三份文档的搜索范围一致；向量标为未执行。上一轮文件原样保留。 |
| luna_followup：真实 AOSP bridge、多重性、OH 发射源 | 部分解决 | AOSP 源码身份桥已追到 CanvasContext queue frameNumber、BLAST exact match、transaction 和 Layer 内部保存；源码明确支持多窗口/多队列成员。运行时稳定队列身份、设备构建映射与送显事件仍缺。OH 发射点需要进一步公开依赖仓库研究或产品 Trace/源码。 |
| 新增 code_guidance | 结构已补齐；建议仍需运行事实 | 每个机制含实现位置、系统/应用调查位置、条件化 advice_variants、适用版本与 evidence_level。AOSP 队列桥还列出 CanvasContext、ANativeWindow、Surface、BufferQueueProducer 的源码职责和局部帧号边界。复用现有 CodeVersion/CodeEvidence/CodeKnowledgeService/RepairAdvisor/RepairProposal 设计，不新增平行服务。 |

以上状态只表示本轮交付物回应审查的程度，不表示机制通过 review_gate 或已经验证。

## 完成范围

- AOSP frameworks/base：99b01a65cc4c104933788b3143285ab6bae65827；frameworks/native：2827a4a16b0340ecd07c2d5a6c89991799b362bb。
- OpenHarmony arkui_ace_engine：36e564869291f147d2675c1098dae483eca47ba5；graphic_graphic_2d：0fa4396a14a9717472a45ca45f184338760f720a。
- AOSP 仅查 manifest 列出的 Choreographer、VRI、ThreadedRenderer/HardwareRenderer Java、HWUI JNI/RenderProxy/DrawFrameTask/CanvasContext、BLAST、native-window frame ID/setter 与 Surface/BufferQueue/SF/Fence 文件；OH marker 字面检索覆盖固定 ArkUI 和 graphic 两仓库全部 tracked 路径。没有反复通读整个源码仓库。
- PerfSage 原首条根因名称、顺序和统计口径不变；研究只提议追加解释。

## 机制和 code_guidance

mechanisms-addendum.json 保留四个原 mechanism_id，并分别列事实测量、机制解释、版本差异、收益预测和未知事实。code_guidance 是离线准备的版本化 CodeEvidence/RepairProposal 材料：CodeVersion 必须提供组件版本和 mapping_provenance；CodeEvidence 锚定 component_id、commit、文件、符号与行号；RepairAdvisor 只在验证事实满足 advice_variants 条件时提供可选建议。设备构建无版本映射时仅显示固定上游参考，不称为设备准确源码行。条件不满足时只显示机制位置和调查方向，不建议改代码。

单独观察到 postAndWait 耗时不能据此移除同步。只有同帧 RenderThread 调度/执行/等待事实和可映射调用栈支持具体应用调用方后，才可对该调用点给出条件化建议。本文不臆造应用源码位置或收益数字。源代码更新形成新候选并核验；在线运行的分析继续使用冻结版本。

## 未解决问题与下一步

1. 需要目标设备构建的组件版本映射、Trace 配置/完整性和同一 Trace 中 BLAST marker、transaction/SF FrameTimeline 事件。
2. 需要对更多 OpenHarmony 官方依赖仓库按具体 commit 定向定位 ReceiveVsync、MarshRSTransactionData、PresentFence_ 发射者与宏展开。本轮无这些仓库的固定本地只读缓存，不引用未解析分支。
3. 需要真实 Trace 验证多窗口、多输出、进程生命周期、buffer reuse、Fence 身份和时钟转换。
4. Codex 按 review_gate 核验运行事实、关联键、半开区间、重叠去重和独立反例，再决定 C++ 实施范围。本文不批准提案、不修改检测结果。

test-vectors.json 状态为 synthetic_only_not_executed；没有行为测试运行，也没有机制标为通过。


