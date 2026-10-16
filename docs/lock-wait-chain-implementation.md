# 锁持有者等待链实现与验收

日期：2026-10-16。范围是共用锁等待调查，不是完整 futex 推断或新的分析引擎。

## 实际路径

原始同步锁 marker／进程线程身份／生命周期／调度／唤醒事实 → `public_lifecycle.Source` 一次装配 → C++ `perfsage_public_lifecycle_add_locks` 建立源内索引 → 共用原生 query 返回受证据约束的等待片段 → 原取证 callback 取得 owner 事实 → C++ scenario family 2／investigation tree → 共用补充结论投影。

C++ 不只是识别点位：它裁决 owner、生命周期与进程是否一致、是否存在该 owner 的唯一实际唤醒及真实等待交集，处理嵌套重复片段、半开窗口、祖先排除和输出预算。Running 函数、Runnable／优先级、IO、Sleep 后的 IPC 或锁调查均复用现有能力。Python 不选择新的锁根因，不将锁伪装成 IPC。普通帧、Fence、启动和双帧的共同调查入口消费同一结果，原始第一根因保留。

owner 仅在 marker 开始时被采样，不能证明其持有同一锁直至区间结束。只有 owner 与实际 waker 相符且身份可证时才建立带限定语义的关联；输出保留 `ownership_boundary`。未知线程、guest/host 命名空间、TID复用、缺失／冲突唤醒和未映射Monitor数字保持未证实，不拿附近忙线程补齐。

## 复用与预算

锁与 IPC 经过同一个 `max_explanation_queries` 队列；owner Sleep 可继续调查，不提前判成未明确。源内 ID 与 IPC 分离，循环通过祖先排除终止。旧 Sleep 取证仍使用自己的原预算，不新增额度。循环验收发现其子事实交付丢失 `_skip_scenario_evidence`，已修复标记传播，避免子查询重新进入场景并获得新预算。没有修改冻结输出以掩盖这一缺陷。

没有锁点位时不打包额外 actor／wake 列；有锁时只交付锁调用方的 wake。事实查询缓存有意更新为 `trace-query/27-native-lock-wait-chain`，不重跑官方导出或改变原始 Trace 事实版本。

## 验证

- 构建并显式加载 `build/perfsage-lock-wait-chain-20261016.dll`；不是 Python 回退验证。
- 验收覆盖实际 native 锁源、共用 C++ 执行树、Running／Runnable／D／IO、锁→IPC、锁→锁、启动入口、首根因保留、异常身份、冲突唤醒、循环、预算、源缓存更新及外部假记录拒绝。288项通过（18.36秒），集中结果见 `outputs/lock-chain-release.xml`。
- `scripts/verify_lock_wait_chain.py` 在隔离进程中读取固定 Git revision 的旧 Source 与当前 Source；使用同一原生库隔离并行开发中的解析变化，比较原始首根因。不是完整报告验收或整任务基准。
- 两份现有输入 `donghu.ftrace`、`donghu_tieba_frame.ftrace` 共14个抽取帧，首根因完全一致。最后一次有界分析计时：旧路径0.730／0.122秒，新路径1.022／0.205秒；首次运行则旧3.69／0.20、新1.10／0.19秒，说明冷启动／共享主机噪声较大，不据此宣称端到端提速或性能无回退。原始完整观察保留在 `outputs/lock-chain-real-comparison.json` 和 `outputs/lock-chain-real-final-comparison.json`。
- 两份样本中的 owner 缺宿主线程／进程生命周期，或与实际 waker 不同，均未强行产生已证明锁边。正向闭环通过实际原生路径的合成用例验证，尚不能声称有真实设备正向锁链真值。
- 收尾减少无锁Trace的额外列装配、仅运输锁调用方wake后，再次验证14帧首根因一致：旧0.730／0.129秒，新0.849／0.173秒，见 `outputs/lock-chain-real-release-comparison.json`。该组新路径合计多约0.163秒，不将新取证能力说成端到端加速。
- 合成10000条锁记录源注册0.454928秒，1000次单窗口查询0.104273秒，每次恰好一个记录；仅源注册／查询局部计时，不是整帧调查或4000份吞吐。

第一轮新测试使用了不存在的backend名称、缺少observation_id，均修正为真实接口要求；未削弱业务断言。循环失败修的是实际交付重入，不改预期。旧报告不重写，没有提交真实Trace，没有切换默认库、重启服务或自动打开报告。其他窗口的SYS／fact-store修改不属于本轮交付。
