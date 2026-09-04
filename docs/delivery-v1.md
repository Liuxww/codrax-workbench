# PerfSage v1 交付与内网接入

本仓已完成外部首版实现。内网适配不是一次性合并任务：必须从`internal-tasks/README.md`指定的第一个任务开始，单任务验收后再交给内部Agent下一个文件。

实际交付给内部Agent时只需让它完整读取仓库根目录的`INTERNAL_AGENT_START_HERE.md`；该提示词会引导它按顺序读取微任务和执行阶段验收。

## 交付物

- `contracts/`：2.0最终上下文、Trace查询、知识卡、建议组合、分析Manifest的机器可校验契约。
- `src/perfsage/`：确定性建议、知识卡选择、冲突检查、一次可选模型精炼、Trace按需查询、源码索引/有界检索、缓存、审计、评测和知识审核。
- `templates/`、`static/`：唯一离线报告模板与建议展示数据接入。
- `docs/internal-tasks/`：21份面向内部弱Agent的串行微任务提示词。
- `docs/internal-stage-acceptance.md`：0至7阶段固定黑盒用例与强制门禁。
- `examples/perfsage_context_internal.json`：不含涉密内容的2.0输入样例。

## 本地验收

```powershell
$env:PYTHONPATH='src'
python -m unittest discover -s tests -q
python -c "import json; from perfsage.contract_validation import validate_perfsage_context; validate_perfsage_context(json.load(open('examples/perfsage_context_internal.json', encoding='utf-8'))); print('v2 runtime validation: OK')"
```

## 生产边界

默认先关闭模型精炼，以确定性知识卡覆盖每个有正式根因的帧。模型只可在内网允许端点做一次可选精炼；外部验证只能使用合成或审批脱敏数据，不能给代码根目录。无正式根因时只生成不聚合、不计收益的`reference_only`参考建议。

源码检索只报告允许根目录内命中的`source_id`、相对路径、符号、行号；无权限或未命中时降级为机制建议，绝不推测代码位置。
