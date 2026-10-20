# RS2 Agent 2 交接：原生 IO 访问事实、索引与相邻读取方案

2026-10-18。本文件是 Agent 2（IO）的交付与接入说明；接入、构建和集中验收由 Agent 4
执行。**没有完成生产接线与集中验收，因此本轮不能声称 RS2 IO 已完成。**

## 1. 状态摘要

| 项 | 状态 |
| --- | --- |
| 文本 ftrace 块请求精确解码（位置化 printk 布局） | 已实现，真实 ABI 用例通过 |
| SYS/HiTrace 块请求字段扩展（bytes/rwbs/comm/error/block_rq_error） | 已实现，真实二进制用例通过 |
| 新事实族 `block_requests`（请求区间+两端点+方向+错误+未知形态） | 已实现并持久化；`io_intervals` 语义完全不变 |
| 原生索引 `IoAccessIndex`（请求/在飞/官方文件访问 + 取消 + 截断） | 已实现并有原生行为测试；**尚无生产调用点** |
| 二级 `/1` 纯复用 | 行为保持不变（原测试全通过） |
| 二级 `/2` 相邻区间合并 | 已实现（含短读/错误回退的可执行验证） |
| “谁在等什么”事实接入 finding | **未做**（属 Agent 4 的 `unit_investigation.cpp`，见 §5） |
| 生产构建 / 集中回归 / 旧库对照 / 真实 Trace 正向验证 | **未做**（由 Agent 4 统一执行） |

## 2. 改动文件（只在本任务授权范围内）

开工基线同文件已备份在 `rs2-agent2-build/before/`（连同 `source-hashes.json`、
`git-status-before.txt`）。本轮修改：

| 文件 | 变更 | 本任务前 SHA256 | 本任务后 SHA256 |
| --- | --- | --- | --- |
| `native/fact_store.cpp` | 块请求解码 + `block_requests` + 加载校验 + 未完成端点诊断 | `4343007a37ae3cb02f6626bfe0e78d0f0037805a162579e39663a37842b4820c` | `443448faf20499919783b9afdd7f996e8074dbb1df1323a5b9168f41a2993fc1` |
| `native/analysis_evidence.h` | `IoAccessFact` / `IoAccessIndex` / 投影声明 | `daed202b2e63d05729aa0349070f9fb20413b960eaf9bdc7f9c2ef45fd49ef69` | `541c4f825882001455ba7dfdb35c9f7a022d8218fcec6430353c50b5079b5d1c` |
| `native/analysis_evidence.cpp` | 索引构建与三类查询（只新增符号，未改既有路径） | `5c6e6f3c85fa57280a54b72bd8f12a67b40b8f810c3d4b06be54375570d97d36` | `a5c4dec3412130a8807f7a64b540e6a052736bf1d2811033bb01f2bd446f1bd3` |
| `native/event_decode_registry.h` | 注册 `block_rq_error`；`event_registry_version` → `analysis-event-payloads/2` | `c56d66c6620d8fabf53015b9f69d4a456c5461188efee5029240531f2cc30bac` | `7ab589525a2d11b439fb3718212b8b32bba64ab9eb3adee46a6aeba1f2251e06` |
| `native/unit_io_solution.cpp` | `/2` 相邻合并 + `/1` 抽取共用判定（行为不变） | `b47a0cd4adab7a56e1608432e981d13ee8c9f17d3e6816283f8d0a81260f54bb` | `ff8d6d68d3ab98b4fe306345c831c3c7a0b30b5dde59c9338f636a98cc148170` |
| `tests/test_native_io_solution_rs2.py` | 新增（Python 真实 ABI 用例） | — | `971ccf6c03d5f7560086847e263cd74c63518665b5e9e4ef5a3ce7969dc65b8f` |
| `tests/test_native_io_solution_rs2_native.py` | 新增（编译并运行原生行为测试） | — | `d30ed0768860df396db28f21d1a73323bc2ce133d1be1a65ddef092341d67bbb` |
| `tests/native_io_solution_rs2_index.cpp` | 新增（索引/取消/持久化行为测试源码） | — | `2e2ed32d1911c32bb5be09c9f5c6f55937bd2b019ce9b36c8c13a58adda32026` |

