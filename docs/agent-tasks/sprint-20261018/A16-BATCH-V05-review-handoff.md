# A16：A01窄V05/R13组合复核

## 固定输入与裁决

本次仅复核 `outputs/sprint-20261018-a01/batch-integration-prep/rev4-v05/delivery.json`：
`6d5ec102b3327ecbe447308ed81676b2515949ee136724a324b9f41f85ad5a1c`。
复用先前V05独审 `f4e1976d688a6969593ebb33a2d013128148caf5f5d9fed26a581e1be1894c97`，
保留原REV2/REV3和V05作者声明；不重跑121产物/37目标旧审，不构建、不加载DLL。

**裁决：accepted_staged。** 此单文件组合的源码接缝修复可进入后续统一集成；
不代表原生运行、完整结果相等、取消实测、sizeof/成本/ASAN或真实业务效果通过。
直接typed非有限输入域继续needs_evidence，由A00/契约owner明确，未静默扩大合法输入域。

唯一生产目标仍为 `native/unit_population.cpp`，精确base：
`5575323022ac5f53e7212680624d7e77a91999a02996f4230373ae6c2cdfb3f6`，
组合后：`df8c3b4df2df1257c118bcb7475e566a981969fa01c38ca3b9ab4312faa8a33d`。
只接受这个base的7hunk覆盖，不授权将整文件覆盖当前产品或其它在途组合。

## 实际检查与证据

独占 `check_combination.py` 实际运行exit 0，结果在 `targeted-check.json`。
4个输入delivery摘要、9个本次产物摘要、单一前后像、作者delivery/handoff stopped双绑定
均一致。7hunk逐行在内存重建与封存后像相同，没有应用补丁或重跑作者的封存命令。

源码定点核验与独立摘取原段比较：

1. **占位与重复**：保留 `seen!=end && !fingerprint.empty()`，future placeholder不进重复比较；
   首次正式验证后不存在则emplace、存在则原地赋入fingerprint和两借用指针，再按原位置capture。
   没有把之前的短路误报修复描述成消除了已发生空指针崩溃。
2. **指针寿命与比较**：verified pair仍在完成全部身份/source校验后移动；resolved_value
   构建后不变，寿命覆盖所有借用。重复条件维持fingerprint→receipt→analysis短路顺序；
   nullptr和显式null的Value指针仍不同，两者不混同。官方有限JSON路径未增加宽松准入。
3. **输出边界**：accepted_receipts借用完整原收据，最终按首次接受顺序调用原
   `legacy_startup_receipt`，保留R13摘要/逐行证据裁剪和旧字段；M03/U02/R13仍读取完整
   resolved owner，不回读receipt_index。
4. **实际typed计费链**：host_prior helper、seen预扫描/capture、M03→U02→O04→R13 completed
   阶段及outer H02原段与base逐字相同。SavedUnit新布局直接进入原
   `sizeof(pair<const string,SavedUnit>)` node_upper表达式，没有固定旧三string字节数。
   主业务accepted指针vector不冒充optional新额度；真实R13表own和一次记账次序未变。
   真实ABI sizeof、峰值与释放时点仍需新候选实测。
5. **新增重循环取消**：`index&31u==0` 的check真实位于每32项legacy投影复制之前，
   不只是检查源文件包含某字符串。原C ABI结束check与成功publish约定保持；一个单receipt
   内部复制仍保持原粒度，没有新调度/预算策略。

## actual-TU取消探针与测试准备核验

探针先包含原startup声明，wrapper先调用真正legacy投影，再在同线程置共享flag；
随后仅对包含的实际 `unit_population.cpp` 做宏替换调用点。当前组合中该投影调用位于
新增输出循环，没有其它提前投影点；先前的真函数调用在宏定义前，避免wrapper递归。

因此准备输入的96份无R13收据可以在输出复制第1份后置flag，预期下一次index32检查抛
analysis cancelled、copies==32。flag写和读取在同一线程，无std::thread/异步置旗数据竞争。
探针还准备了不取消时复制96份的结果检查；需要链接同一新候选生产对象，排除另一个
unit_population对象。**本次没有编译或执行它，copies==32只是待验证断言。**

新增Python只AST核对，13项C ABI参数展开为2+4+2+1+3+1，未collection/执行。
其native_unit.reduce为真实绑定，显式锁定当前population后像；原REV3的8193 fixture摘要
仍是 `d6f8d2c6791a8df39b0c2278610e83c09e5453abe5b6402e48ff6ed4498d8f3c`，
原3条8193/未知计数断言保留。1/N unique/duplicate成本脚本使用真实新库/源码摘要与
独立进程，记录含binding序列化的墙时、RSS及进程峰值；不是USS或4000 Trace吞吐结论，
当前没有运行或收益数字。

本轮审查工具第一次用literal_eval解析带字符串乘法的参数列表失败；仅修审查工具为
静态读取List/Tuple长度后重跑通过，未将此工具错误当作产品或作者测试失败。

## 剩余与停写

原55 C ABI/typed/ASAN、R13 5+14+8、新13项、actual-TU取消探针、完整输出/第一错误顺序、
合法长key/数值/bool及实际sizeof/局部成本均待统一新库。直接typed非有限域沿前独审
保留未决，不把官方parse会拒绝的输入称为真实用户回归，也不宣称typed验证完全等价。

本次无产品、作者、台账、冻结基线写入；没有接管R13/O04/H02算法或实施A01集成。
独占审查目录和本文经path→SHA256 manifest、delivery/本文/manifest stopped双绑定后停写，
不自动派发后续任务。
