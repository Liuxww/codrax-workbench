import json
import sys
from pathlib import Path
import pytest

from perfsage.vnext.codrax_runner import (_bounded_codrax_text,_codrax_text_path,
                                          _stage_codrax_text_source,
                                          _delegation_eligibility,_normalize_result,delegate,
                                          validate_config,CodraxCancelled)
from perfsage.vnext.engine import create_run,analyze_run

TRACE_EVENT="worker-10 (10) [000] .... 0.010000000: print: C|10|value|1\n"


def artifact(causes=None,status='available'):
    value={'artifact_schema_version':1,'status':status}
    if status=='available':
        normalized=[]
        for index,item in enumerate(causes or []):
            row=dict(item);row.setdefault('rank',index+1);row.setdefault('category','compute_supply_shortage')
            row.setdefault('summary',row.get('description') or 'test cause')
            row.setdefault('impact_seconds',0.001);row.setdefault('impact_caliber','effective_attribution')
            row.setdefault('causal_qualifier','proven');row.setdefault('evidence',['fixture evidence']);normalized.append(row)
        value['trace_root_causes']={'schema_version':2,'root_causes':normalized}
    else:value['reason_code']='valid_model_root_cause_selection_unavailable'
    return value


def test_external_text_trace_is_staged_under_writable_run_workspace(tmp_path):
    external=tmp_path/'external'/'capture.ftrace'
    external.parent.mkdir();external.write_text('trace facts',encoding='utf-8')
    run=tmp_path/'workspace'/'run-1';run.mkdir(parents=True)
    source={'path':str(external),'format':'text_ftrace','sha256':'a'*64}
    staged=Path(_stage_codrax_text_source(source,run))
    assert staged.parent==run.parent/'codrax-text-traces'
    assert staged.read_bytes()==external.read_bytes()
    assert source['codrax_trace_path']==str(staged)
    assert _stage_codrax_text_source(source,run)==str(staged)


def test_large_converted_trace_is_scoped_to_frame_context(tmp_path):
    trace=tmp_path/'converted.systrace'
    lines=['# tracer: nop\n']+[
        'worker-7 ( 7) [000] .... %d.000000: sched_switch: event=%d\n' % (second,second)
        for second in range(100,160)]
    lines.extend('# codrax_span/v1 start_ns=%d end_ns=%d name=work\n' % (
        second*1_000_000_000,(second+1)*1_000_000_000)
        for second in range(100,160))
    trace.write_text(''.join(lines),encoding='utf-8')
    scoped=Path(_bounded_codrax_text(trace,tmp_path,130_000_000,130_010_000,
                                     max_bytes=800,context_us=1_000_000))
    content=scoped.read_text(encoding='utf-8')
    assert scoped!=trace
    assert '129.000000' in content and '130.000000' in content and '131.000000' in content
    assert '128.000000' not in content and '132.000000' not in content
    assert 'start_ns=130000000000' in content
    assert 'start_ns=159000000000' not in content
    assert '159.000000' in trace.read_text(encoding='utf-8')


def eligibility_finding(impact_ns=0,depth='deep',unknown_ns=0):
    hypothesis={'status':'insufficient','mechanism':'unknown','state':'running',
                'reason':'deterministic branches exhausted','candidate_impact_ns':impact_ns}
    return {'observation_id':'eligibility','source_id':'s1','side':'target','metric_kind':'jank',
        'metric_id':'m1','count':1,'thread_id':10,'start_ns':0,'end_ns':150_000_000,
        'scope':{'threshold_ms':100},'selection':{'selected':True},'analysis_depth':depth,
        'analysis_purpose':'frame_root_cause',
        'result':{'unknown_ns':unknown_ns},'hypotheses':[hypothesis],'evidence_refs':[]}


