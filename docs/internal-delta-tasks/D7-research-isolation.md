# D7：离线研究雷达隔离

## 本任务目标

确认论文扫描是外部、定期、人工审核的知识演进渠道，不进入内部报告运行热路径。

## 只阅读这些资料

- `docs/research-radar.md`
- `config/research-radar-sources.json`
- `data/research_radar/seed_top_systems_2025.json`
- 当前文件

## 执行提示词

```text
只执行 D7，不把论文搜索或摘要提炼移植到内网运行链路。检查 Codax Engineering 的报告入口没有导入、执行或联网更新 research_radar。内部只允许消费经过人工审核后正式发布的 PerfSage 知识版本。用外部种子数据验证候选至少三条、每条保留摘要原文技术点、每条 never_auto_promote=true。不要增加定时联网任务。
```

## 必须实现的合成测试

静态检查及运行时网络桩共同证明报告生成不触发研究雷达和公网；读取种子验证三条候选、原文引用与禁止自动晋升。

```json
{
  "gate":"D7","production_entry_invoked":true,"synthetic_data_only":true,
  "external_only":true,"runtime_imports_research_radar":false,
  "candidate_count":3,"exact_quote_all":true,"never_auto_promote_all":true
}
```

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D7 --artifact .\artifacts\perfsage-delta\D7.json
```

通过标准：退出码 0；报告热路径零论文更新、零公网请求；通过后停止。

