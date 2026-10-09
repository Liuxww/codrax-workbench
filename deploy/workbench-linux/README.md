# Codrax 控制台：唯一部署方式

Linux、Python3.10+，直接运行项目源码。所有运行文件位于项目 runtime 内；不安装 systemd、Nginx，不创建 /etc runtime。
root 和普通账号都支持，但同一个 runtime 必须始终由同一账号管理。不要混用账号或删除锁文件。

## 入口

在项目根目录执行：

```bash
python3 console.py setup       # 首次准备：明确安装依赖、配置地址、创建账号
python3 console.py start       # 后台启动；成功后可断开 SSH
python3 console.py status      # 查询本项目进程与 HTTP 状态
python3 console.py stop        # 正常停止；有运行/排队任务则拒绝
python3 console.py update      # 已有账号：备份、重启，不安装依赖
python3 console.py doctor      # 离线诊断，不启动、不安装、不停服务
```

已有 runtime、账号与可用环境时直接 start；缺依赖会明确报错，再自行决定是否执行 setup。
首次 setup 提示 IP、端口（默认8765）和登录账号。非私网公司 IPv4 显式加 --allow-company-ip。
离线准备可使用 `python3 console.py setup --wheelhouse /path/to/wheels`，pip 使用 --no-index。
setup 的每个环境准备子进程最长600秒；start/update **从不调用 pip**，离线依赖导入检查最长30秒。
依赖未变化且环境标记匹配时 setup 跳过安装。已有账号不重新初始化、不覆盖私人配置。

启动排障用同一入口、同一服务命令：

```bash
python3 console.py start --foreground
```

前台日志直接输出，Ctrl+C或关闭终端会停止服务。不要与后台服务重复启动。
默认后台模式等待 HTTP 就绪，定期打印等待提示；失败打印日志末尾。后台成功后可关闭终端。
浏览器访问成功输出的 `http://服务器IP:端口`，不是 https，也不是远程客户端自己的127.0.0.1。
脚本不开放防火墙、不自动开机启动，机器重启后再次 start。

## 文件位置与更新

| 路径 | 用途 |
|---|---|
| runtime/config/deployment.json | IP、端口、工具及部署配置 |
| runtime/config/console.json | 实际数据、配置、venv及已选择解释器路径 |
| runtime/venv | setup 创建的第三方依赖环境 |
| runtime/data | 账号数据库、任务、Trace与报告 |
| runtime/logs/service.log | 后台日志 |
| runtime/service-process.json | PID及启动身份 |
| runtime/backups | 更新前完整数据和配置备份 |

旧 runtime/user-mode/service 可复用，实际路径以 console.json 为准；两份数据库同时存在时拒绝猜测。
解释器优先使用 console.json 已保存选择，其次已有 runtime venv，否则使用执行命令的 Python；不会暗中创建环境。
首次 setup 选择项目 venv 并持久化，以后 start/update/前台/后台使用相同解释器。

更新前等待任务结束、stop，然后覆盖替换源码，**保留整个 runtime 和内部工具/私人配置**，再执行 update。
update 先离线检查环境；检查失败不会停服务。正常停服后完整备份，再后台启动及检查健康。
失败保留日志、数据与备份，不强杀、不自动恢复旧源码。完整备份沿用现有容量限制，大数据集需关注备份空间与耗时。
需要修改依赖时显式 setup；不是每次更新都安装包。

## 旧入口的处理

start.py / update.py / stop.py 仅为 console.py 对应命令的兼容别名，不是另一种部署方式。
deploy/workbench-linux 下旧 Python 启动/更新入口转交同一实现；旧特殊参数不再支持。
新发布包不包含旧 install.sh、start_user.py、systemd/Nginx安装模板或迁移器，避免继续混用。
旧系统服务只有实际进程命令能证明属于当前项目环境与工作区时才 stop/disable；不删除 unit，不改未知服务。
保留旧项目内 runtime 即可复用；项目外 /opt、/var 数据不自动迁移，不能以重新初始化空账号替代迁移。
旧代理端口80备份地址配置后改为直接8765，其他配置保留。
Codrax与分析按启动账号运行，私人模型配置不擅自迁移。

## 验证边界

生命周期、停服顺序、缺依赖不安装、进程归属与超时用本地轻量回归验证；真实 Linux 权限、网络、依赖安装及旧服务切换仍需现场验证。
不要求上传涉密日志，现场可先用 doctor/status 和前台模式定位。
