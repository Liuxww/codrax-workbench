# A05：RG8 方案条件接收与返修材料

2026-10-18，开方 A05。此材料响应用户本次逐键交接，仅服务丢帧、启动慢和操作响应慢。RG8 JSON 顶层是历史修订1；本次按 append_only_rounds 的最后同键裁决组成当前修订4视图，修订5只是静态完整性收据。2项限定 accepted、2项 revise，返修状态没有自改为 accepted。离线 JSON schema 仅用于交接一致性，不是新运行合同/ABI。

用户已授权 advisor 的 S01 窄范围编辑；该授权不扩为 RS2 图片策略或共享验证器写权。当前台账仍有 source freeze 与独立功能/性能窗口，因此本次只写 A05 独占文档并静态核验，不编译、不运行 CABI、不做基准。研究门不需要重新实现已有内核能力。保留既有 S01/S02、作者 RP29/RP30/RP32、RG8、A00 台账及冻结基线原文。

## 生产现状与接口边界

- knowledge_revision 沿 optimization-knowledge/4-resource-solutions，20条 Recipe，Gate 仍为 measured_work/full_invalidation/same_queue_release/capture/forced_sync；没有 repeated_work。
- advisor::eligible → advise → gate → OptimizationEvidence::resolve → resolve_checked → proposal 是现有调用链。本次没有接入新调用或字段；Gate::measured_work 的 true 只允许已有诊断生成条件候选，不证明业务动作可实施。
- readback_defer/input_critical_path 没有 L2 adapter；resolve_checked 早返回 semantic_evidence_adapter_not_implemented。缺证继续 candidate / research_level=1 / conditions_required，不能从本表到 ready。响应入口尚未接入，不能制造 finding/diagnosis；已有 jank/startup 不依赖暂停 R14。
- repair-proposal/1 的动作、before_after_behavior、preconditions、component_locations、verification_plan、rollback_plan、solution_evidence_reason 等沿既有投影；实际位置与 role=upstream_reference 分开。proposal ID 公式不变，未知不填零，收益 expected_effect.estimated_gain_ns=null。五类数据机制无配方仍保留 reviewed_solution_knowledge_missing。
- SourceSnapshotVerifier::verify_block 位于 native/unit_source_verification.cpp；expected非空且≤4096字节、换行数≤15（最多16行），源码文件≤1MiB，并核hash/位置/代码块。支持多行不表示任意异步程序都可验证；合法控制流/消费者仍须专项事实，不再以“只支持单行”为既定阻塞。
- 下列 observed_desired_before / measured_output_before / proposed_target_after、输入/对象/请求代次等是研究核对概念，不是已新增公共字段。跨模块生产/消费字段由 A10 与原专项 owner 提供精确来源，再交 A00 协调契约/UML/行为验收。

## 逐键接收与返修

### RP29.A01.readback-consumer-gate.v1

裁决：accepted；A05状态：limited_L1_received。现有 recipe 与 advisor 可产生 L1；resolve_checked 对此返回 semantic_evidence_adapter_not_implemented，无 L2 路由。

| 要素 | 条件材料 |
| --- | --- |
| 动作 | 仅当读回/编码为附属义务时，解除目标对它的同步依赖；不是取消必要截图。 |
| 位置/前像 | 实际截图/读回/保存请求入口及消费结果的应用调用；上游 Readback/RenderProxy 仅参考，实际 before/source hash/构建仍缺。 |
| 修改前 | 目标被附属读回/编码结果阻塞。 |
| 修改后 | 必要目标独立完成，附属结果仍有明确消费者、错误/取消/输出和释放路径，且不立即重新 join。 |
| 正确性条件 | 必要目标与附属义务可区分；截图/保存本身为目标则禁止移出<br>真实消费者及完成时点已证，不由函数名或主线程返回推定<br>源帧/Buffer/Fence 所有权和生命周期覆盖异步消费；Fence 未就绪不访问像素<br>前后合法控制流均已核，错误、超时、取消、资源归还和回退完整<br>目标完成路径不立即 join；源无效/超时不伪称存在像素输出 |
| 验证（待执行规格） | 合成原始输入分别覆盖必要截图、附属截图、立即 join、源失效、超时、取消/资源释放；未来正式原生路径，尚未执行<br>分别核目标与附属结果完成、像素/编码一致及消费者；影响和等待不相加为收益 |
| 回退 | 保留原同步调用与所有权路径；任一正确性/生命周期/资源或目标延迟退化恢复原实现。 |
| 未证事实 | 消费者/输出义务；源帧生命周期；实际位置与源码前像；合法前后控制流；验证与回退证据 |
| 未准入 | graphics-readback-defer-contract/1；新 L2 adapter；新增预算维度；以核验器只支持单行为阻塞理由 |

