# I6-2：接入Manifest与阶段事件

前置：I6-1已验收。

唯一目标：为一次分析生成`analysis_manifest`，并记录`analysis_id + frame_key`关联的阶段事件。

必须记录：input_validated、root_cause_selected、knowledge_matched、trace_query_completed、code_search_completed、model_called/model_skipped、recommendation_generated/degraded、report_attached。

禁止：普通日志记录Trace、源码、内部URL、Codrax原文或模型密钥。

验收：一份成功和一份PerfSage失败样例均有Manifest；失败任务为partial；日志仅含阶段、状态、耗时、数量、错误码和降级原因。
