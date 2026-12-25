"""Candidate probe checks real owned native tools without external model calls."""
import pytest
import json
from pathlib import Path

from release_probe import probe_owned_tools,tool_request
from test_workbench_app import service


@pytest.mark.parametrize('window_ms',[None,200,500])
@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
def test_acceptance_trace_has_native_frame_windows(tmp_path,window_ms,format):
    import base64
    import hashlib
    from release_probe import ACCEPTANCE_TRACE
    from release_probe_service import baseline_trace
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config,_source
    sources=[]
    for side,raw in [('target',ACCEPTANCE_TRACE),('baseline',baseline_trace(ACCEPTANCE_TRACE))]:
        if format=='openharmony_sys':
            fixture=json.loads((Path(__file__).resolve().parents[1]/'deploy/workbench-linux/acceptance-sys.json').read_text('utf-8'))
            item=fixture['traces'][side];raw=base64.b64decode(item['base64'],validate=True)
            assert hashlib.sha256(raw).hexdigest()==item['sha256']
        path=tmp_path/(side+('.sys' if format=='openharmony_sys' else '.ftrace'));path.write_bytes(raw)
        sources.append(_source(side,path,side=side,format=format,sha256=hashlib.sha256(raw).hexdigest(),
            test_case_name='acceptance',test_case_execution_id='A'))
    config=_config('frame_duration')
    request=_request(dict(run_id='probe-frame-window',config=config,sources=sources,metrics=[],local_scopes=[]),
        'probe-frame-window','probe-frame-window',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,
        input_assets=[dict(s,cache_directory=str(tmp_path/(s['source_id']+'-facts'))) for s in sources])
    if window_ms is not None:request['frame_fact_window_ms']=window_ms
    outcome=native_unit.execute(request)
    analysis=outcome['analysis']
    rows=[row for row in analysis['findings'] if row['side']=='target' and row['metric_kind']=='jank']
    assert len(rows)==1
    from perfsage.vnext.legacy_report_adapter import adapt
    card=adapt(analysis)['frame']['items'][0]
    assert card['target']['frame_duration_ms']==90.0
    assert card['baseline_match']['matched'] and card['baseline']['frame_duration_ms']==60.0
    assert card['target']['analysis_results'][0]['status']=='supported'
    from perfsage.vnext.frame_card_records import prepare
    saved=prepare(outcome,request['manifest'])['analysis']
    reverse,=[row['frame_card'] for row in saved['findings'] if row['side']=='baseline' and row['metric_kind']=='jank']
    assert reverse['comparison_direction']=='baseline_to_target'
    assert reverse['baseline']['frame_duration_ms']==90.0
    assert reverse['target']['frame_attribution_difference']['duration_us']==-30000
    forward,=[row['frame_card'] for row in saved['findings'] if row['side']=='target' and row['metric_kind']=='jank']
    assert forward['target']['vsync_id']==reverse['baseline']['vsync_id']
    assert forward['baseline']['vsync_id']==reverse['target']['vsync_id']
    assert forward['baseline_match']['score']==reverse['baseline_match']['score']


def test_comparison_probe_uses_public_intake_case_identity(tmp_path):
    from release_probe import ACCEPTANCE_TRACE
    from release_probe_service import ServiceProbe,baseline_trace
    from perfsage.vnext.configuration import load_configuration
    from perfsage.workbench.app import create_app
    from fastapi.testclient import TestClient
    app=create_app(tmp_path/'service',hosts=('testserver',),origins=('http://testserver',))
    client=TestClient(app)
    probe=ServiceProbe(app,client,load_configuration())
    data=[probe.upload_case('target.ftrace',ACCEPTANCE_TRACE),
          probe.upload_case('baseline.ftrace',baseline_trace(ACCEPTANCE_TRACE))]
    request=dict(request_key='case-probe',dataset_ids=[row['id'] for row in data],
        profile_id='probe',kind='trace',test_case_names=['acceptance'],
        dataset_roles={data[0]['id']:'target',data[1]['id']:'baseline'})
    assert probe.post('/jobs',request)['status']=='queued'
    # Bare uploads have no case identities and can compare all inputs.
    bare=[probe.upload('plain-target.ftrace',ACCEPTANCE_TRACE),
          probe.upload('plain-baseline.ftrace',baseline_trace(ACCEPTANCE_TRACE))]
    request.update(request_key='bare-probe',dataset_ids=[row['id'] for row in bare],
        dataset_roles={bare[0]['id']:'target',bare[1]['id']:'baseline'})
    request.pop('test_case_names')
    response=client.post(probe.base+'/jobs',headers=probe.headers,json=request)
    assert response.status_code==202,response.text


