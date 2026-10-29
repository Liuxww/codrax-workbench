# codrax：10 月 22 日至当前的内存回退调查

## 对照边界

- 旧版：`062e2d410e90953ec34fef202daaf6e2c72b54bf`，2026-10-22 22:06:31，
  10 月 23 日零点前 master 的最后一条提交。
- 已发布对照：`a09f76e1d9d08b35b66b648fdd8d97841f4007a7`。
- 工作区还有未提交的消费者优化、事实提前释放及其他改动，本次不混入上述对照。
- 现场新增线索：同样配置 32 并发，Fence 窗口分析不超内存，版本 Trace 对比超限。
  以下将源码/受控复现与内部真实任务的归因分开，未取得内部进程逐项内存分解。

## 1. 同一 workers 配置允许的完整 unit 驻留数增加

10 月 22 日 `_execute_jobs` 向 `prepared_batches` 传 `max_job_slots=4`，
每个 unit 占 `min(4, 来源数, 剩余槽位)`。当前大批量入口默认每 unit 1 槽，
只有 unit 总数小于 workers 时才分配额外来源加载槽位。

这项语义在 `15a243f4`（10 月 24 日）引入，之后 `c1f6f072` 调整余数分配，
`ef46f548` 在诊断回退后接回。它提升独立 unit 的计算并发，却同时增加完整
SourceSet、查询索引和结果树的同时驻留数；CPU 槽位不是内存租约。

对两份实际 Git 调度器运行相同 40 个受控工作单元，容量均为 32，观察到：

| 每 unit 来源数 | 10 月 22 日活动 unit 峰值 | 当前活动 unit 峰值 |
|---|---:|---:|
| 1 | 32 | 32 |
| 2 | 16 | 32 |
| 7 | 8 | 32 |

这是实际调度器的受控重放，不是 40 份真实 Trace 的内存或吞吐测量。
其中 2 倍/4 倍是活动 unit 数量变化，不是已实测的内存倍率。

当前 `memory_headroom` 只检查采样当时的总 USS 是否低于预算，未给已准入但还未
达到峰值的 unit 预留内存。因此初始 USS 低时可全部准入，随后多个 unit 共同增长；
即使已完成 unit 正确释放，也可能出现远高于旧版的批量峰值。

## 2. IO 目录映射从 unit 内临时对象变成整批常驻对象

`2dc4eb1e`（10 月 24 日）将目录 IO 映射移出有序工具准入。当前
`_execute_jobs` 在开始执行 unit 前，用全部 Trace jobs 的来源构造 `DirectoryMaps`。
构造器逐目录 `self.maps.update(maps)`，没有在相应 unit 完成时删除映射。
完整映射一直持有到 `_execute_jobs` 退出。

10 月 22 日 `_directory_map_records` 在当前 unit 的 IO 请求范围内加载映射，
只返回本次命中的转换记录，完整目录字典随调用结束释放。新路径的内存规模因此可能
从当前 unit 所需目录变成整个批次的全部目录，且映射 JSON 会展开为 Python 字典。

该路径需要 `io_conversion.enabled` 且为 `directory_map`。工作台对已准备的映射
可自动启用此模式。必须通过现场 `stage=io_map_load` 和目录/映射大小确认影响；
不能把所有 Trace 都假定为独立目录，也不能在没有启用时将内存归因于它。

对相同合成映射（64 个目录，每目录 5000 项）用两版实际适配器测量：旧版每次只
请求当前目录的一个身份，保留所有命中结果；新版构造全局 DirectoryMaps 后执行
相同身份查询。两边均成功映射，旧版整张映射不随命中结果存活，新版 64 张全部存活。

| 指标 | 10 月 22 日 | 当前 |
|---|---:|---:|
| 查询完成后 Python 存活分配 | 64,818 bytes | 125,813,615 bytes |
| Python 峰值分配 | 2,355,765 bytes | 126,159,364 bytes |
| 仍持有的完整目录映射 | 0 | 64 |

该实验为串行适配器生命周期对照，不是 32 并发真实 Trace 的峰值比较。
Python 分配由 tracemalloc 观察，未将其开销混作实际业务 USS；不按此比例外推现场。

## 3. Fence 线索为什么支持上述定位

`mode_execution.run_rows` 按来源构造 `sources=[source]` 的窗口 unit；
版本 Trace 对比通过 `source_batches` 保持目标/基线及共享用例来源在同一个 unit。
`_execute_jobs` 的目录 IO 批量映射仅针对 `kind=trace`，Fence unit 不走该路径。

原生 `plan_scopes` 仅对 kind=trace 自动生成全 Trace 检测范围；显式 Fence
窗口按授权行建调查范围。但两条路径都会加载来源事实，不能解释成 Fence 只解析
窗口内原始事件或完全没有人口验证。相同 32 槽不代表相同来源、调查人口或中间结果量。

