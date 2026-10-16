# 原生交接统一集成与验收记录

日期：2026-10-16。状态：集成代码已落地，**完整输出等价门禁未通过**。
本记录不能作为删除 Python oracle、覆盖生产 DLL 或发布全量迁移的依据。

## 已集成内容

已一起核对 native-analysis-agent-1/2-handoff 和 native-parallel-1/2/3/4-delivery。
控制台子进程与 run_trace_vnext 共用 native_execution，单元内部的来源、时钟、
范围、操作、查询、联合调查、依赖续查、逐样本验证与统计在 C++ 执行。
跨单元使用原生 reduce；Python 保留输入准备、恢复/发布事务和报告信封。

- 原生来源时钟支持文件名 @ 前北京时间和首事件锚点、显式同步点优先及冲突状态。
  操作 Unix 微秒保留整数精度，跨来源/执行 ID 复用同一匹配逻辑。
- 官方导出绑定工具/配置和原始 SYS 补充源身份；只补读元数据，不再建第二份
  完整调度/函数事实。缺少补充证据不解释成已检查或正常。
- SYS filemap 数值解码器由选择扫描和完整事实构建共享，直接进入 C++ Store，
  不经 Python SQLite 回灌。大于 INT64_MAX 的 inode 保留 ino_text，ino 为 null；
  dev、folio 页数、原始字节偏移、顺序及恢复后最终 IO 证据均有测试。
- 窗口保留冻结 row/window、原生找帧选择和 markers；启动保留唯一应用匹配、
  观察到的里程碑及缺失/歧义状态。找到应用帧不等于证明物理呈现。
- Fence 调查生产逐窗口贡献收据；缺 gap、未检查或覆盖不足不发放 complete。
  全局统计通过既有 C++ 覆盖内核重新计算，不叠加分片比例。
- 续查接冻结适配器，保存实际 frontier、eligible IDs 和预算账本；同 grant 重试
  不重复扣预算。模型候选与正常/历史验证 finding 不混入业务确认影响。
- 修复空函数表的输出缓冲区、缺预算收据、正向已测工作被无关缺失覆盖抹掉、
  任务执行状态被解释不足降级、正常控制泄露进业务 findings 的问题。
- AOSP frame-duration 指标沿用旧检测器的字符串 TID 身份；保留 top_function 与
  causal_function 的不同用途。操作帧全集的归属通过索引传入问题 finding 和报告，
  不增加第二套时间匹配规则，也不进行全量两两比较。
- 外部指标提供方 source_id=external 与实际 location.trace_id 分开；文件名别名
  只在来源侧和唯一身份约束下解析，未知/歧义不强行配对。

## 环境与最终候选

Windows 10 x64，Python 3.8.3，工作区 Clang C++17，生产对象使用
`-O3 -Wall -Wextra -Werror`。Linux 构建、商用设备和真实大规模语料未在本机验收。

候选：`outputs/native-source-integration-20261016/perfsage_intervals.dll`

SHA-256：`02f0972dc1aba8be5fdec0afafddddf3deac868788a110ca7cc39ac14073f983`

最终构建日志：`outputs/native-source-integration-build-release-check.log`。
相邻 `.dll.build.json` 记录编译参数、所有源码/头哈希和产物哈希。
构建器拒绝编译期间源码变化的混合代际，之前被拒绝的构建不计为通过。

## 通过、失败和未验证

| 项目 | 结果 | 产物 |
| --- | --- | --- |
| 同生产对象的六组 C++ 行为测试 | 全部通过；没有 ABI stub | build-release-check.log |
| 16 个文件的 Python 集中回归 | **134 passed / 1 failed**，无跳过 | native-source-integration-final-tests.log |
| 控制台真实子进程三种输入方式 | 全部通过，包含 prepared 操作与 IO 映射 | 上述回归日志 |
| 源码 run_trace_vnext | succeeded，实际生成报告 | native-source-integration-cli-final.log |
| wheel 构建与独立 venv 安装、运行 | 成功；运行实际导入已安装模块 | wheel-final.log / install-final.log / installed-final.log |
| UML 权威源和八张图校验 | 119 类、8 视图通过 | native-source-integration-uml-final.log |
| git diff --check | 通过；Windows 行尾提示保留 | native-source-integration-diff-check.log |
| 完整新旧 JSON 对照 | **不等价**，未重生成冻结基线 | native-source-integration-e2e/audit-final/audit.json |
| Linux / 厂商真实 Trace / 4000 份规模 / 真模型 | 未验证 | 不以合成测试替代 |

