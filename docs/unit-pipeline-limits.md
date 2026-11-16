# Unit 流水线运行额度契约

本配置扩展只调整既有组件的运行额度，不改变原生输入、分析身份、证据规则、
匹配/归并顺序或组件关系。Python 编排与 C++ 计算的边界不变。

## 配置与传递

- `limits.prepare_workers`：工作台任务准备，不是 unit 准备。
- `limits.download_workers`：source 下载额度，本次不改变。
- `limits.unit_prepare_workers`：unit 输入准备上限，默认 16，范围 1～64。
  调度器按任务获配的 `workers` 封顶，写入该任务冻结的
  `projection.runtime_storage.unit_prepare_workers`，再随 import manifest 的
  `_runtime_storage` 传至既有 source-prepare executor。它不占 compute 槽。
- `storage.queue_units`：完成结果缓冲数量；未显式指定时取
  `max(2 * writers_per_disk, 冻结的 unit_prepare_workers)`。
- `storage.queue_bytes`：已入队对象的估算字节上限，默认仍为 256 MiB。
  完成结果、解析中的事实和提交前等待者不是同一个预算，不能把它当作整个进程 RSS 上限。
- `storage.writers_per_disk`：实际 writer 并发，本次不改变。

旧冻结任务没有新字段时，保留原 `min(workers, 8)` 准备并发和原队列默认。
显式的队列配置始终优先。`_runtime_storage` 不进入原生观察/缓存身份；
跨代码版本任务仍按既有引擎修订检查，不增加恢复兼容豁免。

## 所有权与背压

完成缓冲有空间时，既有 writer future 接管结果，计算执行线程可继续处理下一 unit。
数量或字节额度满时仍阻塞交接；不新增无界等待队列或额外提交线程。
单个超额结果仍只能独占进入，其他结果必须等待。

原始输入与驻留字节在提交成功、原生读者退出及既有清理条件满足后才释放。
取消和失败不提前删除恢复输入。writer 退出仍等待已接管任务执行清理。
扩大缓冲不增加 Trace 副本、spool 或结果写入次数。

仅队列数量/字节参数可在相同布局下调优，影响之后冻结的任务。
目录和 writer 配额仍要求显式迁移，避免进程共享额度不一致。

## 验证与观测

先固定 compute/download/writer/字节额度，对比准备 8 与 16；再单独比较完成缓冲容量。
Linux 模板的 32 unit / 2 GiB 是显式调优示例，不是取消内存背压。
已有 deployment 须合并字段，保留原目录和 writer 配额。

`source_prepare_steps` 汇总获取、staging、校验、容器解码、写出、转换和官方导出的墙钟耗时。
校验耗时包含在 staging 内，不能重复相加，也不能作为 CPU 占比。
验收看整批/尾部耗时、ready 供给、交接等待、资源峰值和输出一致性，不能以线程数代替提速。
