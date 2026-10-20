# A16：R12-ART-GC 独立验收交接

交领航A00。用户已明确授权本会话切换执行其指派范围；审查者核绘制未参与DeepSeek实现。

固定作者 `outputs/external-cooperation/R12-ART-GC/delivery.json` SHA256：
`01d58c85387c0ce7d30c8f9f73844a60e4c43df3b4ca9f364237481a251351e1`。
53项逐SHA、8个固定输入及writer stopped双SHA均吻合；9个patch独立重建后像全部吻合。
仅验固定RG7准入RP28.P01/P02，不扩P03/P04/P05、JIT、当前A01候选3或产品整库。

总体裁决 **revise**，主报告 `outputs/external-cooperation/G02-ART-GC-REVIEW/review.md`，
结构化裁决 `review.json`，实际原生与资源收据 `native-results.json` / `supplement-results.json`。

## 独立实际执行

自写原生用例、冻结私有源/头：5次O3/Wall/Wextra/Werror最小TU构建，9次执行exit0。
29个不同契约检查（3次重复不计新用例），后像21项满足、8项暴露问题；exit0只是探针完成，
不是所有契约通过。原机制核完整编译；名字前像和生产暂停追加块逐字提取，局部生产结构
直接使用暂存头。不是完整EvidencePacket/判定/保存链运行，未运行作者exe或作者构建脚本。

已通过局部：等待30与执行12共存，旧纯等待/纯执行保持；墙钟100/暂停10/NON_STW90
分轴，嵌套暂停取并集，单外层无W、缺覆盖、缺配对、假父、输入限额与取消行为。
另外6项实际父链检查通过（闭合同线程祖先/同时间无祖先/外线程/未闭合/越界/深度前沿）；
原始解析与线程生命周期、10%门槛实际准入及最终计数仍未验，不以装配行替代全链。

同核输入各重复20000次、每变体3轮：前像中位134819200ns，后像188296700ns；
进程峰值约6.2–6.4MB。样本小且有预期输出增量，不外推产品性能/4000份吞吐或业务收益。

## 最小返工

1. **F01/P1**：PrettyCause实际字面为SystemWeakHolder，作者用AddRemoveSystemWeakHolder。
   原生确认真实名称漏识别、枚举后缀伪名称被接受。按固定返回字面重核完整闭集。
2. **F02/P1**：新大小写敏感表删掉旧icase已支持名字；3个独立旧正例由1变-1。
   保留旧拼写集合，把新增发射扩展与兼容路径分开，补真实生产输出对照。
3. **F03/P1**：生产覆盖默认全true，未绑定肯定的流完整性/丢失/来源代次证据。
   默认结构+观察器已确认错误给known total；未知保持null，不能用调度覆盖代替采集覆盖。
4. **F04/P1**：两个GC外层只有第一段有W时仍完整输出total10/NON_STW190。
   逐collection保留W与unknown后再归并，不能用一个GC的W替另一个填零。
5. **F05/P2**：其他pause cause在生产gc_label<0门禁被丢弃，精确块原生得到0行；
   直接观察器的excluded-cause正例不能覆盖生产。保留独立排除证据，不新增执行/STW归因。

**E01 needs_evidence**：真实原始B/E+调度→EvidencePacket→project_frame→保存/恢复、
旧首因/顺序/计数、三入口、生命周期与冻结输出尚未运行；作者语法检查不构成通过。
**E02 needs_evidence**：4096在观察器消费时才截断，生产列先收集、project再复制；
需绑定既有宿主条目/字节预算和取消/截断保存行为，并对齐新增schema/字段/限额契约。
禁止为补证扩大预算、覆盖默认库、改冻结基线或借Python回退。

## 边界与封版

只写 `outputs/external-cooperation/G02-ART-GC-REVIEW/` 和本handoff。
公共源、原作者、原ledger、冻结baseline、当前候选输入全只读；未产品整库构建、默认DLL、
服务、部署、发布、报告打开或真实私有Trace访问。作者53制品与delivery复核不变。

delivery.json使用完整仓库相对files→小写SHA256字典，包含本handoff；writer-status.json
最后写stopped并绑定最终delivery和本handoff双SHA。封版后停写，不自派返工或后续任务。
消息工具当前不可用，按任务书固定路径交领航，未声称已收到确认。公共整合与后续新候选
实际原生验收仍归A00/A01，不能由本局部通过关闭整个R12/R13。
