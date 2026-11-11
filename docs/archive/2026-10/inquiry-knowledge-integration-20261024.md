# codrax 追问知识接入修复

追问原来只给模型报告/MCP工具和取证限制，没有接入平台助手已有的知识组件。
因此它既不了解项目说明，也容易把一般机制问题当作必须先找报告的问题。
本地配套部署另外漏带了研究检索所需文档；源码目录能检索不代表安装目录可检索。

本次复用 `performance_knowledge.knowledge_context`、`EXPERT_INSTRUCTIONS`、
`KnowledgeRegistry` 和 `research_knowledge` 的既有有界摘录检索，不引入向量库、
新知识服务、嵌入模型或新的原生分析规则。每轮自动带项目说明和相关机制卡；
`read_knowledge(question)` 供连续追问换主题时重新检索，计入原6次工具预算。
未选报告、未启用MCP时也能解释项目和公开机制。

固定项目资料为当前实现架构、控制台使用手册、平台知识基座，每份最多1200字符，
合计3600字符；研究资料仍复用原固定6文档、6000字符预算。
知识卡保留机制、优化必要检查与禁止推断，研究资料保留设计/未实现/待验证状态。
项目与机制解释可引用原文档路径或官方链接；当前任务实测结论仍须重新读报告及[n]来源。
知识不能补造帧、线程、耗时或根因，也不能执行任务。

标准安装通过 setuptools data-files 带入上述固定资料，支持
`share/perfsage/docs`；本机配套快照显式带入同一目录。没有任意主机路径读取接口。
选中报告时，一般机制问题不会因为选中状态而强制走报告取证；明确报告指代仍沿原链路。

本机部署复用原生SHA256
`22ff14ced4b5d6bcd9edbf40aac64f1c627b6241235ce7e575b1062250910ca2`，不等待构建。
准备快照为 `G:\codrax_test\outputs\workbench-local\deployments\inquiry-knowledge-20261024-b60459e3`，
原配套快照为 `followup-index-20261024-9571eae2`。非敏感路径/校验记录保存在
`G:\codrax_test\langchain\knowledge-release-plan.json`，不另存私有凭据配置。
回退仅将服务环境中的PYTHONPATH、PERFSAGE_NATIVE_LIBRARY和PERFSAGE_RUNTIME_MANIFEST
恢复到原配套快照并使用 `G:\codrax_test\start-service.py` 启动；不回退服务数据库。

缺口复现：新增的两项实际LangChain图测试在修改前分别检出缺知识上下文、缺read_knowledge工具。
本次相关回归的记录在G盘，最终部署和真实模型多轮结果见本文件后续验证记录。

验证结果：相关集中回归72项通过；另两项新测试原先把异常文案当作错误码匹配，
改为检查WorkbenchError.code后，知识专项7项全部通过（含已有重叠项及新增响应大小检查）。
实际G盘部署快照知识与机制回归21项通过，源代码类图校验通过。
记录分别为 `knowledge-final.xml`、`knowledge-final-extra.xml`、`knowledge-installed.xml`，
位于 `G:\codrax_test\langchain`。没有重建冻结输出。

最终快照真实模型四轮全部通过：项目入口/职责、swapBuffers提交代理与物理显示区别、
切换鸿蒙ReceiveVsync/RS身份、FFRT机制不能反推当前报告根因。
每轮均实际调用read_knowledge，首轮关闭MCP仍通过；每轮新进程并完成回收，
耗时32.297/43.297/42.578/61.547秒，仍在原120秒总预算内，无重试。
完整记录 `G:\codrax_test\langchain\knowledge-real-model.json`，仅合成问题，没有发送真实Trace。

确认无运行/排队任务后已启用上述配套快照，按既有start-service.py启动，
http://127.0.0.1:8765/health 返回ok、release=bbd8749a041857f9f78dbedb；
监听进程的PYTHONPATH核对为上述G盘快照。当前服务保持运行。