def test_one_endpoint_runs_two_calls_and_keeps_outputs_separate(tmp_path,monkeypatch):
    from threading import Barrier,Lock
    from perfsage.vnext import codrax_runner
    from perfsage.codrax_runtime import progress_path
    gate=Barrier(2);lock=Lock();active=0;peak=0;seen=[]
    trace=tmp_path/'capture.ftrace';trace.write_text(TRACE_EVENT)
    run=tmp_path/'run';run.mkdir()
    findings=[dict(eligibility_finding(),observation_id='frame-'+str(i)) for i in range(4)]
    def execute(endpoint,directory,request,timeout,cancel_check):
        nonlocal active,peak
        with lock:
            active+=1;peak=max(peak,active);seen.append(request['observation_id'])
        gate.wait(timeout=5)
        with lock:active-=1
        return dict(result={'status':'unknown','conclusions':[]},endpoint_id=endpoint['id'],elapsed_ms=1)
    monkeypatch.setattr(codrax_runner,'_execute_owned',execute)
    config={'enabled':True,'semantic_version':'synthetic','executables':[{'id':'one','path':sys.executable}]}
    summary,_=delegate(run,findings,[{'source_id':'s1','path':str(trace),'format':'text_ftrace','sha256':'a'*64}],config,
                       total_target_jank=40)
    assert peak==2 and sorted(seen)==['frame-'+str(i) for i in range(4)]
    assert summary['submitted']==4 and summary['unknown']==4
    assert len({row['observation_id'] for row in summary['results']})==4
    progress=json.loads(progress_path(run/'codrax','one').read_text())
    assert progress['successful']==4 and progress['failed']==0


def test_one_endpoint_starts_two_real_cli_processes(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'pool'))
    script=tmp_path/'synthetic_agent.py'
    script.write_text('import json,sys,time\nfrom pathlib import Path\n'
        'output=Path(sys.argv[1]);root=Path(sys.argv[2])\n'
        '(root/(output.parent.name+".started")).write_text("ready")\n'
        'deadline=time.monotonic()+5\n'
        'while len(list(root.glob("*.started")))<2:\n'
        '    if time.monotonic()>deadline: raise RuntimeError("second call never started")\n'
        '    time.sleep(.02)\n'
        'output.write_text(json.dumps({"artifact_schema_version":1,"status":"unavailable",'
        '"reason_code":"synthetic_parallel"}))\n',encoding='utf-8')
    trace=tmp_path/'capture.ftrace';trace.write_text(TRACE_EVENT)
    run=tmp_path/'run';run.mkdir()
    findings=[dict(eligibility_finding(),observation_id='process-'+str(i)) for i in range(2)]
    config={'enabled':True,'semantic_version':'synthetic','executables':[{
        'id':'one','path':sys.executable,'args':[str(script),'{output_json}',str(tmp_path)]}]}
    summary,_=delegate(run,findings,[{'source_id':'s1','path':str(trace),'format':'text_ftrace','sha256':'b'*64}],config,
                       total_target_jank=20)
    assert summary['failed']==0 and summary['unknown']==2
    assert len(list(tmp_path.glob('*.started')))==2
    history,=(tmp_path/'pool').glob('*.agent-health.json')
    assert [row[1] for row in json.loads(history.read_bytes())]==['succeeded','succeeded']
    for finding in findings:
        assert (run/'codrax'/finding['observation_id']/'result.json').is_file()


def test_legacy_batch_and_tool_dispatch_use_actual_best_agent(tmp_path,monkeypatch):
    from perfsage import codrax_capacity as capacity
    from perfsage.vnext import codrax_runner
    from perfsage.codrax_runtime import progress_path
    monkeypatch.delenv('PERFSAGE_CODRAX_CAPACITY_DIR',raising=False)
    monkeypatch.setattr(capacity.tempfile,'gettempdir',lambda:str(tmp_path))
    a,b=[dict(id=name,path=sys.executable,capacity_key=name) for name in ('first','best')]
    capacity.record_agent_outcome(b,'succeeded',1)
    trace=tmp_path/'capture.ftrace';trace.write_text(TRACE_EVENT)
    run=tmp_path/'run';run.mkdir()
    def invoke(endpoint,*args):
        return dict(result={'status':'unknown','conclusions':[]},endpoint_id=endpoint['id'],elapsed_ms=1)
    monkeypatch.setattr(codrax_runner,'_execute_owned',invoke)
    assert codrax_runner._execute(a,run,{},30,alternatives=[b])['endpoint_id']=='best'
    summary,_=delegate(run,[eligibility_finding()],[dict(source_id='s1',path=str(trace),format='text_ftrace',sha256='a'*64)],
        dict(enabled=True,semantic_version='synthetic',executables=[a,b]),total_target_jank=10)
    assert summary['results'][0]['endpoint_id']=='best'
    assert json.loads(progress_path(run/'codrax','best').read_bytes())['successful']==1


