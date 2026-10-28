# codrax 原生测量与 OH 雷达修复（2026-10-28）

基于 `20583fe9`，修复普通 `measure_scopes` 的 Windows 访问异常及 OH 雷达漏检。
独立 `oh_rs_frame_planning`、`oh_rs_frame_measurement`、`oh_rs_frame_investigation`
共用入口继续固定关闭，未带入 cleanup 分支的页面删除或其他未提交改动。

## 原因与实现

- 本机 Python 3.8/Anaconda 加载 MSVCP140 14.16.27012.6，系统运行库为
  14.42.34438.0。故障原生栈落在 Anaconda 的锁实现；同一最小 std::mutex DLL
  默认构造会读空指针，启用 `_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR` 后成功。
  正式 Windows MSVC/Clang 构建统一使用该 STL 兼容宏，生产和 smoke 对象相同；
  GCC/Linux 参数不变。继续共享 CRT，无新增锁实现、DLL 替换或分析回退。
- OH 雷达要求真实 ReceiveVsync 父链，却同时强制父事件包含 now/vsyncId，导致
  已有真实父子关系但元数据不完整的点位漏检。C++ 复用原始栈祖先和稳定调用身份
  定位观察范围，可选身份未记录时输出 null；不以数字后缀、时间接近或时长推导身份。
  filterType=0、严格大于 100ms、显式帧数阈值及平台隔离保持原规则。
  指纹增加 `oh_radar_association=recorded-receive-ancestor/2`，事实编码和 ABI 不变。
- 报告链路在 Python 3.8 下调用了 3.9 新增的 str.removeprefix；改成等价的
  startswith 加切片，保持保存证据的身份解析语义。

## 本地验证

- 完整生产构建成功，83 个生产对象、30 个 smoke 对象重新编译，30 项原生 smoke
  全部通过，含真实 ABI、查询、来源驻留、取消、恢复、分组、启动和大块传输。
- 分段完成 141 项不同 Python 回归。先后 19、28、55、39 项通过；每次停止处的
  单项失败均在下一组重验通过。其间修复实际 Python 3.8 报告异常，并核实、修正
  两项测试预期：缓存恢复遥测 saved→reused、报告实际名称 codrax-report.html。
  未重生成冻结基线。独立 RS 生产测试改为关闭契约，应用帧 RS 证据和底层 smoke 保留。
- 回归覆盖 AOSP/OH 雷达正向检出、阈值、可选身份为空、无祖先和伪装前缀拒绝、
  实际 HTML、目标/基线、平台、帧耗时/间隔、Fence、批量归并、恢复与取消。
  旧运行库中通过正式构建入口生成并加载 mutex/condition_variable DLL 的行为回归通过。
- 同一份 130,768,750 字节真实 SYS Trace，帧耗时及雷达两种模式均 succeeded，
  测量 complete，日志无独立 OH RS 阶段。帧耗时模式保留 4 条丢帧，side、区间和
  按序机制与该 Trace 既有记录一致；不是修改前故障库的完整输出 A/B。
  本次真实样本的雷达结果为 0 条，不将它当作真实告警正向检出验收；正向检出由合成回归覆盖。
- 被测 fixed-candidate.dll 与最终 fixed.dll SHA256 相同：
  `273f2bb0166b27472420c5440dd1b18679dff56613e8de61347bb766a9b66d21`。构建清单内全部源码/头文件摘要已与当前源码核对。

产物在 `G:\codrax_test\outputs\disable-independent-rs-20261028`：
`fixed-build.log`、`fixed.dll.build.json`、`fixed-tests.log`、`fixed-tests-final.log`、
`fixed-tests-rest.log`、`fixed-tests-completion.log`、`fixed-real.log`、
`fixed-real-summary.json`、`recovery-differences.json`、`fix-validation-summary.json`。

未执行 Linux 构建、4000 Trace 压测、部署或现场验收；并发构建期间的耗时不作性能 A/B。

## 部署与回退

使用常规 update.py 更新并重建原生库，编译参数变化会自动使旧对象缓存失效，
无需删除缓存。部署须配对 Python、原生库和前端资产；仅拉取源码不能修复运行中的旧库。
本机服务未重启，验证库未替换服务库。回退本次修复提交至配对的 `20583fe9` 产物，
独立 OH RS 入口仍关闭；旧 Windows 运行库的访问异常可能重新出现。
