# Codrax 控制台常用命令

## 推荐入口：所有运行文件留在项目内

Linux、Python3.10+，在完整源码项目根目录运行，root 和普通账号均支持：

```bash
python3 start.py   # 首次填写IP、端口、登录账号；以后自动读取
python3 update.py  # 已有部署替换源码后：停服、备份、检查依赖、启动、健康检查
python3 stop.py    # 仅停止本项目进程；运行/排队任务存在时拒绝停服
tail -f runtime/logs/service.log
```

首次公司 IP 不在私网段时给 start.py 加 `--allow-company-ip`。
浏览器访问启动成功打印的 `http://服务器IP:8765`（或首次选择的端口）。
配置在 `runtime/config/deployment.json`，数据在 `runtime/data`，更新时必须保留整个 runtime。
首次从旧项目内 systemd 转独立模式执行 `python3 update.py`；自动核验实际进程归属后停止旧服务并取消其自动启动。
旧80端口代理地址备份后调整为直接8765端口；不创建新 systemd/Nginx 配置。
root 执行时 Codrax 也以 root 运行，不自动迁移其他账号的私人配置。机器重启后再次执行 start.py。

以下仅为旧部署的维护命令；新根目录入口不再使用它们。

以下命令在 Linux 的 **PerfSage 源码项目根目录**执行，可整块复制。控制台直接运行当前项目 `src`，虚拟环境只提供解释器和第三方依赖，不安装 PerfSage 包。普通账号部署和 systemd 部署选择原来使用的一种，不混用。更新源码时保留整个 `runtime`，不要重新初始化已有账号或删除工作区。

root/systemd 已有部署更新：在原项目目录直接执行 `python3 deploy/workbench-linux/update.py`，部署ZIP顶层执行 `python3 update.py`。服务登记为相同项目配置的普通副本时会自动备份并修复为链接，无需手工重建登记。任务仍在运行、服务归属不同或配置不同则停止，不强制接管。升级不能删除 runtime 或换一个空目录重新初始化。

## 普通账号部署（不加 sudo）

### 设置当前终端的路径和地址

先把下面两个值改成实际值，再整块复制到终端。`PERFSAGE_DATA_DIR` 必须指向之前使用的数据目录。变量只在当前终端有效；新开终端需要重新执行这一块。Codrax 路径从部署配置读取，不通过启动参数提供。

```bash
PERFSAGE_SERVER_IP='7.12.34.56'
PERFSAGE_DATA_DIR="$PWD/runtime/user-mode"
```

默认端口为 8765。原来使用其他端口时，在启动命令末尾加相同的 `--port`。

### 启动控制台

```bash
python3 deploy/workbench-linux/start_user.py \
  --server-ip "$PERFSAGE_SERVER_IP" \
  --allow-company-ip \
  --data-dir "$PERFSAGE_DATA_DIR" \
  --background
```

首次运行会创建环境、安装第三方依赖并提示设置登录账号；已有部署复用账号和配置，依赖不变时不调用 pip。后台日志写入数据目录，浏览器访问 `http://实际服务器IP:8765`。

### 一键升级已有后台服务

等待分析和排队任务完成，停止旧服务后替换源码，再执行启动；也可对已有后台记录的服务执行以下命令，由脚本正常停服、备份、更新变化的依赖并重新启动：

```bash
python3 deploy/workbench-linux/start_user.py \
  --server-ip "$PERFSAGE_SERVER_IP" \
  --allow-company-ip \
  --data-dir "$PERFSAGE_DATA_DIR" \
  --update
```

没有 `service-process.json` 时不会猜测或强杀进程；前台服务先在原终端按 `Ctrl+C`，再使用上面的普通启动命令。systemd 服务使用下文 systemd 升级方式。

### 停止控制台

先等待正在分析的任务完成，再执行：

```bash
python3 deploy/workbench-linux/start_user.py \
  --data-dir "$PERFSAGE_DATA_DIR" --stop
```

此命令请求正常退出，不代表进程已经退出。检查记录进程是否仍存在：

```bash
"$PERFSAGE_DATA_DIR/venv/bin/python" -c \
  'import json,pathlib,sys; p=pathlib.Path(sys.argv[1])/"service-process.json"; v=json.loads(p.read_text()); print("记录 PID:",v["pid"],"；进程仍存在:",(pathlib.Path("/proc")/str(v["pid"])).exists())' \
  "$PERFSAGE_DATA_DIR"
```

进程仍存在时先等待并查看日志；不要直接覆盖运行中的安装包。PID 是否存在仅用于检查，不据此强杀进程。

