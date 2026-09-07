# 内部进度日志适配

同步 `src/perfsage/diagnostics.py` 和 `src/perfsage/solution_mining.py`，保持调用 `SolutionMiningWorkflow.run()`。无需修改输入字段。

未设置专用日志 handler 时，PerfSage 自动向 stderr 输出 INFO 进度；内部任务管理器应采集 stdout 和 stderr。若内部已配置 `perfsage.pipeline` handler，请确保 logger 和 handler 均允许 INFO。不要把整个提示词、模型回答、源码或证据打印出来。

每次执行有独立 run_id。输入处理、候选选择、代码检索、知识选择、提示词构建、模型调用均有阶段日志；模型调用包含 batch、total_batches、retry。长步骤每30秒输出 running 心跳、stage_elapsed_ms 和 elapsed_ms。心跳仅证明监控线程存活且工作尚未返回，不证明外部模型服务正常或任务一定在推进。异常会记录 WORKFLOW_EXCEPTION 并继续向调用者抛出原异常。

验收：用真实数据运行，启动后能看到 input_contract、candidate_selection 等日志；长模型请求能看到 llm_call running 心跳；返回或异常后该 run_id 不再产生心跳。控制台日志不得包含帧标识、根因名、内部路径或异常原文。可运行 `python -m pytest tests/test_pipeline_progress.py -q` 验证心跳及退出行为。
