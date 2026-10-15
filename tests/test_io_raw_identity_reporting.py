"""Missing path mappings retain traced file identities through native IO attribution."""
from copy import deepcopy

import pytest

from perfsage.analysis.rules import analyze_observation
from perfsage.vnext.legacy_report_adapter import _hypothesis_detail, _io_other_files


def io_hypothesis(requests):
    observation=dict(observation_id='raw-io',thread_id=10,evidence_refs=[],
                     comparison={'status':'single_dataset'})
    result=dict(states_ns={'io':8_000_000,'d':0},unknown_ns=0,
        thread_identity={'status':'single_incarnation'},
        kernel_wait_context=dict(blocked_reasons=[],io_requests=requests))
    return analyze_observation(observation,result)[0][0]


def request(dev='123:456',ino=0x123,**fields):
    return dict(dev=dev,ino=ino,ino_text='0x123',issuer_tid=10,
        io_state_intervals=[dict(start_ns=0,end_ns=8_000_000)],**fields)


@pytest.mark.parametrize('conversion',[None,{'status':'unresolved'},
    {'status':'failed'},{'status':'mapped','mapped':{}}])
def test_unmapped_file_keeps_original_dev_ino_in_shared_native_root_and_report(conversion):
    row=request()
    if conversion is not None:row['conversion']=conversion
    before=deepcopy(row)
    root=io_hypothesis([row])
    assert root['mechanism']=='io_blocking' and root['status']=='supported'
    assert root['io_detail']['file']=='dev 123:456 ino 0x123'
    assert root['io_detail']['file_identity_kind']=='raw_dev_ino'
    assert root['io_detail']['impact_duration_ns']==8_000_000
    assert 'dev 123:456 ino 0x123' in _hypothesis_detail(root)
    assert 'dev 123:456 ino 0x123' in _hypothesis_detail(dict(mechanism='sleep_dependency',status='supported',
        sleep_detail=dict(root_cause=root)))
    assert row==before


def test_trace_inode_text_is_preserved_without_radix_conversion():
    row=request(ino=123);row['ino_text']='123'
    root=io_hypothesis([row])
    assert root['io_detail']['file']=='dev 123:456 ino 123'


def test_other_io_identities_use_the_same_report_fallback():
    first=request();second=request(dev='123:789',ino=0x456);second['ino_text']='0x456'
    root=io_hypothesis([first,second])
    assert root['io_detail']['impact_duration_ns']==4_000_000
    assert _io_other_files(root)[0]['path']=='dev 123:789 ino 0x456'
    assert _io_other_files(dict(mechanism='sleep_dependency',sleep_detail=dict(root_cause=root)))[0]['path']=='dev 123:789 ino 0x456'


def test_missing_request_identity_is_explicit_instead_of_reporting_mapping_failure():
    root=io_hypothesis([])
    assert root['status']=='supported' and root.get('io_detail') is None
    assert 'dev/ino' in root['reason'] and '没有完成文件映射' not in root['reason']


def mixed_finding(complete_running=False,with_requests=True):
    from perfsage.analysis.pipeline import analyze_observation as common_analysis
    from test_vnext_frame_mechanisms import _finding
    ms=1_000_000
    rows=[request(),request(),request(dev='123:789',ino=0x456)] if with_requests else []
    for row in rows:
        row['ino_text']='0x123' if row['dev']=='123:456' else '0x456'
        row['io_state_intervals']=[dict(start_ns=254*ms,end_ns=396*ms)]
    facts=dict(states_ns={'running':254*ms,'io':142*ms,'sleep':54*ms},unknown_ns=0,
        thread_name='main',functions=[],kernel_wait_context=dict(blocked_reasons=[],io_requests=rows))
    if complete_running:
        facts['functions']=[dict(id=1,parent_id=None,name='BusinessWork',thread_id=10,start_ns=0,end_ns=450*ms,
            complete=True,scheduler_coverage_complete=True,states_ns=facts['states_ns'])]
    finding=_finding('android',facts['functions']);finding.update(thread_id=10,start_ns=0,end_ns=450*ms,result=facts)
    finding['hypotheses']=common_analysis(finding,facts)[0]
    return finding


