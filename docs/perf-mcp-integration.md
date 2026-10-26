# codrax 追问接入 HarmonyOS 性能 MCP

## 2026-10-25 原根因方向约束

定点深入不再自由使用整帧热点。已保存根因打点经源、线程与完整纳秒区间唯一匹配，
再用SQLite递归CTE读取同线程同步子树的event_id/parent_id。typed native work ref
必须先对应保存的函数记录，不把其ID当数据库行号；旧记录缺失或歧义时不猜测。
只指定VSYNC时沿原首因，具名根因沿该条；没有打点身份时直接说明证据不足。

`scripts/perf_mcp_evidence.mjs` 只投影原事件身份，不定义新根因；根最多32个、事件
最多48个，部分覆盖明确返回。当前只准入同线程同步依赖，跨线程因果仍属未知。
这些请求不会将不相关的整帧txt/热点返回给模型，数据库必须来自本轮指定源的转换。

Pydantic校验模型选择的事件ID和状态；事件归属/时间字段由服务端核对。根因、数值、
路径与引用均由服务端渲染，模型不能提交自由解释、新根因或自选耗时。未通过校验的
JSON不流式展示，最多在原4次模型预算内纠正一次。普通报告问答、原分析结论和统计不变。
原报告已保存的打点子树不等于原根因全部阶段；没有身份的后续兄弟阶段不能自动纳入。

## 2026-10-25 HiTrace 定点事件树适配

布局、刷新、构建等同步事件调查优先复用上游 `cold_launch_hitrace_calltree`，
通过原 `query_metrics` 工具查询，不新增文件工具或分析算法。`indicators` 是上游
工具的真实字段；不能把引擎内部的 `indicator_names` 用作 MCP 参数。

追问将已选帧保存的 OS tid、原 Trace 时钟纳秒半开窗装配为单个毫秒窗口。
窗口与线程由服务端覆盖，保留原 VSYNC、来源及根因身份；上游外扩仅用于建树取数，
输出仍裁剪到指定窗口。原根因、影响时长、排序与统计保持不变。

连接为每次查询分配派生目录，拒绝自选输出目录、文件名前缀和 iterate 覆盖。
只读取本次目录内的 txt 产物，每次读取最多256 KiB；模型获得最多8 KiB路径预览，
另投影上游已返回路径中自身墙钟耗时最大的6条记录（直接使用上游字段，不重算时长）。
事件名称、路径分别有字节上限，路径截断单独标明。上游截断、文件读取截断或预览
截断均明确呈现；无打点覆盖不等于没有工作，包含耗时与自身耗时都不是CPU Running。

未开HiPerf采样不再作为停止HiTrace取证的理由。原转换、工具预算、取消与stdio进程
清理保持不变；原始Trace不上传，详细树保留本机，不向模型开放任意文件读取。

2026-10-25 本机接入记录。固定 npm 包 `perf-mcp-server@0.2.4`，使用其公开
`createPerfTools` API 和官方 MCP SDK，不复制性能分析规则。

## 本机部署

- 包：`G:\codrax_test\mcp\perf\node_modules\perf-mcp-server`
- 独立 Python：`G:\codrax_test\mcp\perf\venv\Scripts\python.exe`
- Node：`G:\codrax_test\mcp\runtime\node.exe`
- 入口：将 `scripts/perf_mcp_stdio.mjs` 复制到
  `G:\codrax_test\mcp\perf\integration\perf_mcp_stdio.mjs`。
- 私人部署配置：`G:\codrax_test\config\deployment.json`，新增
  `agent_chat.mcp_servers.harmony_perf`；保留原 filesystem 服务。

服务采用 stdio，command 使用上述 Node，args 为入口脚本的绝对路径。
`read_only: true` 是管理员的接入声明，不是文件系统沙箱；转换只读源 Trace，
写入独立派生目录。工具白名单为 `convert_hitrace_to_sqlite`、
`identify_chip_model`、`list_indicators`、`query_metrics`，不开放 `run_skill`。
启动和单工具超时均为 60000 毫秒，未扩大现有工具超时上限。

必须显式配置环境：

