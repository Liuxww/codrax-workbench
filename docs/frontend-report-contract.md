# 丢帧分析报告统一模板

当前已合并：
- 总览页
- 帧分析页

其他页签保留占位，暂未开发。

## 唯一主文件
- templates/report.html
- static/report.css
- static/report.js

不要再把单独的总览模板或帧分析模板覆盖进来。

## 页面文件
- templates/pages/overview.html
- templates/pages/frame.html

## 数据结构
统一使用：

report_data = {
    "overview": {...},
    "frame": {...}
}

### overview
包含：
- version_comparison
- core_issues
- root_cause_distribution
- application_distribution
- pivot_rows

### frame
包含：
- overview
- items

## 帧分析关键约束
- baseline_match.matched=False 时：
  - baseline = null
  - metric_diffs = []
  - 不允许把缺失 baseline 当 0
  - 显示 target_analysis
- matched=True 时：
  - 左目标 / 右基线
  - 展示 metric_diffs
  - difference_analysis 直接使用上游已有差异分析

## 内部 Agent 集成原则
1. 不重新设计 report.html / CSS / JS。
2. Python 负责统计和数据映射。
3. HTML/JS 只负责展示和筛选。
4. 主流程直接消费全量帧 DataFrame，不重新读取 Excel。
5. 最终输出仍然是一个自包含离线 HTML。


## Jinja 转义规则

统一模板固定使用：

```html
<style>{{ report_css | safe }}</style>
<script>const REPORT_DATA = {{ report_data | tojson }};</script>
<script>{{ report_js | safe }}</script>
```

原因：
- report_css / report_js 是项目内部可信静态源码，必须避免 Jinja autoescape 把 CSS/JS 中的引号转成 `&#34;`。
- report_data 是业务数据，必须使用 `tojson` 做安全 JSON 序列化，不要直接 `safe`。
- 不要使用 `report_data | safe`。
- `report_data | tojson | safe` 通常没有必要，统一只使用 `tojson`。


## 帧分析字段更新：匹配原因

帧分析页不再展示“执行进度”。

已匹配帧：
- 左右两侧基础信息中的“执行进度”改为“匹配原因”。
- `target.match_reason` / `baseline.match_reason` 用于展示为什么这两帧被认为是相同含义帧。
- 推荐直接复用上游已有的匹配说明；不要在 HTML 层重新推理。

未匹配帧：
- 右侧继续使用 `baseline_match.reason` 展示未匹配原因。
- 不生成任何 metric_diffs。


## 帧分析字段精简：移除开始时间

帧分析左右对比卡片不再展示 `start_time`。
原因：开始时间对人工判断目标/基线差异价值较低，且会增加视觉噪音。

当前基础信息优先保留：
- 帧 ID
- 帧时长
- 匹配原因
- Root Cause
- 根因描述
- 证据

上游 DataFrame 可以继续保留开始时间字段，但 ReportData 无需为了页面展示专门映射该字段。


## 帧分析字段更新：区分基线丢帧/未丢帧

匹配成功只表示“找到了相同含义的基线帧”，不代表基线帧一定是正常帧。

`baseline` 新增固定字段：

```json
"frame_status": "jank"
```

或：

```json
"frame_status": "normal"
```

语义：
- `jank`：匹配到的基线帧本身也是丢帧。
- `normal`：匹配到的基线帧不是丢帧。

页面会在右侧“基线版本”标题旁直接显示：
- 基线丢帧
- 基线未丢帧

并增加“基线帧状态”筛选。

注意：
- `baseline_match.matched` 表示是否找到可靠同义帧。
- `baseline.frame_status` 表示这个已匹配基线帧本身是否丢帧。
- 两个概念禁止混淆。
- 未匹配时 baseline 仍为 null，因此不存在 frame_status。


## 帧分析结构更新：匹配成功时根因/证据不左右分栏

匹配成功时：
- 左右两侧只展示可直接对比的帧信息与指标。
- Root Cause 不再分别放在 target / baseline 中展示。
- Evidence 不再分别放在 target / baseline 中展示。
- 差异根因统一使用 item 级字段 `difference_root_cause`。
- 差异证据统一使用 item 级字段 `difference_evidence`。
- 已生成的完整差异分析结论仍使用 `difference_analysis`。

