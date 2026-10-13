# PerfSage vNext 使用说明

当前仅维护控制台和本说明的 Trace vNext 命令行。旧 IssueCard API、优化提案命令、
Provider v2 用例工作流、内部逐帧计划执行及其专属演示/验收入口已退役。
`run.py` 与 `perfsage` 命令仅作为 vNext 转发入口；现行 Provider、历史结果读取、
报告兼容层和共用根因规则不因旧入口退役而删除。旧文档中这些已退役入口的命令不再适用。

## 二进制 `.sys` 的原生解码加速

更新代码后重新构建一次，产物自动放在项目 `build` 下；正常运行不需要设置库路径环境变量：

```bash
python3 scripts/build_vnext_native.py
python3 scripts/run_trace_vnext.py run /data/traces --workspace outputs/sys-analysis --backend numpy
```

当前 C++ 路径直接映射 `.sys` 二进制，完成原始页时间排序、事件字段解码和批量传递，不转换或落盘为文本。元数据、调度/标记语义与事实构建仍复用现有实现，根因规则不变。`--backend python` 可用于参考对照；`numpy` 在原生库存在时启用 C++ 解码，NumPy 本身不是二进制解析器。旧原生库没有 SYS ABI 时应重新构建，不能仅替换 Python 文件。

这不是完整的 C++ 事实构建/缓存重构，不能据此承诺大批量两小时完成，也不会自动删除既有 `.sqlite.artifacts`。对照脚本 `scripts/benchmark_sys_decoders.py` 使用独立进程和首次应用处理，不读取解析缓存；完整事实结果用 SHA-256 验证，验证耗时单列。操作系统文件缓存未清空，官方 SQLite 导出的工作量不等同于 PerfSage 后续分析。

## 日常运行入口

统一使用 `run`：普通分析提供 Trace 文件或目录，指定窗口分析追加 `--windows`。
常用帮助展示输入路径、基线、输出目录、配置、Provider 和窗口选项。
并发、后端、刷新率和丢帧口径写入配置；旧参数继续兼容，完整列表
通过 `python scripts/run_trace_vnext.py run --help-all` 查看。

普通命令行 `run` / `import` 对本地 `.sys`、`.ftrace`、`.systrace` 使用不可变文件约定（名称和内容发布后不再改变）：目录用 `os.scandir()` 提前过滤文件名并剪枝既有忽略目录，不在导入阶段读取内容或计算内容 SHA-256。发现的来源标为 `discovered` / `unverified_trace`；实际解析该文件时验证属性与格式，损坏文件明确失败或不支持，其他文件继续分析。运行前检查仍检查输入存在、非空及配置。ZIP/GZIP/HTML、外部转换和显式 `probe` 保留原检查方式。

本地身份用 `file_identity.kind=immutable_local/1` 区分原内容校验身份，包含规范完整路径、目标/基线和文件属性。旧接口的 `sha256` 字段在此模式保存元数据身份键，不是内容 SHA-256；首次切换会使用新缓存键，不覆盖旧缓存，旧导入的恢复仍按原校验流程。文件内容变化但受检属性完全未变时不可检测，依赖不可变文件约定。命令和配置无需新增参数；源码脚本更新即生效，已安装的包需更新安装后再运行。

```powershell
python scripts/run_trace_vnext.py run D:\traces --config config\analysis.json
python scripts/run_trace_vnext.py run D:\traces --baseline D:\baseline --config config\analysis.json
python scripts/run_trace_vnext.py run D:\traces --windows windows.xlsx --kind fence-gap
python scripts/run_trace_vnext.py run --windows startup.xlsx --kind startup
python scripts/run_trace_vnext.py run windows.xlsx
python scripts/run_trace_vnext.py status --latest
python scripts/run_trace_vnext.py resume --latest
```

`config/analysis.json` 可只包含需要覆盖的设置，例如：

```json
{
  "workers": 8,
  "jank_detection": {"mode": "frame_duration", "refresh_hz": 60},
  "input": {"provider": "../adapters/provider.py", "tool_dir": "../local_tools"}
}
```

无需 Provider 或自定义工具目录时删除 `input`。该组路径相对配置文件所在目录
解析，Provider 也接受模块名；命令行显式传入的接入参数优先。未指定分析口径时
仍使用现有默认 `external`，不会自动切换口径。

窗口文件可增加 `分析类型` 列，填 `fence-gap` 或 `startup`；同一文件类型须一致。
已声明类型时可省略 `--kind`，也可通过 `window_analysis.kind` 配置。缺少类型时
明确报错，不猜测。配置中的 `window_analysis` 还支持 `app_name`、`frame_platform`、
`download_workers`；并发和后端复用 `workers`、`backend`。
提供数据目录时，Excel 相对 Trace 路径按该目录解析；省略目录时按 Excel 所在
目录解析。绝对路径和 URL 保持原义。窗口模式不支持基线或 Provider 参数。
旧 `run-windows` 保留兼容，与新入口调用同一窗口分析和摘要逻辑。
两个窗口入口共用参数定义和配置解析：显式命令行设置优先，其次配置，最后默认值。
`run-windows` 也可以从 Excel 或配置读取类型，无需重复指定 `--kind`。
并发、后端、应用默认名、平台和下载并发只在高级帮助展示。
默认输出目录统一为 `outputs/vnext`，旧入口原来的 `outputs/window-analysis` 可通过
`--workspace outputs/window-analysis` 保持。窗口解析并发共用配置 `workers`（默认八），
下载并发默认四、后端默认 NumPy、帧平台默认 `all`。

单独传入 `.xlsx` 文件会进入窗口模式；不会从目录中的 Excel 自动猜测分析范围。
运行前检查输入是否存在、Trace 是否为空、窗口必填列和本地 Trace 路径；远程
Trace 在下载阶段检查，调度和事件覆盖在正式解析阶段检查。可选工具缺失会提示
影响，预检不重复解析整条 Trace，也不自动切换丢帧口径。
生效配置来源、分析口径、并发和后端输出到 stderr，stdout 保持 JSON，新增
`summary` 给出数据量、异常量、解释情况和检测诊断。没有识别异常不等于已经
证明没有性能问题。报告仍保存为文件，不自动打开。

`status --latest` 和 `resume --latest` 默认查找 `outputs/vnext`，可用 `--workspace`
指定输出目录。状态查询包含窗口报告；恢复只选择有有效 `import.json` 的完整
Trace 运行。查找范围为输出目录及其直接子目录，不递归猜测其他项目的运行；
完整运行按创建时间选择，窗口报告按结果文件时间选择。显式运行目录不能与
`--latest` 同时使用。

