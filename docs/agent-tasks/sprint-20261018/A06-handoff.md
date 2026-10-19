# 聚势 A06 交接

## O04：跨帧和跨操作工作机会（暂存实现，待集成/原生验收）

按 A00 派发读取 AGENTS、implementation-v2 README/priority/O04、D12/D14、现 ledger，
核对实际 U02、M03、RS2 与正式 execute/reduce 保存链。未发现已有完成的 O04 三类检测器，
现 portfolio 不能替代；没有重写既有资源专项。最新业务范围只为丢帧和启动，
操作身份用于工作归属，不实现响应慢指标/端点。

实施设计和精确接口见 `outputs/sprint-20261018-a06/o04/design-and-hooks.md`。
所有业务源码仍只在该独占 outputs/staged 暂存；公共字段/构建/接线 patch 交 A00/A01，
没有改默认库、编译、发布、服务或用户数据。首次 A06 handoff 原不存在，本文件新建。

### 实现内容与真实生产接线设计

- 新 `unit_cross_frame_opportunities.{h,cpp}`：三个独立有界检测器、逐原生 call 准入、
  冻结语义引用、工作并集去重、缺口/反例/截断和已保存摘要归并。计算均在 C++。
- 最小真实输入沿既有 `optimization_evidence` / 冻结辅助资产，新增窄可选
  `cross_frame_observations` 三数组。source/Trace/clock/执行/操作/真实 call 身份取原生，
  外部输入只能是 caller-attested 语义，不变成已证因果或 ready/收益。
- 复用 `OptimizationEvidence` 的 source/hash/scope/thread 入口：只读方法提取暂存，
  原 S01 build/source-content/intent gate 和顺序不松动；bad_alloc 传播。
- 不改 WorkIdentityView 布局；仅借 composer 栈上 RawCallLookup，按准入 source_call
  直接读取原始 Function，拒异步/未闭合/裁切/错 source/错生命周期与缺真实操作。
- 纯 Python IO hint 在新冻结资产机械保存/恢复 section schema；旧资产不改 bytes/SHA，
  无 hint 明确 O04 not_recorded/unknown，不拖入正常，也不影响原分析。
- execute 阶段同写 analysis 和 receipt.payload；归并借已经完成 source/config/impl/单位
  核验的原始 resolved_value，不以裁剪的输出 receipt_index 补造 M03/机会正文。
- 共享预算复用 A01 统筹的窄 `unit_work_evidence_budget.h` typed out-token，
  不读 saved JSON mint 额度；不复制 Trace、不新增查询、不重建索引。

### 产物/接线/版本

- 独占实现、测试与公共文件暂存：`outputs/sprint-20261018-a06/o04/staged/`。
- 公共前像/窄 patch：`shared-preimages.json`、`shared-exact.patch`。
- 新附加输出 `cross-frame-opportunities/1`，输入扩展 `cross-frame-work-attestations/1`；
  原 native request/reduce、repair proposal 和 /1 运输协议保持原缺省行为。
- 新功能相关运输可选字段导致其新资产自身 SHA/bytes/evidence identity 变化；
  不修改旧冻结资产、原始首根因、计数或事实缓存版本，不更新冻结输出基线。

### 检查与剩余

已完成源码/契约/所有权审查及纯 IO/语法检查准备；原生真实运行严格等待 A00 集中构建窗口。
首轮纯 IO pytest 因 sandbox basetemp WinError 5 出现 5 个 setup E 及 session-finish 权限错误，
原收据 `io-attempt-1.json` 保留，不按断言失败或通过处理；同一普通账户的有界复核结果将另记。

待 A01 合入 public hook/数据文件注册/typed token 后，构建新候选，实际跑本任务独占原生测试和
typed probe，再由独立审查者验收并由 A00 更新原 ledger。当前不能登记 O04 implemented。
局部成本有显式 source/attestation/call 检查计数和内部界限；实际原生耗时尚未测量。
O05 同质正常/历史反证、S03 实施动作以及用户真实效果分别后续，不自派任务。

### O04 暂存封版补记

普通账户有界纯 IO 复核为 **5 passed / 0 failed / 0 error**（pytest 1.13s），
XML `outputs/sprint-20261018-a06/o04/io-normal-user.xml`；首轮 sandbox 错误保留。
正式原生测试 **30 项仅 collection**、0 实际 native 调用；C++ 只做格式化，未编译，
不能据此登记原生通过。最终文件哈希、公共前像和检查收据见本任务 `delivery.json`。

按 A00 核准，跨模块头只有 RawCallLookup、discover/reduce 和 typed reservation，
归一化临时行留在独占 CPP 内。公共 WorkIdentityView/analysis_unit_contract 布局不改。
共享 budget 头以 A04 的 H02 暂存为底，只补 project 出参；A01 统一合入，不能覆盖 H02。

source-local 缺测试执行 ID 的重复/队列仅 needs_evidence，不造执行 ID；跨操作过期仍需三条
原生 call/真实操作/同执行。现单线程 context 无法给未准入跨线程工作造身份，明确缺口。
全球归并取稳定 unit 身份前缀，缺失/超限的精确单位数不能证明时保留 null 和引用数量，
不依靠到达先后或把重复引用当多个影响单位。根因/计数/原人口不改。

当前源仍有外部会话 C++ 在途写入（A00 已告知），本任务不构建、不作正式 CAS，
也不重绑旧 104r2 为新能力证据。等待 A00/A01 源稳定窗口、公共接线、新候选实际运行和独立验收。