推荐结构：

```json
{
  "target": {
    "function_name": "...",
    "frame_duration_ms": 68,
    "match_reason": "...",
    "metrics": [
      {"name": "Runnable", "value": 31, "unit": "ms"}
    ]
  },
  "baseline": {
    "function_name": "...",
    "frame_duration_ms": 22,
    "frame_status": "normal",
    "match_reason": "...",
    "metrics": [
      {"name": "Runnable", "value": 4, "unit": "ms"}
    ]
  },
  "metric_diffs": [...],
  "difference_root_cause": "CPU调度延迟",
  "difference_evidence": "...",
  "difference_analysis": "..."
}
```

未匹配时：
- baseline = null
- metric_diffs = []
- target 可以继续保留自己的 root_cause / evidence
- 页面显示目标帧单帧分析结果

原则：匹配成功后的“根因”是两帧差异推导出的根因，不属于任意一侧单独属性。


## 帧分析结构更新：移除独立指标差异表

匹配成功时不再展示：

```text
指标 / 目标 / 基线 / 差异
```

这样的独立差异表。

改为：
- 目标版本和基线版本左右两侧分别展示同一组指标。
- 每个目标侧指标可以带 `degraded: true/false`。
- `degraded: true` 时，该目标指标行标红并显示“劣化”标签。
- 基线侧指标保持普通样式。
- 是否劣化必须由 Python / 上游确定，HTML/JS 不重新推理业务结论。

推荐结构：

```json
"target": {
  "metrics": [
    {
      "name": "Runnable",
      "value": 31,
      "unit": "ms",
      "degraded": true
    },
    {
      "name": "Running",
      "value": 14,
      "unit": "ms",
      "degraded": false
    }
  ]
},
"baseline": {
  "metrics": [
    {
      "name": "Runnable",
      "value": 4,
      "unit": "ms",
      "degraded": false
    },
    {
      "name": "Running",
      "value": 13,
      "unit": "ms",
      "degraded": false
    }
  ]
}
```

注意：
- `degraded` 的业务判断由 Python 或上游已有逻辑给出。
- 不要简单假设所有 target > baseline 都必然是劣化；不同指标方向可能不同。
- 前端只根据 `degraded` 决定是否标红。


## 统一业务字段名

从本版本开始，报告层直接使用上游统一字段，不再引入 application / test_case / atomic_operation 中间别名。

固定字段：
- 应用：`app_name`
- 测试用例：`test_scene_name`
- 原子操作：`atom_scene_operation`

因此：

### overview.pivot_rows
固定使用：
- `app_name`
- `test_scene_name`
- `atom_scene_operation`
- `root_cause`
- `affected_frames`
- `total_frame_ratio`

### frame.items
固定使用：
- `app_name`
- `test_scene_name`
- `atom_scene_operation`

### overview.core_issues
主要集中位置固定使用：
- `main_app_name`
- `main_test_scene_name`
- `main_atom_scene_operation`

### 优化建议

PerfSage通过顶层 `solutions` 写入分层方案：

```text
solutions.overview[]
solutions.app[app_name][]
solutions.test_scene[scope_key][]
solutions.atom_operation[scope_key][]
solutions.frame[frame_key][]
```

帧分析页的正式帧标识契约为：

```text
frame.items[].frame_key                 唯一关联键：trace_path_id::function_name
frame.items[].target.function_name      目标帧展示名
frame.items[].baseline.function_name    基线帧展示名；未匹配时baseline为null
overview.issue_list[].representative_frame_keys[]  典型帧唯一键
```

前端不得接收或兼容`target.frame_id`、`baseline.frame_id`和`representative_frame_ids`。渲染器会在生成HTML前以具体JSON路径拒绝这些旧字段，避免生成成功但页面静默缺失内容。

根因分析页渲染 `overview.optimization_solutions`，该字段为兼容旧契约保留，内容是从跨应用候选中通过证据感知选择的根因级建议，并与 `solutions.overview` 相同。总览页不再渲染这些单项根因建议，只展示跨层级系统性关注与排查方向。`overview.root_cause_solution_candidates`保留全部候选及未入选原因，`overview.root_cause_solution_selection`记录候选数、入选数、门槛与上限。帧分析页按唯一 `frame_key` 读取 `solutions.frame[frame_key]`；不得为了根因页展示而删除未入选候选对应的帧级建议。

