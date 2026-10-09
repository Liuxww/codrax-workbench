# Linux 公司内网 HTTP 门户

## 推荐：项目内独立控制台（root / 普通账号均可）

在完整源码项目根目录执行；不安装 Nginx/systemd，不创建 `/etc` 下的应用 runtime。

```bash
python3 start.py
python3 update.py
python3 stop.py
```

首次 `start.py` 提示服务器 IPv4、端口（默认8765）和初始账号，之后无需重复填写。
公司 IP 不属于私网段时首次执行 `python3 start.py --allow-company-ip`。
浏览器输入启动成功后打印的 `http://服务器IP:端口`；不会自动打开防火墙。
需要 Linux、Python3.10+及 venv 支持；首次安装第三方依赖需要网络或 `--wheelhouse` 离线轮子目录。

`runtime/config/deployment.json` 保存部署及工具配置，`runtime/config/console.json` 保存所用项目内路径；
`runtime/data` 为账号、任务与数据，`runtime/venv` 为依赖，`runtime/logs/service.log` 为日志，
`runtime/service-process.json` 为进程身份，`runtime/backups` 为更新备份。
已存在 `runtime/user-mode/service` 时自动复用原数据和对应环境、配置；同时有两份数据库时不猜测。

替换源码压缩包时保留整个 `runtime`，不清空项目目录；之后执行 `python3 update.py`。
更新有运行/排队任务就拒绝停服；正常更新先停止、完整备份数据和部署配置，再检查依赖、启动及健康检查。
失败保留数据、备份和日志，不自动恢复旧源码或强杀进程。首次从旧 systemd 切换建议直接执行 `python3 update.py`，
它仅在实际进程命令证明属于当前项目环境和工作区时停止并 disable 原服务；不删除原 unit、不重写 `/etc`。
旧代理地址80自动备份配置并切换直接端口8765；私人配置及 Codrax 字段不改动。
旧服务不属于当前项目则保持不动；端口占用时明确报错，不按服务名称猜测接管。
启动后保持使用同一 Linux 账号；root 启动的后台分析与 Codrax 也以 root 身份运行，不迁移其他账号的私人配置。
本模式不承诺机器重启后自动启动；重启后执行 `python3 start.py`。

以下为保留的旧部署/迁移文档，只有继续维护旧部署时使用 `deploy/workbench-linux/` 内的脚本，
不要与项目根目录的新入口混用。

日常更新、启动、停止及日志命令见 [控制台常用命令](../../docs/workbench-common-commands.md)，可直接复制执行。

## 当前入口：直接源码运行（2026-10-09）

root/systemd 日常更新只需在原项目根目录执行 `python3 deploy/workbench-linux/update.py`（部署ZIP顶层为 `python3 update.py`）。当前服务若是项目 runtime 配置的相同副本而非链接，脚本自动核对 ExecStart、workspace、deployment 与活动任务，保留原服务文件到 runtime/build/registration-backups 后修复登记，再走原备份/更新/健康检查流程；已经登记的服务不重复修复。配置不同、其他项目或旧 /opt /var 布局不自动接管，需保留原项目路径或明确迁移。不要把 start_user 与 root/systemd 更新混用。

控制台和后台分析使用固定虚拟环境的 Python，通过项目绝对 `src` 路径运行源码。不再构建或安装 PerfSage wheel；虚拟环境只安装 `pyproject.toml` 声明的基础和 workbench 第三方依赖，首次切换或依赖列表变化时安装，其他代码更新不调用 pip。保留账号、配置、历史数据、任务检查、备份及 systemd 健康检查。

普通账号首次或手动停止后，使用 `start_user.py --server-ip ... --data-dir ... --background`；已有后台服务的一键升级使用相同参数加 `--update`。Codrax 路径由普通账号数据目录的 deployment.json 或 systemd 的 runtime/config/deployment.json 中 codrax 字段提供，不传 --codrax 或固定 cwd。systemd 初次使用 `start.py`，已有项目部署使用 `update.py`，它会保留服务参数并将 ExecStart 切换到源码入口。旧 `/etc`、`/opt`、`/var` 布局仍需显式执行 migrate.py；无法确认属于当前项目的服务不自动改链接。

源码目录必须保留 `pyproject.toml`、`src`、`templates`、`static`。新部署 ZIP 包含这些文件，顶层部署脚本无需嵌套目录。日常命令以链接文档为准；不要用安装包命令更新源码部署。

