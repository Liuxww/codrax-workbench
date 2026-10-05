# 确定性 Trace 调查流程

## 第一条根因是固定统计入口

`analysis.rules.analyze_observation` 的既有调度、阻塞和函数根因仍是第一条。
新增网络和其他机制只追加解释，不替换名称、状态、影响计算或排序。
报告仍按原有逻辑选择既有根因和验证结果；标记为 `supplementary` 的假设不参与
第一条的选择。启动的阶段、主要耗时标题、时间预算和人群统计也不由补充解释改写。
网络规则此前可能提升为第一条，本次已纠正。

普通帧通过 `analysis.pipeline.frame_mechanism_results` 追加解释；连续窗口通过
同一 `investigate` 分析窗口及既有前序范围；启动通过 `startup_explanations` 查询
主线程、已证明的依赖线程和已关联渲染线程。短帧集合不进入单帧根因推断。
既有图片区间结论及其统计口径保持兼容，新增解释不覆盖它。

## 公共调查场景

| 方向 | 取证与确定性判定 |
| --- | --- |
| 现有绘制与运行时机制 | 同步工作标记、调度覆盖和触发关系；复用 GC、Shader、纹理上传、布局、列表、IPC、FFRT 等既有规则到连续区间和启动 |
| 数据库与持久化 | 明确 SQL 执行、连接等待、事务提交、fsync/fdatasync 调用及其实际调度状态 |
| 业务数据处理 | JSON、序列化、压缩、加解密、排序、对象分配调用的实际 Running 区间 |
| 内存与运行时 | 明确暂停、缺页、直接回收调用；GC 事件必须证明暂停了当前关键线程，后台并发 GC 不等于停顿 |
| 异步任务 | 唯一任务标识、提交、就绪、执行、完成以及调用方依赖；分别分析未就绪等待、排队、执行线程状态和具体工作 |
| IPC 服务端 | 唯一请求及回包关联、投递、服务端排队与执行、回包；调用方请求配对仅证明投递，不代表完整服务端处理或 owner |
| GPU 与送显 | 当前帧、提交及 Fence 的明确标识关联；分解应用绘制、渲染、合成、GPU 执行、显示端区间 |
| 输入链 | 输入事件与当前帧的明确标识关联；分解排队、分发和处理区间 |
| 温控、功耗和配额 | 明确限制事件及作用范围；频率限制取关键线程实际所在 CPU 的 Running 交集，配额限制取所属线程 Runnable 交集 |

工作标记从普通 Trace 的已采集同步 B/E 和调度事实读取，不需要额外配置。
跨线程分析只查询已建立关键路径关系的线程，不取桶内 Running 最高线程作为 owner。
任务执行方的 Runnable 判定共用 `analysis.priority`：Runnable 为主且优先级低于
等待方时补充优先级反转解释，其余为 CPU 调度延迟，不要求同 CPU 抢占证明。

父子同类函数的调度区间取并集。函数工作时间可以包含子调用；不同层次的解释
不能直接求和为总收益。资源限制的时长是活跃限制与线程状态的覆盖时长，不能
直接视为可优化时间。结论名称固定，次数、ID、时间、线程信息放在证据详情。

## 按需取证与预算

`query_snapshot` 为识别出的同步函数投影精确调度区间，并把明确关联的场景
记录投影到当前窗口。只有任务和 IPC 等需要分析执行方时才发起额外查询。
执行方查询关闭再次展开场景，避免环形依赖导致无限查询。

默认每个查询最多额外取证八次，按实际窗口片段计数；场景记录最多处理两百五十六条。
启动入口共用总查询预算，默认八次。已证明的唤醒依赖最多补充追查三层。
调度行按时间建立可复用索引，避免每帧提取函数事实时重新扫描整条线程时间线。
预算耗尽、任务未记录就绪时间、回包身份不明、帧标识不匹配、调度覆盖不足等
都有具体原因码。FFRT、IPC、Fence 或输入标记只有触发证据时，会记录对应
`query_plan` 和所缺证据，不凭名称生成服务端、GPU 或队列根因。

## 跨线程事实接口

`scenario_records` 是共享 Trace fact 的可选扩展，与 `network_requests` 一样，
由事件适配器或已有采集工具写入 fact，不是新的配置文件。所有时间使用已对齐
Trace 时间轴的纳秒，线程 ID 为整数；记录 ID 在同一 Trace 中唯一。

