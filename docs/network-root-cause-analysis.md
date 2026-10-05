# 网络根因分析与证据接入

公共实现为 `src/perfsage/analysis/network.py`。普通丢帧和启动等待通过
`analysis.pipeline.analyze_observation` 调用；窗口中的连续区间，包括帧间和既有
窗口前序范围，通过 `interval_network_hypotheses` 调用同一个网络规则。
短帧集合不会因此进入单帧调度推断。没有新增配置文件。
网络现在作为补充解释追加，不能提升为第一条统计根因；窗口和启动也通过
公共 `analysis.explanations.investigate` 展示网络证据。详见
[确定性调查流程](deterministic-trace-investigations.md)。

## 已实现的判定

| 固定结论 | 必需证据 |
| --- | --- |
| DNS解析耗时 | 同步 DNS 调用的实测等待，或已关联请求的 DNS 阶段计时 |
| 网络连接建立耗时 | 明确的 TCP 调用实测等待，或已关联请求的连接阶段计时 |
| TLS握手耗时 | 明确的握手调用实测等待，或已关联请求的 TLS 阶段计时 |
| 网络响应等待 | 明确的网络接收调用实测等待，或发送结束至响应到达的已关联计时 |
| 网络响应接收耗时 | 已关联请求的响应到达至网络请求完成计时 |
| 网络响应处理耗时 | OpenHarmony HTTP 响应处理调用的实测 Running，或已关联的处理阶段计时 |
| 网络等待阻塞关键路径 | 已确认依赖和影响区间，但阶段计时不可用 |

默认最小影响时长为一毫秒；已有策略字典可传 `network_min_duration_ms`。
结论不含次数、请求标识和时长，这些内容保留在详情。
影响区间与分析窗口、依赖区间取交集；嵌套响应处理调用的已知调度区间取并集，
避免父子调用重复计时。只有预算而无精确调度区间时，不生成虚构的等待位置。
配对分析还要求相应的等待或执行状态存在正向增量。

同步函数白名单包括 `getaddrinfo`、`android_getaddrinfofornet`、
`InetAddress.getAllByName`、`Socket.connect`、`tcp_v4_connect/tcp_v6_connect`、
`SSL_connect/SSL_do_handshake`、`SocketInputStream.read/socketRead0`、
`tcp_recvmsg/SSL_read` 和 `HttpExec::BuildRequestCallback/RequestCallback`。
必须实际采到完整同步标记和完整调度覆盖。普通 `read/recv/poll/connect` 名称
可能来自本地 IPC，不据此归为网络问题。异步 `HttpRequest_` 标记的长生命周期
本身不能证明阻塞了 UI、启动或某个帧。

## 公共计时契约

可以在共享 Trace fact 的 `network_requests` 数组中接入已采集请求信息，
`query_snapshot` 会按线程、窗口投影依赖区间。此为事实接口，不是配置文件。
当前没有从普通 Trace 自动生成 Cronet Metrics 或 Harmony performanceTiming；
Trace 没有记录这些字段时，不会推测出 DNS、TLS 等阶段计时。
现有 Trace 中采到的同步网络函数仍可独立分析。

请求标识须在同一 Trace 内唯一。时间统一为 Trace 时间轴的纳秒；不能直接把
Cronet 的绝对日期值当作 Trace 时间戳，采集端需要完成时钟对齐。
`thread_id` 是同步调用所属线程；`waiting_thread_id` 是受影响的关键路径线程。
`await_result` 仅用于已有明确业务依赖的异步请求，不表示该线程一定处于 Sleep。

