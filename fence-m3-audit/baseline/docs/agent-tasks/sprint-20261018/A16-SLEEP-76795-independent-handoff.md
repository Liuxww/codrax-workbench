# G02-SLEEP-76795-INDEPENDENT

当前状态：**正反例已冻结、实际驱动已写；prepared_not_run**。仅写独占合成输入/验收，不写产品、不构建未固定候选、不加载旧DLL。

## 先核实际路径

`analysis_core.cpp::perfsage_sleep_investigation_plan` 已有 `facts[5]` joint_scope 的 Java/贡献比较，并非所有场景都无条件 Java 优先。正式 `unit_investigation` 的 DependencyRequest 未设置该字段，默认false；普通路径小锁可先选Java，在后续10%门槛拒绝后不再走child。`frame_engine`仅nested分支实际遍历child。因此必须证明child.active/postorder/真实投影，而不是只看到已建图或已注册线程。

`analysis_dependencies::register_world` 对 `functions.empty()` 直接continue；`UnitQueryGeneration::thread` 的现有 `trace_thread_from_source` 本来就支持0函数且有状态。修复应复用同一查询/生产builder/projector，不在Python补调度算法；没有函数也不等于知道具体业务根因。

## 已冻结用例

目录：`outputs/sleep-76795-20261019/independent/`。

- `cases.json` SHA `514b1c649903c01a8e6f647e76de416f22598c67b1ebb8d9036485675006caca`；`cases.freeze.json` SHA `625845a39f2e7e1a7e1ed497e61fc45c2e5148eb2f448f9dcfcccc9f5a8346ec`。
- 13项直接新DLL frame-kernel例：普通57us锁/90mschild、5ms锁/3mschild、显著锁、10%相等/低1ns/ceil边界、joint旧比较、无合法child/无nested事实/无正贡献/无scope时长保留旧行为。检查child实际active和postorder；原Java事实缓冲必须不改。
- 5份纯合成ftrace：小锁+无函数D worker（有明确blocked_reason）、无函数Running worker（函数/网络内容仍未知）、缺worker状态（unknown）、非top无函数贡献者、强Java锁原优先。每帧100ms，函数/时间/原人口期望固定；不是从真实76795截取，也没把线程名当根因。
- `run_cabi.py` 已接既有 `_request→native_unit.execute→checkpoint→读回→trace_result→索引保存→render_saved_chunks`；D子线程须有真实primary.state=d、hypotheses/query_coverage/native_scheduler_selection及blocked caller证据，不能用“注册成功”冒充builder/projector已运行。Running无函数允许insufficient，不允许虚构具体函数；缺状态保留unknown。另直接CABI带预置取消flag检查code5，避免只测Python提前取消。
- 原取消/节点耗尽/深度/循环/恢复约束沿未改的 `native_analysis_dependencies_smoke` 与 `native_parallel_3_continuation`，待新候选生产objects/源闭包绑定后实际执行或独立核准编译物再运行，不用旧可执行。

已执行：生成输入、逐SHA核冻结、Python驱动AST语法检查。**native_calls=0**；尚未编译C++probe，尚未运行任何新结论或报告。

## 等待

A01新隔离DLL、sidecar、实际源闭包及停写凭证；随后只执行这些独立用例。真实76795由root找到原冻结任务输入、只读原任务，在独占新workspace重放；本独审不复制Trace/私密配置进交付，不重复跑真实输入，收到root新旧产物后只读独立核帧/窗口/预算/报告。验收前不切默认库、不启动服务或部署。

## 最终独立验收（2026-10-19，已执行并停写）

本节替代上述准备状态，原冻结输入及准备证据保留。裁决：**本次两项修复 accepted，可交用户人工验证；不是全仓、Linux或4000份性能验收。**

固定新DLL `outputs/sleep-76795-20261019/author/candidate/perfsage-sleep-76795.dll` SHA `5b84403ef6ee7d4588237fa6ec7bdb7d3fb986830ec360625d7ac7640cb2a0e0`；sidecar `c26e24b292e73687767e854528d3a8f65422b2268f8a72e93ecdca8cb80fa9ac`。新库、143源闭包及停写凭证均核实，执行后仍一致；没有旧DLL或Python求解回退。本独审不是产品作者，未改正式代码、接口/ABI、冻结基线或用户旧任务。

