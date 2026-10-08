# 工作台使用与当前验收

**当前部署目标：Linux公司内网HTTP门户、无域名。** 用户在部署时填写IP，服务器由公司运维执行；部署包说明在 [Linux HTTP门户](../deploy/workbench-linux/README.md)。应用仍监听服务器127.0.0.1:8765，用户通过Nginx的服务器IP入口访问。此前“非本机只能HTTPS”的描述已被显式allow_intranet_http配置取代；未连接目标服务器或实际开放网络。

交付ZIP：outputs/workbench-local/perfsage-linux-http.zip（9文件，SHA-256：99fec38ad4d0d26ac34b427aa1b761e309b327c34a152c8031c3f54f20b6d6a7），包括最新wheel、配置生成器、首次安装脚本、systemd、Nginx、只读验收、README、release.json和SHA256SUMS。构建命令为隔离Python执行scripts/build_workbench_linux_bundle.py；当前工作台154 passed/1 skipped、隔离包HTTP相关54 passed，Linux运行仍待验。本机运行服务未热替换。

**后续业务变更：保留登录、移除角色与项目成员权限，全部登录用户共享项目和原始Trace。** 当前行为、旧库兼容及安装步骤见 [共享访问合同](workbench-shared-access.md)。下文权限隔离验收仅记录当时版本，不适用于当前访问预期；其他分析、资源和恢复验证保留原范围。

**上传容量更新：** 用户约400MB ftrace触发旧256MiB限制，默认单文件改为1GiB，项目输入总量仍2GiB。capabilities.input_limits返回实际部署配置，页面显示并预检查单文件大小；反向代理模板同步为1024m。旧部署显式配置的max_upload_bytes仍优先，需按需更新；源码变化不会热修改正在运行的服务。

本次接入、HTTP、UI行为和部署配置复验为70 passed/1 skipped（72.69秒），包括401MiB合成流式真实写盘及size/hash核对；不是400MB真实Trace分析验收。首轮测试编排将小文件超限断言放错函数导致NameError，产物workbench-large-upload-first.xml保留，修正后复验；未改生产上传逻辑消除该测试错误。新版wheel另装outputs/workbench-large-upload-package复验，不替换正在运行的用户venv。

隔离安装态同组70 passed/1 skipped（68.12秒），产物workbench-large-upload-installed.xml；wheel SHA-256为32E88599E56627807AF53976C41F099AA434055D4E1A5DDA536977EA306BEF79。更新沿用本页停服后force-reinstall和serve步骤；若启动传入旧--deployment文件，其显式max_upload_bytes也需要更新。唯一skip仍是symlink权限，未重跑整仓与规模测量。

2026-10-06。按 `perfsage-workbench-tasks.md` 实现 W00—W06；W07 提供部署配置校验和模板，未开放网络。功能代码位于 `src/perfsage/workbench/`，复用既有 task facade 与分析/报告规则。工作台没有第二套根因决策。原始首因、顺序、统计、半开范围、累计预算和显式历史选择保持既有语义。

## 本机使用

从仓库根目录运行。已构建安装包在 `outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl`，本次隔离运行环境为 `outputs/workbench-local/venv`。新的安装可使用 `pip install "perfsage[workbench]"` 或本地 wheel 的 workbench extra；无需 Node 或前端构建工具。

```powershell
$env:PYTHONUTF8 = '1'
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service doctor
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service init
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service serve --port 8765
```

`init` 由用户在本机终端输入初始管理员及两次密码，不回显、不输出可复用凭证，不提供默认密码。然后访问 `http://127.0.0.1:8765/`，创建项目、接入数据、选择 profile 并提交分析。默认基础 profile 禁用 LLM、外部工具和转换器，不读取私人配置。平台管理员不会自动获得其他项目的数据阅读权限。

目录导入须由本机操作者先审批来源；浏览器只提交相对路径。以下尖括号是需要替换的占位符：

```powershell
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service add-root <项目ID> <本机受控目录> --label <显示名称>
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service add-profile <完整配置JSON文件> --name <显示名称> --project <项目ID>
```

profile 登记建立新 ID；提交任务冻结配置，恢复不静默换配置。窗口使用登记资产 ID 和现有毫秒窗口合同，普通 Trace/Fence/启动入口分别委托既有 facade；窗口文件的 JSON/Excel 解码在后台完成。续查必须明确选择本项目已完成历史任务。

服务停止后备份；恢复使用不存在的新工作区：

```powershell
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service backup outputs/workbench-local/service-full.zip --full
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/restored restore outputs/workbench-local/service-full.zip
```

恢复清空会话、禁用外部根授权，未包括文件标记不可用。跨位置引擎检查点可能保存原绝对路径，不承诺自动恢复计算；核对后显式恢复或建立新任务。管理员丢失密码时，停止服务后执行 `reset-admin <已有管理员用户名>` 交互恢复。

## 环境与可复现命令

本次环境 Windows 10 19041、8 逻辑核、Python 3.8.3；FastAPI 0.115.6、Uvicorn 0.33.0、Argon2-cffi 23.1.0、psutil 6.1.1、numpy 1.24.4、pandas 2.0.3、openpyxl 3.1.5。完整依赖记录在 `outputs/workbench-local/requirements-lock.txt`。该旧 Python 组合仅为本机兼容验证；生产内网应另验受支持的现代 Python 与依赖，当前不能据此认定生产部署完成。

最终规模运行记录物理内存 17,088,425,984 字节；CPU 型号和 architecture 查询为空，未猜测补值。基准显式使用 workers=1、backend=python、禁用模型/工具；这与默认基础 profile 的 workers=2 是不同工况。配置摘要 SHA-256 在测量 JSON 中，输入准备/分析不因资源压力改变冻结配置或证据范围。

```powershell
$env:PYTHONUTF8 = '1'
$workbenchTests = @(Get-ChildItem tests -Filter 'test_workbench*.py' | ForEach-Object FullName)
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q @workbenchTests --junitxml=outputs/workbench-local/workbench-final.xml --tb=short
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q --junitxml=outputs/workbench-local/regression.xml --tb=short
.\outputs\workbench-local\venv\Scripts\python.exe -m build --wheel --no-isolation --outdir outputs/workbench-local/dist
.\outputs\workbench-local\venv\Scripts\python.exe -m pip install --no-deps --force-reinstall outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl
.\outputs\workbench-local\venv\Scripts\python.exe scripts/verify_workbench_installed.py --workspace outputs/wi-new --output outputs/workbench-local/installed-verification.json
.\outputs\workbench-local\venv\Scripts\python.exe scripts/workbench_benchmark.py --source --workspace outputs/wl-new --output outputs/workbench-load/benchmark-source.json --directory-files 1000 --sizes 10,100,1000 --trace-files 2
.\outputs\workbench-local\venv\Scripts\python.exe scripts/verify_workbench_inputs.py --workspace outputs/wia-new --output outputs/workbench-local/installed-inputs-new.json
```

原生后端对照需要显式配置本机已构建 DLL，避免把条件 skip 当成通过：

```powershell
$env:PERFSAGE_NATIVE_LIBRARY = 'F:\Pythonproject\PerfSage\build\perfsage_vnext.dll'
$env:PERFSAGE_INTERVAL_LIBRARY = $env:PERFSAGE_NATIVE_LIBRARY
$env:PERFSAGE_TRACE_LEXER_LIBRARY = $env:PERFSAGE_NATIVE_LIBRARY
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest -q tests/test_native_trace.py tests/test_native_library_discovery.py tests/test_interval_ops_vnext.py tests/test_trace_pipeline_vnext.py --junitxml=outputs/workbench-local/native-comparison.xml --tb=short
```

