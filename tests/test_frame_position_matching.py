from perfsage.frame_similarity_matching import match_population


def frames(side,middle):
    rows=[]
    for i,name in enumerate(('before',middle,'after')):
        rows.append(dict(app_name='app',test_scene_name='case',test_scene_trial_id='id',operation_ordinal='1',
                         trace_path_id=side,function_name=side+str(i),kernel_time=i*20000,
                         _operation_offset_us=i*20000,_behavior_profile={name:1}))
    return rows


def test_novel_frame_matches_by_two_surrounding_distinctive_frames():
    target=frames('t','new business logic');baseline=frames('b','old business logic')
    result=match_population(target,baseline,{'t::t1'}, {})[0]['alignment']
    assert len(result['matches'])==1
    match=result['matches'][0]
    assert match['baseline_frame_key']=='b::b1'
    assert match['match_basis']=='position'
    assert match['similarity_components']['identity_score']<.45
    assert 'new business logic' in target[1]['_behavior_profile']


def test_novel_frame_is_not_forced_without_two_context_anchors():
    result=match_population(frames('t','new')[1:2],frames('b','old')[1:2],{'t::t1'}, {})[0]['alignment']
    assert not result['matches']


def test_identical_logic_keeps_behavior_matching_route():
    result=match_population(frames('t','same'),frames('b','same'),{'t::t1'}, {})[0]['alignment']
    assert result['matches'][0]['baseline_frame_key']=='b::b1'
    assert result['matches'][0]['match_basis']=='position_and_behavior'


def test_extra_baseline_candidates_do_not_force_novel_endpoint():
    target=frames('t','new');baseline=frames('b','old')
    baseline.insert(2,dict(baseline[1],function_name='bextra',kernel_time=20000,_operation_offset_us=20000))
    result=match_population(target,baseline,{'t::t1'}, {})[0]['alignment']
    assert not result['matches']


def test_near_explicit_event_matches_dissimilar_work_without_surrounding_frames():
    a=frames('t','new')[1];b=frames('b','old')[1]
    for row in (a,b):
        row['_event_anchors']=(('CreateService',1000),('StartService',500))
    result=match_population([a],[b],{'t::t1'}, {})[0]['alignment']
    assert result['matches'][0]['match_basis']=='position'
    assert result['matches'][0]['position_evidence']['basis']=='near_paired_event'


def test_near_event_does_not_force_indistinguishable_candidates():
    a=frames('t','new')[1];b=frames('b','old')[1]
    for row in (a,b):
        row['_lifecycle_anchor']=('resume',1)
        row['_lifecycle_offset_us']=1000
        row['_lifecycle_semantic_identity']='MainActivity'
    c=dict(b,function_name='bextra')
    result=match_population([a],[b,c],{'t::t1'}, {})[0]['alignment']
    # Equal timestamps do not establish which frame is first.
    assert not result['matches']


def test_resume_first_frame_role_survives_new_logic_and_large_time_difference():
    a=frames('t','new')[1];b=frames('b','old')[1]
    a['_lifecycle_anchor']=b['_lifecycle_anchor']=('resume',1)
    a['_lifecycle_semantic_identity']=b['_lifecycle_semantic_identity']='MainActivity'
    a['_lifecycle_offset_us']=100000
    b['_lifecycle_offset_us']=20000
    result=match_population([a],[b],{'t::t1'}, {})[0]['alignment']
    assert result['matches'][0]['position_evidence']['basis']=='first_main_frame'


def test_same_resume_ordinal_but_different_activity_is_not_semantic_correspondence():
    a=frames('t','new')[1];b=frames('b','old')[1]
    for row in (a,b):row.update(_lifecycle_anchor=('resume',1),_lifecycle_offset_us=1000)
    a['_lifecycle_semantic_identity']='MainActivity';b['_lifecycle_semantic_identity']='OtherActivity'
    assert not match_population([a],[b],{'t::t1'}, {})[0]['alignment']['matches']


def test_unknown_resume_meaning_does_not_enable_first_frame_pairing():
    a=frames('t','new')[1];b=frames('b','old')[1]
    for row in (a,b):row.update(_lifecycle_anchor=('resume',1),_lifecycle_offset_us=1000)
    assert not match_population([a],[b],{'t::t1'}, {})[0]['alignment']['matches']


def test_click_order_must_match_for_first_frame_semantic_path():
    a=frames('t','new')[1];b=frames('b','old')[1]
    a['_interaction_v2']={'anchor':('click',1),'offset_us':1000}
    b['_interaction_v2']={'anchor':('click',2),'offset_us':1000}
    assert not match_population([a],[b],{'t::t1'}, {})[0]['alignment']['matches']