方案卡主要字段：

- `solution_id`、`rank`、`title`、`mechanism`、`generation_source`（`model`、`deterministic_pattern`或`deterministic_code_pattern`）
- `root_cause_refs[].frame_key`、`root_cause_refs[].root_cause_id`
- `root_causes`、`affected_frames`
- `target`、`actions`
- `optimizable_ms.low/high`
- `fully_solved_frames.low/high`
- `risk_level`、`risks`、`validation`、`missing_code_context`
- `code_changes`：可选代码修改蓝图；源码命中时展示真实相对路径、行号、目标符号、修改说明、实现草图、前置条件和置信度。为空时不展示代码区块，不得用虚构占位内容补齐。
- `code_ownership`：责任归属审计信息。AOSP参考资料可以作为建议脚注，但只有`owner=android_system`且`aosp_code_change_allowed=true`时才允许展示“AOSP参考修改点”；应用/产品侧或归属不明时不得展示系统源码修改区块。

收益是区间估算，不应在前端改写为精确承诺。
同一层级内的优化建议按 `affected_frames` 从高到低排序；相同时保持原始顺序。不展示人工合成的评分。

每帧根据该帧已有“差异分析”（已匹配）或“单帧分析”（未匹配）生成一条优化建议，并固定渲染在分析结果下方。帧卡只展示建议标题、简短机制说明和该帧的 `optimizable_ms.low/high`，不展示影响帧数、完全解决帧数、评分或步骤清单。模型漏帧或失败时展示`generation_source=deterministic_pattern`的保守建议；若已由真实源码和确定性机制生成代码级初稿，则为`generation_source=deterministic_code_pattern`。缺少归因耗时时只隐藏预计时长，不能让整条帧建议消失。

根因引用只使用内部`root_cause_id`与`frame_key`，不得生成`aggregate_id`。每帧建议产生后，Python才按相同修改机制和修改目标向上归并；相同建议复用同一 `solution_id`，并通过 `evidence_summary.affected_frame_keys` 去重计算 `affected_frames`。`estimated_result.per_frame_optimizable_ms[frame_key]`保存每帧自己的预计优化时长。关联必须使用 `frame_key = trace_path_id + "::" + function_name`，不得只使用可能重复的显示帧号。

### overview.application_distribution
固定使用：
- `app_name`
- `target_count`
- `baseline_count`

内部 Agent 不要再把这三个字段映射成 application / test_case / atomic_operation。


## 帧分析结构更新：移除单帧“分析结论”区块

帧分析页不再展示：
- `difference_analysis`
- `target_analysis`
- “差异分析结论”
- “目标帧分析结论”

原因：
报告层不会针对单帧再次生成自然语言总结，所有结论均直接来自已有结构化数据。

当前规则：

### 已匹配基线帧
展示：
- 左右两侧帧信息与指标
- 基线帧状态（基线丢帧 / 基线未丢帧）
- 指标劣化标记
- `difference_root_cause`
- `difference_evidence`

不再展示额外总结文本。

### 未匹配基线帧
展示：
- 目标帧信息
- 目标帧已有 `root_cause`
- 目标帧已有 `evidence`
- 右侧未匹配状态和未匹配原因

不再生成或展示任何额外单帧总结。

内部 Agent 不要为了 HTML 报告新增 LLM 单帧总结调用。


## 总览问题闭环效果
- 核心问题：只展示目标版本影响帧数与占目标版本总帧比例。
- 根因分布：目标版本单柱，不再伪造基线根因数量。
- 应用分布：继续展示目标/基线双柱。
- 新增问题清单：按 `app_name + test_scene_name + atom_scene_operation + root_cause` 聚合。
- 问题清单可展示责任领域、影响范围、关键证据、典型帧，并支持复制问题和点击典型帧进入帧分析。


## 帧分析：单帧最多展示 3 个分析结果

最新版支持一帧存在多个问题，但最多展示 3 条。

### 匹配成功
使用 item 级：

```json
"difference_results": [
  {
    "root_cause": "CPU调度延迟",
    "evidence": "..."
  },
  {
    "root_cause": "CPU竞争加剧",
    "evidence": "..."
  }
]
```

