# 内部 Agent：版本查询与 Trace 下载本地工具适配

日期：2026-10-08。此文档可直接作为内部 Agent 的实施任务。项目名称统一为 codrax；示例中的包名、协议标识与路径按实际实现保留。

## 交付目标与当前状态

将内部产品查询、版本查询、文件查询及下载能力统一接入 codrax 已有 `local_tools/` 使用约定。控制台负责交互和调度，codrax 负责工具调用与数据校验，内部工具负责访问真实数据系统。

**本地脚本适配已接通，原 HTTP 配置仍兼容。** 推荐统一运行：只启动工作台，程序按需调用本地脚本，无需另外启动版本服务。内部团队负责提供真实数据访问脚本；更新安装和重启工作台后启用。

**路径下载模式现已接通，优先使用本节配置。** 配置 version_source.download 后，内部工具只处理 products、versions、lookup；codrax 自己下载，下面旧 download action 示例仅用于未配置 download 的兼容模式。

按版本生成的报告需要打开原始 OBS Trace 时，按[版本 Trace 查看链接适配](internal-agent-version-trace-viewer-adaptation.md)补充 item 级 `trace_path`。

```json
{
  "version_source": {
    "transport": "local",
    "id": "internal-trace-data", "revision": "2",
    "script": "local_tools/version_source.py",
    "settings": {},
    "download": {
      "base_url": "http://DOWNLOAD-HOST/files",
      "operations_suffix": "operations.zip",
      "io_map_suffix": "io-map.json",
      "api_key": ""
    }
  }
}
```

这是合并进 runtime/config/deployment.json 的片段，不覆盖现场配置。base_url 是固定 HTTP/HTTPS 基地址；无需认证时 api_key 留空。普通下载 GET 不接受数据库返回的任意主机、重定向或路径逃逸，路径统一编码后拼接。operations_suffix 对应服务端将操作目录打包为 ZIP 的地址；当前实现不抓取目录 HTML，也不推测文件清单。若现有服务不能提供 ZIP，需要内部团队补充目录打包能力。

lookup 返回示例（path_prefix 可放清单顶层，也可逐项指定）：

```json
{
  "schema": "perfsage-version-source/1", "status": "found",
  "snapshot_id": "capture-s1", "version_id": "build-1",
  "path_prefix": "/tests/run-1/",
  "items": [
    {"file_path": "/tests/run-1/traces/a.ftrace"},
    {"file_path": "/tests/run-1/traces/b.ftrace"}
  ],
  "next_cursor": null
}
```

工具仍需提供真实稳定的版本身份和快照，不能在不同页混拼不同采集。仅路径的候选 ID 由规范化路径生成；可额外提供稳定 id、revision、name、labels，以及成对的 size/sha256。缺少预期 size/hash 时，平台记录实际下载字节和 SHA-256，标记 download_observed_only：它用于后续输入复验，不能证明下载内容符合数据库快照或证明完整测试覆盖。

同一 selection 和前缀的操作 ZIP/IO 映射各下载一次；不同目标/基线/测试组分别保存，防止混用。操作 ZIP 安全解压为受管理资产，保留全部成员而非只筛选 Trace。scope_catalog.py 的请求新增 operation_files（本地文件列表）及对应 data_directory；io_file_map.py 的目录请求新增 io_map_file（本地文件路径），内部团队按这些路径读取实际文件。缺少/损坏辅助下载或非法 ZIP 阻止数据集 ready；读取工具未安装/解析失败仍保留原分析的未检查状态，不能声称已按用例覆盖。

Trace 和辅助资产通过原 prepare 进入分析，分析成功并确认退出后按数据集清理，失败与待恢复保留。当前仍整组选定数据准备后分析；4000 份的按用例分批调度尚未实现，达到磁盘/文件数量上限会明确拒绝，不会自动突破配额。

已有代码入口：

