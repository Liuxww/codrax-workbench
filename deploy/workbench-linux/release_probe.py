"""Nonempty, isolated acceptance in the candidate service interpreter.

Only synthetic loopback transport, no external model calls or production data.
"""
from contextlib import ExitStack,nullcontext
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch
from release_probe_service import SERVICE_SCENARIOS,probe_service_scenarios,synthetic_agent


REQUIRED_SCENARIOS=SERVICE_SCENARIOS+('cancel_resume','owned_empty','owned_nonempty','large_window_inputs')


def run_check(report,scratch,name,action):
    """Persist the completed prefix and preserve the failing step and cause."""
    started=time.monotonic()
    row=dict(name=name,status='running');report['scenarios'].append(row)
    path=scratch/'acceptance.json'
    path.write_text(json.dumps(report,indent=2),encoding='utf8')
    print('Acceptance: '+name+' running',flush=True)
    try:
        evidence=action()
    except Exception as error:
        row.update(status='failed',elapsed_seconds=round(time.monotonic()-started,3),
                   error_type=type(error).__name__,error=str(error))
        report['status']='failed'
        path.write_text(json.dumps(report,indent=2),encoding='utf8')
        raise RuntimeError('acceptance failed at '+name+' after '+str(row['elapsed_seconds'])+
                           's: '+type(error).__name__+': '+str(error)+'; evidence='+str(path)) from error
    row.update(status='passed',elapsed_seconds=round(time.monotonic()-started,3),evidence=evidence)
    path.write_text(json.dumps(report,indent=2),encoding='utf8')
    print('Acceptance: '+name+' passed ('+str(row['elapsed_seconds'])+'s)',flush=True)


