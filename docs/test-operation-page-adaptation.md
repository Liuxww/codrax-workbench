# 用例与操作分析页适配

同步 report.js、report.css、test_case.html、operation.html 及 operation_pattern_mining.py。仍由原始 operation_context 生成统计结果，不直接构造图表结果。

用例分组必须同时使用应用名和用例名。同一用例按操作顺序展示丢帧差值，重复执行热力图按 trial 与操作组织，缺失不得当作0。应用与用例选择后只显示当前范围的证据与系统详情。

操作页按应用、用例、操作和执行选择。目标与基线各从自身 atom_scene_operate_begin_time 起算，分轨展示；不能以第一帧为原点抹掉操作开始到首帧的等待，不能声称逐帧对齐。timeline.points 新增 frame_key、is_display；缺失送显字段保持 null。timeline_events 只来自该操作实际事件，保留线程名、状态、相对开始和结束时间；每侧最多200条，timeline_event_count 保留总数。累计线程、IO等统计不得转换成虚构的时序轨道。

操作级建议按精确 frame_key 关联，关联不到须明确提示，不能按同名操作猜测。用例级建议按应用与用例范围关联。帧耗时分布与系统数据放在折叠详情中。

验收运行 tests/test_operation_timeline_origin.py、tests/test_operation_pattern_mining.py、tests/test_reporting.py。再用真实内部数据确认两个应用同名用例不混合，切换执行后数据刷新，首帧前等待保留，缺失事件及送显事实不被补造。
