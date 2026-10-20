# G02外部VERSION/PLATFORM用例包独立接收审查

任务ID：G02-EXTERNAL-CASES-REVIEW。按A00派发由A01审查，与外部两作者分离；只写本handoff和outputs/sprint-20261018-a16/external-cases-review/。作者两个tests独占目录、输出、manifest、产品、冻结基线和ledger均未写。

固定VERSION delivery36d6005149db7cd73acf94091f85c6ea3a0e4ea50e7bf6f9c5f6517ed164c158，PLATFORM deliveryff8dbbabfa32f5f2db011b3553727dba7a0b39476672ef4d87cacb38c8f73423。57/28项实物SHA再次核对全符；用户sealed/stopped确认是人类证据，不伪造作者stop文件。按任务书精确仓库tests/g02_external_version和platform路径核收，旧generic扫描失败不被掩盖或大范围放宽。

## 结论

两个包整体revise；独立合成输入、原计数oracle、原始Trace/直接事实/保存投影的类别边界及部分正式入口accepted_staged保留，不删除旧成果。11版本+24平台逐项矩阵和8个精确finding在review.json，完整依据review.md/static-evidence.json。

VERSION-R1：七条操作trace域[0.09,0.2)s与raw5s帧不交，操作正例无效/负例可空通过。
VERSION-R2：V07没有缺测样本且assert value全非null，不能证明unknown不可比/基线0真实数值边界。
VERSION-R3：V08三操作未送正式create_run/scope接口，实际manifest local_scopes=[]，无法区分单来源缺操作和全缺。
VERSION-R4：旧23产品源冻结先于candidate bind，当前有效但无未来新合并候选显式批准重绑定路径，不能靠ignore guard。
VERSION-E1：checkpoint-only reduce删除raw后重放代码与随后完整facade resume输入前提冲突，列needs_evidence，未以静态假说判产品bug。

PLATFORM-R1：_execute返回完整native-analysis-unit-result/1封套，三消费者当analysis正文传trace_result/mode_result，18native请求成功后仍会早期拒绝。实际调用生产projection validator重现缺计算字段拒绝，明确只是结构合同检查、没有伪造native成功。
PLATFORM-R2：Fence generation期望3gap键不产出；half-open case bool与6203int比较必败；focus resolution_statuses不产出且0startup列表不能表示unmatched候选。补窄已保存字段读取，不改产品规则或降低期望。
PLATFORM-R3：CLI只动态核部分native元数据，未核root完整候选/必要Python报告consumer和delivery/corpus/expectation闭包；未来必须显式绑定，不新增跳guard flag。missing-main-thread独立负例、原frame范围/id保留亦待补证。

## 实际执行

VERSION20个原测试函数/原断言全部通过；仅scratch函数参数指向本审查新路径，原pytest scratch fixture会写作者输出所以不执行它。source23/baseline8/sealed7守卫有效，真实formal create_run4来源target2 baseline2；8native组仍0执行。
PLATFORM原15harness先13pass/2TemporaryDirectory WinError5，保platform-harness-checks原件；normal-user只重跑同两helper、新本目录temp2通过（15generatedinputs、18request assembly），不改ACL/fixture/断言。5原submission/validation函数实际通过，原CLI限定作者输出，故不放宽OUTPUT_ROOT也不冒称CLI已运行；只是窄函数真实调用。提交identity仍显式stub，非原生计算。19native/projection仍0执行。

两次执行作者文件before/after无漂移，native端口尝试0；原生构建/加载/执行0，无旧DLL、Python分析回退或真实Trace，无服务/ACL/外部应用动作。计数通过不等于8/19原生验收；性能未测。不因本审查加大包测试，交原owner精确返工后由统一新候选独立执行。领航负责后续，不自派。

产物：review.md、review.json、static-evidence.json、version-input-checks.json、platform-harness-checks.json、platform-two-IO-retry.json、platform-entry-checks.json、projection-envelope-contract-check.json及作者/生产输入path→SHA guards。delivery.json密封本handoff和全部主证据；writer-status最后stopped并绑定final delivery/handoff双SHA。完成后停写。
