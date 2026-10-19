# Agent 1 研究：列表更新机制、点位边界与差量方案（RS2）

2026-10-18。本文只记录本轮核对过的公开源码、现有实现和可验证结论；设备事实和业务
语义仍按“未知保持未知”处理，不据公开源码补齐。二级方案实现在
[unit_list_solution.cpp](../../../native/unit_list_solution.cpp)，共享接入要求见
[handoff-1.md](handoff-1.md)。

## 开工状态（基准为工作树，不是 Git HEAD）

`native/unit_list_solution.cpp` 的开工内容由 Agent 4 于 2026-10-18 0:34:20 拆分产生
（4571 字节），其列表策略函数体逐字来自拆分前的
`outputs/rs2-bootstrap-20261018/before/native/unit_resource_solution.cpp`
（SHA256 `a5513ef803ea4a99968e8a8da28727c037a3bf1eda30e66ef3536deb77e45d06`，
收据 `outputs/rs2-bootstrap-20261018/source-split-receipt.json`
SHA256 `c87a0942a047d8887ee8271eb7d40ba44d4b9229f32a4356a8364ae7b3033127`）。
该拆分文件本身没有独立备份，我也没有在覆盖前单独记录它的哈希——这一点如实记录，
不补写为已核对。下表是本轮记录到的状态：

| 文件 | SHA256（记录时 / 交付） | 说明 |
| --- | --- | --- |
| native/unit_list_solution.cpp | 交付 `6d8b6068932f7d8ce9d1b675fbc86780ad207e5c8afc7645e1fe73d73850c728` | 我的独占文件；`/1` 原逻辑保留，新增 `/2` |
| native/unit_list_solution.h | `850ac792cd59b177038cc49dd5e9957af3fd29e146fc13cf8e61938920415e01` | 冻结签名，未改 |
| native/unit_resource_solution_support.h | `a14b82c22caea6d87d4dc5c2f02cd4f48264d3c02badc425e51b336c8bd3ac3c` | 只读复用，未改 |
| native/unit_optimization_evidence.cpp | 记录时 `3aef24ec1557ee20f4637f055350718608177160fe64d1228626b7732295d41d`，交付时 `547677d2355976ee9be6bb62b93d11bc02307cfba3e3717e640c2086884afc85` | 只读；期间由 Agent 4 继续重构（新增 `unit_source_verification.*`） |
| native/unit_resource_solution.h | 记录时 `8fbc99604fe50e912fe86d727a82195678852f2532fc5f3a2f4885ebbfe04b6b`，交付时 `01258a4631a833a78074da645ad643b1a1fd89c6d91a747e1a2ddfe8a39381f4` | 只读；期间由 Agent 4 修改 |
| src/perfsage/vnext/build_native.py | `d178f5635a4bb5f5508fbb5f339fa6788fc5701bc9923d29d34aa41afdca7d1c` | 只读，已含 unit_list_solution.cpp |
| tests/test_native_resource_solutions.py | `571061bb805ba7fe5131da188214629ca4d9cd331d77ea9ade32f1265646db6f` | RS1 既有测试，未改 |

工作树存在其他 Agent 的未提交修改（期间新出现 native/unit_source_verification.*、
tests/test_native_image_solution_rs2.py、tests/test_native_optimization_intake_rs2.py）。
本轮只改自己的独占文件，没有 reset、还原或覆盖同名文件。

## 固定源码与点位发射条件

固定源码：`androidx/androidx` 与 `platform/frameworks/support`
commit `edd8bafb328feda384a1048242a66d77f12b6699`，路径
`recyclerview/recyclerview/src/main/java/androidx/recyclerview/widget/`。本机快照
（RS1 取得，SHA256 记录在 `outputs/resource-solutions-20261017/research-receipt.json`）
中的 `RecyclerView.java`、`DiffUtil.java` 已逐行核对；`AsyncListDiffer.java`、
`AdapterListUpdateCallback.java` 本轮按同一 commit 从 `androidx/androidx` 源码视图读取
（该视图与本地快照同为含 `org.jspecify.annotations` 的同一修订），只引用符号与注释语义，
未记录行号。

