# 最小 IO 与所有权冻结（A00，2026-10-18）

冻结编号 `sprint-20261018-io/1`。复用现有生产合同，不升级 native ABI、事实缓存、
分析 schema 或冻结基线。这里的“冻结”是本周开发基准，不代表设计字段已实现。
各项真实实现状态及变更单只以 [ledger.json](ledger.json) 为准。

G00 追加 [implementation-v2-core/1 映射](g00-design-map.md) 核准五条核心主线的 D00–D18。
复用 I01–I07，新增设计字段与既有状态分别表达；B/T/X/Z/C01/C02/P02 移出当前派发，
下文 I05/I06 及补丁等历史合同保留而不自动实施。RS2 在途所有权优先，V02–V05 仅有接续预约。
响应慢沿 trace + 显式 analysis_objective=interaction_latency/response_scope_refs；R14/C12/N02/P01
各接原生/准入/执行保存/表单报告。新字段尚未接入，缺省保持旧请求行为。
跨范围候选不伪造单帧诊断；知识有界查询与助手确认/幂等/收据按映射页。
接口核准不等于实现或验收，无时间门禁，不自动执行下项任务。

## I01 控制台任务与事务

唯一产品入口仍是 `workbench.app.create_app`。现有 `/api/workbench/v1`：

| 操作 | 已有入口 | 约定 |
| --- | --- | --- |
| 提交 | `POST /projects/{project}/jobs` | 必填 request_key、dataset_ids、profile_id、kind；多数据显式 dataset_roles |
| 查询 | `GET /jobs/{job_id}` | id/status、allowed_actions、已有 progress、诊断与 attempt 投影 |
| 取消／恢复 | `POST /jobs/{job_id}/{action}` | 只接受服务端 allowed_actions；取消接受不等于进程已停止 |
| 报告 | `GET /jobs/{job_id}/artifacts`，`GET /artifacts/{artifact_id}/download` | 仅获授权、已发布的 artifact ID；不返回可任意读取的文件路径 |

当前字段所有权：A13 拥有工作台 HTTP、助手准入与共用业务动作；A07 拥有表单与只读报告；
A02 拥有任务装配、原生调用与保存；A01 合公共原生合同。A08/A14 当前不派发，runtime 保留原实现。
`app.py` 的冻结/事务由 A13 独写，A02/A07 提窄补丁，不在客户端复制准入规则。

`request_key` 在当前 project/creator 边界幂等；同 key 不同冻结请求须冲突，重放可
复用同一任务。dataset 的来源角色和提交时的 dataset_roles 分开；历史选择仍须用户
显式传 history_ids。frame_platform/按侧平台、检测阈值、窗口时间域沿用当前验证器。
不为 A13 另建第二套任务、凭据或调度数据库，不恢复成员角色权限体系。

当前事务边界（核对代码，不是新增状态机）：

| 写入 | 权威与同事务数据 | 事务外工作 | 迟到／恢复门禁 |
| --- | --- | --- | --- |
| 登记／恢复 | jobs + job_intents；request_digest/control_revision | 输入 IO、调度通知 | 原幂等身份；恢复不提前增加 attempt |
| 启动 | job_authority.begin_attempt + attempts + start 确认 | 子进程创建；bind_process 后才放行 | attempt、取消、授权、预约复核 |
| 取消 | job_authority.request_cancel + cancel intent | 停止／引擎通知 | 过期控制修订不再发；终态不改写 |
| 发布 | artifacts.publish_job：artifact/evidence/jobs/attempts 原子提交 | 文件存在性、hash、结果读取 | attempt/request/engine_run_id/授权/取消复核；拒绝不能返回成功 |

Catalog/window_task 是计算检查点，不与 jobs 争夺对外任务状态。runtime repository 的
work-unit/outbox 是已存在的独立能力；本周 A14 接线前必须与 A02 明确单一裁决者，
不同时启动两个调度权威。节点退出也不等于全部驻留／磁盘 grant 已释放。

## I02 原生请求、收据与结果

A02 通过 `vnext.native_execution._request/_execute_jobs/_reduce` 装配，A01 维护
`analysis_unit_contract.h`、`analysis_unit.cpp`、`unit_business.*`、生产源登记／build_native。
复用 `native-analysis-unit-request/1`、`native-analysis-unit-reduce/1`、
`native-analysis-unit-order/1` 与 `perfsage-vnext-analysis/1`。不要另造 Python 求解器。

