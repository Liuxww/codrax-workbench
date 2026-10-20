# Agent 1 交接：列表更新机制与差量方案（RS2）

2026-10-18。依据 [research-1.md](research-1.md)。本文件只列交付、需要集成负责人接线或
裁决的共享点、我实际验证和没有验证的内容。未做生产接线、未替换默认 DLL、未提交真实 Trace。

## 1. 交付物

| 文件 | 变化 |
| --- | --- |
| [native/unit_list_solution.cpp](../../../native/unit_list_solution.cpp) | `/1` 行为逐字节保留；新增 `list-update-contract/2`（多区间内容变化 + 身份稳定的插删移动）；新增具体拒绝理由与语句上限 |
| native/unit_list_solution.h | 未改（冻结签名，仍是 `prepare_list_change(finding, tid, context, ControlView)`） |
| [tests/test_native_list_solution_rs2.py](../../../tests/test_native_list_solution_rs2.py) | 新增 35 项实际 ABI 测试 |
| [tests/native_list_solution_rs2.cpp](../../../tests/native_list_solution_rs2.cpp) | 新增模块级 C++ smoke（含取消） |
| [research-1.md](research-1.md) | 源码/点位核对、一级边界、方案正确性条件与反例 |

`/1` 兼容性要点：`changed_range` 字段、`native_full_invalidation_and_computed_content_change_range`
理由、`before` 单行文本与失败理由顺序都和 RS1 相同；`/1` 的多区间、插删移动仍然返回一级。

`/2` 新增必填语义（其余字段沿用 `/1` 名称与含义）：`bind_semantics=full_rebind_from_snapshot_bind_inputs`、
`identity_semantics=stable_unique_item_identity_across_generations`。输出词表与 DiffUtil/
`AdapterListUpdateCallback` 一致（移除→插入→移动→内容，全部无 payload），依据见 research-1。

## 2. 需要 Agent 4 接线或裁决的共享点

1. **构建 smoke 名册（唯一必需的共享改动）**：把 `native_list_solution_rs2` 加入
   `src/perfsage/vnext/build_native.py` 的 `names` 元组。该测试链接全部生产对象（与既有
   smoke 相同），单独编译无法在没有 `fact_store.cpp`/`trace_engine.cpp` 等生产对象时解析
   符号。我未改该文件；已在 `src/`+`native/` 的冻结副本里把名字加入名册，用
   `--incremental --smoke-tests` 实际跑通（结果见第 4 节）。
2. **文档同步（你负责）**：`docs/native-resource-solutions.md` 的“未覆盖”清单里
   “结构/多区间列表 diff”已由本轮 `/2` 提供，需要改述并把观察者语义自动提取、
   Compose/Lazy 仍列为缺口；`docs/agent-tasks/resource-solutions-rs2/integration-results.md`
   由你填写；`docs/architecture-v1` 若在契约/类图里列举资源方案模块，需要补
   `unit_list_solution.*` 与 `/2` 合同版本（接口签名未变）。
3. **知识版本保持不变（请确认）**：`unit_optimization_knowledge.cpp` 的 `rv_incremental`
   前置条件已包含“本次仅局部 item 变化；新旧数据快照、item 身份、内容相等和 payload 语义
   可证明”，反例包含“整个数据集确实变更、item 身份不稳定、必要副作用或更新顺序不能合并”。
   本轮是把 RS1 更窄的**实现**补齐到该规则已有语义，不是新增知识。继续使用
   `optimization-knowledge/4-resource-solutions`，避免改 `proposal_id` 与冻结对照。
4. **源码块校验不需要扩展（请确认）**：`/2` 的 `before` 仍是单行
   `adapter.notifyDataSetChanged();`，共用验证器只按 `before` 的行数逐行比对源码，`after`
   多行不参与前置源码比对。若希望 `after` 也做源码核验（例如要求目标行块存在），需要新规则，
   本轮不做。
5. **共用 support 未新增函数**：`/2` 只复用 `at/rows/yes/ref/digest/word/poll/call/threshold/failure/ready`。
   若要把“身份键控快照差量”提升为共享能力，需要先有第二个职责真的需要（IO/图片都不需要），
   否则应留在列表模块。
