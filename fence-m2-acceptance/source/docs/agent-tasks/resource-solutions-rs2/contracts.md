# RS2共同接口、文件归属和验收边界

状态：Agent 4已完成起始模块拆分，接口按[冻结说明](interface-freeze.md)冻结为
`rs2-resource-interfaces/1`。三个专项文件编辑权已交出，可并行实现；构建/行为验证
等待专项交付后集中执行，本状态不等于已验证等价。

## 不变量

一级是基于Trace及对应版本源码解释机制，二级是提出真实可修改对象、正确性条件和
验证方案。二级不得反向制造一级根因。调用耗时、同名、外部approved=true、源码存在
发射点均不是充分因果证据。未知/缺证据不是正常、已排除或真实反证。

保留原第一根因名称、顺序、统计和测量口径。新的一级机制只在证据充分时追加；旧有
解释不能静默重写。所有路径复用现有canonical root_cause_id、角色、优先级和合并规则；
不为列表、IO、图片、RT或Fence分别建立根因注册表。

时间为整数ns、半开区间；文件偏移与队列/Buffer/线程代次不通过double损失精度。
实际字节、CPU、IO状态、依赖等待、文件分摊估计必须分别标注，不能相加制造影响或收益。
窗口/帧前/联合线程范围复用现有选择，不能为方案另扩范围或绕过预算、取消、恢复。

Python仅负责输入接入、预算/调度、受控元数据读取、持久化与报告，不重建中间Trace事实，
不在Python判根因、计算diff、IO范围、采样或准入，不新增默认静默回退/运行时LLM。

## 方案模块接口

沿用native/unit_optimization_evidence.h的SolutionEvidence，不另造结论/修复协议。
由集成负责人将现有unit_resource_solution.cpp的三个策略按职责移动，旧入口委托：

```cpp
namespace perfsage::unit {
SolutionEvidence prepare_list_change(const Value& finding, I tid,
                                    const Value& context, const ControlView&);
SolutionEvidence prepare_io_change(const Value& finding, I tid,
                                  const Value& context, const ControlView&);
SolutionEvidence prepare_image_change(const Value& finding, I tid,
                                     const Value& context, const ControlView&);
// prepare_resource_change的既有签名保留，只负责既有recipe路由。
}
```

context为整个`sources[].optimization_evidence`，不是某个专项子对象；每个模块读取自己
的已版本化合同。不得偷偷改变已有/1字段语义；扩展采用明确新版本并保留/1兼容行为。
tid由既有原生机制准入提供，不由专项自行选择“最像”的线程。只消费已有有界finding事实。

生产输入也可冻结为optimization_evidence_asset，由OptimizationEvidence按需读取并
核验后提供同一完整context；这不改变上述策略签名或交给专项元数据文件读写职责。
Agent 4公共接入、共享源码核验和待验收边界见[evidence-intake.md](evidence-intake.md)。

返回ready=false及具体reason表示尚不能给二级；取消仍中断，不吞成普通未知。返回
ready=true仅表示专项语义和变换准备好，**不绕过OptimizationEvidence最后的来源/线程/
构建/真实源码内容核验**。最终方案仍人工审阅，不自动执行或虚称已改善。

真实源码读取、路径/哈希/行号/源码块校验、缓存及source_id歧义处理只由
OptimizationEvidence维护。若新改法超出现有源码块支持，专项交接所需前后代码和验证
规则，集成负责人扩展共用验证器；不要在专项另写通用文件读取器或仅凭字符串合同晋升。

已有借用调用匹配、完整性、公共贡献门槛和方案装配等窄辅助函数已提取至
`native/unit_resource_solution_support.h`；三个模块共用，避免复制规则和悬空string_view。
列表特有的bind/create Running并集留在列表模块，其他专项不依赖列表策略。
它不得变成包含解析/查询/决策/IO的服务容器。

## 原生事实接口

Agent 2先研究真实输入能发射/解码哪些IO事实；优先扩展已有Store/IoSourceIndex，不能
每帧扫描原Trace或复制整份事实。精确接口和schema在其handoff中给出，由集成负责人
确认并接入已有受预算查询，不能凭空预定原始输入没有的字段。

每条访问事实必须区分：来源/时钟、线程/进程生命周期、操作类型、开始/结束完整性、
文件路径或dev/ino、fd及其打开代次、偏移、请求/实际字节、结果/错误。只输出已观测字段，
缺失字段为未知。mm_file的页缓存ofs不是pread参数，fd/ino重用不能当同一内容代次。
没有路径仍保留dev/ino；没有精确访问也保留原IO根因。无需接通Trace Streamer缺失的
文件IO路径，不新增全文旁路解析来伪装能力。

原生事实持久化变化由Agent 2提出版本/兼容/缓存影响，由Agent 4统一裁决接入；不能
改格式却沿用旧缓存身份，也不能无理由升级全部缓存。禁止大型JSON中间事实投影。

## 文件独占表

| 文件/范围 | 所有人 | 其他Agent操作 |
| --- | --- | --- |
| unit_list_solution.h/.cpp；test_native_list_solution_rs2* | Agent 1 | 只读 |
| unit_io_solution.h/.cpp；fact_store.h/.cpp、sys_decoder.cpp、event_decode_registry.h、analysis_evidence.h/.cpp中的IO事实增量；test_native_io_solution_rs2* | Agent 2 | 只读；非IO改动不在授权范围 |
| unit_image_solution.h/.cpp；test_native_image_solution_rs2* | Agent 3 | 只读 |
| unit_resource_solution.cpp/.h、unit_resource_solution_support.h、unit_optimization_evidence.*、unit_optimization_advisor.*、unit_optimization_knowledge.* | Agent 4 | 专项写handoff建议 |
| unit_investigation.*、unit_sources.*、unit_supplementary_explanations.*、unit_frame_explanations.*、decision_projection.cpp、analysis_session.cpp及共享输入/报告/构建入口 | Agent 4 | 专项写handoff建议，不并发编辑 |
| architecture-v1文档/UML、native-resource-solutions.md、外部迭代/维护记录、集成测试和既有冻结测试 | Agent 4 | 专项写独立研究/新测试，不能改冻结预期 |
| 本目录research-N.md、handoff-N.md | 对应专项 | 不覆盖别人的文件 |

Agent 4职责拆分产生三个专项起始文件后须明确交出编辑权，之后不得与专项同时改。
已有未提交修改仍属于原工作者，不因表中归属就获得覆盖权。职责外的需求可研究，
写清补丁切点交给所有人，不私自跨文件修改。

## 集中门禁

生产C++构建及实际ABI；普通帧/Fence/启动；主线程/RT/帧前；正例/缺失/反例；
预算/取消/恢复/持久化；同一输入与旧库对照；根因去重及原统计；报告重放；局部成本。
已有原始结果必须逐字段对照，不能只比top1文字或去掉未知/预算差异。

新增机制导致的追加项须明确列出，严格保留旧项内容/顺序和原统计；不得重生成冻结基线。
源码引用固定commit、文件、符号、点位发射位置/条件及适用版本；公开可证与设备待证
分开。真实Trace只在允许的本机输入上只读验证，不提交仓库。
