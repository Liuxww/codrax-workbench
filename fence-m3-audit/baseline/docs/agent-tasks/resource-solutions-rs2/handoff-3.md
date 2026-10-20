# RS2 Agent 3 交接：图片准备机制、尺寸与复用

2026-10-18。对象：`native/unit_image_solution.h/.cpp`、`tests/test_native_image_solution_rs2.py`、
本文件与 `research-3.md`。**未构建、未运行任何测试**（见第 5 节），生产接通与集中验收
由 Agent 4 执行；在此之前不能声明 RS2 图片专项完成。

## 1. 交付清单与开工基线

| 文件 | 开工 SHA256（Agent 4 快照） | 交付 SHA256 | 行数 |
| --- | --- | --- | --- |
| `native/unit_image_solution.h` | `5f968f8964e812f2438829246226b182929d2ae182c0e4ad09c97fb93eb12f03` | `37205ba9cf6ca319f73916725422536f119d2d304c834638734c73bbaff2a687` | 21 |
| `native/unit_image_solution.cpp` | `1261a8f6e6628fca6ca7d2643de96ac7a2175013fff5c0cab5effc3c082e6d6c` | `6e5efc4c4505953d1bfab7f2f1f4d094e409389f727b03dc71763dff373d88a0` | 307 |
| `tests/test_native_image_solution_rs2.py` | 不存在（新建） | `64313852c19656fe8ee8036a894b5fd5dba5ff508d7c6ba45c2edacf2bd4f220` | 518 |
| `docs/agent-tasks/resource-solutions-rs2/research-3.md` | 不存在（新建） | `d09ed0e1e2fb07586171264664d9921a5528f05dc5ff066dc186d2009503b20a` | 184 |

开工时工作树已有他人未提交修改（`native/analysis_evidence.*`、`fact_store.cpp`、
`unit_business.cpp`、`unit_optimization_*`、`unit_supplementary_explanations.cpp`、
新增 `unit_source_verification.*` 等），均由本人只读使用，未覆盖、未还原。
`native/unit_image_solution.h/.cpp` 的编辑权按 `interface-freeze.md` 归本专项，
未交付前请保持原样；如需修改请交回并注明原因。

编译期检查（唯一本地验证，只读，无需写盘）：

```
.toolchain/LLVM/bin/clang++.exe -std=c++17 -fsyntax-only -I native \
  -Wall -Wextra -Werror native/unit_image_solution.cpp   # exit 0
.toolchain/LLVM/bin/clang++.exe -std=c++17 -fsyntax-only -I native \
  -Wall -Wextra -Werror native/unit_resource_solution.cpp # exit 0
```

## 2. 接口与合同（`rs2-resource-interfaces/1` 不变）

`prepare_image_change(finding, tid, context, ControlView)` 签名、语义与 `/1` 兼容行为不变；
`context` 仍是整个 `sources[].optimization_evidence`。`unit_resource_solution.cpp` 的
`image_target_size` 路由无需改动。固定读取优先级（无静默回退）：

1. `context.image_decoder_target`（schema `image-decoder-target-size-contract/1`）
2. `context.image_decoder_reuse`（schema `image-decode-reuse-contract/1`）
3. `context.bitmap_sampling`（`bitmap-sampling-contract/1`，RS1 原文保留）

### 2.1 `image-decoder-target-size-contract/1`

必填：`schema`、`evidence_ref`、`decode{name,start_ns,end_ns}`（必须是
`ImageDecoder_nDecodeBitmap` 的完整同步调用）、`pixel_use`、`geometry`、`density`、
`decode_options`、`animation`、`color`、`allocation`、`quality`、`target_width`、
`target_height`、`bitmap_expression`、`source_expression`；可选 `template`
（`add_target_size_listener` 缺省／`rewrite_literal_target_size`）、`declaration_prefix`。

语义取值（必须逐字匹配，任何其它值保持一级）：

```
pixel_use      = display_only_no_zoom_or_pixel_consumers
geometry       = framework_orientation_no_crop_used_pixels
density        = target_pixels_include_density_no_intrinsic_density_consumer
decode_options = default_options_no_override_no_post_process
animation      = decode_bitmap_single_frame_api
color          = no_color_space_or_gainmap_override
allocation     = framework_default_allocator_unchanged
quality        = reviewed_subsampling_and_linear_scale_allowed
```

