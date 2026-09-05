# 优先级翻转专家决策树 1.0

这是第一项已固化的性能专家经验。生产规则位于`src/perfsage/knowledge/expert_playbooks.json`，类别关系位于`src/perfsage/knowledge/category_relations.json`，程序执行器位于`src/perfsage/expert_playbooks.py`；本文只解释规则，不作为第二事实源。

`priority_inversion`不是与`sleep_blocking`并列的机制，而是其Runnable调度等待特例。保留独立标签是为了复用内部已有分类，并突出这一常见但容易只做临时缓解的问题。Runnable表示线程已可运行但正在等待CPU，应依据优先级和同窗口CPU竞争分析；`mean_supply`只基于Running计算，禁止用于解释Runnable。

## 输入事实

- `top_blocking_thread`按累计阻塞主线程时长选择Top1。
- 使用`running_time/runnable_time/sleep_time/io_time/d_time`判断主要状态。
- Runnable分支的可选事实为`priority`、同窗口CPU竞争线程、`waiting_lock`、`caller`和结构化Binder信息；只有Running分支可以读取`mean_supply`。
- `wakeup_blocking_threads`只是阻塞线程统计，没有有向边，不得推导谁依赖谁。

## 固定决策

1. 只有关键阻塞线程长期Runnable时，才认为现有事实支持优先级翻转特例。
2. Runnable证据成立时，仍先消除或缩短主线程同步依赖；有界继承、task profile与竞争压制属于无法根治时的缓解层。
3. 等锁时优先走临界区/锁所有者分支；直接提优可能把翻转传给下一持锁者。
4. IO、D、Sleep或Running占主导时，标记特例证据冲突并退回父类等待/对应机制，而不是继续构造另一种优先级翻转。
5. Runnable且有同步Binder证据时，先审查Binder事务继承是否到达真实处理线程，以及服务端是否二次转交或继续等锁/IO。
6. 事实不足时给条件式父类分流，不给唯一priority、uclamp、RT或绑核值。

## 输出追溯

每条建议携带`expert_decision.playbook_id`、`playbook_version`、`branch_id`、`decision_facts`、`code_strategy`、风险、禁止项和官方来源。`branch_id`参与`solution_fingerprint`，不同机制分支不会被错误聚合成同一建议。

## 官方依据

- [AOSP Priority inheritance](https://source.android.com/docs/core/architecture/ipc/priority-inheritance)
- [AOSP cgroup abstraction and task profiles](https://source.android.com/docs/core/perf/cgroups)
- [Android PerformanceHintManager.Session](https://developer.android.com/reference/android/os/PerformanceHintManager.Session.html)
- [Linux RT-mutex design](https://docs.kernel.org/locking/rt-mutex-design.html)
- [Linux lock types](https://docs.kernel.org/locking/locktypes.html)

这些资料限定了机制边界：同步Binder事务会临时继承并在事务后恢复；异步事务不做调用方事务继承；节点最低策略影响节点全部事务；新Android平台调度配置优先使用task profile抽象；有所有者的PI锁与无所有者等待原语不能混为一谈。
