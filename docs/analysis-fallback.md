# vNext 通用分析回退

这是 vNext 的通用回退配置，用于普通 `run` 帧分析、`run-windows --kind fence-gap` 和 `run-windows --kind startup`。普通帧分析先完成确定性取证，再将影响较大且解释不足的目标帧交给 LLM，仍未解答时交给 Codrax；跨帧规律不触发 Codrax。启动区间可使用同一 LLM 池，但不把整个启动区间交给单帧专用的 Codrax。观测区间分析先识别应用绘帧、同进程 RenderThread 的 `swapBuffers` 和最长未提交区间，再在该区间有限地查询主线程与 RenderThread 的调度、函数等事实。按业务口径 `swapBuffers` 算应用侧送显；同进程 RenderThread 的区间内没有 `swapBuffers` 则报告“应用未送显”，但这只是观察到的结果，不能单凭它确定为什么未送显，也不能替代硬件 present 证据。

只有确定性取证仍无具体结论的区间才进入 LLM。LLM 只收到提取出的少量事实，不收到原始 Trace；输出必须是 JSON，引用输入事实 ID，且包含具体原因，否则视为未解答。LLM 答案仍属于候选解释；有完整目标帧时继续交给 Codrax 寻求确定性证据。Codrax 结果沿用已有的落盘 JSON 契约，仅 `causal_qualifier=proven` 会写入确定根因。三步都不能确认时，报告保留候选线索与证据，不把中间状态伪装成已证明的根因。

配置示例位于 [analysis-fallback.example.json](../examples/config/vnext/analysis-fallback.example.json)。复制后修改绝对路径、API 地址和模型名，用 `--config /path/to/config.json` 指定。`llm.endpoints` 和 `codrax.executables` 都可配置多项；每项独占一个 worker，按队列并发处理不同帧或区间。`max_tasks_per_run` 分别限制两类外部调用总数。API 密钥只从各端点的 `api_key_env` 指定的环境变量读取，不写进配置或报告。Codrax 支持 `--providers`，示例中每个 worker 指向不同的 `providers.yaml`，因此可以使用不同 API；执行工作目录会选 Trace 所在目录，以满足 Codrax 对输入路径的约束。

Codrax 只能读取文本 Trace。二进制 `.sys` 若需交给 Codrax，必须配置 `codrax.text_conversion` 使用官方转换器；未配置时记录跳过，不阻塞本地分析和报告。LLM、Codrax 默认均关闭，失败和超时同样不阻塞主流程。

多个 Codrax 实例可仅登记 `id` 和绝对路径 `path`，省略 `args` 时自动使用 `--request {request_prompt} --htrace {trace_path} --root-causes-out {output_json}`。Trace 路径、当前目标帧提示词及结果路径均由运行逻辑生成，不需要手工填写；自定义 args 仍供不同 CLI 或 providers 参数兼容使用。执行目录始终为实际输入 Trace 的父目录，旧配置 cwd 忽略；大文件产生有界上下文时以该上下文文件的父目录执行。request.json 和 result.json 保存在项目执行工作区的 e/<run_id>/codrax/<observation_id>/ 下，与输入目录解耦，重复尝试会清理旧结果防止误读。

示例：

```bash
export PERFSAGE_LLM_KEY_1='...'
export PERFSAGE_LLM_KEY_2='...'
python scripts/run_trace_vnext.py run /path/to/traces \
  --workspace outputs/vnext --config config/vnext/analysis-fallback.local.json

python scripts/run_trace_vnext.py run-windows windows.xlsx --kind fence-gap \
  --frame-platform all --workers 4 --workspace outputs/fence-windows \
  --config config/vnext/analysis-fallback.local.json
```

`--frame-platform` 可选 `all`（默认）、`aosp` 或 `harmony`，只筛选参与分析的帧打点。
