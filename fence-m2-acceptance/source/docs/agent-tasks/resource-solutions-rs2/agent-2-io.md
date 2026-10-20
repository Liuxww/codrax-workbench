# Agent 2：原生IO事实、访问责任与方案

你是RS2 Agent 2，直接完成本任务，不再启动其他Agent。
项目：`F:\Pythonproject\PerfSage`。

先读AGENTS.md，docs/architecture-v1的README.md、contracts.md、migration.md，本目录
README.md、contracts.md及docs/native-resource-solutions.md。保持原IO结论和估算口径。

## 目标和现有边界

现有IO根因能保留路径或dev/ino，并有按filemap次数分摊的估计；这些不能当逐请求实测。
现有FileIoEvent缺少offset/length/result；mm_file页缓存ofs也不是pread请求偏移。
现有二级只能在完整外部访问合同和原生绑定齐备时复用不可变文件的同区间pread。

最高优先级是一级IO责任分析和真实访问事实，之后才是二级读取改法。

## 按优先级实现

1. 对照公开Linux/AOSP/OH源码和实际原生解码能力，梳理read/pread/readv、mmap/缺页、
   页缓存事件、block IO和fsync的发射/完成关系。列明text ftrace、SYS分别能否取得
   请求/返回/偏移及文件身份，不能把文档中存在的事件当当前采集已有。
2. 优先为现有真实可解码的输入补精确访问事实与紧凑原生索引；保留未知字段、缺端点、
   失败/短读和损坏事件语义。线程/进程、fd打开代次、close/reopen/dup、inode重用、
   内容代次要区分。文件名缺失仍输出dev/ino，不因映射失败屏蔽IO根因。
3. 基于既有IO区间/调用者关系解释谁在等什么，避免把所有D状态视作存储慢、把发起
   线程等同完成线程、把文件分摊估计当实际设备耗时。需要的共享调查增量交Agent 4。
4. 精确事实齐备后再扩重复/相邻访问方案：先核对同文件打开/内容代次、真实范围与
   返回字节，再判断局部复用或合并。短读/错误、独立目标缓冲、取消、请求顺序和
   可变文件一致性必须闭合；不去掉fsync或承诺整段IO可节省。

不需要接通Trace Streamer缺失的IO文件路径；不通过额外全文文本解析/大型JSON旁路
伪装原生事实已具备。原始数据没有参数时，保留原IO原因并列出最小新增采集要求。

## 独占文件与共享接入

独占native/unit_io_solution.h/.cpp；fact_store.h/.cpp、sys_decoder.cpp、
event_decode_registry.h、analysis_evidence.h/.cpp内**仅本任务IO事实增量**；
tests/test_native_io_solution_rs2.py及同前缀测试；本目录research-2.md、handoff-2.md。
已有未提交变更不能覆盖；非IO修复不在本任务范围。

方案接口按contracts.md的prepare_io_change。Agent 4先移动现有io_change并交出模块。
优先扩展已有Store/IoSourceIndex，不能每帧重扫Trace、每个查询重建索引，不能让Python
重建事实。所有权、持久化schema/版本、缓存/恢复兼容、异常释放一并交付。

unit_sources、unit_investigation、production入口和构建由Agent 4修改；在handoff中给出
精确接入函数/字段、是否新增查询、预算/能力声明/缓存影响，不能只留未调用的解析器。

## 测试与交付

所有实现完成后集中验证。新增测试含text/SYS的实际解码路径、整数范围、时间精度、
缺端点/失败/短读、fd/ino重用、同名不同文件、相邻不等于可合并、页缓存事件不能
伪装read、dev/ino无映射、原分摊总量、持久化往返/损坏、取消和资源释放。

方案测试还须实际编译/执行可移植变换或等价行为模型验证错误路径，不只比较模板文本。
普通帧/Fence/启动共用，主线程和RT保留真实责任线程，不重复计等待。

交付一级源码链及捕获能力矩阵、真实事实schema/窄接口、文件/缓存改动、具体二级变换、
正反例和成本风险。所有待设备数据/未覆盖格式/未运行测试明确写handoff-2.md；没有
原生生产接线和集中验收不能声称完成。不可解决问题交集成负责人，不以Python兜底。