## 直接分析 OpenHarmony `.sys`

Linux 下的最简运行方式（从项目根目录执行）：

```bash
python scripts/build_vnext_native.py   # 只需编译一次；默认输出到项目 build/ 目录
python scripts/run_trace_vnext.py doctor --require-native
python scripts/run_trace_vnext.py run /data/traces --jank-mode frame_duration
```

如果丢帧帧号由内部 Provider 给出，并且要读取点击／生命周期事件：

```bash
python scripts/run_trace_vnext.py run /data/traces/target \
  --baseline /data/traces/baseline \
  --provider /opt/perfsage-adapter/internal_provider.py
```

`--provider` 也接受可导入的模块名；模块需提供 `create_provider()`。默认丢帧口径为
`external`；自行识别时须显式选择 `--jank-mode`。输出默认写入 `outputs/vnext/<run-id>/report.html`。
`--workers`、`--backend`、`--config` 等高级参数仍可使用，但日常运行无需填写。
构建器会根据平台选择 `build/libperfsage_vnext.so`、`build/libperfsage_vnext.dylib`
或 `build/perfsage_vnext.dll`，运行时自动发现；不再要求设置原生库环境变量。
在已安装的包中构建时，默认输出到安装包的 `perfsage` 目录。

普通 `.sys` 文件是 vNext 原生输入，不需要、也不会先转换成 `.ftrace`：

```bash
python scripts/run_trace_vnext.py run /data/traces --workspace outputs/sys-analysis --workers 8 --backend numpy
```

入口会直接读取 HiTrace 文件头、事件格式、线程/TGID 表和每 CPU raw event page，逐事件构建与文本 Trace 相同的事实模型。`*.sys.zip`、`*.sys.gz` 仍属于容器格式，不会被伪装成普通 `.sys`；应先解包得到原始 `.sys`。当前直接读取格式为 OpenHarmony `hitrace --raw` 生成的自描述 HiTrace 容器，其他恰好使用 `.sys` 后缀的二进制文件会明确标记为不支持。

运行前可用以下命令确认输入识别结果和 native 加速库：

```bash
python scripts/run_trace_vnext.py doctor
```

Trace 输入架构、统一事实契约和首次解析基准见
[`trace-ingestion-architecture.md`](trace-ingestion-architecture.md)。
g
vNext 是当前命令行分析入口，`run.py` 与 `perfsage` 命令统一委托此实现。当前支持文本 ftrace/atrace 已声明子集、gzip 压缩的同类文本、包含明确 `trace-data` script 的 systrace HTML，以及仅含一个有效文本/HTML Trace 的受限 ZIP 容器；其他格式默认明确显示 unsupported，不生成空结论。HTML/ZIP 中的证据行号指向提取后的 ftrace 载荷。ZIP 不解压到磁盘，多个有效 Trace、解压预算超限或加密成员会明确拒绝。Perfetto protobuf／HiTrace 二进制可通过显式转换适配器接入；PerfSage 不猜测二进制布局。

## 安装

正式环境使用 Python 3.8 及以上版本，并使用较新的 pip/setuptools 从项目根目录安装：

```bash
python -m pip install .
perfsage-vnext doctor --workspace outputs\vnext --config config\vnext\default.json
```

开发目录中也可不安装，直接执行 `python scripts/run_trace_vnext.py ...`。报告模板、六页组件、静态脚本、默认配置和原生源码都随安装包分发；`outputs/`、缓存、临时文件和 Git 历史不会进入安装包。C++ 是可选加速层，不是运行闭环的前置条件。

首次拿到代码可先运行自带闭环验收：

```powershell
perfsage-vnext verify --workspace outputs/vnext-verification --workers 2
```

在未安装的开发目录中，等价命令是
`python scripts/run_trace_vnext.py verify --workspace outputs/vnext-verification --workers 2`；
`scripts/verify_vnext.py` 仅保留为兼容包装入口。

结果中的 `ok=true` 表示当前安装已贯通导入、解析、指标关联、目标/基线比较、调查、任务图、缓存、预算续查、报告，以及二进制 Trace 转换、Codrax 和 IO 转换子进程的落盘协议；验证使用自带的确定性替身，不要求本机安装真实 Codrax／内部转换程序，也不替代真实 Trace 的联合验收。

部署或换机器后先运行环境自检：

```powershell
python -m perfsage.vnext doctor --workspace outputs\vnext --config config\vnext\default.json
```

该命令检查 Python 和核心依赖、默认配置、报告模板与静态资源、输出目录写权限，以及可选原生库的 ABI。未配置原生库时状态为 `optional_missing`，默认 NumPy/Python 路径仍可运行；生产环境明确要求 C++ 加速时追加 `--require-native`，缺失或 ABI 不匹配将以非零状态退出。

`scripts/run_trace_vnext.py` 会原样向 shell 传递 `doctor` 和 `verify` 的退出状态：检查成功返回 `0`，任一强制检查失败返回 `1`。内部调度脚本应同时检查退出码和输出 JSON 的 `ok` 字段，不要只判断是否打印了结果。

## 一条命令分析目录

```powershell
python scripts/run_trace_vnext.py run D:\traces\target `
  --baseline D:\traces\baseline `
  --metrics D:\exports\performance_metrics.json `
  --history-run 20260920-101500-abcd1234 `
  --workspace outputs\vnext `
  --workers 8
```

等价入口是 `python -m perfsage.vnext run ...`；以 editable/正式包安装后也可直接使用 `perfsage-vnext run ...`。统一主入口提供显式切换面：`perfsage vnext run ...`。只有出现 `vnext` 子命令才进入新引擎，原有 `perfsage analyze`、`analyze-frames` 等命令的行为不变；回滚时继续调用旧子命令即可。

完整默认值统一来自包内 `src/perfsage/vnext/default_config.json`，源码运行再读取
精简的用户配置 `config/vnext/default.json`。只写需要修改的设置，不用复制完整默认项。
可用 `--config path/to/override.json` 覆盖；JSON 对象递归合并、数组整体替换。
命令行的 `--workers`、`--backend` 优先级最高。
默认解析并发为 8；可根据服务器资源通过 `--workers 1..64` 调整。并发发生在不同 Trace 之间，同一 Trace 仍只构建一份内容寻址索引。

### Provider 丢帧标签与点击／生命周期元数据（可选）

帧函数、调度状态、调用栈和唤醒关系始终由 vNext 直接从 Trace 提取。选择
`external` 丢帧口径时，原 provider 的 `load_jank_frames()` 可以直接提供丢帧帧号；
点击、滑动和生命周期仍由 `load_events()` 提供：

```powershell
python scripts/run_trace_vnext.py run /data/traces/target \
  --baseline /data/traces/baseline \
  --provider-module internal_provider --provider-root /opt/perfsage-adapter \
  --jank-mode external --backend cpp \
  --workspace outputs/vnext --workers 8
