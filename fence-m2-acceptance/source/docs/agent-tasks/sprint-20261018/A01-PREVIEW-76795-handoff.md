# A01 PREVIEW-76795-NATIVE

仅修改 `native/unit_investigation.cpp::frame_preview` 及浅／深两处必要调用和预览状态赋值。
其余142个原生输入与5b84候选相同。保留在途Python报告/JS成果；没有新增ABI、请求字段、
求解器、预算或缓存代次，未改根因、顺序、人口统计或分析范围。

## 已实现的实际接线

深调查将现有 `wakeup_source_graph` 传给 `frame_preview`；浅调查显式传空图，不触发调查。
先消费全部已保存Sleep片段的聚合证明边，在既有64关系限额中选择真实唤醒关系，再以这些
关系的端点集合确定依赖线程。原main/RT预览保留，没有新增16线程限制。

图边 `end_ns` 可能已经裁剪，不能当唤醒时刻。原生预览按wakee、waker、
`source_lines=[wait_line,line]`，在原显示窗口的 `Store::wake_rows` 有序范围回查真实事件，
输出 `source_ns/target_ns=Wake.stamp`。没有实际匹配或真实时刻在窗口外时不造箭头，
`unavailable_relation_count` 与不完整状态保留。原main/RT关系仍作为观测注解保存。

依赖端点线程在相同显示窗口内用 `Store::state_rows` 二分定位，输出实际Running、Runnable、
Sleep、D、IO及缺口Unknown，不以贡献区间铺满Sleep，不枚举全部Trace／全部线程。
每线程保留原180状态限额，先固定已选择关系的真实blocked末端及可定位source Running，
再填普通样本。目标仅接受Sleep/D/IO且结束时刻等于真实wake；Unknown缺口绝不充当blocked
证明。端点显示绑定允许区间结束边界，分析范围仍为原半开语义，没有改计算。

`native-frame-preview-facts/1` 不改版本，仅预览内可选元数据：

- relation：`source_lines`、`wait_start_ns`、`source_event_id`、`target_event_id`、
  `source_anchor_status`、`target_anchor_status`（observed/unavailable）。
- preview：`coverage_complete`、`unavailable_relation_count`；保留原truncated/
  relations_truncated。浅、深预览都不会在抽样截断／缺锚点时宣称complete。
- dependency state track复用coverage的requested_ns/known_ns/unknown_ns/complete。

预览state track只保存有界events，不再把未抽样states/functions复制进保存预览；原分析事实
和函数证据仍在原位置，函数预览选择与main/RT既有事件ID保持。
Python/JS对以上事实的格式化与箭头渲染由A00负责，不在本任务重复实现。

## 源码、构建与固定候选

前像 `f9de0ccf4a21618406e5e7a4ada69e6bd6b11244eab4ff321447de1affaa8883`；
最终后像 `8cc93acbec800b429cb3820b3a16a2b9777ca697605d42d067ca0d343b04aa6c`。
全部产物：`outputs/preview-76795-20261019/author-native/`。
143源快照 `native-source-snapshot-rev3.json`：
`e5fe9db3bdf472e438123c33bd79cdc73262ff91b2e8d961394474d67cf99e81`。

- 显式隔离候选 `candidate-rev3/perfsage-preview-76795.dll`：
  `1b601871d49bea2816575b129b35f1c24ab8fa8b8f3c230a1e9f121b8464823e`。
- 同名build sidecar：
  `01783da2c016fb52e8b7665669f7096977cf3b7ccdc36dc231a44769d29376b5`。
- A00核准后真实O3/Wall/Wextra/Werror增量构建，73生产TU中1编译／72缓存命中，
  原16项smoke全部通过。内部206.213s，外层208.900s，采样进程树RSS峰值591,224,832B。
  源／头／工具／对象缓存provenance完整保留，不替换默认库。

首轮真实编译失败保留于 `build.log/build-receipt.json`：遗漏浅层调用的新增第6参数，
未生成DLL。补齐空图和浅层preview完整性门后重新停写，A00复核并授权rev3构建。
前两版源码、stop证明和完整最小patch保留，没有掩盖失败或修改冻结基线。

## 实际作者检查

- `boundary-run1`：实际包含生产 `unit_investigation.cpp` 的测试TU，以O3/Werror/UNDEBUG
  编译，并链接本候选逐SHA核验的其余72生产对象。4行为组通过：1000状态中原均匀样本会
  漏掉的第57条blocked末端、真实wake580与图裁剪575的区别、依赖五态、无状态Unknown、
  Unknown末端不能锚定、缺／窗外真实wake不伪造、缺目标显式unavailable、65关系截断和取消。
- 同一实际TU，10000无关线程下100次预览（含JSON）873,042us，输出29,523B。
  约8.73ms/次是此1000主线程状态合成输入的局部成本，不是完整Trace或4000份验收。
- `unit-run1`：显式新DLL真实完整native_unit执行、实际fact continuation恢复及预取消通过，
  2次native调用0.315s。沿原合成128ms/Sleep98.057ms/Java57us事实，根因／状态／10%门槛
  原断言不变；预览含100/200/300实际state tracks、200的Running和Sleep，全部关系目标事件
  真实存在且blocked结束等于真实wake时刻，source_lines保留，无未抽样大列冗余。
  源与脚本前后身份守卫通过，未知工作内容仍unknown/insufficient。

## 停写与等待

源码与候选已固定；作者本轮完成后只读停写。真实76795重放、独立A16和Python/JS展示接线
由A00协调，作者结果不能代替独审。真实Trace／旧报告仅只读，没有复制进测试目录。
未发布、未改默认DLL、未重启服务；本机Windows候选不等于Linux .so已经验收。