### RP32.O01

裁决：accepted；A05状态：limited_L1_received。recipe 已有；advisor 未消费 interaction_latency，新响应接线未实施。R14 保持暂停，独立既有 jank/startup 路径不等待它。

| 要素 | 条件材料 |
| --- | --- |
| 动作 | 复用必要目标不等待附属输入/响应处理的既有条件；只接收待证动作材料。 |
| 位置/前像 | 同事件/请求实际业务回调、响应消费者与目标交付依赖处；未有可核实际前像。 |
| 修改前 | 必要目标与非必要解析/附属内容共用完成条件。 |
| 修改后 | 业务允许时先交付正确可用子集，附属错误/取消/完整结果仍履行。 |
| 正确性条件 | 已授权触发、端点、具体责任段同源/同执行/同请求且有真实消费者；不得伪造 finding/diagnosis<br>必要与附属义务已证；输入顺序、安全、持久性、事务及完整结果目标不被破坏<br>端点/责任段未知只限制本响应动作，不阻断已有丢帧/启动能力<br>部分结果不能误导；网络等待不视为全部客户端可省 |
| 验证（待执行规格） | 未来原始合成输入经正式原生路径覆盖必要回调、必需 IPC 应答、误导性部分结果、端点缺失、同段双动作；尚未执行<br>同段贡献只去重，独立请求响应不按时间并集合并；验证首内容和完整完成、后续操作、错误/取消 |
| 回退 | 恢复原完成条件/输入顺序和全量交付；回归时撤回拆分。 |
| 未证事实 | 已授权触发与端点；责任段与消费者；必要/附属义务；实际位置/前像；验证/回退 |
| 未准入 | 新响应端点/段规则；新的响应输入合同；伪造诊断绕过准入；恢复 R14 |

### RP29.F02.decoder-target-trace-crosscheck.v1

裁决：revise；A05状态：revision_material_pending_review。现有 image-decoder-target-size-contract/1 与 rewrite 模板已支持尺寸更小的方向；本轮不重复实现、不新增 schema 或拒绝规则。

| 要素 | 条件材料 |
| --- | --- |
| 动作 | 返修交叉核验设计，沿现有 decoder_target 模板核旧源码前像和参数，再核拟修改新目标；不加新旧尺寸相等门。 |
| 位置/前像 | native/unit_image_solution.cpp::decoder_target 的实际应用 ImageDecoder.decodeBitmap 语句；RS2 策略只读，未取得编辑权。 |
| 修改前 | rewrite_literal_target_size 的 before 使用绑定旧 measured output 的字面量；add_target_size_listener 的 before 是无 listener 的既有模板语句。 |
| 修改后 | after 使用 proposed_target_after（现有合同 target_width/height），例如旧 540×960 改新 270×480；仍需现有使用/质量/密度/方向/裁剪等门。 |
| 正确性条件 | observed_desired_before 是旧 listener 后、密度处理前的观测；缺 dw/dh 不证明 setter 未调用<br>measured_output_before 是同线程同完整调用的旧输出；不能把旧 desired 无条件等同旧输出<br>proposed_target_after 是新合同目标，绝不要求它等于旧 dw/dh<br>按所选现有模板核旧前像/字面量，再由 resolve_checked 调 verify_block 核实际源码；新目标按既有 downscale/aspect/scale/use 门<br>F01 的 ID# 外层包含 JNI decode，不能反向嵌套；setter(encoded) 可无 dw/dh，computeDensity 在 ID# 后仍可变目标<br>已设置尺寸不等于最优；非单位密度/裁剪等不能解释时保留未知，不擅自扩展现有模板 |
| 验证（待执行规格） | 待审矩阵：旧540×960→新270×480且前像正确可走既有模板；新540×960由旧门 image_decoder_target_not_a_downscale 拒绝<br>旧前像参数不符由实际源码核验拒绝；setter(encoded)无dw/dh不得判未设置；密度改变时不将 desired/output/after 混同<br>真实原始 Trace/日志→正式原生结果、缺事实/错代次/版本/取消/恢复与首根因/ID对照仍待执行；不以手造 diagnosis 验收 |
| 回退 | 本轮未改产品规则；未来任何新拒绝条件须单列业务变化、保留旧模板并经专项 owner 与 A00 对齐；图片质量/目标交付退化恢复旧源码。 |
| 未证事实 | F01/A10 严格解析及 pre_density 来源/歧义信息；非单位密度下 observed desired 与 output 关系；实际前像/消费者和目标像素依据；返修独立研究复审和正式原生矩阵 |
| 未准入 | 新目标等于旧trace尺寸的拒绝门；无dw/dh等于未setter；已setter等于最优；返修自认研究准入 |

