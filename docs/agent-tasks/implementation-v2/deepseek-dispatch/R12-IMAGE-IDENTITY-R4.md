# R12-IMAGE-IDENTITY-R4：保存来源证明与最小宿主接线

只交原 DeepSeek 作者继续原图像身份模块，不新增研究、优化类型、页面或预算框架。
当前仍只服务丢帧和应用启动；保留 R3 已通过的关联冲突、阶段边、单次扫描和旧 L2 行为。

## 固定输入与文件边界

- R3 作者 `outputs/external-cooperation/R12-IMAGE-IDENTITY-R3/delivery.json`：
  `c957c19a7f52cdac20ab8148650ade0c87661f24cdc09807a295fe7688b78e87`。
- 新独审 `outputs/external-cooperation/G02-IMAGE-IDENTITY-R3-REVIEW/delivery.json`：
  `441715c39ed94038c6a0c155f8b038af9f8bddf27dd5467751d9d46e068c0284`。
- 独审 handoff `A16-IMAGE-IDENTITY-R3-review-handoff.md`：
  `6206967d1f53d2157c818ac973820cee5c19eb56495ce5daf8d601c50a788874`。

先读 AGENTS、原任务书、独审正文及 `trusted-producer-path.json`。
只写 `outputs/external-cooperation/R12-IMAGE-IDENTITY-R4/` 和
`docs/agent-tasks/sprint-20261018/A10-R12-IMAGE-IDENTITY-R4-handoff.md`。
R1–R3、独审、候选3、产品源码、台账、架构、RS2和冻结基线只读；公共修改交逐文件前后SHA和精确patch，
A01唯一合入。不得整文件覆盖其他模块在途接线。

## 两组剩余返修

1. **IMG3-R01 保存字段**：`missing_source`/`missing_nested_source` 已正确 partial，
   `source_proof_verified=false`，但保存 `source_complete=true` 仍来自名称文本形态位。
   严格分开 field_complete、本次关联所需来源链 source_complete、有效内容身份三轴；缺root/嵌套来源
   或必要关联边不能写肯定来源链。不是要求全Trace采集开关、不是图片内容相同证明。
   复用现有 ObservationEvidence 的 source/trace_sha/scope/incarnation 可信入口，
   不再造生命周期或把任意保存的同名诊断字段当授权。原ready/reason、proposalId、首因和计数不变。
2. **IMG3-R02/N01 最小真实宿主接线**：先交实际生产方/消费方、精确签名、调用阶段、
   现有真实 completed reservation 来源、授权身份和保持期给 A00/A01 对齐；可以逐项核准，
   不等整包封版才暴露公共接口。沿现有可选证据信封，由宿主预付后进入 bind/annotate，
   不挪用已占用的 U02 许可、不加额度、不另建预算系统。
   不再只交可任意复制的 `HostGrant{rows,bytes,admitted}` 或永远默认拒绝的孤立入口。
   许可绑定 unit/source/scope/observation，复制、错域和重复消费不得获得第二次授权；
   扫描前扣费，包括超界探测的准确计数；取消/首次构树分配失败应无部分字段且按约定回滚。
   结果树、引用副本和序列化文本的存活费用需要真实持有和释放，不能在函数返回前提前归还。

R3样本树驻留6208B、含JSON峰值8190B并未超过8192B，保留这个通过证据；
但8192不是任意输入的通用证明。32768B仅为索引栈成本，连同其他暂存一并如实计量，
不能以0堆分配当0成本。固定cap不等于真实剩余授权。

## 验证与交接

原66检查、24旧L2与R3已过F01证据保留，不无谓重写；实际新 O3/Werror 原生路径复验上述反例。
增加零许可、1行边界、异常后重试、跨源/重复token、两份摘要、文本销毁顺序及同输入局部成本。
冻结原探针及其失败不修改，必要的新合同检查另列。真实公开/保存/报告未跑分别写 needs_evidence，
不能以私有proposal程序、JSON往返或作者自测代替全链验收。

实现/接线须可实际执行，公共头/注册仍只交补丁；不构建产品整库、不替换默认库、不部署或开报告。
交 `delivery.json` 路径到小写SHA字典、输入/异常/版本/结果、真实命令、剩余责任人，
最后写 handoff 和 `writer-status.json` 双SHA停写。无跨会话工具时本文件供原作者读取，
不声称已经发送或对方已开工。
