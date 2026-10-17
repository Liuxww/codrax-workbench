# 版本多组数据归并审查（2026-10-17）

范围：目标 A/B、基线 A/B 按用例和执行 ID 分批后的原生比较、操作匹配与全局归并。
本记录区分源码证据、实际 ABI 复现和待验收事项，不以真实 SYS 没有异常帧作为比较验收。

## 已复现的缺口

### 用例别名在跨执行操作聚合时丢失

R4 实际 `native_unit.reduce` 接收两个 unit，每个有一个操作，应用 `demo`、
操作 `Tap`、序号 1、执行 `exec1` 相同；用例分别由合法别名
`scope.test_case=checkout` 和 `scope.test_case=settings` 提供。
输入通过现有 `tests/test_native_parallel_4_population_history.py` 的 `_receipt`、
`_reduce` 装配。结果 `operation_execution_comparisons` 只有一行，
`business_identity` 缺少用例，`target_execution_count=2`。

原因：`native/unit_population.cpp` 的跨执行聚合先接受
`test_case_name/test_case/test_scene_name`，随后只把 `test_case_name` 放入聚合身份。
这是操作呈现和统计跨用例合并，未证明物理帧参考也跨用例匹配。
规范字段齐全的版本数据通常不触发，不能据此否定别名契约。

最小修正已交 population Agent：复用 `operation_identity` 规范化身份，
仅移除执行 ID 维度，不再维护另一份用例、应用、操作别名表。
实际多 unit ABI 回归位于 `tests/test_native_version_reducer_parity.py`；
修正后的构建验收由主 Agent 统一执行。

### 共享完整事实可把浅调查升级为深依赖调查

`investigate_requested_scopes` 校验的是 `request.profile`，但将共享的
`ScopeEvidence` 直接传入 `investigate_scopes`。后者原先用事实元数据中的
`profile=all` 开启 sleep 依赖调查，并消耗调查节点；最终重写
`analysis_depth=shallow` 只能改变标签，不能恢复预算语义。

主 Agent 已增加私有调查 profile 覆盖参数；根线程、关联渲染线程和联合事实查询
继承请求深度，事实的 `query_profile` 仍保留实际查询深度。
`tests/native_requested_profile_smoke.cpp` 使用实际原生事实查询生成的同一个
`shared_ptr<ScopeEvidence>`，分别作为 shallow 和 all 请求输入，检查真实依赖
调查、剩余节点与 continuation，避免仅测试输出标签。待统一构建验证。

## 已核对的边界

### 后续多 unit 门禁新增发现

24 Trace 的实际任务发现另一处 reducer 状态合并缺口：每个 unit 的目录输入保留了
其他 unit 的显式 source 操作；当前来源集合中找不到该 source 时生成
`source_unresolved` 占位。reducer 按操作身份、来源、角色、区间合并时只保留
首条元数据，后续真实 `observed` 操作虽然贡献了帧，却没有替换先到的占位。
因此出现 `status=source_unresolved` 同时 `frame_count=1`。

最小修复建议已交主 Agent：全局冻结清单中存在、但不属于当前 receipt 来源集合的
操作是外 unit 占位，不参加该 receipt 的全局操作归并；真正本 unit 来源不可用的
记录及完全未知来源诊断仍保留。不能通过一律 observed 优先隐藏矛盾。

此外，跨执行计数目前使用 `source_id + execution`。它可区分 A/B 测试组，
但同一测试组、用例、执行目录内有多份 Trace 时会把一个物理执行重复计数。
应使用可证明的测试组或用例目录与执行身份，无法证明时才保留来源级未知边界。
该反例已交综合验收 Agent，未在本记录中声称已经修复或通过测试。

- 操作匹配身份包括应用、用例、执行 ID 和操作身份；side 不进入该业务身份，
  但来源身份及取证请求保留目标、基线角色。帧匹配按该操作身份分组，
  未测量基线帧不能成为正常参考。
- `case_batches.batch_metrics` 在定位别名前先过滤显式用例与执行 ID。
  同一用例执行的四组来源在同批，未按帧序号强配。
- reducer 遍历全部 receipt。相同 unit 的完全重复 receipt 去重，冲突拒绝；
  同一 source 出现在不同 unit 时明确拒绝，不静默叠加。
- 帧比较按目标观测 ID 合并所有 unit；操作帧盘点按来源和物理帧身份去重。
  重复观测、帧或验证结果冲突时标不可比、未知或证据不足。
- 已支持的目标成员必须同时属于目标观测集合；基线支持另存，不能进入目标确认影响。
  多机制影响按观测身份汇总，不能把同一帧多算为多个受影响帧。
- 新增／改善判断要求对应侧有当前机制的完整反证或不适用证明。
  未检查、缺证据、查询缺口及部分失败保留未知，不由“没有支持记录”推成正常。
- 原有显式 metric 配对与物理帧对应分开：匹配不到绘帧不能清除合法 metric 配对，
  metric 已配对也不能宣称帧对应或因果已经成立。
- `merge_unit_frame_contracts` 合并全部 unit 的匹配记录和去重后的 marker profiles；
  全局帧盘点按来源贡献合并，未发现只保留首 batch 的实现。

这些结论是当前源码边界核对，不代替四组、多用例、多执行、预算耗尽和部分失败的
实际生产 ABI 验收。对应综合测试由 window Agent 在
`tests/test_native_version_acceptance.py` 维护，主 Agent 统一构建和集中测试。
