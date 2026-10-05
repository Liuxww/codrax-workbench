"""Synthetic contracts for unknown, negative evidence and overlapping causes."""
from copy import deepcopy

import pytest

from perfsage.vnext.hypothesis_validation import validate
from perfsage.vnext.cross_frame import hypothesis_signature
from perfsage.vnext.impact_attribution import build
from perfsage.vnext import engine
from perfsage.vnext.codrax_runner import _evidence_complete
from perfsage.vnext.legacy_report_adapter import _pattern_detail, _project_global_attribution


LOAD = dict(mechanism='function_load', status='supported', function='draw', observed_ns=4)
SUPPLY = dict(mechanism='cpu_supply', status='supported', supply_counterfactual={'impact_duration_ns':3})


def finding(identity, hypotheses=(), side='target'):
    return dict(observation_id=identity, side=side, metric_kind='jank',
                selection={'selected':True}, start_ns=0, end_ns=10,
                hypotheses=deepcopy(list(hypotheses)), result={'states_ns':{'running':8,'sleep':2}})


def complete(row):
    row['analysis_depth']='deep'
    row['result'].update(unknown_ns=0, continuation=dict(
        completed_coverage=dict(time_range_complete=True, thread_scope_complete=True,
                                event_families_complete=True), quality_gaps=[]))
    return row


def negative(row, hypothesis=LOAD):
    row['hypothesis_checks']=[dict(signature_key=repr(hypothesis_signature(hypothesis)),
                                   complete=True,status='refuted')]
    return row


def validate_rows(rows):
    return validate(rows, {'representative_observation_ids':['a']}, max_rounds=1)


def cell(result, identity):
    return next(row for row in result['matrix'] if row['observation_id']==identity)


def test_other_mechanisms_and_other_functions_do_not_refute():
    rows=[finding('a',[LOAD]),finding('b',[SUPPLY]),
          finding('c',[dict(LOAD,function='measure')])]
    result=validate_rows(rows)
    assert cell(result,'b')['status']=='unassessed'
    assert cell(result,'c')['status']=='insufficient'
    assert cell(result,'b')['impact_duration_ns'] is None
    assert not result['hypotheses'][0]['validation_complete']


@pytest.mark.parametrize('gap', ['missing','time_range_complete','thread_scope_complete',
                                'event_families_complete','unknown','quality','frontier','partial','token'])
def test_incomplete_negative_checks_remain_unknown(gap):
    row=negative(complete(finding('b')))
    continuation=row['result']['continuation']
    if gap=='missing':continuation.pop('completed_coverage')
    elif gap=='unknown':row['result'].pop('unknown_ns')
    elif gap=='quality':continuation['quality_gaps']=['lost events']
    elif gap=='frontier':continuation['completed_coverage']['wakeup_frontier_count']=1
    elif gap=='partial':continuation['partial_reasons']=['budget']
    elif gap=='token':continuation['continuation_token']='resume'
    else:continuation['completed_coverage'][gap]=False
    result=validate_rows([finding('a',[LOAD]),row])
    assert cell(result,'b')['status']=='insufficient'
    assert cell(result,'b')['impact_duration_ns'] is None
    assert not result['hypotheses'][0]['validation_complete']
    assert not _evidence_complete(row)[0]


def test_full_query_is_not_an_exhaustive_mechanism_check():
    row=complete(finding('b'))
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='insufficient'
    negative(row,dict(LOAD,function='other'))
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='insufficient'
    negative(row)
    result=validate_rows([finding('a',[LOAD]),row])
    assert cell(result,'b')['status']=='refuted'
    assert result['hypotheses'][0]['validation_complete']
    assert result['unexplained_target_observation_ids']==['b']


def test_non_dominant_state_is_applicable_and_missing_state_is_unknown():
    row=complete(finding('b'))
    row['result']['states_ns']={'running':1,'sleep':9}
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='insufficient'
    row['result']['states_ns'].pop('running')
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='insufficient'
    row['result']['states_ns']['running']=0
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='not_applicable'
    row['result'].pop('continuation')
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='insufficient'


