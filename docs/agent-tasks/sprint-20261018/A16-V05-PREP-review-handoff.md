# A16：V05-PREP 窄独立审查

## 固定输入、范围与裁决

固定输入 `outputs/external-cooperation/V05-PREP/delivery.json`，SHA256
`12e9f991bfcaba2589fcd3566b39770022d46cc9108f38e9251d3fa601fb0e60`。
只审5个通用reduce补丁hunk及借用/复制边界，不接管R13/O04/H02算法，不实施A01集成。
作者没有writer-status；用户明确停写的事实只引用领航
`auto-intake/five-sealed-physical-intake.json`，SHA256
`e1870de32332f5a2057e93b4b0155bbb4b15a3f2186a9479c376cc2e3f64fb9e`，
不伪造作者停写文件或作者原生验收。

**裁决：revise（当前组合的兼容接缝）；独立旧前像上的三项优化静态可保留。**
这不是发现旧前像上必然悬空，也不撤销此前REV2/REV3独审。
完整结果、55项C ABI、typed/ASAN、实际取消和成本曲线均仍prepared_not_run。

## 实际检查

独占 `check_sources.py` 已运行exit 0，产物 `source-checks.json`。

- 20项交付文件的字节数/SHA256逐项一致；前像
  `8a3dedae552b2def6f8ddebcbd09f129b97995e00b382f734e8f812c60322962`、后像
  `6951395e827fbf4fba9fac6fc8209f62e922c17d2322a41c7ae1c9407088933e`一致。
- 独立按5个hunk的原上下文在内存重建，行内容与封存后像相同；未运行作者封存命令、
  未git apply到任何目录。Python产物仅AST解析，没有收集/运行测试。
- 实际读取了move后最后使用点、主循环、输出物化、后续M03/U02消费者，以及
  官方C ABI的parse/check/publish路径；没有重实现归并算法作oracle。
- 对照已审A01 REV2暂存population `5575323022ac5f53e7212680624d7e77a91999a02996f4230373ae6c2cdfb3f6`
  （REV3只替换测试fixture）定位下述组合冲突。

## 在独立旧前像上成立的部分

1. **verified outcome move**：所有schema/身份/run/kind/来源校验在移动前完成；receipt与
   analysis是同一个outcome Object的两个不同map节点。移动节点的Value内容不插入/删除
   outcome节点，不使另一指针失效；移动后无再次读取outcome内容。新verified容器拥有
   移入的两个值，随后resolved_value持有它们。
2. **seen借用**：resolved_value构建后不再变动数组或其Object节点，寿命覆盖seen、
   accepted_receipts、M03/U02及业务装配。SavedUnit只保存const V*；重复时仍比较原json编码，
   未把不同Value变体直接当不同业务身份。原字段校验和source ownership位置未动。
3. **missing analysis与null**：缺键是nullptr，显式JSON null是有效Value节点指针。
   `a==b || (a&&b&&a->json()==b->json())`仅使两侧缺失相等，缺失与显式null冲突；
   两侧显式null再经相同编码比较。正式文件输入仍在第一段要求analysis为Object。
4. **accepted借用**：指针按首次接受顺序追加，最终receipt_index按同顺序复制。未把
   resolved文档移出，M03仍从完整resolved_value查询，未回读输出receipt_index。
   最终结果大小仍随人口增长，不能据源码宣称常量内存或已测提速。
5. **官方异常与取消**：schema/身份/来源/指纹/重复冲突等有限JSON输入的验证次序保持。
   C ABI在reduce返回后还check(control)，成功才publish；没有取消后发布半成品的路径。
   新输出复制环节的取消响应成本另列待验，不把无检查的新重循环说成已测等价。

## R1：必须对当前R13组合重作精确兼容补丁

V05后像SavedUnit在:3852改成fingerprint+两指针，重复分支:3912只检查seen命中，
:3921直接解引用previous.receipt。已审R13组合:4020会为未来单元放入SavedUnit{}，
:3987以非空fingerprint区分已验证单元，当前单元首次验证后还会原地填满占位。

