# RG2：OH 与宿主桥接独立审查

## 不可变第一阶段

冻结时间：2026-10-17T22:33:52.719103+00:00。此时未读取 RP05–RP08 作者提案。第一阶段规范 JSON SHA256：`80370423588d56a8184144ef975881fb596dcbea952df10caa86d95d99284f9e`。

**RP05**：FlushRenderTask N is page queue cardinality, not actual RenderTask executions or unique pixels. FrameNode IDs lack full content/lifecycle generations; repeated calls alone do not prove redundant work. Reuse existing OH CPU-stage diagnoses; exact state-generation adapters may be added but no automatic caching recipe.

**RP06**：Transaction selection/cache/sync routing differ from execution; UiFirst node id alone does not identify task generation. UnblockMainThread precedes Render. Historical cache generation CPU cannot be charged again to consumption. Need observed producer-task-consumer edges, not nearest time.

**RP07**：Existing BufferDependencyIndex and buffer_release recipe must be reused. Queue and sequence need acquired generation and first valid release, complete last-use/Fence/error-path proof; no generic early release or fence elision. Missing capture does not refute mechanism.

**RP08**：Guest direct Surface path already uses Binder/queue/sequence/cycle/batch associations. Time fallback finds a frame but not per-buffer presentation proof. Flutter/RNOH/ArkWeb require pinned adapter and actual marker-to-consumer identity; generic names/timestamps cannot establish framework support.

已读取七份固定原始源码并独立复算 Git blob 与 SHA256，全部一致。原始来源收据保存于 `outputs/sprint-20261018-rg2/auto-review/initial-source-verification.json`。

本审查只负责研究准入，不运行原生、设备或收益验收；未读取私有资料。graphic_surface 原文与三方支持域将在第二阶段明确补核或保留缺证据。第一阶段不得按作者结论回写。

## 第二阶段：逐提案裁决

只按当前内容摘要审查，不以作者自报验收；RP05/06/07作者revision=1，RP08未给统一revision，以MD/JSON双SHA固定。原第一阶段未修改。研究准入与实现、原生验收、发布和收益分别表达。

共15项：10 accepted、0 revise、5 needs_evidence、0 rejected。

| proposal_key | 裁决 | 可放行部分 | 未准入主张/下一步 |
| --- | --- | --- | --- |
| RP05.F01 | accepted | 补结构化局部工作/覆盖事实；复用现有Running并集与阶段事实 | 不准按节点名/次数输出冗余或新确定根因；A10对齐U-WORK，追加紧凑列/EvidenceRef；A01合公共声明，A02仅冻结/保存 |
| RP05.M01 | needs_evidence | 可复用必要条件与反例，不能关闭OH重复工作/配方缺口 | 不能把同名同id重复调用判可消除或复用Android配方冒充OH动作；A10补最小已发射身份链；A06核完整输入/中间消费者；A05核实际可控位置和副作用，缺采集时登记精确补证 |
| RP05.F02 | accepted | 局部身份分域、录制/命令尝试和缺桥事实；不建立通用FrameNode→RS桥 | HiTrace H1原文未独立读回；该部分只沿既有hitrace-semantic-name/1，不准新增S/F语义或自动补因果；A10复用原始类型与已核局部点位；H1补核交A10/A17，不阻塞已核RenderTask事实子集 |
| RP06.P01 | accepted | 复用事务完整tuple选择和阶段测量，不重复实现 | 选中事务不等于执行/节点归属/呈现，不升级原阶段为根因；A17按oh_rs_command_execution和rs_transaction_selection去重登记；A10仅保留未观测桥 |
| RP06.P02 | accepted | 局部DrawableCache/SubDraw/skip/Wait事实和缺代次拒配门禁；新增显式代次协议仍为待实现契约 | 不放行目前缺共同发射代次的跨线程task强边或等待责任归因；A10在LifecycleFactsSource::query_bounded借用源代际事实，A01公共接口；保持完整ID、task类型、生命周期和取消额度 |
| RP06.P03 | needs_evidence | 局部尝试/失败分型复用P02，不新增缓存优化配方 | 不能证明本帧消费新缓存、冗余生成、可安全缓存或收益；A10列current/completed/生成/交换/消费所需最小发射字段，A06核唯一生成work_ref，A05核失效/实际改点 |
| RP06.P04 | accepted | 仅局部离线处理/等待/显式注册及可观测失败事实，拒绝缺ID跨线程拼接 | 未取动态库正文，不归因其内部；ProcessOffline/Wait缺taskId时不形成完整任务链或物理呈现；A10借用LifecycleFactsSource与共同等待规则，实现已发射事实和缺边；A01同步typed refs/覆盖，不增加预算 |
| RP07.F01 | accepted | 复用现有buffer-release-facts/1与buffer-release-contract/1和同Fence窄重排 | 不能把Acquire当最后使用，不能绕过Fence/外部合同；一般所有权转移和真实收益未验证；A17去重至BR1；A10/A05沿已有resolver/source verifier，M02独立补强连续性，不拷贝另一套规则 |
| RP07.M02 | accepted | 针对可定位同host queue/sequence的转移反例增加保守连续性门禁 | 失败尝试不证明成功；无queue的裸Attach/Detach不能全局抹除队列或声称已证实现场bug；A10先实际native原始输入复现合法Acquire→detach→attach→Release，再扩BufferDependencyIndex；A05对齐动作准入，A00核契约修订 |
| RP07.C03 | accepted | 仅给buffer_release配方增加证据充分的纯OH准入，不整体扩大平台支持 | 必须先证明真实harmony范围产出同代次事实，不能仅改白名单或将其他AOSP配方放入OH；A10/A05按配方细化平台准入并同步契约，原始OH正反/缺证/正常样例实际native执行；M02连续性不可被绕过 |
| RP07.E04 | needs_evidence | 作为精确采集/正确性/实测协议保留，复用BR1字段而非新产品 | 无授权设备/业务合同，不准ready/已实施/收益已验证；不要求真实样本才让其他研究开发前进；A10/A05核最小外部效果合同，A16设计独立正反例；真实正向/收益交用户，若需新增私密输入由A00确认 |
| RP08.P01 | accepted | 复用ContentPathIndex已有局部guest/NativeWindow桥并保留逐Buffer呈现未知 | 不把商业私有copy链、提交批次或时间回退当物理呈现；最近Flush失败重入另列反例；A17去重现有ContentPathIndex，A10/RP07共同核RP08.U-flush-generation，不重做guest解析 |
| RP08.P02 | accepted | 先接同source/process/runtime内完整Flutter recorder帧号的UI↔Raster局部工作，保留一对多attempt | 完整支持域待构建映射；无view/runtime身份只保留歧义，不拼RS vsync或窗口，不宣称目标可见；A10在ContentPathIndex借用事实增加窄typed索引，A01接口；uint64精确保留并验证2^53+1/I64边界，不依赖JS数字；先真实native局部正反例 |
| RP08.P03 | needs_evidence | 局部mount/参数和缺桥拒配可作为独立成熟子集，不构造跨宿主帧匹配 | 未有revision/tag→ArkUI实际消费桥，不能声称RNOH帧全链可用或JS导致慢帧；A10先分离局部stage adapter与full bridge；保留显式宏/实例覆盖，最小revision/node消费发射需求交构建提供方，不自动改上游 |
| RP08.P04 | needs_evidence | 局部Web内容/输出域和Surface/Texture消费者分类可先实施；完整链保持未决 | 缺聚合输出→window/queue及Texture记录→事务桥，unknown模式不默认Surface；不能声称全Web支持或目标呈现；A10分两类mode局部适配并保留各ID命名域/原始事件；补强实例/FrameSink/输出桥，A01核声明，A17按实际支持域登记 |

