# G02-VERSION-R2：版本验收用例局部返修

先完整读本目录README。任务是修验收用例自身接线，不修改分析产品或新增比较算法。
内部A13修复会话已停止且no_changes，不会与你重复实施；其partial-handoff仅未批准建议。

## 固定输入

- `outputs/external-cooperation/G02-VERSION-CASES/delivery.json`：
  `36d6005149db7cd73acf94091f85c6ea3a0e4ea50e7bf6f9c5f6517ed164c158`。
- 独审 `outputs/sprint-20261018-a16/external-cases-review/delivery.json`：
  `d03ee993243eafe0541d032d6fc1031acf8a7d5acbf1d0c839b5b7a679e0b4f1`；读其review.md/json中VERSION部分。
- 实际旧代码/输入 `tests/g02_external_version/`，只读；原11场景、20输入检查、8原生组均保留。
- 原A13停写：`outputs/sprint-20261018-a13/external-case-repair/partial-handoff.json`，
  `baca4b22acbb909caf3093004765a8d587747e0a562de44938c46882245b7455`。

## 独占文件与接口

只写 `outputs/external-cooperation/G02-VERSION-R2/` 和
`docs/agent-tasks/sprint-20261018/A16-VERSION-R2-handoff.md`。
staged只镜像 `tests/g02_external_version/` 中必要文件；原目录和原freeze全不改。
不写平台组、公共conftest、native/src、公共候选绑定实现或别人的handoff。

生产/消费是已有合成输入→正式manifest/operations→native_unit.execute/checkpoint/reduce→ResultReader。
保留实际调用，不能新增总返回prepared/pass的壳或手工构造最终analysis冒充原生结果。

## 实施要求

1. 修VERSION-R1：trace域操作窗约0.09–0.2秒，而raw帧约5秒，二者不相交。
   从合成raw生成器独立推导操作时间/单位并建立正负边界；不从待测输出反推期望，不改产品时钟。
2. 修R2：V07缺measurement的场景必须有真实缺测前提及对应null/unknown/不可比断言。
   不能用“全非null”检查覆盖缺测，也不能删去缺测场景、过滤未知或填0。若产品接口确无必要事实，
   列具体未决，不伪造结果。正常基线/0异常/基线0继续按原语义检查。
3. 修R3：V08声明的三个operation必须实际进入analyze_formal所用manifest/正式装配，
   验证多用例、多execution、目标AB/基线AB及重复/顺序变化，不能只在fixture里保存未调用列表。
4. R4公共候选绑定由领航/A01负责。保留既有失败关闭及原23源冻结证据，给精确的消费点和
   所需Python/原生/报告path→SHA清单；不发明lead-approved标志、不提供ignore/allow_drift，
   不永久强锁旧源冒充未来新候选可运行。没有真正绑定时原生明确未运行。
5. V09删raw后恢复须核真实恢复资产前提；无恢复资产不得声称“不重解析也恢复成功”。
   缺证据状态保持，不能扩大本任务去实现产品恢复能力。

## 检查与交付

在独占目录运行修订后的输入/生成器/正式manifest装配检查和时间不相交反例、缺测/操作传递反例。
保留原独立期望/断言语义；输入修正需逐项说明依据与旧新hash，旧语料和freeze仍保留为历史。
若生成派生freeze，只绑定派生输入，不重生冻结业务输出或覆盖原freeze。
8组真实原生链、安装态与性能本阶段仍prepared_not_run；旧DLL不能替代。
验收要求是三个本地缺陷真实修复、调用链可追踪、来源/恢复未决明确、独立复验可执行。
按公共密封约定交付后停写；原独审者复验，不自行接平台或公共绑定工作。
