# 日常只维护所用入口的配置

Trace、窗口和启动分析统一使用 `vnext/default.json`。完整默认值由包内
`src/perfsage/vnext/default_config.json` 提供，不需要复制到用户文件。
用户文件只写需要修改的项；无需修改时保留当前两个设置即可。

```json
{
  "jank_detection": {"mode": "external", "refresh_hz": 60}
}
```

使用 Trace 自行识别长帧时把 `mode` 改为 `frame_duration`；Fence 间隔口径使用
`present_fence`；外部帧标签仍使用 `external`。不要为了减少配置而改变统计口径。
并发默认八、后端默认 NumPy；需要调整时只追加 `workers` 或 `backend`。
Provider 和工具目录按需放入 `input`，窗口默认类型和应用名按需放入
`window_analysis`。阈值、预算和外部分析工具属于高级设置，不必逐项填写。

加载顺序：包内默认值 → 用户 `vnext/default.json` → 显式 `--config` → 对应命令行参数。
JSON 对象递归合并，只覆盖指定字段；数组整体替换。不同入口共用此解析规则。

其他文件按用途选用，普通 Trace 分析不会全部读取：

| 文件 | 用途 |
| --- | --- |
| `perfsage.local.json` | 已有报告服务、模型和源码配置，保留现有部署 |
| `startup-association.json` | 启动点击关联的专项设置 |
| `research-radar-sources.json` | 研究雷达来源，与 Trace 分析无关 |
| `vnext/codrax-local.json` | 可选 Codrax 部署配置，只有显式选择时读取 |

配置样例位于 `examples/config/`，测试专用配置位于 `tests/fixtures/config/`。
不要修改包内默认文件来调整本机部署；不要复制所有高级默认项到用户文件。
