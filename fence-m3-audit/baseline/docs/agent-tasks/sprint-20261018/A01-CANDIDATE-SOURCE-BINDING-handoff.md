# I01-CANDIDATE-SOURCE-BINDING — 显式候选执行源身份接线

状态：窄接线代码已交付待独审/集中集成。真实候选尚不存在，未生成候选或真实构建收据，未执行原生、未发布。

## 文件与真实调用

独占目录 `outputs/sprint-20261018-a01/candidate-source-binding/`。

- `execution_binding.py`：公共 `ExecutionBinding`；直接复用现有 `build_native.py` TU选集和build.json的 `sources/artifact_sha256`，运行时直接调用正式 `native_unit.implementation_identity`。只负责验收身份与文件/已载代码校验，不实现计算/求解/比较规则。
- `staged/tests/g02_external_version/{guard.py,run_chain.py,native_chain.py}`：原R2代码的3个显式身份端口。`run_chain.main → ExecutionBinding → guard.verify_freeze/bind_candidate → native_chain.check`；同一个对象在每组前、`finally`后核验。原业务组函数不变。
- `staged/tests/g02_external_platform/run_platform_cases.py`：原R2入口加入同一对象，显式候选及sidecar须匹配；每case前/后核验；原执行器、字段投影和所有业务断言不变。
- `prepare_ports.py`、4份`patches/*.patch`及`patch-manifest.json`：机械可复现的before/after SHA与窄patch。patch路径只指向本独占staged镜像，不能对原作者包应用；现成镜像可直接运行，无需改作者封存。
- `check_ports.py/checks.json/checks.log`：28项局部检查，含实际71个Python/报告模块来源与已载函数代码核验；不加载业务库。

固定输入：VERSION-R2 `621dc2fbf417fe502ef0ff8cc42d1207a16418adc29e409176f28e1c99dd35eb`；PLATFORM-R2 `8878d42711454a0835531de57ca13b24c5819bb931069fe87803b3addf109a74`；独审 `301070873a06ff9a8239294c444f4c2804fc8a08ecac99437eedc35ae1b3f0c2`。原作者delivery/文件/stopped双绑定严格核验。V07不在本任务改动范围。

## 核准的窄接口

领航已核准 `execution-source-binding/1` 是验收入口身份，非业务授权。JSON精确字段：

```
schema: execution-source-binding/1
original_deliveries: {version|platform: {path, sha256}}
suite_freezes: {version|platform: {path, sha256}}
integration_delivery: {path, sha256}
execution_sources_snapshot: {path, sha256}
candidate: {path, sha256, build_path, build_sha256}
```

`execution-source-snapshot/1`仅保存另一份明确身份：

```
schema: execution-source-snapshot/1
integration_delivery: {path, sha256}
native_sources: {项目相对path: sha256}
python_report_sources: {项目相对path: sha256}
execution_tools: {项目相对path: sha256}
```

Python调用签名：`ExecutionBinding(path, expected_sha256, *, suite_name, execution_suite, root=ROOT)`；端口为 `verify_sources()`、`verify_suite()`、`verify_runtime()`。无隐式最新文件、allow_drift、ignore_guard或批准bool；入口必须同时给绑定路径及显式SHA。

最终集成交付由领航唯一A01提供，预定 `outputs/sprint-20261018-a01/final-integration/delivery.json`。**当前不存在，不能造占位**。其 `files`必须为项目相对path→SHA字典，至少有实际native生产目标；其中每个`native/`、`src/perfsage/`、`static/`、`templates/`源必须映射到当前执行快照；所有列入native选集的源与真实build侧车还须精确相等。不是只有“metadata通过”的任意JSON。

原freeze保留历史source_guard；原freeze、seal、语料、cases、期望、非接点套件代码和版本内容逐项不变。运行中的4个接点文件和公共helper完整bytes额外纳入新执行快照。仅显式新绑定分支选择新执行源身份，旧缺省校验仍完整保留；未新增默认回退或全局guard monkeypatch。

## 检查闭环

