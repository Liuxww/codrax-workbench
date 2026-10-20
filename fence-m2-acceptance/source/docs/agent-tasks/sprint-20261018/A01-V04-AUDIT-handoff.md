# A01-V04-AUDIT 交接：缓存写端读放大诊断与兼容反例

任务：`docs/agent-tasks/implementation-v2/external-dispatch/V04-AUDIT.md`
（V04 专项诊断，不是 V04 优化开工；原 RS2-4 身份/事实缓存所有权与在途保护不变）。

状态：**诊断 + 测试准备完成，原生部分 `prepared_not_run`**。
未修改生产、未改暂存产品优化、未改事实/缓存格式/校验/版本/RS2 身份实现，
未编译产品库、未替换 DLL、未重启服务、未写 ledger 或架构文件。
原 V04 主任务仍为 `design / awaiting_handoff`，本项**不**将其改为实现中或已优化。

## 1. 实施设计（依据 → 落点）

依据：根 `AGENTS.md`、`implementation-v2/README.md`、`priority-and-depth.md`、
`design-addendum.md` D17、`work-items.md` V04、原 `ledger.json` 的 G01/V04、
`RS2-4-recovery-identity-handoff.md`、`architecture-v1/README`/`contracts`/`migration`
的相关边界（事实缓存、身份信封、C++/Python 分工），以及实际源码。

实际落点（当前工作树内容，均非本项修改）：

| 位置 | 作用 |
|---|---|
| `native/fact_store.cpp` `Store::save`（约 1176 行） | v4 写入 + 关流 + `file_size` + 回读校验 + footer |
| `native/fact_store.cpp` `checksum_prefix`（约 1013 行） | 64 KiB 分块读回、FNV-1a/64、每块 poll 取消 |
| `native/fact_store.cpp` `Store::load`（约 1222 行） | 末尾 8 字节 footer + 独立复核 + 从头解析 + 尾部字节拒绝 |
| `native/unit_sources.cpp` `persist_recovery`（约 384 行，内部链接） | 写身份信封 → tmp 保存 → rename 发布 → 失败清理 |
| `native/unit_sources.cpp` `load_sources`（约 1939 行调用） | 冷路径唯一保存调用点；取消时重抛，其余失败仅记 `recovery_status=failed` |

本项不新建第二份缓存实现：字节比较只用生产写端产物，完整性判定只用生产 `load`
（含 C ABI `perfsage_facts_open`），不重写 checksum/footer 作 oracle。

## 2. 诊断结论（四类，互不替代）

1. **可证实的额外读**：每次成功保存额外读 `payload_size = file_size - 8` 字节。
   来源：`save` 关流后 `file_size` + `checksum_prefix(path,payload_size)`。
   附带：写后多 3 次 open/close 级系统调用（stat、回读流、append 流）。
2. **需集中窗口实测的局部成本**：少读字节数可算；时间、IO 次数、冷/暖缓存差异
   与真实资产尺寸下的收益未测。本项**不**给秒数或吞吐结论。
3. **身份边界阻塞**：`native_recovery_identity` 两字段信封、`IdentityInteger`
   拒绝、`fact_generation == 4`、load 独立校验归 RS2-4/A00；V04 只能断言未被改动。
   需要新身份编码或统一标量时必须先回 RS2-4 所有者。
4. **建议最小改动**：过滤 `std::streambuf` 在写入时累计同一 FNV-1a/64，
   删掉 `file_size` 与回读；不改任何 `put(...)` 调用点、不改 `checksum_prefix`
   的 load 用途、不改格式/版本/generation。提案**未实施、未测试**。

另外两处必须由原 V04 作者判定的既有语义：取消在"写完→回读"相位也会响应
（抛 `fact store load cancelled`，改造后该相位消失，但发布前 `check_cancelled`
仍会阻止缓存落地）；Windows 上 `persist_recovery` 的 `remove(final)`+重试
rename 存在既有非原子窗口（不属写端格式，不在本项范围）。

## 3. 交付物（独占目录 + 本文件）

目录：`outputs/external-cooperation/V04-AUDIT/`

* `diagnosis.md`：调用链、v4 全字段字节格式、save 的 IO 序列、
  取消/失败/发布真实语义、身份边界阻塞、建议最小改动与风险点；
* `staged/tests/native_cache_write_compat_v04_external.cpp`（独占测试名）：
  直接链接候选生产 object，构造空 / 元数据 / 小 / 大列 store，
  覆盖 save→load 等价、重复写字节一致、覆盖写、9 类截断/损坏拒绝、
  `IdentityInteger` 拒绝且不留文件、写前与写中取消、打断后的半成品被拒并可恢复、
  打开失败不产文件；
