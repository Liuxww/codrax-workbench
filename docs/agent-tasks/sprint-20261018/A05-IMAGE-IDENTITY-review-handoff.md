# A05：R12-IMAGE-IDENTITY 独立验收交接

任务ID：G02-IMAGE-IDENTITY-REVIEW。结论 **revise，未准入集成/发布**。固定作者delivery SHA256：37a05c8034df6d66deeec5d92d5d5fe9c85b0af77333f557c448a46f9b970dc9；56项文件、8项固定输入和作者stopped双SHA核符。A05没有参与本DeepSeek实现；此前S01/advisor及研究条件表不作为本实现通过依据。

本次只写 outputs/external-cooperation/G02-IMAGE-IDENTITY-REVIEW/ 与本文，不写共享A05-handoff、正式源码、RS2、原sealed、公共头/契约、ledger或冻结基线。完整逐项裁决/返工位置/证据见该目录review.md、review.json；实际检查见independent-checks.json、两个build收据、intake.json、patch-replay.json及fixture-sanity.json。

## 实际函数、接口与检查

现有frame_work_facts已有source-local id/parent_id、thread_id、B/E完整性与原始行引用。精确补丁使bind_decode复用已选measured row调用image_decode_identity::bind，decoder_target/reuse追加annotate，原advisor将change/refs落code_changes与solution_evidence_refs。原OptimizationEvidence构建/来源/线程代次/业务/源码内容门仍在；image-decoder-target-size-contract/1、image-decode-reuse-contract/1、bitmap-sampling-contract/1、repair-proposal/1不变。新增java-image-decoder-identity/1是拟落盘摘要，不是新L2资格合同；当前正式产品尚未应用本包。

独立重读固定Java/JNI正文并核SHA，核header callback→ID#→computeDensity→JNI→native output的控制流；pre-density与实际输出分开，src展示文本不当有效身份。8份patch独立重放上下文/后像通过，未向工作树应用。

私有副本四个O3/Wall/Wextra/Werror最小TU exe均成功编译并实际执行。独立24组共同消费者用例的既有字段全部新旧一致，覆盖target/reuse/BitmapFactory/无ID路径/拒绝合同/native preset取消；另有一次直接bind分配探针。汇总59项通过、7失败（其中1项是纯IO夹具检查），check_review_results.py退出1如实保留。作者479/65项不计入本轮。主/补充编译收据带实际命令、退出码、exe/stdoutSHA；初次审查夹具自身的类型/return/常量错误均保留、修正后重跑，不当作者缺陷。

## 必须返工

1. IMG-R1：identity.cpp:393–438过早置bound；outer区间不包含或measured不是JNI直接孩子仍声称完整阶段链。修完整链和局部观测状态，缺证不补，保持旧L2 ready/reason。
2. IMG-R2：identity.cpp:313–325/424–431只比较部分重复记录字段，完整性冲突或outer同名异区间未保留歧义。补相关字段核验及投影排列/线程source-local域反例。
3. IMG-R3：真实热bind测13次堆分配，4096行输入扫描8192行，不能宣称零分配/全次4096上限。host预留仍open；核全次扫描/字符串与容器/同时存活/摘要成本，纠正文档并将精确host接口交A00/A01，不能自改公共头或调高预算。
4. IMG-R4：产品待验夹具extra链与默认JNI/Decoding叠加，实际新增JNI为1.04→1.17，合同要求1.04→1.20，且doFrame未闭合。修独占原始B/E夹具及精确绑定；后续正式raw→Store/Function→consumer→保存读回不能拿手工Span替代。

source/lifecycle的私有恶意行探针仅列接口/producer不变量待证，不宣称真实Store已产生混源/混代次；既有外部scope/source/lifetime门不重复实现。取消本轮只验preset native抛出，非在飞/恢复。产品整库/CABI、正式保存读回、真实设备、host grant、USS/吞吐/收益均未验；不以未获准整库构建作为已完成。编译器继承现有TEMP环境，OS临时文件落点未单独审计。

返工文件为作者下一独占修订中的identity.cpp/.h、对应native与产品测试、consumer/注册patch及成本/交付说明；保留本次作者与审查封版，不覆盖旧sealed。当前A01候选3输入未写。只服务丢帧/启动，不准入F02四格/F03/RP30/RP31、R14或其他新模块；不改默认库/服务/真实应用、不打开报告、不发布、不自派下项。真实收益null。

本文与审查delivery写定后由writer-status.json记录delivery/handoff双SHA并stopped。交领航读取固定产物；本轮未发送其他聊天消息，未代写台账。

封版复核：作者delivery与56个文件仍全部原字节，私有模块副本匹配。审查期间派发README与ledger的只读摘要发生外部变化（README新增WAIT-HOST/IO-UNION链接），已重读说明并在final-integrity.json保留前后SHA；未据此替换固定作者输入，不声称共享台账全程停写。
