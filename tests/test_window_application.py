from copy import deepcopy
from perfsage.vnext.window_application import select_application_frames
from perfsage.vnext.window_analysis import _candidate_frames


def frame(tid,left=0,right=10000000,name='app'):
    return dict(thread_id=tid,thread_name=name,start_ns=left,end_ns=right)


def test_focus_wins_over_heavier_background_and_trace_is_preserved():
    raw={'functions':{'1':[dict(name='MSG_WINDOW_FOCUS_CHANGED hasFocus=true',start_ns=0,end_ns=100)]}}
    original=deepcopy(raw)
    def forbidden(*a):raise AssertionError('focus already resolved')
    rows=[frame(1),frame(2)]
    chosen,status=select_application_frames(raw,rows,0,10000000,'python',forbidden)
    assert chosen==rows[:1] and status['method']=='window_focus'
    assert raw==original


def test_actual_running_not_long_wall_time_selects_application():
    rows=[frame(1,0,90000000),frame(2,0,10000000)]
    def query(raw,queries,backend):
        return [dict(states_ns={'running':1000000 if q['thread_id']==1 else 8000000}) for q in queries]
    chosen,status=select_application_frames({},rows,0,100000000,'python',query)
    assert chosen==rows[1:] and status['thread_id']==2


def test_overlapping_frames_are_not_double_counted():
    rows=[frame(1),frame(1,5000000,15000000),frame(2)]
    seen=[]
    def query(raw,queries,backend):
        seen.extend(queries)
        return [dict(states_ns={'running':q['end_time_us']-q['start_time_us']}) for q in queries]
    chosen,status=select_application_frames({},rows,0,20000000,'python',query)
    assert [q for q in seen if q['thread_id']==1]==[dict(thread_id=1,start_time_us=0,end_time_us=15000,analysis_depth='shallow',investigation_profile='none')]
    assert len(chosen)==2 and status['thread_id']==1


def test_equal_or_missing_load_does_not_guess():
    rows=[frame(1),frame(2)]
    for running,reason in [(0,'application_running_evidence_missing'),(100,'equal_application_candidates')]:
        chosen,status=select_application_frames({},rows,0,10000000,'python',
            lambda raw,qs,b:[dict(states_ns={'running':running}) for q in qs])
        assert chosen==[] and status['reason']==reason


def test_desktop_and_binder_not_selected_and_single_application_unchanged():
    rows=[frame(1,name='com.android.launcher3'),frame(2,name='app'),frame(3,name='Binder:123_1')]
    chosen,status=select_application_frames({},rows,0,10000000,'python',lambda *a:[])
    assert chosen==rows[1:2]
    assert select_application_frames({},rows[1:2],0,10000000,'python',lambda *a:[] )==(rows[1:2],None)


def test_aosp_platform_excludes_harmony_application_before_selection():
    raw={'functions':{'1':[dict(name='Choreographer#doFrame 5',start_ns=0,end_ns=100)],
                      '2':[dict(name='H:OnVsyncEvent now:6',start_ns=0,end_ns=100)]}}
    frames,_=_candidate_frames(raw,0,100,frame_platform='aosp')
    assert len(frames)==1 and frames[0]['thread_id']==1


def test_single_application_complete_outputs_unchanged_with_selector_bypassed(tmp_path,monkeypatch):
    from test_window_pipeline import output_cases
    from perfsage.vnext import window_application
    selected=output_cases(tmp_path)
    monkeypatch.setattr(window_application,'select_application_frames',lambda raw,frames,*a:(frames,None))
    assert output_cases(tmp_path)==selected
