# A16 — C11 rev2 R1/R2 独立复验

## 裁决、输入和版本

**accepted_staged**，仅接收固定两模块修复的独立定点验证；不代表已正式合入、安装态通过、C12业务执行或模型接入。

作者 rev2 delivery SHA `1036131398da6a2cd195cabc4d08874fc9031dc4313d058a635a1f5b109fba33`；
stop-proof SHA `9b3a6cd191237d558a2fcd480603084ea754c7327e1312ca2e84125e6f87255f`，delivery与作者handoff双绑定均核对。
`knowledge_queries.py` 后像 `52386a5b5a639a19649ea5361431bc11524dd50b9696d7bd104e5a695f5aa2be`；
`assistant.py` 后像 `653c4809c992dd8be7159ac6cba059fdb1822fcb57fc96f1251c74ec4062508b`。
原5target和返工3override及证据哈希均精确核验，实际运行前后相等；生产前像未改。

## 实际接线与检查

R1：四条原真实失败指令通过修复后的 `assistant.knowledge_plan` 全部返回None，未查询/保存知识页，交既有业务分派，不宣称已执行取消/删除等操作。8条混合/否定/歧义输入同样保守交回；6类明确知识问法实跑 `knowledge_plan→query→保存→reference读回`；Agent/CPU既有 `command_plan` 实际优先。

未变 app 加载精确修复模块后，真实进程内HTTP query、分页reference读回、助手plan与NDJSON stream执行成功；登录401、CSRF403、跨actor403、删除session后401均通过。没有部署或启动实际服务。

独立pytest **23 passed / 0 failed / 0 errors / 0 skipped**，13.09秒；wrapper18.4868秒。首轮沙箱basetemp WinError5及session-finish失败完整保留，不计产品缺陷或完成验收；普通账户同源同断言有界重跑通过。独审HTTP guard与原密封逐字相同，仍只豁免精确stdlib自管道，同listener/csock和回环绑定；最终native attempts0、禁止网络attempts0、自管道1。

R2：既有 **Python3.8.3实际执行** 精确提取的 `_public_page` 和 `intent` 两处改动函数，1投影+24路由断言通过，函数/源码/探针SHA、完整argv与输出均保存。不是AST代替执行，不声称整包3.8安装态通过；最低版本、schema、allowlist和输入不变语义未变。

原32项独审、4条真实路由失败、旧3.8 TypeError、HTTP守卫环境记录原样保留，不重跑或改称本后像结果。作者30项只是作者证据，未纳入独审通过计数。未变只读schema/来源血缘/64读取上限/固定冻结/history脱敏/批准与加载区分的边界复用原独审；本轮只复验相关修改与真实入口。

## 产物、未完成和停写

产物 `outputs/sprint-20261018-a16/c11-rev2-review/`；`delivery.json` 保存产物SHA map；最后 `writer-status.json` 以stopped状态同时绑定delivery和本handoff。没有作者/产品/公共台账写入，没有原生/外部模型调用、任意网络访问或构建，唯一网络动作是守卫核准的stdlib自管道；没有服务操作。HTTP组合沿原独审仅将engine revision元数据设为合成标签，不冒充真实内核接线验收。

未发现固定rev2残留R1/R2问题。A00/A01待合入精确原包+两覆盖、协调公共app/assistant所有权、执行CAS与安装态验证。真实业务由用户验证。本任务密封后停写，不自派后续。
