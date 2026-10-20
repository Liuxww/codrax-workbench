# A10 接收 RG8：逐项 owner 与返修边界

2026-10-18，`a10-rg8-owner-intake/1`。本次只接用户指定的11项，不按RP主题接管文件。
实际接收、审查/作者摘要、登记快照、源码锚点和检查结果见 [机器接收件](A10-RG8-intake.json)。
本件是owner确认与局部返修设计，不是原提案二次审查通过或在线规则实现。

## 1. 审查版本与现状

RG8.json顶层revision=1保留首轮历史；依次叠加append_only_rounds，最后同proposal_key获胜。
第4轮补齐逐项裁决，第5轮为静态完整性收据、无新裁决。不得只读顶层的待收RP29/RP30文字。
本次限定集合为5 accepted、4 revise、2 needs_evidence；accepted仅研究准入。

现有K01仍有陈旧note：RP29写“仅BitmapFactory目标像素采样是L2；ImageDecoder……只有L1”。
实际`unit_image_solution.cpp`已有bind_decode、decoder_target、decoder_reuse；
prepare_image_change会分别分发目标尺寸、相邻复用和BitmapFactory采样。
`unit_resource_solution.cpp::prepare_resource_change`的image_target_size仍进入该函数；
`OptimizationEvidence::resolve_checked`/SourceSnapshotVerifier::verify_block保留最终条件与源码前像核验。
这是给A17的**登记纠正证据**，不关闭decoder identity、texture/readback或媒体缺口。
当前源码存在、已交历史原生检查、这次现库验证、设备部署与实际收益分开。

本次读取现有`research_pool.reviewed_decisions(owner='A10')`的封闭登记视图，
实际snapshot/revision和各项是否已登记由接收件保存。不将未登记项偷偷追加到A17制品，
不改变原知识/ABI/事实缓存/预算版本。已有U01/U02和S01/S02成果接续，旧交接保留。

## 2. 逐项接收与唯一owner

| proposal_key | RG8裁决 | A10本次接收范围 | 协作／越界边界 |
| --- | --- | --- | --- |
| RP29.E01.existing-image-capability.v1 | accepted | 复用现有目标尺寸/相邻解码复用/采样及最终核验链；交K01纠正证据 | A05确认动作门沿旧合同；A17更新登记。图片策略源码仍原RS2 owner |
| RP29.M01.media-codec-coverage-declaration.v1 | accepted | 仅接内部codec未知和Java提交不能证明执行/显示的边界；保留具体来源需求 | A17/R00补固定frameworks/av、OH media来源；A05不据提交发动作；不新增codec规则 |
| RP29.W01.web-content-producer-only.v1 | accepted | 只复用真实内容生产者事实和已有明确目标范围 | RP08精确键需纠正核对，见下文；A05/A17协作，不接管其它框架文件 |
| RP29.X01.rejected-claims.v1 | accepted | 复用八条禁止推断，剔除作者“未审依赖也无编译点位”的全局外推 | A05用于动作门/文案；A17登记限定语义，不晋升新规则 |
| RP30.R04 | accepted | 只接数据源/开关、符号/发射、构建映射三组补证及三态 | 不以长期不可得判所有版本无可观测规则；不实现符号扩展 |
| RP29.F01.image-decoder-trace-identity.v1 | revise | 接收返修义务：改包含方向和pre-density语义、分离三种完整性、逐项反例和内存成本 | 不写原RP29文件，不收紧现有bind_decode；A05的F02由A05继续负责 |
| RP29.F03.texture-upload-caller-witness.v1 | revise | 接收准备/上传区分与宏名、跨线程/后端/失败反例补证 | 没有完整上传见证不扩大texture_upload；公共adapter/头交A01，原资源模块不接管 |
| RP30.R02 | revise | 接收计量返修，保留marker calls/union，unit_cost未知 | 与A03/M03或RP16既有工作量口径对齐；A05不能据伪单位成本生成动作 |
| RP30.R03 | revise | 拆开纯共享元数据、准入收紧、低门槛计数、regex缓存四件事 | 不改两路原准入/顺序/输出；后续变化由独立业务提案/构建性能验收 |
| RP30.R05 | needs_evidence | 逐符号来源/发射/构建/语义待证，MD/JSON清单差异显式保留 | 扩旧ID命中可改旧calls/impact；未证符号不进入两路分类器 |
| RP31.P05 | needs_evidence | 复用已有同CPU×目标Running×scope交集；补kernel/handler/采集/控制/驻留事实清单 | 不接管fact_store/unit_sources；不按vector名推责任，不自动关中断/绑核 |

