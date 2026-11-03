# codrax 独立版本帧匹配 V1

## 当前 AOSP 帧长规则

与 cleanup 的 66e2d144 同步：jank_frames × 周期优先，其次 onVsync 起点，最后
取前一 doFrame 结束时间；终点均为当前 doFrame 结束。不改变外部目标帧列表及
既有丢帧判定。返回 start_ns/end_ns 是该窗口，原始 doFrame 边界单独保留。
无可靠窗口时 start_ns 为 None、window_status 为 unavailable；诊断帧长也为
None，不能再按单 doFrame 补值。完整规则与字段见集成契约。
更新源码后须重建原生库；不随本次提交分发本机编译二进制。

## 正式内存接口与 Excel 调试入口

`match_versions(target_frames, baseline_root, *, target_root, workers=1, ...)`
一次接收全部目标 Trace 的待匹配帧，不接收 Excel 路径。target_frames 为非空
list/tuple，每项包含 trace_path、frame_id、thread_id、start_ns、end_ns。
路径为目标根目录内的绝对路径或相对该根目录的路径；四个数字字段为非负 int64
Python 整数，纳秒区间为半开区间，end_ns 必须大于 start_ns。不接受 bool、float
或数字字符串；Python 整数不受 Excel 的 15 位限制。调用方输入不会被修改。

`workers` 限制同时执行的“完整用例名 + 执行 ID”组数，范围 1..64，默认 1。
两侧目录发现及操作准备在分组前统一执行，仍沿用现有串行操作工具调用。
每组全部目标/基线 Trace 和目标帧整体送入原生入口，不拆开同组的一对一匹配。
使用标准库 ThreadPoolExecutor，有界提交，无额外进程或组内线程池。

`python run.py --input-excel ... --target-root ... --baseline-root ... --workers 4`
保留 Excel 调试方式；命令行读取 Excel 后转换为同一 target_frames 结构并调用
正式接口，JSON 仍仅输出标准输出。旧的 Python `input_excel=` 参数不再支持。

返回内存 dict，key 为 (目标绝对路径, 帧 ID 字符串)，value 为基线帧字典或 None。
字典顺序保持目标输入顺序，诊断回调在所有组成功结束后于调用线程执行一次，组按
用例名/执行 ID 排序。没有 output_dir，也不生成匹配结果或诊断文件。

任一组失败则停止后续提交，协作取消其他活动组并等待退出、清理临时目录，再抛出
包含用例和执行 ID 的异常（保留 cause），不返回部分结果。调用方取消沿用
InterruptedError。cancelled() 必须线程安全；外部操作工具仍需等待返回或超时。
work_dir 仅为临时交换文件父目录。基线不存在等未匹配条件仍正常返回 None。

提供方更新整个工具目录；调用参数和原生 ABI 不变，帧窗口按上述规则更新。调用方将原 input_excel 参数
迁为 target_frames；仅需 Excel 调试的用户继续使用原 run.py 命令。
回退时停止调用并换回旧完整目录及旧 API 调用方式，不涉及服务或数据库迁移。
契约与职责图见 [集成契约](docs/integration-contract.md)。

## 下载后构建一次，交付整个文件夹

```bash
# 从工具分支下载 ZIP 并解压，进入其中的 codrax-frame-matcher 目录
# 构建前将 scope_catalog.py 及配套文件放入 local_tools/
python3 -m pip install -r requirements.txt
bash setup-linux.sh
```

脚本最后输出 `delivery/<构建批次>/codrax-frame-matcher` 的绝对路径。
只把这个完整运行目录给使用者，不需要交付构建环境或仓库其他目录。
使用者按目录内 README.md 直接 import，无需安装本工具或编译。
后续更新：停止调用，保留旧目录，用新版完整目录替换，再重新运行。
业务数据和配置保存在目录外。构建与使用机器需要兼容的 Linux 架构和系统运行库。

源码包可移至其他目录或机器运行，无需安装原项目或启动服务。Python >=3.10，
依赖 openpyxl；原生构建使用 C++17 的 MSVC/Clang/GCC。Windows 的 Clang 需要
Visual Studio C++ Build Tools；预编译 DLL 需要对应的 Microsoft VC++ Runtime。

## 安装与调用

### Linux 自行部署

