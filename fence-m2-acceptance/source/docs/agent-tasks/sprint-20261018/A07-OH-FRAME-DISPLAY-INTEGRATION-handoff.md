# A07-OH-FRAME-DISPLAY-INTEGRATION handoff

## 授权、归属与状态

- 执行者：接桥 A13。C10 后收到 A00 的 OH 展示接线任务，用户明确回复“切换任务并允许回报”；本次仅执行该任务。
- 交付状态：独占补丁及真实局部验证已完成，密封后停止写入。**正式产品尚未合入**，唯一产品写入者为 A01 `/root/a00_intake_verify`。
- 仅写 `outputs/sprint-20261018-a07/oh-frame-display-integration/` 与本 handoff。未改公共台账、RS2、其他在途文件、冻结基线、实际业务应用或默认 DLL；未打开报告、发布或构建原生库。
- 按 AGENTS 与架构契约确认属于 Python 的已保存结果投影；没有修改 C++ 帧检测、根因判定、影响计算、分析统计、预算或缓存身份。没有新增跨模块接口或兼容回退。

## 实际缺口与局部设计

正式 `src/perfsage/vnext/legacy_report_adapter.py:1457` 附近展示准入复用已有 `frame_members`、doFrame 身份、已保存关联或重叠 frame link，但遗漏 OH 保存的 `scope.vsync_id`。

已有 `_frame_vsync(finding)` 依次读取 `do_frame_vsync_id` / `vsync_id` / `frame_vsync_id`，支持 scope 与 finding 顶层兼容字段，跳过 None/空字符串并保留数字 0。已有 `_project_frames` 和 `_frame_display_name` 可投影这些身份，无需新规则。

补丁只在 `display_members` 的条件中增加：

```python
(scope.get('platform') in ('harmony','openharmony') and _frame_vsync(row) is not None)
```

保持现有 target+jank 筛选、原顺序、关联及半开重叠条件。`frame_members` 的构造、传给 `_saved_frame_explanations(... eligible_ids=...)` 与 `_aggregate_frame_causes(... eligible_ids=...)` 的集合逐字未改。没有将所有 detector summary 或 35 ms 观测当作帧；没有身份且没有既有关联/link 的 OH 行仍不展示。

实际数据和接口：finding 的 `observation_id` / `side` / `metric_kind` / `scope.platform` / 保存的 vsync 身份 / `thread_id` / `start_ns` / `end_ns`；展示输出 `frame_key` / `target.vsync_id` / `target.root_cause` / 帧页条数；既有 `_frame_vsync` 返回身份或 None，无新增异常类型。版本仍为 `ENGINE_VERSION=vnext-r5/1`、`REPORT_VERSION=vnext-report/1`；身份投影依赖既有 conclusion ABI 4。

## 精确补丁与 CAS

独占目录 `outputs/sprint-20261018-a07/oh-frame-display-integration/`：

| 产物 | 用途 |
| --- | --- |
| `before/legacy_report_adapter.py` | 原始字节前像 |
| `staged/src/perfsage/vnext/legacy_report_adapter.py` | 唯一目标后像 |
| `OH-frame-display.patch` | 单 hunk 补丁，保留源文件 CRLF |
| `patch-manifest.json` | 目标、前后与补丁 SHA256 |
| `verify_display.py` | 独占验证脚本 |
| `evidence/verification.json`、`evidence/final-run.log` | 最终真实结果、源文件/冻结输入哈希与 ABI 调用计数 |
| `evidence/attempt-1-temp-permission-failure.json` | 沙箱临时目录权限失败记录，不冒充通过 |
| `evidence/saved-pipeline/` | 本地合成结果及展示资产 |
| `files.json`、`delivery.json`、`writer-status.json` | 文件哈希、密封交付及停写状态 |

- 目标前像 SHA256：`1c3148f5efc3ba32a2368cd5a1ca3faf4af1e80a7b06df72db483a4f451a72c5`
- 目标后像 SHA256：`9fbff0ae610eefccf07531a6e0c58d8aa79e6a9fbd0054bc6d73ad79e7a39327`
- 补丁 SHA256：`64d5d59fbc89e0752d1574a63e774f2c908cf79a5acfbaa9a49141f1647d0a3b`

A01 合入前须比对正式目标完整字节前像 SHA；仅匹配时应用或复制已核验后像，随后比对后像 SHA。前像不匹配时停止并交 A00 对齐，不能覆盖并行修改或用偏移/模糊合入宣称同源。最终验证已实际还原单 hunk 并逐字节等于后像；结束时正式目标仍为上述前像。

## 真实调用与验证

全部产品补丁完成后统一验证，最终 **25 passed / 0 failed**。实际命令：

