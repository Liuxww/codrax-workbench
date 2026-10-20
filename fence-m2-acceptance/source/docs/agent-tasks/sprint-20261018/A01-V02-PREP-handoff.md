# A01-V02-PREP 交接：索引峰值专项私有候选

任务书：`docs/agent-tasks/implementation-v2/external-dispatch/V02-PREP.md`（父任务 V02，
设计依据 D17）。本文件是本会话唯一公共写入；候选实现、补丁、测试与证据都在独占目录
`outputs/external-cooperation/V02-PREP/`。**本任务不完成 V02，不声称任何提速已发生。**

## 1. 边界与前置

- 只动 `native/unit_investigation.cpp::SourceQueryGeneration` 构造、其直接索引生命周期与
  该文件内的按需消费点；没有改 `load_sources`、`Store` 读写、`reduce_receipts`、业务根因、
  全局预算、解析白名单、公共 ABI、缓存版本或冻结输出。
- 未编译、未构建、未替换 DLL、未起服务、未跑真实 Trace。V01 的可比基线与细阶段计时仍为
  `null/not_recorded`，因此 USS/耗时/原生等价一律 `prepared_not_run`。
- 前像为**当前工作树**内容（该文件在本任务开始前已被其他 owner 修改，属脏工作树）：

  ```
  native/unit_investigation.cpp
  sha256 356c397e2d416001e8243b9c4c5e69808ddb68769624ea2b2f945814bd05dc4b
  3291 行；本任务没有写入该文件
  ```

## 2. 前像固定：函数、事实列所有权、消费者、异常与取消

### 2.1 函数前像

- `struct SourceQueryGeneration`（前像 201–315 行），构造 221–260 行。
- 构造做三件事：① 扫描 `cpu_frequencies` 求 `max_observed_cpu_frequency`；② 把
  `Store::state_threads()` 打包成 `(start,end,kind-1)` 三元组，调用一次
  `perfsage_state_source_update` 注册 owned `StateAxes`；③ 由该 state source 派生 Running
  source。**此外前像在构造时无条件构建 `IoSourceIndex`（前像 234 行）。**
- 直接索引生命周期：`io_index`（filemap/mm_filemap 索引，构造期建立、常驻到 query port
  销毁）、`io_access_index`（已有惰性，`io_access_context` 内建立）、`state_source` /
  `running_source`（owned handle）、`threads`（每线程函数查询索引，首次查询时建立）。

### 2.2 事实列所有权

- 调度事实归 `facts::Store`（`State{start,end,line,end_line,cpu,kind}`，48 B/行），
  `SourceQueryGeneration` 只借用，不持有。
- 注册后 `StateSource` 拥有派生列 `StateAxes`：每行 2 个 8 B 起止 + 1 个 8 B 前缀累计 =
  24 B/行，归 `state_source`，并以 `shared_ptr<const StateAxes>` 借给每线程 `Thread`。
- filemap 事实归 `Store` 的紧凑族；`IoSourceIndex::EventRef` 只持有 `timestamp` 副本与
  `MetadataRow{compact,value,index}` 引用，**index 的寿命不得超过 Store**。
- 打包三元组是构造临时量（24 B/行），注册复制后即可释放；前像注释与
  `g00-design-map.md` 第 123 行都已明确它不是常驻副本。

### 2.3 查询消费者（前像，全文仅 3 处）

| 位置 | 消费者 | 何时真正用到 filemap |
| --- | --- | --- |
| 前像 1692 | `EvidencePacket`（主 scope 深度取证） | 仅当该 scope 有 `kind==5`（IO）区间 |
| 前像 2110 | `EvidencePacket`（阻塞子调查 packet） | 同上，按子调查的 `frame_states_ns` |
| 前像 2595 | `kernel_wait_context.io_requests` 投影 | 仅当 `io_scopes` 非空 |

`UnitQueryPort::execute` 从不使用 filemap 索引；`analysis_evidence.cpp::EvidencePacket`
在传入 `nullptr` 时会自建局部索引（该 fallback 保留不动）。

