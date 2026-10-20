# 冻结报告摘要的来源与确认影响／预期收益边界

## 后续集中复核：历史完整报告与当前默认投影

完整旧源码在原摘要核验后导出了已保存解释及帧视图，固定数据为
`tests/fixtures/report_saved_explanations_4539b29.json`，21,440 字节，无执行规则。
旧完整报告通过既有 `frame_projector` 窄接口重放保存视图；现有收益专项仍逐个核对
11 个原 golden。生产代码未增加按旧 fixture 识别的分支，也未删除新报告字段。

后续展示字段的实际 Git 来源已复核：`1af7200` 引入结论模式、比较测量、差异审计与
主函数标记及匹配理由展示；`f2776b8` 引入帧展示名称；`38be68b` 引入根因范围／线程身份，
`e8db627` 后续修正。这些改动早于本轮，不能为了旧摘要回滚。非因果 duration 测量从
差异根因移至比较测量，保持 `causal_claim=False`。精确路径／值证据为
`outputs/r9-saved-projection-diff.json`。

默认 saved-only 投影另逐项验证每条原原因的名称、顺序、证据和影响等既有字段，
并验证新审计字段及非因果测量隔离，不以固定投影替代当前默认路径验证。
固定 R9 DLL 的同域集中回归为 29 passed / 9.15 秒，日志
`outputs/r9-probe-report-fix-tests.log`。这仍不代表全体原生迁移通过。

## 最初只读复核记录与限制

2026-10-17 最初只读复核阶段：未运行测试、适配器或分析，未构建，未修改任何冻结文件。
本文说明现有四项摘要失败的历史来源；不把它们称为无效测试，也不据此宣布原生迁移通过。
原始摘要仍是验收门，必须在最终集中验证中证明除了已明确批准的业务字段外没有差异。

冻结文件是 `tests/fixtures/report_adapter_refactor_golden.json`，实际构造器位于
`tests/test_report_adapter_contracts.py::input_cases`。不是仓库顶层的同名 JSON。
文件首次加入提交 `4539b291f6f0d2344a8589b9d86b1337cb37cbf9`（2026-10-05 16:00:41 +0800）；
其父提交是 `e8e7202`。该提交同时包含报告结构重构和独立的收益语义修正。

## 可直接从 Git 读取的证据

父提交 `legacy_report_adapter.py::adapt` 的 confirmed 分组投影使用：

```python
expected_benefit_samples = affected if status == 'confirmed' else None
expected_benefit_frames = affected if status == 'confirmed' else None
```

`4539b29` 中拆出的 `_project_group_cases` 改为无条件 `None`，并添加注释：

> Mechanism support proves affected membership, not intervention yield.

这是将“已确认影响范围”与“修复后预计收益”分开。受影响帧／样本数量、confirmed 状态及
`exact` 标记没有因此被置零；只有缺乏干预证明的预测收益保持未知。不能为了摘要相等恢复旧的收益推断。
该业务变化与纯结构重构不是同一承诺，须分开记录。

同一提交已经包含两项独立行为测试：

- `tests/test_agentic_trust_boundaries.py::test_supported_membership_does_not_imply_repair_benefit`：
  检查收益为 `None`，而实际影响仍大于零。
- `test_report_business_change_is_limited_to_unknown_predicted_benefit`：仅在测试内存中，
  对 `exact is True` 的影响对象恢复旧收益赋值，再对全部 11 个样例逐一比较原冻结摘要。
  它不重写冻结文件，也不忽略其他字段。

`docs/perfsage-agentic-analysis-tasks.md` 的首批／续批记录明确说明 formal 收益语义变化是有意业务修正；
其“新增专项对账将旧收益赋值仅在测试内存中恢复，全部报告样例与原冻结摘要一致”记录与上述测试实现对应。
`docs/code-maintainability-review.md` 的“2026-10-05 Agentic 任务首批”也记录该失败及未重生成基线。
这些是既有历史证据，不是本次新执行的验证结果。

## 为什么恰好是四个样例

`input_cases` 先建立 provisional，再由其构造 formal，设置
`formal_groups=[groups[0]]`；该组 `affected_metric_count=20`。其余三个失败样例都从 formal 深拷贝。

| 样例 | 构造关系 | 被确认分组的类别 | 父实现字段值 | 4539b29 字段值 |
| --- | --- | --- | --- | --- |
| formal | 首个 confirmed 分组 | jank | `expected_benefit_frames=20` | `None` |
| comparison | `deepcopy(formal)` 后增加基线 | jank | `expected_benefit_frames=20` | `None` |
| startup | `deepcopy(formal)`，观测和指标改 startup | startup | `expected_benefit_samples=20` | `None` |
| mixed | `deepcopy(formal)`，组成员同时包含 jank/startup | mixed | `expected_benefit_frames=20` | `None` |

同一 issue 对象还出现在多个报告视图中，因此一个逻辑收益字段可能对应多个 JSON 路径，不能只比较
`issue_cases` 一处就声称全报告一致。其余七个样例没有该 confirmed 分组，原收益本来就是 `None`，
与已有 `outputs/pinned-report-full-source-audit.json` 的 7/11 匹配模式一致。

formal 的 `source_evidence={path:'demo.py',line:42}` 只被格式化为说明文本，没有调用
`Path.resolve`。这些样例的 findings 也不含用于 `_trace_url` 的 `evidence_refs`，因此该字段不会因
工作目录不同变成不同的本地 URI。构造器不读取当前时间；digest 使用 `sort_keys=True`。
单类别集合只取唯一元素，mixed 明确走常量类别，不依赖集合迭代决定类别。
所以时间、当前目录和 `PYTHONHASHSEED` 不能解释这组特定的 confirmed 收益差异。
这不排除其他样例存在独立的环境敏感性；这里只对已经定位的四项作边界说明。

## 最终集中验证要求

1. 保持原冻结 JSON 字节不变，保留现有直接摘要检查及其实际结果。
2. 运行上述“仅内存恢复旧收益”的完整摘要对账，逐样例验证原哈希来源；不得过滤任意其他字段。
3. 在当前业务语义下单独检查预测收益仍为未知、实际影响数量仍保留，并验证输入未被修改。
4. 当前原生报告若还有额外机制、统计、取证范围或其他字段差异，分别调查，不能借本收益修正全部豁免。
5. 只有最终候选构建及完整报告对照完成后，才能决定旧 Python oracle 的退役范围。

只读定位命令：

```text
git log -- tests/fixtures/report_adapter_refactor_golden.json
git show 4539b29^:src/perfsage/vnext/legacy_report_adapter.py
git show 4539b29 -- src/perfsage/vnext/legacy_report_adapter.py
git show 4539b29:tests/test_agentic_trust_boundaries.py
```