- `src/perfsage/vnext/local_tools.py`：现有 scope_catalog、external_jank、io_file_map 脚本的文件式调用约定。
- `src/perfsage/workbench/version_source_contract.py`：产品、版本、候选文件、下载请求及回执校验。
- `src/perfsage/workbench/version_provider.py`：当前 HTTP 传输与查询快照管理。
- `src/perfsage/workbench/version_downloads.py`：冻结选择、下载检查点、完整数据集准备。
- `src/perfsage/workbench/inputs.py`：UploadSink、容量检查及原子资产登记。
- `src/perfsage/workbench/worker.py`：现有 prepare 作业及原分析任务提交。

复用这些行为；不新增第二套任务表、分析规则、取消恢复状态机或浏览器下载接口。现有 local_tools 的“缺少辅助工具不阻断原分析”策略不能照搬到必需的版本下载：失败必须阻止该版本数据集发布。

## 实际业务链路：产品、版本、数据库与 Trace

按当前业务要求，内部数据访问过程是：查询产品 → 选择产品 → 查询该产品版本 → 选择版本 → 查询数据库连接信息 → 连接数据库 → 查询 Trace 路径 → 下载 Trace → 分析。

产品和版本下拉框在选择之前需要先加载选项。打开产品下拉框调用 products；选定产品后调用 versions，加载该产品的版本。选定版本后调用 lookup，内部工具完成数据库连接信息查询、数据库连接及 Trace 路径查询。用户确认目标/基线文件后由后台 prepare 调用 download，实际下载并校验全部选定文件，再进入既有分析流程。

| 平台工具 action | 内部工具需要完成的工作 | 返回给平台的内容 |
| --- | --- | --- |
| products | 调用内部产品查询接口 | 稳定产品 ID、显示名、修订及快照 |
| versions | 用所选 product_id 调用内部版本查询接口 | 该产品下的版本 ID、显示名、修订及快照 |
| lookup | 用选定产品/版本查询数据库连接信息，连接对应数据库，查询该次测试的 Trace 路径 | 候选文件 ID、名称、大小、SHA-256、修订及业务标签；沿用下文协议 |
| download（兼容模式） | 未配置 download 时由工具按原契约下载；路径模式由 codrax 执行 GET | 兼容模式为字节与回执；路径模式由平台记录实际文件身份 |

数据库类型、连接信息接口、鉴权、表结构、路径映射以及文件访问方式由内部团队实现，当前未提供这些真实接口，平台不猜测 SQL、字段或连接参数。统一维护在 local_tools/version_source.py；配置集中放 deployment.json 的 version_source.settings。连接按单次工具调用创建和关闭，无需另外启动数据库查询服务，也不假定上一次脚本调用的连接仍然存在。

数据库地址、密码、Trace 的内部绝对路径或下载凭据不能返回浏览器。内部路径与 candidate_id 的映射由工具维护；download 可通过稳定身份重新查询，但必须核对原快照/修订，不能把变化后的对象当作原对象下载。工作台 SQLite 只保存既有业务身份、快照和任务记录，不直接连接内部业务数据库。查询连接信息、连接数据库、查询路径任何一步失败都返回明确错误，不能伪装为空清单或继续分析。

如果内部库不能直接提供 size/hash/revision，内部工具需要从可信文件元数据或受控预取中获得；不能使用占位值。若生成完整 hash 需要先下载，内部团队应明确这个成本并采用有归属、受容量限制的缓存方案，不能在查询阶段偷偷另存大量 Trace 或声称已经支持尚未接通的预取流程。

## 文件到底放在哪里

项目根目录为 PROJECT_ROOT，内部团队新建 `local_tools/version_source.py`，长期配置只修改 `runtime/config/deployment.json`。目录由平台管理：