sources 的 source_id/sha256/side、观察身份、unit_identity、analysis_fingerprint、内核
implementation 及原有取消／预算／恢复信息不缺省或代填；sha256 沿原来源身份语义，
不能把不可变本地来源身份错误要求为内容重散列。节点的 ObjectRef.checksum 则仍是内容
SHA256。二者不能互换。单元描述只传小引用，不跨阶段复制事件列或序列化整 Trace。

保存和恢复由 native_checkpoints/run_store 负责，来源 IO 由 source_preparation 负责，
提交由 run_publication、HTML/资产由 report_publication 负责。新增字段由原生输出→
Python 原样保存→A07 只读投影；旧保存结果缺字段保持未知，不重跑分析来填页面。

## I03 匹配、比较与操作

A03 复用 `operation_analysis::plan_frame_matches/match_frame_population`；比较由 A04
接在现有 `unit_comparison.cpp`，公共调用由 A01 合入。已有 `frame_match` 和
baseline_observation_ids 必须绑定实际 source/observation，保留原方法、评分、歧义和
未匹配理由。评分不等于准确率；操作全集不能被重点问题操作名单过滤。

case/execution/operation 身份与原始分母不改写。正常、未测量、未知和不适用分开；
同一观测重跑不增加计数，不同采集不按同内容合并。A04 计算，A07 投影，A02 仅装配；
缺历史事实时返回证据不可用，不能在 Python 报告中重新匹配／补零／估算影响。

## I04 优化方案、批量机会与实施记录

保留已有 `findings[].native_optimization_proposals`、`native_optimization_audit` 和
`native_optimization_portfolio`。A05 拥有 advisor 与准入，A17 拥有知识及适用性，A06
只负责紧凑批量计算，A01 接公共入口，A07 只读展示。现有 `repair-proposal/1` 的语义：

| 意义 | 当前已有输出／本周要求 | 不得声称 |
| --- | --- | --- |
| 候选 | status=candidate；readiness=conditions_required；research_level=1 | 因果已充分、可直接修改 |
| 已具备实施条件 | status=proposed；readiness=ready_for_implementation；research_level=2 | 已实施、已验证收益 |
| 已实施 | A15 的独立补丁／应用收据，绑定 proposal_id、源码 base/hash、diff 与执行记录 | 等价于原 proposal 状态自动晋升 |
| 收益已验证 | A09/A15 的独立可比正确性／性能记录，绑定输入、代码、产物、门槛和审核者 | 测试成功或原贡献时长就是实测收益 |

后两项当前并非普通 native finding 的已实现状态。先按独立收据接入，不自造 `validated`
字符串覆盖既有 candidate/proposed。新增统一 schema 由 A05/A09/A15 提案，A00 增量
合入后执行。源码位置须区分发射位置、公开参考及实际可改位置；外部合同不冒充设备证明。

已有 `optimization-portfolio/1.groups` 按 recipe/root 分组，只保存 proposal/scope 引用、
唯一 source/observation 计数和未知收益；不证明共同缺陷。G00 已按 D02 核准独立的
opportunity_view 增量，其排序、影响、版本／对象维度、并集和未知语义见映射。A07/A04 不复制
该分组算法，也不能把机会组计数加入概览丢帧人口。原始首条根因、顺序与影响统计不变。

RS2 列表／IO／图片／证据接入仍是上一批在途成果；优先遵守
[RS2 冻结](../resource-solutions-rs2/interface-freeze.md) 与
[证据接入](../resource-solutions-rs2/evidence-intake.md)。A05/A17 不凭本任务认领它们。

## I05 runtime 与双 worker

A14 复用 runtime.contracts 的 ObjectRef、WorkUnit、WorkLease、ResourceDemand：
object_id/checksum/schema_version/access_domain 仍为完整引用；task/request_revision/
semantic_key/plan_revision/stage/semantic_ordinal 和原 unit_id 算法保持。依赖、预算切片、
停止证明、封存与发布 fencing 沿原仓库契约，不能仅用进程退出判断资源回收。

当前 WorkPlanner 消费 `codrax-analysis-plan/2`、`codrax-prepared-inputs/1`、
`codrax-trace-unit/3`，以 result-assembly 汇总；大对象只借用／物化到节点本地。已准备
用例对比与同机双 worker 测试不等于控制台已切换，更不等于第二台真实节点已联调。
多单元共享模型预算与 baseline-only 限制须按现有 UnsupportedExecutionPlan 明确拒绝，
不能为了演示双节点静默关配置／丢基线。A14/A02 先交生产组合点及单一权威方案。

## I06 A12 业务观测导入（新合同，尚未实现）

