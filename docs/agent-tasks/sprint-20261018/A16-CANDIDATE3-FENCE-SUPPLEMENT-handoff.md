# A16 候选3 Fence 合法输入补充分支验收

任务 G02-CANDIDATE3-FENCE-SUPPLEMENT。仅测试/实际验收，无业务模块开发。独占两份新raw与新input-manifest，原平台freeze/expected/8项6pass2fail、triage R1/R2和安装态seal均未改。
绑定manifest6612914c…/DLL1070a275…/sidecarb273c7d9…，复用已验clean新venv，-I实际模块。每新case仅一次native，总2次；before_all与每case前后共5次物理guard，核正式55文件与build143源并核DLL、manifest、sidecar及实际导入模块/源码SHA。
新连续输入5039efad…、跳号输入f52bb4a3…：从已固定原16行raw仅第3/10行CommitLayers加vsyncId:6301/6302，保持全部B/E、TID、顺序、时刻、wait20→21或20→22。这是既有合同1330/ABI2准入语法的工程夹具，不冒充实际设备发射。
连续实际C++结果：quality.status=0，application_match_proof.status=resolved，源marker行/时刻/同TID500/两个vsync及wait20/21锚点均逐项核；gap=1.05至1.15、100ms；应用帧6301、fence_reverse/fence_association、time_fallback_used=false。
跳号实际C++结果：quality.status=5，proof association_unresolved、reason=presentation_gap_breaks_serial_fence_continuity；6302、fixed_lookback/time_window、time_fallback_used=true，present gap保持缺失。
两例实际走生产_request→native_unit.execute→正式_save_outcome/_load_outcome→mode_result→write_result/read_result→render_fence_window_report，并保存真实HTML。HTML REPORT_DATA各1帧/概览1区间、details非空；scope root均unknown/insufficient，解释率null，不把无调度事实转成正常或已解释。
首次自写新测试把成功resolved误断言在frame_decision.association_status，因此raw结果为1pass1fail，此失败/结果/新expected全部原样保存。实际源码unit_scopes.cpp:1285–1290仅fallback写该字段unresolved，成功resolved位于quality.application_match_proof.status（1031附近）；现有合同未要求成功decision字段。
postcheck_saved.py依据实际生产字段合同只读上述两次已保存outcome及HTML，核完整锚点/范围/首根因/计数/未知，补验通过；没有改断言覆盖首失败、没有重跑原生，没有为绿增加产品字段。规范裁决both_new_raw_branches_verified_with_test_contract_erratum。
单例native+保存+报告约0.709s/0.527s，仅小夹具本地成本，不外推4000份/真实业务收益；无需新构建或重复此前成本矩阵。
限制：新的2个分支通过不把旧原suite2fail改成pass，不证明多CompThread/TID退出重生保护；只有单物理线程且无scheduler。wait返回是观测完成上界，不是硬件精确信号。真实业务/全Fence覆盖仍由总体与用户验证。
精确输入/输出/guard/SHA见input-manifest、source-guards、results、postcheck-receipt和delivery。0源码/工具覆盖/冻结基线/预算/取消语义/默认库/服务/外部仓库变更，未打开报告。已密封停写。
