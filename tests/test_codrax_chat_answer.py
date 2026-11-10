import pytest

from perfsage.workbench import codrax_inquiry as inquiry
from perfsage.workbench.contracts import WorkbenchError


def report(tmp_path, answer):
    path = tmp_path / 'answer.md'
    path.write_text('# 问题\n\n```text codrax-user-request\n重复的原始问题\n```\n'
                    '\n## 运行时附件\nprivate attachment\n\n# 回答\n\n' + answer, 'utf-8')
    return path


def test_compact_generated_appendices_before_enforcing_reply_budget(tmp_path):
    body = ('## 结论\n原根因名称，影响 7.000ms。\n\n## 关键证据\nTrace [E1]：线程123，窗口 [166,166.5)。\n\n'
            '## 未知项\n调度缺失，不能判断阻塞；转换不完整。\n\n')
    path = report(tmp_path, body + '## Trace 因果投影\n图示\n\n## 因果投影关键指标\n重复指标\n\n'
                  '## 下一步\n机器生成的操作清单\n\n## 因果投影明细(逐节点完整属性)\n'
                  + 'node=private-detail\n' * 1000 + '\n## 证据索引\n' + 'E123: index-entry\n' * 10000)
    original = path.read_bytes()
    assert inquiry._answer(path) == body.strip()
    assert path.read_bytes() == original


@pytest.mark.parametrize('title', ['证据索引 — trace-a', 'Evidence index – trace-a',
                                 '因果投影明细（逐节点完整属性）', 'Trace causal projection'])
def test_omission_stops_at_next_narrative_chapter(tmp_path, title):
    answer = inquiry._answer(report(tmp_path, '结论保留。\n\n## ' + title + '\n省略内容\n### E1\n省略属性\n'
                                   '\n## 未知项\n证据不足，仍需核验。'))
    assert '结论保留' in answer and '证据不足，仍需核验' in answer
    assert '省略内容' not in answer and '省略属性' not in answer
    assert '重复的原始问题' not in answer and 'private attachment' not in answer


def test_fenced_evidence_and_model_authored_lookalike_sections_are_preserved(tmp_path):
    body = ('Trace [1]：\n```text\n## 证据索引\nworker-123 [001] .... 166.0: sched_switch\n```\n'
            '~~~json\n{"heading":"## Trace 因果投影"}\n~~~\n'
            '### Trace 因果投影\n这是正文解释，Running 7ms。\n数组 values[1]。')
    assert inquiry._answer(report(tmp_path, body)) == body


@pytest.mark.parametrize('disclosure', ['**说明**：\n\n- 部分结果截断。',
                                     '**引用**：Trace 原始记录。', '> 转换不完整，缺失不能证明未发生。',
                                     '### 限制说明\n调度证据缺失。'])
def test_trailing_disclosures_survive_omitted_audit_chapters(tmp_path, disclosure):
    result = inquiry._answer(report(tmp_path, '有效结论。\n\n## 证据索引\n- E1: private index\n\n' + disclosure))
    assert disclosure in result and 'private index' not in result


def test_fact_comparison_appendix_does_not_reintroduce_bulk_blockquotes(tmp_path):
    result = inquiry._answer(report(tmp_path, '有效结论。\n\n## 证据索引\n索引\n'
                                   '#### 证据事实对照\n> 重复指标\n> 重复属性\n'
                                   '\n## 未知项\n无法确认因果。'))
    assert '重复指标' not in result and '重复属性' not in result
    assert '无法确认因果' in result


def test_disclosure_does_not_reintroduce_following_raw_tables(tmp_path):
    body = ('有效结论。\n\n## 证据索引\n- E1: index\n\n'
            '**说明**：\n\n- 解析不完整，不能判断阻塞。\n\n'
            '| CPU | 原始明细 |\n|---|---|\n' + '| CPU0 | raw-detail |\n' * 4000)
    result = inquiry._answer(report(tmp_path, body))
    assert '解析不完整，不能判断阻塞' in result
    assert 'raw-detail' not in result and '| CPU |' not in result


def test_raw_location_annotations_are_omitted_but_numbers_in_evidence_stay(tmp_path):
    body = ('线程123在166.0s有事件（源码行726079），耗时7.000ms，源码行分别为12与34。\n'
            '```text\n源码行123：literal evidence\n```')
    # The public guard is checked separately; this asserts the projection is
    # lossless for literal code and analysis values, not locator annotations.
    result = inquiry._compact_answer(body)
    assert '（源码行726079）' not in result and '源码行分别为12与34' not in result
    assert '线程123在166.0s' in result and '7.000ms' in result
    assert '```text\n源码行123：literal evidence\n```' in result


def test_disclosure_keeps_warning_but_omits_data_file_locators(tmp_path):
    result = inquiry._answer(report(tmp_path, '有效结论。\n\n## 证据索引\n- E1\n\n'
                                   '> 不保证解析完整。（样例行123@166.0s，捕获 "G:\\codrax_test\\case\\trace.ftrace"）；'
                                   '查询 G:\\codrax_test\\case\\trace-query-result.json 未完整。'))
    assert '不保证解析完整' in result and '未完整' in result
    assert 'G:' not in result and '样例行123' not in result


def test_omitting_data_locators_does_not_hide_protected_config_paths(tmp_path):
    with pytest.raises(WorkbenchError):
        inquiry._answer(report(tmp_path, '有效结论。\n\n## 证据索引\n- E1\n\n'
                              '**说明**：G:\\private\\deployment.json'))


