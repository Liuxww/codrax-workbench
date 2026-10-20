# R12-IMAGE-IDENTITY-R3：原作者关闭R2独审剩余边界

只返修既有图像身份模块，不新增图片优化方向/研究或比较系统，交原DeepSeek会话。先读AGENTS、原任务书、R2与新独审。

固定作者 `outputs/external-cooperation/R12-IMAGE-IDENTITY-R2/delivery.json` SHA `bfad6f2d352341f8049bc1af87b5fd624a1e5fcf1f99e873b72240df19fbe89e`；独审 `outputs/external-cooperation/G02-IMAGE-IDENTITY-R2-REVIEW/delivery.json` SHA `006bffedaeee09c773bb4f8110ce58e404b593c5bf09b34f7e3d4fcbfa153143`，handoff SHA `06edf6c3b7f3a0d8863b85140ef5a3b746d36211843285e70dc035c2e977c288`。root核122项和stop双绑定，原66通过；新增30项24过6失败，其中3项staged证明缺陷、3项proposed-only grant缺陷，不能混称6项生产故障。

只写 `outputs/external-cooperation/R12-IMAGE-IDENTITY-R3/` 和 `docs/agent-tasks/sprint-20261018/A10-R12-IMAGE-IDENTITY-R3-handoff.md`。原作者各封版/独审、生产、RS2、台账及冻结预期只读；公共挂点交精确patch与前后SHA，由A01唯一合入。

1. **R2-F01关联冲突**：先按相关source-local ID收齐投影，再检查名称/形态。相同outer ID改名、相同parent ID缺name不能在候选过滤前被丢掉而仍bound/full；保冲突与歧义，补排列。保已经修好的完整outer→identity→JNI→measured直接父链、半开包含/错线程/缺结束/跨来源隔离。
2. **R2-F02来源证明**：source_id存在或默认继承不能证明来源域/生命周期关联。复用可信Store/源代次/已有线程所有权事实，不另造生命周期算法；物理同Store证明与保存JSON字段分清，缺证明保unknown/partial，不用邻近时间猜。原反例source_domain_verified=false仍source_complete=true需关闭。
3. **R2-F03预算提案及实际接线**：staged生产尚无host授权；proposed代码 admitted=true且summary_bytes=0仍构树5800B，zero/denied rows仍扫4行。先在handoff写精确typed grant、真实host额度来源及scan/build两阶段保持期，再落实私有模块和公共挂点patch交A00/A01；不能只交caller bool或永远默认拒绝的未调用函数。预付含双reuse/保留树/编码与重试回滚，零/拒绝不消耗相应扫描/构树额度。5696B只是样本，不能当通用上界；独立真实5800B反例保留。不新增总预算或挪用U02已占许可。

## A00对保存语义的最小边界

本轮只允许可选关联证据摘要 `java-image-decoder-identity/1`；`status=bound/partial` 描述关联，不证明因果、收益或内容身份。field_complete（字段证明）、source_complete（可信来源/阶段链绑定）、effective_input_identity_known（有效内容身份）分开；source_complete不表示Trace采集完整或内容已知。无肯定内容/版本证据仍effective_input_identity_known=false。

stage_chain/stage_edges只展示已证阶段；缺边不能填true。保存的budget诊断、source_domain_verified不构成宿主授权。新缺省/旧结果缺摘要保持not_recorded，旧ready/reason、target/reuse/BitmapFactory、proposal ID与首根因/计数不变；Python只保存/投影。精确字段闭集/单位/缺省与绑定规则版本先列在handoff，未证明字段不新增推断。A05后续比较四格逻辑仍不在本包，不能为metadata更改原proposal ID或比较结果。

保原66、24共同case旧字段、真实lexer→Function父链夹具、bind零分配和4096单次扫描。沿原断言补同ID改名/缺名/无来源证明与grant反例，实际私有O3/Werror正反例、同输入真实分配/局部耗时；保存/恢复/原生CABI/报告没跑继续needs_evidence。原checker两条弱stage字符串断言不代明确状态/边验证；冻结基线不改。不整库构建/旧DLL/Python求解/部署重启开报告。完整files、patch前后像、命令/失败/成本、delivery/handoff/stopped后停写，原独审者复验，不自派后续。
