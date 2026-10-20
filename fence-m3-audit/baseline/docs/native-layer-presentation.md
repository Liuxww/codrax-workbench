# 图层关联与 FrameTimeline 呈现验证

2026-10-17。生产接线仍使用原生单次分析入口，不将 FrameTimeline 分类复制成一套根因规则。
本轮实现范围与无法从现有点位补出的关系分别列明。

## 源码核对

OH 固定 graphic_graphic_2d 提交 0fa4396a14a9717472a45ca45f184338760f720a：

- `rs_transaction_data.cpp:209–225` 的 Process 访问 payload 内 nodeId／command，但没有逐命令发出节点身份。
  `:134–136` 的可选序列化 Trace 只拼 PrintType；`command/rs_command.h::PrintType` 返回类型／子类型，
  并未输出 nodeId。不能从 cmdCount、类型、PID、事务号或邻近绘制补造事务包含的 node 集合。
- `rs_base_render_util.cpp:1016–1020` 的成功 Acquire 包含 node、parent、seq、消费时间。
  `rs_surface_render_node_drawable.cpp:695–705` 的正式 OnDraw 包含节点 ID 与名称／区域。
  本轮可连的是队列提交→成功 Acquire 的具体节点，以及同一 RS 周期中该节点的绘制工作；
  Acquire 后仍可能 hold，节点工作不单独证明新 Buffer 已在屏上可见。

AOSP 固定 native 提交 2827a4a16b0340ecd07c2d5a6c89991799b362bb 的
`FrameTimeline.cpp`：SurfaceFrame Actual 结束使用应用 endTime；DisplayFrame Actual 结束使用
presentTime 并按已知 mono→boot 映射发包；Expected Display 结束是工作截止端点，
不能与物理呈现时间作简单差值就算延迟。保留上游 present_type／prediction_type，
不拿 cookie 充当内容／显示 token。

