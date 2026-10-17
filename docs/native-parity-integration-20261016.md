# 原生一致性集成验收（2026-10-16）

本记录区分开发完成、生产 ABI 验证与旧路径删除，不把加载库成功视为分析一致。
本次不重新执行已记录的两份 SYS 的旧路径；341.3125785 秒基准保持不变。

## 职责与接线

- C++ 共用帧目录 → 行为／位置／事件锚点匹配 → 控制器查询真实基线参考 →
  覆盖校验后的状态、函数及资源差异 → 原根因规则。正常基线不成为目标影响。
- Python 冻结 SQLite marker counts／batch digest；C++ 计算历史权重并维护当前
  运行的增量历史；Python 逐原批次幂等写回，不计算相似度。
- 未标注片段采用有界两阶段：每来源盘点候选及保存事实资产，原生磁盘规划取得
  全局精确 MAD 与预算内代表，原业务批次复用资产分析。禁止全量 Store 同时驻留，
  也禁止将局部阈值结果相加冒充全局选样。
- 浅层观测保留查询深度与 selection_hint；分组、正式验证及影响统计分开。
  原根因名称、顺序不变，未知／未检查不变成正常或已排除。
- 续查的源快照、公开 token 与不可变原生收据一致；预算、visited、frontier
  进入原生指纹。调度前校验冻结的历史快照和全局片段计划，保留代际提交事务。

## 本地复现入口

```powershell
& outputs/workbench-local/venv/Scripts/python.exe scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --jobs 4 --cache-dir outputs/build-speed-20261016/after-cache --output outputs/parity-integration-20261016/build/perfsage.dll
$env:PYTHONPATH='F:\Pythonproject\PerfSage\src'
$env:PERFSAGE_NATIVE_LIBRARY='F:\Pythonproject\PerfSage\outputs\parity-integration-20261016\build\perfsage.dll'
& outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_native_frame_matching_parity.py tests/test_native_population_oracle_parity.py tests/test_native_window_oracle_parity.py tests/test_native_integration_parity_guards.py -q
```

两份 SYS 仅重跑原生链路的命令见 `scripts/verify_native_unit_production.py` 的
`--oracle-audit`；旧输入、配置、worker 和结果路径必须一致。完整差异审计只忽略
`elapsed_ms`／`stage_metrics`，统计所有差异，样例最多 100 条，不因截断判等价。

## 产物与门槛

产物放在 `outputs/parity-integration-20261016/`，构建日志位于
`outputs/parity-integration*-build.log`。旧完整结果保持在
`outputs/e2e-effects-20261016/real-sys/oracle/complete-result.json`。

尚未删除 Python oracle，尚未替换本机已启动服务的库。
4000 份真实数据的磁盘与内存规模验收不能由小型合成用例替代。

## 集中回归进度与真实缺口

- R2：6 组原生 smoke 通过。主生产／报告／操作套件 206 passed / 35 failed；
  大部分失败集中在同一 `frame_match` 空值访问和报告误入 Python 追加解释。
- R3：6 组 smoke 通过；主套件 217 passed / 14 failed（301.25 秒）；
  总体／分组 52 passed / 1 failed，后者是新增测试包装缺少收据 schema，修正为
  真实收据后单项通过（合计 53 项已实际通过）。窗口等 7 文件 101 passed /
  5 failed（44.22 秒），包含未闭合祖先内完整子帧的保存／恢复正例。
- R4 补修：指标业务配对独立于绘帧对应；基线参考使用自身操作绑定及诊断；
  C++ 窗口任务状态不以 ABI 调用成功代替分析完成；原约束停止动作保留审计；
  续查保留代际审计；分组历史投影保持保守身份；完成结果恢复检查 DLL 构建身份。

测试适配逐项说明，不将历史失败数直接沿用为当前缺陷数：缺少 sched_wakeup 的
合成等待不能声称完整 Sleep；旧 Python 私有 mock 不再代表生产原生查询；
无完整平台／应用身份的同名历史机制不能期待 known；Fence 反向多阶段链路的旧期待
遵循用户已确认的应用优先回滚。合法观测的缩略图可以在原因未明确时显示，不代表
因果已确认。冻结业务分组输出未重生成。

