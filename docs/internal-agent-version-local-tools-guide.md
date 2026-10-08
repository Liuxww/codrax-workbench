# 内部 Agent：版本查询与 Trace 下载本地工具适配

日期：2026-10-08。此文档可直接作为内部 Agent 的实施任务。产品对外名称为 Codrax，代码项目与内部协议仍使用 PerfSage。

## 交付目标与当前状态

将内部产品查询、版本查询、文件查询及下载能力统一接入 PerfSage 已有 `local_tools/` 使用约定。控制台负责交互和调度，PerfSage 负责工具调用与数据校验，内部工具负责访问真实数据系统。

**当前已经运行的是 HTTP 适配器；本文的本地脚本适配、配置字段及调用参数是待实施契约，不是已经支持的功能。** 不要直接把下文 local 配置写入现有服务：当前配置白名单会拒绝这些字段。完成适配、测试及安装更新后才能启用。

已有代码入口：

- `src/perfsage/vnext/local_tools.py`：现有 scope_catalog、external_jank、io_file_map 脚本的文件式调用约定。
- `src/perfsage/workbench/version_source_contract.py`：产品、版本、候选文件、下载请求及回执校验。
- `src/perfsage/workbench/version_provider.py`：当前 HTTP 传输与查询快照管理。
- `src/perfsage/workbench/version_downloads.py`：冻结选择、下载检查点、完整数据集准备。
- `src/perfsage/workbench/inputs.py`：UploadSink、容量检查及原子资产登记。
- `src/perfsage/workbench/worker.py`：现有 prepare 作业及原分析任务提交。

复用这些行为；不新增第二套任务表、分析规则、取消恢复状态机或浏览器下载接口。现有 local_tools 的“缺少辅助工具不阻断原分析”策略不能照搬到必需的版本下载：失败必须阻止该版本数据集发布。

## 文件到底放在哪里

以下树对应现有 Linux systemd 部署，项目根目录记为 PROJECT_ROOT。路径中的 query/call 临时目录是本次新增适配的建议，不是现有 HTTP 实现的固定目录。

```text
PROJECT_ROOT/
├── local_tools/
│   ├── scope_catalog.py
│   ├── external_jank.py
│   ├── io_file_map.py
│   └── version_source.py                 # 内部团队新建，四种 action 共用一个入口
├── src/perfsage/vnext/
│   └── version_tools.py                  # 建议新增平台适配模块；受 Git 管理
└── runtime/
    ├── config/
    │   └── deployment.json               # 修改现有配置；无需新建另一份长期配置
    ├── data/
    │   ├── service.sqlite                # 平台已有数据库；内部工具不得直接写
    │   ├── projects/<project_id>/uploads/
    │   │   ├── asset-<id>.part            # UploadSink 已有的未发布文件
    │   │   └── asset-<id>.ftrace          # 已登记文件；后缀依候选文件类型
    │   └── tmp/version-source/
    │       ├── query-<id>/call-<id>/      # 产品/版本/文件查询临时目录，拟新增
    │       └── <job_id>/attempt-<n>/call-<id>/
    │           ├── request.json          # 平台生成
    │           ├── config.json           # 平台生成的工具配置子集，私有权限
    │           ├── result.json           # 工具新建；JSON 结果或下载回执
    │           └── download.part         # 工具流式下载；未发布，拟新增
    ├── logs/service.log                  # 已有后台运行日志
    └── backups/                          # 已有备份
```

直接回答位置问题：**脚本新建为 `local_tools/version_source.py`；长期配置修改 `runtime/config/deployment.json`；Trace 成品复用 `runtime/data/projects/<project_id>/uploads/`，不另建一个独立下载仓库。** 请求、结果、下载临时文件由程序按调用创建，用户不必手工建这些文件。

实际通用路径是 `<服务 --workspace>/projects/<project_id>/uploads/`。Linux 默认 workspace 是 `runtime/data`；本机调试可能是 `outputs/workbench-local/service`，不能在代码中硬编码 Linux 路径。目标/基线身份保存在资产和数据集记录，不靠文件夹名或文件名推断。原始文件名同样作为元数据保存，不能直接用它拼接目录。

`local_tools/` 和 `runtime/` 已被 Git 忽略。内部脚本和实际凭据由内部团队部署维护；公共协议、平台适配器、合成测试和说明文档提交代码仓库。代码压缩包更新不得覆盖这两个现场目录。服务账号必须能读取脚本、配置并写入 workspace，所有目录留在项目下，不默认使用系统 `/tmp`、`/etc` 或 `/var` 存放数据。

