# 生产环境 Trace 上传缓慢排查手册

适用：PerfSage / Codrax 的 Linux systemd + Nginx 部署。编写日期：2026-10-19。

本文提供排查步骤，尚未确认生产根因。2026-10-19 后续试修在普通 HTTP 上传中加入
1 MiB 小块合并；下文逐块扫描的描述对应试修前的实现，试修后容量扫描随实际
sink.write 调用发生，权限检查仍按 ASGI 消息发生。按编号执行并记录结果；有命令
缺失时跳过该项，不必为排查先升级系统。

刷新页面追踪与 .part 文件：普通直连上传的进度属于当前页面，没有服务端上传会话
可用于刷新后恢复追踪。刷新可能中断请求；没有数据集记录不等于服务端完全没收过
字节。每次上传只创建一个 .part，不是每个网络块一个文件。大量 .part 可能是活跃
上传/下载、进程异常退出或清理失败的残留；不能按数量断言 TaskGroup 泄漏，也不要
在未确认所有者及活跃状态时批量删除。1 MiB 合并不实现断点续传、历史残留回收或
刷新追踪；上线试修需按既有 update.py 部署流程等待任务结束并验证，只有查看文档
或运行只读采集脚本时才无需重新部署。

## 优先使用：一次采集现场

手工检查不容易对照时，先运行新增采集脚本。无需重新部署或重启服务；在生产项目根目录、上传正在卡住时执行：

```bash
python3 deploy/workbench-linux/diagnose_upload.py
```

如果浏览器实际访问地址与部署配置不同，在命令后附加实际地址，例如：

```bash
python3 deploy/workbench-linux/diagnose_upload.py --url http://192.168.1.100:8080
```

运行需要 Python 3.10+。默认无需 sudo；权限不足的采集项会标为 UNAVAILABLE，不当作故障。脚本不登录、不上传、不重启、不修改配置或业务数据，只在 `runtime/logs/upload-diagnostic-时间-PID.txt` 写一个权限为 600 的现场记录。通常几十秒内完成，个别系统调用若陷入不可中断 I/O，超时退出也可能延迟；不要同时反复启动多个采集。

脚本自动读取部署 Host，分别测两轮本机后端和部署入口，采集服务状态、监听队列、连接状态数量、累计网络计数、CPU/内存/磁盘、FD 和有限只读 SQL。所有服务器 HTTP 探测显式绕过代理；不能代替 Windows 浏览器路径测量。缺少 curl、sysstat、nstat 时保留其他采集结果；只读 SQL 由系统 Python 执行，不导入应用。

结束后把生成的 txt 文件检查后提供给排查者，并同时说明“当时上传人数、是否同项目、浏览器真实访问的 IP/端口”。报告含内部地址和有限进程信息，不要提交 Git。可在上传正常时另执行一次作对照。脚本只记录证据，不自动断言根因；health 正常也不能排除已登录接口的等待。正常请求内部阶段耗时、项目锁和线程池队列仍可能需要后续专项取证。

## 后续试修：单 HTTP 请求限速的并发分块

用户后续确认限速针对单 HTTP 请求。新版本对超过 8 MiB 的文件采用 4 MiB 分块，
最多四路并发；小文件继续原入口。并发请求可叠加单请求吞吐，不保证四倍实际提速，
也不规避按用户/IP/总带宽的限额。每服务最多接收 16 个分块请求，超出返回繁忙。

上线操作仍按 deploy/workbench-linux/README.md：等待活动任务结束、保留 runtime，
获取代码后在项目根目录执行 `python3 update.py`。没有本次代码之外的生产依赖变更，
测试依赖位于已忽略的 tmp，不能上传到生产替代正式环境。部署成功后刷新浏览器，
使前后端 release 一致。不要通过只更新 JS 来调用尚未部署的新接口。

验证步骤：

1. 选择超过 8 MiB 且没有命中内容复用的 Trace；Network 应出现 uploads/sessions、
   多个 chunks/{index} 请求及最后的 complete。已有相同文件可能直接复用，不产生分块。
2. 上传中应看到最多四路分块请求，比较完整文件有效字节/总时间，同时看其他接口响应。
   每块有请求开销及摘要，最终还要校验全文，不能只比较某一块的发送速度。