登录页提供“注册账号”入口，用户填写用户名、密码和确认密码，注册成功后登录即可共享访问任务、数据与报告，不增加角色或成员授权。首次服务部署仍需 init 创建初始操作账号；注册接口不替代首次初始化。重复用户名拒绝，注册使用精确 Origin 检查和独立于登录的频率限制，密码沿用 Argon2 哈希，不写入审计或返回值。

数据接入推荐 ZIP 上传，可包含一个或多个 Trace（支持子目录），选择“Trace”类型后后台流式提取支持的文件并保留原文件名，再走既有输入准备与分析流程。原ZIP保留供下载，原包和提取文件均计容量；上传单文件、包内单文件及项目总容量限制继续生效，压缩不能绕过限制。目标和基线分别选择侧别上传，窗口表和指标单独按其类型上传；其他非Trace附件忽略，嵌套ZIP不展开，RAR/7z/加密及特殊文件不支持。路径逃逸、重复路径、CRC损坏、文件数量/解压容量超限拒绝，取消清理未发布的提取目录；重试不会重复登记同一包成员。共享目录ZIP仍沿用单Trace容器规则，不改变普通引擎或冻结分析基线。

## 项目内统一管理（当前布局）

项目根目录下 runtime/config 保存 deployment.json、model.env、systemd/Nginx 配置；runtime/data 保存 Trace、任务、数据库、历史报告和执行缓存；runtime/venv 保存安装环境；runtime/tools 保存登记的工具；runtime/logs 保存服务和代理错误日志；runtime/backups 保存备份；runtime/build 保存构建、pip 缓存和更新日志；runtime/data/tmp 与 runtime/nginx-tmp 保存临时文件。runtime 已加入 Git 忽略。项目位置应固定，服务账号和 Nginx 须能穿过项目父目录访问所需文件；放在某个用户的不可访问私有目录时不自动扩大权限。

systemd 与 Nginx 的系统目录仅登记链接到项目内配置，不在 /etc/perfsage、/opt/perfsage 或 /var/lib/perfsage 新建应用文件。OS 自身的系统服务文件与系统日志不由项目搬迁。第三方 Codrax/provider 私人配置不擅自读取或迁移，需运维配置为项目内明确路径；外部工具未必遵守 TMPDIR/HOME，现场核对。

已有旧布局，先等待所有任务完成，在下载并解压后的源码项目根目录执行一次：

```bash
sudo python3 deploy/workbench-linux/migrate.py
```

迁移构建新环境、停服务、在 runtime/backups 完整备份、通过既有 restore 接口恢复至 runtime/data，保留实际部署配置并复制登记的默认 Codrax 可执行文件到 runtime/tools，再把系统入口改为项目内配置的链接。不会删除旧 /etc、/opt、/var 文件，供回退核对后由运维清理；不会重建账号或清空历史。恢复会清除旧登录会话、撤销目录来源登记；旧绝对路径检查点需单独复查，不承诺迁移后自动续查。已有自定义 profile、provider 参数文件或 systemd drop-in 仍需核对外部路径。旧备份接口上限8GiB/100000文件，超过会停止迁移并保留旧库，不能把部分备份当成功。失败保留 runtime 和旧目录，停服后失败不自动重启；不要删除数据重试。离线可加 --wheelhouse，Nginx include位置不同可加 --nginx-conf-dir。

迁移后配置统一编辑 runtime/config/deployment.json，更新源码只用 update.py；首次新部署用 start.py。不要移动整个项目目录或用解压工具的“清空目标目录”选项更新，否则绝对服务路径和安装环境会失效。

## 普通账号后台部署（个人 Codrax 使用此方式）

在自己的 Linux 账号下执行，不加 sudo，不要求Nginx、系统账号或系统级systemd：

```bash
python3 deploy/workbench-linux/start_user.py \
  --server-ip 7.12.34.56 --allow-company-ip \
  --data-dir ./runtime/user-mode \
  --background
```

