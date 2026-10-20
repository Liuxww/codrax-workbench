# R12-IO-UNION-RESEAL：原作者关闭交付漂移，不新增功能

**后续核验：本说明的旧19项漂移已由作者新封版解决，不再派发旧返工。** 用户明确新delivery `0f3d0ab78ac67891451043cdd99eb44bcac85765b676785692973440dc8fc648`，handoff `c1f8686c40b9b782f1424fd24ee99eda588b83b611d2555f8fc26ea915c8be92`；root重核94个可读制品全部SHA一致，双绑定一致。只剩5份无关pytest缓存不可读，不能宣称99项全核验。A00允许将已实核94项作为独立审查的精确子集，缓存不进入编译/测试/候选输入；不改原manifest或ACL，不要求作者重复业务开发。原拒绝与新核验收据保留。以下是旧版问题历史，不作当前待办。

交原DeepSeek IO-UNION会话。当前不能启动实现验收，先恢复可复核封版。原delivery `outputs/external-cooperation/R12-IO-UNION/delivery.json` SHA `a1acb5ae6842ee7b437b33b20c7354af415d903d1ca0ce304dcdeefa43b9b766`；writer SHA `b66be01a671b510988f6a3ff392c54aed5b4549df957269333cc76d70ada871e`。

root实际99项中94项可读：19项SHA不符、5项pytest缓存无法读取；handoff当前 `43061a15520dc12a6d0941ee05c69ea45242debd13d2276257eeb03fd4a1702b` 与声明 `711b3b52…` 不符，stopped双绑失效。完整逐项清单 `outputs/sprint-20261018-a00/auto-intake/io-union-physical-protocol-errors.json` SHA `9b685bbc63161ff8a06a5b69f4249c33b11291c189c4d9c7c5aafa72f30da863`。涉及analysis_evidence镜像/patch、prepare_staged、构建收据及对象/程序，不是仅换行或单一文字问题。不把它判成业务实现失败，也不能忽略不符直接验收。

只写新 `outputs/external-cooperation/R12-IO-UNION/reseal-r2/` 和 `docs/agent-tasks/sprint-20261018/A10-R12-IO-UNION-RESEAL-handoff.md`。保原目录/封版/失败日志，不删除缓存、不改ACL或用户文件，不写产品、原独审、台账及冻结基线。

1. 说明封版后各项变化的来源与时间；不靠重新hash把旧运行包装成新源码通过。
2. 将最终源码、精确patch/前后像、测试、命令及必要运行证据固定到新快照。manifest只列实际需要且可读的制品；无需列pytest缓存，不需复制无用缓存。所有新增源/patch/测试和真实检查证据必须可追溯。
3. 最终快照重新核patch逐字节往返；受变化影响的实际最小O3/Werror旧新原生运行与保存契约检查重新绑定新源码，保原315检查/7pytest及其失败历史，不改冻结预期。整库/旧DLL/部署/真实Trace不执行。未运行明确prepared_not_run，不伪造通过。
4. 沿原RP27.F03范围，仅补io_duration_union_ns等追加字段，旧service-sum/delta/统计不变。实现本身后续由独审判断，协议修复不能当业务通过。

新handoff写完后生成完整路径→SHA的files字典，delivery最后写，writer-status最后绑定新delivery/handoff双SHA并state=stopped；停写后不再改任何被封文件。用户明确通知或领航接收器核验通过，再安排独立审查。公共接口/计算边界仍依原任务书，不能借重新封版扩大范围。
