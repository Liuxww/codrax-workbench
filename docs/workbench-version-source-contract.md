# Trace 数据来源与版本工具契约

2026-10-08。上传和目录接入可运行；版本入口已接通 HTTP 适配器与下载准备队列，真实内部工具仍待团队提供。配置和接口见 [配置与运行](workbench-version-source-runtime.md)，合成测试不代表内部商用服务已验收。

内部开发与联调流程见 [Codrax 内部版本数据工具适配指南](workbench-internal-version-adapter-guide.md)。

## 用户流程

按版本获取暂时支持目标、基线各最多 2 组独立产品/版本数据，至少 1 组目标，基线可为空；每组可选择多个文件。前端四个入口分别保存产品、构建和文件查询状态。组选择草稿使用 `version_group_selection` 校验，具体字段、下载血缘及部分失败处理见适配指南的“多组选择与下载”。内部工具仍逐组查询、逐文件下载，不把组号当持久问题身份，也不自动按组位置逐帧配对。

同侧的两组共同作为一次完整测试集合，不拆成两次独立测试。接线时优先汇集用例范围再分析；文件清单允许 `labels.test_case`，多用例 Trace 应提供明确的时间窗或操作范围。缺用例、范围不完整及不可比成员必须保留，未完成组不能被另一组代替。详见适配指南“完整测试集合与用例分析”；当前用例调度尚未实现，标签接纳不等于范围已验证。

新任务可以使用新上传的 Trace、共享目录中的文件或指定版本获取的数据，也可明确选择已有的准备完成数据。已有历史任务的报告可以直接下载，不要求重新分析。

| 来源 | 用户提供 | 平台处理 | 当前状态 |
| --- | --- | --- | --- |
| 上传文件 | 本机文件，多选；Trace、指标或窗口表 | 流式上传、后台准备、冻结清单 | 已有实现 |
| 共享目录 | 登记来源根和根内相对路径，可选文件或目录 | 后台遍历、限额、格式及内容校验 | 已有实现 |
| 按版本获取 | 先选择产品，再选择版本；明确选择文件 | 内部工具逐级返回选项、后台下载、校验、准备后分析 | 契约已定义，工具待接入 |

共享目录必须在服务端可读。Linux 部署时由运维把 SMB/NFS 等共享挂载到本地受控目录，再用现有 `add-root` 登记；浏览器不能用用户电脑盘符、任意服务器路径或 URL 代替来源根。当前路径校验不直接支持 Windows UNC，Windows 开发环境需使用当前校验支持的本地目录；不得声称已支持原生 UNC。运行前保持挂载稳定，内容变更或失联必须报错。登录用户共享访问原有数据。

版本号是业务标识，不是时间、路径、命令或问题身份。版本对应多个 Trace 是正常情况；同名版本对应多个构建且不能唯一确定时为 ambiguous，需增加产品、设备或构建类型条件，不自动选择最新或第一条。目标与基线由用户指定，不依据版本大小推断。业务标签不作为机制身份或逐帧配对依据。

## 工具边界

内部工具只负责查找和传输，不分析、不选历史、不写工作台数据库。当前通过 deployment.version_source 装配 HTTP 适配器；浏览器不能指定命令、凭据、下载 URL 或输出路径。CLI 传输后续另行实现。

Python 校验参考实现为 `src/perfsage/workbench/version_source_contract.py`。JSON 必须是 UTF-8，单条元数据不超过 1 MiB；下载字节走独立流，不嵌入 JSON/base64，不一次读入内存。仅接纳公开白名单字段。

### 产品与版本选项

浏览器不维护产品或版本的静态列表，也不要求用户凭空输入版本号。按以下顺序调用内部工具：

1. `{"schema":"perfsage-version-source/1","action":"products","limit":500}` 返回产品选项。
2. 用户选择一个产品后，`{"schema":"perfsage-version-source/1","action":"versions","product_id":"product-1","limit":500}` 返回该产品的版本选项。
3. 用户选择版本后，查找该产品、版本的文件；用户明确选择文件和侧别后，下载并准备。准备成功才可提交分析，禁止直接使用远程引用开始分析。

