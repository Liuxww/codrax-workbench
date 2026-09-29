from perfsage.trace_events import extract, relevant_marker_name


def _row(name, timestamp):
    return dict(name=name, start_ns=timestamp * 1000, end_ns=(timestamp + 1) * 1000)


def test_paired_app_thread_touch_and_explicit_lifecycle():
    raw=dict(thread_names={'10':'reader','20':'InputDispatcher'}, functions={
        '10':[
            _row('activityResume',100),
            _row('ActivityPasue',150),
            _row('dispatchTouchEvent ACTION_DOWN x=10 y=20',200),
            _row('dispatchTouchEvent ACTION_UP x=11 y=20',250),
            _row('dispatchTouchEvent ACTION_DOWN x=10 y=20',300),
            _row('dispatchTouchEvent ACTION_MOVE x=40 y=20',325),
            _row('dispatchTouchEvent ACTION_UP x=80 y=20',350),
        ],
        '20':[_row('dispatchTouchEvent ACTION_DOWN',400),
              _row('dispatchTouchEvent ACTION_UP',450)],
    })
    events=extract(raw,{10})
    assert [row['event_type'] for row in events]==['resume','pause','click','swipe']
    assert [row['event_start_time_us'] for row in events]==[100,150,250,350]


def test_unpaired_up_is_ignored_and_move_means_swipe():
    raw=dict(thread_names={'10':'reader'},functions={'10':[
        _row('InputDispatcher click ACTION_UP',100),
        _row('onTouchEvent ACTION_DOWN',200),
        _row('onTouchEvent ACTION_MOVE',225),
        _row('onTouchEvent ACTION_UP',250),
    ]},thread_lifecycles={'10':[dict(start_ns=0,end_ns=300000)]})
    assert [row['event_type'] for row in extract(raw,{10})]==['swipe']
    assert relevant_marker_name('activityResume')
    assert relevant_marker_name('InputDispatcher click ACTION_UP')


def test_numeric_input_dispatcher_uses_app_window_and_deduplicates_app_marker():
    raw=dict(thread_names={'10':'com.example.music','20':'InputDispatcher'},functions={
        '10':[_row('bindApplication',10),_row('dispatchTouchEvent ACTION_DOWN',200),
              _row('dispatchTouchEvent ACTION_UP',260)],
        '20':[_row('publishMotionEvent(inputChannel=com.android.launcher, action=0)',100),
              _row('publishMotionEvent(inputChannel=com.android.launcher, action=1)',150),
              _row('publishMotionEvent(inputChannel=com.example.music, action=0)',200),
              _row('publishMotionEvent(inputChannel=com.example.music, action=1)',260),
              _row('publishMotionEvent(inputChannel=PointerEventDispatcher0, action=1)',260),
              _row('publishMotionEvent(inputChannel=com.example.music, action=0)',300),
              _row('publishMotionEvent(inputChannel=com.example.music, action=2)',330),
              _row('publishMotionEvent(inputChannel=com.example.music, action=1)',360)]})
    events=extract(raw,{10},app_name='com.example.music')
    assert [(row['event_type'],row['event_start_time_us']) for row in events]==[
        ('bind',10),('click',260),('gesture',360)]
    assert events[-1]['move_event_count']==1
    assert relevant_marker_name('publishMotionEvent(inputChannel=com.example.music, action=2)')
    assert relevant_marker_name('bindApplication')