def test_service_probe_failure_keeps_original_worker_error(service,monkeypatch):
    import sys
    from perfsage.workbench import worker
    from release_probe_service import ServiceProbe
    from test_workbench_artifacts import registered
    store,_=registered(service)
    probe=object.__new__(ServiceProbe);probe.store=store
    def fail(store,identity,attempt):
        print('RuntimeError: original-agent-step: missing executable',file=sys.stderr)
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='failed',error_code='worker_failed' WHERE id=?",(identity,))
    monkeypatch.setattr(worker,'execute_job',fail)
    with pytest.raises(ValueError,match='worker_error=.*original-agent-step: missing executable'):
        probe.execute('job')


def reverse_probe_row():
    return dict(side='baseline',source_id='b',metric_kind='jank',frame_result_complete=True,frame_card=dict(
        comparison_direction='baseline_to_target',baseline_match=dict(matched=True,score=.85),
        target=dict(vsync_id=2,frame_duration_ms=60.0,frame_attribution_difference=dict(status='measured',duration_us=-30000)),
        baseline=dict(source_id='t',vsync_id=1,frame_duration_ms=90.0)))


@pytest.mark.parametrize('fault',[None,'coverage','source','complete','duration','baseline','matching','root','count',
    'difference_admission','difference_results','conclusion_mode','baseline_root','reverse_sign','reverse_missing','reverse_direction',
    'reverse_source','reverse_id','reverse_score'])
def test_final_card_acceptance_rejects_missing_or_incorrect_business_results(fault):
    from release_probe_service import verify_trace_result
    from perfsage.vnext.frame_card_records import SCHEMA
    card=dict(target=dict(vsync_id=1,frame_duration_ms=90.0,analysis_results=[dict(status='supported',evidence='actual running')]),
              baseline=dict(source_id="b",vsync_id=2,frame_duration_ms=60.0,analysis_results=[dict(status='supported',evidence='baseline running')]),
              baseline_match=dict(matched=True,score=.85),difference_investigation=dict(status='baseline_jank_not_compared'),
              difference_results=[],conclusion_mode='target')
    row=dict(side='target',source_id='t',metric_kind='jank',frame_result_complete=True,frame_card=card)
    data=dict(frame_card_schema=SCHEMA,coverage=dict(invalid_traces=0),
              sources=[dict(side=side,status='observed') for side in ('target','baseline')],
              findings=[row,reverse_probe_row()],overview=dict(version_comparison=dict(target_frame_count=1,baseline_frame_count=1)))
    if fault=='coverage':data['coverage']['invalid_traces']=1
    elif fault=='source':data['sources'][0]['status']='failed'
    elif fault=='complete':row['frame_result_complete']=False
    elif fault=='duration':card['target']['frame_duration_ms']=89.0
    elif fault=='baseline':card['baseline']['frame_duration_ms']=61.0
    elif fault=='matching':card['baseline_match']['matched']=False
    elif fault=='root':card['target']['analysis_results']=[]
    elif fault=='count':data['overview']['version_comparison']['baseline_frame_count']=0
    elif fault=='difference_admission':card['difference_investigation']['status']='explained'
    elif fault=='difference_results':card['difference_results']=[dict(root_cause_id='function_load',function='measure')]
    elif fault=='conclusion_mode':card['conclusion_mode']='difference'
    elif fault=='baseline_root':card['baseline']['analysis_results']=[]
    elif fault=='reverse_sign':data['findings'][1]['frame_card']['target']['frame_attribution_difference']['duration_us']=30000
    elif fault=='reverse_missing':data['findings'].pop()
    elif fault=='reverse_direction':data['findings'][1]['frame_card'].pop('comparison_direction')
    elif fault=='reverse_source':data['findings'][1]['frame_card']['baseline']['source_id']='other'
    elif fault=='reverse_id':data['findings'][1]['frame_card']['baseline']['vsync_id']=3
    elif fault=='reverse_score':data['findings'][1]['frame_card']['baseline_match']['score']=.55
    if fault is None:verify_trace_result(data,1,1)
    else:
        with pytest.raises(AssertionError):verify_trace_result(data,1,1)


@pytest.mark.parametrize('fault',[None,'missing_target','extra_target','incomplete_baseline'])
def test_final_card_acceptance_counts_targets_with_retained_baseline_cards(fault):
    from copy import deepcopy
    from release_probe_service import verify_trace_result
    from perfsage.vnext.frame_card_records import SCHEMA
    target=dict(side='target',source_id='t',metric_kind='jank',frame_result_complete=True,frame_card=dict(
        target=dict(vsync_id=1,frame_duration_ms=90.0,analysis_results=[dict(status='supported',evidence='running')]),
        baseline=dict(source_id="b",vsync_id=2,frame_duration_ms=60.0,analysis_results=[dict(status='supported',evidence='baseline running')]),
        baseline_match=dict(matched=True,score=.85),difference_investigation=dict(status='baseline_jank_not_compared'),
        difference_results=[],conclusion_mode='target'))
    baseline=reverse_probe_row()
    data=dict(frame_card_schema=SCHEMA,coverage=dict(invalid_traces=0),
        sources=[dict(side=side,status='observed') for side in ('target','baseline')],
        findings=[target,baseline],
        overview=dict(version_comparison=dict(target_frame_count=1,baseline_frame_count=1)))
    if fault=='missing_target':data['findings'].remove(target)
    elif fault=='extra_target':data['findings'].append(deepcopy(target))
    elif fault=='incomplete_baseline':baseline['frame_result_complete']=False
    if fault is None:verify_trace_result(data,1,1)
    else:
        with pytest.raises(AssertionError):verify_trace_result(data,1,1)


