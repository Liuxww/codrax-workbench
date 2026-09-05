# JIT 编译专家决策手册 1.0

适用类别：`jit_compilation`。上游负责确认JIT影响和`impact_ms`，PerfSage只负责选择解决路径。

## 机制边界

ART同时使用解释执行、JIT与AOT。JIT会记录运行时Profile，后续由Profile引导AOT；因此不是所有JIT活动都应被关闭，也不应把所有代码全量AOT。

Baseline Profile与Startup Profile职责不同：

- Baseline Profile描述关键代码路径，使ART能够对命中路径执行Profile引导AOT。
- Startup Profile是启动路径子集，供R8优化DEX布局；仅用于启动，不代替Baseline Profile。
- `system_server`与boot classpath使用系统Profile和dexpreopt，不套用普通应用的Profile插件方案。

## 决策分支

| 分支 | 当前证据 | 主建议 |
|---|---|---|
| Profile交付失败 | Profile缺失、未嵌入或DEX不匹配 | 修复release产物、版本校验与speed-profile编译链路 |
| 系统运行时 | `system_server`、zygote、boot classpath | 多设备聚合boot image/system server Profile并接入dexpreopt |
| Code cache压力 | JIT code cache collection/GC | 治理动态变体和低复用编译浪涌；稳定路径进入Baseline Profile |
| 启动CUJ | 启动、冷启、热启等场景 | 自动生成Baseline Profile，并生成精简Startup Profile优化DEX布局 |
| 普通交互CUJ | 已知应用、用例或原子操作 | 为真实可重复交互自动生成最小Baseline Profile |
| 上下文不足 | 只有JIT影响时长 | 先按process与场景确认产物所有者，不输出全局编译参数 |

## 禁止建议

- 不能从`frame_func_info`中的一个方法直接手写Profile规则；方法必须由可重复CUJ采集。
- 不统一使用`speed`编译所有应用或系统模块。
- 不关闭JIT，不修改全局JIT阈值、code cache大小或ART参数。
- 不为低频、动态或错误分支无限扩大Profile。
- 不把debug或benchmark产物状态当作release生产交付状态。

## 当前输入能力

首版不要求上游提供被JIT编译的方法。PerfSage使用已有`scenario`、`process_name`和`frame_func_info`完成责任域与源码入口定位；场景存在时输出CUJ级具体改法，场景缺失时安全降级。Profile状态和JIT code cache线索属于可选增强事实，不是初版强制字段。

公开资料链接由`src/perfsage/knowledge/official_sources.json`统一维护，并随专家决策输出。
