# 按版本获取：配置与运行

2026-10-08。产品、版本、文件查询以及后台下载准备已接通 HTTP 适配器；真实内部数据工具仍需内部团队提供。本功能不使用 LLM API，也不需要环境变量。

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

这只是需要合并的配置片段，不是可以覆盖整份 deployment.json 的完整文件。id/revision 标识适配服务的兼容身份，语义变化需升级 revision；旧快照和未完成请求不会偷偷切换到新 provider。当前仅支持 HTTP/HTTPS 固定接口，CLI 传输仍待实现。未配置时查询返回明确的 provider_unavailable，不伪造选项。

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
| `/api/workbench/v1/projects/{project}/version-import` | `{"request_key":"幂等键","groups":[...]}` | 数据集 id、准备 job_id、状态；后台下载 |

groups 字段见适配指南，每侧最多 2 组，至少一组目标。query_id 引用服务保存的结果；产品、版本和文件身份须与记录一致，浏览器不能指定下载 URL、size/hash 或凭据。重复 request_key 的相同选择返回原任务，不重复入队；更改选择必须使用新 key。

打开产品下拉框时查询产品，选产品后打开版本下拉框时查询版本，选版本后自动加载文件。每组独立清空和隔离迟到结果，文件需用户明确勾选。“下载并准备所选数据”提交整次目标/基线测试数据集，完成后用户再通过原分析入口提交，当前不自动开始分析。

## 限额、恢复与范围

查询最多并发 2 个，单条 JSON 上限 1 MiB，每页 500 项；每次查询聚合最多 500 项、20 页，并拒绝重复 ID/cursor 和快照变化。超过限额报错，不截断为完整结果。查询记录有效期 15 分钟，缓存最多 1000 条；已经提交的作业冻结选择，不因本地查询记录过期丢失已接受请求。

下载使用原 prepare worker、调度资源限制、取消和 attempt。文件落在现有项目工作区 uploads 内，不新增外部数据目录。完成文件逐一核验并原子保存检查点；部分失败时整个数据集不允许分析。取消或旧 attempt 的迟到结果不发布，恢复复验完成文件并继续缺失对象。文件格式检测失败同样阻止整批发布。

当前接通的是查询、下载和完整数据集准备；用例标签和组来源保存在冻结请求中。**按用例范围自动拆分分析尚未实现**，不能把提供了 test_case 标签等同于已完成用例范围调查或声称已降低分析规模。多用例 Trace 的窗口可通过已有 Excel/JSON 时间窗入口指定，后续用例调度应复用这些范围与缓存。

## 验证

```bash
python -m pytest tests/test_workbench_version_flow.py tests/test_workbench_version_source_contract.py tests/test_workbench_web.py -q
node tests/workbench_web_behavior.cjs src/perfsage/workbench/web/app.js
```

测试使用合成 HTTP 工具和 Trace，覆盖四组选项、实际字节下载与 prepare、篡改版本、内容损坏、格式不支持、分页、恢复、幂等、取消和旧 attempt。内部服务鉴权、商用数据、吞吐、进程峰值内存、长时间断网及真实崩溃恢复需另行验收。