ACCEPTANCE_TRACE=(
    'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'
    # A complete predecessor supplies the final frame-window fallback. Its end
    # coincides with the tested frame start, preserving the 90/60 ms contract.
    'com.example.app-42 ( 42) [000] .... 0.999000: print: B|42|Choreographer#doFrame 0\n'
    'com.example.app-42 ( 42) [000] .... 1.000000: print: E|42|\n'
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


def assert_same_result(actual,expected,path='$'):
    """Compare reruns strictly except for the schema's computation stopwatch."""
    if type(actual) is not type(expected):
        raise AssertionError(f'{path}: type {type(actual).__name__} != {type(expected).__name__}')
    if isinstance(actual,dict):
        if actual.keys()!=expected.keys():
            raise AssertionError(f'{path}: fields differ; actual_only={sorted(actual.keys()-expected.keys())}; '
                                 f'expected_only={sorted(expected.keys()-actual.keys())}')
        for key in sorted(actual):
            if key=='elapsed_ns' and actual.get('schema')==expected.get('schema')=='runnable-contention/1':
                # These are independent native executions. Keep both saved
                # values intact; require valid stopwatches rather than equality.
                for value in (actual[key],expected[key]):
                    if type(value) is not int or value<0:
                        raise AssertionError(f'{path}.{key}: expected a nonnegative integer stopwatch; got {value!r}')
                continue
            assert_same_result(actual[key],expected[key],f'{path}.{key}')
    elif isinstance(actual,list):
        if len(actual)!=len(expected):raise AssertionError(f'{path}: length {len(actual)} != {len(expected)}')
        for index,(left,right) in enumerate(zip(actual,expected)):
            assert_same_result(left,right,f'{path}[{index}]')
    elif json.dumps(actual,allow_nan=False)!=json.dumps(expected,allow_nan=False):
        raise AssertionError(f'{path}: {actual!r} != {expected!r}')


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
        assert_same_result(owned.plan_tools({},lambda:False),planned,'$.plan')
        assert owned.apply_tools(plan,replies,lambda:False) is owned
        ref,header=_save_native_checkpoint(checkpoint,unit,nullcontext,lambda:False,producer=owned.write_checkpoint)
    restored=_load_outcome(ref)
    assert header['streamed_bytes']>0
    assert_same_result(restored,expected)
    before=original['analysis'];after=restored['analysis']
    assert [row['primary_conclusion'] for row in before['findings']]==[
        row['primary_conclusion'] for row in after['findings']]
    assert before['impact_attribution']==after['impact_attribution']
    return restored


def probe_large_window_inputs(config,scratch):
    """Read the same frame through both large-input paths without a warm facts cache."""
    from perfsage import native_unit
    from perfsage.analysis_execution_policy import deterministic_configuration
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.source_preparation import read_window_inputs

    trace=scratch/'large.ftrace'
    # Put all real events beyond the first 8 MiB of comment lines.
    raw=(b'#'+b' '*8190+b'\n')*1024+ACCEPTANCE_TRACE
    size=trace.write_bytes(raw)
    source=dict(source_id='large',path=str(trace),side='target',format='text_ftrace',
                status='observed',sha256=hashlib.sha256(raw).hexdigest())
    manifest=dict(run_id='large',sources=[source],config=config,metrics=[],local_scopes=[])
    unit=_request(manifest,'large','large-window',native_unit.implementation_identity(),output_profile='report')
    unit.update(frame_fact_window_ms=deterministic_configuration({})['frame_fact_window_ms'],
                final_frame_results=True,frame_cards_only=True)
    results={}
    for kind in (native_unit.BlockInput,native_unit.Snapshot):
        unit['input_assets']=[dict(source,cache_directory=str(scratch/kind.__name__))]
        with ExitStack() as lease:
            prepared=read_window_inputs([source],unit['input_assets'],reservation=size,max_trace_bytes=size,
                cancelled=lambda:False,shared_open=lambda asset:open(asset['path'],'rb',buffering=0),
                stream_lease=lease if kind is native_unit.BlockInput else None)
            assert isinstance(prepared[0],kind),(kind.__name__,unit['input_assets'])
            inputs=native_unit.ConsumableInputs(prepared)
            analysis=native_unit.execute(unit,window_inputs=inputs)['analysis']
            assert not inputs and analysis['status']=='succeeded' and analysis['findings'],kind.__name__
            results[kind.__name__]=analysis
    assert_same_result(results['BlockInput'],results['Snapshot'])
    card,=adapt(results['Snapshot'])['frame']['items']
    assert card['target']['frame_duration_ms']==90.0,card['target']['frame_duration_ms']
    return dict(bytes=size,readers=list(results),frame_duration_ms=card['target']['frame_duration_ms'])


def probe(scratch):
    scratch=Path(scratch).resolve()
    # Synthetic comparisons must not learn into the installation's history,
    # nor attempt to create mutable SQLite files in the sealed source tree.
    with patch.dict(os.environ,{'PERFSAGE_FRAME_MARKER_STATS':str(scratch/'frame-marker-statistics.sqlite')}):
        return _probe(scratch)


def _probe(scratch):
    from native_deployment import verify_runtime
    from release_runtime import verify_release
    from perfsage import native_unit
    from perfsage.native_library import discover_native_library
    from perfsage.vnext import tasks,configuration
    from perfsage.vnext.native_execution import _request
    root=Path(__file__).resolve().parents[2];scratch=Path(scratch).resolve()
    verify_release(root)
    library=discover_native_library()
    assert library is not None
    verify_runtime(library,root)
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf8'))
    config.update(workers=1,backend='python',codrax={'enabled':False},llm={'enabled':False},history_runs=[])
    config['jank_detection']['mode']='frame_duration'
    config['thresholds']['frame_duration_ms']=33.3
    config['codrax'],agent_calls=synthetic_agent(scratch)
    raw=ACCEPTANCE_TRACE
    trace=scratch/'acceptance.ftrace';trace.write_bytes(raw)
    report=dict(schema='codrax-release-acceptance/2',status='running',source=str(root),python=sys.executable,
                native=str(library),implementation=native_unit.implementation_identity(),scenarios=[])
    def run(name,action):return run_check(report,scratch,name,action)
    report['workbench_build']=probe_service_scenarios(scratch/'s',config,raw,run,agent_calls)
    # Real claim/cancel/explicit resume, with the public run identity preserved.
    def cancel_resume():
        pending=tasks.submit_trace_task(scratch/'resume','resume',[str(trace)],configuration=config)
        tasks.cancel_task(scratch/'resume',pending['run_id'])
        assert tasks.execute_task(scratch/'resume',pending['run_id'])['status']=='cancelled'
        resumed=tasks.execute_task(scratch/'resume',pending['run_id'],resume=True)
        assert resumed['status']=='completed' and resumed['run_id']==pending['run_id']
        return dict(run_id=pending['run_id'])
    run('cancel_resume',cancel_resume)
    source=dict(source_id='probe-source',path=str(trace),side='target',format='text_ftrace',
        status='observed',sha256=hashlib.sha256(raw).hexdigest())
    manifest=dict(run_id='probe-unit',sources=[source],config=config,metrics=[],local_scopes=[])
    unit=_request(manifest,'probe-unit','probe-fingerprint',native_unit.implementation_identity())
    unit['input_assets']=[dict(source,cache_directory=str(scratch/'facts'))]
    def owned_empty():
        restored=probe_owned_tools(unit,scratch/'checkpoint',require_nonempty=False)
        assert restored['analysis']['findings']
    run('owned_empty',owned_empty)
    # Missing scheduler evidence creates an unresolved synthetic observation,
    # exercising actual tool admission/application rather than an empty plan.
    def owned_nonempty():probe_owned_tools(tool_request(config,scratch),scratch/'tool-checkpoint')
    run('owned_nonempty',owned_nonempty)
    run('large_window_inputs',lambda:probe_large_window_inputs(config,scratch))
    assert [row['name'] for row in report['scenarios']]==list(REQUIRED_SCENARIOS)
    report.update(status='passed',checks=['service_upload_prepare_execute_reduce_report',
        'cancel_explicit_resume_identity','owned_plan_apply','nonempty_owned_tools_transport_equivalence',
        'stream_checkpoint_digest_receipt','saved_analysis_read'])
    (scratch/'acceptance.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    return report


if __name__=='__main__':
    probe(sys.argv[1])