3. 成功后仍生成原有数据集和准备任务，Trace 内容和原 SHA-256 保持；同一 complete
   重试返回同一数据集/准备任务，不重复登记。
4. 上传期间刷新页面，随后在“数据接入 → 上传文件 → 查看未完成上传”查看已确认块。
   重新选择同一账号、项目下的原文件可补传缺块；不会自动恢复本地文件读取权限。
5. 不再上传时点击对应“取消并清理”，删除该会话临时文件并释放预留空间。它不会删除
   已发布数据集，也不删除旧普通入口留下的 .part。没有自动过期回收，遗留会话需要明确取消。

一个分块会话仍只有一个 .part 加容量预留记录，不按块产生新文件。断开的请求不确认
未接收完整的块；已确认块的回执保存在服务端。历史普通直连上传不自动转换为可恢复会话。

## 0. 当前现象与判断边界

- 上传进度曾停在 9%。
- `datasets?limit=20`、`codrax/slots` 约 15 秒后失败；slots 周期性出现新的失败请求。
- 浏览器显示 `canceled`，Timing 中 `Initial connection` 约 15 秒。
- 页面持续显示“更新暂停，等待服务恢复”；该文案是轮询失败的统一提示，不是服务离线检测结论。
- 当前一个 uploads 目录有 144 个文件；可能有多人同时上传。

已核对当前仓库代码：GET 请求默认 15 秒超时，前端会主动取消；因此 15 秒不能视为服务端成功处理所用时间。取消浏览器请求也不保证服务端已经停止处理。周期性红叉符合监控轮询反复失败，不等于服务重启。

“更新暂停”的实际触发链：页面先请求 `/api/workbench/v1/status`，成功后刷新 jobs、datasets、slots、version-datasets，必要时还读取选中任务详情或集群信息。轮询外层捕获到错误即显示此提示，并在本轮结束 30 秒后重试；正常前台轮询间隔是本轮结束后 4 秒。slots 自己捕获接口错误，因此 slots 单独红叉不必然触发全局“更新暂停”。超时、网络失败、HTTP 错误、响应格式异常等都可能进入失败路径，不等于已经确认服务正在重启。

页面持续显示此提示时，重点观察同一轮 `/status`、`jobs`、`datasets?limit=20`、`version-datasets` 和选中任务详情的状态及 Timing。`/health` 正常而上述登录接口失败并不矛盾：健康路由没有业务鉴权和数据库查询。先记录最先失败的接口以及页面同时出现的具体错误消息，不仅记录 slots 红叉。

Initial connection 指向连接建立阶段，应先验证客户端至入口的网络、代理和连接容量；仅凭这个现象不能断定数据库锁、线程池或者目录扫描就是根因。浏览器计时要与命令行及服务器本机测量交叉验证。

144 个文件本身不足以解释严重变慢。当前上传确实逐数据块遍历本项目 uploads 目录并读取文件属性，但不在这个容量检查中读取、解析所有 Trace 内容。慢共享盘和多人并发可能放大成本，需要测量。

## 1. 操作准备（必做）

只获取包含本文的代码文件不会要求重启服务。本轮不要执行 `update.py`、`start.py`、重启、清空 uploads、删除 `.part` 文件、修改数据库或提高服务并发。代码更新若还包含其他业务变更，按既有部署流程安排，不借本次排查直接覆盖运行代码。

以下标注“服务器”的命令，在生产 Linux 服务器的项目根目录执行。先进入实际项目目录，再确认：

```bash
pwd
test -f runtime/config/deployment.json && echo 'deployment config exists'
test -f runtime/data/service.sqlite && echo 'service database exists'
date -Is
git rev-parse --short HEAD
```

两个 exists 都没有输出时，先找到实际部署目录，不要初始化新的工作区。记录实际生产版本；它可能与本机排查时的版本不同。

在同一个 Bash 终端设置后续需要的变量，只读取部署地址字段，不打印私人模型配置：

