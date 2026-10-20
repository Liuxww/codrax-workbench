# A01「铸核」交接

## G01 自动接续：当前工作树候选刷新（2026-10-18）

领航已授权本轮只刷新当前工作树候选，不开展新业务或接管在途源码。旧 ed5dd20c
候选与安装快照的工程记录保留；comparison/advisor 已变化，不能沿用旧库验收当前源码。
已读取 AGENTS、架构契约、V2 README/G01、RS2 最终 integration-results 及 A00
auto-intake 独立接收收据。RS2 已正式接入 IoAccessIndex，facts/21、parser/22 与
generation4 保留；本轮不按早期 G00 的起始状态回退实现。

本次仅认领本文追加和 `outputs/sprint-20261018-a01/g01/auto-refresh/`。独占
refresh.py 复用原 baseline 工具、正式 build_vnext_native 与原依赖校验缓存；不复制
计算规则、构建源清单或修改任何生产/测试源码。attempt-1 构建前已冻结 500 项相关
文件及默认库摘要，67 个生产 cpp 全部登记，无缺失或额外生产源。采用原 O3、
Wall/Wextra/Werror、jobs4、14组原生 smoke；隔离候选不替换默认库，不部署/重启。

输入为实际脏工作树及公开合成夹具，输出为候选、manifest、源码/依赖/argv/成本与
实际 execute/checkpoint/reduce 收据。request/result/receipt /1 和 ABI 保持原约定。
构建期间任何源漂移仍按正式保护拒绝，失败原样保存。A02 在途导入/旧 fixture 修复
单独交其接收，本轮定向检查不接管这16项私有接口兼容工作。后续实际结果追加于本节，
当前不预填通过、不标真实收益或独立验收。

### 自动接续实际结果：新候选通过，另留两项真实缺口

本节仅为本轮A01开发/接收检查；A16独立验收另记，不把作者自检当最终验收。
生产源码、测试和冻结基线均未修改，只有独占输出工具/收据及本文追加。候选为：

`outputs/sprint-20261018-a01/g01/auto-refresh/attempt-1/candidate/perfsage-g01.dll`

SHA256 `f05c4a629b8904e7f38f73cc09bf19d5e3d436a52111da0953d598404ad83f22`。
正式增量构建 exit0，14组原生smoke全部真实运行通过，最终源码/依赖保护通过。
67生产TU中65项校验命中，comparison/advisor两项重编；14测试对象校验命中后仍重新
链接并执行。参数保持C++17/O3/Wall/Wextra/Werror、jobs4；builder1340.950秒，外层
1369.867秒。该环境墙钟异常偏长，没有以此推导分析性能变化，也未降低构建要求。

`audit.json`：131源/头、596真实传递依赖、81有效对象一致，未登记/缺失均0；4份旧
对象签名明确拒用。候选/manifest摘要一致，无native输入/依赖漂移，默认库、builder
均未变，安装源清单缺项0（此为清单检查，不是本轮重跑安装态）。广义快照另记录A00
台账/交接、knowledge/research_pool.py、test_native_advisor_s01.py在途变化；这些不是
原生构建输入，未归作C++失败，也没有覆盖其成果。

`load.json`实际载入本候选，ABI实测1/4/2；非法execute/reduce请求和预取消均拒绝。
facts/21、parser/22、adapters/3沿用。公开合成ftrace经_request→native_unit.execute
→检查点保存/完整读回/新attempt复用→_reduce→native_unit.reduce成功，1条finding，
局部1.491秒，检查点160357字节；证据为entry-smoke.json及smoke-request/reduced。
这证明原生执行与整单元结果恢复，不证明fact缓存恢复或真实性能收益。

定向检查使用同候选：sources/scopes、frame matching、operation binding、production
sources、跨来源全局归并、H01历史、S01方案，共77项。首轮沙箱pytest临时目录
WinError5，169.873秒，日志原样保留；获准在当前用户的新独占目录复跑后为
**76 passed / 1 failed**（pytest102.15秒，外层124.918秒）。唯一失败为H01损坏历史
JSON的局部降级：ijson.common.IncompleteJSONError逃出history_snapshots._saved_summaries，
使freeze_history整体失败。它是A04/H01真实异常边界缺口，不是过时断言或C++失败；
未改测试/预期，交领航按原owner修复。证据为targeted-tests-user.xml/log/json。

另按领航要求只读定位A16的fact缓存错误：unit_sources.persist_recovery将recovery
identity存入Store.metadata.native_recovery_identity；Store.save在validate_value中拒绝
IdentityInteger（fact_store.cpp:1069，put_value另有同等保护），在打开临时事实文件前
失败。外层unit_sources.cpp:1923–1944保留已解析Store，记录partial/failed，临时路径
清理且不生成recovery_asset。故为新缓存写入失败，不是旧缓存损坏或失效。

实际合成文件stat.st_dev=17299493738747637904，超过INT64_MAX；Python
source_identity.fingerprint[0]经case_working_set.local_copy_identity与prepare_sources
进入原生input_identity，是精确的静态producer/consumer路径。Parser在身份域保留大数
是正确边界，不能截断或转double。raw-requests/outcomes未捕获prepare后的此字段，
所以没有声称动态定位到确切Value节点。recovery-gap.json绑定A16原收据及源码摘要，
归RS2-4身份持久化owner接续，必要时A01与原RS2-2协调公共Value合同；不提前开展V04，
不修改generic scalar严格校验，不在本轮修源码或重建。

机器总收据为同目录receipt.json，绑定build/audit/load/entry-smoke/两个pytest尝试及
recovery-gap.json；最终native source drift为空。只读诊断初次输出工具路径层数错误
及沙箱stat拒绝均未记为产品通过，修正工具并以获准只读stat补证。未部署、替换默认库、
重启服务、打开报告、读取私人Trace或开展后续业务任务。

## G01：建立实际源码的构建基线

### 实施设计与认领（2026-10-18，构建前）

本轮仅 G01，服务丢帧、启动慢、操作响应慢的现有正式内核，不开展 I01 或 V02–V05。
已完整读取根 AGENTS、V2 README/priority-and-depth，核对 work-items G01、D00、
design-inventory、G00 实际 handoff/design-map/ledger/io-freeze 及其检查收据。
G00 的 `core-check.json` 为 errors=[]，ready_tasks 包含 G01；不是以任务书设计代替前置交付。

精确认领为本文与独占忽略产物 `outputs/sprint-20261018-a01/g01/`。
`src/perfsage/vnext/build_native.py` 当前仍在 ledger 的 RS2-4 protected_inflight 下，
与 `unit_business.*` 等未交还；本次只读使用其现有登记与构建流程，未取得写权前不修改。
具体模块编译/行为问题按 ledger/RS2 的原 owner 记录，不越权修复。A00 的台账、公共架构、
RS2 文件、其他角色测试和冻结期望均不写；由领航根据本交接更新唯一台账。

