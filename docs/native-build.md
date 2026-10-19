# 原生库构建与增量缓存

## Linux clang++ 软链接与运行库

编译器调用使用保留名称的绝对路径：`/usr/bin/clang++` 即使指向
`/usr/lib/llvm-10/bin/clang`，也不能以 realpath 后的 `clang` 名称执行。
Clang 按调用名称选择 C/C++ 驱动；`.cpp` 编译可正常完成，但以 C 驱动链接纯对象
文件会漏掉 C++ 运行库，加载时可出现 `__cxxabiv1::__class_type_info` vtable 未定义。
对象缓存仍校验实际可执行文件的内容摘要，另保留调用路径作为工具身份。

Linux 共享库链接增加 `-Wl,-z,defs`，未解析符号必须在链接阶段失败，禁止将这类候选
发布为已完成库。update 的独立加载校验仍保留。修复后重新运行项目根目录的
`python3 update.py`；不需要手工安装一个不同 LLVM 版本或删除整个缓存。调用身份
变化时首次会重新编译，后续按依赖复用。原优化等级不变。

回归见 `tests/test_native_cpp_driver_link.py`：跨平台模拟 clang++→clang 别名，验证
对象编译/共享库链接都保留 C++ 驱动，Linux 符号检查及链接失败保留旧库；另有实际
Linux clang++ 软链接、RTTI/标准库加载和缺符号拒绝用例，在 Windows 明确跳过。
本机集中运行该套件、test_native_build_cache 和 test_workbench_update：40 passed、
1 skipped（实际 Linux 用例），107.41 s；日志 outputs/compiler-driver-fix-20261016/tests.log。

构建属于 Python 开发/部署编排，不改 C++ 分析策略、ABI、运行预算或分析缓存版本。
编译参数保持 Clang/GCC `-O3 -Wall -Wextra -Werror`，MSVC `/O2 /W4 /WX`；
原生 smoke 的 `/UNDEBUG` 或 `-UNDEBUG` 保留，仍使用本次链接库的同一组生产对象。

```text
源码更新 → update.py → build_native.py → NativeBuild → 编译器
                              ↓              ↓
                         原生验证/发布    项目内对象缓存
```

## 日常使用

Linux 首次部署使用根目录 `start.py` 自动编译、运行原生 smoke 并检查服务账号加载；
已有部署更新仍使用根目录 `update.py`，不需要多执行编译命令。更新脚本自动启用
增量构建，缓存固定在 `<项目>/runtime/build/native-cache`，不放到 `/tmp`，也不随
每次更新的 staging 目录变化。保留 runtime 目录后解压替换源码，内容未变的文件即使
mtime 变化仍可复用。首次构建、编译器/编译参数改变时需要重新编译。

手动构建及完整验证：

```sh
python scripts/build_vnext_native.py --incremental --smoke-tests --cache-dir runtime/build/native-cache
```

自动并行数为 `min(8, os.cpu_count())`，可通过 `--jobs 4` 指定本次编译进程数。
这是构建参数，不改变控制台分析 worker 配置。`--output` 指定候选输出位置；
输出目录变化不影响显式 `--cache-dir` 内对象的复用。未指定缓存目录时使用输出目录
下的 native-objects。旧对象缓存不删除，但新依赖契约首次使用时会重新构建。

## 依赖与验证

- Clang/GCC 使用编译器 `-M` 输出包含系统头的真实传递依赖；MSVC 使用 `/E` 的
  文件行记录。依赖扫描也并行执行，不以正则匹配源代码 include 列表替代编译器。
- 每个对象绑定实际依赖内容、编译器内容、编译参数和工具链环境，并校验对象摘要。
  修改无关头文件不会重编其他对象；新增可选 include、条件依赖、SDK 头变化也会
  重新扫描和失效。不会只凭 mtime 或文件存在认定缓存可用。
- 保持生产对象的原始链接顺序。编译失败或输入在构建中变化时不发布候选。
  六组 smoke 仍全部执行；只复用其已经验证身份的编译对象，不缓存测试通过结果。
- 更新仍在编译后 load-check，备份原库后原子替换，再重启和健康检查。编译或
  load-check 失败保持服务停止，不能因为存在旧缓存而启动。仅修改 Python/Web 时
  原生对象无需重新编译，依赖核对、链接及 load-check 保留。

库旁的 `.build.json` 记录 build_stats：生产/总对象的 compiled、cache_hits、
dependency_scans、jobs 和总耗时。扫描不等于重新编译，日志明确区分两者。

## 验收产物

同机、同源、同优化参数的串行旧构建、并行新构建、无改动/换 staging 输出的构建
记录在 `outputs/build-speed-20261016/`。运行命令、环境、进程树峰值内存及耗时
保存在各场景 JSON，最终汇总见该目录 summary.json。此测量不清空系统页缓存，
“首次”指对象缓存为空；服务运行库不随本测试切换。

2026-10-16 Windows / Clang、4 物理核 8 逻辑核、15.91 GiB 内存，同一份 43 个
生产源文件且每次执行全部六组 smoke：

| 场景 | 旧构建 | 新构建 | 耗时减少 |
| --- | ---: | ---: | ---: |
| 空对象缓存 | 518.71 s | 273.52 s | 47.3% |
| 无源码变化（新构建同时换输出目录） | 71.58 s | 57.12 s | 20.2% |

首次构建进程树峰值 RSS：旧约 0.59 GiB，新约 1.93 GiB；无变化构建分别约
0.28/0.24 GiB。并行编译以更多内存换取速度，未降低优化级别或跳过验证。
新无变化构建生产对象 43 命中、测试对象 6 命中，仍链接并运行六组验证。
后续实际缺陷修复的单 cpp 增量构建为 60.82 s（unit_operations 自身编译 10.31 s），
生产对象 1 编译/42 命中、测试对象 6 命中，包含链接与六组验证；不是与旧版同源的局部变更对照。
局部传递头、无关头、新增可选头、参数变化、缓存损坏、构建中输入变化由
`tests/test_native_build_cache.py` 的实际编译行为测试覆盖，不将小夹具等同于全项目性能。
工具链环境（包括 PATH）变化会保守失效。Linux GCC 和真实 MSVC 的耗时仍待目标机验证。

本机复现使用同一 Python 和编译器，产物目录使用独立缓存：

```powershell
$env:PYTHONPATH="$PWD/src"
& outputs/workbench-local/venv/Scripts/python.exe outputs/build-speed-20261016/measure.py after-cold outputs/workbench-local/venv/Scripts/python.exe scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --cache-dir outputs/build-speed-20261016/after-cache --output outputs/build-speed-20261016/after/perfsage.dll
& outputs/workbench-local/venv/Scripts/python.exe outputs/build-speed-20261016/measure.py after-warm-staging outputs/workbench-local/venv/Scripts/python.exe scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --cache-dir outputs/build-speed-20261016/after-cache --output outputs/build-speed-20261016/new-stage/perfsage.dll
```

冷构建复测须使用新的空 cache-dir；已记录结果不要覆盖。旧实现快照与启动器保存为
产物目录中的 build_native_before.py / run_before.py，各测量 JSON 保存完整旧命令。
Fence 观测身份修复发生在上述同源对照完成后，单独记录 fence-build.log，不混入提速比例。
