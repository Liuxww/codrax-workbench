# R12-ART-GC-R2：原作者关闭 GC 名字与覆盖缺陷

交原 DeepSeek GC 会话接续。模块内部设计、开发和补证均由原作者完成，领航核准接口并统一集成。
只服务丢帧/应用启动，不扩展 JIT、跨线程 GC 责任归因或其他未准入研究。

## 固定输入、所有权

- 原作者 `outputs/external-cooperation/R12-ART-GC/delivery.json` SHA
  `01d58c85387c0ce7d30c8f9f73844a60e4c43df3b4ca9f364237481a251351e1`，保留53项原密封文件。
- 独立裁决 `outputs/external-cooperation/G02-ART-GC-REVIEW/delivery.json` SHA
  `225f4de1c377b6afafb0ca7748a6502f0053c35a6432d230e3f7af21839c5e73`；
  独立交接 `docs/agent-tasks/sprint-20261018/A16-ART-GC-review-handoff.md` SHA
  `7a725150fbf7b4049e4d4608c1313b36208b9a07b56882351b5ff862cb48cfe2`。
  详细最小反例、实际命令和字段见该包 review.md/review.json/native-results.json/supplement-results.json。
  Root已实际核133个制品及双SHA停写。29个独立契约检查中21符合、8暴露问题；整包为revise。

仅写 `outputs/external-cooperation/R12-ART-GC/rev2/` 与
`docs/agent-tasks/sprint-20261018/A11-R12-ART-GC-R2-handoff.md`。
原固定后像作为基底，保留已通过的执行/等待共存修复及旧纯执行/纯等待。
正式源码、原作者封版、独审、公共头、RS2、原台账和冻结基线全部只读。
公共接线交精确delta/前后SHA，A01唯一合入。此返修不是当前候选3的前置。

## 必须返修与补证

1. **F01/P1 字面名称**：PrettyCause实际输出是 `SystemWeakHolder`，不是枚举后缀
   `AddRemoveSystemWeakHolder`。沿原固定公开源码核返回字面闭集，真实名称应识别、伪名称应拒绝。
2. **F02/P1 旧名字兼容**：新大小写敏感表丢掉旧icase支持，三个旧正例从命中变拒绝。
   保留旧已支持集合，将新增发射扩展与旧路径兼容分别验证，不能改旧冻结预期消除失败。
3. **F03/P1 采集完整性**：生产覆盖标志默认全true，未绑定肯定的流完整性、丢失及来源代次证据。
   缺证明时总量为null，不从调度覆盖或结构默认值推断采集完整；明确真实生产方和消费者。
4. **F04/P1 多collection覆盖**：两个GC外层仅第一段有W仍输出total10/NON_STW190，
   相当于把第二段未知填0。逐collection保存已观测暂停与未知，再按合法身份聚合；
   一个collection的证据不能替另一个证明完整，已观测下界与完整总量分开。
5. **F05/P2 排除证据**：其他pause cause被生产 `gc_label<0` 门丢弃。
   直接观察器excluded正例不能证明生产已保留排除项；落实实际生产接线，
   仅保存独立排除证据，不把其他cause新增为GC执行/STW归因。
6. **E01 实际链路**：补合法原始B/E+调度→EvidencePacket→project_frame→保存恢复的精确接线与测试。
   保首根因/顺序/计数、三入口共用、线程生命周期和10%门槛；手造最终摘要不能代替该链。
7. **E02 宿主预算**：观察器4096截断发生在生产先收集、project再复制之后。
   模块作者设计既有typed条目/字节授权、取消与保留副本的真实边界，未获授权不分配新增树。
   提精确签名给A00/A01核准；不抬预算、不从保存JSON授权、不用静态cap冒充字节证明。

先在独占handoff写简短实际函数/字段/单位/异常和局部设计，再完成实现及精确接线后统一测试。
保留GC墙钟/实际Running/等待/STW/NON_STW独立语义；未知不正常、不反证。
不能为取得通过而删除已支持机制、缩小原取证范围或恢复Python求解。

## 验收与密封

允许独占冻结副本内最小O3/Werror TU真实编译执行，禁止产品整库/默认旧DLL/部署服务。
独立给出的8个失败反例必须逐项回放，另保21个已符合行为；覆盖名字/无W/多collection混合、
伪父/错代次/排除cause、预算前置及保留副本、取消与恢复。
实际没运行的正式生产/保存/恢复链仍记prepared_not_run，不能以语法检查声称完成。
局部同核探针原中位134819200ns/后像188296700ns仅作为公开的局部成本基准，
修后同输入检查并解释新增成本，不外推4000份吞吐或真实业务收益。
按README封版完整files字典、命令/失败历史、delta与前后SHA、handoff、delivery和stopped双SHA。
原独审者复验，作者不自行准入；保留所有上一轮裁决和失败证据。
