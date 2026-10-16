# 可直接分发的四个开发任务

2026-10-16。用户自行交给四个 Agent；主 Agent 不代为启动。此前 native-final-* 的
五项编号分工已被本次替代，避免旧“任务 4”和新“任务 4”混用。

所有 Agent 先读 AGENTS.md、architecture-v1 的 README/contracts/migration，
再读 [共享接口冻结](native-parallel-contract.md)。保持既有分析结果、范围、优先级、
缓存与预算；测试代码一起完成，全部交付后由主 Agent 集中构建和验收。

| 分发编号 | 任务书 | 唯一负责的生产文件 |
| --- | --- | --- |
| 1 | [事实、解析和范围](native-parallel-1-sources-scopes.md) | unit_sources.cpp、unit_scopes.cpp、fact_store.cpp/.h、sys_decoder.cpp、trace_lexer.cpp |
| 2 | [查询、根因和证据](native-parallel-2-investigation.md) | unit_investigation.cpp/.h、unit_verdict_projection.cpp/.h、unit_finding_projection.h、analysis_evidence.cpp/.h |
| 3 | [等待链续查恢复](native-parallel-3-continuation.md) | analysis_dependencies.cpp/.h、unit_continuation.cpp、trace_engine.cpp/.h 中 Sleep/等待图部分 |
| 4 | [比较、验证和统计](native-parallel-4-population-history.md) | unit_comparison.cpp、unit_population.cpp、unit_operations.cpp/.h、unit_operations_detail.h；可新增 unit_history.cpp/.h |

这些生产文件没有交叉编辑。任务 1/2/3 拥有的头文件只可向后兼容扩充，其他任务只读。
新增 helper 必须使用 parallel_编号_ 前缀，或任务书明确指定的文件名，不能修改公共
numeric kernel 来绕过归属。确需修改公共内核时在自己的 delivery 提交具体请求，
主 Agent 统一实施。

## 直接复制给各 Agent

**Agent 1**

> 执行 docs/agent-tasks/native-parallel-1-sources-scopes.md。先读取共享接口冻结，
> 仅修改任务 1 文件及自己的测试和 delivery。完成实现和测试代码后停止写入，
> 不运行构建/测试，不改共享控制器、Python、其他任务文件或冻结基线。

**Agent 2**

> 执行 docs/agent-tasks/native-parallel-2-investigation.md。先读取共享接口冻结，
> 仅修改任务 2 文件及自己的测试和 delivery。资源测量和续查接口已冻结，不能
> 自建第二套。完成实现和测试代码后停止写入，不运行构建/测试，不改其他任务文件。

**Agent 3**

> 执行 docs/agent-tasks/native-parallel-3-continuation.md。先读取共享接口冻结，
> 实现 native/unit_continuation.h 已声明的入口，仅修改任务 3 文件及自己的测试
> 和 delivery。预算/grant/前沿恢复由你独占，不改调查调用方。完成后停止写入，
> 不运行构建/测试。

**Agent 4**

> 执行 docs/agent-tasks/native-parallel-4-population-history.md。先读取共享接口冻结，
> 仅修改任务 4 文件及自己的测试和 delivery。消费任务 2 的测量和调查结果，
> 不重新实现根因；复用主 Agent 的 unit_business 比较契约和账本。完成后停止写入，
> 不运行构建/测试。

## 主 Agent 继续负责

- analysis_unit_contract.h、unit_continuation.h、analysis_unit.cpp、unit_json.*、
  unit_business.*、unit_completion.h 等共享契约/控制器；接通新增调查与续查接口。
- 控制台、run_trace_vnext、受控 LLM、输入/调度/持久化、owner/attempt/取消和发布。
- Python 结果装配、任务图、窗口/启动报告适配；不调用旧 Python 求解补算结果。
- 构建/安装、架构文档/UML，四份交付合并、共享测试和真实入口探针。
- 全部开发完成后集中比较完整结果、耗时和进程级峰值内存，失败不改冻结基线。

C++ 一次调用返回结论与必要证据，不要求它生成整个工作台报告协议。原生不做数据
下载/用户账号/任务管理/HTML；Python 不做解析状态机、找帧、根因、匹配或影响计算。

## 并行期间不阻塞的方法

接口头已存在时按声明开发，不等另一 Agent 构建 DLL。通过自己的合成 fixture 描述
预期，不能新增生产 stub 或静默 fallback。当数据字段缺失时给出 interface_requests，
保留 unknown/unchecked，而不是猜零或删功能。后端消费端各归唯一文件所有者。
交付完成后不要继续在后台构建或修改，防止集成期间源码代际变化。
