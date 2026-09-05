# 615dd65 之后的能力增量

本清单只记录需要由 Codax Engineering 适配或理解的功能变化，不包含开发工具、缓存、编辑器配置和二进制文件变化。

## 1. 输入契约与语义修正

- 一个根因一个独立 `context`；同一帧三个根因分别进入聚合，不能只保留 Top1。
- `root_cause_id` 只用于根因实例追踪；方案路由使用 `perfsage_category`。不同根因允许使用相同 category。
- 正式来源只有 `rule_confirmed` 与 `codrax_validated`。`oss_fallback` 只是前端补足展示条数的行为，不进入统计或方案挖掘。
- 使用 `function_name`、`frame_func_info`、`io_file`；不再要求 `frame_id`、`trace_points`、`call_stack_functions`、`io_files`。
- `cpu_load` 保留内部通用字段名，但从 us 转为 ms 后再传给 PerfSage。
- 唤醒链可以传阻塞主线程的线程统计，不得伪造“谁唤醒谁”的有向关系。

## 2. 类别关系与专家决策手册

- 固化 12 类：`priority_inversion`、`cpu_scheduling_delay`、`shader_compilation`、`gc_long_pause`、`jit_compilation`、`compute_supply_shortage`、`phase_high_load`、`gpu_long_task`、`synchronous_binder`、`sleep_blocking`、`lock_contention`、`io_blocking`。
- `priority_inversion` 是 `sleep_blocking` 的特例；只有阻塞关键线程以 Runnable 为主时才成立。
- Running、Runnable、Sleep、D、IO 状态采用不同决策分支；`mean_supply` 只解释 Running，不能解释 Runnable。
- IO 需要 `io_file` 及次数；D 状态尽量传 `caller`；Binder 聚合结论之外保留逐线程 `key_thread_info`。
- 禁止“减少耗时”“降低负载”“缩减归因耗时”等复述问题式建议。每条建议必须命中专家分支、给出机制、动作、风险和证据缺口。

## 3. 稳定输出与可观测性

- 每帧必须恰好输出一条优化建议；版本/应用/用例/操作级建议从帧级结果抽取。
- 模型关闭、超时、空响应、非法 JSON 或校验失败时，必须走确定性降级并继续生成报告。
- 初版每版本最多一次模型调用，避免内网模型排队放大总耗时。
- 增加输入契约、候选聚合、代码检索、知识选择、模型调用、模型校验、确定性降级、报告生成等结构化诊断事件。
- 日志只记录数量、状态、耗时和原因码，不记录 Trace、源码、证据原文或业务标识。

## 4. 大代码仓检索

- 支持传入 framework 等高层代码目录，建立可复用索引；跳过测试、生成物、构建产物和无关目录。
- 结合 Trace 点位、函数名、线程、category 和证据检索窄代码窗口，禁止把整个代码仓送给模型。
- 无权限、未命中时回退为机制级建议，必须明确“未找到/无权限”，不得伪造内部文件或符号。

## 5. 报告与证据

- 帧页在“分析结论”下方展示轻量优化建议和预计优化时长。
- 聚合层建议按影响帧数排序，不使用自造分数。
- 每条建议可展示 `reference_materials`：公开文档或 Android 16 AOSP 源码文件、符号和本地行号。
- 已内置 Android 16 核心源码快照及同步/校验脚本，覆盖绘制、调度、Binder、消息循环、输入窗口、生命周期、Fence、ART/GC/JIT、LMKD、存储等机制。

## 6. 离线研究雷达

- 新增定期、离线的论文候选更新流程，仅保存元数据、摘要和摘要原文技术点。
- 论文候选不能在报告运行时更新，也不能未经人工审核自动进入确定性知识库。
- 当前种子只用于验证机制；内部初版只需保证运行链路不依赖它。

## 7. 测试策略

- 保持现有 69 项快速测试与 122 项完整回归，不继续堆叠重复测试。
- 新增 D0–D8 门禁只是选择并复用已有测试，同时校验内部真实生产入口生成的合成验收 JSON。