```

模块继续导出无参 `create_provider()`，并实现既有 `list_operations()`、
`load_jank_frames()` 与 `load_events()`；不新增内部接口。导入阶段不会调用
`load_frames()`，也不会调用 provider 的 Trace 事实提取接口。丢帧标签和事件在校验、
操作归一化后写入当前运行的 `import.json`，后续分析、恢复和重绘只读该快照。
Provider 帧号优先由 vNext Trace 索引解析；缺号或平台身份未命中时，才在同 Trace 中
按线程和开始时间选取 1 秒内最近帧。不能同时使用 Provider 丢帧标签和 `--metrics`
中的另一套 jank 记录。未配置 provider 时仍可用 `--metrics` 提供 external 标签。

### 丢帧判定口径（五选一）

每次运行只允许选择一种丢帧判定口径。选定后，目标、基线、聚合、影响范围和报告均使用同一口径；引擎不会再自动尝试其他口径，也不会用另一种口径补齐结果：

所有丢帧口径均排除线程名为 `android.anim` 的帧；该线程仍可作为其他线程问题的调度或唤醒链证据。Provider 提供的丢帧若无法从 Trace 线程 ID 解析线程名，应同时提供 `thread_name` 以执行这一排除规则。

- `trace_marker`：使用用户指定的完整 Trace 点位区间；支持点位出现即异常、字段大于零、点位耗时超过阈值三种规则。点位名称通过 `--jank-marker` 或配置 `jank_detection.marker.name` 指定。
- `frame_duration`：Android 使用完整 `Choreographer#doFrame`；鸿蒙使用应用进程内完整 `OnVsyncEvent now:...` 区间的耗时判定。鸿蒙帧可用相同 VSync 时间戳关联 `ReceiveVsync` 的 `vsyncId`，用 `MarshRSTransactionData` 与 RS `ProcessCommandUni` 中相同的事务标识记录提交/接收证据；事务关联不等于实际送显。
- `frame_interval`：Android 使用相邻 `frameTimelineInfo`；鸿蒙使用同一应用线程上相邻完整 `OnVsyncEvent` 的开始时间间隔判定。
- `present_fence`：从完成的 `Waiting for PresentFence_*` 区间观察连续送显间隔，按配置的刷新率或该 Trace 的短间隔估算刷新周期；严格只计入丢失超过 2 个刷新机会的间隔。必须在间隔内有唯一结束的应用 `doFrame` 才生成帧分析记录；该关联仅是时间候选，不宣称已通过 buffer 确认。
- `external`：只使用 `--metrics` 导入的外部丢帧结果，不从 Trace 推导丢帧。为了避免混用，同一次运行的外部丢帧数据只能包含一个指标定义及修订版本。

影响帧数按“实际异常帧记录数”统计，一条帧始终只计 1 帧。某帧持续 8 个刷新周期仍是影响 1 帧；`jank_frames`、跨越刷新周期数和耗时只作为严重程度保留，不会累加到影响帧数。外部模式输入的 `count` 也必须是实际受影响帧数。

`trace_marker` 不预设平台或点位字段：默认精确匹配名称，出现一个完整点位区间就生成一条异常记录。取证窗口使用该点位自身的 Trace 起止时间，不猜测载荷中 start_ts/end_ts 的单位或含义。字段值仅作严重程度，每条匹配记录仍计 1 个影响帧；调用方需保证点位代表一条异常帧记录。重复／嵌套的不同点位不会自动猜测为同一帧。未闭合或零长度点位不生成记录，并写入 incomplete_markers；字段缺失或无效写入 invalid_fields，不能当作已确认正常。

`--jank-mode jank_event_sync` 已恢复为显式选择的 AOSP 内置检测器，其他口径不变，默认模式仍为 `external`。默认严格筛选 `jank_frames > 6`（不包含 6）；先通过同线程调用栈关联所属完整 doFrame，没有栈关联时允许唯一同线程包含该打点的 doFrame。以该帧结束时间向前取 `jank_frames × 16ms`，固定 16ms，不使用刷新率替换。无法关联帧的打点保留 unassociated_markers 诊断，不用事件打印时间或 appid 猜测帧身份。每帧计 1 个影响帧，多个同帧重复打点不重复计数。现有取证链路按应用进程与 VSYNC 关联 RenderThread，不把附近其他应用的渲染工作算入。

Linux/Bash 目录输入：

```bash
python scripts/run_trace_vnext.py run /data/traces \
  --jank-mode jank_event_sync \
  --backend cpp --workers 8 \
  --workspace outputs/jank-event
```

可用 `--config config/vnext/jank-event.example.json`，其中 `jank_detection.jank_frames_gt` 配置严格大于的门槛，`jank_frame_period_ms` 配置每级窗口毫秒数。此模式只检测 AOSP doFrame，不需窗口入口的 `--frame-platform` 参数。C++ 库需事先编译至项目默认位置；workers 仍为固定并发上限，不会自动按 CPU/内存资源调节。旧任务需重新导入运行；不改已有报告或冻结输出基线。

下面是保留的通用 `trace_marker` 配置，仅判断字段大于 0、使用打点自身的区间，不等同于上述内置模式：

```json
{
  "jank_detection": {
    "mode": "trace_marker",
    "marker": {
      "name": "jank_event_sync:",
      "match": "prefix",
      "rule": "positive_field",
      "field": "jank_frames"
    }
  }
}
```

`match` 可选 `exact`（默认）或 `prefix`，区分大小写；`rule` 可选 `occurrence`（默认）、`positive_field`、`duration`。字段规则读取点位名称中的 `字段=数值`，仅正有限数值触发；耗时规则要求提供正数 `threshold_ms`，严格大于阈值才触发。规则配置进入指标版本，不同规则不会被当成同一比较口径。更换点位只需修改配置，无需改解析代码。


