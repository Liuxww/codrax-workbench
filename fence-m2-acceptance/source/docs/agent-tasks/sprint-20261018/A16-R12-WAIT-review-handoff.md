# G02-R12-WAIT-REVIEW 独占交接

日期2026-10-18。领航明确派发的新独审任务，原 G02-R13 包保持 stopped/原裁决。
固定 WAIT delivery SHA 为
`b7bff3af2a9c3852ed26cee58991f2517452b5167d5594a41309620d8fd828c5`，
作者 handoff SHA 为 `9df55c793193e776ba2da367ad5a9dc0069cd1b9127a94d71e137c92a1fe6121`。

实施设计：复用已读根AGENTS、V2/架构边界，完整读取本独审任务书/同目录README、
WAIT任务/设计/交付/实现/接线/作者测试。仅在独占输出执行标准库metadata检查，
独立评审record身份、未知/覆盖、根因及责任边界、递归budget、保存/归并/报告。
不开发或修改WAIT模块、其测试、公共源码/契约/台账或其他会话文件。

总裁决 **revise**。必须修订 WAIT-IR01/P1：RenderWaitChainBudget 只有 emitted，
16KiB常量未被产品CPP消费，++emitted不是实际字节预缴；默认根预算没有宿主准入，
也无法表达宿主额度耗尽。8条限额方向可复用，但需A00/A01核准预算所有权及真实
admission/own reservation、副本生命周期和global已存单位附件复制/重投影的计费。
不可把新独立128KiB提案当既有授权，不据设计上界称已实测USS。

其余静态范围有限接受：原source→scenario内核→investigated_causes真实复用；
records.at(record_index)直接消费精确选定记录；scenario与Sleep递归共用同一实例；
新模块零查询/零决策，只追加详情、false因果/反证/呈现，旧根因/阈值/排序/计量不写。
不把40项研究筛选计40个实现。CPP/H/构建/安装资源及签名静态对齐，不冒可编译性通过。
保存/归并/报告、多源递归保持、无预算拒绝、原生及成本为needs_evidence。

实际执行：`runtime/venv/Scripts/python.exe -X utf8 -S outputs/external-cooperation/G02-R12-WAIT-REVIEW/audit.py`。
19项独立metadata/AST/JSON/TOML/SHA/补丁检查通过，0失败；作者32制品、
delivery/handoff及stopped绑定核准，5补丁精确重建/篡改前像拒绝，8组展开17例。
缺字节扣账的模式检查通过仅证明问题存在。没有运行会改写作者manifest的verify_metadata。
原作者8项保留为其自身证据。构建/加载/原生调用0；17作者Python用例、作者typed、
新增4个独立typed及完整负例均prepared_not_run；独立harness未编译。

产物为 review.md（逐项裁决/准确位置/精确输入/最小建议/后续实际命令）、audit.py、
metadata-results.json、independent_context.cpp、seal.py 和 delivery.json。
新旧完整首根因/半开/预算/保存恢复对照、正向startup同步IPC真值、实际递归/多单位global
及字节/USS成本须稳定候选执行；现有无IPC startup负控不代正向覆盖。

原包停止后只写本新独占目录与本交接。最终delivery列自己制品，固定读取材料列inputs；
最后writer-status.json写stopped并绑定最终delivery/本交接SHA。修订意见交回WAIT作者，
领航核准设计、统一集成和验收；未向其他会话发消息。密封后停止，不自派下一项，
不重写R13，不构建/加载旧DLL、不部署/替换默认库/重启。