| Trace 名 | 发射位置与条件（同 commit） | 线程 | 是否包含业务工作 |
| --- | --- | --- | --- |
| `RV FullInvalidate` | `RecyclerView.java:346` 定义；`2204`、`2234` 在 `consumePendingUpdateOperations()` 中开段并包住 `dispatchLayout()`。进入条件：（a）`!mFirstLayoutComplete \|\| mDataSetHasChangedAfterLayout`（首次布局或全量数据变更后）；（b）有 pending 更新且含 `ADD\|REMOVE\|MOVE` 或其它非 `UPDATE` 类型 | 触发 layout 的线程（Android 视图线程） | 包住 dispatchLayout：含 step1/step2、LayoutManager 布局、被要求重建/重绑的 item；不含通知之前的数据准备和 diff 计算 |
| `RV PartialInvalidate` | `RecyclerView.java:354` 定义；`2218` 发射。仅在 pending 更新全部是 `UPDATE` 时进入；随后 `preProcess()`，只有 `hasUpdatedView()` 为真才 `dispatchLayout()`，否则 `consumePostponedUpdates()` 直接结束（`2222-2228`） | 同上 | 内容型局部通知通常走这里；不可见项变更可能完全不布局 |
| `RV onCreateViewHolder type=0x%X` | `RecyclerView.java:7947-7962`，`createViewHolder()` 内，`TraceCompat.isEnabled()` 时才发，`finally` 结束；包裹 app 的 `onCreateViewHolder()`（其中常含 `inflate`） | 同上 | 是：包含 ViewHolder 创建和其中的 inflate |
| `RV onBindViewHolder type=0x%X` | `RecyclerView.java:7981-8025`；仅 `rootBind = holder.mBindingAdapter == null` 时开段（`7991-7996` 注释：避免重复段），在 `onBindViewHolder(holder, position, holder.getUnmodifiedPayloads())` 前开始、`clearPayload()` 后结束 | 同上 | 是：app 的完整绑定（含 payload 分支） |
| `RV CreateView` | `RecyclerView.java:375` 只有常量定义，同一文件内无使用点；本 commit 不能把该名称当发射点 | — | 只作名称兼容，不作证据 |

配套的共享点位分类（本仓库）：
`native/aosp_markers.h:32` 把 `RV onBindViewHolder`/`RV OnBindView` 归为 `Phase::rv_bind`，
`33` 把 `RV onCreateViewHolder`/`RV CreateView` 归为 `Phase::rv_create`，`34` 把
`inflate`/`LayoutInflater#inflate` 归为 `Phase::inflate`。

### 数据发布/观察者 → 更新消费 → 布局/复用 → create/bind

1. `Adapter.notifyDataSetChanged()`（`RecyclerView.java:8262-8264`）→ `mObservable.notifyChanged()`
   → `RecyclerViewDataObserver.onChanged()`（`6228-6236`）：置 `mState.mStructureChanged = true`；
   `processDataSetCompletelyChanged(true)`（`5379-5383`）置 `mDataSetHasChangedAfterLayout = true`
   并 `markKnownViewsInvalid()`（`5389-5399`：给所有已附加 holder 加 `FLAG_UPDATE|FLAG_INVALID`，
   并标记 recycler 缓存视图失效）；无 pending 更新时 `requestLayout()`。
2. `notifyItemRangeChanged(start,count)`（`8321-8323`，带 payload 为 `8350-8353`）、
   `notifyItemRangeInserted/Removed`、`notifyItemMoved` 分别落到观察者
   `onItemRangeChanged/…`（`6239-6268`），由 `AdapterHelper.onItemRange*` 入队，返回真时
   `triggerUpdateProcessor()`（`6270-6277`：fixedSize 且已附加则 `postOnAnimation`，否则
   `mAdapterUpdateDuringMeasure = true` + `requestLayout()`）。每条回调先
   `assertNotInLayoutOrScroll()`，在 layout/scroll 内通知会直接抛异常。
3. 消费：`processAdapterUpdatesAndSetAnimationFlags()`（`4457-4486`）——若
   `mDataSetHasChangedAfterLayout` 则 `mAdapterHelper.reset()` **丢弃全部 pending 局部更新**，
   并在 `mDispatchItemsChangedEvent` 为真时调用 `mLayout.onItemsChanged(this)`；随后按
   `predictiveItemAnimationsEnabled()` 选择 `preProcess()` 或 `consumeUpdatesInOnePass()`
   （`4470-4472`），`dispatchLayoutStep2()` 也会 `consumeUpdatesInOnePass()`（`4806`）。