**明确不接管**：RP29.A01.readback-consumer-gate.v1、RP29.F02.decoder-target-trace-crosscheck.v1、
RP30.R01的唯一owner是A05。A10只交共同事实/反例，不能把它们改成A10任务。
RP31其余项和RP32仍沿原owner；本次不恢复R14或响应端到端实现。

### W01交叉引用的实际冲突

本次实际RP08作者JSON列出：P01 guest/直接Surface、P02 Flutter、
**P03 RNOH阶段与跨宿主批次**、**P04 ArkWeb消费模式/输出ID分域**。
因此RG8/W01中的“协同RP08.P03”不能直接登记成网页同机制duplicate_of。
本件保留原审查引用，同时向A17/RG8提出核对P03/P04的具体协作请求；
P03可提供共用宿主/阶段约束，但不是已经审过的ArkWeb替代来源。
未确认前不改原键、不冒认P04已准入，也不重审/编辑RP08产物。

## 3. F01返修稿：身份与时序，不修改既有解码规则

RG8固定来源为frameworks/base@99b01a65cc4c104933788b3143285ab6bae65827，
ImageDecoder.java blob 419929a390072169e3aa6c0b4167d54426d38a97，
JNI blob 90fd3d87cba7f2a256bc3a56bef2b28b82a5bb83。
此次尝试只读本地固定Git对象时超时，没有重新取得正文字节；以下逐行语义引用RG8已核证据，
不把此次失败写成正文重核通过，也不据此断言blob缺失或设备不可观测。

正确方向是Java外层ID#段包含后续JNI解码调用，不能要求JNI包含外层ID#。
Java:1860–1865先建立ID#再computeDensity；2117–2122仅在desired与encoded不同才写dw/dh。
`setTargetSize(encoded_w,encoded_h)`仍可能调用setter而没有dw/dh，密度处理还可能改变后续目标。
用pre_density_desired_before描述此阶段，不能命名final_output或setter_not_called。

三种证据独立：

1. 字段完整：某次ID#文本可按固定版本语法解析；字段缺失有明确含义，不能以未打印dw/dh推setter未调用。
2. 来源完整：原始点位未截断、来源字段语法与长度可验证；有URI字符串也不等于内容身份。
3. 有效输入身份：内容/资源代次、配置、密度、目标对象/生命周期和实际消费可证。前两项成立不自动满足第三项。

拟有界匹配键至少为source/physical_execution/clock/process+thread incarnation、外层source_call、
嵌套depth、实际JNI source_call；同线程最邻近并不够，异步/跨源/不同密度或重入歧义保留unknown。
新字段是未来共享严格C++解析器的设计输入，不在Python解码或旁路覆盖现有bind_decode。

返修验收必须有：setter=原尺寸、ID#之后密度改变、两个来源截断后同名、同URI不同内容代次、
嵌套重入、裁剪缺begin/end、错线程、取消/容量截断；原始Trace→正式内核保留旧诊断和计量。
没有新原生结构/allocator测量前，作者“≤192字节”撤为**未验证**。
成本须含固定列、validity、候选索引/容器capacity、字符串/intern表、关系索引、分配器成本及峰值，
并单列借用源驻留；不能只数payload长度或借别的Point sizeof证明本结构。

## 4. F03返修稿：准备事实、上传、等待分开

固定HardwareBitmapUploader.cpp blob 236c3736816e0b5962294200b4e795110043d673，
同frameworks/base commit。RG8核到442–475包含格式、转换、分配和提前失败，470才进入上传；
187–225另有runSync/Fence，244–274的Vulkan分支在lambda里发射ATRACE_CALL。

