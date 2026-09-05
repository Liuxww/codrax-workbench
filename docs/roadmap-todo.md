# PerfSage 待办清单

更新日期：2026-09-05

实际执行、依赖关系、阶段门禁和内部小任务入口见[`execution-plan.md`](execution-plan.md)。不要把本文件整体交给内部Agent。

## 一、最终职责边界

- [x] OSS负责读取Trace、前置规则分析、确定性根因和预提取数据。
- [x] OSS输出未知原因时，由Codax Engineering调度Codrax分析规则未覆盖的问题。
- [x] Codrax负责未知单帧的灵活根因分析，只输出候选根因、证据和归因耗时。
- [x] Codax Engineering负责四部分流程编排、版本间相同含义帧匹配、版本间帧差异分析、Codrax结论后校验和最终帧结论裁决。
- [x] PerfSage只接收最终问题结论，负责解决方案生成，不重新发现或修改根因。
- [x] PerfSage允许按解决方案需要查询OSS确定性事实，但不得借此重新进行根因分析。
- [x] PerfSage允许按需检索源码，并基于真实源码输出代码级优化建议。
- [x] `root_cause_id`负责追溯，`perfsage_category`负责解决方案类别匹配。
- [x] `oss_fallback`只用于展示补位，不能驱动正式建议。

## 二、P0：Codax Engineering编排与最终结论契约

负责人：内部Codax Engineering项目 + 用户

- [ ] 明确OSS、Codrax、PerfSage的真实调用位置和失败隔离边界。
- [ ] 单版本OSS已知根因直接进入最终结论；OSS未知时才调度Codrax。
- [ ] Codrax原始输出与后校验输出分别保存，禁止相互覆盖。
- [ ] Codrax候选根因由Codax Engineering完成校验、剔除、修正和规则补充。
- [ ] 版本间相同含义帧匹配由Codax Engineering完成，并保存匹配原因和匹配状态。
- [ ] 两边均丢帧时，由Codax Engineering基于两侧OSS详细事实生成最大差异结论。
- [ ] 基线未丢帧且信息较少时，由Codax Engineering通过通用Trace查询接口定向补齐基线事实，再生成差异结论。
- [ ] 无匹配帧时，由Codax Engineering明确标记目标单帧结论，不伪造基线差异。
- [ ] Codax Engineering生成唯一的最终`perfsage_context`，PerfSage不直接拼接OSS和Codrax原始结果。
- [x] 正式根因来源只使用`rule_confirmed`和`codrax_validated`；`oss_fallback`使用独立展示字段。
- [ ] Codax Engineering负责`FrameReportService`调用、ReportData装配、PerfSage失败降级和最终HTML生成。

验收条件：同一帧的OSS原始结论、Codrax原始结论、后校验结论、版本差异结论和传给PerfSage的最终结论可分别追溯；只有最终结论能够驱动PerfSage建议。

## 三、P0：冻结内部输入契约

负责人：PerfSage外部实现 + 内部适配Agent

- [x] 一个目标丢帧对应DataFrame一行。
- [x] 一个帧只包含一个`perfsage_context`。
- [x] 最多三个根因放入同一个`root_causes[]`。
- [x] 使用`frame_key.trace_path_id + frame_key.function_name`形成唯一帧键。
- [x] 使用`frame_func_info`，不新增`trace_points`或`call_stack_functions`。
- [x] 使用单数字符串`main_thread_blocked_function`表示主线程被阻塞时执行的函数。
- [x] 使用`io_file`数组保存多个文件及次数。
- [x] 阻塞线程使用`cost`、调度状态时长、`priority`、`mean_supply`、`io_file`、`caller`和等待锁。
- [x] 不提供、不推测阻塞线程的`executing_function`。
- [ ] 内部Agent以真实`frame_func_info`结构校正示例中的嵌套字段；冲突时内网字段优先。
- [ ] 内部Agent输出最终“内网字段 → PerfSage字段 → 单位 → 空值语义”映射表。
- [ ] 使用真实脱敏帧验证三个根因、空根因、OSS补位、Codrax后校验四类输入。
- [x] 正式生产契约升级为`perfsage_context 2.0`，迁移期兼容读取1.0。
- [x] `perfsage_context`是PerfSage唯一事实源；平铺列只用于旧前端展示。
- [x] `comparison`区分完成、信息不足和不适用，并保存结构化基线帧键。
- [x] `oss_fallback`使用独立字段，不混入正式`root_causes[]`。
- [x] 核心结构严格校验，Trace上下文允许受控扩展。
- [x] PerfSage运行时校验2.0输入并输出精确JSON路径错误。

