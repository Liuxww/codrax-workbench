# 给内部Agent的PerfSage首版适配提示词

下面正文可以整体复制给内部Agent。方括号中的路径或参数由内部环境替换。

---

你负责把PerfSage首版接入现有内网丢帧分析工程。代码和数据均不得离开内网。先阅读现有代码并确认真实调用链，再做最小改造；不要重写已经稳定工作的Codrax调度、后校验、DataFrame统计或FrameReportService渲染逻辑。

## 一、目标调用链

保持现有流程，并在Codrax后校验完成后加入PerfSage：

```text
规则预分析
  → 简单规则根因可直接确认并跳过Codrax
  → 复杂帧调用Codrax
  → Codrax根因后校验、剔除和修正
  → 校验后为空时用规则根因补充
  → OSS根因只在展示数量不足时补位
  → 形成全量帧DataFrame
  → PerfSage SolutionMiningWorkflow
  → 现有ReportData构建
  → attach_solution_portfolio
  → 现有Jinja模板生成离线HTML
```

Codrax继续负责单帧根因，PerfSage负责版本级汇总、优化方案、收益区间、优先级和前端方案数据。不要新增LLM单帧总结。

## 二、先定位这些代码

在修改前给出实际文件和符号位置：

1. Codrax单帧调用入口。
2. Codrax JSON后校验、剔除、修正和规则补充入口。
3. 全量帧DataFrame最终生成位置。
4. `FrameReportService` 类及其 `generate` 方法。
5. `ReportData` 字典完成构建、进入Jinja渲染之前的位置。
6. 内网Qwen OpenAI-compatible客户端或统一模型调用封装。

如实际结构与本提示不同，以代码事实为准，但必须保持下面的数据语义。

## 三、Codrax结构化输出

生产调用Codrax时使用显式必达文件：

```text
--root-causes-out <本次单帧任务的唯一JSON路径>
```

不要依赖默认 `.root-causes.json` 是否存在。显式文件是envelope：

- `status=available`：读取 `trace_root_causes.schema_version=2` 和动态 `root_causes[]`。
- `status=unavailable`：保留 `reason_code`，不得解释为“没有根因”。

优先复用：

```python
from perfsage.codrax_contract import load_codrax_root_causes
```

保留Codrax原始结果用于审计，不要用后校验结果覆盖原始JSON。建议每帧增加：

```text
codrax_root_cause_status
codrax_root_cause_reason_code
codrax_root_causes_json
codrax_root_cause_count
```

## 四、最终Top 3根因字段

在现有根因合并、后校验和补位逻辑中，为最终Top 3同步写入：

```text
codrax_cause_1..3
evidence_1..3
codrax_impact_ms_1..3
codrax_category_1..3
cause_source_1..3
```

字段规则：

- `codrax_impact_ms_N`：纯数字，单位毫秒。证据末尾原有“（影响时差xxxms）”可以保留，但统计必须优先使用数值列。
- `codrax_category_N`：可扩展类别字符串，不用于前端直接展示。
- `cause_source_N`只能是：
  - `rule_confirmed`：确定性规则直接确认，或Codrax校验后为空时由规则补充；
  - `codrax_validated`：Codrax输出经过后校验后保留或修正；
  - `oss_fallback`：仅因展示数量不足而补位。
- OSS没有证据和归因耗时，不要伪造；对应值保持空。
- 规则确认和校验后Codrax可以进入正式方案挖掘。
- OSS补位只进入展示，不得单独驱动正式优化方案。
- 同一帧多个根因影响时长可能重叠，禁止直接相加。

正式字段拼写：

```text
function_name
matched_function_name
function_cost
matched_function_cost
```

PerfSage兼容历史误拼，但新代码不要继续生成误拼字段。

## 五、调用PerfSage

将PerfSage作为内网Python依赖或源码包接入。复用当前内网Qwen客户端时，实现 `perfsage.model.ModelClient`；如果端点兼容OpenAI Chat Completions，可直接配置 `OpenAICompatibleClient`。

在全量帧DataFrame完成之后调用：

```python
from perfsage.solution_mining import SolutionMiningWorkflow

portfolio = SolutionMiningWorkflow(model=qwen_model_client).run(
    frame_df,
    jank_threshold_ms=JANK_THRESHOLD_MS,
    report_context={
        "target_version": target_version if available else "",
        "baseline_version": baseline_version if available else "",
    },
    code_roots=[ANDROID_SOURCE_ROOT],
)
```

