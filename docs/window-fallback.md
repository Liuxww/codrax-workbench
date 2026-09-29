# 观测区间分析的确定性取证与回退

`run-windows --kind fence-gap` 首先在 Trace 中识别应用绘帧、同进程 RenderThread 的 `swapBuffers` 和最长未提交区间，再在该区间有限地查询主线程与 RenderThread 的调度、函数等事实。`swapBuffers` 只代表提交，不证明已经送显；单纯缺少打点不会被当成根因。

只有确定性取证仍无具体结论的区间才进入 LLM。LLM 只收到提取出的少量事实，不收到原始 Trace；输出必须是 JSON，引用输入事实 ID，且包含具体原因，否则视为未解答。仍未解答且有完整目标帧的区间才交给 Codrax。Codrax 结果沿用已有的落盘 JSON 契约，仅 `causal_qualifier=proven` 会写入根因。三步都不能确认时，报告显示“原因未明确”，中间状态留在证据中。

配置示例位于 [window-fallback.example.json](../config/vnext/window-fallback.example.json)。复制后修改绝对路径、API 地址和模型名，用 `--config /path/to/config.json` 指定。`window_llm.endpoints` 和 `codrax.executables` 都可配置多项；每项独占一个 worker，按队列并发处理不同区间。`max_tasks_per_run` 分别限制两类外部调用总数。API 密钥只从各端点的 `api_key_env` 指定的环境变量读取，不写进配置或报告。Codrax 支持 `--providers`，示例中每个 worker 指向不同的 `providers.yaml`，因此可以使用不同 API；执行工作目录会选 Trace 所在目录，以满足 Codrax 对输入路径的约束。

Codrax 只能读取文本 Trace。二进制 `.sys` 若需交给 Codrax，必须配置 `codrax.text_conversion` 使用官方转换器；未配置时记录跳过，不阻塞本地分析和报告。LLM、Codrax 默认均关闭，失败和超时同样不阻塞主流程。

示例：

```bash
export PERFSAGE_LLM_KEY_1='...'
export PERFSAGE_LLM_KEY_2='...'
python scripts/run_trace_vnext.py run-windows windows.xlsx --kind fence-gap \
  --frame-platform all --workers 4 --workspace outputs/fence-windows \
  --config config/vnext/window-fallback.local.json
```

`--frame-platform` 可选 `all`（默认）、`aosp` 或 `harmony`，只筛选参与分析的帧打点。
