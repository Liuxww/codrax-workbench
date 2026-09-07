# 局部 Trace 视图初版

## 边界

离线 HTML 内嵌选中时间窗口的线程状态和嵌套函数，不内嵌完整原始 Trace。所有解析必须在内网本机完成，不调用 LLM，不上传 Trace，不自动下载运行时。原始名称会进入 HTML，因此报告仍然属于敏感数据，需要沿用内部访问权限。

默认报告已移除独立悬浮入口和无关联的合成时序。每帧分析结论下展示 key_evidence 中该帧的函数、阻塞线程统计，后接优化建议；这些累计数据不绘制为时间线。完整 Trace 使用目标／基线版本面板的“打开 Trace”，分别读取 target.trace_url 和 baseline.trace_url，缺失时保留禁用按钮并提示。两侧 metrics 提供调度状态时长，缺失不能补零或复制另一版本。

原始输入演示工具 examples/local_trace_fixture.py 保留用于提取器测试；其中旧的独立 resource-wait-demo 不再注入默认报告。当前新增的绑定帧样例见下文，不恢复全局悬浮按钮。

## 帧级结论证据图（当前版本）

一致性要求：difference_results / target.analysis_results 与 key_evidence 必须取同一份最终根因，使用 frame_key + root_cause_id + rank 对应；名称、原始证据文本保持一致。frame_duration 的目标减基线只作为 comparison_summary 展示，不能替换根因证据或冒充归因时长。缺少根因证据时不能用帧时长差补写。tests/test_frame_evidence_display.py 对全部样例逐条检查此约束。

专门看图的预览：运行 `python examples/run_service_generate_e2e_demo.py --trace-evidence-preview`，生成 `outputs/frame_trace_evidence_preview.html`。默认进入帧页并勾选“只看 Trace 证据图”，展示资源线程Runnable等待、同步Binder服务端执行、RenderThread Shader编译三组目标/基线原始事件样例。每帧原始JSON写入 frame_trace_demo 下独立子目录，不覆盖其他帧。正常报告不默认过滤，没有原始时序的帧仍保留统计表。图来自真实提取流程，但输入为合成数据；默认LLM为Mock，不能将此次展示当作真实模型建议质量验证。

默认报告现在为一个独立 sleep_blocking 样例提供绑定帧的图：搜索 ResourceWorker。该样例的根因、27ms/12ms帧耗时、21ms/6ms等待和线程统计与合成原始事件一致；没有把独立示意图贴到别的帧。生成器将原始 JSON 写入 outputs/frame_trace_demo，右上角“打开 Trace”打开对应原始文件，可导入本地 Perfetto 查看；示例不是实测数据。

生产接入时，Engineering 根据当前帧及结论确定查询窗口、主线程和已知阻塞线程，调用 extract_perfetto_trace 后将结果放入 frame.items 中对应 frame_key 的 trace_evidence.target/baseline。trace_evidence 还可包含 title、description。不要求把原始 Trace 或切片塞进 LLM 的 perfsage_context；它们属于报告证据层。不要用同一个查询结果填满所有帧。未提供的帧仍显示统计证据。

图内只绘制显式关系：flow 是事件关联（虚线），thread_state 的进程上下文唤醒关系是调度唤醒（实线）。依据官方表字段：https://perfetto.dev/docs/analysis/sql-tables 。普通 flow 不等同于同步等待，唤醒也不等同于锁持有者；需要结合已校验的分析结论理解。不自动推断锁归属，也不自动扩展无限唤醒链。传入的线程范围必须包含关系两端，否则不画该线。

Chrome JSON 演示支持配对的 s/f flow 与显式 perfsage.sched_wakeup 瞬时事件（由 OSS/exporter 提供 waker_tid、target_tid、必要时 target_pid）。这些调度事件不是普通 Chrome Trace 必然具备的字段。原生 Perfetto 使用 flow 与 thread_state 表直接提取；关联表不可用时返回 relation_extraction 的 unavailable，前端提示，不用时序重叠补箭头。原生二进制解析仍需内网以真实 Trace 验收；外部已覆盖模拟处理器查询、关系过滤和缺表行为。

