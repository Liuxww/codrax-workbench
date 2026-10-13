# PerfSage 架构迁移与团队开发计划 V1

优先解决 4000 Trace 的端到端处理效率。以现有行为契约为基线，逐步替换职责，不先重写整个工作台，也不将全部 Agent 与演进能力列为上线前置条件。

## 现有代码到目标边界

| 现有实现 | 目标责任 | 迁移方式 |
| --- | --- | --- |
| workbench/app.py、operations.py、assistant.py | presentation／application | Web 与自然语言共用 AnalysisApplication，分离理解与副作用 |
| workbench/scheduler.py、worker_capacity.py、worker.py | runtime／infrastructure | 保留当前取消和进度行为，收敛全局资源与持久工作单元 |
| vnext/engine.py、run_pipeline.py、window_tasks.py | application／runtime | 提取 WorkPlanner 与阶段活动；现有入口委托同一协调实现 |
| importer、local_tools、version/shared providers | application／ingestion | 元数据前置，传 ManifestRef，按需获取 Trace |
| trace_pipeline_vnext.py、trace_streamer 适配 | ingestion／facts | 保留官方工具与原生兜底，统一质量、身份、时钟与紧凑事实 |
| analysis/*_kernel.py、native/frame_engine.* | KernelClientPort／native | 薄适配，统一会话与 batch，不重新翻译已验证机制规则 |
| rules.py、explanations.py、paired.py | native 规则／依赖／差异模块 | 行为对照逐分支迁移；旧 Python 仅显式 oracle／回退 |
| matching、marker history、sequence kernels | native MatchingEngine | 特征和推理高效执行，离线学习独立版本化 |
| codrax_runner、llm_runner、report_answers | investigation | 统一受控工具和状态；深化与独立审查不混用输入 |
| result_store、population_evidence、aggregation | history／publication | 紧凑资产与外存汇总，报告不重复调查 |
| report、legacy_report_adapter、archives | publication／infrastructure | 只读结果投影；发布与安全清理独立 |
| knowledge、官方代码映射、历史案例 | knowledge | 版本关联与访问域，逐步增加演进和修复建议 |

这些是职责映射，不是立即移动所有文件的指令。先按边界提取与验证，再调整目录。不能仅把大函数拆成很多包装类就声称完成架构。

## 实施顺序与阶段门禁

| 阶段 | 交付 | 验收后才进入下一阶段 |
| --- | --- | --- |
| P0 契约与测量 | 冻结范围／身份／结果及预算契约，建立端到端性能基线 | 基线异常目标完全改善样例；部署 profile、阶段剖析、固定输出与取消恢复可重复 |
| P1 统一工作单元 | 元数据前置、双侧基础测量、目标问题深查、有界流水线 | 改并发／完成顺序／重试保持调查计划；同单元预算幂等；按字节背压 |
| P2 内核会话 | 只读紧凑事实、索引复用、统一 batch、减少重复打包 | 结果一致；CPU 与驻留额度分开；native 取消与 watchdog 停止可用 |
| P3 外存产物 | 增量资产、修订、查询快照、发布状态与安全清理 | 不重复计数；晚到解释不改变旧快照；报告不分析；崩溃可恢复 |
| P4 持久集群 | Temporal／PostgreSQL 权威协调、节点亲和与故障重试 | 丢确认／取消发布竞态／失联隔离均正确；旧 owner 无法提交或虚假释放容量 |
| P5 智能与历史 | 深化／旁路、组件代码、历史轻量比较 | 可执行因果条件；盲审防派生结论泄漏；缺组件映射只限制相关解释 |
| P6 受控演进 | 独立验收集、冻结门槛、绑定批准、知识／策略／模型发布 | 兼容与正确性分别评估；批准不可挪用；可回退且不重写答案 |

单机 P1 至 P3 使用与 P4 相同的工作单元与引用契约；若 P4 适配先完成，可提前启用，仍不能用框架升级代替吞吐验收。上线门禁是主链路真实规模耗时与正确性，不是完成某个类或部署了集群。

## 团队开发规则

- 每个领域指定负责人，负责边界、契约测试和兼容性；不限制其他成员提交修改。
- 变更前区分结构、性能、业务与安全变更。业务语义变更单独说明，不夹带在 C++ 搬迁里。
- 跨域变更更新 UML 权威模型、契约和 ADR，再更改实现；生成图由同一模型更新。
- 测试分为接口替换测试、内核行为测试、原始样本对照、分布式故障测试和规模性能测试。
- 控制面与内核可以按版本独立发布，能力与 ABI 明确握手，不因同名符号存在就认定兼容。
- 兼容实现有迁移范围、观测指标和退出条件；不得长期保留入口各自漂移的规则。
- composition root 装配基础设施，模块内禁止服务定位器、可变全局单例与反向导入。
- 不自动提交真实 Trace、私人配置、密钥或企业代码知识；文档例子只使用合成身份。

## 待冻结的运行决策

业务已指定单机 4000 份量级对比 <=8 小时为上线底线，理想为分布式 2–4 小时，越快越好。端到端计时包含排队与全部必需阶段，不能只统计计算时间。

指定硬件、数据字节与事件规模、冷热缓存、并发负载、磁盘／内存预算、集群共享存储、Python 运行时与离线依赖、模型数据出域政策仍需冻结。配置入口为 performance-profile.json。尚未完整的环境配置不影响先实现契约，但不能据此宣布性能验收完成。

acceptance-cases.json 将评审项映射为实现验收场景。仓库设计一致性测试只检查文档模型与样例，没有执行目标调度器或内核，不能替代将来的行为和真实规模测试。

用户已在设计评审后授权以控制台为主分模块执行效率重构。当前进度与每模块替代、验收、旧实现清理见 batch-efficiency-plan.md；不得把计划中的后续能力当作已经实施。

### HTTP 直链接入的当前组合点

workbench/link_inputs.py 对应类图 LinkInputAcquisition，app.download-links 仅验证/登记，worker 的 prepare 分支执行下载后委托 common preparation；version_path_downloads.download_url 与 UploadSink.finish(dataset_context=...) 是共用传输和带 attempt 栅栏的发布接口。未将 HTTP 下载加入分析决策，也未改变普通 Trace、窗口或确定性规则。已有版本下载保留 version_context 兼容接口，普通上传和共享目录无需迁移；新增字段存于原 request，无新增数据库表。
### 当前结果保留实现

result_retention.working_targets/clean_completed_run 是各入口共用的独占文件规则；workbench/result_cleanup_plan.py 只提供所有权与完成证明，result_cleanup.py 负责重新验证、共享派生数据脱离和后台回收，Scheduler 只触发独立维护线程。类图 RetentionService 同步计划/执行边界。任务执行 facade 的可选 defer_retention 用于宿主最终状态，未引入配置系统或不同分析规则。迁移旧共享缓存采用证明后回收，未知/未完成消费者继续保留，不能直接把整个工作区当作可删除缓存。