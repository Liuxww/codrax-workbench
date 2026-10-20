# 平台知识基座：证据先于建议

PerfSage 使用官方公开文档作为**语义和证据来源**，不将文档文字直接等同于 Trace 事实，也不因出现一个打点就输出根因。当前覆盖是按能力挑选的可审计子集，**并非**声称已完整吸收两个目录的所有页面。

## 知识分层

| 层 | 当前接入 | 输出边界 |
| --- | --- | --- |
| Trace/DFX 事实 | 文本和官方转换后的 `.sys` 统一进入 vNext 事实模型；调度、唤醒、函数区间、Binder 端点、I/O、频点分别记录 | 缺事件或采集 tag 只能记为证据不足，不能记为机制不存在 |
| 平台语义 | `platform_knowledge.py` 识别有辨识度的 OpenHarmony ArkUI/RS 点位，提供阶段和官方来源；Android 继续使用现有 AOSP/Android 点位与机制卡 | 点位只能标注观察到的阶段，不能凭时间相邻连接应用帧与 RS/送显 |
| 分析与显著性 | 以现有跨帧统计、目标/基线差异、帧内确定性分支为准 | 统计观察不自动升格成因果结论 |
| 优化建议 | 经证据与平台匹配的知识卡给出候选方向，附所需检查和禁止性推断 | OpenHarmony 文档与商业 HarmonyOS 的实现不可无条件等同 |

## 官方入口与已落地子集

- [OpenHarmony 性能目录](https://github.com/openharmony/docs/tree/master/zh-cn/application-dev/performance)：目前接入[常用 Trace 使用指导](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/performance/common-trace-using-instructions.md)中明确列出的 `OnVsyncEvent`、`FlushVsync`、`UITaskScheduler::FlushTask`、`FlushLayoutTask`、`FlushRenderTask`、`FrameNode::RenderTask` 和 RS 合成点位。它们进入候选提取与帧阶段标注，并在机器结果中保留来源。
- [OpenHarmony DFX 目录](https://github.com/openharmony/docs/tree/master/zh-cn/application-dev/dfx)：目前接入 [HiTrace 采集与 tag](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/dfx/hitrace.md)、[HiTraceMeter 格式](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/dfx/hitracemeter-view.md)及[主线程超时事件](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/dfx/hiappevent-watcher-mainthreadjank-events.md)的证据需求。`required_trace_tags()` 可按待查事实给出采集计划，不能反向推断采集时实际开启了哪些 tag。
- Android 底座仍由 `knowledge/official_sources.json` 中 Android Developers、AOSP、Perfetto 原始资料及现有确定性分析分支构成；平台专属点位不跨平台套用。

## 下一批扩展准则

每纳入一篇官方文档，先定义适用平台和版本、可观测字段、解析测试、事实到结论的必要条件、缺失证据的行为、来源链接。优先补齐 `docs/openharmony-trace-semantics.md` 已记录的 API 19 前后 HiTraceMeter `B/E/S/F/C` 解析兼容与真实 `.sys` 回归；该缺口未通过真实数据验证前，不把异步 marker 配对失败当成原始 Trace 缺失。页面优化建议只在能定位具体线程/函数/阶段且影响范围可核验时引用。