### 2.4 异常与取消语义（前像 → 候选）

- 构造：每 4096 行一次 `check_cancel`；非法调度行抛
  `runtime_error("invalid native scheduler facts for query generation")`；注册状态码非 0 抛
  `runtime_error("native scheduler query index registration failed: …")`。候选逐条保留。
- filemap：前像在**构造期**因坏 filemap 行抛
  `invalid_argument("invalid filemap event identity in IO query index")`，即使该 source
  根本不做 IO 取证也会整体失败。候选把该错误推迟到**首次真实需求**（见 4.5）。
- 索引构建：`std::make_unique` 成功后才赋值；抛异常时 `io_index` 保持 `nullptr`，不发布
  半初始化句柄，取消标志清除后下一次需求可重建。
- 取消：查询路径的取消检查全部保留；取消在索引构建中被 `IoSourceIndex` 的
  `check_cancelled` 观察，不新增吞掉取消的分支。

## 3. 热点确认与量化

前像构造期的两处"提前建立"：

1. **filemap 索引无条件构建**（前像 234 行）。每个 filemap 事件常驻
   `EventRef` = 8 B 时间戳 + 24 B `MetadataRow` = 32 B；`thread.rows.push_back` 几何增长，
   capacity 上界为 2×size（即最坏 64 B/事件），且索引常驻整个 query port 寿命。构建成本为
   每事件 2 次 `CompactRows` 字段查找（schema 的 `lower_bound` + cell 解码），外加每线程
   `std::map` 节点与乱序线程的 `stable_sort`。对"有大量 mm_filemap、但没有 IO 等待"的
   Trace（普通丢帧/启动分析常见），这是纯浪费。
2. **调度行打包**为 N 个 per-thread `vector`，峰值 24 B/行、分配次数 O(线程数)。该副本已
   是临时量，**本任务不把它算作收益**；真正消除它需要内核侧 ABI（见第 7 节提案）。

候选保留的"未确认热点"：`cpu_frequencies` 全扫求最大频率。它被每次查询结果字段
`max_observed_cpu_frequency` 消费，改为惰性只把工作从构造挪到首个查询，净收益为零，故不改。

## 4. 候选实现（共 7 hunk / +62 −18）

补丁：`outputs/external-cooperation/V02-PREP/patches/0001-unit-investigation-source-query-generation.patch`
（`git apply --check` 通过；后像 sha256 `7e2b1ddd38ba3eeb86de53f5903598930753c2efedd8663b23c44ea5d6b228b2`）。

1. `@@ -203`：`io_index` 成员加注"按需建立；nullptr = 尚未被需求，不等于缺失"。
2. `@@ -228` / `@@ -247`：构造改为先算精确总行数、一次 `reserve` 的单一 arena；逐线程仍按
   原顺序、原校验、原取消节奏填充；用累计偏移生成 `state_ptrs`；`lengths`/`state_tids`
   一次算好；注册后 `std::vector<I>().swap(packed)` 立即释放 arena，再派生 Running source。
   新增 total-rows 溢出检查（`max/3` 边界），不改变任何事实内容或顺序。
3. `SourceQueryGeneration::acquire_io_index()`：在 `mutex` 内 `if(!io_index) make_unique`，
   只发布完成品；存储缺失时返回 `nullptr`。
4. `UnitQueryPort::io_index` 由 const 直读改为调用 `acquire_io_index()`；自由函数
   `io_source_index` 相应改为非 const `dynamic_cast`（同文件、非 ABI）。
5. `@@ -1687`：主 scope 的 `EvidencePacket` 只在 `measured->states_ns[4] > 0` 时才取索引，
   否则传 `nullptr`（该 packet 本来就不会查 filemap）。
6. `@@ -2104`：阻塞子调查 packet 只在 `facts.frame_states_ns[4] > 0` 时取索引，规则相同。
7. 投影 `io_requests`（前像 2595）本就在 `io_scopes` 非空时才取索引，未改。

