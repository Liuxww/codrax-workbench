"""A16 prepared acceptance for H01 directory / U02 bounded subset / R13.

Execution requires a separately supplied exact fresh-candidate binding; merely
collecting this file or generating a plan is not native acceptance. No author
test function is called and no native result/decision is replaced.
"""
from contextlib import nullcontext
import copy
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
from perfsage import native_unit
from perfsage.vnext import tasks
from perfsage.vnext.catalog import Catalog
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.startup_milestones import first_frame_label
from test_startup_endpoint_admission_r13 import harmony_trace, NORMAL, SKIPS

OUT=ROOT/'outputs/sprint-20261018-a16/mature-integration-independent'
RUN_OUT=OUT/('attempt-'+os.environ.get('A16_MATURE_ATTEMPT','manual'))


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def record(name,value):
    RUN_OUT.mkdir(parents=True,exist_ok=True)
    (RUN_OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


@pytest.fixture(scope='module',autouse=True)
def bound_candidate():
    assert os.environ.get('A16_MATURE_BINDING'), 'Root must supply the new exact candidate binding; no default DLL or old acceptance'
    binding=json.loads(Path(os.environ['A16_MATURE_BINDING']).read_text(encoding='utf8'))
    assert binding['schema']=='a16-mature-candidate-binding/1'
    library=Path(binding['candidate']).resolve()
    assert Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()==library
    assert sha(library)==binding['artifact_sha256']
    sidecar=library.with_suffix(library.suffix+'.build.json')
    assert sha(sidecar)==binding['build_sha256']
    build=json.loads(sidecar.read_text(encoding='utf8'))
    assert build['artifact_sha256']==binding['artifact_sha256']
    names={Path(p).name for p in build['sources']}
    assert {'unit_work_evidence.cpp','unit_population.cpp','unit_scopes.cpp','analysis_unit.cpp'}<=names
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=binding['artifact_sha256'])
    expected=dict(build['sources'])
    expected.update(binding['python_sources'])
    assert {name:sha(name) for name in expected}==expected
    record('source-before.json',expected)
    yield binding
    after={name:sha(name) for name in expected}
    record('source-after.json',after)
    assert after==expected and sha(library)==binding['artifact_sha256']


@pytest.fixture(autouse=True)
def actual_calls(monkeypatch,request):
    calls=[]
    for method in ('execute','reduce'):
        original=getattr(native_unit,method)
        def delegate(value,_method=method,_original=original,**kwargs):
            serial=len(calls)
            record(request.node.name+'.%d.%s.request.json'%(serial,_method),value)
            started=time.perf_counter()
            output=_original(value,**kwargs)
            record(request.node.name+'.%d.%s.outcome.json'%(serial,_method),output)
            manifest=value.get('manifest',value.get('frozen_input',{}).get('manifest',{}))
            catalog=manifest.get('selected_history_catalog')
            analysis=output.get('analysis',output)
            calls.append(dict(method=_method,seconds=time.perf_counter()-started,
                schema=output.get('schema'),catalog_snapshot=catalog.get('snapshot_identity') if catalog else None,
                history_reviews=analysis.get('history_reviews'),
                work_queries=(analysis.get('work_evidence_summary') or {}).get('additional_queries')))
            return output
        monkeypatch.setattr(native_unit,method,delegate)
    yield calls
    record(request.node.name+'.native.json',calls)


def cfg():
    value=load_configuration();value['workers']=1;value['frame_platform']='aosp'
    value['jank_detection'].update(mode='frame_duration',frame_duration_ms=33.3)
    for key in ('codrax','llm','trace_streamer','trace_conversion','io_conversion'):value[key]={'enabled':False}
    return value