含义：每条都是基于目标帧与匹配基线帧差异得到的结论。

页面最多展示前 3 条：

```python
difference_results[:3]
```

### 未匹配
使用目标帧级：

```json
"target": {
  "analysis_results": [
    {
      "root_cause": "IO阻塞",
      "evidence": "..."
    }
  ]
}
```

页面最多展示前 3 条：

```python
target["analysis_results"][:3]
```

### 规则
- 不再假设一帧只有一个 Root Cause。
- 已匹配帧不能使用 target/baseline 各自 Root Cause。
- 未匹配帧只使用目标帧已有分析结果。
- 前端只负责最多展示 3 条，不负责重新排序或生成结论。
- 如果上游已有严重度/优先级排序，保持上游顺序，展示前 3 条。


## v12 修复：帧分析结果框恢复

本版本重写 `frameCard()`，不再继续做局部字符串 patch。

固定渲染规则：
- matched=true：`analysisResultList(item.difference_results, "差异分析")`
- matched=false：`analysisResultList(item.target.analysis_results, "单帧分析")`
- 最多显示前 3 条
- 只有结果数组为空时才不显示分析框

同时移除/停止依赖旧字段：
- `difference_root_cause`
- `difference_evidence`
- `difference_analysis`
- `target_analysis`
- 独立 `metric_diffs` 展示逻辑


## v12 同步修复：IIFE 闭合位置

已同步内部 Agent 验证通过的修复：
- `cascadeFrame(); renderFrames();` 初始化逻辑保留。
- `report.js` 中只保留一个 `})();`。
- 唯一的 `})();` 位于整个文件末尾，确保后续追加的 overview / issue list / frame helper 函数与 `esc` 等公共变量处于同一 IIFE 作用域。
- 本次不修改 ReportData 和 Python 业务统计逻辑。


## v12 帧分析布局修复

修复 `pair-001` 等帧卡片中“内部框紧贴外层 frame-card 边界”的问题。

本次只调整布局：
- `frame-card` 增加统一内边距
- header 与左右对比区增加间距
- `compare-grid` 增加 gap
- `version-panel-content` 增加内容内边距
- 分析结果区与左右对比区保持稳定间距
- 移动端同步缩小内边距

不修改任何 ReportData、字段契约或帧分析业务逻辑。


## v12 未匹配帧卡片排版修复

针对 `pair-002` 等未匹配帧：
- 恢复与已匹配帧一致的 `version-panel` 外框和 header 结构
- 右侧基线区域增加独立的“未找到可靠匹配帧”内框
- “未匹配原因”使用较小字号和普通正文层级
- 场景路径 `app_name / test_scene_name / atom_scene_operation` 统一降为 12px，避免原子操作视觉过大
- `pair_id` 和“未匹配”状态标签同步缩小

不修改数据结构和业务逻辑。


## v12 帧分析排版恢复至 v8 风格

本版本对比 v8 后，恢复帧分析卡片原始视觉结构：
- 使用 `frame-header / frame-title / context-line / frame-body`
- 标题使用 `Frame <target.function_name>`，匹配状态放在标题旁；唯一关联仍使用顶层`frame_key`
- 应用 / 测试用例 / 原子操作恢复为次级 context-line，不再使用过大的场景路径
- `pair_id` 作为更弱的辅助信息单独显示
- 左右版本卡片恢复放在 `frame-body` 内，保持原来的外层留白
- 未匹配基线恢复 v8 的完整右侧卡片：header + 居中的 `!` + 未匹配原因
- 保留当前多结论、最多3条、指标劣化标红、基线丢帧/未丢帧等新能力

不修改任何 ReportData 或业务逻辑。


## 总览核心问题增强

### 核心问题数量
Python 数据层按 `affected_frames` 降序：
- 最多 10 个 Root Cause
- 同时按“丢帧变化”累计覆盖约 80% 后停止
- 如果第一项本身超过 80%，至少保留第一项
- 前端不负责计算该截断

### 每个核心问题的主要原子操作
新增 `main_atom_operations`：
```json
[
  {
    "atom_scene_operation": "快速滑动",
    "affected_frames": 22
  }
]
```
规则：
- 在该 Root Cause 内按原子操作去重影响帧数降序
- 最多 3 个
- 累计覆盖该 Root Cause 影响帧数约 80% 后停止
- 每个操作后显示该操作影响多少帧

