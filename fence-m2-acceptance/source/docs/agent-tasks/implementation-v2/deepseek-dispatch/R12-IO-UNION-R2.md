# R12-IO-UNION-R2：原作者修覆盖、身份与重复扫描

既有IO并集量的定点返修，不新增研究/页面或预算框架；交原DeepSeek作者继续。先读AGENTS、原任务书、RG7/RP27.F03、原台账与独审。

固定最终作者 `outputs/external-cooperation/R12-IO-UNION/delivery.json` SHA `0f3d0ab78ac67891451043cdd99eb44bcac85765b676785692973440dc8fc648`；独审 `outputs/external-cooperation/G02-R12-IO-UNION-REVIEW/delivery.json` SHA `4161ef9838c754f215e2cc3ecdccb62829c53b46668864cd9145c5e6a449be4b`，handoff SHA `fa108cfbc82604dacb8e659b914ae8149a5465286efcdfd2e53f3665c150106a`。root核85项与stop；原94可读输入/5缓存排除边界保留。

只写 `outputs/external-cooperation/R12-IO-UNION/rev2/` 和 `docs/agent-tasks/sprint-20261018/A10-R12-IO-UNION-R2-handoff.md`。原作者封版/独审/生产/候选3/RS2/冻结基线全只读，公共producer、consumer、注册只交精确delta与前后SHA，A01唯一组合合入。

## 实现必须关闭

1. **IO-R01/04一起修**：原raw `[5,-1)`、零长、负start被旧producer先过滤，新模块看不见，错误输出union0/complete/exact。旧service sum分支不变；同一原始请求只交新增量一次，保原始未闭合/畸形/缺身份状态，由新组合点有界裁剪/有序查询，不能把片段当请求。单请求跨两scope应1request而非2+duplicate。真实producer4096scope旧489us/新15310us的新增O(S²)必须去掉；不能缩取证范围或丢请求换速度。
2. **IO-R02**：新量独立校验完整measurement名、version1、单位、必要coverage计数、值存在及int64合法域。version999/矛盾malformed/值null不能标完整精确或给确定delta；partial下界不当精确比较。旧8字段/旧delta/status逐字段不变。
3. **IO-R03**：未知窗口进程却接受file_io pid999并complete的真实反例要降级。复用既有同Store来源及线程生命周期事实，缺归属/代次保unknown/partial，不从pid相等或邻近时间猜incarnation；公共新签名先在handoff列精确生产/消费设计给A00/A01对齐，不恢复Python身份规则。
4. **IO-N01预算/取消**：65536请求实际requested峰值3203237B，不是注释约1MiB；spans/identities/union输出同时存活，预取消仍167149B。先检查取消，再按可信调用侧现有scratch额度准入新增临时量，整个本窗生命周期预付/释放，缺授权或不足只省略新增量并保旧sum。不能从保存JSON、物理可用内存、静态cap或U02既有许可借造授权；不新建预算框架。若现有基础计量无该端口，先交准确调用侧/签名/预算来源与最低限度接线，未接通不声称功能完成，也不只交永远默认拒绝的孤立函数。

A00保持 `io-window-occupancy-union/1`、measurement_version1和旧schema/ABI/cache不变；本包不新增IO页面。新增量沿既有结果保存，报告如暂未消费如实注明；不把组件JSON读回冒充完整CABI/保存恢复/安装通过。

原独审19要求11通过8失败，16共同case旧字段全相同；回放原反例并保数学正例、原字段、半开并集、来源优先级、未知/已知零、取消。独占最小O3/Werror真实producer→module→consumer，不只Accumulator。相同scope128/1024/4096和请求规模复核复杂度及真实分配峰值，不外推4000份吞吐。按原错误/失败记录封版；新files清单不收无用pytest缓存，源码/命令/测试/必要证据逐SHA。产品整库、旧DLL、部署重启不执行，未运行仍prepared_not_run。delivery/handoff/stopped后停写，由原独审者复验。
