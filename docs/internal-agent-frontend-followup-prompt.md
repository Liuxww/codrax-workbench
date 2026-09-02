# 给内部Agent的前端补充适配提示词

你之前的PerfSage适配只接入了后端数据，但当前内部HTML没有显示版本总结和优化方案。请在不破坏现有总览、帧分析和DataFrame映射的前提下，完成以下前端补充。

先对照这些PerfSage源文件：

```text
templates/pages/overview.html
templates/report.html
static/report.css
static/report.js
src/perfsage/report_integration.py
docs/frontend-report-contract.md
```

不要只复制ReportData字段。需要把方案区的HTML、CSS和 `renderSolutions()` JavaScript等价合并到内部前端。若内部文件路径不同，按实际模板结构适配，不要整文件覆盖已有业务逻辑。

在Jinja渲染前必须已经执行：

```python
report_data = attach_solution_portfolio(report_data, portfolio)
```

确认ReportData包含：

```text
solution_status
solution_summary
solution_warnings
overview.optimization_solutions
solutions.overview
solutions.app
solutions.test_scene
solutions.atom_operation
solutions.frame
```

总览模板必须保留：

```text
id="solutionSummary"
id="solutionCount"
id="solutionList"
```

总览页必须显示：

- `solution_summary`版本总结；
- 总览级方案数量；
- 方案标题、机制、关联根因、影响帧数和优先级；
- 预计可优化毫秒区间；
- 预计完全解决帧数区间；
- 最多三个主要改动步骤；
- 没有总览方案时的明确空状态。

不要把app/test_scene/atom_operation/frame级方案提升到总览。当前未启用的层级页面可以只保留对应数据槽。

完成后必须验证：

1. 使用一个 `READY_FOR_REVIEW` 且含overview方案的portfolio生成HTML。
2. HTML可见文本中出现 `solution_summary` 和方案标题，不能只存在于内嵌JSON。
3. 页面加载后 `solutionCount`正确。
4. 可优化时长和完全解决帧数显示为low～high区间。
5. 浏览器控制台无JavaScript错误。
6. 无方案时显示空状态，原报告其他页面仍能使用。

最后汇报修改的模板/CSS/JS文件、ReportData挂接位置、生成的HTML路径和浏览器验证结果。
