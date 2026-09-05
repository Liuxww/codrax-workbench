# PerfSage关键节点调试日志

调试日志用于区分“未进入PerfSage、模型未调用、模型失败、模型输出被拒绝、确定性降级、报告未合并、HTML未渲染”等情况。

## 启用方式

```powershell
python run.py analyze-frames input.json --mock --debug `
  --log-file artifacts/perfsage-debug.log `
  --output artifacts/solutions.json
```

渲染阶段同样支持：

```powershell
python run.py render-report report-data.json report.html `
  --solutions artifacts/solutions.json `
  --debug --log-file artifacts/perfsage-debug.log
```

正式模型调用时去掉`--mock`。`--debug`输出到控制台；`--log-file`同时写入指定文件。

## 关键阶段

- `input_contract`：输入是否被解析，实际帧数和警告数。
- `candidate_selection`：正式候选、LLM候选和确定性候选数量。
- `code_retrieval`：是否配置代码目录、是否命中源码、索引是否可用。
- `knowledge_selection`：匹配类别和历史案例数量。
- `llm_call`：是否调用、次数、耗时、返回建议数或规范化失败码。
- `llm_validation`：模型结果是否通过质量门禁。
- `deterministic_fallback`：是否降级及原因。
- `portfolio_build`：最终建议数量及生成来源构成。
- `report_merge`：建议是否进入概览、应用、用例、操作和帧页面数据。
- `html_render`：HTML是否完成、字节数及帧/概览建议数量。

`analyze-frames`的结果还会在`metadata.pipeline_diagnostics`保留同一组机器可读事件，内部工程不得删除。前端不展示该字段。

## 信息安全约束

日志不得包含原始Trace、根因证据、Prompt、模型回答、源码片段、内部URL、代码路径或API密钥。当前内置日志只记录阶段、状态、数量、耗时、布尔值和规范化原因码。需要检查原始内容时，应使用内网受控调试工件，不能将其加入普通日志或HTML。