使用 `codrax-frame-matcher-linux-source.tar.gz`，在目标 Linux 机器上构建 `.so`。
准备 Python >=3.10（含 pip）、Bash 和支持 C++17 的 g++/clang++。
例如 Debian/Ubuntu 的系统依赖可由管理员安装 `python3-pip g++`；
先确认系统 python3 的版本满足要求。包不绑定 x86_64 或 ARM64，按目标机器本机构建，
但 Linux 两种架构均尚未在本机完成构建验收。

```bash
tar -xzf codrax-frame-matcher-linux-source.tar.gz
cd codrax-frame-matcher-linux
python3 -m pip install -r requirements.txt
bash setup-linux.sh
# 将现有 scope_catalog.py 和配套文件放入 local_tools/
# 若操作工具有额外依赖，安装到当前 Python 环境。
bash run-linux.sh \
  --input-excel /data/janks.xlsx \
  --target-root /data/target \
  --baseline-root /data/baseline
```

安装脚本使用现有 Python 环境，先检查源码摘要与 openpyxl 依赖，再构建
`lib/codrax_matching.so` 和配套摘要回执，最后检查 Python 依赖、动态库加载及 ABI。
`source-manifest.json` 使用跨平台 `/` 路径，shell 脚本使用 LF 换行。
`BUILD_JOBS=2 CXX=g++ PYTHON=python3 bash setup-linux.sh` 可控制构建并发和工具。
离线环境可使用 pip 标准 `PIP_NO_INDEX`/`PIP_FIND_LINKS` 指定已有 wheel 目录。
这些脚本不会安装系统包或修改系统服务。

当前脚本不执行 `pip install -e`，不需要 setup.py 或 setup.cfg。
构建成功后自动生成完整运行目录，携带 requirements.txt，不复制 Python 环境或第三方包。
使用者在现有环境按 requirements.txt 安装依赖，操作工具的额外依赖也安装到同一环境。

```bash
python3 -B check_install.py
```

检查通过代表安装和 ABI 可用；输出中的 operation_adapter_present 仅检查工具文件
存在，不表示自动操作识别或真实数据匹配已经验收。Excel 中的 Windows 盘符路径
需要改为 Linux 实际路径，或使用相对于 target-root 的路径。Python 帧匹配返回内存
字典；命令行将该映射的 JSON 输出到标准输出，不保存结果文件。Trace 目录只读即可。
该能力是批处理工具，直接运行或由现有任务系统调用，不需要 HTTP 服务或 systemd。
升级使用新的解压目录重新构建，保留旧目录即可回退；不要在构建时覆盖正在使用的库。

### Windows

```powershell
python -m pip install -e .
python build.py --output lib/codrax_matching.dll --incremental --cache-dir D:/codrax-cache --jobs 4
python run.py --input-excel D:/data/janks.xlsx --target-root D:/target --baseline-root D:/baseline
```

Linux 输出名称为 `lib/codrax_matching.so`，macOS 为 `lib/codrax_matching.dylib`。
也可通过 `--library-path` 指定配套库，通过 `--frame-platform aosp|harmony|auto`
指定帧平台。共享目录找文件严格沿用 master，只接纳直接位于 `hitrace/` 下的
原生 SYS `.sys` 和命名操作列表；不自动接纳 `.ftrace/.systrace`、压缩包、HTML、
Perfetto protobuf。不要仅重命名文件扩展名；SYS 转文本是另一个独立接口。

默认沿用现有 frame_duration 检测（默认阈值 33.3 ms）标注基线帧状态，目标待匹配
集合始终由 target_frames 决定（Excel 仅供 run.py 调试入口转换）。与已有任务严格对照时，通过 `--config-path` 传入同一分析
配置快照，尤其保持 jank_detection、阈值及平台一致；支持 frame_duration 和
jank_event_sync。配置对象沿用项目递归合并规则，外部工具、LLM 与报告仍不启用。

将你现有的 `scope_catalog.py` 及其依赖放在包内 `local_tools/`，或使用
`--tool-dir` 指定工具目录。它是必要外部依赖，本包不包含私人操作解析工具。
操作数据从所选共享目录中的原始 `用例名_stepinfo.txt` 获取。工具只是沿用项目
共享目录流程的解析适配器，不需要手工填写操作表或逐帧提供操作。
调用协议与项目相同：

```text
python scope_catalog.py --request-json REQUEST --result-json RESULT
```

