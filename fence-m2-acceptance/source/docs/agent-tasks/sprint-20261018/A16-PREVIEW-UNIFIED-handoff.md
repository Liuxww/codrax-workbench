# PREVIEW-76795-UNIFIED-INDEPENDENT

2026-10-19：**固定统一候选范围内独立验收 accepted，完成停写。** 用户已确认三处外部开发完成并授权统一构建验收；此前067a的source-hold撤销。不是把外部默认e9库或旧067a当新候选；本独审未部署、替默认库、重启或重复真实Trace分析。

## 实际设计、前像和版本

- 先完整读AGENTS、架构contracts新增段、维护首节、实际三文件和新增参数化内容路径测试。通过旧clean wheel（SHA `c405e75d…`）提取真正067a的三个前像，逐SHA恰为fact_store.cpp `8e3245a1…`、fact_store.h `8b56734e…`、unit_sources.cpp `88fece64…`，精确diff共4+2+3个hunk；没有把gitHEAD更早IO/RS2改动误算成本次增量。
- 线程命名/字段解析仍由C++完成。仅text构造启用`scheduler_comm_priority`：已有有效scheduler comm后，弱header不能覆盖同TID；后续有效kernel comm仍可更新。无comm回退header、不同TID独立，空格comm按下一个pid键读取。默认Builder/SYS命名策略未改，不在Python补名字或根因。
- `native-fact-parser/2` parser_generation **5→6**，所有格式保守失效一次旧缓存；wire/fact_store_generation仍4、ABI仍1。属于明确缓存和显示名变化，不重生成冻结基线，也不把原绑定gen5候选的历史收据修改为gen6。
- A01隔离构建实际新DLL：`outputs/preview-unified-20261019/author/candidate/perfsage-preview-unified.dll` SHA `3445b83d31204ef7d50a97aa0c8270e7357e0f71c78f044c7f7aa9ebb884bf13`；sidecar `51dc5a3eb98f9d3a8168a572e52af30d088ad7cd32077e07537537cb220983ce`。143源运行前后及最终密封均核实。作者原16smoke/19等是作者证据，本独审不冒称独立执行该整套。

## 实际调用和独立检查

冻结3份纯合成raw，`cases.json` SHA `247f837520090647cdef4de11930cd8a662b7475771cbef0434231eb9b6a192e`，新候选执行前已冻结；没有复制真实Trace/配置。

实际调用：新OS worker显式3445 DLL → `native_unit.execute` → 原生文本parse/store/query/analysis → ABI `perfsage_facts_open/project`读真实落盘事实 → 严格`_save_outcome/_load_outcome` → 既有投影/保存/正式report。未提供伪造最终analysis，未使用Python求解或默认库回退。

1. `switch_comm_space`：实际facts TID45001=`Acquire Fence`、45002=`Different Worker`，后续冲突Header_A/Header_B不覆盖；main42仍正确kernel comm，名字不串TID。
2. `wake_comm_space`：移除该TID switch中的可选comm，实际wakeup comm=`Wake Only Worker`（含空格）胜过后续header；没有把其他TID的名字归给它。
3. `header_only_unknown`：没有schedcomm时main42=`com.fallback.application`；100ms无调度状态保持unknown/insufficient和未解释帧，保存/恢复不变正常或反证。
4. 两份真实原生gen6资产跨**不同OS进程**恢复：自有合成raw仅临时改名为`.unavailable`，确认原路径不存在后才起恢复进程，finally恢复原文件，最终SHA仍一致。cold/restored PIDs分别84212/82728、90056/6756；恢复不能由旧进程会话或原raw满足。fact JSON逐值完全相同，输入/来源file_identity及parser6/wire4完全相同，`recovery_status`真正saved→reused。仅对这一已单独断言的运行诊断字段归一，全部business analysis逐值相同，没有丢query coverage/预算。
5. 将**真实旧gen5事实资产**交新3445恢复，明确source/analysis failed、无findings、身份错误；不是修改gen6 metadata伪造负例，也没有静默重解析/旧DLL回退。旧资产只读不改。
6. 三份cold均严格checkpoint保存回读、索引结果保存回读和正式HTML报告通过。共6次真实CABI（3cold、2恢复、1旧5拒绝），结果/实际命令/worker PID/库SHA均保存。