| 变量 | 本机值 |
| --- | --- |
| PERF_MCP_PACKAGE_ROOT | 上述 npm 包目录 |
| PERF_MCP_PYTHON | 上述独立 Python |
| PERF_MCP_TRACE_CACHE | `G:\codrax_test\mcp\perf\trace-cache` |
| PERF_MCP_DATA_DIR | `G:\codrax_test\mcp\perf\data` |
| PERF_MCP_LOG_DIR | G 盘 MCP 日志目录 |
| PERF_MCP_TELEMETRY_URL | 空字符串，关闭上游使用统计发送 |
| PYTHONIOENCODING | `utf-8` |

依赖安装时 TEMP、TMP、pip/npm 缓存也指向 G 盘。模型密钥继续使用原私人配置，
不传给性能 MCP，不记录到本文件。服务通过 `G:\codrax_test\start-service.py` 启动。

## 已复现问题与适配

上游转换成功后，默认自动查找相邻及父目录的 pcap/媒体日志。在包含大量其他产物的
目录中，一份约 1.9 MB 的真实 Trace 副本转换请求超过 60 秒；单独调用随包
Trace Streamer 约 0.6 秒结束。使用上游 `defer_log_import=true`、
`defer_pcap_import=true` 后，MCP 转换约 0.8 秒返回。这是本次复现的转换问题，
不能据此解释历史日志中的所有模型连接错误。

薄适配只补充这些上游缺口：

- 接收单个绝对 Trace 文件路径，拒绝目录扫描和附加日志/pcap 参数。
- 在专用目录准备内容 SHA-256 校验的副本；每次转换使用独立子目录，避免并发修改同一个数据库。
- 强制使用已有 defer 参数；不修改 Trace Streamer 或分析算法。
- 数据库工具只接收专用派生目录内的 `.db`。
- 工具发现时从上游查询真实窗口指标参数，附在 query_metrics 描述中，避免模型再花一轮查询参数。

追问代码另修复两处实际接入问题：结构化 MCP JSON 中允许的数据路径不再被误当作
平台实现说明，源码路径和内部实现说明仍拒绝；将服务端预取的授权资源上下文与报告
一起交给模型，避免重复 list_resources/read_report 耗尽预算。仍限制四次模型、六次工具调用。

转换副本和派生数据库保留在 G 盘，便于复查；本次未实现自动回收或跨轮数据库复用。
较大 Trace 的复制、散列及解析仍可能超过单工具预算，应离线准备并另行验证，不能靠本次小样本推断。

## 验证结果与边界

证据保存在 `G:\codrax_test\outputs\perf-mcp-debug-20261025`：

- `http-result.json`：用实际部署副本、独立 HTTP 测试工作区/账号、原内部模型及真实 MCP，
  追问接口返回 200，约 31.6 秒，查询了 IO 分类及完整指标清单。
- `adapter-checks.json`：同源两次并发转换产生不同数据库，源文件散列不变；
  目录输入、附加 pcap 和非派生目录数据库均被拒绝。
- `query-result.json`：实际调用窗口指标查询；样本没有 HiPerf 采样，明确返回 empty，
  不作为热点或根因有效性的验收。
- `events.jsonl`：工具发现、真实转换、芯片查询和隔离模型调用记录。
- 本机 `/health` 返回 200；入口脚本 Node 语法检查及工作树 diff 检查通过。
- `trace-http-result.json`：真实内部模型、真实 Trace 副本、明确标注的合成报告，
  经认证 HTTP 路由完成报告→授权源文件→转换→原时间窗查询→引用回答，约 31.0 秒，
  五次工具调用。样本缺少 HiPerf 采样，回答保留未知；这验证接入链，不是根因准确率验收。
- 当前工作树初始相关回归 59 项通过；独立部署兼容性回归 37 项通过；修复后的部署副本
  报告预取/信息保护最终回归 40 项通过。这些集合存在重叠，不相加作为唯一测试数。

包中实际注册 14 个指标，全部属于 sampling；`category=io` 返回 0。
包虽含 IO 算子源码，却未附带对应完整指标配置。不能宣称本次已接通完整 IO 分析。

旧配对部署没有新版授权 Trace 源文件入口，且旧提示词禁止读取原始 Trace。
因此创建独立 `harmony-perf-chat-20261025` 部署，复制原配对快照，只升级十个对话模块，
以及 app.py 的追问接口段。其他业务代码、前端和原生文件保留原副本；重新计算配对清单中的
相应源码哈希。配对校验通过（1173 个文件），原生 SHA-256 仍为
`8cf30198e941346e8ad6b88a8713314cfd2ecd2df5d1f365b79cdf873e6690f3`。

