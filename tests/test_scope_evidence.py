from perfsage.scope_evidence import compact_evidence, evidence_metrics
from perfsage.scoped_preview import issues, problem_focus


def test_detail_count_headers_distinguish_calls_from_waits():
    from perfsage.scoped_preview import evidence_tables
    pair=dict(frame_key='trace-1::frame-8',target={'total_ms':40,'duration_ms':40,'count':8,'mean_ms':5},
              baseline={'total_ms':10,'duration_ms':10,'count':2,'mean_ms':5})
    call=evidence_tables({'change_evidence':{'example_pairs':[pair]}},'difference')
    wait=evidence_tables({'wait_change_evidence':{'example_pairs':[pair]}},'difference')
    assert '目标函数调用次数' in call and '基线函数调用次数' in call
    assert '目标阻塞次数' in wait and '基线阻塞次数' in wait
    assert '不是丢帧数' not in call+wait
    assert '不等于可优化收益' not in call+wait
    assert '<th>目标次数</th>' not in call+wait
    assert '<span title="trace-1::frame-8">frame-8</span>' in call


def test_summary_uses_all_pairs_and_pairwise_deltas_not_capped_examples():
    pairs = [dict(target={'total_ms': t}, baseline={'total_ms': b})
             for t, b in [(20, 2), (100, 9), (21, 10)]]
    problem = dict(change_evidence={'kind': 'slower_calls', 'example_pairs': pairs[:1]},
                   evidence=[dict(frame_key=str(i), explanation=p) for i, p in enumerate(pairs)])
    # Duplicate storage of one frame cannot bias the median.
    problem['evidence'] += [problem['evidence'][0]]
    row = evidence_metrics(problem)[0]
    assert (row['target'], row['baseline'], row['delta'], row['pair_count']) == (21, 9, 18, 3)
    for headline in (False,True):
        rendered=compact_evidence(problem,headline=headline)
        assert '对帧' not in rendered and '中位数' not in rendered and '已核查' not in rendered
    assert '--bar-width' not in compact_evidence(problem)


def test_issue_table_has_uniform_type_and_no_spark_bars():
    from perfsage.scoped_preview import EVIDENCE_STYLE
    assert '.evidence-value:before' not in EVIDENCE_STYLE
    assert '.scope-issues .impact-value{font-size:inherit;font-weight:700;color:#b34c3f' in EVIDENCE_STYLE
    assert '.scope-issues table :is(th,td,span,b,strong,small,em,summary,div,p,a){font-size:inherit}' in EVIDENCE_STYLE


def test_missing_state_and_baseline_are_not_filled_with_zero():
    p = dict(wait_change_evidence={'kind': 'runnable_increase', 'example_pairs': [dict(
        target={'duration_ms': 90, 'states_ms': {'runnable': 60}}, baseline={'duration_ms': 8})]})
    rows = evidence_metrics(p)
    assert rows[0]['label'] == '等待CPU'
    assert rows[0]['target'] == 60 and rows[0]['baseline'] is None and rows[0]['delta'] is None
    assert rows[1]['delta'] == 82
    html = compact_evidence(p)
    assert '>—</b>' in html and '>+82<' in html


def test_full_explanation_is_in_details_and_focus_contains_only_key_numbers():
    import re
    p = dict(title='Worker等待CPU增加', impact={'affected_frames': 2},
             wait_cause_evidence={'summary': '详细推理证据与分析。'},
             wait_change_evidence={'kind': 'runnable_increase', 'example_pairs': [dict(
                 target={'duration_ms': 90, 'count': 1, 'states_ms': {'runnable': 60}},
                 baseline={'duration_ms': 8, 'count': 1, 'states_ms': {'runnable': 3}},
                 state_delta_ms={'runnable': 57})]})
    html = issues([p], 'difference')
    details = re.findall(r'<details\b.*?</details>', html, flags=re.S)
    assert all('详细推理证据与分析' not in d for d in details)
    assert any('逐帧对比' in d for d in details)
    visible = re.sub(r'<details\b.*?</details>', '', html, flags=re.S)
    assert '详细推理证据与分析' not in visible and '+57' in visible
    focus = problem_focus([p])
    assert '+57' in focus and '详细推理证据与分析' not in focus