### 独立证据与实际检查

- 50条来源引用中49条正文独立复算Git blob与SHA256一致；94处提案证据中92处原文区间可独立读取，已提供的精确摘录未发现不匹配。正文读到不等于全部分支或设备验证。
- 唯一未读回：HiTrace `0f54bbf905b0cb7323577d281f015d65e0a91487`，`interfaces/native/innerkits/src/hitrace_meter.cpp`，blob `00bd11bb3d2835820cf709daa035bfa72047a6a7`。15秒有界Git读取超时，停止重扫大pack；不沿此缺口扩展事件协议。
- Chromium display正文由显式commit的Git show读回，与作者blob/SHA256一致。其余固定commit绑定引用既有公开源码取得收据，独立重算正文身份；不声称重新认证全部Git树或网络。
- 生产消费者按工作区字节核对，无用HEAD冒充当前源码。R00索引滚动登记摘要变化单列，不覆盖作者历史记录。详见JSON current_consumer_verification。
- 实际产品调用核对：`unit_scopes`→`ContentPathIndex::reverse_fence`；`append_buffer_dependencies`→`BufferDependencyIndex::investigate/release_facts`→advisor→`OptimizationEvidence::resolve_checked`→`prepare_buffer_release_change`/源码核验；`EvidencePacket::public_explanations`→公共Running阶段规则。只读调用核对，不是本轮native执行通过。
- 当前纯OH在advisor平台门禁前被排除，故C03是显式局部业务增量，不能靠扩大总白名单假装实现。M02是静态安全反例待原生重放，未声称已复现真实故障。
- 未编译、未执行产品/设备/4000份验收，不修改产品、作者文件或冻结基线；测试清单是后续实施验收条件。

### 交接及去重

A17按稳定proposal_key和版本/缺条件登记；accepted只接本表可放行子集，needs_evidence不标失败且不阻塞已成熟事实。A10拥有OH/框架事实计算；A05拥有配方/动作准入；A06消费跨帧work refs；A01独占公共声明/注册，A02只装配保存，A00对齐U-WORK/连续性/支持域契约。

已有public stage、事务选择、BR1与guest桥直接复用。新增框架不能把通用NativeWindow能力当作Flutter/RN/Web实例支持。H1发射缺口、dirty有效输入、UiFirst缓存代次与结果、RN实际宿主消费、Web聚合输出及真实目标呈现仍未知；完整ID应跨持久化/JSON/浏览器精确保留，不能假定IdentityInteger通吃所有通道。P4及外围B/T/X/Z不作前置或扩展。

机器收据：`outputs/sprint-20261018-rg2/auto-review/author-snapshots.json`、`source-body-checks.json`、`verified-evidence-ranges.json`、`consumer-checks.json`、`first-phase-frozen.json`。这些是验证收据，不是第二进度台账。
