# R12-ART-GC-R3：原作者关闭肯定覆盖、代次绑定和编码界

既有GC观察器定点返修，不重做研究，不扩JIT/跨线程归因/其他cause根因。交原DeepSeek作者继续，先读AGENTS、原任务书和R2独审。

固定作者 `outputs/external-cooperation/R12-ART-GC/rev2/delivery.json` SHA `2321db9117c662b44ae98eede40acd9655e31dd785fbf8bb2e5f73d8eebebfec`；独审 `outputs/external-cooperation/G02-ART-GC-R2-INDEPENDENT/delivery.json` SHA `eca8356126f363ce8e8994ad5a40205bd5c7a971ed775d2a18b13a5e16464e7f`，handoff SHA `8766e96f0c4df661feba36c0fb048ce0f18d02d3a295421ac5a99d62d5a0340a`。root逐336项/停写核符；独审不是原rev1重复裁决。

只写 `outputs/external-cooperation/R12-ART-GC/rev3/` 与 `docs/agent-tasks/sprint-20261018/A11-R12-ART-GC-R3-handoff.md`。原各封版/独审/生产/RS2/当前候选/冻结基线只读；公共挂点给当前前像精确delta及叠加关系，A01唯一合入。

## 三项必修

1. **IR01肯定完整性**：真实合法Builder B/E+sched/wakeup，quality_count=0/open_markers=0、first/last覆盖窗口，仍不能证明没有漏采完整一对B/E。不要以非空函数/正event或line计数/未发现错误设置pause_stream_complete。仅实际可信、绑定同一来源代次与目标窗口的肯定采集证明可给完整总量；缺证明保留已观测20ms下界，stw_total_ns/non_stw总量null及具名缺口。结构闭合、采集完整和归属绑定分开。无现有肯定采集事实时如实unknown，不加默认true、硬编码白名单或虚构证明，也不因此删除原GC执行/等待证据。
2. **IR02生命周期绑定**：当前generation_known未读既有thread_lifecycles。真实Store线程100两代[0,200ms)/[200ms,1000ms)，outer跨界仍complete20ms。复用已有scope/thread生命周期事实和现成外层guard，不复制第二套准入算法。摘要每个相关outer/pause必须能绑定同一可信trace-local代次；冲突/跨代/缺归属保持未知。first_observed_event只是来源/局部代次provenance，不能单凭它证明完整采集或生命周期覆盖；不要要求凭空恢复Trace前的OS出生信息。原外层guard可能已挡此scope，明确低层摘要反例与完整unit准入边界，不夸成全量生产通过了坏输入。
3. **IR03真实JSON上界**：其他cause后9000反斜线的真实producer摘要，原生Value::json=20407B，上界12332B。对所有可变字符串/reference prefix/固定结构给溢出安全的编码长度上界，包含转义及保留副本，不只marker.size()+160。准入在分配前，不能先构成品再测长度冒充预算预缴。不足时明确省略额外证据/未知，不丢原结果。补控制字符、反斜线、引号、UTF8、长引用及整数边界原生断言。

## E02窄接线与合同边界

固定1024/4096、ColumnView借用和编码界不等于共享host预缴；335872B平列逻辑大小不含capacity、索引、名称、临时Value树和双挂点保存副本。沿现有EvidenceMemoryReservation/ControlView边界给“新列收集前”和“构树/附加保存前”的实际typed额度来源、保持期、完成计账及精确签名，由A00/A01核准，不新建框架/额度、不从保存JSON授权。若需接口，先写真实生产方/消费者和局部设计，再交能接入的private实现/公共patch，不能只留孤立默认拒绝函数。

A00仅核准以下既有摘要语义边界，真实接口未因此视为接通：`art-gc-observation/1`是可选证据；observed区间/下界与完整总量分开；来源事实代次、线程归属、采集完整性互不替证；执行/等待/STW/NON_STW轴不混用。暂停不是其他线程受影响时长，非STW墙钟不是CPU。未知不变正常或反证；原首因/顺序/计数、10%准入与旧成功路径保留。缺host授权仅保旧分析和明确缺失的附加摘要，不宣称新证据能力已实现/收益已验证。

## 复验与收口

保已过18真实字面、旧icase、执行等待并存、逐collection无W未知、excluded保留、原31局部回放/6父链和90/100/110ms门槛。独占O3/Werror实际Store→EvidencePacket→nativeframe/project链复验新13场景9符合4失败，不只直接observer手填肯定flags；保存读回证明传输，不替错误语义背书。

同输入观察器20k×3的独立中位1.2677971→2.5256199s约1.99倍；每次alloc247→351、累计requested19664→27448B，包含适配器/Value树，与旧“仅机制核”不是同测项。说明/收敛新增树的成本，避免复制/重复扫描，不以共享机器噪声抹去稳定分配增量，不外推4000Trace吞吐。

不整库/旧DLL/Python回退/部署重启/开报告，未跑三入口完整CABI、checkpoint/reduce/安装/真实Trace保持needs_evidence。完整files、delta前后SHA、真实命令/首失败/成本和剩余接口，delivery/handoff/stopped后停写，由原独立审查者复验，不自派后续。
