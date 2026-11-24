# codrax 后台分析与报告接口

接口前缀为 `/api/workbench/v1`。使用工作台登录会话。调用方保存 `POST /login`
设置的 Cookie，提交时同时携带允许的 `Origin` 和登录返回的 `X-CSRF-Token`。

## 提交分析

`POST /analysis-requests`，请求体为 JSON。

```json
{
  "request_key": "release-123-home-scroll",
  "source": {
    "type": "shared",
    "root_id": "root_perf",
    "target": "release-123/target",
    "baseline": "release-122/baseline"
  },
  "analysis": {
    "kind": "trace",
    "test_case_names": ["首页滑动"]
  }
}
```

- `shared` 使用已登记且允许访问的共享根。路径相对于该根，`baseline` 可省略。
- 复用已有数据时使用 `{"type":"dataset","dataset_ids":["data_123"]}`。多个数据集来自同一项目，并通过
  `source.dataset_roles` 显式指定各自的 `target` 或 `baseline`。支持复用已有上传、链接和版本登记数据集。
- 项目由共享根或数据集确定。省略顶层 `profile_id` 时取工作台全局默认分析配置。
- `analysis.kind` 必填，支持 `trace`、`fence-gap`、`startup`。
  检测器、平台、分析强度、时间窗和用例参数沿用普通分析。
- 同一登录账号用相同 `request_key` 和相同请求重试会拿回同一个 `request_id`。
  同键改请求返回 `409 idempotency_conflict`。

受理后返回 `202 Accepted`。

```json
{
  "request_id": "ar_123",
  "status": "preparing",
  "report_url": "/api/workbench/v1/analysis-requests/ar_123/report"
}
```

准备和分析独立于调用方连接继续运行。业务校验需要读取准备结果时，失败会出现在报告接口的状态响应中。
已有版本数据集按现有规则处理辅助文件和延后下载。鸿蒙、卓易通和安卓的 Trace 接纳、
平台筛选及报告证据均沿用已有分析入口。

## 单独准备数据集

需要先核对用例、复用同一数据集或由不同系统提交分析时，可以按三步调用。

1. `POST /projects/{project}/datasets` 登记共享目录。请求示例为
   `{"sources":[{"root_id":"root_perf","relative_path":"release-123/target","side":"target","kind":"trace"}]}`。
   响应中的 `id` 是数据集 ID，`job.id` 是准备任务 ID。通过 `GET /jobs/{job.id}` 等待准备完成，
   需要选择用例时再查 `GET /projects/{project}/datasets`。已有上传、下载链接和版本登记入口也可以单独接入。
2. `POST /analysis-requests`，设置 `source` 为 `{"type":"dataset","dataset_ids":["data_123"]}`，
   并传入分析选项。多数据集按分析侧别显式提供 `source.dataset_roles`。
3. 请求提交响应的 `report_url` 查询或下载报告。

## 查询进度或下载报告

带同一登录会话请求 `GET /analysis-requests/{request_id}/report`。

| HTTP | 响应 |
| --- | --- |
| 202 | JSON，包含 `request_id`、`status`，以及已知的 `prepare_job_ids` 或 `job_id`。按 `Retry-After` 重查 |
| 200 | HTML 附件，`X-Analysis-Status` 为 `completed` 或 `partial` |
| 409 | JSON，包含 `status`、`stage`、`error_code`。阶段为 `prepare`、`analysis` 或 `report` |

`results_archived` 表示报告已归档。通过现有工作台按返回的 `job_id` 加载结果后，重查同一报告 URL。
报告与工作台下载的已发布 HTML 相同。

## 部署和回退

按现有工作台服务发布流程更新并重启。随工作台初始化增加独立请求表，
正在等待准备的请求会在服务重启后继续推进。回退时恢复旧版本服务即可，
普通任务和报告仍由既有接口访问。新接口接收的请求记录保留供再次升级后接续。
