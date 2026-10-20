# A01 批量集成准备交付

## 任务范围与当前状态

用户已接手启动12个外部会话；本任务仅准备统一集成，**全部写者停写后才可由领航授权正式合入／构建**。
独占目录：`outputs/sprint-20261018-a01/batch-integration-prep/`。
没有生产源码写入、CAS、编译、DLL加载／替换、部署或服务操作；不修改主A01交接或ledger。
RS2所有权及已有未提交成果保留，不接手其他作者独占源码。

## 输入、前像与输出

- H02原密封 `outputs/sprint-20261018-a04/h02/delivery.json`，SHA `9d8f180476b4cc3df73a1de52170381f16e15df930978ef579f0f33df1216ca3`。
- H02 R2覆盖 `outputs/sprint-20261018-a04/h02/rev2/delivery.json`，SHA `b6737008c7cb1b4dabadb4148ca13ddae3f520b020ee3e9e9ba3973d7426268a`；只覆盖该作者3个文件，不重写原44项。
- O04 rev2 `outputs/sprint-20261018-a06/o04/delivery.json`，SHA `e58c76fe7777092982cbc97f8889c3e0869513ab91ca20cfc9730649d61605c0`。
  独立审查正在要求返工；本暂存中其模块只作**明确非最终**组合占位，不能作为已接受后像合入。
- R13 `outputs/sprint-20261018-a11/r13-closure/delivery.json`，SHA `5fe2fd1be96f829242e03c6563627cf1ab8c091a60c9a49b2bf0ade22850a616`。
- V01 exact2已有批准：`outputs/sprint-20261018-a00/auto-intake/v01-capture-exact-approval.json`，SHA `6e8b6da41b95f2e5888bc406a24a84dd9f06c1855ea8e83a5d8d0fd017ed179c`；仍未CAS／新跑性能。

实际29个暂存目标、各自生产前像／后像／精确patch、密封输入文件核验与完整编译／安装清单见
`checks.json`。共同前像均匹配，没有文本冲突；这不代表后续写者不会引入新变化。
`native/unit_scopes.cpp` 当前 `bd96643e4a1a43e581c78c8346df6570db50edbe33f3882257fc99bc43594769`
只保留、记录，不回滚／重写或冒称A01合入。不能用104r2历史DLL证明这份新树。

## 实际接线候选

1. `unit_work_evidence_budget.h` 合并 H02 reduce五参数与O04/R13 project三参数；原4/2参数函数仍委托同一实现。
   不改公共业务头、C ABI、业务状态或缓存版本，不从JSON推导预算。
2. `analysis_unit.cpp`：原 M02/M03、U02 -> O04（同一SourceSet只读回调）-> R13 append/mirror -> 现有receipt包装。
   R13追加的prior包含O04真正own；U02没有成功投影时不启动后续R13，缺失只保留unknown。
3. `unit_population.cpp`：H02预缴头 -> M02/M03 -> U02 -> O04 -> 旧业务compose -> R13预缴复制 -> typed完成预约 -> 外层H01/H02。
   R13新增字段在旧clone点前剔除，O04消费真实已验证resolved_value，global结果不会继承第一个单元的可选摘要。
4. H02七个Python IO补丁逐hunk唯一锚点重放到**当前**生产文件，未整文件替换旧app.py，已有E01逻辑保留。
   C11/C12尚未交付，不猜测合入他们的公共端点／助手文件。
5. 构建显式新增3个cpp（history_differences、cross_frame_opportunities、startup_observations）和4个头的可用性检查；
   pyproject安装资源为原清单并集7项，RS2及所有现有源都保留。完整TU清单保存在checks中。

## 预算疑似、撤回与最小设计

详情、每阶段真实源码公式、对象生命周期、数值边界与两种防御设计见 `budget-state-chain.md`。
此前怀疑“{}早退own导致整单元失败”仅能由任意注入8MiB prior造出，未证明正常M02/M03链可达。
真实M02/M03各自512KiB／64KiB和collect的4MiB限制、H02头及M03预留可容纳既有固定头，
因此**撤回真实生产缺陷判定**，保留算式和反证，不因此发明新接口或放宽严格combine。
准备期曾尝试早退前报own，已撤销；旧机械快照保存，不能用它批准执行。
领航已核准保持现有签名最小：可选O04/R13自己的meter不足返回null/0；主预算无效／超额及取消仍拒绝／传播。
`native_host_state_probe.cpp` 只是稳定新候选的真实typed函数探针源码，未构建／执行。

## 实际检查与限度

- `prepare.py` 密封／逐文件SHA、唯一hunk、源前像、Python AST、所有新include可解析、
  编译TU唯一且全部安装、原RS2资源保留、生产源最终指纹、组合阶段顺序预检。
- 初次检查器未处理O04 artifact的`{sha256,bytes}`元数据，正常报错并修正读取；不是业务测试失败。
- 两次已完成机械检查分别282、355项通过，均非原生行为验收；最终当前数字以`checks.json`为准。
- 这些检查没有重跑作者IO、独立审查或冻结基线。新CPP未编译／执行，新候选性能没有实测。
- 本地工具启动较慢；曾以普通用户提权仅运行该独占准备脚本，没有改ACL或系统配置。

## 等待与后续

H02 R2和R13由外部独审认领，O04独审返工由原作者处理，本任务不重复审查／派发。
收到O04新密封后只更新其独占后像和受影响共享hook，再与C11/C12、R12及获准性能候选组合。
全部写者停写、领航核准精确CAS集合后，才可统一原生构建、真实调用、行为对照、局部成本、安装与独立验收。
本交付不是统一集成完成、发布或真实业务效果通过；不自动开展下一任务。

## 最终机械封口

当前 `checks.json`：356项通过，29个暂存目标，前像冲突0；完整生产编译TU 72项，安装native资源 141项。
R13原A11-handoff密封12893字节完整前缀保留，后续R14/RG8研究收件追加已单列在documentation_appends；
没有将追加内容算入R13原实现验收，也没有豁免任何产品源／测试／patch的SHA。
V01保持原exact2；无统一CAS授权，无原生构建／执行，不能据本记录宣布完成。
