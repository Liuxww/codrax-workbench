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
```

## 必须实现的合成测试

- `hit`：临时小代码树中命中真实符号。
- `not_found`：不存在符号，返回明确未命中且没有伪造源码。
- `no_access`：模拟无权限路径，报告仍生成且没有伪造源码。
- 连续运行两次，第二次复用索引；测试和生成目录中的诱饵符号不得命中。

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