## 单一配置入口：实施后才可启用

平台应支持下面的 local 配置片段，合并进现有 deployment.json，保留 Host、Origin、Agent、助手和限额设置：

```json
{
  "version_source": {
    "transport": "local",
    "id": "internal-trace-data",
    "revision": "1",
    "script": "local_tools/version_source.py",
    "timeout_seconds": 30,
    "download_seconds": 3600,
    "settings": {
      "service_url": "http://INTERNAL-DATA-HOST:9000",
      "api_key": "REPLACE_ON_SERVER"
    }
  }
}
```

`settings` 是内部工具专属配置示例，由内部团队定义并校验；如果工具不需要 HTTP 或密钥，可以不提供这两个示例字段。不要让模型生成实际密钥，不通过环境变量设置 API。平台仅把这一子集写入单次调用的 config.json，不把完整 deployment.json、助手配置或 Codrax 凭据传给工具。请求及调用日志不打印 config 内容。

脚本相对路径必须相对明确的 PROJECT_ROOT 解析，不能相对 systemd WorkingDirectory、Trace 目录或 site-packages。现有 Linux部署 PROJECT_ROOT 是 `runtime/config/deployment.json` 的上两级父目录；其他布局须在组合入口明确传入根目录，不猜测。相对工具路径应限制在该根目录的 local_tools 内，拒绝逃逸及失效路径。配置解析放在组合入口，核心适配器依赖窄设置对象。

用服务虚拟环境的 Python 启动固定脚本，配置不接纳任意 shell 命令或模型生成代码。`id/revision` 标识工具契约实现，不是产品版本号。工具语义或身份规则变化须升级 revision。旧下载任务不能悄悄换工具继续执行。

保留已有 HTTP 配置兼容：没有 transport 的原配置继续按 HTTP 处理，metadata_url/download_url 字段仍有效；显式 local 和 HTTP 的字段分支独立校验。local 缺少工具时明确不可用，不能回退到未知 HTTP 服务或伪造空选项。

## 文件式调用契约

沿用现有 local_tools 的 request/result 文件约定。平台使用参数列表和 `shell=False`，所有文件路径都由平台生成并转为绝对路径。下列参数及下载文件通道为新增适配约定：

```text
<服务虚拟环境Python> <PROJECT_ROOT>/local_tools/version_source.py
  --request-json <调用目录>/request.json
  --result-json <调用目录>/result.json
  --config-json <调用目录>/config.json
  [--download-file <调用目录>/download.part]
```

- action=products/versions/lookup：不传 download-file，result.json 是对应元数据 JSON。
- action=download：必须传 download-file，工具分块写字节到该指定文件，关闭并完成写入后再生成 result.json 回执；成功退出码为 0。
- stdout 不是数据通道；stderr 只输出脱敏诊断。程序应持续读取并限制保留长度，不能 capture_output 无限积累日志。
- JSON 文件 UTF-8，原子写临时结果文件后替换 result.json；禁止使用上一轮残留结果。每次调用拥有独立目录。
- 可预期失败写错误 JSON 并返回非零退出码，例如 2。平台先读取受限结果识别白名单错误；非零退出码绝不按成功登记。没有结果、损坏 JSON、超时或未知错误统一为明确不可用，保留诊断类型。
- 元数据结果不超过 1 MiB，单页最多 500 项；下载回执体小于 1 MiB。工具不输出本地路径、下载 URL、命令、Python 代码或密钥到业务结果。
- 取消及截止时间由平台控制。超时/取消要停止整个进程树，等待退出后再清理；工具自身也应对底层网络设置有限超时。查询服务失败不能导致无上限等待。

不要直接用现有 local_tools 的 `_records` 解读结果：版本工具沿用调用方式，业务 schema 仍是 `perfsage-version-source/1`，不套 `perfsage-local-tool/1` 的 records 外层。

## 四种 action 与可联调示例

所有 ID 都是稳定且不透明的业务身份；显示名称、列表序号、组号、版本文本不作为身份。字符串、名称、hash、页数等校验应调用已有 version_source_contract，不复制一套略有差异的规则。

### products：产品下拉框

请求：

```json
{"schema":"perfsage-version-source/1","action":"products","limit":500}
```

成功结果：

```json
{
  "schema":"perfsage-version-source/1","action":"products","status":"found",
  "snapshot_id":"products-s1",
  "items":[{"id":"music","name":"音乐产品","revision":"product-r1"}],
  "next_cursor":null
}
```