def test_synthetic_loopback_probe_ignores_shell_proxy_and_restores_environment(monkeypatch):
    import os
    from release_probe import ACCEPTANCE_TRACE
    from release_probe_service import version_provider
    from perfsage.workbench.version_provider import HttpVersionProvider
    from perfsage.workbench.version_source_contract import options_request
    for key in ('HTTP_PROXY','HTTPS_PROXY','http_proxy','https_proxy'):
        monkeypatch.setenv(key,'http://127.0.0.1:1')
    for key in ('NO_PROXY','no_proxy'):monkeypatch.setenv(key,'')
    before=dict(os.environ)
    with version_provider(ACCEPTANCE_TRACE) as (settings,calls):
        reply=HttpVersionProvider(settings).catalog(options_request('products'))
        assert reply['items'][0]['id']=='p' and calls[0]['action']=='products'
    assert dict(os.environ)==before


@pytest.mark.parametrize('has_baseline',[False,True])
def test_synthetic_operation_answer_survives_saved_statistics_projection(tmp_path,has_baseline,monkeypatch):
    from release_probe import ACCEPTANCE_TRACE
    from release_probe_service import version_provider
    from test_operation_agent_summary import setup
    from perfsage.vnext import operation_agent_summary as ops
    from perfsage.vnext.operation_count_projection import operation_comparison
    from perfsage.vnext.summary_agent import invoke_summary
    # This small fixture has saved facts but no Trace. Exercise the actual
    # LangChain HTTP/evidence protocol here; full probe owns Codrax/native flow.
    def saved_summary(*args,**kwargs):
        kwargs.pop('investigations',None)
        return invoke_summary(*args,**kwargs)
    monkeypatch.setattr(ops,'invoke_summary',saved_summary)
    monkeypatch.setattr('perfsage.vnext.summary_agent.invoke_summary',saved_summary)
    context,result=setup(tmp_path,[2])
    result['report_layout']=dict(has_baseline=has_baseline)
    if not has_baseline:
        result['findings'].rows=[row for row in result['findings'].rows if row['side']=='target']
        result['overview']['version_comparison']['baseline_frame_count']=0
        result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,3,0)
    with version_provider(ACCEPTANCE_TRACE) as (provider,calls):
        context.summary_model=dict(enabled=True,endpoints=[dict(id='console',
            url=provider['metadata_url'].rsplit('/',1)[0]+'/chat/completions',model='synthetic-summary',api_key='synthetic')])
        if not has_baseline:
            # This statistics-only fixture exercises the single_operation JSON protocol.
            # version_target covers the default graph with real measure points.
            context.summary_model['operation_harness']=None
        output=ops.add_summaries(context,result)
    if not has_baseline:
        from perfsage.vnext.single_version_summary import SCHEMA
        summary=output['overview']['agent_version_summary']
        row,=output['overview']['operation_comparison']['rows']
        assert summary['status']=='succeeded' and summary['schema']==SCHEMA
        assert row['target_count']==3 and row['operation_evidence']['schema']==SCHEMA
        operation_summary=row['operation_evidence']['operation_summary']
        assert operation_summary['phase']=='first'
        assert operation_summary['overview']['text']=='SYNTHETIC_OPERATION_SUMMARY_FIRST'
        assert [item['phase'] for item in calls if item['action']=='summary_model']==['operation-first']
        return
    analysis=output['overview']['operation_comparison']['rows'][0]['agent_analysis']
    assert analysis['status']=='succeeded'
    assert len(analysis['issues'])==1
    assert 'SYNTHETIC_DIRECT_SUMMARY' in analysis['synthesis']['issues'][0]['detail']
    summary=output['overview']['agent_version_summary']
    from perfsage.vnext.summary_agent import SCHEMA
    assert summary['transport']==SCHEMA
    assert 'SYNTHETIC_DIRECT_SUMMARY' in summary['html']
    assert [row['phase'] for row in calls if row.get('action')=='summary_model']==[
        'query','read','answer','review','operation-read-0','query','read','answer','review']


