# OH 普通 UI 帧与 RS 帧独立分析

## 2026-10-26 RS 丢帧详情卡片

RS 以单帧为展示单位，复用 UI 丢帧的详情卡片和既有单帧结果投影。同一 RS 帧的
异常主线程、渲染阶段在一张卡片内分别展示耗时、调度状态、根因及已有 Trace 证据；
阶段墙钟不相加，也不把阶段间隔当作执行耗时。目标侧与基线侧标明实际版本侧，
不建立 UI—RS 帧匹配或 RS 版本间配对。

检测未发现 RS 丢帧时，保留原生检测收据，但跳过 RS 测量、根因调查、依赖扫描和
补充解释投影，报告不生成 RS 数据区块。已发现异常但取证未完成时仍保留卡片。
报告不再显示原来的独立 RS 统计表；RS 卡片与 UI 卡片共用筛选、排序和分页，
原 UI 总帧数、丢帧率、匹配统计及首因不变。RS 卡片的主体标为 RenderService，
不将事务参与应用当作该帧所属应用。

本节是行为变化说明；原生检测与调查契约仍为 `oh-rs-frame-analysis/1`，
报告投影使用 `oh_rs_analysis.cards`，不改变 C ABI 或缓存版本。

部署需同时发布匹配的原生库、Python 投影、模板及静态脚本；既有独立 HTML 需重新生成
才能采用新卡片。无异常短路对新执行的分析生效。回退使用部署前的完整匹配版本，
不单独混换 DLL 或脚本。本次不自动切换服务或打开报告。

本次本地验证：G 盘 Clang 增量构建及同生产对象 smoke 完成；最终 DLL 为
`G:/codrax_test/outputs/rs-frame-cards-20261026/perfsage_vnext.dll`，SHA256 为
`a8b60161a6125abe9faf326b69ba7245e276f3d5e46dd4a0344e4909b451d357`。
验收时全部构建源码收据与当前工作树一致。原生 OH RS／阶段诊断、冻结报告、
单帧投影及架构契约合计 98 项检查通过，包含无异常跳过调查、部分取证、缓存恢复和双侧归约。
缓存恢复对照只排除已确认的恢复状态及查询诊断 `elapsed_ns`，业务与证据字段保持完整比较。

桌面 1440×1100 和手机 390×844 的无界面 Chrome 已检查截图及应用／证据筛选：
合成输入显示一张 RS 帧卡片、两个异常阶段，零脚本错误。没有 RS 异常的对照不生成 RS
报告字段。验证记录、截图及 `acceptance.json` 位于上述目录，构建和回归日志在
`G:/codrax_test/logs/rs-frame-cards-*`。未部署，未进行本轮真实 Trace 或现场验收。

前端帧相关批次 13 项通过、2 项既有失败：`frame_suggestion_layout.test.cjs` 仍引用
已不存在的 `frameSolutionList`，`frame_trace_evidence.test.cjs` 的既有启动点位断言失败。
二者在本次对应脚本修改前已复现；未改动其断言或冻结基线。

2026-10-24 继续补齐的源码阶段、事务处理贡献与 RenderFrame 前置同步检测见
[OH UI 与 RS 帧根因分析](oh-ui-rs-root-cause-analysis.md)；该轮当前源码的原生验收状态
单独记录，不沿用下文前一轮 P0 已通过的构建结论。

本功能只扩展非 Fence 的普通 Trace 分析。UI 帧仍使用既有帧目录、检测器、对应、
第一条根因和统计。RS 的事实选择在 C++ `unit_oh_rs_frames`，取证与根因委托现有
ScopeQueryPort、measure_scopes、investigate_scopes 和补充解释，不增加 Python 决策。

## 帧身份与检测

- RS 主阶段是完整同步 `RSMainThread::DoComposition`。VSync 身份只从本调用或
  同线程真实 `ReceiveVsync` 祖先取得，缺失时仍可分析该调用，但不按最近时间补身份。
- RS 渲染阶段是完整同步 `Render vsyncId: ...`。只有同源、同进程、同 VSync 的主阶段
  唯一且不晚于渲染开始时才关联；冲突、错进程、缺主阶段时独立保留渲染观察。
- 一个已关联周期计一个 RS 帧，各阶段分别与配置 refresh_hz 的一个刷新周期比较。
  不相加阶段墙钟，不把阶段间隔当执行耗时，不要求先检测到应用 UI 长帧。
