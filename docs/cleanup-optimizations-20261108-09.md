# 2026-11-08—09 优化提交清单

本批从 cleanup 远端 `49c9c8c7` 分离，保留远端既有修正，不携带原工作区无关改动。分析系列按下表顺序应用；按用户要求，本次推送排除 Linux systemd 路径修复，该项仅保留在本地隔离分支。提交包含实现、相应行为测试与契约/UML 更新。

## 已在远端，不重复提交

| 提交 | 内容 |
|---|---|
| `c838a660` | 具有完整证据链的独立图层呈现提示，未确认提交不进入其他根因详情 |
| `a173f564` | 正确解析以 # 开头的调度事件及空名 marker 嵌套 |
| `cd8a93f8` | 同帧主线程和 RenderThread 统一分析 |
| `cb74f575` | 缩略图优先保留长调度状态，并保留省略区间 |
| `49c9c8c7` | 完整逐帧证据交接与 codrax agent 字段解释 |

## 新增提交与依赖

| 顺序 | 提交 | 内容 |
|---|---|---|
| 1 | `fb6b64f0` | fix(analysis): trust measured scheduler facts across scopes |
| 2 | `48d3b3f9` | fix(frames): use actual bounds and deeply analyze every jank |
| 3 | `fa213598` | fix(analysis): align state witnesses and exclusive work accounting |
| 4 | `137988e7` | fix(locks): resolve owners and bound dependency explanations |
| 5 | `988d852a` | fix(report): bind wake and supply evidence to final roots |
| 6 | `8ecefb2e` | fix(report): include both priorities in inversion details |
| 7 | `0dc9bbfe` | fix(analysis): remove IPC roots and share blocker running fallback |
| 8 | `9034b99d` | fix(frames): publish same-frame renderer work directly |
| 9 | `dcf139eb` | test(report): load worker evidence helper in saved HTML checks |

第 9 项仅补齐测试辅助函数装配，不改变产品行为。本清单另行提交，同时清理新增测试文件末尾多余空行；无业务行为变化。

1. **已观测事实分析**：未知调度状态只保留在调度卡片计量，不再否决已有事实的分析、比较、估算、排序、建议和汇总。marker 闭合仍独立校验，未知时间不补成其他状态。普通帧、窗口和启动入口共用原生规则。
2. **实际帧边界与深入分析**：postAndWait 仅将与同帧 DrawFrame 相交的责任区间交给 RenderThread，其余按 Sleep 分析；按实际开始及 doFrame/DrawFrame 较晚结束计算帧长；删除代表帧抽样，对所有丢帧深入分析；无更有价值根因时允许未知 CPU 耗时兜底。缩略图保留实际分析的渲染范围。
3. **状态证据与执行口径**：Running、Sleep、Runnable 各按本状态证据分析，不要求 Runnable 占比最高才能分析优先级反转；保留窗口所需源级频点信息；补充机制采用与常规分析一致的独占 Running 和阈值；区分未执行分析与不适用，小锁不截断后续等待链。
4. **锁竞争**：解析可验证持锁线程并复用 Sleep 深入分析；合并重复路径；标题选择影响最大的原因；锁竞争及唤醒链统一 250µs 基础阈值；按同一锁等待中单线程贡献至少 10% 深挖；删除关联线程活动的后端生成与输出。补全对应锁/IPC/渲染证据缩略图。
5. **缩略图与最终根因一致**：仅为最终阻塞根因绘制唤醒箭头，仅为最终供给相关根因附带供给详情，分别覆盖 1243、1391；保持报告布局。
6. **优先级反转详情**：列出阻塞线程和被阻塞线程的优先级，覆盖 990，不改变结论模板布局。
7. **统一阻塞根因**：可测量 Running 缺少更具体解释时，所有阻塞路径共用线程高负载退化；删除 IPC 专用结论生成及重复查询/递归，保留原始 Binder 关系和共用阻塞分析，覆盖 975、1689。
8. **同帧渲染直接归因**：主线程和同帧 RenderThread 作为整体，已确认 Texture upload 等函数高负载时直接输出该原因，去除内部阻塞包装及重复语义结论；保留真实归因线程和影响时长。

## 验证和证据边界

本次发布组合为 8 个分析修复、1 个 UI 测试装配修正和本清单，共 10 个提交。移除 Linux 提交后，分析源码、静态资源和分析测试与此前验证组合一致；不重复运行分析或完整测试套件。发布前核对 systemd 相关五个文件与远端基线完全一致。

