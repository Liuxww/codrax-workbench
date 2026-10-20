# G02-O04-DELTA-REVIEW：外部O04新增差异独立审查

先完整读本目录README。只审两个固定实现之间的增量，不重做已通过的R1/R2独审，
不改变当前A01所选实现，不接管O04/O05/O06或共同预算。

## 固定输入

- 当前已审内部rev3：`outputs/sprint-20261018-a06/o04/rev3/override-manifest.json`，
  `2cc7690342a2f63d7fdae9de49557d9c5225e0d14f1d732bf748cac01de5535f`；
  其中staged/native/unit_cross_frame_opportunities.cpp的SHA为
  `3395bbc20235f7d4b72b0fa43f2829246e7b27e08d36d574cc6d5b01963db9f3`。
- 其独审 `outputs/sprint-20261018-a16/o04-rev3-review/delivery.json`：
  `e911e1e72f16aa04ca8b7f3952e28ad7024c5d675064ef7ae5914dada4ca0a87`。
- 外部封存 `outputs/sprint-20261018-a06/o04-external-final/delivery.json`：
  `4ffbecad64f6ad467c510c977266802a2557d2629614f07984611a78f9a61f6a`；
  `snapshot/native/unit_cross_frame_opportunities.cpp`：
  `e7df9eb3476fe9aa1b801d84866ca35f8f4cff42697c4fb5d078a03587217c9a`。
- 读外部handoff.md/design-and-hooks.md/rg8-fact-gaps.md/h02-budget-reuse.json与原RG8的RP31限定。
  原 `o04/staged` 曾漂移，不能当固定版本；禁止回写或“修复”该历史路径。

## 独占输出

只写 `outputs/external-cooperation/G02-O04-DELTA-REVIEW/` 和
`docs/agent-tasks/sprint-20261018/A16-O04-DELTA-review-handoff.md`。
交逐差异review.md/json、输入/最小hunk对应、可独立运行的纯元数据或源码边界检查。
不改任一作者/已审实现/产品/公共头/预算/台账；不生成第三套检测算法。

## 必审内容

先列出真正新增、等价重写和冲突部分，再逐项裁决；复用原R1/R2的固定证据，不重复810置换。
重点检查RG8限定：wake不等ready；submission→execution不等纯排队；run片段结束非终态；
框架/continuation代次非业务请求/内容代次。缺真实取消生效、安全点、完整消费者及必要收尾，
过期/可删除/替代请求和可省时长必须保持unknown/needs_evidence。

caller attestation、Trace观测、已核源版本和设备部署证明不能互换。候选/模式支持/反证/
可实施/已实施/收益验证分列，不晋升确定因果；原第一根因、影响统计和旧人口不变。
核三检测器、source/执行/资源/请求身份、稳定顺序/去重、预算截断与无双计量。
新共享hook/budget overload若与当前A01 typed host冲突只交精确建议，不复制新预算系统或由JSON授额。

外部O3对象编译及44项测试准备不是完整库/实际原生通过。不得运行旧DLL/编译产品，
将真实新候选所需raw→execute/save/reduce/成本反例明确prepared_not_run。
输出accepted_delta/revise/needs_evidence及可复用精确hunk；不据版本号o04/2自动优先覆盖。
此增量审查不阻断当前3395已审子集；合入取舍和实际原生验收归领航/A01。
按公共密封约定交付即停写，不自派新实现。