需要Python3.10+（含venv/pip）及可用依赖源；离线可加 --wheelhouse。脚本创建用户目录内venv、安装第三方依赖并直接运行源码，首次交互初始化登录账号；以当前UID和原HOME/环境调用Codrax，不复制其二进制、不读取私人配置。执行工作目录由实际 Trace 决定，不配置固定 cwd。默认监听指定IP的8765端口（可用 --port 修改），浏览器访问 http://实际IP:8765；访问IP须已分配到服务器，网络入口由运维允许。仍有登录、CSRF及精确Host/Origin校验，不接受0.0.0.0通配监听，7.x需要显式公司地址选项。

service工作区、venv、tmp、deployment-runs和配置均在 --data-dir 下，源码始终来自项目src。TMPDIR/TMP/TEMP传递给服务及其子进程，但不能保证外部工具遵守这些变量。启动按依赖指纹更新第三方依赖，不覆盖现有账号/配置/已登记槽位；更换IP须明确检查配置。--background在首次交互初始化完成后分离会话并重定向日志，关闭普通终端/SSH不会向该进程发送会话挂断信号。该方式不提供机器重启或崩溃自动拉起；服务器若配置了注销时清理所有用户进程，仍须运维允许后台进程或配置用户级systemd留驻。

查看日志与请求停止：

```bash
tail -f ./runtime/user-mode/service.log
python3 deploy/workbench-linux/start_user.py --data-dir ./runtime/user-mode --stop
```

停止先核对Linux进程启动身份与命令工作区，再发送SIGTERM让服务按原取消/关闭流程退出，不直接杀进程组；请求发出不等于已经退出，须检查日志。PID复用或工作区不匹配时拒绝发送信号。真实Linux进程、SSH退出及公司Codrax配置需现场验收。同步包含源码的新部署包后使用模块入口，无需重装PerfSage wheel。部署ZIP顶层命令改为 python3 start_user.py，其余参数相同。

## 一条命令安装并启动

在 Git 仓库根目录执行（IP 换成实际值，Codrax 在部署配置中填写）：

```bash
sudo python3 deploy/workbench-linux/start.py --server-ip 7.12.34.56 --allow-company-ip
```

服务器需已有 Python 3.10+（含venv/pip）、Nginx、systemd和sudo。脚本生成IP配置、调用源码install.sh安装第三方依赖、登记Codrax、交互初始化登录账号、检查Nginx并启动服务；不构建或安装PerfSage wheel，不需要模型API。首次仍会提示输入登录账号和两次密码。Codrax本身依赖及运行配置须已准备，--help成功不代表模型调查已经有效。

已完整安装时使用同一命令直接启动，不重新初始化，不修改已保存IP或Codrax配置。安装残缺、IP不同或既有Nginx配置不同会停下，不能通过删除历史数据来处理。首次切换旧运行入口时执行 update.py；端口可加 --public-port 8080，离线依赖可加 --wheelhouse /path/to/wheels。Nginx包含目录不同可加 --nginx-conf-dir /实际目录。部署ZIP顶层命令改为 sudo python3 start.py，其余参数相同。

启动脚本不复制或执行Codrax二进制，服务按现有部署配置登记实例；需要升级执行器时，先停分析再按运维流程明确更新。未实际连接公司Linux服务器，下面的模拟验证不能替代现场部署验收。

这是可交给运维执行的部署包；没有连接服务器、开放网卡或配置防火墙。服务器 IP 在部署时填写，不需要域名或证书。首次部署使用固定目录：程序 `./runtime/venv`，数据 `./runtime/data`，配置 `./runtime/config`，服务账号 `perfsage`。全部运行文件位于项目 runtime 下，虚拟环境与数据仍分开目录。

浏览器 → `http://服务器IP[:端口]` 的 Nginx → 服务器 `127.0.0.1:8765` 的 PerfSage → 后台分析进程。所有登录用户共享项目、任务、报告和已登记原始 Trace；账号用于操作人审计。仅开放代理的入口端口，后台8765不需要开放。HTTP传输不加密，这是用户当前选择；后续HTTPS改造须另行确认。

## 前提和部署文件

运维在目标服务器准备 Python 3.10+（含venv/pip）、Nginx、systemd、可用磁盘和网络入口。当前开发验证是Windows，Linux发行版、现代Python/依赖、真实进程树与服务生命周期需在目标机器验收，不能把本包视为生产已验证。纯Python分析是默认路径；不包含Linux编译的原生库，不移植Windows DLL。不要复制Windows虚拟环境到Linux。

