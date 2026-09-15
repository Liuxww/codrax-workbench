# 单用例主动诊断 v0.1

## 目标

一次只分析一个`app_name + test_scene_name`及其全部目标/基线trial。全量帧用于轻量观察和影响计数，昂贵的调用树或唤醒树仅查询高优先级假设的代表帧。

固定流程：

```text
输入检查 → 全量轻扫 → 观察项 → 候选假设 → 优先级排序
→ 代表帧取证 → 假设验证 → 全量轻量特征影响计数
```

帧对齐优先利用点击事件及其出现顺序、帧相对点击事件的位置、生命周期位置和单调序列。已有匹配结果作为强先验用于提高精度，但不是不可推翻的真值；当事件、生命周期和序列证据明显冲突时允许纠正。帧耗时与调度状态是版本变化的结果，只作为弱辅助特征。

`Observation`只描述数据现象；`Hypothesis`描述待验证解释；只有进入Top候选并经过验证的内容才形成`IssueCase`。代表帧事实只能支持假设，不能冒充全部影响帧都具备相同深度路径。

## 独立运行

运行内置原始数据用例：

```powershell
python scripts\run_test_case_diagnosis.py
```

结果写入`outputs/test_case_diagnosis.json`。该入口不调用方案生成模型，也不渲染HTML。

运行一个JSON数据集中的指定用例：

```powershell
python scripts\run_test_case_diagnosis.py `
  --input <operation-context.json> `
  --app-name <应用名> `
  --test-scene-name <用例名> `
  --output <结果.json>
```

直接使用数据Provider：

```powershell
python scripts\run_test_case_diagnosis.py `
  --provider-module <provider模块> `
  --app-name <应用名> `
  --test-scene-name <用例名>
```

Provider模块暴露`create_operation_context_provider()`和`create_trace_context_provider()`。接口和字段沿用现有契约，不新增同义字段。

代码入口：

```python
from perfsage.diagnosis_orchestrator import DiagnosisOrchestrator

result = DiagnosisOrchestrator(
    trace_provider,
    max_hypotheses=3,
    max_representatives=3,
).analyze_test_case(operation_context)
```

## 输出口径

- `data_quality`：trial与基线可比性提示；
- `analysis_trace`：按顺序保存“注意到—提出假设—准备探查—提取证据—形成判断—下一步”的可审查轨迹；
- `observations`：全量轻扫发现的现象；
- `hypotheses`：全部候选及可解释计分，标记`selected/deferred`；
- `issue_cases`：最多3个被深入的问题；
- `impact.exact=true`：只表示轻量问题特征已扫描完整用例，不表示每个命中帧都读取了深度Trace；
- `evidence.representative_frame_keys`：实际深挖的代表帧；
- `summary.trace_query_count`：实际Trace查询数量；
- `summary.model_calls`：v0.1固定为0。

## v0.1边界

- 只处理一个用例，不做跨应用或跨用例调度；
- 最多深入3个假设，每个最多3个代表帧；
- 已有逐帧结论只作为证据；
- 不自由调用模型；
- 不用代表帧深度路径直接声称全部影响帧具备同一路径；
- 输出JSON作为旁路结果，不改变已有报告生成行为。