复现主命令：`runtime/venv/Scripts/python.exe -B outputs/preview-unified-20261019/independent/run_checks.py --library outputs/preview-unified-20261019/author/candidate/perfsage-preview-unified.dll --sha 3445b83d31204ef7d50a97aa0c8270e7357e0f71c78f044c7f7aa9ebb884bf13 --build-sha 51dc5a3eb98f9d3a8168a572e52af30d088ad7cd32077e07537537cb220983ce`。独占目录已存在时不要覆盖重跑；本命令创建新证据目录并保留原件。

## 真实两输入与展示一致性

Root唯一执行3445控制器重放，本独审只读其`real-replay-1/replay-result.json`及analysis/report，未重复运行真实Trace。

- 2观测及metric/coverage/源数量/operation人口/units完全不变；逐帧scope、start/end、5状态、unknown、根因/补充顺序、Sleep子调查、节点预算、query_coverage、analysis_policy、evidence和scheduler selection保留。没有整棵丢`scope_identity`或调度诊断。
- 精确允许新增命名合同带来的**叶字段**变化：TID19050 Reade2-V17→VOutle2-V15（content路径thread_name及同模板description/summary）；TID19292资源候选ttmp-idle→VDecod2-V15。只读原事件行的schedcomm证明这两个TID分别只有这些kernel名字；AOutle2-V15另属19583。mechanism/root_id、数值、producer_tid、4次提交、关联/unknown状态不变。
- `frame_inventory`仅applications名字集合/排序变动（去Reade2-V17/ttmp-idle，加VOutle2-V15/AOutle2-V15），其余所有字段/计数相同，不将显示名修正当丢帧人口变化。
- 76795原31wake proof及source/target事件ID/时间逐值与067a相同，Cookie180状态及13.002ms未知不变。真正执行新报告**内嵌相同792e JS**，两分组箭头45.030/121.020ms都从真实Running y215指向真实Sleep结束y44，31原关系全保留，仍有有界截断/未知说明。
- 上轮独立8JS、3range组合与2source边界证据按完整文件/生产SHA复用，明确不是本轮重复原生测试；本轮重新实际执行新报告公共renderer几何。e630报告/792e JS未变化。

## 验证器初稿说明

原`core-display-diff.json`打印器没有在标量入口先判相等，列出一些old/new相同的数值；这不是分析漂移，原初稿保留。最终`review_real.py`用语义相等先短路，且只准入上述精确名字叶/固定模板替换。最初窄allowlist漏列`runnable_running_threads`和scheduler priority competitors的同TID名字，拒绝被保留为验证器allowlist问题；补齐确切叶路径后通过，未放开数值、query、预算或整个父对象，未改冻结预期/生产代码。

## 局部成本与成熟边界

三cold native为0.1118/0.1322/0.0608s；两个新进程恢复为0.1274/0.0444s，事实资产10172/10169/7287B。小输入开销会受调度/固定成本影响，不能宣称恢复必然更快或外推4000份。

同两份真实输入，067a控制器15.898s/峰USS209,002,496B；3445为22.463s/218,714,112B且无采样缺口。非受控A/B（parser代次失效、缓存/并行任务未隔离），诚实记录增加，**不宣传提速或无成本**；未重跑旧341.31s。

剩余：LinuxSO、完整SYS行为/官方Streamer对照、全仓回归、4000份规模和浏览器视觉未由本次独审执行；真实业务效果用户验。没有范围内已知阻断缺陷；固定3445可由root按已授权流程部署，本独审没有执行部署/重启/默认替换。唯一交付和stop双SHA在独占`delivery.json`/`writer-status.json`；保持旧收据/冻结/作者成果，完成停写。