4. 布局/复用：`dispatchLayout()`（`4513-4559`）→ step1（预布局与动画信息）→ step2
   `mLayout.onLayoutChildren(mRecycler, mState)`（`4817`）→ LayoutManager 通过 recycler 要
   ViewHolder → `createViewHolder()`（`7947`）/`bindViewHolder()`（`7981`）→
   `onBindViewHolder(holder, position, holder.getUnmodifiedPayloads())`（`8016`）。

### 支撑方案的机制结论

- 全量失效是**支配性**通知：它设置 `mDataSetHasChangedAfterLayout`，在消费时 `reset()`
  掉所有局部通知并按全量重绑处理；因此“先发局部通知再 notifyDataSetChanged”不会叠加。
- 局部通知不设 `mDataSetHasChangedAfterLayout`，所以（a）不会调用 `mLayout.onItemsChanged()`，
  （b）允许预测动画（`4480-4485`：`mRunPredictiveAnimations` 要求
  `!mDataSetHasChangedAfterLayout`），（c）`UPDATE` 独占批次可能完全不触发布局。
  这正是“把全量通知换成局部通知”既减少重绑又改变动画/观察者行为的机制来源。
- 结构通知（`ADD/REMOVE/MOVE`）仍会走 `FullInvalidate` 分支（`2233-2237`），所以
  Trace 上出现 `RV FullInvalidate` 既可能是业务全量刷新，也可能是结构通知或首次布局；
  点位本身不能区分。区分依赖合同里的 `notification_semantics`/`observer_semantics` 等
  外部语义，而不是点位名。
- payload：带 payload 的 `notifyItemRangeChanged` 只在该项已由同一个 holder 表示并原位重绑
  时把 payload 传给 `onBindViewHolder`，视图未附加时 payload 会被丢弃（`8291-8298`）；
  null payload 会清除该项已有 payload（`8294-8295`、`8339-8340`）。因此本方案**从不传
  payload**：`notifyItemRangeChanged(start,count)` 等价于 null payload 的完整重绑，与
  `notifyDataSetChanged` 的重绑语义一致，差异集中在动画与 `onItemsChanged`。
- 计量口径：`RV onBindViewHolder` 只在 `rootBind` 时发射（`7991-7996` 注释），嵌套 adapter
  重绑不重复计量；`RV onCreateViewHolder` 段包含其中的 `inflate`。方案把段内被测 Running
  区间做**并集**（`interval_union`）而不是求和，避免父子段与
  `frame_components`/`aosp_frame_context_components` 重复投影同一调用被重复计算。
- 线程：观察者回调、Trace 段和 `dispatchLayout` 都在调用 notify 的线程执行；`tid` 由既有
  原生准入提供，方案不自行选择“最像”的线程。

### DiffUtil / AsyncListDiffer / ListAdapter 的可复用语义

- `DiffUtil.java:44-50`：DiffUtil/ListAdapter/AsyncListDiffer 要求“使用期间列表及参与比较的
  属性不可变”；`78`：支持的最大列表为 2^26。
- `DiffUtil.java:836-845`：update 是**原子且顺序**语义——“the first update call affects every
  update call that comes after it (the same as RecyclerView)”。这就是本轮通知序列的模型：
  每条通知的坐标都相对前一条通知之后的状态。
- `DiffUtil.java:867-877`：从表尾向表头遍历、先移除后添加（“first remove then add”），
  分别对应 `onRemoved(posX,1)`（`904`）与 `onInserted(posX,1)`（`940`）。
- `DiffUtil.java:947-955`：内容变化在对应 diagonal 上以**最终位置**发 `onChanged(posX,1,payload)`；
  `890-893`、`932-936`：移动且内容变化的项先 `onMoved` 再 `onChanged`。
- `AdapterListUpdateCallback.java`（同 commit）：`onInserted→notifyItemRangeInserted`、
  `onRemoved→notifyItemRangeRemoved`、`onMoved→notifyItemMoved`、
  `onChanged→notifyItemRangeChanged(position,count,payload)`——即 DiffUtil 最终产出的通知词表
  与本方案生成的词表相同。
