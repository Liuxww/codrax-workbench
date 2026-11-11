# master 覆盖 cleanup 升级审计（2026-10-29）

本轮面向直接解压覆盖的升级方式，修复候选旧文件清理、Linux ZIP 缺件及部署验收
仍读取旧报告字段的问题。168 项部署相关回归通过，真实原生验收矩阵的 13 个场景
全部通过，包括 SYS 对比和实际原生请求中的 500 ms 窗口检查。

本记录为同步验证阶段：真实 master ZIP 覆盖 cleanup 源码 ZIP 的演练已完成，
清理 32 个已删除运行路径中的候选残留；原始代码、私人配置和 Trace 保留。
从候选重新构建 C++ 和运行原生 smoke 仍在进行，不能把它计为已通过。
本机为 Windows，没有可用 Linux／systemd 环境，未连接内部服务器执行更新。

## 修复范围

- 对照 master `e1d7d8d7` 登记全部 32 个删除的运行文件；新增精确 JS／模板清理规则，
  复用既有归档机制。测试保证当前内核、当前报告资源和数据路径不被清理。
- 发布快照不复制旧 native 编译目录、二进制、旧部署环境或 Python 字节码。
- Linux ZIP 补齐发布／验收脚本依赖、完整 Boost（含 `.hpp`／许可证）、发布资源
  契约所需文档及无用户数据的合成 SYS 夹具；解压后的 ZIP 可实际生成发布快照。
- 验收改读最终帧卡片、输入状态、总览计数及嵌入基准，仍严格验证时长、匹配、
  根因支持证据及 measure 的 30 ms 贡献差异；不恢复已移除报告字段。
- SYS 场景经过实际上传、准备、worker、原生分析和报告发布。探针只观察并委托
  原生调用，断言窗口参数 500 ms 和输入格式；未替换内核结果。

## 已完成验证

`tests/test_retired_source_update.py`、`test_release_runtime.py`、
`test_deployment_update_audit.py`、`test_workbench_systemd_bundle.py`、
`test_release_probe.py`、`test_workbench_linux_start.py`、
`test_workbench_linux_deploy.py` 共 168 项通过。覆盖编译／配置／验收失败时不停止
旧服务，切换／健康检查失败的既有回退约定，数据和配置保留及发布身份校验。

部署验收 13 场景：单 Trace、多 Trace、Trace 对比、标记分析、Fence、显式启动窗口、
启动发现、单版本、版本对比、SYS 对比、取消恢复、空／非空 owned 工具。
SYS／文本普通帧场景在实际 native 边界记录 `native_window_margin_ms=500`。
旧调用字段缺失、基准时长错误、未匹配、无根因证据、覆盖失败或数量不符均拒绝。

本机证据位于 `G:\codrax_test\outputs\master-cleanup-overlay-audit-20261029`。
`tests.xml`／`tests.log` 保存回归，`archive-overlay.json` 记录真实压缩包演练，
`archive-native-build.log` 保存尚在进行的原生重建。失败复现记录保留，不改写历史基线。

## 内部同步验证

下载当前 cleanup ZIP，覆盖项目源码及完整 `deploy/workbench-linux`，保留 `runtime`；
执行项目根目录的 `python3 update.py`。验收全部通过并完成健康检查后，刷新页面，
新建分析或对旧任务执行重新分析。更新矩阵通过仅证明候选能力，不重写旧任务配置。

本次没有 C++ 规则、ABI 或任务缓存版本变更。需要回退时使用上次固定发布代次和
配套 unit／配置，遵循既有更新回退约定；不要只回退动态库或覆盖运行数据。
