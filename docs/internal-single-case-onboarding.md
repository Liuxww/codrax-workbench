# PerfSage主导分析：统一接入入口

PerfSage主导分析只保留一个启动脚本：`scripts/run_live_case_analysis.py`。

执行[Provider分阶段接入与验收](internal-provider-v2-onboarding.md)，字段以[接口契约](provider-contract-v2-draft.md)为准。适配模块提供零参数工厂`create_provider()`；内部配置自行确定数据范围。

```text
python scripts/run_live_case_analysis.py --provider-root "<适配模块所在目录>" --module "<适配模块名>" --workers 1
```

本页原先N0→N3说明中的旧工厂、dataset-id、应用及用例过滤参数已经被最新契约替代，不再用于此入口。不要同时适配两套Provider；已经实现的内部查询函数可以在create_provider()返回对象中复用，不要求重写数据来源。

仅区分两种工作方式：

- **PerfSage主导分析**：上述统一入口，由PerfSage查询、分析、按需取证并生成分阶段报告。
- **内部工程主导的既有生产功能**：原有数据组装、报告服务及调用方式保持不变，不因本次入口合并迁移或删除。

不是再增加一个生产报告入口，也不要求重做既有perfsage_context适配。