```bash
TASK_PY="$PWD/runtime/venv/bin/python"
test -x "$TASK_PY" || TASK_PY=python3
PROD_HOST=$("$TASK_PY" -c 'import json; print(json.load(open("runtime/config/deployment.json"))["allowed_hosts"][0])')
PROD_ORIGIN=$("$TASK_PY" -c 'import json; print(json.load(open("runtime/config/deployment.json"))["allowed_origins"][0])')
SERVICE_PID=$(systemctl show perfsage -p MainPID --value)
printf 'host=%s\norigin=%s\npid=%s\n' "$PROD_HOST" "$PROD_ORIGIN" "$SERVICE_PID"
```

如果用户实际访问的是另一层 HTTPS 网关地址，下面客户端测试使用浏览器地址栏的真实 origin；PROD_ORIGIN 可能只代表内层部署地址。多入口配置应选择实际使用的一项。

可在服务器本地记录结果，但不要把真实 Trace、Cookie、令牌、私人配置或未经检查的运维日志提交 Git。反馈时只需第 11 节的结果摘要。

## 2. 浏览器检查（必做，不用命令）

1. 按 F12 打开 Network，取消请求过滤条件；确认网络模拟是 No throttling。
2. 选一个失败的 slots，记录完整接口路径、状态、Timing 各阶段，尤其 Queueing、Stalled、Initial connection、SSL、Waiting for server response。
3. 观察上传请求是否仍在发送，以及同一域名是否有很多长期 Pending 的请求。记录实际同时上传人数、每人文件数、是否同一项目。
4. 上传卡住时，另开一个标签访问“实际生产地址 + `/health`”。记录是否很快出现 JSON。注意：同一浏览器也共享部分连接和代理条件，此步不是独立网络测试。
5. 使用浏览器的 Guest / InPrivate 窗口访问 `/health` 对照；无需登录，不要在这个窗口重新上传。也可以用另一台机器对照。

判断：

| 现象 | 后续重点 |
| --- | --- |
| Initial connection 长 | 第 3、4、6 节：网络、代理、入口连接队列 |
| Queueing / Stalled 长 | 浏览器连接排队、同源长请求；结合 HTTP 协议版本判断 |
| Waiting for server response 长 | 第 5、7、8、9 节：服务资源、数据库及接口内部等待 |
| 只有一个浏览器慢，其他客户端正常 | 浏览器代理/PAC、扩展、客户端网络；需对照后才能归因 |

## 3. 客户端至生产入口（必做）

在你访问网页的 Windows 电脑打开 PowerShell。下面只需将第一行改成浏览器实际访问地址，例如 `http://192.168.1.100:8080`，不要加登录路径：

```powershell
$ProdUrl = 'http://替换为真实生产地址'
curl.exe --max-time 20 -sS -o NUL -w 'HTTP=%{http_code} DNS=%{time_namelookup}s TCP=%{time_connect}s TLS=%{time_appconnect}s first=%{time_starttransfer}s total=%{time_total}s\n' "$ProdUrl/health"
```

间隔几秒手动重复三次，分别记录上传期间和空闲期间的结果。

- TCP 是从请求开始到连接建立的累计时间，不是单独 TCP 阶段时长；可减去 DNS 作近似比较。
- TLS 是累计时间，只有 HTTPS 有意义；HTTP 显示 0 正常。
- 返回 200 且内容为健康 JSON，才是正确服务；400 通常要先核对 Host，301/302 应检查跳转目标。本命令不自动跟随跳转。
- TCP 慢：客户端到入口路径或入口监听拥塞更可疑。TCP 快但 first 很慢：等待响应更可疑。
- curl 超时后部分计时可能为 0，不把 0 解读为该阶段正常完成。

若公司有显式代理/VPN，记录浏览器是否使用；curl 和浏览器不一定使用相同代理。经网络管理允许直连时，可在同一命令中增加 `--noproxy '*'` 再对照。直连失败不自动等于服务器故障，某些网络本来必须通过代理。

## 4. 服务器本机分层对照（必做）

### 4.1 直接访问 Python 后端

```bash
curl --noproxy '*' --max-time 20 -sS -o /dev/null \
  -H "Host: $PROD_HOST" \
  -w 'backend HTTP=%{http_code} TCP=%{time_connect}s first=%{time_starttransfer}s total=%{time_total}s\n' \
  http://127.0.0.1:8765/health
```