### 实际检查与接线

- `run_kernel.py` 实际以clang++ O3/Wall/Wextra/Werror编译独立probe，LoadLibrary精确新DLL：13/13冻结条件通过。57us/90ms及5ms/3mschild真正active并进入postorder；10%相等/ceil边界、显著锁、joint旧比较、无child/正贡献/合法时长均保留正确边界，原Java缓冲不变。
- `run_cabi.py --library <上述DLL> --library-sha <上述SHA> --build <sidecar> --build-sha <上述SHA> --output <独占r1>`：5/5新raw通过正式CABI→query→builder/projector→checkpoint读回→结果保存读回→正式报告。无函数D线程有实际D证据和query/scheduler投影；Running无函数保持insufficient，缺状态保持unknown；非top贡献者也实际分析；强锁优先保留。直接CABI预置取消flag返回5/cancelled，并非只测Python提前取消。
- `replay_original_smoke.py`：原未改 `tests/native_analysis_dependencies_smoke.cpp` 重新O3/Werror/-UNDEBUG编译，核73生产对象完整源码/头/flags/compiler/object SHA后独立重链执行exit0（8.901s）。包含原取消、节点/深度、循环、缺状态等断言；没有重编整库或写共享cache。未另跑 `native_parallel_3_continuation`，不将准备清单当作通过。
- `review_real.py` 仅只读root已完成控制器重放：原2输入2metric/2finding及coverage/frame/operation人口字段完全一致；76795原128ms范围、5状态、617us unknown、源/side/首观测身份不变。57us Java原证据保留，新增实际Sleep支持26.209ms≥12.8ms；top59843的完整result为真实Runnable调度证据，并非线程名推断；60595/60555/453均有真实builder/projector结果，60555仍candidate。节点余额253→244反映新增实际工作。
- 103/101保持未知：同一原始输入中其prev_pid/next_pid/wakeup证据计数均0；未强行虚构状态或功能原因。对照60595/60555/453有42/41/61对switch，保存子结果和状态均存在。原`blocker_function_facts_unavailable`标签也用于缺query/state入口，名称较窄，但本次实际缺状态，不是本修复漏跑有状态线程。
- 正式新报告解析成功，按既有`frame.items.frame_key`定位该帧，包含新调度根因和26.209ms证据。首次报告检查误把人口容器`observation_id`当帧卡identity，真实失败已保留`real-review-first-failure.json`；纠正验证器到既有frame_key，未改产品或业务期望。

### 局部成本与边界

合成5例完整进程树17.136s，226次采样无缺口，峰USS54,206,464B；包含保存及报告，不能当纯内核耗时。直接13例probe运行1.121s，编译5.514s。

真实旧/新保存analysis elapsed为5747.950/13581.645ms，原生unit合计约3.35/8.24s；旧服务22.422s，新带USS采样控制器49.602s，新增子链与state-only工作且有并行构建测试，**非受控A/B，不能宣传提速或无成本**。新采样峰USS226,955,264B/RSS246,980,608B且无采样缺口。analysis文件5,337,874→7,630,888B；报告925,569→950,328B。观测人口不变，解释内容增加。

### 产物与剩余项

独占`independent/delivery.json`声明完整files字典、实际SHA和输入绑定；`writer-status.json`双绑delivery/handoff并声明stopped。实际结果见`kernel-results.json`、`r1/results.json`、`original-smoke-results.json`、`real-review.json`及成本采样。真实Trace/配置没有复制进交付，只保存SHA与窄统计证据。

未执行：Linux SO、全仓回归、4000份性能、真实浏览器视觉和服务激活。真实业务效果由用户人工验；默认库切换/重启由root决定，本独审不执行。没有剩余产品缺陷阻止本次两项修复的人工验证；本会话完成停写，不自派后续。
