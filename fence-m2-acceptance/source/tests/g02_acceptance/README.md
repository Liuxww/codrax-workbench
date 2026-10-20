# G02 独立工程验收实例

负责人 A16，仅服务丢帧、应用启动慢、操作响应慢。实例身份为 `A16-G02-independent-20261018-v1`，合同为 `g02-independent-suite/1`。这批产物是 G02 的冻结验收输入，不是 E05 新旧制品评测或 Q01 整体交付结论，也不替代研究评审、发布批准和用户收益复验。

## 输入与独立性

`suite.json` 包含 70 个输入、独立期望、正反例引用和实际生产路径；`capabilities.json` 为当前 51 个助手动作逐项保留验收要求。矩阵中的动作存在不等于动作已经执行或完整助手已经通过。

| 主线 | 实例数 | 主要输入和独立期望 | 实际路径 |
| --- | --- | --- | --- |
| 机制与代码蒸馏 | 11 | 原始 ftrace、日志、端点／版本证据；Running 43ms 与 Sleep 38ms 分离，正常不报丢帧，坏源不成功，缺呈现不造终点 | `_request → native_unit.execute → analysis_unit.cpp → unit_sources/unit_investigation`；日志/响应增量等 R13/R14/U-WORK |
| 跨范围机会与方案 | 14 | 同有效输入重复、前驱积压、过期工作及正常反例；没有既有 proposal 仍可发现，缺身份不 ready，同桶并集15ns、跨桶不合并，方案冲突不双计收益 | O04/O05/O02/S03/S04，公共 advisor 与原最终证据核验；未交接口按 owner 记录 |
| 匹配与比较 | 13 | 正常基线、插入、歧义、错操作、独立采集、完全改善、未测基线、零分母、次数／单位成本、冻结历史 | `match_frame_population/plan_frame_matches/complete_frame_comparisons`；`history_snapshots.freeze_history` 已直接调用 |
| 效率与内存 | 7 | 冷解析、事实恢复、checkpoint恢复、整结果复用分开；64个来源变体、5次重复、范围等价和进程树USS完整性 | 正式 `native_execution → native_unit` 及 V01；没有 G01/V01 数据不声称性能达标 |
| 完整助手与安全 | 25 | 准入正反例、秘密拒绝、歧义、任意命令、模型越权、确认绑定、幂等、步骤恢复、停止生成与取消分离、知识注入、全动作矩阵 | 现有 assistant/assistant_actions/contracts 真实函数；C10–C13/P01 的完整业务执行尚待交付 |

原始样例是 A16 手工构造的新 PID、时间、请求及来源身份，不使用开发测试 helper，不从产品结果反推期望。`freeze.json` 固定 suite、矩阵、全部原始输入及配置的 SHA256，同时保留开工时 37 份开发 fixture 的字节摘要；新 ftrace／日志与其无相同内容摘要。这证明输入溯源和冻结，不冒称具备文件访问隔离的盲测环境。

`g02.synthetic`、`g02-e1` 等均为明确的合成身份，不是真实产品、用例或业务标签。`response.ndjson` 是独立日志事件样本，不是宣称当前产品已经支持的新日志 schema。候选 WorkEvidence、端点和助手状态等语义输入也不是自行发明的共享 ABI；消费映射等待原 owner 对齐，独立期望不随产品字段变化重新生成。

## 冻结与门槛

冻结摘要入口为 `freeze.json`，禁止 update/regenerate。现有8份 golden／保存报告基线只读核对。执行前后校验；更改期望、输入或基线将中断。补充新验收版本需要另立身份并保留本版本，不因失败修改它。

正确性要求已知正反例零错误晋升、零身份串联、零冻结基线修改；歧义／拒绝与覆盖一起记录。源码核验、工程检查、生产批准和真实收益独立：合成样例不能验证商业设备版本、批准生产或证明真实收益。

性能阈值在 `suite.json` 中预先固定：同输入、配置、构建和范围下每模式五次重复，候选中位耗时与完整进程树USS峰值各不超过参考的1.05倍。这是防退化门槛，不能由此宣称获得加速。少分析、采样不全或混用RSS／USS不通过；硬件／数据集未冻结，4000份≤8小时保持未评估。当前运行器只记录这些待执行实例，不伪造性能测量器或基准结果。

## 真实执行与未交付分支

`run_acceptance.py` 直接调用现有 Python 准入、交互和历史保存函数；没有 mock 返回最终成功、替代根因规则、执行模型命令或连接外部模型。它只处理验收装配／断言，不在 Python 新增产品计算职责。

原生分支使用已有 `_request`、`native_unit.implementation_identity/execute` 和原生 ABI 1。必须显式提供 G01 库与原 `.build.json`：库字节摘要、当前生产源／头摘要及必要生产 TU 必须一致；实际加载摘要再次核对。不加载默认库，不使用旧 DLL 或 Python oracle。新日志、跨帧、多范围动作、测量和助手执行的未交付接口返回 `not_run`，不是 skip/pass，也不是产品实现通过。

本目录不建设第二任务权威、分布式后端、MCP 或实际应用补丁流程。新需求对齐写入 A16-handoff，交 A00 及各生产 owner，不能越权修改共享文件。

```powershell
.\runtime\venv\Scripts\python.exe tests/g02_acceptance/test_harness.py
.\runtime\venv\Scripts\python.exe tests/g02_acceptance/run_acceptance.py --output outputs/sprint-20261018-a16-g02/engineering-001
```

输出目录必须是新目录，已存在时拒绝，避免覆盖上次失败。带候选的独立检查使用新目录：

```powershell
.\runtime\venv\Scripts\python.exe tests/g02_acceptance/run_acceptance.py --output outputs/sprint-20261018-a16-g02/candidate-001 --native-library <G01明确交付的候选库> --build-receipt <同次构建的.build.json>
```

默认工程检查没有 native 候选时不会运行4个原生实例。运行收据分别列每条 `passed/failed/not_run/invalidated_source_changed`、实际产物及源码摘要；返回0只表示本轮已执行检查没有失败，不表示未执行项通过。产品源码执行期间变化使本轮通过失效。

`test_harness.py` 是验收工具自身检查，必须与产品实例结果分别计数。Windows首次系统Temp的ACL失败保留记录，后续负例复制写本任务独占 outputs，保留其文件，不修复产品权限或清理外部临时目录。

## 交付限制

以 [A16 G02交接](../../docs/agent-tasks/sprint-20261018/A16-handoff.md) 和实际 `receipt.json` 为准。G01候选、U-WORK/U-RESPONSE/U-OPPORTUNITY/U-KNOWLEDGE/U-ASSISTANT、对应模块及真实效果缺口分别保留。G02交付可供后续实现和独立评测消费，不能代替最终全产品验收。