### 核心问题操作
每条主要问题支持：
- `复制问题`
- `查看详细帧`

`查看详细帧`：
- 跳到帧分析 Tab
- 自动按当前 Root Cause 过滤
- 若 Root Cause 下拉中无该值，则回退到全文搜索


## 核心问题“主要集中”多位置展示

`main_atom_operations` 现在每一项必须携带完整位置：

```json
[
  {
    "app_name": "桌面",
    "test_scene_name": "连续滑动列表",
    "atom_scene_operation": "快速滑动",
    "affected_frames": 22
  },
  {
    "app_name": "相机",
    "test_scene_name": "打开预览页",
    "atom_scene_operation": "进入页面",
    "affected_frames": 9
  }
]
```

原因：同一个 Root Cause 的主要原子操作可能来自不同应用、不同测试用例。

展示规则：
- 每个主要位置独占一行
- 左侧保持 `应用 › 测试用例 › 原子操作`
- 右侧保留独立的影响帧数高亮框
- 最多 3 行
- Python 仍负责按 affected_frames 排序并按累计约 80% 覆盖截断

影响帧数颜色按“该操作 affected_frames / 当前 Root Cause affected_frames”分级：
- >= 50%：红
- >= 30%：橙
- >= 20%：黄
- >= 10%：蓝
- < 10%：绿

颜色只用于视觉强弱，不改变排序或统计逻辑。


## 核心问题视觉层级调整

本版对“主要问题”卡片做进一步收敛：

- 不再按占比使用红/橙/黄/蓝/绿多色。
- 影响数字统一使用一套柔和红色强调，减少视觉噪音。
- 每个 Root Cause 的 `affected_frames` 和 `total_frame_ratio` 合并到卡片右上角。
- `复制问题`、`查看详细帧` 放到 Root Cause 标题下方。
- “主要集中”整体向右缩进，并缩短宽度，明确体现它是该 Root Cause 的子集信息。
- 每个主要集中位置右侧仍保留独立红色 `XX 帧` 数值框。


## 核心问题主要集中区域微调

- “主要集中”左侧不再缩进，与根因正文左侧保持对齐。
- 仅右侧缩短，继续体现它是根因下的子集区域。
- 核心问题不再展示 `summary` 文本。
- `summary` 字段即使仍存在于 ReportData 中，当前模板也不会渲染。


## 核心问题影响帧数样式

- 恢复 v12 风格的无边框展示。
- 影响帧数与占比放在同一行。
- 格式：`影响 36 帧（2.8%）`
- 影响帧数保持红色重点强调，占比使用较弱的同系颜色。


## 核心问题影响范围恢复 v12 胶囊样式

右上角影响范围恢复为 v12 原始视觉语言，与问题清单中的 `domain-badge`
（例如“调度性能”“IO / 存储”）属于同类胶囊标签：

- 浅色背景
- 圆角胶囊
- 无边框
- 加粗文本
- 单行展示

格式：

`影响 36 帧（2.8%）`


## 主要集中影响帧数胶囊样式

“主要集中”每一行右侧的 `XX 帧` 改为与核心问题右上角影响范围一致的 v12 胶囊样式：

- 浅红背景
- 红色文字
- 圆角胶囊
- 无边框
- 单行展示


## 帧分析隐藏 pair_id

- 帧分析页面不再展示 `pair-001 / pair-006` 等 pair_id。
- `pair_id` 字段仍保留在 `REPORT_DATA.frame.items` 中，供内部调试和定位使用。
- 不影响 baseline matching、Root Cause过滤、`function_name`展示或任何业务逻辑。


## 帧分析全文搜索增强
现有帧分析搜索框支持：`frame_key`、目标/基线`function_name`、应用、测试用例、原子操作、Root Cause、Evidence、匹配原因、调度状态名称。
matched 证据来自 difference_results[].evidence；unmatched 证据来自 target.analysis_results[].evidence。
调度状态只检索名称，不检索数值。


## 核心问题动态分页（最终）

核心问题不再通过 Jinja2 全量迭代渲染。

overview.html 只提供：
- #coreIssueList
- #coreIssuePager

