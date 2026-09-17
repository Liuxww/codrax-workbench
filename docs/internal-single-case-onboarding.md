# 内部适配执行说明：新引擎按用例分批接入

入口默认处理内部配置范围内全部目标应用和用例，不要求指定应用或用例。先读取轻量操作目录，再逐用例加载帧数据；基线独有的用例不作为目标分析任务。应用/用例参数仅用于调试过滤，不能在适配代码中写死。某用例缺少基线时，对比模式明确记录该用例失败，不静默删除或把基线当零；其他用例继续。

本文件是本轮唯一任务入口。每次只完成一个阶段，提交验收结果，经用户确认后继续。旧生产工程继续运行，不替换现有报告入口，不执行其他文档的全量升级任务。

## 职责与禁止项

内部只提供真实数据库数据及真实Trace取证接口。PerfSage负责分析、匹配、范围与收益统计、缓存及报告。沿用已实现的两个Provider，已经完成的工作只核验，不重写。

不得修改PerfSage契约、测试、算法阈值、fixture或生成HTML以通过验收。不得使用examples、DemoProvider、随机数据、硬编码树、虚构根因或将未知来源填成空列表。真实查询确实无结果可以返回空表，但必须记录真实查询和数量。脚本能校验结构与范围，不能独立证明数据来自生产；真实性由真实调用位置、查询记录和用户核对共同验收。

不重做`perfsage_context`，不把函数树或唤醒树塞入该字段。模型、源码、索引与缓存配置仍归PerfSage，不复制到内部工程。敏感日志、Trace及数据库数据留在内网，不向外发送。

## N0：仅定位真实数据来源

与用户阅读`docs/internal-provider-field-dictionary.md`并确认真实来源表。提交每项真实模块路径、函数名、参数、返回类型及单位：

1. 目标/基线操作目录；应用、用例、trial和操作标识。
2. 指定用例全量帧、丢帧、点击/滑动/生命周期事件、Trace元数据。
3. 主线程及RenderThread函数树、唤醒关系树、调度片段。
4. 已有丢帧事实的读取位置、未丢帧匹配帧的临时提取位置。

不确定字段来源、语义或单位必须问用户。此阶段不写新生产代码。完成标志：用户确认每项来源，不能只有函数名称猜测。

## N1：适配操作数据Provider

适配模块必须可导入并暴露零参数工厂：

```python
def create_operation_context_provider(): ...
```

返回对象的方法名及参数固定为：

```python
load_operation_catalog()
load_test_case_batch(*, app_name, test_scene_name, target_trial_ids, baseline_trial_ids)
```

目录返回`{"target": DataFrame, "baseline": DataFrame}`。单用例批次按target/baseline返回`frames`、`jank_frames`、`events`、`trace_metadata`；每表可为DataFrame或记录列表，operations由目录选取。不能先读取全版本所有帧再伪装分批。

字段与单位沿用`contracts/operation-context.schema.json`及`docs/internal-operation-pattern-mining-adaptation.md`的数据定义，后者的O5生产接入不是本轮任务。两侧不同trial不拼接时间线；匹配限制在同用例、同trial、同语义操作。保持实际帧身份，不能重新编号。

验收：人工选一个真实用例，对账两侧各trial/操作的全量帧数及丢帧数；确认丢帧身份可在全量帧中找到。提供查询代码位置和对账结果。单元测试通过不能代替此对账。

## N2：适配Trace Provider

同一模块暴露：

```python
def create_trace_context_provider(): ...
# 返回对象：
capabilities()
query_batch(queries)
```

请求及返回格式严格沿用以下机器契约，不创造另一套接口：

- `contracts/progressive-trace-query.schema.json`
- `contracts/progressive-trace-result.schema.json`
- `contracts/frame-call-tree.schema.json`
- `contracts/frame-wakeup-tree.schema.json`

语义及示例见`docs/internal-progressive-cross-frame-adaptation.md`的Provider章节和`examples/trace_provider_contract_example.py`。示例仅解释格式，禁止复制数据用于真实验收。返回真实完整树及调度片段；加工、过滤、派生统计由PerfSage完成。查询范围与返回时间、线程必须一致。不支持临时提取IO文件，不得伪造能力支持。