def test_synthetic_frame_review_preserves_candidate_ids():
    from release_probe_service import synthetic_summary_message
    candidates=[dict(id=key,supplement={key:dict(depth=dict(status='measured'))}) for key in ('b','a')]
    payload=dict(scope='frame_decision',operation='scroll',candidates=candidates)
    reply,phase=synthetic_summary_message(dict(messages=[dict(role='user',content=json.dumps(payload))]))
    assert phase=='frame-decision'
    decisions=json.loads(reply['content'])['decisions']
    assert [row['id'] for row in decisions]==['b','a']
    assert all(row['action']=='investigate' and row['verification']=='mechanism' for row in decisions)


@pytest.mark.parametrize('phase',['first','revised'])
def test_synthetic_paired_summary_accepts_frame_balance_and_rejects_unknown_fields(phase):
    from release_probe_service import synthetic_summary_message
    from perfsage.vnext.operation_summary_evidence import EVIDENCE_SCHEMA

    payload=dict(schema=EVIDENCE_SCHEMA,scope='operation_comparison',phase=phase,
        facts={'F1':dict(kind='execution_coverage')},investigation={},omitted_facts=0,
        frame_count_balance=dict(text='双方均丢帧 1 对。',target_frames=[dict(status='jank')]),
        evidence_lookup={},frame_followup=[],focus_questions=[])
    def request():
        return synthetic_summary_message(dict(tools=[dict(type='function')],
            messages=[dict(role='system'),dict(role='user',content=json.dumps(payload))]))
    assert request()[1]=='operation-'+phase
    payload['unexpected']=True
    with pytest.raises(AssertionError,match='unexpected'):
        request()


@pytest.mark.parametrize('ranking',[dict(issue_order=['1']),
    dict(regression_by_status=[dict(status='jank',frames=1)],unique_target_frames={'a':dict(finding_ids=['1'])})])
def test_synthetic_priority_keeps_revision_marker_without_frame_counts(ranking):
    from release_probe_service import synthetic_summary_message
    payload=dict(scope='operation_comparison',findings={'1':dict(title='测量负载')},
        draft_overview='SYNTHETIC_OPERATION_SUMMARY_REVISED 目标丢帧 1 帧。',**ranking)
    message,phase=synthetic_summary_message(dict(messages=[dict(role='user',content=json.dumps(payload))]))
    assert phase=='operation-priority'
    answer=json.loads(message['content'])
    assert answer['priorities']=={'1':'P3'}
    assert answer['overview']==[dict(finding_id='1',text='SYNTHETIC_OPERATION_SUMMARY_REVISED 界面测量负载增加。')]


def test_synthetic_operation_revision_cites_required_saved_evidence():
    from release_probe_service import synthetic_summary_message
    from perfsage.vnext.operation_summary import _validate
    from perfsage.vnext.operation_summary_evidence import EVIDENCE_SCHEMA

    facts={ref:dict(kind=kind,allowed_claims=[]) for ref,kind in (
        ('F1','preanalysis'),('F2','startup_frame_evidence'),
        ('F3','execution_coverage'),('F4','application_behavior'))}
    payload=dict(schema=EVIDENCE_SCHEMA,scope='operation_comparison',phase='revised',facts=facts,
        investigation=dict(without_structured_evidence=1),omitted_facts=0,
        first_summary=dict(overview='SYNTHETIC_OPERATION_SUMMARY_FIRST',items=[]))
    message,phase=synthetic_summary_message(dict(
        messages=[dict(role='system'),dict(role='user',content=json.dumps(payload))],
        response_format={'type':'json_object'}))
    assert phase=='operation-revised'
    summary=_validate(json.loads(message['content']),facts)
    assert summary['overview']['text']=='SYNTHETIC_OPERATION_SUMMARY_REVISED'
    assert set(summary['overview']['refs'])=={'F2','F3','F4'}


@pytest.mark.parametrize('stage',['final_summary','final_review'])
def test_synthetic_summary_accepts_isolated_final_data_and_keeps_wire_guards(stage):
    from release_probe_service import synthetic_summary_message
    frame=dict(observation_id='saved-frame',conclusions=[dict(root_cause_ref='saved-root')])
    snapshot=dict(stage=stage,initial=dict(inventory={}),delivered_data=[
        dict(tool='query_facts',arguments={},result=dict(facts=[dict(side='target')])),
        dict(tool='read_evidence',arguments=dict(observation_id='saved-frame'),
             result=dict(fact=frame,fully_read=True,next_part=None))])
    payload=dict(tool_choice='none',response_format={'type':'json_object'},messages=[
        dict(role='system',content='JSON finalization'),dict(role='user',content=json.dumps(snapshot))])
    message,phase=synthetic_summary_message(payload)
    assert phase==('review' if stage=='final_review' else 'answer')
    assert json.loads(message['content'])['issues'][0]['evidence_refs']==['saved-frame']
    for field,value in [('tool_choice','auto'),('response_format',{'type':'text'}),
                        ('messages',[*payload['messages'],dict(role='tool',tool_call_id='old',content='{}')])]:
        with pytest.raises(AssertionError):synthetic_summary_message(dict(payload,**{field:value}))


