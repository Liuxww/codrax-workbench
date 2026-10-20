# RS2 Agent 3：图片准备机制、尺寸与复用（研究）

2026-10-18。对象：`native/unit_image_solution.h/.cpp`（本人独占）、
`tests/test_native_image_solution_rs2.py`。本轮不新增根因、不改预算／缓存／统计，
不估算未测得的 CPU/IO/GPU 收益。所有点位结论来自公开源码核对；设备／业务语义
一律单列为缺口。

## 0. 结论摘要

一级问题（为什么现有 `image_target_size` 不够）：

1. 现有 `/1` 合同只覆盖 `BitmapFactory.decodeBitmap` 这一族发射名，且要求
   "真实调用 + 已审查 BitmapFactory 调用 + 完整目标像素"。AOSP 16 应用大量改用
   `ImageDecoder.decodeBitmap`，它的发射名、参数对象和尺寸语义都与 BitmapFactory
   不同：**把 `BitmapFactory.Options` 套到 ImageDecoder 上既不可编译也不等价**。
2. `decodeBitmap` / `ImageDecoder_nDecodeBitmap` 两类点位都不携带源尺寸、目标像素、
   内容版本、缓存键或分配方式。仅凭"同名解码"无法证明重复、可缓存或可降采样。
3. 类型化一级机制只对 `ImageDecoder_nDecodeBitmap`、`Decoding <w>x<h> bitmap`
   （以及 `CPU -> gralloc transfer (…)`）成立；联合 RT 合成数据只有 generic
   `function_load` 时不会晋升，这是真实缺口，不由外部合同补造。

二级方案（本轮实现，全部在本模块内，不新增规则表）：

- A. `image_decoder_target`：ImageDecoder 目标尺寸。目标像素由**实测输出尺寸**
  （同一线程、同一 JNI 调用内嵌套的 `Decoding WxH bitmap`）与审查方声明的
  "实际使用像素"共同校验，源码变换为在真实 `decodeBitmap(source)` 语句上加
  `setTargetSize(w,h)`（或替换已有字面量目标尺寸）。
- B. `image_decoder_reuse`：同一线程相邻两次完整解码的复用，只有资源/内容代次、
  尺寸/方向/裁剪/变换、解码模式与对象可复用性、生命周期、失效、目标请求代次
  **全部**被担保时才成立；不引入缓存系统，任何一项缺失保持一级。
- C. 纹理／context 复用：本轮不实现。`texture_reuse` 配方在当前
  `prepare_resource_change` 中没有专项模块（保持 `semantic_evidence_adapter_not_implemented`），
  且纹理内容身份不在 Trace 中，已列入交接需求。

## 1. 固定源码与核对方法

固定提交与既有 RS1/RS2 记录一致：
`https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827`。

| 文件 | 符号／点位 | 核对用途 |
| --- | --- | --- |
| `graphics/java/android/graphics/ImageDecoder.java` | `setTargetSize`(1179)、`setTargetSampleSize`(1247)、`requestedResize`(1254)、`decodeBitmapImpl`(1855)、`computeDensity`(1908)、`describeDecoderForTrace`(1891)、`ImageDecoderSourceTrace`(2139) | Java 层语义、密度、trace 发射条件 |
| `libs/hwui/jni/ImageDecoder.cpp` | `ImageDecoder_nDecodeBitmap` 的 `ATRACE_CALL()`（既有记录 258）、`ATRACE_FORMAT("Decoding %dx%d bitmap", …)`（既有记录 357）、`nDecodeBitmap` 的 `setTargetSize`/`getOutputInfo`/`allocateHeapBitmap`/`allocateHardwareBitmap`/`extractGainmap` 顺序 | JNI 层包含范围、尺寸来源、分配与上传 |
| `libs/hwui/hwui/ImageDecoder.cpp` | `ImageDecoder::ImageDecoder`、`setTargetSize`、`getOutputInfo`、`decode`（`ATRACE_BEGIN("getAndroidPixels")`、`ATRACE_NAME("Handling scale/origin/crop")`）、`extractGainmap`、`getSampledDimensions` | 方向/裁剪/密度/采样与额外缩放的真实实现 |
| `libs/hwui/HardwareBitmapUploader.cpp` | `EGLUploader::onUploadHardwareBitmap` 中 `ATRACE_FORMAT("CPU -> gralloc transfer (%dx%d)")`（既有记录 188）、`AHBUploader::uploadHardwareBitmap`/`beginUpload` | 纹理上传点位、线程、runSync 等待 |
| `graphics/java/android/graphics/BitmapFactory.java` | `inSampleSize`(133 起)、`inScaled`(54)、`decodeBitmap` 发射(680/775)、`decodeFileDescriptor`(849) | 与 `/1` 合同对照 |
| `libs/hwui/jni/BitmapFactory.cpp` | 全文无 `ATRACE_*`（本次全文检索） | 证明 BitmapFactory 点位只在 Java 层 |
| `libs/hwui/hwui/Bitmap.cpp`(引用) | `Bitmap::allocateHardwareBitmap` 转调 uploader | 上传发生在解码调用内 |

