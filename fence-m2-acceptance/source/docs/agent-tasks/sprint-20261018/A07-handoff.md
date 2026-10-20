# 呈证 A07 交接

## M03 报告消费窄切片：实施设计（2026-10-18）

- 领航派发，继承相同模型与推理；只处理 M03 的纯报告消费，不声明整个 P01 完成。
- 已完整读 AGENTS.md、implementation-v2 README/priority-and-depth，核对 D00/D13、P01、架构契约/迁移及现有台账。该文件开工时不存在，无旧交接被覆盖。
- 已查看 git status，保留大量在途成果。四个拟改生产文件只保存前像并在 `outputs/sprint-20261018-a07/m03-report/` 暂存，当前不写生产或公共测试。
- 实际链路：已保存 native analysis → ResultReader / external_report.project_report → legacy_report_adapter.adapt；单帧 `_project_frames` 调 paired_frame_report，再由 static/report.js::frameCard 展示。全正常/完全改善无帧卡片，必须在 `_assemble_report` 的既有 overview 投影全人口摘要，并由 overview.html 展示，不能取第一个 unit 充当全局。
- 纯投影职责：只复制 native 已计算的次数、Running CPU 单次成本、Runnable/等待、delta、可比性与覆盖/引用。只允许显示单位换算；不计算比较、不补零、不造全局人口、不提升因果/根因、不重查 Trace。原首根因/旧 count/order/旧测量文本保持。
- 精确待合接口：已向 A03 请求 `comparison-measurements/1` 和单帧 `work_measurement_comparison` 的字段/实例；未收到前不猜状态、字段或资产可用性。A01 负责 global 有界摘要及真实保存资产引用。
- 前像/真实调用设计：`outputs/sprint-20261018-a07/m03-report/design.json`。
- 验证计划是实际运行暂存投影、真实 Jinja 离线渲染和 JS VM 表格函数，覆盖缺字段/坏 schema/未知/零基线/正常与完全改善；这是报告测试，不冒充原生算法验收。正式合入、构建、端到端及独立验收归领航。


### M03 报告消费窄切片：暂存交付与实际检查

- 交付清单：`outputs/sprint-20261018-a07/m03-report/delivery.json`，SHA256 `0ee099b8f63366abb21d52c5c61cfe4212d595b91ceae5df7bab0e96acf2b46a`。全部生产文件当前 SHA 与开工前像一致；不把暂存标为已合入或整个 P01 完成。
- 实现与精确补丁：`patches/m03-report.patch`，四份 staged 文件和逐文件原始字节前像/摘要都在同目录清单内。只涉及 paired_frame_report.py、legacy_report_adapter.py、overview.html、static/report.js；不改 report.py，不覆盖 static/report.js 的已有在途修改，保持各文件原换行约定。
- 已按 A03 `report-contract.json` 的 `comparison-measurements/1`、`work-measurement-comparison/1` 对齐。单元 binding 保持权威，pair 展示程序生成的 comparison_ref 与 measurement_refs；缺身份仅显示未记录，不生成引用。Global 只展示 native 人口字段和真实 unit 资产引用，不从第一个 unit 或 refs 数推导全局分母/完全改善。
- 真实消费挂钩：`_project_frames` 单帧追加独立 `work_measurement_comparison`；`_assemble_report` 追加独立 `comparison_work_measurements`，原六页、首根因/次序/统计/旧比较文本保留。既有 overview 展示包括正常/异常/识别未知和完整/部分/未测人口；帧卡片分列次数、单次独占 Running CPU、原生差值及两种差值状态，调度等待另列。可选明细省略不能反推未测或正常。
- Root 审查后已修：次数差独立复制，不因 CPU 不可比/覆盖不足被抹去；CPU 成本差只有 native 明确可比且 cpu_per_call_delta_status=observed 才展示。新增数值/容器的窄验证，超大整数、bool、非有限数、错误 schema、坏列表/人口/引用保持不可用；不让附加字段损坏击穿旧报告。没有在 Python 相减/算成本或据计数判根因。
- 实际集中验证：最终13个独占 Python 报告测试通过，`checks-final2.xml` 为13/0失败/0错误/0跳过；真实 Node VM 执行 `workMeasurementComparison` 和 `frameCard` 共19项检查通过，完整 staged report.js 语法检查通过，见 `checks-js-final.log`。
- 实际保存/回读/渲染：合成 native 合同字段，经 write_result→ResultReader→staged adapt→ReportRenderer/Jinja，目标3正常/0异常、基线1正常/2异常且无 frame items，仍展示完整双方人口和6条省略明细。产物 `rendered-all-normal.html`；实际帧卡片 HTML 为 `rendered-frame-work.html`。未打开报告。
- 边界包括：未知不变0、零基线成本缺失、基线独有工作目标0/次数负差、次数+1但CPU成本未知、不可比保留两侧测量、无因果升级、不重读Trace/资产、重复投影不改原对象、原首根因/旧结论模式不变。
- 保留首轮：沙箱临时目录 WinError5 工具输出；当前用户首轮10通过/1失败（默认旧DLL Conclusion ABI），`checks-user.xml/log` 未覆盖；显式6c候选11通过及后续13通过均保留。未改 ACL 或默认库。显式6c仅验证既有原报告结论身份接缝，M03新字段仍为合成输入，不构成 M03 新 native 算法验收。
- 局部成本：128帧带单工作行、62838字节合成摘要，100次纯投影，tracemalloc开启时平均约6.93ms/次、Python分配峰值156936字节；精确输入大小/耗时见 projection-cost.json。它不是进程USS、原生耗时或4000份达标依据。
- 待领航：CAS合入、A03/A01新候选真实生成字段后的端到端/独立验收。Global若转为逐 unit_summary，应再按精确字段做窄消费追加；当前明确不把单元引用当完整全局摘要。无部署、服务重启、默认库替换或真实效果声明。A07停止写入，后续仅按领航再次派发返工。