`/health` 不进行账号鉴权或业务数据库查询，但它是同步路由，也会使用服务共享线程池。它慢并不能直接区分线程池、事件循环、CPU 或磁盘的间接影响。

### 4.2 通过部署入口访问

```bash
curl --noproxy '*' --max-time 20 -sS -o /dev/null \
  -w 'entry HTTP=%{http_code} TCP=%{time_connect}s first=%{time_starttransfer}s total=%{time_total}s\n' \
  "$PROD_ORIGIN/health"
```

该命令测试的是部署配置中的入口；如果公网网关不同，它不代表已测试最外层网关。服务器无法回访自身外部入口也可能是路由策略，结合客户端结果判断。

| 对照结果 | 优先方向 |
| --- | --- |
| 后端快、服务器入口快、客户端慢 | 客户端网络、VPN/代理、外层网关或防火墙 |
| 后端快、服务器入口慢 | Nginx、入口网络或连接资源 |
| 后端也慢 | 服务线程池/事件循环、CPU/内存压力，或后端监听队列 |
| 各层 health 快，登录后的 datasets/slots 慢 | 鉴权与数据库、接口内部 I/O；health 不能证明这些正常 |

## 5. 服务状态及错误日志（必做）

```bash
systemctl status perfsage nginx --no-pager -l
systemctl show perfsage -p MainPID -p NRestarts -p TasksCurrent -p TasksMax -p LimitNOFILE
tail -n 150 runtime/logs/service.log
tail -n 150 runtime/logs/nginx-error.log
journalctl -u perfsage -u nginx --since '-20 min' --no-pager -n 150
journalctl -k --since '-20 min' --no-pager -n 100
```

没有 journal 读取权限时使用 sudo 读取对应项。仓库 systemd 模板把服务标准输出写入 service.log，journal 不一定有完整应用异常。

关注关键字：

| 关键字/现象 | 含义及限制 |
| --- | --- |
| `database is locked`、SQLite `OperationalError` | 支持数据库锁/存储方向；当前连接等待上限是 10 秒，不能与前端 15 秒混为一谈 |
| `too many open files` | 文件描述符不足，继续第 6 节 |
| `worker_connections are not enough` | Nginx 连接容量不足；还要统计实际连接 |
| `upstream timed out` | Nginx 等后端超时，不直接说明后端为什么慢 |
| `Connection refused` | 后端未监听、重启窗口或地址错误 |
| `No space left`、只读文件系统、I/O error | 存储故障或容量问题 |
| OOM、killed process、swap 活跃 | 内存压力，继续第 7 节 |
| upload_stream interrupted | 查看 received_bytes 和错误类型；客户端断开也会产生，不能一概认定磁盘故障 |

无报错不能排除等待。不要先重启清除现场，也不要将整份可能含私人信息的日志公开。

## 6. 入口配置、连接队列和文件描述符（Initial connection 慢时重点执行）

### 6.1 核对 Nginx 实际配置

```bash
sudo nginx -t
sudo nginx -T 2>&1 | less
```

在 less 中搜索实际生产端口和对应 server/location，按 q 退出。只在服务器查看完整配置，不直接公开整个输出。确认不是另一个默认站点在处理请求。

仓库模板的关键设置如下：

```nginx
proxy_pass http://127.0.0.1:8765;
proxy_http_version 1.1;
proxy_request_buffering off;
proxy_buffering off;
```

`proxy_request_buffering` 控制请求体缓冲，`proxy_buffering` 控制响应缓冲。请求缓冲开启可能增加临时文件 I/O。HTTP/1.1 及分块请求也影响实际流式行为；不能只看某一行 off。还需核对外层负载均衡、WAF 或反向代理是否有请求缓冲、连接数或速率限制。

查看 `worker_processes`、`worker_connections`、`worker_rlimit_nofile`，以及可能存在的 `limit_conn` / `limit_req` 和继承关系。连接数预算也包含到后端的连接，不能简单等同于用户数。先记录，不直接调大。

### 6.2 查看连接状态及监听队列

```bash
sudo ss -lntp
ss -s
sudo ss -tanp | less
```