6. **一级机制增量建议（未实现，属你裁决）**：渲染线程侧的类型化列表准入。现状见
   `unit_supplementary_explanations.cpp:355-362`（`android_rv_bind`/`android_rv_create` 规则，
   `render=false`、5ms 门槛）与 `530/535/544-561`（候选补充只遍历 `own` 切片）。因此 RT 侧
   的 RV 行不形成类型化列表机制，RS1 记录的联合 RT 用例只有 `function_load`。
   若要补，最小条件是：同一 tid、完整同步、调度覆盖完整、区间落在该组件的
   `RV FullInvalidate` 段内、Running 并集达到现有一级门槛，并且必须能区分“该 RT 组件真的
   执行了 RV 绑定”与“行来自父帧投影”。同时必须有 RT 正例、generic load 反例不晋升的行为
   测试，并逐字段对照旧结果。**确切切点我没有逐行确认**（是否应放在 `candidates()`
   还是联合组件生成处、是否需要新证据字段），这一项保持未知；本模块不绕过它。

## 3. 测试与边界（提供给集中验收）

- 正例：trace/fence-gap/startup × aosp/guest 的多区间内容变化；单区间 `/1`；插删移动与
  混合编辑；8 组确定性随机快照对（生成序列回放后必须还原新列表与真实变更位置）。
- 反例：首次布局、全量内容变化、零变化、整份换表、身份重复、payload 依赖语义、
  身份不按 item 语义、过期代次、`generation` 为空、绑定工作不在失效段内、独立 inflate
  冒充、碎片并集不足 10%、语句超预算、缺合同（同时逐字段对照原首根因/统计未变）。
- 取消：C++ 层用已置位的 `ControlView.cancelled` 验证抛出 `std::runtime_error`。

## 4. 我实际验证了什么

1. **单文件编译**：`clang++ -std=c++17 -O2 -Wall -Wextra -Werror -I native -c
   native/unit_list_solution.cpp`，0 错误。
2. **候选库（冻结副本，不是工作树）**：工作树在本轮被其他 Agent 同时修改
   （`unit_image_solution.*`、`unit_optimization_evidence.*`、`unit_source_verification.*`、
   `fact_store.cpp`、`analysis_evidence.*`），整树构建被构建器按设计拒绝
   （`native sources/headers changed during build`）。因此把 `src/`+`native/` 复制到本机
   输出目录外的临时目录后构建：67 个生产对象、`-O3 -Wall -Wextra -Werror`，产物
   `perfsage-agent1-list.dll`（15,099,904 字节，SHA256
   `af7d3dabd5994421b0f3ba42f93fa77b3dae33601b86ff8febe12aae16823462`）。
   **没有替换 `build/perfsage_vnext.dll`，没有部署。**
3. **实际 ABI 回归（列表专项，我的新测试）**：`PERFSAGE_NATIVE_LIBRARY` 指向上述候选库，
   `python -m pytest tests/test_native_list_solution_rs2.py` → **35 passed（7.82s）**，
   含两条超预算路径（分散内容变化、交替移除）与 8 组确定性随机快照回放。
4. **RS1 既有列表期望（兼容性）**：同一候选库跑
   `tests/test_native_resource_solutions.py -k "rv_incremental or list"` → **24 passed**；
   整套 `tests/test_native_resource_solutions.py` → **71 passed（44.00s）**，即 `/1`
   局部区间、`changed_range`、全量/零变化/分散/移动/重复身份反例的既有期望都没变，
   IO/图片配方在同一次构建里也未受影响。
5. **模块级 C++ smoke**：用冻结副本把 `native_list_solution_rs2` 加入 `names` 后，
   `build_native --incremental --smoke-tests` 链接同一批生产对象运行通过
   （`list_solution_rs2_unit=ok`，67 个生产对象全部缓存命中、只编译该测试）。
   这证明测试能被正式名册方式构建；仓库文件未改。

## 5. 未完成与未运行

- 没有跑全仓回归、旧库严格对照（36 场景逐字段）、局部成本对比、真实 Trace、4000 份吞吐；
  这些属于集中验收，不在此声称通过。
- 没有生产接线；`device_source_location_verified` 仍为 `false`，没有真实设备正向收益证据。
- 未实现：一级 RT 类型化准入；payload 内容映射（方案不传 payload，只要求完整重绑语义）；
  Compose/Lazy 列表；观察者语义自动提取（仍是调用方审查事实）。
- `ListAdapter` 源码本轮未逐行读取；`AsyncListDiffer` 只按同 commit 的符号与注释语义引用，
  未记录行号。

## 6. 工作树与并发注意

- 我只改了自己的独占文件与本文/research；`unit_list_solution.h` 未改；没有 reset/还原。
- 其他 Agent 正在改 `native/`，集中构建时请在他们都停手后一次跑；构建器会因构建期间源码
  变化整体拒绝发布，这不是我的模块错误。
- `native/.rs2-write-probe.txt` 是我做沙箱写/删能力探测留下的空文件：本工作区禁止删除和
  重命名（删除被测为拒绝），我无法清除。它不在 `build_native.py` 的源清单内，不影响构建；
  有删除权限时请清理。