- 当前真实build脚本选集为69个TU+65个头，直接解析其现有base/unit_names字面选集，不把全目录cpp视为编译集合。形状变更、不完整/多余TU、少头、build侧车集合不等都会拒绝。
- 所有产品Python、报告模板/脚本及执行工具按完整集合和内容hash核验，新增/缺失/漂移均拒绝；集成delivery、snapshot、binding、candidate、sidecar每组前后均复核。
- 原生加载身份须ABI严格int=1且artifact SHA匹配；identity函数来源亦核验。默认路径和历史104候选拒绝。没有真实候选不会发起计算。
- 候选或build尚不存在时抛出明确`CandidatePending`；helper及两个新绑定入口输出`prepared_not_run`、退出2，不生成binding成功占位。错SHA、漂移和非法身份仍为拒绝，不降格成通过。
- 新入口要求fresh process，拒绝已预载产品模块。执行后检查全部已载产品模块实际文件、模块函数和类方法来源，并仅编译已钉住的源码（不exec）比较已载函数code，拒绝同路径陈旧pyc/替换函数；标准库生成的类方法不误认为产品算法。
- VERSION每group、PLATFORM每case使用同一显式对象，前验与finally后验均在真实循环内；漂移不能留下成功退出。PORT参数缺省仍走原校验逻辑。
- PLATFORM有绑定时输出限于绑定文件父目录的`platform-runs/`新子目录，避免写旧作者目录；VERSION绑定运行输出必须位于项目内。

## 实际检查与成本

`runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a01/candidate-source-binding/check_ports.py`：**28 passed/0 failed**。包括精确集合、缺TU/头、额外未编译TU、artifact/source漂移、缺文件/default路径、错误ABI/加载身份、集成交付漏源、同路径旧函数代码、原封存和4个文件的所有非身份函数AST不变。实际导入71个产品/报告模块并验证来源，无业务DLL加载/原生调用。

纯文件simulation只使用标明`SIMULATION ONLY`的普通文本和`simulation-receipt.json`，不是candidate/build证据，不用于真实CLI binding或原生通过。源检查最初过宽的ctypes审计阻断了Windows标准库kernel32初始化；该失败保留，随后仅准许标准库kernel32，仍禁止任何业务库加载。局部开发也修正了对typing生成方法的误判，最终实际模块检查通过。

文件身份IO局部成本：134 native文件、308 Python/报告文件、12执行工具、约6.14MB，优化重复Path.resolve前1.65–1.75s/次，最终0.63–0.70s/次。每个文件仍实际解析路径并读hash，没有stat缓存或跳过；只测文件身份校验，未声称包含全部原生/恢复/加载验证成本。非Trace热路径，无真实4000份验收。

## 集成后真实命令

以下命令由领航在正式final delivery与新候选均封版后执行。`<...>`必须替换为那份真实产物的SHA/路径，不允许用本地simulation：

```
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a01/candidate-source-binding/execution_binding.py snapshot --integration-delivery outputs/sprint-20261018-a01/final-integration/delivery.json --integration-sha256 <真实final-delivery-SHA> --output outputs/sprint-20261018-a01/candidate-source-binding/runtime/execution-sources.json
```

统一构建由领航执行现有build_native，保持来源不变；再绑定真实输出：

```
runtime/venv/Scripts/python.exe outputs/sprint-20261018-a01/candidate-source-binding/execution_binding.py bind --snapshot outputs/sprint-20261018-a01/candidate-source-binding/runtime/execution-sources.json --snapshot-sha256 <上一命令的真实SHA> --candidate <新候选路径> --build <其真实build.json路径> --output outputs/sprint-20261018-a01/candidate-source-binding/runtime/execution-binding.json

runtime/venv/Scripts/python.exe outputs/sprint-20261018-a01/candidate-source-binding/staged/tests/g02_external_version/run_chain.py --candidate <同一新候选> --build <同一build.json> --execution-binding outputs/sprint-20261018-a01/candidate-source-binding/runtime/execution-binding.json --execution-binding-sha256 <真实binding-SHA> --output outputs/sprint-20261018-a01/candidate-source-binding/runtime/version-run

runtime/venv/Scripts/python.exe outputs/sprint-20261018-a01/candidate-source-binding/staged/tests/g02_external_platform/run_platform_cases.py --native-library <同一新候选> --build-receipt <同一build.json> --execution-binding outputs/sprint-20261018-a01/candidate-source-binding/runtime/execution-binding.json --execution-binding-sha256 <真实binding-SHA> --output outputs/sprint-20261018-a01/candidate-source-binding/runtime/platform-runs/run-1
```

snapshot/binding及输出必须fresh，不在原文件上重封。读写仅在显式命令所指定的新产物，不更新原freeze或业务基线。

## 未完成/等待

1. 独立审查本接线；原生真实入口、8个VERSION组和19个PLATFORM场景、完整输出/恢复及真实成本仍未验。
2. 领航/A01提供最终集成manifest、停止源码写入、集中新构建和真实binding；本任务未创建这些占位结果。
3. VERSION V07仍由外部作者返修，本接线没有改变fixture/期望。新作者包后续须单独核准固定输入身份，不静默替换本轮R2 pin。
4. 原4项TemporaryDirectory权限环境问题属于前独审记录，未改ACL、未在本任务重跑公共套件。

只写本独占目录和本交接，保留原台账、RS2及其他未提交成果。不自动构建、发布、重启服务或接下一个任务。密封后停写。
