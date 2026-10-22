# 代码可维护性检视与改造边界

## 2026-10-22 集中操作 TXT 文件名绑定

修复共享输入只按目录就近选择操作文件导致工程集中 TXT 未传给工具的问题。
input_inventory 共用末尾 `_stepinfo.txt` 识别和用例名提取，扫描接纳任意允许目录中的
命名操作 TXT；绑定索引隔离 side/root/selection_root/context_key，精确用例名优先，
兼容旧 casesteptime 用例内文件及显式旧辅助输入。工具仍输出并校验执行 ID、操作和时间，
不从文件名猜执行、不在 Python 重写 C++ 帧匹配，不更改 inode 绑定或冻结清单。
新增集中目录真实准备／子进程工具／身份过滤／冻结重试及名称、范围隔离合成回归。
首轮输入发现／准备／冻结重试回归 99 passed、1 skipped；最终文件名绑定、共享准入、
版本执行单元、生产 ABI 原生操作绑定及架构契约检查 83 passed，类图生成校验通过。
仅使用合成数据，未验证部署现场工具或真实任务。首次启动遇 Windows mode=0700
临时目录 ACL，后续仅在测试启动进程中采用继承权限目录，产品权限实现保持不变。

## 2026-10-22 缺失本地输入与版本容量统一核算

用户反馈磁盘尚有1.3T、项目配额1T时版本分析capacity_exceeded，手动删除文件后前端
仍显示可用。确认版本规划直接按assets记录累加，共享引用与重复路径可能虚占；数据
列表只读登记，文件消失不会撤销available。沿Python输入／存储职责新增
local_input_inventory，统一上传与版本规划的本地路径去重投影，共享root_id引用不计
本地输入配额；其他真实本地输入及待删除失败字节仍保守计费，不改成仅统计当前job。
不放宽项目总量／单文件限制，也不把软件配额称作磁盘free。

列表刷新、版本规划前和非共享提交前执行本地盘点：快照读取后关闭SQL再检查文件，
只接受可读非重解析项目根内的确定ENOENT；外部／共享路径、权限／挂载异常、活跃
任务及同路径别名保持保护。短写事务复核登记与活跃状态，缺失资产available=0，数据集
revision增加并保存缺失标记与审计；不删除登记、文件、manifest、历史任务或报告。
缺失数据在普通／版本列表和助手数据列表标注并禁选，分析与恢复返回input_missing；
显式删除／放弃清理允许处理缺失状态，重新接入后验证新身份，不自动信任恢复到原路径
的文件。修正版本列表仍宣称自动删除原始输入的旧文案，实际显式释放策略不变。

上传／删除／共享提交成本／前端及盘点定向回归91 passed、1 skipped（174.40s），
skip为既有平台符号链接限制。追加缺失版本仍可放弃清理、重解析点、检查后到达任务、
同路径一次探测与SQL/IO分离验证后，盘点最终集合10 passed（19.10s）。真实JS行为
验证通过缺失标签、禁选、原有恢复与发布围栏。首轮HTTP夹具因仍保留accepted准备
任务而正确触发保护，补齐夹具准备完成状态后通过；没有放宽活动任务保护来通过测试。

4000个1字节合成受控输入：全部现存盘点1.7339s、0项状态变化；手动移除后盘点
2.3319s、4000项撤销可用。记录outputs/local-input-capacity-benchmark-20261022.json，
只验证元数据与存在性，不代表真实Trace分析、网络盘或完整规模验收。观察缓存仅限
单次盘点，版本分块传输仍不逐块stat。同步契约、迁移和权威UML，159类／8视图生成
通过，定向diff --check通过。不涉及C++职责／ABI／根因规则／缓存版本；未推送、
重启服务或改动内部真实数据与配额。既有前缀IP匹配、报告等未提交修改原样保留。


## 2026-10-22 18441c0a 普通提升与差异取证顺序

现场任务的 `native_unit_rejected` 起初标为 frame_preview；细化既有错误阶段后，
相同原始输入复现于 frame_local_conclusion_projection。合成六组已配对 Sleep 帧
进一步复现 frame_causal_function_projection 空结论：差异 witness 先填入普通帧
后续提升会访问的依赖缓存，缓存命中不再调用 root.project，留下空的本次投影。

修复直接落在 C++ execute_unit 的组合顺序：Trace 先完成全部 population 轮次及
末轮已授权提升，再追加具体帧对的差异取证。沿用共用规则、现有依赖预算和缓存，
不增加图查询、不通过 Python 替代、不用空值吞错、不重生冻结输出。非 Trace
顺序不变；没有跨模块接口、C ABI 或 UML 类型关系变化。

合成回归在修复前稳定重现 native_unit_rejected，修复候选的原生调用、双侧差异
与原生因果预览／报告测试共 15 passed（25.54s）。匹配生产对象的完整原生 smoke
中 query 用例通过，population 用例在既存的 source_b_rebased 断言失败；
该用例直接调用 reduce_receipts，不执行本次改变的 execute_unit 顺序。修复前后
DLL 的对应公共归约探针输出完全一致，均按 target_fault_operations 保留策略返回
空正常操作清单。本次未放宽断言、修改归约或重生基线，完整 smoke 不记为通过。

现场原始两份 Trace 使用修复 DLL 经实际原生调用成功，21条 finding，299.079秒；
保存结果再沿 trace_result → adapt → ReportRenderer 成功生成5条帧记录的独立报告，
未自动打开。空闲确认后切换本地服务到独立修复部署目录；首次30秒健康等待超时，
随后 /health 返回 ok，服务已启动。原任务失败记录保留，内核身份改变后需要重新分析；
当前无可用的已登录工作台页面，未代用户创建账户下的新任务。

## 2026-10-22 服务器末级目录自动定位与真实准备验收

修正上次仅识别语句却未解析嵌套目录的问题。输入接入职责保留Python：已验证的
“服务器的＋末级名”计划在HTTP组合点调用shared_directories.resolve_directory_name，
只在选定且allowlist接纳的根内做有界完全同名目录查询，唯一命中后传根内完整路径给
既有数据集准备。禁止重解析点，扫描不完整／重名／未找到／超限明确失败，返回前复核
来源path/revision和allowlist；不读取Trace内容、不在SQL事务内遍历目录。
同步契约、迁移说明及ConsoleIntentRouter权威UML成员，图册159类／8视图生成验证通过。
未改C++规则、原生库、分析统计、缓存或预算；不是内核迁移。

合成HTTP原句→目录定位→数据集登记→实际prepare_dataset回归通过；助手相关集合
162 passed（24.63s），追加不完整扫描断连验证后目录定位集合10 passed（20.18s）。
首次扩展集合另有三项旧共享目录准备测试失败：夹具为目录内.ftrace，而当前
shared_directory_kind只接纳hitrace/.sys，原过滤条件未被本次修改；保留这些失败，
未扩充原始输入规则或修改旧测试来掩盖。新增端到端夹具改为当前合同的hitrace/.sys。
定向diff --check通过。

沿用户已有部署授权，无活动任务时重启本地源码服务；健康检查正常，固定原生库环境
复验通过。真实HTTP发送原句“帮我分析1.0.0.2服务器的ABC123_20261009005342的丢帧问题”，
自动得到global/trace/DH_ADB123/ABC123_20261009005342，目录可读，后台prepare任务
completed、数据集ready。记录outputs/workbench-local/server-wording-http-prepared-20261022.json。
未提交实际根因分析任务，旧失败附件记录未删除或改写。


## 2026-10-22 共享来源“服务器的目录”自然语言识别

输入接入继续由 Python 负责。在 assistant_intents.directory_candidates 共用分词点加入
“已登记来源名／别名＋服务器的／服务器上的／服务器中的＋相对路径”，复用既有来源匹配、
路径校验与分析配置流程；不挂载服务器、不按末级名称扫描来源。未知 IP 来源明确提示，
重名或多个来源保持澄清，否定／机制问题不执行接入。应用识别先屏蔽已识别的共享来源，
避免把目录名或残余请求前缀作为应用过滤条件；明确应用名仍保留。
未改变跨模块接口、UML 类型关系、C++ 根因规则、分析统计、预算或缓存身份。
行为回归覆盖用户原句、引号、嵌套路径、别名、应用／平台及歧义和越界路径。
助手入口两组回归最终 153 passed（7.39s），禁用外部 pytest 插件复验亦 153 passed
（2.99s）；定向 diff --check 通过。未部署、重启服务或执行真实 Trace 分析。

用户随后授权本地部署与重启：确认无活动任务后沿源码运行方式重启8765，保留既有
deployment-large-trace 配置与 frame-difference-20261022 原生库。首次30秒健康等待超时，
服务随后启动完成，真实HTTP登录／计划／目录浏览复验成功。原句能返回 import_directory，
但末级名不在来源根直属位置，原相对路径浏览422；只读定位确认实际路径为
global/trace/DH_ADB123/ABC123_20261009005342。补全相对路径的“服务器的…”请求
返回正确来源、trace分析及review配置门禁，目录浏览成功（3项）。未提交真实分析任务，
未更改根路径或增加全目录自动搜索。HTTP验证记录保存在outputs/workbench-local/
server-wording-http-20261022.json和server-wording-http-full-path-20261022.json。


## 2026-10-22 共享目录分析提交去除历史遍历与重复辅助读取

共享目录POST先返回202，不调用submission_identity。后台从准备清单生成同一复用键，
按完整manifest内容摘要及revision缓存，不逐文件stat或遍历历史任务目录。后台
完成结果复用保留当前attempt和发布围栏，持久化复用映射供恢复；引擎提交按规范路径
对辅助文件去重，避免每个 Trace 重读相同操作和 inode 文件。已登记 Trace 被替换
为目录时直接拒绝，不进入目录发现。职责属于 Python 输入接入/运行编排，不涉及
C++ 计算或规则迁移；后台身份标记已同步契约与UML权威源，不改预算或冻结输出。无索引共享旧
任务不再同步历史回填，非共享兼容入口保留。细节与验收边界见
[共享提交性能记录](shared-submission-performance.md)。

## 2026-10-22 整体根因分布对比显示实际数量

按用户要求，报告共用 `versionCount` 直接展示已有 count，缺少完整 count 时展示
已保存 observed_count，不再加“≥”；未记录该类问题时显示 0。整体、详情和应用／
操作分布沿用同一格式化入口。对象未对应保留在变化栏，原生 delta 及不可比较状态
不变，0 只表示当前记录中没有该类问题，不提升为完整取证或已排除结论。
本次属于报告展示职责，无 Python／C++ 业务计算、跨语言接口、类图或缓存变化，
不改冻结分析结果。前端根因证据及应用分布行为测试、JS 语法与 diff 检查通过。

## 2026-10-22 Sleep 未确认根因只展示阻塞关系

按用户指定文案，在已迁移的 C++ `unit_grouping.cpp` 展示投影中处理
`synchronous_wait` 及未确认下游原因的 `sleep_dependency`，标题只保留
“xxx被xxx阻塞”；已支持的具体下游原因继续追加。原始内部标签仍用于分组，
不改首因、裁决、统计、函数身份、状态观测、贡献时长、查询范围或预算。
Python仅增加 `sleep_display=blocker-relation-fallback/1` 分析身份，旧结果不重写，
无跨语言 ABI／类图接口变化，无 Python 规则替代或冻结基线重生成。

独立原生库的实际入口及报告投影相关测试 53 passed。C++ smoke 19 passed、
1 failed（下面记录的既有操作清单断言），新增阻塞关系及冻结分组检查通过。
同一合成 startup 样例的
改动前后 finding 全字段对照只有 primary/result/hypotheses 三处原生展示标题变化，
由“app-main被MapDataWorker阻塞，CPU执行”变为“app-main被MapDataWorker阻塞”；
状态及贡献数据全等。最终库相关测试再次 53 passed（7.08 s）；各预热后 5 次测量
中位 92.070→72.432 ms，仅为该合成样例
的局部观测。日志及对照保存在 `outputs/sleep-blocker-fallback-20261022/`。

完整 smoke 在 `native_analysis_unit_population_smoke.cpp:415` 的
`source_b_rebased` 断言失败；保留其余当前源码和同一测试对象，只换回本次修改前
的 grouping 标题实现后，同处复现。未修改该断言、冻结夹具或相关操作清单逻辑，
未替换默认运行库或重启服务。构建期间曾有其他源码变化，变动中的候选被标准
source snapshot 检查拒绝；随后独立库构建成功（75 个生产对象，73 命中、2 编译，
120.227 s），通过源码与依赖摘要检查，产物为该目录的 `perfsage_vnext.dll`。

## 2026-10-22 优先级倒置详情字段接线

`legacy_report_adapter._hypothesis_detail` 按既有原生合同读取父方
`priority_relation.waiting_priority/blocker_priority`，Runnable 读取 child 的
`observed_ns`，不使用 parent impact 冒充状态时长。缺失显示未记录，真实零值保留；
无 relation 的历史结果继续读取原有 priority_detail 字段。仅修改 Python 报告投影，
不新增跨语言接口、不改原生判定、优先顺序、取证、预算或缓存版本。

新增6项回归涵盖字段冲突、嵌套详情、缺失/零值、历史格式及实际 native ABI 到文本；
连同报告 UX 和原生优先级语义共26项通过。实际合成原生结果显示52.0/20.0与78.00ms。
报告适配冻结合同另有2项失败（empty完整哈希、provisional evidence）；在内存中换回
HEAD原始格式化函数仍复现相同失败，冻结基线未更新。未提供具体报告的保存结果，
因此不据此宣称其原始证据完整，也未自动改写或打开已有报告。

## 2026-10-22 OH 生命周期和触摸事件的帧关联

按用户要求在已迁移的 C++ 增补 OH 生命周期和点击帧匹配；窄解析帮助函数
`oh_frame_events.h` 由帧匹配及窗口首帧说明共用，未增加 Python 判定或默认回退。
JsUIAbility 阶段映射既有生命周期，ArkUI TouchType 按线程/触点识别点击、滑动与取消；
应用准入和 provider 优先级仍属于 observed_events，首帧范围仍属于 FrameExperienceIndex。
契约、迁移记录和权威 UML 及 04-kernel 派生图同步，冻结基线不重生。

完整原生候选 `build/perfsage-oh-events-20261022.dll` 已构建，SHA-256
`c66756c32cadc5eff9a945118c9b274e0d88a2582c8a894a092c43a16cb4488a`，
产物与全部编译源/头文件摘要已核对一致。实际 ftrace→native ABI 新增25例全部通过；
默认原生库已更新为同一已验证产物，旧库及构建摘要备份为
`build/perfsage-before-oh-events-20261022.dll`；移除显式选库环境变量后再跑25例全部通过。
新共享头已进入 wheel 原生源码清单，避免安装态构建缺头文件。
加上窗口上下文、M02帧匹配、帧匹配对照、操作事件、Python旧上下文，共77例通过。
扩展窗口/报告回归另有23例通过、9例失败；修改前默认库复跑同一组也为23通过/9失败，
失败为已有窗口 detail_count 与报告预览断言，不修改冻结预期掩盖失败。
日志位于 `build/oh-events-verified.log`、`oh-events-regression.log` 和
`oh-events-before-regression.log`。完整范围、点位来源及边界见 [实施说明](oh-frame-events.md)。

性能使用每侧2002个合成调用、双侧生产 execute 和 continuation；无OH事件时
新旧匹配 status/score/全部分量完全一致。初次7次中位源请求340.4→318.3ms、
continuation 226.0→263.1ms；独立21次 continuation 中位297.3→321.0ms，
样本范围248–425ms，存在明显环境波动，不据此宣称提速或4000份吞吐达标。
原始记录保存在 `build/oh-events-performance*.json`；同进程交替各15次的
continuation 中位266.1→274.8ms（+3.3%），范围218–370ms。未新增全Trace复制、
序列化或查询，以上仅为合成路径成本观测，不能证明真实规模无回退。

## 2026-10-22 基线异常帧优先与对比耗时观测

按用户要求直接修改 C++ 帧匹配：原准入内优先最大化基线已观测异常帧对应数，
再按原相似度和时间共用单调一对一分配；报告不混入内部排序增益。正常帧回退、
同级歧义和范围约束保留。Python 仅升级匹配分析身份，解析缓存与原始首因不变。
正式原生入口在既有阶段输出计时，日志脚本只汇总观测，不复制 Trace 或重算业务。

独立源码快照构建 75 个生产翻译单元，20 组原生 smoke 全通过；显式绑定新 DLL
的相关行为回归 56 passed。Windows pytest 0700 临时目录 ACL 问题使用测试启动器
按项目既有环境处理规避，生产权限不改。未重生成冻结基线、未切换服务默认库、
未自动打开报告；保留其他任务同期修改。契约、UML 权威模型与内核图已同步。
现场为内部数据，13 个 unit、每个约15分钟的观测不等于解码耗时；全帧比较基础
测量是明确的额外路径，现场主瓶颈尚需新日志确认。详情与实测记录见
[基线优先和对比计时](baseline-priority-and-comparison-timing.md)。

## 2026-10-21 第二轮完成存储精简

在隔离分支实现 native-checkpoint-shared-fields/1 磁盘编码，只存一份同名、同类型、完全
相同的大块 analysis／receipt.payload。Python 编码与恢复属于存储，C++ unit_json 的
已校验读取负责原生消费者还原；完整 ABI、业务预算及恢复内容不变，不以 Python 规则
覆盖内核。完整新库 75 TU 已构建，实际旧／新回执归约和清理后的长帧续查对照通过。

完成清理由全事实目录保护收窄到可续查单元的全部来源，包含基线；只删除有效清单覆盖
且无续查需要的来源事实，未知布局保留。增加非阻塞 native gate，busy 跳过，防止工作台
publication/native 反向等待；未提交续查保留工作数据。所有旧输入／共享数据集保护、
路径验证、重试及删除审计仍适用；未就地迁移已有结果或改变冻结分析输出。

合成四来源各 20 帧的回执由 2,528,126 降至 2,103,674 字节（16.79%）；不推广成现场
总磁盘节省率。扩大原生窗口回归的 12 项失败经单独未修改原生源码构建逐项复现，
详细消费者、构建、范围与验证见 docs/trace-batch-storage-audit.md。
相关回归 199 passed、2 skipped，最后路径／清理／原生续查边界子集 92 passed、1 skipped
（与前述重叠）；四个相关 UML 视图校验通过，不因旧短帧测试失败重生冻结基线。

## 2026-10-21 批量回执写放大、无消费者字段与槽位闲置

本次针对用户报告的 4000 份 Trace 十几个小时、完成目录 100–200G 进行代码审查。
未访问现场服务器，未自动清理已有结果。消费者清单见 `docs/trace-batch-storage-audit.md`。

- Python 持久化直接在目标目录暂存编码／SHA／长度，gate 接受后 fsync 和原子 rename；
  消除整份临时文件的第二次复制，保留取消、身份、恢复和 Windows 替换重试。
- 顶层执行 diagnostics 在已有日志消费后不再写入持久回执；保留 analysis、receipt、
  continuation、身份和未知扩展。首次与恢复回调保持一致，旧完整回执仍可读。
- 原生组合入口按已实现的 C++ 来源加载四路上限预留单元槽位；不更改用例分组或
  业务预算，避免大单元占住无法利用的多余 workers。阶段占用与准入等待写入日志，
  不混入业务结果或把预留量声称为 CPU 利用率。
- 新增只读目录统计脚本，仅统计文件元数据并有界读取两个小账本，不打开大型分析文件。
- 校验中发现两项原有测试夹具未跟随 workers／progress 接口更新，补齐夹具；另一个
  清理测试错误期望删除仍被速度监控使用的 codrax-metrics，改为验证保留，不改变清理策略。

原生 execute 的 24／4 槽、旧／新回执 reduce 的完整业务结果、预算和恢复状态对照通过；
仅实际持久字节改变引起的 SHA 资产引用允许变化，损坏仍拒绝。合成相同内容的 payload
写入量减少 50%，4000 来源描述符模型峰值可用加载槽位从 8 提升到 24，消费顺序保持。
小样本 IO 墙钟未证明提速，不外推现场 100–200G 的组成或整体吞吐。未修改 C++ 计算，
实际原生对照复用既有 ABI 库，没有 Python 规则回退，也没有重新生成冻结分析基线。
扩展回归 133 passed、2 skipped；9 项失败在独立导出的未修改 HEAD 上逐项复现，
涉及旧测试入口及现有 DLL 缺少 observed 进度接口，详见上述审查记录。

## 2026-10-19 单请求限速的四路分块上传

用户确认限速针对 HTTP 请求，授权改为分块上传。大于 8 MiB 的附件实际使用 4 MiB/块、
四路并发，复用检查仍先执行；小文件及旧普通入口保留 1 MiB 缓冲。Python 输入接入
新增 UploadSessions，委托 UploadSink.reserve/reopen_reserved/accept_external/finish，
无 C++ 分析职责变更。服务端接收请求最多 16 个（块缓存上限 64 MiB），每项目最多
32 个未完成会话且受文件数配置约束；不为每块创建 .part，不缓存整份 Trace。

持久回执存 settings，单会话单临时文件按偏移写入，校验块后 fsync 再确认；同块重试
只比较已存字节，不覆盖不同内容。完整摘要匹配才发布数据集，complete 幂等返回同一
资产及 prepare 任务，并恢复资产已提交而会话回执丢失的窗口。容量预留对普通上传及
下载可见；恢复时拒绝缺失/不匹配的预留记录。网络、写盘和全文摘要不进入 SQL 写事务。
页面可查看本账号未完成会话、重新选择原文件补传或明确取消清理。旧孤立 .part 不回收，
未完成会话不自动过期；浏览器刷新后不会未经选择自动读取本地文件或后台续传。

本地 Windows Python 3.12 / FastAPI 0.115.12 / Starlette 0.46.2 / Uvicorn 0.33.0：
输入/普通上传/分块回归 51 passed；最终分块专项 8 passed（与前述回归部分重叠），
包含乱序并发、重复块、跨账号/CSRF、缺块、完整摘要不匹配、取消释放共享配额、
17 次中断后并发槽仍可用、资产提交后恢复以及缺预留记录拒绝写入。真实本机 TCP/HTTP
四路 4 MiB 上传 16 MiB + 尾部，最终内容一致；首轮 socket 测试受本机代理影响，显式
trust_env=False 后直连通过，不将代理拒绝当成服务缺陷。前端真实处理函数行为检查通过，
验证四路上限、跳过回执、只重试失败块及统一提交。两张类图从权威 JSON 重生成并校验。

契约、迁移说明及生产试用步骤同步。未部署生产、未改网关限速策略，不能承诺实际四倍
吞吐，亦不宣称定位了原有 TaskGroup/事件循环满核问题。测试依赖和数据仅在 ignored tmp。

## 2026-10-19 普通上传按 1 MiB 合并写入试修

用户报告生产上传极慢、轮询超时，并要求先试按 1 MiB 降低 sink.write 调用频率。
职责按 architecture-v1 的输入接入边界留在 Python app.upload；不涉及 C++ 事实或根因。
每个 ASGI 消息仍在线程池做即时权限检查，输入上限计入未落盘缓冲；满 1 MiB 才委托
原 UploadSink，EOF 刷新尾部并再次确认权限后发布。超大单消息分段消费，不额外缓存
整份 Trace；中断丢弃缓冲并调用既有 abort，不新增上传文件、数据库表或兼容回退。
跨模块方法、项目容量门、最终资产/准备任务登记、摘要和缓存版本保持。

合成 ASGI 消息边界测试中，301 个非空小消息只产生 3 次 write，字节与 SHA-256 一致。
Windows Python 3.12 / FastAPI 0.115.12 / Starlette 0.46.2 独立临时依赖环境：
test_workbench_app.py -k upload 为 26 passed；新增尾部容量/空流与既有 UploadSink
中断、共享容量、磁盘满回归为 5 passed，共 31 项。直接消息边界测试调用实际端点及
存储，既有 TestClient 上传回归同时通过；不是生产 socket/Nginx 吞吐验收。前次本机
默认 Python 的 psutil 错配及默认沙箱临时目录权限错误不计为产品回归失败，最终在
隔离依赖和可写测试目录重跑通过。没有升级系统 Python 或生产依赖，没有部署/重启。

契约及排查手册已同步。浏览器刷新后没有上传会话可恢复追踪、历史 .part 的归属与
回收、TaskGroup 异常和事件循环满核根因仍未解决；不将合并写入宣称为这些问题的修复。

## 2026-10-19 Fence 报告质量、锁影响与等待泳道

用户报告 BufferQueue 说明过长、多帧重复未知、结论超过五条、Java 锁影响为零、IO
身份未显示以及缩略图缺 Fence。按职责分别处理：C++ EvidencePacket 的 Java／D
等待原有 impact_ns 补齐等值规范 impact_duration_ns，不重算测量；ContentPathIndex
保留选定 Fence 等待的真实边界及线程名，即使批次未关联也不丢失已观测等待。
Python 最后一步集中展示收口，所有追加后合并未知、最多五条、同步显示 rank 和省略
数量，原首因截出时不把关键证据错挂到首条。BufferQueue 简短摘要、完整记录折叠；
读取保存的 nested／merged IO 对象，缺身份／测量明确未记录／未量化。前端对旧载荷
也限制五条并保留 IO 大整数原文；Fence 泳道是上下文，不是新的根因查询或呈现证明。
原生规则仍拥有测量与准入；原始首因名称、检测统计、预算和取证范围保留，不改冻结
输出基线，不部署、不自动打开报告。接口／迁移／UML 同步。
隔离原生构建成功，69.940s、71 对象命中／2 重编；120 项相关检查与七组前端检查
通过，含真实 ABI Java 80ms、dev/ino 文件身份、四阶段离线 HTML 的 Fence 泳道和
多阶段未知合并／五条上限。保留排除一条既有精确首因名称断言，未重生基线。
合成单帧三次样本，中位数 Java 0.056107→0.055388s，IO 0.046487→0.049625s；
无 OS 缓存控制，不宣称提速或外推 4000 份。初始合成夹具的唤醒线程名与 inode
格式错误已修正，过程收据保留。详见 `outputs/fence-report-quality-20261019`；
内网真实数据与 Linux 整库仍待环境验收，需更新源码并重编后新建任务。

## 2026-10-19 Fence 应用与 RS 阶段整体调查

用户要求 guest 的主线程／RenderThread／CompThread，以及 Harmony 的应用主线程／
RS 主线程／RS 渲染／CompThread 作为窗口整体调查。范围选择、身份关联及长帧准入
直接修改 C++：ContentPathIndex 抽出原有选定 Fence 等待与批次上下文供两个入口共用，
同进程唯一 vsync 选取 RS 周期任务；缺失／歧义保留 gaps。ScopePlanner 无论主帧是否
超阈值都装配已知阶段，完整 RT 被主联合范围覆盖时不重复查询。Harmony 应用关联
复用原事务选择规则，要求实际命令范围位于该 RS 主周期；按来源缓存紧凑映射，
不复制 Trace 或逐窗口重扫事务。仅已关联阶段参与同帧区间并集，未知阶段不补零；
独立 Fence 批次允许调查，但不据此声明应用责任或实际呈现。普通入口原输出保留。
Python 仅把保存的阶段首因与补充解释接回统一列表，维持影响降序、原条目上限、
准入阈值和窗口统计；契约／迁移／UML 同步，不打开报告、不部署服务。
最终隔离原生构建 87.608s（71 对象命中、2 重编），另此前完整候选为 70 命中、
3 重编；98 项相关回归通过，含 10 项新增实际 ABI 链路／反例与 Linux 类型检查。
一条既有首因精确名称失败仍排除且保留原件，未重生冻结基线。首轮漏注册 vsync
解析模式已修正；另修正测试对 Harmony 原有一周期阈值的错误假设，不改生产阈值。
合成单来源 10 窗口各 3 次，中位数 guest 1.624481s→2.296480s（20→30 范围），
Harmony 0.248427s→1.536338s（10→40 范围）；新增查询执行必要 RS 根因调查，
无 OS 缓存控制、不宣称提速或外推 4000 Trace。完整过程与样本见
`outputs/fence-rs-pipeline-20261019`；内网真实数据与 Linux 整库尚待环境验收。

## 2026-10-19 多帧结论恢复统一输出

用户要求移除按帧展开的独立结论区块。Python 将已保存的多帧首因与原生补充解释
接回既有窗口结论列表，调用既有共用归并契约，最终复用 measured_impact_order 按影响
稳定降序展示、未知置后并映射原首因证据 rank；单帧顺序及所有既有上限／准入阈值
保留。前端删除逐帧区块；不改 C++ 判定、统计、预算或查询，无需新增内核迁移。
契约、模型与类图同步。当前源码匹配已构建原生库，86 项相关检查通过，五组前端
检查通过；含实际原生执行、两帧单列表、混合影响单位、同量稳定顺序及保存结果只读。
保留一条此前已失败的根因精确名称断言并排除本次执行，不重生冻结基线。
验证收据位于 `outputs/fence-unified-conclusions-20261019`；未部署内网、未打开报告。

## 2026-10-19 流水线时间边界的 Linux 类型兼容

内网构建报告 unit_window_submission.cpp:124 的 std::max 模板推导失败。
int64_t 在 Linux LP64 为 long，尾帧时间表达式的 LL 常量把另一实参提升为 long long；
Windows LLP64 下两者相同，因此先前 Windows 构建未发现。改用 I 类型常量，保持
原边界、溢出保护、算法、接口与缓存版本。新增实际源码表达式的 Clang 双目标类型
检查：Linux 旧表达式失败／修复通过，Windows 两者通过；这是无 sysroot 的精简
模板推导检查，不宣称完整 Linux 原生构建。隔离实际库与行为记录保存在
`outputs/fence-pipeline-portability-20261019`，内网仍需重新运行 update.py。
修复后隔离 Windows 原生构建成功（188.528s，72 对象命中、1 重编），实际原生
流水线／内容通路与双目标类型回归共 31 项通过，构建源码摘要核对一致。

## 2026-10-19 线程流水线长帧兜底

用户授权主线程／RenderThread／CompThread 的同帧有效耗时参与长帧调查准入，并要求
相对异常严格超过固定阈值一半。ScopePlanner 保留原 doFrame 固定阈值路线，新增同帧
线程区间并集的绝对阈值和相对周边异常兜底；既有 WindowSubmissionIndex 增加完整任务
与有界周边帧窄查询，复用共用帧号／进程／歧义校验及已有 Buffer 关联，不复制找帧规则。
相对比较至少 3 个可比完整邻帧、1.5 倍中位数且增量至少 2ms，最多每侧4个／1秒。
缺失阶段不补零，不从时间接近拼接 CompThread；同线程重叠范围先合并再查询，并行阶段
只按墙钟并集计算。RenderThread 可在 doFrame 返回后启动，保持同帧唯一性并保留完整
任务端点；超出主帧或独立合成阶段按原预算进入共用根因内核。只有新兜底路线按既有
supported 阶段首因的量化影响选窗口首因，原固定阈值路线与原展示帧边界不变。
这是已声明的业务变化，不重生冻结基线；接口、模型与行为测试同步。过程收据位于
`outputs/fence-pipeline-long-20261019`，仅合成数据，本机候选不替换默认库或重启服务。
最终真实 ABI 候选构建成功：325.656s、72 对象命中、1 重编，源码摘要全部匹配，
库 SHA-256 为 `6559096df8213b92e35ee7f93c2e46bd3a3492712e6c026a7785f976e08f9d9b`。
74 项相关回归通过（含 17 项流水线用例与离线 HTML），三组前端检查通过。排除一条
修改前后均失败的旧首因精确名称断言，原件与冻结输出保留。过程中的缺字段、非法
测试调度 CPU 和独立生产者缺应用帧问题均修正，失败收据保留；最终结论补齐旧 summary。
四帧合成 execute／Python 投影各 5 次，中位数旧库 0.233640s、新库 0.271513s，
新库多一次完整 RenderThread 根因查询；无 OS 缓存控制，不宣称提速或外推 4000 份。
内网真实数据与 Linux 更新尚未验收，完整收据见该目录 `validation.json`。

## 2026-10-19 Fence 多个正确帧却只展示未知

用户内网确认候选帧 ID 正确。合成真实 ABI 复现两 30ms 短帧：原始首因证据不足，但
各帧已保存 Shader 补充取证，报告仅取代表长帧导致这些取证丢失。报告按原候选身份
保留每帧首条和原生补充解释，独立展示，不改窗口根因、统计或把帧内耗时累加为 Fence
责任。另以无 Fence 唤醒边复现显式 TID 提前返回，修复 C++ 入口使其限制候选线程后
仍走原时间回退；普通窗口语义不变。这是额外已复现入口缺陷，不当作现场唯一解释。
隔离构建与前后行为记录见 `outputs/fence-time-real-input-20261019`，内网真实数据未验收。
用户进一步确认所有应用帧均不超过 33ms，故主修复落在多短帧证据投影，而非扩大找帧。
原生构建 152.204s（72 对象命中、1 重编），新增显式 TID 回归修前 4 失败、修后全通过。
45 项相关检查通过；其中 5 项 HTML 检查最初因本机 Anaconda 的 Jinja 2 缺接口失败，
换用项目 Jinja 3.1.6 后通过。另有一条既有首因精确名称断言修改前后均失败，原件保留，
不重生冻结输出。前端逐帧证据／建议／Trace 渲染检查通过；合成两 30ms 帧离线报告保留
原未知窗口首因、两个逐帧 Shader 证据及一个窗口统计，原生构建来源摘要核对一致。

## 2026-10-19 无基线帧对应算法标识兼容

内网报告 `incompatible frame correspondence algorithms across units`。
仓库 HEAD 的 `plan_frame_matches` 在无基线分支输出 `dual_route_frame_correspondence/1`，
空目标和常规分支输出 `exact_operation_frame_correspondence/3`，混合归并被正确拒绝。
当前未提交实现已经统一该分支标识；不放宽 global reducer、不把旧资产直接改标签。
本次新增真实原生 ABI 的混合单元回归，以及独立内网最小补丁；无 Python 规则替代。
补丁只改无基线分支的标签，不改配对、优先级、预算、缓存身份或算法参数，不更新冻结基线。
构建／执行结果另存 `outputs/frame-correspondence-compatibility-20261019`；内网环境未执行。
当前隔离库实际构建完成（73 个生产对象，70 命中／3 重编，239.03s），22 项原生帧匹配
回归通过；新增 4 项真实 execute/save/reduce 回归通过，覆盖混合正倒序及旧／未知标签拒绝。
新测试首轮因 pytest 临时目录 ACL 无法执行，随后两轮发现新断言误含已按契约移至资产的
可选审计字段，精确修正断言后 4 项通过；原失败收据保留，不更改生产归并或冻结输出。
详情见 validation.json；默认库与服务未替换，不能据此宣称内网已修复。

## 2026-10-19 启动首帧报告观测修正

239c139d 保存的首帧提交端点存在，但缺桌面送显边界使时间轴顶部首帧卡片显示未观测。
报告投影改为显示独立首帧端点及自启动开始的时间原点；响应／完成保留缺证据原因。
职责属于 Python 报告投影和前端，不扩充原生取证或改变阶段统计。保存结果摘要保持原样；
新增行为测试覆盖各已支持端点、未知端点和原有分阶段口径，前端测试核对起点说明及原因。
验收：48 个唯一报告行为用例、20 个架构检查及前端证据测试通过。直接从原保存结果
生成 239c139d 报告，首帧提交 675.139ms；原结果 SHA256 保持不变。旧 HTML 已备份，
按原报告前像与登记摘要比较后替换 HTML，并在事务中更新该报告资产摘要；未重新分析。
修复和发布收据见 `outputs/startup-phase-status-20261019/verification.json` 与 `publication.json`。

## 2026-10-19 既有报告证据归位与结论聚焦缩略图

根因页由单纯计数补为已有分组的代表样本、具体对象、保存影响、逐机制五态检查与
明确缺口；应用、用例和操作页只展示明确归属于该范围的证据。取消独立“核心证据”页，
批次级历史/完整度在根因页折叠标明范围；概览只撤去双侧基础测量，其余设计不变。
帧页不再展示双侧工作测量和泛化建议，仅呈现原生已具备实施条件且有位置/变更/验证
的简短建议。保存字段、原首根因、顺序和统计未改。

缩略图只保留已保存结论/选帧/启动阶段证据点位、相关真实唤醒及其线程，保留线程的
已有完整调度状态；不把上下文未绘制当作已排除，不改原始预览或分析取证范围。
仍按实际事件绑定箭头端点。独立审查发现的重复成员详情缺失、启动范围丢失均已修复，
详细证据另用有界视图，不扩充统计摘要；没有恢复旧Python分析、修改C++或缓存版本。

实际保存76795的3445原生结果经报告重投影，与本任务精确前像两个报告模块的同一冷
投影对照，overview/frame/progressive/comparison逐值不变；原分析两文件SHA未改。
禁止新调查和Trace恢复读取的探针通过。4096条合成元数据仅测新增投影：约0.21s、
tracemalloc峰值5,835,666 B，非原生USS/真实4000份吞吐。报告专项63通过/3项既有失败，
三项均由独审用精确旧wheel资产复现；9组Node行为、3语法及改动文件diff检查通过。
证据在 `outputs/root-cause-report-20261019/`。独审最终accepted/stopped，59文件与24源
SHA实际核符；官方wheel构建及新venv隔离安装渲染通过，无源码fallback，收据记唯一台账。
未重启服务、自动打开报告或覆盖历史报告，不宣称本轮全仓或人工业务视觉验收通过。

## 2026-10-19 普通帧的 PresentFence 批次关联

641508 的 content_submission_summaries 报“0 帧已关联 PresentFence 合成批次”，但同一 Trace
用 Fence 窗口模式能把 19050 的 .858271 提交接到批次 475876／PresentFence_0 350347。原因是
普通帧入口 `ContentPathIndex::observe` 只统计提交、从不执行 Fence 反查；`present_fence`
仅在 `reverse_fence` 写入，所以该计数在普通帧下恒为零，容易被读成“没有呈现”。

现把 `reverse_fence` 的单 fence 反查链提取为 `link_wait`，Fence 窗口与普通帧共用。`observe`
对范围内每个唯一 PresentFence wait 调用它，仅当 producer 函数身份（tid、start_ns、end_ns）
与已观测提交完全一致时把批次写回该 path；每范围最多 64 个 fence，同一提交保留最早批次。
`presentation_claim` 仍为 false、`visual_jank_disposition` 仍为 unresolved、提交数与根因不变；
Fence 窗口的 wait 选择、诊断原因和返回顺序保持原样，无新 ABI、配置或缓存格式。

真实 donghu 的 641508：submitted 4 → fence_linked 3（350347／350348／350350；第 4 条 .958530
的 350351 在 128 ms 窗口结束后 7.7 ms，仍不计入），线程名保持 VOutle2-V15。新增普通帧带
Fence 的行为测试在旧库得 0、新库得 1；内容路径 12 项通过。27 个相关测试文件新旧库同为
既有 10 项失败（`test_native_fence_time_fallback` 在旧库同样失败），无新增。候选 cc8e10df…
（含跨窗口起点回调的 lower 修正）经 O3/Werror 增量构建；A/B 重复测量中 6 个 fence 的关联
成本与旧库差异低于噪声（中位 1.64 s vs 1.66 s，含解析和既有调查），并受每范围 64 个
fence 上限约束。默认 `build/perfsage_vnext.dll` 已发布为 ab4314fc…（增量 73 对象），
原库改名保留；本机 workbench 服务仍映射旧映像，重启后才使用新库。

## 2026-10-19 Unified76795 preview and text scheduler-name deployment

- Current143 native sources unified in fresh isolated O3/Werror build; original16smokes plus scoped author/independent native, recovery and saved-report checks passed. Python only projects saved preview facts. Physical evidence in sole ledger.
- Same-input real controller76795:22.463s, sampled peakUSS218714112B.31proof endpoints and Cookie Running/Runnable/Sleep/Unknown restored; causal state/count/impact/budget preserved. Old067a15.898s/209002496B versus new includes uncontrolled cache/concurrency conditions, not a performance claim.
- Explicitly authorized local8765 now loads3445b83d; health/process/config/task retention checks passed. Rerun for new thumbnail; old reports unchanged. Existing explanation-accounting failure retained, frozen baseline unchanged. Linux/fullrepo-this-round/4000Trace and human business/visual acceptance not claimed.


## 2026-10-19 文本 ftrace 线程名以调度 comm 为准

641508 报告把 SurfaceView 生产者写成 Reade2-V17，而同一 TID 19050 的 sched_switch／wakeup
comm 全是 VOutle2-V15；行首名称表对容器线程还会给出 ttmp-idle 占位（donghu 中 321 个有
调度 comm 的 TID 里 33 个与行首名不一致）。原文本事实每行用行首 comm 覆盖、收尾再以行首
表覆盖，最终名字取决于该 TID 最后一次出现，报告名可与查看器显示矛盾，且随窗口截断漂移。

现在 `build_text_facts` 启用 `scheduler_comm_priority`：同 TID 的 prev_comm／next_comm／wakeup comm
一旦观测即固定，后续行首名与行首表不再覆盖；无调度记录的线程仍回退行首名。字段解析改用
下一个 pid 键分隔 comm，保留含空格名称（如 Acquire Fence）。SYS 与官方 Streamer 路径、
事实 ABI 和存储格式不变；解析代次 5→6 使旧 facts 不复用。身份、统计口径、首条根因、
内容路径门槛和呈现边界均不变，只有显示名发生变化，属于有意的输出变化。

真实 donghu.ftrace 重放：19050 从 Reade2-V17 变为 VOutle2-V15，producer_tid、4 次提交、
unresolved 状态不变（该轮 0 条 Fence 关联已由上方普通帧批次关联条目更新为 3）；
新增参数化行为测试在旧库上复现 Reade2-V17，
新库上 VOutle2-V15 与含空格 comm 均通过。内容路径 11 项、相关原生 63 项通过；唯一失败
`test_native_fence_time_fallback` 期望 shader_compile 实得 Shader 编译合成帧，在旧库上同样
失败，与本轮无关。23 个含调度 comm 的测试文件中，新旧库均为同一 10 项既有失败，无新增。
解析代次固定值的恢复验收测试仍绑定历史候选，未替换收据；`PERFSAGE_NATIVE_LIBRARY`
指向新库时按其设计报错。默认 build/perfsage_vnext.dll 已发布为 e9a9153f…（增量 73 对象），
原库改名保留；本机 workbench 服务仍映射旧映像，重启后才使用新库。

## 2026-10-19 Trace 缩略图的真实调度与事件锚点

76795 的显示缺口来自两层：C++ 预览原来只携带主／渲染线程，报告层为依赖线程显示的
等待关系不等于完整调度轨道；箭头没有事件引用，渲染器退回线程标题坐标，且普通 Sleep
证据边框被隐藏。180 状态抽样还漏了两处已知等待末端。现复用已有事实索引，为已保存
唤醒证明的端点线程补同窗口的真实状态，优先保留事件锚点，未知和截断明确披露。

展示层按真实唤醒时间和正确事件类型／线程定位，不能将裁剪图边末端、普通函数或未知
状态当作已知阻塞结束点；完整状态保持上下文，彩框只标记原生贡献区间的交集。
组合窗口和启动裁剪同步变换标记范围。仅改变事实展示，无新 Python 求解路径、ABI、
结论、计数、分析优先级、预算或缓存版本；跨层可选字段见架构契约，未新增 UML 类。

原生仅修改 `unit_investigation.cpp`。首构建遗漏浅层调用接缝的失败保留；修订后又发现
DFS 顺序挤占 64 条展示额度，R4 在相同上限内按深度稳定取边，保留直接关系优先和同级
原顺序。新库 `067adaed…` 实际 O3/Werror、原 16 冒烟和 5 组生产 TU 边界通过。
真实两源重放恢复 31 个主要唤醒证明且目标末端均可定位；CookieMonsterCl 显示
Running／Runnable／Sleep／Unknown，原 26.209ms 解释及统计不变。128ms 显示窗中
13.002ms 未知不是 Sleep；缩略图仍是有界采样，不声明完整显示全部状态。

报告独占 8 项 Python 检查及相关 Node 套件通过。既有报告计数测试期望 2 实得 1，已用
本轮前精确字节前像复现，保持失败和原预期，不靠冻结基线更新消除。独立验收、成本、
制品和部署状态以原 A00 台账及 `outputs/preview-76795-20261019/` 收据为准。

## 2026-10-19 小锁与无函数线程的 Sleep 调查修复

本轮直接修复既有 C++ 决策与事实查询注册：低于当前范围 10% 门槛的小 Java 锁保留证据，
但不再截断有效唤醒子链；无函数点位的线程复用原生空函数索引继续查询调度状态。
显著锁和 joint 优先级、未知、半开范围、共享预算、取消与循环保护不变，未新增 ABI、
缓存版本或 Python 求解分支。只修改两处原生文件，保留其余在途后像。

新隔离库 `5b84403e…` 经 O3/Werror 增量构建与既有 16 项冒烟；独立 13 项决策边界、
5 项真实 CABI／保存／报告和原 7 项依赖冒烟已实际执行通过。原 e812fe5f 输入重放中，
76795 的 128ms 范围和原调度计数不变，57us 锁证据保留，新增 Sleep 依赖影响 26.209ms，
缺状态分支仍未知。新增实际调查有耗时和输出增长，不宣称性能收益；详见原 A00 台账、
`outputs/sleep-76795-20261019/` 的作者与独立验收证据。默认库和部署状态以 A00 交接为准。

## 2026-10-18 G00五条核心主线核准

A00核对当前源码/在途所有权，将45项实施、32个初始研究和8个独立审查登记于原台账；
固定丢帧/启动慢/响应慢目标，P4及外围任务不作前置。V02–V05独立接续、RS2原写权保留，
响应范围、跨范围机会、知识查询和助手执行新增合同明确为待实施，未改产品代码/缓存/ABI。
协调依赖/所有权和7个负例通过，原A00套件9 passed，146类三视图校验通过；
历史成果和冻结基线保留。完整变更、命令、环境失败及未决接口见[A00 G00交接](agent-tasks/sprint-20261018/A00-handoff.md#g00五条核心主线核准)。

## 2026-10-18 A00 开发契约与事务台账

用户指定 A00。先快照公共文档及在途源码 hash、核对 git status；不覆盖现有 OA/BR/RS2、
报告或原生修改。新增本周唯一台账、IO 冻结、集成检查、引用核对和只读审计，明确
jobs 事务权威与 runtime 未接管、候选/可实施/实施/收益验证的独立语义。
A12 业务观测输入只冻结合同，尚无实现；目标 UML 明确设计状态，不冒充可运行功能。
旧 README 的退役迁移链接与 oracle 默认保留说法修正；历史段落保留但不再授权旧路径。

本轮仅文档/协调工具与独立测试，不改分析代码、ABI、缓存版本、冻结样本或生产库；
未部署、重启、删除用户数据。实际检查结果及限制见 [A00交接](agent-tasks/sprint-20261018/A00-handoff.md)，
本周其它模块的交付只在收到实际 handoff 和证据后更新，不能用本记录代替 A01/A16 验收。

## 2026-10-17 Buffer实际代次与二级归还方案 BR1

复核固定OH Acquire／Release及Fence源码，纠正“GPU必须完成后才能归还”的泛化限制：
可以携带覆盖下游使用的未就绪release Fence归还。BufferDependencyIndex追加独立代次／
释放前有界调用事实，旧等待packet不变；原生OptimizationEvidence复用源码完整性核验，
委托窄的纯计算BufferReleaseSolution核对动态调用、源码审查的资源／效果合同及三语句
变换。仅交换独立工作和Release，Buffer／Fence表达式不变，无Python求解或新增根因ID。
既有依赖范围、预算及原第一根因／统计保持，未知与不支持的接口不晋升。
所有修改后集中构建，62模块／12组smoke、254项实际ABI与报告、20项架构、6组JS检查
通过；18场景同源及上一版严格对照、2份真实窗口对照通过。18个合成小单元中位数合计
较上版增加约282ms，不宣称零开销；真实二级收益尚未验证。具体收据及外部合同信任边界见
[BR1记录](native-buffer-release-solution.md)；未部署或实施业务补丁。

## 2026-10-17 已有候选的二级证据准入 OA2

新增窄的C++ OptimizationEvidence负责外部事实和不可变源码快照核验，advisor只组合
已有机制与证据结果；未新增根因规则注册表或Python决策。捕获／额外GPU同步两种已有
候选在完整外部事实下可输出启用者实际位置、精确变换、生效／恢复和验证，缺失仍一级。
设备映射与运行合同由采集方担保，源码字节由原生核验，不冒充独立设备证明。可选源码
缺失不让核心分析失败，取消保持；读取／缓存有界，不序列化原始Trace。

集中验证暴露Fence的guest缺少Android平台归一，补齐guest／zhuoyitong公共映射，普通帧、
Fence、启动继续共用规则。启动样例不足门槛按实际裁切修正样例，未改取证或10%门槛。
61模块及12组smoke、232项实际ABI／报告、20项架构和6组JS检查通过；13场景同源禁用
advisor对照及2份真实窗口对照的原首根因、既有解释、预算和统计相等。13个合成小场景
中位数合计增加约124.5ms，不能宣称免费或外推吞吐。首轮构建清理失败及测试失败记录
保留，未削弱门禁。未实施业务补丁或部署，验收与下一批具体证据缺口见
[实施记录](native-optimization-advice.md)。

## 2026-10-17 卓易通／AOSP优化方案候选 OA1

复用原生已准入诊断和现有有界事实，20种经公开源码／文档核对的改法统一由
`unit_optimization_advisor`消费`unit_optimization_knowledge`，普通帧、Fence、启动与归并
共用；Python和报告仅投影。根因不重新识别、不新增事实查询或预算，不改变原第一条
根因和统计。配方知识与准入职责分开，不为每种模式新增策略类或运行配置。
特定点位必须来自诊断责任线程，同队列释放必须属于实际生产者，不能借其他线程证明。

全部修改后集中构建，12组smoke和197项实际ABI／报告测试通过；7场景同源禁用模块对照、
两份现有真实Trace窗口对照通过。6组JS验证通过。7个合成小场景中位数合计新增约50ms，
不宣称无性能开销。没有真实业务语义／修改位置证据时保持一级和有条件的具体方案候选，
没有自动晋升最终二级方案；未部署、未修改冻结输出。完整验收及剩余项见
[原生优化记录](native-optimization-advice.md)。

## 2026-10-17 Fence 时间回退、参与线程结论与占位归并

用户反馈内部重编译重启后仍全部“原因未明确”，不能以本地未部署解释该反馈。已通过完整
原生路径复现两处真实遗漏：关联 RenderThread 的已支持结论只保留为嵌套 thread_evidence；
接出后又被同机制的未知占位首条吞并。共用原生补充投影消费现有有界 frame_components，
不复制 Trace、不重开查询或预算，保留原主线程首条对象和责任分区。ConclusionMerge ABI 4
借用标题数组，由 C++ 唯一占位分类阻止占位结论拥有确定结论的归并组；具体首根因的
原去重和影响计量不变。Python 仅编码字段和投影，不实现另一套根因或归并规则。

Fence 有真实可分析应用帧关联时优先采用关联，Buffer 后续关联命中时移除尚未查询的其他
时间候选；没有可分析应用帧则保留初版三周期回看和半开时间匹配。时间回退来源和断点
明确保存，未提升为送显证明。窗口报告补回代表帧次要结论、原生补充结论和未准入证据；
impact_duration_ns 缺失时兼容毫秒，非有限／缺失值保持未知，修复报告 KeyError。

最终集中回归 **268 项通过（27.09 秒）**、**12 组原生烟测通过**，4 组前端检查通过，
128 类 UML 校验通过，未更新冻结基线。正向报告断言明确显示 shader_compile高负载及
67.00 ms，且时间回退说明可见。显式同源测试对照库验证完整原始 primary／hypotheses、
调度状态、责任区间、检测指标和帧计数相同，只接出既有 RT 支持结论；这不是增加根因支持。

真实 2ba27644 完整原生执行约 1.73 秒，报告保留 641508／641527、时间回退和独立生产者；
原结果／报告摘要未变。仅该有界样本，不代表吞吐或内部数据准确率。内部 Trace 无法提供，
尚未对其实际私有样本验收，不能宣称所有未确认场景均有确定根因。模板 HTML／CSS／JS
未因本轮修改；无部署、服务重启或自动打开报告。

候选库 `outputs/fence-time-fallback-20261017/perfsage.dll`，SHA256
`9c7ab0086849e96863ae208990d72b94b30b278951489e45f346a6da5be53390`，116 个原生构建输入
摘要与工作区一致。并行优化建议修改曾触发构建一致性拒绝，未绕过门禁；12 组烟测成功
之后发生临时测试 exe 文件占用清理错误，再以相同生产对象完成干净链接和构建收据，
源码／产物摘要重新核验。pytest 退出 0，历史 pytest-3278 清理 ACL 告警仍保留，未删除该目录。
代码、库需同步更新（归并 ABI 4，整单元 ABI 1 不变）；原解析缓存不变，没有旧 ABI 静默回退。
验证收据及前后对照位于上述 outputs 目录。

## 2026-10-17 帧根因与报告链路统一验收

原生共用 marker 分类排除 AOSP 帧封套作为具体负载根因，保留原调用和计量。Sleep 贡献
线程使用原有剩余额度和精确范围调用同一帧内核，复用已有结果；与 BufferDependencyIndex
组合后只在最终归并点追加阻塞证据，不重复建图或开启新预算。资源身份、唤醒贡献和送显
仍分开。Python 只修复原生匹配身份、保存资产、原生未准入证据及窗口预览投影。

集中验收 211 项通过（56.24 秒）、11 组原生烟测和 7 组前端检查通过；126 类 UML 校验
通过。未重生成冻结基线。pytest 退出码为 0，退出清理仍遇到历史 pytest-3278 目录 ACL
告警，未删除该目录。候选库 SHA256 为
`3387db20647472e824ca8a0a45e1786d72821b3a71bfb0729e331877ad73c260`，112 个构建输入
摘要与工作区一致；收据位于 `outputs/frame-chain-report-fix-20261017/`。

真实 59949604 的 5 个原生配对全部进入保存报告（4 异常基线、1 正常基线），检测指标及
21 份 finding 的原调度／责任区间保持一致。154039323 的 Buffer 等待并集 5.466 ms，低于
5.8346 ms 原门槛，只作原结论详情中的未准入证据；追到 hwservicemanage 613 的 Runnable
调度延迟，另两条贡献线程根因仍不足，不能宣称同队列资源持有者或 GPU 延迟已确认。

真实 2ba27644 显示应用帧 641508／641527、实际范围 13762937.471～13762983.005 ms，
Reade2-V17 19050 的提交时间片可见，原生身份门禁接通 1 个生产者。原有图形渲染器实际
检查通过；范围使用原有 milestones 绘制，不换 HTML／CSS／JS 模板。批次关联不升级为
逐 Buffer 及时送显。两次最终原生调用约 143.938／3.918 秒，仅有界样本，不代表批量吞吐。
原任务报告及结果摘要未变化；未部署、未重启服务、未自动打开报告。

## 2026-10-17 Buffer 背压公共链路

BufferDependencyIndex 仅索引源内资源点位并关联现有预算图；buffer_dependency_explanations
独立消费证据、沿既有结论 ID 和贡献准入生成补充解释。UnitQueryPort 装配 Source 生命周期，
不新增全局服务或 Python 求解。无生产调用等待候选时不创建资源索引；有候选时只保存引用。
根因仍由公共 Frame／Dependency 内核产生，释放者子结论只引用，不与父等待叠加。
接口、验证和真实设备边界见 [专项记录](native-buffer-backpressure.md)。

## 2026-10-17 清理后的引用门禁与仓库文件收敛

补齐未定义全局名检查的定义集合，避免把仅被引用的名字误算为已定义；新增真实包导入、
函数内延迟导入、模块属性及子进程模块入口门禁。空 Trace 和共享目录行为测试移除对
已退役解析器的补丁，记录实际原生调用，保留无效输入提示和免重复读文件的断言。
首轮入口回归 342 passed、2 skipped（未安装可选 temporalio）；一次基准临时目录父目录
未创建导致的 setup errors 单独保留，补建父目录后整组重跑通过，不修改业务断言。

进一步删除无生产依赖的旧帧行为索引、动态名处理、候选分桶和操作采样五个 Python
模块及其专属旧 API 测试；保留原生操作覆盖、帧匹配和分组验收。移除旧 Provider 测试、
已失效 CLI 测试和无用测试空壳，保留被其他测试引用的夹具模块。三份早期解析／交接
文档已被当前架构、原生构建和事件登记文档替代；不再指导运行已删除的 Python 回退。
早期 CMake 构建漏完整单元，且不在当前构建、部署或文档调用链，现退役该第二构建入口，
不建立另一套源文件清单；删除误入库的 clang_wrapper.obj，并忽略后续对象产物。

快照及逐文件摘要：outputs/repository-architecture-cleanup-20261017/。
P5/P6、runtime、lifecycle 原生绑定及冻结基线保留；其他 Agent 在途 C++ 源码未改。
最终相关回归按用例身份合并为 394 passed、2 skipped（可选 temporalio），无剩余失败；
初次打包检查发现其他 Agent 新增 unit_buffer_dependencies.cpp/.h 未进入 wheel，已补齐
打包声明后原检查通过，未改变或忽略断言。全仓 3337 项收集通过，不冒充全仓执行全绿。
新 wheel 安装后 263 模块导入、旧入口不存在及实际原生任务 completed 验证通过。
16 份冻结输出、23 份 Luna 研究原件摘要不变，git diff --check 通过。29 个文件删除，
包括 5 个 Python 模块、19 个旧测试／空壳、3 份过时文档及两份冗余构建文件。
两份当前研究任务的输入清单改指现有原生源码，研究原件和已审知识未改写。
最终回归与库存报告在同目录记录，固定 DLL 验证不代表其他在途 C++ 已构建；未重启服务。

## 2026-10-17 3f0322f6 启动部分完成与原模板恢复

任务 job-732a25d76f5f49bcba7a79653f0322f6 原生执行已成功、启动范围调度测量完整，
但 single_dataset 仍进入差值完整性检查，产生 comparison_measurement_or_state_deltas_incomplete，
最终启动状态 PARTIAL。C++ unit_investigation 跳过不适用的单组比较检查，真实缺口仍保留。
独立 startup_native_report 曾绕开旧报告并直接序列化底层证据，造成内容和格式变化；
现改为窄数据适配，复用原 startup_report 三页模板，不重建 HTML/CSS、导航、时序或根因面板。
原模板函数 AST 与 HEAD 对照相同；仅入口分流和已知首帧缺响应时的自启动开始计量显示调整。
不调用旧 Python 启动计算；已确定主结论及补充结论按保存结果投影，不显示原始证据 JSON。
无阶段贡献归属时保留整段取证标签和一次影响量，不把整体贡献按阶段分摊或重复计入。

内核追加 report_measurements 及 cohort 的 report_metrics/report_types，保持既有阶段统计；
按去重启动身份单遍收集，Python 按来源＋原始观测身份索引映射，不增加样本两两搜索。
同步接口契约、权威 UML 与 04-kernel 派生图；ABI/schema 名称不变，冻结基线不重生成。

独立候选 outputs/startup-report-contract-fix-20261017/perfsage.dll 构建 260.681 s，
10 组原生 smoke 通过。最终 9 个相关模块 157 项通过，2 项 Node 导航／结论展示检查通过。
初轮新用例只补主线程调度，因渲染线程确实缺测而保持 PARTIAL；补齐合成夹具的渲染线程
调度后验证 PASS，同时无调度夹具仍 PARTIAL，未放宽真实覆盖校验。pytest 退出存在既有
历史临时目录 ACL 清理警告，未影响测试通过；未清理该目录。
真实任务输入在独立目录通过实际生产 ABI 重验，原生 58.426 s、PASS／investigation complete；
原首条 function/mechanism/status/impact_duration_ns/impact_threshold_ns/function_detail、
原阶段及 stage_statistics 对照完全一致。报告使用原模板，原支持影响仍为 133715627 ns。
保存结果禁止 native execute/reduce 与旧求解器的只读渲染为 1.776 s、614997 字节；
4000 条合成保存观测适配为 0.549 s、记录和影响量不丢。不是全量 Trace 吞吐验收，
真实验证与回归并发，不能与原日志 native 35.476 s 直接作性能对比。
历史 result/analysis JSON 与两份 HTML 哈希未变，未改服务数据库、未部署或重启服务。

## 2026-10-17 结论双层展示与重复低频证据修复

结论主展示恢复标题＋证据解释，删除新增的独立调度状态、影响／门槛行，保存字段继续保留。
报告投影读取已有 native_frame_work_facts 原始调用，不再误用 grouped functions 作为
主结论调用来源；按既有半开责任区间裁剪，空事实不伪造证据，也不重新解析 Trace。
归并仍由共用 C++ decision_projection 决策，同调用的低频调查合并补充证据而不提升为
新的根因类别。保留首条名称、ID、顺序和影响计量，其他调用、线程、独立因果机制不删。

独立候选库 outputs/conclusion-display-fix-20261017/perfsage.dll 完成实际生产构建，
10 组原生 smoke 通过；6 个 Python 模块 85 项通过，3 项 Node 展示／身份／排序检查通过。
首次回归误在候选 DLL 发布前启动，报库不存在；构建完成后完整重跑通过，不以首次结果验收。
pytest 退出存在既有历史临时目录 ACL 清理警告，不影响本轮通过结果，未清理该目录。
保存任务 36748400 只读回放，禁止 native_unit.execute：两帧分别保留 measure 一条、
layout 加 image_decode 两条；首条影响仍为 73085000／53071000 ns，历史频度证据保留。
原分析、解释资产及两个 HTML 的哈希未变。未部署、未重启、未覆盖历史报告或冻结基线。
同机 5 轮各 2000 次双行归并的 Python→实际原生链路中位耗时，原部署库 447.804 ms、
候选库 436.673 ms；此为窄路径检查，不代表整体 Trace 性能结论。

## 2026-10-17 统一构建部署并重启本机服务

按用户本次明确授权，以当前原生源码重新统一构建并部署，不沿用旧 R11 或前次
只包含部分变更的候选库。此前 Slice.running 漏初始化的 IRQ 分支已显式补空集合，
本次不关闭 Werror、不更改根因规则、不覆盖其他未提交修改。

完整 Clang C++17／O3／Werror 构建成功，10 组实际生产对象原生 smoke 全部通过；
12 个字段解析／来源／续查／补充结论／窗口报告／工作台入口模块集中回归
210 passed、0 failed（194.30 s），JUnit 收据为
outputs/unified-service-deploy-20261017/deployment-validation.xml。
首次测试命令引用了当前已不存在的 test_native_frame_work_explanations.py，未执行测试；
核对当前测试目录后运行上述 12 模块，不将零执行收据作为验收通过。
pytest 退出仍提示旧系统临时目录 pytest-3278 的 WinError 5，未删除该目录，测试退出码为 0。

部署库 outputs/unified-service-deploy-20261017/perfsage.dll，SHA-256 为
5df63b89e4f4a595c748839086f9fdfd17ea75860748a282daf15d53203e0e27。
构建及切换后分别核对源码／头文件摘要一致，原生 ABI 实际加载身份也与产物一致。
两个 PERFSAGE_*_LIBRARY 环境变量均切换至新库；保留原部署参数、工作目录、数据库、
私人配置和旧 R11 文件用于回滚，不修改项目默认构建库或 OS 开机启动设置。

停止旧父进程后，旧子进程同步退出，重启脚本首次身份复核中止；确认 8765 已无
监听者后重新启动成功。实际监听 PID 77364，核对进程环境及 memory_maps 均指向
新 DLL；健康状态 ok，release=da319b91d8ded5421d315a0e，主页正常。
完整本机部署收据为 outputs/unified-service-deploy-20261017/deployment-receipt.json。
本次是 Windows 本机服务部署，不声称 Linux 构建或远程部署已经验收。
未自动打开报告、覆盖历史结果或重跑任务；5de632f3 仍为 failed、attempt=1，交由用户手动验证。

## 2026-10-17 卓易通 RS 关联续补

沿 ContentPathIndex 既有组合点接入队列成功消费、DoFlush 和硬件 CommitLayers 上下文；
不复制窗口／普通帧根因策略，不以线程名限定点位角色。Binder 链取消样机固定跳数，
保留完整服务、取消与循环约束。原生规划输出断点诊断，不在 Python 重建关联或把缺失判正常。
样例、源码、剩余资源等待与输出身份边界见 [专项记录](native-guest-rs-link-audit.md)。

## 2026-10-17 AOSP 16 P1 源码工作解释

真实点位视图不承担取证／决策；共用补充生产器按机制、责任线程聚合实际 CPU 或阻塞，
继续使用既有门槛、归并和三入口保存边界。没有复制普通帧／Fence／启动的规则；
建议复用 code_guidance/code_provenance 字段，不在 Python 重建证据或修改首条。
删除 P0 调查模块对点位头的无用 include，避免后续语义视图修改无谓触发大型调查模块重编译。
可选合成标志与计时／目标验证分离，缺列或损坏不会转为确定性正常，也不丢弃有效 Timeline。
集中构建和 10 组原生烟测、170 项相关回归通过。修复集中验证发现的真实 native 解码
拼写被旧后缀按墙钟再次归因问题，统一由 typed Running 选择器计量；未改原首条。
对照原始根因完整对象和统计账本一致，未测真实未知率或批量吞吐。详见
[P1 源码与实施记录](architecture-v1/aosp16-p1-mechanisms.md)。

## 2026-10-17 旧主控与独立分析入口清理

经用户确认，仅保留控制台产品入口，删除早期 Provider V2 主控、主动诊断／方案挖掘、独立分析 CLI 及已替换的 Python 分析路径。按最新架构保留运行编排和 P5/P6 研究、知识演进、验收、审批及发布能力，不能以控制台未可达为唯一删除依据。

退役接口的测试与文档同步清理，保留当前行为验证及冻结基线原件。修复 engine 创建运行时遗留的 `trace_pipeline_module`、`native_trace` 未定义引用，将原有配置校验原样提取到窄输入模块；原子持久化的重试日志与时间依赖同步补齐。

四组 Luna 研究移至 `docs/research/luna/`，原始文件内容不变，外部索引同步。update 增加明确清单的退役代码归档，解决压缩包覆盖不能删除旧源码的问题；不扫描或删除运行数据。

本轮使用固定原生构建进行回归。其他 Agent 的 C++ 改动仍在途，不能将该固定库的测试结果描述为最新 C++ 源码已通过构建验收。快照与验收记录位于 `outputs/console-only-retirement-20261017/`。

## 2026-10-17 AOSP 16 P0 共用内核修复

点位语义集中在 aosp_markers.h；范围调查与根因选择分离。复用 ScopeQueryPort 和
investigate_scopes_impl 调查帧前／唯一 RT 尾部，不复制 IO、调度或锁规则。首条根因和责任
时间保持原范围，额外证据独立标记并共用根因 ID；startup 复用同补充生产器。新增测试集中在
test_aosp16_native_p0.py，修改后统一构建和验证，不更新冻结基线或私人配置。
集中验收：C++ 构建、10 组原生烟测、111 项相关回归通过。合成样例新旧指标和首条原字段／
既有证据一致，新增 thread_evidence 单列；真实设备未知率与批量吞吐未验证，详见
[P0 记录](architecture-v1/aosp16-drawing-source-study.md#9-p0-实施与集中验收)。

## 2026-10-17 内容提交改为范围补充结论

按用户要求移除前端独立“内容更新通路”区域，不再逐提交重复展示路径名称。
ContentPathIndex 的提交事实查询与 `summarize_content_submissions` 统计投影分离；
普通雷达和 Fence 的实际 C++ 调用链均发布 `content_submission_summaries`，Python
只追加保存的结论到 analysis_results 末尾。标题保留实际线程和路径，范围提交数、
PresentFence 批次关联数放在详情；原始首根因、顺序和故障影响统计不变。
相同回调内多次 Buffer 提交分别计数，正反向别名按提交调用去重；保留半开范围和取消。
契约、迁移记录、UML 权威模型及 04-kernel 的 PlantUML／DOT／SVG 已同步。

本次没有完成正向“未丢帧”分类：现有 queue／seq／RS 批次关联不能证明逐 Buffer
及时呈现和完整目标覆盖，输出仍为 presentation_claim=false、unresolved。
不能把等待 PresentFence 返回或一次送显直接改写为未丢帧；此项保持明确未完成，
不在报告层增加规则或伪造已呈现收据。内部样本未提供，未声称真实内部数据已验收。

全部实现和用例完成后集中验收：完整 Clang C++17／O3／Werror 构建成功，57 个生产
对象及 10 个 smoke 对象共 67 个，10 组原生 smoke 通过。候选库为
outputs/content-submission-summary-20261017/perfsage.dll，SHA-256 为
dc591def416911aedf267faf85809cda39b705bdefc9b3fface6ea44117634e1；核对构建后
全部原生源码／头文件摘要未变化，未切换服务使用的库。

七个生产 ABI／窗口／报告模块集中回归最终 120 passed、3 failed（35.29 s）。
三项均在旧 Python window solver 注入入口即被已退役边界拒绝，与前次记录相同，
未修改旧断言或重新生成冻结输出。新增 Fence 用例最初跳过发布预览转换导致 start_ms
缺失，修正为通过生产 mode_result 发布链后完整复测通过，不改变业务实现掩盖问题。
前端脚本语法检查、UML 模型及单视图生成、差异空白检查通过。pytest 退出清理旧的
系统临时目录 pytest-3278 仍出现 WinError 5，保留环境问题，不删除该目录。

小合成样本的旧／新库调用耗时参考：guest Fence 1.04／0.46 s，OH 0.18／0.20 s，
OpenHarmony 0.19／0.21 s；每项仅单次，旧库测量还与构建重叠，不据此宣称优化收益
或显著回退，也不是 4000 Trace／大范围吞吐验收。未打开报告、重跑真实任务、
覆盖历史报告或重启／部署服务；旧结果不在 Python 补算统计，统一部署新库并重跑后生效。

## 2026-10-17 窗口报告漏投影原生首结论（05759da8）

`window_report` 原先只识别旧 `frame/hypothesis/evidence_status` 明细，原生扁平
finding 的 `primary_conclusion` 和已保存调度结果未进入窗口帧卡。本次仅修复 Python
发布适配：按原生代表帧的 thread_id、start_ns、end_ns 精确关联保存明细，原样投影
首结论和 result，不重新调查、不计算影响量、不选取另一帧的 supported 结论。
旧明细兼容、原生窗口结论优先、执行失败及短帧门禁保持；帧结论不能确证 Fence gap。
未变更跨语言接口、内核规则、UML 类关系、预算或缓存版本。

代码与用例全部完成后集中验证：保存结果投影用例 20/20 通过；扩展四模块回归
56 通过、5 失败。将报告模块在测试进程内替换为 HEAD 修改前源码后，同一 5 项仍失败：
3 项依赖已退役的 Python window solver 注入，另 2 项为 Sleep 诊断文本／优先级反转
分析断言，与本次报告映射无关；未改写旧预期以掩盖失败。
测试使用 workbench-local venv 与服务既有 R11 原生库，未重构或部署 C++。

只读回放任务 05759da8：单窗口仍为一条报告，首结论为 measure高负载，保存的
exclusive Running 为 18.045 ms、帧 Running 为 32.566 ms，HTML 保留 Fence 间隔覆盖
证据不足提示。禁止 native_unit.execute 后仍可生成 payload／HTML；原始结论、
result.json 及两份历史 HTML 的 SHA-256 均不变。未覆盖线上报告、重跑任务或重启服务。

## 2026-10-17 Python 剩余阶段求解路径退役

删除旧事实／根因／验证／续查阶段组合、Python 窗口阶段和 provider-only 启动执行。
窗口兼容入口只委托完整原生单元；保存 HTML、输入、检查点、取消与发布保留。
旧阶段注入测试按接口清单退役，原生业务冻结检查继续运行；不改冻结文件。
全部开发结束后统一验收，结果、测试迁移清单与限制见
[第三批退役说明](python-analysis-retirement.md)。

## 2026-10-17 图层与呈现事实分离

新增 FramePresentationIndex 专责身份／呈现验证，ScopePlanner 组合，原有根因引擎继续决策。
标准 Perfetto SQLite 用连接内视图委托原事实构建，FrameTimeline 紧凑存储／原生索引不经过 Python。
报告只投影可选字段；OH 普通事务未发 node 身份不从邻近时间补造，直接 Buffer 消费节点单独保真。
旧统计、首条根因、持久格式和冻结输出保持，源码依据及集中验收见
[图层与呈现实施记录](native-layer-presentation.md)。

## 2026-10-17 Python 控制器第二批退役与 15 项失败复核

继续删除窗口、自动启动及 Excel 启动的三个旧执行函数，共 299 行；保留公开原生
适配入口、检查点读端和报告。修复 Agent 指标误清理、已知批次容量在片段取证后
才检查的问题；基准改为在终态进程退出与真实清理后采样。旧测试按当前
deterministic-native/1、结构化失败、原生检查点和窗口边界核对，不改冻结基线、
缓存版本或根因规则。逐项依据与集中验收产物见
[Python 路径退役记录](python-analysis-retirement.md)。

## 2026-10-17 事务选择规则收敛

普通 OH 帧、Fence、原生补充与兼容导出共用 transaction_identity.h 的
RsTransactionSelection；不按括号存在推断消费。查询保存实际来源引用，输出只为被分析的
长帧装配同帧事务详情，不为所有短帧分配 JSON 证据；非 OH 来源跳过无关事务扫描。
完整 uint64、提交代次、半开区间、损坏未知与取消语义见
[实施与集中验收](native-rs-transaction-selection.md)。不另建平台根因决策、Python 回退或服务容器。

## 2026-10-17 Python 旧完整控制器首批退役

按用户真实验证后的授权，删除 engine 的普通运行、分批汇总、续查三个 oracle 入口
及八个专用辅助函数，函数体 555 行、模块净减 588 行（3404 → 2816）。保留输入、
调度、历史／检查点存储、受控模型调用及保存报告投影；不把旧求解器搬到其他包。
实际生产入口继续委托 native_execution；根因、缓存版本、预算与冻结输出未修改。

故障注入与恢复测试接到 execute/reduce／投影／发布真实边界；基准只执行原生，
历史 oracle 仅通过保存审计读取。安装清单补齐三个漏列的原生文件，隔离 wheel 的
真实非零帧分析和报告生成通过。200 Trace、10 用例、600 操作的四组版本对比通过。
定向复测 86 passed；广义首轮 1446 passed、22 failed、3 skipped，其中 7 项已关闭，
其余 15 项单列，不声明全套通过，不重生成冻结 JSON，不恢复旧 Python 路径。
未继续删除仍有窗口／启动兼容消费者的模块；这是首批退役，不是删除整个 analysis 包。

详情与全部未关闭项见 docs/python-analysis-retirement.md；产物与精确命令在
outputs/python-controller-retirement/。本轮只复用 R13 库；外部 unit_content_paths.cpp
修改未据此宣称已构建，Linux 和新增 C++ 变更另验。人工服务未重启。


## 2026-10-17 内容入口共用关联器续补

NativeWindow 与非主线程 EGL 提交接入已有 ContentPathIndex，继续将范围选择与根因决策分开。
Harmony Fence 不另建业务实现；合法 HiTrace 名称借用共享语义视图，不修改原始事实。
未根据相邻 onDrawFrame 猜任务，未把调用出现或消费当作呈现。实现、集中验证与设备边界见
[本轮提案](native-content-entry-proposals.md)，不改 Python 分析规则、ABI 或冻结输出。

## 2026-10-17 根因阶段证据与帧内影响准入（R13 候选）

按用户确认统一为当前分析范围时长 10%（纳秒上取整），不采用固定 10ms 下限。
C++ 共用 conclusion_impact.h，Python 兼容入口通过窄 ABI 委托；确定性分类保留原始
TOP 状态顺序和名称，低贡献输出不足状态；补充解释在最终合并后再次准入，保留拒绝
证据。宽泛流水线／执行器阶段只提供测量证据，不重复充当具体根因；相同证据去重，
不同机制允许并存。报告投影影响时长、门槛及调度归属，粗分类维持首位。

验收：原生构建与全部启用的 smoke 成功；349 passed（22.93s），4 项报告 Node
行为检查通过，UML 模型校验通过，相关 diff --check 通过。旧 2ms/100ms 根因预期
按新业务改为仅保留事实，冻结输出基线未重生成。其余失败分别为新增审计字段、首位
显示契约和合成事件同时间戳乱序；保留业务字段对照与非空多机制断言。
产物：outputs/conclusion-orthogonality-r13-final（DLL、来源快照、构建清单、测试命令），
构建日志 outputs/conclusion-orthogonality-r13-final-build.log，回归日志
outputs/conclusion-orthogonality-r13-tests.log。DLL SHA256:
f7b766963c3ec38df474dac88630a7eef9c2f846fb13737e41556af04b3765af。
未自动切换本机 R11 服务；真实设备效果和本轮真实 .sys 性能未重新验收。
详见 docs/conclusion-impact-admission.md。


## 2026-10-17 内容生产通路与供给准入

ContentPathIndex 只负责源事实索引和关联，不决定 CPU／调度／IO／锁根因；ScopePlanner 将
UI 或独立生产任务交给原调查器。观察、关联、供给准入与报告投影分开，radar／Fence 共用实现。
新增函数索引前缀终点和 Binder service 索引，查询不从 Trace 起点线性回扫所有历史调用。
单源索引借用原始函数，按 queue／seq／cycle 和提交代次保留身份，不经 Python 复制大事实。

应用未送显的目标、需求、全生产者覆盖和截止机会在共用原生门禁判断；缺证据不作为未供给。
旧 UI 候选序列保留为观测，native_window_conclusion 避免兼容报告再次依空 swap 判应用未送显。
这是用户明确同意的业务纠错，非冻结行为断言按新准入验证，冻结基线不重录。
正向目标可见呈现、正常分类和完整供给见证适配未完成，不将局部接入标为完整能力。
集中构建／生产 ABI／真实 Trace 验证记录见 docs/external-knowledge-iterations.md 本轮条目。

## 2026-10-17 文本事件分隔符与 PMU 列表解析兼容

07fd1b51、d6ec19fa、51b6f93a 的来源失败分别暴露 binder_set_priority 的独立
`=>` 分隔符和 print_phase_delta 的重复 `event_id/delta` 计数对。既有 C++
unit_sources 的字段装配现兼容 `=>`；PMU 计数列表不再错误进入唯一标量字段索引，
原始 Event.body 保留，不从重复列表伪造首项／末项标量，也不宣称新增 PMU 分析能力。
其他事件及 PMU 标量头部仍拒绝重复键，未闭合引号、空键仍显式失败。
解析、事实构建职责留在 C++，Python 仅新增实际 ABI 回归；不改 Fields、公开 ABI、
缓存版本、根因规则或 UML。原始 Trace、历史失败结果与冻结输出不覆盖。

两处实现、正常／异常用例全部完成后集中构建与生产 ABI 回归。
71253654 的 engine_changed 属于快照失配，稳定版本后创建新任务而非篡改旧快照。

全文件检查进一步发现基线第 16375 行的 F2FS 字段使用 `dev = ...`，原解析器
只接受等号紧邻键名。共享 C++ 字段解析现以前瞻定位赋值符，兼容等号两侧空白；
不吞掉下一项自由文本，空键／重复标量仍失败。不修改 F2FS 根因或宣称新增文件系统
分析能力。该格式与箭头、PMU 的正反例共 14 项通过，不用 Python 重解析或兜底。

共享原生头文件两次在构建期间发生并行修改，构建器正确中止而未发布混代库。
改用固定源码快照集中构建；初次快照漏复制既有 population_groups 合成 fixture，
补齐原文件后重跑，不修改冻结预期。最终候选为
`outputs/text-field-fix-20261017/spaced-fields.dll`，10 组 C++ smoke 全通过；
Python 扩展回归为 67 passed / 19 failed，耗时 173.30 秒，不能声明整体验收通过。
13 项失败来自固定候选库与并行新增的 `perfsage_conclusion_impact_threshold`
接口不一致；另外 6 项窗口测试仍模拟旧调用入口，发生 budgets 缺失／状态预期不符。
未借本修复补写另一套阈值规则，也未改测试预期掩盖失败。

两个原始失败输入合计 667630063 字节，完整 C++ source_probe 均为 observed，
零 failed／unsupported／budget_exhausted；全流程 94.783 秒，进程峰值 RSS
1318834176 字节。两份采集质量仍为 partial，不因此宣称所有事实完整或四个任务
已经分析成功；原始文件 SHA256 均未改变。证据见同目录
`validation-final.xml`、`real-input-probe-final.json`，及
`outputs/text-field-fix-20261017-{baseline,spaced-build,tests-final,real-probe-final}.log`。

用户最后明确“先不部署，等其他的改完一起”：未重启／替换当前服务，未提交新任务，
未恢复旧快照。后续需在其他改动稳定后统一构建、解决接口／回归问题并验收部署；
用户已选择届时手动点击四个旧任务的“重新运行”，不是“恢复”。

## 2026-10-17 R11 后续版本与操作一致性复核

人工服务已按用户要求切到 R11，本次开发未再次重启。复现并在共用 C++ 操作库存
修复三处问题：冲突 operation_type 被目录去重吞掉；完整业务身份被工具记录编号
operation_id 切分；操作未匹配时基础帧投影丢失已知用例与执行 ID。没有在 Python
重实现匹配，没有改冻结输出或统计口径。9 组原生 smoke、97 个专项通过，2 个 Windows
链接权限用例跳过；中间失败记录保留。四组数据 72 帧逐条对照旧操作匹配，另验证后续
执行缺目录时保留未知。24 份无缺陷合成 Trace 三次进程对照的七个业务投影精确一致。
详见 `native-parity-r12-followup.md` 的实际命令、产物、耗时与进程树内存边界。
真实非零根因及 Linux 版本验证仍待完成，不能据此删除旧 Python oracle。

## 2026-10-17 原生迁移 90 项输出差异复核（R11 验收）

已逐项记录 R8 两份 SYS 的全部严格差异，见 `native-r8-difference-review.md`。
不能把新增审计字段直接视为正确，也不能因两份样本零丢帧就宣称根因一致。
已修复实际深查预算准入、授权浅转深及关联候选／展示投影、末轮物化与真实轮次、
候选支持混入正式解释统计、混合业务身份兜底匹配、来源摘要和操作物理执行计数。
来源摘要复用 C++ 紧凑库存；采集建议与报告发布保留 Python，不重算内核决策。
输入 probe 迁入原生事实摘要，Python 仅逐来源资产编排，避免大量 Store 同时驻留。

报告重放仅消费已保存解释。固定历史源码按既有收益专项的内存对账已匹配 11/11 原始
冻结摘要，并导出仅含保存解释的固定测试数据；原 golden 未更新。详见
`native-report-golden-provenance.md`。候选使用独立源码快照构建，人工验证服务仍固定 R8。
R11 集中 444 passed / 1 failed / 2 skipped；唯一剩余测试将分组投影的已验证输入与
全量验证混为一层，拆分后人口专项 21 passed，并以新增 C++ smoke 完整核原冻结期望。
合计 445 个不同回归用例通过、2 个 Windows 目录符号链接用例跳过；不是再次全量
零失败重跑的虚构计数。9 组原生 smoke、3 项版本 HTTP 流程（含 100 对 100 Trace）、
标准虚拟环境安装及报告均通过，原冻结文件未改。

已恢复全部旧字段遗漏。两份 SYS 的共享业务／身份／既有覆盖字段相同，严格 JSON
仍有 143 个新增审计、实际后端／能力、限制说明和已说明事实修复差异，完整记录未截断
保存在 `outputs/parity-integration-20261017-r9/real-sys-r11/complete-differences.json`。
新链路 77.945 秒、进程树峰值 1,330,098,176 字节；复用旧 341.313 秒／2,472,300,544
字节记录，未重跑。Windows 单次、未清 OS 文件缓存，不能作为 Linux 规模结论。
真实两 SYS 均零检出丢帧，尚不能证明非零真实根因完全一致，故旧 Python oracle 保留；
当前人工验证服务仍固定 R8。命令、产物、失败修正和待验收边界见
`native-parity-r11-acceptance.md`。

## 2026-10-17 脏节点布局等待误归因修正

用户复核任务 10457a52 后确认只有 2858、2874 属于脏节点刷新；下节此前的
四帧／三标签验证仅证明保存标签到前端筛选一致，不能证明三条归因均成立。
2854 的 FlushLayoutTask 墙钟 179.132812 ms 中有 146.227 ms Sleep，实际
Running 29.188544 ms；旧机制把墙钟直接当布局工作，导致额外命中。

在既有 C++ supplementary_frame_explanations 组合点修正，不在 Python 覆盖内核。
脏节点机制仍要求刷新、标脏和布局调用顺序，门槛仍为 max(8 ms, 帧长/6)，
但量值改为同线程完整布局标记与实测 Running 的半开交集并集。无 Running 证据
不回退墙钟；嵌套布局不重复累计。影响量与调查贡献区间使用同一 Running 并集，
原始 trace_markers 保留完整调用作为证据。原始第一条根因、其他机制、预算、
ABI 和缓存版本不变；这是有意的业务纠错，不要求旧 Python 显式 oracle 在此
错误上继续一致，也不重生成冻结基线。未改变跨模块接口／类关系，无 UML 变更。

新增生产对象链接的 C++ smoke，覆盖有效执行、等待主导、缺证据、异线程、
重复布局、半开边界、不完整调用及输入不变；只读重放工具从保存结果取有界事实，
不重解析 Trace、不更新历史结果或替换已运行服务的 DLL。

集中验收：本次规则模块编译通过；共享目录的其他原生修改先触发源码代际变化
中止，重试又在 analysis_unit.cpp 的 string → const char* 赋值处失败，不能宣称
最新工作区整库已构建通过。随后按 R8 固定构建清单核对缓存对象源码、头文件及
对象 SHA，仅替换本次规则对象，链接独立 r8-plus-dirty-layout-fix.dll 候选库；
没有撤销并行修改，也没有用 Python 回退代替内核。

该候选库的 C++ smoke 通过；首轮 smoke 的数值断言误用 JSON 字符串（20.0 与
20），改为数值比较后通过。五组 Python 实际原生／机制／概览／报告／工作台
回归 55 项通过（81.73 秒），前端四个脚本通过。真实四帧事实 C++ 只读重放
约 0.22–0.30 秒，仅 2858、2874 命中，贡献 59.74、10.80 ms；同一原生结果
投影概览为两帧，成员准确。历史 analysis.json SHA256 仍为
64bab022f731b0f25321d29161f8e61f7d39c50b0864970f6b456881a42162fc。
证据见 outputs/dirty-layout-20261017/{validation.xml,dirty-layout-replay.exe}、
outputs/dirty-layout-20261017-{tests,smoke,replay,build-retry}.log。
最新共享工作区整库验收与运行服务替换未完成；历史任务需要新内核显式重跑，
不能因候选库验证通过就宣称线上旧结果已经更新。

## 2026-10-17 概览机制到帧页筛选一致性

已保存报告有四条帧记录，统一的脏节点布局机制关联其中三帧。首帧保留具体节点名称，
其他帧的补充结论已标准化；旧根因下拉只列主结论，概览统一标签无法选中时退回文本
搜索，因搜索遗漏 problem_causes.label 而只显示两帧。报告 JS 现在从已有主结论、
补充结论及机制标签装配选项，并把机制标签纳入搜索；概览跳转先清除上一轮筛选。
Python/C++ 分析、帧成员、统计口径、持久结果及缓存版本均未改变，无接口/UML 变化。
使用合成四帧进行 DOM 事件与真实筛选函数回归；实际任务通过保存结果投影复核，
不重新解析真实 Trace，也不修改已发布报告或私有配置。

集中验证：四个 Node 报告脚本通过；Python 根因身份、问题概览与工作台产物三组共
30 项通过。初轮默认 DLL 缺少整单元接口导致 11 个工作台 fixture 初始化错误，
显式使用现有完整候选库重跑工作台 15 项全部通过；未替换默认库。日志汇总见
outputs/core-drilldown-20261017-validation.xml 和 core-drilldown-20261017-artifacts.xml。
实际任务保存结果投影后执行同一 JS 交互回归，确认总数 4、所选机制 3；在线报告
渲染包含更新后的筛选脚本，analysis.json、解释收据及已发布 HTML 的 SHA256 均未变。

## 2026-10-17 版本级原生对比门禁

四组、多用例、多执行的真实生产单元验收发现并修正跨单元操作占位污染与同执行多
Trace 重复计次。Python 冻结数据集／选择组 provenance，C++ 按可信业务组汇总执行，
仍按观测来源去重帧。缺源与不可比状态不由汇总消除。长路径缺陷在输入复制、安全
清理及原生 OS 打开边界修正，不改变逻辑路径身份或缩短测试目录。
R8 固定库构建及 7 组 smoke 通过；主生产回归 311 项、帧约束 35 项、总体／事实
111 项、版本专项 32 项及安装态生产验证已通过（套件有交集，不累加覆盖量）。
版本 HTTP 全流程三项通过，含四组 100 目标／100 基线、600 操作帧、报告下载、
幂等与下载原始数据清理。两 SYS 仅重跑原生：70.74 秒、进程树峰值 1.24 GiB，
相对原记录 341.31 秒／2.30 GiB 分别降低 79.27%／46.16%；不是 Linux／4000 份
Trace 的规模保证。两份样本均零 jank，不能据此称真实逐帧原因一致；完整 JSON
仍有 90 处差异，原始审计保留，旧诊断字段兼容及 oracle 删除尚未完成。
未删除显式 Python oracle、未重生成冻结输出、未替换已运行服务的原生库。
最终结果跟进 [集成验收记录](native-parity-integration-20261016.md)。

## 2026-10-16 原生／旧路径一致性集成（集中验收中）

按授权三路并行补齐逐帧参考、全局片段规划、窗口／恢复，主控制器接通真实查询、
单次分析、全局reduce与Python发布。首次主回归229通过、50失败，已定位共用续查
空字段、参考请求装配顺序、报告二次求解及剩余事实／追加解释缺口，未归为环境问题。
补齐正常对照准入、原始调用祖先及状态事实、短帧提交、应用资源lens、转换provenance；
追加机制复用原生数值内核，按全cohort与冻结历史加本轮去重观测产生，Python报告只读取
保存结果。源generation缓存CPU占用及生命周期索引，保留半开离散范围、marker闭合与
调度覆盖区别、默认core ART门槛、预算与取消，不从缩略图或聚合名字反推事实。

新构建仍在集中验收。源稳定性保护曾拒绝发布构建期间发生修改的候选库；尚未替换服务、
删除Python oracle或重生成冻结输出。细节及最终验证产物更新于
[native-parity-integration-20261016.md](native-parity-integration-20261016.md)。

## 2026-10-16 E02 公开源码执行链与发射语义

先核对 Trace／ACE／RS 宏、真实调用与分支，再整理丢帧和启动执行链。已确认
postAndWait 可能早于绘制结束解除、Schedule 是任务投递、launch 异步结束可含取消，
以及已有 traversal／脏节点去重不能重复建议。详见
[源码与点位链路](architecture-v1/public-execution-source-map.md)。
公共机制与 FFRT 的 HiTrace 封套处理提为一个无分配借用视图，保留原始事实与引用；
不以链路 ID 造依赖，不在 Python 复制规则。新合法格式能力与旧格式兼容分别验证。
尚未交付通用优化建议或全部执行链，阶段证据不是可落地建议。集中验证记入外部迭代记录。

## 2026-10-16 Trace Streamer 对照性能优化

当前普通 Trace/卓易通雷达的性能排查以实际原生事实和生产入口为准，旧 Python
逐事件桥接审计不作为当前耗时归因。SYS 字段-only 事件省去未消费的 body 副本，
函数收尾在原行数组重排，PID 候选只保留唯一/歧义判定所需状态；事实恢复改为
有界顺序读取，保留原完整性校验和 generation。资源竞争 Running 统计复用已验证
有序调度轴做窗口二分定位，雷达正则增加必要前缀过滤。没有改变根因优先级、范围、
预算或冻结输出。源码依据、真实样本计时、内存、事实字节与生产验证结果见
[专项记录](native-streamer-performance.md)。

## 2026-10-16 P5/P6 外部直接知识迭代 E01

按用户授权直接研究固定公开 ART 源码，核对现有能力后在共享 public_mechanisms
补齐实际 JIT compiling 与 AppImage:Updating 的 Running 阶段证据。复用既有区间
并集、EvidencePacket、整单元追加判定及保存结论投影，不新增 Python 根因规则、
内部模型调用或 Agent 交接。首条根因和冻结基线不改；知识摘要与原生库绑定。
设计、来源、范围、集中验证及未完成项见 [外部迭代记录](external-knowledge-iterations.md)。
本轮无公共结构或跨语言函数签名变更，已有类关系保持；不将局部机制交付称为 P5/P6 完成。

## 2026-10-16 Fence 窗口报告重复调查修复

Excel 窗口/Fence/卓易通入口在 native_unit completed 后生成报告时，曾再次调用
frame_mechanism_results；旧调查把原生 thread_identity 字符串当作字典，触发
explanations.py:286 的 AttributeError。window_report 现在通过现有 explanation_source
组合点对 native-analysis-unit-analysis/1 仅消费已保存的主结论、窗口 explanations
与 explanation_diagnostics；旧窗口结果继续使用原补充调查入口。
这属于报告接线修复，不新增 Python 根因规则、不更改原生结果格式或冻结输出。
回归覆盖实际 Excel guest Fence 原生执行到 HTML，以及保存解释、质量缺口和输入不变性。

本次验证：新增报告回归 5 项通过；合并主结果投影测试共 15 通过、1 失败
（test_versions_and_task_graph_are_python_presentation 的 findings 对象引用身份断言，
对应投影实现未在本次修改，详见 outputs/fence-report-fix-20261016-focused.xml）。
使用实际 C++ analysis_session 对合成 SYS 返回的 single_incarnation 字符串包进行
修复前后对照：旧接线复现 AttributeError: 'str' object has no attribute 'get'，
新接线生成 276903 字符 HTML。没有打开报告。

完整 Excel/guest/Fence 入口尚未通过：本地旧候选库的 reducer 状态不符合当前
mode_result 契约；独立构建当前源码又在已有修改的 native/unit_investigation.cpp
失败（1080/1082 的 stable_identity 未声明、2216 的 value_int 缺少 fallback 参数）。
本次未更改这些 C++ 文件，也未替换默认 DLL；不能将报告阶段验证称为完整入口验收。

## 2026-10-16 Linux C++ 驱动软链接修复

用户 Linux LLVM 10 的 clang++ 最终指向 /usr/lib/llvm-10/bin/clang。构建入口和对象
编译器均将调用路径 resolve，导致纯对象链接采用 C 驱动，候选 .so 加载时缺少
__cxxabiv1::__class_type_info vtable。两处调用改为保留驱动名称的绝对路径，仍校验
实际编译器内容。Linux 链接启用 -Wl,-z,defs，缺符号在链接时拒绝；原库发布、update
load-check、失败保持停止及优化等级不变。不改分析规则、ABI 或运行配置。
验收命令与日志存 outputs/compiler-driver-fix-20261016；实际 Linux RTTI/软链接用例
在本机 Windows 跳过，须部署机运行。不替换当前服务库、不重启服务。

## 2026-10-16 scope_catalog 已成功但帧操作未知

最终集中验收：209 passed / 25.01 s，覆盖生产 ABI/报告、操作多来源/多执行/双侧、
旧 Python 区间 oracle、Excel Fence/卓易通、恢复/身份及架构契约；命令对应
outputs/build-speed-20261016/accepted-tests.log。构建/缓存/update 用例另 37 项通过，
相关结果在 combined-final-tests.log，最终 C++ 变更未改构建或更新代码。
最终原生库 outputs/build-speed-20261016/accepted-final/perfsage.dll，六组生产对象 smoke
均执行通过（accepted-final-build.log）。额外修正显式线程窗口：冻结原始 window 行单独保存，
不与派生 frame_decision / observation_id 混同，防止 conflicting frozen window row identity。

扩展套件曾运行 284 项，最终生产修复前为 276 passed / 8 failed：其中上述显式线程窗口
是本次新增用例揭示的真实缺口，修复后包含在 209 项全部通过中。其余 7 项在修复前库
也复现：4 项旧 Fence 选帧/窗口展示期望差异、2 项仍注入已不再被生产入口调用的
Python _analyze_one_trace mock、1 项依赖旧 stage=parse 日志（StopIteration）。
记录在 prior-tests.log / prior-local.log；不修改冻结输出或直接删除测试，不宣称全仓通过。
另 prior-tests 的 Windows 长路径测试曾失败、同机 combined-final 中通过，保留为路径长度
环境敏感问题待查。内网真实版本数据与 Linux 工具链/部署验收仍待用户环境确认。

检视发现原生迁移存在多处断点：目录级操作命中同执行多份 Trace 被误判 source_unresolved；
目标/基线范围匹配在获得目录帧归属前读取原 observation.scope，操作绑定只用于事后报告；
不透明本地下载路径仅带 case_directory 时未将旧 from_source 的业务身份装入原生请求。
前两处在 C++ 修复，来源业务身份装配复用 Python 既有函数。以 side/目录/用例/执行索引
限定候选，再逐 Trace 时钟归一操作时间；不恢复 Python 帧匹配，不按同名帧强行配对。
最短区间、等长较晚起点、同边界冲突及重复记录规则对照 Python。全量盘点、问题帧与
重点操作共享绑定；未匹配也保留可信测试用例身份，并输出逐来源原因与时钟诊断。
真实场景尚未取得，不能仅凭 scope_catalog 的 1 case/20 operations 断言该场景唯一原因。

## 2026-10-16 原生补充结论直接投影

C++ 每帧 hypotheses 的 supported 补充判定此前没有直接进入报告，显示依赖旧补充
调查再次识别。共用帧投影追加保存的原生判定并去重，保留原主结论和概览口径；
Python 只做名称、详情及点位显示，不重新取证、决定因果或提升模型候选。
不改 ABI、类关系、分析缓存版本及冻结基线。行为测试与兼容边界见
native-supplementary-report.md，独立验收产物 outputs/supplementary-display-20261016。

## 2026-10-16 原生构建并行、依赖增量与更新缓存

构建职责保留 Python，新增 NativeBuild 仅负责编译器进程、真实传递依赖和对象缓存；
build_native 负责源列表、原优化参数、原生验证及候选发布，update 负责备份、加载校验和重启。
自动最多 8 个编译进程，按原顺序链接；每次调用编译器扫描实际依赖（含系统头），
缓存绑定工具链/环境/参数/依赖内容并校验对象摘要。新增可选头不会漏失效，输入变化、
编译失败不发布候选；六组 smoke 只缓存编译对象，仍全部实际执行。
update 固定复用项目 runtime/build/native-cache，不绑定每次 staging/output 路径，
原失败保持停止、备份和健康检查要求不变。构建缓存与分析缓存互不替代。

同源同机 Clang / Windows，4 物理核 8 逻辑核，15.91 GiB 内存：含全部六组 smoke 的
首次构建 518.71→273.52 s（减少 47.3%）；无变化且新 staging 输出 71.58→57.12 s
（减少 20.2%）。首次进程树峰值 RSS 0.59→1.93 GiB；暖构建 0.28→0.24 GiB。
新暖构建生产 43、测试 6 对象全部命中，验证照常执行。未清空 OS 页缓存，冷指对象缓存为空。
原始命令、日志、环境、源摘要、峰值和汇总保存 outputs/build-speed-20261016/summary.json；
Linux GCC / 真实 MSVC 耗时未验收。详细命令与适用边界见 native-build.md。

## 2026-10-16 Excel Fence/卓易通观测身份缺失

用户报告 investigate_scopes 的 dependency query identity is missing observation_id。
用旧库复现 Excel→窗口输入→原生执行链，及显式线程、兜底找帧两条 ABI 用例，均报同错。
原因是统一身份阶段只处理 metric，非指标窗口展开的应用帧遗漏 observation_id。
在 C++ 控制器已有身份装配阶段补齐来源/窗口/帧/线程/半开范围的稳定身份，已有指标算法
和显式身份保留，缺少来源快照仍严格拒绝。根因规则、找帧范围、阈值和缓存版本不变。
修复构建在上述同源编译对照之后单独进行，不计入提速比例。未重写历史失败状态或已发布报告。

## 2026-10-16 本机任务 919ac9b4 与普通帧报告回归

另修版本对比的 `dependency query identity is missing source_sha256`：冻结计划允许摘要
为空，而下载后的 input asset 已有摘要；原生依赖调查误读了下载前计划。load_sources
装配独立 dependency_source_snapshot，在原生调查与恢复中使用；原 source.sha256 和
计划身份不变，未新增全量读文件。补充计划无摘要、实际下载摘要及恢复复用行为测试。

任务为 harmony/frame_duration；解析和单元计算完成，汇总被严格接口拒绝：
`native decision record omitted calculation fields: reason`。布局等补充机制与 GC
决策遗漏 reason，在 C++ 生产端补齐；不在 Python 默认填充或放宽校验。

同时排查旧版已有能力的迁移缺口：平台选择未传到原生雷达准入；RenderThread
联合分析只保留完整 postAndWait 分支；调度事实未装配旧报告的 android_frame_scope；
frame_trace_window 只有原生 states/functions 而缺少前端 tracks/events。按职责分别
补回 C++ 选择、取证和有界事实预览，Python 负责相对时间、轨道格式、显示标签及
发布投影，不把非计算密集的展示职责迁入内核。首结论不重排、未知不
变为已排除，完整 handoff 不叠加线程时长；无完整 handoff 保留旧版累计口径。

新增真实 ABI/HTML 行为测试覆盖混合平台雷达、双侧平台选择、精确同帧渲染关联、
postAndWait 与无交接、错误进程/帧 ID、不依赖线程全名、逐线程调度和实际缩略图事件。
集中构建及测试产物位于 outputs/e2e-effects-20261016，最终结果另记，不更新冻结输出。

最终库为 outputs/native-source-integration-20261016/perfsage_frame_parity_final.dll，
SHA256 b0ef5f74a5db1d7e971e6e8bc728a6c75fcccf3e37b1496875fc6d6f9847e107。
使用 scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental
--smoke-tests --output 上述路径，六组使用生产对象的原生 smoke 完成。
Python 设置 PYTHONPATH=src、PERFSAGE_NATIVE_LIBRARY=上述绝对库路径，执行
outputs/workbench-local/venv/Scripts/python.exe -m pytest 后接以下套件：
test_native_frame_report_parity、test_radar_guest_report_completeness、test_native_session_evidence、
test_vnext_platform_scope、test_frame_handoff、test_native_parallel_1_sources_scopes、
test_native_unit_boundary、test_native_unit_orchestration、test_frame_explanation_assets、
test_vnext_single_dataset_report（均为 tests/ 下 .py）。最终 133 passed / 15.70s，
日志 outputs/e2e-effects-20261016/frame-parity-final-tests.log。
报告回归另外修复旧单线程显示资产缺失外层 TID 导致证据调用未标记、相同主结论证据
被重复标记；只使用唯一显示线程身份，不猜测多线程归属。未知仍允许展示实际事件，
空事件轨道不生成缩略图。以上属于报告投影修复，不重新调查或计入确认影响。
这不是全仓一致性/规模最终验收，既有冻结基线及未关闭验收项保持原记录。

真实复现读取 919ac9b4 的同一份 SYS，最终库任务 completed，59.915s、进程树峰值
RSS 1470627840 bytes。此为功能复测，未做冷缓存/隔离性能对照；结论与显示格式重整
前逐项相同。实际报告检查另发现 Harmony frame_duration 未归组帧被隐藏，修正 Python
展示准入，复用结果重投影 1.148s，HTML 3 帧且 3 帧均有事件；不重解析 SYS。
证据在 outputs/e2e-effects-20261016/frame-parity-real-sys-final/audit.json 与
frame-parity-saved-report.log。该样本没有符合阈值的 AOSP 目标帧，真实 RenderThread
与内网版本任务验收不能由这个样本替代；它们本次通过合成 ABI/恢复/HTML 测试。
本机服务保留原工作区、账号及配置，已显式切换到最终候选库并验证 /health 与首页。

## 2026-10-16 雷达/卓易通应用身份与报告漏帧

合成复现真实反馈的共同现象：8 个符合雷达阈值的 doFrame，C++ 返回 8 个指标、8 条
调查记录、groups 为空；报告概览为 8 帧、帧页为 0。报告曾把问题分组当作逐帧展示
白名单；此次保留有帧身份或明确帧关联的目标 jank finding 的展示，未知保持原因待确认。概览支持影响
仍限于原分组准入成员，未增加证据、未扩大机制支持或改写首根因。

另有原生迁移缺口：旧 recover_frame_thread_names / infer_application_scope 的已记录
身份恢复未完整对接。共用 C++ Builder 补齐 sched_switch prev_comm/next_comm，后续
<...> 不再覆盖有效名称；在范围计划向应用标签传递确切线程身份，并在结果包络保留
线程/进程名。显式业务标签优先，不以同名或看到某应用推断因果，不跨源关联 TID。
SYS 尾部已有的 TID 名称表优先，prev_comm/next_comm 仅补缺。两份本机 SYS
尾表分别有 7476/8573 条名称记录；原生已经扫描尾表，但未完整把名字传到应用标签
和结果包络。新增尾表置于 CPU 页之后、没有 scheduler comm 的二进制行为测试。
无可恢复名字时仍未知；报告不重解析 SYS 或执行根因补查。

生产报告同时处理旧显示资产未保存未归组帧、帧缓存中空列表的情况：按已有 finding
投影，缺补充收据不临时调查；原本需要补充收据的分组或已选 LLM 帧仍严格检查缺失。
合成用例覆盖有 scheduler comm 但标记头缩写、全程无名称、8 条未归组未知帧、旧空
显示缓存。真实远端数据尚需重跑确认，不能仅凭这个复现声称排除其他识别缺口。

集中构建日志：`outputs/e2e-effects-20261016/build-consistency-radar-identity-final.log`。
候选 DLL SHA256 为 7e3412765e18a355af9f24932b8504e3e03bf70a39d209fef4753603c8183e9d。
`build-consistency-sys-tail.log` 六组原生 smoke 通过。集中相关验证
`sys-tail-application-report-final.log` 为 69 passed / 1 failed（119.11 秒）；四个新增
雷达/卓易通/SYS 尾表用例均通过，唯一失败是已有历史复查期望 1 次查询、实际 0 次。
之前扩大回归的两处证据图标注失败、冻结报告 payload 差异仍未修复，不因本次修复
忽略它们。对 Git HEAD 报告适配器与本次适配器使用相同输入逐例对照，现有 11 个
样例输出摘要均一致；其中 7 个与冻结摘要本来就不同，证据保存于
`report-projection-parent-comparison.json`，不更新冻结数据，也不把回归改成新预期。

最终离线 HTML 验收 `radar-guest-html-acceptance.log` 为 4 passed（同时检查实际
REPORT_DATA 的 8 条帧记录及检测数，不只检查 Python 中间对象）。

同一两份 SYS 的新进程测量：97.479 秒，进程树峰值 RSS 2662846464 字节（约 2.48 GiB），
相同样本之前 115.322 秒、2663321600 字节，本次未见额外内存增长或明显耗时倒退。
不清 OS 缓存，不能据这两次测量宣称严格提升；旧混合路径 341.313 秒记录复用，未重跑。
与已记录 Trace Streamer + 旧适配器 149.414 秒的单样本比较少约 34.76% 时间。完整
原生 execute 1 次、reduce 1 次成功，旧 Python 中间计算被验证脚本禁止。
这两份 SYS 仍没有符合当前雷达检测条件的指标（0 metric / 0 finding），只能验证
实际原生输入链路及本样本的成本，不能证明复杂根因等价。完整输出对照仍为
`equivalent=false`，缺旧逐帧匹配、应用资源视角及 fragment 字段等，不能当作已可用。
产物：`outputs/e2e-effects-20261016/real-sys-application-identity/audit.json`。

本轮不宣称稳定版；已完成旧报告若缺应用名须从原始 Trace 重分析
才能补回内核身份，单纯刷新报告不会伪造丢失事实。


## 2026-10-16 真实输入稳定性与显式启动窗口补缺

本轮不宣布达到可用状态，不替换运行中服务的 DLL。候选库位置为
`outputs/native-source-integration-20261016/perfsage_intervals.dll`，SHA256
`c644f094a5f8bd6159ce7f120fd4c52c92bced14d6ebe03e1299977da82ad662`。
原生严格增量构建及六组生产对象 smoke 通过；编译记录
`outputs/e2e-effects-20261016/build-consistency-window-fallback.log`。

实际缺陷：Excel 启动窗口错误依赖自动启动的 activityStart 严格条件，且把应用显示名
当包名过滤。C++ 在自动候选为空时恢复显式窗口的可归属生命周期/绘帧/焦点候选排名，
同分保留歧义；按源复用借用事实的紧凑索引。缺提交保留已观察工作及 PARTIAL，
提交端点不宣称物理送显。显式窗口时间兼容字段由内核计算，自动检测条件不变。
后续实际服务检查还发现输入装配遗漏：acquire_traces 取得 local_trace 后没有将 scan
返回的确切 source_id 绑定到原生窗口行。补齐 Python 接入身份装配，不在 C++ 猜来源；
窗口根因逻辑仍由 C++ 执行。Fence 检查新增非零候选帧及无缺失来源的断言，避免仅有
“原因未明确”文字也被当作通过。

实际故障诊断：MemoryError 不再只有 worker_failed；记录 analysis_memory_exhausted，
无结果时统计不可用，不能伪造成功/失败来源数。原生单元失败日志带 run/unit、
来源数、至多 16 个 source_id 和异常类型；不打印完整事实，不执行 Python 决策回退。

扩展工作台首轮在 maxfail=10 截止，10 failed / 491 passed / 1 skipped，966 collected；
不是完整套件通过或全部失败清单。部分用例仍在旧 Python parser 注入故障、模拟数据库
缺少现行列、共享 Worker 预算已满却期待继续运行，或忽略已实现的版本辅助元数据异步
准备。修正实际入口和夹具，保留帧/根因/统计、幂等、下载去重及跨用户下载断言。
版本下载失败的旧 fake engine 无条件返回 completed，其失败恢复断言仍须单独复核；
不能把这个测试失败解释为真实链路已经正常，也不修改生产状态来迎合旧假设。

最终集中验证记录：`outputs/e2e-effects-20261016/native-stability-consolidated.log`。
全量行为/位置匹配、正常基线参考、旧 fragment 规划及真实部署报错尚未完成验收。
冻结基线不重生成，旧 oracle 不删除；真实异常仍需对应任务的脱敏完整 traceback。


## 2026-10-16 丢帧原生错误阶段定位

`native_unit.py:94` 为原生错误转发口，用户报告的 unexpected index 未提供可复现任务。
在 C++ 整单元组合入口记录阶段并追加到标准异常原因，保持内存/取消专用返回语义及
其他失败返回码；未在 Python 推断原因或创建默认结论。已用同一源码快照完整构建 43 个
生产模块，新旧相关回归共 20 项通过。真实任务根因仍未复现，具体缺口见
docs/native-analysis-agent-2-handoff.md 的远端 unexpected index 跟进。

## 2026-10-16 原生默认与稳定性回归（未达到整体验收）

控制台新准入和 run_trace_vnext 打包默认均直接使用原生 C++ SYS 解析；旧任务恢复
保留原配置，CLI 显式官方工具对照仍可用。诊断 backend 改为 native_cpp_sys。
候选库严格构建、六组生产对象 smoke 通过，DLL SHA256：9881086ac258f815ec23a0df153950c0502bbcb2e80a521571e32c3ebfa76ea6。

修复原生调查结果对象未创建时写入字段导致的 bad_variant_access；C++ 区分整份输入
无可用事件与缺帧、损坏、预算超限和取消。测试改为真实空事件容器，并禁止进入旧
Python parser，验证 invalid_traces、统计排除及报告警告。工具恢复复用成功回复、重试
失败、取消后不发布迟到结果；官方导出时 Codrax/IO 传输引用原始 SYS 而非 SQLite。
IO 请求复用来源共享索引；没有宣称本轮改成索引完全按需创建或获得额外内存收益。

集中首轮 264 passed / 1 failed / 1 skipped（276.41 秒），失败为上述旧故障注入及
原生空事件分类缺口。修复后第二轮 264 passed / 1 failed / 1 skipped（275.33 秒），
失败为验证用临时输出达到 Windows 260 字符边界，fake converter 的 pathlib 无法创建
文件；父目录存在，不是 C++ 根因异常。使用短验证目录重跑失败工作流及相关回归，
17 passed（37.17 秒）。跳过项仍为 Windows 符号链接权限。

完整逐帧行为/位置匹配、正常基线参考及旧 fragment 规划等一致性门禁尚未闭合。
真实部署新增异常仍须以脱敏 traceback 复现，不能因合成套件通过宣布整体可用。
当前继续执行工作台稳定性回归；不刷新冻结输出、不删除显式 oracle、不切换运行服务。


## 2026-10-16 Binder 查询注册类型对齐

线程查询注册的 work 校验仍只接受 0/1，实际整单元适配器及 function measurement 已使用
2 表示 Binder 传输包装层，导致真实数据注册返回参数错误 2。共用注册内核现接受既有
0/1/2 契约，查询不改写类型，包装层仍不参与 exclusive 工作归因。接口类型、ABI 和规则
不变，详情见 contracts.md 的 Binder 工作类型约定。

严格编译及新增原生注册/实际查询测量回归通过，修改前同一回归在 work=2 注册处失败。
综合查询 smoke 首次在修改前后均有独立 bad_variant_access；共享工作区随后修复另一处
空 result 投影，本轮保留该修改并重编，最终两组原生测试均通过。过程及验证边界已写入
docs/native-analysis-agent-2-handoff.md，不把局部修复报告成完整生产验收通过。

## 2026-10-16 SYS事件载荷白名单与一致性收敛

原生SYS按格式预编译解码计划，唯一事件登记表为`native/event_decode_registry.h`。
无消费者的记录不展开字段map/body，但保留身份、时钟、预算、取消和损坏记录的
原处理；调度、唤醒、同步marker、Binder、IO、filemap及中断等现有事实不剪枝。
主读取与官方补充共同使用登记表；运行时呈现事件仍由原适配器加入。诊断计数不写入
事实或覆盖收据，恢复读取明确not_recorded。后续扩展见[登记指南](sys-event-decode-registry.md)。

补齐ZIP/HTML输入装配、原主归因映射对象、实际续查frontier/token；续查检查点
身份与稳定分析身份分开，不覆盖旧判断。函数测量与决策各有不同六列布局，摘要
保留原inclusive含义并显式列出exclusive；完整性依据逐调用覆盖，不依据调用数。

生产对象六组smoke通过，集中回归198 passed / 3 failed / 1 skipped；最后统一
补充筛选只改SYS解码计划，相关70项全部通过。未通过项仍保留：自动启动报告缺
evidence_end_us，旧显式session不实现whole-case/supplementary门禁，工作流缺
Codrax和IO工具执行产物。跳过项为Windows无符号链接权限，不能计为通过。
这些项目未改预期、未标xfail，也未删除旧oracle；整体可用门禁尚未通过。
真实两SYS的事实、耗时、内存与候选哈希见[验收记录](native-e2e-budget-followup.md)。

## 2026-10-16 原生事实内存排查与官方零行ID

事实收尾的Binder配对改为只读指针排列，避免复制整表与发送记录；逐线程释放已
转移的临时函数行，不改变事实、公开顺序、歧义或取证范围。同SYS完整事实文件
逐字节一致，独立构建落盘峰值RSS 1.646→1.462 GiB（减少11.14%），本次耗时
36.97→56.30秒，未宣称提速。内存仍较高：中断/filemap/idle等完整事实的树节点
与字符串开销需要继续收敛。真实官方SQLite合法ID=0的导入及恢复校验一并修正，
原始源行仍须为正。六组生产对象smoke、77项回归通过；未完成的整体等价和启动
报告缺口未隐藏，尚未通知用户替换真实服务。详见[实测记录](native-e2e-budget-followup.md)。
补齐各官方家族零ID后，两份真实保留数据库通过完整C++execute，均observed，无
Python事实回退。实际两SYS端到端内存另测减少4.64%，其他业务字段不变；本轮
耗时增加，未将事实单阶段11.14%的降幅当作整任务降幅。

## 2026-10-16 预算接线修复与两份真实 SYS 性能结果

原生整单元读取运行预算，修正函数列投影、检查收据创建额外机制、操作来源映射与
跨来源去重、分片帧计数和主归因计数；启动装配修复仍有明确未通过项。按用户最新
要求暂缓全结果一致性，只交付本轮真实性能。旧基准未重跑：341.3126 → 106.9943 秒，
耗时减少68.65%，RSS 2.303 → 2.601 GiB（增加12.99%）。两份均完整解析，识别
2,840,204/2,341,843事件；本轮雷达模式无达阈值问题帧，不外推深度调查吞吐。
六组C++smoke通过，完整回归/启动装配失败保留。昨天TS的210.56秒为单文件2000
findings任务，不能和本轮两文件零metrics直接算50%提速；同两文件官方69.23秒仅为
导出阶段。见 [修复与性能记录](native-e2e-budget-followup.md)。未切换服务、未删除
oracle、未重置冻结基线、未自动打开报告。

## 2026-10-16 四任务交接统一构建与集中验收结果

来源时钟、SYS 元数据/filemap、大 inode、窗口/启动行、Fence 贡献、依赖续查、
业务 finding 与验证 finding 隔离、操作全集到问题帧投影及 external 指标 location
身份已接实际原生入口。修复期间保留缺覆盖与未知，未重生成冻结基线。
同生产对象六组 C++ 测试通过；集中 Python 回归 134 passed / 1 failed，无跳过。
控制台三类子进程输入、源码 CLI 和独立安装态 CLI 可生成报告。剩余完整工作流
失败和完整 JSON 不等价是真实验收缺口，未当作无效测试删除。合成样例两入口完成，
3.862s/2.582s，RSS 82.01/82.24MB；因全输出不等价，不据此宣称等价提速。
详细命令、哈希、产物与未验证边界见 [统一验收记录](native-source-integration-verification.md)。
未更新默认库或运行中服务，显式 oracle 保留，完整迁移仍不能标记验收完成。

## 2026-10-16 来源交接补缺与实际链路核验

接手 source/scope 的已定位缺口：C++ 来源装载计算时钟对齐，操作 Unix 微秒采用
整数且保守处理锚点不确定度；原生数据保持 ns 和半开区间。官方工具/相邻配置身份
纳入请求与资产恢复校验，原生只补读 SYS 元数据，避免第二份完整调度/函数事实。
独立 DB 缺原始事件仍保留 unavailable，外来/损坏补充源使来源失败。事实资产继续
写 generation 4，未重生成冻结输出。窗口绑定原始行与找帧结果，启动匹配在窗口内
选择唯一应用并保留观测里程碑，物理呈现未知不会变成已证明。

新增 native_main_source_adaptation 原生行为测试和 test_native_source_preparation。
本轮先完成开发再集中构建/测试；候选与日志位于 outputs/native-source-integration-*。
最终结果须以该轮日志为准，不把历史模块 stub 测试视为生产内核验收。

## 2026-10-16 主控制器、生产入口和结果装配继续集成

控制台和 run_trace_vnext 共用 native_execution；普通 Trace、Fence 窗口和启动入口
派发完整原生单元，跨单元仅交由原生归并。Python 新增 native_result_projection
负责输入行序、任务审计图和报告信封，不补算根因、窗口、计数或影响；必要计算字段
缺失时明确拒绝。原生控制器接通追加调查端口，避免验证轮次重跑首轮根调查。

收据绑定冻结配置/来源/实现及 attempt，恢复补回调；窗口和自动启动准备与执行共锁，
补齐有序收据。显式历史修订冻结后供续查复用，Catalog 只做受限持久化。控制台模型
总体/候选旁件与原生父收据逐值核对，缺失元数据不解释为零。同步契约和 UML 权威源。

本轮依用户要求不执行构建、测试或性能测量；测试代码已补充。四个用户分发的内核
任务仍须统一合并，再集中验证实际原生调用、完整输出、耗时和内存。现有 DLL 与历史
测试结果不能证明本轮通过。交接清单见 native-parallel-main-delivery.md。

## 2026-10-16 剩余开发按四个不重叠任务分发

用户自行安排 Agent，主 Agent 未启动子 Agent。本轮固定事实/范围、查询/调查、依赖
续查、群体比较/验证四组生产文件，各自测试/fixture/delivery 用编号隔离。共享契约、
控制器、unit_json/unit_business、Python 编排/报告和构建清单归主 Agent。分工与输入
输出见 docs/agent-tasks/native-parallel-index.md 和 native-parallel-contract.md。

修正此前将整个报告协议也要求迁入 C++ 的过度边界：C++ 返回计算结论与有界证据，
Python 负责结果信封、任务图和报告发布，不能再调用 Python 规则补算。新增续查端口
unit_continuation.h 及追加调查端口声明，定义逐字段资源覆盖交接；实现由对应任务
完成。当前仅完成分工和接口声明，未运行构建或测试，不据此宣称完整迁移完成。

## 2026-10-16 整单元集成：先完成开发，再集中验收

按用户最新要求暂停增量构建和测试，先补齐生产接口集成。控制器修复验证轮次重复调查
原始根范围、重复消耗依赖预算的问题；同一不可变查询尝试按完整范围和身份去重。
指标观测按既有 stable_id 参数在 C++ 冻结，finding 的来源／指标／区间与结果信封在
原生投影，保留内部范围身份、首根因及解释顺序。相应真实 ABI 测试仅补充，未执行。
新增头文件同步安装清单。上述修改尚未集中构建，不能将旧候选库的验证结果套用。

当前完成门禁仍包括完整旧报告字段、窗口／启动结果、全局账本与任务图、历史复查及
续查预算／前沿恢复；不得以补默认空字段、改冻结基线或解除 production_ready 门禁
代替实现。来源／测量诊断与收据 lineage 已纳入接口，实际结果、耗时与内存对照待全部
开发完成后统一进行。未切换运行中服务或覆盖默认原生库。

## 2026-10-16 修复部分克隆源码补取失败

真实IPC镜像按普通fetch直接请求blob时复现fatal bad revision／did not send all necessary objects，失败发生在源码补齐而非LLM。将补取改为Git promisor直接对象方式：noop提交协商、blob:none过滤及stdin请求列表，保留no-tags/no-write-fetch-head约束。每批下载后核对本地对象库存。新增Git失败／超时收据及去远端URL／凭据诊断，CLI退出3，不再仅抛巨大参数列表；账本及成功缓存不删除。

单对象原错误复现后同对象用直接协议成功；实际继续补齐IPC固定aa4cde3ae634c4ddb030fcfd39a9e964e33a684c的剩余703个缺失blob，22个实际批次成功，HEAD未改变。此步骤没有LLM调用或分析任务启动。4项定向测试通过（21.96秒，outputs/promisor-download-validation.xml），覆盖请求协议、裸仓缓存、缺失选择及失败持久化／去密。源码接入与错误投影均为Python IO职责，不涉及C++分析决策或缓存版本变更。

额外用关闭模型的现有账本预检至385个正文文件、22个明确排除项，未见读取错误；为交回用户原命令继续运行，只停止唯一匹配的本次自有预检进程，完成SQLite正常事务恢复并重新核验。最终所选缺失blob为0、模型调用为0，未声称842文件全部盘点或研究完；已持久化逐文件断点可直接续跑。

## 2026-10-16 公开源码逐仓运行交接

用户选择自行运行脚本、完成后交由Codex审视并实现有效提案。本轮不启动新的全量LLM作业或后台自动化。现有14个真实镜像按IPC、FFRT、AOSP Native、OH Graphic等性能价值排序，清单写入public_source_run_order.json，操作及交接说明为docs/public-source-research-runbook.md；缺失的system/core、ability/window/docs另记未覆盖，不自动扩大下载新仓。

共用入口新增bare Git识别、命令行source-root/workspace/model-config，当前模型密钥只在子进程环境中使用，不复制配置到产物。可显式--materialize枚举本地对象、补齐选定固定commit下缺失blob，不移动refs或FETCH_HEAD；每32对象一批，磁盘不足5GiB停止；默认研究仍不自动同步源码。沿原覆盖账本、提案核验及任务包路径，无新分析规则、C++改动、缓存版本或服务切换。实际补齐下载需要用户运行时的网络和磁盘条件，不把命令准备当作已下载或完成研究。

既有7项源码工作区行为验证通过；新增bare真实Git对象库全量研究及零下载已缓存情形、显式补齐请求边界2项通过（outputs/source-bare-object.xml，14.44秒；模型模拟，缺失对象fetch用受控替身验证请求）。Windows/MSYS本地clone在测试装配阶段失败记录保留，改用真实测试Git对象库副本构造bare仓，未放宽生产bare判定或源码门禁。help、diff检查及UML119类校验通过，06视图同步。未对用户即将运行的14仓声明全量研究完成。

## 2026-10-16 主控制器、控制台与脚本接线（集成中）

新增整单元 ABI 1、C++ 控制器/边界 JSON/派生文件同字节校验，以及 Python 薄绑定和
粗粒度执行器，接入实际 engine、window_tasks、Excel/启动与续查。阶段间是原生借用
列，Python 不查询事实、不选帧或根因、不计算群体影响。分批沿原业务边界和共享槽位，
顺序、owner 栅栏、取消/迟到、预算/恢复身份保留。官方导出是输入外部进程步骤，
原生数据库消费仍须模块交付。旧求解暂存显式私有 oracle，完整对照后统一删除。

新增有序检查点、构建/来源绑定及续查提交日志，保护有续查前沿的原生事实；缺少原
schema/字段拒绝发布，不用内部统计摘要冒充报告。CMake/wheel/doctor、契约/UML 同步。
实际 IO 补充链接进三个 Agent 任务。主文件 Python 语法和 Clang22.1.7/C++17 严格
fsyntax-only 检查通过；新增边界与检查点测试未运行，遵循全部模块齐备后集中验收。
尚未完成完整候选构建、真实入口、安装态、报告或同批性能验收；默认库和服务未动。

## 2026-10-16 统一源码研究入口的真实LLM闭环验收

复用config/perfsage.local.json的DeepSeek v4 flash实际端点，选用已缓存AOSP Bionic pthread_mutex.cpp（1039行）与OH Ark runtime_lock.h/.cpp（63／25行）完整真实文件；隔离Git仓逐blob与固定上游commit校验，不能冒充整个OS仓已完成全量研究。原镜像保持09a271af557444c9a6b3f3146d6d474156fd6cdb和35b51e259efb5e5e6f762250c7add4941ceae757，未改线上配置／服务。

实际运行生产CLI入口9阶段：单Git初始1片段暂停、HEAD重命名后续读旧commit、旧基线完成才进入rename增量、无变化零调用；repo布局双Git根目录首次1片段暂停再读完19片段、无变化零调用；仅OH头文件注释正文变化仅新增1次调用，AOSP commit不变且未重读17片段，重复运行仍零调用。增量是隔离仓受控非功能变更，不称为上游真实发布；repo/project.list为隔离测试布局，不是实际repo sync完整检出。首次范围1127行经片段区间检查连续无缺口。

23次真实模型调用全部返回候选，经既有SourceVerifier原文门禁，生成23份可读取Agent任务包，模型累计报告65004 Token，无格式失败或自动重试。完整收据、阶段输出和公开任务副本位于outputs/source-workspace-live-20261016；密钥仅进程环境，不进入产物。新增verify_source_workspace_live.py可在新的外置隔离根目录复现。最初Windows浅镜像本地clone触发MSYS共享内存错误，验证装配改为向新测试仓导入已有完整blob，并保留原始commit/blob出处，不修改或拉取原镜像。此结果证明研究与交接流程，不证明提案因果已批准、Agent已实现、私有SDK已接通或十余万上游文件已研究完成。

## 2026-10-16 单Git／repo源码全量研究与增量交接

新增source_workspace离线IO编排与research_source_workspace.py统一入口，只配置源码根目录和内网API，自动生成外置状态／私有任务目录。单仓、repo项目列表及无列表只读发现、.git文件worktree均支持。Git对象commit冻结，dirty仅记状态摘要不送未提交正文，不运行源码同步或修改。每文件盘点／排除／读取失败、64行研究片段、模型请求、源码核验和Agent任务交付分开记录；未完成代次先恢复，全部正文研究和交接完成后才用Git diff进入新commit增量，删除／重命名／移除组件均留交接。首次不依赖marker或最近提交，也不以截断正文冒充读完。

复用既有research、SourceVerifier和私有prepare契约，新增共享批量任务交付以避免逐片重复计算核心指纹；生成代码仍由外部或内部Agent执行，不执行模型命令，不假装SDK／在线loader已实现。公开锁基线保持独立入口及版本，通用whole-source/1研究提示不再局限锁机制。失败／超限阻止完成，显式重试保留旧记录；中断时只有reserved记录不盲目重发收费。CLI使用进程级OS锁防同状态目录并发，逐仓和逐研究阶段输出无密钥进度。

源码后缀／构建目录排除策略、非UTF8和大文件读取失败、研究完成不等于因果／实现／发布完成均写入契约与操作说明。跨文件证据不足形成Agent核查请求，尚不提供全语言调用图自动推导；无内网真实repo及API验收声明。此轮只改Python源码接入、受控模型调用与交接，不修改C++分析规则、冻结根因、缓存版本、默认库或服务。初次测试因仓内pytest目录触发真实private/core隔离门禁而失败，修正为隔离的测试核心，未放宽生产门禁或改冻结分析预期。

统一验证49项通过（126.18秒，outputs/source-workspace-final.xml），新增进度／目录隔离入口再检查2项通过（9.82秒，outputs/source-entry-smoke.xml）；真实临时Git提交／diff／worktree／repo项目清单参与测试，模型API为模拟响应，未消费真实模型Token或扫描正式内网源码。UML119类引用校验通过，更新06-code-evolution视图；命令--help与diff空白检查通过。后缀策略覆盖C/C++内联、Ark/JS、Java、脚本、Web及构建文本；排除与读取失败不会无记录跳过。Git远端含用户／凭据、查询参数时使用稳定仓库ID代替，避免把凭据送入研究包。

## 2026-10-16 鸿蒙锁基线后续与离线研究不限日预算

复用固定七组件104文件430片段清单，实际增加FFRT八片段与musl两片段上下文研究，外部Codex逐条核验。FFBK／FFWK是瞬时调用点，不能据间隔推断持锁、纯等待、Ready或排队；C++新增受精确FFRT版本与采集身份门禁控制的task lock context ABI 1，沿唯一提交、相邻完整非重叠执行段、唯一同步block和gap wake计算恢复观测上下文，接入既有FFRT分析解释，不增加第一根因影响量或改名重排。Python仅版本准入、装配和投影；六类缺失owner／构建／捕获证据登记oh_lock_baseline_gaps.json。

新库build/perfsage-oh-lock-context-20261016.dll严格构建并实际调用，SHA256 c04d50c8394e2c734dbe14686b2cb171fb60bb9df41d37cb214d26a3e9d72f99。132项原生及204项集中验证通过；2000任务注册0.622秒、100次有界查询0.024秒是合成局部测量，不代表实际吞吐或4000份SLA。现有Trace无该FFRT锁恢复的真实正向捕获，不能宣称真实根因闭环或生产质量验收，未自动启用通道、替换默认库或重启服务。

用户明确授权每日研究无上限，故daily_calls与daily_token_reservations支持显式null，本轮离线配置双null，在线配置和初始化保守默认值不变。仍保留单次输入／输出、超时、域、用量异常熔断与最多一次记账，不清除原16次预算记录。取消日限后实际追加Ark RuntimeLock头文件与构造器两次模型研究，已由Codex核验并记录no_observable_rule：非NDEBUG条件GC不能推及release，runtime WAIT不能冒充调度Sleep，没有holder发射则不增加猜测规则。累计18次真实调用、15份模型提案、3次格式失败，尚不代表430片段全部研究完；另有一份明确标注为Codex直接源码审查的提案，不冒充模型调用。

## 2026-10-16 完整原生迁移：三 Agent 设计与接口声明

按用户要求，三个 Agent 由用户自行分配，主 Agent 只负责总设计、共享接口和后续
统一集成。新增 `docs/native-analysis-completion-plan.md`、三份独立任务书及主 Agent
任务书；`native/analysis_unit_contract.h` 提供来源／范围／紧凑证据／比较／调查／
收据的共享声明和独立整单元 ABI 设计，未提供实现或改变当前生产入口。

职责区分为 Agent 1 事实与范围、Agent 2 查询与调查、Agent 3 操作／比较／验证／统计；
主 Agent 管理单元控制器、绑定、控制台和 run_trace_vnext、生命周期、构建及最终验收。
特别明确基础帧全集不受问题操作白名单过滤，比较前测量／比较后调查，全局收据归并
不在 Python 重做计算，启动／Excel／续查不能遗漏。同步架构契约、迁移计划和权威
UML；设计声明不视为完成门禁通过，不变更分析结果、冻结基线或业务缓存版本。


## 2026-10-16 原生依赖交付合并与集中验收（第 3／5 项仍未全部完成）

Agent 1 的 SYS 事实构建和 Agent 2 的等待链模块已接入迁移会话，Agent 4 的对照测试
已纳入集中检查。依赖源按 Trace 注册一次，复用根窗口线程索引；多段贡献分别查询，
不扩成包围区间。修正空调度访问函数选择、多 Sleep 聚合成员索引和候选影响字段三项
集成缺陷。原生依赖 smoke、wheel 安装态实际等待链调用、架构模型生成及 diff 检查通过。

候选 v4 集中检查为 141 passed / 1 failed，不是全仓回归通过。唯一失败是迁移完成
门禁，明确要求完整用例对比和补充调查收据；未改标记、未 xfail、未更新冻结输出。
在用生产 Python 求解路径未删除，控制台／run_trace_vnext 未切换到新会话。

同两份真实 SYS，各解析全部事实再调查一个冻结窗口：旧／新耗时分别
107.215／24.859 秒、92.105／25.152 秒；进程树峰值 RSS 分别
1,671,954,432／1,784,123,392 字节、1,374,638,080／1,448,873,984 字节。
事件数、窗口状态／未知量、首根因 state/mechanism/status/candidate_impact_ns/function
相等。内存增加约 6.7%／5.4%，不能称为内存优化；机器和 OS 缓存未受控。
这不是自动找帧、操作／版本对比、完整报告／恢复的全任务端到端验收。
产物、可复现命令和真实未完成项见 [集成交接](native-analysis-integration-handoff.md)，
审计数据在 `outputs/native-integrated-20261016/`。

## 2026-10-16 原生单次会话：第 3／5 项集成中

新增原生 EvidencePacket，向现有帧／机制／补充／公开机制内核交付 Java、D、IO、
优先级、中断、GC、网络及函数机制的紧凑证据。ABI 2 传入平台与既有策略阈值；
Python 仅编码冻结请求、执行一次并读取最终文档。修正原型的八槽函数结果缓冲、
网络机制编号与 marker 完整性准入；每来源／线程只建一次查询索引，复用多窗口，
调度和频率按二分范围查询。公开机制只提取共用头文件，未改变原生产规则。

候选与参考解析 DLL 已构建，原生会话专项 20 passed。扩大检查发现两项旧路径问题，
已在改造前 DLL 复现，未改冻结基线：嵌套 Sleep 详情子机制为 unknown；无文件身份 IO
的冻结哈希不一致。前者需与依赖迁移核对，后者需核对已有 IO 业务变化，不直接判为
无效测试。wheel 已从精简发布暂存目录构建；旧 pip 19 整仓复制会包含工具链，已停止
该尝试并清理其临时副本。完整记录、接口与未完成门禁见
[集成交接](native-analysis-integration-handoff.md)。

尚未接通自动找帧／Fence／启动、完整依赖／联合线程／操作对比、恢复与生产路由，
结果仍明确 production_ready=false。没有删除生产 Python、切换服务或宣称真实 Trace
全链路性能改善。不得以专项通过代替完整行为等价与同批真实输入的耗时／RSS 验收。

## 2026-10-16 SYS 原生解析耗时排查

两份真实 SYS 隔离测量：自有 TextTraceSession 构建事实 70.82/67.74 秒，官方构建并导出 SQLite 37.43/31.80 秒；自有 facts 运行中 C++ batch 仅 2.44/2.46 秒。主要开销位于逐事件 Python 交付、语义状态机及事实索引构建，不能将纯解码 3.1 秒与官方完整导出作为等价速度比较。Trace Streamer 也构建事实，区别在原生构建及数据库交付；两者事实能力尚未做完全等价对照。当前 SYS 入口优先官方，失败回退的尝试时间须另计。

新增隔离诊断脚本 scripts/benchmark_sys_parse_stages.py，八项真实阶段测量完成，产物 outputs/sys-parse-stages-20261016/result.json。环境、范围、源码依据及复现见 [排查记录](native-sys-parser-performance-audit.md)。OS 缓存未控制，未做 Linux/4000 份规模验收，不将单次结果作为吞吐承诺。仅增加诊断与文档，没有改解析实现、ABI、缓存或服务，也没有恢复暂停迁移。当前实现为页目录排序及事件堆合并，修正本记录早先“全事件排序”的笼统表述。

## 2026-10-15 Luna 异步端点补充核验及实际原生路径

3项提案36段证据、输入契约39段外部证据逐段与固定HiTrace/官方Gitee SmartPerf commit/blob核验一致；两项旧PerfSage工作树引用仅为历史上下文。沿原演进门禁登记，source_verified不等于发布。详情位于 luna-r03-ffrt-endpoint-followup/codex-implementation.json，原始三份研究未修改。

C++ trace_lexer在同次扫描保留原始S/F到既有resource section，不因无Begin或旧span配对失败而丢失观察。compact与旧文本入口只运输原文，官方DB入口补回cookie/exact name/DB行引用；不把callstack行当原始行号。新增create_observed与async observation ABI 1，C++做完整signed int64解析、点/区间校验、一次注册索引及半开查询；名称/原cookie由有界结果访问器交付，句柄释放前复制完。输出观察而非新ready/terminal/等待根因，未重写Python配对规则、推断生命周期或做低位gid关联。共用scenario/FFRT上下文已接入；首根因/五状态/调查预算不变。

构建 build/perfsage-public-async-observations-20261015.dll，编译摘要与public-mechanisms/7-async-observations吻合。新增端点事实需要显式升级text parser/official adapter身份，避免复用未收录或cookie被置空的旧缓存；索引布局未变。契约/UML/内部Agent ABI清单同步，114类校验通过；没有声称私有SDK已可调用。

首次扩大验证448 passed/10 failed/1 skipped（166.74秒），保留 outputs/public-async-observation-validation.xml。新用例误用了不存在的functions方法，改为现有iter_functions，未改业务预期。8项旧native_trace失败以旧DLL复现：2项原进程归属/fallback字段比较、6项list/tuple调度行类型差异，见 outputs/public-async-old-library-countercheck.xml；不扩展到其他窗口的旧行为整改、不改冻结断言。另1项spawn受Windows管道权限限制，相同原断言在允许环境1 passed（4.50秒），outputs/public-async-spawn-recheck.xml。

修复后相关原生/输入/调查/官方DB集中复验345 passed（160.94秒），outputs/public-async-observation-final-validation.xml。合成文本通过真实C++索引/查询保留孤立F，合成官方schema数据库通过真实适配/C++保留signed cookie和row ref。两份真实Trace的32范围原六类机制一致、IPC观察44/10，但async正向0；不能宣称真实新端点或全报告验收。30000合成端点源注册0.2579秒、1000次单点查询0.1127秒，仅有界源索引测量，不宣称整任务提速。服务/默认库未切换，后台/模型未启动，未删除真实输入。

## 2026-10-15 操作页执行丢失修复

修复同用例执行跨辅助目录混入候选；操作展示不再被目标故障操作集合裁剪，正常目标基础解析事实保留至本批次操作对比完成，跳过根因深查。局部与总报告共用 FrameDisplay，仍维持 20,000 帧上限，改按来源操作分享名额，全部执行保留 coverage 记录与页面占位。分批补充行为发现和对齐诊断完整合并。新增 stage=operation_execution 和 stage=operation_alignment_execution 逐来源执行日志，明确 raw 是否存在、时钟与未匹配原因。无证据不标正常，不修改首根因和统计口径；有操作目录的派生指纹更新，解析缓存版本不变。

主调用链已移除 problem_operations 白名单构造和传递；project_frames 的旧关键字仅作为显式兼容参数接收，不再过滤展示。正常目标仍基础解析，无操作目录时保持既有早释放行为。分批发布直接消费已提交的操作帧与覆盖收据，不在 raw 已释放后重新投影，避免多余的零帧诊断。

最终六模块集中验证 62 passed、2 skipped（Windows 不支持创建目录符号链接）；22 项时钟与半开区间边界验证通过。补强版本下载用例后，真实 HTTP／辅助工具／目标基线两执行路径与正常目标不触发根因查询的两项验证通过，与前述结果重叠，不累加。结果位于 outputs/operation-execution-fix-delivery-20261015.xml、operation-version-two-executions-20261015.xml、operation-clock-boundaries-20261015.xml。运行命令为 PYTHONPATH=src;tests，outputs/workbench-local/venv/Scripts/python.exe -m pytest，模块为 test_operation_execution_coverage、test_vnext_operation_report、test_scope_index_efficiency、test_target_admission、test_version_operation_diagnostics、test_case_execution_pipeline；时钟模块排除独立的旧 real_run 反复读取已覆盖结果测试。Windows 多进程回归在沙箱外执行，使用现有 build/perfsage-public-async-observations-20261015.dll；本次没有改动 C++。旧 fixture 的应用主线程 PID/TID 不一致与缺失新建任务 dataset_roles 已修正，未放宽业务断言或重建冻结基线。

合成展示规模验证：4,000 个执行、200,000 个已匹配帧，保留 20,000 展示帧，4,000 个执行均有展示，计入 180,000 省略；开启 tracemalloc 时耗时 6.576 秒，Python 分配峰值约 24.3 MiB，仅代表报告选择器，不代表真实 Trace 解析或端到端效率。产物 outputs/operation-display-scale-20261015.json。用户内网 130 多条丢帧的原始任务尚未取得，不将合成通过宣称为该任务已全部匹配；更新后需用逐执行日志复核。未重启服务或改写历史报告。

## 2026-10-15 SYS filemap 原生按需补取落地

现有 sys_decoder.cpp 增加 filemap ABI 1，原 decoder ABI 2 兼容。C++ 扫描页时跳过无关 payload，仅解码并排序 filemap 数字列；Python 装配元数据、窄绑定、写私有导出表及查询窗口。官方调度/调用栈不重写，bundled Trace Streamer 未改。补取失败显式 unavailable，不启用 Python 全量兜底、不否决 IO 状态根因；导出与事实缓存身份同步升级。

真实 158501497/130768750 字节 SYS 扫描 2840204/2341843 个事件，保留 137876/178961 条 filemap，时间/线程/CPU/dev/ino/order 与旧 C++ 全事件读取过滤后的哈希一致。首轮扫描装配 8.289/2.446 秒，旧全事件读取 33.097/29.340 秒；OS 缓存未控制，不能称为完整解析或报告提速倍数。158 MB 正式导出新增提取与落表 2.265 秒，137876 行及索引占 7925760 字节；复用导出不重扫。该轮官方执行 53.140 秒、原有索引 8.750 秒、总准备 65.872 秒，不与历史不同轮次直接比较。

实际主线程 15356 在 [152207562000,152212268000) ns，经官方状态、补取事实、共享查询与原生根因链给出 supported io_blocking，文件 dev 260:79 ino 0x1，2 次观察，折算 IO 2894792 ns，未使用 io_map。文件观察位于 IO 等待边缘，沿用整帧同线程关联和估计标签，不称为文件精确耗时。

build/perfsage-sys-filemap-20261015.dll 完整构建、实际加载；原生/IO 相关 44 项通过，增加 optional-failure 行为后新文件 7 项通过。证据 outputs/sys-filemap-tests.xml、sys-filemap-final-tests.xml、sys-filemap-benchmark-20261015/result.json、sys-filemap-real-export-20261015/result.json。默认库和服务未切换。

并发模拟发现既有 Windows 缓存租约 bug：os.kill(pid,0) 会发 CTRL_C_EVENT，导致自身误中断。局部改为 OpenProcess/GetExitCodeProcess/CloseHandle 只读探测，非法 PID 不探测进程组、权限不足保守保留租约；POSIX 有效 PID 行为不变。新增 5 项行为测试通过，非分析职责留在 Python。修复后官方适配器/进程探测/缓存流式回归 59 项全部通过（148.42 秒），含同源双线程只导出一次；证据 outputs/sys-filemap-official-fixed-tests.xml。真实导出复用另以禁止再次调用 extract 的探针验证，0.089 秒完成且没有重新扫描。

## 2026-10-15 Luna R03 FFRT 调研复核与调用点落地

已复核4条提案16段源码及观察矩阵25段源码，固定commit/blob/原文均一致，经现有演进源码门禁登记于 outputs/evolution-luna-r03-review；仍仅表示源码核验，行为验证单独登记。固定tree的ASYNC_BEGIN只有宏定义。矩阵wake-fast的“发点后返回”描述不准确：pending为true在发点前返回，否则发FFWK后继续循环；不入队边界仍成立，不把该文字作为因果证据。

C++新增FFBK十类已核验调用点观察，借现有源生命周期注册、按线程有序点索引和二分查询，追加五列block_sites ABI 1访问器，既有四列/执行上下文布局不变。完整uint64 gid和PID incarnation关联只声明同一任务身份，不能据此声称真实挂起、wait interval、锁owner或依赖。重复点保留，缺失不推断未阻塞，limit<=256超限有诊断。Python只运输同族marker、绑定/编排/投影；公共查询与FFRT CPU解释已接入，测量/首根因/预算不变。

新库 build/perfsage-public-ffrt-block-sites-20261015.dll 构建通过；277 passed（17.18秒），新增27项，证据 outputs/public-ffrt-block-sites-validation.xml。两份真实Trace的32范围原六机制数值及marker索引一致，IPC观察44/10，FFRT执行和block点均0；真实正向FFRT验收仍缺，不把合成用例当作真实采集或全报告验收。二次探针增加block计数，旧探针产物保留；记录 outputs/public-ffrt-block-sites-source-probe-v2.json。两份源注册0.0395/0.0182秒；原生微调用时间为参考0.0365秒、候选0.0340秒，仅作有界验证，不宣称整任务提速。

baseline升为public-mechanisms/6-ffrt-block-sites，编译摘要、契约、UML和内部交接ABI清单同步；UML114类通过。Luna四份原始研究未修改，新增 codex-implementation.json 记录接纳边界。没有扩充未被输入证明的R/B/F/P状态规则；19份研究向量并非全部已实现。剩余HiTrace/官方TraceStreamer端点保留与cookie编码问题，已形成独立小任务单 luna-r03-trace-sink-followup.json。服务、默认库、模型和后台演进未自动启动；其他窗口改动保留。

## 2026-10-15 FFRT 唤醒上下文与下一轮研究

public_lifecycle 新增 task_context ABI 1 访问器，原生命周期 ABI 1 四列不变。C++ 共用严格 FFRT marker 解析，以进程 incarnation/gid 对执行段关联上一片段和间隔内 FFWK 观察；多个标记不任选，不把CoWake前置点或无入队fast path当Ready。Python仅装配／投影，实际公共查询和FFRT CPU解释携带上下文，首根因及测量不变；不增加配置、在线源码研究或模型调用。

Clang构建 build/perfsage-public-wake-context-20261015.dll；250 passed（16.07秒），outputs/public-wake-context-validation.xml。新增15项行为含跨进程、未知actor、格式/溢出、异步/不完整、多个唤醒、窗外上下文及实际公共查询投影。两份现有Trace的32范围原六类机制结果一致，IPC观察44/10；FFRT正样本仍缺，未据合成测试宣称真实FFRT验收。原生微调用本轮参考0.0200秒、候选0.0214秒（各100次/范围），这是噪声量级的上下文能力验证，不宣称整任务提速。源注册0.0384/0.0128秒，未做4000份吞吐测试。

新增 public_ffrt_wake_candidate.json 的两段固定源码经现有 evolution.import_proposals 核验通过，记录位于 outputs/evolution-ffrt-wake-review，状态仅source_verified_pending_behavior_review、不自动发布；原生行为证据独立保存。baseline版本升为5-ffrt-wake-context，编译摘要同步，解析缓存不变。UML FactIndex同步并渲染校验114类通过。

Luna下一轮交接为 docs/architecture-v1/luna-r03-lifecycle-addendum.json，含明确的16份输入文件、OH6固定源码、六个研究问题及四份交付物。逐任务ready/terminal与等待身份未知，不编造补齐。运行服务、默认库与后台研究未切换；不覆盖其他窗口暂存和修改，不提交真实Trace。

## 2026-10-15 公开生命周期与多层等待链接通

新增 C++ public_lifecycle 模块，源注册／上下文关联／索引查询与 scenario 根因裁决分离。原始 Binder 事件直接构造四端点观测链，检查同步 flags、actor incarnation、目标身份、嵌套上下文与实际等待交集；支持已观测回调、非重叠事务号复用，缺失／冲突／损坏上下文不推测。保留相容显式 lifecycle，避免重复派生。服务 Sleep 时可按已证明的上游 IPC 继续查询，FFRT 等显式任务等待也复用该入口。

FFRT 提交／普通及 executor 执行点采用一个共用 C++ 解码器，按 PID+进程生命周期+uint64 gid 关联分段执行，不把提交到执行间隔当排队、不把执行片段结束当完成。Python 仅装配源事实、管理句柄和预算内 IO 队列，worker 查询提取为一个 helper，复用现有原生调查树。修复原投影覆盖多层 investigation_parent 的信息丢失：新链保留完整 investigation_path 和真实上游叶子；旧无新增链的投影不变。

事实 generation 拥有索引，pickle 清空运行句柄。仅打包 Binder 参与线程调度，C++ 留存可证明调用方区间；注册临时列不长期驻留，重复查询不重新序列化 Trace。调用／调度／执行段查询使用二分及前缀最大结束索引。原首条根因、原显式记录顺序与总查询额度保留；新追加调查升级 public-mechanisms/4-lifecycle 并进入既有分析身份，解析缓存不变。源码发行清单、绑定、UML、内外事实契约与内部 Agent 任务包同步。

Clang C++17/O3/Werror 构建 build/perfsage-public-lifecycle-release-20261015.dll；统一 235 项通过。两份现有 ftrace 的源级探针分别关联出 44、10 条满足当前契约的观测 IPC 等待链，本轮最终并行验证时注册约 62ms、22ms；不是 54 个已确认根因。原六类公开机制的 32 个抽样范围对照一致，新生命周期与 task→IPC→数据库链由原生正反例及共用查询／调查路径验证。两份真实样本未命中 FFRT 生命周期，原有完整性警告保留。微测量输出见 outputs/public-lifecycle-release-source-probe.json，不宣称全任务性能提升或完整报告等价。

收尾去除不完整 Binder 输入反复遍历活跃栈的平方路径，改为按 actor 的损坏事件有序索引并在完整链收敛时二分核验；调用方索引只留等待状态，FFRT 观察 ID 按进程／生命周期／gid 确定排序。30000 个未完成发送的合成压力样本，真实旧／新 C++ 源注册（含相同 Python 输入装配）约 7.11s→1.09s，约 6.53 倍；两边都返回 0 条等待所有者。该收益仅针对损坏输入的注册热点，不能当成正常任务或 4000 Trace 提速比例。输出见 outputs/public-lifecycle-damage-benchmark.json。

未切换默认库或重启服务，未提交 Trace。驱动完成点、FFRT 单任务 ready／terminal 和缺失事件完整性证明仍不补造；源码中的聚合计数不能替代单任务时间。未完成 4000 Trace、真实 FFRT 生命周期或正式集群验证。

## 2026-10-15 IO 核心分支不能被 Running 待确认遮蔽

修复共享报告选择只检查 hypotheses／validation_hypotheses、忽略 state_analysis 已确认核心分支的问题。已有 supported 主根因保持原对象、名称与顺序；仅这些均未确认时展示已选中或已批准切换调查的 supported 分支，禁止未选中小状态和模型候选晋升。计算结果和原始 findings 不被改写，普通／Fence／启动消费共用 results 选择。窗口详情在必要时保存 original_hypothesis 审计，并用既有 wait_impact_ns 恢复 IO 已计影响。主根因和补充根因都传递既有 io_detail，JS 在每条 IO 结论下展示路径或 dev ino、请求次数和折算影响，不再丢失补充结论的其他文件明细。说明文字明确估计口径，不声称精确文件读写时长。

根因和文件分摊仍由已有 C++ 内核负责，本次仅修复已确认结果的可见性和序列化／展示；没有新增 Python 归因规则，没有重新计算 IO 权重、余数或贡献总量，没有新增配置、原生 ABI 或组件依赖。对外已有 io_detail 字段复用，新增窗口 original_hypothesis 为可选审计字段；契约与迁移记录同步，类图关系／公开方法签名保持原样。

使用当前实际原生库 `build/perfsage-public-lifecycle-final-20261015.dll` 集中验证：IO、状态组合、映射集成、分摊守恒、结论归并和报告合同共 103 passed / 1 failed，记录 `outputs/io-core-state-final-validation.xml`。唯一失败是 provisional 冻结摘要；使用修改前选择器和去掉本次 IO 明细投影的适配器在独立进程重现完全相同实际摘要 `0ae0c976...38335`，见 `outputs/io-display-before-validation.xml`，未重生成冻结基线。Node frame_key_evidence 用例通过。新增原生行为组合为 450 ms 总时长、254 ms Running、142 ms IO：无函数覆盖仍展示 supported IO；两个原始文件身份按 2／1 请求分配后贡献总和恰为 142 ms，主线程及窗口明细保留，已有 Running 首根因不变，缺少请求时不伪造文件根因。未自动打开报告、部署或重启服务，真实远端帧仍需用户提供对应 JSON 验收。

## 2026-10-15 公开 IPC／FFRT 原生接通

不是只保存研究候选：C++ public ABI 2 在当前分析线程内，对完整同步 FFRTex_task 点与 Running 求半开交集、并集合计，追加带上游源码位置及建议的执行贡献。C++ scenario ABI 2 接收原始 IPC flags，在原生整帧调查树中阻止单向调用被当作远端业务／回包等待；Python 仅装配字段、校验输入及投影诊断。缺 flags 的旧显式生命周期保持行为，已知 flags 的原生契约错误不静默绕过到 Python。新规则不重写首条根因；异步、提交、唤醒点及缺事件不充当执行证据。

public-mechanisms/3-ipc-ffrt 绑定新增源码与编译摘要并进入现有分析身份，解析缓存不变。内部 Agent 交接包列出真实数值 ABI 与 schema 资源，private SDK 仍标明未实现。UML、契约、迁移和公开覆盖账本同步，IPC／FFRT 只标记子机制验证，不标记整个主题完成。

使用 Clang C++17/O3/Werror 构建 build/perfsage-public-ipc-ffrt-final-20261015.dll，显式加载该库统一验证 158 项通过。现有 donghu.ftrace 与 donghu_tieba_frame.ftrace 各取 16 个范围，对比上一版库的原六类公开机制，32 个范围数值及标记索引一致；这些样本未命中新 FFRT 执行机制，新能力的原生正／反向与整帧路径由合成事实验证。样本存在原有 Trace 完整性警告，未掩盖或修改。探针累计 3200 次调用：旧库约 23.87ms、新库约 23.20ms，仅属有界内核微测量噪声范围，不宣称整体提速。报告在 outputs/public-ipc-ffrt-real-regression.json。

本轮未切换默认库、未重启服务、未提交 Trace；新绑定需要重建并重新加载原生库。未验证 4000 Trace 整体耗时、完整报告等价、真实新增机制命中及私有插件装载。

## 2026-10-15 IO 原始 dev／ino 展示

核实共享 IO 引擎已有 raw_dev_ino 回退，路径未映射并不阻止原生归因。修正标签装配优先保留请求或 raw_identity 中的 ino_text，避免将 Trace 原始数字文本重新编码；旧版仅解码整数的显示兼容方式保持。缺少请求时的候选原因改为缺少可关联 IO 等待区间的原始 dev/ino 请求证据，避免误称路径转换失败。主线程／上游依赖共用既有规则、数值分摊及报告投影，TOP1 与其他文件均保留原始身份，不扩展请求时间关联范围。此次只调整输入标签及报告提示，C++ IO 分摊职责未新增或覆盖，ABI、缓存、类图接口不变。

显式使用实际原生库 `build/perfsage-public-ipc-ffrt-final-20261015.dll`，原始身份专项、映射集成、分摊守恒／冻结行为对照及既有引擎回退用例共 25 passed，记录 `outputs/io-raw-identity-validation.xml`。覆盖转换未启用／未解析／失败／空映射、原始 inode 文本、主线程及依赖线程详情、其他 IO 文件表和完全缺失身份。初轮误用旧库触发 Scenario ABI 不匹配，已换当前构建后通过，未绕过 ABI 或修改冻结基线。未重启服务或修改真实 Trace。

## 2026-10-15 P5/P6 内外演进契约与公开覆盖账本

本轮仅修改离线研究、提案交接、准入和架构契约，不增加 Python 根因决策或恢复无关迁移。公开／内部用同一 evolution 工具、隔离配置与账本；核心、私有源码、运行资产分目录。新增 Analysis IR／manifest JSON schema、结构与授权验证、私有实现任务包和冻结命令检查入口，同步 UML。私有 Agent 只拿源核验候选，不能从 source_verified 跳过因果／行为／发布门禁。

公开基石不以 R01 或仓库扫描计完成，新增 14 主题覆盖账本。IPC／FFRT 三个候选的 6 处原文在固定 AOSP16／OH6 Git 对象上核验并通过实际提案导入，候选未激活为线上规则。统一 64 项 IR、提案、预算、交接与架构测试通过；类图 114 类型引用校验通过。修复导入器不接受点分机制命名空间的问题，原有简单身份仍可导入。未执行内部 LLM、Linux 隔离编译、原生扩展加载、生产发布或真实 Trace 性能验证。原生 SDK／隔离宿主／独立验收与激活闭环仍待实现，脚本不能冒充这些能力。

## 2026-10-15 donghu Fence 有界反推及帧前取证

按用户真实例子修改 Fence 范围计算：输入两端按 Fence 开始时间找锚，经 ID 关联 CompThread；使用 CommitLayers 有效 now: 信号时刻找之前最近开始的应用帧，允许其与延迟的合成回调短暂重叠，但必须在关联 Fence 返回前完成。起始应用帧找不到时，不丢弃终端帧；以起始锚前两次 Fence 结束为下限。候选、帧前查询和图的左边界受该下限约束，不再另起一次越界 pre_frame 调查。FrameApplicationRange ABI 2 与关联指纹 /3 已接入 engine 现有身份装配，保留本轮之前已在工作区的可选 rate、uint64 transaction identity 改动。

忙碌帧前准入局部迁入 perfsage_busy_frame_scope，Python 只查询与装配；纯 Sleep 不晋升长帧。长帧通过共用根因引擎分析主线程帧前加 doFrame，无匹配 RenderThread 时不联合 RenderThread／CompThread 根因，有精确匹配时沿原组合点加入。perfsage_window_submissions 统一终端与前序提交分类，长帧不输出应用未送显解释；短帧区分末帧未提交和末帧已提交但前序未提交。查询与图可以保留上下文事实，不能把邻近线程算作已匹配根因。结论 ID 继续由前轮共享原生注册表维护。

最终实际构建 `build/perfsage-fence-signal-range-20261015.dll`。集中回归 122 passed / 13 failed，`outputs/fence-signal-validation.xml`；使用 HEAD 旧 Python 和先前原生库、配套 HEAD 机制基线在独立进程核验，旧版同样 13 failed（`outputs/fence-before-clean-validation.xml`），失败集合完全相同，没有新增失败，不改写冻结基线。这些旧失败包括已退役 decision_override 签名、旧长／多帧选择预期与旧图查询边界断言；未在本需求扩展修复。新增有界回溯、信号与回调重叠、无 Renderer 的主线程长帧、纯 Sleep 和两种提交分类用例通过。UML 04-kernel 已生成并验证。带 Python 绑定的微基准：四个 Fence 及两帧范围查询 200 次，平均 0.4878 ms；忙碌间隔 2000 次平均 0.0706 ms，不是端到端 Trace 性能。

实际读取本机 `F:/Pythonproject/trace/donghu.ftrace`，输入 13762951～13762985 ms，确认锚为 350350／350351，对应合成为 475881／475883，终端应用帧 641508；起点应用帧缺失，截断于 350348 结束。范围为 13762918.574～13762973.498 ms（54.924 ms），doFrame 自身 36.027 ms，帧前 18.897 ms。实际结果命中长帧，根因为 measure高负载，主线程独立取证，无 android_frame_scope／frame_composition_scopes，无越界独立 pre_frame 分析。报告与原始窗口结果仅写入忽略的 `outputs/donghu-fence-bounded-preview/`，未提交 Trace、未自动打开或重启服务。

## 2026-10-15 自演进离线提案交接门禁

补齐 Python 离线 IO/研究编排职责：`evolution.review` 提供导出增量包、导入 Luna 提案、来源核验；`EvolutionStore.candidates` 按正文摘要去重保存提案和独立来源复核状态。仓库仅来自服务端配置及 include 范围，核对 commit、普通文件模式、blob、仓库来源、原文和精确连续行号。拒绝路径穿越、伪造仓库、错行/伪造摘录和内部域越权；关闭 Git 懒拉取和 replace-object，缓存已读 blob、提交可用性与 origin。源码、Git、网络 IO 均在短数据库事务外。此处不是已迁移的在线计算职责，不新增 C++ 规则或恢复其他迁移。

脚本新增 export-research/import-proposals/review-candidates，导出默认仅 public，预算延迟项可供人工研究；模型研究和手工导出共用已有库存，不重复扫描源码。导入已核验状态固定为 source_verified_pending_behavior_review，不自动通过因果/行为审查、不写 releases、不热装载在线内核。内部导入/导出分别显式授权，默认不处理。原有配置与后台服务不自动启动或修改，周发布版本管理仍暂缓。

18 项集中测试通过：幂等、原文/行号/摘要/来源篡改、危险路径、内部域隔离、预算延迟导出、无发布副作用、CLI 实际调用和 CRLF/空行边界；记录 `outputs/evolution-review-delivery-validation.xml`。实际导入 Luna R01 补充包 4 项/80 条证据，全部来源通过；重复导入仍为 4 条候选、0 模型调用账目、0 发布记录，位于 `outputs/evolution-review-smoke/state`。06-code-evolution UML 110 类校验通过。本轮未修改分析计算、不改变已有根因、不切换服务；仍缺独立因果/行为评测和批准发布闭环，不能标为 P6 全部完成。

## 2026-10-15 原 9 项 Fence 回归失败修复

9 项并非九套根因规则出错。共同原因是 `native/fence_chain.cpp::classify_marker` 将 `rate:` 错当作 CommitLayers 的必要身份字段：`CommitLayers vsyncId:98` 前驱被丢弃，导致 Fence gap 起点为 -1，窗口不生成查询；新一轮无 rate 的提交也被丢弃，导致旧应用内容复用诊断缺失。因此批量三阶段、无 RS 的直接路径、整链范围，以及 Running/Runnable/IO/阻塞/纯 Sleep 五种帧前范围断言共同失败。

修复在既有 C++ 共用分类器完成：保留 CompThread_ 线程、准确点位形状及 vsyncId，rate 可选；不接纳 bookkeeping/相似名称/无身份点位。Python 不新增准入规则。ASSOCIATION_VERSION 进入分析 fingerprint 以免复用漏前驱的旧结果，解析缓存不变。`tests/test_reverse_fence_chain.py` 原有所有代码和断言保持，仅新增 18 行、5 项正反例。

新原生库 `build/perfsage-fence-marker-fix-20261015.dll` 构建通过。统一回归 156 项：154 passed / 2 failed，记录 `outputs/fence-marker-fix-validation.xml`；其中 reverse_fence_chain 原 17 项（含原失败的 9 项）及新增 5 项全部通过。另外两项是 `test_frame_composition_scope::test_composition_can_supply_the_same_frames_root_and_evidence`（insufficient 而非预期 supported）与 `test_window_gap_scope::test_window_ending_in_gap_uses_next_same_thread_frame_identity`（选择 1 而非 2）；在修复前 `perfsage-r01-research-v2-20261015.dll` 也分别复现，未改其断言，不列入本次原 9 项已解决的范围。不能声称所有窗口回归已通过。

500 次本机微基准：resolve 平均修复后 0.3934 ms、修复前 0.3291 ms；修复后恢复原来丢弃的前驱处理，gap_start 从 -1 恢复为 5。仅边界微测量，不宣称加速或代表真实吞吐。没有真实 Trace/4000 份验证，未切换服务默认库、未重启。

## 2026-10-15 R01 绘制与送显研究落地

复核 Luna 首批及补充产物，固定四个上游组件提交；`scripts/verify_r01_research.py` 检查 30 个文件 blob 和 80 段连续原文，均吻合。核验 BLAST BBQSurface 覆写和 exact frameNumber 元数据通路，纠正从 Surface 默认 BAD_VALUE 推断所有路径不通的错误。该源码事实不等于目标设备运行路径或成功送显。

`native/transaction_identity.h` 为 Fence 链与公开命令解释共用的原子 PID/uint64-index 解析，不再使用正则提取有效前缀后忽略坏尾部。最大 uint64 不经 signed stoll，Python 投影为十进制字符串；截断、重复、溢出及非法成员整体不关联。`public_mechanisms.cpp` 增加 CommitLayers 任务内实测 Running 的阶段解释，保持未提供 Repaint、Fence 信号、排队身份时不推断完成或排队原因。计算在 C++，Python 只装配及投影。

公开机制基线为 public-mechanisms/2-r01，加入分析 fingerprint，绑定规范化数据摘要。命中后从离线基线携带源码提交、blob、符号、行号及调查/验证建议；不在分析时联网调研或调用模型，默认仅上游参考，不批准设备代码修改。结论归并/外存摘要保留 code_guidance，报告安全过滤官方 HTTPS 链接并折叠展示。未覆盖外部 Trace，无原始数据删除、服务切换或自动打开报告。

原生完整构建产物：`build/perfsage-r01-research-v2-20261015.dll`。实际绑定该库运行 R01、公开机制、共用调查及结论归并 105 passed，记录 `outputs/r01-final-validation.xml`；Node 的 r01_source_guidance 和 frame_key_evidence 两组通过，04-kernel UML 校验通过。完整 Fence 历史套件 8 passed / 9 failed；同一当前 Python 树绑定旧 `perfsage-conclusion-id-v3-20261015.dll` 仍为同样 9 项失败，未重生成冻结基线或扩大修改。需要单独排查既有窗口选择/复用诊断的回归，不能据本批测试宣称完整 Fence E2E 已通过。

本地微基准（1000 次）：32 条事务批次经 Python 装配+原生解析+结果投影均值 0.3588 ms；单个阶段解释含源码指导投影均值 0.0682 ms。只是本机边界开销，不是 4000 份 Trace 吞吐或相对旧实现的加速证明。产品 ReceiveVsync/Marsh 发射源、Fence 稳定身份及卓易通桥仍缺证据，保留既有设备路径，不新增猜测关联。本轮不扩展每周版本管理设计。

## 2026-10-15 单帧根因 ID 唯一

按最新要求取消结论去重中的 scope、线程、锁组、请求及 marker 完整性分区，单帧同一规范 root_cause_id 只输出一条。C++ ConclusionMerge ABI 3 负责统一归并及通用根因升级后的闭包收敛；Python 装配实际归属和证据并保留多来源详情。Java 锁旧归并函数及窗口按标题／ID 预先筛选已移除，避免另一条路径丢失证据。修复规范 ID 被旧 state_hypothesis 覆盖、单条原始来源 ID 在重复合并时迟到追加的问题。报告增加折叠的来源证据，说明帧内／上游／未确认关联及实际 TID；模型候选仍单列，不把标签归并当成新增因果证明。

原生构建：`PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m perfsage.vnext.build_native --output build/perfsage-conclusion-id-v3-20261015.dll`。集中回归显式指定该 DLL，结论、锁组、状态、双帧、问题概览、报告资产及阶段解释共 202 passed，JUnit 为 `outputs/conclusion-id-v3-validation.xml`；三组 Node 报告用例通过，04-kernel UML 验证通过。没有重生成冻结基线。

对已保存真实结果 `outputs/jr1008/workspace/review/analysis.json` 重投影，4 个问题帧、10 条结论的帧内 ID 均唯一，4 条包含合并证据。使用 HEAD 原实现和先前 ABI 2 DLL 另进程对照，四帧原第一条名称、rank 和已计影响均保持。实际原生调用 128 条混合归属同 ID、重复 2000 次，平均每批 0.0539 ms；该数值仅是归并内核微基准，不代表 Trace 分析速度。预览及核验数据位于 `outputs/conclusion-id-v3-preview/`。未部署、未切换服务默认库、未重启或自动打开报告；部署需要构建 ABI 3 库并重新生成报告。

## 2026-10-15 工作台大小分析队列

新增 `analysis_queues` 窄调度策略，由 Scheduler 接入真实启动路径；worker_capacity 只从冻结输入计数。大小队列共享部署 worker 上限并互留容量，不修改已启动任务的冻结分配。尚未展开的输入保守归大队列。仅涉及 Python 接入与运行编排；根因、统计与缓存版本保持不变。验收覆盖阈值、迟到小任务、大任务防饥饿及单 worker 轮换。

集中回归：analysis_queues、scheduler、worker_configuration、job_authority、write_transaction_boundaries、case_selection 六模块 93 passed；修正启动元数据同事务写入并补充单 Trace 延迟数据分配后，前五模块最终 79 passed（两次结果重叠，不相加）。记录：`outputs/workbench-analysis-queues-final-20261015.xml` 与 `outputs/workbench-analysis-queues-policy-final-20261015.xml`。命令使用 `PYTHONPATH=src;tests`、`outputs/workbench-local/venv/Scripts/python.exe -m pytest` 加上述 `tests/test_workbench_*.py`，最终调度验证使用 `--basetemp=outputs/aq15-final`。真实版本路径复核显式指定现有 `build/perfsage-operation-matching-v4-20261015.dll`，默认旧 DLL 缺少 Diagnostic counters 能力时的两项失败不能当作调度失败或删测试处理；切换匹配内核后通过。UML 仅重生成 02-runtime；未重启服务或运行真实内网数据。

## 2026-10-15 操作整体帧匹配与对比页面

修复匹配候选按目标／基线 Trace 隔离、首个来源完成后忽略其余来源、执行 ID 别名缺失，以及用例批次汇总丢失 frame_matching/frame_matches 的问题。完整业务身份按应用、用例、执行、操作聚合轻量帧；来源和线程先约束实际帧定位，重复帧号不能跨源命中。正常基线和正常目标片段提供上下文，一次操作只跑一次共享匹配器。操作目录用已有身份索引建立来源范围，避免原来源×全目录的重复扫描；各侧采用统一操作时钟起点，片段不能各自重新归零。重复出现在多个片段的同一操作事件合并一次，但单一来源内重名重时刻事件和冲突事件仍保留歧义。

新增候选接纳与排序局部迁入 sequence_matching.cpp，Python 只装配已有行为／位置证据及帧头。原生计算前后锚点距离、帧长相似与基线风险辅助；长帧或丢帧不能单独授权匹配，已知点击／生命周期冲突仍拒绝。操作路径缺少原生符号明确失败，不新增静默回退。政策 exact-operation-population/3 进入分析 fingerprint，解析缓存版本不变，不把旧按 Trace 分组的匹配收据当作新结果复用。根因规则、第一根因及应用／用例／操作的统计人口保持原约定。

补充短帧插入测试发现历史点位统计会放大 doFrame 等入口在前序上下文中的权重，导致短帧抢走对应长帧。新增原生 perfsage_operation_marker_weights 排除已观测帧入口的身份权重，保留其定位意义；使用隔离历史库并主动种入 draw 普遍出现的历史验证，不依赖开发机历史状态。新锚点策略先筛选轻量候选，再计算行为相似度；无共同锚点时保留原时间搜索界限。最终构建产物为 build/perfsage-operation-matching-v4-20261015.dll，服务默认库未切换，未部署或重启。

进一步定位到共享特征查询的范围装配：第二、第三个帧之前的初始间隙被错误截在首帧起点，插入短帧会隐藏原本可见的业务锚点。保持 200 ms／最多三个前帧上限，仅修正不足三个前帧时的输入边界；历史统计＋短帧插入正向对照通过。正常基线旧正向夹具原先仅有跨 Trace 同名帧入口，按新“入口不是业务身份”规则补入实际共享业务点位，原匹配／统计断言保持不变，非冻结输出基线。最终原生匹配与展示 34 passed、1 deselected（12.14 秒），双 worker 正常基线 1 passed（16.52 秒）；见 operation-matching-release-proof.xml 和 operation-matching-normal-proof.xml。早期 v3/v4 的失败记录保留，用于记录这个发现过程。

最终完整相关集合 135 passed、1 deselected（24.55 秒，outputs/operation-matching-all-complete.xml），使用上述 v4 实际原生库。最终页面重建与无头浏览器验证通过，预览入口 outputs/operation-comparison-preview/index.html；三类分析、来源展开和桌面／移动端操作图截图保留。此前已确认的两个旧测试问题不因此标为修复，也未更改其断言。

操作展示改为每执行一张目标／基线图，所有来源帧按操作顺序汇总，Trace 来源折叠保存；展示并列不声称逐帧已确认。三类页面共享 scope_comparison.css，统一范围筛选、指标、表格、卡片及移动端布局，不另建统计实现。参考来源见 architecture-v1/contracts.md；权威 UML 与迁移记录同步。原有真实报告只重渲染样式，另有明确标注的合成布局和操作匹配预览，均在 outputs/operation-comparison-preview，未自动打开报告。

验证：149 项组合中 144 passed；3 项因 Windows 命名管道权限失败，在限制外原断言复验 3 passed（36.86 秒）；另外 2 项既有失败在加载原 matcher 的对照中同样复现，未放宽断言或重生成冻结基线（frame_comparison_scope 的旧 scope 精确字典断言，及 operation_report 中 main 非包名线程的旧夹具）。核心及最终冒烟分别 11 passed、16 passed / 1 deselected；新增包括真实 cpp 后端端到端、语义冲突、锚点压过长帧干扰、无锚点不能只靠帧长授权、跨执行隔离、事件去重、时间起点和批次投影冲突保护。100 个合成来源片段、目标 40 个丢帧、基线 31 个丢帧的已知对应全部准确（31 个基线丢帧、9 个较长正常帧），匹配调用约 0.72 秒；这是轻量事实匹配耗时，不是解析真实 100 份 Trace 的端到端时间或真实数据准确率。

证据 outputs/operation-matching-validation-final.xml、operation-matching-parallel-proof.xml、operation-matching-core-proof.xml、operation-matching-final-smoke.xml；现有操作证据／帧排序／根因导航 JS 检查通过。无头 Edge 的三类页面、移动端操作图、来源展开通过并检查截图。真实业务批次的匹配改善仍须使用该批数据重新分析，不能从合成验证或旧结果重渲染推断。

## 2026-10-15 任务按数据来源命名

workbench.job_names 统一处理任务来源名称；创建任务保存名称快照，旧任务按注册元数据兼容投影。版本注册记录服务端目录中的版本显示名称，共享目录取末级名称，Excel 与原始上传保留文件名；对比角色采用分析请求覆盖。任务列表、详情、历史选择和创建响应使用 display_name，原 trace_names 语义不变，新名称可搜索。只读数据库元数据，不扫描共享目录、不请求版本工具，不影响分析内核、统计及缓存。9 项元数据／HTTP 行为测试和既有完整前端行为验证通过；没有重启或部署服务。

## 2026-10-15 用例复选弹窗

将可见的 Ctrl 多选列表替换为用例范围摘要卡片和独立原生 dialog。弹窗提供大小写不敏感搜索、整行复选、全选当前搜索结果、清空、已选计数以及确认／取消；主表单展示已选数量和名称摘要。不改变 test_case_names 请求或后台筛选语义：未选择仍分析全部，版本数据仍只按已确认范围下载。隐藏 select 仅作为既有请求装配与自然语言填表的兼容选择模型，弹窗 Set 仅是可取消草稿，没有第二套业务规则。

相同数据的后台刷新不关闭弹窗、不丢弃草稿；数据或可选用例改变时关闭失效草稿，已确认选择仍按共同用例交集约束。UI 行为脚本执行真实处理函数并验证搜索、普通勾选、批量选择、取消、空结果、默认全部和后台刷新；既有整组 Web 行为与 JS 语法、diff 检查通过。无头 Edge 使用真实 HTML／CSS／选择处理函数渲染 60 个合成用例，桌面 1200×900、手机 390×844 截图检查通过；真实复选／完成提交、嵌套分析弹窗下 Esc 保留父弹窗和原选择通过。预览在 outputs/case-picker-preview；未操作真实用户数据或重启服务。本次仅 presentation 交互修改，无 Python／C++ 接口变更。

## 2026-10-15 基线全量检测，跨版本仅保留结果

按用户收敛范围取消 target_admission 对整份基线的跳过，并取消 engine 按目标问题操作裁剪 baseline metrics。基线全部所选输入复用现有检测器，全部测量进入最终结果和统计；正常目标的根因深查剪枝、基线比较支撑角色和目标第一根因保留。本次属于 Python 输入接纳／人口装配，未改 C++ 检测、匹配或统计计算。删除不再使用的 metric_operations 裁剪辅助，政策升级 target-demand/2；analysis fingerprint 直接引用该常量，避免旧部分测量 checkpoint 被误复用，不改变解析缓存版本。

没有实现或保留跨版本帧匹配索引。最终指标、账本、结论和报告证据按现有结果存储留存，解析快照、查询缓存等任务中间数据继续按所有权在成功发布后清理；未完成恢复数据和外部原始 Trace 仍受保护。修改前已有的漏测结果需要重新分析，单独重渲染旧 HTML 不能补齐测量。

检测与展示 17 passed（85.96s），结果清理及用例流水线 23 passed、1 skipped（19.19s，符号链接权限用例）；记录 outputs/full-baseline-detection-tests.xml、outputs/full-baseline-retention-tests.xml。验证目标为零但基线有丢帧的负差值、双方正常不查询根因、目标没有问题的操作仍保留基线指标、未知目标仍检测基线、原目标首根因对照一致、最终 indexed result 保留基线指标且中间索引被删除。真实解析／原生分析使用已有 harmony-vsync-delivery 库，不切服务默认库，不重新生成冻结 fixture，不部署。首次新操作夹具的过长 Win32 工作路径造成解析失败，夹具改用短 run_id 后通过；初次扩展集合被 KeyboardInterrupt 中断，最终按职责分组完成上述验证。

## 2026-10-15 统一监控与效率

Agent 与节点监控并入统一入口，保留领域分区，不混合执行槽位与机器身份。analysis_performance 读取工作台任务／尝试的小型控制数据；ClusterMonitor 读取 runtime 同事务单元计时投影。二者不读取 Trace／报告，不参与根因决策。重放提交不增加吞吐、历史未知时间不回填，Trace/h 缺计数明确未采集。契约及 UML 同步；UI 旧标题断言仅随明确业务变更调整，分析输出保持。PostgreSQL 投影／计时 2 passed（4.68 秒），临时服务已停止；SQLite／HTTP／前端验证见 migration.md。服务未重启。

## 2026-10-15 集群运行观测

ClusterMonitor 使用有界 SQL 页投影，不依赖 CLI／报告来判定运行状态；NodeHeartbeat 仅负责节点存活与可选遥测。API 装配依赖 snapshot 窄接口，CLI 的可选 PostgreSQL 连接只读且有超时，不在控制台创建 runtime 表。调度／取消／停止证明原权威保持，失联不能隐式归还容量。前端独立节点页和既有 Agent 槽位页分开，按文字节点安全展示身份，未接入或采集缺失明确呈现。此为 Python 运行和展示职责，不迁入 C++。

节点占用、心跳、隔离、分页、认证、错误脱敏、前端行为以及 PostgreSQL／Temporal SDK 验证通过，详情及首次 fixture／命令问题见 migration.md。未做真实浏览器视觉或多机验收，未重启服务，不宣称完整 P4 已交付。

## 2026-10-15 正常无丢帧报告静默

用户明确要求正常无丢帧不在报告顶部提示。移除共享 report 投影对 admitted_target_problem_scopes 的顶部说明；保留检测不完整告警及内部 analysis_pruning、覆盖计数、未分析基线不等于零的统计语义。不改检测／剪枝／原生规则，完整无丢帧仍跳过事实查询和无关基线解析。混合正常及丢帧报告也不提示预期范围裁剪。

14 passed（64.01s），记录 outputs/quiet-pruning-tests.xml。验证纯正常目标不解析基线、不查根因且发布无提示报告，未知检测继续准入基线，正常基线仍可匹配目标问题操作，剪枝前后第一根因一致；新增报告投影测试覆盖正常／有丢帧与完整／不完整检测组合。现有顶部提示断言按本次明确的展示变化修改，未重新生成冻结 fixture。使用已有最新原生库，不部署或改写历史报告；历史静态 HTML 需重新生成才能采用新展示。

## 2026-10-15 版本／共享目录多用例选择

新增请求字段 test_case_names，并在 case_selection.selected_cases 统一校验及排序；保留历史 test_case_name 标量兼容，不复制单选、多选两套业务策略。选择范围属于 Python 输入与编排，未修改 C++ 分析内核或根因输出。API 在每份数据上验证全部所选名称，前端多选展示共同用例；选择顺序不影响请求幂等。版本覆盖判断使用集合包含关系，下载覆盖取并集，不把部分用例误判为全量。VersionSourceLifecycle、直接获取、共享目录清单、worker 需求、预备操作与窗口筛选、启动／Trace 提交、自然语言参数与详情共用该选择契约。

新增行为验证覆盖两用例且含多次执行、排除第三用例、请求排序幂等、未知／重复／混合字段拒绝、已有覆盖复用、延迟源计划、实际多用例分析报告和旧标量报告。共享目录入口验证 Trace、启动及时间窗源／操作筛选，保持全量清单不变。最终相关集合 84 passed（62.00s），记录 outputs/multi-cases-delivery-tests.xml。DOM 行为测试执行真实多选提交和共同用例刷新；JS 语法、UML 109 类应用图及 diff 检查通过。报告测试使用已有 build/perfsage-harmony-vsync-delivery-20261015.dll，未切换服务默认库。初期运行遇到 Windows 命名管道权限及旧默认库缺少 diagnostic_counters，另有并行修改触发 EngineChanged 保护；没有绕过保护或新增 Python 回退。扩展运行已完成 85 项后被 KeyboardInterrupt 中断，剩余三项并发扩展未完成，不能据此声称整个扩展集合通过。未部署、重启服务或打开报告。

## 2026-10-15 独立调查执行与健康账本

DeepeningTasks 只装配独立请求及 DAG；DeepeningSource 负责选中源的私有物化与索引式前置分析读取；DeepeningExecutor / child 负责受控进程与既有 Codrax 适配。SQL 仓库独占预留、资源租约、模型配置绑定和健康账本裁决，计算不搬回 Python。已完成调查不再次调用；未知执行状态不自动补选或重试。模型输出仅为候选，未覆盖主结论。源副本仅在整树停止后按 grant 所有权清理。

真实传输 fixture、索引读取、原始源保护、取消孙进程与 PostgreSQL 记账分别通过，完整验收及一次 0.3 秒旧租约时序失败保留在 migration.md，不宣称全项目测试全部通过。Windows 清理只对已停止进程后的共享句柄冲突短时重试；失败仍保留存储额度。无原生数值修改，不重写冻结基线、不自动打开报告、不重启服务。P4 生产组合及 P5/P6 尚未完成，当前独立方案执行器不能冒充完整多租户集群。

## 2026-10-15 大型版本 IO 映射下载超时

version_path_downloads 的共享 HTTP 入口原将建联、响应头等待、响应体 socket 等待统一限制为 60 秒，服务端生成大型 io-map.json 时可能尚未返回响应头就超时。通过 urllib 的 HTTP/HTTPS handler 扩展点，在连接完成后切换为剩余下载总预算，在响应头返回后切换为响应体空闲时限，保留持续分块读取、总预算、TLS 校验、代理／重定向限制和 sink 完整性验证。不增加配置、不改变 C++ 职责。契约、迁移说明、UML 和应用图同步。

版本路径及超时集合 41 passed（112.80s），共享直接链接下载 17 passed（54.99s）。新增真实 HTTP 测试覆盖响应头生成超过建联／响应体空闲阈值仍成功、总预算内无响应仍失败；既有真实断流测试继续通过。模拟 1GiB 的分块流和虚拟时钟验证长时间持续下载，不分配 1GiB 内存。UML 109 类／应用图生成验证与 diff 检查通过。未调用真实内部版本服务，未重启或部署。

## 2026-10-15 共享目录准备扫描

输入发现的目录 IO 提取到 input_scan，使用准备任务分配的 workers 滚动并发目录枚举；数据库、候选准入和清单发布仍由 inputs 协调。复用一次不跟随链接的文件属性读取，目录下降前及枚举后检查，后续授权与身份验证保留。Windows DirEntry.stat 缺少设备号和文件号，改用单次 os.stat，避免破坏已有 immutable identity。原始不可变 Trace 身份校验后不再立即重复 stat。该职责是 Python 文件系统接入，无计算内核或原生 ABI 变化。

扫描进度多来源累计目录／非忽略文件数量，线程内仅投递计数，协调线程节流发布；未知总量不显示 ETA。契约、UML 权威源和 01-application 图同步。新增并发屏障验证真实目录 IO 重叠、属性读取复用、顺序／计数、取消和目录变更拒绝，新增前端真实函数验证计数及无 ETA。针对性 9 项通过，前端新旧行为与语法验证通过。扩展集合初次修正 Windows 身份差异后为 79 passed、1 skipped、2 failed，其中新增测试的事件筛选遗漏已修正并在针对性集合通过；另一项 test_analysis_does_not_block_same_account_project_ingestion 在内存加载 HEAD 原 inputs 实现后仍失败，未修改调度器或冻结预期。

模拟每目录 20ms IO 延迟、24 个子目录／240 文件：1 worker 0.998s、4 workers 0.220s，结果一致，仅验证 IO 并发机制，不代表实际 CIFS 性能。记录 outputs/shared-scan-io-benchmark.json。未部署、重启服务或扫描真实共享目录。

## 2026-10-15 鸿蒙交付周期与完整窗口图

把卓易通的长帧准入落在 C++ DeliveryCycle：应用和 RenderThread 仍提供生产侧事实，完整 CommitLayers rate 范围提供合成侧事实，唯一 RS 流的实际 VSync 提供交付机会。反向链旧固定 slice 时长规则移除，输入入口只组装事实并恢复原生选择；没有另建 Python 判定或按刷新率填补缺失信号。VSync 身份去重、跨流歧义与矛盾事实拒绝也在同一内核，保持未知与零的区别。

报告范围与根因取证范围分责：图始终查询完整观察区间及有界帧上下文，不能由单帧根因图或帧前调查图覆盖。selection_events 负责定位，evidence_events 负责结论，两通道独立。线程顺序是呈现约定，不受根因排序和唤醒链排序覆盖。235 项实际新库集中验证、图测试、微基准和未纳入的历史预期边界记录在 migration.md；冻结基线没有重生成。

## 2026-10-15 冻结调查唯一消费

runtime.investigation_consumption 只编排可信 prepare/invoke 窄接口，不承载分析决策或用户命令。repository 负责预留行、当前父子请求、资源租约和 owner/epoch 的事务裁决，源及结果 IO 均在事务外。执行确认丢失保持 running 待对账，不隐式再次调用模型。原生预算排序沿现有 C++ 路径，本次未新增 Python 数值规则。

SQLite／原生预算集中 8 passed（14.80 秒），PostgreSQL 并发／取消／重放 3 passed（9.96 秒）；临时服务器已停止。接口契约及权威 UML 同步，02-runtime 109 类校验通过。旧默认库不含预算能力造成的首次测试失败保留记录，显式新库后通过，冻结输出未重写。实际模型执行器、源重获取和结果修订发布未接通，多单元模型及控制台集群门禁保持；本模块完成不代表 P4/P5/P6 完成。

## 2026-10-15 冻结调查预留

InvestigationPlans（runtime.investigation_plan.InvestigationPlans）与 source WorkPlanner 分责：前者绑定已提交人口／候选并持久化语义预留，数值前缀、额度和顺序调用共用 C++ 内核，后者继续只规划数据单元。新增 SQL 状态不含对象 IO，按修订不可变、取消栅栏及域验证；通过协调器接通，不复制候选准入或根因规则。

真实原生与报告一致性、非空前缀排序、SQLite／PostgreSQL 幂等与取消均通过，详见 migration.md。明确区分预留和消费，源失败不自动补位是新冻结路径的显式约定，旧 live 行为不变。未启模型、未解除多节点门禁或切换生产主权威。

## 2026-10-15 候选排序 C++ 接管与跨语言成本修正

受控委托使用统一原生排序，删除原 Python 数值排序；保留稳定次数、时长和身份语义。通用十进制通道不收窄大整数；常见 int64 使用 NumPy 紧凑列及字符串 blob 的借用视图，跨度用 uint64 避免溢出，空集早停。没有为了语言迁移接受手工打包首版的性能回退：实测较慢后增加紧凑路径，最终交错中位约原耗时 76.6%，不视为整任务收益。

两次严格构建、原排序 oracle 与预算／原生结果集中通过，首版慢基准及优化后证据在 migration.md；没有重写冻结预期或更改准入／预算规则。完整冻结配额与跨节点消费仍未交付，不解除模型门禁。

2026-10-15 结论合并：C++ RuleEngine 的紧凑分组批次统一维护公开根因 ID、因果归属、证据重复及粗略复述，Python 仅准备线程关联事实并保留首条结论的标签与测量。帧、Fence、启动及旧列表使用 append_explanations 的同一组合点，原 Python marker 子集裁决删除。Java 锁预合并也区分帧参与者与上游依赖，具体锁组汇入统一 ID 的详情；模型候选不被提升为确定性重复。同归属与 ID 合并，不同归属保留，未知关联不猜测。公开 ID 归一属于用户要求的业务变化，旧 ID 可追溯；不累加同一事件的影响，证据与附加细节幂等恢复，避免再次出现只改确定性路径或只改报告路径的问题。

## 2026-10-15 委托候选的独立事实交付

受控 LLM 候选发现委托现有准入函数，不复制 root rules 或改变 C++ 调查。关闭模型仍保存同一语义 audit；不解析 executable paths／暂存 Trace／调用模型，源就绪状态另行验证。candidates_ref 与 receipt 身份绑定并首次完整对照，后续只读小对象、检查冻结目标和重复身份。超限为 unavailable，旧数据为 not_recorded，不把缺数据当作候选零。

首轮 53 项、最终交付 27 项、无 IO 补验 6 项通过；原生结果及全部原准入断言保持。恢复不再读新增候选大字段，旧 codec 显式读取不扩展。未动缓存、数值库或服务；冻结配额与真实派发仍待，不解除多单元模型门禁。交接证据见 migration.md。

## 2026-10-15 任务级测量人口冻结

协调器显式装配 PopulationSnapshots：小投影的归并由原 C++ Counter 计算，Python 仅做提交快照、身份绑定、对象 IO 和 SQL 栅栏。runtime_population 按 task／request revision 唯一，复核全部 Trace 提交和取消；缓存复用只读已冻结对象，不重复访问分片。主报告和事实缓存不变。未知／未测量拒绝冻结，不能当作零分母；仍未分配候选或启动并行模型。

SQLite／PostgreSQL 21 项及真实原生缓存／报告一致性通过，取消在对象写入期间生效后拒绝发布，临时数据库已关闭。数值库无需重建，未变冻结预期或生产权威；交接和剩余门禁见 migration.md。

## 2026-10-15 独立调查人口的轻量交付

人口头部来自事实 metrics，不依赖 optional model summary；C++ Counter 做数值归并，Python 只做筛选／身份装配／校验和 IO。保持旧委托记账及冻结输出。已测量零、未完整测量、旧数据未记录明确区分，不能把缺数据作为零预算分母。人口投影绑定原收据并首次完整验证；后续只读小对象，测试明确阻止打开大 receipt。

人口及真实原生结果对照 33 项通过，相关索引初次 23 过／1 旧 spy 参数失败；转发既有原生参数后索引 24 项全过，原断言未改。并行窗口的三行会话初始化误移至 return 后已原位恢复构造初始化，保留其 composition_index 功能，未覆盖其他修改。证据和未完成共享预算门禁记录于 migration.md。未新增 Python 根因或数值规则、未变缓存版本、未重启服务。

2026-10-15 窗口 Fence 的 CompThread 联合分析：精确关联和歧义处理复用 C++ 反向链路与帧身份规则，源代际拥有只读数值索引；窗口只冻结已关联范围，frame_scope 继续承担主线程／渲染线程／合成线程共同事实装配。阻塞、调度、函数独占与根因选择仍走共享内核，图表和分线程调度只消费结果。本次新增取证范围属于业务变化，保留普通入口与未匹配帧的行为，验证不更新冻结基线。

## 2026-10-15 P4 DAG 容量与单语句结果快照

result-assembly 的持久依赖元数据与 64 KiB 执行主体分开限额，修复千级依赖无法登记；其他阶段不放宽。父身份分块查询 ordinal，边批量写入，同事务保持冻结顺序、跨任务和依赖屏障。result_snapshot 一条 SQL 固定 task 修订与有序提交，派生结果读取不再 N+1 查询；SQL 后才做对象校验。不把 metadata IO 迁入 C++，不修改数值规则或预算。

SQLite／PostgreSQL 等 34 passed，真实原生与小 envelope 5 passed，容量边界最终 6 passed。两项测试 setup error 因自动参数 ID 过长，短 ID 后通过，业务断言不改。2000 提交三次读取 16.5424→0.8779 秒，只为元数据基准；交接与证据见 migration.md。未更改冻结输出、计算库或生产主权威。

## 2026-10-15 委托预算 C++ 数值与增量记账

有序 case 消费以 DelegationHistory 推进已有预算字段，历史扫描 O(N²) 改为 O(N)；Python 只组织 header 和状态，数值归并及 ceil／正差额由 C++ 计算。保留原双精度、任意宽整数、恢复次序和 fallback submitted＋cache_hits 口径；不变候选策略、比例、缓存、超时熔断或第一根因。旧库缺 DelegationBudget ABI 1 明确报需重建，不新增默认 Python 回退。

新库严格构建，集中 22 passed／32.02 秒，含实际新库 Trace 分片及汇总全 result 对照；4000 条预算元数据基准 6.0236→0.1641 秒，非整体性能宣称。没有重写冻结预期或切换服务。跨节点冻结预算及全局熔断尚未接通，多单元模型入口仍拒绝，不能把本地记账等同于分布式调查交付。

补充运行交付：后续仅在本地无活动任务时安全更新原控制台到新 DLL，健康、监听身份和 native 环境均验证，release 810e46837737b45b7f44ff2a；未启用 runtime／Temporal 新主权威或取消任务。详见 migration.md 的时间顺序记录。

## 2026-10-15 P4 单元内多收据引用

引擎只持久化已经计算完毕的 ReceiptReference 顺序，节点校验后保存有界 index ObjectRef；删去“只能消费一份收据”的限制，但不按文件名重建顺序。主结果保持小 envelope，内部索引不公开下载。读方连续核对冻结源人口，拒绝反序、重复、缺源和跨域；报告仍复用既有 combine 和 C++ 数值归并，Python 不新增统计或根因规则。旧 inline 单份按既有跨版本读取约定保留，旧无索引多文件仍显式门禁。

集中 14 passed／64.46 秒和源完整性补验 13 passed／3.62 秒，实际原生分片及汇总的 coverage、测量和完整帧结论一致；节点先清理再汇总，重放不再计算。无源字节的派生引用读回成立。未改冻结预期、数值库或切换服务；部署边界及剩余 P4 门禁见 migration.md。

## 2026-10-15 P4 整体 Trace 派生交付

分析完成后复用既有 pack／write_checkpoint 保存整体事实收据，显式 capture_case_receipt 仅用于 runtime.trace-analysis，不进入用户配置或修改缓存身份，普通 facade 默认无额外 IO。无用例目标／基线可供统一报告消费，不重复取证或新增 Python 决策。收据 schema 不变，成功恢复需同指纹单收据；不支持输入仍拒绝，不能将未知格式当作无丢帧成功。

实际原生链最终 3 passed（34.79 秒），汇总前后测量与完整根因 result 对照一致，无事件 Trace 准确计 2 个无效源，不支持格式无提交且释放节点目录。首次无效输入 fixture 误用 unknown_text 的失败及长 Windows 工作根限制另记在 migration.md；未重写冻结预期。复用已严格构建的 result-assembly DLL，未修改数值内核或切换服务。

## 2026-10-15 P4 工作流完成即补位

Temporal 工作流删除整页等待，改为部署 dispatch_limit 内的 Activity 身份映射；一项完成后即重查补位，仓库 grant 仍为全局实际额度权威。不运输大型 Trace／结果，不新增 Python 分析计算或改变调查预算。失败和取消先停止并等待全部活动收尾，continue-as-new 停止接纳后排空；查询期间到达的 cancel notice 保留到再复核。

真实服务＋两套 Worker 12 passed，SDK 竞态与排空 9 passed，完成／取消两条新历史 Replayer 补验 1 passed；图册 109 类校验通过。旧工作流升级需要版本化或排空，不能声称旧历史兼容。C++ 分析未改，验证计算为调度 fixture，未切换生产控制台；剩余门禁见 migration.md。

## 2026-10-15 P4 持久调度索引与原始对象 PostgreSQL 验收

运行仓库登记 WorkUnit 同事务投影 semantic ordinal 和依赖边；计划身份、descriptor、预算、缓存版本不变。execution_snapshot／ExecutionCoordinator.ready_units 共用索引式就绪查询，不再每次解码全计划；claim 用依赖 anti-join 替代逐边 SQL。旧计划仅初始化补齐缺失投影。属于 Python metadata／SQL 编排，未新增 Python 数值规则或改动 C++ 根因。取消／终态、未封存与已租用单元不暴露为可执行；最终提交仍按原权威和 stop proof 校验。

集中 SQLite、PostgreSQL、Temporal SDK 28 passed（91.62 秒）；Source2 生命周期前置 PostgreSQL 20 passed（26.28 秒）。独立临时数据库均已停止。2000 单元／100 次轮询基准从 25.974 秒降至 0.625 秒，仅为 metadata 开销；不宣称完整 Trace 分析有同等收益。证据及未完成 P4／P5／P6 门禁记录在 architecture-v1/migration.md。未切换生产控制台，未覆盖其他窗口修改，未重写冻结基线。

## 2026-10-15 对话栏自动提交改为"五项全部确定"

用户指出从对话栏发起分析时"高确定度"判定太激进：原来只要消息里出现"分析"字样且识别到数据就自动提交（`assistant_intents.execution_mode`），平台、类型、识别方式、阈值全部由控制台默认值填充，助手回复也明说"按控制台默认设置执行"。

改为五项——**数据、平台、分析类型、故障识别方式、阈值**——都在计划里明确给出才 `auto`，否则 `review`（弹"创建分析任务"表单）。阈值按方式取：帧耗时用 `duration_threshold_ms`（已有）、帧间隔用新增 `frame_interval_threshold_ms`（配置 `jank_detection.frame_interval_ms`）、时间窗丢帧用新增 `fence_gap_threshold_ms`（配置 `jank_detection.fence_gap_ms`）；雷达与启动分析不需要阈值。判定抽为 `analysis_is_determined`／`analysis_options_determined`，`import_links`、`source_comparison`、`import_directory`、`import_version` 一并委托同一判定，避免同一类请求在不同入口行为不一致。内置路由不再把"没说启动"默认成丢帧（`analysis_kind` 只在明确出现丢帧/启动/时间窗时给出）。

**Fence 间隔阈值**：用户描述的是"两个 fence 点位的结束时间差"，代码核对正是 `window_analysis._collect_interval_fence_gaps` 的 `current['end_ns']-previous['end_ns']`，其阈值由 `_window_frame_decision` 写死的 `2×刷新周期`（60 Hz 下 33.3 ms）经 `frame_decision['threshold_ns']` 传入。按用户选择**只把该常量参数化、不改变判据**：`WindowRequest` 增可选 `fence_gap_ms`，只有这一处比较使用它，帧窗口判定（`application_window_indices`）与 Fence 帧选择（`legacy_fence_indices`）仍用刷新周期。不传时逐字节不变。`mode=present_fence` 的"≥4 刷新机会 + 容差比例"判据未动。

**顺带修复的既有缺陷**：`engine.py` 原以 `jank_config[name]=thresholds.get(name)` 覆盖 `jank_detection.frame_duration_ms`，而控制台只写 `jank_detection`，两个配置文件（`default_config.json`、`config/vnext/codrax-local.json`）的 `thresholds.frame_duration_ms` 都是 `null` —— 请求里的帧耗时阈值实际被覆盖成 `None`，从未生效。改为"任务级优先、配置仅在任务未设时兜底"。缓存身份同步：`analysis_reuse` 的两个 selectors 加入新阈值字段，否则不同阈值会命中同一份复用结果。

前端按识别方式/类型只显示各自的阈值输入框（帧耗时/帧间隔/Fence 间隔），`analysisDraft` 只提交匹配字段；默认值在 JS 中显式初始化，不依赖 HTML `value`。弹窗预填行为按用户要求保持不变。

回归：`test_workbench_assistant_commands` 改断言为 review 并新增五项判定的正反用例；`test_workbench_analysis_thresholds` 新增阈值校验、检测器配置与 Fence 间隔覆盖用例；`test_workbench_web_behavior.cjs` 增加两个阈值输入框的可见性与提交断言。fence/jank 相关的其余失败集中在本机 `build/` DLL 早于 `native/*.cpp`（`Fence application range kernel unavailable`），与本次无关。

## 2026-10-15 版本数据取消工作台级占用

用户要求"按版本获取"可以任意准备多份数据，不再只能保留一套目标/基线。评审两轮后确认：这不是单纯删租约，`side` 在 `prepared_metadata`、`version_units`、`worker` 里是身份键与分区键。

**来源身份与角色解耦**：`prepared_metadata.source_identities` 与 `capture_names` 的键由 `(side,item_id)` 改为 `(selection_id,item_id)`，`qualify_sources`／`attach` 同步；`selection_id` 取自既有的组信息与 `version_completed` 键（`[selection_id,candidate]`），不改冻结结构。`coverage`／`statuses`／identity digest 的 `(side,data_directory)` 键**保持不动**——它们不是来源身份，且 `for_analysis` 投影时由 `dataset_roles` 覆盖输出侧。`app.py` 的候选去重键**只增不减**：`(side,version_id,item_id,revision)` → `(side,product_id,version_id,item_id,revision)`，修掉同名 version 的不同产品被误拒，同时保留"同一候选可分作目标与基线"的既有合法输入。因修复而改变结果的只有历史上确实发生过 `(side,item_id)` 冲突的数据集；无冲突样例对照取值不变。

**取消全局占用**：删除 `settings` 里的 `version-dataset-lease` 租约与 `owner`／`retained_owner`／`initialize`／`require_import_capacity`／`_sides`／`snapshot`；`claim` 更名 `adopt_for_cleanup`，只保留清理策略。`scheduler._queue` 的版本启动门只剩逐数据集重叠判断；`dataset_deletion` 去掉租约回写。**共用校验器 `version_group_selection` 未动**（1–4 组、每侧 ≤2 组仍是公开契约，收紧会破坏历史请求读取与恢复）；控制台新建固定以 `side='target'` 作为兼容默认值，历史混合侧数据不被重写。

**有界清理**：原先 `tick` 每 0.5 秒遍历全部保留版本数据、每个再跑 `jobs` 模糊匹配，数量放开后近似二次方。改由 `app.queued` 在任务创建事务内写 `version_cleanup.awaiting_job` 到期标记（不在终态处标记：终态写入有 `worker.finish()` 与调度器 6 处零散写入，无单一收尾函数，漏一处即永久不清理）；每轮只候选"有到期标记或有明确放弃"的数据集，按上次检查时间轮转，上限 8，且**不消费标记**——保留输入的决定会被后来的审计（例如取消）改变，需要再次复查。删除前的写事务内状态复核原样保留。升级前无标记的数据由 `mark_unmarked` 在服务启动时一次性对账。

**接口**：新增 `GET /version-datasets`（含产品/版本名、状态、清理状态）；`GET /version-capacity` 保留为**兼容投影**（最早一份未清理数据集的旧结构字段，`blocked_sides` 恒为空），只读、不参与登记资格。提交多份数据时 `dataset_roles` 必填且完整（不强制同时含目标与基线，用户指南公开"批量分析两份都作为目标"）；`resume`/`rerun` 重放已存请求，历史角色不改写。

**未改动**：C++ 分析内核、分析规则、统计口径、冻结输出、按用例下载与逐用例释放、各类预算与并发配置。

回归：`test_workbench_version_lifecycle` 重写为逐数据集清理语义并新增"多份并存""只处理有标记的数据集""启动对账"用例；`test_workbench_version_flow` 的容量用例改为"三份并存各自清理"与"两个项目各自独立登记"；`test_prepared_metadata` 新增来源身份不变量用例。身份与清理相关用例全通过；工作台其余失败集中在 real-engine／原生内核路径，本机 `build/` DLL 早于 `native/*.cpp`（`investigation kernel ABI mismatch`），与本次无关。

## 2026-10-15 数据接入移除目标/基线选择

控制台原先在数据接入就先选“数据用途”，提交分析任务时又选一次目标/基线，前者是重复的一步。四处接入入口（上传文件、下载链接、共享目录、按版本获取）的“数据用途”选择全部移除：上传、链接与共享目录不再随请求提交 `side`，沿用服务端既有默认值；按版本获取改为前端计算用途后提交。用途仍只以“新建分析”的 `dataset_roles` 为准，`dataset_roles.apply_role` 的覆盖语义未变。

> 本条的版本用途判定随后被同日下一条"版本数据取消工作台级占用"取代：不再读取 `/version-capacity` 的 `blocked_sides` 挑选空闲侧，而是固定提交 `side='target'` 兼容默认值，并把来源身份从角色里拆出。`version_lifecycle` 的按侧准入随后被删除，故下文"后端未改动"只适用于本条执行时点。

当时后端未改动：`version_lifecycle` 的按侧准入、`assets.side` 落库、输入清单与 `prepared_metadata` 的 `(side,id)` 身份键、统计口径、缓存版本与冻结分析输出全部保留，`side` 在接入侧仍是数据身份标签。`versionGroups` 的 DOM id 与 `selection_id` 计算不变，版本数据身份键未改。只删除 `style.css` 中先前用 CSS 隐藏 `upload-side`／`directory-side` 的遗留规则，不再保留死控件。

行为测试更新并通过：`tests/test_workbench_web.py`、`tests/test_workbench_version_all_files_ui.py`、`tests/test_workbench_user_guide.py` 与 `tests/workbench_web_behavior.cjs` 共 19 passed；后端 `tests/test_workbench_version_flow.py` 等按侧准入断言保持原样，作为“后端未变”的证据。使用手册 `docs/codrax-console-user-guide.md` 及其镜像页同步改写，`guide-source-sha256` 按 LF 内容重算为 d8531b1d。

顺带修复 `tests/test_workbench_version_all_files_ui.py` 的既有环境失败：该用例对 `app.js` 做文本切片，在 Windows 工作区（`core.autocrlf=true`，文件为 CRLF）匹配不到锚点。读取后统一归一化 `\r\n`，与本次功能无关。

## 2026-10-14 窗口下载并发跟随配置

用户定位 `window_inputs.py:252` 的独立 16 workers 拒绝条件。删除上限，保留正数校验，已有 ThreadPoolExecutor 仍取 workers 与唯一 URL 数量的较小值。工作台 Excel、Fence 窗口及启动窗口共用此入口，无另一个下载并发配置。单文件／总字节限制、取消与缓存行为不变。32 个下载同时进入的合成验证暴露同内容缓存文件在 Windows 下的并发替换竞争；为同次获取的短暂发布操作加锁，读取与哈希仍并发，不新增下载限额。

完整 `tests/test_vnext_window_inputs.py`：22 passed（1.79 s），包括 32 路不同内容／相同内容下载、重复 URL、正数检查、缓存、预算、取消及 Excel 链接解析。产物 `outputs/download-workers-20261014/final.log`、`final.xml`。没有修改内核、冻结分析输出或重启服务；Windows 合成验证不代表真实内网带宽验收。

## 2026-10-14 按版本逐帧操作缺失排查

内网任务无法直接读取，本次不猜测现场根因。代码确认显示文件名与原始采集名可能不同、失败辅助准备会被复用为成功、延迟来源未必传入辅助工具目录三个断点，修复输入编排并增加分阶段诊断。既有操作匹配、时钟换算、范围和根因规则不变；不会将跨操作帧或缺时钟帧强行关联。对外仍保留完整原始路径下载身份及用户指定目标／基线角色。

新增 12 项合成验证全部通过，覆盖九种诊断、原文件名、未安装工具后恢复和真实 HTTP／子进程／四份目标基线 Trace／帧报告链路。初次测试的临时父目录缺失，以及后续 Windows MAX_PATH 的测试工作区路径超长均已通过测试目录修正；旧 DLL 缺少仓内源查询会话接口，已按现仓代码重新编译到 `outputs/operation-diagnostics-20261014/perfsage_vnext.dll`。没有更改生产路径或更新冻结基线来消除失败。

11 个相关模块的完整检查共 142 项：初轮 112 passed / 30 failed；修正诊断的一处非索引分支、两处新夹具使用方式及上述环境问题后，原生库对应的子集 114 passed / 4 failed / 24 deselected，其中新增端到端例受 Windows 路径限制影响。缩短合成服务目录后新增 12 项全部通过，相关唯一通过项为 115。既有 27 项失败：24 项在重复分析覆盖结果文件后读取旧惰性结果，全部触发 `result changed during evidence read`；两项旧 main 线程合成用例未生成操作帧；一项冻结报告 provisional 摘要不同。使用修改前 HEAD 的操作工具／关联函数，代表性时钟例及其余三例均复现；未把这些失败标为通过，夹具预期／当前帧选择契约及读取生命周期应专项复核。

日志与 JUnit、前实现对照脚本见 `outputs/operation-diagnostics-20261014/`（`regression-final.xml`、`verified.xml`、`new-tests.xml`、`previous.xml`）。UML 109 classes / 8 views 验证通过。Python 3.8.3、Windows、仓内 clang++；本次不改内核规则，仅重新构建已有实现用于验证。没有部署／重启服务，现场 Linux 任务需更新后重新运行，以新日志定位真实失败阶段。

复现新增验证（Linux 开发环境已安装测试依赖并构建内核）：

```bash
PYTHONPATH=src:tests PERFSAGE_NATIVE_LIBRARY=build/libperfsage_vnext.so python -m pytest -q tests/test_version_operation_diagnostics.py
```

## 2026-10-14 postAndWait 工作归属修正

- 用户明确要求主线程与 RenderThread 作为整体：完整 postAndWait 期间由渲染线程顶替主线程分析，不能叠加其整段工作，也不能把主线程的委托等待当作主线程根因。保留原始帧号、范围、图和主线程调度展示。
- 范围决策局部迁入 C++ `perfsage_frame_handoff`；Python 绑定／取证组合、报告投影各自保留职责。唯一同进程同帧关联与完整点位作为交接事实，缺调度覆盖仍为未知。合并多次交接后总责任时长等于窗口时长；不改无点位旧路径，也不重新生成冻结基线。
- 已补齐合成行为用例与契约、KernelSession UML；按用户要求全部修改完成后统一构建和回归。Windows Python 3.8.3、仓内 clang++ 实际构建 `outputs/post-and-wait-final-20261014/perfsage_vnext.dll`。组合回归 178 passed / 3 failed；三项失败（截断函数证据、Java 锁图证据重复、冻结报告摘要）使用修改前 HEAD 报告适配器也复现，未重新生成基线。11 组旧报告输入与修改前适配器输出全部一致，3 组 JS 报告测试通过，UML 107 classes / 8 views 验证通过。
- 原生产分支新增 21 项行为测试，包含 Python／NumPy／C++ 查询端、五种渲染调度状态、多交接、缺覆盖、缺唤醒记录、全窗口交接、错进程／错帧／歧义、JSON 和双侧帧展示。4000 次紧凑点位责任划分约 0.241 s；100 次小型合成原生事实查询约 1.390 s，属于接口测量，不代表解析或真实 Trace 吞吐。命令与产物见 `outputs/post-and-wait-final-20261014/`；未替换默认库或重启服务，Linux 真实数据验收待执行。

## 2026-10-14 后续恢复：系统扩展前 Fence 与全机制概览试行

用户要求恢复加入鸿蒙关联分析前的应用侧 Fence 路径。窗口入口撤下 RS／CompThread 逆链和主动线程扩展，恢复原长帧、PresentFence 等待／信号前序帧关联、主线程＋RenderThread 联合事实、多短帧序列和连续取证。不是整文件 checkout：此前 Running、Binder、Excel、紧凑索引修复保留。旧 Fence 的范围决策局部迁入 C++，保留不同流、序号、刷新率、静止／主动限帧、歧义和时间语义；Gap 借用每流索引，避免平方级复制。旧结果仍兼容展示，不自动重写。

新分析写入 supported-mechanism-overview/1，概览汇总全部已支持机制，以已量化贡献而非首条结论排名。Shader 编译别名统一，等待 Shader 完成保持独立；首条名称／顺序不改，补充原文保存在详情。原统计保留在 primary_core_issues／primary_root_cause_distribution，确认和解释账本不变。C++ 负责同观测区间并集、保守最大贡献、预算上界、观测去重与排序；未知用 -1，不转正常或零。分布每观测仅归入一个最大正已量化机制，问题列表允许多机制重叠，帧数不可相加。LLM 候选和仅关联线程解释不参与确认统计，测得耗时不等于优化收益。Python 仅做来源准入、规范标签与发布，紧凑摘要保留必要头部，不复制大型 Trace。

Windows 10、Python 3.8.3、项目 LLVM 原生构建通过：outputs/fence-rollback-problems-v3-20261014/perfsage_vnext.dll。100 项相关行为通过（final-core.xml），含真实 query_snapshot 联合事实和报告投影，以及名称、影响、重复、未知、模型候选和源码撤下逆链验证。12 个窗口文件回归 110 通过、41 失败（regression.xml）；和上一版 45 个失败身份对照无新增，4 项原 Fence 关联测试恢复。冻结报告测试仍有已有差异，逐个输入与当时 HEAD 输出对照，缺新版标记的 11 个报告案例完全相等；7 个案例的冻结摘要差异在 HEAD 已存在，记录 legacy-report-compatibility.json，未更新冻结基线。JS 语法、根因筛选、顺序、候选及图证据测试通过，UML 106 类／8 视图校验通过。

复现使用 PYTHONPATH=src;tests 和上述 PERFSAGE_NATIVE_LIBRARY（Linux 分隔符为冒号，构建使用 .so），执行 `python -m pytest tests/test_problem_overview.py tests/test_fence_legacy_restore.py tests/test_application_fence_enrichment.py tests/test_fence_window_contract.py tests/test_android_joint_frame.py tests/test_running_load_semantics.py tests/test_binder_caller_attribution.py tests/test_window_pre_frame.py tests/test_prepared_report_frames.py tests/test_report_cause_identity.py -q`。原生构建：`python -m perfsage.vnext.build_native --output outputs/fence-rollback-problems-v3-20261014/perfsage_vnext.dll`。独立合成样例与性能脚本 demo_and_benchmark.py、overview-demo.html/json、benchmark.json 均在该输出目录。4000 观测紧凑聚合冷约 319 ms、暖均约 254 ms、进程峰值约 63.4 MiB；不含 Trace 解析，不外推端到端速度。

Linux 部署、商用 Trace 的准确性和规模效果仍待真实环境验收，默认库和运行服务未替换，报告未自动打开。部署需 update 编译并重启，再新建分析；旧结果缺统计标记时继续旧口径。不是部署配置开关，不改事实缓存版本，不主动恢复其他暂停改造。

## 2026-10-14 Running中断差值直接绑定测量槽位

测量绑定与合并双帧ABI 5将resource_links扩为目标槽位、基线槽位和中断标记三列。C++读取同次测量的差值并绑定Running调查的interrupt_deltas；删除paired._prepare_pairs中的中断字典归一化、减法和预计算循环。原资源测量继续按字符串键后值覆盖，Running仍保留原绝对中断总量与正增量判定，不改变第一条结论或预算。局部数值向量由原生调用持有，不增加跨语言调用或整Trace复制。

通过已收敛的scripts/build_vnext_native.py构建build/perfsage-pair-interrupt-binding-20261014.dll成功，正式构建入口不再依赖已删除转发。双帧、整帧、资源及启动集中53项通过；新增验证要求Running准备前resource_delta为空，C++直接交付正／零／负增量且完整根因和独立路径相等。现有5组Trace事实完整双帧输出一致，七轮独立／合并中位数21.82／20.11ms，未隔离本项贡献，不声称整体任务稳定提速或4000份验收完成。

契约、doctor及DifferenceInvestigator类图同步，部署需重编译；整帧ABI 10保持。默认库、服务、原始Trace和冻结基线未改。继续原定主链路与集成清理，不新增优化范围。

## 2026-10-14 旧单对包装与构建转发退役

引用审计覆盖src、tests、scripts、docs和Git受管文件，确认私有_project_pair_measurement没有调用方，_resource_delta只剩资源统计测试调用。两者删除，不保留转发名称；资源测试改为调用生产measure_pair并保留原频率差、完整资源增量及禁止参考排序断言。function_summaries仍提供有效的数值边界验证，精确参考也继续处理不支持域，不因缺少普通业务调用而删除独立有效覆盖。

scripts/build_vnext_native.py直接导入perfsage.vnext.build_native.main，删除旧scripts/build_interval_ops.py转发文件。已核对原文件内容与状态，旧名无剩余执行引用，文档只保留退役记录；安装入口perfsage-vnext-build-native及构建参数不变。原文件可从Git恢复，未执行重置或提交，也未删除实际Trace或结果。

资源统计、双帧投影及批次集中30项通过，当前构建脚本--help通过；现有5组Trace双帧完整根因对照一致。本次无C++实现或ABI变更，复用已构建整帧ABI 10原生库验证生产入口；未替换默认库或重启服务。清理范围仅为已证明被替代的包装，不据此宣称M06的所有遗留材料或整个目标已完成。

## 2026-10-14 等待链函数诊断统计复用

整帧ABI 10将同步栈函数总数、完整函数数及已知状态总量纳入原批次输出。Aux只接收原标记解码后的stack／complete两列，C++同次计数和求和；原counter／async过滤、Binder计数、complete和覆盖默认语义不变。BlockerEvidence新增可选只读计数元组，生产已完成子节点的展示不再过滤函数及重新计数；根因投影也不重复已知状态求和。未执行子节点和既定参考域仍完整展示原诊断，首根因、范围、预算和缓存版本保持。

build/perfsage-frame-diagnostics-20261014.dll构建成功；整帧、批次、双帧、启动及上游Sleep集中60项通过。新增行为验证禁止_build_sleep_detail遍历阻塞线程函数，包含完整／不完整函数及counter，同时要求完整输出等于参考。现有5组双帧的完整根因一致，七轮独立／合并中位数23.80／21.04ms；样本和负载有限，不将该差值归因于诊断统计，也不外推整任务或4000份验收。

契约、doctor、BlockerEvidence窄接口及RuleEngine类图同步；默认库和服务未替换，原始Trace不变。此项完成的是既有根因投影中的重复统计收尾，不代表全部源会话或整个目标完成。

## 2026-10-14 上游不相交区间事实数字合并

trace_pipeline_vnext._merge_interval_results将状态／未知时长、中断／空闲、最高频率、优先级及竞争线程三轴贡献一次提交perfsage_merge_fact_numbers。C++按槽位完成整数归约和排序，Python只装配身份、保留第一条竞争线程元数据及恢复标签。函数与父节点重编号、证据列表及网络／场景范围继续按原约定；已替代的生产求和和排序删除，仅保留既定超界数值的独立精确参考。已由内核合并的优先级和竞争列表不再重复拼接后丢弃。

build/perfsage-fact-aggregation-20261014.dll构建成功。合并、上游Sleep、源计划及双帧批次集中58项通过，100组随机参考覆盖排序、负数、None／零TID、第一条元数据及整份输出，额外覆盖溢出原子性和无界整数参考域。现有24条Trace事实的完整单作用域合并相等，五轮参考中位数110.26ms、新路径99.86ms；两侧耗时范围重叠且存在首轮退化，仅是事实合并微测量，不证明整任务稳定提速或多区间规模收益。原始Trace没有修改，冻结基线未重生成。

契约、doctor和FactMaterializer类图组合点同步。没有更改预算、取消、查询窗口、缓存版本、默认库或服务；本步骤不代表完整源会话和所有调查职责已迁完，继续原定模块收尾而不增加优化范围。

## 2026-10-14 阻塞线程网络见证接入原双帧裁决

合并双帧ABI 4将等待链中阻塞线程的有效网络机制接入原state_witness。主结论不足、身份／调度守卫未阻止调查时，按原网络投影顺序选择首个未被用户排除的支持项；不会覆盖已有支持的主结论，也不以耗时重新排序。贡献沿等待链逐级取原min，再按基线同状态上界裁决。excluded轴扩展为17项，新增网络机制身份；测量绑定ABI 4不变。原“网络见证存在即放弃原生完整裁决”的生产分支删除，最终决策请求为空时也不再调用空的decide_many包装。

build/perfsage-pair-network-chain-20261014.dll构建成功。首轮集中86项通过、3项失败；两个新测试的合成阻塞事实缺少网络归因所需的时间头，且误把空Python包装调用视作二次原生提交。补齐既定事实时间头并移除空包装调用后，双帧批次文件19项通过，覆盖网络支持与DNS排除且禁止第二次裁决。另一Fence测试的缺帧结论文本在上一版库下同样失败，本轮未修改该路径或冻结答案。现有5组Trace双帧的完整输出相等，七轮独立／合并中位数54.28／27.28ms；数据不含这两个合成网络场景，且运行负载波动，不将差值归因于本次网络迁移，也不外推4000份规模。

契约、doctor及UML同步。普通网络取证、源范围、预算、取消、首根因和缓存版本不变；没有替换默认库、重启服务或修改原始Trace。尚未完成的递归事实交付和其他计算职责继续按原清单收尾。

## 2026-10-14 合并双帧资源差值同次交付

测量帧绑定ABI 4与合并双帧ABI 3把资源整数差值并入原测量／根因调用。Python仅登记目标／基线汇总槽位身份，C++读取已测量总量并做有溢出检查的减法；竞争线程、中断、空闲、阻塞调用、I/O及Binder数量保持原键和缺侧零基语义。函数比较也继续同次返回；删除预计算比较投影中已无调用的资源拼列／二次提交分支。合并路径不建立中间双侧资源字典，默认测量的资源投影仍保持原接口。

build/perfsage-pair-comparison-complete-20261014.dll构建成功。集中组合76项通过、1项新测试失败；该测试给中断绝对时长提供了负值，命中既有Running内核验证。改为合法绝对值并保留负增量后，该文件17项通过，未更改冻结输出或放宽输入验证。验证要求函数和资源均不再次调用measurement_deltas，覆盖键归一化、双侧不同键、反向I/O区间、重复阻塞调用及输入顺序。现有5组Trace事实的完整双帧根因一致，七轮独立路径中位数21.44ms、合并19.32ms；暖态和系统负载存在波动，不代表整任务稳定提速或4000份吞吐。

契约、doctor和UML同步，部署须重编译。没有更新默认库、重启服务或修改原始Trace。其余候选调查、递归事实交付及集成清理保持原收尾范围；没有新增优化任务。

## 2026-10-14 合并双帧函数比较复用

测量帧绑定ABI 3新增函数比较原始四轴、差值及排序缓冲，合并双帧ABI 2在同次原生测量／调查调用内交付。最终函数见证直接复用该排序，删除内核第二次函数排序。Python从这些已完成列恢复比较字段，不重新拼列后提交函数差值；资源整数投影仍独立有界，普通独立测量入口继续共用既有批量投影。旧ABI不按新布局调用，部署需重编译；不改变首根因、优先级、缓存身份或取证范围。

build/perfsage-pair-single-function-20261014.dll独立构建成功；双帧批次、测量投影、原始调查、启动对比及运行时集中61项通过。新增多函数测试要求合并路径第二次投影只含资源、不含函数排序范围，并与独立完整调查一致。现有5组Trace双帧事实完整根因输出相等，七轮独立测量／帧／决策中位数38.99ms、合并36.20ms；仍有波动和单轮退化，此样本只支持该组合点减少重复函数计算，不证明4000份吞吐或整任务稳定提速。

契约、doctor能力和UML权威源同步，04-kernel单独重绘，106类／8视图通过。没有修改原始Trace、替换默认库或重启服务；四个主文件的其他计算职责及集成清理仍按原范围收尾。

## 2026-10-14 后续修正：恢复应用帧主分析，关联线程仅追加

用户要求撤销新端点链路主导分析，恢复主线程＋RenderThread 的原长帧／多短帧逻辑。Fence 倒序链路仅定位应用范围；匹配失败继续原应用标记找帧，found 不降级。原生 perfsage_match_application_frames 以同 Trace 的 TID、实际帧起止匹配已选帧，拒绝错线程、相邻时间及重复选择身份。新增匹配接口实际接入窗口组合入口，doctor 验证符号；ABI 6 原布局不变，必须重新编译原生库。

长帧基础查询明确传入当前帧号，复用原精确 ID 的主线程／RenderThread 联合事实与根因引擎。其他已关联线程只查询其实际标记范围，结果由 AnalyzedCandidates.related_details 单独借用并发布为 related_thread_analysis；短帧只取浅层图证据，不调用单短帧根因分析。报告把这些线程合并到一个帧页并追加解释，原第一条根因和统计不变；原首条未明确也不被附加线程解释替换。重复报告按追加解释身份去重。旧逆链端点选择、排行及覆盖率不再控制当前主分析，但保留旧结果与内核能力兼容，不据此更新冻结基线。

Windows 10、Python 3.8.3、项目 LLVM 构建通过，outputs/fence-application-first-20261014/perfsage_vnext.dll。106 项相关原生／共同根因／报告测试通过，final.xml 及 final.log 保存结果；其中实际 query_snapshot 管线确认主线程＋RenderThread 联合事实及同一帧内附加线程图，并测试原首条明确／未知、无关联、错帧、重复生成和短帧路径。扩大窗口回归 106 通过、45 失败，初次 regression.xml 与前一版本 47 个失败身份对照没有新增失败；没有更新冻结输出基线。JS 图证据测试通过；UML 106 类、8 视图校验通过。Linux 部署与商用 Trace 效果待验证；服务与默认原生库没有替换，已完成报告不自动重写。

复现：按前节构建命令将输出目录换为 outputs/fence-application-first-20261014，并指定其 PERFSAGE_NATIVE_LIBRARY；以 `PYTHONPATH=src;tests` 执行 `python -m pytest tests/test_application_fence_enrichment.py tests/test_android_joint_frame.py tests/test_fence_window_contract.py tests/test_reverse_fence_chain.py tests/test_window_failed_reporting.py tests/test_running_load_semantics.py tests/test_binder_caller_attribution.py tests/test_window_pre_frame.py tests/test_analysis_core.py tests/test_unified_analysis_core.py -q`。Linux PYTHONPATH 分隔符为冒号。outputs/fence-application-first-20261014/benchmark.py 仅测紧凑编码与原生匹配，4000 对身份冷约 13.24 ms、暖均约 11.10 ms；不代表 Trace 导入或端到端速度。更新需运行 update 重编译、重启并重新创建分析任务。

## 2026-10-14 双帧测量差值和排序迁移

paired_facts 的函数整数增量、影响排序和资源整数增量接入 perfsage_pair_measurement_deltas。C++ 校验全部减法溢出和互不重叠排序范围后才发布，影响相等保留名称次序；Python只装配身份并恢复标签。普通双帧与合并帧直接借用同一个 measurement_columns。删除合并帧重复列提取函数、逐对投影回调参数和生产路径的函数差值算术／排序；旧完整比较仅为不支持数值域的既定参考。core 默认两列返回保持，内部 with_columns 调用延迟函数字典投影。

首版重新编码已展开函数字典，实际5组双帧显示明显变慢，因此替换为直接借用已完成测量列，并禁止生产路径的中间函数字典投影。独立库 build/perfsage-pair-projection-20261014.dll 构建成功。投影、函数测量、双帧调查及运行时集中60项通过；补充禁止中间字典测试后专项5项通过。现有5组双帧的完整测量结果与原参考一致；最终测量加投影10轮中位数原参考71.66ms、新路径75.91ms，仍未证明稳定加速。仅此事实投影样本，不包含重新解析或完整报告，不外推4000份任务收益。

契约、迁移说明、doctor能力及UML权威源同步，04-kernel图单独更新，模型106类／8视图校验通过。频率标量、帧头差值、部分候选组织和递归事实交付仍按原收尾清单未完成，不把此项称为全部四个文件替换完成。没有重启服务、替换默认库、修改事实缓存版本或重生成冻结基线。

## 2026-10-14 调查计算同进程有界分发

InvestigationRuntime 删除 spawn 计算池，复用运行所有者的有界线程池。源分组、每批8个窗口、执行capacity、输入顺序、缓存由调用方提交及取消检查保持原约定；不改解析工具的进程管理。C++ 经CDLL执行数值计算，事实与只读列不再为调查跨进程序列化。MechanismFacts 对 FunctionRows 只建立调用私有列表头和测量描述符，源记录与数值列保持借用，防止并行测量替换源描述符。

独立原生库 build/perfsage-investigation-thread-20261014.dll 构建成功。调查运行时11项、机制与原始双帧调查22项通过，覆盖线程借用身份、描述符隔离、结果顺序、容量恢复、池复用、缓存命中及取消。现有24条已保存Trace事实的完整根因对照一致：两进程2.260秒，同进程两线程1.144秒。这个测量只包含调查分发和计算，不含解析与报告，不用于声称整任务或4000份规模已达标。默认库与服务未替换，原始Trace未修改。

本轮收尾不增加优化项。此前“六个文件”的描述混合了计算、编排和投影职责；当前仍有待收敛计算职责的四个主文件是 trace_pipeline_vnext.py、analysis/rules.py、analysis/paired.py、analysis/paired_facts.py。GC／网络主要数值计算已接入共用内核，保留的输入解码、文字投影和既定参考域不作为重新整体替换的理由。四个主文件之外的原生实现／绑定属于对应模块交付；集成验证和无引用旧路径清理仍是原任务要求，不新增性能探索作为收尾前置条件。

## 2026-10-14 窗口 Fence 端点区间、卓易通直连与原找帧兼容

用户指定的业务变化：窗口只占一个帧页条目；CompThread 按完成时间半开盘点。卓易通从 CompThread 直接回溯 AOSP 的 SurfaceFlinger、RenderThread 和应用同帧号，不经 render_service／RSUniRender。前后关联点完整时，每个物理线程按自己的前一切片结束到当前切片结束连续取证，应用侧可早于观测窗口；短帧、长帧和非绘制工作共同保留。典型帧仅作为重点，不能丢掉其他异常间隔。时间顺序关联不升级为 Buffer 身份证明，等待返回仍为硬件完成上界。

新链无可分析范围时调用原应用帧查找。原选择职责局部迁入 C++，Python 原规则仅保留为显式对照 oracle，紧凑索引按 Trace 缓存帧标记。两种命中均为 found，报告只记录来源，不以兜底身份降低状态；没有命中才 not_found。找帧与机制支持仍分开，首根因由共用规则产生。Fence Chain ABI 6 保持 24 列输出，status=5 表示完整逐线程端点范围；八列贡献 ABI 区分该范围与旧分段范围。完整上游关联范围贡献不因墙钟位置早于观测窗口被裁掉，解释量受实测贡献、线程区间和 Fence 间隔预算限制，重叠线程贡献保守去重，未支持机制不增加解释量。

Windows 10、Python 3.8.3、项目 LLVM 构建通过，产物为 outputs/fence-endpoint-coverage-20261014/perfsage_vnext.dll。相关原生、共同根因及报告行为 86 项通过（verified.xml）；12 个窗口相关文件 104 通过、47 失败（regression.xml），失败身份均已存在于此前 HEAD 基线，不更新冻结输出消除失败。JS 图证据测试通过，UML 104 类／8 视图校验通过。尚未进行本次 Linux 部署、商用 Trace 或完整 4000 Trace 端到端验收，未自动打开报告或重启服务。

复现构建：`PYTHONPATH=src python -m perfsage.vnext.build_native --output outputs/fence-endpoint-coverage-20261014/perfsage_vnext.dll`；测试使用 `PYTHONPATH=src;tests`（Linux 为冒号）及 PERFSAGE_NATIVE_LIBRARY 指定上述新库，执行 `python -m pytest tests/test_fence_window_contract.py tests/test_reverse_fence_chain.py tests/test_window_failed_reporting.py tests/test_running_load_semantics.py tests/test_binder_caller_attribution.py tests/test_window_pre_frame.py tests/test_analysis_core.py tests/test_unified_analysis_core.py -q`。图证据：`node tests/frame_trace_evidence.test.cjs`。合成性能脚本 outputs/fence-window-fallback-20261014/benchmark.py 仅测紧凑编码和原生帧选择，4000 标记冷约 8.91 ms、暖均约 9.99 ms，不等于 4000 份 Trace 的解析或端到端性能。部署需 update 重建原生库，已发布报告不自动重写。

## 2026-10-14 分发载荷与报告数据分离

InvestigationRuntime.window_input在实际分发载荷中剔除frame_trace_window和frame_timeline，补齐旧frame_trace／continuation过滤之外遗漏的实际展示字段。根因与双帧策略不读取这两项，函数、资源、等待和身份事实仍借用原对象；父进程保留完整报告数据。原缓存任务及缓存身份不变，未增加结果版本、调查规则或取消／预算变化。

分发边界9项通过，覆盖真实spawn、单双侧载荷、返回顺序、取消、池复用、缓存命中及不可序列化展示对象。donghu.ftrace的doFrame 641493实际事实载荷pickle为31444→24830字节，完整根因决策一致；这是一个帧的传输量对照，不外推整任务耗时。并行Fence接口继续更新，本次真实数据验证直接使用应用绘帧事实，不回退或覆盖其新源码。默认库和服务未替换，原Trace未修改。

## 2026-10-14 网络证据展示与旧窗口测试修订

按已批准的业务要求，合成报告用例不再要求明确DNS证据与“原因待确认”同时存在；缺少合成帧链路的Fence用例不再从附近doFrame和网络调用推断“多帧已绘制”。网络影响比例过滤拆为独立事实调查测试，仍覆盖低比例拒绝和达到比例准入。没有重生成真实Trace冻结报告或分析基线，此为明确业务契约维护，不是结构重构自动改变预期。

测试发现DNS从补充结论提升为首条后，空的补充列表使旧展示条件丢掉已有Trace窗口。报告适配器现在允许带明确标记的已知首条结论借用该窗口并恢复证据标记；未知占位不因此改变展示策略。图证据行为测试通过。窗口联合复测期间，并行修改新增C++应用窗口选择入口，原验证库缺少该符号；保留并行源码并重建当前库，相关三个窗口用例全部通过。此结果限定所复测的失败项，不宣称所有并行新增用例已验收。默认库和服务未替换。

## 2026-10-14 群组统计测量合并与引用清理

工作台cohort通过fact_summaries将函数及资源事实按8个作用域的有界批次一起交给既有统一测量ABI 2，保留输入次序、频率标量类型和参考域，不再分别调用函数批次及每行资源测量。17项相关测试通过，19作用域原生调用为8／8／3，函数及资源输出与原路径一致。旧_function_summary单作用域包装以及engine中的旧导入别名删除，src／tests／scripts引用审计未留下调用。

_attach_pair_comparison仍用于工作台、启动对比、真实数据复核工具及独立行为测试，不能当作无引用代码删除。启动取证和调查之间存在取消观察点，本次未重排成跨启动批次，也未改变预算语义。精确参考实现仍覆盖不可表示输入，不以删除测试或兼容入口冒充主链路接管完成。默认库和服务未替换。

## 2026-10-14 资源汇总和批次联合验证

资源摘要累加并入统一分析测量ABI 2，在已有双侧测量调用内计算竞争线程累计、I/O时长及阻塞调用次数，中断／空闲字符串键碰撞保留来源后值覆盖。Python恢复字段和原标量类型；正常路径不再调用旧资源累加分支。超出int64的输入保持既定精确参考，不扩张兼容编码。资源结果和频率下标在全部函数测量成功后一起发布，安装及能力检查同步接口。

等待链、帧优先级、GC／网络、原始双帧、资源和函数测量、启动对比、反向Fence共13个测试模块一次运行，176项通过、3项失败。新增混合Sleep／Running对照发现子节点误用了父节点经过展示命名空间转换的函数ID，已改为借用转换前视图，随后等待链及上游调查两模块35项全部通过。另两项网络报告／短帧窗口预期，在关闭本批帧计算和源规划后仍出现相同差异；保留原断言，不改冻结预期。当前不是全部回归通过的声明。

现有Trace留存5对原始事实，分阶段／合并路径完整决策一致，解释187285000 ns，局部52.10／29.12 ms。donghu.ftrace实际反向链5个阶段取证约320.74 ms，参考投影12.84 ms、合并计算30.32 ms，完整输出一致；此小样本合并路径更慢，不外推大批量提速。源Trace、历史基线及默认库未修改，服务未重启；4000份验收由用户执行。

## 2026-10-14 帧优先级选择迁移

FrameEngine ABI 9接收目标与阻塞线程的原始优先级时长行。C++按原次序处理相等时长；目标从全部行选择，阻塞线程仅从已知优先级行选择，未找到时使用原调度优先级与Runnable时长回退。低优先级最小时长及比例门槛在同次调用计算，并返回选中行位置和时长；双帧状态见证使用内核返回贡献，不依赖旧Python预计算字段。

Python的正常帧投影移除重复max选择和门槛计算，旧Aux低时长、低门槛及阻塞优先级时长输入字段删除。原始行、线程优先级语义、平台阈值、证据标签、固定首条根因和持久版本保持不变；超出数值协议的输入仍在明确参考域处理。新库严格构建成功，行为测试按本批统一执行安排待验证；默认库及服务未替换。

## 2026-10-14 等待链和双帧准入批次迁移

Sleep源ABI 2直接返回上游事实请求、稳定主导状态、调查类型及节点请求范围；Python移除重复主导状态选择和区间筛选。双帧原始头部由perfsage_plan_pairs整批接收，C++计算影响门槛、联合帧调度覆盖准入及五状态调查顺序，Python按返回码恢复原诊断和标签。函数与资源事实不进入准入，保持早停及双侧测量边界；范围、预算、输出和持久版本不变。不可表示的输入继续使用既定明确参考域，未增加默认静默回退规则。

GC结果复用按作用域而非网络阈值标识，避免同帧或双帧在网络策略不同的情况下重复调查GC；网络策略仍独立。双帧最终partial／explained状态直接投影已有C++裁决，不再重复判断。新原生源码已接入构建、安装清单和doctor能力检查；本批统一行为测试及现有Trace对照尚待执行，不是可部署完成声明。

## 2026-10-14 Excel URL 超链接规范化

输入接入继续由 Python vnext.window_inputs 负责，不属于 C++ 分析内核。已有 OOXML 超链接关系读取保持真实 Target 优先；补齐 HYPERLINK 公式的字面量地址读取，不依赖显示文字或 Excel 的公式缓存。URL 与 Trace 链接列共用解码，支持逗号／分号参数及转义双引号，HTTP 参数、百分号编码和片段原样保留。仅投影地址字符串，不改写上传文件、不执行动态公式；引用单元格或拼接表达式给出行号／字段错误，避免将显示文字误当地址。输入行结构、时间窗单位、根因决策和缓存版本不变。

合成 OOXML 验证纯文本、超链接关系、两种公式分隔符、无缓存公式、转义字符、动态公式拒绝和原文件不变；Excel 读取与工作台准备组合 30 passed（Python 3.8）。没有真实 Excel／内网下载验收或服务重启。

额外 workbook-only 端到端检查 2 passed、2 failed：HTTP 下载已成功，后续窗口／启动解析使用已消失的 `.copying` 路径而失败。通过在独立测试进程装载 HEAD 原始 window_inputs 再运行两个 HTTP 用例，原样复现 2 failed，故不是本次超链接解码引入；该下载后文件身份／路径问题待独立修正，没有通过改测试预期消除失败。

## 2026-10-14 高负载的 Running 证据边界

共享函数高负载主判定已采用独占 Running，目标／基线对比采用 Running 增量，墙钟耗时只作为范围详情。此次核对 Running、阶段工作、低频点位和阻塞线程补充解释的计量，未将墙钟等待改记为 CPU 执行。发现并修复零阈值边界：C++ perfsage_select_function 要求正的实测 Running、正的解释时长及原最小贡献阈值；零 Running、缺少 Running 或仅调用次数增加不支持高负载。Python 既有显式参考路径保持一致，未新增回退入口。非零 Running 的原阈值、供给／中断优先级、首根因顺序、墙钟详情和取证范围不变。调查版本有意升为 42-running-load-evidence；事实缓存 schema 不变，已发布报告不自动重写。

新建 test_running_load_semantics 用长墙钟短 Running、真正执行占用、零 Running、缺失 Running、绝对／目标基线和零阈值构造行为测试。原生测试禁止调用 Python 独占计量 oracle，证明实际执行新 C++ 路径。Python 3.8 参考专项 6 passed、6 skipped；新内核专项 12 passed；此前包含帧、启动、双侧计量、函数 kernel 与 Binder 的组合 67 passed。编译命令为 `python -m perfsage.vnext.build_native --compiler .toolchain/LLVM/bin/clang++.exe --output outputs/running-load-20261014/perfsage_vnext.dll`，验证用 `PERFSAGE_NATIVE_LIBRARY` 指向该产物。未修改冻结基线，没有真实 Trace／Linux 部署验收或服务重启。

## 2026-10-14 双帧资源投影收敛

双帧合并内核入口不再在执行前调用完整的 _project_pair_measurement。前置装配只保留 Running 内核所需的中断差值；频率／限频差值由既有合并 C++ 测量直接绑定，完整公开资源和函数差异在内核成功返回后投影一次。没有增加第二套根因规则、缓存版本或兼容分支，早期准入、调查顺序和完整输出不变。仍需继续接管其他 Python 调查步骤。

双帧批次及原始调查29项通过，包括合并路径每侧完整资源摘要只投影一次、混合准入、不同策略、取消和频率／限频绑定。现有Trace留存的5对原始取证事实，分阶段与合并内核的完整决策一致，4对无劣化、1对部分解释，解释187285000 ns；局部耗时39.53／25.39 ms包含整个分阶段／合并边界差异，不作为本轮单独收益或4000份任务时限证明。默认库和服务未替换，源Trace未修改。

## 2026-10-14 官方供给列跨窗口复用

官方 read_compact_query_facts 通过 open_fact_index(reuse_supply=True) 借用该源已完成读取的频率／限频元组，避免每次扩大窗口重新读取全源数值行。每个 Index 仍拥有独立只读 SQLite 连接，保留关闭与线程检查；不缓存连接或将跨线程句柄藏进全局单例。身份使用路径、大小、mtime、ctime，原官方依赖校验在复用前执行。失败的未完成生成器不发布部分缓存，独立 Index 默认关闭释放自己拥有的列。

SourceQueryRuntime 在驱逐、阶段释放与退出时删除该源私有缓存；启动实例复制小型缓存字典，仅借用已完成的不可变行元组，各自保留独立事实／索引、SQLite连接和预算。未预热的列仍独立读取。公开供给事件、原始CPU值与格式化、同刻源次序、携带采样、窗口、预算和持久版本不变。删除的重复执行是重复窗口的源行读取，不删除仍供独立调用的窄查询实现，也不声称其他事实已由完整源会话接管。

启动借用补充顺序／并发两项行为测试，与已有供给测试合计7项通过；两实例复用预热列不再查询频率／限频，缓存字典和查询索引不同，副本修改不污染来源。没有取消独立调查的隔离以换取共享缓存。

两份现有官方DB经过来源供给预热后，各三个独立启动调查窗口的准备输出全等；移除缓存的原路径与借用路径耗时分别8.98→5.45秒、6.20→5.63秒。此对照仅执行调查事实准备，未包含完整启动决策；执行次序及OS缓存未隔离，不外推全任务收益。原DB及Trace未改。

供给借用、Streamer和源生命周期组合66项通过，覆盖扩大窗口只读两类行一次、源驱逐后重新读取、失效快照拒绝、失败不发布和关闭检查。两份现有官方DB各三个窗口的完整事实与每次重新读取路径全等：6.19→4.64秒、5.86→3.83秒；源缓存分别35395／22351行。次序和OS缓存未隔离，只作为局部准备收益，不外推端到端或4000份。原DB／Trace未改，默认库和服务未变；类图与契约同步源内供给借用边界。

## 2026-10-14 官方 DB 函数选择的查询计划收敛

TraceStreamerIndex.select_functions 保持公共签名与完整记录投影。函数名超过400个时先核对名字查找计划；已有适用索引的导出DB维持原分组查询，避免为既有快速路径增加选择表。没有名字索引的标准字符串目录通过私有TEMP选择表一次查询，SQLite负责筛选和排序，Python只提交键并恢复既有字段。不修改导出DB，不改变父ID、进程归属、窗口半开语义、行次序或缓存版本。

重复键仍保持原400键IN分组的多重性；非字符串参数及特殊排序规则保留原SQL语义。TEMP表在私有savepoint内创建和释放，异常回滚只作用于该savepoint，恢复原事务状态，不提交或回滚调用者的读事务。小目录、空输入和fallback_limit仍共用原窄查询，不复制事实解码。

首次尝试对所有大目录强制选择表，在两份现有190／245 MB官方DB中没有收益：原2.41／1.85秒，首版2.61／1.99秒；去除多余关联后仍约持平，因此未把它作为生产默认计划。执行计划确认正常导出使用ps_callstack_name与ps_thread_itid索引。最终适配只处理缺索引场景：从真实DB复制并仅移除名字索引，23588个名字和112318条完整记录全等，59次查询20.59秒降至一次1.92秒。这是缺索引取数阶段的局部收益，不外推正常DB、整个任务或4000份时限。

适配及Streamer契约组合57项通过，覆盖只读原件字节不变、窗口、跨分组重复、投影失败清理、原事务保留及索引路径不创建TEMP表。验证的约190 MB私有DB副本已删除，原DB和Trace未改。没有增加配置、持久索引、源会话类别或修改分析规则；类图已有事实索引接口及值类型不变。完整源事实接管与固定验收仍未完成。

## 2026-10-14 双帧深化准入与过渡分支收敛

paired._prepare_pairs 在身份、覆盖、持续时间和原状态计划准入之后才包装函数列表及编码测量；早退出结果保持原名称、状态次序和诊断。pair_metadata 共用既有配对身份／状态投影，避免为准入遍历资源明细。混合批通过独立位置映射编码目标／基线，只测量实际需要深化的配对；版本基础测量、改善统计、分母、预算、缓存身份及原始输入不变。

paired_frame_kernel 删除只合并测量／根因的过渡提交分支与 paired_available 转发，能力准入统一要求完整配对整帧ABI 1。数字候选及最终裁决在同一次内核调用，Python只投影并核对位置；有效的未支持域仍使用共用参考，不为旧库保留分级执行。doctor 增加完整配对计算能力检查，既有类图 compare_batch 和 measure_and_investigate_batch 接口及公共值类型不变。

定向组合28项通过，含不可遍历的排除事实、交错原位置、输入不修改、独立重复、预算外退出、取消及每批8对的提交计数。现有5对真实帧与原先先测量再准入参考的完整输出全等，测量作用域10→2。两轮65.14／80.77 ms对15.45／24.12 ms包含既有组合内核与冷热差异，不宣称纯剪枝倍率、整个任务或4000份规模收益。旧 measure-then-admit 准备代码已替代；独立 measure_pairs 仍供匹配及统计使用，不能误删。未替换默认库或重启服务，完整源会话与固定验收门禁仍未完成。

## 2026-10-14 Fence 窗口反向链路

新增 native/fence_chain.cpp 与 analysis/fence_chain.py 窄目录边界，给定窗口按 CompThread_ 合成帧与窗口的交集判定覆盖，倒序关联 RS 同 vsync 链；应用帧可以早于窗口。鸿蒙采用应用与 RS 的 transactionFlag，卓易通采用前序 SurfaceFlinger 送显顺序及精确 DrawFrames/doFrame 帧号。删除 window_analysis 的旧最近应用帧关联函数；新入口不再优先选择长 doFrame 或预先用应用负载裁掉 RS 候选。联合应用／渲染及后续阶段范围、贡献排序在 C++，事实查询复用现有能力，阶段根因一次批量调用共用整帧引擎。绘制前忙碌间隔复用现有 extend_busy_gap 准入，不改纯 Sleep 和门槛语义。

这是明确授权的覆盖与取证范围业务变更，未重生成冻结基线。没有 CompThread_ 或同 vsync RS 链时保留未关联状态，不声称无丢帧；Fence 等待结束仍不冒充硬件信号。重复送显校验后，现有 donghu.ftrace 保留一条完整链、一条旧应用送显重复使用诊断与九条缺少 RS 渲染链的合成记录。实际窗口完成联合应用／渲染及后续四段查询、根因计算和生产报告渲染，主要发现来自 RS 合成及主线程而非应用侧。donghu_tieba_frame.ftrace 无 CompThread_，不能据此验证完整新链路。新行为定向测试 13 passed，覆盖窗口外应用帧、窗口外先前送显消费、半开边界、精确帧号、多 transactionFlag、批量内核提交、绘制前忙碌间隔及纯 Sleep。未部署或重启服务。

## 2026-10-14 双侧测量与整帧计算统一调用

测量整帧ABI 2同步接收双侧函数／资源作用域、完整整帧节点和名称关联。C++直接把测量组、独占Running与调用增量、频率／限频中位数传入既有整帧引擎；包括联合帧独立线程的供给判断。Python不在测量和根因计算之间恢复完整差异字典或再次提交数字。只认可包含资源轴的ABI 2，不把中间实验ABI 1当成同一布局。原始缓冲只读，派生组归本批，根因结果句柄覆盖投影及取消析构。没有新根因规则、查询范围、预算或缓存版本。

core和frame_kernel已提取窄准备／投影组合点，原独立入口委托共用实现，不保留两份适配代码。支持域的paired批次跳过已完成的原根因提交；数字不支持域及仍在使用的独立测量消费者保持共用精确参考。候选生成和最终裁决仍未全部接管，递归事实准备也未达到完整源会话，下一步限定继续合并这些既定部分。

严格构建最终build/perfsage-measured-frames-m04-v3-20261014.dll完成。双帧批次与原始差异25项定向测试通过，另有双侧限频在计算前进入Runnable判断的单项验证通过，覆盖8／8／3有界提交、重复独立性、政策、准入、取消和候选次序。现有保存的5对真实帧完整差异结论全等，局部一次参考74.41 ms、组合69.26 ms；样本小且无全量解析，不声称稳定整任务收益。业务对照使用相同最终布局的v2实验库；最终v3仅将握手升级为ABI 2拒绝旧实验布局。原测量先返回Python的实现次序断言改为验证调用／调度列的同一拥有者，业务断言保留。服务、默认库和冻结基线未替换。

## 2026-10-14 窗口覆盖与缓存驻留分离

相同源交错查询两个窗口时，workers=1 的容量驱逐曾删除 `_query_hydration`，后续仅装配新窗口；workers=2 保留原窗口并集。合成复现中同一 decodeImage 的 ID 因此为 1／2，并影响父子归属和跨窗口 CPU 资源端点。驱逐不是新的取证范围，不能以此改变事实。

共享 `_hydrate_query_facts` 现在把成功覆盖记录单独保存在源内，只含合并后的纳秒区间。原事实列、记录缓存、索引和 native 拥有者仍按既有驻留规则释放；重入按原并集重建，失败不提交新覆盖。未新增解析或根因规则、兼容入口、缓存版本或跨模块接口；既有未驱逐路径的装配和优先级不变。完全重建的成本仍需优化，不用保留全部事实换取一致性。

窗口、驻留、取消与预算、联合帧、双帧、启动和共享状态源组合 127 项通过。新增断言比较 workers=1／2／4、容量驱逐、阶段释放、函数父子身份、CPU 空闲配对、限频来源和重入失败；运行期索引对象地址不属于事实比较。相同请求的完整双Trace workers=1／2均为24结果、12目标丢帧、5匹配，7项分析及7项报告全等；耗时166.8723／170.0065秒，不归为性能收益。记录在outputs/query-coverage-workers1-20261014与outputs/query-coverage-workers2-20261014；原冻结基线未修改。

额外窗口组合为70通过、39失败，包含历史摘要及包名／帧归属等旧预期；该范围尚未全部归因，不声称窗口门禁已通过。遵循收敛要求，后续不反复运行这一大范围集合，按模块交付定向验证并保留失败记录。

## 2026-10-14 等待链源计划替代逐层回调

Sleep源ABI 1借用既有等待图及五状态轴，原始Sleep位置和唤醒状态标志只登记一次。C++通过有来源次序的区间索引，在同一次请求中完成Sleep片段选择、唤醒遍历、贡献排序、区间合并、上游选择及循环／深度／节点预算终止，整体交付事实请求计划。Python只按计划批量查询、恢复名称和组装结果；查询与参考叶子投影能力由事实组合入口显式注入，不反向导入Trace管线的私有实现。整条链的辅助事实使用一个query批次，不在每层重复查询和打包同一请求。

原perfsage_sleep_requests、PerfsageSleepFetch、ctypes回调及其递归交付函数已删除；公共睡眠取证入口委托同一源计划。源登记使用紧凑数字缓冲，不创建全源Python元组列表；原生Sleep索引为三列，唤醒标志为密集数组。计划输出在查询前独立投影并释放，失败不提交剩余预算。共用事实请求构造保留原纳秒精确区间、微秒公共边界、profile和次序。规则、第一条结论、缓存版本及冻结基线不变。

旧Python文件analysis/sleep_requests.py也已删除，不保留转发或兼容别名。薄聚合适配、标签恢复及请求构造统一到sleep_source.py，事实管线和测试直接依赖这一权威入口；原控制器测试重命名为test_sleep_source_plan.py，所有有效断言保留。生产源码、开发脚本、测试及工作流的引用审计无旧模块依赖，97项组合通过，另有旧模块不可导入断言。仍未全部迁移的事实查询及不支持数值域的参考不冒充已替代代码，其退役门槛继续由原契约约束。

严格构建build/perfsage-sleep-source-m04-v4-20261014.dll通过。等待、预算、取消传播、析构、联合帧、双帧、启动、运行器和共享源最终组合97项通过；包含一条链一次规划／一次事实查询、短Sleep片段、重叠及不连续范围、亚微秒边界、循环和非法零时长状态。窄接口注入、事实返回数量校验以及同图并发登记一次均已覆盖。doctor确认Sleep源ABI 1能力握手，04-kernel类图已从权威模型重生成并检查。

现有双Trace按同一workers=1和固定旧原生控制器对照：旧177.3194秒，新156.4036秒，新采样峰值735633408字节；24结果、12目标丢帧、5匹配，7项分析和7项报告全等。新路径实际执行56次源计划，只有3次源登记。对照在outputs/sleep-source-m04-native-reference-20261014与outputs/sleep-source-m04-controlled-20261014，固定旧源提交为39df168a97ab8e8f057e357d24fbc7c3ce72b141，源码摘要902d43a4632cb6f2e18b4066dadd415f6cf41d7b63ffc5823b09b7eaabcacf51；仅本地oracle脚本使用，不引入生产旧ABI开关。解析也变快且负载未隔离，不把整任务差值归为本模块稳定收益。

最初workers=2的新运行128.9316秒，7项分析与先前结果全等，报告只有两处新增lock_group字段；同workers、当前报告代码对照已消除此混杂。另观察到workers=1与既有workers=2结果中的CPU资源与函数ID差异，旧原生和新源计划在相同workers下全等，但跨并发一致性尚未验收，不能归为本模块已修复。历史窗口摘要差异也继续保留。完整KernelSession、辅助机制事实接管、双帧三阶段合一及4000份时限仍未完成；默认库和服务不变。

## 2026-10-14 共用入口收尾回归

本轮只修复失效的非冻结测试夹具，不修改生产分析规则。解析进程池重试测试原先没有路径，实际被导入过滤器提前剔除；现在使用合法合成ftrace及实际内容摘要，经过原接入、拷贝、解析池和清理入口。覆盖首个或第二个结果消费时进程池退出，断言只重试未消费内容、同内容别名保持顺序和共享事实、两份内容只占两个解析worker、路径恢复及外部原件不删除。未绕过过滤器或重生成基线。

取消恢复、等待链、双帧、启动、运行器和部署worker组合75项通过；用例流水线、版本生命周期及调度组合的其他45项通过、2项跳过，该轮包含修正前的一个夹具失败，已由上述重跑覆盖。结果按位置读取、外存结果、存储、清理与保留组合92项通过、1项跳过。

窗口扩展回归最初7项失败，关闭原生内核后仍是相同7项。非冻结应用夹具使用有效包名，联合帧断言按现有主线程和精确帧号RenderThread共同调查检查，不再要求再次独立调查RenderThread；6项恢复。完整扩展组合62项通过、1项失败，耗时45.61秒，涵盖联合帧、Fence身份、窗口范围、目标准入和工作台窗口失败。剩余window_pipeline_refactor_golden完整输出摘要仍与当前Python路径不一致，保留原断言和摘要，不以刷新冻结值放行。其差异须与既有业务变化逐字段核对，不能据此宣称共用入口门禁全部通过。

当前整帧ABI 8测试库仍为build/perfsage-pair-functions-m04-20261014.dll，默认库及服务未替换。等待递归控制由C++拥有，但每层仍回调Python查询事实；双帧测量、根因和裁决仍是三个批量阶段。以上未完成项继续约束交付，不把测试维护当作新的性能收益或4000份规模验收。

## 2026-10-14 函数差异候选计划并入整帧内核

整帧ABI 8在既有请求中接收函数名称组、原始独占Running增量、不完整标记及候选阈值。C++按原顺序执行包装点位排除、不完整标记优先及非负增量阈值，返回skip／incomplete／work与数值；没有新增筛选调用。Python按原comparison顺序恢复诊断、文字和全部应校验候选的标记，再由原裁决批次处理贡献。基线独有且没有目标函数名称组的负增量保持忽略，不伪造目标工作；阈值进入调用内缓存身份，变更不能复用旧计划。

83项联合帧、批次、双帧、启动、运行器、测量及报告测试通过。新增计划与原规则逐候选对照，覆盖四种包装点位、不完整、短调用及基线独有候选；支持的原生路径禁止再次运行Python筛选。阈值变化强制重新计算。原生产逐项筛选已替换，非原生／不支持数值域保留窄参考，未增加入口差异或旧ABI编码。doctor只认可整帧ABI 8，原ABI 7布局不误用。

严格构建build/perfsage-pair-functions-m04-20261014.dll成功。现有双Trace102.3502秒、采样峰值925298688字节，24结果、12目标丢帧、5匹配及14项分析／报告全等；前轮86.7907秒，解析和查询也更慢，不能宣布稳定性能收益。产物outputs/pair-functions-m04-real-20261014。DifferenceInvestigator.plan_function_candidates及契约同步，只重生成04-kernel图并检查；默认库、服务及冻结基线未改。候选计划按输入事实直接进入C++，但完整源事实递归及测量／根因／裁决三阶段合一仍未完成，继续按收尾范围实施。

## 2026-10-14 原始候选贡献交付C++裁决

双帧等待、供给及GC候选不再在Python先计算目标贡献减基线上界；现把两侧原始量交付裁决ABI 2，同一次perfsage_decide_pairs内完成非负增量、阈值、最强证据、保守贡献上界和最终次序，返回原候选位置对应的数值。Python仍恢复原证据文字，所有原应校验的候选标记继续校验，不仅校验最终选中项。量化函数候选作为基线为零的事实输入，未改变其名称过滤／阈值路径；这部分选择仍待接管。

74项裁决／双帧／启动／运行器／报告／测量组合通过。原始贡献与量化贡献的随机对照一致，正负及int64边界保持；正差溢出在整个批次输出前拒绝，非法后请求不能写入前请求或候选数值。Python能力握手与doctor只认可裁决ABI 2，不把旧结构误用；不支持数值域保留原精确参考，不更改预算、测量、优先级或缓存版本。原ABI 1结构编码已替换，无双编码开关。

严格构建build/perfsage-pair-contributions-m04-20261014.dll成功。现有双Trace完整86.7907秒、采样峰值925175808字节，24结果、12目标丢帧、5匹配及14项分析／报告投影与前轮全等。解析和查询也变快，不能把相对107.5087秒的差值归为本计算迁移；没有单独宣称性能幅度。产物outputs/pair-contributions-m04-real-20261014。契约及DifferenceInvestigator.reduce_candidate_batch原始量签名已同步，仅04-kernel图重新生成并检查；没有替换默认库、重启服务或改冻结基线。仍未一次接管完整候选选择、事实递归及整帧三阶段，这是收尾未完成项。

## 2026-10-14 双帧测量与裁决批次集成

既有双帧根因批次之前的原始测量及之后的贡献裁决现也按最多8对提交。measure_pairs把双侧作用域按目标／基线位置打包给perfsage_measure_analysis_scopes；候选恢复原状态差异次序后统一交给perfsage_decide_pairs。测量、候选构造、裁决和标签投影分开，不通过存储结论决定调查分支；双侧重新测量、调用内列复用、覆盖门禁、候选阈值与保守贡献上界保持。

72项双帧／启动／报告／测量／裁决／运行器／根因批次测试通过。19对请求的实际调用计数为测量16／16／6作用域、根因8／8／3请求、裁决8／8／3对，各阶段每批一次；包含边界后的取消、双侧顺序、重复记录输出独立性、不同配置及完整结果一致性。生产中无引用的旧私有单对准备／调查包装及paired_kernel.decide删除；单对公开业务入口和measure_pair仍委托同一有界实现。测试的单对调用适配只用于验证同一批量ABI，没有复制业务规则。

现有5对Trace事实原逐对0.114／0.083／0.069秒、批次0.065／0.086／0.073秒，完整调查相等，暖态无稳定收益。完整双Trace107.5087秒，采样峰值930500608字节，24条结果、12目标丢帧、5匹配及14项分析／报告投影相等；相对前轮89.6552秒更慢，解析及整机负载未隔离，不能证明端到端提速。完整产物outputs/paired-stages-m04-real-20261014，局部脚本outputs/paired-batch-m04-review-20261014.py。

此集成使用既有测量ABI 3、整帧ABI 7和双帧裁决ABI 1，没有新增内核符号、更新默认DLL、服务或冻结基线。StatisticsProjector.measure_batch和DifferenceInvestigator.compare_batch／reduce_candidate_batch的类接口已覆盖这些阶段，契约同步，类图签名不变。Python仍构造候选，递归事实仍未全部内核化，当前三个批量调用不是完整一次调用；仅按收尾范围继续接管，不能靠调度包装宣布目标完成。

## 2026-10-14 双帧根因批次接通

paired.investigate_pairs将最多8对独立原始事实的根因请求一起交给既有perfsage_analyze_frames，随后按原输入／状态差异顺序恢复候选。单对investigate_pair及无外部运行器的attach入口委托同一路径；InvestigationRuntime的同配置pair工作单元也使用批次。不同配置或混合类型仍按自身请求执行，不合并政策。原始双侧测量、覆盖／约束准入、候选证据、贡献上界和C++裁决不变；预算、缓存版本、第一条统计根因和原输入不改写。

49项双帧、启动配对、报告、运行器和根因批次测试通过。新增19对按8／8／3分批，每批根因计算只调用一次，完整输出与原逐对流程相等；无劣化、身份歧义和覆盖不足不进入根因批次，重复请求保持独立输出，取消检查可阻止提交。既有并发运行器验证恢复原顺序及父进程缓存发布。

现有Trace的5对事实局部对照原0.244／0.056／0.070秒，新0.052／0.055／0.050秒，完整调查结果相等；首轮冷态差较大，暖态收益小。完整双Trace89.6552秒，24条结果、12目标丢帧、5组匹配，14项分析／报告投影相等，采样进程树峰值926777344字节。上一轮93.6823秒；解析和负载未隔离，不将差值归为本批次收益。验证脚本outputs/paired-batch-m04-review-20261014.py，完整产物outputs/paired-batch-m04-real-20261014。

已替换原默认逐对根因分派，不保留配置开关；单对接口是现有业务入口的委托，不是旧实现副本。原始测量和最终候选裁决仍分别执行，Python候选构造和递归事实交付未全部迁移，因此不宣称完整一次调用。DifferenceInvestigator.compare_batch及契约已同步，只重新生成04-kernel类图；当前源码未增加ABI或替换默认DLL、重启服务。后续仅按既定收尾范围继续集成与回归。

## 2026-10-14 批量窗口列投影边界

注册查询的C++结果按请求次序连续存储Running和名称列。QueryBatch原先每次attach都对整个批次构造布尔掩码；现以NumPy一次计算分组边界，随后只切选中窗口，去除窗口数乘整批行数的重复扫描。函数来源、名称顺序、重复／空窗口、匿名调用及借用结果拥有者不变；没有复制完整Trace、改变分析范围或增加持久缓存。原掩码生产实现已替换，不保留开关。

43项窗口／等待／共享状态／函数测量／联合帧／调用列／批量内核测试通过。新增随机155个窗口按乱序读取，与原掩码的calls、scheduler、names、ranks和sources逐项相等；删除外部批次引用后已有视图仍可读取。2000个合成窗口、1024000条Running行及每窗口20函数，原9.072／9.790／9.626秒，新0.204／0.231／0.191秒，包含边界建立成本；256窗口原0.220–0.280秒、新0.017–0.059秒。这是投影规模测试，不是2000份Trace。

现有QQ双Trace完整运行93.6823秒、采样进程树峰值924561408字节，24条结果、12个目标丢帧、5组匹配，7项分析及7项报告投影与现有基线全等。该轮合成验证同时运行、解析及负载未隔离，较上轮79.5341秒没有端到端收益证据。验证脚本为outputs/query-projection-m02-review-20261014.py，完整运行产物为outputs/query-projection-m02-real-20261014。接口／ABI／类图签名不变，未替换默认库、重启服务或重生成冻结基线。后续优先完整调查接管与跨阶段准备，而非继续细化本投影。

## 2026-10-14 结果按位置证据路径索引

ResultReader.finding_at原先在未经过iter_findings的读取器中，每读一条结果都扫描完整paths并切片比较位置，复杂度O(F×P)。现在一次构造物理位置到原序路径的Reader局部索引，后续直接查找；整批迭代建立既有索引后释放这个位置索引。未合并观测ID或证据对象，没有改变字段筛选、负位置／布尔位置的既有行为或存储格式。不可哈希的无关路径键按原位置匹配仍不可能命中，整批迭代保留原TypeError；读取源改变仍在原文件代际点拒绝。

60项结果／外存／产物测试通过，另50项展示／解释／归档／位置测试通过、1项环境相关跳过。新测试覆盖重复ID、不同字段选择、独立可变结果、一次扫描计数、迭代后索引复用、无关非法路径及文件改变。4000条合成结果／16000条证据路径逐位置读取，原35.782／32.931／28.138秒，当前2.410／1.464／1.453秒，完整finding全等。数量是结果记录，不是4000份Trace；没有据此宣布任务达标。

现有Trace已发布结果的完整报告数据对照一致，单轮只读投影原1.522秒、当前1.125秒；缓存和负载未隔离，不以单轮差值宣称稳定整批收益。源文件只读，不重新解析、运行调查或生成冻结基线。脚本outputs/result-position-m01-review-20261014.py，--real-only执行现有结果对照；其合成索引文件与原结果分开。

本轮先试过证据池批量SQL，128行／4 MiB上界、原顺序ID及整个结果文件字节都相同，但实测约1秒的现有写入没有稳定净收益。该生产helper和专用测试已删除，result_writer恢复逐行实现，未保留开关或另一套发布路径；实验代码仅在outputs中复现。未覆盖其他窗口的发布修改，契约同步；本次位置读取API、ABI和类图签名不变，服务及默认内核库未修改。完整源会话和一次调用整帧接管仍待完成。

## 2026-10-14 首次帧展示投影外存交接

发布剖析显示帧解释准备约3.63秒、报告约6.35秒，其中为名称恢复构造的完整帧投影会在报告再构造一次。首次prepare将此投影交付调用内PreparedReportFrames外存拥有者，render_run传给只读报告，避免重复细节读取与投影。物理finding位置保持重复身份的独立显示；完成资产发布后绑定结果代际，重复位置、重新绑定及代际变化拒绝。JsonRows在调用退出关闭，位置元数据仅驻留小型索引；持久analysis及解释资产schema不变。

已准备资产不为填充交接重新分析或投影，非索引转换也保留原只读路径；这些是独立使用入口，不新增兼容配置。报告名称恢复仍使用已提交资产，未将调查迁回渲染器。临时帧只含展示投影，不复制源Trace或native句柄。

87项展示准备／外存结果／产物／归档／入口组合通过、1项环境相关跳过；另46项新交接／解释资产／架构组合通过。覆盖全部报告契约输入、重复身份物理顺序、结果不变、封存／代际、关闭及缓存命中不重算。单数据集直接adapt的两项原展示测试仍失败（支持事件列表重复），不走新增交接，不因该失败重生成基线或删除断言。

现有24结果／12目标帧的完整报告数据对照三轮全等：原4.634／5.015／4.169秒，交接3.337／4.280／4.441秒。交接保存12条投影，报告不再调用其投影函数；两轮变快、一轮稍慢，临时行编码成本和负载尚未隔离，不宣称稳定总提速。完整双Trace79.5341秒，导入2.4855秒，峰值924991488字节，24结果／12目标丢帧／5匹配，7项分析与7项当前报告全等；与前轮92.9276秒差异混合解析及负载，不全部归于交接，4000份时限未验收。

本轮先验证官方DB字典关联：旧实验DB缺少当前导出的callstack ID索引，不能将其重复自动索引归于新出口。补齐当前索引后，字典覆盖索引窗口约1.41–1.52秒降至1.02–1.12秒，但另付约0.46–0.49秒和6.1–7.2 MB；TEMP字典实验收益也较小，均未接入生产。两份修改索引的实验副本可从原只读DB重建，不保留为正式资产。

产物outputs/prepared-report-m05-real-20261014，阶段脚本outputs/prepared-report-m05-review-20261014.py。契约与ReportProjector／PreparedReportFrames类图同步，仅生成并检查07-history；模型94类／8图。原始数据、默认内核库及服务不改。完整源会话、跨阶段函数数值传输和一次调用整帧接管仍待完成。

## 2026-10-14 官方供给查询避免重复全表自动索引

实际EXPLAIN显示频率及限频每轮都给27万／40万条measure构建临时覆盖索引。供给仅约2万／3万条，主要成本不是传输。24条现有结果的取证包约8.72 MB，去掉两个绘图字段约7.09 MB，只省几十毫秒，未修改运行传输边界。

普通覆盖索引实验读取约0.14–0.26秒，但建索引3.12／4.01秒、增加5.14／7.53 MB；部分索引减少到0.48／0.75 MB，建索引仍4.09／5.37秒。两种都不进入生产，避免无丢帧或单次查询先支付额外准备成本。常量过滤谓词实验约0.83–1.25秒，也不是最终选择。

最终只在确认原outer-filter／automatic-measure布局时，以只读measure扫描让小过滤表负责索引关联，显式恢复原自动索引的相等时间及来源次序。已有覆盖索引、过滤表索引、显式rowid字段和WITHOUT ROWID保留原计划。没有新增配置、持久索引、写锁或另一套供给规则；原数据库及缓存身份不变。来源布局只在本次连接内记账，原数值收集和根因边界共用。

165项Streamer／Trace／窗口／代际／状态／架构测试通过。新增1200条随机重复时间、重复过滤身份、同CPU、多种字段类型、负值及六种索引／rowid布局的完整事件、供给和事实对照。官方两份DB的生产方法对照，第一份原1.988／1.924／1.981秒、当前0.663／0.608／0.643秒；第二份原1.366／1.312／1.303秒、当前0.441／0.439／0.441秒，原事件和供给全等。完整窗口准备第一份原3.213／3.260秒、当前1.883／2.049秒，第二份原2.673／2.715秒、当前1.811／1.809秒；完整事实、深层查询及共同根因调查输出一致。未包含工具解析、完整报告或生产4000份负载，不外推整批比例。

验证脚本outputs/official-scan-plan-m02-review-20261014.py和official-scan-window-m02-review-20261014.py。四份覆盖／部分索引实验DB副本不作为正式资产保留，可从原只读官方DB重建；原始Trace和官方DB保持。接口及类图签名未改变，契约同步；默认内核库与服务未修改。完整源会话、一次调用整帧调查和跨阶段数值复用仍未完成。

## 2026-10-14 官方供给事实一次读取直接复用

TraceStreamerIndex的频率和限频共用类型化数值读取，iter_fact_events直接供给语义装配，supply_context复用同一打开DB的完整数值列，不再二次扫描measure表或把事件body重新解析成数值。公开事件仍使用相同SQL次序、body及原始CPU标量，窗口点采样和carry-in仍分别按原规则选择。删除旧供给字符串解析及独立SQL分支，未新增另一套资源分析规则；后续计算继续现有C++内核。

列仅在索引拥有者内驻留，生成器完整消费后才发布，异常或中断不缓存部分事实，close清空。缓存命中仍验证SQLite线程／关闭状态，窗口查询返回独立容器。缓存和类型化载荷不进入raw、持久缓存、结果或跨进程传输；未修改缓存版本或原DB。

159项Streamer／窗口／事实代际／状态准备／架构测试通过。新增重复时间戳、carry-in、浮点截断、文本及NULL错误、生成器中断、连接线程和关闭状态，以及负CPU／频率／限频字段的完整质量对照。负限频初次对照发现原defaultdict会保留一个空CPU键，已恢复原订阅和字段校验次序；没有放宽输出断言。公开事件的CPU浮点标量也与规范化数值分开保留。

两份现有官方DB分别有33246／19754条频率、2149／2597条限频。原单项供给查询主要受SQL成本影响，直接数值读取约1.88秒与1.26–1.28秒，只体现较小局部收益；主要收益来自装配和供给共用读取。包含窗口事实装配及最终供给选择，第一份参考6.807／5.892秒、当前3.207／3.408秒；第二份参考5.529／4.037秒、当前2.785／2.730秒。每份measure扫描4次降为2次；完整事实、深层query_snapshot结果与共同根因调查输出一致。参考保留公开字符串事件，并清空调用内数值后按原供给路径重读，不以已有结论替代事实。

验证脚本outputs/official-supply-m02-review-20261014.py，官方DB均只读，原始Trace不重新解析。该对照不包含工具解析、全部窗口、报告或4000份任务，不推断整批提速比例；生产规模仍待验收。契约和TraceStreamerAdapter类图同步，仅生成并检查03-facts。默认内核库、服务和原输入未改。跨轮完整源会话及一次调用整帧分析仍未完成。

## 2026-10-14 紧凑窗口选择元数据直接供给装配

CompactWindowRecords在原NumPy选择掩码中计算状态／函数／事件时间边界，并提供来源次序的选择迭代器。compact_snapshot仅在窗口完全相同且不保留全资源上下文时消费此证明，省掉缓存记录重排序、重复区间判断、逐条线程首次观测更新和第二轮时间遍历。全源线程观测仍来自已有C++紧凑元数据；clock_sync和next_info缓存记录按原处理顺序保留，不贡献所选边界。Binder／IO／生命周期、父节点重编号、质量诊断和根因规则不变。

普通视图迭代器仍返回所有驻留记录，供全资源保留和不同窗口的既有调用使用；不是另一个分析实现。首次补丁让默认迭代器仅返回当前选择，会改变窗口缩小后时钟／策略记录及全资源语义，已改为独立证明迭代器并增加回归覆盖。未放宽事实、预算、缓存版本或输出断言。

143项窗口／事实代际／状态准备／Trace／Streamer／架构测试通过。新增窗口缩小、全资源保留、证明窗口不一致、缓存clock／next_info，以及随机负时间／倒退／零长状态的全事实对照。现有紧凑索引约11.7万状态、3万函数的装配原2.30–2.62秒、新1.68–1.75秒；随后包含选择阶段的暖缓存对照原2.837／2.825／2.792秒、新2.006／1.953／1.963秒，完整事实全等。参考仅停用选择证明和额外边界收集，不以既有结论代替事实。

现有双Trace完整92.9276秒，导入2.461秒，峰值923545600字节，24结果／12目标丢帧／5匹配，7项分析和7项当前报告全等。相对前轮95.9416秒有解析／负载波动，不能把完整差值归于本模块，也不能外推4000份任务。官方Streamer的.sys没有选择证明，不宣称本模块加速其适配路径。

产物outputs/compact-selection-m02-real-20261014，局部脚本outputs/compact-selection-m02-review-20261014.py。契约和FactMaterializer类图同步，仅生成并检查03-facts。初次使用了错误的Node可执行路径，读取实际依赖配置后生成成功；字体缓存警告不影响图产物。原输入、默认内核库和控制台服务未改。跨阶段完整源数值会话、官方路径事实准备和一次调用整帧接管仍待完成。

## 2026-10-14 双帧候选证据引用索引

函数增量候选不再按每个名称扫描双侧完整函数列表。调用内一次建立原始名称到记录引用的索引，并收集不完整标记；C++原始测量、调查顺序、阈值和裁决保持不变。索引不归一化名称、不复制记录，也不复用已有结论。半开裁剪、来源次序及前32项展示保留；达到展示上限后的匹配记录仍接受原字段校验，避免提前停止隐藏无效输入。普通帧和启动继续共用investigate_pair。

36项双帧、启动和报告测试通过，新增随机名称／次序／完整性对照、无效第33项检查及完整双帧决策扫描参考对照，原输入不变。10万记录、500名称的密集证据投影，扫描6.43／6.50／7.39秒，索引含构建0.20／0.24／0.24秒，输出全等；这只是候选投影的局部上界场景。

现有双Trace完整分析95.9416秒，导入2.5211秒，峰值919478272字节，24结果／12目标丢帧／5匹配。相对前轮7项分析及7项当前报告全部一致；前轮95.9326秒，本轮未显示端到端收益。原冻结基线不改。产物outputs/pair-evidence-index-m04-real-20261014，局部脚本outputs/pair-evidence-index-review-20261014.py。无新增公开接口或ABI，契约同步；默认库、服务及原输入未改。

后续优先全源compact_snapshot事实装配与重复窗口准备、跨阶段数值打包、工作单元等待及大结果汇总等已测量热点，不继续以小型投影收益代替4000份任务验收。

## 2026-10-14 双帧原始测量直接供给调查

investigate_pair先为目标和基线建立调用内MechanismFacts视图，再执行原measure_pair；目标数值包及已测量分组直接供给后续C++根因分支，不在测量后重新建立独立编码。原比较和已有结论不作为分支依据，也不修改原输入。双侧仍重新测量、分别记账，约束／覆盖／状态差异顺序／裁决／回退不变。启动与普通帧共用该入口，未增加新的规则、配置或持久缓存。

97项双帧／启动／报告／函数测量／整帧／机制／调查树／入口组合通过。新测试直接核对目标测量与根因调用使用同一calls对象及measured_loads，并验证原输入和旧结论不变。初次以duration区分测量和调查并不符合根因包使用零时长的既有语义，改为核对实际measured_loads能力标记，保留共享数值及完整结果断言。

双侧各2000函数的调查对照，首轮原306.0 ms、新92.2 ms含冷导入，不能作为稳定比例；随后原105.6／109.4 ms、新75.3／79.4 ms，完整决策及输入全等。参考路径仅丢弃调用内测量列，继续同一原始双帧计算，不以既有结论替代事实。完整现有双Trace95.9326秒、导入2.6096秒、峰值921673728字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项一致；旧冻结frame展示差异保留。与前轮82.2224秒存在解析／并发负载波动，未证明稳定端到端收益，4000份时限未验收。

产物outputs/paired-columns-m04-real-20261014，局部脚本outputs/paired-columns-m04-review-20261014.py。复用原C++库及窄数值接口，无新增ABI或类图签名，契约同步。原输入、默认内核库及服务未修改。跨阶段双帧结果取回后的编码和完整源会话仍需接管。

## 2026-10-14 单次调查函数数值包复用

MechanismFacts为普通函数列表建立调用内InvocationFunctions引用容器，首次准备调用／调度／词序／来源列后复用ScopeColumns。相对、绝对及补充状态请求不再重复编码相同事实，阈值、时长、增量、候选选择和结论各自重新执行。原函数列表不变；普通可变调用者不缓存，新调用重新包装，调度引用变化重编，pickle丢弃调用内数值。已存在的源FunctionRows保持原不可变事实代际语义。统一测量借用调用内分组，避免再次计算同一数值，不改变调查预算或缓存版本。

初次补丁使用了不存在的wrapped变量，核对真实relative组合点后修正，未交付该状态。新测试的调用计数先混入内部回退请求，改为单独核对第一批相对／绝对请求，仍验证完整结果；新增平面单项输入的绝对comparison恢复检查。99项函数／双帧／启动／报告／整帧／机制／补充／调查树组合通过，普通可变输入的原断言保留。测试覆盖数值引用复用、不同策略与增量、调度来源变化、测量缓存、pickle、普通输入再次变更及调用间隔离。

5000条双线程函数、三个独立策略／差异请求，原编码159.2／162.9／156.8 ms，调用内编码51.2／56.7／55.9 ms，调用、调度、增量及策略数值全等。该对照只衡量编码，不含C++计算和其他阶段。现有完整双Trace82.2224秒、导入2.5356秒、峰值920215552字节，24结果／12目标丢帧／5匹配，7项分析与当前报告7项全等。解析及整机负载未隔离，不将相对上轮92.8228秒的全部差异归于本模块；旧冻结frame展示差异仍保留，未改原基线。

产物outputs/invocation-columns-m04-real-20261014，脚本outputs/invocation-columns-m04-review-20261014.py。复用现有ScopeColumns接口和内核库，无新增ABI或类图签名；契约同步。默认内核库、服务与原始输入未改。跨阶段持久结果的函数编码、完整源会话和一次调用整帧调查仍未完成，4000份时限未验收。

## 2026-10-14 首次状态列 NumPy 与 C++ 准备

NumPy将类型化适配事实收集成紧凑三列，C++状态准备ABI 1批量验证、过滤退出态并交付独立线程拥有者。FactQueryIndex使用PreparedStateTarget窄安装接口，算子直接借用只读memoryview，不再逐线程重复Python整数转换、状态查找和退出态过滤。仅既有策略需要全源状态的Cpp／NumPy查询提前准备；浅层不准备，转深层可在已覆盖事实准备而不重开原文件。原始第一条根因、范围、预算、状态声明及缓存版本保持。普通调用者、自定义声明和无法编码的轴继续原构造语义。

最初逐记录builder的类型／范围检查抵消了收益，三轮约2.19–2.39秒与2.26–2.43秒无稳定改善；该分支已删除，替换为NumPy列收集，不保留实验开关或重复物理装配接口。最终2700线程／108万状态准备包含数值收集，原2.2796／1.9014／1.9032秒，新0.9735／0.9497／0.8986秒；逐线程Running查询全等。事实本身的读取及其他字段装配不计入此阶段，不能外推整个任务两倍收益。

156项准备／状态／等待／Streamer／文本／Trace／架构组合通过。覆盖随机近int64界限、Python／NumPy／Cpp值及标量类型、空轴、未知状态与负时间的延迟错误、duration先于order、退出态先验证后省略、非规范声明、只读缓冲独立生命周期、并发查询和错误原子安装。测试夹具先用running配置而非需要全源状态的all配置，随后补齐睡眠证据源行；未放宽业务规则。投影异常释放未认领句柄，全部转换完成后才发布元数据；每线程独立拥有，不把整源数值内存钉在一个小线程上。

完整最终双Trace92.8228秒、导入2.6546秒、峰值917987328字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项全等。上轮85.8479秒，解析和并发验证负载均波动，未证明稳定端到端改善。此前逐条准备版完整85.1670秒，仅作为实现阶段对照，不能取最快值宣称本模块收益。旧冻结frame既有展示差异保留，原基线未重生成。

验证在outputs/prepared-state-columns-m02-v3-real-20261014，阶段脚本outputs/prepared-state-columns-m02-review-20261014.py，库build/perfsage-prepared-state-columns-m02-v2-20261014.dll。契约、FactMaterializer／FactIndex类图、doctor握手及行为测试同步，只生成并检查03-facts／04-kernel。原输入、默认内核库和控制台服务未修改。首次字典事实装配、函数／事件编码及完整一次调用整帧分析仍待接管，4000份时限未验收。

## 2026-10-14 窗口扩展增量事实与状态源

官方Streamer和文本窗口事实使用AdapterFacts保存运行期来源证明，普通事实字段不增减。窗口并集仍完整装配，随后恢复未变线程的state／function／wake引用，并为新代际继承输入引用未变的查询索引；不原位改变旧代际，不沿用选择或根因。状态源ABI 2仅传变化轴及复用位置，C++核对TID及空描述，共享前代数值轴而不保留整份前代。删除旧perfsage_state_source_register及生产绑定，初次与扩展共用update入口。旧消费者、半开范围、字典顺序、退出态、来源、预算与缓存版本保持。

初次测试夹具遗漏quality字段，随后新用例插入位置误把旧断言移入新测试；均修正夹具／恢复原断言，没有改业务规则或弱化输出比较。运行期来源证明改为对象属性，避免增加原事实字段破坏严格对照。官方SQLite范围扩展、非证明输入、新增事实、父ID／源行变化、部分轴传输、非法后描述、TID不符、线程重排、删除大时间轴及旧消费者释放后的所有权均验证。最终145项事实／状态／等待／Streamer／文本／入口／架构组合通过。

补充缓存编码及外存快照验证，确认来源证明不进入持久字段；该测试曾误调用不存在的StoredFacts.close，修正夹具而非改存储实现。额外组合存在3项旧解析池夹具失败（缺少路径被准入过滤，日志traces=0／excluded=3）及1项冻结sleep/function_dependency差异；后者使用前代共享状态库也得到同一a819f485摘要。未为本模块绕过准入、重生成冻结答案或删除这些测试。

2700线程／108万状态，仅20线程变化的扩展对照包含事实引用恢复、Python算子和C++登记：原重新准备1.8878／2.0750／2.0936秒，增量0.1159／0.1380／0.1178秒，全部Running贡献一致。适配器读取及新事实装配不计入该局部阶段。完整现有双Trace85.8479秒、导入2.5957秒、峰值916611072字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项全等；旧冻结frame既有展示差异仍失败，未重生成。上一轮100.1486秒的解析阶段也比本轮慢约10秒，不能把全部耗时下降归于增量改造。

产物outputs/incremental-state-source-m02-real-20261014，阶段脚本outputs/incremental-state-source-m02-review-20261014.py，库build/perfsage-incremental-state-source-m02-20261014.dll。FactMaterializer／FactIndex类图、契约和doctor同步，只生成并检查03-facts和04-kernel。原输入、默认内核库和服务未改变；初次事实展开及完整整帧接管仍未完成，4000份时限未验收。

## 2026-10-14 五状态源共享数值索引

新增状态源ABI 1，规范五状态只登记一次。Running借用选中轴，等待源ABI 2共享全部状态轴，后续函数上下文共享对应线程轴；独立消费者拥有C++共享代际，不依赖输入缓冲或Python源包装继续驻留。按状态数量预留容量，避免反复扩容。删除旧perfsage_wait_graph_states_register及绑定，不增加旧库兼容登记分支。原独立Running接口保留非规范状态声明的有效用途；先建立的函数上下文不为升级复用重建函数索引。

初次扩展回归发现非规范声明时算子工厂重复调用，已修正并保留原调用次数断言。最终105项状态／函数／等待／Trace回归及57项状态／等待／架构／入口／频率／并发组合通过。非法后轴、近int64上界、退出态、重复窗口、恢复预算、原始顺序、并发只读和源包装释放后消费者有效均覆盖。等待与函数入口仍保持原53位范围，Running保持int64。等待图轴或唤醒列表替换时重建图，仅唤醒变更不重建状态源。

2700线程／108万状态及100个函数上下文的隔离进程对照，原分立登记173.1／148.6／145.0 ms，共享登记71.0／66.5／72.7 ms，Running与五状态查询一致；原Python算子构造不计入这组阶段测量。完整双Trace100.1486秒、导入2.9314秒、峰值918536192字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项一致。与上轮99.7781秒相比没有稳定端到端提速；解析、事实展开和跨层打包仍待消除，4000份规模时限未验收。旧冻结frame展示差异仍失败，未重生成基线。

验证产物在outputs/shared-state-source-m02-real-20261014，隔离登记脚本outputs/shared-state-source-m02-review-20261014.py。库build/perfsage-shared-state-source-m02-v2-20261014.dll，doctor、契约与FactIndex类图同步，仅生成并检查04-kernel；默认内核库、服务和原始输入未改。

## 2026-10-14 补充快照上下文选择性读取

首次补充快照准备只解码机制上下文和显示名称需要的九个结果字段；旧快照展示升级只读取三个名称字段。详细决策及基线证据批次仍完整读取，不改变分析范围、预算、候选、规则和缓存版本。复用已有 ResultReader 字段投影，不增加包装接口或新的存储格式。

结果／外存／补充快照组合51 passed，新增双侧上下文全等及未使用大型事实不解码测试。现有24条QQ结果隔离复制后交错运行三轮，旧准备3.0867／2.8294／2.7767秒，新准备2.8549／2.7620／2.7392秒；12条补充结论、诊断、名称、展示身份和内容绑定全等，仅本地复制文件身份不同。收益较小，不继续把此处微优化作为大批量上线主路径，后续优先源事实准备和整帧内核接管。原始输入、已有结果、默认服务与冻结基线未修改。验证脚本 outputs/cohort-projection-m05-review-20261014.py。

## 2026-10-14 Running源统一选中状态准备

Running源ABI 1同步接收全部线程已验证的packed状态及显式Running代码，C++统一筛选和构造前缀，拥有必要选中数值列。删除perfsage_running_source_create及旧三数组生产绑定，不再逐线程调用selected_buffers和保留其临时数组；状态输入验证及普通单状态查询保持独立，不改变自定义算子／Python参考选择。合法状态声明次序、退出态、int64边界、线程顺序、重复窗口、溢出参考与代际替换保持。

首次补丁因头文件不存在预期声明而原子失败，核对无部分修改后在真实组合点替代。编译库build/perfsage-packed-running-m02-20261014.dll。源状态／等待／线程／频率／查询／整帧48 passed，包含200线程随机范围、近int64上界、预算聚合溢出、并发查询、旧源独立、1000线程禁止逐项准备及非法后轴原子失败。状态算子本身仍在Python验证和打包，尚未完整迁移。

扩展源状态／单状态／Streamer／架构／函数测量91 passed。当前Running拥有者契约替代原三数组借用说明，不只追加互相矛盾的规范；旧代际和进程运输约定保持。

2700线程／108000状态独立进程对照，原注册173.5／113.8／159.0 ms，新注册19.6／41.3／19.0 ms；原每轮有2700选中缓存，新为0，输入算子构造成本另计。完整Trace分析／报告99.7781秒、导入2.9706秒、峰值911093760字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项一致；旧冻结frame展示差异仍失败，未改基线。整机负载和解析变化未隔离，不外推4000份收益。

记录在outputs/packed-running-m02-review-20261014及outputs/packed-running-m02-real-20261014。FactIndex.register_running_source、拥有者契约与doctor握手同步，生成器当前93元素／8视图验证，只更新04-kernel；默认内核库、服务和原始输入未修改。完整统一源会话调查、预算资源生命周期和规模验收仍未完成。

## 2026-10-14 竞争线程频率批量折算

同一窗口既有前20个竞争线程一次提交C++，共享窗口排序和频率索引；不再逐线程重复编码频率或因单项较小进入Python笛卡尔循环。线程、窗口及同CPU原频率的累加顺序和缺口口径保持。全局非法输入不写输出，单轴覆盖溢出仅该轴委托精确参考；不合并重复窗口。旧perfsage_competitor_supply公开符号、单项适配及无生产调用的_competitor_supply包装删除，普通Running频率职责保持独立。

初验发现Python列表与tuple拼接错误，修正后专项通过；完整int64边界测试发现新校验误收窄为53位，已恢复原signed-int64范围，重编译最终v3。首批相关56 passed，扩展查询／频率／架构／整帧／调查118 passed。覆盖一次提交20线程、频率只编码一次、混合CPU身份、乱序和重复窗口、重叠频率、独立不支持兄弟、覆盖溢出与全局原子失败；原50ms等业务断言保留，旧单项入口测试迁移为真实收集入口而非保留无用包装。

追加Streamer适配／频率／资源／机制／函数测量64 passed；覆盖共同取证入口的适配契约，不代表正式sys规模吞吐已经验证。

现有Trace实际262批次／1297线程折算，原参考计算累计2.1634秒，批量适配＋C++0.3345秒，0个不支持轴，结果逐项一致。此为工作线程内局部对照，受剖析和并发负载影响，不外推整任务。完整分析／报告107.3137秒、导入2.5328秒、峰值917680128字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项一致；旧冻结frame既有展示差异仍失败，未改基线。该轮额外运行参考计算且解析耗时变化，不能与前轮97.7386秒直接归因比较。

记录位于outputs/competitor-batch-m04-review-20261014及outputs/competitor-batch-m04-real-20261014。最终库build/perfsage-competitor-batch-m04-v3-20261014.dll，默认服务库未替换；StatisticsProjector.measure_competitors、doctor和契约同步，生成器当前93元素／8视图验证，只更新04-kernel，保留其他窗口新增模型。原始Trace不改，完整源会话接管和4000份验收未完成。

## 2026-10-14 紧凑源身份归约进入 C++

工作线程剖析中浅层查询的源元数据存在多次NumPy unique、排序和minimum.at。新增紧凑元数据ABI 1，C++直接借用连续mmap记录块，以单次哈希归约和小型身份排序替代完整列排序；应用只恢复原线程／事件offset顺序及来源。最小时间与并列源行、事件首次位置和块顺序保持，普通原生布局不再执行旧NumPy分组，缺能力及非原生布局仍有明确参考路径。仅文本和原生兜底compact接入受益，不外推官方Streamer的sys路径。

紧凑元数据／窗口／等待源／架构／源Running组合49 passed。覆盖65536行未对齐随机记录、负TID／时间、uint32大源行、重复时间、源不变、空块、非连续／大端布局、非法后记录原子失败和异常释放；真实窗口组装与NumPy、标量参考一致并禁止全列排序。FactIndex.observed_threads、doctor和契约同步，默认服务库未替换。

真实QQ Trace同一mmap含1221936条state、417240条function、1978715条event及4476线程。源元数据三轮NumPy1.554／1.754／2.255秒变为C++0.347／0.349／0.533秒，结果及observed顺序全等；独立建索引10.836秒另计。临时索引只建在测量专属临时目录，测量后自动回收，原始文件未修改。记录位于outputs/compact-metadata-m02-review-20261014；完整源会话整帧接管及4000份验收仍未完成。

扩展紧凑／等待／架构／状态／线程／整帧／调查／查询组合99 passed。完整Trace分析／报告97.7386秒、导入3.2363秒、峰值918368256字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项一致；旧冻结frame仍因既有展示差异失败，没有重生成。浅层12窗口线程剖析source_metadata累计6.084秒变为0.766秒，但完整该查询15.765秒变为15.179秒，其他阶段负载波动，不能将整任务103.3432→97.7386秒全部归此模块。记录在outputs/source-query-hotpath-v4-real-20261014。生成器90元素／8视图验证，只更新04-kernel并检查PNG；默认库和服务未修改。

## 2026-10-14 等待源一次注册

工作线程内剖析确认9个目标深度窗口有2709次线程注册，等待图为各线程另造空函数上下文。替代为等待源ABI 1一次提交线程ID、已验证紧凑状态列及原始唤醒索引，C++共用线程状态校验与五状态索引构造。旧perfsage_wait_graph_register公开符号／生产绑定删除，普通函数线程上下文仍用于独立职责。返回图拥有数值列，不依赖输入或临时线程句柄继续驻留。

首批等待／线程／整帧／调查／查询组合56 passed，包含20组随机图的顺序、latest-root、半开区间、节点／深度预算和恢复，1000线程一次调用、禁止空函数注册、并发读、输入缓冲改变后旧图独立，以及非法后轴不发布句柄。编译库build/perfsage-wait-source-m04-20261014.dll，默认服务库未替换。doctor握手、FactIndex.register_wait_source、契约与04-kernel同源更新，生成器90元素／8视图验证并检查PNG；不写其他图册。

扩展等待／架构／源Running／事实范围／函数与资源测量／整帧批次组合73 passed，旧等待注册符号不存在。跨模块替换未更改已冻结分析输出或缓存版本。

2700线程／54000状态隔离进程对照，原注册冷态482.6／470.0／507.3 ms，新注册440.9／354.9／211.9 ms；已有状态算子时233.6／236.6／279.5 ms变为34.5／48.1／47.3 ms，查询输出全等。真实任务工作线程剖析目标9个深度窗口9.010秒变为6.354秒、基线4个5.280秒变为4.746秒；负载未隔离，不能全归注册替换。状态算子构造仍有2703次，紧凑事实展开及竞争线程频率参考仍是后续较大热点，不继续追逐微小数值迁移。

完整Trace分析／报告103.3432秒、导入2.4828秒、峰值918990848字节，24结果／12目标丢帧／5匹配，7分析及当前报告7项一致；旧冻结frame展示差异仍失败，未改基线。前轮134.8732秒与本轮的解析阶段也不同，不能把整任务变化归于本模块。记录在outputs/wait-source-m04-review-20261014和outputs/source-query-hotpath-v3-real-20261014。完整源会话整帧接管及4000份验收未完成，原始输入和服务不变。

## 2026-10-14 事实缓存有界原生 JSON 编码

替代StageCache逐标量Python编码循环，按最多512个值和保守字符串／整数规模切分子树，委托运行时原生C JSON编码器，再流式校验和压缩写入。仅业务编码适配在Python，不新增根因规则；原规范字节、校验和、缓存身份、数值格式与非法输入拒绝保持。无需新增C++ JSON解析器或完整对象转码。

缓存／查询／调查组合57 passed，最终整数边界补充后专项19 passed，覆盖规范字节、原子失败、40MB序列化临时内存上限、暖缓存身份、循环与共享容器、非法值和大字符串拆块。现有24条事实15865568字节最终三轮复制前的原编码校验4.352／3.476／4.214秒，原生块编码4.601／3.482／3.151秒；校验并非稳定提速。原gzip发布4.627／4.796／4.405秒变为3.793／4.035／3.790秒，全部校验和相同。测试并发负载未隔离，不外推生产收益，记录在outputs/native-json-cache-m01-review-20261014。

完整Trace分析／报告145.8893秒、导入3.8689秒，峰值918810624字节，24结果／12目标丢帧／5匹配，7项分析与当前报告7项一致；旧冻结frame既有展示差异仍失败，未改基线。完整任务与前轮159.7489秒的变化不全归于编码。第一次工作线程剖析脚本名profile.py遮蔽标准库，终止后改名重试，未修改生产运行入口或原始Trace。完整源会话接管及4000份验收仍未完成。

## 2026-10-14 调查结果列只读借用

调查树、GC／网络、补充工作和场景投影共用只读结果列适配，删除投影前的数值 copy。C++ 仍拥有计算结果，Python 只在句柄存活期恢复标签并生成独立结论；节点共享计算不改变各自深度、遍历、预算及投影。没有新增内核调用、ABI或缓存版本，既有 FactView 类关系不变。

相关整帧、双侧测量、频率及调查组合89 passed。验证原生存储共享、禁止写入、空指针空列、错误形状、结果无借用 ndarray、释放后重复分配保持原结论和参考路径一致。现有24条事实三轮复制路径383.9／316.9／321.6 ms、借用路径431.8／235.2／237.9 ms，第一轮变慢；714列合计仅432字节，不能归为显著内存或整任务收益。局部测量位于outputs/borrowed-investigation-m04-review-20261014；完整源会话及一次调用接管仍未完成。

完整Trace分析／报告159.7489秒、导入4.5518秒、峰值916733952字节，24结果／12目标丢帧／5匹配，7项分析及当前格式报告7项一致。旧冻结frame仍因既有展示差异失败，未改基线。总耗时比前轮123.7529秒长，解析和磁盘等成本未隔离，不宣称端到端提速；记录位于outputs/borrowed-investigation-m04-real-20261014。未修改默认内核库、服务或原始Trace。

## 2026-10-14 CPU频率源时间线批量查询

未对普通可变资源字典缓存中位数，避免结果陈旧。转而将同一源的频率／限制时间线注册到C++，全CPU及窗口批次一次选择点位和构造持续区间，替代原生支持域内逐CPU查询和Python区间拼接。紧凑时间戳副本由内核拥有，原CPU顺序、半开范围、重复时间戳、窗口前值、原始源行、限制和标量类型保持。未排序／非整数／超界及Python参考路径仍走既有语义，不重排原证据。源码代际和轴容器替换刷新注册，旧借用者仍独立可读；登记不跨进程，投影异常和源结束分别释放句柄。

初步时间线／查询64 passed，扩展函数及资源83 passed，最终查询／函数／资源／配对／架构116 passed，覆盖随机100组多CPU、多窗口、重复和前值、无supply不注册、并发读、错误释放、旧代际、pickle清空及必要回退。补充布尔时间戳后专项6 passed。初版逐NumPy标量转型未证明收益，已改为最多256行块的C转换，避免完整第二份列表。现有QQTrace抽取真实18750个频率事件、1656个限制事件，12目标窗口与既有收集结果全等；源注册0.1807秒，独立于热查询，三轮原CPU相关查询及拼接9.46／8.43／11.19 ms变为5.21／5.39／4.42 ms，不外推完整任务。

完整Trace分析／报告123.7529秒、导入5.5171秒，峰值918974464字节，24结果／12目标丢帧／5匹配，7项分析及当前报告7项一致；旧冻结frame继续既有失败，没有重生成基线。FactIndex.resource_windows、doctor和契约已同步，生成器90元素／8视图验证，仅更新04-kernel并检查PNG。记录位于outputs/frequency-source-m02-review-20261014和outputs/frequency-source-m02-real-20261014。其他资源、统一源会话一次接管及4000份验收仍未完成，服务／默认库／原始文件不变。

## 2026-10-14 本机最新 C++ 库与部署模拟中止

编译当前 native 源到 runtime/build 暂存 DLL，57/57 doctor 能力通过（整帧ABI7、事实作用域ABI3）。用户随后明确“不部署了，编译用最新”，停止迁移、不启用 runtime/data；确认无迁移进程且原工作区仍在 outputs/workbench-local/service，旧默认 DLL 备份后用验证过的库替换 build/perfsage_vnext.dll，原服务重新启动、health 正常。临时 Python3.12 venv 和取消前生成的备份材料留在忽略目录，不作为生产部署或迁移成功证明；新本机启动/迁移脚本已撤回。

模拟过程中实测 Python3.12 Windows 路径stat与句柄fstat的ctime含义差异，修正为共同使用 birthtime（旧Python无该字段仍用原ctime）；POSIX继续使用change time。workbench输入指纹改为委托既有source_identity，不复制定义，五列结构与Linux语义不变。新变更、重命名、路径/句柄一致性测试通过，未放宽大小/mtime/inode/设备检查。Python3.12 输入/核心/整帧关联78 passed、1 skipped；原服务Python3.8最新DLL核心回归19 passed，未重生成冻结基线。

用户报告的启动任务8072210f实际失败栈是 startup_comparison→query_snapshot→fact_query_index.point_rows 的 MemoryError，不能将它说成旧DLL加载失败。独立447222101字节Trace验证也未成功，结束时出现 compact mmap BufferError，不据此声称端到端或启动故障已修复。没有自动重跑用户失败任务，没有继续Linux/WSL安装或工作区迁移。

## 2026-10-14 函数和资源测量共用一次边界

测量ABI 3的perfsage_measure_analysis_scopes统一借用函数请求及资源数值描述，Python分别负责准备和标签恢复。双帧不再先测函数、再另调资源；单独函数和资源也委托同一入口。删除旧perfsage_measure_function_scopes公开符号及其生产绑定，保留原数值实现为C++内部组合，未新增旧ABI调用分支。只读测量代际、独立投影、缓存运输、分数／超界参考和有界cohort不变。原生资源索引先暂存，函数批次也成功才提交双方，任一校验失败不发布部分输出；能力按加载库身份握手，不重复标量ABI调用。

相关组合初验80 passed，最终函数／资源／双帧／启动／调查树／整帧／架构99 passed，覆盖两侧两类计算一次调用、必要参考不误入、旧符号不存在、任一非法组件保留所有输出、不可变缓存独立及进程运输。24条现有事实拆分统计83.7／77.0／77.5 ms，合并86.0／79.6／76.2 ms，输出一致，尚未证明稳定提速。完整Trace任务分析／报告121.5711秒、导入11.699秒、峰值916062208字节，24条结果／12个目标丢帧／5匹配，7项分析与当前报告7项一致；旧冻结frame维持既有失败，未改基线。

StatisticsProjector.measure_batch、开发契约和doctor已同步，生成器90元素／8视图验证通过，只重绘04-kernel并检视PNG。记录位于outputs/analysis-measurement-m04-review-20261014及outputs/analysis-measurement-m04-real-20261014。整任务变化不归因于此模块；事实准备和标签投影仍占成本，完整源会话接管及4000份验收未完成。默认库／服务／原始数据未更改。

## 2026-10-14 使用指南排版与自然语言示例

在线指南增加页内目录、紧凑阅读栏、桌面侧栏及窄屏换行布局，优先呈现10条自然语言分析示例，分别说明附件、启动、Trace 时间窗、双侧/跨平台、共享目录与产品版本的前提、草稿预填及提交步骤。不把模糊来源、多个版本或仅发送消息描述成已执行分析。Markdown 继续是内容源，既有生成脚本同步 HTML 摘要与目录，不复制另一份手工维护内容。

指南/助手回归86 passed：10条公开示例均通过现有 builtin 意图解析，核对阈值、时间范围、平台顺序、目录和版本参数；验证目录锚点、源摘要、打包和鉴权边界。git diff --check 通过。内置浏览器禁止 file URL，且访问 localhost 返回 ERR_BLOCKED_BY_CLIENT；没有改用旁路服务或关闭鉴权，未完成浏览器截图/像素验证。确认无活动任务后安全重启本地服务，health release 与包含新版指南的源码资产摘要一致；自然语言解析和分析规则未改。

## 2026-10-14 双侧资源频率统计进入 C++

FrequencySummary ABI 1批量计算CPU频率及频率上限的时长加权中位数；仅无有效区间时，频率才按原规则使用点位中位数。C++用分区选择与权重累计替代全排序，返回原始位置；Python恢复原标量及偶数点位的原算术，因此整数／浮点／布尔类型、相同频率的时长排序和精确半权重点保持。输入不修改，完整批次先验证再写输出。NumPy批量校验有限值和数值边界；非有限、超界或无法编码的独立输入使用原精确参考统计，不影响有效兄弟。旧Python排序不再走普通原生路径，只保留必要数值域参考。

双帧、启动、整帧、调查树及架构组合113 passed；随机1200组资源输入验证值和类型一致，并覆盖半权重、空输入、单次双侧调用、超界兄弟、禁止重复Python排序及非法后轴不发布部分输出。doctor识别ABI及能力。StatisticsProjector权威模型增加measure_resources，生成器90元素／8视图验证通过，仅重绘04-kernel，PNG检查布局清晰；该领域方法目前只落地频率部分，其他资源投影仍未全部迁移。

首版逐项校验／拼列使大输入更慢，已替换为NumPy批量校验与直接拼接。最终两侧各20000区间的合成样本三轮110.3／137.1／109.1 ms降到93.2／116.5／88.5 ms，输出一致；现有24条事实1.75–2.57 ms变为2.78–3.48 ms，有约1 ms打包／调用成本，仍需并入统一边界，不宣称所有输入提速。完整Trace回归122.1348秒、导入21.5404秒，峰值916172800字节，24条结果／12目标丢帧／5匹配，7项分析及当前报告7项一致；旧冻结报告frame保持既有严格失败，未改基线。不能把整任务变化归于此模块。

测量位于outputs/resource-summary-m04-review-20261014和outputs/resource-summary-m04-real-20261014。未替换默认库／服务、未修改原始数据。完整资源投影、一次调用内核接管及4000份验收仍未完成。

## 2026-10-14 调查树不可变作用域复用

同一事实对象、线程、窗口及网络范围语义在一次调查树准备中只编码一套机制／补充工作／场景packet，保留原事实引用以防对象身份被回收复用。深度、include_existing、子边及投影缓存继续逐节点独立，不能合并调查节点或减少业务queries计数。C++以相同const作用域指针复用数值结果，每个句柄只有一个拥有者，借用列到batch释放前有效；不按内容或线程名猜测同一事实。旧重复准备与计算已替代，没有跨调用全局缓存或ABI变更。

调查树／机制／补充工作／场景／整帧／双帧组合61 passed，覆盖句柄列地址相同但节点投影独立、原输入不改、深度／贡献门槛、错误兄弟、异常释放、不同事实及不同窗口不共享。共享worker合成场景保留3个节点，数值作用域由3减到2，三轮准备54.2／44.0／45.4 ms变为54.4／26.7／24.3 ms，输出一致。现有12个目标帧包含27个不同作用域，没有复用命中；三轮准备63.7／65.4／62.6 ms变为59.6／62.5／73.8 ms，输出一致但未证明真实提速。

记录位于outputs/investigation-scope-m04-review-20261014。首次对照加载独立ctypes类被Python拒绝，验证脚本改为共用未改变的ABI描述类后通过，没有放宽生产校验。未重新解析Trace、未验证4000份吞吐，默认库／服务／原始数据未修改。源事实统一注册及跨请求共享仍未接通，本模块不等于完整一次调用接管。

## 2026-10-14 补充快照准备复用已读取事实

删除补充决策后为名称投影重新读取同一目标／基线的普通路径。在8帧决策批次内完成只读名称引用收集，紧凑引用写入临时外存行，随后按原物理记录顺序汇总，不驻留另一份完整帧集合。较早的重复身份仍读取其独立事实并收集名称，决策继续使用原最后身份；名称顺序、展示作用域、基线归属、V1升级和内容绑定保持。计算仍委托原共享C++调查，不改变规则或预算。

快照／外存报告／工作台产物／归档组合65 passed、1 skipped，跳过项为未设置输入的可选真实归档测试；新增普通与对比数据的精确读取次数、名称投影失败原子性及临时文件释放验证。现有QQ结果三轮准备中，帧读取从34次降到17次，快照内容除本地文件身份外全等；新旧及原报告的7项展示数据一致。耗时3.6752／3.7441／3.5147秒变为2.9353／2.9712／3.9342秒，第三轮变慢，不宣称稳定整任务收益。记录位于outputs/asset-preparation-m05-review-20261014。

本轮只验证已解析事实的应用准备与只读报告，没有重新解析Trace或进行4000份吞吐验收。原始文件、原分析、冻结基线、默认内核库和服务不变；完整内核接管与其他报告入口迁移仍未完成。

## 2026-10-14 C++ 补充归因按函数分发

替换内核原来按每条规则重扫全部函数的实现。每个函数按命中位分发，同一调度状态选择的裁剪并集只计算一次；单规则和空输入走已验证快路径。IPC只扫描参与IPC的函数。完成后按原规则及函数次序输出结论、诊断和证据位置，保留原半开区间、重叠不累加、门槛、零规则特殊校验及高位掩码语义。旧扫描实现不保留生产分支，ABI和Python业务接口不变。

新版内核机制／整帧／调查树／补充工作／场景／双帧组合58 passed，包含100组独立数值参考比较，覆盖全部32种状态掩码、重复源位置、多个规则、边界和反向区间。2000函数、24规则的共享状态选择合成样本由58–74 ms降到约25 ms；单规则稀疏样本由4.0–4.4 ms降到3.9–4.1 ms，原始数值输出全等。现有24条QQ观测该路径低于0.12 ms，三轮有升有降，不宣称真实整任务收益。

首版完整Trace回归分析与报告145.9538秒，24条结果、12个目标丢帧、5匹配，7项分析与当前格式7项报告一致。旧冻结报告frame仍因既有展示增量严格失败，未修改基线。随后快路径版本用同一真实取证数据逐列比较和58项测试验证，没有再次完整运行任务。记录位于outputs/work-dispatch-m04-review-20261014及outputs/work-dispatch-m04-real-20261014。默认DLL、服务、原始Trace和冻结结果未修改；4000份吞吐及完整内核接管仍待完成。

## 2026-10-14 GC 与网络内核输入压缩

GC／网络调查继续由既有 C++ 机制内核计算。准备适配器在一次 scope 内复用相同名称的分类，网络列仅保留匹配机制或需要异步 HTTP 诊断的行；完整原始证据不裁剪。紧凑位置只用于 packet 内引用，公开诊断仍使用原始 id／cookie。没有新增跨阶段数据副本、ABI、全局缓存或业务规则。

机制／整帧／调查树／补充工作组合 38 passed，包含随机参考路径比较、原始事实不变、稀疏诊断身份及主线程和依赖线程的名称复用。现有 QQ 结果的 24 条观测逐项输出全等；三轮每轮重复100次，准备加 C++ 执行由 0.1291／0.1659／0.1525 秒降到 0.0820／0.0716／0.0699 秒。该数据没有网络候选点位，原网络 packet 的3113行变为0行；不代表存在大量网络候选时或完整任务的收益。

测量脚本与记录位于 outputs/mechanism-packing-review-20261014。源 Trace、原结果、冻结基线、服务及默认 DLL 未改。应用层打包成本下降不等于完整一次调用内核接管已经完成；其余调查及统计迁移继续按架构边界推进。

## 2026-10-13 共享原始 Trace 免全文哈希与准备进度

修复未设置 shared-directory-allowlist 的已注册共享根没有走 immutable source 的兼容分支；新准备的 .sys/.ftrace/.systrace 使用现有 immutable_shared/1 指纹身份，准备/提交不全文读取，实际使用仍校验属性与解析格式。保留已配置 immutable 分支和已发布旧清单的校验方式，辅助输入/普通上传继续内容摘要，未将身份键宣称为内容 SHA-256，也未改分析根因/预算/缓存版本常量。

InputProgress 独立承担 progress callback 格式与0.5秒节流；_discover 和 prepare_dataset（含完整清单复验）通过既有 execution_progress 上报扫描、文件身份、哈希阶段、数量及当前文件。哈希读取前强制更新，完成必发，发现总数未知时不生成伪百分比。worker/save_projection 原接口沿用，Web 列表和详情共用 progressNode，显示“正在哈希 xx/xx 个文件”及文件名；属性身份校验准确显示“校验文件身份”。

发现、共享校验及授权路径包装的 OSError/input_unavailable 都可重试失败，不发布半份完整/部分成功清单；已冻结候选保留，恢复不把后来新增文件加入原选择。Python 无法捕获尚未返回的 D 状态系统调用，此改动减少 CIFS 长时间全文读取，不声称解决所有挂载/内核阻塞。合成专项5 passed，输入/辅助准备/调度扩展99 passed、1 skipped；Node 实际前端处理器检查通过。测试覆盖无内容读取、属性变化拒绝、发现 EIO、校验 EIO、路径包装错误、冻结恢复和读取前进度到 public_job。架构契约/迁移/UML 同步，生成器90元素/8视图通过，只更新01-application；未连接真实 CIFS 或修改挂载参数。

共享准备收尾检查：专项、共享目录授权与架构一致性40 passed；git diff --check 通过。

## 2026-10-13 丢帧版本数据按用例获取、分析与回收

按用户确认的丢帧范围，将工作台版本输入接入现有有界用例流水线。submit_source_plan 仅冻结源元数据、版本/对象修订、辅助文件与可选指标摘要；BatchSourceLifecycle 是引擎依赖的窄接口，VersionSourceLifecycle 在工作台拥有传输与原始资产释放。版本准备与流水获取共用 version_transfer.acquire_item，不复制下载校验/发布规则。普通文件入口保留原调用行为，混合本地输入保持 immutable identity、side、格式/转换与扫描预算；启动和独立窗口入口保持原执行流程。

case_scheduler 同时保留 Trace worker 与原始数据驻留字节直到消费完成；小用例可接纳下一执行补空位，同用例下载也走独立有界 I/O 池（最多8线程）。未知大小采用上传上限保守预留，项目其他托管资产占用计入预算。登记清单总大小不等于驻留大小，保留单文件与文件数限制；已知单用例超过容量在下载前以 capacity_exceeded 拒绝。用例检查点提交且 query runtime 关闭后，才删除对应版本原始资产和专属工作数据，普通上传/共享原件保留。内容观察身份、取消、attempt、路径归属和迟到发布检查继续有效；恢复直接复用已完成用例检查点，只补未完成输入。

合成真实 HTTP、本地目录工具和 Python 引擎端到端覆盖小用例交错、同用例并行下载、目标/基线、长帧根因与报告、首用例提交后第二用例失败恢复、原始文件提前释放。工作台 API/版本路径/延迟获取/用例选择/普通执行/容量调度/body 空闲超时关联回归131 passed、2 skipped；普通调度兼容及字节预留45 passed；计划身份/辅助摘要与窗口协议/架构一致性34 passed。收尾加入可选指标快照、混合本地输入身份、驻留容量错误分类，专项/版本获取/调度/协议/架构90 passed。补测有效操作范围及 inode 映射复用，由共享 attach_prepared_map 挂接已生成映射；按工具实际调用计数验证分析/恢复不再次运行两个准备工具。冻结根因规则、范围、预算和既有缓存版本未修改；未重新生成输出基线。

收尾有效操作/inode 复用与版本路径/源计划44 passed；四种端到端流水场景及共用辅助准备回归11 passed。git diff --check 通过。初轮旧版 version_flow 扩展出现两项既有失败（重复登记容量预期与测试夹具的幂等回放 job_id），替换回 git HEAD app 后仍复现，未修改无关业务或冻结断言。未处理真实内部 Trace、未重启部署；4000份吞吐与现场磁盘/网络容量仍需真实部署验收。uml-model.json 同步获取生命周期接口及运行视图，生成器验证89元素/8视图通过，只重绘02-runtime，保留其他并行开发修改。

## 2026-10-13 新建分析选择单个测试用例

新增测试用例下拉框，默认全部；多数据集仅提供共同的可靠用例名称，选一个名称包含其全部执行。case_selection 组合点共用既有目录身份规则，为数据展示、API验证、版本下载及提交提供小范围选择；不读取Trace或依赖报告根因。可选test_case_name冻结入任务、幂等、恢复和详情；未知或无匹配输入拒绝，缺身份不猜测。默认未选择时原全量行为保持。Trace在下载及哈希校验/引擎提交前筛选，辅助操作/inode按原范围复用，原版本/资产清单不改；version_materialized_cases记录部分获取覆盖，避免后续其他用例或全量误用ready的子集。调度按所选Trace数量估计并发，窗口目录内已登记Trace按选择筛选，整批指标文件不冒充单用例测量。

新增8项范围及真实版本接入检查通过：两用例目录、单用例多执行、未知/无效请求、准备数据展示、选定用例单份GET、准确引擎输入、真实Python引擎生成sources=1的报告、不同选择幂等冲突、任务详情及后续补齐全量。真实报告测试首次空profile缺mode/Windows长测试路径失败，使用完整profile、明确帧耗时及短工作区后通过，没有改分析基线。工作台API/版本单位/延迟获取回归77 passed；网页真实处理器行为检查涵盖用例交集、提交参数和数据变更后清除失效选择，通过。执行回归5项失败已用HEAD worker复现（3项样例无指标、历史指标缺失、旧部分输入预期），未修改冻结基线或无关解析规则。

跨模块请求契约及AnalysisRequest UML权威模型已同步，仅重新生成01-application图（puml/dot/svg/png），其他模块图不覆盖。没有自动打开报告或升级现场服务。

## 2026-10-13 分析选择保留已加载版本数据

用户确认已准备版本数据因提交较早，被新提交的数据排到后面。检查发现 loadDatasets 普通刷新会用最新20条替换已通过分页加载的数据，进一步导致较早数据从分析选项消失；分页追加的合并参数还优先保留旧状态。现在普通刷新、轮询及追加共用按ID合并，保留已加载数据，返回的新记录更新其状态，继续按提交时间倒序并分页展示，不改版本准备准入条件。项目切换仍清空原数据。

Node workbench_web_behavior.cjs及语法检查通过，新增最新20条刷新不丢失更早已准备版本、旧版本仍可选择、分页返回的新状态覆盖旧状态检查。没有修改接口、分析输出或缓存版本，也未升级运行中的服务。

## 2026-10-13 显式 body 空闲超时

按用户要求，在版本路径/文件链接共用下载实现中显式记录最后有效 body 数据到达的单调时钟时间，60秒无进展则以 timeout（504、可重试）失败；每次读取前后检查，迟到的数据及EOF不绕过空闲或总时限。仅有效数据重置空闲时钟，响应头生成等待与 body 计时分开，download_seconds 总预算不会因持续零星下载而续期。保留 socket 超时以结束阻塞读取，不新增配置或独立后台计时线程。

新检查6 passed：30秒响应头等待后连续59秒间隔下载、首次及中途body停顿、迟到EOF、持续有数据但总预算耗尽，以及真实回环 HTTP 响应头成功但body停顿。真实检查发现Python3.8 socket.timeout不属于TimeoutError，现同时识别两种类型及URLError包装；其他网络错误分类不变。没有升级现场服务或修改分析根因、缓存及冻结基线。

## 2026-10-13 版本路径下载响应等待

现场 inode/操作列表端点生成耗时约30秒。version_path_downloads 原 urllib timeout=min(5,seconds) 同时限制建联、响应头及读取，并非独立5秒建联设置；改为 min(60,seconds)，为生成阶段留出余量，不增加配置，仍保留原 download_seconds 总时限检查、取消、无代理/重定向、内容校验和流式写入。urllib 包装为 URLError 的 socket 超时统一报告 timeout（504、可重试），其他网络失败保持 provider_unavailable。

新增合成回环 HTTP 服务延迟5.2秒才发响应头的实际下载验收，以及较短下载预算和包装超时分类检查；不宣称已连接现场端点或实测真实30秒响应。运行中的服务未自动升级。

## 2026-10-14 报告摘要选择性结果解码

报告摘要通过 ResultReader 的窄字段选择，在证据池 hydration 前丢弃未选 result 字段；不再先展开整个取证结果再丢弃。详细帧与分析入口默认完整读取，观测其他字段、次序、重复 ID、可变副本及文件代际不变。持久格式、预算和缓存身份没有更改，契约同步，领域类图接口保持。

相关组合 46 passed。现有 24 条发现的摘要读取约 0.46–0.49 秒降到 0.23–0.26 秒，三轮摘要全等，7 项报告投影一致；只代表保存结果的局部读取收益。既有 C JSON 解析保持，不新增 C++ 往返。完整内核接管和外存汇总仍未完成，未重启服务。

## 2026-10-14 Trace 名称快照

名称快照 V2 固定展示 scope 和缺失线程名，保存报告不再访问原 Trace。V1 迁移保持结论／诊断并生成升级收据，不重新调查或读取变化后的历史统计；归档器按源摘要、收据和登记行重新校验后更新内部摘要。重复 ID 的每条实际记录都参与名称收集，结论最后归属不变。

初步组合 44 passed，后续组合 30 passed，最终相关组合 61 passed、1 skipped（可选真实归档输入未设），新增重复名称检查后的快照测试 8 passed。真实 QQ 结果副本验证暴露路径变量遮蔽，错误快照仅落在工作区输入副本目录；已修复并补防重定向检查，核验绑定后删除本轮生成的错误快照，可重新生成，原 Trace 与分析未修改。名称准备实测 3.8265 秒，禁用原 Trace 名称查询及调查后，7 项报告与原报告全等。首次准备的额外投影／IO 仍需优化，不能将此当作整任务提速；其余内核、报告入口和外存边界未全部完成。契约同步，服务未重启。

## 2026-10-13 补充快照归档与内部权限

发布和归档共用结果名称集合，新任务的补充快照以 internal 登记并对公开列表／下载／在线访问隐藏。旧任务已有有效快照时，归档仅在事务外验证源结果摘要及快照绑定，再短事务重新校验授权和原登记行；不调查或扩大可删除对象。归档校验及恢复沿用原安全路径，异常快照保留本地文件。

组合 34 passed，覆盖实际归档／恢复、摘要一致、禁止重查、直接猜测产物 ID 的隔离和失效绑定不得删除。另使用现有 15 MB QQ 结果及约 45 KB 快照的临时副本完成实际本地模拟存储往返，1 passed；原数据未修改，未验证真实网络服务器吞吐。接口／类图关系及分析／预算／缓存版本未变，契约同步。名称恢复和其他报告入口仍未完成，服务未重启。

## 2026-10-13 补充结果快照与报告边界

补充调查前移到应用准备阶段，按 8 帧持久提交内部快照；保存报告只读结论与诊断。SHA-256 和本地代际绑定防止旧快照服务新结果，文件移动可校验后复用；失败不覆盖先前产物。Trace 在线阅读复用外存投影并逐帧脱敏，不再完整加载后重算。无生产引用的内存报告入口删除，测试 oracle 保留固定行为对照；原分析内容、预算及缓存身份不变。

相关两组 53 passed、41 passed，检查不重新调查、结果更新拒绝旧快照、内容相同副本、原子失败和在线安全。更广组合有 10 项检测／本地工具／操作及缩略图失败，归因仍待完成，冻结答案未改。当前 QQ 的新旧报告投影三轮一致，约 3.08–3.27 秒降到 2.64–2.67 秒；完整分析 126.0576 秒、导入 17.9564 秒，7 项分析及当前格式报告各自全等，不能外推为首轮吞吐收益。

归档管理器携带快照、完整名称摘要及剩余报告入口尚未落实，P3 未完成。契约同步，没有新增目标类或改变 ReportProjector 的领域接口；未重启服务、替换默认 DLL 或删除原始输入。

## 2026-10-13 跨线程 Running 查询计划

源查询一次在 C++ 编码不同时间窗与归属，避免每线程重复测量同一窗口及内层哈希查找。去重计算而非去重业务：同窗口的 scope 分别输出，重复 Runnable 区间仍重复计数。共用原前缀测量，原顺序、半开语义、空轴、正贡献与溢出回退不变；没有原始轴复制、永久计划缓存或领域接口变更。

核心查询组合 20 passed；额外组合 30 passed、2 项已知查询契约失败，基线未改。128 线程合成场景，重复窗口局部快约 2.2–3.8 倍，接近全不同窗口时耗时减少约 10%–13%，结果一致。完整 QQ 对比 85.1649 秒、峰值 915673088 字节，24 条结果／12 个目标丢帧／5 匹配，分析及当前报告 7 项各自一致；解析阶段同时缩短，不能声称整任务收益均来自此优化。服务及默认 DLL 未替换。

## 2026-10-13 补充工作稀疏事实

既有补充归因改为 Scope ABI 2：只传参与该规则的函数及调度区间，函数保存原始证据位置，区间保存 packet 位置；Python 每名称解码一次，C++ 按原规则计算交集、合并、门槛与计数。移除旧 all-row 生产编码器。原始函数仍完整保留，IPC 的独立线程条件、缺失区间诊断、标记顺序、预算和缓存身份不变。doctor 版本握手及契约已同步，无领域类接口变化。

两组相关检查 54 passed、39 passed。现有 12 帧的该规则未命中，原 packet 有 2033 条无关函数，稀疏后为空；局部三轮从约 0.086–0.126 秒降到 0.028–0.048 秒，结果一致，命中路径通过随机及合成证据对照。完整 QQ 对比 141.2047 秒，24 条结果／12 个丢帧／5 匹配，7 项分析及当前报告 7 项一致，不能外推为规模吞吐收益。旧冻结展示增量仍保留，未重生成答案；服务和默认 DLL 未替换。

## 2026-10-13 补充调查批量内核

独立依赖树通过 perfsage_analyze_investigations ABI 1 一次提交。旧公开单树计算与释放接口删除，单帧也委托批量实现；每树保留原深度、节点／因果门槛、后序与回退，不跨帧共享预算。共享补充调查和外存报告最多准备 8 帧，恢复原输出顺序；不支持的请求只回退自身，整批产物在投影结束或异常时释放。DependencyInvestigator 类图、契约及 doctor 能力握手同步。

依赖树／外存报告／普通与启动双侧组合 75 passed；架构／资源／上游等待／低频点位及频率组合 50 passed。另一个组合有 4 项既有失败，3 项旧 pipeline 接口约束及报告冻结摘要在改动前实现下复现；未改冻结答案。11 个报告样例的新旧补充调查输出完全一致，包含重复观测及独立帧的 8／8／3 批次。

现有 12 个目标丢帧派生事实的三轮单帧调查约 0.5324／0.2602／0.2287 秒，批量约 0.2471／0.2181／0.2173 秒，结果全等，首轮含冷态成本。完整 QQ 对比 143.512 秒、峰值 917749760 字节，24 条结果／12 个目标丢帧／5 匹配，7 项分析及当前格式 7 项报告全等。解析阶段明显变慢，整任务未证明提速，不将局部收益外推至 4000 份规模。

报告仍会推进补充调查，尚未达到只读已提交资产；源事实一次注册、全帧一次调用和完整外存汇总继续实施。未重启服务、替换默认库、提交或删除真实输入。

## 2026-10-13 跨帧复现统计去除平方扫描

复现统计先为用例和结论编码，再用 NumPy 原生计数，保持首次出现顺序、重复记录计数及候选缓存最后归属。删除每个用例再次扫描全部结论的路径。通用 C++ 五列计数器在少量分组时打包成本更高，因此该路径采用紧凑单列 NumPy 计数，不增加内核调用。

合成 12000 条记录、4000 分组的独立测量由 17.5949 秒降到三轮 0.1655–0.2092 秒，结果全等；单分组暖态约 0.035–0.036 秒，旧实现约 0.030 秒，冷态首次导入 NumPy 约 0.325 秒，不能宣称所有规模都加速。现有 QQ 双 Trace 为 103.4564 秒，24 条结果、12 个目标丢帧、5 组匹配，7 项分析投影及同当前格式的 7 项报告投影全等。旧冻结报告仍仅有已审计的其他窗口调度展示增量，不重生成基线。此局部统计测量不是 4000 份 Trace 吞吐验收；服务和默认 DLL 未替换。

## 2026-10-13 数据准备按路径互斥

用户反馈共享目录准备阻塞他人的文件上传，定位为 scheduler 中 prepare 全局单槽限制。改为规范化目录路径及数据集互斥，跨项目相同目录别名和路径中的点段按同一身份排队；不同路径、管理区文件上传可并发。排队选择保留同路径提交顺序，其他路径仍采用原项目/用户公平选择。prepare 总槽位 max(2, workers)，增加全局内存准入检查，既有监控、取消、恢复、权限和版本数据互斥不变。存活 recovery_required 进程仍占用对应路径；路径身份推导不扫描目录或调用外部工具。直接上传沿用已有 prepared_metadata 早返回，不准备操作或 inode。

最终调度、新行为及辅助准备回归48 passed（24.54s）；首轮新检查遇到常量导入位置错误，修正后通过。复核包括跨用户不同路径/文件准入、同路径FIFO及别名、存活恢复进程阻塞、内存上限、同tick启动多个独立任务和上传零辅助工具调用。契约已同步，无跨模块公共接口、类关系、根因规则或缓存版本变更。未升级正在运行的服务。

## 2026-10-13 帧缩略图唤醒线程倒序排列

按主线程被唤醒的时间倒序排列帧 Trace 缩略图泳道，主线程固定在上方；最近唤醒的来源线程及已记录的上游唤醒先展示。上游边不得晚于其下游唤醒时间，重复线程只绘制一次，循环终止；非唤醒关联和其他上下文保持原线程顺序。仅改变已有展示关系的纵向顺序，不更改关系筛选、提取、根因、时间轴和缓存。启动全程布局保持原约定。

Node frame_trace_evidence.test.cjs 通过，新增逆序主线程唤醒、上游链、排除晚于下游的边对排列的影响、循环和原始数据不变检查；原锁持有、启动、交互及证据检查通过，JS 语法检查通过。没有重生成真实报告或自动打开报告。

## 2026-10-13 帧调度状态按线程展示

按用户要求修改报告展示：目标及基线各自并排展示主线程与渲染线程调度状态，标注 TID；复用 android_frame_scope.thread_states，只合并同线程的裁剪片段，不将不同线程相加。缺失事实显示暂无调度数据，旧双线程累计报告不虚构拆分值。保留原 metrics、根因及统计数据，不改变查询范围、分析规则、预算或缓存版本。ReportView 新增 scheduler_threads 展示摘要，契约已同步；ReportProjector 调用签名与类图关系不变。

验证：线程投影及配对报告6 passed；Node 独立线程表格与帧排序行为检查、JS 语法检查、diff 检查通过。首轮报告相关回归22 passed、3项既有失败（另两项新测试未设置帧分组，补齐输入后通过）；使用 HEAD 报告适配器在同工作区复现完全相同的冻结摘要及两项缩略图失败，未更新冻结基线或修改无关规则。没有重新分析真实 Trace，也没有自动打开报告；已生成旧报告不会随源码自动更新。

## 2026-10-13 大批量重构重新启动

用户在冻结目标架构后明确授权分模块执行，覆盖此前暂停要求；完整计划及 M01／M02 验证记录见 [大批量效率重构计划](architecture-v1/batch-efficiency-plan.md)。Python 业务编排、C++ 批量接管边界不变，单机 4000 份上线底线为 8 小时，尚未完成规模验收。

M01 统一索引结果与外存报告入口，移除发布后全量 findings 展开及旧 writer 分支，退役两个无生产依赖的历史基准脚本。M02 首批替换优先级／频率重复扫描和 RenderThread 帧号重复解析，新增共享 C++ 点时间线范围查询；新库及相关两组回归分别 60 passed、58 passed。现有真实查询新旧结果全等，完整 QQ 对比的 14 项结论／报告投影全等；独立复测 150.9776 秒，较 M01 的 135.5013 秒仍未证明整任务提速，不标记整体改造完成。

仍有历史查询冻结摘要及递归扩展采集器两个契约失败，未更新冻结基线或删除失败测试。一次批次提交原始事实后由 C++ 推进全部调查尚未落地，Python 中的剩余事实准备、查询与跨线程打包是下一替换边界。其他窗口的工作台功能和删除权限修改保持原样；未提交、重启服务、替换默认 DLL 或删除原 Trace。

随后落地根因批量 ABI 7：删除旧单帧公开计算／释放接口，单帧也委托批量实现。一次请求含独立的差异根因与绝对校验，批内作用域不共享预算；状态追加解释复用已计算计划。父／子进程运行器接入普通根因批量入口，移除 engine 的重复逐帧闭包。组合 33 passed、扩展 50 passed，doctor 验证 ABI 7。真实 QQ 双 Trace 107.0776 秒，结果及报告 14 项全等；独立暖态根因测量无稳定倍数提速，仍需继续迁移原始事实查询与准备，不能称 Python 已是纯业务层。详见执行计划 M04。

跨线程 Running 查询继续替换为源代际 C++ 会话，借用已有数值轴，窗口一次查询只返回正贡献并在内核合并 Runnable 子区间。删除旧密集矩阵 ABI／绑定和 Python tiles／零贡献遍历，参考及自定义窄接口保留；汇总超过 int64 时委托无限定整数路径，容器替换刷新注册。查询／根因组合 50 passed，追加代际／规划／运行器组合 26 passed；完整 QQ 任务 85.2571 秒，14 项结论／报告投影全等。合成热点注册后十次查询约 1.10→0.008 秒，仅证明热点收益，不能外推整体倍率。统一源事实／等待／双帧调查及其余模块仍未完成，默认库和运行服务未替换。

事实上下文 ABI 3 进一步将目标函数／状态、Runnable 范围与竞争贡献合并为一次 C++ 查询，删除旧独立线程查询公共 ABI。策略范围、半开区间、重复与次序保持；模块间窄接口 state_queries.h 及安装／构建清单已接入，doctor 校验新能力。相关组合 50 passed，追加一次调用与混合策略断言后组合 47 passed；QQ 全任务 97.0098 秒、14 项结论／报告投影全等。该轮比上一轮慢，不能据此声称整任务提速，后续继续按实测热点替换。

频率事实准备继续去重：源最大频率只按代际计算一次，NumPy 保留原最大值位置／标量及特殊数值语义；竞争线程先按当前窗口索引选取，再进入已有取证，避免重新打包整条时间线。相关组合 36 passed、扩展 53 passed；QQ 全任务 91.2496 秒、14 项结论／报告投影全等。用例预取和调查仍保持驻留槽位、有序预算及模糊批次屏障，未改调度或分析口径。统一原始事实接管、双侧测量、工作单元与其余模块继续执行，未宣称规模验收完成。

工作单元的指标目录改为单次共享索引及命中位置选择，删除准备阶段的全目录重建／重扫。保留精确身份、顺序、重复出现及原始引用；纯 Python 编排不承担根因计算。用例／调度／准入／收据组合 46 passed、2 skipped，跳过基线时不输出完整净差；重跑对照夹具只在重写结果路径前保存按需视图，根因断言不变。137 用例／4110 来源／41100 指标的元数据选择约 20.45→0.40 秒，QQ 全任务 93.3993 秒、14 项投影全等，仍不证明生产规模吞吐。预算账本与剩余目标契约继续落实。

工作单元收据已统一索引存储，恢复规划只读取预算／身份头部，删除新写入的旧证据编码步骤。恢复／执行／调度／准入组合 34 passed、2 skipped；存储／证据组合 15 passed。真实 QQ 107.6099 秒、14 项投影全等，本轮未证明端到端提速。进一步跳过证据遍历的标量叶子，979 个列表路径和顺序不变，局部遍历约 0.42→0.21–0.26 秒。剩余 C++ 接管及外存汇总继续实施，不把序列化局部优化等同计算内核迁移。

配对候选决策改为 C++ 无会话批量 ABI 1，统一状态优先级、保守差异裁剪和稳定排序，删除旧会话 ABI／绑定。旧协议测试迁移同样的预算／同值／200 组随机断言，追加一次调用、非法批次输出原子性及 int64 最大贡献；扩展组合 52 passed。1000 对局部测量约 0.151–0.182→0.111–0.123 秒；QQ 全任务 117.1984 秒、14 项投影全等，无整任务提速结论。doctor 验证配对 ABI 1、根因 ABI 7、事实上下文 ABI 3。契约和 DifferenceInvestigator 类图同步；当前仍逐对准备候选，不把候选决策迁移误称完整调查接管。默认 DLL 和服务未替换。

双侧函数总量／独占量合并为一次 C++ 事实测量，启动 cohort 同步接入最多 8 作用域有界准备。已注册列直接复用；纯测量与根因排序／选择分离，减少重复编码及未使用计算。100 组随机与编码复用／边界／cohort 测试覆盖，扩展组合 66 passed。24 作用域／3113 函数局部测量约 0.158–0.194→0.100–0.117 秒；QQ 全任务 109.1979 秒、14 项投影全等，仍未证明稳定整任务或规模收益。契约及统计投影类图同步，完整源会话、候选取证和全调查的一次提交尚未完成。

不可变事实列复用只读函数测量，比较／调查和进程传输后不重算，普通可变输入不缓存；组合主／渲染／帧前作用域重新测量完整树。相关组合 76 passed，24 作用域重复测量约 0.055–0.066→0.004–0.009 秒。QQ 全任务 104.7882 秒、7 项分析投影全等；严格报告对照因另一窗口新增 15 处 scheduler_threads 字段退出失败，逐字段审计确认全部原字段一致。其他窗口的报告／前端修改保留，冻结基线未改；不声称整任务或生产吞吐达标。

函数作用域 ABI 3 复用只读 eligible load 分组，测量 ABI 2 同时返回原事实总量与完整分组，Root／Running 不重算独占调用树，当前策略／两侧增量仍独立判定。77 项组合回归通过，24 作用域函数决策约 0.015–0.017→0.009–0.012 秒；完整 QQ 103.2958 秒、7 项分析全等、同当前报告格式 7 项投影全等。旧报告严格对照仍因其他窗口调度展示增量退出失败，原冻结基线未改。默认库／服务未替换。发布中的重复报告调查与投影是下一边界，全部一次调用和生产规模验收未完成。

发布复查纠正了生成器次数的误判：对账不调用报告投影；其路径脱敏原先对每字符串重新排序并尝试全部来源路径。已改为一次 C++ 不可变索引／有界字符串批次，精确保留原替换顺序、别名、重叠和替换链，移除旧重排路径；对账 writer 改为共享有界原子写入，避免完整 JSON 字符串。57 项组合回归通过，合成 4000 路径／8000 字符串约 34.4066→0.5768–0.6069 秒。QQ 全任务 109.7745 秒、7 项分析全等、同格式报告及旧算法对账内容全等；仅记录热点收益，未证明规模吞吐。安装／构建／doctor、契约与发布类图同步；默认库／服务未替换，其他窗口前端修改保持原样。

对账事实／未知范围改为有界外存投影，删除完整事实／脱敏副本与反馈全量字典；同一索引会话复用，重复 ID、未知范围顺序和反馈最后归属保持。writer 直接回放编码行，小型外存列表不误编码为空列表。外存／对账／原子写入／脱敏组合 62 passed，包含有界消费、编码不展开、失败关闭并保留原产物。约 64 MB 合成事实的 Python 峰值分配 74 MB→约 2–3 MB，局部处理稍慢，未作为提速结论。真实完整对账对象一致；QQ 83.3239 秒、7 项分析及同格式报告投影全等，解析耗时也波动，不归因于该改造。全局元数据外存化与报告／分析完全分离继续推进。

## 2026-10-13：V56 当前阶段验证完成，按用户要求暂停 C++ 迁移

- 新增 `native/investigation_tree.*` 与共享 `analysis/investigation_tree.py`。一次调查树 ABI 调用按后序迭代推进已准备的任务／IPC worker 和唤醒依赖，并计算可达作用域的 GC／网络、函数补充及生命周期调查。深度、前 8 个候选、最小贡献、阶段身份与 worker 可调查性保持原语义；不支持的遗留图回退原路径。不是整个解析、事实查询、全部根因及报告的一次调用。
- Python 仍准备有界事实与公共格式，并投影结果；此次消除这些已支持依赖的递归调查调用，不搬迁其他分支。投影复用 native 结果，测试禁止其重复执行已准备的三个数值模块。输入不修改、早退诊断、深度／贡献门槛、完整输出 oracle 对照及非递归顺序均验证。首次回归发现 ctypes 列尺寸属性单复数不一致，修复后相关组合 265 passed / 25.69s；追加不重复计算断言后调查树局部 13 passed / 1.08s，集合重叠不累加。
- QQ 双 Trace 完整新任务 `outputs/investigation-tree-v56-20261013/20261013-145153-b136d7ea`：171.5415s，24 条结果、12 个目标丢帧、5 组匹配；相对 V55 结论 7 项及报告 7 项全部相等。V55 为 193.3794s；单次存在文件缓存和并行验证波动，不宣称稳定加速，未改冻结基线。
- 东湖／贴吧联合 Fence 验证耗时 7.947s／3.603s，各 1 个联合窗口候选，三帧状态、主／渲染帧号关联、内部等待排除及回读通过。原 Trace 质量缺口仍保留。未删除原始 Trace、未自动打开报告、未提交代码或重启服务。
- 独立构建 `build/perfsage-investigation-tree-v56-20261013.dll` 已通过 doctor：整帧 ABI 6、非递归调查树能力可用；CMake、构建入口与源码安装清单已接入。默认 DLL 之前被服务占用，未强行替换，不能把运行中的服务当作已经加载 V56。正式部署应从完整源码重新构建对应平台库。
- 最新用户明确要求当前阶段完成后暂停，等待最终架构讨论，覆盖此前继续迁移的授权。此处停止扩展。待讨论边界：紧凑 Trace 的查询所有权和生命周期；核心计算与补充图是否统一为一个入口；跨进程／外存小结果复用契约；双帧原始测量与候选的内核边界；其余资源／送显场景以及 oracle 的保留与退出条件。尚未全部迁移，不把阶段验证等同整体目标完成。

## 2026-10-13 14:35：可提交测试阶段 V55（非全量完成）

- 新增 `native/scenario_investigation.*`／`analysis/scenario_kernel.py`，迁移任务／IPC 生命周期顺序、关键路径区间交集、工作线程 Running／Runnable／D／IO 贡献及优先级判断。整帧 ABI 6 将这些结果与既有核心、GC／网络及函数补充归因一起返回；同一作用域的投影不再独立执行场景数值调查。现有资源限制、输入、送显、运行时其他场景仍保留兼容调查路径，不把这些尚未迁移的分支称为纯呈现层。
- `_link_intervals` 共享公共关联身份与原始时间解码，原 `_links` oracle 继续按同一契约裁剪。错误顺序也属于替换契约：生命周期顺序非法优先于工作线程错误；缺少／不完整 worker 时不读取未使用的 worker 状态；没有窗口交集不误报其后解码错误。对应完整输出测试保持首条原因、场景来源、marker／semantic_tracks、区间、贡献和诊断一致。
- 150 组任务／IPC 随机完整调查对照通过；另含无效标识、缺阶段、非法顺序、worker 缺失／覆盖不全、复合错误优先顺序，以及整帧计算后不重复调用场景内核的断言。最终相关组合 253 passed / 20.95s；前轮局部 65 passed / 7.44s，集合重叠，未修改冻结基线。
- V55 完整 QQ 任务 `outputs/scenarios-v55-20261013/20261013-143051-c25ac96b`：193.3794s，24 条结果／12 个目标丢帧／5 组匹配；对照 V52 的 7 项结论和 7 项报告投影全部一致。未证明性能提升，不能以 C++ 迁移数量推断吞吐；事实查询、重复准备、分阶段调度及报告后续重复调查仍需实测剖析。
- 原始东湖／贴吧联合 Fence 再验证（`outputs/scenarios-fence-v55-20261013/verification.json`）：8.020s／3.630s，各 1 个联合窗口候选，三帧统计、主／渲染线程帧号、内部等待扣除、原结论和 JSON 回读通过，原始质量缺口仍保留。
- 可提交测试构建 `build/perfsage-scenarios-v55-20261013.dll` 已完成并验证；尝试替换默认 `build/perfsage_vnext.dll` 时检测到进程占用，默认库尚未替换，未杀进程或强行重启以解锁。未打开报告或删除原 Trace。新增源码已接入 CMake、构建入口、安装清单与 doctor。对独立 V55 构建确认 `whole_frame_abi=6`，旧 ABI 4 的库不再仅因存在同名函数就被标记为整帧能力可用；不要把本地正在运行的旧服务当作已切换到 V55。
- 提交必须包含新增 native `.cpp/.h` 和 analysis 模块（当前不少文件仍未跟踪，不能仅 `git commit -am`），以及构建／安装清单和测试。不得把本机 DLL 用作 Linux 内核；现有 `deploy/workbench-linux/update.py` 会从本地代码重新构建服务 `.so`，部署后再确认实际加载的整帧 ABI 为 6。建议正式环境先用小组相同输入验证阶段耗时、结果及回退状态，不直接以 2000vs2000 判断新迁移已获得提速。
- 用户要求到可用阶段通知并继续后续迁移，本次交付的是功能一致可测试检查点；整体目标仍未完成。工作线程补充递归、其他场景、双帧原始统计／候选及跨进程／外存小结果复用仍待处理；不修改目标、不标记全量达成。

## 2026-10-13 14:12：期限后继续补充调查迁移

- 原 14:00 完成全量 C++ 改造的目标未完全达成，自动续行继续推进，不把期限内的核心入口交付改写为全量完成。本轮新增 `native/supplementary_work.*`／`analysis/supplementary_kernel.py`，将 FUNCTION_RULES 中数据库、存储、解析、序列化、压缩、加密、排序、分配、运行时暂停、缺页与内存回收的调度区间归因，及 IPC endpoint 投递等待纳入 C++。公共名称／格式解码留在输入准备；窗口交集、状态选择、同机制去重、影响时长、调用集合和最小贡献门槛由 native 模块完成。
- 整帧 ABI 升至 5，整包中同时返回该模块的诊断、原因、区间及 marker 索引；同一调用内后续投影不会重新计算该模块。代码重用相同半开区间内核，不做新机制规则表来覆盖原输出，不修改线程归属、取证范围、优先顺序或缓存版本。注意 IPC endpoint 的旧诊断语义与普通函数归属过滤并不相同，结构迁移中按原规则保持，不顺带改业务。
- 100 组随机完整 `investigate` 输出与原路径相等，并验证非匹配遗留记录、缺字段兜底、嵌套区间不重复计时及右边界不包含。新增重叠测试最初写了不匹配旧 regex 的 `SQLiteConnection.executeSql`，修正为旧规则确实覆盖的 `executeForChangedRowCount` 后通过；没有改匹配词汇或冻结夹具来适应错误测试。最终相关组合 240 passed / 40.56s；此前 109 passed / 6.37s，集合重叠。
- QQ 音乐完整任务 `outputs/supplementary-v52-20261013/20261013-140447-7d7385e4`：180.3439s，24 条结果／12 个目标丢帧／5 个匹配，对照 v50 的 14 项结果与报告投影全等。该次耗时比 v50 的 153.8607s 慢，不能声称迁移已带来提速；并行验证及事实查询耗时有波动，整帧提前计算的补充结果跨进程／外存后仍存在再次准备的成本，需要继续打通小结果复用，而不是增加大型 Trace 序列化。
- 发布库 `build/perfsage-supplementary-v53-20261013.dll` 包含 native 标量边界校验；默认 `build/perfsage_vnext.dll` 同步更新，未重启服务。真实完整任务测量为 v52，v53 校验收尾通过行为测试；不将 v53 未测端到端时间记为实测。
- 下一步仍须迁移场景生命周期／工作线程补充调查的递归决策、双帧原始统计与候选构造，并解决计算结果在进程及外存阶段间的小数据复用。当前仍未证明完整链路单次 C++ 调用，目标保持未完成。

## 2026-10-13：整帧核心入口、GC／网络及非递归等待链

- 13:02 建立 14:00 前交付目标。本次结构迁移保持查询版本 24、调查版本 40、第一条根因名称／顺序／统计口径和原取证范围。新增 `native/frame_engine.*`、`mechanism_investigation.*`，应用侧 `analysis/frame_kernel.py`、`mechanism_kernel.py`、`sleep_requests.py` 准备有界事实及恢复名称／来源；构建、源码包、doctor 同步接入。原始 Trace 不跨阶段复制／序列化。
- `perfsage_analyze_frame` 一次计算已准备的核心事实：自动及五类强制状态计划，Running 供给／中断／独占函数，Java 锁、D caller、IO 分摊排序、Runnable、阻塞线程优先级、稀疏 Running 线索、GC／网络。联合帧的分线程优先级与 caller 语义仍独立，由 C++ 选择最大贡献分线程；联合 Running／Sleep 范围不改。返回整包数组及后序投影顺序，Python 不再递归调用根因分析。ABI 3 握手防止旧 DLL 误读新结构；句柄释放不是第二次计算调用。
- `perfsage_sleep_requests` 迭代推进等待事实请求，C++ 控制循环、深度、共享节点预算及下一段范围，Python 回调仅交付有界事实；`perfsage_sleep_aggregate` 合并区间、责任／委托贡献、代表段并排序。取消／查询异常从回调按原异常回传，零预算入口验证维持原约定。
- GC 等待只归因实际 Sleep 交集，GC 执行只归因 Running；关联线程须有正向贡献和回收交集，不从回收墙钟推断全局 STW。网络保留依赖、归属、窗口、计时格式、完整性、优先级及嵌套去重。公共格式和正则词汇辨识属于输入准备，不承担时长归因。150 个 GC 与 150 个网络随机输入完整输出与旧算法相等。
- 单次调用内 GC／网络共享结果；双帧多状态调查复用同一临时整帧结果，仍从原始差异构造视图，不读取发布结论。临时属性不随 pickle 持久化，比较身份／范围／约束／策略变化不复用旧计划。不支持的遗留事实／整数／旧库保留兼容 oracle，不改冻结夹具。
- 完整复验发现一个新增短路错误：供给／中断分支不填函数缓冲区，却被稀疏线索读取。已限制到函数分支，并加入 100 次供给短路回归；完整任务重跑通过。新增测试断言非递归后序、普通／强制状态、联合线程、GC／网络一次计算、预算／循环／异常及原输入不修改。
- 最终库 `build/perfsage-whole-frame-v51-20261013.dll`：受约束／身份不明／无调度事实的诊断也由同一整包返回，禁止晋升根因；ABI 握手升至 4，旧语义的库不冒充新能力。最终相关组合 189 passed / 16.06s；此前组合 188 passed / 15.02s、19 passed / 3.10s（重叠集合不能相加）。v42 旧库仍复现 3 项旧 pipeline 别名／策略检查失败、2 项旧 network 报告／窗口夹具及 1 项 Sleep 冻结 digest 不一致；未重生成基线。本次完整输出行为对照通过。
- QQ 音乐完整新任务 `outputs/whole-frame-v50-20261013/20261013-135115-2f86d772`：153.8607s、采样峰值进程树约 874MiB，24 条结果、12 个目标丢帧、5 组匹配；7 项结论与 7 项报告投影对照 v47 全等。v47 为 137.6211s，以前 v40 为 169.9296s；文件缓存和并行验证有波动，不声称稳定倍数加速。对照 v40 的实质差异仅上一轮新增的 4 处竞争线程进程上下文，首条根因及统计不变；随机问题／修订 ID 按原约定排除。qqmusic_101 是本机验证包装，不冒充真实操作工具验证。
- 原始东湖／贴吧联合 Fence 再验证（`outputs/whole-frame-fence-v50-20261013/verification.json`）：6.550s／3.089s，各 1 个联合候选；状态、内部等待扣除、帧号关联、窗口候选及 JSON 回读通过。原始质量缺口保留。
- 默认构建 `build/perfsage_vnext.dll` 已更新为验证通过的 v51（13:59 前）；旧构建备份 `build/perfsage_vnext.before-whole-frame-20261013.dll`，不重启服务、不删除原 Trace、不打开报告、不改私人配置。完整 QQ 任务／Fence 测量为 v50，v51 的诊断保护收尾通过完整行为测试，不另把未测的端到端耗时记作实测。
- 尚未完成的严格边界：这是“一次已准备整帧核心计算”，不是“一次 ABI 调用完成解析、所有查询、所有补充调查、双帧取证及报告”。事实交付仍经 Python 适配，部分独立补充调查及双帧候选构造仍由 Python 串接数值内核；旧 Python 算法作为 oracle／兜底保留。不得把本次交付描述为整个系统已经纯 C++ 或整条分析链路只有一次调用。

## 2026-10-12：启动复用双侧原始事实差异调查

- 有意业务补齐：共同的 `analysis/paired_facts.py` 装配双侧测量，帧引擎兼容入口委托同一实现；`startup_comparison.py` 在独立启动根因生成之前按明确应用、用例/执行/操作身份选择唯一基线，从完整启动区间的原始事实推进共享 `analysis/paired.py` 决策，不对比两侧已生成结论。安卓、鸿蒙、卓易通启动共用入口；无用例和操作时允许唯一的双侧应用样本比较，不添加虚构层级。
- 阶段只是完整根因区间的投影，跨阶段原因不切断。边界口径不一致、重复候选、缺少原始事实、预算不足时不强行逐次配对；保留现有组统计和目标启动分析。原始第一条根因与聚类统计口径不变。报告展示确定性解释及未解释增量，并以真实配对替代报告侧相似函数选参照。
- 每侧一次完整区间查询计入已有补充取证预算，不复制/序列化大型 Trace；逐对及查询前检查取消。差异决策随启动检查点保存，内部预算字段不改变检查点身份。Excel/控制台传递实际目标、基线角色，不再统一标为目标。
- 验证包含三平台、无用例/操作、跨阶段完整原因、身份歧义、边界不一致、预算、取消，以及生产解析→启动管线→报告集成。第一版调查应用主线程的增量及其已关联阻塞对端；不把缺少桌面/RS 关联事实的区间伪称为完整送显退化解释。尚未用真实双版本鸿蒙/卓易通启动样本验证这部分。

## 2026-10-12：从双帧原始事实推进差异调查

- 有意业务变更：新增 `analysis/paired.py`，在共同事实取证之后、兼容主根因生成之前调查可信配对。范围/查询预算保持原入口所有权；不读取任一侧已生成的 hypotheses 或 analysis_results，不复制大型 Trace，不改匹配算法。事实差值装配、根因决策、报告投影分离。
- 正向状态增量选择共享规则的调查分支，复用独占函数记账、Sleep 阻塞对端递归、GC 的精确 Sleep 交集、caller/IO/供给/优先级证据。没有对应调度覆盖、只有帧根耗时、未完成打点、只有通用调度等待或未取到具体证据时不晋升差异根因。原始第一条根因、名称、顺序与聚类口径保留。
- 非 Running 机制用目标已归因贡献减去基线对应状态的整帧总量上界，给出保守增量；不把基线缺少点位视为不存在。每个状态只采用最强证据，避免 GC 与唤醒对端重复计数，解释总量不超过帧时长增量。Running 使用共享独占 CPU 增量，不用函数包含墙钟差值冒充影响。
- 解释、部分解释、未解释分别展示；部分解释保留剩余未解释时长。目标不慢于基线时明确说明未观察到帧时长退化，而不是误报证据缺失；无法解释才回退目标帧。对应双侧线程/区间的证据框由报告投影标记。未选择或未在既有深取证预算内的帧不额外调查，逐对检查取消；续查重新装配原始差异并更新决策。
- 第一版不把通用 Runnable 增加、低频或渲染包含耗时直接判为确定性退化；缺少具体调度/提交关联事实时继续回退，不声称所有机制已经完整覆盖。
- 验证脚本 `scripts/review_paired_frame_investigation.py` 从两份既有 QQ 音乐紧凑索引重新经生产 query_snapshot 取证，使用既有 6 对匹配，不硬编码正确配对或根因：5 对目标更快，1 对 `154050029 → 154040121` 为 GC 完成等待退化。目标 193.50 ms、基线 1.456 ms；目标实际 GC Sleep 188.772 ms，基线整帧 Sleep 1.020 ms，保守解释 187.752 ms，剩余 4.292 ms。关联 GC 执行线程与回收阶段保留。仅复用索引，未修改源 Trace，未自动打开报告。
- 针对性测试包含生产双 Trace 入口、真实帧号、原结论不变、嵌套去重、缺失/不完整证据、GC 交集、策略、预算与取消。更广的引擎/匹配/策略测试 116 通过、10 失败；禁用本次双帧调查对照仍为相同 10 项（旧输入线程过滤、缓存保留、续查聚合和历史等），未改冻结输出基线。

## 2026-10-11：行为匹配与独立位置对应双路径

- 首帧语义补充：只有同一比较范围内类型、操作内序号一致的点击，或类型、序号和显式Activity／component语义一致的resume，才支持事件后的首个主线程帧／首个有绘制证据帧对应。未知resume语义不启用首帧或紧邻事件的强配对，已知语义冲突不建立对应生命周期边界。首帧不能误称首个送显；同时间多个首帧候选拒绝。补充语义冲突、未知语义、点击次序不同、同含义resume下新逻辑仍匹配等回归。

- 补充紧邻事件路径：目标和基线端点均在对应可信事件后一个观测帧节奏内，事件时间偏移差≤四分之一节奏，且次候选误差差距≥半个节奏（或没有第二候选），可独立位置配对。只使用已建立的输入、生命周期或双侧相邻事件印证边界，不凭孤立点位或当前帧相似度；保留事件名、双侧偏移和候选。新增完全不同逻辑但紧邻resume可配对、同时间多候选不强配两项回归。这些界限是明确先验，不声称准确率。

- `dual_route_frame_correspondence/1`：保留原行为相似及事件链路径，同时增加独立位置路径。不再筛掉所有单侧点位，新增业务逻辑、GC等完整参与行为视图并保留供差异分析；相似不足不再是所有配对的必经拒绝条件。
- 位置路径在同一事件片内扫描端点前后最多32帧，从完整帧上下文寻找双侧唯一的独特行为帧。上下文余弦评分≥0.8、与次候选差≥0.08且反向也唯一，才可夹定端点；用夹定区间相对位置投影，只接受误差≤半个观测帧节奏且次候选间隔明确的位置候选。均为保守先验，不声称监督准确率。端点内部点位不参与该路径，允许目标新逻辑完全不同；不足两个独特上下文或歧义则不强配。上下文用紧凑向量查询，不为每个上下文重复运行点位LCS。
- 两路径支持同一配对时标注共同依据；分歧保留位置候选并降为低置信，不声称唯一。最终仍保持单调、一对一部分配对。此为第一版保守位置路径，并非已实现完整全帧序列对齐或新增帧分类；不能把未匹配解释为新增帧。
- 新增回归：目标端点与基线内部逻辑完全不同但前后独特帧相同时仍能位置配对；无前后证据、相同时间多候选不强配；相同逻辑维持行为路径。两份QQ音乐Trace重跑10候选、6匹配4未匹配，三组认可配对保持，真实数据本次没有触发独立位置配对；未为了提高匹配数放宽证据。原Trace未修改，共享根因规则、第一根因顺序、预算未改；匹配版本作为有意业务变化更新。

## 2026-10-11：事件后行为序列与单侧差异分离

- `event_segment_population_matching/2`：在已对齐事件片内，增加实际前序帧行为加权LCS（允许插入、删除，不按帧序号硬配）。只采集每个前序帧内实际执行的点位，不把局部上下文中更早事件再次算作该帧工作。每帧选4个信息量高的点位并保持观测顺序；每端点最多32帧、64点位，截断时报告覆盖比例。
- 事件链是独立兼容性约束，不作为局部身份的重复特征投票；融合分数乘以`1-coverage+coverage*LCS`。coverage是双侧保留的事件后帧、点位覆盖比例的较小值，不是标注校准的正确率。没有可确认边界或没有链路证据，不增加惩罚。锚点时间仍按距离衰减，序列证据只随实际截断减弱，二者职责分离。
- 当前操作群体中只在单侧出现的点位不参与匹配身份，保留原始事实、证据与历史统计供差异分析。未维护GC例外白名单；双侧都有的GC仍可能参与，不能声称所有GC都被排除。两份QQ音乐Trace确认`GC: Wait For Completion Alloc`目标1帧、基线0帧，因此这次不参与身份匹配；189.26ms耗时仍保留原始事实。
- 重跑保持154049322→154039477、154049514→154039657、154050029→154040121，最后一组明确输出目标4个前序帧与基线5个前序帧。没有按这些帧号增加例外，未修改共享根因规则、第一根因口径、分析预算及原始Trace。评审仍是整段采集假定一个操作，没有伪造真实操作边界或监督准确率。

## 2026-10-11：先对齐事件时间片，再做帧匹配

- `event_segment_population_matching/1`：同一应用、用例、执行ID、操作内，先建立双侧对应事件边界，再仅在同一事件时间片内进行行为相似度及单调部分匹配。输入、生命周期具有优先级；唯一根事件不足以成为硬边界，需邻近共有根事件在双侧同序且均落在一个观测帧节奏内印证。此为可解释先验，不声称已校准为业务高置信度。没有对应边界退回操作范围，孤立根事件仍可辅助评分。
- 用词典序最大链保留优先事件及单调边界，不让大量推断点位覆盖明确生命周期。帧按开始时间归属半开时间片，既不切开帧或根因，也不跨片强配；候选时间距离以对应事件边界重新归零，调用方事实不变。根因输出、取证范围及预算不变；匹配算法版本因有意业务变化更新。
- 回归覆盖半开归属、孤立事件不切分、相邻事件印证、交叉事件拒绝、无锚点回退。QQ音乐双Trace评审仍保留154049322→154039477、154049514→154039657、154050029→154040121；人工帧号未写入规则。评审报告展示双侧事件边界与推断依据。

## 2026-10-11：事件距离衰减的时间约束

- population_idf_sequence_monotone/3。保留行为身份拒绝阈值，配对选择恢复时间因素但不以整段操作起点的绝对时间差无条件惩罚。只使用双侧同序号输入事件、同序号生命周期（保留距事件时间），或双侧唯一出现的根事件作推断参照；唯一根事件不等价于已证明业务身份，仍需真实标注校准。
- 先在同一操作内建立双侧唯一事件目录，并固定目标侧最近的共有前序事件。时间权重为 0.2*exp(-目标距事件²/(2*tau²))，时间相似度由目标与基线距同一事件时间之差的高斯核给出。tau 为该群体每侧帧间隔中位数的8倍，限制于16.667~200ms；这些界限及最大融合权重为明确先验，不声称由标注训练得到。没有可配对参照时权重为零。基线事件目录从实际局部证据恢复，不因候选已超出局部200ms窗口而丢失参照；候选不得更换为旧生命周期事件来逃避时间约束。
- 根事件单独保留最多200ms的前序上下文，不受绘制点位前3帧限制，允许跨过多个短帧，不按帧序号强制配对。只保存规范化事件名与偏移；不复制大型 Trace。行为分数控制候选准入，事件时间融合分数作为单调部分匹配的目标，避免有效候选仅因时间漂移被拒绝。输出两侧事件距离、参照点位、衰减置信度、行为分数与融合分数。

## 2026-10-11：时间辅助与绘制身份判定分离

- population_idf_sequence_monotone/2：点位遮蔽不改变时间戳，不足以学习跨版本时间漂移，时间维度不再参与群体身份分数和拒绝阈值拟合。相对时间仍限制候选范围，并作为有序动态规划的第二目标；仅身份总收益完全相等时优先时间更近者，不以时间零相似度否定有行为证据的候选。
- 使用词典序双目标动态规划，不通过浮点 epsilon 把时间重新混入身份分数。新增回归覆盖时间漂移不拒绝、时间不能覆盖更高行为相似度、等分时选时间更近候选。没有为人工帧号增加例外；根因规则与第一根因口径不变。

## 2026-10-11：匹配群体模型初始拟合

- 根因分析不变。匹配在精确操作分组内，按主线程、已按帧号关联的渲染线程各自可观察的帧群体估计 IDF；没有渲染证据的帧不充当渲染点位缺失样本。相同帧出现集合的点位列按冗余数量平方根降权，防止嵌套/共现点位重复投票。
- frame_matching_model 与事实查询、配对投影隔离。每侧最多 64 帧，构造确定性点位遮蔽扰动和相邻时间候选背景；最多 128 扰动/512 背景。按各维度扰动与背景的标准化均值差估计区分度，对初始系数做有界收缩；至少 64 个背景候选时，以背景总体得分的 95% 分位估计拒绝阈值（仍保留 .45 下限），样本不足使用明确先验。时间尺度继续使用共有唯一点位的 MAD。
- 遮蔽扰动仅代表同一已观察帧的特征稳定性，背景未人工标注、可能包含真实重复工作，不是正确/错误跨版本配对标签；不能据此计算准确率。只有扰动得分的10%分位高于背景95%分位，才启用代理背景拒绝阈值，否则保留明确未校准的先验阈值。输出系数、维度样本数与均值/分位、阈值来源、代理样本是否可分离、历史摘要。代理不可分离时标记低可信，不宣称可靠对应。
- 算法 population_idf_sequence_monotone/1，为明确匹配业务变更。未硬编码人工帧对、未重生成冻结基线。模型参数随操作群体产生并保留于结果，待新真实标注数据验证与校准。

## 2026-10-11：AOSP主渲染帧统一数字身份

- aosp_frame_identity统一doFrame/DrawFrame/DrawFrames/syncAndDrawFrame帧号识别。普通帧补充渲染取证、Fence窗口、启动首帧兜底、匹配均按相同帧号关联，时间仅作范围/重复身份验证；不以不同帧号的邻近时间代替关联。移除线程comm必须为RenderThread的限制，保持进程归属检查。启动swap兜底仅接受已与主线程doFrame帧号关联的DrawFrame内提交；没有ID的独立主线程draw仍可作为绘制完成观察，但不冒充doFrame/DrawFrame关联。鸿蒙ReceiveVsync/RS链不套用AOSP帧号规则。
- 有意业务变更：旧启动测试中无编号DrawFrame、孤立swap证据不再建立首帧渲染关联；行为用例补齐真实编号主渲染链，而非重生成冻结基线。新增错误帧号/跨进程/匿名渲染线程/延后渲染测试。

## 2026-10-11：主线程与 RenderThread 联合匹配

- 真实 ftrace 核对基线 DrawFrames 154039578 / 154039583 的执行线程为20773、进程29114，线程 comm为<...>，不能因线程名不是RenderThread丢弃。共享 frame_render_context 按同进程帧号关联，缺失进程身份时仅允许唯一且重复的帧号链，显式区分关联依据。渲染上下文只查询对应 DrawFrames 范围，不改变根因范围。
- 匹配增加 RenderThread 行为结构，完整绘制不匹配已观测的主线程空回调；translationX等通用动画点位不当特殊锚点。特殊点位保留实际位置及帧前/帧内关系。重复绘制候选分差0.5以内且双方有渲染结构时保留备选，确定性选最早候选，不能声称唯一。业务匹配版本升级/3；没有帧号特判。
- QQ音乐实测154049514→154039578，154050029→154040111；另有154039657/154039624等近似候选，不将六个算法候选宣传为六个已人工确认配对。657存在与目标相似的纹理上传，仍需操作上下文区分新增工作和对应工作。整份采集作为一个操作的评审假设保持。

## 2026-10-11：目标丢帧与操作绘制行为比较

- 有意业务变更：vNext 帧比较只让目标故障帧竞争基线候选，普通帧不占用基线；特殊点位采用帧内及前序一秒的观察上下文，低频名称相对位置为强证据，操作相对时间辅助，重复通用绘制点位不作为特殊锚点。歧义、重复候选与顺序冲突保留未匹配，不硬编码人工确认帧号。旧全量对齐 API 保留供其他使用者。
- 共用 frame_behavior_context 负责紧凑事实提取和行为帧群统计，保留原 frame_behavior 的区间行为发现；相同名称重叠区间取并集，避免父子累计重复。操作报告按执行及操作范围比较目标/基线行为覆盖与高风险帧数；行为本身至少 1ms 且占帧 10%，不将共现直接声称为确定性根因，不替换原第一根因。真实 QQ 音乐整份采集仍只是单操作评审假设，不冒充真实操作时间范围。
- 实测：10 个目标候选产生6个配对候选，serviceCreate 样例 154050029→154040111 自然命中；154049514→154039560 仍未自然命中，明确记录待完善，不硬编码覆盖。目标 RV OnLayout 的显著行为覆盖35帧，其中4帧达到风险筛选；基线0帧达到相同显著性门槛（不是证明完全没有调用）。

## 2026-10-11：卓易通组合启动平台

- 控制台可选鸿蒙应用、安卓应用、卓易通应用（guest）；旧 all 请求保留兼容但不作为新建默认。自然语言卓易通优先于安卓／鸿蒙词识别。统一平台选择只投影轻量启动记录；guest 的应用平台保持 aosp，desktop_platform=harmony，因此生命周期、绘制、等待及根因复用 AOSP，响应委托鸿蒙 desktop_first 精确提交／RS／Fence 关联，不允许安卓桌面 swap 兜底冒充鸿蒙响应。自动发现、Excel 窗口和共用启动分析入口同步；丢帧 guest 映射 AOSP 帧筛选。未捕获 AOSP 应用证据不分析宿主 shell_assistant，不跨时钟猜关联。组合行为与无响应兜底、平台筛选、自然语言、前端选择通过回归；21项组合／送显／阈值测试及88项窗口／调度／助手测试通过。

## 2026-10-11：鸿蒙桌面响应精确关联

- 有意修改响应业务口径：点击后的首个桌面 ReceiveVsync → 其父子树内 MarshRSTransactionData transactionFlag → RS ProcessCommandUni 相同标识 → 所属 RS ReceiveVsync → 同 VSYNC 的 Render／CommitLayers → 精确 PresentFence 等待结束。不再接受仅因桌面 Surface 归属而命中的更早送显；缺失链路保持未知。自动启动发现及统一送显解析共同委托 desktop_first，应用首帧和 AOSP 规则不变；启动决策身份增加响应策略版本。原始 sys 的官方解析证据验证2629→[3166,951]→3711→1163，响应60.849479ms，诊断临时DB已清理。12项送显测试通过，旧 locator 合成测试补充所需真实关联字段（预期时长未修改）。

## 2026-10-11：帧耗时阈值交互

- 雷达等非帧耗时模式隐藏并禁用阈值控件，不向任务提交帧耗时参数。帧耗时模式增加数值输入与拖动条双向同步，数值输入无业务上限，保留33.3ms下限与有限数校验；超过默认拖动范围时扩展拖动上限，不裁剪用户输入。前后端共用阈值契约同步去除500ms上限。前端行为测试覆盖雷达隐藏、2500ms输入、参数提交；7项阈值测试通过。

## 2026-10-11：鸿蒙雷达故障识别

- 雷达模式沿用统一检测入口，新增鸿蒙 JANK_FRAME_UNFILTERED：filterType=0 且 skipppedFrameTime 严格大于100ms。仅沿同线程父链关联完整 ReceiveVsync，取证使用该帧实际半开区间，不伪造 AOSP 固定周期窗口。保留 vsyncId、原始事件、纳秒字段、windowName、pageName；同帧多事件计数去重，检测诊断提供页面计数。AOSP 原规则不变，平台筛选仍走共用入口。业务检测版本升级，避免旧分析结果复用。单元测试覆盖阈值边界、过滤、父链、环、平台及去重；页面统计已落到检测数据，报告页面分布展示尚未接入。

## 2026-10-11：QQ音乐单操作帧匹配实测

- 评审投影仅展示目标 doFrame ≥33.3ms 的丢帧候选与对应基线帧；基线正常帧可作为参照，目标未匹配丢帧明确列出。完整正常帧序列仍用于匹配上下文，不改变生产检测器、匹配优先级或根因规则。投影检查覆盖正常目标过滤、正常基线保留及未匹配目标保留。

- 使用真实 qqmusic_trace.ftrace（目标）与 trace.ftrace（基线），测试假设是两份完整采集同属一个QQ音乐启动操作，未伪造local_tools操作列表或北京时间。评审脚本委托现有InteractionFrameMatcher、生命周期注解和帧投影，不修改生产匹配规则。
- 主线程分别确认TID 29115、29114，排除android.anim；目标1082帧、基线439帧，匹配439对、目标643帧未匹配，算法全部标为高分。只有bind/start/resume锚点，未提取到滑动锚点。结果中的高分不等于匹配正确率；264对展示叶子函数列表不同，仅作为人工核对线索。
- 最大耗时差配对将目标doFrame 154051645（1.749ms，动画/绘制）配到基线doFrame 154040378（140.717ms，图片解码/调色/视图）。作为明确可疑样本，不据此发布版本改善结论。评审页支持配对检索、分页、耗时差和调用栈差异筛选，保留未匹配帧和原算法依据。
- 真实生产应通过北京时间到Trace时钟映射应用工具提供的操作范围；本测试的整份采集单操作假设并未验证实际启动边界。报告未自动打开，原始Trace未修改或删除。

## 2026-10-11：next_info 调度策略证据补充

- 输入层保存 next_info 原文和缺失／未知格式屏障；Python 文本、原生二进制事件读取、C++ 文本解码及紧凑索引共用事实投影。只接受已适配的5/6项格式，四项或额外尾项不猜含义，不按项数猜内核。
- 共用 analysis 调查追加“CPU亲和限制下的调度等待”：一致策略快照夹住的半开区间内，必须同时证明目标 Runnable、全部允许CPU被其他线程占用、掩码外CPU空闲；使用区间交集和并集计算观测影响，沿用机制影响门槛及对比劣化门槛。第一条确定性根因、名称和统计口径不变。
- load、调度组、boost、SMT和控制组仅保留策略详情，不将策略存在冒充根因，不把关联等待当作可节省时间。当前不实现缺少CPU容量拓扑证据的“亲和限制导致算力不足”判定。
- 时序标记真实Runnable状态块，不虚构函数节点。CPU运行索引只构造一次，查询使用排序索引；报告详情按既有展示上限裁剪并披露截断。官方Trace Streamer数据库若未暴露next_info，不制造默认值、不重新解析整份Trace补值，该项调查跳过。
- 新增格式、缺失快照、门槛、半开窗口、原生紧凑索引与状态标记测试；通过共用取证和启动等待回归验证入口复用，不更新冻结输出基线。

## 2026-10-11：平台性能机制对话知识

- 对话通过 performance_knowledge 的有界检索组合公开机制、Trace验证方法和既有 KnowledgeRegistry 优化约束；不修改或另写根因检测规则，不序列化原始 Trace。
- 通用机制问题与指定报告问答分流，通用追问保留上下文，不因缺少任务而要求选任务。指定报告继续授权、摘要取证和引用校验，公开知识不冒充实测证据。
- 来源核对 AOSP 图形架构与同步框架、Perfetto FrameTimeline、OpenHarmony 常用Trace/FFRT、Linux ftrace 与安卓启动资料；区分商业实现、版本差异和 PerfSage 业务边界。
- 回归覆盖主题命中、平台过滤、预算、复用现有卡、追问、只读路由、真实模型请求载荷及报告事实/机制隔离；没有真实模型质量评测时不宣称已超过通用模型。

## 2026-10-11：控制台共享 Trace worker 配额

- 分离轻量输入数量投影与运行调度：worker_capacity 仅查询登记清单，不解析 Trace、不复制大型事实。取消分析任务数和项目／用户笼统互斥，保留版本所有权与授权、取消、租约检查。
- 新任务按请求上限、Trace／窗口数量、空闲全局配额和就绪队列公平份额分配；实际 workers 写入 projection 并传至引擎，原始用户请求不修改。恢复沿用已冻结的分配，存活旧进程仍计入预算。64 核默认全局16，显式配置优先。
- Codrax 可执行文件路径使用服务级跨进程文件锁，每个路径2槽；取消等待、异常与进程退出释放锁。不修改确定性根因、证据范围或解析缓存版本。
- 业务变化：旧超额请求不直接报 worker_capacity，而将 workers 视为请求上限；对应行为测试显式调整，不重生成冻结输出基线。验证共享16槽、同用户项目并行、退出补位、恢复预算、内存准入、引擎收到实际配置及端点锁释放。
- 边界：目前启动时分配、任务退出时释放，不对正在运行的引擎热调整 workers，也不在 Codrax 等待期间提前释放分析配额。

## 2026-10-10：独立会话式工作台助手

- 对话请求的忙碌状态收敛到单个会话，不再锁定左侧用户导航或新对话；异步回复存放在所属会话，返回时展示。附件上传复用 HTTP 鉴权/响应校验，增加真实字节进度；准备等待采用有界异步轮询，明确请求可通过既有参数验证生成草案，仍需确认才能提交。
- 停止等待仅停止前端等待，不宣称取消服务器已开始的准备/分析；上传中的文件完成接入后保留身份，不自动重发。回归覆盖请求挂起时的导航、新会话、输入保留与回复隔离，未改变 Trace 分析规则。

- 对话界面进一步提升为控制台默认首页，工作区导航及会话列表常驻左侧；仅调整页面组合和初始导航，不改变任务、数据及监控后端。

- 助手从浮窗改为独立会话页面，复用工作台上传、分析草案、幂等提交、任务操作、进度与报告接口。会话管理、附件接入、参数验证与操作确认分开；未改动分析规则、结论模板及预算。
- 附件仅向对话模型提供服务端查询的有限元数据，验证数据集身份和参数白名单。归档/加载加入已有操作组合点，任务管理及助手共用任务动作提交函数；不引入任意命令执行接口。
- 会话在页面内隔离对话历史、附件及明确选择的任务；提交操作锁定会话切换，草案变化需重新确认，退出登录清空页面状态。原始 Trace 不发送给对话模型，后台分析仍由既有引擎执行。
- 合成测试覆盖附件用途、重复发送不重复上传、会话切换、明确任务身份、未知附件拒绝，以及既有 UI 行为。未调用私人模型 API 或改动真实任务；完整自然语言理解仍依赖部署配置的模型。

## 2026-10-10 按用例执行完成完整分析再释放工作集

- 正式 vNext 引擎按 `test_case_name + test_case_execution_id` 完成一批目标及同身份基线的复制、解析、浅查、深查、逐帧匹配、根因和跨帧调查，再进入下一批。CLI 与控制台委托同一引擎；目录身份继续优先于宽泛的 scope 行，同名 Trace 的指标也不能越过明确的用例/执行身份。无精确身份的输入保留一个未分组工作集，不假设不同执行时间连续。
- 外部 Trace 复制到任务内 `case-inputs` 后才解析。复制校验原始导入身份/内容及复制期间属性，保留原 source_id、内容/不可变身份缓存键和外部证据链接；本地副本另用独立属性身份校验。既有 C++/官方 streamer 解析及公共根因规则不变，不新增根因模板。批次沿用已有预算配置，候选/验证范围现在以用例执行为边界，这是有意的业务调度变化；不将不同执行合并成时间序列。
- 已完成批次在 publication guard 内原子写 `case-checkpoints`，仅保存派生发现、统计输入、操作帧投影、匹配及历史调查结果，不序列化全量原始事实。查询工作线程退出后删除该批任务内 Trace、解析/官方数据库和可再建查询缓存；旧共享缓存布局不删除。取消或失败保留检查点；恢复核对分析指纹、批次身份、来源有效性及解析成功状态，跳过已完成批次。
- 最终总览、应用/用例视图及问题组复用原投影，从全部指标/发现重算，不合并 TOP 列表、不累加中位数或比例。跨帧时间规律保留执行内调查结果，版本共性使用完整发现汇总；保留每批比较契约用于审计。操作帧展示仍受 20000 条上限约束，不限制根因发现的保留。最终报告与结果发布成功后删除批次检查点及剩余过程数据，原始外部文件始终不删除。新分析指纹仅区分运行流水线，不变更解析/事实缓存版本。
- 新增轻量端到端回归验证两组两侧完整流水线、真实解析的 8 个丢帧指标/发现保留、中断后仅重跑未完成批次、外部文件字节不变、本地副本变更检测及显式统计合并。最后一轮相关回归 78 项通过、1 项因链接权限跳过；另行运行的旧解析池测试因其伪造来源缺少文件路径被既有导入过滤器排除，未修改冻结输出或放宽非 Trace 过滤。未运行用户 4000 份真实数据或宣称已达到两小时性能目标；未自动打开报告。

## 2026-10-10 无业务维度只取证丢帧

- 按用户要求，无用例/操作维度的正式Trace分析不再规划normal_frame_controls，不查询、不加载其旧缓存、不生成jank_control发现。业务维度检查包含输入指标scope和scope_catalog本地清单；有业务维度维持原控制组路径，正常基线匹配帧仍作为对比证据保留。不改变检测阈值、确定性根因、预算或现有缓存键。
- 给定丢帧窗口原流程不额外采样正常对照帧，保留解释窗口送显间隔必需的短帧/前序帧事实，不能因为单帧短就删除多帧证据。Trace扫描用于发现丢帧及完整调度状态仍必须执行；不宣称跳过文件读取或获得未经测试的提速倍数。
- 事实规划与丢帧识别34项轻量回归通过，新增规划不调用正常帧提取及真实合成文本Trace仅产生一个jank、忽略另一普通doFrame的端到端测试。未自动打开报告，未改启动流程或冻结基线。

## 2026-10-10 检测器零丢帧仍进入通用片段兜底

- 非external检测器已经给出唯一丢帧口径，零匹配不能再作为无标签片段输入。来源浅查缓存增加明确的unlabelled_fallback=False依赖，片段规划/取证不生成伪丢帧；保留external原无标签行为及全部原根因规则。结果保存所选jank_detection，零指标报告仍按丢帧报告保留帧页，jank总数不回退到generic总体账本。
- 从既有应用帧标记保留平台内应用清单，用于零丢帧应用的报告导航和零计数，不生成伪指标。无帧卡片显示“无丢帧”；筛选导致空列表仍保留原筛选提示，风格不变。
- 合成文本Trace端到端覆盖事件缺失及jank_frames=6，验证指标/发现/片段均空，帧页保留且总览/应用/帧数量为0；报告投影补充generic账本33不能当作丢帧数的测试。广泛回归另发现两项原Perfetto证据标记测试失败，使用HEAD报告适配代码在内存复测仍同样失败，未修改无关规则或冻结基线。

## 2026-10-10 任务列表进度列防重叠

- 状态列原宽108px且有左右32px内边距，进度容器却要求至少130px，导致越界覆盖Trace列。去除进度最小宽度，约束进度条宽度、长阶段名换行；状态列调整为180px，表格最小宽960px，窄屏沿用原横向滚动。保留表格、配色、任务逻辑和统计口径。
- Node前端行为回归补充CSS约束断言；未自动打开报告，未声称完成真实浏览器截图验证。

## 2026-10-10 深度全量验证开销与可观测性

- 确认 population validation 按整个任务内已支持机制的调度分支扩展候选，合并任务可能增加取证数量；当前进度在整份来源完成后更新，不能由停留阶段名认定死锁或解析慢。未缩小验证范围、减少预算或改变根因规则，以免用漏分析掩盖性能问题。
- 深度查询复用 lookup_many 已校验命中结果，仅向 run_many 发布缺失结果，避免命中项二次解压/校验；缓存键、缺失项租约和发布协议保持不变。增加逐来源 cache_lookup/fact_query/cache_publish/source_complete 日志及真实查询数、命中数、耗时，事件保留全阶段计数，不伪造帧级进度。
- 维护边界、Catalog、任务进度共13项轻量回归通过；覆盖结果顺序、对象复用、命中项不再重读、阶段日志顺序。未取得用户十几分钟任务的取证帧数及分阶段耗时，不能宣称该真实性能问题已解决；未自动打开报告。

## 2026-10-10 Catalog 事务入口锁冲突

- schema 初始化和 BEGIN IMMEDIATE 共用30秒拿锁预算，采用短 SQLite busy_timeout 加有界重试；支持驱动立即返回 BUSY/LOCKED 的情况。只重试幂等初始化和事务获取，迁移、业务事务体、提交均不重放，失败回滚并关闭连接。事务获取后恢复原30秒 busy_timeout；不修改分析规则、缓存版本、事务原子性或产物格式。
- 轻量回归5项通过：初始化冲突、非锁错误、BEGIN立即失败后重试、真实独立连接持锁释放、等待耗尽且不进入业务体。原业务体失败不重放的断言保留；未运行真实服务器大批量实验。

## 2026-10-10 官方 Linux 工具参数兼容

- 官方 Linux Trace Streamer 不支持 -tn，调用时仅 Windows 保留该参数；Linux/macOS 使用基础 Trace -e 数据库命令。parser_threads 不向非Windows工具传递，批量并发仍由现有 Trace workers 控制。不增加失败重试解析路径，不改变根因规则、数据语义或导出缓存版本。
- 导出命令测试覆盖 linux/win32/darwin，检查参数、原子发布及重复调用复用同一数据库。此为参数兼容测试，非 Linux 实机工具运行验证。

## 2026-10-10 官方调度状态按线程归一化

- 修正 TraceStreamerIndex.iter_state_records：SQLite 按 tid/ts/id 稳定分组排序，Python 流式保留单条待输出记录。重叠且状态/CPU相同取区间并集，冲突状态按先覆盖优先裁剪后续记录的重叠部分，完全包含的重复记录忽略；CPU不同不合并，相邻不重叠记录及真实空隙保留。不修改官方数据库记录、线程身份或原有半开查询范围。
- 此为重复统计的事实修复，不是根因规则改造：查询缓存语义升级到 trace-query/18，避免复用旧重叠事实；官方导出缓存版本不变，无需因此重新解析 SYS。无重叠输入的原始记录值保持，输出按线程有序；未更改冻结分析基线或前端。
- 轻量回归覆盖乱序、多线程、同状态并集、嵌套重复、冲突裁剪、CPU切换、相邻边界、空隙、非正时长、窗口边界及下游 StateIndex 统计；trace_streamer 与 compact_windows 共17项通过。未执行真实大批量性能实验，未自动打开报告。

## 2026-10-10 控制台任务进度与启动任务边界

- 任务列表/详情统一使用窄进度投影；引擎公开 task_progress 仅有界读取 events.jsonl 尾部 64KiB，调度器与资源采样一并持久化，不扫描大型 analysis.json。输入下载、校验及启动/窗口完成回调补充真实计数；校验更新限为每0.5秒或最终一项。无分母不伪造整任务百分比，恢复清理旧进度投影。
- 接入/分析已有独立执行槽，修正同项目/同账号互斥为同类执行槽互斥；版本占用检查按数据集交集而非任意版本任务，支持互补侧接入。保留版本容量、同数据集互斥、进程身份、取消/恢复及总资源限制，不声称无限并发接入。
- 启动任务前端隐藏并禁用故障识别选项，提交不携带 mode，后台剔除旧表单 mode，既有 worker 复用 Excel→启动窗口、非Excel→自动启动两种入口，不新建分析规则。启动 JSON 留作内部报告投影，列表过滤及直接产物链接均禁止用户获取；本地 CLI 产物不改变。
- 此次业务变更不修改根因名、统计口径、冻结分析基线及报告内容。仅修正对应接口预期及已过时的逐文件选择 UI 测试；未自动打开报告、未提交真实 Trace/工具/私人配置。

## 2026-10-09 版本提交改为后端管理完整清单

- 前端查询数量摘要，仅提交产品/版本、侧别和查询凭证，不接收或回传 candidate_ids。后端复用既有版本工具按版本查询完整分页清单并冻结登记；快照归属、过期、幂等重放、分析时下载及配额保持。旧文件选择请求保留兼容，不改变手动上传。内部工具协议不变，后端计算统计，不要求增加数据库统计接口。
- 清单查询移除累计500条和固定20页限制，单个工具响应仍最多500条，受现有超时、重复身份/游标和默认10000文件配额约束。没有修改解析、分析规则、缓存版本或冻结输出基线。
- 新增真实HTTP合成1201文件/三页测试，验证摘要无文件清单、版本提交无候选ID、后台完整冻结、无提前下载、幂等重放及跨版本查询拒绝。相关61项回归通过（43.62s），Node语法及git diff --check通过；真实内网数据库待用户验证，未自动打开报告。

## 2026-10-09 版本接入取消逐文件选择

最终相关轻量回归48 passed（13.00s），Node语法检查和git diff --check通过。

- 按用户要求，版本入口选择产品/版本后自动纳入已查询完整清单中的全部candidate IDs（包括Trace及原有辅助文件），取消逐文件checkbox，仅显示总文件数、Trace数与用例数摘要；目标、基线复用同一逻辑。保持查询快照、过期/切换保护、空清单拒绝、幂等登记及分析时延迟下载，不改后台下载/分析契约。手动上传和共享目录选择不变。
- Node VM行为测试验证无checkbox、所有ID提交、双侧、空结果和过期结果；Windows首次测试stdin采用默认GBK造成中文断言失败，明确UTF-8后重验，不修改分析冻结基线。未在真实内网工具上查询/下载，未自动打开报告。

## 2026-10-09 按用户要求恢复 systemd 唯一部署

最终相关轻量回归53 passed（11.82s），包含部署/更新/迁移及新包排除独立入口；git diff --check通过。新包 outputs/workbench-local/perfsage-linux-systemd-only.zip；真实Linux进程、权限、Nginx与网络仍待现场验证。

- 用户撤回独立运行方案，要求只保留原systemd方式。恢复 deploy/workbench-linux 的systemd安装/更新和旧系统布局迁移CLI；根start.py/update.py仅委托这套脚本。删除console.py、stop.py、console_runtime.py、legacy_entry.py、start_user.py及独立部署专项测试，Git历史可恢复；没有删除runtime、账号、Trace、私人配置或服务登记，不自动操作远端服务器。
- 恢复原项目内安装shell与专用perfsage服务账号、回环8765后端及Nginx外部端口。首次安装加入后端HTTP健康确认，避免is-active即打印成功；禁止Nginx外部端口8765与后端冲突。更新在健康成功后enable已归属当前项目的服务，补回此前独立模式可能取消的开机启动；保持任务保护、备份、未知服务不接管。已有独立runtime缺少服务登记或地址被改写时保守报错，不覆盖数据/私人配置假装恢复。
- 新发布包仅包含systemd部署入口、安装shell和服务/代理模板；部署文档只保留这一方式。分析引擎、报告模板、事实/缓存与预算不改，其他聊天未提交修改保留。历史记录中的独立部署方案为已撤回方案，不是当前使用指导。

## 2026-10-09 部署方式收敛为唯一 console 入口

最终轻量回归75 passed（13.20s），含发布包仅含统一部署入口的验证；git diff --check 通过。包 outputs/workbench-local/perfsage-linux-unified-console.zip。未声称完成真实Linux现场部署。

- 用户要求重新设计实现，不再保留多套可运行部署流程。唯一推荐入口 console.py setup/start/stop/status/update/doctor，根 start/update/stop 仅委托共用实现；旧 Python CLI 转交或明确退役，install.sh 明确退出不安装系统服务；新源码包不包含旧系统安装器、迁移器、Nginx/systemd模板。未删除既有数据、服务登记或私人配置，未修改分析规则/报告/缓存身份。
- 有意改变部署行为：setup 才创建venv并安装第三方依赖，每个准备子进程限600秒；start/update 离线探测依赖导入限30秒，缺依赖/超时明确退出，在停止既有服务前检查。启动不会因pip解析或网络无输出等待。解释器选择持久化，前台与后台复用同一服务argv；start --foreground 直接exec并显示日志，默认后台仍分离会话、记录PID启动身份和HTTP就绪检查，等待定期提示、失败显示有界日志末尾。status/doctor不需要获取生命周期写锁，权限错误明确说明须统一账号。
- 保留原账号、活动任务保护、完整备份及旧项目内路径复用；旧服务仅按实际进程归属安全过渡。停用系统自动开机启动，不伪称关终端存活等同开机自启。外部旧/opt /var数据不自动迁移。
- 本地模拟回归覆盖不自动安装、缺依赖不先停服、超时、前后台命令相同、账号复用、路径/PID保护和新包不含旧安装器。文档只保留一种部署方式，业务变化的部署测试明确更新，没有重生成分析冻结基线。Windows环境不能代替Linux现场依赖安装、真实进程/权限/防火墙验证；未启动真实分析、未打开报告。其他聊天已有未提交修改保留。

## 2026-10-09 项目内独立控制台生命周期

- 用户明确要求所有运行文件留在当前项目、简化 root 部署。新增根目录 start.py / update.py / stop.py，委托 deploy/workbench-linux/console_runtime.py；不安装新 systemd/Nginx，不创建 /etc runtime。源环境装配继续复用 source_runtime；地址生成提取 render.deployment_config，旧渲染器保持相同配置。不触碰分析策略、报告或缓存版本。
- 项目 runtime 保存地址/路径、依赖环境、日志、PID身份和备份；已有 data 或 user-mode/service 复用，不清空账号。多库或路径越界不猜测；操作锁防并发启动，/proc 启动身份及实际 argv 防误停/PID复用，更新先检查任务、正常停服、完整备份再重启，HTTP健康检查失败终止本次新进程。不自动恢复旧源码，也不强杀。旧80代理地址备份后切直接8765；原私有字段保留。
- 旧 systemd 仅在运行中的实际进程可证明属于当前项目 venv/workspace 时 stop/disable，不修改原 unit 文件。未知服务不操作；root与普通账号均支持，但执行账号必须保持一致，Codrax私人配置不迁移。机器重启需手动 start.py，不宣称无系统服务模式具备自动开机启动。
- Windows 模拟 Linux 进程、信号和 systemctl 的生命周期回归43 passed，加部署渲染/地址校验合计65 passed，涵盖重复启动、旧用户记录、越界、活动任务、备份失败、健康失败清理与旧服务归属；未在真实 Linux 上执行服务切换或验证防火墙/依赖安装，不以模拟测试代替现场验收。新增完整源码包包含根入口和保留的旧部署脚本，真实Trace与私人runtime不入包；不自动打开报告。

## 2026-10-09 不可变共享 Trace 快速身份

补充窗口/启动解析及解析中属性变化专项后，最终共享目录/输入组为 63 passed、1 skipped；与扩展组 43 passed 合计 106 项通过。`git diff --check` 通过。

按用户明确保证的“Trace 名称唯一、名称和内容发布后不会变化”约定，新接入的配置共享目录 Trace 不再执行准备、提交、引擎扫描和恢复阶段的全内容校验。source_identity 提供窄的身份构造/验证：配置挂载根及修订、完整路径、目标/基线和 dev/ino/size/mtime_ns/ctime_ns 组成 immutable_shared/1 身份，并在交接、首次解析前后及复用时检查属性。普通、窗口和启动委托共用入口；原解析事实和根因规则不变。格式识别仍读有界头部，首次解析仍读事件；启动定位等已有事件扫描没有声称全部合并为一次读取。

兼容：仅新发现清单中受配置 allowlist 管理的 Trace 使用快身份；上传、辅助文件、旧 CLI root 和旧清单保留原 SHA-256 规则，不静默迁移历史身份。新增 file_identity 为显式判别字段，兼容存储/缓存接口的 sha256 字段在该模式保存来源身份键而非内容摘要；不同路径、目标/基线及根修订不会混用缓存。相同大小且伪装全部文件属性的内容修改不被检测，依赖用户已确认的不可变约定。文件属性变化、取消、授权与路径边界仍阻止不正确交接；未调整配额、根因顺序或冻结基线。

验证：共享目录/输入回归 61 passed、1 skipped（符号链接权限）；窗口任务/启动/调度/操作报告扩展 43 passed；快速身份专项最终 4 passed。专项在共享准备、工作台交接、任务冻结、导入、解析、重复执行、窗口及启动缓存路径禁止 Trace 的完整 checksum 调用，覆盖路径/目标基线隔离、文件变化、解析中变化和热缓存。前两项首次回归失败是旧 CLI 根被意外应用新约定；收紧为配置共享目录后旧行为测试通过，未改旧断言或冻结基线。未在目标 Linux 或数百 GiB 共享数据上测量收益，未宣称规模验收完成。部署说明见 deploy/workbench-linux/README.md，共享数据须重新接入，旧清单继续原验证。

## 2026-10-09 root/systemd 一键更新登记兼容

update.py 在原注册检查组合点增加相同项目服务副本的自动登记修复：系统 unit 内容必须与当前 runtime unit 一致，ExecStart 必须使用本项目 venv、workspace 与 deployment，且无活动/排队任务。原 unit 备份至 runtime/build/registration-backups，原子替换为项目内 unit 链接；既有登记直接复用。其他项目、路径迁移、差异配置及旧布局不猜测、不接管。继续委托原停服/备份/依赖/启动/健康流程，账号、Trace、私人 Codrax 配置和根因算法不变。root 用户不切换到 start_user 模式。

轻量更新测试验证修复委托、原文件备份、已登记幂等、不同服务/错误 workspace/活动任务/缺失服务拒绝，以及原更新失败保持停服的约定。当前宿主 Windows 不执行真实 Linux systemd 或链接替换，现场生命周期仍须验收。

## 2026-10-09 导入扫描分侧进度

新增窄职责 ScanProgress：目标/基线分别展示已扫描/总数、失败或不支持数、活动文件和耗时。输出到 stderr 并刷新，不依赖 --verbose；扫描未完成时每 10 秒发送心跳，完成事件按约 2 秒节流且每侧完成必报。计数在实际工作线程检查结束时更新，不受 pool.map 的输入顺序等待影响；活动文件最多展示每侧 3 个。正常/异常退出均停止心跳线程。文件摘要、格式检测、扫描并发、返回顺序、去重身份、解析缓存及分析规则不改。

轻量回归覆盖目标/基线独立计数、失败计数、无完成文件时心跳、异常退出释放、并发后返回顺序和摘要保持；不重跑真实 4000 份 Trace。本修改不会注入已启动的旧进程，更新后新任务生效。

## 2026-10-09 大批量任务整体时限

针对数千 Trace 的两组目标/两组基线比较，工作台默认整体 wall-time 从 3600 秒改为无整体截止；显式正整数 task_timeout_seconds 仍优先，不覆盖部署文件已有设置。省略该项启用新默认，部署配置继续拒绝 0/null 覆盖。单次模型/工具/下载请求超时、分析取证预算、内存与磁盘/输出上限、取消和恢复流程不变。整体超时触发时沿用 resource_limit 错误码，附加 wall_time 分类及观测秒数/配置期限，前端展示原因。

内存、调度和部署回归 59 passed，包含模拟运行 100000 秒无默认取消、显式 3600 秒取消及诊断、既有资源超限与恢复测试；不以模拟时间代替 4000 份 Trace 真实吞吐验收。未访问目标 Linux，仍需更新安装并重启，若旧配置写入一小时须由用户移除或调整。未变更根因规则、输出基线和缓存版本。

## 2026-10-09 工作台内存预算适配主机规模

移除未配置时固定 2 GiB 的分析进程树合计 RSS 上限。运行组合入口共用 runtime_limits，在服务启动时取主机 available 与 Linux 标准 cgroup v1/v2 当前及父组剩余额度的较小值，再取 70% 作为本次运行固定预算；已有显式正整数 max_tree_rss_bytes 优先，配置未被改写。输入接入、HTTP 配额和调度装配使用同一默认解析函数，不改变根因、取证预算、缓存版本和冻结基线。调度仍对所有活动进程树合计检查；Windows 内核 Job 的单树上限复用同一预算。

调度触发内存超限时保留 resource_limit 兼容错误码，额外保存触发时的合计 RSS、预算与 memory 分类，任务详情展示该诊断。时间与磁盘/输出限制保持独立，不能把内存默认修正解释为大目录接入或所有大 Trace 分析已验证。24 项内存与调度回归通过，覆盖大内存主机、v1/v2、父组限制、无限额度、缺失 cgroup、显式配置、取消及进程树退出；前端 JS 语法检查通过。未访问 Linux 部署机器，真实 systemd/容器限制与几百 GiB 主机实测仍待验证。旧配置若显式写入 2147483648，须由用户移除或修改并重启，不能静默覆盖用户预算。

扩展接入、HTTP、部署、共享目录及页面回归：138 passed、1 skipped、1 failed（test_product_version_choices_and_radar_label 的版本接入旧文案断言；本次未修改 index.html，也未修改该断言）。合计本次相关检查 162 passed，保留这项失败与跳过，不声称全仓回归通过。

## 2026-10-09 Codrax 启动参数收敛

按用户既有配置接入方式，删除普通账号和 systemd 启动脚本的 --codrax 参数及普通账号固定 cwd 参数。启动不要求或复制工具二进制、不执行工具 --help；仅传部署配置给源码服务，沿用已有 codrax.executables 配置登记与校验。配置、账号和历史保留，首次未配置工具仍可访问控制台，分析是否可执行由现有服务契约判断。53 项部署相关回归通过，覆盖不带工具参数启动、已有配置原样保留及重复启动；命令文档与源码 ZIP 同步更新。

## 2026-10-09 控制台直接源码运行

按用户要求，有意改变部署运行方式：普通账号、systemd、旧布局迁移共用 source_runtime 的窄装配函数，以固定虚拟环境 Python、绝对 PYTHONPATH 和模块入口运行项目源码。基础及 workbench 第三方依赖从 pyproject.toml 提取并记录指纹，首次切换或依赖变化时安装；日常源码更新不构建或安装 PerfSage 包。保留原服务启动参数、数据、账号和工具配置；systemd 更新检查任务、正常停服、完整备份、保存旧 unit、按需更新依赖、重载并健康检查。停服前错误不再附带误导性的“服务保持停止”提示。

普通账号新增 --update，核对已记录进程身份、等待正常退出、备份并重新后台启动；缺少记录时拒绝猜测进程，要求先明确停止原前台/systemd 实例。启动前已记录服务仍活动时不修改依赖。发布 ZIP 直接携带源码、模板、静态资源和原生源码，不包含 runtime、真实 Trace 或私人配置；wheel 为可选发行附件，不是运行前提。常用命令文档同步更新。

53 项部署相关回归通过，覆盖实际父子 Python 进程源码导入、依赖指纹未变跳过安装、失败不写成功指纹、服务参数保留、活动任务与备份失败拦截、旧数据迁移顺序和健康检查失败停服。Windows 本机验证，不代表真实 Linux/systemd 生命周期已现场验收；未重跑真实 Trace、未修改分析规则、预算、缓存版本或冻结基线。

## 2026-10-09 操作分析时序图接通

重点发现补齐：统一操作图页面接管后原 progressiveOperationPanel 会被跳过，首版未在操作卡片补回发现内容。现将已有 frame.items 的显示结论按应用、用例、操作序号及名称精确归属，在该操作所有执行图上方汇总；沿用原始结论名称和顺序，按 observation_id 去重，显示目标观测数、涉及执行数及代表证据。仅对已有确定性 supported 机制标注已取证问题，其他结论及模型候选保留待确认，不混入确认统计。没有帧结论的操作明确说明不能判断正常。19 项相关回归通过，覆盖跨操作隔离、重复观测、多个执行、候选和文本转义；当前合成报告重渲染，原分析 JSON 和统计不变。

用户确认操作页应统一查看多次执行：取消执行下拉切换，同一操作卡片下按执行 ID 纵向展示全部采集时序图，所有概览默认可见。应用、用例筛选继续保留；异常区间细节可单独展开，各 Trace 时间轴独立，不改变根因或影响统计。回归断言同一操作只有一个卡片、多执行图均无 hidden，并保留各执行目录标题。

展示复核修正：首版把所有采集时序图放进默认关闭的 details，导致页面初始只有文字，同时缺少 frame-timeline 样式容器且重复创建目录布局。现恢复既有容器样式，默认直接展示选中执行的全部采集图，使用执行下拉框切换其他记录；应用、用例筛选复用现有报告前端，目录只由外层工作台创建。18 项 Python 图表回归及 Node 交互验证通过，覆盖默认可见、执行切换、鼠标/键盘异常区间选择和重复挂载。当前合成报告已直接重新渲染，分析数据不变；尚未完成真实浏览器视觉验收。

vnext 分析已有操作范围，但报告字段投影缺少 test_case_name / operation_index 别名，并且未接通既有 operation_timeline 图表。新增 operation_report 只从已解析事实提取紧凑帧记录，复用 local_tools 的范围关联和既有时序图渲染，不追加事实查询、不复制根因规则。报告按用例、操作、执行及 source_id 分开展示采集，重复文件名不合并；不同 Trace 不强行逐帧配对。包含完整正常帧及已关联故障帧，非帧耗时模式缺少故障关联时保留未确认；缺少操作范围、来源关联、时间锚点或超出 20,000 条展示上限时不声称完整覆盖。图表提供操作目录、帧耗时概览和目标异常区间放大。

这是报告展示补齐：原始第一条根因、名称、顺序、影响统计、取证预算和缓存版本不变。旧 analysis.json 不含新增展示字段时，单独重渲染无法还原未输出的正常帧；应复用解析事实补齐展示字段或重新分析。本次 100 目标 / 100 基线合成样例复用保留的输入事实，核对内容 SHA 后补齐 600 条帧记录（目标、基线各 300 条；各 50 条关联故障），没有重做根因分析；原 analysis.json 保留，原 HTML 留存 report-before-operation-timeline.html。新增报告位于 outputs/v100sim-20261009/v100/operation-report.html，原正在查看的报告 HTML 同步更新展示。

验证命令：`PYTHONPATH=src python -m pytest tests/test_vnext_operation_report.py tests/test_operation_timeline.py tests/test_vnext_local_tools.py tests/test_vnext_jank_detection.py -q`，41 passed。覆盖实际 create_run / analyze_run / render 链路、正常与异常帧、多采集隔离、未知状态、展示上限和字段别名。扩展回归出现报告问题：冻结报告摘要不一致（恢复本次修改前的 _scope 后仍失败，未更新冻结基线），以及截断函数证据、Java 锁证据重复、旧报告文案断言等 5 项失败；这 5 项未全部逐项完成变更前对照，不以本次小范围通过代替全仓通过。浏览器交互验收尚未完成；合成输入缺少部分 wakeup 事件，图表存在不代表调度取证完整。

## 2026-10-08 安卓启动首帧绘制完成兜底

有意补齐业务边界：应用关联 PresentFence、应用所属 swapBuffers 优先；均缺失时，以同应用 RenderThread 的完整 DrawFrame/DrawFrames 结束为首帧绘制完成，缺少该证据再用主线程完整 draw/performDraw 结束。不把空 doFrame、measure/layout、计数器、异步/未闭合块或其他进程绘制当作首帧完成。边界保留原始事件、线程、起止时间和来源，报告注明“首帧绘制完成”，不声称送显。响应缺失时只展示自启动开始至绘制完成的实测耗时，不伪造响应阶段。

直接 Trace 与 Excel 共用边界解析；自动入口缺少 QueuedBuffer 时复用已有事实启动定位器，解析事实传递给后续分析，不重复解析。补上绘制边界后清除此前仅用于调查的自动结束代理，Excel 用户指定结束不变。启动决策身份增加 owned-draw-completion/1，避免恢复旧的缺失首帧结果；原始 Trace 解析缓存、根因规则、冻结基线和预算不改。轻量验证直接/Excel 真实格式合成 Trace、线程归属、缺失/错误绘制证据、送显优先和恢复规则；未重新运行数百 MB 的真实数据全量分析。

## 2026-10-08 核心调度状态补充分析

有意收紧频繁切换的业务判定：只有状态时长占观察范围至少 10% 才触发额外等待状态调查，次数仍用于查找进入等待的原因，不单凭次数输出独立根因。报告补充状态结论也使用该占比下限，避免旧分析数据继续展示 2% 等次要等待。原始第一条根因和统计口径保持不变；已有 TOP1/TOP2/TOP3 选择规则不改。查询规划、分析及报告解释共用 state_mix 的判定，普通帧、窗口和启动使用同一规则。调查版本升级为 36，保留原解析缓存和查询缓存版本；未更新冻结基线。

92 项相关回归通过，新增覆盖 2%、9%、10% 的频繁 Runnable、查询规划及旧调查结果投影；已有显著等待、重复锁和独立内核锁行为保持。

## 2026-10-08 帧缩略图线程筛选修正

154049240 的持锁线程未进入现有图表时，旧投影跳过线程筛选，留下同区间活动的无关线程；另外主线程 measure 证据被添加到首个 slice 泳道 RenderThread。函数证据现按主线程 ID 定位，即使没有可绘制的持锁箭头也执行筛选，保留主线程、已标记根因证据及与之连接的已观测证据路径。未取得持锁泳道时不虚构调度状态或箭头。

37 项 Python 相关回归及前端缩略图行为测试通过，覆盖缺失 owner 泳道、证据路径中间线程、无关独立路径和线程顺序。真实报告投影确认该帧从 8 个线程收敛为主线程，所有帧的分析结论列表及总览统计保持一致。仅调整报告投影，不改变取证范围、预算、缓存版本或冻结输出基线。

## 2026-10-08 启动未确认范围展示与阻塞函数核对

最终验证：启动专项 70 passed，前端交互测试通过；4 份真实 Trace 各识别 1 次启动，分析均成功。新报告 outputs/startup-boundary-review-20261008/report.html 中两次 QQ 音乐响应分别为 65.101ms、55.999ms（桌面所属 swapBuffers 兜底），响应后到应用首帧分别为 610.038ms、467.104ms。相册与高德保持关联的 PresentFence 边界；draw 被 RenderThread 阻塞的真实结论已输出具体函数，本批无“主线程函数”结论。四份输入均没有完成点位或给定结束时间，仍保留未观测。额外修正已裁剪 Trace 图但执行流程仍带两秒旧尾段的展示漏裁剪：仅报告投影按同一 startup_display_end 截止，原始事实和根因取证范围不改。新报告内的流程终点均不超出图表终点，未覆盖旧报告。

额外兼容回归结果：34 passed、1 failed（鸿蒙旧中文标签断言），以及 21 passed、3 failed（summary 旧浅层等待样例）；对应 HEAD 模块复跑同样失败。上述失败不因本次展示调整而重新生成冻结基线，未修改旧断言。

启动阶段仅以已关联的桌面送显、应用送显和外部/已观测完成边界命名；缺失相邻边界时，以启动后的实际相对范围 xxxms～xxxms 展示同一连续区间，不虚构阶段切点，不把应用首帧提交当作内容加载完成。共享 startup_milestones 为图表提供完整范围投影；执行流程合并相邻、同组的未确认块，保留 work_segments、根因及渲染证据，报告显示范围而非“阶段边界未确认”。普通帧模板与统计口径不变，交互继续按原时间交集关联问题。

旧 rv1005 报告中的 draw 被 RenderThread 阻塞结论缺少 blocked_function；当前共享 Sleep 规则已修复子调用在 Sleep 外导致父调用被排除的问题，本批新增启动端 draw/prepare/cleanup 回归核对，不另写启动 Sleep 根因。真实 Trace 再分析使用新的输出目录，不覆盖旧结果；解析缓存只复用事实，不复用旧启动决策。完成时间没有可靠点位且未提供时间窗时仍保留未观测，不填造完成值。不自动打开报告，不重新生成冻结基线。

本批启动分析、送显关联、共享等待及报告结果轻量回归 69 passed，前端 Trace 图与阶段交互测试通过；既有环境告警为 numexpr/pandas 版本问题。

## 2026-10-05 启动完整调用取证与阶段关联

按本次业务要求，启动根因先按完整调用取证，再关联到相交的执行流程和启动阶段。新增 startup_observations 仅负责完整调用选择、调度贡献累计及阶段投影；根因仍委托 src/perfsage/analysis 共用规则，不复制确定性分支。调度切换及阶段边界不再切割查询，预算仍为每次启动最多 32 个查询，缓存身份及规则优先级不变。这是明确的业务取证范围调整，不是声称输出等价的结构重构。

跨阶段根因保留同一 cause_id、完整证据范围和总影响时长，统计和报告详情去重；阶段投影单独保留交集时长。局部图保留根因完整范围，绑定规则识别的具体函数和阻塞线程函数。没有重新生成冻结输出基线。专项验证包含 200 个调度片段归并为一次查询、跨阶段同一根因、半开边界、独立调用及输入不变性。

本次检视依据当前 Python 源码、入口与分析回归，不是对整个项目发放 Clean Code
合格结论。本次范围内已确认的混合职责和入口重复维护风险已完成结构治理；
仍较长的纯规则、契约校验和展示模板，不仅因长度继续拆分类或创建框架。

SOLID 是整个项目的长期开发约束，适用于已有代码和后续变更，见根目录
`AGENTS.md`。下面的改造记录只说明已经实施、验证的部分，不代表整个项目已
满足全部原则。不能把 SOLID 等同于使用类、创建接口或缩短函数。

## 已实施的结构改造

| 问题 | 改造与设计模式 | 防止漏改的方式 |
| --- | --- | --- |
| CLI 主函数同时处理十八种命令、接入和输出 | Command 模式：命令注册表和独立处理器；依赖注入 `CommandContext` | 新命令必须有注册处理器，未知命令明确失败；测试检查注册表与 CLI 完整对应 |
| 多入口调用调度引擎的私有配置函数 | Facade：公共 `configuration.load_configuration` | 合并、路径来源和读取只维护一处；旧私有函数只保留兼容委托 |
| 准备、预检和展示各读一次配置 | 一次入口配置快照传给后续操作 | 同一入口使用相同值，避免重复 IO 和运行中编辑引起的不一致；每次运行仍重新加载 |
| 参数构建、规范化和执行混合 | 分离 parser、输入规范化、上下文创建、命令执行 | `main` 从二百零三行减到十四行；命令处理器可直接注入替身测试 |
| 窗口诊断展示掺在执行代码中 | 纯投影函数 `window_command_result` | 接入诊断格式独立测试，处理器不复制结果构造规则 |
| 核心运行函数混合解析、事实选择、深层取证、根因、验证、落盘 | Pipeline：六个独立阶段，显式 `AnalysisContext` 和阶段结果模型 | 阶段只传递后续需要的事实；故障、取消、重试和恢复可在边界独立验证 |
| 事实查询混合批量测量、证据策略、扩展场景和报告事实投影 | 公共 Facade + 有序收集器组合；`IntervalQuery`、`EvidenceCollector` 窄接口 | 新证据通过组合接入；查询后端和收集器可以替换，半开区间、预算、顺序及完整结果有行为回归 |
| 运行上下文直接声明具体 Catalog 实现 | `RunCatalog` 只包含阶段记录、历史关联和分组保存能力 | 阶段不依赖 SQLite API；替换为非继承的存储实现可通过持久化顺序测试 |
| 窗口主函数混合范围、查询、决策、主次排序、体验分类和图示 | 显式窗口阶段；加载、查询、分析、图示、物理范围读取的窄接口；独立投影模块 | 范围选择不查询或推断；候选排序不拼图；展示不解析、查询或调用根因规则；接口替换保持原有完整输出 |

共用根因规则继续维护在 `analysis`，本轮不改变其结论选择、标签、优先级语义、
阈值、时间覆盖、第一条统计根因或缓存版本。配置对象保持新建，没有引入跨运行
可变单例或全局配置缓存。预检和解析的职责边界保持原样。

## 本次高风险位置的收尾状态

| 优先级 | 位置与现状 | 合适的下一步 |
| --- | --- | --- |
| 已完成本次治理 | `vnext.engine` 的准备、深层取证、根因调查、验证、继续运行与发布已分开 | 代表/基线计划、缓存 miss 批次、分轮扩展及 IO 接入分别编排；不把新根因重新放回调度器 |
| 已完成本次治理 | `trace_pipeline_vnext.query_snapshot` 的测量、证据收集、帧关联、compact 覆盖和前沿查询已分开 | 新事实族在有序组合点接入；半开区间、profile、缓存和预算由既有契约约束 |
| 已完成本次治理 | `window_analysis` 的范围、取证、排序和图示已分开；HTML 是展示适配 | 模板保持原有输出，不因字符串较长引入业务策略；公共查询和根因不能复制回窗口 |
| 已完成本次治理 | `legacy_report_adapter` 的结论、图示、分组、现象、统计和页面组装已分开 | 补充解释在组合处装配；第一条根因和统计不由展示层重算；冻结 payload/HTML 约束维护 |
| 已完成本次治理 | `analysis.rules` 的状态策略、依赖、IO、Running、网络补充和结果投影已分开 | 共用规则维护一处；普通、Fence、启动和操作入口不能另建规则分支 |
| 已完成本次治理 | `solution_mining` 和 `unified_case_analysis` 的长调度已拆分为明确阶段 | 输入/事实、来源检索、重试、并发归并、验证和报告分别维护；纯专家规则和校验仍保持原逻辑 |
| 已完成本次治理 | Provider 导入已隔离到 `provider_loading`，本地与进程入口复用 | 保留延迟 sibling import 所需的路径/模块生命周期；不缓存 provider 实例或引入全局服务容器 |

函数长度是定位混合职责的线索，不是单独判定代码质量的标准。模式只在职责、
变化方向和测试边界明确时引入，不为每个条件建类，不构建通用工作流框架。
配置和命令分发的重构也不能证明所有分析路径的可靠性已经完整验证。

## 运行 Pipeline 的边界与验证

`vnext.run_pipeline` 仅定义上下文和阶段结果；阶段函数目前仍在 `engine`，
保持已有调用者和测试替身的依赖入口，避免引入循环导入或动态服务定位器。
执行顺序是解析、准备事实、提取证据、调查根因、验证并构造结果、落盘。
窗口和启动仍通过公共 `analysis.pipeline` 使用同一套根因规则，不复制普通运行的规则。

上下文和结果容器禁止字段重新绑定，内部字典和列表沿用现有可变事实协议，
不代表深度不可变。阶段之间传引用，不复制或序列化大型 Trace；缓存身份、
查询版本、调查版本、预算和取消检查的位置保持不变。本轮没有性能提速声明。

使用修改前保存的运行函数，在同一真实 Trace 运行和相同的热缓存条件下，对照
五个阶段结果及最终完整分析对象，均一致；仅排除运行耗时 `elapsed_ms`。
验证记录位于本地忽略目录 `outputs/run-pipeline-refactor/equivalence.json`，
不将真实 Trace 或原始运行函数副本加入项目。

`test_run_pipeline.py` 覆盖每个阶段故障的持久化与显式恢复、阶段之间取消、
成功恢复跳过全部分析阶段、解析池故障只重试未完成内容及共享内容别名的顺序。
报告生成失败时，已完成分析文件保留，显式恢复补生成报告；这是原有恢复行为，
本轮不将落盘改成新的事务协议。已有完整输出冻结基线保持不变。

## 项目级 SOLID 检视与事实查询改造

| 原则 | 已建立的边界和验证 | 后续维护要求 |
| --- | --- | --- |
| 单一职责 | 接入、运行阶段、事实收集、公共决策和报告投影分开；每个证据收集器负责一个事实族 | 不把新的业务决策塞回调度器；旧图示标记及阶段内部的长函数仍需治理 |
| 开闭原则 | 有序收集器组合允许追加证据；测试追加收集器后原有事实完全保留 | 修改组合入口即可扩展，新根因仍在公共分析层实现；返回契约变化应显式审查 |
| 里氏替换 | 无继承的 interval operator、收集器与 Catalog 替身经过行为验证 | 实现必须保持时间覆盖、顺序、预算、取消、失败及恢复契约，不能增强输入前置要求或削弱事实完整性 |
| 接口隔离 | `IntervalQuery` 仅有批量 query；`EvidenceCollector` 接收当前窗口与证据容器；`RunCatalog` 不暴露 SQLite 能力 | 新组件只要求实际使用的能力，避免大服务容器和无关跨层依赖 |
| 依赖倒置 | 批量测量和帧证据使用注入的 interval 查询能力；运行阶段使用 Catalog 契约 | 后端在组合边界装配；旧命令的字符串操作映射、部分阶段内部创建具体缓存仍需进一步明确边界 |

`fact_query` 只定义边界模型和协议，不导入 `trace_pipeline_vnext`、引擎、
报告或具体 interval 后端，避免依赖反向穿透和循环导入。收集器实现及装配
目前仍留在 `trace_pipeline_vnext`，保留已有公共函数及测试替身入口。
优先级、频率、IO、Binder、CPU 活动、线程身份、网络、场景和帧关联分别收集。
Runnable 供给依赖先前的优先级与频率事实，帧关联依赖 Sleep 证据；组合顺序
显式保留，这不是可随意排序的插件链。协议不意味着内层事实字典已经是完整
强类型领域模型，也没有引入外部插件配置或全局跨批次 operator 缓存。

`test_fact_query_contracts.py` 对照修改前查询函数冻结的完整结果摘要：覆盖
两种 interval 后端、所有既有调查 profile、浅层和未知 profile、跨线程与
重叠窗口、IO 文件身份、帧及 RenderThread 关联、频率与 Runnable 供给等事实。
还覆盖追加收集器保持已有结果、替换 interval 实现保持批量复用、非法批次
在 interval 工作开始前失败。原有 hydration、恢复前沿、递归场景预算和
普通/窗口/启动回归继续验证公共查询入口。

两份真实 Trace 的四十二个查询完整结果与修改前一致；完整分析业务字段及
报告投影也一致。运行耗时和缓存测量属于运行元数据，业务比较排除它们；
逐查询结果的比较不排除任何字段。记录在本地忽略目录
`outputs/fact-query-refactor/equivalence.json`，真实 Trace 不进入版本控制。

## 窗口阶段与展示边界

`window_pipeline` 定义输入和阶段结果及窄接口，不依赖解析器、查询实现、
引擎或报告。`window_analysis._analyze_one_trace` 是组合入口，按既有顺序
执行加载、范围校验、候选选择、公共事实查询及公共根因分析、主次排序、
分组、连续区间取证、体验分类和结果投影。

`window_projection` 负责候选详情、已排序线程的图示合并和最终窗口契约。
它不解析 Trace、不查询事实、不调用根因推断；接收现有结论和证据来投影。
候选排序只决定主次与线程互动事实，图示合并在排序之后由组合入口明确调用。
`_interval_trace_chart` 当前仍是证据图示适配器，其查询能力已显式注入，
后续可以继续拆收集与绘图职责。原有 HTML 生成与旧报告适配尚未完全治理。

默认解析继续使用同一个 `_parse_source`，私有兼容入口隔离在加载适配器，
没有复制解析实现。每份 Trace 只加载一次；鸿蒙物理时间范围只在原有触发
条件下读取一次，并保留给后续窗口。各阶段借用既有事实引用，排序更新
`frame_decision`、详情顺序及图示字典的行为保留，不声称深度不可变。
接口替换仅以 `None` 选择默认实现，合法但布尔值为假的 callable 仍能使用。
本轮不新增用户命令参数、配置项、外部插件框架或缓存版本。

`test_window_pipeline.py` 对照修改前窗口函数冻结十种完整输出，包括长帧、
短帧、帧间编解码、Fence、触摸、无帧、越界、启动和多窗口顺序；基线不可
因重构失败而重建。它还验证加载复用、越界前置短路、物理范围回退复用、
查询/根因/图示能力替换，以及范围、排序、展示的依赖边界。已有窗口回归
继续固定向前三帧取证、帧号送显关联、全短帧不进入单帧分析和红框规则。

两份真实 Trace 同时按 Fence 和启动模式验证，共十六个窗口：完整窗口
结果及 Fence 报告 payload 与修改前一致，比较不排除字段。记录位于
`outputs/window-pipeline-refactor/equivalence.json`，真实 Trace 保留在本地。

## 旧报告投影与统计边界

`legacy_report_adapter.adapt` 保留公共入口，按顺序装配补充解释、逐帧结论与
图示、验证组、总览根因、跨帧现象、应用统计、归因覆盖和最终页面。
原有私有辅助函数及其调用入口继续保留，避免破坏窗口及已有测试替身。
投影阶段只接收已经分析的事实和结论，不解析 Trace、不查询新事实、不调用
根因决策。补充解释仍共用 `analysis.pipeline.frame_mechanism_results`，在组合
入口通过 `FrameExplanationSource` 的单一调用能力装配，可替换而不引入继承。

`report_models` 只定义阶段结果和解释来源协议，不依赖分析、后端、存储或
CLI。`GroupCases`、`FrameCauseSummary`、`ReportAccounting` 和 `ReportTotals`
表达不同的报告职责，借用既有列表；冻结字段不表示深度不可变，也不复制
大型 Trace。默认来源按 `None` 选择，布尔值为假的合法 callable 同样可用。
没有新增用户入参或配置，没有更改缓存版本或原始第一条根因。

总览根因继续按帧页面实际显示的支持结论去重计数，不按分组推算影响量；
应用指标仍保留原有指标优先、按观测去重的回退；待确认组、跨帧现象去重、
基线未覆盖说明和体验分类替换顺序保持不变。报告组装只把这些结果映射到
已有页面，匹配数量只计算一次。图示继续保留窗口证据优先及补充标记顺序。

`test_report_adapter_contracts.py` 使用修改前冻结的十一种完整 payload 摘要，
覆盖单数据、对比、启动、混合指标、正式/暂定组、待确认组、指标回退、
现象去重及两种平台的编解码图示；并验证输入不被修改、解释来源可替换、
投影阶段及模型的依赖边界。冻结摘要不得因回归失败而重新生成。
三个真实运行的完整 payload 及生成的 HTML 均与保存的修改前适配器一致，
比较不排除任何字段；记录在本地 `outputs/report-adapter-refactor/equivalence.json`。
三个运行包含同一真实采集数据的重复运行，不代表三份独立 Trace。
相关回归通过三百七十七项；这不是全项目无既有失败的声明。

## 公共根因状态策略

`analysis.rules.analyze_observation` 继续是普通帧、Fence 窗口及启动等待的
同一实现。线程约束、生命周期和缺少调度事实的前置短路，以及按正向状态
增量或主要状态选择分支的顺序保留。五种状态使用同一 `StateAnalyzer`
调用契约，由不可变的固定策略元组组合；不是外部配置插件或可变服务注册表。
`StateEvidence` 借用原有事实和策略参数，`StateDecision` 表达该分支结果，
模型不依赖解析器、查询、报告、引擎或存储，不重新封装每条原始 Trace 事件。

Running 策略仍按供给、中断、独占函数负载的顺序判定。Sleep 仍先检查 Java
锁竞争，再递归调用公共入口分析已归因的阻塞线程；递归排除自身 Sleep，
只对阻塞线程移除 allowed_thread_ids 约束，其他约束保留。Runnable 优先级、
D caller 区间合并及 IO 文件权重分摊保持原有口径，没有扩大取证范围。
网络解释在既有第一条之后追加，优化建议只针对支持的第一条函数负载根因，
决策记录单独投影。INVESTIGATION_VERSION 和缓存版本不变。

`test_state_decision_contracts.py` 从保存的修改前规则冻结二十四种完整输出，
覆盖供给/中断/函数优先顺序、配对增量、函数最低贡献、优先级和频率、Sleep
依赖/Java 锁/嵌套机制约束、D 重叠及 IO 共用区间分摊、各前置短路。还验证
输入不被修改、无继承且布尔值为假的策略可替换、短路不进入状态策略和模型
依赖边界；原有九十一种公共输出冻结基线继续验证跨入口共享行为。

两份真实 Trace 的九十三个已有观测分别用保存的修改前规则与新规则重新
计算，完整返回值一致；更新这些结论后的报告 payload 和 HTML 也一致，
比较不排除字段。真实观测覆盖 Running、Runnable、Sleep 和 D，IO 依靠冻结
案例及已有回归验证，不能声称真实数据已经覆盖所有机制。记录位于本地
`outputs/state-decision-refactor/equivalence.json`。相关回归三百八十五项通过，
不代表已修复全项目已有失败；原有 Runnable 零增量异常不在本轮结构重构中
改变，应作为独立的行为修复处理。Sleep 依赖内部仍有多项职责，后续继续治理。

## Sleep 依赖及 IO 分摊边界

Sleep 策略保持 Java 锁竞争优先，随后通过 `_analyze_sleep_blocker` 准备已归因
阻塞线程的执行事实并递归。它仅要求 `ObservationAnalyzer` 的单一分析调用
能力；在公共状态策略中装配同一 `analyze_observation`，不访问解析器、查询、
存储或报告。`BlockerEvidence` 借用函数等大数组，仅浅拷贝结果和状态字典，
排除阻塞线程自身 Sleep；只移除 allowed_thread_ids，其他约束及策略参数保留。
选择第一个 supported 嵌套结论，否则保留原始候选顺序。

`_classify_blocker_priority` 单独解释已确定依赖的 Runnable 和相对优先级。
优先级数值方向、已知优先级时长选择、缺失方向/值的诊断文字保持不变，
继续共用 `priority.runnable_dependency_cause`，不新增同 CPU 抢占门槛。
`_build_sleep_detail` 只构建事实完整度、排除时长、优先级比较及原因详情，
不选择另一个根因。阶段结果使用 `BlockerClassification`；主状态策略只组合
这些结果，支持和未支持路径继续使用原有结论名称及统计入口。

IO 拆成 `_prepare_io_allocation`、`_allocate_io_impact`、`_rank_io_files`。
整理阶段只保留有效区间、事件顺序、文件名和有效分摊权重，同一请求的相同
区间去重。`IOAllocation` 仅传递文件记账桶和区间事件成员；分摊函数仅接受
这两个字典，排序函数只接受文件桶，避免传递不使用的请求能力或原始 Trace。
一次区间预算只分摊一次，整数余数留给后续事件，缺失文件身份的事件也占用
预算；不会把这些份额转给已知文件。每请求仍计一次，排名继续先次数后影响。

文件身份类型与是否出现页权重标记在整理时汇总：保留首个事件的身份类型，
保留原有“任一事件 page_count 非 None”的估算标记语义，权重合法性判断仍
独立。排序不再为每个文件扫描整个请求列表，元数据汇总由逐文件重复扫描
变为一次事件遍历；区间排序和合并仍按原实现执行，不声称整体运行速度已有
测量提升。没有改变 IO map 契约、dev/ino 规则、输出字段或缓存版本。

`test_dependency_allocation_contracts.py` 从本轮修改前实现冻结十七种完整
结果，覆盖不同优先级方向/值/未知时长及不同页权重与重复区间。另验证递归
约束和事实引用、无继承且布尔值为假的分析替身、缺失身份预算、整数分摊
守恒、同名文件首身份和任意页权重标记、诊断及记账不查询或推断根因。
既有二十四种状态及九十一种公共输出冻结基线保持原样。

两份真实 Trace 的九十三个观测完整返回值、更新结论后的报告数据与 HTML
继续一致，记录为 `outputs/dependency-allocation-refactor/equivalence.json`。
真实数据没有 IO 主状态，IO 由冻结案例和映射回归验证。相关跨入口、报告及
IO 回归四百零九项通过；最终删除冗余内部字段后，三十三项相关检查及真实
结果再次验证，不代表全项目已有失败已修复。

## Running 负载选择和区间图示

Running 状态策略继续保持供给不足、中断压力、函数负载的优先顺序。
`_observe_running_supply` 只使用观测范围、调度时长、供给事实和策略，保留
普通窗口与 Sleep blocker 的两种原有供给标准。只有未命中前两项时调用
`_rank_running_functions`，生成既有独占负载，附加配对增量并保留排序。
`FunctionLoadCandidates` 借用 leaves 与 candidates；未配对时二者共用原有
列表，不复制大型 Trace。`_select_running_function` 只应用贡献门槛、选择已
排序首项并投影其他函数；调用次数增加、正向 Running 增量、最低时长及
贡献比例、并列排序和最多五个其他函数的规则不变。它不查询新事实。

窗口 `_interval_trace_chart` 是组合边界，分四步：
`_plan_interval_chart` 只接收最早时间和帧/提交/Fence 事实，选择主线程及轨道
并构建 `IntervalChartPlan`；`_collect_interval_tracks` 只通过 `FactsQuery`
批量查询一次，保留相应线程轨道引用及 truncated 状态；
`_collect_interval_fence_gaps` 在取得轨道后按原顺序触发 catalog hydration，
收集同一线程/显示流中连续编号且超过既有门槛的完成间隔；
`window_projection.project_interval_chart` 只使用计划、轨道、间隔和标记模式
构建图示，不读取原始 Trace、不查询或解析、不调用根因分析。

没有轨道时仍在 Fence catalog 工作前返回。查询范围、微秒取整、shallow/none
profile、前序时段、主线程偏好、同轨道去重、前一个 Fence 可在图外的规则及
最多四个正常应用/提交标记保持不变。长 Fence 仍单独标记，不把正常间隔
加入红框。复用同一轨道对象，投影不写入事件；补充图片/网络标记仍走既有
后续公共投影。没有新增 CLI 参数、配置、根因或缓存版本。

`test_running_chart_contracts.py` 验证配对增量排序且不修改输入、主线程选择、
查询取整与边界、无继承且布尔值为假的查询替身、单次批量与轨道引用、无轨道
前置短路、只标记已提供的长 Fence 以及计划/投影的依赖边界。之前冻结的
状态、公共分析、窗口和报告完整输出基线均保留。

两份真实 Trace 的九十三个观测完整返回值及报告 payload/HTML 一致，记录为
`outputs/running-chart-refactor/equivalence.json`；另比较两份 Trace 的 Fence 和
启动模式共十六个窗口，完整窗口及 Fence 报告 payload 一致，记录为
`outputs/running-chart-refactor/window-equivalence.json`。比较不排除字段。
相关回归四百一十五项通过；最后收窄计划/间隔函数参数后十四项边界及窗口
回归与真实窗口再次验证。原有数据质量标记保留，不声明全项目已有失败已修复。

## 独占函数归并与帧关联收集

`analysis.function_load` 只负责计算，拆成身份规范化、直接子节点索引、
单调用独占时长测量和按函数归并；不依赖解析、查询、报告、调度后端或根因
决策。`rules._exclusive_function_load` 保留兼容签名并委托公共计算，传入既有
`_merged_duration` 区间合并能力；`_leaf_function_load` 继续委托同一入口。
没有复制普通、窗口或启动规则，也没有引入可变全局注册表。

索引借用所有子节点，包括不完整子调用；只对完整且调度覆盖完整的父调用
输出负载。父子墙钟重叠使用区间并集，有 Running 区间时只扣除其与子区间
交集，否则保持原有子 Running 累计、上限为父 Running 的回退。列表/字典
形式的持久化调用身份继续规范成可哈希值。次数按身份去重，但时长仍逐行
累计，叶子次数及 source_ids 的顺序/重复保留；这次不改变统计口径。
输入字典及 Trace 数组不被修改，没有逐原始事件创建领域对象。

帧证据收集器仍处于原有有序组合的最后一步，借用 Sleep 事实。现在由
`_collect_causal_frame_functions`、`_collect_linked_render_functions` 和
`_frame_dependency_ids` 分别处理已归因函数、已匹配 RenderThread 函数和
图示依赖顺序。测量只依赖调用返回 `IntervalQuery` 的线程 operator 能力，
默认由同一批查询组合入口装配和复用，不在新辅助函数创建后端或缓存。

因果分支仍仅查看前四个 blocker，贡献低于两毫秒跳过；已有函数事实直接
借用，否则只测量责任区间与函数的交集。RenderThread 必须属于同进程，
具有唯一完整标记的匹配 DrawFrames 帧号，并只收集该帧内部且与查询区间
重叠的函数。歧义匹配仍不收集，marker_complete 和调度 complete 保持独立。
图示依赖保持 Render、因果、top blocker、唤醒图节点的顺序及重复项，不额外
推断关联。include_frame_trace / include_trace_window 的原有行为保留。

`test_function_frame_contracts.py` 从本轮修改前函数冻结七种完整归并输出，
覆盖子重叠、Running 交集、持久化身份去重、匿名函数、覆盖不完整、越界子
节点及空输入；还验证输入不被修改、不完整子节点扣减、已提供因果函数复用、
前四个/两毫秒门槛、责任交集查询、唯一同进程帧号匹配、依赖顺序和计算模块
独立性。之前所有冻结基线保留，不为结构重构重建。

两份真实 Trace 共四十二个查询的完整结果与修改前帧收集器一致；九十三个
观测重新分析的完整返回值及报告 payload/HTML 与修改前规则一致。记录位于
`outputs/function-frame-refactor/query-equivalence.json` 和 `equivalence.json`，
比较不排除字段。相关跨入口与 IO 回归四百二十二项通过，最终移除冗余时间
转换后十六项相关回归再次验证；不声明全项目已有失败已修复或测量过提速。
TRACE_FACT_VERSION、TRACE_QUERY_VERSION 和 INVESTIGATION_VERSION 没有改变；
依赖源文件摘要的原有缓存会自然随代码改变，不绕过该失效机制。

## 批量测量、compact 覆盖与恢复前沿

`_measure_thread_queries` 只组合目标状态、函数批量测量和竞争线程统计。
`_plan_function_windows` 保留正长度函数原始下标，按本地窗口与排序下标生成
交集窗口及键；`FunctionWindowBatch` 借用这些小批次列表，查询结果仍按 zip
回填原有位置，没有复制 Trace 数组。`_plan_competitor_windows` 保留 deep 且
all/runnable 的原有条件，并生成目标 Runnable 区间和所属窗口；
`_measure_competitors` 通过同一批内 operator 工厂一次取得每个其他线程的
operator，分别批量测量整个窗口及 Runnable 责任区间，保留窗口终点优先级
采样、计数和排序。没有扩大 profile 或改变预算，NumPy/C++ 后端继续共用。

`_plan_query_hydration` 只决定覆盖复用或精确区间并集，`HydrationPlan` 保留
原有序列形状（合并结果为列表，JSON 缓存也可以是列表）。
`_read_compact_query_facts` 是默认索引生命周期适配器，通过 `CompactFactsReader`
的单一调用能力装配；`_hydrate_query_facts` 保留时间检查、复用返回身份、
外部 network/scenario 事实引用及只有成功读取后才发布新覆盖缓存的顺序。
扩展失败不覆盖旧缓存，已覆盖窗口不再次读索引。布尔值为假的合法 reader
不被默认实现替换。源摘要与版本失效机制保留，没有更改缓存格式或版本。

恢复唤醒图用 `WakeupGraphRequest` 保留线程、半开区间、深度、节点预算和
已有图引用，`_resume_wakeup_graph` 仅要求 `WakeupGraphQuery` 能力。在既有
Sleep 收集顺序中装配同一 `wakeup_graph`，复用原来的 operator 缓存；不复制
前沿，不重建根节点，不改变 generation/token、停止条件或 source gap 分类。
恢复之前的 Sleep 事实收集及没有前沿时的原有回退顺序保留。
本轮没有改动 engine 恢复工作流中的取消、校验及落盘规则。

`test_batch_resume_contracts.py` 验证正交集下标、profile 门槛、Runnable 归属、
竞争线程 operator 及批次复用、终点优先级、coverage 复用和不连续区间并集、
reader 替换、失败缓存保留、无效时间前置拒绝，以及恢复范围/预算/前沿/缓存
引用。原有 compact 索引 hydration、保存前沿继续和引擎 token/source 校验的
行为测试继续运行，之前全部冻结输出基线保持原样。

两份真实 Trace 四十二个完整查询返回值与保存的修改前测量、hydration 和
Sleep 收集函数一致，比较不排除字段；这些真实查询使用完整事实快照，compact
扩展和失败由实际 compact 索引测试及替身边界测试验证。记录在本地
`outputs/batch-resume-refactor/query-equivalence.json`。相关回归四百八十二项
通过，一项原有环境条件跳过；这不是全项目已有失败全部修复的声明。

## 继续调查工作流

`engine._continue_investigation` 只编排候选选择、前沿查询、结论重算、
聚合更新和发布。候选选择不查询，保留 finding 的顺序和引用；前沿查询
按 source_id 复用已加载事实，每个观察独立保留原图、范围和追加预算。
`ContinuedEvidence` 只携带开始时间、继续调查记录和查询指标，不携带
大型 Trace 或缓存实例，也没有增加通用服务容器或工作流配置。

普通运行与继续运行都通过 `_observation_hypotheses` 构建相对分析和绝对
验证假设，再委托同一公共 `analysis.pipeline` 根因入口。缓存与重算仍由
各自调度路径管理，没有复制规则。取消检查、source 快照检查、加载事实、
dependency fingerprint 和 token 完整性校验的先后顺序保留；普通 resume
和追加预算的 continue 仍是两个已有操作语义。

落盘先发布 analysis 和分组，再记录完成事件、重建 reconciliation 与报告。
重算失败或取消保留上一代 analysis，已缓存的前沿事实可供显式继续复用；
报告失败保留已经发布的新一代，可单独 render 修复。未将这些行为改成新的
事务协议，未改变缓存版本、根因优先顺序、generation/token 或统计口径。

`test_continuation_workflow.py` 覆盖选择顺序和身份、预算前置校验、两个取消
边界、重算/聚合失败后的缓存复用、多个前沿共享源事实、加载先于 token
拒绝、报告失败后修复，以及未选前沿不改变本次继续完成状态的约定。
已有 engine/run 边界测试修改前后均一百二十三项通过。

真实报告的两份源、九十三条观察在完整重算结果、报告投影和 HTML 上与
保存的旧实现一致，没有排除字段。全部前沿和指定观察两种合成继续运行，
在独立冷查询缓存、固定本次继续和新缓存耗时的条件下，完整返回、analysis、
reconciliation、HTML 及事件顺序相同。真实报告本身没有验证追加预算的
前沿遍历；该边界由实际合成 Trace 的继续运行与失败恢复测试验证。
本地记录为 `outputs/continuation-workflow-refactor/equivalence.json`。
相关回归四百九十四项通过，一项原有环境条件跳过；此前记录的全项目
已有失败未在本轮修复，也没有重建任何冻结输出基线。

普通运行的正式验证筛选和继续运行的既有聚合步骤仍存在历史差异，本轮保留
这些输出行为，不能为统一代码而默默改变它们。后续先刻画其覆盖与筛选约定，
再提取共同的验证和统计投影；事实准备仍需要进一步拆开匹配、浅查询与选取。

## 事实准备阶段

`_prepare_run_facts` 编排指标来源确认、源事实清单、未标注片段规划、查询
计划、compact 冷窗口合并、浅查询执行以及基线帧关联。普通分析、窗口和
启动的公共根因入口没有变化；此处只准备事实，不构建新根因或统计结论。

`MetricAuthority` 明确一轮运行的指标列表、jank 配置和外部帧定位结果，
外部 jank 与 Trace 派生 jank 仍互斥。定位前后两次线程排除、源检测诊断
与 config 快照规范化沿用原顺序。`SourceFactInventory` 保留解析后的源
顺序、测量对象和 raw 引用，只做原有源元数据复制，不复制 Trace。
浅查询缓存仍只依赖实际定位进当前源的指标，保持去重和 frame schema。

`ShallowQueryJobs` 只保存延迟任务、源/候选关联和对照预算，规划不执行查询。
查询执行仅依赖 `BatchStageCache` 的批量探测与执行能力；compact 合并和
基线查询通过调用能力装配，不依赖具体存储或查询后端来判断根因。
两个查询记录均未命中且 compact 尚未 hydration 时，才共享一次窗口批次。
任一记录命中缓存、任一 cohort 为空、完整事实已就绪时，保留独立查询。
原有缓存输入对象、阶段名称、查询版本、预算求值、批次顺序和结果回填保留。

`test_fact_preparation.py` 通过不继承具体实现的 cache 与可调用 query 验证
冷/热组合、空结果也是命中、布尔值为假的合法查询能力、仅规划不查询、
独立缓存输入身份、缺失 cohort 回退、共享读取失败后重试、负对照预算
前置校验，以及源依赖局部性与失败源、基线缺失和纳秒帧范围。
原有实际 compact 引擎集成测试继续验证一次查询覆盖浅观察和正常对照。

修改前事实准备函数与新阶段在同一真实输入、相同热缓存身份下，完整
PreparedFacts、最终分析、报告投影和 HTML 保持一致，仅排除 `elapsed_ms`。
真实样本为两份源、九十三条观察；cold compact 的边界通过实际合成 Trace
集成与替身矩阵验证，不宣称真实样本覆盖全部查询模式。
本地记录为 `outputs/fact-preparation-refactor/equivalence.json`。
相关回归五百零六项通过，一项原有环境条件跳过；不代表全项目既有失败
已经修复。
未改变缓存版本或重建冻结输出基线，没有增加配置项或自动打开报告。

下一步仍是验证阶段的正式筛选、影响归因、分组和结果组装；普通运行与
继续运行的历史差异需要保持显式，不能通过结构改造悄悄统一统计口径。

## 验证、覆盖与结果组装

`_validate_run_findings` 编排总体假设验证、事件记录、分组、历史关联、机制
账本、任务图和最终组装。正式筛选在 `_validate_population_findings` 中，
先保存完成验证的假设身份，再筛选常规跨帧模式，追加异常模式并进行归因和
排序，最后投影正式覆盖与影响归因。顺序沿用旧实现，不修改事实查询或根因。

`_project_formal_validation` 保留原有完整候选证据，将候选覆盖另存为
candidate 字段，按完成假设的矩阵去重计算正式已解释帧。正式影响归因接收
完成假设与矩阵的浅投影；原假设列表和完整矩阵保留在报告诊断数据中。
没有将控制帧、基线、选中异常和候选解释混成新的计数口径。

`_group_validated_findings` 保留全部已选择目标 finding，并另外构建正式
验证子集。max_group_candidates 仍是诊断批量提示，不能截断异常；筛选
正式假设时只做原有浅拷贝，不替换原 finding 的第一条根因。反例、优化
有效性、范围投影和历史关联的顺序保留。目标排序与跨帧排序已提为公共
函数，由普通运行和 continue 共用；continue 的既有筛选差异没有被改写。

`RunAssessment` 区分运行完整性和接入验收状态，输入有缺口与指标可比性
仍使用各自判断。覆盖计数、限制列表和 `_assemble_run_analysis` 只投影
已经计算的结果；组装不访问解析器、存储或后端，也不再次决定根因。
`PopulationValidation`、`GroupedFindings` 是明确的阶段输出，不是可扩展
服务容器；传递原有引用，不复制 Trace 或重新序列化事件。

`test_run_validation.py` 固定完成/待完成矩阵、候选诊断保存、模式筛选与
追加顺序、正式归因输入、分组无截断、根因不被子集替换、状态/验收矩阵、
基线引用独立计数、限制顺序，以及三个内部边界故障后的持久化和 resume。
现有 engine/run/report 相关测试在拆分后的一百三十八项回归中通过。

真实样本两份源、九十三条观察在相同热缓存身份下，完整验证阶段、最终
分析、报告投影和 HTML 与保存的修改前函数一致，仅排除 elapsed_ms。
公共排序改造同时与之前保存的 continue 实现对照：真实重算无字段排除，
全部/指定前沿的合成继续运行在独立冷缓存、固定耗时下，完整返回、落盘
JSON/HTML 和事件顺序相同。记录在本地忽略目录
`outputs/run-validation-refactor/equivalence.json` 及其 `continuation` 子目录。
没有重建冻结基线、调整缓存版本或自动打开报告。
相关回归五百二十三项通过，一项原有环境条件跳过；既有全项目失败未在
本轮修复，不能据此宣称全项目测试通过。

下一步是深层取证阶段的代表选择、查询预算、查询批次和 IO 补充接入。
继续运行与普通运行的历史验证语义需要单独审查后才能进行业务统一，不能
为合并代码默默改动覆盖统计。本轮不宣称整个项目已满足全部 SOLID 要求。

## 最终收尾：深层取证、旧流程与 Provider

深层取证分开 `_plan_deep_investigation`、`_query_deep_source` 和
`_expand_deep_investigation`。`DeepQueryPlan` 只持有原观察引用、profile、
基线依赖和调查人口；实际查询只处理缓存 miss，混合 profile 仍取 all。
代表与其基线先完成查询，再创建分析能力和进行有限轮扩展，保持错误与取消
顺序；统计仍按实际已回填结果累计。源排序、节点/深度预算、continuation
generation、IO 接入与比较重建的顺序不变。分析与 materialize 通过窄调用
能力组合，不复制 Trace，不重启已有图，不增加后台 LLM 请求。

`SolutionMiningWorkflow` 分开候选/Trace 接入、源码检索、单批模型重试、
并发批次归并和成功/失败组合。`solution_pipeline` 的输出模型保存原来的
分析和候选引用；接受/拒绝规则仍使用原公共校验与确定性 fallback。
并发完成顺序不会改变按批号归并的输出顺序，model limit、重试数、缓存键
和告警/诊断事件保留。较长的纯专家建议模板和单一契约验证函数没有因为
行数而拆成类；不重新生成其文本，不修改知识策略。

`UnifiedCaseAnalyzer.run` 编排准备、范围/已有统计、合并取证计划、批量
取证、验证依赖图和最终投影。`case_pipeline` 明确阶段结果，原调查节点、
版本、路由、checkpoint、统计关闭的请求与事实完整性约定保留；现象不
因聚合升级为确定根因。目标 jank 集合仍只构建一次并跨阶段复用，调用方
表格/帧行仍不被修改，没有重复序列化或拷贝完整事实。

`provider_loading` 集中根目录注册、文件/模块导入及 CLI factory 检查。
保留文件模块在执行前登记、配置根目录优先级及成功/失败之后继续保留路径
和模块的约定，因为 provider 查询可能延迟导入 sibling。进程入口仍按原
顺序配置日志、创建 provider/session 并加载一次 catalog；保留其原异常
类型，没有把 CLI 的 factory 报错语义强加到进程初始化。

`test_maintenance_boundaries.py` 验证深查询只查 miss、返回/缓存引用与范围、
预算和 profile、代表/基线先于分析能力、分轮去重，以及导入注册和延迟
sibling 生命周期。旧方案四十七项、旧用例与任务图四十一项原有回归通过；
最终操作、方案、阶段及接入相关回归一百三十二项通过，接入专项二十二项
通过。现有 Provider、批次、frame/report 和冻结完整输出测试继续保留。

与保存的修改前代码完整对照：本地两份真实 Trace 的九十三条观察在深证据、
最终分析、报告 payload 和 HTML 上一致，仅排除 elapsed_ms。七种方案
生成路径覆盖关闭精炼、接受、调用重试、拒绝重试、部分批次和额度以及无
正式候选；四种用例场景覆盖相同状态、工作量变化、优化模式和空基线，
完整输出、checkpoint 及调用方数据均一致。方案诊断 run_id 固定，所有
比较仅排除运行耗时；源码 fallback 在两端同样关闭，源码接入由现有实际
检索测试覆盖。用例比较使用独立冷缓存。记录在本地忽略目录
`outputs/maintenance-completion/equivalence.json`。

全量基线为一千九百零六项通过、十八项跳过、十三项失败；收尾全量为一千
九百一十项通过、十八项跳过、同样十三项失败，没有新增失败。失败集合
包括优先级无效事实、旧根因/展示期望、启动汇总、转换计数、Fence 图示和
安装验证，均属于之前已存在的缺陷或旧契约期望；结构改造没有修复这些
业务差异，也没有重建冻结基线。失败清单的对照保存在本地收尾记录中。
目标帧集合复用调整另外由上述一百三十二项相关测试及四种完整用例对照
验证；失败集合对照为 `outputs/maintenance-completion/test-comparison.json`。

本次已确认的高风险结构改造完成。后续维护继续遵循 AGENTS.md 的 SOLID
边界和回归要求；这不是对全部旧缺陷已修复或全项目 Clean Code 合格的
声明。真实数据、私人配置和既有未提交改动保留，没有自动打开报告或提交。

## 回归与扩展要求

- 新公共能力依赖配置 Facade；不能重新从 `engine` 私有函数读取配置。
- 新 CLI 命令注册一次；兼容别名指向同一处理器。
- 测试业务行为和异常边界；架构检查用于阻止已确认的重复实现回流。
- 原始字典和可变上下文只在适配边界校验；时间序列热路径保留紧凑结构。
- 输出等价测试的冻结基线不可因重构失败而重建。
- 第一条根因仍是内部统计入口，新增调查只补充解释。
- 既有失败和新增失败分别记录，不能因相关测试通过就声称全项目无缺陷。

## 2026-10-05 启动报告上下文展示调整

按用户要求有意调整启动展示：默认保留响应、首帧、完成的全程概览，
具体问题以真实时间区间标在同一全程尺度上；问题编号贯通阶段表格和
证据选择。仅在选择后展开原始证据，全程概览保留并高亮对应范围。
启动详情按大阶段和执行流程组织，不再先输出一张重复的流程汇总表。

`startup_issue_projection` 只投影展示所需的小字段，不修改原始结论、
统计、取证范围和缓存版本，不复制完整 Trace。帧展示分支保持不变。
原始 `analysis.json` 重新渲染为本地独立的 `report-stage-linked.html`，
没有重建冻结基线或重新解析 Trace，也没有自动打开报告。
启动相关轻量回归四十四项通过，JS 帧展示及启动选择交互测试通过。
本记录不代表全量测试通过或真实启动等待问题均已定位。

随后用户否决上述编号和联动前端，已撤销本节对应的展示改动及其专用投影、
测试，恢复调整前的启动详情布局。等待分析和补充解释等既有逻辑保留。
原报告地址重新渲染，历史运行数据不删除；无需重新解析 Trace。

按用户随后明确要求，启动图不再添加首帧后固定 200ms 的尾部：未提供
完成时间时到首帧为止，提供完成时间时到该时间为止。新图生成和旧结果
渲染委托同一边界函数；旧图的轨道、流程、关系按该边界裁剪，原分析
JSON 不覆盖。首帧后的观察工作不再列入启动流程。这是有意的展示范围
变化，保留原始根因和统计，并用明确的完成时间覆盖需要首帧后 RS 证据
的测试场景，不重建冻结基线。

启动图按用户要求与丢帧图一致过滤 print C/S/F。启动事实适配保留原始
异步标记属性，图生成复用 `is_non_stack_marker`，不凭解码后的函数名
把 S/F 当成同步调用栈。共享前端同时过滤旧报告中已分离的 async 轨道。
本项只改展示，原始事实、根因和统计保持不变，未重新解析真实 Trace。

执行流程柱块补充点击/键盘选择：显示完整流程名、所属大阶段、启动后
起止时间和耗时。极窄块也可通过流程选择列表定位，同步高亮原始柱块，
不扩大或重算其时间宽度。事件处理限于启动概览，普通帧图保持原样。

## 文档入口收敛（2026-10-05）

当前使用和开发文档统一以 vnext 为准。本次删除五十七份无关或失效的旧设计、适配阶段、Provider 说明、旧报告服务和演示评测说明；清理目录导航、根目录内部接入入口和交叉引用。共享结构契约及知识参考保留，并明确它们不构成旧流程接入要求或 vnext 能力完成声明。

当前架构、开发上手、后续事项和报告投影说明已按 vnext 整理。vnext 设计与验收材料保留原始记录，增加当前使用边界，不将历史测试数量冒充最新回归。

删除和改写前的工作区内容保存在 Git 忽略的 `tmp/docs-cleanup/before/`，保留先前未提交修改。清理仅涉及文档，不删除兼容代码，不改配置、机器契约、根因、缓存或取证行为，不自动打开报告。验证采用本地引用扫描和差异检查；此次未重新运行分析测试。

## 文档以外的 vnext 关联检视（2026-10-05）

本次检查源码、脚本、示例、配置、模板、静态资源和包入口，采用本地静态导入闭包并补查文件名、动态入口及测试引用。将 vnext 与公共根因模块作为根得到一百七十个模块；另有六十六个源码模块不在该闭包内，其中六十二个被测试直接或间接引用。闭包是保守静态范围，不表示每次运行都加载这些模块，也不把外部调用方未知等同于死代码。

仍有旧适配门禁、旧建议评测与历史工具、无引用的旧演示入口及根目录生成预览。逐文件分类和引用保存在 `outputs/vnext-scope-audit/inventory.json`。这些是后续退役候选；检查本身未删除入口、脚本或兼容功能。

vnext 仍通过报告适配器复用 ReportRenderer、模板及静态资源，doctor 和打包也要求这些文件。共享匹配、启动关联设置、报告回归样例和被测试引用的公共示例继续保留。`perfsage.cli` 承担已发布兼容入口及显式 vnext 路由，改变默认入口属于另行验证的行为修改。研究雷达属于独立知识维护，私人配置及既有未提交文件不清理。

本次仅检查并记录依赖，没有修改分析、配置、测试或包入口；未运行分析测试。静态检查不能证明外部部署不存在调用，兼容模块退役须逐项检查调用链与行为约定，不能按目录或旧模块名称直接删除。

## 双侧大 Trace 完整链路测量（2026-10-05）

双侧大 Trace 完整链路测量记录（2026-10-05）：真实 qqmusic Trace 每份 447,222,101 字节，目标和基线为独立路径的同内容测试文件。构造带 SYNTHETIC 标识的两个用例、六个操作区间，scope_catalog 两侧各加载一次。外部指标使用前一轮实际检测到的二十四条长帧，两侧各二十四条，以同一捕获的帧身份配对，不复用事实或根因。新工作区、八 worker、numpy 查询后端下，一次有效端到端测量为 180.369 秒。四十八条标签全部关联，八组帧序列匹配实际执行，二十四条目标异常全部尝试，二十二条配对、两条未匹配；用例、操作和应用统计均有输出，应用资源视图五行，两侧均成功且未耗尽预算。内容相同导致运行内解析复用一侧，不能代表两份不同大 Trace 的吞吐量；只有一个有效样本，操作系统文件缓存未清空，未启用 LLM、Codrax、IO 映射或二进制转换。摘要和执行证据位于 outputs/cold-two-400mb-full-profile/29be7838e9/；报告未自动打开。

该实测发现 paired/cohort 无正向增量、主导状态为 runnable 时 priority_detail 未初始化导致中断。补充默认值，保持原规则；新增零和负增量回归，相关二十五项测试通过，冻结基线未重写且通过。中断及输入关联失败的探索轮次不计入测量结果。

## 无用文件与代码退役（2026-10-05）

依据上一轮引用清单，再核对当前工作区后，删除十五个无引用且没有已有未提交修改的文件：旧适配门禁、旧评测与历史工具、三个旧演示入口及生成预览。并删除 `vnext/report.py` 中未被调用的旧紧凑渲染器及四个专用辅助函数；当前公开 `render` 函数的 AST 保持完全一致，继续委托共用报告投影和 ReportRenderer。

删除前的工作区副本保存于 Git 忽略的 `tmp/vnext-unused-cleanup/before/`。有效的共享代码、回归样例、兼容主入口、运行配置、模板和静态资源继续保留；未删除测试或重新生成冻结基线。

验证：清理前后同一组四十七项相关回归均通过；补充入口、资源和运行调度回归一百三十四项通过。补充检查未选择此前已失败的安装态全链路验证项，未宣称全仓失败已解决。十二组完整报告投影及 HTML 对照均一致，包括本地真实 Trace 的九十三项发现；无残留文件引用，差异检查通过。

逐文件退役清单、输出等价证明和测试摘要分别在 `outputs/vnext-unused-cleanup/manifest.json`、`equivalence.json` 与 `test-summary.json`。本次只删除无调用内容，不更改当前分析结果、规则、取证范围、优先级、预算或缓存版本。

## 启动执行流程问题联动（2026-10-05）

单组启动详情选择执行流程后，按启动后时间的半开区间交集筛选下方已有耗时问题组；清空选择恢复全部问题，无命中时明确提示。只改变报告展示，不修改根因、取证范围或缓存。交互测试覆盖点击、键盘、列表选择、边界不相交和恢复全部；相关 Python 回归 44 项通过。复用保存的分析结果刷新审阅报告，不重复解析真实 Trace。

启动细分流程命名调整：以匹配到的 API／Trace 标记名称替代自行归纳的中文阶段名；未覆盖的时间标为“未识别”，不再推断事务分发或首帧准备。保留响应、首帧、完成的体验层定义及原始根因。旧结果通过浅层报告投影转换显示名称，不修改保存事实、耗时和缓存。命名断言按本次明确的展示变化更新，不重生成冻结基线。

启动官方流程投影：鸿蒙参照官方冷启动五阶段文档，Android 参照官方启动流程说明。模块与 ABC 工作归入初始化，生命周期和首页绘制各归所属阶段；嵌套工作不重新启动前一阶段。内部原始工作分段和根因仍保留，报告统一投影官方流程区间，流程选择联动同一范围内的证据。阶段之间的空隙包含在观测边界内的阶段经过时间中；首尾缺乏边界的区间明确为“阶段边界未确认”，不伪造进程创建或网络二次刷新。响应、首帧、完成定义、缓存及根因规则不变。保存结果只在内存中投影，不覆盖原始 JSON，不复制大型 Trace。测试验证阶段合并、嵌套、间隙、耗时与证据守恒和输入不变。

流程选择补齐局部证据联动：仅保留与所选流程时间相交的局部根因按钮，自动选择重叠时间最大的已有证据并更新局部图；无对应证据时展示流程范围，不构造根因。清空选择恢复全部根因按钮和初始局部图。此变更仅限前端，实际分析及取证区间不变，交互回归覆盖筛选、图范围和恢复。

局部根因证据标记补齐：按现有耗时工作、所属线程及时间交集绑定已提取的函数与状态事件；局部裁剪携带所选结论的事件 ID，避免复用其他结论的标记。启动唤醒链模式下也以强调色显示这些证据块，背景轨道淡化，不新增框或点。普通帧图不变。真实审阅数据的 12 个局部根因均绑定到现有事件，不重新取证或修改结论。

按用户审阅反馈，将上述局部证据强调色填充改为与帧分析相同的 3px 证据边框，恢复函数及调度状态原有填充色；不添加额外红点。证据绑定及根因不变，渲染测试验证原色加证据边框。

启动体验阶段交互复用执行流程选择处理：响应、首帧、完成的已观测柱块支持点击及键盘选择，同步筛选问题、局部根因和证据图。共享选择列表支持阶段与流程并恢复全部；未观测阶段不伪造可选时间范围。无新分析规则或状态服务，交互测试覆盖阶段无命中、局部范围及恢复。

启动主线程确定性归因补齐：原有共用规则接入只覆盖等待和依赖线程 Running，现将有 Trace 快照的主线程 Running 纳入同一分析入口，沿用供给优先、排他函数负载、调度、锁、IO 和多级 Sleep 阻塞分支。原查询预算、缓存身份、片段优先级排序及规则本身不变；新增主线程 Running 候选是本次明确的业务变化，成功结果回填时间预算和对比结论，不将未支持的“xxx执行”提升为根因。无快照的旧事实输入维持原有计时兼容。测试覆盖主线程高负载、供给不足优先和缺少函数证据；冻结共用根因输出基线仍通过，未重新生成。当前审阅页面尚未重新分析真实 Trace，不把 HTML 刷新宣称为新根因结果。

随后按用户要求运行真实 Android QQ 音乐文本 Trace 及两份鸿蒙二进制 Trace，报告分别保存到 `outputs/startup-deterministic-20261005/aosp` 和 `harmony`，均 PASS、无错误（1 次与 2 次启动），每组当前只有 1 项支持的发现，未声称全部归因。复用解析缓存但重新计算分析，无真实 Trace 提交。Android 首轮发现图生成合并区间混用 tuple/list 的排序异常，改为数值端点排序并加入回归，44 项启动测试通过后重跑成功；不改变区间合并语义。不自动打开报告。

## 假设验证与未知状态修正（2026-10-05）

本次属于有意的判定和统计修正，不是输出等价重构。审查范围包括 hypothesis_validation、正式总体投影、恢复分析、影响归因、报告投影以及 Codrax 的本地覆盖判断。保留原始单帧第一条根因、名称、顺序、取证范围、查询预算和缓存版本；不重新生成冻结输出基线。

状态边界：

- supported：当前具体签名存在正向证据。其他机制可以同时得到支持；局部覆盖不完整不会抹掉已经取得的正向证据。
- refuted：当前 finding 的 hypothesis_checks 中存在精确 signature_key（hypothesis_signature 的 repr）、status=refuted、complete=true 的完整检查记录，且深查询明确证明时间、线程、事件族覆盖完成，unknown_ns 明确为零，无质量缺口、未完成原因、恢复令牌或剩余 frontier。检查记录针对当前 finding 的范围，不是机制之间的互斥声明。
- unassessed：没有当前机制的检查或取证尝试。支持另一机制不能替代该检查。
- insufficient：已有取证尝试，但覆盖或当前具体签名的完整检查不足；deep 标记和无正向输出不能独立证明反证。未知影响使用 null，不写成零。
- not_applicable：完整覆盖证明当前机制所需状态为零；主导状态不同、状态字段缺失或覆盖缺失均不成立。

现有共享根因规则按优先级输出支持项和候选项，并不输出穷尽式负向检查，因此不会自动补造 hypothesis_checks。没有显式完整检查的旧结果保持未检查／证据不足；新契约的真实反证路径由合成完整检查测试验证。该修正不新增实际 Trace 查询，也不扩大原有根因策略。

validation_complete 仅表示所有选中的目标 jank 对该假设已判定，不表示所有目标帧已解释，也不表示基线已检查完整；新增 baseline_validation_complete 独立描述基线。历史 *_unassessed_observation_ids 字段兼容保留未知集合（unassessed 与 insufficient），逐条状态和原因以 matrix 为准。正式覆盖仅计完整假设支持的选中目标 jank 并集；候选解释数保留作诊断。恢复分析复用与首次分析相同的正式总体投影，不再直接把候选矩阵用于正式归因。

影响统计只以支持集计算影响、重叠和主归属。新增要求全部配对基线明确 refuted／not_applicable；改善要求对应目标全部明确 refuted／not_applicable。缺失配对证据或未知状态分别进入 unknown_transition／unknown_improvement，缺少配对关系仍进入 unmatched，不推断正常或已排除。报告透传未知统计。accounting_complete 检查支持并集与未解释集合无交集且恰好覆盖目标集合，只表示账目完整，不等于根因验证完成。

已有输出的预期影响：过去的伪反证转为未知，相关 validation_complete 和正式解释覆盖率可能下降，新增／改善数可能下降并出现未知统计；已有正向单帧根因不变。冻结根因与报告适配兼容测试通过，未改写基线。合成测试覆盖多机制并存、同机制不同函数、非主导状态、部分取证、缺失覆盖、精确反证、双侧未知转换及恢复入口一致性；相关回归一组 208 项通过，后续报告与边界增补一组 40 项通过。环境有既有 numexpr/pandas 版本警告，不影响这些测试结果。

## LLM 候选与确定性根因隔离（2026-10-05）

审查普通运行、续查、报告、对账、分组、跨帧验证及机制统计后，修复 llm_runner.resolve_frames 将模型候选放到 hypotheses[0] 的行为。候选现在保存在 finding.llm_candidates，llm_resolution 作为最新回答的兼容别名保留。两者均显式标为 candidate；模型返回 explained 或引用合法事实 ID，只代表接收了一条有引用的建议，不证明因果，也不赋予已确认影响时长。

analysis/model_candidates.py 统一候选投影：以结论和排序去重后的引用 ID 去重，保留不同候选的首次出现顺序；不把候选提供的 supported 状态或影响数值带入统计。旧版 source=llm／mechanism=llm_candidate 的首位条目可分离到候选集合，余下确定性根因的对象、名称和顺序不变。普通调用即使关闭 LLM，也执行旧候选分离；同一事实代重复回答不重复追加，未回答时保留同代已有候选。

续查重算确定性结论前同时移除旧 llm_resolution 与 llm_candidates，再按新事实决定是否生成候选；关闭模型后不会残留上一代候选。原始根因可因真实续查证据变化而由共享规则重算，但不受模型候选覆盖。没有确定性根因时，hypotheses 保持空或原来的 insufficient／unknown，不用候选填充首位。

报告将候选置于独立“模型候选解释（待验证）”区域，保留原有首条分析结果与名称，并明确不计入已确认影响。报告及对账读取旧结果时只做浅层投影，不改保存结果、不复制大型 Trace。候选不进入确定性分组、机制覆盖、跨帧支持签名或确定性影响计算；统计入口也拒绝带 LLM 来源但自称 supported 的条目。原有确定性根因和统计口径、查询范围、预算与缓存版本不变，冻结基线未重新生成。

验证使用合成事实与本地模拟模型回复，没有调用远程模型或发送真实 Trace。覆盖有多个原始根因、没有确定根因、多个候选、重复回答、旧版首位候选、合法引用但因果未证、普通完整运行、重复运行、续查换代及关闭后的清理。前端行为测试覆盖有／无基线、原始结论先于候选、候选文本转义；JavaScript 语法检查通过。

扩大回归 258 项通过、3 项报告测试失败：test_frontend_displays_target_and_baseline_function_name_as_frame_id、test_overview_uses_plain_priority_investigation_title、test_renders_self_contained_report。使用内存投影移除本次唯一的 report.js 候选展示行后，同三项仍失败，确认涉及既有帧标识／标题断言，不为本次变更改写这些基线。新增候选边界与冻结根因、报告适配兼容测试通过；环境另有既有 numexpr/pandas 版本警告。

## 同并发算法效率优化（2026-10-05）

保持现有 workers、查询范围、根因顺序、预算和缓存版本。新增批次内 MetricLocationIndex，按目标/基线侧与既有来源 ID、文件名、文件主名定位指标，保持原记录及位置顺序、别名冲突语义、对象引用和重复指标身份去重。来源事实准备只建立一次索引，避免每个来源重新扫描全批指标。普通派生入口委托同一定位实现，不另建业务规则。

帧匹配在一次 plan 内按来源和线程集合复用帧特征；事件提取再按应用身份隔离，捕获结束时间每个基线来源只读取一次。每个操作仍独立执行原评分和序列对齐，复制的是轻量帧行，生命周期标记及匹配器修改不污染其他操作，未复制大型 Trace。调用栈状态详情复用同一次区间读取。

NumPy 区间交集增加按开始时间排序及累计最大结束时间的候选定位。精确过滤保留长父跨度、重复区间、原始索引顺序和半开边界。少窗口、小规模或稠密候选继续使用原分块广播路径，避免索引和排序反而增加计算量。Python/C++ 接口、输入验证和缓存版本不变。

局部合成负载对照：4000 来源、48000 指标，定位 244.078 秒降至 0.301 秒；160 帧、8 操作匹配 1.226 秒降至 0.780 秒。最终稀疏区间内核测试 200000 区间、4000 查询，19.725 秒降至 1.687 秒。完整返回内容均一致；这些是单次局部样本，不表示整批真实 sys 吞吐或端到端提速倍数。

最终直接回归 68 项通过，包含冻结查询输出、随机区间 oracle、长父跨度、别名冲突及跨操作隔离；冻结基线未重写。扩大回归 189 项通过、1 项持久化调用顺序测试失败，该持久化段未被本轮修改，当前工作区实现与本轮开始保存的快照不同，未覆盖其他修改来消除此失败。差异检查通过。

两份 447 MB 同内容真实 Trace 的冷报告运行成功，耗时 324.862 秒，本轮未证明端到端加速，且该冷运行使用的是补充稠密回退前的索引实现。历史报告比较存在其他依赖的业务变化，不能据此判定本轮等价；随后固定当前依赖，分别替换修改前/后热点实现，在同一真实运行上对照，37 项非遥测顶层字段完全一致，包括 findings、groups、配对、统计、验证、影响及决策。此对照复用已有事实，事实查询改动另由冻结 Python/NumPy 行为测试验证。详细证据在 outputs/efficiency-optimization/summary.json；未声明完整 2000 对 2000、128 GB/64 核验收完成，未自动打开报告。

## 事实查询索引与批量取证优化（2026-10-05）

在共享 trace_pipeline_vnext 查询路径接入 FactQueryIndex。索引只由已物化的不可变取证快照持有；覆盖范围扩大后生成新快照和新索引，调用方拥有的可变事实每批重新建立索引。调度算子按线程、源列表身份/长度、状态定义和替换工厂身份复用，保留窄查询接口，不缓存根因判断。序列化时舍弃运行时加速器，不持久化 native 句柄，不复制大型 Trace，不新增配置或改并发量。

重复区间的调度及函数状态测量仅计算一次，再按原请求顺序恢复独立的数值行；每个请求仍独立执行事实收集和结果投影，深度、调查类型、帧身份与预算不被合并。阻塞线程的多个不相交责任区间改为一次批量查询，但分别计算原区间事实并按原顺序合并；同时修正 setdefault 默认参数在已有算子时仍重复构建算子的开销。

唤醒等待跨度、Binder 点事件/配对跨度、IO 文件事件及调度状态区间采用按线程/时间的惰性索引，保留原记录对象、原顺序、重复记录、长跨度和原边界语义。Binder 配对结束时间原有 >= 查询起点语义保持不变。唤醒队列使用 deque，节点预算、深度、frontier 与恢复顺序保持一致。覆盖检查对正常有序合并窗口使用二分定位，对外部无序或重叠覆盖保留原兼容判断。

验证：扩展回归 164 项通过、1 项跳过；补充独立数值行与多责任区间批量查询后，最终直接回归 19 项通过。冻结 Python/NumPy 完整查询输出未重新生成且通过；覆盖索引序列化清理、快照扩大、工厂替换、可变事实更新、原事件顺序及唤醒预算恢复。差异检查通过；两个测试集合有重叠，不相加宣称测试总数。

同一进程交替新旧实现的三轮合成查询对照，完整结果一致：30000 条各类事件、200 窗口的 Binder/IO 查询中位数 20.664 秒降至 1.433 秒；同一 30000 调度区间快照连续查询的中位数 7.014 秒降至 0.585 秒。局部结果不能外推整批吞吐。

真实 447222101 字节 Trace 的六个完整 all-profile 深层查询，节点预算 256、深度 8，交替新旧实现两轮，完整返回内容一致。旧查询分别 33.071/50.167 秒，新查询分别 34.319/42.066 秒；首次构建未更快，实际耗时仍有波动。两侧复用同一次事实物化，物化耗时 93.274 秒，未包含解析或完整报告生成，不宣称稳定端到端提速。当前 compact_snapshot 仍扫描紧凑记录全集，是后续需要单独验证的物化热点。证据在 outputs/query-efficiency-optimization/summary.json、benchmark.json、real-query-check.json；未自动打开报告，未提交真实 Trace 或私人配置。

### 按优先级执行窗口加载和调度优化（2026-10-05）

本轮完成最高与高优先级项目：先筛选紧凑数字记录再解码、扩窗复用已解码记录、源级全局身份元数据复用，以及有界解析/查询调度和大型事实驻留限制。未增加 CLI 参数或配置项，未改缓存版本、取证范围、根因优先顺序和预算。

- `compact_windows.py` 用固定记录的 mmap 数字字段按原有窗口谓词筛选，只有选中的函数、唤醒和资源事件生成 Python 字典/解码字符串。NumPy 按块处理，有不依赖 NumPy 的等价回退。线程首次观测和进程身份仍从完整源获得，不能用窗口内首次观测替代。
- 扩窗只解码新增记录。已选记录保留原始位置，按位置恢复原有顺序；对完整窗口并集重新组装事实，保持父 ID 重编号、Binder/IO/中断端点配对、状态重分类和质量诊断。该增量实现针对解码层，数字候选选择仍是向量扫描，没有直接拼接不同窗口的业务事实。
- 全局元数据与大型窗口记录分离。驻留淘汰释放 `_query_hydration` 和选中记录，保留与紧凑索引路径、大小和时间戳关联的少量身份元数据；索引身份改变时失效。没有持久 mmap 句柄、可变全局单例或大型 Trace 的跨进程复制。
- `query_runtime.py` 独立承担调度和驻留控制，分析依赖窄 `QueryExecution` 契约。解析在途任务、查询在途任务和大型事实驻留源数分别不超过现有 worker 数；阶段沿用全局规划屏障，解析池和查询池不同时运行。查询使用进程内线程，避免向进程池序列化大型事实；不承诺 Python 字典处理随核数线性加速。
- 同内容别名共用事实时，保留原有任务执行顺序和查询互斥。仅在 query() 内加锁会让扩窗顺序不确定，所以源任务在调度入口按原有顺序串行，不同源才并行。缓存仍先按语义 key 获取租约，保持去重、返回顺序、失败不提交本批 miss、暖缓存不执行；替换调度器返回数量异常也不发布部分缓存。

验证：主回归 258 passed、10 skipped，覆盖冻结完整查询/根因输出、窗口取证、继续调查、取消/恢复、缓存和运行边界；未重新生成任何冻结基线。新增行为测试对完整窗口事实做全字段比较，涵盖长区间、零长度记录、窗口边界、全局身份、跨窗配对、父 ID 和调用者修改隔离；另验证记录只解码一次、元数据淘汰后复用、队列上限、别名执行顺序、并行批缓存失败。串行/并行完整运行的结论、发现、决策、统计和视图一致，独立目录的 catalog 随机 problem_id/problem_revision_id 不用于跨目录相等比较。

真实 Trace 447222101 字节（426.514 MiB）六个真实帧窗口、all profile 同进程对照：旧加载 43031.194 ms，新加载 6617.185 ms，约 6.50 倍；先加载三个窗口 3977.290 ms，再扩到六个窗口 2366.451 ms。完整事实、扩窗并集事实及完整查询输出均相等。查询本身旧 16576.653 ms、新 14068.683 ms。这是一次源加载/查询测试，不是稳定的批处理吞吐保证；使用已有解析缓存，没有将之前 93 秒的不同条件样本作为分母。

另执行两份相同内容真实 Trace 的完整冷应用缓存运行，8 worker、NumPy，含帧匹配、构造的用例/操作序列、应用分析、根因、统计、对账和 HTML：149333.638 ms（约 149.3 秒）。48 条真实窗口位置参与两侧分析，86 条 finding，64 次调查，24 次深查询；解析是 1 miss + 1 同内容复用。操作/用例标签是明确标注的构造序列，不能视作原始业务记录。OS 文件缓存未清空；该样本不能外推为 4000 份不同内容 sys 的处理耗时，也未与历史不同代码状态的整程耗时推导加速倍数。未自动打开报告。

证据：`outputs/compact-efficiency-optimization/real-check.json`、`outputs/compact-efficiency-optimization/summary.json`；完整运行 `outputs/cold-two-400mb-full-profile/ac80fe5720/cold-1/20261005-053941-a4b4118c`，阶段统计在同级 `summary.json`。当前完整运行深取证约 51.6 秒，仍是最大的阶段；后续中优先级汇总/报告扩展和更大不同内容样本测量不属于本轮已完成范围。

最后补充窄接口类型和调度器结果数量验证后，查询调度/缓存、运行边界、事实规划、维护和入口架构共 40 passed。与上述 258 项存在重叠，不相加统计。

### 2026-10-05 Agentic 任务首批（未完成全方案）

按任务文档 D01/D02/D06 修正信任统计并增加窄任务协议：结构化输入委托原窗口/启动实现，根因不复制；平台调度与事实查询、根因决策、报告投影保持分离。调查附带有界新事实摘要与评估，累计消耗持久化、同语义查询去重，新增支持只追加而不替换首因；只将完整签名反证标记为否定。无模型 hybrid 使用已有本地查询，不新增任意工具执行入口。

窗口任务冻结配置、所有 Python 源码身份和 Trace 内容身份；幂等提交、执行租约、旧 owner 检查点拒写、源边界取消与成功源恢复用合成测试验证。源码或输入变化要求新任务，不默默用旧检查点。现阶段仅为窗口协议，普通 Trace 统一调度、启动逐次恢复、原生调用取消及服务器吞吐仍欠缺。源码/源文件身份校验有读取成本，未拿其外推规模性能。

100 项首批回归通过。扩大冻结回归 109 passed、2 failed：预期收益口径修正使 formal 报告摘要不同（有意业务变化）；touch_context 窗口摘要差异仍待隔离，不能将其自动视为有意变化。没有重生成冻结基线。详细范围与未完成项记录在 `docs/perfsage-agentic-analysis-tasks.md` 首批实施表中。

续批修复调查故障和恢复边界：评估错误保持未知并发布持久状态，非对象工具返回不造成未捕获异常；同一动作一次调用内仅重放一次，执行预算耗尽仍允许已完成事实重放，无模型策略也保留恢复结果。策略不负责缓存或预算裁决，统一由调查循环处理。新增内存旧口径对账覆盖全部报告冻结样例，确认收益变化的精确字段边界，不改冻结原断言。123 项合成/共享分析回归通过；两项原冻结失败仍单列，不宣称全绿或全方案完成。未运行真实 Trace、模型或 Codrax，未打开报告。

### 2026-10-05 历史身份、调查改路与当前质量验收

新增持久问题修订、保守历史匹配与追加复查/归并血缘；批次 group_id 不再当永久身份。可选调查模型通过注册的有界查询能力选择下一项取证，程序验证参数、证据与上下文修订，取消、迟到、重复与失效判断保留独立记录。跨样本分组分离业务标签与机制，未验证对照不称正常；Fence 检测与应用因果关联分开，AOSP Fence 的 RS 补充证据不计应用帧影响。原始首条根因不因模型候选改变，反证要求当前机制的完整检查。

隔离源码全仓 2017 passed、21 failed、18 skipped、0 errors，源码前后 SHA 不变；核心新领域子集 58 passed，未相加。失败逐项区分环境、业务预期和契约缺口，实际 wheel 安装态 verify 的六项失败与原生六项容器契约失败均保留。touch_context 全字段隔离已经完成：还原新增时间语义/呈现观测字段后精确匹配旧摘要；正式输出与冻结基线未删改。完整命令、限制、历史迁移与产物说明见 [当前版本验收](current-version-acceptance.md)。真实模型、商用平台与更大规模尚未验收，不能以模拟调用成功替代。

### 不同真实 ftrace/sys 的冷应用缓存测量与优化（2026-10-05）

使用 F:\Pythonproject\trace 下四份内容不同的原始文件：qqmusic_trace.ftrace（426.504 MiB）、record_trace_20260929102121@141-174197374.sys（151.159 MiB）、record_trace_20260929102143@163-243352058.sys（124.711 MiB）、trace.ftrace（210.197 MiB），合计 912.571 MiB。固定 8 worker、NumPy、自动 frame_duration/60 Hz，覆盖解析、真实帧发现与匹配、应用事实、深取证、根因、统计、对账和 HTML。每轮新建独立运行目录，应用缓存为空；没有提供或模拟用例/操作序列，也没有启用外部模型、Codrax、IO 映射和二进制转换。四份均成功，160 个真实丢帧指标均已解析，160 次深查询及 64 次正常对照产生 224 条发现。

本轮修改保留规则、范围、优先级、预算、缓存版本及首因：

- sys_trace 预编译事件字段解码器，固定宽整数使用预绑定 Struct.unpack_from，避免逐事件切片和格式分支；变长字符串、不支持字段及异常行为沿用原实现。
- scheduler_episodes 提供共用闭合状态区间索引，用于文本解析和紧凑窗口中的 IO 重分类及阻塞原因关联。候选缩小后仍沿用原排名、容差、消费顺序和半开区间；重复、无序及时间回退行为有独立全扫描对照。
- 组合入口为源自持有的完整事实配置 FactQueryIndex；QueryRuntime 复用并按既有驻留限额淘汰，重入时重建。外部可变事实的原快照行为不变，索引不写入解析缓存。
- 阻塞函数区间按原顺序批量测量；同一函数调度明细复用于网络和一般状态取证。空函数集合不触发额外查询。
- StageCache 规范 JSON 只编码一次，同一字节同时计算 SHA 和持久化；暖缓存校验、租约、原子写入和身份保持一致。

三次成功端到端样本：首次原实现 394.917 秒，优化后 284.083 秒，随后在基准进程恢复修改前模块复跑为 327.340 秒。恢复只影响基准进程和其解析 worker，没有替换工作区文件。首次恢复尝试因模块路径导致配置定位失败，修正模块 __file__ 后重跑；失败样本不参与计时比较。OS 文件缓存未清空，首次原实现的读取明显更慢，所以采用后两轮已读取文件、应用缓存仍为空的对照：总耗时下降约 13.2%，解析 202.382→159.066 秒，下降约 21.4%。深取证 48.471→48.063 秒基本不变，持久化/对账/报告 26.633→27.592 秒没有改善。每源解析时长并行重叠，不能相加作为整批耗时；单次对照不能宣称稳定的生产吞吐。

修改前后 35 项业务顶层字段完整一致，比较仅排除运行身份、分析指纹、耗时/任务图等运行信息以及独立 catalog 随机 problem_id/problem_revision_id；没有排除根因、取证、决策或统计内容。两份 sys 全量解析缓存事实的规范校验和也完全相同。另对每份 sys 前 100000 条完整事件及身份上下文做新旧解码器对照，内容一致，解码分别约下降 20% 和 25%。冻结基线没有重新生成。

本轮最终相关回归 272 passed、10 skipped；差异检查通过。这是性能改动相关集合，不代表全仓历史失败已清零。仍需优化的主要方向是 sys 的 Python 事实构建及解析阶段大型事实跨进程传输，当前改动没有消除这两项，也没有将四份数据的耗时外推为 4000 份吞吐。

实测与对照：outputs/mixed-trace-optimization/summary.json、comparison-warm-os.json、decoder-check.json；各轮完整产物在同级 before、after、before-warm-os-2 目录。未自动打开报告，未提交真实 Trace 或私人配置。

### SYS 解码与调度前缀构建续优化（2026-10-05）

继续使用上一轮的四份不同真实 ftrace/sys、固定 8 worker、NumPy、相同模式和预算，所有运行目录均为冷应用缓存；OS 文件缓存未清空，未模拟或接入用例/操作文件。首先尝试 SYS 排序堆替换、公共 PID/事件格式预编译和 __data_loc 字符串解码预绑定。首次候选完整报告 351.933 秒，对照原实现 327.532 秒，退化约 7.4%，不能宣称提速。

在整批结束后对两份 SYS 各前 250000 条事件做两轮反向顺序测量，分离原实现、仅堆替换、仅解码预编译和两者组合。四种实现的完整事件与身份上下文 SHA 均相同。堆替换在第一份上的中位数 6.201 秒高于原实现 5.910 秒，最终撤回；仅解码预编译分别从 5.910→5.507 秒、7.030→6.447 秒，局部下降约 6.8%/8.3%。两轮样本仍有明显波动，不据此外推整批吞吐。原排序实现及所有既有前序修改保留。

最终保留两项：sys_trace 的格式编译阶段绑定公共 PID、变长字符串和事件语义分派，标准化事件仍为原有八字段，字段重复覆盖、错误信息、标记语法及未知格式回退不变；native_trace.StateIndex 使用 itertools.accumulate 构建同样的五份 packed array 前缀和，消除每行逐状态的 Python 追加及前缀取值。构建仍立即验证重叠、缺失字段及有符号整数溢出，没有引入延后报错、额外配置、策略分支或缓存版本。400000 行独立前缀对照三轮中位数 1.235→0.849 秒，完整数组相同，局部约下降 31%；这不等于报告下降 31%。

最终完整报告 318.954 秒，对照本轮 327.532 秒约下降 2.6%；解析 193.792→185.319 秒约下降 4.4%。深取证 50.866→57.190 秒变慢，本轮没有更改其算法；持久化/报告 27.850→23.184 秒也有波动，不将所有阶段的时间差归因于解析代码。不要把上一轮单次 284 秒与本轮样本横向或叠加计算收益。

完整对照 35 项业务字段一致，两份 SYS 全量解析事实的规范 SHA 与原实现相同；仅排除运行身份、分析指纹、任务图/计时及独立 catalog 的随机问题身份。最终相关回归 302 passed、10 skipped，包含独立前缀求和、空区间、未知状态、溢出、缺字段、同时间戳、CPU 页交错、时间回退、损坏记录时机、标记、变长字符串和冻结根因/查询输出。冻结基线未重新生成，首因、取证范围、排序、优先级和预算未修改。未自动打开报告。

证据：outputs/mixed-trace-round2/summary.json、comparison-final.json、isolated-decoder.json、prefix-micro.json；退化候选及其对照保留在同级 after、comparison.json，不用其充当提速基线。最终运行位于 after-final/workspace。下一项仍是 SYS 事实构建和跨进程大型事实传输的实测拆分，本轮尚未解决，也不宣称支撑 4000 份生产规模。
# 2026-10-05 续批边界记录

新增比较资格 `comparison_scope`、历史主动复查 `history_review`、有界结构检索 `behavior_patterns`，分别承担定量资格、已授权问题复查、候选召回。原查询/共享根因保持决策责任，任务协议冻结配置对象后交给原引擎，不另写分析流程。源码和提交时源内容身份仍校验。

有意业务扩展为 CPU 明确频率上限下降的补充证据及显式产品上下文的可比性检查；不调整首因、原始范围或原缓存版本。恢复中不存在的 `full_detail` 查询 profile 修正为既有 `all`，否则无法取得承诺的 Sleep/优先级等事实。新增查询身份包含真实 profile；不通过修改冻结基线掩盖变化。

当前仍需审计：启动逐次恢复、租约晚到产物、任务初始化中断、历史完整阴性检查和跨产品复查；结构仅检索，不应在报告称为确认根因。真实工具、目标服务器、隐藏评估尚未验证。

续批修正：普通 Trace 初始化中断已通过标记身份恢复（保留中途产物）；普通 Trace/Fence 终态产物增加发布所有权事务，普通 Trace 终态故障记录同样受保护，Startup 路径仍待接入这些边界。综合轻量回归 174 通过、2 项原冻结差异仍失败，不合并重叠测试数量，不宣称全绿。

## 2026-10-05 原始 SYS/FTrace 实测

使用 F:/Pythonproject/trace 下两份 .ftrace、两份 .sys，未修改原始 Trace，未启用 LLM/Codrax，未提供基线或 Excel，不自动打开报告。C++ DLL doctor 检查通过。丢帧正式入口采用 frame_duration、cpp、workers=2，新输出/缓存目录 outputs/rv1005，运行 real4。

目录递归扫描误纳入 .codrax/output 中三份 HTML 报告；它们均为 unsupported，没有作为 Trace 分析，但污染输入总数和终态 partial。四份有效 Trace 首次 parse 缓存均未命中，解析耗时分别约 19.940、168.860、137.024、12.973 秒（并行任务时长不可相加当作墙钟）。从 import 到 render 约 333.411 秒。文本采用 cpp_compact_discovery/cpp_compact_windowed，SYS extractor=cpp、scheduler=python，并非全链路 C++。

四份 Trace 丢帧样本分别为 24、15、10、111，总计 160，程序支持结论 158、待确认 2；以上为规则统计，不是人工真值验收。全部样本调度状态非全零，身份无重复，时间区间有效；没有基线配对，差值为空。结构检索产生 77 个候选，仍不当作确认根因。SYS 大量异步标记未配对及其他质量缺口保留，不能声称原始事实完全恢复。

同一批四文件通过 scripts/run_startup_trace.py 自动启动入口执行，结果位于 outputs/rv1005/startup。定位 QQ 音乐两次、鸿蒙图库一次、高德一次，共四次启动、32 条问题记录、errors=[]、运行状态 PASS。两次 AOSP response_us 为空，四次 complete_us 均为空；鸿蒙两次 response_us 和 first_frame_us 非空。PASS 仅表示执行完成，不能代替阶段边界或结论真值验收。启动根因逐次串行，分析阶段 320.4 秒，主进程驻留内存观察值约 4.9 GB；启动与丢帧缓存不共享造成重复首次读取，尚未解决。

本轮仅记录真实数据验证，不改业务规则、冻结输出或缓存版本。未验证基线比较、Excel 时间窗、任务取消/恢复、历史完整阴性检查、实际 LLM/Codrax、目标服务器及隐藏评估。后续优先处理目录输入污染、AOSP 桌面响应关联和启动分析资源开销。

### 验证后定向修复

目录发现的共用 IGNORED 集合加入 .codrax，正式扫描、入口预检查、任务提交冻结同时排除工具产物；显式传入 HTML 文件仍按原契约检测支持情况，真实 systrace HTML 的能力未删除。真实 trace 目录 preflight=4，不再计入三份工具报告。

AOSP 轻量启动扫描保留 launcher 输入通道的桌面包名，以点击后至应用首帧之间同包名 QueuedBuffer 的唯一进程归属确定 desktop_application_process_id；不将输入分发进程认作桌面，多个归属则不确认。共享 presentation resolver 优先使用这个进程查询既有 RS 标识链，没有归属时禁止把 Android 分发线程 PID 当桌面。真实 QQ 音乐输入分发 TID=2383、桌面 PID=9696，轻量扫描证明归属修复；response_us 仍为空，因为队列计数不作为送显时间，不用邻近时间或提交计数填充响应边界。未改首因模板、阶段定义、缓存版本或前端布局。

相关入口/任务/启动轻量回归 37 passed、3 环境警告；包含多归属、无 fence、误用 dispatcher PID 和显式文件检查反例。未重新进行全量 Trace 解析和报告生成，上一节旧报告不宣称包含本次修复。启动并发/共享缓存及完整阶段识别仍待继续实现。

### 启动事实复用与有界执行

startup_pipeline._parse_cached 在既有 parse 缓存读出及窗口物化完成后，标记本次运行拥有的不可变事实代，并借用既有 FactQueryIndex。状态算子与点/区间索引在后续查询间复用，不改外部可变 query_snapshot 输入的刷新约定，不写入根因缓存、不改原解析缓存版本。投影函数路径只计算一次，字段/顺序不变。

解析与逐次描述使用线程借用进程内事实，避免 ProcessPool 传回大型事实的序列化。共用 query_runtime.bounded_results 控制待执行数量；不同事实代可并发，同一 raw 所有者（包括路径别名）在组内顺序描述，终态结果与每次错误恢复输入顺序。同一 Trace 的索引和等待查询缓存不被并发修改。自动 SYS 发现不再逐文件串行读取；原有 trace_cache 参数贯通文本详细解析和 SYS，复用的是兼容身份的启动缓存，不声称任意帧/启动解析策略之间可以共享不兼容的缓存。

真实四文件以既有启动缓存重跑到 outputs/rv1005/startup-reuse，PASS、四次启动、32 条问题、cache_hits=4、errors=[]。分析阶段约 271.1 秒，上次约 320.4 秒；单次观察约下降 15%，不同机器负载及缓存条件，不能当严格对照或首次解析性能指标。所有 findings 完整对象、应用聚合、population_summaries、durations_ms 与上次相等。AOSP 新增的是上一批已经验证的桌面归属诊断，阶段时间未填造。

对照同时发现既有 HarmonyPresentationIndex 在同一 composition/fence 下多个桌面图层具有相同送显时间时，由 set/hash 遍历顺序选择证据块，造成不同进程运行的图块漂移。单独有意修复：保持 presentation_us 首要排序，同帧选择按 draw.start_us、draw id、node id 确定性排序；不会改变送显边界或根因。新增反向枚举反例测试。上述真实重跑在这项排序修复前完成，不宣称其图形包含最终排序修复；冻结基线未重新生成。

最终相关回归 99 passed、3 既有环境警告，包括外部/所有者索引浅层及 Sleep 深查询完整相等、同源别名串行、异源重叠、单次失败隔离、原查询冻结及启动报告行为。未改帧首因模板、分析时间范围、阶段划分、预算或前端风格。Python GIL 与全量事实驻留开销仍存在，仍不能宣称充分利用 64 核、达到生产批量目标或已实现启动逐次恢复。

## 2026-10-05 解析热点拆分与字段提取优化

继续使用四份不同的原始 Trace（两份 FTrace、两份 SYS，共 956900310 字节），固定 8 个 worker、NumPy、frame_duration 自动分析，新建应用缓存。没有复制真实 Trace、构造基线配对或提供操作/用例序列、IO 映射及外部 LLM/Codrax。系统文件缓存没有清空。

先对两份 SYS 做带 cProfile 的完整解析剖析；该计时含剖析开销，不当作生产速度。事实 JSON 展开后分别为 354239010、437563287 字节，pickle 为 198212240、243092996 字节。worker 返回到父进程取得结果约 13.83、12.01 秒，包含序列化、IPC、父进程解码与调度，不能称为纯 IPC 时间。旧 JSON 缓存校验并加载分别约 20.52、28.34 秒，因此简单改成返回引用再读旧缓存并不能提速。

按证据撤回三个候选：带校验的 pickle 文件中转总耗时 13.63–14.60 秒，原内存序列化对照 11.68–12.22 秒；函数名共享虽减少约 6% pickle 体积，但加上准备成本没有稳定收益；SYS 数值字段直通完整报告 366.43 秒，劣于本轮原代码 297.39 秒，消除元组拼接后局部对照仍未证明两份 SYS 一致受益。以上均未保留生产改动，新增内部参数与相关试验测试已撤回。没有宣称本轮已解决紧凑 SYS 或大型事实跨进程传输。

最终只保留共用 parsed_fields 的字段提取优化：预编译正则替代逐 token 的 Python 校验，键名显式限定 ASCII，空白仍采用 Unicode 语义；保留重复键、值中等号、插入顺序、非法字段拒绝和 defaultdict 行为。十类边界及 5000 组固定种子随机输入与旧语法独立对照一致；十万条字段体的局部基准中位数 0.923→0.744 秒，约下降 19.5%。不新增入口差异、规则分支、配置、缓存版本或首因变化。

最终真实批次完整报告 297.385→266.073 秒（本次单次对照下降 10.5%），解析 161.646→139.799 秒（13.5%）。未修改的调查和验证阶段也有波动，不把全部差值归因于字段解析器，也不叠加往轮单次结果推算 4000 份吞吐。四份输入均成功，160 个指标、224 条发现；36 项业务字段一致，两份 SYS 全量事实规范校验值一致。比较明确排除运行身份、分析指纹、计时/任务图及独立 catalog 随机问题身份，未更改冻结基线。

相关回归最终 313 passed、10 skipped；不是整个项目全绿声明。未自动打开报告、未提交代码或私人配置。记录与原始计时位于 outputs/parse-hotspots/summary.json、full-run/comparison-final.json、profile.json；退化候选保留测量记录，不能充当最终实现。

后续仍优先解决 SYS 紧凑事实存储、通过源引用查询以避免大对象跨进程传输，以及完整事实驻留的内存上限。必须保持事实完整性、半开区间、排序、预算、取消/恢复、缓存身份与共享根因规则，再用相同原始输入验证输出和速度。

## 2026-10-05 跨进程计时更正

本机 Python 3.8.3 Windows 的 perf_counter 进程原点不同，先前 profile.json/summary.json 中 post_worker_receive_seconds 直接跨进程相减的 12–14 秒作废；它不能用于估计 IPC 开销。新传输试验第二份源出现约 220 秒的假延迟后，最小实验验证父子 perf_counter 相差 1.630 秒，而 monotonic 差为零，已改用跨进程一致的 monotonic 重测。Python 官方文档说明 Windows 的 perf_counter 到 3.10 才跨进程统一。异常不是已证实的内存压力，先前该猜测撤回。原始证据保留，失效范围与替代证据见 outputs/fact-transport-round3/clock-correction.json。

此前完整报告/阶段时间和编解码局部时间均在同一进程内相减，仍有效；全量事实 SHA、业务字段比较不受影响。不得使用旧跨进程接收数字继续推算生产吞吐。

## 2026-10-05 SYS 临时传输编码实测与撤回

基于两份真实 SYS 的全量缓存事实，比较原 pickle、marshal 基础类型编码，以及各自 level=1 压缩。使用已更正的跨进程 monotonic，按正反顺序每种方案两次，逐次核验完整事实规范 SHA。原传输与未压缩 marshal 的接收耗时中位数分别为 8.80→7.53 秒、16.58→9.30 秒；这不是隔离的纯 IPC 带宽指标，也不是 64 worker/4000 份的吞吐。压缩没有形成值得默认采用的整体收益。

候选在独立传输模块装配，只替换 SYS worker 的临时编码，接收侧仍是原字典/列表；缓存格式、依赖身份、首因、范围、优先级和预算保持原样。候选行为回归 124 passed、1 skipped，含真实 SYS 进程传输、共享可变引用、类型/键顺序、大整数和自定义类型回退。随后运行同样 8 worker、四份不同原始 Trace 的完整报告：36 项业务字段相同，两份 SYS 全量事实 SHA 相同，四份均成功，160 个指标、224 条发现。冻结基线未更新，未自动打开报告。

完整报告总耗时 266.073→282.736 秒；文件导入/哈希 2.464→18.497 秒的变化不归因于编码器，排除该未修改阶段后分析耗时 263.609→264.239 秒，基本持平。使用前轮同输入同参数运行作为对照，仅各一次完整运行，未清空 OS 文件缓存，不能宣称编码造成全部退化或已证明端到端收益。

候选 wire 字节由 198212240/243092996 增至 226106996/278281143，约增加 14%。在较小 SYS 上额外的 tracemalloc 编码测量显示编码 4.815→3.272 秒，受跟踪的分配峰值 635716256→565269512 字节；这是编码阶段的分配，不是完整进程 RSS。尽管局部 CPU 和分配有收益，整流程未证明提速且增加传输量，因此按既定验收标准撤回，不作为默认优化。候选模块、worker 分支和新增测试已删除；engine 与本轮开始源码逐字相同，未覆盖其他未提交改动。候选源码仅存于忽略的 tmp/fact-transport-round3 供复核。

测量证据见 outputs/fact-transport-round3/summary.json、codec-prototype.json、pipe-prototype-monotonic.json、encode-memory.json 和 clock-correction.json；完整候选报告位于 full-run/after，不能称为最终启用实现。下一步仍是范围可寻址的 SYS 事实存储、小型源引用和完整事实驻留上限；单纯替换序列化方式不能解决大批量内存规模问题。
撤回后的最终相关回归：116 passed、1 skipped；候选回归数量不与最终回归累加，不宣称整个项目全绿。

## 2026-10-05 启动任务恢复与发布保护

`startup_checkpoint.py` 仅负责决策身份、无损特征键编码和取消检查；启动管线通过窄的 completed_records/on_record/cancelled/publication_guard 钩子接入，不依赖任务数据库来判根因。平台任务层装配检查点持久化与租约事务，Excel 接入层保留原发现、聚合及报告委托。成功描述在每次实例结束即保存，失败不缓存为成功；跨源可并发，同一事实所有者仍串行。最终发布先在事务外渲染，再在租约事务内进行原子文件替换，避免取消检查递归打开 SQLite 造成死锁。

回归覆盖完整决策 JSON 重放后聚合等价、成功重用、失败重试、实例间取消、旧所有者禁止写入，以及正式合成 Trace 入口在报告失败后恢复时不重复解析/描述。初始化 SQLite 并发锁只重试幂等 schema 部分，不重试事务主体。相关启动/窗口/普通任务回归 86 passed；额外初始化及重叠任务专项 12 passed，集合有重叠，不能相加。三条警告来自现有 numexpr/pandas 环境。本批未重跑私人 Trace、不调用模型或 Codrax、不自动打开报告，不修改冻结基线，不宣称全项目或目标服务器验收通过。

## 2026-10-05 Fence 窗口缺帧与未确认依赖的结论展示

按用户指定的业务变化，观测及前序搜索范围内没有可关联应用帧时，最终窗口卡片显示“未找到应用帧”；不把缺帧等同于应用未绘制，不调用缺少应用帧定位的外部补充分析。仍有前序长帧或多帧序列时沿用原分支。已确定阻塞线程但其自身根因未确认的共享标题保留“函数被线程阻塞，阻塞线程根因待确认”；D 无关联 caller 的候选标题显示“D状态增加”，不虚构锁竞争。证据状态、确定性首因、取证及统计规则不变，候选不算已解释；原始详细诊断仍可审查。窗口报告投影同步接线，避免中间结论正确但报告再次退化成通用待确认。

caller 来源检查：`native_trace.py` 的文本解析和 `trace_pipeline_vnext.py` 的统一事件重建均从 `sched_blocked_reason` 的 caller 字段读取，归属使用事件 pid，不使用 emitter TID。现有 D 片段关联在同一线程内执行；`io_wait`/`iowait` 为 1 的片段进入 IO，非 IO 的关联 caller 才供 D 根因规则使用。缺打点、目标 pid 不符或无法关联 D 区间都不能推定 caller；本批没有私人问题 Trace，未断言真实运行缺失的具体原因。

新增最终报告测试覆盖上述三类名称与未确认状态；相关窗口、补充分析、统一查询和解析回归 187 passed、10 skipped、3 条既有环境警告。冻结摘要未重新生成；缺帧标题及未确认依赖标题是本次授权的展示变化，不能作为纯结构重构的输出等价声明。不改 UI 布局，不自动打开报告。

### Sleep 被阻塞函数名修复

原 `_blocked_leaf` 排除了整帧中任何拥有子调用的节点：即使 prepare/cleanup 位于 Sleep 之外，Sleep 期间最内层的 postAndWait 仍被排除，造成有事实却显示“主线程函数”。改为在同一线程、同一 Sleep 半开区间内扣除实际子调用覆盖，按最内层占用该段的时间选择真实函数；C/S/F 和异步轨道不是阻塞调用，也不遮掉同步父函数。复用既有区间并集/差集，不增加查询或扩大取证窗口。

将真实 blocked_function_id 从 Sleep 段传过阻塞贡献聚合至共享 sleep_detail，与函数名一起保留供图证据绑定；阻塞线程排序、贡献度、首因优先级、原结论模板不变。确无可关联函数时仍保留未知，不根据线程名编造函数。新增测试覆盖子调用在 Sleep 前/后、嵌套调用排他覆盖、非调用轨道和统一查询→贡献聚合→共享根因的完整链路，确保具体 postAndWait 名称最终用于结论。相关回归 80 passed、1 skipped、3 条既有环境警告；本批不重跑私人 Trace、不自动打开报告、不修改冻结摘要。

### 第一帧上下文口径调整

用户明确仅去除“操作后的第一帧”，保留 Trace 点击/生命周期事件。取消操作名拼接规则：输入 operation_name 为 136 或点击图标都不再生成对应的“操作后的第一帧”。现有同线程、500ms 内、无中间帧约束保留，输出用实际 ACTION_UP 或 ActivityStart/Resume/Pause/Stop 点位命名，code 为 first_frame_after_event，仍是 contextual，不是确定性根因。旧结果中的 first_frame_after_operation 在报告规范化时忽略，不删除用例/操作元数据；新的事件说明通过原报告槽位展示。点击初始 MOVE、窗口首绘和 PredictionError 规则不改。此为授权业务展示变化，不更新冻结输出摘要。

### 限频与提频慢的反事实影响时长

按用户指定，CPU 上限下降补充结论名统一为“限频”；增加“提频慢”。不改确定性首因名称、顺序和供给公式。共享 frequency_effects 只负责 Running/频点半开区间交集和线性折算，补充调查负责判定及证据；普通帧通过原机制结果组合点接入，窗口及启动复用共享调查（无频点事实时不虚构收益）。

限频使用此前已记录的较高频率上限作为恢复参考，仅折算同 CPU 上实际达到下降后上限的 Running；实际低于上限不能把全部低频归因限频。提频慢要求分析范围内观察到低频 Running 及后续升频；按整个分析范围立即达到参考最高频的反事实估算，明确受限区间不重复计入提频慢。节省时长为各可折算 Running 片段 duration × (1-current/reference)，缺失频点、等待、Runnable、D、IO 不折算。两者均标注“估算”，不与供给不足收益相加。

可在配置 analysis_policy.big_core_max_frequency 指定设备大核最高频，单位与 Trace cpu_frequency 一致；普通正式入口将此窄策略传给补充调查。没有硬件配置时只能使用 Trace 观测最高频，证据明确注明“未验证硬件大核最高频”。该模型不含大小核 IPC、缓存差异，不能宣称准确模拟迁移大核的实测收益。上限下降已确认但缺实际频点时仍显示限频事实，详情注明可节省时长未确认，覆盖时长不作为节省时长。

相关共享规则/启动/证据回归 74 passed；最终频率专项 9 passed（集合重叠，不相加），含实际报告槽位中名称与节省时长、首因保持不变、限频和提频慢分离、部分升频后全窗口折算、缺失及无效频点不虚构收益。本批不重跑私人 Trace、不调用 Codrax、不打开报告、不重新生成冻结基线。三条环境警告为既有 numexpr/pandas 版本问题。

### 机制根因按影响时长筛选

按用户要求将图片编解码结论名统一为“图片解码”/“图片编码”，不将“占用分析区间”写入名称。新增共享 impact 阈值计算，默认根因影响至少 1ms 且至少占当前分析范围 10%，各具体规则已有更高的绝对门槛继续保留（例如编解码 3ms）。通过 analysis_policy.mechanism_min_impact_ms 与 mechanism_min_impact_ratio 调整；帧报告组合点及 Fence 区间使用同一门槛，共享调查中网络、频率、资源限制及依赖机制也按最终影响筛选，不以打点存在或覆盖时长冒充收益。

门槛是贡献大小的输出准入，不是统计显著性或因果证明，原有证据关联条件继续保留。低影响调查进入 mechanism_impact_below_threshold 诊断，保留测得影响与要求的门槛；Trace 原始事实不删除。零收益或收益无法估算的限频事实不再占用根因槽位，明确限制事实仍可在调查诊断与原始 Trace 中审查。确定性首因、分析范围、查询预算、缓存身份和 UI 布局不变。此为授权业务输出变化，测试显式检查小影响被抑制及门槛配置，不重新生成冻结摘要。

相关轻量回归 186 passed、3 条既有环境警告；最终编解码名称统一后的机制专项 76 passed（重叠集合，不相加），diff 检查通过。本批不重跑私人 Trace、不自动打开报告、不调用模型。

### C/S/F 点位根因排除

按用户要求，计数器 C 与异步生命周期 S/F 不作为同步函数负载、阻塞函数或 Java 锁根因，也不进入启动函数特征及分组函数候选。共享语义判断从局部 Trace 展示模块提取到纯事实契约；函数核算依赖传入的窄资格判断，保持无查询/决策依赖。标记包装下的真实同步调用保留，标记本身不扣减父函数独占耗时；原始事实不删除，标记独有证据仍为不足。查询、根因缓存及启动完成记录身份更新，避免重放旧判断；旧报告需要重新分析，错误标记首因及相关影响统计会随新判断改变。

新增 19 项行为测试全部通过；相关根因、查询、启动和恢复回归为 128 passed、1 failed，额外普通帧机制、Fence 和启动等待入口为 100 passed。失败为既有冻结摘要未包含此前新增的 blocked_function_id 空字段；24 个无标记样例关闭本次过滤后输出完全一致，仅移除该字段后冻结摘要全部匹配。保留原失败、不重新生成冻结基线。复现命令及产物见 docs/non-stack-marker-root-exclusion.md。本批未使用私人 Trace，不自动打开报告，不调用模型。

### 恢复 jank_event_sync 显式检测模式

按用户确认恢复专用输入策略：默认 jank_frames 严格大于 6；分析范围为所属完整 AOSP doFrame 结束时刻向前 jank_frames × 16ms，不再用 60Hz 周期替换固定 16ms。阈值及单位时长集中在 jank_detection.jank_frames_gt / jank_frame_period_ms 配置，CLI run/import 委托同一模式集合，不增加新根因、报告或解析器实现。原 trace_marker 等五种模式保留，默认 external 不变。

同线程栈关联优先，只有唯一包含打点的 doFrame 才允许无栈兜底；未关联打点、无效严重程度、低于门槛都有诊断，不把 appid 或载荷时间冒充应用线程/帧边界。解析后的帧指标复用主线程查询、同进程同 VSYNC RenderThread、Sleep 依赖和共享机制补充。影响帧数每个关联应用帧为 1，排除 android.anim 与 C/S/F 非调用打点。索引按线程构建，避免每个事件重建全量 id 表；根因热路径与并发上限未改变。

指标规则版本包含门槛和固定单位，检测版本更新避免重放旧的事件定义；属于授权业务恢复，不重新生成冻结摘要。新增目录 CLI→帧检测→共享 RenderThread 证据→report.html 回归及门槛/关联/配置矩阵；不使用真实 Trace、不自动打开报告。

恢复模式相关轻量回归 72 passed，3 条既有环境警告；不进行缓存命中速度实验，不重新生成冻结基线。

### Excel AOSP 启动与共享 Sleep 结论对齐

时间窗输入发现只提供应用归属和里程碑，删除兜底入口自建的 android_flow，由既有启动分析/报告投影产生官方执行流程及阶段交互。sys 容器中有 Choreographer#doFrame 等 AOSP 实证时不按文件后缀误判为鸿蒙应用。桌面响应优先保留 RS/Fence 关联；AOSP 无该关联时允许唯一、同进程且完整的 launcher swapBuffers 结束作为明确标注的兜底响应边界，不使用 input dispatcher 的 swap，不宣称它是物理送显时间。多个桌面候选或无提交证据时仍保留未观测，不为补齐图表伪造边界。

启动 Sleep 沿用 query_snapshot 和 analysis.analyze_observation 的多级唤醒、排他贡献及阻塞线程确定性根因规则，未新写 Sleep 算法。修正 startup_wait 只读取 thresholds 的问题：同时继承 analysis_policy，显式非空 thresholds 覆盖；采用共享 results 结论投影，不依赖 sleep_detail.cause 的旧浅层文字。完整调用仍跨阶段分析后按重叠关联阶段，取证范围、预算和普通帧首因模板不变。无支持证据的等待仅保留诊断，不能作为已定位根因。

Excel→Trace 解析→共享 Sleep 决策→三阶段与交互报告回归验证了 postAndWait 被 worker 阻塞、decodeImage 高负载；多级依赖、跨阶段完整调用、无唤醒证据、预算上限及配置继承也纳入轻量回归。测试检查报告交互绑定，不等同于浏览器点击验证。未使用内部真实数据，未打开报告，未修改冻结基线；已生成的旧报告需要重新运行生成。

### 鸿蒙采集北京时间与操作范围对齐

按用户明确的本批文件语义，文件名 @ 前的日期按 UTC+8 解释为开始抓取的墙钟时间，@ 后数字不参与换算，不推算为设备开机时刻。新 trace_clock 窄接口保存各来源独立锚点，Trace 帧时间与根因取证仍保留开机累计时间。scope_catalog 可返回 time_domain=unix 的北京时间转换微秒，旧 trace 微秒序列兼容；匹配仍要求完整半开区间覆盖、目录/侧别一致及无同范围冲突。

时钟同步载荷按 OpenHarmony MarkClockSync 的实际 print/tracing_mark_write/trace_marker 封装解析，Unix 毫秒按事件自身 Trace 时间配对；parent_ts 或函数名不能冒充墙钟证明。原生快速索引及大文件窗口保留窗口外同步点，偏移极值占常量空间并检测迟到冲突。文件名只有秒精度时计入覆盖不确定性；第一事件仅给出近似时间和 scope_candidates，不进入确定操作 scope 或确认统计。解析器缓存版本更新，旧报告需重新分析，原生代码需重构建；测试使用独立库，不覆盖原 build 库。

相关专项与契约 44 passed；最后加强无效字段验证后的单独时钟矩阵 29 passed（重叠，不累加）。原生/SYS 回归含新负例为 88 passed、6 个既有容器类型断言失败；8 个规范化数值/顺序对照通过，保留原失败。额外查询冻结摘要失败仍保留，不重新生成基线。复现命令、环境及产物见 docs/trace-clock-scope-alignment.md。未使用私人 Trace，不自动打开报告，商用设备时间关联待验证。

## 2026-10-05 SYS 事实存储、批量驻留与帧标记匹配

新增 fact_record_store.py 负责派生 SQLite 分块存储、只读序列/映射视图、原子发布与校验。引擎仅组合解析结果和存储引用，SourceQueryRuntime 通过窄的 acquire_read_cache/release_read_cache 能力控制驻留；根因规则不依赖存储、CLI 或报告格式。原始 StageCache 的格式、版本、依赖键、预算和完整事实校验保持不变，新增 identity/stored_identity 仅复用已有身份表达式并读取已验证结果的元数据。冷、热表示分开保留原 tuple/list 类型。派生文件损坏或不可用时回退原验证缓存。

真实对照使用四份独立原文件：qqmusic 426.5 MiB ftrace、另一份 210.2 MiB ftrace，以及两份 151.2/124.7 MiB SYS，共 912.57 MiB。固定 8 workers、NumPy、frame_duration/60Hz、空应用缓存；没有操作/用例目录、IO map、外部模型、Codrax 或跨采集基线配对。源代码快照固定当前业务规则；操作系统文件缓存未清理，每个变体只有一轮，不能外推为 4000 份或 64 核/128GB 生产吞吐。

强制存储候选完整端到端为 606.362s，基线 588.207s，慢 3.09%；排除导入/哈希后为 603.457s 对 570.692s，慢 5.74%，不能称为提速。解析阶段 354.291s -> 309.303s，但事实准备 59.796s -> 101.185s，后续阶段仍有额外开销。完整报告的 36 个业务字段相等（仅排除执行身份、耗时与随机目录 ID），160 个指标全部解析，224 条观察一致。两份原始 SYS 解析缓存及派生存储还原后的完整事实 SHA 均相等；原先数百 MB 的进程传输对象被每源 425 字节引用替代，派生文件约 58.7/48.1 MiB。这些传输与结构证据不是整批 RAM 峰值测量。

初次候选因临时路径 261 字符超过 Windows SQLite 路径限制而回退，不能列为启用后的效果；随后启用候选 702.419s 也不能列为最终优化。保持失败记录，不重写测量基线。存储位置缩为 stage-cache/fact-records/<完整语义键>.<cold|warm>.sqlite。热点分析发现单份 SYS 原每 owner 打开连接：约 1.9 万次连接、事实加载约 39.06s；改为每事实族顺序读取后约 10.83s。取消、完整行数、块顺序与类型仍检查。该 cProfile 子流程不是端到端报告计时。

官方帧标记匹配去掉每次循环的后缀字符串拼接，仍仅接受精确名称、空格参数和左方括号参数，保留原顺序、strip 和大小写语义；未添加可变全局缓存。该优化与存储改造均不改变帧识别或首因策略。

最终组合入口只在 observed SYS 源条目数超过已配置 workers 时启用派生存储；来源别名计入，因为热缓存可产生独立事实映射。小批量仍直接使用原解析结果及原验证缓存，避免强制存储候选的额外开销，不新增参数或配置，也不按机器硬件自适应。冷解析、热命中、共享内容别名、返回顺序及失败重试沿用同一组合点。上述 606s 是选择策略之前的强制存储对照，不是最终默认策略的吞吐测量。

正常派生存储可用时，父进程先保留轻量视图，完整已知事实族只在查询租用源时加载，并随原驻留上限淘汰；不是只读取查询窗口。解析 worker 仍生成完整事实，原热缓存校验仍加载完整 JSON，元数据及小块缓存也有常驻成本，故障回退可能重新保留原始事实；尚未实现或验证严格字节上限及 4000 份 RAM 峰值。下一步应将窗口取证接入范围可寻址读取，同时完整保留跨帧调用、长父调用和调度/频率前序事件，不能缩减证据范围来提速。

最终相关回归 217 passed、1 skipped、2 failed。两项失败是现有并行业务修改造成的冻结差异：query 中 Sleep 段 blocked_function/blocked_function_id 从空值变为实际函数绑定；analysis 的 blocker/linux_sched_lower_number_is_higher/110/120 摘要不同。用旧查询实现对照后查询摘要通过、阻塞根因摘要仍失败，本轮存储前后真实报告全部相等。未重写冻结摘要或覆盖其他未提交改动，不宣称全项目全绿。存储选择、冷/热缓存、别名、取消、损坏回退、半开区间、长父调用、连接数和官方标记边界均通过相关测试；三条警告来自既有 numexpr/pandas 环境。

证据：outputs/sys-record-store/summary.json、full-run/comparison-after-final.json、full-run/{before,after,after-enabled,after-final}/summary.json，以及固定源码清单 pinned-code.json。原 Trace 仅只读使用，没有复制或提交私人 Trace，不自动打开报告。

## 2026-10-05 启动时间窗五份 Trace 耗时入口检视

用户报告远端给定时间窗分析五份 Trace 约十分钟，本机没有这次运行的阶段日志，不判断具体耗时占比。代码确认 run_startup_rows 的 by_trace 应用定位循环串行，不使用 trace_workers；ftrace 先全文件 scan_startups，定位失败才经 _parse_cached 取得事实。该事实未通过已有 preloaded_facts 传给 run_startup_analysis，后者再次扫描文件生成 SHA、读取并完整验证解析缓存，再执行 _startup_facts 投影，并不一定重解析原 Trace。SYS 首次解析仍为完整输入；windows_us 仅在 compact text 事实物化分支生效，启动投影还遍历函数和调度区间并为函数重建祖先路径。

后半段已有 ThreadPoolExecutor（源解析和独立事实所有者的实例分析），没有启动入口的 ProcessPoolExecutor；常规 CPython 的 Python CPU 热点受 GIL 限制。CLI 配置 workers 会传给 trace_workers，而直接调用 run_startup_rows 的默认值为 2，不能把所有入口都说成默认只跑两个。startup_trace 诊断是在前序定位结束后才创建，遗漏前序定位的阶段计时。普通批量入口的 SYS 引用/驻留选择未接入 _parse_cached，不能用普通批量测试代表启动窗口入口。

用已有无 launcher 标记的合成集成测试加只读调用观测，确认同一 Trace 依次在 window_application_location 和 startup_trace 调用了两次 _parse_cached，第一次 cache_hit=false，第二次 cache_hit=true；完整启动报告断言通过。证据在 outputs/startup-window-audit/<本次随机目录>/audit.json，不把小样例耗时当作真实五份 Trace 测量。未改生产代码、冻结基线或任何其他未提交修改，不打开报告。

优先改造方向：在既有源调度组合点统一定位与分析的有界调度、复用已加载事实，缓存每源 guest 定位结果；再测冷/热解析、事实投影、等待根因和报告的完整阶段时间。是否采用进程或紧凑窗口事实应由 CPU/RAM 测量决定，不能直接增加线程或剪掉窗口外依赖、祖先调用与调度前序事件来提速。重构需要验证选择范围、缓存身份、返回顺序、预算、取消、恢复和报告等价。

## 2026-10-06 自建多用户工作台设计

按用户最终要求仅编写设计，将实现与本机试部署交给其他 Agent。新增 [工作台方案](perfsage-workbench-design.md)及 [W00—W07 实施任务](perfsage-workbench-tasks.md)，同步文档导航和旧 D02/D13 的托管边界。首版为回环地址的单机多用户服务，使用项目隔离、后台准备与分析、既有任务检查点以及授权报告/证据访问；通过本机验收后再开放内网。方案不声明现有服务已经具备这些能力。

静态核对当前任务 facade、同步提交哈希、worker 租约、报告链接和旧 API；独立审阅补充取消/撤权与提交竞态、报告直接 URL 的沙箱、会话退出与后台执行分离、完整备份范围及共享文件所有权。只检查文档链接、任务覆盖与格式，不运行分析测试、不安装依赖、不启动服务、不建立账号，不读取真实 Trace 或私人配置，未修改生产代码或冻结基线。

## 2026-10-06 工作台实施与合成验收

用户随后要求按 W00—W07 任务落实。新增 `perfsage/workbench` 的服务库、认证/项目权限、流式接入与不可变清单、持久调度与 Windows 受管进程树、报告/证据授权投影、静态界面、交互管理 CLI 和 workbench 可选安装包。W07 仅运维配置校验与内网模板，未开放网卡或防火墙；正式用户工作区未代设密码。

既有分析仅增加公开 request 查找/lease_active 协议字段及安装态 Startup 静态资产 fallback；独立托管模块不进入分析源码修订摘要。未创建新的根因规则，未修改首因、排序、分析范围、预算或缓存版本，未更新冻结输出。源代码 Startup 四种合成 HTML 逐字相同；三类实际安装 Web/direct 业务对照通过。下载访问投影移除本机路径导航和原 evidence_refs，保留分析业务值及覆盖缺口；这项访问变化单独记录。

完整工作台回归 129 passed/1 skipped；末次静态反馈和规模工具修改另作有针对性的复验。全仓实测 2365 passed/38 failed/19 skipped，38项在改造前HEAD复现；显式原生对照129 passed/6 failed，6项也在HEAD复现。三类真实执行/杀树/调度器重启/取消恢复/部分失败、JSON/Excel和指标输入、真实预算省略、21产物完整备份恢复，以及两个浏览器会话及运维停止分别记录，不以HTTP 202或fixture代替后台执行。

实施契约、完整可复现命令、运行环境、性能工况和产物位置见 [工作台使用与验收](workbench-acceptance.md)、[回归失败核对](workbench-regression-audit.md)及 [工作台接口契约](workbench-contracts.md)。真实商业Trace/模型/内部工具、深度取证中间检查点崩溃、浏览器文件选择器人工上传和实际内网部署仍待验证；未读取私人配置或真实Trace，临时浏览器服务已关闭。所有数据库、合成Trace、日志和安装验收产物保留在ignored outputs，未提交。

## 2026-10-06 任务平台功能复查

根据用户要求对照 GitLab/Kubernetes 公开任务合同审查工作台。修复 preparing 不在取消和运维停止允许状态的问题；取消意图不提前变为退出完成。前端接通已有 rerun，保留原结果另建任务；详情与产物自动轮询，有项目/选中任务/详情修订隔离；按钮防并发，同表单及重跑请求保留内存幂等键。增加服务库只读、最新20次attempt投影，不公开进程身份/日志路径。未改引擎分析、预算、缓存或冻结基线。

全工作台复验136 passed/1 skipped（123.11秒），五种重跑终态另外针对性验证；新 wheel 隔离安装验证，不热替换用户正在运行的服务。成熟平台仍缺的上传续传、跨页面提交对账、脱敏诊断、产物整包/保留和真实环境恢复等见 [平台缺口核对](workbench-platform-gap-audit.md)，不把尚未实现的能力列为通过。

## 2026-10-06 登录身份保留，去除角色与成员权限

用户明确选择所有登录用户访问全部项目、任务、报告和原始Trace。移除成员/角色和任务创建者操作限制，工作台入口、上传落盘、后台执行和报告发布一致采用有效登录身份；旧users.admin/members元数据不参与判定，新项目无成员记录，成员/角色旧接口410。界面移除成员管理/管理员选择，账号和服务操作不再按角色区分。身份审计、账号禁用、CSRF/Origin/Host、文件来源/摘要、取消意图、当前attempt、累计预算和租约保持；恢复保留原creator、记录resume_actor。schema无需迁移，不删除旧判断或改分析首因/输出/缓存基线。

这属于用户授权业务变化，旧隔离/撤成员角色测试改为共享与禁用账号的行为验收，初轮20项旧预期失败保留产物。最终完整工作台132 passed/1 skipped（117.32秒）、隔离wheel54 passed（83.47秒）。三类真实合成分析完成后由无成员账号HTTP下载报告及原始Trace，断言不重分析或新增任务；跨账号取消/恢复/重跑保存新操作身份。详见 [当前共享访问合同](workbench-shared-access.md)。未热替换正式运行服务，需停服更新；全仓/规模/真实团队UI未重测，已有失败仍保留。

## 2026-10-06 400MB Trace 上传被拒绝

旧默认单文件256MiB无法接纳用户约400MB ftrace。将默认提高至1GiB，项目总容量2GiB保持；反向代理模板同为1024m。登录后的capabilities公开实际部署input_limits，UI显示上限并在传输前拒绝超限文件。保留可覆盖部署配置、流式落盘/摘要/容量/中断清理，不改变分析资源、根因规则或预算。使用401MiB合成内容按1MiB块真实写盘并核对登记size/hash；未读取、上传或分析用户qqmusic真实Trace。相邻接入/HTTP/UI/部署验证产物为outputs/workbench-local/workbench-large-upload.xml，安装态单独记录。

## 2026-10-06 Linux内网HTTP门户交付

用户指定Linux内网、无域名、IP部署时提供、不能访问服务器，明确先HTTP后续再确认HTTPS。增加显式allow_intranet_http配置，仅固定RFC1918 IPv4与Host/Origin允许未加密入口；原HTTPS/默认回环行为保留，服务器后端仍仅回环监听。修复普通HTTP上下文没有crypto.randomUUID导致提交/重跑/报告装载失败，使用getRandomValues生成同强度随机UUID，不改幂等身份语义。

deploy/workbench-linux提供配置生成器（拒绝非私网/注入/覆盖旧输出）、首次安装脚本（不启动服务/不改防火墙）、systemd、Nginx流式1GiB上传模板、交互只读验收、账号初始化/备份/升级说明。scripts/build_workbench_linux_bundle.py核对当前wheel工作台源码并打包明确文件及SHA256SUMS，不带真实Trace/配置/数据库。没有远程部署、变更本机服务或开放网络。

完整工作台154 passed/1 skipped（146.55秒），隔离wheel54 passed（39.59秒）；Git Bash安装脚本语法和Python编译通过，zip逐文件/CRC校验。测试覆盖真实app.js无randomUUID上下文、HTTP-IPCookie/Host/Origin及Linux配置生成；Linux安装/systemd/真实Nginx/第二台机器仍待实际验收，未用模拟通过代替部署成功，未重跑整仓/规模或改冻结输出。详见 [Linux HTTP门户交付](../deploy/workbench-linux/README.md)。

### 2026-10-07 工作台视觉层级

仅调整工作台 HTML/CSS：品牌栏、项目选择、导航、输入卡片、列表、详情、对话框与窄屏布局。控件 ID 和 JavaScript 行为保持不变，分析入口、原始根因顺序、预算、缓存身份与统计均无变化。复用现有样式层，不引入第三方前端依赖。现有 web/app 回归 28 passed；合成工作区完成桌面及 390px 窄屏视觉核验。Linux 打包同时校验 CSS 与 wheel 一致。

### 2026-10-07 缓存序列化与工作台内存失败诊断

StageCache 将 canonical JSON 写入和 checksum 校验统一为流式片段，避免保留整个序列化字符串及 UTF-8 副本；缓存身份、字节、预算、分析规则和半开区间未改。补充 canonical 兼容、NaN 写入失败保持旧产物、临时内存上限测试。工作台在 worker/app 组合入口投影引擎的稳定错误分类及覆盖计数，旧失败记录只读补诊断；存储、根因判断和报告规则不混入 UI。源码相关 192 个不同测试通过（191+一个环境 skip 补测），真实同输入冷暖复查均在默认 2 GiB 上限完成，峰值约 701/684 MiB，较此前失败运行 1605 MiB 下降约 56/57%。安装态补建原生库，原来自动发现缺失会启用高内存 Python 路径；当前服务仍使用原启动命令。细节、取证限制、复现和产物见 workbench-acceptance.md 的同日内存修复记录。未改冻结基线、首因规则或已确认影响统计。

### 2026-10-07 工程平台界面简化

仅变更前端呈现：移除装饰与宣传标题、收紧间距、简化页签列表，前置产物下载，折叠资源 JSON。保留全部控件 ID、服务请求与分析统计语义。web 回归 8 passed，当前服务实际桌面及390px布局核验通过。静态资源更新未重启分析服务。详见 workbench-acceptance.md 的同日界面记录。


### 2026-10-07：统一历史任务首页

- 登录后默认显示全站历史任务，按创建时间和任务 ID 倒序分页；不再要求创建或选择项目。新建分析提供已有数据选择和新 Trace 导入入口。所有登录用户继续共享访问，操作人审计、CSRF、会话检查保持有效。
- 新增经过认证的 `/jobs`、`/datasets`、`/profiles`、`/roots` 读取接口，以及需要 CSRF 的 `POST /workspace`。工作区 ID 保存在既有 settings 表；首次使用在 BEGIN IMMEDIATE 事务内复用最早的现有归档，空库只建立一次共享工作区。重复访问、多个账号并发访问不重复建立。没有移动资产、修改旧任务判断或改变历史运行选择。
- 新上传使用固定工作区；选择旧数据时由数据的 project_id 自动路由到原归档范围，保留原分析配置与执行工作区约定。不同旧归档的数据联合提交仍须分别分析（前端明确报错，后端保留同范围验证），不通过迁移或复制大型 Trace 绕过此约束。模型、分析规则、缓存版本未修改。
- 旧报告在线证据下载使用报告所属任务的 project_id，避免汇总页面误用当前上传工作区。历史分页去掉前端 200 条截断并保持倒序、去重；查看任务不会触发重新分析，报告不会自动打开。
- 验证：`PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_app.py tests/test_workbench_auth.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/portal-home-regression.xml`：44 passed。
- 下游：`PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_web.py tests/test_workbench_execution.py tests/test_workbench_artifacts.py -q --junitxml=outputs/workbench-local/portal-downstream-regression.xml`：27 passed（与上一组重叠 8 项）。新增合成验证涵盖多归档分页、未登录拒绝、CSRF、空库并发建立、持久身份、旧数据自动路由、跨归档拒绝和 250 条前端历史保留。
- 已确认本地无活动任务后，安装新 wheel 并重启 8765 服务。安装文件与源文件逐字节相同，health=ok，原有 5 条任务保留，原生 DLL 仍可发现。浏览器验证默认历史页、新建分析、既有报告下载链接；没有提交真实 Trace 新分析或自动打开报告。
- 交付：outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl 与 outputs/workbench-local/perfsage-linux-http.zip；ZIP SHA256=3ed1b10aea6c06f28f94b123c64c8286df92040375d3f78adefda48eeb66864f。Linux 内网部署仍待真实环境验证；全仓既有失败未通过更新冻结基线消除。


### 2026-10-07：分析配置的对外名称

默认配置统一显示为“默认分析”，不在用户选项中区分有无模型。前端兼容旧名称“基础规则（无模型）”，仍提交原 profile_id；新初始化配置使用新名称，已有配置不重建、不修改 config/revision/历史任务。basic_profile 只将全局旧名称或新名称视作默认配置，避免同名项目配置阻止建立全局默认配置。

验证命令：PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_cli.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/profile-label-regression.xml；11 passed。浏览器已确认显示“默认分析”，本地安装态静态文件同步，无需重启或重跑分析。wheel 与 Linux HTTP ZIP 已更新，ZIP SHA256=be1088d7a574c72b8ebd85ed365efd721e2d127db7c3803376edb7b183c284b6。

这次只修改产品显示名称；默认后台配置仍未启用 LLM，未配置模型服务，也未将规则分析宣称为实际模型调用。真正启用模型须配置既有模型服务并单独验证调查行为。


### 2026-10-07：Codrax 槽位与实际占用展示

首页新增 Codrax 槽位面板，登录后通过 GET /api/workbench/v1/codrax/slots 读取，随现有前台 4 秒、后台 15 秒轮询刷新。槽位来自既有 profiles.config 中 codrax.executables，以及活动任务冻结 configuration 的执行器列表；没有读取私人外部配置、执行 Codrax 或改变模型启用状态。

新模块 workbench/codrax_status.py 只负责配置与进程事实的只读投影，未改分析规则、缓存版本、委托准入、进程调度或槽位资源预留。先校验服务 worker 的 PID 与创建时间身份，再观察其子进程的注册执行器路径、cwd 和参数固定前缀；普通规则解析进程不算 Codrax 占用。解释器执行器须匹配固定调用前缀，以免共享 Python 被误判为工具执行。停止请求仍有工具进程时保持占用；恢复待确认、PID 复用、权限不足、同路径多槽位无法区分时显示未知。确认的占用返回关联任务 ID，可直接查看详情。

状态包含 busy（分析运行占用）、idle（工作台空闲）、unknown（占用状态未知）、disabled（未启用）、unavailable（不可用）；无配置与配置读取不完整分别说明。API 不返回 executable/cwd/命令行/配置凭证，仅返回槽位名称、不可逆配置身份、状态、配置 ID、任务 ID 和采样时间。网络读取失败会清除旧槽位展示并明确无法确认占用，不沿用旧空闲状态。

范围限制：这属于工作台持有的分析进程树采样，不宣称整台服务器或外部 Codrax 服务全局空闲；独立启动的 Codrax 不在此次关联范围，短暂调用可能落在采样间隔内，也不是排他槽位锁或排队预留证明。真实 Codrax 尚未在该服务注册，当前页面显示“当前未配置 Codrax 槽位”。没有将未配置假装为空闲或模型已启用。

验证：PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_codrax_status.py tests/test_workbench_app.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/codrax-slot-regression.xml：36 passed。最后配置身份校正后，槽位与前端专项复跑 13 passed，产物 codrax-slot-final-regression.xml（与前组重叠，不累加）。合成矩阵覆盖无配置、空闲、普通分析不占用、实际工具运行、停止中未释放、终止后释放、未知与歧义、缺文件、禁用、坏配置、读取失败和认证保护；实际启动短时 Python 子进程验证同解释器参数区分及 PID 身份校验，没有调用真实模型。

确认无活动任务后更新 wheel 并重启本地 8765 服务，安装文件与源文件一致，health=ok、原生后端可发现。浏览器确认槽位面板与原历史任务共存，截图 outputs/workbench-ui/codrax-slot-status.jpg。没有重跑真实 Trace、自动打开报告、修改历史结论。Linux HTTP ZIP 已更新，SHA256=0d7e29b2e851286c67b35b862c591accab1b307eb2f43f296397e792ea1a9541；真实 Codrax 接入及 Linux 进程权限/终止关联待真实环境验证。


### 2026-10-07：补齐已安装 Codrax 的发现

用户指出现有 Codrax 未展示。查明服务环境 PATH 中存在 Codrax，但默认 profile 的 codrax.enabled=false、executables=[]；上一版只投影已登记执行器，错误地将“未登记”展示成没有 Codrax。现补齐服务 PATH 的只读发现，使用 shutil.which('codrax') 与文件存在性检查，不执行工具、不读取 provider 私人配置、不自动启用或修改分析配置。与登记执行器按规范化可执行路径去重。

发现项显示“已发现，未接入分析”，附独立运行/当前无运行进程/运行状态未知；只读进程名称与精确 exe 路径，不读取独立进程的命令行。权限不足保持未知，同名不同路径不误认。已登记槽位仍通过工作台进程身份与工具参数关联占用任务，独立进程不冒充分析任务占用。发现范围为运行服务自身的 PATH，其他机器或不在此环境的安装仍须登记。

测试：codrax-discovery-regression.xml：17 passed（槽位与前端）；codrax-discovery-api-regression.xml：23 passed（API）；codrax-discovery-process-regression.xml：10 passed（与前组重叠 9 项）。覆盖未登记工具发现、空闲/独立运行/未知、配置不改写、重复发现去重、同名异路径与权限拒绝。未执行真实 Codrax 分析。空闲服务已更新安装并重启，安装文件与源码匹配，health=ok，当前实际发现 1 个环境槽位。

wheel 和 Linux HTTP ZIP 已同步更新，ZIP SHA256=15d79527bc701eaf707e2a670e8bfa7e142facad0cf8bd35b51f04b02d80b38f。浏览器结果见 outputs/workbench-ui/codrax-discovered-status.jpg；Linux PATH/权限与真实工具接入仍待实际环境验证。


### 2026-10-08：Codrax 槽位改为分段色块

用户要求去掉常驻状态文字，使用类似繁忙程度的颜色条块。槽位保留名称，状态改为八段指示块：busy 橙色实块、idle 淡绿、环境发现但未接入为蓝色虚线、独立运行黄色、未知灰蓝斜纹、禁用灰色、不可用红色斜纹。状态详情进入 title/aria-label；配置数量和采样文字仅屏幕阅读器可读。占用时“查看任务”保留，任务 ID 放入提示。读取失败显示未知斜纹，避免以空白或旧空闲状态冒充可用。

色块是离散状态指示，不表示实时利用率百分比或剩余容量；没有改变槽位发现、配置、进程事实查询或分析执行。前端 DOM 行为测试 8 passed，产物 outputs/workbench-local/codrax-color-block-regression.xml，实际浏览器截图 outputs/workbench-ui/codrax-color-blocks.jpg。安装态静态资源已同步，无需重启服务或重新分析。

wheel 和 Linux HTTP ZIP 已更新，ZIP SHA256=46dd3175f9649ae353e3f16aa7bb718c7bf23c9f0aa37649a35480f5a571ca3e。当前实际槽位为已发现但未接入，使用蓝色虚线块显示，未伪造繁忙度。Linux 与真实模型调用验证范围维持此前说明。


### 2026-10-08：槽位统一绿闲红忙

按用户澄清，槽位空闲统一绿色，繁忙统一红色。PATH 发现的 Codrax 无进程时同样显示绿色，独立运行同样红色；是否接入分析仍在悬停与无障碍说明中保留，不再影响其运行状态颜色。未知继续灰色斜纹，不转为空闲。仅修改视觉映射，未启用模型或改变查询/统计口径。

前端测试 8 passed（codrax-red-green-regression.xml），覆盖已登记占用及发现项空闲/独立运行映射。安装态静态资源已同步，浏览器核对实际当前 slot-idle 背景 rgb(53,165,104)，截图 outputs/workbench-ui/codrax-green-idle.jpg。wheel 与 Linux HTTP ZIP 已更新，ZIP SHA256=7df7d0f7beea13b54d3f1e587243e3972632e7824c97ad551bfb023ffb92d48f。


### 2026-10-08：每个 Codrax 一个块并绑定实际执行槽位

用户明确一个 Codrax 代表一个槽位，不使用模拟繁忙度的八段条。前端改为每个槽位一个色块：空闲绿色、实际执行红色；未知/禁用/不可用保持有区别的灰色/斜纹状态，避免未知变为空闲。槽位名称及悬停说明、占用任务详情入口保留。一个执行器仅生成一个块，不生成虚构利用率段。

核对 runner 的 ThreadPoolExecutor，每个 endpoint 从共用 queue 领取单帧任务；先前仅按 exe/cwd/参数推断，在同 exe 多槽位或 runner 实际 cwd 回退到 Trace 目录时可能无法关联。现新增独立 codrax_runtime.py：Popen 创建后记录 endpoint_id、PID 与创建时间到该调用目录 codrax-runtime.json，communicate/取消/超时结束时清理。监控失败不影响执行、取证、结果准入或 cache 命中；未改既有分析/统计/委托预算和缓存语义版本。没有引入新的全局槽位锁、改变运行并发或将排队视为占用。

工作台投影只读取对应 job 注册 engine_run_id 下的受限 telemetry 文件，再与该任务身份校验过的实际进程树核对。记录匹配时以 endpoint_id 确认具体槽位，共用同一个程序仍可一红一绿；进程已退出或 PID 身份不同不接受旧记录。旧执行器无 telemetry 时保留原进程探测兼容，歧义保持未知，不虚构具体槽位占用。PATH 发现但未登记项仍展示实际进程空闲/运行，未擅自启用其分析配置。

验证：codrax-slot-binding-regression.xml：51 passed（槽位、UI、vnext Codrax、Codrax 执行），codrax-slot-scheduler-regression.xml：35 passed（工作台调度与执行）。新合成测试覆盖两个配置槽位、一红一绿切换、相同 exe 与参数通过执行记录区分、实际进程退出后释放、状态身份稳定、遥测失败不改变执行及异常清理。真实 Codrax/模型行为仍待接入后验收；没有提交真实 Trace 分析或修改冻结输出基线。

确认本地无活动任务后更新 wheel、重启服务，安装文件逐字节匹配，health=ok。实际页面当前一个已发现 Codrax 对应一个绿色块，截图 outputs/workbench-ui/codrax-single-slot.jpg。原任务、报告及私人配置未改。核心 runner 增加监控代码，既有 engine revision 自动校验会识别代码变化；旧引擎任务续查仍遵循版本检查，不绕过身份契约，可明确重新分析。

Linux HTTP ZIP 同步更新，SHA256=2a7f1ba8ddb7bc409d9749705a2c387ab69c1a0fbac2baaeb1c62a7e92a18291。Linux 多执行器真实调度、进程权限与崩溃记录状态待实际部署验证。

### 2026-10-08：Dagster 风格运行工作台

工作台首页改为全局任务表格、服务端搜索/状态筛选和独立详情抽屉；报告入口前置，提交/取消/恢复/重新分析沿用既有运行契约。列表仅新增提交人、Trace 名称、实测耗时和注册报告 ID 的显示投影，不改变分析事实、根因、统计、预算与缓存。搜索按字面匹配通配符，保留游标排序；迟到筛选响应和已关闭详情响应不覆盖当前页面。未知资源不填零，当前 Codrax 每槽位一个绿闲红忙块。

UI/API 矩阵 31 passed、1 failed（新测试误预期无效状态为 400，现有契约为 422），修正测试后单项 1 passed；执行与报告链路 19 passed。未更新冻结基线。实际浏览器验证列表、筛选、详情、报告入口、操作菜单与 390px 窄屏，安装文件匹配源码且 health=ok。wheel 和 Linux HTTP ZIP 已更新，原数据保留。完整命令、首次失败与修正产物、截图及环境限制见 docs/workbench-acceptance.md 的本日 Dagster 改造记录。

### 2026-10-08：Codrax 侧栏折叠与多执行器网格

仅调整槽位展示组合：原生 details 负责展开/折叠，CSS 网格负责多个执行器排列，复用原有槽位事实投影与任务入口。每个执行器一个完整颜色方框，实际繁忙红色、空闲绿色、未知保留区别；未改变分析调度或配置。前端 8 项通过，新增三槽位一忙两闲及重复刷新验证；实际浏览器验证展开/折叠与窄屏，安装资源匹配、health=ok，wheel 和 Linux HTTP 包同步更新。详见 workbench-acceptance.md 本日侧栏记录。

### 2026-10-08：数据接入方式与内部版本工具边界

内部工具尚未实现，按用户回复先固定独立消息契约及校验模块，不引入动态服务定位器、第二套准备流程或分析规则。版本工具只查找/传输；服务后续负责用户选择、配额、内容验证、来源冻结及调度，receipt 不证明本地字节完整。界面统一上传/共享目录/按版本获取入口，版本入口标为待接入并禁用，现有上传与登记根流程保持行为。契约文档记录取消/恢复/幂等/血缘接线和真实环境待验，避免把合成协议校验当成功下载。

相关矩阵 69 passed、1 skipped（Windows 符号链接创建权限）；安装态静态资源同步，浏览器验证入口，wheel/部署包更新。来源契约、复现命令和产物见 workbench-version-source-contract.md 与 workbench-acceptance.md。

### 2026-10-08：Codrax 独立页签与执行吞吐监控

按用户最新要求替换侧栏为第三页签，白底卡片绿/红边框及空闲/运行中文字。执行事实投影与 UI 分离：runner 的 endpoint worker 只写有界成功/失败计数，EndpointProgress 原子落盘、每秒聚合最多 61 桶；工作台按注册 engine_run_id 和 worker PID/创建时间读取，独立计算近 60 秒吞吐（次/分钟），缓存命中及失败不计入。旧/缺失/不明记录显示未知，不用任务总耗时推算模型速度。监控失败不改变结果、取消或缓存，不引入全局可变对象或新的调度策略。

槽位/UI/vnext 54 项、Codrax 与工作台执行 18 项通过，补充隔离断言单项重跑通过。实际浏览器确认无侧栏、白底边框与窄屏；安装态一致，health=ok，wheel/部署包同步。没有更新冻结基线或调用真实模型。既有 engine revision 的续查版本边界保留。详细命令与产物、真实多执行器环境待验见 workbench-acceptance.md 同日记录。

### 2026-10-08：对外 Codrax 品牌与执行器图标

门户静态品牌统一 Codrax，每个槽位增加本地 CSS 芯片图标，保留原状态与速度投影。只改展示，不改内部协议/存储身份、规则或历史输出。前端 8 项通过，实际页面核对品牌/图标，安装资源与 wheel/部署包同步，截图和命令见 workbench-acceptance.md。

### 2026-10-08：默认 profile 接入 Codrax

用户授权默认接入后新增 default_codrax 窄模块，服务启动组合入口注册默认工具，HTTP 准入只依赖其就绪检查。保留已有 endpoints/参数/运维版本与其它预算，未配置时发现 PATH 工具；重复启动不重复修订。缺工具时默认分析明确拒绝，历史与报告可访问。旧冻结请求与缓存约定不改，未启用全量强制委托或读取工具私人配置。32 项不同的默认注册/CLI/API 测试通过；首轮一项新测试断言错误及修正重跑记录保留。实际默认 profile 已启用一个 Codrax 01，安装态一致且 health=ok，未执行真实模型调查。命令、安装记录、版本身份范围和部署待验见 workbench-acceptance.md。

### 2026-10-08：Perfetto 图线程名称与标题

按用户要求移除图标题的“·唤醒链”，等待证据标签改为“关联线程等待区间”。抽取启动图已有的 sched comm 名称恢复能力供帧图共用，每份源文件统一处理缺失线程名称；使用 mmap 定位目标 TID 的最新有效 prev/next comm，避免全文件正则遍历。原始 `<...>` 从调度事实恢复，无法恢复时明确显示“线程 TID”，前端标题与事件详情均有兜底。图中关系和图例同步名称，原始第一条根因、统计聚合、取证范围和缓存版本不变。

相关 Python 回归 102 项通过，既有图渲染 Node 测试通过。真实 426.5 MiB QQ 音乐报告原地刷新，TID 28583 恢复为 Trace 记录的 NETWORK-INFO-WR；未自动打开页面，未修改已存在的启动概览改动。报告位于 outputs/jr1008/workspace/review/report.html。

### 2026-10-08：Java 锁 owner 展示与重复结论合并

用户指出 vsync 154050443 同时存在 Java锁竞争和 Java Monitor 锁等待。共用解释合并入口按明确 java_monitor 类型将补充锁事件合入原始第一条根因的详情，保留原名称、rank 和统计口径；其他类型锁不合并，重复合并保持幂等，未受影响的原对象身份保持不变。三个锁事件仍在图中标记为第一条根因，不重复图例。

仅解析明确的 owner tid: 字段为 Linux TID，不将 ART 的 Thread-49 (318) 运行时编号当作 Linux TID。共用事实提取函数从同一锁等待片段取得对应 owner 的调度状态，缺失时明确标为未取得。真实 Trace 中 30427 是 TP-CPUBound-2，等待片段 Runnable 14.864 ms、Running 0.018 ms；30456 是 AMS-AdPreloader。这里只解释等待期间活动，现有片段未采集到持锁函数，不能声称查明了锁的获取位置。

真实报告原地刷新并断言仅剩 Java锁竞争一条、owner 名称正确、图例一条。初次回归发现复制所有原对象违反既有身份契约，改为仅合并命中时复制，未修改旧测试或冻结基线；相关回归命令包含 test_java_lock_owners、test_vnext_frame_mechanisms、test_vnext_window_analysis、test_trace_display_names 和 test_deterministic_explanations。
### 2026-10-08：Java 锁持有关系箭头

按用户要求，Trace 图将明确 owner tid 的锁等待事件连接到对应持锁线程的调度事件。图投影与前端渲染分离：lock_owner_trace 仅复用已提取的 owner、锁等待区间和泳道，不新增分析根因、查询范围或缓存版本；无 owner 或泳道不画猜测关系，重复投影幂等。箭头从主线程锁等待红框指向 owner 状态，区别于调度唤醒，并按事件 ID 定位端点，持锁线程优先排在主线程之后。保留其他已有启动展示改动。

真实 154050443 验证两条关系分别指向 30427/TP-CPUBound-2 和 30456/AMS-AdPreloader，锁根因仍为单条。Python 相关回归 104 passed，Node 验证箭头从事件条而非线程标题出发，真实图渲染验证两条箭头及 owner 标签。报告 outputs/jr1008/workspace/review/report.html 已刷新，未自动打开。

### 2026-10-08：启动详情阅读顺序与根因选择

启动大阶段与流程统计前置于时序，左侧按应用与启动次数导航，仅展示所选启动。单组和对比入口复用同一根因证据投影；根因选择器仅展开当前根因的详情，阶段与流程筛选、局部证据按钮和根因选择双向联动，已有证据框选继续复用。跨阶段根因保留完整区间，不切分或重新判断。分析输出、缓存、规则与取证范围不变，渲染不修改输入结果。

轻量 Python 回归 72 passed，Node 图交互及新增启动导航／根因切换／无匹配阶段测试通过。使用已保存的四次真实启动结果刷新 outputs/startup-boundary-review-20261008/report-navigation.html，未重复解析 Trace，未自动打开报告。

### 2026-10-08：启动高负载复用函数自身 Running 统计

共用根因已按扣除子调用后的 Running 选函数，但启动统计仍沿用外层观察调用的名称、墙钟时长和次数。新增窄投影 startup_function_load，直接采用共享 function_detail 的函数名、Running 与调用次数，不重写负载规则；同一线程同名函数多次执行合并，嵌套查询选中同一函数时去重，证据区间取并集。Sleep、供给等其它根因不改。启动汇总和历史报告刷新均使用同一投影，保留原始保存结果、解析缓存和取证预算，重放保持幂等。

相关 Python 回归 70 passed，既有 Node 交互测试通过。四份真实启动的既有支持证据刷新至 report-leaf-load.html；QQ 音乐 makeApplication 的统计从外层 bindApplication 328.491 ms 修正为自身 Running 66.181 ms，同线程 transact[android.app.IActivityManager:13] 的 5 次执行累计 Running 7.067 ms。这里只重放已有确定性证据，不声称重新分析过原始 Trace；HTTP 验证 200，未自动打开报告。

### 2026-10-08：启动大阶段全景与根因区域

后续按用户反馈降低密度：大阶段全景仅框选已有影响时长最大的三个根因，不按外层区间宽度排序；在相关线程框旁附问题名称并错行排布，长名称悬停可看全文，其余根因保留在原详情。Node 验证五个候选仅标记前三个、标签文字可见、微小影响不标记；统计与分析规则不变，两个已有报告已刷新。

默认入口及“查看全部”进一步统一为完整启动过程的时序，标记全程影响最大的三个根因，不自动选中首个根因、不打开其详情。具体阶段仍展示阶段全景，只有具体根因选择才局部放大。初始投影与页面初始化共用全景裁剪及标记实现；Node 覆盖初始完整坐标、恢复查看全部与详情未默认选中，测试通过，报告原地刷新。

点击响应／首帧／完成时，按该大阶段精确边界裁剪时序，不添加局部放大的上下文留白，也不默认选择第一个根因。按用户进一步要求，取消独立根因分布泳道，直接在图中相关线程的调度与调用栈范围上叠加透明虚线框，包含未进入前六个局部按钮的根因；它们是位置范围，不是影响时长估计。有现成证据事件时同步框选其关联线程，保留原图高度与布局。点击框线或已有根因按钮才进入局部证据与详情。执行流程原交互不变，不改事实、规则、统计或提取范围。Node 覆盖阶段完整坐标、主线程和工作线程框选、不增加独立泳道、阶段无根因和全景不默认展开详情，测试通过；单组与对比统计前置回归 2 passed，已有真实报告原地刷新，未自动打开。
### 2026-10-08：Java 锁缩略图去除无关同期泳道

按用户要求，Java monitor 结论已有明确 owner 关系时，图投影仅保留主线程、owner 箭头目标及其他已显示结论的标记证据线程，去除仅时间重叠的上下文泳道。不改变查询事实、分析窗口、第一条根因及统计；非 Java 锁图和 owner 关系缺失时保持原展示。筛选保持幂等，并同步关系、线程顺序和图事件数。

相关 Python 回归 106 passed，前端渲染测试通过。真实 154050443 已验证仅三个线程（29115、30427、30456），两条 owner 箭头保留，mlog_thread、RenderThread 等无关泳道不再出现在该缩略图。当前报告原地刷新，未自动打开。
### 2026-10-08：GC 完成等待与关键路径回收解释

现有规则漏掉真实 ART 的 GC: Wait For Completion Alloc 和 Alloc young concurrent copying GC 打点。本轮作为业务增量在 analysis/gc.py 添加共用规则，按 Sleep/Running 区间并集取证；关联 GC 执行线程必须有已有阻塞贡献和完整回收区间。保留原始第一条根因、已有 runtime_pause 身份及统计，不叠加包含子调用的 GC 阶段时长，不把并发回收墙钟时长当作 STW。缺调度区间或关联阻塞线程调用栈时追加具体诊断。

调查版本 32→33 以避免旧调查复用，解析版本和查询预算不变。相关回归 218 项通过，包含新增启动共用入口验证；真实 426.5 MiB Trace 重新分析和图渲染通过，四帧第一条根因保持原值，154050029 追加等待GC完成，图标记回收与关键阶段。当前报告原地刷新，未自动打开。完整取证、首次回归修复与仍缺失的 Ark GC / IPC / GPU / IO 证据链见 docs/analysis-evidence-gap-review.md。

### 2026-10-08：移除报告内部调查诊断展示

删除丢帧和启动报告的“进一步分析的证据缺口”区域；候选低于影响阈值、缺少调用栈等诊断保留在内部分析数据中，不再作为用户报告内容。已确认的补充解释、第一条根因及统计保持不变。JavaScript 语法检查、启动投影检查和当前真实报告重新渲染通过，报告未自动打开。

### 2026-10-08：Java 与 ART 锁竞争分类详情

在共用 analysis/lock_owners.py 按原始标记分类 Java Monitor 与 ART 运行时内部锁，保留每次等待的时间、具体锁名、等待方法及 owner 标识；同一方法或 owner 不作为锁对象身份，不把 ART 线程 ID 当作 Linux TID。混合事件标为 mixed_java_locks；既有第一根因名称、顺序和影响统计不变，补充事件继续归并，重复调用保持幂等，内核锁不参与 Java 事件归并。

丢帧详情增加分类表，启动补充解释使用同一分类器并兼容已有缓存数据；持锁箭头和相关泳道筛选支持 ART 与混合锁。105 项相关 Python 回归通过，随后新增启动缓存投影验证通过（共 106 项）；前端 Trace 与启动交互测试通过，report.js 语法检查通过。真实 154050443 三次等待分别识别 InternTable、AssetManager Monitor、thread list；第一根因、总览和 owner 箭头数量与修改前一致，当前报告原地刷新，未自动打开。

### 2026-10-08：按调度占比分支与频繁切换调查

共享 state_mix 选择真实时长 TOP 状态：严格超过 60% 仅 TOP1，否则前两项累计严格超过 80% 选 TOP2，否则最多 TOP3；等于阈值进入后一分支，未知时长保留在分母，同分按既定状态顺序。普通帧、Fence/长帧窗口及启动复用该选择器及原状态策略。原首条根因、分组统计和优化投影保留；新增分支只追加支撑充分的解释，配对状态无正增量不输出相对根因。取证计划合并选中状态所需事实，同一次窗口查询支持这些分支及对应基线。

scheduler_patterns 使用索引窗口和常数规模摘要统计相邻不同状态，不跨未知缺口，不把相同状态拆分计数，不复制大型 Trace。频繁切换判据为至少 20 次、至少 100 次/秒、至少一半片段不超过 1 ms；单独调查不受 TOP1 优势剪枝。scheduler_explanations 投影主要转换和最多五项实际等待调用（包含子调用、不可相加，不等同于切换次数），不虚构切换损失。新增查询事实通过 include_scheduler_transitions 显式请求；报告详情展示所选状态占比，标题不含次数、时长。启动等待缓存身份更新，调查版本 33→34、查询版本 15→16，解析版本与查询次数预算不变。本轮属于有意业务增量。

功能回归一轮 250 passed（两个历史匹配测试排除），窗口及新增行为一轮 93 passed（旧窗口整体哈希排除）；有重叠，不能相加。Node Trace/启动交互测试及 report.js 语法检查通过。覆盖 60/80 严格边界、稳定并列、最多三状态、原事实/首条保留、约束、配对非正增量、取证计划、连续片段归并、未知间隙、半开区间、TOP1 占优时仍调查切换、等待候选过滤。

完整回归仍有历史匹配两项失败（当前匹配需完整身份，旧测试仅给部分身份），以及冻结查询摘要差异；恢复原单状态入口和旧查询版本后，查询摘要差异仍存在。新增窗口事实和选择元数据也有意改变旧窗口整体哈希。没有重生成或修改冻结基线；这些失败不能冒充已通过，后续需单独审查历史契约与冻结范围。

426.5 MiB qqmusic 真实 Trace 已重跑成功，四帧 TOP1 分别 Running 75.5%、Running 63.1%、Sleep 98.9%、Sleep 87.0%，均只选择一个状态；三帧另命中频繁切换（1285、424、41 次），GC 等待帧仅 5 次不命中。四个原第一根因和 overview 对比完全一致。当前报告原地刷新，未自动打开；检查数据保存 outputs/jr1008/scheduler-state-review.json。耗时 28.46 s 为热解析缓存且同期运行测试，不作为独立性能基准。

### 2026-10-08：频繁切换只触发等待原因调查

按用户修正，删除“调度状态频繁切换”结论。摘要仅用于选择反复进入的 Runnable/Sleep/D/IO（进入至少十次，最多三个），即使 TOP1 超过 60% 也触发其取证和既有状态策略；普通帧的浅层事实提前包含切换摘要，深层仍是同一个窗口查询。次数只在具体原因详情中。没有具体等待证据不输出结论，配对未见该状态正增量不追加相对根因，线程与机制约束保留。

repeated_lock_wait 使用完整同步锁事件的精确 Sleep 区间，并集计时避免父子/重叠叠加；不以墙钟或 Runnable 替代锁等待。至少两个有效锁事件且并集不小于解释最小时长才输出 ART 内部锁或 Java Monitor 竞争。图标记最多十六个，详情保留完整事件数与并集时长；Java Monitor 不假定同一个对象，异常 owner 哨兵不作 Linux TID。原 Java 锁第一根因归并这些证据；其他第一根因不变。启动及连续窗口复用同一调查；D/IO/同步依赖与优先级判定复用已有策略。调查版本 34→35，查询版本 16→17；解析版本、原窗口边界和次数预算不变。

相关功能回归 210 passed，新增 owner 哨兵回归另通过；Node Trace/启动交互通过。新增验证覆盖频繁进入 Sleep 时仍获取次要分支事实、无因果事实不输出切换结论、精确锁 Sleep 并集、标记/其他线程过滤、机制/线程/配对约束。此前历史匹配和冻结整体输出基线问题仍按上节记录，未重生成基线。

真实 Trace 重跑 succeeded：measure 追加 ART 内部锁竞争（170 次、Sleep 并集约 12.00 ms）和 CPU调度延迟（7.53 ms）；RV CreateView 对应 63 次、3.43 ms 和 3.05 ms。锁类型/锁名和持锁线程展示在详情，原四个首条根因及 overview 完全一致。“调度状态频繁切换”不再作为报告结论。输出复核数据为 outputs/jr1008/scheduler-switch-causes-review.json；报告已刷新且未自动打开。此次含新增深层事实的运行约 69.51 s，同期测试，不作为独立性能基准。

### 2026-10-08：锁竞争表格统一关键证据布局

锁事件表格由 compactCauseEvidence 统一生成，作为“关键证据”下的“锁竞争”子表，复用 root-cause-evidence/table/title 与 horizontal-evidence-table 样式；没有其他关键事实时仍能显示锁证据，同时有其他事实时只生成一个“关键证据”区域。保留锁类型、等待位置、持锁线程、墙钟片段时长及身份限制说明，不改分析数据或统计。Node 渲染验证覆盖单独锁数据、与既有事实合并、共享样式与无重复标题，report.js 语法检查通过，当前报告重新渲染，未自动打开。

### 2026-10-08：隐藏选择策略并拆分独立锁结论

移除报告中的 TOP1/TOP2 比例选择说明及其投影字段，状态选择规则仅保留在内部分析数据。不同 ART 锁名与不同 Monitor 等待位置分别生成结论与关键证据表，不再把独立调查文字和标记集中到第一条 Java 锁根因。原第一条名称、顺序、影响时长及统计口径保留；同一锁组的重复证据合并，精确并集调查覆盖同组泛化证据，保持幂等。按 Monitor 位置分组不代表已确认同一个锁对象。

通用锁标记分组不复制原聚合影响时长到各结论，未取得分组 Sleep 并集时保持影响时长未估算；重复锁的精确区间按具体组并集计算。106 项相关回归与 Node 关键证据验证通过，随后追加独立锁不进入原第一条详情的行为测试。当前真实报告刷新，校验原四条首因及 overview 不变，不重新解析 Trace，未自动打开。

### 2026-10-08：启动混合调度状态根因分析

按用户要求变更启动业务选择策略：某状态在完整观察区间内严格超过 60% 时只调查该状态，否则分别调查所有有时长证据的状态。未知时长保留在占比分母中，恰好 60% 不裁剪其他状态。新增共用 state_mix 组合点调用原确定性规则；普通帧的默认状态选择、根因模板和优先顺序不变。启动每个完整调用通过 all profile 一次获取事实，各状态共用完整调用边界，不切割跨阶段等待，不再只保留首条状态根因；未确认分支仅保留审计诊断。

查询预算仍为原预算，解析缓存不变。启动决策身份增加 state-mix-60/1，以免旧单状态决策阻止新规则执行；查询缓存只保留紧凑根因和选择审计，不保存大型查询事实。新增严格阈值、未知时长、混合 Running/Sleep、单查询和状态标题映射回归；已有叶子 Running 合并规则继续复用。此项为有意的业务输出变化，不更新冻结输出基线，不自动打开报告。

相关回归 49 项通过。扩大检查还发现现有 startup_wait 配置策略测试期待旧 thresholds-only 行为，以及冻结输出摘要的 blocker 优先级场景不匹配；本轮未改配置合并逻辑，也未更新冻结基线。当前旧报告未重新取证生成，不能仅刷新 HTML 得到缺失的其他状态根因。

### 2026-10-08：重叠查询中的零时长区间

用户Linux报interval_ops.py第40行“intervals must have positive duration”。审查发现_plan_function_windows已筛掉非正时长函数，但唤醒链及关联RenderThread调用方仍向interval_pairs传递原始点位。未收到完整堆栈，不能断定现场输入是零时长还是反向区间。

在共用Python/NumPy/C++边界明确半开语义：[t,t)无重叠，删除空行参与计算后恢复原始函数/查询索引；不填充时长，不把反向区间归零。反向区间仍报错并提供函数或查询、索引及起止ns。普通正区间热路径和原生ABI不变，无缓存版本或冻结基线变更。零时长输入的业务行为从整批报错变为不产生重叠证据，正常函数保持原取证范围与次序；这不证明缺失证据充分检查，也不自动修改历史失败任务。

首次相关Python/NumPy回归40 passed（empty-interval-pairs.xml），补充RenderThread并显式使用本地已编译DLL后50 passed（empty-interval-native.xml），覆盖Python/NumPy/C++、半开边界、空行、索引和重复函数保留、非法后端、反向区间拒绝及两个真实调用方。构建日志empty-interval-build.log，安装态interval_ops.py与wheel已同步；Linux包更新。真实Linux原生库与现场Trace重跑待验证；不将WindowsDLL复制到Linux，不覆盖用户旧报告。

### 2026-10-08：手动同步代码后的 systemd 一键更新

新增 deploy/workbench-linux/update.py，明确不执行 Git 拉取。仅针对现有默认路径 systemd 安装，按当前源码构建、任务检查、停服复查、完整备份、安装和启动；不初始化数据库、不覆盖配置、不修改 Nginx、不调用私人 Codrax。构建与日志留在仓库 outputs/workbench-updates，备份留在 /var/lib/perfsage-backups，服务备份临时目录显式放在工作区 tmp，避免默认 /tmp 空间。停服后的失败保持停止状态，防止不完整包继续运行。

6 项模拟测试通过（outputs/workbench-local/one-command-update.xml），覆盖成功顺序、备份/安装失败、既有活动任务、构建期间及停服前任务到达、无 Git/初始化命令及备份临时目录。部署 ZIP 已加入脚本。尚未在真实 Linux 执行 pip/systemd/备份生命周期；原生库升级后的重建仍按现有部署说明执行，不以模拟通过代替现场验收。

### 2026-10-08：Agent 速度不再依赖子进程瞬时占用

原统计仅在监控采样时存在 Codrax 子进程才读取进度，调用间隙与任务结束后退回默认参考。现在按任务冻结配置与 worker 身份读取速度，进程检查仅决定占用颜色；有进度但尚无成功调用时显示实测 0，失败、取消及缓存命中仍不算成功调用。终态最近100个任务中按相同槽位配置查找合法进度，冻结在任务结束时间并标为“最近一次”，不冒充实时运行速度；活动任务缺失进度不会借历史冒充当前速度。默认值仍只作为无测量时的参考，不代表 Trace 上传即已委托外部调用。

50 项 Codrax/工作台相关回归通过（outputs/workbench-local/agent-speed-fix.xml），前端 Node 行为检查通过。覆盖调用间隙、首项未完成、终态保留、过期 owner、失败/取消及多实例实际进程关联。真实 Linux 工具接入与持续测量待现场验证；未启动真实 Trace 或修改历史报告。

### 2026-10-08：Codrax 输入目录由每次执行决定

按用户指定执行契约，移除固定 cwd 对 Trace 父目录的覆盖，配置规范化忽略旧 cwd，监控匹配不再以固定 cwd 拆分槽位或否定实际占用。每次取实际传入 Trace（含既有转换/有界上下文）的绝对路径并切换到其父目录；提示词仍由当前任务目标帧生成，request/result 文件仍存放在项目执行运行目录，无任意代码或输入目录写入变化。args 可省略并使用既有默认命令模板。此项有意改变旧 cwd 为 Trace 祖先目录时的行为，不改根因、取证范围、预算、缓存版本或冻结输出基线。

相关52项回归通过（outputs/workbench-local/codrax-runtime-paths.xml），覆盖两次不同 Trace 目录、旧祖先 cwd 忽略、动态 Trace/提示词/结果路径、默认 args、多实例监控及取消/缓存行为。wheel 与 Linux ZIP 已重建，真实 Linux Codrax 现场执行待验证。

### 2026-10-08：压缩包替换代码与集中部署配置

沿用 /etc/perfsage/deployment.json，新增可选 codrax 字段，serve 先读取部署配置再同步既有默认 profile，随后启动调度。显式文件配置优先于旧默认实例和 PATH 发现；省略保持旧行为，enabled=false 不自动启用，非法实例在启动调度前失败。重复启动不新增 profile，内容改变才增修订；不改已有自建 profile、冻结任务请求及历史。缺少 semantic_version 时沿用可执行文件和参数指纹，外部 provider 配置仍需运维显式升级语义版本。系统 Nginx/systemd 配置与业务工作区数据仍有独立职责，不由 JSON 自动覆盖。

说明源码压缩包只替换代码，配置 /etc/perfsage、数据 /var/lib/perfsage 与备份 /var/lib/perfsage-backups 保留在代码目录之外，一键更新不拉取 Git。65 项回归通过（outputs/workbench-local/central-deployment-config.xml），覆盖文件读取至调度启动、双实例登记、重复同步、实例删除、非法配置不覆盖、显式关闭及旧接入兼容；wheel 和 Linux ZIP 重建。真实 Linux/systemd、服务账号权限和内网压缩包更新仍待现场验证。

### 2026-10-08：运行文件统一在项目 runtime 内（取代前述分散路径）

按用户后续指示改变部署布局，项目/runtime 下管理 config、data、venv、tools、logs、backups、build、临时文件；pip缓存、服务HOME/XDG缓存和代理临时目录显式指向项目内。render/start/install/update 统一生成或使用绝对项目路径，systemd及Nginx系统入口仅链接至项目内配置；项目目录固定、源码替换保留runtime，不改根因业务或缓存版本。runtime加入Git忽略，不提交用户运行数据。系统组件自身文件/日志及第三方私人provider配置不自动搬迁。

新增migrate.py用于旧默认systemd布局：构建新环境，任务完成及停服后二次检查，既有备份/恢复接口迁入runtime/data，恢复成功后再切换服务登记；备份及登记的默认可执行文件、已知model.env复制至项目内，旧文件保留回退，不初始化或覆盖旧库。恢复在root拥有的runtime父目录进行，完成后仅将数据树所有权交给服务账号，不允许worker写运行环境父目录。迁移失效会话和目录来源登记，绝对路径检查点及自定义profile/provider/drop-in必须显式核对，8GiB/100000文件备份容量限制仍保留，不把部分失败当迁移成功。已有runtime及不同代理配置拒绝覆盖；启动或更新不会自动迁移旧路径。

77项部署/默认工具/更新/迁移回归通过（outputs/workbench-local/project-layout.xml）；修正恢复目录权限后6项迁移回归再次通过（project-migration.xml）。覆盖含空格项目路径渲染、首次与重复启动、旧配置保留、备份/恢复失败不切换、共用二进制多实例搬迁和无Git/初始化。Bash -n与Python编译通过；Linux ZIP包含迁移脚本。实际Linux权限、systemd链接注册及Nginx生命周期待验，Windows测试的链接创建以模拟替代，不宣称真实部署已迁移；未重跑全仓或真实Trace。

### 2026-10-08：登录页增加自助注册

增加同源 POST /register 与前端用户名/密码/确认密码表单，成功返回登录并清空密码；防止重复点击提交。账号创建委托同一验证、Argon2哈希、唯一用户名和审计实现，自助入口固定普通账号且不接受admin/角色字段；权限仍为所有登录用户共享访问。保留初始账号离线初始化、原账号管理与登录流程。注册按服务实际peer独立限频，在昂贵哈希前检查；重复用户名、非法Origin和额外字段拒绝，不返回密码哈希、不自动建立会话。

44项注册/原认证/工作台接口回归通过（outputs/workbench-local/registration.xml）；Node真实前端处理器测试通过，覆盖确认密码、连续点击、成功返回登录及密码清理。首次测试桩尝试替换Argon2只读方法导致失败，改用窄hash替代对象后回归通过，未修改业务规则或冻结基线。wheel与Linux ZIP更新；真实浏览器版式与目标Linux上线待验证，未连接目标服务器或重启其服务。

### 2026-10-08：上传多 Trace ZIP 与前端推荐

新增工作台上传ZIP准备步骤，逐块提取到项目管理目录、保留内部原文件名，按原上传side登记Trace资产并委托既有发现/哈希/格式校验/冻结输入路径。原ZIP保留，确定成员身份由原上传资产和成员路径派生，重复准备不重复登记；分析输入仅使用提取后成功准备的成员。只在上传Trace ZIP接入扩展，共享目录ZIP和通用引擎单Trace容器语义不变。窗口/指标单独上传，非Trace附件忽略，嵌套ZIP不展开，特殊/加密成员及非法/重复路径拒绝。注册原包及提取文件均计入容量，并修复后续上传遗漏嵌套提取文件的空间统计；单文件/总解压量/文件数和CRC均检查，取消/失败清理未发布的临时目录，已发布事实供明确重试使用，不把失败准备视为正常分析。

前端推荐单个或多个Trace打包ZIP上传，并说明其他格式和窗口/指标入口。59项输入及真实执行链路回归通过、1项Windows符号链接权限skip（outputs/workbench-local/zip-upload.xml），Node前端行为检查通过；覆盖多文件、原名、重复准备、路径逃逸、解压超限、取消/恢复、后续上传容量及原执行流程。wheel和Linux包更新；未做真实大ZIP吞吐/峰值与目标Linux商用验收，不修改冻结输出基线或原分析规则。

### 2026-10-08：显式 Agent 槽位不追加 PATH 自动发现项

原监控只按可执行文件路径去重，显式配置15个编号实例但PATH中另有codrax路径时会追加无编号Codrax卡片。改为仅无任何配置槽位且配置读取完整时才用环境发现作为接入提示；禁用或文件缺失的显式槽位不触发替补，也不额外探测外部进程。保持各配置实例和实际任务占用关系，不改变调度或并发。

20项槽位回归通过（outputs/workbench-local/explicit-codrax-slots.xml），包含15个共用可执行文件的独立编号实例、可执行文件移除及无配置发现兼容。wheel与Linux ZIP更新；现场监控需更新服务后核对。

### 2026-10-08：Agent 图标稳定细节差异

沿用已有CSS机器人，按编号组合五种眼睛/微笑和三种头部/胸口细节，01至15显示15种轻微差异；无编号实例按稳定身份映射，不依赖列表位置或运行状态。保留红/绿边框作为占用状态，不改监控统计、执行身份或调度。Node前端行为检查通过，验证15种差异及忙闲切换不改变图标，wheel与Linux包更新；本地安装静态图标代码同步，无需重启后台，实际浏览器视觉待用户核对。

### 2026-10-08：模型端点支持公司 HTTP 接口

共用 LLM 配置校验允许 HTTP 与 HTTPS，悬浮助手沿用同一校验；不额外限制公司 IP 网段或增加协议开关。仍要求完整主机地址、合法端口、模型名与密钥环境变量，拒绝其他协议、空主机、嵌入凭据、片段及空白字符。仅改变接入协议边界，保留模型候选、调查动作校验、预算、超时和统计语义；部署文档和模板同步，实际配置仍在项目 runtime/config/deployment.json。外部 Codrax 可执行文件的 provider 配置由其自身管理。

70 项 LLM、部署及助手回归通过（outputs/workbench-local/http-model-endpoints.xml），覆盖 HTTP 公司 IP/主机名、HTTPS 兼容、非法地址拒绝及配置文件加载。wheel 和 Linux ZIP 重建；真实内网模型接口及目标 Linux 服务待现场验收，未连接或重启目标服务。

### 2026-10-08：助手密钥直接使用集中配置文件

assistant_model.endpoints 支持 api_key 字符串，部署示例和文档改为 deployment.json 内配置，不要求 model.env。显式空字符串表示无鉴权并省略 Authorization，显式文件密钥优先于旧 api_key_env；旧环境变量配置兼容。共用服务端凭据解析用于助手、候选解释和调查请求，不修改模型因果、动作权限或统计。配置错误不输出密钥，助手响应只返回校验后的操作计划，不回传端点配置。

75项 LLM/部署/助手回归通过（outputs/workbench-local/file-model-key.xml），覆盖无环境变量配置加载、真实请求构造、文件密钥优先、无鉴权和非法密钥错误脱敏。wheel与LinuxZIP重建；真实内网模型与目标服务待验证。

### 2026-10-08：助手历史任务时间查询与模型返回兼容

用户“帮我找一下今天早上的运行的分析任务”真实调用出现 JSONDecodeError，原助手无时间查询能力且将连接/格式错误合并提示。支持完整单一JSON代码块及可选过滤字段null，仍拒绝额外字段、任意动作或非完整JSON，不从任意文字抽取命令。历史查询提示明确不把过去运行视为当前running；程序从明确今天/昨天和分析任务用语生成窄过滤，时间按北京时间半开区间，上午为00:00–12:00。运行时间通过attempts.started证据EXISTS筛选去重，无执行记录不猜为已运行；提交时间另按created筛选。前端分页/轮询携带同一范围，显示解释及清除按钮；退出登录清除范围。无数据库迁移，不变更根因统计或分析业务。日志仅记录错误类型，用户提示区分格式与请求失败。

63项助手/查询/接口/静态回归通过（outputs/workbench-local/assistant-time-query.xml），Node实际处理器测试通过；覆盖跨日创建后上午执行、重复执行去重、中午边界、缺执行证据、状态不限于running、空字段、代码块和非法筛选。配置的真实模型原句复测返回有效jobs操作，真实浏览器验收随后进行；本地服务需保持沙箱外启动以访问模型。wheel和LinuxZIP同步更新，目标Linux仍未验收。

本地安装态已更新并在沙箱外重启，健康检查200。真实浏览器用原句完成助手→jobs时间/类型参数→列表完整验证，返回1条今天上午开始执行的分析任务（当前已取消），未误筛为当前running。服务启动期间旧标签页出现连接拒绝，临时新标签页验证成功；真实Linux未执行。

### 2026-10-08：助手覆盖工作台现有操作入口

增加窄动作目录和独立元数据上下文（assistant_actions），模型仅接收有界近期任务、数据身份/少量文件名、配置公开名称、登记根标签及账号公开信息，不读取Trace、凭据、配置正文或绝对来源路径。解析和执行分离，身份须显式完整ID、唯一尾号或明确引用当前打开任务；数据与历史身份必须用户指定，歧义不选最新。参数按动作白名单验证，路径限定已登记根内相对路径，空可选参数不清空当前选择或历史。原分析表单/目录导入提取共用提交函数，助手填写与确认复用该路径，不复制分析规则；确认校验登录世代、表单快照和表单忙状态，成功按钮保持禁用，分析请求继续幂等。

支持数据/配置/根查询、更多记录、任务详情与状态操作、已发布报告/原资产/证据下载入口、分析草稿及提交确认、目录导入、上传入口、Agent、服务资源、审计、账号入口/停用/密码重置、退出及实际模型名称。报告不自动打开，链接只来自服务登记产物，密码在专用框直接提交账号接口，带显式凭据的聊天输入拒绝发送模型。已退役权限不恢复；版本工具、服务器目录授权、服务配置、删除、备份恢复仍按实际可用接口边界说明，不虚构平台能力。操作范围与样例见docs/workbench-assistant-controls.md。

120项助手/接口/配置/查询/静态回归通过（outputs/workbench-local/assistant-controls.xml），Node实际处理器测试通过，覆盖确认前不执行、双击、表单改变、旧登录状态、原提交幂等、目录导入、报告不自动打开、账号停用与密码只送账号接口、上下文脱敏、非法参数与截断拒绝。初次失败来自旧planner测试桩未接收context及测试未提供profile，明确更新接口桩后通过，未更改冻结输出基线。

真实模型6类意图单独验证。deepseek-flash思考内容耗尽1024输出预算且content为空/finish_reason=length，加入JSON响应模式与DeepSeek官方thinking.type=disabled后，提交草稿/密码入口返回匹配动作、无思考内容；其他模型仅显式配置thinking时发送厂商字段。不改Trace调查模型预算。实际模型返回仍需程序验证，不把调用成功当执行或因果证明；真实账号和分析任务未自动更改。wheel/LinuxZIP更新，本地服务与浏览器随后验收，目标Linux、其他模型及全部自然语言措辞未验收。

本地安装态已更新并在沙箱外启动，/health返回200（assistant-controls-service-error.log）。本次浏览器验收被浏览器URL策略阻止，未绕过该限制；不能宣称全部新增动作已在真实浏览器逐项通过。已通过的真实模型意图测试与Node处理器/服务回归分别记录，真实任务提交及真实账号变更未执行，用户刷新门户后可按操作矩阵验收。

### 2026-10-08 工作台 Excel 时间窗和下载模板

- 数据接入新增登录后可下载的 `Codrax-windows-template.xlsx`，随 wheel 分发。第一张表留空供实际输入，第二张表提供字段、Trace 毫秒坐标、半开区间、登记资产关联说明及合成示例；示例不参与导入。`.xlsx` 自动按 windows 上传，混合批次中 Trace 仍按所选类型上传。
- 复用 `vnext.window_inputs.read_windows`，添加默认开启的相对路径解析选项，CLI 默认行为保持不变。工作台关闭该选项，避免窗口表所在目录误替代单独上传 Trace 的实际登记身份；worker 仍要求对已冻结资产唯一匹配，无匹配或同名歧义不猜测。空 Trace 字段在路径解析前拒绝。没有改变时间换算、根因规则、历史选择和统计。
- 验证：`python -m pytest tests/test_workbench_excel_windows.py tests/test_workbench_inputs.py tests/test_workbench_scheduler.py tests/test_workbench_web.py tests/test_vnext_window_inputs.py tests/test_workbench_execution.py -q --junitxml=outputs/workbench-local/excel-windows.xml`：102 通过，1 跳过（平台限定链接测试）。随后补充下载接口到实际上传/prepare 的验证，Excel 专项 9 通过。Node `tests/workbench_web_behavior.cjs` 验证混合 Trace / XLSX 上传分类及已有交互通过。覆盖多 Trace、多窗口、非整数时间、未登记引用、同名歧义、空模板及必填/区间错误。
- 使用电子表格技能生成并目视检查模板，未使用真实 Trace。wheel 内模板存在已核对；Linux HTTP 发布包 `outputs/workbench-local/perfsage-linux-http.zip` 已重建。本地无活动任务时更新已安装 wheel 并重启服务，健康检查及首页下载链接正常。浏览器自动验收仍受 URL 策略阻断，未声称完成浏览器或 Linux 商用环境验收。使用说明见 `docs/workbench-excel-windows.md`。

### 2026-10-08 按产品选择版本和雷达显示名称

- 按版本获取入口改为产品、版本两个下拉选择，明确内部工具逐级返回选项，选择文件后先下载、校验、准备，准备完成才提交分析。工具尚未实现，控件保持不可用且显示原因，不伪造选项或宣称下载已接通。
- `version_source_contract` 添加 products / versions 请求及结果校验、稳定 ID / revision / 分页快照和产品绑定，基于用户明确选择生成 lookup；新增可选 expected_version_id 防止返回另一个构建。原文本版本 lookup 保持旧适配器兼容，新入口契约使用产品/版本身份。工具执行、HTTP 下载和队列接线仍待内部工具实现。
- 故障识别方式的 `jank_event_sync` 显示为“雷达”，保留底层模式、检测阈值、历史请求及统计口径。
- 验证：`python -m pytest tests/test_workbench_version_source_contract.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/version-product-options.xml`：41 通过。Node 既有交互回归通过。合成验收覆盖产品→版本→文件→下载元数据、同名不自动选择、跨产品错误、分页快照漂移、服务失败与空目录、未登记版本以及返回错误构建。工具真实列表与下载能力待内部环境验收。

### 2026-10-08 内部版本数据工具适配指南

- 新增 `docs/workbench-internal-version-adapter-guide.md`，说明内部工具与平台的分工、HTTP/CLI 传输边界、产品→版本→文件→下载消息示例、分页与身份、内容校验、受控落盘、错误映射、配置文件接线和分层验收。原契约增加指南链接。
- 明确当前 provider、HTTP 查询下载接口、配置白名单及 worker 下载接线尚未实现，不能靠填写未知 deployment 字段直接启用；工具真实内网性能和恢复能力仍需实际验收。没有变更运行代码或重启服务。
- 验证：指南 10 个 JSON 示例全部可解析，产品/版本结果、选择式 lookup、文件结果、下载请求及回执通过现有校验器，示例 `abc` 的 size/hash 一致。文档所述调用和配置限制已与当前源码核对。

### 2026-10-08 按版本获取的目标/基线多组选择

- 版本入口预留目标 1/2、基线 1/2 四组独立产品和版本下拉。每侧最多 2 组，至少 1 组目标，基线可为空；每组可以多个文件。内部工具仍待接入，入口不伪造可运行能力。
- 增加 `version_group_selection` 窄校验：每侧组数、必需目标、组身份唯一、非空候选、同侧同查询重复文件及字段白名单；返回新投影并保留顺序。服务保存的 query_id 才能授权后续对象元数据，当前函数不执行下载或分析。
- 适配指南与契约同步明确组级查询状态、下载血缘、失败和恢复、不同查询重复对象的服务端核对、禁止按组位置逐帧配对；组号不作为持久问题身份。上传/目录输入、已有分析和统计不变。
- 验证：版本协议与前端测试 50 通过，Node 原有交互回归通过；覆盖目标/基线 1–2 组组合、第三组拒绝、仅基线拒绝、重复组/候选、空选择、不可由浏览器注入散列和输入不变性。实际工具及完整下载调度验收仍待接线。
- 同轮用户补充：同侧两组共同代表一次完整测试，优先按用例组织范围。已更新页面、契约和适配指南，并接纳文件清单 `labels.test_case`。明确多用例 Trace 必须提供可验证窗口/操作范围、同侧跨组用例共同调查、缺失/冲突保留未分类、目标/基线不按组序号配对、共享 Trace 复用解析和观测去重。标签不会自动证明覆盖或创建范围；实际用例调度仍待内部工具接线。更新后的协议/前端验证 51 通过。

### 2026-10-08 接通产品/版本查询和版本数据下载

- 产品下拉框按需请求工作台产品接口，选产品后版本下拉框查询该产品的版本，选版本加载文件清单；四组独立状态，切换产品清空下级选择，generation/组 revision 阻止迟到响应覆盖。用户明确勾选文件再下载，不自动分析。
- 新增 `version_provider.py` 固定 HTTP 适配器与受限、持久查询记录，POST products/versions/files 及 version-import 接口。现有 settings 保存 15 分钟、最多 1000 条查询记录；单条 1MiB、查询最多 500 项/20 页/2 并发，分页校验与循环拒绝。冻结侧别、组、构建修订、文件快照及实际候选身份，浏览器不能注入 URL/hash。相同幂等键重放原准备任务。
- `deployment.version_source` 接纳配置文件中的 metadata_url/download_url、id/revision、可选 api_key 和超时，不通过环境变量。HTTP 下载体为字节流、X-Codrax-Receipt 为 Base64 JSON 声明，实际 size/hash 独立核验，拒绝重定向并脱敏错误。
- 下载复用 prepare worker 和 UploadSink 容量/受控存储，完成对象与父数据集检查点在同一事务登记。恢复重验完成对象，只下载缺失对象；取消/旧 attempt 在登记前检查。所有所选组成功准备才允许原分析入口提交；散列正确但格式无效仍拒绝完整测试发布。现有上传、目录、根因和统计规则不变。
- 按用例自动拆分调查仍未实现；用例标签与来源保存在冻结请求，页面/指南不将标签视为范围证明或声称规模收益。CLI provider 与真实内网鉴权、吞吐、进程内存、长断网和真实崩溃恢复待验收。浏览器自动验收仍受既有 URL 策略阻断，本次使用实际 JS handlers 的 DOM/传输测试。
- 验证：相关版本/输入/调度/API/前端/部署回归 184 通过、1 平台限定测试跳过（outputs/workbench-local/version-connected.xml）；最终 HTTP 错误映射/下载检查点调整后的版本流程、真实合成分析、CLI 和部署验证 59 通过（version-connected-followup.xml）。Node 交互验证产品→版本→文件、请求参数、文件选择和迟到清空及既有流程通过。合成 HTTP 实际测试四组下载、内容损坏、格式失败、分页、幂等、部分下载恢复、取消和旧 attempt。wheel 与 Linux HTTP bundle 已重建，本地空闲服务更新安装。
- 使用和内部服务传输约定见 `docs/workbench-version-source-runtime.md`；适配指南和原协议同步更新。

### 2026-10-08 更新时页面版本、断线恢复和后台就绪

- 确认未登录刷新产生预期 401，旧轮询在重启时同时请求任务、数据和 Agent，且缺少版本检查；无效 JSON 曾被当作空对象。用户补充实际主要是 502，说明还须核对后台启动日志，不能认定 UI 修复解决现场后台故障。
- 新增 ui_assets 窄组合函数，启动时冻结 HTML/JS/CSS，工作台代码和资源内容摘要关联资源 URL、页面 meta 与接口响应头；拒绝过期资源及旧页面写请求。保留原鉴权，匿名 bootstrap 返回正常未登录状态。
- 轮询先探测后台，失败后每 30 秒检查恢复；同版本恢复后继续只读刷新，版本变化暂停并提示保存表单后刷新，不自动重发任务。并发读取等全部结束后释放标记，无效响应显式报错，GET 连接等待上限 15 秒。实际停机的 502 仍可能被浏览器记录，不能隐藏为正常。
- Linux update.py 在 systemctl start/is-active 后检查实际后台健康接口，固定回环目标、配置 Host、禁用环境代理、最长 60 秒；失败后停止服务，不输出更新成功。未改配置或调用 Codrax，也不跳过活动任务检查。真实 Nginx/systemd 及公司部署仍待现场验收。
- 验证：workbench app/web/deployment/version_flow 共 80 通过，产物 outputs/workbench-local/update-ui-recovery.xml；update 测试 9 通过，产物 outputs/workbench-local/update-readiness.xml。Node 真实处理器模拟覆盖 502 单探针、恢复只读、无效响应、版本切换和写请求拦截；合成 HTTP 覆盖匿名探测、原鉴权不变、冻结资源和过期写入无副作用。更新脚本测试覆盖延迟就绪、持续不可用及停止，不以 systemctl 活跃代替可用。已安装本地 wheel 并在无活动任务时重启，health、同版本页面、匿名 bootstrap 实测通过。未重跑全仓或改冻结基线。

### 2026-10-08 内部 Agent 的 local_tools 版本数据适配指导

- 新增 docs/internal-agent-version-local-tools-guide.md：脚本新建为项目 local_tools/version_source.py；长期配置修改现有 runtime/config/deployment.json；成品复用 workspace/projects/<project_id>/uploads；平台拟新增独立 query/job/attempt/call 临时目录在 workspace/tmp/version-source。核对当前 Linux workspace=runtime/data，不硬编码到其他安装态。
- 明确本地传输、文件参数、local 配置字段仍待实现，当前只有 HTTP 传输可运行。规范 products/versions/lookup/download、request/result/config/download-file 通道、错误、分页、侧别与组血缘、原子登记、临时磁盘成本、取消进程树及旧 attempt 隔离；完整验收含真实合成子进程与安装态，不把调用成功当作实际数据可分析。
- 同步现有 local-tools 契约和内部版本适配指南的导航，将旧待实施 stdin/stdout CLI 讨论收敛为文件式本地工具约定。核心适配依赖窄接口，纯协议迁入核心并保留工作台兼容转发，复用已有下载/prepare/恢复，不另起分析链路。
- 本次只修改指导文档，不声称已接通工具或重启服务。12 个 JSON 示例可解析，产品→版本→文件选择→下载请求与回执、空结果/歧义均通过当前协议校验器；命令 outputs/workbench-local/venv/Scripts/python.exe outputs/workbench-local/check-local-version-guide.py；结果 outputs/workbench-local/local-version-guide-validation.json。文档列出的既有测试文件已核实存在，git diff --check 通过。真实内部工具、凭据和规模测试待实现与现场验收。

### 2026-10-08 按版本数据全局单占用及完成后删除原始文件

- 按用户磁盘约束，所有账号/项目共享一项版本数据流程。从接受下载、准备、等待分析到执行和清理完成持有持久 settings 占用；创建第二项返回 version_capacity_busy，不另排下载队列。目标/基线各两组仍属于同一流程。同幂等请求返回原作业；普通上传、目录接入、Agent 并发配置不变。
- 新增 version_lifecycle 窄生命周期模块，版本分析确认 completed 且相关进程已退出后清理受控 uploads 下该数据集登记文件及可归属临时 part；资产不可用、数据集 cleaned，报告、判断、来源身份、历史及审计保留。清理前提交 tombstone，崩溃/部分删除不重新变成 ready；失败保持占用并重试，展开数据容量只在完整清理后释放。
- 失败、partial、recovery_required 保留数据。显式取消/放弃才清理；服务停机和账号撤销不当作放弃，旧取消事件不能授权恢复后新一轮的清理，按审计 ID 顺序和 attempt 起点隔离。旧保留数据保守计入占用但不批量自动删除；解析缓存、既有备份与无法归属的旧临时文件不在本次清理范围。
- 前端显示全局占用，阻止新的版本下载并提供确认后放弃入口；服务端原子准入同时覆盖创建、复跑和恢复，重启不丢占用。清理后的历史任务不提供直接复跑，重新分析须按版本重新获取；原任务已确认的同一分析提交继续幂等重放。用户明确选择历史的行为和分析根因规则没有变化。
- 工作台回归（PowerShell 收集 tests/test_workbench*.py 后执行 pytest）385 passed/1 skipped，产物 outputs/workbench-local/version-capacity-workbench.xml；Windows symlink 权限跳过。之后的清理崩溃、容量及调度定向验证为 91 passed/1 skipped 和 61 passed/1 skipped，对应 version-cleanup-crash.xml、version-cleanup-quota.xml；最终取消/恢复顺序修正的生命周期 18 passed，version-lifecycle-final.xml。过程中发现并修正 semaphore 命名冲突、普通输入校验优先级及同时间戳旧取消判断；没有改冻结基线。Node 真实处理器模拟确认占用、禁用下载、取消确认不写请求、确认后放弃与原交互回归通过。
- 最终 wheel 隔离安装到 outputs/workbench-local/installed-version-capacity，用合成独立 workspace 实测占用→清理→释放、原文件删除、报告保留、清理后无直接 rerun；验证 installed-version-capacity-validation.json。Linux HTTP 部署包已重建。未访问公司 Linux/Nginx、未重启实际生产服务、未删除真实 Trace；现场更新服务后生效。真实大数据磁盘/缓存/备份总量仍需部署验收，本次不声称全仓或规模基线已完成。配置和原始第一条根因/统计未修改。


### 2026-10-08：版本工具与工作台统一运行

- 新增核心 vnext/version_tools.py 文件调用，依赖窄进程所有者；workbench/version_local_provider.py 在组合入口提供 local provider，原 HTTP 配置兼容。前端、快照、数据集、prepare、分析任务及生命周期复用原实现，不新增查询下载服务或端口；不改变根因规则、第一条结论、覆盖和统计口径。
- 内部脚本统一放项目 local_tools/version_source.py，配置只合并到 runtime/config/deployment.json.version_source。相对路径由部署文件的项目根解析，拒绝逃逸/链接/失效脚本；私有 settings 仅写到单次调用的 config.json，不通过环境变量或前端传凭据，不执行任意代码。
- 下载直接写已有 UploadSink 暂存文件，监测文件身份、大小和容量，进程树退出后原处计算全文件 SHA-256，再按原 finish/prepare 发布；无第二份大型 Trace。正常失败、超时、取消、非零退出、无结果/坏 JSON/过大结果/坏内容不登记资产。stdout/stderr 丢弃，错误使用受限 JSON，真实诊断需工具按契约提供。
- 新增真实合成子进程测试，覆盖查询到下载与 prepare、路径/配置、坏 hash、超额、非零退出、错误码、缺失/损坏/过大结果、超时、取消和子进程停止。版本/生命周期/输入/部署回归 113 passed/1 skipped，接口与消息边界回归 83 passed；跳过项为 Windows symlink 权限。产物 outputs/workbench-local/unified-version-tools.xml、unified-version-boundary.xml。修复测试对既有响应 id 字段的误读，没有修改冻结基线。
- 使用本地 setuptools 构建 wheel；pip wheel 元数据阶段未完成，终止该构建进程，不把它记为通过。原根因、报告结构及普通上传保持原行为；未运行全仓回归、商用 Trace 或规模测量。Linux/systemd 内部权限、真实数据系统、强制崩溃及商业规模仍待验证。每 50ms 监测容量不等于 OS 硬配额；崩溃可能留下小型调用 JSON 目录，下载暂存由已有数据集生命周期处理。
- 隔离 wheel 安装验证通过：确认导入安装态模块，真实脚本查询/下载/prepare、项目相对路径和集中配置成功，产物 outputs/workbench-local/installed-unified-validation.json。重建 outputs/workbench-local/perfsage-linux-http.zip，包内文件散列核对通过。未安装到正在运行的本地服务，未修改私人配置、未重启公司服务、未提交或推送。


### 2026-10-08：平台按数据库路径下载 Trace 与辅助资料

- 新增 version_path_downloads：固定配置基地址 + 数据库 file_path，路径规范化/编码，拒绝主机注入、路径逃逸和重定向；平台 GET 下载，不调用内部工具 download。lookup 支持逐项或清单顶层 path_prefix；缺少 size/hash 时保留 download_observed_only，下载后记录实际身份用于恢复复验，不宣称符合数据库快照或完整覆盖。浏览器返回投影不含内部路径。
- 集中配置 version_source.download 的 base_url、operations_suffix、io_map_suffix、api_key；冻结配置指纹，提交后修改基地址/后缀不会悄悄改路。旧未配置 download 的 HTTP/本地工具下载保持兼容。文档新增可用配置和路径返回样例；目录下载明确要求服务端提供 ZIP，尚不支持目录 HTML/文件清单抓取。
- 同一 selection/prefix 先下载一次操作 ZIP 和一份 IO 映射，Trace 复用辅助上下文；目标/基线与不同测试组分别保存。ZIP 复用原安全成员解压、容量与取消检查，全部操作成员登记为辅助资产，不当作 Trace 分析。缺失、断流、非法 ZIP 阻止 ready；失败文件保留供恢复，成功后仍由原数据集生命周期清理。
- worker 通过窄 source_contexts 将实际 operation_files、io_map_file 与 data_directory 传入原 Trace 分析；现有 scope_catalog 和 io_file_map 实际子进程读取路径。task 冻结辅助文件和本地工具脚本内容身份，恢复前复验，防止覆盖旧有效证据。普通输入不添加辅助请求字段，不改变原第一条根因、规则优先级或统计口径。
- 相关回归 148 passed/1 skipped（Windows symlink 权限）；接口边界与新增隔离测试 42 passed；最终路径测试 14 passed，真实 HTTP GET + 本地读取脚本验证实际操作文件/IO 映射、恢复不重下载、目标基线隔离、坏路径/非法ZIP/缺失辅助/断流/配置变更。产物 outputs/workbench-local/version-path-downloads.xml、version-path-boundaries.xml、version-path-final.xml。Node 前端行为通过；未知大小显示为待下载确认。早期测试误读 IO 转换字典索引已修正；误用不存在的 zip 测试文件名后换为真实 inputs 回归，不更改冻结基线。
- 内部适配指南全部14段 JSON语法验证通过。旧 ignored 文档检查助手固定要求12段，因此失败属于过时检查预期，未据此修改冻结基线。当前仍整组准备后分析，4000份按用例分批下载/分析/清理尚未实现，配额仍严格执行。真实内部数据库、目录ZIP服务、业务字段/时间锚点、Linux权限、商业数据与规模待现场验收；未运行全仓与规模基线。
- Trace 原始文件名作为 capture_name 随辅助上下文保留，防止资产重命名丢失文件名采集时间；没有该字段的原入口保持原时钟计算。时钟模块独立测试 21 passed/8 failed，使用只读 HEAD 导入钩子、保持相同导入顺序复核，原版本同样21/8且失败集合一致；先初始化 engine 的当前代码29 passed，说明存在模块初始化顺序相关的现有问题，未当作已修复或更新冻结基线。对照命令与 XML：outputs/workbench-local/check-clock-head-comparison.py、version-path-clock-head.xml、version-path-clock-initialized.xml；初始提前导入模块的 HEAD 比较改变了顺序，已纠正为导入钩子。
- 最终14项路径测试复跑通过。隔离安装 wheel 验证实际平台 GET、操作ZIP、scope_catalog读取、io_file_map读取与恢复不重复下载通过，产物 outputs/workbench-local/installed-version-path-validation.json；Linux交付包已重建并核对文件散列。未更新正在运行的本地服务或公司服务，未修改私人配置、真实数据，未提交/推送。

### 2026-10-09：冻结用例执行目录对应关系

- 按用户确认的实际存储方式，用相对测试组根目录的完整 Trace 父目录作为本次提交的用例执行单元。version_units 只投影元数据身份，提交入口保存 version_execution_units；不解析 Trace、不按文件名或列表位置配对、不改变根因规则或已确认影响统计。
- 四组同目录保留全部源身份；仅一侧存在为 unmatched，根目录散文件、缺字段或前缀外路径为 unknown；directory_matched 仍 evidence_comparability=unchecked。旧数据无清单仍可按旧流程执行，不改历史结果。内部工具指南明确 path_prefix 必须是测试组根目录。
- 命令：outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_version_units.py tests/test_workbench_version_paths.py -q（19 passed），另运行 tests/test_workbench_version_flow.py -q（11 passed）；git diff --check 通过，仅已有行尾提示。包含 4000 份元数据的稳定线性分组测试，此项不是 4000 份真实 Trace 的规模验收。
- 当前只完成分批前的目录身份与清单；下载/分析仍整组执行，逐单元下载、运行、回收及断点恢复尚未接通。未更新安装包、运行服务、私人配置或冻结基线。
- 用户随后明确实际布局为 `前缀/用例_用例id/xxx/xxxx.sys`，对应规则修正为前缀后第一层目录；下面的子目录不参与匹配。新清单 schema 升为 /2，既有 /1 不静默改写。合成样例改为不同深度子目录中的 .sys 文件、完整含下划线用例 ID 和 4000 份元数据；继续保留 unchecked、unknown 与 unmatched 边界。

### 2026-10-09：配置指定共享挂载来源

- 部署配置新增 shared_directories（id、label、path）。来源通过原 import_roots 和 settings 保存，配置列表控制门户列表、助手元数据、导入及后续实际读取；不执行挂载、远程登录或复制源文件。省略配置兼容旧 CLI roots，明确空列表关闭所有共享读取；新部署生成使用空列表。配置移除保留旧来源记录和报告，路径变更增加根修订防止旧任务悄悄改读。
- 新增已登录目录浏览接口，只能在配置来源内操作，每页200项、堆选择限制列表内存，不显示未配置兄弟挂载路径。沿用 resolve_relative 的半径、路径别名/符号链接限制；挂载缺失不阻止门户启动，来源标记不可访问。前端提供浏览、选择文件/目录和根内相对路径，仍委托原准备及分析链路，不改根因/影响统计、不宣称已有分批调度。
- 相关回归 tests/test_workbench_shared_directories.py、test_workbench_inputs.py、test_workbench_deployment.py、test_workbench_web.py、test_workbench_excel_windows.py：108 passed/1 skipped（账号不能创建符号链接，平台别名检测另有模拟测试），XML outputs/workbench-local/shared-directories.xml。助手过滤追加回归62 passed，选择挂载子目录及兄弟目录拒绝最终14 passed；Node web行为通过。一次测试命令误用了不存在的 assistant_actions 测试文件，改用实际 assistant 测试后通过，不修改冻结基线。
- 用户明确仅允许显示配置的子目录，私有本地部署配置加入 F:/Pythonproject/mnt/1.0.0.1 和 1.0.0.2，不把整个 mnt 作为来源。等待无活动任务后停止明确识别的旧本地服务，重建并安装 wheel、重启8765；已验证HTTP可用、页面含目录浏览、两个根可访问与实际目录浏览。安装态产物 outputs/workbench-local/shared-directories-installed.json。未改共享数据、其他模型/Codrax配置或提交私人配置。
- 真实 Linux/NFS/SMB 掉线、服务账号权限、系统自动挂载与性能待内网验收；根目录可读不能证明远端挂载在线。建议系统保证正确挂载并只读。未运行全仓、原生对照或大规模 Trace 分批验收。
- 本地 data-92f6572e977f4ed888beefe012ceb91b 的逐项错误是 invalid_relative_path：用户填写了以反斜杠开头的路径，尚未解析 Trace。提取无 IO 的相对路径校验用于提交接口，前端同样明确拦截；准备阶段全部失败且仅一个错误类型时保留该错误码，空目录仍 no_supported_inputs，多类型失败仍保留 manifest.errors。不改变旧任务或绕过范围限制。相关回归67 passed/1 skipped，Node行为通过；本地无活动任务后安装并重启。Windows仅模拟，Linux仍需配置绝对来源根加根内相对路径；未在真实Linux挂载验收。

### 2026-10-09：数据接入与分析选择的可识别关联

- dataset_views 复用既有 request、assets、import_roots 和 prepare jobs 投影可读名称：上传显示原文件名，共享目录显示来源名称＋相对路径，版本数据保留产品/版本。数据列表与分析选择共用名称、目标/基线、接入时间及短 ID；准备前与失败数据也能辨认。旧记录按现有元数据投影，无迁移、无改写历史身份或分析结果；响应不暴露来源根的实际绝对路径或私有请求。
- 数据卡片提供对应准备任务入口；仅准备完成的数据可用“使用此数据新建分析”，清除旧勾选并选中当前数据，允许再添加基线，跳转不自动提交任务。本轮上传/目录/版本导入用本次接入标记区分；后端文件展示限制前20项并返回总数，避免大批量记录全部展开。
- 回归：test_workbench_shared_directories、test_workbench_excel_windows、test_workbench_web、test_workbench_version_flow 共43 passed；Node验证两处同名、侧别、本次接入、选择准确性及未准备数据拒绝通过。无活动任务后安装wheel并重启本地8765，网页内容和源码匹配。未改私人配置、Trace、根因规则或冻结输出；Linux真实挂载仍待验收。
- 前端分析范围按所选 Excel 时间窗联动：普通数据仅 Trace，隐藏窗口输入，撤选 Excel 时清空窗口及旧区间；选择 Excel 后才提供 Fence 区间/启动窗口。后端列表提供完整资产集合的 has_excel_windows 标记，不受前20文件展示限制。助手设置范围同样检查所选数据，普通 Trace 提交强制 windows=[]；保留 CLI/API 原窗口能力与根因规则。32项相关测试及Node切换行为通过。初次更新遇活动任务，停止保护拒绝；安装因运行程序占用返回WinError5，未终止活动任务。确认任务结束后完成重新安装、启动及HTTP/UI核对。
- 增加应用帧平台选择 all/aosp/harmony，提交接口校验并冻结 frame_platform，worker 将显式选择装配到既有任务配置，窗口任务使用原平台分支。普通 Trace 在共同 metric authority 组合点按明确平台限定 jank 观测：aosp/android 与 harmony/openharmony 分别映射，未知平台和其他类型事实保留，来源记录范围内/范围外/未知计数；关联审计与选中指标同步。不以容器扩展名强制判平台，不删除未分类呈现异常。未传或 all 保持旧指标列表与根因优先级，不改变检测阈值；显式限定平台导致对应影响范围变化属于用户选择的业务范围。
- 平台验证：test_vnext_platform_scope、test_workbench_execution、test_vnext_jank_detection、test_workbench_web 共52 passed；test_workbench_app另33 passed，覆盖接口冻结/非法枚举、三种范围传参、真实AOSP检测记录、未知平台与Fence异常保留；Node提交鸿蒙字段通过。无活动任务时重新安装并启动本地8765，HTTP确认平台下拉与最新JS已生效。未执行真实混合商业Trace或Linux平台兼容验收。
- 按用户选定文案将上传/共享目录的侧别标签改为数据用途，选项与数据卡片统一显示目标数据/基线数据；保留 target/baseline 字段值，不改分组或统计。JS语法检查通过，无活动任务后安装并重启本地服务，HTTP及静态文件散列核对通过。
- 故障识别方式将呈现 Fence 改为 Fence，移除指定点位与外部指标的前端选项；普通提交和助手填表都限制为帧耗时、Fence、雷达、帧间隔，防止隐藏或残留选项再次提交。后端既有检测能力及历史请求枚举保持兼容，不改分析规则或统计。Node 工作台行为检查通过，wheel 构建和安装成功；无活动任务后重启本地8765，HTTP核对四个实际选项及静态文件散列通过。首次验证误用未安装项目的系统Python，改用服务虚拟环境后通过。
- 按用户明确的数据驱动要求，移除门户分析范围及手写窗口 JSON 入口，分析类型显示丢帧分析/应用启动分析。选择 Excel 时丢帧自动提交 fence-gap、启动提交 startup，windows 固定为空，由既有后台解码器读取表内开始/结束时间并绑定登记 Trace；普通数据提交 trace，启动入口仅在有 Excel 时提供。助手填表使用相同派生逻辑，不能把 Excel 切回整份 Trace；历史区独立改名参考历史分析（可选）。CLI/API 与历史冻结请求保持兼容，未改时间换算、阈值、根因或统计规则。
- 验证：test_workbench_web、test_workbench_excel_windows、test_workbench_execution 共39 passed，Node行为检查通过，覆盖完整资产标记但摘要无Excel、丢帧/启动分派、助手填表与切回普通Trace；后台已有两类Excel测试校验读取开始时间与Trace绑定。系统Python构建遇既有setuptools/backports导入问题，改用服务虚拟环境构建成功。无活动任务后安装并重启本地8765，HTTP核对手工窗口入口不存在、分析类型及最新JS生效；真实Linux/商业Excel数据仍待验收。

### 2026-10-09：普通 Trace 自动启动与 Excel 启动边界

- 用户进一步明确普通 Trace 也应可选应用启动分析。前端与助手均开放该类型，普通 Trace 的 worker 调用新增窄接口 submit_startup_task；与 Trace 提交共用输入展开、源散列、辅助文件冻结和幂等提交，执行复用既有 AOSP/鸿蒙启动定位器、事实解析、根因规则和报告。自动任务从观测到的启动起点分析到观测首帧，不带默认首帧后两秒；已有 CLI run_startup_traces 默认行为保留，仅门户自动任务显式启用此边界。没有启动证据或无法确定首帧时不判正常。取消、源变化、租约发布保护及逐启动检查点复用既有机制。
- Excel 时间窗限定启动搜索范围，起点改为 Trace 中找到的启动起点（定位回退时为有证据的启动工作起点），终点仍为 Excel 结束时间。此前直接覆盖为 Excel 开始时间，可能包含启动前等待；此次有意修正会改变相应启动时长和取证范围。例如合成窗口1000–1500ms、启动证据1100ms，完成时长由500ms变为400ms。针对性业务断言同步修正，未重建冻结基线，旧已发布报告不改写。
- 验证命令：服务虚拟环境 python -m pytest tests/test_workbench_automatic_startup.py tests/test_workbench_execution.py tests/test_startup_windows.py tests/test_startup_auto.py tests/test_startup_checkpoint.py tests/test_window_task_protocol.py tests/test_workbench_excel_windows.py tests/test_workbench_web.py -q，源码态67 passed；Node工作台行为通过。安装态新增自动启动合成测试3 passed，覆盖真实端到端首帧截止、重复提交/已完成恢复、普通绘帧不能冒充启动以及崩溃检查点恢复；首帧绘制回退另由既有真实合成Trace测试验证。XML 位于 outputs/workbench-local/automatic-startup-validation.xml 和 installed-automatic-startup-validation.xml。
- 初次回归的一个时长断言属于本次明确业务边界变化；随后回归期间修改引擎文件触发两个 engine changed 保护失败，停止修改后完整重跑67项通过。wheel构建、安装、本地8765无活动任务重启及HTTP/静态文件一致性检查通过；公司Linux与真实商业数据未验收。

### 2026-10-09：版本目标与基线分次接入

- 门户版本接入改为数据用途加最多两组产品/版本，不要求一次填写两侧。基线单独的 groups 请求现在允许，与目标分两次下载准备；新建分析选择两个数据集。后端保守保留一套对比数据：同归档范围最多一份目标和一份基线，禁止重复用途或跨范围加入，旧混合或缺用途元数据占用两侧。原版本任务互斥、预算、原始输入清理与失败保留策略继续生效；双数据集共同提交使用原 Trace/启动任务的基线接口，不改根因和统计。
- 生命周期允许互补两侧占用，逐数据集检查已使用任务并清理，保留尚未用于分析的数据；失败/部分结果仍保留，历史和报告不删。旧一次提交双侧的接口调用兼容，未迁移或覆盖历史判断。操作指南新增当前门户分次流程，内部查询/下载协议未变。
- 上传说明分开为 Excel 接入与 Trace/ZIP 接入，去掉同时上传/同时选择与过时 Fence 区间指引。本轮仅改说明，没有接通仅上传Excel后自动获取它所引用Trace的工作台链路；目前 worker 仍要求表内引用能绑定登记Trace资产，这个功能缺口不能以文案调整当作已完成。
- 回归 version_source_contract、version_lifecycle、version_flow 共71项通过；加入互补两侧端到端测试后扩展版本路径/用例/网页回归99项通过，1项旧四组布局断言失败，按明确UI变化修正后网页9项全部通过。Node验证单侧草稿、互补侧可获取、运行时禁用等行为通过；XML位于 outputs/workbench-local/separate-version-validation.xml（保留首次99/1结果）。无活动任务后安装并重启本地8765，HTTP确认单侧选择及上传说明已生效；真实公司版本工具、Linux与磁盘规模仍待验收。
- 两组版本数据的产品/版本选择各新增关键词过滤框，匹配接口已返回列表的名称和ID，支持NFKC规范化、大小写忽略与空白分隔多词；输入只过滤本地选项，不触发每字网络请求。已选项在过滤不匹配时保留标注，不自动换产品/版本；更换产品清空版本筛选、选项及旧文件，延迟响应继续按原revision保护。内部查询协议与分页容量未扩展，此项不是未返回数据的服务端全文搜索。Node行为覆盖多词、无匹配、保留选择与旧响应拒绝通过，网页9项通过；无活动任务后安装重启本地8765，HTTP核对四个过滤框及JS一致性通过。
- 用户确认简化上传类型为 Trace / ZIP、Excel 时间窗，前端移除外部指标及JSON文案，保留 trace/windows 字段值和xlsx自动识别。手工提交与助手填表拒绝隐藏的metrics选项，Excel类型仅接受xlsx；后台API兼容能力、旧数据、报告与分析规则不改。Node现有上传行为通过，网页9项通过；wheel安装、本地服务无活动任务重启和HTTP确认实际仅两个选项通过。Excel自动取得引用Trace的缺口仍未补齐。
- 排查用户Excel任务短ID 2fa7e3b8：表可解码两行，但Trace引用为目录，冻结输入只有窗口表，worker在启动引擎前抛 window_reference_ambiguous_or_unregistered。明确属输入绑定失败及已知Excel独立获取链路缺口，未归因LLM或解析内存，也未声称自动下载已实现。后续同类ValueError按稳定错误码投影，前端说明具体文件引用/目录差异及当前缺口；保留旧失败任务和诊断，不改写历史或自动重试。错误投影与Excel测试10 passed、Node通过；本地安装重启和HTTP/JS核对通过。

### 2026-10-09：Excel 直接委托原窗口取证能力

- 用户明确Excel应复用原窗口分析入口，工作台不再要求表内所有引用必须绑定同次选择的已接入Trace。Excel准备允许原HTTP/HTTPS与本地路径语义，后台仍先验证所选窗口表身份，已接入文件按原精确匹配优先；未匹配绝对文件路径和链接交给共用 acquire_traces，获取后将本地Trace路径、原窗口字段提交既有 submit_window_task，冻结源散列并共用根因、报告、取消/恢复机制。相对文件名仍需唯一登记资产匹配，目录和缺失文件明确报错；本地路径是服务运行机器的路径，不是浏览器机器路径。未改目标/基线窗口比较的既有缺口。
- 下载缓存位于项目工作台引擎工作区 excel-trace-downloads，同一链接只获取一次；任务有效载荷去除易变的download_cache_hit，避免缓存状态导致幂等冲突。取消在本地获取前、下载分块间检查；本地、缓存和下载文件均受单Trace字节上限，工作台补充来源文件数与总输入字节约束；缓存复用核对内容散列，不以同大小代替身份。默认共用接口的总字节限制仍可省略，其他入口保持原调用兼容。后端原字段解码与时间单位未另建规则。
- 原先2个HTTP重复提交合成测试暴露缓存命中字段引起的真实幂等缺陷，修正后首次20项通过；扩展窗口、启动检查点、执行及网页回归61 passed。新增测试只上传Excel，分别以本地路径/HTTP运行丢帧和启动真实合成引擎，验证报告与重复提交；另验证本地预算/取消。XML：outputs/workbench-local/excel-original-window-validation.xml、installed-excel-original-window-validation.xml；安装态4组合通过。Node行为、wheel构建安装与本地无活动任务重启、HTTP/JS一致性核对通过。未自动重试用户真实Trace任务，旧失败记录保持原判断；Linux真实路径权限、公司下载服务与商业数据待现场验收。
- 按用户要求精简任务详情：输出列表隐藏 result.json，移除执行资源明细原始JSON折叠区；报告下载、阶段、失败诊断和简要耗时/峰值保留。仅前端展示变化，后台产物、资源采样、预算、恢复与API不改。Node行为检查通过，wheel重新安装及本地无活动任务重启，HTTP/静态文件一致性核对通过。此前排查到的Windows长路径解析失败及全失败误标partial仍未在本项中修复。

### 2026-10-09：区间长帧取证与失败报告修正

- 用户报告每个区间原因未明确且候选绘帧、swapBuffers均为0。核对 job-c2a97e5633ec46e8873d24dae04edc8b，两个窗口实际解析失败，缓存临时产物绝对路径286字符；并非观测证明0帧。StageCache压缩产物读写及清理在Windows使用扩展路径，保留完整缓存键、布局与版本。全窗口失败改为failed，混合成功/失败仍partial；失败/取消窗口投影为unchecked，明确区间分析失败/取消及未取得有效数据，缺失frame_count为None，不再生成默认0帧证据。覆盖仅计analyzed窗口。
- 用户进一步说明真实区间能看到长帧。保留256候选上限，在密集区间保留最长完整重叠帧；选中长帧早于前序搜索边界时，保留其完整取证区间，前序边界不截掉帧自身。仍委托共用analyze_observation，保留既有阈值、原始根因顺序；不将短帧间隔当作长帧。此项有意改变此前被截断的取证范围，原120Hz测试查询起点100045ms修正为帧实际起点100040ms。
- 相关源码回归97 passed、1 deselected；此前完整运行冻结窗口输出校验仍失败，临时恢复本次修改前的范围逻辑所得各案例散列与当前相同，确认该冻结差异来自此前变更，未重新生成或修改冻结基线。复核脚本：outputs/workbench-local/check-window-characterization.py。安装态长帧、Windows长路径、失败报告及Excel直接引擎9 passed；wheel构建安装、本地无活动任务重启、HTTP和静态文件一致性通过。未改写旧任务和旧报告，未自动重试真实Trace；Linux和商业样例仍待验证。
- 可复现源码命令：设置PYTHONPATH=src后运行venv Python -m pytest tests/test_window_long_frame_scope.py tests/test_window_failed_reporting.py tests/test_vnext_window_analysis.py tests/test_window_pipeline.py tests/test_window_unresolved_labels.py tests/test_stage_cache_streaming.py tests/test_window_task_protocol.py tests/test_workbench_window_failure.py tests/test_workbench_excel_direct.py -q -k "not complete_window_outputs_match_before_refactor"。去除-k可复现冻结失败。安装态不设置PYTHONPATH，运行前三项新增测试及test_workbench_excel_direct.py。构建日志：outputs/workbench-local/window-long-frame-build.log；服务日志：outputs/workbench-local/window-long-frame-service.log及window-long-frame-service-error.log。
- 后续job-c36fd20680614e82a357fd9d4dcec899成功解析，但Excel区间13762951883～13762985143 ms超出Trace的13762791.708～13763024.896 ms；报告未投影outside_trace，错误地显示默认0帧说明。补充outside_trace为unchecked，报告明确范围外且列出Trace范围，缺失frame_count为None；覆盖记录outside_trace，全部失败/范围外为failed、混合则partial。不自动猜测或改写Excel单位。相关18项通过，构建安装及无活动任务重启、HTTP一致性通过；日志outputs/workbench-local/window-outside-trace-build.log、window-outside-trace-service.log及window-outside-trace-service-error.log。原任务和报告不改写。
- 随后数据准备job-a546a06a9d0e4e8fb3eba31f2479de35失败，直接用原Excel解码器复核为第2行end_ms不大于start_ms：13762951.883与1376298.5143。提示用户按先前微秒值修正结束时间为13762985.143 ms；未编辑用户工作簿、未重写旧任务。工作台当前仍将该具体输入校验包装为invalid_windows，此诊断来自原解码器，不能将准备失败归为根因不明确。

### 2026-10-09：门户上传类型双向校验

- 用户要求Excel选Trace/ZIP或Trace/ZIP选Excel时立即拒绝并提示。前端整批预检双向类型不匹配，取消按扩展名自动改写用户选择的kind；后端上传路由在创建UploadSink、读取请求流之前调用窄接口validate_portal_upload_type，返回excel_selected_as_trace或non_excel_selected_as_windows（422），网页展示如何改选。内部UploadSink及原JSON窗口适配保持兼容，不影响内部版本下载。错误请求不保存上传文件、不创建资产/数据集/准备任务。
- workbench app、inputs、Excel直接分析回归原81项通过、1跳过；新增4项首次误写HTTP400预期，按既有WorkbenchError协议修正为422后4项通过。Node行为验证混合整批拒绝、反向拒绝及正确Excel上传通过。安装态4项通过，wheel构建安装、本地无活动任务重启、HTTP及静态文件一致性通过。命令：PYTHONPATH=src的venv Python -m pytest tests/test_workbench_app.py tests/test_workbench_inputs.py tests/test_workbench_excel_direct.py -q；Node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js。日志：outputs/workbench-local/upload-type-build.log、upload-type-service.log及upload-type-service-error.log。不改写既有失败任务。

### 2026-10-09：长帧之前的应用工作补充调查

- 用户指出641501到641508之间有非绘制运行工作。现有窗口long_frame已支持搜索范围内前一帧，但三帧周期lookback排除了该真实前驱，取证仅覆盖当前doFrame。对已选定完整长帧，直接在同Trace、同线程的已解析帧标记中定位最近前驱，不扩大候选集合、不跨Trace配对；其结束早于原取证起点时，新增window_pre_frame窄接口委托共用facts_query及frame_analyzer调查前驱结束至当前帧开始，并取得前驱结束至当前帧结束的连续图。前驱不闭合、查询不完整分别保留unchecked/insufficient；已覆盖区间不重复调查。
- 原第一条根因、帧计数与原分析区间保持不变；线程状态作为帧前观测追加，各共享规则支持的解释用独立pre_frame身份追加，明确线程活动不等同于绘制延迟因果已证明。报告复用现有explanations与Trace证据组合点，不复制根因规则，也不将两帧之间的空闲默认解释为故障。此项有意扩大补充取证范围与追加报告内容，不更新冻结输出基线。现有120Hz前序查询断言增补两项查询（帧前事实与连续图），保留原主查询。
- 当前真实样例只经原解析和事实/规则入口复核，不调用LLM或改写旧任务：前驱641501结束13762813.789 ms至641508开始13762937.471 ms，123.682 ms内Running101.918、Runnable1.777、Sleep8.641、IO11.346 ms；原measure高负载保持。真实检查脚本与摘要仅留在outputs/workbench-local/check-pre-frame-real.py及pre-frame-real-check.json，不提交真实Trace。源码相关83项通过，安装态新增2项通过；wheel安装、本地无活动任务重启、HTTP及静态一致性通过。商业全量与Linux仍待验收。
- 复现命令：PYTHONPATH=src的venv Python -m pytest tests/test_window_pre_frame.py tests/test_vnext_window_analysis.py tests/test_window_long_frame_scope.py tests/test_window_unresolved_labels.py tests/test_window_failed_reporting.py tests/test_workbench_excel_direct.py -q。构建及服务日志：outputs/workbench-local/pre-frame-build.log、pre-frame-service.log及pre-frame-service-error.log。旧报告不覆盖，重新提交任务才产生追加调查。

### 2026-10-09：助手普通对话与控制台诊断核查

- 核查实际部署文件，仅输出启用状态、模型名、密钥是否来自文件等非秘密元数据。受限进程请求模型报URLError/OSError 10013；相同配置在允许联网的执行环境中成功，确认该本地启动环境阻断访问，不能据此判配置或模型无效。安装更新后，本地服务以允许网络访问的进程重启。配置仍由原deployment文件加载，不改密钥、端点或用户的20秒超时值。
- 原助手仅能选平台动作，没有普通对话输出通道。增加chat/reply窄契约（纯文本、4096字符、不能混入任务操作参数），前端仅textContent展示。成功对话最近6条在页面内存保留并传入有界上下文；登出清除，不写历史报告，不用历史文本授权任务变更。助手仍只返回建议，平台变更走既有状态、CSRF、审计、幂等及确认。超时允许配置至120秒，保持实际配置值与两个请求并发上限；错误区分鉴权、限流、端点拒绝、网络、超时、截断及格式错误，不暴露请求URL、密钥或上游正文。
- 前端此前一律将503覆盖成服务重启，导致助手具体错误不可见。现在保留JSON业务错误，仅无结构化错误的502/503/504按服务不可用提示，状态轮询恢复仍不重放写操作。Excel准备错误在manifest、worker投影、任务详情保留安全的行号/字段校验文本，不透传OS路径或ZIP/XML异常；原错误码仍invalid_windows。既有测试改为检查稳定code而非异常显示文字。修正助手分析表单文案，并更新助手文档中的环境变量密钥、项目外配置路径、旧输出预算、通用对话和版本入口说明。
- 真实配置的deepseek-flash分别验证普通问候（chat、66字符回复）和今天上午运行分析任务（jobs、today_morning）。真实模型语义与模拟测试分开记录，不以HTTP成功替代动作正确；未验证所有自然语言措辞。浏览器控制工具初始化失败（kernel assets路径不存在），未宣称完成真实浏览器点击验收；Node行为检查通过。安装态核心6项通过，HTTP/静态一致性通过。源码助手/输入/失败检查98 passed、1 skipped；部署/输入追加检查78 passed、1 skipped；工作台API/Excel/执行首次61 passed、1 failed（传入可选history=None破坏旧注入planner窄签名），修正为仅实际提供history时传参后助手API4 passed；网页9 passed。窗口根因和冻结输出基线未在本项修改。
- 可复现：PYTHONPATH=src的venv Python -m pytest tests/test_workbench_assistant.py tests/test_workbench_inputs.py tests/test_workbench_window_failure.py -q；pytest tests/test_workbench_deployment.py tests/test_workbench_inputs.py -q；pytest tests/test_workbench_app.py -q -k assistant；pytest tests/test_workbench_web.py -q；Node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js。真实端点检查脚本outputs/workbench-local/check-assistant-connection.py只打印非秘密摘要；需运行环境允许模型网络访问。构建及服务日志：outputs/workbench-local/assistant-dialogue-build.log、assistant-dialogue-service.log、assistant-dialogue-service-error.log。
- 控制台范围核查：登录/CSRF、共享访问、来源登记、文件类型、Excel独立取证、任务停止/恢复/重跑、报告下载、Agent实测/默认速度与服务更新恢复沿用现有接口并做针对性回归。仍需现场验证内网模型、公司版本适配器、真实15槽并发、Windows模拟目录对应Linux挂载、商业Trace及大批量分批下载/分析/清理；不宣称这些规模能力已因本项检查全部完成。旧任务错误与报告不覆盖。
# 2026-10-09：Codrax 固定双调用并发

- 根据用户确认，同一 CLI 可并行提交任务；单次分析内每个端点从一个调用线程改为两个，常量 ENDPOINT_CONCURRENCY=2，不增加配置。请求、输出和进程身份仍按 observation 隔离。共享 EndpointProgress 加锁，防止计数丢失和临时文件写入竞争；活动集合按 observation 保存，避免同端点第二调用覆盖第一调用。
- Agent 监控增加 running_calls 与 concurrency_per_run，按实际匹配到的命令进程计数；不确定观察仍返回未知。单次分析并发不等于跨任务全局限额，工作台任务数、workers、内存与版本数据互斥保持原约定。本项不改变命令模板、根因优先级、输出和缓存版本。
- 验证：PYTHONPATH=src，outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_vnext_codrax.py tests/test_workbench_codrax_status.py tests/test_codrax_execution.py tests/test_workbench_web.py -q：64 passed。新测试使用同步屏障验证四项调查最大两个调用，另以真实合成 CLI 子进程互等启动记录验证两个命令确实同时启动、输出分目录；原取消和路径测试通过。Node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js、Node --check、git diff --check 通过。真实内网 Codrax 会话隔离、服务承载和并发吞吐仍待现场验收；本项尚未更新已安装服务。
# 2026-10-09：两组目标、两组基线版本接入模拟

- 新增 tests/test_workbench_version_comparison_simulation.py，真实本地脚本处理 products/versions/lookup；合成 HTTP 文件服务提供 GET，四个不同采集分别有 Trace、操作 ZIP 和 IO 映射。目标 A/B 帧长 90/110ms；分别验收基线 A/B 为 10/12ms、30/40ms 两种情况。用例执行目录均为 music_01，保留不同文件名、组身份和采集身份，不强行逐帧配对。
- 经登录 API 分两次接入，每侧两组；prepare 实际下载及登记，分析任务实际执行 Python 后端，无模型调用、无分析执行 mock、无手动完成标记。每场景处理四个 Trace、十二次下载；校验四份字节内容不同、组及目标/基线归属、目录清单初始 unchecked、引擎 analyzed=4/failed=0、目标异常帧长正确、基线异常指标数正确。验证报告 API 下载、幂等提交不重下载、完成后清理版本原始数据且保留报告。
- 正常基线场景：基线 Trace 已分析但无丢帧指标，当前 comparison_contract.method=not_comparable、reason=baseline_missing、delta=null；此 reason 实际表示指标记录缺少，不能据此说没有接入基线。这是目前报告语义的欠缺，本次记录而未改变根因或统计规则。长帧基线场景：目标/基线异常计数各2、raw_counts_only、delta=0、trusted_pairing_unavailable；计数相等不代表帧耗时没有退化，也不证明可比条件齐全。用例目录清单尚未接入可信比较契约或逐用例下载/分析/回收流水线。
- 运行环境 Windows、项目 venv Python3.8、Python 分析后端、合成回环 HTTP/本地脚本。首次长工作区路径造成 input_io_failed，缩短合成工作区后重跑，未通过修改基线掩盖失败。最终 PYTHONPATH=src，venv Python -m pytest tests/test_workbench_version_comparison_simulation.py tests/test_workbench_version_units.py -q --basetemp outputs/v4sim-20261009-final：7 passed，76.31s；版本流/路径回归26 passed，65.69s。此耗时含脚本启动、测试与报告，不是商用吞吐基准。
- 产物：outputs/v4sim-20261009-final/v4n 与 v4j，各有 catalog.json、download-files、local_tools/version_source.py、workspace/service.sqlite、analysis-summary.json；summary 指向实际引擎 analysis.json/report.html。测试工作区已验证完成清理，download-files 为模拟外部源仍保留。没有修改现场配置、没有向当前8765服务插入任务、没有自动打开报告。真实数据库查询、下载服务鉴权、scope_catalog/io_file_map 解析、真实模型、Linux安装态及商用规模仍待单独验收。
# 2026-10-09：目标100份、基线100份合成版本数据

- 扩展版本模拟验收，目标A/B、基线A/B各50份，共200个不同Trace；10个用例，每个5次执行，每次打开/滑动/返回三项操作。同名用例执行目录跨四组保留，A/B属于同侧完整测试集合。每组10份操作JSON（每份含同用例五次执行、顺序及Trace内微秒时间）、一个操作ZIP和一份IO映射；共600条操作记录。场景覆盖变慢、变快、长帧不变、双侧正常；这些是合成真值标签，不充当分析证据。
- 实际运行本地products/versions/lookup子进程、HTTP GET、两次各两组版本导入、原prepare、原Python分析引擎和报告下载；200份Trace加8份辅助资源共208次GET，重复请求不重下载。scope_catalog四次真实脚本调用各150条，共600条。IO映射文件生成及结构核对通过；Trace没有IO阻塞事件，本项不宣称完成IO因果分析。
- PYTHONPATH=src，outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_version_comparison_simulation.py -q -k 100-target --basetemp outputs/v100sim-20261009：1 passed、2 deselected，356.36s。运行时另补充ZIP打包与scope输出断言，使用outputs/v100sim-20261009/package_and_check.py对已落盘结果补验，避免为打包重复整个下载/分析。脚本读取analysis.json必须明确UTF-8；首次补验使用Windows默认GBK失败，修正后重验。没有改冻结基线、原分析规则或现场配置。
- 引擎coverage：sources=200、analyzed=200、failed=0、unsupported=0、budget_exhausted=0；异常指标目标50、基线50，deep_observations=98、shallow_only_observations=329；全部源处理完成不代表所有观测均深查。比较method=raw_counts_only、trusted_pairing_unavailable，不能据计数相等宣称无退化，也不凭目录或合成类别强行逐帧配对。完成后验证版本数据清理及报告保留。
- 产物统一在outputs/v100sim-20261009/v100：target-100-traces.zip、baseline-100-traces.zip（分别100份Trace，辅助文件单独保留）、test-cases.json、operations.json、trace-inventory.json、catalog.json、download-files/captures（四组原始模拟源、操作ZIP和IO映射）、local_tools（合成查询及读取脚本）、analysis-summary.json、workspace中的实际报告及数据库。两组用例信息仍保存在来源清单。没有向正在运行的8765控制台插入任务，也未自动打开报告。
- 数据是小体积功能样例，不是200MB×200份的压力测试；356.36s含生成、查询、下载登记、分析、报告及验收，不能作为真实分析吞吐。真实内网数据库/下载鉴权、真实Codrax、商业Trace、Linux安装态、逐用例流水线与可信比较条件仍需独立验收。
# 2026-10-09：版本创建延迟到分析任务下载

- 按用户要求有意调整接入时机：version-import 只冻结版本选择、来源身份和下载配置指纹，登记 registered 数据并占用对应侧容量，不创建 prepare 任务、不下载 Trace、操作或 IO 文件。页面可直接勾选登记数据；analysis worker 在实际执行且尚无引擎映射时准备输入，完整校验成功后才提交引擎。旧准备任务继续兼容，根因规则、统计输出和分析缓存版本未改变。
- 注册幂等重放独立于下载；分析输入准备复用现有下载器、检查点、attempt 和取消约定，不复制下载规则。失败重试复验已完成文件后补齐缺失项；主动放弃尚未运行的数据也能清理并释放容量。调度允许目标/基线成对执行，普通上传仍等待准备成功。
- 验证包括创建及排队零下载、真实 worker 下载双侧、失败后复用已完成文件、取消与临时文件清理、注册重放及无任务释放；真实本地脚本/回环 HTTP/分析引擎模拟测试含目标100份与基线100份，共7 passed（440.19s，含小规模与200份合成场景，不是商用吞吐基准）。Node 网页行为检查通过，验收未下载数据可选及释放后不可选。源码包已重新构建；未升级运行中的服务，未自动打开报告。
- 最终版本登记/下载/调度检查36 passed；生命周期和分析执行检查通过，网页文案与已清理数据410语义按本次业务变化更新后10 passed。首轮发现登记容量未同步、旧测试仍期待“先下载”和409，分别修复登记占用与更新新契约断言；未重生成冻结输出基线。
# 2026-10-09：HiTrace 扫描移除多余文本前缀读取

- 核对共享目录快速身份后的剩余扫描：不再全量计算内容 SHA，但仍遍历目录、校验来源与属性及识别格式，不是只读文件名。发现 importer.detect 对 .sys 先读 1MiB 文本前缀、再调用容器探测；调整为直接调用既有容器探测，只读文件头与首段头。保留损坏容器判定、其他格式探测、解析范围、输出及缓存版本。
- 合成大载荷测试记录实际 read 请求，验证有效 .sys 仅读取两段头，非法 magic 仍返回 openharmony_sys_invalid；未以扩展名替代格式验证。PYTHONPATH=src，outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_sys_trace.py tests/test_shared_immutable_identity.py tests/test_workbench_shared_directories.py -q：31 passed，14.36s；git diff --check 通过。Linux 挂载目录几千文件的现场扫描耗时未测，不能由此承诺秒级完成；旧安装态需更新并重启。
# 2026-10-09：复用共享 Trace 已验证格式并区分扫描校验模式

- 普通分析提交携带准备阶段的 prepared_format；importer 仅在对应 immutable_shared 身份与当前属性一致时复用 text_ftrace、gzip_text_ftrace、html_systrace、openharmony_sys，避免准备后再次读取文件头。压缩包、未准备格式、旧内容身份继续原探测，未按扩展名宣称有效；解析事实与缓存版本不变。
- Trace导入扫描日志显示属性校验与全量校验份数，用于区分新共享数据与旧数据集/上传来源。旧数据没有自动变更身份；现场需更新安装并重启，新接入共享数据才带快速身份。窗口及启动仍使用自身格式探测路径，本项仅消除普通分析重复探测。
- Windows 项目 venv，PYTHONPATH=src，pytest tests/test_shared_immutable_identity.py tests/test_vnext_scan_progress.py tests/test_workbench_shared_directories.py tests/test_sys_trace.py tests/test_workbench_scheduler.py -q：58 passed，19.68s。测试阻止普通任务准备完成后的 detect 调用，并验证属性变化失败、旧数据不接受格式捷径、日志校验模式。
- 本机生成4000份不同小体积ftrace，以8线程调用scan(paths,workers=8,immutable_sources=identities,prepared_formats=formats)：4000 observed、0失败，端到端6.517s（含路径整理、属性校验、线程调度）。结果在outputs/scan-metadata-benchmark/result.json，合成文件同目录；不含数据准备、文件生成或事件解析，非Linux/NFS现场基准，不代表分析耗时。git diff --check通过。
# 2026-10-09：导入来源归属消除重复文件系统查询

- 用户反馈Linux200份Trace导入约100秒，现场日志尚未提供，未把本机性能当作现场验证。检查发现create_run为每份source遍历全部input_roots并调用is_dir，N份单文件输入产生N²目录属性查询。改为循环外筛选目录一次，保留最深输入目录优先、逐来源上下文覆盖、返回顺序和身份规则。
- 已登记不可变文件的scan不再在串行枚举阶段重复resolve/exists/is_file；在工作线程中做规范路径和属性验证，复用该次stat的size。validate_identity委托窄接口validate_identity_with_stat，仍比较规范路径、完整指纹和身份key，变化/路径替换继续失败。减少快速模式计数与格式查询重复resolve；普通未登记输入走原枚举/校验路径。
- 新测试实际create_run处理200份不同路径，禁止内容hash及格式再读，计数选中文件is_dir查询为200次，验证200 observed、顺序、父目录归属；目录输入验证最深输入根优先。PYTHONPATH=src，outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_shared_immutable_identity.py tests/test_vnext_scan_progress.py tests/test_sys_trace.py tests/test_workbench_shared_directories.py tests/test_window_task_protocol.py tests/test_startup_execution_reuse.py -q：45 passed，18.52s。
- 本机Windows合成200份，8workers，计时create_run（包括扫描、来源目录归属、导入保存，不包括文件生成和事件解析）1.275s，结果outputs/scan-metadata-benchmark/engine-result.json及其run目录。小文件快速模式不依赖内容体积，但此结果仍不代表Linux/NFS实际延迟；需更新安装、重启后核对属性/全量校验计数。未改变根因、统计、缓存版本或冻结输出基线。
# 2026-10-09：共享原始 Trace 路径发现与格式验证分离

- 按用户确认的不可变文件约定，新配置共享目录的.sys/.ftrace/.systrace准备阶段只冻结路径和属性、按后缀筛选，其他非Trace附件忽略。普通分析导入仅登记discovered/unverified_trace，不打开文件、不提前验证格式；实际parse任务验证身份和格式后使用既有缓存键与解析器。未配置旧根、旧数据集、上传及其他容器保持原内容校验策略，未自动迁移已有身份。
- 错误从准备/导入格式拒绝移到单文件解析，坏后缀文件仍明确unsupported/failed、不计已分析、不吞掉正常成员。恢复仍验证不可变身份，取消由原任务边界控制；大SYS批次仍启用原fact-record存储路径。scope_catalog对discovered来源仅获取操作元数据，不代表Trace事实已验证。目录根查询从每文件改为每选择一次。
- 扫描日志显示“路径登记（待格式验证）”，区别属性校验/全量校验。新增实际prepare和create_run测试阻止Trace内容打开，解析正常+伪sys验证coverage analyzed=1/unsupported=1，普通任务执行和恢复继续通过。PYTHONPATH=src，venv Python -m pytest tests/test_shared_immutable_identity.py tests/test_workbench_shared_directories.py tests/test_workbench_inputs.py tests/test_workbench_scheduler.py tests/test_vnext_scan_progress.py tests/test_sys_trace.py tests/test_window_task_protocol.py tests/test_startup_execution_reuse.py -q：113 passed/1 skipped，41.40s；local_tools与扫描日志10 passed，8.98s。Linux实际200份耗时及安装态未验证；未改根因规则、缓存版本或冻结基线，旧数据需重新接入才能使用新流程。

# 2026-10-09：混合目录提前过滤无关文件

- 配置共享目录在os.scandir的DirEntry阶段过滤既有Trace后缀，无关非目录项不再构建Path、调用Path.stat/lstat或进入准备队列；仍遍历子目录，保留候选路径安全、属性冻结、取消、数量与容量约定。文件数限额仅计算保留的待处理项及候选，附件不再触发限额。普通引擎目录扫描也先过滤名称/忽略路径/后缀，再检查is_file。
- 实际合成4000份.sys/.ftrace/.SYSTRACE和6001份.txt，禁止发现阶段打开任何内容、禁止无关文件Path.stat/lstat，得到4000候选、0错误并保持排序。默认max_files=10000下不再因10001个混合文件失败。Windows本机发现阶段3.625s，不含生成、持久化或解析；Linux现场未测。结果outputs/mixed-scan-20261009/test_mixed_directory_skips_unr0/discovery-result.json，合成数据同目录mount/capture。
- 复现：PYTHONPATH=src，outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_shared_immutable_identity.py tests/test_workbench_shared_directories.py tests/test_workbench_inputs.py tests/test_vnext_scan_progress.py -q --basetemp outputs/mixed-scan-20261009：72 passed、1 skipped，91.87s（含10001文件创建及整组检查）；skip为环境链接权限。常见文件系统目录项已提供类型，DT_UNKNOWN时系统仍可能查询属性。git diff --check通过；未改变根因、缓存版本或冻结基线。

# 2026-10-09：命令行 run_trace_vnext 本地不可变 Trace 快速导入

- 前次快速路径仅由控制台传递file_identity启用，用户实际使用scripts/run_trace_vnext.py；本次修正CLI run/import组合入口，显式选择immutable_local。本地.sys/.ftrace/.systrace使用immutable_local/1身份（规范完整路径、目标/基线、文件属性），导入不打开内容、不计算内容SHA，discovered/unverified_trace在实际parse任务中验证属性/格式后才转为observed或unsupported/failed。ZIP/GZIP/HTML及其他转换输入维持原探测，显式probe和Python create_run默认行为不变。原始根因规则与名称顺序未改。
- 共用目录发现改为os.scandir，DirEntry名称筛选先于文件属性检查，提前剪枝既有IGNORED目录，不跟随目录链接；保持排序、输入顺序及去重。run的preflight复用同一发现函数，保留路径存在、非空与配置检查。新身份首次切换导致缓存键变化但不覆盖旧记录；旧导入恢复继续原内容校验，后续新CLI重复运行可命中解析缓存。共享/本地kind明确区分，sha256兼容字段不再表示内容摘要。文件属性完全伪装不变的内容变更依赖不可变约定。
- 真实cli.main测试：禁止import打开Trace与调用digest；同名目标/基线来源身份分开，导入待验证；实际解析/成功恢复/第二次缓存命中/属性变化恢复失败；实际run的伪sys明确unsupported、正常成员observed；忽略目录剪枝与混合文件检查通过。tests/test_vnext_cli_immutable_import.py、test_vnext_cli_usability.py、test_vnext_scan_progress.py、test_sys_trace.py、test_window_task_protocol.py、test_shared_immutable_identity.py合计36 passed；entry_support、entry_architecture、cli、local_tools、scheduler合计41 passed。首轮1项失败为新测试Windows默认GBK读取UTF-8报告，修正测试显式UTF-8后重验，未改冻结基线。
- Windows10、Python3.8.3项目venv、8workers。实际CLI import合成4000份Trace加6001份无关文件耗时7.100s（包括扫描、来源归属、导入持久化；不含生成、run的preflight和解析），所有来源discovered，禁止输入内容读取。可复现：PYTHONPATH=src，outputs/workbench-local/venv/Scripts/python.exe outputs/cli-scan-20261009/benchmark.py；产物同目录result.json、settings.json、inputs及workspace。真实scripts/run_trace_vnext.py run单份合成ftrace亦完成，sources=1/analyzed=1、异常1/解释0，日志路径登记1/全量校验0；产物outputs/cli-scan-20261009/script-smoke/20261009-200905-68fb0de0。未打开报告或调用真实模型。
- 运行源码脚本更新代码即生效，不需要重启控制台；安装包入口需更新安装后再运行。Linux现场与大体积真实Trace未验证，7.100s不代表现场吞吐；维护docs/perfsage-vnext-usage.md中的模式、兼容与迁移说明。git diff --check通过。

# 2026-10-10：HiTrace 二进制事件解码迁移至 C++

- 新增 `native/sys_decoder.cpp` 与窄 ctypes 桥接 `native_sys.py`：直接映射原始 SYS，原始页排序/多 CPU 归并、字段解码和有界批量缓冲由 C++ 完成，每批 4096 条；元数据与调度/标记语义复用 SYS 模块，现有事实构建和分析决策保持不变。替换边界是事件迭代器，不是 CLI 或根因策略。没有大型 Trace 的文本转换、中间文本落盘或跨阶段复制；最终 Python 事实与 JSON 缓存仍存在，未承诺整体吞吐目标已达成。
- 保留事件顺序、线程身份、已知事件计数、错误记录跳过、预算失败和生成器关闭行为。显式 SYS ABI=2 检查防止旧库被按新结构读取；首次本地热重编译产生的新旧 ABI 混用事件测试无效，原日志保留且不计入性能结论。随后独立构建目录验证成功，产物装到项目默认 build。缓存语义版本、根因模板、预算和冻结输出未修改；现有 C++ 缓存身份包含库内容摘要。新增源文件纳入 canonical build、CMake 和安装包。
- 专项与既有 SYS、查询流水线、库定位回归：108 passed、1 skipped。扩展文本解析测试中 6 项已有 list/tuple 类型比较失败；用 `git show HEAD:src/perfsage/native_trace.py` 在隔离模块中复验同 6 项失败，未修改既有测试或生产输出规避失败。
- 真实两份 SYS 对照产物在 `outputs/sys-native-comparison-20261010`，不提交真实 Trace。Windows 10、Python 3.8.3、4 物理核/8 逻辑核、约 16 GiB 内存；应用解析缓存未启用、操作系统文件缓存未清空，独立进程顺序执行。官方工具来自用户目录，`-v` 为 4.3.5，命令 `Trace -e SQLite`，数据库记录另行核验。官方导出工作量与 PerfSage 完整事实构建并不相同，不能等同端到端报告耗时。
- 样本 A（151.16 MiB，2,840,204 事件）完整事实构建 Python 208.12s / C++ 解码路径 168.22s；完整事实 SHA-256 相同，额外结果校验分别 106.36s/124.77s，不算解析耗时。官方解析 27.26s、导出 19.97s，独立进程墙钟 49.43s；数据库包含调度片段 453,244、线程状态 924,156、调用栈 396,511，非空解析有效。当前原生解码路径仍未追平官方整体速度。
- 样本 B（124.71 MiB，2,341,843 事件）事件读取含逐条全量摘要校验 Python 125.43s / C++ 83.33s，事件与身份摘要均相同；完整事实构建 Python 175.58s / C++ 125.75s，事实摘要相同，额外校验分别 112.48s/91.81s。官方解析 22.32s、导出 17.60s，墙钟 42.67s，调度片段 345,340、线程状态 720,756、调用栈 322,796，数据库解析有效。最终核验记录在 `validated-comparison.json`，失败试验单独保留，不列入有效样本。后续重点是事实构建与持久化，而不是继续增加根因规则。

# 2026-10-10：改用官方 Trace Streamer 的 SYS SQLite 后端

- 用户决定优先复用官方解析器，不继续扩展自研 SYS 解码器。新增 `trace_streamer.py` 中的执行适配与窄 SQL 索引契约，正式入口自动发现项目 `tools/trace_streamer/` 或配置路径。SYS 从官方数据库直接提取窗口事实，没有转文本或再次全量 Python 解码；文本 C++ 索引及全部既有分析规则、根因槽位和前端模板保持不变。
- 帧、Fence 窗口、启动采用同一个事实索引组合点；SQL reader 不使用依赖 mmap 内部结构的 CompactWindowRecords。按窗口查询闭合状态和调用片段、保留半开语义及实际 TID/PID；线程身份不能将 ITID/IPID 当作系统 ID。频率与频率上限保留窗口之前最近的状态样本。Caller 从 thread_state 关联参数取证，D-IO 与 D-NIO 分开；唤醒以 instant 的明确内部线程关联映射。Binder 使用 destination slice 的明示链路，不能把 binder reply 的片段开始当作回复发送。异步结束线程无法确认则保留未知，不补造。
- 官方导出缺失的 filemap dev/ino、IRQ 原始载荷及异步结束线程能力明确标识；SQLite 行号不是原始物理 Trace 行号，received 计数也不等于自研原始事件计数。这是采用另一解析实现的有意证据差异，不承诺逐字节事实等价。可明确关闭官方后端做参考验证。旧的合成 SYS 参考读取测试改为显式 `enabled:false`，不改预期输出或冻结基线。
- 工具与配置摘要构成 SYS 后端缓存身份，工具摘要按文件属性有界复用，避免 4000 个任务重复读取工具二进制。StageCache 增加可选窄依赖验证回调，默认行为不变；解析定位器的数据库缺失/变更使缓存失效。导出独立依赖键与既有租约锁避免帧/启动不同预算同时重复调用工具，采用临时数据库、显式关闭连接、事务建立查询索引及原子重命名。工具失败明确报告日志，不静默执行耗时的 Python 后备解析。
- 解析缓存仅保存发现事实和数据库定位器，官方 SYS 不再生成第二份全量 fact-records；数据库本身仍有容量成本，未宣称缓存归零。工具放项目忽略目录，不提交二进制、真实数据或私人配置。正文统计/报告保持共用实现，未自动打开报告。
- 两份真实 SYS 正式 create/analyze/render 链路首次运行 117.948s；Windows 本机两个 Trace worker、每个官方进程一个解析线程、NumPy、100ms 帧长模式、不含 Codrax，应用缓存未命中，OS 文件缓存未清空。sources=2/analyzed=2/failed=0，25 帧深分析和32个正常对照，报告位于 `outputs/official-streamer-integration-20261010-v2/20261010-125903-701891ab/report.html`。首次失败试验为 Windows SQLite 写连接未关闭导致 rename 失败，已修复且加测试，不计入有效速度。该小批次不是 64 核/4000 份生产吞吐验收。
- 实际 SQL 窗口复核得到 transaction 647892 的明确 15214→13216 端点（141171739040→141171840603ns）、12 个 CPU 频点上下文与有效调度；启动定位读取复核发现原始 photos 启动，未用启动结果声称帧报告耗时。专项覆盖身份、窗口、资源、缓存依赖、导出关闭/并发/失败及启动共用路径，仍须在 Linux 官方工具与真实大批量中验收。自研 SYS 参考能力保留但不作为装有官方工具时的默认生产路径。
- 最终轻量回归：`test_trace_streamer`、`test_trace_pipeline_vnext`、`test_startup_execution_reuse`、`test_stage_cache_streaming`、`test_compact_windows`、`test_vnext_window_analysis`、`test_startup_windows` 合计 156 passed、1 skipped；无冻结输出更新。官方 Trace 全局范围用于时间窗边界验证，不因越界窗口再扫描原始 SYS。`git diff --check` 通过。
# 2026-10-10：补齐时间窗 Excel 模板 url 列

- 下载模板首表追加可选 `url` 列，说明页同步增加链接用途与示例，原有六列及毫秒单位保持不变。复用现有 `read_windows` URL 读取逻辑，不新增解析分支、不改变控制台链接安全策略。新增实际模板填充回归，核验 URL 与 Trace文件分离及小数毫秒保持。
# 2026-10-10：引擎变更后的恢复提示

- 沿用任务引擎既有修订校验，异常增加稳定 `analysis_engine_changed` 分类，由现有 worker 保存；不放宽检查点恢复条件。已确认不兼容的任务不再提供恢复操作，保留新任务重跑。前端恢复操作区域提示同引擎要求，并明确更新后需提交新任务；历史任务和报告保持不变。

# 2026-10-10：AOSP Excel 启动边界修复

- 时间窗应用定位兜底不再将 Excel 起点移到应用生命周期或焦点事件，避免桌面首帧在公共送显解析前被裁掉。自动定位但未关联输入抬手的记录也保留 Excel 起点；已关联的真实点击起点保持不变。这是输入范围修正，可能有意改变此前漏掉响应阶段的输出。
- 焦点仅用于 UI 线程身份取证，不能作为首帧必须在其之后的依据。时间窗兜底有生命周期时使用其起点，否则使用输入窗口起点查找首帧；复用公共送显与首帧绘制完成解析，不复制根因、阶段规则或前端实现。无法找到桌面证据仍保留未知，不伪造响应时间。
- 新增 2.1 秒 Excel 端到端回归与首帧绘制早于焦点事件回归，核验三大阶段和缺失证据处理；启动窗口、送显、自动入口、启动分析轻量回归共 77 passed。未接触内部真实数据、冻结基线或自动打开报告。需更新服务后提交新任务验证内部数据。

# 2026-10-10：成功任务只保留分析结果

- 用户要求成功后不保留原始副本、官方 DB 和过程数据。新增结果发布后的窄清理边界 `result_retention.py`，只清理固定名称的任务工作目录与检查点；报告、结果、复核结果和控制台必需的少量任务元数据保留。外部输入、用户配置、共享缓存和其他任务不在删除范围。失败、取消、部分完成不清理，以保留恢复能力；删除失败记录 `result-retention.json` 与日志，不抹掉成功结果。
- 新普通帧任务标记 `cache_scope=run`，解析、事实查询、调查和 Codrax 缓存移到任务独占路径，避免并发任务相互清理。旧导入记录缺少该标记时仍使用原有共享布局，恢复语义不变，旧共享缓存未自动删除。窗口和启动本来就使用独占输出目录，正式入口在最终结果发布后接入同一清理器；平台任务成功后清理检查点。
- 清理前核验所有目标及其后代解析路径，拒绝符号链接/重解析路径指向外部。Windows 新独占路径增加层级后曾触发 lease 文件路径长度限制，解析缓存采用短物理文件名并继续使用完整源摘要校验缓存身份；任务协议复验该问题已修复。缓存语义版本、分析规则、预算、冻结结果未改动。新任务不再保留跨任务热缓存，这是用户明确要求的存储策略变化，不承诺下一次运行热缓存速度。

# 2026-10-10：启动分支剪枝与独立启动并发

- 启动深查前按独占归属贡献筛选调用分支，不用父调用墙钟时长代替贡献。默认门槛为 max(5ms, 启动范围时长×0.001)，配置集中在 `startup_analysis.min_branch_impact_ms/min_branch_impact_ratio`；同线程同调用路径同状态先累计，再判定剪枝，避免重复小调用构成的大问题被整体丢掉。原始阶段时长与事实统计不删，剪枝数量、贡献上界与门槛进入 wait_analysis 审计。不改变共用确定性根因的判断与模板；查询次数预算仍为原来的每次启动32次。
- 同一 Trace 内独立启动不再按事实 owner 串行。线程 worker 使用独立事实字典、查询索引和根因查询缓存，只共享不可变的大型事实数组和只读送显索引，不深拷贝/序列化完整 Trace。源级只读时间索引先构建，描述启动时只投影相交状态及函数，保留原始区间边界及公共查询的完整源事实，用于跨线程/唤醒分析。
- 新增完成即补位的有界调度组合点，避免首个慢任务阻塞后续提交导致空闲 worker。终态报告与错误仍按输入序排列，保留取消检查和独立启动检查点。实际并发为线程，不宣称 Python CPU 工作获得线性多核加速。单次启动完成日志增加耗时、查询数、剪枝数量；原查询次数及取证预算未扩大。
- Binder 关键依赖将全源重复扫描改为请求线程/回复线程索引与二分窗口定位，保留原事务唯一性、回复关联、半开窗口和歧义拒绝条件。启动检查点新增剪枝策略身份，避免复用未剪枝旧决策；这是用户要求的调查选择变化，未重新生成冻结输出。
- 初轮启动剪枝/并发/阶段/高负载及图表回归89 passed；内部真实200秒任务未提供，未以合成测试声称端到端耗时已达到某个秒数。

# 2026-10-10：目录接入过滤无关文件

- 控制台 Trace 目录统一按 Trace 后缀过滤，不再仅限登记为不可变的共享目录；过滤发生在容量统计、复制和准备之前。用例操作、IO 映射等显式辅助输入仍由各自 kind/工具处理，不当作 Trace，也不删除原文件。
- 通用目录扫描排除生成缓存及虚拟环境目录；HTML/ZIP/GZIP 等通用载体通过现有格式检测确认含 Trace，避免报告和普通压缩文件污染 Trace 清单。任务冻结入口委托共用目录扫描，取消、源身份、解析预算与根因规则未改动。这里不是新增逐事件完整性校验。

# 2026-10-10：解析前获取业务范围与用例批次

- 创建导入记录时明确输出 `scope_catalog` 的开始、完成状态、用例数、操作区间数与耗时；恢复/分析入口在解析前输出冻结目录的加载状态，不重新运行可变工具。缺失/失败工具保持原先可继续分析的协议。
- 新 `case_batches` 只负责业务范围调度，通过源身份或目录范围归属组织用例批次，同用例目标和基线一起处理；目录覆盖多个用例时合并共享批次，避免猜测未对齐时间戳或同一源多次解析。无归属数据单列最后一批。目录归属预索引，避免对大型目录反复做源×操作匹配。
- 解析阶段一批完成后才提交下一批，沿用批内有界并发、缓存、取消和失败处理；合并回原始源顺序。后续总体匹配、代表选择、调查预算与统计仍保留原入口的全量协议，本次没有把每个用例改成独立任务，也没有伪称端到端全阶段流式处理。

# 2026-10-10：解析进度排除导入诊断条目

- 解析入队前重新分离有效后缀且状态为 observed/discovered 的 Trace 与非 Trace/失败/不支持条目，兼容旧导入清单。后者保留为 `import_filter` 诊断，不执行缓存查询、不计入解析进度分母或初始完成/缓存命中数量。解析前源身份检查发现不可用的输入也不伪装为缓存命中。
- 用例批次的总体进度按入队 Trace 清单计数，导入诊断在最终源清单中保持原顺序与状态，不删除历史输入、改变根因规则或生成虚假的缓存命中。

# 2026-10-10：hitrace 目录用例执行身份

- 对 `用例名_执行id/hitrace/...Trace` 以最后一个下划线拆分，保留用例名内部下划线。目录身份不依赖 Trace 解析或时间轴；同用例名但执行 ID 不同必须分批，同身份目标/基线目录内多操作 Trace 全部归入同批。
- 新导入源记录目录身份，scope_catalog 按用例目录而非整个版本目录获取 stepinfo；显式辅助文件上下文仍保留。批次目录身份优先，非约定目录使用 stepinfo 的用例名+执行ID，缺失 ID 不自行构造。日志和事件记录完整身份，不仅打印用例名。根因规则、匹配算法、查询预算未重写。

# 2026-10-10：恢复任务的引擎变更提示

- 去除操作菜单和进度栏里的常驻引擎说明，点击恢复原任务时使用控制台顶部 notice 提示重新分析/重新提交。已知不兼容只显示消息，不发送恢复请求；服务端恢复校验与权限约束不变，未提前发现的引擎冲突仍由既有请求错误处理显示到顶部。

# 2026-10-10：大批量入口静默阶段日志

- 正式脚本在导入引擎模块前立即输出 bootstrap；运行前检查、导入文件枚举、用例工具等待及分析前源身份验证输出开始/结束并每10秒心跳，显示当前目标/基线、路径、已发现/检查数量及耗时。不是以虚假百分比替代未知枚举总量。
- 通用阶段日志仅观察既有工作；文件枚举提供轻量目录进度回调，预检逐文件状态检查更新计数，避免两个网络目录扫描结束后才首次打印。未移除身份验证、不提前判定卡死、不增加 Trace 解析或修改规则/预算，后台心跳在失败时也停止。

- 补齐“运行前检查”之后的日志空窗：命令入口 Provider 加载单独记录，公开 create_run 从工作区路径解析/配置校验之前即启动 import_prepare 心跳，覆盖扫描后路径上下文整理、外部目录等待与导入记录发布；不改变导入参数或运行结果。

# 2026-10-10：Excel 启动调度与控制台阶段进度

- Excel 输入按唯一 Trace 有界并发解析、每源一次识别候选启动，按行有界并发定位窗口；解析事实直接传给共用 startup_pipeline，避免进入根因分析后再次读取同一 Trace。独立启动仍复用原有并发根因分析器，原始 Trace 数组不复制、不跨进程序列化，窗口/记录按 Excel 顺序发布。
- AnalysisProgress 增加可选窄进度回调，Excel 任务将解析 Trace、识别窗口、逐次启动分析的开始和完成计数写入 events.jsonl，调度器既有投影直接同步前端；检查点发布不再覆盖这组阶段进度。无回调入口保持原行为，根因规则、取证窗口、缓存身份和预算不变。
- 验证覆盖独立源及同源多行并发、每源只解析一次/候选只识别一次、输入顺序、失败完成计数和前端阶段单位。线程调度不承诺 Python CPU 密集分析的线性加速；尚未重跑真实大 Trace 性能基准。

# 2026-10-10：版本对比的当前用例日志

- 用例批次计划只输出用例数、执行数、批次数和 Trace 数；批次开始/完成输出当前唯一用例名和执行 ID，不打印目录内全部用例名称列表。目标和同身份基线继续按原批次一起处理。
- 多用例共享源无法确定单个正在处理的用例时，只显示 shared_cases 数量，不伪造当前身份；未归属批次同理。调整限于运行日志和遥测字段，不改变批次选择、分析规则或取证范围。当前 case_batch 对应 Trace 解析批次，不意味着后续全局分析已改为逐用例执行。

# 2026-10-10：stepinfo 操作序列工具日志

- scope_catalog 调用在导入阶段完成并保存到导入快照，后续 parse 只读取该结果，不再重新调用工具。每次按目录/版本侧调用打印 operation_sequence 开始、验证后的成功/失败/未安装状态、操作数量和耗时；可确认目录身份时打印当前用例名和执行 ID，不列出全部用例或操作名。
- 验证结果的日志从工具线程及时发出，避免有一个慢工具时其他已完成调用的日志也被等待顺序遮挡。可选工具失败依然降级继续主流程；协议、工具超时、调用并发数及操作序列排序不变。

# 2026-10-10：Fence 窗口目标应用选择

- 多应用窗口先排除桌面、Binder worker 和系统服务的目标候选，按当前窗口明确焦点证据优先，否则按应用绘帧区间内实际 Running 与绘帧数量选择唯一候选；重叠绘帧区间先合并，不以长帧墙钟耗时代替 Running。并列或缺少 Running 证据不猜测，输出目标应用待确认。
- 帧发现/平台过滤、身份证据查询、目标选择、范围决策保持独立组合；选择之后仅收窄应用帧集合，后台 Trace 事实保留供抢占与唤醒链分析。单线程候选不新增查询或修改输出；第一条确定性根因规则未修改。这次未调整 RenderThread 跨进程帧号关联和短帧根因分支。

# 2026-10-10：有效补充结论与未知占位互斥

- 按用户明确要求，有有效第二/第三条结论时移除“原因未明确”等确切未知占位，并按现有顺序重新编号；帧卡片标题同步剩余首条结论。没有有效结论、只有待核实候选时不移除未知占位。不按“待确认”子串泛化删除有具体阻塞对象的部分结论。
- 复用共用 append_explanations 组合点，保留具体确定性第一根因、不重新判定根因、不改证据与调查预算、保留诊断信息。不原地修改输入结论；这是明确的展示组合业务变化，更新对应行为测试但不重生成冻结输出基线。

# 2026-10-10：操作序列日志收敛为汇总

- 按用户要求，operation_sequence 不再逐目录打印开始/结束和用例身份，仅输出全阶段开始及汇总：调用数量、成功/失败/未安装数量、目标/基线操作数量与总耗时。异常细节仍通过既有 local_tool 诊断保留；工具调用、验证、顺序及 parse 前完成的约定不变。

# 2026-10-10：启动根因按状态选择取证

- 启动候选沿用原剪枝、顺序和最多 32 次深度查询预算。未缓存的候选先批量查询调度统计，复用 analysis/state_mix 的 60% / 80% 状态选择规则；单一状态仅查询该状态需要的证据，混合状态保留 all。Sleep 的阻塞线程仍通过既有递归取证进入确定性根因，不另写规则。
- 不改变调用边界、第一条结论、缓存身份或报告字段；已缓存的决策不执行新的浅查询。浅查询失败继续原逐候选完整取证及错误处理。额外浅查询不占深度调查预算，其批量大小受同一预算限制。
- startup_detail 日志增加 flow（含准备）、root_evidence、supplementary_evidence、trace_chart 的单次耗时，区分根因取证与图表生成，避免只看到整次启动结束后的耗时。
- 81 项启动根因、函数负载、执行复用和窗口调度轻量测试通过；六类状态对照完整取证输出不变。合成 3002 线程、纯 Running 单候选，每方案 5 次新决策：完整取证平均 103.44ms，按状态取证 1.13ms，输出一致。此结果仅验证局部省去无关证据的收益，不代表真实 Trace 或五窗口端到端提速；未重跑真实大 Trace 基准。

# 2026-10-10：精确用例归属与批次隔离修复

- Trace 路径的 hitrace 上级目录身份优先于输入根目录；存在 case_directory 的源仅挂接同侧、同用例名、同执行 ID 的 scope。source_id 快速挂接也执行该检查；工具返回的 source_id 在规范化记录中保留，不把目录级记录绑定到任意一个 Trace。
- source_batches 复用导入阶段的 Trace 接纳过滤（含自定义转换配置），非 Trace/不支持的源不参与连通分组。精确身份批次不再被模糊多用例源桥接，模糊源只保留未受精确目录保护的候选，无剩余归属时单独放入 unassigned；无精确身份的真正共享 Trace 仍沿用原共享分组。
- 137 个精确目录加一份版本根目录宽泛源的回归用例验证 137 个独立用例批次和一份未归属源；覆盖辅助文件不能连接批次、同名不同执行 ID、scope source_id 绕过和字段保留。此次为明确的归属纠错，不改变 Trace 时间、根因规则和调查预算。
# 2026-10-10：元数据短事务与任务发布隔离

- Catalog 初始化/迁移按持久化 schema 标记执行，不再在每次查询及写事务前重跑建表和迁移。增加 db(write=False) 的 mode=ro 连接；任务状态、取消轮询、历史查询等不占用 SQLite 写锁。晚到的旧历史数据先只读检测，仅有待迁移记录时开启迁移事务，保持弱身份兼容行为。
- 控制台 Store 只读连接同样使用 mode=ro，不执行 journal_mode 切换或 BEGIN IMMEDIATE。保留写事务有界重试，不重放已 yield 的事务正文；没有通过延长 timeout 掩盖长期持锁。
- checkpoint 读取/合并/编码/原子落盘、append_event、报告发布及结果清理移出 Catalog 写事务。新增窄职责 PublicationGate，使用当前任务目录中的操作系统文件锁与实例内可重入线程锁协调同任务发布、owner 接管、取消和终态更新，不锁住其他任务的文件发布或工作区数据库。
- publication_guard 先只读检查 owner/取消状态，再以条件 SQL 短事务重新检查并续租，事务提交后才 yield 文件操作。owner 接管和取消遵守相同任务 gate，避免先读后写的竞争窗口；终态更新检查 owner，失去 owner 的执行者不能清理新执行者数据。锁文件不删除，避免运行中更换锁 inode。
- 增加独立 SQLite 写连接在 checkpoint/发布回调内仍能提交、只读查询与持有写锁并存、取消等待同任务发布时不占数据库写锁、8 个启动 checkpoint 并发合并无丢失等回归。未改变分析规则、取证范围、预算或报告模板；未在真实 Linux 环境重跑 45 秒持锁实验。

## 2026-10-10：大任务收尾与自动取消诊断

- 增加只读报告追问检索组件，职责独立于分析规则和动作提交：按当前／明确任务授权读取已发布 report.html，流式哈希校验，有界提取相关文本并忽略 SVG、脚本、样式及文件导航。仅把摘录提供给对话模型，要求事实出处、区分推断和缺失证据；回答不修改结果也不能触发任务变更。引用合法性验证不是语义真实性证明。等待发布、归档和无模型状态有明确答复；不读取整份大结果 JSON。

- 对话明确给出秒单位起止区间时，服务端确定性转换为毫秒并选择既有时间窗入口；启动保持 startup 类型。前端将区间绑定到所选唯一 Trace 的登记 asset_id，仍由原窗口校验、任务提交与分析引擎处理；不接受模型编造时间或任意路径，多 Trace 时要求明确单个输入。确认摘要展示 Trace 时间轴起止时间。

- 自然语言分析意图集中规范业务别名：东湖丢帧／AOSP 丢帧／双框架丢帧统一为 aosp 平台；附件快捷路由、无模型路由和模型草案校验共用同一映射。只选择平台，不改变丢帧检测模式、取证范围或提交确认；启动及混合平台不套用丢帧业务别名。

- 修复对话消息作为 flex 子项被压缩导致状态卡片溢出、后续消息重叠：消息保持内容高度，仅消息容器滚动，输入区不收缩且文本框与操作按钮分行。请求完成后隐藏等待秒数和停止等待按钮；保留错误与处理状态及会话隔离，不影响后台任务。

- 对话分析提交确认使用确定性的中文摘要，展示数据名称、分析类型、平台和判定方式，不展示原始请求 JSON 或内部 ID。原提交草案、确认后身份检查和幂等请求保持不变。

- 对话输入框焦点反馈改为整个输入容器的灰色细边框，避免 textarea 的全局紫色 outline 外扩到附件和发送按钮；按钮的键盘焦点提示保持不变。仅调整局部 CSS，未改变消息提交或分析规则。

- 控制台报告登记对结果建立一次范围索引，替代每个 Trace 遍历完整 JSON；每个来源的半开区间、顺序和去重保持一致。哈希采用 1 MiB 分块，不整份读入；文件读取和索引构建移出 SQLite 写事务，最终短事务重新校验取消、授权、attempt、run_id 和请求身份。
- Fence 窗口结果以同样的缩进格式流式原子写入，复用既有 fsync/replace/retry 约定。完成回调只返回状态，任务收尾不再为状态重复解析大结果。新增结果写入、报告渲染及控制台发布日志和发布进度。
- 明确业务调整：上传/项目配额不再充当分析产物的默认 2 GiB 上限；独立 max_output_bytes 默认为未指定，显式配置仍生效。没有取消内存、配置的运行时长、CPU 时间或磁盘空间保护；未配置输出预算时不重复扫描整个任务目录计大小。所有资源超限类型提供诊断及日志。
- 轻量回归包含 4000 个来源的范围索引契约、哈希期间独立写连接可提交及取消重新校验、上传配额与分析输出配额分离。4000 份真实 Trace 的端到端性能/峰值内存没有在本地验证，不据此声明规模验收完成。

## 2026-10-10：控制台历史结果归档

- 新增独立的结果存储生命周期组件与 schema v2 小型索引表。归档/加载仅迁移已登记结果，不依赖根因规则、解析器或渲染格式来修改结论；任务身份和原报告访问入口保持不变。
- 服务端固定配置 result_archive_root，支持运维挂载 NFS/SMB 大容量存储，不允许 HTTP 请求指定任意归档路径。ZIP64 分块写入、校验及恢复，不 extractall，不加载完整 JSON；文件操作位于短 SQL 事务外，最后重新校验授权和产物身份。远端确认完成后才删除本机登记结果，原始输入及共享目录不删除。
- 后台独立单传输槽，控制台显示归档/加载状态与字节进度。重启中断可重试、加载失败不发布半成品、再次归档复用同一有效包。没有自动归档正在运行的任务，没有迁移私人配置或服务账号库。
- 文档说明远端挂载、权限及备份责任、CLI 未登记结果边界。验证使用合成结果和本地临时目录模拟归档端，未连接真实归档服务器或搬迁现有用户数据。

## 2026-10-11：适用于性能工作台的会话能力

- 独立 Conversations 组件负责账号私有的会话快照与搜索，HTTP 组合入口负责登录、CSRF 与任务/附件引用授权。schema v3 增量迁移兼容 v1/v2 备份，JSON 校验和编码在短写事务外；新增功能不调用分析策略或改动第一条根因。
- 快照只允许文字、有限模型历史、草稿和登记引用；不保存 DOM、执行草案、附件字节或凭据。版本号防止多页面静默覆盖，归档/删除会话不变更任务及产物。会话最多200个，100条消息，192 KiB/快照。
- 前端沿用现有聊天页，补齐服务端历史恢复、搜索、置顶、归档、重命名、删除及消息复制/编辑/重新生成。重新生成仍经过原计划校验及提交确认，不引入任意执行；恢复快照不恢复确认按钮。
- 轻量验证覆盖账号隔离、引用授权、CSRF、乐观版本冲突、旧库迁移、输入预算及浏览器处理器恢复/不重放。没有引入模型流式输出、修改任务共有权限，也不据此声明真实模型答复质量已验收。

### 对话工作台视觉统一

- 统一侧栏、导航图标、会话菜单、消息排版和输入区的色彩/间距层级；合并聊天页重复样式，不改变分析报告页面或根因规则。响应完成后隐藏纯等待提示，错误提示及任务进度仍保留。
- 原有会话保存、附件接入、确认、键盘交互及焦点/非压缩滚动边界保持；使用本地图标，不依赖外部字体或图像请求。
- 按用户要求将工作台强调色统一为黑色/中性灰，移除对话、侧栏、附件及会话控件的绿色色调；监控中表达运行状态的语义色保持，不改变分析逻辑。
# 2026-10-11 对话工作台视觉骨架收敛

## 一次性预约执行（2026-10-11）

- 工作台调度队列新增持久化执行时间，服务元数据平滑迁移到 schema 4；未到期不占用分析执行槽，重启后保留并补执行到期预约。权限、输入校验、取消及恢复沿用原有路径。
- 预约解析属于输入接入，执行时间不进入引擎配置/Trace 时间窗，不创建另一套调度器或根因规则；请求身份包含预约时间，重复提交保持幂等。
- 表单支持本地时区选择，对话明确日期时间按北京时间解释并保留提交确认；含糊时间拒绝推断。第一版不引入周期任务。
- 行为测试覆盖未来任务跳过、恢复后到期排队、取消/权限撤销、启动前二次时间检查、接口幂等及元数据迁移。

## 对话统计图表实现记录

- 输出品牌水印（2026-10-11）：所有正式帧/Fence/启动及批次、范围预览、调查 HTML 使用共用离线水印投影；SVG 图表在底部新增留白放置 Codrax 标识，动态挂载仅检查新增节点，跳过小型导航图标且幂等。不改变根因、时间范围、取证或内部 JSON 契约。
- 统计 Excel 增加 Codrax 文档属性、打印页脚与口径标识；CSV 使用独立“生成工具”列，不向数值字段插入标记。原始 Trace、外部输入与证据文件不修改。新生成产物生效，历史文件不批量覆盖或改变摘要。
- 验证记录：`test_reporting` 的帧 ID 旧字符串、总览旧标题和旧自包含内容三项断言在禁用 `watermark_html` 后仍失败，确认是已有基线不一致；未重写冻结测试/样例。SVG 水印专项验证独立留白、幂等与图标跳过，启动展示、统计导出及相关报告回归另行通过。

- 控制台品牌标志（2026-10-11）：黑白 Codrax SVG 复用在侧栏、登录品牌及浏览器页签；纳入 UI 发布摘要与静态资源白名单，发行包携带矢量资源。仅修改品牌展示，不修改分析报告或业务逻辑。

- Codrax 测速修复（2026-10-11）：记录实际分析子进程的父链身份，以 PID 与创建时间校验其属于工作台任务，不再要求子进程等于调度外层进程。每个端点保留有界、小型 `codrax-metrics` 摘要，清理调用工作区不删除测速结果；读取仍限制到注册运行目录，不放宽进程归属规则。
- 实时速度为最近60秒成功调用吞吐量；历史为该轮测速开始到最后调用完成的成功调用吞吐量，不包含随后生成报告的时间。失败单独计数，未完成调用及缓存不作为完成样本。无样本/记录不可用显示“暂无实测”，去掉虚构的默认速度。
- 合成回归覆盖子进程身份、错误创建时间拒绝、结果清理后摘要保留、无样本及历史速率口径；遥测失败仍不得影响根因、缓存或执行结果。

- 2026-10-11：取消图表类型选择，后端按类别数、统计指标及版本侧自动投影展示形式；单项表格、少量主要根因数量构成饼图、其余类别对比柱状图。移除分类折线图绘制，旧会话查询保持兼容；不改变统计数值或根因规则。

- 工作台新增只读统计接口，复用已发布结果、既有主要根因命名及影响时长投影；不改根因决策或 Trace 分析。明确范围为结果中的丢帧／窗口记录，不含未取证帧，按版本侧和 observation_id 去重。
- 图表与表格使用同一份聚合数据；支持分类柱状图、分类折线图、单侧不超过20类的饼图、表格排序筛选、CSV及Excel导出。折线图明确不表示时间趋势，图中前20项与完整表格分开说明。
- 服务端使用 ijson 流式读取已注册并校验摘要的分析结果，不将完整大型 JSON 再次常驻内存。统计分组超过1000项明确拒绝，不能默默截断。
- 会话只保存图表查询引用；重新加载时必须通过既有 report.read 权限重新取数。图表数据不发送到模型，统计指令不要求LLM配置。Excel及CSV防公式注入。
- 第一版支持丢帧及Fence窗口原生findings；启动统计尚未增加，不能用帧统计口径解释启动结果。未支持的结果返回明确提示。

- 去除对话请求状态及错误提示的外框（包括工作区容量不足），与普通回复保持一致；仅修改展示样式。

- 登录后的工作台只保留侧栏品牌，账号菜单固定在侧栏底部；登录和强制修改密码页面仍可访问原账号操作。
- 空白会话的标题与输入区居中；开始对话后隐藏首页快捷按钮，消息采用固定阅读宽度，不重复显示助手名称。
- 附件、发送、复制、编辑和重新生成使用本地 SVG 图标，保留可访问名称和原有事件处理。
- 空白状态由消息展示层计算，不改变任务提交、会话保存、权限或分析规则。UI 行为回归补充 SVG DOM 与空白状态样式检查。

### 历史输入清理后的容量统计修复

- 附件准备和 ZIP 展开发布的配额统计仅计入 available=1 的资产，历史清理保留的不可用元数据不再占用文件数量和字节配额；资产 ID 去重仍包含全部历史记录，不复活已清理资产。
- 使用合成 Trace 验证清理后在相同字节及文件数量配额下可再次上传并完成准备；不修改分析、结果保留或外部原文件。

### 分析配置对外命名统一

- 旧默认配置名称迁移为“默认分析”，前端配置列表和提交确认共用显示命名，兼容尚未迁移的历史名称。仅改名称，不改配置内容、任务参数或执行规则。
- 对话服务未就绪及请求失败使用中性服务提示，不向普通用户暴露是否配置模型；内部错误类型和配置验证保留。

### 对话分析任务消息收敛

- 分析草案仅显示一次提交确认，提交后在原消息内更新任务和进度，不重复追加草案回执、提交回执及复制操作。保留显式确认、防重复提交、会话身份校验和历史保存约定。
- 任务进度限制阅读宽度，灰黑进度条；运行中提供任务入口，完成或部分完成才提供报告入口。其他工作台操作沿用原确认逻辑。

### 帧耗时默认判定阈值调整

- 有意的业务变更：frame_duration 未显式配置阈值时统一要求耗时严格大于33.3 ms，不再按刷新率采用一个刷新周期。显式阈值仍优先，雷达和帧间隔判定不变。
- 调整检测版本避免新任务复用旧筛选结果；合成数据验证60/90/120 Hz下边界及显式阈值覆盖，不重新生成冻结基线。

### 缩写应用线程名恢复

- 在丢帧权威筛选之前复用调度 comm 名称恢复，仅处理名称为空或 `<...>` 的绘帧线程；避免 android.anim 的匿名头部绕过排除规则。查询结果缺名时复用同源恢复名称，再执行既有应用身份推断。
- 无有效名称时不把 `<...>` 当成应用名；不猜测应用显示名称，不从其他进程借用名字。合成 Trace 验证 QQ 音乐名称恢复及 android.anim 排除。

### 自然语言共享目录分析

- 从显式登记来源名称及字面相对路径生成目录接入与分析草案，不搜索任意服务器或暴露来源绝对路径。名称不唯一要求用户明确；路径和权限仍由既有接入接口验证。
- 一次用户确认后复用目录接入、附件准备及分析提交流程；不在准备前解析 Trace，不自动操作其他目录。等待超过既有准备预算或会话变化则停止后续提交，已接入数据仍可在工作台使用。

### AOSP 动画线程排除规则贯通

- 普通帧耗时检测在产出指标前排除 android.anim；时间窗候选和负载候选复用同一大小写／空白规范化规则，窗口加载也执行匿名绘帧线程名称恢复。操作帧统计不纳入该线程的帧。
- 雷达、帧间隔、marker、外部帧及Fence关联继续复用既有筛选；不删除线程事实，它仍可作为其他应用问题的依赖证据。验证四种检测入口和窗口候选，不修改其他线程的根因分析逻辑。

### 对话任务详情导航修复

- 对话进度中的“查看任务”按用户显式操作切换到任务管理，再复用既有详情加载。允许该明确点击越过助手自动导航抑制，不改变后台分析或会话状态。
- 行为测试覆盖对话页及助手处理中点击任务入口后页面与详情均即时可见，不再在隐藏页积存详情。
- 补齐历史会话恢复后关联任务、任务查询回复和Agent槽位任务入口，统一使用显式导航；新增历史会话按钮点击回归，防止只修复新提交任务入口。

### 用户界面隐藏内部失败计数

- 任务详情不再直接展示 analysis_coverage／coverage 原始 JSON 或通用 analysis_failed 诊断提示；实际失败状态、后台诊断和恢复控制保持不变，不把未完成任务呈现为成功。
- 行为测试覆盖有、无顶层 error_code 两种失败响应，验证内部计数不出现在用户页面。

### 核心性能问题问答路由

- 补齐“核心问题／主要问题／性能问题／问题是什么”的报告提问识别，复用已发布报告的权限校验、短任务编号解析、受限摘录和引用回答，不再仅将任务元数据交给对话模型。
- 保持取消、重新分析等操作意图优先，不触发新分析；回归覆盖用户原句与当前任务指代。

### 官方解析失败后的原生兜底

- 在共用 Trace 加载入口接入原生读取兜底：官方进程非零退出、执行超时／启动错误、无效导出或事实映射失败时，沿用原始来源、原生解析器和原预算继续。普通帧、时间窗和启动入口无需复制规则。
- 字节／事件预算、来源身份变化、取消和配置错误不作为官方工具失败吞掉；原生解析仍失败则保留真实失败状态。日志记录后端切换，不替换后续根因分析。官方解析缓存身份增加兜底策略版本，旧失败缓存不复用。
- 合成回归覆盖工具失败、事实发现失败、事件预算不绕过；不修改冻结输出基线。

### 总结性报告问答与操作分离

- 已发布报告问答使用只读总结提示词和 reply 输出，不再要求任务操作字段。任务编号等附加路由信息不影响有效引用回答，也不会触发操作。
- 保留报告引用校验；无效引用、格式错误或非对话动作只返回可核对的报告摘录，不接受无依据结论，不把内部“操作格式无效”错误抛给总结提问用户。

### 对话流式响应

- 新增受会话权限和原有助手并发额度约束的 NDJSON 通道，复用同一准备／报告读取／意图校验流程；模型 SSE 内容按有界正文解析输出，只预览 chat／报告文字，完整操作计划仍校验后一次性返回。
- 前端使用分块 UTF-8 解码与按动画帧更新当前消息，不重绘会话。最终结果替换临时正文；未校验预览不写入会话历史。停止／断连终止后续文字发送，不取消任何后台分析任务；并发额度直到有界模型调用退出才释放。
- 心跳与读取报告状态避免长时间无反馈，禁用代理缓冲。保留非流式接口兼容现有调用；测试覆盖转义、输出界限、操作不预览、权限与额度释放。

### 分析 JSON 仅供内部使用

- 所有任务的 analysis.json 统一从用户产物列表隐藏，直接访问下载／在线接口也返回不可用；既有历史产物同样受该策略保护，不只隐藏前端按钮。
- 文件继续保留供报告生成、统计和内部查询使用，不改变分析内容或归档数据。回归覆盖普通帧、Fence窗口和启动任务的列表及直接访问。

### 报告总结读取动态概览事实

- 已发布报告的核心问题和分布由 REPORT_DATA 动态渲染，不能只抽取静态标题与说明。总结问答在同一已校验报告中只读解析 JSON 概览字段，不执行脚本，不重算根因和统计，不读取大型帧图结构。
- 优先提供概览原有核心问题、影响帧数／占比、问题证据和应用分布的限量事实摘录，用自然语言字段显示；保留一般问题的文本检索。不把章节功能说明当成性能结论，不输出未配置基线的基线零计数。
- 回归覆盖分块脚本、转义字符、动态概览优先和脚本不可执行；历史报告内容与原统计口径保持不变。

### 对话任务配置弹窗（2026-10-11）

- 官方解析失败诊断开启工具 ERROR 日志，并将阶段、退出码／超时／系统错误、调用参数、耗时及最多4096字符输出尾部嵌入原异常，供任务日志保留。读取日志最多16KiB，清理解析缓存后仍能追溯具体报错；不修改解析契约、缓存版本或兜底范围，不向对话模型发送工具日志。
- 官方 Windows 工具在 f95cd395 的实际任务副本路径上可重复报文件不存在（退出码1），相同文件用正斜杠路径解析成功（退出码0）。仅在子进程边界将 Windows 输入／输出路径转换为正斜杠，POSIX 路径保持原样；不改变源身份、复制位置、预算、数据库语义或缓存版本。原生解析兜底继续保留。真实任务路径对照验证及三平台导出／缓存复用等19项轻量测试通过。
- 附件容量统计统一按有效资产的存储路径去重（同一路径取最大登记大小），排除 available=0 与 cleaned 数据集；上传目录仍计入真实文件和未完成上传，不同路径的相同内容仍分别计费。上传准入与数据准备发布共用窄查询，防止历史共享目录引用重复占用项目配额；不扩大配额、不删除历史报告或共享文件。48项输入测试通过、1项平台测试跳过，当前工作区模拟增加400MiB附件准入通过。
- 重复附件接入共用 admitAttachment：后台 Worker 按1MiB分块计算 SHA-256，对话和数据接入页先请求 uploads/reuse，命中不再上传文件体。服务端仅查询当前授权项目的有效、已准备上传，重新校验实际文件大小、指纹和内容（哈希在写事务外），不凭文件名、客户端摘要或历史元数据直接信任文件。复用新建本次选择的资产／数据集元数据，保留当前用户、文件名、目标／基线角色及类型，引用同一存储路径不增加文件副本；继续委托原准备流程。自动清理的版本下载不参与复用。缺失／变化／已清理文件走正常上传；切换用户或项目时停止前台复用请求。指纹算法分块边界与标准 SHA-256 对照、跨用户／跨项目／角色切换／CSRF／篡改测试，以及真实 UI 请求行为覆盖。

- 帧卡片标题和版本详情统一展示帧标识（AOSP doFrame／鸿蒙 ReceiveVsync 前缀）；鸿蒙数字取已关联 ReceiveVsync 的 vsyncId，不能将 OnVsyncEvent 的 now 时间戳当作帧号。未关联时明确标注帧号未关联。多帧窗口单独投影 frame_display_name；vsync_id、帧匹配键、统计与取证不变，区间卡片标题仍为开始～结束时间，应用绘帧分析范围仍由 OnVsyncEvent 确定。

- 报告总结问答仅突出主要问题；证据引用仍在服务端校验，不再附重复的引用全文。回答末尾的报告卡片通过已授权产物接口读取下载／在线阅读入口，不接受模型提供的 URL；会话仅保存任务身份，重新打开时重新授权查询产物。

- 对话分析草案使用原生 dialog，移动并复用工作台唯一分析表单，不复制任务提交或分析规则。取消不提交；重复提交沿用请求幂等保护；提交时校验登录代次和会话身份。
- 自然语言“分析共享目录”不再增加“确认接入并分析”按钮：用户明确请求后通过原目录接入和数据准备流程加载，期间显示转圈状态，再直接进入唯一的分析配置确认弹窗。后台分析仍只在弹窗提交后创建；独立“导入目录”保留确认。准备失败或会话／登录代次改变不弹窗，等待动画在 finally 清理。真实前端行为测试验证等待、无额外按钮、默认平台传递及最终弹窗。
- 默认选项沿用自然语言意图解析，支持 AOSP／鸿蒙与帧耗时阈值；时间窗、启动分析隐藏无关故障参数。帧耗时滑块范围 33.3～500ms，明确修改只影响新任务。
- duration_threshold_ms 是经过窄边界验证的任务级覆盖，随请求冻结、摘要和恢复保存；运行装配写入既有 jank_detection.frame_duration_ms，不修改配置档或原根因逻辑。

- 高负载根因标题只在共享前端展示层压缩函数名：C++ 长签名取方法名，函数名最多15个 Unicode 字符（含省略号）；阻塞关系和“高负载”机制不裁掉。帧卡片、概览核心问题、问题清单与启动问题／时序标记共用该格式化，悬停标题和详情保留完整名称。原始根因名称、统计分组、过滤身份、证据关联及分析规则不变，短名称碰撞不合并根因。新增标题与原有时序交互测试通过。

- 上传复用与解析／分析解耦：已发布资产只要仍有效、未清理且实际字节校验一致，即使原数据集尚在准备或准备失败也可复用文件；新的数据选择仍委托原准备流程重新验证格式和输入契约。上传复用不查询引擎版本、不信任失败的解析结果，不放宽文件类型、授权或清理边界。引擎变化仅影响分析结果复用，既有文件不重复上传；四种准备状态及引擎无依赖回归覆盖。
- 任务详情改为居中圆角浮层，配独立遮罩；关闭按钮和点击遮罩共用关闭逻辑，清除选中身份并递增详情查询代次，避免关闭后异步请求重新打开。切换页面同时收起浮层。提示消息居中、圆角和柔和阴影，点击可收起且6秒自动消失，不再长驻遮挡右上角关闭按钮。行为测试覆盖遮罩关闭和消息关闭。
- 对话明确提到任务完整 ID 或8位短编号时，在历史任务库补充精确匹配，不再受最近20条上下文限制；读取报告仍经过既有资源授权。短编号碰撞不任意选任务，分别提示编号歧义、任务不存在、报告文件缺失或结果已归档，不能把已提供编号误说成未指定任务。测试覆盖历史任务、短编号碰撞和文件缺失。
- AOSP 帧卡片身份使用主线程 doFrame 的 VSYNC ID，目标和基线共同修复；高负载子函数仅作为根因，不再用 measure 等名称冒充帧号。缺少显式 ID 时仅接受同线程、包含当前分析范围的 doFrame 证据，否则明确帧号未关联；不改变根因、统计分组和原始身份。回归覆盖子节点、其他线程干扰和缺失证据。
- 在线报告不再额外追加“本任务 Trace 来源”区块及其摘要按钮，沿用共享报告渲染器输出；证据登记、授权接口和分析事实保留。回归以存在登记证据的任务验证来源区块不出现，报告沙箱和下载契约不变。
- 报告应用标签不显示 `<...>`：优先保留明确应用身份，缺失时采用已存进程名、主线程名或主线程轨道证据，再按来源批量恢复 sched_switch 名称；无法恢复时明确“应用未识别（主线程 TID …）”，不根据其他线程或函数类名猜应用。仅为展示建立浅层 scope 覆盖，不修改原分析事实、不复制大型 Trace；测试验证完整标签、既有身份保留及原始输入不变。
- 用户任务详情不展示采样峰值内存和内存／磁盘／CPU资源配置数值，保留执行耗时和进度；资源限制仅提示可理解的停止原因及联系维护人员。后台资源采样、预算执行和诊断保留，未删除运维数据；行为测试验证有峰值采样时仍只显示耗时。
- 无丢帧报告不再把来源扫描的 frame_applications 补成零丢帧应用，也不据此开启应用分析页；丢帧应用分布仅保留目标或基线确有丢帧的应用。原始来源清单仍保留，不修改检测与统计事实；显式业务回归将空丢帧应用分布期望改为空，冻结重构基线不重生成。
- 居中任务详情移除旧侧边抽屉在登录工作区内的 top:0 覆盖，避免与 translateY(-50%) 组合导致顶部越出视口；样式回归明确禁止这条旧覆盖，沿用视口高度限制和内容滚动。
- 控制台进度与详情、执行历史共用中文阶段映射，代表帧深度分析和全量深度校验轮次明确显示；未知内部阶段或状态使用中文兜底，不直接透出英文标识。仅改变展示，不改变引擎状态、调度或缓存身份，回归覆盖具体阶段、动态轮次和未知标识。
- 页面工具栏刷新只委托当前页面的数据加载，不重新执行登录初始化或切换导航。任务管理保留搜索、状态筛选与登录代次，只请求任务列表；刷新期间禁用按钮，完成或失败后恢复。真实前端行为测试验证请求范围、页面保留及筛选条件不变。
- 对话新增独立“跳到最新消息”圆形箭头，不写入会话消息或快照；在距离底部超过80px时显示，点击直接滚到最新消息并隐藏。滚动、消息变动、窗口尺寸变化更新可见性，按钮位于输入区上方不遮挡附件或发送控件；键盘和辅助阅读标签保留。真实前端行为测试覆盖上滚显示、点击跳转、接近底部隐藏及短对话隐藏。
- 时序箭头抓大放小：前端按被唤醒线程的等待段长度选择最多两条主线程主要链路，保留每条链的多级连接（最多8级）；普通上下文唤醒需等待至少2ms且不小于窗口5%，已明确标记的根因关系不受该上下文门槛限制。短促唤醒不默认铺开，线程说明仅显示短标签，完整说明可点击查看；原关系数组不裁剪不修改，提示分别说明显示数和提取总数。密集短等待回归验证只画主要箭头及原数据不变。

- Trace 缩略图不隐藏已有线程，而在线程名下明确显示根因证据编号及真实的线程关联：源线程→目标线程、唤醒／锁持有／事件关联类型和对应时间；长说明可点击查看完整信息。既无根因事件也无关联的轨道标明“同期上下文（未关联根因）”，不将同期活动冒充阻塞证据。原关联线与多级链路均保留，原始事实和根因不变；回归验证线程保留、具体关联说明、上下文区分和输入不变，既有时序交互测试通过。
- 普通帧时序投影补充已提取的真实 sched_wakeup 事件，解决仅 Sleep 专项图有唤醒箭头的问题。仅连接图内已存在的两端线程、时间在半开窗口内的事件，按时间排序、去重、保留源事件身份并限制64条；索引使用独立 chart_wakes 键，避免与等待区间查询缓存混用。沿用共享 SVG 箭头绘制，不重新读 Trace、不改变根因规则，不把唤醒链解释为锁归属；没有实际事件不生成箭头。

- 分析提交新增项目内跨用户语义复用：完整、已冻结输入的摘要、目标／基线角色、用例执行身份、辅助上下文、时间窗、配置、阈值、平台和引擎／服务版本共同确定任务身份，不依赖上传／数据集随机 ID。文件指纹查询在只读连接和线程池完成，不占目录写锁；索引查询与新任务登记在短事务内原子执行。正在运行时关联已有任务，完成且报告存在时直接返回下载／在线阅读卡片；失败、取消、部分完成或报告缺失重新提交。显式重新分析保留独立重跑语义，跨用户复用仍执行项目授权，原任务和创建者不变。
- 预约任务、未准备数据、含错误的输入、Excel 中尚未冻结的远程 Trace 不进行语义复用；归档报告未加载时亦不冒充本地可读结果。历史任务无复用索引时在只读连接回查已完成报告，必须由原引擎冻结元数据证明版本一致，再按完整输入／配置身份匹配并回填索引；纯前端样式版本不触发重新分析。旧引擎或身份无法证明的历史结果不复用。原始请求幂等冲突约定通过独立请求映射保留，未修改分析规则或解析缓存版本。
# 操作归属时间锚点（2026-10-12）

双 Trace 帧级对比入口：无业务用例／操作信息且目标、基线各只有一份明确来源时，建立独立 frame_source_pairs 范围；不伪造业务层级、不修改原 raw_counts_only 统计契约，也不要求基线有丢帧才能匹配。以应用记录名称（或明确15字符包名后缀）找到唯一基线绘帧线程，将全部候选帧委托共用 InteractionFrameMatcher，仅对选中的基线帧查询事实。目标丢帧选择、正常基线零计数和候选不确定性保留。业务配对优先，多来源无身份不任意配对。分析指纹新增 explicit-two-trace/1；回归覆盖正常基线、多个来源拒绝以及真实引擎无操作入口。

启动对比沿用 run_startup_analysis → analyze_startups 共用入口，不依赖帧级统计配对契约，不因缺少用例／操作降级为单侧。新增三平台回归验证无业务层级时仍产生双侧首帧统计和具体执行增量；空业务字段保持空，不构造未知用例／操作，不为入口一致性复制启动决策代码。此处验证的是同应用启动群体对比，不宣称每次启动已按次序建立一对一对应。

按已明确的采集约定，文件名 @ 前的北京时间对应 Trace 第一条事件的内核时间；无显式时钟同步点时，使用该配对作为正式锚点，而不是 estimated_first_event。换算只生成归属投影，不改写原始内核时间，不读取 @ 后缀作为时钟，不额外扩展一秒操作窗口。目标与基线每份 Trace 独立转换；帧完整落入操作半开区间才确认归属，跨边界不裁剪、不伪造操作。无效文件名或缺失内核起点仍明确无法对齐。显式同步点与冲突检查保持原优先级。

同一执行内的操作索引按操作区间顺序编号，而非操作名首次出现编号；重复滑动等同名操作分别保留身份，重复返回的同名同区间记录保持相同编号，目标与基线独立编号。

窗口化紧凑解析原先用函数目录起点作为 first_ns，遗漏更早调度事件；补充紧凑调度区间和首次线程元数据的源时间边界，不以分析窗口重新定零点。

这是明确的业务时间契约变更；分析指纹增加 clock_alignment 版本以避免旧的未归属结果被复用，事实快照升级为 trace-facts/16-source-clock-bounds，避免复用旧的窗口化起点；底层紧凑索引和官方 DB 格式不变。回归覆盖无同步点的真实引擎流程、相邻操作边界、两份不同内核起点的独立转换以及解析缓存复用；不重生成冻结输出基线。

# 动效区间匹配上下文（2026-10-12）

卓易通入口补充身份隔离：鸿蒙桌面点击不再以泛 launcher 线程名为证据；选择 guest 后不得保留 AOSP 桌面已匹配的起点／响应或桌面进程，保留应用侧生命周期和首帧事实并明确桌面未关联。复用 startup_identity 的桌面及 shell_assistant 判定，排除已知基础设施的启动目标、guest 丢帧指标、帧匹配候选和 Trace／provider 生命周期事件；无名称线程可由已知进程归属排除。鸿蒙桌面仍作为独立异步场景上下文保留，关联不到实际应用时不凭壳应用事件推断。未知壳包名不依据模糊 shell 子串擅自排除。

共用帧匹配入口增加 RS 场景异步区间事实，鸿蒙及卓易通／AOSP 均委托同一提取与评分实现；无场景证据的 AOSP 不改变既有行为。仅接受已解析、正时长 S/F 区间，保留 sceneId、bundle、page、animator 类型和本地次序，忽略捕获时间戳及 uid 的跨版本相等性。区间采用半开语义，同签名重叠实例不提供上下文；RS 非桌面场景必须与目标 app_name 一致，桌面保留独立归属而非目标帧归属。

当前场景上下文仅提供最多 5% 剩余评分的正向辅助，缺失／新增场景不惩罚，不改变硬分段、不单独放行候选、不证明同一目标应用启动。区间相位仅是辅助位置，不用动画持续时长相等作为匹配条件。后续只有具备相同操作、目标应用及事件身份的证据才能提升为强边界。源码未确认的桌面自定义动画名称不接入硬规则。该变更为匹配业务变化，不修改解析缓存契约或根因规则，不重生成冻结输出。

# 帧匹配点位学习（2026-10-11）

特殊点位不再使用业务名称白名单或 animator/translationX 排除表。按应用、主线程/渲染线程分别统计每帧是否出现；重复调用不增加出现率。当前样本至少 8 帧、出现率达到 80%，或历史至少 32 帧、出现率达到 80%，点位不贡献特殊锚点评分，其余按稀有度连续降权。主线程与渲染线程各自的局部真实点位必须双侧共有；仅一侧出现或远离帧的点位不计分。邻近范围最多前 3 帧及 200ms，重复调用只保留最近一次证据。

统计职责在 frame_marker_statistics 中，匹配入口冻结历史快照并输出快照摘要，完成后批量累计；紧凑事实摘要去重重试，持久化只保留计数及摘要，不保存原始 Trace。默认存储 runtime/frame-marker-statistics.sqlite，可通过 PERFSAGE_FRAME_MARKER_STATS 指定位置。历史按完整帧群体学习，不仅学习目标丢帧；渲染事实仍必须通过帧号关联。匹配算法版本为 /4，此次为明确的匹配业务变更，不改变根因规则、取证预算或第一根因顺序。历史学习不提供绝对匹配身份，近似候选仍保留不确定性。
# 帧相似度数学模型初版（2026-10-11）

目标是同一操作内的绘制工作对应，不是相同帧号、相近耗时或相同调度状态。frame_similarity 只计算帧级 IDF 加权余弦、最大权重公共子序列（等价插入/删除距离）、点位相对位置和操作相对时间高斯核；frame_similarity_matching 在目标丢帧与全部基线帧的候选矩阵上求有序部分匹配，允许跳过，最大化相似度超过拒绝阈值的总收益。正常目标帧仅用于上下文与统计。线程关联继续复用帧号身份。

历史快照不在评分中途改变。少于 8 帧的冷启动群体使用非零先验以避免所有 IDF 为零；至少 3 个双侧唯一局部点位时，用其操作相对时间偏差的 MAD 估计时间尺度，否则显式使用 100ms 默认值。主线程、渲染线程、局部上下文、序列和时间系数为初始建模假设，非训练得出的概率；缺失维度不伪造为零，按可用维度归一化。0.45 拒绝阈值和 0.03 近似候选带均待标注数据校准。输出保留各维度相似度、历史摘要、系数及尺度来源，算法版本 idf_sequence_monotone/1。此次为匹配业务变更，不重生成冻结基线，不改变根因规则。
# Codrax 前置分析传递（2026-10-12）

深度分析任务指令补齐 Running/Runnable/Sleep/D 调查、60% 单状态聚焦、依赖线程追踪、帧号/事务/RS/Fence 身份关联和影响归因要求。codrax_context 仅投影既有事实，不新增根因决策，不改变第一根因名称或顺序。候选根因、状态、函数及资源证据以有界 JSON 摘要进入默认 --request 参数；缺失不填零，省略数量及抽样上限明确说明，要求 Codrax 核实而非照抄。摘要限制为 14000 字符，避免大型 Trace 序列化和 Windows 命令行超限。集成版本升级为 /7，旧调用缓存不可当作新提示词结果。验证：前置摘要、鸿蒙帧号、零帧号、不可变性与既有 Codrax 调用/结果契约测试。

# 2026-10-12 帧级对比报告修正

## Codrax 结果命名

- 默认新报告输出为 codrax-report.html；共用出版函数覆盖帧、启动、时间窗、用例批次、实时汇总及普通渲染入口，明确指定的自定义文件名不被改写。
- 保留 report.html 完整内容的兼容入口，优先硬链接同一文件避免报告磁盘翻倍。不支持硬链接的存储退回完整副本；归档经过内容校验后同时删除同目录的等价兼容文件，保留不同内容的文件。
- 控制台列表与下载名统一为 codrax-report.html，内部 artifact 身份仍为 report.html，旧报告无需迁移，历史问答、复用和归档查询继续兼容。
- 页面标题、报告头部及生成器元信息带 Codrax，已有图片/SVG 水印保留。不改变证据、根因名称、结果统计或分析缓存。

## 调度平台与跨平台帧对比

- AOSP 与 Harmony 原始 sched_switch 优先级分为显式语义域；卓易通应用的 doFrame 是 AOSP 绘制身份，但调度证据属于 Harmony 主机。内核 prio 不等同于 QoS 或 next_info 的调度组，不反转原始数字，不以策略存在直接推断调度根因。
- Harmony 不继承 Android 的 low_priority_threshold；分别支持 aosp_low_priority_threshold / harmony_low_priority_threshold，依然要求实际 Runnable 影响证据。明确 AOSP 查询不应用 Harmony next_info 约束。
- 帧对比使用配置 frame_platform_by_side，例如 {"target":"guest","baseline":"aosp"}；CLI run --config 和工作台委托同一引擎。控制台增加两个方向的平台组合，当前限无 Excel 的帧级对比，不声称支持跨平台启动或 Fence 窗口。
- 平台选择按 source.side 装配，不改变 doFrame/DrawFrames 帧号身份和共有匹配算法；查询缓存身份增加平台，并升级查询版本，防止同一原始 Trace 的不同平台解释复用错误事实。
- 测试覆盖调度语义隔离、独立阈值、双侧过滤、自然语言草案方向，以及卓易通目标帧与安卓正常基线帧的完整引擎接线。原始首条结论不因增加额外优先级标签而重排。

- 帧补充分析复用帧匹配的按应用／主线程角色统计的点位出现频率，组合入口以只读方式取已有统计后注入共享分析规则，不由策略访问数据库。历史至少 32 帧、出现率不超过 50%、本帧独占 Running 达到原有机制影响阈值才进入低频工作候选；候选按影响与信息量优先调查，最终补充结论仍按影响时长排序。没有已学习统计时不猜测“少见”；不根据少见本身判定根因，也不把父节点包含的子调用耗时算作独占负载。单帧／对比入口共用实现，原始首根因及聚类统计不改。
- 锁竞争表按等待线程、锁类型／名称／位置、持锁线程身份合并展示次数与墙钟区间并集，按时长降序；原始片段保留在展开详情中。重叠片段不重复累计，缺失时间不当作零；不同持锁线程、等待位置或锁不合并。仅改变表格投影，不修改原始锁事件与根因影响。
- 补充结论按主根因的实际调用证据去重：同线程、同函数、同时间区间的粗粒度机制重述不再单独列出，包含耗时与独占 Running 的计量差异不是新根因。不按标题、父子包含关系或时间邻近误删；具有具体等待／状态等进一步解释的证据仍保留。帧投影、共用补充合并和启动已有流程根因共用证据身份判断，聚类主根因与原始统计不变。
- 缩略图关联投影按真实线程对与关系类型分组，不再全图只取两个主线程唤醒根。相邻且方向一致的事件合并为一条箭头并框出端点覆盖区域，悬停保留成员证据。每个已关联线程对优先展示至多两组主要区间；不同方向、不同关系类型不合并，同期上下文不生成虚构箭头。不改变后端证据或根因决策。
- 业务变更：共用结论合并入口保留固定主根因，其余已量化影响低于 1 ms 不晋升为结论，按影响时长稳定降序；未知影响排后且不当作零。纯补充列表不保护首项。拆分锁组仅用区间并集上限排除极小组，不冒充精确锁等待影响。相关合并、启动证据展示及缩略图标记共用规则。
- 匹配原因改为简洁业务依据（确认事件后的首帧、共同点位或前后行为对应），详细分数、权重和事件链诊断仍保留在匹配结果中。报告投影共用简述函数，不改匹配评分、候选与顺序；位置路径存在分歧时不声称首帧对应。
- 缩略图使用原始线程名与 `name(tid:1234)` 标签；已翻译成线程号的占位名称重新走原始名称恢复。确无名称保留 `<...>(tid:1234)`，不伪造线程名称；分析结论与统计不变。
- 2026-10-12 历史复查输入改为项目内已完成／部分完成任务的勾选列表，支持名称搜索、游标加载更多、清除与移除选择；不再要求手填 ID。候选元数据按项目授权查询，不读 Trace；已归档与缺失运行身份的任务禁选。前端保留跨页勾选并隔离请求竞态，提交仍委托原有 `history_ids`／共用历史复查路径，不改变根因与基线对比规则。
- 无法形成有证据支持的因果差异时，回退展示目标帧原有分析结论；两帧测量差异降为折叠参考数据，不再计为差异根因。
- 基线引用保留业务范围，但帧号、平台与帧根节点取自实际匹配的基线帧，避免复制目标帧身份。
- 报告将实际两帧的时长、调度状态和函数区间差异独立投影；保留目标原始根因的名称、顺序和统计口径。函数包含耗时不累加为因果影响，未观测不推断不存在。
- 两版本缩略图保持上下布局，均默认展开；保留基线证据窗口，在各自窗口的实际事件上框出配对帧与主要差异。没有明确根因也不丢弃已取得的配对图。
- 2026-10-12 对话阅读排版：正文 16px、移动端 15px，回答支持受限 Markdown 的重点、标题、列表、代码与表格；只创建安全 DOM 节点，不执行回答中的 HTML，链接仅接受 HTTP(S)。用户输入仍为纯文本；流式更新、复制与历史保存共用原始文本，不把渲染后的节点拼接作为消息内容。问答提示词要求克制强调重点，不自动改变性能事实或结论。
- 新增独立帧身份、证据窗口保留、标记版本隔离与默认展开回归测试。报告测试原有两项失败经 HEAD 适配器对照重现，未更新冻结基线。
- 2026-10-12 业务变更：任务创建增加低／中／高分析强度，默认中且推荐中；前端只提示更高强度可能更慢。共用任务策略映射内部 Codrax 参与额度（低 0、中 10%、高 30%，不足一帧向上取整），不修改确定性分析规则与首条根因。配置快照不原地修改，不同强度隔离结果复用身份；按用例处理时从派生检查点恢复整项任务的累计人数与额度，防止每个批次独立取整放大预算。仅调整既有 Codrax 委托路径，不因提高强度强制委托已有充分证据的帧。

## 四小时优化审计（2026-10-12）

起点北京时间 04:14:03，截止 08:14:03；沿用原开始时间，最后30分钟仅验证和交付。排除真实Trace和私人配置，仅使用合成事实、合成文件及既有非私密测试，冻结输出基线不重生成。

- 继续分析由更新后的事实重建跨帧模式，消除局部变量赋值前引用和旧模式沿用。保持继续分析的查询预算与恢复契约。
- 单侧启动任务不执行比较预处理；双侧标记查询复用窗口事实视图，并加入测试执行ID隔离。无明确身份的重复样本仍保守拒绝配对。
- 报告适配先隔离模型候选，再把原始分析范围提供给共用解释能力，应用名称恢复仅服务展示。大型事实对象不复制，原始结论和输入不修改。
- 启动导航在可选图示API缺失时保持交互；测试替身补齐真实DOM方法和函数依赖，不以替身缺口推断生产缺陷。
- 完成任务清理接受品牌报告文件，损坏回执作为非关键诊断处理，重新记录本轮实际删除量；仍只删除任务拥有的白名单工作数据，不清理外部文件或未完成任务的恢复数据。
- 页面统计展示接线：从权威丢帧指标投影明确的page_name，按指标身份去重，正常帧不计入；指标不存在时仅使用既有观测兼容路径。应用与页面联合分组，目标和基线独立计数。缺失页面不由函数名推断，显示已覆盖帧数与总量；没有页面信息时不新增输出字段，保留旧报告结构。只展示前20行，全部页面统计保留在报告数据中；不改变检测阈值、原首根因或统计分母。
- Catalog在实例创建时完成幂等schema初始化，以支持首个操作即为只读查询的调查入口。已有初始化标记仅做只读检查，不重复迁移；正常只读查询仍用SQLite mode=ro，不进入BEGIN IMMEDIATE，写锁竞争只在短写事务入口处理，不重放事务体。
- 负载基准改用包名形式的合成应用线程，避免新应用过滤规则使其只测到零帧任务。基准结果schema升级为workbench-load/2，重复运行仍校验全部帧和完整任务调度，但不再要求保留解析缓存以取得warm hit；改为校验每次成功发布后的results_only清理回执及无保留工作目录。这是用户要求完成后只保留结果所对应的验收口径调整，不改冻结分析输出基线。
- 稀疏事实兼容：主根因调用去重证据缺少窗口或调用边界时不构造时间标记，避免错误删除补充解释；体验事件首帧只使用有明确起点及线程身份的帧，不按空对象补全身份。修复历史报告／候选隔离路径的KeyError，不改变完整证据输入的分析口径。
- 启动对比失败隔离：缺少首帧和完成边界时保持无法配对；取证的IO、运行时或空查询错误不阻止目标侧分析，取消异常仍传播。Excel测试区分错误code与自然语言message，并使用实际job投影字段，不修改对外错误契约。
- 启动差异证据展示：帧和启动报告共用窄的marker_events投影函数，按线程、函数及半开区间绑定已有图事件；目标和基线分别使用原始时间轴。差异解释接入现有阶段/根因选择，基线没有证据不制造标记，也不拿目标时间代替基线时间。原首条根因及分析数据不变。
- 历史服务schema迁移兼容已有scheduled_at字段且旧版本标记的备份，避免duplicate column中断恢复。归档加载后仍不向用户暴露analysis.json；内部归档保留它供服务复用。归档和版本清理30项测试通过，另一个旧配额测试的口径差异仍待核对，未为通过测试恢复陈旧配额计费。
- 合成规模检查：4000文件通过后台接入，前台p95约46ms；16份Trace各10帧、100帧的实际分析分别约33.34秒、131.17秒，均完成并清理工作数据。重复提交返回同一个已完成任务，不能视为解析或分析吞吐；基准schema进一步升级为workbench-load/3，单独记录result_reuse，不计算其帧/字节吞吐或重复归属原任务资源。2000目标+2000基线纯分组契约保留200个执行ID，每组10目标+10基线，无辅助文件及目录桥接；这不是4000份完整分析的性能验收。
- 部署验收继续审计：旧verify使用100us虚拟帧与新的影响时长阈值不相符，还要求成功后已清理的Codrax/IO/缓存过程文件存在。当前verify不能作为整体部署通过的证据，正在区分陈旧验收条件与实际查询计划、继续分析协议缺口；未放宽根因规则或重写冻结输出基线来取得绿灯。
- 部署验收后续：verify用毫秒量级且与外部指标时间窗一致的合成工作，保留磁盘输出与冲突stdout的区分验证；IO样例补齐sched_blocked_reason及dev/inode文件身份。继续协议在真实预算前沿上验证，约束修订重算正确性不再以保留过程缓存为前提；报告可见内容检查排除脚本/样式内部文本。doctor用标准发行包metadata读取版本，仍实际import验证ABI就绪，避免废弃版本属性告警。部署、IO转换、清理及逐执行流水41 passed/1 skipped，配对与统计38 passed。
- 清理补齐IO转换工作目录、本地工具请求/结果及派生Codrax指标；新增IO缓存采用共用cache_home，新任务独占、旧清单的共享布局保持恢复兼容。清理SQLite及其同根sidecar，只在成功发布后执行，保护外部工具、原始文件、其他任务和未完成恢复数据。结果中已序列化的证据和统计不变，不删除报告资源。
- 启动双侧阶段联动：基线图的阶段选择按已配对根因身份筛选目标侧详情，不能把基线相对时间坐标用于目标区间筛选。没有对应证据时保持空选，不伪造关联；目标图仍使用原有区间筛选。图示及导航两套Node行为测试通过。
- 跨入口合成验收继续：非冻结的时钟及四目录版本模拟使用包名形式主线程，版本路径使用用例_执行ID/hitrace，并按33.3ms默认阈值验证；验收只检查外部下载原文件未变化，不要求完成后工作副本或local-tools过程数据仍保留。冻结基线及生产检测逻辑未改动，完整模拟运行中，结果待记录。
- 上述时钟及四目录验收结果49 passed，含100目标vs100基线完整引擎流程（300.87秒）；会话隔离、认证、流式、报告问答、统计、预约59 passed。旧样例更新仅限非冻结业务契约，未重新生成冻结输出。
- 使用computer-use技能及浏览器控制，在独立合成服务18765检查首页与创建分析弹窗（未打开报告或访问生产用户数据）。弹窗旧label/fieldset边距与grid gap叠加导致选项过度分散，统一由grid控制，保留现有选择和确认流程。实际1280x720页面复验无重叠；截图outputs/optimization-audit-20261012/analysis-dialog-visual.jpg。临时浏览器已关闭，服务会话已不存在且18765无监听。静态测试11 passed/1旧平台文字断言失败，断言已更新为安卓应用/鸿蒙应用/卓易通应用，但未在截止后补跑，不声称全部通过。
- 用户4小时截止00:14:03 UTC。当前续跑00:40:13 UTC首次检查已超过截止，不再新增分析或改造；仅保存交付和未完成边界。最新全量Python回归、窗口跨入口剩余项、4000份完整分析性能及全页面多尺寸视觉验收仍未完成，不宣称全面最优或整体回归清零。

### 2026-10-12 任务详情：创建时的用户选择

- 按用户新增请求实现详情卡片。显示投影独立于调度和分析配置，创建时保存中文选择快照；不改变请求摘要、分析缓存身份、预算或根因输出。
- 卡片展示数据用途、版本或共享目录选择、分析平台、识别方式、阈值、强度、时间窗、参考历史及预约安排，不返回工具参数或模型配置。历史任务仅依据已保存请求兼容投影，缺失配置名称标为未记录，不查询当前配置补填。
- 前端用文本节点展示选择，避免文件名或目录内容作为 HTML 执行；数据列表不增加详情快照载荷。
- 验证：任务详情及工作台 HTTP 回归 60 passed；新增快照测试单独复验 2 passed；浏览器 DOM 行为测试通过，git diff --check 通过。未重启现有服务。

### 2026-10-12 报告帧列表排序

- 按用户请求将原因未明确的帧排在已明确原因的帧之后，仅调整报告展示排序；两组内部保留帧耗时、匹配分数或耗时差的既有排序。不改变原始根因、统计、配对或取证。
- 使用当前展示的差异结论或目标帧结论判定，避免将已有具体补充解释的帧误归为未明确；双帧差异回退时仍依据目标帧结论。历史独立 HTML 需重新生成才包含新排序。
- 验证：新增 Node 排序行为测试和帧标识测试通过，git diff --check 通过。

### 2026-10-12 Trace Streamer 线程退出态

- 修复合法 X/x 被投影为 unknown 导致五状态时长算子失败：适配层新增退出态编码 6，原始事实保留 exited，不制造唤醒、运行或阻塞时间。
- 时长算子先校验所有区间的数值、正时长、顺序及不重叠，再排除未选入统计的 exited；保持五状态及末尾未归入统计时长的返回形状。其他未声明状态仍失败，不以静默过滤掩盖适配缺失。StateIndex 边界裁剪仅作用于被统计的状态，退出态仍可查询其原始区间。
- 这是明确的状态语义修复，事实/查询版本分别升级到 17/20，以避免复用旧 unknown 投影；官方 SQLite 导出本身不变，无需为状态映射重新执行工具。冻结基线未改。
- 验证：Trace Streamer、区间算子与状态前缀 47 passed，覆盖 X/x、半开裁剪、纯退出区间、空窗口、未知状态拒绝及退出区间重叠拒绝。

### 2026-10-12 雷达事件不依赖线程名形态

- 用户明确要求合法雷达事件不再按包名形态过滤。jank_event_sync 检测及引擎统计前过滤共同调整：已由 Trace 点位、严格阈值及有效 doFrame 关联确认的事件，不因微信小程序的包名:子进程名或其他线程名形态被丢弃。非雷达入口的包名候选规则不变。
- 继续排除 android.anim；卓易通平台仍排除已知安卓桌面与壳身份，错误字段、阈值不满足、非同步点位及无有效帧关联仍不计数。雷达父帧识别委托共用 AOSP 帧身份规则，不另写一份严格名称表达式。
- 检测版本升至 jank-detection/11-radar-event-authority 并参与事件定义身份，避免沿用旧规则结果。原第一条根因及帧号关联口径不变，未改冻结输出基线。
- 验证：60 passed（含安卓/卓易通小程序合成 Trace 从解析到报告的完整路径）；另外 6 项已有失败在修改前 HEAD 检测器及引擎下复验同样失败，未为此次变更调整这些旧断言。

### 2026-10-12 阻塞线程自身 Sleep 的上游调查

- 按用户请求修复两层断点：取证不再跳过纯 Sleep 阻塞线程，共享根因规则不再清零自身 Sleep。继续沿观测到的等待/唤醒来源查询上游，复用 Running、Runnable、D、IO 根因规则；不将唤醒事实升级为锁 owner 证明。
- 上游取证先聚合多个不相交贡献区间，再统一排名及调查，不采用各窗口第一个阻塞者的结果替代全区间结论。不取区间之间的空档；内部纳秒范围只允许缩小公开微秒查询边界，避免微秒取整混入相邻状态。保留现有独占贡献分配与叶子函数统计。
- 递归状态由单次调查持有，不使用全局可变对象，不复制完整 Trace。增加线程循环、深度及递归节点预算终止；过程控制字段不进入结果投影。证据不足时列明上游唤醒缺失或预算/循环原因，自身 Sleep 保留统计并标为已纳入调查。
- 这是用户指定的业务语义修复，纯 Sleep 阻塞者可由待确认变为有证据的上游根因，原有已确认非 Sleep 规则优先顺序不变。查询版本升至 21、调查版本升至 37，避免沿用旧清零 Sleep 的分析缓存；未重启服务或自动打开报告。
- 验证：相关回归 149 passed、1 skipped，新增链路测试覆盖上游执行负载、调度等待、D caller、IO 文件证据、原始/载荷循环、预算、多个分离区间及纳秒裁剪。另行运行的三个冻结摘要测试和一项普通帧旧主线程名样例共 4 项失败，在进程内载入修改前 HEAD 规则后仍同样失败；冻结基线未重生成，既有失败未掩盖。

### 2026-10-12 任务删除及独占数据清理

- 任务管理增加确认后的删除操作，后端 DELETE 接口沿用会话、权限和 CSRF 检查。清理职责独立于调度及分析，不改变分析预算、缓存身份、根因或报告统计。
- 仅删除已停止任务；运行中任务需先取消，归档传输及有效引擎写入租约仍阻止删除。删除报告、任务归档子目录、日志、运行目录、逐任务引擎记录，以及不再被其他分析任务引用的本地输入。共享目录原文件、复用输入及共享引擎缓存不删除；保留审计记录及删除互斥锁。
- 清理前验证受控根目录、路径穿越和链接/重解析点，避免恢复后的旧路径计划删除其他工作区。SQL 写事务仅冻结清理身份与可用性，文件遍历/删除和引擎清理在事务外执行；失败保留计划及任务供重试，不显示虚假成功。删除后关闭当前任务详情且保持所在页面。
- 验证：工作台、输入、调度、历史及归档回归初次 156 passed、1 skipped，仅一处允许操作列表旧断言因新增 delete 需要更新；更新后与新增安全用例合计 11 passed。DOM 行为测试、git diff --check 通过。仅清理合成测试数据，未删除真实任务，未重启服务。

### 2026-10-12 Fence 帧间调查及共享目录滚动工作集

- 按用户指定的语义扩展 Fence 时间窗：当前帧前的区间存在至少 1 ms 的执行/调度/不可中断等待，或明确阻塞函数证据时，将前帧结束至当前帧结束纳入共用长帧调查。纯 Sleep 空档不升级；窗口结束在空档时，只在有限后续范围关联同一主线程的当前帧，不增加固定 200 ms。帧号仍是当前 doFrame，RenderThread 按相同帧号关联，不能把扩展区间内其他 DrawFrame 当成当前帧。
- 范围选择仍为纯策略，事实读取和帧间边界细化独立在 window_gap_scope；复用已有取证及根因规则，不新增另一套 Sleep/Running 决策。报告区分分析区间与 doFrame 自身耗时，不将帧间耗时伪装成绘制函数耗时。原有非帧间输出字段不变，冻结基线未重新生成。
- 共享目录引用不计为已上传的本地字节，不受单文件上传配额限制；真实上传仍受原配额约束，文件数、格式验证及解析预算仍生效。共享原文件先按受控 worker 工作集复制到任务目录，使用原内容身份缓存，解析后在 finally 释放本地原始副本，失败及取消同样清理，不删除外部原文件。
- 普通入口和 run_trace_vnext 共用引擎按 worker 分批复制；时间窗帧分析及启动预解析也使用同一受控工作集。精确用例/执行 ID 分组保持目标和基线完整，一组完成取证及检查点后释放组内过程数据；无基线、无用例的独立 Trace 以 worker 数分批完成分析后再接入下一批。没有用例身份的对比任务不能随意切断基线匹配候选，因此仅限制原始副本数量，必要解析 DB 仍保留至匹配和取证完成，最终沿用结果保留清理。此边界不宣称所有 DB 峰值都已限制为 worker 数。
- 验证：九组定向回归 111 passed、1 skipped，覆盖忙碌空档、纯 Sleep、明确阻塞、窗口内外帧衔接、准确 DrawFrame ID、报告耗时口径、滚动拷贝、失败清理、用例阶段顺序、共享目录超上传配额及实际上传配额保留。部分旧窗口样例和冻结摘要存在既有失败，进程内载入修改前 HEAD 逻辑复验亦失败，未修改冻结摘要或放宽应用身份筛选来掩盖。未进行真实大规模性能基准，未重启服务，未清理真实数据。

### 2026-10-12 普通数据接入保存部署配额

- 根据用户定位修复普通共享目录注册入口：保存数据集请求时强制注入服务端 runtime_limits 后的 quota。后台 prepare_dataset 继续使用注册时保存的配额，与上传和版本数据接入一致，不新增调度器到 worker 的第二条配置传递链。客户端仍只允许 sources，不能自行提交 limits 绕过部署限制。
- 这是配额配置传递修复，不调整文件数或容量规则、不修改分析缓存、根因或预算；旧数据集请求不自动迁移，需要重新注册才能保存当前部署配置。没有清理真实文件或重启现有服务。
- 验证：工作台/输入/共享目录回归中其余 121 passed、1 skipped；新增两项首次因测试再次计算动态默认内存值出现断言失败，固定合成部署内存及 worker 值后复验通过，随后共享目录完整套件 16 passed。覆盖服务端 5 GiB 上传/1 TiB 项目配额保存、后台无额外参数读取配额、部署文件数限制及客户端覆盖拒绝。git diff --check 通过。

### 2026-10-12 Fence 短帧候选与兼容层进程身份

- 用户指定业务修复：short_frames 和 fence_frame 构造逐帧深度取证候选，优先使用 frame_decision.candidate_frames，再使用 ownership_frames/窗口帧，避免存在绘帧事实却候选及详情为零。帧号、范围及原共享根因规则继续由已有分析入口处理，不建立 Buffer 主导的另一套根因决策。
- 官方 callstack 按 itid/ipid 保留逐函数 process_id，发现和窗口事实投影不再以 TID 最后一条进程映射覆盖明确身份；保留同 TID 的记录进程集合，用准确 doFrame/DrawFrame 帧号和提交包含关系核对兼容层关联。多个兼容身份都出现同号渲染帧时仍为歧义，不使用时间接近或名称强行归属；无进程证据仍可保持 application_identity_unresolved。鸿蒙 OnVsyncEvent 与 AOSP DrawFrame 不混用数值 ID，鸿蒙统一渲染不要求应用自有 RenderThread。
- 已有 Buffer 提交而没有解释根因时，输出“应用已提交Buffer，送显状态待确认”，不以“原因未明确”占位，也不把提交当作硬件送显证明。已有明确逐帧根因优先保留；没有相应 AOSP 渲染帧时提供应用未送显及缺失证据说明。事实/查询版本分别升至 18/22，官方 SQLite 原始导出可以复用，不需因投影升级重新执行工具。
- 定向回归 58 passed，新增候选、进程身份、帧号歧义、鸿蒙协议隔离及 72 行合成窗口全路径复验 36 passed；紧凑索引相关回归 32 passed。较大窗口回归 45 failed/88 passed，失败项在加载修改前 HEAD 的窗口选择/投影后同样出现（额外一项 AST 源码位置断言是进程内替换源码造成）；未重新生成冻结摘要或放宽应用名过滤。真实 Fence 窗口验证另记下方，不将合成 72 行冒充用户实际第 72 行。
- 最终定向回归 59 passed。真实验证使用 trace 目录的两份 SYS 及 donghu/donghu_tieba_frame 文本 Trace，提取连续 PresentFence 返回间隔或 Fence 等待超过 33.333334 ms 的全部窗口，共 47 个（31/15/1/0）；通过真实解析和完整窗口取证完成。识别到应用帧的 31 个窗口全部有候选及详情，其中 22 个短帧/Fence 分支无空详情；其余 16 个无明确应用帧或目标身份，保持待确认。两份 SYS 的旧范围选择零候选 45 个，新版剩 15 个且均无明确应用帧；旧版仅对照范围/身份选择，未重复完整根因调查，不能把对照空 details 当旧取证结果。
- 真实 SYS 中的 31 个应用窗口均为鸿蒙回调，旧版误走应用 RenderThread 查找，新版正确隔离 RS 统一渲染协议；没有因此宣称送显链已确认。真实样本未复现生产第 72 行的同 TID 多 ipid AOSP 关联，该精确身份场景由行为测试覆盖，生产行仍须在实际任务复验。摘要位于 outputs/fence-candidate-review-20261012/real-fence-summary.json。两份 SYS 验证分别耗时约 1013/110 秒（含旧范围对照），不是性能加速基准，部分完整窗口调查仍慢。未重启服务或改动共享原文件。

### 2026-10-12 准备阶段输入过滤与辅助清单

- 共享目录准备阶段共用 input_inventory 判定 Trace、stepinfo 操作文件及 inode 映射文件；无关文件不入清单、不计算准备配额，无关目录不计文件数。容器/HTML 保持内容识别，明确提交的独立输入仍验证格式及错误，不用文件名过滤掩盖错误。目录安全、取消、指纹及重试后的内容验证继续保留。
- 已选目录的辅助路径按侧别及 hitrace 上级执行目录冻结到 prepared_context，后续使用明确 Trace 路径和操作/IO 文件清单；空操作清单跳过 scope_catalog，空 IO 清单跳过目录映射工具。未知旧输入仍沿原目录工具契约，不把未检查等同于无辅助文件。多个 IO 文件传入 io_map_files，单文件兼容 io_map_file；外部适配工具需要遵循传入清单，平台不宣称能控制旧工具内部的递归扫描。
- 版本准备在实际下载前过滤明显无关的 Trace 条目，保留既有配置的辅助包下载；下载协议仍使用供应方原始候选身份，不以内部角色重分类篡改协议消息。后续分析沿用冻结清单，不删除共享原文件、不改变解析和根因预算、未重启服务。
- 新增准备清单隔离、无关目录不计配额、重试不重扫、版本无关路径不下载、空操作及 IO 清单不调用目录工具的行为测试。最终定向回归 78 passed、1 skipped，补充根目录 stepinfo 清单回退且保留精确执行范围后，五项新增验证 5 passed。广泛回归中出现版本容量占用和 external_jank 旧样例两项既有失败，分别进程内恢复 HEAD 版本下载/工具模块后仍复现；未修改冻结基线或放宽分析规则。已完成的旧清单不主动重扫，重新接入的数据使用新清单。

### 2026-10-12 空解析输入跳过与成功提示

- 官方工具退出成功、数据库结构及时序范围有效但没有实际事件时，不再接受为空事实缓存：检查事件表是否有记录，触发原生解析兜底。只有原生全输入也没有可用事件才判定为无效 Trace；没有丢帧、没有应用帧或选定窗口没有事件不等于输入无效。真实工具错误、预算、取消及其他分析错误仍遵循原状态规则。
- 普通帧、Fence 时间窗及启动分析按 Trace 跳过无效输入，不将其计入性能统计或失败数量；同一 Trace 的多个窗口只计一份。没有其他失败时任务成功，报告和任务详情提示“存在 x 份无效 Trace，已跳过；这些数据未参与性能统计”。全部无效也发布提示，不将无效数据伪装为已分析的正常帧。事实有效性与展示提示集中在 trace_validity，既有解析和根因规则继续共用。
- 原生兜底解析缓存身份升至 native-fallback/2-empty-export，使旧空快照不能继续命中；非空官方导出仍可复用。通知只保留小型内部 input-notice.json，不增加用户下载的分析 JSON。启动分支保持目标缺失、错误和取消语义，不以无效基线掩盖缺少目标输入。
- 最终定向验证 59 passed，覆盖空导出兜底、空导出缓存失效、全无效普通任务完整发布、混合输入状态、同 Trace 多窗口去重、串并行启动跳过、Excel 启动跳过及工作台成功状态和通知投影。JavaScript 语法和 git diff --check 通过。扩大的工作台执行套件有 5 项既有失败，进程内恢复修改前 HEAD 模块后相同 5 项仍失败；未重新生成冻结输出或改动其断言。未重启服务、未删除真实输入，生产失败文件仍需实际任务复验。

### 2026-10-12 Excel 无样式模板与查看链接传递

- 根据用户要求移除分发模板的单元格样式，保留两张工作表的值、列顺序及填写说明，url 与其他列使用一致的默认样式。使用电子表格技能和 Artifact Tool 编辑并渲染检查，导出的单元格无自定义样式；不新增另一套模板生成框架。
- 修复 Excel 接入和已上传 Trace 匹配时清空 trace_url 的两处问题，Excel 解码复用既有窗口输入验证。在线报告投影保留 HTTP/HTTPS 查看 URL 和相应引用，继续移除本地文件路径及非 HTTP 查看链接；共用报告渲染，不更改事实、根因、统计或半开窗口语义。
- 相关回归 32 passed，覆盖模板样式/表头、URL 解码、已注册 Trace 的 Fence/启动提交、恶意链接拒绝及最终在线报告帧链接数据；git diff --check 通过。旧任务中已经丢失的 URL 不从文件名猜测或追写，需要新任务重新生成。未重启服务。

### 2026-10-12 对话共享路径与版本任务入口

- 对话识别已登记来源的 IP\\路径、UNC 和斜杠路径，委托既有共享目录接入及分析配置弹窗；不创建任意网络挂载、不放宽相对路径安全验证。未登记来源明确提示选择或登记，多个来源不猜测。保留取消及机制询问的非提交语义。
- 显式版本分析请求精确查询供应方产品、版本及统计，唯一匹配后复用版本接入和分析配置弹窗。跨产品同名版本要求补充产品，缺失版本明确提示；不将版本数据提前下载或增加对话内确认步骤。准备时显示加载状态，平台、雷达和时间窗默认值沿用共用参数验证。
- Python 相关回归 130 passed，前端行为套件通过，覆盖路径写法、越界拒绝、版本唯一/缺失/歧义及产品限定、供应方接入和最终配置弹窗。未重启服务、不自动打开报告、不清理真实数据。

### 2026-10-12 总览根因数字实例聚类

- 用户指定统计展示变化：共用 report_cause_identity 聚类键忽略独立数字和 0x 数值实例（如 id[123]、DrawFrames 123），保留函数名中的 GLES2/GLES3 等语义数字。原生报告投影及兼容报告总览合并数字变体，按实际帧去重；保留首个原始结论作为展示名称，各帧结论、原始 ID、第一根因顺序和证据不变。不修改分析策略、事实缓存身份或冻结输出基线。
- 总览进入帧分析后的根因筛选同步按数字无关身份匹配，避免汇总多帧后只显示代表 ID 的一帧；补充结论按任一根因匹配，不以多根因拼接文本阻断筛选。
- 定向新增及报告服务验证 10 passed；扩大报告回归 28 passed、3 failed，三项在进程内恢复 HEAD 的总览聚合函数后同样失败（时序标记两项、冻结摘要一项），未更新冻结基线。JavaScript 聚类/下钻验证及语法检查通过。未重启服务或追写旧报告。

### 2026-10-12 控制台在线用户手册

- 左侧导航增加使用手册链接，在独立页签打开登录后可读的 /help/user-guide，不切换当前对话或创建任务。将 Markdown 手册转换为随包发布的静态 HTML，标题、表格、移动端布局及打印样式保留；不引入运行期 Markdown 依赖，不开放任意文件读取。
- 页面及源码摘要进入原 UI release；参考文档仅四项固定允许列表，源码和安装包位置均可定位。安装包包含参考文档，私有配置、任务文件和其他 docs 不能通过此入口访问。修改手册后使用 PowerShell 7 的 scripts/update-console-user-guide.ps1 更新 HTML；测试核对源码 SHA-256，防止网页手册未同步。
- 定向 HTTP、安装路径、安全允许列表及前端静态验证 15 passed。未重启正在运行的服务或自动打开报告。

### 2026-10-12 执行 ID 有界并行接纳

- 将明确的用例名 + 执行 ID 批次从固定串行接纳改为 Trace worker 配额内的有界预取。目标与基线仍在同一执行范围内准备；当前批次未占满配额时，下一批可使用剩余 workers 解析和取证。已准备好的事实仍占用配额，避免无界预取或提前解析整个版本。未明确身份的共享批次作为屏障，旧 shared-cache 任务保持串行及原物理布局。
- 编排依赖窄 prepare/release/check 回调，调度器不包含事实查询或根因规则。每个新任务批次的过程缓存隔离到任务内 case-caches，查询借用结束、独立检查点落盘后仅清理该批缓存；错误或取消时先等待已运行的准备任务退出，再释放查询资源，不删除外部原始输入。
- 根因决策、Codrax 总预算、检查点发布及最终汇总仍按原批次顺序消费，保持首条根因、证据范围、恢复身份和分析输出，不新增采样或裁剪规则。该改造并非将所有根因计算改为多进程；吞吐收益来自跨执行 ID 的解析/取证重叠，真实大任务耗时仍需现场验证。日志及事件增加本批分配的 workers。
- 并行重叠、剩余槽分配、缓存隔离、取消、失败恢复、跨批委托预算及串并行 metrics/findings/对比契约一致性通过。扩大回归 58 passed、1 skipped；另有一项旧的 BrokenProcessPool 测试因无路径源未被接纳而失败，在进程内恢复 HEAD 引擎后相同失败；未修改冻结基线。未重启服务、未自动打开报告、未运行私人数据。

### 2026-10-12 控制台并发配置统一

- 控制台新建分析任务统一冻结部署 limits.workers，默认与自定义分析配置中的旧 workers 值不再单独限制并发；不增加前端配置项，不改写已保存配置或旧任务。多个任务仍共享服务额度，按输入数量和当前剩余额度调度，恢复保留原分配约定。
- 结果复用身份同步使用实际冻结的 worker 配置，避免提交与复用身份不一致；执行日志仅显示当前分配，不再展示任务请求上限。根因规则、输出基线、输入范围及缓存版本不变。
- 最终定向检查 45 passed，覆盖默认/自定义配置、真实 HTTP 提交、重复提交复用、32 workers 调度、旧任务冻结、调度及 CLI 回归。调度测试替换进程启动，不代表真实 32 进程吞吐。早期扩大检查 96 passed、1 failed：在线手册引入后 UI 冻结测试夹具缺 user-guide.html，补齐夹具后原断言通过，未更新冻结基线。
- 未重启或部署服务，未运行真实 Trace；更新安装并重启后新任务生效，Linux 实际吞吐待现场验证。

### 2026-10-12 大批量目标问题驱动剪枝（第一版）

- 按用户指定的业务选择变化，雷达及帧长丢帧任务先解析目标、复用现有检测器确认问题范围，再接入必要基线。证据完整且零丢帧的目标仅保留检测摘要，不进入事实查询和根因调查；对应基线不复制、不解析。操作身份、检测完整性或文件覆盖不明确时保守接纳，不将未知当作无丢帧。Excel 指定窗口及启动任务不套用该退出规则。
- 纯范围规划提取至 target_admission，编排调用共用解析、范围归属和根因规则。基线只作为匹配和差异调查的支撑，不进行独立的全量根因调查；明确操作内仍保留正常基线帧，以供目标丢帧匹配。操作统计只对目标问题操作进行行为丰富查询，避免对正常操作执行无用处理。
- 分析身份增加 target-demand/1，旧分析检查点不混用；事实解析缓存版本不变。保留目标首条根因、原始输入身份、半开区间、取消和恢复约定。外部原始 Trace 不删除，任务本地副本和批次缓存仍由既有所有权清理流程释放。
- 跳过基线明确标记为未分析而非零丢帧；不完整基线统计不计算整版本数量增减。日志增加目标检测、筛选问题操作及基线接纳统计，前端阶段显示中文。该版本仍需解析必要的整份基线 Trace，并非范围级二进制解析，也未将全部根因调查改为多进程。
- 扩大回归 76 passed、1 skipped、1 failed：失败为已有 test_broken_parse_pool_retries_only_unfinished_content_and_keeps_alias_order，无路径夹具在接纳阶段被剔除，此前恢复 HEAD 引擎也同样失败；未改写冻结输出。正常基线帧匹配、零问题跳过查询/基线解析、外部原文件保留、操作剪枝、首条根因一致及恢复并行已验证。另增加精确时钟/不确定时钟操作配对检查。JavaScript 语法和 git diff --check 通过。
- 未重启服务、未自动打开报告、未运行私人数据。真实 2000 vs 2000 的提速和磁盘峰值需部署后现场验证，不能从合成回归推算。

### 2026-10-12 部署 worker 额度统一调度

- worker_demand 接收调度器的 limits.workers，取消尚未启动任务的 configuration.workers 需求上限；按输入 Trace 或时间窗数量缩小实际需求，未知输入需求按部署额度处理。任务请求原文仍保留作审计，不追写历史配置。
- 工作台全部分析任务共享部署 worker 额度，运行及仍存活的恢复进程树占用同一额度，分配值仍通过 projection.allocated_workers 传入共用分析引擎。额度用尽不启动新任务，公平首轮分配保持不变，不变更根因规则、证据范围或结果缓存身份。
- 恢复保留已冻结的实际分配；旧引擎缺少分配投影时仅为准确预留读取历史配置，不用该值约束新任务。部署额度下调到低于旧引擎冻结需求时等待，不少计其进程或强制改变恢复配置。
- 调度及 worker 配置定向回归 38 passed，覆盖低/高/缺省历史配置、部署额度、时间窗需求、16 槽共享与占满等待、分配到引擎、恢复及额度下调；git diff --check 通过。未重启服务、未运行真实数据。

### 2026-10-12 帧准备与重复窗口热路径复用

- 保留已有基线匹配后深取证、Compact 精确窗口并集及覆盖复用，不复制另一套规则。新增匹配批次拥有的 FrameFunctionIndex：只索引引用，按需准备线程函数排序、点位模板、根事件计数和子节点；主线程及按帧号关联的渲染线程共用绘制索引，不为未选线程建立完整行为索引。既有匹配分数、生命周期、动效区间、帧号归属和时间范围不变。
- 重复函数查询窗口仅计算一次区间交集，再恢复各窗口的独立拥有者及原顺序；状态计算仍委托原有批量去重路径。不同窗口的函数时长仍分别裁剪，不将合并读取范围当作帧分析范围。操作报告一次获取当前源的帧列表，复用两次投影遍历；应用主线程资格检查移出逐函数循环。
- 索引通过窄参数传递，仅存活于当前匹配批次，不进入原始事实、序列化缓存、检查点或结果。不改变事实/分析缓存版本、首条根因、预算、取消和恢复约定，也不复制或序列化大型 Trace。
- 定向组合回归 84 passed、2 deselected：两项分别为已存在的完整查询冻结摘要失败和操作报告无有效应用夹具失败。完整查询摘要在单进程恢复 HEAD 的函数窗口规划后仍相同失败，未更新冻结基线。新增 Python/NumPy 重复窗口独立性、共享索引模板只准备一次、输入无修改及新批次不复用已修改事实验证；git diff --check 通过。
- 使用现有 QQ 音乐 Compact 数据，只读比较 HEAD 与当前帧准备输出：目标 1082 帧 / 73752 函数行，三次重复准备 7.9767s → 5.8128s（1.372 倍）；基线 439 帧 / 11670 函数行，1.1328s → 0.8502s（1.332 倍），全部输出严格一致。可复跑 scripts/benchmark_frame_preparation.py；该指标只衡量重复准备、包含首次索引建立，不代表整任务提速或所有调用都发生重复准备。
- 未重启服务、未自动打开报告、未重新解析私人 Trace、未删除已有数据。深度根因调查并行、验证缺口剪枝和大报告分片不在本轮实现范围。

### 2026-10-12 根因计算并行与按需取证（第二版）

- 独立 Trace 的双帧原始差异调查和共享规则根因计算接入有界 spawn 进程池，按源分组；已完成源立即补位，结果仍恢复输入顺序。实际额度来自 AnalysisContext 的既有部署分配，不增加任务配置项。子进程只接收窗口分析事实，排除缩略图和恢复载荷，不读取整份原始 Trace，不发布缓存、报告或委托 Codrax。父进程统一发布、统计和控制预算；缓存命中不启动计算进程，单源保持原地执行。
- 将相对/绝对根因计算提取到公共分析入口。没有 comparison 时不再重复遍历同一份事实，复用计算结果但深复制小结论，避免验证结论和主结论互相污染；存在对比时仍分别调查，不用目标结论代替两帧原始差异调查。
- 多状态深取证按所选状态并集查询，不因多个状态自动扩大为 all。此为有意的取证剪枝：未选分支不再返回无关证据，原始函数、调度时长及首条规则不变。双帧正向状态增量仍全部纳入；Sleep 阻塞者按自身状态重新规划，不继承等待者的剪枝范围。恢复协议保存所选状态集合及查询身份，旧单 profile 语义不变，事实缓存键自动区分新查询；没有修改冻结基线。
- 保留既有 NumPy 前缀和、二分区间查询及可选 C++ ABI，不重新实现解析器。合成热点测量：20000 状态区间、2000 查询窗口，Python 独立参考循环 39.2704s、NumPy 0.0197s（包含首次前缀数组构建），输出一致。该数据不是新增实现带来的提速，也不代表整任务加速；并发进程启动与窗口传输成本仍需真实批次验证。
- 根因计算新增心跳日志，含当前分配 workers、源数及观察数。验证覆盖真实 spawn 串并行结果一致、父进程缓存发布及命中不启动子进程、取消检查、返回数量校验、Python/NumPy 事实一致、对比增量分支保留及无基线重复计算消除。
- 最终组合回归 127 passed、4 deselected，覆盖进程计算、调度、缓存、配对、函数索引、区间与恢复。剔除既有完整查询冻结摘要、无路径解析池夹具、续查取消两种参数；续查取消非 target_only 参数此前单独通过，但组合排除保持测试选择明确。git diff --check 和改动模块编译检查通过；未修改冻结基线。
- 未重启服务、未自动打开报告、未删除原始数据。完整大报告分片及验证缺口进一步剪枝尚未实施。续查取消测试存在既有异常阶段文本不一致（预期 continue_investigation_recompute，实际 paired_investigation）；恢复 HEAD 的配对入口后仍同样失败，未改写测试或输出基线。

### 2026-10-12 验证索引、线程名恢复与报告发布热点

- 根因验证在单次调用内建立正向证据、完整性及精确 signature 检查索引，跨验证轮次复用已计算的评估；保留全部验证矩阵、原始顺序及未知/否定判定，不以缺证据代替排除。影响归因只建立一次基线到目标的反向索引，不改变归因口径。
- 实测文本 Trace 的线程名恢复成为热点，改为逆向、整行分块扫描所需 TID，一次寻找各线程最后有效 prev/next comm；保留同侧名称、数字边界、UTF-8、占位名回退及返回键契约。每次调用拥有自己的索引，不缓存大型原始 Trace，不改变二进制解析器。
- JSON 发布使用分批 iterencode 和原子替换，避免构建完整 JSON 字符串副本；报告生成直接借用当前结果，仅复制会修改的小任务图，避免刚写完又读取完整 analysis.json。持久化顺序及独立重渲染入口保留，编码失败不覆盖原文件，临时文件清理。尚未实现离线报告分片，不能宣称大结果内存问题全部解决。
- 新增 scripts/benchmark_analysis_regression.py，可在独立任务中运行真实输入，保存耗时、热点及完整结论/报告页面数据比较；reference-hotpaths 仅在基准进程内恢复 HEAD 热点，不改写工作区。比较按 JSON 持久化类型统一 tuple/list，仅排除新目录重新分配的 problem_id/problem_revision_id；分析组身份、首条根因、顺序、配对及统计均仍严格比较。不更新冻结测试基线，不删除外部输入。
- QQ 音乐目标 447 MB + 基线 220 MB，33.3 ms 阈值、2 workers、关闭外部委托：解析至报告发布 153.3436s → 115.3584s，缩短约 24.8%；12 个目标丢帧、5 个配对、24 条 findings，全部结论投影及 7 个报告顶层页面数据一致。线程名恢复累计 38.2634s → 11.6348s，报告发布累计 49.1266s → 25.0465s；这些累计热点有嵌套，不能相加作为总耗时。初版 JSON 写入较慢，改为 C islice 分批后最终写入 15.9418s，对照 17.8906s。
- 卓易通 donghu.ftrace + donghu_tieba_frame.ftrace：5.3660s → 5.3610s，当前帧长阈值下零丢帧，全部投影与报告一致；只验证无问题退出路径，不能用于证明深度根因提速。新任务缓存未命中，但未清空操作系统文件缓存；启用相同父进程 profiling，未包含子进程 CPU 热点；不能推算真实 2000 vs 2000 吞吐。
- 定向回归 42 passed；此前扩大组合 56 passed、1 deselected、1 failed，失败为已有报告适配冻结摘要 provisional 差异，在进程内恢复 HEAD 线程名函数及别名后仍同样失败，未更新冻结基线。未重启服务、未自动打开报告。
- 鸿蒙两份真实 .sys 雷达任务：93.4675s → 82.1427s，全部结论投影及报告页面一致。每份 5 个 JANK_FRAME_UNFILTERED 点位均未达到既定条件，零丢帧；执行过程中核对官方工具输出 ParserSpeed/ExportDuration 及 official-traces 数据库。该样本主要耗时在官方解析/导出，系统缓存与运行波动存在，不能把约 11 秒差值归因于本轮优化，更不能作为鸿蒙正向根因调查性能证明。
- 最终另跑并行根因、选择取证、共享索引、匹配与整任务回归 38 passed、1 deselected（既有无路径解析池夹具）；与上述定向回归合计 80 passed、1 deselected。改动模块 compileall 及 git diff --check 通过；原始 Trace 均保留，任务本地副本及解析数据库由既有结果保留策略清理。

### 2026-10-12 后处理完成驱动调度与规范缓存编码

- 不修改官方 .sys 解析。深取证的独立源完成项只有进度计数，没有位置语义，改为完成驱动补位，避免最慢的首项让空闲 worker 停止接纳后续源。维持部署额度、同源查询互斥、有限在途任务及取消检查；依赖位置的缓存 compute_many 仍按原顺序返回，最终 findings 和根因顺序不变。不引入无限异步队列。
- 规范缓存编码将 128 个 JSON token 在 C islice/join 中批量组合，再进行 UTF-8 编码、校验及 gzip 写出，减少 Python 逐 token 调用；缓存版本、规范字节、校验和、元数据及 gzip-json/1 读取协议不变。初版 1024-token 批次超过原 8 MiB 临时内存回归约束，缩至 128 后原测试通过，没有修改断言。
- 增加独立 query_elapsed_ms 和 cache_publish_elapsed_ms 日志，避免把进入 cache_publish 阶段时报告的上一段查询耗时误读为缓存写入耗时。仅改诊断日志，不更改分析结果。
- 用真实 QQ 音乐 findings（规范编码 9931139 bytes）做三轮同进程交替测量：缓存发布中位数 3.1338s → 1.6933s，校验 2.3175s → 1.5649s；规范内容及 SHA-256 完全相同。可复跑 scripts/benchmark_cache_publication.py，使用新目录，不覆盖参考结果。线程名通用 PID 正则候选在 55 个真实 TID 两轮交替测量中未提速（候选约 5.42s），因此没有修改生产算法；实验脚本为 scripts/benchmark_thread_label_scan.py。
- 再跑 QQ 音乐目标+基线整任务 152.1015s，12 个目标丢帧、5 个配对、24 条 findings、全部结论投影和报告页面均与上一轮一致，但总时间比上一轮 115.3584s 长。解析、未改的报告编码与线程名扫描也同时变慢；不能仅凭这一次差值判定原因，更不能宣称本轮端到端提速。实际 16/24 workers 的长尾补位收益及 2000 vs 2000 上线吞吐仍须受控批量验证。
- 定向缓存内存/字节/失败保护、源调度补位、根因并行、整任务、取证、匹配回归合计 82 passed、1 deselected（已有无路径解析池夹具）；未更新冻结基线，未重启服务，未删除外部输入。仍需重点推进取证 CPU 热点、跨阶段背压流水线及大报告分片；没有通过减少必要调查换取速度。

### 2026-10-12 重载解析驻留与服务内存水位接纳

- 按用户授权将默认服务内存预算从启动可用内存/父 cgroup 剩余额度的 70% 调整到 80%，保留系统余量及显式 max_tree_rss_bytes，不改写已有私人部署配置。显式 58 GiB 不会因代码更新自动增加；128 GiB 服务器可先将部署配置提高到 64 GiB（68719476736 bytes），再实测峰值后决定是否继续增加，不能用提高限额替代接纳控制。
- 增加独立部署 max_parse_workers，默认 min(8, workers)。32 个分析 workers 不再意味着 32 个官方工具同时执行；工作台全部任务、执行 ID 和其解析子进程共用项目工作区的 OS 文件锁槽位。部署参数通过任务启动投影传入 worker，再继承给引擎，不依赖用户分析配置；复用旧解析缓存不占槽，不改变工具/事实缓存身份。CLI 的批次也共用所属工作区目录槽位。
- 接纳同时检查服务进程树 RSS、主机可用内存及在途解析保守预留（max(1 GiB, 输入大小×16)）；有解析在途时保留预算的 10% 水位，至少一个解析器也必须满足预算。达到水位先等待新解析，让已有取证、根因及报告阶段继续结束，不因等待本身取消任务。预留是保守估计，不是对单工具峰值的数学保证；原服务硬限制仍保留。
- 槽位覆盖引擎 .sys 官方解析、发现及原生兜底；直接官方工具入口也经相同闸门，已持槽的引擎调用避免嵌套死锁。等待检查取消，错误释放锁；锁文件不删除，进程退出由 OS 释放锁，避免 stale lease 与 PID 重用。独立等待日志包含槽数、在途数、RSS、预留及等待原因。Windows 进程树默认进程上限计入额外官方工具子进程，不增加分析 worker 额度。
- 内存预算/官方适配/工作台调度 70 passed；解析闸门/整任务随后 15 passed、1 deselected（已有无路径解析池夹具）。含 4 个真实 spawn 子进程共用 2 槽峰值恰为 2、线程跨调用共享、内存压力等待、取消、异常释放及运行期闸门不改变暖缓存身份。compileall 与 git diff --check 通过；未修改冻结分析基线。
- 本地不能复现内网 32 并发的 76 GiB 峰值。真实两份 .sys 另以 2 workers、1 个解析槽、8 GiB 接纳预算验证顺序执行与报告一致性，并采样整个基准进程树 RSS；此样本是接纳行为验证，不代表 32 workers 容量证明。未重启服务或改写真实部署限额，未删除原始 Trace。
- 初轮两份 .sys 全任务 130.5432s，整个基准进程树采样峰值 1277104128 bytes（约 1.19 GiB）；所有结论投影及报告页面与原两槽任务一致。限制为一槽会增加等待，不能称为提速；它验证的是不同时驻留两个重载解析器。
- 引擎 .sys 拷贝批次和解析进程池进一步按解析槽额度限流，不先开启全部 analysis workers 再让多数进程空等。全部解析结果仍在相同用例/操作范围内汇合后匹配和分析；必要时使用原有派生记录表示，避免跨批次保留原生完整事实。后续取证/根因 worker 额度保持不变，原跨执行 ID 预取继续使用剩余 workers，并由全局解析闸门错峰。
- 分批最终版两份 .sys：146.4034s，采样进程树峰值 1064271872 bytes（约 0.99 GiB），结论、统计和全部报告页面仍一致。初轮与最终轮都是一槽，未受控清空 OS 缓存且运行期间做了小型测试，不能把差值当作严格性能提升或外推到 76 GiB 场景。
- 扩大回归 81 passed、1 deselected；另增加 32 workers 仅创建 8 个解析 worker、32 份输入按 8/8/8/8 准备并恢复原顺序两项测试通过，合计 83 passed、1 deselected。组合回归曾暴露 psutil 在平台模拟测试中迟导入错误，已将实际平台依赖在官方适配模块初始化时装配，独立及组合检查均通过，没有修改冻结输出夹具。

### 2026-10-12 后解析优化清单落地与收益估计

- 用户明确本地只估计收益，真实效率由内网数据验证。本轮未运行真实 Trace 性能基准，未重启服务、未改私人部署配置、未删除外部输入或重新生成冻结基线。官方 .sys 解析器不变，分析缓存版本不变。
- 事实范围索引使用紧凑的 32 行块最大结束时间树，修复长父节点使 prefix maximum 扫描几乎全部历史子节点的退化；保留原始行顺序、重复记录、半开边界和 include_end 语义。大规模 NumPy 区间交集的退化路径改为输出敏感扫描线，先移除结束区间再处理起点，保留时间相同及嵌套区间。小批保持向量路径，C++ ABI 和 Python 独立 oracle 不变。
- Runnable 责任窗口通过同一事实范围索引定位，不再逐窗口扫描整条状态时间序列；优先级快照建立时间索引及原位置前缀赢家，保留 reversed(points) 对乱序/同时间输入的原有含义，不改变平台优先级判定。Compact mmap 查询第一次建立块范围摘要，后续窗口先排除可证明不相交的块；唤醒的 wait 起点必须参与块边界，时钟倒退及无序行仍交给原精确谓词，不将粗范围作为分析窗口。
- 同源别名等待移至协调层，保持有界接纳、同源顺序及位置输出，等待上一别名的任务不占用计算线程。相同深取证请求在图/收集器执行前合并，观察结果和 continuation 独立拥有；修复相同缓存结果被多个观察复用时 continuation 覆盖的身份问题，不改变事实查询的范围、预算或 profiles。阶段结束释放空闲 hydration/索引，必要时可以重新查询，不清空已取得的证据。
- 纯根因计算按最多 8 个窗口组成工作项，大源不再作为一个巨大串行 payload；不把整份 Trace 或报告图序列化给子进程。跨执行 ID 复用任务拥有的进程池，当前执行通过窄 capacity 接口限制在自身分配槽位内，决策/预算/检查点仍由父进程按原顺序发布。小批串行路径、暖缓存不启动进程及取消/异常收尾保留。
- 缓存 artifact 编码/压缩使用单个后台发布线程，最多 2 个待发布项，与下一项计算重叠。发布线程不持有 SQLite 写事务，所有计算及编码成功后才 put_many；失败不发布部分缓存元数据，收尾等待后台线程退出后才释放 lease。规范字节、校验和与 gzip-json/1 格式不变。
- 完成用例的 receipt 留在原有 case-checkpoint/1 分片中，处理中只保留路径、身份和四项委托预算计数；恢复规划也不常驻所有旧用例的明细。全任务完成后才加载分片归并，验证 fingerprint/batch_id 未变，不重新打开或解析 Trace，不重复调查基线，不改变全量统计。最终全局汇总仍需要完整派生结果，并非最终结果恒定内存。
- 自包含 HTML 采用原子流式写出，不构建整份 JSON 字符串和整份 HTML 字符串副本；编码失败保留旧报告，非 hardlink 存储可重放完整内容。小报告与原 Jinja 渲染逐字节一致。大报告（至少 256 帧）将 Trace 图证据存为文件内 inert JSON 分片，浏览器按需解码，最多缓存 8 份已解码证据；不依赖网络获取。完整还原后与原报告数据相同，analysis.json 分析结构不变。
- 帧页面不在初次打开概览时渲染所有 SVG，打开帧页面后每页最多 20 帧；数量、搜索、排序、根因及基线筛选仍针对完整帧集合。切换页面释放旧启动图交互引用，不删证据。分页与 inert JSON 属于有意的展示/离线包装变化，不修改首条根因、配对结果或统计。模板旧测试的三项标题/旧控件断言在进程内恢复 HEAD 渲染器后相同失败，未修改冻结夹具。

#### 非实测收益估计

| 热点 | 原成本 | 本轮成本/预计收益边界 |
| --- | --- | --- |
| 长父节点下的范围查询 | 每个窗口可能扫描 N 行 | 块树剪枝，主要随命中块及命中行增长；32768 行的合成长父节点检查少于 100 次树比较，不能外推全任务倍数 |
| 大规模区间交集 | 退化时 N×W 个布尔检查 | 扫描线约 O((N+W)log(N+W)+KlogK)，K 为真实交集数；输出本身稠密时没有同等收益保证 |
| Runnable 责任窗口/优先级 | W×S 状态扫描及 W×P 反向点扫描 | 索引构建一次，查询约 logS/logP 加实际命中；仅索引拥有的不可变事实代际复用 |
| Compact 多轮窗口 | 每轮对所有记录执行向量谓词 | 首轮仍读摘要；后续仅对相交块执行谓词，收益取决于窗口占比与记录排列 |
| 同窗口重复取证 | d 次相同图/收集器调查 | 一次事实调查；观察输出仍独立，必要的独立复制不省略 |
| 用例完成结果常驻 | 处理中累积全部历史 receipt 明细 S | 处理中主要保留 O(用例数) 小索引及在途工作集；最终汇总仍 O(S)，增加一次顺序派生结果读取 |
| 大 HTML 发布 | 完整 HTML/JSON 临时副本 O(S) | 数据分批编码，仅保留 shell 和编码批次；原始 Python 结果本身仍存在 |
| 浏览器图证据及 SVG | 初始解码/渲染全部帧 F | 大报告解码按需，已解码缓存最多 8、每页 SVG 最多 20；原始 HTML 文本仍在文件/DOM 中 |
| 跨用例进程启动 | 每个执行 ID 启动/关闭一次根因池 | 每任务一次；收益约为消除的进程启动次数×现场启动成本，短任务不保证变快 |
| 缓存发布与计算 | 两阶段顺序相加 | 两项有界重叠，上限接近 max(计算,发布)，Python 编码仍受 GIL 影响，不承诺 2 倍 |

- 不把局部收益相加为全任务收益。例如占全任务 50% 的后处理即使加速 2 倍，全任务也只有约 1.33 倍；官方解析占比越高，后处理收益越受限制。现场应统计每执行 ID 完成速率、解析/查询/调查/发布时间、整个进程树 RSS、磁盘峰值和等待原因，并核对完整根因/帧数/配对结果。
- 清单中已经具备的目标无丢帧早停、基线按需接纳、profiles 选择、完整性/覆盖索引、共享事实窗口、状态前缀和 NumPy/C++ 数值后端继续复用，不复制策略。未新增缺证据就排除根因、首个结论就停止调查或基于未证明影响上限的分支裁剪。
- 尚未完成：最终结果跨帧共享证据引用的存储协议、最终全局汇总完全外存化、所有阶段统一的内存加权接纳。当前是检查点分片和浏览器图证据按需加载，不能称为以上三项全部解决。进一步改造必须同时兼容报告/归档/恢复/对话读取，并避免内存水位等待与按顺序消费发生死锁；本轮不以更改结果协议或盲目限流冒充完成。
- 最后大型定向组合 124 passed；此前整任务/用例及旧 parse-pool 回归有 1 个已知无路径夹具排除。Node 原有时序/根因排序及新增离线加载/分页行为验证通过；收益数字仅上述成本估计，不是本地或内网实测提速。

### 2026-10-12 Streamer 默认并发不再固定为 8

- 工作台未显式配置 `max_parse_workers` 时，解析槽上限跟随部署 `workers`；显式解析上限继续生效，且不超过部署 worker 上限。CLI 未收到工作台接纳策略时使用当前分析 worker 数，独立转换入口使用 CPU 数，不再隐藏固定 8 槽。
- 全工作台共享的解析锁、可用内存检查、在途解析预留、部署进程树内存预算与取消逻辑不变。允许超过 8 个并不代表无条件同时启动所有解析器；显式 58 GiB 预算仍会限制接纳，不因宿主机空闲 100 GiB 自动提高。
- 仅改变运行接纳策略，不修改解析缓存身份、事实、根因或统计。验证默认 32 worker 解析池、显式 8 槽池与分批复制、充足内存下同时持有 12 个解析槽、低内存等待及取消，定向测试 15 passed。未执行真实 Trace 性能测量。

### 2026-10-12 官方 DB 后处理热路径优化

- `TraceStreamerIndex` 对函数名语义转换使用实例所有的 4096 项 LRU，只缓存不可变字符串，不缓存记录或根因。重复名称仍分别输出独立原始行，动态名称不会累积无界缓存；已有语义转换实现继续共用。
- SQL 范围谓词先合并重叠/相邻的半开窗口。同一窗口内容复用合并结果，调用方更改窗口内容时重新验证和计算；保留无效区间报错以及超过 64 个不相交区间时的包络粗选/投影精滤路径。减少重复谓词，也避免大量重复窗口不必要地退化为包络查询。随机窗口与逐条交集判定相同，唤醒临时扩展窗口的既有行为测试通过。
- 新导出的官方 DB 增加 `(tid,ts,id)` 派生状态索引，全量状态读取可按索引顺序输出而不创建临时排序树。官方事实和 ID 未改；已有 DB 不强制重建，缓存版本不变，旧 DB 仍兼容。代价是一次索引构建和额外临时磁盘空间，随原有 DB 结果保留策略一起清理。
- 定向 73 项通过，覆盖官方导出/兜底、状态排序、范围过滤、缓存边界、解析接纳、查询输出、证据 profiles 及双帧原始调查。没有修改冻结输出夹具或执行真实 Trace 性能测量。
- 收益仅估算：重复名称转换从每行执行降至缓存未命中时执行；N 个窗口的 SQL 条件降至合并后的 M 个，重复/重叠密集时 M 远小于 N；全量状态读取减少临时排序，但索引建造本身不是免费。无法由上述局部成本推算整任务固定提速比例，现场应对比 DB 构建及后处理两阶段净耗时。

### 2026-10-12 批量复制检查与缓存只读路径

- `stage_sources` 每次批次进入时仍全量校验现存 `case-inputs`，逐份复制只校验当前写入目录及其解析后的祖先归属，不再重复扫描已经复制的兄弟目录；任务根路径仅解析一次。原始文件复制校验、取消检查、SHA/不可变身份、原目录身份及发布顺序不变。删除路径仍先全量校验完整子树，未放宽外部链接删除保护。
- 对 N 个独立来源目录，逐份复制的目录检查从约 1+2+…+N 个文件/目录访问降为 N 个当前目录检查，另加一次已有工作区扫描。24 份复制测试验证实际校验目标与扫描规模，不作为真实数据耗时测量。重复 source_id 的同一目录仍检查完整当前子树，不能无条件声称所有输入都是线性。
- `AnalysisState` 的缓存读取、覆盖统计和决策查询使用 `mode=ro` 连接，不再等待同进程写入互斥锁。写入、schema 初始化及 `BEGIN IMMEDIATE` 决策预留仍串行保护，SQLite 本身的锁等待/提交隔离仍有效；不修改缓存版本或校验规则。
- 并发测试验证读取可在另一线程持有保留写事务时返回已提交旧值，提交后读取新值；只读连接不能执行删除，已有 8 线程写入/预留限额测试仍通过。综合用例执行、恢复、缓存和保留策略 45 passed、1 skipped；新增复制链接测试本机因符号链接权限不足跳过，不冒充已执行的外部链接实测。
- 净收益依赖磁盘目录访问成本及并发缓存命中量，仅估计减少的工作与等待，不承诺全任务提速比例。尚未重启服务，也未访问或删除真实共享 Trace。

### 2026-10-12 操作执行列表和 inode 映射前置到数据准备

- 业务流程调整：共享目录在冻结有效文件清单后、发布 ready 前调用现有 `scope_catalog.py` 和 `io_file_map.py`。支持辅助下载的版本接口登记后创建 metadata-only 准备任务，只下载并安全解压操作辅助文件及 inode 输入，不下载原始 Trace；分析阶段再获取 Trace。未提供辅助下载契约的旧 opaque 版本接口继续兼容原登记/分析流程，不能据此声称此类接口也已经完成辅助准备。
- `workbench/prepared_metadata.py` 负责准备结果所有权、工具/辅助内容身份及任务侧角色投影。继续委托现有操作范围验证和 dev/inode 归一化，不复制规则、不读取 Trace 事实、不混入根因策略。准备身份不包含分析引擎版本；原始辅助输入变更、工具内容变更或派生 map 缺失/校验失败会使复用失效。准备时重试仍向工具提供原始 inode 输入，不把先前归一化结果误当工具输入。
- 分析入口注入准备事实。scope collector 按 side 和精确 data_directory 复用覆盖，并将准备时的来源别名映射为实际分析 source_id；无法映射的来源保持 unresolved，不能扩大归属。IO 调查直接读取准备的映射，CLI/未准备输入保留原适配器路径。混合输入中未准备的目录不得误执行占位 Python 命令。
- 外部工具和文件处理发生在 catalog 写事务外。工具缺失或返回无效结果时，有相应辅助输入的数据不发布 ready；前端显示准备阶段并阻止绕过准备。旧版 opaque 接口明确提示不提供辅助文件。根因、帧区间、首条结论、半开语义和解析缓存版本未改。
- 派生文件存于项目内短路径 metadata 目录，避免 Windows MAX_PATH 和保留设备名；任务删除只在数据集无其他使用者时清理其派生目录，沿用原删除路径/外部链接安全检查。没有访问、修改或删除真实共享 Trace，也未重启服务。
- 合成适配器/HTTP 测试验证版本仅下载辅助文件、ZIP 解压、后续获取 Trace 不重复调用工具、精确来源与角色投影、准备失败、取消、映射损坏检测/再准备及删除清理。输入、版本兼容及 IO 转换组合 87 passed、1 skipped；另一个准备/删除组合 15 passed（与前者有重叠）。本机符号链接权限不足仍跳过一项；收益仅为消除重复工具工作，未测真实内网耗时。
- 既有 external-jank 无路径匹配夹具仍有一个失败：case batch 的 metric location 过滤未保留绝对路径形式的位置，造成 operation_frame_observations 为空。本轮未改冻结分析期望以隐藏该失败，需独立修复位置契约。前端按测试用例筛选版本数据尚未在本轮实现；本轮提供了其需要的预先准备事实。

### 2026-10-13 正式测试数据的分析层级门槛

- 有意业务调整：共享目录和版本数据的用例身份必须来自原始目录的 `用例_执行id`，按最后一个下划线拆分，保留大小写和完整执行 ID。优先读取 hitrace 上级；版本入口保留工具 `trace_path`，再从受约束 file_path/path_prefix 的相对目录及路径尾部尝试提取。下载/复制后的哈希文件名、版本标签、操作工具自行填写的用例名均不能代替目录证据。
- 操作列表缺失、工具未安装、输出无有效匹配操作时，不生成操作级对比；目录身份有效则仍按同一用例/执行 ID 分批并保留用例归属。目录身份也缺失时不建立用例批次、不继承目录外工具填写的用例/操作，仅保留帧级分析。数据准备及前端选择显示层级能力和降级提示，不把这类数据称为正式版本测试数据。
- 版本操作辅助文件明确 404 可降级并冻结缺失记录，分析阶段不重复尝试下载；身份/完整性、鉴权、其他下载失败仍报错，inode 适配失败仍保持原有失败契约。缺失操作时独立隔离目标/基线 inode 上下文，不以扁平 uploads 父目录合并映射。
- 目录 scope 资格校验在共用 local_tools 组合点实施，按 side+用例+执行 ID 建索引后匹配，不对所有 scopes×sources 全量笛卡尔扫描。新增来源身份随 source_contexts 进入现有分析入口，根因取证和首条结论规则未修改。操作报表继续只使用已覆盖的真实操作范围，不推测跨 Trace 的人工操作。
- 新增测试覆盖无目录身份但工具返回虚构用例、只有目录身份但无操作列表、Windows/共享 trace_path、path_prefix 已进入 hitrace、普通文件夹及 label 不构成执行 ID、缺失操作文件降级与分析复用。此前组合 95 passed（已知 external-jank 夹具单独排除），没有更新冻结输出夹具；未访问真实共享数据、未重启服务。

### 2026-10-13 操作归属索引及辅助校验热路径

- `apply_scopes` 按 side、精确目录身份和 legacy locator 建任务局部来源索引；每个 source 的目录身份只解析一次，候选仍委托 `_source_matches` 的共用优先级决策。不改变显式 source_id、unresolved、目标/基线隔离或原始记录顺序，不再全量扫描 scopes×sources。
- 至少 8 条、同一时钟域、有限且互不重叠的操作区间采用二分定位，归属继续要求完整覆盖帧的半开区间。重叠、冲突、混合时钟或异常行回退原逐行路径；Unix 未命中仍保留对齐/估计诊断，同一观察的时钟转换只计算一次。没有裁剪绘制/取证范围，没有改动首条根因、输出统计或缓存版本。
- 准备 map 的内容哈希校验移到 catalog 读取连接之外；同一次提交的相同 path+sha256 只校验一次，下一次提交仍重新核验，未引入跨任务的陈旧校验缓存。
- 随机来源匹配与完整扫描等价测试、区间快慢路径等价测试覆盖边界、跨操作、乱序输入、三种时钟状态及异常时钟；增加身份解析次数和校验连接生命周期断言。合成 500 操作/5000 帧归属测试输出完全一致：索引 0.1109 s、原扫描 4.5431 s，约 41 倍；仅代表此子环节，不能作为真实任务整体收益。没有修改冻结输出夹具、访问真实内网数据或重启服务。
- 最终身份/版本路径/准备/时钟/用例组合 97 passed；local-tools 所在组合 81 passed、1 deselected（仍为上节记录的既有 external-jank 位置契约失败，并非本轮修复范围）；新增效率测试最终 6 passed。没有把重复组合的数量累加为独立测试总数。

### 2026-10-13 独占 Running 累计测度与真实 Trace 对照

- 共用 `analysis/function_load.py` 将 Running 区间合并后建立整数累计测度。直接子函数仍按原有裁剪/合并规则扣除，只把子区间×Running 区间的交集笛卡尔循环改为累计测度两次二分之差。同一函数批次仅建立一次索引；无子节点不查询，无调度覆盖仍保留原子节点 Running 求和兜底。复杂度从 O(C×R) 改为 O(R log R + C log R)，不再构造交集碎片列表；排序、调用去重、Incomplete 子节点、独占与含子耗时口径未改变。
- `rare_marker_work` 仅在发现实际符合历史频次/影响门槛的候选时按名称建立函数引用索引，不再为每个候选全量扫描。保留证据原始顺序、完整性筛选、16 条证据上限和原有候选排序；不将点位稀有性用作因果证明。
- 新增只读 `scripts/benchmark_function_load_regression.py`：读取 HEAD 原统计实现，在相同现有 Trace 事实上比较统计及完整根因返回值（假设/记录/优化建议），三次计时取中位数，不更新冻结夹具、不重新匹配帧、不修改真实输入。解析和查询单独计时，不能把下列子环节收益解释为全任务吞吐收益。
- 实测 `donghu.ftrace` 18 个区间：统计 0.05104→0.04723 s，根因决策 0.07369→0.06216 s；`donghu_tieba_frame.ftrace` 2 个区间：统计 0.001937→0.001378 s，决策 0.003866→0.002837 s。小样本绝对收益很小，比例受计时噪声影响。
- 实测 220,407,962 字节 `trace.ftrace` 40 个区间：解析 59.81 s、事实查询 22.78 s（共用一次），统计 0.03552→0.03274 s（约 8%），根因决策 0.06561→0.05513 s（约 16%）。三份输入 60 个选定区间的统计和完整根因返回值一致。第一次验证命中测试解析器 100 万事件预算，随后仅通过验证脚本显式传入 500 万事件预算重跑成功；生产预算未改。输入已有 partial 质量诊断仍原样保留。
- 冻结函数输出、启动/双帧分析及新增交集/证据顺序等组合 65 passed。分支语料额外一项 `sleep_priority` 预期 `priority_insufficiency`、当前 `priority_inversion`，恢复 HEAD 统计实现后仍复现；没有重生成夹具或把此既有失败算成通过。未重启服务、未自动打开报告，测量文件在 `outputs/function-load-efficiency-20261013`。

### 2026-10-13 CPU 频率交集候选索引

- 共用 `FrequencyIntervalIndex` 只负责 CPU/时间候选选择，供 `_running_supply` 和 `estimate_savings` 复用；不修改限频、提频慢、覆盖率或线性频率折算决策。较大 list/tuple 批次才建索引，按 CPU 组内互不重叠的整数区间二分端点；重叠、异常、非整数和小组保留逐行路径，generator 保留原迭代行为。选择后恢复原始输入顺序，避免浮点累加次序改变舍入及阈值结论。
- 稀疏合法批次由 Running×所有 CPU 频点全扫描改为索引准备加二分查询，只对实际重叠候选计时。只保留当前窄事实的引用和边界，不持久化缓存、不复制 Trace，不改变半开交集或预算。
- 验证脚本增加 HEAD 的 `_running_supply`、`estimate_savings` 参考实现；此次测量属于函数统计与频率索引的组合对照，不能单独归因给频率索引。`donghu.ftrace` 18 区间中 2 个符合索引门槛，根因阶段 0.09215→0.07255 s；贴吧 2 区间无符合门槛项，0.004305→0.003463 s（小样本计时噪声）。220MB `trace.ftrace` 40 区间中 8 个符合索引门槛，根因阶段 0.05106→0.04625 s（约 9.4%），函数统计 0.02935→0.02464 s；完整统计/根因返回值全部一致。解析、查询只有一次且使用相同事实，不能由两轮解析耗时差推断解析收益。
- 频率/函数/启动/双帧相关组合 50 passed；新增索引专测最终 3 passed（与组合有重叠）。覆盖乱序、重叠、浮点时间、频点缺失、绑定 cap、源记录顺序及 generator。不修改被冻结的预期，不隐藏上一节记录的既有分支语料失败。未重启服务，测量文件在 `outputs/frequency-index-efficiency-20261013`。

### 2026-10-13 函数窗口规划复用事实区间索引

- `_plan_function_windows` 通过 QueryRuntime 的任务局部 FactQueryIndex 查询原始函数位置，避免每批深度查询重新构造全线程函数区间和位置数组。至少 512 条函数的 numpy/python 路径才启用，小批和 cpp 路径继续原算法。复用同一线程/不可变事实代的分块区间树，长父函数不导致完整后缀扫描；重叠、嵌套和重复位置均保留，返回位置按原始证据顺序。
- 默认 `span_rows` 仍返回原记录，仅为规划增加位置投影选项，不复制 Trace。正区间检查、整数 ns 验证、逆区间拒绝、空窗口、相同窗口各自归属、函数局部裁剪、调度统计范围和预算不变。调用者可变快照仍每批创建事实索引，避免缓存陈旧事实。
- 随机乱序/嵌套/重复/空区间快慢计划对照及复用断言通过；事实索引、运行查询、启动/双帧和频率相关组合 72 passed。新只读脚本 `scripts/benchmark_function_window_index.py` 用 HEAD 规划器和当前规划器在同一真实事实下执行所有取证收集器，逐字段比较完整查询结果，无冻结期望更新。
- 三份真实输入（18+2+20 个窗口）完整事实相同；220MB `trace.ftrace` 单次完整事实查询 10.5512→10.1244 s，约 4%，包含本次建索引成本。只测一次，不能排除计时噪声，也不代表整体吞吐保证；解析只共用一次、未纳入收益，已有 partial 诊断保留。测量在 `outputs/function-window-index-20261013/measurement.json`，未重启服务或打开报告。

### 2026-10-13 区间集合交集扫描与无收益实验撤回

- GC、网络及补充解释共用的 `_intersections` 对较大的 list/tuple 区间集合先合并，再用双指针计算交集，替代两两遍历。复杂度由 O(L×R) 降为 O(L log L + R log R + L + R)，只处理窄区间列表，不复制或持久化 Trace。小集合、单侧单区间及不可重放迭代器保留原路径；整数 ns、半开边界、重叠/嵌套合并、结果顺序和输入不变性保持。根因规则、第一条结论、范围、预算及缓存版本未修改。
- `scripts/benchmark_interval_set_regression.py` 共用解析/查询事实，在两份真实输入上分别对照旧笛卡尔实现和新实现，三次计时取中位数。`donghu.ftrace` 的 1475×89 区间交集为 0.08736→0.00856 s，18 窗口补充解释为 0.37344→0.36320 s；`donghu_tieba_frame.ftrace` 的 37×98 交集为 0.00201→0.00022 s，2 窗口解释为 0.02060→0.01699 s。交集与完整补充结论均相同；约 9–10 倍仅指交集计算，解释阶段绝对收益很小且有噪声，不代表整任务提速。结果在 `outputs/interval-set-efficiency-20261013/measurement.json`。
- 本轮另试验了有界函数名分类缓存，但 220MB Trace 的 20 窗口完整查询三次中位数由 5.1540 s 增为 6.5063 s，虽事实一致但没有收益，已撤回全部生产缓存及专用测试改动。保留 `outputs/function-trait-memo-20261013/measurement.json` 作为否定实验记录，不将较小输入的噪声结果当作收益。
- 区间随机等价、整数精度、输入不变性及 generator 契约均验证。相关组合初跑 88 passed、2 failed；两项网络报告语义失败换回旧交集后完全复现：一个预期未知根因但当前为 DNS 解析耗时，另一个预期短帧提交待确认但当前为未找到应用帧。增加 generator 测试后最终组合 89 passed、2 deselected。未改冻结期望掩盖失败，未把这些既有差异算成通过。未重启服务或打开报告，未修改真实输入。

### 2026-10-13 竞争线程取证合批、检查点证据池及逐片汇总

- 采样发现竞争线程调度查询开销较高。`_measure_competitors` 对同一线程的完整窗口和 Runnable 子窗口合成一次状态批处理，共用验证、NumPy 数组准备和重复窗口消除；随后按原位置分别投影，两种统计范围、优先级时刻及证据顺序未变。没有忽略其他状态、删掉竞争线程或修改根因阈值。新测试断言两类统计仅查询一次且数值一致。
- `scripts/benchmark_competitor_queries.py` 使用两份现有 Trace，共用解析事实，比较分开查询和合批查询的完整输出，三次中位数。`donghu.ftrace` 18 窗口查询 0.68291→0.54526 s；220MB `trace.ftrace` 20 窗口 6.30981→4.95770 s，均逐字段相同。解析分别 0.73/44.27 s，仅解析一次、不计入收益。结果在 `outputs/competitor-query-efficiency-20261013/measurement.json`，不能直接外推 4000 份任务吞吐。
- `vnext/checkpoint_evidence.py` 单独负责派生检查点的无损证据池。仅对指定证据列表中重复且至少 160 字节的字典记录建立 SHA-256 内容引用；范围裁剪、函数 ID、调度状态或任何字段不同的记录不合并。路径显式指定编码列表，源数据不会被误当引用。只复制改变的容器祖先；解码恢复每个引用的独立可变记录，保留旧无 codec 检查点读取。可选格式标记为 `checkpoint-evidence/1`，公开 analysis/report 结构和事实缓存版本不变。池编码在 publication guard 外，原子写入及 owner/取消检查仍在原边界执行。恢复规划不保留证据池本体。
- `combine` 改为单次遍历检查点生成器，诊断列表在拥有的累加器中追加，不反复复制历史列表；引擎只额外保留操作帧、历史审阅、跨帧模式及比较契约这些汇总所需部分。source/metric 的原始顺序和去重、计数/比例统计、首条根因、配对、委托预算及清理时机不变。这是检查点逐片归并，不是最终全外存结果：最终 findings、报告投影及相关证据仍需展开驻留，尚未实现跨检查点的全局证据池或最终结果按需读取协议。
- `scripts/benchmark_checkpoint_reduction.py` 用真实 QQ 音乐 24 条 findings 派生一个完整 receipt，然后重复四个派生分片做压力对照（非四次真实执行）。编码前后及旧/新归并的全部派生 dataclass 返回值一致。检查点 21,837,992→18,901,828 字节（约减少 13.4%）；写入含去重 2.1076→2.5424 s、读取含展开 0.2664→0.5342 s，明确是磁盘收益而非提速。四片归并含加载及 tracemalloc 5.6725→3.6928 s，峰值分配 131,402,839→130,894,959 bytes，内存下降很小；单次顺序测试及 tracemalloc 有干扰，不据此承诺 35% 生产提速或内存问题已解决。结果在 `outputs/checkpoint-reduction-20261013/measurement.json`。
- 再跑 QQ 音乐 447MB 目标+220MB 基线整任务，对照仅还原本轮分开取证批处理、旧归并及关闭池编码，其他已验证优化相同。157.2093→142.7422 s，12 个目标丢帧、5 个配对、24 条 findings、7 类结论投影及 7 个报告顶层数据均相同（只忽略独立 catalog 的 problem UUID）。采样进程树峰值约 967.1→967.8 MB，未下降。此输入没有正式用例身份，走普通两文件路径，整任务主要验证查询改动；检查点改动另由真实派生记录对照和合成多用例/恢复测试验证。初轮期间执行了小型测试和派生基准，OS 缓存未清空，整任务 9.2% 差值不可全部归因于改动。结果在 `outputs/evidence-pipeline-20261013`。
- 初次相关组合 54 passed、2 skipped（系统链接权限）；补加单批查询断言后定向 20 passed，最终扩大组合 55 passed、2 skipped。没有将重叠组合累加为独立用例总数。compileall 和定向 git diff --check 通过。没有更新冻结夹具、修改解析器/内存限流、删除外部原始 Trace、自动打开报告或重启服务。

### 2026-10-13 最终结果证据引用及按需读取

- 新增 `vnext/result_store.py`，将最终派生证据列表中的相同字典记录建立内容引用，单个 JSON 文件包含证据池、字节偏移索引、字段和 observation 定位及显式编码路径。格式标记 `codrax-result-evidence/1`。没有依赖额外侧车文件，归档/复制/恢复仍以原文件为单位；证据范围或字段不相同的记录不会合并。小于 256 findings 的分析保持原有 plain JSON；较大帧分析结果通过 engine 的统一写入边界启用。这里的 256 是内部存储选择，不是分析数量或预算限制。
- 读取契约区分完整可变展开、顶层字段投影和指定 observation 迭代。完整展开保留每个引用的独立对象，只在同一记录仍有其他引用时复制；只读投影按字节位置直接访问，不引入有缓存淘汰副作用的透明懒加载对象。读取过程中验证文件身份，拒绝跨文件替换混读。保留旧 plain JSON、旧本轮无字段索引格式的读入；CLI 无 workbench 可选 ijson 依赖时仍可使用标准库读取。分析规则、首条根因、缓存版本、取证顺序和预算均不变。
- 接入 engine 状态/恢复、reconciliation、统计、产物发布/在线报告、窗口任务、启动结果读取及保存结果报告入口。状态只读取所需元数据；统计逐个 finding 展开，报告和恢复显式完整展开。归档测试覆盖索引结果的发布、移出和恢复；原始 Trace 未修改或删除，未重启服务。
- `scripts/benchmark_result_store.py` 用此前真实 QQ 音乐 Trace 分析产生的 24 findings 结果验证（强制写两种存储格式，不是再次跑解析或真实 2000vs2000）。最终记录 `outputs/result-store-review-20261013-v4/measurement.json`：9,788,320→9,011,551 bytes，减少约 7.9%；摘要读取 1.8026→0.0525 s；指定一个 finding 2.3061→0.1335 s；完整读取 0.7464→1.1627 s，写入 3.4021→3.8732 s。含 tracemalloc 的单次顺序测量且部分小测试同时运行，只能说明路径特征，不能声称生产任务吞吐按同倍数提升。完整读取峰值 64,659,234→62,285,170 bytes，指定读取峰值反而 5,046,190→5,728,974 bytes；不宣称内存问题已解决。
- plain/indexed 结果逐字段一致，7 个报告顶层数据完全相同，应用/根因/用例/操作四种统计相同。扩大测试 68 passed；另补无可选依赖、统计索引格式和启动入口的定向组合 34 passed，两组有重叠不相加。旧竞争线程测试仍断言两次批查询，已改成精确验证合批区间一次查询，原调度优先级和统计断言保留；未改冻结业务输出夹具。
- 尚未完成最终 findings 的全外存生产和报告逐页外存投影：分析归并最终列表及完整报告生成仍有驻留，不能据本轮按需读取宣称超大任务全内存问题已消除。跨检查点中间过程目前仍各自有证据池；本轮是最终结果跨分片证据去重，不是贯穿所有分析阶段的全局池。内存限流按用户要求未改。

### 2026-10-13 结果发布与报告证据外存化、完整读取降本

- `vnext/result_writer.py` 在任务输出目录内创建私有临时 SQLite 证据池，单次消费 finding 迭代器，按内容去重后逐条输出最终 JSON。不再同时创建整份结果的编码副本和 Python 证据池；临时库不是共享 catalog，不持有其写锁。格式继续是自包含的 `codrax-result-evidence/1`，保留旧路径索引读取，新文件仅在尾部索引记录编码路径，避免重复保存。异常/完成后自动关闭删除私有暂存，原子替换结果文件，原始 Trace 不参与清理。
- `update_fields` 修改任务图等元数据时直接复制原字段/证据的字节区间并重定位索引，不展开全部证据，也不重新去重。旧无索引/字段定位文件兼容原读写路径。读取保持不可变文件身份校验；完整展开通过一次转移加 JSON 容器专用复制，替代 Counter 预扫描和通用 deepcopy，保持每个引用可独立修改。完整文本读取避免同时保留大型二进制缓冲与解码文本；按需读取采用有界的序列化字节缓存和每个证据列表一次 C JSON 解析，不缓存可变证据对象。
- `external_report` 先单次扫描全队列构建原有机制复现上下文和轻量统计，再按目标/基线一对读取证据，委托既有根因解释和报告投影。首条根因、补充规则、统计分母、历史点位快照及重复 observation 的原始顺序/末条解释语义保持。线程名称先汇集未知 TID，再按来源一次查询，避免每帧扫描整份 Trace。图表结果、较大离线报告卡片和证据侧车通过 `JsonRows` 私有文件暂存，逐行写 HTML；所有离线证据仍嵌在报告，不依赖外部服务。JSON 输出在磁盘行内部使用 C 编码，映射/外存列表保持流式边界及 HTML-safe 转义。
- 普通分析在发布前结束 SourceQueryRuntime 生命周期，释放原始解析/取证工作集引用；用例汇总发布前释放仅用于验证的容器。没有增加内存接纳/限流，也没有改变取证范围、缓存身份、预算、取消/恢复或根因规则。小结果生产入口仍沿用原 plain JSON；验证脚本的 `--indexed-results` 仅用于让 24 findings 真 Trace 样本覆盖大结果存储路径。
- `outputs/external-publication-20261013-v5/measurement.json` 用真实 QQ 音乐分析产物对照完整发布：旧完整展开 1.1094→0.8374 s，峰值 52,907,016→52,888,411 bytes；报告含读取 9.5630→11.2354 s，峰值 106,294,325→27,983,042 bytes，约下降 73.7%，但报告生成仍慢约 1.67 s，不宣称所有发布路径提速。新外存写出 2.4228 s、峰值 4,679,676 bytes；元数据字节复制 0.1758 s、峰值 6,277,886 bytes。完整结果及报告七个顶层数据相同。含 tracemalloc、单次顺序报告测量且运行期间有短测试/整任务，不作为生产吞吐保证；此前失败优化/较慢测量保留在 v1–v4 输出，不删除否定实验。
- 再用 447MB `qqmusic_trace.ftrace` 目标和 220MB `trace.ftrace` 基线重跑全部分析、取证、验证和报告，结果在 `outputs/external-result-pipeline-20261013-v2`。参考 142.7422 s，本轮 140.3125 s；进程树采样峰值 967,839,744→853,000,192 bytes。24 findings、12 目标丢帧、5 配对、7 类分析投影及报告 7 顶层数据全部一致（仅忽略独立 catalog 的 problem UUID）。OS 缓存未清空，测量期间有短测试及派生发布基准，1.7% 差值不足以单独证明全任务吞吐改善，不能外推 2000vs2000。初轮 156.5785 s 的较慢外存路径定位到重复线程名称扫描，已修复，不隐去该成本。
- 外存结果、产物、对账、归档、统计和用例执行组合 67 passed、2 skipped（系统链接权限）；随后补充的外存专项最终 20 passed，与组合有重叠不相加。外存报告契约覆盖旧 plain/索引结果、单帧/双帧、启动/混合、重复身份及 300 卡片离线完整 HTML 字节等价；无需更新冻结夹具。记录此前既有的 report adapter 冻结摘要差异及 synthetic `main` 应用过滤测试失败，不将其算为通过。
- 边界仍未完全外存：全局分析验证、跨用例 findings 归并及兼容完整返回接口仍持有展开的 findings；报告保留轻量 cohort 假设/统计和元数据。此次完成证据池写出与逐帧报告发布外存化，不等于贯穿全部分析阶段的全外存。没有删除共享原文件、重启服务或自动打开报告。

### 2026-10-13 全局用例归并的发布证据外存与线性重复计数

- 新增 `vnext/population_evidence.py`：完成用例的 receipt 逐份加载，分离六类已核对不被全局验证读取的派生展示事实（frame_trace_window、frame_timeline、associated_render_functions、causal_dependency_functions、binder_context、scenario_evidence）。这不是删掉取证：这些字段原样存于任务目录中的私有临时 JSON 行文件，最终发布时按原位置恢复。新事实字段默认保留，不以宽泛黑名单排除未知信息。
- 全局消费者获得普通可变 dict 视图，函数、资源、内核等待、Sleep 调查及唤醒图、continuation 质量、假设和配对信息仍保留。跨帧追加标记等元数据变化随视图发布；重复 observation 不按 ID 合并，按原始位置恢复，避免覆盖不同证据。发布专属字段若意外被分析消费者重新写入，恢复明确拒绝混合，而非静默覆盖。异常及取消也关闭私有暂存，不清理任何外部来源文件。
- `case_checkpoint.combine` 新窄可选 projector 接口，原默认路径保持兼容；first receipt 模板不再通过 investigation.findings 隐藏保留完整首片证据。全局归并走普通跨帧验证、原始分组、正式验证、统计及资源视图，不复制规则或改变优先级/预算/范围/缓存版本。发布通过单遍恢复 finding 迭代器写自包含索引结果，报告直接读取保存结果，不先把视图还原为整份结果。原兼容 analyze_run 返回接口在报告完成后才展开独立 JSON finding，返回结构不变。
- 分组特征选择中的 `values.count(value)` 重复覆盖率计算改为 Counter 一次计数，数学结果及每个特征的分母不变；这部分从 O(N²) 降到 O(N)，不改变特征选择、排名、分组身份和浮点求和顺序。新增 1000 成员旧公式逐字段对照。
- `scripts/benchmark_population_evidence.py` 使用此前真实 QQ 音乐 24 findings 产物，重复四个派生 receipt（96 findings，不是四次真实业务执行）。归并、全局验证、分组、应用资源视图和等待行为检索的完整输出与恢复后的全部 facts 相同。初次 measurements 在 `outputs/population-evidence-20261013/measurement.json`：14.8765→10.3002 s，tracemalloc 峰值 140,904,952→115,684,513 bytes，约下降 17.9%。此测量不包含兼容返回接口最终展开，单次顺序且有短测试干扰；不能据此声称完整任务固定提速 30.8% 或全局内存问题已消除。该次测量早于 Counter 改动，不能将此差值归因于 Counter。
- 外存/用例执行/检查点恢复/跨帧验证/归因/维护边界组合最终 118 passed、2 skipped（系统链接权限）；随后新增异常清理后外存专项 14 passed，与组合重叠不相加。没有改动冻结输出夹具。compileall 和定向 diff --check 通过。
- 为覆盖真实事实的用例归并分支，将 447MB 目标和 220MB 基线只读 Trace 复制到项目内 `qqmusic_101/hitrace` 测试目录，目录身份是验证假设，不是实际工具提供的操作信息。源文件未修改；硬链接因权限失败后改用副本，未绕过限制。两次新缓存整任务对照在 `outputs/population-pipeline-20261013-reference-v2` 和 `outputs/population-pipeline-20261013-after`：完整保留发布事实的参考 149.9222 s，外存视图 151.6687 s；进程树采样峰值 858,079,232→852,320,256 bytes。24 findings、12 目标丢帧、5 配对、7 类分析投影及报告 7 顶层数据完全一致，只排除独立 catalog problem UUID。实测没有整任务提速，不将派生压力测量的阶段改善外推为生产收益；OS 缓存及短测试干扰均记录。此次真实路径只有一个执行分片，大批量内存收益由前述派生四片测试辅助验证，并非真实 2000vs2000。
- 当前只是全局归并外存化的第一段：供验证使用的函数/资源/等待事实及假设仍驻留，验证矩阵仍在内存，普通未分批输入路径不使用此用例归并视图；兼容完整返回接口最终也仍需展开。后续要建立更窄的验证特征投影与外存矩阵，再迁移业务调用方到结果引用/分页契约，不能称全流程已全外存。内存限流未修改，未重启服务或打开报告。

### 2026-10-13 跨帧统计事实复用与阶段区间索引

- `cross_frame_anomaly` 新增单次 discover 所有的窄事实投影：函数归一化分组、函数阶段中位数、绝对函数值、资源值/差值和阶段查询。同一帧不再为每条候选反复提取；同一范围的正常帧筛选复用一次。缓存以记录对象位置身份区分同 observation ID 的不同记录，不跨调用共享，不缓存根因决策，不改变缺失值/首次命中/最后身份覆盖语义。
- 函数阶段定位复用既有 FactQueryIndex 的 span_rows；整数时间点用 [t,t+1) 查询，严格保留 start<=t<end、长父节点、嵌套/重叠、输入顺序的相同排序键语义。原纯查询默认入口仍可对照；所有候选问题和统计检查完整执行，没有剪掉不利证据，也没有改规则、阈值、缓存版本或第一条根因。
- 新增 `tests/test_cross_frame_fact_reuse.py`，验证有/无事实复用完整输出相等、单/双侧、重复 ID、输入不变、每记录资源只提取一次、范围只筛选一次和区间边界。与既有跨帧、验证、外存、可维护性和事实索引组合 91 passed。
- `scripts/benchmark_cross_frame_facts.py` 使用保存的真实 QQ 音乐 24 findings 对照，两种分析都逐项一致：单数据统计 3.7525→0.4549 s（37 patterns），双数据统计 1.6526→0.0835 s（5 patterns）。输出 `outputs/cross-frame-fact-reuse-20261013/real-facts-measurement.json`。四倍重复的合成压力结果单侧 6.2816→0.4788 s；重复 ID 会改变候选覆盖分母，双侧零候选，不将该零候选压力值外推为真实多 Trace 吞吐。
- 完整 447MB 目标/220MB 基线重跑 `outputs/cross-frame-pipeline-20261013`：152.4067 s，24 findings、12 目标丢帧、5 配对；七类分析投影及七类报告顶层数据与 151.6687 s 的上一轮参考完全一致，仅忽略独立 catalog 的 problem UUID。整任务没有实测提速，解析/取证仍占主要耗时；完整运行验证的是本轮事实复用，运行中追加的阶段区间索引由上述最终版本事实对照及边界测试验证。OS 缓存未清空且有短测试/派生基准并行干扰，不承诺该测量是生产收益。未重启正在运行的控制台、未打开报告、未新增内存限流。

### 2026-10-13 双帧原始调度增量驱动调查

- 业务变化：共享 `analysis/paired_facts.measure_pair` 从两侧原始函数/调度/资源事实生成非变异差值；联合调查不依赖保存的 comparison 是否完整、是否过期，更不读取两侧发布的假设。`paired` 调查版本升为 2，增加按增量排序的 state_comparison、计划 investigation_plan 和实际执行顺序 investigation_order。状态增量降序进入共用规则，不再按 Running/Runnable/Sleep 固定次序分配整体解释余量。
- Running 分支不再仅检查共用规则给出的一个函数后遇到 doFrame 父节点就放弃，检查共享独占计算得到的具体工作增量，排除帧根节点和不完整 marker，保持同状态候选不相加、按最强证据归因以及总增量封顶。CPU 供给差异修复基线全部 Running 作为扣减量过度保守的问题：频率覆盖至少 80% 时复用既有供给反事实量，覆盖不足仍用基线状态全量上界。不对缺失证据作零值因果推断。
- 原始第一条根因、聚类、预算、帧匹配和取证范围未修改；新增解释仍属于双帧调查，不通过更改目标原结论制造对比成功。前端区分未退化、微小增量、未完成双侧深度取证、调度覆盖不足、已调查未解释，避免所有情况同一条回退提示。
- 帧/启动跨平台、预算、约束、取消、GC 交集、嵌套独占、标记投影、外存报告等组合 74 passed；新增测试覆盖 comparison 缺失/过期仍用原始事实、Sleep 增量优先、根节点不能遮蔽实际子工作、基线供给覆盖不足仍保持保守。JavaScript 语法检查通过，冻结基线未重建。
- 447MB 目标/220MB 基线完整重跑 `outputs/paired-raw-priority-20261013/20261013-030124-0ebc4266` 成功（109.4207 s，OS 缓存未清空，不能视为本次根因业务改动带来的性能收益）。24 findings、12 目标丢帧、5 配对；原有 hypotheses 完全一致。5 配对中 3 个基线更慢，1 个浅层预算未调查，1 个 GC 等待保守增量 186.684 ms。最终供给修复再从这些完整保存事实复算，状态及因果结果相等；最后追加计划/实际执行元数据分离由测试验证。不能宣称真实样本配对解释率变高，也未放宽预算或将未退化/证据不足转换为确定根因。未重启服务或自动打开报告。

### 2026-10-13 模块化计算内核（进行中，4 小时目标）

- 用户要求 C++ 模块化内核、NumPy 紧凑数据交换，Python 保留业务串接。从北京时间约 03:06 开始，截止 07:06；优先取证高频计算、函数独占统计和重复 Trace 扫描，不机械迁移报告/服务/业务策略。不使用真实输出变化换取提速，不增加内存限流，不重启控制台。
- 新增 `native/kernel_api.h` 借用缓冲区 ABI；`state_queries.cpp` 单状态半开区间批量测量与前缀构建；`function_load.cpp` CSR 子区间剪裁、union、Running 交集与独占数值；`interval_sets.h/.cpp` 复用区间 union；`thread_names.cpp` 调度名称逆向字节扫描。均无可变根因全局状态，不持有 Python/Trace 指针，调用结束释放临时内存。Python 负责输入验证、函数身份、完整性/排除策略、名称聚合、预算和模块装配；旧 DLL 不具备新符号时沿用原数值实现。内核补充到源码包、wheel data-files、CMake 和本地构建器。
- 竞争线程只查询 Running，不再生成五状态前缀矩阵；全状态索引用 retained columns 直接生成，去除 N×3 临时数组和额外拷贝。普通帧、Fence、启动、双帧继续委托共用根因规则；第一条根因和统计顺序不变。
- 首轮真实保存事实 24 findings 对照相等：函数独占聚合约 49.9→46.6 ms；小批量 560 个单状态查询 C++ 比 NumPy 慢，因此仍保留 NumPy 默认，不声称纯迁移必然提速。线程名两份真实 Trace、同一组 71 TID 中位数 5.542→0.694 s、2.687→0.343 s，名称完全一致。结果在 `outputs/native-kernel-review-20261013/three-kernels-benchmark.json`，仅是局部热点收益，不外推生产吞吐。
- 第一组内核/取证/双帧/启动/线程显示/打包组合 101 passed。完整任务对照正在运行；全关 native 的首轮同时关闭已有解析加速，不能作为新内核独立收益，应另用旧 DLL 对照新 DLL。冻结基线未重建。
- 追加 `sequence_matching.cpp` 加权 LCS 和二维有序配对内核：Python 保留特征、事件一致性、阈值与解释，C++ 只执行原递推，保留 left/up/diagonal 同分优先序和浮点运算次序。非标准数值、负权值等沿用对照实现。真实 1082 目标/439 基线帧、10 目标丢帧，空且冻结的同一历史快照对照完整结果相等：4.800→2.916 s。输出 `outputs/native-kernel-review-20261013/matching-benchmark.json`。帧匹配/模型/位置约束组合 131 passed；内核、启动双帧与区间组合 50 passed（相互重叠，不相加）。
- `StateDurationOperator` 原始调度索引换成 int64 紧凑缓冲；验证转换、正时长、排序与重叠、X 退出不计调度的优先序保持，独立 Python 查询仍可作 oracle。Running-only 查询按 NumPy mask 构建所需前缀，不逐状态重复扫描 Python 元组。100000 条合成状态、1000 查询，含 tracemalloc 的初始化+Running 查询 1.460→1.216 s，Python 分配峰值 25,512,570→3,245,183 bytes；输入本身分配不计，不能外推整任务。`rows` 为兼容只读投影，生产查询不展开它。来源 `outputs/native-kernel-review-20261013/packed-state-benchmark.json`。
- 完整旧 DLL 对照 109.229→99.913 s，24 findings/12 目标丢帧/5 配对及统计相同，但明细的优先级语义 linux/harmony 不同：旧 DLL 是 10 月 10 日构建，不能认为这是本轮数值替换造成的变化，更不能宣称完全一致。新增构建验证选项 `--reference-kernels`，使用本次同一解析器源码，仅去掉新内核符号，再作隔离对照。前两次否定实验原样保留。doctor 维护诊断增加每个内核符号是否可用，避免旧库被误认为全模块加速。
- 查询冻结 digest 测试当前 Python/NumPy 同为 `51d06d...`，冻结值是 `f55131...`；把 StateDurationOperator 换回 HEAD 独立实现后 digest 仍完全相同，证明该冻结失败不由本轮 packed/state kernel 引入。没有重建冻结 fixture，后续需独立排查此前事实契约变更。该组合 111 passed、1 failed，不能报告全部通过。
- 同一解析器源码的隔离全任务对照通过：`outputs/native-kernel-pipeline-isolated-20261013` 中参考 131.484→103.012 s，24 findings、12 目标丢帧、5 配对，7 类分析投影和报告 7 顶层数据全部相等。参考运行有短测试干扰，不能直接据此承诺生产提升。随后 `outputs/native-kernel-pipeline-final-20261013` 使用 v12 内核再次通过全部 14 类数据对照：148.835→126.053 s，峰值进程树 RSS 958,156,800→957,386,752 bytes；期间还有独立启动测试，不外推 2000vs2000，也不把 RSS 微小差值视为改善。
- 后续取证热点迁移新增 `span_queries.cpp`（int64 纳秒/float64 微秒的不可变嵌套区间树）、`point_queries.cpp`（最后输入顺序点位索引）、`function_tree.cpp`（按身份检测环路的祖先 CSR）。调用端仍持有原始记录，C++ 只保存 numeric 索引；结果回到源位置，重复记录和证据顺序不丢失，允许跨线程只读查询。非标准数值、超过 float64 精确整数范围的混合查询仍走原比较规则。启动的调用路径和筛选复用这些模块，不复制解析/根因规则。
- IRQ/idle 取证先按窗口索引原记录，再将较大批 IRQ 与本线程同 CPU Running 的重叠委托已有单状态内核。保持重复 IRQ 和墙钟重叠求和、源顺序及 CPU 所有权，不创建一个不同的中断分析规则。状态构造新增 C++ 正时长/排序检查，保持先完成整数转换、再正时长、再排序/重叠的报错顺序，X 仍参与合法性检查但不计调度时长。Python built-in int 快路保留 NumPy integer 子类验证。
- 220MB 真实 Trace 的同一 10 个查询，在 cProfile 下从初轮 10.633 s 到 v9 7.320 s、v11 7.152 s；单状态索引初始化累计从 5.10 s 到 2.22 s，IRQ/idle 收集从 1.31 s 到 0.70 s。包含并行运行干扰和冷索引构建，不是生产 SLA。点位/区间的新边界打包自身仍有 Python 开销，不能宣称所有局部路径都变快。
- 频率反事实大批查询增加 `frequency_queries.cpp`。24 个真实事实的形状过小，初轮 native 8.187→9.908 ms 反而更慢，因此自动启用门槛提高到 Running×frequency ≥16384，小批保留原索引实现。合成较大形状对照输出一致，10000×8 约 41.30→21.66 ms、300×10000 约 31.02→16.89 ms；只是内核测量。没有修改根因阈值、实际影响时长、预算或缓存身份。
- 自动启动公共入口对照 `outputs/native-startup-kernels-20261013` 两份 QQ 音乐输入均完成、应用/指标/12 findings/总体统计一致，但参考约 358.49 s、新内核约 394.07 s，本轮尚不能证明启动整任务提速。少量同分 latency entries 的路径交换，定位为旧 `startup_attribution.compare_budgets` 遍历 set、排序键没有路径造成跨哈希种子的非确定顺序；验证脚本后续固定 PYTHONHASHSEED=0，不改业务优先级、不覆盖冻结输出。v12 的启动 worker-thread cProfile 对照继续定位实际根因取证热点。
- 模块/查询/打包 v11 组合 85 passed；v12 祖先/索引/启动/打包组合 54 passed。扩大原生解析/官方适配/双帧组合 110 passed、6 failed：六项均是原有 native scheduler rows 为 list 与 TextTraceSession rows 为 tuple 的直接容器比较，不是本轮数值内核的调度区间差异。启动旧展示断言仍期待 `StartupWorker · TID ...`，而现有用户要求是原名 `(tid:...)`，另有前述冻结 digest 失败；均保留现状，没有通过重写冻结夹具掩盖失败。
- 新库当前为 `build/perfsage_vnext-speed-v12-20261013.dll`，C++17/Clang -O3 -Wall -Wextra -Werror 已构建，维护诊断确认 13 项新内核能力。CMake 与源码包同步包含全部 cpp/header；旧 ABI 无新符号时安全回到参考实现。未替换运行服务已载入的旧 DLL、未重启、未打开报告，当前服务不应被宣称已自动启用新库。根因策略、统计投影和业务编排仍在 Python；本轮是主要高频计算模块化迁移，不是整仓库完成 C++ 重写。

#### v13–v16：跨线程批量计算、供给融合及列式所有权

- 模块边界为：`state_queries` 调度验证/前缀/选定状态/跨线程批量测量，`span_queries` 区间检索，`point_queries` 输入顺序点位，`function_tree` 祖先 CSR，`function_load` 独占负载，`frequency_queries` 供给反事实，`interval_sets` 区间集合，`sequence_matching` 序列递推，`thread_names` 字节名称恢复。Python 适配器只负责窄事实打包、能力选择与返回投影；根因策略、预算、身份与业务流程仍由现有共用分析层组合，不在 native 中复制业务规则。共享 `kernel_api.h` 固定同步借用、只读索引、释放及错误约定；没有服务定位器、可变根因单例或 Trace 跨阶段复制。
- 跨线程 Running 查询按同一组窗口一次调用，重复窗口恢复原位置，临时数值结果分片而不截断证据。`perfsage_small_state_totals` 委托已有状态内核，不另造状态解释。大批仍用 NumPy；小批 1–16 个有效窗口可使用 C++，部署旧 DLL 不具有新符号时保持参考行为。3000 个单窗口测量约 0.231→0.115 s；双线程 6000 次约 0.849→0.288 s，仅代表这个查询形状。
- v16 选定状态索引由 C++ 两遍构建精确大小 starts/ends/prefix 连续列，NumPy 只读零拷贝视图保留释放 owner。源 Trace 指针只同步借用，不跨调用保留；结果视图可独立于 StateDurationOperator 生命周期存在。空状态仍有零前缀，原始 X 退出状态仍检查合法性、不计五状态时长。
- 竞争线程供给不再构造状态×窗口剪裁记录：C++ 复用同一 `FrequencyIndex`，二分选择窗口/频点，恢复源顺序后累加。真实最大三组调用约 0.103→0.055、0.092→0.036、0.039→0.018 s，完整返回值相等。频率覆盖不足、重叠记录、重复窗口、浮点次序与既有阈值均未变。
- 区间索引冷构建真实 37025 行/100 次查询约 0.104→0.239 s，native 更慢。已保留 Python 冷索引、在同一事实代第 256 次查询后才升级 C++；这是后端成本选择，不是取证数量限制，所有记录和窗口仍处理。替换源列表清除该代索引，pickle 不保存 native handles。没有用劣化实验冒充收益。
- 最终 C++ 库为 `build/perfsage_vnext-speed-v16-20261013.dll`，C++17/Clang 的 `-O3 -Wall -Wextra -Werror` 构建成功；doctor 可检测 17 项计算能力。部署从源码使用 `python scripts/build_vnext_native.py`；隔离验证使用 `--output` 指定独立库，再通过 `PERFSAGE_NATIVE_LIBRARY` 选择它。默认旧库与运行服务尚未覆盖或重启，更新源码本身不等于运行服务已加载新二进制。

#### 完整任务对照与重复解码成本

- QQ 音乐两份现有 Trace 的 v16 完整对照：参考 155.681 s、新内核 116.073 s，24 findings、12 个目标丢帧、5 配对；7 类分析数据与 7 类报告投影相等。结果在 `outputs/native-kernel-pipeline-v16-20261013`。同源解析器仅去掉新增内核作为参考，不用旧优先级语义不同的历史 DLL。两轮均有 cProfile，OS 缓存未清空，另有验证任务并行，约 25% 仅为本机这次完整任务测量。
- 自动启动公共入口 v16 269.510 s，对照固定哈希种子的参考 290.799 s；两份 QQ 音乐输入作为两次独立目标启动，完整结果 JSON 全部相等（不是仅统计或首条结论）。这不是目标/基线启动配对的耗时。峰值进程树 RSS 约 4.19 GB，不能宣称本轮已解决大型任务内存峰值。结果在 `outputs/native-startup-kernels-v16-20261013`。
- 两份原始 `.sys` 完整对照采用真实 bundled 官方工具，分析 sources 中 `extractor_backend=official_trace_streamer`，没有替换解析器或把输入目录的一字节工具占位当作官方执行。参考 189.903 s、新内核 164.451 s，6 findings、3 目标丢帧、全部 14 类分析/报告投影相等；没有可信操作身份，未伪造配对。结果在 `outputs/native-kernel-sys-pipeline-20261013`。解析占据大部分耗时，约 13% 不是后续 C++ 模块的独立收益，含文件缓存与并行运行噪声。
- compact mmap 的短字符串解码增加索引局部有界复用；resource body 解析增加投影局部有界复用。只复用相同短字符串和只读字段，不缓存/跳过事件身份、来源行或取证记录，不形成 mmap 全量解码副本，关闭时释放缓存。220MB 真实 Trace 的完整事实投影 30.712→23.562 s；589884 状态、140060 函数、1408659 resource events 的完整 facts SHA256 相同。测量排除索引构建和哈希计算，不外推 4000 份吞吐。证据在 `outputs/native-compact-projection-20261013/measurement.json`。
- v16 内核/索引/查询/配对/打包组合 112 passed，最终官方适配与各内核组合 81 passed。扩大启动组合 157 passed、6 failed；用不含新模块的同源参考 DLL 单独复验这 6 项，仍全部失败（旧线程名展示、鸿蒙阶段/响应边界、汇总问题）。没有改冻结夹具、没有把它们算作通过。前述 frozen digest、native list/tuple 六项差异亦保留为既有待核对项。
- 当前交付边界：主要高频计算内核已经模块化并接入普通帧/Fence/启动/双帧共用能力；Python 仍保留根因决策、统计投影、事实模型及业务串接。报告、目录接入和调度不因语言迁移重新实现。不宣称整个仓库已只剩 Python 胶水，也不宣称这些本地测量保证 2000vs2000 的生产吞吐。

#### v17：通用字节筛选内核与真实启动对比

- `line_filter.cpp` 编译调用方给定的任意字节模式为 Aho–Corasick 只读自动机，单次扫描返回命中物理行的原始半开字节范围。它不识别生命周期、平台或根因；`startup_auto.scan_startups` 仅委托既有十个 token 的粗筛，原正则、float→us 转换、桌面点击关联、线程/进程身份和帧边界逻辑完整保留。没有增加硬编码动效规则或改变取证范围。
- Python 用 1MiB 块串接输入；跨块物理行完整保留，未结束长行采用片段列表避免不断拼接导致二次复杂度，末行无换行与原文件迭代语义相同。输出行按源顺序、每行只返回一次。compiled handle 不留存源文件指针，可并发只读查询；查询分配、提前停止及生成器关闭均释放临时内存。旧 DLL 没有完整能力时沿用原 `any(token in line)` 路径。
- 两份真实输入的完整 `scan_startups` 返回值全部相等，三次中位数：447MB 目标 16.252→2.112 s、220MB 基线 7.658→1.021 s。约 7.5–7.7 倍仅为完整启动定位器，不包含详细解析、取证和报告。测量在 `outputs/native-startup-sieve-20261013/measurement.json`，未清空 OS 文件缓存。
- 此次另用真正的“一份目标+一份基线”运行完整启动对比（不是前面的两份独立目标启动）。同源参考 DLL 376.468 s；v16 318.925 s；v17 265.332 s。参考与两版完整结果 JSON 全部相等，包括基线归属、双侧证据、差异结论及原首条根因。参考在 `outputs/native-startup-kernels-final-20261013/reference/30695fed577944d4a3183eef26e3d8fc`，v17 在 `outputs/native-startup-kernels-v17-20261013/candidate/bafd452c31f54dacb160db1076435f30`。约 30% 是本机完整任务测量，控制有短测试/编译干扰，不能将 v16→v17 的全部差值仅归因于筛选器，更不能承诺生产吞吐。
- v17 进程树采样峰值约 4.48GB，仍未做内存限流。长工作区路径触发既有 Windows `trace_cache` 清理的 `WinError 3 / cleanup_pending`，没有影响报告完成，也没有宣称过程数据已全部清除；未为本轮内核改造修改清理策略或删除原输入。
- v17 的新增自动机/启动/打包组合 29 passed，补充并发测试后的状态/祖先/序列/频率/启动配对组合 58 passed；常规查询组合 64 passed（均有重叠，不相加）。C++17 Clang `-O3 -Wall -Wextra -Werror` 构建成功，doctor 确认 18 项计算能力。最终库是 `build/perfsage_vnext-speed-v17-20261013.dll`；源码包、wheel 源文件表、CMake、构建入口与安装路径测试同步加入通用筛选模块。默认旧库和运行服务仍未覆盖或重启。
- 最终官方适配、解码复用、全部新增计算模块及打包组合 85 passed；北京时间约 05:40 完成本轮高频计算内核交付，未用满 4 小时期限。没有声称已解决此前记录的冻结 digest、六项旧启动回归和 Windows 长路径清理问题；这些边界与性能迁移分开记录。

### 2026-10-13：根因决策、统计投影与整包领域内核

#### 分层和契约

- 前端负责上传/选择、提交业务参数、展示进度和结果，不解析大型 Trace，也不判定根因。Python 应用层负责接入、用例/操作与时间范围准备、身份编码、并发/预算/取消/恢复、结果发布。C++ 领域内核负责事实计算、根因决策和统计；报告展示适配只恢复标签和证据引用，不重新选择根因。
- `native/analysis_core.h` 定义带 ABI 版本的输入包和整体结果包；`analysis_core.cpp` 是领域组合入口，复用独占负载、频率反事实和决策模块，不复制数值算法。`analysis/core.py` 仅规范字段、编码字符串/身份、构建只读连续列、同步调用和恢复展示字段。内核不接收 CLI、HTTP、工作台容器或报告格式，不保留调用方指针，不维护可变策略单例。
- 完整输入的单位是已确定的一帧/窗口/启动调查范围及必要事实，不是一次将 4000 份 Trace 复制进内存。跨范围使用既有只读数值索引；每个范围的原函数/状态输入顺序、半开区间、标记排除、身份复用判断、基线映射、取证范围和既有预算保持不变。ABI 版本与解析缓存/调查版本分离，本次没有变更已有缓存身份或结论版本。
- `perfsage_analyze_function_scope` 一次接收该范围的完整函数列、调度区间、基线函数增量、策略参数；C++ 完成排除标记父链处理、直接孩子索引、独占 Running/wall、调用身份统计、稳定排序、贡献阈值和候选选择，整体返回统计与决策。不再在 Python 中反复打包“独占测量→分组→排序→选择”的中间表。
- `perfsage_analyze_running_scope` 将资源证据与函数范围组合为同一输入：C++ 先计算覆盖/供给反事实，按既有供给→中断→负载优先级选择，只在负载分支继续函数调查。Sleep 阻塞线程的供给比例标准同样保留；舍入保持 Python 的 ties-to-even。Python 恢复原中文原因、证据 ID 和输出字段，不改聚类用第一条根因。
- 数值层仍可独立使用：`perfsage_exclusive_projection` 融合独占测量和统计投影；旧后端缺少完整领域入口、存在超范围整数或旧缺失端点记录时，委托同一既有实现验证/回退，不静默截断、清零或改变语义。

#### 已迁移能力和验证边界

- `decision_projection.cpp` 承载调度状态 60%/80% 分支、主调查状态/正向增量选择、Running/Sleep/Runnable 优先顺序、函数贡献阈值、IO 分摊、补充结论影响排序、双帧原始状态调查计划和保守贡献预算，以及调用计数、调度切换和应用验证统计。Python 保留输入语义规范及中文呈现；无业务规则另起分支、无冻结夹具更新。
- 同源数值内核、仅省略新决策模块的 reference library 用于对照，不能用优先级语义不同的旧部署 DLL 作基准。v24 的 QQ 音乐和两份官方 Streamer `.sys` 全部 14 类分析/报告数据与此对照相等；真正的目标/基线启动对比完整结果 JSON 相等，不是仅摘要或两份独立启动。
- v24 的完整 QQ/SYS/启动耗时分别为 124.14/197.70/446.74 s，对照为 105.57/159.91/280.92 s，未证明整体加速。编译/其他验证同时运行存在干扰，但不能仅以噪声解释或隐藏变慢。小型调度统计的 ABI 打包亦比参考慢，后续应融合到状态输入包，不能把 C++ 语言本身作为收益证明。
- v26 整包函数接口在 QQ 保存的 24 组真实事实上交替 AB/BA 15 次测量，完整返回值相等；Running 函数决策中位数 0.08942→0.05734 s，约 36% 是该局部路径含打包/投影的改善。完整 QQ 任务 121.30 s、14 类输出相等，仍未比 reference 105.57 s 更快；不能外推生产 2000vs2000 吞吐。
- v27 加入完整 Running 资源/函数组合后，同样的 24 组保存事实完整 Running 决策中位数 0.10466→0.07495 s，约 28%；函数决策 0.08865→0.05669 s。该测量排除解析、范围查询、报告发布，不等于完整任务收益。结果在 `outputs/native-core-micro-v27-20261013/measurement.json`。
- 最终 v28 的 AB/BA 15 次局部测量：完整 Running 0.11862→0.08227 s、函数决策 0.11994→0.07712 s、独占投影 0.11386→0.10374 s，完整返回值相等；小型调度统计 0.00491→0.01109 s，仍更慢。全部数字保留，不仅记录有利项。结果在 `outputs/native-core-micro-v28-20261013/measurement.json`。
- v27 QQ 整任务 151.93 s、v28 官方 `.sys` 整任务 192.36 s，均为 14 类分析/报告投影全部相等；仍未证明全任务提速。SYS 的两份输入均记录 `extractor_backend=official_trace_streamer`，没有依赖已解析缓存假装执行官方解析。
- v28 真正的目标/基线启动对比完成，完整结果 JSON 的所有字段与同源 reference 相等（类型也检查，无排除字段），耗时 370.82 s，对照 280.92 s，仍未证明整体提速。进程树采样峰值约 4.51 GB；既有 Windows 长路径 `trace_cache` 清理仍为 `cleanup_pending / WinError 3`，不能宣称过程文件全清理。结果在 `outputs/native-core-startup-v28-20261013/2fa2c363e8d9435389b240f0a8f02a51`，未自动打开。
- 随机整包测试覆盖 200 个含重复身份、不完整调用、标记父链和 Unicode 名称的函数范围，300 个供给/中断/负载/阻塞线程判定范围；另检验空包、只读列、32 次并发读取、旧字段/超大整数回退。不会为迁移减少证据或修改阈值来获取速度。
- 仍未完整迁移：Sleep 等待/唤醒的递归事实调查、部分 D/IO/网络/GC 机制解释、启动汇总及部分报告统计。不能宣称整个 Python 层已经只剩胶水；迁移这些链路需要完整事实/依赖图协议和替代性测试，不能用把 Python 判断包在一个函数里的方式冒充 C++ 内核。
- CMake、源码/wheel 清单、安装路径探测、reference 构建和 doctor 同步纳入领域模块。测试均使用独立新 DLL，未覆盖已加载的默认旧 DLL、未重启工作台、未自动打开报告、未删除原始 Trace。
- 最终 v28 在 C++17/Clang `-O3 -Wall -Wextra -Werror` 下构建成功，doctor 35 项内核能力全部可用；相关决策/函数/双帧/状态/启动/优先级/打包组合最终 150 passed，含 ties-to-even、重叠频率源顺序及非法包列形状校验。不覆盖此前记录的六项旧冻结回归和 Windows 长路径清理问题。
### 2026-10-13 systemd 更新集成 C++ 编译

- 用户要求一条 update 命令完成编译、备份和重启。共用 Linux 更新入口在活动任务检查、停服、完整备份、依赖准备后调用 perfsage.vnext.build_native；无需新增配置、无需单独执行源码包装脚本。每次更新均重建当前原生源码，不修改分析规则或缓存版本。
- 新库先编译到项目内 runtime/build/updates 的本次目录，在独立 Python 进程检查动态加载，成功后原子替换 build/libperfsage_vnext.so。已有库先保留为更新目录中的 .before 副本；新建 build 目录及库具有服务账号可读取权限。编译、产物缺失或加载失败均不进入服务启动，保留旧库、日志和数据备份；后端健康失败仍停止服务。
- 更新、Linux 部署及源码运行回归 45 passed，覆盖执行顺序、编译失败、产物缺失、加载失败、旧库保留、依赖不变仍编译、活动任务保护和健康检查失败。测试模拟编译及 systemd 命令；当前 Windows 环境未验证 Linux 实际编译/动态链接/systemd 启停，现场验证待完成。未重启当前服务、未修改私人配置或冻结基线。

### 2026-10-13：安卓／卓易通联合帧调查范围

- 本次为有意的业务变化，不是要求冻结结论不变的结构迁移。普通帧、雷达、Fence 窗口及双帧取证共用 `analysis/frame_scope.py`，用同进程、完全相同帧号关联 doFrame 和 DrawFrame；缺失或存在歧义时不按时间邻近猜测关联。鸿蒙 RS 不套用应用 RenderThread 模型。
- 主线程保留整个请求窗口，包括 doFrame 前的任务；RenderThread 只取关联 DrawFrame 与窗口的交集。五类状态采用累计线程时间而非墙钟时间，调用栈按各自线程调度测量后汇总。仅扣除唤醒图直接证明的主线程等待对应 RenderThread 的 Sleep 区间，保留渲染线程自身等待及上游调查。独立阻塞按影响选择，避免主线程 20ms 等待遮蔽渲染线程 50ms 等待。
- Binder transaction 的展示调用者取有效父节点，原始 transaction 证据另存。Sleep 调查的起始等待线程、优先级资源上下文、证据标记和报告箭头同步为实际参与线程，避免 RenderThread 等主线程时被误判循环。函数身份和分段身份使用可持久化标量，缓存 JSON 回读后仍可遍历调用树。
- 多线程范围复用现有逐线程原生独占负载计算，不向单调度轴 ABI 塞入混合线程事实；不复制大型 Trace。设备频率保留原始窗口事实，不按线程重复累加。查询缓存版本升至 23、调查版本升至 38。报告明确标注主线程＋渲染线程累计时间；未合并范围展示保持不变。
- 卓易通真实 comm 包名后缀 `.ugc.aweme.lite` 的单个前导点被接受；双前导点、android.anim、Lynx_TASM 和 Animator-Render 仍不作为应用身份。该修复允许真实 Fence 样本进入既有应用候选路径，不放宽为任意线程名。
- QQ 音乐目标／基线完整任务生成 `outputs/android-joint-frame-v3-20261013/20261013-103117-a36b756f/codrax-report.html`：仍为 12 个目标丢帧、5 个匹配帧，10 个目标帧具备联合范围；完整耗时 181.44s，未证明提速。结论因纳入 RenderThread 原始事实有意变化，例如 154049514 定位 Texture upload，而不是把内部渲染等待作为外部阻塞。
- 原始 `donghu.ftrace`、`donghu_tieba_frame.ftrace` 只读验证完成，包含真实 Fence 入口，各产生 1 个联合候选，未再生成独立 RenderThread 候选。验证文件 `outputs/android-joint-frame-validation-20261013/real-traces-final.json` 检查累计状态、等待扣除、前帧任务、函数线程身份和 JSON 回读。部分输入本身不完整，未宣称所有根因可确认。
- 新增联合范围测试 14 passed；最终相关查询、双帧、函数、状态、启动等待、身份和打包组合 153 passed / 53.89s（集合有重叠，不相加）。另有三项旧 Fence 合成测试使用 main/app 而非包名身份，在进入联合查询前被既有应用过滤拒绝；未为通过测试重写冻结基线或放宽该身份契约。未重启服务、自动打开报告或删除原始 Trace。

### 2026-10-13：注册式内核上下文第一阶段（未完成全调查迁移）

- `native/trace_engine.{h,cpp}` 接收一次编码的函数身份和调度列，拥有只读数字缓冲区；构造块级区间索引和分状态累计轴。一次查询完成函数选择、半开区间裁剪、五状态测量、Running 区间及下游函数决策列。不接收工作台、CLI 或报告对象，不改变检测阈值、证据预算、调度顺序和缓存版本。
- 所有共用查询入口通过 `FactQueryIndex` 按不可变事实代、线程和源对象身份延迟注册；紧凑窗口水化产生新事实代时建立新上下文，不把整份巨型 Trace 无条件加载。状态验证仍复用 `StateDurationOperator`，退出态仍不计入五状态。Python oracle、旧 DLL、超范围整数及窄替代查询实现沿用原路径。
- 函数名称和节点身份不再每个范围重新编码。查询结果携带只读连续列；同进程的函数/Running 决策直接借用，不再从字典重建整个输入。名称字典只投影当前范围的实际名称，避免每帧遍历整份 Trace 的名称。原始行顺序、重复窗、空窗、子纳秒边界、匿名调用的裁剪后身份及 source ID 顺序保持原约定。
- 原生查询结果具有独立缓冲区所有者，数组切片/临时查询表达式仍保持存活；不会返回悬垂 ctypes 指针。上下文支持并发只读，输出互相独立；对象回收释放句柄。多进程和 JSON 边界退回普通事实列表，不传送原生句柄或复制整个注册代。因此跨进程后的决策仍可能重新打包，这个边界尚未解决，不能宣称一帧完整调查只有一次调用。
- `PerfsageFunctionScope` ABI 2 支持每个函数和调度区间所属线程，C++ 组合既有独占测量与选择内核，汇总后统一排序和选择；旧 ABI 1 保持支持。主线程＋RenderThread 不再因为单调度轴协议而必须由 Python 汇总。合成随机测试同时检查重复节点身份、跨线程交错输入及 source ID 顺序。
- 新增 C++ 模块同步进入构建脚本、CMake、源码/wheel 清单、安装目录探测和 doctor。最终测试库为 `build/perfsage-trace-context-v31-20261013.dll`，未覆盖运行服务正在使用的默认库。
- v31 同源 QQ 音乐完整对比：reference `outputs/trace-context-current-reference-20261013` 146.9894s，candidate `outputs/trace-context-qqmusic-v31-20261013` 143.4203s；都是 24 findings、12 个目标丢帧、5 个匹配，七类结论/统计和七类报告投影全部相等。进程树峰值约 916MB 和 917MB。单次先后测量、OS 缓存未清空，约 2.4% 差幅不足以证明稳定整体收益，未外推生产吞吐。
- 两份卓易通真实样本的全部查询事实相等。v31 东湖暖查询/Running 排名中位数 1.085→0.715s；贴吧 0.139→0.162s 反而更慢，且与整任务/编译等活动存在干扰。此前 v29/v30 局部测量也有快有慢，均保留在独立输出目录，不选择有利数字替代完整任务测量。
- 保存的真实联合帧事实独立微测量暴露另一瓶颈：跨边界退回字典后，v31完整 Running 0.160→0.334s、函数决策 0.141→0.260s，较原有低层计算组合更慢；结果全部相等。此次注册式底座尚不能消除此路径的重打包成本。后续必须保持列式事实贯穿取证/决策，并迁移等待链和机制调查控制，而不是继续扩大细粒度 ABI 数量。
- 中间 v29 全任务根因/统计一致、帧报告投影与早期旧展示基线不同；改用相同当前代码的 v28 reference 后 v31 全部报告投影一致。v30 开发中任务未完整结束，目录和日志保留，不作为成功测量。不会重新生成冻结基线掩盖失败。
- 未迁移完毕：Sleep/唤醒链递归、D/IO/网络等机制的部分事实组织和解释、双帧调查推进、启动汇总及部分投影。注册式接口是真实底座，但不是完整 C++ 分析引擎。最终相关组合 171 passed / 34.60s，含匿名调用窗口身份补充测试；未重启服务、自动打开报告、删除原输入或私人配置。
### 2026-10-13 更新备份进度及压缩耗时

- 定位 update 原先每次 --full 备份托管 projects/e 数据，ZIP_DEFLATED 压缩且无过程输出。保留范围、停服锁、SQLite 一致快照、容量限制、SHA-256 校验和异常清理，更新入口改用 ZIP_STORED；普通 backup 仍默认压缩。未改为元数据备份，完整读写成本仍存在，不承诺目录扫描级耗时；不压缩 ZIP 需要更多磁盘空间。
- 存储备份提供窄进度事件回调，CLI 的 BackupProgress 负责每秒节流及 flush；update 的既有流式日志同步显示等待锁、快照页数、扫描文件数和写入字节/总字节、百分比、文件数与 MiB/s。扫描期不虚构总量；单文件内按块报告，结束输出完整统计。ZIP 写入启用 ZIP64，支持容量约束内的大文件，恢复接口及旧 ZIP 兼容。
- 定向回归 36 passed，覆盖压缩/不压缩完整恢复、进度字节单调、单文件块进度、完成消息、节流、回调异常残留清理及锁释放、CLI 参数和 update 参数传递，包含原 WAL 快照与校验拒绝测试。
- Windows 本地 16 MiB 合成对照：随机内容压缩 1.676s、不压缩 0.241s，包体约 16.0/16.2 MiB；高度重复内容压缩 0.572s、不压缩 0.291s，包体约 35 KiB/16.2 MiB。一次顺序测量、未清冷缓存，含小型数据库快照；不外推 Linux 大文件吞吐。产物 outputs/update-backup-20261013/results.json。未重启服务或读取真实 Trace，Linux 现场性能待验收。

### 2026-10-13：列式工作进程传输及原生等待／双帧调查推进

- `analysis/columns.py` 定义窄的不可变 ScopeColumns，传输当前范围的连续数值列、名称和证据身份，不传输 ctypes 句柄、CDLL 或整份注册代。FunctionRows 的 pickle 保留这些列；接收端核心借用列而不再次编码函数树和调度区间。联合帧及阻塞线程多区间组合保留各参与线程的树、调用身份、稳定来源顺序和调度轴。JSON 持久化边界仍走既有事实规范路径，并非所有边界都已零复制。
- `trace_engine.cpp` 注册只读唤醒图，拥有有界 BFS、最新根事件选择、节点去重、深度／节点预算、截断和恢复 frontier；共享已注册线程状态轴，返回原始 source line 和观察关系，不将唤醒观察冒充确定因果。C++ 同时完成上游独占等待责任区间扣除、排序及最长／最新调查区间选择。v38 增加块级最大结束时间树，避免每次查询扫描窗口前全部历史唤醒；跨窗长等待、半开边界与原始事件顺序保持不变。
- `analysis_core.cpp` 接收双帧原始状态，不读取两份既成结论：PairSession 拥有覆盖／身份／劣化门禁、状态增量分支顺序、候选贡献封顶、剩余解释预算和稳定影响排序，保持现有保守决策口径。Sleep 调查的 Java 优先级、联合范围微小 Java 等待规则、循环／深度门禁、阻塞线程优先级诊断及时间叶子／Binder 父节点选择迁入原生模块；D caller 过滤、区间合并与排序也迁入。领域结果只由 Python 恢复中文标签、身份和证据引用。
- 重用已完成的 nested 阻塞线程查询，删除再次扫描函数和重复测量同一阻塞区间的逻辑；函数统计复用同一列式范围，不为新入口另写根因规则。未更改第一条根因、预算、取消／恢复、分析缓存版本或冻结输出夹具。
- 局部真实数据验证发现 ABI 2 打包循环覆盖名称数量，错误的 name_count 导致原生调用被拒绝后回退；已改为独立 expected_count，并加入实际原生返回非空和 native_selection 断言，防止仅输出一致性掩盖未执行内核。不能断言该错误解释了全部此前变慢。
- QQ 音乐 v37 修复后的完整对比 `outputs/investigation-qqmusic-v37-final-20261013` 耗时 137.4043s；冻结 v31 为 143.4203s。24 findings、12 个目标丢帧、5 个匹配不变，七类分析数据及七类报告投影全部相等。单次顺序测量约 4.2% 差幅，不证明稳定整体加速。中间 v33 142.919s、v37 修复前 169.7697s 也保留，均为 14 类投影相等；不只记录有利结果。
- v38 最终完整 QQ 对比 `outputs/investigation-qqmusic-v38-final-20261013/20261013-122858-15ccedcf` 为 118.5842s、进程树采样峰值 916672512 bytes；24 findings／12 个目标丢帧／5 个匹配及全部 14 类投影与冻结 v31 相等。相对 v31 此次约 17.3% 缩短，但 OS 缓存未清空，不能将整任务差幅全部归因于唤醒索引，也不能外推生产吞吐。原始东湖、贴吧真实 Fence 入口 v38 复验分别 3.279／1.566s，累计状态、主→渲染等待扣除、帧前任务、JSON 回读根因全部通过；每份 1 个联合窗口候选。原样本存在 308／22 个数据质量问题，待确认根因没有被伪装成已确认。验证产物 `outputs/investigation-donghu-v38-final-20261013/verification.json`。
- 真实东湖／贴吧范围 AB/BA 15 次的 pickle 往返＋函数原生决策中位数，普通字典重打包→保留列式分别为 0.0231362→0.016364s、0.0006915→0.0004353s，完整局部结果相等，约 29%／37% 改善，不含解析、事实查询或报告。传输包分别 137483→224468 bytes、4754→7767 bytes，增加约 63%，尚非共享内存方案。尝试剔除重复字典字段的紧凑 pickle 反而变慢（0.02033→0.02493s、0.0006305→0.0007889s），已撤回，实验记录保留在独立目录。
- v38 最终扩展组合 200 passed、1 failed / 32.10s。失败为既有 `state_decision_refactor_golden` 的 sleep/function_dependency：新库、禁用新 Sleep 内核的 Python oracle 和旧 v31 库均得到同一摘要 a819f485…，不同于早期冻结 b6b17083…；非本次迁移差异，未重新生成冻结基线。参考路径 Running union 测试修正为同时禁用新融合及旧数值入口，不改变预期值。
- 未完成的边界明确保留：Python 仍有 Sleep 递归事实请求和调查串接、具体双帧机制候选取证、部分 Java／GC／网络机制与补充根因决策；尚不是一次原生调用接管全帧、Python 仅剩业务胶水。旧库、超范围或不支持事实保持原有回退。构建模块、doctor 能力检查同步；未重启服务、自动打开报告或删除原始 Trace。

### 2026-10-13：极低函数覆盖的 Running 机制线索

- 修复对象是已测量的长 Running，但函数点位只能解释极小部分的情况，尤其是 Sleep 上游阻塞线程。函数名不能证明未打点区间的任务、内核态占比或 GPU 执行时长；native 并不等于内核态，MediaCodec 调用也可能发送消息后等待另一个线程。因此不是把短点位提升为高负载根因，而是附加有证据出处的调查线索。
- 共享 `_select_running_function` 在原最小贡献判定失败后调用 `perfsage_sparse_running_clue`。C++ 计算全部有效独占函数组 Running 的覆盖率，要求绝对 Running 不小于 1ms、覆盖为正且不超过 1%、原贡献仍未达到原最小阈值。高覆盖率、零覆盖、没有候选、零正向增量和超范围输入不进入新归因。双帧的覆盖分母使用目标绝对 Running，不错误使用 Running 增量。
- 原生符号表采用大小写不敏感的标识符边界或明确 API 家族前缀，不采用通用 gpu/native/decode 字符串。覆盖五类：MediaCodec／ACodec／CCodec／OMX 和 OH 音视频编解码 API；EGL／OpenGL ES／Vulkan、纹理上传与硬件位图上传；Surface／图形缓冲区／AHardwareBuffer／OH NativeWindow；BitmapFactory／SkCodec／图像解码；AudioTrack／AudioRecord／AudioMixer／AAudio／OH 音频 API。类和 API 符号只是可能出现在点位中的别名，不声称每个 API 都默认打点，更不声称穷尽厂商闭源驱动。
- 官方来源核对：[AOSP MediaCodec.cpp](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android16-release/media/libstagefright/MediaCodec.cpp) 的 ScopedTrace 及 PostAndAwaitResponse；[AOSP Surface.cpp](https://android.googlesource.com/platform/frameworks/native/+/4f9c275b3f43c4f683b4778b3d3c5464d3dad9a0/libs/gui/Surface.cpp) 的缓冲区入口；[HardwareBitmapUploader](https://android.googlesource.com/platform/frameworks/base/+/95caffc87354/libs/hwui/HardwareBitmapUploader.cpp) 的 EGL／Vulkan 上传；[Skia texture upload](https://skia.googlesource.com/skia/+/569f07c1f51a93a2507dbaf635a1d1a448845f22%5E%21/)；[OpenHarmony 视频解码 API](https://github.com/openharmony/docs/blob/master/en/application-dev/reference/apis-avcodec-kit/capi-native-avcodec-videodecoder-h.md)；[Vulkan vkQueueSubmit](https://docs.vulkan.org/refpages/latest/refpages/source/vkQueueSubmit.html) 的 CPU 提交与设备队列执行区分。没有仅凭这些接口名判定硬件编解码、驱动忙等或 GPU 负载。
- `running_clue` 包含原始 marker、source_ids、调用次数、点位 Running、全部覆盖率、总 Running 和未解释 Running。status=candidate、causal_claim=false、impact_duration_ns=null；不计入双帧解释预算、不产生确定性优化收益。上游 Sleep 的诊断及报告证据正文显示此线索，第一条根因名称、顺序和统计口径保留；没有匹配时完整旧输出保持不变。
- Python 仅提供窄的字段编码和中文呈现，符号识别及覆盖门禁在 C++。旧 DLL 没有该能力时保留原有不足证据结论；doctor 增加能力检查。此次是有意的解释输出变化，调查缓存版本升至 39，未改解析缓存版本或重新生成冻结输出。定向 96 passed / 14.45s，含家族识别、边界误匹配、1% 阈值、未量化线索、Sleep 递归传递及双帧不虚构解释量。
- 真实 QQ 音乐完整对比 `outputs/sparse-running-qqmusic-v40-20261013/20261013-123958-89d8a63c` 完成：24 findings、12 个目标丢帧、5 个匹配，七类分析及七类报告投影与 v38 全部相等。该样本没有触发新低覆盖线索，不能代替现场长 Running／短 native 点位的正例验证；正例来自明确的合成阻塞链。此轮完整耗时 169.9296s、进程树采样峰值 916312064 bytes，较 v38 118.5842s 更慢，未证明整体提速。新增分支只在旧最小贡献判定失败时调用，不据此否认整任务差幅，现场仍需验证机制线索与实际负载的一致性。
- 最终组合 149 passed / 40.19s，覆盖本分支、C++ 双帧／等待链／Sleep 选择、上游递归、启动等待及配对、联合帧、独占函数覆盖、状态选择和打包。未重启服务或覆盖运行服务正在使用的默认 DLL，最终验证库为 `build/perfsage-running-clues-v40-20261013.dll`。

### 2026-10-13：机制工作线程的进程业务上下文

- Binder、HwBinder、Vendor Binder、OS IPC／RPC、FFRT、libuv、通用线程池／任务执行器及内核工作线程的 comm 只说明执行机制，不等于业务身份。`perfsage_thread_business` 在 C++ 内核区分线程角色和进程级服务范围；Python 负责输入归属准备、字符串编码及中文呈现，不调用 LLM 猜测进程或具体事务。保留原始线程名、TID、PID 和现有根因名称，不影响线程匹配、累计调度时间、贡献排序或根因聚类。
- 进程名映射仅提供上下文：media.codec／media.swcodec／编解码 HAL、render_service／SurfaceFlinger、audio_server／audioserver、相机、多媒体、foundation、system_server、appspawn／zygote、samgr／服务管理、访问权限及 HDF。未知进程仍显示原始进程名；不从 foundation 强推具体 Ability／Overlay 服务，也不从应用包名猜正在执行的业务。内核工作线程不套用用户态服务身份。业务上下文 causal_claim=false，不能增加双帧解释时长。
- 官方 SQLite 适配此前只保留 process.pid，现读取可选 process.name；旧模式无 name 列依然可用。进程名保留到 discovery 和有界水化，冲突名称不退回最后一条主线程 comm。文本 ftrace 使用明确的窗口 marker process_id 或唯一记录的 TID→PID，再取 PID 对应主线程 comm。禁止从 Binder 名称中的数字拼接身份。同 TID 多 ipid、多生命周期、跨区间不同进程均不能强行归并业务；由全局 PID 表兜底的 marker 会标记来源，不能冒充区间内的明确身份来消除歧义。
- 共用查询将元数据传到上游等待递归、Running 根因、联合帧分线程事实和启动调查。Sleep 诊断及证据正文显示“原线程名属于进程 X（机制角色，服务范围上下文）”，提醒具体请求／任务需结合调用栈。仅对已选中的前 20 个 CPU／Runnable 竞争线程补充相同上下文，不新增全 Trace 扫描、无新调度规则、不更改竞争贡献或排名；同一结果内按 TID 复用分类。
- 来源边界：[AOSP Binder ProcessState](https://android.googlesource.com/platform/frameworks/native/+/refs/heads/main/libs/binder/ProcessState.cpp)、[HwBinder ProcessState](https://android.googlesource.com/platform/system/libhwbinder.git/+/df7f40d43c85b342b9bed680a43c2acdd631aefb/ProcessState.cpp) 的线程池角色；[OpenHarmony FFRT 官方指南](https://github.com/openharmony/docs/blob/master/en/application-dev/ffrt/ffrt-development-guideline.md) 的任务／线程区别；OS_IPC 和部分工作池名称另由仓库已有真实 Trace 验证。文档语义用于角色识别，分析窗口的 PID／进程名事实才用于关联，不能因为机制相同就认定业务相同。
- 有意新增元数据与证据说明，查询版本升至 24、调查版本升至 40，解析缓存不变、冻结夹具不重新生成。doctor 增加能力检查，最终库 `build/perfsage-thread-business-v42-20261013.dll`；旧库不支持时保留原路径。首轮 188 passed / 18.09s，补充竞争线程上下文后的组合 168 passed / 22.07s（集合有重叠），覆盖角色、进程表可选列、精确身份优先、歧义、区间归属冲突、原始线程名与根因保留、CPU 贡献不变、启动等待和双帧路径。
- 原始东湖样本确实找到 OS_IPC_14_45174→PID 1864→render_service，可投影图形合成／渲染服务上下文；样本中多数缺少主线程名称或归属的机制线程仍为未确认，未根据 Binder／IPC 名称猜业务。真实 Fence 联合帧复验东湖 3.561s、贴吧 1.741s；状态统计、内部等待扣除、JSON 回读及原根因名称保持通过，各 1 个联合候选。产物 `outputs/thread-business-v42-20261013/verification.json`，原始质量缺口保留，未声称本次是完整任务性能测量。未重启服务、打开报告或删除原始 Trace。
- 对可显示的解释进一步核对：业务上下文追加到共享根因 reason，因此普通帧详情、启动详情及双帧证据能显示，而不是仅新增内部字段。角色／服务分类按已准备的名称、PID、状态和来源在事实代内缓存，LRU 上限 4096；加窄锁保证并发读取及淘汰安全，返回独立小字典，跨进程恢复时不保留缓存或锁。窗口归属仍每次重新准备，不把某次窗口的 PID 决策当作永久线程身份。缓存／正文扩展后的组合 176 passed / 30.48s，另补充 32 次并发、容量上限及 pickle 重建测试。
### 2026-10-13 按控制台及 Trace vNext 范围退役旧链路

- 用户明确当前仅使用控制台、run_trace_vnext，不再保留其他旧产品场景。基于入口静态依赖闭包、懒导入、维护工具引用及已有未提交源码保护，删除 57 个旧生产模块，覆盖旧 IssueCard API/提案工作流、内部逐帧计划、Provider v2 用例编排及专属验收；不按名称删除现行 ProviderSession、共用规则、结果恢复或报告兼容层。已有未提交的 case_batch_report/scoped_preview 改造及必要依赖保留。
- 删除 4 个旧脚本、2 个演示和 44 个专属测试文件，共 107 个文件。混合测试仅移除调用已退役功能的用例，保留研究策略、ProviderSession、启动、范围聚合等现行行为验证。现行共享根因和冻结输出测试未移除；原生 frame_mechanisms 窄兼容入口保留用于一致性检查。不更新任何冻结基线。
- cli.py 从 298 行改为 14 行 vNext 转发，run.py/perfsage 别名只委托当前引擎，兼容显式 vnext 前缀，不再保留 IssueCard 等旧命令。去除旧 api 安装 extra，更新内部接入、vNext 使用及案例库历史说明。生产 Python 净减少 6,638 行；清理 build/lib 中 57 份退役模块的生成副本，避免旧打包缓存带回已删代码。没有停止服务、自动打开报告或清理真实数据。
- 全仓测试收集 3,582 项通过，无残留绝对导入。定向回归 249 passed、7 skipped、5 failed：原生安装源码夹具、共享分析入口身份、兼容 policy、重复规则定义检查和冻结摘要。将清理前的已删源码及原 CLI 恢复到 outputs 下的隔离副本（其余源码保持当时工作区状态），5 项相同失败全部复现，未靠更新基线或删除这些测试消除失败。这些结果针对本次验证时的工作区状态，其他并行改造后需重新核对。
- 原源目录 wheel 审计因目录扫描耗时主动终止该审计进程，改用仅含发布源码/资源的干净目录构建成功；没有停止分析或服务进程。wheel 检查无退役模块，隔离 --target 安装后控制台导入及无模型合成 ftrace 的 vNext run/报告生成成功（1 个有效输入、当前口径未识别异常，不代表根因正确性或真实数据验收）。Linux 部署未执行。
- 可复核产物：outputs/code-usage-20261013/cleanup-applied.json、collection-final.txt、regression-final.txt、before-cleanup-regression.txt、clean-wheel-build.txt、installed-smoke.txt 及 clean-wheels。当前目录含审计用隔离源码和合成产物，不作为生产配置。
### 2026-10-13 备份扫描后文件消失的竞态

- 用户指定 os.walk 发现文件后 stat 遇 FileNotFoundError 跳过。扫描范围验证仅允许由 FileNotFoundError 引起的路径消失继续；SQLite 文件的快照前检查、容量 stat、复制前 stat/open 缺失可跳过普通托管文件，不吞权限或其他 I/O 错误，必需 service.sqlite 快照缺失仍失败。
- 跳过项保存到 ZIP 清单 skipped 及进度事件，返回跳过数量；写入前消失的项从字节/文件总量中扣除，成员与清单一致。普通文件不新增扫描期重复 stat，进度计数用常量时间计数器，不逐块遍历目录清单。已写入成员之后的文件消失按 backup_input_changed 拒绝并删除不完整 ZIP，不用 continue 留下无清单成员。
- 合成竞态覆盖 os.walk 后消失、容量统计消失、复制前消失、open 前消失、复制后消失，以及权限错误和必需快照缺失；备份/恢复、进度及更新回归 40 passed。开始两项失败是竞态测试夹具重复 unlink 和触发时点过早，修正注入位置后通过，未修改已有输出基线。未重启服务或操作真实文件。
### 2026-10-13 更新备份保留结果及恢复数据

- 用户要求排除非结论且可重建的数据。update 自动调用 full + omit-completed-work；普通 backup --full 的完整范围与压缩默认保持不变，不新增前端或部署配置。选择策略依赖数据库快照中的任务/产物登记，只有全部所有者 completed、报告和结果落盘、有效 import.json 声明 cache_scope=run 时，按 result_retention 的既有工作目录/文件规则排除。
- 数据库、历史修订、报告、分析/结果 JSON、证据及原始上传文件保留。部分完成、失败、取消、待恢复、同 engine_run_id 的未完成所有者、旧共享缓存和未知/缺失/坏元数据保守保留。登记为资产或产物的缓存内容及其数据库/sidecar 家族也保留。不根据目录名猜测整个工作区可删；过滤不删除实际源文件。部署 runtime/config 单独复制到受限更新目录 config.before，数据 restore 需与该配置副本配套。
- 扫描前剪枝可重建缓存目录及 SQLite .artifacts 家族，避免遍历、stat、读取或快照其中大量文件。保留排除根节点的路径别名校验；备份清单以 schema 1 的可选 policy/excluded 字段记录范围，旧恢复接口兼容。只对完成任务选择排除，不改变恢复检查点或分析输出、范围、缓存版本及模型预算。
- 备份选择、恢复、TOCTOU、进度及 update 测试 54 passed；CLI、源码运行及 Linux 部署编排回归 29 passed，共 83 passed。覆盖完成/部分/失败/取消/待恢复、共享/未知/缺结果、未发布产物的同引擎未完成任务、已登记缓存数据、SQLite blob 家族、普通完整备份兼容、目录不遍历且不读内容、路径校验及配置副本。当前仅 Windows 合成及命令模拟验证，Linux 实际耗时和大目录收益待现场验证；原始上传等保留数据仍需完整读写，未承诺所有备份几秒完成。未重启服务、未读取真实 Trace 或自动打开报告。
### 2026-10-13 更新备份不包含原始 Trace

- 用户明确原始 Trace 不需在 update 备份，更新不会修改它们。update 固定追加 omit-raw-traces，普通 backup --full 保持包含原始数据。选择优先按 assets.kind=trace 识别原始载荷（包含上传 ZIP/HTML/无标准后缀），未登记文件按常见 Trace 后缀及 gzip 变体识别；登记为报告证据或辅助数据的文件不因后缀被误排除。仅排除归档内容，不删除、移动或修改源文件。
- 备份保留结论、证据、部署配置副本和恢复数据；未完成任务的检查点与取证缓存继续保留，明确完成的可重建缓存继续剪枝。Trace 类型资产不再迫使已完成缓存整目录归档。数据库保留来源和原始登记，清单 policy/results_and_recovery_without_raw_traces、excluded/raw_trace_references 保存排除与原位置信息，包含被剪枝目录内的已登记 Trace 引用。
- 普通更新仍使用原项目中的原始数据。此更新备份不是携带 Trace 的完整灾备：恢复到新工作区不隐式重授权旧外部路径，未打包 Trace 按既有 restore 逻辑标为 unavailable，必要时数据集提示 restore_source_unavailable，重新接入输入后再续跑。HTML/分析/证据产物保留可用状态，不将缺失输入视为已恢复或正常。
- 备份选择/恢复、TOCTOU、进度、update 和 CLI 回归 63 passed；合成覆盖完成/部分/失败/取消、上传 Trace/ZIP/未登记 sys 不读取内容且源文件仍存在、辅助窗口表保留、检查点保留、恢复后缺输入标为不可用、缓存内 Trace 引用保留及 Trace 后缀的登记证据保留。普通完整备份的原数据恢复测试继续通过，未修改冻结基线。未重启服务、未操作真实 Trace；Linux 实际更新耗时待现场验证。
### 2026-10-13 备份字节容量改为目标磁盘空间

- 用户反馈排除原始 Trace 后仍 backup_capacity_exceeded，代码检查发现 8 GiB 字节上限与 100000 文件上限仍合并报错。移除备份和恢复的固定字节限制；备份按目标目录磁盘可用空间、待备份字节、ZIP/清单开销及 DEFLATE 小幅膨胀余量检查，恢复按成员解压大小与文件开销检查。未增加部署参数。
- 容量阶段显示预计所需 GiB、可用 GiB、文件数；真实空间不足分别报 backup_disk_space_insufficient/restore_disk_space_insufficient，附所需/可用数值与目标目录。已有 100000 文件和 32 MiB 清单的格式/复杂度保护保留，文件数报 backup_file_count_exceeded，不再与固定字节限制混淆。备份端核对清单大小，避免生成恢复端无法读取的清单；ZIP64、路径校验、重复成员拒绝、SHA-256 和 SQLite 完整性保留。
- 备份容量、选择、恢复、竞态、进度、update 和 CLI 68 passed。覆盖模拟可用磁盘允许 9 GiB 预算（不创建真实 9 GiB 文件）、实际不足数字/目标提示、写入前不生成残留、恢复按解压大小检查及临时目录清理、文件数超限独立报错；其余普通/选择备份及恢复行为继续通过。未访问部署 Linux 或真实工作区，因此未判定现场究竟触发字节还是文件数；新诊断给出明确区分。未重启服务、未修改冻结输出基线。

### 2026-10-13 数据接入删除与输入生命周期

- 前端“数据接入”增加已接入数据列表、来源/状态/错误提示、加载更多、删除确认及重试/继续删除。所有登录用户沿用 dataset.write，不新增角色限制。上传（含 Excel、ZIP 与已登记解压成员）、共享来源与版本来源通过同一 DELETE datasets 接口；共享源文件不删除，平台只清理独占的项目内输入/辅助数据，仍被其他数据或报告引用的物理文件保留。
- 数据与资产登记保留删除状态和 available=0，任务、结果、报告及证据登记不删除。活动任务、进程或引擎租约拒绝删除；提交、准备重试、续跑和重跑检查删除状态，公开动作不再提供续跑/重跑。版本清理避让主动删除，成功后释放容量。持久删除计划支持失败/崩溃重试，失败残留仍计入项目容量。路径/符号链接/引擎租约检查与任务删除共用，删除历史任务不复活已删除数据。未修改分析语义或冻结基线。
- Windows Python 3.8，PYTHONPATH=src;tests;deploy/workbench-linux；命令 outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_dataset_deletion.py tests/test_workbench_job_deletion.py tests/test_workbench_web.py -q：33 passed。容量失败保留计费专项复跑 1 passed。Node 24 的 tests/workbench_web_behavior.cjs 验证前端取消/确认删除、三种来源、重试入口、选择清理；不是浏览器布局验收。
- 扩展 app/inputs/version_lifecycle/web/任务删除首轮 152 passed、1 skipped。两个新增测试错误（响应字段断言、结果复用造成夹具冲突）修复后在上述 33 项中通过。既有 test_expanded_quota_is_released_only_after_cleanup_finishes 仍失败：独立进程重新加载 git HEAD 的 inputs/version_lifecycle 后同样复现，属于原有 cleanup_pending 容量口径，未修改预期掩盖。新增 deleting/deletion_failed 容量测试通过。Linux 现场目录权限/文件清理及浏览器视觉待真实部署验证；未重启服务、未操作真实 Trace。
### 2026-10-13 版本路径下载 HTTP 可重试性

- version_path_downloads.download_path 将 HTTPError 的 429/500/502/503/504 映射为 retryable=True；其余 HTTP 状态保持 False。401/403 的 authentication_failed、404 的 object_unavailable 和现有对外 HTTP 503 映射保留，网络/超时错误的原可重试标记不变。不新增自动重试循环。version_downloads 中异常继续原样上抛（仅既有操作文件 404 作缺失处理）。
- Python 3.8，PYTHONPATH=src;tests;deploy/workbench-linux；outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_version_paths.py -q：28 passed。覆盖上述五种可重试状态及 302/400/401/403/404/501 不可重试边界，现有版本路径下载、辅助文件缺失、截断、冻结配置、路径隔离回归通过。未访问真实内部服务、未重启部署服务。
### 2026-10-13 Trace HTTP/HTTPS 下载链接接入

- 数据接入新增“下载链接”表单：每行一个 HTTP/HTTPS Trace/ZIP 直链、目标/基线选择、单链接可选文件名；后台 prepare 任务下载后使用现有 ZIP/格式/元数据准备，成功后在新建分析选择。注册与查询返回文件名，不公开 URL 签名参数。重复提交键返回原任务；失败响应重试时前端复用同一键。任务管理显示当前文件与已下载 MiB。
- link_inputs 负责来源校验和物化；app 只登记与排队，worker 在组合点调用。version_path_downloads 提取共用 download_url，旧 download_path 继续委托共用下载器；UploadSink.finish 新增可选 dataset_context，沿用任务 attempt/取消栅栏并原子发布 sources/资产/完成映射，保留 version_context 与普通上传兼容接口。恢复校验并复用已完成文件，只补缺失下载；失败/取消清理未发布 part，迟到结果不能写入新 attempt。HTTP 可重试分类、禁止跳转/代理、容量与文件数预算沿用。下载链接视托管输入，删除共用生命周期与临时清理，不动历史报告。
- 同步 common-commands 的 UI/API 示例，architecture-v1 契约、迁移组合点、uml-model.json 与 01-application 类图；生成器验证 87 元素/8 视图通过。目标设计不代表分布式能力已实现，未改变分析规则/取证范围/冻结输出。
- Python 3.8，PYTHONPATH=src;tests;deploy/workbench-linux：test_workbench_link_inputs.py 17 passed，覆盖真实合成 HTTP/ZIP、登记后才下载、签名查询参数、目标基线、幂等冲突、准备复用、第二个文件失败恢复、取消恢复、重定向拒绝、CSRF、非法 URL/后缀/重复链接、指定文件名、迟到结果与大小预算。版本路径/输入/数据删除/前端/架构扩展回归 135 passed、1 skipped（新增三项专项之后另在 17 项中通过）。Node 前端行为验证来源切换、提交失败重试键保持、用途传递和下载 MiB 展示。首次合成 .sys 使用了文本 ftrace 内容被原有格式规则拒绝，已改为真实文本格式的 .ftrace，未放宽生产格式规则。
- 未重启服务、未下载真实 Trace、未访问内部下载服务；Linux 实际链接、权限、带宽、大文件耗时与浏览器布局待真实部署验证。部署加载修改需按现有 update.py 更新后刷新页面。
- 收尾工作台 API 回归：tests/test_workbench_app.py 58 passed（129.95s），登录、CSRF、任务提交/恢复、共享访问与现有接口兼容继续通过；相关修改 git diff --check 通过。
### 2026-10-13 update 可跳过工作区数据备份

- 根入口与 Linux systemd update 增加 --no-backup，默认仍备份。选中后不调用 workspace backup、不创建新的 backups/备份临时目录、不扫描或快照工作区，也不删除旧备份；配置/服务文件/原生旧库的小型回退副本继续保留。跳过状态同时输出到终端与 update.log，成功提示不再宣称生成 ZIP。
- 未改变项目注册校验、活动任务三阶段检查、依赖安装、C++ 编译/加载验证、健康检查或失败停服。perform 增加默认 True 的可选 backup_enabled，原调用兼容；CLI 参数只在部署入口组合，未改变分析接口或冻结业务输出。README 与 common-commands 给出命令和范围。
- Python 3.8，PYTHONPATH=src;tests;deploy/workbench-linux，outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_update.py -q：31 passed。覆盖默认/跳过双模式的成功与备份/安装/编译/库加载/缺库/健康失败、活动与迟到任务保护、跳过 CLI 无目录/账户查询、根入口 help 和更新日志。git diff --check 通过。命令与服务操作通过合成 runner 验证，未在真实 Linux 上执行更新或重启服务。

### 2026-10-13 完成后自动回收派生解析数据

- 扩展共用 result_retention 的明确工作文件集合：紧凑索引、官方解析缓存、临时目录/part/tmp、SQLite sidecar/取证/租约文件；不再按任意 sqlite 前缀误删其他名称。校验相邻两层 catalog 的 run/window_task 完成与取消状态，窗口报告存在不代替 owner 完成；普通 Trace 任务最终清理修正为真实 e/<run_id> 路径。manifest 原始输入与登记资产/报告保护；结果、报告、输入清单、历史和必要身份记录保留。清理失败写 pending 回执并保留结论，可重试；已清完的回执不反复改写。
- 控制台执行 facade 增加可选 defer_retention=True，由最终 completed 状态且进程退出后的后台维护承担清理；默认 False 保持 CLI 兼容。避免引擎完成、控制台因准备输入错误仍为 partial 时提前释放恢复文件。partial/failed/cancelled/recovery_required/排队/运行状态及活动租约均保留。未改分析输出、规则优先级、预算或缓存版本常量，冻结引擎版本校验不绕过。
- result_cleanup_plan 提供只读、限定工作区的归属计划；result_cleanup 在独立线程约每 60 秒执行，不占分析 worker。旧共享缓存只在相关控制台与两层 catalog 全部消费者完成、结果存在、无未知运行、无资产/报告/manifest 源文件引用时回收；计划到执行间重新核对，服务/引擎写锁保护原子改名，递归删除在锁外进行。专属 tmp/result-retention 目录支持崩溃/权限失败后的重试。启动后也能回收旧已完成任务；未知目录保留，不删除上传/共享原始 Trace。
- 自动审批最初拒绝未验证的广域共享删除。改为只读归属计划并验证未完成引用/租约/结果缺失/注册资产等边界，37 passed、1 skipped 后重新提交限定范围与重新验证的实现，审批通过。未通过其他执行方式绕过拒绝；未发生真实数据删除。
- Python 3.8，PYTHONPATH=src;tests;deploy/workbench-linux：test_result_retention、test_workbench_result_cleanup、test_workbench_scheduler、test_window_task_protocol、test_workbench_backup_selection、test_result_store、test_startup_windows 共 136 passed、1 skipped（Windows 符号链接权限）；追加计划与锁内提交之间新任务到达保护，归属/并发/架构 44 passed。覆盖结果独立可读、索引清理、失败重试、原始源保护、共享未完成消费者、迟到引用、后台调度不阻塞、默认/宿主延后清理和既有备份语义。图册生成验证 87 元素/8 视图，git diff --check 通过。
- 扩展 Trace 协议回归出现 1 项合成长帧识别失败（metrics/findings 为空）；独立进程将本次 result_retention/window_tasks 换为 git HEAD 原实现后仍复现，证明不由本次清理引起，未修改断言或冻结基线消除失败。初轮扩展 124 passed/1 skipped/1 failed。其他并行未提交内核修改保留，未重启服务、未处理真实 Linux 工作区；现场权限、释放空间与规模耗时待部署验证。

### 2026-10-14 对话控制台命令与直接执行

- 新增 assistant_intents 独立承担自然语言命令识别、来源 tokenization、对象绑定与执行策略；assistant_actions 保持资源及字段契约，assistant.py 组合模型/内置回答，浏览器复用原分析提交和任务/数据/账号接口。类图以 module/value 表达组合边界，未增加包装类、服务定位器或新配置文件；根因决策、统计第一条、取证和缓存版本未改变。移除高置信度指令的二次确认属于本轮明确的控制台业务变化。
- 接通丢帧/时间窗/启动、附件与已接入数据、目录/版本/链接、目录/版本/既有数据的两侧对比，以及任务查看/取消/恢复/重跑/删除、报告下载/归档/加载、数据删除/版本释放、服务/账号/项目及当前对话整理。支持裸共享路径、登记物理路径、UNC、空格引号、无空格连接目录、裸数字/构建号/显式版本名、毫秒/秒区间、强度/用例/目标基线。不同产品和明确基线覆盖默认顺序；既有版本数据复用，不自动清理占用槽位。新来源“核心问题/原因”请求优先于旧报告问答。
- 高置信度由服务端的字段、元数据和指令语义决定，模型不能设置 execution / confidence。默认第一份目标、第二份基线；多份对比未明确基线继续确认必要信息。命名不唯一、否定/问题或对象不完整不自动执行；数字、用户名及数据 ID 保持 token 边界，中文账号不得部分匹配。密码仍在专用表单填写。沿用权限、allowed_actions、CSRF、幂等及冻结引擎约定，没有实际禁用账号、删除用户数据或调用内部版本服务来验证。
- 自动与确认路径共用提交栅栏，保留登录代际、发起会话、取消等待和提交互斥；准备完成才创建分析，跨会话切换不提交旧指令。历史恢复只还原文字/引用，不重放命令。消息从 256 扩为 4096 字符；版本/路径元数据有界，不读取 Trace，根物理路径只回显用户已经给出的登记前缀。未知格式采用 all，已知 ftrace/sys 默认安卓/鸿蒙；不保留上一次任务的历史选择。实际请求设置在对话中展示。
- 控制台 API 与相关扩展首轮 218 passed；新增来源分析优先级的 API/识别子集 142 passed；最终命令、原助手、流式、手册、架构及报告问答 184 passed。Node 真实 UI handler 检查通过，覆盖自动提交无确认弹窗、实际 POST、状态禁止/登录代际/跨会话不提交、版本 baseline 槽位及既有上传、发布、恢复和历史流程。报告问答的最小 SQL fixture 同步新增生产 request/path 字段，历史短编号与歧义断言保持不变；未改冻结分析基线。图册 93 元素/8 视图通过验证，手册 HTML 与 Markdown 摘要同步。
- 已重启空闲的本机源码服务，保持原 outputs/workbench-local/service 数据和 deployment 配置；健康检查成功，服务提供的 app.js 与工作区文件 SHA256 一致。不迁移数据、不部署、不自动打开报告。产品/版本解析使用合成提供方与 API/DOM doubles 验证，真实内部提供方的响应格式和目录权限仍由既有接入契约校验。

### 2026-10-14 启动耗时差异表突出主要片段

- 启动报表的 latency comparison 展示独立为投影函数：按本次净差异方向排序，默认最多三项主要增加（改善时为主要减少），过滤相对总差异不足 5% 的次要项；明显抵消项保留最大一项，其余原有超过 2 ms 的明细折叠。规则只作用于 HTML，不改变片段、根因、统计、取证或缓存版本，不新增配置。
- 原任务真实验证结果的首帧差异 152.036 ms，原展开 40 行，更新后 4 行重点和 36 行折叠；展示 bindApplication 等待 +102.93 ms、makeApplication IO +33.24 ms、draw 等待 +21.26 ms，以及主要减少 -66.41 ms。从现有 analysis.json 重渲染 report.html / codrax-report.html，前后 JSON SHA256 一致，无需重跑 Trace，不自动打开报告。
- 新增重点/抵消/改善方向/次要阈值/空表及不修改输入的展示行为测试。相关检查 77 passed、3 failed；失败均为已有 test_startup_summary 对 population problems 的预期，在独立进程执行 HEAD 原 startup_report 后仍然 3 failed、3 passed，未修改汇总规则、断言或冻结基线掩盖问题。其余启动分析、presentation、窗口和展示检查通过。

### 2026-10-14 启动任务 8072210f 内存失败修复

- 原两份上传 Trace 的启动任务在 startup_comparison 的优先级 timeline 查询中 MemoryError；任务历史峰值约 4 GB。首帧截止自动入口提前整源展开 scheduler/functions 及 startup 投影，旧原生库没有 point range ABI 时又生成第二份整组索引，导致事实与索引叠加。失败前已完成两份来源的扫描，页面的零次启动不是没有启动的证据。
- 首帧入口按同源全部启动的既有 resolver 窗口展开 scheduler/functions，保留跨界父调用与完整资源上下文；不改启动关联、第一条根因、预算或缓存版本。tuple timeline 参考路径复用前值索引，旧原生范围 ABI 缺失时扫描原记录，避免重复 owner 分组。Windows NumPy 的 uint32 行号与 int64 哨兵选择显式转换为 int64，修复真实大 Trace 验证时的整数溢出。契约与行为测试同步，类图关系未改变，冻结输出基线未重生成。
- Python 3.8 相关启动、窗口、对比、presentation、事实索引和 compact 测试 123 passed；Python 3.12 对应子集 67 passed。测试涵盖原始输入顺序、重复点、半开边界、旧 ABI/参考替换、不建重复索引、同源全部启动窗口及完整资源上下文。git diff --check 通过。
- 使用原任务上传的 trace.ftrace（220407962 字节，target）和 qqmusic_trace.ftrace（447222101 字节，baseline）、原两 worker 配置及最新默认 C++ 库，在隔离输出 runtime/build/startup-8072210f-verification 完整复测；仅关闭外部 Codrax/LLM 委派。最终 PASS，2 次启动、1 组配对、7 条 findings、0 errors；端到端 166.70 秒，采样峰值 RSS 2148499456 字节（约 2.00 GiB）。报告完成后现有保留策略回收派生缓存，原始上传未删除。没有伪造成功状态或恢复旧冻结任务。
- 空闲检查后重启原本机源码服务，保持 outputs/workbench-local/service 数据与现有 deployment 配置，健康检查成功；不迁移 runtime/data、不部署、不自动打开报告。原失败任务保留，使用当前代码的新任务可走修复路径。

### 2026-10-14 解析长时间无计数变化的定位

- 用户报告解析 11/17 后外层 target_jank_detection 心跳超过 1053 秒；本机没有对应活动任务，不能据此认定远端解析死锁或检测缺陷。确认原解析仅在 Future 返回后更新计数，外层计时也包含拷贝与解析。
- 并行池等待改为十秒有界轮询，等待时不虚增完成数；日志、events.jsonl、控制台进度显示本批已派发/待派发数量、等待最久的来源文件名及派发后耗时。外层增加具体步骤，检测增加单源计时，准入等待日志增加文件名。没有修改检测规则、冻结基线、内存准入或分块调度，不声称已消除远端慢任务。
- 新行为测试覆盖无结果心跳的真实计数、任务公开投影、后续补充派发和输出顺序；解析/准入/目标筛选/拷贝清理相关 24 passed，run pipeline 及新心跳测试 13 passed，JS 语法检查通过。额外控制台进度测试中的既有 ingestion 排队断言失败，涉及未修改的 Scheduler._queue；未为本次遥测更改该调度语义。

### 2026-10-14 Java 锁组跨路径去重

- 用户要求 lock_contention、android_monitor_wait 从 trace_markers 写入统一 lock_group，并在 append_explanations 按组保留一条。原先普通锁仅记录 kind/events，合并代码单独寻找第一条普通 Java 锁，跨路径及既有混合补充结论可能重复。
- 共用分类器按 java_lock_events / lock_group_key 写入单组标识；普通锁报告投影与帧机制产出同步接入。append_explanations 对既有补充与新增结论统一拆分、按组归并，移除已知组的专用普通锁分支。保留第一条根因名称、顺序和统计影响量，合并证据并保持幂等；不同组同路径 ID 不被误删。单组保留测量，多组不虚构各组影响量；明确内核锁不参与 Java 分组。
- 新增 11 项行为用例覆盖产出、报告投影、普通/Monitor/反复等待跨路径合并、既有重复组清理、不同组同 ID、混合拆分、原输入不可变及重复追加。相关锁、详情排序、原始证据去重、确定性解释、帧机制、调度状态测试共 126 passed。
- 扩大测试发现冻结报告 provisional 摘要与三个共用入口断言失败；将本轮四个修改模块在隔离进程中恢复 HEAD 实现后，四项仍失败且摘要相同，确认不是本轮改动引入；未重生成基线或改断言。本轮文件 diff --check 通过，其他正在修改的 sleep_requests.py 有末尾空行提示，未覆盖其他工作。未重新运行真实 Trace、重启服务或打开报告。

### 2026-10-14 常见高负载阶段的特殊函数补充解释

- 用户要求保留 xxx高负载，并追加阶段下按次数、耗时差异加权的最突出特殊函数。已有 marker history 只有存在率，不能构造耗时和调用次数基准；新增 PhaseWorkReferences 汇总本次已有正常参考帧的实际统计，不把存在率当作因果证据。
- 共用 frame_mechanism_results 接入 phase_work_explanations；持久解释准备在既有 cohort 扫描中汇总一次并供目标批复用，不额外取 Trace、扩大预算或保留正常帧栈。平台／应用／用例／操作／线程角色隔离，至少三个完整正常参考；祖先链、同线程与区间约束定位真正的阶段子调用。共享独占 Running 记账避免父子相加，等权次数与 Running 正向相对差异乘实际占用选取一条，不将排序分数当成新增影响量。第一条根因及其统计保持不变。
- 新结论携带 explanation_of_primary、phase_work_detail 与子函数原始标记；名称不含次数、耗时或权重。缺少、截断、不完整参考不支持“普遍帧”判断；缓存解释资产不因查看报告自动重算。契约、迁移说明与 UML 三个当前组合元素同步，类图 97 classes / 8 views 验证通过。
- 本轮功能及相关稀有函数、准备报告、原始证据去重、影响排序、确定性解释、Java 锁回归 134 passed；架构和解释资产测试 32 passed；本机服务 Python 3.8 的新增／稀有函数测试 15 passed。测试包含等权排序、嵌套独占记账、兄弟调用排除、缺失与重复参考、范围及约束隔离、流式聚合到持久报告的完整路径、首结论保留和输入不可变。本轮 diff --check 通过，没有重生成冻结基线，没有声称真实 Trace 已验证或重启服务。

### 2026-10-14 SYS 解析末尾等待细分

- 用户重跑日志 parse 16/18、in_flight=2、queued=0、step=trace_copy_and_parse，未提供准入等待或官方兜底日志。可确定剩余 Future 尚未返回、当前调用还未进入目标检测；不能只凭日志缺失判定具体解析环节或死锁。
- 核对官方工具的默认 1800 秒仅覆盖 subprocess.run；派生 SQLite 索引、discovery、租约和缓存存储另在范围外。新增 SYS worker 的缓存／准入／snapshot／写缓存步骤；官方执行、校验、具体索引、发现、回退事实存储独立心跳，携带文件名与 PID。缓存租约等待记录持有 PID，不改变租约期限／回收、工具配置、缓存版本、解析返回、事实及后端兜底行为。
- 新测试验证 worker 步骤及暖缓存身份不变、官方执行／校验／八个索引的顺序及导出复用、真实活跃租约等待的日志与所有权释放。Python 3.12 相关解析回归 72 passed、1 skipped，另一个官方依赖删除测试因 Windows 文件占用失败，在 HEAD 两个修改模块的隔离进程中同样复现，未改测试；Python 3.8 相应子集 61 passed、1 skipped。另有缓存／准入测试 17 passed；本轮 diff --check 通过。没有远端 Trace 或进程访问，未声称慢任务已解决、未重启服务或改变分析输出。

### 2026-10-14 稀疏阻塞线程解释与新增策略内核落点纠正

- 用户要求当阻塞线程调用归因不足时，追加线程层解释并保留稀疏特殊点位。共享 investigate 接入已有责任区间的调度退化，核心 Running 执行与低函数覆盖分别判定；未知调度、供给不足、主要中断、已有具体支持根因、身份歧义及约束不满足不提升为线程高负载。具体点位只解释已测得的部分，首根因、原始假设和优化结果不改。
- 用户指出新增逻辑仍落在 Python，确认此前阶段加权和本轮第一版稀疏退化确未进入 C++。已将门槛、线程提升、特殊点位选择与阶段均值加权排名接入 decision_projection.cpp 两个 C ABI；Python 编码／投影复用共享独占记账，旧库 oracle 显式保留，不宣称整个项目根因已全部迁完。契约、迁移说明、doctor 能力及 UML 同步；UML 99 classes / 8 views 验证通过。
- 使用最新源码编译 runtime/build/supplementary-decisions/perfsage_vnext.dll。新库下相关稀疏／阶段／确定性解释／上游链／准备报告／调查树测试 148 passed；Python 3.8 新内核及功能测试 22 passed。600 组种子数据与参考实现对照一致，另有禁止 oracle 的真实原生调用、空点位、十个百分点精确边界、输入验证测试。原默认库的业务兼容测试 18 passed；默认库更新后内核、功能与架构测试 41 passed。
- 只读确认本机没有活动／排队任务后保留旧 DLL 备份，再更新 build/perfsage_vnext.dll（909312 字节）。本机新分析进程可加载新接口；没有远端部署、强行更新运行进程或重启服务，也未打开报告。没有真实 Trace 性能验证或重新生成冻结基线。

### 2026-10-14 并发下载流不逐块申请 SQLite 写锁

- 用户指出 VersionSourceLifecycle 的并行用例下载每 1 MiB 都通过 UploadSink.write 申请 BEGIN IMMEDIATE，遇到长事务可超过现有十秒 busy timeout。核对流写入与工具下载 check_external 均持写事务做容量检查与文件 IO；这不是分析内核问题。
- 增加内部 serialize_stream_writes 参数，直接上传默认 True；版本／链接下载 False，流写入与工具轮询只做只读容量检查。finish 在原授权、文件数、attempt、取消等校验之后，发布事务里复核项目容量，防止并发只读校验导致超量资产发布。文件流大小、hash、文件身份、失败／取消清理、版本恢复行为保留；目录容量扫描容忍其他 part 正在改名或删除。
- 实际两路 200 MiB 合成字节、每块 1 MiB，另一个连接全程持有 BEGIN IMMEDIATE：两路流均完成、流写入申请写事务零次，最终两次发布事务、大小和 hash 正确。补充测试覆盖并发容量窗口在发布时拒绝并清理、外部工具轮询／校验无写事务、超大字节流终止；服务 Python 3.8 四项通过。输入／链接／版本延迟与恢复相关 95 passed、1 skipped；另一个既有 cleanup_pending 容量断言失败，隔离加载 HEAD inputs.py 同样复现，未修改其状态语义或断言。
- 版本用例流水线（并发 acquire、同／不同用例、双侧及失败恢复）、本地工具与响应体空闲期限 21 passed；流水线实际 UploadSink.write 断言下载选择 False。契约、迁移与 UML 同步，100 classes / 8 views 校验通过。没有调整 busy timeout、改变分析输出、部署或重启服务；最终登记与其他长事务竞争仍是独立边界。

### 2026-10-14 服务数据库长写事务审计与收敛

- 检查 workbench 的所有显式写事务及所调用的文件／查询辅助函数。直接上传的 write/flush 改用项目文件锁和只读容量检查；finish 的目录扫描退出写事务，事务内保留容量、授权、attempt、取消复核与原子改名登记。未延长 busy_timeout，也未用无限重试掩盖锁竞争。
- 数据集删除和版本自动清理先在事务外检查进程、引擎和路径，再在短事务比较任务／资产快照并提交不可用标记；文件删除退出事务，最终成功／失败仍登记并支持重试。任务删除与它们共用按数据集排序取得的文件锁，等待发生在写事务外。保护路径使用祖先集合，避免事务内逐目标全资产比较。
- 新增窄 VersionInputRelease 模块，共用于用例释放与版本重新获取时的中断释放恢复。保留 completed 引用和 observed 内容，提交 pending 与不可用标记后在事务外 unlink；最后合并最新 request/manifest，仅移除自己的资产，保留其他用例的并发下载登记。
- 共享缓存清理先取得引擎锁，服务写事务外验证文件和完成证明，再在短事务比较任务状态、资产和报告路径快照并原子脱离；新输入或恢复任务使旧计划放弃。报告证据的 UUID/JSON 编码移到事务外，事务内使用 executemany，仍原子复核取消与权限。本机账号恢复的 Argon2 哈希移到事务外；分析任务复用的报告存在性检查也预先执行，提交时继续验证 published 登记。
- 原归档传输已在事务外且进度已有秒级节流，任务删除的物理清理原已在事务外；离线备份恢复写入独立数据库，保留其契约。另修复清理未完成的展开资产过早释放容量：cleanup_pending 继续计入配额，既有失败断言通过；不涉及冻结分析输出。
- 并发行为测试主动暂停 unlink、flush、目录扫描、报告存在性探测、证据编码与共享所有权证明，要求另一个 writer 在暂停期间完成；覆盖不可用标记、释放失败与重新下载恢复、取消发布、计划期间恢复以及新输入登记时放弃清理。服务 Python 3.8 新行为测试 14 passed；清理／下载回归 58 passed；输入、认证、发布、任务删除、归档、链接、实际用例流水线入口和架构验证 146 passed、2 skipped。Python 3.12 输入／清理组合 119 passed、1 skipped；应用提交、删除／清理和架构复验 126 passed。契约、迁移和 UML 同步（101 classes / 8 views），没有部署或重启服务。
- 随后的 SQL 审计补齐 evidence 的任务／资产索引，以及资产数据集／路径／项目容量、会话账号和审计对象／动作索引。Store.initialize 在接收并发任务前为新旧库幂等安装，保持 schema/API/数据行不变；避免大型证据目录在 EXISTS、删除与外键检查时扫描全表。索引恢复、记录完整性、查询计划、并发边界、旧会话表和预约迁移组合在 Python 3.8 为 37 passed。
- 最终索引后的备份恢复／竞态／容量、数据集与任务删除、版本清理、发布、输入和两路 200 MiB 下载回归在 Python 3.8 为 132 passed、1 skipped。写事务 AST 复核仅剩 UploadSink.finish 和共享缓存脱离的原子改名，以及独立离线恢复库的文件检查；未把它们误报为在线递归 IO 已移出事务。

### 2026-10-14 Binder transaction 根因叶子归属修正

- 明确业务变化：Binder transaction 保留运输／等待证据，不作为独立函数根因叶子。Running 独占耗时沿同线程栈归属有效父调用，跳过嵌套事务及非栈标记；真实子调用仍独立计量且只扣一次。缺父节点、包装循环或父调用不完整时，不制造已支持的 Binder 函数根因。BinderProxy.transact 等真实 API 调用保持原行为。
- 已迁入 C++ 的 measure_function_scope 和 blocked_leaf 直接实现归属规则；Python 提供包装事实类型、标签投影及旧库参考回退。ABI 3 预计算组含 Binder 包装时由 C++ 重新测量。只复制当前有包装的有界数值范围，原始事实列不变。原事务、inclusive 耗时和调用次数保留，不把事务次数追加到父调用次数。
- 调查版本有意升级为 deterministic-investigation/41-binder-caller-attribution，事实缓存 schema 不变；已发布报告不自动重写，重新分析后 Binder 函数根因名称和独占计量改变。非 Binder 规则优先级、名称及统计不变。契约、迁移说明和 UML 权威源同步，没有重生成冻结输出基线。
- Python 3.8 参考路径组合 32 passed、3 skipped（原生专用范围）。编译 outputs/binder-parent-20261014-v2/perfsage_vnext.dll 后，Running／Sleep／目标基线计量／原生整范围／启动组合 72 passed；扩展帧／Fence／上游链／区间回归 82 passed、2 failed。最终 Binder 专项 15 passed，含禁止 Python summary 回退、原生重算旧预计算组、嵌套、线程身份、缺父节点、循环和真实 API 保留。
- 两项失败在隔离 HEAD 源码中原样复现（7 passed、2 failed）：test_aosp_requested_fence_queries_app_and_service_only_for_fence 的查询预期不符当前范围；test_requested_fence_keeps_observed_gap_without_application_frames 引用已不存在的 _fence_frame_decision。本次未改这些测试或相关业务。复现源在 outputs/binder-parent-20261014-v2/head-check，使用 --confcutdir 隔离仓库 conftest 的 src 注入。没有真实 Trace 验收、Linux 部署或服务重启。

### 2026-10-14 进程树 USS 内存计量与取消判断

- 核对 Scheduler 与 ParserAdmission 原实现均累计 root 和后代 RSS，共享映射在多进程中被重复计入，可能导致可用物理内存尚有余量时触发配置预算取消。职责属于 Python runtime／infrastructure，按现有架构保留 Python OS 观测和编排，不扩充或绕过 C++ Trace 分析内核。
- 新增无状态 process_resources.sample_tree，共用于 ProcessTree.sample 和解析准入。逐 PID 读取 memory_full_info().uss，覆盖后代并去重；RSS 仅诊断。Scheduler 的全局取消与新任务准入使用 USS，新增 USS 当前量、峰值、阶段峰值和口径字段。旧 max_tree_rss_bytes 配置字段兼容保留、数值不变；原 RSS 峰值不会伪装成 USS。
- AccessDenied、无 USS 字段或平台不支持时标记采样不完整、未测量进程数；不回退到 RSS。内存读取失败仍统计已知进程数和 CPU，根进程权限失败也不让整轮监控崩溃。已测量 USS 是下界；超过预算仍可证明超限，不把未知解释为无内存。Windows Job 保留所有权、禁止脱离、关闭终止和进程数限制，去掉非 USS 口径的提交内存硬上限，由 watchdog 统一判断内存。Linux 同步执行既有进程数限额和取消宽限期，进程数超限独立诊断。
- 控制台 API 安全字段追加 USS、口径和完整性；超限提示说明进程树独占内存超过服务预算，避免混同物理内存耗尽。测试覆盖 RSS 很大但 USS 在预算内不取消、真正 USS 超限、后代进程数超限、权限拒绝、缺失 USS、PID 去重、解析共用口径、API 字段与敏感信息隔离，并保留原调度／解析缓存／取消回归。
- 本机服务 Python 3.8 真实创建持有同一 16 MiB 映射的进程树（包含 venv 重定向器共 7 个进程），RSS 125337600 字节、USS 30830592 字节，三次采样 28.13／29.16／24.01 ms；树已终止、临时文件由测试回收。这是合成运行资源验证，不是实际 Trace 性能基线。Python 3.12 调度、解析、准备与应用组合 117 passed；服务 Python 3.8 首次调度、准入、架构和前端组合 89 passed，补充 API 与根权限失败测试后最终 91 passed。真实 Node UI 行为通过；契约、迁移和 UML 同步（104 classes / 8 views）。未改变分析输出、缓存版本、部署参数或重启服务。

### 2026-10-14 辅助进度不写库，workers 统一为部署容量

- 剩余高频写库是链接下载的半秒进度回调和 Scheduler 每半秒资源投影。ProgressWriter 仅接收目录、任务身份和 channel，按 attempt 隔离 worker／monitor 原子文件快照，在内存合并、同阶段每秒发布；下载字节流、实时进度与资源采样均无 SQLite 写事务。IO／编码错误保留待刷新值、节流告警，不传播为分析失败。控制台只读合并白名单进度；权限、请求、分配和取消仍取权威元数据，旧 attempt、迟到终态和旧分析进度不能覆盖当前发布结果。
- finish 和确认进程退出时，在已有状态事务中合并最终快照并记录 attempt 阶段；取消和超限意图可靠登记，避免停止宽限期内反复写同一停止状态。下载文件完成后仍发布一次资产和可恢复引用，未把可靠检查点当作辅助遥测省略。Stage 资源累计保存在本次运行对象中，不因快照节流丢失中间采样。
- 用户要求 limits.workers 为唯一 worker 权威：移除下载固定 8、扫描固定 8、Excel 下载固定 16 和本地工具固定 8 上限。prepare 与 analysis 共用总 worker 分配，按输入工作量、空闲额度和原公平顺序分配。max_parse_workers 仅接受旧输入并归一为 workers；解析取消 Trace 大小乘 16、预留与实测的双重叠加、额外 90% 上限，按实际 USS／系统可用内存和 limits 内存预算准入，保留输入存在性验证。属于明确授权的运行策略变化，未修改分析根因、事实范围、输出基线或缓存版本。
- 两路各 200 MiB 实际合成字节下载并上报进度，另一个连接全程持有 BEGIN IMMEDIATE：流与遥测写事务零次，两个文件最终各发布一次。1／16／32 线程 barrier 验证实际版本 acquire 可用满分配容量并保持返回源顺序；验证坏进度快照、IO／编码故障、恢复身份、终态保护、真实 USS 和 API 投影。Python 3.8 进度／调度／容量／准备／解析／架构组合 84 passed；进度与版本流水线组合 75 passed，去掉额外估算后的组合 65 passed。Node 控制台行为通过，UML 106 classes / 8 views，契约与迁移同步。
- 本地工具、预生成元数据、版本恢复与实际用例流水线组合 50 passed、1 failed。失败是既有外部 jank 的 operation_frame_observations 行缺失；隔离用 HEAD 的 engine.py 和 local_tools.py 执行同一测试，原样复现（1 failed）。未修改该断言或根因规则。旧版本恢复测试原错误地固定并行 HTTP 到达顺序，现在核对同样的下载次数及最后补下载，返回源顺序另有 barrier 验证；没有重生成冻结基线。
- 日志追加实际 trace_workers／download_workers／resident_bytes／sources，便于区分容量、输入量、磁盘预算与计算瓶颈。没有真实 4000 Trace 的 16／32 端到端对照，不能承诺速度翻倍；没有部署、重启服务或恢复无关 C++ 改造。本次属于 Python runtime／输入 IO 编排，不重新实现已迁入 C++ 的计算规则。

- 最终辅助能力边界复验：执行与重启恢复共用 optional_input_summary，报告已发布后输入统计失败仅登记不可用提示，不改变核心结果；监控进度读取失败仍执行取消。恢复终态在原状态事务内合并 attempt 快照，防止终态丢失进度。服务 Python 3.8 最新进度、调度、容量、解析、准备、版本恢复、内存及辅助故障组合 72 passed（42.48 s），此前容量／版本流水线组合 70 passed。

### 2026-10-14 修复多线程用例准备中的 fork 解析池风险

- 按运行编排契约在 Python 修复进程生命周期：用例运行入口先创建一个显式 spawn 池，AnalysisContext 通过窄 ParseExecution.submit 契约传给准备线程；线程不再创建嵌套池。单 Trace 用例也借用池，使多个小用例能同时利用分配容量。入口兼容池均显式 spawn，不加入 GIL 锁或额外并发限制。
- 容量直接使用任务已分配 workers，用例／解析提交沿用既有槽位预约和顺序；解析池跨用例、分块、目标及基线复用，避免反复 spawn。退出先排空准备线程及查询资源，再关闭池。共享池的 SYS 通过既有 store reference 返回，避免跨进程序列化完整 Trace。根因、输出、取证范围、缓存身份、预算及显式故障重试约定未改。
- Windows 服务 Python 3.8 的真实 spawn 队列测试验证 4／32 子进程同时进入解析任务，两条用例线程并发提交，下一批复用同一池；实际用例解析入口验证池只在主线程创建一次。首轮进程池、用例流水线、状态心跳与调度组合 28 passed、2 skipped，含串行／并行输出对照。兼容清单隔离故障／缓存重用测试 2 passed。架构 UML 同步并验证 107 classes / 8 views。未在 Linux 真实 Trace 上复现原死锁或测量 4000 份吞吐，不把合成队列验证当作端到端性能承诺；没有部署或重启服务。

- SYS 引用及兼容入口复验后，最终解析、用例流水线、运行边界、版本下载流水线、取消／恢复与架构组合 62 passed、2 skipped（136.52 s）；冻结输出基线未重新生成。

### 2026-10-14 等待函数定位批量替换

- Sleep 源计划把所有已选区间一次提交给 C++，节点树、非栈包装穿透、子区间并集、祖先深度和 Binder 父节点只准备一次。删除 perfsage_blocked_leaf 原生符号；Python 单区间便利入口委托批量实现，不保留另一套原生算法。
- 上游合并事实没有原生列时，合法单线程、唯一节点身份和整数时间域仅装配一次。身份歧义、混合线程等维持既定参考域，未修改源事实、取证范围、预算、结果顺序或缓存版本。
- 独立构建 perfsage-blocked-leaf-batch-final-20261014.dll；最终五个相关测试模块 46 passed（5.36 s）。随机树及原始列表对照独立参考，覆盖缺父节点、包装、Binder 父节点与不支持兄弟。现有事实的 15 个作用域、116 个等待区间选择全等，七轮批量中位 27.08 ms，逐区间同内核对照 269.94 ms；不外推整任务收益。默认库和服务未替换，原始 Trace 未变。
- 架构契约和 DependencyInvestigator.locate_blocked_calls 同步。本批只完成等待函数定位，四个主要 Python 文件及整体交付门禁仍未全部完成。

- trace_pipeline_vnext 的递归事实交付同步移除逐区间 blocked_leaf 提交，已选区间先按原次序过滤后共用一次定位；不支持的单区间继续使用独立参考。新增验证短 Sleep 不提交、区间与源行不改变、完整结果全等。最终等待链及双帧相关八模块组合 89 passed（9.82 s）。原生支持域构建已完成，未再次运行完整 Trace 或规模任务；生产代码无旧原生符号引用，相关 diff 检查通过。

### 2026-10-14 双帧根因投影去重

- paired 消费原始内核批次已经生成的首分支根因投影，不再生成一次随后丢弃的相同根因／建议／审计记录。独立整帧与合并双帧均使用同一组合点，其他状态继续调查，完整依赖结论保持。私有投影绑定既有整帧作用域身份；参数或比较身份变化不复用，不持久化、不修改外部观察。
- 删除无生产／测试调用的 _leaf_function_load 旧别名及 investigation 导出；保留实际独占统计入口。旧测试的顺序及供给数值断言不变，挂接点覆盖首批投影和后续状态两条实际路径。新增验证禁止重复根因入口、约束变化、不同行及调用隔离，七模块组合 84 passed（10.00 s）。
- 现有 5 对真实派生事实的完整双帧结果全等；交替执行、首轮预热后，七轮原投影次数固定 3、去重后固定 2，中位耗时 20.07／22.39 ms，波动中未证明净提速。未执行完整任务，也不将投影次数减少外推规模收益。本项没有新增计算规则或原生 ABI；沿用已构建实际 C++ 路径，默认库和服务未变。契约同步，类图公开接口未改变，整体交付仍未完成。

### 2026-10-14 上游 Running 函数身份装配去重

- 无 Sleep 后继的 Running 阻塞线程直接借用最终函数身份视图，事实合并不再复制随后被覆盖的整棵中间树。含 Sleep 的混合线程保留前置原身份及等待链递归；父节点、call_identity、顺序和共享数字列均沿用原装配。Python 负责业务身份，C++ 仍负责已有数值归约，没有新增 Python 根因规则或原生 ABI。
- 新增验证禁止中间函数复制以及纯 Running／混合 Sleep 的完整事实对照；事实合并、上游调查、源计划、确定性解释及调用内列组合五模块 94 passed（6.49 s）。现有 Trace 的 15 个阻塞作用域、537 条函数记录，完整装配全等；JSON 读回的列表身份仅在验证副本中恢复成原元组，原结果不改。首轮脚本未恢复身份而报不可哈希，修正验证副本后完成对照，没有扩充生产身份处理或修改冻结基线。
- 首轮预热后交替七轮旧中间装配／直接借用中位为 13.20／10.96 ms；这是事实准备步骤，不是完整 Trace 分析或规模吞吐。删除的是被覆盖的实际装配分支，不增加兼容转发。契约同步，公开类图接口保持；完整源会话及整体交付仍未完成，服务／默认库未替换。

### 2026-10-14 双帧头部计算与投影复用

- Pair Admission ABI 2 接收20列原始端点／覆盖／未知／身份／状态量，在同次准入返回21列计划及头部测量。旧18／13布局的原生实现被替换，绑定和doctor校验ABI后才使用；同一内核调用返回总时长差、五状态差和两侧时长，后续候选整理、完整测量投影和合并帧复用。Python仍验证输入与恢复身份，未加入新的调查规则或第二套原生算法。
- 实际构建 build/perfsage-pair-headers-20261014.dll，整帧10、测量绑定5、双帧5保持。六模块组合86 passed（7.98 s）；新增验证整批原子错误、负端点、超界兄弟独立保留参考、缺状态键保持、元数据一次投影及预计算头部数量不匹配。原准入、顺序、供给及启动对比断言保持，私有两侧时长字段另行检查，不修改冻结基线。
- 现有5对真实派生帧的完整结论与独立准入参考全等；交替七轮中位参考23.97 ms、原生19.66 ms，此对照包含不同准入路径，不是旧ABI的隔离性能验证，不外推规模吞吐。契约及DifferenceInvestigator类图同步；取证、输入及分析缓存版本不变，原始Trace未改。默认库／服务未替换，完整源会话与整体交付继续保留未完成状态。

### 2026-10-14 双帧候选贡献直接交付

- 合并双帧ABI 6增加五状态主见证来源，支持域的等待、GC和函数候选直接借用同次C++返回的数值槽位，Python保留证据文字与标签。删除_same_candidate_rows及逐项重打包核对；不新增内核调用。来源／数量不对应时先撤销本次投影记账，再走原完整路径，禁止混用部分对应数据。候选核对只读本次私有结果，不影响事实、范围或预算。
- 核对原wait_impact口径并在C++保留零贡献的观测量回退、上游仅优先级不足的零等待贡献；优先级反转及调度等待替换保留。此为迁移行为一致性修正，不新增业务规则。实际构建 build/perfsage-pair-provenance-final-20261014.dll；整帧10、测量绑定5、准入2及事实缓存版本保持，绑定／doctor要求合并ABI 6。
- 最终六模块91 passed（11.03 s），覆盖禁止等待量重算、GC毫秒重算、候选再次提交、来源不一致时完整回退及两个边界。现有5对真实派生帧完整结论与旧数值／重打包控制路径全等；交替七轮暖态中位22.94／22.28 ms，差异很小，不宣称稳定明显收益。契约、DifferenceInvestigator及04-kernel同步，相关diff检查通过；默认库／服务未替换，原始Trace未改，整个重构尚未完成。

### 2026-10-14 整块调查与裁决模块

- Frame Engine ABI 11 将最终五状态Verdict及机制排除输入纳入同次整帧／双帧计算。Python采用verdict_projection恢复名称、证据、诊断与文字；rules删除旧状态策略、函数排名／选择、等待递归、供给推算和IO分配／排序；paired删除分步测量、候选重算、相减、重排及二次裁决。输入不能编码则留下明确缺口，不静默重新执行旧Python求解器。此为用户授权的精简行为，不改变缺口为正常或充分解释。
- 实际构建build/perfsage-investigation-module-20261014.dll；集中验证处理旧私有覆盖率测试和兼容导出接线后，六模块63 passed（6.45 s）。核验包含单次原生等待链、不递归重入Python、原始双帧差异、顺序、启动、渲染交接、源会话及不支持域。其他窗口提交过程中已包含部分本轮代码，按实际内容核对，没有重置或覆盖其业务修复。
- 现有双Trace完整分析和报告115.1121秒，24结果、12目标丢帧、5匹配。24条主根因关键字段全等，完整双帧comparison全等，统计和六项报告一致；发现明细22处reason文字不同，帧详情因此不全等，未改写冻结基线。主要变化是Running文字和未确认等待的诊断摘要简化。main-result-verification.json保存该对照，不以主结果一致冒称完整输出一致。
- 原逐线程事实联合查询和旧Python状态求解均不再作为生产路径；Binder测试切到实际C++函数核算。历史直接调用已删除内部函数的单元测试仍需按模块边界整理；完整源事实递归交付仍与决策调用分阶段，未达到整个Trace一次跨语言调用。原生默认库与服务没有替换，4000份生产收益由用户验收。本批是调查裁决主模块可用交付，不宣布M01–M06总体目标完成。

### 2026-10-14 整模块重写的源事实入口

- 用户重新授权 12 小时内按整模块 C++ 实现替代逐函数迁移，剔除明显无用与重复路径，保留主要结果；每模块完成后集中测试一次。允许的次要业务差异须单列，不通过改写冻结基线消除失败；安全、取消及资源所有权仍保留。
- QuerySession ABI 1 在 C++ 共享持有不可变线程索引；一个 execute 接收多个线程／窗口及 Running 源，整体交付状态、函数和竞争线程列，错误不发布部分结果。query_snapshot 的生产入口已接通该模块，旧逐线程联合查询分支删除。Python 管理输入、事实代际及标签，未新增计算规则，也不序列化句柄。
- 实际构建 build/perfsage-source-session-20261014.dll，六个源事实及等待相关模块集中一次测试 59 passed（7.24 s）。包括关闭适配器／会话后结果仍有效、无效兄弟请求原子失败，以及生产查询禁止原逐线程调用。doctor、契约、迁移与 FactIndex UML 同步；04-kernel 单视图更新，模型109 classes／8 views 验证通过。没有运行完整 Trace 或测得额外端到端收益，完整调查引擎仍在开发，默认库及服务未替换。

### 2026-10-14 查询内源校验收尾验证

- FactQueryIndex.query_scope 在一次不可变查询内复用源身份和行数签名，等待、状态、Running 与频率注册不再各自重复扫描同源映射。退出释放，嵌套恢复外层，并发线程隔离，恢复不运输线程局部状态；可变调用者仍每次建立新索引。不缓存决策、不改 C++ ABI 或分析缓存版本。Python 仅管理校验生命周期，不能据此认定完整递归调查已经迁入内核。
- 五个相关模块 56 passed（4.09 s），完整事实与关闭作用域复用的对照一致。两项既有事实契约失败在关闭本次复用后仍复现：冻结摘要不一致及递归 collector 次数增加；没有更新冻结基线或弱化断言。
- 独立库 perfsage-pair-provenance-final-20261014.dll 完整现有双 Trace 分析及报告耗时 123.0381 秒，参考同配置 workers=2 为 170.0065 秒，观测耗时下降 27.6%。两次机器负载与系统文件缓存未隔离，不认定稳定生产收益。24 条结果、12 个目标丢帧、5 对匹配；七项分析数据全等。冻结报告五项一致，总览及布局两项不同；当前渲染器重投影旧资产仍发现补充机制快照与概览字段差异，不能声称全部报告验收通过。实际变化包含 problem_causes、problem_mechanism 和 all_supported_mechanisms，不删除这些并行开发的业务变化来伪造一致。
- 本轮按用户要求在当前可用阶段收尾，不再扩展迁移。默认库和服务未替换，原始 Trace 与冻结结果未修改；完整内核接管、旧实现全面清理及最终交付门禁尚未完成，4000 份规模由用户验证。

### 2026-10-14 batch 不满 workers 时接纳下一批

- 现场反馈 batch 未占满仍不能补位。代码确认 prepared_batches 将非单一 case identity 的 batch 视作全容量串行屏障，包括未知身份及共享用例 batch；来源数量很少也预约全部 workers。按用户要求删除这层身份数量限制，独立 run 缓存下使用剩余容量与实际 Trace 数量分配，并继续接纳后续 batch。版本 source plan 与共享目录入口共用该调度实现。
- 保留 batch 整体比较作用域、已就绪事实驻留容量、字节预算、按输入顺序消费／预算推进／检查点／清理、取消及异常资源回收。旧共享缓存 parallel=False 仍串行隔离。不改 C++ 计算规则或冻结输出基线；属于明确的 Python 运行准入策略变化，未恢复其他暂停改造。
- 新行为验证无身份／多身份 batch 2+2 可同时接纳；32 容量下 13+11+8 的三批同时开始准备，后一批仍等待合法容量释放，消费顺序保持。用例分组、流水线、版本获取、串行／并行结果对照和失败／取消／清理回归 43 passed、2 skipped（117.50 s）；容量权威、收据引用及架构补验 27 passed。UML 107 classes / 8 views，契约／迁移同步；没有重启服务或真实 70 Trace 端到端计时。尚未消除逐 Trace 串行检测、解析分块屏障及按顺序根因调查，不宣称整个分析阶段始终满载。

### 2026-10-14 批量持续补位改造（实现完成，统一验收中）

- 将纯根因计算移入并行 case 准备，计算槽位与 raw 字节驻留分离；后续计算不等前批发布。保持外部工具预算、消费、验证、检查点及清理顺序，RootCalculations 只借用现有结果，不改变 C++ 分析规则。
- 逐 Trace 获取／拷贝／共享 spawn 解析／补位，独立检测并行，取消可中断有序等待。新任务去除队列长度平分，旧任务冻结配额保留。共享目录身份和元数据 IO 使用内部获分配 workers。
- 已知大小下载一次预约、逐块无 SQL／扫描／共享写锁，最终发布校验；报告目录扫描异步，不阻塞 dispatcher。接口、UML 和契约同步。统一回归结果随后登记，不跑真实 70 份，不以合成验证承诺现场耗时。

- 统一验收 209 passed、3 skipped，发现四项问题：并行拷贝时跨 namespace 遍历与清理竞态、目录准备独占容量阻碍独立路径、旧窄调用缺 projection、进度测试仍直接读取旧 DB 投影。已修复并行预检为仅自身子树及解析祖先；分析使用可用计算容量，准备仍按独立任务公平共享以避免阻塞其他路径；保留窄旧 job 调用兼容；进度通过真实只读 snapshot 合并验证。
- 受影响范围复验 117 passed、2 skipped；剩余两项是运行策略变化后的旧预检断言和缺 dataset_ids 的入口夹具，更新真实所有权／请求契约后定向 2 passed（7.44 s），该范围累计 119 passed、2 skipped。冻结分析输出基线未重新生成。覆盖版本获取及共享目录、实际 case 解析和并行／串行结果对照、32 个 spawn 子进程与 32 路检测、慢首项补位、瞬时完成无丢失、根因提前并行且外部决策有序、取消／恢复／清理、USS／容量权限与 400 MiB 合成下载在 SQLite writer 持有期间无逐块写库。UML 109 classes / 8 views 验证通过，diff --check 通过。没有执行真实 70 份、部署或重启服务，不宣称现场耗时达标。

### 2026-10-15 控制台任务进度改为整体步骤

- 现场反馈任务执行时左侧进度条反复走满又重置，既看不出整体进度也无法估计剩余时间。原因是 `progressNode` 只把当前阶段的 finished/total 绑到进度条上，阶段一换就从零开始，分批路线还会逐批重复。改为按任务整体步骤显示：新增 `workbench/task_steps.py` 有序步骤表与纯函数 `step_projection`，读路径 `job_progress.with_progress` 依 job 的 `request.kind` 与当前阶段补写 `step_index/step_total/step_label`；前端在有步骤字段时显示「步骤 N/M · 步骤名」、「本阶段 · 阶段名 · x/y」，以及按已用时间和步骤比例估算的「约剩」，比例过小时只显示「估算中」。步骤表由后端 Python 定义，前端只渲染。
- 家族以**实际观察到的阶段**判定，而不是提交的分析类型：`submit_source_plan` 把引擎 request 的 kind 冻结为 `trace`，版本／计划源运行一律走 trace 流水线，提交类型不能代表实际路线。分批路线把整块逐批工作（case_batch 与批内各阶段）折叠为同一个步骤，逐批重复因此不再回退；`parse` 被 startup 与 trace 两个家族共用，按提交类型判定。只有报告「已完成 0 且无总数」的起始标记快照（解析前的 `startup`）不推进步骤，`scope_catalog`／`import` 等不带计数的入口阶段照常定位，因此 trace 任务的整体进度从第一步就成立。
- 保持既有边界：步骤只在读路径派生，不落库、不改 `ProgressWriter`／`read_progress`／`save_projection` 与 `execution_progress` 字段语义；未列入步骤表的阶段不产生步骤字段，列表、详情与助手卡片继续显示原有按阶段进度，下载文件名／已下载 MiB、正在哈希的文件名、解析等待信息全部保留。不涉及取证范围、根因规则与顺序、优先级、预算与缓存，未重新生成冻结分析输出基线，未改动 C++ 内核与原生调用路径。
- 已知近似（均为显示口径，已登记到契约）：步骤表是静态有序清单，本次未执行的条件阶段会被跳过；单批 trace 路线下解析到深入取证折叠为一步；未做下载／校验的任务直接从扫描输入起。整体百分比与「约剩」是按步骤数的估算，不是准确比例，也不构成期限。
- 验证：`tests/test_task_steps.py` 10 passed（各家族代表性阶段、分批路线单调不回退、未知阶段与起始标记不产生步骤、不带计数的入口阶段仍有步骤）；步骤表、进度投影、写入通道与手册相关 41 passed，其中 `test_job_progress.py` 新增用例确认步骤字段由读路径派生且不落库；`tests/workbench_web_behavior.cjs` 通过（新增步骤模式、整体条 value/max、ETA 分流断言，原有回落断言原样保留）。`test_workbench_artifacts.py::test_job_progress_is_shared_by_list_and_detail` 按有意的行为变化更新：原断言要求读到的进度与原始 dict 完全相等，现在列表与详情仍共享同一投影并各自带上派生步骤字段。`compileall`、`node --check app.js`、`git diff --check` 通过。手册 md 已同步，`user-guide.html` 的 `guide-source-sha256` 已重算；本机只有 PowerShell 5.1（`ConvertFrom-Markdown` 不可用），无法运行 `scripts/update-console-user-guide.ps1`，html 正文按生成器产物样式手工同步。未执行真实任务的端到端现场确认。

### 2026-10-15 概览主要问题与帧页结论对齐

- 业务变化（用户明确要求）：概览「本批次主要问题」的数量必须与帧分析页每帧首条结论的数量一致，且帧页每帧的结论按影响时长降序排列，不再固定首条结论。此前概览汇总全部已支持机制，帧页固定按分析规则顺序展示确定性首条，两者对不上。
- 落点一（帧页顺序）：`problem_overview.py` 新增 `primary_problem`／`order_frame_conclusions`，与 `aggregate` 共用同一套「影响最大已准入机制」判定，避免两处实现同一规则。`legacy_report_adapter._project_frames` 把 `cause_summary` 与 `normalize_supplementary` 上移到确定性首条解析之后、帧证据图投影之前，随后按 `problem_causes` 顺序重排结论并重编号 `rank`；未量化和未确认的解释（占位、仅关联线程、LLM 候选）不提升为首条，排在已准入结论之后。已匹配帧的差异分析列表由 `_ordered_difference_causes` 先按影响降序排好再交给 `project_causes`，使写入证据图的 marker `rank` 与最终编号一致。
- 落点二（概览口径）：`aggregate` 每帧只取首条进入原生统计，`root_cause_distribution` 仍按独占已量化主要机制统计，因此概览问题项数由构造等于各帧首条结论的去重数；`aggregation_basis` 由 `all_supported_mechanisms` 改为 `frame_primary_conclusion`，前端、模板与三份契约文档同步。
- 编号一致性：原本硬编码 `rank=1` 的三处改为跟随确定性首条的新位置——`_mark_supplementary_frame_causes` 的基底图例项、`_stamp_base_evidence_rank` 补齐无 rank 的基底事件标记（rank 为 1 时不动，旧口径输出不变）、`key_evidence` 的 rank。不变量：帧页结论编号＝证据图图例编号＝根因筛选取的前三条。
- 保持不变：`target['root_cause']`、`primary_core_issues`／`primary_root_cause_distribution`（旧统计）、机制账本、取证范围、预算、缓存版本、C++ 内核与原生调用路径。`problem_aggregation_version` 就地改为 `/1` 新语义，未带标记的旧结果输出与改动前逐字段一致（有行为测试固定）。
- 验证（解释器 `outputs/workbench-local/venv/Scripts/python.exe`，内核 `PERFSAGE_NATIVE_LIBRARY=build/perfsage-investigation-delivery-20261014.dll`；默认 `build/perfsage_vnext.dll` 缺 `perfsage_problem_impacts`／`perfsage_problem_totals`，不能跑这一版）：报告投影相关 8 个测试文件 87 passed、2 failed；两个失败（`test_frame_trace_marks_all_supporting_calls_even_when_preview_was_truncated`、`test_java_lock_trace_restores_truncated_marker_from_frame_facts`）在本改动移除后与 HEAD 副本上同因复现，非本次引入。新增行为测试覆盖概览项数等于各帧首条去重数（含一帧多机制、多帧同首条）、结论按影响降序、未知影响排最后、未确认解释不提升为首条、差异分析降序、旧口径逐字段不变。
- 端到端：本机 fixture 经 `adapt` + `_render_projected` 渲染 `/1` HTML 成功，两帧首条不同时概览为 2 项、帧结论编号为 1..N 且与影响降序一致，模板新文案生效。离线 e2e demo（`examples/run_service_generate_e2e_demo.py`）走旧报告通路、不产出 `/1` 概览，因此该入口不能验证本改动；本机无真实 Trace，真实数据效果未验证。
- 全量套件在本工作区不能作为判据：33 个测试文件在 Anaconda 解释器下导入失败（jinja2 2.11 无 `pass_eval_context`、psutil 缺 `heap_info`），且其他窗口的在途改动正在改工作台库表与窗口分析路径（当前树比 HEAD 多 11 个失败，逐项在移除本改动后仍失败）。未重新生成冻结分析输出基线。

### 2026-10-15 P4 控制台持久通知

受控 Source2 生命周期：独立输入命名空间、准备和 unit pins、封存 descriptor 校验及稳定对象锁序；文件发布／回收均退出 SQL。真实原生单元最后消费者完成后回收原始对象，之后统一报告仍可生成；同字节结果别名、旧对象及共享原文件保持。18 passed（82.16 秒），复用补验 4 passed（4.82 秒），最终封存／锁序补验 5 passed（30.17 秒）。对象门下重新核对 pins，旧回收快照不删除重新上传的对象。未知准备 owner 保守保留，真实共享挂载／PostgreSQL 新生命周期未验收；未改 C++、冻结结果或生产服务。

统一报告单元：plan/2 冻结全部用例后的 result-assembly，依赖提交一次查询、引用交付和 descriptor 摘要验证。原单机和节点复用 publish_case_receipts，外存 PopulationEvidence 保持；operation inventory 数值交由严格构建的新 C++ 库。19 passed（73.49 秒），2000 边 envelope 补验 1 passed（2.26 秒）；真实两路原生计算及统一报告通过，核心帧结果和覆盖与原整体任务一致，最终单元门禁／重放／节点清理验证通过。原生 succeeded 映射 completed 修复在运行边界，不改分析状态；基线可选字段测试检查存在性和值。未切换生产库，剩余预算、基线单侧和非法无收据输入及控制台权威门禁保留。

统一结果计数内核：case_checkpoint._extend_diagnostics 的计数／拒绝原因求和交给 DiagnosticCounters ABI 1，小型列借用，支持大整数与有序浮点；Python 删除原求和但保留列表／状态投影。严格构建 build/perfsage-result-reduction-20261015.dll，15 passed（53.11 秒），实际原生单元链路通过；Doctor 识别新 ABI。安装源码与标准构建同步，未重写冻结基线、未切换运行服务；统一报告收尾仍待，未把计数迁移当成全报告交付。

P4 统一结果输入：真实单元结果增加 internal case receipt 引用，保留原 indexed checkpoint 编码；发布核对散列、域、schema 和 header。CommittedCaseResults 按语义顺序逐已提交 shard 解码，核对冻结源人口，不读取 Trace、不相加分报告统计。集中 15 passed（57.33 秒），含实际 C++ 子进程、节点清理后完整派生事实读回和非法引用拒绝，记录 outputs/runtime-case-result-proof.xml。最终统一统计和报告尚待，未改 C++ 或冻结结果，不把分报告当作整体交付。

P4 不可变用例计划：runtime.work_planner 从 TaskRecord 请求引用读取冻结来源、准备元数据、配置与修订，使用原 source_batches／indexed scope ownership，并按键投影目录／inode 片段；coordinator 的实际登记封存入口接通。prepared_inputs 的同一 validate_prepared 同时供计划和节点校验，不复制时间／根因规则。集中 29 passed／1 skipped（36.15 秒），包含两个用例真实 C++ 子进程并发、操作归属、结果对象读取和存储 grants 释放。多单元 LLM／Codrax 全局预算及 baseline-only 测量尚无适配，显式拒绝而非重复额度或忽略基线；整体报告、源对象生命周期与控制台集群权威尚未切换。未修改冻结输出，未把局部提交当作生产完成。

P4 grant 节点驻留：NodeAnalysisCommand 在子进程开门前登记 unit／owner／node／epoch／grant 所有权；NodeWorkspaceStore 在整树停止证明后核对持久记录、workspace marker 及所有后代路径再清理，拒绝未知目录和链接。真实原生结果已写入内容对象后，本地 Trace 副本、DB 和过程目录被删除，结果仍可读取；共享源和外部引擎 workspace 不删除。集中 31 passed／1 skipped（58.87 秒），非零存储额度补验 7 passed／1 skipped（37.06 秒），节点 1 MiB grant 归零、外部 engine-analysis 同额度保持。主机无法创建符号链接的用例跳过，不宣称该主机上的链接验收通过。未修改内核、冻结输出或生产服务；全局工作单元规划、中心对象引用清理和控制台集群组合仍待。

P4 准备元数据节点消费：runtime.prepared_inputs 校验 source／side／目录归属、成功覆盖、用例身份及映射唯一性，流式交付规范化 inode map；acquisition_metadata 是输入装配，不写入冻结配置，调用原 collect prepared 入口与原生分析路径。codrax-trace-unit/3 的实际子进程输出 QQMusic／001／启动范围内的合成丢帧；原目录工具无再调用、原 prepare 行为保持。集中 37 passed（59.83 秒），记录 outputs/runtime-prepared-inputs-final2.xml。源及共享原文件未删除，未替代生产全局 planner／节点存储释放；无需构建新数值库。源码稳定后测试通过，期间合法 engine changed 拒绝及 Windows 深工作根限制单独保留在迁移记录，未重写冻结基线。

P4 节点输入后续：runtime.source_materialization 流式交付对象源，analysis_child 的 trace-analysis 使用原任务 facade／原生内核；节点独占工作区与共享源分离。vnext.source_bindings 校验注册源身份、SHA-256、角色及路径集合，codrax-trace-unit/2 将绑定作为任务装配参数传递，不改冻结分析配置。真实节点子进程与原路径的完整帧 result（包含 continuation）及帧／指标身份一致，集中 22 passed（34.98 秒）。正式用例、操作、inode 及源计划尚未接入，不能从简化输入推导生产集群已完成。先前节点 v1 的 continuation 身份差异保留记录，未重生成冻结基线。

- workbench.job_intents 保存稳定任务／控制修订／动作通知，真实 jobs 继续为唯一任务权威；普通创建、恢复、取消及 attempt 认领使用同事务通知。schema 5 增加通知表及控制修订，不修改分析缓存版本。
- 调度器删除每 tick 全历史取消扫描，改为索引有界读取；升级及启动一次性补齐旧取消意图。引擎运输在 SQL 外执行，未接受／异常保留通知并轮转，锁住的引擎不阻塞后续任务通知。
- 集中验证 81 passed（67.81 秒），公平重投／迁移补验 7 passed（7.89 秒）；UML 02-runtime 的 109 类校验通过。冻结输出、C++ 规则与其他窗口修改保留。生产服务未重启、集群未启用；后续继续节点物化与控制器组合，不把本模块当作 P4/P5/P6 全部完成。

2026-10-15：修复低覆盖 Running 只产生未确认占位且丢失具体点位解释的问题。C++ 负责低于既有高负载门槛的 marker 准入，取消旧 1% 覆盖率上限，保留 API 线索分类并增加通用具体调用线索，拒绝通用绘制包装。共用状态解释入口输出 candidate / 非因果 / 未知影响量，其他状态已确认根因独立保留。新增 inflate 仅解释 450ms 范围 2%、Running 254ms、IO 142ms 的实际原生路径行为测试；不将 9ms 点位夸大为 254ms 负载归因，不变更原始首根因审计身份。

补充：启动等待入口 analyze_state_mix 同样委托 select_attribution_states，复用与普通帧／窗口相同的原生备用状态选择，避免只修复帧入口而遗漏启动。新增占比超过 60% 的未归因 Running 测试和明确 Running 根因保持原选择的对照测试。

本次验证完成：显式加载 build/perfsage-running-marker-final-20261015.dll，170 项 Python 行为测试通过，覆盖特殊点位准入、450ms 混合状态报告、dominant Running 备用取证、启动等待、whole-frame 内核、统计投影及根因 ID 合并。前端 frame_key_evidence 与 frame_scheduler_table 直接执行通过（node --test 的子进程隔离在当前沙箱被 EPERM 阻止，改用直接执行同一测试文件）。结果 outputs/running-marker-final-validation.xml。原生 MediaCodec 同证据前后对照返回完全一致；微基准见 outputs/running-marker-native-performance.json，仅为小接口调用测量，不代表端到端性能。首轮新包装过滤测试发现的 Choreographer 前缀长度错误已修正，最终库复验全部通过。没有替换工作台默认动态库或重启服务，运行环境需要重建／加载包含新增原生接口的库。

2026-10-15 IO／细碎 Running 修正与官方 IO 文档核对完成：
- 文本 filemap 按完整半开分析范围、同线程收集，dev/ino 不依赖 io_map；真实 IO 调度事实即使文件字段缺失也不再整体变成原因待确认。所有文件预算继续由原生分配器估算。
- 取消 running_marker_clue 报告根因。新增原生全量已测量函数组机制聚合，仅明确 API 家族命中且累计达既有补充耗时门槛时，追加一个具体机制根因；普通 inflate 诊断不能冒充机制，未覆盖 Running 不分摊。已确认 IO 优先展示，统一根因 ID 去重。
- 官方资料从 OpenHarmony developtools_smartperf_host 仓库 API 读取并与源码核对，留存在 outputs/trace-streamer-io-research：smartperf_host/trace_streamer/doc/des_tables.md、ide/src/doc/md/quickstart_filesystem.md、quickstart_bio.md、parser/ebpf_parser/file_system_data_parser.cpp、bio_latency_data_parser.cpp、table/ebpf/* 及官方 SqlLite.sql.ts。FileSystem/BIO 需要相应采集插件，路径为字典索引，不能把 file_id/fd/path_id 当作 inode。文档的 read/write 无路径与具体源码可带路径需按实际导出判断；当前本机 bio 表列名为 path，官方部分 UI 查询仍用 path_id，不可不检查 schema 就照抄。PerfSage 当前尚未读取这两类 eBPF 表，不能泛称官方工具没有 IO 文件能力。
- 新原生库 build/perfsage-frame-io-mechanism-20261015.dll 已构建并显式加载验证；核心 142 项通过，官方适配针对性 2 项通过（XML 分别为 outputs/frame-io-mechanism-core-final.xml、frame-io-mechanism-official-final.xml）。全套混合运行遇到 Windows 进程管道 WinError 5 及 SQLite fixture KeyboardInterrupt，未宣称全量回归通过；独立针对性用例全部通过。没有更新冻结基线。100 个函数组机制扫描与 Python 投影微基准中位约 0.4481ms／调用，不代表端到端性能。
- 本机官方二进制的文本 filemap 探针：绘制帧导出成功，filemap 计入 other/not_supported，无 dev/ino 字典记录；仅证明本版本的这个通道未导出，不外推到 eBPF 或其他版本。没有自动打开报告、替换默认运行库或重启服务。

2026-10-15 Trace Streamer 文件 IO 接入及真实 Trace 验证：新增 trace_streamer_io.py，读取官方 FileSystem/BIO 路径字典，已知路径直接使用并跳过 io_map 工具。fd 路径绑定由 state_queries.cpp 原生内核处理同进程打开完成、关闭、复用和失败操作，不在 Python 重写该决策。直接路径/同进程跨线程/窗口前历史/跨进程隔离/关闭复用/未完成打开/BIO 两种列名/重复来源优先级/IO 根因保留共 41 项相关测试通过，显式使用 build/perfsage-official-file-io-20261015.dll；结果 outputs/official-file-io-validation.xml。

真实数据证据保存在 outputs/official-file-io-real/result.json（不提交实际 Trace）。既有官方导出源由原运行 import.json 核对为 record_trace_20260929102121@141-174197374.sys，大小 158501497 字节；实际 D-IO 2833 条，累计 788555204 ns，两张 eBPF 文件明细表均 0 行。应用 TID 15356 的真实 D-IO 区间保持 supported/io_blocking，不编造文件路径。donghu.ftrace 的 Choreographer#doFrame 641508 前序加本帧范围内，同线程 348 条 filemap 得到两组原始 dev/ino（232/116 次），native 分摊 IO 总量 13.807ms，未使用 io_map；这是 selected_state_io 的文件通道验证，不宣称 IO 成为该整帧的首要根因。现有真实输入未包含 eBPF 文件明细，因此尚不能用这些真实输入证明官方文件路径正例，不能把模拟数据库测试称作真实 Trace 正例。没有重启服务、替换默认库或打开报告。

最终来源完整性补充测试 outputs/official-file-io-source-validation.xml：11 项通过，同文件去重、不同文件保留。公开 iter_resource_events 的原始事件契约保持，新增文件元数据只经 iter_fact_events 类型化内部通道输出，避免给原 body 消费者注入缺 body 的记录。

2026-10-15 F05 公开锁点位源码核验与局部原生迁移：官方 ART android-16.0.0_r1 commit ed6c006bd06ae060bd9698fd2cb25c4865512ec3，monitor.cc 和 base/mutex.cc 三段字面摘录通过 evolution.SourceVerifier（固定 blob／行号、禁止懒取）。发现 monitor 数字由 GetTid 生成，旧元数据却标 owner_runtime_id；有意纠正为未映射的 owner_reported_id 文本及明确身份待版本核实，不直接转 Linux TID。原始首根因／预算／排序／影响量不变；旧保存结果仅保留旧字段读取，不重新解释。

新增 perfsage_lock_markers 批量 C++ 解析类型、锁名、显式 owner 和位置字段，Python 删除重复解析，仅装配／投影及关联既有活动节点，缺符号要求重建，不默认回退。锁证据原 list-membership 去重为 O(n²)，改为保持原顺序的哈希投影去重；同 10000 条独立等待的局部计时为 8.3212862s→0.2054774s，不代表整任务提速。完整模块一次集中验收187项通过，outputs/public-lock-marker-accepted-validation.xml；初次新报告测试缺 evidence 输入字段已修复，未弱化业务预期。原生库 build/perfsage-public-lock-markers-20261015.dll 构建成功并显式加载。UML114类验证通过。

两份现有 Trace 的32个公共机制范围保持一致（outputs/public-lock-marker-source-probe.json）；通过实际文本解析与新内核还原锁记录分别14／84条，其中显式 owner 9／54条，未映射 monitor 数字3／0条。原质量诊断308／22保留。此验证不是完整报告等价、设备锁所有权真值或4000份吞吐验收；未补造 futex 依赖链、区间持锁或缺失版本映射。没有默认库替换、服务重启、模型调用或自动发布。F05仍为部分完成，其他窗口修改保留。

2026-10-16 锁持有者等待链闭环：C++ public lifecycle source 新增 locks ABI 1，源注册校验显式owner、进程／线程生命周期、连续真实等待及owner唯一唤醒，再按窗口／祖先排除／预算输出锁依赖。Python只装配源列和通过原callback交付owner事实；新场景family2进入原生scenario与investigation tree，Running／Runnable／D／IO／上游锁或IPC复用原能力，不伪装IPC、不复制根因规则。证据限定为采样owner与实际wake对应，不证明整段持锁或锁对象，未知命名空间不推断。原第一根因保留；query缓存有意更新为trace-query/27-native-lock-wait-chain，原解析事实／官方导出版本不变。

循环验收实际发现Sleep子事实交付未传播_skip_scenario_evidence，会重新进入场景并开启新预算；已修复标记传播，保留旧Sleep自身预算。无锁不装额外actor／wake，有锁仅交付锁调用方wake；源内紧凑索引排序和前缀结束二分，不跨帧重复打包全Trace。288项集中原生路径验证通过（18.36秒），outputs/lock-chain-release.xml；UML114类检查通过。库build/perfsage-lock-wait-chain-20261016.dll已构建并显式加载，尚未切换默认库或服务。

两份现有ftrace抽取14帧首根因逐项一致；新旧有界分析耗时0.849／0.173秒对0.730／0.129秒（outputs/lock-chain-real-release-comparison.json），增加约0.163秒，首次运行反向波动也保留，不宣称端到端加速／性能无回退。两份输入缺合格owner宿主身份或wake不符，未虚构真实正向锁链；正向闭环由实际C++路径合成测试覆盖。10000锁源注册约0.455秒、1000单范围查询约0.104秒仅局部基准。完整边界／复现入口见docs/lock-wait-chain-implementation.md。其他窗口的SYS/fact-store改造与当前库整体源码一致性不在本模块验收声明中，未覆盖或回退其修改。

2026-10-16 P5／P6锁等待自演进试点：停止扩展内核，复用现有原生handler，接通源码增量扫描、研究包导出／结构化结果导入、源码证据核验、不可变能力包、冻结候选代码验收、授权审批、组件版本选择、作业快照、缓存隔离及通道回退。适用范围绑定组件仓库、精确commit、采集语义与宿主TID命名空间；未知／缺失映射不启用新增锁能力。运行时不访问Git、模型或可变通道；无演进配置时保留既有显式legacy行为。未知handler只产生不可执行的实现交接请求，不冒充自动完成新C++代码生成。

本地试点outputs/lock-p5-p6-delivery-20261016实际扫描2个ART源码文件并导出2份研究包，使用已有核验材料生成包e932a7e68796ad4796d99204c6facf5f9861d0cfa46cdc756e2f20c44dd2b233；原生行为、反例与局部性能检查通过，尚待授权staging审批。真实模型调用0次，未配置模型API、未取得真实独立质量验收、未激活正式通道或切换服务。独立质量报告登记仅校验绑定与授权，由指定审核人担保外部真值，不能把普通回归或模拟报告称为独立质量证明。92项集中验证全部通过（104.626秒，outputs/p5-p6-final-handoff-validation.xml），其中生产质量门禁仅用合成报告验证流程。

试点曾因并行窗口修改源码使一致性检查失败，保留失败收据，随后改为独立不可变候选副本，未削弱完整性门禁；同时修复扫描器漏掉ART .cc与ATrace点位的问题。架构契约、迁移操作说明和UML权威模型同步更新。此轮不是新增内核算法、全仓构建／完整控制台发布或4000份真实吞吐验收；其他窗口修改未回退、未提交。

2026-10-16 首次锁机制基线：按用户修正，先读现有源码而非等差异。公开获取并固定AOSP ART／Bionic／kernel以及OpenHarmony Ark／musl／FFRT／kernel七组件，在明确路径范围内完整盘点104文件、430连续源码片段；清单552a2b4dc75ac63014ffe7d7380c445055ea0dba0f19b3fe17df5967604edc74。无marker文件同样入队，所有选定普通blob可读；不宣称覆盖整个AOSP／鸿蒙所有锁机制或商用构建。baseline配置的once/watch不再误走增量或已有handler种子。

复用config/perfsage.local.json实际DeepSeek研究端点，密钥不写入状态或输出。14次真实请求，11个结构化提案经字面源码门禁，3个格式失败保留账本。首次失败说明旧提示没有完整限制机制ID和claims字段类型；改为研究/3引用冻结证据编号、宿主补全版本和原文，未放宽因果准入。源码门禁另发现splitlines吞掉块尾空行而误拒绝准确源码，已保留空行并兼容一个文本终止换行，反例仍拒绝。原子无覆盖发布修复并行读半写JSON；批量入账消除每片一次磁盘事务。没有修改冻结分析预期。

外部实现Agent为本次Codex：核验模型提案并纠正过度推断，实际新增bionic_pi_owner_wait_chain_v1。C++仅新增精确PI owner marker解码与独立注册符号，复用同一add_observed_locks准入、等待／wake索引和上游调查；Python只负责版本准入、事实传输与路由。真实端到端正例曾暴露查询入口漏送pthread场景，修复前首个集中验证68通过／1失败记录保留；修复后pthread模块17通过，集中120项通过（101.55秒，outputs/lock-baseline-final-validation.xml）。新增库build/perfsage-lock-baseline-20261016.dll严格构建并实际加载，SHA256 8bbce4cafea74111a5639e4a1b123f27d66b05746bcc2044d3cefbafee3c5911。

源码研究candidate 96aaf265e03a2aa72646f1ab3b6a8f24310faa354b3c9693f7a96ed2a3172459已通过deliver_lock_baseline绑定Agent复核、冻结候选、实际原生行为／反例／局部性能检查并保存交付收据，不是重新包装旧ART能力。2000锁源注册0.1604秒、100次查询0.00946秒为局部合成验收，不是实际Trace吞吐。完整基线仍未研究完：首批11项处置为1项新实现、2项所查片段无可观测新规则、8项需补齐上下文／Trace证据。其余419片段尚未研究，不能把库存完成当机制完成。鸿蒙task GID／TID及没有owner发射的代码明确不生成推测锁链。当前新能力需精确Bionic构建映射和审批才启用；旧legacy／ART包不启用，不自动替换默认库、重启服务或发布。没有真实设备PI正向样本、独立质量真值或4000份验收声明，其他窗口修改保持。

## 2026-10-18 RS1资源方案

纯输入计算与变换留在native/unit_resource_solution，源码读取/身份验证复用OptimizationEvidence，既有advisor负责准入/组合，报告只投影。无Python规则、无新查询/资源副本、无额外配置。原首根因与统计按旧库严格对照验证，实际边界与结果见[资源方案](native-resource-solutions.md)。

## 2026-10-18 RS2接口冻结

本阶段只为并行开发建立已验证职责的编辑边界：将列表、IO、图片现有策略移至独占
模块，原ResourceSolution保留兼容组合职责；通用只读调用匹配、门槛/装配提取为窄support，
列表特有Running并集留在列表模块。未增加类工厂、配置框架、根因表或Python计算。
来源核验、准入与策略仍各负其责，方案知识/事实缓存身份不变。原始工作树快照和源码
hash记录于outputs/rs2-bootstrap-20261018；[接口与编辑权](agent-tasks/resource-solutions-rs2/interface-freeze.md)
已交接。标准构建已列入三个模块；尚未编译/行为回归，待所有专项交付后由Agent 4
集中验证，不能将接口拆分本身视作已证明SOLID可替换性或整体完成。

### 2026-10-18 RS2公共证据输入与源码核验（Agent 4）

Python受控输入模块只做显式附件绑定、限额读取、原始字节保留和紧凑引用；C++依旧
独占事实、机制、策略和准入。共享SourceSnapshotVerifier承担同字节hash/词法块核验，
OptimizationEvidence保留来源/构建/作用域/策略组合，专项不各自复制文件读取器。
无证据路径的分析身份保持不变，可选资料错误只记录缺口，取消不吞掉。
参见[实现和待验收](agent-tasks/resource-solutions-rs2/evidence-intake.md)。代码及新增测试
尚未构建/运行，不将接口分离或静态检查宣称为行为可替换性证明；等专项后集中验证。

### 2026-10-18 RS2集中集成与行为边界

三个专项交齐后，Agent 4接通原生IO索引及共享元数据输入、两组原生smoke。策略共用
来源/源码核验、责任线程、贡献门槛和既有结论ID，不在Python实现diff/读取/像素决策。
真实输入对照发现精确解码扩大旧IO测量和质量计数，按LSP修复为新族独立证据、旧投影
保持原字段/端点规则；没有更新冻结基线。原首根因/统计由逐字段对照验证，不能只看
编译或模板文本。过程失败、环境依赖、实际验收及遗留问题统一见
[RS2集成记录](agent-tasks/resource-solutions-rs2/integration-results.md)。


### 2026-10-19 登录页默认账号与密码长度

取消密码 12 字符下限，统一保留非空与 1024 字符上限；同步注册、改密、账号管理及助手重置入口。
默认账号 guest / guest123 在首次正确登录时通过原认证服务按事务创建，登录页提供凭证与一键登录。
serve 和首次自行注册不再强制预先 init；已有同名账号和默认身份的后续密码、停用状态保持有效。
无分析规则、C++ 内核、冻结基线或跨语言接口变化。行为验证覆盖首次登录、短密码、并发创建、
同名账号保留、改密及停用；具体测试结果见本次交付说明。

本次验证：认证、注册、Web 与 CLI 共 38 个用例通过（含修正测试辅助函数后的注册组重跑），
真实前端默认登录按钮的请求与会话交接检查通过，JavaScript 语法和差异空白检查通过。
使用 runtime/venv；Windows 沙箱下 pytest 的 mode=0700 临时目录不可访问，测试启动器仅在
本进程将其改为继承 ACL 的 mkdir，产品代码不受影响。未更改任何冻结分析基线。


### 2026-10-19 首次一键部署的原生内核门禁与默认登录

部署属于 Python 运维编排。start 和 update 复用 native_deployment.build_native 的构建、
加载校验和原子发布；update 原有参数、备份与失败保持停服约定不变，首次部署额外运行
原生 smoke 并以 perfsage 账号验证加载，之后才启动及健康检查、启用开机启动。
移除首次用户计数/交互 init，沿用 Auth.login 的默认账号延迟创建，不复制认证逻辑。
首次构建失败保留日志和 pending 标记，重试不能因已有配置或旧库存在而跳过验证。
Linux 发布包补齐共用部署模块、原生 smoke 源码及所需合成 JSON 夹具。
不修改 C++ 决策、ABI、缓存版本、冻结分析输出或已有私人配置。Windows 主机不具备可运行
Linux/systemd 的环境，真实 Ubuntu 服务、Nginx、ELF 加载及跨机访问仍需现场验收；测试结果另记。

验收：首次部署/更新/源环境/渲染/默认登录第一组 74 passed；增加失败重试、发布包和
编译驱动检查后的第二组 47 passed、1 skipped（仅 Linux 实机驱动用例）。两组有重叠，
不相加为独立用例数。Windows 实际原生构建与全部 16 组 smoke 通过，生成库 ctypes.CDLL
加载通过；本次构建 279.867 s，73 个生产对象均通过依赖扫描后命中缓存，16 个 smoke 对象
中重编 1 个。产物在 runtime/build/deployment-check-20261019，不纳入 Git，不替换服务库。
pytest 启动器仅对测试进程绕过 Windows 沙箱 mode=0700 临时目录 ACL 问题，产品权限不变。
真实 Linux 编译、perfsage 服务账号 ELF 加载、Nginx/systemd 与外部访问尚未在本机执行。


### 2026-10-19 上传分块权限等待与 HTTP 响应隔离

用户现场反馈约 200 MB Trace 在 9% 左右出现网络断连提示，未取得现场服务/代理日志，
不把该比例当作固定大小限制或已证实的服务重启。检查发现上传分块在 ASGI 事件循环中
同步查询会话/权限；以事件同步的并发测试复现查询等待时 /health 也无法响应，修复前
测试超时。现将每块的原会话/权限检查和写入放到同一次线程池调用，仍逐块重查，不缓存
授权、不更改配额、不调整 Nginx 超时，也不触及 C++ 分析职责或冻结输出。
上传请求发生网络错误时提示 upload_interrupted，保留已接入数据，不自动重放 POST；
响应明确的容量错误、会话错误和版本不一致仍沿用原错误。上传中断日志仅记录 request_id、
received_bytes、error_type/code，不记录文件名、路径、Trace 内容或凭据。现场根因仍需
结合 nginx-error.log、service.log、systemd/内核退出记录核对。

验证：新增并发用例修复前在健康检查 Future.result 超时，修复后通过；上传相关 API、
容量、撤销/清理与输入回归 37 passed（118.46 s）。真实前端 XHR handler 的 9% 断线
模拟、容量响应、健康恢复及禁止自动重放检查通过；JavaScript 语法与 diff --check 通过。
未拿到现场日志，不将这些用例宣称为现场 200 MB/9% 断线的完整根因确认。


### 2026-10-19 c42d8e81 任务缩略图的保存证据投影修复

定位本地 job-4d550bf30fb14273957fd7bbc42d8e81：窗口主结论为 function_load/measure，
函数聚合保存 source_call_ids=[991,1425]，已有预览保存两次调用；旧标记逻辑却要求聚合
提供逐调用 start/end，导致零标记。窗口预览替换帧图后又丢弃主结论标记，前端因而只留下
部分状态。另有 RenderThread aosp_frame_context_components 未参与窗口图，原生已关联的
Buffer／合成／Fence 片段未显式作为展示上下文保留。现共用已有报告标记和相对时间投影，
按调用 ID/TID 定位，并保留已选择的流水线与父调用栈；不新增查询或 C++ 业务规则。

第一窗口的提交关联只显示已有路径，不与 UI 伪连；第二窗口的原生记录明确未观测到
Present Fence 等待点，两窗口也没有已保存 CompThread 关联范围，图中明确披露缺口。
不为满足泳道数量伪造线程、调度或送显结论。真实结果的修复版报告在忽略的
outputs/c42d8e81-preview-fix-20261019；原任务 result.json 和已发布 HTML 保持原文件，
未打开报告，不提交真实 Trace/私人配置。真实报告投影与前端 SVG 验证及合成回归另记。

验收：合成窗口证据、Sleep 子链范围、冻结适配契约与失败窗口 20 passed；三套前端
frame_trace_conclusion_focus、frame_trace_evidence、frame_trace_preview_integrity 检查通过。
真实任务窗口 0 恢复 function:991/1425 两个 measure 标记；显示主线程、两段已保存
RenderThread 工作及原生关联的生产/消费/合成/Fence 轨道。窗口 1 保留主线程与
RenderThread，并明确 Present Fence 未记录。真实数据经当前投影后，原有结论字段的
名称、顺序、影响、状态均与原报告一致，overview 完全一致；当前报告另补既有保存的
state_hypothesis/function_detail/merged_explanations 元数据，不改原字段。result.json
SHA-256 验证未变；SVG 经本地栅格化检查，不打开报告，不更新冻结基线。

### 2026-10-19 启动报告空结论说明

本机启动任务的各候选均为 insufficient：makeApplication 实测 66.181 ms，当前
整个 675.139 ms 区间对应的原生阈值为 67.5139 ms，另外存在调度覆盖缺口。旧报告仅
显示 supported 主因，导致主要耗时、问题和根因详情均空白。报告投影现保留未确认状态、
原生准入原因、已测影响、阈值和缺口，明确为调查候选，最多五条，原生顺序及首因去重。
不将候选升级、计入已确认根因统计或画成确认根因证据；未量化不填零。

本轮是发布职责中的可见性修复，无 C++ 规则、阈值、原生 ABI 或缓存版本变更。
29 项原生／报告回归通过。使用已注册真实结果验证线上 artifact_response 重新投影，
原始 analysis.json 和已发布 report.html 保持哈希不变。只刷新在线报告即可展示新说明，
无需重新分析 Trace；另存验证页面未自动打开。验收见 outputs/startup-empty-conclusions-20261019。

### 2026-10-19 启动报告桌面关联状态展示

用户补充内部报告没有桌面点击关联状态。报告投影发现旧结果可将桌面关联仅保存在
observation，现仅在顶层字段不存在时原样恢复该已存事实；缺字段不判定未关联。
单侧概览及逐次详情显示“已关联／未关联／待确认／记录未提供”，并区分点击已关联
但响应终点未观测。explicit_bundle 不再误标为时序兜底。无新查询或内核规则，
无需重编 C++，继续使用上一轮实际验证的原生构建。33 项含原生组合与报告投影回归通过，
不修改真实输入、已有历史报告或冻结基线。验收与本机部署收据分别见
outputs/startup-desktop-status-20261019 与 outputs/workbench-local/deployments/startup-desktop-status-20261019。

### 2026-10-19 启动桌面响应与结论缩略图

原生范围规划补齐唯一点击关联后的桌面响应端点。鸿蒙使用首个桌面 ReceiveVsync 内事务、
唯一有效 RS 消费、同进程同 VSync Render／Commit 和精确 Fence 等待；Android 使用明确
桌面包名对应的唯一进程及完整 swapBuffers，明确兜底而非物理送显。输入分发进程不得
当作桌面。卓易通使用相同鸿蒙解析，正反例通过实际 native ABI 验证。

启动报告复用共用根因证据标记；原生预览去掉额外同期主／渲染线程唤醒枚举。前端阶段图
只显示显式结论关系及已保存流水线证据，不按端点或连通线程扩展。缺证据不标注成已支持
的根因，完整分析事实不变。已保存响应证明作为小片段投影，不补造箭头。

集成时修复可选 application_frame 缺失的空对象访问；两项旧 Fence 预期按本日已确认的
selected_frame_and_linked_pipeline 口径验证：长帧不归因未关联 RS 批次，短帧保留原调查。
未重新生成冻结基线。

最终原生完整回归 112 passed，桌面响应专项扩展 8 passed，6 组前端验证通过；本机真实
AOSP 输入回放响应 65.101 ms、之后首帧 610.038 ms，原始首因机制／状态／影响统计一致。
最终单次原生回放 60.014 秒，仅记录该输入，不能外推 4000 份吞吐。原始 Trace 与已发布
历史报告未修改，未自动打开报告。内部卓易通真实输入不可访问，其桌面匹配缺失与端点
缺失仍待用户区分。构建、回放和部署收据见 outputs/startup-response-focus-20261019 与
outputs/workbench-local/deployments/startup-response-focus-20261019。

### 2026-10-19 Fence RequestNextVSync 与所选长帧

按用户确认收窄长帧调查范围，保留短帧多帧模式；原生复用完整 Binder 服务反查，
补充连续调度唤醒关联及完整 RequestNextVSync 阶段，接入共用根因内核。
Python 报告只投影保存阶段和 IPC／唤醒时刻，不重新判定根因或实际送显。
验证使用合成 Trace；内部案例不可提供，不能声称已在该内部 Trace 上复测。

验证完成：Windows Clang 实际构建 runtime/build/fence-request-chain-20261019/perfsage.dll，
16 项 C++ smoke 通过；98 项相关 Python／原生端到端回归在 26.52s 内通过，
前端结论聚焦 Node 测试通过，UML 接口及渲染校验通过。未重生成冻结输出基线；
原 shader_compile 首因名称断言保持通过。新增合成正例包含多级 Binder、多级唤醒，
以及中转 38ms、末端 RequestNextVSync 0.5ms；反例覆盖断链、再次睡眠、
RenderThread 歧义及半开区间边界。窗口独立提交摘要保留原始事实，不混入长帧结论。

实际 DLL 路径及全部源文件 SHA256 再次核验通过。三次合成端到端测量（含文件生成、
原生解析／查询与结果投影，非受控设备基准）：IPC 链中位 335.18ms、4 个查询范围；
100 帧重复编号中位 217.45ms，仅查询选中主帧和关联渲染共 2 个范围。记录位于
tmp/request-performance-20261019/verification.json（本地临时产物）。没有 4000 份真实
Trace 吞吐基准或 Linux 构建结果，也无法对用户未提供的内部 Trace 复测。

### 2026-10-19 Fence 最终首条统计与 IO dev/ino 次数

总览与帧页共用已发布首条，消除补充前摘要和最终列表的入口差异；C++ 继续负责
数值去重和累计。IO 取证继续既有原生范围，缺失对象计数不再默认 0，共用说明
优先已知路径、其次精确 dev/ino，原始未记录状态保持。内部案例不可提供，使用
合成 Trace 和只读保存结果验证，不提交内部数据，不改其他已有未提交工作。

### 2026-10-19 启动独立贡献准入与实际部署

用户明确要求启动与帧不共用总时长 10% 门槛。直接修改共用 C++ 调查组合点：
启动采用 10 ms 实测贡献下限，函数独占 Running 选择不再要求整个启动 Running
的 10%；等待分支、绝对校验、补充解释合并和优化建议共用目标策略。
帧仍使用半开范围 10% 向上取整；覆盖完整性、因果证据、原始首因名称及优先顺序
保持。Python 只补原因文字，未实现业务回退。内部 C++ 依赖请求扩展，旧 C ABI
帧布局保持，契约与 UML 权威模型及生成图同步。新头文件接入安装源清单。

Windows Clang 最终实际构建及同生产对象的 16 项 C++ smoke 通过，最终 DLL
206 项回归通过（含无调度证据反例、启动 10ms 边界、不同总启动时长、普通帧
10% 边界、补充优化建议与报告契约），两组前端 Node 验证与 UML 校验通过。
4 项 Buffer／丢帧用例在更新前 DLL 同样失败，明确排除并保留失败记录，未更新
冻结基线。额外 8193 份重复收据压力测试在首项占用约 6.16 GB 时停止，未完成，
不计入通过数；原生 smoke 已覆盖既有取消与依赖边界。

189aba24 对应真实输入最终回放：makeApplication 原始 function_detail 和
实测贡献 66.181 ms 保持，准入从 insufficient 变为 supported，门槛 10 ms。
响应 65.101 ms、响应后首帧 610.038 ms 不变；这是明确业务变化。
最终回放 70.010 秒，期间并行回归，非受控性能基准；同一小型合成启动各三次
预热后测量，中位耗时旧 DLL 49.742 ms、新 DLL 49.941 ms，不能外推 4000 份吞吐。
构建、测试、失败对照和性能记录位于 outputs/startup-absolute-admission-20261019。

本机服务切换为 runtime/build/startup-absolute-admission-20261019/perfsage.dll，
SHA256 a92da2cb5b137ebaf652abe13dac02de5410959ab0c7783ccddebdec73a92d1f。
重启后再次确认加载身份、源快照及 HTTP 健康；114 个任务、1 个用户、37 个数据集、
35 个资产和项目数量保持，部署配置未变。收据及切换前 DB 备份位于
outputs/workbench-local/deployments/startup-absolute-admission-20261019。
旧任务与历史报告未改写，需重新分析才能采用新判定；不自动打开报告。

本轮验证：runtime/build/fence-overview-io-20261019/perfsage.dll 构建和 16 项原生
smoke 通过；108 项相关回归通过（33.62s），末轮未知首条／IO 对象等 20 项重点
检查通过。原始根因和冻结输出基线未重生成。合成 filemap 无路径案例验证
dev 8:0 + inode 0xffffffffffffffff 两次事件，缺对象案例 count=null；已保存
路径优先及空 ino_text 对应已知 inode 0 也有行为覆盖。

4000 个保存窗口的紧凑总览投影三次为 51.66／46.13／47.59ms，中位 47.59ms；
五个首条类别各 800 个窗口、共 4000，未查询或复制 Trace，不代表真实 4000 份
Trace 的端到端吞吐。当前本地服务由同时更新的 startup-absolute-admission 启动，
运行 DLL 的全部 C++ 源 SHA256 与本轮已验证构建一致，并复核当前报告源码、首页
和 /health；没有再中断该已加载本轮修复的服务。部署核验记录保存在
outputs/workbench-local/deployments/fence-overview-io-20261019/verification.json。
内部数据不可提供，未宣称内部案例已复测；用户需重新生成报告或重新分析验证。

### 2026-10-19 启动函数下钻与全状态深度明细

核对确认启动本已通过 all／deep 调用共享 C++ 调查，浅层观感来自只展示首条
函数和压缩状态文字。本次在原生 VerdictProjection 的现有独占负载排序上附加
有界 workload_details：代表性调用路径、叶子／扣除子调用后的自身负载、调用数、
独占／包含子调用 Running 和源引用。共用 Sleep 子调查也携带相同明细；不另写
函数计量、优先级、CPU 调度、唤醒链、D 或 IO 规则，不扩大原查询范围或预算。
保留原始首因、顺序、统计及普通帧输出，启动独立 10ms 门槛继续生效。

报告投影保存的原生证据，完整呈现 Runnable 目标优先级／同期运行线程、Sleep
逐层阻塞线程与末端问题、锁 caller 和 IO 路径／dev/ino／次数；未记录的信息保持
未知。补充结论保留 priority_detail、sleep_detail，修正原生 selected_priority 字段
在共享文字中丢失的问题。代表路径不意味着同名函数全部调用都有同一祖先，
父子工作和等待影响不可相加。无更深点位时明确标出自身负载，不编造叶子函数。

最终 Clang 生产对象构建和 16 项 C++ smoke 通过；218 项回归通过，另 4 项前轮
已确认旧 DLL 同样失败的 Buffer／丢帧用例明确排除，未修改冻结基线。新增 12 项
行为测试涵盖多层函数、父级自身占用较高仍保留叶子证据、异步点位不充当叶子
CPU 工作、多级 Sleep→Running／Runnable／D／IO、原生调用路径与报告只读转义。
两组前端 Node 及 UML 模型／生成图检查通过。

真实输入回放 48.254 秒，makeApplication 原实测贡献 66.181ms、首因及原字段保持；
新增路径 bindApplication→makeApplication，明确是扣除子调用后的自身负载。
已记录子调用没有达到 10ms 的更细工作，不能把 66.181ms 转移到某个小叶子。
响应 65.101ms 和响应后首帧 610.038ms 不变。1000 个合成子调用的三次预热后
端到端中位耗时为旧 DLL 549.718ms、新 DLL 607.333ms；这是非受控局部测量，
不宣称无性能变化或达到 4000 份 Trace 吞吐目标。产物见
outputs/startup-deep-details-20261019，未提交真实 Trace、未自动打开报告。

服务已切换为 runtime/build/startup-deep-details-20261019/perfsage.dll，
SHA256 2db47af2988c87e4d60149730ebf05afa7e8e59fdd5ecbcbd121c561a9fe20bd。
确认加载身份、配置不变、114 个任务及用户／数据集／资产数量保持、HTTP 健康。
部署收据及 DB 备份位于 outputs/workbench-local/deployments/startup-deep-details-20261019。
历史保存结果未改写，新的原生调用路径明细需要重新分析。


## 2026-10-19 Fence 应用负载选取修正

用户要求每份 Trace 先按应用主线程负载确定待分析应用，排除 Anim 等明确系统回调。
C++ ScopePlanner 按来源／平台缓存整份 Trace 的实际 Running 总量，降序选择、同量按
TID 稳定排序；帧回调和已知应用主线程名录共同提供候选，缺帧原生内容客户端仍可
参加。明确系统线程、已证明非主线程排除，显式 TID 保持优先。反查、时间回退和
内容生产者都受选定应用约束；没有该应用的窗口帧不借其他应用。根因仍走共用内核。

实际调用路径验证：最终原生库 80502c4f3905a2195035d22db986137ac3cd4518c64081c3f20d696c68bb6ae1，16 项 C++ 冒烟通过；
89 项 Python ABI／报告回归通过，包含 17 项应用选择用例及鸿蒙原生 NativeWindow
双独立生产者兼容性。契约、ScopePlanner UML 及迁移记录同步；不重生冻结基线。
100 个合成同 Trace 窗口三轮对照中位数：原库 9480.24 ms，新库 10185.18 ms，
约 7.44% 增幅；代表帧和原首根因字段一致。此数据包含完整分析和
重复窗口报告投影，不是 4000 份真实 Trace 吞吐验收，也没有内部实测数据验证。
本地服务已无活动任务后切换，/health 与首页 200，新进程加载上述已验证原生库。

### 2026-10-19 卓易通窗口桌面关联缺失

用户内部实测报告显示“记录未提供”。使用合成 Trace 在更新前生产 DLL 复现：
窗口自有应用工作能找到帧，但 observation 没有 desktop_association。修复直接进入
C++ ScopePlan：窗口兜底与显式线程补齐关联，自动卓易通与窗口共享同源、双向唯一
点击匹配；明确目标包名不符不得退化为其他应用的时间匹配。重复窗口按原线程／
激活身份去重，自动发现的其他候选参与歧义判断。窗口开始晚于生命周期时，可保留
唯一重叠自动启动的既有桌面证据；用户范围保持，响应在窗口前时不发布负时长。

已有桌面→事务→有效 RS 消费周期→Fence 端点仍由同一原生实现验证。没有端点
证据只记录已关联，不能将点击本身视为响应完成。报告展示匹配／未匹配／歧义，
并保留桌面点击总数及当前应用候选数，区分未检出点位与匹配失败。Python 不查
Trace、不猜桌面身份、不重算时长。源窗口索引复用，无整 Trace 阶段复制。

最终生产 DLL 的 243 项回归和同生产对象 16 项 C++ smoke 通过，包含 8 项新窗口
边界测试及最新 Fence 应用选择的 17 项行为用例；4 项前轮已确认旧库同样失败的
Buffer／丢帧用例明确排除，未更新冻结基线。默认关联配置缺失的初次实现异常已
通过实际 ABI 回归定位并修复；失败构建没有部署。Node 启动／缩略图及 UML 校验
通过。20 个同源重复窗口预热后三次端到端中位旧库 3345.586ms、新库 2335.157ms，
桌面关联由缺失变为 20/20 matched；非受控合成测量，不能外推 4000 Trace 吞吐。

构建、失败复现、测试与性能产物位于 outputs/window-desktop-association-20261019。
本次只能验证合成卓易通链路，用户内部 Trace 不在本机，未宣称其真实案例已复测。
新库 SHA256 a2bdf16db32968f4161ed8d843eb56519e3c75bf3fdbcfd1c65cf8675114cc63；
核对前一服务原生源快照，除本次 unit_scopes.cpp 外全部保持，保留最新 Fence 修复。
本机部署记录位于 outputs/workbench-local/deployments/window-desktop-association-20261019。
旧保存任务不改写；内部环境须更新 C++ 内核并重新分析才能得到新关联结果。
# 2026-10-19 SYS annotation prefix compatibility

Input adaptation remains in Python; bounded container recognition is implemented once in C++ sys_decoder and shared by production fact building and the new header-offset C ABI. Recognition checks the first 1 MiB, at most 64 candidates and 4096 sections per candidate, requiring a complete section chain with formats and raw pages. A recognized header with a corrupt body is still rejected. Original byte references, input budgets, ordinary cache identity and analysis decisions remain unchanged. Contracts, migration notes and the authoritative UML model were updated.

The supplied local marked and unmarked files are currently identical (130,768,750 bytes). Their leading type-33 section is valid metadata already skipped by the existing parser; it was not treated as a reproduced malformed prefix. The new compatibility was verified separately using JSON-prefixed copies.

Validation: 32 parser tests passed, including JSON/binary padding, false headers, corrupt bodies, both event readers, time bounds and original filemap byte offsets. Production native parsing of the real input and a copy with a 66-byte xxxxJSON prefix produced identical 2,341,843-event measurements, clocks, identities and coverage. The original SHA-256 remained unchanged. Independent fresh-cache runs took 28.663 s and 23.696 s; these sequential observations do not establish a speedup or 4000-trace throughput. Summary: outputs/marked-sys-20261019/real-validation.json. Private traces were not committed.

The accepted build outputs/marked-sys-20261019/valid/perfsage-marked-sys.dll was used for those checks. Broader regression produced 276 passes, 4 explicitly deselected failures already reproduced on the prior deployment, and 27 fixture setup errors caused by unrelated native sources changing after that build. This is not recorded as a full pass. Attempts to integrate the continuously changing native sources were rejected by the build's source-snapshot checks. Rejected artifacts were not published, receipts were not modified, and the existing service was not restarted. A stable integrated rebuild and its regressions are required before service publication; prepared final deployment scripts have not published anything.


## 2026-10-19 Fence 窗口严格边界与逐帧匹配修正

本次为用户授权的选帧业务变化：边界选择严格前驱 Fence，结束覆盖末个 Fence
完整时段；相同 Fence ID 关联 CompThread。有完整 IPC／唤醒链时优先请求后首个
RS 主线程周期，并用 vsyncId 关联；无请求时按 DrawFrame 结束后首个 CompThread。
身份缺失和歧义保存 gaps，不用时间近邻覆盖已证明但断裂的请求链。

直接修改已迁移的 ContentPathIndex／WindowSubmissionIndex 和 ScopePlanner，
复用逐来源借用索引和既有共用根因引擎。卓易通三线程、OH 四线程分别以匹配帧
自身边界调查；两端 Fence／CompThread 在缩略图作为对照上下文。Python／JS
只投影原生保存事实。接口契约、迁移记录和权威 UML 及 04-kernel 图同步。
普通帧规则、首因顺序、贡献并集、预算、缓存版本和冻结输出基线保持。

实际构建 build/perfsage-fence-bracket-20261019.dll，经生产 native_unit.execute ABI
验证，无 Python 查询／决策回退。构建记录 sources 哈希与库哈希均校验；最终增量
构建 72 个缓存命中、1 个编译，229.79 秒（包括依赖扫描、编译和链接）。
相关原生／范围／报告回归 72 项通过；随后补充两项缺证据边界，新测试文件总计
8 项通过，合计 74 个不同测试通过。JS 证据、缩略图完整性、窗口渲染脚本均通过；
UML 模型校验通过。没有重生成冻结基线，也没有部署生产环境。

同一合成 Trace 实际 ABI 1／20／50 个窗口分别为 0.487／10.778／37.939 秒，
对应 3／60／150 个根调查范围；逐窗口验证完整末个 Fence 和请求周期优先。
结果为完整分析调用墙钟时间，包含根因查询和输出；同时有回归任务运行，不能
当作纯选帧内核性能或前后速度对比。记录位于忽略目录
 tmp/fence-bracket-perf-20261019/results.json。尚未用真实 Trace 做准确率复核或
4000 份 Trace 性能验收，不据此宣称达到批量处理目标。


## 2026-10-19 指定应用分析与报告二次问答

输入接入接受对话原文和表单 application_name，Python 负责冻结配置与展示；
C++ ScopePlanner 负责完整包名／末15字节 comm 匹配、歧义检查、选定应用范围和
未匹配回退。普通帧裁切同步重映射指标、范围及帧索引。Fence 窗口独立选择及回退，
复用原有查询和根因规则。零启动记录在有来源且完成指定应用检查时可发布说明，
不可用来源仍失败；不以未观测到替代证据充分性判断，不重生成冻结基线。

报告问答读取已注册报告的编号摘录及固定白名单内最多3份机制研究资料，摘录总预算
6000字符；明确区分实测、机制及待验证建议，保留设计／未实现限定，不新增调查
或执行操作。对话输入、范围规划、统计投影与受控模型调用保持各自职责。
同步 contracts、migration、权威 UML 及 00／01／04／07 图。

完整原生源码在忽略目录 runtime/build/requested-application-source-20261019 固定快照
构建，避免共享工作区并发编辑混入链接；144个构建源哈希及产物均核验。
最终库 abc9f8cf31900b94144d78bd703445f8bf3487243d827b114c38f4fd48f9ed51，
增量构建220.79秒，生产72命中／1编译；16项原生冒烟、104项实际ABI／报告发布
回归、199项对话／报告问答回归通过，JS交互及UML模型校验通过。

同一4应用合成Trace通过实际ABI各运行3次：默认4帧／4调查，中位0.182秒；指定
微信1帧／1调查，0.048秒；指定不存在应用保留4帧／4调查，0.141秒。仅作为
小规模范围裁切与执行开销验证，不能据此推算真实大Trace或4000份批处理吞吐。
性能原始记录 outputs/requested-app-performance-final.json（忽略目录）。

本地测试服务在无活动任务时重新加载上述库及当前Python，/health与首页均200，
确认应用输入框和加载库身份。部署证据位于忽略目录
outputs/workbench-local/deployments/requested-application-20261019/verification.json。
未部署远程机器，也未调用付费模型做真实回答质量验收；现有模型请求契约通过模拟
端点验证资料注入与事实约束，真实内部Trace仍需用户复核。


## 2026-10-20 Fence 窗口端点间隔修正（M1）

按 `docs/fence-window-presentation-ledger-plan.md` §21.3 的 M1 边界实施：
`fence_boundary` 与反向内核不动，只在边界路径的 gap 装配点改起点，并新增
`endpoint_facts` 只读事实与 `present_fence_gap_absent`。

构建：`--incremental --smoke-tests` 输出候选 `tmp/m1-candidate2/perfsage_vnext.dll`
sha256 `972793795b173e40fbd4233bd730fef1479f9694ac44b02867c91a6c059e9268`，调用进程 exit code 0，16 个 smoke 可执行文件由
`native_build_cache.py:85-93` 的非零即中止保证全部通过（含生产
`refresh_fence_window_contributions` 的 complete 场景与 coverage kernel 数值）。
`uml-model.json` 与 `04-kernel.dot/puml/svg` 同步 `endpoint_facts`，architecture
测试 22 项通过。

测试：M1+边界+time-fallback 28 项通过；Fence 相关回归集在隔离 jinja2 3.0.3 下
106 通过 / 5 失败。本机 Python 3.8.3 自带 jinja2 2.11.2，缺少 `reporting.py` 导入的
`pass_eval_context`，故报告渲染用例需在 `tmp/testdeps` 的隔离依赖下运行；
该 5 项渲染用例在隔离依赖下全部通过，失败数由 10 降为 5。剩余 5 项均为
`test_window_saved_explanations` 的既有投影断言不一致：`analysis_results[0]`
是已保存补充解释而非主结论；`content_submission_summaries` 未投影为独立
结果。已用 `git archive HEAD` 的隔离源码在同一环境复跑，失败用例与断言行
完全一致；本轮未改该测试与 `window_report.py`，故非 M1 引入。

真实样本：donghu 两个既有窗口回放（A 间隔 36.355→33.284 ms 且 `basis` 改为
`wait_return_endpoint_delta`；B 跨三个 Fence 不再产出单间隔并记
`endpoints_not_adjacent`）。两窗口均 `no_frame`、无首因、coverage
`insufficient`，因此真实样本只证明未新增结果，不能证明首因保持；首因保持由
合成用例（`function_load` supported，影响 41 ms）验证。

## 2026-10-20 版本任务 66/66 后汇总 USS 超预算修复

故障线索为最后日志 native_unit completed progress=66/66：全部用例批次完成后仍需
执行原生版本归约。代码中存在整套 business_analyses 克隆常驻、完整回执索引提前
复制、输出字段再次复制，以及去重集合保存全部记录 JSON 的额外占用；绑定还同时
保留原生 JSON 缓冲与 Python 解码／对象树。修复直接进入已迁移的 C++ 汇总组合点。

业务分析改为借用本次归约独占的已验证原始结果，按字段或当前批次作既有兼容投影；
记录去重保存散列和行下标，命中时仍比较完整规范 JSON，保持相同 ID 不同内容的记录。
全部 M02/M03/U02/R13/O04 和启动原始证据借用者完成后，再构造完整 receipt_index，
逐项释放本次调用持有的原件，并向最终输出转移既有字段。外部回执文件和请求不变。
Python 仅提前释放已返回的原生 JSON 缓冲，并复用 PhaseProgress 补 native_reduce
开始、10 秒心跳及完成／失败日志（含批次数与检查点字节数）。不新增分析进程、
不放宽 USS 预算、不缩减结果或根因范围、不改变原始根因顺序、统计、缓存版本与 ABI。

实际构建及验证：build/perfsage-version-memory-before-20261020.dll 与
build/perfsage-version-memory-after-20261020.dll。构建时曾有并行源码修改，前两次
工作区构建被一致性门禁拒绝，未接受产物；随后冻结成对源码快照，只复用编译器、
参数和全部源码／依赖内容逐项一致且对象 SHA 校验成功的缓存对象。两份最终库只差
unit_population.cpp；修复候选全部原生源码的内容哈希与最终工作区一致，差异列表为空。
候选库 SHA256：d6fdad373e2df7631c4f5497b0113be391b54d268b79372ee87fdf9c4a240a3c。
实际生产 native_unit ABI 路径核心回归 68 passed（23.88 秒），M02/M03/U02/R13
可选证据／预算／启动投影 66 passed（53.11 秒），合计 134 个不同测试通过。
新测试覆盖回执及来源证据完整保留、原文件／请求不变、原始分析冲突拒绝、重复幂等、
完整内容去重顺序和目标／基线计数；绑定覆盖解析前释放、异常、取消和单次释放。
UML 模型校验和 git diff --check 通过，没有重生成冻结测试基线。

66 个实际文件回执（33 target + 33 baseline），每批 800 条双侧投影的合成取证记录：
检查点共 23,913,778 字节；完整归约输出 23,915,404 字节，修复前后规范完整输出
逐字节一致，SHA256 均为
69030b8ab17d9cab3eb251e7fda13f675362675bf1dceda6ee9d56c75821739f。
独立父进程采样 USS（名义 20ms，实际 232／237 个样本，包含 JSON 解析；被测树只有
一个计算进程）：峰值由 227,811,328 字节（217.26 MiB）降至 151,666,688 字节
（144.64 MiB），下降 33.424%。完整调用墙钟 11.106／10.583 秒，运行时存在其他
编译和测试任务，不把这组耗时差异解释为确定的吞吐提升。内部线程采样的初次观察
不作为正式峰值依据，避免 JSON 解析持有 GIL 造成采样缺口。
成对输入、完整输出和测量在忽略目录 tmp/version-memory-measurements-20261020，
comparison.json 保存源码差异、输出摘要与 USS；源码快照和构建记录均保留用于核验。

未切换默认原生库，未部署生产。真实 5000 秒故障任务未提供，仍需生产更新后复核；
此合成实验不替代真实 Trace 准确率或 4000 份 Trace 的预算和吞吐验收。
部署时同步更新 Python 并在生产平台重建／更新原生库，再重启服务。


## 2026-10-20 指定应用无启动时保留默认结果

旧内核行为回归已复现：公共应用选择与继承的旧启动硬过滤同时命中不存在包名时，
默认启动实例被提前过滤为0；窗口输入应用标签还会被错误地当作观测身份，导致
不存在应用被记为observed或默认启动被改名。直接修复C++ ScopePlanner，先发现
默认候选，再优先选择唯一的指定应用；不存在、无法形成范围或身份歧义保留默认。
窗口工作候选使用实际comm作为观测身份，保留默认排序、区间和共用根因规则。
未提供公共选择字段时原内部过滤约定保持，不增加Python分析回退或新默认规则。

同步contracts、migration、权威UML模型与04-kernel类图。新增行为测试要求默认
启动真实非空，并覆盖不存在应用、自动识别窗口、继承硬过滤、目标无启动、中文
别名和后15字节重名；相关实际ABI及报告发布回归40项、原生冒烟16项通过。
未重生成冻结基线。构建来自忽略目录中的完整固定源码快照；最终接受库为
82d80d5dfa648310276899031ae9427e79a753aa8952f7485c1e248b0f9f46c9，不把构建中途被依赖校验拒绝的候选当作发布产物。

用现有220407962字节Trace进行两次实际启动任务执行及报告发布：
默认1个启动／1条结论，指定明确不存在
包名后仍为1个启动／1条结论；启动应用身份、
开始结束／首帧时间及结论名称、阶段和路径对照一致，概览保留指定应用检查说明。
两次执行状态分别为partial／partial，不提升原证据充分性。
完整调用耗时296.32／307.68秒，包含扫描、原生取证、
归约和报告发布；与回归并发运行，不作为纯内核速度对比或4000份Trace吞吐验收。
实测记录outputs/startup-application-existing-20261020.json，报告与Trace均留在
忽略目录，不提交真实数据或私人配置，不自动打开报告。

启动回退本地部署验收：确认无活动任务后重启本地8765服务，加载上述已验证原生库，/health与首页200，核对进程加载身份。部署证据保存在忽略目录outputs/workbench-local/deployments/startup-application-fallback-20261020/verification.json。引擎复用身份已包含原生库摘要，旧空结果不作为新内核任务复用。


## 2026-10-20 持久化与报告读取的后续内存排查

在上轮 C++ 归约所有权修复之外，确认三处 Python IO 的重复分配：原生检查点先完整
JSON 字符串→UTF-8 字节→解码字符串，result_writer 对整块元数据重复编码，报告的
read_metadata 默认把完整 receipt_index 再解码／展开。以上属于存储、发布编排，
按架构保留 Python；没有修改计算内核或增加 Python 根因实现。

检查点／派生回执改为分段编码、同步散列、私有临时文件暂存，再在原有发布门内原子
保存；编码和复制期间支持取消并清理临时文件。结果写入及元数据更新分段传输，共享
从 artifact_io 提取的小块 CPython 编码探测，避免所有记录退化为逐 token 编码。
ResultReader 增加显式 exclude 选择；对账、解释资产和外部报告跳过 receipt_index，
render_run 仅读四项必要字段；原生识别仍核对源文件字段存在性。完整回执继续保存在
结果文件，旧格式转换不删元数据。字段偏移、证据池、独立可变展开和缓存身份不变。
同步 contracts、migration、UML 权威模型和 07-history 生成类图。

使用上轮实际原生输出的合成 66 回执／每批次 800 条证明记录作为同一输入，
原始完整结果 23,915,404 字节，SHA-256 为
69030b8ab17d9cab3eb251e7fda13f675362675bf1dceda6ee9d56c75821739f。
修改前 IO 模块独立保存，新鲜子进程逐项执行；外部父进程按名义 20ms 采样 USS，
避免编码持有 GIL 遮挡采样，被测树只有一个任务进程。该实验是 IO 阶段峰值，
不是把最终结果本身的存储成本或整个生产进程树视为常量。

| 测量阶段 | 修改前 USS 峰值 | 修改后 USS 峰值 | 峰值下降 |
| --- | ---: | ---: | ---: |
| 检查点保存 | 140.81 MiB | 71.46 MiB | 49.25% |
| 索引结果保存 | 82.71 MiB | 71.62 MiB | 13.42% |
| 报告非回执元数据读取 | 78.52 MiB | 54.99 MiB | 29.96% |

前后检查点文件 23,915,913 字节、索引文件 23,917,253 字节逐字节一致；摘要分别为
cf0f8c3eef22234338780f4aa764416acaba2a25b07d2b3c4e8c70dfa408f7c4 和
9f321752ac3166ee211edc82b57b2515f01d17018430c361c7a89add1f3829d4。
报告实际消费元数据完全一致，摘要为
b57f2ecb4c560552f4893d22ff007d28eec5a251a0479b47064b964770919d45。
检查点耗时 1.900→1.853 秒；结果写入 0.484→1.283 秒；元数据读取 0.168→0.073 秒。
原生编码快块保留后仍存在分段传输开销与检查点私有暂存 IO；当前运行有其他任务，
不将单次耗时作为吞吐保证。采样数分别为 73/77、21/54、9/5；短读取阶段峰值为
离散观察值。完整对照和输出保留在忽略目录 tmp/io-memory-measurements-20261020。

最终相关回归 118 项通过、2 项因 Windows 目录符号链接不可用跳过，含实际已验证
候选原生库 reduce 路径、批次发布、失败原子性、取消清理、UTF-8 字节／SHA／索引
偏移、独立可变展开、无回执解码、原生解释门禁和完整报告投影对照。额外 Python
分配测试验证大于 10 MiB 的检查点编码增量峰值小于 2 MiB（不是 USS 计量）。
另两项既有冻结报告测试在新代码和本次修改前 IO 模块上均失败，失败签名相同：
test_complete_report_payloads_match_frozen_baseline 的 empty 哈希不符；
test_default_saved_projector_preserves_original_causes_and_separates_new_audits 的
provisional evidence 不符。本轮未修改其直接调用的 legacy_report_adapter 或冻结基线，
不将这两项标为通过，不通过重生成基线掩盖现存差异。

本轮未部署、未切换默认原生库。此次仅 Python IO 变更；真实 5000 秒任务仍需生产
复核。单个超大 JSON 字符串、最终结果对象本身、全量恢复读取及显式全量证据展开
仍可能形成峰值，未宣称所有高内存问题已消除；不改变预算或丢弃取证规避超限。

## 2026-10-20 版本源资产登记遇到服务数据库写锁

用户栈定位到 worker → native_execution → source_preparation → VersionSourceLifecycle
→ version_transfer.acquire_item → UploadSink.finish → Store.db 的 BEGIN IMMEDIATE。
该失败栈确认了等待方，尚未确认线上具体持锁方。下载字节、散列及目录扫描本已退出
服务写事务；本次修复元数据写锁准入：最多 30 秒，仅重试 SQLite BUSY／LOCKED 的
WAL 配置和 BEGIN，每次驱动等待至多 100 毫秒；版本源等待期间检查既有取消信号，
进入事务体前再检查。事务体、文件 rename 和 commit 均不重放。超过时限仍失败；
增加超过 1 秒的持锁事务及锁等待超限日志，供现场追查持锁方。

行为验证使用真实 SQLite 写锁，包括超过旧 10 秒等待后发布一次、等待中取消且零资产、
总等待上限、非锁冲突错误立即失败、事务体异常回滚不重放及版本 acquire_item 单次传输。
该职责为 Python 服务元数据与输入发布，不触及 C++ 分析规则或冻结分析输出。

验证：相关输入、容量、下载事务和版本契约回归 106 passed／1 skipped
（outputs/storage-contention-tests.log）；最终写锁专项 6 passed
（outputs/storage-contention-final.log），版本传输只执行一次且资产、版本完成映射一致。
01-application／02-runtime UML 均校验通过。未部署到用户测试机；现场持续持锁超过
30 秒仍须依据新增 long_transaction／lock_timeout 日志定位，不能宣称已消除所有长期持锁。


### 2026-10-20：窗口独立绑定及成熟规则恢复候选

窗口只使用原 Excel 行和验证来源绑定，跳过操作目录归属、跨 Trace 比较和人口推断；
保 composer 的冻结行校验和原序合并。对照 39e508e / 9b8f131，恢复长短帧优先、局部
绘制/提交观察、实际点击上下文和同源前序未覆盖 gap 的追加调查，新增规则接入 C++。
保留原始首因、半开区间、预算和恢复，Python 仅装配及投影。身份诊断区分空 scope
与缺 source/observation ID，不猜补。恢复投影发现上一轮完整分析被重复存入每条策略，
e516 与候选均从约0.5MB膨胀到4.4MB；原生策略快照组合前排除 transient continuation
正文，真实续查状态和预算收据保持原路径。20 个原生 smoke 曾通过；最终重建、匹配
DLL 行为回归、普通模式对照及有界成本收据由 tmp/window-direct-handoff.md 跟踪，
待独立验收后发布，不代表恢复 M3a 或完成真实4000份生产压测。

## 2026-10-21 下载 Trace 查看链接前缀

- 配置新增 `trace_open_url_prefix`，默认空；职责归 Python 接入／发布，不涉及 C++ 计算迁移。
- `workbench.trace_links` 保存小型来源映射并共用报告链接投影；版本 URL 复用实际下载构造，
  Excel 的独立 viewer 字段按原始下载 URL 映射。在线及下载 HTML 使用同一投影。
- 只追加导航能力，不变更原根因、统计、缓存版本、下载请求或真实 Trace；保留已有未提交修改。
- 新增链接行为／架构模型测试 34 项通过，Excel 回归 12 项通过；组合回归其余 117 项通过。
  两项 Excel 纯装配测试补齐来源持久化组件隔离后复验通过；未打开报告。
# 2026-10-22 未发布操作报告增量整合

- 从稳定备份提取用例内操作分布及数量对比总结，保留 master 已发布的目标零故障隐藏、操作序号去重、当前根因重点发现、覆盖未知状态表达及 Fence 首条结论统计。
- Python 仅投影原生保存合计；归属索引同时覆盖抽样行与 coverage，避免截断后没有展示帧的操作丢失归属。不迁移旧候选中的整文件布局回退，不接入缺生产者的总览空分布卡。
- 保存结果测试验证抽样独立、混合来源拒绝、重复汇总拒绝、单侧显示、输入不变与幂等；实际 Chrome 使用生产挂载函数验证应用／用例筛选，不冒充原生链路重验。

## 2026-10-21 Trace 分阶段内存观测

- 保留 Store、帧、线程、函数和调度状态结构。原生入口新增独立平台采样封装 unit_memory_observation.h；在 execute、reduce、结果缓冲释放边界记录进程 RSS/阶段增量、平台补充指标和阶段耗时。仅日志，不向结果、检查点、预算和缓存身份加入波动数据。
- Python 进程观测使用既有 psutil，单进程 RSS/USS 读取失败显式未知；编排记录请求/结果传输、解码、检查点保存、prepare 局部结果退出与源释放。没有强制 GC、清缓存、遍历或复制完整 Trace。失败帧可能被 traceback 持有，因此异常路径标为 job_scope_failed，不假称局部结果已释放。
- 原生库实际构建完成：tmp/memory-stage-observation/perfsage_memory.dll，SHA256 865153a2704721c6d7608206b7ec19ab2b5d772da96fbbf4ca700ac4c729a976。全量编译后冻结源重试，最终增量构建 73 命中/1 编译，74 个生产源，77.899 s。构建日志 tmp/memory-stage-build-final.log。
- Python 采样故障/边界/取消/持久化编排 35 项通过；真实新 DLL 阶段、异常退出、执行/汇总/释放及来源行为 11 项通过。日志分别为 tmp/memory-stage-python-tests-final.log、tmp/memory-stage-native-tests.log。
- 相同冻结合成请求、新旧实际 DLL 的 execute 完整结果（仅排除顶层 diagnostics.elapsed_ms）以及 reduce 完整结果逐字节一致，规范化 SHA256 c930433922448c621ca15a181bd877759f2cbeaabbce04bdd04440cf4e575b6a。原库现有原生源仅 analysis_unit.cpp 与本次不同；无冻结基线再生成。对照工件 tmp/memory-stage-observation/*-business.json。
- 通过 Python 子进程直接重定向日志、顺序交错执行避免 PowerShell stderr 管道和并发测试干扰：两轮旧库单元中位耗时 35.3/49.2 ms，新库 39.6/42.3 ms。此为微型合成输入检查，不能外推 200 MB/24 并发/1000 Trace 开销或内存需求；未执行真实库批量压测、部署或重启。日志是边界快照，不是连续峰值或各对象独占内存，索引惰性分配和分配器保留须结合释放后多批基线判断。


### 2026-10-22 操作 Trace 结果展示补全

报告投影复用已保存的 operation_execution_comparisons，补充双侧总帧、正常帧、丢帧、待确认帧、执行次数、丢帧率、操作执行时长中位数与原生差值，并按既有 executions 输出五行分页明细。median_duration 来自原生操作起止区间，不能称作帧耗时中位数；丢帧率分母为正常帧与丢帧之和。缺失仍为未知；跨应用聚合无法唯一归属时拒绝展示，不能拆分或在 Python 重算。跨帧候选仅补充保存的帧、工作与关系引用，摘要上限30条并标明省略；资源覆盖直接展示已保存的 known/requested/unknown 区间。运行耗时、缓存、调度、批次不进入本次展示。

展示职责放在 operation_trace_details.py；不改变原生计算、取证、统计、预算或缓存身份。验证包含单位、缺失/零、单侧、转义、关系引用边界、用例筛选、分页与模拟模板重建。旧保存结果可能包含跨应用混合的操作聚合，保留拒绝而非误用。


### 2026-10-22 操作资源由逐帧改为跨帧中位数

用户明确选择多帧平均或中位数，本次统一用中位数；每个操作只生成一张资源表，目标/基线按保存 source_id+observation_id 去重，各对象缺失或覆盖不完整样本排除并显示有效样本数。Python只做归属、输入校验和格式化，decision_projection.cpp新增窄C ABI计算分组双侧中位数及差值，没有Python/JS统计回退、不扫描Trace。频率明确为帧内中位数的跨帧中位数，显式单位冲突不合并。

完整原生候选构建：outputs/operation-resource-median-native/perfsage_vnext.dll（未替换正在运行的部署库）；经实际绑定验证23项测试，含独立statistics.median oracle、随机顺序、奇偶/空/零/非法值、跨操作隔离、基线去重、缺失和单位冲突。模拟模板重建为36个操作中位数表、无逐帧资源详情，操作统计与12个用例筛选保留；分页/筛选脚本通过。10万条紧凑数值记录/32组端到端装配与原生统计本机耗时0.099秒，非完整任务或所有设备性能保证。生产发布应通过既有构建流程更新库，旧库明确提示接口不可用。


### 2026-10-22 按根因统计应用与操作

根因卡片补应用及操作分布。旧组使用完整目标成员，新原生目录仅使用逐条 cause_ref 验证通过的成员，窗口按 source/window 身份统计，不从代表样本推算总体。操作保留应用、用例、步骤和操作名，未知操作不从其他帧补齐。计数复用已有 C++ perfsage_project_counts(group, identity, counts, dedup_scope=2)，Python仅编码归属与投影；按来源/观测去重并分别计来源数，不新增 Python 计数回退，不改原根因、顺序、取证或缓存。保留原生已保存应用统计；新操作统计只覆盖可绑定成员。前端五行分页，根因之间不求和（同帧可关联多个原因），过滤支持用例和操作。


### 2026-10-22 暂停报告优化方案输出

用户要求在优化方案输出能力成熟前暂停展示。本轮显式关闭报告各入口的方案卡片、帧处理建议、范围方案、根因处理方向、样本方案状态与方案批次区块；源码参考保留但不附改法/验证建议。保存分析事实与原生方案数据不修改、不重新判断成熟度，根因应用/操作分布、证据与测量保留。此为用户要求的显示变化，相关UI测试改为断言无方案卡片；未重生冻结原生输出。


### 2026-10-22 每应用资源与明确启动场景观测

应用资源复用已保存操作帧样本、现有原生中位数与去重身份，不查询 Trace，不冒充应用整段资源总量。应用卡片内独立展示。特殊场景仅消费保存帧的明确 scope.startup_type=cold/warm/hot 及 bool is_jank；按 source/thread/start/end 去重，通过既有 C++ project_counts 统计双侧已标记样本与差值，不从用例名或操作名猜测类型。未标记侧保持未记录，不当作0；受 operation_frame_observations 展示采样限制，明确不是完整启动丢帧总量，亦不代表启动耗时增加。模拟模板6应用均具显式模拟标记；26项相关测试及应用隔离/分页验证通过。128目标样本、6应用的内存统计与HTML投影本机0.0146秒，不含读盘/Trace解析；缺失的文件/锁证据补查未估作此成本。


### 2026-10-22 应用Top帧函数排他Running对比

消费 comparison_work_measurements.measurements 的完整保存行，仅采用 exclusive_running_ns，经 side/source/observation 精确绑定到应用；无source仅在该side/observation唯一时接入。按线程角色与函数名汇总，跨帧中位数及双侧差值复用现有原生数值接口；同帧重复行去重，冲突行排除，不以 inclusive Running 或 wall耗时替代。目标中位数降序 Top20，五行分页，保留双侧样本数；保存结构无完整调用路径时明确仅为函数名汇总。只有资产引用、未载入明细时保持不可用，不自动读Trace或补算排他值。本轮模拟128帧覆盖6应用，原始分析结论、证据范围和方案暂停展示不变。


### 2026-10-22 特殊帧扩展及操作证据对比

应用与操作共用明确帧类型计数；操作补首/点击/滑动/后台和启动类型，注明采样限制与重叠。新增 operation_saved_evidence 只读取保存的已支持假设、状态和测量，聚合委托既有C++中位数接口；Top函数复用应用函数投影的by_operation模式，未复制统计规则。报告组合入口传已有work DTO，不追读Trace、不重算排他时长。IO文件、Runnable区间竞争Running、实际Running、锁等待与显式持锁分别命名；缺失保持未知，Top20五行分页。模拟数据在两侧显式构造标签及保存证据，真实旧资产缺少/未载入字段不伪造。


### 2026-10-22 正式前后端接线与实际回放

按 docs/report-data-wiring.md 对齐正式保存结果、默认原生路径与在线投影：补 observed/无观测ID正常帧、冻结单元测量资产读取、已有假设排他Running、按应用逐执行统计与零丢帧操作、概览操作分页、特殊帧精确枚举及在线IO对象身份等断点。C++完成新增操作统计计算，Python不复制分析决策；保存analysis摘要验证不变。默认build/perfsage_vnext.dll同步已验证库，旧二进制在本地忽略目录备份，未停止/重启任务。原生执行归约与完整保存报告集成通过；本机mode0700临时目录ACL问题在测试夹具内使用普通继承权限目录隔离，产品临时目录实现未改。

### 2026-10-22 操作生命周期与输入标记

修复操作报告调用既有时序组件却未传事件的断点。C++从原有帧匹配识别器提取共用observed_events，按来源/应用缓存，再以半开操作范围保存最多256条事件及溢出数；原生归约保留确切单元所属事件。Python仅对已保存事件做身份隔离与真实时间坐标显示，支持概览和局部放大，密集同类按像素桶合并、提示原数量；不改变匹配结果、窗口选择、根因或统计。原生库稳定增量构建成功，实际execute/reduce/report合成集成通过（约1.31s，测试夹具使用普通继承ACL临时目录）；展示相关24项测试及JS控制检查通过。额外运行旧操作过滤集时，既有“重点发现必须输出根因统计”断言与之前已确认的跨帧规律设计冲突，另有本机pytest临时目录ACL异常，均未修改其期望/产品临时目录来掩盖问题。默认本地DLL在确认仍为本任务先前版本后同步了已验证构建，旧库备份在忽略输出目录；没有重启任务或自动打开报告。

### 2026-10-22 Fence 任一绘制／合成阶段长帧准入

用户明确修正长短帧业务口径：区间内 doFrame、已精确关联的 DrawFrame 或 CompThread 任一实际帧较长即进入长帧调查。修改既有 C++ ScopePlanner：主帧长帧保持原优先级；没有主帧命中时，按单个关联阶段严格超过现有阈值选择所属帧，完整结束须不晚于用户窗口结束。不以多个短阶段累计或相对离群晋级。既有共用根因、阶段准入、候选身份和范围、预算、取消恢复、缓存版本保持。Python 只显示触发阶段时长与阈值；契约、迁移记录、UML 权威模型及04-kernel派生图同步。冻结基线不重生，其他未提交工作保留。

严格生产构建的首次候选完成全部20组原生 smoke；构建期间其他原生文件发生并发修改，构建器拒绝发布。第二轮编译也因并发修改拒绝。随后当前源码增量构建 build/perfsage-stage-long-20261022.dll 成功，75个生产对象通过依赖与源码一致性验证，耗时138.194秒。最终显式绑定该库执行新增单阶段行为、原流水线合成、正向候选恢复、Fence边界及架构测试：80 passed，41.22秒，日志 outputs/stage-long-tests-final-20261022.log。覆盖阈值等号及超出1ns、结束等号及超出1ns、错误进程／歧义关联、CompThread完整根因、主帧优先、多窗口与取消恢复。此前实际ABI首轮63项通过；其中100候选场景0.22秒，仅是本机合成场景耗时，不代表4000份真实Trace吞吐或前后性能对照。UML生成验证159类／1图通过，diff空白检查通过。未替换默认服务库、重启服务或自动打开报告；运行侧须加载本次库后重新分析。

### 2026-10-22 控制台小任务 worker 预留降为10%

按用户要求修改 Python analysis_queues.available 的实际调度准入：bulk 总容量由 W-ceil(W/4) 改为 W-ceil(W/10)，小任务预留向上取整且至少1个；24个worker时bulk从18增至21，32个时从24增至28。既有小任务优先、大任务至少一个槽、单worker轮换、全局容量和已启动／恢复任务冻结分配保持。此职责是既有Python运行编排，无C++业务实现或跨语言接口变化，UML类关系不变。契约和当前批量处理说明同步，未修改其他未提交工作，未重启服务。

行为验证覆盖10/24/32个worker的大任务先启动、后续小任务填满预留且第二个大任务不能抢占，以及向上取整边界。现有16-worker分配用例按用户指定业务变化从12更新为14；不改冻结分析基线。

验证：大小队列与Scheduler全套61例中60例通过；唯一旧16-worker额度用例的两处旧25%预期同步为14后，定向复跑1 passed（2.83秒）。产品代码在两轮验证间未再修改，最终61例均有通过记录。日志 outputs/small-worker-reserve-tests-final-20261022.log 和 outputs/small-worker-reserve-single-20261022.log；空白检查通过。


### 正常帧按需求保留轻量数据（2026-10-22）

`target-operation-demand/1` 在 C++ 绑定帧身份后、构建查询端口前，复用操作半开区间关联，确定逐操作取证需求。已确认目标操作无丢帧时，对应基线仅保留检测计数与必要的紧凑身份，不进行根因查询、工作统计、匹配特征补充和详细时间线投影。目标正常帧只投影前端所需的身份、线程、时间、时长、检测状态与操作范围，不进行函数、调度或资源的逐帧详细测量及正常对照调查；外部明确选定的异常观察保留。

混合 batch 中，目标异常操作继续走共享根因规则及必要基线取证；目标缺失、未知检测状态、操作不可观测不能证明正常。完整 FrameDirectory 不裁剪或重排，丢帧计数保持检测事实，未请求详细测量以 count_only/unmeasured 表达，不伪造 observed 或零成本。纯计数来源延迟创建调度与 I/O 查询索引，实际查询时仍遵循原预算、取消和身份约定。Trace 解码及检测所需事实读取仍然存在。该需求是有意业务变化，不改变异常操作第一根因及其顺序。Python 仅增加运行指纹，不重新决定取证需求。

### 2026-10-22 仅保留目标丢帧操作

按用户要求将操作页筛选同步到后端计算/保存范围：原生全局归约在重复和冲突事实合并后，用既有目标detection_state筛选应用/用例/执行/操作组，在操作计数、中位数和跨执行汇总之前排除其余组，并同步裁剪操作观测、coverage和events。来源唯一应用用于准入分组，应用不明确时只准许本源上下文；保留故障操作内正常帧、跨Trace正常片段及对应基线。完整来源/帧目录和共用根因逻辑不变；分片最小清单只在全局确认前暂存，避免丢失其他分片的正常基线。

历史报告通过新增C++ perfsage_operation_target_fault_mask先准入、再压紧统计输入，不使用Python业务判定回退。操作资源、函数、特殊帧投影前移到筛选之后；零操作结果不会恢复旧概览/客户端数据。契约、迁移、UML权威模型与安装包原生头文件同步。

验证：56项相关Python测试通过，另以普通继承ACL的测试临时目录完成9个真实原生execute分片→reduce→report：正常操作、仅基线异常、同操作不同执行、其他应用基线均排除，故障执行的跨Trace正常上下文和正常基线保留。既有原生根因目录与生命周期/输入标记集成回归通过。真实已保存200源结果报告只保留10个目标异常业务操作（原30个），原始文件SHA不变。三个无浏览器前端控制测试通过；Playwright浏览器测试因本机未安装该依赖未运行，没有安装依赖或自动打开报告。Windows原pytest临时目录ACL问题仅在测试夹具中隔离，产品临时目录不改。

共享源码连续更新触发构建器拒绝发布后，使用内容校验一致的固定159文件原生快照完成完整75单元构建（401.8秒）；没有绕过源码变化校验。当前需求三个原生源/头与测试快照逐字节一致。本地默认DLL在确认未被其他任务更新后同步经验证构建，旧库和构建清单备份在忽略输出目录。10万条纯合成操作记录、5000组中保留500组/1万条，含装配/准入的统计流程约0.974秒，原全量统计约1.174秒；此为保存数值投影测试，不代表4000份Trace整轮耗时或免除基础帧检测。


### 2026-10-22 操作资源报告归属与覆盖状态

操作资源投影与时序图共用已有来源/线程的应用归属，筛选目标丢帧执行后在副本中补齐应用，不改写保存事实。资源中位数继续由原生接口计算；partial 覆盖不进入完整样本统计，单元格区分“覆盖不完整”“未测量”和“单位不一致”，不补零。无需变更内核或跨语言契约。

验证：38 项相关测试通过；200 来源保存结果回放成功且原文件哈希未变；36 个演示操作资源表均有数值。旧重点发现测试期待已移除的根因统计文案，恢复修改前的筛选实现仍失败，未为此恢复旧展示。临时目录 ACL 影响的 engine/文件测试未计入本次通过数。


### 2026-10-22 操作时序图绘制帧统计

每次操作执行的时序图前显示目标/基线绘制帧数、正常/丢帧/待确认帧数、帧耗时中位数及差值。输入直接使用本执行交给时序图的帧样本；省略帧不计入，聚合柱不作为帧数。分类依照已保存的 is_jank，未知不算正常；缺少任一侧样本时差值不可比较。计数和中位数委托已有原生 project_counts/medians，Python 仅装配和报告投影，无跨语言接口变更。

验证：33 项相关测试通过（4 项无关/环境受限测试未运行）；36 个演示执行均带统计表；覆盖未知判定、缺少基线、输入不变及原生中位数。

### 2026-10-22 报告 IO 文件名称映射

将已保存的 IO 转换回复接入报告文件显示，按当前来源和 dev/inode 精确关联，兼容十六进制 inode；主因、嵌套阻塞、其他文件和操作报告摘要复用显示投影。保留原始事实、统计及缓存，不全量替换 Trace 或重新运行映射。相关验证 37 passed；冻结断言的已有失败与缺少 ijson 的环境限制见 [验证记录](report-io-file-names.md)。


### 2026-10-22 报告过程说明精简

清理操作、应用、根因及概览中的保存机制、原生统计、取证流程等过程性说明；保留多帧中位数、差值方向、展示样本范围、指标单位、未知与覆盖不完整状态。仅改报告文案和相应文案断言，不改变样本范围、统计和根因决策。同步重新生成版本对比演示模板。验证：14 项 Python 测试通过；资源分页、应用报告、根因证据、操作筛选 4 组 Node 检查直接运行通过；JavaScript 语法检查通过，36 个操作的资源与绘制帧统计表保留。

### 2026-10-22 ZIP 自然语言解析请求识别

修复“解析xxx.zip中的各个Trace里的deepseek的连续丢帧原因”未生成分析草案：既有助手入口补充解析动词、无空格文件字面量和应用的连续/持续丢帧表达，保留 ZIP 数据集与明确应用选择。属于 Python 输入接入，无跨模块接口或 C++ 规则变更。未指定平台/检测方式/阈值仍进入原表单，选项齐全才自动提交；同名歧义、否定、操作方法问句及分析/删除组合保持既有准入。

验证：158 项助手路由回归通过。补充 HTTP 流式到任务请求快照用例，当前 Python 与已有虚拟环境缺少 fastapi，HTTP 测试收集失败，未宣称端到端通过。未运行真实 Trace、重启服务或打开报告。


### 2026-10-22 操作分析模块边框与留白

在共用 scope_comparison.css 中仅针对操作时序图容器设置模块卡片边框、浅色操作背景、24px 模块间距和22–24px 内边距；函数/IO/负载/锁折叠子模块和绘制帧统计使用次级边框。小屏收紧间距。重建演示模板，确认样式嵌入及36个操作资源模块保留；不改变内容、统计或分析。


### 2026-10-22 总览同名问题清单合并

新增窄报告投影 report_issue_projection.merge_named_issues，实际 legacy_report_adapter 生成 issue_list 时按完整标题与指标种类合并展示。多条关键证据去重换行保留；涉及范围汇集；合并后的影响数量委托既有原生 project_counts 按保存 metric_id/observation_id 去重累计整数 count，拒绝冲突值。单条问题原样保留计数；分析 groups、progressive 和原始首结论不变。保持原 issue_list 字段接口，前端转义后按换行显示证据。同步契约、迁移说明与 UML 权威源；演示模板构造不同证据分组并通过实际共用投影合并。

验证：8 项新增/相关测试通过；总览下钻 Node 测试与 JavaScript 语法检查通过；200 来源保存结果回放成功、原文件不变，生成报告问题名唯一；演示8个同名合并问题保留两条证据、影响总数128不变。冻结报告哈希与原始证据的两项既有测试仍失败，在禁用本次合并后同样复现，未重生成冻结基线。


### 2026-10-22 操作分析先展示执行时序图

操作标题下先输出全部已准入执行 ID 的时序图卡片及卡片内绘制帧统计，之后输出重点发现、特殊帧、函数与资源证据、系统资源对比。仅调整报告节点顺序，保留执行筛选、统计、模块边框及目录行为。重新生成演示模板，检查36个操作时序卡片均位于资源模块前；另验证同一操作两个执行均位于后续模块之前。

### 2026-10-22 指定应用未命中时继续默认窗口分析

在已迁移的 C++ ScopePlanner 范围选择入口实现：指定应用有可分析帧时保持优先；没有对应帧或未识别到应用时，复用未指定应用的有界时间候选与自动排名，继续默认分析。实际选中帧和线程决定 application_check，窗口输入的应用标签不作为已观测到该应用的证据；反查沿默认路径使用原输入标签。显式 TID 硬约束不变。普通帧和启动继续复用既有选择／回退。无新 ABI、缓存版本或默认 Python 回退，不重生冻结基线。

新增真实 native-unit 对照用例覆盖缺失应用、包名尾缀、目标窗口无帧及显式 TID。契约与 ScopePlanner UML 权威模型、04-kernel 生成图同步。对话测试20项通过；工作台发布测试因当前 Python 缺少 fastapi 跳过。前三次原生构建因工作区其他原生源码在构建期间变化，被现有门禁拒绝发布，保留未完成验收状态；最终原生行为与性能结果待后续记录。

本轮结束时原生验收仍未完成：第四次独立产物构建长时间未产生输出，已主动停止。unit_scopes.cpp 单元编译曾成功，但不能替代实际 ABI 行为及性能验证；默认运行库仍未更新。旧库对照复现新增回退用例失败，同时已有窗口选择用例也与旧库不匹配，不据此重生任何冻结基线。待其他并行原生修改稳定后，执行 scripts/build_vnext_native.py 的完整原生构建、tests/test_native_requested_application.py 与 tests/test_native_fence_application_load.py，并运行 tmp/benchmark_application_fallback.py 的默认/未命中对照，方可验收。


## 2026-10-22 已提交 Buffer 未关联 Fence 的窗口业务结论

用户明确要求：Buffer 已提交但无法建立窗口 Fence 关联时，结论为“应用未送显”，不再输出“应用已提交Buffer，送显状态待确认”。这是有意的业务口径变化，不是输出不变的重构。

C++ `WindowSubmissionIndex::project` 修改既有 submitted／buffer_submitted_fence_cause_unlinked 两个兜底出口；`build_window_calculations` 的详情明确 Buffer 提交与 Fence 关联缺口。保留 submitted、逐帧提交次数、原始 marker 和 causal_claim／presentation_claim=false；不改变长帧首因、已支持根因、前序帧未送显和绘制空白的优先级。Python 只加入分析身份 fence_submission=unlinked-fence-not-presented/1，报告直接投影保存结论。同步 contracts.md、migration.md；没有跨语言 ABI、类图接口、解析缓存版本、查询范围或预算变化，冻结基线未重生成。

验证采用受控合成 ftrace，经实际原生 execute→receipt→reduce，再检查报告、总览及 HTML。旧库同组 23 passed／9 failed；候选库 29 passed／3 failed，六个与本次口径相关的失败全部修复。余下三项均为 test_short_frame_work_cannot_outrank_saved_window_phenomenon 的 KnownShortWork 单帧首因旧断言，旧库同样失败；未为消除失败而改写这些测试或冻结输出。

首次实时源码构建因并行修改触发 source-generation 检查而拒绝；随后固定 158 份原生源／头文件快照，75 个生产编译单元均编译、链接成功。完整 smoke 的 query 通过，population 在 source_b_rebased 断言失败，其余18组未执行，不能宣称完整 smoke 通过。该场景以 reduce ABI 分别在旧库和候选库复现：source_b_rebased=false、正常操作 inventory 为空，属于既有测试与操作保留行为问题，本次未修改无关策略。独立候选库通过实际 Fence 调用链及158份源码／库摘要校验。

提交事实逐项对照完全一致。单窗口 execute／receipt／reduce 的5次热运行首轮中位数为旧0.516s／新1.524s；反序重跑为旧0.639s／新0.601s，说明现场波动明显，不将首轮差异归因本次文案，也不据此声明4000份 Trace吞吐验收完成。

候选库、固定快照、对照 JSON、验证摘要在 `outputs/fence-submitted-unlinked-20261022/`；构建及测试日志前缀为 `outputs/fence-submitted-unlinked-20261022-`。未替换运行服务的原生库、未自动打开报告、未修改已有保存结果；加载新库并重新分析后使用新口径。


## 2026-10-22 Fence：同帧最长 CompThread 与显示周期门槛

用户要求修复判断，同时保持只有同一帧 CompThread 占用严格最长才单独调查，否则关注主线程／渲染线程。本次业务修复位于 C++ ScopePlanner：CompThread 阶段采用窗口显示一周期预算（60Hz 为16666667ns），应用和 RenderThread 保持原平台阈值；不再把 guest 两周期门槛套到合成阶段。长帧提升和两个独立 stage 调查入口共用 composition_is_longest，以精确同源父帧的物理线程墙钟区间并集比较，严格大于主帧及每个已关联渲染线程；等时、较短、无关联或其他父帧不创建 CompThread scope，原真实阻塞依赖调查不改。比较按需懒算并复用，保留双角色物理线程比较项，不重复统计嵌套 commit，不累计整个窗口其他帧。

render／render_thread／rs_render 复用同一角色判断，补通 OH RS 渲染长阶段的直接提升，避免只能被另一较短合成阶段间接带入 long_frame。主线程长帧代表优先、IPC 优先／时间兜底、半开端点、原始完整帧范围、显示预览、预算和取消恢复保持。pipeline_selection.threshold_ns 保存实际触发阈值；Python 只新增 fence_comp_admission=display-period-slowest/1 分析身份，不重判业务。普通帧 DeliveryCycle 与其真实 RS VSync 规则不变。

contracts.md、migration.md、uml-model.json 与04-kernel的PUML／DOT／SVG说明同步；未新增公开接口、C ABI、公开类型或绑定。SVG仅替换较短的同一说明文字，保留既有布局，已验证XML及模型文字一致。冻结输出与解析缓存版本未改，没有真实Trace或私人配置入库，没有覆盖其他未提交修改。

独立不可变快照包含158份源／头文件，75个生产单元严格构建、链接通过（530.673s）；候选库与所有源摘要一致，工作区 ScopePlanner 与测试源代次也一致。8个相关测试模块的实际原生 ABI 回归为115 passed／4 failed（119项）；旧库主对照106 passed／12 failed（118项），补充OH对照替换原2项为1 passed／2 failed，合并唯一用例为105 passed／14 failed。本次10个目标失败均修复。余下4项RequestNextVSync旧失败为 multihop_request_enters_common_root_engine 两个参数、long_intermediate_ipc_work_is_not_hidden_by_short_request、long_window_does_not_query_or_merge_independent_frames，均在旧库已失败，未修改其断言掩盖失败。完整通用smoke本次未重跑；上轮既有population smoke失败仍保留记录，不声明全项目检查通过。

覆盖20ms、纳秒阈值边界、主线程／渲染线程相等和更慢、IPC／时间关联、不同父帧、双角色线程、90／120Hz及OH真实渲染阶段。额外实际原生执行与报告投影样例：主线程15ms、RenderThread5ms、CompThread20ms，得到long_frame、16666667ns触发阈值及supported CommitLayers根因，报告不再走提交状态兜底。

性能为每组预热1次加5次完整原生execute／预览投影小样本：原本仅主／渲染范围旧0.397s、新0.463s；原已准入最长合成旧0.412s、新0.409s，两个控制组范围与分支完全一致。新20ms样例旧0.144s、新0.453s，新增该帧CompThread真实根因调查，范围变化是本次需求的有意成本。存在主机波动，不据小样本声明4000份Trace吞吐验收。

候选库、固定快照、对照JSON、代表报告结论和验证摘要位于 outputs/fence-comp-longest-20261022/；日志前缀 outputs/fence-comp-longest-20261022-。未替换运行服务原生库、未自动打开报告，加载新库并重跑后生效。


### 2026-10-22 双版本报告闭环与基线丢帧完整准入

修正应用根因统计依赖全局 Top 操作截断的问题，改用完整原生类别应用分布。新增 native-report-version-comparison/1 只读原生投影，复用 root_categories 的证据准入与对象签名，按 side/source/observation 去重，输出目标/基线根因以及应用/操作分布。覆盖不全保留数量下界和未知差值；仅 Trace 内锁地址无法跨版本对应时保留对象未对应。报告阶段不查询 Trace、不另写 Python 根因规则、不重生成冻结输出。应用与操作差异总结格式化已保存原生数量、中位数与差值，操作时序图保持在前。

用户进一步明确基线全部检测丢帧必须参与根因分析。C++ unit_operations 保留基线 jank scope 并避免将检测异常帧降为 count_only；unit_population 将所有原始基线 jank 加入既有深分析准入身份，共用 investigate_scopes，不依赖目标代表帧或配对成功。正常帧继续按需，操作详情归约仍仅保留目标有丢帧的操作。该范围扩展是明确业务变化，正常帧轻量优化对基线异常帧的旧断言相应更新；每帧查询预算、取消及未知状态不变。契约、迁移说明、UML 权威模型及 04-kernel 图已同步。

实际不可变快照原生增量构建通过：75 个生产单元，73 命中、2 编译，192.063 秒。实际 ftrace 原生 execute/reduce 验证 7 个场景通过，包括目标全正常（有/无操作）、混合操作、未配对基线、目标缺失、正常基线配对及跨分片保留；默认构建产物替换前旧库不能通过新增基线覆盖断言。新库已备份替换 build/perfsage_vnext.dll 与对应构建元数据，并以默认加载路径再次验证。报告测试 56 passed/2 deselected；两项集成测试未在本次 pytest 集合执行；测试驱动使用继承工作区 ACL 的目录，另行验证真实原生 execute/reduce、根因目录和事件标记，不将其宣称为全部引擎测试通过。前端 5 组 Node 测试通过。未声称全项目或全部冻结基线通过，未自动打开报告。

演示模板重新生成：128 个目标与 138 个基线合成丢帧，双侧根因覆盖完整，36 个操作差异总结。实际保存分析只读重放成功，原文件 SHA256 未改变；50 个目标观测中 26 个已有准入根因，50 个基线观测中 24 个已有准入根因，其余报告保留待确认，需重新分析补证。结果位于 outputs/report-version-closure/saved-report.html 与既有模板路径。

性能：4000 个已保存观测的只读版本投影三次为 0.502/0.345/0.326 秒，Trace 查询为 0。20 个基线异常帧的完整 execute 小样本预热后 3 次中位数：目标正常时旧 0.088 秒/基线 deep=0，新 0.536 秒/deep=20；目标异常时旧 0.446 秒/deep=10，新 0.551 秒/deep=20。增加成本来自有意补齐基线深分析；此合成小样本不等于 4000 份真实 Trace 的吞吐验证。原生候选、固定快照、旧库备份、构建日志、前后行为/性能记录保存在 outputs/report-version-closure。默认新进程可加载新库；未重启或宣称正在运行的服务已热加载，未提交或推送其他未提交修改。

### 2026-10-22 操作基线时序图跨分片缺帧

操作测量表同期修复：函数表漏读已保存 `result.functions`，锁表误以 marker 为唯一
对象字段，而原生结果使用 caller。修正在 Python 报告投影职责内，只保留原生完整
排他 Running 与既有锁对象，不重算函数时间、不改变分析范围及首因。新增实际原生
输出到保存报告的回归，以及原生 IO、锁与嵌套等待到操作表的验证。

用户补充应用页已有 IO 结果后，对照发现操作页仅读 io_detail，漏读应用/根因页
saved_io_objects 已支持的阻塞状态、合并解释、state_hypothesis 与 io_objects。
现共用该投影；扩展分支的脱敏文件身份同步保留，避免不同目录同名文件混合。
本次专项 20 passed（outputs/operation-measurement-final-tests.xml），含实际 C++
execute、保存报告重读、原生 IO/锁嵌套等待和四种共享 IO 分支的隐私身份检查。
扩大集合 34 passed / 2 failed：未通过项为既有 SAVED_FUNCTION_LOAD 展示断言和当前
默认原生库的跨分片 count_only 基线展示；不修改其预期，不将其他在途修复计作本次通过。

合成 ftrace 实际 execute/reduce 复现：首分片同操作目标与基线均正常并 count_only，另一分片目标丢帧；旧库归约保留操作计数，但 baseline 展示 rows 为零。修复已关联基线的轻量帧投影，保持正常帧无详细查询和全局目标丢帧操作筛选。新增回归验证最终基线有一条正常帧且 HTML 不再含无帧数据。构建和回归结果待本次验证完成追加。

本次验证补充：首轮严格构建完成相关编译后因源码代次变更拒绝发布；最终重建75个生产单元依赖扫描/对象摘要验证、链接与发布成功（290.659秒，75个经校验缓存命中），候选 outputs/baseline-display-fix/perfsage.dll，SHA256=69e881f8dfce2655213fbe8b2cef45d2afb2db5b820b1b6340ba2af6266ab3a0。显式绑定该库的7个相关模块为69 passed、1 failed、3 deselected（51.52秒）；新增跨分片用例旧默认库实际失败于baseline rows=0，新库通过，确认同片正常目标/基线均count_only且query_request_ledger为空，另一片目标丢帧归约后基线正常帧与HTML恢复。唯一本轮集合失败为opaque_acquired_path输入接入，环境psutil_windows缺heap_info；3项排除前另跑报告集合为39 passed/3 failed，两项Jinja2缺pass_eval_context，一项旧SAVED_FUNCTION_LOAD展示断言失败。未改这些无关断言或冻结基线，不能宣称全项目通过。

实际原生小样本：双侧各200正常帧，预热1次后3次中位execute及Python解码旧0.646秒/新0.962秒；基线展示帧0→200，查询请求均0、count_only均400；完整JSON载荷约0.877→1.517MB。样本不同轮受整机负载影响，保留帧导致的投影/序列化成本客观存在，不宣称4000份Trace吞吐达标。记录和前后摘要位于outputs/baseline-display-fix/，不含内部数据。UML权威模型与04-kernel文本说明同步，SVG通过XML解析；本机缺@viz-js/viz，未重新布局或宣称完整图册渲染。未替换默认运行库、未重启服务、未自动打开报告；内部任务加载修复原生库并重跑后才生效。


## 2026-10-22 操作资源对比：质量证明与基线摘要保存

C++ 修复 ftrace 空线程名及线程名内 [ 被误判为CPU括号而丢弃事件；Builder 保存完整告警原因计数，资源测量只在全部告警可核对且不影响该事实族时解除屏蔽。未知或截断计数仍保守，全局事实族质量及根因准入不放宽。normal_control／baseline_frame_reference 保存视图补传已有资源摘要，不新增查询。Python 报告兼容 null 资源与 summary。契约、迁移和 UML 权威模型同步，无新 C ABI、缓存版本、预算或默认回退；冻结输出未重生成。

用户授权以本机Trace实测。donghu.ftrace 双侧注册、归入同一操作，作为同源控制实验，不代表版本性能变化。实际 execute → 收据 → reduce → 操作资源表：旧目标频率partial、已测基线引用遗漏摘要；新目标／基线频率均558000，上限均1720000，两列与差值0可见。调度损坏、idle端点缺失和未采集项仍保留不完整或未知。

首轮构建因源码代次变化拒绝发布；固定158份源／头文件后75个生产单元严格构建链接通过。回归抓到告警计数容器未初始化并修复，最终表格校验再补齐基线摘要投影。最终增量构建74命中／1编译，413.734秒。失败版本未替换默认库。最终库与当前158份源码摘要一致，已备份替换 build/perfsage_vnext.dll，SHA256=1bdb694838225ab9402f154c29e8987e2f657f23b26f11e0a108c040cc5a439d。

候选相关集合38 passed／2 failed，架构20 passed。2项既有失败为 psutil_windows.heap_info 环境问题与 Fence fallback 旧断言，旧库同模块亦15 passed／2 failed。默认库替换后专项23 passed（1.97秒）。最初合成数据包名／调度comm不符合检测条件，已修正夹具，不算作业务回归。未改无关断言，未宣称全项目或完整smoke通过。

完整执行及归约单次旧33.269秒、新21.060秒；另一轮新库12.685秒。主机并发编译／测试，不据此宣称性能提升或4000份Trace验收。记录、收据、前后报告、旧库备份位于 outputs/resource-comparison-investigation/。旧结果不回写；缺完整告警计数的旧事实资产需重新解析并重跑。未重启或宣称服务热加载，未自动打开报告、提交真实Trace或覆盖其他未提交修改。


### 2026-10-22 操作轻量基线和计数守恒（本次修复）

已修复 C++ 已关联基线轻量帧被展示过滤、报告汇总依赖展示来源清单的问题。报告可从旧保存结果的紧凑帧清单投影遗漏行，不重读 Trace、不重新检测丢帧。解析失败/不可用来源保持未知，不按零计数；partial 来源已保存的有效计数保留。

计数口径：总帧 = 正常 + 丢帧 + 待确认。待确认表示检测状态未知，不表示未做详细根因分析。100帧、2丢帧、0待确认时正常98；若另有23待确认，则正常75。绘图样本与完整操作范围分别标注，不能以单个操作子集代替整份报告总量。

## 验证

- 报告专项 38 passed；原生实际调用专项 9 passed；架构检查 20 passed。原生专项显式绑定构建产物，核对 DLL 和全部源码哈希。
- 实际 ftrace execute/reduce 与保存投影：donghu_tieba_frame 两侧各1帧，1正常/0丢帧/0待确认；donghu 两侧各6帧，5正常/1丢帧/0待确认。
- 真实 Trace 跨分片、同一操作/执行：旧内核基线绘制0，修复后1；该帧仍为正常帧。目标正常片段和目标丢帧片段一并保留；正常帧不增加逐帧查询。
- 合成100帧执行：目标98正常/2丢帧/0待确认，基线100正常/0丢帧/0待确认；普通查询账本数量保持2。
- 每侧1000正常帧控制组，预热后3次中位数旧 0.804s、新 0.936s，正常帧逐帧查询均为0。这是正常帧控制组，不是4000份真实Trace的吞吐验收，也不将主机波动认定为收益。
- 本地默认库已备份替换，并经新进程默认加载路径调用验证。SHA256：bac7150141bd41df1172715d3e106db7c0aab71153f594ca7b91f7b32daf0ee1。未重启任何正在运行的服务，未自动打开报告。

## 构建与边界

首次固定快照全量构建75个生产单元通过；真实输入随后发现该快照截取了并行修改中质量计数缺少初始化的中间版本，该失败版本未交付。刷新已完成的工作区初始化修正后增量构建73命中/2编译通过；保留随后新增的资源投影后，最终74命中/1编译通过。全部正常/未配对标记/畸形行/空线程名探针均可成功解析。保留现有未提交修改，没有回滚其他修改。

完整回归未全部通过：本机缺少 ijson、FastAPI 等依赖，另有现有 canonical_step_joins_saved_focus_and_behavior_without_changing_input 报告重点发现断言失败；未改写该断言或冻结基线。相关失败日志保存在本目录。实际原生执行、上述专项与真实输入测试已通过，不能据此声明全仓测试通过。

原始 Trace 未修改。分析和测试副本仅位于被 Git 忽略的 outputs/operation-frame-counts-fix；没有提交真实 Trace、私人配置、测试产物或其他未提交修改。原生 ABI、事实缓存版本、检测阈值、半开区间、根因优先级、预算与取消规则未因本修复变更。旧报告需重新生成；缺完整紧凑帧事实的历史结果需重跑分析，不能凭空把未知帧补成正常帧。


### 2026-10-22 操作测量投影提交前复查

复查本轮四个 Python 报告投影、原生头文件打包清单、四个行为测试文件及架构文档。
职责仍为读取已保存事实、身份保护和结果投影，统计继续委托既有 C++ medians；
不增加 Trace 查询、根因规则、ABI 或缓存版本。本轮未修改 C++ 源码。

发现并修复深层 IO 身份保护与 saved_io_objects 的深度口径不一致：结构容器不再
消耗根因层级。新增深度16边界覆盖四种 IO 分支，验证不同目录同名文件脱敏后仍
独立、原始结果不变。同步契约，修正 UML JSON 的无关缩进；保留既有记录与段落重排。

使用已有 .test-deps-operation-measurements 补充当前 Python 缺少的依赖，未安装新依赖。
首次测试还因 basetemp 父目录未创建而有夹具错误；父目录创建后重新验证。最终专项
45 passed（包含实际原生 execute、保存后报告重读和架构契约）；扩大报告/架构集合
51 passed、2 failed；保存报告/版本对比/结果存储集合55 passed、1 failed，共151 passed、
3 failed。三项失败用 HEAD 的四个原投影模块在内存中替换后均同样复现：两项为本机
psutil_windows 缺少 heap_info，一项为大报告夹具的重复观测身份被原生版本比较拒绝。
未修改其断言或冻结输出，不宣称全仓通过。验证记录位于 outputs/precommit-review-20261022。

UML 模型、07-history PUML/DOT/SVG 的全部成员一致，SVG XML 有效；原生打包清单
146个文件均存在、无重复且已跟踪。未重建或替换原生库，未打开报告或重启服务。
提交仅包含明确列出的代码、测试、配置及文档，临时测试目录、依赖和 outputs 均不纳入。

## 2026-10-22 已匹配帧的调度差异根因（有意业务变化）

普通 Trace 的可信 frame_match（baseline_normal / baseline_jank）在原始单帧调查后，
由 C++ append_frame_differences 对具体目标帧及 baseline_frame_reference 调用共用调查内核。
调用内 witness 模式复用事实 owner、函数测量、供给反事实、优先级及等待链规则；
不读取已发布结论来判定差异，不生成预览或执行上下文扩张。Python 只按单帧标题和详情
模板投影原生比较结论。新增 comparison.investigation.schema=native-frame-difference/1，
causes、state_deltas_ns、state_order、minimum_difference_ns 与配对观察身份持久保存。
原始第一根因、hypotheses、验证与总体统计保留；新增差异不进入原根因统计。

按五状态正增量降序调查，相等按原五状态顺序。取消 10%／1ms 解释门槛，仅要求正整数
纳秒差异；不要求所有状态都劣化或整帧净耗时差大于某比例。Running 先对目标完整墙钟
做满供给反事实，包含非 Running 时间，只以该帧真实 threshold_ms 判定是否仍丢帧；
基线缺频率点不否定目标供给事实。不能消除丢帧时按同名完整函数的排他 Running 正差
选择最大者，排除帧外壳与 Binder 传输包装。Runnable 优先比较同优先级语义下实际
优先级变化，否则比较 Runnable 期间竞争线程的 Running 增量；不使用整个帧窗口负载
代替。Sleep 比较锁等待及已验证唤醒依赖的阻塞贡献；IO 按文件，D 按 caller 对比。
结论名称复用单帧模板，时长和次数进入详情。

已匹配基线帧中没有目标观测点时，该点基线值按 0 比较，包括函数、锁、IO、竞争线程
及阻塞线程；缺一类点位不取消其他已知轴。整份基线来源／作用域不可用、身份不明或
约束排除仍显式记录，不虚构匹配。未知频率不能证明供给不足，未知优先级不能当作
优先级 0。差异原因由原生内核写入 causes，报告不因该字段原先未接通而静默回退。
这不是结构重构的输出等价声明，冻结 golden 不重写。ABI、事实缓存版本和既有查询
预算保持；新增生产源及打包清单必须同步，实际原生构建／smoke／ftrace 回放验收。


### 双帧差异根因验证收口（2026-10-22）

候选 `outputs/frame-difference-20261022/perfsage.dll` 使用实际生产 76 个 C++ 源，
Clang C++17 / O3 / Wall / Wextra / Werror 严格构建；最终库与清单全部源／头摘要一致。
新增纯原生差异 smoke、实际 ftrace 的五状态／缺点为零／嵌套排他 Running／优先级
优先／供给反事实及报告展示均执行。最终针对回归39 passed，合并扩大检查108 passed、
1 failed。全21组C++ smoke独立执行20 passed、1 failed；最后数值身份修正后重跑差异、
共用调查和依赖内核三组均通过。UML权威源与04-kernel的puml/dot/svg已同步生成验证。

保留两项既有失败，不更新冻结预期：population smoke 的 source_b_rebased（415行）；
M03全正常目标人口状态实际partial、预期count_only。使用同一生产对象、仅删除新增
frame_difference_investigation调用的原生参考候选，两项同样复现。该参考只用于验证，
不是生产回退或第二套分析规则。测试日志与reference来源说明均在上述outputs目录附近。

同一合成帧对，两侧函数／原始首因／validation_hypotheses／ledgers的完整core对照一致。
8个暖样本中新增阶段约2–3ms；不同并发验证负载下的逐轮墙钟、CPU和新阶段耗时均保留在
`outputs/frame-difference-perf-20261022/`，不据此声称4000份Trace已通过规模验收。
早先before/after引用较旧源码代次，不作为本次行为等价依据；有效对照为before-current
与after-final，前者只省略新增阶段。最终摘要为`outputs/frame-difference-20261022/verification.json`。

等待图已完成时复用原查询身份的预算收据及原始等待证明，只刷新当前帧数值内核；
不能依赖缓存命中时不会再执行的投影回调，也不能更换身份领取另一份等待图预算。
差异模板读取原生impact_duration_ns展示增量贡献，目标排他Running仍单独显示，
防止把目标全部耗时当作新增影响；旧单帧模板的默认参数与输出保持。
