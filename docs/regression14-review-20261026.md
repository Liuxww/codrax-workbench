# codrax 14 项回归失败定位与修复

范围：`029e78e1` 检查中记录的 14 项失败。旧配对 DLL 为
`a40df90696342fac33b794cb7edf28e7bcfe00da4e3d8d6ff520c919e2effff1`。
原始失败记录位于本机 `G:/codrax_test/outputs/master-review-20261026/python-native.xml`；
本轮隔离产物位于 `G:/codrax_test/outputs/review14-fix-20261026`。

## 分类

14 项由三个实际缺陷触发 8 项失败，另 6 项是过时断言。参数化项分别计数。

| 测试／场景 | 项数 | 分类与证据 | 处理 |
| --- | ---: | --- | --- |
| `test_delivery_cutoff::test_many_windows_use_streamed_native_transport_with_a_small_copy_limit` | 1 | 实际缺陷。24 个窗口的子树别名表放进复制头，头部达到 43,722 字节，超过测试原有 32,768 字节上限。 | 内部显式 codec/2 将别名表随正文分块传输；头部仅保存字段名。保留旧 v1 显式入口及原复制上限，不改测试上限。 |
| `test_native_window_direct::test_overlapping_windows_keep_exact_excel_labels_and_source` 的四种目录／基线组合 | 4 | 实际缺陷。已准入的完整帧 `[1001,1121) ms` 与第二窗口 `[1060,1110) ms` 相交，却被候选目录、范围列装配和时间回退装配中的三处结束时间条件过滤，返回零帧。 | 删除这三处与既有候选合同冲突的条件，保留帧起点严格小于窗口右边界、来源、平台、线程及有界候选门禁。 |
| `test_native_window_direct::test_production_run_rows_preserves_excel_labels_and_resume` | 1 | 同一窗口过滤缺陷在真实 `run_rows` 调用链中返回空详情。 | 同一 C++ 修复；继续验证原标签、检查点恢复及多次恢复结果。 |
| `test_native_content_paths::test_native_window_fence_uses_real_client_and_shared_root_engine` 的 Harmony／OpenHarmony 两种平台 | 2 | 实际缺陷。`content_link_diagnostics.linked_producer_count=2`，但零应用帧候选的 `application_selection` 又将两个已通过包名与 Binder／queue／sequence／cycle 核验的生产者丢弃。 | 仅对 `no_frame_candidate` 且存在已核验应用过滤的独立内容路径保留原准入。外应用、显式外线程和已有冲突选择不放宽。 |
| `test_fence_cause_mark_correspondence` 的固定样本、短帧结论、共享身份索引三项 | 3 | 过时测试。固定样本差异只有新增 `frame_platform=aosp`；现有短帧合同禁止把旧包中的单短帧根因追加成窗口结论，因此保留一条窗口结论，只构建最终视图索引。 | 固定 JSON 样本不变；单独断言新增平台字段，再严格比较全部旧样本字段。短帧继续验证原始轨道、窗口范围标记和结论身份，明确不出现单帧根因标记。 |
| `test_native_content_paths::test_fence_native_planner_investigates_real_independent_producer` | 1 | 过时测试。已保存分支为 `short_frames`，按现有契约仅保留生产者测量和原始预览，不能要求执行单帧根因规则。该测试后续“不得为应用未送显”的断言也早于已提交但 Fence 未关联的窗口分类合同。 | 验证原 queue/sequence、空假设与首因、window 深度及无伪造 doFrame；保留窗口进度标签和 causal_claim=false，不抹掉已提交事实。 |
| `test_native_window_direct::test_recovery_reuses_facts_with_each_window_label_and_input_identity` | 1 | 过时比较。递归差异仅有两个镜像位置的 `runnable-contention/1.elapsed_ns`；它记录每次查询的 steady-clock 耗时。 | 复用已有采集审计和计算秒表比较辅助函数，仅在该窗口模块的跨次比较中规范化这两个非业务字段；其他业务字段及其他 schema 的 `elapsed_ns` 均保留。同一检查点仍逐值验证完整恢复。 |
| `test_native_window_direct::test_trace_clock_evidence_is_preserved_without_shifting_excel_window` | 1 | 过时断言。统一帧合同将 doFrame 前已观测的 1 ms Running 纳入同一调查范围；doFrame 身份仍从 1001 ms 开始，Excel 窗口和时钟证据未移动。 | 分别验证原 doFrame 起点、1 ms 帧前工作、1000 ms 统一调查起点及原结束边界。 |

短帧分流依据 `architecture-v1/contracts.md` 的“Fence 窗口长短帧分流”；统一范围依据
“2026-10-26 统一帧范围”；完整重叠帧依据“Fence 原始帧时间优先恢复”。
本轮没有重新生成、修改或覆盖 `tests/fixtures` 中的冻结输出，也没有修改首因规则、统计、
查询预算、事实缓存版本或原生 ABI。

## 验证与交付

在 `029e78e1` 加本次必要修复的 G 盘隔离快照验证，共享工作树中新增的无关改动不纳入
本轮提交或验收。使用 G 盘工具链、缓存、临时目录和显式 DLL，不以 Python 回退代验。

- 窗口专项 23 项通过，覆盖原四种重叠组合、右边界相等／跨越、生产调用、取消和恢复。
- 最终 30 个相关 Python 模块共 333 项通过；原 14 项及新增反例全部通过。
- 最终 smoke 接受后的实际 DLL 再跑原失败模块及流式一致性专项，86 项通过。
- 报告和架构静态检查 30 项、相关前端 Node 测试 3 组通过。
- 原生完整构建及最终 30 组 smoke 通过，绑定 179 个源码／头文件。
  最终 `accepted/perfsage_vnext.dll` SHA256 为
  `13f44aaefc165e55a5349264a5b9646c0f65b76917e397693c5098db77f216f6`。
  它与 333 项回归用库的源码／头文件和编译参数一致，83 个生产对象全部校验命中缓存。
- v2 流式结果、物化结果和显式 v1 流入口逐值一致，私有别名字段不进入公开结果。
  24 窗口仍使用原 32,768 字节复制上限；非法别名、缺少配套能力均明确拒绝。
- 同一检查点逐值恢复，包括计算秒表；仅独立重算对照规范化该秒表。

本轮不部署服务、不重写已发布任务结果、不重新分析用户真实 Trace；4000 Trace、Linux
与现场验收单列。原生 smoke 的索引耗时和大流容量是合成验证，不作真实批量吞吐保证。

扩大检查旧 `test_native_window_oracle_parity.py` 时，额外遇到 12 项既有失败：10 项
依赖旧短帧调查图／可续查 frontier，另 2 项要求旧 Harmony 回调帧计数。用上述修复前
DLL 对照，12 个同名用例均复现，记录于 `old-oracle.xml`。它们不属于原 14 项，
本轮没有改动该旧模块或它的基线，也不把这次交付称为整个测试库全绿。

部署须使用包含本提交 Python 和 DLL 的完整配对 release。旧库不支持显式 codec/2
时应拒绝，不能单独更新绑定。回退恢复原配对 release；旧检查点格式及 v1 显式流入口保留。