## 5. 不变量与有意变化

保持：事实完整性（不丢行、不合并行）、半开区间、查询顺序、单次扫描、索引只建一次、每源
一把锁、取消传播、`state_positions` 语义、Running 轴借用寿命、输出字段与根因统计、预算与
缓存身份、无新增查询、无新增导出符号（`PERFSAGE_KERNEL` 计数相同）、无 include 变化。

有意变化（需总控确认接受）：**坏 filemap 行的报错时机**由"整个 unit 构造期"推迟到"首次
真实 IO 需求"。不做 IO 取证的 unit 不再被无关的 filemap 损坏整体拖失败；真正需要该证据的
unit 仍在同一异常类型上失败，不会把损坏当正常或零值。若总控认为必须保持"构造即失败"，
可只在 `acquire_io_index` 前加一次 eager 校验调用——但那会抵消本候选的收益。

## 6. 检查命令与结果（本会话实际执行，均为无构建检查）

```powershell
# 前像 SHA 与行数
Get-FileHash native/unit_investigation.cpp -Algorithm SHA256
# 356C397E...DC4B（= 记录值）

# 补丁可应用到前像
git apply --check --whitespace=error-all outputs/external-cooperation/V02-PREP/patches/0001-unit-investigation-source-query-generation.patch
# exit 0

# 补丁 round-trip：前像 + 补丁 == 后像（临时目录，已删除）
git apply --directory=.v02-verify <patch>   # 后像 SHA 与 staged 完全一致

# 无构建 Python 层（镜像唯一性、补丁可重建、越界修改反例、交付声明）
runtime/venv/Scripts/python.exe -m pytest outputs/external-cooperation/V02-PREP/staged/tests/test_index_generation_v02_external.py -q -p no:cacheprovider --basetemp <root 下新目录>
```

结果（全部实际执行，均为无构建检查）：

- 前像/后像 SHA 核对：`356c397e…05dc4b` / `7e2b1ddd…b228b2`。
- `git apply --check`：exit 0；round-trip 应用后 SHA 与 staged 完全一致（`roundtrip_equal=True`）。
- Python 无构建层：**3 passed / 1 skipped**（skip 的就是原生候选编译执行），覆盖"镜像 = 前像 +
  补丁"、越界修改/补丁漂移两个反例、交付状态声明；`finalize_delivery.py --check` 对 12 个
  文件复核 SHA 通过。
- 输出：`outputs/external-cooperation/V02-PREP/logs/no_build_checks.log`、
  `logs/patch_roundtrip.log`；`delivery.json` 的 `verification.status` 同步（`passed` 只覆盖
  上述无构建项）。

**C++ 编译、原生行为执行、USS/耗时、真实 Trace 等价一律未做**，在 `delivery.json` 中为
`prepared_not_run`。

## 7. 公共头/注册提案（未应用）

`outputs/external-cooperation/V02-PREP/proposed/public-header-state-registration.md`：
在途 `StateSource` 的 begin/append/finish 三个入口，逐线程立即复制进 owned axes，`finish`
为唯一发布点，失败/取消不发布半成品。只有该提案落地后，"24 B/行构造临时副本"才会真正
消失；本候选没有、也不应声称拿到这份收益。

## 8. 成本、复杂度与测量命令（未执行）

| 项 | 前像 | 候选 |
| --- | --- | --- |
| 构造临时打包峰值 | 24 B/行（N 个 vector） | 24 B/行（1 个 arena，等价） |
| 构造期分配次数 | O(线程数) + 4 | 5（arena + 4 个小数组） |
| 常驻 StateAxes | 24 B/行 | 24 B/行（不变） |
| filemap 索引 | 每源无条件建立，32 B/事件（capacity ≤2×）常驻 | 首次真实 IO 需求才建立，其余为 0 |
| 行级复杂度 | O(行 + 线程) | O(行 + 线程) |
| 每事件跳过工作 | — | 2 次字段查找 + 线程索引/排序 |