report.js 从完整的 REPORT_DATA.overview.core_issues 动态渲染当前页。

分页规则：
- 每页最多 5 个
- 若总数 <=5，则一次显示全部
- 若总数 >5，则均衡分页，避免最后一页只剩 1~2 个
- 只要总核心问题数 >=3，分页结果每页至少 3 个

示例：
6 -> 3+3
7 -> 4+3
8 -> 4+4
9 -> 5+4
10 -> 5+5
11 -> 4+4+3
12 -> 4+4+4
13 -> 5+4+4

翻页后重新绑定：
- 复制问题
- 查看详细帧

Python 只负责提供完整且已排序的 core_issues，不负责分页。


## 核心问题分页规则修正

核心问题采用标准固定分页：
- 每页最多 5 个
- 不做均衡分页
- 最后一页不足 5 个时，显示实际剩余数量

示例：
6 -> 5+1
7 -> 5+2
8 -> 5+3
9 -> 5+4
10 -> 5+5
11 -> 5+5+1
12 -> 5+5+2
13 -> 5+5+3

Python 仍只负责提供完整且已排序的 core_issues，分页由 report.js 完成。


## 同步内部初始化修复

已同步内部验证有效的初始化修复：

- 移除 `initIssueList()` 重复调用，只保留一次 DOM-ready 初始化。
- `renderCoreIssues()` 改为 DOM-ready 后执行：
  - `document.readyState === "loading"` 时监听 `DOMContentLoaded`
  - 否则立即执行。
- 解决核心问题和问题清单因容器尚未挂载就提前渲染而显示为空的问题。
- 不修改 ReportData、固定 5 个/页分页规则、业务统计逻辑和视觉样式。


## 帧分析调度状态渲染

已在 `versionPanel()` 中补齐 `scheduler_states` 渲染，并放在 metrics 之后。

规则：
- `target.scheduler_states` 与 `baseline.scheduler_states` 均可展示
- 空数组不渲染调度状态模块
- `degraded=true` 沿用现有劣化样式
- JS 不自行判断 degraded

## 调度状态视觉恢复
- 轻量“小标题 + 紧凑行列表”
- 左状态名，右数值
- 默认白底
- 仅 degraded=true 行浅红
- 劣化为小胶囊
- 不改数据契约与业务判断


## 帧分析“打开 Trace”按钮

每个帧卡片右上角新增 `打开 Trace` 按钮。

数据契约：
- 推荐在 frame item 根级提供 `trace_url`
- 兼容读取 `target.trace_url`
- 没有 trace_url 时不渲染按钮

点击行为：
`window.open(trace_url, "_blank", "noopener")`

因此内部可以把 `trace_url` 映射成：
- 可直接打开 Trace 的普通 URL
- 内部工具支持的自定义协议 URL
- 或本地/平台已支持的跳转地址

模板不负责推导 Trace 路径或拼接业务参数，只负责打开已有地址。


## Trace 按钮位置调整

“打开 Trace”不再显示在整个 frame-card 右上角。

现在：
- 目标版本卡片右上角：显示目标帧的“打开 Trace”
- 基线版本卡片右上角：显示基线帧的“打开 Trace”
- 直接替换原先 T-001 / B-017 这类 Frame ID 的展示位置
- 页面不再展示这些 Frame ID 文本

数据契约：
- target.trace_url
- baseline.trace_url

每个版本打开各自对应的 Trace 地址。


## Trace按钮实际渲染修复

修复上一版“定义了 traceOpenButton() 但没有真正插入 versionPanel”的问题。

现在 versionPanel header 明确为：
- 左侧：目标版本 / 基线版本 + 状态
- 右侧：traceOpenButton(data)

并移除 versionPanel 内容区中重复的“帧ID”行。

## 根因结论的比较边界

已匹配基线帧的结论用于解释两帧差异；未匹配帧的结论用于解释目标帧自身问题。二者不能混为两个版本独立的根因分布进行相减，不能据此输出根因劣化或优化数量。禁止将一个操作的全部丢帧数分配给该操作出现的每个根因。根因页展示具体问题、支撑证据和处理建议；版本丢帧总量比较仍按原始丢帧表口径进行。

因此原先 header 右侧的 T-001 / B-017 位置现在真正被“打开 Trace”按钮替换。
