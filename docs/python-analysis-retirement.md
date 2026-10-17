# Python 分析控制器退役

2026-10-17，用户完成真实数据检查并授权开始删除旧 Python 分析路径。

本轮删除 `vnext.engine` 中三个完整旧入口：普通分析 oracle、分批汇总 oracle、
续查 oracle，以及只由这些入口使用的八个辅助函数。普通运行、窗口、启动、版本
分批和续查继续通过已有 `native_execution` 调用完整原生单元；没有新增回退。
删除清单与行数见 `outputs/python-controller-retirement.json`。

保留 Python 的数据接入、运行调度、取消、检查点读写、Catalog 历史存储、受控模型
交互和报告发布。旧检查点与保存报告仍按既有兼容协议读取，不能因为清理控制器
而删除这些恢复数据。C++ 根因规则、事件解析、缓存版本及冻结输出没有修改。

这不是删除整个 `analysis` 包：其中仍有报告标签、证据格式化、原生绑定，以及
被显式对照测试或兼容读端使用的函数。后续文件级清理应继续核对实际消费者，不能
把报告组合、输入装配或存储兼容误当作旧求解器一起删除。本轮不将旧求解器复制到
其他包，也不建立第二套可独立演进的分析实现。

故障注入测试改为真实的 `native_unit.execute/reduce`、原生结果投影及发布边界。
取消测试在实际原生执行返回后提出取消，再验证终态、未发布结果与显式恢复。
进程崩溃验收脚本同样在原生调用边界注入退出，不再修改不可达的旧调查函数。

`scripts/verify_native_unit_production.py` 默认仅运行原生链路；未提供历史审计时，
`equivalent=null` 明确表示没有执行对比。`--oracle-audit` 仍可复用已保存的历史
结果、耗时和峰值内存，并继续检查输入、配置和 workers 身份。`--child oracle`
已移除，不能再借基准脚本恢复旧控制器。历史 341.31s 记录不重跑、不重写。

验证和部署：本轮 Python 删除不要求重编已有同版本 DLL。验证使用已构建的
`outputs/conclusion-orthogonality-r13-final/perfsage.dll`，实际执行原生 ABI。
安装包同时补齐漏列的 `conclusion_impact.h` 和 `unit_content_paths.cpp/.h`，
保证从安装包构建具有完整依赖。服务更新仍通过项目现有 update 流程安装并重启，
单纯刷新浏览器不会替换已安装代码。本轮不自动打断人工验证中的服务。

回归命令清单与日志位于 `outputs/python-controller-retirement/`；包括原生入口、
版本多组／多执行操作对比、窗口／启动、取消恢复、报告和工作台回归。


## 本轮验收结果

- Windows、Python 3.8.3；使用已有 R13 DLL（SHA256
  `f7b766963c3ec38df474dac88630a7eef9c2f846fb13737e41556af04b3765af`），没有重建计算内核。
- 定向复测 **86 passed，146.38s**；原生失败不回退、取消、未完成用例恢复、已提交
  用例不重算、发布失败恢复、保存报告、安装清单、原始分组字段对照均有行为覆盖。
- 原生与工作台合并首轮：**1446 passed / 22 failed / 3 skipped，2583.05s**。
  其中 7 项已修正并包含在上述 86 项复测中：4 项新增证据审计字段，1 项新基准
  用例缺少明确检测模式，2 项旧 Python 解析池断言迁至真实原生用例恢复边界。
  未重跑整组，不声称全量全绿。以下 15 项仍失败，没有把它们全部认定为无效测试。
- 2 组目标共 100 份、2 组基线共 100 份真实原生合成对比通过：10 个用例、600 条
  操作记录；来源下载、任务提交、分批执行、报告与清理实际运行。记录在
  `outputs/python-controller-retirement/pytest/v100/analysis-summary.json`。
- 安装态非零帧分析完成，实际调用 `execute`、`reduce`，生成报告且旧三个控制器
  不存在。wheel 位于 `outputs/python-controller-retirement/package/dist/`，643 个成员，
  SHA256 `4818b44967c33298f0f821af77f5482946de5b45c941c5a5eec2766a0e9296ba`。
- UML 权威模型与派生图同步，124 个类型／8 个视图校验通过；相关 diff 检查通过。
- 本轮未触碰的 `unit_content_paths.cpp` 与 R13 验证快照还有外部修改；本次验收
  不代表该新增 C++ 修改已重建验收。Linux、商用真实 Trace 和该新增内核修改另验。

### 未关闭的工作台失败

下表是观察到的触发点，不据此直接判定实现或测试哪一方应改；继续删除窗口／启动
兼容模块前，需单独核对这些业务和恢复差异。