说明：行号 258/357/188 沿用本仓库同 commit 的既有复核记录
（`docs/architecture-v1/aosp16-p1-mechanisms.md`、`native/unit_supplementary_explanations.cpp`
的 `code_guidance` 源），本次按原文核对符号与前后顺序一致，但**没有重新逐行编号**；
其余引用以"文件 + 符号 + 原文片段"为准。上游 Skia（`SkAndroidCodec`/`SkCodec`）
不属于 frameworks/base，不在本 commit 的固定范围内，相关行为标为上游语义。

## 2. 一级：两条解码链的真实执行事实

### 2.1 ImageDecoder.decodeBitmap(Source) 链（默认参数）

Java（`ImageDecoder.java`）：

1. `decodeBitmapImpl(src, null)`：`Trace.traceBegin(TRACE_TAG_RESOURCES, "ImageDecoder#decodeBitmap")`（1857）。
   该 span 覆盖 `src.createImageDecoder(false)`（打开文件／InputStream、解析头部）、
   `callHeaderDecoded`、`computeDensity`、`decodeBitmapInternal`、`bm.setDensity`。
2. 构造 `ImageDecoder` 后，若 `TRACE_TAG_RESOURCES` 打开，`ImageDecoderSourceTrace`
   (2139) 再发一个 span，名字为 `ID#w=..;h=..;dw=..;dh=..;src=<Source.toString()>`
   （`describeDecoderForTrace`，1891）。`dw/dh` 只在期望尺寸与源尺寸不同时出现。
   这是 Trace 中**唯一**可能带源尺寸、期望尺寸和资源描述的点位，但它属于
   `resources` 类别、需要采集该类别才会出现，且 `src` 是应用侧文本（`FileSource{file=…}`、
   `Resource{name=…}`、截断的 `ContentResolverSource{uri=…}`），不是内容身份。
   PerfSage 当前**没有**为这个名称族建立任何类型化规则或事实字段。
3. `computeDensity(src)`（1908）：若 `requestedResize()`（`mDesiredWidth/Height` 与
   源尺寸不同，1254）为真 → 直接返回 `Bitmap.DENSITY_NONE`（1909–1912），
   "caller changed the size then we treat the density as unknown"。
   否则按源密度／目标密度决定是否调用 `setTargetSize(scaledWidth, scaledHeight)`
   （1952–1955），返回目标密度；P 及以上**只做缩小、不放大**（1947–1949）。
   `decodeBitmapImpl` 随后用返回密度 `bm.setDensity(...)`。
4. `decodeBitmapInternal` → `nDecodeBitmap(nativePtr, this, postProcess?, mDesiredWidth,
   mDesiredHeight, mCropRect, mMutable, mAllocator, mUnpremultipliedRequired,
   mConserveMemory, mDecodeAsAlphaMask, colorSpacePtr, extended)`。

JNI（`libs/hwui/jni/ImageDecoder.cpp::ImageDecoder_nDecodeBitmap`）：

1. `ATRACE_CALL()`：span 名 `ImageDecoder_nDecodeBitmap`（既有记录 258），覆盖整个
   同步 JNI 调用。
2. 依次 `setTargetSize(targetWidth, targetHeight)`、是否需要 unpremultiplied、
   计算 colorType（默认 `computeOutputColorType(kN32)`）、`setOutColorType`、
   `setOutColorSpace`、可选 `setCropRect(jsubset)`。
