"""Nonempty, isolated acceptance in the candidate service interpreter.

No network/model calls or production database; keep the output for diagnosis.
"""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import sys
import time


ACCEPTANCE_TRACE=(
    'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'
    'com.example.app-42 ( 42) [000] .... 1.000000: print: B|42|Choreographer#doFrame 1\n'
    'com.example.app-42 ( 42) [000] .... 1.001000: print: B|42|measure\n'
    'com.example.app-42 ( 42) [000] .... 1.080000: print: E|42|\n'
    'com.example.app-42 ( 42) [000] .... 1.090000: print: E|42|\n'
    'com.example.app-42 ( 42) [000] .... 1.200000: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20\n').encode()


def tool_request(config,scratch):
    from copy import deepcopy
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    scratch=Path(scratch)
    trace=scratch/'tool-acceptance.ftrace'
    raw=ACCEPTANCE_TRACE.replace(b'sched_switch:',b'unused_event:');trace.write_bytes(raw)
    config=deepcopy(config);config['codrax']['enabled']=True
    config['trace_streamer']={'enabled':False}
    source=dict(source_id='tool-source',path=str(trace),side='target',format='text_ftrace',
        status='observed',sha256=hashlib.sha256(raw).hexdigest())
    manifest=dict(run_id='tool-unit',sources=[source],config=config,metrics=[],local_scopes=[])
    unit=_request(manifest,'tool-unit','tool-fingerprint',native_unit.implementation_identity())
    unit['input_assets']=[dict(source,cache_directory=str(scratch/'tool-facts'))]
    return unit


def probe_owned_tools(unit,checkpoint,*,require_nonempty=True):
    """Compare owned tools with the existing JSON transport on synthetic input."""
    from perfsage import native_unit
    from perfsage.vnext.native_checkpoints import _save_native_checkpoint,_load_outcome
    original=native_unit.execute(unit)
    planned=native_unit.tools(dict(schema='native-analysis-tools-request/1',action='plan',
        outcome=original,state={}))
    plan=planned['plan']
    if plan['io']['records']:
        raise ValueError('acceptance requires no synthetic I/O conversion tasks')
    if bool(plan['codrax'])!=require_nonempty:
        raise ValueError('acceptance requires a '+('nonempty' if require_nonempty else 'empty')+' synthetic codrax plan')
    # Synthetic replies only; this probe never invokes a model or external tool.
    replies=dict(plan_identity=plan['plan_identity'],io=[],codrax=[dict(
        observation_id=row['id'],status='succeeded',result=dict(status='unknown',conclusions=[]))
        for row in plan['codrax']])
    expected=native_unit.tools(dict(schema='native-analysis-tools-request/1',action='apply',
        outcome=original,plan=plan,replies=replies))
    expected.pop('diagnostics',None)
    with native_unit.execute_owned(unit) as owned:
        assert owned.plan_tools({},lambda:False)==planned
        assert owned.apply_tools(plan,replies,lambda:False) is owned
        ref,header=_save_native_checkpoint(checkpoint,unit,nullcontext,lambda:False,producer=owned.write_checkpoint)
    restored=_load_outcome(ref)
    assert header['streamed_bytes']>0
    assert json.dumps(restored,sort_keys=True,allow_nan=False)==json.dumps(expected,sort_keys=True,allow_nan=False)
    before=original['analysis'];after=restored['analysis']
    assert [row['primary_conclusion'] for row in before['findings']]==[
        row['primary_conclusion'] for row in after['findings']]
    assert before['impact_attribution']==after['impact_attribution']
    return restored