@pytest.mark.parametrize('synthesis',[False,True])
@pytest.mark.parametrize('stage',['final_summary','final_review'])
def test_synthetic_version_summary_only_reads_complete_saved_operation_pages(stage,synthesis):
    from release_probe_service import synthetic_summary_message
    from perfsage.vnext.summary_agent import _operation_summary_pages
    existing=dict(summary='SYNTHETIC_DIRECT_SUMMARY prior validated answer',summary_evidence_refs=['frame'],
        highlights=[],issues=[],other_issues='',limitations='saved')
    row=dict(operation_id='op',status='succeeded',synthesis=existing if synthesis else {},
        frame_results=[dict(status='succeeded',answer_markdown='"\\中\n'*12000,
                            target_frame=dict(observation_id='frame'))])
    pages=_operation_summary_pages(row,lambda:None)
    assert len(pages)>1
    delivered=[dict(tool='read_operation_summary',arguments=dict(operation_id='op',part=index),
        result=dict(summary=page,next_part=index+1 if index+1<len(pages) else None)) for index,page in enumerate(pages)]
    initial=dict(inventory=dict(scope='saved_operation_results_only'),operation_summary_status=[dict(operation_id='op')])
    snapshot=dict(stage=stage,initial=initial,delivered_data=delivered)
    def payload(data):return dict(tool_choice='none',response_format={'type':'json_object'},messages=[
        dict(role='system',content='JSON'),dict(role='user',content=json.dumps(data))])
    message,phase=synthetic_summary_message(payload(snapshot))
    answer=json.loads(message['content'])
    assert phase==('review' if stage=='final_review' else 'answer')
    assert answer['summary_evidence_refs']==['frame'] and answer['issues']==[]
    if synthesis:assert answer==existing
    incomplete=dict(snapshot,delivered_data=delivered[:-1])
    with pytest.raises(AssertionError):synthetic_summary_message(payload(incomplete))
    native=dict(snapshot,delivered_data=[*delivered,dict(tool='query_facts',arguments={},result={})])
    with pytest.raises(AssertionError):synthetic_summary_message(payload(native))


@pytest.mark.parametrize('damage',['checksum','index','string_gap'])
def test_synthetic_saved_operation_fragments_reject_corruption(damage):
    from copy import deepcopy
    from release_probe_service import _restore_summary_pages
    from perfsage.vnext.summary_agent import _operation_summary_pages
    row=dict(operation_id='op',answer='"\\中\n'*10000)
    pages=_operation_summary_pages(row,lambda:None)
    assert _restore_summary_pages(pages)==dict(record_kind='operation_summary',**row)
    broken=deepcopy(pages)
    fragments=[fragment for page in broken for fragment in page]
    if damage=='checksum':fragments[0]['value']='changed'
    elif damage=='index':fragments[0]['fragment_index']=99
    else:next(part for part in fragments if part.get('string_span'))['string_span']['start_char']=1
    with pytest.raises(AssertionError):_restore_summary_pages(broken)


@pytest.mark.parametrize('payload',[
    dict(model='wrong-model',stream=False,messages=[]),
    dict(model='synthetic-summary',stream='false',messages=[]),
    dict(model='synthetic-summary',stream=False,messages=[dict(role='user',content='{}')]),
])
def test_synthetic_model_rejects_bad_protocol_with_diagnostics_and_closes(payload):
    import httpx
    from release_probe import ACCEPTANCE_TRACE
    from release_probe_service import version_provider
    with httpx.Client(trust_env=False,timeout=2) as client:
        with version_provider(ACCEPTANCE_TRACE) as (provider,calls):
            url=provider['metadata_url'].rsplit('/',1)[0]+'/chat/completions'
            response=client.post(url,json=payload)
            assert response.status_code==400
            error=response.json()
            assert error['error']['step']=='synthetic_summary_request'
            assert error['error']['message'] and error['model']==payload['model']
            assert calls==[]
        with pytest.raises((httpx.ConnectError,httpx.ConnectTimeout)):client.post(url,json=payload)


@pytest.mark.parametrize('batch',[
    ['first','select','write','first','select','write'],
    ['first','first','select','select','write','write'],
    ['first','select','first','write','select','write'],
])
def test_single_summary_probe_accepts_interleaved_operations(batch):
    from release_probe_service import verify_single_summary_phases
    first=['single-'+phase for phase in batch]
    revised=[phase.replace('first','revised') for phase in first]
    phases=(['followup']+first+['frame-decision']*2+revised+
            ['version-plan','version-write','version-audit','application-plan','application-verify','application-write','application-audit'])
    verify_single_summary_phases(dict(summary_phases=phases),2)