普通同步函数和已解析的 Binder 端点不需要此扩展。原生解析器尚未自动适配所有
厂商 GPU、FFRT、输入流和温控格式；对应阶段没有采集或没有适配时，应记录
缺失证据，不能声称任意原始 Trace 都已具备完整链路。

每条记录必须有 `family`、`id`、真实事件引用 `evidence_refs` 和明确关系：

```json
{
  "scenario_records": [{
    "family": "task",
    "id": "task-a",
    "evidence_refs": ["trace:100", "trace:200"],
    "worker_tid": 456,
    "submitted_ns": 1000000000,
    "ready_ns": 1003000000,
    "start_ns": 1008000000,
    "end_ns": 1020000000,
    "relationship": {
      "kind": "await_result",
      "waiting_thread_id": 123,
      "identity": "task-a",
      "intervals": [{"start_ns": 1000000000, "end_ns": 1020000000}]
    }
  }]
}
```

不能把提交时间当作就绪时间，任务可能先等待依赖。不能用邻近的线程执行片段
填充 `worker_tid`。适配器应以任务 ID、请求 ID、Frame/Fence ID、输入事件 ID
或明确暂停/资源作用范围建立关系，保证 `relationship.identity == id`。

| family | 关系 kind | 额外字段 |
| --- | --- | --- |
| task | await_result | submitted_ns、ready_ns、start_ns、end_ns、worker_tid |
| ipc | await_result | sent_ns、received_ns、start_ns、end_ns、reply_received_ns、reply_to=id、worker_tid |
| presentation | frame_submission | frame_id、fence_id、association=submission_fence_identity、stages |
| input | input_frame | frame_id、event_id、association=event_frame_identity、stages |
| runtime | gc_pause | kind=stop_the_world、affected_tids、start_ns、end_ns |
| resource_limit | resource_limit | kind、evidence_kind、start_ns、end_ns，以及对应 CPU/线程作用范围 |

`stages` 每项为 `kind/start_ns/end_ns`。送显允许 app_draw、render、composition、gpu、display；
输入允许 input_queue、input_dispatch、input_handler。有当前帧号时必须匹配 frame_id。
这些已关联阶段使用独立语义泳道，不将异步 S/F/C 当作主线程调用栈。

限制类型与 evidence_kind 必须对应：thermal/thermal_frequency_limit、
power_cap/power_frequency_limit、cpu_quota/cgroup_cpu_throttled。
前两者还必须有 cpus、frequency_cap、reference_frequency，频率使用相同单位，
且限制上限低于参考频率。普通 cpu_frequency 事件不能替代明确限制事件。
配额记录的关系引用还应包含线程所属 cgroup 的证据。

## 输出与维护

帧与窗口的补充结果放在 `analysis_results` 后续条目，证据缺口放在
`explanation_audit`；启动放在 `supplementary_explanations`，保留独立 audit。
报告展示全部后续解释，不再只截取三条；总览的旧统计入口保留。
图示统一通过 `mark_explanations` 标记，S/F/C 不插入主线程函数泳道。

新增方向在 `analysis/explanations.py` 实现触发、证据要求、判定和缺失原因。
入口只负责范围与事实投影。第一条根因保持测试、共享入口测试和反例测试一起维护。
`test_deterministic_explanations.py` 覆盖任务、IPC、GPU、输入、运行时、资源限制、
同步工作、查询预算、无关线程拒绝和统计入口保护。

## 公开依据

- [Perfetto 调度事件](https://perfetto.dev/docs/data-sources/cpu-scheduling)
- [Perfetto GPU 数据源](https://perfetto.dev/docs/data-sources/gpu)
- [SQLite 事务与提交](https://www.sqlite.org/lang_transaction.html)
- [Linux 电源子系统追踪事件](https://www.kernel.org/doc/html/latest/trace/events-power.html)
- [OpenHarmony ArkCompiler 运行时](https://github.com/openharmony/arkcompiler_ets_runtime)

资料定义事件、执行阶段和运行时行为；关键路径的证据门槛及统计保护是 PerfSage
自己的确定性规则。合成测试不能替代远端真实 Trace 验证。
