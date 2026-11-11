# codrax 独立 OH RS 分析删除

本次基于 `44faeb4d`，仅提交独立 OH RS 分析删除及其直接相关测试、文档。

删除 `oh_rs_frame_planning`、`oh_rs_frame_measurement`、
`oh_rs_frame_investigation`、专用帧目录、调查续查合并、单元与全局结果汇总，
以及报告适配和独立 RS 卡片；移除 `unit_oh_rs_frames.cpp/.h` 与构建入口。
旧结果适配忽略已删除的 `oh_rs_analysis` 扩展，不再生成或展示独立 RS 人口。

应用帧目录、匹配、首条根因、统计、共用阶段诊断与应用帧 RS 事务／阻塞关联
证据保留，Fence 与启动入口保留。应用事实消费者结束后释放查询与事实，
不再为独立 RS 扫描延长驻留。分析身份增加
`frame_population=application-only-no-independent-rs/1`，旧结果不原地改写。
原生公共 C ABI 与事实资产格式不变，冻结分析基线不重生成。

完成帧存储、帧卡片直接发布、Boost、数组所有权、函数数字分组、OH 雷达与
Windows 构建修复不纳入本次提交；共享工作区这些未提交修改保留。

隔离候选目录：`G:/codrax_test/outputs/oh-rs-cleanup-push-20261028/candidate`。
使用 G 盘 LLVM、原生缓存、Python 环境、pytest 缓存与临时目录。
与上一轮相同，本机验证启动器向生产和 smoke 对象统一传入标准 STL 兼容宏
`_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR`，避免旧 MSVCP140 的既有锁问题；
没有将该独立构建修复混入提交。

验证结果：

- 完整原生库构建与同源 29 项 smoke 通过，含恢复、取消、帧差异和大结果流。
- 实际 DLL 的 98 项定向回归通过，包含五种平台选择、双侧输入、旧结果适配、
  应用帧 RS 事务关联、事实恢复、检查点写入、取消和归并。
- 架构契约 20 项、五组前端检查通过；权威 UML 模型与内核生成图同步。
- 真实 SYS 经公开任务入口完成输入接入、C++ 分析、归并和 HTML 发布，无无效
  Trace，无独立 RS 阶段或卡片。目标和基线为同一 Trace 的两份副本，合计
  317,002,994 字节，只有一份独立采集内容，不是两个独立样本。
  与历史固定结果对照，9 条应用 finding 的第一根因树、假设数组、顺序及所核对
  的 count／duration_ns 无差异。只排除 runnable-contention 内部诊断时钟，
  不忽略业务时长或次数；没有改写冻结基线。
- 本轮单工作槽整轮 166.782 秒，进程树采样峰值 USS 1,217,060,864 字节。
  对照是历史固定快照，未做同环境性能 A/B，不声明提速或内存收益。

候选 DLL SHA256：`3db9307a7bc5e0423912eb45648087943a158e457fd8faa3b14391718a47be58`。
日志位于上述输出目录：`build.log`、`native-tests.log`、`architecture-tests.log`、
`frontend.log`、`real-run.log`、`real-result.json`。
这些结果不代表全仓回归、4000 Trace 或现场部署验收。

部署需配对本次 Python 分析身份、原生库、模板和静态资源。本次不替换本机服务。
回退使用本次提交的 `git revert` 并配对原发布产物，不覆盖其他未提交源码、
真实 Trace 或冻结报告。
