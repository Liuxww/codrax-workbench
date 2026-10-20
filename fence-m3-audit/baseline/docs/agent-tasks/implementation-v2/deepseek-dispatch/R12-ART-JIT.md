# R12-ART-JIT：收敛单帧 JIT 识别与实测计量

仅实现已审 RP28.P06 的一致性修复，不再开发一套 JIT 引擎。沿启研 A11 独占子任务；
先读 AGENTS、本目录 README、priority-and-depth、架构契约、原 ledger、RP28 与 RG7。
丢帧/启动共用；响应慢、TrimMaps 新根因、跨线程推测均不做。
本包下一批隔离开发，不写当前候选源码/构建输入，也不等待 GC 包完成。

## 固定实际输入

研究审查 RG7 SHA `54ad61bec9610028e75ef5e28967ccb85766af4699114ee2adad71cf82693727`，
RP28 JSON SHA `a8124dc997d8f9e8d11fbd48a14b1d1002855c8a35c7c60f8eb01157964ff585`。
路径均在 `docs/agent-tasks/implementation-v2/research-reviews/` 或 `research-deliveries/`。

已有 `native/public_mechanisms.cpp` SHA
`a7c9713a58c534107f45d06e78087475ed65c12edfd671f247f18da13525c290`：
`art_jit_execution` 已要求 method/kind/dex，实际主路径要求完整片段、analysis_tid 相同、
Running 并集；`EvidencePacket::public_mechanisms` → `project_absolute` 已消费。**此能力不重复实现。**

残余 `native/unit_supplementary_explanations.cpp` SHA
`75e44446cf300013567fcb74c74ab4cafde804b1693477cf50f06603981425fe` 的 `rules`（320–323）
仍接受裸 `CompileMethod/JitCompiler` 等，需实际追到 candidates/计量/去重接点核反例。
固定 ART `ed6c006bd06ae060bd9698fd2cb25c4865512ec3` 的
`compiler/jit/jit_compiler.cc` 已保存于 RG7 原始正文，不重新全仓研究。

## 唯一写入边界与实现

只写 `outputs/external-cooperation/R12-ART-JIT/` 及
`docs/agent-tasks/sprint-20261018/A11-R12-ART-JIT-handoff.md`。
允许唯一新增 `native/art_jit_marker.h` 的镜像，供两个现有消费者共用窄名字判定。
两个既有 cpp、公有头/构建/版本资料只交精确 patch，正式合入归 A01。
与 GC 包独占新文件不重叠，公共文件不得任一外部作者直接写。

1. 先实际证实旧 candidates 的到达条件、完整性和计量；已有满足项交证据，不无故改规则。
2. 将同一 ART JIT 识别收敛为一个无状态借用字符串 helper；完整 method/kind/dex 不按空格切分。
   未携带三段信息的裸名只保留原始证据，不能独立升级 JIT 已证解释。
   不把 phase/辅助调用名称当编译成功，不扩展其他平台编译器语义。
3. 候选和原严格分支共用同线程、完整切片和实测 Running 计量/现有去重组合点；
   不按墙钟替代 CPU，不把其他 JIT 线程的时间重叠归因目标帧。
   保留原首根因/排序/计数；裸名误收撤销属于显式业务修正，单列输出差异，不改冻结基线。
4. 真实 supplementary 消费、public-mechanism 消费、最终 investigated_causes/保存恢复
   必须追到接点且同一工作不重复输出。保留帧长 10% 影响门槛与原预算/取消/缺证据状态。
   不新增并行知识注册、Python 名字规则或在线 LLM；TrimMaps 没有独立 atrace，不造根因。

## 局部原生验收

允许私有冻结副本最小 O3/Werror TU 实际编译/执行，不用旧/默认 DLL，不构建产品整库。
至少覆盖真实完整名称、含空格方法/dex、缺 kind/from、裸 CompileMethod/JitCompiler、
只墙钟长但 Running 很短、异线程时间重叠、缺结束、重复两入口、取消与预算。
必须有生产→最终补充解释路径正反例，不只测字符串函数。
现有严格分支合法输出保持；只将明确误收差异单列。相关局部耗时/分配记录真实数字；
无构建如实 prepared_not_run，不把元数据或 Python 通过视为原生通过。

按 README 密封 delivery、完整 files 字典、独占 handoff 和 stopped 双 SHA 后停写。
交独立验收与 A01 合入；不自行接其他运行时任务。
