# A16-RG8-A10-R2 独立复审交接（G02-RG8-A10-R2-REVIEW）

## 任务与边界

- 任务：`docs/agent-tasks/implementation-v2/deepseek-dispatch/G02-RG8-A10-R2-REVIEW.md`，
  SHA256 `c024ae536129be0b0a83e65f126b2911805e1ae4259ab3e9394fcaaa84883e8c`。
- 只审 A10 的 `RP29.F01`/`RP29.F03`/`RP30.R02`/`RP30.R03` 返修与 `RP30.R05`/`RP31.P05`
  补证；不重做 RP01–RP32 初始探索、不重写 RG8 原裁决、不激活在线规则。
- 固定输入五件 SHA256 全部匹配：revision.md `0bad69ce…`、costs.md `f171812d…`、
  final-check.json `5d474cf1…`、source-receipts.json `97bdbc20…`、probe-receipt.json
  `8216fa14…`；另核 RG8.json `282de1c6…`、A10-RG8-revision.json `6b1a493a…`。
- 复审者与 A10 作者分离。未写产品/原生源码、公共头、契约、UML、ledger、原 RG8、作者材料、
  研究库/注册表、冻结基线、报告或部署；未运行 exe、未重编译产品/探针、未做设备/真实 Trace 采集。
- 只写 `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/` 与本文件；完成即停写。

## 总体裁决

| 提案 | RG8 原裁决 | 复审裁决 | 限定说明 |
| --- | --- | --- | --- |
| `RP29.F01.image-decoder-trace-identity.v1` | revise | **accepted（研究，限定）** | 方向/pre-density/三轴/反例设计/成本否定成立；严格解析器与生产列未实现 |
| `RP29.F03.texture-upload-caller-witness.v1` | revise | **revise（窄口径）** | 准备≠上传成立；发射名缺 `uploadHardwareBitmap`、GL worker 无 marker、"实际名称"仍属自造探针推导 |
| `RP30.R02` | revise | **accepted（研究，限定）** | ABI2 内核算例/marker_calls/union/unit_cost=null 成立；业务执行身份与其余反例未实测 |
| `RP30.R03` | revise | **accepted（研究，限定）** | 四单元拆分/两路准入与生命周期/13 条表成立；两入口替换等价留实现 |
| `RP30.R05` | needs_evidence | **needs_evidence**（来源/版本部分接受） | 42 符号来源/版本/语义/清单统一成立；发射、构建映射、捕获、旧 ID 变更未决 |
| `RP31.P05` | needs_evidence | **needs_evidence**（kernel/Store/成本部分接受） | 固定 kernel 事件语义/共享 IRQ/缺端点/Store 缺口/逐行成本成立；设备 driver 映射与动作未决 |

无 `rejected`；无确定根因、可省时长或收益；`32 份来源`/`42 符号`只是覆盖清单，不是机制已实现。

## 独立核实结果（32/32 通过）

运行命令：
`runtime/venv/Scripts/python.exe outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/verify_evidence.py`
→ `{"passed": true, "failed": []}`。

1. **固定正文**：32 份 `verified-sources.json` 来源逐份重算 Git `blob <bytes>\0<body>` SHA-1、
   SHA-256、字节、行数，全部与收据一致；26 份有归档 GitHub `commit:path` 元数据（sha/size）
   同时一致。另 6 份（TraceUtils.h、kernel/irq/handle.c、include/trace/events/ipi.h、
   arch/arm64/kernel/smp.c、JSONTokener.java、MessageDigest.java）树元数据未归档，正文/哈希独立
   重算通过，路径绑定只由 Gitiles 抓取脚本+收据支持，记为审计缺口而非失败。
2. **锚点**：`source-anchors.json` 的 139 行全部存在且非空；82 个关键"行号+文本"断言全部成立
   （F01 1857/1861/1864/1865/1952/2117/2144；JNI 251/258/357；hwui 477/485；
   F03 79/171/188/189/200/219/225/247/248/266-271/442-470；Trace.h 20/36/39；
   TraceUtils 48-57；cutils 158/161；irq.h 53-100/128/142/156；handle.c 147/157/158/159/166；
   softirq.c 552-554/694；ipi.h 19/26/27/38/108/124；smp.c 760-763）。
