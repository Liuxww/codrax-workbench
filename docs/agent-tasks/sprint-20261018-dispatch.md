# 任务分发入口：设计与实施 V2

请直接使用 [人工逐步执行清单](implementation-v2/human-checklist.md)。

当前已收敛到用户确认的五条主线，只服务丢帧、启动慢、操作响应慢。清单包含45个实施/集成子任务，另有[32个并发研究专题和8个审查组](implementation-v2/research-parallel-checklist.md)。每一步都有：

- 发给哪个固定名字的 Agent，以及回原会话还是建立会话。
- 推荐使用 DeepSeek v4.1、GPT 6.1 sol 或 GPT6 Astra，以及需要的能力。
- 哪些前置交付必须就绪，哪些任务可以连续派发。
- 一段可直接复制的完整指令。
- 收到什么产物和检查结果才算该步完成。

不再按原18个大方向全部开发。分布式、差评联动、外部机器人/MCP、应用自动补丁和独立配置重构移出当前派发范围。完整边界见[五条主线与架构对应](implementation-v2/priority-and-depth.md)，没有按天安排或每日要求。

## 从哪里开始

打开清单，把步骤1 G00发给“领航·总控与契约”，模型选 GPT6 Astra。已有A00会话就直接接续，保留其台账和产物。

收到G00-ready清单后，按顺序发送已就绪步骤；遇到未完成前置先跳过，继续发其他独立任务。同一角色上一个任务尚在修改文件时不要再发下一项打断。

R00完成研究包后，按研究清单宽并行派发。通过审查的专题立即交实现，不必等所有OH/AOSP研究完成。研究Agent不编辑共享内核，确定性实现由已认领owner负责。

## 其他参考

- [名字与逐任务模型推荐](implementation-v2/agents-and-models.md)
- [已有设计与实现盘点](implementation-v2/design-inventory.md)
- [设计补充与接口约定](implementation-v2/design-addendum.md)
- [具体实施任务](implementation-v2/work-items.md)
- [V2执行规则](implementation-v2/README.md)
- [原角色范围](sprint-20261018-assignment.md)：只作为职责和文件边界参考，具体派发以V2为准。

已有RS2、A00及其他在途成果继续沿原所有权交接，不因任务书升级重复开发或覆盖。