`ANDROID_SOURCE_ROOT`由内部工程配置提供。调用方只传源码根目录，PerfSage负责从根因证据和调用栈提取锚点、按需检索局部源码并裁剪上下文。不要由内部Agent预先拼接整个文件或整个仓库内容。若Android源码由多个独立根组成，可传多个路径。

源码检索只允许连接内网模型。外部DeepSeek配置不得传入 `code_roots`。根因证据中没有函数、文件或调用栈锚点时，应保留 `missing_code_context` 并要求补充上游结构化栈信息，不要用宽泛关键词扫描全仓后猜测修改点。

`JANK_THRESHOLD_MS`先使用现有工程的统一阈值。不要在PerfSage内部复制第二套业务阈值。

PerfSage不会把100至1500行DataFrame直接发送给Qwen。Python先聚合，Qwen最多接收12个候选根因及方案模式卡。Qwen负责选择和生成方案结构；影响帧数、收益区间、完全解决帧数、展示层级和最终排序由Python计算。

## 六、接入现有报告

在现有 `ReportData` 已经完成、Jinja渲染开始之前调用：

```python
from perfsage.report_integration import attach_solution_portfolio

report_data = attach_solution_portfolio(report_data, portfolio)
```

然后继续使用现有渲染流程。不要让PerfSage重新计算已有前端字段。

方案数据按层级保存：

- 跨应用或系统级：`report_data["solutions"]["overview"]`，并展示在总览页；
- 单应用：`report_data["solutions"]["app"][app_name]`；
- 单测试用例：`report_data["solutions"]["test_scene"][scope_key]`；
- 单原子操作：`report_data["solutions"]["atom_operation"][scope_key]`；
- 单帧：`report_data["solutions"]["frame"][frame_key]`。

不要为了当前页面可见而把局部方案抬升到总览。尚未启用的页面只保留数据槽。

优先保持 `FrameReportService.generate(frame_df, app_summary_df, ...) -> html_path` 的旧调用兼容。可以增加可选构造参数或关键字参数，但现有调用不传PerfSage参数时仍应正常生成原报告。

## 七、失败隔离与日志

PerfSage失败不得破坏现有报告：

1. 捕获PerfSage模型超时、JSON校验失败和数据契约错误。
2. 记录错误类型、批次标识和阶段，不记录涉密Trace全文或代码全文。
3. 保留现有ReportData并继续生成HTML。
4. 在报告元数据中写入 `solution_status=unavailable` 和简短原因。
5. 不得用OSS根因或模型自由文本伪造一个“成功方案”。

## 八、验收测试

至少增加以下测试：

1. `rule_confirmed`和`codrax_validated`进入方案聚合。
2. 仅有`oss_fallback`时返回 `NEED_MORE_EVIDENCE`，不生成正式方案。
3. 独立 `codrax_impact_ms_N` 优先于证据文本解析。
4. 旧数据只有“（影响时长/影响时差xxxms）”时仍能兼容。
5. 同帧多个根因不直接相加；收益输出上下界。
6. 跨应用方案进入overview，单应用方案不得进入overview。
7. Qwen返回未知aggregate ID、重复引用、非法恢复比例时被拒绝并最多重试一次。
8. PerfSage调用失败时原HTML仍能生成。
9. 现有 `FrameReportService.generate` 调用保持兼容。
10. 使用100至1500行合成数据验证运行时间和Qwen输入大小不会随原始证据文本无限增长。

## 九、完成后输出

完成代码修改和测试后，请给出：

1. 实际调用链及改动文件列表。
2. 最终新增DataFrame字段及其生成位置。
3. PerfSage调用代码位置。
4. ReportData挂接位置。
5. Qwen模型名、端点协议和超时/重试配置，不输出密钥。
6. 执行过的测试命令与结果。
7. 尚未完成或需要人工确认的事项。
8. 一份脱敏后的单帧输入、聚合候选和最终方案JSON示例。

禁止事项：不得上传代码、Trace、DataFrame或模型结果到公网；不得改写已经通过的Codrax后校验结论；不得把归因耗时直接当作全部可优化时长；不得编造代码符号或精确调度参数；不得为了通过测试删除原有逻辑。

---
