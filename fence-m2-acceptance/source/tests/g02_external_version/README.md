# G02-VERSION-CASES 独立版本比较验收输入

本项目任务的独占测试目录。身份 `A16-G02-VERSION-CASES-20261018-v1`，合同
`g02-external-version-suite/1`。这些实例是**待执行的独立验收输入**，不是产品通过证明；
当前工作树不是冻结候选，原生链状态为 `prepared_not_run`。

## 边界

- 只写本目录、`outputs/external-cooperation/G02-VERSION-CASES/` 和
  `docs/agent-tasks/sprint-20261018/A16-VERSION-cases-handoff.md`。
- 不修改产品源码、作者测试、公共 conftest、默认库、冻结输出基线或台账。
- 合成输入全部是本目录生成器写出的小型 `ftrace`，不放真实 Trace 或私有配置。
- 期望独立编写：先用 `generate.py` 的帧计划写死计数，再用 `oracle.py` 从实际字节复算，
  最后才允许原生链断言；产品结果从不被写回期望。

## 文件

| 文件 | 作用 |
| --- | --- |
| `generate.py` | 输入生成器：帧计划、目录身份、`cases.json`；`--write` / `--check` / `--seal` |
| `oracle.py` | 独立 oracle：原文法、半开区间、按检测条件分类、完整分母 |
| `guard.py` | 冻结校验、产品源码 SHA 守卫、显式候选绑定；拒绝默认库/缺失/过期候选 |
| `cases.json` | 冻结用例矩阵（输入、独立期望、负例、产品路径、覆盖标签） |
| `inputs/` | 生成并冻结的原始合成 ftrace，按 `<case>_<execution>/hitrace/` 布局 |
| `native_chain.py` | 正式 `create_run→native→checkpoint→reduce→ResultReader` 链（预置，未运行） |
| `run_chain.py` | 唯一原生执行入口；无候选时返回 `prepared_not_run`（退出码 2） |
| `test_version_cases.py` | 现在可运行的验收机制检查（无原生调用） |
| `freeze.json` + `seal.py` | 冻结清单与锚，禁止 `update/regenerate` |

## 现在可运行

```powershell
# 1. 输入生成器自检（字节一致 + cases.json 由生成器推导）
runtime\venv\Scripts\python.exe tests/g02_external_version/generate.py --check

# 2. 结构与机制检查（不加载原生库）
$env:PYTHONPATH='src'
runtime\venv\Scripts\python.exe -m pytest tests/g02_external_version -q -p no:cacheprovider
```

`test_version_cases.py` 当前覆盖：冻结与锚、生成器可复现、源码守卫、覆盖矩阵、
负例存在性、原文法与半开区间复算、正式 `create_run`（原始 ftrace → 冻结 manifest）、
请求身份对输入顺序敏感而对 attempt 不敏感、重复收据暂存、候选拒绝与
`prepared_not_run` 边界。

## 原生链（需领航绑定候选后执行）

```powershell
runtime\venv\Scripts\python.exe tests/g02_external_version/run_chain.py `
  --candidate <fresh candidate dll> `
  --build <same build.json> `
  --output outputs/external-cooperation/G02-VERSION-CASES/chain-<id>
```

绑定条件：显式路径、非默认库、build 侧车 `artifact_sha256` 与实际字节一致、必需生产 TU
齐全、侧车全部源摘要与磁盘一致、冻结 `source_guard` 23 项无漂移、加载的
`implementation_identity()` 与侧车一致。任一不满足即拒绝；无候选返回 2，不产生通过收据。

链覆盖 8 组：`version_ab`、`multi_case`、`operation`、`correspondence`、`target_zero`、
`history_zero`、`failed_cycle`、`recovery_duplicate_order`。多 run 场景的期望人口来自
本套件真实前序 run 的 `analysis.json`，不手写结果 JSON；删除自建原始输入后再 reduce，
并读取 `ResultReader` 验证同一分析身份。

## 冻结与限制

`freeze.json` 同时固定：本目录全部文件、生成输入、`cases.json`、23 项产品源/头 SHA、
7 份已密封交付收据、G02 既有 8 份冻结基线 SHA。任何变化即拒绝，不提供自动重建；
确需新版本须另立身份并保留本版本。合成样例不能证明真实设备版本、生产批准或业务收益。
