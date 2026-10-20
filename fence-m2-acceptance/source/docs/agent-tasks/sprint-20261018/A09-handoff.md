# A09 进化交接

## E01：连接分析缺口、研究候选与交付记录

### 开工实施设计

2026-10-18，只执行 E01。认领 `src/perfsage/evolution/gaps.py`、演进 CLI 的
gap 命令分支、`tests/test_evolution_gaps.py` 及本文；不修改 ledger、公共契约/UML、
知识矩阵/研究池、RS2 或私有扩展 SDK。已有未提交改动保留。

前置实物：G00 的 A00-handoff/g00-design-map；K01 的 A17-handoff、coverage_matrix
及 knowledge_coverage_matrix.json；U01 的 A10-handoff、A10-U01-analysis-contract.md、
A10-U01-coverage.json、A10-U01-check.json 已存在。K01/U01 实物交付与 ledger 中
design/awaiting_handoff 有差异，登记由 A00 负责。U-WORK 新生产摘要尚未消费确认。

局部设计：`gaps.observe(store, observation)` 接收调用方已经识别的缺口，不从 Trace
计算根因。稳定身份按 mechanism_id / missing_condition / version_domain /
fact_capabilities 规范化去重；三类目标仅 jank/startup/interaction_latency。
复用 K01 gap ID、R00 `dispatch_view()`，按明确 topic 生成受影响子问题；复用固定
source_workspace/baseline 产物，不扫描 HEAD、不启动全量研究或模型。
新增反例与来源代次形成不可变定向研究修订；重复输入复用既有修订。

`gaps.link()` 保存 `gap-delivery-link/1`，候选从既有 store.candidate 查询；
implemented 委托 baseline.record_agent_review 既有门禁，要求实际包/评测与研究绑定，
不自行实现另一套原生制品验证。研究完成、源码核验、实现、评测、质量、批准、激活独立。
持久化使用同一 EvolutionStore.db 事务及既有 pipeline._write_owned 不可变 JSON；
新增表仅属于离线关联索引，不进入在线知识库、任务快照、缓存或热路径。
输入无效、缺来源、未知候选、摘要变化、缺实现/验证均显式 ValueError，不默认回退。

新增离线接口交 A00 对齐 contracts/UML，A17/R00 确认动态子专题消费，A13/C11
确认只读查询消费；不猜测尚未对齐的 U-WORK 结果字段，也不改其他 owner 的文件。
Python 只做元数据接入、关联、持久化与编排；本任务不引入计算内核职责或 C++ ABI 变化。
验收覆盖重复缺口、反例/版本重开、恢复固定来源、假 implemented 拒绝及来源/消费者追溯。

### 实际交付、接口与持久化

- `src/perfsage/evolution/gaps.py`：`observe(store, observation)`、
  `research_requests(store, gap_ref=None)`、`link(store, request_id, delivery)`、
  `links(store, gap_ref)`。没有替代分析规则、制品适配器或研究执行器。
- `src/perfsage/evolution/cli.py`：新增 `gap-observe/gap-research/gap-link/gap-status`；
  继续使用原 config/workspace、`review.read_json` 与 `EvolutionStore`。
- `tests/test_evolution_gaps.py`：23 项行为检查；测试中的 source generation、候选与
  代码快照都是隔离合成材料，不能据此声称新增 FFRT 机制或新 DLL 已实现。
- 新离线版本：`gap-observation/1`、`gap-research-request/1`、`gap-delivery-link/1`。
  `version_domain` 是非空的精确版本域标识集合；未知版本须显式命名 unknown，不能空集。
  `fact_capabilities` 是能力 ID 集合；集合排序、去重；不按问题文字或 occurrence 路径去重。
- `gap_ref`（SHA256）绑定四个结构轴；`origin_gap_ref` 保留 K01 的 `GAP.*` 身份。
  `topic` 必须是现有 RP 专题，目标必须属于该专题；已有设计边界不重新派研究。
  已有缺口更换 owner/implementation_target 被拒绝，须先对齐归属。
- 同一 SQLite 新增 `evolution_gaps/gap_observations/gap_research/gap_links` 四张离线表。
  不可变 JSON 分别存于 workspace 下 `gap-observations/`、`gap-research/`、
  `gap-delivery-links/`；身份为规范 JSON 摘要，沿用 `_write_owned` 的不可变发布、
  symlink 拒绝及完整写入规则。SQLite BEGIN IMMEDIATE 保证并发观察只有一份研究修订。
