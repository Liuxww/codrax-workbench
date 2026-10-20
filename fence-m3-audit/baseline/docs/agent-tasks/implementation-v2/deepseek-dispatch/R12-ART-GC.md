# R12-ART-GC：补强单帧 GC 执行、等待与停顿证据

直接实现已审研究，不再写一轮研究文章。沿现有丢帧/启动共用 C++ 链路；
本包由启研 A11 子工作者独占，公共接缝由铸核 A01 合入。只在隔离副本开发，
不改当前待构建候选输入，不把本包作为当前候选的前置。先读 AGENTS、本目录 README、
priority-and-depth、架构 contracts/migration、原 ledger 和 R12/R13 实际职责。

## 已核现状与输入

- `research-reviews/RG7.json` SHA `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727`，
  仅准入 RP28.P01/P02；`research-deliveries/RP28.json` SHA
  `a8124dc997d8f9e8d11fbd48a14b1d1002855c8a35c7c60f8eb01157964ff585`。
  两者路径前缀均为 `docs/agent-tasks/implementation-v2/`。
- `native/analysis_evidence.cpp` SHA `a5c4dec3412130a8807f7a64b540e6a052736bf1d2811033bb01f2bd446f1bd3`：
  `gc_kind`（53）缺真实 cause/collector 名；`EvidencePacket::build`（743–756）只打包既有种类。
- `native/mechanism_investigation.cpp` SHA `dea97260587bf9008ea350bf20f01c46e321999faa060097fa633f0c4976fb7d`：
  `gc` 已分别计算 waits/executing，但 executing 只在 waits.empty() 分支输出。
  **同范围存在执行和等待会丢执行事实**，需先构造实际原生反例，再修复为两轴共存。
- `native/analysis_evidence.h` SHA `541c4f825882001455ba7dfdb35c9f7a022d8218fcec6430353c50b5079b5d1c`；
  `native/unit_verdict_projection.cpp` SHA `2d5d9bd553e0ed72de00daf52525e65e00aee0b0777a1af655105bc372187fc1`。
  后者 GC 循环把非 completion_wait 统一映射 gc_execution；**不能把 STW 行塞入该通用数组**。
  输入不符时保留固定副本并向 A00 提精确冲突，不覆盖他人工作。
- ART 固定版本 `ed6c006bd06ae060bd9698fd2cb25c4865512ec3`；已审原始正文见 RG7
  source_evidence.saved_body（`outputs/sprint-20261018-rg7/auto-review/sources/`）。
  这些是公开参考语义，不是商用设备版本已匹配的证明。

## 实现边界与真实接线

只写 `outputs/external-cooperation/R12-ART-GC/` 及独占
`docs/agent-tasks/sprint-20261018/A11-R12-ART-GC-handoff.md`。
新增紧凑模块镜像 `native/unit_art_gc_observations.cpp/.h`，独占测试；
上列共享文件、build_native、pyproject 只交精确 hook patch/前后像 SHA，正式写权仍归 A01。
不得重建 GC 引擎、Python 决策、全 Trace 拷贝或 ABI 兼容框架。

1. 扩充 **真实固定发射**的 cause/collector 外层识别，补 semispace、concurrent mark compact、
   young/partial/sticky 及研究核准 cause。复用一次名字分类结果和共用语义名字视图。
   旧已支持拼写不因本次重构删除；新增命中是显式业务增量，不修改冻结输出。
2. 修复已有 `gc` 在等待存在时丢执行证据的问题。执行取同线程 Running 交集，等待沿既有
   实测等待路径；分别并集、分别输出，嵌套不重复求和。首根因/名称/顺序/计数保持；
   新增解释仍经过现有影响门槛（帧长 10%）及调度覆盖检查，不凭名称新增“可删除 GC”。
3. STW 只取同来源、同线程生命周期、完整 B/E 栈配对、受真实 GC 外层包围的
   `Mutator threads suspended for ScopedPause`。不是靠最近时间找父亲。
   `Suspending mutator threads` 是到达暂停的等待，不是 STW。
   仅按限定 accepted 语义实施；其他 cause 不自动算作 GC 停顿。
4. 追加独立 `art-gc-observation/1` 有界摘要：原始 GC/暂停 EvidenceRef、
   `stw_observed_intervals`/`stw_observed_ns`、`non_stw_intervals`/`non_stw_ns`、
   `coverage.status`/`coverage.missing`。已观测子集与完整总量分开；
   缺配对/父身份/采集完整性时总量未知（null），不据无 W 得出零停顿。
   NON_STW 是外层减已证暂停的区间差，不是 CPU；总量不完整时不得称完整 NON_STW。
5. `EvidencePacket` 实际生产 → 原生调查/判定实际消费 → 既有结果保存/恢复要有精确接点。
   STW 先作为现有 GC 解释的分解证据，不另造 affected_tids、不重复计已确认影响。
   不扩展未准入 RP28.P04 跨线程归因。字段/预算参数精确签名在 handoff 提给 A00/A01；
   不自行改公共 ABI 或缓存版本。预算不足只影响新增摘要，原结果不丢；取消沿原合同。

## 必须实际检查

允许冻结私有副本内最小 O3/Werror TU 编译/运行，禁止产品整库构建、旧/默认 DLL、部署。
用最小原始调用及调度片段进入生产/消费函数，不手造最终结论：
真实各名称/伪名称；纯执行、纯等待、**同帧二者共存**；嵌套两个暂停并集；GC100/暂停10/Running12
三轴分开；只有 Suspending；错线程/进程复用/假父/缺结束；无 W 仍未知；预算/取消；
旧输出不变及预期新增解释变化分别断言。记录相同输入的时间/局部峰值，不宣称真实业务收益。
局部未能构建则标 prepared_not_run，不能以 Python/语法检查代替原生。

最后按 README 密封 delivery、完整 files 字典、handoff、stopped 双 SHA 后停写。
作者证据交独立工作者验收；本任务不是整个 R12/R13 完成。
