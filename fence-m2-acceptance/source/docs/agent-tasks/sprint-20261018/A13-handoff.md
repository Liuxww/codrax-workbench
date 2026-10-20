# A13 接桥交付记录

## C10：控制台全部业务能力与助手合同

### 开工实施设计

- 本次只执行 C10；按用户分派认领三份独占文档：本 handoff、`A13-C10-capability-map.json`、`A13-C10-interface-design.md`。不修改产品路由、前端、auth、原 A00 ledger/契约/UML、RS2 或其他在途文件。
- 已完整阅读 AGENTS.md、V2 README、priority-and-depth；核对 work-items C10、D18、design-inventory 与 G00 的 `g00-design-map.md`/A00-handoff、原 ledger 的 C10 记录。G00 状态为 implemented，C10 位于 ready_tasks；core-check/audit 实际产物存在且 errors/validation_errors 为空。此为协调前置通过，不代表产品验收。
- 现有接线核对入口：`workbench/app.py::create_app`，`assistant.py::plan/validate_plan`、`assistant_actions.py::validate_parameters/resource_context`，`web/app.js::applyAssistantPlan`，`auth.py::authenticate/check_mutation/authorize/require_account`。以 HTTP `/api/workbench/v1`、共享登录、既有任务/数据权威为依据。
- 矩阵逐一关联实际路由函数/行号、按钮/表单及助手动作，记录参数、对象/状态、授权、确认、幂等、回执/错误。只读静态调用检查与真实运行证据分别表达；无产品调用证据不写“验收通过”。
- 局部设计复用 G00 的 `assistant-operation-plan/1`、`assistant-operation-receipt/1` 和知识查询合同；提出窄服务、操作票据及确认绑定字段，跨模块增量列为 U-ASSISTANT/U-RESPONSE 待领航/消费方对齐，不自行添加端点、表或 task kind。
- R14 为 `kind=trace` 上待实现的 `analysis_objective=interaction_latency` 与 `response_scope_refs`，交 C12/N02/P01；当前 task kinds 不因本盘点改变。丢帧/启动慢/操作响应慢之外不扩展业务。密码、文件选择保留安全表单；演进审批与共享登录分开。
- 持久化：本轮只保存设计/源证据映射，计划/票据/回执均为待实现合同，不创建新的业务状态权威。失败/未知/未接线明确登记。验收实例含全路由/交互/枚举覆盖、枚举而无执行分支、预约缺失、有理由停止与普通取消差异、会话管理和安全表单交接。

### 交付与实际改动

C10盘点及局部设计已交付，没有扩展到C11/C12/C13或其他任务。仅写三份独占文档：

1. A13-C10-capability-map.json：完整路由、助手动作、HTML/JS交互来源矩阵，记录函数/行号、参数与必填性、目标状态、授权、确认、幂等、回执/错误及直接调用符号；隐藏兼容控件和退役路由同样保留。
2. A13-C10-interface-design.md：实际接口/版本/异常、窄服务复用、票据/计划/回执设计、安全表单、幂等事务和响应入口；附67条路由可读索引和跨模块对齐请求。
3. 本handoff：开工设计、真实接线核对、检查结果和剩余项。

原A00 ledger仍是唯一进度权威，本轮不自行修改其状态。共享contracts/UML由领航对齐后合入；RS2、公共原生头、构建、事实缓存、冻结基线和在途业务源均未由C10修改。

### 已核实的真实调用与版本