def test_single_summary_probe_accepts_revision_before_last_decision():
    from release_probe_service import verify_single_summary_phases
    phases=(['followup']+['single-first','single-select','single-write']*2+
            ['frame-decision','single-revised','single-select','single-write']*2+
            ['version-plan','version-write','version-audit','application-plan','application-verify','application-write','application-audit'])
    verify_single_summary_phases(dict(summary_phases=phases),2)


@pytest.mark.parametrize('fault',['missing','duplicate','single-select','single-write','frame-decision',
                                  'single-revised','version-plan','version-audit','application-plan',
                                  'application-verify','application-write','application-audit'])
def test_single_summary_probe_rejects_incomplete_or_out_of_order_calls(fault):
    from release_probe_service import verify_single_summary_phases
    phases=(['followup']+['single-first','single-select','single-write']*2+
            ['frame-decision']*2+['single-revised','single-select','single-write']*2+
            ['version-plan','version-write','version-audit','application-plan','application-verify','application-write','application-audit'])
    if fault=='missing':phases.remove('single-write')
    elif fault=='duplicate':phases[phases.index('single-write')]='single-select'
    elif fault=='single-revised':
        phases.remove(fault)
        phases.insert(phases.index('frame-decision'),fault)
    else:
        index=phases.index(fault)
        phases[index-1],phases[index]=phases[index],phases[index-1]
    with pytest.raises(AssertionError):
        verify_single_summary_phases(dict(summary_phases=phases),2)


def test_probe_imports_current_workbench_before_release_verification(tmp_path,monkeypatch):
    import release_runtime
    from release_probe import probe

    class ReachedReleaseVerification(Exception):
        pass

    def verify_release(root):
        raise ReachedReleaseVerification

    monkeypatch.setattr(release_runtime,'verify_release',verify_release)
    with pytest.raises(ReachedReleaseVerification):
        probe(tmp_path)


def test_probe_runs_service_cancel_resume_and_owned_native_checks(tmp_path,monkeypatch):
    import native_deployment
    import release_runtime
    from release_probe import probe

    # Version-transfer identities are long; keep the synthetic root short on
    # Windows too, so this Linux probe test reaches the native analysis path.
    tmp_path=tmp_path.parent/'probe';tmp_path.mkdir()

    # Source-tree execution has no sealed Linux release. Only its packaging
    # gates are replaced; all service, task and native operations remain real.
    monkeypatch.setattr(release_runtime,'verify_release',lambda root:None)
    monkeypatch.setattr(native_deployment,'verify_runtime',lambda library,root:None)
    report=probe(tmp_path)
    from release_probe import REQUIRED_SCENARIOS
    assert report['status']=='passed'
    assert [row['name'] for row in report['scenarios']]==list(REQUIRED_SCENARIOS)
    assert all(row['status']=='passed' for row in report['scenarios'])
    window_scenarios=[row for row in report['scenarios'] if (row.get('evidence') or {}).get('native_window_units')]
    assert window_scenarios
    assert all(row['evidence']['frame_fact_window_ms']==200 for row in window_scenarios)
    scenarios={row['name']:row for row in report['scenarios']}
    for name in ('trace_comparison','sys_trace_comparison','version_comparison','version_target'):
        assert scenarios[name]['evidence']['focus_phases']==['focus-plan','focus-review']
        assert scenarios[name]['evidence']['job_status']=='partial'
    from perfsage.vnext.result_store import read_result
    for name in ('trace_comparison','sys_trace_comparison','version_comparison'):
        overview=read_result(Path(scenarios[name]['evidence']['result']),('overview',))['overview']
        count=2 if name=='version_comparison' else 1
        summary=overview['agent_version_summary']
        assert summary['generation_mode']=='langchain_verified_operations'
        assert summary['investigated_operation_count']==summary['operation_count']==count
        checks=overview['main_agent']['review']['operations']
        assert len(checks)==count
        for check in checks:
            assert check['investigation']=='succeeded'
            assert check['summary_attempt']['status']=='succeeded'
            assert check['comparable_delta']==0
            assert sorted(check['gaps'])==['coverage','mechanism_unresolved','system_resources']
        evidence=scenarios[name]['evidence']
        assert evidence['agent_request_kinds']==['single_trace_interval_analysis']*count
        assert evidence['summary_phases'].count('operation-revised')==count
        assert evidence['summary_phases'][-7:]==['version-plan','version-write','version-audit',
            'application-plan','application-verify','application-write','application-audit']
    overview=read_result(Path(scenarios['version_target']['evidence']['result']),('overview',))['overview']
    checks=overview['main_agent']['review']['operations']
    assert len(checks)==2
    for check in checks:
        assert check['investigation']=='succeeded'
        assert len(check['frame_decisions']['unanswered'])==1
        assert sorted(check['gaps'])==['bottleneck','mechanism_unresolved','system_resources']
    for name,modes in (('agent_low',[]),('agent_medium',[]),('agent_high',['frame_standard']),
                       ('startup_window',['startup']),('startup_discovery',['startup']),
                       ('fence_window',[]),('version_target',['frame_standard']*2),('version_comparison',['frame_standard']*2)):
        assert scenarios[name]['evidence']['agent_modes']==modes
    assert scenarios['fence_window']['evidence']['summary_model_calls']>=1
    assert scenarios['version_target']['evidence']['summary_model_calls']>0
    assert scenarios['version_comparison']['evidence']['summary_model_calls']>0
    from release_probe_service import SERVICE_SCENARIOS,check_dispatcher
    assert all(row['evidence']['job_id'] for row in report['scenarios'][:len(SERVICE_SCENARIOS)])
    root=Path(__file__).resolve().parents[1]
    check_dispatcher(root,tmp_path)
    with pytest.raises(ValueError,match='wrong worker'):
        check_dispatcher(tmp_path,tmp_path)
    from perfsage.workbench import worker
    with monkeypatch.context() as changed:
        changed.setattr(worker,'publication_summary',lambda *_:('completed',dict(input_error_count=0)))
        with pytest.raises(ValueError,match='recovery outcome mismatch: trace_comparison'):
            check_dispatcher(root,tmp_path)
    from perfsage.workbench.storage import Store
    with Store(tmp_path/'s').db() as db:
        for name in ('trace_comparison','sys_trace_comparison'):
            saved=db.execute('SELECT request FROM jobs WHERE id=?',(scenarios[name]['evidence']['job_id'],)).fetchone()
            request=json.loads(saved['request'])
            assert request['test_case_names']==['acceptance']
            from perfsage.workbench.case_selection import choices
            for identity in request['dataset_ids']:
                dataset=db.execute('SELECT request,manifest FROM datasets WHERE id=?',(identity,)).fetchone()
                assert choices(json.loads(dataset['request']),json.loads(dataset['manifest']))==['acceptance']
        for row in report['scenarios']:
            if row['name'] not in ('version_target','version_comparison'):continue
            saved=db.execute('SELECT request FROM jobs WHERE id=?',(row['evidence']['job_id'],)).fetchone()
            assert json.loads(saved['request'])['test_case_names']==['music','scroll']
            assert row['evidence']['analyzed']==(4 if row['name']=='version_comparison' else 2)
    assert 'cancel_explicit_resume_identity' in report['checks']
    assert (tmp_path/'acceptance.json').is_file()


