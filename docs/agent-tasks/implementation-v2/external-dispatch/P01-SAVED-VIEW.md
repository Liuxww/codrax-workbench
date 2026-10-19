# P01-SAVED-VIEW：已接收核心结果的报告展示子集

项目`F:\Pythonproject\PerfSage`。遵守README，只做P01允许提前交付的保存结果子集。
输入当前M03/H01/U02/S01/S02/E01已接收合同、ResultReader和报告实际投影；
不等待但也不消费尚未核准H02/O04/R13/C11/C12未来字段。
先核当前页面已有能力：满足的给证据复用，不生成第二报告系统。

只写outputs/external-cooperation/P01-SAVED-VIEW/及
docs/agent-tasks/sprint-20261018/A07-P01-SAVED-VIEW-handoff.md。
私有候选独占新模块建议src/perfsage/vnext/saved_core_evidence_report.py；
static/report.js、templates和正式report调用仅精确staged接线补丁。
不改主报告模型/已有根因/统计/主题全局样式，不接助手确认/多步计划界面。

落实保存结果读取→只读投影→正式报告区块/证据下钻：双侧测量覆盖/正常基线/
不可比、历史冻结修订、责任证据缺口、方案candidate/ready/implemented/benefit_verified分开。
E01只展示脱敏缺口采集状态，不暴露工作区路径/凭据/私密来源。
旧结果缺字段显示未记录；未知不变0/正常/已排除，不把研究accepted称实施/收益。
不回读Trace、不重新计算根因/差值，不修改概览首根因聚类或丢帧计数。

独占Python/JS合成行为测试可执行：新旧结果、部分缺失、正常基线、错误引用、
大型分页/有界DOM及HTML转义；不写伪页面替代正式接线，不自动打开报告。
交实际函数/保存字段/调用补丁和页面测试，最终控制台端到端由总控集中验收。
密封delivery.json与handoff后停止，不宣称P01整项完成。