- sendAssistant → assistant/plan或stream → assistant.plan/validate_plan、validate_parameters、execution_mode → applyAssistantPlan → 原业务API。这是当前源码接线，不是新增后端工具循环，也不是本轮运行成功证明。
- app.submit → queued在原事务保存jobs/job_intents/冻结配置/审计。提交、版本注册、链接准备和rerun各自复用request_key；目录接入/项目创建没有统一操作幂等。busy按钮、内容复用和用户名唯一均不等于操作票据。
- 预约链已存在：requested_schedule → validate_plan.parameters.scheduled_at → fillAssistantAnalysis/analysisDraft → submitAnalysis → app.submit → execution_time/queued。scheduled_at由服务端从明确日期提取，不在模型PARAMETERS白名单内；复用而不重写。
- 有理由停止已有loadResources按钮 → POST admin/jobs/{id}/stop → request_cancel(db,job_id)，reason同事务写admin.task_stop审计。路由实际未传expected_attempt/stop_running，保存取消意图，不是强杀完成；助手没有专用原因动作。
- Conversations按owner/revision持久会话；UI有搜索/置顶/取消归档，助手new/archive/delete/rename已有分支，其他明确动作缺口另列。历史snapshot不是持久步骤执行日志。
- statistics是app.assistant_plan内建分支和JS绘图，不在通用ACTIONS中。help虽在枚举内，却无专用applyAssistantPlan分支，不能记为已执行帮助能力。
- Auth是共享已登录工作区；conversation owner隔离仍保留。require_admin为兼容名字，成员路由410，不恢复RBAC。演进quality_reviewers/release_approvers独立核验，普通登录不授予批准权。
- 现有HTTP为/api/workbench/v1，UI采用内容摘要release，分析策略deterministic-native/1。当前助手受限JSON不是G00的新持久计划；assistant-operation-plan/1、assistant-operation-receipt/1在本轮仍为待对齐设计。
- R14仅登记待实现的kind=trace + analysis_objective=interaction_latency + response_scope_refs。TASK_KINDS仍为trace/fence-gap/startup；新字段尚未进入当前HTTP/助手白名单。C12/N02/P01分别负责准入、执行保存、表单报告，canonical scope和结果位置等待A11。

### 实际检查与证据范围

能力矩阵checks.static_coverage保存本轮静态检查收据：passed=true、errors=[]。

- AST逐一比较app路由装饰器：67条路由完全一致，无重复ID，UI/动作的路由引用均能解析。
- 登记51个通用枚举动作及1个服务端statistics专用动作；help无分支的状态明确保留。
- 187个UI来源点：52个静态按钮、10个表单、2个静态链接、44个动态按钮/工厂来源、65个显式监听器、11个动态链接、3个图标按钮调用。该数字包括导航、工厂和本地编辑，不是187个已实现业务动作。
- HTML按钮/表单/链接、JS字面监听器/工厂/图标调用点逐项比较，无抽样遗漏。data-tab/data-close/data-assistant、版本选择、用例草稿和报告证据桥另列委托交接。
- 核对27份实际源文件内容SHA256，前后未漂移；Python源AST可解析。补核版本API总计1..4组与当前UI最多2组的区别、嵌套sources/windows、conversation限额及上传的原始流式请求体。
- 核验预约已有、运维停止区别于cancel、响应objective不冒充kind、退役成员路由不误判支持，以及每项合同字段/本地交接与文档尾随空格。

检查命令使用仓库Python读取源码，执行ast.parse、HTMLParser/JS来源点提取、JSON引用和SHA256比较；未import/create_app/Auth，未创建业务数据库。可用以下PowerShell片段复核固定源与核心引用：

~~~powershell
@'
from pathlib import Path
import ast, hashlib, json
p=Path('docs/agent-tasks/sprint-20261018/A13-C10-capability-map.json')
d=json.loads(p.read_text(encoding='utf8'))
for s in d['source_snapshot']:
    data=Path(s['path']).read_bytes()
    assert hashlib.sha256(data).hexdigest()==s['sha256'],s['path']
    if s['path'].endswith('.py'):ast.parse(data.decode('utf8'))
ids={r['id'] for r in d['routes']}
assert all(set(x['route_ids'])<=ids for x in d['assistant_actions']+d['ui_controls'])
assert d['checks']['static_coverage']['passed']
print(d['checks']['static_coverage']['counts'])
'@ | runtime/venv/Scripts/python.exe -
~~~

上述是源码/合同覆盖检查，不是业务端到端通过。未运行原生构建、pytest、真实Trace分析、模型请求或业务API；未使用旧DLL或Python回退证明能力。已有测试仅列为后续复用线索，未声称已通过。
资源成本仅为源文件读取和本任务文档写入，无产品性能结论；未打开报告、发布、部署或修改实际业务应用。