def raw(*,short=False,unknown=False,many=0):
    end=1_009_000_000 if short else 1_044_000_000
    events=[(1_000_000_000,'sched_switch: prev_comm=idle prev_pid=0 prev_state=R ==> next_comm=mature.app next_pid=42'),
        (1_001_000_000,'print: B|42|Choreographer#doFrame 91')]
    if many:
        for index in range(many):
            start=1_002_000_000+index*50_000
            events.extend([(start,'print: B|42|SameWork'),(start+20_000,'print: E')])
    else:events.extend([(1_001_000_000,'print: B|42|UniqueWork'),(end,'print: E')])
    events.extend([(end,'print: E'),(1_046_000_000,'sched_switch: prev_comm=mature.app prev_pid=42 prev_state=S ==> next_comm=idle next_pid=0'),
        (1_080_000_000,'sched_switch: prev_comm=idle prev_pid=0 prev_state=R ==> next_comm=idle next_pid=0')])
    text=''.join('mature.app-42 (42) [000] .... %.9f: %s\n'%(stamp/1e9,event) for stamp,event in events)
    return text.replace('sched_switch:','unmeasured_scheduler:') if unknown else text


def put_trace(directory,name='input',**options):
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/(name+'.ftrace');path.write_text(raw(**options),encoding='utf8');return path


def run_task(workspace,task,**options):
    state=tasks.execute_task(workspace,task['run_id'],defer_retention=True,**options)
    assert state['status'] in ('completed','partial')
    state=tasks.task_status(workspace,task['run_id'])
    path=Path(state['artifacts'].get('analysis.json',state['artifacts'].get('result.json')))
    report=Path(state['artifacts']['report.html']).read_text(encoding='utf8')
    assert '<html' in report.lower()
    return json.loads(path.read_text(encoding='utf8')),path.parent


@pytest.mark.parametrize('directory_case',['published_empty','wrong_catalog','missing_run','stale_publication'])
def test_h01_real_publication_directory_freeze_native_and_resume(tmp_path,directory_case,actual_calls):
    workspace=tmp_path/'ws'
    earlier=put_trace(tmp_path,'earlier',short=True)
    old=tasks.submit_trace_task(workspace,'earlier',[str(earlier)],configuration=cfg())
    old_result,old_run=run_task(workspace,old)
    assert old_result['findings']==[] and old_result['groups']==[]
    chosen=[old['run_id']]
    current_workspace=workspace
    if directory_case=='wrong_catalog':current_workspace=tmp_path/'other-ws'
    if directory_case=='missing_run':chosen.append('absent-selected-run')
    if directory_case=='stale_publication':
        Catalog(workspace/'e/catalog.sqlite').save_groups(old['run_id'],[dict(id='new-directory-entry',mechanism='function_load',
            status='supported',members=['one'],function='DifferentPreviouslyStoredWork',revision='new',affected_metric_count=1)])
    configuration=cfg()
    configuration.update(history_runs=chosen,history_result_refs={run_id:(dict(path=str(old_run/'analysis.json'),sha256=sha(old_run/'analysis.json'))
        if run_id==old['run_id'] else None) for run_id in chosen})
    current=put_trace(tmp_path,'current')
    task=tasks.submit_trace_task(current_workspace,'current',[str(current)],configuration=configuration)
    before_calls=len(actual_calls)
    result,run=run_task(current_workspace,task)
    review=result['history_reviews'];covered=directory_case=='published_empty'
    assert review['catalog_coverage']['complete'] is covered
    assert review['status']==('checked' if covered else 'unknown')
    assert review['status_scope']=='catalog_coverage_and_review_attempts'
    assert review['absence_is_not_resolution'] is True
    assert result['groups']
    expected_group='new' if covered else 'insufficient' if directory_case=='stale_publication' else 'unknown'
    assert all(g['history']['status']==expected_group for g in result['groups'])
    if directory_case=='stale_publication':
        assert review['catalog_coverage']['reasons']==[dict(run_id=old['run_id'],reason='revision_outside_publication_watermark')]
        assert review['reviews'] and all(r['status']=='insufficient' and
            r['payload']['reason']=='applicable_observation_missing' and
            r['payload']['mechanism_check']['complete'] is False for r in review['reviews'])
    frozen=(run/'native-history-input.json').read_bytes()
    document=json.loads(frozen)
    assert document['revision_catalog']['selected_runs']==chosen
    assert document['revision_catalog_identity']
    relevant=actual_calls[before_calls:]
    snapshots=[c['catalog_snapshot'] for c in relevant if c['method'] in ('execute','reduce')]
    assert snapshots and all(s==document['revision_catalog_identity'] for s in snapshots)
    # Summary availability is independent of issue-directory completeness.
    assert document['result_summaries'][0]['status']=='saved'
    old_file=old_run/'analysis.json';old_file.unlink()
    Catalog(current_workspace/'e/catalog.sqlite').create('absent-selected-run',{},'{}')
    resumed,_=run_task(current_workspace,task,resume=True)
    assert resumed['history_reviews']==review
    assert (run/'native-history-input.json').read_bytes()==frozen
    if covered:
        from perfsage.vnext.history_snapshots import history_catalog_input
        order=json.loads((run/'native-unit-order.json').read_text(encoding='utf8'))
        assert order['history_revision_catalog_identity']==document['revision_catalog_identity']
        downgraded=copy.deepcopy(document)
        downgraded.pop('revision_catalog');downgraded.pop('revision_catalog_identity')
        (run/'native-history-input.json').write_text(json.dumps(downgraded),encoding='utf8')
        with pytest.raises(native_unit.NativeUnitRejected,match='snapshot changed'):
            history_catalog_input(run,chosen,order)
    record('h01-'+directory_case+'.proof.json',dict(review=review,selected_runs=chosen,
        native_catalog_snapshots=snapshots,frozen_sha256=hashlib.sha256(frozen).hexdigest()))


