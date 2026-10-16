# Agent 1：原生事实与完整范围选择

你负责 PerfSage 完整原生迁移的输入事实和范围模块。用户自行分配了此任务；不要再
启动其他 Agent。共享工作区有其他未提交工作，不覆盖、不回滚他人文件。

先读根目录 `AGENTS.md`、`docs/architecture-v1/{README,contracts,migration}.md`、
`docs/native-analysis-completion-plan.md` 和 `native/analysis_unit_contract.h`。
本轮目标是生产分析单元的一次 C++ 执行，不是新增可调用但未接通的演示接口。

## 你的职责

主控制器开始接线后的实际 IO 补充见
[native-completion-integration-io.md](native-completion-integration-io.md)，特别是物理资产路径、
原生恢复资产和配置中的官方 TraceStreamer 导出来源。应同时满足共享头与该 IO 协议。

实现共享头文件声明的 `perfsage::unit::load_sources` 和 `plan_scopes`。
实现文件建议为 `native/unit_sources.h/.cpp`、`native/unit_scopes.h/.cpp`。
可以维护 `fact_store.*`、`sys_decoder.cpp`、`trace_lexer.cpp`；不改共享会话入口。

需要覆盖：

- 盘点生产现有支持格式和准备资产，补齐原生事实装配。SYS 复用现有 Store；文本及
  官方导出 DB 等不能继续由 Python 逐事件构建事实。压缩／下载／外部工具进程可由
  输入准备层处理，准备后事实解码与构建仍在 C++。不能静默丢掉既有支持格式。
- 保持事实各族、ns 精度、异常流修复、事件顺序、质量、生命周期、缓存身份和能力
  语义。不可表示输入显式报错，不能截断、绕回或制造正常零值。
- 普通帧／雷达／自动 Fence／Excel 窗口／自动启动与窗口启动的范围选择、候选目录、
  里程碑和关联状态。应用帧范围优先级、旧兜底、平台差异、原阈值和边界行为保持。
- 产生原始观测窗口和实际取证范围两种信息，不把应用侧超出观测窗口的合法范围截掉。
  输出关联帧／线程事实，postAndWait 的责任分配交 Agent 2，不在这里判根因。
- 为操作对比保留基础帧全集，包括非 jank 和后续执行 ID；深查计划与基础目录分开。
- 时钟锚点、文件名规则与不确定性保留；不要把 `@` 后数字当时间。

主要行为参考：`vnext/jank_detection.py`、`vnext/window_fence_chain.py`、
`startup_auto.py`、`startup_association.py`、`startup_first_draw.py`、`startup_harmony.py`、
`startup_guest.py`、`startup_milestones.py`，以及 engine 中 derive/metric authority。
这些路径均位于 `src/perfsage/` 下；不能仅翻译最常见的 doFrame 分支就标完成。

## 边界和协作

只读事实通过 SourceSet 交给 2/3，所有权活到整个原生单元结束。热路径保持紧凑类型，
不调用无范围 Store.project() 生成整份 raw JSON，再让下一阶段重新解析。
不修改 `analysis_session.*`、Python engine／CLI／workbench、构建或安装清单。
需要调整其他 numeric kernel 时，先把文件名及原因交主 Agent 协调。
共享类型有缺项先报告主 Agent，由主 Agent统一修改头文件，不创建平行类型。

不能调整根因、预算、候选优先级、冻结输出和缓存业务版本。旧 Python 计算路径的
删除由主 Agent 在完整接线和验收后处理；不要擅自删除合法输入／发布职责。

## 交付和验收材料

先回报职责映射及共享接口缺项，随后实现。编写可由主 Agent集中运行的测试，覆盖
各格式事实、丢失事件、生命周期、时钟、自动／Excel 范围、Fence 关联失败和兜底、
多短帧／长帧、AOSP／鸿蒙／卓易通、正常帧与多执行 ID。
按用户要求，模块齐备前不自行开展全仓／真实数据行为验收；可做必要编译检查。

交付列明：改动文件、入口／返回字段、格式与模式覆盖矩阵、测试位置、共享构建清单
需要增加的准确文件名、尚未完成项。不能用 TODO、固定状态或空目录冒充实现。
主 Agent 会把本模块接入真正的控制台／脚本单元；局部完成不等于生产迁移完成。
