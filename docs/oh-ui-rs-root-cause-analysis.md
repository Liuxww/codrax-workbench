# OH UI 与 RS 帧根因分析

2026-10-24 状态：最新共享工作树已完成原生构建与运行验收，27 组原生 smoke、
44 项专项及 218 项扩大回归通过；同一真实 SYS 和固定 Trace 的完整 UI 统计及首因对象不变。
具体修复、证据及剩余边界见[本轮验收记录](oh-frame-native-validation-20261024.md)。

本轮将普通 OH 帧的阶段证据补入现有确定性分析链。UI 帧目录、检测、统计及原始
第一根因不变；RS 继续独立检测并复用相同调度、CPU、等待、IPC／FFRT 与补充规则。
不新增解析器、任务调度器、LLM 决策或另一套根因引擎。

## 依据与实际语义

官方[常用 Trace 使用指导](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/performance/common-trace-using-instructions.md)
用于识别点位家族；具体边界以固定提交的发射器和控制流为准：

| 来源 | 固定提交／文件 | 本次采用的事实 |
| --- | --- | --- |
| ArkUI | `36e564869291f147d2675c1098dae483eca47ba5`，[PipelineContext](https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/pipeline_ng/pipeline_context.cpp) | 状态更新、动画、输入、事务提交与容器实例分别保留 |
| ArkUI | 同提交，[UITaskScheduler](https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/pipeline_ng/ui_task_scheduler.cpp)、[CustomNode](https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/pattern/custom/custom_node.cpp)、[FrameNode](https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/components_ng/base/frame_node.cpp) | 布局、渲染更新、组件构建是不同工作；每页面渲染队列大小不能替代实际执行节点数 |
| graphic_2d | `0fa4396a14a9717472a45ca45f184338760f720a`，[RSMainThread](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp) | 批次选择与带 PID/index 的事务处理子区间不同；同步事务处理不等于立即执行所有命令 |
| graphic_2d | 同提交，[RSDrawFrame](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/render_thread/rs_draw_frame.cpp) | `RenderFrame` 内先 `Sync`，再解除主线程等待，随后执行 `Render vsyncId`；解除等待不是 GPU／呈现完成 |
| graphic_2d | 同提交，[RSUniRenderVisitor](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_uni_render_visitor.cpp)、[Surface Drawable](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/drawable/rs_surface_render_node_drawable.cpp) | Prepare、实际 OnDraw、缓存工作与跳过检查分开；OnDraw 的 CPU 时间不是 GPU 时间 |

本机已取得的八份源码正文逐份按原收据 SHA256 复核；原始仓库、提交、blob、路径、
正文哈希见本轮 G 盘 `source-review-receipt.json`。在线官方文档已复读；在线固定提交
页面本轮访问失败，源码依据为经过哈希复核的既有固定提交正文。不是 vendor 源码映射，
不将公开 OH 6.0 参考等同设备商业系统；历史详细审查见
[ArkUI 与 RS 源码机制](architecture-v1/arkui-rs-source-study.md)。

## 实现与计量

新增原生 `OhFrameDiagnosis` 只依赖既有受控查询已计算的函数、调用父子关系与调度区间。
`NativeFrameWorkFacts` 追加紧凑的 `[start_ns,end_ns,state]` 三列数组，不重查全 Trace。
阶段判别剥除既有 HiTrace 信封，保留原始点位引用；不按最近时间、线程名字猜阶段关联。

排他计量直接复用 `function_load.cpp` 的 **perfsage_exclusive_load**，逐调度轴调用；
OH 层仅选择最内层已证实阶段、装配已有 CSR 子区间输入、归并结果。
未知时间单列，每个线程保证所有阶段的 Running／Runnable／Sleep／D／IO／Unknown
分别与该范围总量守恒。应用已归属＋共享＋未归属也逐状态守恒。
不叠加嵌套父子墙钟，不跨线程求和冒充关键路径，不增加独立区间计量引擎。

UI 覆盖状态更新、组件 Build／复用／懒构建、Measure／Layout、渲染更新、动画、
触摸事件与事务提交。节点工作保留任务根、实际访问、容器实例与次数；缺容器身份时
不合并同号节点。重复访问只是观测，不直接生成“无效重建／反复布局”的确定结论。

RS 覆盖指令批次、事务处理、动画、遮挡、Prepare、参数同步、绘制调用、缓存工作、
线程交接、输出调用、直接合成及跳过检查。只将完整 Render 的唯一真实 `RenderFrame`
父调用扩为渲染阶段范围；因此短 Render 前的长 Sync 也能检测。缺父子边、父内多个
Render 或身份歧义时保持原窄范围，不把附近 Sync 拼入该帧。

事务处理贡献要求真实 `[pid:N, index:N]` 子调用、有父批次选择记录并精确匹配，
且发送方是已有真实应用集合成员。该公开发射器使用有符号 `%d`，负数、超 int32、
截断或不匹配身份保留未归属，不尝试恢复 uint64。选中应用的数量不能用于分摊
批次 CPU。已归属也只证明该事务处理区间，不证明全部命令执行、节点可见或延迟责任。

## 输出与报告

每条 OH finding 追加 `oh_frame_diagnosis`，schema 为 `oh-frame-diagnosis/1`：

- `stages`：排他调度时间、点位调用次数、原始引用与固定提交依据；
- `node_observations`、`queue_observations`：不同计数口径；工作明细最多 64 条、
  每阶段引用最多 8 条，省略数保留，计量继续使用完整的受控事实；
