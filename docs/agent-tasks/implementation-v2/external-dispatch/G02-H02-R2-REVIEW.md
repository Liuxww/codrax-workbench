# G02-H02-R2-REVIEW：数值修复独立复核

项目`F:\Pythonproject\PerfSage`。遵守README，你与A04作者分离，不修改作者代码。
固定输入outputs/sprint-20261018-a04/h02/rev2/delivery.json，SHA
b6737008c7cb1b4dabadb4148ca13ddae3f520b020ee3e9e9ba3973d7426268a。
先核原h02/delivery.json的44项与rev2/override-manifest.json覆盖三文件，
读numeric-policy、原独立R2证据与A04-handoff。R1预算指控已撤回，不能再要求无效返工。

核是否从冻结原始typed metric.count/measurement.value取值，H01人口/语义验证未绕过；
I/I端点、跨2^53相邻数、int64边界/溢出、相对变化基线0、缺值与unsafe mixed未知。
F/F遵循saved_binary64，不要求TwoSum或另建精度框架；非有限/比例溢出不抹掉有效绝对差。
确认旧H01输出/旧预算/授权/取消/首根因顺序逐字或行为不变，旧35 CABI/25 typed断言保留。

只写outputs/external-cooperation/G02-H02-R2-REVIEW/与
docs/agent-tasks/sprint-20261018/A16-H02-R2-review-handoff.md。
可运行独立静态/数值模型检查，但数值模型不是原生实现已通过的证明。
准备独占实际CABI反例，禁止编译/调用旧DLL冒充新实现；不改作者测试/产品/冻结基线。
交accepted_staged/revise/needs_evidence逐项裁决、SHA、精确反例和未执行原生项。
密封delivery.json和handoff后停止。
