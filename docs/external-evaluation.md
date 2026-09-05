# PerfSage外部公开评测

`evaluation/golden_v1.json`包含20个不含内部数据的公开合成案例。其中`PUB-EVAL-015`至`017`覆盖`sleep_blocking`，`PUB-EVAL-018`至`020`覆盖`shader_compilation`。每类均包含证据充分、需要机制分流或证据不足安全降级的场景，并提供仅供评测器读取的`must_include/must_not_include`。

确定性回归由`tests/test_public_sleep_shader_evaluation.py`约束，模型关闭时也必须根据事实选择不同动作。调用DeepSeek Flash进行外部模型评测：

```powershell
python scripts\run_public_evaluation.py --config config\perfsage.local.json --output outputs\public_evaluation_v1.json
```

只运行新增重点案例时，可重复传`--case`：

```powershell
python scripts\run_public_evaluation.py --config config\perfsage.local.json `
  --case PUB-EVAL-015 --case PUB-EVAL-016 --case PUB-EVAL-017 `
  --case PUB-EVAL-018 --case PUB-EVAL-019 --case PUB-EVAL-020 `
  --output outputs\sleep_shader_evaluation.json
```

公网模型只能接收该公开合成输入，不得把内部Trace、代码、路径、URL、应用或场景名称替换进这些用例。
