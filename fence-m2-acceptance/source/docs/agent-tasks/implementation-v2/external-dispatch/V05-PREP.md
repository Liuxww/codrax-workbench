# V05-PREP：收据归并副本专项候选

项目`F:\Pythonproject\PerfSage`。遵守README；只做V05可提前私有候选，
V01基线及稳定源码实际原生验收仍是正式完成前置。

实际native/unit_population.cpp::operation_analysis::reduce_receipts：
读取read_verified_receipt后的outcome/resolved_value/receipt/analysis/seen大型Value。
先逐对象标所有权/借用生存期和每次复制；只优化这层通用验证/消费循环的副本。
H02/O04/R13也有精确公共hook，不接管其检测器、host reservation、附件或语义。

只写outputs/external-cooperation/V05-PREP/与
docs/agent-tasks/sprint-20261018/A01-V05-PREP-handoff.md。
unit_population.cpp仅staged函数片段补丁，公共装配仍铸核；不整文件覆盖。
独占测试native_receipt_lifetime_v05_external.cpp与
test_receipt_lifetime_v05_external.py。旧新完整输出、拒绝顺序、冲突/重复/
坏摘要/错source/取消/缺人口均准备对照，不重生成冻结基线。

借用必须绑定校验通过的实际对象生命周期，不从裁剪后的receipt_index取业务数据；
不能提前释放后悬空、不改排序/去重规则、不省略全人口、不改预算裁剪语义。
最终结果自身大小仍线性，不把临时复制下降冒作总内存常量。
交真实调用补丁、生命周期证明、局部规模曲线采样命令，实际内存与原生测试待集中执行。
禁止构建/默认库变更；密封delivery.json及handoff后停止。
