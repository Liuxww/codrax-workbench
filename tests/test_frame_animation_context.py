from perfsage.frame_animation_context import attach_animation_context, animation_similarity, scene_identity


def marker(start=100,end=200,async_marker=True,uid=1):
    return dict(name='H:LAUNCHER_APP_LAUNCH_FROM_ICON, com.ohos.sceneboard, /ets/pages/EntryView, 123, IMPLICIT_ANIMATOR, uid%d'%uid,
                start_ns=start,end_ns=end,async_marker=async_marker)


def frame(start):
    return dict(_vnext_start_ns=start,_vnext_end_ns=start+10)


def test_async_intervals_are_half_open_and_keep_desktop_owner():
    frames=[frame(99),frame(100),frame(199),frame(200)]
    attach_animation_context(frames,{'functions':{'1655':[marker()]}})
    assert [bool(f.get('_animation_context')) for f in frames]==[False,True,True,False]
    assert frames[1]['_animation_context'][0]['owner_tid']==1655
    assert frames[1]['_animation_context'][0]['ownership']=='desktop'
    assert not frames[1]['_animation_context'][0]['semantic_confirmed']


def test_dynamic_ids_not_cross_version_identity_and_missing_does_not_veto():
    a,b=frame(150),frame(350)
    attach_animation_context([a],{'functions':{'1655':[marker()]}})
    attach_animation_context([b],{'functions':{'9':[marker(300,400,uid=999)]}})
    assert animation_similarity(a,b)==1
    assert animation_similarity(a,frame(150)) is None
    assert scene_identity(marker()['name'])==scene_identity(marker(uid=999)['name'])


def test_sync_names_and_overlapping_same_scene_do_not_supply_context():
    a=frame(150)
    attach_animation_context([a],{'functions':{'1':[marker(async_marker=False)]}})
    assert '_animation_context' not in a
    attach_animation_context([a],{'functions':{'1':[marker(),marker(120,220)]}})
    assert '_animation_context' not in a


def test_different_page_or_scene_cannot_match_as_shared_animation():
    a,b=frame(150),frame(150)
    other=marker();other['name']=other['name'].replace('/ets/pages/EntryView','/other')
    attach_animation_context([a],{'functions':{'1':[marker()]}})
    attach_animation_context([b],{'functions':{'1':[other]}})
    assert animation_similarity(a,b) is None


def test_shared_rs_does_not_attach_other_application_scene():
    a=frame(150);a['app_name']='com.target'
    other=marker();other['name']=other['name'].replace('com.ohos.sceneboard','com.background')
    attach_animation_context([a],{'functions':{'1655':[other]}})
    assert '_animation_context' not in a
    a['app_name']='com.background'
    attach_animation_context([a],{'functions':{'1655':[other]}})
    assert a['_animation_context'][0]['ownership']=='scene_bundle'


def test_common_frame_adapter_attaches_context_for_harmony_and_aosp():
    from perfsage.vnext.legacy_frame_matching import _frame_rows
    scope=dict(app_name='com.target',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1')
    for name in ('Choreographer#doFrame 123','H:ReceiveVsync name:WM_1 vsyncId:123'):
        raw={'functions':{'1':[dict(id=1,parent_id=None,name=name,start_ns=150,end_ns=160)],
                          '1655':[dict(marker(),id=2,parent_id=None)]}}
        rows=_frame_rows(raw,{'source_id':'trace'}, {1}, scope)
        assert len(rows)==1
        assert rows[0]['_animation_context'][0]['identity'][0]=='LAUNCHER_APP_LAUNCH_FROM_ICON'
        assert rows[0]['thread_id']==1


def test_animation_alone_cannot_supply_frame_similarity():
    from perfsage.frame_similarity import prepare, similarity
    a,b=frame(150),frame(150)
    attach_animation_context([a,b],{'functions':{'1655':[marker()]}})
    prepared,weights=prepare([a,b],{})
    assert similarity(prepared[0],prepared[1],weights,100000) is None
