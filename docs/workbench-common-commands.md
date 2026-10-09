# Codrax 控制台常用命令

唯一方式：项目内直接运行源码，无 systemd/Nginx 安装依赖。Linux、Python3.10+，在项目根目录执行。
同一 runtime 始终使用同一 Linux 账号，保留既有账号、配置、数据及内部脚本。

```bash
# 首次准备或明确需要安装依赖时执行；已有可用环境不需要重复准备
python3 console.py setup

# 后台启动，HTTP就绪成功后可关闭终端
python3 console.py start

# 状态、离线诊断和日志
python3 console.py status
python3 console.py doctor
tail -f runtime/logs/service.log

# 现场排障：同一服务命令，日志直接显示；Ctrl+C停止
python3 console.py start --foreground

# 更新：等待任务结束、停止、覆盖源码但保留runtime，再更新启动
python3 console.py stop
python3 console.py update
```

start/update 不安装依赖，不运行 pip。缺依赖先明确报错，显式 setup 才安装；离线可加 `--wheelhouse /path/to/wheels`。
首次设置非私网公司 IP 用 `python3 console.py setup --allow-company-ip`。
浏览器访问成功打印的 `http://服务器IP:端口`，默认8765，使用 http 而非 https。
本方式没有自动开机启动，重启服务器后再次 start。

配置：runtime/config/deployment.json；选择的路径/解释器：runtime/config/console.json。
账号数据默认 runtime/data；旧 user-mode 布局自动复用；日志 runtime/logs/service.log。
运行/排队任务存在时拒绝 stop/update。更新备份 runtime/backups，失败不自动恢复旧源码或强杀。
start.py/update.py/stop.py 仅为统一命令的兼容别名；不要再调用旧系统安装/迁移脚本。

完整说明见 [唯一部署方式](../deploy/workbench-linux/README.md)。