```text
PROJECT_ROOT/
├── local_tools/version_source.py
├── src/perfsage/vnext/version_tools.py          # 已实现受控文件调用
├── src/perfsage/workbench/version_local_provider.py  # 组合适配
└── runtime/
    ├── config/deployment.json
    ├── data/service.sqlite
    ├── data/projects/<project_id>/uploads/
    │   ├── version-<dataset摘要>-asset-<id>.part # 工具直接写，不复制第二份 Trace
    │   └── asset-<id>.ftrace                   # 校验后原子登记
    ├── data/tmp/version-source/call-<随机ID>/
    │   ├── request.json
    │   ├── config.json
    │   └── result.json
    ├── logs/service.log
    └── backups/
```

实际数据目录来自服务 `--workspace`，不硬编码 Linux 路径。平台为每次调用创建独立目录；正常完成、失败或取消后移除调用目录，突然进程崩溃可能留下小型 JSON 目录，不能自动认定这些目录已回收。原始下载暂存文件有数据集归属，沿用既有生命周期和恢复清理；内部工具不得自行另建下载仓库。

`local_tools/` 和 `runtime/` 不提交真实工具、凭据或数据，压缩包更新应保留现场目录。服务账号需要读取脚本和配置、写入 workspace；不使用系统 /tmp、/etc、/var 存放数据。目标、基线、原始文件名和来源身份保存为元数据。

## 单一配置入口

平台支持下面的 local 配置片段，合并进现有 deployment.json，保留 Host、Origin、Agent、助手和限额设置：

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

脚本相对路径必须相对明确的 PROJECT_ROOT 解析，不能相对 systemd WorkingDirectory、Trace 目录或 site-packages。现有 Linux部署 PROJECT_ROOT 是 `runtime/config/deployment.json` 的上两级父目录；其他布局须填写位于项目 local_tools 下的绝对脚本路径，不猜测。相对工具路径应限制在该根目录的 local_tools 内，拒绝逃逸及失效路径。配置解析放在组合入口，核心适配器依赖窄设置对象。

用服务虚拟环境的 Python 启动固定脚本，配置不接纳任意 shell 命令或模型生成代码。`id/revision` 标识工具契约实现，不是产品版本号。工具语义或身份规则变化须升级 revision。旧下载任务不能悄悄换工具继续执行。

保留已有 HTTP 配置兼容：没有 transport 的原配置继续按 HTTP 处理，metadata_url/download_url 字段仍有效；显式 local 和 HTTP 的字段分支独立校验。local 缺少工具时明确不可用，不能回退到未知 HTTP 服务或伪造空选项。

## 文件式调用契约

沿用现有 local_tools 的 request/result 文件约定。平台使用参数列表和 `shell=False`，所有文件路径都由平台生成并转为绝对路径。下列参数及下载文件通道已接通：

```text
<服务虚拟环境Python> <PROJECT_ROOT>/local_tools/version_source.py
  --request-json <调用目录>/request.json
  --result-json <调用目录>/result.json
  --config-json <调用目录>/config.json
  [--download-file <调用目录>/download.part]
```

- action=products/versions/lookup：不传 download-file，result.json 是对应元数据 JSON。
- action=download：必须传 download-file，工具分块写字节到该指定文件，关闭并完成写入后再生成 result.json 回执；只能打开平台已有文件写入，不允许替换 inode、创建链接或修改其他文件；成功退出码为 0。
- stdout 和 stderr 不是数据通道；当前平台丢弃两者，不积累无限日志。工具应通过受限错误 JSON 给出白名单错误码；不要依赖 stdout/stderr 诊断。
- JSON 文件 UTF-8，原子写临时结果文件后替换 result.json；禁止使用上一轮残留结果。每次调用拥有独立目录。
- 可预期失败写错误 JSON 并返回非零退出码，例如 2。平台先读取受限结果识别白名单错误；非零退出码绝不按成功登记。没有结果、损坏 JSON、超时或未知错误统一为明确不可用，保留诊断类型。
- 元数据结果及下载回执不超过 1 MiB，单页最多 500 项。工具不输出本地路径、下载 URL、命令、Python 代码或密钥到业务结果。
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

