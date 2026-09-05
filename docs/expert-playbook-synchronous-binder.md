# 同步Binder阻塞专家决策树 1.0

`synchronous_binder`是`sleep_blocking`的特例：直接或间接阻塞主线程的关键线程集合主要属于Binder处理线程。独立标签来自内部已有分类，不代表与`sleep_blocking`同级。

## 数据解释

- 内部`key_thread_info`需要完整映射为该根因`context.blocking_threads`，不能只传Top1。
- 每项保留线程名、累计阻塞主线程`cost`、running/runnable/sleep/io/d、priority、mean_supply、IO文件、caller和waiting_lock中已有的事实。
- Binder线程名没有业务语义。PerfSage不得根据名字猜服务、接口或处理函数。
- PerfSage可以汇总各状态时长以选择分支，也会保留逐线程事实。
- 所有Binder线程`cost`之和只描述阻塞集合，不作为收益。预计优化时长只使用根因`impact_ms`，避免直接/间接链重叠时重复计算。
- 统计列表没有有向调用关系，不能依据顺序推导Binder嵌套链。

## 建议顺序

1. 从`main_thread_blocked_function`、caller或`frame_func_info`定位同步调用方，先判断结果是否为本帧必需。
2. 非本帧必需结果优先改为提前请求、异步回调、推送或带版本快照，并处理死亡、超时、生命周期和陈旧结果。
3. 无法取消同步语义时，沿AIDL定位服务实现，再按Binder线程集合的主状态分流：
   - IO/D：服务端快照、预取、合并写入或底层资源串行边界；
   - Runnable：区分CPU竞争、二次线程转交和线程池排队；
   - Running：缩短handler回复前计算、Parcel序列化和嵌套调用；
   - Sleep：定位锁、条件变量、Future或嵌套同步Binder。
4. 只有排队事实和服务可重入性共同证明线程池饱和，才允许评估线程池上限。
5. 不得持锁调用Binder；不能因为接口返回`void`就认定异步，只有AIDL `oneway`才是异步事务。

## 官方依据

- [AOSP Binder handle threads](https://source.android.com/docs/core/architecture/ipc/binder-threading)
- [AOSP Stable AIDL API guidelines](https://source.android.com/docs/core/architecture/aidl/stable-aidl-apis)
- [AOSP Priority inheritance](https://source.android.com/docs/core/architecture/ipc/priority-inheritance)