合同 `codrax-business-observations/1`，以 JSON 小批次为首版；不新建 Trace 上传类型、
不改变现有 analysis_config。HTTP 路由由 A13 接入，解析／持久化由 A12；A07 展示。
不擅自连接公司数据源。首轮建议复用现有请求体 1 MiB 上限，超过则明确拒绝并让客户端
拆批；具体端点／存储实现由 A12/A13 在 handoff 中确认后登记，未接通前不能宣称可调用。

输入字段冻结如下；未提供的业务上下文保持缺失，不复制其它记录或推定默认值：

| 字段 | 类型与语义 |
| --- | --- |
| schema | 固定上述值 |
| import_key | 非空字符串，最多 128 字符；在服务端 actor/project 边界幂等 |
| records | 非空数组，每条 record_id 在批内唯一；空数组不代表零故障 |
| record_id | 非空来源记录 ID；去重身份是导入批次＋record_id，不把两个真实观测合并 |
| kind | feedback 或 aggregate_metric |
| text | feedback 的非空去标识化文本；不包含个人标识或凭据 |
| metric | aggregate_metric 的 {name, value, unit, sample_count?}；有限数值，样本量若有则为非负整数；无分母不算故障率 |
| context | 可选 {product_id?, version_id?, application_id?, scenario?, test_case_name?, test_case_execution_id?, operation_id?}；全为非空字符串，不把产品版本当组件源码版本 |
| time_window | 可选 {clock_domain, start, end, source_id?}；整型半开范围 start < end；unix_us 为 Unix 微秒，trace_ns 必须给 source_id，不能混用设备开机时间 |
| references | 可选 [{kind, id}]；kind 为 job/dataset/source/observation；完整授权存在性检查，observation 必须能确定所属 source；模糊名称不是 ID |

合成示例（仅合同示意，不代表页面或运行产物）：

```json
{"schema":"codrax-business-observations/1","import_key":"feedback-demo-1","records":[
  {"record_id":"r1","kind":"feedback","text":"打开列表时有卡顿",
   "context":{"version_id":"demo-target","application_id":"demo.app","scenario":"open-list"}}
]}
```

输出至少保留 batch_id、冻结输入摘要、record_id、规范化原值、缺失／冲突项和每条处理
状态；重复同 key 同内容读原结果，不同内容明确幂等冲突。记录解析失败不能变成正常。
原始批次与关联修订分开保存，重新关联追加 revision，不覆盖旧判断；取消后禁止迟到发布。
源删除后仍保留规范化业务记录和已提交关联，但不可假称原证据仍可读取。

关联输出另有 method/status/basis_refs/missing/conflicts。G00/D08 明确新输出
`business-association-result/1` 的 status 为 linked/candidate/conflicting/unlinked，
method 为 direct_reference/scenario_candidate/null；前两种方法不是 status。
合法引用命中仍非因果，共同场景只是候选，冲突和无依据分别保留。无 Trace 也能保存业务观测。
Python 负责授权、JSON、引用存在性与保存；涉及相似度、人口、时间交集、候选排序或
性能关联计算时，由 A12 提交独立 C++ 紧凑计算接口、A01 接线。不得在 Python 实现
新关联求解器。同用户、相近时间、相同应用或差评文本均不足以证明性能因果。

## I07 演进与补丁

A09 复用 evolution 现有队列、packages/quality/approval/channel；A15 只在隔离工作区
处理 A05 已具备条件的 proposal。A17 负责知识适用性，不读取可变 HEAD 解释旧任务。
源码核验、开发检查、独立验收、批准、激活分别保存，不能相互代替。普通控制台仍执行
`deterministic-native/1`，不恢复原生阶段旧模型委托。离线研究／开发模型不成为首轮原生分析依赖。

2026-10-24 产品边界澄清：以上冻结仅限定首轮原生分析，不表示平台只走确定性根因。解释比例不足时交接给 codrax agent 继续深入分析是产品设计要求；不得将 codrax 描述为“非 AI 平台”。交接内容、结果修订与实现状态边界见[架构说明](../../architecture-v1/README.md#规则-机器学习与-llm)，本文不宣称自动交接已经验收，也不改冻结 IO。

## 变更程序与缺失行为

字段生产方提交版本、所有者、输入输出、缺失／冲突／取消／重放、成本及独立测试；
A00 先登记接口变更，A01/A02/A07/A13/A14 各接自己的层。未收到交付不替他人写实现。
所有新字段可缺失时只显示未知，不用候选替换首根因，不更改取证范围、预算和计数。
业务有意变化单列并给反例，不通过改冻结基线或静默 Python 回退消除失败。
