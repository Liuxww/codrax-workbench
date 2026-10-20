# A01-BATCH-PREP-REV3：独审 R1 最小返工

## 输入与修改边界

原 REV2 delivery：aa451841ab95f6669db23b1cec6b4f2955b4f6d6d938f5a2ccebe0e16cb74eaf。独审 delivery：8bc789d2fbdaee5ba9d592e19928ae763e037fd5966ba4674a34221f7b947218，裁决只有 R1 fixture revise。仅在私有 rev3 交付一个测试 override；不写生产、不改 C++、不重封原 121 项、台账/主 handoff/RS2/公共契约不动。root 新增的 H02 契约说明作为独立后续文档 merge 保留，不纳入此 override。

## 交付

目标 tests/test_native_startup_host_replay_a01.py，仅 test_more_than_8192_unique_legal_embedded_units_are_not_a_main_unit_limit 的 payload 构造修订为正式 native-analysis-unit-population-receipt/1、analysis_status=partial、complete=false。前像 4c8de433b51468c93afda13e50f4221ef70b3c45366f08e5576638188797143d；后像 d6f8d2c6791a8df39b0c2278610e83c09e5453abe5b6402e48ff6ed4498d8f3c。其余函数及原三条边界/未知断言、native 调用和 frozen_input 原样。首份 R13 记录、8193 个不同 unit、空 source 的合法 embedded fixture 入口均保留。未新增伪事实或工作摘要，不移除正式校验。

## 接口与实际调用

最终统一候选测试仍经 native_unit.reduce → perfsage_reduce_analysis_units → operation_analysis::reduce_receipts → reduce_work_evidence。无 C ABI、合同版本、producer/reducer 逻辑变化。正式 producer 字段来源、schema/身份/manifest 的每一层判断和为何能继续到附件边界见同目录 admission-proof.md。该 fixture 是既有 embedded reducer 入口，不声称覆盖正式 file reference 准入；其它 file/embedded 重放测试保持原包。

## 实际检查

执行：runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a01/batch-integration-prep/rev3/prepare_rev3.py，退出 0。重新核对 REV2 121 个物品摘要全部一致；测试 AST 解析成功；仅物化构造循环检查 8193 份合法外层身份/同 frozen fingerprint/合法 payload/首份唯一 R13 记录。其余顶层 AST 和原断言、native 调用 AST 相同。10 个正式源码控制流锚点匹配。纯 IO/AST 检查不是 native 测试，不生成分析结论。

## 未完成与停写

原 5 C ABI、14 typed、新 8 C ABI、实际 TU host grant 与局部成本仍 prepared_not_run；不使用旧 DLL，不构建、不部署/重启。由 a00_intake_verify/原独审对本最小 override 定点复核，全部 writer 停写后再统一原生构建验收。delivery 与 writer-status 将绑定本 handoff 和 delivery 的 path→SHA256；封版后停止，不接后续任务。
