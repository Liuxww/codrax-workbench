# Codrax 内部版本数据工具适配指南

## 按版本报告没有逐帧操作：诊断入口（2026-10-14）

更新后重新创建分析任务，查看任务日志中的 `stage=operation_`。不需要上传真实 Trace 来定位阶段；先提供以下五阶段日志即可。完整操作目录为空、读取失败或帧跨越操作边界时，平台仍保留帧分析，不补造操作名称。

| 阶段 | 核对项 |
| --- | --- |
| `operation_download` | 操作目录是否 acquired；404 会记录 object_unavailable，已缓存的缺失记录为 unavailable_cached；不会记录下载凭证 |
| `operation_prepared` | 该数据集 scopes、coverage 和 catalog_status；失败或未安装的目录不能当成功准备结果复用 |
| `operation_catalog` | operation_files、raw_records、retained_records、filtered_records、time_domains；原始记录大于零但过滤后为零，检查用例名、执行 ID、目标／基线、source_id 是否与请求一致 |
| `operation_alignment` | observations、matched、unmatched 和 reasons；来源匹配后还需正确的时钟及完整区间覆盖。observations=0 时先检查 jank_detection／输入失败阶段，不能直接认定操作工具没返回 |
| `operation_report` | frames 与 operation_frames；前一阶段已匹配而这里为空，定位结果保存／报告投影 |

`operation_alignment` 的主要未匹配原因：`operation_catalog_empty`（没有操作记录）、`operation_source_mismatch`（来源／用例／执行 ID 不一致）、`case_identity_unavailable`（原目录不符合身份约定）、`clock_anchor_unavailable`（无法转换北京时间）、`frame_outside_operation_intervals`（不在操作内）、`frame_crosses_operation_boundary`（跨多个操作）、`clock_uncertainty_exceeds_operation`（时钟误差导致无法确认全帧覆盖）、`ambiguous_operation`（相同区间指向多个操作）。逐帧诊断保存在 analysis.json 的 finding.operation_alignment，并传递到报告数据。

数据库 `file_path` 必须保留原始 Trace 文件名。`name` 可以是显示名，不能依赖它提供采集北京时间；下载后本地哈希文件名也不代表采集时刻。`scope_catalog.py` 的 start_us/end_us 是微秒，必须标明 time_domain 为 trace 或 unix；不得将秒或毫秒未经换算作为微秒返回。未知或候选操作不会进入已确认的操作统计。

Linux 可从任务日志筛选（将路径替换成实际工作区）：

```bash
grep 'stage=operation_' '<工作区>/logs/<job-id>-<attempt>.log'
```

更新日期：2026-10-08。面向内部数据服务开发人员和工作台接入人员。

如由内部 Agent 实现 PerfSage 的 `local_tools/version_source.py`，优先使用 [本地工具完整适配指南](internal-agent-version-local-tools-guide.md)。该指南明确脚本、集中配置、workspace 下成品/临时路径、文件式调用和实施验收。本地文件传输现已接通，推荐只启动工作台；HTTP 传输保留兼容。

目标流程是：**选择产品 → 选择版本 → 查询文件 → 用户选择文件 → 下载 → 校验并准备 → 提交分析**。

目标和基线各最多选择 **2 组**，共最多 4 组；至少 1 组目标，基线可不选。“一组”指一次独立的产品、构建和文件选择，可包含多个 Trace，不是只能选择两个文件。

**同侧的两组共同构成一次完整测试数据。** 组是数据来源，不是独立分析任务或独立测试结果。目标侧形成一个完整测试集合，基线侧形成另一个完整测试集合。

### 完整测试集合与用例分析

平台接线先汇集同侧组的清单并核对下载/准备完整性，然后按用例组织范围。不能按“目标 1 对基线 1、目标 2 对基线 2”配对，也不能把每个组的独立统计简单相加作为完整测试结果。

内部工具尽量在文件清单 `labels.test_case` 提供一致的用例标识，例如 `music-playback`。它是业务范围标签，不能作为根因机制或持久问题身份。若两个产品或测试套件存在同名不同用例，内部团队应提供带业务命名空间的标识；无明确同一性时保留不可比状态，不按显示名称强行匹配。

一份 Trace 覆盖多个用例时，不能仅加一个文件级标签。优先随数据提供已有格式的 Excel/JSON 时间窗或操作范围目录，记录每个用例在 Trace 内的明确范围；窗口采用 Trace 毫秒坐标和半开区间。文件级 test_case 只在整份文件确实属于该用例时使用。当前标签校验已接纳 test_case，但用例范围解析与调度尚需工作台接线实现，不能把标签当作已完成的范围验证。