| 范围 | 数量 | 当前失败依据 |
| --- | ---: | --- |
| 默认 Codrax 准入 | 1 | 请求返回 202，测试预期不可用时返回 503 |
| 自动启动与恢复 | 3 | 状态 failed/completed 差异；无启动未抛 ValueError；检查点缺少旧 mode 字段 |
| HTTP／调度基准 | 1 | 基准自身 results_only 检查失败 |
| Agent 留存指标清理 | 1 | 指标目录清理后的留存文件不存在 |
| 阈值配置传递 | 1 | 测试向 worker.submit_analysis 传入 None Store，访问 db 失败，未进入检测内核 |
| Excel 本地／HTTP 启动 | 2 | 实际 partial，预期 completed |
| Fence／启动服务与直接入口 | 3 | Fence completed/partial 差异；启动完成时长 500/400ms 差异；Fence 取消恢复终态差异 |
| 延迟下载／容量 | 2 | 容量失败前发生下载；重试后 completed 与测试预期 failed 不同 |
| 版本格式验证 | 1 | 无 version_preparation_failed，需核对准备与实际下载阶段的职责变化 |

逐用例 ID 见 `outputs/python-controller-retirement/acceptance-summary.json`，原始错误
全部保留在 `regression.log`。冻结 JSON 不修改；尚未证明这些失败全部与删除无关，
也不通过恢复旧求解器使它们通过。

### 复现定向验收

在已配置原生库的项目环境运行（Windows 本轮解释器为
`outputs/workbench-local/venv/Scripts/python.exe`）：

```text
python -m pytest tests/test_python_analysis_retirement.py tests/test_run_pipeline.py tests/test_run_validation.py tests/test_shared_analysis_pipeline.py tests/test_vnext_packaging.py tests/test_native_population_oracle_parity.py -q
```

整组命令原文在 `outputs/python-controller-retirement/test-command.json`；定向日志为
`control-accepted.log`，安装态日志为 `installed-smoke.log`。新机器复现时需替换本机
绝对路径与 DLL 为该平台的原生库。服务本轮未重启，运行中的安装态不会随源码修改自动替换。

### 15 项失败的逐项复核（第二批）

上述失败数量是第一批的历史结果，不能当作当前失败数。第二批命令与输出保存于
`outputs/python-controller-retirement/followup/focused-r2-command.json` 和 `focused-r2.log`。
本批没有修改冻结输出或根因规则，也没有恢复旧 Python 求解入口。

| 原失败 | 判定与处理 |
| --- | --- |
| 默认 Codrax 不可用应拒绝准入 | 过时预期。当前 deterministic-native/1 准入禁用模型，配置工具不应阻断确定性分析；验证原 profile 不被改写，冻结请求仍禁用工具。 |
| 自动启动没有发现候选 | 测试样例缺少扫描所需 activityStart。改用有完整生命周期、绘帧身份和提交标记的原生合成样例；缺调度事实仍部分完成，不能伪称已观测呈现。 |
| 无启动必须抛 ValueError | 旧异常契约。实际任务返回持久 failed 及空启动清单，验证没有把普通 doFrame 当启动。 |
| 自动启动崩溃恢复 | 注入了已不调用的 Python 函数。改为第二个真实原生单元执行时中断，验证首个检查点不变且恢复只执行未完成单元。 |
| 基准 results_only | 基准采样竞态。任务终态早于进程退出和后台清理；等待已完成进程退出，再执行真实清理并采样，不放宽留存断言。 |
| Agent 运行指标消失 | 实现缺陷。codrax-metrics 是小型监控结果，不能作为可再生解析缓存删除；保留来源身份校验和清理后指标读取测试。 |
| 阈值传递 None.db | 测试夹具缺真实存储。改用最小 Store，继续检查实际提交的阈值与 profile 不可变性。 |
| Excel 启动 local/http 两项 | 过时完成状态。输入有启动／提交证据但调度取证不足，保持 partial；核对匹配、完整窗口边界和非呈现声明。 |
| Fence 服务／直接入口、取消恢复两项 | 过时终态。实际原生窗口已完成，恢复不应人为降级；服务与直接入口仍逐字段对照。 |
| 启动 400/500ms | 过时起点。既有窗口输入以 Excel 的 1000ms 为观测起点，不能偷偷移动到 1100ms bindApplication；核对范围至 1500ms。 |
| 已知容量不足仍开始下载 | 实现缺陷与夹具身份不足。明确同用例执行目录，复用 case_scheduler 的容量判定，在 fragment inventory 前预检整批；不以全选择总量限制流式任务。 |
| 下载失败却 completed | 模拟引擎缺陷。伪引擎忽略 failed 来源，task_status 又固定 completed；改为反映 partial，验证成功文件留存及只重试失败文件。 |
| 哈希验证后格式必须在准备阶段失败 | 过时阶段归属。准备只做快速登记，实际格式由内核解析；测试继续执行真实内核，检查无事实、无根因且有无效输入提示，不能以哈希正确证明 Trace 有效。 |

