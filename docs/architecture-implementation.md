# Codrax 当前实现架构

唯一产品入口是工作台控制台。`workbench/cli.py` 承担服务与运维入口，`workbench/app.py` 提供 HTTP 接口，`scheduler.py` 与 `worker.py` 执行任务。独立分析 CLI 和早期内部主控／Provider V2 分析路径已退役。

| 层次 | 实现 | 职责 |
| --- | --- | --- |
| 接入与托管 | `workbench/inputs.py`、版本与共享目录模块 | 上传、下载、身份登记、生命周期 |
| 业务编排 | `vnext/tasks.py`、`window_tasks.py`、`engine.py` | 请求、批次、预算、取消、恢复、发布 |
| 原生调用 | `vnext/native_execution.py`、`native_unit.py` | 装配单元输入、执行、收据与持久化 |
| C++ 内核 | `native/analysis_unit.cpp` 及 unit_* 模块 | 解析、事实、索引、范围、匹配、根因、统计比较 |
| 工具调用 | `vnext/native_tools.py`、Codrax 与 local_tools 适配 | 执行已校验工具请求，不在 Python 重写内核决策 |
| 报告 | `vnext/report.py`、`legacy_report_adapter.py`、启动与窗口报告 | 展示已有结论与事实，不重新分析 |
| 存储与清理 | Catalog、工作台 Store、result_store、result_cleanup | 元数据、结果、恢复所需状态与生命周期 |

路径相对 `src/perfsage/`。`legacy_report_adapter` 的名称表示复用报告结构，不表示保留旧分析引擎。`trace_streamer.py` 保留显式官方导出适配，默认原生解析不依赖旧 Python 事实流水线。

原始结论名称、顺序、统计口径、半开区间、证据完整性和缓存版本不因清理改变。缺失证据保持未知，模型候选不进入已确认影响统计。删除旧 API 的测试按接口退役处理，冻结输出文件不重新生成。

[架构契约](architecture-v1/contracts.md)与[迁移计划](architecture-v1/migration.md)区分当前实现和未来目标；最新架构的分布式编排、P5/P6 源码研究与知识自演进能力保留；尚未接线的目标能力不因此宣称已完成。当前控制台实际使用的集群监控接口仍保留。

本次清理的代码与测试快照、依赖清单及验收产物位于 `outputs/console-only-retirement-20261017/`。内核源码有其他在途开发，固定 DLL 回归只说明对应构建快照的行为，不代表最新源码已构建验收。

构建只通过 `vnext/build_native.py` 与共用增量构建实现执行，部署由根目录 `update.py` 调用。
早期不完整的 `native/CMakeLists.txt` 已退役，避免产出缺少完整分析单元的库；具体命令见
[原生构建](native-build.md)。Python 的旧帧行为索引、候选分桶与操作展示采样已无生产调用，
不再保留与原生实现独立演进的副本。操作归属与覆盖的行为验收继续走完整原生入口。

输入接入负责文件登记、下载、容器展开和显式转换，原生单元负责事件解码、事实与索引。
`.sys` 默认直接原生解析，官方导出仅按显式配置使用；不恢复旧 Python 解析回退。
支持的事件及扩展位置见 [事件解码登记表](sys-event-decode-registry.md)，
操作时间域与时钟转换见 [时间对齐](trace-clock-scope-alignment.md)。