验收条件：输入能够通过`contracts/perfsage-context.schema.json`或内部兼容校验；缺失、零值、未提取不能混淆；旧平铺字段不得成为第二事实源。

## 四、P0：通用Trace事实查询接口

负责人：PerfSage外部实现；内部Agent实现OSS适配器

- [x] 定义`TraceContextProvider`协议。
- [x] 定义`TraceQuery`、`TraceQueryResult`和批量查询协议。
- [x] 定义`capabilities()`能力发现接口。
- [x] 支持查询状态：`available`、`empty`、`unsupported`、`not_extracted`、`error`。
- [ ] 定义通用实体：frame、process、thread、function、thread_state、io、lock、binder、event、counter、render_stage。
- [ ] 定义通用关系：executes、calls、blocks、waits_lock、owns_lock、binder_call、overlaps、belongs_to_stage。
- [x] 定义安全操作：filter、project、aggregate、group_by、sort、limit、traverse、overlap、compare。
- [x] 禁止在查询表达式中使用Python `eval()`或任意代码执行。
- [ ] 查询结果携带`fact_id`、来源、单位、提取器版本和帧范围。
- [ ] 实现单帧Snapshot缓存，同一Trace切片只解析一次。
- [ ] 实现跨帧`query_batch()`，避免逐帧重复初始化OSS。
- [x] 实现Mock Provider和协议测试。

内部适配：

- [ ] 使用`OssTraceAdapter`包装OSS现有Trace结果对象，不重写OSS底层解析。
- [ ] 将现有线程、函数调用树、调度状态、IO、锁和Binder结构映射到通用实体。
- [ ] 未支持的事实返回`unsupported/not_extracted`，不能返回空数组伪装为“确认没有”。
- [ ] 只有OSS Snapshot完全不存在某种底层事实时，才扩展OSS提取能力。

验收条件：新增一种解决方案查询组合时不需要修改OSS；只有新增底层事实类型时才允许修改OSS。

## 五、P0：解决方案知识库

负责人：PerfSage外部实现 + 内部性能专家

- [ ] 定义`SolutionKnowledgeCard` JSON Schema。
- [ ] 删除根因识别规则，知识卡只描述“已确认根因 → 如何解决”。
- [ ] 每张知识卡包含适用域、平台版本、类别、所需事实、查询模板、代码检索目标、建议分支、禁止建议、风险和验证方法。
- [ ] 建立`KnowledgeRegistry`，合并公开、通用和内部知识。
- [ ] 内部知识仅在显式声明`supersedes`时覆盖公开知识。
- [ ] 每条建议输出`knowledge_refs`和命中分支。
- [ ] 未命中知识时明确降级，不输出伪具体建议。
- [ ] 知识查询和规则执行完全本地化，不依赖LLM。

目录规划：

```text
knowledge/public/android16
knowledge/public/harmony
knowledge/builtin/common_performance
内部独立目录/internal/pending
内部独立目录/internal/verified
内部独立目录/internal/rejected
```

验收条件：给定同一根因和同一事实，能够稳定选择相同解决方案分支；知识匹配过程可追溯。

## 六、P0：Android 16解决方案知识

负责人：PerfSage外部实现

