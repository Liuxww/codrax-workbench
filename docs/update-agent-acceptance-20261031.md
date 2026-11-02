# Linux update 的 codrax agent 验收适配

接入 agent 后，旧候选验收仍用关闭 codrax 且没有 executable 的配置提交默认中强度
任务。实际复现 single_trace 在执行时因缺少 codrax.executables 失败；启动场景还在
断言旧本地报告的 first_frame_endpoint/durations_ms 等字段，不能检验新交接契约。

候选验收现于私有 scratch 创建标准库 CLI 协议替身，使用候选 Python 和既有
ProcessTree/容量/超时实现。生产 deployment、配置快照和模型凭据均不改写、不使用。
实际原生分析、上传下载、双侧统计和根因断言保留；替身逐帧响应明确 unavailable，
不伪造已确认根因。启动检查原生起止、前后500ms窗口、来源路径与最终报告；版本级
和 Fence 检查总结只调用一次且进入在线报告。新增低/中/高分流场景；失败错误附带
worker原始异常，避免只剩 worker_failed。原生门禁同时检查SYS/ftrace文本导出ABI和符号。

验证证据位于 G:/codrax_test/outputs/agent-routing-push-20261031/linux-update-*.xml。
初始失败在已推送的5af994ac源码及配套原生库上复现；修复后16个候选验收场景通过。
195项部署回归通过，包括更新/回退、失败不切换旧服务、配置保留及ABI缺失拒绝。
本次在Windows上执行相同Python部署入口及实际原生库，没有Linux/systemd现场验证，
也没有执行真实模型准确率验收。Windows测试使用短scratch以容纳版本下载身份路径。

服务器获取修复提交后，在原部署目录执行 `python3 update.py`，无需删除runtime或数据库。
候选构建和验收均发生在旧服务停机前；失败保留acceptance.json及已完成场景，原服务
不因验收失败而切换。回退使用原有成套发布代次及配置，不修改旧原生库或SQLite/WAL。
## 2026-11-02 对比验收的用例身份

开启对比共同用例门禁后，update 的 trace_comparison 仍上传没有用例目录身份的裸
Trace，POST /jobs 返回 no_common_test_cases，候选验收在切换服务前中止。
实际执行 release_probe 完整测试已复现该失败，不放宽生产的空交集拦截。

普通对比及 sys_trace_comparison 改为通过公开 ZIP 上传/准备入口保留
`acceptance_001/hitrace/<filename>`，两侧显式选择 acceptance 用例。
不向数据库伪造用例身份，不替换原生计算或删减验收场景；普通裸上传的单 Trace、
多 Trace、窗口、启动及版本场景保持原链路。新增测试同时验证 ZIP 对比可提交，
裸上传对比仍返回 no_common_test_cases。

本机 G 盘现有原生库已通过完整 16 场景验收（真实服务/任务/原生调用、合成数据，
模型边界使用原有合成 agent），不代表 Linux 安装态或真实 Trace 现场验收。
部署源码目录先拉取 cleanup 最新提交，再执行原 update.py；update 不自动拉 Git。
无需清理数据库或 runtime。回退沿用既有成套发布代次；本修复仅改验收输入，
不修改业务规则、原生 ABI 或解析缓存。
