# 普通 Trace / 卓易通雷达性能对照

本次用户现场数据为内部前端普通 Trace 丢帧、卓易通雷达分析：自有路径约 80 秒，
Trace Streamer 路径约 50 秒。内部原始输入和现场运行收据未提供到本机；下述本地
测量使用已有两份真实 SYS，不直接代表内部 80 秒场景。真实输入、导出 DB 和结果
仅在被忽略的 `outputs/streamer-performance-20261016/` 内保存。

## 源码对照与原因

旧 [SYS 审计](native-sys-parser-performance-audit.md)测得的是逐事件 Python 交付，
当前事实构建已在 C++；不能把旧结论当作当前原生耗时归因。

本次读取 OpenHarmony Trace Streamer 上游镜像固定源码
`757a49fc509e320acc5f1ac4b88bcb6ecac775e6`：

- [DataDict](https://github.com/eclipse-oniro-mirrors/developtools_smartperf_host/blob/757a49fc509e320acc5f1ac4b88bcb6ecac775e6/smartperf_host/trace_streamer/src/trace_data/trace_stdtype/common_stdtype.h)：
  字符串表与 `string_view → DataIndex` 查找，记录通过整数引用名称。
- [CallStack](https://github.com/eclipse-oniro-mirrors/developtools_smartperf_host/blob/757a49fc509e320acc5f1ac4b88bcb6ecac775e6/smartperf_host/trace_streamer/src/trace_data/trace_stdtype/ftrace/callstack_stdtype.h)
  和 [ThreadStateData](https://github.com/eclipse-oniro-mirrors/developtools_smartperf_host/blob/757a49fc509e320acc5f1ac4b88bcb6ecac775e6/smartperf_host/trace_streamer/src/trace_data/trace_stdtype/ftrace/sched_stdtype.h)：
  类型化的列、行身份和字典索引，避免每行展开同一名称及通用对象。

PerfSage 当前发现的额外工作：

1. SYS 完整字段外，再复制字段值列表并拼接无人读取的 `key=value` body；有效 UTF-8
   也经过返回新字符串的替换函数。状态等高频事件因此有重复分配。
2. 函数收尾同时保留 staging 行、逐节点 child vector 和第二份 Function 行数组。
   marker PID 还会按每次出现保存重复候选，最后再去重。
3. 事实恢复的每个字符串/集合长度都通过 EOF seek 校验，破坏连续缓冲读取。
4. 每帧资源汇总扫描所有线程的完整 Running 状态；雷达检测对几乎所有函数调用
   多次正则。它们的工作量随全 Trace 大小重复增长。

这些是源码确认的成本点，不能把所有 30 秒现场差值都归给其中一项。当前通用
metadata Value 对象及每函数名称仍比 Streamer 的紧凑字典列重，未声称已完全消除。

## 实现与不变约束

`fact_store.cpp` 在原数组完成先序重排，用紧凑索引替代逐节点 child vector；保留
同刻顺序、parent、异步和未闭合子树语义。PID 只保留区分唯一与歧义所需的两个
不同值，显式头身份仍优先。有效 UTF-8 原地保留；无效输入仍按原规则替换。

`event_decode_registry.h` 登记文本 body 消费者。marker、时钟同步、blocked reason
的 raw、filemap 和 IPI 后备名称继续保留文本；其他事件保留完整字段与原字节预算。
`sys_decoder.cpp` 不再为这些事件建立第二份无用文本。

`Store::load` 只确定一次 payload 边界，随后扣减剩余字节。校验和、UTF-8、损坏
长度、结构、取消及 v2/v3/v4 兼容继续验证，写入格式与缓存版本保持不变。

`analysis_evidence.cpp` 用生产查询 generation 已验证的有序、不重叠调度轴进行
半开窗口定位。`unit_scopes.cpp` 在保留完整原正则前先排除不可能的名称前缀。
`unit_investigation.cpp` 将 packed state 注册列改为构造期间的局部数据；注册器
已拥有独立 StateAxes，后续查询保留这些轴的原生命周期，释放无消费者的重复列。
根因规则、取证范围、预算、优先级与输出口径保持不变。UML 和契约同步记录私有
实现约束，没有增加跨语言 ABI。`unit_grouping.cpp` 仅拆开误导缩进以通过现有 Werror。

## 验证和复现

新增 `tests/test_native_fact_hotpaths.py` 覆盖树顺序、父身份、未闭合子树、PID
歧义与头身份优先、旧事实边界、恢复再保存以及 raw/IPI 文本消费。
`tests/test_native_radar_hotpaths.py` 验证 jank 大小写、锚点、HM 大小写及可选 H: 包装。
`tests/native_resource_hotpaths.cpp` 用独立全扫描期望值核对多个精确 scope、同名
线程合并与取消，并输出重复查询计时。

解析和恢复的完整事实必须与保留参考字节一致；不能更新冻结参考掩盖差异。
新的基准脚本在独立进程采样 RSS，并交替 before/after 顺序；官方工具每次导出新
DB。官方导出只代表解析/事实落盘阶段，未包含 PerfSage 后续分析与报告。

```powershell
$env:PYTHONPATH='src'
runtime/venv/Scripts/python.exe -m perfsage.vnext.build_native --incremental --output <candidate.dll>
runtime/venv/Scripts/python.exe scripts/benchmark_native_fact_hotpaths.py <sample1.sys> <sample2.sys> --before <reference.dll> --after <candidate.dll> --output <new-output-directory> --repeats 2 --official
```

OS 页缓存未清空，RSS 是 50 ms 采样的进程树常驻集，不等于精确分配峰值或 USS。
### 已完成的真实输入解析对照

`measurements-build/audit.json` 保留三个完整配对：样本 1 两对、样本 2 一对。
第四对运行中断，其部分数据不计入统计；恢复阶段的旧实现长时间未完成，同样不拿
中断时间当作优化结果。两份输入大小分别为 158,501,497 和 130,768,750 字节。

| 阶段/输入 | 修改前 | 修改后 | 说明 |
| --- | ---: | ---: | --- |
| 样本 1 事实构建 CPU 中位数 | 37.930 s | 29.430 s | 两对，下降约 22.4% |
| 样本 2 事实构建 CPU | 34.469 s | 32.203 s | 一对，下降约 6.6% |
| 样本 1 解析峰值 RSS | 约 1498 MiB | 约 1497 MiB | 基本未变 |
| 样本 2 解析峰值 RSS | 约 1283 MiB | 约 1282 MiB | 基本未变 |

机器同时有其他编译/分析负载，样本 1 同一版本构建墙钟两次为 30.70/71.90 s，
官方导出两次为 49.63/118.52 s。因此上述 CPU 降幅只代表这些本地配对，不能作
现场整体耗时验收。官方导出进程树 RSS 对应约 890/700 MiB，自有解析内存差距
仍然存在，不能称为已经追平。通用 metadata Value 与逐行字符串的进一步紧凑化
尚未实现；本轮没有通过删除证据降低内存。

三对完整结果中的全部事实文件均与各输入第一份保留参考逐字节相同。参考 SHA256：
样本 1 `8ef2360b7c0b3a259209f52983909cced988af08a767c8b963ff55ee886e359f`；
样本 2 `bc9865d58ed2df10211307da26a11ad6d52d89d57eddad9fbecd80e9406ad3ea`。

独立资源查询见 `resource-benchmark.json`：90 万条调度状态、30 次末段窗口查询，
五次进程运行中位数由 165.931 ms 降为 2.0118 ms。每次结果与独立完整扫描的整数
期望值一致，也检查取消。这只是资源查询微基准，不是整条 Trace 的 82 倍加速。

### 生产入口与构建边界

实际前端编排入口的修改前、修改后、Streamer 三次试跑，均在原生执行时被
`native unit JSON integer exceeds int64` 拒绝，尚未得到可用分析结果。
`production-audit.json` 中这些失败耗时不得计作性能提升；追加只读请求诊断定位到
`request.input_assets[0].local_copy_identity.fingerprint[0]` 为超出有符号 int64
上限的 64 位正数，详见被忽略的 `oversized-fields.json`。
不更改身份字段、缓存契约或静默回退来绕过该错误。

工作区存在其他任务持续修改 C++。最终验证采用一次内容哈希一致的完整 cpp/h
快照，在被忽略的 `frozen-native-0/` 构建，使用 C++17/O3/Wall/Wextra/Werror。
新增窗口模块补入验证用源清单。前后库共享相同业务对象，只替换本轮五个性能
实现文件，构建对象和源码哈希保留在各自 build.json 中。该验证不代表快照之后
其他任务写入的源码已经通过本轮测试；没有替换项目默认运行库。


### 最终回归与恢复

固定快照候选及只撤回本轮五处优化的参考库，分别执行同一组 40 项测试，均为
37 通过、3 失败。新增的解析/恢复及雷达匹配用例全部通过。相同失败为
`test_fence_dependency_observations_survive_recovery_and_separate_windows` 两参数
（`investigate_scopes` bad variant access），以及
`test_excel_guest_fence_window_reaches_native_investigation_and_report`
（上述 JSON 整数范围拒绝）。原始失败与日志分别保存在 final-tests / final-reference-tests
的 XML/log 中；没有重写冻结基线，也没有将这些既有问题计作已修复。

最终候选恢复 365,624,845 字节的样本 1 参考事实：读取 15.918 s（CPU 9.672 s），
再保存 15.767 s，50 ms 采样进程树峰值 1191.8 MiB；再保存 SHA256 与原参考一致。
这是完整恢复的成功记录，旧实现恢复曾中断，故不给出恢复加速比。该次恢复有其他
编译负载，不作孤立性能验收。

### 受控完整原生 ABI 实验

为隔离前端超界的可选本地文件身份，以接口支持的明确 SHA256 身份使用真实同一
SYS、同一 guest/jank_event_sync 配置及单 worker，从 `native_unit.execute` 调用
完整原生分析；未使用 Python 计算回退。前后各自使用独立冷缓存。
修改前原生 101.167 s、进程总墙钟 112.581 s、峰值 RSS 1500.7 MiB；
修改后原生 71.385 s、进程总墙钟 82.211 s、峰值 RSS 1500.4 MiB。
`unit-parity.json` 确认两份完整 analysis JSON 完全一致，无需剔除字段。

但样本在此配置下 `matched_markers=0`、metrics/findings/groups 均为 0，
`target_detection_status=unconfirmed`。因此该实验只覆盖事实接入、范围检测及
空单元归并，不覆盖现场雷达逐帧根因分析。单次共享负载墙钟也不作为稳定加速比。
约 1.5 GiB 的峰值尚未消除，查询 generation 临时列释放的收益不能由这次零单元
实验测定。内部 80 s 对 Streamer 50 s 的完整复现实测仍缺现场输入。

同一受控输入的 Streamer 路径也成功：包含新建官方 DB 的总墙钟 125.719 s，
原生执行 55.192 s，进程树峰值 1503.8 MiB；同样为零雷达单元。原生执行指标不含
此前官方 DB 准备，而总墙钟包含。因此不能用 55.192 与自有路径总墙钟比较，也
不能把冷导出实验推广到现场可能已有导出缓存的 50 s。官方独立导出峰值与接回
PerfSage 后整个进程树峰值也不是同一内存口径。

受控计时参考库的 SYS 对象沿用了最初保留对象，合法输入处理相同；期间另一任务
新增的预算拒绝错误码尚不在该对象中。最终额外构建 `perfsage-strict-reference.dll`：
从固定快照只撤回本轮性能改动，保留并行任务的预算错误码和窗口模块，作为行为
回归参考。计时不因这个额外回归库重写或覆盖。初始、最终及严格参考的构建收据
分别保留，避免把不同构建世代混作同一计时样本。

严格参考库最终也是 37 通过、相同 3 项失败（`strict-reference-tests.xml/log`）。
