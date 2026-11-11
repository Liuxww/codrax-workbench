# codrax 批量效率检查与局部优化（2026-10-23）

范围：不改变分析结论、优先级、匹配与统计，不扩大架构迁移。生产代码仅修改
checkpoint_codec.py、native_checkpoints.py、source_preparation.py。它们属于 Python
存储恢复与输入准备职责，不承担 C++ 事实查询或根因决策。

## 瓶颈与取舍

| 位置 | 代码及测量证据 | 本轮处理 |
| --- | --- | --- |
| 原生 case 内事实与索引累计驻留 | unit_sources.cpp 的 load_sources 将解析结果逐个保存在 SourceSet.entries；analysis_unit.cpp 持有完整 SourceSet 进行后续规划和调查。解析窗口限制同时解析的源，不能限制同 case 已解析 Store 总量 | 保留现有实现。旧实际样本记录的计算／检查点阶段约63秒、约2.06 GiB USS仅作量级线索，不冒充当前混合源码的新测量。改变释放时机可能影响跨源匹配、调查及恢复，不是已证明安全的小改 |
| 检查点恢复展开 | 当前读盘已经流式校验，但仍构造完整 Python DOM。decode 又为共享 analysis 字段及预算构造独立副本；_resume_state 最终只返回 analysis/continuation，丢弃完整 receipt | 仅恢复投影跳过废弃 payload 的复制，预算移交本次读取独占对象；完整读取及回调继续保留独立副本 |
| 连续 ZIP/GZIP/HTML 输入准备 | payload 和 HTML data 是循环函数的局部变量，上一份内容会存活到下一份读取赋值；写盘异常后也可能继续占用 | 每源 finally 释放，HTML 提取成功后立即释放原文。无格式、字节预算、SHA、失败、取消或原子写入语义变化 |

未做当前所有入口的全规模阶段占比测量，因此不宣称已给出全项目耗时的绝对排名。
本轮优先消除可以直接测量、无需改变计算边界的工作集浪费；不实施 case 最终结果
新协议、不裁剪报告证据、不改 worker 数或内存预算，不触碰其他在途 C++ 改动。

## 独立进程测量

原实现以修改前的三个文件快照独立加载，优化实现从当前源码加载；G 盘运行，USS
每10ms采样。计时只包含目标调用，结果摘要计算在停止计时／采样后进行。

| 场景 | 原实现 | 优化后 | 输出对照 |
| --- | --- | --- | --- |
| 读取已有实际原生检查点，62,672,819字节，v2共享字段 | 交替轮9.684秒，峰值406.47 MiB | 两轮6.892／6.677秒，峰值362.97／363.46 MiB；局部耗时约降29–31%，峰值约降10.6% | previous＋completed_analysis 的完整JSON SHA均为6ba4c9775dad522595187f9cba457ddefd2469e1c42eabaa6cc644f8b27f76c5 |
| 两份GZIP合成输入，实际解压及文件准备 | 两轮2.216／2.894秒，峰值84.29／84.03 MiB | 两轮2.445／3.110秒，峰值49.49／49.56 MiB，峰值约降41%；时间有重叠波动，不计提速收益 | 格式、输出大小及每源内容SHA的完整投影SHA均为37dd29c3c675fd522c51c41562cf287d0d248a4f334b65229d9f11b70fb638a5 |

恢复首轮旧实现曾为32.162秒，缓存和整机负载未隔离，未拿该轮与优化后宣称更高收益。
交替复测次数仍少；这些是局部组件测量，不能换算为整批或4000份Trace的提速百分比。
实际检查点仅只读，不提交原始内容；所有快照、输入、输出及测量脚本在
G:/codrax_test/outputs/batch-efficiency-small-20261023/。

## 行为验证

- 优化前：恢复无用deepcopy及连续容器驻留三个反例失败，另六项校验反例已通过；
  before-tests.xml保留。默认完整读取的独立可变对象没有取消。
- 最终组合：118 passed、1 skipped、1 deselected（58.53秒）。包含实际原生
  execute/reduce、恢复后真实续查请求／analysis／receipt／continuation全等、
  codec v1/v2、预算、损坏拒绝、原子发布、来源失败／取消／恢复、部分报告和窗口输入。
- 扩大首轮111 passed／7 failed／1 skipped。七项均用修改前源码复现：六项测试引用
  已移除的 _prepare_assets/_request_identity 旧入口，改为调用现有正式模块，原断言
  不改；一项版本下载测试要求第二轮重新下载已留存输入，与现有留存行为冲突，原样
  保留，最终单列排除，不改业务或冻结预期。baseline-existing-failures.xml保留。
- skipped为既有依赖独立 native_main_source_adaptation 可执行文件的专项；本轮没有
  修改 SYS 解析，另外实际原生执行／归约／续查均已运行，未用 Python 回退代替。
- XML分别为final-tests.xml（扩大首轮）、baseline-existing-failures.xml和
  verified-tests.xml。1条既有Starlette弃用警告。契约及PublicationService说明同步，
  02-runtime／07-history由权威模型生成；生成器170类／各1视图校验通过。

## 部署、兼容与回退

尚未提交、推送、部署或重启服务；本轮没有修改、构建或替换原生库。后续使用现有
配套发布流程更新Python源码即可，无新配置或数据迁移。已冻结任务继续遵循现有
源码修订／原生身份门禁，不跨修订强行恢复。codec默认读取、检查点字节、摘要及
版本保持不变，旧检查点仍可按既有身份门禁使用。

回退只恢复本次三个Python文件增量及配套文档／测试；不恢复其他未提交内容，不清理
输入或已有检查点，也不需要改数据库。最大case的原生驻留和最终DOM仍未被本次
消除；后续优先对实际运行的load_sources／调查／归约阶段采样，再决定必要的内核小改。
