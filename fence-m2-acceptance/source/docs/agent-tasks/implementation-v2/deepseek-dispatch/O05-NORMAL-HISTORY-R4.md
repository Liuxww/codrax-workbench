# O05-NORMAL-HISTORY-R4：仅关闭两个剩余阻塞

同原DeepSeek作者继续，非新研究/新机制。先读AGENTS和原O05任务书；只服务丢帧、启动。
输出仅 `outputs/external-cooperation/O05-NORMAL-HISTORY-R4/` 与
`docs/agent-tasks/sprint-20261018/A06-O05-NORMAL-HISTORY-R4-handoff.md`。
原封版、独审、正式源、RS2、台账和冻结基线只读；公共文件只交精确patch给唯一A01。

## 固定输入

- R3作者delivery `0c1e7bac0ce0a32a71cff4d233655e3ddd4a1511215950812e2e293721cfd98c`。
- 已完成无值增量 `O05-NORMAL-HISTORY-R3-zero-budget/delivery.json`：
  `cbb67e12bdb20c8e0cba55c1ad5f6cfd8af83cfb48b472dbeaa37f7d2971d22a`。
- 新独审 `G02-O05-NORMAL-HISTORY-R3-REVIEW/delivery.json`：
  `fd0f3a82560ae918365b0e855d1591cf60291b95d46e19d03edabf1ac18bcbf3`；
  handoff `1ecb178bcac4809f0e2d8c38caf0c927dcc37d39ce47b258b87059c9c9923199`。
- A00零额度裁决 `O05-NORMAL-HISTORY-R3-zero-budget-decision.md`。

## 仅修两项

1. **unit异常原子性**：两个新后像中unit入口均先apply_commits后构建audit_document；
   独立第610次bad_alloc后文档已变。沿global已正确的顺序，所有可抛的报表构建在提交前完成，
   最后取消检查后才作不抛提交；异常后文档必须逐字节不变且可序列化。
   不把只覆盖global的858次扫掠当unit证明，不新增事务框架。
2. **真实消费者零预算**：无值producer的四个0/1 direct用例已经独验peak0、own0，
   **不要重做**。但相同真实unit/global公共hook仍有长key临时分配：unit4次new、累计128B，
   global3次、累计96B，两者峰32B、own0。先在无许可分支跳过O05可选工作，或使用既有无分配访问方式，
   不在取得额度前作新增的长key取值/查找、复制或构树。检验整个真实hook而非validator函数。
   不插空叶，不修改原候选coverage/missing/capacity/status，不借用其他阶段额度。

原正常性/覆盖/维度不足降级、多归属、签名与候选字段保持的证据复用。
`N01-ALIGNMENT-REDUCE-R2`只恢复8个既有诊断字段，**没有**提供负载/冷热/软件版本事实，
不能因它独审通过就激活O05的支持或反证。缺事实仍为needs_evidence，不称充分检查，
本轮不扩建维度生产系统。

## 最小实际验收

新后像实际O3/Werror编译执行；保留原独审失败和冻结期望，不改探针消除失败。
独立unit异常点前后、unit/global真实公共hook剩余0/1、刚好可容纳报表、取消和候选不变。
真实组合点的源文本/前后SHA/运行路径明确；两份旧patch按当前前像提供精确增量。
同4scope/1024call输入记录局部请求峰值和耗时，不当作进程USS或业务收益。

交付逐文件SHA、真实命令、失败/通过/未跑、实际保存位置/版本和剩余owner；最后双SHA停写。
产品整库、完整CABI/save/report/resume/安装未执行仍needs_evidence；不替换库、部署、开报告或扩题。
