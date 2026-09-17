from perfsage.analysis_intervals import locate_frames


def test_crossing_interaction_lifecycle_and_owner():
    frames = [dict(trace_path_id='t',function_name=str(t),kernel_time=t,process_name='app') for t in (5,15,25,35)]
    events = [dict(timestamp=t,status=s,thread_name='app') for t,s in
              ((10,'click'),(20,'resume'),(30,'swipe'))]
    events.append(dict(timestamp=22,status='pause',thread_name='other'))
    result, _ = locate_frames(frames,events)
    assert result['t::5'] == {}
    assert result['t::15']['interaction']['kind'] == 'click'
    assert result['t::25']['lifecycle']['kind'] == 'resume'
    assert result['t::25']['interaction']['end_time_us'] == 30
    assert result['t::35']['interaction']['kind'] == 'swipe'
    assert result['t::35']['lifecycle']['kind'] == 'resume'


def test_ambiguous_timestamp_not_assigned():
    frames = [dict(trace_path_id='t',function_name='f',kernel_time=15,process_name='app')]
    events = [dict(timestamp=10,status=s,thread_name='app') for s in ('pause','resume')]
    result, diagnostics = locate_frames(frames,events)
    assert result['t::f'] == {}
    assert diagnostics['ambiguous_event_timestamps'] == 1


def test_no_owner_no_guess():
    frames = [dict(trace_path_id='t',function_name='f',kernel_time=15)]
    result, diagnostics = locate_frames(frames,[dict(timestamp=10,status='click',thread_name='app')])
    assert result['t::f'] == {}
    assert diagnostics['frame_owner_missing'] == 1
