# 报告校验失败隔离与局部补交

目标：一个帧的 perfsage_context 不合格，不中断其他帧，不重新读取整批上游缓存。
原有字段不变，不新增 analysis_id，不重做 R1/Provider 适配。

## 1. 先确认入口

正式入口使用 `FrameReportService.from_config(...)` 后调用 `generate(frame_df, ...)`。
报告入口默认 `report.context_validation_mode=continue`。原始数据先提交到本地 SQLite，
再逐条严格校验；不合格帧只保留可独立读取的基础信息，禁止送给模型、代码检索或收益计算。
部分根因字段出错时该帧的建议暂不生成，不得把投影后的基础信息伪装成修正后的契约。

如果 Engineering 在 generate 前自行调用 `validate_perfsage_context` 或严格的
`FrameDataAdapter.build` 并抛出异常，仍然会提前终止。报告路径不应在这些外置检查失败后重跑；
把原始行交给 generate，由 PerfSage 隔离。专项适配验收继续严格失败，不得关闭测试门禁。

## 2. 配置由 PerfSage 管理

在 `config/perfsage.local.json` 的 `report` 中设置或沿用默认值：

```json
{
  "context_validation_mode": "continue",
  "recovery_batch_size": 32,
  "state_path": ""
}
```

空 state_path 表示与输出 HTML 同目录、同名的 `.state.sqlite3`。同一报告任务使用同一路径；
不同版本对比任务使用不同报告输出路径。它保存真实数据，按本机涉密数据管理，不外发。
不需要工程额外配置数据库路径。一次只允许一个生成任务写同一报告路径。

每完成一批就保存并更新 HTML；诊断写入同名 `.diagnostics.json`。
控制台日志和诊断文件记录输入行数、处理成功、数据待修正、分析失败和待处理数量。
前端不展示校验失败横幅、错误明细或帧内失败提示，直接展示可用结果。
“处理成功”不代表模型精炼成功或保证有建议，模型状态仍看其原有诊断。

## 3. 修复时只补交失败记录

```python
service = FrameReportService.from_config(trace_context_provider=trace_provider)
service.repair_frames(corrected_frame_df)
```

corrected_frame_df 是修正后的完整原始行，包含原有 perfsage_context；通过原有帧键匹配。
已经完成的帧不能通过 repair_frames 修改，防止误覆盖。帧身份本身缺失或重复时，
从控制台日志或诊断文件取 record_id，明确替换某条隔离记录：

```python
service.repair_frames(replacements={"unidentified:2": corrected_row})
```

record_id 仅是恢复记录定位符，不是新业务字段，无需加入 perfsage_context。
补交成功后直接重用原操作级分析结果和成功建议批次，只重新分析未完成记录。
如果修正会改变操作级统计所依据的原始数据，需要重新提供相应操作数据，不能把旧统计当成更新后的结果。

## 4. 续跑或只刷新模板

```python
service.resume()                 # 从本地已接收数据继续，不调用 operation_context_provider
service.render_saved_report()    # 仅刷新 HTML；不校验、不检索、不调用模型
```

也可以在 PerfSage 目录执行：

```console
python scripts/resume_report.py
python scripts/resume_report.py --render-only
python scripts/resume_report.py --repair local_corrected_rows.json
```

修正文件形如 `{"rows": [完整原始行], "replacements": {}}`；可选 `--config PATH`。
需要 Trace 补查时增加 `--provider-module 已有适配模块`，复用原 create_trace_context_provider 工厂。

输入内容、分析配置或 PerfSage 分析代码/知识资源改变时，相关缓存需要失效。
原先成功批次中一条已成功数据发生变更，generate 最多重算包含它的批次；
补交原先失败的帧不重算原先成功的批次。只改模板走 render_saved_report 即可。
外部源码在原路径发生变化不会被自动全文扫描识别：刷新源码索引后，应显式发起重新分析（使用新报告状态路径）。

## 5. 分步验收（不得修改测试来通过）

1. 外部回归：`python -m pytest tests/test_report_recovery.py tests/test_report_service.py tests/test_contract_v21.py -q`。
2. 使用实际失败数据直接调用 generate，证明报告生成；核对每条隔离记录的帧键、JSON 字段路径、规则和修正方法。不得用构造数据代替内部验收。
3. 数量对账：输入条数=已处理+数据待修正+分析失败+待处理；输入丢帧数不能因建议校验失败减少。重复/无身份行会隔离，基础明细可见数量单独说明。
4. 人工修正一个真实失败帧后 repair_frames；核对 report_analysis_batch 日志，只包含这次待补处理的数据；已完成帧不重新调用模型。
5. 重启 Python 后 resume，确认没有调用操作 Provider 或重新读取上游缓存；只模板更新执行 render_saved_report，确认模型、Provider 调用均为零。
6. 在隔离测试环境中中断一次执行，再 resume，确认已提交批次保留。真实数据从上游获取，不可构造“已完成”状态。

某项没有合适真实样本时标记未覆盖并报告用户，禁止宣称已经通过。
整体输入不可读取、SQLite/HTML无法写入仍需明确报错；不能用空报告伪装成功。
