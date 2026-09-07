# compute_supply_shortage 专家决策手册 1.0

该类别仅描述线程`Running`期间获得的归一化CPU算力，`1`表示大核满频等效供给。不得用于解释`Runnable`、`Sleep`、`D`或`IO`时间。

## 决策分支

- 目标低于同义基线：在任务生命周期内恢复至基线边界。应用周期工作优先使用`PerformanceHintManager.Session`，平台线程复用已有task profile。
- 目标不低于基线：现有数据不支持版本供给劣化；禁止继续提频，转而比较目标/基线函数计算量，并暴露类别冲突。
- 只有目标且属于RenderThread/HWUI等周期工作：可按真实deadline建立Hint Session，每周期报告actual duration，结束时关闭。
- 只有目标但没有周期语义：先定位任务责任和不可移除性，不给固定调度参数。
- 缺少目标或全部供给事实：拒绝代码调度修改和收益估算。

## 强制边界

应用不能写死CPU频率、核心和affinity，也不能用忙循环诱导升频。Hint Session线程必须属于同一应用线程组、长期有效且共同完成周期工作；平台task profile必须在完成、超时、取消和宿主销毁时恢复。供给差不能按比例直接换算为时长收益。

公开依据由`official_sources.json`维护，包括AOSP Performance Hint API、Android `PerformanceHintManager.Session`和task profile资料。
