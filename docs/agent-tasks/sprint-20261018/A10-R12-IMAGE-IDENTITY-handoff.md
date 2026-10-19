# A10-R12-IMAGE-IDENTITY handoff：RP29.F01 解码身份接入原生分析

状态：**作者侧实现 + 冻结副本最小原生 TU 验证完成，已停写，等待独立验收与领航统一原生验收。**
本件是 `R12-IMAGE-IDENTITY` 的唯一独占 handoff；不涉及其他任务的成果，不改 root ledger、
不写公共头、不覆盖 RS2/他人文件。

## 0. 范围与裁决边界

- 只实现 `G02-RG8-A10-R2-REVIEW` 判定 **accepted（research_only_limited）** 的
  `RP29.F01.image-decoder-trace-identity.v1`。
- 未实现、也未升级：`RP29.F03`（准备/上传、`uploadHardwareBitmap`、lambda `operator()`）、
  F02 的四格目标尺寸消费（`image_decoder_target_contradicts_trace` 等未落地）、
  `RP30.R02`、`RP30.R03`、`RP30.R05`、`RP31.P05`、H02/响应慢/分布式/外围。
- 不产生根因、计数、可省时长、缓存、发布或收益；`benefit=null` 不变。
- 服务范围仅丢帧与启动。

## 1. 实际函数、字段与单位

新模块 `native/unit_image_decode_identity.{h,cpp}`（对应本件
`staged/native/…`，仓库文件由本次补丁新增）：

| 函数 | 输入 | 输出 | 说明 |
| --- | --- | --- | --- |
| `parse_marker(std::string_view)` | 已归一化 marker 名（`aosp::name()` 后，仍借用） | `ParseResult{prefix, complete, error, Marker}` | 纯字符串严格解析，无正则/回溯/分配 |
| `bind(finding, tid, decode_call, measured_call, control)` | 既有紧凑 finding、线程、被绑定的 JNI 行、既有实测输出行、`ControlView` | `Evidence{status,gap,tid,marker,3 个阶段布尔,effective_* ,计数器}` | 只按记录的 `parent_id`/半开包含/同线程/完整 B/E 绑定 |
| `annotate(evidence, change, refs, live_evidence, key="decode_identity")` | 上述 evidence、消费者 `SolutionEvidence.change/refs` | 追加有界摘要 + 1 个 EvidenceRef | `absent` 时什么都不写；不改 `ready`/`reason` |
| `status_name(Status)` | 枚举 | 稳定 token | `absent/bound/indirect/unbound/ambiguous/malformed/truncated` |

字段与单位：

- 时间：全部 ns，沿用 finding 的半开区间 `[start_ns,end_ns)`。
- `Marker.encoded_width/height`、`desired_width/height`：像素（正 int32，来自已审 Java 生产者）。
- `observed_desired_*`：`ID#` 打开时（`computeDensity` 之前）的 pre-density desired；
  未打印 dw/dh 时等于 encoded。**不是** native measured output。
- `source_kind`：已审 `Source.toString()` 形态 token（`Resource`/`ContentResolverSource`/…）。
- `source_complete`：捕获形态完整且未被 Java 生产者截断（URI >90 判截断）。
- `effective_input_identity_known`：恒 `false` + 一个 `effective_input_identity_gap`
  代码；展示名/对象身份/字节长度都不是内容身份。
- `status/gap/…` 全部是稳定 ASCII 代码，不含 Trace 原文。
- 位置引用：`thread_id`、`start_ns`、`end_ns`、`source_lines[begin,end]`（原始范围回指）。

版本：语法契约 `java-image-decoder-identity/1`；**既有 L2 输入合同不变**
（`image-decoder-target-size-contract/1`、`image-decode-reuse-contract/1`、
`bitmap-sampling-contract/1`），native ABI、缓存版本、首根因/顺序/计数/预算均不变。

## 2. 生产 → 消费 → 保存

真实生产者是既有原生解算链，不是新入口：

```
unit_optimization_advisor::advise
  → OptimizationEvidence::resolve(_checked)          （未改）
  → prepare_resource_change → prepare_image_change   （未改签名/优先级）
  → bind_decode                                      （补丁：调用 bind）
  → decoder_target / decoder_reuse                   （补丁：调用 annotate）
  → proposal()["code_changes"] / ["solution_evidence_refs"]  （未改，既有落盘）
```

