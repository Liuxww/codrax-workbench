# SINGLE-FRAME-GAP 独立只读核对

结论：P01 GC名字闭集、P02独立STW事实未满足；P06严格JIT主体**已经正式源码接线**，不要重复派JIT引擎重写，剩余旧generic候选识别/计量一致化。精确行号与现有producer→consumer见 `outputs/sprint-20261018-a16/single-frame-gap-review/review.md`。

另发现明确控制流：mechanism_investigation.cpp::gc只在waits为空输出executing，同一scope既wait又GC Running时压掉已算exec；为源码反例而非已跑原生失败。建议原owner按独立业务修正核准/实测，保首根因/阈值/预算，不改冻结基线。

public JIT完整method/kind/dex、同线程、完整调用、Running并集已有EvidencePacket→absolute投影→supplementary正式消费；TrimMaps无独立标记不造新结论。UIRT当前optional-budget仅四个绘制阶段的候选接线，不补GC/STW/JIT；global UIRT/WAIT仍pending。既有方案配方和project_optimization_advice实际调用是候选/方向，不是实施或收益。

仅AGENTS/架构/priority/ledger/RP28/RG7及实际源码读取、少量源SHA封存；0开发/构建/native/DLL/服务/大规模脚本。不改生产、ledger或旧交付。new delivery/files字典与本handoff双SHA密封即stopped，不自派后续。