### RP30.R01

裁决：revise；A05状态：revision_material_pending_review。五类数据机制目前无动作配方，保留 reviewed_solution_knowledge_missing；没有新增 json_parse_once/serialize_once/sort_scope/compression_net/crypto_algorithm_fixed 或 Gate::repeated_work。

| 要素 | 条件材料 |
| --- | --- |
| 动作 | 拆为同有效输入重复消除和必要工作成本优化两条研究路径；撤回 calls≥2 驱动重复动作及统一 repeated_work 门的设计。 |
| 位置/前像 | 实际解析/写出/排序/压缩/加解密调用与消费者位置必须有源码前像；名称/marker 发射位置仅上游参考。 |
| 修改前 | 重复路径：同完整有效输入/配置/请求代次重复执行且至少一次可省；成本路径：必要执行本身成本较高，允许单次大工作。 |
| 修改后 | 重复路径保留相同消费者结果、副作用和错误义务；成本路径保持协议/算法正确性及安全约束，只改变已证可控实现或工作规模。 |
| 正确性条件 | calls 是 marker 命中数，wrapper/递归/不同 payload/token/分块更新可≥2且必要，不是完整业务执行数<br>重复路径需输入摘要/内容代次、对象/配置代次、请求代次、完整边界、消费者、副作用、可省的具体执行及合法位置<br>成本路径需完整一次执行、输入规模、算法/参数、必要输出与可控实现；不要求 calls≥2<br>没有身份/来源/完整性只列定向补证，不创建重复动作；没有成本动作证据也不补动作<br>impact 是调用与状态交集并集，不是收益，不能以 impact/calls 作为单位业务成本<br>复用 D14/D15 和 database_plan/allocation_lifetime，不新增同名规则，不改旧统计/排序 |
| 验证（待执行规格） | 五类逐项正反例见 data_cases；均为待执行验收规格，不是本轮原生测试<br>未来原始合成 Trace/日志→正式 native 路径同时验同身份、错代次、近邻、必要工作、单次大工作、缺事实、版本、预算/取消/恢复和根因不变 |
| 回退 | 本轮未创建五个配方/新 Gate；未来准入后逐项保留旧实现与行为基线，消费者/副作用/协议/安全或资源回归撤回对应动作。 |
| 未证事实 | 五类真实输入/请求/对象代次 producer（A10协作）；完整执行边界/消费者/副作用；可省工作或必要工作可控成本位置；RP30 S01-S03 正文/行号及设备采集适用性；返修研究复审与正式原生测试 |
| 未准入 | 按 calls≥2 创建重复动作；按 calls=1 排除全部优化机会；通用缓存或安全降级；新配方/门直接上线 |

## F02 模板、字段与拒绝出口

| 核对顺序 | 现有字段/函数 | 处理 |
| --- | --- | --- |
| 绑定旧调用 | decode.name/start_ns/end_ns、tid；bind_decode | 同线程、完整调用与调度覆盖、歧义按旧门；不从邻近 marker 拼接 |
| 旧输出 | decode.width/height，经绑定 Decoding marker 取得 | 对应 change.measured_output_width/height，不能偷换成新目标 |
| 旧 desired | F01 待证观测，RG8 标为 pre_density | 仅来自已核旧身份段；无 dw/dh 不说明 setter 未执行；不从 encoded 尺寸自补 |
| 模板前像 | template、bitmap_expression、source_expression、declaration_prefix；decoder_target | rewrite_literal_target_size 的旧字面量为已测旧输出；add_target_size_listener 沿无listener前像。不能为覆盖其他形态放宽源码门 |
| 新目标 | image-decoder-target-size-contract/1 target_width/height | 新540×960对旧540×960被 image_decoder_target_not_a_downscale 拒绝；新270×480不同于旧dw/dh不构成冲突；新目标仍逐项过维度/比例/尺度及使用语义门 |
| 新目标正确性 | pixel_use/geometry/density/animation/color/allocation/decode_options/quality | 未证按现有 image_decoder_use_or_geometry_unknown 等拒绝；不解释密度/裁剪即未知，不扩模板 |
| 实际源码 | OptimizationEvidence::resolve_checked → source_verifier_.verify_block(change_site,before,...) | 专项 prepared 不能绕过源码 hash/位置/前像最终门；失败保留原 reason |