验收增加：点击某帧的图能查到同一帧的函数和事件；隐藏一个关系端点或删除关联事件后箭头消失；统计证据不生成关系；目标/基线分别核对；完整文件的链接必须指向实际输入。用例差值表简化为每格一个数字，仍是同 trial 同步骤的目标丢帧数减基线，不改变统计规则。

演示适配器会从 perfsage_context.frame_metrics 提取目标调度状态。基线若提供 comparison.baseline_metrics，使用相同的 running_ms/runnable_ms/sleep_ms/d_ms/io_ms 格式；此为可选扩展，内网已有字段优先在适配层转换，不要求重命名内部字段。原始链接从 perfsage_context.trace_url/base_trace_url 传递。

## 内部接入

Engineering 负责原始 Trace 下载、路径解析、目标/基线匹配、时间窗口和线程选择。PerfSage 负责提取和渲染。不得用累计线程耗时重建调度时序或唤醒箭头。

接口位于 src/perfsage/local_trace.py：

```python
from perfsage.local_trace import extract_perfetto_trace
window = extract_perfetto_trace(
    trace_path, binary_path=approved_local_trace_processor,
    thread_ids=[main_tid, render_tid, blocking_tid],
    start_us=start_us, end_us=end_us,
    focus_us=(frame_begin_us, frame_end_us), max_events=3000,
)
report_data['local_trace_windows'] = {
    frame_key: {
        'title': '资源线程阻塞主线程',
        'description': '目标与基线分别展示各自窗口；不推断跨版本精确时序对应。',
        'problem': validated_problem,
        'why': validated_evidence,
        'action': perfsage_recommendation,
        'target': window,
        # baseline: 同接口提取的已匹配基线窗口；缺失时省略
    }
}
```

当前入口可选择窗口和版本。也支持业务模板使用 button 的 data-local-trace-key 属性直达对应窗口。没有数据时不创建入口。此版不自动选异常窗口，也不替代 OSS/Codrax 根因分析。

通过组织批准渠道离线安装 Python perfetto 包并配置本地 trace_processor_shell 二进制路径。禁止省略 binary_path 后自动下载。输入微秒，内部 SQL 纳秒，输出相对毫秒。thread_key 使用 Perfetto utid 区分线程实例。生产传入原始 tid，必须限制查询窗口防止 tid 复用混淆。

也支持 OSS 原始切片序列经 build_trace_window 转换，行字段为 ts_us、dur_us、thread_id、thread_key、thread_name、kind（slice/state）、name、depth；线程状态必须真实提取，不能根据函数耗时推断。Chrome JSON 支持同步 X、B/E；异步、flow、未配对及不合法交叉嵌套事件不恢复为调用关系，记录不支持数量。

## 分阶段验收

1. 跑 tests/test_local_trace.py，通过窗口裁剪、线程过滤、嵌套、事件上限和原始事件提取测试。
2. 内网使用一份真实小 Trace，人工在 Perfetto 对照至少一个函数和一个调度状态的名称、开始时间、时长；不得修改测试断言或伪造真实数据以通过验收。当前外部未验证原生二进制 Trace 解析。
3. 报告断网打开，测试切换版本、缩放、区间选择、点击切片。缺失基线/状态时明确提示，不复制目标数据补齐。未结束事件显示结束未知，不能据此报告完整耗时。
4. 明确验证只包含指定窗口和线程，没有原始路径或 Trace args；日志只记录状态、数量和耗时。达到事件上限必须显示不完整提示；不得把缺轨道解释成没有对应活动。

此版尚不支持 GPU/fence flow、唤醒连线、跨 Trace 拼接、解析缓存与自动根因定位；后续基于真实 Trace 验收扩展。状态表或解析失败应由 Engineering 记录失败状态，不允许以合成数据兜底。
