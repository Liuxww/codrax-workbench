# I1-1：在最终裁决点构造perfsage_context 2.0

前置：I0-1已验收并明确最终帧DataFrame写入函数。

唯一目标：只在该函数旁新增一个纯转换函数，将已经裁决完成的单帧最终结论转换为`perfsage_context 2.0`字典；本任务不调用PerfSage，不改前端。

必须：读取`[PERFSAGE_ROOT]/contracts/perfsage-context.schema.json`和示例；正式根因只写`rule_confirmed/codrax_validated`；版本对比只使用差异Top3；`oss_fallback`写独立`fallback_root_cause`；`cpu_load`从us转ms；缺失值不得写0。

禁止：重新分析根因、修改OSS/Codrax/后校验、猜测字段、复制模板。

验收：提供4个合成单元测试（正式Top3、空正式根因、纯补位、版本差异）；每个对象通过Schema；输出真实修改文件、函数、调用方和测试命令。