3. **生产代码**：30 处命名行断言成立。R02 保留 `emit` 并集/`markers.size()`、`record` marker
   索引与状态交集、ABI=2、rule-major 顺序；R03 A 路 13 static regex+`stack&&original.closed`，
   B 路 13 work_rules+`non_stack_marker`/`marker_complete` 缺省 true/`thread_id` 缺省 tid，
   逐调用 `patterns.emplace_back`、独立 IPC regex；P05 `fact_store.cpp::Builder::event`
   仅 family/cpu/vector 配栈，保留 10 字段但不保留 IRQ name/ret，未配对端点记 issue；
   `CompactRows::append` 为 8B bits+1B type；`unit_sources` 声明
   `interrupt_payload=not_exported_as_queryable_rows`。
4. **A10 收据自洽**：probe 9 个生产输入现值与 `source_before` 全等，
   `production_sources_unchanged_during_probe=true`，build/run 均 0，exe SHA 匹配；
   `probe.stdout` 逐行解析与 `probe-results.json` 完全相等；首轮 32B 未归零+断言失败保留在
   `attempts/1/`，未被后续成功覆盖；两份宏 IR 目标三元组为 aarch64/armv7 Android，receipt
   字符串确在 IR 中；`final-check.json` 的 70 个制品 SHA 全部重算一致。
5. **RG8 绑定**：A10 嵌入的六行 `input_review_row` 与 RG8.json 最后修订的 decision/owner/
   作者双产物 SHA/required_revision/missing_evidence/reason 逐字段相等；RP29/RP30/RP31
   作者 .md/.json 当前 SHA 与 RG8 绑定一致。
6. **符号清单**：42 条、唯一符号名、`json:40`/`md_only:2`、41 present + 仅
   `MessageDigest.doFinal` absent、42 条 `online_admitted=false`、42 条文件内显式发射为空；
   全部声明/出现行含符号；`MessageDigest.java` 确无 `doFinal`，`update/digest` 走
   `engineUpdate/engineDigest` provider 委派。
7. **成本算术**：`probe-results.json` 与成本件逐值一致；1024 行摊销 124.56/178.25/475.44 B/行，
   增量 53.69/350.88 B/行；96B/16B/24B/32B/40B 与 1,310,876 requested bytes 均为实测；
   明确否定"单条≤192B/96B 行=总量"。

## 逐项结论与精确未决项

### RP29.F01 · accepted（研究，限定）

- 已接受：Java 外层 `ImageDecoder#decodeBitmap`（1857）→ ID#（1861）→ `computeDensity`（1864）
  → JNI（1865→1676）方向；1952 `setTargetSize` 在 ID# 之后；2117-2123 仅 desired≠encoded 写
  dw/dh；三轴完整性、候选/父段规则、六个反例设计与成本否定。
- 未实现：严格共享 C++ 解析器/新列/候选索引、source/execution 代次、预算/取消/恢复绑定。
- 精确问题：正文发射名清单未列 hwui `extractGainmap`（504 `ATRACE_CALL`）与
  `getGainmapAndroidCodec`（508 `ATRACE_NAME`），虽然 `source-anchors.json` 已列 504/508；
  需明确 gainmap 子段是排除、单列还是并入 decode 汇总。
- 交还：RS2-3 `unit_image_solution` 经 A00/A01 共用组合点实现；A05/F02 消费三轴；
  A17 登记设备 build 映射。

### RP29.F03 · revise（窄口径）

- 已接受：442-475 准备/分配可早失败（449-451、463-466）且在 470 才上传；219-225 fence
  非 satisfied 只记录错误仍可能 return true；Vulkan 247-248 lambda=`operator()` 不唯一；
  Trace.h 39/36/20 与 cutils 158-164、TraceUtils 48-57 的宏/tag/256B 事实；成本/等待分轴、
  不估 GPU。
- 需返修：
  1. 发射名漏 `AHBUploader::uploadHardwareBitmap`（77-84，79 `ATRACE_CALL`）。它覆盖
     `beginUpload()`、`onUploadHardwareBitmap` 与 `endUpload()`，是 GL/Vulkan 共有的上传外层，
     应单列并归为"上传请求/调用方阻塞"，不是准备。
  2. GL `runSync` lambda（189-214）内无 `ATRACE_*`；只有 Vulkan lambda（247-248）有。
     188 "CPU -> gralloc transfer" 在调用方线程，覆盖 runSync+219 等待+223 销毁，不能当
     worker CPU。需明确 GL worker CPU 无 marker 可得，或改用上传线程调度/其它事实并保留 unknown。
  3. `macro_probe.cpp` 只编译同名合成函数，未编译 AOSP `HardwareBitmapUploader.cpp` TU；
     "实际名称"应改为"宏展开推导名"，设备 compiler/build-id/capture 继续 unknown。
