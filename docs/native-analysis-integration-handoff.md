## 2026-10-16 主控制器接线进度（未集中验收）

新增独立整单元 ABI 1、C++ analysis_unit/unit_json 和 Python native_unit/native_execution。
实际 engine/analyze/续查、window_tasks 三种任务族、run-windows/启动兼容入口已写入
共用执行器；缺 ABI 明确拒绝，无旧 Python 默认回退。旧求解仅暂存为私有 oracle，
完整对照通过后统一删除。

已加入有序单元检查点、执行/发布分锁、构建与来源身份、预算透传、取消/迟到拒绝、
续查提交日志及原生事实保留条件。构建、安装清单、doctor 同步。三个模块必须同时
满足 docs/agent-tasks/native-completion-integration-io.md；首次检查仍有文件引用归并、
续查资格、恢复资产和完整旧 schema 等交付缺口，不能用缺省字段包装成完成。

主文件 C++17/Wall/Wextra/Werror 语法检查通过，Python 修改语法检查通过。新增
tests/test_native_unit_boundary.py 和 test_native_unit_orchestration.py，行为测试未运行；
按用户要求等待模块齐备后集中构建/验收。未替换默认 DLL 或重启服务。以下验收数字
只属于前轮显式窗口候选库，不能套用到当前新接口。

## 2026-10-16 依赖模块集成更新

`analysis_dependencies` 已加入 CMake、命令行构建和安装态原生源码资产；显式窗口
会话已接入受控递归调查与嵌套子结论。`ScopePacket` 拥有借用列的生命周期，多个
不连续贡献区间分别取证，子节点自身 Sleep 从根因选择中排除。新增 `DependencySource`
按来源代际复用状态／等待／查询索引，并借用会话已有线程索引，不经 Python 传递事实。

合并中修正了空调度窗口访问未计算选择结果、多段 Sleep 聚合成员索引错误、候选影响
字段误用测得影响三项问题。原生独立 smoke 覆盖递归、循环、预算、取消、未知及
postAndWait 分区；分区接口通过不等于生产联合线程调用链已接通。

当前不是全部迁移完成：自动普通帧／Fence／启动、操作与版本对应、统一补充调查收据、
报告统计与恢复的整单元生产路径未接通。`production_ready=false` 和相关失败门禁保留；
未删除在用的 Python 求解路径。以下旧记录是先前候选库的历史验收，不代表最新集成库。

最新候选库 `build/perfsage-integrated-session-v4-20261016.dll`：集中检查
141 passed / 1 failed，见 `outputs/native-integrated-20261016/regression-v4.xml`。
唯一失败是 `test_migration_gates_are_reported_and_not_silently_completed`，缺项为
whole_case_comparison 和 supplementary_investigation；不删除或 xfail 该门禁。
独立原生 smoke（含复用和取消恢复）通过，wheel 安装后实际原生等待链调用通过，见
同目录 `installed-smoke.json`、`artifact-hashes.json`。wheel 摘要为
b775577da1e8b3787635405bcab99241b3c80712c70320a438bd97f50abda1cc。
本机 Windows、Python 3.8.3、Clang 22.1.7／C++17／O3；Linux 商用部署未验证。

复现命令（PowerShell，先创建 basetemp 父目录）：

```powershell
outputs/workbench-local/venv/Scripts/python.exe scripts/build_vnext_native.py --output build/perfsage-integrated-session-v4-20261016.dll
$env:PYTHONPATH='src;tests'
$env:PERFSAGE_NATIVE_LIBRARY=(Resolve-Path build/perfsage-integrated-session-v4-20261016.dll).Path
$env:PERFSAGE_INTERVAL_LIBRARY=$env:PERFSAGE_NATIVE_LIBRARY
New-Item -ItemType Directory -Force outputs/ni16 | Out-Null
outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_native_parser_session_integration.py tests/test_native_fact_contract_followup.py tests/test_sys_native_facts.py tests/test_native_analysis_session.py tests/test_native_session_evidence.py tests/test_native_session_dependencies.py tests/test_native_analysis_equivalence.py tests/test_sys_trace.py tests/test_sys_cpp.py tests/test_sys_filemap.py tests/test_sys_ordered_decoding.py tests/test_sys_parse_telemetry.py tests/test_architecture_v1_design.py tests/test_vnext_packaging.py -q --basetemp outputs/ni16/recheck
```