第二批继续删除 `_run_startup_traces_oracle`、`_run_startup_rows_oracle`、
`_run_window_rows_oracle`，共 299 行旧执行函数。公开兼容适配入口仍委托
native_execution；报告 HTML、输入读取、下载、检查点兼容读端保留。
仍被独立测试和兼容消费者引用的底层辅助模块没有整包删除，不宣称全部 Python
分析辅助函数已清除。删除清单在 `outputs/python-controller-retirement/second-deletion.json`。

第二批定向集中验收为 **42 passed / 0 failed，186.32s**，覆盖原 15 项、退役入口
防回退及驻留调度。第一轮隔离目录过深，两个测试的 `.part.capacity.writing`
超过 Windows 路径长度限制而报 FileNotFoundError；原日志保留为 `focused.log`，
不计作分析缺陷或成功验收。短隔离根 `outputs/pr15-r2` 重跑后全部通过。

另跑 2 组目标共 100 份、2 组基线共 100 份原生端到端版本对比：
**1 passed，482.92s**，10 用例、600 操作，实际下载、分批分析、报告及清理通过。
产物在 `followup/v100/v100/analysis-summary.json`，测试日志 `followup/v100.log`。
安装态 wheel 的三个新增退役入口均不存在，非零帧样例实际调用原生 execute/reduce
并成功生成报告；见 `followup/package/summary.json` 与 `followup/installed-smoke.json`。
本轮未改 C++，验收使用已有 R13 构建；不代表其他在途原生源码变更已经构建验收。
运行中的服务未重启。本批不将第一轮中断的扩大套件 `followup/tests.log` 当作全仓通过。

版本延迟下载、版本 HTTP 流程及运行恢复三个整文件追加回归为
**28 passed / 0 failed，174.80s**，见 `followup/integration-r2.log`，隔离根为
`outputs/pi-r2`。包含取消／迟到、坏内容重试、独立数据集清理、实际原生执行／归并／
发布失败恢复以及未提交单元恢复。以上用例与定向套件有重叠，不把计数相加当作
独立用例数；本轮没有重跑整个代码仓。最终汇总为 `followup/acceptance-summary.json`。

## 第三批：剩余阶段路径退役与全仓验收

删除 engine 中旧解析池、事实查询计划、原始观测构造、根因执行、群体验证及续查
重算阶段；窗口端删除 Python TraceLoader／范围选择／根因排序／调度回退组合；
startup_windows 只保留输入适配，provider-only startup_pipeline 求解器退役。
普通运行、窗口、启动、版本和续查仍通过同一 native_execution 单元协议。
不修改 C++ 规则、缓存版本、原始首条根因或预算。详细定义清单为
`outputs/python-retirement-third-deletion.json`。

Python 保留输入验证、工具传输、解析缓存兼容读端、历史与检查点身份、运行配额、
取消、恢复、持久化和报告。旧窗口 HTML 原样提取至 window_legacy_html，不再依赖
求解阶段。私有单 Trace 窗口兼容入口委托完整原生单元，拒绝注入 Python 解析器／
事实查询器／根因函数。独立 provider-only 启动入口明确报退役错误，不能静默转为
别的分析范围；演示工具改为提交明确区间。生产支持入口仍为工作台和 run_trace_vnext。

移除只依赖旧 Python 阶段的 benchmark_population_evidence、review_paired_frame_investigation
工具；已有历史测量产物不删除、不重跑。继续使用 verify_native_unit_production 和
真实任务入口做验证。启动 profiler 改为观测实际 native_unit.execute，不能对未调用的
旧 describe_startup／parse hook 计时后宣称已测量分析性能。

### 测试接口迁移说明

118 个旧定义（含测试辅助函数，参数化执行数并不等于定义数）直接依赖已退役的
Python 阶段对象、解析池或回调；按接口退役清单移除，不增加 skip，不恢复旧求解器。
逐定义依据保存在 `outputs/python-retirement-test-retirement.json`，不是按失败数量删除测试。
实际 Trace 的窗口端到端用例继续保留并走原生兼容入口。对应行为验证仍由下列测试执行：

