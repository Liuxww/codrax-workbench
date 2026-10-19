"""H01 assembly: registered IO and actual console task/native reduction."""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import tasks
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.history_snapshots import freeze_history, frozen_history_summary, history_reduction_input
from test_history_h01 import saved_result

ROOT=Path(__file__).resolve().parents[1]
DLL_SHA='9fee1662bf36f3ecfc8c3413ed1f2804fa601f8bd6150c4afcb820d893a530dd'
FRAME='''h01.app-100 (100) [000] .... 5.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=h01.app next_pid=100 next_prio=120
h01.app-100 (100) [000] .... 5.001000000: print: B|100|Choreographer#doFrame 701
h01.app-100 (100) [000] .... 5.001000000: print: B|100|H01.Work
h01.app-100 (100) [000] .... 5.044000000: print: E
h01.app-100 (100) [000] .... 5.044000000: print: E
h01.app-100 (100) [000] .... 5.046000000: sched_switch: prev_comm=h01.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120
idle-0 (0) [000] .... 5.080000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120
'''


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope='module',autouse=True)
def candidate():
    path=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    build=json.loads(path.with_suffix(path.suffix+'.build.json').read_text(encoding='utf8'))
    assert sha(path)==DLL_SHA==build['artifact_sha256']
    assert all(sha(name)==value for name,value in build['sources'].items())
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=DLL_SHA)
    yield
    assert all(sha(name)==value for name,value in build['sources'].items())
    assert sha(path)==DLL_SHA


def config():
    value=load_configuration();value['workers']=1;value['frame_platform']='guest'
    value['jank_detection'].update(mode='frame_duration',frame_duration_ms=33.3)
    for key in ('llm','codrax','trace_streamer','trace_conversion','io_conversion'):value[key]={'enabled':False}
    return value


