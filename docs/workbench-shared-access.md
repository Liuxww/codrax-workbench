# codrax workbench 共享访问与操作权限

项目、数据集、任务、报告和原始 Trace 对全部有效登录账号共享。鸿蒙、卓易通和安卓共用同一套访问规则。平台管理员由 `users.admin` 标识。旧项目成员记录不参与授权，项目成员接口继续返回 410。

## 操作范围

| 操作 | 普通用户 | 管理员 |
| --- | --- | --- |
| 创建项目、上传、提交分析、查看进度、下载报告与 Trace | 全部共享项目 | 全部共享项目 |
| 基于已有数据重新分析 | 创建本人新任务 | 创建本人新任务 |
| 取消、恢复、归档、重新生成总结、删除任务 | 本人创建的任务 | 全部任务 |
| 删除数据、放弃版本输入 | 本人创建且没有他人任务或证据引用的数据 | 全部数据，仍须满足清理条件 |
| 管理账号、运维停止、清理存储、查看审计、删除空项目 | 无 | 系统管理 |
| 修改本人密码、个人对话、个人 Skill、个人插件设置 | 本人 | 本人 |

删除任务时保留其他人创建的输入。没有创建人记录的历史任务或数据只能由管理员直接处置。活动任务、共享文件、外部原件和运行租约沿用原有保护。共享工作区不能删除。旧项目的数据、成员或配置仍有关联时，先保留项目，删除不会级联清理。

## 账号与会话

自助注册无需审批，始终创建普通账号。登录不自动建立默认账号。首次部署先用工作台 CLI 的 `init` 交互创建管理员，再开放注册。已有库沿用账号与权限位，部署前核对有效管理员和旧默认账号。旧默认账号不会自动禁用，仍可使用公开凭据的账号应由管理员重置密码或禁用。没有有效管理员的旧库须先由服务运维人员处理，`reset-admin` 只重置密码。

管理员从账号菜单的「系统管理」调整角色。变更角色会使该账号的旧会话失效，不能取消或禁用最后一个有效管理员。禁用账号会停止由该账号当前执行的任务。普通用户可在账号菜单的「账号 ID」查看本人身份。账号管理变更、运维停止和清理均可通过审计记录核对。

## 上线与回退

沿用已有发布流程，同时更新后端与页面静态资源，刷新页面。无需数据库迁移。先用普通账号检查共享读取、跨账号删除返回 403，再用管理员确认审计与角色设置。回退时恢复同一版本的前后端，保留账号、审计和分析历史。旧版缺少本页权限限制，回退期间应限制服务访问。

## 历史验收记录（旧版完全共享策略）

以下结果只描述旧版本，不能作为当前权限验收依据。

产物：outputs/workbench-local/workbench-shared-final.xml、workbench-shared-installed.xml、workbench-shared-build.log。第一次旧预期回归产物workbench-shared-first.xml原样保留（20失败），失败对应用户此次要求废除的隔离/角色/成员业务及界面旧预期，不把它说成通过。最终结果另记录；没有重跑整仓、规模或真实团队浏览器验收，旧全仓38项/显式原生6项失败仍保留。

最终实测：完整工作台 **132 passed/1 skipped，117.32秒**，唯一skip仍是symbolic link权限；隔离安装包的HTTP/登录/UI行为/三类真实引擎及跨账号下载 **54 passed，83.47秒**。安装目标outputs/workbench-shared-package，通过PYTHONPATH仅指向该wheel安装目录并关闭pytest源码路径注入。没有覆盖当前用户venv。wheel SHA-256：`3C3805AFA0B484030FAA53C59A2008590AF95E2D5268AB4EE6E7A31E78D4FFEF`。源码验证命令沿用工作台test_workbench*.py全集；安装验证为：

```powershell
$env:PYTHONPATH = 'F:\Pythonproject\PerfSage\outputs\workbench-shared-package'
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q -o pythonpath= tests/test_workbench_app.py tests/test_workbench_auth.py tests/test_workbench_web.py tests/test_workbench_execution.py --junitxml=outputs/workbench-local/workbench-shared-installed.xml --tb=short
Remove-Item Env:PYTHONPATH
```