def test_codrax_only_accepts_large_low_explanation_residual_after_complete_deep_analysis():
    config=validate_config({'enabled':False,'max_deterministic_explained_ratio':0.3,
                            'min_residual_duration_ms':5})
    low=_delegation_eligibility(eligibility_finding(10_000_000),config)
    assert low['eligible'] is True
    assert low['required_explanation_ns']==50_000_000
    assert low['deterministic_impact_ns']==10_000_000
    assert low['residual_ns']==40_000_000
    major=_delegation_eligibility(eligibility_finding(40_000_000),config)
    assert major['eligible'] is False
    assert major['reason']=='deterministic_contribution_not_small'


def test_codrax_requires_deep_extraction_but_can_inspect_incomplete_local_coverage():
    config=validate_config({'enabled':False,'min_residual_duration_ms':0})
    shallow=_delegation_eligibility(eligibility_finding(depth='shallow'),config)
    assert shallow['reason']=='deep_analysis_not_completed'
    incomplete=_delegation_eligibility(eligibility_finding(unknown_ns=1),config)
    assert incomplete['eligible'] is True
    assert 'local_coverage_gap' not in incomplete


def test_cross_frame_anomaly_discovery_never_delegates_to_codrax():
    config=validate_config({'enabled':False,'min_residual_duration_ms':0})
    finding=eligibility_finding();finding['analysis_purpose']='cross_frame_anomaly_discovery'
    audit=_delegation_eligibility(finding,config)
    assert audit['eligible'] is False
    assert audit['reason']=='not_frame_root_cause_analysis'


def test_supported_but_small_deterministic_cause_can_leave_a_codrax_residual():
    finding=eligibility_finding()
    finding['hypotheses']=[{'status':'supported','mechanism':'function_load','state':'running',
        'function':'smallWork','function_detail':{'exclusive_running_ns':5_000_000}}]
    config=validate_config({'enabled':False,'max_deterministic_explained_ratio':0.3,
                            'min_residual_duration_ms':5})
    audit=_delegation_eligibility(finding,config)
    assert audit['eligible'] is True
    assert audit['deterministic_impact_ns']==5_000_000


def test_normalizes_real_codrax_root_cause_artifact():
    result=_normalize_result(artifact([{'rank':1,'category':'lock_contention','thread_name':'worker',
        'resource_name':'mutex-A','impact_seconds':0.012,'causal_qualifier':'proven',
        'summary':'worker lock contention','description':'worker holds mutex-A','evidence':['12 ms']}]))
    assert result['status']=='explained'
    assert result['conclusions'][0]['cause']=='worker holds mutex-A'
    assert result['conclusions'][0]['mechanism']=='lock_contention'
    assert result['conclusions'][0]['impact_ms']==12.0


def test_normalizes_real_disk_v2_report_and_rejects_wrong_trace_or_window():
    direct={'schema_version':2,'status':'available','root_causes':[{
        'rank':1,'category':'compute_supply_shortage','thread_name':'app-10',
        'artifact_label':'capture.ftrace','window_scope':{
            'query_window_start_ts':1.0,'query_window_end_ts':1.2},
        'impact_seconds':0.005,'impact_caliber':'effective_attribution',
        'causal_qualifier':'not_applicable','summary':'供给不足',
        'evidence':['TID 10 frequency evidence']}]}
    request={'trace':{'path':'/tmp/capture.ftrace'},'frame':{
        'start_time_us':1_050_000,'end_time_us':1_150_000}}
    result=_normalize_result(direct,request)
    assert result['status']=='explained'
    assert result['conclusions'][0]['causal_qualifier']=='not_applicable'
    wrong=dict(direct,root_causes=[dict(direct['root_causes'][0],artifact_label='other.ftrace')])
    with pytest.raises(ValueError,match='artifact_label'):_normalize_result(wrong,request)
    wrong=dict(direct,root_causes=[dict(direct['root_causes'][0],
        window_scope={'query_window_start_ts':2.0,'query_window_end_ts':2.2})])
    with pytest.raises(ValueError,match='query window'):_normalize_result(wrong,request)
    missing=dict(direct,root_causes=[{key:value for key,value in direct['root_causes'][0].items()
        if key!='window_scope'}])
    with pytest.raises(ValueError,match='requires Trace label and query window'):
        _normalize_result(missing,request)