验收脚本拒绝复用已有测量工作区；再次执行请换新的短目录名。安装验收取消源码搜索路径，在 site-packages 中执行；通过 HTTP 提交真实合成 Trace、Fence 和启动分析，再与同一安装包的直接 facade 输出比较。排除仅 ID/路径/生成时间和访问投影，仍比较时间、根因顺序、覆盖、影响及证据。崩溃测试实际终止受管进程树，等待原引擎租约过期，再确认使用原 run/request/config/budget 恢复。

## 当前证据与限制

全仓回归实测 **2365 passed、38 failed、19 skipped**（2422 项、482.600 秒）。38 项在改造前 HEAD 与同一原生 DLL 环境逐项复现；没有新增失败 ID，也没有改冻结输出。分类、逐项原因与原生 DLL 摘要见 [回归失败核对](workbench-regression-audit.md)。后续工作台接口修复另跑有针对性的完整工作台回归，未重复整仓八分钟运行。既有 38 项包含真实实现缺陷及尚未判定的兼容差异，仍然是失败。

最终工作台回归 **129 passed、1 skipped，108.24 秒**，包含最终运维反馈、报告标签保留和进程峰值采集断言。唯一跳过为当前账号无创建 symbolic link 权限；真实 Windows junction 拒绝测试通过。全仓 19 个 skip 分别为 8 个可选 SciPy 后端不可用、10 个原生库未显式配置、1 个 symbolic link 权限限制，详细节点保存在 `regression-skips.json`。随后显式配置 DLL 的独立原生对照 **129 passed、6 failed、0 skipped，8.55 秒**；6 个 scheduler batch 测试在改造前 HEAD 全部复现（0.94 秒），失败断言首先出现原生 list 行与 Python tuple 行的返回类型差异，不推定后续断言全部正确。该接口兼容失败保留，未转换断言或更新基线。对应产物 `native-comparison.xml` 与 `native-baseline-failures.xml`，不能把这 6 项混入前一组 38 项或声称后端全部通过。

工作台回归与安装态的最终计数和结果在本页末尾执行记录及对应 XML/JSON；不能用 fixture 或 API 返回 202 替代后台执行结果。覆盖账号/项目隔离、Origin/CSRF、会话撤销、权限撤销竞态、幂等/修订冲突、目录和上传边界、不可变清单、部分失败、配额、预算、取消、真实 Windows 孙进程、失联恢复、迟到发布、分页、备份恢复和报告权限。

浏览器合成验收在独立临时工作区执行：两个主机名隔离 cookie 的会话只看到所属项目；实际 Trace 任务完成，刷新不重复提交；在线报告保留原首因“measure高负载”；报告链接降级明确；退出一个会话不影响另一会话。截图 `outputs/workbench-ui/verified.jpg`。浏览器文件选择器自动化阻塞且没有完成上传，**该浏览器步骤待人工验收**；HTTP 流式上传与后台准备由独立集成测试覆盖。临时服务已关闭，不作为正式用户服务。

最终安装包浏览器另验真实 500 帧合成任务的运维停止：提交原因后先显示“正在停止”，之后确认为“已取消”；登记进程身份不再存活，审计记录保存。弹窗内反馈不把停止请求当成已退出。截图 `verified-operator-stop-final.jpg`、`verified-final.jpg`，过程记录 `outputs/workbench-ui/operator-stop-verification.json`。最终包还执行了安装态权限、非法 ID、运维停止隔离及三份静态资产逐字校验，6 项均通过，记录 `installed-final-boundaries.json`。

## 安装态与故障矩阵执行记录

|项目|实际结果|证据|
|---|---|---|
|普通 Trace、Fence、Startup 的 HTTP→后台执行→直接 facade 业务对照|三类通过；保留根因、排序、范围、覆盖和影响|`installed-final-smoke.json`|
|多 Trace、目标/基线、外部指标、上传窗口 JSON/Excel|15 项通过；2 个不同内容 target、1 baseline、3 条真实外部 ms 指标匹配；Fence/Startup 各 JSON/Excel 全链路对照；缺字段、区间倒置和未登记来源拒绝|`installed-inputs-verification.json`|
|在线报告及下载|三类通过；Startup 安装资产 fallback 实际触发|同上|
|运行中取消→显式恢复|三类通过；原 run/request/config/budget 保持|同上|
|有效输入与 unsupported.bin 混合|三类通过；准备 partial、接受子集引擎完成、服务仍 partial|同上|
|真实杀 worker 树→待恢复→Scheduler stop/start→明确恢复|三类通过；真实租约等待 105.578 / 112.907 / 118.828 秒，小于固定 120 秒门槛；新执行 attempt=2|`installed-verification.json` 的 crash.cases|
|预算耗尽|通过；fragment 候选40、计划4、物化1、预算省略3，包含未物化异常1；下载保留 inventory/limitations/coverage|`installed-budget-verification.json`|
|真实已完成安装工作区的完整备份/新目录恢复|通过；身份和 evidence.scope 不变，21 份登记产物逐份 SHA-256 相同，会话清空、外部根清空|`installed-backup-restore.json`|

`completed` 表示本轮任务执行结束，不表示机制已全部验证。预算样例的源解析 `coverage.budget_exhausted=0`，片段预算另在 `budget_omitted_fragments=3`、`fragment_inventory.status=budget_exhausted` 与 limitations 中明确保留；报告下载没有抹掉此缺口。深度取证中间检查点崩溃尚未实际覆盖，当前 kill 用例限定取得真实引擎租约后的早期执行阶段。

安装验收过程中的失败原样保留：Fence 入口 asset_id 重复参数是实现缺陷，修复后真实 HTTP 复验通过；window_id 是工具使用了非公开字段，改用公开 row 后重验；第一次 lease 工具把派发耗时计入租约等待，拆开只读观测后在原门槛内通过；完整矩阵最后一个 Startup partial 的 worker 曾因并发 wheel 重装发生 ModuleNotFoundError，属于本次验收调度的环境错误，所有 worker 退出后固定安装再验通过。`installed-verification.json` 因最后这一项仍为 failed，不改写成整轮通过；三类 crash 的逐项通过和最终独立 smoke 的通过分别引用。还有两次未实际耗尽预算的合成样例，保留为工具样例失败，不能把其调用成功当成预算已验。

最终报告投影另修复路径样式名称误截短：name/title/resolved_title及函数名称数组保留原文，文件导航字段继续移除。真实安装态HTTP下载断言原首因名称、顺序与数值保留，原始analysis.json不变；记录 installed-label-boundary.json。随后再跑最终包三类执行、在线/下载、取消恢复及partial矩阵，记录 installed-final-smoke-latest.json。此前完整规模数据属于相同分析/调度代码，最后投影修复不参与该测量的查询路径。

