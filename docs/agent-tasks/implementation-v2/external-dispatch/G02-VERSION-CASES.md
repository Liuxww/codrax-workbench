# G02-VERSION-CASES：版本比较独立验收输入

项目`F:\Pythonproject\PerfSage`。遵守README；独立测试开发，不修改产品或作者测试。
固定已接收M01/M02/M03/H01合同及实际unit请求/收据/保存/恢复接口，读已有G02例避免重复。
H02新代码只引用已密封版本，不反推期望迎合作者结果。

只写outputs/external-cooperation/G02-VERSION-CASES/及
docs/agent-tasks/sprint-20261018/A16-VERSION-cases-handoff.md。
独占tests/g02_external_version/目录，合成输入/生成器/独立期望/断言均在该边界。
覆盖目标AB+基线AB、多个用例多execution、同操作跨Trace、插入/缺帧/歧义/
正常基线和目标0异常、一个执行周期失败/缺操作/钟表对齐失败、增量恢复/重复收据/
输入顺序变化、缺测量不可比和基线0。至少一个真正从原始synthetic ftrace输入正式路径，
不能只手写最终结果JSON或复述作者fixture。数据小且显式合成，不放私有Trace。

期望基于半开区间/身份/完整分母/事实与unknown，计数随故障识别条件不依赖根因命中。
提供可直接执行的正式native→checkpoint→reduce→ResultReader链测试和源码SHA守卫。
公共conftest不改，冻结输出不重生。可运行生成器/结构检查；目前不构建/不运行旧DLL
伪装新候选验收，真实原生检查清楚写prepared_not_run。
交独立验收实例与命令、覆盖矩阵、预期依据和运行状态，密封delivery.json后停止。
