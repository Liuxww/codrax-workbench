# D8：保留集综合验收

## 本任务目标

只做修复和最终验收，不再引入新架构。使用此前任务未用作开发样例的合成保留集走完整生产链路。

## 只阅读这些资料

- D0–D7 各任务的最终验收记录
- `docs/README.md`（核对当前文档及任务状态，不以历史增量记录证明验收完成）
- 当前文件

## 执行提示词

```text
只执行 D8。构造至少 10 个此前未用于分支开发的合成保留用例，覆盖规则根因、Codrax 后校验根因、同帧三根因、重复 category、模型失败、IO/D/Sleep/Runnable/Running、代码命中/未命中/无权限、AOSP 参考依据和离线 HTML。全部通过真实生产入口。检查每帧一条建议、聚合范围与排序、无泛化空话、无伪造事实/源码、日志无敏感内容。运行内部工程完整回归。只修失败，不扩大功能。
```

## 必须实现的测试与验收 JSON

D8.json 必须由保留集测试和内部完整回归结果自动写出：

```json
{
  "gate":"D8","production_entry_invoked":true,"synthetic_data_only":true,
  "held_out_case_count":10,
  "hallucinated_fact_count":0,
  "fabricated_source_count":0,
  "all_previous_gates_passed":true,
  "internal_full_regression_passed":true
}
```

## 最终门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D8 --artifact .\artifacts\perfsage-delta\D8.json
```

D8 会运行 PerfSage 的全部现有回归测试，因此耗时明显高于前七项。

完成标准：退出码 0；D0–D8 的验收 JSON、内部测试命令和提交记录齐全。此后才可宣布增量适配完成。
