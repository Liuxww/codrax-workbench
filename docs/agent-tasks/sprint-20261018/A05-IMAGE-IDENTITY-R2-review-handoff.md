# A05：G02-IMAGE-IDENTITY-R2-REVIEW 独立复验交接

这是已完成R2的实际独验，不是重复返修指令。结论 **revise，未准入整包集成/发布**。A05是原独审者、未参与开发。固定R2 delivery SHA bfad6f2d352341f8049bc1af87b5fd624a1e5fcf1f99e873b72240df19fbe89e；作者handoff SHA58b98a6cafb7d8ccc20655e057a61b53346dbf2575167ce961879ef08228a215；93个files与stopped双绑核符。原独审153024d95d53cc5e81555e199ff4a4917512b9b7cf4ed30b9e6a41ee4807d068和A00 intake 0a9731cbcf5b85d7b06dbd5412d284dea25e0684cd2ccc5e642dee514fef1918已核。

只写 outputs/external-cooperation/G02-IMAGE-IDENTITY-R2-REVIEW/ 与本文，其他正式源/共享handoff/公共头/ledger/冻结预期、原R1/R2及原独审sealed只读。原生构建TMP/TEMP也在本目录；未执行作者exe、旧DLL、默认库或整库构建，不部署/重启/开报告。

## 实际检查与已证范围

私有固定副本9个O3/Wall/Wextra/Werror最小TU全部编译、运行退出0。真实命令、退出码、exe/stdout SHA见本目录independent/supplemental/edge/raw/cost/proposal的*-build.json。原R1原断言原字节重放66过/0失败，包含原59过/7失败边界；对换token后的弱字符串断言另补显式partial/stage_edges。新增check_additional.py共24过/6失败，实际退出1，失败保留。作者422项没有计为独验。24组old/new准备路径的原有ready/reason/change/refs逐字段相等。旧target/reuse/BitmapFactory、无ID旧成功、拒绝合同/native preset取消保持。

IMG-R4这次实际走native/trace_lexer.cpp::perfsage_extract_ftrace_alloc，生成真实PerfSageFunctionInterval/parent_index，再用测试专用Value投影进入真实prepare_image_change、bind/annotate；Python仅由真实wrapper/helper发射原始事件，不解析B/E。single原生5 Function、1 JNI精确1.01–1.17；reuse原生9 Function、2 JNI精确1.01–1.08/1.09–1.17，父链全真；无ID保留旧成功；未闭合raw原生marker_status=2且无Function。原raw成功三路既有字段也等值。这不是正式Store/frame_work_facts或CABI/save/report。

## 逐项裁决

- IMG-R1：accepted（限已测修正）。原outer区间、measured直接父反例现在partial，完整链/重入正确；不据此批准来源缺证链。
- IMG-R2：revise。虽然完整性/时间/父/source_lines冲突及顺序已改善，outer同id改名、parent同id缺name仍被筛掉并bound/full-chain（R2-F01）。先按关联id核完整投影，再作名称/形态判断；不能以“有界扫描残余”关闭原裁决。
- 来源证明：revise/接口待对齐（R2-F02）。root source_id缺失仍bound且source_domain_verified=false；未声明来源的nested直接继承root。缺证明应unknown/partial或由既有source/sha/execution/lifecycle产生可信窄view。此为API防御反例，不宣称当前Store已产出混源行，不复制线程代次规则。
- IMG-R3.bind/scan：accepted（局部）。独立首次/热bind均0分配，4096行一次扫描4096；原13次分配问题已修。加载期一次性成本未消失，不能当host授权。
- IMG-R3.host：revise/proposed-only（R2-F03）。staged仍无真实grant；独立重放4份proposed patch并构建后，summary_bytes=0/admitted=true仍构树写摘要；rows=0或admitted=false仍扫4行。必须构树/扫描前准入，真实扣减/释放/重试/双reuse额度由A00/A01对齐，不是静态cap或caller布尔自授。
- IMG-R4：accepted（限原生raw fixture及所述桥）。正式整库CABI/保存读回/报告仍needs_evidence。

独立成本：首次bind 0次/0B/0驻留；complete annotate 83次/7032B累计/5800B驻留，释放后0。main前103次含运行库/测试/预热，不称模块独占成本；作者5696B是样本，不是通用上界，差异不直接证明其样本造假。尚未含序列化、归并、双reuse、分配器、页提交/USS。

## 接口、版本与最小合入建议

旧三L2合同、repair-proposal/1、ABI和旧proposal ID公式没有在本包修改；但是实际规范proposalId/首根因计数/SourceSnapshotVerifier/advisor/save/recovery/report并未动态验收，不能由24个准备用例代替。Status::partial、stage_chain换token、stage_edges、source_domain/isolation/scan预算字段与其per-observation comparability需要A00精确批准；grammar/1不是绑定策略修订。只准对已审字段路径做比较归一化，不整棵删证据、不改冻结预期。

建议保留本次已证IMG-R1/R4及零分配/单次遍历修正，先以新独占修订关闭冲突/来源缺口并统一host预缴seam；A00/A01决定existing envelope、拒绝发生点、两份reuse、释放/恢复及新字段版本，再组织下一批正式验收。当前候选输入不写；无新合同/L2/F02四格/F03/RP30/RP31或R14扩展。收益null，release_approved=false。

完整裁决/返工位置/最小合入建议见本目录review.md、review.json；原断言与新反例分别见independent-checks.json、additional-checks.json；9份staged patch和4份proposed patch独立重放收据在目录内。

审查者首次intake序列化用了未定义fixed_paths变量，已在intake中保留，未改输入或产生测试假通过；所有原生构建实际成功。产品整库、真实Store桥、正式CABI/保存报告、host debit/release/retry、在飞取消/真实设备/USS/吞吐/收益未验。

完成后files/delivery与writer-status双SHA封版停写；不自派下项。已获本任务跨会话回报授权，但当前可调用工具无send_message_to_thread，未伪称发送；请A00按固定封版路径读取本次实际复验结果。

封版核对：R2作者93项、原R1独审delivery与A00固定intake仍逐字节核符；9个实际exe与构建收据匹配。审查期间仅只读ledger摘要发生外部推进，前后SHA保留在final-integrity.json；未用它替换固定R2输入，也未代写台账。
