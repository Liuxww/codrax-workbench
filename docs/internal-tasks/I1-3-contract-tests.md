# I1-3：为2.0上下文补最小契约测试

前置：I1-1、I1-2已验收。

唯一目标：为内部最终裁决输出的`perfsage_context`增加四个脱敏测试样例，并用PerfSage的`contracts/perfsage-context.schema.json`校验。

必须覆盖：三条正式根因；无正式根因；仅`fallback_root_cause`；经后校验的`codrax_validated`根因。验证`cpu_load`为ms、JSON优先于平铺列。

禁止：调用模型、读取真实Trace正文、改动根因裁决。

验收：四个样例全部通过Schema；每个失败样例能打印JSON路径；测试命令和输出可复现。

阶段测试：由上述真实契约测试生成`stage1.json`，执行`verify-internal-stage --stage 1`；未PASS不得执行I2-1。