F01 setter/密度/包含方向更正依据 RG8 修订4引用的 ImageDecoder.java@99b01a65...:1860–1865、1905–1953、2117–2122；本轮未独立取得该 Java 正文，不宣称再次原文核验。已独立核读本地 decoder_target 与共用 verify_block。F01事实生产归A10；不代为扩解析器。若将来加入新的拒绝条件、改变模板支持集或知识版本，均须单列业务变化，不能作为本次表述纠错混入。

## R01 五类的两条路径（返修，尚未准入）

重复消除的门是同有效输入/配置/请求代次、完整执行边界、消费者与必要副作用和确切可省执行；marker次数不是这些事实的替代。必要工作成本优化独立研究输入规模、算法/参数、必要输出与实际可控实现，单次大工作也可保留补证机会；两条路径都不得凭影响量生成收益。以下正例均为证据齐全后的研究条件，不是已实现配方或已执行用例。

| 机制 | 重复消除正例条件 | 重复反例 | 单次成本机会条件 | 成本反例 | 验证与回退关注 |
| --- | --- | --- | --- | --- | --- |
| json_parse | 同完整不可变 payload/配置/请求代次两次完整解析，结果可共享且第二次无必要副作用；仍待事实证明。 | wrapper+inner 或递归为同次执行；两个 payload 各解析一次；流式不同 token 各消费必要。 | 单次大 payload，消费者确认只需可合法独立取得的子集且完整验证/错误义务仍保留；需具体源码实现。 | 消费者需全量结构/校验，不得因规模大删验证。 | 比较消费者值/错误/生命周期；失效或不同 payload 恢复独立解析。 |
| data_serialize | 同对象不可变快照/协议/权限/请求代次被重复完整写出且一份相同结果足够消费者。 | 不同对象快照、不同收件权限、增量 token 或有序协议步骤均必要。 | 单次大写出可减少已证不被协议及消费者要求的中间表示/拷贝；必须有实际位置及前像。 | 必需字段/顺序/持久格式不得删改；Parcel 不冒充通用持久化替换。 | 字节/协议兼容、收件隔离、顺序、错误与回滚。 |
| data_sort | 同不可变集合代次/比较器/稳定性/请求代次重复完整排序且无中间状态消费者。 | 集合已变、比较器不同、wrapper递归或各请求独立消费者；稳定全序不可删。 | 单次大排序，若真实消费者只需已证明的 TopK，可研究保持精确 TopK 的具体实现；不按次数排除。 | 消费者要求稳定全序/边界顺序时不得改 TopK 或近似。 | 规模、重复键/稳定性/边界值、消费者结果、完整执行及符号实际可观测性。 |
| compression | 同字节内容/字典/格式参数/请求代次重复完整压缩且一份结果足够，无分块状态依赖。 | 流式分块、不同 payload、字典代次变化、必要独立封装不视为重复。 | 单次大工作在目标协议允许的参数/实现内研究 CPU、输出尺寸和传输路径总成本；不默认减压缩有收益。 | 协议固定参数、已压缩/加密数据或传输增量抵消 CPU 节省时无已证收益。 | 解压一致、格式/字典/错误、CPU与字节/路径各轴；失败恢复原参数。 |
| crypto | 仅在协议与安全语义证明同完整请求重复封装可省且不改变nonce/随机性/防重放/审计义务时保留研究机会；当前无此证明。 | 分块 Update/Final、不同nonce/消息/请求代次或必要独立鉴权均不可删除。 | 单次大工作只研究相同算法/安全强度/校验义务下已证等价的可控实现，需具体版本/设备及前像。 | 不得弱化密钥/随机性/校验或共享跨权限敏感结果；marker名称不证明库/算法/安全合同。 | 固定算法版本、测试向量、分块/空输入/错误/认证失败、nonce与副作用；无真实安全合同停止。 |

