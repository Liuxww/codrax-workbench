# 兼容与报告修复 cleanup 独立验证（2026-10-28）

## 范围

基于 `8f889d2e`，只提交 Windows 构建兼容、OH 雷达帧识别、Python 3.8 报告预览及相应分析身份和测试。未合并 master，未纳入完成帧存储／发布、事实窗口复用、报告卡片和其他未提交改动。

- Windows 非 GCC 工具链在生产和 smoke 对象统一使用 `_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR`，采用 MSVC STL 支持的运行时互斥量构造方式；放在最终源路径参数之后，与此前验证对象的实际参数顺序一致，复用已有缓存，不更改编译语义。
- C++ 雷达识别使用真实记录的、闭合同步 ReceiveVsync 祖先；缺失 now／vsyncId 为 null，不按附近帧、标题数字或计数推断。不接受 ReceiveVsyncExtra，也不把无父链标记挂到邻近帧。阈值、显式帧数限制、优先级和预算保持；缺失可选元数据时不再漏掉原有雷达帧。
- Python 3.8 报告预览用 startswith／切片处理原有 function: 身份，保留来源、线程、命名空间和原始调用定位，不按名称恢复身份。

分析指纹加入 `oh_radar_association=recorded-receive-ancestor/2`，旧结果不原地修改。公共 ABI、事实格式与 UML 接口／依赖不变，未新增依赖或 Python 根因规则；独立 OH RS 阶段和卡片仍被删除。

## 复现与验证

旧版本独立源码和旧库复现：雷达新增用例中 4 失败／1 通过；Python 3.8 raw_preview_index 抛出 str.removeprefix AttributeError；旧构建产出的互斥量测试库在 Python 3.8 子进程加载调用时出现读取空地址的访问冲突。

新版本使用 G 盘 LLVM、正式构建脚本和增量缓存构建，不再注入临时构建补丁。80 个生产单元中 79 缓存命中、1 个重编；31 项完整 C++ smoke 全部通过。全部冻结源文件与 DLL SHA256 逐项复核。

真实 Python 3.8.3：Windows 编译／加载、报告预览和构建缓存 18 项通过；原生雷达阈值、报告到达、独立 RS 删除、原始预览和数字分组扩展集合 42 通过／8 失败，共 60 通过。8 项失败均来自 test_native_window_raw_preview.py 的既有 Fence 帧关联／唤醒端点断言；原始源码和旧库复跑该模块为 8 通过／8 失败，逐项核对失败集合完全一致。本次没有重生成冻结基线或修改这些断言。

同一真实 SYS Trace 在 Python 3.8 与新原生库执行通过，源文件哈希校验通过，3 帧时长与既有记录一致；vsync 2651 保持 5 次同组调用、排他 Running 11,159,895 ns 和 5 个原始名称。原生调用 28.048 s，仅作行为验证，不代表性能 A/B 或现场规模验收。

DLL SHA256：`1646cd7b40aa9f411ee7457a59afcbb04a3f8eb7126e91f0043b9d41c6eb5faa`。

证据目录：`G:\codrax_test\outputs\compat-report-cleanup-push-20261028`，包括旧版复现、构建与冻结元数据、Python 3.8 回归和真实请求／结果。真实 Trace、私人配置与运行产物不提交。

## 部署与回退

本次只提交推送，不部署、重启服务或打开报告。部署须从对应提交构建原生库，配对发布 Python 分析指纹和原生产物；本机继续使用 G 盘环境及 start-service.py。
回退对本次提交执行 revert，并配对恢复原有已验证 Python／DLL 快照，不覆盖其他工作区修改；若在旧 Windows CRT 上重建回退版本，沿用此前验证所需的显式兼容宏。