未改：`native/fact_store.h`、`native/unit_io_solution.h`、`native/sys_decoder.cpp`（SYS 通道
已按 Trace 自带 format 传递字段，无需再改）、`src/**`、`build/**`、默认 DLL、
`docs/architecture-v1/**`、`docs/native-resource-solutions.md`。未提交真实 Trace。

## 3. 新事实：`Store::metadata["block_requests"]`

一行一个块层请求。**不是文件访问**：`dev` 是块设备，`offset_bytes/length_bytes` 是设备
扇区范围的精确换算，`device_role=block_device` 明确标注。

| 键 | 类型/取值 | 出现条件 |
| --- | --- | --- |
| `start_ns` | int64 ns | 总是（issue 时刻；孤儿完成时是完成时刻） |
| `issuer_tid` | int64 | 总是（发射线程，可能是 kworker，不一定在等待） |
| `dev` | `"major:minor"` | 总是；只做分隔符规范化，不解析为路径 |
| `sector`,`nr_sector` | int64 | 总是（块层 512B 扇区） |
| `offset_bytes`,`length_bytes` | int64 | 乘积在 signed 64 位内；否则缺失并记质量项 |
| `bytes` | int64 | 生产者打印了请求字节数（issue 才有） |
| `rwbs` | 字符串 | 生产者提供 |
| `direction` | 0 读 / 1 写 / 2 discard / 3 flush / 4 其他 / -1 未知 | 由 `rwbs` 投影；未识别字母→-1 |
| `cmd`,`comm` | 字符串 | 生产者打印且非空 |
| `error` | int64（signed errno） | 完成事件打印了状态 |
| `status` | `issued` / `complete` / `completion_ambiguous` / `complete_without_issue` | 总是 |
| `completion_observed` | bool | 总是 |
| `end_ns`,`complete_tid`,`complete_line` | int64 | 仅 `complete` |
| `source_line`,`event` | int64/字符串 | 总是（来源定位） |
| `range_unit` | `"512_byte_sector"` | 总是 |

未知语义：没有完成事件的请求保留 `status=issued`，`end_ns` 缺失且不进入“在飞/延迟”；
同一身份多个 issue 后收到完成时全部标 `completion_ambiguous` 并只记一次质量项；
没有 issue 的完成为 `complete_without_issue`（不合成起点）。`fence`/`startup`/普通帧
共用同一 Store 事实，不做每帧重扫。

**`io_intervals` 未改**：仍然只保存唯一配对的 issue/complete 区间、键与取值完全同前，
所以现有 IO 预算分摊、`resource_measurements`、冻结夹具口径都不变（见 §7 回归）。

## 4. 窄接口（`native/analysis_evidence.h`）

```cpp
enum IoAccessKind {io_access_block_request=0,io_access_file_operation=1,io_access_bio_sample=2};
struct IoAccessFact {
    int kind; I start_ns, end_ns(-1 未知); I issuer_tid, complete_tid(-1);
    std::string device; I sector, nr_sector, offset_bytes(-1), length_bytes(-1), request_bytes(-1), error;
    std::string rwbs; int direction; bool completion_observed, error_observed; I source_line;
    std::string file_path; I path_id, process_id, fd, operation, open_publication_row(-1);
    bool operation_succeeded, result_observed, descriptor_generation_known;
};
facts::Value io_access_fact_projection(const IoAccessFact&);
class IoAccessIndex {
public:
    struct Truncation {bool requests=false,file_accesses=false,in_flight=false;};
    explicit IoAccessIndex(const facts::Store&, const std::uint32_t* cancelled=nullptr);
    std::size_t size() const noexcept;
    const Truncation& truncation() const noexcept;
    std::vector<const IoAccessFact*> requests(I tid,I start,I end,
        const std::vector<std::pair<I,I>>& scopes,std::size_t limit,const std::uint32_t* cancelled=nullptr) const;
    std::vector<const IoAccessFact*> in_flight(I start,I end,std::size_t limit,
        const std::uint32_t* cancelled=nullptr) const;
    std::vector<const IoAccessFact*> file_accesses(I tid,I start,I end,
        const std::vector<std::pair<I,I>>& scopes,std::size_t limit,const std::uint32_t* cancelled=nullptr) const;
};
```

语义约定：

