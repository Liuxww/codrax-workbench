# 函数负载数字归一化双分支验证（2026-10-28）

## 范围与行为

分别基于 master `609edb0d`、`codex/core-only-cleanup` 的 `dbae0825` 提取本功能，不合并两条分支的其他业务差异。普通帧、启动、Fence／等待依赖以及双侧函数比较在 C++ 共用名称统计键：有符号整数、小数、指数和十六进制值归为 `<number>`，其余文本保持区分。

先在原始调用树上扣除子调用，再累计同组排他 Running；不把父子包含时长当排他时长。节点、父节点、调度区间、原始名称和实例事实保留，结论提供有界原始名称列表。分组只是同类负载统计，不证明同节点重复执行或业务工作多余。这是有意的业务变化，多个实例累计后可能达到既有负载门槛；没有修改其他规则的范围、优先级或预算，没有重生成冻结基线。

Python 只增加分析指纹 `function_load_grouping=ignore-numeric-values/1`。公共 C ABI、事实格式、UML 接口与依赖关系不变；没有引入新依赖。完成帧保存／发布、事实窗口复用和其他工作区修改均未纳入；master 保留原有页面、RS 和容器，cleanup 保留已提交的删除和内存优化。

## 验证

| 分支 | 原生构建及 smoke | 定向回归 | 架构检查 | 真实 SYS Trace |
| --- | --- | --- | --- | --- |
| master | 构建成功，31 项通过 | 50 项通过 | 19 通过、1 项既有失败 | 3 帧通过 |
| cleanup | 构建成功，31 项通过 | 50 项通过 | 20 项通过 | 3 帧通过 |

G 盘 clang++ 实际构建并运行 C++ smoke 和原生 ABI 路径，未使用 Python 回退替代验证。新 C++ 测试覆盖数字语法、名称编码归组、原始父子身份、不相关名称及精确数值溢出拒绝；实际原生回归覆盖五实例累计、双侧不同 ID 对齐和嵌套父子：父排他 25 ms、子排他 20 ms，归组排他 45 ms，包含时长 65 ms。

cleanup 本机验证进程沿用已验证的 Windows STL 兼容宏 `-D_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR`，同时用于生产和 smoke 对象；该分支尚未提交的 Windows 构建脚本修复没有夹带进本次功能。master 原始基线已包含该宏。构建元数据的所有冻结源文件和最终 DLL 哈希已逐项复核。

master 架构失败为 `test_view_references_and_interface_realizations`：现有 UML 接口的 `read_fields(ordinal, paths)` 未出现在实现类成员中。用 `609edb0d` 原始测试及 UML 文件在独立 G 盘目录复现相同失败，本轮未修改 UML 模型或该测试。

同一真实源 SHA256 `783e377d48827b1eec1d5d032c6a7daeea542d03d7620539acd446f4066170bf` 在两条分支均独立校验：vsync 2651 的 AlbumGridItemNewStyle 五个原始实例归为一组，调用 5 次、排他 Running 为 11,159,895 ns，原始名称数 5；三个帧的时长与既有验证记录一致，2649 和 2653 的首要函数、状态、调用数及排他 Running 一致。该验证覆盖本次业务变化，不代表现场或 4000 Trace 验收；运行时间不作为受控性能 A/B 结论。

- master 原生库 SHA256：`7b904e0d2e3de797d34db7f79f29c784111169808d2721cc58e1102954d2a17e`；真实调用耗时 32.329 s。
- cleanup 原生库 SHA256：`f300e9600d9309e7de07c578a8a783f192c60887425dbada1a903fd42ecf6b88`；真实调用耗时 29.781 s。

日志、构建元数据、独立源码、原生回归、真实请求及结果保存在 `G:\codrax_test\outputs\numeric-groups-push-20261028`；真实 Trace 和私人配置未提交。

## 部署与回退

本次仅提交并推送，不替换本机服务，也不自动打开报告。部署时从对应分支重新构建原生库，配对发布 Python 指纹与 DLL／共享库；Windows 工具链需保持既有 STL 兼容参数。旧结果不原地改写。

回退分别在目标分支 revert 本次功能提交，并配对回退 Python 和原生产物；不合并或回退其他工作区修改。服务仍使用 `G:\codrax_test\start-service.py` 和 G 盘环境。
