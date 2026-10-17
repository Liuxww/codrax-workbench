# 版本对比与操作匹配一致性复核（R12 候选）

2026-10-17，Windows、Python 3.8.3、clang++，沿用生产 O3 和原生 smoke 验证。
人工验证服务仍使用 R11，健康检查正常；本次未重启服务、未删除旧 Python oracle、
未修改冻结输出，也未重新运行已记录的旧 SYS 路径。

## 已复现并修复

1. 相同业务操作和时间窗的 `operation_type` 不同时，R11 按业务身份和时间去重，
   把两条冲突记录变成 `matched`；旧 `apply_scopes` 输出 `ambiguous_operation`。
   原生目录记录去重现保留此类冲突，完全重复记录仍只保留一次。
2. 用例、执行 ID、操作序号和名称完整时，两侧不同的工具 `operation_id` 把同一操作
   拆开。R11 实际 ABI 复现为目标帧未匹配，旧 `operation_key` 的两侧身份相同。
   共用原生 `operation_identity` 现按既有完整业务坐标建立身份；记录编号保留在原始
   scope，不额外切分帧匹配或跨执行总览。未新增身份不完整时的兜底。
3. 操作未匹配时，基础操作帧投影的 scope 原为 null，丢掉来源已经证明的用例和执行 ID；
   根因页却保留这些信息。现保留自身来源的已知坐标，操作仍明确未匹配，不补造操作名称。

计算与投影修复均位于 `native/unit_operations.cpp`，复用已有组合点，Python 没有新增
匹配或根因规则。没有跨语言接口、类关系或缓存版本变更；边界同步到架构契约。
正常无冲突输入的首根因、顺序和统计口径不变。已有保存报告不自动改写，缺陷输入需重新
分析才能获得修正后的操作归属或基线比较。

## 验证与产物

- 最终候选：`outputs/parity-followup-r12-final/perfsage.dll`，SHA-256
  `ab5652d163579a4340cc841ddacfcc4c6c3a77da38d899eebed7abcf2dbd93d9`。
- 最终构建 81.460 秒，生产对象 1 个重编、54 个复用，9 组原生 smoke 全通过。
  日志：`outputs/parity-followup-r12-verified-build.log`。
- 9 文件专项：97 passed / 2 skipped / 100.69 秒。
  日志：`outputs/parity-followup-r12-final-tests.log`；完整命令：
  `outputs/parity-followup-r12-final/test-command.json`。
  两项跳过为 Windows 符号链接权限用例，不代表 Linux 链接行为验收通过。
- 四组版本用例包含两用例、三执行 ID、24 Trace、72 帧；所有帧的用例、执行、操作和
  序号逐条对照旧 `apply_scopes`，包含正常操作，不只核对问题操作。
  单独缺失后续执行操作目录的反例中，36 帧中 30 帧匹配、6 帧明确未匹配；已知用例和
  执行保留，没有借用首轮或其他组操作。原有取消、迟到结果、恢复、物理执行去重与
  未知不能进入正式影响统计等专项继续通过。
- 保留失败记录：`outputs/parity-followup-r12-reproduce.log` 为 R11 工具记录编号反例；
  `outputs/parity-followup-r12-tests.log` 为中间候选 95 passed / 2 failed / 2 skipped。
  两项失败定位到上述第 3 项的已知 scope 丢失，修正后重跑完整 9 文件专项通过，
  未通过更新冻结基线消除失败。

## 小样本非回归对照

独立进程交替运行 R11 与最终候选各三次，共用同一组 24 份合成 Trace。
无缺陷输入的 metrics、findings、comparison_contract、operation_frame_inventory、
operation_frame_observations、operation_execution_comparisons、impact_attribution
七个完整业务投影，每次均与 R11 精确相同。

| 三次中位数 | R11 | R12 候选 |
| -- | --: | --: |
| 进程端到端秒 | 2.176910 | 1.821501 |
| 原生调用秒 | 0.079812 | 0.072819 |
| 采样进程树峰值 RSS 字节 | 59,793,408 | 60,559,360 |

数据很小、Python 启动占比大，未清操作系统文件缓存；不能外推真实 SYS 提速或规模内存。
峰值按 Python 启动器及其子进程 RSS 之和每 10ms 采样，不是精确工作集测量。
最初仅采样启动器的无效内存记录留在 `outputs/parity-followup-r12-benchmark/`，不用于
上表。有效结果：`outputs/parity-followup-r12-benchmark-final/summary.json`。

复现构建与测试见上述命令文件；小样本对照可运行：

```powershell
outputs/workbench-local/venv/Scripts/python.exe outputs/parity-followup-r12-benchmark.py --output outputs/parity-followup-r12-benchmark-rerun
```

每次使用新的 `--output` 目录；脚本不删除既有验收产物。

## 删除旧路径的门禁仍未满足

本次证明上述专项及无缺陷合成输入的一致性，没有证明全部真实非零根因输出等价。
R11 两份真实 SYS 对照仍是零检出丢帧；此前 143 个严格差异的分类保留在
`native-r8-difference-review.md` 和对应完整 JSON 中。本次没有将它们清零或宣称
严格 JSON 一致。真实版本对比、非零根因、Linux 和大规模验证继续待验收，旧 Python
oracle 在确认这些边界前保留；生产路径不增加静默回退。
