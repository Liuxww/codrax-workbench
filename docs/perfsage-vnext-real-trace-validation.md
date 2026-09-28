# PerfSage vNext 无 Provider 真实文本 Trace 验证

## 结论

2026-09-25 已使用 50 份真实采集内容的文本 Trace 片段完成无 Provider 端到端验证：

- 50/50 识别为 `text_ftrace`；
- 0 份解析失败；
- 43,467 条真实事件进入解析；
- 无 metrics、无 Provider、无外部 Trace 解析服务；
- import、analyze、reconcile、render、complete 全部成功；
- 首次完整分析约 34 秒，其中 analyze 约 30 秒；
- 相同 run 再分析命中 50/50 解析缓存，完整命令约 6.4 秒；
- 生成 376 个观察结论、32 个跨片段分组、22 个优化候选。

报告：

`outputs/vnext-real-text-no-provider-50/20260925-162755-059dbe8f/report.html`

## 语料边界

当前本机可确认来源的完整真实抓取只有 2 次。为了先验证批量、并发、缓存、事实提取和聚合链路，本次从这 2 次抓取中生成了 50 个连续且互不重叠的时间片：

- 25 个来自 `.ugc.aweme.lite` 相关真实设备抓取；
- 25 个来自 `com.baidu.tieba` 相关真实设备抓取；
- 没有插入合成事件；
- 每个片段在 `manifest.json` 中记录源 SHA-256、源行号范围、时间范围和自身 SHA-256；
- 这应称为“50 个真实 Trace 片段”，不能称为“50 次独立设备采集”。

原始抓取属于客户派生评测数据，只能用于本地验证。片段位于被 git 忽略的 `tmp/` 下，不得提交或外传。

## 构建语料

```powershell
python scripts/build_real_trace_corpus.py \
  --source-root F:\codrax\codrax\eval\fixtures\real_traces \
  --output tmp/android-real-text-traces-50
```

语料清单：

`tmp/android-real-text-traces-50/manifest.json`

## 探测格式

目录中还包含说明文件，因此直接探测目录会显示 51 个文件，其中 50 个支持、1 个说明文件不支持。该结果不代表 Trace 失败。

```powershell
python scripts/run_trace_vnext.py probe \
  tmp/android-real-text-traces-50 \
  --output tmp/android-real-text-traces-50-probe.json
```

## 无 Provider 完整运行

只传 Trace 文件，排除说明文件：

```powershell
$traceFiles = Get-ChildItem tmp/android-real-text-traces-50 -File |
  Where-Object { $_.Extension -in '.ftrace', '.systrace' } |
  ForEach-Object { $_.FullName }

python scripts/run_trace_vnext.py run @traceFiles \
  --workspace outputs/vnext-real-text-no-provider-50 \
  --workers 16 \
  --backend numpy
```

本次未传入 `--metrics`、`--config`、`--source-index` 或任何 Provider。

## 已暴露的真实问题

1. 每个时间片都可能在函数、IRQ、CPU idle 或 IO 配对的中间切开，因此质量状态为 `partial` 是切片边界事实，不是解析失败。
2. 首次执行的逐条质量告警仍偏多；运行本身成功，但日志需要进一步压缩为每文件摘要。
3. 当前验证证明了 PerfSage 能直接读取并分析真实文本 Trace；它还不能证明对 50 次独立设备采集、更多 Android 厂商格式和长时 Trace 都同样可靠。
4. 当前两份抓取带有 Harmony/Hitrace 扩展事件，同时包含 Android 应用进程。这覆盖了文本 ftrace 兼容性，但下一轮仍需补充 AOSP/Pixel 原生 atrace 或 Perfetto text 导出样本。

公开的 AOSP systrace 教程也提供了官方可下载示例，可在具备外网下载条件后加入独立来源回归集：

<https://source.android.com/docs/core/tests/debug/systrace>
