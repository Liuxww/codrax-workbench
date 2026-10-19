# RS2：专项统一集成与集中验证

2026-10-18，Agent 4。列表、IO、图片三份handoff齐备后统一接入。此记录区分实际结果、
首次失败及仍缺证据的能力；不使用RS1通过数替代RS2验收，不更新冻结基线。

## 已接入的生产链路

| 项目 | 实际接入 |
| --- | --- |
| 列表 | `list-update-contract/1`兼容；`/2`支持稳定唯一身份的多区间与插删移动，原生计算通知序列 |
| IO方案 | `/1`兼容；`pread-reuse-contract/2`仅接受同一不可变打开代次的连续读取，生成短读/错误回退代码 |
| 图片 | BitmapFactory `/1`兼容；ImageDecoder实测输出像素、目标尺寸、相邻重复解码与完整语义键，不引入通用缓存 |
| 一级与共享准入 | 复用原机制、责任线程、贡献门槛和结论ID；外部合同不能制造一级，原首根因与统计不得变化 |
| 原生IO事实 | `SourceQueryGeneration`懒建`IoAccessIndex`；同一source-local mutex内查询，使用现有D-IO范围，最多256条并显式截断 |
| 新证据投影 | 追加`kernel_wait_context.block_requests/file_accesses/access_evidence`；保留原`io_requests`，不把块设备范围当文件偏移、完成线程当等待责任主体 |
| 真实资料输入 | 普通/窗口/启动接入显式source_contexts/bundle，冻结来源/hash/源码字节并传紧凑asset；C++统一核验，不在Python重建事实 |
| 源码核验 | 共享`SourceSnapshotVerifier`；精确字节与代码块，拒绝未支持的词法/条件分支；符号/部署仍是外部声明，不声称AST或已部署 |

三个专项签名及既有recipe路由不变，知识版本未因专项合同扩展而升级。新事实要求将
fact/parser身份分别升级至`trace-facts/21-precise-block-requests`与
`trace-parser/22-precise-block-requests`；持久化generation 4及旧结果读端保留。
旧存储缺新族为unavailable，不是“没有IO”。没有替换默认DLL、部署或重启服务。

原生事实只添加新观察面。集中真实Trace对照发现位置化解码曾扩大`io_intervals`、
修改旧质量计数，现已将旧显式字段测量投影与新请求事实分开，新问题只记
`block_request_quality`和新族覆盖。该边界不允许新证据悄悄改变原测量/统计口径。

## 交付与源码依据

- [列表交接](handoff-1.md)及[固定源码/Trace语义](research-1.md)。
- [IO交接](handoff-2.md)及[块/文件/范围边界](research-2.md)。
- [图片交接](handoff-3.md)及[ImageDecoder/采样/复用边界](research-3.md)。
- [公共接入与词法核验](evidence-intake.md)。公开源码不代替设备构建与业务语义证据。

Agent 4新增/修改共享文件：`native/unit_investigation.cpp`、`unit_sources.cpp`、
`fact_store.cpp`的统计兼容边界、`unit_optimization_evidence.*`、
`unit_source_verification.*`；Python仅为`optimization_evidence_input.py`、
`run_admission.py`、`mode_execution.py`、`run_identity.py`、`trace_versions.py`及生产
构建名册。专项策略没有另写或在Python复制。两个新增原生smoke链接相同生产对象。
集成中修改两份新测试夹具的原因见下方，不更新冻结输出或私人配置。

## 集中验证记录

收据和完整日志位于本机忽略目录`outputs/rs2-integration-20261018/`。

结论：三个专项已统一接入，最终原生构建/新增路径/旧根因与统计兼容验证通过；
集中Python回归仍有1项旧库也失败的报告标题断言，不能称全绿。缺设备证据的能力
继续保持未知，未在此声称全面二级覆盖或实机收益。

