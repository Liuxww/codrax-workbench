# Codrax 控制台：systemd + Nginx 唯一部署方式

Linux、Python3.10+，由 root 安装和更新，服务本身由专用 perfsage 系统账号运行。
已删除 console.py、独立前后台运行器、普通账号 start_user.py、对应部署测试；不要再运行这些入口。
不改变分析功能、原账号、任务数据或私人工具配置。

## 当前架构

浏览器 → Nginx外部HTTP端口（默认80） → 127.0.0.1:8765 → Python控制台及分析调度。
systemd负责后台进程、异常重启、开机启动；关闭终端和SSH不影响服务。
项目内 runtime 保留环境、账号、数据、配置、日志、备份；/etc 只登记指向项目配置的服务/代理链接。
系统服务登记不能省略，但不在 /etc 创建应用runtime。项目根目录不要移动。

## 首次新部署

在完整源码项目根目录，由root执行（替换实际IP）：

```bash
python3 start.py --server-ip 192.168.1.100
```

非私网公司IPv4加 `--allow-company-ip`。默认外部端口80，也可 `--public-port 8080`。
外部端口不能用8765，它是内部后端端口；浏览器访问 `http://服务器IP` 或 `http://服务器IP:8080`。
需要系统已有 nginx、systemctl、sudo、python3/venv 及安装脚本提示的基础工具；脚本不自动开放防火墙。
首次装第三方依赖，初始化登录账号，再启用服务、核验Nginx配置与后端HTTP健康。
离线环境加 `--wheelhouse /path/to/wheels`。不构建/安装PerfSage wheel，直接运行项目src源码。

## 已有 systemd 部署更新

等待任务结束，保留整个runtime、内部脚本及私人配置，覆盖替换源码，然后：

```bash
python3 update.py
systemctl status perfsage --no-pager
systemctl status nginx --no-pager
```

update核验项目归属，检查活动任务，正常停服、完整备份，依赖变化才安装，再启动并检查后端健康。
失败保留数据、日志与备份，不宣称恢复旧源码，不误停其他项目服务。
同一项目相同内容的unit副本可备份后修复登记；不自动覆盖不同的服务配置。
只有独立模式runtime但没有systemd登记时，不会清空runtime强行重装，需先确认恢复原服务配置及权限。
之前独立模式若已改写地址为8765，应核对原Nginx外部地址与备份配置；不要把8765配置误用于Nginx。

## 日常管理

```bash
systemctl start perfsage
systemctl stop perfsage
systemctl restart perfsage
journalctl -u perfsage -n 100 --no-pager
tail -n 100 runtime/logs/service.log
tail -n 100 runtime/logs/nginx-error.log
```

stop/restart前自行等待任务结束；systemctl本身没有应用活动任务保护，安全更新用update.py。
后端自检可执行（Host替换为deployment.json中的allowed_hosts值，需包含外部非80端口）：

```bash
curl --noproxy '*' -H 'Host: 192.168.1.100' http://127.0.0.1:8765/health
```

不要在客户端浏览器直接访问后端8765。部署只有通过健康检查才视为后端就绪，端口被防火墙/网络拦截仍需现场验证。

## 运行文件

- runtime/config：deployment.json、model.env、perfsage.service、perfsage.nginx.conf。
- runtime/data：账号库、任务、输入Trace、报告、缓存及临时数据。
- runtime/venv：Python环境与第三方依赖。
- runtime/tools：明确登记的外部工具；私人配置不擅自迁移。
- runtime/logs：服务和代理日志；runtime/backups：完整更新备份。
- runtime/build：更新记录、依赖缓存与临时目录。

root只负责运维，分析/Codrax以perfsage账号运行，需要该账号可读的明确配置。不要使用root的私人HOME替代服务配置。
旧 /opt /var 部署仅通过 deploy/workbench-linux/migrate.py 明确迁移至项目内runtime，不属于另一套启动方式。
迁移保留旧文件，恢复后需重新登录、核对授权目录及历史检查点。已有数据不得重新初始化替代迁移。
当前回归为本地模拟和渲染检查，真实Linux服务、账号权限及防火墙仍需现场验收。
