# G02-PLATFORM-CASES：平台与窗口独立验收输入

项目`F:\Pythonproject\PerfSage`。遵守README；独立测试开发，不修改产品/作者基线。
读普通雷达/Fence/Excel窗口/启动的真实配置生产消费链及已核U01/U02、R13固定接口。

只写outputs/external-cooperation/G02-PLATFORM-CASES/及
docs/agent-tasks/sprint-20261018/A16-PLATFORM-cases-handoff.md。
独占tests/g02_external_platform/。与VERSION组边界为单Trace混合平台/窗口/启动；
不测跨Trace版本聚合、不改匹配算法，不新增响应慢业务。
R13的pre_main/presentation/AMS三种新附件交既有R13独审，本组不重复审查或实现附件。

生成小型真实synthetic Trace/必要SQLite事实输入，涵盖AOSP/卓易通/OH同Trace：
卓易通不计OH帧、鸿蒙只计OH；概览/应用/帧页人口一致，丢帧计数不依赖结论是否明确。
Fence旧应用侧长帧/多短帧兜底、边界半开区间、线程代次、postAndWait责任替换；
Excel窗口/直接Trace/自动启动入口实际请求，启动多次OH执行不被整线程去重。
缺主线程/缺调度/缺桥接不造正常或因果；frame原始信息保留。

交正式请求装配→native执行→保存→只读报告投影的独立测试和期望来源；
原始Trace与直接事实路径分开标注，不以事实注入冒充解析器测试。
不修改公共conftest/冻结输出，不开服务/构建/旧DLL冒充当前源码通过。
生成器/静态检查可执行，原生与新候选端到端写prepared_not_run。
密封delivery.json及handoff后停止，由总控集中执行和派原owner修复。