3. `SkImageInfo bitmapInfo = decoder->getOutputInfo()`；
   `bm.setInfo(bitmapInfo)`；`Bitmap::allocateHeapBitmap`（或 `allocateAshmemBitmap`）。
   **堆位图分配在 "Decoding" 点位之前**。
4. `ATRACE_FORMAT("Decoding %dx%d bitmap", bitmapInfo.width(), bitmapInfo.height())`
   （既有记录 357）紧接在 `decoder->decode(...)` 之前发出，`w`/`h` 是
   `getOutputInfo()` 的结果，即 **crop 后的最终输出像素**（无 crop 时等于目标尺寸）。
   `ATRACE_FORMAT` 展开为作用域对象，源码上没有额外花括号包裹，所以其作用域延伸
   到函数结束：后续 `getAndroidPixels`、gainmap 提取、post-process、硬件位图上传、
   `bitmap::createBitmap` 都在该 span 内。
5. `decoder->decode(...)`（`libs/hwui/hwui/ImageDecoder.cpp`）：
   - `mDecodeSize` 是按已编码尺寸经 `computeSampleSize` 得到的采样尺寸，
     `mTargetSize` 是方向交换后的目标尺寸；`scale = mDecodeSize != mTargetSize`。
   - `ATRACE_BEGIN("getAndroidPixels")`：`mCodec->getAndroidPixels(...)`，即真正的
     codec 解码（会从 `SkStream` 读文件内容，可能进入 D／IO 等待）。
   - 若 `scale || handleOrigin || mCropRect`：分配 `tmp`（尺寸 `mDecodeSize`），
     然后 `ATRACE_NAME("Handling scale/origin/crop")`，用 `kLinear` 采样把 `tmp`
     画到最终输出。**任意目标尺寸会多一次线性缩放步骤**（除非目标正好等于
     codec 采样尺寸，此时 `scale=false`）。
   - 这两个 ATRACE 名称目前没有被 PerfSage 映射，任何现有根因都不包含它们的独立计量。
6. 回到 JNI：gainmap（`extractGainmap`，仅在无 post-process 且不 conserveMemory 时）、
   可选 post-process（Java 回调）、`requireMutable` 判定、默认分配器下
   `Bitmap::allocateHardwareBitmap` → `HardwareBitmapUploader::allocateHardwareBitmap`
   → `AHBUploader::uploadHardwareBitmap` → `runSync` 到 `GrallocUploadThread`，
   期间执行 `glEGLImageTargetTexture2DOES`、`glTexSubImage2D`、`eglCreateSyncKHR`、
   `eglClientWaitSyncKHR`，并发出 `ATRACE_FORMAT("CPU -> gralloc transfer (%dx%d)")`
   （既有记录 188；`%dx%d` 是上传位图尺寸，即最终输出尺寸）。
7. 失败语义：`setTargetSize` 返回 false 时 JNI 抛
   `IllegalStateException("Could not scale to target size!")`；
   `setTargetSize` 在 `w<=0||h<=0`、`rowBytes==0`、`computeAllocationSize` 溢出、
   已有 crop 超出新尺寸、以及"要求 unpremultiplied 且非不透明时出现额外矩阵缩放"
   时返回 false（`hwui/ImageDecoder.cpp`）。这些是二级方案必须排除的形态。

### 2.2 BitmapFactory.decodeBitmap 链（`/1` 边界，保持不变）

- `BitmapFactory.java` 680/775 `Trace.traceBegin(TRACE_TAG_GRAPHICS, "decodeBitmap")`，
  849 为 `decodeFileDescriptor`；`libs/hwui/jni/BitmapFactory.cpp` 全文无 ATRACE，
  即点位只在 Java 层，span 覆盖文件读取、codec 解码、`inSampleSize` 采样、
  `needsFineScale`／密度 `scale` 的细缩放、分配、以及（默认分配器下的）硬件上传。
- 因此 `/1` 的"绑定 decodeBitmap 的 Running"实际是"调用线程在该 Java span 内的
  Running"，其中含等待（若发生 IO／上传 runSync）但不含上传线程 CPU。