- `requests`：`issuer_tid==tid` 或 `complete_tid==tid`，且与半开 scopes 相交；无 scopes 时
  用 `[start,end)`。结果按 `(start_ns,end_ns,source_line)` 稳定排序。
- `in_flight`：只返回**双端点已观测**且 `[issue,complete)` 与窗口相交的请求（“谁在这段
  时间在等设备”）；无完成端点的请求不进入。
- `file_accesses`：官方导出的 `file_system_sample`/`bio_latency_sample`；**没有**
  offset/length/result（`result_observed=false`），`open_publication_row` 是“哪一行 open
  发布了这个 fd 路径”，相等即同一已观测打开描述代次；内容代次不由 trace 推断。
- 非法窗口/非有序重叠 scopes 抛 `std::invalid_argument`；取消抛
  `std::runtime_error("native analysis cancelled")`；超 `limit` 截断并置 `truncation()`，
  不静默返回部分结果冒称完整。
- 索引在构造时一次建成，查询不重扫 Trace；返回指针在索引存活期内有效。

## 5. 需要 Agent 4 接线（精确位置）

1. **索引实例化**：`native/unit_investigation.cpp` 的 `SourceQueryGeneration`
   （成员 `io_index` 在其构造函数里 `std::make_unique<...IoSourceIndex>`）加
   `std::unique_ptr<perfsage::analysis::IoAccessIndex> io_access_index;`，建议**懒初始化**
   （首次需要 IO 事实时构造），避免无 IO 的帧付构建成本；构造需传
   `control->cancelled`。同文件 `UnitQueryPort::io_index(index)`（约 365–367 行）旁加
   `io_access_index(index)` 访问器，并复制 `io_source_index(query, source_index)`（约
   382 行）的窄转发函数。
2. **finding 字段**：同文件 `projected.finding["kernel_wait_context"]`（约 2503–2519 行，
   现在只有 `io_requests`）追加**两个新键**，不修改 `io_requests`：
   ```cpp
   Array blocks, accesses;
   const auto* access=io_access_index(query,scope.source_index);
   if(access) {
       for(const auto* fact:access->requests(scope.tid,scope.start_ns,scope.end_ns,io_scopes,256,control.cancelled))
           blocks.push(perfsage::analysis::io_access_fact_projection(*fact));
       for(const auto* fact:access->file_accesses(scope.tid,scope.start_ns,scope.end_ns,io_scopes,256,control.cancelled))
           accesses.push(perfsage::analysis::io_access_fact_projection(*fact));
   }
   projected.finding["kernel_wait_context"]["block_requests"]=std::move(blocks);
   projected.finding["kernel_wait_context"]["file_accesses"]=std::move(accesses);
   ```
   `io_scopes` 已在该处按 D-IO 片段算出，直接复用，不新增窗口或预算。`limit` 建议 256
   （与本项目其它每次查询上限一致），命中截断时由 `truncation()` 决定是否附诊断字段。
3. **事实族覆盖**：`native/unit_sources.cpp`
   - `family_rows`（约 424–462 行）加 `else if(family=="block_requests")` 走
     `metadata_family("block_requests")` 数组计数；
   - `fact_family_coverage` 的 `std::array<const char*,19>`（约 464–468 行）加
     `"block_requests"` 并把长度改为 20；
   - `set_failure` 的 coverage 列表（约 414–418 行）与 1103、1733、1795 行附近的同一族
     列表同步加 `block_requests`（旧 Store 缺该键时按 `unavailable`，
     **不能**当作 0 个请求）。
   这是新增可见族，会使 coverage 输出多一项（追加，不改旧项/顺序）。
4. **投影表**（可选，由 Agent 4 决定）：`native/unit_source_projection.cpp` 的
   `{"block_io_intervals","io_intervals"}` 附近、`native/unit_source_probe.cpp` 的
   `{"typed_block_io_pairs","io_intervals"}` 附近如需暴露新族，按同样窄映射追加。
5. **`unit_io_solution.cpp` 读取面**：本模块今天只读合同，不查事实（符合“专项不取得新
   查询”）。若集成希望用原生事实做印证，可用字段就是
   `kernel_wait_context.block_requests[*].{dev,offset_bytes,length_bytes,direction,
   completion_observed,complete_tid}`；**不要**把块 `dev` 当作文件 `dev`（见 research-2.md
   §3.4），也不要把 `length_bytes` 当 pread 的返回字节。