在上传复现时执行。重点找生产入口端口和 8765，观察 LISTEN 队列、SYN-RECV、ESTAB、CLOSE-WAIT 状态和大量重复连接。LISTEN 的 Recv-Q 若持续积压，才支持接收连接不及时；一次快照不足以认定耗尽。TIME-WAIT 多本身也不证明异常。

若系统有 nstat，上传前后分别执行并比较计数的增量：

```bash
nstat -az TcpExtListenOverflows TcpExtListenDrops TcpRetransSegs
ip -s link
```

累计值不代表本次故障；需结合时间和增量。丢包/重传可能来自任一链路位置。

### 6.3 查看描述符占用

```bash
SERVICE_PID=$(systemctl show perfsage -p MainPID --value)
printf 'service pid=%s\n' "$SERVICE_PID"
sudo ls "/proc/$SERVICE_PID/fd" | wc -l
sudo cat "/proc/$SERVICE_PID/limits"
ps -C nginx -o pid,ppid,comm
```

MainPID 为 0 时不要继续查该 PID，回第 5 节。Nginx worker 也要单独检查：把上面 `/proc/数字/fd` 和 `/proc/数字/limits` 中的数字换成某个 worker PID，比较占用与上限。仅查看主 Python 进程不能排除 Nginx 耗尽。

## 7. CPU、内存和磁盘压力（必做）

建议开另一个 SSH 窗口，在一次上传复现期间执行；有限采样，不会持续运行：

```bash
uptime
free -h
vmstat 1 10
iostat -xz 1 10
SERVICE_PID=$(systemctl show perfsage -p MainPID --value)
pidstat -dru -p "$SERVICE_PID" 1 10
df -h runtime/data runtime/nginx-tmp
df -i runtime/data runtime/nginx-tmp
```

`iostat` / `pidstat` 来自 sysstat，没有安装时跳过并记录，不把缺命令视为服务故障。目录不存在时确认实际 Nginx client_body_temp_path。vmstat/iostat 首行通常是开机以来的汇总，重点看后续采样。

- CPU、运行队列持续高：分析任务争用、服务计算或系统限额方向。
- `si/so` 持续变化：交换活动；free 中 available 小更需关注，不能只看 free 列。
- 磁盘 await、队列及吞吐同步异常：存储方向。多队列盘和虚拟盘不能只凭 `%util=100` 判断饱和。
- 空间或 inode 耗尽：先按已有数据保留策略处理，不在本手册中删除 Trace。
- 进程状态 D、磁盘延迟高：支持 I/O 等待。单次采样只能提供线索。

主进程 pidstat 不包含所有分析子进程，可在 top 中查看整个机器和相关子进程；不要仅因主进程 CPU 低就排除分析任务占满资源。

## 8. 文件系统、144 个文件和容量检查（重点分支）

先确认真实存储类型与边界：

```bash
findmnt -T runtime/data
findmnt -T runtime/data/service.sqlite
findmnt -T runtime/nginx-tmp
```

uploads 位于 `runtime/data/projects/<项目ID>/uploads`。如目录是独立挂载或符号链接，必须再对实际 uploads 路径运行 findmnt，不能只看父目录。记录本地 ext4/xfs、网络 NFS/CIFS、overlay 或其他文件系统。

当前普通 HTTP 上传每块都会执行鉴权、容量锁、uploads 遍历及 stat、容量查询、文件 write/flush、增量 SHA-256。flush 不是每块 fsync，不应把它描述为每块强制持久化。最终收尾还有登记和准备任务入队。

容量锁按项目设置：同项目上传会竞争这把锁；不同项目不竞争同一把项目锁，但共享磁盘、数据库、服务线程池和入口连接。144 个文件的单次扫描通常不大，成本要看每次延迟、块数和并发数。

如果需要测量纯属性访问，在同一个 Bash 终端将第一行改成你已经确认的 uploads 路径；该测量不读取 Trace 正文，只扫描 3 次：