实际复用接口：`scripts/build_vnext_native.py` → `vnext.build_native.main(argv)` →
`NativeBuild.objects/validate/run`；现有生产 TU 清单及全部 native 头由 source_snapshot 冻结，
编译器生成真实传递依赖并按 SHA256 校验缓存。采用显式隔离 --output/--cache-dir、
--incremental --smoke-tests，不设置 reference-kernels/reference-decisions，不替换默认库。
验证前后记录构建入口、生产文件、调用绑定/版本及默认产物摘要；检查所有 native/*.cpp
均在当前正式清单并保持链接顺序，最终以构建清单和实际对象依赖为准。

输入/输出：当前脏工作树（不是 HEAD、不是旧 DLL）和本机已有 Clang → 本轮候选 DLL、
原生 .build.json、依赖/对象清单、完整 stdout/stderr、退出码与实际耗时。
已有对象协议 `native-build-object/1`、请求/结果/收据 /1、整单元 ABI 1 复用；
实际导出版本加载后核对，不提升业务/缓存版本或新增跨模块字段。
异常：缺源、编译/link/smoke 非零、构建中源码/依赖变化均保留失败；不降优化级别、
不删源、不吞异常、不静默回退。可选模块错误交原 owner；自有公共构建问题若需修改
先经本交接提出精确补丁和 RS2 文件交还要求，不把宽泛 A01 职责当写权。

真实检查链：同一批生产对象的正式 C++ smoke；显式候选 env 的 Python native_unit
加载、implementation_identity 与 execute/reduce，复用已有源/范围合成样例（普通帧、
Fence、启动、操作路径），另做取消/非法请求检查。合成样例不代表内部数据效果或吞吐。
结果/日志仅在独占输出目录；不读取私人 Trace、不自动打开报告、不部署/重启/发布。

后续实际结果追加于本节，构建前不预填通过。

### 实际交付：失败基线已建立，G01 候选验收尚未完成

本轮没有修改任何生产 Python/C++ 或测试源码。复用既有 RS2 登记，不为交付重复实现。
独占修改只有本文和 `outputs/sprint-20261018-a01/g01/baseline.py`（本机检查/收据工具）；
没有接管 `build_native.py`、`native_build_cache.py`、RS2 或 A00 的文件。

G00 实际前置核验：原 ledger 中 G00 为 implemented，handoff/design-map 存在；
`outputs/sprint-20261018-a00/g00/core-check.json` errors=[]、ready_tasks 包含 G01，
audit.json validation_errors/missing_document_links 均为空，tests-user.xml 为 9 项、0 失败。
这些仅证明前置协调已交付，不替代本轮原生验收。

#### 源码、依赖与产物身份

- 当前 `native/*.cpp` **67 个，全部进入正式生产源清单，未登记/缺失均为 0**；
  所有 RS2 新增生产 TU 已在现有 build_native 中登记。本轮未增加第二份生产源列表，
  工具从实际 builder 的常规源 tuple/unit_names 读取，并排除 reference 分支。
- 初始工作树状态、495 个源码/绑定/公开测试/夹具/协调文件摘要、编译器摘要和默认库摘要
  保存在 `git-before.txt`、`source-before.json`；重试启动前快照在 `source-retry-before.json`。
  初始辅助快照工具曾误把 reference 分支的三源列表并入常规清单而报重复，已仅修正
  本机辅助工具。首份广义快照采集发生在首轮构建启动后，不冒称严格的启动前快照；
  正式 builder 自身在编译前冻结 native 源码/头，且确实拒绝了后续漂移。
- `dependencies-observed.json` 保存 **83 份中间对象**的对象 SHA256、原生
  `native-build-object/1` 签名、编译器/参数/真实传递依赖及各版本摘要，共 **596 个依赖路径**。
  83 为首轮 67 生产 + 14 测试对象，再加重试的 2 份变化 TU；不是 83 个生产源。
  这是观察到的多代缓存记录，**不是一个已验收的单代依赖闭包**，不能据此手工混链发布。
- 编译器为现有 `.toolchain/LLVM/bin/clang++.exe`，SHA256
  `6692256b824551ab2cae62d4b8351b2357ec79fe5ddd6129b5f6d95616140383`；
  Python 为仓库 runtime venv 3.12.14。生产参数保留 `-std=c++17 -O3 -Wall -Wextra -Werror`，
  jobs=4；测试保留 `-UNDEBUG`，不降低警告级别或优化等级。
- 预定隔离产物为 `outputs/sprint-20261018-a01/g01/candidate/perfsage-g01.dll`。
  **两次构建均被门禁拒绝，文件不存在，accepted_candidate / artifact SHA256 为 null**，
  无 .build.json。没有用旧库填充该路径，没有默认库回退。
- `incomplete-baseline.json` 记录 defaults_unchanged=true、builder_unchanged=true；
  本任务未替换默认库/服务库，未重启、部署、发布或自动打开报告。

#### 正式构建与精确失败

两次都通过未经修改的正式入口执行相同 argv，不是自制编译/链接流程：

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& .\runtime\venv\Scripts\python.exe scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --jobs 4 --cache-dir outputs/sprint-20261018-a01/g01/native-cache --output outputs/sprint-20261018-a01/g01/candidate/perfsage-g01.dll
```

1. 首轮：`build.json` / `build.log`，**exit 1，921.988 秒**。
   67 生产 TU 编译完成、共享库在临时目录链接完成；正式列表的 **14 个 smoke 进程均退出 0**，
   包括普通查询/人口、source adaptation、调查、continuation、历史、requested profile、
   dirty-layout、grouping、content paths、dependencies、advisor、RS2 list/IO index。
   但最终 `build_native.py:193 → NativeBuild.validate`（native_build_cache.py:177）抛出
   `RuntimeError: native dependencies changed during build; candidate was not accepted`。
   **不能把这 14 组的过程结果记成当前稳定源码/DLL验收通过**；候选未发布。
2. 对照后按最新源码重新快照、复验：`build-retry1.json` / `build-retry1.log`，
   **exit 1，158.978 秒**。65 个生产对象命中、fact_store/unit_sources 两个对象重编译；
   在共享库链接前 `build_native.py:162` 抛出
   `RuntimeError: native sources/headers changed during build; retry from a stable source generation`。
   此轮未执行 smoke，不用首轮通过记录代替。未关闭一致性门禁，未盲目继续第三轮。

上述时间只为本机开发构建成本，含依赖检查/编译/验证，不是 Trace 分析耗时、
性能收益或 4000 份吞吐达标证据。构建前置辅助工具修正以及一次无 manifest 的审计尝试
不计为产品通过；后者仅报 FileNotFoundError，没有加载任何旧 DLL。

#### 漂移归属：不是编译错误，不越权修复

`input-changes.json` 保留首轮对照，`input-changes-retry.json` 保留第二轮对照。
hash 是实际内容摘要，不依赖 mtime：

- `native/fact_store.cpp`：RS2-2 protected_inflight；首轮采集
  `443448faf20499919783b9afdd7f996e8074dbb1df1323a5b9168f41a2993fc1`，
  后为 `8e3245a139a8c3d8848d8e41c461960ac8c172f1e9e5c82480b77412a00cb6ed`。
  第二轮对照未再变化；缓存中的旧对象版本不等于仍在继续变化。
- `native/unit_sources.cpp`：RS2-4 protected_inflight；先为
  `0b28bb1305f80ec1633f41093862f54ae70f2f81c512f1d4d4c9a91c4748ece4`，
  重试前为 `e621c09caab55d42cace03660f29a49000dd7ae4d5882b66e81a9ff8c7f8989e`，
  重试过程中又成为 `9e10a50942ddd289eb11b84932dcf7a64f18c7579c072a0ff286a165f7cd3a26`。
  第二轮启动快照与收尾之间的生产文件变化只有此文件。
- 首轮另有 `tests/test_native_io_solution_rs2.py`（RS2-2）和
  `tests/test_native_resource_integration_rs2.py`（RS2-4）变化；不是 C++ 编译依赖，
  没有将其 Python 测试变化误称编译器错误。完整前后摘要保存在首轮 changes 收据。

本轮未发现归属 A01 的编译/链接错误；真实阻塞是未稳定的在途输入。
需要 RS2-4 确认 unit_sources 修改完成，并与 RS2-2 确认同代输入稳定，再按上述正式命令复验。
不要求恢复无关暂停任务，不据此修改 RS2 计算或缓存版本，也不授权其它 Agent 并发编辑公共文件。

#### 真实调用、版本与尚未执行的检查

已实际走 `scripts/build_vnext_native.py → build_native.main → NativeBuild.objects/run/validate`，
首轮 smoke 与共享库临时链接使用同一批生产对象。已有生产业务接线经只读核对为
`native_execution._request → native_unit.execute → perfsage_execute_analysis_unit → execute_unit`
`→ load_sources/共用调查/业务投影`；保存经 native_checkpoints，归并经
`native_execution._reduce → native_unit.reduce → perfsage_reduce_analysis_units`。
这不是本轮新增接线，不把只读核对称为已执行 Python 端到端。

源码声明仍为整单元 ABI 1、ConclusionMerge ABI 4、AnalysisSession ABI 2；
request/result/receipt/reduce 使用既有 /1；RS2 接口仍 rs2-resource-interfaces/1。
当前 trace_versions 声明 facts/21-precise-block-requests、parser/22-precise-block-requests、
adapters/3，本任务未修改。**没有可加载候选，所以上述 DLL 导出版本尚未实际 load 验证**。
没有跨模块签名/字段变更，不需要越权修改领航的 contracts/UML。

本机工具已经备好显式候选的 load、smoke 和 tests 动作，**本次均未执行/不记通过**：

```powershell
# 仅在正式构建 exit 0 且存在匹配 .build.json 后执行，禁止旧 DLL 补位。
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/baseline.py audit
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/baseline.py load
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/baseline.py smoke
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/baseline.py tests
```

load 绑定候选实际路径/摘要、ABI 与非法请求/预取消；smoke 计划用公开合成 ftrace 实际执行
_request/execute、checkpoint 保存/重放/新 attempt 复用及 _reduce，不发布业务任务。
tests 复用来源/范围、普通帧/Fence/启动、匹配/操作、来源失败/预算、整单元归并和编排用例。
这些预备命令的存在不是验收证据；真实私有数据、独立 G02/Q01、安装态、性能和业务效果均未验证。
再次复验须保留新的独占日志/快照，不覆盖本节两次失败证据；工具 retry 动作为本次已用的单次重试，
不应原样重复运行覆盖 `build-retry1.*`。

#### 附带发现：安装包源清单不同于源码工作树

静态对照实际编译器依赖发现 pyproject.toml 的 share/perfsage/native data-files 缺 **19 项**：
unit_buffer_solution、unit_image_solution、unit_io_solution、unit_list_solution、
unit_optimization_advisor、unit_optimization_evidence、unit_optimization_knowledge、
unit_resource_solution、unit_source_verification 各自 .h/.cpp，加 unit_resource_solution_support.h。
精确列表在 `incomplete-baseline.json.installed_package_missing_native_inputs`。
源码工作树的正式登记包含其 9 个 cpp；不能据此声称 wheel 安装态也完整。
本轮用户限定 build_native/公共接线且保护在途所有权，未擅自修改 pyproject；交 A00
明确安装打包合入 owner，在后续安装态验收修复核对，不把它当本次并发漂移的原因。

### G01 收尾状态与领航接收项

**G01 未完成：已交可复现失败基线，尚无可加载候选和真实 Python 入口 smoke 通过证据。**
请领航保持其候选验收为等待，不以已有旧库、历史 RS2 成绩或首轮 smoke 过程结果结项。
RS2-4/RS2-2 稳定同代源码后再明确继续本任务，重新构建并执行候选加载/实际入口检查。
本任务不改唯一 ledger，不自动转入 I01/N01/V02–V05 或其它未分配任务。

### G01 续验设计：RS2 稳定源码（用户确认后）

用户已明确 RS2 修改完成、源码稳定，授权只继续 G01 构建/加载/实际入口 smoke。
先核对 RS2 `integration-results.md` 的实际最终构建/收据与已知失败边界，不借用其 DLL
充当本任务构建。复用上述既有设计与正式构建入口，生产文件仍只读，不推定编辑权已交还。
新一轮产物隔离于 `outputs/sprint-20261018-a01/g01/stable-20261018/`，工具入口
`stable_check.py`；原两次失败、摘要和日志原样保留。对象缓存可按正式依赖契约校验复用，
每次重新链接、执行全部 14 组 smoke、校验源码/依赖/候选摘要；不复用旧 DLL 或测试通过记录。
先采集当前完整源清单和默认库摘要，成功后显式候选加载 ABI/身份，实际 execute、
检查点保存/重放与 reduce，再跑既定入口检查并记录失败归属。无 ABI/字段/预算变更，
不改冻结输出、不部署、不开展其它任务。以下追加实际结果，不预填通过。

### G01 续验最终交付（2026-10-18）

**G01 的隔离候选构建、实际加载、真实入口 smoke 已完成。** 本节是最新结果，
前两次源码漂移失败保留为历史，不覆盖失败收据。扩展检查仍有 A02 编排私有入口
兼容问题，不能将本节写成整产品/公共回归全绿、已部署或真实业务效果验收。

#### 本轮改动与候选身份

本轮生产代码、构建器、原测试、冻结基线和默认库均未修改；仅新增本机
`outputs/sprint-20261018-a01/g01/stable_check.py` 并追加本文。继续复用原生正式接线，
没有增加 Python 计算/回退、改变业务/缓存版本或跨模块签名，不新增 contracts/UML。
RS2 交接读取并绑定 `integration-results.md`、`agent-4-integration.md` 的摘要，
保存在新目录 `rs2-handoff-identity.json`；没有复用其候选 DLL 代表本轮构建。

新目录：`outputs/sprint-20261018-a01/g01/stable-20261018/`。
候选：`candidate/perfsage-g01.dll`；SHA256：

```text
ed5dd20c6247ffb3df41e923c6d2f8ab0bc2fda9a2c5be0303632a36e6ea274e
```

库旁 `perfsage-g01.dll.build.json`、`source-before.json`、`dependencies.json`、
`audit.json` 和 `validation.json` 固定源码/依赖/编译器/参数/对象/产物身份。
67 个生产 cpp 全部登记，构建输入共 **131 项（67 cpp + 64 头文件）**；
496 个相关文件在收尾对照均未变化，输入/依赖/候选摘要一致，未漏生产源。
依赖收据保留 **596 个传递依赖、81 个有效对象**；2 份过期缓存签名明确排除，未删除缓存。
这是编译器依赖与内容摘要验证，不用 mtime 或文件存在替代身份。

#### 正式构建与实际版本

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& .\runtime\venv\Scripts\python.exe scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe --incremental --smoke-tests --jobs 4 --cache-dir outputs/sprint-20261018-a01/g01/native-cache --output outputs/sprint-20261018-a01/g01/stable-20261018/candidate/perfsage-g01.dll
```

实际由 `stable_check.py prepare/build` 调用上面未经修改的正式入口。
`build.log/build.json`：**exit 0，14 组原生 smoke 全部通过**；库与 smoke 使用同批生产对象。
本轮 67 生产对象、14 测试对象均在重新扫描并校验内容后命中，重新链接 DLL/测试程序并
实际运行测试，不缓存测试通过结果。builder 内部耗时 **275.468 秒**，外层子进程收据
**280.820 秒**；不把命中对象表述为“重新编译了 67 份源码”，也不使用旧 DLL 代替链接。
参数仍为 C++17/O3/Wall/Wextra/Werror、jobs=4，测试断言保持开启。

`load.json` 记录实际加载路径就是上述候选，绑定摘要与产物 manifest 相同，导出值实际为：

- `perfsage_analysis_unit_abi = 1`
- `perfsage_conclusion_merge_abi = 4`
- `perfsage_analysis_session_abi = 2`

execute/reduce 的非法 schema 均由真实 C ABI 拒绝，预取消抛原 NativeUnitCancelled。
实际 Python 绑定读取版本为 facts/21-precise-block-requests、parser/22-precise-block-requests、
adapters/3；本轮没有更改这些版本。request/result/receipt/reduce、业务结果仍沿原 /1。

#### 真实入口 smoke：不是只 load 或手造最终 JSON

```powershell
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/stable_check.py audit
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/stable_check.py load
& .\runtime\venv\Scripts\python.exe outputs/sprint-20261018-a01/g01/stable_check.py smoke
```

实际链路为当前源码 `_request → native_unit.execute → C++ execute_unit/load_sources/共用分析`
`→ native_checkpoints._save_outcome/_saved/_load_outcome → _reduce → native_unit.reduce`
`→ C++ perfsage_reduce_analysis_units → trace_result`，没有 mock 原生、Python 解析或求解替代。
输入为仓库公开合成 `tests/fixtures/native_parallel/1/fact-scope-complete.ftrace`，SHA256
`7ee42f365cd245d3e30b5f52c1c16cc0e55e35ac25c72601f5e1ceab6fdb7c76`。
`entry-smoke.json`：**succeeded，1 条 finding**，保存/完整读回相等、新 attempt 复用、
原生归并均通过，业务 schema 为 `perfsage-vnext-analysis/1`；局部调用 **0.583 秒**。
检查点结果 160348 字节，引用摘要/来源身份保存在收据，`smoke-request.json`、
`smoke-checkpoints/g01-unit.json` 与 `smoke-reduced.json` 可供只读核对。
没有发布实际任务、打开报告或读取私人 Trace。小合成 smoke 不是吞吐或准确率结论。

#### 扩展入口检查：46 passed / 16 failed，不掩盖失败

同一候选继续运行前述既定 6 个检查集合，共 62 项：

| 检查文件/集合 | 通过 | 失败 | 实际边界 |
| --- | ---: | ---: | --- |
| test_native_parallel_1_sources_scopes | 17 | 0 | 普通帧/Fence/启动、事实/范围/缺失与恢复身份的实际 ABI |
| test_native_frame_matching_parity | 5 | 0 | 帧匹配与候选预算实际 ABI |
| test_native_operation_binding | 13 | 0 | 操作身份/歧义/对齐实际 ABI及输入装配 |
| test_native_unit_sources_production | 7 | 0 | 实际来源/解析失败/预算/结论与状态完整性 |
| population 的 two_phase_global_selection 用例 | 1 | 0 | 多来源 execute/fragment 规划/恢复/reduce 与单单元一致 |
| test_native_unit_orchestration | 3 | 16 | 3 项为编排/原生归并边界的 mock 单测，不当作实际 C++ 执行 |

首次沙箱运行因 `pytest-entry` 的 Windows ACL 拒绝访问而 setup/收尾失败，exit 1、
86.864 秒；保留 `entry-tests.log/json`，该轮不能算通过，未删除/改权限/复用该目录。
以获准的当前用户身份，在新的 `pytest-entry-user` 目录重跑**同一组选项、同一候选和原断言**，
得到 **46 passed / 16 failed，18.39 秒**（外层进程 **31.050 秒**），exit 1。
最终 `entry-tests-user.log/json/xml` 和 `validation.json` 保留每一失败及原始异常。
没有用绕过 tmp_path、降断言、重生成基线或排除失败的方法取得“全绿”。

16 项的精确归属/复现：

- **A02** `tests/test_native_unit_orchestration.py` 有 14 项在构造测试 outcome 时调用
  `native_execution._sources_identity` 报 AttributeError。实现仍在
  `native_checkpoints.py:18`，但 `native_execution.py:17` 未导入/再导出该私有名字。
  真实 checkpoint 保存/恢复消费自己的函数，已由上述独立真实 smoke 通过。
- **A02** 同文件另 2 项调用不存在的 `native_execution._frozen_history`。
  当前 `history_snapshots.freeze_history(run, fingerprint, selected_run_ids, read_revisions, guard,
  require_existing=False)` 的生产消费在 `run_continuation.py:93`。
  这是待 owner 对齐的私有入口/测试兼容缺口，不据此宣称真实历史业务已经验收。
- 不改 A02 源码/测试、不在 G01 新增兼容包装，也不将这些 AttributeError 归给 C++ 内核。
  owner 应先确认保留旧私有入口还是按已有合同调整测试接入；不涉及根因/人口/预算变化。

精确重放参数保存在 `entry-tests-user.json.command`；完整测试文件列表与环境绑定见该收据。
最终 pytest 使用显式 `PERFSAGE_NATIVE_LIBRARY`、`PERFSAGE_INTERVAL_LIBRARY` 指向本候选，
`PYTHONPATH=src;tests`，`PYTHONDONTWRITEBYTECODE=1`；未修改全局 Python 安装/业务配置。
以下是同一隔离库上复现 A02 失败的窄命令（使用新的独占临时目录，避免覆盖本轮收据）：

```powershell
$env:PYTHONPATH="$PWD/src;$PWD/tests"
$env:PERFSAGE_NATIVE_LIBRARY="$PWD/outputs/sprint-20261018-a01/g01/stable-20261018/candidate/perfsage-g01.dll"
$env:PERFSAGE_INTERVAL_LIBRARY=$env:PERFSAGE_NATIVE_LIBRARY
$env:PYTHONDONTWRITEBYTECODE='1'
& .\runtime\venv\Scripts\python.exe -m pytest tests/test_native_unit_orchestration.py -q -p no:cacheprovider --basetemp outputs/sprint-20261018-a01/g01/recheck-a02-new
```

#### 收尾核对与剩余项

收尾再次运行 audit，131 个 native 输入、全部 496 个已采集文件、596 个有效依赖及候选
摘要均未变，builder_unchanged/defaults_unchanged 均为 true。未部署、未重启服务、
未修改默认库/实际业务应用、未自动打开报告、未启动下一任务；原两次失败没有覆盖。

**领航可接收 G01 构建/加载/真实入口核心门禁完成的证据，但不得把扩展回归记全绿。**
剩余项为 A02 的上述 16 项私有入口/测试兼容对齐，以及既有安装包 data-files 缺 19 项
原生输入（audit 仍确认，需 A00 明确安装打包合入 owner）。RS2 已披露的报告标题失败
也继续保留；本轮没跑该断言，不把它写成已修复。
Windows Clang 单平台/合成入口检查不代表 Linux/MSVC 矩阵、安装态、全仓回归、独立 G02/Q01、
真实业务准确率或 4000 份性能验收。不自动代做这些任务，也不改唯一 ledger；交领航依据本节更新。

### G01 安装打包补齐：局部实施设计（用户追加授权）

本次只补用户明确授权的 pyproject.toml 中 19 项原生 data-files，认领该窄修改、本文和
独占产物 `outputs/sprint-20261018-a01/g01/package-20261018/`。现有清单顺序/单行格式保留，
不改 A02 16 项编排兼容、RS2 计算、构建器、ABI、版本、预算或冻结分析输出。
已有 `tests/test_vnext_packaging.py` 核全部原生源/头及安装 share 发现逻辑，直接复用。

实际边界：setuptools 的 share/perfsage/native data-files → wheel 的 .data/data/share
→ 新 venv 的 sys.prefix/share/perfsage/native；安装后的 build_native._source_directory
须实际选择该目录。以安装的正式构建入口构建新候选，不用仓库/RS2/G01 已有 DLL 补位。
wheel 在独占构建 staging 生成，安装仅发生于本任务独立环境，不改全局/runtime/服务环境。
清除 PYTHONPATH/PYTHONHOME、从非源码 cwd 执行；绑定 perfsage 模块路径/所有 native 输入
必须在新安装前缀，逐项核 wheel RECORD 与源码摘要。缺文件/摘要不符/构建/加载失败保持失败。

第三方依赖复用本机已验证 runtime venv 的只读 site-packages，通过测试环境显式 .pth 接入，
不声称全第三方依赖 hermetic。新 perfsage 必须来自新 wheel，禁止 editable 安装/源码导入；
检查 sys.path 无仓库 src，所有已加载 perfsage 模块都在新前缀，依赖版本另行记录。
此共享仅为离线本机测试依赖，非产品安装配置变更。

完成修改后集中执行：原4项打包测试；离线构建/安装 wheel、核131项原生内容及19项增量；
正式安装态 C++17/O3/Werror 构建、实际 DLL 加载与 ABI/摘要、公开合成 ftrace 的
_request/execute/检查点保存与重放/_reduce。wheel不含开发测试目录，安装态正式构建不传
--smoke-tests（该选项需要源码 tests），以安装态真实 C ABI 入口验证，不复制测试目录伪装发行物。
所有检查保留命令/退出码/摘要/成本/限制；不部署、不修A02、不启动其它任务。

### G01 安装打包补齐结果：19 项已修复，安装快照通过，最新工作树验收待稳定

**本轮清单修复已完成，固定源码快照的安装态构建/加载/真实入口通过；不能称为当前
持续变化工作树的最终验收通过。** 最新结果的严格字段为
`snapshot_verified=true`、`accepted_for_current_checkout=false`，没有绕过/关闭一致性门禁。
16 项编排兼容问题仍留 A02，本轮没有修改其源码/测试或重跑该套件。

#### 实际修改

产品文件只修改 `pyproject.toml` 的 `share/perfsage/native` 单行数组，保留旧 112 项及其
顺序，准确追加 **19 项**；没有删项、重复项、依赖/入口/版本变化：

- unit_buffer_solution、unit_image_solution、unit_io_solution、unit_list_solution 的 .cpp/.h；
- unit_optimization_advisor、unit_optimization_evidence、unit_optimization_knowledge 的 .cpp/.h；
- unit_resource_solution、unit_source_verification 的 .cpp/.h；
- unit_resource_solution_support.h。

修复后为 **131 项（67 cpp + 64 头）**，与全部当前生产源/头一致。
原 `tests/test_vnext_packaging.py` 未修改，直接运行 **4 passed，7.33 秒**（外层18.688秒）。
测试 XML/命令/日志位于 `outputs/sprint-20261018-a01/g01/package-20261018/packaging-tests.*`。
除 pyproject、本文与本机忽略的验证工具/产物外，本任务未写任何生产/业务源码。

#### 打包及安装方式：没有借用工作区 Perfsage 或旧 DLL

独占目录 `outputs/sprint-20261018-a01/g01/package-20261018/` 保存原 pyproject 备份、
两轮 staging/源码摘要、wheel/RECORD核对、独立 venv、正式安装态编译与实际入口收据。
工具为该目录上级的 `package_check.py`、`package_final_check.py`；均非产品依赖。

1. 从当前源码与显式 package-data/data-files 拷贝构建输入至独占 staging，离线调用
   现有 setuptools 的正式 pip wheel 流程。没有在真实仓库 build/lib 或 src/egg-info
   原地打包；不复制私人配置、真实 Trace、任务数据库或旧 DLL。
2. wheel 的 **131 项 native 成员逐一与源码 SHA256、wheel RECORD 的 SHA256/字节数比对**。
   明确检查新增 19 项，wheel 不含 .dll/.sys/.sqlite/.db。MANIFEST.in 原已递归包含 native，
   本次补的是 wheel 的 data-files；未扩大修改为发行/版本体系重构。
3. 新建 `package-20261018/install-env`，用离线 pip --no-index --no-deps 安装实际 wheel；
   刷新轮使用 --force-reinstall 防止相同项目版本0.1.0导致跳过新 wheel。仅更新本任务测试
   前缀，不改全局/runtime/服务环境。没有 editable 安装，也不手工补拷 native 文件到前缀。
4. 从非源码 cwd 运行安装的 `Scripts/perfsage-vnext-build-native.exe`，显式输出隔离候选。
   构建收据的 **131 个源码/头路径全部位于新前缀 share/perfsage/native**，不是仓库 native。
5. 用该 venv 的 python **-I** 执行独立 probe，清除源码 PYTHONPATH/PYTHONHOME；
   `sys.path` 无仓库 src，实际选中的包、builder、native 目录都在安装前缀。
   真实执行后检查 **30 个已加载 perfsage 模块**的路径全部在该前缀。
   最终另核 **322 项 Python/包资产**在 staging、wheel、实际安装文件之间摘要相等。

第三方依赖仅通过测试前缀中的显式 .pth 只读复用 `runtime/venv/Lib/site-packages`，
不声称第三方环境完全 hermetic。实际记录为 numpy2.5.4、jsonschema4.26.0、Jinja2 3.1.6、
psutil6.1.1；符合原项目依赖声明，未改全局安装。Perfsage 本身必须来自新 wheel，
路径/文件摘要检查不能由借用第三方路径绕过。Windows Clang 单平台，不宣称 Linux/MSVC 已测。

#### 两轮实际构建及快照产物

首轮包及日志保留在 `package-20261018/`，刷新轮在其 `final/`，不覆盖失败或旧快照：

| 检查 | 首轮 | 刷新轮 |
| --- | --- | --- |
| wheel 正式离线构建 | exit0，58.734秒 | exit0，93.225秒 |
| 安装 | 新 venv 67.835秒；pip安装65.474秒 | 同一测试前缀 force-reinstall，26.424秒 |
| 安装态 C++ 正式构建 | exit0，67新编译/0命中；builder622.088秒，外层641.863秒 | exit0，67依赖重扫/67校验命中，重新链接；builder566.018秒，外层613.593秒 |
| 安装态真实入口 | exit0，succeeded/1 finding；内层0.417秒 | exit0，succeeded/1 finding；内层1.018秒，外层17.266秒 |

生产参数始终 C++17/O3/Wall/Wextra/Werror、jobs4，没有降级或 Python 求解回退。
wheel 不包含源码 tests 目录，故安装态构建不传开发用 --smoke-tests；没有临时复制开发
测试目录伪装安装态。上一轮源态14组 smoke 不冒充本轮安装态执行。
上表只是本机实际构建/检查成本；并发资源环境未冻结，不推导提速率或4000份吞吐。

刷新轮 wheel：`final/wheelhouse/perfsage-0.1.0-py3-none-any.whl`，1770491字节，SHA256：

```text
725ecd82875bed1486635dcaa2481d41de8a7f97a670a63ca4f5576ff955b472
```

刷新轮安装快照 DLL：`final/candidate/installed-perfsage.dll`，SHA256：

```text
974a60df9303c6e55523b537ea2f4bb3a7921cfbc811348bd78d761f38423563
```

这是本轮实际重新链接、加载的**快照验证库，不是最新工作树已验收/可部署库**。
首轮 wheel SHA `b0b506a7f0227a27b88bafba9b859c8eb77f176a4c763fb0658151d318fe13e5`，
首轮 DLL SHA `c39e2a25870b480464d4e25f90e022664f46558ab20ae693f6d3ce3ac7d01c84` 也保留，
不能用它们替代刷新轮或当前工作树身份。

#### 实际安装态入口与版本

实际加载路径绑定刷新轮上述 DLL，文件 SHA 与 build manifest、implementation_identity 相等。
导出 ABI 实测整单元1、ConclusionMerge4、AnalysisSession2；产品ABI/缓存/分析输出版本未改。
实际调用安装包 `_request → native_unit.execute → C++整单元 → native_checkpoints保存/读回`
`→ 新attempt复用原引用 → _reduce → native_unit.reduce → C++业务归并`。
输入是本轮目录内复制的公开合成 ftrace，不导入仓库测试模块，不 mock 原生或手造最终 JSON。
完整检查点读回等于原 outcome；输出 `perfsage-vnext-analysis/1`、succeeded、1 finding。
非法 execute/reduce schema 均由真实 ABI 拒绝，预取消保持 NativeUnitCancelled。
这些是入口工程检查，不代表私有数据效果、所有分析模式/端点/依赖路径或真实性能收益。

可核对产物为 `final/installed-preflight-result.json`、`final/installed-entry-result.json`、
`final/installed-request.json`、`final/installed-reduced.json`、检查点及库旁 .build.json。
`final/snapshot-verification.json` 汇总 wheel/native/322项包内容、构建/调用结果和未接受原因。

正式安装态构建/入口的可复跑形态（独立测试前缀及新输出目录，不能覆盖本轮收据）：

```powershell
# 先用显式 wheel 在独立 venv 安装；第三方依赖须另备，禁止 PYTHONPATH 指向仓库 src。
<测试venv>/Scripts/perfsage-vnext-build-native.exe --compiler <clang++绝对路径> --incremental --jobs 4 --cache-dir <独占缓存> --output <隔离候选.dll>
<测试venv>/Scripts/python.exe -I <installed_probe.py> smoke <验证目录> <仓库路径_仅作否定路径核对> <隔离候选.dll>
```

完整实际 argv/cwd/退出码/耗时在各轮 `*-user.json`，没有将上述说明性占位命令作为已运行证据。

#### 失败、并发漂移与剩余门禁

- 首次 wheel 构建在沙箱的 pip-build-tracker 临时目录遭 ACL 拒绝，exit2、31.015秒，
  `wheel-build.log/json` 保留；不是缺源编译错误。以获准的当前用户在同一独占 staging
  离线重试通过。未删除旧全局临时目录、未改原测试期望或系统权限。
- 首轮已实际安装/编译/调用成功，但收尾工作树比对发现 `evolution/cli.py` 被其它会话更新。
  因此完整保留首轮，重新从最新快照打包；刷新轮也纳入其新建 `evolution/gaps.py`。
  没有编辑这两个文件/实施演进功能，476项刷新输入见 `final/source.json`。
- 刷新轮安装快照内部仍完整一致并通过，但严格 live-checkout 核对再次失败。
  `final/checkout-drift.json` 保存第一次收尾发现的3项；随后
  `final/snapshot-verification.json.current_checkout_drift` 记录进一步观察到的 **4项**：

| 在途文件 | 归口/处理 |
| --- | --- |
| native/unit_comparison.cpp | 原 ledger 预约 A04；由其完成后交领航固定同代输入 |
| src/perfsage/vnext/history_snapshots.py | 原 ledger 预约 A04；期间摘要仍继续变化 |
| src/perfsage/evolution/gaps.py | A09/E01，在其实际交接中；不接管或回滚 |
| native/unit_optimization_advisor.cpp | 原 RS2-4/A05 交接范围；当前写 owner/交还由 A00确认 |

完整快照/当前摘要在上述 JSON，不依赖 mtime，也不猜测修改者。原生比较和建议文件也已
变化，所以即使 DLL 加载/入口通过，**不能用此快照 DLL 冒充最新工作树构建**。
严格 audit 的 assert 未关闭；另存 snapshot-verification 只证明固定安装快照内部一致，
明确 accepted_for_current_checkout=false，不替代最新工作树验收，也未生成假“全通过”收据。
没有盲目开始第三次重打包。需要这些模块 owner 完成/暂停写入、领航固定同代源码后，再复验
最新快照的安装态门禁。该等待不要求接管/修复他们的模块，也不把源漂移误判为算法缺陷。

**结项边界：19项打包缺失已补，4项打包回归与安装快照的构建/加载/真实入口通过；
最新工作树最终一致性验收仍待并行源码稳定。** 原默认库摘要未变，未部署/重启服务，
未打开报告、未改实际业务应用、未修改/重跑A02的16项兼容失败、未开展其它任务。
原台账仍由 A00 更新，不将快照通过擅自记为最新工作树或全产品验收通过。


## H01 全局一次冻结历史人口挂钩（A00 窄交还）

### 局部实施设计与所有权

本任务仅认领 analysis_unit_contract.h 的窄声明、unit_comparison.cpp 外层薄委托、
unit_population.cpp 外层全局 reduce 挂钩、新 test_native_history_global_hook_h01.py、
本文和 outputs/sprint-20261018-a01/h01-global-hook/。A04 的历史人口算法正文不变，
V05 的其余归并预约和 RS2 原所有权不转移；Python 请求/续查装配由 A02 后续接线。
A00 已在原生源码冻结验证结束后明确批准 CAS 应用和正式构建，没有覆盖并行修改。

新增内部函数 Value frozen_history_population(const Value&,const ControlView&)，
只委托同 TU 原 operation_analysis::historical_population；没有第二套人口规则。
正式 C ABI reduce -> perfsage::unit::reduce_receipts -> 原归并 -> 可选一次共用历史计算。
仅 frozen_input.history_summary_input 为全局输入，manifest 同名字段不是全局信封。
有全局信封时比较 case_comparison_contracts[].history_comparison_detail 与已有全局 detail：
异 snapshot_identity 抛 conflicting frozen historical summary snapshot；同身份异规范 JSON
正文抛 conflicting frozen historical summary population。没有全局字段完全保持旧路径，
不追加字段、不新增兼容校验；匹配的 case 历史人口不相加，最终全局只保存一份 detail。
空目标/无 receipts 仍计算选定历史；旧 not_recorded 和未知值沿 A04 规则保留。

没有新增事实查询、Trace 读取、历史查询预算或持久化步骤；预算身份、ABI、request/1、
reduce/1 和缓存版本不变。ControlView 取消沿原生调用和 case 校验传播。复杂度为既有
历史人口计算一次加 case detail 校验，不因目标 case 数量重算历史。header 更改会按真实
依赖使相关 TU 重编译，构建器/优化等级/依赖保护不变。共享合同/UML/ledger 由 A00登记。

### 当前进展

三个生产文件已按设计应用，原字节摘要和新摘要、精确 diff 在 design-receipt.json 与
implementation.patch；正式 --incremental --smoke-tests --jobs 4 构建进行中。
尚未将代码存在或旧候选验证记为本任务通过；后续补实际候选、行为及成本收据。

### 本次实际构建、真实调用与检查结果

正式入口 runtime/venv/Scripts/python.exe outputs/sprint-20261018-a01/h01-global-hook/run_build.py
实际执行未经修改的 scripts/build_vnext_native.py --compiler .toolchain/LLVM/bin/clang++.exe
--incremental --smoke-tests --jobs 4，沿原正式对象缓存和严格 C++17/O3/Wall/Wextra/Werror。
构建 exit 0；67 生产 TU 中 32 编译、35 缓存，含验证为 42 编译、39 缓存/81 依赖扫描，
14 组真实原生 smoke 全部通过；构建器 360.449 秒、外层 362.459 秒。公共头的真实依赖
引发重编译，未降低优化等级、跳过保护或手工混链。

新独占候选 candidate/perfsage-h01-global.dll，SHA256
9fee1662bf36f3ecfc8c3413ed1f2804fa601f8bd6150c4afcb820d893a530dd。
实际 native_unit.implementation_identity 为 ABI 1/同一摘要；构建与检查前后核 131 项当前
原生源/头，source_drift=[]。未加载旧 DLL 或 Python 回退，未替换默认库、部署或重启服务。

检查命令 runtime/venv/Scripts/python.exe outputs/sprint-20261018-a01/h01-global-hook/run_checks.py；
直接使用当前用户和全新独占 basetemp，避开已确认沙箱 pytest tmp ACL 环境问题，未改 ACL
或断言。本次首轮即 48 passed/0 failed/0 skipped，pytest 4.65 秒、runner 5.523 秒：
本任务新增 10 项、原 H01 37 项、实际双侧比较 1 项。冻结输出基线未修改。

新增测试先用 4 份合成 ftrace 经 _request -> native_unit.execute 取得真实零异常结果，
再经 _save_outcome 保存带内容身份的 production native-analysis-unit-reference/1；调用
native_unit.reduce -> C ABI -> 全局 reduce 真正读回文件引用，并未伪造最终分析文档或 mock
execute/reduce。1/2/4 case 的历史 metric 样本始终 1、原帧人口 10，不倍增；去除新增 detail
后整个旧归并输出与同引用/无全局摘要的结果严格相等（原首根因、计数、预算字段包含在内）。

无 receipts/空目标仍保留正常、unknown 和 unavailable；旧 not_recorded 不读最新数据、不变
正常；仅 manifest 同名输入不冒充 global 输入。真实单元原有 detail 匹配时复用且不相加，
异 snapshot 和同身份异正文分别按上述精确异常拒绝；缺全局字段保留原 case-only 行为。
显式空对象拒绝，不能降为正常/空人口。直接 ctypes 以取消标志调用 C ABI 得 code=5 与
cancelled 结果，排除仅 Python 调用前检查的假原生取消证明。旧 H01 的冻结/恢复、损坏隔离、
正常/未知/不可比人口与双侧原生结论行为也全部通过。

局部成本 cost.json 使用实际 C ABI global reduce，预热后各 3 次，包含 Python 入参编码、
原生计算、返回解码：1 条 metric record 中位 0.910ms（0.867/0.910/1.013），1000 条中位
173.806ms（279.944/173.806/130.103）；输入 1230/441573 bytes，detail 1264/126040 bytes。
每次只有一次 native reduce、无事实查询；不是 Trace 吞吐或新旧分析提速，未测 RSS，不能宣称
4000 份规模达标。正式全局一次调用避免每个目标 case 重算历史；已存在的 case detail 正文
冲突核验仍需读取其既有字节，不把 legacy 重复载荷成本隐藏。

收据：design-receipt.json、implementation.patch、build-receipt.json/build.log、candidate/
的 .build.json、candidate-before.json、checks.json/xml/log、cost.json、delivery.json。
生产变化仅新增内部声明、4 行薄委托和 20 行外层挂钩；unit_comparison 的 Git 累计差异
含 A04 已有算法，不是本任务重写。独立源码边界 diff 与冻结原摘要记录在 implementation.patch。

### 剩余项与交还

本窄原生挂钩及作者工程检查完成，等待 A00 安排独立验证并登记；不是 H01 全产品验收。
A02 尚需在冻结/续查路径仅 global frozen_input 装配 history_summary_input，且无选择不加字段；
A07 只读已保存 detail 的报告消费由原 owner 接续。请求/恢复整链与三入口 HTTP/真实业务效果
不在本任务冒称完成，H02 差值、当前匹配/根因规则、V05 重构未接管。公共合同/UML/ledger
由 A00 更新。原生源码保持本轮构建后的冻结状态，交独立验证后再由 A00 释放。


## H01 / R13 / U02 成熟子集统一集成（A00 委托，进行中）

### 本轮局部设计、受控交还与实际改动

A00 在 A16 完成 9fee 固定候选独立检查后，明确交还本轮精确补丁的应用权。
本轮不接管 RS2、V05 算法正文或 A02 常规编排；先只 CAS 应用 A04 和 A11 已交付窄补丁，
待 U02 最终签名/内存合同核准及源码冻结后，由 A01 唯一完成公共接线和正式候选构建。
没有自动部署、替换默认库、重启服务或打开报告。

已核对 git status 及根 AGENTS、原 ledger 预约与架构合同；工作树含大量其它会话成果，
没有 reset、整文件旧稿覆盖、修改冻结基线或接管其它在途文件。应用前全部九项生产文件
字节 SHA 精确等于各作者 baseline，A04 delivery SHA 与 A00 指定值精确一致。

A04 目录覆盖补丁实际应用七文件：Catalog.selected_problem_revision_snapshot；
history_snapshots.freeze_history / frozen_history_catalog / history_catalog_input；engine 两处
freeze 部分参数；native_execution 的 case/global manifest；mode_execution 的冻结装配；
run_continuation 恢复绑定；unit_population 共享覆盖判定及 group / review / global 三消费点。
现有 history 摘要人口仍全局计算一次。新 history-revision-catalog/1 同一只读 BEGIN 取得
目录观察，C++ 验证所选 run / revision 精确集合与真实终态、发布水位。目录 complete 不能
升级 mechanism_check.complete；旧快照 not_recorded、未覆盖 unknown，不静默补读最新目录。
requested review 输出 status_scope=catalog_coverage_and_review_attempts、absence_is_not_resolution，
不能由 checked 推导机制已反证、问题已解决或 Trace 全部正常。

A11 R13 补丁实际应用 startup_milestones.py 和 unit_scopes.cpp：已记录首帧端点状态/种类
优先用于只读标签，draw / submission / correlated wait 分列；未知或无观测保持未观测，
不把提交/等待时间当作真实呈现。OH 精确 OnDraw 矩形后 occlusion skip 及 filterCache skip
早退点不充当真实绘制，合法普通 draw 不因 surface 名含 skip 被排除，原 RS 提交兜底保留。
旧 skip 错误首帧端点/范围被修正是显式缺陷修复；合法路径不改原规则，冻结基线未重生成。

### 已执行检查及产物

七个 Python 文件实际 ast.parse 通过；全部生产文件保留原 LF/CRLF，逐项前后摘要、作者归属
及应用状态写入 outputs/sprint-20261018-a01/mature-integration/mature-patches-applied.json。
精确本轮独占 diff 另存 mature-patches.patch，避免把原工作树累计差异冒充本次改动。
unit_population 当前 SHA 为 0f595ec02b43d928113e6051ad7046a3e4f93f70814db72a7b1483c1880adbc7。

当前仅已接线及 AST / CAS 检查，**尚未构建、未执行新候选原生验证**。作者 staged IO /
syntax 结果和历史 9fee 通过均不冒充本轮 native_verified。等待 A00 核准 U02 final、A17 登记
完成及原生/相关 Python 源码冻结后，一轮正式构建 14 + 新增 smoke，再交真实行为和独立验收。
本节为原 A01 handoff 追加，不另建进度表；原台账由 A00 更新。


### 统一候选构建、安装库存与首轮集中检查（c55，未作最终通过）

A00 核准 A10 最终 bundle 后，逐项校验 final-manifest SHA
3ba1062ab3612899ff6de89c4d262954025820d82bb798ab1499ea2970b1f608，
私有模块目的原 absent，五公共前像逐项匹配。通过真实 git apply 的窄 patch 合入公共声明、
execute_unit 的借用收集/同代 analysis 与 receipt 附加、原 reducer 已准入 unique unit 的摘要引用、
build_native 的一个 TU 与专属 smoke 登记、pyproject 仅新增一个源；新私有 unit_work_evidence.cpp
字节 SHA 4799052444c33cd05410dce0abd94b51dda8dc1605899c8075cec794a4233240。
没有重写 RS2 实现或取消旧打包条目。A10 保持算法 owner；A01 仅受控应用与公共组合/构建。
所有真实前后 SHA 在 u02-applied.json；u02-applied.patch 是实际两委托 patch 的规范 LF 组合。
第一次独占 diff 用 CRLF 对 LF 比较而变大，已保留为 line-ending-diagnostic，不能认作代码改动量。

附加端口 WorkIdentityView 的 descriptor 借自 execute_unit 栈 SourceSet，事实 token 只拥有事实，
视图不逃逸。预算在 reserve/构造前预缴；摘要对限 1MiB、派生 8MiB、新字符串 256KiB，长身份/
截断保留 partial/unknown，0 新查询，不让可选摘要限额破坏原分析。人口三态 complete/incomplete/
not_recorded 与机制 complete 分开；自动 startup 完整枚举及 streaming 多片仍未实现，U02 整体
不能因本子集构建通过而标全完成。request/receipt/ABI/解析缓存版本、原首根因/计数未改。

实际执行 run_build.py，正式 builder --incremental --smoke-tests --jobs 4，原 C++17/O3/
Wall/Wextra/Werror 保留，专属测试仍按原测试 O2/UNDEBUG 规则。68 生产 TU、15 组 smoke 均实际
编译/链接/执行；420.895 秒（外层424.281秒），83项 total compiled、0 cache hit。缓存接口确实
使用原持久对象目录，但本次不能声称命中收益：interval_ops 两对象 signature 依赖/flags/compiler
均相同，只有实际工具环境 PATH 不同导致保守失效；cache-key-diagnosis.json 保留原件指针。
没有改 cache key、降低编译门槛或中断后重用旧 DLL。132项原生源与417项生产源码 guard 无漂移。

隔离候选 candidate/perfsage-mature.dll SHA：
c55ac58dfaea44ff987b3f4c90b094473516b7112c38aee4e3823c6478a56c95；
正式 .build.json SHA 47c324286133e30c37408d516ea9f0e1854eb336ec6a5fd7c58c6f8c52eb15c7。
15组 smoke 包含新增 U02；其 project1000 次实测130.228ms，derived11576B，仅窄投影端口成本。

首轮集中73例为66 passed/7 failed/0 skipped，pytest49.02秒、runner52.364秒，checks-1全部
XML/log/命令保留，没有修改冻结输出。通过含实际 raw/mode/保存/恢复/容量/正常/取消、A01三项
独立集成（跨unit同source拒绝、两source人口及有界未知）和四个既有 startup 正例。失败如下：
1. U02 Fence resume 第二次 completed fast return 无 artifacts，新fixture应按正式task_status
   获取持久结果。A00委托并通知原A10后只修此读取，保留 summary 相等及其它全部断言。
2. R13 新fixture错用first_frame_ns；正式结果字段为first_frame_us，A00委托并通知原A11后
   更正字段，保留未观测/不宣称呈现断言。
3. H01四个空目录case单unit输出not_requested，以及正历史+缺目录未得known，共五项由原A04
   分类：可能新fixture不满足原case合同，也可能真实缺口，未由A01猜测修改算法/弱化期待。
两项新fixture修正另存 new-test-fixture-corrections.json，后续集中复查，首轮不抹除。

离线 wheel 在 package/staging 从明确源码/声明资产构建，479文件、132个native成员逐项摘要
验证，全部RS2源保留，wheel无DLL/真实Trace/数据库。wheel SHA
 a56cc6072725c939b39bc90c4f6402207e024f086c6d74f227bf5b68007d9d18，1874348字节。
实际隔离 pip --target 安装到本任务 package/target，不改 runtime 或服务环境、不联网。
从非源码 cwd 用 -I、新解释器、明确 target 优先且剔除checkout src，24个已加载 perfsage模块
全部来自安装target；显式c55 native identity，真实 execute→checkpoint完整保存/读回→reduce
得到1 finding/eligible1。candidate是源码正式构建的外部库，**未在安装包内重编DLL，不宣称完整
发布包已经含DLL**。第三方库只复用runtime环境，不声称hermetic。首轮runtime缺setuptools
环境失败保留后用已有base Python打包通过；独占安装探针相对解释器路径/过简合成夹具错误保留，
绝对解释器及已验证公开合成夹具通过，不改产品准入规则。

局部成本以两个新进程、同一公开300-work Trace、各冷1次/暖3次测量，包含Python ABI编码/解码。
9fee历史对照与c55基础analysis去掉两个新增附加字段后全字段相等，不改变旧冻结baseline。
冷80.511/77.230ms，暖中位89.340/71.279ms，峰值工作集51908608/52215808B；新摘要30260B、
0新query。host噪声未控制，**不能宣称提速或4000份规模达标**，只能说明本窄样例未见明显放大。
没有测进程树USS或真实业务收益。

A16独立primitive已用候选同68生产对象链接，生产重编0；仅独占测试源码按正式测试flags编译。
真实依赖/编译临时输出/链接argv、工具/flags/dep/source/object/exe SHA 全在 independent-primitives.json。
其exe SHA 047cba3d2af6f446a4c47b0ee0219449b64cdf2b5f76a008694cb144acaf7660，**没有执行**，
独立运行交A16，不能用作者smoke冒充。exact-candidate-binding.json 已给A00，schema
 a16-mature-candidate-binding/1，绑定c55/sidecar、全部相关Python及独立primitive。

当前生产源保持冻结，未默认替库/部署/重启/打开报告。剩余是A04五失败分类与必要精确返工、
两新fixture修正后的集中复查、A16独立执行、A00合同/UML/ledger登记及用户真实业务效果。


### R2 单 TU 修复、同代集中验收与独立交还（作者工程通过）

A00 审批 h01-c55-repair-approval.json 后，仅 CAS 合入 A04 的 unit_population.cpp 补丁，
e05d3925…→59d75f7ee927e05c5c1dd8b97eb08b97ee9d2e6dc5f207a19ce75158d6f60ac4，
精确 diff SHA e4cce2bf460c53ff7e4991a512b58bd4f1ebc95884387f9bcefc3eb8b8cdc0c0。
没有接管/改动 RS2 unit_investigation 严格身份守卫或其它生产源。三修一次合入：
(1) build_population_plans 统一直接/包装 manifest 视图，显式 malformed wrapper 拒绝；
(2) history-review-observation/1 使用独立稳定 ID，并严格复核历史修订、原观测/完整 scope、
source/thread/ranges/快照，实际见证只进 validation_findings，不重用 root ID 或扩大业务帧；
(3) finding 仅在 flat rule_version 完全未提供且原 scope 精确一致时读取该 scope 已冻结 metric
的语义版本，显式 null/unknown 不补造。缺版本不能成为 known；有其它机制不是反证。

c55 候选、原73项66/7及 A04 c55 26项21/5、两项显式unknown正当通过等原件均保留。
r2 使用独占目录与正式 builder 同 PATH / cache / O3 / jobs4：仅1生产TU编译、67生产命中，
15个smoke对象均命中但全部重新链接并实际执行；total1编译/82命中/83依赖扫描。
本次正式构建276.357秒（runner278.445），单unit_population编译118.314秒；优化等级和验证
要求不变。不能把缓存命中当省略smoke。417生产输入、132原生源构建/检查前后guard均无漂移。

r2 candidate/perfsage-mature-r2.dll SHA：
f0867e7691bcea46873857a82b8a576d50d5d49396329484c23cab952e0eba3e。
其 .build.json SHA 4cb9c87af7b9f64eed41a83fd00a8233f7ea3b919ec04c01d563656b05a5de46。
15原生smoke通过；U02窄投影1000次116.681ms，派生11576B，不是完整Trace规模验收。

集中原80项第一轮78/2失败，58.146秒；全部原件在r2/checks-1.*。H01入口/真实正历史、
缺目录、空目录、旧快照、发布水位、明确null/unknown、预算/取消和严格身份/不增帧等都通过。
剩余两项是本轮新增测试合同问题，A00核准、通知A11/A10后只修新测试，未修改生产或旧冻结：
- 未观测 endpoint 强合同为 status=not_observed / presentation_claim=false，时间键可省略。
  新fixture之前猜 first_frame_ns、first_frame_us、必需timestamp_ns均有误；最终验证
  endpoint.get(timestamp_ns) is None、未观测状态/label及false claim，不能补造字段。
- direct/wrapped 完整真实输出恰有两个既有 operation mode 审计叶子差异：
  /operation_frame_inventory/operation_frame_observations/mode 与
  /operation_frame_observations/mode，分别 native→frame_duration，receipt中同两payload路径。
  原消费 build_operation_inventory 仅 nested manifest.config 取mode，local_scopes已有两形状。
  当前H01不接管 unit_operations；新测试递归比较完整analysis/receipt，严格要求差异恰为这两
  路径与值，不能删大对象或宣称whole analysis完全不变。history/frames/roots/counts及其它
  所有字段逐项相同。真实dump在r2/shape-probe/，供原owner/M02后续审计界面设计参考。

集中第二轮80 passed / 0 failed / 0 errors / 0 skipped，runner48.094秒，原case及全部新增
形状/身份/版本/未知检查一起执行，生产和测试源guard均无漂移。checks-2.json/xml/log保存
真实argv、每测试源SHA和结果；不是Python回退，不以重写基线消除失败。

r2离线wheel SHA f80155f5f7a2da00c3ce9f9a49b236b701323601fda4685cefd7ee5bf1763a4f，
1875510B。479声明源码/资产、132native成员逐项与当前源及隔离target核对；RS2条目保留。
-I新解释器从非源码cwd、明确target导入，24个perfsage模块全部来自r2安装target；显式新DLL
f086真实execute→checkpoint完整保存/读回→reduce，1finding/eligible1通过。DLL是当前源码正式
构建的外部candidate；没有在安装包内重编/携带DLL，不冒称完整发布安装包。未改服务环境。

同一不可变公开300-work文件，仅重测r2，旧9fee成本收据复用未重跑：冷92.496ms、暖3次
中位71.292ms、峰值工作集52305920B（旧80.511/89.340ms/51908608B），摘要30260B、0新query。
非受控大规模benchmark，冷暖波动不宣称提速或4000份达标。基础analysis除两个新增摘要，
恰有两个无history审计值变化：deep_investigation_plan.history_dataset_id从空串改cost-run；
history_evidence_snapshot从8bb530ed…改02166b78…，因为正确读取实际冻结身份。原root/计数/
预算及其它字段不变；cost.json逐路径记录旧/新值，不粗删deep_plan冒充完全一致。

A16独立primitive仅编译其独占test source，链接r2同68个生产对象，生产重编0，未执行。
exe SHA f78fa7c8e63411c14f64b917ab1b0fde234d8a22f7f5bbb7c44821f84ce66b14；manifest
绑定新candidate/sidecar、68对象及源/dep/cache/flags/compiler SHA、真实编译/链接argv。
exact-candidate-binding.json SHA f0978f1eb8a1a53b296ad06519b93df5c73cacc36322d8af5b80515ee88463a2，
绑定284个Python源、原生sidecar及独立exe。交A00派A16实际独立验收，作者80通过不冒充独立通过。

本轮已实现并完成作者工程验证的只是H01/R13/U02成熟子集；U02多片流式续片/自动启动完整
枚举、R13其它未派机制、真实4000规模及用户业务效果没有完成声明。合同/UML/原ledger由A00
登记；正式输出多了诚实附加摘要、历史覆盖unknown/checked/known的修正和上述审计身份，原首
根因及原计数不改。没有默认替库、部署、重启、自动打开报告或修改实际业务应用。生产源继续
冻结，直到A16完成并由A00交还。最终r2/delivery.json是本轮交还入口，c55证据不覆盖。


### M02/U02共享预算集成：已接收与恢复导入窄修（集成尚未应用）

A00交还A02现有编排文件的一处导入缺陷：`native_execution.py`恢复路径读取
`native-unit-order.json`使用`_document`，但该既有函数没有导入。仅在现有
`from .native_checkpoints import ...`增加`_document`，不新增另一套读取/恢复逻辑。
CAS前像59dabe124915b4d40f1bfbf4d0457d775c6e57436c08cae40e81a7933dec7020，
后像f2cc88f34163ebcdb10c1bf7cd3a2601547ae1176e34a1e5b51422e28b7905f3。
内存compile、实际模块导入与既有callable同一性、真实JSON读取通过；完整原生恢复由
A02 V01四缓存检查接续。收据在本任务输出`recovery-import-fix.json`，不能冒称全链已验。

后续局部设计沿A00核准合同：M02预缴通过FrameMatchPlan/ComparisonPlan交给
WorkIdentityView及global reducer，512KiB/64KiB占共享8MiB/256KiB；权威unit audit单份，
原业务投影不复制新增审计，global只用真实可解析资产/section引用。预缴先于分配和U02
reduce；零预缴保留旧U02字段值；没有全局摘要时擦除首unit继承值，未知不转正常。
A01独占公共声明/装配及精确私有补丁合入，不接管RS2/V05其它段。A10最终manifest
7200bfdd13e44f7c39f4516a903fe570ae089e8e221a1180f34f1fcf61982702和所有源/补丁SHA、
当前CAS前像及三份`git apply --check`均已核对；仅预检，无生产原生写入、无构建。
A03尚未定稿，须最终live副本表/预缴排序补丁和A00批准后一次合入、集中正式构建与检查。
f086只是既有独立验收快照，不能证明本增量。未替换默认DLL、部署或重启服务。


### M02/U02 第一候选统一合入与集中验收（需原owner返工，未宣称完成）

A00 `m02-final-apply-approval.json`明确批准后，逐项核前像并只合A03 final六文件、
A10最终私有work-evidence TU及M01四类已批准新gap断言adapter。未复制shadow依赖头。
所有规范LF字节与作者stage相等；原unit_population CRLF保留，实际raw SHA
 de13f2dcb6d4f165a484658a717712973c2a271a8ff730035cd083ce23269399，LF328a844b…。
公共类型/空global摘要擦除已经在A03 combined里，未重复套A10公共补丁。RS2/V05其它
原成果保留；原配对/score/阈值及完整render/OH alternatives循环不变；近候选quality纠错
与可选audit cap独立。没有更改事实/解析缓存或ABI版本。

正式O3/jobs4/原g01增量cache，实际15原生smoke通过；生产33 TU编译35命中、
含smoke总44编译39命中、83依赖扫描；耗时330.659秒，418生产/资产输入全程无漂移。
新库SHA6c1ab84ff915f1c3957cbb69c57e6f32d85f03256f6614b80aa390fd37f7f6c9，
sidecar b042ec15a6da6f6c84dd2c8ac272e4d672a94b60030c6dd6c7f4b85cb21f887a。
没有用旧f086库证明新计算。共享头依赖实际重编，未降低优化或smoke要求。

集中首轮包含原A02 V01全20项、新M02、M01、旧pair预算parity、U02/H01/R13及启动端点：
132项122通过/10失败/0错误/0跳过，137.142秒，所有测试/原生源guard无漂移。
原log/XML/JSON均保留，不重新生成冻结基线。10失败中：V01一项严格比较新增global
unit-asset路径/SHA及关联预缴变化；作者M02七项与M01新gap两项涉及具体admitted候选、
拒绝subreason、既有局部feature query实际anchor范围和reduce扁平返回夹具假设。
未由集成方猜测改产品或放宽断言，A00已派原A03分类；旧pair/count/budget及其它成熟
U02/H01/R13相应用例通过不等于新M02整体通过。

V01实际全部trial checkpoint_restore差异为空；fact_restore新增审计leaf为真实资产
从native-unit-checkpoints到fact_restore/checkpoints的路径和SHA、global reserved及
shared prepaid/total derived/string；另有原精确saved→reused诊断。16份真实资产已逐一
核SHA、unit和真实section并原样复制，供A02窄分类，不删整个审计对象或伪称全输出相等。
`failure-evidence/v01-assets-verified.json`给原引用/复制体/真实global结果与预缴上下文。

预算作者CPP使用同68生产对象，另链接旧TU重命名oracle，实际17组通过、assert开启；
零预缴全字段相等、shared扣减、溢出/缺证/取消/非法列检查通过。1000次局部投影
baseline137300µs/zero129624/prepaid134872，不是大规模Trace性能。A16独占8组CPP仅
按其原源码O2/-UNDEBUG编译，链接同68 O3生产对象，未替A16执行；完整object/cache/
compiler/dependency SHA和真实argv保存在independent-primitives.json。
exact-candidate-binding.json为a16-m02-budget-candidate-binding/1，绑定新DLL、sidecar、
284 Python源及独立目标；明确作者首轮仍有失败，等待返工后A00放行独立执行。

同一不可变300-work公开文件/绝对路径，仅重跑新6c；旧f086记录不重跑。冷77.474ms、
暖3次中位72.916ms、峰值工作集52576256B；旧92.496/71.292ms/52305920B。
0新增query，完整base-analysis恰只增加comparison_contract.frame_matching.matching_audit，
首根因/计数/预算无差异；非paired matcher/真实规模/USS基准，不能据此声称提速。

早期manifest.json的waiting准备收据保持原字节，不覆盖；准备runner已修自身ROOT层级
及添加获派V01作者检查，精确旧raw字节在preparation-snapshot，SHA与旧manifest匹配，
实际版本在runner-versions.json及本轮delivery.json逐项登记。当前交还入口delivery.json
明确require-owner-classification，不是正式发布完成。只读成本/绑定结束后A00可放行
A02 benchmark与A03获派测试窄返工；必要补丁齐后集中检查，若无C++改动不重编6c。
未部署、替换默认DLL、重启服务或打开报告；真实业务效果与规模未验。


### M02首轮返工接收：仅两份synthetic测试已CAS（等待A02，不提前复跑）

A00明确核准7328dded985279117f23e5cd50f0802edf85d1f9931c29c6a21809b93419e9fb
作者final manifest后，逐项核其全部artifact摘要、root批准和两原生产测试前像，仅应用
`test_native_frame_matching_m02.py`到14b3b0aa…、`test_frame_matching_field_audit.py`
到dca19746…，保留原换行并compile通过。作者原生取证说明8项夹具/断言前提及1项扁平
reduce返回误解，保留旧负例并增加真实near/tie/anchor正例；未修改native或数值策略。
这两文件作者staged36通过不冒称集成方复跑或独立验收。

收据`fixture-repair-1/repair-applied.json`绑定精确前后像、备份、原manifest/delivery/
binding/checks-1/runner历史SHA；旧证据字节未动。132native和6c sidecar逐字节一致，
不为synthetic测试返工重建DLL。A02 benchmark修复仍待root另行批准，未写benchmark。
另备`run_checks_2.py`，将捕获新的native/Python/资产/benchmark/测试/runner组合前后
指纹并集中运行全部原套件；当前未执行，不将旧418guard当作新组合验收。


### V01首轮返工接收：窄资产证明已CAS（等待最终GO，不提前复跑）

A00明确批准`v01-relocation-approval.json`后，实核A02 staged-delivery
c0b063f1c9c9bbf9480db06b677157f92d231860ceef74ce37a3b5a7a6b4ca17的全部
artifact SHA与两生产前像，仅CAS scripts/workbench_benchmark.py至7e973781…和
其V01测试至517964e8…，原换行保持，compile通过。该修复在benchmark验证实际owned
saved registry、完整unit内容/身份和真实section，再把精确路径/SHA及六关联成本leaf
分类为metadata；保留全部full diff、native_output_equal=false与业务变化拒绝。
A02 34项stage IO只复用旧真实资产，没有冒充本次新native执行。正式原20及新增actual
四缓存检查仍须集中跑；本阶段未执行，未提前给通过结论。

`v01-repair-1/repair-applied.json`记录所有前后像、root批准及旧checks-1/manifest/
delivery/binding历史字节不变，native132仍与6c/b042精确相符，不重建C++。
A17研究登记资产本轮另有显式更新，旧418guard不能覆盖新组合；等待A00最终asset SHA、
必要metadata测试窄补丁和GO后才捕获新完整组合并集中验收。


### M02/U02/V01统一返工后集中作者验收通过，交独立执行

在A03两份synthetic测试、A02 benchmark与其原/新增测试、A17 rev12资产均停止写入，
且A00明确GO后，单次集中运行原checks-1完整suite及获批新增场景：实际XML172项，
172通过/0失败/0错误/0跳过；pytest143.48秒，runner145.565秒。不是把原132数量沿用。
新429组合为native132/Python284/knowledge asset/pyproject/benchmark/所选9测试/runner，
前后及封存时逐字节完全一致；未选研究metadata文件仍由A17单独验收，不冒称全仓通过。
A17资产942787B、28f34d268d05e56cd36020dd8b0e35ce144c92d60b9effeef573b6ba169f29ac，
固定snapshot d28a561aeba4506c47d07d5702919e34701d2acdd6b1b0eaba4d95fc08d77a42/rev12。

不涉及C++返工，仍实际执行6c1ab84f…/b042ec15…，132源与sidecar全部相符，没有为夹具
或benchmark修复重建/替库。原checks-1的122/10、原manifest/delivery/binding及所有首失败
原件不覆盖；新证据为checks-2.*、combined-source-*-checks-2.json和delivery-2.json。

V01此次实际新四缓存4trial，真实native_execute16次/global_reduce12次；这只计V01，
不伪称已统一计出其它172测试的所有ABI调用。28份真实返回均核SHA后原样留存；16份
saved unit资产另核SHA/unit/真实section。所有trial native_output_equal仍false、全部full
leaf差异保留，精确owned asset/冻结身份/section/缓存叶与六成本关联验证成立后业务相等；
checkpoint_restore差异为空且checkpoint_output_equal全部true。完整benchmark、原返回、
资产及proof在checks-2-native-benchmark-evidence。小样例worker子树USS已实际采样，
不是完整真实规模、4000Trace或业务收益验收。

新exact-candidate-binding-2.json（schema a16-m02-budget-candidate-binding/1）SHA
 e82fb3dc4ee325ad42c5ebfdd625898d43cf76241adae488c1f1042ecbc0730d，
绑定新组合、284Python、rev12资产和同68生产对象的A16八组目标；CPP目标只已编译/链接，
A01没有代跑独立验收。最终作者交还delivery-2.json SHA
 9a0dc5ca673370811d76e38d1ef98065375e880a307859d646b5804a79c31559。
作者验证结束并停止产品源/测试写入，下一步由A00派A16实际独立执行。没有部署、默认库
替换、重启服务、打开报告、改冻结分析基线或修改业务应用仓库。


## A01-RP25-P2-CONTRACT：原样点独立技术复核与公共落点（设计交付，未实施）

范围仅独立复核A10 RP25.P2 rev2、既有原生接缝与精确实施边界。生产src/native/tests、注册、公共契约、ledger和默认库均未修改，RS2/V05写权没有转移；不是新点族上线或完整span/因果准入。产物位于outputs/sprint-20261018-a01/rp25-point-contract/，delivery.json绑定逐文件SHA，review.md列R1–R9实质缺口，proposed-contract.json给待实施类型/字段/异常/版本及生产消费关系，implementation-boundaries.json仅文件分工设计、不建立第二台账。

实际检查：A10 final-manifest b9f82918…所有产物SHA及RG7-RP25-R2 limited裁决已核；14个相关生产源、132个候选原生依赖和68个链接对象复核无漂移。新私有C++探针链接相同68生产对象，O2/Werror/-UNDEBUG，生产重编0；6组现有行为通过，构建4.115s/执行1.285s。实际确认header-only事件不损坏Running、不observe payload target；新compact key须先Array初始化；Store.project确实会展开窗口外compact行；v4可精确持久flat u64十进制/null。新族未注册且未实现，这6组不冒称新族正式native路径验收；未来18组矩阵明确未运行。7个独占设计分片依赖无环，P4/完整span不是前置。

设计必须补齐：text独立payload decoder须先于generic parse_fields并隔离sched_* scheduler_damage；SYS保留原header/record bounds错误，common_pid缺失不能伪装emitter0，payload target不产生线程生命周期。Store新族共用append/save/load验证，首次Array初始化，project初始metadata拷贝和compact展开两处均排除全表，query只借event_rows。metadata-only有早退且supplement move列表未接新族，建议首版full-native text/SYS only、其余明确unavailable/not_recorded。ScopeEvidence.metadata不会自动保存，须新增有界canonical unit appendix、scope局部引用、global真实资产section refs和A07报告消费，不能只交未消费字段。

预算/缓存：原始source点列和source-owned索引属于source驻留，不硬塞U02 8MiB；实际PointFactLimits/PointIndexLimits及记账接口尚待核准，现ControlView无现成source byte gate。选中视图/字符串/持久包和已知live副本需同M02/U02共享可选envelope，提出单unit同步PointSelectionBudget而非新授额，未实施。Python21/22只改run指纹不防旧native fact恢复；与A02独立9a804905…收据对齐，建议native parser gen5→6、wire4不动、Pythonfacts22/parser23，影响内容的冻结limits须进identity。原样点只绑定可信同源header轴；filename wall/rq-clock不混同，外部proof若影响持久事实才进身份。具体后缀/编号待A00核准。

未决与责任：A00核准首版backend范围、固定source额度及上述版本；A01对齐共享预算/保存合同，A10只接获派私有TU；RS2-2须精确交还registry/SYS/Store初始化/验证/project/save-load段，RS2-4须交还unit_sources parser/coverage和SourceQueryGeneration/execute/build登记段，旧V02/V03/V04窄例外不扩大。A01-V05交还新全局引用段；A07接只读报告。当前全部字段为待实施，不把recorded写为checked/supported，不生成span/window_wait/数值比较/根因/影响统计。实际生产接线、新候选构建及独立验收仍须另行派发；本任务完成后停止写入，不自动实施。

## M03-PUBLIC：公共原生接缝暂存实施交付，待A00一次合入

本次仅接获派M03公共接缝，不接管RS2事实/IO或重写CPU、postAndWait、根因算法。
实际补丁、输入前像、精确SHA和局部执行证据在
`outputs/sprint-20261018-a01/m03-public/`。应只应用`final-manifest.json`的13个文件，
SHA为`873a4489f41ea06d375ddfa3fb037a2be720d177ee8ca86cbb7eb69c4521885e`；
`staged/native`里的其余文件只是编译shadow依赖，不可覆盖生产。早期`manifest.json`原件保留。
最终`delivery.json` SHA为
`0896e3daf545bc45813e70ba47833b8b1fdbf11b3c75fe0e131d9e09a6919d1c`，
`seal-checks.json`实核全部13个暂存文件及patch、11个原生产前像、132个原生源无漂移。
`git apply --check --ignore-space-change final-combined.patch`通过，未实际应用。

文件与真实调用设计：`analysis_dependencies.cpp/.h`把原Store解析入口委托唯一借用候选
决策body，原语法、次序、重复行、闭合/半开边界、状态和frame_handoff核复用；新增
`unit_comparison_frame_work.cpp/.h`只建source-local marker/零时长点紧凑索引，借Function
指针、不复制Store/名称。`unit_investigation.cpp/.h`提供typed
`ComparisonFrameWork`/index工厂/wrapper和内部`comparison_basic` profile，仍走原
function/scheduler查询核；exact复用旧all/deep证据时先构造借用列与固定coverage/ranges的
lean evidence，不能先复制大resource/lifecycle metadata再erase。范围缺口不扩bounding。
`analysis_unit.cpp`在原`complete_frame_comparisons`之后调用A03测量入口；binding取实际
unit/fingerprint、原冻结manifest.config的SHA、request implementation artifact SHA，
不填示例身份。`unit_frame_matching.h`只声明该`operation_analysis`入口。

`analysis_unit_contract.h`保留M02 `audit_reservation`独占语义，新增独立
`measurement_reservation`、checked typed合计、global借用view及proof enum；不读保存JSON
授额。A03按已授权去重FrameDirectory派生3N foundation查询，exact复用优先、固定次序，
不借旧deep/reference/wakeup额度、不增用户knob。`unit_population.cpp`复用现有严格同unit
去重/receipt冲突和`source_unit_owner`不重叠证明，全验证后借真实unit authority及file ref；
仅真实文件绑定齐全时传verified proof。global view/order/keep表实际容量在reserve前预缴，
最多8192输入，原顺序恢复；超限explicit unavailable/omitted，不取首unit冒全局。
原business clone替换为field-selective copy，剥新unit完整authority/aux refs；保留A03有界
global `comparison_contract.comparison_measurements.pair_comparisons`、scalar人口及真实
unit_refs供A07直接投影，不Python重算比较、不改变原业务pair/score/count/根因人口。

A03经root批准的`unit_scopes.cpp`单push追加既有kind对应1/2值已精确接收，生产前像
`8e5994ca…`、暂存后像`34219376…`；`FrameDirectoryRow`末尾uint8为0未知/1AOSP/2Harmony，
不能拿OH容器平台覆盖guest AOSP帧。旧0只接受明确frame_platform，all/auto保持未知。
实际64位编译结构大小64→72，每row增加8B。它是内部非持久结构；本任务不变更FactStore、
parser/cache代际、C ABI或既有request/receipt版本，新增测量文档为`comparison-measurements/1`。
新增TU在`build_native.py`固定source列表和`pyproject.toml`安装源清单实际登记；已执行
暂存builder `_source_directory()`及tuple/TOML检查，完整builder main尚未运行。

预算与取消：所有live render索引/预构造列/临时borrowed候选共用32MiB unit IndexBudget，
构建前计费、source切换释放，拒绝为`index_capacity_unavailable`且保留main事实；不是每源
单授32MiB，也不是总进程内存。M03摘要/已知副本仍在512KiB/64KiB子cap内，M02→M03→U02
共享8MiB/256KiB合计不变；source索引不硬塞摘要cap。保留现有整unit取消异常和已完成
unit/fact恢复，取消未提交的unit不伪称已产partial receipt或每query消费已持久；恢复用同一
冻结人口确定性重做，不新增逐frame checkpoint。成功预算受限的测量可明确partial。

实际原生检查：私有O3/Werror/-UNDEBUG探针链接相同66个原生产对象+暂存两existing TU及
新索引TU，生产对象没有重编写回、没有用旧DLL冒充M03。`local-checks-3.json`实际5组通过：
冻结原resolver body与Store/borrowed overload等价、多种非法/平台/process/identity输入、
完整候选集含祖先/unclosed/重复/裁剪/零时长点、query profile事实列一致、budget/cancel/释放。
首两轮真实失败保留在`local-checks-1/2.json`：旧Store包含区间内零时长行而query select排除，
修正source index额外零点union，未改旧Store/查询核语义。lean exact复用修复后只重跑相关组，
`local-checks-4.json`实际通过，2MiB无关metadata哨兵不复制、lifetime/列指针不变、固定metadata
小于4KiB，无link时没有新增查询；未重复未变的scale probe。`public-final-checks.json`另有
controller/global/scope三TU O3/Werror语法通过、安装态source登记和上述实际sizeof运行。

局部成本：100600个Function/200帧，索引构建2.6563ms，冻结旧resolver120.724ms，索引
resolver11.2102ms；两遍内存扫描201200行，索引驻留17984B/峰值22024B。仅该resolver局部，
不报告端到端提速或4000份实测。索引全源预扫一次计数+一次填充，后续候选按有界树选取，
没有把全正常帧新增成逐frame全thread扫描。局部探针也不替代正式fresh candidate。

剩余明确交A00：与A03 final计算body/raw测试、A07真实prepare→PreparedReportFrames→
external_report消费者、A02严格V01 relocation适配合并，统一新候选O3构建/smoke及实际
controller/global raw execute/reduce/save/recovery/cancel/平台/报告/四缓存验收；正式新guard
须含static/report.js、overview模板、pyproject和全部实际fixtures/runner，不能复用旧429
计数冒充本批覆盖。当前未实际执行正常controller/global reducer或full builder main，未声称
独立验收通过。13文件全部仍暂存，生产src/native/tests/默认库及冻结输出未修改，未部署、
重启、打开报告或改业务仓库。封存后停止写入，等待root精确批准和统一集成。

### M03-INTEGRATE-CANDIDATE：获批19文件CAS与正式候选构建

A00 `m03-exact-apply-approval.json`（247 checks/errors=[]，SHA af417093…）明确批准后，
逐raw生产前像/暂存后像再核，只CAS清单19个目标：公共13文件、A03计算CPP及新raw测试、
A07 revision2四个生产文件，重复scope producer只应用一次；未复制shadow依赖。
原dirty内容逐文件保存在`outputs/sprint-20261018-a01/m03-integration/preimages/`。
`apply-receipt.json` SHA `40c3637462760d9560e5b3117602b1e8fc95cc581ecccde90f73f9a42d3bd7bc`，
非目标生产源无漂移；当前原生依赖为实际134文件，不沿用旧132数量。

首次真实registered builder main在72.934s以`-O3/-Wall/-Wextra/-Werror`失败：
`unit_comparison.cpp`1058–1059的existing_authority循环缺花括号触misleading-indentation。
原`build.log`、`build-receipt.json`及454项source guard保留，native/source drift=[]。
A03只补花括号、原返回控制流不变，A00 `m03-braces-approval.json` SHA6f504300…精确批准后
仅该1文件CAS至`6f3bc807…`；`braces-repair-1-applied.json` SHA
`f006706529202ab15214ffa3c19cf62ca26680e0505402ed195c79092fe7a4b5`。
没有禁用Werror、调整算法/阈值、修改测试预期或冻结输出。

第二次仍走`scripts/build_vnext_native.py`真实main，`--incremental --smoke-tests --jobs 4`，
保`-O3`优化和原cache目录`outputs/sprint-20261018-a01/g01/native-cache`，未清缓存。
实际driver290.237s/runner292.138s，69生产TU为26compiled+43cache hits；加15测试后总84
对象为39compiled+45hits。新`unit_comparison_frame_work.cpp`首轮实际O3编译4.515s并生成
可验证cache对象，第二轮正确复用，已实际注册编译链接，不是仅私有probe。
15个原生smoke全部真实执行通过，含query/population/main/investigation/continuation/history/
profile/dirty-layout/grouping/content/dependencies/advisor/list/IO/U02；复用同一批生产对象，
没有用Python回退。134原生依赖及454项构建组合前后逐字节无漂移。

独立候选路径`outputs/sprint-20261018-a01/m03-integration/candidate/perfsage-m03.dll`，
SHA `3bc528d46b6bb60bfdd8274fd7a5eb49f2afb33ca7be48deb8812ae9a98ae878`；sidecar SHA
`6eec73dd6023d36dd2331da269a351725dee06084474ab661e6964f8bd5a7ace`。
`build-delivery.json` SHA `6552f663ed2d0bc2ca512a5ecc48ee1ab93418d1cc0431458b8b03d6aa103749`
绑定首失败、CAS、attempt2原始日志/guard和builder产物。未替换默认DLL、部署、重启或发布。

A00批准制作A07 author测试/JS只路径重绑副本，保存在`report-production-bound/`。
`report-test-binding-2.json`核逐项reverse能恢复原始bytes，Python断言AST不变，JSON
fixture原SHA fe254434…不变；原A07测试和产物未改。集中`run_checks.py`已准备，包含原
完整作者套件、新A03 raw18及production报告投影，并显式执行unit19/global8两条JS命令和
独立log；未运行，不将staged报告或source guard当测试通过。

等待项：A02 relocation revision1仍未合入；A16独立复核发现其保留所有unit完整oa/ob正文
会扩大驻留，A00退回A02 revision2逐unit验证，禁止第二次读取或保留所有正文。该Python-only
补丁不需重编C++，须root另精确批准再CAS。之后捕获native/Python/registry/benchmark/
reportJS+模板/pyproject/实际tests-fixtures-runner的新全组合guard，单次集中实际raw execute/
reduce/save/recovery/cancel/三平台/四缓存验收，任何失败原件保留再分类。当前未执行新的18raw、
V01新四缓存或A16独立验收，不能因smoke通过宣称业务/完整工程验收已完；继续等总控派发。

### M03集中作者首轮：244通过/5失败，证据交还原owner返工

A00 `m03-relocation-exact-approval.json` SHA6d86e79d…经53项static和A16独立72项
IO/寿命/cap验证后，才精确CAS A02 rev3两个文件：benchmark8bc643a0…、V01测试92f4680b…；
前两次未获批准revision从未合入，原前像保留。`relocation-rev3-applied.json` SHA
`f5bc81965935ba2e0eccc43c526d1cd3b7d0076e35d242471d16a452da948819`。
该Python-only修改未重编3bc/6eec，134native源继续逐字节一致。

作者runner一次preflight因把A03 fixture目录写少`local/`在pytest启动前中止，保存
`preflight-1.json`及原runner，只在新副本修实际路径，fixture原SHA4370778f…不变。
正常sandbox的`checks-1` XML249项中49通过、199error+1failure均为pytest-temp-1
PermissionError；原日志/XML/两个JS状态全保，未当业务失败。经A00既有授权，第二副本只改
NAME/temp/receipt名称，以正常用户permissions运行同一套件；没有修改ACL或产品断言，
`normal-user-attempt-preparation.json`记录exact replacements和断言AST相同。

实际`checks-2` XML为249项：244通过/5失败/0error/0skip，pytest142.32s，
runner145.440s。新的471组合guard前后逐字节不变，涵盖134native、284Python、registry、
benchmark、实际测试/原A07与production-bound脚本及fixture、reportJS/CSS/模板/pyproject/
执行runner；不是复用旧429。两条production-bound JS均独立实际执行成功：unit19/global8，
各有log。完整失败traceback在`first-native-failures-2.json`，无测试waiver或基线更新。

5项失败分工：两V01断言共用4trial夹具，其中前3trial的cache_paths/terminal/metrics/
native_business_equal/checkpoint_equal均通过，第4trial只完成cold_parse后，下一phase写
progress.json.tmp→progress.json遇Windows WinError5。实际父sampler每20ms读取同file，
该不同于首轮pytest目录ACL；交A02只读排查Windows delete-sharing、保持续错误语义，未
自行修改benchmark。原benchmark/spec/trial/stdout/stderr/progress及完整真实返回已复制到
`progress-failure-2/`，manifest SHA489119fb…，原件不动。另3项为A03新raw测试：两个保存
归并传裸manifest作frozen_input，被原正式合同拒绝；一个failed baseline人口已是null和
unmeasured，但sources摘要缺预期unavailable行。A00已派A03核计费source摘要floor及
fixture封套，保持cap/原断言，不由集成方先放宽或擅改算法。新18raw其余15通过。

实际V01可核调用为14 native_execute/10 global_reduce，24份原生返回逐SHA原样保留；
12份已完成trial registry保存资产另核SHA，第4中断trial还有2份已写完单元资产及真实
reference侧车另存`interrupted-unit-assets/`，只称已写文件，不补造整trial成功。
`checks-2-native-benchmark-evidence/proof.json` SHA
`140605f2443cf33b85ab94ee55ec9df79e490d52b93f5625cc2d439b9527fd06`保留全部raw diff/
分类/真实asset proof、阶段边界计时和USS采样，native_output_equal仍false，完成trial的
checkpoint相等，未吞审计subtree。部分成功三trial的worker subtree采样峰值56.619/
56.693/97.985MB（十进制）；解析/索引/匹配/调查内部timer仍null/not_recorded，不冒充
分阶段纯核时长或4000份内存峰值。与已有6c基准配置hash、各输入内容hash/bytes相同且未
重跑旧基准，但第四trial未完，不发布整体提速/内存改善结论。

新增明确覆盖缺口：本V01 fixture的create_run未传baseline，两源均target；实际保留
24原返回均没有comparison_measurements，不能说已实际验证M03新authority的四缓存重定位。
M03 raw正例及72份合成IO另有覆盖，但不替代这一实际组合。已交A00按后续精确范围派发，
本轮不自行扩benchmark协议或加新客户端knob。

A16同对象独立程序已准备：`independent-primitives.json`逐一绑定实际69生产对象及cache
manifest/compiler/flags/全部依赖hash/真实link argv；生产对象重编0。原A16 index_boundaries.cpp
未经修改，O2/Werror/-UNDEBUG实际编译链接，预处理实际证明NDEBUG不存在且assert宏生效。
exe SHA b372771e…，8组未执行，不能冒称独立通过。
`exact-candidate-binding-2.json` SHA
`e43369b475566f71993196dbdb3861bd472751758973d8511b92e4149d9f98b3`绑定3bc/6eec和471组合，
明确author_accepted=false、ready_for_independent_acceptance=false。其中pending说明一处
"fifth trial"是笔误，实际仅4trial、失败为第4，所有结构化trial列表及delivery均按实际4。
最终本轮`delivery-2.json` SHA
`3149754b5bbeca90388027dc549389ab63aae9b82dffa0de9a101df2f805be0f`封存结果/收据。

停止产品源/测试写入并交还总控释放槽位。下一步仅由A00核A02/A03窄修、必要时统一新候选，
按精确差异批准相关复验和独立A16；当前默认库仍未替换、无部署/重启/发布/真实业务修改。

### M03 source/progress窄修：exact4 CAS及r2增量候选，尚未集中复验

A00 `m03-source-and-progress-exact-approval.json` SHA
`1613b80b27522961c4f7a010c033f699ba2a8edaaf60ee2190cbb916bb5f6176`明确97checks及
独立裁决后，只逐raw前像CAS4目标：unit_comparison.cpp6f3bc807→31b79d2f、新M03测试
5711865c→1e7654d3、benchmark8bc643a0→65ebea62、新progress IO测试f2d6ccd8。
原dirty前像逐文件备份，`source-progress-repair-applied.json` SHA
`f2e0a9189573a1838385b1bf90a908a6ec9e496071fa7bda0bad12284425aed0`证明旧3bc/6eec、
所有249作者失败、旧build/checks/delivery文件原byte均不变，未吸收尚在私有开发的paired补丁。

新库另存`outputs/sprint-20261018-a01/m03-integration/candidate/perfsage-m03-r2.dll`，
SHA `1041003f6631584adae8863ac3c625ec20bd10ec993e65d415ae3fbf231f90b9`；sidecar SHA
`55d342a32e9e786b353b043798a5ef62e822f90ddeddbabd02595e538053ffaa`。
真实registered builder main仍为原`-O3/-Wall/-Wextra/-Werror --jobs 4`与15smokes，
同g01 cache不清理：实际只重编unit_comparison.cpp20.614s，69生产TU为1compiled/68hits，
总84对象为1compiled/83hits，15smoke全部实际通过。driver131.192s、runner133.199s，
134native与471构建source/report/Python/test guard前后均无漂移，未把旧132/68数量套用。

同对象独立typed程序仅准备未运行：`independent-primitives-3.json`记录新69对象的cache
manifest/compiler/flags/依赖hash/真实link argv，与上一69对象映射实核只有unit_comparison
对象改变。未变的A16原始test object经verified cache复用（compiled0/hit1），用新69生产
对象实际重链为`a16-m03-r2-index-boundaries.exe` SHA0c513098…；实际预处理证明assert宏
有效且NDEBUG未定义，保-UNDEBUG，无独立测试代跑。原b372程序和旧binding仍留原路径。

构建交付`build-delivery-3.json` SHA
`ca8d613daac997d9f8ce60994887c6b6f95c7d8900fb6fbce565c1345f7b8948`；
`candidate-build-binding-3.json` SHA
`b4532bef3fd6d6d74eb9374d97484c4b6bc96c799850354b54318df1df27715c`明确只是构建绑定，
不是final A16 acceptance绑定。当前没有在新r2上运行249作者套件、新progress IO测试或
M03配对正式四缓存；不能以15smoke或作者sourceprobe冒充该实际原生验收。
等待A00核最后paired Python补丁（build结束后再精确CAS，无需因纯Python变化重编），
重新捕获最终作者完整来源组合及批准相关集中复验/独立A16。封存后停止源写、释放槽位，
不替默认DLL、重启、部署、发布或改冻结基线。

### M03-r2离线包装验证：新源码wheel与私有安装资源闭包通过

本次只做获派包装检查，独占`outputs/sprint-20261018-a01/m03-r2-package-check/`，未跑
集中suite/paired实验，未编译或加载原生库。先完整检查并逐byte复制A02现有
`m03-package-check/check_package.py`及`installed_probe.py`，原脚本未写。
脚本只复制pyproject声明的源/数据、使用静态setuptools backend，离线
`-I pip wheel --no-index --no-deps --no-build-isolation`，并`-I pip install --no-index --no-deps
--target`到私有目录；安装probe仅导入build_native/paired报告模块、核source registry和资源，
不调用builder main/native execute。旧A02 c663 wheel没有被当作新r2证据。

首轮正常sandbox在pip build-tracker临时文件ACL失败，`wheel.log`/`commands.json`/
`source-before.json`原件保留，没有生成wheel。经正常用户permissions在新`normal-user/`
子目录运行相同bounded流程，只把复制脚本ROOT parents3→4适配目录深度，原installed_probe
byte不变，exact差异在`normal-user-preparation.json`；未修改ACL。封存时读取私有target
同需正常用户permissions，未因此更改安装内容。

实际新wheel为`normal-user/wheelhouse/perfsage-0.1.0-py3-none-any.whl`，
SHA `c2a3c239ffd288763a8140c052b407bd71a6aa8256ca0da2eae00734a298663e`，
2,007,938 bytes。wheel/install/-I probe三命令均exit0，耗时分别11.129/6.842/2.728秒。
包源481项before/after完全一致，wheel484成员、声明安装资源479项逐SHA相等；无DLL/SO/
真实Trace/数据库打入wheel。安装态真实source directory位于private target，static registry
69CPP/本地include闭包65headers，含新unit_comparison_frame_work.cpp/.h；全部134原生源码
逐SHA与当前r2 candidate sidecar相等，unit_comparison.cpp确为31b79d2f…，不是旧6f3b。
paired_frame_report.py、legacy_report_adapter.py、overview.html、report.js、knowledge registry
也分别与当前生产/包成员/安装资源SHA相等。19个实际导入perfsage模块全部来自private
target，未导入native_unit/native_text/native_sys加载适配器。

`r2-source-resource-binding.json` SHA
`2d894486aa23e970f3e1fc1b058efa7d316a63701ad15000aa60c2c03293a402`绑定当前r2
1041003f…/55d342a3…身份与134源码及报告/registry资源；`delivery.json` SHA
`2401f100d298fb8f06f15bb44e2800ec1adc8f93b15fbb34148740aaefa675dc`封原日志与资源核对。
scripts/benchmark与tests不在wheel/package source guard内，后续纯Python paired工具补丁
CAS不应冒充包源漂移；若src/package-data本身改变仍须按真实hash重核。

局限明确：--target安装prefix仅在probe进程中用sys.prefix模拟，复用当前runtime已存在
第三方依赖，非hermetic部署、非Linux/system安装验收，亦非M03新C ABI或业务结果验证。
未安装到默认环境、替换默认DLL、重启/部署/发布或修改生产源；封存后停写，等待总控
最终paired补丁/集中作者与独立验证GO。

### M03-r2最终作者集中回归：287项与报告27项通过，交独立Gate

本轮严格按A00 `m03-paired-rev2-exact-approval.json`（SHA
`cf09646d3ab8436f06381b6bfdba951d01d0e5a4d61d2a30e06810cd192ec7a2`）CAS两文件：
`scripts/workbench_benchmark.py` 65ebea62…→c8342e26…，新增
`tests/test_workbench_native_benchmark_paired_inputs.py` f5f87c30…。
`paired-rev2-applied.json` SHA `10e9cfb110fe9de0cee379e1886791d28132e571b22766d26290f8b7844a4de6`
保留原前像；无native变动，不重编。候选仍为独立r2 `perfsage-m03-r2.dll`
1041003f6631584adae8863ac3c625ec20bd10ec993e65d415ae3fbf231f90b9，sidecar
55d342a32e9e786b353b043798a5ef62e822f90ddeddbabd02595e538053ffaa。

`outputs/sprint-20261018-a01/m03-integration/run_checks_3.py --go`实际执行当前生产绑定，
按已证实的pytest临时目录ACL限制直接用获准normal-user权限执行同一bounded命令；没有
修改ACL、断言、classifier、冻结输出或业务源码。pytest真实287 passed /0 failed /0 errors /
0 skipped，247.63s；runner含两JS和guard合计254.103s。production-bound unit JS19与global
JS8各自命令exit0/独立日志，原A07断言和fixture未改。515实际所选来源（native134、全部
生产Python/包数据、registry、benchmark、report JS/template、实际tests/fixtures/runner）
before/after及封存时均无漂移。既有checks-1/2、249首失败、旧candidate和收据均保留。

旁录plugin只在pytest父进程，逐调用stream JSON/hash，不改返回、异常、预算或取消，不在
V01计时CLI worker内。156 public attempts中，真实成功返回106 execute/38 reduce，另11 execute
和1 reduce异常单列，不由public exception推断已进入C ABI。全部请求/成功返回归档逐SHA/
bytes校验，observer errors=0；归档41,370,905B，额外旁录IO约7.684s，不把整个套件耗时当纯
计算性能。`boundary-records-proof-3.json`保留逐raw绑定，没有累计持有所有大outcome。

默认V01真实四trial（2/7帧×2源×2重复）四缓存全部成功，actual16 execute/12 reduce，28份
raw返回、16份保存unit资产逐SHA封存。cold分别3.880/2.484/4.632/3.913s，fact restore
1.729/1.426/2.981/3.777s，checkpoint1.350/1.385/2.206/2.072s，result reuse
0.022/0.023/0.069/0.073s。worker子树采样峰值USS分别58,101,760 /55,824,384 /
97,054,720 /98,357,248B；不是OS/RSS峰值或4000份外推。原生子阶段计时仍not_recorded，
不虚构parse/index/matching时长。benchmark checks的all_trials/candidate/benchmark/inputs
unchanged均true，旧6c同config/输入只读引用不重跑。

四trial `native_output_equal=false`原值及25/25/55/55项fact_restore完整diff保留，逐项为
asset_relocation_metadata10与cache_metadata_change15/15/45/45，不能改称raw全相等；
checkpoint_output_equal全true，checkpoint diff全空。此默认V01夹具target-only、0份M03
comparison_measurements authority，故不把这组四缓存宣称为M03配对资产迁移验收；正式
paired A/B由A02下一阶段独占执行，新paired公共23项仅是工具契约/IO检查。
`checks-3-native-benchmark-evidence/proof.json` SHA
`fc17922b463cd9c33d76b75082787e88f071cdd834298bc70f8235cd029d94aa`。

最终真实`a16-m03-candidate-binding/1`为`exact-candidate-binding-3.json` SHA
`296987a26a1976ab5e06eb3e06cec0a5d0feb677d5b1f61b6c114e4cb2b05d85`，534来源=
515作者实跑guard+独立24场景/8typed准备文件/合成inputs闭包。当前r2/native134、c8342e/
f5paired、same69生产objects/compiler/flags/依赖/link argv、新unit_comparisonobj及独立
assert-enabled testobject/exe全绑定。`independent-primitives-3.json`及旧build3收据继续复用，
A01未执行A16程序；历史publication preparation里旧6f3b源码hash标明是旧快照，不代替本次
实际134sidecar。binding仅授权独立验证，不自报独立accepted。

`delivery-3.json` SHA
`a8c2f08cad20f5776c03c80db3c69b4c42494cb53b1d45335bd4683e0d95a2dc`封XML/log/
JS/guard/完整diff/原生旁录/候选绑定及脚本。包装r2已有独立wheel收据不重复构建；scripts/
tests不在wheel内，最后paired工具CAS不冒充包资源漂移。只读process核查起初sandbox CIM
拒绝已保留工具输出，获准normal-user psutil精确Python脚本检查结果无run_checks_3或
workbench_benchmark残留；`process-release-3.json`记录，未终止或修改任何服务。

剩余：A16真实24场景+8typed独立Gate、A02正式paired A/B、S01总控安排的少量独立检查、
用户真实业务效果验证。作者通过不标全M03完成。已交A00并停止测试/原生/基准进程及生产
写入，不替换默认库、不部署/重启/发布、不自动进入下一任务。

### E01唯一公共集成：八个精确目标进入正式源码

按A00 `e01-eight-target-exact-approval.json` SHA
`215ec4dd68755e1e78a44f189810686981ef90c60efa921a3783fbffc481e1a0`逐项核8target正式前像、
staged SHA、compile及A16独审SHA后byte copy，原前像另存；不复活旧rev2 module。
四既有文件deployment/artifacts/app/scheduler与四新增文件evolution_collection.py、
gap_collection.py及两独立tests均精确符合批准内容。新module23ff4f45…、collectora134887c…。
真实接线为deployment校验既有知识工作区及固定binding、app配置/任务freeze/状态投影、
artifacts发布enqueue、scheduler GapCollectionPump kick/close、已保存native audit读取进入
既有gap账本；本次不重算内核结论。8文件compile与6生产模块从workspace src实际import均
通过，无App/Scheduler/EvolutionStore实例构造，无native adapter导入/原生执行。

独占产物`outputs/sprint-20261018-a01/e01-integration-applied/`，
`apply-receipt.json` SHA `1fddca7f8edf8514c48e6e58bd918fa1d290f824b642cffeb2aaa9b6057c4078`。
旧534作者binding中3个A16独立测试后来修订已明确发现、未覆盖；初始透明报告保留。
按A00明确指定当前6a65880a…reconciled534基底，只替4既有hash并增4target形成538，
全部当前SHA一致。正式`production-source-binding-reconciled.json` SHA
`f94deb5eaea7178a70b493aac1a770a4245b6af0799f6761a1f808000e755b2e`；134native/
1041003f…r2候选及55d342…sidecar不变。A16辅助勘误实际在m03-independent下，另封
auxiliary-erratum.json，不回写任何历史binding；记录历史实际执行与metadata核对差异。
`import-compile-checks.json` SHA `e622cf04931e84a9793835ad97f81cde198009b02bb3a4539586202841882840`。
`delivery.json` SHA `599cdde6a2cf23ca6631d4b5dd9086f569bd391fceb615212e80c5e32f54e1b0`。
本阶段未build/全套test/包安装/默认库变更/服务重启；安装态及OS symlink真实兼容待独立
验证，不把staged或源码import通过当安装态能力通过。后续仅承接A00新派I01私有包装检查。

### I01窄包装续接：E01正式源码离线wheel/private-target安装闭包

按A00追加GO仅包装/导入，独占`outputs/sprint-20261018-a01/e01-package-check/`。
复用已审m03-r2普通用户check_package.py/installed_probe.py精确复制：仅ROOT目录层级4→3，
以及probe新增6个E01生产模块导入；reverse替换逐byte恢复原脚本，原件不写，
procedure-intake.json保存前后SHA。已知pip临时ACL直接用获准normal-user执行，不先造相同
环境失败、不改ACL、不清缓存/目录。全流程--no-index/--no-deps/--no-build-isolation，新的
outputs私有target，-I从outside目录导入；未运行builder main或任何原生/业务套件。

新wheel `wheelhouse/perfsage-0.1.0-py3-none-any.whl` SHA
`616954cbe14acc6b9e0eb67090b4ea4795309bf5fcd5d3f15b003bff745056f8`，2,018,554B。
wheel/private --target install/-I probe三命令exit0，耗时27.141/15.793/7.295s；准确argv在
commands.json。483包源before/after及封存时SHA一致，486wheel成员、481声明安装资源
全部逐SHA一致，无DLL/Trace/DB混入wheel。134native=69真实注册CPP+65本地头闭包，
含新comparison frame index TU/h和31b79d…unit_comparison，全部安装资源与1041003f…r2
sidecar源码一致；没有编译或加载默认/候选原生库。

实际private target为`F:\Pythonproject\PerfSage\outputs\sprint-20261018-a01\e01-package-check\target`。
63个导入perfsage模块全部来自target，含deployment/artifacts/app/scheduler/
evolution_collection/gap_collection；没有native_unit/native_sys/native_text适配器导入。
8目标逐项登记，6个src生产文件在wheel/target的字节与已批准SHA相等，2个独立tests按既有
包契约不打包，明确只核源码SHA，不为“8个安装”改变pyproject或将tests塞入包。

`installed-source-binding.json` SHA
`c6ee027b94a467c5f1d1309aee9c04a7765ad806212744586de6098e15fa1bba`绑定f94deb…
当前538来源、全部包资源/安装字节及候选身份。`delivery.json` SHA
`55a200ba26b26e5bf636d95f956f1ad93520399fab60dc897b7ac6d763b99d19`封日志/命令/源资源。
--target安装prefix仅probe进程sys.prefix模拟，第三方依赖复用现runtime，不是hermetic、
Linux/system部署、native C ABI或E01实际发布/恢复业务验收。目标目录/命令/新binding已交
A00，由总控在该私有安装态继续真实native→publish→store/恢复/授权读回；A01不重复执行。
全程未改生产源码/default DLL/默认环境/服务/冻结输出，无其他任务自动启动。
