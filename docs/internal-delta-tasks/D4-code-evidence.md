# D4：大代码仓检索与源码证据

## 本任务目标

接入可复用代码索引；有代码时提供真实锚点，无代码或无权限时安全回退。

## 只阅读这些资料

- `docs/code-index.md`
- `docs/code-level-evaluation.md`
- `docs/android16-aosp-source-evidence.md`
- `src/perfsage/code_workspace.py`
- 当前文件

## 执行提示词

```text
只执行 D4。允许配置一个或多个高层源码路径。索引必须持久化并按源码变化增量复用，跳过 tests/test、out/build、generated、third_party 等无关或生成目录。查询使用 category、trace 点位对应的 function_name、frame_func_info、线程和证据关键词缩小范围，绝不把全量 framework 灌给模型。内部命中时只返回真实文件、符号、窄行范围；未命中或无权限时明确状态并使用 PerfSage/AOSP 机制级依据，严禁伪造内部路径、符号或代码。不得把内部源码内容写入验收 JSON。

必须原样保留PerfSage责任归属门禁：AOSP源码首先是机制参考，不因category或专家分支命中而成为修改点。只有`code_ownership.owner=android_system`且`aosp_code_change_allowed=true`才允许生成AOSP `code_changes`。高负载只有`UI_Measure`、`RT_DrawFrame`等阶段映射名时，归属`application_or_product`，在应用/产品代码定位复杂布局、数据绑定、无效刷新或绘制工作，不输出Framework修改点。不得为提高代码级输出率修改测试数据、伪造系统函数或删除该门禁。
```

## 必须实现的合成测试

- `hit`：临时小代码树中命中真实符号。
- `not_found`：不存在符号，返回明确未命中且没有伪造源码。
- `no_access`：模拟无权限路径，报告仍生成且没有伪造源码。
- 连续运行两次，第二次复用索引；测试和生成目录中的诱饵符号不得命中。
- 应用高负载：输入`phase_high_load + UI_Measure`，必须有机制参考但`code_changes=[]`、责任层为应用/产品侧。
- 系统锚点：输入包含真实`android.view.ViewRootImpl.performMeasure`符号时，才允许AOSP参考修改点。

```json
{
  "gate":"D4","production_entry_invoked":true,"synthetic_data_only":true,
  "index_reused":true,"tests_and_generated_skipped":true,
  "cases":[
    {"name":"hit","real_path_and_symbol":true},
    {"name":"not_found","fabricated_source":false},
    {"name":"no_access","fabricated_source":false}
  ]
}
```

## 门禁

```powershell
python ..\PerfSage\scripts\run_internal_delta_gate.py --gate D4 --artifact .\artifacts\perfsage-delta\D4.json
```

通过标准：退出码 0；三种路径和索引复用均通过；验收文件不含源码正文；通过后停止。
