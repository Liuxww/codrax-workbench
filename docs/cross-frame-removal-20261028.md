# codrax 删除跨帧补充结论

分支：`codex/core-only-cleanup`。本次仅提交跨帧补充删除及直接相关测试、文档。

删除正常参考帧的 `phase_work_*`、历史低频函数的 `rare_work_*`、脏布局跨帧
N/M 命中比例，以及对应生产、统计、审计、选择器和前端残留调用。保留本帧
确定性根因、实际 Running、基线证据、帧匹配历史特征。冻结输出基线未重生成。
内部选择器 `perfsage_select_phase_work` 不再导出；共用分析单元 ABI 不变。
Python 分析指纹增加跨帧解释删除语义，旧结果不原地改写。

完成帧 SQLite、帧卡片发布、独立 OH RS 删除、Boost、数组所有权和函数数字分组
不在本次提交中。混合文件按内容拆分；共享工作区其他修改保留。

验证在 `G:/codrax_test/outputs/cross-frame-cleanup-push-20261028/candidate`
进行，来源为 `790f914b` 加本次补丁，排除其他未提交业务变化。
使用 G 盘 LLVM、现有增量缓存及 Python 环境，缓存和临时目录均在 G 盘。
本机验证启动器向生产与测试对象统一传入标准 STL 兼容宏
`_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR`，避免旧 MSVCP140 的既有 mutex 问题；
本次没有将这项独立构建修复混入提交。

- 完整原生库构建及同源 29 项 smoke 通过，含恢复、取消、查询与大结果流。
- 定向回归最终 153 项通过：首轮 152 通过、2 失败；同步两处阶段测试后，
  受影响的 39 项全部通过，其他 114 项仍对应同一未改变的候选实现。
  两处失败分别要求已删除的 `explanation_work`，以及 HEAD 已不存在的
  `business_pairing`。没有修改冻结分析输出。
- 架构契约 20 项通过；权威 UML 模型及 04-kernel、07-history 生成图同步。
- 四组前端脚本通过。完整脚本束先复现 `crossFrameInsightList` 未定义导致帧卡
  初始化失败，删除该残留调用后单侧、双侧及页面切换通过。
- 真实双 Trace 检查点原生归并重放通过：22 帧的第一根因树、假设数组、顺序和
  所核对数值无差异，无 phase_work／rare_work 新增结论。仅忽略
  runnable-contention 内部诊断时钟，不忽略业务时长或次数。
  本轮重放含解码耗时 75.945 秒，采样峰值 USS 2,184,347,648 字节；未做独立
  同环境性能 A/B，不声明提速或内存收益。该检查不等同于重新解析或完整重跑
  Trace，也不代表 4000 Trace 或现场验收。证据为 `real-replay.json`。

日志：上述输出目录中的 `build.log`、`native-tests.log`、`phase-final-tests.log`、
`architecture-tests.log`、`frontend-before.log`、`frontend-after.log`、`real-replay.log`。

部署需配对本次 Python 指纹和重新构建的原生库，本次不替换本机服务。
回退使用本次提交的 `git revert`，配对回退发布产物；不覆盖其他未提交修改。
