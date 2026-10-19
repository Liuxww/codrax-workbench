# A16 · G02-R12-IO-UNION-REVIEW

已完成并停写。**3 accepted / 4 revise / 2 needs_evidence，overall=revise**。

产物 `outputs/external-cooperation/G02-R12-IO-UNION-REVIEW/`：详细`review.md`、实际原生旧新命令/日志、`independent-results.json`、12patch回放、完整files/delivery及stopped双SHA。

- 作者最终delivery 0f3d0ab78ac67891451043cdd99eb44bcac85765b676785692973440dc8fc648；handoff c1f8686c40b9b782f1424fd24ee99eda588b83b611d2555f8fc26ea915c8be92。按A00白名单独立核94个制品0不符；五个不可读缓存未访问，不声称99全部通过。
- 独立私有TU从真实原始IO事实行经过**真实producer→新Accumulator→真实consumer**，旧/新各两轮O3/Wall/Wextra/Werror编译链接与实跑exit0。按固定全文机械抽取原函数，不改算法；Store getter/序列化复用封定支持定义。无/FORCE未解析绕过、旧DLL或Python求解。
- 16共同case旧summary/coverage/delta/status保持；native JSON实际写回/读回一致。19条独审要求11过、8真实反例失败，未把证据采集exit0当产品通过。
- **R01**：旧过滤/裁剪先擦掉未闭合和畸形IO，原始未闭合请求被新字段当complete/exact的0；请求跨两scope被错误计为2请求+1重复。
- **R02**：版本999/矛盾覆盖仍可精确比较，summary null还可标complete。新量的独立计量准入不完整。
- **R03**：窗口进程映射缺失、file_io pid999仍标完整，未证明相同归属/代次。
- **R04**：每个裁剪片段重新全扫scope，新增O(S²)。同一请求4096 scopes三轮中位旧489us/新15310us（约31.3倍），峰值149,798→390,626B；不外推总体Trace。
- 内存 **needs_evidence**：65536请求实际完整模块峰值3,203,237 requested bytes，非注释约1MiB；内部cap不是host预付。沿用何种基础计算内存授权由A00/A01对齐，不能挪旧U02授权或让Python决策。
- 完整CABI/controller、unit/global保存恢复、报告/安装态仍needs_evidence；本轮组件原生与JSON读回不冒充全链。A10修独占模块与精确patch后，由唯一A01合入/集中构建、独立验收。详细返工要求见review.md。

未改正式源码、原作者、RS2、候选3、默认库、台账或冻结基线；无正式整库构建、部署、重启、开报告、ACL变更。只服务丢帧/启动，不自派下一任务。