def test_core_io_remains_visible_when_running_functions_do_not_cover_execution():
    from perfsage.analysis.results import _display_hypothesis
    from perfsage.analysis.scheduler_explanations import scheduler_state_explanations
    from perfsage.vnext.legacy_report_adapter import adapt,_aggregate_application_validation
    from test_vnext_frame_mechanisms import _result
    finding=mixed_finding();before=deepcopy(finding)
    assert finding['hypotheses'][0]['status']=='insufficient'
    display=_display_hypothesis(finding)
    assert display['mechanism']=='io_blocking' and display['status']=='supported'
    io=display['io_detail'];files=[io]+io['other_files']
    assert sum(row['impact_duration_ns'] for row in files)==142_000_000
    assert [row['count'] for row in files]==[2,1]
    payload=adapt(_result(finding),explanation_source=lambda rows,**kw:{row['observation_id']:scheduler_state_explanations(row) for row in rows})
    roots=payload['frame']['items'][0]['target']['analysis_results']
    assert len(roots)==1 and roots[0]['root_cause_id']=='io_blocking'
    assert roots[0]['io_detail']==io
    assert 'dev 123:456 ino 0x123' in roots[0]['evidence']
    assert roots[0]['io_detail']['other_files'][0]['file']=='dev 123:789 ino 0x456'
    assert _aggregate_application_validation([finding])['sample']['unexplained_target_frames']==0
    assert finding==before


def test_confirmed_running_primary_is_preserved_and_io_details_remain_on_sibling():
    from perfsage.analysis.results import _display_hypothesis
    from perfsage.analysis.scheduler_explanations import scheduler_state_explanations
    from perfsage.vnext.legacy_report_adapter import adapt
    from test_vnext_frame_mechanisms import _result
    finding=mixed_finding(complete_running=True)
    primary=finding['hypotheses'][0]
    assert primary['status']=='supported' and _display_hypothesis(finding) is primary
    payload=adapt(_result(finding),explanation_source=lambda rows,**kw:{row['observation_id']:scheduler_state_explanations(row) for row in rows})
    roots=payload['frame']['items'][0]['target']['analysis_results']
    assert roots[0]['root_cause']=='BusinessWork高负载'
    io=next(row for row in roots if row['root_cause_id']=='io_blocking')['io_detail']
    assert sum(row['impact_duration_ns'] for row in [io]+io['other_files'])==142_000_000


def test_window_keeps_confirmed_io_and_original_primary_gap_for_audit():
    from perfsage.vnext.window_projection import project_frame_detail
    finding=mixed_finding();primary=finding['hypotheses'][0]
    frame=dict(thread_id=10,start_ns=400_000_000,end_ns=450_000_000,name='doFrame 2')
    detail=project_frame_detail(frame,finding['result'],primary,finding,lambda *args:None)
    assert detail['evidence_status']=='supported' and detail['mechanism']=='io_blocking'
    assert detail['impact_ms']==round(detail['hypothesis']['io_detail']['impact_duration_ns']/1e6,3)>0
    assert detail['original_hypothesis'] is primary
    assert detail['hypothesis']['io_detail']['other_files']


def test_missing_io_requests_does_not_invent_a_confirmed_file_root():
    from perfsage.analysis.results import _display_hypothesis
    finding=mixed_finding(with_requests=False)
    primary=_display_hypothesis(finding)
    assert primary['status']=='supported' and primary['mechanism']=='io_blocking'
    assert primary['io_detail'] is None and primary['candidate_impact_ns']==142_000_000


def test_unselected_small_state_and_model_candidates_cannot_replace_primary_gap():
    from perfsage.analysis.results import _display_hypothesis
    primary=dict(mechanism='unknown',status='insufficient',state_analysis=dict(selected_states=['running'],branches=[
        dict(state='io',mechanism='io_blocking',status='supported',io_detail={'file':'dev 1:2 ino 3'}),
        dict(state='running',mechanism='function_load',status='supported',function='modelGuess',source='llm')]))
    assert _display_hypothesis({'hypotheses':[primary]}) is primary


def test_small_inflate_is_supplementary_without_hiding_core_io():
    from perfsage.analysis.pipeline import analyze_observation
    from perfsage.analysis.results import _display_hypothesis
    from perfsage.analysis.scheduler_explanations import scheduler_state_explanations
    from perfsage.analysis.explanations import append_explanations
    from perfsage.vnext.legacy_report_adapter import adapt
    from test_vnext_frame_mechanisms import _result
    finding=mixed_finding()
    facts=finding['result']
    facts['functions']=[dict(id=1,parent_id=None,name='inflate',thread_id=10,
        start_ns=0,end_ns=9_000_000,complete=True,scheduler_coverage_complete=True,
        states_ns={'running':9_000_000})]
    finding['hypotheses']=analyze_observation(finding,facts)[0]
    primary=finding['hypotheses'][0]
    assert primary['status']=='insufficient' and primary['function_detail'] is None
    assert primary['running_clue']['marker']=='inflate'
    assert _display_hypothesis(finding)['mechanism']=='io_blocking'
    causes=append_explanations([],scheduler_state_explanations(finding),preserve_primary=False,context=finding)
    assert causes[0]['root_cause_id']=='io_blocking'
    assert not any(cause['root_cause_id']=='running_marker_clue' for cause in causes)
    payload=adapt(_result(finding),explanation_source=lambda rows,**kw:{
        row['observation_id']:scheduler_state_explanations(row) for row in rows})
    target=payload['frame']['items'][0]['target']
    roots=target['analysis_results']
    assert roots[0]['root_cause_id']=='io_blocking'
    assert not any(row['root_cause_id']=='running_marker_clue' for row in roots)
    assert not any('inflate高负载' in row['root_cause'] for row in roots)
    from perfsage.vnext.problem_overview import cause_summary
    problems=cause_summary(finding,target,_display_hypothesis(finding))
    assert problems and all(row['mechanism']!='running_marker_clue' for row in problems)


