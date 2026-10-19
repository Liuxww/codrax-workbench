# A11 R13-REPAIR 定点返工交接

本次只承接固定 R13 私有实现的四项独审缺陷，不是新研究或重复作者，不接R14/响应慢。
原R13 delivery SHA `5fe2fd1be96f829242e03c6563627cf1ab8c091a60c9a49b2bf0ade22850a616`，
独审 delivery SHA `e50e99c9787c19505916806f935a7b3a4db36052838107ab9ab368596e079d7d`。
本独占交接与 `outputs/sprint-20261018-a11/r13-review-repair/` 是唯一写范围。
没有改原密封包、共享 A11-handoff、正式源码、架构、台账或冻结基线。

## 实施设计与逐项结果

四项均确认在固定后像可达，不是照抄审查。IR01补AMS async声明PID与真实system_server
PID一致；IR02activation两处归属改半开，并区分outcome瞬时点/闭合跨度生命周期边界与
已知源行；IR03pre-main和presentation裁剪完整度向附件、unit/global传递。
原 observation/first_frame_endpoint/startup_type/范围/首根因/计数不覆盖。

IR04按A00后续决断，主候选采用仅已记录R13时惰性分配的8192指针表。既有seen首见
分支登记，重复unit不会再次消耗人口；只借resolved_value原reference，没有新完整树、
asset读、第二去重表或SavedUnit/WorkEvidenceSummaryRef布局变化。recorded/行查找
同用8192唯一unit/8192实际行和内部取消检查。

原16B/SavedUnit两指针备选仅留 `*.savedunit-alternative.txt` 供审计，已被A00否决，
不得合入。`bounded-collector-design.md` 是最终主方案；旧 implementation-repair.md
中的该备选说明属于历史推导，被主方案取代。先按实际sizeof表/计数/owner加保守allocator
费用预缴，再分配；own需一次进入同8MiB真实host账本，不新加预算。

## 接口、真实调用与明确未完成接线

schema仍为startup-evidence/1与startup-evidence-summary/1。内部merge新增
StartupEvidenceUnits借用视图；collector.capture签名、producer→consumer生存期与所有权
证明见bounded-collector-design。公共unit_population相对原密封proposal给精确override/
patch，其他原3份注册/控制器patch复用，H02/O04/公共头仍由A01合并。

**现有原composer没有完整的前置共享host grant，尚未接通。** override刻意保留
`StartupEvidenceHostBudgetProof::unavailable`，不分配表，仅新附件incomplete；这只是
安全私有待接状态，不能标最终正式R13完成。A01须在seen首见capture前取得真实typed
prior/grant，并让后续M02分配也扣活跃表费用；已给M03/U02/R13一次合并位置。
禁止仅改enum成verified、用请求/saved JSON字节或bool自报授权。原无R13无新分配/字段。

正式验收必须真实reducer→共享grant→collector→M03/U02→R13merge。准备的CABI正控、
8193重放等会检查正式链；仍未接grant时保留断言会失败，不降期望。typed手工grant
只证明局部边界，不作为已接线证据。

## 实际检查及待执行

已读AGENTS、架构README/contracts/migration相关约束、V2 README/R13任务及原交接，
核工作树现有多人修改；所有旧密封artifact逐字节核验，原共享handoff仅核12893字节
原前缀，不伪装后续合法追加后全文件SHA仍相同。

实际只运行独占prepare脚本及audit_repair.py的纯文件/AST/静态形状检查，结果见
audit-results.json；没有pytest collection、编译、链接、DLL加载或原生调用。
保留旧9OH+17附件断言；旧typed main断言只做装配函数名适配，语义不变。
新增typed14场景、CABI5场景均prepared_not_run。字段最大形状仍在95/2048原预付内，
不声称这是actual sizeof、性能/USS或业务效果证据。

剩余：A01真实host grant/前置预缴组合、原独审作者按最终借用签名调整测试装配并复审、
全部写者停写后统一构建/原生旧新对照/正式reducer与保存恢复报告/相关局部成本。
真实设备效果交用户。无部署、默认库更换、服务重启、数据删除或外部仓库修改。
密封delivery.json和writer-status.json后本会话停止写入；未自动开展下一任务。
