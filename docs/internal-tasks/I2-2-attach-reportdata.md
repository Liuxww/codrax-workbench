# I2-2：将PerfSage组合结果挂入ReportData

前置：I2-1已验收。

唯一目标：使用`attach_solution_portfolio`把建议组合挂到现有ReportData，再调用现有`FrameReportService.generate`。

必须：帧页只显示一条建议；总览按影响帧数排序；reference_only只出现在帧页；保留`solution_fingerprint`、状态、知识引用、代码引用和降级原因。

禁止：修改原有根因、指标计算或复制第二份前端模板。

验收：提供一份完全合成ReportData生成HTML；确认帧、原子操作、用例、应用和总览页面均不报错；原HTML字段保持可用。
