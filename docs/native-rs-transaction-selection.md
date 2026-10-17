# OH 事务选择与跨平台 Fence 关联续补

日期：2026-10-17，承接 NativeWindow／EGL 入口。本轮优先避免错误的责任线程边，
补齐一帧多事务与完整索引的原生证据，不新增平台独立根因规则。

## 固定源码与判定边界

读取现有固定公开镜像 graphic_graphic_2d 的
[rs_main_thread.cpp](https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp)：

| 发射处 | 控制流 | 分析含义 |
| --- | --- | --- |
| 1261–1275，RequestNextVsyncForCachedCommand | 普通设备 cache (pid,index)，模拟器 cache [pid,index]，本轮 break | 延后选择，不是该事务已执行 |
| 1331–1344，顺序索引分支 | 满足时间条件后推进 lastIndex，追加裸 [pid,index] | 普通顺序选择身份；实际工作及同步事务仍另查 |
| 1345–1360，索引缺口分支 | 等待超限后推进 lastIndex，追加 skip to[pid,index] 并 continue | 发生过索引跳转；不能当普通顺序选择，更不能声称被跳过的前序事务已执行 |
| 1363–1369，有效集合 | 迭代过的前缀移入 transactionDataEffective | skip 对应的当前事务可能进入有效集合，故本实现没有称它“已丢弃”或“绝未消费” |
| 1416–1436，ProcessCommandUni 与逐事务处理 | 整批发射后，事务可能交给同步事务路径再次等待 | 普通选中也不等于立即执行完成／已显示 |

特别注意 1426 的逐事务 scoped 点位使用 `[pid:%d, index:%d]`，源码 GetIndex 为 uint64。
这一固定版本的格式不足以作为所有完整 unsigned 索引的无损身份来源，故没有用该子点位
反向补造完整索引或把 skip 升级为确定完成。批次标识的 std::to_string 路径单独保真。

本轮在线固定源码链接访问失败，直接读取上述已有固定 Git blob 及来源文件；没有使用
二手搜索内容证明控制流。HiTrace 名称发射封套沿用既有 hitrace_name 已审核语法。

## 已落地的共同实现

- transaction_identity.h 增加窄的 RsTransactionSelection：selected、deferred、index_skip。
  整条已知语法原子校验，保持完整 uint64 索引、合法进程范围；损坏／重复／部分匹配不产身份。
- Fence 内核、普通 OH 帧详情、原生补充证据以及兼容接口均委托这一函数。
  不再把模拟器 cache 方括号当普通选择；skip 单独保留未决，不提升确定责任边。
  泛用 transaction_identities 仍为纯元组解析，不能自行表达消费结论。
- 普通帧保留同帧全部 Marsh 提交，新增 scope.transaction_associations，记录各事务选择状态。
  原首项 transaction_flag 保留，unsigned 索引以精确 JSON 整数输出；不转 double 或截断。
  范围用 start <= transaction.start < end；同索引再提交界定新代次，重复选中保留歧义。
- Fence 与帧目录复用合法 HiTrace 名称视图；超出有符号时序字段范围的数字标记为未知，
  不使整个窗口因 stoll 异常退出。元数据 custom 中的伪点位不形成身份。
- 卓易通／OH 独立内容回溯按完整 SurfaceView 包名过滤，拒绝应用包名前缀或 custom 字段借用。
- 无 Harmony 帧的来源不再执行整份 OH 事务详情扫描；索引仍为原生紧凑引用，取消继续检查。

这是关联能力及已授权缺陷修正。原根因规则、名称、顺序和检测统计不变；被错误关联的
线程可能不再进入该路径调查，缺证据仍为未知。没有把选中解释成应用／系统正常，
没有恢复或完成目标呈现、完整 OH 事务到图层／显示、AOSP FrameTimeline 专用包解析。

## 接口与可实施方向

原 C ABI 参数和编码不变。perfsage_transaction_identities 遇真实 ProcessCommand 名称时
返回 selected 成员，普通纯元组请求继续原解析；原生批次补充证据另外记录 deferred_members、
index_skip_members 与 execution_claim=false，Python 只投影结果。

普通 OH 帧的 transaction_associations 包含 transaction_flag、transaction_start_ns、source_line、
selection_status；只有唯一普通选中时才附 rs_command_start_ns／rs_thread_id。
selection_status 可为 ordered_selection_observed、deferred_selection_observed、index_skip_observed、
selection_ambiguous、selection_unresolved。execution_claim、presentation_claim 均为 false。
原首条摘要维持原首个提交对应关系，不把后来事务的 RS 端点挂到首项身份上。

有明确 cache／索引缺口证据时，应先核对事务到达顺序、发送代次、时间戳及 RS 配置分支；
不能直接建议提升应用线程优先级、缩短 RS 周期或删掉同步。只有共享调度／锁／IO／负载
规则进一步找到实际占用工作，才定位对应修改点。此处未凭阶段或选中标记新增根因。

## 集中验收与未覆盖

实现后统一构建，覆盖模拟器／设备 cache、skip、混合批次、uint64 最大值、重复／坏尾、
索引代次、半开端点、HiTrace 封套、普通裸格式及两种 Fence 入口；生产 ABI 必须调查原应用帧。
结果在集中执行后补录；不更新冻结输出、私人配置或真实 Trace。

集中结果：

- Clang C++17、原优化／Werror 参数构建成功，10 组原生 smoke 全通过，包含新的原子选择语法。
  初次集中构建发现 header 缺少独立的 `<string>` 引用，已修复后完整重建；没有跳过构建检查。
  最终产物 outputs/rs-selection-20261017/perfsage_vnext.dll，build-final.log 退出 0；
  旁有原生源码摘要和构建清单。validation-scope.json 核对构建后源文件无漂移、UML JSON 有效。
- 14 个相关测试文件 **226 passed（50.24 s）**、退出 0，覆盖生产 ABI、普通帧／Fence、
  原生补充、报告投影、旧合法格式、公共机制及全部新增边界。日志 pytest.log／pytest.xml。
  没有改冻结输出，也没有增加 Python 业务判断或默认回退。
- donghu.ftrace 两条真实链路前后各跑 3 次，保持 RenderThread 17597、queue 8005819041440／seq 526713654，
  以及独立生产者 19050、queue 8005819041453／seq 526713679。均 presentation_claim=false。
  UI 中位耗时从 2.055 到 1.546 s，独立 SurfaceView 从 1.510 到 1.234 s；样本存在明显波动，
  不外推大型 Trace 或批量加速比例。对比库源码只差本轮六个原生文件，见 build-comparison.json。
- 源码材料 SHA256 与此前固定 Git 提取收据吻合，见 source-receipt.json。
  额外 git rev-parse 本轮超时，未据此宣称重新在线校验；实际控制流阅读使用相符的固定材料。

未替换当前运行服务的原生库，未自动打开报告。上述性能仅为局部单文件回归，
不是四千份规模、OH 真机、FrameTimeline 或完整呈现适配的验收。

仍需真实设备验证：OH 不同事务同步／DVSync／多实例分支、RS 消费到具体图层的完整交接；
skip 的实际逐事务执行需额外点位，不能靠裸批次字符串补造。AOSP FrameTimeline／多显示
的真实呈现适配仍后续实施，已提交 Buffer 的路径不因此改称已呈现。
