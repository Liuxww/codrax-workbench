# I0-1：只读盘点内部真实调用链

你是Codax Engineering内部实施Agent。本任务只能读取和搜索代码，禁止修改任何生产代码、配置、模板和测试。

## 唯一目标

找出OSS、Codrax、Codrax后校验、版本帧匹配、版本差异结论、最终帧DataFrame、`FrameReportService.generate`和最终HTML模板在内部工程中的真实位置，为下一任务提供准确入口。

## 执行步骤

1. 从现有报告生成入口开始反向搜索真实调用链。
2. 找到传入`FrameReportService.generate`的两个DataFrame分别在哪里生成。
3. 找到单版本OSS结论写入位置，以及OSS输出unknown后调度Codrax的位置。
4. 找到Codrax原始结果解析、后校验、剔除、修正和规则补充的位置。
5. 找到版本间相同含义帧匹配、`match_reason`和`matched_status`生成位置。
6. 找到版本差异Top3根因生成和写入最终DataFrame的位置。
7. 找到ReportData装配和最终HTML模板加载位置。
8. 找到现有日志框架和配置加载入口。

优先使用代码搜索和调用方/被调用方交叉确认。不得只根据文件名猜测。找不到时明确写“未找到”，并列出搜索过的关键词和目录。

## 禁止事项

- 不修改代码。
- 不创建`perfsage_context`。
- 不接入PerfSage。
- 不调整Codrax或OSS逻辑。
- 不把内部源码、路径详情或数据发送给公网模型。

## 输出格式

仅输出一份盘点报告，按下面表格组织：

| 环节 | 真实文件 | 类/函数 | 上游调用方 | 输出数据 | 是否确认 |
|---|---|---|---|---|---|
| 报告总入口 | | | | | |
| OSS结果生成 | | | | | |
| OSS unknown分流 | | | | | |
| Codrax调用 | | | | | |
| Codrax原始结果解析 | | | | | |
| Codrax后校验 | | | | | |
| 版本帧匹配 | | | | | |
| 版本差异Top3 | | | | | |
| 最终帧DataFrame | | | | | |
| 应用汇总DataFrame | | | | | |
| FrameReportService.generate | | | | | |
| ReportData装配 | | | | | |
| HTML模板加载 | | | | | |
| 日志入口 | | | | | |
| 配置入口 | | | | | |

报告最后必须附上：

1. 一条从分析入口到HTML输出的真实调用链。
2. 下一任务最适合插入`perfsage_context 2.0`构造的位置，只给建议，不修改。
3. 所有未确认项及原因。
4. 实际使用的搜索命令或IDE搜索关键词。

## 验收标准

- 表格中的每个“已确认”项都有真实文件和函数依据。
- 能区分Codrax原始结论、后校验结论和版本差异结论。
- 能明确最终DataFrame写入发生在什么函数。
- 没有任何代码变更；请附`git diff --stat`或等价证明。

阶段测试：按`../internal-stage-acceptance.md`执行阶段0固定用例，由真实只读盘点测试生成`stage0.json`并运行PerfSage验收器；未PASS不得执行I1-1。