同批真实 SYS 的最新显式窗口审计：`outputs/native-integrated-20261016/real-primary/result.json`。
两份均 query_parity=true、primary_field_parity=true；比较的是事件数、状态／未知量和
首根因 state/mechanism/status/candidate_impact_ns/function，不是完整结论文档等价。

| 真实输入 | 原路径秒 | 原生秒 | 原路径峰值 RSS 字节 | 原生峰值 RSS 字节 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 107.215 | 24.859 | 1671954432 | 1784123392 |
| 2 | 92.105 | 25.152 | 1374638080 | 1448873984 |

采样间隔 100 ms，记录进程树 RSS，缓存／机器负载未受控；原生内存均高于原路径。
首次父进程以流式 SHA256 冻结旧 oracle 要求的身份，独立记录在计时前，不能冒充冷缓存。
审计命令（输入清单为本地私有产物，未提交真实数据）：

```powershell
outputs/workbench-local/venv/Scripts/python.exe scripts/verify_native_parser_integration.py --request outputs/agent1-integration-20261016/real-inputs.json --library build/perfsage-integrated-session-v4-20261016.dll --output outputs/native-integrated-20261016/real-recheck --primary
```

并非“只剩一个小问题”：该失败是整项迁移的门禁，覆盖多个尚未交付的生产职责。
后续必须补齐原生范围计划、联合线程装配、对比与操作匹配、调查收据、统计和结果契约，
再从工作台与 run_trace_vnext 的粗粒度边界接入；不能用开关把两个 coverage 值改为 true。


# 原生单次分析集成交接（2026-10-16）

当前是迁移实现，不是已完成的生产替换。Python 编排粗粒度分析单元；单元进入 C++
后不得返回 Python 继续选范围、补事实或裁决根因。控制台和 CLI 仍保留旧生产入口，
`production_ready=false` 未解除。冻结基线未更新。

## 第 3／5 项当前落点

- `native/analysis_evidence.h/.cpp`：选中范围的紧凑证据装配；复用既有 frame、
  mechanism、supplementary 和 public 内核，不重写其因果裁决。
- `native/analysis_session.h/.cpp`：迁移验证 ABI 2，SYS 输入到显式线程窗口结论
  的一次执行；来源、数据集、执行、目标／基线身份随结果保存，结果顺序按请求还原。
- `src/perfsage/native_analysis.py`：冻结请求校验与编码、一次 execute、最终结果读取
  和释放。没有中间事实查询或 Python 分析回调；拒绝负预算／布尔预算／整数溢出。
- `native/public_mechanisms.h`：既有公开机制 ABI 的共享原生声明，没有改变计算规则。
- 构建器、CMake 和 wheel 源码清单已包含新模块。参考构建显式排除会话能力；
  不允许因为缺 ABI 静默改用 Python 分析。

每个来源按需缓存每个线程的原生查询索引，多个窗口共享该索引；不再逐窗口重新注册
整份函数树。调度与频率范围使用二分定位。`source_metrics` 在最终结果中报告解析时间、
分析时间、线程索引数量和窗口数；它不是进度控制回调。

## 与解析及依赖 Agent 的边界

解析 Agent 继续拥有 `fact_store`、SYS 解码和完整事实语义。集成对这些文件只添加了
SYS 新事实段的 `PERFSAGE_REFERENCE_PARSERS_ONLY` 条件编译，以及暂未使用整数
helper 的 `maybe_unused` 标记。不要用整份旧文件覆盖其进行中的修复。

依赖 Agent 应提供独立的原生依赖模块，复用 source query session、sleep source execution
及现有帧内核的预算／循环／优先级语义。集成入口在 `analysis_session`；不要修改该文件
或从 Python 驱动依赖查询。其输入应借用同一来源代际的事实与线程索引，结果应保有
可供 `PerfsageFrameNode` 使用的子作用域、贡献区间、等待事实及所有权。联合线程须
遵循 postAndWait 责任转移，不把主线程 Sleep 和 RenderThread 工作叠加计算。