## 4. 不应误列为新增泄漏的情况

- 两版 `load_sources` 都会在 unit 内持有完整已加载 Store；没有发现后来简单删除了
  “unit 返回时销毁 SourceSet”这项约定。当前纯 Trace 检查点路径主要返回登记引用，
  不是将每个已完成 unit 的完整 Trace 结果追加进全局列表。
- 旧版与当前均使用 USS 作为运行预算指标，本次日期对照不是 RSS 切 USS。
- `12a811f3` 的 90% 交付截止能解释提前停止，却不能解释物理内存为何增大；该策略
  已由 `a09f76e1` 撤销，不能把撤销截止当作内存峰值已经修复。
- 独立 OH RS 人口是 Trace 特有的后续新增路径，会与 UI 结果/查询生命周期重叠，
  仅对启用的 OH/all 来源成立。需要对应阶段日志，不能无条件算作现场主因。

## 验证记录

独立源码、原生构建、脚本及输入/输出证据均保存在
`G:\codrax_test\outputs\memory-audit-1022`。真实 Trace 不加入 Git。
调度对照见 `scheduler-comparison.json`；IO 驻留对照见
`oct22-io-measurement.json` / `published-io-measurement.json`。

两版 Git 原生源码均使用 G 盘 LLVM、对应版本的 canonical 构建脚本构建，
分别编译 76 / 83 个生产模块，并实际执行相同原生 C ABI。原始两份 Trace 为
447,222,101 / 220,407,962 bytes，实算 SHA256 与原任务冻结清单一致，见
`input-proof.json`。配置、来源顺序、unit/attempt 身份和执行槽相同（1 槽），
两版各自使用独立事实目录；构建全部结束后才在独立进程串行测量。

为隔离内核，与两版都支持的 `perfsage_execute_analysis_unit` 直接对照，
不在采样期间构建 Python 结果 DOM；响应按 64 KiB 写盘。没有把新版的压缩检查点
与旧版全量响应混比。此实验不是两版生产发布管线的端到端峰值测量。

| 单 unit 原生测量 | 10 月 22 日 | 当前已发布 |
|---|---:|---:|
| 峰值 USS | 3,759,624,192 bytes | 3,632,529,408 bytes |
| 峰值私有提交量（Windows） | 3,909,693,440 bytes | 3,776,704,512 bytes |
| 释放结果后的 USS | 39,768,064 bytes | 38,559,744 bytes |
| 未压缩原生响应 | 184,878,484 bytes | 287,398,855 bytes |
| 本轮墙钟 | 203.00 s | 290.30 s |

两边均正常返回（code=0），均有 22 条 finding，观测 ID 顺序一致。
该样本未出现单 unit 峰值数倍恶化，也未观察到释放后仍残留整份 Trace 的 GB 级
工作集；不能由单个 Windows 样本排除内部 Linux 的其他生命周期问题。
各版本使用自身 canonical 构建参数（包含 Windows CRT 链接差异），未清系统页缓存，
每版仅一次，不据约 3% 的峰值差异或墙钟差异宣称稳定改善/退化比例。

另有明确的输出膨胀：未压缩响应增长 102,520,371 bytes（约 55.45%）。逐 finding
流式分析显示，`result` 增约 14.69 MB，`aosp_frame_context_components` 增约
13.18 MB，`native_frame_work_facts` 增约 9.80 MB；`wait_chain` 和
`sleep_investigation` 各增约 6.40 MB。详证沿既有嵌套/副本位置放大，
但这些是输出字段编码体积，不是可相加的独占 USS，也不是内部 114 GB 的直接分解。
当前生产检查点另有共享字段/子树编码，不能把上述原始字节数当作实际检查点大小。
见 `finding-field-comparison.json` 与两版 `measurement.json`。

## 优先修复方向与现场边界

先处理来源/驻留准入约束，避免同一 32 槽设置无意中容纳 2–4 倍完整 unit；
再收回整批 IO 字典的生命周期，复用既有 unit 生命周期或磁盘索引按需查询。
详证膨胀单独按共享引用和现有行存储消费者边界处理，不通过删除证据或调整根因
来压低结果体积。以上是调查结论和后续方向，本次没有实施运行行为修复。

源码与实验能确认两项新增驻留机制；内部 114 GB 的实际贡献比例仍须结合
`stage=case_admission ... peak_units/peak_reserved_slots`、每 unit 的 `sources`，
以及 `stage=io_map_load ... directories` 和映射文件规模判断。
本次未运行内部 400 Trace、未部署或重启服务，也未修改内部运行任务。
