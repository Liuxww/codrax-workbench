# A01 — N01-R2-FORMAL-INTEGRATION

## 实际交付

已按A00正式授权，仅将 `native/unit_population.cpp` 精确 CAS：
`e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`
→ `e14b427bee12b04809afd7482634626abef69b8d3e2654f64cd5c6d3853d5e5c`。
获批后像来自已密封6ebb23d2…私有回放。合前/合后143份原生源与头逐SHA检查，其余142项不变。
用原子字节替换规避autocrlf；未覆盖在途修改或夹带JIT/IO/WAIT/O05/IMAGE/GC可选修订。
不修改Python求解、统计、首根因、阈值、取证、缓存版本、预算、ABI或冻结期望。

唯一新交付目录：`outputs/sprint-20261018-a01/n01-r2-formal/`。
旧候选3、旧包、全部封版、默认库、服务、原台账均未写。当前服务未切换或重启。

## 输入、函数与字段

- 作者130d2d08…、独审2cb15d4d…及A00接收8d1a980c…固定；先前私有准备delivery
  `6ebb23d235d368a72e595b5c0aaea7cb5cb843b9f220a85690a6484e53b53fb0` 仍原样。
- 实际 producer `native/unit_operations.cpp::build_operation_inventory` 已生成旧8诊断，
  unit人口receipt已保存；本次只修 `unit_population.cpp::reduce_receipts` 的聚合投影。
- `OperationAlignmentAggregate / merge_operation_alignment / project_operation_alignment`
  恢复 `catalog_records, bound_records, eligible_records, reasons, clock_status,
  clock_origin, offset_ns, uncertainty_ns`。原7字段、来源owner、manifest排序与验证顺序不变。
  缺失/冲突/越界保持null或原未知；不接R1第二身份表、alignment_merge或Python聚合。
- 复用正式 create_run → analyze_run → native execute → checkpoint save/load → reduce CABI →
  ResultReader/报告/事件。`native_execution._execute_jobs` 原日志消费者保留；本次未改消费者源码。

## 新候选与干净包（均固定，不替默认）

| 产物 | SHA256 |
| --- | --- |
| `candidate/perfsage-n01-r2.dll` | `d69a2ced8741ff8fb858566b9ea57f8c2d85a0f536675500281ff5030ee9ba0f` |
| `candidate/perfsage-n01-r2.dll.build.json` | `0aa1b27d7ce6b94794ca448edeeb54ac4652dcf6a307dc2b5033955670372ebe` |
| `package-clean/perfsage-0.1.0-py3-none-any.whl` | `c405e75dfebbe5d3a8d3133854694e7847e1e01b7ce652a35686a6f41e6fed63` |
| `linux-source/codrax-n01-r2-linux-source.zip` | `63119781ac963e2a35da2bea40fdfd6f826c11cb8a2837eb114fd9b8e065a794` |

原build_native真实调用：生产O3/Wall/Wextra/Werror、增量cache、jobs2及原16smoke，未降级。
73生产TU只重编1项，复用72项，16smoke均实际通过（原smoke自身编译等级不改）。
含构建/smoke/监测463.878秒，采样进程树RSS峰值723,288,064B（0.2秒采样，不是绝对峰值）。

官方pip离线wheel采用独占build-base，避免旧build/lib污染；327包载荷+165注册数据逐SHA
相符，287Python、143原生源/头，无额外退役模块。首轮sandbox pip tracker ACL失败保留；
正常用户同官方命令成功，没有手工重写wheel或改变打包配置。

Linux源码ZIP以已核wheel源映射492项+root4项+deploy11项白名单生成，507项完整清单逐条回读，
含143份原生源。无顶层runtime/config/data、真实Trace、私有local_tools、凭据、outputs、.git、
依赖包或Windows DLL。合法 `src/perfsage/runtime` 是生产编排源码，已与运行目录区分。
Linux服务器不可访问，未构建或运行 `.so`，不能把Windows通过记为Linux通过。

## 执行身份：原冻结保留，v2只修独立测试driver

原 `execution-source-binding/1`、原suite/corpus/expected/freeze机械身份、原execution_tools闭包不变。
3个入口及typed-inputs逐字复制到本新目录，并登记integration.files；未向原闭包塞路径。

