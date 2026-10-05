# 当前版本调查、历史与质量验收记录

日期：2026-10-05。源码与合成产物：`outputs/current-quality/`（忽略目录）。未重生成任何冻结输出，未自动打开报告。共享工作区原有大量修改以及其他任务的运行时、缓存、窗口任务变更均保留。本记录只对留存的源码快照与明确列出的测试条件负责，不把不同源码时刻的测试数量相加。

## 1. 已实现的证据边界

`hypothesis_validation.py` 区分 supported、refuted、unassessed（未检查）、insufficient、not_applicable。独立机制可以同时支持；发现另一个机制不会否定当前机制。反证必须是当前机制完整签名的程序检查，并具备零未知时长、函数/状态/依赖覆盖证明，无缺口、预算截断和未访问前沿。缺覆盖证明、部分查询、未知应用关联均为 insufficient；无取证为 unassessed。完整检查确认条件不适用才为 not_applicable。未知影响用 null，不当成零或已经改善。

目标验证完成与基线验证完成分别记录。解释覆盖率只计已支持的目标观测；未验证对照不能称正常。未知不进入已排除、正常、新增或改善统计。LLM 引用合法事实只证明引用存在，不证明因果。

普通运行与续查共用 `model_candidates.py`：原始根因首条不被 LLM 插入或替换；候选保存为独立、按结论与证据 ID 去重的追加信息。分组、规律、机制账本、影响统计不计候选。新确定性事实仍委托共享分析规则，不复制根因优先级。

## 2. 历史身份与迁移

`source_id` 是内容来源；`observation_id` 是观测；`group_id` 是当前批次分组；`problem_id` 是 Catalog 分配的持久身份；`problem_revision_id` 是不可变问题修订。问题名称与签名都不是永久主键。

Catalog 使用现有 SQLite，增量增加问题、修订、复查、血缘和计划表，WAL 与写事务保护并发。重复写入相同修订/请求不追加；复查 request_id 重用时必须保持对象和上下文一致，不能覆盖先前判断。旧 finding_history 不删除、不改写，按旧 run/group 创建保守的 legacy 问题身份；旧签名缺字段不会被迁移为 exact。旧 JSON 仍可读取，新保存才增加身份字段。部署前可复制整个 Catalog 作备份；迁移发生在打开库的事务中，失败回滚，不要求离线重写 Trace 或冻结缓存。

仅检索用户明确选择的 history_runs；比较平台、应用、指标 ID 与修订、机制、对象、规则与规范化版本。完整一致才 exact；规则/规范化升级为 compatible，缺字段为 insufficient，身份不一致为 incompatible，多个问题符合为 ambiguous。compatible 不自动合并。局部分组 ID 复用却改变机制时，新建问题并保存前序修订关联。

归并、拆分、撤销采用追加血缘事件，不覆盖旧修订。归并仅接受完整一致身份，拒绝循环；撤销恢复旧别名关系，歧义再次保留。快照可追溯归并前问题与观测。旧修订、归并前迟到复查记录为 stale。exact 检索是身份匹配，不是本轮因果证明；新批次保存独立 insufficient 复查收据。正式 supported/refuted 复查要求证据快照、口径、范围、约束、规则、查询版本和预算上下文，反证还要求当前机制的完整检查与证据引用。

接口：`Catalog.annotate_history/save_groups/review_problem/record_lineage/problem_snapshot`。迁移和人工血缘通过既有 Catalog 接口提供；未新增自动选择历史、自动归并或人工复查 UI。

## 3. 可选 LLM 决策与改路

实现位于 `decision_investigation.py`（协议/计划状态）、`decision_lane.py`（查询组合）和 `llm_runner.propose_investigation`（传输）。默认 deterministic 保持无模型；hybrid 在规则仍不能明确推进或存在证据冲突时，提交紧凑事实、缺口、范围、剩余预算和已注册能力。

模型只能返回 `investigation-decision/1` 的 query、stop、request_input；程序核对上下文修订、证据引用、工具名称、参数类型、线程和半开时间范围。当前生产注册工具是有界 `query_thread`，调用事实查询端口；没有任意代码、任意 shell 或模型自定义工具。hybrid 未提供模型时使用本地有界查询策略，仍由事实与共享规则判定；没有支持证明时保持未知。request_input 保存等待状态，尚无新增交互面板。

查询执行前持久化计划；上下文 CAS 防止并发或迟到结果发布。语义动作身份绑定证据、范围、约束、预算、规则和查询版本；取消后事实结果与查询缓存可恢复，已完成动作不会重复调用端口。服务失败、非法输出、动作预算耗尽保持待查。新证据由共享程序规则评估；完整反证使相关旧判断、建议和待执行动作失效，完成事实保留。更新后的正向结论也来自共享规则，LLM 本身不能确认根因。

模拟验收检查实际查询端口的参数、调用次数、缓存恢复与不发布迟到结果，不以 HTTP 成功为有效调查。真实模型的选路质量、成本、服务延迟与专家 Codrax 联调本轮未验收；不是生产模型行为保证。