未闭合父点位的子帧保留是独立正确性修正，旧 Python 同样漏帧；独立官方
TraceStreamer 对照及输出影响见 `native-open-marker-descendant-fix.md`。
旧结果恢复不会静默复用另一 DLL 的收据。旧缓存阶段名称／Python query mock 与
当前整单元执行的差异须分开报告，不能伪造 parse/shallow 命中记录来消除测试失败。

原始测试、构建日志分别为 `outputs/parity-integration-*-r*-tests.log` 与
`outputs/parity-integration-r*-*build.log`。两 SYS 最终原生端到端测量仍待完成。

## 2026-10-17：版本级对比门禁

R7 原生构建的 7 组 smoke 已通过，构建用时 234.99 秒。包括共享全量事实时，
浅查请求不能执行深查依赖或消耗深查预算的实际查询验证。帧／匹配 31 项通过
（23.19 秒），总体／分组与跨用例隔离 60 项通过（26.43 秒）；这些是不同套件，
不将此前重复运行次数累加为覆盖量。

R7 主集成套件 254 项通过（288.77 秒），覆盖实际生产单元、报告投影、操作全集、
预算、原生依赖与恢复。版本级扩展检查随后发现的两项缺陷不在这批通过结论内：
跨单元操作占位污染状态，以及同执行多 Trace 的执行次数重复。

版本级验收独立于单 Trace 成功：目标 A/B、基线 A/B 各作为完整测试数据组，
覆盖多个用例、重复执行 ID、同名 Trace、正常反例及不完整比较。登记时的 side
不能覆盖分析请求的 dataset_roles；目录对应不能冒充已有逐帧证据配对。重复结果
发布、取消后迟到结果及已完成恢复均检查原生收据和输入身份。

24 Trace 合成任务已经完成并保留 72 帧及其操作绑定，仍须检查逐帧配对、操作状态
与执行数，不能以任务 completed 或帧总数相等替代版本对比正确。同组一次执行的
多份 Trace 不应增加执行次数，独立 A/B 组的同名执行应保留独立观测身份。
尚未把此轮版本级验收标记为通过，旧 Python 路径也尚未删除。

R8 修正按冻结 manifest 与 receipt 的来源集合过滤外单元操作占位，而不是一律
选择 observed 状态覆盖冲突；真正缺源记录仍保留。版本接入在 Python 冻结
`acquisition_group={dataset_id,selection_id}`，C++ 用该组与规范用例／执行身份
计数，不把按 Trace 生成的 planned/download 路径当作独立执行。没有可信组身份时
复用已知用例目录，身份不足仍保守保留来源边界。正常帧、异常帧及未测量帧各自保留。

Windows 长路径暴露了复制、拥有权检查与原生打开三处接线缺口。Python 输入与清理
使用既有 extended-path 适配，C++ `native_io_path.h` 仅转换 OS-facing 路径；
原始 source.path、acquisition_ref、SHA、收据与恢复的逻辑身份不变。覆盖 Trace 映射、
事实保存／恢复及 JSON 收据读取，不通过缩短测试目录规避问题，Linux 路径原样返回。

R8 固定库 `build-r8/perfsage.dll` 构建及 7 组 smoke 通过，用时 205.283 秒。
最终主集成 311 项通过（282.15 秒），帧／约束 35 项通过（17.45 秒），总体／分组／
事实热路径与封套 111 项通过（17.74 秒），版本专项 32 项通过（88.06 秒）。各套件
存在交集，不将数量累加为独立覆盖量。安装态实际执行 execute/reduce 并生成报告通过；
wheel 的 100 份原生源码／头文件完整且无重复，psutil 为基础依赖。
完整版本 HTTP 流程 3 项通过（454.55 秒）：正常基线、丢帧基线及 100 目标／100
基线，四个完整数据组、10 用例 × 5 执行、600 个全量操作帧。原接入角色都为 target，
分析请求再指定 baseline，核对最终角色、acquisition_group、执行与操作全集、目标影响
不混入基线、全部报告下载、幂等请求不重复下载，以及完成后删除原始下载数据并保留
结论。完整下载、分析、汇总验收通过，不是只检查数据库任务状态。