每一级选项结果示例：

```json
{
  "schema": "perfsage-version-source/1",
  "action": "versions",
  "status": "found",
  "product_id": "product-1",
  "snapshot_id": "versions-snapshot-1",
  "items": [{"id": "build-1", "name": "版本 123", "revision": "build-revision-1"}],
  "next_cursor": null
}
```

产品结果使用 `action: products` 并不含 product_id；其他字段一致。每个选项必须提供稳定 id、显示 name 和 revision。名称可以相同，选择和血缘以 ID 和修订为准。分页继续使用 cursor + snapshot_id，同一分页必须保持快照和产品不变；ID 跨页去重。空目录返回 not_found 和空 items，服务失败返回明确错误，不能假装空目录。切换产品必须立即清空旧版本、文件选项和下载草稿，迟到的旧查询结果不得覆盖新选择。选项状态和文件查询快照分别保存。

Python `options_request` / `options_result` 校验列表，`selected_lookup_request` 校验用户明确选择的产品和版本，生成：

```json
{
  "schema": "perfsage-version-source/1", "action": "lookup",
  "product_id": "product-1", "product_revision": "product-revision-1",
  "version_id": "build-1", "version_revision": "build-revision-1",
  "products_snapshot_id": "products-snapshot-1",
  "versions_snapshot_id": "versions-snapshot-1",
  "filters": {}, "limit": 500
}
```

文件结果的 version_id 必须与所选版本相同；翻页继续保留上述选择身份并增加 cursor + 文件 snapshot_id。不得自动降级成按版本显示名称查询，也不因列表变化改选最新版本。新入口使用此逐级协议。

### 查找（原有消息兼容）

以下按版本文本查询契约保留用于旧适配器兼容。新的前端入口使用上面的产品和版本 ID，不以此绕过产品选择。

```json
{
  "schema": "perfsage-version-source/1",
  "action": "lookup",
  "version": "产品版本-123",
  "filters": {"product": "产品A", "device": "设备B", "build_type": "release"},
  "limit": 500
}
```

可选 filters 仅有 product、device、build_type，值为非空字符串。首轮不传 cursor/snapshot_id；下一页同时带上返回的 cursor 和 snapshot_id。服务适配器校验后传给内部工具；版本和标签最长 256 字符，cursor 最长 1024 字符。

```json
{
  "schema": "perfsage-version-source/1",
  "status": "found",
  "snapshot_id": "snapshot-immutable-123",
  "version_id": "build-immutable-123",
  "items": [{
    "id": "object-opaque-1",
    "name": "example.ftrace",
    "kind": "trace",
    "size": 447222101,
    "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "revision": "object-revision-1",
    "labels": {"application": "示例应用", "operation": "滑动"}
  }],
  "next_cursor": null
}
```

每页最多 500 项，ID 页内及跨页唯一；所有页必须属于同一 immutable snapshot 和 version_id。next_cursor 非 null 表示还有结果，不能把第一页当完整目录。工具必须保证分页快照稳定，快照失效时返回 snapshot_expired，不偷偷重新查询并拼接不同版本。结果读取受总文件数及容量限额约束，不允许全量无限展开。

not_found 和 ambiguous 均返回空 items，不返回 snapshot_id/version_id/cursor，不允许下载。服务错误不是 not_found。每个候选必须有稳定对象 ID、对象 revision、正整数 size 和 64 位小写十六进制 SHA-256；缺少内容身份时拒绝作为可下载候选，工具可以从存储元数据读取或自行计算。name 只是显示名称，不含路径。kind 为 trace、metrics 或 windows；labels 可含 operation、application、device。

