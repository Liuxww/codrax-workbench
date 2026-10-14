from copy import deepcopy
from perfsage.vnext.population_discovery import discover as population
from perfsage.vnext.cross_frame import discover
from perfsage.vnext.jank_detection import detect


def row(identity,operation,mechanism='function_load',kind='jank',source='trace-a'):
    hypothesis=dict(mechanism=mechanism,status='supported',function='draw',observed_ns=5)
    if mechanism=='lock_contention':hypothesis['wait_detail']={'caller':'draw','impact_duration_ns':5}
    return dict(observation_id=identity,side='target',metric_kind=kind,source_id=source,
                selection={'selected':True},start_ns=0,end_ns=10_000_000,
                scope={'application':'app','platform':'aosp','operation_id':operation,'point':{'payload':operation},
                       'severity':len(operation),'thread_id':123},hypotheses=[hypothesis],
                result={'states_ns':{'running':8_000_000},'functions':[{'id':1,'name':'draw'}]})


def test_cross_operations_and_traces_preserve_mechanisms_labels_and_unknowns():
    rows=[row('a','op1'),row('b','operation2',source='trace-b'),row('lock','op3','lock_contention')]
    candidates=population(rows)['candidates']
    assert len(candidates)==1 and candidates[0]['affected_frames']==3
    assert candidates[0]['business_labels']['operation_id']==['op1','op3','operation2']
    patterns=discover(rows+[deepcopy(rows[0])])
    assert len(patterns)==1 and patterns[0]['affected_frames']==2
    assert patterns[0]['unverified_observation_ids']==['lock']
    normal=row('normal','normal',kind='jank_control')
    normal['control_status']='normal_verified'
    pattern=discover(rows+[normal])[0]
    assert pattern['counterexample_observation_ids']==['normal'] and pattern['reportable'] is False
    normal.pop('control_status')
    unknown=discover(rows+[normal])[0]
    assert unknown['counterexample_observation_ids']==[] and unknown['unverified_control_observation_ids']==['normal']
    assert unknown['status']=='candidate'


def test_missing_scope_does_not_auto_merge_other_sources_and_incremental_keys_stay_stable():
    a,b=row('a','1'),row('b','2',source='trace-b')
    key=population([a])['candidates'][0]['candidate_key']
    assert population([a,b])['candidates'][0]['candidate_key']==key
    a['scope']={};b['scope']={}
    assert len(population([a,b])['candidates'])==2


def signal(sequence,stamp,**extra):
    return dict(sequence_id=sequence,signal_ns=stamp,display_id=0,fence_kind='present',
                refresh_hz=100,active_range_known=True,**extra)


def test_explicit_fence_gap_survives_failed_app_association_without_fake_thread():
    raw={'functions':{},'present_signals':[signal(1,10_000_000),signal(2,50_000_000)]}
    records=detect(raw,{'source_id':'source','side':'target'},{'mode':'present_fence'})
    assert len(records)==1
    assert records[0]['scope']['presentation_status']=='observed'
    assert records[0]['scope']['frame_association']=='unattributed'
    assert 'thread_id' not in records[0]['locations'][0]


def test_missing_events_rate_switch_idle_and_active_limiting_are_not_causal_failures():
    for kind in ('missing','switch','idle','limit','virtual'):
        left,right=signal(1,10_000_000),signal(2,50_000_000)
        if kind=='missing':right['sequence_id']=3
        if kind=='switch':right['refresh_hz']=60
        if kind=='idle':right['idle']=True
        if kind=='limit':right['intentional_frame_limit']=True
        if kind=='virtual':right['virtual_display']=True
        assert detect({'functions':{},'present_signals':[left,right]},
                      {'source_id':'source','side':'target'},{'mode':'present_fence'})==[]


def test_wait_return_is_only_a_candidate_timestamp():
    raw={'functions':{'20':[dict(name='H:Waiting for PresentFence_0 '+str(i),start_ns=t-1,end_ns=t)
                           for i,t in enumerate((10_000_000,50_000_000))]}}
    records=detect(raw,{'source_id':'source','side':'target'},
                   {'mode':'present_fence','fence_refresh_hz':100})
    assert len(records)==1 and records[0]['scope']['presentation_status']=='candidate'
    assert records[0]['scope']['timestamp_semantics']=='wait_return_upper_bound'


