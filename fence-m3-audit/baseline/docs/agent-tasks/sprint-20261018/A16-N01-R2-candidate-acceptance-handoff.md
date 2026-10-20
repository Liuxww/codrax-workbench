# N01-R2-CANDIDATE-INDEPENDENT

当前仅准备，**native_calls=0；未通过验收**。等待A00发送A01新DLL、sidecar、最终integration manifest、stopped与干净wheel精确SHA；不使用历史candidate3或旧DLL替代。

已固定最小独立入口 `outputs/sprint-20261018-a16/n01-r2-candidate-acceptance/driver.py`，SHA `ef7dd9808ed6c988ca533f7d65919c725642c0d3224c3e0e4525f389573564ea`。只做AST语法检查，未运行。A00已授权复用原工具函数，已请求A01在新的未封integration.files登记此单文件；原execution_tools精确闭包不变。运行前后同时检查该登记与真实库/源码身份；这是独立CLI，不称运行原A01 CLI。内含chain与typed两个既有阶段，无新测试矩阵。

已只读核对：A01 `n01-r2-integration` 封版21项逐SHA、3个typed原assert源SHA；原failed_cycle/recovery组、历史版本triage与17失败分类、此前真实隔离安装/包清洁/报告/成本脚本。完整输入SHA与范围在独占preparation.json。

后续最小执行沿既有入口：原failed_cycle+recovery原断言；3unit/5source八字段逐值与原七字段/计数/顺序；enclosing seen/source owner负例；真实保存读回、短路径恢复、报告与事件；新库生产objects链接原3组budget/hostgrant/outputcancel断言；干净wheel隔离-I安装核210退役模块缺失、实际新native/save/report及认证下载。保持旧失败原件，区分输入缺证/分母预期/环境与真实缺陷。

A01两个pending脚本对output硬限其自身目录，与本独审写边界不同；只在本目录写最小独立driver复用其guard/生产调用，不改作者脚本、不改冻结suite、不新建矩阵。版本/短恢复路径尽量短，若MAX_PATH或tempACL失败，先保失败，按既有授权精确普通用户复跑；不改ACL/注册表/产品。

成本沿同一SHA输入，原生调用与报告复用分别计量，记录进程峰值内存/覆盖范围；缺同口径旧记录则明确不可比。不重跑341.31s旧基线、不外推4000Trace。

本阶段不构建整库、不正式写源、不替换默认库、不部署重启或打开报告。准备turn结束，任务pending，收到真实封版产物后继续实际执行。

## 实际独验完成（准备记录以上保留）

**N01-R2 已集成成熟子集可交用户人工验证；不表示全部研究可选模块或历史失败已收口。**

新DLL `d69a2ced8741ff8fb858566b9ea57f8c2d85a0f536675500281ff5030ee9ba0f`，sidecar `0aa1b27d…`，干净wheel `c405e75d…`。v2 manifest `bf1534bb…` / binding `68e810a6…` / phase-stopped `dd393396…`。结束再次实核61文件、143原生源完整SHA；driver_v2显式登记，原精确tools闭包未扩。

- 原冻结 failed_cycle/recovery 两组完整实际新CABI通过；3unit/5source八诊断字段逐值保留，原七字段身份/side/分母/顺序保持；duplicate不重算人口、四个enclosing非法收据先拒绝；正式保存、文件引用reduce、ResultReader读回、raw删除恢复检查、report/events均真实执行。
- 原三组native optional-global/host-grant/output-cancel断言通过。第一NativeBuild helper因当前启动工具环境fingerprint不同保守拒绝，未触发隐藏重编；原失败保留。替代路径只读核原test SHA、compiler、O3/Werror/-UNDEBUG、全部header/source SHA和同环境73生产object，自己在b2独立link并实际执行。**复用原编译对象，不声称独立重新编译。** provenance/command/newexe SHA逐项保存。原工具曾按A00明确授权只建并清其自有cache work-*，不改既存cache对象。
- 新venv官方pip --python --no-deps --no-index真正安装；287 Python/492 payload逐字节匹配，210退役模块缺失，新population/header与绑定源码匹配。-I/-B且离仓库cwd执行，实际perfsage模块全部在该prefix；模板/静态资产也在该prefix，显式新DLL路径与SHA核实。
- 安装态新native→checkpoint→保存读回→离线及hosted报告通过；4帧unknown/insufficient不伪装正常。E01无可选settings表仍报告200并附unavailable；脱敏断言保持。单独saved-report检查native_calls=0。
- 安装态真实控制台小任务通过：execute1+reduce1、1帧/1metric与measure根因，发布报告；匿名401，另一登录用户下载报告及Trace200，不新增job/不重分析。仅TestClient和隔离目录，无服务部署。

### 真实失败与排除边界

四个早期失败原件保留：旧driver导入A01路径错误、v2早期guard缺显式PYTHONPATH、新installed索引保存的沙箱WinError5、typed helper严格环境缓存拒绝。分别由独立新v2登记、显式已绑定导入环境、普通用户新目录精确复跑、完整provenance独立重链处理；未修改产品、旧manifest、freeze、断言或ACL。详情见failure-classification.json。既有17失败及原无vsyncId/单侧分母/无等价前提等历史fixture裁决不覆盖、不偷记通过。

### 成本与实际命令

同SHA小raw输入与旧candidate3安装态单样本比较见cost-comparison.json；保存后的analysis SHA完全相同。分别列纯native、报告、进程树USS/RSS与采样完整性。OS缓存/启动成本未受控，不能按一次wrapper差值宣称普适提速。版本两组85.92s含守卫与附加调用；typed181.20s含依赖/对象核验与link，不是Trace分析耗时。旧341.31s未重跑，不外推4000份。

实际命令完整保存在各cost receipt的command及b2的link command：版本使用driver_v2 --stage chain、准确v2 binding和显式PYTHONPATH/native-library；typed实际使用typed_relink.py；安装使用venv/python -I -B installed_probe.py --mode cold/saved-report；控制台使用同prefix -I -B console_probe.py。所有native均新d69，无默认库/Python求解回退。

未做Linux SO/内网部署、真实业务人工效果、4000Trace、全部可选模块或全仓回归；需要用户后续真实数据验证。Windows工程验收通过不冒充Linux已通过。无正式源码、默认库、服务或冻结基线更改。当前独审已停写。
