# D5：报告层级、排序和参考依据

## 本任务目标

确保真实返回字段进入 PerfSage 模板并在离线 HTML 中可见，避免“后端有结果、前端看不到”。

## 只阅读这些资料

- `docs/frontend-report-contract.md`
- `src/perfsage/report_integration.py` 的输入输出边界
- `static/report.js`
- `static/report.css`
- 当前文件

## 执行提示词

```text
只执行 D5。内部工程必须使用相邻 PerfSage 中的模板/静态资源作为唯一真源，不复制后长期分叉。帧页在分析结论下方显示该帧的一条轻量优化建议和预计优化时长。应用/用例/操作/版本级建议按影响范围归属，聚合层按影响帧数降序，不使用自造分数。传递并展示 reference_materials，至少支持公开文档和 Android 16 AOSP 源码文件、符号、本地行号。禁止继续适配 frame_id 等旧字段。增加静态页面测试，并在浏览器打开合成报告检查控制台。
```

## 必须实现的合成测试

生成至少两帧、两个影响范围的离线 HTML，解析 DOM 并断言位置、排序、预计时长和参考依据；再用浏览器加载并确认控制台无错误。

```json
{
  "gate":"D5","production_entry_invoked":true,"synthetic_data_only":true,
  "html_generated":true,"browser_console_errors":0,
  "frame_recommendation_below_analysis":true,
  "reference_materials_visible":true,
  "aggregate_sorted_by_affected_frames":true
}
```

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D5 --artifact .\artifacts\perfsage-delta\D5.json
```

通过标准：退出码 0；DOM 断言和真实浏览器检查均通过；通过后停止。

