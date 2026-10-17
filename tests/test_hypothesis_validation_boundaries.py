"""Synthetic contracts for unknown, negative evidence and overlapping causes."""
from copy import deepcopy

import pytest

from perfsage.vnext.hypothesis_validation import validate
from perfsage.vnext.cross_frame import hypothesis_signature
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




def test_positive_evidence_takes_precedence_over_negative_check():
    row=negative(complete(finding('b',[LOAD])))
    assert cell(validate_rows([finding('a',[LOAD]),row]),'b')['status']=='supported'


def test_unknown_baseline_does_not_claim_baseline_validation_complete():
    result=validate_rows([finding('a',[LOAD]),finding('b',side='baseline')])
    assert result['hypotheses'][0]['validation_complete']
    assert not result['hypotheses'][0]['baseline_validation_complete']






def test_report_keeps_unknown_transition_statistics():
    problem=dict(title='draw',unknown_transition_frames=2,unknown_improvement_frames=1)
    projected=_project_global_attribution({'problems':[problem]}, {}, 2, True)
    assert '配对证据不足2帧' in _pattern_detail({},problem,True)
    # Report projection must retain the uncertainty instead of dropping it.
    assert any(isinstance(value,list) and any(
        row.get('unknown_transition_frames')==2 and row.get('unknown_improvement_frames')==1
        for row in value if isinstance(row,dict)) for value in projected.values())
