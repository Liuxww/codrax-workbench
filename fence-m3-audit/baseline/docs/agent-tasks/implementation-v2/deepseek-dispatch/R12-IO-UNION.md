# R12-IO-UNION：区分 IO 请求服务和与窗口占用

这是已审 RP27.F03 的业务实现。DeepSeek 负责局部设计和开发，领航核准接口、集成与独立验收。
先读本目录 README、AGENTS、priority-and-depth、架构契约、原 ledger 的 R12/M03。
只服务丢帧与应用启动，不开发独立 IO 产品、不接管 RS2。

## 固定输入与独占范围

- `docs/agent-tasks/implementation-v2/research-reviews/RG7.json` SHA
  `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727`，只实施 accepted 的 RP27.F03。
- 原提案 `docs/agent-tasks/implementation-v2/research-deliveries/RP27.json` SHA
  `24bbfed09c781de028268fea683118632a83468983472ddac16de0630f30d313`。
- 真实生产者 `native/analysis_evidence.cpp` SHA
  `a5c4dec3412130a8807f7a64b540e6a052736bf1d2811033bb01f2bd446f1bd3`：
  `resource_measurements` 对 `io_intervals/file_io/bio_latency` 按既有来源优先级逐请求累加。
- 真实消费者 `native/unit_comparison.cpp` SHA
  `31b79d2f5f81a1f93ddcb887cf1c5142ebbaac54388549c26c34edaefadf5d56`：
  `kResourceFields` 和资源比较分支消费 `io_duration_ns`，生成 `io_duration_delta_ns`。
  固定输入复制后开发，不追随当前统一候选后像。

只写 `outputs/external-cooperation/R12-IO-UNION/` 及
`docs/agent-tasks/sprint-20261018/A10-R12-IO-UNION-handoff.md`。
独占新增模块镜像 `native/unit_io_occupancy.cpp/.h`、独占测试。
公共 producer/consumer、头/注册及 Python 保存投影仅交精确接线 patch 和前后 SHA；
正式源码、RS2 IO 方案/索引、旧研究和冻结基线只读，合入归唯一 A01。

## 业务与接口边界

1. 保留旧 `io_duration_ns`、`io_duration_delta_ns` 的值、比较/统计和含义；
   附加 `io_duration_union_ns` 作为同轴、同归属、当前范围内 IO 区间并集时长。
   请求 [0,10)、[5,15) 必须同时保留旧服务和 20、新占用 15，不用新值偷偷纠正旧字段。
2. 由模块作者落实来源、线程/进程代次、时间轴和窗口交集合同；
   复用既有 `interval_union` 与来源族优先级，禁止跨 Trace/不同轴并集，禁止重复纳入多来源同请求。
   不改变取证范围，不把 filemap 元数据当 IO 工作，不把 Running 和 IO 等待混算。
3. 附加独立计量版本和 coverage。完整观测的 0 与缺测 null 分开；
   partial 只能表达已观测下界，无法证明完整性不得标 complete 或参与完整量的精确差值。
   新字段缺失不使旧比较降级；旧字段 complete 也不自动证明新字段覆盖完整。
4. C++ 真实生产 → 比较消费者 → 现有保存/恢复/报告只读投影均给实际接点。
   新比较输出使用附加字段与独立计量依据，不替换现有差值/根因/影响人口。
   不把 IO 并集变成确定因果或可删除工作。Python 仅装配/保存/投影，不计算并集或决定可比性。
5. 采用有界、可取消的紧凑区间处理，不复制大型 Trace、不做全量两两比较。
   遵守现有内存与查询授权，预算不足保原结果并显式省略新增量；不增加配置/缓存版本。

先交简短真实函数/字段/单位/异常和局部设计再实现。
新增公共接口、coverage/版本签名在 handoff 提给领航核准，不私自改公共 ABI。

## 必须实际验证

允许独占冻结副本最小 O3/Werror TU 原生编译运行，禁止产品整库/旧默认 DLL/服务变更。
从原始 IO 事实进入实际 producer/consumer，不能只测试最终 JSON：
重叠/嵌套/相接半开区间、窗口裁剪、合法空观测零、缺事件/未闭合请求、来源族优先级、
不同 source/tid 代次隔离、旧服务和/旧差值不变、complete 与 partial 比较、
重复输入、乱序、溢出/预算/取消、保存读回保 null 与整数精度。
记录同输入局部耗时/峰值；未运行项如实标 `prepared_not_run`。
按 README 密封 delivery/files、前后 SHA、精确 patch、日志、handoff 与 stopped 双 SHA。
交付由独立会话审查；研究准入、作者测试、统一原生通过和业务收益分别登记。