上表日志均在 `outputs/` 下，省略的统一前缀为 `native-source-integration-`。

唯一失败是 `test_vnext_packaging.py::test_installed_verification_runs_complete_workflow`。
它仍暴露缓存审计、ZIP/二进制转换覆盖字段、reconciliation 对账包、Codrax/IO 工具
磁盘产物及其他完整工作流检查的接线/兼容缺口。不是因为已有模块测试不引用改动
文件就可以排除的失败；没有删除、跳过或改成预期失败。

完整 JSON 对照仍缺旧 coverage、analysis_pruning、application_resource_lenses、
模型运行摘要等字段，决策审计结构和详情文本也有差异。它们不能通过填默认空对象、
固定计数、复制另一机制结论或修改 oracle 输出来关闭。

## 同一输入的端到端测量

仅使用已提交的合成 fixture `fact-scope-complete.ftrace` 的副本，两入口分别运行于
新进程，配置相同，模型和官方外部转换关闭，workers=1。没有清除 OS 缓存，顺序为
oracle 后 native，因此不是冷缓存测量，也不代表真实设备或 4000 Trace 吞吐。

| 入口 | 完成状态 | 分析至报告耗时 | 进程树采样峰值 RSS |
| --- | --- | --- | --- |
| 显式旧 oracle | succeeded | 3.861758 s | 82,006,016 bytes |
| 原生生产入口 | succeeded | 2.582352 s | 82,235,392 bytes |

原生入口实际调用一次 execute、一次 reduce，Python 中间计算函数被探针禁止。
该样例的 metric_id、observation_id、五态时长、unknown、首机制、首状态和函数相同：
Running 50ms、unknown 50ms，function_load / supported。
完整输出仍不等价，故此处只报告测量值，**不作为等价提速验收通过**。
20ms 采样可能遗漏瞬时峰值；尚未完成受控冷/暖缓存重复试验。

## 可复现命令

在仓库根目录执行，先设置 `PYTHONPATH=src`，实际 Python 为
`outputs/workbench-local/venv/Scripts/python.exe`。

```powershell
python src/perfsage/vnext/build_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --output outputs/native-source-integration-20261016/perfsage_intervals.dll
$env:PERFSAGE_NATIVE_LIBRARY=(Resolve-Path outputs/native-source-integration-20261016/perfsage_intervals.dll).Path
$env:PERFSAGE_INTERVAL_LIBRARY=$env:PERFSAGE_NATIVE_LIBRARY
python -m pytest -q --basetemp outputs/nsiv-reproduce tests/test_native_parallel_1_sources_scopes.py tests/test_native_parallel_2_resource_fixture.py tests/test_native_parallel_2_investigation_source.py tests/test_native_parallel_3_continuation.py tests/test_native_parallel_4_population_history.py tests/test_native_source_preparation.py tests/test_native_main_projection.py tests/test_native_unit_orchestration.py tests/test_native_unit_boundary.py tests/test_native_unit_sources_production.py tests/test_runtime_native_receipts.py tests/test_runtime_native_analysis_child.py tests/test_sys_filemap.py tests/test_sys_native_facts.py tests/test_native_session_evidence.py tests/test_vnext_packaging.py
python scripts/verify_native_unit_production.py outputs/native-source-integration-e2e/record_20261016080000@1.ftrace --library outputs/native-source-integration-20261016/perfsage_intervals.dll --config outputs/native-source-integration-e2e/analysis-config.json --workers 1 --output outputs/nsiv-reproduce-audit
```

测量配置和输入是合成产物，不含真实 Trace 或私人配置。未替换默认 DLL、未重启
运行服务、未自动打开报告、未提交 Git；现有未提交工作继续保留。
