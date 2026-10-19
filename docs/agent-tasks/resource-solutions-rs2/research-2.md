# RS2 Agent 2 研究：原生 IO 访问事实、发射/完成关系与责任边界

2026-10-18。本轮只回答“现有输入实际能解码什么、还缺什么、缺的字段最小采集要求”，
不把内核文档里存在的事件当作本工具已经采集或已经解码。基线是开工时的工作树（不是
Git HEAD）；开工文件 hash 与副本在 `rs2-agent2-build/before/`。

## 1. 已核对的公开源码（固定版本）

下列源码本轮实际取回并逐行核对打印格式与字段来源，不是凭记忆：

| 来源 | 核对结论 |
| --- | --- |
| [Linux v6.6 block.h](https://github.com/torvalds/linux/blob/v6.6/include/trace/events/block.h) | `block_rq` 类（insert/issue/merge/io_start/io_done）打印 `"%d,%d %s %u (%s) %llu + %u [%s]"`，字段为 `dev, sector, nr_sector, bytes, rwbs, comm`，`__printk` 里 `%s` 依次为 `rwbs`、`bytes`、`cmd`、`sector`、`nr_sector`、`comm`；`block_rq_completion` 类（complete/error）打印 `"%d,%d %s (%s) %llu + %u [%d]"`，字段为 `dev, sector, nr_sector, error, rwbs`；`block_rq_error` 与 `block_rq_complete` 是同一事件类。`block_bio_*`、`block_split`、`block_bio_remap`、`block_rq_remap` 另属其他事件。 |
| [Linux v5.10 block.h](https://github.com/torvalds/linux/blob/v5.10/include/trace/events/block.h) | 两个事件类的打印布局与 v6.6 完全一致（`%u (%s)` 段同样存在）。 |
| [Linux v4.19 block.h](https://github.com/torvalds/linux/blob/v4.19/include/trace/events/block.h) | 仍为 `"%d,%d %s %u (%s) %llu + %u [%s]"` 与 `"%d,%d %s (%s) %llu + %u [%d]"`；说明文本位置布局在 4.19–6.6 之间稳定，但仍按版本逐条核对，不假设其他版本。 |
| [Linux v6.6 filemap.h](https://github.com/torvalds/linux/blob/v6.6/include/trace/events/filemap.h) | `mm_filemap_op_page_cache` 打印 `"dev %d:%d ino %lx pfn=0x%lx ofs=%lu order=%u"`；`ofs = folio->index << PAGE_SHIFT`，是**页缓存页/folio 位置**，`order` 是 folio 阶；`mm_filemap_add_to_page_cache`/`delete_from_page_cache` 共用该类；另有 `filemap_set_wb_err`、`file_check_and_advance_wb_err`（带 dev/ino）。 |

`sector` 与 `nr_sector` 的单位是块层 512 字节扇区（`nr_sector = 字节数 >> 9`），所以
`offset_bytes = sector * 512`、`length_bytes = nr_sector * 512` 是精确整数运算，不是推断；
本轮实现对超出 signed 64 位的乘积**不裁剪**，保留 `sector` 并让字节范围缺失。

`rwbs` 字母由 `blk_fill_rwbs` 生成（`R` 读、`W` 写、`D` discard、`F` preflush/FUA、
`A` readahead、`M` meta、`S` sync、`N` noidle）；本轮只把它投影成方向码，未识别的字母
保留为未知，不按猜测分类。

## 2. 现有输入与真实解码能力的对照矩阵

“文本 ftrace”指 PerfSage 的 atrace/ftrace 文本通道路径；“SYS”指 OpenHarmony HiTrace
二进制通道（字段名来自该 Trace 自带的事件 format 描述，不是固定表）；“官方导出”指
Trace Streamer SQLite 的 `file_system_sample`/`bio_latency_sample`。

| 事件/来源 | 请求区间 | 文件偏移 | 文件身份 | fd/打开代次 | 返回字节 | 结果/错误 | 完成端点 | 当前是否解码 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `block_rq_issue` 文本 ftrace | 有（dev+sector+nr_sector，本轮新增解码位置格式） | 只有**设备**字节偏移 | 无（块设备 dev 不是文件） | 无 | 无（有请求字节数 `bytes`，非返回字节） | 无 | 无 | 本轮新增 |
| `block_rq_issue` SYS 二进制 | 有（format 自带 dev/sector/nr_sector） | 设备字节偏移 | 无 | 无 | 无 | 无 | 无 | 本轮扩展（bytes/rwbs/comm） |
| `block_rq_complete` / `block_rq_error` | 有（重复报告同一请求区间） | 设备字节偏移 | 无 | 无 | 无（`nr_sector` 是本次完成字节数的扇区表示，不是读请求返回字节） | 有（signed errno） | 有：完成时刻与完成线程 | 本轮扩展（error、完成线程、`block_rq_error` 注册） |
| `block_bio_*`、`block_split`、`block_rq_remap` | 有（bio 级） | 设备字节偏移 | 无 | 无 | 无 | 部分有 | 部分有 | **未解码**（未注册，不声称能力） |
| `mm_filemap_add_to_page_cache` | 无 | `ofs` 是页缓存位置，**不是 pread 偏移** | dev+ino（+folio order） | 无 | 无 | 无 | 无 | 已有 |
| `mm_filemap_delete_from_page_cache` | 无 | 同上 | dev+ino | 无 | 无 | 无 | 无 | **未注册**（v6.6 存在；不声称已采集） |
| `file_system_sample`（官方导出/eBPF） | 无 | 无 | 路径（data_dict 字符串）或经 fd 历史解析 | 有 fd、有同进程 open/close 历史 | 无 | `error_code` | 有 start/end | 已有（无 offset/length/result） |
| `bio_latency_sample`（官方导出/eBPF） | 无 | 无 | 路径（字符串） | 无（BIO 样本无 fd 链） | 无 | 无 | 有 start/end | 已有 |
| `read` / `pread64` / `readv` 系统调用 | 无事件 | 无 | 无 | 无 | 无 | 无 | 无 | **三路都拿不到**（见 §5） |
| `fsync` / `fdatasync` | 无事件 | 无 | 无 | 无 | 无 | 无 | 无 | **拿不到**；只能事后看到 `F` 标志的块请求 |

结论：**三路输入都不提供“哪个文件、哪段偏移、请求多少、返回多少”的文件级访问事实。**
现有可以做到的是：设备级精确请求区间（issue/complete/error/完成线程）、页缓存文件
关联（dev/ino/页位置）、以及官方导出的 fd/路径/成败。pread 的 offset/length/返回值
在本轮仍然只能来自调用方审查记录（`pread-reuse-contract`），不得由 `mm_file` 生成。

## 3. 发射/完成关系与责任语义（必须保持的判断边界）

1. **发起 ≠ 完成**：`block_rq_issue` 在提交请求的上下文发射，`block_rq_complete`
   在完成上下文（常见是 irq/softirq/kworker）发射。两者 TID 可以不同，本轮分别保存
   `issuer_tid` 与 `complete_tid`，不把完成线程当成等待者。
2. **请求区间 ≠ 线程等待**：`[issue, complete)` 是该请求的设备服务区间；线程的 `D-IO`
   片段是调度事实。两者重叠才能说“这段时间该线程在等 IO 相关完成”，但不能直接说
   “设备慢等于整段 D 状态”。多个请求可同时与服务一个等待，也可能一个请求都不覆盖
   该片段（缺块事件时）。
3. **文件分摊估计 ≠ 设备耗时**：现有 `io_files.impact_ns` 是按 filemap 事件/页数对
   IO 预算的分摊（`estimation_method` 已标注），本轮不改该口径，也不把块请求区间
   加到分摊上。
4. **块设备 dev ≠ 文件系统 dev**：filemap 的 `s_dev` 是超级块设备；dm/loop/堆叠设备
   下与底层块设备 `dev` 不同。两者字符串相等只是关联线索，不能当作“这些块请求就是
   这个文件”。本轮事实里用 `device_role=block_device` 与 filemap 的
   `io_association=frame_thread_filemap` 明确分开。
5. **页缓存 `ofs` 不是 pread 偏移**：`ofs` 是 folio 起始页在文件中的缓存位置，`order>0`
   时覆盖多页；它不携带请求长度，也不携带返回字节。
6. **fd 打开代次只取已观测发布行**：官方导出的路径解析结果带“由哪一行 open 发布”
   (`open_publication_row`)；相同非负值表示同一已观测打开描述代次，`-1` 是未知。
   dup/fork 未观测就保持未知；inode 号复用（删除后新建同名文件）在这些来源里**无法
   区分**；内容代次只能来自外部审查记录（合同的 `file_generation`），不从事
   件推断。
7. **缺文件名不屏蔽 IO 根因**：dev/ino 可用而路径缺失时仍输出原始身份；页缓存关联
   失败时保留调度证实的 D-IO 根因（既有行为，本轮未改）。

## 4. 本轮落地的精确事实（详见 handoff-2.md）

- 文本 ftrace：按 v4.19/v5.10/v6.6 一致的两种位置化打印布局严格解析
  `block_rq_issue`（`dev rwbs bytes (cmd) sector + nr_sector [comm]`）与
  `block_rq_complete`/`block_rq_error`（`dev rwbs (cmd) sector + nr_sector [error]`）；
  不可解析的行只记质量项，不产事实。
- SYS 二进制：沿用 Trace 自带 format 的字段名，新增消费 `bytes/rwbs/comm/error`。
- 新事实族 `block_requests`：把“请求区间 + 两个端点 + 方向 + 请求字节 + 错误”写成一条，
  保留 `issued`（无完成）、`completion_ambiguous`、`complete_without_issue` 三种未知
  形态；既有的 `io_intervals`（仅成对）字段与语义完全不变，因此原 IO 分摊口径不变。
- 原生索引 `IoAccessIndex`：一次构建，按线程/发布时间索引；查询按半开区间命中，
  显式 `limit` 与 `truncated` 标记，非法范围拒绝，取消抛出中断；另给出官方样本的
  文件访问事实（路径、fd、操作、成败、打开发布行，且 `result_observed=false`）。

## 5. 最小新增采集要求（当前拿不到，不能靠现有事件补）

| 目标事实 | 现状 | 最小新增要求 |
| --- | --- | --- |
| 文件级请求偏移/长度/返回值 | 三路都没有 | 采集 `sys_enter_pread64`/`sys_exit_pread64`（或 `read`/`readv` 对应点）并保留 fd、buf、count、offset、返回值；或官方 eBPF `file_system_sample` 增加 offset/len/ret 列。注意这些是 syscall tracepoint，普通 atrace 类别与现有 SYS 采集都不默认开启。 |
| 读请求与块的对应 | 无 | 需要 bio 级事件（`block_bio_queue` 等）或 iomap/文件系统级点位；块层 `issue` 已是聚合请求，无法反推文件。 |
| fsync 完成与脏页写入 | 只有 `F` 标志块请求 | 采集 `sys_enter_fsync`/`sys_exit_fsync`（含返回值）或 ext4/f2fs 的 `sync_file_enter/exit`；不得以“有 flush 块请求”代替 fsync 语义。 |
| mmap 缺页 | 无 | 需要 `mm_filemap_*` 之外的点位（如 `handle_mm_fault`、文件系统 fault 路径）与 page 级完成；当前不对缺页做任何断言。 |
| dup/fork 后的 fd 身份 | 无 | 需要 `sys_enter_dup*`/`clone` 类事件；否则保持未知。 |
| 设备内核版本 | 未证 | 采集端记录内核版本；本轮布局只核对 4.19/5.10/6.6。 |

以上任一项不得用 Python 全文旁路解析或模板“补出来”；缺失即保持未知，一级根因照旧。

## 6. 本轮未覆盖 / 待设备与集成确认

- 单条 Trace 是否真的带 `block_rq_*`/`filemap` 事件取决于采集开关，本能力矩阵是
  “若采集到则可解码”，不是“平台默认有”。本轮未对本机真实 Trace 逐条统计开关
  覆盖率（RS1 已有的两份 ftrace 只做兼容对照）。
- Trace Streamer `file_system_sample`/`bio_latency_sample` 的列语义沿用项目先前
  核对记录（`docs/architecture-v1/contracts.md`，2026-10-15），本轮未重新核对该
  工具版本；`file_id`/`path` 是 data_dict 索引而非 inode 这一点未变。
- `IoAccessIndex::file_accesses` 的端到端 Python 用例需要完整官方导出夹具，属
  Agent 4 的输入接入范围；本轮用原生行为测试覆盖（见 handoff-2.md §7）。
- 二级“相邻读取合并”仍需外部审查语义（同打开代次、连续顺序、独立目标缓冲、
  临时缓冲分配）；本轮只把范围/返回值/方向核对清楚，不承诺整段 IO 可省。