- 同缺口同来源下，新出现位置/措辞/类别不生成研究；反例引用集合只追加。
  新反例重开该 gap 的 RP 子问题并保留 parent_request_id；新固定 generation/baseline
  可生成该 gap 的来源修订；版本域或事实能力变化生成独立稳定键。旧修订不覆盖。
  失败重试复用同一请求，没有自动研究/收费重试；既有 source_workspace/research attempt 不改写。
- `source_snapshot={kind: baseline|source_workspace, id: <64hex>}` 必须解析到已有固定
  inventory，并再次验证摘要；恢复不看 HEAD。完整来源元数据保存在研究请求中，
  不复制 Trace。R00 的 package/boundary/owner/reviewer 保留，subquestions 仅含本缺口。
  包中的 source catalog 是既有研究上下文；本次实际版本权威是 source_snapshot/source_inventory。
- `evaluation_counterexample` 必须有 `counterexample_refs`；可附已有 `evaluation_id`，
  通过 `packages.get` 校验不可变评估资产且必须 failed，追加 `evaluation:<id>` 溯源。
  其他外部评测反例引用由输入生产者负责语义，E01 不自行推断退化原因。
  已有 baseline evaluation 没有新反例语料绑定，因此带 counterexample_refs 的修订
  不能以旧 review 标 implemented；保持未解决，交 E04/E05 接实际重评适配。

### 真实调用与状态边界

已实际接线并由测试执行：

1. `cli.main(gap-observe)` → `gaps.observe` → K01 load / R00 dispatch_view →
   固定 baseline/source_generations → EvolutionStore.db + `_write_owned`。
2. `cli.main(gap-research)` → `gaps.research_requests`：读取确定的单缺口 R00 包，
   不触发扫描、模型或其它 Agent。`gap-status` 读完整关联历史。
3. `cli.main(gap-link)` → `gaps.link` → store.candidate；候选必须属于指定 baseline
   的 source_refs 或 source_workspace 的 generation/chunk，不能只凭 mechanism 相同挂接。
   候选 payload 摘要也重新核对。
4. 有 `baseline_review_id` 时重新调用 `baseline.record_agent_review`，复用
   `packages.get/check_artifacts/check_candidate` 原门禁。implemented 要求 source gate、
   reviewed_from、package/evaluation 绑定且评测 passed；随后 `_code_references`
   在该受检快照内核对实现文件、消费者文件/符号并记录文件摘要、core_snapshot、artifact refs。
   仅有 task、候选、源码核验或模型文字均不能越过该门禁。

`source_verified`、`research_complete`、`implementation_complete`、`evaluation_passed`
独立保存。source_workspace chunk complete 只映射研究完成；未给评测时 evaluation_passed=null。
质量/批准/激活继续由现有 `packages.record_quality/approve/activate/freeze` 及其表掌握，
E01 不写这些状态，不以 implemented 推断 production 批准或通道激活。
已经保存的 link 是历史事实；后续 source/反例修订生成新 request，不回写旧 link。

可执行入口（CONFIG/INPUT/DELIVERY 均由操作者提供，不读取私有配置）：

```powershell
& runtime/venv/Scripts/python.exe -m perfsage.evolution.cli gap-observe --config CONFIG --gap-file INPUT
& runtime/venv/Scripts/python.exe -m perfsage.evolution.cli gap-research --config CONFIG --gap-ref GAP_DIGEST
& runtime/venv/Scripts/python.exe -m perfsage.evolution.cli gap-link --config CONFIG --request-id REQUEST_DIGEST --review-file DELIVERY
& runtime/venv/Scripts/python.exe -m perfsage.evolution.cli gap-status --config CONFIG --gap-ref GAP_DIGEST
```

源码环境需设置 `PYTHONPATH=src` 或安装项目（pytest 使用项目已有 pythonpath 设置）。
INPUT 必填字段见 observe：objective/kind/topic/mechanism_id/missing_condition/version_domain/
fact_capabilities/source_snapshot/source_evidence_refs/research_question/implementation_target；
gap_ref、counterexample_refs、evaluation_id 可选。DELIVERY 至少 disposition/reason；
implemented 还需 candidate_id、baseline_review_id、consumer_refs[{path,symbol}]。
未实现的公共新能力不会借用旧锁包获得 implemented。