C++ 自主取得（绝不由合同提供）：当前输出像素 = 同一线程、同一 JNI 调用内**唯一**的
完整 `Decoding <w>x<h> bitmap` 子调用；要求 `marker_complete`、
`scheduler_coverage_complete`、非异步、不是计数／端点标记、区间被外层调用包含。
同一调用的重复投影（组件裁剪）按相同像素尺寸去重；出现**不同像素尺寸**才是歧义，
统一返回 `image_decoder_measured_output_size_missing`。

校验：`w,h ∈ 1..2^31-1`；`w<=实测W`、`h<=实测H`、且不相等；宽高比在
`2*|w*H-h*W| <= W+H` 内；任一轴不得比实测输出小 64 倍以上
（`w*64>=W && h*64>=H`）；两次整数像素计数写入 `change`。绑定调用 Running 必须
达到既有 `conclusion_impact_threshold`，否则 `bound_image_decode_not_core_work`。

`change` 追加字段：`template`、`measured_output_width/height`、`measured_pixels`、
`target_width/height`、`target_pixels`、`measured_output_source`、`decode_surface`、
`animation_frames_affected=false`、`allocator_changed=false`、`cache_reuse_claim=false`；
`before`/`after` 为 `research-3.md` 3.3 的两个模板；`after` 为单行替换。

### 2.2 `image-decode-reuse-contract/1`

必填：`schema`、`evidence_ref`、`first_decode`、`second_decode`（两次
`ImageDecoder_nDecodeBitmap` 完整同步调用，同线程且 `second.start>=first.end`）、
`content_sha256`（64 hex）、`resource_generation`、`configuration_generation`、
六个语义字段（`resource_semantics`、`geometry_semantics`、`decode_mode_semantics`、
`lifetime_semantics`、`invalidation_semantics`、`request_generation_semantics`，
取值见 `research-3.md` 4.1）、`bitmap_expression`、`duplicate_expression`、
`source_expression`；可选 `declaration_prefix`。

另外要求：两次调用的实测输出像素相等、第二次 Running 达到贡献门槛、两次不是同一次调用。
`change` 追加：`reuse_scope=same_thread_adjacent_calls_only`、`content_sha256`、
`resource_generation`、`configuration_generation`、`measured_output_*`、
`duplicate_decode_running_ns`、`introduced_cache=false`、`cache_reuse_claim=false`；
`refs` 追加 `native_duplicate_decode_binding`。

### 2.3 拒绝原因（全部 ready=false，保持一级）

```
image_decoder_sampling_contract_missing | image_decode_reuse_contract_missing
image_decoder_decode_binding_missing    | image_decoder_wrong_api_binding
image_decoder_measured_output_size_missing | bound_image_decode_not_core_work
image_decoder_use_or_geometry_unknown
image_decoder_frame_color_or_allocation_unknown
image_decoder_options_or_quality_unknown
image_decoder_target_dimensions_invalid | image_decoder_target_not_a_downscale
image_decoder_target_aspect_changed | image_decoder_target_scale_implausible
image_decoder_change_template_unsupported | image_decoder_change_expression_unsupported
image_decode_reuse_single_call | image_decode_reuse_calls_not_sequential
duplicate_image_decode_not_core_work | image_decode_reuse_geometry_differs
image_decode_reuse_key_incomplete | image_decode_reuse_content_generation_unknown
image_decode_reuse_expression_unsupported
```

`/1` 的既有原因（`bitmap_sampling_contract_missing`、`bitmap_factory_decode_binding_missing`、
`bound_bitmap_decode_not_core_work`、`bitmap_content_geometry_quality_or_options_unknown`、
`bitmap_dimensions_invalid`、`bitmap_no_safe_downsample`、`bitmap_change_expression_unsupported`）
逐字保留，`change` 字段与算法不变。

## 3. 共享代码接入需求（由 Agent 4 判断与实施）

1. **共用源码验证器**：本模块依赖"`change.before` 逐行 trim 后与固定源码精确相等、
   ≤15 行、单 change_site"的既有语义。当前工作树的
   `native/unit_source_verification.cpp`（`source-block-verification/2`）与
   `unit_optimization_evidence.cpp` 重构已被本人按最新内容核对，两个模板（1 行／2 行）
   与多行 `after` 均兼容；若后续再改块语义（例如支持多 site 或允许正则），
   请保持 `before`/`after` 语义并通知本专项。
