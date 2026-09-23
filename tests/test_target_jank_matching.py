from copy import deepcopy
from perfsage.operation_reference import match_target_janks, frame_match_fields
from perfsage.diagnosis_orchestrator import _frame_key
from perfsage.stage_frame_report import stage_frame_rows
from test_operation_first import dataset, prepared


def test_every_target_jank_receives_one_of_three_results_without_a_trace_provider():
    data=dataset(count=100,janks=0)
    data['target']['jank_frames']=deepcopy([data['target']['frames'][i] for i in (0,1,99)])
    data['baseline']['jank_frames']=deepcopy([data['baseline']['frames'][0]])
    facts=prepared(data)
    result=match_target_janks(facts)
    assert result['requested_frames']==3
    assert result['all_target_janks_attempted']
    assert result['counts']=={'baseline_jank':1,'baseline_normal':1,'unmatched':1}
    assert set(facts['matching_requested_keys'])=={_frame_key(row) for row in data['target']['jank_frames']}
    assert len(result['rows'])==3
    assert result['scored_pairs']<=3*34
    assert result['rows'][-1]['status']=='unmatched'


def test_matching_without_findings_or_baseline_still_covers_all_target_janks():
    data=dataset(count=20,janks=8,baseline=False)
    result=match_target_janks(prepared(data))
    assert result['requested_frames']==8 and result['counts']['unmatched']==8
    assert {r['reason'] for r in result['rows']}=={'baseline_frames_missing'}


def test_no_normal_target_frames_are_matched_and_no_reverse_matching_is_added():
    data=dataset(count=2000,janks=3)
    facts=prepared(data)
    result=match_target_janks(facts)
    assert result['requested_frames']==3 and result['full_target_frames']==2000
    assert all(not bundle['alignment']['unmatched_baseline_frame_keys'] for bundle in facts['alignments'])


def test_report_adapter_keeps_three_statuses_and_ambiguity_reason():
    target=[dict(trace_id='t',frame_id=str(i),frame_duration_ms=120,application_name='app',
                 test_case_name='case',operation_id='op') for i in range(3)]
    baseline=[dict(trace_id='b',frame_id=str(i),frame_duration_ms=120 if i==0 else 8) for i in range(2)]
    analyses=[{'frame_matching':{'rows':[
        dict(target_frame_key='t::0',baseline_frame_key='b::0',status='baseline_jank',reasons=['同一次点击']),
        dict(target_frame_key='t::1',baseline_frame_key='b::1',status='baseline_normal',reasons=['同一次点击']),
        dict(target_frame_key='t::2',baseline_frame_key=None,status='unmatched',reason='ambiguous_reference')]}}]
    tables={'target':dict(jank=target,operations=[dict(operation_id='op',operation_name='open')]),
            'baseline':dict(frames=baseline,jank=baseline[:1])}
    rows=stage_frame_rows(tables,analyses)
    assert [r['matched_status'] for r in rows]==['基线丢帧','基线未丢帧','未匹配']
    assert rows[1]['matched_function_cost']==8
    assert '多个相似候选' in rows[2]['match_reason']
    assert 'matched_function_cost' not in rows[2]


def test_existing_frame_handlers_receive_measured_baseline_fields():
    match=dict(status='baseline_normal',reasons=['同一次点击'])
    baseline=dict(trace_path_id='b',function_name='42',function_cost=8,running_time=4,trace_url='local-trace')
    values=frame_match_fields(match,baseline)
    assert values['matched_status']=='基线未丢帧' and values['matched_function_cost']==8
    assert values['baseline_metrics']=={'running_time':4}
    assert values['base_trace_url']=='local-trace'
    missing=frame_match_fields(dict(status='unmatched',reason='ambiguous_reference'),None)
    assert missing['matched_status']=='未匹配' and missing['matched_function_cost'] is None