最终复验命令（新短目录，勿并发重装正在执行的环境）：

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe scripts/verify_workbench_installed.py --workspace outputs/wif-new --output outputs/workbench-local/installed-final-smoke-new.json --skip-crash
.\outputs\workbench-local\venv\Scripts\python.exe scripts/verify_workbench_installed.py --workspace outputs/wib-new --output outputs/workbench-local/installed-budget-new.json --budget-only
```

以上 JSON/XML 均位于 ignored `outputs/workbench-local/`，未提交数据库、凭证、日志或 Trace。

最终安装包规模测量每档使用两个不同内容的合成 Trace，没有添加源码搜索路径；以下为当前版本实测，不是商用性能承诺：

|工作量|冷/暖端到端秒|冷/暖吞吐（帧/秒）|冷/暖采样树峰值 RSS（MiB）|冷/暖最大单进程 OS 峰值工作集（MiB）|
|---|---:|---:|---:|---:|
|20 帧|12.171 / 7.922|1.64 / 2.52|103.672 / 103.605|87.875 / 87.398|
|200 帧|17.281 / 15.610|11.57 / 12.81|143.566 / 149.953|144.332 / 149.852|
|2000 帧|164.688 / 141.594|12.14 / 14.12|842.500 / 919.055|870.148 / 930.039|

1000 文件目录：HTTP 接受 0.141 秒、后台准备 38.609 秒、采样树峰值 44.961 MiB；这是枚举/哈希接入测量。前台 1481 次查询 p95 0.032 秒。预先固定接受及前台 p95 均不超过 2 秒、选定来源/帧不遗漏、暖缓存命中；最终全部满足，冷解析命中0、每档暖解析命中2。完整 JSON `outputs/workbench-load/benchmark-installed-final.json` 含阶段 RSS/CPU/耗时、字节吞吐，以及各已观察进程 PID+开始身份的独立峰值。复现时去掉 `--source`，使用新短目录和单独输出文件。

早期源码规模记录仍保留 `benchmark-source.json`（2000帧冷185.078秒、暖173.015秒、树峰549.614/539.378MiB），运行早于 Windows 挂起启动修复，且源码/安装态的自动原生发现环境不同，不能将两组差异归因于某个修复或合并成一次结果。

采样树 RSS 是同时存活进程的采样合计，可能漏掉瞬时峰值，并会累计共享页；单进程 OS 峰值来自 Windows `peak_wset`，记录的是截至最后观察时该进程的系统高水位，两者不可相加。最后观察到退出之间的增长及完全没有观察到的短命进程仍可能漏计；本次没有独占整机。上传容量检查仍按 chunk 扫描受管目录，超大数量上传需后续优化与测量。证据查看器未配置时只提供登记范围/授权下载；未知范围不会伪装成已定位。真实模型、内部工具、真实/商用 Trace、内网证书代理、多机客户端、现代运行时兼容性均待真实环境验收。W07 不开放网卡或防火墙。

正式用户工作区的管理员初始化仍须用户在本机完成；此要求来自 [W06 任务约束](perfsage-workbench-tasks.md) 的“密码通过交互初始化处理，不打印可复用凭证”。实现和合成验收使用隔离工作区，不预置正式账号。

## A01—A12 对照

|验收|已执行证据|边界或仍待验证|
|---|---|---|
|A01 权限|Auth/真实 HTTP 负例、两个独立浏览器会话、运维停止不赋予报告读权|真实团队账号尚未建立|
|A02 接入|15 项安装态组合，目录/多文件、无业务标签、目标/基线、外部指标、JSON/Excel 两种窗口|浏览器文件选择器上传仍待人工操作验收|
|A03 异步|1000 文件延迟准备、前台 p95、真实后台执行中 UI 停止|负载是合成内容|
|A04 身份|幂等冲突、输入冻结/变化、公开 request 查找、取消竞态和迟到映射测试|交接竞态包含受控故障注入，不声称所有崩溃时点实测|
|A05 资源|公平队列、worker 限额、资源越限取消、不同规模冷暖缓存、进程树与进程级测量|未被观察到的短命进程可能漏计；没有独占整机|
|A06 恢复|三类真实杀树/租约/调度器重启/明确恢复、三类运行中取消恢复和部分失败|深度取证中间检查点阶段崩溃待验证|
|A07 文件|穿越/设备路径/UNC、实际 junction、上传中断/限额、容器预算、磁盘满注入、Excel 未登记引用拒绝|symlink 因账号权限跳过；未实际填满用户磁盘|
|A08 报告|三类在线与下载、iframe/direct CSP、文本转义、注册证据桥、下载权限|查看器未配置，真实线程/时间定位联调待验证；明确提供降级|
|A09 撤销|会话/密码/禁用、成员 CAS 与至少管理员、撤权/恢复主体、浏览器独立登出|真实团队运维场景待验|
|A10 生命周期|真实 Windows 孙进程、唯一锁/失联、端口占用后释放、实际21产物备份恢复|跨位置检查点自动继续未承诺|
|A11 兼容|三类安装 Web/direct 业务等价、源码 Startup HTML 四种输入逐字相等、HEAD 失败复现|全仓38项及显式原生6项既有失败保留|
|A12 安装|最终 wheel、三个静态资产逐字校验、Startup fallback 实际触发、无模型闭环|现代生产运行时和商用/内部工具待验|

因此交付实现与上述合成验收，不宣称已经满足完整团队发布条件或消除了全部历史缺陷。W06 正式本机试用尚待用户交互初始化账号；W07 实际内网部署尚未执行。

## 任务平台复查更新

后续用户已启动并登录本机服务，页面显示尚未加入项目。按其“类比成熟的平台查缺补漏”要求，修复准备中不能取消/运维停止、详情与新报告不自动刷新、重跑按钮缺失、成功后同表单重复提交建新任务等问题，增加有界执行尝试投影与停止/完成语义说明。完整对照及剩余缺口见 [平台查缺补漏](workbench-platform-gap-audit.md)。本次全工作台回归136 passed/1 skipped（123.11秒），新增重跑终态矩阵另作针对性复验；不是全仓或规模重测，原失败和测量仍按上文记录。

新 wheel 已构建，隔离安装到 outputs/workbench-platform-package 做验证，没有改正在运行的正式环境。需要用户等待后台任务结束后，在服务终端 Ctrl+C 停服，再执行下面两条命令、刷新浏览器；不要重做 init。

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe -m pip install --no-deps --force-reinstall outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service serve --port 8765
```

### 2026-10-07 工作台前端视觉调整

采用深色品牌栏、青绿色操作色、独立项目选择区与三步导航，统一输入、列表卡片、任务详情和对话框样式。保留现有控件 ID、请求契约和全部分析/统计行为；未修改 app.js 或分析规则。390px 窄屏实测长数据集 ID 换行，文档宽度 375px，小于视口 390px，无横向溢出。使用独立合成工作区 8766 核验登录、数据页、分析页、任务页与取消任务详情，未打开报告或提交真实数据。

验证：`outputs/workbench-local/venv/Scripts/python.exe -m pytest -q tests/test_workbench_web.py tests/test_workbench_app.py --tb=short --junitxml=outputs/workbench-local/workbench-ui-refresh.xml`，28 passed。截图位于 `outputs/workbench-ui/beauty-desktop.jpg`、`beauty-mobile.jpg`。重新构建 wheel 和 Linux HTTP 部署包；打包校验增加 style.css，避免遗漏样式升级。当前 ZIP SHA256 为 `10f047beb7936cdeec4b13f3aa0caee146e8b3f996dee5c874dbaceabbf801a2`（9 文件）。Linux 实际部署仍待公司环境验证；本地在运行的旧安装服务不会因重新构建而自动更新。

### 2026-10-07 本地安装服务升级记录

用户再次遇到 400M 文件超出限制，核对发现 8765 服务仍运行旧安装包，其 contracts.max_upload_bytes 为 268435456（256 MiB），而源代码/新 wheel 已为 1073741824。只读检查 service.sqlite 确认 jobs 表无记录后，停止已核对启动参数的旧服务，使用 `python -m pip install --no-deps --force-reinstall outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl` 更新现有 venv，再以原工作区启动 8765；未初始化或覆盖账号/项目。安装态常量确认 1073741824，健康接口 200，实际浏览器刷新后保留登录和原项目，并显示“单文件上限 1024 MiB；项目输入总容量 2.0 GiB”。截图 `outputs/workbench-ui/upload-limit-active.jpg`。未替用户重新上传真实 Trace，刷新后需重新选择文件。此记录 supersedes 上条关于本地旧安装仍未更新的状态；公司 Linux 部署仍待验证。

### 2026-10-07 大 Trace 内存失败与修复

旧安装态 426.5 MiB 输入成功上传后，parse stage_metrics 记录 MemoryError（其 str 为空），任务进程树采样峰值 1605.3 MiB，159.906s 后失败，analyzed=0。不是上传超限、没有帧或点位不匹配。原服务硬内存上限为 2 GiB；Windows 限制的是进程树提交内存，与采样 RSS 不完全相同，不能仅由 1605 MiB 推定机器物理内存耗尽。原失败判断和产物保留。

