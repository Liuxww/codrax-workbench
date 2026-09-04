# I2-1：在最终裁决后调用PerfSage

前置：I1-2已验收。

唯一目标：仅在Codrax后校验和版本差异裁决完成后调用PerfSage的`SolutionMiningWorkflow.run`，传入最终帧DataFrame和内部阈值。

必须：PerfSage路径与内部工程平级；调用失败捕获并返回原有报告流程；记录阶段事件但不记录Trace、源码、URL或Codrax原文；先用`enable_model_refinement=false`验证确定性输出。

禁止：把OSS/Codrax原始文本另行塞给PerfSage、在本任务改HTML。

验收：一条正式根因帧得到一条建议；纯oss_fallback帧得到`reference_only`且无收益；PerfSage异常时原报告仍输出。