def probe(scratch):
    from native_deployment import verify_runtime
    from release_runtime import verify_release
    from perfsage import native_unit
    from perfsage.native_library import discover_native_library
    from perfsage.vnext import tasks,configuration
    from perfsage.vnext.native_execution import _request
    from perfsage.workbench.storage import Store,encode
    from perfsage.workbench.contracts import request_digest
    from perfsage.workbench.inputs import UploadSink
    from perfsage.workbench import worker
    from perfsage.workbench.artifacts import artifact_response
    root=Path(__file__).resolve().parents[2];scratch=Path(scratch).resolve()
    verify_release(root)
    library=discover_native_library()
    assert library is not None
    verify_runtime(library,root)
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf8'))
    config.update(workers=1,backend='python',codrax={'enabled':False},llm={'enabled':False},history_runs=[])
    config['jank_detection']['mode']='frame_duration'
    raw=ACCEPTANCE_TRACE
    trace=scratch/'acceptance.ftrace';trace.write_bytes(raw)
    store=Store(scratch/'service').initialize()
    with store.db(write=True) as db:
        db.execute('INSERT INTO users(id,username,password_hash) VALUES(?,?,?)',('u','acceptance','unused'))
        db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)',('p','acceptance',time.time()))
        db.execute('INSERT INTO members VALUES(?,?,?,?,?)',('p','u','analyst',0,1))
    def job(name,request,kind='analysis',dataset=None):
        row=dict(id=name,project_id='p',creator='u',request=encode(request),kind=kind,
            request_key='acceptance-'+name,request_digest=request_digest(request),
            status='running',dataset_id=dataset,engine_request_id='request-'+name if kind=='analysis' else None,
            attempt=1,created=time.time(),updated=time.time())
        with store.db(write=True) as db:
            db.execute('INSERT INTO jobs('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
            db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,?,?,?)',
                ('attempt-'+name,name,1,'running',time.time()))
            return dict(db.execute('SELECT * FROM jobs WHERE id=?',(name,)).fetchone())
    upload=UploadSink(store,'p','u','acceptance.ftrace');upload.write(raw);accepted=upload.finish()
    preparation=job('prepare',{},'prepare',accepted['id']);worker.execute_job(store,preparation['id'],1)
    request=dict(dataset_ids=[accepted['id']],configuration=config,kind='trace')
    selected=job('analysis',request);worker.execute_job(store,selected['id'],1)
    with store.db() as db:
        saved=dict(db.execute("SELECT * FROM jobs WHERE id='analysis'").fetchone())
        assert saved['status']=='completed',saved
        artifact=dict(db.execute("SELECT * FROM artifacts WHERE job_id='analysis' AND name='report.html'").fetchone())
    response=artifact_response(store,artifact,'online')
    assert response.status_code==200 and b'<html' in response.body.lower()
    workspace=worker.execution_workspace(store,selected)
    result=tasks.task_status(workspace,saved['engine_run_id'])
    analysis=json.loads(Path(result['artifacts']['analysis.json']).read_text(encoding='utf8'))
    assert analysis['findings'] and analysis['metrics']
    # Real claim/cancel/explicit resume, with the public run identity preserved.
    pending=tasks.submit_trace_task(scratch/'resume','resume',[str(trace)],configuration=config)
    tasks.cancel_task(scratch/'resume',pending['run_id'])
    assert tasks.execute_task(scratch/'resume',pending['run_id'])['status']=='cancelled'
    resumed=tasks.execute_task(scratch/'resume',pending['run_id'],resume=True)
    assert resumed['status']=='completed' and resumed['run_id']==pending['run_id']
    source=dict(source_id='probe-source',path=str(trace),side='target',format='text_ftrace',
        status='observed',sha256=hashlib.sha256(raw).hexdigest())
    manifest=dict(run_id='probe-unit',sources=[source],config=config,metrics=[],local_scopes=[])
    unit=_request(manifest,'probe-unit','probe-fingerprint',native_unit.implementation_identity())
    unit['input_assets']=[dict(source,cache_directory=str(scratch/'facts'))]
    restored=probe_owned_tools(unit,scratch/'checkpoint',require_nonempty=False)
    assert restored['analysis']['findings']
    # Missing scheduler evidence creates an unresolved synthetic observation,
    # exercising actual tool admission/application rather than an empty plan.
    probe_owned_tools(tool_request(config,scratch),scratch/'tool-checkpoint')
    report=dict(status='passed',source=str(root),python=sys.executable,native=str(library),
        implementation=native_unit.implementation_identity(),checks=['service_upload_prepare_execute_reduce_report',
        'cancel_explicit_resume_identity','owned_plan_apply','nonempty_owned_tools_transport_equivalence',
        'stream_checkpoint_digest_receipt','saved_analysis_read'])
    (scratch/'acceptance.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    return report


if __name__=='__main__':
    probe(sys.argv[1])