```bash
UPLOAD_DIR='runtime/data/projects/替换为真实项目ID/uploads'
"$TASK_PY" - "$UPLOAD_DIR" <<'PY'
import os
import sys
import time
from pathlib import Path
path = Path(sys.argv[1])
if not path.is_dir():
    raise SystemExit('uploads directory does not exist; check the path')
for index in range(3):
    started = time.perf_counter()
    count = vanished = 0
    with os.scandir(path) as entries:
        for entry in entries:
            try:
                entry.stat()
                count += 1
            except FileNotFoundError:
                vanished += 1
    print(f'scan={index + 1} files={count} vanished={vanished} elapsed_ms={(time.perf_counter()-started)*1000:.3f}')
PY
```

这是属性扫描近似测量，不是 UploadSink 全路径 benchmark；没有包含容量 SQL、预留文件读取、项目锁、写盘和鉴权。操作系统缓存也会影响结果。扫描快只降低目录属性查询的嫌疑，不能证明上传路径无问题。扫描很慢则支持存储方向。

数据库若放在网络文件系统，必须进一步核对 SQLite WAL 所需的共享内存及锁语义支持；先记录现状，不在运行中迁移数据库或切换 journal_mode。

## 9. 数据库与共享服务等待（health 正常但业务接口慢时重点执行）

当前 datasets、slots 和上传都需要访问服务数据库。slots 还会读取任务状态、有限的进度文件及检查进程状态；因此 slots 单独慢时应调查这些观察开销，不能认定它只是简单内存查询。

以下只读打开已有数据库，不初始化、迁移、写库或执行 checkpoint，测量连接及几条轻量查询：

```bash
"$TASK_PY" - <<'PY'
import sqlite3
import time
from contextlib import closing
from pathlib import Path
path = Path('runtime/data/service.sqlite').resolve(strict=True)
started = time.perf_counter()
try:
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
        print(f'connect_ms={(time.perf_counter()-started)*1000:.3f}')
        for label, sql in [
            ('journal_mode', 'PRAGMA journal_mode'),
            ('latest_dataset', 'SELECT id,status FROM datasets ORDER BY created DESC,id DESC LIMIT 1'),
            ('latest_job', 'SELECT kind,status FROM jobs ORDER BY created DESC,id DESC LIMIT 1'),
        ]:
            before = time.perf_counter()
            rows = db.execute(sql).fetchall()
            print(f'{label} ms={(time.perf_counter()-before)*1000:.3f} rows={rows}')
except sqlite3.Error as exc:
    print(f'sqlite_error={type(exc).__name__}: {exc}')
PY
```

只读 SQL 快不证明完整鉴权、列表投影或写事务快；没有执行写入测试，因此也不能排除写锁竞争。需要进一步取证时再增加按请求关联的耗时统计，不在生产先反复跑全表 COUNT、完整性扫描或大查询。

服务共享线程池拥塞、同步 I/O 阻塞事件循环，都可能让多个接口一起慢；仅凭多个 15 秒超时无法区分。当前普通上传的逐块写入已放在线程池中，不能未经测量就声称它在事件循环里直接写整个文件。初始鉴权、收尾等位置仍应纳入后续耗时调查。

## 10. 单人 / 多人对照（与使用者协调后执行）

不强行取消他人任务，不主动增加多人压力。等现有上传自然完成，记录下面几种条件下的已有正常业务上传；如果不能安排某一条件，写“未测”。

| 场景 | 文件大小 | 总时间/实际发送时间 | datasets/slots 是否超时 | health 耗时 | 当时分析任务数 |
| --- | --- | --- | --- | --- | --- |
| 空闲，单人上传 | | | | | |
| 有分析任务，单人上传 | | | | | |
| 多人在同一项目上传 | | | | | |
| 多人在不同项目上传 | | | | | |

尽量选大小相近的不同文件。相同文件可能命中 `/uploads/reuse`，绕过真实上传，不能与未命中的发送速度直接比较。前端还有完整 SHA-256 检查阶段，要单独计时；复用命中时服务端也可能读取已有文件内容验证摘要，这与容量扫描只读属性是两件事。

上传进度只表示浏览器侧发送进展，不保证同样数量的字节已在后端持久化。只记录总耗时也不能区分前端摘要、复用检查、传输和后台 prepare。

如果只在同项目并发时明显恶化，容量锁/项目目录路径更可疑；不同项目并发也恶化，更支持共享磁盘、数据库、线程池或入口资源方向。对照只能缩小范围，不单独证明因果。

