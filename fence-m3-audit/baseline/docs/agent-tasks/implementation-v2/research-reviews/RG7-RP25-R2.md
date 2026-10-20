# RG7-RP25-R2：独立审查

本件仅裁决 **RP25.P2，author_revision=2**。原 RP25、RG7 revision 1 和已登记知识快照保留；本件是独立追加修订，不重写旧裁决。研究者与审查者分离。

## 裁决

**1 项 limited accepted；0 revise；0 needs_evidence。** accepted 仅指下述研究子集准入，不是完整记账区间比较获批，也不代表代码实施、原生验收、发布或收益验证。

准入：在既有授权源、范围和预算内，有界保存 `sched_stat_wait` 的原始点事实、原记录引用、载荷目标任务、精确 delay 及溢出/时钟/覆盖缺口；默认 `accounting_span=null`、`comparison_status=not_comparable`、`window_wait_ns=null`。沿现有 C++ 接入和证据组合点实施，不改变原 Running/Runnable、第一根因、顺序、计数及影响统计。合法点样本的保存不以已知任务代次为前提，代次未知就保留 null；但不得跨代比较或借用当前行头任务代替载荷目标。

**不准入**：任何根据记录点减 delay 造区间、窗口裁剪/分摊/外推、对相邻 delay 差分、按窗内样本数或 delay 和推断等待人口/下界、强制 1ms/10% mismatch、竞争者/饥饿归因、无事件判正常/反证/充分检查。未来完整 span 的数值一致/分歧属于明确未实施、未具备生产证据的扩展，本次不启用。没有为扩展另外虚构一个已通过提案或将整件记为 needs_evidence。

## 独立性与精确绑定

先验在读取 R2 前已封存，`outputs/sprint-20261018-rg7-rp25-r2/phase1.md` SHA256 为 `f16da41cefeddf172930291bf9479ab3fa2db65946be5ce8ad671cd7b54241c1`；`phase1-seal.json` SHA256 为 `e3acfd9ec7a20b718fd544fb63fdceca4cf340596c9a110e1c19360dfbb53aa6`。正式阶段未修改上述先验及原正文收据。

作者正式 MD SHA256：`f6df7ac0712dd7297e8f53873d15b1170840020aa1e1186d04812b3fcc197aed`。

作者正式 JSON SHA256：`4c5c248fc1f5ecd11e15cdc7639fa93ea03019128ea29dc6d0756894b2168013`。

作者 delivery SHA256：`eec3183e41c028ba9332c73c820fc71d9a8d0a0fb1f9ed495b77104be6576d7f`。

本次读取的是这一个正式修订，不读取、引用未完稿来替代先验。作者 33 情形/4096 组合被视为作者研究模型；未由审查者重跑，也不当作产品原生验收。

## 按封存条件核对

| 核对项 | 实际结论与准入边界 |
| --- | --- |
| payload 与累计计数 | 两固定树 `stats.c:6–44` 发 `trace_sched_stat_wait(p,delta)`，另执行 `wait_sum+=delta`，最后清零 `wait_start`。R2 正确撤回“生命周期累计载荷”“每 wakeup 发一次”和相邻样本差分。 |
| fair 起止 | AOSP `fair.c:1369–1477,5747–5765,5818–5845`；OH `1297–1404,5558–5585,5627–5646`：等待入队、仍 on_rq 的 put_prev 开始，非当前 dequeue/set_next 结束。fair 缺起点保护不等同每种调度类都完整。 |
| 迁移 | `stats.c` 迁移分支保存 delta 后提前返回，不发点；后续重定起点可累接 rq-local 段。R2 不再用结束时刻回推连续墙钟范围。其明确不把 fair 迁移路径套到 RT/DL，正确。 |
| RT/DL | AOSP `rt.c:1273–1377,1783–1796` 与 `deadline.c:2103–2172,2590–2607`；OH `rt.c:1330–1434,1755–1771` 与 `deadline.c:1526–1600,1981–1998` 实际调用 helper。事件头“仅 OTHER/BATCH/IDLE”注释已滞后，不能作 FIFO/RR/DL 全称排除。RT group / AOSP DL server 的跳过只限对应对象。 |
| CONFIG/运行期开关 | `stats.h` 编译门和 runtime static key 均存在。`check_schedstat_required` 实际只警告，不因 Force 注释就证明已启用。mid-enable 时 fair 零起点跳过；RT/DL wrapper 不具相同保护。R2 已明确缺证。 |
| rq/trace 时钟 | rq_clock 是缓存 rq 时钟；core 更新可跳过或忽略负 delta。trace 可选 counter/uptime（非 ns）、local/global/mono 等，切换会重置缓冲。即使都为 ns，也不证明记录点与 helper 时钟读数相同；R2 不生成假起点。 |
| 重置与任务代次 | `core.__sched_fork`、`debug.proc_sched_set_task` 清统计，normalize 可清起点。事件无 epoch/incarnation。R2 保留已知引用或 null，不按 comm/PID 相等证明连续性。wait_sum 正差同样不足以证明中间没有 reset。 |
| 丢样本与过滤 | 两树 `trace_events.c:641–671` 真实 PID filter 和 reserve 失败均返回 NULL。无样本不等于零；事件存在也不证明覆盖完整。需保留既有 per-source/CPU/family/range/filter/loss 证据。 |
| 半开窗口与重复 | [100,110) 内 t105/delay30 不能分配；窗外 t115/delay20 可能覆盖窗内。原事件重放可幂等，但不同序号的相同 payload 不能折叠；来源不同的序号也不能合并。 |
| u64 与原统计 | 超 signed-int64 的合法 delay 保留 raw/精确十进制引用及 out_of_range，不能转浮点/归零/成为巨量影响；非法载荷单独标记。未知/无效不能击穿原已能执行的调度分析。 |
| 正向对照 | 只有另有实际生产者证明同任务/epoch、起止与迁移段、clock 映射及误差、重置/采集完整性、独立同域测量和完整范围，才可能研究一致/分歧。当前标准载荷缺这些生产者；本次仅作为未准入未来设计。 |