@pytest.mark.parametrize('rule_evidence',['missing','explicit'])
def test_h01_positive_match_survives_another_uncovered_directory(tmp_path,rule_evidence):
    workspace=tmp_path/'ws';path=put_trace(tmp_path)
    configuration=cfg();arguments={}
    if rule_evidence=='explicit':
        # Supply through the existing task API; version is original metric
        # evidence, never guessed from group.revision or injected into results.
        configuration['jank_detection']['mode']='external'
        source_id='source-independent-versioned'
        metric=dict(record_id='one-window',metric_kind='jank',metric_definition_id='independent-window',
            definition_revision='1',source_id=source_id,side='target',count=1,rule_version='independent-rule-v1',
            scope=dict(application='mature.app',platform='aosp'),
            locations=[dict(trace_id=source_id,thread_id=42,start=1_001_000,end=1_044_000,unit='us',clock_domain='trace-local')])
        metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps([metric]),encoding='utf8')
        arguments=dict(metrics=str(metrics),source_bindings={str(path.resolve()):dict(source_id=source_id,sha256=sha(path),side='target')})
    earlier=tasks.submit_trace_task(workspace,'positive-history',[str(path)],configuration=configuration,**arguments)
    original,_=run_task(workspace,earlier)
    assert original['groups']
    configuration=copy.deepcopy(configuration);configuration['history_runs']=[earlier['run_id'],'absent-selected-run']
    now=tasks.submit_trace_task(workspace,'current-positive',[str(path)],configuration=configuration,**arguments)
    result,_=run_task(workspace,now)
    assert result['history_reviews']['catalog_coverage']['complete'] is False
    if rule_evidence=='explicit':
        assert any(g['history']['status']=='known' for g in result['groups'])
    else:
        assert all(g['history']['status'] in ('unknown','insufficient') for g in result['groups'])
    assert not any(g['history']['status']=='new' for g in result['groups'])
    for review in result['history_reviews'].get('reviews',[]):
        assert (review.get('payload') or {}).get('mechanism_check',{}).get('complete') is not True
    assert [f['primary_conclusion'] for f in result['findings']]==[f['primary_conclusion'] for f in original['findings']]


def unit_request(directory,*,short=False,unknown=False,many=0,long_identity=False,baseline=False):
    path=put_trace(directory,short=short,unknown=unknown,many=many)
    source=dict(source_id='mature-source',path=str(path),sha256=sha(path),format='text_ftrace',side='target',status='observed',
        test_case_name='same-case',test_case_execution_id='execution-1')
    sources=[source]
    if baseline:
        other=put_trace(directory,'baseline',short=True)
        sources.append(dict(source,source_id='mature-baseline',path=str(other),sha256=sha(other),side='baseline'))
    manifest=dict(run_id='mature',config=cfg(),sources=sources,metrics=[],local_scopes=[])
    value=_request(manifest,'i'*300 if long_identity else 'mature-unit','mature-fingerprint',native_unit.implementation_identity())
    value['input_assets']=[dict(s,cache_directory=str(directory/'facts'/s['source_id'])) for s in sources]
    return value


