from perfsage.startup_association import desktop_clicks
from perfsage.startup_platform import select_startup_platform
from perfsage.vnext.platform_scope import select_platform_metrics
from perfsage.vnext.legacy_frame_matching import _frame_rows, _trace_event_rows, _provider_events


def test_guest_click_does_not_use_android_launcher_name():
    facts=dict(thread_names={1:'com.android.launcher3',2:'ohos.sceneboard'},
               slices=[dict(id=tid,thread_id=tid,name='DispatchTouchEvent type=1',start_us=100,end_us=110) for tid in (1,2)])
    assert [c['thread_id'] for c in desktop_clicks(facts)]==[2]


def test_guest_selection_removes_android_desktop_association_not_app_facts():
    row=dict(platform='aosp',application_name='com.app',start_us=10,application_start_us=20,
             first_frame_us=100,desktop_application_process_id=5,desktop_click_thread_id=5,
             desktop_association=dict(status='matched'),milestone_evidence={})
    selected=select_startup_platform([row],'guest')[0]
    assert selected['start_us']==20 and selected['first_frame_us']==100
    assert selected['desktop_association']['status']=='unmatched'
    assert 'desktop_application_process_id' not in selected
    assert row['start_us']==10 and row['desktop_application_process_id']==5
    assert select_startup_platform([dict(row,application_name='shell_assistant')],'guest')==[]


def test_guest_metrics_and_matching_exclude_known_shell_desktop():
    metrics=[dict(source_id='s',metric_kind='jank',scope=dict(platform='aosp',application=name))
             for name in ('com.app','com.android.launcher3','shell_assistant')]
    assert select_platform_metrics(metrics,'guest')[0]==metrics[:1]
    raw=dict(thread_names={'1':'com.app','2':'com.android.launcher3','3':'shell_assistant'},functions={
        str(tid):[dict(id=tid,parent_id=None,name='Choreographer#doFrame 1',start_ns=100,end_ns=200),
                  dict(id=tid+10,parent_id=None,name='ActivityResume',start_ns=90,end_ns=95)] for tid in (1,2,3)})
    scope=dict(app_name='com.app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1')
    assert [f['thread_id'] for f in _frame_rows(raw,{'source_id':'s'},set(),scope)]==[1]
    assert {e['thread_id'] for e in _trace_event_rows(raw,{1,2,3},scope)}=={1}


def test_process_owner_excludes_nameless_container_frame_thread():
    raw=dict(thread_names={'10':'com.android.launcher3','11':'<...>'},thread_process_ids={'11':10},
             functions={'11':[dict(id=1,parent_id=None,name='Choreographer#doFrame 1',start_ns=100,end_ns=200)]})
    scope=dict(app_name='com.app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1')
    assert _frame_rows(raw,{'source_id':'s'}, {11},scope)==[]


def test_provider_container_events_cannot_become_application_anchors():
    scope=dict(app_name='com.app')
    events=[dict(type='resume',timestamp=10,thread_name=name) for name in
            ('com.app','com.android.launcher3','shell_assistant')]
    assert len(_provider_events(events,scope))==1