### 实际检查

维护解释器 `runtime/venv/Scripts/python.exe`，Windows/Python 3.12.14。

```powershell
& runtime/venv/Scripts/python.exe -m pytest tests/test_evolution_gaps.py -q -p no:cacheprovider --basetemp outputs/a09-e01-final-05 --junitxml=outputs/a09-e01-own-tests.xml
git diff --check -- src/perfsage/evolution/cli.py
```

- 专项 **23 passed，70.46s**；重复/并发幂等、来源恢复、反例/版本重开、五类缺口、
  错输入拒绝、评测资产引用、候选错代次拒绝、研究不冒充实现、baseline review 重用、
  消费者锚点正反例、四个 CLI 分支完整读写均通过。
- `outputs/a09-e01-check.json` 保存三个代码/测试文件的 SHA256、字节数、AST/行尾检查；
  当前 K01 validate=[]、R00 validate=[]。G00 core-check.errors=[]、U01 check.errors=[]
  是前置实物收据，未把它们当本轮生产验收。
- git diff --check 通过；新增文件另行检查 UTF-8、AST、末尾换行、行尾空白。
- 有界相关回归 **56 passed、17 deselected，33.48s**（K01/R00、预算/准入、导出及
  纯元数据来源门禁；明确排除 Git 来源测试），收据 `outputs/a09-e01-related-tests.xml`。
- 首次受限运行及相关批次因 pytest basetemp 的 WinError 5 未完成；申请受控运行后
  专项通过。扩大的旧来源回归运行到 Git 来源核验出现 F 且长期停滞，结束了明确属于
  A09 本批测试的 Python/Git 子进程；这批不计通过，未更改旧测试期望或源码核验超时。
  其完整失败 traceback 未在结束前输出，因此不能断言失败的唯一原因。

### 对齐请求、成本与剩余

- **A00**：将上述离线接口/状态语义合入权威 contracts/UML，登记 E01/K01/U01 实际交付；
  本会话没有修改公共文档或 ledger。请求/包/候选/首条根因/缓存/知识/原生 ABI 版本保持。
- **A17/R00**：确认 `research_requests` 的动态单缺口包作为后续定向研究输入。
  本次已有可执行 CLI 消费者，但没有修改 A17 索引、自动派发 RP 会话或重跑32专题。
- **A13/C11**：可复用 `links/research_requests` 只读历史；对话/HTTP 尚未接入，
  不宣称控制台自动收集生产分析缺口。U-WORK 新摘要尚未对齐，暂只接显式观察输入。
- **E04/E05 owner**：source_workspace 的任务交接只支持研究完成投影；任意新能力的
  原生制品/独立质量适配仍归 E04/E05。当前 implemented 只接受已有真实 baseline
  原生评测合同；没有为非锁能力伪造锁包、没有新 SDK/loader 或默认 Python 回退。
- 未新增计算/ABI/内核实现，故本任务没有构建 DLL，也未声称通过新增原生能力正向验收。
  未跑真实 Trace、4000 份吞吐、真实收益或生产激活；未打开报告、发布或修改业务应用。
- 成本只在离线元数据路径：观察事务按 gap/source 查询已有反例和请求；保存小型研究包、
  来源清单及引用，不触碰逐事件 Trace，不增加在线查询/预算。大规模离线缺口账本吞吐未测。
- 扩大旧 Git 来源回归未完成，需在 Git 子进程稳定环境复核；专项与元数据检查证据独立保留。

只交付 E01，不自动开展 E04/E03 或其它任务。

## E01 接续：正式已保存原生缺口的有界收集（暂存交付，待公共接线与独立验收）

2026-10-18，按 A00 续派只做 E01。先核当前 dirty 工作树、AGENTS、架构 contracts/migration、
implementation-v2 README/priority/work-items E01/D06/D16 和原交接；原 23+56 检查成果不重做。
本轮没有修改任何生产源码或公共测试；保护原生集中验收的冻结，产品变更仅暂存在
`outputs/sprint-20261018-a09/e01-followup/staged/`。未修改台账、契约、UML、RS2、默认库或服务。

