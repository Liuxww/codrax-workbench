# 帧结论的影响时长与准入（2026-10-17）

本次为明确的业务调整，不重生成冻结输出基线。原始确定性结论负责 TOP
调度状态的粗分类，保留名称、顺序、多状态选择与统计身份；补充结论负责解释
具体工作或依赖，不能把宽泛父阶段的占用重复报成新的根因。

帧结论准入门槛为当前半开分析区间时长的 **10%**，纳秒取上整，无固定 10ms
或 1ms 下限。33ms 对应 3.3ms，300ms 对应 30ms。普通帧以帧范围为分母，
窗口以实际送入内核的分析范围为分母，不能使用不同线程各自点位长度作分母。
`native/conclusion_impact.h` 是共用定义；Python 兼容调用通过原生 ABI 获取门槛。
旧的 `mechanism_min_impact_ms / mechanism_min_impact_ratio` 不再覆盖该统一准入门槛。
各具体机制原有的证据条件仍需满足，超过 10% 本身不构成因果证明。

确定性状态结论保留原始测量与身份，实测贡献不足门槛时标记
`insufficient / measured_impact_below_frame_threshold`，不产生反证。补充解释经过
合并后再次检查实测影响时长；候选估计不充当实测时长，缺失量化信息不是 0ms。
最终未准入补充行保存在 `native_frame_explanation_evidence`，已准入行包含
`impact_threshold_ns`、`impact_admission` 与 `impact_ratio`。部分生产器在此前
已有门槛，因此该字段不是所有小点位的完整库存；原始函数与调度事实仍保留。

宽泛阶段 `postAndWait`、`syncFrameState`、OH 布局／渲染任务、RS 命令处理、
硬件提交与 FFRT 执行器，作为 `stage_measurement / not_established` 证据保留，
不单独生成补充根因。原来的确定性函数分类仍可引用这些名称；具体脏节点布局、
shader 编译、图片解码等必须各自满足证据与时长规则，不能只凭共享父节点互相排除。

报告仅投影内核的实测时长、门槛和调度归属；未明确归属的补充解释显示归属未确认，
不按名称猜状态。主结论保留首位，补充解释可按影响排序。粗分类与细化解释的影响
不能相加作为解释覆盖；异常／丢帧总数独立于是否得到合格根因。旧报告不会被静默
重写，重新分析的新增输出才采用本次准入与阶段证据规则。

验收入口：`tests/test_native_conclusion_orthogonality.py`；构建与测试产物位于
`outputs/conclusion-orthogonality-r13-final`，真实服务切换需单独记录。

## 2026-10-19 启动结论独立准入

用户确认启动不能与帧分析共用总时长 10% 门槛。启动改为 **10 ms 实测贡献**
下限，与总启动时长和整个启动的 Running 占比无关。函数选择同样使用 10 ms
独占 Running 下限和零比例下限；不以父阶段 wall 时长替代工作贡献。
已有覆盖完整性、调用归属、等待依赖和因果证据门槛仍生效；不足门槛标为
`insufficient / measured_impact_below_startup_threshold`，不能仅因耗时晋升。

`native/unit_conclusion_impact.h` 在既有原生组合点选择策略。启动子调查继承
启动观测身份，等待分支、具体工作解释、合并后准入和优化建议均使用同一门槛。
结果保存 `conclusion_impact_policy=startup-absolute-impact/1`；帧保存
`frame-scope-ratio/1`，其 10% 规则不变。旧保存结果无新字段时，原生可从明确的
启动作用域／观测身份恢复策略，不按函数名称猜测。C ABI 的帧结构与默认语义不变。

这是用户授权的业务准入变化：原来实测贡献低于总启动 10% 的充分证据现在可能
成为正式根因。原始根因名称、优先顺序、贡献测量及报告条目上限保持；不重生成
冻结输出基线。旧任务须重新分析才能得到新判定，报告刷新不会重算原生结果。
验收使用 `tests/test_native_startup_impact_policy.py` 的实际生产 ABI。
