# R11 差异修复与集中验收

2026-10-17，Windows 10、Python 3.8.3，项目 LLVM clang++，生产 `-O3 -Wall -Wextra -Werror`，
4 路编译。使用独立、内容校验的原生源码快照，未替换人工验证服务的 R8 DLL，未改冻结文件。
这不是 Linux 或 4000 份真实 Trace 的验收结论。

## 修复与职责

- C++ 实际执行浅／深预算准入、精确身份授权升级和失败尝试保留；补齐跨轮参考身份、
  正常对照／参考升级、Fence 贡献刷新。真实浅测量不冒充完整检查，显式浅查询保留正向事实。
- C++ 保留候选支持和正式验证两套盘点；缺全局检查仍未知。跨单元已存在的正证据不因
  局部代表未选中而丢失，实际四组例中候选恢复为旧实现的 8 帧、正式影响保持 0。
- 恢复真实逐批比较契约及来源摘要；物理执行按采集组／用例／执行去重。Python 只消费
  保存的身份及结论，负责输入资产、采集建议、报告和发布，不重新求根因。
- 解析资产复用与依赖调查续查分开；真实续查仍验证旧收据。报告重放不再打开 Trace 求解。
  只读 probe 的事实摘要和位置判断进入 C++，Python 逐来源编排并清理自身临时资源。

## 结果与记录

| 项目 | 结果 | 产物（相对项目根） |
| -- | -- | -- |
| R11 集中回归 | 444 passed / 1 failed / 2 skipped | `outputs/parity-integration-20261017-r9/central-tests-r11.log` |
| 上项唯一失败所在人口专项 | 修正职责隔离后 21 passed / 3.58s | `outputs/parity-integration-r11-population-final.log` |
| 原生检查 | 9 组全部通过；包括原冻结分组的直接 C++ 投影 | `outputs/parity-integration-r11-grouping-smokes.log` |
| 版本 HTTP 流程 | 3 passed / 771.50s | `outputs/parity-integration-r11-http-tests.log` |
| 最终 wheel 标准 venv 安装 | execute 一次、reduce 一次、报告成功，Python 求解器调用被禁止 | `outputs/parity-integration-r11-final-installed.log` |
| 两份真实 SYS | 两路 succeeded；共享业务字段相同，严格 JSON false | `outputs/parity-integration-20261017-r9/real-sys-r11/` |

集中与专项覆盖 445 个不同通过用例，重叠用例不累加；并非伪称再次完成了零失败的全量重跑。
两项跳过为 Windows 无目录符号链接权限，不能据此声明真实 Linux 链接检查通过。

原冻结分组样例的 `signatures` 是分组投影的已验证输入，不是全量验证的覆盖证明。
新增 `native_grouping_oracle_smoke.cpp` 直接核对原文件的全部期望；完整 reducer 另验证
同一缺证据输入不会变成正式支持。没有用另一个受支持机制伪造反证，也没有更新冻结数据。

先前失败保留：R9 集中 23 failed / 404 passed / 2 skipped，R10 集中 3 failed / 438 passed /
2 skipped，日志分别为 `central-tests.log`、`central-tests-r10.log`。逐项修复涉及真实合并／
续查／全局候选／契约遗漏，旧 Python 私有 hook，新增合成输入不合法及上述跨层测试问题。
非标准 pip `--target` 安装曾因资源路径与 `sys.prefix` 不一致失败；标准隔离 venv 的最终包
重新安装验证通过，没有把该环境问题当作算法缺陷，失败日志仍保留。

100 对 100 为四组 A/B、10 用例、每例 5 执行、每 Trace 3 操作。200 Trace 和 600 操作
记录完整，包含变差、改善、持续丢帧和正常反例；实际目标／基线各 50 丢帧观测。
验证下载后分析、所有执行匹配、正常帧保留、角色投影、幂等、报告下载和完成后原始文件回收。
详见 `outputs/parity-integration-20261017-r9/version-r11-http-tests/v100/analysis-summary.json`。
HTTP 与集中套件并行运行，771.50s 是测试流程耗时，不能用它比较纯内核性能。