消费者补丁 `patches/native__unit_image_solution.cpp.patch`（前像
`6e5efc4c…3d88a0`，后像 `a2ee39a1…e96f2a2`，补丁 SHA
`913a497d…2e1d0a40`），7 个 hunk：

1. 头部 include 新模块；
2. `OutputSize` 增 `const Value* row`（复用既有 measured-output 选择，不重扫）；
3. `DecoderCall` 增 `image_decode_identity::Evidence identity`（内存 typed，三轴）；
4. `scan_output_size` 记录 `out.row=&row`；
5. `bind_decode` 末尾 `identity=image_decode_identity::bind(f,tid,*witness,*size.row,c)`；
6. `decoder_target` 在既有 change 字段之后 `annotate(decode.identity,out.change,out.refs,1)`；
7. `decoder_reuse` 对 first/second 各 `annotate(…,2,"decode_identity_first"/"decode_identity_second")`。

落盘（`unit_optimization_advisor.cpp:200` 直接落，未改该文件）：

- `code_changes[0].decode_identity`（或 `decode_identity_first/second`）：有界摘要；
- `solution_evidence_refs[] += {kind:"java_image_decoder_identity_marker", role,
  status, thread_id, start_ns, end_ns, source_lines, grammar}`；
- 不落原始 `src` 文本；不进入 `solution_evidence_digest`（该摘要只由 context 决定），
  因此 `proposal_id` 不变；
- 旧捕获（finding 里没有任何 `ID#` 形态行）**完全不产生新字段**——见 §5 的差分证明。

## 3. 异常、边界与反例

- 取消：沿用 `resource_solution_support::poll(ControlView)`，抛既有
  `std::runtime_error`；实测 `resource solution cancelled` 在旧/新一致。
- 缺 `ID#`、错线程、缺结束、非直接父、窗口不含、重复矛盾、语法矛盾、截断：
  一律只写缺口摘要，**不改变** `ready`/`reason`；`absent` 时连摘要都不写。
- 重入：内层 JNI 的直接父是内层 `ID#`，取内层；外层只计 `nesting_depth`，
  不用时间邻近/同名/包含强连。
- Drawable/动画分支：`ImageDecoder_nDecodeDrawable` 在既有 API 门被拒，
  本模块不被调用，不补 bitmap 子链。
- 缺 dw/dh：只说明当时 desired==encoded，**不推断** setter 未调用；摘要里没有
  任何 `setter_*` 字段（由检查脚本断言）。
- URI 可见前缀相同：两个不同输入得到同一段可见文本且 `source_complete=false`，
  不构成内容身份。
- 既有重入歧义（`scan_output_size` 在重入帧看到两个不同尺寸 `Decoding WxH bitmap`
  时判 ambiguous）**保持不变**：本件不静默修复、不降级旧结果；测试把该场景固定为
  “旧结论不变、无新字段”。

## 4. 预算、取消与成本

- 取消：真实 `ControlView::cancelled`，入口 + 每行检查。
- 额度：**没有新增公共/宿主预算**，模块只有内部上限
  `max_scanned_rows=4096`、`max_identity_candidates=4`、`max_stack_depth=32`、
  `max_borrowed_source_bytes=256KiB`、`max_finding_nesting=8`；触顶返回
  `truncated` + 缺口码，保留已完成证据，不扩查询、不改旧结论。
  “内部上限≠宿主预留”直接写在摘要的
  `budget.internal_module_bound_not_host_reservation=true`。
- 实测（Host ABI `x86_64-pc-windows-msvc`，clang 22.1.7，C++17/O3，`-Wall -Wextra -Werror`）：
  `sizeof(Evidence)=184B`、`sizeof(Marker)=112B`、`sizeof(Value)=40B`；
  `bind` 内 0 次堆分配、0 次名称拷贝；同时存活副本由消费者决定
  （target=1、reuse=2，记入 `budget.live_evidence`）。
- **不声称**：184B 等于该机制总成本、单行 ≤192B、或已证收益。未测量：候选扫描成本、
  摘要 `Value`/`std::string` 与保存/归并副本、分配器元数据、页提交、USS、
  目标 Android ABI 布局、4000 份 Trace 外推。