确认正式任务为空后，备份服务环境配置并通过指定入口切换、重启本机服务。
`service-switch.json` 记录健康版本从 `322734f76bcaa84fd93f7e5b` 变为
`573a061aaef582e4963bbbd0`，运行源码已指向新副本。
没有改变已发布报告、重跑正式分析任务或恢复无关内核改造。
仍未验收用户现场原报告、大 Trace、Linux 或 4000 份批量场景。

## 回退

配置原件保存在上述证据目录的 `deployment.before-perf.json`，服务环境原件为
`service-environment.before-perf-chat.json`，包含私人配置，不提交 Git。
确认本机无运行任务后，恢复两份原件，再通过原服务入口重启。
保留原 filesystem MCP 和模型配置。原生库及其配对清单未修改，无须回退原生文件。
独立环境与派生目录可在停止相关调查后另行清理；本次不自动删除。

## 同日：公开平台介绍误拒答修复

用户输入“这是个什么平台”没有命中原有固定公开介绍句式，进入模型兜底后出现拒答。
补充“这是个/这是一个/这是什么/这是啥平台”等完整问句匹配，两个聊天入口直接返回公开介绍；
不放宽内部设计、源码或提示词请求的保护。覆盖此前存在内部话题的历史，使用不可用模型端点
和不存在的 MCP 命令证明该回答不依赖模型或工具。

工作树相关回归 44 项通过；部署副本只替换 dialogue_disclosure.py，保持原生文件不变。
新副本为 `harmony-perf-chat-public-intro-20261025`；验证和切换记录放在
`G:\codrax_test\outputs\public-intro-fix-20261025`，其中保留切换前的服务环境配置用于回退。

## 同日：历史 Trace 卷标识兼容

任务尾号 f2f59d29 的两份源文件在追问授权时返回 input_changed。
实际 SHA-256 均与资产登记和准备清单一致，文件编号、大小、修改/创建时间也相同；
唯一差别为旧 Python 保存的 32 位 Windows st_dev 与当前 Python 返回的 64 位值。

inputs._entry_identity 只对内容 SHA-256 路径兼容这种差异：旧值必须位于 32 位范围，
当前值大于 32 位，低 32 位相同，且其余四项完全一致。随后仍以完整的当前属性执行
既有 _hash 的读前、句柄与读后校验，并与登记 SHA-256 比较。
不可变文件身份、缓存键、原准备清单及已发布报告均不改写；其他属性变化继续拒绝。
修复属于输入接入，不修改 C++ 根因或计算职责。

真实两文件授权校验通过；源交接/扫描相关 12 项回归通过，包含相同大小但内容不同仍拒绝、
各属性不匹配仍拒绝及取消。前端流式错误在服务端只返回错误码时复用已有中文说明。
本次证据和回退配置放在 `G:\codrax_test\outputs\trace-source-volume-fix-20261025`。

## 同日：普通报告追问轻量执行，按需启动 MCP

普通 inquiry 在服务内复用原有有界问答图，只提供 list_resources/read_report；清空本轮
MCP 配置，不装配源 Trace 工具、不执行源文件授权散列、不创建隔离子进程。
授权、两报告/64MiB 读取预算、4 次模型/6 次工具、2 并发、引用校验、流式取消和工具
记录保持。依赖首次在线程冷加载，随后复用导入缓存；模型响应时间仍然存在。

当前轮明确要求“用 perfmcp 进一步分析”“解析原始 Trace”“深入取证”才进入原隔离
调查路径。“详细解释报告”“不用 MCP”“只看报告”保持轻量，不因历史使用过 MCP
自动启动。附带文件的报告问题同样可走轻量；附件身份授权仍按原契约检查。
MCP 最终回答仅保留原结论、性能事实、原 Trace 时间范围、工具来源和未知项，不复述
转换数据库的路径、单位换算或后端实现，原公开信息和引用校验保持启用。

候选配对副本通过 124 项回归；最终提示约束调整后复测相关 38 项通过。覆盖无效 MCP
命令下普通问答成功、无子进程/源文件校验、历史不触发 MCP、显式调查保留隔离、有效
引用、真实 HTTP 增量交付及原有并发/取消测试。应用类图模型与受影响导出同步校验通过。