### versions：所选产品的版本下拉框

请求：

```json
{"schema":"perfsage-version-source/1","action":"versions","product_id":"music","limit":500}
```

成功结果：

```json
{
  "schema":"perfsage-version-source/1","action":"versions","status":"found",
  "product_id":"music","snapshot_id":"versions-s1",
  "items":[{"id":"build-100","name":"版本 100","revision":"build-r1"}],
  "next_cursor":null
}
```

### lookup：所选构建的文件清单

请求由平台使用保存的选项构造，不信任浏览器提供 revision：

```json
{
  "schema":"perfsage-version-source/1","action":"lookup",
  "product_id":"music","product_revision":"product-r1",
  "version_id":"build-100","version_revision":"build-r1",
  "products_snapshot_id":"products-s1","versions_snapshot_id":"versions-s1",
  "filters":{},"limit":500
}
```

成功结果：

```json
{
  "schema":"perfsage-version-source/1","status":"found",
  "snapshot_id":"files-s1","version_id":"build-100",
  "items":[{
    "id":"trace-001","name":"sample.ftrace","revision":"object-r1","kind":"trace",
    "size":3,"sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    "labels":{"application":"music","test_case":"music/playback"}
  }],
  "next_cursor":null
}
```

此 size/hash 对应合成字节 abc，只能验协议，不能当作可分析 Trace。执行链路验收要提供真正可解析的合成 ftrace。

kind 只允许 trace、metrics、windows；文件名只含名称、不含目录；hash 是完整文件的 64 位小写 SHA-256。labels 仅接纳 application、operation、device、test_case，均是范围标签，不能证明根因或覆盖。

### download：实际字节下载

请求：

```json
{
  "schema":"perfsage-version-source/1","action":"download",
  "snapshot_id":"files-s1","version_id":"build-100",
  "candidate_id":"trace-001","revision":"object-r1",
  "expected_size":3,"expected_sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  "offset":0
}
```

工具先检查对象确属该快照及版本、修订未变，把 abc 的原始三个字节写入 download-file。成功 result.json：

```json
{
  "schema":"perfsage-version-source/1","candidate_id":"trace-001",
  "revision":"object-r1","offset":0,"size":3,
  "sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
}
```

回执不返回文件路径，平台已经知道指定路径；也不加 schema 校验器不接受的额外字段。offset=0 必须支持。本轮不承诺字节断点续传：未完成对象从零重传，已完成资产恢复前重验内容。

## 分页、空结果、歧义和错误

下一页在原请求上同时增加 cursor 与对应 snapshot_id，保留原产品/构建/筛选字段。工具必须返回同一快照，平台复用现有最多 20 页、累计 500 项的聚合限制、重复 ID/cursor 检测；不能把第一页当全量结果。

产品/版本空结果保持 schema/action/snapshot_id，status=not_found、items=[]、next_cursor=null；versions 仍含正确 product_id。lookup 空结果或歧义分别如下，不附 snapshot/version 字段：

```json
{"schema":"perfsage-version-source/1","status":"not_found","items":[]}
```

```json
{"schema":"perfsage-version-source/1","status":"ambiguous","items":[]}
```

可预期错误示例，不当作空列表：

```json
{"error_code":"snapshot_expired","retryable":false}
```

| error_code | 含义 | 重试与结果 |
| --- | --- | --- |
| provider_unavailable | 工具缺失或内部服务不可用 | 可重试；不能记作无数据 |
| authentication_failed | 内部凭据不正确 | 修正配置；不自动无限重试 |
| rate_limited | 内部服务限流 | 按预算稍后重试 |
| snapshot_expired | 查询快照或修订已变化 | 重新选择；不混拼新旧快照 |
| object_unavailable | 所选对象已删除或无法取得 | 保留未完成；不分析剩余部分冒充完整集合 |
| version_content_changed | 实际对象大小/散列/身份变化 | 拒绝登记；重新核对来源 |
| timeout | 有界取证时间耗尽 | 未完成，不等于正常 |
| cancelled | 请求已取消 | 不发布迟到结果 |
| capacity_exceeded | 存储空间或平台容量不足 | 停止落盘；释放空间后人工恢复 |

未知错误不能把 stderr 直接公开给浏览器。遵循已有错误白名单，不自行扩展用户可执行动作。

## 下载落盘和恢复：必须复用原链路