发现安装态 discover_native_library() 为 None，完整 Python 事件展开被启用；源码 build DLL 已旧于 native/trace_lexer.cpp，故重新编译当前代码到 outputs/workbench-local/perfsage_vnext.dll，并安装到 venv/Lib/site-packages/perfsage/perfsage_vnext.dll，安装态直接发现。未将 Windows DLL 放入 Linux 包。StageCache 写入与校验采用分块 canonical JSON，同样 ensure_ascii=False、sort_keys=True、allow_nan=False，维持字节、checksum、gzip-json/1 与全部缓存版本。移除大 JSON 字符串及 UTF-8 副本的常驻叠加，缓冲约 1 MiB（单个大字段仍受字段尺寸影响）；gzip-json 的暖读解码本身仍需物化事实，不声称已做到全部零拷贝。

失败投影通过公共 task_status 读取注册 analysis.json，MemoryError 类型产生 analysis_memory_exhausted，预算失败和普通失败分开；旧任务由接口只读补充诊断，不改旧判断。不发布失败结果为正常结果。覆盖只投影计数，不公开解析器错误中的私有路径。先临时准备 4 GiB 本机配置用于排障，未用它执行大 Trace；用户要求降低占用后恢复默认 2 GiB，并在此上限内完成以下复查，当前启动命令无 --deployment。

真实输入的冷复查 job-f5925941030b42eca45064fd2ceebf67：87.812s、进程树采样峰值 701.4 MiB，parse 25.440s，完成。暖复查 job-de4b0be3d91a409da62847ccf4912301：50.625s、684.2 MiB，parse cache_hit=True、5.598s，完成。与旧失败运行的采样峰值相比约降低 56%/57%；旧运行未分析完成，不能视作全输出前后等价对照。两次完成运行按 observation_id 的 result 完整相等、coverage 和 impact_attribution 相等；groups 除持久问题 ID/修订 ID 外相等。并行产出的 observations 列表位置有差异，不声称整个 JSON 逐字一致。40 observations、24 deep、16 normal controls，仅任务完成不意味着全部根因充分验证。新任务保留旧任务与其首次失败记录，未自动选择历史，未打开报告。

复现源码专项：设置 PERFSAGE_NATIVE_LIBRARY=outputs/workbench-local/perfsage_vnext.dll 后执行 memory-final-regression.xml 对应 11 个测试文件，191 passed/1 skipped，85.19s；唯一 skip 的旧测试只读取 PERFSAGE_INTERVAL_LIBRARY，补设该变量后单项 CPP/numpy 对照 1 passed（memory-native-skip-followup.xml），共 192 个不同测试通过。最终错误文案修改后 web 8 passed。早期 streaming 矩阵 3 个失败均保留于 memory-streaming-regression.xml：合成输入 39.1 MiB 误设 >40 MiB 的验收门槛，以及两条要求必须调用整串 encode 的旧实现细节断言；修正输入至 41.1 MiB 和实现调用断言，保留原 canonical 字节/校验/warm 行为验收。没有重建冻结输出。

独立安装态序列化命令：`outputs/workbench-local/venv/Scripts/python.exe scripts/benchmark_stage_cache_serialization.py --output outputs/workbench-local/serialization-memory`。43,092,000 字节 canonical 内容 checksum 一致；旧临时分配 87,534,236 字节，新 1,507,259 字节；采样进程树峰值 91,897,856 / 27,029,504 字节，用时 0.748 / 0.891s。这只是共用字符串引用的序列化测试，不能代替端到端真实 Trace 测量，流式编码存在 CPU 开销。Python 3.8.3 x64 / Windows，RSS 采样不是精确提交内存峰值。

产物：outputs/workbench-local/memory-diagnosis.json、serialization-memory/results.json、memory-final-regression.xml、memory-native-skip-followup.xml、outputs/workbench-ui/memory-optimized-completed.jpg。Linux 文档补上本机编译原生库的方法；Linux、其他规模/内容 Trace 的峰值及既有全仓/原生兼容失败仍另行验收，不以本次通过抵消历史失败。部署包重新构建，未包含真实 Trace 或私人配置。

### 2026-10-07 工程平台界面简化

用户反馈平台 AI 味过重。移除英文装饰标题、宣传文案、步骤编号、P 字母徽标、共享空间标签和重复工作台标题；统一为低饱和蓝灰、4px 圆角、无阴影、紧凑页签和分隔线列表。登录页直接展示账号表单，数据页解释具体操作。报告/JSON 下载前置到任务详情顶部，资源原始 JSON 使用 details 默认折叠，不改变任务、报告、证据与覆盖语义。执行阶段仅显示实际阶段，不添加虚构进度或剩余时间。静态 HTML/CSS/JS 已同步到当前安装服务，无需中断后台分析或重启；重新构建 wheel 与 Linux 包。web 静态与实际 JS 行为 8 passed。真实浏览器验证当前服务已生效、输出文件入口可见且执行资源折叠，390px 视口文档宽度375px无横向溢出。截图 outputs/workbench-ui/plain-task-detail.jpg。未提交任务、未取消运行、未自动打开报告；业务结果与历史记录不变。


### 2026-10-07：统一历史任务首页

- 登录后默认显示全站历史任务，按创建时间和任务 ID 倒序分页；不再要求创建或选择项目。新建分析提供已有数据选择和新 Trace 导入入口。所有登录用户继续共享访问，操作人审计、CSRF、会话检查保持有效。
- 新增经过认证的 `/jobs`、`/datasets`、`/profiles`、`/roots` 读取接口，以及需要 CSRF 的 `POST /workspace`。工作区 ID 保存在既有 settings 表；首次使用在 BEGIN IMMEDIATE 事务内复用最早的现有归档，空库只建立一次共享工作区。重复访问、多个账号并发访问不重复建立。没有移动资产、修改旧任务判断或改变历史运行选择。
- 新上传使用固定工作区；选择旧数据时由数据的 project_id 自动路由到原归档范围，保留原分析配置与执行工作区约定。不同旧归档的数据联合提交仍须分别分析（前端明确报错，后端保留同范围验证），不通过迁移或复制大型 Trace 绕过此约束。模型、分析规则、缓存版本未修改。
- 旧报告在线证据下载使用报告所属任务的 project_id，避免汇总页面误用当前上传工作区。历史分页去掉前端 200 条截断并保持倒序、去重；查看任务不会触发重新分析，报告不会自动打开。
- 验证：`PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_app.py tests/test_workbench_auth.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/portal-home-regression.xml`：44 passed。
- 下游：`PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_web.py tests/test_workbench_execution.py tests/test_workbench_artifacts.py -q --junitxml=outputs/workbench-local/portal-downstream-regression.xml`：27 passed（与上一组重叠 8 项）。新增合成验证涵盖多归档分页、未登录拒绝、CSRF、空库并发建立、持久身份、旧数据自动路由、跨归档拒绝和 250 条前端历史保留。
- 已确认本地无活动任务后，安装新 wheel 并重启 8765 服务。安装文件与源文件逐字节相同，health=ok，原有 5 条任务保留，原生 DLL 仍可发现。浏览器验证默认历史页、新建分析、既有报告下载链接；没有提交真实 Trace 新分析或自动打开报告。
- 交付：outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl 与 outputs/workbench-local/perfsage-linux-http.zip；ZIP SHA256=3ed1b10aea6c06f28f94b123c64c8286df92040375d3f78adefda48eeb66864f。Linux 内网部署仍待真实环境验证；全仓既有失败未通过更新冻结基线消除。


### 2026-10-07：分析配置的对外名称