- `AsyncListDiffer.java`（同 commit）：`mMaxScheduledGeneration` 每次 `submitList` 自增，后台
  diff 完成回到主线程时只有 `mMaxScheduledGeneration == runGeneration` 才提交，过期结果被
  丢弃；`latchList()` 先换 `mList`/`mReadOnlyList` 再 `dispatchUpdatesTo(...)`（“notify last,
  after list is updated”）；null 新表走 `onRemoved(0,count)`，空表首次提交走
  `onInserted(0,size)`（不做 diff）；默认 callback 是 `AdapterListUpdateCallback(adapter)`。
- `ListAdapter`：`DiffUtil.java:37-38` 与 `AsyncListDiffer` 类注释说明它是同一机制的薄包装；
  本轮未单独逐行读取其源码，因此不作为本方案证据，只列为剩余项。

由此得到两个可执行的边界，本模块严格执行：

1. **发布顺序**：数据先写入、通知紧随其后，只在主线程当前代次发布；方案只替换那条通知语句，
   不改动前置的数据赋值，因此保持原顺序。
2. **过期提交**：Trace 与快照都不携带提交代次，C++ 无法自行判定“这次 diff 是否已过期”；
   只能由合同的 `publication`/`generation` 语义声明，代码变换里保留代次校验要求
   （activation 文本）。没有这两个字段就保持一级。

## 一级机制能解释什么、不能解释什么

能解释：

- `android_rv_bind` / `android_rv_create`：RV 绑定与创建/膨胀占用关键帧。规则定义见
  `native/unit_supplementary_explanations.cpp:355-362`（`android_rv_bind` 5ms 门槛、
  `android_rv_create` 5ms 门槛，platform=android，`render=false`）；RV 相位行由
  `aosp_markers.h` 的分类补充进候选（`unit_supplementary_explanations.cpp:544-561`），
  且这些行必须给出实测 Running 并集才成立（`576-584`；`558-559` 标记
  `inflate`/`RV on*`/`Recomposer:` 为 measured）。
- `inflate` 的两面：`android_rv_create` 的相位集合包含 `Phase::inflate`（`551`），所以整页
  inflate 可以进入一级 create 类解释；但列表二级只统计 `RV FullInvalidate` 段内的
  `RV onBindViewHolder`/`RV onCreateViewHolder` Running，独立 `inflate` 行不计入，
  RS1 已用反例固定该边界（`tests/test_native_resource_solutions.py:252-255`）。
- 同一 Adapter、主线程、完整绑定输入的事实链：只要合同四语义成立，一级的
  `RV FullInvalidate` 与二级的“本次通知就是这个全量失效的来源”可以一致解释。

不能解释（本轮不越过）：

- 点位本身没有 Adapter 身份、新旧数据、绑定内容、观察者副作用和代次；`notifyDataSetChanged`
  与 `notifyItemRange*`（尤其结构通知）都能产生 `RV FullInvalidate` 段。
- 首次布局和业务全量刷新在 Trace 上同样进入 `2203` 分支；只能靠
  `notification_semantics` 等审查语义区分，不能从点位名推断。
- 渲染线程侧：RV 规则与相位补充只从 `own` 切片（线程等于 finding 的线程）取行
  （`530`、`535`、`544-546`），渲染线程行不形成类型化列表机制；RS1 的联合 RT 用例记录
  只得到泛化 `function_load`。**该缺口的确切修复切点本轮未逐行确认**，已写入
  handoff-1.md，不在本模块用合同“补出”一级结论。
- Compose/Lazy 列表体系、观察者自动语义提取、payload 内容映射均未覆盖。

## 二级方案（本模块）

### 版本策略

`/1` 保留 RS1 行为逐字节不变：相同数量、唯一身份、相同顺序、恰好**一个**连续内容变化区间，
失败理由与顺序保持原样（`list_structure_or_snapshot_limit` →
`list_identity_order_or_bind_inputs_invalid` → `list_no_single_partial_change_range` →
`list_change_expression_unsupported`），输出
`adapter.notifyItemRangeChanged(start, count)` 与 `changed_range`。

`/2`（`list-update-contract/2`）是显式新版本，只在旧字段之外增加两个必填语义，其余字段
沿用 `/1` 名称和含义：

- `bind_semantics=full_rebind_from_snapshot_bind_inputs`：被通知位置必须走完整绑定；
  不依赖 payload 快路径（payload 可能被丢弃/合并），因此方案不传 payload。
