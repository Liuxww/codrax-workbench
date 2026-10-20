# A01 — N01-R2-INTEGRATION-PREP

本次只交付独占集成准备。正式源码未合入，未编译、加载 DLL、执行原生或重启服务；
未覆盖候选3、clean wheel、默认库、冻结基线、作者包、RS2 或其他在途成果。

## 输入及批准边界

- 作者：`outputs/external-cooperation/N01-ALIGNMENT-REDUCE/rev2/delivery.json`，
  SHA `130d2d08182a9f1efb91100a9d7ef19ef4a99fe7699f2369e2e7d577543e48ee`。
- 独审：`outputs/external-cooperation/G02-N01-ALIGNMENT-REDUCE-R2-REVIEW/delivery.json`，
  SHA `2cb15d4d904cd6fa8a4bf13e24d9dd310b356bfe27782dacb5a4371f20211477`。
- A00 接收收据：`outputs/sprint-20261018-a00/auto-intake/n01-alignment-r2-independent-intake.json`，
  SHA `8d1a980c3c4cf4da9d421ffde3449095174365b569977d2611bb9499379ccac9`。
- 两包全部 `files`、作者/独审 stopped 与交接双 SHA 均实际核对。独审原19、额外5、
  边界9和新 TU O3/Werror 的事实片段执行是已有证据，不能替代完整 reduce C ABI 验收。
- 只准备 `native/unit_population.cpp`：
  前像 `e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`；
  后像 `e14b427bee12b04809afd7482634626abef69b8d3e2654f64cd5c6d3853d5e5c`。
  不接 R1 `alignment_merge`、第二 unit 身份表、其他尚未验收模块。

## 已落地产物与接线

独占目录：`outputs/sprint-20261018-a01/n01-r2-integration/`。

- `private-cas.patch`：原作者补丁的精确副本，SHA
  `569340e9adf26735ba80fc51fb24ee8d920405e0fc18a56c939784a9ac8a4979`。
  `private-replay-lf/native/unit_population.cpp` 已真实 `git apply --check` / apply 回放至
  精确 e14b 后像，再次 apply 被拒绝。正式文件仍为 e6ca 前像。
- `prepare.py` / `preflight.json` / `verified-inputs.json`：封版包、真实旧反例工作区、
  三个有效 checkpoint 和原 V08 合成输入逐项 SHA 核对，不运行作者 EXE。
- `candidate3-source-guard.json`：原 `delivery-attempt3.json` SHA6612914c…所列
  **55 个正式目标全部匹配**，无缺失/漂移。这是当前源守卫，不是新候选运行。
- `run_pending.py`：可运行但本次未执行。复用 verification-rev2 已核准的
  `ExecutionBinding`、`guard.verify_freeze`、`guard.bind_candidate` 和
  `native_chain.check(groups=['failed_cycle','recovery_duplicate_order'])`。
  原 corpus/cases/expected/assert 不动。真实入口为 create_run → analyze_run →
  native execute → checkpoint → full C ABI reduce → 保存、读取、恢复、报告/事件。
  后续增加的小规模检查仍调用实际 reduce：重复不翻倍、缺 payload、同 key 内容或
  fingerprint 冲突、同 source 跨 unit owner 拒绝，并核对文件引用、嵌入引用、保存读回。
- `run_typed_pending.py`：可运行但本次未编译/执行。复用新候选完整生产 object cache，
  保留 O3/Werror/UNDEBUG，只编译和链接三个既有测试 TU 原 assert：global optional
  budget、真实 sizeof/typed host prepayment、原生输出复制阶段同线程取消。
  排除被测试 TU 自身重复链接；缺失/过时 objects 直接失败，不暗中重建整库。
  `typed-inputs.json` 固定原测试 bytes，不能用旧作者二进制、Python 取消或恒真 guard
  代替原生检查。
- `README.md` 给出未来显式 binding/SHA/cache/output 命令和真实输出位置。

## 实际函数、字段与版本边界