## 6. 版本、持久化、缓存与预算

- 持久化：`block_requests` 是 `metadata` 里的通用数组族，**不需要**改 `kFactStoreV4Magic`
  或行布局；族由 `Builder` 构造时初始化为空数组（与 `io_intervals` 相同，解码入口也会
  补建），旧 Store 打开时该键缺失→未知（`get_if<Array>` 空），新 Store 可被旧库读取
  （旧库忽略未知 metadata 键）。加载校验新增：`status` 枚举、`start_ns/issuer_tid/
  sector/nr_sector/source_line` 非负、`complete` 必须有 `end_ns>=start_ns` 与
  `complete_tid>=0`、`offset_bytes/length_bytes/bytes` 若存在必须是非负 int。
- **建议 Agent 4 升级的身份**（本轮未改 `src/perfsage/trace_versions.py`，属共享输入）：
  - `TRACE_FACT_VERSION` `trace-facts/20-native-sys-filemap` → 建议
    `trace-facts/21-precise-block-requests`：旧缓存没有该族，若沿用旧身份会把“未解析”
    当成“无请求”。
  - `TRACE_PARSER_VERSION` 建议同步升级（文本位置化解码是本轮新增的解析能力）。
  - 官方 SQLite 导出缓存身份不需要动（未改官方导出读取）。
  - `event_registry_version` 已改为 `analysis-event-payloads/2`（只进 `decode_statistics`
    诊断，不影响事实/缓存身份）。
- 预算：索引构建 O(块请求数 + 官方 IO 行数)，每 4096 行检查取消；查询
  O(log n + k)、`limit` 硬上限；不新增 Trace 读取、不复制整份事实、不改变任何查询
  预算或事实身份。
- 释放/异常：索引只持有值（`std::vector<IoAccessFact>`），不持 Trace 缓冲；构造/查询
  抛异常时不返回半初始化对象（构造函数抛异常则对象不存在）；`Store` 必须晚于索引
  销毁（与 `IoSourceIndex` 相同的借用约定）。

## 7. 测试与验证记录（本机，2026-10-18）

验证用库：`rs2-agent2-build/perfsage-io-rs2.dll`（同一源码清单/编译参数
`-std=c++17 -O3 -Wall -Wextra -Werror`，对象缓存复用 67 项，最终库 SHA256
`f4a0c2695f50de737d7e7717fd3fcb5a5badf870b8551a973583baf134259ece`，构建收据见
`rs2-agent2-build/perfsage-io-rs2.dll.build.json`）。未替换默认 DLL、未部署。

| 运行 | 命令要点 | 结果 |
| --- | --- | --- |
| 新 IO 事实/方案 | `pytest tests/test_native_io_solution_rs2.py` | **32 passed**（文本位置化解码、SYS 二进制、整数范围、ns 精度、缺端点/歧义/孤儿完成、同名不同设备、页缓存不得冒充读、dev/ino 无映射仍保留一级、持久化往返/损坏、`/1` 不变、`/2` 正例与 10 类反例、三种帧类型共用、RT 责任线程保留、生成代码编译执行短读/错误回退） |
| 新索引行为（原生） | `pytest tests/test_native_io_solution_rs2_native.py`（编译 `tests/native_io_solution_rs2_index.cpp` + 7 个生产 TU 后运行） | **1 passed**（9 组断言：区间类型、发起/完成区分、在飞、歧义不进入在飞、SYS 负 errno、溢出、官方文件访问代次、排序/截断/非法范围、构造与查询取消、save/load 往返与损坏拒绝、取消保存） |
| 既有资源方案 | `pytest tests/test_native_resource_solutions.py` | **全部通过**（含 `/1` io_access 三帧类型、`page-cache 不能冒充 pread`、生成代码编译执行） |
| 冻结资源测量/事实覆盖/投影 | `pytest tests/test_native_parallel_2_resource_fixture.py tests/test_sys_event_whitelist.py tests/test_native_source_projection.py tests/test_fact_record_store.py` | 全部通过 |
| 来源/范围与窗口一致性 | `pytest tests/test_native_parallel_1_sources_scopes.py tests/test_native_session_evidence.py` | 全部通过 |
| 方案证据 | `pytest tests/test_native_optimization_evidence.py` | **35 passed** |
| 与 IO 无关的既有失败（**非本任务**，供 Agent 4 判断） | `tests/test_vnext_io_conversion.py`(3)、`tests/test_vnext_engine.py`(6)、`tests/test_native_window_oracle_parity.py`(1) | 均因本机 `jinja2` 无 `pass_eval_context`（报告渲染阶段）失败；用默认库同样失败，与本轮改动无关 |
| 同上 | `tests/test_native_unit_orchestration.py`(13)、`tests/test_native_population_oracle_parity.py`(8) | 前者 `perfsage.vnext.native_execution` 缺 `_sources_identity`（并行 Python 改造未完成）；后者为分组/知识投影断言（`unit_optimization_knowledge/advisor` 并行改动）；均不涉及 IO 事实，未据其调整任何预期 |
| 合并复核（上述与本任务相关的 10 个文件） | 同一库、同一命令一次运行 | **165 passed / 0 failed**（122.7 秒，含原生编译用例） |