| 阶段 | 实际结果 |
| --- | --- |
| 首次生产构建 | 67个生产模块、14组原生smoke通过；C++17/O3/Wall/Wextra/Werror，299.943s；`build.log` |
| 首次集中测试 | 474 passed / 13 failed，177.92s；`pytest-first.log`，全部保留 |
| 夹具修正后 | 486 passed / 1 failed，554.48s；`pytest-final.log`，剩余为既有报告标题断言 |
| 旧库确认 | 同一旧标题断言在RS1库上也失败，1 failed/1.68s；`pytest-old-report.log`；未调整该断言或业务输出 |
| 原生兼容修复首构建 | smoke检出空`block_request_quality`访问；补只读可选对象检查，失败日志`build-compat.log`保留 |
| 最终生产构建 | 67个生产模块、14组原生smoke通过，293.739s；66生产对象缓存命中、1个编译，构建期间源码/头文件未变；`build-compat2.log` |
| 最终集中回归 | 486 passed / 1 failed，115.84s，487项；`pytest-compat.log`。只剩上方既有报告断言。新显式字段测量兼容测试已加入；IO索引独立编译包装不重复运行，其同一C++断言源码已在最终14组smoke中链接最新生产对象执行 |
| 旧新库严格对照 | 36个同路径同配置场景+2个真实ftrace窗口，38/38无未解释差异；整份首根因/hypotheses/旧解释、状态/责任/时序、预算、统计、旧IO测量与质量计数相等。仅追加新族覆盖和kernel_wait_context中的新证据；`comparison-compat.json/log` |
| 真实Trace范围 | donghu/donghu_tieba_frame约3.54/1.94MB，原窗口各3/1条finding，旧质量计数322/341及旧IO族行数0/0保持。新族保留请求观察198/276条（包含缺失端点等未知形态），不当作全部已完成请求；兼容验证，不是二级实机正向真值 |
| 局部成本 | 三轮交替运行36个小型同输入单元，逐场景中位数合计旧3.6117373s、新3.6727296s，增加约60.99ms（1.69%）；含本地解析/查询/方案与文件读写波动，不是纯内核或大批量吞吐；`cost-compat.json/log` |
| 报告JavaScript | 六个脚本均exit 0；方案/结论/证据/源码引导/调度/建议布局；`report-js-results.json` |
| UML | 04-kernel生成、148个命名元素模型校验通过；`uml.log`；不是C++运行验证 |

最终候选：`outputs/rs2-integration-20261018/perfsage.dll`，SHA256
`f2a5d7766591e73c1d114d8bda88d3a74cbacab1a5f67897c138e57e4dfe4538`。
成本检查结束后构建manifest的所有源码/头文件hash仍一致。候选只在测试进程通过
PERFSAGE_NATIVE_LIBRARY使用，没有替换默认库或自动打开报告。

首轮失败的准确分类：

1. 新IO集成夹具把100号UI线程写成`worker-100`且在末尾追加旧时间事件，改变了被选
   应用身份；保留真实线程名并按时间排序后，7条原生接入/缺端点测试通过。
2. 图片对照用了不同输入路径，证据引用自然不同；改成同路径原输入逐字段对照。
3. 图片反序测试伪造不存在的调用边界，正确出口应先拒绝绑定；改用两个真实调用反序，
   明确验证顺序拒绝。无关线程测试原先仍保留主线程有效解码；现改成主线程无帧内
   解码、另一CPU的完整调度/同步解码，保持“不关联不晋升”的原断言。
4. 真实Trace首次对照另发现旧`io_intervals`/quality_count变化，不能按“新增字段”忽略。
   已修复投影边界并新增原显式字段测量兼容测试；首次未分类差异完整保留在
   `classified-comparison.json`与`rs2-real-before-compat.json`。

本机Anaconda的psutil文件/扩展混装、Jinja2过旧；测试进程只使用输出目录的已有psutil
6.1.1和校验SHA256的Jinja2 3.1.6纯Python wheel，不改全局安装。依赖获取失败/取消
和最终wheel收据均保留；不能将环境失败当成业务通过。

## 未解决、未覆盖及证据限制

1. **既有报告标题断言未通过**：Fence时间回退样例期望`shader_compile高负载`，当前
   报告显示`Shader 编译延迟成帧`；RS1 DLL+当前Python同样失败。原生整份首根因与
   统计的兼容性需看最终对照，不能把这一项写成全绿，也未重生成基线掩盖。
2. RT列表/BitmapFactory只有generic function_load时仍不晋升类型化机制；没有通过
   外部合同反推一级。Compose/Lazy、payload映射及观察者语义自动采集尚未实现。
3. 没有确认带精确块请求/错误的真实设备正向样本；真实ftrace只做兼容对照。官方
   文件访问索引有原生测试，完整官方导出到finding的正向端到端样例仍缺。Trace
   Streamer缺失的mm_file不新增旁路/伪造；块设备请求不能代替文件dev/ino。
   `in_flight`窄索引有原生测试，尚未进入生产因果分支；仅看到在飞请求不证明谁在等它。
4. syscall pread64的fd/偏移/返回值、块bio、ext4/f2fs同步点位、跨帧/可变文件复用和
   通用预读未接通。二级读取语义仍需设备/业务提供，不以mm_file页缓存事件填充。
5. 图片不支持通用跨请求缓存、纹理/context复用、变量目标尺寸、多行lambda、
   decodeDrawable/动画；Skia、HEIF/AVIF跨线程与gainmap缩放尚缺完整核验/实机真值。
   目标尺寸变小会引入缩放，净收益需测量；不填写虚构estimated_gain。
6. 显式证据接通不等于自动业务采集：控制台专用证据UI、多scope合同目录、多变更
   位置变换未实现；无资料保持一级。符号归属和设备部署未获AST/设备独立证明。
7. 未做4000份性能或真实业务改码收益验证，未做独立MSVC编译矩阵；局部成本不能
   外推64核服务器吞吐。全仓其他改造不在本轮回归范围。