def depth_work(outcome):
    analysis=outcome['analysis'];depth=analysis['analysis_depth_summary'];work=analysis['work_evidence_summary']
    assert depth['schema']=='analysis-depth-summary/1' and work['schema']=='work-evidence-summary/1'
    assert depth['additional_queries']==work['additional_queries']==0
    assert outcome['receipt']['payload']['analysis_depth_summary']==depth
    assert outcome['receipt']['payload']['work_evidence_summary']==work
    assert len(json.dumps(dict(depth=depth,work=work),ensure_ascii=False,separators=(',',':')).encode())<=1024*1024
    return depth,work


@pytest.mark.parametrize('case',['supported_work','missing_scheduler','work_capacity','long_identity'])
def test_u02_raw_bounded_projection_does_not_modify_original_findings(tmp_path,case):
    request=unit_request(tmp_path,unknown=case=='missing_scheduler',many=300 if case=='work_capacity' else 0,
        long_identity=case=='long_identity')
    outcome=native_unit.execute(request);analysis=outcome['analysis'];depth,work=depth_work(outcome)
    assert len(analysis['findings'])==1
    finding=analysis['findings'][0]
    assert finding['primary_conclusion']==finding['hypotheses'][0]
    if case=='supported_work':
        assert finding['primary_conclusion']['status']=='supported'
        assert finding['primary_conclusion']['function']=='UniqueWork'
        assert finding['primary_conclusion']['impact_duration_ns']==43_000_000
        assert work['segments']
        assert all(edge[-2:]==['contains','not_a_dependency'] for edge in work['contains'])
        assert work['measurement_axis']=='original_thread_scheduler'
        assert all(s['buffer_generation_ref'] is None and s['content_generation_ref'] is None for s in work['sources'])
    else:
        assert depth['complete'] is False
        if depth['counts'] is not None:assert depth['counts']['supported']==0
        if case=='work_capacity':
            assert work['capacity_limited'] is True and len(work['segments'])<=256
            assert any(s['omitted_work_segments']>0 for s in depth['scope_records'])
        if case=='long_identity':assert depth['capacity_limited'] is True
        if case=='missing_scheduler':assert any('scheduler_coverage_incomplete' in s['missing_facts'] for s in depth['scope_records'])
    record('u02-'+case+'.proof.json',dict(depth=depth,work=work,original_primary=finding['primary_conclusion']))


def test_u02_normal_reference_and_dual_side_receipts_are_not_confirmed_controls(tmp_path):
    normal=native_unit.execute(unit_request(tmp_path/'normal',short=True))
    depth,work=depth_work(normal)
    assert depth['normal_population']['eligible']==1 and depth['normal_population']['examined'] is None
    assert depth['counts']['eligible']==0 and not work['segments']
    request=unit_request(tmp_path/'both',baseline=True);outcome=native_unit.execute(request)
    depth,work=depth_work(outcome)
    assert outcome['analysis']['operation_frame_inventory']['frame_count']==2
    assert work['sources'] and {s['side'] for s in work['sources']}=={'target','baseline'}
    ref=_save_outcome(tmp_path/'receipts',request,outcome,nullcontext,lambda:False)
    reduction=dict(schema='native-analysis-unit-reduce/1',receipts=[ref,ref],frozen_input=dict(manifest=request['manifest'],
        kind='trace',analysis_fingerprint=request['analysis_fingerprint'],implementation=request['implementation']))
    result=native_unit.reduce(reduction)
    assert result['operation_frame_inventory']['frame_count']==2
    assert result['analysis_depth_summary']['counts']==depth['counts']
    # Explicit old-envelope compatibility fixture: actual native receipt minus
    # only the two optional new fields, re-persisted with a genuine file digest.
    legacy=copy.deepcopy(outcome)
    for container in (legacy['analysis'],legacy['receipt']['payload']):
        container.pop('analysis_depth_summary');container.pop('work_evidence_summary')
    reference=_save_outcome(tmp_path/'legacy-receipts',request,legacy,nullcontext,lambda:False)
    legacy_result=native_unit.reduce(dict(reduction,receipts=[reference]))
    old_depth=legacy_result['analysis_depth_summary']
    assert old_depth['counts'] is None and old_depth['complete'] is False
    assert old_depth['unrecorded_units']==1
    assert old_depth['unit_summaries'][0]['status']=='not_recorded'
    assert legacy_result['operation_frame_inventory']==result['operation_frame_inventory']
    assert [f['primary_conclusion'] for f in legacy_result['findings']]==[f['primary_conclusion'] for f in result['findings']]