因此不能机械合旧patch：若丢失fingerprint guard，会把未来占位当重复并误报conflicting duplicate。
按该补丁的实际短路顺序，空fingerprint与合法非空fingerprint先判不等，后面的receipt指针比较
不会执行；不能把这里错误宣称为已存在的空指针崩溃。
若只保留guard而仍只emplace，已有占位不会被填实，最终R13完整性检查失败。
这是真实接缝冲突，不是已在当前产品发生的崩溃收据。

最小建议交A01/V05负责人，在新独占revision给精确组合patch，原包保持不可变：

- 保留R13非空fingerprint的validated guard；只有该分支才进行指针文档的json冲突比较。
- 已有占位在原位置赋为 `{fingerprint, receipt, business_analysis}`；不存在才emplace。
  不把占位计为已验证单元，不增加另一套seen或改变source/主payload验证顺序。
- R13 node_upper的 `sizeof(pair<const string,SavedUnit>)` 必须对新布局真实求值，继续使用
  实际容量/真实grant及原shared prior流，不沿用旧SavedUnit字节估计或重复计R13表。
- A01组合当前:4041是 `accepted.push_back(legacy_startup_receipt(*receipt))`。
  V05延后复制时必须在最终输出使用**同一legacy_startup_receipt投影**，不能换回完整raw receipt。
  内部借用仍指向完整resolved_value，R13 collector和M03不得从裁剪输出回读。
- 保留M02/M03/U02/O04/R13/H02原独占计算、先后次序和一次记账。accepted指针表属于
  主业务替代存储，不能伪作新增optional额度或借它给R13补预算。

组合后由独立原生验收覆盖：无R13、首个R13触发预扫描、8193重复、8193不同单元、
合法长key/数值/bool、缺analysis/显式null/冲突、坏来源第一错误、receipt_index内容/顺序，
并核真实SavedUnit sizeof和借用寿命。当前没有实现或执行这些合并操作。

## E1：非有限值的精确可达域与待确认边界

官方C ABI先经parse_json；`native/unit_json.cpp:138–160`对浮点解析显式拒绝非有限值，
NaN/Infinity token也不属于有效value分支。read_verified_receipt同样解析文件字节；
legacy checkpoint适配在所审段只拷贝已解析有限值并添加有限常量。没有证明官方请求可携带
非有限analysis进入seen，本项**不是已证实的用户输入回归**。

直接typed调用允许程序构造Value；接口头未显式声明“整棵Value必须有限”的前置条件。
静态反例：合法embedded receipt、analysis单独为非有限double、唯一unit、无manifest。
旧版在analysis_json处拒绝；新版analysis非Object而不装入business_analyses，且无重复单元，
最终receipt_index也不含analysis，因此该值可能不再被序列化/拒绝。重复时same_analysis先计算，
也可能改变typed非法值相对receipt/fingerprint冲突的异常先后。本次没有运行此typed反例。

此域列needs_evidence/契约对齐：A01确认typed入口是否已有独立finite前置保证及实际调用方；
若属于既约定输入验证，须保留原拒绝语义再验。不得悄悄改合同或恢复昂贵序列化当唯一解法，
也不要求用户为官方不可达非法typed fixture承担虚假的真实业务回归。

## E2：输出物化取消与成本待验

旧接受循环在每32个unit的既有检查之间复制receipt；新版:5317将全部复制移到一个没有
poll的新循环。末尾C ABI check保证不发布取消结果，但该新阶段的取消响应延迟不能由
“原检查行未改”证明。建议合并owner在新重循环复用既有有界取消检查并做对应时点测试，
或给足够的实际响应证据；不据此扩大查询预算或重开分析。
成本/USS/完整A/B输出/55 C ABI及ASAN仍未测，不承认作者语法通过等于工程完成。

## 停写与交接

只写本独占目录和本文，无C++编译、DLL加载、产品/作者/台账/基线修改。
交A00安排A01/V05最小兼容修订，后续统一构建与独立原生验收。path→SHA256 manifest、
delivery及handoff经reviewer stopped双绑定后停止写入，不自动开展下一任务。
