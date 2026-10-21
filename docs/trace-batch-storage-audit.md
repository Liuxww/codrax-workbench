# 批量 Trace 存储与等待审查（2026-10-21）

本次只修改 Python 运行调度、持久化 IO 和诊断。事实解析、范围、匹配、根因、统计和
预算仍由原有 C++ 内核承担。未读取现场真实 Trace，不能据此认定服务器 100–200G 的
目录构成或给出实际 4000 份任务的提速比例。

## 数据消费者

| 数据／字段 | 实际读取位置 | 本次处理 |
| --- | --- | --- |
| `native-unit-checkpoints/*.json` 中 `analysis` | C++ `unit_population` 的 native receipt 校验、汇总和匹配；Python 成功重放、续查 | 保留，不能按网页是否展示裁剪 |
| `receipt`、`receipt.payload` | C++ 归约、派生结果交付、模式回调、历史及一致性验证 | 保留；与 analysis 有部分重复不代表可直接删除 |
| `continuation`（含 assets、population、investigation、budget_receipt） | `native_execution` inventory 资产复用、`_resume_state`、`run_continuation`；C++ 续查 | 完整保留，含失败／部分完成状态 |
| 顶层 `diagnostics` | `native_execution` 在保存前读取 source 解码计数并写日志；归约、报告、恢复均无读取点 | 不再写入持久回执；实时 ABI 返回仍可使用，旧回执仍可读 |
| 身份、schema、attempt、未知扩展字段 | 文件及请求身份校验；后续版本的兼容消费者 | 保留 |
| `native-facts/*/facts.psfacts` | C++ 事实恢复、未标注数据的后续分析和显式续查 | 保留现有保护规则；有续查资格的回执会保护整个目录，当前并未证明这些字节无用 |
| `analysis.json` | 报告、历史、统计、对账；`ResultReader` 索引与证据池 | 保留；已使用按字段／finding 读取 |
| `analysis-frame-explanations.json` | `external_report` 的帧解释及显示元数据 | 保留；报告不需要重新解析原始 Trace |
| `reconciliation.json` | D4 对账与反馈复现工作流 | 保留，具有显式消费者 |
| `codrax-metrics` | `codrax_runtime` 与 Agent 速度监控 | 保留有界摘要；原清理测试把它当临时目录的期望已纠正 |

普通汇总先校验每份完整回执的大小和 SHA-256，再解析 JSON，并消费业务分析与回执。
它不只是读取一份小摘要。最终报告主要读取 `analysis.json` 和帧解释快照，不遍历
`native-facts`。因此回执体积增加会提高汇总读盘／散列／JSON 解析成本，而事实缓存
保留首先影响磁盘容量、工作集与 IO 竞争；两者不能混为一个原因。

## 已确认的写放大与优化

旧 `_save_outcome` 先将完整 JSON 写到临时文件，随后在 publication gate 内读取该
文件并复制到第二份临时文件，fsync 后替换目标。对 N 字节回执提交约 2N 字节的
payload 写入；临时文件还可能位于不同卷。

现在分段编码、SHA-256 和大小计算直接写到目标目录的私有临时文件。原 continuation
校验通过、publication gate 及取消检查接受后，flush/fsync/close，再原子 rename 同一文件。
同样的持久内容只写一次，不在 gate 中复制大回执。不省略 fsync、校验或恢复状态；
Windows 共享拒绝重试仍为原有六次。引用文件继续在 outcome 成功提交后单独原子保存。

持久字段仅移除顶层 execution-only diagnostics。首次回调和新旧回执的重放回调都使用
相同的持久业务视图。其物理 SHA 会变化，下游指向该文件的 `asset_ref.sha256` 随之变化；
原生对照仅允许这些已验证物理引用变化，结论、完整证据、计数、预算与恢复状态必须一致。

## 并发为何可能不足

- 部署配置 24 仍服从已有 bulk 队列的四分之一小任务保留，普通新批量任务最多分到 18。
  本次不取消这一交互配额；应以日志 `allocated_workers` 为实际租约。
- Python 原来按单元来源数预留槽位，C++ `load_sources` 已有上限为 4。
  例如 24 槽、每单元 12 份来源，原来可同时开始两个单元，来源加载至多 8 路。
  当前原生组合入口传入 `max_job_slots=4`，同一租约可开始六个这样的单元；不拆分用例、
  目标／基线或更改业务顺序。通用调度器默认行为及旧共享缓存的串行屏障保持。
- 全局原生归约生产入口仍最多使用 2 路回执读取，并受既有 64 MiB 在途 raw 窗口限制。
  单个超限回执仍完整串行读取；后续全局业务 pass 也不能由配置 24 自动变成 24 路。
  本次不扩大内存窗口或改动 C++ 归约算法。
- 内存 headroom、驻留原始文件预算和工具按序准入仍可产生等待。新增
  `case_admission_wait` 区分前两类等待；`unit_phase` 和 `execution_occupancy` 分开记录
  source_prepare、native_execute、tool_transport、checkpoint_write。`peak_units` 是同时进入
  阶段的单元数，`peak_reserved_slots`／`reserved_slot_s` 是预留量，不能当作 CPU 利用率。

## 只读现场诊断

```bash
python scripts/inspect_trace_run.py /实际路径/data/e/外层ID/e/内层ID
```

按一级目录统计文件逻辑大小、文件数及去重 inode 的字节数，跳过符号链接／junction。
仅有界读取 `native-unit-order.json` 和 `result-retention.json`，不解析大型回执、Trace、
事实缓存或 analysis 文件。输出续查保护是否存在及回执声明总字节数；不执行删除。
逻辑字节不是压缩／稀疏／reflink 文件的实际物理占用，活跃目录的快照也可能变化。

## 验证与测量范围

原生 ABI 对照覆盖五份合成 Trace、目标及基线、24／4 单元槽位，以及旧完整／新精简
回执的 execute → SHA 引用 → reduce → 恢复状态，另验证字节损坏仍被拒绝。

合成微基准 `outputs/trace-storage-synthetic-benchmark.json`：24 份回执中，相同精简内容的
payload 写入从 21,861,704 降至 10,930,852 字节，减少 50%；包含人为构造诊断块的旧内容
为 15,993,004 字节，新内容 10,930,852 字节。该诊断占比不代表真实 Trace。
该次微基准新路径墙钟 3.87 秒，旧完整路径 3.62 秒、旧精简路径 3.20 秒，未显示小样本
墙钟提速，不将写入字节改善冒充实际端到端提速。

4000 个合成来源描述符（334 个完整单元、24 槽）的准入模型中，可并行的模拟来源加载
从峰值 8 路变为 24 路，消费顺序保持。模型使用 sleep，不是实际解析、CPU 饱和或
4000 份 Trace 的生产验收。现场总耗时与 100–200G 具体来源仍需新日志及目录统计验证。

最终扩展回归为 133 passed、2 skipped、9 failed。将未修改 HEAD 的源码和测试独立导出，
在相同环境复跑后，9 项失败集合完全一致：两项工具测试仍使用旧构造签名、一项阶段测试
引用已迁移的入口、六项归约进度测试所需的 observed ABI 未包含在当前 DLL 中。
本次新增原生 execute／持久化／reduce 对照已通过；未把旧库不支持的进度接口当作验证通过，
也未修改冻结输出或为通过回归增加静默回退。相关 UML 三个视图校验及 diff 空白检查通过。
