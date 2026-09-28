# Codrax Trace 参考与复用边界

PerfSage vNext 以本地 `F:\codrax\codrax\internal\tracequery` 为 Trace 语义参考实现。Codrax 使用 MIT License；当前 PerfSage 没有复制其大段 Go 源码，也没有把它的 `internal` 包当成可直接链接的公共 API。

## 已核对并采用的语义

| 能力 | Codrax 参考 | PerfSage 状态 | 边界 |
|---|---|---|---|
| ftrace 外层记录 | `parse.go` 的严格事件外壳与质量闸门 | 已实现文本 ftrace 子集 | 损坏行会撤销后续连续性，不伪造跨损坏区间状态 |
| sched_switch / wakeup | scheduler typed-field 与完整性测试 | 已实现状态区间、唤醒来源 | 唤醒者不是阻塞 owner；无事务/锁证据不升级为根因 |
| 同步 / 异步 marker | trace mark 完整性、嵌套与异步身份测试 | 已实现 B/E 同步栈；S/F 仅按 `(pid, name, cookie)` 精确配对，允许跨线程结束 | 同步栈与异步区间保持为不同事实；重复身份或缺失端点不会被猜测配对 |
| 帧阶段 | `BuildFrameTimeline`、role authority 测试 | 已输出完整 frame-like marker 的轻量时间线 | 相邻边明确标记 `temporal_sequence` / `causality=unproven`；官方 frame ID 仍不完整 |
| CPU 供给 | supply / runnable、`cpu_frequency_census.go`、frequency-limit 与 idle 测试 | 已提供并发 Running 线程候选、持续有效的频点区间、CPU 最高频率约束、严格配对的 CPU idle 区间及目标/基线差异 | 频率单位沿用 Trace；没有同 CPU 或版本差异证据时不宣称抢占/限频根因；idle 缺端点时不以 EOF 补齐 |
| IRQ / softirq / IPI | `interrupt_integrity.go` 的 typed lane | 已按事件族、CPU、向量严格配对，并与目标线程同 CPU Running 片段求交 | 入口或出口损坏不跨 lane 补配；只有同 CPU 重叠才升级为中断占用证据 |
| Binder / 锁 / IO | typed pairing、owner 与完整性闸门 | Binder 唯一 typed 端点与 block IO issue/complete 已实现；锁 owner、IO 文件归属未实现 | Binder 端点配对不等于等待 owner；不能只靠函数名或 D 状态猜测 |
| DMA fence | 事件分类与完整性处理 | 已接受适配器明确声明的 present 信号；Trace 内自动识别待平台适配 | 不按名字把任意 fence 当 present fence |

## 为什么不直接调用 `internal/tracequery`

Go 的 `internal` 包不能被仓库外代码稳定导入；Codrax 的 `--tracediag` 面向诊断脚本和人类审查，不是 PerfSage 所需的版本化批量事实 API。vNext 当前使用独立 Python 解析器完成最小闭环，后续若要直接复用 Codrax，应先在 Codrax 侧暴露稳定的 JSON/Arrow 批量事实导出协议，或将双方共同语义下沉到独立库。

## 移植规则

1. 每种事件先核对 Codrax 实现、测试和真实 Trace 样例，再编写 PerfSage 适配器。
2. 同时移植完整性闸门和反例测试，不能只复制成功路径正则。
3. 输出保留原始行号/偏移、时间域、质量与能力状态。
4. 未验证能力返回 `unsupported`、`candidate` 或 `insufficient`，不生成确定根因。
5. 若未来复制受 MIT 保护的实质代码，必须在对应文件和发行物中保留许可证声明。