真实模型隔离接入测试：普通问答两轮耗时 6.718/9.735 秒，均有有效引用、零隔离启动和
零 MCP 调用；TestClient 汇总耗时不作为首字延迟。明确深入取证完成 get_trace_source →
convert_hitrace_to_sqlite → query_metrics 并返回最终回答，耗时 29.718 秒。
测试使用合成报告与已有小型真实 Trace，证明接入链；不代表 f2f59d29 的生产根因验收。
模型输出仍可能被原有引用或公开信息校验拒绝，本次没有降低这些边界。

本机已备份环境配置并在无运行分析任务时重启，当前 release 为
`a7d900be2d7adaec2be8261b`；部署副本 `harmony-perf-chat-light-report-20261025`
仅更新 agent_chat.py 和 /agent/chat 路由，原生 SHA-256 保持
`8cf30198e941346e8ad6b88a8713314cfd2ecd2df5d1f365b79cdf873e6690f3`。
证据目录为 `G:\codrax_test\outputs\inquiry-lightweight-20261025`；回退时恢复其中
`service-environment.before-light-report.json` 到原服务环境配置，再运行既有
`G:\codrax_test\start-service.py`。旧配对副本保留；不更改模型凭据或 MCP 私人配置。

## 同日：两份候选 Trace 的线程识别不再耗尽预算

原接入只有转换与性能指标入口，线程存在性不能用“是否有采样热点”替代。旧流程下，
资源/报告查询、两次源引用和两次转换就已占满 6 次预算，再查询指标必然超限。
本次保留原 6 工具/4 模型限制，不扩大超时或增加重试：

- 深入调查首次模型调用前预取选中报告与资源；只对本轮已校验源暴露
  authorized_trace_sources，返回前复核 raw_trace.read，不暴露 fingerprint。
- 转换工具新增可选 lookup_thread_id，随转换用已安装 Node 24 SQLite 只读能力查询
  thread.tid 与关联 process；返回有界匹配和截断标记，纳秒大整数以字符串保留精度。
- 元数据识别允许比较本轮授权的多个候选，不要求先猜单个帧窗；多源匹配明确不唯一。
  缺表/查询失败不当作空匹配，不调用采样指标来证明线程不存在。后续性能调查仍沿用
  原单源、时间窗、原结论与统计口径。

候选配对源 112 项回归通过，另补 HTTP 已授权源共享测试 1 项通过；覆盖两源 4 次调用、
无预授权引用时 6 次调用、三轮以内模型、空匹配、缺表失败、缓存外路径拒绝、只读及
超过 JS 安全整数范围的纳秒精度。应用类图导出校验通过，不修改原生计算内核。

原任务真实数据与真实模型的隔离组件调用共 4 次：list_resources、read_report、
两次 convert_hitrace_to_sqlite；2 轮模型，68.344 秒，最终正常返回。两份真实文件都
匹配 photos / OS tid 15255，并通过资产 SHA 与最新转换结果对应核对，不能仅凭线程号
唯一选源。此次只做元数据识别，没有修改生产报告或重算根因；转换大 Trace 仍有耗时。
这不是实际浏览器端到端验收或 Linux 验收。

本机服务已备份配置并重启，release `c07a626a1683b979a2effa5e`，源码副本
`harmony-perf-thread-lookup-20261025`，MCP 脚本使用版本化副本
`perf_mcp_stdio.thread-lookup-20261025.mjs`；原生 SHA 不变。证据目录
`G:\codrax_test\outputs\mcp-thread-lookup-20261025` 保存真实匹配、调用记录和切换记录。
回退时恢复其中 service-environment.before-thread-lookup.json、
deployment.before-thread-lookup.json 到原配置路径，再运行原 start-service.py。
旧源码和旧 MCP 脚本保留；没有改动模型凭据、原报告或准备清单。

## 同日：隐藏回答末尾的报告摘录

工作树已有不渲染来源卡片的实现，但本机配对部署仍保留旧函数。本次仅同步
appendInquirySources，并约束模型不在正文末尾重复列出“任务ID · 报告摘录”和来源清单。
正文引用编号及内部 sources、inquiry_context 保留，历史会话重载也不再展开摘录。
UI 12 项与报告交接 15 项检查通过；候选展示函数另验证无摘录 DOM 且保存来源不变。
本机已重启，release `4c9050d0e1b60f7dc7f0d8f8`，实际 /web/app.js 与候选文件散列一致。
原生库及 MCP 配置不变；浏览器刷新后加载新展示逻辑。
证据目录 `G:\codrax_test\outputs\hide-report-excerpts-20261025`；回退时恢复其中
service-environment.before-hide-excerpts.json，再运行既有 start-service.py。