- [x] 从Android 16 AOSP和Android官方文档整理绘制主链路。
- [x] 覆盖VSync、Choreographer、input、animation、traversal、measure、layout、draw。
- [x] 覆盖DisplayList、ThreadedRenderer、RenderThread、HWUI和Shader准备。
- [x] 覆盖Android侧dequeueBuffer、queueBuffer、BufferQueue背压和提交边界。
- [x] 为每个阶段定义合法改法、禁止改法、风险、所需事实和代码检索目标。
- [x] 固化IO、锁竞争、同步Binder、等待、优先级反转和CPU供给不足方案。
- [x] 固化GC、JIT、类加载、Shader编译、GPU长任务和阶段高负载方案。
- [x] 固化内存分配、直接回收、缺页、系统回收CPU竞争、缓存工作集和GPU/buffer内存风险。
- [x] 缓存类建议必须包含容量边界、生命周期、失效、一致性和内存压力处理。
- [x] 所有版本相关知识绑定`android_version=16`，不得静默混用旧版本实现。

逐项固化进度：

- [x] `priority_inversion`专家决策树1.1：建模为`sleep_blocking`的Runnable特例；根治等待优先、调度缓解其次，并包含Binder继承、锁所有者、跷跷板风险和禁止项。
- [x] `synchronous_binder`专家决策树1.0：建模为`sleep_blocking`的Binder线程集合特例，完整保留逐线程事实，按集合状态分流且禁止重复计量。
- [x] 锁相关类别路由1.0：规则锁阻塞保留`sleep_blocking`，Codrax校验锁结论使用`lock_contention`；D状态只选择方案分支，不负责重新分类。
- [x] `io_blocking`专家决策树1.0：IO状态最长且强制提供全部文件及次数，按Top1语义选择改法，缺文件直接契约失败。
- [x] D状态`caller`语义1.0：强制传递持锁线程内核函数，并以可扩展目录识别内存映射/缺页、页缓存、回收、文件系统与Binder驱动方向。
- [x] `cpu_scheduling_delay`专家决策树1.0：Runnable与Running供给严格分离，按当前帧Top5整机负载分流到内存回收、Shader/运行时编译、Binder和通用并发治理。
- [x] `sleep_blocking`专家决策树1.1：区分消息队列正常空闲、固定sleep、Future/Condition、同步Binder、锁/D/IO以及下游Runnable/Running/Sleep；支持无害化拒绝错误优化。
- [x] `shader_compilation`专家决策树1.0：区分构建期SPIR-V、有限场景预热、已识别变体和上下文不足；强制容量、兼容键、失效、取消及运行时回退。
- [x] `gc_long_pause`专家决策树1.0：按显式GC、挂起延迟、分配失败、Young、Full/压缩、收集器转换和HeapTaskDaemon并发CPU分流；禁止万能对象池、扩堆、手动GC和压制回收线程。
- [x] `jit_compilation`专家决策树1.0：区分Profile交付失败、应用启动/交互CUJ、JIT code cache压力和system_server/boot classpath；分离Baseline Profile、Startup Profile与系统dexpreopt职责。
- [x] `compute_supply_shortage`专家决策树1.0：只解释Running供给，目标/基线决定恢复或拒绝调参；应用周期工作使用ADPF Hint，平台任务使用可恢复task profile。
- [x] `phase_high_load`专家决策树1.0：以叶子phase_name覆盖完整UI、RenderThread、BufferQueue、GPU Fence和系统合成阶段，不强求更深函数。
- [x] `gpu_long_task`专家决策树1.0：按Fence、BufferQueue、系统合成、资源上传、填充率和Shader执行分流，未知责任时安全降级。
- [x] 12个统一类别全部具有Android 16专用知识卡、专家分支或受控父类机制，并拥有正例、反例和边界测试。

验收条件：现有统一问题类别均至少有一张Android 16解决方案知识卡，并拥有正例、反例和边界测试。

## 七、P1：HarmonyOS与卓易通边界知识

负责人：PerfSage外部公开知识 + 内部专家补充

- [ ] 从HarmonyOS官方资料整理公开的调度、QoS、内存、统一渲染、RenderService和GPU机制。
- [ ] 建立Android、卓易通桥接层、HarmonyOS宿主三个分析域。
- [ ] 内部补充宿主线程/进程名、机制含义和Trace事实映射。
- [ ] 内部补充Android线程调度属性与宿主供给机制的真实边界。
- [ ] 内部补充buffer桥接、窗口、输入、合成和生命周期边界。
- [ ] 仅有宿主侧竞争证据时禁止生成Android代码修改。
- [ ] 无内部事实支撑时只输出公开机制级判断，不编造卓易通实现。

