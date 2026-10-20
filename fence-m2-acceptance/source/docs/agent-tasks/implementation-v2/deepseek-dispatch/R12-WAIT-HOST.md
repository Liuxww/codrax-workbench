# R12-WAIT-HOST：把已审等待链接入真实原生预算与结果链路

这是业务实现包。模块内部设计与实现由 DeepSeek 完成；领航负责边界、接口核准、集成和独立验收。
先完整读取本目录 README、AGENTS、priority-and-depth、架构契约、原 ledger 的 R12/U02/I01。
只服务丢帧与应用启动。复用已交 R12-WAIT rev2，不重做研究，不恢复操作响应慢。

## 固定输入、现状与写边界

- `outputs/external-cooperation/R12-WAIT/rev2/delivery.json` SHA
  `7b47126483dabd111d21447b078ea3141bdc2d1800bffaf0af13ceac7a1b62d6`。
- 独审 `outputs/sprint-20261018-a16/wait-rev2-review/delivery.json` SHA
  `058dcbb148acb86974853636848e38038d922f60ab39d9261fc821300d4151fd`。
  已审通过的仅是暂存实现与无真实 host 时拒绝，不能声称生产已启用。
- 当前真实公共接缝 `native/unit_work_evidence_budget.h` SHA
  `f5076c6e2f8884fc7517740f55e2174ad55ddde7d490e7d318c0ae1ce78de2af`；
  `native/analysis_unit.cpp` SHA
  `67d9a54e35463686bb26594886f4c9882104197aed05649f0117bb05f41cf84f`。
  核对 `append_completed_render_ui_rt`、`reduce_receipts(..., completed_reservation)` 的实际生产与生命周期。
  输入先复制并固定；正式候选正在构建，不跟随其他会话漂移后像。

独占输出 `outputs/external-cooperation/R12-WAIT-HOST/`，独占交接
`docs/agent-tasks/sprint-20261018/A10-R12-WAIT-HOST-handoff.md`。
独占新增模块镜像 `native/unit_render_wait_host.cpp/.h` 与独占测试。
原 rev2 文件、正式源码、公共头/注册、RS2、ledger、架构及其他 handoff 均只读。
对 rev2 和公共调用点只交精确 patch、前后 SHA；唯一铸核 A01 合入。

## 必须交付的真实业务

1. 实现 rev2 已有 `RenderWaitChainHostBudget` 的真实生产适配：
   `try_reserve(Cost, Grant)`、`retain(Grant)`、`release(Grant)`。
   沿用 `RenderWaitChainBudget` 及 `render_wait_chain_context`，不另建同名预算系统。
   成本必须覆盖真实编译器布局、字符串、局部临时及所有保留副本；无余额或无可信账本时拒绝。
   禁止保存 JSON/请求参数授予预算，禁止固定常量冒充实测成本、零前占用或挪用旧 U02 授权。
2. 模块作者设计并说明真实 host 的生命周期、异常回滚、保留与销毁边界；
   输出树仍被持有时不得提前释放 token。越界/整数溢出拒绝，取消不留下半成品。
   先完成原有消费者，再以真实剩余额度执行新增解释，旧输出和原预算语义保持。
3. 接上已有实际调查记录的等待链生产与消费：有合法所有者/依赖证据才能解释等待谁、
   哪段工作承担责任。缺边/代次/覆盖保留 unknown，不从相邻时间或同名函数制造因果。
   不擅自增加查询范围；新增解释继续走现有帧长 10% 门槛与去重，不覆盖原首根因。
4. 交 unit 执行 → 保存收据 → global reduction → 保存/恢复的精确接线。
   unit 局部引用不得伪装 global 身份，跨源无公共时钟不得连物理边；
   可以按现有 UIRT 接缝过滤局部附件并保存有界引用，不能复制后再删来逃预算。
   不在 Python 重建等待链或覆盖内核结论。

先在独占 handoff 写实际函数/字段/单位/异常和简短局部设计，再实现，不先写长研究。
新公共签名/契约变更提交领航核准；等待公共合入不阻止独占模块及精确接线后像开发。

## 验收与密封

允许私有冻结副本最小 O3/Werror TU 实际编译运行，不允许产品整库构建、默认/旧 DLL 或服务变动。
必须实际覆盖：真实 host 准入与拒绝、预算边界、原 U02 优先、错误/取消后回滚、
两个保留副本销毁前不释放、重复调用、未知依赖/线程复用、unit/global 身份隔离、
同帧其他机制并存、原根因/计数不变、保存恢复无重新调查。
记录相同输入的局部耗时和内存，不用语法检查或手造最终 JSON 冒充原生生产消费通过。
实际未执行项如实标 `prepared_not_run`。按 README 交完整 files 字典、前后像、命令日志、
handoff、delivery 及 stopped 双 SHA；作者测试不代替领航安排的独立验收。