默认配置统一显示为“默认分析”，不在用户选项中区分有无模型。前端兼容旧名称“基础规则（无模型）”，仍提交原 profile_id；新初始化配置使用新名称，已有配置不重建、不修改 config/revision/历史任务。basic_profile 只将全局旧名称或新名称视作默认配置，避免同名项目配置阻止建立全局默认配置。

验证命令：PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_cli.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/profile-label-regression.xml；11 passed。浏览器已确认显示“默认分析”，本地安装态静态文件同步，无需重启或重跑分析。wheel 与 Linux HTTP ZIP 已更新，ZIP SHA256=be1088d7a574c72b8ebd85ed365efd721e2d127db7c3803376edb7b183c284b6。

这次只修改产品显示名称；默认后台配置仍未启用 LLM，未配置模型服务，也未将规则分析宣称为实际模型调用。真正启用模型须配置既有模型服务并单独验证调查行为。


### 2026-10-07：Codrax 槽位与实际占用展示

首页新增 Codrax 槽位面板，登录后通过 GET /api/workbench/v1/codrax/slots 读取，随现有前台 4 秒、后台 15 秒轮询刷新。槽位来自既有 profiles.config 中 codrax.executables，以及活动任务冻结 configuration 的执行器列表；没有读取私人外部配置、执行 Codrax 或改变模型启用状态。

新模块 workbench/codrax_status.py 只负责配置与进程事实的只读投影，未改分析规则、缓存版本、委托准入、进程调度或槽位资源预留。先校验服务 worker 的 PID 与创建时间身份，再观察其子进程的注册执行器路径、cwd 和参数固定前缀；普通规则解析进程不算 Codrax 占用。解释器执行器须匹配固定调用前缀，以免共享 Python 被误判为工具执行。停止请求仍有工具进程时保持占用；恢复待确认、PID 复用、权限不足、同路径多槽位无法区分时显示未知。确认的占用返回关联任务 ID，可直接查看详情。

状态包含 busy（分析运行占用）、idle（工作台空闲）、unknown（占用状态未知）、disabled（未启用）、unavailable（不可用）；无配置与配置读取不完整分别说明。API 不返回 executable/cwd/命令行/配置凭证，仅返回槽位名称、不可逆配置身份、状态、配置 ID、任务 ID 和采样时间。网络读取失败会清除旧槽位展示并明确无法确认占用，不沿用旧空闲状态。

范围限制：这属于工作台持有的分析进程树采样，不宣称整台服务器或外部 Codrax 服务全局空闲；独立启动的 Codrax 不在此次关联范围，短暂调用可能落在采样间隔内，也不是排他槽位锁或排队预留证明。真实 Codrax 尚未在该服务注册，当前页面显示“当前未配置 Codrax 槽位”。没有将未配置假装为空闲或模型已启用。

验证：PYTHONPATH=src outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_codrax_status.py tests/test_workbench_app.py tests/test_workbench_web.py -q --junitxml=outputs/workbench-local/codrax-slot-regression.xml：36 passed。最后配置身份校正后，槽位与前端专项复跑 13 passed，产物 codrax-slot-final-regression.xml（与前组重叠，不累加）。合成矩阵覆盖无配置、空闲、普通分析不占用、实际工具运行、停止中未释放、终止后释放、未知与歧义、缺文件、禁用、坏配置、读取失败和认证保护；实际启动短时 Python 子进程验证同解释器参数区分及 PID 身份校验，没有调用真实模型。

确认无活动任务后更新 wheel 并重启本地 8765 服务，安装文件与源文件一致，health=ok、原生后端可发现。浏览器确认槽位面板与原历史任务共存，截图 outputs/workbench-ui/codrax-slot-status.jpg。没有重跑真实 Trace、自动打开报告、修改历史结论。Linux HTTP ZIP 已更新，SHA256=0d7e29b2e851286c67b35b862c591accab1b307eb2f43f296397e792ea1a9541；真实 Codrax 接入及 Linux 进程权限/终止关联待真实环境验证。


### 2026-10-07：补齐已安装 Codrax 的发现

用户指出现有 Codrax 未展示。查明服务环境 PATH 中存在 Codrax，但默认 profile 的 codrax.enabled=false、executables=[]；上一版只投影已登记执行器，错误地将“未登记”展示成没有 Codrax。现补齐服务 PATH 的只读发现，使用 shutil.which('codrax') 与文件存在性检查，不执行工具、不读取 provider 私人配置、不自动启用或修改分析配置。与登记执行器按规范化可执行路径去重。

发现项显示“已发现，未接入分析”，附独立运行/当前无运行进程/运行状态未知；只读进程名称与精确 exe 路径，不读取独立进程的命令行。权限不足保持未知，同名不同路径不误认。已登记槽位仍通过工作台进程身份与工具参数关联占用任务，独立进程不冒充分析任务占用。发现范围为运行服务自身的 PATH，其他机器或不在此环境的安装仍须登记。

测试：codrax-discovery-regression.xml：17 passed（槽位与前端）；codrax-discovery-api-regression.xml：23 passed（API）；codrax-discovery-process-regression.xml：10 passed（与前组重叠 9 项）。覆盖未登记工具发现、空闲/独立运行/未知、配置不改写、重复发现去重、同名异路径与权限拒绝。未执行真实 Codrax 分析。空闲服务已更新安装并重启，安装文件与源码匹配，health=ok，当前实际发现 1 个环境槽位。

wheel 和 Linux HTTP ZIP 已同步更新，ZIP SHA256=15d79527bc701eaf707e2a670e8bfa7e142facad0cf8bd35b51f04b02d80b38f。浏览器结果见 outputs/workbench-ui/codrax-discovered-status.jpg；Linux PATH/权限与真实工具接入仍待实际环境验证。


### 2026-10-08：Codrax 槽位改为分段色块

用户要求去掉常驻状态文字，使用类似繁忙程度的颜色条块。槽位保留名称，状态改为八段指示块：busy 橙色实块、idle 淡绿、环境发现但未接入为蓝色虚线、独立运行黄色、未知灰蓝斜纹、禁用灰色、不可用红色斜纹。状态详情进入 title/aria-label；配置数量和采样文字仅屏幕阅读器可读。占用时“查看任务”保留，任务 ID 放入提示。读取失败显示未知斜纹，避免以空白或旧空闲状态冒充可用。

色块是离散状态指示，不表示实时利用率百分比或剩余容量；没有改变槽位发现、配置、进程事实查询或分析执行。前端 DOM 行为测试 8 passed，产物 outputs/workbench-local/codrax-color-block-regression.xml，实际浏览器截图 outputs/workbench-ui/codrax-color-blocks.jpg。安装态静态资源已同步，无需重启服务或重新分析。

wheel 和 Linux HTTP ZIP 已更新，ZIP SHA256=46dd3175f9649ae353e3f16aa7bb718c7bf23c9f0aa37649a35480f5a571ca3e。当前实际槽位为已发现但未接入，使用蓝色虚线块显示，未伪造繁忙度。Linux 与真实模型调用验证范围维持此前说明。


### 2026-10-08：槽位统一绿闲红忙

按用户澄清，槽位空闲统一绿色，繁忙统一红色。PATH 发现的 Codrax 无进程时同样显示绿色，独立运行同样红色；是否接入分析仍在悬停与无障碍说明中保留，不再影响其运行状态颜色。未知继续灰色斜纹，不转为空闲。仅修改视觉映射，未启用模型或改变查询/统计口径。

前端测试 8 passed（codrax-red-green-regression.xml），覆盖已登记占用及发现项空闲/独立运行映射。安装态静态资源已同步，浏览器核对实际当前 slot-idle 背景 rgb(53,165,104)，截图 outputs/workbench-ui/codrax-green-idle.jpg。wheel 与 Linux HTTP ZIP 已更新，ZIP SHA256=7df7d0f7beea13b54d3f1e587243e3972632e7824c97ad551bfb023ffb92d48f。


