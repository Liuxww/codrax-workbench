# Agent 3：原生操作、版本对比、验证与统计

你负责 PerfSage 完整原生迁移的操作归属、比较、群体验证和统计。用户自行分配了此
任务；不要再启动其他 Agent。共享工作区有其他未提交工作，不覆盖、不回滚他人文件。

先读根目录 `AGENTS.md`、`docs/architecture-v1/{README,contracts,migration}.md`、
`docs/native-analysis-completion-plan.md` 和 `native/analysis_unit_contract.h`。

## 你的职责

主控制器实际 IO 补充见
[native-completion-integration-io.md](native-completion-integration-io.md)，尤其原生归并收到的是
带哈希的 outcome 文件引用，返回完整原业务结果；不是只接收内嵌 population receipt。

实现共享头文件的 `plan_comparisons`、`validate_population`、`reduce_receipts`，
建议落点 `native/unit_comparison.*`、`native/unit_operations.*`、`native/unit_population.*`。

- 操作帧全集与重点问题操作分开。全执行 ID、正常帧、未验证和离群成员保留。
  使用同来源时钟映射和原半开区间匹配；名称、用例、执行、来源与观测身份不混用。
- 目标 AB／基线 AB 作为各自完整测试数据，沿用既有用例／执行和比较候选边界。
  不同采集不强行逐帧配对；同函数名不同机制不能误合并。
- 原始帧／函数／资源测量来自 Agent 2；先形成匹配状态、状态／函数／资源差异，
  再由 Agent 2 计算差异根因。没有基线测量不能补零或输出完整净差。
- 启动里程碑、操作级与跨执行对比、normal controls、候选分组、代表和残差计划、
  逐样本机制验证、解释覆盖率和影响归因均迁入原生。需要补证时通过 ScopeQueryPort，
  不回到 Python engine／trace_pipeline 查询或裁决。
- 各机制可并存。必须依照完整收据区分支持、反证、未检查、证据不足、不适用；
  其他机制成立不是反证，缺少覆盖不是充分检查，未完成不能进入排除／正常统计。
- 保留原候选分组特征、优先级、预算、取证顺序、缓存和统计口径；影响按观测身份
  去重。业务标签、严重程度、易变线程 ID 不得成为新的永久身份。
- 单元收据及 `reduce_receipts` 覆盖全任务：全体分组、操作跨执行视图、模式、解释
  覆盖、目标／基线统计。不能相加 TOP 列表、中位数、比例、严重程度或重复观测。
  不把原始事实或进程内句柄写进收据；全局汇总不能重新解析／调查 Trace。

参考：`src/perfsage/operation_frame_matching.py`、`operation_comparison.py`、
`operation_pattern_mining.py`、`startup_comparison.py`，及 vnext 的 paired／comparison
相关模块、population_discovery、cross_frame、hypothesis_validation、impact_attribution、
engine 中 attach_comparisons／验证／分组／覆盖、case_checkpoint 和派生结果汇总。
不要仅迁移最终计数相加，保留 Python 负责代表选择、匹配和验证。

## 边界和协作

Agent 1 生产事实／时钟／范围和帧目录，Agent 2 生产测量／根因／取证收据。
你不能重新实现其解析器、根因或独立事实查询。统计只能消费已经确认的支持收据；
模型候选与补充解释沿用既有准入，不自动等同已确认影响。

主 Agent 保留输入文件读取、显式历史选择／存储、工作单元调度、检查点／恢复和
报告发布。你负责这些边界里面的计算，不把其生命周期迁入内核。历史匹配计算如
既有结果所需也要盘点，外部历史证据由主 Agent 冻结输入，不允许你自动选择历史。

不改 `analysis_session.*`、解析／调查模块、Python 入口、构建清单和共享头文件。
共享 numeric kernel 变更先交主 Agent 协调。协议缺项先回报，由主 Agent 一处修订。
不更改冻结输出、缓存业务版本、预算或既有规则；不进行全量两两比较。

## 交付和验收材料

先回报接口缺项，再实现。编写可集中运行的测试，覆盖目标 AB／基线 AB、多用例
多执行 ID、同名不同机制、跨操作同机制、正常反例、缺字段、部分测量、缺收据、
真实反证、机制并存、代表预算、增量／恢复去重、全局汇总与原报告统计对照。
按用户要求，模块齐备前不自行开展全仓／真实数据行为验收；可做必要编译检查。

列明改动文件、原生入口／输出字段、测试、收据完整字段、准确构建文件名和缺项。
不能通过更新冻结基线、填 coverage=true、把未知补零或只交空框架消除失败。