接线时遵循：

1. 同侧两组作为一个完整测试集合保存来源血缘；检查预期文件是否齐全。没有完整性声明时只能报告“所选数据准备完成”，不能宣称完整测试已覆盖。任一选定组未完成，不自动分析另一个组充当完整测试。
2. 先建立用例清单及目标/基线覆盖表。尽量每个用例一个分析范围，关联同侧各组中属于该用例的文件或明确窗口；跨组的同一用例共同调查，不能只取第一份数据。
3. 目标和基线按经核对的业务用例范围比较，不逐帧配对不同采集。目标独有用例可分析但标记无基线；基线独有用例、未知匹配、缺失范围均单独列出，不当作目标正常或没有退化。
4. 没有标签、范围缺失或用例归属冲突的成员保留在“未分类/待确认”范围，显示数量与未覆盖原因，不能静默排除以减少数据量。
5. 共享 Trace 在准备/解析阶段复用现有缓存和观测身份，按范围查询；避免每个用例重复下载、解析整个 Trace，不在阶段间复制大型 Trace，不做全量两两比较。没有范围证明时不能保证只分析部分 Trace，也不能编造窗口。
6. 总览按观测身份去重汇总已验证结果，并保留用例覆盖与未完成范围。不同用例窗口重叠或跨组重复引用不重复计入同侧影响。预算和取消仍按原约定执行；预算耗尽不变成已完成或正常。

用例组织是接线时的范围策略，不改变共享根因规则和原始第一条根因。实际性能收益需用多用例、大 Trace、缓存复用、缺标签及重叠窗口样例测量，不能只以文件标签或调用成功验收。

### 多组选择与下载

四个入口分别为目标 1、目标 2、基线 1、基线 2，每组独立调用本指南的产品、版本、文件查询流程，并保存独立查询引用。切换其中一组的产品或版本，只清空该组的下级选择；迟到结果按组的选择修订隔离，不覆盖其他组。空的可选组不提交，填写了产品但没有完成版本和文件选择的组必须提示补齐或清除，不能静默丢弃。

以下 groups 用于工作台 version-import 提交，外层还需 request_key，接口见配置与运行文档。它不是发给内部工具的消息：

```json
{
  "groups":[
    {"selection_id":"target-1","side":"target","product_id":"product-1","version_id":"build-1","query_id":"query-target-1","candidate_ids":["object-1","object-2"]},
    {"selection_id":"target-2","side":"target","product_id":"product-2","version_id":"build-2","query_id":"query-target-2","candidate_ids":["object-3"]},
    {"selection_id":"baseline-1","side":"baseline","product_id":"product-1","version_id":"build-old-1","query_id":"query-baseline-1","candidate_ids":["object-4"]},
    {"selection_id":"baseline-2","side":"baseline","product_id":"product-2","version_id":"build-old-2","query_id":"query-baseline-2","candidate_ids":["object-5"]}
  ]
}
```

`version_group_selection(groups)` 校验每侧最多 2 组、至少一组目标、selection_id 唯一、每组非空文件选择以及同侧同 query_id 的重复文件。当前草稿每组最多 500 个候选；服务还需施加总文件数与总容量约束。selection_id 仅标识本次接入选择，不能当作永久问题身份。

服务端将 query_id 解析为该共享项目的保存结果，核对产品/版本和快照，再提取 revision、size、hash；不信任浏览器元数据。同侧跨查询重复构建/对象/revision 会拒绝；同一对象明确选择为目标和基线时保留两个侧别来源关系。

内部工具仍按每组查询、按每个文件下载，不需要接受这整个 groups 草稿。下载作业保存组血缘和组级完成/失败进度。所有选定组的文件下载、校验和准备成功后才允许按原选择提交分析；部分失败保留未完成组，不自动缩成一次较小分析。恢复只重试缺失文件，已完成文件使用前重新校验；旧 attempt 不能发布。

分析入口分别汇总目标侧和基线侧的有效资产，保留各组来源，不根据目标 1/基线 1 的位置强行逐帧配对。目标/基线身份由用户指定，不按版本号大小推断。这项限制只针对按版本获取入口，不改变已有上传或目录接入的限制、根因和统计规则。