- `application_contributions`、`shared_states_ns`、`unattributed_states_ns`：分开输出，
  不宣称 GPU、物理呈现或延迟所有者；
- `missing_evidence`：版本适用性、未分类工作、任务／内容映射与呈现证据缺口。

同一共用入口只在原补充解释之后追加原先没有的阶段解释，首因不替换；已存在的机制
ID 不重复插入。只有完整调度覆盖、无身份／调用歧义且实测达到原影响阈值时，追加
CPU 阶段或实际阻塞交集解释。采集丢失和调度缺失保留 partial，不以墙钟补 CPU。
等待者的阶段说明仍由已有等待链调查提供具体阻塞线程根因，不凭阶段名制造阻塞者。

UI 报告在原帧内展开阶段与节点记录；RS 独立表保留首因，并展开补充解释、阶段计量
和有证据的事务处理贡献。Python／JavaScript 仅投影保存结果和显示单位，不判定根因。
旧结果未保存原始调度列时明确 `facts_not_recorded`，不静默重查或默认回退到 Python。

## 仍需实际 Trace 才能闭合的证据

已有代码能分析观测到的阶段；以下不能仅凭公开源码补造：跨线程任务代次及缓存消费边、
全部节点到内容生产者的映射、设备 GPU job／时间戳、目标内容可见性、同显示提交和
真实呈现截止点。这些字段保持未决；仍使用原刷新周期检测口径，不宣称完整物理丢帧归因。
文本、图片、Shader、IPC／FFRT、IO 与调度等具体根因继续走现有共用规则，未复制规则库。

## 部署与回退

新增 C++ 模块必须与当前源码重建 DLL，Python／模板与该库一起验证；不改变 C ABI、
解析缓存版本，不自动部署或打开报告。切换前保存原匹配库与源码／收据，回退同时恢复
该组合。构建、测试、真实 Trace 和所有私有产物均放 G 盘，不提交真实 Trace。
# 事务、UiFirst 与跨帧补充证据（2026-10-24）

本轮代码已接入实际 C++ 调用链并完成原生构建与运行回归。原 UI 帧数、指标、首因决策与顺序均不参与本次补充事实的计算；RS 保持独立帧及独立应用关联。

`unit_oh_frame_dependencies.cpp` 在原始事实租约内按源扫描，保存 `native_oh_dependency_facts`，由现有 `OhFrameDiagnosis` 投影为 `dependency_chains`。普通帧原始首因调查完成后、保存回执前取证；RS 在独立调查完成后走同一入口。归约读取已保存事实，不重查 Trace。UI 和 RS 的取证各自按源执行，不逐帧扫描整份 Trace。

| 能力 | 已实现 | 仍不能确认的证据 |
| --- | --- | --- |
| 事务链 | 完整 sender PID / uint64 index；唯一 marshalling 与有序 selection；同一 RS 进程；保留 cache 与 skip；单条事务明确应用或未知 | marshalling 不是 IPC 完成；缺 receive/unmarshal 关联以及同步事务实际执行边，链状态保留 partial，不将间隔算成阻塞 |
| UiFirst 生产与消费 | `DrawableCache` 与 `SubDraw` 的真实父子调用边；消费尝试；`HandleSubThreadNode wait` 的 skip / 请求等待分支；当前帧内调度阻塞交集 | 常见上游标记没有任务或缓存代次，不能连接历史生产与消费，不能证明任务完成、缓存实际被使用或应用归属 |
| 跨帧传播 | 同一事务在不同真实 DoComposition 祖先下被 cache，随后唯一被选择；按时间有序保存各次延后与最终选择 | 没有 ready/enqueue 与阻塞前驱，不能声称持续队列积压或分摊延迟；不按事务 index 差计算丢帧 |

每条事务独立保留发送方，支持多应用同时参与；未记录进程或存在 PID 复用时归属未知，禁止确立跨帧关联。UiFirst 节点 ID 不解析为应用归属。重复选择、skip、缺失祖先及来源不一致均不建立传播边。区间按 `[start,end)` 相交，历史参考始终标明原始 source call、行号和时间，不扩大原帧计量范围。

每源最多索引 4096 项，每帧每类最多 64 条详情。索引饱和显式返回 `index_limited`，停止确认唯一事务关联；没有将截断后的集合当完整集合。复用已有事务解析器、HiTrace 名称处理、SourceLease 和区间并集，不增加根因查询，不替换原决策。报告仅展示保存的事实和缺口。

源码依据仍为上文固定 graphic_2d 提交：`rs_main_thread.cpp` 的 CheckAndUpdateTransactionIndex / ProcessCommandForUniRender，`rs_sub_thread.cpp` 的 DrawableCache，`rs_sub_thread_cache.cpp` 的 SubDraw / DrawUIFirstCache；接收与解包分线程事实来自 `rs_render_service_connection_stub.cpp` 和 `rs_unmarshal_thread.cpp`。未看到能贯穿接收、任务代次与消费的身份时，保留缺口，不按时间最近关联。

新增原生行为断言覆盖 uint64、双应用与未知、跨 composition 延后、skip、重复选择、UiFirst 父子边与缺代次、半开边界、索引饱和和取消。生产 ABI 回归补充独立 UI 统计及首因、双应用传播、UiFirst 分支与保存归约。后续已按最新共享工作树完成新库运行及完整 UI 对照，结果见本轮验收记录；未部署。
