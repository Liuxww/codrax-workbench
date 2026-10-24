# 来源驻留固定快照验收

本轮固定快照构建与回归完成，未部署、未重启服务。用户选择“继续并行修改，按固定快照验收”；本结论绑定 G 盘快照，不代表随后变化的整个 F 盘工作树已经通过验收。

## 验证结果

产物目录：`G:\codrax_test\outputs\source-residency-closure-20261024`。

- LLVM 真实原生构建：81 个生产模块、26 个 smoke 全部重编译，26/26 通过；包含超过 2 GiB 的流式容量验证。
- 本轮约定的 46 个 Python 模块：620 passed、0 failed、0 skipped（来源定向 18 项，其余 602 项）。这不是仓库所有历史测试的全量执行声明。
- 报告 JavaScript 17/17 通过，复用结果前后核对测试、脚本、模板与样式的快照哈希。
- 保存报告只读回放一致，没有重新打开 Trace 或执行分析；不能代替真实 Trace 重分析或现场验证。
- 原生库、构建源码、全部验收快照、执行测试、Python 源码绑定检查全部通过。8 个冻结基线及全部 17 个 fixture JSON 在快照和工作树中均未变化，没有重生成基线。
- DLL SHA-256：`b52315dd53d0d8262c77d04f927ce4e8cd9486bba069bb2816a0089824d61dec`。

依据：`perfsage_vnext.dll.build.json`、`native-runtime-imports.txt`、`focused.xml`、`regression.xml`、`complete-regression.xml`、`javascript-results.json`、`real-comparison.json`、`verification.json`。`stage.json` 为 complete，模块清单在 `regression-files.json`，构建日志为 `repaired-build-and-verification.log`。

## 来源生命周期

串行与并行加载共用注册路径，单 worker 也登记恢复资产并参与驻留淘汰。SourceResidency 使用已有槽位计数，避免热租约未超容量时扫描全部来源；新增、恢复和淘汰同步更新计数。启动调查在遍历其他来源期间持有目标 SourceLease。

验证覆盖 1／4 worker、超过容量后的淘汰与恢复、恢复中取消后同请求重试、损坏资产明确失败、修复后恢复、观察者通知与注销、失败不泄漏租约或计数。重试和修复后的业务结果与首次完整分析严格相等，仅排除既有 diagnostics 与四处 recovery_status 运行状态；业务字段、类型、顺序和证据保留。

原生程序记录 4000 个轻量来源、50000 次热租约的局部耗时，不代表 4000 份真实 Trace 的端到端吞吐验收。复用现有 SourceResidency、SourceLease、事实恢复和正式构建流程，没有另造调度或重试机制。

## 失败逐项闭环

首轮 Python 9 项失败，下一轮组合执行又暴露 1 项回执污染；最终 10 项全部通过。逐项记录在 `failure-investigation.json` 与 `verification.json`，失败凭据在 `regression-initial.xml`、`regression-repair1.xml`。

| 失败 | 分类与修复 |
| --- | --- |
| 非法请求的清理日志缺失 | 实际运行库缺陷：静态 CRT 与 Python 文件描述符表分离。保留原 capfd 断言，改用标准共享 CRT。 |
| 非对象请求在原生验证之前报错 | 实际包装层缺陷：日志元数据只读取字典，原始请求仍交给原生拒绝。 |
| grouping oracle: unknown_is_visible_with_counterexample | 过时投影断言：全部冻结决策字段严格相等，仅明确新增的展示／建议元数据独立校验。 |
| grouping oracle: repeated_load_downgraded_by_counterexample | 同上；反证、分组和优先级不变。 |
| grouping oracle: same_function_different_mechanism | 同上；机制区分与顺序不变。 |
| grouping oracle: llm_candidates_never_group_as_confirmed | 同上；候选不得成为已确认分组的断言保留。 |
| matched_baseline_reference 深测量 | 合成夹具不满足既有调查门槛；该用例用 60 ms ShaderCompile，保留参考组和独立验证断言，不改生产门槛。 |
| continuation audit 的替身入口 | 过时替身位置；测试已有 run_continuation 所属实现，不恢复重复兼容逻辑。 |
| 有采集损失仍宣称正向呈现 | 实际 SQLite 适配缺陷：TEMP 适配遗漏 stats／metadata；交回已有 schema 校验读取器和完整性门禁，保留原始帧事实。 |
| 发布／恢复报 native receipt size changed | 与第一项同源的实际数据污染：日志写入被复用的回执句柄。共享 CRT 修复后组合通过，大小与 SHA 校验未放松。 |

共享 CRT 使用 MSVC `/MD`、Windows Clang `-fms-runtime-lib=dll`，生产及 smoke 编译、链接一致。PE 导入确认标准 VC／UCRT。新增真实 DLL 回归覆盖连续 fd 重定向、关闭旧捕获文件、随后业务文件字节完整性及拒绝请求的清理日志。修复前小样复现旧目标收到日志，修复后完整组合通过；没有引入自定义日志句柄层。

SQLite 沿用 end 减 begin 计量，覆盖 0/0、0/3、5/5、5/8。恢复身份增加 SQLite 专用 `sqlite_metadata_fields=capture-integrity/1`，同时检查实际准备资产格式，覆盖原始 `.perfetto-trace` 转换为 SQLite。缺少标识的旧资产显式拒绝，不静默重解析。parser_generation=7、事实 v4、ABI、根因顺序和统计公式不变；契约和迁移说明同步。

两项 JavaScript 失败是隔离测试未载入实际依赖 `ohFrameDiagnosis`，已补齐正式 helper 并增加转义断言，未为测试修改报告生产脚本。

## 并行变化、复验与部署

`verification.json` 保存验收时工作树相对快照的完整差异：19 个已有原生文件变化，另有 `unit_finding_rows.h`、`unit_oh_frame_dependencies.cpp`、`unit_oh_frame_dependencies.h` 三个新增文件，以及 5 个原生测试变化；Python、前端与文档差异另列。固定快照保持原 81 模块集合，未把后来的 OH dependencies 模块算作已验收。

这些并行变化须在下一固定快照构建和回归，不能将本 DLL 与后来的源码混用。本轮没有覆盖其他任务的工作树改动。

复验使用 G 盘工具链、虚拟环境、原生库和增量缓存，设置 `PYTHONDONTWRITEBYTECODE=1`，pytest 缓存及 basetemp 均在 G 盘。入口为产物目录 `build-repaired-snapshot.py`。部署前按最终选定快照核对绑定，并确认标准 VC 运行库。本轮未切换服务，无需服务回退；验收 DLL 和元数据独立保存在 G 盘。