def test_aosp_requested_fence_queries_app_and_service_only_for_fence():
    from pathlib import Path
    from perfsage.vnext.window_pipeline import WindowRequest,WindowTrace,TraceBounds
    from perfsage.vnext.window_analysis import _select_window_scope
    raw=dict(thread_names={'10':'com.example.app','20':'RSMainThread','30':'harmony'},functions={
        '10':[dict(name='Choreographer#doFrame 1',start_ns=0,end_ns=80_000_000)],
        '30':[dict(name='H:OnVsyncEvent now:1|I39',start_ns=0,end_ns=80_000_000)]})
    trace=WindowTrace(Path('synthetic.trace'),{},raw,{},TraceBounds(0,100_000_000))
    def select(kind,platform):
        return _select_window_scope(WindowRequest({'row':1},kind,'numpy',platform,1,90_000_000,60,{}),trace)
    fence=select('fence-gap','aosp')
    assert {q['thread_id'] for q in fence.queries}=={10,20}
    ordinary=select('startup','aosp')
    assert {q['thread_id'] for q in ordinary.queries}=={10}
    raw['functions'].pop('10')
    raw['states']={'20':[(0,100_000_000,'running')]}
    assert select('startup','aosp').queries==[]
    native=select('fence-gap','openharmony')
    assert 10 not in {q['thread_id'] for q in native.queries}


def test_presentation_service_is_separate_from_application_influence():
    from types import SimpleNamespace
    from perfsage.vnext.window_analysis import _group_window_findings
    app=dict(frame={'role':'application'},conclusion='app work',impact_ms=2)
    service=dict(frame={'role':'presentation_service'},conclusion='service work',impact_ms=90)
    selection=SimpleNamespace(frame_decision={'kind':'long_frame'},frames=[{}])
    result=_group_window_findings(SimpleNamespace(details=[service,app]),selection,
                                  SimpleNamespace(kind='fence-gap'))
    assert result==[dict(conclusion='app work',affected_frames=1,impact_ms=2)]


def test_requested_fence_keeps_observed_gap_without_application_frames():
    from perfsage.vnext.window_analysis import _fence_frame_decision
    raw={'present_signals':[signal(1,10_000_000),signal(2,50_000_000)]}
    decision=dict(kind='short_frames',refresh_period_ns=10_000_000,threshold_ns=30_000_000)
    result=_fence_frame_decision(raw,[],10_000_000,50_000_000,30_000_000,decision)
    assert result['presentation_status']=='observed' and result['association_status']=='unattributed'


def test_temporal_fence_candidate_cannot_claim_application_causal_coverage():
    from perfsage.vnext.hypothesis_validation import validate
    from perfsage.vnext.metrics import mechanism_ledger
    a,b=row('frame','a'),row('presentation','b')
    b['scope'].update(detector='present_fence',frame_association_quality='temporal_candidate_not_buffer_confirmed')
    result=validate([a,b],{'representative_observation_ids':['frame','presentation']})
    assert result['explained_target_frames']==1 and result['unexplained_target_observation_ids']==['presentation']
    check=next(c for c in result['matrix'] if c['observation_id']=='presentation')
    assert check['status']=='insufficient' and check['impact_duration_ns'] is None
    assert b['hypotheses'][0]['status']=='supported'
    entries,_=mechanism_ledger([b],{})
    assert entries[0]['status']=='insufficient'
    b['scope']['application_frame_link']=dict(complete=True,method='buffer_identity',
        observation_id='presentation',source_id='another-capture',evidence_refs=['buffer-link'])
    assert validate([a,b],{'representative_observation_ids':['frame','presentation']})['explained_target_frames']==1
    b['scope']['application_frame_link']['source_id']=b['source_id']
    assert validate([a,b],{'representative_observation_ids':['frame','presentation']})['explained_target_frames']==2