### 未完成/等待项

- C10-G1：助手有理由停止的窄动作/原因参数；HTTP/UI已存在，不重建停止服务。
- C10-G2：C12/P01复用现有一次性预约，明确文本提取、规范参数和票据绑定；不增加周期调度。
- C10-G3：助手显式搜索/打开/置顶/取消置顶/取消归档会话；UI/API已存在。
- C10-G4：R14响应范围/端点/错误/interaction-latency/1容器，C12/N02/P01接线及I01/Q01最终验收。
- C10-G5：参数绑定确认、未幂等动作同事务操作键/回执；局部设计第5–7节交U-ASSISTANT，等待领航/A02/A07对齐。
- C10-G6：C13持久有限步骤、刷新不重复提交和失败恢复；当前浏览器等待不满足。
- C10-G7：C11/K01/E01/P01有界研究/能力检索的登记源、快照、授权及状态映射。
- C10-G8：保持统计适用范围和证据viewer未配置边界；本轮不扩指标或查看器。
- C10-G9：help专用帮助/追问反馈，交C12/P01；用户指南路由独立存在不等于此动作已接。

本轮没有新增产品接线，也没有将下游实现冒充C10成果。以上为明确的后续实现/验收或跨模块对齐项；领航据交付更新原台账，未收到消费确认不宣称共享合同生效。C10到此停止，不启动未分配任务。

## E01 公共边界接续：生产收集接线（A00派发，暂存）

### 实施设计与所有权

本次仅接 E01 工作台生产组合点，不自行开展 C11/C12/C13。已核对 AGENTS、架构 contracts/migration、
V2 README/priority、E01/D06/D16、原台账和 RS2。保留现有未提交成果。原生 M03 门禁冻结期间，
全部产品和自有测试只写 `outputs/sprint-20261018-a13/e01-integration/staged/`，未写入实际 src/tests。

详细函数、字段、异常、版本、并发和恢复设计见该目录 `implementation-design.md`。A00已核准：
复用原 settings，部署配置固定既有 EvolutionStore workspace 与不可变 binding_id；新 job 原事务冻结，
发布原事务登记 pending；Scheduler 实例后台有界收集，tick不做长IO；任务附加摘要只读可见。
app.queued/Scheduler公共hook只暂存，交原owner/领航指定唯一集成人；不接管 worker/storage/job_authority/RS2。

### 已实现的暂存接线

- deployment.load_deployment：可选 evolution_gap_collection，项目内既有workspace/精确binding；错误配置不新建空库。
- app.create_app/configure、queued/freeze_job：服务端固定选择/版本/目标，新任务原事务冻结；恢复和旧任务不追latest。
- artifacts.publish_job/enqueue_publication：复用已授权path/SHA和原attempt/request/run/取消门禁，pending与发布同事务。
- evolution_collection.consume：原DispatcherLock按实际workspace/run/artifact/binding的公共namespace串行，复用A09 collector/gaps.observe；
  短目录有完整摘要碰撞校验，独立job/attempt保留各自pending，两个EvolutionStore不串route_requests。
- GapCollectionPump：实例单线程，settings主键范围最多32条小元数据，单条每批至多128findings；失败最多5次独立回执，分析成功不变。
- GET/jobs/{id}：沿原授权路径附加收集status/coverage/reason/cursor/有限计数/错误类别，不泄露主机path或内部引用。

既有A09 binding/receipt版本复用；新增 workbench-gap-selection/1、workbench-gap-job/1、workbench-gap-delivery/1仅属运行附加资料，
不改 native ABI、分析schema、事实缓存或冻结输出。Python只做受控配置、发布和持久收集，不判因、不造机会、不启动研究/批准。

### 实际检查及保留失败

- `checks-attempt1.xml`：Windows sandbox临时目录setup拒绝，17项环境错误；原证据保留。未放宽ACL。
- 同有限命令正常用户 `checks-attempt2.xml`：12 passed / 5 failed。5项是真实Windows内部收据路径过长，非环境豁免。
  修为短namespace目录、完整身份碰撞拒绝及内部extended-path，原失败XML和文件保留。
