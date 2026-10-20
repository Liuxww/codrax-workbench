# R12-ART-JIT-R3：仅关闭非正线程身份边界

交同原DeepSeek作者继续，只修已有JIT窄准入，不新增研究或机制。
先读AGENTS及原R2任务书。只写 `outputs/external-cooperation/R12-ART-JIT/rev3/` 与
`docs/agent-tasks/sprint-20261018/A11-R12-ART-JIT-R3-handoff.md`。
旧包、独审、正式源码/公共头、台账、RS2和冻结基线只读；唯一A01精确合入公共delta。

固定R2作者delivery：`06bd76210f5ca7961b55d95a4a5371033f9ce09b1c21a7ba7b318b16eb1a1904`。
新独审 `G02-ART-JIT-R2-REVIEW/delivery.json`：
`692b0562b6b6786c8cdcffd30d6f8495776fba3a7f8a36e3b575b97c5aeca5cb`；
handoff `d273fa645a050f5f65afdde8f9f08da23eaeaade9cdc0be93eea554bcbbc5f4e`。

仅剩一项：独立新O3原生探针中，finding.thread_id与function.thread_id同为0或-1时，
thread_explicit仍以“显式整数且相等”准入，错误输出15ms JIT。
只在JIT窄分支要求已知合法的同线程身份；不修改其他规则的共享slices默认值/旧过滤。
缺失/非法/非正tid不支持此JIT原因，保原始证据，不把拒绝某候选改为正常或充分排除。
这属于legacy/防御载荷边界，不宣称正常fresh scope会生产非法tid。

R2已过原21断言、187名字矩阵、15组旧语义、完整切片/async/Running/半开/去重/首因顺序、
成本纠正和安装头清单均复用；不重写stateless marker helper或注册逻辑。
实际新O3/Werror执行0、-1与合法正tid、缺失/类型错误的最小原反例，首因/计数/其他规则不变。
同输入局部成本如实记录，现33398分配/2319239B累计不是峰值或吞吐。

交精确前后SHA及最小patch；不重跑无关旧整库，不修改冻结预期或旧封版。
完整CABI/保存恢复/安装及宿主预缴仍待集中候选验收，不以私有harness替代。
逐文件SHA、真实命令、失败/通过/未跑、剩余owner；最后handoff与writer-status双SHA停写。
task_id采用明确子ID R12-ART-JIT-R3，另记parent/revision，避免与父任务封版身份混淆。
不替换默认库、部署、重启或打开报告。