准备段应保留为准备事实；只有真实上传执行/请求见证成立才进入实际上传机制。
不能把整个allocateHardwareBitmap作为旧texture_upload输入，再靠detail文字解释掉分类错误。
caller准备CPU、上传线程CPU、caller等待与GPU设备执行分别计量；没有设备GPU事实就不报纯GPU成本。
缺请求/服务/返回关系时，不把近邻上传线程拼到caller。

宏发射名仍待固定头和调用点共同核验：必须保存该pin的ATRACE_CALL定义、宏展开/编译器边界和
lambda实际__func__结果。函数在外层叫onUploadHardwareBitmap不足以证明lambda发射同名。
本次没有宏预处理或原生探针运行，故不填一个猜测的实际trace name。

验收矩阵：format无效、分配失败、未上传就退出、GL与Vulkan、嵌套准备/上传去重、
两个caller交错且无请求身份、错线程、Fence超时、预算/取消；先原始事件→已测轴，再看typed准入。
任何新分类/映射调整都需单列业务变化，不能称纯结构重构。

## 5. R02与R03：可确定纠正的计量和替换合同

`supplementary_work.cpp` record把命中的marker索引追加到markers，再将状态交集累入combined；
emit使用区间并集，输出仍按rule-major/原函数次序。它没有生成完整业务执行身份。
因此10ms的外层调用加一个[2,8)内层marker后，calls从1变2、union仍10ms，
`union/calls`从10变5只是计数层级变化，不能叫单位成本改善。另一个例子是原命中[0,2)，
扩符号后又命中[3,7)，同一个json_parse ID的union从2变6，不是“仅新增ID”。

返修合同：原calls仍为marker_calls、原impact保留真实状态交集并集；不回写既有字段含义。
拟单位成本必须另外具备business_execution_ref、完整业务执行数、规模值/单位、覆盖、
同一执行/数据/代码版本、inclusive/exclusive范围、共享/并行归属及目标关键路径。
缺任一项保留unit_cost=null及具体缺口，不以0或临时近似数替代。
切窗、递归、外内包装、不同payload、数据规模变化及丢marker都需独立反例。

R03分为四个独立变更单元，当前都未获在线实现准入：

| 单元 | 可接受的后续边界 | 必须验证 |
| --- | --- | --- |
| 仅共享分类元数据 | 两路分别保持旧正则/顺序/selector和原准入/最小阈值/输出 | A路stack&&original.closed；B路non_stack、marker_complete、同线程条件各自保留；替换前后逐值一致 |
| 收紧supports | 显式业务变化，独立审查范围/拒绝原因 | 原始完整但窗口裁剪不同、async、错线程、缺字段与原支持样本，不能重录冻结基线 |
| 新增低门槛计数 | 单列附加结构和消费者，不冒充已有支持计数 | 阈值前后的calls/impact、人口、原首根因与排序 |
| regex对象共享/缓存 | 真正复用编译对象才可能减少构造，不只是抽字符串 | 同构建同输入测构造数、搜索数、编译/查询耗时、常驻与峰值字节；取消/线程安全/生命周期保持 |

现有A路supplementary_mask为static模式，B路function_work_causes内仍逐次patterns.emplace_back。
不承诺“26→13”或任何提速；此件仅登记当前差别及可验收条件。

## 6. R04/R05/P05与媒体网页：逐项待补证材料