def test_unexplained_dominant_running_queries_and_analyzes_other_core_states():
    from perfsage.analysis.pipeline import analyze_observation,plan_evidence_query
    from perfsage.analysis.results import _display_hypothesis
    from perfsage.analysis.scheduler_explanations import scheduler_state_explanations
    finding=mixed_finding();facts=finding['result']
    facts['states_ns']={'running':300_000_000,'io':142_000_000,'runnable':8_000_000}
    facts['functions']=[dict(id=1,parent_id=None,name='inflate',thread_id=10,
        start_ns=0,end_ns=9_000_000,complete=True,scheduler_coverage_complete=True,
        states_ns={'running':9_000_000})]
    plan=plan_evidence_query(finding)
    assert 'io' in plan['profiles'] and 'runnable' not in plan['profiles']
    finding['hypotheses']=analyze_observation(finding,facts)[0]
    analysis=finding['hypotheses'][0]['state_analysis']
    assert analysis['selected_states']==['running','io']
    assert _display_hypothesis(finding)['mechanism']=='io_blocking'
    causes=scheduler_state_explanations(finding)
    assert {row['root_cause_id'] for row in causes}=={'scheduler_state_io'}
    from perfsage.analysis.state_mix import analyze_state_mix
    startup_roots,selection=analyze_state_mix(finding,facts)
    assert selection['selected_states']==['running','io']
    assert startup_roots[1]['status']=='supported' and startup_roots[1]['mechanism']=='io_blocking'


def test_confirmed_dominant_running_keeps_original_state_selection():
    from perfsage.analysis.pipeline import analyze_observation
    finding=mixed_finding(complete_running=True);facts=finding['result']
    facts['states_ns']={'running':300_000_000,'io':142_000_000,'runnable':8_000_000}
    facts['functions'][0]['states_ns']=facts['states_ns']
    primary=analyze_observation(finding,facts)[0][0]
    assert primary['status']=='supported'
    assert primary['state_analysis']['selected_states']==['running']


def test_native_running_fallback_remains_bounded_and_rejects_invalid_facts():
    from perfsage.analysis.decision_kernel import running_fallback_states
    assert running_fallback_states([61,13,12,11,3],100)==[0,1,2]
    assert running_fallback_states([90,2,0,0,8],100)==[0]
    with pytest.raises(ValueError):running_fallback_states([90,-1,0,0,11],100)


def test_fragmented_running_yields_a_specific_mechanism_behind_io():
    from perfsage.analysis.pipeline import analyze_observation
    from perfsage.analysis.scheduler_explanations import scheduler_state_explanations
    from perfsage.vnext.legacy_report_adapter import adapt
    from test_vnext_frame_mechanisms import _result
    finding=mixed_finding();facts=finding['result']
    facts['functions']=[dict(id=i,parent_id=None,name=name,thread_id=10,start_ns=a,end_ns=b,
        complete=True,scheduler_coverage_complete=True,states_ns={'running':b-a}) for i,name,a,b in [
        (1,'inflate',0,9_000_000),(2,'doDecode',9_000_000,9_600_000),
        (3,'SkCodec::getPixels',9_600_000,10_200_000)]]
    finding['hypotheses']=analyze_observation(finding,facts)[0]
    causes=scheduler_state_explanations(finding)
    decode=next(row for row in causes if row['root_cause_id']=='image_decode')
    assert decode['status']=='supported' and decode['impact_duration_ms']==1.2
    assert 'doDecode' in decode['evidence'] and 'SkCodec' in decode['evidence']
    payload=adapt(_result(finding),explanation_source=lambda rows,**kw:{
        row['observation_id']:scheduler_state_explanations(row) for row in rows})
    roots=payload['frame']['items'][0]['target']['analysis_results']
    assert roots[0]['root_cause_id']=='io_blocking'
    assert any(row['root_cause_id']=='image_decode' for row in roots)
    assert not any(row['root_cause']=='原因待确认' or row['root_cause_id']=='running_marker_clue' for row in roots)