本地工具先写平台提供的独立 download.part；平台等进程正常结束、核对回执、确认文件为调用目录内普通文件，再分块送入既有 UploadSink。UploadSink 重新计算实际大小/hash，复用容量、用户、job attempt、取消检查和 version_completed 的原子登记。之后执行现有 prepare_dataset 格式检测。全部选定文件准备成功才能允许分析。

不能同时让工具和 UploadSink 写同一个打开的 .part；不能直接把工具文件路径写进数据库绕过 finish。初版文件式适配有一次额外磁盘读取及临时文件容量成本，文档和规模验收必须如实测量；禁止整份 Trace read_bytes 或 JSON/base64 传输来省代码。没有验证原子移交与原容量语义前，不自建零拷贝登记逻辑。

工具临时下载也要纳入容量约束：固定平台配额、按预期 size 预检可用磁盘，运行时监测真实增长并停止超额进程；与正在写入的 UploadSink 一起计入并发临时占用。不要仅依靠 download 完成后的大小检查，避免坏工具先写满磁盘。

同一 job 的每个 attempt/call 都有独立目录。取消后先终止进程树，确认退出，再删除本调用未发布内容。不得删除其他任务或其他 attempt 的目录。崩溃恢复复用已经登记的完整资产并重验 hash，孤立 part 不当作成功；清理孤立调用前确认它没有活跃进程/租约，保留失败分类及必要脱敏诊断。迟到旧 attempt 不得登记、更改 manifest 或覆盖新结果。

现有 prepare 数据集检查点继续使用 datasets.request/version_completed 和原 jobs/attempts，不新增另一个恢复数据库。provider ID/revision、产品/版本/对象身份、快照、侧别及幂等身份继续冻结；脚本身份/内容修订需要纳入工具兼容身份，更新脚本而 revision 不变也必须检测并拒绝悄悄续跑。持久选择不依赖临时 result.json 存活。

## 两组目标、两组基线及用例边界

每侧最多两组、至少一组目标。每组可以多个 Trace；同侧两组通常共同组成一次测试集合，不能分别算两次测试再简单相加。保留组血缘，组号不作为永久问题身份。

所有所选文件完成只能证明“选择的数据已准备”，不能证明测试目录完整覆盖；缺少完整性声明必须保留缺口。跨查询同侧同构建/对象/revision 的重复选择按现有规则拒绝，不能靠换 query_id 重复入库。

labels.test_case 使用稳定业务标识；多用例 Trace 用 scope_catalog 或随数据提供的 Excel/JSON 明确范围，不能凭标签生成时间窗。不同采集不可强行逐帧配对；未知归属、缺失窗口、基线缺失保留未验证或不可比。影响按观测身份去重，未知不变正常或已排除。当前按用例自动组织分析尚未实现，此适配不能宣称已经实现性能收益。

scope_catalog 的 Unix 微秒与 Excel 的 Trace 毫秒不是同一时间轴，沿用各自现有契约和时钟锚点核对，禁止未经转换混用。版本工具不负责修改原根因名称、顺序、机制判定或统计。

## 平台侧实施步骤

1. 阅读项目 AGENTS.md 和上述现有实现，记录未提交修改；不覆盖私人配置或冻结回归基线。
2. 在核心层新增窄版本工具适配：catalog(message, deadline) 和 transfer(message, sink, cancelled) 的行为契约。建议 version_tools.py 只负责进程、请求结果及流，不依赖 HTTP 路由或数据库决定数据身份。不要把产品查询塞进原分析 collect 的启动流程。
3. 在现有组合入口选择 HTTP/local 传输；把 provider 依赖注入 VersionCatalog 和下载准备流程，移除其硬编码 HTTP 构造，保留原请求验证、顺序、快照限制和错误映射。纯版本协议校验应移入核心层，原 workbench/version_source_contract 入口保留兼容转发，让核心适配器不反向依赖工作台。HTTP 实现可委托现有实现，不复制策略；结构调整不改变 schema、预算或缓存身份。
4. 扩展 deployment 配置分支，解析绝对工具路径、配置子集、时间预算和实现身份。prepare 子进程使用冻结且核对过的同一 provider 设置，不另读默认目录猜测工具。
5. 保留既有前端 products→versions→files→version-import 接口以及四组状态隔离，不让浏览器传脚本、路径、hash 或凭据。候选清单只由服务器保存的 query_id 授权。
6. 接通文件式 download 到 UploadSink 和 prepare，不新增下载后的第二套分析入口。继续通过 vnext.tasks 提交、取消和恢复，历史选择仍由用户明确指定。
7. 测试通过后更新实际安装包和服务，确认真实健康接口，而不是只看 systemctl active。不需要修改 Codrax 的执行目录或提示词规则。
8. 同步契约、HTTP 兼容说明、安装态路径测试及维护记录。明确实际内部服务行为和真实规模仍待验收。