当前已实现消息校验、前后端查询入口、HTTP 适配器和 prepare 下载队列接线。内部数据工具仍需内部团队提供；本地文件传输已实现，按用例自动调度尚未实现。可用配置、工作台接口与 HTTP 下载传输方式见 [配置与运行](workbench-version-source-runtime.md)。

协议细则以 [版本数据契约](workbench-version-source-contract.md) 为准，校验实现见 [version_source_contract.py](../src/perfsage/workbench/version_source_contract.py)。协议名 `perfsage-version-source/1` 是内部兼容标识，前端产品名仍为 Codrax。

## 1. 分工与交付物

| 负责方 | 需要交付 | 不负责 |
| --- | --- | --- |
| 内部数据工具 | 产品列表、指定产品的版本列表、指定构建的文件清单、文件字节流、下载回执 | 根因分析、历史选择、修改工作台数据库 |
| 服务端适配器 | 将内部 API 或 CLI 转为统一消息；截止时间、取消、限流、错误映射、流式传输 | 向浏览器暴露存储 URL、凭据或任意命令 |
| 工作台接线 | 保存查询快照和选择、复用 prepare 作业下载、核验内容、登记资产、提交分析 | 自动选择最新产品/版本或替用户选择历史 |

内部团队交付时提供：工具版本、调用方式、产品/构建/对象身份规则、分页快照有效期、鉴权方式、是否支持断点续传、样例消息、联调地址或可执行文件、测试数据。不能只交付一个返回下载 URL 的接口。

## 2. 调用方式

可以用内部 HTTP 服务或可执行工具。两者必须转换为下文的相同 JSON 消息与字节流约定。

兼容的 HTTP 适配器使用固定 metadata_url 和 download_url。元数据接口 POST JSON，下载响应体为字节流，X-Codrax-Receipt 响应头为标准 Base64 编码的 JSON 回执。具体配置与接口见配置与运行文档；浏览器只访问工作台。推荐采用已接通的本地文件适配统一运行。

本地脚本已采用 local_tools 的文件式调用：`--request-json`、`--result-json`，补充平台生成的 `--config-json` 和下载专用 `--download-file`。调用使用固定 Python 脚本、`shell=False`，stdout 不作为数据接口，下载字节和 JSON 回执写入各自指定文件。具体参数、临时容量、取消和恢复要求见本地工具完整适配指南。只启动原工作台服务即可；内部团队实现真实数据访问逻辑。

元数据使用 UTF-8，单条不超过 1 MiB；每页最多 500 项。下载不放进 JSON/base64，也不整文件读入内存。列表和查询默认截止时间 30 秒，下载默认上限 3600 秒；平台预算可缩短。API 或 CLI 必须可以被取消，CLI 的子进程也要清理。

## 3. 产品列表

请求：

```json
{"schema":"perfsage-version-source/1","action":"products","limit":500}
```

返回：

```json
{
  "schema":"perfsage-version-source/1",
  "action":"products",
  "status":"found",
  "snapshot_id":"products-snapshot-1",
  "items":[{"id":"product-1","name":"产品 A","revision":"product-rev-1"}],
  "next_cursor":null
}
```

`id` 是稳定产品身份，`name` 用于下拉框显示，`revision` 标识该选项的修订。允许不同 ID 同名，不允许相同 ID 重复。不要把显示名称、列表下标或设备线程号当身份。

无产品时返回 `status: not_found`、`items: []` 和有效目录快照，`next_cursor: null`。网络或鉴权失败不能返回空列表伪装成功。

## 4. 所选产品的版本列表

请求必须带上产品 ID：

```json
{"schema":"perfsage-version-source/1","action":"versions","product_id":"product-1","limit":500}
```

返回：

```json
{
  "schema":"perfsage-version-source/1",
  "action":"versions",
  "status":"found",
  "product_id":"product-1",
  "snapshot_id":"versions-snapshot-1",
  "items":[{"id":"build-1","name":"版本 123","revision":"build-rev-1"}],
  "next_cursor":null
}
```

版本 ID 应标识一个明确构建，不只是可能重复的版本显示文本。同版本号多个构建分别返回选项，显示名可增加内部业务可识别的构建说明。不能自行挑最新构建。

服务端校验返回 product_id 等于请求。用户更换产品时清空版本、文件选择和下载草稿，旧请求的迟到结果不能覆盖当前产品。

## 5. 分页