除上述 `jank_event_sync` 外，其余五种运行方式分别为：

```powershell
# 1. 用户指定异常点位（默认出现即异常）
python scripts/run_trace_vnext.py run D:\traces\target `
  --jank-mode trace_marker --jank-marker "MyDroppedFrame" --workspace outputs\vnext

# 2. 帧长；阈值从配置文件 thresholds.frame_duration_ms 读取
python scripts/run_trace_vnext.py run D:\traces\target `
  --jank-mode frame_duration --refresh-hz 60 `
  --config config\vnext\default.json --workspace outputs\vnext

# 3. 帧间隔；阈值从配置文件 thresholds.frame_interval_ms 读取
python scripts/run_trace_vnext.py run D:\traces\target `
  --jank-mode frame_interval --refresh-hz 60 `
  --config config\vnext\default.json --workspace outputs\vnext

# 4. PresentFence；可在配置文件 present_fence.refresh_hz 指定刷新率
python scripts/run_trace_vnext.py run D:\traces\target `
  --jank-mode present_fence --workspace outputs\vnext

# 5. 外部提供
python scripts/run_trace_vnext.py run D:\traces\target `
  --jank-mode external --metrics D:\exports\performance_metrics.json `
  --workspace outputs\vnext
```

为兼容既有生产调用，未传 `--jank-mode` 时默认 `external`；这不是自动识别。运行所选口径会写入 `import.json` 的 `config.jank_detection`，每条结果也会携带对应的 `metric_definition_id`，便于复核整条链路是否使用了同一判定。`present_fence` 必须显式选择，不与其他口径混用。若间隔里没有唯一应用帧，或缺少足够的连续 fence 来估算周期且未配置刷新率，不会强行归因。

所有分析阈值集中在配置文件的 `thresholds` 中，不再提供对应命令行参数：

```json
{
  "thresholds": {
    "frame_duration_ms": 16.67,
    "frame_interval_ms": 16.67,
    "supply_threshold_ms": 100,
    "low_priority_threshold": 125,
    "low_priority_min_duration_ms": 1.0,
    "low_priority_min_runnable_ratio": 0.5,
    "function_load_min_duration_ms": 1.0,
    "function_load_min_running_ratio": 0.1,
    "sleep_wakeup_min_duration_us": 100
  }
}
```

Running 根因使用 `supply_threshold_ms` 判断拉满大核与频点后的反事实帧耗时是否达标。函数负载至少同时满足 `function_load_min_duration_ms` 与 `function_load_min_running_ratio` 中较严格的一项。Runnable 根因使用 `low_priority_threshold`；当前文本 ftrace 使用 Linux 原始调度优先级语义（数值越小优先级越高）。低优先级持续门槛由 `low_priority_min_duration_ms` 与 `low_priority_min_runnable_ratio` 共同控制。竞争线程自身优先级不参与过滤，以覆盖异常抢占或调度策略缺陷。

Sleep 根因会检查窗口内全部不小于 `sleep_wakeup_min_duration_us` 的 Sleep 段。每段从结束前最后一次有效唤醒向上游回溯；线程贡献按排他时长统计，父线程自身 Sleep 并等待下一级的区间归入下一级，避免父子重复计时。所有 Sleep 段合并后仅选择累计排他贡献最大的线程，再复用 Running／Runnable／D／IO 的确定性分支形成一条根因。

历史对照默认关闭，避免把工作区中无关批次误当成历史版本。需要对照时可重复传入 `--history-run <run_id>`；只有显式选中的运行会参与“历史已存在/本次新增”判断。

长任务可以从另一个终端请求协作式停止：

```powershell
perfsage-vnext cancel outputs\vnext\<run-id> --reason operator_requested
```

取消请求会持久化在运行目录中，状态可由 `perfsage-vnext status <run-dir>` 查询。PerfSage 会在阶段和批次边界停止；正在执行的 Codrax 子进程会被终止，已经成功提交的缓存仍可复用。之后显式执行 `perfsage-vnext resume <run-dir>` 会清除取消请求并继续运行。突然断电或进程崩溃仍使用同一个 `resume`，不要删除运行目录。

`--backend cpp` 不会静默回退。先用 `python scripts/build_vnext_native.py` 构建；默认产物会自动发现，无需设置环境变量。仅在使用自定义库位置时才设置 `PERFSAGE_NATIVE_LIBRARY` 或 `PERFSAGE_INTERVAL_LIBRARY`。原生库同时提供文本 ftrace 词法层、调度状态区间／唤醒等待边／marker 函数树重建，以及函数窗口稀疏相交算子；输入连续性不足或 marker 身份歧义时只将对应语义分支回退 Python，并在产物中记录实际后端。未构建时默认仍可使用 `numpy`。

## Codrax 单帧协作（可选）

PerfSage 负责整批／版本级的异常选择、规律验证、确定性根因、影响范围和聚合。Codrax 只处理单帧残差：目标丢帧必须已完成深度取证，Trace 事实覆盖完整，并且 PerfSage 已识别问题对跨过丢帧阈值所需时长的解释比例仍很低。浅层结果、Trace 缺口、尚未完成全量验证或已经由确定性原因充分解释的帧都不会交给 Codrax。

跨帧分析的目标是发现重复、集中或版本间新增的异常规律，例如特征时间范围内某函数调用次数普遍增加；它不以解释清楚任意一帧为停止条件，也永远不会触发 Codrax。内部产物使用 `analysis_purpose=frame_root_cause` 与 `analysis_purpose=cross_frame_anomaly_discovery` 明确隔离两条路径。

当前跨帧对比会在相同业务范围内按可比帧统计函数调用次数、函数排他 Running、竞争线程 CPU 占用、IO 等待、中断、CPU 频率约束和阻塞 caller 的变化。单组数据还会用稳健中位数/MAD 检查函数、CPU竞争线程、IO、锁 caller、中断、Runnable优先级、供给比例、IO文件以及阻塞线程贡献的集中异常。规律至少需要两帧复现；报告给出影响丢帧数、覆盖率、中位差值、代表帧以及函数所在的帧内特征区间。它只陈述数据异常，不把异常自动命名为根因，也不计算虚假的预期收益。没有基线时不会使用“增加/降低”措辞伪造比较。