2. **一级类型化增量（建议，不阻塞本轮）**：`libs/hwui/hwui/ImageDecoder.cpp` 的两个
   内层点位 `ATRACE_BEGIN("getAndroidPixels")`、`ATRACE_NAME("Handling scale/origin/crop")`
   目前未被 `aosp_markers.h::work` 映射，因此无法把"codec 解码 / 额外缩放"分开计量。
   如接入，**不要**把它们并入 `Work::image_decode`：那会改变已准入
   `image_decode` 结论的 `trace_markers`、`calls` 与区间并集身份，属于更改原统计。
   建议做成只读拆分：在外层 `Decoding` 区间内单独累计两个子区间的 Running，
   作为补充明细字段（字段位置与 schema 由 Agent 4 决定），不改变原
   `impact`、`markers`、`calls`、根因顺序与去重。
3. **`resources` 标签名称族（仅研究结论，不建议本轮接入）**：
   `ID#w=..;h=..;dw=..;dh=..;src=…`（`ImageDecoder.java` 1891/2139）只在
   `TRACE_TAG_RESOURCES` 开启时出现，携带源尺寸、期望尺寸与 `Source.toString()` 文本。
   它**不是**内容身份、也不是缓存键；若未来要作为可选诊断，必须新建独立类型化规则与
   字段，不能并入 `image_decode`，也不能用于晋升。
4. **纹理／context 复用**：`texture_reuse` 配方（`unit_optimization_knowledge.cpp`）
   映射 `texture_upload,graphics_context_creation,shader_compile`，但
   `prepare_resource_change` 只有 `rv_incremental`/`image_target_size`/`io_access`
   三条专项路由，因此该配方的方案恒为 `semantic_evidence_adapter_not_implemented`。
   若要实现，需要：新增路由 + 新专项模块 + 纹理内容/context 代次/失效的可观测事实，
   本轮**不做**，避免出现"新缓存系统"或从函数名推缓存。
5. **RT／帧前缺口（调查项，不是改动请求）**：类型化图片点位在 RT 上只有在
   `associated_render_functions` 且 `association=vsync_linked_render_thread` 时进入
   候选，且 finding 必须能被 `platform()` 判为 android 族；帧前点位只有经
   `associated_pre_frame_functions`（`evidence_scope=aosp_frame_context`）才进入。
   是否放宽属根因范围决策，本专项只提交测试与反例，不主张改动。

不需要改动：`unit_resource_solution.*`、`unit_optimization_advisor.*`、
`unit_optimization_knowledge.*`、`aosp_markers.h`、`UnitResourceSolutionSupport`、
Python 输入/报告、C ABI、`optimization-knowledge/4-resource-solutions`（配方与数量不变）。
建议由 Agent 4 在集中验收后更新 `native-resource-solutions.md` 的"未覆盖"清单
（原条目写"ImageDecoder/图片缓存键…未覆盖"）与 `integration-results.md`，
本专项不修改这两份共有文档。

## 4. 测试

`tests/test_native_image_solution_rs2.py`（复用 RS1 的合成 fixture 布局与
`test_native_resource_solutions`/`test_native_optimization_evidence` 辅助函数）：

- `/1` BitmapFactory 回归：`sample_size==8`、`before` 三行、`cache_reuse_claim=false`。
- ImageDecoder 正例：`trace`/`fence-gap`/`startup` × `aosp`/`guest`，校验
  实测像素 4032×3024、目标 1008×756、`before` 精确等于源码行、`after` 含
  `setTargetSize(1008, 756)`、`source_content_verified`、收益 null、
  主结论==hypotheses[0]。
- 字面量重写正例与"字面量必须等于实测"负例；`declaration_prefix` 合法/非法。
- 边界拒绝：像素用途/几何（旋转、crop）/密度/动画/颜色/分配/选项/质量。
- 目标尺寸：放大、等尺寸、宽高比、0、2^63−1。
- 方向：输出 3024×4032（交换）时目标 1512×2016 通过，证明按实测输出计算。
- 误套 API：BitmapFactory 名称绑到 ImageDecoder（`wrong_api_binding`）、
  ImageDecoder 名称绑到 `/1`（`bitmap_factory_decode_binding_missing`）。
- 完整性：缺少 `Decoding` 标记、异步端点、小解码借用大解码诊断、
  schema 不静默切换、合同缺失保留原原因、主结论/统计不变。
- 复用：完整键正例、六类语义缺失 + 内容代次非法、时序/几何/单调用/小第二次解码、
  表达式非法。