请求包含 side、data_directory、operation_files，以及 source_id/trace_path 等
sources 信息。返回既有 `perfsage-local-tool/1` 的 records 或操作记录数组。
每条操作含 test_case_name、execution_id、operation_name、start_us、end_us，
time_domain 为 trace 或 unix（unix 需要 Trace 有有效时钟映射）。工具失败、超时或
记录非法明确报错，不猜测操作；超时通过 `--tool-timeout-seconds` 指定。

## 原生二进制 Trace 按多窗口转文本

独立接口 `export_trace_text` 输入 SYS 二进制文件路径、多个时间窗口和输出路径：

Linux 构建脚本生成完整运行目录，使用者将该目录的 src 加入 sys.path 后即可
导入两项普通 Python 函数，配套原生库自动从 lib 加载；不需要安装本工具，
也不需要编写 ctypes、C ABI、数组或句柄适配。详见运行目录内 README.md。

```python
from codrax_frame_matcher import export_trace_text
result = export_trace_text(
    '/data/capture.sys',
    windows_ns=[(1000000000, 1100000000), (2000000000, 2200000000)],
    output_path='/data/selected.ftrace',
)
```

Linux 命令行（可重复指定 `--window START_NS END_NS`）：

```bash
bash run-linux.sh export-text --input /data/capture.sys \
  --window 1000000000 1100000000 \
  --window 2000000000 2200000000 \
  --output /data/selected.ftrace
```

窗口是原始 Trace 时钟的整数纳秒、半开区间 `[start,end)`；C++ 合并窗口并集，
重叠事件只输出一次，不按多个窗口重复解析文件。输出为一个 UTF-8 ftrace 文本，
时间戳使用整数秒和九位小数，保持纳秒精度及原解码器的事件顺序。没有窗口内事件
时只输出注释头，written_events 为 0。默认不覆盖已有文件，显式 `overwrite=True`
或 `--overwrite` 才允许替换；失败、取消、预算超限不会替换原有文件，临时输出清理。

SYS 头定位、格式表、字段解码和 CPU 页合并均复用现有 C++ Reader；Python 只做
路径/参数装配、取消和输出发布，不调用 Python 二进制解析或外部转换工具。转换
不依赖 Excel、StepInfo 或 scope_catalog.py，也不自动改变帧匹配的原生直读路径。
当前只支持现有原生 OpenHarmony SYS 容器，不支持 Perfetto protobuf 等其他二进制。

仅对窗口内事件解码和写出，扫描仍需建立整份 SYS 的元数据及原始页目录，不宣称
任意窗口都可直接随机读取。未匹配格式表的窗口内事件计入 selected_unknown_event_ids，
此时 complete=false，不能视为完整导出。不可表示为 UTF-8 单行的负载不直接写成
破损文本：换行/NUL/反斜杠按 C 风格转义，非 UTF-8
负载的高位字节用 `\xHH` 表示，事件前附 codrax_byte_escaped_event 注释并增加
escaped_events，此时 complete=false。已知字段越界或原始页损坏仍显式失败。
此文本是解码字段表示，不承诺与官方工具 print fmt
逐字相同；ftrace flags 列是占位符，不能据此推断中断开关或抢占状态。

窗口边界不补造 Begin/End，也不带入窗外上下文；跨边界调用可能不完整，后续分析
应自行选择足够上下文。返回结果含扫描数、写出数、未知事件数、输出字节和耗时。
API 可传 cancelled()，CLI/API 均支持 max_input_bytes、max_events、max_line_bytes、
max_output_bytes 对应预算（CLI 使用连字符）。Linux 需要重新构建配套 .so，旧库
缺新增能力会明确报错。

两项 Python API 的常规调用方式：

```python
from codrax_frame_matcher import match_versions, export_trace_text

matches = match_versions(
    target_frames=[dict(trace_path='/mnt/share/target/case_A/hitrace/target.sys',
                        frame_id=41, thread_id=100,
                        start_ns=1000000000, end_ns=1080000000)],
    target_root='/mnt/share/target', baseline_root='/mnt/share/baseline', workers=4,
)
text = export_trace_text(
    trace_path='/data/capture.sys', windows_ns=[(1000000000,1100000000),(2000000000,2200000000)],
    output_path='/data/selected.ftrace',
)
```

## Excel 与目录（帧匹配）

只需一张 `target_janks` 表，第一行字段固定为：

