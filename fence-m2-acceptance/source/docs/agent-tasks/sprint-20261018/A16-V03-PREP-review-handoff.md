# A16-V03-PREP 独立审查

固定作者delivery SHA `d4878a834b8189509eef03b5bd842bf20a66acbc1b956f81ccc107aa0e088ea0`。
只写`outputs/sprint-20261018-a16/v03-prep-review/`与本文件，无作者/产品/台账/共享头修改，0构建/0原生调用。

总体 **revise**；详见review.md，物理与实际小探针见checks.json。

- R1/P1：无条件按worker宽度并行的内存启用依据未闭合。resident_batch_bytes/lifecycle.residency_limit是acquisition原始输入/存储字节；
  memory_headroom仅新单元前采样；单源max_bytes/events/record并非多解码暂存总授权。
  这不证明已发生超限；要求原作者与A00/A01按已有worker/内存政策确定可容纳的并行准入，否则保串行，不新配置。
- R2/P2：atomic ticket不证明实际开始顺序、drained检查也非启动原子门；文案/证据需修。
  保序返回及join后最低已记录硬错静态成立，不因交错本身判业务结果回归。实际额外OS线程为width而非width-1，compute slots仍<=lease。
- R3：files列表、日志sha=null、handoff未列入、无作者writer-status；原作者规范新修订/停写补证，root不能代写。

独立核23项实物，22声明SHA匹配、1null仅记录实际值；边界在私有目录，原前像88fece64…和后像3ff4b5cf…匹配。
保护前缀除两include逐字相同；逐源体只continue→return机械抽取，RS2身份/恢复助手未动。
作者XML15项通过已读核，未重跑；额外调用真实resident_batch_bytes验证本地无acquisition不计存储权重、带acquisition超额仍拒绝。
未复制算法作oracle、未运行作者修改脚本或C++ syntax/DLL。

缓存独立性needs_evidence：正常控制台按唯一source_id分目录，已考虑manifest重复ID拒绝；但不同合法ID的cache_directory别名/冷写与恢复读重叠未被当前窄接口排除。
原owner需证明或对不能证明独立的有效输入保序串行，不改RS2身份编码。非宣称正常生产路径已复现竞态。
typed确实调用load_sources，但仅预解析失败/pending/pre-cancel；真实成功Store与midrun取消两组只声明pending，宽度/线程创建失败也未实际验证。
Python15与推算high-water不等C++测量。实际新库完整等价、保存恢复、耗时/峰值内存待集中窗口；V01/U-RS2仍前置。

作者会话ID本任务未知、未发送返工。仅向root交付；本目录delivery密封及writer-status双SHA只证明本审查停写，不代作者停写。
交付后停止，不接管V03/RS2、不自派下项、不部署/替换库/重启服务、不改冻结基线。
