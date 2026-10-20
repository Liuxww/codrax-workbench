# N01-ALIGNMENT-REDUCE-R2：只恢复诊断字段，复用既有身份与去重

这是候选3已确认缺陷的原作者返修，优先交原 DeepSeek 会话，不另开第二个同模块开发者。先读 AGENTS、原任务书和原台账。

固定作者 `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/delivery.json` SHA `8cf14ac09fbda3292cdd93dde86dd5f36d11ce95a12fae125b0daeb60f466db5`；独审 `outputs/external-cooperation/G02-N01-ALIGNMENT-REDUCE-REVIEW/delivery.json` SHA `fb562062cf8f269dbfe5cc7d942c20ce4b4164965f6e22d349f0225a8cc8dc06`，handoff SHA `2e25a13d7f91a0ce2e0200b00f556545df9a8891c2e7864bb8d55d7632f70b4d`。root核116项与停写。独立正确完整TU O3/Werror通过，但原生断言10pass/9fail，不能合入原后像。

只写 `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/rev2/` 和 `docs/agent-tasks/sprint-20261018/A01-N01-ALIGNMENT-REDUCE-R2-handoff.md`。正式 `unit_population.cpp` 唯一A01写；当前前像 `e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`。原 sealed、生产者 unit_operations、旧验证和冻结基线只读。后像不得覆盖其他待合补丁。

## A00核准的最小实施边界

不准入新 `alignment_merge` 公共字段或额外8项 unit_identities 状态表。合法来源已由 reducer 整份收据去重和 source-owner 约束；复用它们，不另造会吞掉同行的按unit去重。只恢复已保存的 `catalog_records/bound_records/eligible_records/clock_status/clock_origin/offset_ns/uncertainty_ns/reasons`，schema/ABI/缓存版本不变。内部局部设计由作者落实，不能在 Python 重建时钟。

1. **同行与顺序**：同一unit两条同source的诊断行不能被unit级提前return吞掉。独审 offset -20/-40 倒序会变结果且clock仍complete，旧observed2变1；缺字段倒序也翻转。保旧三计数语义；冲突保留未知/明确缺口，不能任选首行、末行或把缺失当0。用真实 collection/projection 循环验证，不只单helper。
2. **来源身份**：保旧已验证source/side/source_index，不能让row.side target覆盖identity_side baseline。未绑定source不进入合法完整行；沿已有验证与错误约定，禁止扩大来源接纳范围。
3. **类型与预算**：目录计数非负、时钟标量与来源证据按真实生产者类型；非法容器/过长clock_origin/缺字段保持未知或明确拒绝，不能标完整。复用既有预算/人口/来源容器，避免第二套无界set/reasons/Value副本。输出截8项不是驻留上限；在实际分配前保证预算，缺证不晋升。
4. **证据前像**：作者原 frozen_copy.before 路径实际为后像f1d40，不能作旧版编译/性能对照。新目录固定真实e6ca前像和新后像；保旧错误记录，重新核精确patch往返，不改历史文件。

先在独占handoff记函数、字段/单位、异常、冲突政策与局部设计，再实现。独占O3/Werror真实原生复验9失败、10通过、真实3unit/5source及旧7字段，明确完整reduce/CABI/保存恢复未运行的边界。A01集中合入后原 failed_cycle 用例和实际保存/日志消费者必须通过，不通过修改冻结预期消除失败。输出完整SHA清单、delta、命令与成本，delivery/handoff/stopped后停写，由原独审者复验。