| trace_path | frame_id | start_ns | end_ns | thread_id |
| --- | --- | --- | --- | --- |
| 首页滑动_A/hitrace/target.sys | 41 | 1000000000 | 1080000000 | 100 |

路径可相对 target-root 或为其内部绝对路径。frame_id 是输入的开始帧 ID；V1
必填 `thread_id` 指目标 Trace 内真实线程 ID，只在这个线程内按帧 ID 查找。
Excel 时间允许推算误差，不要求精确相等。同线程同 ID 多候选时，选开始时间距离
Excel 开始时间最近的唯一候选；等距歧义返回未匹配。
目标窗口取 `min(Excel开始,实际开始)` 和 `max(Excel结束,实际结束)`，保持半开区间。
基线限定对应执行 ID、操作内的精确同名线程和同类帧，跨版本 TID 可以不同。
返回 key/value 不变；内存诊断增加 `resolved_target_frame` 和 `target_window`。
AOSP／卓易通的目标和基线均从同线程、关联 doFrame 的 `jank_event_sync` 提取计数，
不增加 Excel 列。有合法 `jank_frames` 时，匹配帧长为计数 × 配置帧周期（默认 16ms），
沿用 master 的纳秒舍入及最少 1ns 半开窗口保护；没有合法计数时回退真实 `end-start`。
有效计数低于丢帧阈值仍参与帧长比较；阈值（默认 >6）只决定是否标记为丢帧。
例如 3 对应 48ms，默认阈值下不是丢帧，但属于有效候选。鸿蒙继续使用自身实际帧长。
时长相似度和最长帧排序都使用同一匹配帧长，不使用扩大的采集窗口长度。
`target_features`／`baseline_features` 保留实际帧长、匹配帧长、计数、来源及丢帧标签。
返回结果的开始/结束时间仍是 Trace 内实际帧边界，推算严重度窗口单独保留在诊断中。

匹配优先级：对应关键事件（例如 resume）后的首帧最高；其次是相同事件前后 1 秒内、
相对事件偏移接近的候选；再使用既有准入规则的可信候选；仍无可信候选时，从同操作、
同名线程及同类帧中以最长匹配帧长兜底。关键事件复用既有生命周期/输入事件识别，
按类型、出现序号及已知语义配对，不把任意普通 Marker 都视为关键事件。
维持整组一对一和顺序约束，不复用基线帧。候选不足、无法唯一确定对应线程、平台
不符或没有对应操作时仍可未匹配，并附原因。最长兜底和等长择一标记为低置信度，
不声称找到唯一等价帧。诊断 `selection_tier` 区分首帧、1秒邻近、可信候选和最长兜底；
原 `score` 仍是未校准相似度，不是概率。新优先级仅更新独立工具，cleanup 待验证后另行接入。
此更新涉及 C++，已有部署须重新运行 `bash setup-linux.sh` 构建新库，再交付完整目录。
Python 明确拒绝旧库，不能只更新 Python 后继续加载旧库。
target-root 必须显式选择目标版本的共享根目录，baseline-root 选择基线版本的
共享根目录，两者均应包含对应 Trace 和集中存放的 StepInfo 文件；不再猜测较小的
用例父目录，避免遗漏集中操作数据。Linux 使用已挂载且当前账号可读的路径。
指定线程内没有对应帧 ID 时返回 target_frame_not_located，不按时间改选其他帧或线程。
所有编号和纳秒时间列建议设为文本；超过 15 位的数值单元格拒绝，防止精度丢失。
时间属于各自 Trace 原始时钟，不能传毫秒、微秒或 Unix 时间。
重复的目标绝对路径 + frame_id 拒绝，不覆盖结果。

两侧目录均保留 `<完整用例名>_<执行ID>/hitrace/Trace` 布局，按最后一个下划线拆分。
`用例名_stepinfo.txt` 可在所选版本根目录下集中存放，或放在既有 casesteptime
目录。直接复用项目 case_identity、attach_inventory 和 local_tools.collect 的
身份、命名文件选择及操作序号规则。相同用例和执行 ID 的全部 Trace 同批送入 C++，
再由现有 operation_identity 和 plan_frame_matches 按应用、操作名称及序号整组匹配。
不跨执行 ID/操作寻找替代，不逐丢帧调用匹配器。候选帧目录保留正常帧和异常帧；
仅输入指定帧作为待返回目标，不以达到丢帧阈值为前提，不执行根因、调度测量或报告发布。