## 4. 跨样本与 Fence

`cohort_identity.py` 将稳定平台/应用/角色/指标与 operation、点位载荷、严重程度分离。population 是候选集合，cross_frame 按具体机制与对象逐样本检查，函数同名不足以合并机制。未知成员、离群机制、未验证对照和已验证正常反例分别保留；影响按 observation_id 去重。按桶查找，不构造全量两两比较。缺稳定作用域不跨来源自动合并。

正常对照必须有闭合 doFrame、明确帧时长阈值和不超过阈值的实测耗时；仅未出现在异常列表中为 unlabelled。这是一项有意统计修正，可能使过去的规律降为 candidate。

呈现检测、应用关联、根因取证分开。自动 present_fence 的完整实际 signal/连续序号可以观察长间隔；等待切片结束只是 wait_return_upper_bound，不能写成 fence 实际完成。刷新率切换、虚拟屏、断序、明确静止/主动限帧及活动覆盖未知分别处理，原有异常阈值不改。

没有应用关联仍保留呈现异常，位置不虚构应用线程。时间邻近只产生候选；跨 Trace 不逐帧强配。应用因果覆盖还要求同来源、同观测且有证据引用的 buffer/platform frame identity 完整关联。现有原始应用帧规则结论保留，但未证明关联的呈现观测不进入解释覆盖与确认影响。

指定 AOSP fence-gap 同时查询 AOSP 应用与 RS/呈现服务；服务详情单独保存为 presentation_service_details，展示补充证据，不参与应用帧排序、帧数或已确认影响。普通 AOSP 入口只选择 AOSP，缺应用事件不以任意活跃 RS 替代；鸿蒙按原生链路选择。商业设备打点、真实 buffer 标识、刷新切换与主动限帧语义仍待真实设备核验。

## 5. 当前质量与规模证据

隔离源码全仓回归为 **2017 passed、21 failed、18 skipped、0 errors**，324.57 秒，回归前后源码 SHA 无变化。结果以 `release-gate/final.xml`、`final-manifest.json` 和 `failures.md` 为准。快照通过 `freeze_quality_source.py` 保存公开源码和样例；此前集合错误和缺公开样例的快照尝试保留在同目录，属于无效验收尝试，不能用于当前通过/失败数量。历史维护记录的失败数量没有沿用。

其中 1 项为明确环境问题：快照故意不复制私人 config/perfsage.local.json，旧 mock CLI 却要求该文件，隔离重跑证实。其余有意业务变化、旧因果预期冲突和未解决契约缺口逐项列在 failures.md。不能将 21 项全部归为环境或全部归为本次回归。

touch_context 全字段隔离已经完成：仅删除新增 timestamp_semantics、presentation_status、PresentFence间隔观测并将 wait_returns 恢复旧 completions 名称，摘要精确等于旧冻结 SHA（touch-isolation.json）。证明其差异是本次有意时间语义/现象字段变化；正式输出未删字段，冻结文件未改。

隔离源码的新增核心领域子集为 58 passed（release-features.xml）。新增领域验收包含多机制、真实反证、覆盖缺失、部分取证、LLM 多候选/重复/续查、历史歧义/规则升级/并发/归并撤销、查询改路/取消/迟到、跨操作与未知对照、Fence 合成矩阵。`window-final.xml` 为 80 passed、1 failed；失败是未更新的 touch_context 冻结摘要。领域子集互相重叠，不相加。

实际 wheel 在独立 venv 安装，通过 `-I` 从源码目录外调用 cli.main，导入路径确认为 venv/site-packages。普通合成异常运行成功并生成报告；实际 verify 仍有六项 false：mechanism_union_ledger、state_first_query_plan、overview_omits_comparison_audit、io_conversion_disk_artifact、continuation_protocol、continuation_resume。保留退出失败与各检查原值；安装成功、报告生成均不能代替这些检查通过。模块 `python -m perfsage.vnext.cli` 没有 main guard，不能作为本项目 CLI 执行证据。

原生 DLL 本地构建成功；未配置时 9 个原生项跳过。显式配置 DLL 后原测试 65 passed、6 failed：数值行相同，但 list 与 Python 索引 tuple 容器比较失败。独立 8 个场景仅统一序列容器后，状态数值、顺序、唤醒边与缺事件/畸形回退一致（native-values/summary.json）。不声明原始返回契约全部通过。

| 状态 | 项目与证据 |
|---|---|
| 已通过 | release-features.xml 的 58 项；lifecycle-release/summary.json 的 5 项；native-release/summary.json 的 8 场景；安装态普通异常运行与报告生成；前端候选隔离脚本 |
| 失败 | release-gate 的 21 项（其中 1 项私人配置缺失）；安装态 verify 六项 false；配置原生 DLL 后六项容器契约失败；冻结摘要不更新 |
| 跳过 | 全仓 18 项：9 个 trace lexer 原生库、1 个区间原生库未配置、8 个可选 SciPy 后端不可用。单独原生验收另有结果，不能删去全仓原跳过记录 |
| 待真实环境验证 | 真实模型选路质量/成本/迟到、Codrax 专家联调、商用 AOSP/鸿蒙打点与关联、更多不同内容大 Trace 和服务器吞吐 |