def test_unavailable_is_unknown_not_no_problem():
    result=_normalize_result(artifact(status='unavailable'))
    assert result['status']=='unknown'
    assert result['conclusions']==[]
    assert result['reason_code']=='valid_model_root_cause_selection_unavailable'


def test_rejects_codrax_item_without_typed_causality_and_caliber():
    payload={'artifact_schema_version':1,'status':'available','trace_root_causes':{
        'schema_version':2,'root_causes':[{'rank':1,'category':'compute_supply_shortage',
            'impact_seconds':0.01,'summary':'supply','evidence':['supply evidence']}]}}
    with pytest.raises(ValueError,match='causal_qualifier'):_normalize_result(payload)


def test_rejects_codrax_category_and_evidence_outside_public_v2_contract():
    invalid_category=artifact([{'category':'invented_category'}])
    with pytest.raises(ValueError,match='category is invalid'):_normalize_result(invalid_category)
    empty_evidence=artifact([{'category':'compute_supply_shortage','evidence':[]}])
    with pytest.raises(ValueError,match='1 to 4 non-empty'):_normalize_result(empty_evidence)


def test_rejects_duplicate_codrax_typed_root_cause_identity():
    payload=artifact([
        {'category':'compute_supply_shortage','description':'first'},
        {'category':'compute_supply_shortage','description':'first'},
    ])
    with pytest.raises(ValueError,match='duplicate typed identity'):_normalize_result(payload)


def test_distinct_wait_records_on_same_typed_subject_are_preserved():
    payload=artifact([
        {'category':'io_blocking','thread_name':'main','description':'first wait group','evidence':['first intervals']},
        {'category':'io_blocking','thread_name':'main','description':'second wait group','evidence':['second intervals']},
    ])
    result=_normalize_result(payload)
    assert [row['cause'] for row in result['conclusions']]==['first wait group','second wait group']


def test_validates_codrax_effective_impact_breakdown():
    valid=artifact([{'impact_seconds':0.01,'impact_caliber':'effective_attribution',
        'impact_breakdown':{'runnable_seconds':0.004,'running_deficit_seconds':0.006,
                            'capability_source':'evidence_table'}}])
    assert _normalize_result(valid)['conclusions'][0]['impact_breakdown']['runnable_seconds']==0.004
    invalid=artifact([{'impact_seconds':0.01,'impact_caliber':'window_projection',
        'impact_breakdown':{'runnable_seconds':0.004,'running_deficit_seconds':0.006}}])
    with pytest.raises(ValueError,match='compose effective attribution'):_normalize_result(invalid)


def test_frame_unproven_codrax_conclusion_stays_candidate(tmp_path):
    script=tmp_path/'fake_codrax_candidate.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--root-causes-out");a=p.parse_args()\n'
        'json.dump({"artifact_schema_version":1,"status":"available","trace_root_causes":'
        '{"schema_version":2,"root_causes":[{"rank":1,"category":"compute_supply_shortage",'
        '"impact_seconds":0.01,"impact_caliber":"window_projection",'
        '"causal_qualifier":"frame_unproven","summary":"CPU pressure",'
        '"description":"worker consumed CPU in the frame window","evidence":["window pressure"]}]}},'
        'open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank','metric_id':'m1',
        'count':1,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},'selection':{'selected':True},
        'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],'evidence_refs':[]}
    config=validate_config({'enabled':True,'semantic_version':'candidate-v1','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':[str(script),'--root-causes-out','{output_json}']} ]})
    summary,decisions=delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config)
    assert summary['succeeded']==1 and summary['candidate']==1 and summary['supported']==0
    assert finding['hypotheses'][0]['status']=='insufficient'
    assert any(row.get('source')=='codrax' and row['status']=='candidate'
               for row in finding['hypotheses'])
    assert next(row for row in finding['hypotheses'] if row.get('source')=='codrax')['impact_caliber']=='window_projection'
    assert decisions[0]['outcome']=='candidate'
    assert decisions[0]['stop_reason']=='codrax_frame_causality_unproven'


