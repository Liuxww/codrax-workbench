# GC 长耗时专家决策手册 1.0

适用类别：`gc_long_pause`。该手册只负责把上游已确认的 GC 根因转换为解决建议，不重新判断根因。

## 决策入口

PerfSage优先读取可选`gc_name`，其次读取`frame_func_info`源码锚点和当前帧Top CPU线程：

| 分支 | 识别线索 | 优先改动 |
|---|---|---|
| 显式GC | `GC Explicit`、`System.gc` | 删除关键路径显式回收依赖；确有资源收缩契约时移至生命周期维护边界 |
| 挂起延迟 | `time to suspend`、`suspend all` | 拆分长JNI、无界循环和大临界区，缩短到达安全挂起点时间 |
| 分配失败 | `GC for alloc`、allocation failure | 降低大数组、Bitmap、缓冲扩容峰值，并解除跨生命周期持有 |
| Young/Sticky | Young、Sticky | 清除每帧或紧密循环的短命对象抖动；按脏数据更新 |
| Full/压缩 | Full、Mark Compact、Homogeneous space compact | 降低存活集和大对象峰值，避免新旧资源同时驻留 |
| 收集器转换 | Collector transition | 避免状态切换与批量初始化、缓存重建、资源释放重叠 |
| 并发堆任务CPU | `HeapTaskDaemon`为高负载线程 | 降低同期分配率和构建浪涌；保留Daemon正常调度 |
| 名称不足 | 只有GC影响时长 | 用真实源码定位触发类型；定位失败时保持条件式建议 |

## 强制边界

- ART并发GC总时长不能全部视为Stop-The-World暂停；`time to suspend`要单独处理。
- 对象池不是默认答案。只有创建昂贵、命中率高、清理成本可控时才考虑，并必须限制容量、避免全局锁和跨帧脏状态。
- 不统一建议扩大堆、修改ART参数、手动GC或压制`HeapTaskDaemon`。
- 没有源码证据时不编造对象类型、分配函数和泄漏所有者。
- 缓存与复用必须定义容量、失效、一致性和生命周期。
- 长时间或无界JNI不能为了降低调用开销标记为`FastNative`或`CriticalNative`。

## 当前数据契约

`impact_ms`始终由上游提供。`gc_name`是可选增强字段，不存在时仍能输出保守建议。`frame_func_info`用于检索主线程或渲染线程的真实入口；Top CPU线程可区分`HeapTaskDaemon`并发竞争，但不能证明全部Daemon时间都是可优化收益。

## 公开依据

- Android Runtime与AOSP GC调试资料：并发复制、暂停与`time to suspend`语义。
- Android内存与慢帧资料：关键循环分配抖动、`HeapTaskDaemon`及降低memory churn。
- Android内存管理资料：对象池可能因同步、清理和扩大存活集而适得其反。
- Android Debug API：可选运行时GC次数、耗时、阻塞GC和分配/释放统计。

具体链接由`src/perfsage/knowledge/official_sources.json`统一维护并随专家决策输出。
