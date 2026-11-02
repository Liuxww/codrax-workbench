# codrax 帧匹配集成契约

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
