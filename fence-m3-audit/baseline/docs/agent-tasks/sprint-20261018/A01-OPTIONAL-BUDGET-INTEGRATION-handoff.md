# A01-OPTIONAL-BUDGET-INTEGRATION

交付范围：仅 `outputs/sprint-20261018-a01/optional-budget-integration/` 及本独占交接。真实 C++ host/copy 接点已写入私有 staged 与精确 patch，不是仅计划；未正式合入、构建、DLL 执行或部署。本任务不宣称 R12-UIRT/WAIT 全部完成。

## 设计、文件与真实接线

七覆盖文件：native/analysis_unit.cpp、unit_population.cpp、unit_work_evidence.cpp、unit_work_evidence_budget.h、unit_startup_observations.cpp、src/perfsage/vnext/build_native.py、pyproject.toml。绑定固定 A01 REV2，叠 REV3 fixture、REV4-V05 population（前像 df8c3b4d…）；UIRT 原 CPP/H 及 rev2 修复 fixture 从封版产物原样复用。所有精确 SHA/patch/组合清单见 bindings.json；不替换其他 owner 文件。

unit 正式函数 execute_unit 的原 M02/M03→U02→O04→R13 段原输入原顺序保留，collect/project 各一次。真正的 project_work_evidence 输出 own 与 prior/O04/R13 组合后，调用 append_completed_render_ui_rt→既有 project_render_ui_rt_evidence。无真实 own 则传 nullptr，先取消检查再拒绝；不读 JSON 授权、不预留新独立 cap、不截断/重跑旧 U02。原 analysis/receipt 两份 summary 已固定，新附件才在实际余量内追加。

global 同实现增加 trusted typed completed 输出：原 reduce_work_evidence 实际 own→O04→R13→外层 H02 additional，header 不双加。三参数旧 API 委托四参数窄重载，旧行为/ABI/schema不变。O04 使用完 work_summaries 后移其 Value 到 reduction，防止两份预付之上再留第三棵 U02 树，不改变两个完整 summary 内容或旧消费者准入。

复制前跳过 render_ui_rt_evidence/render_wait_chain：embedded resolved、matching legacy business/contract/row、legacy startup calculation/receipt、derived checkpoint investigation 投影、compose 的首份分析。原 verified file 输入仍原验证后移动，不绕过来源核验。embedded 重复校验借原输入 inner receipt/analysis，保持 fingerprint→receipt→analysis、outer wrapper 不参与 inner 身份及 missing/null 区别。V05 的借用/first-accepted/32 份取消点、R13 placeholder/原 legacy trim/actual sizeof 均保留。未先复制再 erase。

## 版本、边界和未决

O04 固定 3395…，不混外部新 delta；V02 arena 包原样独立不重做。U02 原实现全部字节保留，仅尾部加窄 clone helper；解析/事实/缓存/首根因/计数/人口/正常基线与查询/额度上限不改。UIRT 输入输出仍 render-ui-rt-evidence/1、既有四参数签名。新增 completed 是原生 host 端口，不是报告或保存字段。

按 A00 核准：global 只安全裁剪和输出 typed 完成账本，不造全局 UIRT 文档。`U-UIRT-GLOBAL` 待 A10/A07/A00 对齐输出引用合同；这批新增局部证据在 unit 资产可保存，但 global 报告目前不呈现，未知不变正常。WAIT-IR01 未关闭，无真实授权继续 default-deny；晚期稳定 selected-record locator/lifetime/typed host 归 A10/A01，不新查询/不重跑 solver/不猜 token。

## 实际检查与未跑

prepare.py 精确组合完成；check.py exit 0，53 项纯 IO/源码/逐 patch 重放/AST 检查通过。第一次检查器闭括号切片误选的失败保留，修检查器而非业务/冻结断言。原 CPP 尚未编译，不能把这些检查称原生验收。

两个 prepared_not_run actual-TU 探针在 tests/：unit 真实 host/U02/UIRT 的全 summary、128 来源、余额/缺授权/取消；global 实际 legacy/归并、未知不归零、重复原输入、wrapper/null、2MiB 旧附件复制前跳过（operator new 监视）。不调用 Python 数值 oracle；最终须新候选 actual TU/对象，排除重复主 TU。原7/44、UIRT、REV3/V05及实际成本/内存/保存恢复仍待集中验证。暂未 measured 性能，copy 只是与原遍历融合的线性过滤，不据此宣称收益。

未写正式源码/默认库/服务/台账/他人交接；RS2 所有权保留。最终 files 字典、交接 SHA 与 writer-status 双 SHA 绑定后停写，不自动下项。
