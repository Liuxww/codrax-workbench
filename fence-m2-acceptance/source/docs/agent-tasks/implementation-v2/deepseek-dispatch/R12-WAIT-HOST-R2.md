# R12-WAIT-HOST-R2：原作者收紧预算、身份和公开调用生命周期

既有WAIT宿主任务定点返修，不新增机制或预算系统。交原DeepSeek作者，先读AGENTS、原任务书与当前契约。

作者 `outputs/external-cooperation/R12-WAIT-HOST/delivery.json` SHA `d83f65289d94feeab7ac67a72aa54af8f916b72bb92adc679ad8e72c69f2989f`；独审 `outputs/external-cooperation/G02-R12-WAIT-HOST-REVIEW/delivery.json` SHA `8adbd8f9dd5c300b094b9353f306d628d0948cf93354ec0b9782290506249924`，handoff SHA `d6d08bec05ca0983e3e098fefcd0ff4db7e71fc6182fe45991ce661117bc1c09`。root核32项/停写。独审3accepted/3revise/3needs_evidence，不能进正式集成。

只写 `outputs/external-cooperation/R12-WAIT-HOST/rev2/` 和 `docs/agent-tasks/sprint-20261018/A10-R12-WAIT-HOST-R2-handoff.md`；原封版/独审/产品/候选3/冻结基线与其他owner只读。公共接缝交精确patch及当前前像，A01组合合入，不整文件覆盖O05/N01等补丁。

1. **未命中路径也要有界预付**：没有可匹配record时 seen 随finding增长，独审100/1000/10000 findings峰值9832/96232/960232B；10万为11040248B，超过8MiB，attached=0且最终debit0不代表未耗内存。包含长observation、集合/字符串、context/reference/构树/序列化临时的同时存活量；先准入再分配，有界保留，超限明确capacity_limited/未知，不能靠最终释放掩盖峰值。满额ledger构造仍2048B、满额投影64B再拒绝也要按独审实际路径解决。既有8MiB/256KiB和U02优先级不变，不抬额度/删原证据。
2. **owner绑定**：ledger unit:A却给unit:WRONG附加引用，实际反例已证。typed owner必须与可信unit/global调用身份一致；错owner、跨unit/global、错误代次不附加、不改旧内容，不从保存JSON取授权，不只校验token自身。复用既有输入/身份，不创建可伪造新授权。
3. **公开执行与保持期**：按 review.md 的实际 execute_unit 包装层/default拒绝/返回Value与ledger生存期修接线。让真实公开调用能拿到合法授权，同时 grant 保持至新增树及对应序列化/引用副本释放；修正“ledger在局部包装层提前析构”的声明/实现差异。只给私有函数通路不算公开接入；公共签名必须先在handoff写精确设计交A00/A01对齐。

保零prior拒绝、partial不作因果、预取消、晚冲突rollback、原ref不变、外token/重复release已通过行为；原首因/顺序/计数/范围保持。独占最小O3/Werror实际回放独审探针及上述反例，用真实分配计量，输入在计量外预建与模块内分配分清。整controller execute→save→reduce→resume未跑仍needs_evidence；最终由A01新隔离候选集中验收。不用旧DLL/Python求解或默认拒绝冒充功能完成。完整files、前后SHA、命令、成本、delivery/handoff/stopped，停写后原独审者复验。
