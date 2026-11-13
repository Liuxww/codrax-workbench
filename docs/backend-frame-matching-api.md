# codrax 后台帧匹配接口

2026-11-13：新分析结果的 `items[].match` 可包含 `target_thread_identity` 与
`baseline_thread_identity`，由已保存的原生匹配结果直接投影。各对象包括 source_id、
process_id、process_name、thread_id、thread_name、thread_role（main/worker/unknown）。
PID/进程名缺失时为 null；PID/TID 只在各自 Trace 内标识归属，不用于跨 Trace 数字相等
匹配。旧结果没有这些字段时不补造。该修订不改变匹配率或 reference_only 统计口径。

所有路径以 `/api/workbench/v1` 为前缀。后台调用沿用工作台登录会话；POST 请求
携带允许的 `Origin`、登录 Cookie 和登录返回的 `X-CSRF-Token`。不新增认证方式。

当前接口复用完整 Trace 原生分析任务，只收窄返回视图，并不跳过根因计算，也不承诺
比普通分析更快。任务、取消、恢复、重跑、预约、去重和报告归档均沿用工作台实现。

## 1. 后台接入数据

共享目录：先 `GET /projects/{project}/roots` 获取服务端已配置的根目录，然后：

```http
POST /projects/{project}/datasets
Content-Type: application/json

{"sources":[{"root_id":"root_xxx","relative_path":"batch/target","side":"target","kind":"trace"}]}
```

返回 `id`（数据集）和 `job.id`（准备任务）。通过 `GET /jobs/{job_id}` 查询准备状态，
通过 `GET /projects/{project}/datasets` 查询数据集。服务端扫描与校验在准备任务中执行。
路径相对于已配置共享根目录；不接受任意绝对路径。目标与基线可以分别接入。

版本数据按以下顺序调用；所有查询均为 POST：

| 路径 | JSON 请求体 |
| --- | --- |
| `/projects/{project}/version/products` | `{}` |
| `/projects/{project}/version/versions` | `{"parent_query_id":"产品查询返回的query_id","selected_id":"产品ID"}` |
| `/projects/{project}/version/summary` | `{"parent_query_id":"版本查询返回的query_id","selected_id":"版本ID"}` |
| `/projects/{project}/version-import` | 见下文 |

```json
{
  "request_key": "version-selection-001",
  "groups": [{
    "selection_id": "target-1", "side": "target",
    "product_id": "产品ID", "version_id": "版本ID",
    "query_id": "summary返回的query_id"
  }]
}
```

不传 `candidate_ids` 表示登记该查询中的全部文件。版本数据源必须已经在服务端配置。
返回 `id` 作为数据集 ID。有 `job_id` 时等待辅助文件准备任务完成；原始 Trace 在分析时
下载。无 `job_id`、状态为 `registered` 时可以直接提交分析。单纯登记不表示 Trace 已下载。

也可复用 `/projects/{project}/uploads` 上传接口接入调用方本地文件。

## 2. 提交匹配任务

```http
POST /projects/{project}/frame-matching
Content-Type: application/json

{
  "request_key": "frame-match-001",
  "dataset_ids": ["data_target", "data_baseline"],
  "dataset_roles": {"data_target": "target", "data_baseline": "baseline"},
  "profile_id": "profile_xxx",
  "mode": "frame_duration",
  "frame_platform": "aosp",
  "analysis_intensity": "low"
}
```

配置 ID 从 `GET /projects/{project}/profiles` 获取。`kind` 可省略，固定为 `trace`；
其他参数、数据准备门禁、平台和阈值校验与原 `/projects/{project}/jobs` 完全共用。
数据集包含用例时须按既有规则传入 `test_case_names`；多数据集必须显式声明角色。
单侧数据仍可分析，但返回 `comparison_enabled: false`，不产生虚构匹配。

目标／基线对比要求存在共同用例。共享目录可沿用既有
`目标目录/用例名_执行编号/hitrace/xxx.sys`、
`基线目录/用例名_执行编号/hitrace/xxx.sys` 结构，并在请求中指定
`"test_case_names":["用例名"]`。只有平铺匿名上传、没有可解析共同用例的数据，
会按既有规则返回 `no_common_test_cases`；相似文件名本身不能建立配对身份。
共享目录批量扫描沿用 `hitrace/*.sys` 接纳规则；普通 `.ftrace` 可通过上传或显式文件
选择接入，不会因这个新接口自动扩大目录扫描范围。

HTTP 202 返回现有任务字段（包括 `id`、`status`、可能的 `reused`）以及：

```json
{
  "status_url": "/api/workbench/v1/jobs/job_xxx",
  "result_url": "/api/workbench/v1/jobs/job_xxx/frame-matching",
  "report_url": "/api/workbench/v1/jobs/job_xxx/frame-matching?format=html"
}
```

相同 `request_key`、相同请求可安全重试；内容改变会产生幂等冲突。与普通任务相同，
分析输入相同可能复用已有结果。任务在工作台任务列表可见，关闭调用端不取消任务。

## 3. 获取匹配结果和汇总报告

`GET /jobs/{job_id}/frame-matching?limit=100&cursor=0` 返回：

- `summary`：原报告已保存的目标记录数、严格匹配数、同操作参考数、未匹配数及比例。
- `version_comparison`、`operation_comparison`：原报告已保存的版本和操作汇总。
- `items`：分页匹配视图，含目标观测身份、来源 ID、线程、纳秒区间、业务范围、双侧
  帧显示身份与耗时，以及已保存的 `matched`、`reference_only`、原因和评分。
- `next_cursor`：下一页游标，为 `null` 时本次结果已结束。`limit` 为 1–1000。

`result_sha256` 标识本次读取的已发布结果。游标只对同一份结果有效；调用方应核对
各页摘要一致，任务恢复／重跑或重新发布导致摘要变化时从第一页重新读取。
不返回原始 Trace、私人配置、文件下载地址或根因明细。

`GET /jobs/{job_id}/frame-matching?format=html` 返回静态汇总 HTML，包含相同的汇总和
分页匹配明细，可直接保存。每页显示完整汇总，明细通过“下一页”继续读取。

匹配评分不是准确率；同操作参考不计入严格匹配；汇总口径沿用报告，不从分页行重算。
`job_status` 和 `result_status` 明确保留局部完成或失败边界，不将缺失结果补成零。

| 响应 | 含义 |
| --- | --- |
| 401 / 403 | 未登录、会话失效或无权限／CSRF 不合法 |
| 409 `frame_matching_unavailable` | 尚无已发布本地结果，或归档结果需要先加载 |
| 409 `frame_matching_not_applicable` | 非 Trace 分析任务 |
| 409 `frame_matching_schema_unsupported` | 历史结果缺少当前帧卡片投影，须重跑 |
| 409 `artifact_changed` | 本地结果校验失败 |
| 422 | 参数或业务范围不合法 |
| 429 | 服务端结果查询容量繁忙，可稍后查询 |

## 部署与回退

本次仅变更 HTTP 编排与已保存结果投影，不变更原生 ABI、匹配算法、统计口径、缓存版本
或数据库结构。更新服务代码并按既有部署流程重启工作台；已有完整帧卡片结果无需重跑。
回退本次接口变更并重启即可，既有任务和分析产物保持原格式。

验证区分 HTTP 合成数据回归、实际原生调用的合成 ftrace 验证、真实 Trace 和部署现场验证。
后两项不能由前两项通过替代。
