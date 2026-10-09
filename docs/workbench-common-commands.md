# Codrax 控制台常用命令：仅 systemd + Nginx

在Linux项目根目录由root执行。项目固定位置，更新必须保留整个runtime和私人配置。

```bash
# 首次全新安装（替换实际IP），外部默认80端口
python3 start.py --server-ip 192.168.1.100

# 已有systemd部署覆盖源码后的安全更新
python3 update.py

# 状态、日常启停及日志
systemctl status perfsage --no-pager
systemctl status nginx --no-pager
systemctl start perfsage
systemctl stop perfsage
journalctl -u perfsage -n 100 --no-pager
tail -f runtime/logs/service.log
```

浏览器访问 `http://服务器IP`；首次若指定 `--public-port 8080`，访问 `http://服务器IP:8080`。
8765仅为回环后端端口，不能用作Nginx外部端口。关闭SSH后继续运行，已启用systemd的服务开机自启。
update有活动任务时拒绝停服；手动systemctl stop/restart前自行确认任务结束。
项目内runtime不迁走，/etc只登记系统服务与Nginx链接。
缺少服务登记、配置与原项目不符或残留独立模式时，不删除runtime、不清空账号强行重新部署。

console.py、stop.py、start_user.py及独立前后台启动器均已删除，请勿继续使用旧压缩包里的入口。
root start.py/update.py只是同一systemd入口的薄包装，deploy/workbench-linux/migrate.py仅处理旧系统布局的数据迁移。

完整说明见 [systemd唯一部署方式](../deploy/workbench-linux/README.md)。