候选规律还必须通过同应用、同用例、同操作（若这些维度存在）的正常帧反例验证。无 Provider 的文本 Trace 路径会在丢帧主线程上按时间均匀抽取最多 16 个轻量正常帧，只提取浅层事实，不进入帧报告、不做唤醒链深挖，也不触发 Codrax。默认至少需要 5 个可评估正常帧，丢帧相对风险不低于 2，且正常帧误命中率不高于 20%；否则候选只保留在 `analysis.json` 的 `counterexample_validation` 中，不进入正式重点发现。阈值位于 `iterative_analysis.cross_frame_validation`，采样上限为 `iterative_analysis.max_normal_control_frames_per_source`。

通过验证的规律按目标丢帧 `observation_id` 集合进行影响归因，不把重叠问题的影响帧数相加。`pattern_impact_attribution` 给出每条规律的影响丢帧、独占帧、重叠帧、主归因帧、全体规律覆盖并集及未覆盖丢帧；报告按影响丢帧数优先、独占帧数次优排序。该账本只表达数据规律覆盖范围，不把重叠关系误算成预期收益。

覆盖配置示例：

```json
{
  "codrax": {
    "enabled": true,
    "semantic_version": "codrax-build-20260924",
    "timeout_seconds": 900,
    "max_tasks_per_run": 32,
    "max_deterministic_explained_ratio": 0.3,
    "min_residual_duration_ms": 5.0,
    "executables": [
      {"id": "codrax-1", "path": "D:/tools/codrax.exe", "cwd": "D:/tools/codrax-workspace"},
      {"id": "codrax-2", "path": "D:/tools/codrax.exe", "cwd": "D:/tools/codrax-workspace"}
    ]
  }
}
```

`max_deterministic_explained_ratio` 表示 PerfSage 已解释贡献占“让该帧回到非丢帧边界所需削减时长”的最大比例；默认超过 30% 就由 PerfSage 自己闭环，不调用 Codrax。`min_residual_duration_ms` 防止把没有实际价值的微小残差提交给单帧专家。每个 finding 的 `codrax_eligibility` 会记录所需解释时长、PerfSage 已解释时长、残差及拒绝原因，运行级 `codrax.ineligible_reasons` 汇总所有拒绝原因。

`executables` 条目数就是 Codrax 最大并发数，每个条目同时最多执行一个子进程。默认真实调用为：

```text
codrax --request <单帧问题> --htrace <trace路径> --root-causes-out <结果json路径>
```

委派期间控制台按任务打印 `progress=已完成/总数`；若 30 秒没有任何槽完成，会打印一次包含当前
`endpoint → observation_id` 的心跳。硬超时仍按每个 Codrax 子进程从启动时刻独立计算。

如果内部包装程序的参数不同，可在每个条目中显式设置 `args`，支持 `{request_prompt}`、`{trace_path}`、`{output_json}`、`{thread_id}`、`{start_us}`、`{end_us}` 等占位符。每个条目必须包含 `{output_json}`；PerfSage 会在任务启动前校验全部占位符，避免批量运行后才发现结果路径没有传入。PerfSage 只读取 `--root-causes-out` 真实落盘文件，不从 stdout 猜测结论。必须是 Codrax `artifact_schema_version=1` 信封和 `trace_root_causes.schema_version=2`；每项还会按 Codrax 公共 v2 契约校验固定根因类别、连续 rank、必需线程／资源／阶段身份、有限正值 `impact_seconds`、`impact_caliber`、`causal_qualifier`、类型身份去重，以及 1～4 条非空证据。只有 `causal_qualifier=proven` 才升级为已支持根因；`frame_unproven`/`not_applicable` 只作为候选，`window_projection` 不冒充有效归因收益。`status=unavailable` 表示未形成有效根因，不表示“没有问题”。超时、进程失败、文件缺失或 JSON 不合同均仅保留为未解释项，不中断整批报告，也不写入成功缓存。

## 二进制 Trace 转换适配（可选）

PerfSage 不重写 Perfetto protobuf 或厂商 HiTrace 二进制解码器。已有稳定转换工具时，在覆盖配置中声明其落盘接口：

```json
{
  "trace_conversion": {
    "enabled": true,
    "semantic_version": "vendor-trace-converter-r1",
    "timeout_seconds": 600,
    "executable": "D:/tools/trace-converter.exe",
    "args": ["--input", "{input_path}", "--output", "{output_path}"],
    "extensions": [".perfetto-trace", ".pftrace", ".htrace", ".sys", ".sys.zip", ".htrace.zip", ".sys.gz", ".htrace.gz"]
  }
}
```

只有白名单扩展名会进入转换。转换程序必须创建 `{output_path}` 指定的 UTF-8 文本 ftrace；stdout/stderr 只用于诊断。PerfSage 会拒绝空文件、超出 `max_trace_bytes` 的结果、仍为二进制的结果以及不含受支持 ftrace 事件的结果。成功产物按原始 SHA-256、转换器语义版本和配置身份落盘缓存，随后复用与文本输入完全相同的事实提取、质量屏障和分析逻辑。`doctor --config ...` 会在长任务开始前校验可执行文件、参数占位符和扩展名配置。

Codrax 当前公开的确定性转换入口可直接配置为 `executable=codrax.exe`，并把 `args` 设为 `["trace", "convert", "--input", "{input_path}", "--output", "{output_path}"]`。该调用只承担格式转换；单帧根因协作仍使用前一节独立的 `--root-causes-out` 文件协议，两者不会混用 stdout 或结果文件。

首次接入真实数据时可先只读探测，不生成业务结论：

```powershell
python scripts/run_trace_vnext.py probe D:\traces `
  --metrics D:\exports\performance_metrics.json `
  --output outputs\vnext-probe.json
```

`--metrics` 可省略。探测结果逐文件给出格式、可用／不可用事实能力、事件数量、时钟范围、线程身份摘要、质量缺口和解析耗时；提供指标文件时还会只读检查 Trace 定位关联并汇总 matched/unresolved 数量。探测不会生成业务根因结论。

## IO 文件身份转换（可选）

目录 IO 映射：自动发现的 `local_tools/io_file_map.py` 使用 `directory_map` 模式。每个分析数据根目录只调用一次工具，工具收到如下请求（不传逐帧或逐 Trace 的 IO 请求）：

```json
{"schema":"perfsage-io-map-request/1","data_directory":"D:/case-data","semantic_version":"local-io-file-map/..."}
```

工具自行查找目录内的 map 文件，直接返回完整的 `dev → inode → 文件` 字典，格式为 `{"dev":{"ino":"file"}}`。例如 `123:456` 是完整的设备号键，`0x123` 是 inode 键：

