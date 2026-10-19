# DeepSeek 并行交接入口

这是派发说明，不是进度表。唯一台账仍为 `docs/agent-tasks/sprint-20261018/ledger.json`。
本批只服务丢帧和应用启动；R14/响应慢、分布式及外围任务不恢复。

每项由一个新会话独占执行；已有同ID会话时继续原会话，不能重复认领。

- [G02-VERSION-R2：版本用例局部返修](G02-VERSION-R2.md)
- [G02-PLATFORM-R2：平台用例局部返修](G02-PLATFORM-R2.md)
- [G02-RG8-A10-R2-REVIEW：六项研究返修独立复审](G02-RG8-A10-R2-REVIEW.md)
- [G02-O04-DELTA-REVIEW：外部O04增量独立审查](G02-O04-DELTA-REVIEW.md)
- [G02-V02-ARENA-REVIEW：保义arena子集独立复验](G02-V02-ARENA-REVIEW.md)
- [G02-P01-SAVED-REVIEW：保存结果报告子集独立审查](G02-P01-SAVED-REVIEW.md)

以下是新增的实际业务开发包，可各开一个独立会话并行执行（已有同ID会话则接续）：

- [O05-NORMAL-HISTORY：正常对照与历史反证C++实现](O05-NORMAL-HISTORY.md)
- [R12-IMAGE-IDENTITY：解码身份研究接入原生分析](R12-IMAGE-IDENTITY.md)
- [R12-ART-GC：单帧GC执行/等待并存及STW证据](R12-ART-GC.md)
- [R12-ART-JIT：单帧JIT双入口识别与计量收敛](R12-ART-JIT.md)
- [R12-WAIT-HOST：等待链真实预算与生产接线](R12-WAIT-HOST.md)
- [R12-IO-UNION：IO请求服务和与窗口占用](R12-IO-UNION.md)
- [R12-IMAGE-IDENTITY-R2：原图像身份作者定点返修](R12-IMAGE-IDENTITY-R2.md)
- [R12-ART-GC-R2：原GC作者定点返修](R12-ART-GC-R2.md)
- [O05-NORMAL-HISTORY-R2：原正常对照作者定点返修](O05-NORMAL-HISTORY-R2.md)
- [N01-ALIGNMENT-REDUCE：操作对齐诊断全局接线修复](N01-ALIGNMENT-REDUCE.md)

这些业务包属于下一批，不能写当前候选的源码/构建目录。先固定自己的输入副本，再独占开发；
它们的源码不纳入当前五小时候选，交付后单独集成。允许本任务书明确规定的私有最小TU原生
编译/执行，不等于允许产品整库构建、默认DLL或生产激活。旧任务书的原生未运行记录不改。

## 所有会话先读

完整读根 `AGENTS.md`、implementation-v2的README和priority-and-depth、architecture-v1的
README/contracts/migration、原ledger及本任务书。先检查git status；保护所有未提交成果及RS2。
只改本任务指定独占输出和handoff，产品/原作者/旧审查/公共头/架构/ledger全只读。
修订代码放独占输出的staged镜像并交精确patch、前后SHA，不直接覆盖仓库文件。

先验证本任务固定输入的SHA。缺输入或不匹配时列出精确缺口，不按聊天描述重建源文件、
期望或成功证据。读到其他会话的后续修订也不能偷偷替换固定输入。

已有根因、排序、计数、未知、半开区间、预算/取消/恢复/缓存合同保持。
不重生冻结业务基线，不把模型调用、测试生成、语法或元数据检查当实际原生通过。
本批不构建产品、不运行旧DLL、不替换默认库/部署/重启/打开报告、不改ACL/删用户数据。
可以执行自己范围的纯IO/语法/输入与入口检查，输出和临时文件也只放自己的目录。
不运行交付里的未知exe或构建脚本来绕过上述约定。

每项独占handoff记录：实际函数/字段/单位、版本、生产/消费、异常和边界、改动与未完成项；
保留失败/环境问题，分别写passed/failed/skipped/prepared_not_run，不用后次成功覆盖前次失败。
作者与审查分离；交付后由领航安排独立复验和统一实际原生验收，真实业务效果由用户验证。

## 密封约定

最后交 `delivery.json`，含task_id、输入路径/SHA、输出与patch/前后像、真实命令/结果及未跑项目。
`files`必须是**完整仓库相对路径到小写SHA256的字典**，只列自己的输出和自己的handoff；
读取的其他来源放inputs，不混入自己的制品。不要用文件列表、描述字符串或null替代SHA。
不列delivery自身以免自引用。写完handoff和delivery后，最后由本人写writer-status.json：

```json
{"task_id":"本任务ID","state":"stopped","delivery_sha256":"最终delivery的SHA256","handoff_sha256":"最终独占handoff的SHA256"}
```

结束即停写，不自行开展下一任务，不改root台账。没有跨会话工具时通过上述固定路径交接，
不能声称已经联系领航或收到批准。领航保留公共候选绑定、公共C++接线、构建及最终验收。
# 本轮收口返修（既有模块，不新增研究）

- [ART-GC原作者R3](R12-ART-GC-R3.md)：只修肯定采集证明、代次绑定和编码上界；保已过名称/逐collection/两轴，host接缝按既有边界收口。

- [IMAGE-IDENTITY原作者R3](R12-IMAGE-IDENTITY-R3.md)：只补剩余ID冲突、来源证明及预算真实接线，复用已通过阶段链/原生夹具/单扫描。

- [IO-UNION原作者R2](R12-IO-UNION-R2.md)：真实producer保未闭合未知、比较准入/身份、消除跨scope重复扫描；不改旧sum。

- [O05原作者R3](O05-NORMAL-HISTORY-R3.md)：关闭R2独审异常原子性、低预算、正常性/可比性与原字段污染；核准可选独立审计叶，仍待实施。

- [JIT原作者R2](R12-ART-JIT-R2.md)：显式线程/完整性证明、成本记录、新头安装登记。
- [N01原作者R2](N01-ALIGNMENT-REDUCE-R2.md)：只恢复诊断，复用收据去重与来源身份，不引入新归并状态表。
- [WAIT-HOST原作者R2](R12-WAIT-HOST-R2.md)：实际临时预算、owner绑定、公开调用及保持期。
- [IO旧封版协议问题记录](R12-IO-UNION-RESEAL.md)：新封版94个可读制品已核符，旧漂移解决，不再派旧返工；5项无关缓存不作验收输入。

各项仅交原作者接续，不另派同模块并行写入；真实状态以原ledger为准。


O05 R3 零剩余额度按 [A00 窄裁决](O05-NORMAL-HISTORY-R3-zero-budget-decision.md) 处理；原作者继续同一任务，不新增模块或第二进度表。

图像身份R3独审剩余两组由同原作者按 [R4任务书](R12-IMAGE-IDENTITY-R4.md) 收口，已过F01和旧L2不重复开发。

已封独审的最小剩余返工：[O05 R4两项](O05-NORMAL-HISTORY-R4.md)、[WAIT宿主R3三项](R12-WAIT-HOST-R3.md)。同原作者继续，已通过部分不重复实现。

IO R2已关闭原8失败，剩新增量准入单点按 [IO R3](R12-IO-UNION-R3.md) 交同原作者，不重写已过部分。真实宿主授权由原台账U-IO-SCRATCH单独登记为未核准。