同输入前后对照（待领航安排，本任务不执行）：

```powershell
# 1) 显式候选库，冷/事实/检查点/整结果分开；重复保留，不取最优
runtime/venv/Scripts/python.exe scripts/workbench_benchmark.py --mode native --source `
  --native-library <explicit candidate dll> --workspace <fresh dir> --output <json> `
  --sizes 2,7 --trace-files 2 --repeats 2 --timeout-seconds 120

# 2) 索引局部成本：需要 A01 的 native-unit-timings/1 与 filemap 密集 fixture
#    （均未实现）；同一 fixture 分别跑“无 IO scope / 有 IO scope”，读 query_runtime_setup
#    与 filemap 索引阶段
```

判定口径：同构建/数据/配置；USS 必须来自 `perfsage.process_resources.sample_tree` 采样完整性，
未知保持 `null`，不得用 RSS 或 0 替代；整报告复用不算解析提速；单次或小样本不外推 4000 份。

原生等价命令（**本任务不执行**，源码稳定后由领航/独立复跑者执行）：

```powershell
$env:PERFSAGE_V02_PREP_NATIVE = '1'   # 只有显式置位才会编译并运行原生用例
runtime/venv/Scripts/python.exe -m pytest `
  outputs/external-cooperation/V02-PREP/staged/tests/test_index_generation_v02_external.py `
  -q -p no:cacheprovider --basetemp <workspace 下新建目录>
```

- 预期：用 `native/*.cpp` 的 68 个生产 TU + staged `unit_investigation.cpp` + 新测试 TU 以
  `-std=c++17 -O1 -Wall -Wextra -Werror -UNDEBUG` 编译（并行 8），运行输出
  `v02_index_generation ok`，`failures=0`；clang++/g++ 皆可，MSVC 不在本用例支持范围。
- 失败反例：镜像出现 marker 之外的改动或补丁与前像不符 → 无构建层直接失败；候选若在构造期
  读 filemap → A 组 `CHECK` 失败；若每次需求都重建索引 → B 组"追加坏行后仍成功"失败；若
  staging 丢线程/丢行 → C 组 `states_ns`/`unknown_ns` 与空线程断言失败。
- 局部成本：本机预计 1–3 分钟编译加秒级运行，只是工程测试成本，不代表业务耗时或 4000 份效果。

## 9. 交付清单

- `outputs/external-cooperation/V02-PREP/staged/native/unit_investigation.cpp`（完整镜像，可编译候选）
- `.../patches/0001-unit-investigation-source-query-generation.patch` + `SHA256.txt`
- `.../staged/tests/native_index_generation_v02_external.cpp`（建议落到 `tests/`，prepared_not_run）
- `.../staged/tests/test_index_generation_v02_external.py`（建议落到 `tests/`；无构建层已执行）
- `.../proposed/public-header-state-registration.md`（给内核 owner 的最小提案）
- `.../delivery.json`（逐文件 SHA、前像/后像、命令、结果、调用点、剩余项）
- `.../logs/`（无构建检查与 round-trip 输出）

## 10. 剩余项与停止声明

1. 独立编译、原生行为执行与真实 Trace 等价：`prepared_not_run`，由领航在稳定源码上安排。
2. 同输入 USS/耗时对照：`prepared_not_run`，等 V01 可比基线；静态少复制不等于已验证提速。
3. 阻塞子调查的按需消费点只能静态核对，合成用例覆盖不到，需要真实唤醒依赖 fixture。
4. 坏 filemap 报错时机变化需总控确认；不接受则回收该部分，其余候选独立成立。
5. 内核侧流式注册提案待铸核判断；未落地前不得宣称去掉 24 B/行临时副本。

本会话写入到此结束：不更新 ledger、不写生产源码/测试/构建/配置、不替换默认库、不自动开展
V02 其它职责，也不启动后续任务。
