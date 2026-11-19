# 按版本获取：配置与运行

HTTP 路径下载的 socket 等待上限为60秒（不会超过本次 download_seconds 预算）。收到响应头后另行记录 body 最后有效数据的时间；60秒无进展失败，只有有效 body 数据才重置空闲计时，EOF或迟到数据不续期。持续有数据也仍受 download_seconds 总时限限制（默认3600秒）。空闲或socket超时返回可重试的 timeout，失败文件沿用原未完成文件清理及恢复约定。

## 丢帧任务按用例流水执行（2026-10-13）

丢帧版本任务冻结清单后，直接把元数据源计划提交到既有用例流水线，不再先下载全部 Trace。按用例执行的 worker 空位接纳后续用例；原始数据驻留预算也同时限制预取。每个已接纳用例的下载使用共用有界线程池，最多 8 个 I/O 线程，分析并发继续服从任务分配的 Trace workers。未知大小按上传上限保守预留，不承诺磁盘不足时仍跑满 workers。

用例结果检查点保存且解析/查询资源关闭后，删除该用例的版本原始文件，保留操作/inode 元数据、来源身份和报告。失败恢复复用已完成用例检查点，未完成用例保留已下载文件并复验；整任务完成后的既有清理负责剩余文件。普通上传和共享目录原始输入不受这项回收影响。启动和独立窗口分析仍沿用原执行入口。

## 当前门户的分次接入方式（2026-10-09）

新建分析可在“测试用例”中选择一个已确定身份的用例，默认“全部用例”。选定名称包含该用例的全部执行次数；对比时选择目标/基线数据的共同用例。运行时只下载所选用例的原始 Trace，操作和 inode 辅助数据仍按原接入范围准备及复用。缺少可靠用例身份的数据不猜测分组，仍可全量分析；任务详情记录所选名称。

每次直接选择产品和版本，最多两组；两组共同组成该份数据。界面不选择数据用途：控制台新登记固定以 `side='target'` 提交作为兼容默认值，实际用途在“新建分析”中为每份数据指定。需要对比时分别创建两份数据，先后顺序不限。创建只登记版本快照、文件身份和来源，不下载、不创建后台准备任务；登记后即可在“新建分析”同时勾选提交，无需填写历史任务 ID。

版本数据集可以有多份并存。已有任务排队或执行时，仍可提交引用同一版本数据集的新分析。共用版本数据集的任务由调度器依次启动，一次分析最多引用两份版本数据集。待执行任务也会阻止提前放弃并清理数据。旧混合目标/基线数据集按原有冻结的组信息读取，数据用途以分析请求为准。

内部工具协议保持不变，每次 version-import 的 groups 可仅包含 baseline 或仅包含 target；旧一次提交双侧的接口调用仍兼容。用相同 request_key 重试同一选择时，返回仍可用的登记；原登记已删除或进入清理时，按有效目录快照重新登记，并为新数据集创建独立的准备任务（如需）。原始 Trace 只在分析执行时下载；丢帧任务按上文用例流水执行，辅助元数据沿用既有准备和复用入口。失败/取消保留或清理仍按既有生命周期执行，已完成的文件校验后复用；版本或下载配置身份变化时拒绝偷偷改换来源。未分析的登记数据可主动放弃，不需要先下载才能释放。旧准备任务和已准备的数据继续兼容。

2026-10-08。产品、版本、文件查询以及后台下载准备已接通本地脚本与 HTTP 适配器；真实内部数据工具仍需内部团队提供。本功能不使用 LLM API，也不需要环境变量。

新增推荐的路径下载模式：在 version_source 下配置 download.base_url、download.operations_suffix、download.io_map_suffix。内部 lookup 返回 file_path 与 path_prefix，平台 GET 下载 Trace 和辅助资源，操作目录要求服务端提供 ZIP。完整配置和返回示例见 [内部适配指南](internal-agent-version-local-tools-guide.md) 开头；未配置 download 时仍走旧工具下载。普通 Trace 分析会传递操作文件清单和 IO 映射路径给已有 local_tools。路径模式不代表已实现按用例分批处理，仍受整组准备及既有容量上限约束。

业务链路为：加载产品 → 选择产品 → 加载该产品版本 → 选择版本 → 查询数据库连接信息 → 连接数据库 → 查询 Trace 路径 → 下载并校验 → 分析。数据库连接信息和路径查询属于内部工具 lookup 的职责，平台不直接连接业务数据库；实际下载属于 download。详细映射见 [内部适配指南](internal-agent-version-local-tools-guide.md)。真实接口、数据库及路径访问方式仍由内部团队提供。

## 配置文件

在实际启动使用的项目内 `deployment.json` 中增加以下字段，保留原有 Host、Origin、Codrax、助手和限额配置。地址为占位示例，替换成真实内部工具接口。服务启动时加载并校验配置，修改后按原更新/重启方式生效。