| 退役接口 | 生产边界与业务验证 |
| --- | --- |
| Python parse batch／stage substitution | test_case_scheduler、test_run_pipeline、test_native_unit_orchestration、test_native_source_preparation |
| Python facts／root execution | test_native_frame_matching_parity、test_native_frame_report_parity、test_native_frame_work_explanations、test_native_frame_supplementary_oracle_parity |
| Python population／formal projection | test_native_population_oracle_parity、test_native_version_acceptance、test_hypothesis_validation_boundaries 的其他业务用例 |
| Python continuation recompute | test_native_parallel_3_continuation、test_run_pipeline、test_workbench_automatic_startup |
| Python window／startup discovery | test_native_window_oracle_parity、test_native_parallel_1_sources_scopes、test_workbench_excel_direct、test_workbench_execution |
| 无旧阶段回退 | test_python_analysis_retirement、test_native_retired_stage_boundaries（实际 execute/reduce、非零结果、原生恢复） |

window_pipeline_refactor_golden.json 是旧注入式私有阶段对象的完整摘要，随该阶段接口
退役，其 Python 执行测试也退役；文件不删除、不重写。原生业务冻结比较测试及其
输入基线继续执行，不能以私有接口退役为由关闭它们。全仓运行前后另外核对
`outputs/python-retirement-frozen-fixtures.json` 中冻结文件字节，发生变动即验收失败。
不把新审计字段、过时的阶段注入或缺失环境混作根因行为一致。

第三批全仓命令、JUnit、逐条失败／跳过及环境记录统一放在
`outputs/python-retirement-final/`；结果以最后的完整运行收据为准，以下历史通过数量
不能代表本批全仓结果。服务不在清理中自动重启。

第三批补充删除未使用的 `_AutoProvider`，以及会在刷新图时重新调用 `describe_startup`
的独立脚本 `refresh_startup_trace_view.py`。报告发布仍走保存结果投影；不能以补图为由
重新根因分析。`_fence_gap_threshold_ns` 是输入配置适配，保留，不列为已删除求解阶段。
旧 `analyze --mock` CLI 测试迁到实际 `probe` 命令的输出父目录验证；worker 强度测试
改用真实空 Store，不恢复空数据库兼容分支。配对批次测试的串行参照改为逐对完整原生
调用，仅验证批次顺序和隔离；根因正确性由单独语义／ABI 测试验证，不能把同函数比较
宣称为独立规则 oracle。架构图将误写成五字段的一条双目标边拆成两条四字段依赖边。

窗口注入式 Fence 测试另有四个旧定义（五个参数化执行）迁移：保留原生精确关联测试，
增加四种旧 Python 求解端口的拒绝执行验证；实际长／短帧、跨进程反例、联合线程及
报告仍由真实 native_window_oracle_parity／native_frame_report_parity 执行。
配对测试不再要求 ABI 不支持或证据投影不完整时回退 Python 重算；必须保留 unexplained，
无已确认原因，并携带对应诊断。被禁止的旧符号采用 raising=False 守卫，不能仅因
符号已删除而使“不应调用旧实现”的测试本身报 AttributeError。

单窗口 SYS 旧／新路径基准驱动 `benchmark_native_analysis_end_to_end.py` 没有生产或测试
调用方，随旧完整求解驱动退役；已有历史耗时结果原样保留。继续使用原生完整任务基准，
不执行已记录的 341.31 秒旧路径，也不以单窗口子步骤冒充完整任务提速。

最后一轮定向收据 `outputs/python-retirement-final/followup-r2.xml` 为
134 passed / 1 failed / 2 skipped。该唯一失败不豁免：真实原生匹配到正常基线，测得
RV OnLayout 独占 Running 增量 40 ms，但报告没有上游配对因果调查结果，仍为 target 模式；
当前原生首条帧入口贡献又低于影响门槛。需要继续核查“原生调查产物缺口”与“旧根因
预期不再成立”的边界，不能在 Python 报告端按函数差值新造已确认原因。
具体匹配／准入数据见 `pair-report-unresolved.json`。该收据不代表全仓通过。

保留的旧窗口 HTML 改用共享 ReportRenderer 的静态资源定位规则，避免安装后仍按源码
目录查 CSS／查看器。只改资源定位，源目录与安装态渲染 HTML 必须字节相同；新增
`test_window_legacy_assets` 验证，不改变分析或 HTML 输出基线。

本轮执行期间检测到其他 Agent 在 14:43～14:46 修改五个原生文件。用户明确回复“仍在开发，
先保留本轮测试结果”；因此本轮不统一构建、不覆盖这些修改，固定现有 Layer DLL 完成回归。
构建收据、运行前后源码差异、与 DLL 一致的原生源码快照位置分别见 native-provenance.json、
native-provenance-after.json、pinned-source-snapshot.json。安装态回归同样使用固定 DLL，
不能宣称同时验收了包内／当前工作区新的 C++ 在途修改。
