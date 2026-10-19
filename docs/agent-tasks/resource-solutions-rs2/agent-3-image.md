# Agent 3：图片准备机制、尺寸与复用方案

你是RS2 Agent 3，直接完成本任务，不再启动其他Agent。
项目：`F:\Pythonproject\PerfSage`。

先读AGENTS.md，docs/architecture-v1的README.md、contracts.md、migration.md，本目录
README.md、contracts.md及docs/native-resource-solutions.md。先解释一级问题再给二级方案。

## 现状和目标

现有image_target_size只对真实decodeBitmap、已审查BitmapFactory调用和完整目标像素
条件计算inSampleSize。不能将ImageDecoder套用BitmapFactory参数；仅同名解码也不能
证明重复、可缓存、可降采样。当前联合RT只有generic function_load时不晋升。

## 按优先级实现

1. 固定AOSP公开源码，追清BitmapFactory/ImageDecoder到codec、EXIF/方向、密度/
   crop/目标尺寸、分配、后处理和纹理上传的实际执行链；核对同步/异步Trace发射
   位置与线程、是否含文件读取/等待、父子工作如何计量、哪些字段并未写入Trace。
2. 对照已有image_decode、image_encode、texture_upload等共用机制，核实普通帧、
   帧前、RT和启动的实际适用性。缺少类型化一级机制时提交明确共享规则增量，
   由Agent 4接入；不从外部“允许采样”合同反推CPU原因。
3. 优先补ImageDecoder目标尺寸方案：以实际使用方向/裁剪/密度后的目标像素和合法
   API行为为依据；保持画质、动画帧、颜色/增益图、硬件/软件分配等边界。给出真实
   调用位置的前后代码，不能只新增“使用小图”描述。
4. 再补重复准备/复用：完整键至少核对资源与内容代次、尺寸/配置、方向/裁剪/变换、
   解码模式与对象可复用性、失效与目标请求代次。需要时区分解码复用和纹理/context
   复用。输入等价、资源生命周期或失效缺一项就保留一级，不从相同函数名推断缓存。

优先AOSP和卓易通；不扩成图片加载框架全量支持或新缓存系统。公开源码和真实业务/
设备证据分开列出，不估算未测得的CPU/IO/GPU收益。

## 文件与协作

独占native/unit_image_solution.h/.cpp；tests/test_native_image_solution_rs2.py及同前缀
测试；本目录research-3.md、handoff-3.md。先确认归属，不能覆盖其他人的文件。
实现contracts.md的prepare_image_change。Agent 4先移动已有image_change并交出模块。

公共根因分类、unit_supplementary_explanations、fact schema、查询入口、源码读取验证、
构建/UML都由对应所有人修改。你提供精确函数/点位/字段/源码块验证要求，不另维护
规则表，不新增Python图片判断，也不复制整份Trace/函数树。

## 测试与交付

所有修改后交集成负责人集中构建/验证。新测试覆盖BitmapFactory旧行为、ImageDecoder
新行为、不同API误套、过小贡献/完整性不足、方向/密度/crop、放大/原始像素消费者、
动画/配置/颜色、内容或请求代次变化、完整/不完整复用键、异步点位、取消。

普通帧/Fence/启动，主线程/RT/帧前都验证：一级不足必须拒绝，明确的一级加充分方案
证据才为正例。验证实际参数计算/失效/效果语义，不能只断言模板中出现缓存或resize。

交付固定源码和Trace发射位置、一级因果与责任模型、具体变换/排除/验证条件、修改文件/
接口、共享接入要求及真实证据缺口。将不可解决问题/未覆盖格式/未跑测试写handoff-3.md；
原第一条根因及统计必须保留，生产接通并通过集中验收前不能声明整体完成。