@pytest.mark.parametrize('mode',['fence-gap','startup-window'])
def test_u02_modes_keep_unknown_population_and_save_resume(tmp_path,mode):
    workspace=tmp_path/'ws';configuration=cfg()
    if mode=='fence-gap':
        path=put_trace(tmp_path)
        rows=[dict(row=7,trace=str(path),application_name='mature.app',platform='aosp',start_ms=1001,end_ms=1044),
            dict(row=2,trace=str(path),application_name='mature.app',platform='aosp',start_ms=2000,end_ms=2010)]
        task=tasks.submit_window_task(workspace,'fence',rows,kind='fence-gap',configuration=configuration)
    else:
        path=ROOT/'tests/fixtures/native_parallel/1/startup-aosp.ftrace'
        rows=[dict(row=7,trace=str(path),application_name='com.example.app',platform='aosp',start_ms=1970,end_ms=2040)]
        task=tasks.submit_window_task(workspace,'startup',rows,kind='startup',configuration=configuration)
    first,run=run_task(workspace,task)
    assert first['analysis_depth_summary']['additional_queries']==0
    if mode=='fence-gap':
        assert len(first['windows'])==2
        assert first['windows'][1]['status']=='outside_trace'
        assert first['analysis_depth_summary']['complete'] is False
        assert first['analysis_depth_summary']['counts'] is None
    else:assert first['startups'][0]['completion_evidence']=='not_observed'
    again,_=run_task(workspace,task,resume=True)
    assert again['analysis_depth_summary']==first['analysis_depth_summary']
    assert again['work_evidence_summary']==first['work_evidence_summary']
    assert (run/'report.html').is_file()


@pytest.mark.parametrize('case',['skip','filter_skip','ordinary_skip_name','no_submission'])
def test_r13_raw_oh_endpoint_meaning_and_task_persistence(tmp_path,case):
    draw=SKIPS[1] if case=='filter_skip' else SKIPS[0]
    if case=='ordinary_skip_name':draw=NORMAL.replace('[main]','[occlusion skip, id:999]')
    path=harmony_trace(tmp_path/'oh.ftrace',[draw],submit=case!='no_submission')
    configuration=cfg();configuration['frame_platform']='harmony'
    configuration['_native_startup_execution']=dict(application='com.example.harmony',synthetic=False,stop_at_first_frame=True)
    task=tasks.submit_startup_task(tmp_path/'ws','oh-'+case,[str(path)],configuration=configuration)
    result,run=run_task(tmp_path/'ws',task)
    assert len(result['startups'])==1
    row=result['startups'][0];endpoint=row['first_frame_endpoint']
    assert endpoint['presentation_claim'] is False
    if case=='no_submission':
        assert endpoint['status']=='not_observed'
        assert endpoint.get('timestamp_ns') is None
        assert first_frame_label(row)=='首帧未观测'
    elif case=='ordinary_skip_name':
        assert endpoint['kind']=='application_correlated_present_fence_wait_end'
        assert endpoint['timestamp_ns']==3_320_000_000
        assert first_frame_label(row)=='首帧关联Fence等待结束'
    else:
        assert endpoint['kind']=='application_RS_transaction_not_present_fence'
        assert endpoint['timestamp_ns']==3_210_000_000
        assert first_frame_label(row)=='首帧提交'
    assert result['analysis_depth_summary']['complete'] is False
    assert result['analysis_depth_summary']['counts'] is None
    record('r13-'+case+'.proof.json',dict(endpoint=endpoint,label=first_frame_label(row),
        report_sha256=sha(run/'report.html'),population=result['analysis_depth_summary']))


@pytest.mark.parametrize('row',[
    dict(first_frame_endpoint=dict(status='observed',kind='unregistered_future',presentation_claim=True)),
    dict(first_frame_endpoint=dict(status='not_observed',kind='application_draw_completed_fallback'),
        milestone_evidence=dict(first_frame='application_draw_completed_fallback')),
    dict(first_frame_us=10),
])
def test_r13_labels_do_not_promote_future_or_missing_endpoints(row):
    before=copy.deepcopy(row)
    assert first_frame_label(row)=='首帧未观测'
    assert row==before


