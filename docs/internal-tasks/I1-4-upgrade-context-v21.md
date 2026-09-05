# I1-4：冻结2.1语义契约并重新验收

唯一目标：把Codax Engineering生产路径从宽松2.0升级为严格2.1，并重新生成阶段1验收产物。本任务不调用LLM、不改建议逻辑、不改前端。

必须完整读取：

```text
[PERFSAGE_ROOT]/contracts/perfsage-context.schema.json
[PERFSAGE_ROOT]/docs/data-contract-v2.1.md
[PERFSAGE_ROOT]/examples/perfsage_context_internal.json
```

必须完成：

1. 生产输出`schema_version`固定为`2.1`；不得复制2.0 Schema或在内网维护第二份契约。
2. 每条正式根因必须包含独立`context`和`context.availability`。
3. `available/empty/unsupported/not_extracted/error`严格遵循语义文档；缺失值不得写0，`empty`必须显式提供空值。
4. `frame_func_info`只表示主线程和渲染线程的真实Trace可见函数；不得新增`trace_point`或阻塞线程`executing_function`。
5. `cpu_load`从内部us转换为ms；`mean_supply`保持0至1。
6. 修复所有JSON/平铺列冲突路径：PerfSage只读取JSON，冲突必须报错，旧列不得覆盖。
7. 使用真实生产构造函数生成`formal_top3/empty/fallback_only/codrax_validated`四个脱敏用例，更新`stage1.json`。
8. 增加反例测试：rank不连续、available无数据、not_extracted携带数据、cpu_load未转ms、同一root_cause_id映射多个category，必须失败。
9. 对真实生产路径生成的脱敏批数据运行`python [PERFSAGE_ROOT]/run.py validate-context <file>`，必须返回PASS后才允许调用LLM。

验收命令：

```powershell
python [PERFSAGE_ROOT]/run.py verify-internal-stage `
  --stage 1 `
  --artifacts [INTERNAL_ROOT]/artifacts/perfsage-acceptance
```

完成条件：内部相关测试通过；新版`stage1.json`的四个上下文均为2.1；黑盒验收PASS；输出修改文件、真实生产入口、测试命令和退出码。禁止人工修改`stage1.json`获得PASS。