另核对 [Perfetto 表定义](https://android.googlesource.com/platform/external/perfetto/+/56ac7602392d59a8c858c4047b43d92c23493c4e/src/trace_processor/tables/slice_tables.py)、
[FrameTimeline 事件解析](https://chromium.googlesource.com/external/github.com/google/perfetto/+/cf28c5798d17a6feb65eb9e7315e8db0dc2066c1/src/trace_processor/importers/proto/frame_timeline_event_parser.cc)
和 [官方说明](https://perfetto.dev/docs/data-sources/frametimeline)。这些表表达应用到显示帧的多对一关系；
不同图层可共享应用 token，需要分别保留图层。它们不等于所有版本的 SurfaceView／操作目标可见性支持。
新旧 [track type 语义有变化](https://perfetto.dev/docs/analysis/perfetto-sql-backcompat)，不能仅凭旧 type 名字判断线程执行。

## C++ 实现与调用链

1. SQLite 入口识别 Perfetto 导出的 `slice/thread_track/thread/process/thread_state/trace_bounds`，
   用只在本连接存在的 TEMP VIEW 映射已有原生事实导入接口，源库只读，不另存临时数据库。
   直接输入 `.db/.sqlite`，沿已有数据库入口，不要求 Python 构建事实。
2. 导入 expected／actual FrameTimeline 为紧凑 `frame_timeline` 行，保存原始表行 ID、upid、PID、
   surface／display token、图层、完成／预测／呈现类型；缺端点保持未完成，不当正常。
   thread track 的命名自定义通路保守保留为异步；非线程 track 不伪装同步调用栈。
3. `FramePresentationIndex` 借用 Store、按身份建索引，ScopePlanner 对已有确定帧链接验证。
   用同源时钟和进程／token／图层匹配实际显示帧；冲突、复用、缺层名、未完成、Dropped／Unknown
   不晋升已呈现。显示侧时间必须不早于应用 ready，且落在采集范围内。
4. 新增可选 `presentation_validation`，普通报告与选中长帧窗口仅投影，展示“图层呈现证据”。
   原机制规则、首条根因、雷达计数、丢帧统计不变，FrameTimeline 上游 jank_type 只作证据。
5. ContentPathIndex 的直接 Buffer 反查附 `consumer_node` 与同周期 `render_work` 引用，完整 unsigned
   node ID 保留为字符串，不截断；周期不一致不按最近时间连。

可选 FrameTimeline 表损坏时保留明确导入诊断，既有 CPU／栈分析继续；不使用部分正向关联。
预算超限与取消继续抛出，不被这个可选能力兜底吞掉。Store 持久化沿原格式流式写紧凑行，
不增加大型 Python JSON 中间事实。新头／源已进入规范构建与源码发行清单。

## 结果的准确含义

`presentation_validation.frames[].layers[]` 给出源 SurfaceFrame、DisplayFrame、图层、
`app_ready_ns`、`present_ns` 和来源，`presentation_status` 为 presented／dropped／unresolved。
`presentation_claim=true` 仅指确切 FrameTimeline 关联记录的显示侧呈现端点，
**不表示当前用户操作所需内容已可见，也不表示该帧没有卡顿**。
`timeliness` 只在上游预测有效时投影 on_time_or_early／late，否则 unresolved_prediction；
保留 expected_application_frame 的原始工作范围，不当物理呈现 deadline。
顶层 visual_jank_disposition 仍 unresolved、normal_classification=false，第一条根因不被覆盖。

## OH 普通事务到图层：不能伪造的缺口与可落地点位

当前 `transaction_associations` 明确 node_binding_status=unresolved，
required_evidence=transaction_to_node_identity。直接 Surface 路径已经能到 node，不意味着
普通 UI 命令事务也能从同一 Trace 得到其全部节点。

若可调整设备 RS 源码，建议在实际事务 Process 的命令执行点按选定 Trace 类别增加结构化记录：
`sender_pid + transaction_index(uint64) + command_index + command_type/subtype + node_id(uint64) + phase`。
区分同步队列移交与实际执行；非节点命令显式 node_id=0；不能拿 PID 位域或节点名称代替映射。
索引须用 PRIu64，不能沿用 `%d`；截断或限量必须同时发出完整性标志。
不开启该类别时保持当前开销；开启后需量化每帧命令量、输出体积和采集扰动。
这是一份源码点位接入要求，**没有在 PerfSage 中创建一个假想名称的默认解析规则，
也没有修改公共源码镜像、私人设备或声称取得商业桥源码**。

## 未完成与验收范围

- 原始 `.pftrace/.perfetto-trace` protobuf 及其压缩包未接入完整原生事实解析；本轮支持标准表 SQLite 导出，
  不自动调用外部工具再回 Python 组装事实，不宣称原始格式已支持。
- 标准 SQLite 导出不含主表所需字段、只有 FrameTimeline 没有线程／slice 事实时，明确不支持该输入形状；
  不从呈现表制造应用主线程或 CPU 栈。命名线程 track、多机器、复用身份的完整生命周期仍需专项适配。
- 没有完整操作目标、遮挡／可见性和需求事实，仍不生成“非视觉卡顿”或全生产者断供的正向结论。
- OH 命令事务→具体 node 的强关联仍需上述缺失点位／设备扩展证据；没有以时间关系替代。

所有修改完成后集中构建和验证；包括标准表输入、只读、紧凑持久化恢复、正向呈现、
丢弃／缺失／重复／无效预测／损坏可选表、PID 复用、多图层、报告投影、取消与旧格式回归。
实际结果统一补录，不提交真实 Trace，不替换运行中的服务库，不自动打开报告。

## 集中验证结果

2026-10-17，所有实现修改完成后统一构建与验证：

- Clang C++17／O3／Werror 原生库构建成功，10 组原生 smoke 全部通过；其中新增消费节点
  UINT64_MAX、同节点不同 RS 周期拒绝关联、显示端点与应用完成分离、取消测试。
- 254 项 Python 契约／行为／报告／打包测试通过，97.64 s，退出 0；调用本轮 DLL，
  包括 15 项新增标准 Perfetto SQLite 测试、既有原生窗口与普通帧输出对照。
  未更新冻结基线，未通过 Python 事实重建或回退完成测试。
- DLL 收据中的 109 个原生源／头文件摘要与当前文件一致，产物摘要匹配；
  UML JSON、报告 JavaScript 语法及本轮文件 diff 空白检查通过。未单独运行 CMake 构建。
- 对只读 donghu.ftrace，两种入口各做修改前后 3 次独立事实缓存运行：
  UI 路径 producer=17597、queue=8005819041440、seq=526713654，新增 node=45719926866518；
  独立 SurfaceView 路径 producer=19050、queue=8005819041453、seq=526713679，新增 node=45719926866545。
  生产身份、根因 ID／顺序／状态／函数／影响时长等决策字段均相同；仍无 per-buffer 呈现声明。
- 两个真实样本中位端到端耗时分别为 UI 1.573→1.516 s、SurfaceView 1.052→1.171 s。
  小样本、文件缓存与运行波动明显，不据此宣称吞吐提升或批量性能无回归；未做大批量性能验收。

本地收据与日志位于 `outputs/layer-presentation-20261017/`：`build-final.log`、`pytest.log`、
`provenance.json`、`real-comparison.json`。初次构建按源码代次检查拒绝了构建中改动的候选，
随后从稳定源码完整构建并通过验证；没有发布该候选库。

真实 donghu 不含 AOSP FrameTimeline；其显示链路验证使用标准表契约样本，尚无真实设备
FrameTimeline 数据复核。因此不能将这些结果表述为原始 Perfetto 输入、普通 OH 事务全部节点、
目标图层可见性或真实 AOSP 设备呈现链路已全面验收。原生库仅保存为本地验证产物，未部署服务。