## 两份 SYS 对照的边界

| 链路 | 端到端秒 | 进程树峰值字节 |
| -- | --: | --: |
| 已保存旧 Python 记录，未重跑 | 341.3126 | 2,472,300,544 |
| R11 原生新进程 | 77.9451 | 1,330,098,176 |

耗时减少 77.16%，峰值内存减少 46.20%；未清操作系统文件缓存，Windows 单次测量。
对照包含业务编排与报告，不能等同于单独解析器的 TraceStreamer 对照。
真实输入在冻结配置下两路均为 0 检出丢帧，不能据空结论宣称非零真实根因完全等价。

原来的 22 项旧字段遗漏已补齐；剩余严格差异 143 项全部记录在
`real-sys-r11/complete-differences.json`，该文件未截断，`comparison-review.json` 逐项分类。
主要是新增审计／盘点、真实后端／覆盖说明、未知数量与已记录的闭合后代事实修复。
所有共享状态、指标、原因、组、正式组、范围、决策、优化、旧覆盖计数、来源身份／准入／
时钟字段对照相同。原始严格比较继续返回 1，不把它改成“完全一致”。

旧 Python oracle 暂留；在真实非零丢帧输出的对照完成之前不删除，当前人工验证服务不重启。
待验收：真实非零原因、Linux 部署与资源／链接行为、商用平台链路和 4000 Trace 规模。

## 复现命令

在项目根运行，实际 Python 与库路径按本机安装调整；测试库环境变量不涉及模型 API 配置。

```powershell
$env:PYTHONPATH="$PWD/src"
outputs/workbench-local/venv/Scripts/python.exe -m perfsage.vnext.build_native --compiler .toolchain/LLVM/bin/clang++.exe --output outputs/native-parity-check/perfsage.dll --incremental --jobs 4 --smoke-tests
$env:PERFSAGE_NATIVE_LIBRARY="$PWD/outputs/native-parity-check/perfsage.dll"
$env:PERFSAGE_INTERVAL_LIBRARY=$env:PERFSAGE_NATIVE_LIBRARY
outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_native_result_contract_parity.py tests/test_native_source_projection.py tests/test_native_source_probe.py tests/test_native_frame_matching_parity.py tests/test_native_population_oracle_parity.py tests/test_native_version_acceptance.py tests/test_case_execution_pipeline.py tests/test_report_adapter_contracts.py tests/test_agentic_trust_boundaries.py tests/test_saved_report_projection.py -q
outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_version_comparison_simulation.py -q
```

全部 31 文件的集中命令原文保存在
`outputs/parity-integration-20261017-r9/test-command-r11.json`，原生快照及源码散列在同目录
`source-generation-r11.json` 与 `build-r11/perfsage.dll.build.json`。真实 SYS 使用此前保存的
oracle，不需要再次运行旧路径：

```powershell
outputs/workbench-local/venv/Scripts/python.exe scripts/verify_native_unit_production.py F:/Pythonproject/trace/record_trace_20260929102121@141-174197374.sys --baseline F:/Pythonproject/trace/record_trace_20260929102143@163-243352058.sys --library outputs/native-parity-check/perfsage.dll --config outputs/e2e-effects-20261016/real-sys-config.json --workers 1 --oracle-audit outputs/e2e-effects-20261016/real-sys/audit.json --output outputs/native-parity-real-sys-check
```

最终安装包在 `outputs/parity-integration-20261017-r9/dist-r11-final/`，SHA-256 为
`bcb2c63c7a19ce260beaf31d7a70e74a4bb19597bd4dd1bd1c519577ac21ce0c`；核对 614 个源码成员
与当前仓库字节一致，其中原生源／头文件 104 个，无重复包成员。分析验证 DLL 为
`build-r11/perfsage.dll`；`validated-r11` 的 9 组原生检查使用同一生产对象、同一优化等级，
两者均未用于替换正在人工验证的 R8 服务。
