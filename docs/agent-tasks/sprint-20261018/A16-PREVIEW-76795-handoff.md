# PREVIEW-76795-AUDIT

2026-10-19 独立只读审查完成。不是产品修复/新库验收；未重跑真实Trace、未构建、未改产品/冻结基线/服务。只写独占`outputs/preview-76795-20261019/independent-preparation/`和本交接。

## 实际证据和缺陷

输入为已封5b84真实控制器重放的analysis SHA `5119737f71feac9f0845745b22ca3ed573e0ae35766941725fc5c063a3800f8a`、报告SHA `e9550deb64817ce6c67ec97d1d2239fcafb93f103d156a5138fa7fbc043d1eda`。原SLEEP独审70件密封包保持不动。

1. **P1：阻塞线程调度上下文未进入缩略图。** `native/unit_investigation.cpp::frame_preview`（1073）只遍历participants；普通帧调用方（2521–2531、2597）仅放main59566和joint render59891。保存的top_blocker59843实际child有Running6.643ms/Runnable26.209ms/Sleep0/unknown0和scheduler_transitions，但native预览没有59843轨道。报告`_marked_sleep_wakeup_chain`（134）只能新增31个wakeup点，不能还原状态。该子结果是归因选中范围，不等同整个128ms上下文；更宽上下文若有Sleep必须由C++提供真实state行，Python不得补齐或按差值制造Sleep。其他已实际投影的60595/60555/453也不在当前预览，按同一有界依赖参与者组合点处理，不新建分析算法。
2. **P2：关系没有绑定事件。** adapter约264写source_thread/target_thread及同一唤醒时间，不带source_event_id/target_event_id。JS`windowView`约310用不存在的ID查eventAnchors后回退线程标题anchor；wakeup_chain又在约284隐藏source wakeup点，所以59843空轨道仍有线。实际公共renderer执行的两条SVG分别29.814/121.020ms，source y216、target y45均generic anchor。主线程state在第一行，因此当前target回退只比其实际state中心差约1px；不能声称本例有大幅y漂移，也不能认为线程标题就是已解析阻塞证据。函数/其他轨道布局下应绑定实际事件，缺失则明确unresolved。
3. **P2：抽样漏掉两个已观测等待端点。** native预览180均匀状态取样，没有优先保留关系/结论事实。原observed_event_count234、emitted207、truncated=true；报告31条唤醒中29条能在主线程采样Sleep找到结束点，`sleep-relation:4:0`（45.030ms）和`:23:0`（95.786ms）找不到。不能把截断未知补成Sleep；有额度时应在C++有界抽样前保留重要端点，其余上下文有界保留。
4. **P2：已有标记未保证可见。** JS约280的outlineEvidence在普通wakeup_chain时恒false。91个标记都找到事件，29个main Sleep事件有mark，但窄事件无文字、无彩色边框，用户看不到位置。需要窄事件也可见的编号边框/短刻线；不能整条父轨道都染成根因。

`majorRelations`每线程对分组后最多2项，因此原31关系实际绘2箭头；这是既有有界展示策略，本身不等于错误或漏因。保留members/计数与真实事件端点即可，不要求无界绘制31条。唤醒箭头语义是**等待结束/唤醒时刻**，不能为“指向阻塞”擅自改成等待开始；应同时标出等待区间和末端，锁归属仍需明确owner证据。

## 生产方/消费者与责任

- C++作者A01：`native/unit_investigation.cpp::frame_preview`及其participants装配，选真实同源线程、实际state范围、重要端点优先与既有预算/取消/截断。事实计算不迁回Python。
- 报告作者root：`legacy_report_adapter.py::_marked_sleep_wakeup_chain`绑定已有事件、只投影状态/关系和缺口；`native_preview_projection.py::preview_window`如有新字段只做ns→ms/原ID透传。
- 报告JS作者root：`static/frame_trace_evidence.js::windowView/majorRelations`显示实际event anchor和窄证据标记；缺事实不制造因果。
- A16独审：新增候选固定后实际native→保存→正式报告→公共JS端点/标记验证。此阶段没有新字段版本或ABI已合入；建议在已有preview/1增量携带事件ID/标记信息，若改合同由root核准，不自改架构。

## 已执行检查与冻结断言

`audit_saved.py`真正读取原结果及报告，输出`saved-audit.json`；`node audit_render.cjs`真正执行当前公共`PerfSageFrameTraceEvidence.render`，输出`actual-js-review.json`（不做DOM/浏览器视觉宣称）。实际命令在独占目录可复现；未将完整真实Trace/配置/报告复制进交付。

