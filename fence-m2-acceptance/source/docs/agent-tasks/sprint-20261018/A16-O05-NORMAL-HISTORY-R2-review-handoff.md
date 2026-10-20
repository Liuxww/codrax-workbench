# G02-O05-NORMAL-HISTORY-R2-REVIEW / A16 独立实际复验交接

状态：**REVISE，R01–R06返修，R07签名修订限定accepted；N01–N04待证据。**
只服务丢帧/启动；响应慢暂停。不是再次整理旧返工任务书。

实际设计与边界：读AGENTS、既有任务/架构依据、原独审七项修复要求；冻结作者R2与最小TU依赖，
复制原27探针及原16KiB探针而不改字节/预期，独立追加合成负例、低预算、取消/异常注入和精确投影。
Python只装配/启动C++、校验SHA、保存收据；没有Python比较规则或回退。
仅写本handoff和 outputs/external-cooperation/G02-O05-NORMAL-HISTORY-R2-REVIEW/。

固定作者delivery47fefb76a1e593c472e0587c0e84c151caba04e99037ec97a6b2d66ceef3df0c；
handoff fa6f7f551a0d4a48e1b2106ff23e8a7ccb3d07e20dac28237a694d128ff4462b；
A00 intake ca1de0b94ec2ffc4be9df2ae5aca7517116183646bdba583edc9298fd720080a。
实际独核23files/15copies/5inputs/4R1refs及stop双SHA；125输入快照前后不变；原作者R1的15文件、
原独审164文件和作者R2的23文件完整SHA字典结束时全匹配。

实际调用：新编译private validation.cpp c97679ce…、unit_json、fact_store、原独审external_hooks；
clang++6692256b…，-std=c++17 -O3 -Wall -Wextra -Werror -UNDEBUG。
每个追加TU复用同一新对象前校验源/头/对象SHA。两个入口validate_cross_frame_opportunities /
reduce_opportunity_validation真实执行；o05/1、O04 o04/1等接口版本未改。两个staged公共消费点只做
严格补丁逆向/正向验证，unit投影块在局部TU实际执行；没有正式execute_unit/reduce_receipts/CABI。

真实检查：

- 原27：27通过0失败；原1024调用16KiB探针peak13880B通过。
- 新唯一行为14：3通过11失败，含1项未核准字段诊断；两个更忠实baseline控制输入替代旧变体，不叠加计数。
- unit/global在剩余0/1/4/8KiB各peak13880B，8个预算边界失败，含strings1024也超额；
  全额度耗尽report_reserved_bytes=-1024。64KiB小例peak23456/23584、own derived26660。
- 混合已有+全新8候选在32KB余量被拒后完全不变，充足额度及重放幂等通过。
- 600取消注入位置：438次观察并抛出均无修改，162次最后轮询后置标志返回另列；无跨线程数据竞争。
- bad_alloc扫掠第460个new捕获后文档无法json序列化，bad variant access，R01异常边界仍不成立。
- 两份patch固定前像67d9a54e…/e6ca08ac…严格往返通过；公共产品源保持相同；
  精确unit投影改原candidate.coverage/missing且可清掉已有capacity=true，R06失败。

原始失败全保留：首分配测试和v2 fault exit3221226505；v3仅保护测试方异常后序列化诊断，确认
文档已经损坏；首observer跨轮记账修为epoch，未改变产品；wiring首GBK解码失败，v2显式UTF-8后通过。
不得将所有非零退出统称产品崩溃，也不得用后次结果覆盖首次记录。

R01需不分配不抛出的最后提交；R02/R04所有必要前置须真正约束refuted，baseline_frame_reference可能
本身丢帧，scope.control不等于normal；R03超过4归属截断保守且物理键去重；R05报表分配也须预付；
R06附加审计而非改原覆盖/缺口。详细位置、独立期望及证据见decisions.json和review.md。

未接线/等待：完整审计叶及逐观测比较维度均proposed_only，contract-proposals.md交A00；
不是已批准字段。A01负责获准批次正式整库/CABI/save/read/report/recovery；H02/M03逐候选可信join及
global正常人口仍缺。真实Trace、业务收益、4000规模、USS/RSS、多线程取消与独立ASAN未验。
局部operator-new请求不称USS或吞吐收益，作者21项/ASAN不当独验。

全部产物由本独占目录delivery.json完整files字典绑定，writer-status.json绑定最终delivery/handoff双SHA。
产品、原作者、旧独审、旧返工任务说明、冻结基线、原台账/RS2/公共合同/默认DLL均未修改。
未整库构建、未加载DLL、未发布/打开报告、未部署或改实际业务应用。密封后停写，不开展下一任务。