### 2026-10-08：每个 Codrax 一个块并绑定实际执行槽位

用户明确一个 Codrax 代表一个槽位，不使用模拟繁忙度的八段条。前端改为每个槽位一个色块：空闲绿色、实际执行红色；未知/禁用/不可用保持有区别的灰色/斜纹状态，避免未知变为空闲。槽位名称及悬停说明、占用任务详情入口保留。一个执行器仅生成一个块，不生成虚构利用率段。

核对 runner 的 ThreadPoolExecutor，每个 endpoint 从共用 queue 领取单帧任务；先前仅按 exe/cwd/参数推断，在同 exe 多槽位或 runner 实际 cwd 回退到 Trace 目录时可能无法关联。现新增独立 codrax_runtime.py：Popen 创建后记录 endpoint_id、PID 与创建时间到该调用目录 codrax-runtime.json，communicate/取消/超时结束时清理。监控失败不影响执行、取证、结果准入或 cache 命中；未改既有分析/统计/委托预算和缓存语义版本。没有引入新的全局槽位锁、改变运行并发或将排队视为占用。

工作台投影只读取对应 job 注册 engine_run_id 下的受限 telemetry 文件，再与该任务身份校验过的实际进程树核对。记录匹配时以 endpoint_id 确认具体槽位，共用同一个程序仍可一红一绿；进程已退出或 PID 身份不同不接受旧记录。旧执行器无 telemetry 时保留原进程探测兼容，歧义保持未知，不虚构具体槽位占用。PATH 发现但未登记项仍展示实际进程空闲/运行，未擅自启用其分析配置。

验证：codrax-slot-binding-regression.xml：51 passed（槽位、UI、vnext Codrax、Codrax 执行），codrax-slot-scheduler-regression.xml：35 passed（工作台调度与执行）。新合成测试覆盖两个配置槽位、一红一绿切换、相同 exe 与参数通过执行记录区分、实际进程退出后释放、状态身份稳定、遥测失败不改变执行及异常清理。真实 Codrax/模型行为仍待接入后验收；没有提交真实 Trace 分析或修改冻结输出基线。

确认本地无活动任务后更新 wheel、重启服务，安装文件逐字节匹配，health=ok。实际页面当前一个已发现 Codrax 对应一个绿色块，截图 outputs/workbench-ui/codrax-single-slot.jpg。原任务、报告及私人配置未改。核心 runner 增加监控代码，既有 engine revision 自动校验会识别代码变化；旧引擎任务续查仍遵循版本检查，不绕过身份契约，可明确重新分析。

Linux HTTP ZIP 同步更新，SHA256=2a7f1ba8ddb7bc409d9749705a2c387ab69c1a0fbac2baaeb1c62a7e92a18291。Linux 多执行器真实调度、进程权限与崩溃记录状态待实际部署验证。

### 2026-10-08：参照 Dagster 改造运行工作台

首页改为紧凑任务表格，展示状态、Trace、提交人、提交时间、实测耗时与操作；保留全局历史和单一“新建分析”入口。搜索 Trace、任务 ID、提交人及状态筛选在服务端执行，沿用游标分页，SQL 通配符按字面匹配。不暴露原始请求、配置或路径；缺失耗时显示未知。报告下载只使用注册产物地址。

任务详情改为右侧抽屉，报告与输出文件先显示，执行阶段、资源和尝试记录在下方。取消、恢复和重新分析沿用既有调度及幂等入口，收进“更多”。过滤使用查询版本防止迟到响应覆盖；关闭详情使旧响应失效。Codrax 保留每个实际槽位一个绿闲红忙色块。未启用模型或提交新分析，没有修改分析规则、输出或冻结基线。

验收（Windows、Python 3.8.3 x64，仓库根目录执行，Python 使用 outputs/workbench-local/venv/Scripts/python.exe）：

- `-m pytest tests/test_workbench_web.py tests/test_workbench_app.py --junitxml=outputs/workbench-local/dagster-ui-final-regression.xml`：31 passed、1 failed。唯一失败为新测试将现有校验状态码 422 误写成 400；修正测试预期后重跑 `tests/test_workbench_app.py::test_run_table_metadata_and_server_side_filters`，dagster-ui-filter-followup.xml 为 1 passed，共 32 项通过。保留首次失败产物。
- `-m pytest tests/test_workbench_artifacts.py tests/test_workbench_execution.py --junitxml=outputs/workbench-local/dagster-ui-downstream-regression.xml`：19 passed，验证执行与报告产物链路。
- 实际浏览器：全部状态 5 条、已完成 3 条；详情显示原报告及资源；已取消任务菜单显示恢复与重新分析。未触发执行或自动打开报告。390×844 窄屏 document.scrollWidth=390，850px 表格可内部滚动，检查后恢复默认视口。截图位于 outputs/workbench-local/dagster-ui-home.png、dagster-ui-detail.png、dagster-ui-mobile.png。

确认无活动任务后更新 wheel 与安装态、重启服务。app.py 与三项前端资源逐字节匹配，health=ok，校验见 outputs/workbench-local/dagster-ui-installed-check.json。原任务、报告与配置保留。Linux HTTP ZIP 同步更新，SHA256=2196b2d14abea33f7ceecdbf94ddb7ac0fe4532c90f37ff35e286dde72bb2da0。Linux 实际部署与真实 Codrax 多槽位行为仍待环境验收；本轮未复跑全仓或宣称历史失败已消除。

### 2026-10-08：Codrax 侧边折叠面板

用户要求多个执行器放入侧边折叠面板。将顶部槽位区域移到左侧原生 details 面板，展开为两列方框网格，多项自动换行并在侧栏内滚动；收起为窄条，主内容跟随释放宽度。每个方框表示一个执行器，空闲绿色、实际运行红色，名称保留；未知/不可用保持灰色或斜纹，占用任务详情按钮沿用原入口。没有新增虚构槽位或修改发现、运行记录、调度及分析契约。

运行 `outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_web.py --junitxml=outputs/workbench-local/codrax-sidebar-final-regression.xml`，8 passed，包含三个执行器一忙两闲、重复刷新不累加方框、未知与读取失败处理。浏览器验证实际一个绿色框、展开和折叠；390px 窄屏收起状态 document.scrollWidth=390，随后恢复默认视口及展开状态。截图 outputs/workbench-local/codrax-sidebar-open.png。真实多槽位模型调用仍待配置后验收。

已同步安装态静态资源，无须停止分析服务；逐字节匹配源码，health=ok。wheel 通过 setuptools.build_meta.build_wheel 离线重建（pip wheel 等待无进展已取消），日志 codrax-sidebar-build.log；Linux HTTP ZIP 已更新，SHA256=77deec6e6051d42166fa3c76edf192ce5761634dfd1838fe08a8929b5a2c7fca。

### 2026-10-08：数据来源入口与版本工具契约

用户确认内部版本工具尚未实现，先定义契约。数据页增加接入方式选择：上传文件、共享目录、按版本获取；上传/目录沿用已有接口和准备流程，按版本获取明确显示尚未接入，输入与查询按钮禁用，不发出虚假查找请求。共享目录为服务端登记根，Linux SMB/NFS 需先挂载；当前不直接支持 Windows UNC。没有更改历史数据或自动提交分析。

新增 docs/workbench-version-source-contract.md 与 version_source_contract.py：版本号/过滤字段、稳定分页快照、显式候选选择、对象 revision/size/SHA-256、下载流和 receipt，拒绝路径/URL/任意指令及缺失身份，区分 not_found、ambiguous 和服务失败。元数据 receipt 不等于内容校验。后台下载、超时/取消、恢复及作业接线列为工具实现后的验收要求，本轮没有声称它们已接通。