## 5. 验证记录（passed / failed / skipped / prepared_not_run）

真实执行的命令与回执：`build-receipt.json`、`evidence/native-checks.json`、
`evidence/metadata-checks.json`、`build/out/*.jsonl`。

**passed（实际执行）**

1. 冻结副本最小 TU 编译两次：old = 前像消费者，new = 打补丁消费者 + 新模块；
   `.toolchain/LLVM/bin/clang++.exe -std=c++17 -O3 -Wall -Wextra -Werror`；
   两次 `exit_code=0`，无告警（`-Werror` 生效）。
2. 两个可执行文件运行 `exit_code=0`；stdout 收据稳定（old
   `93036102…c8ae3b`，new `b1aa159b…9abaa2f`）。
3. `check_native.py`：24 个场景 / **479 项全部通过**。覆盖：完整链、pre-density
   与密度后缩放、URI 同前缀截断、捕获截断、setter 原尺寸（不可区分性）、重入内外层、
   错线程、缺结束、非直接父、窗口不含、重复一致/矛盾、语法矛盾、旧路径无新字段、
   新增缺口不晋升、缺口不降级、动画分支、复用两解码/仅第二个有 marker、扫描截断、
   候选记录截断、取消。每个场景都断言：old/new 的 `ready`、`reason`、去掉新增 key 的
   `change`、去掉新增 ref 的 `refs` 完全相同。另断言：`bound` 才写三轴与
   `source_kind/stage_chain`，缺口状态**不写** `field_complete/desired_reported/
   source_complete/source_gap`（避免把“没绑上”读成“没打印 dw/dh”）；任何状态都不写
   原始 src 文本、不出现 `setter`、`effective_input_identity_known` 恒 false。
4. 解析用例 24 项全部通过（含溢出、前导零、零宽、负号、重复字段、缺 dh、缺 dw、
   非 marker、空 src、九种 source 形态、不可审形态、非十进制长度）。
5. `check_metadata.py`：**65 项全部通过**（固定输入 SHA、`inputs.json` 与断言一致、
   前像冻结、补丁重放等于后像、`git apply --check` 在真实工作树上通过、
   无仓库文件被本件写改、模块不含 regex/容器/分配、产品测试可 AST 解析）。

**failed（实际发生并已记录，未被后次成功掩盖）**

1. 首次“打补丁消费者”只做了文件复制、未应用 hunk，导致第一轮 old/new 差分是空转
   （两者都没有 `decode_identity`）。发现方式：比对输出缺少新字段；修正方式：
   `prepare_staged.py` 逐 hunk 断言唯一匹配后用补丁生成 staged 镜像。
   本轮**未**把那次空转结果当通过证据。
2. `pyproject.toml` 被其他会话在本次会话期间改写，导致先前基于旧内容的补丁
   `git apply --check` 失败（context mismatch）。按“不静默套用到另一代文件”处理：
   重新取基线并生成补丁，旧/新前像 SHA 记入 `preimage-history.json`。
   当前补丁基线：`2ad100c6…3d28` →（刷新）→ `efe850f3…d0e7`。
3. 测试 harness 首次把合同直接当 context 传入（缺 `image_decoder_target` 外层键），
   全部场景返回 `bitmap_sampling_contract_missing`；修正为按既有
   `prepare_image_change` 的 context 形状包装后重跑。该失败不是产品行为证据。

**skipped**：无（不适用 `-Werror` 编译跳过、未跳过任何断言）。

**prepared_not_run（本批次不允许或未授权，明确未执行）**

- 产品整库原生构建、默认 DLL 替换/加载、旧库对照；
- `staged/tests/test_native_image_decode_identity_r12.py` 的产品 ABI/pytest 路径
  （9 个用例，按 `tests/test_native_image_solution_rs2.py` 约定写成期望）；
- 真实 Trace / 设备采集、ID# 在部署构建上的实际发射面（`Trace.TRACE_TAG_RESOURCES`
  与 native tag 双重控制）；
- 报告打开、部署、重启、冻结基线重生成；
- 独立复验与领航统一原生验收（本件不自称通过）。

## 6. 交 A00/A01 的 ABI / 组合点增量（不写公共头）