```json
{"123:456":{"0x123":"ddd.jpg"}}
```

Trace 原始格式为 `dev 123:456 ino 0x123`。PerfSage 保留原始 inode 文本，直接按 `map["123:456"]["0x123"]` 两级键匹配上例的 `ddd.jpg`，不需要工具转换进制。不按文件名猜测，不跨设备匹配。旧解析结果中的整数 inode 和旧的 `{"schema":"perfsage-io-map-result/1","files":{...}}` 外层格式仍兼容。

PerfSage 在本次映射阶段加载字典，后续 IO 身份直接查字典；同一运行再次补查新 inode 时复用已保存的完整字典，不再次调用工具。不同数据目录分别维护字典。`--tool-dir` 指定脚本所在目录，`run` 的输入目录才是数据目录。自定义转换程序可通过 `io_conversion.mode: "directory_map"` 使用相同协议。工具需要实现此目录协议，旧的逐请求转换协议不能直接替代它。

兼容已有批量转换程序时仍支持 `batch_requests` 模式（显式自定义转换配置未指定 mode 时沿用此旧模式）。PerfSage 自己提取 Trace 中的 IO 原始身份，再交给批量转换程序：

```json
{
  "io_conversion": {
    "enabled": true,
    "semantic_version": "internal-io-map-r1",
    "timeout_seconds": 120,
    "executable": "D:/tools/io-map-adapter.exe",
    "args": ["--request-json", "{request_json}", "--result-json", "{output_json}"]
  }
}
```

PerfSage 一次批量写入 `perfsage-io-conversion-request/1`，其中每条记录包含稳定 `conversion_id`、来源身份、`dev/ino` 原始身份及实际出现区间。每条记录还包含 `trace_path`（Trace 完整路径）、`trace_directory`（Trace 所在目录）和 `data_directory`（导入时指定的数据根目录；单文件导入时为文件所在目录）。IO 工具应按每条记录的数据目录寻找配套 map 文件；`--tool-dir` 只指定脚本目录，不是 map 数据目录。旧运行未保存数据根目录时回退至 Trace 所在目录。转换程序必须落盘：

```json
{
  "schema": "perfsage-io-conversion-result/1",
  "records": [{
    "conversion_id": "io-...",
    "status": "mapped",
    "mapped": {
      "file_identity": "stable-file-id",
      "normalized_key": "app/cache/index",
      "display_name": "index.db"
    }
  }]
}
```

状态只能是 `mapped / unresolved / ambiguous / failed`。遗漏的请求会被记为 `unresolved`，转换进程失败或超时不会删除 Trace 中的原始 IO 事实，也不会阻断整批报告；任务图、`events.jsonl` 和 `analysis.json.io_conversion` 会显示缺口。成功结果按原始身份、来源内容哈希和转换语义版本缓存。stdout/stderr 只用于诊断，结果只读取 `{output_json}` 文件。

命令输出 `run_dir` 与 `report`。`report.html` 始终复用项目既有报告模板、CSS 和 JavaScript；vNext 只适配分析数据，不引入另一套视觉或交互风格。页面集合由实际数据决定：存在应用、用例、操作和丢帧明细时仍是完整六页；缺少某层级时不输出对应空页面；启动分析也不会伪装成帧分析。总览和根因/问题页始终保留。运行目录包含：

- `import.json`：不可变输入清单、内容哈希和指标快照；
- `analysis.json`：发现、分组、三账本、决策记录和建议；
- `reconciliation.json`：自动生成的分析对账包，包含指标关联、事实区间、三账本、机制分组、调查决策和未知范围；
- `report.html`：自包含报告；
- `events.jsonl`：阶段、进度、异常与降级事件，可直接用于定位；
- 工作区 `catalog.sqlite` 与 `stage-cache/`：运行记录和按内容哈希分片的阶段缓存；较大的事实载荷使用校验过的 gzip 分片，SQLite 只保存元数据，避免把整份大 Trace JSON 塞进单一数据库。
- `perfsage vnext status <run_dir>`：除阶段状态和命中数量外，`cache.by_stage.*.reasons` 会区分首次计算、校验后的缓存命中、损坏产物重算、等待并发构建后复用和相同内容复用，用于解释为什么本轮复用或重算。

Python 调用入口：

```python
from perfsage.vnext import run
result = run([r"D:\traces\target"], baseline=[r"D:\traces\baseline"],
             metrics=r"D:\exports\performance_metrics.json", workers=8)
```

只有目标目录时省略 `--baseline`。没有业务指标时省略 `--metrics`，系统仍执行基础调查，但不会把 Trace 函数耗时冒充业务丢帧或慢启动指标。

## 分阶段执行

```powershell
python scripts/run_trace_vnext.py import D:\traces --workspace outputs\vnext
python scripts/run_trace_vnext.py analyze outputs\vnext\<run_id>
python scripts/run_trace_vnext.py render outputs\vnext\<run_id>
python scripts/run_trace_vnext.py resume outputs\vnext\<run_id>
python scripts/run_trace_vnext.py continue outputs\vnext\<run_id> --additional-nodes 512
python scripts/run_trace_vnext.py revise outputs\vnext\<run_id> --constraints constraints.json
python scripts/run_trace_vnext.py status outputs\vnext\<run_id>
python scripts/run_trace_vnext.py reconcile outputs\vnext\<run_id>
```

`run`、`analyze` 和 `continue` 会自动生成或更新 `reconciliation.json`，确保每一代分析结果都有对应的 D4／D6 对账产物。`reconcile` 用于重新导出、指定其他输出位置或导入反馈；它包含指标关联、事实区间、三账本、机制分组、调查决策、未知范围和阶段耗时，但不包含原始 Trace 载荷、本地路径或凭据。可用 `--output <path>` 指定输出。

内部核验可选返回脱敏反馈，再用 `--feedback feedback.json` 导入：

```json
{
  "schema": "perfsage-vnext-reconciliation-feedback/1",
  "records": [{
    "source_id": "<对账包中的 source_id>",
    "observation_id": "<可选，对账包中的 observation_id>",
    "expected": "期望值或事件",
    "actual": "实际值或事件",
    "quality_flags": ["event_mapping"]
  }]
}
```

反馈会按契约、格式适配、算法或性能问题分类；未知的 source/observation 身份会直接拒绝，避免把其他批次的反馈错误套用。每条有效反馈同时生成一个 `feedback_reproductions` 最小复现记录，只保留稳定来源／观测身份、必要时间区间、预期、实际和质量标记，不包含本地路径或原始 Trace 载荷。

