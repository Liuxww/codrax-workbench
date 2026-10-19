# A00对WAIT-HOST-R2施工接口的窄核准

输入为原作者施工handoff `A10-R12-WAIT-HOST-R2-handoff.md`，root读取时SHA
`d634a16ad4cf1bb873e07312d46b332ec549fe4277954cefb098c86c0ee994df`。
这是进行中设计，不当封版/原生通过。原作者继续原R2任务，不新增任务或开发者。

## 可以按此实现并交精确patch

1. 保留当前不带owner输出槽的既有 `execute_unit(const Value&, const ControlView&)` 入口；
   其新增WAIT附加行为可以默认拒绝，原分析始终照常。文档按实际参数个数写，不再含混称三参。
2. 核准追加窄C++重载，输出槽类型为 `std::unique_ptr<RenderWaitHostLedger>&`。
   **显式传入且初值为null的unique_ptr是合法空输出槽**，不能因此默认拒绝；无槽的旧重载才拒绝。
   调用方已经持有未释放ledger时不得覆盖/重置它，须明确拒绝或完成已有幂等语义。
3. 核准全局内部接缝的同等owner输出策略：
   `reduce_receipts_with_wait_host(..., EvidenceMemoryReservation* completed_reservation,
   std::unique_ptr<RenderWaitHostLedger>* wait_host)`。
   `wait_host==nullptr` 表示无受控槽；非null指向空unique_ptr是合法输出位置。
   实际参数及返回值须与新头/定义/两个调用点完全一致。
4. 只有已验证原消费者**实际完成**的reservation和可信unit/reduce身份可开新ledger；
   以上重载/输出槽不授权额外额度。内部组合点用程序常量表示受控入口可以，但布尔值
   不替代真实字节/条目预缴或owner验证，不从请求JSON/保存结果接收该许可。
5. C ABI仍ABI1/现有JSON合同；实际导出入口必须走受控路径，不能只测私有函数。
   Python保持既有调用/保存编排，不新增授权或计算回退。

## 合入前必须满足的保持期与行为

- owner覆盖本次新增的native-owned Value树、原生引用副本及序列化文本同时存活期。
  Output的字段声明/析构顺序、异常退出和buffer释放都要实测；不能先销毁ledger再销毁text/tree。
  跨CABI复制后的Python/存储开销沿既有运行预算，不声称native ledger跟踪任意外部副本寿命。
- 前向声明/unique_ptr的完整类型在需要析构处必须可见；给真实受控调用者编译反例。
- ledger对象自身、owner字符串、工作集及引用文档也须在分配前核算；固定array或输出槽不等于自动获准。
- owner只认可信调用身份，错unit/global/代次不得附加或改原ref。保存的source_unit_identity只作来源审计，
  不作grant，global缺unit lineage保持unavailable。
- 新finding/cause/固定容器上限只限制可选附加，不能少算原findings/首因/影响；截断必须可见，不能标complete。
- 预取消、额度不足、异常、重复调用/释放和两种公开入口分别实测。保原R2三项反例、共享总额和旧优先级。

A00仅核准上述窄签名/生命周期边界，具体模块和公共patch由原作者完成、A01统一合入。
新保存引用文档的精确字段闭集及预算证明仍随R2封版独审；这里不声称功能已接通或已准入。
