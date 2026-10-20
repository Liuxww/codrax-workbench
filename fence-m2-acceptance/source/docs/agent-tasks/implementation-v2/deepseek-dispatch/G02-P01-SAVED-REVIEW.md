# G02-P01-SAVED-REVIEW：保存结果报告子集独立审查

先完整读本目录README。你不是P01-SAVED-VIEW作者；只审该固定子集，
不做P01其他界面、不重写报告、不等待R14，不重复原生内核验收。

补充rev1：原包不变，增加下述已密封两文件返修输入。若已按rev0开审，保留已有证据，
只补核两文件差分及A13独立收据，不重开任务或重做整页。

## 固定输入

- `outputs/external-cooperation/P01-SAVED-VIEW/delivery.json`：
  `6f58aac157dd3c49dc9bed2ba5ac20899d16e201685b598fef81bec583f13372`。
- 原独占交接 `docs/agent-tasks/sprint-20261018/A07-P01-SAVED-VIEW-handoff.md`；
  SHA读取A00物理收件凭证 `outputs/sprint-20261018-a00/auto-intake/p01-saved-view-physical-intake.json`。
- 作者32条文件清单是相对其输出目录的列表；按原格式校验，不修改密封清单。
  A00人工收件不等于语义通过，作者51个Python通过、10组Node检查不等于真实浏览器通过。
- 新模块staged SHA `76b8a8457cbcbe6cc36f215883f0377c9520df640637abdc0817aaef4085cdf5`；
  新模板SHA `682eafc5a2748a18b2f03ed2a903e986ef94442e38cd428249b2c3316d1cb24b`。
- 四份补丁、六个staged目标及其前后像以固定delivery为准；遇当前生产文件变化只报告漂移，
  用密封前后像独立审查，不把其他会话新内容抹掉或替换成自己的期望。
- 局部返修 `outputs/sprint-20261018-a07/p01-e01-r2/delivery.json`：
  `4cb002fd2374e46418a84239e352fd1c91d7f59965cc6c76e30205ed8b41d9df`。
  仅替换原包的两个私有staged后像：artifacts.py为
  `622019e4b55ccbba10c83aaa6ee3625487113cbd5b5c0d827b441d94942d9436`，
  saved_core_evidence_report.py为
  `b18c8a88339df9178d229481668f96006a5475cf61dc7c4ad5f45e52635b1967`。
  其余模板/JS/report.py保持原包；按此显式组合审整页，不默换其他输入。
  修复可选SQLite错误/坏JSON的unknown状态及status路径脱敏；两处桥接差分的独立验收
  归A13，原审delivery `outputs/sprint-20261018-a13/p01-e01-bridge-review/delivery.json`
  SHA `6068336912434c77e1d5d12f771ef59bc32679a870db48b54c7b25ba5215bd9c`。
  后续R2复验收据缺失不阻塞独立整页审查，不预称桥接已通过或产品已合入。

## 独占输出

只写 `outputs/external-cooperation/G02-P01-SAVED-REVIEW/` 及
`docs/agent-tasks/sprint-20261018/A16-P01-SAVED-review-handoff.md`。
作者目录、产品、tests公共目录、架构和ledger只读。
若要复跑作者检查，先检查副作用，将测试和临时文件复制到自己的目录并固定输入SHA；
日志、pytest缓存、pycache、Node输出也只落自己的目录，不重写作者证据。

## 审查范围

1. 核实际生产者→ResultReader/project_report/legacy_report_adapter→report.py→模板/JS路径。
   逐字段检查M03/H01/U02/S01/S02的真实已保存结构、是否被外存裁剪或adapter丢弃；
   不能只用手造理想JSON证明页面可工作。旧结果、空数据、分片及在线脱敏投影分别核对。
2. `comparison-measurements/1`复用现有双侧投影，人口/正常基线/不可比不重算；
   不改首根因、概览聚类、丢帧计数、原页顺序及非本页内容。宽整数不得失真后当精确证据。
3. 历史冲突不任选一条；身份/冻结修订/引用校验；缺scope_records的责任缺口为null，
   区分已知0、未记录、不可比、未检查。不同schema不能猜测兼容成成功。
4. 方案candidate/ready来自保存的事实，研究accepted不等于ready/implemented/benefit_verified。
   尚无实施/收益收据显示未记录，不冒充已验证或已排除；正文/证据下钻引用要绑定正确帧。
5. 新模块对E01输入的白名单、文本脱敏及HTML/JSON转义必须核对，构造路径、凭据、控制字符、
   错误schema和恶意文本反例。**不审artifacts.py读DB/异常/在线状态桥接本身**，该18行接线
   已交A13独立检查；只记录该桥接是可选输入，不把离线无E01当失败。
6. 分页与有界DOM/载荷、迭代器多次消费、JsonRows生命周期、上限/省略计数、数据扫描成本；
   作者成本仅Python分配，不当进程RSS或4000份吞吐。原始全文/大Trace不得被投影重新加载。
7. 核静态资源/模板实际打包、report_layout注册和页面hash/懒加载/帧下钻；Node DOM shim与
   浏览器真实布局分开。不得自动打开报告/运行服务；浏览器/HTTP/新原生端到端待集中验收。

独立执行必要的纯Python/Node正反例和补丁重建，固定各自结果；不构建/加载原生DLL，
不因权限问题改ACL，不修改冻结业务基线或通过放宽断言掩盖缺陷。
裁决逐项accepted_staged/revise/needs_evidence，问题给实际函数、生产/消费字段与复现输入。
建议返修只输出精确建议/私有补丁，不自动改作者文件；根因计算一律不移回Python。

按README密封delivery/files字典/独占handoff/writer-status并停写。
本任务完成不等于P01整体完成，不批准默认库/服务发布或业务收益。