```json
{
  "network_requests": [{
    "request_id": "http-request-a",
    "thread_id": 123,
    "start_ns": 1000000000,
    "end_ns": 1100000000,
    "timing_kind": "harmony_cumulative_ms",
    "socket_reused": false,
    "redirect_count": 0,
    "timings": {
      "dnsTiming": 5,
      "tcpTiming": 15,
      "tlsTiming": 25,
      "firstSendTiming": 30,
      "firstReceiveTiming": 80,
      "totalFinishTiming": 100
    },
    "relationship": {
      "kind": "synchronous_call",
      "waiting_thread_id": 123,
      "intervals": [{"start_ns": 1030000000, "end_ns": 1080000000}]
    }
  }]
}
```

`harmony_cumulative_ms` 使用 OpenHarmony 5 HTTP API 的累计毫秒字段：
DNS 为请求开始至 dnsTiming；TCP 为 dnsTiming 至 tcpTiming；TLS 为 tcpTiming
至 tlsTiming；响应等待为 firstSendTiming 至 firstReceiveTiming；接收为
firstReceiveTiming 至 totalFinishTiming。可选 totalTiming 用于网络完成至应用
回调的处理阶段，此时 end_ns 也应覆盖回调完成。零连接/TLS 值代表阶段缺失，
复用连接不生成连接和握手阶段。

`cronet_timestamps_ns` 的 `timings` 使用已对齐的可空字段：
`dns_start_ns/dns_end_ns`、`connect_start_ns/connect_end_ns`、
`ssl_start_ns/ssl_end_ns`、`sending_end_ns/response_start_ns`、`request_end_ns`。
Cronet connect 包含 TLS，因此 TCP 阶段在 ssl_start_ns 结束，避免重复计算。
response_start 按该 API 的响应头接收语义处理，不归因为“服务器处理慢”。

`phase_intervals_ns` 使用 `phases` 数组，每项为
`{"mechanism":"network_dns","start_ns":1000000000,"end_ns":1005000000}`，
适用于采集端已经拆分好的阶段和重定向的各次尝试。
有重定向（redirect_count 或 Harmony redirectTiming 非零）而没有各次尝试区间时，
累计计时不拆分阶段，保留已关联的网络等待。
未知、负值、非有限数、越界或倒序计时会记录 `network_timing_invalid`。

OpenHarmony 源码中的 `taskid=..., dns:..., connect:..., tls:..., firstSend:...`
日志已经对部分阶段做差，**不能**直接作为 API 累计字段接入；应由采集端恢复
阶段区间后使用 `phase_intervals_ns`。也不把商业 HarmonyOS 5 的事件格式默认
视为与 OpenHarmony 5 源码完全一致。

## 报告与证据缺失

异步请求的阶段使用独立“网络请求”泳道；主线程只保留实际同步 B/E 调用栈。
红框只标记与根因影响区间相交的阶段或同步调用。缺少关联、依赖区间、阶段
计时、完整标记或调度覆盖时，保留机器原因码和中文说明；不会凭请求时长
输出网络根因，也不凭包量推断重传、网络拥塞或服务器问题。

## 公开依据

- [OpenHarmony 5 HTTP API：performanceTiming](https://raw.githubusercontent.com/openharmony/docs/OpenHarmony-5.0.0-Release/zh-cn/application-dev/reference/apis-network-kit/js-apis-http.md)
- [OpenHarmony 5 HttpExec：libcurl 计时、异步追踪与响应处理](https://github.com/openharmony/communication_netstack/blob/OpenHarmony-5.0.0-Release/frameworks/js/napi/http/http_exec/src/http_exec.cpp)
- [Android Cronet RequestFinishedInfo.Metrics](https://developer.android.com/develop/connectivity/cronet/reference/org/chromium/net/RequestFinishedInfo.Metrics)
- [AOSP DNS Resolver](https://source.android.com/docs/core/ota/modular-system/dns-resolver)
- [Perfetto Android network packets](https://perfetto.dev/docs/analysis/stdlib-docs#android.network_packets)

这些资料提供事件和计时语义；上述关键路径判定是 PerfSage 的证据规则，并非
官方公开的完整根因算法。合成测试覆盖普通帧、短帧窗口和启动；真实远端 Trace
仍需运行验证。