| 项 | 必须取得的具体材料 | 仍保留的未知／实现owner |
| --- | --- | --- |
| R04数据源/开关 | 采集器版本、启用tag/探针/采样来源、捕获配置及丢失/过滤覆盖 | 未采集/内联/混淆≠没工作；A10消费，A17/R00登记来源 |
| R04符号/发射 | 固定repo/commit/blob/path/行，方法语义及实际Trace/采样发射控制流 | 函数源码存在≠会出现在Trace；A10/R12后续定向适配 |
| R04构建映射 | 库版本、build-id/符号化/混淆映射、feature/backend及目标部署 | 不可得只限制该版本/采集；不写全版本no_observable_rule |
| R05各JSON/序列化符号 | JsonReader/JsonWriter/Parcel逐方法正文与发射；Gson.fromJson/Moshi.adapter的MD/JSON差异需作者统一 | 不把adapter创建/peek/flush/close全当解析或纯CPU；未证符号不扩旧ID |
| R05摘要/AEAD | 具体库repo/commit、API全执行/分块/终止语义、发射与构建 | 无对应依赖固定版本则unknown，不能只因EVP/MD名称写新规则 |
| P05中断 | kernel commit:path/include/trace/events/irq.h和实际handler/driver，irq/softirq/ipi字段与命名空间、entry/exit/嵌套/丢失、设备映射 | 同vector可能多handler；A10消费，解析/Store/持久化由原owner，当前没有字段迁移授权 |
| P05动作与成本 | 必要tick/IPI/唤醒义务、权限与具体配置点、错误/回退、字段/字符串/索引/缓存schema新增驻留 | 不自动关中断/绑核；保留现有阈值/覆盖；逐行真实成本与新原生验证尚未运行 |
| M01媒体 | frameworks/av与OH media固定commit/blob/发射路径、codec实例与Surface生命周期/代次、输出Buffer/消费者和成功端点 | 已核Java releaseOutputBuffer(render=true)只是请求渲染；来源尚缺，不虚构精确pin或codec成本 |
| W01网页 | Chromium/ArkWeb固定版本、renderer/GPU/宿主进程代次、子Surface/Layer/Buffer到操作目标与实际采样/输出 | TextureView更新通知不是宿主采样；P03/P04引用先对齐；现有producer事实复用 |

上述是具体取证请求，不是新增研究/机制已经完成。每组分别记录source_verified、capture_observed、
inferred、unknown，来源不可得不能升级成全平台否定。只有审查通过的可实现子集才进入原共用C++。

## 7. 八条反例的限定接收

1. image_decode存在不直接证明主因；还需实际目标、关键路径和贡献。
2. 两次同名解码不证明同有效输入、缓存未命中或可删除重复。
3. Decoding WxH是最终输出尺寸，不自动等于codec采样像素。
4. CPU到gralloc外层段含准备/跨线程/等待，不是纯GPU上传耗时。
5. sync_wait可超时或源无效，不证明GPU慢或读回成功。
6. ShaderCache load/store不证明本帧编译或命中；未审Skia等依赖仍未知，不外推“框架没有编译点位”。
7. Java MediaCodec提交不能测codec服务/硬件内部成本或成功显示。
8. image_encode名称正则命中不证明框架固定发射器或真实输出；未核依赖保持未知。

这些约束复用现有机制/方案边界，不作为新增ID，不收紧原已冻结准入。

## 8. 交A05/A17的具体协作件与验收状态

- A05：E01沿原目标尺寸/相邻复用/采样及最终验证器，不重写；F01给你F02的
  observed_desired_before/pre_density、measured_output_before、proposed_target_after三轴。
  新旧目标可以不同，不能因旧540×960、新270×480不等而拒绝；此处仅接RG8共同约束，F02仍归A05。
- A05：R02不提供单位成本、重复必要性或收益门；R03不通过共享表暗中收紧supports；
  R04三组补证可供你生成needs_evidence，R05未证符号不可当动作来源。
  A01/readback与R01数据配方仍是你独占项，本件不代改、不代准入。
- A17：按精确proposal_key及最后裁决修订绑定本件证据，纠正K01 ImageDecoder L1陈旧note，
  保留三个原gap；将W01的RP08.P03/P04引用冲突单独记录，不能静默合并不同机制。
- 当前无list_threads/send_message_to_thread工具；本件与A10-handoff是实际共享交接渠道，
  没有发出跨聊天消息，也未收到A05/A17对本次接收件的确认。

本次检查只覆盖作者/审查SHA、逐项owner与裁决、现有登记快照、实际C++接缝和研究逻辑反例。
源码静态存在和离线逻辑算例不证明现库行为；不构建/加载/替换DLL，不跑重型基准，不改变预算。
今后工程验收须原始合成Trace/日志→正式原生调用→保存/读回，包含正例、错身份、非关键路径、
缺覆盖、预算、取消/恢复及旧首根因/计量不变；不能只手造最终diagnosis。
本次没有设备部署/真实Trace/真实业务收益验证，不发布，不打开报告，不修改业务应用，不恢复R14。
