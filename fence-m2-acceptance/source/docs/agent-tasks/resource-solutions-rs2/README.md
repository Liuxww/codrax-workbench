# RS2：列表、IO、图片协作任务

2026-10-18。拆分的是RS1之后的剩余工作，不重新开发已验收能力。三个专项并行，
一个集成负责人维护公共代码和最终验收。此目录是本轮协作依据；历史Agent任务不自动恢复。

**起始模块现已就绪**：Agent 4已完成拆分并交出三个专项模块编辑权。
开始实现前阅读[接口冻结与交接](interface-freeze.md)。当前仅完成接线修改，尚未构建/
回归；最终由Agent 4收齐专项交付后集中验证，不将RS1测试结果当RS2验收。

## 分工和发送顺序

| Agent | 任务文档 | 首要交付 | 独占实现 |
| --- | --- | --- | --- |
| 1 列表 | [任务](agent-1-list.md) | 解释全量/局部更新链，补结构与多区间变化及必要性证据 | native/unit_list_solution.h/.cpp；自己的测试/研究文档 |
| 2 IO | [任务](agent-2-io.md) | 先补真实访问事实，再做重复/相邻读取方案；不能从mm_file猜参数 | native/unit_io_solution.h/.cpp；原生IO事实与解析的指定文件 |
| 3 图片 | [任务](agent-3-image.md) | 补ImageDecoder和真实尺寸/变换/资源代次，研究安全复用 | native/unit_image_solution.h/.cpp；自己的测试/研究文档 |
| 4 集成 | [任务](agent-4-integration.md) | 公共接口、一级机制、证据接入、生产接线、去重、集中验证 | 公共C++决策/查询入口、Python输入接入、构建、UML和汇总文档 |

先将集成任务发给Agent 4，同时让Agent 1–3开始公开源码研究。Agent 4先完成无行为
变化的职责拆分和接口冻结；专项接口就绪后，Agent 1–3修改各自文件。不要让三人同时
改unit_resource_solution.cpp或unit_supplementary_explanations.cpp。

各任务文件已写成可直接执行的独立指令；可在对应对话中发送：

```text
项目：F:\Pythonproject\PerfSage
你是本轮RS2的Agent 1。阅读并完成
docs/agent-tasks/resource-solutions-rs2/agent-1-list.md，
遵循同目录contracts.md。不要启动其他Agent。
```

Agent 2/3/4分别替换编号和任务文件名。用户自行创建/分派对话，不需要内部脚本或
运行时LLM调度开发。不要把本目录任务变成PerfSage在线Agent工作流。

## 工作依据和现状

所有人先读AGENTS.md、architecture-v1的README/contracts/migration，再读
[RS1实施及剩余项](../../native-resource-solutions.md)、[BR1](../../native-buffer-release-solution.md)、
[共同接口与归属](contracts.md)。

RS1已经实现：同序唯一item的一段局部内容通知、严格不可变文件重复pread的局部复用、
BitmapFactory目标像素采样。二级还依赖真实外部语义与源码内容证据；普通Trace不自动具备。
当前RT上的列表/BitmapFactory合成工作只有generic function_load时不能晋升，这是真实缺口，
不是通过合同可绕过的限制。

基准是当前工作树，**不等同Git HEAD**。存在大量未提交修改、新增文件和其他工作。
每个Agent记录开工文件hash及已有修改，只做自己的增量；不能reset/checkout还原、覆盖
同名文件、重生成冻结输出或替换默认DLL。若自己的文件已经被占用，先交接归属，不覆盖。

## 优先级

1. P0：解释清楚真实点位发射条件、工作边界和责任线程；补缺失的原生事实。
2. P0：普通帧/Fence/启动共用机制；原首条根因、原统计、未知/预算/恢复语义不变。
3. P1：已有一级证据充分的候选推进到真实代码位置、可执行变换和验证条件。
4. P1：补齐外部事实的真实接入与身份冻结，不能仅写测试fixture手工塞合同。
5. P2：更宽的复用/批处理。身份或副作用尚不明时保留一级，写清具体缺口。

不要求本轮验证4000份吞吐，不授权部署。不得为了制造正向方案降低证据门槛或增加模板。

## 集成与验收节奏

- 专项交付新增/修改文件、公开源码定位、接口、一级与二级条件、反例、未完成事项。
- 涉及共享代码的必要修改写到自己的handoff，附精确函数、字段和理由，由Agent 4接线。
- 三个专项全部修改结束后，Agent 4集中构建/测试，不边改一小块边跑整套回归。
- 单个专项只交付源码不算整个任务完成；必须在生产实际原生调用链接通并通过集中验收。
- 不可得的设备事实/业务语义不能通过公开源码“补出来”；清单中单列，未知保持未知。

三份handoff已交齐；Agent 4的[统一集成与集中验收](integration-results.md)记录实际生产
接入、各次失败、兼容对照及未完成项。不能用专项局部通过或RS1结果替代本轮结果。

Agent 4已独立增加[显式证据接入与共享源码核验](evidence-intake.md)：生产输入冻结、
紧凑原生引用、缺资料保留一级、共享词法反例及待验收清单。该独立阶段原先未运行测试，
最新状态统一见上方集成记录。