* `staged/tests/test_cache_write_compat_v04_external.py`（独占测试名）：
  15 项静态不变量（三代魔数、8 字节 footer、FNV 常量、先校验后建文件、
  footer 最后追加、load 独立复核 + 尾部拒绝、取消契约、身份标量拒绝、
  generation 4、RS2 信封、tmp+rename+失败清理）；
  真实原生路径（合成 ftrace，非真实 Trace）验证冷写发布 `saved`、无 `.tmp-*` 残留、
  二次 `reused`、空输入不发布、预取消不发布；参数化 9 类变体全部被 load 拒绝；
  信封字节经写路径不变；跨候选（改造前/后）逐字节一致 + 互读（需两个候选）；
  进程级 IO transfer 计数观测（只记录，不断言收益）；
* `staged/scripts/v04_static_diagnosis.py`：产出 `reports/static-check.json`；
* `staged/scripts/run_native_cache_write_compat.py`：按候选 sidecar 的源码清单与
  flags 复用生产 object 编译/链接/运行 C++ 探针，源码漂移则退出码 2 拒绝；
* `staged/patches/fact_store-hash-on-write.proposal.md`：建议最小改动（未实施）；
* `reports/static-check.json` / `.log`、`reports/exclusive-test.log`、
  `reports/io-cost-plan.json`；
* `delivery.json`：逐文件 SHA、前像/后像、命令/日志、通过/失败/跳过/未运行、
  实际调用点、输出契约与版本、剩余项。

公共接线改动：**零**。未改 `src/perfsage/vnext/build_native.py` 的 smoke 名单，
C++ 探针通过任务内脚本显式编译，不登记进产品构建。

## 4. 实际执行（本机：Python 3.8.3 / pytest 5.4.3）

```powershell
python outputs/external-cooperation/V04-AUDIT/staged/scripts/v04_static_diagnosis.py
# exit=0  invariants=15 broken=0  save_payload_readback=True save_inline_checksum=False
# reports/static-check.json sha256=6bbe178cba6b95160cfb6df85917f1e3999cbcccfe698317845c804d4c42d3aa

python -m pytest outputs/external-cooperation/V04-AUDIT/staged/tests/test_cache_write_compat_v04_external.py -p no:cacheprovider -rs
# exit=0  4 passed, 17 skipped
# 17 项跳过原因统一为 prepared_not_run: PERFSAGE_NATIVE_LIBRARY is unset

& .toolchain\LLVM\bin\clang++.exe -std=c++17 -fsyntax-only -Wall -Wextra -Werror `
    -I native outputs\external-cooperation\V04-AUDIT\staged\tests\native_cache_write_compat_v04_external.cpp
# exit=0（仅语法检查：无 object、无链接、无原生调用）
```

本次**未执行**：C++ 真实编译/链接、原生库调用、真实原生路径发布/恢复、
跨候选逐字节比较、IO 计数。全部按 `prepared_not_run` 记录，命令见
`staged/tests/README.md` 与 `delivery.json`。

环境说明：首轮静态诊断时本机 `outputs` 目录对派生子进程不可写，按项目既有做法
用附属脚本尝试修复文件权限，脚本在 `F:\Pythonproject\PerfSage\outputs` 因缺
`WRITE_DAC` 拒绝修复（报告 `F:\Pythonproject\acl-repair-v04audit\acl-report-4d4bd6b370f24384ba6bf38c8e8ff544.jsonl`）；
会话随后获得完全文件权限，上述命令直接写盘完成。该问题为本机文件权限，
非产品缺陷，未改动任何产品文件。

## 5. 交回原 V04 的接手点

1. 先按当时 `native/fact_store.cpp` 实际内容重核诊断锚点（该文件正被其他会话改动，
   行号会漂移），再决定是否采用"建议最小改动"；
2. 在集中窗口用**同一稳定源码**构建两版候选（改造前/后），只用
   `native/fact_store.cpp` 不同，方可做逐字节归因；否则用例会显式拒绝比较；
3. 逐字节一致、互读、损坏/截断/取消/发布、身份信封不变是**必须项**；
   少读字节 = `file_size - 8` 可证，时间/IO 收益必须实测后才可表述；
4. 不得借本项放宽 `IdentityInteger` 或改动 load 校验；身份编码变化回 RS2-4；
5. 本项未更新冻结输出、未更新 ledger、未自派后续任务；验收与集成归领航与 A16。