目标侧按输入 thread_id 限定线程，再按帧 ID 和近似开始时间定位，只保留该 TID 的信息；基线在
各自 Trace 中按目标线程名和实际帧类型定位对应 TID。仅在相同操作内产出同类帧的
线程才是候选；同名但不产出帧的普通工作线程不参与。线程名缺失、找不到或仍有多个 TID
均返回未匹配，不退到其他线程。跨版本不比较数值 TID；不同线程名进一步分组，
不会在同一操作中混配。公开输入和内存返回字典格式不变。

原生采集分两阶段：先定位目标帧线程，再只收集基线同名线程的帧边界用于确认
对应 TID，同时保留必要线程/进程/时钟身份；释放定位数据后才
定向采集选中 TID 的扁平 Marker 区间和匹配特征。不生成完整调用树、调度、IO、
线程生命周期等分析事实；只复用 Store 的窄读适配，不填充完整分析数据。
SYS/Text 均在负载解码前跳过非选中线程的 Marker。身份定位和定向采集可能各
扫描一次文件，不等于只读取目标窗口。此更新包含 C++ 改动，提供方需要重建
原生库后交付完整工具目录；Python 客户端明确拒绝缺少新采集契约的旧库。

定向保留范围限于待匹配操作、目标合并窗口及关键事件所需的前置 1 秒上下文；同步和
异步 Marker 保持真实 B/E、S/F 配对，保留跨边界的必要区间，不伪造闭合事件。
选中线程在无关操作时段的区间也不进入匹配目录。可通过 on_diagnostics 查看
`identity_acquisition` 和 `matching_acquisition` 中实际保留的 TID、Marker 数。

操作准备顺序与共享目录接入一致：完整选中根扫描 -> 按完整用例名绑定 StepInfo
（target/baseline、root、selection_root 隔离）-> 统一调用 collect 准备所有执行的
操作序列 -> directory_scopes 校验用例/执行 -> 按执行分批匹配。操作不在逐帧或
逐匹配组内重新获取。实际操作文件、来源、准备状态与合格序列只保留在本次调用
内存中；任一已选来源缺少适用操作目录明确报错。

目录发现以 master `183454d0` 为基准，复用抽出的公共扫描核心、原忽略名单和
`shared_directory_kind` 分类，唯一的输入类别差异是排除 inode/io_map。
仅收集 `<用例名>_stepinfo.txt` 和直接位于任意 `hitrace/` 下的 `.sys`；不再增加
log 黑名单、采集目录白名单或其他自定义剪枝。master 本身会枚举非忽略目录
（包括 log），这不等于读取其中普通文件内容。非候选文件和 inode 在叶文件
stat 前排除；候选文件复用一次 no-follow stat，目录枚举前后校验身份，不跟随
符号链接/junction。集中操作文件的位置及按用例/执行绑定方式与 master 一致。

## 输出与 Python API

返回的 Python dict 以 `(绝对目标路径, 帧ID字符串)` 二元组为 key，value 为
`{trace_path,frame_id,start_ns,end_ns}` 或 None。没有 output_dir 参数，不写匹配
结果或诊断文件。需要诊断时传 `on_diagnostics=callback`，callback 接收内存中的
诊断 dict（含 groups 和 operation_metadata）。匹配评分是未校准相似度，不是准确率；
近似候选与主选规则沿用现有算法。CLI 的 stdout 使用二元组的 JSON 编码作为 key。

独立包的基线选择优先级为：先满足原有应用/用例/执行 ID/操作、事件及行为证据准入，
在整组顺序与一对一约束下保持可靠匹配覆盖，再优先较长的合格基线帧，时长相同
按既有评分和时间参照选择；仍有完全相同的歧义时不强选。正常基线帧之间、多个
基线丢帧之间均适用，不要求帧长最接近目标。仅“帧更长”不能让不合格候选准入。
C++ 通过可靠边覆盖增益、基线时长等级增益及原分数实现整组优化，不做 Python
逐帧重排；相似度仍是未加优先级增益的原值。新策略在诊断中标识为
`exact_operation_frame_correspondence/4-longer-baseline`。这是独立入口的有意业务
变化，原项目默认分析入口及冻结 `/3` 算法不变。
配套 Python SDK 会检查原生返回的策略标识；旧库不支持时明确要求重新构建，
不静默沿用旧策略。

