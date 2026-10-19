# O05-NORMAL-HISTORY-R3：原作者收敛R2独审真实缺陷

只返修既有O05，不新增研究/外围功能；同一原DeepSeek作者写同一模块。先读AGENTS、原O05/R2任务书与本轮裁决。

固定R2作者 `outputs/external-cooperation/O05-NORMAL-HISTORY-R2/delivery.json` SHA `47fefb76a1e593c472e0587c0e84c151caba04e99037ec97a6b2d66ceef3df0c`；新独审 `outputs/external-cooperation/G02-O05-NORMAL-HISTORY-R2-REVIEW/delivery.json` SHA `12f6d4345fd04647f233eadee0b193eb7b5081d5c400caf172d252467ea9bba6`，handoff SHA `eb7b4970dcf6a7baf99d24a91deeecd4b7137d55e44b39f723cc3d812f7d69d5`。Root核305项/停写，原generic256上限未放宽；收据 `outputs/sprint-20261018-a00/auto-intake/o05-r2-independent-review-fixed-intake.json` SHA `07c4903b52c76372b640c6ed67015569ba3b526b1f04647bacb1562dd1c4e05f`。

独占 `outputs/external-cooperation/O05-NORMAL-HISTORY-R3/` 与 `docs/agent-tasks/sprint-20261018/A06-O05-NORMAL-HISTORY-R3-handoff.md`。原R1/R2/独审/生产/候选3/RS2/冻结预期只读；公共patch精确SHA，A01组合合入，不覆盖N01/WAIT挂点。

## A00最小合同核准（待实施，不代表已接通）

- 可选 `analysis.opportunity_validation` 叶复用现有validator返回的 `opportunity-validation/1`，unit及global各自绑定可信自身身份。只保存/读回，不改O04候选的原 `coverage/missing/capacity_limited/status`，不在Python重判。
- 未记录/旧结果缺叶为not_recorded；预算不足不能分配完整报表再披露，缺测保持未知。返回/暂存/转移/保存副本均先按已有host端口准入，无新额度；放不下时用已预付有界降级形状或省略该可选叶，不造正常/完整。若与旧私有probe某个零额度形状assert冲突，保首失败并给精确冲突，新增合同反例交root确认；不能改冻结基线。
- 仅复用已存在的逐观测purpose/metric/count/is_anomalous/match_status及物理引用和可信比较事实。control不是正常性证明，baseline可能也是jank。缺正常人口、模式检查或比较维度证明则needs_evidence；本次不新建正常人口/版本/冷热生产系统。
- 跨观测正常反证需必要比较维度已证complete；本轮不准partial例外。存在字符串不等于equal，product/platform/采集签名不等于软件版本。缺可信join不广播M03全局状态。O04直接模式证据和原第一根因不被O05覆盖。
- 沿当前未正式集成的schema/validator合同修缺陷；不改公共ABI、全局cache版本或历史JSON。最终原生源身份随A01新候选刷新，旧结果只读缺叶兼容，不静默重判历史。

## 六项返修

1. **R01异常原子性**：第460次new失败后文档无法json序列化/bad variant access。提交前完成可抛分配和节点，最后提交不分配且不抛；不先插空key再赋可抛variant，不用整树无界副本。保438次取消/预算拒绝/已有注解与新注解的原子性通过结果。
2. **R02正常性和完成证明**：先证明正常人口和逐必要条件检查，再使用现有命中作确定反证；未知count/非正常baseline/未全扫描不晋升。无可信来源保持needs_evidence，记录具名缺口。
3. **R03多归属**：>4归属截断在occurrence.seen决策之前约束；物理实例基数按真实WorkKey去重，不按work_instance别名字符串计数。保原乱序多归属修复，区分防御性别名反例与正式生产可达性。
4. **R04比较前置**：按上方最小合同，缺维度/partial不能确定跨观测反证；不用presence标equal或采集签名代build版本。缺生产事实只降级，不扩开发范围。
5. **R05实际内存**：原16KiB样例13880B已过，但零/近满仍分配完整报表，reserved=-1024。所有内存先准入；derived/strings分别饱和核算，包括提交/输出副本。重复预算测试和真实allocation/fault注入，不能靠unreserved披露放行。
6. **R06独立审计叶**：撤回对原candidate.coverage/missing的修改，保已有capacity=true。新可选叶存原validator审计与未知/未检查/受限原因，结果转移避免重复副本；unit/global是真实各自审计，不广播。按新精确消费者patch提交保存恢复接线；Python只读不补判。

R07签名已独审通过，复用不重写。先在handoff落实字段/单位/异常/预算与真实函数设计再写代码。原27项+memory通过保留；新增14项中的1项待核准字段诊断按上述合同分开，其余真实反例逐项回放。独占最小O3/Werror实际执行；整CABI/save/report/恢复未执行仍prepared_not_run。完整files/前后SHA/真实命令/局部成本与失败历史，delivery/handoff/stopped后停写，原独审者复验，不自派下一项。