```json
{
  "version_source": {
    "id": "internal-trace-data",
    "revision": "1",
    "metadata_url": "http://10.0.0.20:9000/catalog",
    "download_url": "http://10.0.0.20:9000/download",
    "api_key": "填写内部工具凭据，无鉴权时可省略",
    "timeout_seconds": 30,
    "download_seconds": 3600
  }
}
```

这只是需要合并的配置片段，不是可以覆盖整份 deployment.json 的完整文件。id/revision 标识适配服务的兼容身份，语义变化需升级 revision；旧快照和未完成请求不会偷偷切换到新 provider。推荐 local 传输统一运行；原 HTTP/HTTPS 固定接口保留兼容。未配置时查询返回明确的 provider_unavailable，不伪造选项。

凭据只在服务端使用，不返回浏览器。运行配置会存入工作台私有数据库供 prepare 子进程读取，因此数据库和备份需按现有服务配置保护；不把真实配置或数据库提交 Git。

## 内部 HTTP 工具

`metadata_url` 接收 POST JSON，action 为 products、versions、lookup。请求和响应字段见 [适配指南](workbench-internal-version-adapter-guide.md) 与 [协议契约](workbench-version-source-contract.md)。api_key 非空时请求携带 `Authorization: Bearer ...`。接口不能依靠重定向，适配器拒绝重定向。

`download_url` 接收 POST download 请求，响应体直接为对象字节，不能是 URL、JSON 包裹或 base64 文件。返回头 **X-Codrax-Receipt** 为 UTF-8 JSON 下载回执经过标准 Base64 编码后的字符串。例如内部 Python 服务可生成：

```python
receipt_header = base64.b64encode(
    json.dumps(receipt, ensure_ascii=False).encode("utf-8")
).decode("ascii")
```

回执字段仍为 schema、candidate_id、revision、offset、size、sha256。头中的回执只是一份声明，服务独立检查实际传输的大小和 SHA-256，并在流完成后才登记文件。当前 offset 固定为 0；恢复复用已校验完成的文件，未完成文件从零重传。

元数据正常错误可返回 `{"error_code":"snapshot_expired","retryable":false}`。HTTP 401/403 映射 authentication_failed、404 映射 object_unavailable、409 映射 snapshot_expired、429 映射 rate_limited、504 映射 timeout，其余 HTTP 失败映射 provider_unavailable，不向用户透出原始响应。

## 前端到工作台的接口

均为 POST，使用现有登录 Cookie、Origin 和 X-CSRF-Token。project 使用工作台当前共享项目 ID；不是内部产品 ID。

| 接口 | 请求体 | 返回和作用 |
| --- | --- | --- |
| `/api/workbench/v1/projects/{project}/version/products` | `{}` | 产品选项及 query_id |
| `/api/workbench/v1/projects/{project}/version/versions` | `{"parent_query_id":"产品查询ID","selected_id":"产品ID"}` | 对应产品的版本选项及 query_id |
| `/api/workbench/v1/projects/{project}/version/files` | `{"parent_query_id":"版本查询ID","selected_id":"构建ID"}` | 对应构建的文件清单及 query_id |
| `/api/workbench/v1/projects/{project}/version-import` | `{"request_key":"幂等键","groups":[...]}` | 数据集 id、job_id=null、status=registered；只登记 |

groups 字段见适配指南，每侧最多 2 组，可以单独登记目标或基线。query_id 引用服务保存的结果；产品、版本和文件身份须与记录一致，浏览器不能指定下载 URL、size/hash 或凭据。重复 request_key 的相同选择返回原数据，不重复创建；更改选择必须使用新 key。

打开产品下拉框时查询产品，选产品后打开版本下拉框时查询版本，选版本后自动加载文件清单。每组独立清空和隔离迟到结果，文件需用户明确勾选。“创建所选版本数据”登记选择，用户再通过原分析入口提交。分析任务执行时下载并准备输入，当前不自动开始分析。

## 限额、恢复与范围

### 版本数据保留与清理

按版本获取不再有工作台级占用：任意多份版本数据集可以并存，互不阻断，跨账号跨项目也不再共用名额。登记一次最多 2 个数据组，共同组成该份数据；控制台新登记固定提交 `side='target'` 作为兼容默认值，真实用途由分析请求的 `dataset_roles` 决定。相同幂等键的同一提交仍返回原数据。

确认分析任务 `completed`、相关进程退出后，调度器自动删除该版本数据集登记在 workspace/projects/<project_id>/uploads 中的原始文件及其专属 `.part`，标记资产不可用、数据集 `cleaned`；报告、任务、判断、来源身份与审计保留。不会删除普通上传、共享目录原文件、其他任务临时文件、报告或历史记录。解析缓存与既有备份不属于这次原始文件清理，仍按原管理方式保留，不能宣称整个历史磁盘占用因此归零。

