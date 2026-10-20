from copy import deepcopy


def row(identity,operation,mechanism='function_load',kind='jank',source='trace-a'):
    hypothesis=dict(mechanism=mechanism,status='supported',function='draw',observed_ns=5)
    if mechanism=='lock_contention':hypothesis['wait_detail']={'caller':'draw','impact_duration_ns':5}
    return dict(observation_id=identity,side='target',metric_kind=kind,source_id=source,
                selection={'selected':True},start_ns=0,end_ns=10_000_000,
                scope={'application':'app','platform':'aosp','operation_id':operation,'point':{'payload':operation},
                       'severity':len(operation),'thread_id':123},hypotheses=[hypothesis],
                result={'states_ns':{'running':8_000_000},'functions':[{'id':1,'name':'draw'}]})






def signal(sequence,stamp,**extra):
    return dict(sequence_id=sequence,signal_ns=stamp,display_id=0,fence_kind='present',
                refresh_hz=100,active_range_known=True,**extra)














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