- `identity_semantics=stable_unique_item_identity_across_generations`：`id` 指向跨两个快照
  的同一 item，而不是列表位置；结构差量因此可解释。

### 差量计算与通知顺序

输入是两个身份键控快照（每个最多 4096 项，`id` 非空且在各自快照内唯一，`bind_sha256`
为 64 位小写十六进制）。输出按 RecyclerView 的**顺序原子**语义排列（依据上节 DiffUtil
`836-845`、`867-877`）：

1. 移除：旧快照中不在新快照的连续段，从高到低依次发 `notifyItemRangeRemoved`，使每个
   start 仍能索引当前列表。
2. 插入：新快照中不在旧快照的连续段，从低到高依次发 `notifyItemRangeInserted`，插入后
   该位置即为最终位置。
3. 移动：把“公共项按旧相对顺序 + 新项按最终位置”构成的当前序列，用逐项旋转（选择排序）
   变成新顺序，每次发一次单点 `notifyItemMoved(from,to)`；只发单点移动，因为一次通知移动
   多项没有通用等价语义。
4. 内容：在最终位置上，`id` 相同但 `bind_sha256` 不同的连续段发
   `notifyItemRangeChanged(start,count)`（无 payload）。

拒绝（保持一级，`ready=false` + 具体 reason）：

| reason | 触发条件 |
| --- | --- |
| `list_snapshot_empty` | 任一快照为空（清空/首次填充不是局部更新） |
| `list_structure_or_snapshot_limit` | 任一快照超过 4096 项 |
| `list_identity_not_unique` | 同一快照内 `id` 重复（身份不能区分 item） |
| `list_snapshot_identity_replaced` | 新旧无共同身份（整份换数据，全量通知才诚实） |
| `list_no_change_detected` | 身份、顺序、内容都未变 |
| `list_change_covers_all_items` | 无结构变化且所有位置内容都变（不省重绑，只改动画） |
| `list_change_program_too_large` | 生成语句超过 512 条（应改用 DiffUtil/AsyncListDiffer） |
| `list_identity_order_or_bind_inputs_invalid` | `id`/`bind_sha256` 非法或顺序自相矛盾 |
| `list_bind_or_identity_semantics_unknown` | `/2` 的两个新语义缺失或非接受值 |
| `list_identity_effects_or_generation_unknown` | `/1` 原四语义、`adapter_identity`、`generation` 不成立 |

一级门槛不变：仍要求已准入机制的 `RV FullInvalidate` 完整同步调用（同 tid、name、start、end，
`running>0`），段内 RV bind/create Running **并集** ≥ 作用域 10%（
`conclusion_impact_threshold`）。

`change` 额外字段（仅 `/2`）：`changed_ranges`、`removed_ranges`、`inserted_ranges`、
`moves`、`operations{removed,inserted,moved,changed,statements}`、`total_old`、`total_new`、
`payload=none_full_rebind_of_notified_positions`、两个语义回显、`adapter_identity`、
`generation`。`/1` 的 `changed_range` 字段与名称不变。

### 正确性条件与反例

成立的前提（缺一即不晋升）：同 Adapter、主线程当前代次发布、两个快照的绑定相关属性完整
纳入 hash、`notifyDataSetChanged` 与 range change 的观察者副作用可等价、身份跨代次稳定、
被通知位置必须完整重绑、FullInvalidate 内确有 RV 绑定工作。

反例（测试固定）：首次布局、全量内容变化、零变化、身份重复、整份换表、payload 依赖、
按位置的身份语义、过期代次、绑定工作不在失效段内（含 inflate 替代 RV 点位）、碎片并集
不足 10%、语句超预算、取消。

## 未完成与未知

- 一级 RT 类型化准入（`android_rv_bind/create` on RenderThread）未实现，未在本模块绕开；
  具体切点与所需证据见 handoff-1.md。
- “旧列表在 diff 期间被修改”与“过期提交”只由外部语义声明，不是 Trace 事实；没有新的
  运行时证据可以用来独立验证。
- `ListAdapter` 源码本轮未逐行读取；`AsyncListDiffer` 只按符号/注释语义引用。
- 没有真实设备上的正向收益验证，也没有 4000 份吞吐验证；`device_source_location_verified=false`
  保持为假。
- 生产接线、集中构建与集中验收由集成负责人完成，本文不宣称端到端完成。
