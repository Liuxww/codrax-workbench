# A16 · G02-ROOT-CAUSE-REPORT 独立验收

## 首轮：revise，等待实现方最终源码绑定后复验

范围只在 `outputs/root-cause-report-20261019/independent/` 和本文件；未修改生产、台账、冻结基线，未构建内核、重跑 Trace、切库、重启服务或打开报告。研究/实现作者为 A00，本审查者为 A16。

输入为根目录 AGENTS、contracts.md 的 2026-10-19 根因与业务范围证据展示合同，以及 `outputs/root-cause-report-20261019/source-snapshot.json` 的 19 文件。首轮独立探针执行前后全部 19 个物理 SHA 相符。读取已有 3445 原生结果的报告，没有重新生成分析结论。

### 实际执行

- `runtime/venv/Scripts/python.exe outputs/root-cause-report-20261019/independent/probe.py`：五种检查状态保持、未知数值保持 null、输入不变及三层业务范围隔离通过；重复成员详情闭包失败，保存完整反例；与旧 3445 报告比较失败并保存逐路径差异。
- `node outputs/root-cause-report-20261019/independent/mount_probe.cjs`：实际新 JS 的 mount、8 项分页/末页、搜索复位和空列表、范围选择、转义、缺范围提示、未归组不等于正常，以及实际 report.js 四页共享帧下钻接点均通过。首轮探针误用 `frameReady`，已保存 harness 失败说明，修为真实变量 `frameUiReady` 后通过；生产代码未改。
- `runtime/venv/Scripts/python.exe outputs/root-cause-report-20261019/independent/startup_scope_probe.py`：实际启动范围缺口复现，详见下文。

### 定点缺陷与责任人

1. **重复成员详情闭包**，owner A00：`root_cause_report.project_root_cause_evidence` 的初始 wanted 先截原 members[:6]，最终 cases 先去重过滤再截六项。`['a']*6+['b']` 且缺业务范围时，case 引用 b 但 samples 无 b。反例保存在 `sample-closure-repro.json`。A00 已报告窄修，但尚待新最终绑定独立复验。
2. **启动业务页丢失已保存归属**，owner A00：新模块准入 startup，但 scope_views 只遍历 frame_items；正式 `external_report.project_report` 逐帧投影只产 jank。即使 startup finding 保存了明确 app/case/operation，三层目录仍全部空，页面称未保存可明确归属证据。反例为 `startup-scope-result.json`。应复用明确保存 scope，不伪造 frame_key、不创建帧下钻、不推断未保存范围。尚待实现。
3. **共同报告摘要接缝**，owner A00：作者已定位新 `_frame_summary` 字段对原 overview 消费者的影响，正在改专用只读有界证据行。最初 report 中 overview 列表 0→2；原始 `saved-data-diff.json` 保留。旧 3445 report 比本轮入口还早，存在另一帧旧次因排序/证据标记差异（150 处 frame 路径，含 rank/title），不能未经本次精确前像对照就统称新回归或放行。76795 原 31 条唤醒证据不因此丢失。需要作者提供本次前像/后像同保存输入投影证据。

### 已准备但尚未执行

`final_probe.py` 只读实际保存结果与报告，检查原组 ID/顺序、首结论、26.209ms、原缩略图事实、重复成员闭包、启动归属及缺范围未知；`package_probe.py` 使用官方 setuptools 离线 Python-only wheel，在独占源码副本/构建目录逐字节核新 module、JS、两 partial，拒退役独立页。已核 pyproject 纯 setuptools 后端且无 setup.py/setup.cfg 原生构建钩子；等待最终 19 文件源码快照后实际执行，不把准备计入通过。

未做浏览器视觉验证、新原生分析、服务部署、全仓回归或 4000 Trace 规模测试。首轮尚未 final-seal，不构成部署许可。

## 最终独立验收：accepted（本轮报告投影、交互和打包范围）

绑定最终 `source-snapshot-final.json` SHA256 `fdd7b02505f9c64f014e5c11d666b8d40b72ed6995aa339089c97219299d4122`，24 个生产/测试文件前后核符。最终真实保存报告 SHA `88c2edae6ec3d45ff7ba9147e87a87852565c8e766b5a13035192f37ddb0d9f7`；原分析 SHA `179024dbd015a4d4ea0e87672cbef0dc9ec2f3ba1611152bd24d9fe09fd60908` 不变。未修改任何本轮生产文件。

### 首轮缺陷的闭环及同输入不变性

1. 重复成员详情引用已修，原独立反例通过；首轮失败 `sample-closure-repro.json`、`probe-result.json` 保留。
2. 启动目录通过既有 `_scope` 读取明确保存归属；三层目录可见，未构造 frame_key；缺失归属仍为空。原 `startup-scope-result.json` 失败证据保留。
3. 从固定 c405 旧 clean wheel 提取两个精确前像（`exact-preimage/`）：report.py `2edc27d…` 与 external_report.py `b97e01ad…`，物理 SHA 与 A00 原记录完全一致。原文件混合行尾，不能经 read_text 或统一 LF/CRLF 重建。A00 使用这些确切 bytes 做同一冷投影；本审查实际比较新报告与 `report-exact-preimage.html`，overview、frame、progressive_diagnosis、comparison_work_measurements 逐值相等，组 ID/顺序与保存结果相同。旧历史 HTML 的 150 处帧差异和两处 overview 列表差异不被删除，已用同路径确切前像排除为本轮变化；旧 HTML 的生成路径不同，不冒充本轮 oracle。