封版补充：新增“取消时间早于请求来源”的反例后，正式原生检查清单为 31 项，
此前 30 项 collection 收据保留。全局借用索引按 unit_id 排序准入而非完成先后；
重复检查不序列化大 summary。最后检查/物理 SHA 以 `delivery.json` 和 `seal-checks.json` 为准，
均仍是暂存交接，不代表实际原生调用已验收。

封存修订 2：初始 context 选择及逐 call 复核均要求原生 finding.source_id 与准入 source 完全一致；已有非空 side 也须一致。冲突仅记 native_finding_source_identity_conflict / native_finding_side_identity_conflict，不能借另一 source 的 context。旧封存快照保留在 superseded/pre-source-identity-guard；此 C++ 防护未执行原生验证，其他 5 项 IO / 31 项 collection 证据沿用且不冒充新增运行。


### O04 本轮接续实施设计（RG8 / A16 R1、R2）

已复核原认领及 U02/M03/G01 handoff，沿用 A00 已批准的私有暂存与公共精确 patch 边界，不修改公共产品文件。R1 改为按语义绑定自身上限准入；R2 在物理工作去重时，显式 successor 绑定优先于同一工作合成 parent，冲突仍 unknown，保留关系并集及稳定顺序。三调用链/分支/置换/重复矛盾加入真实 C++ 与原始 ftrace 测试。

RG8.P01/P02 仅复用既有 scenario_evidence 生命周期，不增第二套规则，不把 wake/run-end/submission 解释为 ready/终态/纯排队。P03/P06 未提供真实请求/目标生命周期、内容代次发射器、取消生效安全点、完整消费者与必要收尾事实：跨操作条目只保留 needs_evidence 候选，不声明过期成立、replacement_ref 或省时；将精确缺口交 U02/A11/A00。detector_revision 升 o04/2，输入与附加输出 schema 不变，冻结基线不改。

本轮计划在独占源码快照构建新候选并运行原始输入→正式 execute/save/reduce 路径，分别报告独占验证与公共生产接线，不能用旧 DLL/回退代替；不接续 O05/S03/R14。

### O04 revision 3：独审 R1 / R2 定点返工

仅在 `outputs/sprint-20261018-a06/o04/rev3/` 写入独占覆盖和新增检查。
输入基底来自 A00 重新核准的 A01 密封副本，SHA
`471d81635c6b6ba4af1d15dd930d0966766cd918f7909d6efbbed0966b43c243`。
原作者 rev2 CPP 及两份测试的当前物理文件已经漂移；原包与独审收据不覆盖，
漂移来源不归因、不采用；原 CPP 的观测快照/差异单独保留。
只读找到 superseded/rev2-reviewed 中两份旧测试后已按原 SHA 逐字节验证，
复制到 rev3 独占 tests 固定复用；不从漂移版本反推或放宽旧断言。

R1 按语义绑定上限准入且保留逐索引核验；R2 在同一物理工作槽位内区分
纯 parent 与真实 incoming，后者不被纯 parent 吞掉，矛盾 ready/前驱/起点
保留冲突未知。输入≤64时稳定借用排序后沿原128行展开边界准入；不改共享
预算、schema、公共接口、首根因、计数和取证范围。

新增独立 typed 反例与 8 项真实 raw ftrace/C ABI 输入反例；原31项断言不修改。
实际完成 Python AST、8项静态参数清单、CPP锚点/常量/固定前像/字节差异检查，
以及固定旧31 + 新8 共39项 pytest collection（0项执行、0项native调用）。
未构建、未执行原生或 typed probe，未测成本；纯IO未改，复用既有独立5pass。
待 A16独立复审、A01合入新候选后实际原生和成本验证。
不能据本次静态封存登记 O04 implemented。逐字节复用、覆盖和缺失输入见
`rev3/override-manifest.json`。封版后停写，不自行开展后续任务。


## O04：外部会话独占交付与停写（A00 所有权协调）

领航指出共用暂存与内部 rev3 在途，本外部会话已停止原 o04/staged、rev3、A01候选及公共产品写入，不回滚任何版本。最终独占交接为 outputs/sprint-20261018-a06/o04-external-final/handoff.md 与 delivery.json；142份源码/配置物理SHA、R1/R2/RG8改动、H02预算回传复用及空摘要hook均在该目录，按确切SHA独立取舍，不能借另一快照验收。

实际：最终跨帧CPP e7df9eb3476fe9aa1b801d84866ca35f8f4cff42697c4fb5d078a03587217c9a 已有O3对象编译记录，对象SHA 57f4170d83ffe646bf9cec43b383bd0218b0a93a19ebcd36d02672cf6e8bb05b 相符；首次整库链接缺H02重载而失败，最终构建在unit_population编译时按A00协调停止。没有新可用DLL、native execute/reduce或typed probe通过；44项测试只完成本修订AST准备检查，未实际运行，O-G至O-K未验收。

stop-proof.json：本会话两个Python进程及clang++子进程已停止，remaining_pids=[]；没有本会话后台编译/测试/定时或持续写入。公共execute→receipt→保存/归并接线、契约/UML合并、fresh candidate和独立验收均交A00/A01/A16。RP31.P03/P06的真实请求/目标代次、安全点、消费者全集与必要收尾仍交U02/A11补证；缺证投影unknown，无replacement_ref或省时。未接续O05/O06/R14。

当前工具目录没有跨聊天read_thread/send_message_to_thread，故交接通过本索引及独占目录供领航直接读取，不要求用户重复转发。
