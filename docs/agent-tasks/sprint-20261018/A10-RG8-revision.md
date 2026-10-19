# A10 RG8 六项返修与补证

本件承接 A10-RG8-intake，不改作者 RP29/RP30/RP31、审查 RG8、公共契约或在线规则。
状态：研究返修件，提交 RG8 复审；原 revise / needs_evidence 裁决继续有效，不自行准入。

## 局部实施设计

1. 固定源码：在 A10 输出目录保存公开正文，校验 Git blob SHA-1 和 SHA-256，保存 commit/path、来源 URL、行号与读取结果。旧引用没有正文的不能继续称为已核实。
2. F01/F03：沿 ImageDecoder.java → JNI → hwui 和 HardwareBitmapUploader 的调用控制流逐边核实；将字段、来源、有效输入身份分开，将准备、请求、执行、等待分开。宏定义与 lambda 的实际编译名另测。
3. R02/R03：保留 supplementary_work 的 marker 次数/并集原口径，检查两路真实准入及构造位置。独立 C++ 探针只验证算例、布局及 regex 构造模型，不替代正式原生路径验收。
4. R05：建立统一逐符号清单，分开源码方法、显式 Trace 发射、采样符号和部署构建映射；摘要与 AEAD 不混用库版本，MD 独有符号逐项标识。
5. P05：固定公开 kernel irq 事件及调用点，核字段、共享 IRQ 和 entry/exit；公开参考版本与设备实际版本分开。内存按行对象、容量、字符串、索引分别计，不以 sizeof 冒充进程驻留。
6. 所有新计算仅位于 A10 独立研究探针，生产实现仍由原模块 owner 通过共用 C++ 组合点接入。失败、缺源码/映射、截断、预算、取消仍保持 unknown；不扩主调查，不恢复 R14。

接口版本仍沿现有生产契约，无 ABI、缓存、预算、冻结基线或业务输出变更。跨模块待对齐交 A05/A17/A00，未确认不落公共文件。

## 固定来源与证据层次

完整正文、commit/path/blob、SHA-256、行号和读取失败历史见
[固定源码收据](../../../outputs/sprint-20261018-a10/rg8-revision/verified-sources.json)及
[调用/发射锚点](../../../outputs/sprint-20261018-a10/rg8-revision/source-anchors.json)。
仓库路径与原始失败记录分别保留，复审以校验通过的正文收据为准。

| 来源 | 固定版本 | 本件用途／限定 |
| --- | --- | --- |
| frameworks/base | `99b01a65cc4c104933788b3143285ab6bae65827` | 与原 RP29/RP30 相同 pin；ImageDecoder Java/JNI/hwui、上传器、JsonReader/Writer、Parcel 正文重核 |
| frameworks/native | `2827a4a16b0340ecd07c2d5a6c89991799b362bb` | TraceUtils.h 同原 pin，blob `441b833b5dd70837f752ee290ce3c9f95e51a684` |
| system/core | `b8e07c25c4190f4338a6ce0394497925128d2609`，android-14.0.0_r1 | Trace.h / cutils/trace.h 的固定参考；尚无上述 base pin 对应 manifest/设备库构建桥接 |
| Linux v6.6 | `ffc253263a1375a65fa6c9f62a893e9767fbebfa` | irq.h、ipi.h、irq/handle.c、softirq.c、arm64/smp.c；不是设备内核已匹配声明 |
| BoringSSL | `64188f173d4bd19873db8a9d247470e9e1580ec2` | digest/SHA/HMAC/AEAD 头与实现；读取 HEAD 后先冻结 SHA，再按 SHA 读取；不能外推 OpenSSL 或设备 Conscrypt/provider |
| Android libcore | `4ce63484144d6e245ad55e7a0027ea075cbd804c`，android-14.0.0_r1 | JSONTokener、MessageDigest；不是设备 provider 版本证明 |
| Gson / Moshi | 完整 commit 见逐符号收据；Gson tag gson-parent-2.11.0，Moshi 先冻结 HEAD | 仅核 MD 多出的 fromJson/adapter；未宣称目标应用引入了这两个库 |

