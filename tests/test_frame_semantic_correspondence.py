from perfsage.frame_semantic_events import attach_semantic_events
from perfsage.frame_event_segments import segment_operations
from perfsage.frame_pair_difference import paired_difference
from perfsage.frame_similarity_matching import match_population
from perfsage.vnext.legacy_frame_matching import _frame_rows


def frame(side,time=20000,name='work'):
    return dict(app_name='app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1',
        trace_path_id=side,function_name=side,kernel_time=time,_operation_offset_us=time,
        _behavior_profile={name:dict(count=1,duration_ms=10)})


def event(meaning,time=10000,kind='click'):
    return dict(type=kind,status='input' if kind=='click' else kind,semantic_identity=meaning,timestamp=time)


def test_same_business_event_pairs_first_frame_despite_new_logic():
    a,b=frame('t',name='new logic'),frame('b',name='old logic')
    attach_semantic_events([a],[event('page/button')]);attach_semantic_events([b],[event('page/button')])
    result=match_population([a],[b],{'t::t'}, {})[0]['alignment']
    assert result['matches'][0]['match_basis']=='position'
    assert result['matches'][0]['pair_difference']['main']['markers'][0]['presence']=='target_added'


def test_wrong_component_and_unknown_events_do_not_force_correspondence():
    a,b=frame('t',name='new'),frame('b',name='old')
    attach_semantic_events([a],[event('page/A')]);attach_semantic_events([b],[event('page/B')])
    result=match_population([a],[b],{'t::t'}, {})[0]['alignment']
    assert not result['matches'] and result['unmatched_evidence']
    for row in (a,b):row.update(_lifecycle_anchor=('resume',1),_lifecycle_offset_us=1000)
    assert not segment_operations([a],[b])['boundaries']


def test_duplicate_timestamp_and_crossed_events_are_not_all_hard_boundaries():
    a,b=frame('t',50000),frame('b',50000)
    attach_semantic_events([a],[event('A'),event('B')])
    assert not a['_semantic_events']
    attach_semantic_events([a],[event('A',10000),event('B',20000)])
    attach_semantic_events([b],[event('B',10000),event('A',20000)])
    result=segment_operations([a],[b])
    assert len(result['boundaries'])==1 and result['rejected_boundary_count']==1


def test_harmony_receive_not_nested_callback_or_android_render_frame():
    raw=dict(thread_names={'1':'app','2':'RenderThread'},thread_process_ids={'1':1,'2':1},functions={
        '1':[dict(id=1,parent_id=99,name='H:ReceiveVsync name:WM_1 vsyncId:7',start_ns=100,end_ns=200),
             dict(id=2,parent_id=1,name='H:OnVsyncEvent now:100',start_ns=110,end_ns=190),
             dict(id=3,parent_id=2,name='H:FlushLayoutTask',start_ns=120,end_ns=180)],
        '2':[dict(id=4,parent_id=None,name='DrawFrame 7',start_ns=150,end_ns=190)]})
    scope={k:frame('x')[k] for k in ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')}
    rows=_frame_rows(raw,{'source_id':'s'}, {1},scope)
    assert len(rows)==1 and rows[0]['_vnext_vsync_id']==7
    assert rows[0]['_frame_platform']=='harmony' and 'render_frame' not in rows[0]
    assert 'H:FlushLayoutTask' in rows[0]['_behavior_profile']


def test_difference_is_not_new_root_cause_and_missing_render_is_unknown():
    result=paired_difference(frame('t',name='GC'),frame('b',name='draw'))
    assert result['main']['causal_claim'] is False
    assert result['render']['status']=='unavailable'


def test_identical_frame_logic_cannot_override_conflicting_click_identity():
    a,b=frame('t'),frame('b')
    attach_semantic_events([a],[event('page/A')]);attach_semantic_events([b],[event('page/B')])
    assert not match_population([a],[b],{'t::t'}, {})[0]['alignment']['matches']
