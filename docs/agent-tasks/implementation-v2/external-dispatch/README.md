# 手动会话协作入口

当前只做丢帧与应用启动；操作响应慢/R14暂停。五条建设主线保留。
本目录是分发和文件边界，不是第二份进度台账。实际状态只写原
`docs/agent-tasks/sprint-20261018/ledger.json`，由领航维护。

用户可手动新开十二个独立会话，每个会话只读取并执行对应任务书。不要让多个会话认领同一项。
模型可由用户选择；本轮总控内部子Agent继续继承总控模型与推理强度。

| 会话/任务 | 任务书 | 交付文件 |
|---|---|---|
| 绘制交接 R12-UIRT | [任务书](R12-UIRT.md) | `docs/agent-tasks/sprint-20261018/A10-R12-UIRT-handoff.md` |
| 等待链 R12-WAIT | [任务书](R12-WAIT.md) | `docs/agent-tasks/sprint-20261018/A10-R12-WAIT-handoff.md` |
| 业务执行 C12 | [任务书](C12.md) | `docs/agent-tasks/sprint-20261018/A13-C12-handoff.md` |
| 启动独审 G02-R13-REVIEW | [任务书](G02-R13-REVIEW.md) | `docs/agent-tasks/sprint-20261018/A16-R13-review-handoff.md` |
| 索引候选 V02-PREP | [任务书](V02-PREP.md) | `docs/agent-tasks/sprint-20261018/A01-V02-PREP-handoff.md` |
| 来源准备候选 V03-PREP | [任务书](V03-PREP.md) | `docs/agent-tasks/sprint-20261018/A02-V03-PREP-handoff.md` |
| 缓存诊断 V04-AUDIT | [任务书](V04-AUDIT.md) | `docs/agent-tasks/sprint-20261018/A01-V04-AUDIT-handoff.md` |
| 归并候选 V05-PREP | [任务书](V05-PREP.md) | `docs/agent-tasks/sprint-20261018/A01-V05-PREP-handoff.md` |
| 数值独审 G02-H02-R2-REVIEW | [任务书](G02-H02-R2-REVIEW.md) | `docs/agent-tasks/sprint-20261018/A16-H02-R2-review-handoff.md` |
| 报告子集 P01-SAVED-VIEW | [任务书](P01-SAVED-VIEW.md) | `docs/agent-tasks/sprint-20261018/A07-P01-SAVED-VIEW-handoff.md` |
| 版本独立用例 G02-VERSION-CASES | [任务书](G02-VERSION-CASES.md) | `docs/agent-tasks/sprint-20261018/A16-VERSION-cases-handoff.md` |
| 平台独立用例 G02-PLATFORM-CASES | [任务书](G02-PLATFORM-CASES.md) | `docs/agent-tasks/sprint-20261018/A16-PLATFORM-cases-handoff.md` |

## 所有会话必须遵守

1. 先完整读根AGENTS.md、implementation-v2 README、priority-and-depth、自己的work-item、
   architecture-v1/README/contracts/migration、原ledger及对应已交handoff。先git status，保护脏工作树。
2. 当前候选以原ledger中的精确源码清单、库SHA和停写凭证为准；不能把任意时刻的工作树当冻结候选。
   候选3已统一构建，正在独立验收；不得自行覆盖该输入、编译产品整库、替换DLL、重启或部署。
   既有104r2等证据只证明当时固定快照。新任务书明确授权的私有最小TU检查按其边界执行。
3. 只写自己独占`outputs/external-cooperation/<任务ID>/`及上表独占handoff。
   产品修改放其中`staged/`镜像目录；公共接线提供每个文件旧SHA、新SHA、unified patch，
   不直接写正式native/src/static/pyproject/默认配置、共享handoff、ledger或架构文件。
4. 不只交计划或孤立函数。交可编译实现、真实生产/消费接点、保存/恢复/投影需要的精确patch及独占测试。
   C++负责已迁移/规划的计算，Python只做允许的IO/业务编排/报告；不复活Python求解或在线LLM根因。
