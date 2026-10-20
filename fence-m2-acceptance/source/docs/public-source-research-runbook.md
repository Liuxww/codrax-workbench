# 现有公开源码逐仓研究清单

机器可读清单：`src/perfsage/knowledge/public_source_run_order.json`。下表按性能分析预期价值排序，不表示已经研究完。范围是每仓当前实际commit下策略允许的全部源码／文档，不再限制为三个验证文件或Trace点位。全部仓库路径相对项目根目录。

| 顺序 | ID | 重点 | 现有镜像 |
| --- | --- | --- | --- |
| 1 | oh-ipc | IPC/Binder等待、服务端及上游链 | outputs/public-code-baseline-20261015/ipc.git |
| 2 | oh-ffrt | 任务生命周期、协程、依赖、调度和锁 | outputs/public-code-baseline-20261015/ffrt.git |
| 3 | aosp-native | Binder、BufferQueue、SurfaceFlinger、送显 | outputs/public-code-baseline-20261015/aosp-native.git |
| 4 | oh-graphic | RS事务、统一渲染、合成及Fence | outputs/public-code-baseline-20261015/graphic.git |
| 5 | aosp-base | 启动、UI、RenderThread及框架依赖 | outputs/public-code-baseline-20261015/aosp-base.git |
| 6 | oh-arkui | 布局、绘制、动效及UI生命周期 | outputs/public-code-baseline-20261015/arkui.git |
| 7 | aosp-art | GC、分配、运行时锁、暂停及JIT | outputs/public-code-baseline-20261015/aosp-art.git |
| 8 | oh-runtime | Ark GC、运行时等待、Mutator及分配 | outputs/lock-baseline-sources-20261016/oh-runtime.git |
| 9 | aosp-bionic | pthread/futex、PI锁及条件变量 | outputs/lock-baseline-sources-20261016/aosp-bionic.git |
| 10 | oh-musl | 鸿蒙libc锁、等待及重锁 | outputs/lock-baseline-sources-20261016/oh-musl.git |
| 11 | aosp-kernel | 调度、futex、Binder及IO内核机制 | outputs/lock-baseline-sources-20261016/aosp-kernel.git |
| 12 | oh-kernel | 鸿蒙调度、futex、IO及平台机制 | outputs/lock-baseline-sources-20261016/oh-kernel.git |
| 13 | oh-hitrace | 点位生产、等级、异步ID及完整性 | outputs/public-code-baseline-20261015/hitrace.git |
| 14 | oh-smartperf | 官方解析与导出DB事实语义 | outputs/public-code-baseline-20261015/smartperf.git |

现有目录没有单独的AOSP system/core、鸿蒙ability_runtime、window_manager和docs镜像，不能把它们记作已覆盖；本轮先处理已有14仓。

## 第一仓的运行命令

在项目根目录的PowerShell运行（使用当前工作台Python环境及模型配置）：

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe scripts/research_source_workspace.py --source-root outputs/public-code-baseline-20261015/ipc.git --workspace F:/CodraxResearch/public-source-20261016/01-oh-ipc --model-config config/perfsage.local.json --materialize
```

脚本直接支持bare镜像，不必checkout或复制源码。默认不设每日调用／Token上限，单次大小、输出及超时仍受限；全部研究可能长时间运行并产生大量模型费用。

`--materialize`明确允许从该镜像配置的origin补齐缺失源码blob，只写本地对象缓存，不移动HEAD、分支或标签，不写FETCH_HEAD，不执行源码。冻结commit与研究共用，恢复时仍使用原commit。每32个缺失blob一批下载，磁盘不足5GiB时停止补齐；网络失败则修复后重跑，不会记作研究完成。若确认正文已完整缓存，可省略此参数。

部分克隆按Git promisor直接对象协议补取：`fetch.negotiationAlgorithm=noop`、`--filter=blob:none`并经`--stdin`传递对象ID，不按普通commit修订协商。每批返回成功后验证对象确实已缓存；下载失败会保存`source-materialization-failures/`收据，输出已去凭据的Git诊断并退出3，不再只抛一大串对象参数。不要删除账本，修复网络后原命令续跑即可。

同一命令再次运行会续跑。可加`--limit 32`仅做本次32个研究片段并交付任务包；这不是截断全量范围，也不限制整个基线的总量。退出码2意味着仍未完成，查看outcomes／file_errors／chunks确定待办。只有research_complete=true才表示本仓所选正文研究和任务包生成完成。读取失败（含非UTF8／过大文本）、模型失败和缺失证据不伪装成功；修复模型失败后使用`--retry-failed`明确授权新尝试，原失败与用量记录保留。

下一仓替换source-root和workspace，**每仓使用独立workspace**，不要14仓都指向同一状态目录。不要把研究状态或private目录放入主程序目录，以免更新覆盖。

## 完成后交给实施Agent的产物

从该仓workspace提供：

1. 最后一次终端JSON进度，及`source-progress/`最新收据（重点是generation、commits、files、chunks、outcomes）。
2. `source-handoffs/`总交接与`source-proposals/`核验后的提案。
3. `private/agent-tasks/`任务包；如果有失败，连同失败摘要一起提供，不删除失败记录。

不发送API密钥、原始配置凭据或整个模型配置文件。SQLite账本保留本地，必要时供定位失败／断点。实施Agent按提案审查源码因果、版本与反例，复用既有C++取证／决策路径实现有价值机制；不把源码一致当作机制已验证或直接上线。一个仓完成后先审视和实现有效提案，再推进下一个仓。