生命周期脚本五项通过：进程 os._exit(77) 后恢复、显式历史保持问题、增量观测去重、部分坏输入保留有效发现、事件预算不足不标成功。取消恢复另由协议测试与实际 verify 的 cancellation_resume 验证。

环境为 Windows 10、8 逻辑 CPU、Anaconda Python 3.8.3。默认 Anaconda setuptools 构建受 backports.tarfile 冲突影响，使用本机 Codex Python 构建工具离线生成 wheel，未下载依赖。numpy/numexpr 与老 pytest 有环境警告，日志原样保留；不是代码通过的替代证据。

规模样本为不同内容的 running/nested 合成 Trace，workers=2；每份外部指标仅取一个 94 µs 窗口，覆盖解析、缓存、编排和报告，不代表长帧深层调查吞吐。冷指应用缓存空，未清 OS 文件缓存；暖为新 run 复用应用缓存。最终测量使用与 release-gate 相同的 release-source，源码 SHA 随测量保存于 scale-release/summary.json，8 次全部返回 0。此前可变工作区的 scale/ 测量保留为中间产物，不用作最终基线，也不把两轮差值声称代码提速。

| 输入 | 冷/暖耗时 s | 冷/暖采样进程树峰值 MiB | 冷/暖吞吐 MiB/s |
|---|---:|---:|---:|
| 两份，合计 53,916 B | 8.49 / 4.26 | 191.6 / 69.4 | .0061 / .0121 |
| 两份，合计 5,295,966 B | 10.85 / 4.37 | 239.7 / 108.4 | .4657 / 1.1558 |
| 两份，合计 52,950,966 B | 14.32 / 6.59 | 361.5 / 172.6 | 3.5272 / 7.6682 |
| 128 份，合计 4,467,264 B | 129.02 / 45.57 | 344.1 / 331.8 | .0330 / .0935 |

内存来自 Windows GetProcessMemoryInfo，包含原生分配；每进程 OS 峰值另存，不能相加冒充同时峰值。进程树每 100 ms 采样，短进程可能遗漏，是采样下界。测量不包含父级验收脚本、操作系统或其他任务，不宣称全机器峰值。每个源的字节数、行数、SHA、耗时和日志在 scale-release/summary.json。

50 MiB 与 128 目录是本轮已测规模；更大不同内容目录、商业 Trace、服务器吞吐、真实模型及设备平台语义均待验收。

## 6. 复现命令

在仓库 PowerShell 执行；新快照和规模输出请使用新目录，避免冷缓存定义被复用破坏。

```powershell
python scripts/freeze_quality_source.py --output outputs/current-quality/reproduce-source
Set-Location outputs/current-quality/reproduce-source
python scripts/run_current_quality_gate.py --output ../reproduce-gate
Set-Location ../../..
python scripts/accept_run_lifecycle.py --source-root outputs/current-quality/reproduce-source --output outputs/current-quality/reproduce-lifecycle
python scripts/accept_current_quality.py --source-root outputs/current-quality/reproduce-source --output outputs/current-quality/reproduce-scale
python scripts/build_vnext_native.py --output outputs/current-quality/native-build/perfsage_interval.dll
$env:PERFSAGE_NATIVE_LIBRARY=(Resolve-Path outputs/current-quality/native-build/perfsage_interval.dll).Path
python scripts/accept_native_values.py --library outputs/current-quality/native-build/perfsage_interval.dll --output outputs/current-quality/reproduce-native-values
python scripts/summarize_current_quality.py
```

实际安装命令使用已有依赖且离线：构建 Python 的 `-m pip wheel . --no-deps --no-build-isolation --no-index --wheel-dir <目录>`；验收 venv 的 `-m pip install --no-deps --no-index --force-reinstall <wheel>`。从源码目录外执行 `<venv>/Scripts/python.exe -I -c "from perfsage.vnext.cli import main; raise SystemExit(main())" verify --workspace <新目录> --workers 1`，必须检查退出码以及 JSON ok/checks。

## 7. 对已有输出的影响

已保存旧 analysis/report 不自动改写；重新分析才得到新边界。首条确定性根因名称/顺序不受 LLM 候选影响，但支持状态和统计投影会更保守：错误的排除改为待查，缺历史签名不再标已知，未验证正常反例不证明规律，呈现时序候选不算已确认应用影响。历史身份、复查记录、Fence 时间语义及服务补充详情增加字段，冻结摘要存在明确可见差异。缓存版本未为纯结构调整变化；新决策缓存显式绑定查询/事实语义与证据上下文，不允许旧模型响应抢占新计划。