验收条件：所有跨域建议标记`primary_domain`、`contributing_domain`和`code_change_allowed`。

## 八、P0：源码检索与代码级建议

负责人：PerfSage外部实现 + 内部代码仓适配

- [x] SQLite增量符号索引。
- [x] 默认排除测试、benchmark、sample、demo、fuzz、mock、out和prebuilts。
- [x] 从根因证据和`frame_func_info`提取源码锚点。
- [x] 有界读取局部源码并生成稳定`source_id`。
- [x] 支持一层调用扩展和常见阻塞API识别。
- [x] 输出结构化`code_changes`并由程序回填真实文件和行号。
- [x] 模型虚构source_id或目标符号时拒绝输出。
- [ ] 提升同名函数消歧：包路径、线程、调用树和父源码位置联合排序。
- [ ] 支持Java/Kotlin类型关系和有限调用图。
- [ ] 支持JNI/Native跨层锚点关联。
- [ ] 支持Binder接口到服务实现的有限映射。
- [ ] 为无权限源码输出明确边界，不虚构位置。
- [ ] 输出“当前行为 → 修改行为 → 缩短关键路径原因 → 前置条件 → 风险”。

验收条件：真实测试集中源码入口Top 1/Top 3准确率达到内部约定门槛；代码级建议必须绑定真实源码，否则降级为机制级建议。

## 九、P0：确定性解决方案生成

负责人：PerfSage外部实现

- [x] 每个正式根因帧输出一条帧级建议。
- [x] 模型失败时输出确定性兜底建议。
- [x] 预计优化时长由程序根据归因耗时和恢复区间计算。
- [x] 相同建议自帧向原子操作、用例、应用和版本层归并。
- [x] 建议按实际影响帧数排序。
- [ ] 将现有Python类别分支迁移到版本化解决方案知识卡。
- [ ] 根据知识卡的`solution_required_facts`生成TraceQuery。
- [ ] 根据TraceQueryResult选择条件式解决方案分支。
- [ ] 信息不足时输出成立条件和缺失事实，不重新分析根因。
- [ ] 增加跨建议冲突检查：缓存与内存压力、提优与跷跷板、异步与一致性。
- [ ] 增加整机资源平衡说明，但无数据时不得给精确参数。
- [x] 每帧只选择Top1主根因生成一条建议，第2、3根因只用于约束和同动作支撑。
- [x] 同一帧不同建议收益不相加；相同建议跨帧才允许累计。
- [x] 使用结构化`solution_fingerprint`归并，不比较模型措辞。
- [x] 输出可靠状态、具体程度、资源影响和冲突标签。
- [x] `oss_fallback`只生成不聚合、不计收益的参考建议。

验收条件：模型完全不可用时，已有知识覆盖的问题仍能完成逐帧建议、源码定位、风险和收益输出。

## 十、P1：LLM使用边界与性能

负责人：PerfSage外部实现 + 内部模型适配

- [x] 模型输出空、非法或校验失败时确定性降级。
- [x] 限制模型只精炼有限高影响帧。
- [ ] 默认逐帧0次PerfSage LLM调用。
- [ ] 已由Codrax分析的根因不再发送Trace上下文让PerfSage重复分析。
- [ ] 仅在复杂源码语义、多合法改法选择或版本总结时使用PerfSage LLM。
- [ ] 整个版本合并成最多一次可选PerfSage LLM调用。
- [ ] 增加模型超时、熔断、缓存和调用预算。
- [ ] 相同输入指纹复用模型结果。
- [ ] LLM不能重新计算指标、修改根因或自动批准知识。

验收条件：关闭PerfSage LLM后报告仍完整；启用时不改变确定性事实和收益计算。

## 十一、P1：知识补充渠道

负责人：PerfSage外部实现；内部专家使用

- [ ] 提供内部Markdown知识模板。
- [ ] 实现`ingest-knowledge`，将模板转换为`pending`知识卡。
- [ ] 实现内部长文批量提炼，输出只能进入`pending`。
- [ ] 实现`validate-knowledge` Schema和逻辑校验。
- [ ] 实现`test-knowledge`历史样例回放。
- [ ] 实现`approve-knowledge`人工审核和审计记录。
- [ ] 实现未知方案问题导出，不包含完整Trace和源码。
- [ ] 禁止内部知识被复制到外部PerfSage仓库或公网模型。