## 11. 反馈模板与停止条件

完成第 1～7 节后先整理结果；有明显方向再执行第 8～10 节。不必一次把所有命令执行完。

```text
时间（含时区）：
生产 Git 版本：
生产 HTTP/HTTPS、是否有外层网关/VPN/代理：
同时上传人数、是否同项目、分析任务数：
文件大小；前端摘要/复用/上传/准备分别耗时：
浏览器 slots：canceled？主要 Timing 阶段？
客户端 health：HTTP / DNS / TCP / TLS / first / total：
服务器入口 health：HTTP / TCP / first / total：
服务器后端 health：HTTP / TCP / first / total：
服务是否重启、连接队列是否持续积压：
错误日志关键字及发生时间：
CPU / swap / 磁盘 await 和队列：
FD 占用 / 上限：
uploads 与数据库文件系统类型：
uploads 文件数、3 次属性扫描耗时（如已执行）：
只读 SQL 测量（如已执行）：
单人/多人对照结果（如已执行）：
缺失工具或无法执行的步骤：
```

出现磁盘 I/O error、OOM、空间不足或服务持续不可用时，先停止新增排查压力并交给负责生产环境的人员处理。不要为了继续测试删除原始 Trace、重置账号库或改动冻结分析输出。

## 12. 证据确认后的修复方向（本手册不自动执行）

| 已取得的证据 | 对应方向 |
| --- | --- |
| 入口连接队列/FD 确认耗尽 | 核对连接生命周期及容量，再制定 Nginx、系统或网关调整；先验证并发与内存预算 |
| 仅某客户端或 VPN 路径慢 | 网络团队检查该路径、代理策略、丢包及重传 |
| 项目容量锁/扫描耗时占主要部分 | 在保持容量准入、并发发布及异常清理语义下减少逐块重复工作；需要代码修改和并发行为验证 |
| 网络存储属性/写入延迟高 | 评估本地落盘及受控存储迁移，明确空间、权限、恢复和原始数据保留方案 |
| 数据库竞争有证据 | 定位具体事务与等待，缩短事务及减少重复查询；不直接增大 SQLite 超时掩盖问题 |
| 共享线程池或事件循环堵塞有耗时证据 | 按接入/运行编排职责修复慢操作和资源隔离；不能只增加 worker 或复制业务规则 |
| 仅 slots 内部观察慢 | 定位进程扫描及进度文件访问，按接口预算收敛，不将监控失败冒充分析失败 |

当前模板关闭访问日志，没有正常请求逐阶段耗时。若以上证据仍不足，下一步应设计有限的请求耗时日志/指标：请求身份、路由、状态、字节数和各阶段耗时；不记录 Cookie、正文或私人配置。Nginx 的请求总耗时、上游耗时在流式上传时都可能包含接收数据的等待，不能直接相减就称为纯业务耗时。

修改 Nginx 日志或限额属于另一次配置变更，应先保留原配置、验证配置、明确日志权限/轮转及回退方法。本轮不需要先修改配置，也不把延长前端 15 秒超时当成修复。

## 实现依据及参考

- `src/perfsage/workbench/web/app.js`：GET 超时、附件摘要及上传/复用流程。
- `src/perfsage/workbench/app.py`：上传入口、health、datasets、slots 与线程池调用。
- `src/perfsage/workbench/inputs.py`：UploadSink、容量锁、目录属性扫描及写入。
- `src/perfsage/workbench/storage.py`：SQLite 连接与事务设置。
- `src/perfsage/workbench/codrax_status.py`：slots 的状态及进程观察。
- `deploy/workbench-linux/nginx.conf.in` 与 `perfsage.service`：部署模板及日志位置；生产以实际加载配置为准。
- [Nginx 请求体缓冲官方说明](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_request_buffering)。
- [Nginx 请求日志与计时变量官方说明](https://nginx.org/en/docs/http/ngx_http_log_module.html#log_format)。
- [curl 参数及计时变量官方说明](https://curl.se/docs/manpage.html)。
- [SQLite WAL 与网络文件系统限制](https://sqlite.org/wal.html)。
