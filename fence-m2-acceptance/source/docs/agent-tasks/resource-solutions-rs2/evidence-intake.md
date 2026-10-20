# Agent 4：真实证据输入与共用源码核验

2026-10-18。独立接入阶段实现写入后未先行测试；当前统一构建、实际原生接入、恢复、
异常/取消及兼容结果以[integration-results.md](integration-results.md)为准，不用RS1结果替代。
三个专项仍独占自己的模块，本记录不修改其冻结签名和已有/1语义；待专项交付后集中验证。

## 事实从哪里来

| 资料 | 责任与边界 |
| --- | --- |
| 调度、调用、文件关联、帧/依赖 | 原生已取得事实；专项不能用外部合同替代一级机制 |
| 框架点位、API/协议、词法规则 | 公开源码/规范研究，不代表本次设备已用该构建 |
| 业务必要性、完整输入、数据代次、观察者/像素/读取副作用 | 设备/业务/源码审查提供的外部证据；不会自动从点位推断 |
| 实际源码内容 | 本次输入提供的只读快照；Python只冻结字节，C++核验内容/代码块；hash不证明已部署 |

当前控制台尚无自动收集业务语义或上传证据包的专用UI；本轮接通已有生产来源元数据
source_contexts及planned source的显式输入。版本/共享目录提供者仍须通过原有元数据
接入接口提供这些资料；不扫描目录寻找任意JSON，不默认远程下载，也不让LLM填“通过”。

## 使用已有输入元数据接口

已有配置/接入元数据source_contexts按Trace路径提供。可选输入二选一：

```json
{
  "source_contexts": {
    "/authorized/case/trace.ftrace": {
      "data_directory": "/authorized/case",
      "optimization_evidence_ref": {
        "path": "evidence/contract.json",
        "sha256": "<contract.json原始字节的SHA256>"
      }
    }
  }
}
```

外部contract.json格式：

```json
{
  "schema": "optimization-evidence-bundle/1",
  "trace_sha256": "<来源登记的source.sha256>",
  "evidence": {
    "schema": "optimization-evidence/1",
    "scope": {"thread_id": 100, "incarnation": 1, "start_ns": 0, "end_ns": 1},
    "build": "<真实构建映射对象，格式见RS1>",
    "intent": "<真实运行合同对象>",
    "change_site": "<实际源码位置/字节hash/snapshot_path对象>",
    "list_update": "<或pread_reuse、bitmap_sampling等对应的已审查合同>"
  }
}
```

以上占位内容不是有效证据，不得直接用于分析。完整字段见
[RS1资源合同](../../native-resource-solutions.md)、[OA2](../../native-optimization-advice.md)和专项新版本合同。
也可使用同一source_context中的optimization_evidence对象直接传完整evidence；不能与ref并存。
planned_sources中的这两个可选字段也会进入同一接入器，不另起计算路径。

trace_sha256必须精确等于当前来源登记身份source.sha256。不可变输入使用的身份hash
可能并非全文文件SHA，不能混用；接入器不为辅助资料重新读取巨大Trace计算全文hash。
evidence内source_id/trace_sha256缺失时只补来源绑定；已提供而冲突就拒绝。不会补scope、
构建、业务必要性或效果合同。source_id需要来自本次实际注册，不能按文件名模糊匹配。

snapshot_path相对于data_directory，或是该授权目录内的绝对路径；不是相对于bundle
所在子目录。证据文件与源码均限制在显式输入数据目录，不允许路径逃逸、链接/reparse
跳转、特殊文件。其他目录应由上游授权接入层显式提供data_directory，不由内核自行搜索。

## 已接入的生产链路

- 普通/自动启动来源：run_admission.create_run在来源绑定、操作资料取得后、写import.json
  前调用freeze_sources；同时合并本次acquisition_metadata的source_contexts。
- Fence/显式启动窗口：mode_execution.run_rows在生成fingerprint/原生请求之前冻结，支持
  原窗口Trace定位符到下载后本地文件的明确别名；冲突上下文拒绝，不选第一个。
- 原生执行/归并/续查沿用冻结manifest，未增加Python帧事实、规则或二次分析。
- run_identity及窗口分析身份仅在有可选证据/接入诊断时增加绑定，不改变无证据任务的
  旧fingerprint结构，不升级Trace缓存。既有request_identity覆盖整个冻结manifest。