下一页在原请求上同时增加 cursor 与对应 snapshot_id，保留原产品/构建/筛选字段。工具必须返回同一快照，每页最多 500 项；Trace 清单由后端持续翻页，直到 next_cursor=null，不再将 500 当作一个版本的总量上限。仍检查重复 ID/cursor、查询超时和工作区文件/容量配额（默认最多 10000 个文件）。不能把第一页当全量结果。

浏览器的版本入口只显示文件数、Trace 数和用例数，不接收文件路径或候选文件列表。提交产品与版本标识、侧别及查询凭证；后端使用已按产品/版本查询的完整清单登记数据，分析运行时再下载。内部工具的 products/versions/lookup 输入输出协议不变，无需新增统计接口；数量由后端聚合计算。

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

平台当前版本数据流程新增全局单占用与分析后清理，见 `src/perfsage/workbench/version_lifecycle.py`。所有用户/项目共用一项版本数据容量，从接受下载到准备、等待分析、执行和清理完成一直占用；第二项不得先排队下载。内部 Agent 接本地工具时必须复用该占用和原清理流程，不能通过另一种 transport 绕过。

成功分析完成且进程退出后自动删除版本原始文件，保留报告和历史；失败、部分完成、待恢复保留数据，明确取消或放弃后才清理。清理失败继续占用，旧保留数据不默认批量删除。本地工具直接写 UploadSink 所有的、带数据集前缀的暂存文件；进程及其子进程退出后平台在原处计算大小和 SHA-256，并通过原 finish 流程发布，不产生第二份大型 Trace。

平台每 50ms 检查取消、截止时间和文件增长，检查单文件、项目容量及文件身份；检查间隔内可能瞬时超额，不能当作操作系统硬磁盘配额。真实规模下的峰值磁盘和吞吐仍须验收。工具不得移动暂存文件、替换为其他文件或创建后台脱离进程组的下载服务。

恢复继续复验已完成对象，未完成对象从零下载；取消、旧 attempt、版本修订变化均不能发布。工具不写 SQLite，不直接创建分析任务；保留既有 prepare 和 vnext.tasks 分析链路。

## 两组目标、两组基线及用例边界

每侧最多两组、至少一组目标。每组可以多个 Trace；同侧两组通常共同组成一次测试集合，不能分别算两次测试再简单相加。保留组血缘，组号不作为永久问题身份。

所有所选文件完成只能证明“选择的数据已准备”，不能证明测试目录完整覆盖；缺少完整性声明必须保留缺口。跨查询同侧同构建/对象/revision 的重复选择按现有规则拒绝，不能靠换 query_id 重复入库。

labels.test_case 使用稳定业务标识；多用例 Trace 用 scope_catalog 或随数据提供的 Excel/JSON 明确范围，不能凭标签生成时间窗。不同采集不可强行逐帧配对；未知归属、缺失窗口、基线缺失保留未验证或不可比。影响按观测身份去重，未知不变正常或已排除。当前按用例自动组织分析尚未实现，此适配不能宣称已经实现性能收益。

scope_catalog 的 Unix 微秒与 Excel 的 Trace 毫秒不是同一时间轴，沿用各自现有契约和时钟锚点核对，禁止未经转换混用。版本工具不负责修改原根因名称、顺序、机制判定或统计。

## 已接通的平台边界

核心 `vnext/version_tools.py` 仅负责固定脚本、请求/配置/结果文件、截止时间及取消检测，依赖注入的进程所有者，不依赖工作台路由或数据库。工作台在组合入口选择 HTTP/local，将同一 provider 注入 VersionCatalog 与下载准备；业务消息继续由原 version_source_contract 校验，不复制协议。原前端 products→versions→files→version-import 保持不变。

已有部署启动命令不变。本地脚本无需 systemd 单独登记、无需额外端口；停止工作台时受控调用随其进程树停止。修改配置后使用既有更新/重启流程，不覆盖现场配置。工具缺失、配置错误、未知错误、非零退出或坏结果不能变为空成功。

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
| 全局单版本数据与成功后清理 | 跨账号/项目竞争只接受一项，等待分析仍占用；确认进程退出并清理全部原始文件后才接受下一项，报告和判断保留 |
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

