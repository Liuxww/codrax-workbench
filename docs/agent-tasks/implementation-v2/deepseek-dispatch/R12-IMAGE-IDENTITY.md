# R12-IMAGE-IDENTITY：将已审解码研究接入实际原生分析

这是研究蒸馏到业务代码的任务，不重做研究。先读AGENTS、本目录README、R12、
D12/D14及原ledger。只服务丢帧和启动，不接上传F03/中断/响应慢。
当前可验证候选仍由A01推进；本任务使用隔离副本，交下一批，不修改其构建输入。

## 固定输入及独占边界

- 已审六项研究 `outputs/external-cooperation/G02-RG8-A10-R2-REVIEW/delivery.json`，
  SHA `f4707ee50b4d3642d43fe89ee9d21b2d53345a42ff388f75344ab9a12d787fd3`。
  **只实现限定accepted的RP29.F01**，不把F03或R05/P05升级为已接受。
- `docs/agent-tasks/sprint-20261018/A10-RG8-revision.md`，
  SHA `0bad69ce73927ff295bcf8122d2464093f1c8a2a4e84ba84071fdf3b02120978`；
  成本件 `A10-RG8-costs.md`，SHA `f171812dc31bdeb212b31c4cf20e350fb512db4b3f998dd890ce73f7e8fffb32`。
- 当前真实消费者 `native/unit_image_solution.cpp`，
  SHA `6e5efc4c4505953d1bfab7f2f1f4d094e409389f727b03dc71763dff373d88a0`；
  `native/unit_image_solution.h`，SHA `37205ba9cf6ca319f73916725422536f119d2d304c834638734c73bbaff2a687`。
- 原始AOSP固定源码已归档于`outputs/sprint-20261018-a10/rg8-revision/raw/`，
  入口verified-sources.json。ImageDecoder.java正文SHA
  `02e12c70ded4a80fb505eb197e4861c7ce2a2db3f36d12452de85f877759e59e`，
  commit `99b01a65cc4c104933788b3143285ab6bae65827`。无需重新全量抓源码。

只写`outputs/external-cooperation/R12-IMAGE-IDENTITY/`及
`docs/agent-tasks/sprint-20261018/A10-R12-IMAGE-IDENTITY-handoff.md`。
独占新模块镜像`native/unit_image_decode_identity.cpp/.h`与独占测试。
原image_solution、OptimizationEvidence、investigation、fact_store、公共头/注册仍归原owner；
只交精确hook补丁，不能直接覆盖RS2或他人文件，不改全局事件白名单。

## 真实业务实现

1. C++严格解析真实ID#w=…;h=…及可选dw/dh/src语法，拒绝溢出、重复/矛盾字段，
   保留原始范围引用与截断/缺失状态。紧凑借用字符串，不复制整个名称/函数树。
2. 按同来源、线程生命周期、完整B/E、半开包含和直接栈关系，绑定
   外层ImageDecoder#decodeBitmap → ID# → JNI → native measured-output。
   重入取直接合法包围，歧义保留；不能最近时间或同名强连。Drawable/动画分支不强套bitmap链。
3. 分开field_complete、source_complete、effective_input_identity_known。
   缺dw/dh不能推断setter未调用；ID#是pre-density desired，不代替native measured output。
   setter(原尺寸)、density之后缩放、截断相同前缀、缺结束、错线程/生命周期均有反例。
   URI/resource展示名或其hash不构成内容身份；没有独立内容/代次/配置证明仍unknown。
4. 必须由真实分析生产者调用新模块，并将结果接入现有bind_decode/decoder_target/
   decoder_reuse可消费的证据引用；交生产→消费→保存的精确patch。
   新证据用于核对阶段/关联和解释缺口，不能只写一个无人调用的parser或报告标签。
   复用现有目标尺寸/复用方案及源码核验器，不复制第二套规则，不改变既有L2合同。
   缺新ID#时保留原已验证路径，不能因新元数据缺失把旧成功结果降为失败。
5. 仅借用既有调查范围/索引和事实；若当前紧凑finding未保留父引用，给最小原生提取hook，
   不从Python补规则或扫描整个Trace。真实ABI/字段增量先在独占handoff列明给A00/A01对齐；
   不擅写公共头。field/source/有效身份三轴允许直接内存typed结构；落盘仅必要有界摘要和EvidenceRef，
   不暴露原始src路径或把unknown变成正常/可复用/可省时长。
6. 使用现有host预算和取消机制，计入候选、容器、字符串池和同时存活副本。
   不宣称96B行等于总成本、每条<=192B或已证收益；保留既有首根因/顺序/计数/缓存。

## 完成检查

先核现有能力，已通过的旧target/reuse不重写。交实际新C++生产/消费代码与可调用hook，
测试从最小原始B/E片段或实际Function索引进入新模块和原消费者，不能直接手造最终结论。
至少覆盖完整链、setter原尺寸、density、同前缀截断、重入、错线程/缺结束、歧义、旧路径缺新字段、
预算和取消；检查旧方案输出不变和新增缺口不晋升ready。
允许自己冻结复制目录内的最小O3/Werror原生TU构建/执行；不构建产品整库或使用旧/默认DLL，
不改正式源码/默认配置/服务/冻结输出。无法构建如实记未完成，不用Python代替C++。
最小记录源码、patch、前后SHA、真实检查和局部成本；按README密封delivery、files字典、
独占handoff和stopped双SHA即停写，由另一会话独立验收，不自动开展下一机制。