最终日志：`outputs/parity-integration-main-r8-tests.log`、
`outputs/parity-integration-frame-r8-tests.log`、
`outputs/parity-integration-population-r8-recheck-tests.log`、
`outputs/parity-integration-version-r8-gate-tests.log`、
`outputs/parity-integration-version-r8-http-tests.log`。
100 对 100 的汇总位于 `outputs/parity-integration-20261016/version-r8-http-tests/v100/analysis-summary.json`。

新增加的事实热路径测试原先期望旧 Python 丢弃闭合子树，已按独立官方 TS 验证过的
闭合子树契约明确补入唯一那条完整记录；前 300 条树节点及其他 29 个顶层字段仍逐字段
比较，保存／恢复字节比较仍在。没有重新生成冻结分组输出或借此放宽其他差异。

## 最终两 SYS 测量与交付边界

同一两份 SYS、同一冻结配置、单 worker，仅新跑 C++ 路径；旧 341.3125785 秒记录
没有重跑。新进程端到端 70.7383653 秒，进程树峰值 RSS 1,331,118,080 字节
（1.2397 GiB）；旧记录 2,472,300,544 字节（2.3025 GiB）。本次样本时间下降
79.27%，RSS 下降 46.16%。原生实际调用为一次 execute 与一次 reduce，禁止的
Python 计算入口没有被调用。没有为了省内存降低优化等级或删除已用事实。

这是 Windows 单次实测，未驱逐 OS 文件缓存，不能推广为 Linux 或 4000 份真实
Trace 的稳定吞吐保证。两份 SYS 在该冻结雷达配置下均无 jank metrics：两路的
status、metrics、findings、groups、formal_groups、scope_views、decisions、
optimizations、来源身份与原覆盖计数相同，但不能因此证明真实逐帧根因全等。

完整 JSON 严格比较仍为 false：共 90 处差异，63 个新增字段、22 个旧字段缺失、
5 个其他差异（指纹、匹配算法标记、限制说明及输出目录）。原始差异未删除、未用
忽略列表伪造等价。旧来源诊断／匹配投影的兼容收尾与显式 oracle 删除仍需完成；
当前是通过本轮集成／版本门禁的真实数据试用候选，不宣称严格全字段一致或旧路径
删除已经完成。本次没有替换已运行服务的库。

实测产物：`outputs/parity-integration-20261016/real-sys/audit.json`（完整差异），
同目录 `comparison-review.json`（共享业务字段与边界），
`outputs/parity-integration-real-sys-r8.log`。安装包位于
`outputs/parity-integration-20261016/dist-r8-final/perfsage-0.1.0-py3-none-any.whl`；
包验证为 100 份原生源码／头文件完整，无重复；本机安装态验证使用显式固定 R8 DLL。

```powershell
$env:PYTHONPATH='F:\Pythonproject\PerfSage\src'
outputs/workbench-local/venv/Scripts/python.exe scripts/verify_native_unit_production.py F:/Pythonproject/trace/record_trace_20260929102121@141-174197374.sys --baseline F:/Pythonproject/trace/record_trace_20260929102143@163-243352058.sys --library outputs/parity-integration-20261016/build-r8/perfsage.dll --config outputs/e2e-effects-20261016/real-sys-config.json --workers 1 --oracle-audit outputs/e2e-effects-20261016/real-sys/audit.json --output outputs/parity-integration-20261016/real-sys
```

该命令严格比较发现上述差异时返回 1，不代表本次原生执行失败；两路 success=true、
status=succeeded 与 raw equivalent=false 分别记录，不混为“已通过完全一致性”。
仍待真实环境验收：Linux 构建和部署、商用 Fence／雷达链路、非零丢帧真实原因、
4000 Trace 的目录／内存／磁盘规模，以及操作系统进程崩溃恢复（本轮验证的是实际取消恢复）。

当前原生任务遵循已确认的“完成后清理解析工作数据”生命周期。不能继续用旧
`shallow_observations/deep_query/investigate` Python 阶段命中数描述整单元执行。
`run_status` 明确展示 C++ interval 执行与 native checkpoint 原因；无 `resume`
的 benchmark 每次重新执行分析，模式标为 `fresh_analysis_warm_filesystem`，
只表示未清 OS 文件缓存，不再声称已清掉的应用解析缓存仍为热缓存。明确恢复已完成
任务时检查 source/config/kernel 三类身份后复用结论；未完成任务仍保留恢复事实。