### 实际实施设计与字段映射

- 现正式控制台共同发布点是 `workbench/artifacts.py::publish_job`。此处已校验任务/attempt/
  授权与取消，并有受控 artifact 路径和真实 SHA256。建议在同一发布事务内先登记待收集工作，
  提交后及既有 scheduler 恢复路径消费；不可只在 return True 前调用一次，避免崩溃永久漏收。
- 原生生产者 `native/unit_optimization_advisor.cpp::project_optimization_advice` 已在 finding
  的 `native_optimization_audit.gaps[]` 保存 `reason/root_cause_id/recipe_id?`。本模块只消费
  明确保存的这些元数据，不重算原因、不解析 Trace、不调用模型，也不按文字相似推导机制。
- 原生 U02 单元的 `analysis_depth_summary.scope_records` 有 missing_facts/unsupported_rules；
  global 只保留 unit_summaries，并声明 `scope_records_location=immutable_unit_receipts`。
  本轮不越权随意加载 unit 路径，**覆盖仅 finding_native_optimization_audit_only**，
  不宣称覆盖所有调查缺口、启动/响应的所有表示或全部 U02 scope。
- 缺事实、缺规则、缺方案由**显式审过的固定路由**指定 kind；模块不将
  reviewed_solution_knowledge_missing 或其他 reason 自动硬编码成业务判定。无根因、未知 reason、
  缺 audit 或空 findings 都不能推成规则缺失、正常、已检查或已排除。

### 暂存接口、固定来源和恢复

新增 `evolution/gap_collection.py`，不改变 `gaps.observe` 或原研究/实现/审批门禁：

1. `register_binding(store, binding) -> binding_id`：将调用方已经核准的
   `analysis-gap-collection-binding/1` 写入既有不可变资产目录
   `gap-collection-bindings/<SHA>.json`。绑定 routing_revision、三类 objective、已有
   source_snapshot(kind/id) 与最多 128 路由。每条明确原生 producer、reason/root_cause_id、
   kind、RP topic、implementation_target、version_domain、fact_capabilities、研究问题、
   review_ref 和 source_evidence_refs；重复路由拒绝。注册只固定元数据，不能证明研究已完成、
   路由语义正确或能力已获生产批准；这些仍由独立审查/既有 E04/E05 门禁负责。
2. `collect_published(store, result_path, *, binding_id, artifact_sha256, run_id,
   receipt_dir, max_findings=128)`：调用方传已授权/已登记路径及 publication SHA，运行端只收
   binding ID，重新读取不可变路由并核 SHA 和原固定源码 inventory，不相信原始 routes JSON。
   publication SHA 是调用方已登记引用，模块不再全文件 hash，不声称自行重验其内容摘要；
   ResultReader/ResultFindings 复用现成 indexed read 与文件身份保护。
3. 每批最多 128 findings，每 finding 最多 32 gaps，保留最多 64 明细引用。收据
   `analysis-gap-collection-receipt/1` 保存 cursor、路由请求小缓存、原生 reason/实际 artifact
   中的精确 JSON 位置、matched/unrouted/invalid/omitted/not_recorded 和内容摘要。
   同一已固定路由在同一 artifact 最多一次 observe，跨批复用，避免逐帧重复事务/读取历史。
   原始 occurrence 仍在保存的 analysis 中；收集明细只保留样本，`reference_omitted`
   只表示收据引用明细裁剪，不代表原分析或 gap 判定已丢弃，不是完整证据覆盖证明。
4. 超批量为 pending，cursor 可继续；裁剪/未知/缺 audit 为 partial，空 findings 为
   not_recorded，无绑定为 not_configured。`collected` 仅表示本有界 finding-audit 收集范围
   已处理，不表示完整调查、研究完成、实施、批准、激活、无故障或业务收益。
5. gaps.observe 的现有 SQLite BEGIN IMMEDIATE/不可变资产保证研究去重。收集在 observe
   成功后崩溃，重放也不重复研究；收据摘要损坏拒绝。普通 IO/参数/SQLite 错误单独记录 failed，
   不覆盖分析；收据无法保存返回 receipt_persisted=false 且 error 日志，不能静默说成功。
   MemoryError/KeyboardInterrupt 等控制异常继续传播，公共 owner 须保留取消语义。

