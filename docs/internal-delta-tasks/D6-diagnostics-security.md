# D6：可观测性与信息安全

## 本任务目标

让一次失败能明确区分输入为空、聚合为空、模型未调用、模型被拒绝、降级成功或前端丢字段，同时不泄露任何敏感内容。

## 只阅读这些资料

- `docs/debug-logging.md`
- `src/perfsage/diagnostics.py`
- `config/perfsage.example.json`
- 当前文件

## 执行提示词

```text
只执行 D6。在内部边界记录结构化事件：input_contract、candidate_selection、code_retrieval、knowledge_selection、llm_call、llm_validation、deterministic_fallback、report_generation、workflow_complete。事件名必须与PerfSage真实运行时一致，禁止为了验收另造candidate_aggregation。每个事件只记录状态、数量、耗时、attempt 和稳定 reason_code。严禁记录 Trace/源码/证据/模型提示词与回答正文、真实线程名、IO 文件名、应用/用例/帧标识。内部数据只允许调用内网端点；公网 DeepSeek 只能用于外部合成数据验证，配置必须隔离且默认关闭。测试要从真实链路验证降级原因可追踪。
```

## 必须实现的合成测试

制造非法模型 JSON，断言日志可串起输入→候选→模型调用→校验失败→降级→完成，并出现稳定原因码；扫描日志确认不含测试植入的敏感标记；确认没有公网请求。

```json
{
  "gate":"D6","production_entry_invoked":true,"synthetic_data_only":true,
  "diagnostic_stages":["input_contract","candidate_selection","llm_call","llm_validation","workflow_complete"],
  "fallback_reason_code":"实际稳定原因码",
  "sensitive_payload_logged":false,
  "external_endpoint_used_for_internal_data":false
}
```

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D6 --artifact .\artifacts\perfsage-delta\D6.json
```

通过标准：退出码 0；失败原因可定位；敏感标记不出现在日志和验收 JSON；通过后停止。