产品、版本和文件清单分别维护快照。`next_cursor` 非空时，下一页在原请求上同时增加 `cursor` 和对应 `snapshot_id`，保留产品/构建身份和筛选条件。例如：

```json
{
  "schema":"perfsage-version-source/1", "action":"versions",
  "product_id":"product-1", "limit":500,
  "cursor":"versions-page-2", "snapshot_id":"versions-snapshot-1"
}
```

每页及合并后的 ID 都必须唯一；快照失效返回 `snapshot_expired`，不能另开新快照拼接旧页面。工作台还需限制总文件数、总字节数、总页数或累计预算，并拒绝重复 cursor 循环。不能把第一页当作完整目录。

现有校验器负责单页大小、页内重复和产品列表分页快照匹配；跨页去重、累计预算、cursor 循环、文件查询分页的一致性需要调用适配器实现，不能仅靠一次校验完成。

## 6. 查询所选构建的文件

工作台使用已保存的产品和版本结果构造请求，浏览器不回传可信 revision 或散列：

```json
{
  "schema":"perfsage-version-source/1", "action":"lookup",
  "product_id":"product-1", "product_revision":"product-rev-1",
  "version_id":"build-1", "version_revision":"build-rev-1",
  "products_snapshot_id":"products-snapshot-1",
  "versions_snapshot_id":"versions-snapshot-1",
  "filters":{"device":"phone-A","build_type":"release"},
  "limit":500
}
```

工具校验产品与构建的所属关系、revision 和选项快照，再返回文件清单：

```json
{
  "schema":"perfsage-version-source/1", "status":"found",
  "snapshot_id":"files-snapshot-1", "version_id":"build-1",
  "items":[{
    "id":"object-1", "name":"sample.ftrace", "kind":"trace",
    "size":3,
    "sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    "revision":"object-rev-1",
    "labels":{"application":"demo","operation":"滑动"}
  }],
  "next_cursor":null
}
```

这里 `size: 3` 和 SHA-256 对应合成字节 `abc`，仅用于协议联调，并不是可分析的真实 Trace。真实联调需要另提供可被解析的合成 Trace 及实际 size/hash。

| 字段 | 规则 |
| --- | --- |
| version_id | 必须等于所选构建 ID |
| snapshot_id | 文件目录的不可变快照，与产品/版本目录快照分开 |
| id、revision | 稳定对象身份及内容修订 |
| name | 显示文件名，不含路径、盘符或 URL |
| kind | 只允许 trace、metrics、windows |
| size | 完整对象字节数，正整数 |
| sha256 | 完整对象内容的 64 位小写十六进制散列 |
| labels | 可选 application、operation、device、test_case，属于业务标签 |

新的选择式查询 filters 只允许 device、build_type。字符串最长 256 字符；文件名最长 255，cursor 最长 1024。不得返回额外命令、路径、代码或凭据字段。

无文件或仍有歧义分别返回 `{"schema":"perfsage-version-source/1","status":"not_found","items":[]}` 或 `status: ambiguous`，不附可下载 snapshot_id/version_id。旧的版本文本 `lookup_request` 仅为兼容保留，新入口不能降级按名称查找。

## 7. 下载与校验

用户选择文件后，工作台从保存的结果生成：

```json
{
  "schema":"perfsage-version-source/1", "action":"download",
  "snapshot_id":"files-snapshot-1", "version_id":"build-1",
  "candidate_id":"object-1", "revision":"object-rev-1",
  "expected_size":3,
  "expected_sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  "offset":0
}
```

工具检查对象属于该快照及构建、revision 未变，再返回字节流。正常结束回执：

```json
{
  "schema":"perfsage-version-source/1",
  "candidate_id":"object-1", "revision":"object-rev-1", "offset":0,
  "size":3,
  "sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
}
```

平台边接收边检查容量、超时、取消，并独立计算实际字节数和全文件散列。回执匹配不代表文件已经验证。全部匹配后再进入 `prepare_dataset` 格式检测和登记，不把散列校验成功等同于 Trace 可解析。

下载文件、临时文件、日志与持久数据都放在部署项目目录管理的运行区域，不能默认使用空间较小的 `/tmp`，也不新增 `/etc` 或 `/var` 数据目录。工具不写工作台数据库。

`offset: 0` 必须支持。断点续传作为明确声明的能力；支持时只恢复同对象 revision，重算最终完整文件散列。不支持时从零重传并明确显示。下载失败、取消、崩溃或迟到的旧 attempt 不能发布半截文件，也不能自动分析剩余文件。

