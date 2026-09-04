# I1-2：把2.0 JSON写入最终帧DataFrame

前置：I1-1已验收。

唯一目标：在最终帧DataFrame每行写入唯一`perfsage_context` JSON列，并输出“内网字段→2.0字段→单位→空值语义”表。

必须：JSON为PerfSage唯一事实源；旧平铺列继续服务旧前端但不得覆盖JSON；冲突记录契约错误；使用`trace_path_id + function_name`作为帧键。

禁止：改上游数据库字段、为适配示例伪造字段、在此任务调用PerfSage。

验收：使用至少一条脱敏真实记录跑到最终DataFrame；打印JSON Schema通过结果；提交字段映射表、变更文件和测试结果。