def test_probe_failure_saves_step_and_completed_prefix_with_original_cause(tmp_path):
    from release_probe import run_check
    report=dict(status='running',scenarios=[])
    run_check(report,tmp_path,'single_trace',lambda:{'run_id':'completed'})
    cause=OSError('synthetic checkpoint write failed')
    def fail():raise cause
    with pytest.raises(RuntimeError,match='version_comparison.*OSError.*checkpoint write failed') as caught:
        run_check(report,tmp_path,'version_comparison',fail)
    assert caught.value.__cause__ is cause
    saved=json.loads((tmp_path/'acceptance.json').read_text())
    assert saved['status']=='failed'
    assert [(row['name'],row['status']) for row in saved['scenarios']]==[
        ('single_trace','passed'),('version_comparison','failed')]


def test_probe_failure_reports_the_differing_result_field(tmp_path):
    from release_probe import assert_same_result,run_check
    report=dict(status='running',scenarios=[])
    with pytest.raises(RuntimeError,match=r'\$\.analysis\.findings\[0\]\.duration'):
        run_check(report,tmp_path,'owned_empty',lambda:assert_same_result(
            {'analysis':{'findings':[{'duration':11}]}},
            {'analysis':{'findings':[{'duration':10}]}}))
    saved=json.loads((tmp_path/'acceptance.json').read_text())
    assert '$.analysis.findings[0].duration: 11 != 10' in saved['scenarios'][0]['error']


@pytest.mark.parametrize('fault',[None,'schema','missing','negative','float','bool','status','duration','other_elapsed'])
def test_rerun_comparison_only_allows_valid_runnable_stopwatch_differences(fault):
    from copy import deepcopy
    from release_probe import assert_same_result
    expected={'analysis':{'resource':{'schema':'runnable-contention/1',
        'elapsed_ns':10,'status':'observed','duration_ns':42},'elapsed_ns':50}}
    actual=deepcopy(expected);actual['analysis']['resource']['elapsed_ns']=20
    before=deepcopy(actual);saved=deepcopy(expected)
    detail=actual['analysis']['resource']
    if fault=='schema':detail['schema']='other/1'
    elif fault=='missing':del detail['elapsed_ns']
    elif fault=='negative':detail['elapsed_ns']=-1
    elif fault=='float':detail['elapsed_ns']=20.0
    elif fault=='bool':detail['elapsed_ns']=True
    elif fault=='status':detail['status']='partial'
    elif fault=='duration':detail['duration_ns']=43
    elif fault=='other_elapsed':actual['analysis']['elapsed_ns']=51
    if fault is None:
        assert_same_result(actual,expected)
        assert actual==before and expected==saved
    else:
        with pytest.raises(AssertionError,match=r'\$\.analysis'):assert_same_result(actual,expected)


