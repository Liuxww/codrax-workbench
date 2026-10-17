# Luna 研究成果

这里保存 P5/P6 知识演进使用的研究交付物，与运行时已批准的知识包区分。移动时保留原始文件内容；各包中的历史路径和描述保留为当时的记录。

| 研究包 | 内容与状态记录 |
| --- | --- |
| [R01 绘制与呈现](luna-r01-render-presentation/README.md) | 执行链、机制、固定源码、测试向量；审查记录为 `codex-review.json` |
| [R01 补充研究](luna-r01-render-presentation-followup/README.md) | 机制补充与剩余缺口；接纳边界见 `codex-implementation.json` |
| [R03 FFRT 生命周期](luna-r03-ffrt-lifecycle-research/handoff.txt) | 生命周期机制、可观测性矩阵、原生向量与实施记录 |
| [R03 FFRT 端点](luna-r03-ffrt-endpoint-followup/handoff.txt) | 端点输入契约、机制补充与实施记录 |

原来的项目根目录 `luna-*` 路径统一增加 `docs/research/luna/` 前缀。原始研究中的旧路径按这一映射查找；维护记录中的历史文字不重写。

研究、源码核验、行为验收、审批和运行时发布是不同阶段。源码有依据或存在实施记录，不表示整包机制已通过独立验收，也不自动批准部署。当前门禁以 [架构契约](../../architecture-v1/contracts.md) 和各包审查／实施记录为准。