验收条件：新增已有事实组合的解决方案知识不需要修改OSS或PerfSage Python代码。

## 十二、P1：持续进化闭环

负责人：PerfSage外部实现 + 内部项目

- [x] 为建议生成稳定`solution_fingerprint`。
- [ ] 记录`accepted/rejected/needs_detail/implemented`反馈。
- [ ] 记录拒绝原因、实施说明和仿真/实际收益。
- [ ] 区分“建议未实施重复出现”和“实施无效后错误重复”。
- [ ] 已实施有效案例进入内部案例库候选。
- [ ] 已实施无效案例触发知识修正候选。
- [ ] 聚类未知、通用建议、源码未命中和人工拒绝案例。
- [ ] LLM只允许提出`pending knowledge patch`，不能自动进入生产。
- [ ] 所有知识升级执行固定评测集回放和回归门禁。
- [ ] 知识、规则、案例和提取器均记录版本。

长期指标：

- [ ] 确定性建议覆盖率。
- [ ] Codrax调用比例。
- [ ] 源码Top 1/Top 3定位准确率。
- [ ] 建议人工接受率和需要细化比例。
- [ ] 实施建议有效率。
- [ ] 收益估算误差。
- [ ] 无原因重复建议率。
- [ ] 单版本总分析时间和PerfSage LLM调用次数。

## 十三、P0：内部端到端适配验收

负责人：内部Agent + 用户

- [ ] PerfSage与内部主工程平级放置，内部不复制维护第二份源码或模板。
- [ ] 在Codrax后校验完成后调用PerfSage。
- [ ] 内部Qwen配置不得指向公网。
- [ ] `FrameReportService.generate`现有调用保持兼容。
- [ ] PerfSage失败不影响原ReportData和离线HTML生成。
- [ ] 每个正式根因帧在分析结论下方显示一条轻量优化建议。
- [ ] 上层建议从帧级结果自底向上归并，不由模型扩大scope。
- [ ] `code_changes`、`knowledge_refs`、Trace事实引用和降级原因保留在ReportData。
- [ ] 选择至少20条真实脱敏问题建立首批内部评测集。
- [ ] 覆盖OSS规则根因、Codrax根因、源码命中、源码无权限、模型超时和版本对比。
- [ ] 保留一部分从未参与调试的样例作为最终评测集。
- [ ] 生成`analysis_manifest`，关联日志、缓存、知识、模板、代码索引和报告。
- [ ] 实现逐阶段事件日志，敏感正文只进入受控审计数据。
- [ ] 建立约20帧开发集和约10帧隔离保留集。
- [ ] 内部模式禁止公网出口；外部验证模式执行发送前敏感扫描并失败关闭。

验收条件：内部全流程可重复运行；日志能够定位数据、知识、源码、模型和前端阶段；无日志泄露内部源码、Trace或密钥。

## 十四、暂不实施

- [ ] 自动修改业务或系统源码。
- [ ] 自动应用补丁、编译、刷机或提交代码。
- [ ] 依赖真机自动验证收益。
- [ ] 自动调整精确线程优先级、绑核、缓存容量或线程数。
- [ ] 让PerfSage替代OSS/Codrax重新分析根因。
- [ ] 让LLM自动修改生产知识库。
- [ ] 在离线HTML中增加实时对话。

## 十五、推荐实施顺序

1. 冻结Codax Engineering四方编排和最终结论契约。
2. 完成P0输入契约和内部真实字段映射。
3. 实现`TraceContextProvider`协议、Mock Provider和OSS适配器。
4. 定义解决方案知识卡与`KnowledgeRegistry`。
5. 建立Android 16首批解决方案知识。
6. 将确定性建议迁移到知识卡和通用Trace查询。
7. 完成源码检索消歧和代码级建议闭环。
8. 用20条以上内部真实问题校准。
9. 再建设HarmonyOS/卓易通内部知识和持续进化闭环。