至少核对一帧已有丢帧事实、一个需要临时取证的未丢帧基线匹配帧。函数名、嵌套、起止时间、线程身份与内部工具结果相符；错误必须返回错误而不是empty。

## N3：运行外部固定回归与真实单用例

在PerfSage根目录运行（需已安装项目依赖）：

```text
python -m pytest tests/test_live_case_input.py tests/test_unified_case_analysis.py tests/test_analysis_fact_access.py tests/test_interaction_alignment.py -q
```

然后使用内部真实模块运行，替换尖括号占位符：

```text
python scripts/run_live_case_analysis.py --engineering-root "<内部工程目录>" --module "<实际适配模块>" --dataset-id "<本次目标与基线数据的稳定唯一标识>"
```

Linux和Windows使用同一命令，路径按实际环境填写。输出默认在PerfSage的`outputs/live_case_analysis/<指纹>/report.html`，缓存默认`data/live_case_analysis.sqlite3`；完整路径以控制台输出为准，可用脚本的`--output`、`--state`指定。单组模式增加`--mode optimization`，不会要求基线。

此入口无模拟回退，不调用LLM/Codrax，不生成未经确认根因的修改建议。它先跑真实粗扫、匹配、取证和逐帧事实复核，输出独立预览；不能将phenomenon当作根因已确认。第一轮单用例串行限制用于排障，不代表最终并发上限。

成功条件全部满足：

1. 退出码0，completed_cases等于目录中选定的目标应用/用例组合数量且failed_cases=0。调试单用例时可加可选参数`--app-name`和`--test-scene-name`，这不是正式入口限制。
   同目录`acceptance.json`必须为PASS：脚本先核对目录任务是否全部出现，再逐用例核对输入丢帧身份、frames/feedback结果、台账身份与状态、阶段文件及报告是否存在。帧failed或pending即验收失败，已有报告仍保留。phenomenon是已完成观察但尚未确认根因，不算执行失败。该检查不证明数据来源真实，也不证明根因准确。
2. `index.json`列出scan、analysis、frames、feedback阶段；报告可本地打开。
3. 丢帧总数与数据库对账一致，所有目标丢帧都有台账；无遗漏、无跨trial混算。
4. 用户抽查匹配和至少一组取证数据与实际Trace一致；无法取得时明确说明，不补假数据。
5. 相同输入原命令重跑，观察缓存命中并核对真实提取函数调用数；允许重读数据库核对身份，但相同已成功事实不能反复深取证。
   当前自动验收不独立证明缓存命中及真实接口调用数量，必须结合缓存日志和真实提取接口记录人工核对，不得仅凭acceptance.json声明恢复验收完成。
6. 在适配接口边界注入一次明确异常（不修改数据库、不伪造正常返回），日志能定位问题；修复后原命令续跑。提交失败和恢复记录。

运行时缺字段或类型错误应修正真实映射；空表不能用来消除异常。未经用户确认不替换数据集、不降低阈值、不删测试。

## N4：经用户确认后才接Codrax与后校验

不是N0～N3的前置条件。调用与后校验是两个独立接口，先向用户确认真实函数签名，再映射到`docs/internal-unified-analysis-core-v1.md`中的CodraxFrameHandler。不要猜造内部API。

未知规则：cause_2包含“未知”；参考结论优先cause_3，空时cause_2。确定性分析仍无法解释才调用；明确证据矛盾也允许，但缺证据不等于矛盾。之后可启用现有建议生成器工厂，参数见该文档。本轮CLI暂不开放Codrax接线参数，不要私改CLI绕过阶段验收。

## 每阶段交付

提交：改动文件、真实函数位置、字段来源、命令及退出码、数据库数量对账、日志位置、报告路径、未通过项、需要用户确认的问题。不得只回复“适配完成”。旧生产流程不动，新引擎真实验收通过后再另行决定上线。
