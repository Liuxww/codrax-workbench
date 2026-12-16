from perfsage.vnext.legacy_report_adapter import _frame_display_name


def test_aosp_expensive_child_does_not_become_frame_identity():
    finding=dict(top_function='measure',thread_id=7,start_ns=10,end_ns=90,
                 scope=dict(platform='aosp',do_frame_vsync_id=2649))
    assert _frame_display_name(finding)=='doFrame 2649'
    finding['scope'].pop('do_frame_vsync_id')
    finding['result']=dict(functions=[dict(name='doFrame 999',thread_id=8,start_ns=0,end_ns=100),
                                     dict(name='doFrame 2649',thread_id=7,start_ns=0,end_ns=100)])
    assert _frame_display_name(finding)=='doFrame 2649'
    finding['result']['functions']=[]
    assert _frame_display_name(finding)=='doFrame（帧号未关联）'


def test_frame_display_preserves_trace_prefix_without_changing_ids():
    finding={'top_function':'doFrame 2649','scope':{'platform':'aosp','do_frame_vsync_id':2649}}
    assert _frame_display_name(finding)=='doFrame 2649'
    ids=['2648','2649']
    assert _frame_display_name(finding,ids)=='doFrame 2648、doFrame 2649'
    assert ids==['2648','2649'] and finding['scope']['do_frame_vsync_id']==2649
    harmony={'top_function':'H:OnVsyncEvent now:123 expectedEnd:456','scope':{'platform':'openharmony'}}
    assert _frame_display_name(harmony)=='ReceiveVsync（帧号未关联）'
    harmony['scope']['vsync_id']=42
    assert _frame_display_name(harmony)=='vsyncId:42'
    assert _frame_display_name(harmony,['42','43'])=='vsyncId:42、vsyncId:43'
    assert _frame_display_name(harmony,['now:123'])=='ReceiveVsync（帧号未关联，now:123）'
    assert _frame_display_name(harmony,[]) is None
    assert _frame_display_name(dict(top_function='H:ReceiveVsync',vsync_id=0))=='vsyncId:0'
    host=dict(top_function='H:ReceiveVsync',scope=dict(platform='host',vsync_id=42))
    assert _frame_display_name(host)=='ReceiveVsync 42'
