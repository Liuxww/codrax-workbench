# D3：稳定输出与确定性降级

## 本任务目标

消除“时而有建议、时而没有”的不稳定；模型只做受约束的细化，不控制报告能否生成。

## 只阅读这些资料

- `docs/recommendation-taxonomy-v1.md`
- `docs/debug-logging.md`
- `src/perfsage/solution_mining.py` 的公开入口和返回契约（不要复制实现）
- 当前文件

## 执行提示词

```text
只执行 D3。每个有正式根因的帧必须恰好返回一条 frame 级优化建议。版本/应用/用例/操作建议只能由帧建议聚合产生。初版一个版本最多调用模型一次；模型关闭、超时、抛异常、返回空文本、非法 JSON、结构校验失败时必须继续走 PerfSage 确定性降级，生成完整报告并记录 reason_code。不得吞异常后返回空 solutions，不得在内部自行拼装泛化建议。
```

## 必须实现的合成测试

固定两帧，分别覆盖 `model_disabled`、`timeout`、`invalid_json`、`empty_response` 四种情况。每种均通过真实入口断言：报告生成；每帧建议数恰好为 1；不存在空标题/空动作；一次版本处理的模型调用数 ≤ 1。

```json
{
  "gate":"D3","production_entry_invoked":true,"synthetic_data_only":true,
  "max_model_calls_per_version":1,
  "cases":[
    {"name":"model_disabled","report_generated":true,"one_recommendation_per_frame":true},
    {"name":"timeout","report_generated":true,"one_recommendation_per_frame":true},
    {"name":"invalid_json","report_generated":true,"one_recommendation_per_frame":true},
    {"name":"empty_response","report_generated":true,"one_recommendation_per_frame":true}
  ]
}
```

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D3 --artifact .\artifacts\perfsage-delta\D3.json
```

通过标准：退出码 0；四种模型故障均仍生成每帧一条建议；通过后停止。

