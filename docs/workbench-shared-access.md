# 登录保留，项目和结果全面共享

2026-10-06，用户明确选择：“保留登录用于记录操作人；所有登录用户可访问所有项目、任务、报告和 Trace，不再区分角色或成员权限”。本页是当前访问合同，替代早期设计和验收记录中的项目成员隔离、平台/项目管理员和原始 Trace 单独授权要求。这是明确的业务变化，不是纯结构重构。

## 当前行为

每个有效登录账号可以看到所有项目、数据集、任务、在线报告、已发布附件和已登记原始 Trace；可以建立项目、上传、分析、取消、恢复和重跑其他人的任务。账号与服务管理也不再按管理员标记限制。登录身份仍写入 creator、resume_actor 和 audit，恢复不改原 creator；重跑保存新操作者并另建任务。下载别人已完成的结果不执行分析、不新建任务。

界面删除成员管理、首位项目管理员选择和管理员勾选。项目不再要求加入成员；新建项目只填名称。旧成员修改/查询与角色修改接口返回410（membership_retired/roles_retired），不会影响访问或取消任务；既有 /admin 路由和 require_admin 调用拼写仅作为兼容入口，所有登录用户使用相同能力。capabilities 返回 access_mode=shared_authenticated。

账号密码、登录限速、会话/CSRF/Origin/Host校验继续有效。退出登录不取消任务；禁用账号撤销其登录会话，停止由该账号当前执行的未完成任务；原创建者已被别人接手续跑时，以 resume_actor 判定。至少保留一个有效登录账号的约束只用于避免无法登录，与角色无关。首次使用仍须交互 init，未改为匿名模式。

目录来源登记、相对路径/重解析点限制、资产内容摘要、输入冻结、报告发布当前尝试校验、取消意图、预算及租约恢复仍生效。这些是文件与任务完整性合同，不再取决于成员身份。不同项目的资产引用仍须指向它的真实所属项目，不能用错误项目 ID 访问；所有用户可打开正确项目访问它。

## 旧库与运行兼容

无需重建数据库或重新初始化账号。users、sessions、projects、jobs、artifacts、evidence和历史记录身份不变。schema仍为1；旧users.admin和members/role/raw_read保留作为旧数据，不参与访问判定，不自动改写。新项目不创建成员记录。已经保存的取消意图不自动撤销，失联/取消任务继续由用户明确恢复，冻结配置和预算不变。

原首因、排序、影响统计、根因调查、报告业务数据和缓存版本不变。本次只改变工作台访问与操作范围；原来的隔离/撤成员授权测试不再是当前业务预期，替换成全部共享、旧成员限制无效、禁用登录身份、跨账号操作审计和退役接口测试，保留密码/会话/输入/资源/取消/恢复测试。没有更新冻结分析基线。

本次构建wheel并隔离安装验证，没有热替换正在运行的正式服务。待当前任务结束后 Ctrl+C 停服，再更新并启动：

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe -m pip install --no-deps --force-reinstall outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service serve --port 8765
```

浏览器刷新后登录，原账号继续使用。不要重新 init。reset-account 为当前离线密码恢复命令，旧 reset-admin 拼写仍兼容，均要求服务先停止并在本机交互输入密码。

## 验证

合成测试覆盖无成员账号及legacy viewer/raw_read=0对全部项目、上传和原始Trace读取不造成限制；跨账号 cancel/resume/rerun保存正确操作人；退役成员入口不改记录/不停止任务；匿名仍401、错误来源仍拒绝；并发禁用无法禁掉最后有效账号。普通Trace/Fence/Startup各执行真实合成分析，与直接facade业务对照后由另一个无成员账号HTTP下载全部报告和原始Trace，断言不调用execute_task、不新增jobs。

产物：outputs/workbench-local/workbench-shared-final.xml、workbench-shared-installed.xml、workbench-shared-build.log。第一次旧预期回归产物workbench-shared-first.xml原样保留（20失败），失败对应用户此次要求废除的隔离/角色/成员业务及界面旧预期，不把它说成通过。最终结果另记录；没有重跑整仓、规模或真实团队浏览器验收，旧全仓38项/显式原生6项失败仍保留。

最终实测：完整工作台 **132 passed/1 skipped，117.32秒**，唯一skip仍是symbolic link权限；隔离安装包的HTTP/登录/UI行为/三类真实引擎及跨账号下载 **54 passed，83.47秒**。安装目标outputs/workbench-shared-package，通过PYTHONPATH仅指向该wheel安装目录并关闭pytest源码路径注入。没有覆盖当前用户venv。wheel SHA-256：`3C3805AFA0B484030FAA53C59A2008590AF95E2D5268AB4EE6E7A31E78D4FFEF`。源码验证命令沿用工作台test_workbench*.py全集；安装验证为：

```powershell
$env:PYTHONPATH = 'F:\Pythonproject\PerfSage\outputs\workbench-shared-package'
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q -o pythonpath= tests/test_workbench_app.py tests/test_workbench_auth.py tests/test_workbench_web.py tests/test_workbench_execution.py --junitxml=outputs/workbench-local/workbench-shared-installed.xml --tb=short
Remove-Item Env:PYTHONPATH
```