- `checks-attempt3.xml`：17 passed（中间单delivery锁版本，不能作为最终namespace通过证据）。
- `checks-attempt4.xml`：21 passed，42.96s；含真实publish/rollback、提交后新Store恢复、冻结目标/配置、取消/attempt、并发cursor、
  同engine双job及不同EvolutionStore、缺audit、失败可见、短名碰撞、后台非阻塞、257findings仅散列一次。
- `checks-attempt5.xml`：最终安全摘要版21 passed / 1 skipped，33.94s；skip仅协调器绑定的新鲜CABI专项，未计通过。
- `local-cost.json`：1024份合成已保存finding，8个128批次共2.458s，发布0.201s，消费仅1次完整result hash；
  1万条无关settings下100次空前缀查询0.000935s，实际EXPLAIN为settings主键范围SEARCH。
  无原始Trace读取；不是4000Trace吞吐/峰值USS/生产收益或独立验收。

### 实际原生单例发现的生产字段缺口（未掩盖）

A00随后只批准1条 staged 实际CABI→保存→publisher→collector专项，显式使用1041003f… DLL/55d342a3…侧车，
134份native来源及全src/staged前后守卫。`native1.xml` 1 failed / 21 deselected（2.27s），
`native1-receipt.json` 保存完整守卫0漂移和资产摘要。默认库、服务、实际生产源均未改。

原生调用确实成功，完整request/result/raw ftrace均保存；失败发生在新测试读取audit时。
只读复核发现真实finding同时有基础 `result` 和**顶层** `native_optimization_audit`，真实gap为
`function_load / reviewed_solution_knowledge_missing`，而A09 collector和新测试均优先 `finding.get('result',finding)`，
于是正式producer的顶层audit被漏读。两者此前合成检查都把audit放内层，未覆盖真实形状。

这是实际生产者/消费者字段缺陷，非无效测试、不是native没产出gap。完整原生返回SHA
`b1fc05bd62f7ec3dd50bdf3910c55d8418335ddb5508e82cbc20c6cb482ab913`；
`producer-shape-defect.json` 固定真实pointer/row及责任人。已交A00，原A09获派窄修collector，
正式top、显式legacy inner及双处冲突保持unknown由A00对齐。我仅修自己的测试读取真实顶层，不碰A09源码。
原单例失败和21项检查均保留；未手造最终audit、未重跑CABI冒充成功。

### 当前剩余/等待

等待A09新collector修订与密封摘要、A00最终接口登记和唯一公共CAS、授权的新绑定原生接续及独立验收。
当前只是已实现暂存和局部工程证据，不能登记E01正式生产已接线/已验收；不修改原ledger/契约/UML，
不把finding-native-audit收集覆盖写成全scope调查完成。不自动发布、部署、重启或接下一个未分派任务。

### E01 阶段密封 rev2 与停写交接

依领航要求先封可独立审查的阶段交付，释放活跃槽，不挂等性能测量结束。

- rev1/manifest.json SHA `5c07318a6d177a6268ed0faf390e27681467278805d177dd589ceb70be8a34d1` 保留原候选和首失败全部收据。
- rev2/manifest.json SHA `f0a5763e6122b3ab79aab9aae96294500c41ed5b935372cc19a3d5d86b47060c` 保存6个target/preimage/精确patch。
  相对rev1仅artifacts的显式final-outcome门禁及自己的真实top audit测试/兼容注册反例；窄delivery模块没有追加变化。
- A00已核准：仅当outcome_status明确completed/partial且原record_worker_outcome成功后，才在同事务enqueue。
  兼容的仅登记artifacts不等于完成发布，不提前耗尽collection重试。
- A09 rev2 collector固定SHA `a134887cc145011349a7091b383f0b75c528a448ecc1d3ba2fe8f7862d975729`，
  由原作者修正式top、显式legacy、双处相同去重/两path及冲突保持unknown；我未改其模块，准入由领航和独立审查裁定。
