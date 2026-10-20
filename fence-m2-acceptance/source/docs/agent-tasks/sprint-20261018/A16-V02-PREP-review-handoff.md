# A16 — V02-PREP 固定源码窄独审

## 裁决与版本

总体 **revise**。arena/实际注册拷贝/借用所有权/IO互斥和三个消费者静态子集 **accepted_staged**；未核准的验证时机变更与测试准入需返工。原生等价和性能 **needs_evidence**，等待V01/RS2与稳定源码新构建。

固定delivery SHA `3c6c5f9dc3fc9e34c5987b324ddcce1dc092dc8e15b810f4fceb34d20a661c8e`；
pre `356c397e2d416001e8243b9c4c5e69808ddb68769624ea2b2f945814bd05dc4b`；
CPP `7e2b1ddd38ba3eeb86de53f5903598930753c2efedd8663b23c44ea5d6b228b2`。
7 hunk +62/-18精确重建通过；4作者SHA核心/patch与6root指纹支持文件逐项核对，支持文件没有作者SHA，不伪造。root intake `e1870de32332f5a2057e93b4b0155bbb4b15a3f2186a9479c376cc2e3f64fb9e`；停止依据为root记载的用户明确停写，不制造作者writer-status。

## 静态可接收子集

单arena保留逐线程顺序、空线程、所有三元组/校验/原取消poll；累计乘3溢出有保护。实际 `trace_engine::register_states` 先复制进owned axes再发布，释放arena后Running共享持有StateSource，因此不是借用已释放列。Store由外层SourceSet.entry.owner保活，generation/port仍按原约定借用。

io_index以generation mutex保护，构造完成后才赋值，异常不发布半成品；真实消费者是主EvidencePacket、blocker-child、kernel_wait_context三处。两个states[4]门槛没有静态证据抹掉原IO事实：packet遇实际IO bounds而传nullptr仍保留本地index兜底；第三原io_scopes门槛不变。并发/构建取消恢复/blocker-child真实行为待新原生。

## 必须返工或决策

1. **V02-R1 revise，输入验证时机未批准**：作者A组明确把旧构造期坏filemap错误延迟至IO需求。官方Trace Streamer `perfsage_filemap` 导入读tid但range guard未查负tid；独审执行原SQL片段确返回负tid，通用Store/CompactRows/cache验证也不含原index身份谓词。仅证明静态官方适配/缓存可达风险，不声称完整官方入口、缓存或真实Trace原生回归已复现；原手造缺timestamp用例也不能替代这些证据。最小保守做法先仅合arena并保留原eager校验；要lazy则由A01/RS2对齐并提取复用原IoSourceIndex身份校验到统一事实准入，不复制第二规则或凭JSON授信，不改冻结基线消除失败。
2. **V02-R2 revise，测试native gate**：原runner第304行任意非空env（含`0`/`true`）都启编译，独审只执行精确条件已证实。改为严格显式`1`再准入。
3. **V02-R3 revise，测试TU绑定**：第262–267/311行优先任意同名product test未核SHA。独审运行原resolver在独占反例中确选了非密封测试。应要求测试SHA等于密封 `3e44a9d9…87611` 或固定用staged；实现TU则确只选staged或完全相等的integrated CPP，A/B/C确调用生产shared query/measure/investigate，不是标量替代。

## 实际检查、成本与剩余

独审 `review_checks.py` exit0；hash/patch/AST、原env表达式和原test resolver反例、一次合成SQLite原查询片段实际执行；前后源码/依赖指纹相同。没有运行作者广套件，没有C++构建/DLL/内核/服务/模型动作。检查成功揭示缺口不能计产品通过。

单arena仍有24B/row临时副本，原owned axes常驻不变；只减少打包vector分配，整体仍有O(线程) map/axes分配和O(行+线程)工作。begin/append/finish仅提案不纳入，不算去掉24B/row；真实USS/耗时/吞吐收益未验证。

V01/RS2后续新原生需覆盖IO构建取消失败重试/并发、官方输入与缓存、blocker-child、空源/溢出及全结果等价，再作同输入耗时/进程树USS。作者C组仅测已建generation的后续query取消，不能代替构建取消。真实业务用户验收。

产物 `outputs/sprint-20261018-a16/v02-prep-review/`，delivery path→SHA map；writer-status最后stopped同时绑定delivery与本handoff。只写独占范围，未改产品/作者/台账/旧密封，结束停写，不自派。
