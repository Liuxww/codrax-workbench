# sleep_blocking 专家决策手册

## 冻结语义

`sleep_blocking`表示主线程同步等待其他工作结果。它描述的是依赖关系，不等于代码调用`Thread.sleep`：线程处于Sleeping可能是消息队列正常空闲、Future/条件变量等待、同步Binder、锁、IO或更下游事件等待。

PerfSage尊重Codax Engineering给出的最终`perfsage_category`，不会因为根因文本含“锁”而改成`lock_contention`。规则格式的“xxx函数被阻塞，xxx线程锁阻塞”和“xxx线程被锁阻塞”仍使用`sleep_blocking`。

## 决策顺序

1. `nativePollOnce/Looper poll/epoll_wait`且没有下游阻塞事实：视为正常消息队列空闲。保留阻塞等待，不生成代码改动，收益为0，并提示上游检查分类。
2. 明确`Thread.sleep/nanosleep`：区分状态等待与节流退避。状态等待改为完成事件；节流改为调度下一次尝试。禁止只缩短sleep常量。
3. `Future.get/CountDownLatch.await/Thread.join`：取消主线程同步取结果，使用请求版本、超时、取消、旧结果丢弃和未就绪降级。
4. `Condition/Object.wait/pthread_cond_wait/futex_wait`：恢复等待谓词、状态写入和通知协议；消费者使用while防虚假唤醒，同时移除主线程无限等待。
5. 同步Binder：先判断返回值是否为本帧必需，再沿AIDL transaction定位真实服务实现；没有接口语义不得改oneway，没有排队证据不得扩大线程池。
6. 明确锁或D状态：定位等待、加锁和解锁边界，把IO、Binder和长计算移出临界区；没有`waiting_lock`时沿`caller`进入缺页、回收、文件系统或驱动提交方向。
7. IO占主导：有`io_file`时按真实读写入口选择版本快照或合并写入；缺文件时只取消同步依赖，不猜缓存、删除或批量写。
8. 下游Runnable：不读取`mean_supply`；先移除同步依赖，必要时才根据优先级和Top5竞争线程做可恢复的单笔任务调度。
9. 下游Running：减少形成本帧结果的工作集，使用输入版本、脏标记和有预算批次，不用提优代替计算治理。
10. 下游Sleep：沿源码查找下一等待原语，构建真实调用边并压平多层同步转交；不得把阻塞线程统计顺序编造成唤醒链。

## 输出最低要求

- 异步建议必须包含结果交付、请求版本、生命周期、取消、超时及未就绪语义。
- 锁建议必须包含锁域、锁外工作与版本校验。
- 缓存建议必须包含容量、失效、一致性和内存压力处理。
- 调度建议必须有生效边界和恢复点，不能给无实验依据的固定数值。
- 无法证明存在可修改问题时允许输出“保持现状”，不得为了每帧有建议而制造有害改动。

实现来源为`src/perfsage/knowledge/expert_playbooks.json`中的`android16-sleep-blocking`，执行器会输出命中分支、事实、源码策略、风险、禁止项和官方知识引用。
