# A16：A01-BATCH-PREP-REV2 独立审查

## 固定输入与审查边界

任务为 `A01-BATCH-PREP-REV2` 的独立工程审查，作者与审查者分离。
输入仅采用 `outputs/sprint-20261018-a01/batch-integration-prep/rev2/delivery.json`，
SHA256 `aa451841ab95f6669db23b1cec6b4f2955b4f6d6d938f5a2ccebe0e16cb74eaf`。
作者唯一 handoff 为 `A01-BATCH-PREP-REV2-handoff.md`，绑定摘要为
`fa5d3700addcdd5d73251a4c7a6e9b63d8c228c3088b461417d32263d07c9d15`；
作者 `writer-status.json` 为 stopped 并绑定上述 delivery。

已读 AGENTS、当前 ledger。台账已较作者开工快照前进，不将其追加协调记录误作
生产源码前像冲突。所有实际目标的前像仍按作者封存值物理核对。
本次只写独占审查目录及本文，不改作者/生产/台账，不复制其它任务，不构建、不加载 DLL。

## 裁决：revise（测试输入修订），原生未验

没有用 240 项机械检查或准备好的测试数量代替原生验收。物理来源与本次所审
host/seen 接缝可保留；当前整份交付需要下面的 R1 修订，不能整包标 accepted_staged。

### R1：8193 个“合法单元”用例并非合法输入

位置：封存暂存文件
`staged/tests/test_native_startup_host_replay_a01.py::test_more_than_8192_unique_legal_embedded_units_are_not_a_main_unit_limit`。
循环初始化 `payload={}`，首份仅追加 `startup_calculations`。每份均没有
`payload.schema="native-analysis-unit-population-receipt/1"`。

同一封存正式代码 `staged/native/unit_population.cpp:4067` 在原有顺序上无条件验证该字段；
第 1 个单元将抛 `population receipt payload has an unsupported schema`，所以不可能到达
用例的 `unit_count==8193` 和未知计数断言。此结论来自实际源码控制流，是静态反例，
本次没有调用原生或声称拿到真实异常收据。

交 A01 只修自己的新增测试 fixture：使用正式合法的最小 population payload，保持 8193
个不同单元及首份 R13 记录，保留原 unit_count/未知完整性断言，不改正式 reducer 验证。
在后续统一候选上实际运行此用例；当前不称新增 8 项 C ABI 通过或全部可运行。

## 实际物理检查

独立程序 `outputs/sprint-20261018-a16/batch-rev2-review/review_files.py` 实际执行成功；
`physical-checks.json` 为 errors=[]。

- delivery 的 **121 项 path→SHA256** 全部物理一致；37 个暂存目标摘要一致。
- **30 项 source_guards** 一致，其中包含额外保护的 unit_scopes.cpp；其余 8 个新增测试目标
  在生产树确实不存在。目标与 guard 的集合差异已逐项保留，没有把 30+8 误称 37 个不同目标。
- 暂存 Python 做 AST 解析；无 pytest collection、测试执行、C++ 编译或 DLL 加载。
- O04 只消费 `3395bbc20235f7d4b72b0fa43f2829246e7b27e08d36d574cc6d5b01963db9f3`
  及独审 `e911e1e72f16aa04ca8b7f3952e28ad7024c5d675064ef7ae5914dada4ca0a87`。
  固定恢复件已核，不读取漂移旧件重造结论，也不重复 O04 原生裁决。
- R13 原作者 cpp/h 覆盖摘要与本批暂存一致；两个 typed 源文件
  startup_evidence_boundaries.cpp、repair_boundaries.cpp 与作者修订字节相同。
  原 5 项 C ABI 测试的差异仅为本地 fixture 导入路径及固定模块摘要校验，没有删除行为断言。
  原 5 C ABI、14 typed 和新增 8 C ABI 均保持 **prepared_not_run**。

## 生产接缝静态核验

1. typed 授权来源：`startup_host_grant` 由宿主代码依据原注册文件验证路径、真实
   manifest_sources/references 数量及实际 work_summary_refs.capacity 计算。
   startup schema 仅探测是否记录，不读取 saved JSON 中的字节数或布尔值作为授权。
   collector 接收宿主 enum；分配前核实 `sizeof(Table)+sizeof(Collector)+96`，设置 own 后
   才 make_unique。公开 enum 自身不证明事实/来源，归并仍经过原主验证。
2. 保守未来上界：M02/M03 各 512KiB，U02 固定 header、真实引用表、Value slots 与
   原 1MiB serialized cap 的 6 倍上界独立核到对应生产 meter。
   完整行 12288 与至少 2048 serialized 的比值不超过 6；缺记录 1024/256；normal 文本
   额外内存不超过两倍原字符且 escaped 占用不小于字符。没有假定无条件 64KiB 空闲。
   这些是源码约束核验，真实 ABI sizeof/容量峰值仍待原生探针。
3. 一次记账：R13 表 own 经 M02 consume 的 host prior、M03 prior、U02 prior、O04 prior、
   R13 merge 与外层 H02 逐次传递；M03 临时 prior 的 work ref 表在后续 U02 own 归还为
   同一份实际所有权，未重复加入 completed。H02 header 已在 prior，pair own 另增。
   此核验只证明所审调用参数链，不代替实际驻留/临时副本测量。
4. 无 R13：collector 在未发现记录时直接返回，表不分配，不新增审计字段；无预扫描。
   字节一致及零新增 heap 分配尚未执行验证，不能据源码判断写成实测通过。
5. primary seen：SavedUnit 布局不变；只有 startup 且已记录 R13、保守 grant 不能成立时
   才预扫描。字符串借用原 key，数字/bool 调用原 first_string，未加 256 字符主业务上限。
   空 fingerprint 仅作未验证占位，主循环仍在原位置先验证 schema/identity/payload，
   再核冲突，后续 source ownership 与 payload schema 保持原位置；占位在成功返回前核全填。
   其它 seen 消费者位于主循环结束后，没有向人口/进度暴露未验证占位。
   重复、冲突、第一错误、取消及长 key 的实际行为仍需同候选运行。
6. R13 借用指针的 owner 为不可变 resolved_value，collector/table 生命周期覆盖 merge；
   没有第二套 Value/receipt/身份表或 SavedUnit/WorkRef 布局扩张。
7. R12 公共 hooks 仍 pending。UIRT after-completed 顺序候选与 WAIT 宿主预算接点
   未进入当前生产组合；不将其单独新审查结果、H02-R2、C11、V03 混入本批 37 目标。

## 后续与停写

责任人 A01 修 R1 新测试并提交新的独占 revision/摘要，不改本次 aa451841 密封。
A00 接收后安排修订复审；所有 writer 停写后，由 A01 统一新候选，A16 独立原生验收。
真实工程剩余包括原 5+14、新 8 C ABI/实际 TU grant 探针、无 R13 字节/分配、重复/冲突/
错误顺序/数值 bool/4096 字符 key、in-flight 预扫描取消及局部成本。不能用旧 DLL 补位。
本次审查密封 path→SHA256 manifest，delivery 和本文由 reviewer writer-status 双绑定后停写，
未自行派发下一项，不发布或修改真实业务应用。
