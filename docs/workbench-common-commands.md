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

## 任务进度与启动分析

任务管理列表及详情自动刷新当前阶段与完成数量。进度属于当前阶段，不是整项任务的估算百分比；解析按 Trace 数量、启动按已完成启动次数显示，尚无总量时不显示百分比。

数据接入与分析使用独立执行槽，同项目或同账号的分析不会占用接入槽。仍遵守版本保留容量、同一数据集占用保护、内存预算和取消／恢复约定。

创建任务选择「应用启动分析」后不再选择故障识别方式：Excel 数据按时间窗分析，非 Excel 数据走雷达自动识别启动。启动任务仅向用户提供 HTML 报告；analysis.json 和 result.json 留作内部渲染及恢复，不列出、不提供下载。命令行原有本地产物不受该控制台策略影响。
时间窗 Excel 下载模板包含可选的 `url` 列，用于填写原始 Trace 查看链接；`Trace文件` 仍用于定位输入文件，开始/结束时间仍以毫秒填写。旧的六列 Excel 继续兼容。控制台已有链接脱敏策略不因模板新增列而改变。
