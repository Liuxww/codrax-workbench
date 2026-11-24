# codrax 内部分析接口适配指南

面向需要从流水线或其他内部系统自动提交 Trace 分析并取回报告的开发者。共享目录已就绪、分析范围已知时，每个任务只需提交一次，再轮询返回的报告地址。数据需要上传、下载或先选用例时，在提交前登记数据集。

## 首次接入

向工作台维护方确认服务地址、允许的 `Origin`、调用账号和数据来源。接口前缀为 `/api/workbench/v1`。直提共享目录时，需要服务端登记的 `root_id` 和根内相对路径。项目和共享根可以查询一次并保存到调用方配置。

| 用途 | 调用 | 取用字段 |
| --- | --- | --- |
| 登录 | `POST /login`，带 `Origin`，JSON 为 `{"username":"…","password":"…"}` | 响应设置的 `perfsage_session` Cookie 和响应体中的 `csrf` |
| 查找项目 | `GET /projects` | `items[].id` |
| 查找共享根 | `GET /projects/{project}/roots` | `items[].id` 即 `root_id` |
| 查找指定分析配置 | `GET /projects/{project}/profiles` | `items[].id`，通过提交请求顶层的 `profile_id` 指定，省略时使用全局默认分析配置 |

后续请求带会话 Cookie。写请求同时带允许的 `Origin` 和 `X-CSRF-Token: <csrf>`。同一会话可处理多个任务。收到 `401` 时重新登录，再继续同一请求或报告查询。

## 共享目录直提示例

这个 Bash 示例需要 `curl` 和 `jq`。运行前设置 `CODRAX_URL`、`CODRAX_ORIGIN`、`CODRAX_USERNAME`、`CODRAX_ROOT_ID` 和 `CODRAX_REQUEST_KEY`。服务地址末尾省略斜杠。把目录和用例改为实际值，单侧分析可去掉 `baseline`。同一业务任务重试时沿用原请求键及请求体。

```bash
set -eu

api="$CODRAX_URL/api/workbench/v1"
state=$(mktemp -d)
trap 'rm -f -- "$state/cookies" "$state/body" "$state/headers"; rmdir -- "$state"' EXIT

read -rs -p 'codrax password: ' password
printf '\n' >&2
login=$(printf '%s' "$password" |
  jq -Rs --arg username "$CODRAX_USERNAME" '{username:$username,password:.}' |
  curl -fsS -c "$state/cookies" -H "Origin: $CODRAX_ORIGIN" \
    -H 'Content-Type: application/json' --data-binary @- "$api/login")
unset password
csrf=$(jq -er '.csrf' <<<"$login")

receipt=$(jq -n --arg key "$CODRAX_REQUEST_KEY" --arg root "$CODRAX_ROOT_ID" '{
  request_key:$key,
  source:{type:"shared",root_id:$root,target:"release-123/target",baseline:"release-122/baseline"},
  analysis:{kind:"trace",mode:"frame_duration",test_case_names:["首页滑动"]}
}' |
  curl -fsS -b "$state/cookies" -H "Origin: $CODRAX_ORIGIN" \
    -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
    --data-binary @- "$api/analysis-requests")
request_id=$(jq -er '.request_id' <<<"$receipt")
report_url=$(jq -er '.report_url' <<<"$receipt")
printf 'request_id=%s\nreport_url=%s\n' "$request_id" "$report_url"

deadline=$((SECONDS + 600))
while (( SECONDS < deadline )); do
  status=$(curl -sS --max-time 60 -b "$state/cookies" \
    -D "$state/headers" -o "$state/body" -w '%{http_code}' "$CODRAX_URL$report_url")
  case "$status" in
    202)
      delay=$(awk 'tolower($1)=="retry-after:" {sub(/\r$/,"",$2); print $2}' "$state/headers")
      sleep "${delay:-2}"
      ;;
    200)
      awk 'tolower($1)=="x-analysis-status:" {sub(/\r$/,"",$2); print "analysis_status=" $2}' "$state/headers"
      mv -- "$state/body" "codrax-$request_id.html"
      exit 0
      ;;
    *)
      printf 'GET report failed (HTTP %s)\n' "$status" >&2
      cat "$state/body" >&2
      exit 1
      ;;
  esac
done
printf 'Stopped waiting. Resume with GET %s\n' "$report_url" >&2
exit 1
```

首次运行包含一次登录、一次提交和多次报告查询。已有会话的后台进程可直接用已保存的 Cookie 和 CSRF 值提交。示例的等待预算由调用方控制，停止等待后任务仍在服务端继续。

## 单独准备数据并提交

需要先检查用例、留给多次分析复用，或文件还未接入时，先通过对应入口创建数据集。下列路径均相对于接口前缀。

