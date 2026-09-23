from perfsage.scoped_preview import problem_focus, _focus_problems


def finding(trial, start, end):
    return dict(problem_id=str(trial)+'-'+str(start), title='异常区间：decode增加 10 ms',
        scope=dict(test_scene_name='case',atom_scene_operation='open',test_scene_trial_id=trial),
        impact=dict(affected_frames=1, affected_frame_keys=[str(trial)+'-'+str(start)]),
        interval_trace_evidence=dict(trial=trial,start_ms=start,end_ms=end),
        operation_comparison=dict(basis='interval_population',metrics=[dict(label='decode',unit='ms',
            target_values=[20],baseline_values=[10])]))


def test_focus_names_trial_and_exact_operation_relative_interval():
    html=problem_focus([finding('trial<1>',125,260)])
    assert 'case · open · 执行 trial&lt;1&gt; · 目标操作开始后 125～260 ms' in html
    assert 'trial<1>' not in html


def test_equal_titles_keep_distinct_intervals_with_three_per_page():
    rows=[finding('1',100,200),finding('1',300,400),finding('2',100,200),finding('3',500,600)]
    assert len(_focus_problems(rows))==4
    html=problem_focus(rows)
    assert html.count('class="focus-finding"')==4
    assert html.count('data-focus-page="0"')==3
    assert 'data-focus-page="1" hidden' in html
    assert '执行 1 · 目标操作开始后 100～200 ms' in html
    assert '执行 1 · 目标操作开始后 300～400 ms' in html
    assert '执行 2 · 目标操作开始后 100～200 ms' in html