def archive(tmp_path,run_id='normal',value=None,layout='mode'):
    path=tmp_path/('archive/e/'+run_id+'/analysis.json' if layout=='trace' else 'archive/'+run_id+'/result.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(saved_result(run_id) if value is None else value),encoding='utf8')
    return dict(path=str(path.resolve()),sha256=sha(path))


def history_config(tmp_path,layout='mode'):
    value=config();ref=archive(tmp_path,layout=layout)
    unknown=saved_result('unknown');unknown['metrics'][0]['count']=None
    other=archive(tmp_path,'unknown',unknown,layout)
    value.update(history_runs=['normal','unknown','unregistered'],history_result_refs=dict(normal=ref,unknown=other,unregistered=None))
    return value


def frame(tmp_path,index=0):
    path=tmp_path/('input-%d.ftrace'%index)
    path.write_text(FRAME.replace('701',str(701+index)),encoding='utf8')
    return str(path)


def payload(status):
    return json.loads(Path(status['artifacts'].get('analysis.json',status['artifacts'].get('result.json'))).read_text(encoding='utf8'))


def execute(workspace,submitted,**kwargs):
    state=tasks.execute_task(workspace,submitted['run_id'],defer_retention=True,**kwargs)
    assert state['status'] in ('completed','partial')
    state=tasks.task_status(workspace,submitted['run_id'])
    result=payload(state)
    assert Path(state['artifacts']['report.html']).is_file()
    return state,result


def detail(result):return result['comparison_contract']['history_comparison_detail']


def test_explicit_locator_layouts_normal_unknown_and_immutable_restore(tmp_path):
    current=tmp_path/'current';current.mkdir()
    cfg=history_config(tmp_path)
    freeze_history(current,'fp',cfg['history_runs'],lambda ids:[],nullcontext,result_refs=cfg['history_result_refs'])
    first=frozen_history_summary(current)
    assert first['results'][0]['summary']['metrics'][0]['count']==0
    assert first['results'][1]['summary']['metrics'][0]['count'] is None
    assert first['results'][2]['reason']=='registered_result_missing'
    assert first['results'][0]['provenance']=='from_registered_artifact'
    for reference in cfg['history_result_refs'].values():
        if reference:Path(reference['path']).unlink()
    freeze_history(current,'fp',cfg['history_runs'],lambda ids:pytest.fail('reselected history'),nullcontext,
        require_existing=True,result_refs={'foreign':'must never read'})
    assert frozen_history_summary(current)==first
    assert history_reduction_input(current,cfg['history_runs'],{'history_summary_identity':first['snapshot_identity']})['history_summary_input']==first
    with pytest.raises(native_unit.NativeUnitRejected,match='snapshot changed'):
        history_reduction_input(current,cfg['history_runs'],{'history_summary_identity':'wrong'})


@pytest.mark.parametrize('case',['wrong_digest','wrong_run','missing','missing_registration','foreign_keys'])
def test_registered_reference_failure_boundaries(tmp_path,case):
    current=tmp_path/'current';current.mkdir()
    ref=archive(tmp_path)
    refs={'normal':ref}
    if case=='wrong_digest':ref['sha256']='0'*64
    if case=='wrong_run':
        ref=archive(tmp_path,value=saved_result('foreign'));refs['normal']=ref
    if case=='missing':Path(ref['path']).unlink()
    if case=='missing_registration':refs['normal']=None
    if case=='foreign_keys':refs['foreign']=None
    if case in ('wrong_digest','wrong_run','foreign_keys'):
        with pytest.raises(native_unit.NativeUnitRejected):
            freeze_history(current,'fp',['normal'],lambda ids:[],nullcontext,result_refs=refs)
        assert not (current/'native-history-input.json').exists()
    else:
        freeze_history(current,'fp',['normal'],lambda ids:[],nullcontext,result_refs=refs)
        assert frozen_history_summary(current)['results'][0]['status']=='unavailable'


def test_registered_mode_missing_run_id_binds_authorized_metadata_only(tmp_path):
    value=saved_result();value.pop('run_id');value['metrics'][0]['count']=None
    ref=archive(tmp_path,value=value)
    run=tmp_path/'current';run.mkdir()
    freeze_history(run,'fp',['normal'],lambda ids:[],nullcontext,result_refs={'normal':ref})
    row=frozen_history_summary(run)['results'][0]
    assert row['summary']['run_id']=='normal' and row['summary']['metrics'][0]['count'] is None
    assert row['provenance']=='from_registered_artifact'
    assert 'run_id' not in json.loads(Path(ref['path']).read_text(encoding='utf8'))


@pytest.mark.parametrize('parse_error',[False,True])
def test_file_replacement_during_summary_read_is_rejected(tmp_path,monkeypatch,parse_error):
    from perfsage.vnext.result_store import ResultReader
    run=tmp_path/'current';run.mkdir();ref=archive(tmp_path)
    read=ResultReader.read
    def replace_after_read(self,keys):
        result=read(self,keys)
        Path(ref['path']).write_text(json.dumps(saved_result('replacement')),encoding='utf8')
        if parse_error:raise ValueError('archive parse failed after replacement')
        return result
    monkeypatch.setattr(ResultReader,'read',replace_after_read)
    with pytest.raises(native_unit.NativeUnitRejected,match='changed during read'):
        freeze_history(run,'fp',['normal'],lambda ids:[],nullcontext,result_refs={'normal':ref})
    assert not (run/'native-history-input.json').exists()


@pytest.mark.parametrize('count',[1,2,4])
def test_trace_version_cases_global_only_once_save_readback_resume(tmp_path,monkeypatch,count):
    cfg=history_config(tmp_path,'mode');workspace=tmp_path/'tasks'
    targets=[frame(tmp_path,i) for i in range(count)]
    baseline=tmp_path/'baseline.ftrace';baseline.write_text(FRAME.replace('5.044','5.009').replace('701','801'),encoding='utf8')
    calls=[];reductions=[];native_execute=native_unit.execute;native_reduce=native_unit.reduce
    def watch_execute(request,**kwargs):calls.append(copy.deepcopy(request));return native_execute(request,**kwargs)
    def watch_reduce(request,**kwargs):reductions.append(copy.deepcopy(request));return native_reduce(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',watch_execute);monkeypatch.setattr(native_unit,'reduce',watch_reduce)
    task=tasks.submit_trace_task(workspace,'history-version',targets,configuration=cfg,baseline=[str(baseline)])
    state,result=execute(workspace,task)
    population=detail(result)
    assert population['selected_runs']==cfg['history_runs']
    assert len(population['populations'])==2
    assert population['populations'][0]['frame_population']['frame_count']==10
    assert sum(row['unknown_samples'] for row in population['cohorts'])==1
    assert sum(row['normal_samples'] for row in population['cohorts'])==1
    assert [member['value'] for row in population['cohorts'] for member in row['members'] if member['run_id']=='unknown']==[None]
    assert all('history_summary_input' not in row['manifest'] for row in calls)
    assert all('history_summary_input' not in row for row in calls)
    assert len(reductions)==1 and 'history_summary_input' in reductions[0]['frozen_input']
    run=workspace/'e'/task['run_id'];order=json.loads((run/'native-unit-order.json').read_text(encoding='utf8'))
    assert order['history_summary_identity']==population['snapshot_identity']
    before=(run/'native-history-input.json').read_bytes()
    for ref in cfg['history_result_refs'].values():
        if ref:Path(ref['path']).unlink()
    _,again=execute(workspace,task,resume=True)
    assert detail(again)==population and len(again['findings'])==len(result['findings'])
    assert (run/'native-history-input.json').read_bytes()==before


@pytest.mark.parametrize('kind',['fence-gap','startup-window','startup-auto'])
def test_modes_use_registered_trace_history_and_restore(tmp_path,kind):
    cfg=history_config(tmp_path,'trace');workspace=tmp_path/'tasks'
    if kind=='fence-gap':
        rows=[dict(row=7,trace=frame(tmp_path),application_name='h01.app',platform='guest',start_ms=5001,end_ms=5044)]
        task=tasks.submit_window_task(workspace,'history-mode',rows,kind=kind,configuration=cfg)
    else:
        trace=ROOT/'tests/fixtures/native_parallel/1/startup-aosp.ftrace'
        if kind=='startup-auto':task=tasks.submit_startup_task(workspace,'history-mode',[str(trace)],configuration=cfg)
        else:
            rows=[dict(row=7,trace=str(trace),application_name='com.example.app',platform='aosp',start_ms=1970,end_ms=2040)]
            task=tasks.submit_window_task(workspace,'history-mode',rows,kind='startup',configuration=cfg)
    state,result=execute(workspace,task);original=detail(result)
    run=workspace/task['run_id'];saved=(run/'native-history-input.json').read_bytes()
    order=json.loads((run/'native-unit-order.json').read_text(encoding='utf8'))
    assert order['history_summary_identity']==original['snapshot_identity']
    assert original['populations'][0]['frame_population']['frame_count']==10
    for reference in cfg['history_result_refs'].values():
        if reference:Path(reference['path']).unlink()
    _,again=execute(workspace,task,resume=True)
    assert detail(again)==original and (run/'native-history-input.json').read_bytes()==saved
    assert len(again.get('windows',[]))==len(result.get('windows',[]))
    assert len(again.get('startups',[]))==len(result.get('startups',[]))


def test_no_history_keeps_old_input_fields_and_empty_target_global_history(tmp_path,monkeypatch):
    from perfsage.vnext.native_execution import _reduce
    cfg=config();workspace=tmp_path/'tasks';seen=[];reduce=native_unit.reduce
    def watch(request,**kwargs):seen.append(copy.deepcopy(request));return reduce(request,**kwargs)
    monkeypatch.setattr(native_unit,'reduce',watch)
    task=tasks.submit_trace_task(workspace,'no-history',[frame(tmp_path)],configuration=cfg)
    _,result=execute(workspace,task)
    assert 'history_comparison_detail' not in result['comparison_contract']
    assert all('history_summary_input' not in row['frozen_input'] for row in seen)
    run=workspace/'e'/task['run_id'];order=json.loads((run/'native-unit-order.json').read_text(encoding='utf8'))
    assert 'history_summary_identity' not in order
    cfg=history_config(tmp_path);frozen=tmp_path/'empty';frozen.mkdir()
    freeze_history(frozen,'empty',cfg['history_runs'],lambda ids:[],nullcontext,result_refs=cfg['history_result_refs'])
    manifest=dict(run_id='empty',config=cfg,sources=[],metrics=[],local_scopes=[])
    result=_reduce(manifest,[],'empty',native_unit.implementation_identity(),cancelled=lambda:False,
        history_summary=frozen_history_summary(frozen))
    assert detail(result)['populations'][0]['frame_population']['frame_count']==10
    assert result['findings']==[]


def test_old_snapshot_not_recorded_does_not_read_live_archive(tmp_path):
    run=tmp_path/'old';run.mkdir();selected=['normal'];revisions=[]
    value=dict(schema='native-history-input/1',selected_runs=selected,revisions=revisions,analysis_fingerprint='fp',
        identity=stable_id('native-history-input',['fp',selected,revisions]))
    (run/'native-history-input.json').write_text(json.dumps(value))
    ref=archive(tmp_path)
    freeze_history(run,'fp',selected,lambda ids:pytest.fail('live history'),nullcontext,result_refs={'normal':ref},require_existing=True)
    envelope=history_reduction_input(run,selected)['history_summary_input']
    assert envelope['status']=='not_recorded' and envelope['results']==[]


def test_cancelled_history_task_never_publishes(tmp_path):
    cfg=history_config(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_trace_task(workspace,'cancel-history',[frame(tmp_path)],configuration=cfg)
    assert tasks.cancel_task(workspace,task['run_id'])['status']=='cancelled'
    assert tasks.execute_task(workspace,task['run_id'])['status']=='cancelled'
    assert tasks.task_status(workspace,task['run_id'])['artifacts']=={}

# Actual service preparation/authorization/artifact registration, then task facade.
from test_workbench_execution import service, create_job, prepared_request
from perfsage.workbench import worker
from perfsage.workbench.contracts import WorkbenchError


@pytest.mark.parametrize('prior_kind',['trace','fence-gap','startup'])
def test_worker_uses_only_authorized_registered_artifact(service,prior_kind):
    request,_=prepared_request(service,prior_kind)
    request['configuration']['history_result_refs']={'injected':{'path':'C:/private.json','sha256':'0'*64}}
    prior=create_job(service,'parent-'+prior_kind,request)
    worker.execute_job(service,prior['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(prior['id'],)).fetchone())
        assert saved['status'] in ('completed','partial')
        rows=[dict(row) for row in db.execute('SELECT * FROM artifacts WHERE job_id=?',(prior['id'],))]
    name='analysis.json' if prior_kind=='trace' else 'result.json'
    registered=next(row for row in rows if row['name']==name)
    current=dict(request,kind='trace',history_ids=[prior['id']]);current.pop('windows',None)
    job=create_job(service,'child-'+prior_kind,current)
    submitted=worker.submit_analysis(service,job,current)
    workspace=worker.execution_workspace(service,job)
    _,result=execute(workspace,submitted)
    run=workspace/'e'/submitted['run_id']
    frozen=json.loads((run/'native-history-input.json').read_text(encoding='utf8'))
    row=frozen['result_summaries'][0]
    assert frozen['selected_runs']==[saved['engine_run_id']]
    assert row['status']=='saved' and row['provenance']=='from_registered_artifact'
    assert row['summary']['run_id']==saved['engine_run_id']
    original=json.loads((run/'import.json').read_text(encoding='utf8'))['config']['history_result_refs']
    assert original=={saved['engine_run_id']:dict(path=registered['path'],sha256=registered['sha256'])}
    assert detail(result)['selected_runs']==[saved['engine_run_id']]


def test_worker_deleted_registered_file_is_missing_but_alias_not_suppressed(service,monkeypatch):
    request,_=prepared_request(service,'trace');prior=create_job(service,'parent',request)
    worker.execute_job(service,prior['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(prior['id'],)).fetchone())
        registered=dict(db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='analysis.json'",(prior['id'],)).fetchone())
    Path(registered['path']).unlink()
    current=dict(request,history_ids=[prior['id']]);job=create_job(service,'missing-child',current)
    submitted=worker.submit_analysis(service,job,current);workspace=worker.execution_workspace(service,job)
    _,result=execute(workspace,submitted)
    assert detail(result)['unavailable']==[dict(run_id=saved['engine_run_id'],reason='registered_result_missing')]
    from perfsage.workbench import artifacts
    def forbidden_alias(*args):raise WorkbenchError('path_alias_forbidden')
    monkeypatch.setattr(artifacts,'_controlled',forbidden_alias)
    job=create_job(service,'alias-child',current)
    with pytest.raises(WorkbenchError,match='path_alias_forbidden'):
        worker.submit_analysis(service,job,current)


def test_continuation_reads_same_summary_before_frontier_selection(tmp_path,monkeypatch):
    """Real continuation entry rejects a changed snapshot before any new query."""
    from perfsage.vnext.engine import continue_investigation
    cfg=history_config(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_trace_task(workspace,'continuation-history',[frame(tmp_path)],configuration=cfg)
    _,result=execute(workspace,task);run=workspace/'e'/task['run_id']
    for ref in cfg['history_result_refs'].values():
        if ref:Path(ref['path']).unlink()
    # This fixture has no wakeup frontier. Reaching its exact native eligibility
    # rejection proves the continuation restored history without reading archives.
    with pytest.raises(ValueError,match='no budget-exhausted wakeup frontier'):
        continue_investigation(run,additional_nodes=2)
    path=run/'native-unit-order.json';order=json.loads(path.read_text(encoding='utf8'));order['history_summary_identity']='changed'
    path.write_text(json.dumps(order),encoding='utf8')
    with pytest.raises(native_unit.NativeUnitRejected,match='historical summary snapshot changed'):
        continue_investigation(run,additional_nodes=2)
    assert detail(json.loads((run/'analysis.json').read_text(encoding='utf8')))==detail(result)


def test_real_frontier_continuation_keeps_frozen_history_after_archive_deletion(tmp_path,monkeypatch):
    from perfsage.vnext.engine import continue_investigation
    cfg=history_config(tmp_path)
    cfg['budgets']['max_investigation_nodes']=1
    cfg['thresholds']['sleep_wakeup_min_duration_us']=0
    path=tmp_path/'frontier.ftrace'
    path.write_text('''h01.app-100 (100) [000] .... 1.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_state=R ==> next_comm=h01.app next_pid=100
h01.app-100 (100) [000] .... 1.001000000: print: B|100|Choreographer#doFrame 900
h01.app-100 (100) [000] .... 1.010000000: sched_switch: prev_comm=h01.app prev_pid=100 prev_state=S ==> next_comm=helper next_pid=200
helper-200 (200) [000] .... 1.020000000: sched_switch: prev_comm=helper prev_pid=200 prev_state=S ==> next_comm=waker next_pid=300
waker-300 (300) [000] .... 1.030000000: sched_wakeup: comm=helper pid=200 prio=120 success=1 target_cpu=0
waker-300 (300) [000] .... 1.031000000: sched_switch: prev_comm=waker prev_pid=300 prev_state=R ==> next_comm=helper next_pid=200
helper-200 (200) [000] .... 1.050000000: sched_wakeup: comm=h01.app pid=100 prio=120 success=1 target_cpu=0
helper-200 (200) [000] .... 1.055000000: sched_switch: prev_comm=helper prev_pid=200 prev_state=R ==> next_comm=h01.app next_pid=100
h01.app-100 (100) [000] .... 1.095000000: print: E
h01.app-100 (100) [000] .... 1.100000000: sched_switch: prev_comm=h01.app prev_pid=100 prev_state=S ==> next_comm=idle next_pid=0
''',encoding='utf8')
    workspace=tmp_path/'tasks'
    task=tasks.submit_trace_task(workspace,'frontier-history',[str(path)],configuration=cfg)
    _,first=execute(workspace,task)
    run=workspace/'e'/task['run_id'];order=json.loads((run/'native-unit-order.json').read_text(encoding='utf8'))
    eligible=[item for row in order['receipts'] for item in row.get('continuation_observation_ids',[])]
    assert eligible, 'Raw synthetic wakeup chain must produce a real native frontier'
    snapshot=(run/'native-history-input.json').read_bytes();population=detail(first)
    for ref in cfg['history_result_refs'].values():
        if ref:Path(ref['path']).unlink()
    calls=[];native_reduce=native_unit.reduce
    def watch(request,**kwargs):calls.append(copy.deepcopy(request));return native_reduce(request,**kwargs)
    monkeypatch.setattr(native_unit,'reduce',watch)
    continued=continue_investigation(run,additional_nodes=4,observation_ids=eligible)
    assert len(calls)==1 and calls[0]['frozen_input']['history_summary_input']['snapshot_identity']==population['snapshot_identity']
    assert detail(continued)==population
    assert continued['analysis_generation']==2
    assert (run/'native-history-input.json').read_bytes()==snapshot
    saved=json.loads((run/'analysis.json').read_text(encoding='utf8'))
    assert detail(saved)==population and saved['analysis_generation']==2
    assert len(saved['findings'])==len(first['findings'])
    assert Path(run/'report.html').is_file()
    assert continued['continuations'][-1]['observations']
    assert [(row['prior_nodes'],row['current_nodes'],row['remaining_frontier']) for row in continued['continuations'][-1]['observations']]==[(1,3,0)]


@pytest.mark.parametrize('error',[
    native_unit.NativeUnitCancelled('cancelled'),native_unit.NativeUnitRejected('rejected'),
    TimeoutError('budget expired'),RuntimeError('budget exhausted'),MemoryError(),KeyboardInterrupt(),
])
def test_registered_reader_control_error_wins_over_changed_archive(tmp_path,monkeypatch,error):
    from perfsage.vnext.result_store import ResultReader
    run=tmp_path/'current';run.mkdir();ref=archive(tmp_path)
    def controlled(self,keys):
        Path(ref['path']).unlink()
        raise error
    monkeypatch.setattr(ResultReader,'read',controlled)
    with pytest.raises(type(error)) as caught:
        freeze_history(run,'fp',['normal'],lambda ids:[],nullcontext,result_refs={'normal':ref})
    assert caught.value is error
    assert not (run/'native-history-input.json').exists()

def test_real_version_ab_derived_publish_uses_one_frozen_population(tmp_path):
    from perfsage.vnext import native_execution as execution
    from perfsage.vnext.engine import publish_derived_run
    cfg=history_config(tmp_path)
    sources=[]
    for side in ('target','baseline'):
        for index,group in enumerate(('A','B')):
            path=tmp_path/(side+'-'+group+'.ftrace')
            text=FRAME.replace('701',str(900+index))
            if side=='baseline':text=text.replace('5.044','5.009')
            path.write_text(text,encoding='utf8')
            sources.append(dict(source_id=side+'-'+group,path=str(path.resolve()),format='text_ftrace',
                sha256=sha(path),side=side,status='observed',selection_id=side+'-'+group,
                test_case_name='synthetic-case',test_case_execution_id='execution-1'))
    manifest=dict(run_id='version-history',config=cfg,sources=sources,metrics=[],local_scopes=[],cache_scope='run')
    work=tmp_path/'case-work';work.mkdir();jobs=[]
    for group in ('A','B'):
        selected=[s for s in sources if s['selection_id'].endswith(group)]
        request=execution._request(dict(manifest,run_id='part-'+group,sources=selected),
            'unit-'+group,'fp-'+group,native_unit.implementation_identity())
        assert 'history_summary_input' not in request['manifest']
        jobs.append(dict(batch=dict(sources=selected),request=request))
    refs=execution._execute_jobs(work,jobs,cfg,2,nullcontext,lambda:False,resume=False)
    assert len(refs)==2
    result=publish_derived_run(manifest,tmp_path/'aggregate',refs,2,workers=2)
    run=tmp_path/'aggregate';saved=json.loads((run/'analysis.json').read_text(encoding='utf8'))
    assert saved['case_batch_execution']['completed']==2
    assert saved['operation_frame_inventory']['frame_count']==4
    population=detail(saved)
    assert sum(row['sample_count'] for row in population['cohorts'])==2
    assert sum(row['normal_samples'] for row in population['cohorts'])==1
    assert sum(row['unknown_samples'] for row in population['cohorts'])==1
    assert len(population['populations'])==2
    assert all(row['frame_population']['frame_count']==10 for row in population['populations'])
    assert detail(result)==population
    assert Path(run/'report.html').is_file()