- `checks-followup2.xml`：加载该精确A09修订，直接相关8 passed / 15 deselected，16.64s。
  覆盖final出版条件、事务回滚、提交后恢复、竞争、共享namespace和分批单次hash。与原21项有重叠，不能合计成29项独立通过。
- `public-interface.json` 提供实际生产/消费签名、状态、异常、版本和settings映射；`implementation-design.md`详述短目录完整身份和失败边界。
- `replay_saved_native.py`已准备但**尚未执行**：硬禁止native_unit._invoke、精确核对原b1fc05返回及A09摘要，
  只继续原实际1 execute的保存→staged publisher→pending→collector→复开SQLite后半链。原native1失败不改成新鲜原生用例通过。

当前A02双侧缓存基准独占机器，不运行更多pytest/CABI/重放/大资产hash；无进程遗留。
阶段密封后的源码/测试不再改写，等领航后续明确GO或独立审查返工。仍待实际生产唯一CAS、后半链运行及独立验收，
不自动启动C11/C12/C13，也不把staged接线宣称正式产品完成。

### E01 A00授权后的原生返回后半链接续（实际通过，仍待独立验收）

A02独占性能测量退出后，领航明确GO已密封的`replay_saved_native.py`。本次没有重复21+8项，
也没有新增原生计算调用。外层`run_authorized_replay.py`先固定原b1fc05完整返回、104r2/55d侧车、
A09 a134及我6个rev2候选，再核461份实际native/src/两方staged来源，运行后0漂移。

实际完成：原104r2完整analysis（audit未改）→ResultWriter indexed保存→staged artifacts.publish_job原final事务→
真实settings pending→A09 rev2 collector→gaps.observe→重新打开EvolutionStore只读SQLite研究请求及新Store任务状态。
注册indexed资产SHA `49b9cb182bb96a1a321a4dc24cf88240fa579ee4e3bb7f1ad4e37ff051ac0d72`；
实际top-level function_load/reviewed_solution_knowledge_missing共1条收集，matched=1，重放不再新增研究。
pending、注册asset、collection、真实研究request及来源/父request血缘均保存为JSON并密封SHA。

同次创建staged工作台并用真实TestClient/原认证路径读取：未登录GET任务401，实际登录后GET 200；
附加摘要status=collected/matched=1，任务原status=completed、attempt=1，无workspace/binding/path/内部identity。
为保证零新ABI探测，服务修订组合仅复用已由DLL/侧车/134源校验的implementation metadata；
没有替换HTTP授权、任务行、collection或分析返回。未保存cookie/token/密码响应。

`native_unit._invoke`硬拒绝保持有效；本次新增execute/reduce=0。原`native1.xml`依然是首次真实1 execute后
读错audit位置的失败，不能改称新鲜CABI用例通过。修复后半链与原生调用分别记数、分别留证。

主要收据：`authorized-replay-receipt.json` SHA
`cd077dabb266e90b6754d47273b74863825caed9fda7e6cb47958db0d04a225b`，
含461前后守卫、实际HTTP摘要、资产SHA和保存后半链完整收据。默认库、服务、正式src/tests均未改。

此为作者实际执行的暂存集成工程证据，不代替A16联合独立审查；下一步由领航按独立裁决安排公共唯一CAS。
本阶段最终交付后再次停写，无pytest/CABI/后台重放进程，不自动接其他任务。

## C11 — 有界只读知识与已发布能力查询（暂存交付，待独立审查）

领航接续派发 C11；仅服务丢帧、应用启动，响应暂停。本次没有恢复根因 Python 路径，
没有原生调用、构建、默认库变更、服务重启、模型联网、生产 CAS 或外部业务应用写入。
既有 E01、RS2 与其他在途成果保持；不开展 C12/P01 或下一个任务。

交付目录 `outputs/sprint-20261018-a13/c11/`，主收据 `delivery.json` SHA256
`23242f5e78d9509813ddfbd3df286fedb6877100323c40b3ac09ffb427a1d0da`。
`implementation-design.md` 登记实际函数、字段、异常、版本及精确 SQL；
`exact-candidate.patch` 和 `preimage/` 提供公共精确前像；`independent-entry.md` 为独立复验入口。

### 实际实现及调用

