# A01-BATCH-V05-INTEGRATION 私有窄组合交付

## 范围与输入

任务只处理 V05 与已独审 REV2/REV3 的通用 reduce 接缝。固定输入及 SHA 见 delivery/checks：REV2 aa451841…、REV3 d1752627…、V05 12e9f991…、V05 独审 f4e1976d…。原 REV2 121、REV3 6、V05 20 项均重新物理核对，不修改/重封。仅新 rev4-v05 私有目录与本文，不写产品，不接管 R13/O04/H02 算法、RS2、公共头/台账；不合入 V02/V03/R12。

## 单文件精确接线

native/unit_population.cpp 的 base 是已审 REV2 staged 后像 5575323022ac5f53e7212680624d7e77a91999a02996f4230373ae6c2cdfb3f6，不是当前生产树漂移件。新后像 df8c3b4df2df1257c118bcb7475e566a981969fa01c38ca3b9ab4312faa8a33d；7-hunk unit_population.cpp.patch 只作用此 base。保留 verified outcome 校验后 move、seen 指针借用、accepted 指针延后物化三个减副本方向；同时保空 fingerprint guard、原位填实/capture、原 source/payload 错误顺序、legacy_startup_receipt 裁剪。输出物化每 32 个单元按原 check_cancelled 轮询。无接口、C ABI、结果 schema、取证、计数、冻结基线或预算改变。

## 实际检查与准备测试

prepare.py 已执行退出 0：四个 delivery pin、旧 artifact 摘要、11 个精确替换、7-hunk patch 在内存独立回放同一后像、三个 Python 文件 AST 成功；原 host grant helper 与 M03/U02/O04/R13 段逐字节一致，node_upper 继续实际 sizeof(pair<const string,SavedUnit>)。没有 C++ 构建、语法编译、pytest 收集、DLL 加载或原生调用。

新增独占 test_native_receipt_r13_v05_a01.py：13 个参数化 C ABI 情况，覆盖 8193 主 seen、首份 R13、长 key/数字/bool、missing/null analysis、冲突/缺 payload 先后、legacy 裁剪/顺序及取消。依赖原 REV3 修复后的 test_native_startup_host_replay_a01.py；原 V05/REV2/REV3 测试断言原封复用。新测试强制绑定本 TU 后像；后续组合改 TU 时需独立审核新的候选身份。

新增 native_receipt_output_cancel_a01.cpp：编译实际候选 unit_population.cpp 的测试 TU，仅拦截其真实 legacy 投影函数；首次输出复制后同线程置 flag，断言第 32 份后取消、未返回，再清零正控正常返回 96 份。需链接新构建对象且排除单独 unit_population.o；尚未编译/执行，不声称通过。

新增 sample_receipt_r13_v05_a01.py：新进程 1/N unique/duplicate 局部成本测量，校验真实库/ABI/source pin，记录实际 C ABI 墙时与进程级峰值及文档大小。未运行，无提速/峰值收益承诺。

## live / 未决

真实生命周期、H/T/A/M/Q/U/O/R 预算顺序与 once-charge 说明见 live-budget-and-lifetime.md。新 SavedUnit 尺寸在现有 sizeof 表达式真实求值，没有硬编码旧布局、读 JSON 授权、释放主 map 虚构空间或增加 8MiB/256KiB。accepted 借用表属于业务替代存储，不作为 optional 新准入额度。

最初组合风险是 fingerprint 短路误报重复冲突，不是已证空指针崩溃。官方 C ABI parser 拒非有限 JSON；直接 typed 非有限 Value 域仍 needs_evidence，由 A00/契约 owner 对齐，未添加新精度/序列化框架。原生完整行为/ASAN/实际 sizeof/取消/局部成本仍 prepared_not_run，交 a00_intake_verify 独立复核及全部停写后集中验收。封版后停止，不自行下一项。
