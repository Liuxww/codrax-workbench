# PerfSage vNext 交付门审计

> 记录边界：本页为注明日期的交付验收对账，不能用于恢复旧适配阶段或推断当前测试已全部通过。当前接入以 [vnext 使用说明](perfsage-vnext-usage.md)为准，最新结构回归见[维护记录](code-maintainability-review.md)。

更新时间：2026-09-25。审计基准为 `perfsage-vnext-design.md` R5。这里记录能证明当前状态的产物，不把“没有发现失败”当作完成，也不把合成数据等同于真实数据验收。

## 当前结论

vNext 的 D1～D5 可运行闭环已经形成，旧入口保持不变；安装态验证能够覆盖丢帧、启动、比较账本、状态优先调查、预算续查、报告、Codrax 落盘 JSON 和 IO 文件身份转换。D6 的厂商真实 Trace／业务结果对账、当前机器缺失的原生编译环境，以及 D7 的生产切换和回滚演练仍未完成，因此目前不能标记为生产验收完成。

## 逐门证据

| 交付门 | 当前判断 | 当前证据 | 尚缺的强证据 |
|---|---|---|---|
| D0 设计确认 | 已落实到独立实现 | R5 设计；`perfsage.vnext` 独立包；旧 CLI 仅在显式 `vnext` 时路由 | 生产切换仍须用户批准 |
| D1 输入与验证基础 | 合成与公开契约已完成 | 路径/目录导入、内容哈希、JSON/JSONL/CSV 指标、probe、三账本测试、present-fence 合成矩阵 | 厂商格式 probe 结果 |
| D2 最小调查闭环 | 已完成 | external 与 present-fence 两条链路；状态优先查询；supported/candidate/insufficient；自适应报告 | 真实指标定位准确性 |
| D3 加速与恢复 | 参考/NumPy 路径已完成，原生环境验证不完整 | 分层内容缓存、批量查询、ProcessPool、BrokenProcessPool 降级、续查 token/frontier、基准与压力入口 | 当前机器无 MSVC/MinGW/Clang，不能重新生成原生 ABI 实测；1000/3000 份压力档未作为每次快速回归执行 |
| D4 扩展机制与对账 | 已形成受能力约束的实现 | 调度、marker、唤醒、优先级、频率、idle、typed Binder、typed block IO、中断；文本/gzip/HTML/单载荷受限 ZIP；显式二进制转换适配；自动 `reconciliation.json`；Codrax 和 IO 转换落盘协议 | 真实 Perfetto/HiTrace 转换程序联合验收；锁/Binder owner、厂商 present 事件仍需独立适配和真实数据核验 |
| D5 调查扩展与产品 | 合成闭环已完成 | 多维确定性分组、反例降级、约束修订、唯一源码符号门、优化候选失效、统一上下层血缘、自适应六页/缩减页报告 | 真实使用者对“核心问题”排序与建议价值的验收 |
| D6 对照验收 | 未完成 | 全仓回归、安装态 verify、100 份不同哈希合成压力已有结果 | 内部数据库适配、真实 Trace 业务对账、格式覆盖、目标服务器速度/内存、真实 Codrax 联合验收 |
| D7 切换 | 代码切换面已完成，生产演练未完成 | `perfsage vnext ...`、`perfsage-vnext ...`、脚本入口；旧命令默认不变 | 用户主动选择、任务版本固定的生产验证和实际回滚演练 |

## 最近权威验证

- 全仓回归：`tmp/full-regression-vnext-r28.xml`，1303 passed、18 skipped、0 failed。
- 独立安装闭环：wheel `tmp/dist-r28-direct/perfsage-0.1.0-py3-none-any.whl` 已安装到全新虚拟环境，安装后的 `doctor` 通过运行依赖、配置、报告资源和工作区检查；随后 `tmp/installed-verify-r28/20260925-160916-265ec963/report.html` 的 26 项检查全部为 true，包括缓存原因审计、协作式取消与恢复、受限 ZIP、二进制 Trace 落盘转换、调查续查和约束修订。
- 二进制 Trace 转换：`outputs/vnext-verification-r27/20260925-154954-4c9132f9/`；验收只接受配置白名单格式和本次调用落盘的受限 UTF-8 ftrace 产物。
- Codrax 落盘协作：`outputs/vnext-verification-r27/20260925-154958-8d9e467a/`；验收仅接受本任务 `--root-causes-out` 文件，stdout 只作诊断，并区分 `proven` 与 `frame_unproven`。
- IO 文件身份转换：`outputs/vnext-verification-r27/20260925-155001-afc16385/`。
- 合成压力：实现状态文档记录的 100 份不同内容哈希档；这不是 1000/3000 份或真实 Trace 的证明。

## 完成声明规则

只有下面条件同时成立才能把完整目标标记为完成：

1. 代码稳定后重新跑全仓回归、安装态 `verify`、语法/静态资源检查，并保存对应产物。
2. 能构建原生库的目标环境完成强制 C++ 对照；若生产不启用 C++，则明确批准 NumPy 路径作为上线配置。
3. 用户环境执行 `probe` 与 `reconcile`，对真实 Trace、业务指标、定位和关键机制完成对账。
4. 使用真实 Codrax 可执行程序验证超时、unavailable、available、失败及并发上限。
5. 执行一次显式 vNext 切换与 legacy 回滚演练，证明新任务选择不会影响既有任务。

在上述外部证据返回前，内部实现可以继续完善，但不能把 D6/D7 写成已验收。