- `ImageDecoder` 与 `BitmapFactory` 的 Options 不通用：`inSampleSize`、`inScaled`、
  `inBitmap` 都是 `BitmapFactory.Options` 字段；ImageDecoder 通过
  `setTargetSize`／`setTargetSampleSize` 表达尺寸，且默认 `inScaled` 语义由
  `computeDensity` 单独实现。混用只会在编译期或运行期失败。

### 2.3 点位语义小结

| 点位 | 线程 | 包含 | 不包含 | 计量口径 |
| --- | --- | --- | --- | --- |
| `ImageDecoder#decodeBitmap`（Java，resources 标签） | 调用线程 | 打开/头部读取、listener、密度、整个 JNI 调用 | 无体积／配置字段 | 现无类型化规则 |
| `ID#w=..;h=..;dw=..;dh=..;src=…`（Java，resources 标签） | 调用线程 | 覆盖同一次 decode 主体 | 只在 `resources` 类别开启时出现；`src` 非内容身份 | 现无类型化规则 |
| `ImageDecoder_nDecodeBitmap`（JNI，graphics 标签） | 调用线程 | 目标尺寸、颜色/crop 设置、堆分配、解码、gainmap、post-process、硬件上传与 runSync 等待 | 头部读取（在其之前）；上传线程 CPU | `image_decode` 类型化，Running 并集 |
| `Decoding WxH bitmap`（JNI 内层） | 调用线程 | 从解码到函数结束（含上传／后处理） | 堆分配（在其之前） | `image_decode` 类型化；`WxH` 是最终输出像素 |
| `getAndroidPixels`（hwui 内层） | 调用线程 | 纯 codec 解码（含读流） | 分配、缩放、上传 | 现无类型化规则 |
| `Handling scale/origin/crop`（hwui 内层） | 调用线程 | 任意目标尺寸引入的额外线性缩放 | codec 解码 | 现无类型化规则 |
| `CPU -> gralloc transfer (WxH)`（uploader，调用线程栈） | 调用线程（执行在 GrallocUploadThread） | 纹理 target 绑定、`glTexSubImage2D`、fence 创建与等待 | 上传线程 CPU | `bitmap_transfer`，只计调用线程 Running |
| `decodeBitmap`（Java，BitmapFactory） | 调用线程 | 上述 JNI 全部工作 + 头部读取 | 无尺寸字段 | legacy 规则，wall 口径（`/1` 门槛另用绑定调用 Running） |

**未写入 Trace 的字段**（因此不能从 Trace 反推）：源（编码）尺寸与目标尺寸的关系
（仅在 resources 标签的 `dw/dh` 下部分可见）、`inSampleSize`/`sampleSize`、
`mDecodeSize` 与额外缩放是否存在、crop rect、color space/config、allocator
（HARDWARE/SOFTWARE/SHARED）、mutable、post-process 是否存在、gainmap、动画帧数、
文件路径/URI 与内容代次、解码结果成功与否、分配字节与峰值内存、缓存键、上传线程
实际 CPU。`src` 文本只是应用侧描述，不能当内容身份或缓存键。

### 2.4 现有共用机制的适用性

- 身份与准入：`aosp_markers.h::work` 把 `ImageDecoder_nDecodeBitmap`、
  `Decoding <w>x<h> bitmap` 归为 `Work::image_decode`，`CPU -> gralloc transfer (…)`
  归为 `Work::bitmap_transfer`；`unit_supplementary_explanations.cpp::aosp_work_candidates`
  用同一线程、完整同步调用、完整调度覆盖的 Running **并集**计量，并写入
  `optimization_direction`／`verification`／`source_url`。legacy `image_decode`
  正则规则会剔除这两类类型化名称，避免同一 native 解码被墙钟重复计量。
- 平台：`platform()` 把 `aosp`／`android`／`guest`／`zhuoyitong` 都映射为 `android`，
  所以卓易通侧同样走类型化规则。
- 范围：`slices(finding)` 取 `native_frame_work_facts.functions`（findings 线程）
  与 `associated_pre_frame_functions`（`evidence_scope=aosp_frame_context`，
  按 `context_start_ns/context_end_ns` 裁剪）；`slices(finding,true)` 取
  `associated_render_functions` 且要求 `association=vsync_linked_render_thread`。
  `aosp_work_candidates` 同时接收 own + render，所以**类型化**图片点位在
  RT 上只要被正确关联也会成为 `image_decode` 候选（legacy 正则规则只取 own，
  这就是 RS1 里 RT 上 legacy 图片点位不晋升的原因之一）。
