# PerfSage vnext 接入入口

当前使用和开发统一以 vnext 为准。旧 R1、D0–D8、Provider v2 用例流程及报告服务说明不再作为接入任务。
2026-10-13 起仅支持控制台和 `scripts/run_trace_vnext.py` 分析入口。旧 IssueCard API、
优化提案 CLI、内部逐帧计划/Provider 用例编排及相应验收入口已退役；不要按历史文档重建这些接口。
`run.py` 和已安装的 `perfsage` 命令仅转发到 vnext，不再接受旧 IssueCard 命令。

1. 阅读 [vnext 使用说明](docs/perfsage-vnext-usage.md)和[配置说明](config/README.md)。
2. 分析 Trace 文件或目录使用 `python scripts/run_trace_vnext.py run`；指定窗口追加 `--windows`，输入见[窗口契约](docs/window-analysis-input.md)。
3. 用例、操作与 IO 映射按[本地工具契约](docs/local-tools-contract.md)和[脚本适配说明](docs/internal-local-tools-adaptation-prompt.md)接入。工具接收分析目录，返回操作起止时间序列及 `dev:{ino:file}` 映射；不恢复旧的逐 Trace 文件映射接入。
4. 已有 Provider 的可选外部丢帧标签与事件仅按使用说明的 Provider 小节接入，不要求实现旧用例工作流的全部查询接口。
5. 转换和事实完整性按[统一事实层](docs/trace-ingestion-architecture.md)检查。来源、单位或时钟不明时先澄清，不用空结果或模拟数据冒充成功。

根因规则和约束见 [AGENTS.md](AGENTS.md)、[公共分析维护](docs/shared-analysis-maintenance.md)及[维护记录](docs/code-maintainability-review.md)。格式回归、真实对账与生产验收分开记录。

此说明不改变兼容代码、分析输出或生产切换状态。
