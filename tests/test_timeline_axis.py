from copy import deepcopy
import re
import pytest
from perfsage.timeline_axis import TimeAxis
from perfsage.operation_timeline import build_trial, _overview, _detail


def frame(t, duration=20):
    return dict(frame_start_time_us=t*1000,frame_duration_ms=duration,
                _operation_start=0,_operation_end=20000000,_jank=True,
                test_case_execution_id='1',frame_id=str(t))


def test_long_leading_middle_and_trailing_gaps_release_space():
    axis=TimeAxis(0,20000,[(5000,5100),(15000,15100)])
    assert axis.gaps==[(0,4980),(5120,14980),(15120,20000)]
    assert axis.x(5100)-axis.x(5000)>200
    assert '折叠 9860.00 ms' in axis.note()
    assert axis.x(0)==105 and axis.x(20000)==925
    stamps=range(0,20001,50)
    positions=[axis.x(t) for t in stamps]
    assert positions==sorted(positions)


def test_short_gaps_and_long_frame_execution_are_not_folded():
    axis=TimeAxis(0,5000,[(0,100),(400,5000)])
    assert axis.gaps==[]
    assert axis.x(2500)==pytest.approx(515)
    assert TimeAxis(0,10000,[(100,9900)]).gaps==[]
    assert TimeAxis(0,10000,[]).gaps==[]


def test_common_axis_keeps_either_sides_frames_and_events_visible():
    model=build_trial([frame(1000),frame(15000)], [frame(8000,4000)],
        [dict(event_start_time_us=6000000,event_type='click',thread_name='app')])
    html=_overview(model,'1')
    gaps=[(float(a),float(b)) for a,b in re.findall(r'data-start-ms="([\d.]+)" data-end-ms="([\d.]+)"',html)]
    assert gaps
    for a,b in gaps:
        assert not (a<6000<b)
        assert b<=8000 or a>=12000
        for t in (1000,15000):
            assert b<=t or a>=t+20
    assert '6000.00 ms' in html


def test_display_folding_does_not_mutate_analysis_windows_or_frame_times():
    model=build_trial([frame(15000,120)], [frame(15000)])
    original=deepcopy(model)
    html=_overview(model,'1')+''.join(_detail(w,i) for i,w in enumerate(model['windows']))
    assert model==original
    assert '折叠' in html
    assert 'data-timeline-select="0"' in html
    assert 'data-timeline-panel="0"' in html


def test_buckets_never_join_frames_across_a_fold():
    axis=TimeAxis(0,100000,[(i,i+1) for i in range(0,100000,1000)])
    rows=[dict(_t=i,_d=1) for i in range(0,100000,1000)]
    assert len(axis.buckets(rows))==100


def test_detail_protects_duration_of_frame_starting_before_view():
    model=build_trial([frame(1000,10000)],[])
    window=model['windows'][0]
    window.update(view_start=2000,view_end=9000)
    html=_detail(window,0)
    assert '最大耗时 10000.00 ms' in html
    assert 'timeline-axis-break' not in html