修改展示后只执行 `render`。修改分析规则后执行 `analyze`，未变化的解析、浅层观测和深层区间事实均命中缓存，仅重做受规则影响的选择、调查或聚合。失败不进入成功缓存，`resume` 会重新处理失败阶段。导入清单保存的是内容快照身份，不是“同一路径永远代表同一份 Trace”的承诺。每次 `analyze`／`resume` 都会核对当前文件内容与导入哈希；如需替换输入，应创建新任务，不要覆盖旧任务引用的文件。比较上下文或规则修订会改变分析指纹，但相同内容的解析缓存仍会复用。

`continue` 与 `resume` 不同：它只处理因唤醒图节点预算耗尽而保留了 frontier 的调查，在已完成节点之后继续遍历，然后重新计算受影响结论、分组和报告，不重新导入输入。可重复使用 `--observation-id <id>` 只续查指定观测；不指定时续查本次运行中全部可续调查。每次续查都会增加 `analysis_generation`，并把节点增量、剩余 frontier 和耗时写入 `analysis.json` 的 `continuations`。

每个可续查观测同时在 `finding.result.continuation` 中保存 `query_id`、语义版本、来源和业务依赖指纹、请求范围、已完成覆盖、质量缺口、具体的 `partial_reasons`、实际节点／深度预算、generation、停止原因和不透明续查令牌。节点预算耗尽与原始事件缺失是不同原因，不会折叠成一个布尔值。续查前会重新校验导入时的 Trace 内容哈希；路径被删除或文件内容变化时拒绝旧令牌，不会从旧解析缓存继续生成结论。

`revise` 用于改变调查约束。它不修改旧任务，而是在同一工作区创建带 `parent_run_id` 的新计划修订：解析、浅层观测和深层 Trace 事实继续复用内容缓存，只有包含约束身份的调查与下游结论重新计算。当前约束文件支持 `allowed_thread_ids`（正整数数组）和 `exclude_mechanisms`（机制名称数组）；非法类型会在创建新任务前直接拒绝。只创建修订而暂不分析可追加 `--import-only`。
分析异常和用户中断会记录为 `failed` / `cancelled` 终态及异常类型，不会长期伪装成 `running`；报告采用临时文件加原子替换，失败不会发布半份 HTML。

`status` 会同时列出阶段产物、缓存命中/未命中、分析指纹、实际区间计算后端、各 Trace 实际提取后端和复用规则。它能够直接识别“配置了 C++ 但压缩输入实际走 Python 解压/词法层”等降级，不靠日志猜测。热缓存性能可单独测量：

两次分析结果可直接传运行目录比较，不必手工定位 `analysis.json`：

```powershell
python scripts/run_trace_vnext.py compare outputs\vnext\<old_run_id> outputs\vnext\<new_run_id>
```

结果包含新增、消失、状态或影响量发生变化的机制组。

```powershell
python scripts/run_trace_vnext.py benchmark outputs\vnext\<run_id> --repeat 5
```

输出明确标记为 `application_cache_warm`，包含墙钟/CPU 中位数、P95、输入字节和 Python 峰值内存；不会把未清理操作系统文件缓存的结果宣称为磁盘冷启动。

批量压力测试与默认快速验收分离。它会生成内容哈希各不相同的 Trace，避免用同一文件去重伪造吞吐量：

```powershell
python scripts/run_trace_vnext.py stress --workspace outputs\vnext-stress --traces 100 --cycles 20 --workers 8
```

需要分档时分别使用 `--traces 100`、`1000`、`3000`；可用 `--warm-repeats 2` 同时记录事实缓存后的重复分析。结果保存到对应运行目录的 `stress.json`。该命令验证批量调度、缓存、分析与报告吞吐，不替代真实格式和业务准确性验收。

## 指标导入

`--metrics` 支持 JSON、JSONL、CSV。JSON 最小形式：

```json
{
  "records": [{
    "record_id": "jank-001",
    "side": "target",
    "metric_kind": "jank",
    "metric_definition_id": "internal-jank",
    "definition_revision": "r1",
    "count": 1,
    "scope": {"application": "example"},
    "locations": [{
      "trace_id": "target.trace",
      "unit": "us",
      "clock_domain": "trace-local",
      "start": 1000000,
      "end": 1100000,
      "thread_id": 123
    }]
  }]
}
```

目标和基线必须使用相同指标定义、修订与单位。没有可信样本配对时只输出原始计数比较，不生成 W/I/P 转移。

需要判断“计数增加究竟来自执行量增加，还是每次执行真的变差”时，可在同一个 JSON 中增加显式比较上下文。它是可选的；缺失时 PerfSage 不会猜执行分母或环境可比性：

```json
{
  "records": [],
  "comparison_context": {
    "schema": "perfsage-comparison-context/1",
    "method": "stratified_normalized",
    "matching_rule_version": "operation-execution-v1",
    "requested_universe": {
      "target": ["target-exec-1", "target-exec-2"],
      "baseline": ["baseline-exec-1"]
    },
    "exposure": {
      "target": {"execution_count": 20, "coverage_status": "complete"},
      "baseline": {"execution_count": 10, "coverage_status": "complete"}
    },
    "conditions": {"comparable": true},
    "excluded": {
      "target": [],
      "baseline": [{"sample_id": "baseline-exec-x", "reason": "capture_incomplete"}]
    }
  }
}
```

支持的比较方式为 `paired`、`stratified_normalized`、`raw_counts_only` 和 `not_comparable`。`paired` 还可提供一对一的 `matched_pairs`，每项包含 `target_sample_id` 和 `baseline_sample_id`，两侧 ID 不要求相同。规范化比较只有在双方暴露量覆盖完整且 `conditions.comparable=true` 时才生效；否则明确降级为不可比较。原始总量账本始终保留，不会被规范化结果覆盖。例如目标 20 次执行共丢 40 帧、基线 10 次执行共丢 20 帧时，报告同时保留原始差值 +20，并给出每次执行 2 对 2、规范化差值 0。

一个批次同时包含 `jank`、`startup` 等多种指标时，可在 `comparison_context.by_metric_kind` 中分别放置同结构的比较上下文。每种指标独立确定配对和资格；一种指标的 sample 配对不会被错误套到另一种指标。