目录中的 render.py 只生成文件；install.sh 为首次安装，不启动服务、不改防火墙，不覆盖已有安装。perfsage.service使用systemd混合停止：先让主进程完成任务取消/清理，45秒后才清理剩余进程。配置与Nginx均精确限定部署IP/端口和Origin，固定IP变化时重新生成并审查配置。默认HTTP仅接受RFC1918私网IPv4（10/8、172.16/12、192.168/16）；公司内部使用其他IPv4（例如7.x）时，运维显式使用 --allow-company-ip，服务仍只接受指定的准确Host/Origin，不接受域名或通配符，不更改后台监听和防火墙。

## 1. 传送并生成配置

上传部署zip到Linux并解压。包中包括当前 `perfsage-0.1.0-py3-none-any.whl`，以及本目录文件。以下 `<服务器IP>` 必须替换为实际值，命令在解压目录执行：

```bash
sha256sum -c SHA256SUMS
python3 render.py --server-ip <服务器IP> --output ./generated
# 需要8080入口时加 --public-port 8080，浏览器地址将带 :8080。
# 公司内部使用7.x等非RFC1918地址时（替换示例为实际IP）：
# python3 render.py --server-ip 7.12.34.56 --allow-company-ip --output ./generated-company
```

generated 已存在会拒绝覆盖，以防丢失运维修改。确认 deployment.json、perfsage.conf、perfsage.service。代理和程序单文件上限均1GiB，项目输入总容量默认2GiB；按需要修改deployment.json.max_project_bytes，不修改根因规则、分析预算或缓存版本。

--allow-company-ip 将 allow_company_http=true 写入配置，并保留 allow_intranet_http=true。后台和验收脚本同步支持这一显式选择；回环、链路本地、多播、保留地址、0/8、IPv6和无效IPv4仍拒绝。是否用于公司内部由运维确认，程序不依据7.x地址自行判断网络隔离。同步代码部署时必须重建并安装当前 wheel，不能只替换 render.py；旧后台不识别该配置字段。已有部署按升级流程更新，再合入实际地址配置，不覆盖旧配置或数据。

## 2. 安装，初始化登录账号

```bash
sudo bash install.sh "$PWD" ./generated
# 隔离网络时附加匹配Linux架构/Python版本的依赖wheel目录：
# sudo bash install.sh "$PWD" ./generated /path/to/wheelhouse
sudo -u perfsage env PYTHONPATH="$PWD/src" ./runtime/venv/bin/python -m perfsage.workbench.cli --workspace ./runtime/data init
```

init在终端交互输入账号和两次密码，不回显，不设默认密码。公司私有pip镜像通过运维环境配置；本包包含PerfSage源码，不包括所有Linux第三方依赖。不直接运行旧setup_linux.sh替代本流程。安装中断可能留下venv，install.sh会明确拒绝重复覆盖；运维检查失败阶段并按安装步骤修复，不能删除已有数据。

大体积 text-ftrace 建议启用原生紧凑索引，避免完整 Python 事件对象展开。源码包包含 native 目录的 C++ 源码，但不包含平台二进制；运维准备本机 C++17 编译器后，在服务停止时执行：

```bash
sudo env PYTHONPATH="$PWD/src" ./runtime/venv/bin/python -m perfsage.vnext.build_native --compiler /usr/bin/g++
sudo -u perfsage env PYTHONPATH="$PWD/src" ./runtime/venv/bin/python -c 'from perfsage.native_library import discover_native_library; print(discover_native_library())'
```

默认编译到安装包旁，第二条命令应返回库路径；没有原生库时会回退纯 Python，上传成功并不保证解析能在当前内存预算内完成。升级后应重建原生库，禁止复制 Windows DLL 到 Linux。实际 Linux 编译、数值对照与大 Trace 峰值仍须在目标环境验收。不要仅为避免失败而取消资源限制或把未完成分析视为正常。

Nginx各发行版的http配置include位置不同。运维确认后将项目内配置登记为链接，例如 `sudo ln -s "$PWD/runtime/config/perfsage.nginx.conf" /etc/nginx/conf.d/perfsage.conf`；已有同名文件时先核对，不覆盖已有站点。root检查配置并启动：

```bash
sudo nginx -t
sudo systemctl enable --now perfsage.service
sudo systemctl reload nginx    # Nginx未运行时先由运维启动它
sudo systemctl status perfsage.service --no-pager
sudo journalctl -u perfsage.service -n 50 --no-pager
```