### 需要 A00/A02/A13 合入的精确公共接口

`outputs/sprint-20261018-a09/e01-followup/public-hook-request.json` 保存实际文件 preimage、
函数落点、字段、并发/恢复约束及待验清单，未擅自修改 app/storage/deployment/worker。

- 现 `capability-snapshot/1` 只有 package/core/component_builds/source_builds，没有 observe
  所需的 baseline/generation ID 或 reason→RP/target 路由。部署字段当前也没有演进连接；
  不能从当前 HEAD、commit、kernel 版本或调用成功虚造已固定 inventory。
- A00 已同意由公共 owner 细化窄可选 deployment 字段，复用已有 evolution config.workspace
  与已注册 binding ID，默认不启用；不能由请求/模型传入主机路径或 raw routes。
  服务端为任务固定 binding ID、routing_revision、objective、run/job/attempt 及 artifact SHA；
  objective 须与绑定一致，恢复不追当前最新部署选择。
- 发布事务中持久登记 pending，然后在事务外执行收集；scheduler 恢复须可重放。
  同 job/attempt/artifact/binding 的消费须沿既有事务/claim 串行，避免两个 cursor 读改写互相
  覆盖；不能用模块全局可变单例代替 authority。本 collector 不承担 scheduler claim。
- 在途原生保存/发布组合由 A02/root 独占合入；此处模块**尚未**被实际控制台调用。
  后续独立方必须执行真实 CABI → 保存 → 注册 SHA → 收集 → gap SQLite 读回，
  加实际发布后崩溃恢复/双消费者/配置变更冻结检查；手造 JSON 只能验证解码和状态。

### 实际检查与成本

维护解释器 `runtime/venv/Scripts/python.exe`，按私有 runner 显式加载暂存模块，
依赖使用当前生产 ResultWriter/ResultFindings/EvolutionStore/gaps，不安装或替换默认包。

```powershell
$env:E01_ATTEMPT='attempt4'
runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a09/e01-followup/run_checks.py
$env:E01_COST_ATTEMPT='attempt2'
runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a09/e01-followup/cost_check.py
```

- 最终 **26 passed，36.91s**，XML 为 `checks-attempt4.xml`；覆盖真实 indexed 保存/读回接
  observe、重复/恢复/并发去重、源/路由篡改、版本重开、未知/缺 audit/空人口、裁剪、
  数据库/收据错误、控制异常传播、跨批只关联一次和精确证据位置。测试为合成原生形状的审计，
  **没有**实际 CABI 调用，不计原生生产端验收。
- 首次 sandbox 执行被 pytest basetemp WinError5 阻断；随后同范围当前用户正常权限运行。
  原 attempt2 的 18 项、attempt3 的 24 项和最终 26 项均保留，**不相加**为独立测试数量。
- 最终源码绑定的纯元数据成本：1024 findings/8 批，共 **1.079s**；单批 0.104–0.200s。
  Python tracemalloc peak **2,134,590 bytes**，不是 RSS/USS；输入结果约 103KB，无 gap 的
  元数据批次，不代表 gap-heavy SQLite、真实 Trace、原生性能或 4000 份规模验收。
  实际原始 Trace 读取和原生调用均为 0，保存结果字节未变。
- 新两个暂存 Python 文件 AST/UTF-8/尾换行/行尾空白通过；不改变冻结输出基线。

交付清单 `outputs/sprint-20261018-a09/e01-followup/delivery.json`，SHA256
`9e0f56f3d0a35f8ea5b89a2c6df6bf7f7e7d94166db028dcbc62c70b353c734a`。
collector SHA256 `a26ef2b557e5299c6cffbb776c15690cb47a31cfdb006f042c9e00145df44f0c`；
新测试 SHA256 `5c96676e5ea202b36950810c95b9c590a668e835da6ed21c9be29159f3676ffa`。
两生产目标当前均不存在，preimage=null；既有 gaps.py 完全未改。

E01 仍 partial：待公共 owner 的可信配置/事务 pending/claim/恢复接线、真实原生生产者端到端
和独立验收。作者交付后停写，等待 A00 派后续，不自行开展 E04/E03。

### E01 rev2：真实原生审计字段位置返修