### 更新代码后重新启动

按上面的停止步骤确认服务退出，确认新源码已经放入当前项目目录，再逐块执行。

**1. 完整备份数据：**

```bash
mkdir -p "$PERFSAGE_DATA_DIR/backups"
PERFSAGE_BACKUP="$PERFSAGE_DATA_DIR/backups/before-update-$(date +%Y%m%d-%H%M%S).zip"
PYTHONPATH="$PWD/src" "$PERFSAGE_DATA_DIR/venv/bin/python" -m perfsage.workbench.cli \
  --workspace "$PERFSAGE_DATA_DIR/service" \
  backup "$PERFSAGE_BACKUP" --full
```

备份失败时先处理失败原因，不继续安装。

**2. 无需安装当前源码。核对源码可被导入：**

```bash
PYTHONPATH="$PWD/src" "$PERFSAGE_DATA_DIR/venv/bin/python" \
  -c 'import perfsage; print(perfsage.__file__)'
```

输出应指向当前项目 `src/perfsage/__init__.py`。下一步启动会根据 `pyproject.toml` 的依赖指纹，首次切换或依赖变化时安装第三方依赖；普通源码修改跳过安装。离线环境在启动命令中加 `--wheelhouse /实际依赖目录`。

**3. 重新启动：**

```bash
python3 deploy/workbench-linux/start_user.py \
  --server-ip "$PERFSAGE_SERVER_IP" \
  --allow-company-ip \
  --data-dir "$PERFSAGE_DATA_DIR" \
  --background
```

更新不需要再次执行 `init`。启动后浏览器按 `Ctrl+F5` 刷新。

### 查看日志

查看最近 100 行：

```bash
tail -n 100 "$PERFSAGE_DATA_DIR/service.log"
```

持续查看，按 `Ctrl+C` 退出日志查看（不会停止后台服务）：

```bash
tail -f "$PERFSAGE_DATA_DIR/service.log"
```

### 配置文件位置

```bash
printf '%s\n' "$PERFSAGE_DATA_DIR/deployment.json"
```

这是普通账号部署的配置；已有账号、任务和报告在 `$PERFSAGE_DATA_DIR/service`。更新时保留这些目录。修改配置后的启动检查仍会核对保存的 IP 和端口。

在此文件已有访问配置中保留或添加 `codrax` 字段（路径替换为实际值），不替换整个文件：

```json
"codrax": {
  "enabled": true,
  "executables": [
    {"id": "Codrax 01", "path": "/实际路径/codrax"}
  ]
}
```

systemd 部署的同一字段位于 `runtime/config/deployment.json`。启动脚本不复制或调用 Codrax 二进制；服务沿用配置文件的实例登记与校验。

## systemd 部署（已有完整安装）

以下命令在源码项目根目录执行，适用于之前通过 `start.py` 安装的服务。先等待活动及排队任务处理完毕。

### 更新代码并启动

```bash
sudo python3 deploy/workbench-linux/update.py
```

自动检查任务、停服、完整备份、切换为源码运行并启动，再检查健康状态。不构建 wheel，也不安装 PerfSage 包；首次切换或第三方依赖变化时安装依赖。不再执行首次安装或 `init`。失败时先检查终端错误及 `runtime/build/updates` 下的 `update.log`；停服后的失败会保留停止状态。

### 启动、停止和重启

按需要选择一条执行：

```bash
sudo systemctl start perfsage.service
```

```bash
sudo systemctl stop perfsage.service
```

```bash
sudo systemctl restart perfsage.service
```

首次从旧安装包部署切换时先执行 `update.py`；此后直接加载当前项目源码。日常更新仍推荐 `update.py`，保留任务检查、备份和健康检查。

### 查看状态和日志

```bash
sudo systemctl status perfsage.service --no-pager
```

```bash
sudo journalctl -u perfsage.service -n 100 --no-pager
```

```bash
sudo journalctl -u perfsage.service -f
```

部署配置位于 `runtime/config/deployment.json`，历史数据位于 `runtime/data`。浏览器访问原来的服务器 IP 和代理端口。

## 使用部署 ZIP

新 ZIP 包含 `pyproject.toml`、`src`、`templates`、`static` 和部署脚本。顶层脚本布局使用 `python3 start_user.py`、`sudo python3 update.py` 等命令；源码导入命令仍使用 `$PWD/src`。只有 wheel 的旧 ZIP 不支持直接源码运行，需要换成包含完整源码的新包。详细首次安装、离线依赖及旧布局迁移说明见 [Linux 部署说明](../deploy/workbench-linux/README.md)。
