# 原生只读探测接线（2026-10-17）

本次仅完成开发，尚未独立构建或运行测试；由主集成统一构建和验收，不改动手工验证中的 R8 服务。

## 边界与调用链

`engine.probe_inputs → native_probe.probe_inputs → _prepare_assets → native_unit.execute`
使用现有 `native-analysis-unit-request/1`，`kind=trace`、`planning_mode=source_probe`。
控制器在来源获取后提前返回标准 outcome、receipt 和空调查资格清单，不执行帧调查、根因、分组或影响计算。
新建 `native/unit_source_probe.cpp/.h`；构建源清单由主集成维护。

Python 逐来源执行宏观资源编排，每次至多持有一个 Store。原始来源身份保持不变，
复制、解压、配置的转换和官方导出继续委托共用 `_prepare_assets`；不调用 Python
`_snapshot_source`、`snapshot` 或 `query_snapshot`。所有临时数据在显式工作目录、
显式输出的父目录或项目 `outputs/native-probe` 下；成功、失败、取消均清理本次拥有的子树，
不删除原始文件，不承诺保留探测恢复资产。

最后一个来源请求携带完整来源目录的身份及各已完成原生读取状态。
目录不包含事实表，也不会触发其他来源解析。`unit_scopes.locate_probe_metrics` 直接复用
既有 `source_by_identity/get_location_time`，按侧别、完整身份及文件名/词干处理唯一性和半开区间。
同名来源歧义保留 `missing_trace_or_ambiguous`；Python 不重新匹配。
无来源且存在指标时，原生只读模式允许空来源清单，仍返回未解析指标，不把输入计数丢成零。

## 公共投影

继续返回 `perfsage-vnext-probe/1`：sources、metric_associations、metric_probe、
scan/parse_probe stage_metrics 与 summary。新增 `summary.budget_exhausted` 计数。
来源携带真实 fact-family coverage、原生后端、读取/质量/时钟/线程生命周期摘要和转换 provenance。
仅最多 20 条质量/身份诊断跨 JSON，不展开 Store 或完整事件表。

`evidence-capabilities/1` 保持原字段：事实行数不是根因；所有判断均为
`requires_scoped_evidence`、设备有效性 `not_verified`。
不可用/未记录覆盖的 event_count、生命周期数量为 null，不将缺失填成已观察到的零。
已有 Binder endpoint 行不能充当 completed delivery pairs，后者未记录时明确 unavailable。
时钟未提供逐 CPU 单调性证明时 per_cpu_monotonic 为 null，跨 CPU 全序仍为 not_proven。
完整扫描且确实为空才可标记 unobserved；partial 的空事实保持 unknown。
这两处比旧探测更保守，不改变分析结论或冻结根因基线。

原生解析预算耗尽保留 `budget_exhausted`；接入复制错误作为逐来源 failed，
整个探测保持 partial。取消继续抛出 `NativeUnitCancelled`，不会伪装成来源失败。
ABI 不可用或协议无效明确失败，不静默回退到 Python 解析。

## 待统一运行的验收

新增 `tests/test_native_source_probe.py`：真实 ABI、CLI probe、逐来源请求、
同名来源歧义、解析预算、空清单指标、取消后清理、复制失败的保守状态。
测试禁止旧 Python snapshot/query 路径，并断言无根因/分组/续查资格。
已有 `test_vnext_engine.py` 的两条 probe 公共契约用例应同批运行。
本记录不声明测试已通过，也未改变历史报告 golden hash。
