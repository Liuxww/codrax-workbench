from perfsage.vnext.experience_impact import classify_experience


def _raw(name):
    return {'functions': {'123': [{'name': name, 'start_ns': 10, 'end_ns': 20}]}}


def test_first_window_draw_is_likely_low_impact_not_proven_invisible():
    result = classify_experience(_raw('FIRST_DRAW_FRAME'), 0, 30, frames=[{'thread_id': 123}])
    assert result['status'] == 'likely_low'
    assert result['code'] == 'first_window_draw'
    assert '启动响应延迟' in result['evidence']


def test_other_threads_first_draw_does_not_exempt_candidate_frame():
    result = classify_experience(_raw('FIRST_DRAW_FRAME'), 0, 30,
                                 frames=[{'thread_id': 456}])
    assert result['status'] == 'undetermined'


def test_first_post_touch_frame_is_not_automatically_exempt():
    result = classify_experience(_raw('ACTION_DOWN'), 0, 30, frames=[{}])
    assert result['status'] == 'undetermined'
    assert result['code'] == 'touch_response_unverified'


def test_prediction_error_only_likely_low_if_isolated():
    raw = _raw('PredictionError')
    assert classify_experience(raw, 0, 30, frames=[{}])['status'] == 'likely_low'
    assert classify_experience(raw, 0, 30, frames=[{}, {}])['status'] == 'undetermined'


def test_no_marker_is_unknown_even_without_doframe():
    result = classify_experience({'functions': {}}, 0, 30, frames=[])
    assert result['status'] == 'undetermined'


def test_first_moves_after_action_down_are_likely_low_impact():
    raw={'functions':{'123':[
        {'name':'ACTION_DOWN','start_ns':100_000_000,'end_ns':101_000_000},
        {'name':'ACTION_MOVE','start_ns':110_000_000,'end_ns':111_000_000},
        {'name':'ACTION_MOVE','start_ns':120_000_000,'end_ns':121_000_000}]}}
    result=classify_experience(raw,105_000_000,130_000_000,
                               frames=[{'thread_id':123}])
    assert result['code']=='initial_touch_moves'
    assert result['status']=='likely_low'
    raw['functions']['123'].append({'name':'ACTION_UP','start_ns':125_000_000,
                                    'end_ns':126_000_000})
    assert classify_experience(raw,105_000_000,130_000_000,
                               frames=[{'thread_id':123}])['code']!='initial_touch_moves'
