# 大型Android代码仓索引

PerfSage使用本地SQLite符号索引缩小源码检索范围。索引只保存源码根路径、相对路径、文件大小、修改时间、符号名、符号类型和定义行，不保存源码正文，也不会把整个代码仓发送给模型。

## 检查 ripgrep

Windows PowerShell：

```powershell
Get-Command rg
rg --version
```

Linux：

```bash
command -v rg
rg --version
```

两条检查必须都成功。只找到命令路径不代表可用，例如失效的WinGet链接可能被`Get-Command`找到但无法启动。PerfSage在建索引前也会真实执行`rg --version`；通过时打印`rg check passed`，无法启动或返回非零退出码时以`RG_NOT_AVAILABLE`停止，不会假装索引成功。

## 首次构建

```powershell
python run.py index-code `
  --code-root F:\android\frameworks_base `
  --code-root F:\android\system_core `
  --index F:\perfsage-cache\android-w.sqlite `
  --workers 8
```

同一个命令可以重复执行。未变化文件按`size + mtime_ns`跳过，只重新解析新增、修改和删除的文件。

控制台会依次打印`rg`检查结果、开始枚举文件、发现的文件总数、每检查1000个文件和每索引1000个变更文件的进度，以及各源码根完成统计。文件符号解析默认使用8个工作线程；可用`--workers`调整，但SQLite写入仍由主线程串行完成，避免数据库竞争。

建议第一阶段只纳入能够修改、并且与性能问题相关的系统组件，不要直接索引整个Android工作区。可优先纳入：

- `frameworks/base`
- `frameworks/native`
- `system/core`
- `art`
- `packages/SystemUI`
- `packages/apps/Launcher3`
- 芯片或厂商侧当前有权限修改的调度、显示、图形组件

默认排除以下非生产代码和构建目录：

- `test`、`tests`、`testcases`、`androidTest`和各类单元测试目录
- `benchmark`、`fuzz`、`sample`、`demo`和`mock`目录
- `out`、`.git`、`.repo`、`prebuilts`、`.gradle`、`.idea`和`node_modules`

只有在诊断测试框架自身时才增加`--include-non-production`显式纳入这些目录。索引与`rg`兜底检索共享同一份默认排除规则。

## 分析时使用

```powershell
python run.py analyze-frames input.json `
  --code-root F:\android\frameworks_base `
  --code-root F:\android\system_core `
  --code-index F:\perfsage-cache\android-w.sqlite `
  --output output.json
```

也可以在内部配置的`workflow.code_index_path`中固定索引路径。内部直接调用`SolutionMiningWorkflow.run`时，可传入`code_roots`和`code_index_path`。

```json
{
  "workflow": {
    "code_index_path": "/var/lib/perfsage/code-index.sqlite",
    "cpu_concurrency": 8
  }
}
```

索引文件必须放在跨进程保留的受保护目录，不要放在每次任务会清理的临时目录。运行行为为：

1. 配置了索引路径但文件不存在：报告流程自动首次构建，日志阶段为`code_index_build`，并持续输出上述进度。
2. 索引已存在且覆盖当前全部源码根：直接打印`code_index_cache status=hit`及文件/符号数量，不扫描源码、不重复构建。
3. 新增源码根：自动执行一次增量构建。
4. 已有源码内容发生变化：为了避免每份报告都扫描百万行代码，不自动探测；在代码版本更新后显式重跑`index-code`增量刷新。
5. 未配置索引路径：打印`INDEX_PATH_NOT_CONFIGURED`并使用有界实时检索；大代码仓不应采用此模式。

检索顺序为：

1. 从根因证据、主线程阻塞函数、锁函数、CPU竞争线程和IO文件提取锚点。
2. 索引中优先查找同名类型或函数定义。
3. 每个根因只读取少量命中点附近源码。
4. 索引没有命中时回退到有界`rg`检索。
5. 模型只能引用返回的`source_id`，不能编造文件和符号。

有源码命中且责任归属门禁通过时，帧级建议才输出结构化`code_changes`。模型只负责填写真实`source_id`、改动类型、目标符号、修改说明、实现草图、前置假设和置信度；最终的`relative_path`、行号与检索锚点由PerfSage根据`source_id`回填，不能由模型生成。目标符号不在引用片段中时，整个模型结果会被确定性校验拒绝。

未提供内部代码仓时，Android 16模式自动读取内置AOSP快照。AOSP快照默认是机制依据，不是责任代码。只有Trace里的真实函数、服务或调用栈符号能够归属到Android系统实现时，修改位置才标记为`AOSP_UPSTREAM_REFERENCE`并展示“AOSP参考修改点”。`UI_Measure`、`RT_DrawFrame`等映射阶段名、应用私有IO路径、GC/JIT/Shader运行时机制符号本身都不足以证明系统责任；这类问题保留官方/AOSP参考角标，但不生成AOSP代码修改蓝图。内部代码仓一旦提供便覆盖该缺省路径。

输出中的`code_ownership.owner`取值为`android_system`、`application_or_product`或`unknown`；`basis`记录确定性归属依据，`aosp_code_change_allowed`是AOSP修改点的唯一门禁。内部适配不得为了提高代码级建议数量而放宽或绕过该门禁。

`code_changes`是供工程师审查和后续实现的代码修改蓝图，不是可直接应用的补丁。当前检索片段不足以安全重写完整函数；如果源码未命中，字段为空并降级为机制级建议，同时保留`missing_code_context`。

当前默认每个根因最多6个锚点、4段源码，每段为命中行前后12行。SQLite中的绝对根路径不会进入模型输入；模型只看到`code-root-N`、相对路径和命中片段。

## 内部接入注意事项

- 索引文件本身包含内部源码的绝对路径，应按涉密构建产物管理，不得外发。
- 外部模型模式默认禁止传入`code_roots`。只有数据同时标记`external_validation=true`、`synthetic_public_evaluation=true`和`public_code_evaluation=true`时才允许公开/合成代码评测；任何内部源码均不得使用这些标记绕过隔离。
- 无权限源码不会被索引。检索不到时保留`missing_code_context`，不得伪造代码位置。
- 生产环境仍建议把首次建索引作为部署准备任务运行，避免首份报告等待；忘记预建时报告流程会自动构建且打印进度。之后按代码版本或每日增量刷新。
