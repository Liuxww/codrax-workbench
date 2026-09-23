import re
from perfsage.operation_timeline import build_trial, timeline


def frame(stamp, duration=8, jank=False, trial='1', end=10000, name='draw'):
    return dict(test_case_execution_id=trial, frame_id=str(stamp), frame_start_time_us=stamp*1000,
                frame_duration_ms=duration, function_name=name, process_name='app',
                _operation_start=0, _operation_end=end*1000, _jank=jank)


def event(stamp, kind='click', owner='app', trial='1'):
    return dict(test_case_execution_id=trial, event_start_time_us=stamp*1000,
                event_end_time_us=None, event_type=kind, thread_name=owner)


def test_trial_timeline_order_uses_jank_delta_then_target_count():
    populations = [('a-small', 3, 1), ('b-improved', 1, 3), ('c-large', 5, 3),
                   ('d-worst', 4, 0), ('e-tied', 5, 3), ('f-baseline-only', 0, 4)]
    sides = {side: [frame(i*150, 120, True, trial=trial)
                    for trial, target, baseline in populations
                    for i in range(target if side=='target' else baseline)]
             for side in ('target', 'baseline')}
    # Normal frames must not increase the ranking's jank count.
    sides['target'] += [frame(2000+i*16, trial='a-small') for i in range(20)]
    pattern = r'class="timeline-heading"><strong>(.*?)</strong>'
    html = timeline(sides)
    assert re.findall(pattern, html) == ['d-worst', 'c-large', 'e-tied', 'a-small', 'b-improved', 'f-baseline-only']
    assert '目标 0 帧｜基线 4 帧' in html
    single = timeline({'target': sides['target']})
    assert re.findall(pattern, single) == ['c-large', 'e-tied', 'd-worst', 'a-small', 'b-improved']
    assert '基线 — 帧' in single


def test_delayed_event_aligns_locally_without_hiding_overview_delay():
    target = [frame(8100, 120, True)]
    baseline = [frame(5100)]
    model = build_trial(target, baseline, [event(8000)], [event(5000)])
    window = model['windows'][0]
    assert window['segment']['aligned']
    assert window['segment']['start']==8000 and window['segment']['baseline_start']==5000
    assert window['start']==100
    assert window['baseline_rows'][0]['_t']==5100
    html = timeline(dict(target=target, baseline=baseline),
                    dict(target=[event(8000)], baseline=[event(5000)]))
    assert '目标 8000.00 ms / 基线 5000.00 ms' in html
    positions = re.findall(r'class="difference-window"[^>]* x="([\d.]+)"', html)
    assert len(positions)==2 and float(positions[0])>float(positions[1])


def test_shifted_normal_work_does_not_create_false_highlight():
    target = [frame(8100+i, 40) for i in range(4)]+[frame(5100+i) for i in range(4)]
    baseline = [frame(5100+i, 40) for i in range(4)]+[frame(8100+i) for i in range(4)]
    model = build_trial(target, baseline, [event(8000)], [event(5000)])
    assert not model['windows']  # same workload moved with the event, not a regression


def test_missing_or_extra_events_keep_relative_operation_reference():
    model = build_trial([frame(8100,120,True)], [frame(8100)],
                        [event(8000)], [event(3000), event(8000)])
    assert not model['windows'][0]['segment']['aligned']
    assert len(model['windows'][0]['baseline_rows'])==1
    assert model['windows'][0]['segment']['comparison_basis']=='operation_relative_interval'


def test_click_and_swipe_counts_are_separate_and_lifecycle_context_must_match():
    te = [event(100,'resume'), event(1000), event(2000,'swipe'), event(8000)]
    be = [event(100,'resume'), event(500), event(1000,'swipe'), event(5000)]
    model = build_trial([frame(8100,120,True)], [frame(5100)], te, be)
    assert model['windows'][0]['segment']['label']=='第2次点击'
    assert model['windows'][0]['segment']['aligned']
    # Same click ordinal, but a different lifecycle phase cannot be compared.
    be[0] = event(100,'pause')
    model = build_trial([frame(8100,120,True)], [frame(5100)], te, be)
    assert not model['windows'][0]['segment']['aligned']


def test_lifecycle_boundary_splits_click_interval_and_prevents_cross_phase_data():
    te = [event(1000), event(3000,'resume')]
    be = [event(500), event(2000,'resume')]
    model = build_trial([frame(3100,120,True)], [frame(2100),frame(1900,80)], te, be)
    window = model['windows'][0]
    assert window['segment']['label']=='第1次生命周期 Resume'
    assert [row['_t'] for row in window['baseline_rows']]==[2100]


def test_ambiguous_event_ownership_or_timestamps_does_not_force_alignment():
    for te, be in (([event(1000,owner='other')], [event(1000,owner='other')]),
                   ([event(1000),event(1000)], [event(1000),event(1000)])):
        model = build_trial([frame(1100,120,True)], [frame(1100)], te, be)
        assert not model['windows'][0]['segment']['aligned']


def test_each_execution_has_own_broken_scale_and_preserves_real_durations():
    target = [frame(100,120,True,end=30000), frame(100,120,True,trial='2',end=1000)]
    baseline = [frame(100,end=10000), frame(100,trial='2',end=800)]
    html = timeline(dict(target=target, baseline=baseline))
    first, second = html.split('<section class="timeline-trial trial-block">')[1:]
    assert '30000.00 ms' in first and '1000.00 ms' in second
    assert '30000.00 ms' not in second
    widths = re.findall(r'class="timeline-extent"[^>]*width="([\d.]+)"', first)
    from perfsage.timeline_axis import TimeAxis
    axis=TimeAxis(0,30000,[(100,220),(100,108)])
    assert abs(float(widths[0])-(axis.x(30000)-105))<.01
    assert abs(float(widths[1])-(axis.x(10000)-105))<.01
    assert '折叠 29760.00 ms' in first


def test_single_dataset_keeps_target_and_no_fabricated_comparison():
    model = build_trial([frame(100,120,True)], [])
    assert model['windows'][0]['baseline_rows']==[]
    html = timeline(dict(target=[frame(100,120,True)]))
    assert '无可靠基线对齐' in html and '基线 — 帧' in html


def test_density_is_bounded_and_jank_does_not_recolor_all_normal_frames():
    rows = [frame(i*16,120 if i%3000==0 else 8,i%3000==0,end=1600000) for i in range(100000)]
    html = timeline(dict(target=rows))
    assert html.count('class="timeline-density"')<=80
    assert html.count('class="timeline-jank-count"')<=80
    assert html.count('data-timeline-panel=')<=3
    assert len(html)<200000
    assert 'fill="#aab8c8"' in html and '目标 34 帧' in html


def test_event_marks_are_bounded_even_with_many_interactions():
    events = [event(i) for i in range(10000)]
    html = timeline(dict(target=[frame(1)]), dict(target=events))
    assert html.count('class="timeline-event"')<=81
    assert '个事件' in html


def test_only_one_detail_is_initially_visible_and_names_are_escaped():
    rows = [frame(t,120,True,name='<script>') for t in (100,5000,9000)]
    html = timeline(dict(target=rows))
    assert html.count('data-timeline-panel=')==3
    assert len(re.findall(r'data-timeline-panel="\d+" hidden', html))==2
    assert '&lt;script&gt;' in html and '<script>' not in html