5. 原首根因、顺序、计数、范围、半开区间、预算、缓存、取消恢复按AGENTS保留。
   新机制只追加有依据的解释；有意业务修正单列；缺失未知不作正常/反证。
   不更新冻结输出、删除用户数据、改外部仓库或写真实Trace/私密配置/凭据。
6. 每项先实际检索已有实现。已实现则交源码与验收证据，不重写规则；缺事实、未实现和未验收分别表达。
   研究accepted不是机制实现/收益证明。不得把新任务需要的接口静默塞进其他owner源码。
7. 可运行独占纯IO/语法/局部metadata测试；原生用例仅准备，清楚标`prepared_not_run`。
   给出候选稳定后原生命令、预期、失败反例与局部成本检查。任何未执行测试不算通过。
8. 完成密封`delivery.json`：逐文件SHA、前像/后像、命令/日志、通过/失败/跳过/未运行、
   实际调用点、输出契约/版本、剩余项。更新自己的handoff后停止，不自派后续任务。
   领航独立复审、统一集成并更新原ledger；生成产物或作者自报完成不等于验收。

总控负责方向、接口核准、进度、集成与独立验收；模块内部设计、开发、探索和研究交DeepSeek。
H02/O04/C11及已交子集按原ledger复用，不根据旧协调文字重复认领。
R12两个工作者不写同一模块；公共注册/取证/预算接缝仍由铸核统一合并。

新增性能项是可提前的候选开发或独立诊断，不移除主任务V01基线前置，不宣称提速已验证。
V04仅诊断/测试，原RS2身份缓存保护不变；V05只交窄函数候选，保留H02/O04/R13接缝。
P01只交已接受的保存字段子集，不接未完成的助手计划；G02新增项是独立测试开发/审查。
可同时启动十二个会话；已有会话若已认领同ID，继续原会话，不另开重复任务。

## 自动接收与停写交接

用户已授权领航自动接收、联系原作者返工和独立验收；不另派同ID的重复开发。
`delivery.json`的`files`或`artifacts`使用路径到小写SHA256的字典（值也可为含sha256的对象），
只列自己独占目录的制品和自己的handoff；读取其他人的固定输入列在inputs中。
交付封版、handoff写完后，在独占目录最后写`writer-status.json`：

```json
{"task_id":"本任务ID","state":"stopped","delivery_sha256":"最终delivery文件SHA256","handoff_sha256":"最终独占handoff文件SHA256"}
```

返工前将state改为writing，重新封版后重算两SHA再停写。停写证明仅代表该交付不再修改，
不代表作者测试等同独立验收；领航不会根据文件静默时间推定停写。
已有交付若使用其他manifest格式，先保留原证据，补明确的规范清单，不覆写历史裁决。
全部外部与内部开发者、此前未归属的C++写者均明确停写，且root核验源码稳定后才统一
精确合入和构建；不自动部署、替换默认DLL或重启服务。

## 后续派发颗粒度

按用户新指示，新的独立模块或完整多文件功能包由领航核好输入/契约/依赖/文件边界，
给用户可直接转发的完整任务书，由用户启动会话；不因有空闲Agent就新开重复大任务。
局部返工、补证、独审和窄接线验收由领航自动派真实子Agent或已完成任务的独立会话。
用户已授权子Agent不足时调度本项目现有Codex聊天。须明确任务切换、独占文件和真实执行结果，
不能以消息送达代替开工；保留原会话成果，不把Codex审查/集成说成DeepSeek模块开发。
原十二项及已经在途的开发/审查继续原认领，不根据尚无交付文件自行收回或重派。
目前O05/O06、C13、S03/S04、E04/E03及剩余N02/P01仅为既有后续任务，
前置成熟后才发布对应大包；这个列表不是新增任务或第二张进度表。
