# D1：输入契约 v2.1

## 本任务目标

只修改 Codax Engineering → PerfSage 边界适配器，不修改问题分析、模型或前端。

## 只阅读这些资料

- `contracts/perfsage-context-v2.0.schema.json`
- `contracts/perfsage-context.schema.json`
- `docs/data-contract-v2.1.md`
- 当前文件

## 执行提示词

```text
只执行 D1。将每帧每个正式根因转换成独立 context。root_cause_id 是实例追踪键，路由字段为 perfsage_category，允许多个根因使用相同 category。正式 source 仅允许 rule_confirmed 和 codrax_validated；oss_fallback 不传入 PerfSage。使用 function_name、frame_func_info、io_file；不得输出 frame_id、trace_points、call_stack_functions、io_files 等旧别名。cpu_load 原值若为 us，在边界转换为 ms，字段名仍为 cpu_load。无真实有向关系时只传 blocking thread statistics，不构造 wakeup edges。空根因帧允许输出空 context 列表。测试必须调用真实生产入口。
```

## 必须实现的合成测试

1. `rule_confirmed`：规则差异根因正常进入。
2. `codrax_validated`：后校验后的 Codrax 根因正常进入。
3. `empty`：无正式根因，不把 OSS fallback 混入统计。
4. `three_causes`：同一帧三个根因分别产生 context，其中两个可使用相同 category，且 root_cause_id 各不相同。
5. 输入 `cpu_load=3200us`，边界输出 `3.2ms`。

D1.json 的 `cases` 含上述四个 `name`，并由测试写出：

```json
{
  "gate": "D1",
  "production_entry_invoked": true,
  "synthetic_data_only": true,
  "cpu_load_unit": "ms",
  "one_context_per_cause": true,
  "legacy_aliases_emitted": false,
  "cases": [{"name":"rule_confirmed"},{"name":"codrax_validated"},{"name":"empty"},{"name":"three_causes"}]
}
```

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D1 --artifact .\artifacts\perfsage-delta\D1.json
```

通过标准：退出码 0；四个生产链路测试通过；传出结构可通过 PerfSage schema；通过后停止。
