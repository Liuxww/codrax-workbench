# D0–D8 增量适配顺序与硬门禁

> 旧任务参考，当前不执行。当前 R0 已完成，执行入口为 [当前适配入口](../../INTERNAL_AGENT_START_HERE.md)。下方合成数据门禁仅为旧自测参考，不能替代 R1 的真实数据来源对账与验收。

基线：PerfSage commit `615dd65`。任务必须严格按 D0 → D8 顺序执行。

| 任务 | 目标 | 通过后才可读取 |
|---|---|---|
| D0 | 盘点真实入口、旧适配和目录关系，不改生产代码 | D1 |
| D1 | 对齐 v2.1 输入契约和根因语义 | D2 |
| D2 | 接入统一 category 与 12 类专家分支 | D3 |
| D3 | 保证每帧一条建议及模型失败降级 | D4 |
| D4 | 接入大代码仓索引、AOSP 证据和安全回退 | D5 |
| D5 | 对齐前端层级、排序、位置与参考依据 | D6 |
| D6 | 接入结构化诊断日志和数据安全边界 | D7 |
| D7 | 隔离离线研究雷达，不阻塞报告运行 | D8 |
| D8 | 保留集综合验收与完整回归 | 完成 |

内部验收文件统一写到：

`<parent>/codax_engineering/artifacts/perfsage-delta/DN.json`

从 Codax Engineering 根目录运行门禁：

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate DN --artifact .\artifacts\perfsage-delta\DN.json
```

门禁退出码必须为 0 且末行包含 `DN PASS`。`--tests-only` 只供 PerfSage 外部开发自检，内部适配验收禁止使用。

共同约束：

- 内部测试要调用实际的 DataFrame/JSON → FrameReportService.generate（或当前等价生产入口）完整路径。
- 验收 JSON 只能由测试根据真实返回值和诊断事件生成，不得由人工填写结论。
- 验收数据全部合成，不包含内部敏感数据。
- 与内部现有字段冲突时，内部字段可保留，但进入 PerfSage 边界前必须转换成契约字段；禁止要求 PerfSage 重新兼容错误别名。
- 失败时只修改当前任务，保留失败日志；不得以关闭校验、吞异常、写死前端数据或伪造 JSON 的方式过门禁。