第 4 项验收 Agent 请对 ABI 2 执行真实行为比较，不依赖原型的旧 ABI 1。测试不能把
`migration_validation_only` 当作生产成功，也不能仅验证 C 函数被调用一次。

## 尚未满足的生产门禁

- 原生依赖交付与完整联合线程取证，包含受控递归和取消。
- 普通帧／Fence／启动自动选择、操作归属及多个执行 ID 的完整单元路径。
- 目标／基线原生对应、完整统计投影及补充调查的统一证据收据。
- 输入身份验证、检查点与恢复、部分失败和迟到结果的既有语义。
- 控制台和 run_trace_vnext 的实际生产接入、完整输出等价、同批真实 Trace 的
  端到端耗时与进程峰值内存验收。

上述门禁未通过前，不删除生产 Python 求解路径，不宣称解析／结论全链路已替换。

## 本轮验证

候选库：`build/perfsage-native-evidence-20261016.dll`。
参考解析库：`build/perfsage-native-evidence-reference-20261016.dll`。
产物目录：`outputs/native-evidence-integration-20261016/`。

wheel 构建与独立 venv 安装通过；安装态模块、share/native 源码定位及 ABI 2 真实执行
通过，见 `installed-smoke.json`。源码、DLL 与 wheel 摘要见 `artifact-hashes.json`。
本机为 Windows、Python 3.8.3、Clang C++17／O3；未声称 Linux 安装或真实规模验收。

```powershell
outputs/workbench-local/venv/Scripts/python.exe scripts/build_vnext_native.py --output build/perfsage-native-evidence-20261016.dll
$env:PYTHONPATH='src;tests'
$env:PERFSAGE_NATIVE_LIBRARY=(Resolve-Path build/perfsage-native-evidence-20261016.dll).Path
$env:PERFSAGE_INTERVAL_LIBRARY=$env:PERFSAGE_NATIVE_LIBRARY
outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_native_analysis_session.py tests/test_native_session_evidence.py -q
```

专项 20 passed，见 `session-final.xml`。包含 7 类根因与现有实现的机制／状态对照、
Java／D／IO 明细、GC／网络补充、平台优先级、Binder 父节点、Running 阈值、
数据库补充不覆盖首根因、公开布局机制的父上下文、缺失调度、身份顺序及索引复用。
这不是完整报告等价验收或真实 Trace 性能结论。

较大检查首轮为 92 passed／3 failed，共 95 项，见 `results.xml`：新增优先级测试错误地
把“等于阈值”当作不足，已修正测试为严格大于；未修改原有规则。另两项在改造前的
`perfsage-public-lock-markers-20261015.dll` 上也能复现，见 `prior-kernel.xml`：

- `test_wait_chain_decisions_are_native_and_projection_does_not_reenter`：嵌套 Sleep
  的父结论为 supported，但详情中的子机制为 unknown，尚未解决，须与依赖迁移核对。
- `test_complete_outputs_match_pre_refactor_rules`：`io/no_identity` 的冻结哈希不同。
  当前内核以已测得的 IO 调度等待为支持，文件身份只细化归因；需核对之前有意的业务
  变更和旧基线适用范围。未修改或重生成冻结文件，不把失败算作通过。

最终扩大检查 `regression-final.xml` 为 96 passed／3 failed，共 99 项。除上述两项外，
`test_installed_verification_runs_complete_workflow` 在较长 basetemp 下的
binary_trace_conversion 失败：子转换器向超过 Windows 常规路径长度的 `.trace.tmp`
写入时收到 FileNotFoundError。保留原失败产物；短路径复测见
`short-path-verification.xml`，不能用缩短路径宣称产品支持任意 Windows 长路径。
短路径复测实际 1 passed（53.35 秒）；未改变转换规则或原测试断言。

集成期间已看到依赖 Agent 新增 `analysis_dependencies.h/.cpp`，其中定义了
`PreparedDependencyFrame`、`DependencyNodeFacts` 和原生帧构建回调。该模块尚未纳入
本轮候选库及上述验收结果；下一步需将单作用域的局部变量提升为有明确生命周期的
原生帧 packet，并支持它返回的多个不连续 scope。禁止为了接通而仅查询它们的包围
区间，否则会把未归因的间隙算入子结论。此处是明确的待接入工作，不声称已完成。
