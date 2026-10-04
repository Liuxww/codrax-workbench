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


def test_first_moves_after_action_down_share_one_context_conclusion():
    raw={'functions':{'123':[
        {'name':'ACTION_DOWN','start_ns':100_000_000,'end_ns':101_000_000},
        {'name':'ACTION_MOVE','start_ns':110_000_000,'end_ns':111_000_000},
        {'name':'ACTION_MOVE','start_ns':120_000_000,'end_ns':121_000_000}]}}
    result=classify_experience(raw,105_000_000,130_000_000,
                               frames=[{'thread_id':123}])
    assert result['code']=='click_first_frame'
    assert result['status']=='contextual'
    multi=classify_experience(raw,105_000_000,130_000_000,
                             frames=[{'thread_id':123},{'thread_id':123}])
    assert multi['conclusion']==result['conclusion']
    raw['functions']['123'].append({'name':'ACTION_MOVE','start_ns':122_000_000,
                                    'end_ns':123_000_000})
    three=classify_experience(raw,105_000_000,130_000_000,
                             frames=[{'thread_id':123},{'thread_id':123}])
    assert three['conclusion']==result['conclusion']
    assert '前3次 ACTION_MOVE' in three['evidence']
    raw['functions']['123'].append({'name':'ACTION_UP','start_ns':125_000_000,
                                    'end_ns':126_000_000})
    assert classify_experience(raw,105_000_000,130_000_000,
                               frames=[{'thread_id':123}])['code']!='click_first_frame'


def test_click_first_frame_uses_selected_frame_touch_context_not_later_moves():
    spans=[{'name':'ACTION_DOWN','start_ns':100_000_000,'end_ns':101_000_000}]
    spans.extend({'name':'ACTION_MOVE','start_ns':stamp,'end_ns':stamp+1_000_000}
                 for stamp in (110_000_000,120_000_000,140_000_000,150_000_000))
    raw={'functions':{'123':spans}}
    frame={'thread_id':123,'start_ns':122_000_000,'end_ns':127_000_000}
    result=classify_experience(raw,frame['start_ns'],frame['end_ns'],frames=[frame])
    assert result['code']=='click_first_frame'
    assert result['status']=='contextual'
    assert '前2次 ACTION_MOVE' in result['evidence']
    later=dict(frame,start_ns=152_000_000,end_ns=157_000_000)
    assert classify_experience(raw,later['start_ns'],later['end_ns'],frames=[later])['code']!='click_first_frame'
    spans.append({'name':'ACTION_UP','start_ns':121_000_000,'end_ns':122_000_000})
    assert classify_experience(raw,frame['start_ns'],frame['end_ns'],frames=[frame])['code']!='click_first_frame'
    assert classify_experience(raw,frame['start_ns'],frame['end_ns'],
                               frames=[dict(frame,thread_id=456)])['code']!='click_first_frame'
