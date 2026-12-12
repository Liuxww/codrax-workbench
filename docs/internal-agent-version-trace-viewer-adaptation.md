# codrax 版本 Trace 查看链接适配

内部 Agent 修改部署配置 `version_source.script` 指向的本地脚本，通常为项目根目录下的 `local_tools/version_source.py`。给 `lookup` 返回的每条 Trace 补充原始 OBS 路径。工作台保存该路径，并在发布报告或在线查看时生成「打开 Trace」链接。

## 修改 `lookup` 返回值

在 `perfsage-version-source/1` 的 `lookup` 成功响应中，为每个能获取原始对象路径的 Trace item 增加 `trace_path`。以下是路径下载模式的响应示例。

```json
{
  "schema": "perfsage-version-source/1",
  "status": "found",
  "snapshot_id": "capture-s1",
  "version_id": "build-1",
  "path_prefix": "/tests/run-1/",
  "items": [
    {
      "file_path": "/tests/run-1/case_001/hitrace/run 01.ftrace",
      "trace_path": "obs://trace-bucket/build-1/case_001/hitrace/run 01.ftrace"
    },
    {
      "file_path": "/tests/run-1/case_001/hitrace/run 02.ftrace",
      "trace_path": "obs://trace-bucket/build-1/case_001/hitrace/run 02.ftrace"
    }
  ],
  "next_cursor": null
}
```

- 从内部数据源为当前 item 取得 `obs://<bucket>/<object-key>`，保留 bucket 和完整对象路径。同一版本内的多个 Trace、目标和基线分别返回各自的路径。若获取不到，省略该可选字段。字段长度上限为 4096 个字符，值须为非空字符串且无 ASCII 控制字符。
- 保留既有 `file_path`、`path_prefix`、候选身份、快照和分页行为。`file_path` 继续服务于代理下载。`trace_path` 使用原始 OBS 对象地址，省去代理主机、查看器前缀、签名和鉴权参数。对尚未转义的字面 `%`，用 `%25` 表示。
- 如果下载对象是 ZIP，仅在能确定 item 对应的查看对象时填写 `trace_path`。工作台会将该 item 的打开链接关联到此路径。包含多个独立 Trace 且无法一一对应时，省略字段，沿用既有归档下载链接。
- 现有版本用例识别也会尝试从 `trace_path` 读取采集目录。保持真实目录层级，并验收用例名、执行身份和目标／基线分组。鸿蒙、卓易通、安卓均使用这一字段约定。卓易通的宿主和客体按各自对应的 Trace 返回路径。

## 部署与验收

在 `runtime/config/deployment.json` 的顶层配置查看器前缀，包含查看器要求的参数名及分隔符。以下配置使用 `url` 参数。

```json
"trace_open_url_prefix": "https://viewer.example/#!/?url="
```

第一条示例 Trace 的打开链接为 `https://viewer.example/#!/?url=obs://trace-bucket/build-1/case_001/hitrace/run%2001.ftrace`。工作台保留 OBS URI 的 `:/` 和已有百分号转义，并编码空格、非 ASCII 字符及 `#`、`&`、`+` 等参数中的特殊字符。配置实际前缀后，用真实查看器确认参数解析和对象定位。

若前缀为 `https://viewer.example/open?url=`，查看器读取查询参数时会解码一次。含非 ASCII 字符的 OBS 地址会多转义一次。例如，路径中的「数」在报告链接中为 `%25E6%2595%25B0`，读取参数后为 `%E6%95%B0`。上面的 `#!/?url=` 位于片段中，仍只编码一次。纯 ASCII 地址沿用原规则。

共享目录的查看地址在各自的 `shared_directories` 配置项里填写。下面的配置可以和顶层的版本查看器前缀同时使用。

```json
"shared_directories": [
  {
    "id": "lab",
    "label": "实验室",
    "path": "/mnt/lab-traces",
    "trace_open_url_prefix": "https://shared-viewer.example/lab/open?path="
  }
]
```

例如，在准备数据时选择 `release/day/case_001`，目录下的 `hitrace/run 01.ftrace` 会生成 `https://shared-viewer.example/lab/open?path=case_001/hitrace/run%2001.ftrace`。拼接路径从选中目录的末级名称开始。选择整个共享根时从共享根的末级名称开始，直接选择单个文件时拼接文件名。按现场查看器要求在前缀里填写固定路径和分隔符。目标与基线可分别使用版本和共享目录查看器。旧在线报告从冻结的准备清单恢复所选目录。历史下载 HTML 使用发布时的链接。

1. 更新工作台和本地脚本，使用现场的部署配置重启服务。保留 `version_source.download` 的现有配置。
2. 旧报告已保存含非 ASCII 字符的 OBS 路径和分析结果时，升级后在线查看或重新下载即可应用查询参数编码修复。已下载到本地的文件保持原样。若旧登记缺少所需的对象路径，重新选择产品和版本，用新 `lookup` 快照登记并生成报告。
3. 确认分析继续从代理下载并完成。检查在线报告和下载 HTML 的「打开 Trace」，逐项核对目标、基线和同版本多条 Trace 的对象路径。覆盖现场使用的 ZIP 形态及至少一条含空格或保留字符的路径。
4. 对上线范围内的鸿蒙、卓易通和安卓分别记录真实样例是否可下载、可分析、可打开。缺少采集或现场样例的平台记为未验证。

若需回退，恢复部署前的工作台版本、本地脚本和本次涉及的配置，再重启服务。若回退版本的 `lookup` 契约尚不支持 `trace_path`，同步从脚本响应移除此字段。

脚本调用参数和完整版本源契约见[版本查询与 Trace 下载本地工具适配](internal-agent-version-local-tools-guide.md)。
