# RS2接口冻结与模块交接

2026-10-18，Agent 4。开发接口版本`rs2-resource-interfaces/1`，不是事实/缓存/ABI版本。
本轮只拆分已有实现，保留方案知识版本`optimization-knowledge/4-resource-solutions`、
三个已有/1合同、旧recipe路由顺序、未知理由、原首根因和统计；没有新增业务规则。

## 可以开始编辑的文件

| 专项 | 已存在的起始文件 | 当前行为 |
| --- | --- | --- |
| Agent 1 | [unit_list_solution.h](../../../native/unit_list_solution.h)、[实现](../../../native/unit_list_solution.cpp) | 原list_change和列表特有Running并集 |
| Agent 2 | [unit_io_solution.h](../../../native/unit_io_solution.h)、[实现](../../../native/unit_io_solution.cpp) | 原io_change及同线程文件身份查找 |
| Agent 3 | [unit_image_solution.h](../../../native/unit_image_solution.h)、[实现](../../../native/unit_image_solution.cpp) | 原image_change采样算法 |

**三个专项模块的编辑权现已交给Agent 1/2/3。** Agent 4不再修改这些文件，后续有
集成问题先交给对应所有人，明确交还后才修改。不要重新创建/覆盖起始文件，应在当前
内容上增量实现。各Agent自己的research、handoff和测试按共同契约创建。

公共文件由Agent 4维护：

- [unit_resource_solution.h/.cpp](../../../native/unit_resource_solution.cpp)：保持旧入口，
  按rv_incremental、image_target_size、io_access路由到三个策略，没有第二份策略代码。
- [unit_resource_solution_support.h](../../../native/unit_resource_solution_support.h)：只含窄的
  共用纯函数/借用视图，header-only inline，不持有可变全局状态，不读文件/查Trace/判根因。
- OptimizationEvidence继续负责最终来源、生命周期、构建、实际源码字节/行号核验。
  专项的ready=true不能绕过它。
- build_native.py已列入三个新.cpp，生产调用为：既有advisor → OptimizationEvidence →
  prepare_resource_change → 专项 → 共用源码验证。没有新增Python中间事实或计算。

## 冻结签名与参数

```cpp
namespace perfsage::unit {
SolutionEvidence prepare_list_change(const Value& finding, I tid,
                                    const Value& context, const ControlView&);
SolutionEvidence prepare_io_change(const Value& finding, I tid,
                                  const Value& context, const ControlView&);
SolutionEvidence prepare_image_change(const Value& finding, I tid,
                                     const Value& context, const ControlView&);
SolutionEvidence prepare_resource_change(const std::string& recipe,
    const Value& finding, I tid, const Value& context, const ControlView&);
}
```

- context始终为整个sources[].optimization_evidence；各模块在内部读取list_update、
  pread_reuse、bitmap_sampling。不能让调用方改成传子对象。
- finding和context均只读借用；调用期间有效。tid来自已准入诊断，不由策略重新选线程。
- SolutionEvidence沿用unit_optimization_evidence.h，不新增另一组根因ID、结果协议或C ABI。
  专项只填语义准备结果/change/refs，最终digest/location仍由共用验证器绑定。
- 调用入口先poll；取消抛出原runtime_error中断，不变成未知。缺少/不适用资料返回
  ready=false和具体reason，非法可选输入仍由共用校验器按现有约定保留未知。
- 不修改finding，不取得新查询/文件资源，不改变预算、范围或统计。新增事实需求交接
  原生查询接口，由Agent 4在已有预算内接线。

## 共用support接口

命名空间为`perfsage::unit::resource_solution_support`；专项可在自己的匿名命名空间中
使用其中函数，不在公共头全局using namespace。

| 函数 | 契约 |
| --- | --- |
| at、rows | 返回只读借用；缺字段为静态空值/空数组，不产生大型投影 |
| yes、ref、digest、word | 保留原bool、非空引用、64位小写hex、简单标识符检查；不代表业务授权 |
| poll | 原取消消息和异常类型；不能吞掉 |
| call | 精确tid/name/start/end匹配完整同步调用及调度覆盖；遍历既有帧/联合组件，歧义返回nullptr |
| locate | call的借用匹配实现；修改须交Agent 4，专项优先调用call |
| threshold | 复用conclusion_impact_threshold，保留既有10%向上取整口径 |
| failure、ready | 统一可选方案失败/候选装配；仅引用witness，未估计收益、不修改根因/统计 |

call返回的Value指针不能离开finding生命周期，不能保存到持久化结果、全局缓存或下一次
分析。hitrace_name返回string_view；需要跨表达式持有名称时保留原字符串或复制为string，
不能引用临时Value.text()的缓冲。

列表特有list_work留在Agent 1的匿名命名空间；文件身份判断留在Agent 2，采样计算留在
Agent 3。新共用能力须先证明真正被多个职责需要，再经集成负责人加入窄support接口。

## 变更与验证状态

开工前共享源码/hash与工作树状态保存在本机忽略目录
`outputs/rs2-bootstrap-20261018/before/`及`source-split-receipt.json`。快照来自当前
工作树，不是Git HEAD；原三个策略函数体按原文迁移，接线新增公开入口解包完整context。
该收据是移动溯源，不是编译或行为等价证明。

起始拆分阶段**尚未构建、未运行测试、未验证等价或性能**。遵循一次修改后集中验证：待三个专项
交付，由Agent 4统一构建实际生产原生路径、回归、旧库对照和成本验证。没有替换默认
DLL或部署服务。不要把当前模块就绪状态写成RS2已完成。

三份交付已收齐，统一生产接线和实际验收状态见[integration-results.md](integration-results.md)。
下列起始阶段未验证说明不代替最新结果，也不能据构建成功宣称全部能力完成。

如需修改冻结签名、字段语义、共用阈值或共享源码验证，请先写对应handoff，注明兼容
影响；集成负责人统一修改并更新本说明。专项新增独立/2合同不得静默改变既有/1行为。

## Agent 4独立增量：证据接入与共享源码核验

详见[evidence-intake.md](evidence-intake.md)。三个专项冻结签名、完整context语义和编辑权
不变。共享OptimizationEvidence增加可选optimization_evidence_asset/1读端，兼容直接
内联的optimization-evidence/1；SourceSnapshotVerifier统一源码字节/代码块核验。
Python仅冻结显式资料、保留源码并传紧凑引用，不推断业务事实或二级资格。
公开词法规则用于拒绝歧义，symbol仍是调用方声明，不宣称AST/设备验证。
新增生产装配及原生反例测试尚未运行，待三个专项交付后集中验收；此处不交出共享文件。