## 8. 服务端接线和配置

实现顺序：

1. 在组合入口装配窄 provider 接口：元数据调用和下载流；显式传截止时间及取消能力。协议模块只校验数据，不负责网络、进程或数据库。
2. 产品/版本/文件查询入口已实现，保存服务端快照与 provider 修订；路径见配置与运行文档。
3. 前端逐级加载选项，用户明确选择文件；接入时不选择目标/基线，由前端按工作台当前占用自动判定空闲侧后随请求提交，使用服务保存的查询引用提交，禁止信任浏览器修改的 size/hash/revision。
4. 复用现有 prepare 作业和 worker，在受控落盘位置下载，核验后调用共用输入准备流程。不要另建一套取消/恢复状态机。
5. 冻结请求保存 provider ID/revision、产品/构建 ID/revision、查询快照、文件 ID/revision/size/hash、侧别和 request_key；来源保存在 datasets.request/manifest 和 audit。相同幂等请求复用原作业，新导入保留新观测。
6. 只有下载、校验、准备完成的登记资产才可进入原分析提交接口。历史仍由用户明确选择。现有普通 Trace、Fence、启动分析继续走共用规则。

连接配置统一从项目内配置文件加载，不通过环境变量配置 API。内部团队先提供以下配置需求给接线人员：HTTP/CLI 类型、固定地址或可执行路径、鉴权字段、provider ID/revision、超时、并发上限及续传能力。真实凭据留在本地配置，不进入 Git 或前端。

当前 deployment 已接纳 version_source，按 [配置与运行](workbench-version-source-runtime.md) 配置。未知字段仍拒绝。数据工具不能配置在 codrax 槽位或 LLM 配置中。

## 9. 错误映射

下面是适配器应输出的公共错误投影，不是 `options_result` 或 `lookup_result` 接受的正常结果。具体 HTTP/CLI 错误传输方式由适配器转换：

```json
{"error_code":"provider_unavailable","retryable":true}
```

| error_code | 处理 |
| --- | --- |
| provider_unavailable、timeout、rate_limited | 有界重试，保持原对象和快照，不换版本 |
| authentication_failed | 检查服务端配置，不能作为空列表 |
| snapshot_expired | 重新查询并让用户重新确认，不拼接旧结果 |
| object_unavailable | 标明选择的文件不可用 |
| version_product_changed、version_content_changed | 拒绝旧选择或内容，不接受新 hash |
| cancelled | 停止传输，保留取消状态，禁止迟到发布 |
| capacity_exceeded | 停止接收，提示磁盘或配额问题 |

日志只记录公共错误码、请求标识、耗时、进度和内容身份，不能输出 token、签名 URL、内部原始响应或密码。服务失败不改成 not_found、正常、已排除或分析完成。

## 10. 联调验收

先在代码仓库根目录运行已有协议测试：

```bash
python -m pytest tests/test_workbench_version_source_contract.py tests/test_workbench_web.py -q
```

适配器使用现有函数，按顺序校验：`options_request` → `options_result` → `selected_lookup_request` → `lookup_result(..., expected_version_id=所选构建ID)` → `download_request` → `download_receipt`。这些调用不执行网络、下载、内容校验或入队；这些责任需要适配器和 worker 实现。

| 验收层 | 必验场景 | 完成证据 |
| --- | --- | --- |
| 消息 | 同名不同 ID、缺 revision/hash、重复 ID、无选项、跨产品返回、错误构建 | 请求及脱敏结果、自动化测试 |
| 查询 | 分页、快照过期、重复 cursor、产品切换、迟到结果 | 实际调用顺序和前端选择状态 |
| 下载 | 单/多文件、大文件、内容变化、断网、容量不足 | 实际字节数/hash、临时文件清理和错误状态 |
| 调度 | 重复提交、并发、预算、取消、恢复、崩溃、旧 attempt 返回 | 作业/attempt 记录、无重复发布 |
| 分析 | 下载成功但格式无效；有效 Trace 准备后才能分析；Excel 窗口绑定 | 数据状态、登记资产、分析实际输入 |
| 内网实测 | 服务鉴权、吞吐、进程峰值内存、磁盘、权限 | 环境、可复现命令和运行产物 |

既有合成测试通过只能证明消息边界。内部工具调用成功、回执正确或模型返回成功，都不能替代实际下载、内容检查和分析链路验收。