每个有效正文都重算 Git `blob <bytes>\0<body>` SHA-1，并与独立 commit:path 元数据及既有声明（如有）对比。
GitHub native 镜像 404、Linux raw 429 保留为失败历史，随后以官方 Gitiles 同 SHA 补齐；不把下载失败当不存在。
固定公共源码、编译推导发射名、设备实际捕获、部署映射、在线工程验收是不同状态。

## F01：ID# 身份与包含方向返修

唯一键：`RP29.F01.image-decoder-trace-identity.v1`。纠正原 JNI 包含 ID# 的方向。

[ImageDecoder.java 固定正文](https://github.com/aosp-mirror/platform_frameworks_base/blob/99b01a65cc4c104933788b3143285ab6bae65827/graphics/java/android/graphics/ImageDecoder.java#L1855)
1857 开外层 `ImageDecoder#decodeBitmap`，1858 创建 decoder，1860 回调 header listener，
1861 构造 `ImageDecoderSourceTrace` 开 ID#，1864 computeDensity，1865 decodeBitmapInternal 再进入 JNI。
因此静态 bitmap 路径为 **外层 decodeBitmap → ID# → JNI → native decode**，不是相反。
JNI/hwui 的具体发射点见 source-anchors 的 F01_JNI/F01_hwui；输出尺寸只能按对应 native 阶段解释。
实际名称依次为Java `ImageDecoder#decodeBitmap`、动态 `ID#w=...;h=...`、
JNI 258宏派生 `ImageDecoder_nDecodeBitmap`、JNI 357格式化 `Decoding %dx%d bitmap`、
hwui 477字面 `getAndroidPixels`，必要时485的 `Handling scale/origin/crop`。
ID# 在2144–2153受RESOURCES tag控制；native还受其编译/运行tag控制。
缺某个tag下的marker不能证明函数没调用。Decoding的bitmapInfo尺寸也不直接等于codec实际采样量。
Drawable 的动画分支走 AnimatedImageDrawable，不能要求所有 ID# 都有相同 bitmap JNI 子链。

2117–2122 只在 desired 与 encoded 不同时写 dw/dh；
listener 调 setter(原尺寸) 与完全不调 setter，可以得到相同 ID#。缺 dw/dh 不证明没调用 setter。
1905–1953 的 density 逻辑可能在 ID# 开始之后调用 setTargetSize；
例如 encoded=100×100、srcDensity=320、dstDensity=160、未提前 resize 且非特殊 nine-patch/兼容分支，
ID# 未打印 dw/dh，native 最终可能为50×50。这是阶段差异，不能误判身份串线。

拟附加列沿紧凑源引用，不覆盖旧 bind_decode：

| 列／状态 | 含义 | 不能推导 |
| --- | --- | --- |
| field_complete | w/h、可选 dw/dh 语法及原始 B/E 是否完整 | setter 是否被调用、native 最终尺寸 |
| source_complete | src 字段在本次捕获中未截断/缺失、原始字节范围可回指 | 字段描述等于文件/Buffer 内容身份 |
| effective_input_identity_known | 独立内容身份、输入代次及相关解码配置都已验证 | 单靠 URI/resource 名、同前缀或对象展示文本不能成立 |
| observed_desired_before | ID# 时的 pre-density desired；未写 dw/dh 则等于 encoded | 不代替 measured_output_before 或 proposed_target_after |
| parent/candidate source refs | 同线程代次、完整半开包含、直接栈关系与原始来源 | 不用最近时间、同名或两段相邻建立执行身份 |

重入时保留立即包围关系及候选歧义，不把外层 ID# 的尺寸绑定到内层 JNI。
来源截断碰撞反例以两个不同输入的相同可见前缀构造；未获得原始完整字段/内容证明时，
source_complete 或 effective_input_identity_known 必须为 false/unknown。不会用可见前缀 hash 充当完整身份。
缺端点、错线程、窗口裁剪、预算截断只保留局部观察，不变成否定事实。

给 A05/F02：三个尺寸轴保持独立；旧540×960、建议270×480可以合法不同。
现有 `unit_image_solution.cpp::bind_decode/decoder_target/decoder_reuse` 仍由原 owner 维护，
本件不收紧或替换已存在接口。新严格证据适配须经 A00/A01 的共用 C++ 组合点对齐后实施。

## F03：准备、真实上传与宏名返修

唯一键：`RP29.F03.texture-upload-caller-witness.v1`。
[HardwareBitmapUploader 固定正文](https://github.com/aosp-mirror/platform_frameworks_base/blob/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/HardwareBitmapUploader.cpp#L442)
442–475 的 allocateHardwareBitmap 包含 format 检查、453 转换、462 分配和449/463提前失败；470才调用 uploader。
**只有外层 marker 时只登记准备/分配范围，不能把整段映射进 texture_upload。**

| 路径 | 真实源码与发射 | 证据边界 |
| --- | --- | --- |
| GL caller | 171 ATRACE_CALL，188 `CPU -> gralloc transfer (%dx%d)`，189 runSync，219 Fence wait | GL outer/transfer 都可能早于实际 GL 调用失败；二者不是纯上传 CPU/GPU 成本 |
| GL worker | 200 glTexSubImage2D；先可能在192失败，之后可能在202/208失败 | 原 marker 无请求 ID 和实际 API 成功字段；仅靠转移段不能证明调用成功 |
| GL wait | 219–223 等待/日志/销毁，225 return true | 此 pin 等待非 satisfied 只记录错误，随后仍可能 return true；return true 不等于 Fence 成功 |
| Vulkan worker | 247 runSync lambda；248 ATRACE_CALL；266–271 Skia 调用、submit及 image 非空判断 | `operator()` 名称不唯一；还需后端、线程和请求关联。未审 Skia/driver 内部继续未知 |
| caller preparation / caller blocking / worker CPU / GPU device time | 分成四个测量轴，分别与目标路径求交 | 不把父子段、跨线程等待和设备执行重复相加，不把 CPU wall time 称为 GPU 时间 |

固定 Trace.h 39 是 `ATRACE_CALL() → ATRACE_NAME(__FUNCTION__)`，36 为 ScopedTrace；
cutils/trace.h 159–164 还受 tag 是否启用控制；Trace.h 在 `_WIN32` 下为空宏。
本次以未改动的固定 Trace.h、stub transport，使用本机 Clang 分别编译 Android arm64/armv7 LLVM IR：
外层普通函数字符串为 allocateHardwareBitmap / onUploadHardwareBitmap，**lambda 为 `operator()`**。
[宏编译收据](../../../outputs/sprint-20261018-a10/rg8-revision/macro-receipt.json)保留命令和 IR 字符串。
这是编译推导，不是 Android 设备实捕；base→libutils manifest、设备 compiler/build-id 仍待补。
TraceUtils 48–57 的格式化使用256字节局部 buffer，不能无条件外推到 Java ID# 的长度上限。

缺请求→worker、worker→返回、Buffer/Surface 代次或 API 成功边时，逐边保留 unknown。
GL/Vulkan、未上传失败、错线程、交错 caller、嵌套去重、超时、预算与取消均有独立用例。
不增加 name-only `operator()` 在线匹配，也不借 detail 文案掩盖 typed 分类错误。

## R02：计量合同返修

唯一键：`RP30.R02`。`supplementary_work.cpp::record` 85–90 追加 marker 索引与状态交集，
`emit` 25–34 对区间求并集并输出 markers.size；108–111保留 rule-major/原函数顺序。
它不产出完整业务执行计数。ABI 仍为2。

本次独立可执行文件直接编译当前生产 supplementary_work.cpp/interval_sets.cpp，
经 `perfsage_analyze_supplementary_work → perfsage_supplementary_columns` 核原核口径；
输入是 packed function/state 原始内核列，不是手造最终 diagnosis，也不是完整 Trace 接入验收。
断言为：一段[0,10) 的 marker 得 calls=1/union=10；增加[2,8) 内层 marker 后 calls=2/union=10。
10→5的除法变化不能称为单位成本下降。R05 同 ID 扩匹配的[0,2)+[3,7)反例另测。

原 calls/impact 保持原字段和含义，报告解释为 marker_calls/状态交集并集。
新增单位成本只在以下共同齐全时计算：完整 business_execution_ref 和执行数、
可比规模及单位（bytes/items，含分布）、覆盖与成功/失败人口、同输入/执行/代码代次、
inclusive/exclusive/共享/并行口径及目标关键路径。否则 unit_cost=null，保留原计数和并集。
切窗、漏 marker、递归包装、payload 大小不同、失败重试及共享工作均不得以 marker 次数补业务分母。
公共计量合同由 A03/M03/RP16 与 A00 对齐，不再维护第二套工作量定义；A05不能据此估收益。

## R03：共享元数据与业务变化拆分

唯一键：`RP30.R03`。两路现状：

| 路径 | 原准入／计量／构造 | 纯重构约束 |
| --- | --- | --- |
| analysis_evidence.cpp::supplementary_mask / analyze | 13个 static regex；stack && original.closed 后进入既有计量 | 原完整性、范围/selector、最小阈值、顺序和输出逐值保持 |
| unit_supplementary_explanations.cpp::function_work_causes | work_rules原顺序；2915–2918每调用构造regex；2932–2935 non_stack/async、marker_complete缺省true、thread_id缺省目标tid | 缺省语义与显式字段不能静默收紧；原 selector、threshold、IPC 分支与结果投影保持 |

拆成四个变化单元：①共享分类元数据（只消除表重复）；②收紧 supports（业务变化）；
③低门槛计数（新增附加口径/消费者）；④regex编译对象复用（生命周期/并发与成本变化）。
四者不捆绑，抽字符串表不会自动减少2917的构造。
本件独立探针从当前源码提取完整 work_rules，分别测逐调用构造与缓存模型的构造/搜索/命中数、
分配请求与保留字节；两模型输入一致。这不是已替换生产函数的性能对照，不据此宣称产品提速。
正式结构替换仍须两路各自正式原生行为对照，不重录冻结基线；本件未改源码。
该模型只含13条work_rules，不含2920另行构造的IPC regex，不能称为整条function_work_causes的总成本。

## R05：逐符号统一清单与可观测性补证

唯一键：`RP30.R05`。以
[统一逐符号清单](../../../outputs/sprint-20261018-a10/rg8-revision/symbol-inventory.json)
为本返修唯一列表：42个展开符号，逐行含 commit/path/blob/正文、定义/出现行、语义、文件内显式发射扫描、构建缺口及 online_admitted=false。
RP30 JSON的正则候选与 MD 独有 Gson.fromJson/Moshi.adapter 在该表分别标 origin；原作者文件不代改。

| 符号组 | 已补源码语义 | 不能据此准入的部分 |
| --- | --- | --- |
| EVP_DigestUpdate / Final / Final_ex；SHA1/224/256/384/512 Update/Final；HMAC Update/Final | 固定 BoringSSL 头及实现，区分分块update、终止、包装/共享底层；Final_ex是需明确评审的别名遗漏 | 不把一次update当一次业务摘要；原拟正则的边界不自动覆盖Final_ex；不能泛称所有OpenSSL构建 |
| EVP_AEAD_CTX_seal/open | 固定同一 BoringSSL 版本的AEAD实现，含失败路径；需要 in_len/ad_len、nonce/tag、算法/backend和结果 | 不与digest按名称合并单位成本；失败和只准备不能算成功业务消息 |
| MessageDigest.update/digest/doFinal | 固定 libcore中 update/digest 走provider；本类无doFinal方法 | 删除“MessageDigest.doFinal已核实”的候选主张；provider桥接/发射/部署仍未知，不借用Cipher.doFinal |
| JsonReader全列 / JSONTokener全列 | 固定方法正文：token/结构/递归/skip，不是每个入口都代表完整document parse | peek与内层递归不得增加业务执行数；私有方法可能内联，源码存在不证明采样栈中可见 |
| JsonWriter全列 | name/value/结构输出；flush/close可能调用下游I/O | 不把flush/close整段称纯序列化CPU；不能用名称判成功、主因或收益 |
| Gson.fromJson / Moshi.adapter | 前者多重包装/adapter委派，后者查找/缓存/创建adapter | Moshi.adapter不作为解析执行；fromJson wrapper不能逐层计业务次数 |

检查的对应方法所在文件没有为这些候选提供可直接复用的显式 Trace 发射点；
该结论严格限定到清单所列文件/版本，不排除依赖、应用 wrapper、动态探针或采样。
实际 marker 发射名因此填 unknown，而非用 API 名冒充。若用采样，则必须保存采集器/事件、
栈展开/符号化/混淆映射、build-id/ABI、内联/裁剪和丢样覆盖，不能拿采样点次数冒充调用次数。
`Parcel.java`仅作固定参考，不新增本轮未列的Parcel符号，也不替未固定OH运行时序列化来源给结论。

扩展既有 json_parse/crypto 等 ID 的命中面会改变旧 calls/impact：
旧[0,2)到新增[3,7)后并集2→6，不能要求“只新增ID、旧值不变”。
应分别验“无新增命中输入旧值不变”和“有新增命中输入的预期业务变化”，重新审查后才实现。
本件只补R04限定的数据源/开关、符号/发射、构建映射，不推全版本 no_observable_rule。

## P05：中断来源、handler及成本补证

唯一键：`RP31.P05`。沿用当前 `analysis_evidence.cpp` 238–265、679–700 的
**中断区间 ∩ 同CPU目标Running ∩ 请求scope**，原阈值与覆盖状态保持，向量不是责任主体。

[Linux固定irq事件](https://github.com/torvalds/linux/blob/ffc253263a1375a65fa6c9f62a893e9767fbebfa/include/trace/events/irq.h#L53)
entry记录irq及action->name，exit记录irq和ret，**未把action->dev_id/handler指针写进这两个事件**。
`kernel/irq/handle.c` 在逐action执行handler前后发 entry/exit；共享IRQ可以依次有多个handler，
ret文本handled表示非零，不应把它当完整driver成功语义；IRQ_WAKE_THREAD还涉及线程化handler。
softirq entry/exit/raise 使用vec与类别名；raise不是开始执行，entry/exit包围实际h->action。
IPI在固定 `include/trace/events/ipi.h` 与 arm64/smp.c 对应reason及目标CPU事件；
reschedule、call function、stop等是不同必要控制工作，不以reason名推出应用可关闭。

当前 `fact_store.cpp::Builder::event` 664–677仅按family/CPU/vector配栈，
完成行保留start/end、entry/exit tid/line和relation_kind，未保留IRQ name/ret。
因此丢掉了已有原始handler name/结果，不能从当前fact反推具体设备；即使补名，也仍缺driver绑定、
设备/内核build、共享IRQ及线程化下半部映射。此缺口交原owner：fact_store/analysis_evidence为RS2-2，
unit_sources为RS2-4，由A00核确切函数交接；A10不代改。
台账中的A01-V04只申请Store::save/write-only checksum，A02-V03只申请load_sources准备循环，
均不构成Builder::event、IRQ解析或整文件转交。
官方导出 `interrupt_payload=not_exported_as_queryable_rows` 与 raw SYS补充能力分别声明，
缺开关/丢事件/缺entry或exit/跨CPU乱配均保持partial，不能把无行解释为无中断。

内存必须按真实现有 CompactRows 计：每个标量cell为8字节bits+1字节type，行索引结构另计，
字符串通过字典去重，但schema键、字符串对象/内容、map节点、vector容量及临时Value仍有成本。
本件编译未改动 `CompactRows::append` 的源码摘录和真实头，测1024行现状、补3字段共享名、
补3字段独有长名三组 requested allocation/current/peak；结果与局限见成本件。
不以 proposed typed row sizeof 冒充现有 Store 行成本，也不把请求字节冒充进程USS。

完整数值、构建/运行命令、首轮探针失败与预热限定见 [成本实测](A10-RG8-costs.md)。

可控动作尚无设备证据，保持不可执行：需要确切driver/device配置、必要tick/IPI/wakeup义务、
权限、作用CPU/队列、回退与采集对照，再由A05动作门审查。不会自动关中断、绑核或修改设备业务。

## 紧凑列、预算及成本口径

F01拟行包含4个int64时间、3个uint64来源/线程代次/执行引用、4个int32尺寸、
4个uint32来源字节/flags/候选偏移、2个uint16候选数/深度。F03拟行包含6个时间、
4个uint64请求/线程/Buffer代次、4个uint32后端/状态/行号；候选为4个uint32。
布局及真实容量由独立C++探针测，不承诺旧提案“每条≤192B”。
F01单行之外还要算候选、来源池、容器头；F03同理。R02现有packed函数6×8、state4×8、
输出marker/union列与容量另计；R03 regex对象及内部节点与字符串表分开；
R05只交符号元数据，不声称已实现新parser的驻留；P05沿实际紧凑Store测。

无新主调查额度：研究候选先冻结内部上限4096 witness行/类、每行最多4候选、重入深度32、
来源字节池256KiB；所有额外payload（含容量、来源池/索引）还需受2MiB requested-byte硬门控制。
达到任一限制返回truncated/unknown，保留可读已完成证据，不改变首根因/预算/原统计。
这不是公共额度或线上默认配置；没有A00映射前，不增加主调查查询次数或自动拉大范围。
P05不扩原事件人口，拟字段/字典也须在原任务额度内，否则停在needs_evidence。
取消/恢复绑定source snapshot、版本、scope及水位，去重原始引用；不把中断处理截断作为完成。

## 逐边交接与复审边界

| 交接项 | 实际接口／证据 | 接收owner／剩余项 |
| --- | --- | --- |
| F01→F02 | pre-density observed / measured output / proposed after三轴、setter原尺寸/密度/重入反例 | A05，继续独占F02，未收到本次确认 |
| F03→动作门 | 准备不等于上传、GL超时仍true、lambda operator()、缺请求/worker/结果/代次边 | A05；A00/A01核公共C++适配接口，不新增在线匹配 |
| R02/R03→机会/方案 | unit_cost null；共享元数据不等于收紧准入；原输出/计量/顺序保留 | A03/M03/RP16与A00对齐计量；源码两路仍分别RS2-2/RS2-4；A05不据伪单位成本/未审支持发动作 |
| R05来源/可观测登记 | 统一42符号；库版本、发射未知、MD独有项、同ID扩匹配变化 | A17；未部署/无捕获不等于所有版本不可观测 |
| P05 parser/Store缺口 | Builder::event未保留name/ret；CompactRows成本、公开kernel发射与字段 | RS2-2/RS2-4原owner，经A00逐函数交接；不占A01-V04/A02-V03的其它函数申请；实际设备映射待补 |
| accepted既有纠正 | 原intake E01的ImageDecoder能力登记纠正、W01的RP08.P03/P04冲突继续有效 | A17，原有accepted限定不扩大；本次不代改K01/登记表 |
| 本次复审 | 本文、机器复审件、固定来源/发射/成本/反例收据 | RG8；等待复审，无已接受声明 |

交接渠道为A10-handoff与本件共享文件，没有跨聊天发送/回执。本次没有正式新规则、
原始合成Trace→正式产品原生→保存读回的新增能力验收；该验收在准入及实现后由原owner完成。
首根因、统计、预算、取消/恢复、冻结基线保留；不使用旧DLL/Python回退、不恢复R14。

所有权依据是实际ledger的file_reservations/protected_ownership，不按专题转交整文件：
unit_image_solution仍归RS2-3；analysis_evidence/fact_store归RS2-2；
unit_sources/unit_supplementary_explanations归RS2-4。A10本次只有本文、成本件、机器复审件、
A10-handoff追加节及自己的rg8-revision输出。既有A10 intake/U01/U02不改写。