原 RG7 对 RP25.P2 引用 `fair.c:1140–1245` 不能证明等待记账控制流；本件以实际 `stats.c` 和类特定调用补证。原记录仍保留，不把它悄悄改成充分证据。固定上游只证明所读提交语义，不能据此证明设备 vendor build、配置或真实采集等同。

## 实际检查

审查者先验已实际核 26 正文；正式阶段再核 `trace_events.c` 两正文，累计 **28 份独立来源正文**。两新正文使用作者已取得的原始公开缓存，但由审查者自行读取并重新计算 Git blob/SHA256，且自行执行两固定树 `git ls-tree`；不是只接受作者 `body_verified`。作者 R2 的 26 正文全部与独立固定来源逐项相等；56 段正文范围重新切片逐字相等。

`phase2-source-check.json`：**129 项通过，errors=[]**，含先验不可变、正式作者绑定、原文/范围/原件不可变及五个生产文件读取。先验 16 个源码谓词、9 个算术反例与正式阶段新增 15 个点边界/算术模型均实际执行通过，合计 **40 项研究检查（16 源码谓词、24 模型）**。它们不导入产品求解器、不执行上游内核，不是原生/真实 Trace 的 40 个场景。

当前 `analysis-event-payloads/2` 未登记 `sched_stat_wait`；现有 `trace_lexer.cpp::parse_scheduler_fields` 仅接原 switch/wakeup 分支；`unit_constraint_facts.cpp` 查询原 next_info/Running/idle 事实。没有找到当前点事实生产/消费接线。未构建 DLL、未调用原生、未动缓存身份、冻结输出、默认库或服务；没有性能/真实收益结论。

可复现独立检查：

```powershell
runtime/venv/Scripts/python.exe outputs/sprint-20261018-rg7-rp25-r2/review_phase2.py
runtime/venv/Scripts/python.exe outputs/sprint-20261018-rg7-rp25-r2/phase2_boundary_probes.py
runtime/venv/Scripts/python.exe outputs/sprint-20261018-rg7-rp25-r2/finalize_review.py
```

## 最小落地范围与未决责任

| owner | 下一步与必须交的证据 |
| --- | --- |
| A10 | 只实施有界原样点引用及不可比缺口。先给精确列/状态、原事件幂等身份、未知生命周期、超额 partial、序列索引与借用生命周期设计；不能用每帧复制全点表，不能在 Python 实现数值规则。 |
| A01（与 A10 对齐） | 公共头/事件登记与 C++ text/SYS typed decoder 的窄合同；payload target 与 header emitter 分开，u64/raw_ref、原 ordinal 与采集时钟域不能丢。只添加未消费事件白名单不算完成。尊重 RS2 与在途文件所有权。 |
| A00/A01/A02 | 核定事实/解析缓存内容身份及旧读端，控制取消、恢复、范围/预算。`sched-wait-accounting-sample/1` 仍为待实施合同，不是已注册 API；不能只改 registry 诊断字符串并复用缺新事实的缓存。 |
| A10/A01 | 当前无完整 span、rq-clock map、reset epoch 的实际生产者。完整比较保持禁用；若后续有明确独立生产合同，再定向补证和独立审查，不能靠客户端 bool/模型输出越过。无需因此阻塞已准入点事实子集。 |
| A17 | 按精确作者/裁决 SHA 追加不可变研究修订，保留 RP25.P2 rev1 revise 及旧快照。accepted 不升级为 implemented/native_validated/approved/benefit_verified；不得为登记放宽资产限额。 |
| 独立验证者（A00 后续派发） | 新候选实际 C++ 路径：text/SYS 点准入、signed 边界/非法字段、缺 clock/lifetime/coverage、RT/DL、重复重放、旧缓存恢复、取消与超额；确认原调度/根因/统计不变，测相关局部成本。当前未执行。 |

真实设备构建/采集配置和业务效果仍未知，由用户实测；本件不要求新权限或自动修改设备。A10 的局部实施设计可直接承接已准入子集，未决扩展不成为全项目或其他研究的前置。