- 范围：RT 联合（按是否有已准入 typed 原因条件断言）、无关线程、帧前不晋升。
- 取消：`native_unit.execute(request, cancelled=lambda: True)` 抛
  `NativeUnitCancelled`，不降级为一级方案。

**这些测试尚未执行**；fixture 的标记布局、嵌套区间与阈值假设都需要在集中构建后
用真实 ABI 复跑。

## 5. 未完成 / 未验证

1. **未构建、未运行**：本机 sandbox 禁止写盘（pwsh 写/建目录被拒），无法生成 DLL、
   无法运行 pytest；只做了 `-fsyntax-only` 检查。集中构建、真实 ABI 回归与
   `/1` 冻结输出对照必须由 Agent 4 完成。
2. **未在真实 Trace 上验证**：`ImageDecoder_nDecodeBitmap` 与 `Decoding WxH` 的
   真实采集、嵌套完整性、`resources` 类别是否可用、卓易通构建是否同源，均未知。
3. **未验证的源码层**：Skia（`SkAndroidCodec::computeSampleSize`／
   `getAndroidPixels`）不在 frameworks/base 固定 commit 内，采样与线性缩放行为按
   上游语义描述；HEIF/AVIF 是否走 MediaCodec 解码未核实。
4. **形态缺口**：已有变量目标尺寸（`setTargetSize(targetW, targetH)`）、多行 lambda、
   `decodeDrawable`、`createSource` 内联、非相邻重复解码、跨帧/跨请求缓存、
   纹理/context 复用均不支持，保持一级。
5. **格式覆盖**：PNG/JPEG/WebP/BMP/ICO 等经 `SkCodec` 同步解码的路径按源码语义适用；
   HEIF/AVIF 可能经 MediaCodec 在其它线程解码（未核实，调用线程 Running 不代表
   codec CPU）；动画 GIF/WebP 走 `decodeDrawable`/`AnimatedImageDrawable`，不适用；
   gainmap 图只保证"框架默认提取"不变，缩放后的 gainmap 正确性未验证。
6. **收益**：没有估算任何 CPU/IO/GPU 或内存收益；缩小目标尺寸会引入一次线性缩放，
   净效果需实测。

## 6. 建议的集中验收项

1. 生产构建（MSVC 与 clang 各一次），确认三个专项同时接入后无警告/无 ODR 冲突。
2. 运行 `tests/test_native_image_solution_rs2.py`；失败时区分"fixture 假设错误"
   （调整测试）与"实现错误"（改实现），不要放宽断言掩盖。
3. `tests/test_native_resource_solutions.py` 全量重跑：`/1` 的
   `sample_size`/`before`/原因字符串与 RS1 结果逐字段相同。
4. 未提供 `image_decoder_*` 合同的既有输入：`native_optimization_proposals`、
   `native_optimization_audit`、根因、顺序、统计与旧库逐字段相同（只读对照）。
5. 成本：新增两条合同分支只做有界行扫描（同一 finding 的函数行 + 组件 finding，
   已 poll 取消），应在旧库成本的噪声范围内；用既有小样本交替计时确认。
6. 报告：`repair-proposal/1` 的 `code_changes`/`solution_evidence_refs`/`digest`
   正确投影，`device_source_location_verified=false`、`code_change_approved=false`、
   `expected_effect.estimated_gain_ns=null` 保持。

## 7. 已知风险

- fixture 依赖 RS1 合成布局；若集中构建后 `Decoding` 子调用因嵌套/同一时刻端点被判
  歧义，会全部落到 `image_decoder_measured_output_size_missing`——这属实现与事实层
  的接口问题，应先查 `scan_output_size` 的包含判断，而不是放宽为"取第一个"。
- `rewrite_literal_target_size` 只支持字面量目标尺寸；命中率低但可验证性强。
- 复用模板要求两行相邻；真实代码若不相邻则保持一级（预期行为）。
- 并发改动：本专项工作期间 `unit_optimization_evidence.cpp`／`unit_source_verification.*`
  已被重构；若最终接入改变了块校验语义或 `SolutionEvidence` 字段，请复核本模块的
  `before`／`after` 与 `refs` 追加逻辑。
- 目录内 `probe-write.txt` 与 `native/.rs2-write-probe.txt` 不是本专项创建的文件
  （他人写入权限探针），本专项未删除，请归属人清理后再做交付目录检查。