def test_unavailable_delegation_is_recorded_as_insufficient_decision(tmp_path):
    script=tmp_path/'fake_codrax.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request");p.add_argument("--htrace");'
        'p.add_argument("--root-causes-out");p.add_argument("--report-md");a=p.parse_args()\n'
        'from pathlib import Path\n'
        'if a.report_md:Path(a.report_md).write_text("# 回答\\npublic answer",encoding="utf-8")\n'
        'json.dump({"artifact_schema_version":1,"status":"unavailable","reason_code":"no_selection"},'
        'open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank','metric_id':'m1',
        'count':1,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},'selection':{'selected':True},
        'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],'evidence_refs':[]}
    config=validate_config({'enabled':True,'semantic_version':'test-unavailable','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':[str(script),'--request','{request_prompt}','--htrace','{trace_path}',
                                     '--root-causes-out','{output_json}']} ]})
    summary,decisions=delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config)
    assert summary['unknown']==1
    assert decisions[0]['outcome']=='insufficient'
    assert decisions[0]['stop_reason']=='codrax_conclusion_unavailable'
    assert finding['hypotheses'][0]['mechanism']=='unknown'


def test_codrax_delegation_kills_active_child_when_run_is_cancelled(tmp_path):
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank','metric_id':'m1',
        'count':1,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},'selection':{'selected':True},
        'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],'evidence_refs':[]}
    config=validate_config({'enabled':True,'semantic_version':'cancel-v1','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':['-c','import time;time.sleep(30)','{output_json}']} ]})
    checks={'count':0}
    def cancel_after_child_starts():
        checks['count']+=1
        return checks['count']>=2
    with pytest.raises(CodraxCancelled,match='cancelled'):
        delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config,
                 cancel_check=cancel_after_child_starts)
    assert not list((tmp_path/'run').glob('codrax/*/result.json'))


def test_rejects_unknown_codrax_delivery_schema():
    value=artifact();value['artifact_schema_version']=2
    with pytest.raises(ValueError,match='artifact_schema_version must be 1'):
        _normalize_result(value)


def test_enabled_codrax_requires_explicit_disk_artifact_placeholder():
    with pytest.raises(ValueError,match='output_json.*required'):
        validate_config({'enabled':True,'semantic_version':'v1','executables':[
            {'path':sys.executable,'args':['--request','{request_prompt}']} ]})


def test_codrax_text_probe_distinguishes_binary_sys(tmp_path):
    binary=tmp_path/'capture.sys';binary.write_bytes(b'\x00\x13\x01\x02binary')
    assert _codrax_text_path({'path':str(binary),'format':'openharmony_sys'}) is None
    text_trace=tmp_path/'capture-text.sys'
    text_trace.write_text('# trace\nworker-1 [000] 1.000000: tracing_mark_write: B|1|doFrame\n',encoding='utf-8')
    assert _codrax_text_path({'path':str(text_trace),'format':'openharmony_sys'})==str(text_trace)


@pytest.mark.parametrize('legacy_cwd',[False,True])
def test_codrax_runs_beneath_trace_directory_and_writes_absolute_artifact(tmp_path,legacy_cwd):
    from perfsage.vnext.codrax_runner import _execute
    trace_dir=tmp_path/'capture';trace_dir.mkdir()
    trace=trace_dir/'frame.ftrace';trace.write_text(TRACE_EVENT,encoding='utf-8')
    script=tmp_path/'cwd_probe.py'
    script.write_text(
        'import json,os,sys\n'
        'json.dump({"artifact_schema_version":1,"status":"unavailable",'
        '"reason_code":json.dumps({"cwd":os.getcwd(),"trace":sys.argv[2],"prompt":sys.argv[3]})},open(sys.argv[1],"w",encoding="utf-8"))\n',encoding='utf-8')
    request={'observation_id':'frame-1','trace':{'path':str(trace)},'frame':{
        'thread_id':10,'start_time_us':100,'end_time_us':200},'metric':{'kind':'jank'},
        'preliminary':{},'scope':{}}
    endpoint={'id':'probe','path':sys.executable,'args':[str(script),'{output_json}','{trace_path}','{request_prompt}']}
    if legacy_cwd:endpoint['cwd']=str(tmp_path)
    for index in range(2):
        folder=trace_dir if index==0 else tmp_path/'other-capture'
        folder.mkdir(exist_ok=True);current=folder/'frame.ftrace';current.write_text(TRACE_EVENT)
        request['trace']['path']=str(current);request['observation_id']='frame-'+str(index+1)
        result=_execute(endpoint,tmp_path/'perfsage-output'/'codrax',request,30)
        received=json.loads(result['result']['reason_code'])
        assert Path(received['trace']).name=='frame-context.ftrace'
        assert Path(received['cwd'])==Path(received['trace']).parent
        assert Path(received['trace']).read_bytes()==b'# tracer: nop\n'+current.read_bytes()
        assert 'TID=10' in received['prompt'] and '100..200' in received['prompt']
        assert (tmp_path/'perfsage-output'/'codrax'/request['observation_id']/'result.json').is_file()