由公司网络运维允许用户网段访问代理入口80/选定端口，本包不执行防火墙命令。部署完成后从另一台电脑打开 `http://<服务器IP>`，不再使用用户电脑的127.0.0.1。后台仅允许代理转发实际Host/Origin，不信任客户端伪造Forwarded头。

## 3. 验收

从可达服务器的客户端运行 `python3 verify.py --url http://<服务器IP>`，交互登录，不输出密码或会话。此脚本只查健康、会话、共享项目和1GiB配置，不创建项目/任务，也不等于完整分析通过。

非RFC1918公司地址验收命令追加 --allow-company-ip，例如 `python3 verify.py --url http://7.12.34.56 --allow-company-ip`。

必须人工完成：两个账号看到同一项目；上传约400MiB合成/批准Trace；普通/Fence/Startup各提交任务，实际完成后由另一账号下载报告及Trace；排队和执行中的取消、确认退出、原任务恢复；重跑保留旧结果；浏览器关闭后任务继续；重启服务失联任务显式恢复；Nginx大文件、端口、备份和磁盘容量。UI随机ID兼容普通HTTP上下文，不依赖仅安全上下文可用的randomUUID。未知/证据不足不等于正常或已排除。

## 4. 升级与回退

下载源码压缩包解压升级时，代码目录可替换，`./runtime/config/` 配置、`./runtime/data/` 工作区和 `./runtime/backups/` 备份必须保留在项目 runtime 内，解压时只替换源码，不能删除或覆盖 runtime。无需 Git 或公钥。将实际机器配置集中放在 systemd 已读取的 `./runtime/config/deployment.json`，不要修改仓库 default_config.json，也不要用示例文件覆盖实际部署文件。

在该文件保留原 Host/Origin、limits、assistant_model 等字段，追加 Codrax 实例字段：

```json
"codrax": {
  "enabled": true,
  "executables": [
    {"id": "Codrax 01", "path": "/实际绝对路径/codrax"},
    {"id": "Codrax 02", "path": "/实际绝对路径/codrax"}
  ]
}
```

程序每次启动校验并同步既有默认分析配置，重复启动不新增 profile；此显式字段优先于旧默认 profile 和 PATH 自动发现。省略该字段则兼容旧登记方式；enabled=false 不回退自动启用。改文件后等待任务完成并重启，或代码升级时执行下列 update.py。无须再 add-profile，前端新任务选择“默认分析”；旧自建 profile 保留并仍使用原配置，已有任务使用冻结快照。args 默认自动生成，cwd 由每个实际 Trace 决定。可执行文件必须能被服务账号 perfsage 访问；本配置不解决个人目录权限或重写 Codrax 私人凭据。自动版本身份覆盖可执行文件与参数，修改工具外部 provider 配置时须同步更新 codrax.semantic_version。

Nginx监听和 systemd运行账号仍属于系统服务配置，修改访问IP/端口需同时核对代理配置；此 JSON 不自动改写它们。Trace、历史、来源登记和任务状态属于工作区数据，不随压缩包替换。真实模型密钥继续使用受控环境文件，不复制到代码或网页。

已有 systemd 部署，手动更新仓库代码后，在仓库根目录一条命令升级：

```bash
sudo python3 deploy/workbench-linux/update.py
```

脚本不拉取 Git。检查活动/排队任务，停服后再次检查，完整备份、按需更新第三方依赖、切换源码入口并启动服务，最后检查健康状态。不构建或安装PerfSage包，不覆盖现有配置或历史数据，不修改 Nginx，不调用 Codrax。日志及原服务配置保留在仓库 `runtime/build/updates/update-*/`，备份位于 `./runtime/backups/`，备份临时文件位于工作区 `tmp/`。可加 `--build-dir ./runtime/build/updates`；离线依赖加 `--wheelhouse /依赖目录`。停服后的失败保留服务停止状态，查看终端和 update.log 后处理。该脚本适用于当前项目的完整 systemd 安装，首次部署仍用 start.py；原生后端升级后按上文重建。真实 Linux 生命周期仍需现场验证。

等待任务完成并停止服务，先做完整备份。不要在分析过程中替换运行worker使用的源码。保留旧源码、配置和备份以便恢复；以下示例在部署ZIP顶层执行，源码仓库将 update.py 改为 deploy/workbench-linux/update.py：