本模块只做输入接入。是否有一级机制、贡献是否足够、合同是否有效及能否给二级仍由
共用C++决定。freeze状态只表示输入冻结，**不表示证据已被内核认可**。

## 保留、恢复和可选失败

run/optimization-evidence下保存按输入绑定生成的收据；源码以blobs/<sha>.source去重，
使用二进制原子写入以保留LF/CRLF原始字节。相同源码在同一run不按Trace重复保留。
生产manifest只保存optimization_evidence_asset的路径、SHA256和字节数，以及小型接入
诊断；不在sources逐份复制整份合同。C++按需校验收据字节、来源绑定，再读取合同。
直接调用原生ABI的既有内联合同仍兼容；大批量接入优先提供显式bundle引用。
修改原始资料不能改变已经冻结的输入；恢复优先读取本次绑定的收据，不重开原文件。
结果/报告重放沿用已保存结论，不重新读取外部源码来改写既有根因。

元数据文档<=2MiB，嵌套<=64、节点<=65536；数字字面量限制防止可选资料造成超大整数
转换；源码单份<=1MiB、每合同<=16个位置，一次freeze中按hash去重的新增源码总量
<=16MiB。不是新增配置，也不是每Trace全文扫描。C++合同缓存单独限制为16MiB/1024项，
与源码字节缓存分开管理，不能把缓存清理当作放宽单份输入限制。

缺文件、hash冲突、路径/JSON/限额不合格留下optimization_evidence_intake.status=unavailable
及固定reason，移除不可用的可选合同，不改变Trace自身status或原首根因。原生advisor
在已支持机制的候选上可见evidence_intake_*缺口。取消继续中断，不吞掉。任务内部
冻结收据的完整性仍遵循既有恢复约定，不能以“辅助”名义偷偷换输入。

一份/1合同当前只覆盖其已审查scope/责任线程和绑定调用，不能在同一Trace的所有帧
上通用；多scope证据目录及自动设备/业务采集仍未实现。change_sites仅保留输入和快照，
不表示C++策略已经支持多位置变换；专项需要时须交接后统一扩展。

## 共用C++源码核验

新增SourceSnapshotVerifier.verify_block(site, expected, shell, transformation, control)，
由OptimizationEvidence唯一持有；策略只返回待核验代码，不自行打开源码。它统一处理：
只读字节hash、UTF-8/NUL、实际行号和逐行精确代码块，单文件1MiB、缓存16MiB/1024项。
非典型词法形式、未闭合字符串/注释、不明确预处理分支保持未知，旧普通拒绝理由兼容。
同一核验供debug、Buffer、列表、IO、图片复用；无需在各专项复制解析器/文件缓存。

OptimizationEvidence通过既有read_verified_receipt读取冻结资料，检查精确字节数、hash、
文档版本及source_id/trace_sha256后才进入原有机制准入；内联和引用同时存在则拒绝。
冻结辅助资料缺失或变化只令相应方案保持一级并输出缺口，不改变原始根因或取消语义。

对照[C++翻译阶段](https://eel.is/c++draft/lex.phases)与
[Java词法翻译](https://docs.oracle.com/javase/specs/jls/se21/html/jls-3.html#jls-3.3)：
物理行不能直接等同有效代码，续行、Unicode转义和文本块可能改变注释/字符串边界。
本轮选择保守拒绝相应未支持形式，并非实现完整预处理器或各语言编译器。

symbol_status=caller_attested_not_ast_verified，device_source_location_verified仍为false。
源码字节和代码块通过不证明运行分支、编译宏、符号归属或部署身份，仍需要原有外部
构建/调用点映射及原生机制证据；不把上游源码位置当实际缺陷位置。

## 集中验收待办

新增tests/test_native_optimization_intake_rs2.py：真实create_run输入冻结及analyze_run原生
调用、无原始源码的恢复、精确保留换行、可选失败/取消/分析身份、窗口定位符别名、
原生词法反例。专项交付后同一候选构建已进入集中验收，实际通过、失败及限制见上方
集成记录；旧RS1通过数不能作为本轮结果。
