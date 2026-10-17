"""Four-group, multi-case witnesses through the installed production task path.

Trace/frame IDs and bytes intentionally repeat between independent captures.
Only observed source/case/execution identities may establish correspondence.
"""
import hashlib
import json
from copy import deepcopy
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import tasks
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.contracts import stable_id
from perfsage.workbench.version_units import plan_execution_units


def _configuration():
    config=load_configuration()
    config['jank_detection']['mode']='frame_duration'
    config['frame_platform']='aosp';config['workers']=2
    for key in ('llm','codrax','trace_streamer','io_conversion','trace_conversion'):
        config[key]['enabled']=False
    return config


def _trace(duration,capture='A'):
    events=[]
    def event(stamp,body):
        events.append((stamp,f'com.example.app-100 (100) [000] .... {stamp:.9f}: {body}\n'))
    event(.99,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    for ordinal,(start,ms) in enumerate(((1.,10),(1.2,duration),(1.4,10)),1):
        end=start+ms/1000
        event(start,f'print: B|100|Choreographer#doFrame {ordinal}')
        event(start+.001,'print: B|100|BusinessPaint'+capture)
        event(end-.001,'print: E');event(end,'print: E')
    event(1.7,'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    return ''.join(row for _,row in sorted(events)).encode()


def _population(root,*,cases=('launch','music'),executions=('001','002','003')):
    targets=[];baselines=[];contexts={};scopes=[];coverage=[];groups=[];expected={}
    categories={'001':(90,10),'002':(10,90),'003':(40,40)}
    for side in ('target','baseline'):
        for letter in ('A','B'):
            selection=side+'-'+letter;prefix=root/selection;items=[]
            for case in cases:
                for execution in executions:
                    folder=prefix/(case+'_'+execution)/'hitrace';folder.mkdir(parents=True)
                    path=folder/'same.ftrace';duration=categories[execution][side=='baseline']
                    payload=_trace(duration,letter);path.write_bytes(payload)
                    location=str(path.resolve());directory=str(folder.parent.resolve())
                    digest=hashlib.sha256(payload).hexdigest()
                    identity=stable_id('source',[digest,side,location])
                    contexts[location]=dict(data_directory=directory,case_directory=directory,
                        test_case_name=case,test_case_execution_id=execution,business_identity_required=True)
                    expected[identity]=dict(side=side,group=selection,case=case,execution=execution,
                        anomaly=duration>33.3,path=location,sha256=digest)
                    for ordinal,(name,a,b) in enumerate((('open',990000,1150000),('scroll',1150000,1350000),('back',1350000,1650000)),1):
                        scopes.append(dict(source_id=identity,side=side,data_directory=directory,
                            test_case_name=case,test_case_execution_id=execution,operation_name=name,
                            operation_index=ordinal,start_us=a,end_us=b,time_domain='trace'))
                    coverage.append(dict(side=side,data_directory=directory))
                    (targets if side=='target' else baselines).append(location)
                    items.append(dict(id=case+'-'+execution,kind='trace',size=len(payload),
                        file_path='/'.join(('captures',selection,case+'_'+execution,'hitrace','same.ftrace')),
                        path_prefix='captures/'+selection))
            groups.append(dict(selection_id=selection,side=side,items=items))
    return dict(targets=targets,baselines=baselines,contexts=contexts,scopes=scopes,
        coverage=coverage,groups=groups,expected=expected)


def _assert_complete(analysis,population):
    expected=population['expected'];source_count=len(expected);frame_count=source_count*3
    actual={source['source_id']:source for source in analysis['sources']}
    assert set(actual)==set(expected)
    assert Counter(row['side'] for row in actual.values())==Counter(row['side'] for row in expected.values())
    inventory=analysis['operation_frame_inventory']
    assert inventory['frame_count']==inventory['assigned_frames']==frame_count
    assert inventory['unassigned_frames']==0
    assert analysis['frame_inventory']['frame_count']==frame_count
    observations=analysis['operation_frame_observations']['rows']
    assert len(observations)==frame_count
    keys=[(row['source_id'],row['thread_id'],row['start_ns'],row['end_ns']) for row in observations]
    assert len(set(keys))==frame_count
    for row in observations:
        source=expected[row['source_id']];scope=row['scope']
        assert scope['test_case_name']==source['case']
        assert scope['test_case_execution_id']==source['execution']
        assert scope['operation_name'] in ('open','scroll','back')
        assert row['side']==source['side']
    assert Counter(row['scope']['operation_name'] for row in observations)==dict.fromkeys(('open','scroll','back'),source_count)
    # Compare every capture/execution against the existing Python assignment
    # oracle, including the normal operations outside the problem shortlist.
    from perfsage.vnext.local_tools import apply_scopes
    oracle=deepcopy(observations)
    for row in oracle:row.pop('scope',None)
    apply_scopes(oracle,analysis['sources'],population['scopes'])
    fields=('test_case_name','test_case_execution_id','operation_name','operation_index')
    assert [tuple(row['scope'].get(field) for field in fields) for row in observations]==[
        tuple(row['scope'].get(field) for field in fields) for row in oracle]
    target_anomalies={source for source,value in expected.items() if value['side']=='target' and value['anomaly']}
    target_findings={row['observation_id']:row for row in analysis['findings'] if row['side']=='target' and row['metric_kind']=='jank'}
    assert {row['source_id'] for row in target_findings.values()}==target_anomalies
    assert len(target_findings)==len(target_anomalies)
    matching=analysis['comparison_contract']['frame_matching']
    assert matching['all_target_janks_attempted'] is True
    assert len(matching['rows'])==len(target_anomalies)
    references={row['observation_id']:row for row in matching['baseline_references']}
    matched=[row for row in matching['rows'] if row.get('baseline_observation_id')]
    assert len(matched)==len(target_anomalies), 'every resolvable execution requires an actual frame-reference witness'
    assert matching['counts']==dict(baseline_jank=4,baseline_normal=4,unmatched=0)
    for match in matched:
        target=expected[target_findings[match['target_observation_id']]['source_id']]
        baseline=expected[references[match['baseline_observation_id']]['source_id']]
        assert target['side']=='target' and baseline['side']=='baseline'
        assert (target['case'],target['execution'])==(baseline['case'],baseline['execution'])
    impact=analysis['impact_attribution'];validation=analysis['hypothesis_validation']
    # Same-input old Python validate + _project_formal_validation audit:
    # outputs/r10-version-formal-audit.json. A/B deliberately name different
    # BusinessPaint functions. Their positives remain candidates, but silence
    # about the other exact signature is insufficient, never refutation.
    assert validation['candidate_explained_target_frames']==len(target_findings)==8
    candidate_unknown=set(validation['candidate_unexplained_target_observation_ids'])
    assert candidate_unknown==set()
    assert validation['candidate_explained_target_frames']+len(candidate_unknown)==len(target_findings)
    assert validation['hypotheses'] and all(not row['validation_complete'] for row in validation['hypotheses'])
    target_matrix=[row for row in validation['matrix'] if row['side']=='target']
    assert any(row['status']=='supported' for row in target_matrix)
    assert any(row['status']=='insufficient' and row['reason']=='no_complete_signature_check' for row in target_matrix)
    assert all(row['status'] in ('supported','insufficient') for row in target_matrix)
    assert validation['explained_target_frames']==0
    assert set(validation['unexplained_target_observation_ids'])==set(target_findings)
    assert impact['explained_union_frames']==0 and impact['problems']==[]
    assert sum(row['primary_frames'] for row in impact['problems'])==impact['explained_union_frames']
    for problem in impact['problems']:
        assert set(problem.get('affected_observation_ids') or [])<=set(target_findings)
    for operation in analysis['operation_execution_comparisons']:
        assert operation['target_execution_count']==operation['baseline_execution_count']==6
        assert all(row['status']=='observed' for row in operation['executions'])


def test_multiple_traces_in_one_physical_execution_do_not_inflate_execution_count(tmp_path):
    population=_population(tmp_path/'inputs',cases=('launch',),executions=('001',))
    # Each complete A/B run has two captures of this single case execution.
    # Captures are distinct observations, but are not independent executions.
    for source,expected in list(population['expected'].items()):
        old=expected['path'];path=Path(old).with_name('second.ftrace')
        path.write_bytes(Path(old).read_bytes());location=str(path.resolve())
        identity=stable_id('source',[expected['sha256'],expected['side'],location])
        population['contexts'][location]=deepcopy(population['contexts'][old])
        population['expected'][identity]=dict(expected,path=location)
        population['targets' if expected['side']=='target' else 'baselines'].append(location)
        population['scopes'].extend(dict(row,source_id=identity) for row in list(population['scopes']) if row['source_id']==source)
    submitted=tasks.submit_trace_task(tmp_path/'engine','multiple-captures-per-execution',population['targets'],
        baseline=population['baselines'],configuration=_configuration(),acquisition_metadata=dict(
            source_contexts=population['contexts'],prepared_local_tools=dict(scopes=population['scopes'],coverage=population['coverage'])))
    completed=tasks.execute_task(tmp_path/'engine',submitted['run_id'],execution_workers=2,defer_retention=True)
    assert completed['status']=='completed',completed
    analysis=json.loads(Path(completed['artifacts']['analysis.json']).read_text(encoding='utf8'))
    assert analysis['operation_frame_inventory']['assigned_frames']==24
    for operation in analysis['operation_execution_comparisons']:
        assert operation['target_frame_count']==operation['baseline_frame_count']==4
        assert operation['target_execution_count']==operation['baseline_execution_count']==2


def test_four_groups_multiple_cases_and_executions_keep_normal_operations_and_resume(tmp_path,monkeypatch):
    population=_population(tmp_path/'inputs')
    plan=plan_execution_units(population['groups'])
    assert len(plan['units'])==6
    assert all(len(unit['members'])==4 and unit['correspondence']=='directory_matched' for unit in plan['units'])
    assert all(unit['evidence_comparability']=='unchecked' for unit in plan['units'])
    submitted=tasks.submit_trace_task(tmp_path/'engine','version-four-groups',population['targets'],
        baseline=population['baselines'],configuration=_configuration(),acquisition_metadata=dict(
            source_contexts=population['contexts'],prepared_local_tools=dict(
                scopes=population['scopes'],coverage=population['coverage'])))
    completed=tasks.execute_task(tmp_path/'engine',submitted['run_id'],execution_workers=2,defer_retention=True)
    assert completed['status']=='completed',completed
    path=Path(completed['artifacts']['analysis.json']);analysis=json.loads(path.read_text(encoding='utf8'))
    _assert_complete(analysis,population)
    before=path.read_bytes()
    def forbidden(*args,**kwargs):raise AssertionError('completed version unit recomputed instead of restoring its receipt')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    restored=tasks.execute_task(tmp_path/'engine',submitted['run_id'],resume=True,execution_workers=2,defer_retention=True)
    assert restored['status']==completed['status']
    assert path.read_bytes()==before


def test_metadata_plan_exposes_unpaired_executions_and_preserves_duplicate_item_ids_across_groups(tmp_path):
    population=_population(tmp_path/'inputs')
    groups=population['groups']
    # Remove both baseline captures for one exact execution. Unmatched target
    # data remains visible; it must not borrow a same-name frame from run 002.
    for group in groups:
        if group['side']=='baseline':group['items']=[item for item in group['items'] if not item['id'].endswith('-003')]
    plan=plan_execution_units(groups)
    assert len(plan['units'])==6
    unmatched=[row for row in plan['units'] if row['correspondence']=='unmatched']
    assert {row['execution_directory'] for row in unmatched}=={'launch_003','music_003'}
    assert all({member['side'] for member in row['members']}=={'target'} for row in unmatched)
    matched=[row for row in plan['units'] if row['correspondence']=='directory_matched']
    assert all(len(row['members'])==4 for row in matched)
    assert all(row['evidence_comparability']=='unchecked' for row in plan['units'])


def test_reducer_keeps_genuinely_unknown_operation_source_explicit():
    from test_native_parallel_4_population_history import _receipt,_reduce
    operation=dict(operation_id='unknown-operation',source_id='not-in-manifest',side='target',
        scope=dict(test_case_name='launch',test_case_execution_id='001',operation_name='open',operation_index=1),
        start_ns=100,end_ns=200,frames=[],frame_count=0,normal_frames=0,anomaly_frames=0,
        unmeasured_frames=0,status='source_unresolved')
    receipt=_receipt('known-unit','known-source',[],operations=[operation])
    result=_reduce([receipt],sources=[dict(source_id='known-source',side='target')])
    operations=result['operation_frame_inventory']['operations']
    assert len(operations)==1
    assert operations[0]['source_id']=='not-in-manifest'
    assert operations[0]['status']=='source_unresolved'
    assert operations[0]['frame_count']==operations[0]['normal_frames']==0


def test_version_acquisition_group_counts_execution_not_planned_capture_path():
    from test_native_parallel_4_population_history import _receipt,_reduce
    receipts=[];sources=[]
    for group,captures in (('target-1',2),('target-2',1)):
        for capture in range(captures):
            source=group+'-capture-'+str(capture)
            operation=dict(operation_id='tap',source_id=source,side='target',
                scope=dict(test_case_name='music',test_case_execution_id='001',operation_name='tap',operation_index=1),
                start_ns=100,end_ns=200,frames=[],frame_count=0,normal_frames=0,
                anomaly_frames=0,unmeasured_frames=0,status='observed')
            receipts.append(_receipt('unit-'+source,source,[],operations=[operation]))
            # The original provider reference is deliberately opaque. Physical
            # staging paths are unique per capture, as in VersionSourceLifecycle.
            sources.append(dict(source_id=source,side='target',
                case_directory='/planned-version/'+source+'/music_001',
                acquisition_ref=json.dumps(['dataset',json.dumps([group,'item-'+str(capture)])]),
                acquisition_group=dict(dataset_id='dataset',selection_id=group)))
    operations=_reduce(receipts,sources=sources)['operation_execution_comparisons']
    assert len(operations)==1
    assert operations[0]['target_execution_count']==2
    assert len(operations[0]['executions'])==3


def test_owned_trace_copy_supports_long_paths_without_changing_identity(tmp_path):
    from perfsage.stage_cache_vnext import _native_path
    from perfsage.vnext.case_working_set import stage_sources,remove_owned
    original=tmp_path/'external.ftrace';original.write_bytes(b'unchanging trace')
    run=tmp_path/('long-run-'+'a'*80)/('nested-'+'b'*80)
    Path(_native_path(run)).mkdir(parents=True)
    source=dict(path=str(original),source_id='version-source-'+'c'*32,
        status='observed',side='target',sha256=hashlib.sha256(original.read_bytes()).hexdigest())
    staged=stage_sources(run,'case-batch-'+'d'*24,[source],lambda row:None,lambda:None)[0]
    assert staged['status']=='observed',staged
    assert len(staged['path'])>260
    assert not staged['path'].startswith('\\\\?\\')
    assert staged['original_path']==str(original)
    assert staged['sha256']==source['sha256']
    assert Path(_native_path(staged['path'])).read_bytes()==original.read_bytes()
    batch=run/'case-inputs'/('case-batch-'+'d'*24)
    remove_owned(run,batch)
    assert not Path(_native_path(batch)).exists()
    assert original.read_bytes()==b'unchanging trace'


def test_native_source_open_supports_long_logical_paths(tmp_path):
    from perfsage.stage_cache_vnext import _native_path
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import FACT_TRACE,_source
    path=tmp_path/('long-capture-'+'a'*80)/('case-'+'b'*80)/'one.ftrace'
    physical=Path(_native_path(path));physical.parent.mkdir(parents=True)
    payload=FACT_TRACE.read_bytes();physical.write_bytes(payload)
    assert len(str(path))>260
    source=_source('long-native-source',path,sha256=hashlib.sha256(payload).hexdigest())
    request=_request(dict(run_id='long-source',config=_configuration(),sources=[source],
        metrics=[],local_scopes=[],comparison_context={}),
        'long-source-unit','long-source-fingerprint',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    outcome=native_unit.execute(request)
    actual=outcome['analysis']['sources'][0]
    assert actual['status']=='observed',actual
    assert actual['path']==str(path)
    assert outcome['analysis']['frame_inventory']['frame_count']>0


def test_cancelled_multicase_task_resumes_committed_case_without_reanalysis(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution
    population=_population(tmp_path/'inputs',executions=('001',))
    workspace=tmp_path/'engine'
    submitted=tasks.submit_trace_task(workspace,'cancel-after-first-version-case',population['targets'],
        baseline=population['baselines'],configuration=_configuration(),acquisition_metadata=dict(
            source_contexts=population['contexts'],prepared_local_tools=dict(scopes=population['scopes'],coverage=population['coverage'])))
    save=native_execution._save_outcome;committed=[]
    def cancel_after_publication(root,request,outcome,guard,cancelled):
        reference=save(root,request,outcome,guard,cancelled)
        committed.append(request['unit_identity'])
        if len(committed)==1:tasks.cancel_task(workspace,submitted['run_id'])
        return reference
    monkeypatch.setattr(native_execution,'_save_outcome',cancel_after_publication)
    stopped=tasks.execute_task(workspace,submitted['run_id'],execution_workers=1,defer_retention=True)
    assert stopped['status']=='cancelled',stopped
    assert len(committed)==1
    assert all(Path(row['path']).is_file() for row in population['expected'].values())
    monkeypatch.setattr(native_execution,'_save_outcome',save)
    execute=native_unit.execute;executed=[]
    def record(request,**kwargs):
        executed.append(request['unit_identity'])
        return execute(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',record)
    restored=tasks.execute_task(workspace,submitted['run_id'],resume=True,execution_workers=1,defer_retention=True)
    assert restored['status']=='completed',restored
    assert len(executed)==1 and committed[0] not in executed
    analysis=json.loads(Path(restored['artifacts']['analysis.json']).read_text(encoding='utf8'))
    assert analysis['operation_frame_inventory']['assigned_frames']==24
    observations=analysis['operation_frame_observations']['rows']
    assert len(observations)==len({(row['source_id'],row['thread_id'],row['start_ns'],row['end_ns']) for row in observations})==24
    assert {row['scope']['test_case_name'] for row in observations}=={'launch','music'}


@pytest.mark.parametrize('fault',['cancelled','stale_attempt','changed_sources'])
def test_late_native_case_result_cannot_publish_after_cancel_or_replace_another_attempt(tmp_path,fault):
    from perfsage.vnext.native_execution import _request,_save_outcome
    from test_native_parallel_1_sources_scopes import FACT_TRACE,_source
    source=_source('one-version-case',FACT_TRACE,sha256=hashlib.sha256(FACT_TRACE.read_bytes()).hexdigest())
    manifest=dict(run_id='late-version-case',config=_configuration(),sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'one-case','same-version-fingerprint',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    actual=native_unit.execute(request)
    outcome=deepcopy(actual)
    if fault=='stale_attempt':outcome['attempt']='late-previous-attempt'
    elif fault=='changed_sources':outcome['receipt']['source_identities'][0]['source_id']='another-version'
    publish=tmp_path/'published'
    error=native_unit.NativeUnitCancelled if fault=='cancelled' else native_unit.NativeUnitRejected
    with pytest.raises(error):
        _save_outcome(publish,request,outcome,nullcontext,lambda:fault=='cancelled')
    assert not publish.exists()
    # The receipt can still be published by the current uncancelled attempt;
    # invalid publication must not corrupt the actual native result.
    reference=_save_outcome(publish,request,actual,nullcontext,lambda:False)
    assert reference['source_identities']==actual['receipt']['source_identities']
    assert Path(reference['path']).is_file()


def test_missing_later_execution_catalog_never_borrows_first_execution_operations(tmp_path):
    population=_population(tmp_path/'inputs',cases=('music',))
    missing={source for source,row in population['expected'].items()
             if row['side']=='target' and row['execution']=='002'}
    population['scopes']=[row for row in population['scopes'] if row['source_id'] not in missing]
    submitted=tasks.submit_trace_task(tmp_path/'engine','missing-operation-catalog',population['targets'],
        baseline=population['baselines'],configuration=_configuration(),acquisition_metadata=dict(
            source_contexts=population['contexts'],prepared_local_tools=dict(
                scopes=population['scopes'],coverage=population['coverage'])))
    completed=tasks.execute_task(tmp_path/'engine',submitted['run_id'],execution_workers=2,defer_retention=True)
    assert completed['status']=='completed',completed
    analysis=json.loads(Path(completed['artifacts']['analysis.json']).read_text(encoding='utf8'))
    inventory=analysis['operation_frame_inventory']
    assert inventory['frame_count']==36
    assert inventory['assigned_frames']==30 and inventory['unassigned_frames']==6
    rows=analysis['operation_frame_observations']['rows']
    assert len(rows)==36
    unassigned=[row for row in rows if row['source_id'] in missing]
    assert len(unassigned)==6
    assert all(row['scope']['test_case_execution_id']=='002' for row in unassigned)
    assert all(row['scope']['test_case_name']=='music' for row in unassigned)
    assert all(not row['scope'].get('operation_name') for row in unassigned)
    assert all(row['operation_alignment']['status']=='unmatched' for row in unassigned)
    assert {row['source_id'] for row in rows if row['operation_alignment']['status']=='unmatched'}==missing
    assert {row['scope']['test_case_execution_id'] for row in rows if row['source_id'] not in missing}=={'001','002','003'}
