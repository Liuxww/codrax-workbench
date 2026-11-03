# codrax 帧匹配集成契约

## AOSP 帧窗口（同步 cleanup 66e2d144）

匹配时长和返回窗口共用原生 FrameDirectory.aosp_windows，优先级为：有效
jank_frames × 配置周期 > 同线程/进程/帧ID的唯一 onVsync.start > 前一完整
同线程/进程 doFrame.end；终点始终为当前 doFrame.end。不再使用单 doFrame
切片耗时兜底。外部 target_frames 仍是授权目标列表，既有计数判定与匹配事件、
操作、一对一和顺序规则保持不变。

baseline_dict.start_ns / end_ns 现在表示该窗口；另含 do_frame_start_ns /
do_frame_end_ns，保存原始目录帧边界。没有可靠窗口时保留已匹配身份，start_ns
为 None、window_status 为 unavailable，不能将原始 doFrame 耗时当作帧长。
诊断 target_features / baseline_features 的 frame_duration_ns 与
matching_duration_ns 使用统一窗口（未知为 None），actual_duration_ns 单独保留
原始 doFrame 耗时，duration_source 为 jank_frames/on_vsync/previous_do_frame_end/
unavailable；Harmony 仍使用自身切片范围。

复用现有轻量 marker 采集，操作窗口外只保留必要帧/回调边界及其祖先，不增加
调度采集或 Trace 扫描遍数；避免长帧前延迟或前驱被裁掉。仅投影共用内核决定，
SDK 不维护另一套窗口优先级。原生 ABI 和公开调用参数不变，输出时间可空性按上述
新约定处理。复用既有策略门禁，target_feature_policy 更新为
trace_counter_onvsync_previous_end/3，target_time_policy 更新为
source_tid_frame_id_nearest_start_canonical_frame_window/2；新Python明确拒绝旧库，
不会静默使用旧帧长。更新后必须重建原生库并交付整个工具目录，旧二进制不会自动获得新规则。
回退使用旧的成套源码/库及对应返回字段约定，不提交真实 Trace 或本机二进制。

正式入口接收全部目标帧的内存列表；Excel 为调试适配器。五个公开字段为
trace_path / frame_id / thread_id / start_ns / end_ns，后四项为非负 int64
Python 整数，区间采用 [start,end)。重复绝对路径+帧ID拒绝。
目录身份、操作归属、目标定位、匹配优先级、一对一/顺序约束、原生 ABI 均保持原约定。
基线候选来自 baseline_root，不增加基线帧列表或跨执行替代。

```mermaid
classDiagram
    class ExcelCLI {
        read_janks()
        main()
    }
    class MemoryAPI {
        match_versions(target_frames, baseline_root, target_root, workers)
    }
    class FrameValidation {
        validate_target_frames()
    }
    class SharedPreparation {
        discover()
        collect()
    }
    class ThreadPoolExecutor {
        submit(case_execution_group)
    }
    class NativeMatching {
        execute(request, library, cancelled)
        plan_frame_matches()
    }
    ExcelCLI --> MemoryAPI : target_frames
    MemoryAPI --> FrameValidation
    MemoryAPI --> SharedPreparation : once before grouping
    MemoryAPI --> ThreadPoolExecutor : bounded active groups
    ThreadPoolExecutor --> NativeMatching : whole case and execution
```

每组独立请求和临时子目录，原生每组 workers=1，不新增进程或内核规则。
标准线程池的待执行集合最多 workers 项；调用线程合并结果，保持输入顺序。
失败/取消时先通知活动组、取消未开始任务并 join，然后清理私有临时目录。
原生结果仍逐调用释放；没有共享输出文件、结果目录或常驻服务。

返回 {(absolute_target_trace, str(frame_id)): baseline_dict | None}。
baseline_dict 含 trace_path/frame_id/start_ns/end_ns；未匹配不视为执行失败。
成功时诊断回调一次、在调用线程执行；失败抛出原因链，不交付部分结果。
Excel 精度限制仅属于 workbook 适配器，正式整数不受 15 位限制。

验证覆盖内存/Excel 等价、完整组并发边界、实际原生串并行结果对照、失败取消清理。
合成 SYS 验证不替代真实操作解析、真实 Trace 准确率、Linux 或 4000 Trace 容量验收。

## 本机同步验证记录

Windows amd64 的 G盘LLVM完整原生构建通过（81个生产单元）；实际SDK 26项回归
通过，覆盖批量/有界并发、失败取消清理、Excel等价、SYS导出、三级帧长、操作窗口外
边界及外层回调裁剪、首帧未知。源码完整性清单包含572个文件，校验通过。
候选和验证日志位于 G:/codrax_test/outputs/standalone-frame-priority-20261103。
输入均为合成SYS，不代表Linux、真实匹配准确率或4000份容量验收；未提交本机二进制。
