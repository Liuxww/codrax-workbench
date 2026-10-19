# A01 SLEEP-76795-FIX

作者范围：仅 `native/frame_engine.cpp`、`native/analysis_dependencies.cpp`。
所有既有未提交成果保留；其余141个原生输入与在线d69候选一致。没有修改公共ABI、
预算、缓存代次、Python规则、原报告、默认库或服务。源码阶段已明确停写。

## 实施与真实调用

- `frame_engine.cpp::analyze_frame`：辅助事实选出Java锁后，普通非joint帧仅在
  已有合法child、已观察到正的blocker贡献、合法且已知的分析scope duration，以及
  Java实际影响小于 `conclusion_impact_threshold(0,duration)` 时，清除本次局部
  `wait[0]`，继续原 `perfsage_sleep_investigation_plan`。不要求子链贡献大于小锁。
  保留Java索引、实际影响及区间；等于10%和更大锁仍按旧优先，joint比较不变。
  时长缺失／0／越界、无child或无正贡献时保留原行为。不是关闭锁检测。
- `analysis_dependencies.cpp::register_world`：去掉“函数点位为空就跳过state线程”。
  生产路径继续借用 `UnitQueryPort::thread_handle` / `SourceQueryGeneration::thread`；
  独立路径继续用 `perfsage_trace_thread_from_source`。零函数与调度事实分开表达，
  经过原SleepExecution、原 `from_dependency`、原builder和 `project_frame` 投影。
  不补造函数，不把无函数解释成正常、反证或充分解释。

真实生产链为 `unit_investigation::investigate_scopes` →
`execute_dependency_investigation` → `DependencySource/register_world` →
`perfsage_analyze_frames` → 原native projector。没有增加另一套策略。
原节点/深度/minimum Sleep预算、剩余额度提交、循环、取消、续查和半开区间逻辑未改。
10%结论准入及原TOP状态／首根因排序策略未改；原来被小锁截断的Sleep分支现在可能输出
依赖调查及更具体根因，这是本次明确的行为修正。仅有调度事实时仍输出insufficient/unknown。

## 前后像与候选

| 文件 | 前像 SHA256 | 后像 SHA256 |
|---|---|---|
| frame_engine.cpp | 6fc2142dd85a8afe0aaeb2ccc25f93f4f8fc0e0eebc60d8dca79c703d2de0798 | e7587d9f82be3ded5f0cd8ddd424f9576a769ea15ee5c1c0c1d8b64e682a0bfb |
| analysis_dependencies.cpp | 24ab6416f9dd148310c07b8519de4a905c1682227745e888003cf98e546ab3b4 | 3a80542a55818b1e1ba079e5f06d6568541c2203c1b3abff4cbd0a0940caaa18 |

全部产物在 `outputs/sleep-76795-20261019/author/`，原字节前像和精确patch均保留。
143源快照 `native-source-snapshot.json` SHA256
`1a9b778badc01dceff97716ab1dcf69015df95d470e116f9001e1ed727b4ce8f`。

- 显式隔离DLL：`candidate/perfsage-sleep-76795.dll`，SHA256
  `5b84403ef6ee7d4588237fa6ec7bdb7d3fb986830ec360625d7ac7640cb2a0e0`。
- build sidecar：同名 `.build.json`，SHA256
  `c26e24b292e73687767e854528d3a8f65422b2268f8a72e93ecdca8cb80fa9ac`。
- `candidate-source-phase-stopped.json` SHA256
  `b632e008e00ec49cb7fdf09a8b5b6885a45a34850cc457b816ef6e3a0725f64a`。

## 实际作者检查

1. A00核准后实际隔离O3/Wall/Wextra/Werror增量构建，原16项smoke全部通过；
   73生产TU中2编译、71命中缓存；原始smoke编译与断言不改。build内部176.415s，
   外层179.119s，采样进程树峰值343,523,328 bytes。编译器/flags/依赖/对象缓存原provenance
   保留，未用旧DLL或Python回退。
2. `run_boundaries.py`实际编译独占 `sleep_boundary.cpp`，O3/Werror/UNDEBUG，链接本候选
   全73个逐摘要核验的生产对象，执行通过。原7项dependency smoke断言函数保持；新增13门
   覆盖57us锁、5ms锁/3ms有效子链、恰等于10%、显著锁、无贡献、无child、缺失/非法时长、
   joint旧比较、深度及循环，另有零函数source实际查询与预取消/原预算检查。
   测试不会调用重命名后失去implicit-main-return的旧main，仅直接调用原断言函数。
3. `check_unit.py --library <显式新DLL> --output <新目录>`，`unit-run4/receipt.json`：
   完整真实native_unit ABI执行和实际fact continuation恢复均通过，0.352s／2次native调用。
   合成128ms窗口Sleep98.057ms，Java57us证据保留；生产builder/projector输出无函数线程
   300的80ms Running和线程200的18ms Running，两者根因仍unknown/insufficient。
   首hypothesis等于primary，10%支持准入不变，预取消通过。实际新DLL/sidecar/143源与
   Python执行脚本摘要均绑定，源前后无漂移。合成fixture用既有显式external metric授权scope，
   不把它当真实雷达帧发现验收。
4. 同一边界exe另3次局部成本：0.631/0.843/0.655s，进程RSS峰值约6.6–6.8MB。
   这是小型边界进程成本，不是全Trace或4000份规模性能结论。

最初两次作者harness失败全部留在 `unit-run1/`、`unit-run2/`：第一次合成app名称未满足
帧发现准入，改用既有显式scope；第二次错误预期“直接waker必排第一”，实际旧聚合规则按
贡献选间接300/80ms，高于直接200/18ms。修正测试检查两个实际线程结果，不改生产或冻结
期望，原outcome和失败分类保留。`unit-run3/`首次完整通过亦保留；run4加执行身份守卫复验。

## 未完成／责任边界

真实e812fe5f/76795同输入控制器重放、独立A16验收与报告保存检查由A00/A16接续；作者结果
不能代替独审。原始Trace只读，不在本目录复制，既有已保存报告未修改。
默认库、部署与服务重启尚未执行，由A00在独立验证通过后控制。
本机实际产物为Windows DLL；Linux目标环境没有访问／构建，不称Linux .so已验。
不夹带在途WAIT/JIT/IO/O05/IMAGE/GC候选。本任务不自动开展后续开发。
