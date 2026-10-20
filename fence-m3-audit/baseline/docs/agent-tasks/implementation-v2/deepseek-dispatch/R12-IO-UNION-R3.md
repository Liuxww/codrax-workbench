# R12-IO-UNION-R3：仅收紧新增并集量的类型与状态准入

同原DeepSeek作者继续原模块，只服务丢帧和启动，不新增研究/页面/预算框架。
先读AGENTS、原R2任务书和新独审。只写
`outputs/external-cooperation/R12-IO-UNION/rev3/` 及
`docs/agent-tasks/sprint-20261018/A10-R12-IO-UNION-R3-handoff.md`。
原封版、独审、正式源、RS2、台账和冻结基线只读；公共文件只交精确delta给唯一A01。

## 固定输入

- R2作者delivery `5d11ca9a19be96d2b43bfd177caaa876104b2ae4a17f152ac546d265bbfb15a7`。
- 新独审 `G02-R12-IO-UNION-R2-REVIEW/delivery.json`：
  `4a5d5b411b93b009012cf61e90ec5993fbc64086a2af77ac2e0be2177583ca7f`；
  handoff `23e8f7957b1cc230458d025722ef6f51d917099ba0c01a917cedb98799c8624b`。
- root接收收据 `io-r2-independent-fixed-intake.json`：
  `591d08bfcc217c285b93cee13955ec9c01bc4e7c3e57c3ab3421e028669f9b79`。

## 仅修 IO-R02

真实 producer→module→consumer 独验发现6个反例仍输出新增精确delta=5且complete=true：
version为double(1.0)、malformed计数为double(0.0)、complete为字符串"false"/int1/double1.0、
status为未知字符串。旧delta=10保持，不能通过改变旧gate连带纠正旧字段。

新增union量独立检查实际Value类型：version和必要计数须为合法整数域，complete须显式bool true，
状态须属于实际生产合同中已证明完整的合法集合。不要用宽松integer转换、truthy、
“排除几个坏字符串”的否定表证明完整。null/缺失/非法类型/未知状态保持不充分或不可比，
不给新增精确差值，保留已观测下界。只改新增量窄gate，不改共享int_at/truthy或旧8字段规则。

R2已通过的原19项、原8反例、28组旧字段、原请求只记一次、半开并集、缺归属降级、
预取消/未授权零分配和释放证据保留，不重复重写模块。

## 宿主接口仍未核准

R2的真实生产scratch尚无填充，私有IoOccupancyScratch.bytes/ControlView字段存在不等于已授权。
不得给默认正额度、从JSON/物理内存/静态cap或U02已占许可造授权。
本次窄返修不重复另造宿主方案：复用已提交的精确提案，A00/A01负责组合授权核准；
未获准的字段不能自行写入公共正式头。该缺口及完整CABI/保存恢复/报告继续needs_evidence，
不能把这次类型修复通过称为新增量已在生产启用。

## 实际检查与交付

新后像实际O3/Werror执行真实consumer，回放原6反例及合法完整/partial/已知0/缺失/旧文档，
旧8字段与原delta逐字段不变。必要同输入成本，避免为一处gate重复完整旧编译矩阵；
若复用旧正确对象须绑定全部source/header/compiler，新的被改TU仍须实际编译运行。
冻结探针、旧失败和预期不改，补丁含准确前后SHA及实际消费位置。

封版列逐文件SHA、真实命令、通过/失败/未跑和剩余owner，最后handoff及双SHA停写。
不整库构建、替换默认库、重启/部署或打开报告；产品真实链路待唯一集成负责人统一验收。