## 内部团队需要交付什么

- local_tools/version_source.py 及必要依赖说明，支持四种 action 和上述固定文件参数。
- 产品、构建、对象 ID/revision、快照有效期和分页规则；同名不同 ID 的具体行为。
- deployment.json 的 settings 字段定义与脱敏示例，服务账号所需读取/访问权限。
- 不含真实 Trace 或私人凭据的模拟数据；一份可解析 ftrace、一份时间窗表或操作序列、正常/空/歧义/错误样例。
- 下载取消、超时和失败方式，磁盘需求，是否支持未来断点续传。本轮不以内部宣称支持代替端到端验收。
- 版本发布及升级规则，不覆盖正在运行的脚本使旧任务静默改用新实现。

## 验收矩阵与可复现命令

| 场景 | 必须检查的结果 |
| --- | --- |
| 产品→版本→文件 | 真实子进程收到正确请求；选项来自结果，不是前端硬编码 |
| 同名不同 ID、跨产品构建 | 保留不同选项，错误所属关系拒绝 |
| 四组选择 | 每组独立快照，同侧整体保存；第三组拒绝 |
| 分页、重复 cursor、快照变化 | 查询全链路受限；循环/混拼拒绝 |
| 工具缺失、非零退出、坏 JSON、坏回执 | 明确失败，不返回假空列表或发布资产 |
| 实际下载、坏 hash、有效 hash 但坏 Trace | 独立内容与格式验证；不能只验证调用成功 |
| 大文件、超额增长、磁盘不足 | 分块传输、临时配额有效，测量进程树峰值内存/磁盘 |
| 相同 request_key 重复提交 | 返回原任务，不重下载已完成对象 |
| 部分下载失败、取消、崩溃恢复 | 完成对象复验复用，未完成重传，整批不能变为已完成 |
| 旧 attempt/迟到结果 | 无资产登记和数据库覆盖副作用 |
| 脚本或 provider 修订变化 | 旧任务拒绝混用，新任务明确记录新身份 |
| 安装态与 systemd 工作目录 | 相对路径仍解析到 PROJECT_ROOT/local_tools；无源码树隐式依赖 |
| 旧 HTTP 与普通上传/共享目录 | 行为不变，原根因、覆盖和统计回归通过 |

新增 tests/test_workbench_version_local_flow.py 与核心适配行为测试，使用真正的合成子进程而不是只 mock provider 返回成功；新文件测试应覆盖实际请求参数、写入位置、终止进程树和数据库副作用。

已有回归命令，实施后追加新增测试：

```bash
python -m pytest tests/test_workbench_version_source_contract.py tests/test_workbench_version_flow.py tests/test_vnext_local_tools.py tests/test_workbench_web.py tests/test_workbench_inputs.py tests/test_workbench_update.py -q
node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js
```

先运行合成工具、再运行隔离安装态，最后在真实内网服务账号下联调。分别记录通过、失败、跳过和待真实环境验证项，给出命令、环境与产物路径。真正商业数据、鉴权、并发吞吐和中断恢复不能由本地模拟成功代替。

## 可直接给内部 Agent 的任务提示词

请依据本指南实现 PerfSage 的 local_tools/version_source.py 接入能力。先核对现有 HTTP 实现与 local_tools 文件调用约定，新增核心层受控版本工具传输，并在组合入口注入到已有查询和下载准备流程。内部工具提供 products、versions、lookup、download，使用 request/result/config JSON 文件和平台指定的 download-file；平台复用快照校验、UploadSink、prepare、任务幂等、取消、attempt 和恢复检查点。脚本放项目 local_tools，配置集中在 runtime/config/deployment.json，下载成品复用 workspace/projects/<project_id>/uploads，临时调用放 workspace/tmp/version-source。不要引入任意命令、第二套分析规则或自动历史选择；不要覆盖现场配置、工具、真实数据或其他未提交修改。保留原 HTTP 配置、普通上传与目录接入行为。构造真实合成子进程和安装态测试，验证实际调用、字节内容、磁盘限制、失败/取消/恢复及旧 attempt 无副作用。明确声明本地传输实施后才可启用，真实内网功能需单独验收；交付实现、依赖、配置定义、合成样例、可复现命令与维护记录。
