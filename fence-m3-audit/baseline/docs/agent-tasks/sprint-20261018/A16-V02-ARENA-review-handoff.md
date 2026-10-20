# A16-V02-ARENA-REVIEW：保义arena子集独立复验交接

任务 `G02-V02-ARENA-REVIEW`（owner `A16-G02-V02-ARENA-REVIEW`，parent_task `V02-PREP`）。
复验者不是子集作者；只做定点独立复验，不重做 V02 全包、不实现 lazy IO。
输出只在本目录 `outputs/external-cooperation/G02-V02-ARENA-REVIEW/` 与本文件。

## 结论

- 总体：**accepted_staged**（仅私有暂存候选；来源稳定前的静态+纯IO/固定函数入口证明）。
- 逐项：①密封/前后像/精确patch/范围 accepted_staged；②真实StateAxes复制/arena释放/行/空列/
  溢出/取消/所有权 accepted_staged；③runner严格`==1`与sealed TU准入 accepted_staged；
  ④原作者A/B/C/CHECK保留与lazy明确不适用 accepted_staged，但派生native用例
  **prepared_not_run → needs_evidence**；⑤作者12个无构建case accepted_staged，
  **不当作C++等价**。
- **不批准** lazy filemap / `begin/append/finish` 流式注册；**不宣称** V02 完成、产品集成完成
  或实测提速；不改冻结输出基线与台账。

## 固定输入与实测（真实命令/结果）

- 任务书 `docs/agent-tasks/implementation-v2/deepseek-dispatch/G02-V02-ARENA-REVIEW.md`
  SHA `0d9ed926…`（与 ledger 记录一致）。
- delivery `82850be3…`；后像 `f9de0ccf…`；前像 `356c397e…`；patch `c7c45260…`；
  原独审 `78f3cfc9…`；原外部V02 `3c6c5f9d…`（其候选 `7e2b1ddd…` 保留且不同）；
  原source前像 `356c397e…`；作者stop双SHA（delivery/handoff）自洽且与`files`绑定。
- 独立脚本 `review_checks.py`：96项检查，96 passed / 0 failed；纯IO/哈希/AST/文本/XML/
  作者固定函数隔离执行；**0** 编译器调用、**0** 原生构建/加载/调用、**0** 产品写、**0** ACL改。
- 命令1：`git -C <root> apply --check --whitespace=error-all <patch>` → exit 0。
- 命令2：scratch中前像 + `git apply <patch>` → 结果 SHA `f9de0ccf…`（精确重现后像）。
- 未运行：C++语法/编译/链接、旧DLL加载、任何原生入口（`make_scope_queries`/`measure_scopes`/
  `investigate_scopes`/注册/查询）、真实Trace、USS/耗时、报告、部署。

## 实际函数/字段/单位与版本

- 唯一改动：`native/unit_investigation.cpp` 的 `SourceQueryGeneration` 构造器（后像231–276行）：
  原eager `IoSourceIndex` 之后，按 `Store::state_threads()` 原序遍历，先做 O(thread) 行数预扫描
  （`size_t` 上限 `max/3` 归纳保护），再分配单一 `std::vector<I> packed`（24 B/row = 3×int64
  构造期暂存）与 `lengths`/`state_tids`/`state_ptrs`/`fresh`，最后调用
  `perfsage_state_source_update(nullptr, tids, ptrs, lengths, positions=-1, count, &state_source.value)`，
  成功后 `std::vector<I>().swap(packed)` 释arena，再 `perfsage_running_source_from_states`。
- 注册复制：`trace_engine.cpp:99–119 register_states` 逐行写入自有 `StateAxis.starts/ends/prefix`；
  `perfsage_state_source_update:168–193` 新轴 `shared_ptr<const StateAxes>` 存入 `StateSource`；
  `state_source.h:20–26` 拥有五轴；`state_queries.cpp:190–203` Running 复制 `StateSourceHandle`
  并借用 owned axes 指针。ABI 2，公共头0改，无新导出，事实缓存版本0改。
- 单位/语义：`(start_ns,end_ns,kind-1)` 三元组半开区间；线程/行次序、`valid_span`、`kind 1..5`、
  `row.start<previous_end` 校验逐字保留；空线程保留tids/lengths/位置记录，length=0 传 nullptr，
  不做 `null+0`；失败不发布半成品。
- 消费者：主 EvidencePacket、blocker-child EvidencePacket、`kernel_wait_context` 三处
  `io_source_index(query,scope.source_index)` 保留；const accessor 与 generation-owned
  `io_index` 未变；坏filemap仍在 eager 构造点报错（`invalid filemap event identity in IO query
  index`），未延迟到IO需求。

## 异常、边界与残余观察

- 新增显式溢出拒绝（总行数 > `size_t_max/3`）：合法输入不变；属新增错误路径。
- 错误路径峰值：先按全体行数 reserve 再逐行校验，坏行会先申请整arena；时序变化、正确性不变、
  未测，需真实规模确认。
- `state_ptrs` 在释放后仍持悬空指针但不再解引用（潜在隐患，非缺陷）。
- runner 不自校验自身SHA，由 delivery `files` 绑定；集成方须在密封树执行。
- 交付目录保留 `no-build.xml` 与三个scratch目录（已声明excluded、未绑SHA），属卫生问题。
- `normal_user_retry_authorized=true` 为作者声明，授权记录不在固定输入内；能确认的是失败证据
  保留、ACL未修、重跑XML独立存在。

## passed / failed / skipped / prepared_not_run

- passed：96项独立纯IO/固定函数入口检查；`git apply --check` 与独立patch重放；
  作者XML 11+1=12个不同case（native deselected，非skipped/passed）；作者stop双SHA。
- failed：无（本复验未制造失败，也未发现阻断缺陷）。
- skipped：原生编译/链接/执行、真实注册/查询、USS/耗时、部署等均按本批规则**不执行**。
- prepared_not_run：派生native TU 的 A/B/C/D/E/F（含eager坏行、真实注册/查询、空/无线程、
  坏scheduler行、构造期取消/重试）及整包A/B/C；`needs_evidence`。

## 仍未完成（交领航/A01/V01/RS2）

新候选实际原生构建与等价对照；官方/缓存坏filemap既有校验行为；blocker-child与并发IO需求；
同输入时间/进程树USS；V01可比基线与RS2/来源稳定；A01按最新前像合并窄patch（不得整镜像覆盖）；
lazy/流式注册仍未获契约批准。本轮不部署、不替换默认库、不重启、不打开报告。

## 交接约定

作者与审查分离；本复验不代表原生验收，也不代表领航批准或已与其通信。密封后停写，
不自行开展下一任务，不改root台账。作者与产品/公共头/架构/UML/旧审查/冻结基线均只读。
