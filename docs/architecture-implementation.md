# PerfSage vnext 当前实现架构

正式文档入口为 `python scripts/run_trace_vnext.py run`；安装后可使用 `perfsage-vnext run` 或 `perfsage vnext run`。普通文件、目录和指定窗口共用 `run`，窗口追加 `--windows`。参数及恢复方式见 [vnext 使用说明](perfsage-vnext-usage.md)。

## 职责与边界

| 层次 | 主要实现 | 职责 |
| --- | --- | --- |
| 输入与配置 | `vnext/cli.py`、`commands.py`、`entry_support.py`、`configuration.py` | 校验、配置与装配 |
| 导入与范围 | `vnext/importer.py`、`local_tools.py`、`window_inputs.py` | Trace 身份、外部指标、操作与窗口 |
| 统一事实 | `trace_pipeline_vnext.py`、`vnext/fact_model.py`、`fact_query.py` | 解析、查询、质量与预算 |
| 分析调度 | `vnext/engine.py`、`run_pipeline.py`、`window_pipeline.py` | 取证、验证、取消与恢复 |
| 根因决策 | `analysis/`、`vnext/investigation.py` | 共用规则并追加解释 |
| 统计比较 | `vnext/metrics.py`、`aggregation.py`、`reconciliation.py` | 原始账本、比较与聚合 |
| 报告投影 | `vnext/legacy_report_adapter.py`、`report.py`、`window_report.py` | 展示已有结果，不重新裁决 |
| 存储复用 | `vnext/catalog.py`、`stage_cache_vnext.py` | 运行身份、阶段结果与缓存 |

路径相对 `src/perfsage/`。适配器名称中的 `legacy` 表示复用展示结构，不要求接入旧分析入口。

普通帧、Fence、启动和操作共用 `src/perfsage/analysis` 的根因规则。输入形式选择范围和调查路径，不复制规则。原始第一条根因名称、顺序和统计口径保持不变；新增调查只追加解释，次数和时长放在详情中。

Trace 函数、调度及依赖由统一事实层提供。可选 Provider 或本地脚本补充外部指标、操作及 IO 映射，不提供另一套根因决策。契约见 [本地工具](local-tools-contract.md)及使用说明。

## 可靠性与维护

结构重构保留事实完整性、半开区间、验证、顺序、预算、缓存身份、取消和恢复约定。替换实现用行为测试及冻结输出对照验证，不能重新生成基线掩盖回归。阶段之间借用紧凑事实，不复制或序列化大型 Trace。

策略依赖事实和窄查询契约，后端与存储在组合入口装配；CLI 和报告格式不能决定根因，不引入可变全局服务容器。见 [AGENTS.md](../AGENTS.md)和[公共分析维护](shared-analysis-maintenance.md)。

[产品目标](architecture.md)、[实现状态](perfsage-vnext-implementation-status.md)与[验收记录](perfsage-vnext-acceptance-audit.md)分别说明目标和对应日期的证据。最新结构回归及现存失败见[维护记录](code-maintainability-review.md)。样本通过不代表所有平台或生产部署已验收。

报告保存为文件，不自动打开；文档整理不删除兼容代码或改变生产切换状态。
