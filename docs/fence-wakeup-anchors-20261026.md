# Fence 窗口唤醒关系端点修复（2026-10-26）

合成 Trace 经实际原生 Fence 入口输出线程阻塞链，末端结论为供给不足。
唤醒方有超过 180 个调度状态时，raw_trace_window 仅固定被唤醒方的等待终点，
唤醒方后部 Running 状态被上下文采样裁掉。关系虽然存在，source_anchor_status
却为 unavailable，报告按真实端点约束正确拒绝画箭头。

在既有 C++ 窗口预览状态选择中，同时固定已选关系的唤醒方 Running 状态和
被唤醒方等待终点，再填充普通上下文。复用 Store 状态索引和原有二分查询；
每线程 180 状态、8 线程、64 关系限制不变。缺原始状态仍保持 unavailable，
不补造端点，不扩大调查范围，不改变根因、统计、缓存、ABI 或类关系。

## 验证

- 新增 `tests/test_native_fence_wakeup_anchors.py`，覆盖普通及 220 次额外调度切换。
  通过原生执行确认 sleep_dependency 嵌套的支持根因为 cpu_supply，再经 Python
  报告投影和实际 JS 渲染确认两级链的两条箭头均存在，状态仍不超过 180 段。
- 修复前同一源码构建的 DLL：普通场景通过，密集调度场景因 source anchor 缺失失败。
- 实际报告根因是 `postAndWait被rootWorker阻塞，供给不足`；修复前后普通场景的
  完整 target 投影相等。已保留 `supply-blocker-dense.ftrace`、
  `supply-blocker-dense-item.json` 和含两条真实关系箭头的 `supply-blocker-dense.html`，
  均在下述 G 盘产物目录，未自动打开。
- 修复后原生/预览相关回归：30 passed、1 failed。唯一失败
  `test_same_boundary_fence_does_not_pull_in_later_composition` 在修复前 DLL 同样失败。
- JS 的 causal selection、preview integrity、supply preview、cause correspondence
  四个测试脚本通过。`window_preview_render.test.cjs` 的旧里程碑文字断言失败；
  本次未修改前端或其输入 fixture。`git diff --check` 通过。
- 使用 G 盘服务 Python 3.12；旧 Anaconda Python 3.8 在修改前即出现原生访问冲突，
  不将该环境作为成功验证证据。上述均为合成数据回归，未验证内部真实 Trace 或批量吞吐。

## 构建与部署

G 盘 LLVM、原生增量缓存构建成功，83 个对象复用 82 个、重编
`unit_investigation.cpp` 一个，总耗时约 170 秒。产物及日志：
`G:\codrax_test\outputs\fence-wakeup-20261026\after.dll`、`build-after.log`、
`pytest-after.xml`；同目录 `before.dll` 是修改前当前工作树的验证库。

本次未部署或重启服务。部署时使用配对源码和新 DLL，重新分析生成报告；
已有报告保存的缺失端点不能由前端自动恢复。回退使用部署前配对源码和 DLL，
无需数据迁移。工作树其余已有未提交修改保持原样。
