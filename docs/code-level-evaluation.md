# 代码级优化建议初版验收

公开合成样例模拟一条主线程丢帧：Trace点位落在`FrameCoordinator.prepareFrame`，实际同步文件读取位于其一层调用`StateStore.loadState`。源码只用于测试检索、证据绑定和输出结构，不代表真实AOSP实现。

```powershell
python run.py index-code `
  --code-root evaluation/public_code_fixture `
  --index evaluation/public_code_index.sqlite

python run.py analyze-frames evaluation/public_code_eval.json `
  --mock `
  --code-root evaluation/public_code_fixture `
  --code-index evaluation/public_code_index.sqlite `
  --output evaluation/public_code_mock_result.json `
  --pretty

python scripts/evaluate_code_advice.py evaluation/public_code_mock_result.json
```

使用公网模型评测时删除`--mock`并传入本地配置文件。只允许公开或合成数据使用`external_validation`、`synthetic_public_evaluation`和`public_code_evaluation`三个标记；内部源码严禁这样运行。

初版通过条件：至少一帧输出`code_changes`；每个改动绑定真实`source_id`，且程序回填相对路径和行号；目标符号来自引用源码；修改说明和实现草图不属于泛化短语；包含前置条件和置信度。模型不可用时允许`generation_source=deterministic_code_pattern`，但仍必须满足同一代码级验收标准。

该验收只证明“能够从Trace点位找到有限源码并生成工程师可审查的代码修改初稿”，不证明建议已经编译、真机验证或具备量产条件。
