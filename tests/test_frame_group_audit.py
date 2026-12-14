"""Native index and saved receipt replay share production dispatch decisions."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_frame_group_checks import observation
from test_trace_frame_analysis import ordinary
from perfsage.vnext import summary_framewise

@pytest.fixture
def audit_module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'scripts'))
    import audit_frame_group_checks
    return audit_frame_group_checks


def test_pair_rates_include_unassigned_and_reject_ambiguous_truth(audit_module):
    labels = dict(a='x',b='x',c='y',d='x')
    groups = [dict(id='one',members=['a','b','c'])]
    score = audit_module.label_metrics(groups,labels,set(labels))
    assert score['reference_pairs']==score['grouped_pairs']==3
    assert score['false_merges']==score['missed_pairs']==2
    assert audit_module.label_metrics([],labels,set(labels))['false_merge_rate'] is None
    with pytest.raises(ValueError,match='overlapping'):
        audit_module.label_metrics(groups*2,labels,set(labels))
    with pytest.raises(ValueError,match='known target'):
        audit_module.label_metrics(groups,labels,{'a'})


def test_replay_requires_corresponding_receipts(tmp_path,monkeypatch,audit_module):
    from perfsage.vnext.analysis_focus import operation_id, questions_for
    context,result = ordinary(tmp_path,'medium',deltas=[1])
    manifest = context.manifest
    manifest['config']['report_summary_scope'] = 'version'
    manifest['sources'] = [dict(source_id='s',sha256='version',platform='guest',side='target')]
    result['sources'] = [dict(source_id='s',trace_start_ns=0,trace_end_ns=1_000_000_000)]
    rows = []
    for i, amount in enumerate([10,7]):
        frame = observation('f'+str(i),amount*1_000_000,threshold=5_000_000)
        start = 300_000_000+i*100_000_000
        row = dict(result['findings'].rows[0],observation_id=frame['observation_id'],source_id='s',thread_id=10,
                   start_ns=start,end_ns=start+20_000_000,count=1,frame_card=dict(target=dict(
                       vsync_id=i+1,analysis_results=frame['causes'])))
        row['scope'] = dict(row['scope'],application_environment='guest',platform='aosp',detector='frame_duration')
        rows.append(row)
    result['findings']=SimpleNamespace(summary_records=lambda:iter(rows))
    requests = {}
    original = summary_framewise.FramewisePlan.partition_group_requests
    def capture(plan,groups,targets):
        for g in groups:
            oid, = g['target_ids']
            requests[oid] = (g,plan.frame(oid))
        return original(plan,groups,targets)
    monkeypatch.setattr(summary_framewise.FramewisePlan,'partition_group_requests',capture)
    def forbidden(*args,**kwargs):
        pytest.fail('offline replay must not dispatch')
    monkeypatch.setattr(summary_framewise.FramewisePlan,'run',forbidden)
    first = audit_module.audit(manifest,result,tmp_path)
    assert first['independent_requests']==first['replay_requests']==2, first
    assert first['initially_ready']==1 and first['deferred'][0]['members']==['f1']
    assert first['actual_agent_calls'] is first['other_cause_frame_rate'] is first['label_metrics'] is None
    receipts = []
    for oid,(group,target) in requests.items():
        root = dict(rank=1,mechanism='phase_high_load',phase_name='measure' if oid=='f0' else 'layout',
                    side='target',source_id='s',causal_qualifier='proven',
                    window_scope=dict(role='requested_scope_principal',query_window_start_ts=target['start_ns']/1e9,
                                      query_window_end_ts=target['end_ns']/1e9),
                    query_subject_scope=dict(request_binding='requested_thread_id',query_target=dict(tid=10)))
        selection = dict(receipt_id=oid,target=dict(source_id='s',verified=True,source_version='version'))
        binding = dict(receipt_id=oid,observation_id=oid,investigation_id=group['id'])
        receipts.append(dict(status='succeeded',investigation_id=group['id'],investigation_target_ids=[oid],
                             target_observation_id=oid,target_frame=target,context_basis=group['basis'],
                             investigation_json=dict(roots=[root],workbench_frame=dict(selection=selection),
                                                     contract_evaluation=binding)))
    result['overview']['trace_frame_analysis']=dict(groups=[dict(agent_analysis=dict(frame_comparisons=receipts))])
    row=result['overview']['operation_comparison']['rows'][0]
    key=operation_id(row)
    receipt=dict(policy='version-goal/7',custom=False,goal='single')
    row['operation_evidence']=dict(focus_questions=questions_for(receipt,key))
    report = audit_module.audit(manifest,result,tmp_path,dict(f0='one',f1='two'))
    assert report['replay_requests']==report['verified_members']==report['proven_member_comparisons']==1
    assert report['other_cause_frame_rate']==report['label_metrics']['false_merge_rate']==1
    assert report['other_proven_causes'][0]['observation_id']=='f1'
    receipts[1]['investigation_json']['workbench_frame']['selection']['target']['source_version']='stale'
    assert audit_module.audit(manifest,result,tmp_path)['other_cause_frame_rate'] is None
    manifest['sources'][0]['sha256']='different'
    assert audit_module.audit(manifest,result,tmp_path)['verified_members']==0
    row['operation_evidence']['focus_questions']=questions_for(dict(receipt,followups={key:'timing'}),key)
    assert audit_module.audit(manifest,result,tmp_path)['initially_ready']==2
