# codrax 批次 A：清理异常、结果比较与报告契约调查

日期：2026-10-23。实施依据：[SOLID 审查方案](solid-audit-20261023.md) 的 F01–F03。

本批次已修复清理异常中断回收和比较器漏检；已查清两种报告契约漂移及其影响范围。没有改变报告／分析的当前业务输出，没有重新生成冻结基线。报告原有门禁继续明确失败，不能把本批次称作全套测试全绿。

## 实现与职责边界

### 清理失败继续排空，保留第一原因

修改 `src/perfsage/vnext/case_scheduler.py`，复用原有 ThreadPoolExecutor、Condition、生成器及取消机制：

- 退出先停止新准入，再独立尝试关闭消费者、等待协调者、取消未启动 future、关闭线程池、释放所有成功尾部结果及退役记录。
- release、retire、join 或 shutdown 的一处失败不再跳过后续尝试。失败对象不被再次盲目 release；来源清理失败不记为成功归还驻留字节。
- 每条失败日志携带 phase、run_id、unit、异常类型、原始原因与 traceback。
- 有分析／消费／取消异常时保持原异常对象；附加 `cleanup_failures` 元数据。没有原始失败时抛出第一条清理错误，同时保留其余清理诊断。支持 Python 3.8，不依赖 ExceptionGroup。
- 不调整计算槽位、完成阶段窗口、驻留预算、取证顺序或来源恢复条件；没有新增线程、进程、重试或任务框架。

验证覆盖提前退出、正常遍历、消费失败、计算失败、取消，叠加 release／retire／join／shutdown 故障；以及真实受控目录删除失败时继续删除其他可释放目录、保留失败文件和外部原件。

### 比较器保留业务字段、类型和关联

修改 `scripts/verify_native_unit_production.py` 与 `scripts/verify_workbench_installed.py`：

- 原生差异比较保留 bool/int/float 区别，新增正负零检查，非有限浮点不能判为等价；差异路径按 JSON Pointer 转义。
- 安装态原先递归按字段名删除改为明确的根路径例外。嵌套 duration_seconds、unit_identity、analysis_fingerprint、elapsed_ms 等不再被丢弃；根级 duration_seconds、unit_identity 和 analysis_unit_identity 也不再按通用遥测忽略。
- 根 `/stage_metrics` 采用既有原生验收工具同一遥测边界；其余同名嵌套字段保留。未添加报告契约差异白名单。
- 当前运行的历史别名仅在 deep_investigation_plan 两个既有字段生效。生成的问题身份仅在 groups／formal_groups 的明确位置映射；预先建立对应关系，不依赖 JSON 对象键顺序，重复及跨组引用关系仍受检查。未知扩展中的同名身份不归一化。
- 使用带类型的比较树，防止 Python 的 `True == 1`、`1 == 1.0` 和正负零相等掩盖差异；不影响持久化业务对象。
- 下载验收单独按既有访问脱敏合同投影，保留键、HTTP viewer、证据链接和数值类型；不再简单删除所有访问字段。该投影验证业务等价，不替代 API 的脱敏／权限测试。

补充单字段变异反例：首因／数组顺序、匹配、范围端点、统计分母、预算、来源身份、未知扩展、缺字段与 null、数值类型、大整数、正负零、非有限浮点及嵌套同名字段。

上述职责均为 Python 调度或验收工具，不属于 C++ 计算内核。未修改 C++、ABI、业务预算、缓存版本或恢复身份，未引入 Python 根因实现或默认回退。

## 报告契约：已定位，保留原失败