def test_native_cancel_and_budget_remain_resource_outcomes(tmp_path):
    request=unit_request(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):native_unit.execute(request,cancelled=lambda:True)
    # Exercise the delivered C ABI cancellation code, separately from the
    # Python callback's intentional pre-call shortcut. Not in-flight cancel.
    library=native_unit.available_library();encoded=json.dumps(request).encode('utf8')
    result=native_unit._Result();flag=ctypes.c_uint32(1)
    call=library.perfsage_execute_analysis_unit
    call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(native_unit._Result))
    call.restype=ctypes.c_int
    code=call(encoded,len(encoded),ctypes.byref(flag),ctypes.byref(result))
    try:
        assert code==5
        assert json.loads(ctypes.string_at(result.data,result.size))['error_code']=='cancelled'
    finally:
        if result.owner:
            library.perfsage_analysis_unit_result_free.argtypes=(ctypes.c_void_p,)
            library.perfsage_analysis_unit_result_free(result.owner)
    request['manifest']['config']['budgets']['max_events_per_trace']=2
    outcome=native_unit.execute(request)
    assert outcome['analysis']['findings']==[]
    assert outcome['analysis']['sources'][0]['status']=='budget_exhausted'
    assert outcome['analysis']['sources'][0]['error_code']=='parse_budget_exhausted'
    assert (outcome['analysis'].get('analysis_depth_summary') or {}).get('complete') is not True


def test_u02_independent_cpp_primitives_bound_to_same_production_objects(bound_candidate):
    primitive=bound_candidate['independent_primitives']
    manifest=json.loads(Path(primitive['manifest']).read_text(encoding='utf8'))
    assert manifest['candidate_sha256']==bound_candidate['artifact_sha256']
    assert manifest['candidate_build_sha256']==bound_candidate['build_sha256']
    assert sha(primitive['executable'])==manifest['executable_sha256']
    assert sha(OUT/'work_evidence_independent.cpp')==manifest['test_source_sha256']
    assert manifest['production_objects']
    assert all(sha(name)==digest for name,digest in manifest['production_objects'].items())
    assert all(sha(name)==digest for name,digest in manifest['object_sources'].items())
    assert 'unit_work_evidence.cpp' in {Path(name).name for name in manifest['object_sources']}
    assert len(manifest['production_objects'])==len(manifest['production_object_units'])==68
    signature=manifest['test_compile_signature'];compiler=signature['tool']
    assert sha(compiler['path'])==compiler['sha256']
    dependencies=dict(signature['dependencies'])
    assert '-UNDEBUG' in signature['flags'] and '-O2' in signature['flags']
    for obj,unit in manifest['production_object_units'].items():
        assert obj in manifest['production_objects']
        assert sha(unit['cache_manifest'])==unit['cache_manifest_sha256']
        cache=json.loads(Path(unit['cache_manifest']).read_text(encoding='utf8'))
        assert cache['object_sha256']==manifest['production_objects'][obj]
        assert '-O3' in cache['signature']['flags'] and cache['signature']['flags']==unit['compile_flags']
        assert cache['signature']['tool']['sha256']==unit['compiler_sha256']==compiler['sha256']
        assert sha(unit['source'])==unit['source_sha256']
        dependencies.update(cache['signature']['dependencies'])
        assert obj in manifest['link_command']
    assert all(sha(name)==digest for name,digest in dependencies.items())
    record('primitive-binding-verified.json',dict(objects=68,dependencies=len(dependencies),
        compiler_sha256=compiler['sha256'],native_opt='O3',test_opt='O2',assertions_enabled=True))
    process=subprocess.run([primitive['executable']],capture_output=True,text=True,encoding='utf8',timeout=60)
    record('primitive-run.json',dict(exit_code=process.returncode,stdout=process.stdout,stderr=process.stderr))
    assert process.returncode==0
    proof=json.loads(process.stdout)
    assert proof['primitive_cases_passed']==9
    assert proof['new_queries']==0 and proof['original_findings_unchanged'] is True
