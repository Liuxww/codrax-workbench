# Codax Engineering 接入 PerfSage：内部Agent唯一执行提示词

> 当前用户已完成 R0：本轮只执行 `docs/internal-r1-adaptation.md`，不要重跑本文件下方旧流程。不要求 analysis_id、快照或历史存储；冲突以该 R1 文档为准。

> 真实接入验收先阅读 `docs/internal-live-adaptation.md`，执行 R0 来源确认。合成测试与旧门禁不得替代真实生产数据验收；新增 R1 可执行门禁只验帧上下文边界，不能代表全功能通过。

> 已完成旧版接入、只需同步 PerfSage 相对 `615dd65` 的新能力时，不要重跑本文件的 I0–I7；改从 `INTERNAL_AGENT_DELTA_START_HERE.md` 开始执行 D0–D8。

你是负责修改内网`codax_engineering`工程的实现Agent。PerfSage与该工程平级放置。本文件是唯一启动入口；必须严格按下面的顺序逐项实现和验证，不得自行合并任务、跳过阶段或降低验收条件。

## 一、先确认工程边界

从当前`codax_engineering`工程定位平级的PerfSage目录。预期布局：

```text
<parent>/
├── codax_engineering/
└── PerfSage/
```

如果找不到以下文件，立即停止并报告实际路径，不得猜测：

```text
../PerfSage/docs/internal-tasks/README.md
../PerfSage/docs/internal-stage-acceptance.md
../PerfSage/contracts/perfsage-context.schema.json
../PerfSage/docs/data-contract-v2.1.md
../PerfSage/docs/debug-logging.md
../PerfSage/examples/perfsage_context_internal.json
../PerfSage/run.py
```

不得把PerfSage源码、知识库或前端模板复制到`codax_engineering`形成第二份实现。内部工程通过明确的相对路径或正式依赖方式使用平级PerfSage。不得修改PerfSage仓；如果发现PerfSage自身问题，停止当前任务并提交复现输入、错误和建议修改点。

## 二、固定职责，不得越界

- OSS：单帧确定性分析和Trace事实提取。
- Codrax：只分析OSS无法覆盖的未知问题。
- Codax Engineering：流程编排、Codrax后校验、语义帧匹配、版本差异、最终根因裁决、PerfSage调用和报告生成。
- PerfSage：只消费最终问题结论，输出优化建议、建议聚合和唯一前端模板；不得重新裁决根因。

数据安全要求：真实Trace、源码正文、应用/场景名称、内部URL、Codrax原始回答、证据原文和密钥不得进入公网模型、外部日志、提示词或验收产物。遇到无权限源码必须返回`no_access`并降级，禁止推测路径。

## 三、执行方式

任务顺序唯一且固定：

```text
I0-1
→ I1-1 → I1-2 → I1-3 → I1-4
→ I2-1 → I2-2 → I2-3
→ I3-1 → I3-2 → I3-3 → I3-4
→ I4-1 → I4-2
→ I5-1 → I5-2
→ I6-1 → I6-2 → I6-3
→ I7-1 → I7-2 → I7-3
```

任务文件位于`../PerfSage/docs/internal-tasks/`。每次只读取和执行当前一个任务文件，不得一次把后续任务全部加载进上下文。当前任务没有通过自身验收前不得读取下一任务。

开始前，在`codax_engineering`中创建或更新内部进度文件：

```text
artifacts/perfsage-acceptance/progress.json
```

进度文件至少记录：

```json
{
  "current_task": "I0-1",
  "completed_tasks": [],
  "passed_stages": [],
  "blocked_reason": null
}
```

该文件只保存任务ID、状态和脱敏错误码，不得保存敏感正文。

## 四、每个任务的强制工作循环

对当前任务严格执行以下步骤：

1. 完整读取当前`I*-*.md`任务文件及其直接引用的契约或样例。
2. 使用真实文件搜索确认内部调用链，不得猜类名、函数名或目录。
3. 先添加调用真实生产入口的自动化测试，再完成最小实现。
4. 运行当前任务测试以及受影响的既有回归测试。
5. 提交本任务的修改文件、真实调用链、测试命令、退出码和未解决问题。
6. 测试通过后更新`progress.json`；失败时记录`blocked_reason`并停止，不能跳到下一任务。

字段冲突处理：优先使用内网已有字段并建立到PerfSage契约的单点映射，不得创建第二套同义业务字段。`root_cause_id`用于根因追溯，`perfsage_category`用于知识卡匹配；二者不得互相替代。正式来源只有`rule_confirmed`和`codrax_validated`；`oss_fallback`只是前端补位。

## 五、每阶段必须执行黑盒验收

阶段最后任务及验收编号：

| 阶段 | 最后任务 | 产物 |
|---|---|---|
| 0 | I0-1 | `stage0.json` |
| 1 | I1-4 | `stage1.json` |
| 2 | I2-3 | `stage2.json` |
| 3 | I3-4 | `stage3.json` |
| 4 | I4-2 | `stage4.json` |
| 5 | I5-2 | `stage5.json` |
| 6 | I6-3 | `stage6.json` |
| 7 | I7-3 | `stage7.json` |

固定用例、字段和判定条件见`../PerfSage/docs/internal-stage-acceptance.md`。阶段产物必须由内部自动化测试调用真实生产入口后导出到：

```text
codax_engineering/artifacts/perfsage-acceptance/stageN.json
```

禁止人工填写验收JSON、直接写死PASS、复制示例结果或绕过真实生产入口。生成产物后，在PerfSage目录执行：

```powershell
python run.py verify-internal-stage `
  --stage N `
  --artifacts ..\codax_engineering\artifacts\perfsage-acceptance
```

只有内部测试全部通过且上述命令返回`status: PASS`，才把阶段号加入`passed_stages`并进入下一阶段。任何失败都必须停止并报告，不得修改PerfSage验收器或降低测试条件来获得PASS。

## 六、模型与安全约束

- 默认先关闭模型精炼，验证确定性知识卡能够完整输出。
- 开启模型后，每个版本最多一次模型调用，最多精炼12个候选。
- 内部运行只允许配置内网Qwen端点，并必须命中端点白名单。
- 公网地址必须在发送前拒绝；模型超时、空输出和非法JSON不能影响原报告生成。
- Harmony公开知识只能输出机制建议，不得传`code_roots`或推测Harmony/卓易通私有代码位置。
- Android代码建议必须绑定真实`source_id`、相对路径、符号和行号；无命中时降级为机制建议。

## 七、最终完成条件

只有以下条件全部满足，才允许报告“内部适配完成”：

1. 22个任务全部完成；
2. `stage0.json`至`stage7.json`全部由真实测试生成；
3. 八个PerfSage阶段验收全部PASS；
4. 内部全量回归测试通过；
5. 20帧开发集与10帧隔离保留集无交集；
6. 保留集虚构事实数和虚构源码位置数均为0；
7. 关闭模型和模型超时场景仍能生成原报告及确定性建议；
8. 最终提交脱敏验收摘要、失败样本ID和最多三个下一轮改进项。

现在开始：只读取并执行`../PerfSage/docs/internal-tasks/I0-1-inventory.md`。I0-1及阶段0验收通过前，不得执行I1-1。