```bash
sudo systemctl stop perfsage.service
sudo install -d -o perfsage -g perfsage -m 0700 ./runtime/backups
sudo -u perfsage env PYTHONPATH="$PWD/src" ./runtime/venv/bin/python -m perfsage.workbench.cli --workspace ./runtime/data backup ./runtime/backups/snapshot.zip --full
sudo python3 update.py
```

备份路径的父目录必须可由perfsage写入，重复备份请改用新的snapshot文件名。备份含密码摘要与数据，应由公司存储策略保护。依赖使用同一批准镜像或 --no-index --find-links。回退亦在停服后重装旧包，不自动覆盖数据；新版新项目不含旧角色成员，回退旧权限版本前需单独核对，不能宣称无损回退。

完整恢复只支持不存在的新工作区，会清空会话、禁用旧目录来源登记；参考仓库docs/workbench-acceptance.md。跨位置检查点可能引用旧绝对路径，须显式核对恢复，不承诺自动续跑。

## 5. 运行与后续HTTPS

登录后门户自动使用共享工作区，可直接上传 Trace，无须创建项目。服务器目录导入需本机运维显式登记：`sudo -u perfsage env PYTHONPATH="$PWD/src" ./runtime/venv/bin/python -m perfsage.workbench.cli --workspace ./runtime/data add-root <已有工作区项目ID> <受控来源目录> --label <显示名称>`。项目 ID 是既有存储归属字段，可从登录后的 `/api/workbench/v1/workspace` POST 响应读取（须携带 CSRF 与 Origin）。共享 SMB/NFS 先挂载到服务器本地目录并确保服务账号可读，浏览器只选择已登记根及相对路径，不提交任意绝对路径。按版本获取支持本地工具与 HTTP 接入。推荐内部工具放项目 local_tools/version_source.py，在 runtime/config/deployment.json 配置 version_source.transport=local，只启动工作台，无需单独启动版本服务。完整文件调用协议与配置见仓库 docs/internal-agent-version-local-tools-guide.md；真实内部工具由内部团队提供。

门户默认接入 Codrax：启动时保留默认分析中已登记的执行器；没有登记时查找服务账号 PATH 中的 `codrax`，按 `--request`、`--htrace`、`--root-causes-out` 契约登记。服务器需安装兼容版本并由运维完成其凭据/模型服务配置，平台不读取或重写工具的私人配置。工具缺失时门户历史和报告仍可访问，但新建默认分析返回 `codrax_unavailable`，不默默退回纯规则分析。修改已登记的执行器及 provider 配置后应更新 profile 的 semantic_version；自动版本指纹只覆盖执行文件和参数，不代表外部模型配置身份。真实 Linux Codrax 接入及模型调查仍需验收。

悬浮助手模型通过 `./runtime/config/deployment.json` 配置，不需要 add-profile 或数据库操作。在原有访问配置中添加 `assistant_model`，一个完整字段示例如下（其余配置保留）：

```json
"assistant_model": {
  "enabled": true,
  "timeout_seconds": 20,
  "endpoints": [{
    "id": "internal-model",
    "url": "http://MODEL-HOST:8000/v1/chat/completions",
    "model": "MODEL-NAME",
    "api_key": "实际API密钥"
  }]
}
```

替换完整 HTTP 或 HTTPS 接口地址和模型名（包括实际端口和接口路径），并在同一端点对象的 api_key 字段填写密钥。无需鉴权时明确填写空字符串。模型地址不限制为 RFC1918 网段，可填写公司的实际 IP 或主机名；不需要额外开启 HTTP 模型开关。助手密钥集中保存在 deployment.json，不需要配置 model.env 或环境变量；限制部署配置文件权限，仅允许运维和服务账号读取。旧 api_key_env 接入仍兼容，显式 api_key 优先。修改后执行 `systemctl daemon-reload`、`systemctl restart perfsage`；重启前处理活动任务。enabled=false 明确关闭模型，不回退其他模型；没有该字段时保留旧 profile 模型接入兼容。模板 `deployment-assistant.example.json` 默认关闭且仅用于本机，内网只复制 assistant_model 字段，不替换实际 IP 访问配置。助手请求不改变 Trace 分析配置，也不计入 Agent 分析速度；真实对话模型行为需现场验收。

