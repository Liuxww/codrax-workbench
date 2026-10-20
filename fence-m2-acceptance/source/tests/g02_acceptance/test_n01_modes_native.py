"""Independent N01 mode acceptance through the console-delegated task facade.

Raw expectations precede execution: a 43 ms application frame, an outside
window, and the public launch trace's frame 91; missing launch/end evidence
must stay missing. No native callable or final calculation is substituted.
"""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import tasks
from perfsage.vnext.configuration import load_configuration


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'outputs/sprint-20261018-a16/auto-n01-modes' / ('attempt-' + os.environ.get('A16_MODES_ATTEMPT', 'manual'))
STARTUP = ROOT / 'tests/fixtures/native_parallel/1/startup-aosp.ftrace'
EXPECTED_LIBRARY = 'f05c4a629b8904e7f38f73cc09bf19d5e3d436a52111da0953d598404ad83f22'
FRAME = '''n01.mode-31415 (31415) [000] .... 5.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=n01.mode next_pid=31415 next_prio=120
n01.mode-31415 (31415) [000] .... 5.001000000: print: B|31415|Choreographer#doFrame 701
n01.mode-31415 (31415) [000] .... 5.001000000: print: B|31415|N01.ModeWork
n01.mode-31415 (31415) [000] .... 5.044000000: print: E
n01.mode-31415 (31415) [000] .... 5.044000000: print: E
n01.mode-31415 (31415) [000] .... 5.046000000: sched_switch: prev_comm=n01.mode prev_pid=31415 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120
idle-0 (0) [000] .... 5.080000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120
'''


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(name, value):
    path=OUT/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


@pytest.fixture(scope='module', autouse=True)
def bound_candidate():
    explicit=os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert explicit, 'Explicit delivered candidate required; default DLL forbidden'
    library=Path(explicit).resolve()
    assert digest(library)==EXPECTED_LIBRARY
    build=json.loads(library.with_suffix(library.suffix+'.build.json').read_text(encoding='utf-8'))
    assert build['artifact_sha256']==EXPECTED_LIBRARY
    assert {'analysis_unit.cpp','unit_sources.cpp','unit_scopes.cpp','unit_population.cpp'} <= {Path(name).name for name in build['sources']}
    native_before={name:digest(name) for name in build['sources']}
    assert native_before==build['sources']
    python_files=('window_tasks.py','mode_execution.py','native_execution.py','native_checkpoints.py',
                  'run_publication.py','native_result_projection.py','history_snapshots.py')
    python_before={str(ROOT/'src/perfsage/vnext'/name):digest(ROOT/'src/perfsage/vnext'/name) for name in python_files}
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=EXPECTED_LIBRARY)
    receipt=dict(library=str(library),artifact_sha256=EXPECTED_LIBRARY,abi=1,
                 build_sha256=digest(library.with_suffix(library.suffix+'.build.json')),
                 native_before=native_before,python_before=python_before,fixture_sha256=digest(STARTUP))
    save('binding.json',receipt)
    yield
    receipt.update(native_drift=[name for name,old in native_before.items() if digest(name)!=old],
        python_drift=[name for name,old in python_before.items() if digest(name)!=old],
        library_drift=digest(library)!=EXPECTED_LIBRARY)
    save('binding.json',receipt)
    assert not receipt['native_drift'] and not receipt['python_drift'] and not receipt['library_drift']


def config():
    value=load_configuration()
    value['workers']=1
    value['frame_platform']='guest'
    value['jank_detection']['mode']='present_fence'
    for name in ('llm','codrax','trace_streamer','trace_conversion','io_conversion'):
        value[name]={'enabled':False}
    return value


def frame_path(directory):
    path=directory/'independent.ftrace'
    path.write_text(FRAME,encoding='utf-8')
    return path


def startup_path(directory, *, endpoint=True):
    path=directory/'launch.ftrace'
    text=STARTUP.read_text(encoding='utf-8')
    if not endpoint:
        # Preserve the observed launch lifecycle, remove the entire draw tail.
        text=text.split('com.example.app-100 ( 100) [000] .... 2.020000000:')[0]
        text+='com.example.app-100 ( 100) [000] .... 2.050000000: print: C|100|N01.ObservationEnd|1\n'
    path.write_text(text,encoding='utf-8')
    return path


def read_result(status):
    return json.loads(Path(status['artifacts']['result.json']).read_text(encoding='utf-8'))


def run_and_read(workspace, task, *, resume=False):
    result=tasks.execute_task(workspace,task['run_id'],resume=resume,defer_retention=True)
    payload=read_result(result)
    assert Path(result['artifacts']['report.html']).is_file()
    assert tasks.task_status(workspace,task['run_id'])['status']==result['status']
    return result,payload


def startup_identity(value):
    return [(row.get('startup_id'),row.get('source_id'),row.get('start_ns'),row.get('end_ns')) for row in value['startups']]