### M03 报告窄返工 revision2：实施设计

- 沿领航再次派发，只延伸首版四文件；所有改动独占暂存于 `outputs/sprint-20261018-a07/m03-report/revision2/`。首版 delivery.json 的 `0ee099…`、四份 staged、13项最终XML及19项JS记录完整保留，不覆盖旧收件证据。
- 输入是 A03 新冻结 `source_refs/observation_refs`、权威 `pair_comparisons`、两个 delta 状态、逐单元 `unit_summary`，以及只有原生 source-disjoint proof 才给出的 global population。报告不自己相加 unit_summary，不从资产可用性推断测量完整性。
- 额外核到正式发布的 prepared frame 路径：frame_explanation_assets.prepare 直接调 `_report_profile/_project_frames`，external_report 命中 PreparedReportFrames 时不再调 `_project_frames`。因此精确接缝放在现有 `_report_profile`，建立仅由已保存原生字段构成的临时索引；prepare 与 adapt 同用。`_assemble_report` 明确排除内部索引/摘要键，防止索引泄漏或重复发布。没有接管第五个生产文件。
- 解析既有引用按 comparison_ref 或 `(真实source_id, observation_id)`，要求唯一且原生全局 `target_reference_status=unique`；原生歧义、缺源身份、缺比较引用、缺摘要/省略、基线身份冲突均显示不可用，不选第一条，不重新配帧。旧结果缺新合同则不增加字段；原首根因、计数与排序不变。
- 现 overview 可读逐 unit 测量人口/覆盖及有界典型差异；帧卡真正消费 global 已保存 pair，而非仅展示 unit 引用。全局来源互斥证明缺失时保留总体未知，仅展示各单元；已有 native checked 总计只原样复制。正在完成新增集中检查，最终凭 delivery-2 交接，不以本设计段宣称合入。


### M03 报告窄返工 revision2：交付与集中验证

- 新清单 `outputs/sprint-20261018-a07/m03-report/delivery-2.json`，SHA256 `a0a641c7430e2f4ed69c493f497d8bf427a3270a7b626f252df56e396e8a3403`。完整补丁为 `revision2/patches/m03-report-2.patch`。四个生产前像/当前 SHA 全相同；新 staged 后像与原换行约定均已固定，没有写生产。
- 首版 `0ee099…` 及其四份 staged 和全部登记产物逐项摘要不变，证据 `revision2/first-delivery-preservation-check.json`。旧13项/19项记录没有覆盖，新旧成果分开登记。
- 新集中检查最终 **21通过 / 0失败 / 0错误 / 0跳过**，精确物理文件字节对应 `revision2/checks-2-physical.xml/log`。首轮20通过、新增实际adapter同observation不同source后的21通过均保留在独立XML。JS既有助手/真实帧卡19项，加保存后global帧卡实际执行8项，共27项；完整report.js语法通过，日志见新清单。
- 新实际链路：合成 global native 合同→write_result→ResultReader→adapt→Jinja→真实Node frameCard；另实际执行 prepare(PreparedReportFrames)→external_report.project_report命中 prepared rows→Jinja。固定比较引用、真实 source/observation 键和 native call_delta 均到达帧卡。发布 report_layout 不含内部索引或测量摘要键。
- 正反例包括：相同 observation ID 不同 source 在真实adapter各得自己的4次/9次工作行；同源重复/原生ambiguous不选first；缺源/比较引用/省略摘要/基线冲突显式未知；有 proof 的原生总体只copy（用与unit sum不同的值证明Python不相加），无proof总体未知但每unit覆盖与计数仍可见；资产不可用不伪称可追踪。新合同缺失则旧字段保持不增加。
- HTML产物 `revision2/rendered-global-summary.html`、`rendered-global-frame.html`、`rendered-global-no-proof.html`、`rendered-prepared-publication.html`；没有自动打开。原根因“work高负载”、旧结论模式和原统计装配未变。
- 局部成本绑定最终paired_frame_report源SHA：128帧明细、16典型pair、每轮128次ID查询，74638字节输入，100轮在tracemalloc开启时平均 **9.89ms/轮**、Python分配峰值 **333960字节**。可复现脚本 `revision2/measure_projection_cost.py`，实测 `projection-cost-2.json`。不称USS、原生提速、端到端或4000份达标。
- 原生说明：报告测试只对既有结论身份接缝显式绑定已验6c，M03新字段仍为受控合成输入；不以旧DLL或纯报告测试冒充M03 CABI算法完成。A03最后稳定typed producer副本待其直接交领航，未阻塞报告交付；fresh candidate实际原生→报告及独立验证仍由领航集中完成。
- A07已完成本次唯一窄返工并停止写入；未开展其他P01能力，没有部署、默认库替换或服务重启。