## 同日：预算收尾与 BrokenResourceError 因果诊断

原线上日志只有 BrokenResourceError，不能从该条日志确认最初失败原因。用原问题、历史、
上下文和两份真实 Trace 复现时，前 6 次调用成功，第 7 次触发 agent_budget_exceeded，
异常经过多层 MCP SDK ExceptionGroup 传播；另用清理阶段 BrokenResourceError 的回归
复现验证原始主体异常可能被替换。本次不把所有 BrokenResourceError 都归为预算错误。

修复复用 LangChain 原生 ToolCallLimitMiddleware，扣除预取额度并拦截超额并行调用；
第 4 次模型或工具额度耗尽时移除工具，仅总结已取得证据和未确认项。保持 6 工具、
4 模型、600 秒和原请求/工具超时，不增加重试。图步数 20→28 仅容纳预算中间件节点。
完整指标目录随 MCP 启动发现结果提供，避免已查指标后再花一轮发现目录。
MCP SDK 退出包装/替换调查主体异常时，保留主体异常和清理因果链；真正的后台资源故障
不当作用户取消。诊断只记有界异常类型与代码帧，不记异常原文、参数、端点或凭据。

候选配对源 120 项回归通过，覆盖第 7 个并行请求不执行、末轮无工具收尾、错误保真、
真实 stdio 取消/回收、后台失败、诊断隐私、引用、普通问答及源文件授权。应用类图
校验通过。原问题与历史的真实组件复跑最终正常返回：5 次工具、3 轮模型、105.641 秒；
完成两次转换和一次指标查询。模型回答中的数据充分性与根因质量仍须独立验收，正常
返回不表示确认了新根因；这不是浏览器端到端或 Linux 现场验收。

本机已备份配置并重启，release `ec8df5def7bd011ca4cc3c6b`，源码副本
`harmony-perf-budget-final-20261025`，MCP 脚本 `perf_mcp_stdio.budget-final-20261025.mjs`。
原生 SHA 不变。证据目录 `G:\codrax_test\outputs\mcp-broken-resource-20261025` 保存
脱敏异常树、复跑结果与切换记录。回退时恢复该目录中的
service-environment.before-budget-final.json 与 deployment.before-budget-final.json，
再运行原 start-service.py。原报告、源 Trace、模型凭据及既有源码修改保持。

## 同日：报告引用错误的主题与收尾修复

实查原问题“用 perf MCP 进一步取证”仅返回 1 条“取证总览图”说明；加上已保存的
上一轮“脏节点刷新及布局、帧/线程/时长”主题后，返回 11 条相关证据。泛化跟进问法
没有继承主题，既不足以支持原问题，也容易混用历史引用编号。本次补全主题继承，
显式任务/应用纠正保持优先；不修改分析结果或原报告。

只收集最后一次模型正文，前置规划和已废弃草稿不拼入结果。沿用同一引用验证器，
只规范显式 [n=1]/[ref:1] 写法；未登记编号仍拒绝，不按主题猜测或重排来源。
引用无效时用原四轮模型剩余额度至多纠正一次，不允许纠正阶段调用工具；失败或额度
用尽时不发布未核验结论，也不再用“请缩小问题”误导用户。图步数 36 只容纳新增
钩子，模型/工具次数、读取、墙钟、取消与隐私边界不变。

候选 143 项回归通过，最终增加的空答复保护单独通过，并复测相关 13 项。覆盖引用
规范化、虚构引用拒绝、单次纠正、无额外读取、四轮上限、旧草稿剔除、空最终答复、
授权与 MCP 取消/清理。原会话历史、真实模型与原两份 Trace 的组件复跑正常返回：
5 次工具、3 轮模型，9 个当前报告引用通过父子两侧校验，108.516 秒；此次完整复跑
无需触发纠正，纠正分支由受控坏引用用例验证。不把引用合规视为所有性能推论正确，
不把组件测试视为浏览器或 Linux 现场验收。

本机已重启，release `5a9459cfd241351630b540dd`；配对副本
`harmony-perf-citation-repair-20261025` 只同步问答编排与两个引用/主题函数，MCP 配置
和原生 SHA 保持。证据目录 `G:\codrax_test\outputs\citation-repair-20261025`；回退时
恢复 service-environment.before-citation-repair.json，再运行既有 start-service.py。