- 普通帧／Fence／启动：三者在 `unit_business.cpp` 里由同一个
  `project_optimization_advice(analysis["findings"], …)` 在 window/startup 复制
  之前完成，因此证据准入、门槛、方案装配完全共用；Fence/startup 的展示对象是
  同一 finding 的副本。
- 已确认缺口（保持一级，不由合同补造）：
  1. 合成／真实数据中若 RT 组件没有 `scope.platform`、或 RT 调用未被
     `RenderThreadAssociation` 关联，则 typed 图片候选不产生，只有 generic
     `function_load`；本次测试对这两种情况都断言不晋升。
  2. 帧前（pre-frame）图片点位只有在 `associated_pre_frame_functions` 里、
     且被 `aosp_frame_context` 上下文查询带出来时才进入候选；直接落在帧起点之前
     的普通函数行会被 `slices()` 裁掉，本轮测试确认不会产生 image 候选。
  3. `resources` 标签的 `ID#w=…` 与两个 hwui 内层 ATRACE 未映射，缺少
     "codec 解码 vs 缩放 vs 上传"的拆分计量。见 `handoff-3.md` 的共享增量要求。

## 3. 二级 A：ImageDecoder 目标尺寸（`image-decoder-target-size-contract/1`）

### 3.1 为什么以"实测输出像素"为基准

- `setTargetSize(w,h)` 的目标是**输出像素**，作用在方向（EXIF origin）与 crop 之后的
  输出空间：`mTargetSize` 是方向交换后的尺寸，`decode()` 先按 `computeSampleSize`
  解码到 `mDecodeSize`，再用方向/裁剪矩阵 + 线性缩放写到目标（`hwui/ImageDecoder.cpp`）。
- `Decoding WxH bitmap` 的 `WxH` 就是 `getOutputInfo()`＝crop 后最终输出像素
  （`jni/ImageDecoder.cpp`）。因此用它和声明目标比较，天然把方向、密度缩放、
  crop 都折进了同一个坐标空间，不需要（也不应该）从编码尺寸反推。
- `/1` 的"2 的幂次 inSampleSize"不适用于 ImageDecoder：它接受任意目标尺寸，
  内部自行选择采样并可能追加一次线性缩放。

### 3.2 合法条件（源码依据）

变换只在下列条件全部成立时给出，且都是调用方担保 + C++ 校验：

| 条件字段 | 取值 | 源码依据 |
| --- | --- | --- |
| `geometry` | `framework_orientation_no_crop_used_pixels` | 模板是无 listener 的 `decodeBitmap(source)`，AOSP 默认无 crop；方向由 `SkEncodedOrigin` 处理；crop 会让目标尺寸改变时 `checkSubset` 抛异常 |
| `density` | `target_pixels_include_density_no_intrinsic_density_consumer` | `computeDensity` 在有显式目标尺寸时返回 `DENSITY_NONE`（1909–1912），不再做密度缩放、位图密度为 NONE；因此目标像素必须已是"实际绘制像素"，且调用方不依赖内在密度／`getWidth()` |
| `decode_options` | `default_options_no_override_no_post_process` | 无 listener 即默认：immutable、默认分配器、无 post-process、无 color override、无 alpha mask、无 crop |
| `animation` | `decode_bitmap_single_frame_api` | `decodeBitmap` 固定 `preferAnimation=false`，只解一帧，不会变成 `AnimatedImageDrawable` |
| `color` | `no_color_space_or_gainmap_override` | 不改 `setTargetColorSpace`；gainmap 仍按框架逻辑提取（`extractGainmap` 会按同一缩放比例缩放） |
| `allocation` | `framework_default_allocator_unchanged` | 不调用 `setAllocator`；硬件／软件分配路径与失败回退保持框架行为 |
| `quality` | `reviewed_subsampling_and_linear_scale_allowed` | 需要人工确认清晰度可接受；任意目标尺寸多一次 `kLinear` 缩放 |

数值校验（C++，全部整数）：