- 首组隔离构建：82 个原生编译单元成功，配套 64 项回归通过。
- 最终隔离源码与已部署原生库的 538 项构建输入逐项核对：内容一致；92 项字节哈希差异均为 CRLF/LF 换行差异。本次最终组合复用了该匹配原生库，未重新构建最终版本。
- 此前含独立 Linux 候选的扩展 Python 回归：57 个模块，1027 通过、27 失败。全部 27 项在原工作区用同一原生库复现，失败用例集合一致。未通过不表述为已验收，也未改写冻结输出。
- 上述回归中的 Linux 路径相关测试：81 项全部通过，仅作为未推送的本地 Linux 候选证据。
- 前端相关 7 个回归脚本通过；补齐辅助函数装配后，未知 CPU 的实际保存 HTML 检查通过。
- `frame_trace_evidence.test.cjs` 的 `normalWork` 启动阶段点击标记断言失败；已在远端 `49c9c8c7` 的原始脚本与静态资源上复现。本批不修改该历史行为。
- `git diff --check` 通过。原工作区 165 个改动文件的内容哈希及 Git 索引保持不变。

Python 存量失败分类如下，具体原始断言保留在本机验证 XML/日志中：

| 模块 | 失败数 | 当前不一致 |
|---|---:|---|
| `test_fence_report_quality.py` | 2 | 缺少旧预期的 wait_detail / io_detail |
| `test_io_object_counts.py` | 2 | 预期 io_blocking，实际 unknown |
| `test_native_comparison_measurements_m03.py` | 2 | count_only/partial 与 responsibility_path 口径 |
| `test_native_frame_report_parity.py` | 6 | Sleep 明细、依赖快照、窗口数量与报告文件预期 |
| `test_native_result_stream.py` | 2 | 流式与非流式结果全对象比较不一致，尚未归结为无害差异 |
| `test_native_startup_deep_details.py` | 1 | 旧预期 priority_insufficiency，实际 priority_inversion |
| `test_native_state_witness_admission.py` | 12 | 稀疏 Running 旧预期 unknown_cpu_execution，实际 thread_high_load，与后续阻塞兜底规则有关 |

这些失败证明原有测试与最新工作区尚未全部对齐；本次仅整理优化提交，不据此修改生产规则、放宽断言或更新冻结基线。27 项不能一概认定为测试过时，仍需后续逐项核实。提交组合可审查、可按顺序应用，目前不是全绿验收版本；用户已明确要求将 Linux systemd 以外的提交推送 cleanup。

本机证据目录：`G:\codrax_test\validation\cleanup-commits-20261109`；包含构建日志、测试清单/结果、源码哈希核对、原工作区备份与完整性检查。

既有真实数据证据：定向帧对比和最新 full75 单版本、full75 对 baseline24 的版本对比均已完成。该批量结果来自此前部署，不是本次拆提交重新执行。原始 Trace、报告、私人配置和数据库均不进入 Git。

二进制兼容证据包括合成 OpenHarmony SYS 原生调用及相关回归；不将其表述为现场真实二进制 Trace 全量验收。Linux 路径修复此前已在 Ubuntu 20.04.6/systemd 245 实测含空格路径；完整 Linux 部署仍受未修复的 Fence 心跳生命周期问题阻挡，本批不修改心跳或扩大部署范围。

## 未纳入本次推送的改动

- Linux systemd 路径修复 `353244ca`：按用户要求暂不推送，完整候选保留在本地 `codex/cleanup-optimizations-20261109` 分支。

- I/O 转换、prepared metadata 及其相关测试：属于另一项工作。
- atomic publication 测试预期调整：与本次分析优化无关。
- 真实 Trace、运行产物、服务配置、缓存和构建产物：仅保存在本机 G 盘。

原工作区文件及索引保持不变；隔离工作树从远端基线创建，不通过重置原分支整理提交。文档保留远端已存在的历史段落和独立呈现修正，避免旧快照回退它们。

## 部署与回退

发布前按顺序应用分析系列，并配套使用匹配的 Python/静态资源和原生库；现有本机服务启动入口为 `G:\codrax_test\start-service.py`。使用既有发布流程重新构建和部署，不将本机绝对构建路径写入生产配置。本次不包含 Linux systemd 路径修复。

需撤回整批分析变更时，按逆序 revert 分析系列，配套重新构建并部署，不重写远端历史。报告和已完成任务作为历史产物保留。已有远端五项优化不在本批回退范围。