启动记录使用 `"metric_kind":"startup"`，并提供 `"measurement":{"value":850,"unit":"ms"}`。启动总体账本比较样本中位数，不把记录条数当作启动耗时。可选的 `startup_type` 是外部不透明标签；同一启动记录可在 `locations` 中给出多个区间，并用可选 `phase` 标记 `response`、`first_frame`、`content` 等阶段。PerfSage 会为各阶段创建不同观测并分别对比，不要求该字段存在，也不会自行伪造缺失里程碑。

同一个 JSON 也可提供已由格式适配器确认的上屏 fence 信号：

```json
{"records":[],"present_fences":[
  {"trace_id":"target.trace","side":"target","fence_kind":"present","signal_ns":1000000000},
  {"trace_id":"target.trace","side":"target","fence_kind":"present","signal_ns":1033333334}
]}
```

上面的 `present_fences` 是独立的外部信号契约；当前 `--jank-mode present_fence` 检测器读取 Trace 中完成的 `Waiting for PresentFence_*` 标记，不会自动把 `present_fences` 或其他 jank 口径混入分析，也不存在 `auto` 丢帧口径。

文本 Trace 中如果存在平台已经确认语义的其他 present-signal 事件，可以在配置中显式声明事件和字段映射，提取为独立的 `present_signals` 事实；该适配器尚不参与本次 `present_fence` 丢帧判定：

```json
{
  "metric_source": "present_fence",
  "present_fence": {
    "period_tolerance": 0.2,
    "adapter": {
      "event_names": ["display_present_signal"],
      "display_field": "display_id",
      "layer_field": "layer_id",
      "sequence_field": "active_sequence",
      "slot_field": "slot_index",
      "refresh_hz_field": "refresh_hz",
      "virtual_field": "virtual_display",
      "assume_continuous": false
    }
  }
}
```

事件名必须由平台适配明确确认；PerfSage 不会把名字中含有 `fence` 的 acquire、release 或 GPU 完成事件猜成上屏。存在 `slot_index` 时按期望槽位差精确计数，不要求固定刷新率；缺少槽位时必须由事件、配置或 `--refresh-hz` 提供刷新周期，结果标记为估算。不同 `active_sequence`、display、layer 及物理/虚拟显示分别计算；Trace 未提供活动序列时不会跨静态或暂停区间补造丢帧，除非适配配置显式设置 `assume_continuous:true`。`metric_source=external` 时即使 Trace 中存在上述事件也不会静默切换。

## 源码核验（可选）

传 `--source-index path/to/source-index.json` 可核验代码级候选。索引格式为 `{"symbols":{"doWork":[{"path":"src/A.java","line":42}]}}`。只有唯一精确映射会标记为 `verified_unique_symbol`；无匹配或多处同名不会随意选择文件和行号。

## 当前真实验收边界

### SYS 使用官方 Trace Streamer

将官方解压目录的可执行文件、`config/` 和 `lib/` 放到项目的
`tools/trace_streamer/`。Windows 文件名为 `trace_streamer_windows.exe`，Linux 为
`trace_streamer_linux`，Linux 首次执行 `chmod +x tools/trace_streamer/trace_streamer_linux`。
工具不随 Git 源码提交；更新源码时保留这个目录即可。已在本机安装上述工具。

正式 `run`、Excel 时间窗和启动入口会自动优先使用该工具，不需要每次设置环境变量。
工具解析原始 SYS 并导出 SQLite，PerfSage 从 SQLite 按窗口查询，复用既有根因与报告；
不再经过 SYS 转文本或第二次全量 Python SYS 解析。文本 Trace 的 C++ 索引路径不变。
例如：

```bash
python scripts/run_trace_vnext.py run /data/traces --workspace outputs/analysis --config config/vnext/default.json
```

也可在配置文件中指定非默认位置（配置是本机路径，不提交私人配置）：

```json
{
  "trace_streamer": {
    "enabled": true,
    "executable": "/opt/trace_streamer/trace_streamer_linux",
    "parser_threads": 1,
    "timeout_seconds": 1800
  }
}
```

`workers` 控制 Trace 级任务并发。`parser_threads` 仅在 Windows 官方工具上通过 `-tn` 传递，默认 1；
Linux 工具不支持 `-tn`，不传此参数，工具内部线程由其自身管理。未安装工具时保持既有 SYS 读取路径；
明确配置了工具路径但文件不存在，或工具运行失败，则明确报错，不静默重跑 Python。
`doctor` 的 `sys_parser` 项可以检查当前选择。`enabled:false` 仅用于参考路径对照。

数据库按来源/工具身份保存到解析缓存同级的 `official-traces/`，解析缓存保存发现事实和
数据库定位器，不再额外生成全量 `fact-records`。数据库仍需要磁盘空间，不能把这项改动
理解为“没有缓存”。工具文件变更隔离 SYS 缓存身份，不改变文本解析版本；缓存依赖
数据库缺失或文件属性变化会使解析缓存失效。

适配已验证官方 4.3.5 导出结构：内部 ITID/IPID 映射为实际 TID/PID，时间采用纳秒、
窗口为半开区间，查询只保留已闭合调度/函数片段。D-IO 和 D-NIO 分开，caller 读取
thread_state 的关联参数，Binder 使用明确的 destination slice 关联，不把 reply 片段
开始当成回复发送时刻。唤醒、频点和频率上下限可查询；异步结束线程、filemap 原始
dev/ino、IRQ 原始载荷尚不可从当前导出恢复，能力缺口明确记录，不猜测或补造。
证据引用是 SQLite 行号，不是原始 Trace 文本行号。事件预算使用官方 received 计数，
与自研解码器原始计数不等价。这是解析后端的有意差异，根因决策规则未改。

Windows 两份真实 SYS 首次端到端生成帧报告约 117.95 秒（两个 Trace worker、
每进程一个官方解析线程、NumPy、100ms 帧长识别、不含 Codrax；应用解析缓存未命中，
未清空操作系统文件缓存）。两份均 analyzed，25 帧深分析；产物在
`outputs/official-streamer-integration-20261010-v2/20261010-125903-701891ab/`。
这个小批次结果不代表 64 核服务器的生产吞吐承诺。

合成闭环通过不等于生产验收。报告会持续显示格式、机制和质量缺口。Binder、锁、IO、FrameTimeline 与跨平台格式需按能力矩阵继续验收；无法证明时保持 candidate/insufficient。上屏信号输入和文本 Trace 显式事件适配已有公开契约，但从具体厂商 Trace 中确认哪一种事件才是 present，仍属于平台格式适配器职责。
