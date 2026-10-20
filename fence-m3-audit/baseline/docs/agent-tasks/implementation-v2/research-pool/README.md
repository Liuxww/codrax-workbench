# R00：冻结并发研究包与来源索引

2026-10-18，知库 A17。合同 `research-pool-index/1`，数据修订 `research-pool/1`。
唯一机器源是 [research_pool_index.json](../../../../src/perfsage/knowledge/research_pool_index.json)；
本页是同一份数据的导航、来源目录与派发规则，不是第二个进度表（进度仍在
[原台账](../sprint-20261018/ledger.json)，由领航更新）。

本目录只冻结"研究要什么"，不代表任何专题已经研究完成；研究产物在
`research-deliveries/`，独立审查在 `research-reviews/`。

## 前置与身份

前置 [G00](../sprint-20261018/g00-design-map.md)、[K01](../sprint-20261018/A17-handoff.md#k01)。
专题的问题/缺口/既有结论一律引用 K01 覆盖矩阵（`knowledge-coverage/1`），R00 只补
固定来源、来源缺口、读写边界与审查人。矩阵摘要已冻结在索引 `frozen_at.k01_matrix_sha256`；
矩阵变化时加载器会报 `frozen K01 matrix digest changed`，需要重新冻结本索引。

代码入口：`src/perfsage/knowledge/research_pool.py`

```python
from perfsage.knowledge import research_pool as pool
index = pool.load()
pool.validate()                       # 空列表表示与研究池/K01/来源目录一致
pool.dispatch_view(index, pool.k01.load(), 'RP26')   # 单个专题的完整冻结包
pool.subquestions(index, pool.k01.load(), 'RP26')    # 缺口→子问题（稳定 gap id）
pool.boundary_for(index, 'RP26')      # 读/写/禁止写入
pool.summary()                        # 计数，供交接与 CI 使用
```

## 每个专题拿到什么

`dispatch_view` 返回：

- `question`：该专题要回答的问题（不是综述题目）。
- `objectives`：丢帧/启动慢/操作响应慢中的哪几类（`jank`/`startup`/`interaction_latency`）。
- `sources`：来自下方来源目录的固定仓/commit/路径；`documents`：官方文档（不作版本证据）。
- `project_refs`：项目内必须先读的文档与实现（已有结论的出处）。
- `existing`：K01 里该专题已成立的机制/配方（`k01_refs`）与一句话结论；**已充分研究的不要重读全部源码**。
- `subquestions`：每个 K01 缺口一条子问题，含 `gap`（稳定 id）、`required_facts`、
  `disposition_expected`（`needs_context`/`no_observable_rule`/`rejected_claims`/`implemented`）、`next_task`。
  子题可继续拆，但新拆点必须回填 K01 缺口或在本专题产物里标 `new_gap`，不能只写在正文。
- `boundary`：读集合、写集合（只有自己的 `RPnn.md|json`）、禁止写入清单。
- `reviewer`：本组独立审查人（RG），`owner`：通过后的实现负责人（Axx）。
- `deliverable`：唯一产物路径。

## 固定来源目录（17）

| 来源 | 仓库 | 固定版本 | 类型 | 本地镜像 |
| --- | --- | --- | --- | --- |
| aosp-base | https://github.com/aosp-mirror/platform_frameworks_base.git | 99b01a65cc4c104933788b3143285ab6bae65827 | commit | outputs/public-code-baseline-20261015/aosp-base.git |
| aosp-native | https://android.googlesource.com/platform/frameworks/native | 2827a4a16b0340ecd07c2d5a6c89991799b362bb | commit | outputs/public-code-baseline-20261015/aosp-native.git |
| aosp-art | https://android.googlesource.com/platform/art | ed6c006bd06ae060bd9698fd2cb25c4865512ec3 | commit | outputs/public-code-baseline-20261015/aosp-art.git |
| aosp-bionic | 本地镜像（aosp.bionic） | lock-baseline baseline_id `552a2b4dc75ac630…` | baseline_inventory | outputs/lock-baseline-sources-20261016/aosp-bionic.git |
| aosp-kernel | 本地镜像（aosp.kernel） | lock-baseline baseline_id `552a2b4dc75ac630…` | baseline_inventory | outputs/lock-baseline-sources-20261016/aosp-kernel.git |
| linux-filemap | https://github.com/torvalds/linux | v6.6（tag） | tag | — |
| androidx-recyclerview | https://android.googlesource.com/platform/frameworks/support | edd8bafb328feda384a1048242a66d77f12b6699 | commit | — |
| oh-graphic | https://github.com/openharmony/graphic_graphic_2d.git | 0fa4396a14a9717472a45ca45f184338760f720a | commit | outputs/public-code-baseline-20261015/graphic.git |
| oh-graphic-surface | https://github.com/openharmony/graphic_graphic_surface.git | 173b05e1bd01657f1743e97bf24427a3855e7e15 | commit | — |
| oh-arkui | https://github.com/openharmony/arkui_ace_engine.git | 36e564869291f147d2675c1098dae483eca47ba5 | commit | outputs/public-code-baseline-20261015/arkui.git |
| oh-ffrt | https://github.com/openharmony/resourceschedule_ffrt.git | 8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b | commit | outputs/public-code-baseline-20261015/ffrt.git |
| oh-ipc | https://github.com/openharmony/communication_ipc.git | aa4cde3ae634c4ddb030fcfd39a9e964e33a684c | commit | outputs/public-code-baseline-20261015/ipc.git |
| oh-runtime | 本地镜像（oh.ark_runtime） | lock-baseline baseline_id `552a2b4dc75ac630…` | baseline_inventory | outputs/lock-baseline-sources-20261016/oh-runtime.git |
| oh-musl | 本地镜像（oh.musl） | lock-baseline baseline_id `552a2b4dc75ac630…` | baseline_inventory | outputs/lock-baseline-sources-20261016/oh-musl.git |
| oh-kernel | 本地镜像（oh.kernel） | lock-baseline baseline_id `552a2b4dc75ac630…` | baseline_inventory | outputs/lock-baseline-sources-20261016/oh-kernel.git |
| oh-hitrace | 本地镜像（Trace 生产语义） | mirror-head | mirror | outputs/public-code-baseline-20261015/hitrace.git |
| oh-smartperf | 本地镜像（官方解码/DB 语义） | mirror-head | mirror | outputs/public-code-baseline-20261015/smartperf.git |

引用规则：**产物必须给 repository+commit(40位)+path+line_range+exact_excerpt**（或项目文件路径）。
`tag`/`branch`/`mirror-head`/`baseline_inventory` 只是获取入口，落产物时要冻结实际 commit/blob；
lock-baseline 覆盖的 5 个仓用 baseline_id `552a2b4dc75ac63014ffe7d7380c445055ea0dba0f19b3fe17df5967604edc74`
表示已固定的文件清单，不等于整仓单 commit。官方文档只能支撑语义解释，不能证明设备行为。

## 来源缺口（10，先列准确输入，不推测）

| 缺口 | 缺什么 | 需要什么输入 | 影响专题 |
| --- | --- | --- | --- |
| SRC-GAP.compose | androidx.compose.ui 没有固定 commit（只有 AOSP work definition 的符号路径） | 目标构建使用的 compose repository+commit 与文件清单 | RP02 |
| SRC-GAP.oh-ability | ability_runtime / window_manager 只有分支引用，无本地镜像 | 两仓 commit+路径，或明确只读公开 URL | RP08、RP11、RP31 |
| SRC-GAP.oh-docs | openharmony/docs 不在镜像清单 | 允许直接访问公开 URL 的确认（仍不得作版本证据） | RP05、RP11、RP27 |
| SRC-GAP.aosp-core | system/core（libutils/libsync/init）无本地镜像 | commit+路径，或决定仅读公开 URL | RP09、RP10、RP31 |
| SRC-GAP.inputflinger | InputDispatcher 路径不在固定 include 列表 | 是否纳入 services/inputflinger 及 commit | RP01 |
| SRC-GAP.media | frameworks/av（MediaCodec/Codec2）与 OH media 未进目录 | 仓+commit+路径 | RP29 |
| SRC-GAP.network | OkHttp/Cronet/OH netstack 未进目录 | 客户端仓+commit，或明确只做系统层 socket 证据 | RP27 |
| SRC-GAP.third-party-ui | Flutter/RNOH/ArkWeb/Chromium 无支持版本清单 | 明确支持的 revision，或明确不支持（F14） | RP08 |
| SRC-GAP.device-builds | 设备/厂商组件映射不可从公开源码得到 | 授权后的真实构建映射与采集语义；之前只能标上游参考 | RP23、RP24 |
| SRC-GAP.device-kernel | v6.6 filemap 是公开参考，不是设备内核 | 设备内核版本与 futex/sched 事件语义证据 | RP25、RP27 |

被来源缺口阻塞的子题按 `needs_context` 交回，不写推测规则；设备事实永远不进公开研究产物。

## 32 个专题包（按审查组）

### RG1 核绘制（AOSP 绘制链）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP01 输入、消息、动画与帧前工作 | 输入/消息/动画到当前帧的哪些工作是因果依赖，哪些只是时间相邻？ | jank/interaction_latency | aosp-base, oh-hitrace | A10 | 3 |
| RP02 View、Compose、列表的重复工作 | 状态/内容代次、布局与绘制失效如何区分必要动画、局部更新和冗余全量工作？ | jank/startup | androidx-recyclerview, aosp-base | A10 | 3 |
| RP03 UI—RenderThread—HWUI 同步 | 同步等待/状态同步的实测边界是什么？哪些工作可以合法移位？ | jank | aosp-base, aosp-native | A10 | 1 |
| RP04 BufferQueue、SurfaceFlinger 与实际呈现 | 生产/消费/归还/Fence/呈现各自的身份与终点是什么？ | jank | aosp-native, aosp-base, oh-graphic, oh-graphic-surface | A10 | 2 |

### RG2 核鸿蒙（OH 与宿主桥接）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP05 ArkUI 状态更新到布局绘制 | 状态标脏、节点/组件代次与命令生成在 Trace 上可观测到什么？ | jank | oh-arkui, oh-graphic, oh-hitrace | A10 | 2 |
| RP06 RS 事务、UiFirst 与异步任务 | 事务/节点/任务身份如何建立，同 node 多任务为何不能强配？ | jank | oh-graphic, oh-graphic-surface, oh-hitrace | A10 | 2 |
| RP07 OH 队列、Buffer 代次与归还 | Acquire/Release 的真实代次与最后使用如何证明？ | jank | oh-graphic-surface, oh-graphic, oh-hitrace | A10 | 2 |
| RP08 guest、直接 Surface 与多框架桥接 | 普通 OH/guest 与 Flutter/RNOH/ArkWeb 的已知桥接与缺边在哪？ | jank/startup | oh-graphic, oh-graphic-surface, oh-arkui | A10 | 2 |

### RG3 核启动（启动责任与优化）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP09 AOSP 进程、runtime 与 ART 初始化 | 冷/温/热分支与 JIT/AppImage 的必要工作与可观测重复是什么？ | startup | aosp-art, aosp-base | A11 | 3 |
| RP10 应用生命周期、资源与首屏准备 | 初始化/类加载/资源/同步请求的依赖与消费者是什么？ | startup | aosp-base, oh-hitrace | A11 | 2 |
| RP11 OH Ability/Session 启动链 | 进程/Ability/Session/窗口的实例桥接与首内容证据是什么？ | startup | oh-arkui, oh-graphic | A11 | 1 |
| RP12 启动结束与目标内容可见性 | 启动结束/首帧/fully drawn/实际呈现分别是什么语义？ | startup/jank | aosp-base, aosp-native, oh-graphic | A11 | 2 |

### RG4 核对比（匹配和数据对比）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP13 操作锚点、时钟与实例范围 | 锚点可靠性、时钟不确定度、同名不同执行如何判定？ | interaction_latency | 项目内（无上游） | A03 | 2 |
| RP14 行为序列、插入缺帧与正常基线 | 现有匹配代价/特征、歧义与拒绝、保序配对基数是什么？ | jank/interaction_latency | 项目内（无上游） | A03 | 1 |
| RP15 同操作跨 Trace 和可比人口 | 多次执行、多 Trace 分片、普通帧人口如何建立与去重？ | jank/startup | 项目内（无上游） | A03 | 1 |
| RP16 工作次数、成本与等待的差异解释 | 次数、单位成本、等待结构、冷热状态如何分别计量？ | jank/startup/interaction_latency | 项目内（无上游） | A04 | 1 |

### RG5 核跨帧（新机会发现）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP17 跨帧同有效输入重复计算 | 如何用对象生命周期/内容代次证明跨帧重复并给前提与反例？ | jank/interaction_latency | androidx-recyclerview, aosp-base, linux-filemap | A06 | 2 |
| RP18 前驱任务与生产消费积压 | 同 queue/task/buffer 的依赖与积压传递如何证明？ | jank | oh-graphic, aosp-native, oh-hitrace | A06 | 1 |
| RP19 跨操作遗留任务和过期工作 | 请求/目标代次、订阅和取消如何观测？必要清理反例是什么？ | jank/interaction_latency | aosp-base, oh-arkui | A06 | 2 |
| RP20 跨用例与应用的共同依赖 | 共同依赖如何识别与计量？为何不能把共同机制当共同瓶颈？ | jank/startup/interaction_latency | aosp-base, oh-graphic | A06 | 1 |

### RG6 核方案（可执行方案和演进质量）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP21 从机制到实际代码、配置、资源改法 | 26 个可提案机制各自的改法、位置、条件与验证是什么？ | jank/startup/interaction_latency | aosp-base, aosp-art, oh-graphic, androidx-recyclerview | A05 | 2 |
| RP22 多方案互斥、依赖和重复收益 | 前置/依赖/互斥如何表达，重叠工作如何不双计？ | jank/startup | 项目内（无上游） | A05 | 2 |
| RP23 源码增量和知识适用性 | 版本映射与去重键如何判定，未知商业构建如何处理？ | jank/startup/interaction_latency | aosp-base, oh-graphic, oh-arkui | A17 | 2 |
| RP24 独立回放、错误晋升和演进反馈 | 开发样本外如何比较旧新能力并记录错误晋升？ | jank/startup/interaction_latency | 项目内（无上游） | A16 | 2 |

### RG7 核系统（系统及运行时共同机制）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP25 调度、CPU 供给与实际可运行域 | 竞争、饥饿与限频如何区分？AOSP 与 OH 语义差异？ | jank/interaction_latency | aosp-kernel, oh-kernel, aosp-art | A10 | 3 |
| RP26 IPC、锁、FFRT 与同步任务 | 单向/同步 IPC、锁 owner、FFRT 生命周期的可观测边界？ | jank/interaction_latency | oh-ipc, oh-ffrt, aosp-native, aosp-art, aosp-bionic, oh-musl | A10 | 4 |
| RP27 文件系统、IO、网络与缓存路径 | 访问/请求身份、实际 IO 与库内 CPU 如何证明？ | jank/startup/interaction_latency | linux-filemap, aosp-kernel, oh-kernel, aosp-base | A10 | 4 |
| RP28 GC、编译、类加载与运行时行为 | STW/并发回收、分配等待、编译装载的观测边界？ | jank/startup | aosp-art, oh-runtime | A11 | 3 |

### RG8 核响应（业务工作与响应链）

| 专题 | 问题 | 目标 | 来源 | 实现 owner | 缺口 |
| --- | --- | --- | --- | --- | --- |
| RP29 图像、媒体、网页与其他内容生产 | 解码/上传/媒体/网页更新的工作量、缓存与真实消费者？ | jank/startup | aosp-base, oh-graphic-surface | A10 | 3 |
| RP30 数据处理、序列化及通用计算路径 | 集合/序列化/查询/事务/加密的规模、次数与成本？ | interaction_latency/startup | aosp-base, oh-runtime | A10 | 1 |
| RP31 事件、服务、任务队列与生命周期 | 通知/定时器/后台任务/生命周期如何影响当前操作？ | jank/startup/interaction_latency | aosp-base, oh-arkui | A06 | 2 |
| RP32 操作触发到反馈可见的 Trace/日志证据 | 触发→处理/等待→就绪→可见反馈各端点的证据？ | interaction_latency | aosp-base, oh-ipc | A11 | 2 |

## 派发与滚动交接规则

1. **写边界**：研究者只写 `research-deliveries/RPnn.md|json`；审查者只写
   `research-reviews/RGx.md|json`；产品源码/共享知识/台账/他人文件/冻结基线/真实 Trace 一律不写。
2. **只读边界**：公开源码/官方文档、项目内文档与实现、本索引声明的来源；不读私有数据、
   不访问内网 LLM、不上传任何资料。
3. **不复读**：K01 已 studied 且只剩设计边界缺口的专题（如 RP03）不得重读全部源码，
   先复用 `existing` 与 `project_refs`，只补 `subquestions`。
4. **缺来源**：按 `source_gaps` 列准确输入，交 `needs_context`；不推测、不把公开上游当设备事实。
5. **去重归并**：同机制+同缺失条件+同版本域+同事实能力视为重复，后交者用 `duplicate_of`
   指向先交 `proposal_key`；RG 与知库归并，不同版本/反例才重开专题。
6. **滚动交接**：单个 proposal 通过 RG 审查即可交 `owner` 实现，不等本组或全部专题结束；
   `accepted` 只表示研究准入，不等于实现、验收或收益。
7. **闭环**：`implemented` 必须绑定真实代码位置与独立正反例；研究结论回到 K02 按 gap id
   追加/关闭缺口，再跑覆盖校验。

## 产物位置（已在原台账登记）

- 研究：`docs/agent-tasks/implementation-v2/research-deliveries/RP01.md|json` … `RP32.md|json`，
  规则见 [research-deliveries/README.md](research-deliveries/README.md)。
- 审查：`docs/agent-tasks/implementation-v2/research-reviews/RG1.md|json` … `RG8.md|json`，
  规则见 [research-reviews/README.md](research-reviews/README.md)。

## 检查

```powershell
& 'runtime/venv/Scripts/python.exe' -c "import sys;sys.path.insert(0,'src');from perfsage.knowledge import research_pool as p;print(len(p.validate()))"
& 'runtime/venv/Scripts/python.exe' -m pytest tests/test_research_pool_index.py -q -p no:cacheprovider
```

`validate()` 交叉检查：32 专题/8 组齐全且唯一、专题与审查组一一对应、交付路径唯一且规范、
来源在目录内且提交是 40 位、镜像存在、项目引用与文档存在、缺口与 K01 一致（open 缺口不得漏派）、
来源缺口与被阻塞专题合法、K01 摘要未变、派发规则齐全。

## 本页不是什么

- 不是研究结论：没有任何专题"已完成"的声明。
- 不是执行器：不派发 Agent、不调用模型、不产生分布式任务；派发仍由用户按清单人工建立会话。
- 不是能力实现：矩阵/来源/缺口都在知识层，产品分析链与冻结输出未改。