命令：`outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_version_source_contract.py tests/test_workbench_web.py tests/test_workbench_inputs.py --junitxml=outputs/workbench-local/data-source-contract-regression.xml`：69 passed、1 skipped（当前 Windows 账号不能创建符号链接），无失败。合成测试覆盖多候选、显式选择、未找到/歧义、分页消息、缺失内容身份、重复 ID、非法名称/字段、内容变化、续传 offset 及来源 UI 切换。未访问真实版本系统或共享挂载。

浏览器验证三种入口，当前无登记共享根因此目录提交禁用，版本查询明确禁用；截图 outputs/workbench-local/data-source-version.png。安装资源与源码逐字节匹配，无须重启；wheel 与 Linux HTTP 包同步更新（含共享目录部署说明），ZIP SHA256=6bc9c5d031f09f0992efd6148887084c3cd4270bce30b1a34f257c03047a6edb。工具真实查询/下载、后台接线与 Linux 共享目录环境待实现和部署后验证。

### 2026-10-08：Codrax 页签、边框状态与分析速度

根据用户最新要求，移除 Codrax 侧栏，改为与“运行记录”“数据”并列的第三个页签。执行器卡片白底：空闲绿边框和“空闲”，繁忙红边框和“正在运行”；未知/禁用/不可用保留区别。名称、关联任务入口与自动刷新沿用原逻辑，多卡片自动换行。当前实际发现一个空闲工具，未擅自启用模型。

新增 EndpointProgress 监控：每个实际 vnext Codrax endpoint worker 独立写一个小型原子进度文件，以服务 worker PID/创建时间绑定注册 engine_run_id。只在 _execute 返回有效结果后计成功调用；失败单独计数，取消与缓存命中不计入速度。按秒聚合并仅保留最多 61 个时间桶，存储及读取有固定上限，不复制 Trace。速度为近 60 秒完成调用数除以窗口时长（运行不足 60 秒时按实际已运行时长），换算成次/分钟；这只是执行吞吐，不表示已证明根因数量。

只对身份验证通过、当前由该执行器实际占用的作业展示速度。首次成功调用前、没有监控的旧运行、PATH 工具独立运行、未知/失效/损坏记录均显示“暂无数据”；有有效历史计数但最近窗口未完成调用时可显示 0。不同 endpoint 的计数独立；并发作业占用同一已知槽位时合计各作业吞吐，任一缺计数则不虚构完整速度。监控写入失败不改变执行结果、取消、缓存、优先级、首因或影响统计。

验收（仓库根目录、现有安装态 Python）：

- `outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_codrax_status.py tests/test_workbench_web.py tests/test_vnext_codrax.py --junitxml=outputs/workbench-local/codrax-tab-speed-regression.xml`：54 passed。
- `outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_codrax_execution.py tests/test_workbench_execution.py --junitxml=outputs/workbench-local/codrax-tab-speed-execution-regression.xml`：18 passed。
- 补充 endpoint 计数隔离后单项重跑 `tests/test_workbench_codrax_status.py::test_endpoint_speed_uses_completed_calls_in_window_and_owner_identity`：1 passed，产物 codrax-tab-speed-isolation.xml，与前矩阵重叠。验证窗口衰减、失败/取消排除、最多 61 桶、进程身份过期、损坏记录不填零、多卡片状态及速度文案。

浏览器验证第三页签、空闲卡片背景 rgb(255,255,255)、边框 rgb(53,165,104)，sidebar=0；390px 窄屏文档宽度=390，检查后恢复默认视口。截图 outputs/workbench-local/codrax-tab-speed.png。没有调用真实模型，多 Codrax 实际速度及 Linux 进程权限仍待真实环境验收。

确认本地无活动任务后更新 wheel、重启服务。六项相关安装文件与源码逐字节一致，health=ok，见 codrax-tab-speed-installed-check.json。旧任务/报告/私人配置保留，冻结基线未更新；runner 增加监控代码会被既有 engine revision 校验识别，旧任务续查保持版本检查，不绕过兼容边界。Linux HTTP ZIP 已更新，SHA256=72618e5755882e570df829f15faf8294dc25130d5cf4aeb7ab959169868a97fe。

### 2026-10-08：门户品牌统一 Codrax 与卡片图标

用户要求对外统一 Codrax。门户浏览器标题、页头、登录页和面包屑替换品牌名称；每个实际执行器卡片增加本地 CSS 芯片 C 图标（装饰性 aria-hidden），保持白底、绿/红边框、状态文字、运行速度与任务入口。没有引入外部资源。内部 API、数据 schema、报告消息协议与已有存储身份不改名，不更改分析输出。核对共用报告模板/渲染入口没有固定的可见 PerfSage 品牌文案，不改写历史报告或技术标识。

前端回归 `outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_web.py --junitxml=outputs/workbench-local/codrax-brand-icon-regression.xml`：8 passed。实际浏览器显示 Codrax 工作台、Codrax 页头/面包屑和芯片图标；截图 outputs/workbench-local/codrax-brand-icon.png。静态资源已同步安装，无须重启服务；wheel 和 Linux HTTP 包已更新，ZIP SHA256=8cc23d6a0b7619d63b750825c68e12544f9d6b2aac3da765643704e31c4d9570。

### 2026-10-08：默认接入 Codrax

按用户明确要求，服务启动时将 Codrax 接入默认分析 profile：优先保留该 profile 已有执行器、参数、工作目录、预算和运维 semantic_version；未配置执行器时发现服务 PATH 的 codrax，使用已有 request/htrace/root-causes-out 契约登记。默认启用不意味着每个帧都外调，实际委托仍遵循现有调查资格与预算。其它配置及已经冻结的任务不改写；旧任务重新执行仍使用原冻结请求，新建分析使用更新后的 profile revision。

新增 default_codrax.py 管理默认 profile 注册与准入检查，CLI 在启动组合入口调用。服务 settings 记录哪些默认 profile 必须接入，工具缺失/配置失效时新默认分析返回 503/codrax_unavailable，历史、上传和报告入口仍可访问，不以纯规则运行冒充默认接入。重复启动无 profile 修订增长或重复端点；工具更换可更新自动指纹，已有运维版本号保留。自动指纹仅覆盖 binary/参数，provider 私人配置变化须运维显式修改 semantic_version，不读取/重写工具私人配置。

实际 Codrax --help 探测 exit=0，确认 --request、--htrace、--root-causes-out 均支持；没有调用模型或提交真实 Trace。无活动任务时更新安装包并重启，本地默认 profile codrax_enabled=true、一个执行器、revision=2；页面显示已登记 Codrax 01 · 空闲。源码 default_codrax.py/cli.py/app.py 与安装态匹配，health=ok，记录 codrax-default-installed-check.json，截图 codrax-default-connected.png。模型服务鉴权与有效调查行为待后续真实任务验收。

测试：`outputs/workbench-local/venv/Scripts/python.exe -m pytest tests/test_workbench_default_codrax.py tests/test_workbench_cli.py tests/test_workbench_app.py --junitxml=outputs/workbench-local/codrax-default-regression.xml` 首轮 30 passed、1 failed（新测试用 error_code 匹配 Exception 文本，实际为中文 message）。修正仅测试断言，四项默认接入测试重跑 4 passed（codrax-default-followup.xml）。补充 HTTP 准入与冻结配置测试单项 1 passed（codrax-default-admission.xml）。共 32 项不同测试通过；首次失败产物保留，未改冻结基线。覆盖自动发现、注册优先、重复启动、工具升级/缺失、配置保留、缺工具拒绝入队与就绪后冻结接入配置。

wheel 和 Linux HTTP ZIP 更新，含默认接入部署说明，SHA256=d7af7d18542e8c20d52da11011d2bbaae4baac0d0e994b832a533efcce6aa67a。服务器需运维安装兼容 Codrax 并完成模型连接配置；真实 Linux 接入仍待部署验收。

### 2026-10-08：导航名称最终确认