def test_user_authored_next_steps_are_preserved(tmp_path):
    body = '## 下一步\n请核实线程123的唤醒链。'
    assert inquiry._answer(report(tmp_path, body)) == body


def test_real_trace_business_identifier_does_not_become_ai_role(tmp_path):
    body = ('### 实际证据\n- **H:PageRouterManager::RunPage** — 166.019416–166.067153 秒，'
            '窗口内总耗时 47.739583 毫秒，自身耗时仅 0.00833300001 毫秒；'
            '唯一直接子区间是 MainMapPage 加载，路由环节本身几乎不消耗时间。\n'
            '### 未知项\n没有线程调度状态分解，不能证明一直在运行。')
    assert inquiry._answer(report(tmp_path, body)) == body


def test_negative_application_code_provenance_and_top_level_caveats_survive(tmp_path):
    body = ('- **源码可对照性** — 所有结论均来自附加 Trace 的事件与打点观测；'
            '当前代码库与本次采集无交集，无法核对标签背后的实际实现。\n'
            '> 来源边界：以上数字属于运行时观测而非当前源码事实；转换不完整。\n'
            '> Trace 查询读取未完整：查询 G:\\codrax_test\\case\\trace.ftrace 仅展示 40 项，'
            '共 9080 项；原件及源码的读取义务仍单独判断。')
    answer = inquiry._answer(report(tmp_path, body))
    assert '业务代码可对照性' in answer and '与本次采集无交集' in answer
    assert '运行时观测而非当前业务代码事实' in answer and '转换不完整' in answer
    assert '仅展示 40 项，共 9080 项' in answer
    assert 'G:' not in answer and '读取义务' not in answer


@pytest.mark.parametrize('body', [
    '- **源码可对照性** — codrax 内部源码没有对应证据。',
    '> 转换不完整；G:\\private\\deployment.json',
    '> 来源边界：codrax 源码事实未提供。',
])
def test_provenance_projection_keeps_platform_claims_and_private_paths_blocked(tmp_path, body):
    with pytest.raises(WorkbenchError):
        inquiry._answer(report(tmp_path, body))


def test_generated_measurement_rows_are_omitted_but_explanations_stay(tmp_path):
    body = ('### 实际证据\nMainMapPage 加载；路由环节耗时 7ms。\n\n'
            '**investigation-context.ftrace · CPU频率时序**\n\n'
            '原始来源：G:\\data\\trace.ftrace；查询来源版本：strong:123；实际查询窗：[166,166.5) s\n\n'
            '| CPU | 起点 | 频率 |\n| --- | --- | --- |\n'
            + '| CPU0 | 166.001 | 1400000 |\n' * 4000
            + '\n未观测到目标运行切片，不能认定目标被限频。\n\n'
            '### 未知项\n调度缺失，转换不完整。\n'
            '| 已确认 | 7ms |\n| --- | --- |\n| 业务耗时 | 7ms |')
    path = report(tmp_path, body)
    original = path.read_bytes()
    answer = inquiry._answer(path)
    assert 'MainMapPage 加载；路由环节耗时 7ms' in answer
    assert '| CPU0 |' not in answer and 'strong:123' not in answer
    assert '未观测到目标运行切片，不能认定目标被限频' in answer
    assert '调度缺失，转换不完整' in answer and '| 业务耗时 | 7ms |' in answer
    assert path.read_bytes() == original


def test_authored_and_fenced_measurement_lookalikes_are_preserved(tmp_path):
    body = ('**trace.ftrace · CPU频率时序**\n\n正文表格没有来源回执。\n'
            '| CPU | 频率 |\n| --- | --- |\n| CPU0 | 1400000 |\n'
            '```text\n**trace.ftrace · CPU频率时序**\n\n'
            '原始来源：trace.ftrace；查询来源版本：strong:123；实际查询窗：[166,166.5) s\n\n'
            '| CPU | 频率 |\n| --- | --- |\n| CPU0 | 1400000 |\n```')
    assert inquiry._answer(report(tmp_path, body)) == body


def test_measurement_scope_ends_before_fenced_authored_evidence(tmp_path):
    body = ('**trace.ftrace · CPU频率时序**\n\n'
            'Original source: trace.ftrace; query source version: strong:123; actual query window: [166,166.5) s\n\n'
            '| CPU | frequency |\n| --- | --- |\n| CPU0 | 1400000 |\n'
            '```text\nliteral evidence\n```\n'
            '| 业务证据 | 7ms |\n| --- | --- |\n| 已确认 | 7ms |')
    answer = inquiry._answer(report(tmp_path, body))
    assert '| CPU0 |' not in answer
    assert '```text\nliteral evidence\n```' in answer and '| 已确认 | 7ms |' in answer


def test_oversized_narrative_still_fails_without_silent_truncation(tmp_path):
    with pytest.raises(WorkbenchError) as error:
        inquiry._answer(report(tmp_path, '## 结论\n' + '完整正文' * 10000))
    assert error.value.code == 'codrax_incomplete'
    assert '正文超过' in error.value.message


def test_retained_private_claims_still_fail_existing_public_guard(tmp_path):
    with pytest.raises(WorkbenchError):
        inquiry._answer(report(tmp_path, 'codrax 内部架构使用 Python 和 SQLite。\n'
                              '## 证据索引\n无关附录。'))


def test_reply_with_only_question_or_appendices_is_not_a_completed_answer(tmp_path):
    with pytest.raises(WorkbenchError) as error:
        inquiry._answer(report(tmp_path, '## 问题\n重复问题\n\n## 证据索引\n只有索引。'))
    assert error.value.code == 'codrax_incomplete'
