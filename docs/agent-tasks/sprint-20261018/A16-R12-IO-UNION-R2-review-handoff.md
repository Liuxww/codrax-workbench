# A16 — G02-R12-IO-UNION-R2-REVIEW

**已独审并停写，overall=revise：6 accepted_staged / 1 revise / 2 needs_evidence。**

固定作者delivery SHA `5d11ca9a19be96d2b43bfd177caaa876104b2ae4a17f152ac546d265bbfb15a7`；
120制品及stopped/handoff双SHA核对。独占产物位于
`outputs/external-cooperation/G02-R12-IO-UNION-R2-REVIEW/`。

- 独立编译真实完整IO模块、精确生产者/消费者函数及helpers，O3/Wall/Wextra/Werror；
  12编译链接步骤、6个实际原生进程通过，无未解析链接绕过/旧DLL/Python求解/整库。
- 原19断言不改，19通过/0失败；原8反例已关闭。28组旧字段输出逐项不变，未授权保旧8字段。
- **IO-R02仍返修**：version=double1.0、必要计数=double0.0、complete="false"/1/1.0、
  status="unexpected-status"，6个实际consumer反例均complete=true、新delta=5；旧delta仍10。
  根因在新增 `union_complete_for` 复用宽松 int_at/truthy/状态排除表。只修新增严格准入，
  不改旧共享gate/数学/冻结基线。其余8新增类型负例正确拒绝。
- raw只交一次、跨scope正确计数、未知进程partial、半开边界/来源优先/known0均通过；
  模块新增O(S²)重扫已移除。128/1024/4096相同单请求旧46/146/228µs、新64/119/408µs；
  共享机器8请求4096新增6340µs，1024→4096为7.18倍，不外推真实Trace/4000份性能。
- 65536请求实际peak2,621,557B，私有授权4,194,304B，live_after0；预取消/未授权5000均零分配；
  超额不发布新增量。**IO-N01仍needs_evidence**：ControlView字段无生产填充和真实host预付来源，
  不从U02/保存JSON/cap/内存造许可，不由本审查新增默认额度。
- **IO-N02仍needs_evidence**：新CABI、unit/global保存归约恢复、报告/安装未跑；组件JSON读回不冒充全链。

详细证据：review.json/review.md、independent-results.json（原19）、additional-results.json、
inputs.json、commands.json与原始原生输出。任务书/AGENTS/相关架构约束和原独审已阅读。
未改正式源、作者、原独审、架构、台账、RS2、冻结、候选3、默认库或服务。无在途编译/原生进程。
最小返工由root交原作者；本独审不自改算法、不自派下一项。