- 仅异常阶段发起根因调查；正常周期只保存紧凑计数。可辨认的不完整阶段单列
  incomplete_stage_count。解析器未保留的开放调用不能伪造阶段；复用 source_open_marker_count
  和既有 functions 完整性收据，将未发现超时的观察记入 unmeasured_frame_count，
  不认定为正常。所有区间半开，取消沿用原生 control。
- Frame ID 包含 source、进程、锚点线程和实际调用位置／范围，VSync 数字不能单独
  作为全局身份。UI 与 RS 的 VSync 也不互相替代。

## 应用归属

复用 transaction_identity.h 的严格原子解析，只接纳本主阶段内完整的普通 ordered
selection。cache、skip to、格式损坏、未知发送方及 RS 自身 PID 不成为应用成员。
发送方以同源实际进程身份解析，名称来自已有进程／主线程记录；没有包名时保留
process_only，不猜完整包名。事务 index 保留完整 uint64 十进制字符串。

application_association.status 为 single_application、multiple_applications 或 unknown。
applications 是集合，每项携带实际进程身份和原始事务选择引用。已知成员之外的覆盖
仍为 partial；没有节点／内容映射时不声称完整枚举。选择事务只证明参与，不证明该
事务已执行、该应用独占 RS 工作或负责延迟。没有归属仍分析 RS 帧，不删除异常。
直接 Surface、缓存和动画在没有事务来源证据时保留 unknown，后续按真实内容证据扩展。

## 输出与运行边界

新增独立字段 analysis.oh_rs_analysis，schema 为 oh-rs-frame-analysis/1：
inventory 保存各来源的帧数、正常／异常、单应用／多应用／未知计数；frames 只保存异常
周期、阶段事实、应用关联和已经计算的 findings。每个 findings 的 frame_domain=rs，
frame_role 为 rs_main 或 rs_render。原 analysis.metrics、findings、frame_inventory、
frame_matching、分组与丢帧率均继续仅统计原 UI 帧。

新增调查排在原 UI 全部调查之后，使用同一个查询会话和预算，不抢占旧根因的预算
优先级。RS 的补充状态和诊断单独保留；继续调查以独立观察 ID 接入原有恢复协议，
不混入 UI 帧统计的验收结果。
原生 receipt 保存独立字段；跨 unit 使用已验证源身份的专用归并，不将一个多应用帧
复制成多个帧，不把 normal/unknown 成员当作造成延迟的应用。

不增加 C ABI、解析缓存版本或默认静默回退。原生库需重建，Python 只原样传递结果。
本轮不改运行服务库；部署先在相同版本下验证输出和源码收据，切换原生库后再检查
服务实际加载身份。回退到部署前原生库及其匹配源码，新增 RS 字段随之消失。

## 验证

生产 ABI 测试 tests/test_native_oh_rs_frames.py 覆盖 UI 正常而 RS 长帧、UI 与 RS 同时
异常、多应用、未知应用、cache/skip 不当执行、错误周期／进程、独立渲染、短阶段
不累加、事实重开与跨 unit 归并。旧库已复现缺少独立 oh_rs_analysis。
2026-10-23 验证结果：

- G 盘 Clang C++17／O3／Werror 构建完成，共用内核 22 组原生 smoke 通过。
  最终 RS 完整性修订只重编 unit_oh_rs_frames.cpp，其余 79 个生产对象复用；
  已核对 smoke 库与最终库的源码清单只差这个文件，修订由最终 DLL 的生产 ABI 用例验证。
- 新增 23 项全部通过；包含匹配、UI 帧统计、Fence、报告、IPC／FFRT、呈现的相关回归
  合计 164 passed、1 failed。失败为既有 Fence external_frame_resolution 诊断断言，
  任务前原生库同样复现；未修改该断言、固定基线或 Fence 业务。
- 真实 donghu 输入只读验证：UI 帧数仍为 0，新增识别 11 个 RS 观察周期，应用全部未知；
  源有 16 个开放标记，11 个周期均为未完整检测，未当作正常帧；
  不将未知归属升级成目标应用，不将该样本说成已验证真实 RS 长帧根因命中。
- 合成 UI 长帧样本的新旧 UI 帧数、完整 metrics 及首因关键决策字段一致；
  16 来源验证产出 16 个多应用 RS 异常周期、32 个阶段 findings。
- 单次 16 来源合成检查约 2.19 s，进程峰值 RSS 约 79.6 MiB；不是 4000 份真实 Trace
  吞吐验收，不据新旧单次耗时差宣称加速。

