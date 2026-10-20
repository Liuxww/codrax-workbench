# R12-WAIT-HOST-R3：仅修宿主的三个剩余阻塞

交同原DeepSeek作者继续，不重写WAIT机制，不新增预算框架。先读AGENTS、原WAIT任务书及
`R12-WAIT-HOST-R2-interface-review.md`已核准owner合同。
只写 `outputs/external-cooperation/R12-WAIT-HOST/rev3/` 和
`docs/agent-tasks/sprint-20261018/A10-R12-WAIT-HOST-R3-handoff.md`。
原R1/R2、独审、正式源、候选3、RS2、台账和冻结基线只读；公共delta由唯一A01合入。

## 固定输入

- R2作者delivery `75fdc1dec4e005053c8e9a3f529bb39103bee99a028b46b845b00daa497a853a`。
- 独审 `G02-R12-WAIT-HOST-R2-REVIEW/delivery.json`：
  `8c2f5e63d0a258b333095b2fb20656ade0eaf4a13eb8e190ca726a85e5955588`；
  handoff `a8efe81d39b2f75f61a30dff20c073e7c485e3ba5359b5cfcaad53fb514fe951`。

## 三项返修

1. **活owner不可覆盖**：精确公开execute重载在旧计算报错前无条件reset，释放仍保持57108B的owner；
   reduce wrapper也会以reduce owner覆盖现有unit owner。非空槽在任何计算/投影前明确拒绝，
   原槽、token和仍存活的结果保持不变；空输出槽仍是合法准入路径。
   不通过先reset或把旧owner暂存后仍继续计算规避既有“不覆盖活owner”合同。
2. **factory必须先预付**：实际满额prior=8MiB时工厂仍先分配2960B，含2336B宿主与624B长身份串，
   尚未扣费；短SSO栈constructor零分配不是此调用链证明。按既有可信completed reservation，
   在工厂及其调用侧的可选对象/身份拷贝前核足额度并预付；不足零分配、不建附件。
   覆盖真实工厂、lateblock、公开wrapper，不只测直接stack ledger；保持共享8MiB/256KiB、
   原消费者优先级和预算来源，不增加新额度/框架或从JSON授予许可。
3. **第65窗截断不可隐藏**：真实65个window_calculations，首窗与第65窗各有合法记录；
   固定容器只看前64、attached1却capacity_limited=false/collection_complete=true。
   所有形状上限命中均显式降级未检查/容量不足；不能用扩大常量替代截断语义。
   保留已成功附加证据，但不把未访问窗口判已充分检查。

保留R2已过的100k未命中0heap/最多4096检查、wrong-owner拒绝、token保护、异常回滚、
旧无槽默认拒绝及空槽正例。保持原首因/顺序/计数/取证范围，部分链不能新造因果。

## 最小实际验收

新O3/Werror原生执行三个反例；原公开wrapper/body、factory、lateblock、Output/publish/free接缝
真实运行，明确旧compute/parser若是test double，不冒充完整产品CABI。
活owner/错owner/满额/刚好容纳、64/65窗口、分配失败与取消、文本先销毁后release，
同输入局部成本和真实分配峰值。只回放必要原已过断言，不扩大到4000份或设备业务验收。

精确patch须同时说明与N01/O05等公共文件接线的独立hunk，不整文件覆盖。
交逐文件SHA、真实命令、失败/通过/未跑、保存引用合同与剩余owner；最后双SHA停写。
完整产品export/save/reduce/resume/install仍需新集中库验收，旧DLL/私有替身不替代。
不部署、替换默认库、重启、开报告或修改冻结基线。
