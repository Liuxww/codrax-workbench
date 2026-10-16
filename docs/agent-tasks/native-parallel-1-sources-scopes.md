# 任务 1：事实完整性与自动范围收尾

> 本次有效分工：必须同时遵守 [接口冻结](native-parallel-contract.md)。与旧任务文档冲突
> 时以本文件和接口冻结为准。只修改下列所属文件；共享头、控制器、Python、构建清单
> 与公共文档由主 Agent 维护。不要启动子 Agent、提交代码或运行构建/测试。


先读 [总分工](native-parallel-index.md)；所有约束适用。本任务是剩余开发，
不是重做原型，也不负责主控制器。用户自行安排 Agent，不再启动子 Agent。

## 独占文件

native/unit_sources.cpp、unit_scopes.cpp、fact_store.cpp/.h、sys_decoder.cpp、trace_lexer.cpp。
可新增自己负责的测试及 helper，不改 analysis_unit、analysis_dependencies、trace_engine、
unit_investigation、unit_population 或 Python 生产计算。

## 必须完成

- 核对官方 TraceStreamer SQLite 与直接 SYS/文本的事实族：状态、完整函数/父子/
  非栈标记、生命周期、clock sync、优先级/频率/限频、wakeup、Binder、IO/文件、
  中断/idle。当前核心表读取成功不等于事实全集等价。缺失、歧义、不可比保持明确。
- 文件身份、prepared asset、恢复资产、取消/预算和半开区间沿现有约定；不静默
  改走另一数据文件或把解析失败来源留作 observed。保持 fact-store 4 固定写入及
  旧格式显式读取兼容，不再改缓存/格式版本来躲回归。
- 对照旧 jank_detection.py、external_frames.py、frame matching 和 startup 输入发现，
  完成各检测器的指标字段、record_id/metric_id、definition_revision、阈值、重复事件
  处理和诊断等价。当前 native-* 指标 ID 与 native-scope/1 不是旧身份的替代品。
  可调用 unit_json.h 的 stable_identity；不能为统一迁移更改原统计定义。
- 自动启动完整范围与里程碑：AOSP 生命周期、startActivity/startProcess、触摸/桌面、
  应用/guest，鸿蒙原生链路、首帧与 Excel 窗口结束语义、stop_at_first_frame。
  保留歧义，不用任意同名函数当启动成功。输出真实边界给任务 4，自己不生成启动结论。
- Fence 保持当前获准的应用侧入口、旧兜底和多短帧/典型长帧选择。应用关联失败
  不抹去呈现异常；不跨采集配帧。给出可消费的应用匹配证明，而非仅临近时间。
- 时钟对齐沿旧 source_clock_alignment 契约：文件名北京时间是采集开始锚点，
  必须与既有首事件内核时间规则及 record_* 来源一致；@ 后数字不当时间。
  不能将“所有 source observed”当成所有执行 ID 的操作匹配成功。
- 全量基础帧目录包含正常/异常/未测帧及所有执行 ID；不能把 problem operations
  白名单或 target_no_jank 深查剪枝当作基础目录过滤器。目录保持紧凑结构。

## 交付

新增测试覆盖同一输入的事实族/顺序/生命周期/时钟、检测器指标身份、多执行 ID、
部分失败、窗口兜底和启动里程碑；不执行测试/构建。写
docs/agent-tasks/native-parallel-1-delivery.md：修改文件、新资产、与旧语义逐项对照、
下游字段例子、尚未完成项。不能用“待统一验收”掩盖尚未实现功能。


## 文件和交付隔离（本次有效约束）

只新增自己的 `tests/test_native_parallel_1_*.py`、`tests/native_parallel_1_*.cpp`
及 `tests/fixtures/native_parallel/1/` 合成样例；不要修改已有共享测试、真实 Trace、
私人配置、冻结 baseline、其他任务的 delivery 或维护记录。

交付仅写 `docs/agent-tasks/native-parallel-1-delivery.md`，必须包含：

- 修改/新增的精确文件清单、实现的行为、未实现功能（不能用“待验收”代替未实现）。
- 使用/实现的冻结接口、字段例子、错误/未知/预算/取消语义、interface_requests（如有）。
- 新测试和 fixture 清单、建议主 Agent 运行的命令；明确本阶段尚未构建或执行测试。
- 完成后停止修改所属文件，等待主 Agent 统一集成。不要擅自扩大文件归属。