1. **新 TU 注册**：`src/perfsage/vnext/build_native.py` 的 `unit_names` 需加入
   `'unit_image_decode_identity.cpp'`（前像 `2bbf857d…4999a`，后像 `ae7cab65…7cc50`，
   补丁 SHA `6f0180e0…bfb07d8`）。不注册则模块不会被编译、也不会被真实调用。
2. **包资源**：`pyproject.toml` 的 `[tool.setuptools.package-data] "share/perfsage/native"`
   需加入 `"native/unit_image_decode_identity.cpp"`、`"native/unit_image_decode_identity.h"`
   （前像 `efe850f3…0e7`，后像 `d37de8a5…74ea`，补丁 SHA `cd95a6cf…ec59977`）。
   该文件由他人在改；若行内容已变，等价操作是把这两个名字插入该行数组。
3. **身份域约定（需要 A00 明确）**：本模块只把 `functions[].id` 与
   `functions[].parent_id` 当**同域相等身份**比较（非 sqlite 为下标、sqlite 为行号，
   见 `unit_frame_work_facts.cpp:114` 与 `trace_engine.cpp:266`）。
   若 A00 把该域改为不透明字符串、跨源统一编号或去重 id，需要同步本模块与测试。
4. **宿主额度接口（未实现，保持 deny-by-default）**：本模块只有 `ControlView::cancelled`
   与内部上限，没有真实 host reservation/剩余额度/释放登记。若要把新增摘要纳入
   可选证据 8MiB/256KiB 信封，需要 A00 给出窄接口（`try_reserve(cost,grant)` /
   `retain` / 释放时机）与本模块的接入点；在此之前不得声称已获预算授权。
5. **无公共头改动**：`unit_image_decode_identity.h` 是新模块私有头，不进
   `_source_directory()` 的硬清单、不进 `uml-model.json`、不进 contracts。若 A00 认为
   需要登记为组合点，请在 A00 侧公共文件落地，本件不擅写。
6. **没有新增 Trace 查询**：模块只读既有 finding；如果 A00/A01 决定把 `ID#` 加入
   主调查白名单或事件注册表，那是另一个变更，需独立评审（本件不改全局事件白名单）。

## 7. 交 A17 / A05 的事项

- A17：`base pin → libutils/capture manifest`、部署编译器/build-id、部署构建上
  `ImageDecoder#decodeBitmap`/`ID#`/`ImageDecoder_nDecodeBitmap`/`Decoding %dx%d bitmap`
  的实际发射集与 tag 开关仍为 unknown；本件不改登记表。
- A17：`java-image-decoder-identity/1` 是新的输出摘要 schema；若登记表需要列它，
  由 A17 完成。`effective_input_identity_known=false` 必须保持，直到有独立内容/代次证明。
- A05/F02：`observed_desired_before`（pre-density）、`measured_output`（既有
  `measured_output_width/height`）、`proposed_target_after`（既有 `target_width/height`）
  三轴现在都可见；但**四格消费规则未实现**，A05 若采用 `image_decoder_target_contradicts_trace`
  等规则需另行评审并通过条件门（本件不写该原因码）。
- A05：旧 540×960 对 270×480 的合法差异仍由既有实现保留；本件不改
  `image_decoder_target_not_a_downscale`/`_aspect_changed`/`_scale_implausible`。

## 8. 已知未完成项

1. 产品整库构建、真实 ABI 端到端、保存/读回、报告呈现未验证（prepared_not_run）。
2. `staged/tests/test_native_image_decode_identity_r12.py` 未运行；其中 fixture
   （`ID#` 与既有 synthetic trace 的组合）尚未在任何真实产品路径执行过。
3. 第 3 节的“重入 measured-output 歧义”未修复（属既有 L2 行为，需 A00/A05 决定）。
4. `max_borrowed_source_bytes`/`max_stack_depth` 触顶分支只有设计级覆盖
   （`scan_is_truncated`、`candidate_records_are_truncated` 已实测；stack/source 字节
   分支未构造真实超限输入）。
5. 独立复验、A01 窄合并、统一原生验收、真实收益验证均由领航安排。

## 9. 停写

本文件与本件 `delivery.json`、`writer-status.json` 写完后即停写；不开展下一机制、
不改 root ledger、不自行联系领航。