```python
from codrax_frame_matcher import match_versions
mapping = match_versions(target_frames, '/baseline', target_root='/target', workers=4)
# mapping[(absolute_trace_path, frame_id_string)] -> baseline dict | None
```

API 可传入线程安全的 cancelled()，在扫描、组间和原生计算中协作取消。外部操作
工具正在运行时，取消要等该工具返回或达到工具超时；V1 不宣称可中断外部工具。
按用例名和执行 ID 有界并发；workers 默认为 1，允许 1..64，
同时只驻留活动组的原生数据，不同时驻留整个版本。既有 scope_catalog.py 协议仍需要临时
JSON 文件；SDK 使用 TemporaryDirectory，成功、失败和取消均清理，默认不留下运行
目录。可选 work_dir 只指定临时目录的父目录，不是结果目录；未指定时使用系统临时
目录（受 TMPDIR/TEMP 等环境变量影响）。默认不积累各组的诊断文档，除非指定回调。

## 源码导出与验证边界

在原项目运行 `python tools/export_frame_matcher.py --output <新目录> --library <配套库>`。
Linux 源码交付使用 `--output <新目录> --linux-archive <输出.tar.gz>`，不传 --library。
导出只包含必要 Python 模块、同源 native 构建闭包及第三方许可证，不包含 Trace、
私人配置、服务数据库或原项目的运行环境。构建闭包首版沿用完整原生编译模块集，
因此源码中保留其他内核模块，但匹配入口不会执行它们；未维护第二套匹配算法。
不传 --library 时为纯源码包，接收方自行构建。source-manifest.json 用于核对交付文件。

验证必须区分输入测试、合成 Trace 原生集成测试、真实 Trace 和现场验收。
合成回归通过不代表现场匹配准确率已确认。构建或运行失败保留原来的项目入口；
回退只需停止使用独立包，不涉及服务、数据库迁移或已有报告。

### 本机验证记录（2026-10-30）

Windows Clang C++17 实际构建通过。原独立包 11 项测试通过，覆盖批量操作匹配、
与完整入口对应关系对照、执行 ID/操作隔离、帧身份与时间冲突、Excel 精度、工具
失败与超时、取消和移出项目后运行；相关匹配及工具回归共 45 项通过。另有一项
旧工具测试要求 `stage=parse` 日志而失败，已用原部署库复现，未修改其断言。

现有两份真实 SYS 的 3 个目标帧通过新原生入口定位并匹配，基线引用与完整入口
一致。本次操作边界人为构造，仅验证真实 SYS 原生调用与对应关系一致性；使用方
实际 scope_catalog.py 的自动操作识别及现场准确率仍待提供工具和数据后验证。
Linux/macOS 构建及运行未在本机验证，4000 份 Trace 的容量与吞吐尚未验收。
共享目录修订追加集中操作文件、多个执行一次准备、同执行多份 Trace 共用操作、
其他用例文件不借用、缺少基线操作以及显式共享根目录的测试；原生匹配算法未变更。
共享目录修订后的独立包测试共 15 项通过，包括项目外运行和 Linux 源码归档校验。

多窗口导出与 SDK 安装修订后，77 项测试通过（原生构建后执行），覆盖时间窗口
并集、精确半开边界、页内回退时间戳、预算、取消、失败清理、字节转义，以及原有
SYS 解码和共享目录匹配。全新虚拟环境 editable 安装后，两个公开 Python 函数均在
隔离模式下调用通过，未配置项目 PYTHONPATH 或显式库路径，也未编写用户绑定代码。
真实 SYS 三个窗口写出 58,572 条事件，与参考解码选中计数一致；7,716 条显式转义，
因此 complete=false，不能将计数一致当作未转义文本的语义等价验收。

内存返回修订：帧匹配移除结果目录与结果/诊断落盘，临时工具交换文件自动清理，
诊断改为可选回调。对应匹配和文本导出共 35 项回归通过，其中匹配最终复核 15 项通过。

较长基线优先修订：原生构建及 67 项相关测试通过，SDK 最终复核 19 项通过。
现有真实 SYS 的 3 个目标帧在新策略下均匹配成功；该烟测使用合成操作窗口，
不代表实际操作工具或准确率验收。旧策略库的实际拒绝与临时文件清理也已验证。
