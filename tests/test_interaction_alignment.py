import pytest
from perfsage.interaction_alignment import InteractionFrameMatcher


def frame(name, time, **extras):
    return dict(app_name='app', test_scene_name='case', test_scene_trial_id='trial-1',
        operation_ordinal=1, process_name='app.main', trace_path_id='trace', function_name=name,
        kernel_time=time, function_cost=20, **extras)


def event(time, kind='click', **extras):
    row = dict(app_name='app', test_scene_name='case', test_scene_trial_id='trial-1',
        operation_ordinal=1, thread_name='app.main', timestamp=time, status='input', type=kind)
    row.update(extras)
    return row


def test_separate_ordinals_thread_filter_and_strict_predecessor():
    m = InteractionFrameMatcher()
    rows, diag = m.annotate([frame('a', 10), frame('b', 20), frame('c', 31)],
        [event(5), event(15, 'swipe'), event(25), event(30, thread_name='other')])
    assert [r['_interaction_v2']['anchor'] for r in rows] == [('click', 1), ('swipe', 1), ('click', 2)]
    rows, _ = m.annotate([frame('a', 5)], [event(5)])
    assert '_interaction_v2' not in rows[0]


def test_near_frame_gap_far_time_and_expiry():
    m = InteractionFrameMatcher()
    def annotated(time, gap):
        return {'_interaction_v2': {'anchor': ('click', 1), 'offset_us': time, 'frame_gap': gap}}
    # No other feature differs: near mode ignores elapsed drift, not ordinal distance.
    a = annotated(10000, 2)
    assert m.score(a, annotated(190000, 2), 1, {})[0] > m.score(a, annotated(10000, 5), 1, {})[0]
    assert '间隔时长' in m.score(a, annotated(200000, 2), 1, {})[1][-1]
    assert '间隔时长' in m.score(annotated(1000000, 2), annotated(1000000, 2), 1, {})[1][-1]
    from perfsage.frame_alignment import _similarity
    assert m.score(a, annotated(1000001, 2), 1, {}) == _similarity(a, annotated(1000001, 2), 1, {})


def test_ordinal_mismatch_overrules_prior():
    m = InteractionFrameMatcher()
    a, _ = m.annotate([frame('a', 31)], [event(5), event(25)])
    b, _ = m.annotate([frame('b', 31)], [event(5)])
    a[0]['_prior_baseline_frame_key'] = 'trace::b'
    assert not m.align_operations(a, b, [event(5), event(25)], [event(5)])[0]['alignment']['matches']


def test_missing_process_does_not_guess():
    row = frame('a', 10)
    del row['process_name']
    annotated, diag = InteractionFrameMatcher().annotate([row], [event(5)])
    assert '_interaction_v2' not in annotated[0]
    assert diag['frames_missing_process_name'] == 1


def test_operation_and_trial_isolation_keeps_unmatched_groups():
    a, b = frame('a', 10), frame('b', 10)
    b['test_scene_trial_id'] = 'trial-2'
    result = InteractionFrameMatcher().align_operations([a], [b])
    assert len(result) == 2
    assert not any(r['alignment']['matches'] for r in result)
    assert sum(len(r['alignment']['unmatched_target_frame_keys']) for r in result) == 1


def test_frame_gap_counts_all_intermediate_frames_and_df_supported():
    import pandas as pd
    rows, _ = InteractionFrameMatcher().annotate(pd.DataFrame([frame('c', 30), frame('a', 10), frame('b', 20)]),
                                                pd.DataFrame([event(5)]))
    assert {r['function_name']: r['_interaction_v2']['frame_gap'] for r in rows} == {'a': 0, 'b': 1, 'c': 2}


def test_bad_timestamps_fail_not_coerce_to_zero():
    with pytest.raises(ValueError, match='timestamp'):
        InteractionFrameMatcher().annotate([frame('a', 10)], [event(float('nan'))])


def test_call_stack_shape_is_only_a_fallback_similarity_signal():
    matcher=InteractionFrameMatcher()
    target=frame('Choreographer#doFrame 1',10,
        _alignment_stack_profile=(('measure',2),('draw',1)))
    same=frame('Choreographer#doFrame 2',10,
        _alignment_stack_profile=(('measure',2),('draw',1)))
    different=frame('Choreographer#doFrame 3',10,
        _alignment_stack_profile=(('binder',3),))
    assert matcher.score(target,same,1,{})[0] > matcher.score(target,different,1,{})[0]
    assert len(matcher.score(target,same,1,{})[1]) > len(matcher.score(target,different,1,{})[1])


def test_generic_numeric_gesture_is_compatible_with_typed_swipe():
    matcher=InteractionFrameMatcher()
    target,_=matcher.annotate([frame('a',300)],[event(100,'gesture')])
    baseline,_=matcher.annotate([frame('b',300)],[event(100,'swipe')])
    assert matcher.score_only(target[0],baseline[0],1,{}) > float('-inf')


def test_different_observed_lifecycle_stages_cannot_match():
    matcher=InteractionFrameMatcher()
    target=frame('a',300,_lifecycle_anchor=('resume',1))
    baseline=frame('b',300,_lifecycle_anchor=('bind',1))
    assert matcher.score_only(target,baseline,1,{}) == float('-inf')
