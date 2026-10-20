# A16 候选3 Fence 失败分类

任务 G02-CANDIDATE3-FENCE-TRIAGE。仅只读既有候选3原生执行产物；本任务0次native/0构建/0产品修改。
裁决：两项均为原始夹具缺少准入身份，导致冻结expected所声称分支不可达；现有证据未证明本轮产品回归，也不是环境失败。原8项6pass/2fail收据与原freeze/expected保留，不能改成8pass。
独立读取实际保存facts.psfacts v4（Store::save/load线格式），逐字节核FNV footer，再取typed functions与线程名：两份各16events/16lines、8完整B/E、0quality、0open；TID500=CompThread_500，2CommitLayers/2PresentFence/2Waiting全部真实存在。decoder没有漏掉这些点位。工具固定输入与实际work/source SHA相同。
每个CommitLayers仅H:CommitLayers rate:60，没有vsyncId。fence_chain.cpp::classify_marker:45需要CompThread_、精确CommitLayers形状和vsync>=0，故所有comp均不合格；perfsage_fence_application_range先comps.empty→status6，再谈连续性。unit_scopes.cpp:1072正确投影no_composition_markers。
连续例虽能从原始完整wait ends算出1.05至1.15的100ms算术差，但没有满足反向应用范围的合成身份，不能由此要求fence_reverse6301；跳号例20→22真实可见，但status5连续性分支仍以前述合格composition stream为前置，所以原expected continuity_break同样不可达。
fallback为[max(0,1.02-3*16.666667),1.16)，排除0.90–0.95的6301，找到1.10–1.14的6302/40ms。实际frame_search_status=found、kind=long_frame、window_status=analyzed，关联unresolved、解释覆盖null/insufficient；缺身份未成为正常或无丢帧。
契约1330明确vsyncId身份必需、rate可选；1496应用帧为主/无链用原查找；1504只状态0替换范围。用户恢复应用侧策略不等于无身份也要求Fence逆链，更不授权猜最近链。
这里只有一个CompThread500，持久lifecycle为incarnation1/first_observed_event/end未知；不存在sched退出/重生或第二CompThread。名称generation实际测试的是Fence serial，不能宣称已覆盖线程代次或跨线程保护。
原用例作者DeepSeek负责新独立修订夹具：完整H:CommitLayers rate:60 vsyncId:6301/6302和原完整Fence嵌套；一份20→21、一份只改21→22。保留旧无vsync输入作为缺身份fallback反例；不覆盖旧freeze/expected。具体预测仅为待验证，不是本轮通过证据。A16独立验，A01仅在新真实原生反例证明产品缺陷时改C++。
原harness::check_present_fence_gap_input_oracle仅核raw wait端点算术和serial，未核composition准入，故其通过不能替代真实原生链路。
限制：本裁决不证明缺vsync输入自动呈现异常inventory已完整保留，也不把wait-return视实际硬件signal时刻；不从这两份不足夹具推出所有Fence正确。确切函数/字段/输入SHA与最小返工在findings.json、saved-evidence.json。
原installed candidate1/attempt3 seal未改。无新原始Trace、无改源码/冻结基线/服务/默认库/用户数据。已密封停写。