def test_codrax_defaults_generate_arguments_and_ignore_legacy_cwd(tmp_path):
    from perfsage.vnext.codrax_runner import validate_config
    result=validate_config({'enabled':True,'semantic_version':'test',
        'executables':[{'id':'one','path':sys.executable,'cwd':str(tmp_path/'missing')}]})
    endpoint=result['executables'][0]
    assert 'cwd' not in endpoint
    assert endpoint['args']==['--request','{request_prompt}','--htrace','{trace_path}',
                              '--root-causes-out','{output_json}']


def test_codrax_rejects_unknown_argument_placeholder_before_execution():
    with pytest.raises(ValueError,match='unknown placeholder'):
        validate_config({'enabled':True,'semantic_version':'v1','executables':[
            {'path':sys.executable,'args':['--root-causes-out','{output_json}','{typo}']} ]})


def test_delegate_reads_on_disk_json_and_updates_finding(tmp_path,caplog):
    script=tmp_path/'fake_codrax.py'
    script.write_text(
        'import argparse,json,pathlib\n'
        'p=argparse.ArgumentParser();p.add_argument("--request");p.add_argument("--htrace");'
        'p.add_argument("--root-causes-out");p.add_argument("--report-md");a=p.parse_args()\n'
        'from pathlib import Path\n'
        'if a.report_md:Path(a.report_md).write_text("# 回答\\npublic answer",encoding="utf-8")\n'
        'pathlib.Path(a.root_causes_out).parent.mkdir(parents=True,exist_ok=True)\n'
        'json.dump({"artifact_schema_version":1,"status":"available","trace_root_causes":'
        '{"schema_version":2,"root_causes":[{"rank":1,"category":"synchronous_binder",'
        '"thread_name":"main","resource_name":"binder","impact_seconds":0.02,'
        '"impact_caliber":"effective_attribution","causal_qualifier":"proven","summary":"binder wait",'
        '"description":"main waits for binder worker","evidence":["20 ms"]}]}},'
        'open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank','metric_id':'m1',
        'count':3,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},
        'selection':{'selected':True},'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],
        'evidence_refs':[]}
    config=validate_config({'enabled':True,'semantic_version':'test-v1','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':[str(script),'--request','{request_prompt}','--htrace','{trace_path}',
                                     '--root-causes-out','{output_json}']} ]})
    summary,decisions=delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config)
    assert summary['succeeded']==1 and summary['failed']==0
    assert finding['hypotheses'][0]['source']=='codrax'
    assert finding['hypotheses'][0]['reason']=='main waits for binder worker'
    assert decisions[0]['action']=='delegate_codrax'
    assert any('stage=codrax_single_frame progress=1/1' in record.message for record in caplog.records)


def test_delegate_never_accepts_a_stale_on_disk_result(tmp_path):
    script=tmp_path/'fake_codrax_no_output.py'
    script.write_text('import sys\nsys.exit(0)\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank','metric_id':'m1',
        'count':1,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},'selection':{'selected':True},
        'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],'evidence_refs':[]}
    run=tmp_path/'run';stale=run/'codrax'/'o1'/'result.json';stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps(artifact([{'description':'stale','category':'stale'}])),encoding='utf-8')
    config=validate_config({'enabled':True,'semantic_version':'test-stale','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':[str(script),'{output_json}']}]})
    summary,decisions=delegate(run,[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config)
    assert summary['failed']==1 and summary['succeeded']==0
    assert decisions[0]['outcome']=='failed'
    assert 'did not create' in summary['results'][0]['error']
    assert not stale.exists()


def test_delegate_uses_root_causes_file_and_ignores_stdout_json(tmp_path):
    script=tmp_path/'fake_codrax_stdout_and_file.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--root-causes-out");a=p.parse_args()\n'
        'print(json.dumps({"status":"explained","conclusions":[{"cause":"wrong stdout result"}]}))\n'
        'json.dump({"artifact_schema_version":1,"status":"available","trace_root_causes":'
        '{"schema_version":2,"root_causes":[{"rank":1,"category":"synchronous_binder","thread_name":"main",'
        '"impact_seconds":0.001,"impact_caliber":"effective_attribution",'
        '"causal_qualifier":"proven","summary":"binder wait",'
        '"description":"correct file result","evidence":["binder evidence"]}]}},'
        'open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank',
        'metric_id':'m1','count':1,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},
        'selection':{'selected':True},'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],
        'evidence_refs':[]}
    config=validate_config({'enabled':True,'semantic_version':'test-file-contract','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':[str(script),'--root-causes-out','{output_json}']} ]})
    summary,_=delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config)
    assert summary['succeeded']==1
    assert finding['hypotheses'][0]['reason']=='correct file result'