最终库与源码收据、原生 smoke 日志、回归日志、旧库对照及 acceptance.json 位于
G:/codrax_test/outputs/oh-rs-p0-20261023。库 SHA256：
c15fe82cc363a816bc4b2f09c9f2006254d2b55df1b60612c7f38e11da2a0ea9。
构建采用固定原生源码快照，避免工作树并行改动混入同一编译代次；本次 OH 模块与
工作树逐字节一致。acceptance.json 另列后续并行变化的非 P0 源文件，快照验证不覆盖
这些后续变化。契约和内核类图已同步，未部署服务，未自动打开报告。

## 最新工作树复验：Fence 旧断言定位

旧失败不是新增 RS 帧统计改变 Fence 分析。合成输入的第一条 UI 帧为
`[1.000 s, 1.100 s)`，旧用例窗口为 `[1.040 s, 1.050 s)`；原生固定回看
会执行，但只准入在窗口结束前已完成的帧，因此候选为零，外部诊断应为
`fence_frame_not_found`。`application_match_proof.method=fixed_lookback_fallback`
表示使用过的搜索方法，不表示一定找到了候选。

该用例改为分别验证 1.050 s、1.100 s 和 1.110 s 三个窗口终点：前者无完整候选，
恰在帧结束及帧结束后均有一条完整候选并返回 `fence_fixed_lookback_fallback`；均保持原半开窗口、
`association_unresolved`，不把时间候选提升为 Fence 因果关联。增加候选数量与
所有候选结束时间校验。上轮原生库已通过最初两项边界；没有改 Fence 内核或冻结基线。
本节后的最新工作树构建与验证记录用于取代仅覆盖源码快照的交付边界。

## 2026-10-24 最新工作树验证结果

直接通过 `python -B -m perfsage.vnext.build_native` 从 F 盘当前工作树构建，
未覆盖 `_source_directory`，未使用 G 盘源码副本。G 盘 Clang C++17／O3／Werror，
80 个生产编译单元；24 组 smoke 与生产 DLL 使用同一组对象，全部通过。
一次构建被资源索引测试缺少 `io_intervals` 数组初始化阻断，当前工作树补齐后通过；
另一次在 smoke 后被并行依赖变化门禁拒绝，未发布候选。最后一轮完整构建、24 组
smoke 和一致性门禁均通过；测试结束再次校验源码／头文件及 DLL 哈希一致。

- 同一 DLL 的 12 个相关回归模块共 **167 passed**，含 23 项 OH RS 测试与三项
  Fence 回看边界，无遗留失败。未重新生成冻结基线，未修改 Fence 业务规则。
- 合成双应用 UI 长帧：原 2 个 UI 帧／2 个丢帧、完整 metrics、两条完整首因对象
  与任务前库一致；独立新增 1 个多应用 RS 异常周期、2 个阶段 findings。
- 真实 OH SYS：原 262 个 UI 帧、258 个正常帧、4 个丢帧及完整 metrics 一致；
  四条首因的名称、顺序、状态、影响时长和既有决策保持。完整首因对象并非逐字节
  相同：最新工作树补充了 `trace_integrity`、未应用的 `dependency_priority_relation`，
  并对三个首因的相同 `frequency_domains` 集合调整顺序。验收逐项校验这些差异后，
  其余首因字段完全一致；原始差异单独保存，不整体忽略详情。
- 该 SYS 独立识别 639 个 RS 周期：关联单应用 131、多应用 23、未知 485；
  1 个已观察到长阶段的异常周期、1 条阶段 finding。源有 23 个开放标记，
  其余 638 个周期保留未完整检测，整体 partial，不将其计为正常。
- 小型真实 ftrace 的 UI 帧数仍为 0，11 个 RS 周期仍保留未知应用及未完整检测。
- 16 来源实际原生调用：16 个多应用 RS 异常周期、32 条阶段 findings，complete；
  单次约 2.25 s、峰值 RSS 约 79.4 MiB，不据此宣称 4000 份真实 Trace 吞吐达标。

本轮库、源码收据、完整构建与回归日志、真实输入对照、精确详情差异及可重跑的
`verify_latest.py`／`acceptance.json` 位于 `G:/codrax_test/outputs/oh-rs-latest-20261023`。
最终 DLL SHA256：`e1dd06ad6bff5dc75d1263e8b86d08bf5585cc526f41749ae88da0f1f1f94100`。
未部署服务；部署与回退沿用上文的匹配源码／原生库切换方式。