- v1 `source-delivery.json` SHA90193cfb…，60项；`execution-binding.json`
  SHA530a5ab9…，供本作者真实检查。v1全部保留不可覆写。
- 独立A16原driver硬编码旧准备目录，guard正确拒绝；该首失败由独验者保留，非计算缺陷。
  root另核driver_v2 `f50c4bc730eca29e058215254edd04c16281927b1779a3efb3abfe364224b646`，
  更正AUTHOR路径，并明确记录134行LF→CRLF，未掩盖成逐字节只有一处。
- `source-delivery-v2.json` SHA `bf1534bb879cb970e177832e033441e54eb07eca33943c952f81fd45bc7a55ce`，
  保留原60项，只显式加新driver为61项。
- `execution-sources-v2.json` SHA `72326b619094325f97e8e3bea58811023be8e938170fa76d17527713977205fc`。
- `execution-binding-v2.json` SHA `68e810a6b36ab46b0fb58400da2e19d6b67770732e00063e6a8749e6c4a7bd60`。
- `source-phase-stopped-v2.json` SHA `dd393396a7c1d517beeaf35bcd0f4d021bbc1d3665338c9e8b92b260ad9fddf1`。

v2不变更DLL、sidecar、wheel、143源或原工具闭包，不重建原生。源阶段已明确停写，后续只追加
检查/交付输出；独验按root派发继续，不能以作者结果代替独立验收。

## 实际检查、失败分类与成本

- 原16smoke：全部通过，实际新候选，无旧DLL/Python回退。
- 原冻结 failed_cycle、recovery_duplicate_order：正常用户实际全链通过，未改原assert。
  failed_cycle现5条alignment各有15字段，恢复八诊断；缺锚点仍
  `wall_clock_anchor_missing`、offset为null，不把未知变正常。
- 真reduce CABI补充：重复不增加分母/诊断；缺payload、同key内容冲突、fingerprint冲突、
  同source多owner四反例按原错误拒绝；文件/嵌入引用结果、ResultReader读回相等，报告/事件已生成。
  固定合成链含全源guard共121.056秒、0.1秒采样RSS峰值96,808,960B；不是纯Trace分析耗时。
- Python3.8.3 `-S`：3入口语法、实际新DLL一次reduce CABI与加载身份/源码守卫均通过；
  5alignment与已存输出完全一致，未知时钟保留。单次归并0.275秒，仅同一组已存合成receipt。
- 3个原 actual-TU O3/Werror/UNDEBUG 测试全部通过：原global optional预算/禁止子树复制、
  真sizeof/host预付与缺R13时保持未记录/预留0、输出复制到第32项同线程取消。test源和assert完全不改。
  编译分别215.670/137.711/163.361秒，总648.362秒含编译/守卫；采样RSS峰值786,874,368B，
  不记为Trace运行成本。`native-budget-cancel/results.json`与原输出保留。
- 首轮完整链两group均遇Windows codrax-result临时目录WinError5，原收据/日志保留。
  原author launcher因此exit1；仅用正常用户、同脚本/同binding/同断言、新输出目录补跑成功。
  不把原exit1抹成通过，不改ACL、不重生冻结。
- source ZIP首轮过严名称规则误拒绝src/perfsage/runtime，尚未建ZIP即停止；定点改为禁止
  根运行目录，白名单生产代码仍按已核wheel映射准入。失败记录保留，不影响固定生产/执行工具。
- 本机正式workbench模块 `python -m perfsage.workbench.cli --help` 及native diff check通过。
  实际没有runtime workbench.exe，指南已改用真实模块入口，不启动服务。

旧341.31秒基线未重跑。已有独审5-source片段84.9→127.2µs、requestedbytes19,768→62,920
只作局部成本记录；本次不声称4000份吞吐或真实Trace性能回归结论。

## 手工验证与余项

`manual-validation.md` 提供Windows固定候选+独立workspace/18765命令，以及Linux源码ZIP覆盖后
现有update.py手工编译/备份/重启命令。命令仅供用户确认切换时运行；本任务未执行这些动作。
Linux现有更新器3.10+要求未改，分析包原Python>=3.8约定保持。

等待root/A16独立新库与安装验收登记、目标Linux编译/部署健康验证，以及用户真实数据验证。
不自行接下一任务；最终files/handoff/stopped双绑定后全部停写。