`frozen-assertions.json`冻结9项后续验收：真实76795子线程状态上下文、具体event wake末端、缺端点未知、>180重要端点保留、零函数有状态、缺状态不造Sleep、窄证据可见、分组/同源/时钟/身份、预算取消。它是修复前期望，**不是新库通过结果**。原计数/范围/优先/10%阈值/取证/预算不变。

## 未完成/等待

等待作者实现有界预览补强与报告接线，再由独审跑固定新库/保存/报告/JS及局部成本。当前已证实产品展示缺陷，需要修复；不改变SLEEP根因修复先前accepted裁决。没有重跑4000Trace、全库构建、部署/重启/默认库或打开报告。本轮完成停写，完整SHA见独占delivery/writer-status。

密封时检测到报告owner同步修改adapter：审查时SHA为`9fbff0ae…`，密封时`07f049be…`；首次guard拒绝保留在`source-drift-at-seal.json`。本裁决绑定原保存输入及审查前像，不宣称新adapter已验证；另外3文件SHA未变。未覆盖其他会话修改，也未为赶封版重跑或扩大验收。

## PREVIEW-76795-INDEPENDENT 最终新候选验收

2026-10-19：**R4范围内独立验收 accepted，完成停写。** 前一审查原handoff逐字节保留在`independent-final/audit-handoff-before-final.md`，SHA仍`a1d5bd8c…`，本节按root要求追加，历史审查/首次失败不覆盖。

### 固定实际产物及接线

- 最终DLL：`outputs/preview-76795-20261019/author-native-r4/candidate/perfsage-preview-76795.dll` SHA `067adaed522fc671c30ab3638588f84d0886ebc6ac3c2e72e3251c0cce36ac8e`；sidecar `d9082eca61ab72bd9e48e6c783b5aedbe74286704502ee738213f04e855eb107`；143源逐SHA前后核符。未用5b84或rev3替代最终新库。
- 精确真实路径：`_request→native_unit.execute(CABI)→C++frame_preview→_save_outcome/_load_outcome→trace_result/write_result/read_result→render_saved_chunks→公共PerfSageFrameTraceEvidence.render`。Python没有补状态或求解规则。新preview字段仍是原`native-frame-preview-facts/1`的可选增量，已有有界64relation/180state及取消保留；报告ranges仅描述已保存取证子区间。
- JS固定 SHA `792e2fba58c11e5d588486bb9d3ca312abde293b3ad3c162c86b3b940b8b6f00`；正式真实报告内嵌同字节JS，未用源码版替报告旧资源冒充通过。

### 实际执行与结果

1. rev3实际CABI6种合成输入已覆盖无函数D、Running、缺状态Unknown、非top、多于180状态、五态混合；前4例除preview外根因/范围/状态/计数/节点预算与5b84逐值一致。rev3不是最终候选，结果明确保留为分阶段证据。
2. R4最终实际执行2份相同合成输入（多于180状态、无函数五态）。多状态样本确实来自067a新CABI，首次比较失败后保存其真实outcome并复用完成后续checkpoint/report，未重复解析；另1例真正执行新CABI。两份均严格保存/回读及正式报告通过；180cap、真实blocked结束端点、实际五态、无函数不造slice均通过。直接CABI预置取消flag实际code5，不用Python提前取消冒充。
3. JS公共renderer8组独立反例通过：真实ID/唤醒末端几何、未知不落标题、错线程不命中、窄框可见、只框因果ranges、关系分组、零宽唤醒点可见、普通function不能冒充阻塞state。首次最后一项真实失败交root窄修，原失败保留，不改断言消绿。
4. 生产`project_window_preview`及`window_chain_projection.chart`的ranges随origin合成平移及不改原输入3项通过。没有宣称全部窗口/启动浏览器视觉通过。
5. Root唯一执行真实同输入R4重放，本独审只读新结果/报告：2findings、metric/coverage/人口、76795原范围/五态/未知、全部原hypotheses/primary/sleep调查/节点预算逐值同5b84。新增完整128ms Cookie59843上下文含Running/Runnable/Sleep/Unknown；known114.998ms、unknown13.002ms明确缺口，180state仍截断。原选中归因范围26.209ms保持，不把全窗Sleep或未知当因果。
6. rev3暴露DFS深层抢64额度导致31→7关系真实回归，R4已修，独审证明原31条wake证据ID全部恢复；新report31关系保留有界绘2组箭头。真正执行正式报告嵌入的公共JS，两箭头45.030/121.020ms source为实际CookieRunning轨道y215，target实际mainSleep结束y44，无标题y45回退。所有31target已解析为真实Sleep末端；source为真实Running或已有唤醒点。
7. 因180state抽样，图上可见的Runnable因果ranges并集22.792ms，**不伪称图中展示全26.209ms**；结论26.209ms来自完整原分析，缩略图仍有truncated提示。未把整个宽窗state染成根因。原完整结论及计数不改。