def test_delegate_preserves_every_codrax_root_cause_for_version_grouping(tmp_path):
    script=tmp_path/'fake_codrax.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request");p.add_argument("--htrace");'
        'p.add_argument("--root-causes-out");p.add_argument("--report-md");a=p.parse_args()\n'
        'from pathlib import Path\n'
        'if a.report_md:Path(a.report_md).write_text("# 回答\\npublic answer",encoding="utf-8")\n'
        'json.dump({"artifact_schema_version":1,"status":"available","trace_root_causes":'
        '{"schema_version":2,"root_causes":['
        '{"rank":1,"category":"synchronous_binder","thread_name":"main","impact_seconds":0.002,'
        '"impact_caliber":"effective_attribution","causal_qualifier":"proven",'
        '"summary":"binder wait","description":"main waits for worker","evidence":["binder evidence"]},'
        '{"rank":2,"category":"compute_supply_shortage","impact_seconds":0.001,'
        '"impact_caliber":"window_projection","causal_qualifier":"frame_unproven",'
        '"summary":"cpu supply","description":"worker is runnable","evidence":["runnable evidence"]}]}}'
        ',open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding={'observation_id':'o1','source_id':'s1','side':'target','metric_kind':'jank','metric_id':'m1',
        'count':1,'thread_id':10,'start_ns':1000,'end_ns':3000,'scope':{},'selection':{'selected':True},
        'analysis_depth':'deep','result':{'unknown_ns':0},
        'hypotheses':[{'status':'insufficient','mechanism':'unknown','reason':'missing'}],'evidence_refs':[]}
    config=validate_config({'enabled':True,'semantic_version':'test-v2','min_residual_duration_ms':0,'executables':[{ 
        'path':sys.executable,'args':[str(script),'--request','{request_prompt}','--htrace','{trace_path}',
                                     '--root-causes-out','{output_json}']} ]})
    summary,decisions=delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace),'sha256':'x'}],config)
    assert summary['succeeded']==1
    codrax_rows=[row for row in finding['hypotheses'] if row.get('source')=='codrax']
    assert [row['mechanism'] for row in codrax_rows]==['synchronous_binder','compute_supply_shortage']
    assert [row['status'] for row in codrax_rows]==['supported','candidate']
    assert len(decisions[0]['candidate_hypotheses'])==2


def test_codrax_unproven_result_preserves_local_frame_conclusion(tmp_path):
    script=tmp_path/'candidate.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--root-causes-out");a=p.parse_args()\n'
        'json.dump({"artifact_schema_version":1,"status":"available","trace_root_causes":'
        '{"schema_version":2,"root_causes":[{"rank":1,"category":"compute_supply_shortage",'
        '"impact_seconds":0.001,"impact_caliber":"window_projection",'
        '"causal_qualifier":"not_applicable","summary":"candidate",'
        '"description":"candidate only","evidence":["frequency observed"]}]}},'
        'open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    trace=tmp_path/'trace.txt';trace.write_text(TRACE_EVENT,encoding='utf-8')
    finding=eligibility_finding()
    original=list(finding['hypotheses'])
    config=validate_config({'enabled':True,'semantic_version':'candidate-v1',
        'min_residual_duration_ms':0,'executables':[{'path':sys.executable,
        'args':[str(script),'--root-causes-out','{output_json}']}]})
    summary,_=delegate(tmp_path/'run',[finding],[{'source_id':'s1','path':str(trace)}],config)
    assert summary['candidate']==1 and summary['supported']==0
    assert finding['hypotheses'][0]==original[0]
    assert finding['hypotheses'][1]['source']=='codrax'


