# A01 — PREVIEW-76795-UNIFIED

状态：隔离候选已构建，作者检查完成；独立验收和部署由 A00/A16 单独登记。本交付没有替换默认 DLL 或重启服务。

## 输入、实施边界和真实接线

- 复核并复用另一个作者已完成的三个正式源变更，未重写、回退或覆盖：`native/fact_store.cpp`（84f790306fe3fac53ca51c84c1586d86d2f40309337c286d0acc45577e429705）、`.h`（54132c27352aeaa43152b85429eedfd5a02652719e64c7e214a571382f6de60d）、`native/unit_sources.cpp`（5dd72ed70bd5b90fa122882756675ea7f97664fae9a407a0ba230e9b62ea80d2）。其余 140 个原生输入不变，含 R4 `unit_investigation.cpp` 67d8067a…。
- 实际路径：正式 `native_unit.execute` → `unit_sources::build_text_facts` → `parse_fields` / `facts::Builder::consume,event,finalize`。文本头名称只在尚未观察到内核调度 comm 时占优；switch/wakeup 命名保持调度事实优先；未引入 Python 求解。SYS 路径保留默认 `scheduler_comm_priority=false`。
- `prev_comm/next_comm/comm` 使用下一个既有 PID 字段作为未引号名称分隔，保留 `Acquire Fence` 等带空格名称；既有不完整字段回退不改。正式预览 R4 源体及根因/人口/预算规则未改。
- 143 个原生源/头与 22 个 Python/报告消费文件冻结在本目录两个 snapshot。所有检查前后核 SHA，候选 sidecar 真实绑定全部 143 个输入。

## 版本和有意变化

- C ABI 1、`native-fact-parser/2` 和 fact-store generation 4 不变；parser_generation **5 → 6**。这是已核准的跨格式保守缓存失效，旧代恢复必须拒绝，不以旧收据或 skip 充当新代通过。
- 新文本输入在旧头名与调度 comm 不一致时，可改变正确的线程显示名及含该名称的独立提交说明；不改变求解优先级、首根因/人口计数、范围或统计。未更新冻结业务输出。
- 磁盘默认库原为作者 e9a915…，在线服务仍为 A00 核实的 5b84…；本任务没有据磁盘文件推断在线库，也没有改两者。

## 实际构建、行为和成本

- 独占 `candidate/perfsage-preview-unified.dll`：3445b83d31204ef7d50a97aa0c8270e7357e0f71c78f044c7f7aa9ebb884bf13；sidecar：51dc5a3eb98f9d3a8168a572e52af30d088ad7cd32077e07537537cb220983ce。
- 现有官方增量构建入口、O3/Werror、2 jobs、原 16 smoke 全部实际执行通过。总 548.78s，采样进程树峰值 987,144,192B；生产 26 cache hits / 47 dependent recompiles。原 smoke 编译参数维持官方配置，未降低库优化或验证要求。
- 原两个 comm 参数、7 个 source-production 函数、10 个 source/scope/来源路由/解析/恢复函数：**19/19 原函数原断言通过**，测试与三个固定合成 Trace SHA 保留；不是自报或旧 DLL。
- 真实 gen6 冷导入 PID85476 saved；独立新进程 PID85132 从保存事实恢复 reused；另新进程 PID90752 对 generation5 身份明确拒绝。fact-store 4 保持。跨进程 findings 只出现两个既有 `source_status.diagnostics.recovery_status` 的 saved→reused 审计差异，逐项验证后其余全部字段深等。
- 保留首版新探针误把上述审计差异计作完整对象不等的首失败（`source-checks/all-receipt.json`、日志与 `resume-differences.json`）。仅独占 revision2 探针修正这两个准确路径，未改任何原测试、语料、冻结期望或产品代码；原 19 不重复执行。
- R4 原字节测试 TU 实际 O3/Werror 编译并重链当前 73 个生产对象，5 组边界通过；完整新 C ABI 2 次实际调用、continuation 恢复和预取消通过。原 34 root admission、64 relation cap、180 state 端点、未知/不完整语义保持。
- 同一 R4 局部夹具 100 previews / 10000 无关线程：1,383,198us，29523B；旧 R4 单样本 1,250,979us，约 +10.57%，无预览算法变化，单点有噪声，不作为真实批量吞吐回归判断。冷原生 0.155s / 恢复 0.176s（含本合成任务后续计算），不声称恢复必然加速。构建、编译与运行分别有 receipt。

## 产物、复现与剩余

- 全部路径和 SHA 见本目录 `files.json` / `delivery.json`；`author-summary.json` 汇总实际调用、环境失败分类和成本；`source-phase-stopped.json` 是先行固定源声明，最终 writer-status 双绑 delivery 和本交接。
- 实际命令：`runtime/venv/Scripts/python.exe -X utf8 -B outputs/preview-unified-20261019/author/build_candidate.py`；随后 `run_checks.py` 集中运行；保留该批首探针 exit1。只对已保存冷资产执行 `check_sources_revision2.py --library <上述明确候选> --output <source-checks> --phase resume` 和 `--phase old5` 补证，没有重跑通过组。
- 仅 Windows 新 DLL 的原生验证；Linux `.so`/真实 Linux 部署仍待对应环境，不拿 DLL 冒充 Linux 可用。
- 作者全部检查进程已结束。A16 独立验收、A00 两份真实 raw 的 76795 对照和最终部署另登记，作者不代签独验，不自动开展下一任务。
