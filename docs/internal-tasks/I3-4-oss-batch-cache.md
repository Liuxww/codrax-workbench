# I3-4：为OSS查询增加单批缓存与去重

前置：I3-3已验收。

唯一目标：实现`query_batch()`，同一帧Snapshot只读取一次，同一查询指纹只执行一次。

必须：保持输入顺序；缓存仅限当前分析批次；查询失败不影响其他查询；结果保留五态和`query_id`。

禁止：跨版本复用Trace事实；将`unsupported`缓存成`empty`；修改OSS规则结论。

验收：构造含重复查询的脱敏批次，断言底层调用次数为一；验证混合成功/失败结果完整返回。

阶段测试：由真实OSS适配器测试生成`stage3.json`，执行`verify-internal-stage --stage 3`；未PASS不得执行I4-1。
