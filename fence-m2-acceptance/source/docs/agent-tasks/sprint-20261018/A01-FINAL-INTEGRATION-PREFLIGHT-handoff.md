# A01-FINAL-INTEGRATION-PREFLIGHT

只读预检已完成并停写，**未获正式合入授权，未修改正式源码、未构建**。本任务没有复验本人交付的candidate-source-binding。

产物：`outputs/sprint-20261018-a01/final-integration-preflight/preflight.json`含全部固定输入、逐target当前SHA、原始前像、每层前/后像、最终staged来源；`targets.md`为46项全SHA表。复用已有`checks.json/overrides/composition.json/reuse_exact`记录，只做只读组合审计，未重跑会写作者包的prepare脚本。

## 当前合入条件

**46/46可从精确原始前像CAS；0当前源码冲突，0覆盖层断链。** 分布：native15、src9、tests20、scripts1、pyproject1。新增目标仍不存在，符合其null前像；已有文件均匹配既有预期，不能因此省略真正写入时的再次CAS。

建议最终来源顺序（不是本轮执行授权）：

1. REV2 `aa451841...`的37个目标为基础。
2. REV3 `d1752627...`只覆盖8193 fixture；V05 `6d5ec102...`覆盖unit_population并加3项验收文件。
3. H02-R2 `b6737008...`的3个后像已经与REV2中的对应字节相等，登记为已含，**不要再次以旧H02前像应用**。
4. V02 arena `82850be3...`独立覆盖unit_investigation，新增2个验收文件；不接旧lazy/streaming提案。
5. UIRT base `3593f08e...`只精确复用cpp/h；UIRT rev2 `07f298b3...`选用修复后的typed fixture。独审`a6622095...`固定输入及全部列举证据物理匹配。
6. optional-budget author `ec6d2e20...`的7个最终覆盖使用其现成staged；独审`cdc7472f...`为accepted_staged，7对前/后像与作者逐项相等。单元/全局私有原生probe继续从作者目录运行，未擅自添加为正式目标。

选定的每个最终target/staged路径及完整SHA均在`preflight.json.targets`；覆盖链保留所有历史中间像。没有重新实现任何业务算法或复制整份外部共享文件。

## 输入和已知历史变化

10份固定交付SHA均匹配；其可列举的物理证据逐文件核对。UIRT base的旧handoff因rev2明确append已变化，现值精确等rev2登记的新handoff SHA，作为唯一已知历史追加单独记载；没有把该例外扩大到源码或其他封存文件。optional-budget的7项独审接收仅为staged源码接缝，不等于构建、预算计量或原生结果已通过。

不在46项写集中的历史guard `native/unit_scopes.cpp` 当前SHA仍为`bd96643e4a1a43e581c78c8346df6570db50edbe33f3882257fc99bc43594769`，与原guard相同；只读观察，**不覆盖RS2或其他在途文件**。

复现命令（只读正式树，仅重写本预检目录）：

```
runtime/venv/Scripts/python.exe -S outputs/sprint-20261018-a01/final-integration-preflight/preflight.py
```

原始首次尝试保留为说明：UIRT base旧handoff SHA不等当前值，随后按已固定rev2的append后SHA作精确历史分类；没有修改作者产物、代码或断言消除该差异。

## 等待项

- **领航核齐所有写者stop证据并明示正式合入授权。** 本预检只保存看到的writer-status，不替领航作全局停写裁决；H02等人工停写证据仍由领航掌握。
- 正式写入前逐target再核当前SHA，只对预期前像或已有已选后像处理；任何新漂移立即停止该目标，不能覆盖用户/其他会话成果。
- 独立验收candidate-source-binding由其他审查者完成；本预检不自验、不将其当作原生证明。
- P01 R3副本返修不作为C++构建前置；最终报告消费者与执行源绑定须等R3停写后再冻结。
- 新候选实际构建、原生/恢复/完整输出/成本验收均尚未执行。WAIT早期hook、已撤回UIRT hook、未接收O04后续delta均不在本次选集。
- `outputs/sprint-20261018-a01/final-integration/delivery.json`本轮仅检查不存在，**未创建**。正式合入与该交付由领航后续授权后执行。

本轮只写独占预检目录和本交接；没有发布、替换库、重启服务、修改原台账或进入下一任务。