独占5target：新增 `workbench/knowledge_sources.py`、`knowledge_queries.py`；
仅暂存公共 `app.py`、`assistant.py` 的窄接线；新增独立 `test_workbench_c11_knowledge.py`。
实际src/tests均未直接修改；公共合并由领航指定唯一集成人，与H02/C12/P01各自增量按前像对齐。

服务组合 `create_app→configure` 固定 bundled registry/coverage/review intake 和运维已有 E01 workspace/binding/source_snapshot；
`queued→freeze_job` 在原事务固定catalog引用，仅小SQL。旧任务缺引用明确not_recorded，不补追latest。
实际助手 `assistant_plan→knowledge_plan→query` 在模型配置前调用只读工具，非新增未调用枚举。
新增POST `assistant/knowledge/query` 与GET `assistant/knowledge/references/{reference_id}` 复用登录、CSRF和任务读授权。
所有已登录用户可独立读取共享脱敏元数据；不新增角色/配置或演进批准、激活权限。固定引用另绑定query actor/revision。

来源适配读EvolutionStore readonly/BEGIN并先检查schema capability；fresh库无gap_research返回not_recorded，
不初始化表，不把OperationalError当“无缺口”。已存在空表、坏列、损坏、来源变化分别保留。
候选仅接受source_chunks固定generation见证，或baseline固定packet的完整pending.source_ref见证；
baseline共享最多64次PK读取，未证明成员计source_association_missing/unknown；不推定不存在。
页扫描、字段、对象与回复字节均有界；不给任意SQL/路径/HEAD；不读取原始Trace。

研究接收、实施声明、原生验收记录、发布批准、通道激活、当前构建适用性和收益独立表达。
缺build binding维持unknown；候选和知识卡片不冒充handler。内部元数据仅门户显示，
后续模型history将带知识引用的assistant回复替换为opaque引用与公开摘要，实际调用检查未泄入私密标题。

版本：`workbench-knowledge-catalog/1`、`workbench-knowledge-request/1`、
`workbench-knowledge-cursor/1`、`workbench-knowledge-query/1`；复用settings及服务工作区knowledge-objects，
无新表。DB/WAL元数据签名只是保守变化检测，不声称跨请求真实SQLite事务快照；变化后拒绝后页，已存页固定重读。

### 作者实际检查与保留失败

首次沙箱临时目录WinError5完整保留于first-pytest.txt；普通用户首轮14pass/3fail：
1个真实原型缺陷为review intake既有source_evidence单dict形状，已兼容单dict/列表；
另2个为独占夹具端点字段/native_unit导入层级错误，修正后对应HTTP/history两项实际通过。
后续23项通过，再补固定source/baseline血缘反例，26项全部通过、0跳过，耗时339.43秒，
记录于source-scope-results.xml/source-scope-pytest.txt。

26项之后只收紧一行业务动词排除，避免“分析候选Trace/对比候选数据”误走只读检索；
最后独占路由case的7条消息通过（1pass/25deselected，28.55秒）。**不能称最终后像26项同源通过**；
validation-bindings.json明确旧26绑定与新7消息绑定，最终后像仍交独立审查集中复验。

已实际覆盖缺表/空表/坏列、source变化、篡改、分页/身份/filter绑定、旧job/冻结job、
重开Store固定引用、source_workspace/baseline归属与预算、发布quality绑定、真实HTTP/CSRF、
助手真实窄调用、后续history脱敏及MemoryError传播。没有用生成产物或作者自报代替验收。
1000条合成候选的16条单页查询约2.07965秒、响应13173字节；主机同时有多会话开发，
只作为本地元数据局部成本，不外推真实Trace吞吐或内存收益。

### 未完成及责任

领航安排独立审查最终5target后像；A01/root合入公共app/assistant与契约登记、私有安装态集成。
C12/P01消费固定query/reference接口，不在此处接管业务执行或UI。真实业务效果仍由用户检查。
缺血缘/64读取限额的成员、本构建缺绑定、旧任务缺记录均显式未知，不补推。
本交付为暂存工程实现，未声称正式生产已接线；密封后停写，无自动后续任务。