### 实际命令与结果

- `runtime/venv/Scripts/python.exe outputs/root-cause-report-20261019/independent/final_probe.py outputs/root-cause-report-20261019/source-snapshot-final.json outputs/root-cause-report-20261019/report-76795.html outputs/root-cause-report-20261019/report-exact-preimage.html`：9 组检查通过。首结论名称与保存帧一致；76795 的 26.209ms 保持；原 31 条缩略图事实完全相同；目标/基线配对不升级为因果；概览不含双侧测量块，没有独立 saved-evidence 页。
- `node .../independent/mount_probe.cjs`：最终 JS 实际 mount/分页/搜索/范围隔离/四页共享下钻 6 组通过。
- `node .../independent/focus_advice_probe.cjs`：生产 exported conclusionFocus 和简短建议函数 7 组通过。仅显式结论与相关 wake 保留，原输入和保留状态事实未改；旧缺 marker 合同不猜测；仅 native ready 且具有位置/动作/验证的建议展示，未知前提拒绝，最多两条，转义和长度收口正确。帧页已无双侧测量调用。
- `node .../independent/real_geometry_probe.cjs outputs/root-cause-report-20261019/report-76795.html`：真正执行报告内嵌同 SHA 的公共渲染器。31 条原关系仍保存，渲染为原两组箭头；45.03ms、121.02ms 均准确从真实 Running 轨道落到对应 Sleep 末端（源 y=123、目标 y=44）。因聚焦去掉轨道导致 y 改变是布局变化，不是阻塞端点漂移。

### 三个既有失败的精确前像复现

`preexisting_failures_probe.py` 实际使用 c405 wheel 的原 reporting.py 类、所有原模板/静态资源和未改的 sample_report_data.json，运行原 ReportingTest 三个方法，结果 3 assertion failures / 0 errors：crossScopeOverview 不存在、旧 overview 不含“优先排查方向与关注要点”、旧脚本/模板含“退化”。逐字节资源清单和完整失败在 `preexisting-failures-result.json`、`test_*-old.txt`；原断言摘要 `preexisting-failure-assertions.json`。因此它们已在本轮之前存在，仍列失败，不修改测试或冻结基线来变绿。不是声称历史测试无价值。

### 实际 clean wheel 与隔离安装

只读 pyproject 确认纯 setuptools backend、无 setup.py/setup.cfg 自定义钩子。`package_probe.py` 把当前 Python 源与注册 data 复制到独占目录，使用官方本机 pip/setuptools 离线 build；不编译 native、不读取 Trace、不切默认库。首次沙箱 pip-build-tracker 权限失败已保留 `wheel-build.log` 和 `wheel-build-result.json`，未改 ACL；随后普通用户权限执行 `package_probe.py .../source-snapshot-final.json -r2`，实际 exit0，8.834 秒。

wheel：`independent/wheel/perfsage-0.1.0-py3-none-any.whl`，SHA `d7391359c1c6905802308b04a423e6889711eba542c9112166de6a4d5a860850`，2,117,026 字节。329 个包载荷与 167 个注册 data 均逐字节核符；新根因 module/JS/两 partial 存在，退役独立页及旧 CLI 不存在。此处包含的 native 源只是注册 data，不代表当前任何额外 native 改动已经构建或验收。

`install_driver.py` 创建新的 --without-pip venv，用官方 pip --python --no-index --no-deps 真正安装该 wheel；只复用本机已安装的报告依赖。随后从独占 outside-cwd 以 `-I` 执行 installed_probe.py：所有 perfsage 模块实际位于新 venv，模板和静态资源分别来自新 prefix/templates、prefix/static，新报告实际渲染成功，退役页缺席，不存在仓库源码 fallback。三个命令 exit0；pip 清理临时目录警告原样保留，不作为安装失败或隐藏。服务 venv 未改。

### 成本、边界与停写

独立实测成本为上述 wheel 构建 8.834 秒，非 Trace 分析性能。A00 的同保存结果渲染及 4096 条纯元数据规模检查在其 saved-report-checks.json；其中 tracemalloc 是 Python 分配量，不是进程峰值内存或 4000 Trace 吞吐，本审查不扩大宣称。

本次没有新 native 调用/构建、真实 Trace 重放、浏览器视觉、全仓回归、服务部署/重启或 Linux 安装验证。已验的是既有 3445 保存结果上的报告职责及本轮 package/isolated render。安装/构建目录是可复现脚手架，不计为产品业务实现；交付 files 字典覆盖持久探针、收据、失败证据、精确前像和 wheel，明确排除可重建 venv/build/source/temp/pycache 脚手架。完成后停写，不自派后续。