- 目标 `w,h` ∈ 1..2^31−1；必须 `w<=实测W`、`h<=实测H` 且不相等（拒绝放大与无变化）。
- 目标宽高比与实测宽高比在"两轴各半像素舍入"容差内（`2*|w*H-h*W| <= W+H`，
  整数交叉相乘）。
- 目标在任一轴上不得比实测输出小 64 倍以上（`w*64>=W && h*64>=H`）：极端缩小无法由
  "实际绘制像素"解释，且会让上面的舍入容差失去意义。
- 声明目标像素与实测像素分别作为整数字段输出（不估算收益）。

### 3.3 变换（真实调用位置的前后代码）

模板 `add_target_size_listener`（默认）：

```java
// before（必须与 change_site 行的真实源码逐字符一致，行首尾空白忽略）
bitmap = ImageDecoder.decodeBitmap(source);

// after
bitmap = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> { decoder.setTargetSize(1008, 756); });
```

模板 `rewrite_literal_target_size`（已存在字面量目标尺寸时；字面量必须等于实测输出）：

```java
// before
bitmap = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> { decoder.setTargetSize(4032, 3024); });

// after
bitmap = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> { decoder.setTargetSize(1008, 756); });
```

可选 `declaration_prefix`（如 `Bitmap `、`final Bitmap `）只允许"标识符词 + 单个空格"
形式，用于匹配真实声明的左值；不是计算值。

无法覆盖的形态（保持一级，写入交接）：已有的变量目标尺寸
（`setTargetSize(targetW, targetH)`）、多行 lambda、`decodeDrawable`、
`createSource(...)` 内联、`BitmapFactory` 与 `ImageDecoder` 混合语句。

### 3.4 拒绝原因（保持一级）

`image_decoder_sampling_contract_missing`、`image_decoder_decode_binding_missing`、
`image_decoder_wrong_api_binding`、`bound_image_decode_not_core_work`、
`image_decoder_measured_output_size_missing`、`image_decoder_use_or_geometry_unknown`、
`image_decoder_frame_color_or_allocation_unknown`、
`image_decoder_options_or_quality_unknown`、`image_decoder_target_dimensions_invalid`、
`image_decoder_target_not_a_downscale`、`image_decoder_target_aspect_changed`、
`image_decoder_target_scale_implausible`、
`image_decoder_change_template_unsupported`、
`image_decoder_change_expression_unsupported`。

`image_decoder_wrong_api_binding` 是"误套 API"的显式出口：合同把
`BitmapFactory.decodeBitmap`／`Decoding …` 绑成 ImageDecoder 的 `decode`，或把
ImageDecoder 发射名绑给 `/1` 的 `decode`，都不会晋升。

### 3.5 不承诺的部分

- 不承诺 CPU／内存收益：缩小目标像素会减少 codec 输出像素与硬件缓冲尺寸，但会
  引入 `Handling scale/origin/crop` 的一次线性缩放；净效果必须在同内容、同质量
  目标上实测（`Running` 并集、上传区间、峰值内存）。
- HEIF/AVIF 可能经 MediaCodec 在其它线程解码，调用线程的 Running 只证明其等待
  与自身工作；不改其归因。
- 动画（`decodeDrawable` → `AnimatedImageDrawable`）、crop、颜色管线改动都不在本
  变换内。

## 4. 二级 B：重复解码复用（`image-decode-reuse-contract/1`）

### 4.1 完整键（缺一项即一级）

| 键要素 | 字段 | 依据 |
| --- | --- | --- |
| 资源与内容代次 | `resource_semantics=identical_resource_and_content_generation`、`content_sha256`、`resource_generation` | 文件/内容可能被替换；`src` 文本不是身份 |
| 尺寸与配置 | 实测输出像素必须相等（trace），`configuration_generation` | `Decoding WxH` 相等是尺寸/配置相同的可测前提 |
| 方向/裁剪/变换 | `geometry_semantics=identical_size_orientation_crop_transform` | 同一 Source + 同一模板（无 crop/listener）保证，但需担保 |
| 解码模式与对象可复用 | `decode_mode_semantics=identical_default_decode_mode_and_object_reusable` | 两次都是默认选项的 immutable 结果；可变或经 post-process 的结果不可共享 |
| 生命周期 | `lifetime_semantics=first_result_outlives_second_use` | 第一次结果必须在第二次使用期间有效 |
| 失效 | `invalidation_semantics=no_invalidation_between_bound_calls` | 两次调用之间不得有缓存失效/替换/内容变更 |
| 目标请求代次 | `request_generation_semantics=same_target_request_generation` | 两次解码必须服务同一目标请求代次 |