Trace item 可附 `trace_path`，用于工作台生成报告中的查看链接。工作台保留它作为服务端快照元数据，浏览器的版本文件查询结果省略此字段。OBS 原始路径、路径下载模式示例及部署验收见[版本 Trace 查看链接适配](internal-agent-version-trace-viewer-adaptation.md)。

### 下载

```json
{
  "schema": "perfsage-version-source/1",
  "action": "download",
  "snapshot_id": "snapshot-immutable-123",
  "version_id": "build-immutable-123",
  "candidate_id": "object-opaque-1",
  "revision": "object-revision-1",
  "expected_size": 447222101,
  "expected_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "offset": 0
}
```

工具返回该对象字节流以及最终元数据 receipt：schema、candidate_id、revision、offset、size、sha256。size/sha256 始终指完整对象；offset 指此次流开始位置，返回字节数应为 size-offset。不返回让平台自行访问的 URL 或路径。平台生成私有临时文件名，控制落盘位置，并在接收过程中核算大小和磁盘配额。

offset=0 必须支持；断点续传能力须由适配器明确声明。支持时只恢复同对象 revision，保留且核验已有字节，最终重新计算全文件 SHA-256；不支持时明确从零重传。不能把半截文件当成新版本或 ready 数据。

receipt 匹配只是协议校验，不证明内容正确。平台必须独立核对实际字节数和全文件 SHA-256，再调用原有格式检测/准备接口。任何不符均为 version_content_changed；不能自动接受新 digest 或转成正常分析。下载结束后仍须检查取消及 attempt 身份，迟到结果不能发布。

### 错误与运行约定

工具失败的公共投影为 error_code 和 retryable，不透出凭据、地址、命令或原始错误文本。稳定错误至少包括 provider_unavailable、authentication_failed、rate_limited、snapshot_expired、object_unavailable、version_content_changed、timeout、cancelled、capacity_exceeded。not_found/ambiguous 是查找结果，不是成功取证；下载失败不创建已准备数据。

lookup 默认超时 30 秒，download 默认最长 3600 秒；适配器必须接受截止时间与取消信号，并能中断传输及清理子进程。平台已有任务预算可施加更短限制，不被工具覆盖。内部服务失败可重试原快照/对象；不得换成另一个构建。未声明能力不推断为支持恢复。

## 后续接线要求

以下约定用于接线与验收；当前查询、HTTP 下载及 prepare 已接通，CLI 和自动用例调度仍待实现。

1. 查找在后台受限执行，保存查询快照和工具修订；用户只看到名称、大小、标签和选择项。选择引用服务保存的快照，不信任浏览器回传的散列或对象元数据。
2. 用户提交明确选择后创建现有 prepare 作业，下载发生在受控 worker；任务的冻结请求保存 provider ID/revision、版本 ID、snapshot、候选 ID/revision/size/hash、目标/基线和 request_key。只复用原队列、attempt、取消、恢复及资源监控，不另建下载任务状态机。
3. 原有 datasets.request/manifest 和 audit 保存来源/版本血缘；文件以服务资产 ID 保存。幂等重试同 request_key 返回同作业；显式重新导入为新观测，不能按文件名或版本号覆盖旧数据。已冻结数据无需每次重新从内部服务下载，但使用前仍按现有契约校验内容。
4. 下载完成且校验通过后转入共用 prepare_dataset，再使用原分析提交接口。部分下载保留明确错误及未完成成员，不能发布不完整文件、自动分析其余文件或扩大用户选择。
5. 合成验收：单/多文件、同版本多构建、分页稳定与失效、空结果、缺散列、重复 ID、恶意文件名、下载内容变化、大小超限、断网、预算、取消/迟到、崩溃恢复、重复提交。真实内部服务鉴权、下载吞吐、大文件磁盘/内存与共享挂载环境分别验收。

合成 HTTP 测试验证实际查询、下载字节、校验、prepare、幂等、取消/旧 attempt 和复用完成文件。真实内部服务待验收。上传、目录和历史报告保持原接口，旧数据无需迁移。
