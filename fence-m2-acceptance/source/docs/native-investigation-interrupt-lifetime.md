# investigate_scopes 中断事实生命周期修复（2026-10-16）

`native/unit_investigation.cpp` 中原有的中断名称扫描使用
`value_array(condition ? *metadata : Value::array())` 作为范围表达式。
条件表达式产生临时 `Value`，`value_array` 返回其中数组的引用；在 C++17 下，
临时对象在进入循环前已销毁。后续遍历是未定义行为，可能表现为
`native unit stage=investigate_scopes: value type mismatch`、容器错误或崩溃。

该扫描只填写一个没有消费者的局部 map。本次删除这段扫描，继续使用
`EvidencePacket::interrupt_values` 中已经测量的有序中断事实，不增加数组复制。
不修改 `Value::at` 的类型约束，不将异常转换为空证据，不变更 ABI、事实格式、
根因优先级、首条根因、统计口径或 Python 计算边界；既有类图不增加组件。

## 验证

- 原生完整候选构建及标准六组 smoke 通过。候选位于
  `outputs/investigate-lifetime/perfsage_intervals.dll`，源码和头文件摘要记录在
  同目录的 `.dll.build.json`。首次构建因其他工作修改来源文件触发快照门禁，
  重新校验当前源码后成功；没有覆盖其他修改。
- 新增 `tests/native_investigation_interrupt_lifetime.cpp`，通过实际
  `make_scope_queries -> measure_scopes -> investigate_scopes` 路径验证：
  缺少中断族、空数组、单条和 256 条中断记录；每种重复调查三次。
  核对输出保留、精确中断耗时、未知证据不转为零、源 metadata 不被修改。
  测试以完整候选的 43 个原生对象链接执行，通过。
- 在独立输出目录恢复修复前的循环后，普通 O3 构建未稳定重现错误。
  对调查模块及测试入口启用 AddressSanitizer（O0，其他原生对象沿用候选），
  修复前明确报告 `stack-use-after-scope`，修复后通过。
  完整输出保存在 `outputs/investigate-lifetime/asan-regression-result.json`。
  Windows 混合链接使用 `_DISABLE_STL_ANNOTATION` 保持 STL 注解配置一致；
  这不是完整内核的 sanitizer 或泄漏验收。

未使用真实 Trace，未重放用户原始失败输入；因此不把源码缺陷及合成复现
宣称为已排除该输入中的所有潜在类型错误。未替换生产默认 DLL、重启服务、
恢复任务或修改冻结测试输出。已有进程仍需由部署流程加载修复后的构建。