- 交还：A00/A01 证据 producer、A05 动作门、A17 构建/采集登记；本窄返修无需新原生构建。

### RP30.R02 · accepted（研究，限定）

- 已接受：真实 `supplementary_work.cpp` ABI2 内核四例（[0,10)→1/10；加[2,8)→2/10；
  [0,2)→1/2；[3,7)→2/6）；`marker_calls` 与状态交集并集语义；`unit_cost=null` 及九项前提；
  10→5 不是单位成本改善；未改产品字段/规则。
- 未实现/未测：同质完整业务执行身份、inclusive/exclusive、规模单位、覆盖人口、同代次；
  递归/裁剪/异负载/缺覆盖仅 design fixture。
- 交还：A03/M03/RP16 与 A00 计量合同；A05 不得据当前 calls/union 生成动作或收益。

### RP30.R03 · accepted（研究，限定）

- 已接受：四变化单元不捆绑；A 路 13 static regex+`stack&&original.closed` 与 B 路 13
  work_rules+`non_stack_marker`/`marker_complete` 缺省/`thread_id` 缺省各自保留；
  抽字符串表不减少 2917 的 260 次构造；缓存模型 13 次构造/353 分配/16560B 保留，换掉重复构造；
  两模型同 1040 搜索/60 命中；未改源码/未重录基线。
- 未满足（留实现）：真实两入口替换的行为/数值等价与不完整/async/错线程反例；regex 缓存
  生命周期/并发/取消；字符串表与索引全量驻留；IPC regex 未纳入模型（A10 已声明）。
- 交还：RS2-2 `analysis_evidence`、RS2-4 `unit_supplementary_explanations`，经 A00 函数级交接；
  低门槛计数/收紧 supports 各自另立业务提案。

### RP30.R05 · needs_evidence（来源/版本部分已接受）

- 已接受：42 符号固定 commit/path/blob/sha256/行号/语义；BoringSSL 冻结 `64188f17…` 后按 SHA
  取 digest/sha/hmac/aead 头与实现；libcore `4ce63484…` JSONTokener/MessageDigest；
  Gson `gson-parent-2.11.0`/Moshi 冻结 HEAD；MD 独有 `Gson.fromJson`/`Moshi.adapter` 标
  `md_only`；`MessageDigest.doFinal` absent；JSONTokener/JsonReader/JsonWriter 流式语义；
  旧 ID `[0,2)+[3,7)` union 2→6 的变化范围；42 条均未准入。
- 仍缺：逐符号构建映射（build-id/ABI/符号化/混淆/feature/backend/provider）、实际发射或采样
  映射（采集器/事件/栈/丢样）、R04 数据源/开关契约、正负例在正式两路执行；目标库/设备
  provider 版本未证。
- 需更正：`EVP_DigestFinal_ex` 的 `origin=json` 不准（RP30 JSON 候选是
  `EVP_Digest(?:Update|Final)`，不含 Final_ex；A10 文本已称别名遗漏），应改为复审新增/别名并同步
  `canonical_scope`；"逐行含正文"应写为"正文随 verified-sources 引用"（行内是身份+行号，
  不嵌正文），若机器消费需显式 `actual_marker_name=unknown` 字段。
- 交还：A17 登记/构建映射；A10 消费；A05 动作门；R04 可观测契约。

### RP31.P05 · needs_evidence（kernel/Store/成本部分已接受）

- 已接受：v6.6 `ffc25326…` 的 irq.h（entry irq+action->name；exit irq+ret；softirq vec；
  softirq_raise）、handle.c（147 逐 action、157/158/159、166 IRQ_WAKE_THREAD）、
  softirq.c（552-554/694）、ipi.h（reason/target_cpus/ipi_entry/exit）、arm64/smp.c（760-768
  reason 族）；共享 IRQ 多 handler；ret 文本 handled=非零不等于 driver 成功；当前
  `fact_store` 不保留 name/ret；缺端点 issue 不判无中断；coverage partial/complete；
  1024 行三组 requested bytes 与 124.56/178.25/475.44 B/行摊销；2MiB 内部门下 1,310,876B
  的局部上界。