调用证据：两次都是同一线程的完整同步 `ImageDecoder_nDecodeBitmap`，
第二次 `start>=` 第一次 `end`，第二次 Running 达到既有 10% 贡献门槛，
且两次都能取到各自嵌套的 `Decoding WxH` 且尺寸相等。

### 4.2 变换

```java
// before（相邻两行，必须与 change_site 处源码一致）
bitmap = ImageDecoder.decodeBitmap(source);
duplicate = ImageDecoder.decodeBitmap(source);

// after
bitmap = ImageDecoder.decodeBitmap(source);
duplicate = bitmap;
```

不新增缓存对象、不跨调用、不改其他调用；不承诺收益，只复用已有实测解码结果。

### 4.3 为什么不做更多

- 跨帧／跨请求缓存需要真实缓存实现、容量与失效策略，属于"新缓存系统"，
  超出本轮范围且没有 Trace 可证的命中率。
- 纹理／context 复用需要 context 代次、纹理内容身份与上传需求的可观测事实；
  当前 `texture_reuse` 配方无专项模块，列交接需求。

## 5. 外部证据缺口（不得由公开源码补出）

1. 真实业务位置：哪个应用的哪一行调用 `ImageDecoder.decodeBitmap`、其真实使用像素、
   是否消费原始像素／缩放、是否依赖 intrinsic density、质量容忍度——全部需要审查方
   提供；本轮全部使用合成 fixture。
2. 设备／构建：`frameworks/base` 提交只证明上游代码；OEM／鸿蒙移植版本的
   `libs/hwui` 是否同源、`resources` 类别是否可采、HEIF 后端是否 MediaCodec，
   均未知（`device_source_location_verified=false`）。
3. 真实 Trace：是否真的采集到 `ImageDecoder_nDecodeBitmap`／`Decoding`、
   是否落在被关联的 RT 组件、是否存在帧前上下文查询，均未在真实 Trace 上验证。
4. 复用：无真实"同一内容被重复解码"的 Trace + 业务代码证据；不推断命中率。
5. 格式：PNG/JPEG/WebP/BMP/ICO 等经 `SkCodec` 同步解码的路径按源码语义适用；
   HEIF/AVIF 可能经 MediaCodec 在其它线程解码（未核实）；动画 GIF/WebP 走
   `decodeDrawable`／`AnimatedImageDrawable`，不适用于本变换；gainmap 在缩放后的
   正确性未验证。

## 6. 实现、测试与状态

- `native/unit_image_solution.h/.cpp`：新增两个合同分支，`/1` BitmapFactory 分支
  原文保留（原因字符串、字段、算法不变），`prepare_image_change` 固定优先级
  `image_decoder_target` → `image_decoder_reuse` → `bitmap_sampling`，无静默回退。
- `tests/test_native_image_solution_rs2.py`：BitmapFactory `/1` 回归、
  ImageDecoder 正例（普通帧/Fence/启动 × aosp/guest）、字面量重写、声明前缀、
  边界拒绝（像素用途/几何/密度/动画/颜色/分配/选项/质量）、放大与等尺寸、
  宽高比、非法尺寸、方向（交换输出）、误套 API 的两个方向、缺少实测尺寸、
  异步端点、小解码借用、schema 不静默切换、合同缺失保留原原因、
  主结论与统计不变、复用完整键正例、六类键缺失、内容代次非法、
  时序/几何/单调用/小第二次解码、表达式非法、RT 与无关线程与帧前不晋升、取消。
- **未构建、未运行**：本机 sandbox 只允许读与 fs 工具写，无法编译 DLL 或执行
  pytest；`clang++ -std=c++17 -fsyntax-only -Wall -Wextra -Werror` 已通过
  （当前共享头）。集中构建、真实 ABI 回归、`/1` 冻结对照与成本检查由 Agent 4
  执行。详见 `handoff-3.md`。
