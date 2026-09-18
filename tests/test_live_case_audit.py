import json
from perfsage.live_case_audit import source_inventory,audit_live_result
from perfsage.live_case_audit import audit_live_batch


def test_batch_audit_rejects_missing_catalog_case(tmp_path):
    inventory,result=fixture(tmp_path)
    result['cases'][0]['case_id']='one'
    assert audit_live_batch(result,{'one':inventory},['one'])['status']=='PASS'
    audit=audit_live_batch(result,{'one':inventory},['one','two'])
    assert audit['status']=='FAIL' and audit['issues'][0]['missing']==['two']


def fixture(tmp_path,states=('phenomenon','explained')):
    inventory=source_inventory({'target':{'jank_frames':[{'trace_path_id':'t','function_name':str(i)} for i in range(2)]}})
    rows=[dict(frame_key='t::'+str(i),status=status) for i,status in enumerate(states)]
    coverage=dict(total=2,counts={s:states.count(s) for s in ('pending','phenomenon','explained','failed')},frames=rows)
    stages={}
    for stage in ('scan','analysis','frames','feedback'):
        path=tmp_path/(stage+'.json')
        data={'frames':rows,'coverage':coverage} if stage=='frames' else {'frame_results':rows,'coverage':coverage} if stage=='feedback' else {}
        path.write_text(json.dumps(data),encoding='utf-8');stages[stage]=str(path)
    report=tmp_path/'report.html';report.write_text('report')
    return inventory,dict(cases=[dict(status='completed',stages=stages)],report_path=str(report))


def test_unknown_causes_are_valid_completed_observations(tmp_path):
    inventory,result=fixture(tmp_path)
    assert audit_live_result(result,inventory)['status']=='PASS'


def test_completed_case_with_failed_frame_does_not_pass(tmp_path):
    inventory,result=fixture(tmp_path,('phenomenon','failed'))
    audit=audit_live_result(result,inventory)
    assert audit['status']=='FAIL'
    assert any(i['code']=='FRAMES_UNFINISHED' for i in audit['issues'])


def test_same_count_wrong_identity_is_detected(tmp_path):
    inventory,result=fixture(tmp_path)
    path=tmp_path/'frames.json';payload=json.loads(path.read_text())
    payload['frames'][0]['frame_key']='wrong'
    path.write_text(json.dumps(payload))
    audit=audit_live_result(result,inventory)
    assert any(i['code']=='FRAME_COVERAGE_MISMATCH' and i['missing']==['t::0'] for i in audit['issues'])


def test_missing_stage_not_replaced_with_previous_output(tmp_path):
    inventory,result=fixture(tmp_path)
    result['cases'][0]['previous_stages']=dict(result['cases'][0]['stages'])
    del result['cases'][0]['stages']['feedback']
    assert audit_live_result(result,inventory)['status']=='FAIL'


def test_duplicate_input_rejected():
    import pytest
    row=dict(trace_path_id='t',function_name='f')
    with pytest.raises(ValueError,match='duplicate'):
        source_inventory({'target':{'jank_frames':[row,row]}})


def test_real_batch_artifacts_pass_identity_audit(tmp_path):
    from perfsage.case_analysis_batch import CaseAnalysisBatch,CaseJob
    from test_active_diagnosis import context
    data=context()
    result=CaseAnalysisBatch(tmp_path/'state.db',tmp_path/'out','audit',review_frames=True).run([
        CaseJob('case',lambda:data)])
    audit=audit_live_result(result,source_inventory(data))
    assert audit['status']=='PASS',audit['issues']


def test_first_stage_retains_trace_analysis_and_matches_full_first_stage(tmp_path):
    from pathlib import Path
    from perfsage.case_analysis_batch import CaseAnalysisBatch, CaseJob
    from test_unified_case_analysis import workload_context
    from examples.progressive_trace_provider import DemoProgressiveTraceProvider
    data=workload_context()
    analyses=[]
    for stage in ('first','all'):
        result=CaseAnalysisBatch(tmp_path/(stage+'.db'),tmp_path/stage,'stage-test',
            DemoProgressiveTraceProvider(data),review_frames=stage=='all').run([CaseJob('case',lambda:data)])
        audit=audit_live_result(result,source_inventory(data),analysis_stage=stage)
        assert audit['status']=='PASS', audit
        stages=result['cases'][0]['stages']
        assert ('frames' in stages)==(stage=='all')
        a=json.loads(Path(stages['analysis']).read_text(encoding='utf-8'))
        assert a['trace_query_count']>0
        analyses.append(a)
    for key in ('problems','frame_plan','macro_scopes','alignments','investigations','review'):
        assert analyses[0][key]==analyses[1][key],key