@pytest.mark.parametrize('fault',['missing','failed','duplicate','legacy'])
def test_acceptance_gate_rejects_incomplete_matrix(fault):
    from release_probe import REQUIRED_SCENARIOS
    from release_runtime import verify_probe_coverage
    report=dict(schema='codrax-release-acceptance/2',scenarios=[
        dict(name=name,status='passed') for name in REQUIRED_SCENARIOS])
    if fault=='missing':report['scenarios'].pop()
    elif fault=='failed':report['scenarios'][-1]['status']='failed'
    elif fault=='duplicate':report['scenarios'][-1]=report['scenarios'][0]
    else:report.pop('schema')
    with pytest.raises(ValueError,match='scenario coverage'):verify_probe_coverage(report)


def test_failed_analysis_scenario_never_stops_old_service(tmp_path):
    import update
    from test_release_runtime import installation,commands
    project,venv,workspace,unit=installation(tmp_path);calls=[];runner=commands(calls)
    original=unit.read_text()
    def failed_probe(args,env):
        runner(args,env)
        if any(str(value).endswith('release_probe.py') for value in args):
            path=Path(args[-1])/'acceptance.json'
            report=json.loads(path.read_text())
            report['scenarios'][-1]['status']='failed'
            path.write_text(json.dumps(report))
    with pytest.raises(ValueError,match='scenario coverage'):
        update.perform(project,project/'runtime/build/matrix-failure',venv,workspace,
            project/'runtime/backups',failed_probe,check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert ['systemctl','stop','perfsage'] not in calls
    assert unit.read_text()==original


def test_nonempty_owned_probe_matches_json_transport_and_keeps_primary_conclusion(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    config=load_configuration();config['jank_detection']['mode']='frame_duration'
    request=tool_request(config,tmp_path)
    original=native_unit.execute(request)
    restored=probe_owned_tools(request,tmp_path/'checkpoint')
    assert restored['analysis']['findings']
    assert restored['analysis']['impact_attribution']==original['analysis']['impact_attribution']


def test_owned_probe_rejects_empty_tool_plan(tmp_path):
    from test_native_result_stream import execution_request
    with pytest.raises(ValueError,match='nonempty synthetic codrax'):
        probe_owned_tools(execution_request(tmp_path),tmp_path/'checkpoint')
    assert not (tmp_path/'checkpoint').exists()


def test_empty_owned_probe_reads_records_in_io_plan_envelope(tmp_path):
    from test_native_result_stream import execution_request
    restored=probe_owned_tools(execution_request(tmp_path),tmp_path/'checkpoint',require_nonempty=False)
    assert restored['analysis']['findings']


@pytest.mark.parametrize('fault',[None,'numeric_type','unknown_field','primary','impact','io_tasks','owned_plan'])
def test_probe_orchestration_rejects_differences_without_relaxing_comparison(tmp_path,monkeypatch,fault):
    from copy import deepcopy
    from perfsage import native_unit
    from perfsage.vnext import native_checkpoints
    original={'analysis':{'findings':[{'primary_conclusion':{'cause':'saved'}}],
        'impact_attribution':{'duration':10},'count':1}}
    expected=deepcopy(original)
    if fault=='primary':expected['analysis']['findings'][0]['primary_conclusion']['cause']='changed'
    if fault=='impact':expected['analysis']['impact_attribution']['duration']=11
    restored=deepcopy(expected)
    if fault=='numeric_type':restored['analysis']['count']=1.0
    if fault=='unknown_field':restored['analysis']['new_field']=True
    planned={'plan':{'plan_identity':'p','codrax':[{'id':'o'}],
        'io':{'records':[{'id':'io'}] if fault=='io_tasks' else []}},'state':{}}
    monkeypatch.setattr(native_unit,'execute',lambda _:deepcopy(original))
    def tools(request):return deepcopy(planned if request['action']=='plan' else expected)
    monkeypatch.setattr(native_unit,'tools',tools)
    class Owned:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def plan_tools(self,*args):return {} if fault=='owned_plan' else deepcopy(planned)
        def apply_tools(self,*args):return self
        def write_checkpoint(self,*args,**kwargs):raise AssertionError('mock checkpoint writer must not be called')
    monkeypatch.setattr(native_unit,'execute_owned',lambda _:Owned())
    monkeypatch.setattr(native_checkpoints,'_save_native_checkpoint',lambda *a,**k:({}, {'streamed_bytes':1}))
    monkeypatch.setattr(native_checkpoints,'_load_outcome',lambda _:deepcopy(restored))
    if fault is None:assert probe_owned_tools({},tmp_path)==original
    else:
        with pytest.raises((ValueError,AssertionError)):probe_owned_tools({},tmp_path)
