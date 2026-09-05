# D2：统一分类与专家分支

## 本任务目标

让内部只传统一 `perfsage_category` 和事实，具体建议由 PerfSage 专家手册决定；禁止内部再维护一套同义类别或建议模板。

## 只阅读这些资料

- `contracts/category-relations.schema.json`
- `contracts/expert-playbook.schema.json`
- `docs/category-routing-rules.md`
- `docs/expert-playbook-sleep-blocking.md`
- `docs/expert-playbook-priority-inversion.md`
- `docs/expert-playbook-phase-high-load.md`
- 当前文件

## 执行提示词

```text
只执行 D2。使用内部已确定的 perfsage_category，不根据根因中文文本另造类型 ID。把可用事实完整送入 context：五态时长、key_thread_info、frame_func_info、io_file、caller、priority、mean_supply、phase_name、场景和影响时长。Runnable 长不能使用 mean_supply；mean_supply 只解释 Running。priority_inversion 是 sleep_blocking 中关键阻塞线程 Runnable 占主导的特例。IO 传 Top1 文件及次数；D 状态尽量传 caller；Binder 聚合结论仍保留逐线程信息。接入 PerfSage 返回的 branch_id、机制、动作、风险和参考依据。禁止把“减少耗时/降低负载/缩减归因耗时”视为合格建议。
```

## 必须实现的合成测试

通过真实入口各跑 12 类一次：`priority_inversion`、`cpu_scheduling_delay`、`shader_compilation`、`gc_long_pause`、`jit_compilation`、`compute_supply_shortage`、`phase_high_load`、`gpu_long_task`、`synchronous_binder`、`sleep_blocking`、`lock_contention`、`io_blocking`。

每个 case 写出 `category`、实际 `branch_id`、`recommendation_non_generic` 和 `reference_count`。测试应断言建议包含可执行动作且不命中禁用空话；参考依据至少一条。

```json
{"gate":"D2","production_entry_invoked":true,"synthetic_data_only":true,"cases":[{"category":"sleep_blocking","branch_id":"实际值","recommendation_non_generic":true,"reference_count":1}]}
```

示例只展示一项，文件中必须包含全部 12 类。

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D2 --artifact .\artifacts\perfsage-delta\D2.json
```

通过标准：退出码 0；12 类齐全；不存在泛化建议；通过后停止。
