# 列表、IO、图片：证据约束的二级方案（RS1）

文档定位：RS1/RS2 研究与历史实施证据，不是当前服务已发布方案的清单，也不恢复旧协作任务。
当前报告是否生成优化建议、是否缺少事实或总结失败，以该任务实际报告为准；
现行展示边界见[报告契约](frontend-report-contract.md)及[部署核对记录](deployed-service-doc-audit-20261111.md)。

后续协作入口：[RS2三专项与集成任务](agent-tasks/resource-solutions-rs2/README.md)。
该任务拆分不表示后续能力已经实现，RS1验收及限制仍以下文为准。

2026-10-18。在BR1之后继续既有20种配方，不增加模板数量。本轮只增加三种可核验的
原生变换，不改变原首条根因、既有补充解释、状态时长、统计、事实缓存或查询预算。
适用卓易通与AOSP，共用普通帧、Fence、启动的原生advisor。没有默认部署或设备修改。

## 公开源码核对及点位的能力边界

固定源码和本次重新获取的SHA256保存在
`outputs/resource-solutions-20261017/research-receipt.json`，包括Linux filemap参考共六份成功获取。

| 来源 | 核对结果与代码位置 | 对二级方案的约束 |
| --- | --- | --- |
| [RecyclerView.java](https://android.googlesource.com/platform/frameworks/support/+/edd8bafb328feda384a1048242a66d77f12b6699/recyclerview/recyclerview/src/main/java/androidx/recyclerview/widget/RecyclerView.java) | 346定义RV FullInvalidate；2202–2208在首次布局或全量改变时进入；8262通知onChanged；8321两参notifyItemRangeChanged走null payload | FullInvalidate不是业务全量刷新的充分证明。必须另有同Adapter通知来源、完整绑定输入、观察者副作用及当前代次的源码审查。无payload仍触发完整绑定，不假设局部payload |
| [DiffUtil.java](https://android.googlesource.com/platform/frameworks/support/+/edd8bafb328feda384a1048242a66d77f12b6699/recyclerview/recyclerview/src/main/java/androidx/recyclerview/widget/DiffUtil.java) | 约38–49行要求diff使用期间列表及比较属性不可变；832起dispatchUpdatesTo按更新序列通知 | 本轮不从点位猜插删移动或通用DiffUtil回调。仅相同顺序唯一身份、相同数量、一个连续的局部内容变更区间晋升 |
| [BitmapFactory.java](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/graphics/java/android/graphics/BitmapFactory.java) | 133起inSampleSize；inScaled默认true；680、775发射decodeBitmap，849另为decodeFileDescriptor | decodeBitmap没有源/目标尺寸、资源版本或缓存键。不能由同名解码推断重复，更不能给ImageDecoder使用BitmapFactory.Options |
| [BitmapFactory.cpp](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/jni/BitmapFactory.cpp) | 171–184处理codec尺寸舍入；314读取sampleSize；196、207选采样尺寸和必要细缩放 | 二级只改实际BitmapFactory调用的采样参数；正整数像素、无密度缩放/裁剪/旋转、允许采样、无inBitmap和共享Options时才成立；输出几何下界不等于实测Bitmap尺寸 |
| [pread系统调用](https://man7.org/linux/man-pages/man2/pread.2.html) | 显式偏移，不改变文件偏移；成功也允许短读，错误返回-1 | 只允许同一不可变普通文件打开代次的重复读取复用，首次非完整成功仍保留第二次pread。不能删fsync、改变写入/持久化或对可变数据复用 |

[官方图片指南](https://developer.android.com/topic/performance/graphics/load-bitmap)说明按目标
像素选择2的幂次采样。本轮算法在C++计算两个维度都仍覆盖目标的最大2次幂；不把解码
墙钟或字节减少直接换算为丢帧收益。

[Linux v6.6 filemap.h](https://github.com/torvalds/linux/blob/v6.6/include/trace/events/filemap.h)
声明页缓存增删事件，ofs来自folio->index << PAGE_SHIFT，是缓存页位置，并非pread请求
偏移或返回字节数。此版本仅作公开语义参考，不声称就是设备内核。

文本/SYS原生mm_file保留dev和原始ino；它只证明文件关联，并非pread参数、访问次数、
块设备完成或该文件独占整段IO责任。当前FileIoEvent也没有offset/length/result，不能
冒充已有精确访问记录。Trace Streamer缺少这些资料时仍保留原IO根因，不伪造二级。

## 共用原生实现

`unit_resource_solution.h/.cpp`暴露一个纯函数：

```cpp
SolutionEvidence prepare_resource_change(const std::string& recipe,
    const Value& finding, I tid, const Value& context, const ControlView&);
```

复用已经准入的机制、同线程完整同步调用、调度覆盖和现有帧/RT/帧前组件，无新Trace
查询、不重新解析、不额外消费预算。一级机制必须已准入；二级具体调用仍须满足同一10%贡献门槛：列表仅统计该FullInvalidate内部真实RV bind/create的Running并集，图片统计被绑定decodeBitmap的Running，IO统计第二次被绑定读取内的实测IO。细小点位不能借同帧其他工作的根因晋升；不为方案改变原根因选态与门槛。`OptimizationEvidence`统一校验source hash、作用域、
线程生命周期、构建映射、运行意图和真实源码文件。只接受<=1MiB只读普通文件，沿用
<=16MiB/1024项内容缓存；实际前置源码块逐行匹配且不能位于注释/字符串中。
未提供外部合同不读文件。旧debug与BR1沿用同一验证器。

新增可选合同仍位于`sources[].optimization_evidence`，外层保持
`optimization-evidence/1`；不增加CLI参数、配置或Python决策。新增方案知识版本
`optimization-knowledge/4-resource-solutions`只改变方案身份；根因和事实缓存身份不变。

### 列表：list_update

`schema=list-update-contract/1`、非空evidence_ref、adapter_identity、generation，
full_invalidate精确绑定`{name,start_ns,end_ns}`。四个明确审查语义：

- snapshot_semantics=`immutable_complete_bind_inputs`：两个快照的所有绑定相关属性已纳入hash。
- notification_semantics=`same_adapter_notifyDataSetChanged_caused_this_full_invalidate`。
- observer_semantics=`range_change_equivalent_no_full_refresh_side_effects`。
- publication=`same_adapter_main_thread_current_generation`。

old_items/new_items各为最多4096项`{id,bind_sha256}`。C++逐项校验身份唯一、数量和顺序
一致，计算真实改变区间；零变化、全量变化、分散多区间、插删移动或无完整hash不晋升。
adapter_expression为简单标识符，真实源码单行`adapter.notifyDataSetChanged();`经核验后，
按计算值输出`adapter.notifyItemRangeChanged(start, count);`。同Adapter关系和副作用语义
是调用方审查的外部事实，不是Trace自动证明。

build.components中唯一`recyclerview`，repository与上表frameworks/support、commit固定匹配，
capture=`{format:atrace,namespace:application}`，mapping_evidence非空。

### IO：pread_reuse

`schema=pread-reuse-contract/1`、evidence_ref、dev、原始ino、file_generation。
first_read/second_read绑定同一责任线程的两个完整同步调用；第二次必须包含实测IO，
且同线程原生IO文件证据必须含同dev/ino。两条独立first_access/second_access记录均含
`{dev,ino,file_generation,offset,length,result}`，与合同公共字段逐项一致；成功完整读取，
正length<=1MiB，offset+length<=2^53-1。参数/返回值来自审查记录，绝不从mm_file生成。

必须提供以下语义及真实调用点映射：

- file_semantics=`immutable_regular_file_same_open_description_generation`。
- call_mapping=`bound_markers_enclose_only_corresponding_pread`。当前常规采集不保证有此包装点位。
- read_effects=`no_per_read_validation_or_observable_side_effects`。
- buffer_effects=`distinct_valid_nonoverlapping_destinations_first_unmodified`。
- failure_semantics=`repeat_validation_not_required_fallback_on_short_or_error`。

五个不同的简单标识符fd_expression、first_buffer、second_buffer、first_result_expression、
second_result_expression构成真实相邻两行pread赋值。C++校验源码后输出：保留第一次pread，
仅完整成功时memcpy到独立目标缓冲并复用返回值，否则仍执行第二次pread。没有跨帧缓存、
无预读、不合并任意文件、不改持久化。构建唯一application组件，repository/40位commit/
映射和实际change_site精确匹配；采用POSIX普通文件语义，不宣称研究了某私有libc实现。

### 图片：bitmap_sampling

`schema=bitmap-sampling-contract/1`、evidence_ref、decode绑定真实decodeBitmap及实测CPU。
完整content_sha256、configuration_generation、source_width/height及target_width/height，
像素范围1..INT32_MAX。条件明确为：

- pixel_use=`display_only_no_zoom_or_pixel_consumers`。
- decode_options=`fresh_unshared_no_inBitmap_no_density_scaling`。
- geometry=`unrotated_no_crop_full_image_target_pixels`。
- quality=`reviewed_subsampling_allowed`。

options_expression、bitmap_expression、path_expression三个不同简单标识符。真实源码块
必须恰为inScaled=false、inSampleSize=1及BitmapFactory.decodeFile(path, options)赋值三行。
只替换sampleSize为C++计算值；不能安全降采样时保持一级。不会产生图片缓存命中、资源
复用或固定字节收益结论；实际codec尺寸、色彩、质量及目标变化必须验证。

构建唯一framework组件，frameworks/base repository与上表commit精确匹配，capture及
mapping_evidence要求同列表。

## 信任、验证与剩余项

上述输入是集成方提供的源码/数据/业务语义证据，C++验证原生观测绑定、参数一致性、
计算结果和源码内容。哈希不证明文件已部署，`device_source_location_verified=false`。
普通approved=true或research_level=2不能晋升。缺失/冲突只降级，不令原根因分析失败；
取消仍抛出中断。缺文件名时保留dev/ino，不以文件映射失败压掉IO根因。

所有修改后集中构建、真实ABI回归、旧库严格对照与成本检查。结果见下方验收记录；
验收不代表全部历史测试或真实业务优化效果已通过。

RS1交付时尚未覆盖结构/多区间列表diff和ImageDecoder；RS2已实现稳定身份的结构/多区间
差量、相邻pread合并、实测ImageDecoder目标尺寸与相邻解码复用，状态以
[集中集成记录](agent-tasks/resource-solutions-rs2/integration-results.md)为准。
仍未覆盖Compose/Lazy列表、观察者自动语义提取；可变文件、通用块IO合并、只有mm_file
而无访问记录的精确重复识别、文件路径型官方采集的pread参数重建；通用图片缓存键、
EXIF/裁剪/密度变化、真实设备正向业务补丁与收益。
控制台没有自动收集上述外部合同，普通Trace仅有阶段点位时仍一级。集成不得用示例
合同替代真实证据。上述边界是未完成能力，不以模板声称全面二级覆盖。

联合RenderThread测试还明确了一级边界：IO已能以实际RT责任线程进入共用方案；将
列表或BitmapFactory点位放入RT的合成数据，当前联合调查仅支持function_load，未给出
类型化列表/图片机制，因此本轮不晋升、不从外部合同反推一级根因。此类RT类型化工作
归因属于仍需独立验证的缺口，不为通过方案测试改变旧根因或将generic load伪装为image。

## 集中验收结果

收据目录：`outputs/resource-solutions-20261017/`（目录使用本轮开始日期）。

| 检查 | 最终结果与范围 |
| --- | --- |
| 生产构建 | 63个生产模块、12组原生smoke通过；C++17/O3/Wall/Wextra/Werror未放宽。最终112.582秒，59个生产对象缓存命中、4个编译；构建后源码快照校验通过；build-final3.log |
| 实际ABI回归 | 316项通过，118.01秒；含新资源方案62项及先前254项相关回归；pytest-final.log。不是全仓测试 |
| 联合RT补充 | 9项通过，1.07秒；3个IO正例、6个严格拒绝从generic function_load晋升列表/图片的反例；pytest-render-final.log。与上述回归为不同用例，共325项 |
| 具体变换验证 | 真实ABI输出IO代码片段后再用C++编译运行，验证完整成功只读一次、短读/错误仍读第二次、目标字节和返回值保持；不只断言文本包含模板 |
| 旧库严格对照 | 上轮BR1候选库与本轮36个同输入场景，整份primary_conclusion、hypotheses、既有解释、状态、责任/时序、预算和统计相等；新增18个资源合同场景全部可输出二级；previous-comparison.json、comparison-final.log。未修改冻结基线 |
| 两份真实ftrace | donghu和donghu_tieba_frame窗口各3/1条finding，完整原窗口事实、目录、根因、预算和统计相等；都无真实外部合同，新增方案为0。real-comparison.json；仅兼容验证，无真实正向收益证明 |
| 文档/报告 | 20项架构测试通过；UML131类、04视图同步；6组现有JS脚本通过。报告不二次求解/改根因 |
| 局部成本 | 5轮交替执行36个小型本地合成单元，各用例中位数合计本轮2.24742秒/旧版2.09453秒，增加约152.9ms。其中18个资源场景0.59976秒/0.54292秒，增加约56.8ms，单项差值约-2.08至12.02ms。包含文件读取/调度/缓存波动，不是4000份吞吐或实机收益；cost-previous.json |

首轮集中行为回归303通过/13失败，日志pytest.log保留：修复列表点位string_view借用
临时字符串的生命周期错误；IO方案改为复用已支持根因中的整帧文件身份，避免因展示
请求只覆盖D-IO小区间而丢失已取得证据；未扩大取证范围或将每文件分摊估计当实测。
三项测试对照最初使用不同目录，现改为同一输入路径，保留完整证据引用比较。

首批RT补充假定点位必然产生类型化机制，实际6项只产生既有function_load；保留失败
日志pytest-render.log，并按上述一级边界改成明确拒绝准入测试，未改变旧根因规则。
这不是RT列表/图片能力已完成的声明。

Anaconda的psutil Python文件/扩展版本混装导致一项环境失败；仅从已有缓存wheel在本轮
输出目录安装psutil6.1.1并加入本次测试进程PYTHONPATH，未修改全局安装/私人配置。
初始脚本PYTHONPATH/Node模块路径及Node --test的EPERM也保留日志；最终使用已配置的
依赖路径、逐个运行现有JS脚本，全组通过，未修改测试内容或生产环境。

新增调用按来源建立借用指针索引，保留重复source_id歧义拒绝，避免批量finding重复扫描
完整来源清单；不复制Trace事实。局部成本检查确认构建manifest中源码/头文件未变化。
最终候选DLL SHA256：`0e91d2965bca2127e40ba51b29d7561dbd3b2d085bfdb6c1b7935afc112da5d5`。
未更换默认DLL、重启服务、自动打开报告或提交真实Trace。

## RS2公共证据接入与统一集成

Agent 4独立接入已有source_contexts中的显式合同/bundle，按来源冻结资料和去重源码，
传递hash绑定的紧凑asset给共用C++核验；普通、窗口及启动装配共用输入模块。
源码字节/精确代码块核验独立为SourceSnapshotVerifier，拒绝未支持的词法/条件分支，
不把源码文本匹配当作符号或部署证明。缺资料仍一级，不改原首根因和统计。
实施及限制见[接入说明](agent-tasks/resource-solutions-rs2/evidence-intake.md)。
统一构建、487项回归（486通过/1项既有失败）、38场景兼容及局部成本结果见
[RS2集成记录](agent-tasks/resource-solutions-rs2/integration-results.md)。上面的RS1结果
不覆盖RS2新实现；RT类型化、外部业务采集和实际收益等剩余项以集成清单为准。