`tests/test_workbench_version_local.py` 使用真实合成子进程，验证产品/版本/文件查询、实际下载与准备、错误和坏内容拒绝、超时、取消、子进程终止、路径与配置。真实内网工具仍须执行上述完整验收矩阵。

可复现回归命令：

```bash
python -m pytest tests/test_workbench_version_local.py tests/test_workbench_version_lifecycle.py tests/test_workbench_version_source_contract.py tests/test_workbench_version_flow.py tests/test_vnext_local_tools.py tests/test_workbench_web.py tests/test_workbench_inputs.py tests/test_workbench_update.py -q
node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js
```

先运行合成工具、再运行隔离安装态，最后在真实内网服务账号下联调。分别记录通过、失败、跳过和待真实环境验证项，给出命令、环境与产物路径。真正商业数据、鉴权、并发吞吐和中断恢复不能由本地模拟成功代替。

## 可直接给内部 Agent 的任务提示词

### Trace 目录身份（2026-10-09）

实际数据按“用例＋执行 ID”目录保存。`path_prefix` 必须是该测试组的采集根目录；
实际路径为 `前缀/用例_用例id/xxx/xxxx.sys`。`file_path` 相对这个根目录的
第一层目录是执行单元身份。例如目标 `target/A/music_01/device/a.sys`（前缀 `target/A`）
与基线 `baseline/B/music_01/other/b.sys`（前缀 `baseline/B`）归属同一 `music_01` 单元。
其余子目录只定位文件，不参与配对；完整保留 `用例_用例id`，不按下划线拆分或去掉 ID。
同一单元收集目标 A/B 和基线 A/B 全部成员，不要求 Trace 文件名相同，也不逐帧配对。
请勿把单个用例执行目录本身作为 `path_prefix`，否则相对父目录为空，无法确定目录身份。

新提交的数据集在已有 request 中保存 `version_execution_units` 配对清单；
第一层用例目录按大小写精确匹配，不删掉执行 ID，不使用文件名、列表位置或严重程度猜测。
仅一侧存在的目录标为 `unmatched`，根目录散文件、缺少路径或路径在前缀外标为 `unknown`，
仍保留每个成员的 selection_id、side 和 candidate_id。目录匹配标记为
`directory_matched`，证据可比性始终初始为 `unchecked`，不能据此报告正常、改善或已排除。
清单 schema 为 `perfsage-execution-units/2`。旧版 `/1` 使用完整父目录，新提交采用上述
第一层目录规则；旧任务不静默重写。旧数据没有该清单仍可按原流程分析，不重写历史判断。

该清单是分批调度的输入，当前下载执行仍是全部准备后分析；尚未接通逐单元下载、
分析、回收及断点恢复，因此它本身不解决大批量磁盘容量问题。

请依据本指南实现 local_tools/version_source.py 的内部数据查询：products 查询产品，versions 查询所选产品版本，lookup 按产品/版本查数据库连接信息、连接数据库并返回全部 file_path 与对应 path_prefix，以及稳定版本/快照。推荐路径下载模式只需要这三个 action，codrax 按集中 download 配置下载 Trace、操作 ZIP 和 IO 映射；工具不承担下载调度。为目录提供 ZIP 打包下载地址，固定后缀填 operations_suffix 与 io_map_suffix。另实现 scope_catalog.py 读取 operation_files 中各用例多次执行的操作序列，io_file_map.py 读取 io_map_file 返回 dev→ino→file。使用原文件式 request/result 契约，保持侧别、测试组、执行身份和时间域，不伪造覆盖或 hash。配置全部集中在项目 runtime/config/deployment.json，脚本放 local_tools，不另起服务、不写工作台 SQLite、不提交凭据或真实 Trace。旧未配置 download 的兼容模式才需要工具 download action。交付依赖、settings 字段、模拟样例及真实内网验证记录。