```powershell
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONDONTWRITEBYTECODE='1'
runtime/venv/Scripts/python.exe -B outputs/sprint-20261018-a07/oh-frame-display-integration/verify_display.py
```

验证脚本准备阶段纠正了不存在的守卫模块路径，并确认现有完整报告确实调用原生结论身份 ABI；未改产品补丁。沙箱轮次为 21 通过、1 项保存链路因 tempfile 目录权限失败，完整错误保留。随后按 A00 明确授权显式绑定 candidate3，以普通用户权限复跑整组，25 项全部通过，0 跳过；没有用临时 Python 结论实现绕过 ABI。

显式库为 `outputs/sprint-20261018-a01/final-integration/candidate/perfsage-current-a01-attempt3.dll`：

- DLL SHA256 `1070a2758d7cb9d8de8180befb23f071b61264fe19216e24adb89b1a48ddf080`
- `.dll.build.json` SHA256 `b273c7d9dda1b92adaa62fd2c398250bd7d5d6d1405da9b81b5471f805292394`
- `native-candidate-attempt3.json` SHA256 `129c9c3b4a97f4e58969faba06a3ad33d9d865b2d9120571881e644d98e85059`
- 实际逐项核对 143 个原生源文件与构建元数据匹配。未使用 attempt1/2 或默认库。

实际执行两条路径：

1. 固定前/后像模块分别调用真实 `adapt`；仅包裹保存解释回调以记录 eligible_ids，继续委托原实现，不替换投影、结论、统计或根因聚合。
2. 原固定 fixture → `result_store.write_result` → `frame_explanation_assets.prepare` → `external_report.project_report`；真实序列化/读取/展示投影，本地保存结果 SHA 前后相同。

输入为原 `tests/g02_external_platform/inputs/projection_population.json`，预期直接读取原密封 `outputs/external-cooperation/G02-PLATFORM-R2/staged/tests/g02_external_platform/suite.json` 的 `PROJECTION-POPULATION-CONSISTENCY`。该用例明确为 **saved_result_fixture，非真实 Trace、parser 或 native 分析证据**。未修改 fixture、预期、suite、原 A16 receipt 或密封 G02 产物，也未声称重跑完整 G02。

| 指标 | 固定前像 | 后像与原固定预期 |
| --- | ---: | ---: |
| overview target / app total | 3 / 3 | 3 / 3 |
| frame items / frame overview target | 2 / 2 | 3 / 3 |
| unknown / supported items | 1 / 1 | 2 / 1 |
| minimum saved raw event count | 1 | 1 |

应用计数始终为 `com.example.a=1`、`com.example.b=2`。新增展示项为原 `g02-observation-3`、OH vsync 3、35 ms、`原因待确认`；没有编造根因。

实际检查还覆盖：两个 OH platform alias；scope/顶层 `vsync_id` 与 `frame_vsync_id`；身份 0 和 int64 上界保持精确；None/空/无任何身份且仍带 detector 信息不展示；AOSP generic vsync 不新增准入；baseline 与非 jank 排除；既有关联与重叠 linked 路径保留，恰接端点不准入；原有两帧详情逐项相同；全部非 frame 报告分区（含 overview、应用分布、根因与影响）相同；原输入深度相同；解释 eligible_ids 始终仅 `g02-observation-1`。

真实 ABI 调用计数（全组累计）：`perfsage_conclusion_merge_abi=118`、`perfsage_conclusion_identity=118`、既有 `perfsage_prioritize_impacts=118`、`perfsage_conclusion_placeholder=141`、既有 `perfsage_project_counts=22`。这是已有保存结果投影中的身份/展示计算，未新增实现或改决策。`native_unit.execute=0`、`native_unit.reduce=0`；两个 Trace 名称恢复入口均为 0。首次显式绑定 candidate3 后禁止追加加载其他 DLL；没有 Trace 回读、重新解析或调查。

最终核验 287 个产品 Python 源文件、189 个冻结/构建/原生绑定输入均无漂移，正式 adapter 未改。验证哈希清单记录在 `evidence/verification.json`。

## 剩余项与交接

- A01 在上述精确 CAS 约束下合入正式产品；本会话交付的是已测试补丁，不能宣称正式应用已接线。
- A16 在合入后的正式候选上独立复验原失败用例及其负责的完整验收；本会话没有重复整套验收或真实数据分析。
- A00 收口台账与后续验收安排。本会话当前没有可调用的跨会话发送工具，交付通过本 handoff 与 `delivery.json` 留盘并在最终回复回报，不声称消息已经送达。
- 密封后停止写入，不自动开展下一任务。