新增只读诊断入口：

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
& 'G:/codrax_test/outputs/workbench-local/venv/Scripts/python.exe' -B scripts/diagnose_report_contracts.py --output G:/codrax_test/outputs/solid-batch-a-d192/report-contract-diagnostics-final.json
```

诊断从冻结 provenance 指定的 `4539b291f6f0d2344a8589b9d86b1337cb37cbf9` 读取历史展示函数，在内存中消费已保存的帧卡片，不运行旧分析引擎、不查询 Trace，也不写回任何夹具。11 份历史完整报告的 SHA256 均重新匹配既有 `original_report_hashes` 后才允许给出差异；无法匹配则报错，不能充当替代基线。对应测试还验证其拒绝用当前展示函数冒充历史版本。

| 问题／当前 nodeid | 精确差异与实际范围 | 来源与处置 |
|---|---|---|
| `test_report_adapter_contracts.py::test_complete_report_payloads_match_frozen_baseline` | 首先在 empty 失败；实查 11 个样例均仅多 `/report_layout/overview_conclusion_basis: null`。移除该字段不是本批次授权的产品改动 | `b154b3981b1e4ac6de8591273308a819e47200bb` 开始把 overview_conclusion_basis 加入 profile；`eabb655bf4007d9d27c3f5dedecc1f59f06b2408` 将其移入共用 `_report_profile`。属于既有展示元数据合同漂移，本批次不认可为可忽略差异、不回改产品输出 |
| `test_report_adapter_contracts.py::test_default_saved_projector_preserves_original_causes_and_separates_new_audits` | 首先在 provisional 失败；实际 provisional、formal、comparison 各一个原有未确认结论的 evidence 从 `""` 变成 `"现有证据不足以确认原因。"`。在原测试检查的旧结论字段内无其他差异 | `5506038573b7264bbd7c8b48f9bd080660813f83` 的 `report_conclusions.finalize_conclusions` 添加空证据提示。属于既有展示文本合同漂移，不能据提交存在推断已取得业务批准；本批次保持当前文本 |
| `test_agentic_trust_boundaries.py::test_report_business_change_is_limited_to_unknown_predicted_benefit` | 扩展相邻回归后也在 empty 完整哈希失败 | 与第一项为同一个新增 profile 字段，登记为同一根因，不计作第三种新问题 |

这些漂移没有证据表明本轮改变了根因计算。当前帧卡片的新增字段不在“原字段逐项对照”中被默认为业务批准；诊断仅说明本次两个冻结断言的具体触发原因。要清零这类门禁，必须另行决定历史展示兼容合同或产品展示变化，不能通过重生成冻结文件或全局过滤字段完成。

本批次前后的 11 份当前完整报告哈希逐项相同。两个冻结文件的本机字节 SHA256 与本轮初始记录相同，且规范化换行后的内容与 Git HEAD 相同：

- `report_adapter_refactor_golden.json`：`052d5da6afdc2a14967e72b20c63470410c61b6cbc22423d0fa06155e9049243`
- `report_saved_explanations_4539b29.json`：`c0426385dfccc377f623280f09a0fda95fe5d8945b5f27c948754cd2626d6aaa`

原报告断言未删除、跳过或改为 xfail。诊断工具的通过只证明归因与冻结文件保护，不代表报告门禁通过。

## 验证结果与过程中发现的验证缺口

| 验证 | 结果 |
|---|---|
| 新反例修复前 | 19 failed、16 passed，证明原清理及比较器缺口；保留红灯记录 |
| 最终组合回归（清理、比较器、调度、原生边界／实际执行、检查点、恢复、预算及报告合同） | **158 passed、2 failed，29.42 秒**；失败为上述两条未修改的报告冻结断言 |
| 相邻报告信任边界、已准备帧回归 | **22 passed、1 failed，3.76 秒**；失败为同一 profile 字段的重复门禁 |
| 两组最终结果合计（不重复测试文件） | **180 passed、3 failed**；三条失败对应已定位的两种报告合同漂移 |
| 历史保存报告重建 | 11/11 原哈希匹配；当前报告哈希本批次前后不变；冻结文件未改变 |

验证过程中另纠正两处测试接缝，未放宽产品预算或生产门禁：

1. `test_stability_native_recovery.py` 原来只 spy `native_unit.execute`，生产已走流式 `execute_checkpoint`，导致实际执行后仍断言调用为空。现在同时观察 bytes／stream／owned 三种真实执行入口；实际 DLL 调用、发布故障回滚和显式恢复不重算的断言保留，最终通过。
2. `test_case_completion_slots.py` 曾假设积压只能是 3 个双槽位单元，但原合同限制的是初始权重 `capacity + max_job_slots = 6`，合法回调时序可能形成 2、2、1、1 共四个单元。改为检查实际累计槽位权重等于 6 且不得超过 6，并保留完整输出顺序与释放断言。没有修改调度器的准入计算或阈值。

首轮受控删除故障测试未匹配 Windows `\\?\` 路径，故障未注入；修正测试为匹配既有 `_native_path` 后复验通过。中间失败记录全部保留，未把首轮失败包装成通过。

实际环境：Python **3.8.3**，使用 G 盘已配套构建的原生库，SHA256 为 `22ff14ced4b5d6bcd9edbf40aac64f1c627b6241235ce7e575b1062250910ca2`。包含真实原生执行、检查点损坏拒绝、发布内存／磁盘故障与显式恢复；未以 Python 回退替代原生验证。本批次未修改原生源码，因此没有重建 DLL。

证据全部位于 G 盘：

- `G:/codrax_test/outputs/solid-batch-a-red-d192.xml`：修复前反例。
- `G:/codrax_test/outputs/solid-batch-a-integrated-d192.xml`：保留的中间故障。
- `G:/codrax_test/outputs/solid-batch-a-verified-d192.xml`：保留的并发权重夹具时序失败。
- `G:/codrax_test/outputs/solid-batch-a-delivery-d192.xml`：最终主回归。
- `G:/codrax_test/outputs/solid-batch-a-report-adjacent-d192.xml`：相邻报告回归。
- `G:/codrax_test/outputs/solid-batch-a-d192/report-contract-diagnostics-final.json`：11 个样例的逐字段差异。
- `G:/codrax_test/outputs/solid-batch-a-d192/verification-identities.json`：测试环境、源码／原生摘要、冻结文件及报告不变核验。

## 部署与回退

本轮没有部署、重启服务、打开分析报告或清理真实任务数据。用户已有未提交源码／配置／架构修改保留。

上线仅需通过现有成套发布入口带入本轮 Python 调度改动；比较器和诊断入口属于开发验收工具。无新数据库格式、缓存格式、配置、原生 ABI 或检查点迁移，不需要重算或改写历史结果。上线前仍须按现有候选清单检查配套 Python／DLL；本轮源码态实际调用验证不等同完整安装包或 Linux 现场验收。

回退仅撤回本批次 `case_scheduler.py` 的改动与相应验收工具／测试增量，使用发布入口保存的原成套版本；不要对有其他未提交修改的工作树执行整体 checkout/reset。既有检查点仍使用原身份和校验，不跨构建强行恢复。4000 份真实数据吞吐、Linux 现场和完整轮子安装态验收不在本轮验证结论内。
