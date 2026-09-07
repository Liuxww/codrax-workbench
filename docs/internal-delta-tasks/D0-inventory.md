# D0：只盘点，不改生产代码

## 本任务目标

确认内部真实入口、旧 PerfSage 适配位置、模板来源、模型调用点、日志位置和两个工程的平级目录关系。D0 禁止修改生产代码。

## 只阅读这些资料

- `INTERNAL_AGENT_DELTA_START_HERE.md`
- `docs/README.md`（核对当前文档及任务状态，不重新执行旧增量流程）
- 当前文件

## 执行提示词

```text
只执行 D0。搜索 Codax Engineering 中真实报告入口、FrameReportService.generate 或等价入口、PerfSage 调用适配器、前端模板装载、LLM 客户端和日志配置。记录真实文件与符号，不推测。确认 PerfSage 与内部工程平级，PerfSage 是契约/知识/模板唯一真源。不得改生产代码。增加一个最小合成冒烟测试，通过真实入口生成报告；测试结束后自动写 artifacts/perfsage-delta/D0.json。不要读取 D1。
```

## 内部测试与验收 JSON

合成一帧、一个 `rule_confirmed` 根因，调用真实报告入口并确认有返回路径。D0.json：

```json
{
  "gate": "D0",
  "production_entry_invoked": true,
  "synthetic_data_only": true,
  "baseline_commit": "615dd65",
  "sibling_layout": true,
  "code_modified": false,
  "production_entry": "真实模块:真实函数"
}
```

`production_entry_invoked` 必须由冒烟测试执行结果产生；其他字段由盘点断言产生。

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D0 --artifact .\artifacts\perfsage-delta\D0.json
```

通过标准：退出码 0；没有生产代码 diff；真实入口返回报告路径。通过后停止。