本机环境问题（不属于代码缺陷，集中验收时需同样处理或修复）：

1. `python -m pytest` 在**新**测试模块上会卡死：`tests/__pycache__` 属另一账户，pytest
   写断言缓存 .pyc 被拒绝。加 `PYTHONDONTWRITEBYTECODE=1` 即可正常（本表所有运行都带
   该变量）。既有模块因 .pyc 已存在不受影响。
2. `tests/`、`build/`、`outputs/`、`docs/agent-tasks/**` 对本进程不可写（属主是其它账户），
   所以验证构建输出到了 `rs2-agent2-build/`（新建于仓库根，可写）。`build/` 不可写意味着
   本机无法执行默认输出路径的生产构建；集中构建需在可用账户或修复目录权限后进行。
3. `psutil` 是 5.7 扩展 + 7.2 包装的混装（`psutil_windows` 无 `heap_info`），任何
   `openharmony_sys` 来源都会在 `_request` 中失败。本轮按 RS1 记录的做法，从本机 pip
   缓存 wheel 装到 `rs2-agent2-build/psutil-local` 并置于 `PYTHONPATH` 首位（未改全局
   安装、未改配置）。
4. `jinja2` 版本过旧导致报告渲染类测试失败（同上表）。

## 8. 未完成 / 明确不在本轮范围内

- **生产接线未做**：§5 的 1–3 属于 Agent 4 文件；接线前 `IoAccessIndex` 只有测试调用，
  不能算“已在生产原生调用链生效”。
- **集中验收未做**：生产构建、真实 ABI 回归、旧库逐字段对照、真实 Trace、成本测量、
  UML/契约同步、报告重放均未执行；`docs/agent-tasks/resource-solutions-rs2/
  integration-results.md` 仍应由 Agent 4 填写。
- **采集能力未验**：本机没有确认带 `block_rq_*` 的真实 Trace；`block_rq_error` 只在
  合成二进制里验证。`block_bio_*`、`mm_filemap_delete_from_page_cache`、
  `ext4/f2fs sync_file_*`、syscall `pread64` 点位都**未接入**（research-2.md §5 给了最小
  采集要求）。
- **方案边界**：`/2` 只在“同一不可变文件打开代次 + 顺序相接 + 各自完整成功 + 独立目标
  缓冲 + 审查过的临时缓冲分配”下成立；短读/错误回退到两次原调用；不删 fsync、不改
  持久化，`estimated_gain_ns` 仍为空，节省上限只是第二次读取的实测 IO。跨帧复用、
  预读、任意文件合并、可变数据都没有做。
- `IoAccessIndex::file_accesses` 的 Python 端到端用例需要完整官方导出夹具（Agent 4 的
  输入接入），本轮只由原生行为测试覆盖。
- 遗留：`docs/agent-tasks/resource-solutions-rs2/probe-write.txt` 是我为验证目录写权限
  创建的 3 字节探针文件，本进程无删除权限，请 Agent 4 或用户删除。
- `rs2-agent2-build/`（基线与验证构建、对象缓存、psutil 本地安装）不属于产品目录，
  是否保留由 Agent 4 决定；`acl-repair-20261018/` 是本次权限诊断的报告目录。