def test_positive_support_survives_partial_evidence_and_overlap_is_a_union():
    rows=[finding('a',[LOAD,SUPPLY]),finding('b',[LOAD,SUPPLY])]
    result=validate_rows(rows)
    impact=build(rows,result)
    assert {r['status'] for r in result['matrix']}=={'supported'}
    assert result['coverage_ratio']==1
    assert impact['explained_union_frames']==2 and impact['overlap_frames']==2
    assert sum(p['primary_frames'] for p in impact['problems'])==2


def test_positive_evidence_takes_precedence_over_negative_check():
    row=negative(complete(finding('b',[LOAD])))
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='supported'


def test_unknown_baseline_does_not_claim_baseline_validation_complete():
    result=validate_rows([finding('a',[LOAD]),finding('b',side='baseline')])
    assert result['hypotheses'][0]['validation_complete']
    assert not result['hypotheses'][0]['baseline_validation_complete']


def test_formal_coverage_and_completion_use_selected_target_jank_only():
    rows=[finding('a',[LOAD]),finding('b'),finding('control',[LOAD]),finding('extra',[LOAD])]
    rows[2]['metric_kind']='jank_control';rows[3]['selection']['selected']=False
    result=validate_rows(rows)
    complete_h,ids,_=engine._complete_validation_hypotheses(result)
    formal=engine._project_formal_validation(rows,result,complete_h,ids)
    assert result['candidate_explained_target_frames']==1
    assert formal['coverage_ratio']==0
    assert build(rows,formal)['unexplained_frames']==2
    negative(complete(rows[1]))
    rows[2]['hypotheses']=[];rows[3]['hypotheses']=[]
    result=validate_rows(rows)
    assert result['hypotheses'][0]['validation_complete']
    complete_h,ids,_=engine._complete_validation_hypotheses(result)
    formal=engine._project_formal_validation(rows,result,complete_h,ids)
    assert formal['coverage_ratio']==0.5
    assert build(rows,formal)['accounting_complete']


@pytest.mark.parametrize('status',['unassessed','insufficient',None,'refuted','not_applicable'])
def test_transitions_require_proven_absence_on_paired_side(status):
    rows=[finding('t'),finding('u'),finding('b',side='baseline'),finding('c',side='baseline')]
    rows[0]['comparison']={'baseline_observation_id':'b'}
    rows[1]['comparison']={'baseline_observation_id':'c'}
    matrix=[dict(hypothesis_id='h',observation_id='t',side='target',status='supported'),
            dict(hypothesis_id='h',observation_id='c',side='baseline',status='supported')]
    if status:
        matrix.extend([dict(hypothesis_id='h',observation_id='b',side='baseline',status=status),
                       dict(hypothesis_id='h',observation_id='u',side='target',status=status)])
    result=build(rows,dict(hypotheses=[{'id':'h'}],matrix=matrix,
                          unexplained_target_observation_ids=['u']))
    problem=result['problems'][0]
    proven=status in ('refuted','not_applicable')
    assert problem['new_frames']==problem['improved_frames']==int(proven)
    assert problem['unknown_transition_frames']==problem['unknown_improvement_frames']==int(not proven)
    assert result['accounting_complete']


def test_report_keeps_unknown_transition_statistics():
    problem=dict(title='draw',unknown_transition_frames=2,unknown_improvement_frames=1)
    projected=_project_global_attribution({'problems':[problem]}, {}, 2, True)
    assert '配对证据不足2帧' in _pattern_detail({},problem,True)
    # Report projection must retain the uncertainty instead of dropping it.
    assert any(isinstance(value,list) and any(
        row.get('unknown_transition_frames')==2 and row.get('unknown_improvement_frames')==1
        for row in value if isinstance(row,dict)) for value in projected.values())