后续确认HTTPS时替换代理证书/监听，并修改allowed_hosts/allowed_origins、secure_cookies=true、移除allow_intranet_http；程序不用改成监听外网。当前包不安装证书、不自动改为HTTPS。

参考：[Nginx代理与请求缓冲](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)、[systemd停止语义](https://www.freedesktop.org/software/systemd/man/latest/systemd.kill.html)、[HTTP可用的安全随机数](https://developer.mozilla.org/en-US/docs/Web/API/Crypto/getRandomValues)。

## 更新后页面恢复

### 分析内存预算

未配置 `limits.max_tree_rss_bytes` 时，服务启动时按可用内存的 70% 计算所有活动分析进程树的合计 RSS 预算，不再固定为 2 GiB。Linux 标准 cgroup v1/v2 挂载下同时检查当前组及父组的内存剩余额度，取主机与 cgroup 可用空间的较小值；计算结果在本次服务运行中保持固定，预留 30% 给系统及其他进程。它不是每个 Agent 独占的额度，也不保证任意数量或规模的 Trace 都能完成。

若旧配置已显式填写 `max_tree_rss_bytes: 2147483648`，删除这一项启用自动预算，或修改为明确的字节上限。例如 `68719476736` 为 64 GiB；已有显式配置不会被自动覆盖。更新安装代码并重启服务后生效。systemd / 容器本身的内存限制仍生效；本次未在目标 Linux 实机验收。任务详情在调度器检测到内存超限时展示合计内存与实际预算，保留原 `resource_limit` 错误码兼容旧客户端。

### 大批量任务运行时长

省略 `limits.task_timeout_seconds` 时不限制工作台任务整体运行时长，不因跨小时的批量 Trace / 两组目标两组基线比较而默认取消。旧配置若明确填写 `3600`，删除此项才启用新默认；也可填写正整数秒数设置明确的整体期限。不要填 `0` 或 `null`（部署配置仍只接受正整数覆盖）。更新安装并重启服务后生效。单次模型、工具及下载请求的超时和分析取证预算保持原有约定；内存与磁盘/输出保护、用户取消、服务恢复约定不变。显式整体超时触发时，任务详情显示运行秒数与配置期限。

### 共享挂载目录接入

已配置 `shared_directories` 的新 Trace 接入采用不可变文件约定：文件发布后名称、内容不再改变。新接入的 `.sys`、`.ftrace`、`.systrace` 在准备和普通分析导入阶段只登记路径与属性，按后缀发现文件，不读取内容；导入状态为 `discovered`、格式为 `unverified_trace`，不代表已验证或已分析。实际解析该份文件时才验证属性和格式，损坏文件明确失败或不支持，不阻断同批其他文件。目录中其他非 Trace 附件不计作分析输入；辅助文件仍需单独登记。其他容器格式仍走既有探测。首次分析仍读取事件，缓存命中后可复用解析事实，不保证解析器所有阶段只读一次。辅助文件、上传文件、旧 CLI 根目录及旧数据集继续使用原内容校验；旧数据需重新接入才能使用新流程。

来源身份包含挂载根及修订、完整路径、目标/基线和文件属性，不以文件名合并不同采集。新增 `file_identity.kind=immutable_shared/1` 明确标识该约定；旧存储和缓存接口的 `sha256` 字段在此模式承载身份键，**不是 Trace 内容的 SHA-256 校验值**。文件同尺寸变化且所有受检属性均未变化时无法靠该模式检测，因此只适用于运营方保证不可变的目录。

更新安装代码并重启后，重新接入共享数据以启用快路径；已经准备好的清单不自动改写身份，原报告及历史判断保留。原数据不会复制到项目，现有数据规模配额、分析预算、取消和恢复检查仍独立生效。实际 Linux 挂载吞吐与大型 `.sys` 的端到端收益待实测。

在项目 `runtime/config/deployment.json` 中配置 `shared_directories`，与助手和 Codrax 槽位配置放在同一文件。
先由 Linux 将远端主机共享存储挂载到服务运行机器，再填写本机实际挂载路径，例如：

```json
"shared_directories": [
  {"id": "lab01", "label": "测试主机 01", "path": "/mnt/lab01/traces"},
  {"id": "lab02", "label": "测试主机 02", "path": "/mnt/lab02/traces"}
]
```

该片段加入原部署 JSON 的顶层，保留其他配置。id 唯一且稳定，label 是前端显示名称，path 是服务机器上的绝对目录。
`/mnt` 只是挂载容器，不能为了方便把整个 `/mnt` 配成来源根：逐项填写要展示的主机/数据子目录。
例如只配置 `/mnt/lab01/traces` 就只展示这一项，不会自动发现 `/mnt/lab02` 或其他兄弟目录；
前端只能浏览这一项内部的子目录。Windows 本地模拟也同理，可分别配置 `F:/Pythonproject/mnt/1.0.0.1` 等选定目录。
平台不负责 SSH/SMB/NFS 连接或执行 mount 命令，也不要求上传该目录的数据。
服务账号必须能遍历父目录并读取文件。仅检查目录可读不能证明远端挂载在线；挂载需由系统维护，
避免掉线后把空的挂载点当作完整测试。生产环境建议挂载只读；分析产物继续保存在项目 runtime 内。

更新安装包并重启后，在“数据接入→共享目录”选择名称，点击“浏览目录”，选择子目录或 Trace 文件后点击“后台准备”。
填 `.` 选择整个配置来源根；也可手填根内相对路径。目标与基线分别接入，再在分析任务中一起选择。
目录读取直接委托原数据准备和 Trace 分析流程，不复制到上传区，不改变根因与影响统计。
当前共享目录仍整体准备/分析，尚不具备逐用例下载式分批执行。

明确配置 `[]` 时所有共享来源隐藏并停止新读取。省略字段保持旧 CLI add-root 兼容；新生成部署默认使用 `[]`。
配置移除某个目录时保留旧数据库记录和报告，但旧数据的原文件读取会被拒绝；修改同一 id 的路径会增加根修订，
已有冻结数据不会悄悄改读新目录，须重新导入。修改配置需要重启服务。
浏览接口要求登录，每页最多 200 项，只显示目录和支持的 Trace；拒绝绝对路径、越界、符号链接及 Windows 路径别名。
目录未挂载、缺失或不可读时不阻止门户启动，来源显示不可访问，不能作为有效数据提交。

手工替换源码后，仍需运行本目录 `update.py` 更新已安装的服务包；仅刷新浏览器不会更新后台 Python 进程。更新前等待活动任务结束，更新成功后重新加载页面一次。

工作台启动时固定同一份 HTML、JavaScript 和 CSS，并以内容版本标记关联资源及接口。旧页面检测到服务版本变化会暂停自动读取，提示刷新；旧版本页面的写请求会被拒绝，避免错误提交。尚未提交的表单请先保存，不自动刷新或重发任务。重启期间暂停列表读取，每 30 秒检查恢复；同版本恢复后继续刷新。登录页的正常未登录状态返回 200，不再制造预期的 401 错误。

更新脚本在 `systemctl is-active` 后额外等待实际后台健康接口，最长 60 秒；失败会停止服务并报错，不会提示更新成功。配置、依赖等具体启动错误记录在 `runtime/logs/service.log`。

停机期间 Nginx 仍可能返回 502，这表示后端尚不可用，浏览器可能记录一次请求错误；恢复处理不能消除实际停机。持续 502、500 或无效响应仍需检查 `runtime/logs/service.log`、`runtime/logs/nginx-error.log` 与 `journalctl -u perfsage`，不能当作空任务列表。

## 本次交付验证（2026-10-06）

Windows源码工作台154 passed/1 skipped（146.55秒，唯一skip为symlink权限）；隔离安装wheel的HTTP边界/部署生成/UI/任务接口54 passed（39.59秒）。Git Bash执行install.sh语法检查通过；render/verify Python编译通过；包内文件和wheel对应源码检查通过。HTTP-IP登录会话、非Secure/HttpOnly/SameSite Cookie、正确Host/Origin成功及错误拒绝、RFC1918显式配置、无randomUUID的真实app.js行为均由合成测试覆盖。

待验证：目标Linux安装/systemd生命周期、真实Nginx `-t`、现代Python及Linux依赖、跨机器浏览器/上传、真实Trace/模型/工具和深度检查点崩溃。当前无Linux服务器访问，不能把脚本静态检查或模拟HTTP当作部署已经运行。本次没有重跑全仓与规模测量，既有失败仍按仓库维护记录保留。
