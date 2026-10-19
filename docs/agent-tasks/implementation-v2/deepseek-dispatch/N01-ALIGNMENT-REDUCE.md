# N01-ALIGNMENT-REDUCE：修复操作对齐诊断在全局结果中丢失

这是当前候选真实验收暴露的业务接线缺陷。由 DeepSeek 完成局部设计、实现和独占测试，
领航/铸核核准并合入公共接线。只服务丢帧和应用启动，不开发新的时钟算法或根因规则。
先读AGENTS、本目录README、架构合同、原ledger及独立版本分类交接。

## 已核实际生产/消费与固定输入

- 当前固定正式源 `outputs/sprint-20261018-a01/final-integration/delivery-attempt3.json` SHA
  `6612914c8053d7f1e94e4a14a3ffd3a162148e6bdbb29578171ee30787cf6315`；不要改其55目标。
- 生产者 `native/unit_operations.cpp` SHA
  `8e6f07c70ff5b689f0a146e83302fdd3273a1fb6c6b9d6ae2d0ece73f2479870`，
  约502–522：`operation-frame-observations/1.alignment[]` 已保存 `clock_status`、
  `clock_origin`、`offset_ns`、`uncertainty_ns`、目录计数和 `reasons`。
- 归并者 `native/unit_population.cpp` SHA
  `e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`：
  `operation_analysis::reduce_receipts` 约3952只存三计数、4271只累加这三项，
  5285重建全局alignment时其余已保存字段消失。
- 日志消费者 `src/perfsage/vnext/native_execution.py` 约104–116输出已有字段，
  不在Python重建/推断缺失的时钟数据。已有全局保存/报告接口复用。
- 真实失败 `outputs/sprint-20261018-a16/final-candidate-acceptance/verification-rev2/r/final-delivery.json`
  SHA `b50fc0eb27a4d56d18ff1060c27f549b8b598407aa94d35fb4b841ebb65e23b1`，
  `version-failures/work/failed_cycle/` 的unit收据与全局结果作逐字段反例。
  独立分类 `docs/agent-tasks/sprint-20261018/A16-CANDIDATE3-VERSION-TRIAGE-handoff.md`
  若尚在封版，只读已保存结果，不从聊天重建证据，交付列实际读取SHA。

## 写边界与必须行为

独占 `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/` 和
`docs/agent-tasks/sprint-20261018/A01-N01-ALIGNMENT-REDUCE-handoff.md`。
正式unit_population/operations、公共头、RS2、台账、冻结预期与原验收均只读；
只交该归并职责的后像/精确patch/前后SHA，A01唯一正式写者。当前候选3保持冻结。

1. C++将真实已保存的source对齐诊断接到全局结果，保原source身份、side、全局source_index，
   原observed/matched/unmatched、raw_available及帧/操作/影响统计保持。不是重算操作匹配。
2. 同源重复收据仍按原unit幂等去重，乱序不改变规范输出。时钟字段按源身份合并，
   不同source/目标基线不能串用；冲突、旧收据缺字段、部分检查不能任选一条或填正常/0。
   模块作者明确目录计数、reason计数和clock字段的粒度与合成规则，新增公共字段先交A00核准。
3. `wall_clock_anchor_missing` 保持缺锚；trace-domain已成功匹配仍可成功，不能为了诊断字段
   改变匹配结果或补一个北京时间锚点。int64纳秒/负offset/零uncertainty与null必须无损。
4. 复用既有保存/恢复、来源归属和预算/取消。额外摘要有界，不能复制Trace、追加查询、
   提高预算/缓存版本或在Python恢复分析。缺失和冲突有明确诊断，不改变原首根因和计数。
5. 交实际unit→reduce→保存读回/报告精确接线，保旧schema合同；不是只写未调用helper。
   如需schema附加或合并状态变化，在独占handoff列精确签名/生产方/消费者后交领航核准。

## 集中检查与密封

先完成局部设计和全部实现再统一测试。允许独占冻结副本的最小O3/Werror真实TU，禁止产品整库、
默认/旧DLL、服务变更。实际验证单/多源、同源多unit、重复收据、乱序、缺字段、冲突、
缺锚/已对齐/不可比、负与int64边界/零/null、reason/目录计数粒度、预算与取消。
保原帧/操作/匹配/丢帧统计；全局clock字段与真实单位字段的关系必须能逐来源审计。
正式CABI/完整保存恢复未运行则标prepared_not_run，不能用Python或手工最终JSON代替原生归并。
按README交files字典、实际命令/失败/成本、patch与前后SHA、handoff、delivery和stopped双SHA。
这项修复只关闭具体全局诊断丢失，不把其他版本/恢复/Fence用例自动标通过。