| 数据来源 | 调用和输入 | 保存的响应字段 |
| --- | --- | --- |
| 共享目录 | `POST /projects/{project}/datasets`，例如 `{"sources":[{"root_id":"root_perf","relative_path":"release-123/target","side":"target","kind":"trace"}]}` | 数据集 `id`、准备任务 `job.id` |
| 下载链接 | `POST /projects/{project}/download-links`，例如 `{"request_key":"import-release-123","links":[{"url":"https://example.com/a.ftrace","side":"target","name":"a.ftrace"}]}` | 数据集 `id`、准备任务 `job.id` |
| 本地文件 | `POST /projects/{project}/uploads?name=a.ftrace&side=target&kind=trace`，请求体为原始文件字节。需要断点续传时使用下面的上传会话流程 | 数据集 `id`、文件 `asset_id`、准备任务 `job.id` |
| 版本数据 | 先用版本目录查询选定构建和文件，再调用 `POST /projects/{project}/version-import` | 数据集 `id`、可选的辅助准备任务 `job_id` |

### 分片上传

以下路径均带 `/projects/{project}` 前缀。

1. `POST /uploads/sessions`，提交文件 `name`、字节数 `size`、完整文件的十六进制小写 `sha256`，可选 `side` 和 `kind`。保存响应中的 `session_id`，按 `chunk_size` 分片。
2. `POST /uploads/sessions/{session_id}/chunks/{index}`，索引从 0 开始。请求体传分片字节，`X-Chunk-SHA256` 传该分片的 SHA-256。续传先用 `GET /uploads/sessions/{session_id}` 读取 `received`，再传缺少的分片。
3. `POST /uploads/sessions/{session_id}/complete`，拿到数据集 `id`、`asset_id` 和准备任务 `job.id`。

### 按版本登记

版本目录查询均为 `POST`，路径加 `/projects/{project}` 前缀。

1. `/version/products` 传 `{}`，保存产品查询的 `query_id` 和产品 ID。
2. `/version/versions` 传 `{"parent_query_id":"产品查询的 query_id","selected_id":"产品 ID"}`，保存版本查询的 `query_id` 和构建 ID。
3. `/version/files` 或 `/version/summary` 传 `{"parent_query_id":"版本查询的 query_id","selected_id":"构建 ID"}`。按文件选择用 `files`，整版本登记可用 `summary`。
4. `/version-import` 传下面的登记请求。要限制文件时加 `candidate_ids`。返回 `registered` 且 `job_id` 为空时可提交分析，服务端在分析阶段下载原始 Trace。

```json
{
  "request_key": "import-build-123",
  "groups": [
    {
      "selection_id": "target-1",
      "side": "target",
      "product_id": "product_1",
      "version_id": "build_123",
      "query_id": "query_files"
    }
  ]
}
```

### 使用数据集提交

需要查用例且接入返回了准备任务 ID 时，先轮询 `GET /jobs/{prepare_job_id}` 等待 `completed`。用例从 `GET /projects/{project}/datasets` 按数据集 ID 查 `test_cases`，必要时翻页。比较目标和基线时可分别登记数据集，按共同用例选定分析范围。分析范围已确定时可以直接提交数据集 ID，服务端会等待必要的准备工作。调用 `POST /analysis-requests` 时，用下面的对象替换 `source`。

```json
{
  "type": "dataset",
  "dataset_ids": ["data_target", "data_baseline"],
  "dataset_roles": {
    "data_target": "target",
    "data_baseline": "baseline"
  }
}
```

多个数据集必须来自同一项目，且显式提供角色。报告查询沿用提交响应中的 `report_url`。 [版本工具适配](workbench-internal-version-adapter-guide.md) · [分析入参和响应](backend-analysis-requests-api.md)

## 重试、恢复与验收

| 现象 | 调用方处理 |
| --- | --- |
| 提交响应丢失 | 用同一账号、同一 `request_key` 和同一请求体重试 `POST /analysis-requests`。收到 `idempotency_conflict` 时核对键对应的请求 |
| 单独接入后中断 | 已拿到数据集 ID 时继续用该 ID。下载链接和版本登记可用原请求键重试。共享目录单独登记和普通上传没有请求键，提交响应丢失时先查询已有数据集 |
| 查询中断或返回 202 | 用已保存的 `report_url` 继续查询。调用方重启后也可用该地址接续 |
| 收到 200 | 保存 HTML，并记录 `X-Analysis-Status`。值为 `partial` 时按部分完成处理 |
| 收到 409 | 记录 `request_id`、已返回的任务 ID、`stage` 和 `error_code`。若为 `results_archived`，用现有工作台按 `job_id` 加载结果后重查 |

接入验收至少覆盖同键重提返回相同请求 ID、准备失败信息可定位、分析完成后报告可打开，以及同一报告可从工作台下载。调用方应持久化请求键、请求 ID 和报告地址，日志保留状态及错误码。