def test_explicit_fence_valid_outside_and_resume(tmp_path):
    trace=frame_path(tmp_path)
    rows=[dict(row=2,trace=str(trace),application_name='n01.mode',platform='guest',start_ms=5001,end_ms=5044),
          dict(row=3,trace=str(trace),application_name='n01.mode',platform='guest',start_ms=6000,end_ms=6010)]
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'n01-fence',rows,kind='fence-gap',configuration=config())
    assert tasks.submit_window_task(workspace,'n01-fence',rows,kind='fence-gap',configuration=config())['run_id']==task['run_id']
    first,payload=run_and_read(workspace,task)
    assert len(payload['windows'])==2
    valid,outside=payload['windows']
    assert valid['window']['row']==2 and outside['window']['row']==3
    assert valid['status']=='analyzed'
    assert valid['frame_decision']['frame_search_status']=='found'
    candidates=valid['frame_decision']['candidate_frames']
    assert len(candidates)==1 and candidates[0]['frame_identity']==701
    assert candidates[0]['end_ns']-candidates[0]['start_ns']==43_000_000
    assert outside['status']=='outside_trace'
    assert not outside.get('details') and not outside.get('findings')
    assert first['status']!='completed', 'Outside range must not be silently completed as normal'
    resumed,again=run_and_read(workspace,task,resume=True)
    assert len(again['windows'])==2
    assert [row['window']['row'] for row in again['windows']]==[2,3]
    assert again['windows'][0]['frame_decision']['candidate_frames']==candidates
    with pytest.raises(ValueError):
        tasks.submit_window_task(workspace,'reversed',[dict(rows[0],end_ms=5000)],kind='fence-gap',configuration=config())
    save('fence.json',dict(task=task,first=first,resumed=resumed,result=payload,resumed_result=again))


def test_automatic_startup_native_save_resume(tmp_path):
    trace=startup_path(tmp_path)
    workspace=tmp_path/'tasks'
    task=tasks.submit_startup_task(workspace,'n01-startup',[str(trace)],configuration=config())
    first,payload=run_and_read(workspace,task)
    assert first['status']=='partial'
    assert payload['status']=='PARTIAL' and len(payload['startups'])==1
    row=payload['startups'][0]
    assert row['start_ns']<row['end_ns']
    assert 1_970_000_000 <= row['start_ns'] <= 2_000_000_000
    assert 2_030_000_000 <= row['end_ns'] <= 2_040_000_000
    assert row['first_frame_endpoint']['status']=='observed'
    assert row['first_frame_endpoint']['draw']['frame_identity']==91
    assert row['completion_evidence']=='not_observed'
    assert payload['execution_summary']['startup_count']==1
    assert json.loads(Path(first['artifacts']['analysis.json']).read_text(encoding='utf-8'))['startups']==payload['startups']
    resumed,again=run_and_read(workspace,task,resume=True)
    assert startup_identity(again)==startup_identity(payload)
    assert again['execution_summary']['startup_count']==1
    save('automatic-startup.json',dict(task=task,first=first,resumed=resumed,result=payload,resumed_result=again))


def test_explicit_startup_window_native_save_resume(tmp_path):
    trace=startup_path(tmp_path)
    rows=[dict(row=7,trace=str(trace),application_name='com.example.app',platform='aosp',start_ms=1970,end_ms=2040)]
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'n01-startup-window',rows,kind='startup',configuration=config())
    first,payload=run_and_read(workspace,task)
    assert len(payload['windows'])==1 and payload['windows'][0]['window']['row']==7
    assert payload['windows'][0]['status']=='matched'
    assert len(payload['startups'])==1
    row=payload['startups'][0]
    assert row['end_ns']==2_040_000_000
    assert row['first_frame_endpoint']['status']=='observed'
    assert row['completion_evidence']=='not_observed'
    assert first['status']=='partial'
    _,again=run_and_read(workspace,task,resume=True)
    assert startup_identity(again)==startup_identity(payload)
    assert again['execution_summary']['startup_count']==1
    save('startup-window.json',dict(task=task,first=first,result=payload,resumed_result=again))


@pytest.mark.parametrize('launch', [True,False], ids=['missing-draw-endpoint','ordinary-frame-is-not-startup'])
def test_startup_missing_evidence_is_not_success(tmp_path,launch):
    trace=startup_path(tmp_path,endpoint=False) if launch else frame_path(tmp_path)
    workspace=tmp_path/'tasks'
    task=tasks.submit_startup_task(workspace,'n01-negative',[str(trace)],configuration=config())
    first,payload=run_and_read(workspace,task)
    assert first['status'] in ('partial','failed')
    assert payload['status'] in ('PARTIAL','FAIL')
    assert payload['execution_summary']['startup_count']==len(payload['startups'])
    assert all((row.get('first_frame_endpoint') or {}).get('status')!='observed' for row in payload['startups'])
    if not launch:
        assert payload['startups']==[] and payload['execution_summary']['startup_count']==0
    save('missing-endpoint.json' if launch else 'ordinary-traffic.json',dict(task=task,status=first,result=payload))


@pytest.mark.parametrize('kind',['fence-gap','startup'])
def test_mode_queued_cancellation_never_publishes(tmp_path,kind):
    workspace=tmp_path/'tasks'
    if kind=='startup':
        path=startup_path(tmp_path)
        task=tasks.submit_startup_task(workspace,'n01-cancel',[str(path)],configuration=config())
    else:
        path=frame_path(tmp_path)
        rows=[dict(row=1,trace=str(path),application_name='n01.mode',start_ms=5001,end_ms=5044)]
        task=tasks.submit_window_task(workspace,'n01-cancel',rows,kind=kind,configuration=config())
    cancelled=tasks.cancel_task(workspace,task['run_id'])
    assert cancelled['status']=='cancelled'
    result=tasks.execute_task(workspace,task['run_id'])
    assert result['status']=='cancelled'
    assert not tasks.task_status(workspace,task['run_id'])['artifacts']
    run=workspace/task['run_id']
    assert not list(run.glob('native-unit-checkpoints/*.reference.json'))
    assert not (run/'result.json').exists() and not (run/'report.html').exists()
    save('cancel-'+kind+'.json',dict(task=task,cancelled=cancelled,execution=result))