删除前持久标记 `cleanup_pending` 并禁止资产下载和新分析；中途崩溃不会把半删除的数据重新当作 ready，重启后继续清理。清理失败保留原始输入并重试；展开文件的容量要到清理完整结束才释放。旧实现留下的、无法归属到具体数据集的孤立临时文件不能自动当作该任务文件删除，需要运维核对归属。

失败、部分完成和待恢复任务保留未完成用例的原始数据，以支持原恢复流程；已持久提交的丢帧用例通过检查点恢复，其原始文件已回收。服务停机或账号撤销造成的中断不等于用户放弃数据。用户明确取消的任务在确认退出后清理。等待分析或失败后不再使用的数据，可在“按版本获取”列表中对该项点击“放弃并清理”，确认后申请清理；正在运行或待恢复的任务需先通过原任务取消入口处理。

清理后历史报告仍可访问，原始 Trace 下载和以原数据直接重跑/恢复不可用；重新分析应重新选择产品、版本和文件获取数据。已经确认的相同分析提交仍按原幂等身份返回原任务，不因清理产生重复分析。旧版本已保存数据不自动批量删除，用户明确放弃后清理；有多项旧数据时逐项处理。

GET `/api/workbench/v1/version-datasets` 返回已登记的版本数据集列表（数据集 id、产品/版本名、状态、清理状态、创建时间）。POST `/api/workbench/v1/datasets/{id}/release-version`（登录、Origin、CSRF，空 JSON）申请放弃该份数据，调度器执行清理，不改旧分析完成/失败判断。旧接口 GET `/api/workbench/v1/version-capacity` 保留为兼容投影：返回最早一份未清理数据集的 dataset_id/status/active/can_release，`blocked_sides` 恒为空数组；它只读、不参与登记资格判定。登记与清理都不降低普通任务或 Agent 集群的并发配置。

查询最多并发 2 个，单条 JSON 上限 1 MiB，每页 500 项；每次查询聚合最多 500 项、20 页，并拒绝重复 ID/cursor 和快照变化。超过限额报错，不截断为完整结果。查询记录有效期 15 分钟，缓存最多 1000 条；已经提交的作业冻结选择，不因本地查询记录过期丢失已接受请求。

下载在 analysis worker 内通过共用单对象传输实现，使用该分析任务的调度资源限制、取消和 attempt；旧 prepare 任务继续兼容。文件落在现有项目工作区 uploads 内，不新增外部数据目录。完成文件逐一核验并原子保存检查点；取消或旧 attempt 的迟到结果不发布，重试复验完成文件并继续缺失对象。丢帧输入按用例提交，失败不影响已持久保存的其他用例结果；启动和旧准备入口保留完整输入准备行为。

丢帧任务的用例归属使用既有业务身份和用例执行分组，不单凭标签猜测；无法明确归属的批次仍保持串行屏障，避免缩小取证范围。多用例 Trace 的窗口可通过已有 Excel/JSON 时间窗入口指定，继续复用已有范围与根因规则。

## 验证

```bash
python -m pytest tests/test_workbench_version_flow.py tests/test_workbench_version_source_contract.py tests/test_workbench_web.py -q
node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js
```

测试使用合成 HTTP 工具和 Trace，覆盖四组选项、实际字节下载与 prepare、篡改版本、内容损坏、格式不支持、分页、恢复、幂等、取消和旧 attempt。内部服务鉴权、商用数据、吞吐、进程峰值内存、长时间断网及真实崩溃恢复需另行验收。

## 统一运行（推荐）

内部团队将脚本放在项目 `local_tools/version_source.py`，配置集中合并进 `runtime/config/deployment.json`：

```json
{"version_source":{"transport":"local","id":"internal-trace-data","revision":"1","script":"local_tools/version_source.py","timeout_seconds":30,"download_seconds":3600,"settings":{}}}
```

只启动原工作台服务，不再单独启动版本查询/下载服务。脚本按需调用，所需凭据只填 settings，不使用环境变量。更新代码后执行原 `sudo python3 deploy/workbench-linux/update.py`；已经安装最新代码仅修改配置时，在确认活动任务后重启 `perfsage.service`。真实工具实现仍由内部团队提供，不能仅添加配置就得到实际选项。

文件参数和四种 action 示例见 [完整内部适配指南](internal-agent-version-local-tools-guide.md)。下载直接写既有上传暂存文件，避免再复制一份 Trace；实际字节经过大小/hash、格式、容量、取消和 attempt 检查才发布。合成测试涵盖真实子进程，Linux 服务账号、内部系统鉴权与商用规模仍待现场验证。