- 仍缺：设备 kernel commit/build manifest/build-id、config/DTB、`action->name`/`dev_id`→
  driver/设备映射、捕获 tag/探针/丢样与 entry/exit 配对覆盖、`IRQ_WAKE_THREAD` 下半部映射、
  必要 tick/IPI/wakeup 义务、权限/动作位置/回退/验证；Store 补 name/ret 属 RS2-2 原 owner，
  `unit_sources` capability/schema/ABI 同步；动作不可执行。
- 需更正：softirq 事件载荷只有 `vec`，类别名是 `TP_printk` 的 `show_softirq_name` 展示，
  不是可解析字段；"跨CPU乱配保持 partial"依赖 `unit_sources` 的 quality_count→partial 路径，
  应写明该依赖。
- 交还：RS2-2 `fact_store`/`analysis_evidence`、RS2-4 `unit_sources`，经 A00 逐函数交接；
  A05 动作门；A17 设备/构建登记。A01-V04 只申请 `Store::save`/write-only helpers，
  A02-V03 只申请 `load_sources` 准备循环，不构成 Builder::event/IRQ 解析或整文件转交（已核 ledger）。

## 成本边界

- 仅本机 `x86_64-pc-windows-msvc`、Clang 22.1.7、C++17/O2、断言启用；Android arm64/armv7 只有
  宏展开 compile-only IR，不是布局/成本的目标 ABI；其它 ABI 须重测。
- 96B 行、16B 候选、24B vector 头、32B string、1,310,876B（4096 行/类+16384 候选+256KiB 池，
  逻辑 1,310,720+156 对齐）只在该范围成立；不能称"单条≤192B"或"96B 行=完整驻留上界"。
- 未测 allocator 元数据/页提交/碎片/线程栈/进程树 USS；F01/F03 高基数来源字符串/索引未单列；
  R03 未含 IPC regex 与生产全链；P05 未含字典/索引全量与设备采集。1,310,876B < 2MiB 只是
  已实测 request 的局部上界，不是公共预算/线上默认/真实收益。

## 未执行（不冒充通过）

未启动 `a10_probe.exe`；未重编译产品/探针；未运行产品原生路径/旧 DLL/默认库；未做设备或真实
Trace 采集、未打开报告、未部署/重启、未发布；未跑 A10 四例之外的正式两入口替换、缓存/预算/
取消/恢复/并发测试；未验证根因、收益、发布。

## 交付与证据

| 文件 | SHA256 |
|---|---|
| `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/review.md` | `cd1badc7d85180b90536a2e11c92eaf7401171f0d928b9c95eb4eb0993503190` |
| `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/review.json` | `4619400a3b8f0b596ccde4753ebf598b3b12c4eec77629177263a3ddfdd66dc1` |
| `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/check.json` | `fe655e2bfda27b2b4cdecd4857517275db69d036522a4643bd29c54bdc9ba888` |
| `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/verify_evidence.py` | `4824fef1367309a3415dd67d12ced164edaa31beb31e67d0854ef84322879092` |

同目录另有 `delivery.json`（输入/输出 SHA、命令/结果、未跑项）与 `writer-status.json`（最终密封），
不在本表内以避免自引用/循环。

## 剩余与交还

1. 领航核验本复审与 `delivery.json` 密封 SHA；
2. A17 按精确 proposal_key 登记六项复核结论，保留"研究限定、无根因/收益/在线规则"；
3. 原实现 owner（RS2-2/RS2-3/RS2-4，经 A00 函数级交接）接 F01/R02/R03/P05 的实现阶段验收；
   A05 接 F02 三轴、F03 动作门、R02/R03 不得据伪单位成本/共享表收紧；A03/M03/RP16 接计量合同；
4. F03 窄返修、F01 gainmap 表述、R05 Final_ex/正文措辞、P05 softirq 措辞由 A10 作者在下一修订
   完成后再交 RG8 复审；本复审方不代改作者材料，本会话不自行实施、不自行联系 A17/A05/A10，
   也无跨会话发送/回执。

本交接与 delivery 密封后停止写入。