### 首次失败和比较口径

`failure-classification.json`逐项保留：mixed夹具误删mainwake→85msUnknown（产品正确）；JS坐标数组下标错误；普通function误锚真实产品缺陷；R4比较的2个执行身份标签差异；复用outcome时新randomattempt被checkpoint正确拒绝。后者恢复真实echo attempt后通过严格完整性检查；仅比较时忽略`analysis_policy._native_execution.{analysis_fingerprint,unit_identity}`，不忽略任何业务字段/预算，不改保存校验。所有旧driver/原outcome/首次JS结果保留。

实际命令为本独占目录`run_native.py`、`run_mixed_r2.py`、`check_candidate_final.py/v2.py/v3.py`（最终使用上述精确DLL/SHA/sidecar参数）、`check_js.cjs`、`check_composition.py`、`review_real_final.py --receipt outputs/preview-76795-20261019/real-replay-2/replay-result.json --library-sha 067a…`及`node check_real_render.cjs`。完整参数/绑定/产物SHA在driver和最终delivery，不将作者通过收据当独验。

### 实际局部成本与限制

最终2份样本保存/报告过程2.252s，45次20ms进程树采样无缺口，峰USS51,474,432B/RSS70,430,720B；其中一份复用本轮真实R4outcome，因此不是2份冷解析吞吐。另1份实际native耗时0.0865s。前rev3原生各样本0.043–0.084s为局部观测，不当严格性能A/B。

Root真实控制器R4重放15.898s、峰USS209,002,496B/RSS229,081,088B、无采样缺口；输入/环境/缓存未做受控A/B，不能据此前49.6s宣称提速。相对5b84保存结果analysis7,630,888→7,797,231B，报告950,328→707,625B；新增有界上下文没有扩大原分析人口。没有4000份外推或无成本承诺。

剩余：LinuxSO、全仓回归、真实浏览器视觉/用户业务效果均未在本次独验执行；用户人工验证。无阻止该候选人工验证的范围内已知缺陷。部署/默认切换/服务重启归root，本独审未执行。最终files/delivery/writer-status另密封在`outputs/preview-76795-20261019/independent-final/`；作者与独审分离，本轮完成停写，不自派后续。

最终报告小边界追加：root将source state锚限定为已保存Running并允许其末端等于wake；无KnownRunning则保留真实wake点，不选随后Sleep/Unknown。本独审另外实际执行`check_source_boundary.py`两份独立包络，验证Running末端→随后Sleep不误绑、全Unknown仍未知且绑定实际wake点；并对真实76795新adapter投影证明全部31source/target IDs/时间/证据ID与前报告逐值相同。最终adapter SHA `e630718e05e1dc3db9475832d46f70afb48a536105eb484107ac17e185f8ec24`。Root仅从已保存R4analysis生成`real-replay-2/report-projection-r2.html`（未重跑Trace/改旧报告），最终报告SHA `6d877da9a1d8690275023d67d5277abd24bac8927faa66b4160c6a1f9207b8fa`；独审再次实际执行其内嵌精确792eJS，31关系/两分组箭头真实event几何全部通过，见`real-render-r2-results.json`。此前各执行绑定和首次失败继续保留，不将报告小修宣称为重新原生执行。

### 最终源边界例外：固定候选通过，当前并行源码未验、不得据此部署

R4真实原生执行前后143源guard均通过；最后密封时另一个在途会话修改`native/fact_store.cpp`、`fact_store.h`、`unit_sources.cpp`，首次seal因真实漂移拒绝，逐差异保留`source-drift-at-final-seal.json`，未覆盖或重新构建。Root随后明确授权**只按固定067a DLL及其实际构建143源闭包密封accepted**；当前新漂移3source不在本通过范围，不能声称当前工作树已验证。最终delivery另记密封当时三文件SHA；报告e630/JS792e/r2报告仍固定通过。Root尚未部署，原5b84服务保持，待其确认并行归属后决定部署。本独审无当前新源码验收/自动部署权限，不等待用户答复来篡改固定候选的真实验收结果。
