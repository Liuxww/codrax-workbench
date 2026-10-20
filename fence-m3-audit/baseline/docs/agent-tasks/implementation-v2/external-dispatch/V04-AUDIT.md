# V04-AUDIT：缓存写端读放大诊断与兼容反例

项目`F:\Pythonproject\PerfSage`。遵守README；本项是独立诊断与测试开发，
不是V04优化开工，不取消原RS2-4身份/事实缓存所有权和在途保护。

读D17、work-items V04、ledger G01/V04与RS2-4交接。
实际native/fact_store.cpp::Store::save、checksum_prefix与Store::load：
当前save写完后checksum_prefix重新读payload，load端有独立完整性检查。
核对真实v4格式/footer/算法/generation、临时发布/取消/失败和RS2身份元数据边界。

只写outputs/external-cooperation/V04-AUDIT/及
docs/agent-tasks/sprint-20261018/A01-V04-AUDIT-handoff.md。
禁止修改生产或暂存产品优化，不修改事实/缓存格式/校验/版本/RS2身份实现。
交可执行的独立fixture生成/字节比较/读写量观测测试和精确函数诊断，供原V04接收。
独占测试名native_cache_write_compat_v04_external.cpp与
test_cache_write_compat_v04_external.py；覆盖空/大列/元数据/截断/损坏/
取消/中途写失败/原子发布，不读取真实Trace，不创建第二缓存实现作oracle。

可执行静态/fixture元数据检查；C++构建和实际IO计数由集中窗口执行。
未执行明确prepared_not_run，不能声称逐字节一致或少读多少已实测。
输出只区分可证实额外读、需测局部成本、身份边界阻塞与建议最小改动，
不把问题存在当已完成优化。密封delivery.json和handoff后停止。
