# 主动分析增量接入与验收

本轮不改逐帧契约，不新增 Provider。沿用根目录入口规定的两个工厂及其参数、返回值。
先完成 O/P 的真实来源确认与真实数据门禁，再执行下列步骤。不能用演示数据通过内部验收。

## A1：外部回归

使用安装好 PerfSage 的 Python 环境执行：

```console
python -m pytest tests/test_active_diagnosis.py tests/test_diagnosis_orchestrator.py -q
```

必须全部通过。测试失败不得修改测试、断言、输入构造或生产阈值来绕过；报告失败位置。
这只验证外部算法，不代表真实接口通过。

## A2：单用例真实运行

`your_adapter` 替换为真实适配模块；必须包含已经确认来源的
`create_operation_context_provider()` 和 `create_trace_context_provider()`。

```console
python scripts/run_test_case_diagnosis.py --provider-module your_adapter --app-name APP --test-scene-name CASE --mode difference --max-trace-queries 128 --output outputs/real_case.json
```

目录加载只拿操作清单；随后只加载指定应用/用例的真实数据。
输出同名 JSON 和 HTML。不得把本项目 DemoProvider 接到内部入口，不能预填分析结果。
接口调用顺序、字段释义继续以 `internal-provider-field-dictionary.md` 为准。

逐项验收并留下本机记录：

1. 目标/基线帧数、丢帧数与真实查询计数一致；多 trial 不串组。
2. 控制台能看到匹配、轻扫、选择、取证、调整探查方向、逐帧验证。
3. 对至少一条实际 Provider 调用核对帧标识、side、时间范围、返回树节点。来源无法确定必须问用户，不得返回假树或空树遮掩。
4. 抽查至少一个正命中和一个未命中/无法判断帧，沿同名调用路径或等待关系核对目标与基线差值。
5. 命中+未命中+未检查等于候选范围；丢帧命中只来自丢帧表；未验证不得标成全量确认。
6. 返回 `empty` 只表示已查询为空，不表示未提取。`coverage.complete` 未提供时，共同出现的特征仍可比较；不能把基线缺少的路径按零计算，也不能给出完整排除结论。不要为通过验收硬填 true。
7. 达到取证预算继续生成报告，明确标出未检查帧，不伪造覆盖率。

未自然出现的现象标记“本次未覆盖”，另选真实用例验证；不得修改真实数据制造现象。

## A3：优化模式

将 A2 命令改成 `--mode optimization`，基线可为空。输出重复调用/较长等待的机会，
不把它们直接认定为可消除的负载。必须核对至少一个具体函数或线程对象；无命中允许无建议。

## A4：接回现有报告（可选，默认不开启）

在 PerfSage 自己的配置文件 `progressive_analysis` 中设置：

```json
{"enabled": true, "engine": "active", "analysis_mode": "difference", "max_trace_queries": 128}
```

原有 `FrameReportService.from_config(trace_context_provider=provider)` 和
`generate(frame_df, operation_context_provider=provider)` 不变。两个 provider 是各自的实际实例。
`engine` 不设置时仍为 legacy，既有生产链路不变。先用单用例脚本验收，再启用正式报告。

## 历史对照（可选）

单用例命令追加 `--history-db PATH --history-id ID1 --history-id ID2 --history-id ID3`；
顺序由用户指定。只读已存档真实数据，不自动选择或清理历史。

本轮不接 Codrax 自动调用、不依赖 LLM。确认的是具体特征及其影响范围，
不是证明某机制有 bug，更不是经过真机验证的优化收益。