生产方 `native/unit_operations.cpp::build_operation_inventory` 已在
`operation-frame-observations/1.alignment[]` 记录旧诊断；
`native/unit_population.cpp::build_population` 的 unit receipt 已保存该字段。
缺口在 `reduce_receipts` 仅保留三计数。R2 的 `OperationAlignmentAggregate`、
`merge_operation_alignment`、`project_operation_alignment` 恢复全局八字段：
`catalog_records / bound_records / eligible_records / reasons / clock_status /
clock_origin / offset_ns / uncertainty_ns`。原七字段、source owner、manifest 顺序、
第一错误及 unknown/null 语义保留，不在 Python 重算聚合或推断时钟。

消费者继续复用 `native_execution._execute_jobs` 的
`stage=operation_alignment_execution` 日志，`native_execution._reduce`，
`native_checkpoints._save_outcome/_load_outcome`，`run_publication.persist_analysis`
和 `result_store.ResultReader`。本次没有修改这些生产消费者。

现有 `execution-source-binding/1` 原 schema、原工具集合的 exact closure 守卫保持。
新增三脚本及 typed-inputs 由未来**已固定的 integration delivery.files** 单独绑定；
不向原 exact execution_tools 塞额外路径、不绕过其集合核验，不加授权 bool 或忽略漂移。
未来脚本要求新库实际 sidecar/source snapshot 和 e14b 精确源，明确拒绝候选3旧 DLL。
候选未构建时不制造 binding、候选或成功收据。A00 最终 manifest 须包含这些新增入口，
脚本在执行前后查验入口 SHA。涉及未来合并后同文件其他改动，必须重新核准精确后像，
不能静默放宽 e14b pin。

## 实际检查与保留失败

- 作者/独审/执行工具封版逐项物理校验、两包 stop/handoff 双绑定通过。
- 私有 CAS 精确后像、重复 apply 关闭、正式前像不变通过。
- 候选3 55-source guard 55/55 通过；真实 V08 旧反例保存结果确实缺八字段。
- Python **3.12.14** 与 **3.8.3** 各10项纯 IO/语法检查通过：四脚本编译、
  私有 CAS、坏输入 SHA、篡改 binding SHA、错误 schema、旧候选拒绝，
  且未导入任何 perfsage 模块。旧候选负例实际经过完整旧 binding 文件/AST 守卫，
  在 e14b 准入检查处拒绝，未加载 DLL。
- 首轮 Git 默认 autocrlf 将私有后像写为 CRLF，SHA 不符；原文件及失败收据保留。
  使用单命令 `git -c core.autocrlf=false apply` 在另一个私有目录成功，未改全局配置。
- 准备脚本最初把 V08 cases 的 source 当作含 SHA 的行，实际 SHA 在原 freeze.files；
  KeyError 已保留记录，修复为复用原 freeze SHA 后完整预检通过，未改 cases/freeze。
- 可选进程只读检查 Get-CimInstance 被系统拒绝，未提权，未据此推断有无原生进程。
  本轮只启动过上述已退出的 Python/Git 检查，不构建或运行原生。

局部成本准确转述为 **5-source 收集/投影/排序片段 84.9→127.2 µs**；
requested allocation bytes **19,768→62,920**。不是全 Trace、完整 C ABI、峰值 RSS
或生产吞吐回归数据。本次未重跑其原生测试。

## 未完成与责任人

- **A00**：WAIT/JIT/O05/IO 等所有权/停写核准，批准正式 CAS 与新候选构建。
- **A01 后续获派集成**：唯一正式 e6ca→e14b CAS、新隔离库/真实 sidecar、冻结执行源；
  将本入口纳入最终 manifest 后执行原冻结双 group、真实 C ABI 负例及 actual-TU 检查。
- **独立 A16**：对新实际库、保存/恢复、报告日志和预算取消独立验收；本准备不自验接线。
- **用户**：工程检查完成后的真实业务效果验证。

本任务准备工作完成，完整原生与消费者结果仍 **pending**；不是产品能力 ready。
密封后停写，不自动执行下一项、合入、构建、部署或改动台账。