按用户最新选择，导航统一为“任务管理 / 数据接入 / Agent监控”，页面标题及 Agent 页无障碍标签同步。仅调整文字，功能与内部 ID 不变。前一步页签文字回归 portal-tab-labels.xml 为 8 passed；最终 Agent监控 名称以实际浏览器验证，截图 outputs/workbench-local/agent-monitor-label.png。安装资源、wheel 和 Linux HTTP ZIP 已同步，最终 ZIP SHA256=df6aa8d1a7e2f6ac61f31255458a8a3ae6702de225b6a9905163e957913bf275，无须重启服务。

### 2026-10-08：圆润机器人图标

按用户选择的 1 号参考风格，用本地 CSS 制作白蓝配色、圆润立体机器人，替换 Agent 卡片原有 C 芯片图标；未复制或下载商业图库资产。装饰元素标记 aria-hidden，状态边框、状态文字及实际调用速度仍沿用原有调度投影。实际浏览器已检查图标、卡片间距及空闲状态，截图 outputs/workbench-local/agent-robot-icon.png。仅修改 app.js 图标 DOM 与 style.css，未改变分析或调度行为；安装态静态资源已同步，无须重启。wheel 构建日志 agent-robot-icon-build.log，Linux HTTP ZIP SHA256=6a64e9836d6c50ad52985f6f7311b1b6d6849dfe7f4cd213de85554a04560582。

### 2026-10-08：悬浮操作助手与参考速度

已新增右下角悬浮助手，模型只选择受限意图，程序校验并调用既有查询或提供任务变更按钮。复用分析 profile 的 llm HTTP 模型配置，当前本地尚未登记该对话端点，因此明确提示并使用常用导航指令。速度缺测时展示 1.0 次/分钟（默认参考），实测 0 不覆盖，不改变分析统计。49 项相关回归通过（assistant-final.xml），浏览器实际自然语言查询定位到已有失败任务；未提交或重新运行真实分析。服务已重启，安装资源、wheel、Linux 包已同步。完整契约、失败记录与真实模型验收边界见 workbench-assistant.md。

### 2026-10-08：助手模型改为部署文件配置

按用户要求，通过既有 --deployment 文件入口读取 assistant_model，无需 add-profile 或数据库写入。文件配置优先，明确 enabled=false 时不回退 profile；旧部署缺少该字段时兼容原 profile 接入。启动时校验唯一 HTTPS 端点、环境密钥名及最多 20 秒超时，错误拒绝启动。HTTP 路由仅使用加载后的窄模型配置，不改变 Trace 配置或历史任务。Linux render 默认生成关闭状态，包内新增 deployment-assistant.example.json 本机模板；内网只合入模型字段，保留实际 IP 的访问配置。密钥仍由服务环境注入，不出现在网页。

回归 64 passed（assistant-file-config-followup.xml），Linux 配置生成 10 passed（assistant-file-linux-render.xml）。初次命令误写不存在的 test_workbench_linux_bundle.py，0 tests ran，产物 assistant-file-config.xml 保留；改用实际 test_workbench_linux_deploy.py 验证，未修改冻结基线。安装态文件与 wheel 同步，模板加载返回明确关闭状态；现有服务未配置真实模型，不启动模型调用。修改部署文件需重启以加载新设置。构建日志 assistant-file-build.log，Linux HTTP ZIP 共 10 文件，SHA256=460963639a7570f9b04304a6196132f87de620341393a1b30a83e7393e74fc77。真实模型、公司 Linux 部署仍待提供环境验收。

### 2026-10-08：非 RFC1918 公司 IPv4 部署入口

用户确认公司服务器使用7.x地址。render.py 新增显式 --allow-company-ip，生成 allow_company_http=true；后端 deployment.py 和 verify.py 同步接受运维指定的非RFC1918公司IPv4。默认RFC1918校验保持，准确Host/Origin与端口、登录/CSRF、回环监听和防火墙行为不变；回环、链路本地、多播、保留地址、0/8及IPv6仍拒绝。此选项不代表程序验证网络隔离或开启公网服务。

`python -m pytest tests/test_workbench_deployment.py tests/test_workbench_linux_deploy.py -q --junitxml=outputs/workbench-local/company-ip-regression.xml` 为54 passed，覆盖7.x、100.64.x、80/8080端口、未显式启用拒绝、错误标记组合与非法地址、真实HTTP Host拒绝。仅用合成IP和TestClient，未访问实际公司服务器。安装态deployment.py与wheel已同步，构建日志company-ip-build.log，Linux包已重建；Git同步部署需同时重建安装wheel，不能只改render.py。现有本机配置不使用新选项，无需重启本机服务。

### 2026-10-08：Linux 单命令安装启动入口

新增deploy/workbench-linux/start.py，复用render.py、install.sh、已安装Store/CLI和systemd，不复制模型配置或分析规则。Git首次部署自动构建唯一wheel；预构建ZIP直接使用已有wheel。支持显式公司IPv4、端口、Codrax路径、离线wheelhouse和Nginx包含目录。首次交互设置账号，不设默认密码；完整既有安装只启动，残缺安装、不同IP或不同Nginx配置拒绝覆盖，已有不同Codrax不自动替换，文件比较以流式SHA256完成。Codrax固定安装路径纳入新systemd单元PATH。此入口不自动升级、备份恢复或安装发行版系统依赖，不访问私人配置，也不改防火墙。

`python -m pytest tests/test_workbench_linux_start.py tests/test_workbench_linux_deploy.py -q --junitxml=outputs/workbench-local/linux-one-command-followup.xml` 为25 passed。模拟完整首次构建/安装/初始化/Nginx/启动命令路径与重复运行不构建、不初始化、保持旧配置，验证IP变化及残缺状态、配置碰撞拒绝。首次24 passed/1 failed（Windows模拟测试未将Python3.8开发环境模拟为目标3.10），修正测试环境后通过，初始产物linux-one-command.xml保留，未改冻结分析基线。启动器--help已检查，Linux ZIP加入start.py。没有实际Linux服务器，真实sudo/systemd/Nginx/pip/Codrax及公司网络仍需现场验收；不能将模拟通过表述为一键部署已经成功。

### 2026-10-08：个人账号部署与后台运行

用户个人Codrax不能由root访问。新增start_user.py，以当前普通账号构建、安装、初始化和运行，保留UID、HOME及环境，不使用sudo/Nginx/系统级systemd，不复制私人二进制。程序、数据、TMPDIR及构建中间文件落在指定--data-dir的大容量目录；失败保留产物。CLI新增显式--listen-ip，必须有匹配的精确Host/Origin配置；默认仍回环。新增--codrax-executable/--codrax-cwd只用于尚未登记的默认槽位，不覆盖已有配置或历史请求。应用构建也纳入scheduler finally关闭边界。

--background在交互初始化后以start_new_session、关闭标准输入、重定向service.log运行，保存进程启动身份；--stop核对/proc启动身份和命令工作区，再SIGTERM触发原关闭流程。复用PID或工作区不符拒绝信号，重复启动有同身份记录时拒绝。不提供崩溃或开机自动拉起，不承诺绕过公司注销清理策略；真实Linux/SSH退出需现场验收。

初步相关41 passed（user-deployment.xml），追加后台/复用PID行为后43 passed（user-background.xml），命令为 `python -m pytest tests/test_workbench_user_deploy.py tests/test_workbench_cli.py tests/test_workbench_deployment.py tests/test_workbench_default_codrax.py -q`。验证实际编排命令、环境继承、持久产物、重复运行保留账户/配置、不调用sudo/Nginx/systemd、精确监听校验及后台分离参数。仅模拟Linux部署，未执行真实工具；安装态CLI/default_codrax/deployment、wheel与Linux包同步，构建日志user-background-build.log，--help检查完成，本机运行服务保持原回环配置。
