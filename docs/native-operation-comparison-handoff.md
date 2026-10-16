# 原生操作比较与归并交接

日期：2026-10-16

## 已交付的模块

- `native/unit_operations.*`：从冻结操作目录与紧凑帧目录构建操作帧全集；按来源、同来源时钟映射及半开区间归属，保留正常、异常、未测、未分配和无法归属的成员。
- `native/unit_comparison.cpp`：实现 `plan_comparisons`；尊重显式指标配对和精确业务身份，不跨采集逐帧配对；对完整测量给出状态、函数差异，资源差异在当前契约下标为不可用。
- `native/unit_population.cpp`：实现 `validate_population` 与 `reduce_receipts`；按完整机制签名分开并存机制，区分支持、反证、未检查和证据不足；present_fence 只有携带匹配当前观测与来源的完整帧关联证明时才参与支持或反证；归并原始样本而非分片中位数，按全局 manifest 重编号来源索引，并保留跨执行操作视图。
- `tests/native_analysis_unit_population_smoke.cpp`：覆盖配对、部分测量、不同机制同名、相同机制跨操作、present_fence 缺少／具备关联证明、验证状态、代表预算、outcome 文件长度/SHA-256 校验、派生收据显式拒绝、重复单元冲突、分片样本统计和跨执行操作汇总。

生产 outcome 引用通过 `unit_json.h` 的 `read_verified_receipt` 校验文件长度与 SHA-256，再核对结果、收据、分析指纹、单元身份、实现和冻结来源身份。相同单元若收据或业务 analysis 不同，会作为冲突拒绝。`native-derived-receipt-reference/1` 仍明确拒绝；没有合法完成单元的归并目前也会拒绝。

## 需要主流程／共享契约协调的缺项

1. **资源差异没有输入列。** `ScopeEvidence` 当前只包含状态和函数测量，没有资源测量字段。比较器不能从不存在的输入计算资源差异；需由共享契约所有者协调字段、生产者和行为测试。
2. **完整业务报告字段缺少单元生产者。** `native_execution.py::_reduce` 还要求 `engine`、`report_contract`、`ledgers`、`task_graph` 等字段；`analysis_unit.cpp` 当前装配的固定字段不包含它们，归并模块不能从统计收据反推原始业务明细。需由主流程明确其唯一生产者与合并语义，再同步契约和测试。
3. **只有排除来源、没有完成收据时无法还原旧的部分失败报告。** 冻结输入未提供原业务失败结果种子；不能捏造 findings、ledger 或 task graph。需主流程确定一个无损的失败结果输入/生产路径。
4. **跨帧模式与正常反例验证缺少调查结果。** 调查投影现已为可识别的机制收据提供 `signature_key`，机制验证据此按精确身份分组。模式影响归因仍需要跨帧模式候选、正常反例及相对风险验证；当前 `InvestigationResults` 没有提供这些候选。原生计划虽已挑选并查询 `jank_control` 正常帧，但它们没有进入调查结果或逐样本机制验证，只有浅层测量不足以确认某个具体机制被反证。归并明确给出 `cross_frame_pattern_candidates_not_provided`，不会把机制收据误当跨帧模式。
5. **完整原报告统计对照尚未验收。** 上述业务字段未进入 outcome，故无法完成与旧报告 ledgers/task graph 的归并对照；本轮没有重生成冻结基线或使用真实 Trace 验收。
6. **显式历史问题复核尚无原生阶段契约。** 主流程已经把选定历史快照冻结进单元／归并 manifest，但当前 C++ 模块没有消费它，也没有生成 `history_reviews`。旧 `vnext/history_review.py` 的 `selected-history-review/1` 会对适用观测发起限额深查，并要求机制精确可比及证据引用；仅用现有统计收据无法复现该行为。需协调历史请求如何进入调查模块的窄查询/裁决路径，以及 review receipt 如何进入单元与全局归并，不能在 reducer 中仅按名称猜测或自动选历史。

## 构建状态

三个新增生产模块和 smoke 测试源已通过 LLVM clang 22、C++17、`-O3 -Wall -Wextra -Werror` 的独立语法编译。随后通过项目原生构建脚本完成了全量 C++ 编译与链接，退出码为 0；隔离输出为 `C:\Users\29557\AppData\Local\Temp\perfsage-operation-comparison-8fe4e322313c44a7b7119e074864a1c6.dll`。项目标准目标名为 `build/perfsage_vnext.dll`，该现有文件保持原样（2,032,128 字节），未被覆盖。

另用完整生产 C++ 源集合构建并运行了本地原生操作比较归并 smoke，使用合成夹具，退出码为 0，输出 `native operation-comparison-population smoke tests passed`。它验证本地操作／比较／归并路径，不代表控制器生产接线或真实 Trace 等价；本轮没有做全仓或真实 Trace 行为验收。

当前 `native/CMakeLists.txt` 和原生构建脚本没有登记此 smoke 目标；构建清单归主流程维护，需在跨模块接口齐备后接入集中测试运行。

构建脚本已包含三个新增生产模块并通过完整编译链接。接口／行为缺项留给主流程协调，不在本模块擅自修改共享头文件、调查投影、构建清单或 Python 入口。此次构建使用独立临时输出，没有覆盖标准 DLL。
