# A13 外部独立用例接线返工：部分交接并停写

任务：G02 external-case-repair。领航将 VERSION / PLATFORM 分给用户 DeepSeek 并行，本会话按停止指令封存。**no_changes：未生成派生测试、修订代码、最小补丁或新冻结期望。**本次仅新增此交接及私有 partial-handoff / writer-status 元数据，不接管两个原作者目录或公共候选绑定接口。

## 已核输入和实际检查

- VERSION delivery：`outputs/external-cooperation/G02-VERSION-CASES/delivery.json`，SHA256 `36d6005149db7cd73acf94091f85c6ea3a0e4ea50e7bf6f9c5f6517ed164c158`。
- PLATFORM delivery：`outputs/external-cooperation/G02-PLATFORM-CASES/delivery.json`，SHA256 `ff8dbbabfa32f5f2db011b3553727dba7a0b39476672ef4d87cacb38c8f73423`。
- 独审 delivery：`outputs/sprint-20261018-a16/external-cases-review/delivery.json`，SHA256 `d03ee993243eafe0541d032d6fc1031acf8a7d5acbf1d0c839b5b7a679e0b4f1`。

已读 AGENTS、两任务书、独审 review.md/json，核对工作树（大量其他会话在途修改，全部保留）及相关生成器、测试适配、正式准入/局部工具入口、原生返回/比较/启动诊断字段。最后再次实际计算上述三份 delivery SHA，全符。未运行20/15/5测试；这些是原作者/独审历史结果，不能算本修订通过。未执行8/19原生组、CABI、构建、性能检查、服务操作、ACL 修改或产品修改。

## 已确认八项与建议交接边界

1. VERSION-R1：`generate.operation` 的 trace 域 90,000–200,000us 与 raw 帧5s错位。必须从原始时间戳独立推导绝对 trace us，并先检查半开区间真实相交和业务身份。首 raw sched 在4.9s，若保持相对90–200ms意图可得到4.99–5.1s；此为待作者核准的输入修正建议，未实施，不能从产品输出反推。
2. VERSION-R2：`group_history_zero` 全非null谓词与缺测目标相反，V07没有真实缺测输入。保留零异常/历史人口样例，另构造真实缺事实前提，按正式保存的测量状态/null/原因及实际比较数值字段断言；不能删最终JSON伪造缺测。具体缺测生产字段仍待核准，不声称解决。
3. VERSION-R3：`analyze_formal` 未传 scope 工具，V08三操作未进正式manifest。应经既有 `create_run(tool_dir=...)` / `scope_catalog` 窄契约接入，核冻结三操作与已知/缺操作 source差异，保留钟表锚缺失，不改 import.json 绕准入。
4. VERSION-R4：旧23产品源 SHA 守卫与未来候选冲突。独立 corpus / expectation freeze保持不变，执行候选使用另一份显式核准 source binding；公共接口仍由领航/A01决定，本会话未自造批准。
5. VERSION-E1：现恢复混合 raw未变完整facade、raw删除后的显式checkpoint reduce、raw缺失后的完整准入三前提。需拆断言并保各自未知/失败边界。原生实际行为仍 needs_evidence。
6. PLATFORM-R1：唯一 `_execute` 校验 `native-analysis-unit-result/1`，保完整封套，再取 `analysis` 给 trace/fence/startup consumer。仅测试适配，不能改投影validator来接受错误封套。
7. PLATFORM-R2：Fence gap应读原权威字段；6203排除参数与bool断言分离，保半开边界语义；focus-only从正式候选/解析诊断读取未知和unmatched，不虚构startup。postAndWait需按原始frame identity/range精确核验，另缺主线程无法识别负例。各字段映射仍待实施确认。
8. PLATFORM-R3：补完整原包/派生包及期望代码、native闭包、Python/报告消费者、契约版本、artifact/build身份的前后绑定。raw/direct facts/saved projection三类证据保持分开。

## 待对齐公共候选绑定（未批准、未实现）

建议显式传领航核准 binding 文件及独立固定SHA：绑定原包和派生包身份、完整native源集合及Python/报告源集合、契约版本、DLL与侧车、loaded implementation identity；执行前后校验。拒默认/旧DLL、伪造binding、缺源和源码漂移。保留历史23源快照作历史证据，不提供 ignore / allow_drift 跳过开关，不重生冻结期望。没有核准binding时仍 prepared_not_run。具体 schema、信任锚、候选路径及完整源枚举由领航/A01提供；本会话没有批准或生成任何候选。

## 尚未写出与停止

未写派生镜像、代码、补丁、输入修订、行为测试或候选binding；未接线任何产品。后续 VERSION、PLATFORM 独立开发目录由领航另派，本私有封存目录不作为其实现路径。原8/19原生组仍 prepared，不能将静态阅读算验收通过。停止证明见私有 `writer-status.json`，双向记录任务/文件路径并以 SHA 绑定本交接与 partial-handoff；状态为 stopped，此后不自派任务、不继续写入。