五类都须补真实原始合成 Trace/日志→正式 C++ 检测→实际 advisor 结果的验收，不能以手造 admitted diagnosis 替代。A10协作补 producer、符号来源/版本、完整边界与代次；A05仅消费已证事实，未来具体机会扩展仍需原任务派发与研究复审。本轮未运行这些矩阵，不承认 RP30 S01–S03 的短摘录/blob 身份等于正文控制流核验。wrapper/递归、两个payload、token、分块Update、单次大排序五类反例须保留。

RP29.E01/M01/W01/X01 与 RP30.R04 只接限定证据/反例/补证清单；不推出通用缓存、纹理复用、codec或网页内部方案。database_plan、allocation_lifetime 与 D14 同有效输入规则直接复用，不加同名平行规则。

## 本轮检查和剩余

实际检查为本地静态接收核对：审查最后逐键裁决、三组作者 MD/JSON 绑定、现有函数与拒绝出口、模板前后像及17个输入摘要。检查收据另存 outputs/sprint-20261018-a05/rg8/static-check.json。它不是原生业务用例、Trace验证、工程验收或收益证明。

本次没有产品代码/知识/合同/ABI变化，没有新的真实原生调用、编译、性能或4000份吞吐结论；S01历史原生结果不计作本次返修验收。现有 proposal ID、ready门、首根因与统计未被改动（由源码字节不变支撑，非新业务测试）。返修待RG8/原作者复审；事实待A10/原专项owner补齐；readback和响应L2均未获本次准入。R14仍暂停，不自动开展下一任务，不发布/改真实业务应用/打开报告。

## 绑定的只读输入

| 文件 | SHA256 |
| --- | --- |
| docs/agent-tasks/implementation-v2/research-reviews/RG8.md | e1eb39da0d1330375dba4e09faf57f374a5ef76e2703c29c3c04a3a800e58913 |
| docs/agent-tasks/implementation-v2/research-reviews/RG8.json | 83e3c1c9f5f1994ea1a2ce824e19dd8895d921c1cdab61a6353f43296a275257 |
| docs/agent-tasks/implementation-v2/research-deliveries/RP29.md | 327d7549492a09e3093564e0728271b635434c5ced75a66a07a824ff650f4de2 |
| docs/agent-tasks/implementation-v2/research-deliveries/RP29.json | 3b444573f187cca35d0f4d9a4e77b6b5c3dcf16773b81c84c9edfccfc23acdc6 |
| docs/agent-tasks/implementation-v2/research-deliveries/RP30.md | a86782d20e0fc1a3f117912f971a56e3d8a2efadbbe20f3489408522773c2f77 |
| docs/agent-tasks/implementation-v2/research-deliveries/RP30.json | 8b99242c267ad51e0e17e908f7de54a51822704e9b9816053acd4efa8a818244 |
| docs/agent-tasks/implementation-v2/research-deliveries/RP32.md | f9af880e52f34c1b40bf393f3571d5e565b2fca7900c4a424e254c3b608946a8 |
| docs/agent-tasks/implementation-v2/research-deliveries/RP32.json | 80c13f019b24ba7f03ef9fa4449454a9e1acfbf38b873a6413f16df9faf238cd |
| native/unit_optimization_advisor.cpp | 6dcec9d9fd570d25be32e1d347388fef32ec43da03f29e064ba05f4c24eddaf7 |
| native/unit_optimization_knowledge.cpp | aec745c50f73e99135803d165c491fb3babb0f4e5a1ac8054924467d6fee19b4 |
| native/unit_optimization_knowledge.h | 581e2e968a68435bca6b0dbc069173b286e1758ca3733c7b4a56302d2eee2ca6 |
| native/unit_optimization_evidence.cpp | 547677d2355976ee9be6bb62b93d11bc02307cfba3e3717e640c2086884afc85 |
| native/unit_image_solution.cpp | 6e5efc4c4505953d1bfab7f2f1f4d094e409389f727b03dc71763dff373d88a0 |
| native/unit_resource_solution.cpp | 8fbc99604fe50e912fe86d727a82195678852f2532fc5f3a2f4885ebbfe04b6b |
| native/unit_source_verification.cpp | 61da852c5a2d0158019356d00d732d4896547131ea75ce91c588fd2d4e4bf63b |
| native/supplementary_work.cpp | e0a15b526351ea7f30d5c4ca58e99fcd28a220d13c885ab8d329a0642dc72d5a |
| native/unit_supplementary_explanations.cpp | 75e44446cf300013567fcb74c74ab4cafde804b1693477cf50f06603981425fe |
