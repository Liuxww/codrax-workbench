# A16 — O04 revision 3 独立定点复审

## 裁决与边界

**accepted_staged**，只接收固定 rev3 对原独审 R1/R2 的源码返工；不登记 O04 implemented，不代表集成、原生、性能或真实收益验收。当前其他会话仍在写 C++，本次没有构建、加载 DLL、执行原生、部署或重启。

输入 `outputs/sprint-20261018-a06/o04/rev3/override-manifest.json` SHA
`2cc7690342a2f63d7fdae9de49557d9c5225e0d14f1d732bf748cac01de5535f`；
唯一 CPP 覆盖 SHA `3395bbc20235f7d4b72b0fa43f2829246e7b27e08d36d574cc6d5b01963db9f3`。
原前像来自密封 rev2-reviewed，SHA `471d81635c6b6ba4af1d15dd930d0966766cd918f7909d6efbbed0966b43c243`。
不采用漂移 staged、external-final、A01 新组合或 o04/2/RG8 作为此版已审内容。

## 实际复核和接线

源码四个精确 hunk：语义绑定不再被物理 call 数截断；队列 parent 与真实 incoming 分离；矛盾槽位持久 unknown；≤64 个借用行指针排序后仍遵守原128归一化行边界。原生实际链路的静态边界仍为冻结 source hint → 原生单 scope 真实 call 身份 → 三检测器候选 → receipt.payload → 已核验 raw receipts 稳定归并。公共 hook 为原封存字节边界复核，不称新增组合已接线验收。

输入/输出 schema `/1`、detector `o04/1`、共享/适配预算及原首根因/计数约定未改。多检测器合法复用同 call；同 call 同检测器的原始重复主键仍保守拒绝。候选不等于确定根因、已具备实施条件或收益已验证；未知不能转正常/反证。

实际执行独审 `review_checks.py`：exit 0；20项固定字节、26项历史复用、原31项 raw 与原 typed 测试字节完全核对；14组窄标量情景、810个归一化绑定置换和4组128边界检查通过。逆 opaque id 与直接置换绕过 adapter sort，可分别击中旧 R1/R2，不以固定排序掩盖 merge 缺陷。精确行号、输入、结果见 `integrity.json`、`scalar-proofs.json`、`cpp-diff-reviewed.patch`。

原生39项只是作者 collection 收据核对（31旧+8新），typed 仅源码断言准备；本轮 native/typed/perf 实际运行均0。既有独立纯IO5pass引用旧密封收据，不重复运行、不冒充新增证明。Python标量只用于独审代数反例，未写产品或替代C++。

## 输入漂移与精确恢复

首次检查均 fail-closed，保留在 `preflight-attempts.json`。旧 `unit_population.cpp` 和 `unit_work_evidence.cpp` 两份共享暂存已漂移；经 A00 明确授权，仅在独审目录用原生产精确前像 + 原密封 shared-exact.patch 逐hunk恢复，输出强制等于历史 SHA `939271b5…` / `021de7e0…`，未放宽匹配。A06交接新增1565字节停写说明，其原8853字节前缀仍精确等于 manifest SHA `da2ec8d2…`，仅保存该精确前缀副本。

因此是19项新产物和24项复用原路径稳定，另1文档+2共享输入精确字节定位恢复；不能声称原目录完整。逐份前像/patch/后像、原路径和未写作者/产品的收据均在独审目录。作者 manifest、漂移路径、原A01组合、其他会话成果、原独审密封与公共台账均未修改。

## 产物及剩余

独占产物：`outputs/sprint-20261018-a16/o04-rev3-review/`，以 `delivery.json` 的物理哈希清单为准；本交接为唯一 A16-O04-REV3 文件。

未发现固定 rev3 中残留的 R1/R2 源码缺陷。A00/A01 待全部停写后选择精确覆盖、合并公共 hook 和 H02/R13 typed reservation，统一新构建，执行原31+新8 raw、两份typed、真实 execute/save/receipt/reduce/recovery及原生成本检查。此后独立原生验收和用户真实业务效果仍待完成。未自派其他任务。
