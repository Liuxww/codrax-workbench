# I6-3：让分析Manifest贯穿HTML产物

前置：I6-2已验收。

唯一目标：生成`analysis_manifest`，将其摘要和`manifest_id`写入最终HTML/ReportData，供审计定位。

必须：记录阶段、状态、耗时、计数、错误码和受控引用；普通日志不包含Trace、源码、模型原文或敏感路径。

禁止：把完整Manifest正文写进页面；用Manifest改变根因或建议结果。

验收：合成一次成功和一次模型超时任务；两份HTML均能显示`manifest_id`，审计文件可按ID定位阶段失败。

阶段测试：由真实端点保护、超时降级、日志和Manifest测试生成`stage6.json`，执行`verify-internal-stage --stage 6`；未PASS不得执行I7-1。
