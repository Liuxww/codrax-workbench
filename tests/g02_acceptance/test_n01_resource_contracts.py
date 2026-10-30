"""A16 N01 resource contracts; orchestration and real-native evidence are separate.

Python tests exercise real batch/admission/checkpoint code with a declared
controlled work callback. Native tests use only the explicitly bound fresh DLL.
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
from threading import Event, Lock, Thread
from time import perf_counter

import pytest

from perfsage import native_unit
from perfsage.vnext.case_batches import source_batches
from perfsage.vnext.case_scheduler import prepared_batches, resident_batch_bytes
from perfsage.vnext.source_lifecycle import SourceCapacityError

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'outputs/sprint-20261018-a16/n01-resource-checks'
LIBRARY_SHA='41c2952317eceac9d809a7ba9821e6cad39e7d340aa023b8cdd816041ed5d433'
SOURCE_SHA='88fece641acb2837d59516d75f3b7e69d44495954c2059661d7d5847fee7d93c'
RAW='''n01.resource-700 (700) [000] .... 7.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=n01.resource next_pid=700 next_prio=120
n01.resource-700 (700) [000] .... 7.001000000: print: B|700|Choreographer#doFrame 703
n01.resource-700 (700) [000] .... 7.001000000: print: B|700|N01.ResourceWork
n01.resource-700 (700) [000] .... 7.044000000: print: E
n01.resource-700 (700) [000] .... 7.044000000: print: E
n01.resource-700 (700) [000] .... 7.046000000: sched_switch: prev_comm=n01.resource prev_pid=700 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120
idle-0 (0) [000] .... 7.080000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120
'''


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def test_python_dual_population_survives_source_order(tmp_path):
    sources=[]
    for execution in ('one','two'):
        for side in ('target','baseline'):
            for group in ('A','B'):
                identity=f'{side}-{group}-{execution}'
                sources.append(dict(source_id=identity,side=side,status='observed',format='text_ftrace',
                    path=str(tmp_path/(side+group)/('case_'+execution)/'hitrace'/(identity+'.ftrace'))))
    expected={execution:{row['source_id'] for row in sources if row['source_id'].endswith(execution)} for execution in ('one','two')}
    for ordered in (sources,list(reversed(sources)),sources[::2]+sources[1::2]):
        batches=source_batches(ordered,[])
        assert len(batches)==2
        actual={row['case_identities'][0]['test_case_execution_id']:{source['source_id'] for source in row['sources']} for row in batches}
        assert actual==expected
        assert sum(len(row['sources']) for row in batches)==8
        for batch in batches:
            assert [row['source_id'] for row in batch['sources']]==[row['source_id'] for row in ordered if row['source_id'] in {s['source_id'] for s in batch['sources']}]
            assert [row['side'] for row in batch['sources']].count('baseline')==2
            assert [row['side'] for row in batch['sources']].count('target')==2


def test_python_completion_reclaims_slots_without_reordering_population():
    refilled=Event();first_entered=Event();third_done=Event();guard=Lock()
    active=0;peak=0;allocations={};finished=[];released=[]
    jobs=[dict(id=i,batch=dict(sources=[{}]*size)) for i,size in enumerate((2,1,3))]
    def prepare(job,slots):
        nonlocal active,peak
        with guard:
            active+=slots;peak=max(peak,active);allocations[job['id']]=slots
        try:
            if job['id']==0:
                first_entered.set();assert refilled.wait(5);assert third_done.wait(5)
            elif job['id']==1:assert first_entered.wait(5)
            else:refilled.set()
            with guard:finished.append(job['id'])
            return job['id']
        finally:
            with guard:active-=slots
            if job['id']==2:third_done.set()
    with prepared_batches(jobs,3,prepare,released.append,lambda:None) as completed:
        consumed=[result for _,result in completed]
    assert consumed==released==[0,1,2]
    assert allocations=={0:2,1:1,2:1} and peak<=3 and active==0
    assert finished.index(1)<finished.index(0) and finished.index(2)<finished.index(0)


@pytest.mark.parametrize('known',[True,False])
def test_python_byte_residency_outlives_compute_completion(known):
    second=Event();released=[]
    jobs=[dict(id=i,batch=dict(sources=[dict(acquisition_ref=str(i),size_bytes=6 if known else None,max_size_bytes=6)])) for i in range(2)]
    def prepare(job,slots):
        if job['id']==1:second.set()
        return job['id']
    capacity=10 if known else 400*1024*1024
    with prepared_batches(jobs,4,prepare,released.append,lambda:None,byte_capacity=capacity) as completed:
        job,result=next(completed)
        assert result==0
        assert not second.wait(.15), 'Completed compute must retain raw-byte reservation until release'
        assert [row for _,row in completed]==[1]
    assert released==[0,1]


def test_python_oversized_case_rejected_before_work():
    started=[]
    job=dict(batch=dict(sources=[dict(acquisition_ref='a',size_bytes=6),dict(acquisition_ref='b',size_bytes=6)]))
    with pytest.raises(SourceCapacityError) as error:
        with prepared_batches([job],4,lambda *args:started.append(args),lambda _:None,lambda:None,byte_capacity=10) as completed:
            list(completed)
    assert error.value.code=='capacity_exceeded' and started==[]
    assert resident_batch_bytes([dict(path='existing-local.ftrace',size_bytes=100)],10)==0


def test_python_inflight_late_success_cannot_commit(monkeypatch,tmp_path):
    """Declared fake native work; only real orchestration/commit guard is tested."""
    from perfsage.vnext import native_execution as execution
    from perfsage.vnext.native_checkpoints import _sources_identity
    entered=Event();cancel=Event();resume=Event();errors=[];callbacks=[]
    manifest=dict(run_id='controlled',config={},sources=[dict(source_id='s',side='target',sha256='frozen',path='synthetic.ftrace')])
    request=execution._request(manifest,'controlled-unit','fp',dict(abi=1,artifact_sha256='controlled-boundary'))
    def fake_execute(value,**options):
        entered.set();assert resume.wait(5)
        return dict(schema='native-analysis-unit-result/1',unit_identity=value['unit_identity'],
            analysis_fingerprint=value['analysis_fingerprint'],attempt=value['attempt'],
            analysis=dict(status='succeeded',sources=[dict(source_id='s',status='observed')]),
            receipt=dict(schema='native-analysis-unit-receipt/1',unit_identity=value['unit_identity'],
                analysis_fingerprint=value['analysis_fingerprint'],kind='trace',run_id='controlled',configuration={},
                source_identities=_sources_identity(manifest['sources'])),
            continuation=dict(investigation=dict(eligible_observation_ids=[]),budget_receipt={'spent':9}))
    monkeypatch.setattr(native_unit,'execute',fake_execute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:([dict(source_id='s',path='prepared')],[]))
    def run():
        try:execution._execute_jobs(tmp_path,[dict(batch=dict(sources=manifest['sources']),request=request)],
            dict(budgets=dict(max_trace_bytes=1024)),1,nullcontext,cancel.is_set,resume=False,
            on_unit=lambda *args:callbacks.append(args))
        except Exception as error:errors.append(error)
    thread=Thread(target=run);thread.start()
    try:
        assert entered.wait(5);cancel.set();resume.set();thread.join(5)
        assert not thread.is_alive()
    finally:cancel.set();resume.set();thread.join(5)
    assert len(errors)==1 and isinstance(errors[0],native_unit.NativeUnitCancelled)
    assert callbacks==[] and not list(tmp_path.glob('native-unit-checkpoints/*.json'))


@pytest.fixture(scope='module')
def candidate():
    selected=os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert selected, 'Current recovery candidate required; no default or f05 historical library'
    library=Path(selected).resolve()
    assert digest(library)==LIBRARY_SHA
    build=json.loads(library.with_suffix(library.suffix+'.build.json').read_text(encoding='utf-8'))
    assert build['artifact_sha256']==LIBRARY_SHA
    assert digest(ROOT/'native/unit_sources.cpp')==SOURCE_SHA
    assert all(digest(name)==value for name,value in build['sources'].items())
    record=dict(library=str(library),artifact_sha256=LIBRARY_SHA,abi=1,source_before=build['sources'],
        sidecar_sha256=digest(library.with_suffix(library.suffix+'.build.json')))
    save(OUT/'native-binding.json',record)
    yield library
    record['source_drift']=[name for name,value in build['sources'].items() if digest(name)!=value]
    record['library_drift']=digest(library)!=LIBRARY_SHA
    save(OUT/'native-binding.json',record)
    assert not record['source_drift'] and not record['library_drift']


def _native_request(directory, *, unknown=False,budget=None):
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _request
    path=directory/'independent.ftrace'
    path.write_text(RAW.replace('sched_switch:','unsupported_event:') if unknown else RAW,encoding='utf-8')
    config=load_configuration();config['frame_platform']='aosp'
    config['jank_detection'].update(mode='frame_duration',frame_duration_ms=20)
    for key in ('llm','codrax','trace_streamer','trace_conversion','io_conversion'):config[key]={'enabled':False}
    if budget is not None:config['budgets']['max_events_per_trace']=budget
    identity=dict(schema='a16-synthetic-external-identity/1',fingerprint=[(1<<64)-17,(1<<63)+123,path.stat().st_size,7_000_000_000,9])
    source=dict(source_id='independent',side='target',format='text_ftrace',status='observed',path=str(path),
        sha256=digest(path),file_identity=copy.deepcopy(identity),local_copy_identity=copy.deepcopy(identity))
    value=_request(dict(run_id='a16-resource',sources=[source],config=config,metrics=[],local_scopes=[]),
        'resource-unit','resource-fp',dict(abi=1,artifact_sha256=LIBRARY_SHA))
    value['input_assets']=[dict(source,cache_directory=str(directory/'facts'))]
    return value


def _child(directory,request,name,operation='execute'):
    input_path=directory/(name+'-request.json');output=directory/(name+'-result.json')
    save(input_path,request)
    result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--native-child',str(input_path),str(output),operation],
        cwd=ROOT,env=dict(os.environ),capture_output=True,text=True,timeout=120)
    assert result.returncode==0,result.stdout+result.stderr
    return json.loads(output.read_text(encoding='utf-8'))


@pytest.mark.parametrize('unknown',[False,True])
def test_native_fresh_process_disk_restore_large_identity(candidate,tmp_path,unknown):
    request=_native_request(tmp_path,unknown=unknown)
    cold=_child(tmp_path,request,'cold')
    assert cold['outcome']['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status']=='saved'
    asset=cold['outcome']['continuation']['assets'][0]
    assert Path(asset['path']).is_file()
    assert asset['identity']['source']['file_identity']['fingerprint'][:2]==[(1<<64)-17,(1<<63)+123]
    Path(request['manifest']['sources'][0]['path']).unlink()
    assert not Path(request['manifest']['sources'][0]['path']).exists()
    request['input_assets']=[asset]
    restored=_child(tmp_path,request,'restore')
    assert restored['pid']!=cold['pid']
    assert restored['library_sha256']==cold['library_sha256']==LIBRARY_SHA
    assert restored['outcome']['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status']=='reused'
    assert restored['facts']==cold['facts']
    # Only four explicit runtime source-audit fields differ. Their transitions
    # are asserted before removal; every other analysis field remains exact.
    normalized=[]
    for result,status in ((cold,'saved'),(restored,'reused')):
        analysis=copy.deepcopy(result['outcome']['analysis'])
        diagnostics=[analysis['findings'][0]['source_status']['diagnostics'],
            analysis['findings'][0]['result']['source_status']['diagnostics'],
            analysis['fragment_inventory']['sources'][0]['source_diagnostics'],
            analysis['frame_inventory']['source_fact_inventory'][0]['source_diagnostics']]
        for value in diagnostics:assert value.pop('recovery_status')==status
        normalized.append(analysis)
    assert normalized[0]==normalized[1]
    finding=restored['outcome']['analysis']['findings'][0]
    assert finding['end_ns']-finding['start_ns']==43_000_000
    if unknown:
        assert finding['primary_conclusion']['status'] in ('unknown','insufficient')
        assert restored['outcome']['analysis']['coverage']['unexplained_target_frames']>=1
    else:assert finding['states_ns']['running']==43_000_000
    original=digest(asset['path'])
    cancelled=_child(tmp_path,request,'cancel','cancel')
    assert cancelled['exception']=='NativeUnitCancelled' and digest(asset['path'])==original
    assert not list(tmp_path.rglob('native-unit-checkpoints'))
    save(OUT/('disk-unknown.json' if unknown else 'disk-running.json'),dict(cold=cold,restored=restored,
        cancelled=cancelled,raw_removed=True,checkpoint_used=False,session_shared=False))


def test_native_budget_exhaustion_is_failed_not_normal(candidate,tmp_path):
    request=_native_request(tmp_path,budget=2)
    result=_child(tmp_path,request,'budget')
    value=result['outcome']['analysis']
    assert value['status']=='failed' and value['sources'][0]['status']=='budget_exhausted'
    assert value['sources'][0]['error_code']=='parse_budget_exhausted'
    assert 'budget' in value['sources'][0]['error'] and value['findings']==[]
    assert request['manifest']['config']['budgets']['max_events_per_trace']==2
    save(OUT/'native-budget.json',result)


def test_native_partial_source_failure_and_reversed_order_preserve_population(candidate,tmp_path):
    request=_native_request(tmp_path)
    target=request['manifest']['sources'][0]
    normal=tmp_path/'normal.ftrace';normal.write_text(RAW.replace('7.044000000','7.009000000'),encoding='utf-8')
    broken=tmp_path/'broken.ftrace';broken.write_text('bad-99 [000] .... 7.001000: sched_wakeup: pid="unterminated\n',encoding='utf-8')
    sources=[target,dict(target,source_id='normal-baseline',side='baseline',path=str(normal),sha256=digest(normal)),
             dict(target,source_id='broken-baseline',side='baseline',path=str(broken),sha256=digest(broken))]
    results=[]
    for name,ordered in [('forward',sources),('reverse',list(reversed(sources)))]:
        value=copy.deepcopy(request);value['manifest']['sources']=ordered
        value['input_assets']=[dict(row,cache_directory=str(tmp_path/(name+'-'+row['source_id']))) for row in ordered]
        result=_child(tmp_path,value,name)
        analysis=result['outcome']['analysis'];results.append(analysis)
        assert analysis['status']=='partial'
        statuses={row['source_id']:row['status'] for row in analysis['sources']}
        assert statuses=={'independent':'observed','normal-baseline':'observed','broken-baseline':'failed'}
        assert analysis['coverage']['failed']==1 and analysis['coverage']['target_jank_frames']==1
        assert not [row for row in analysis['findings'] if row['source_id']=='broken-baseline']
        inventory=analysis['operation_frame_inventory']
        assert inventory['frame_count']==2 and inventory['normal_frames']==1 and inventory['anomaly_frames']==1
    a={row['source_id']:(row['observation_id'],row['states_ns'],row['primary_conclusion']['mechanism']) for row in results[0]['findings']}
    b={row['source_id']:(row['observation_id'],row['states_ns'],row['primary_conclusion']['mechanism']) for row in results[1]['findings']}
    assert a==b
    save(OUT/'native-partial-order.json',dict(forward=results[0],reverse=results[1]))


def _worker(input_path,output_path,operation):
    value=json.loads(Path(input_path).read_text(encoding='utf-8'));started=perf_counter()
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=LIBRARY_SHA)
    try:outcome=native_unit.execute(value,cancelled=lambda:operation=='cancel')
    except native_unit.NativeUnitCancelled:
        save(output_path,dict(pid=os.getpid(),exception='NativeUnitCancelled'));return
    facts=None
    if outcome.get('continuation',{}).get('assets'):
        library=native_unit.available_library();handle=ctypes.c_void_p()
        library.perfsage_facts_open.argtypes=[ctypes.c_char_p,ctypes.POINTER(ctypes.c_void_p)]
        library.perfsage_facts_open.restype=ctypes.c_int
        assert library.perfsage_facts_open(outcome['continuation']['assets'][0]['path'].encode(),ctypes.byref(handle))==0
        try:
            data=ctypes.c_char_p();size=ctypes.c_size_t()
            library.perfsage_facts_project.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_char_p),ctypes.POINTER(ctypes.c_size_t)]
            library.perfsage_facts_project.restype=ctypes.c_int
            assert library.perfsage_facts_project(handle,None,0,ctypes.byref(data),ctypes.byref(size))==0
            facts=json.loads(ctypes.string_at(data,size.value).decode())
        finally:
            library.perfsage_facts_free.argtypes=[ctypes.c_void_p];library.perfsage_facts_free(handle)
    save(output_path,dict(pid=os.getpid(),outcome=outcome,facts=facts,native_seconds=perf_counter()-started,
        library_sha256=native_unit.implementation_identity()['artifact_sha256']))


if __name__=='__main__' and len(sys.argv)==5 and sys.argv[1]=='--native-child':
    _worker(*sys.argv[2:])
