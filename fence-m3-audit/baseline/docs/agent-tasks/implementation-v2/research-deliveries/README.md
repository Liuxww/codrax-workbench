# 研究产物目录（RP01–RP32）

本目录存放 32 个研究专题的交付物，由 R00 冻结的包决定写什么、读到什么。
定位：[R00 研究池](../research-pool/README.md)。规格：[research-proposal-bundle/1](../research-parallel-checklist.md)。

## 文件命名

- 每个专题两个文件，缺一不算交付：
  `RPnn.md`（论证、来源、机制/动作条件、反例、缺口）与 `RPnn.json`（`research-proposal-bundle/1`）。
- 不要新建 `RPnn-v2`、`RPnn-draft`、`RPnn-summary` 之类旁支；修订直接更新同一对文件并在
  `bundle.revision` 里递增。专题需要拆子题时，用稳定 `gap_id`（K01 缺口 id）或新 `gap` 字段，
  不要复制出第二个专题文件。
- 该专题没有可交付的新结论时，也要交文件并写明：已复用哪些既有结论（`existing`）、
  哪些子题是 `needs_context`/`no_observable_rule`/`rejected_claims`，以及缺什么输入。

## 写边界

- 只写本目录下自己的 `RPnn.md|json`。
- 不写产品源码、共享知识（`src/perfsage/knowledge/**`）、台账、其他 Agent 文件、冻结基线。
- 不使用真实 Trace、私有源码、配置或密钥；公开源码可读，私有数据一律不读。
- 引用必须给 repository+commit(40位)+path+line_range+exact_excerpt（或项目文件路径）；
  tag/branch/mirror-head 不是版本证据。

## 最低内容（与 `research-proposal-bundle/1` 对齐）

1. 本专题的 `question` 与 `objectives`（哪几类目标）。
2. 固定来源与项目内既有结论（引用 K01 `k01_refs`，说明本次增量）。
3. 每条 `proposal_key`：机制/事实/匹配或动作类型、fixed_source_evidence、
   current_implementation_refs、required_facts、causal_conditions、counterexamples、
   version_scope、before_after_behavior、implementation_target、budget_cost、test_cases、
   missing、duplicate_of。
4. 每个子题（`gap_id`）的处置：`needs_context` / `no_observable_rule` / `rejected_claims` /
   `implemented`（后者必须已有真实代码位置与正反例，否则仍是研究建议）。
5. 未观测边与需要设备/授权才能取得的事实单列，不写进结论。

## 交付后

交对应独立审查组（RG）评审；通过后由 R00 索引里的 `owner` 接实现，
知库在 K02 按 `gap_id` 追加/关闭缺口。研究通过不等于实现、验收或收益。