2026-10-18，A00 窄回交。A13 用真实新 `1041003f…` 候选执行 CABI 成功返回后，
发布前的测试断言失败；原输出和失败保留在
`outputs/sprint-20261018-a13/e01-integration/native1/`、`native1-receipt.json`。
实际 `native-result.json` SHA256
`b1fc05bd62f7ec3dd50bdf3910c55d8418335ddb5508e82cbc20c6cb482ab913`。

已亲核原始返回与源码：`unit_business.cpp:281` 对 `analysis["findings"]` 调用
`project_optimization_advice`；`unit_optimization_advisor.cpp` 直接写 finding 的
**顶层** `native_optimization_audit`。同一 finding 的 `result` 保存基础分析，但没有该 audit。
原 collector 的 `finding.get('result', finding)` 因存在 result 就漏掉实际顶层 audit；
这是作者真实接入缺陷，不是原生计算缺陷。原 26 项只造内层形状，未覆盖真实生产字段位置，
不能以原通过数拒绝该缺陷或改原生输出迎合测试。

仅新增 `e01-followup/rev2/`，原 `a26ef2…` collector、`5c9667…` 测试、旧收据均保持不动。
新 helper `_audit_view(finding)` 与 `collect_published` 解码/引用投影窄修：

- 当前形状读取顶层 `native_optimization_audit`，基础 result 同时存在不影响读取。
- 顶层缺失时显式兼容 `result.native_optimization_audit` 旧形状；引用精确保留 `/result/`。
- 双处完整相等，只处理一份 audit，保存两个准确容器/逐 gap 路径；不会生成两份研究。
- 双处不同、任一处 audit 非对象/gaps 非数组，或 result 容器类型错误，保持 invalid/partial，
  不选取有利的一处、不生成 gap；收据保留全部实际对应的路径。不存在 audit 为 not_recorded。
- 正式顶层 evidence pointer 为 `#findings/<n>/native_optimization_audit/gaps/<i>`，
  不再误加 `/result`。无因果判断、无机制归类计算迁回 Python，原路由、预算、批量上限和状态
  门禁不改。收集/绑定/收据仍为未发布首版 `/1`；此前只有暂存实验收据，没有已部署迁移声明。

最终相关检查 **33 passed、15 deselected，20.54s**，
`rev2/checks-attempt1.xml`。只重验字段解析直接相关的保存/未知/恢复/上限检查及新增真实形状、
双同/双冲突/18种类型反例；未触及的旧函数复用原证据，不把原26与当前33相加。
原“audit={}当未记录”夹具改由严格类型/字段反例确认 invalid，其余缺 audit 仍未记录；
未修改冻结分析基线。AST 对照确认注册、读取、摘要、既有 `_saved_receipt` 等旧函数完全不变，
仅修改 `collect_published` 并增加 `_audit_view`。

另将 A13 上述已保存的**完整真实 finding**（不是重造最终 JSON）再保存为 indexed result，
经新 collector→既有 observe→真实 gap SQLite 读回，matched=1、collected，精确顶层 pointer
通过；收据为 `rev2/saved-native-replay.json`。测试中路由/源码 inventory 仍为明确合成固定材料，
不表示真实研究/生产批准；此重放**新 CABI 调用数为0**，不能冒充 A13 公共发布链独立验收。
原访问受限 pytest 目录以当前用户正常权限只读，未改权限、原文件、默认库或服务。

窄补丁与前像已封存 `rev2/audit-shape-repair.patch` 和 `rev2/before/`。
新 collector SHA256 `a134887cc145011349a7091b383f0b75c528a448ecc1d3ba2fe8f7862d975729`；
测试 SHA256 `af2e2102f2bbd651efa95d1ded6a60de3807b067aed853ce04f4cddef1a5d7ee`。
交付 `rev2/delivery.json` SHA256
`1cd8f7e0180e67dc6153e4d095c4b71c1890e54933831bccc2d12107a26a75b3`。

已直接向 A13 交新模块路径/SHA；A13 只调整其真实测试顶层提取和公共暂存接线，真实 CABI
再执行仍由 A00 批准后 A13 独占一次。A09 未动 A13/公共/生产代码；E01 仍 partial，
等待公共接线回放、独立审查及总控合入，现停写。
