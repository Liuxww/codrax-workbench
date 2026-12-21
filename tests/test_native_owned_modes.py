"""Owned mode outcomes must reach the same verified writer as trace outcomes."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext import native_execution as execution
from perfsage.vnext.native_checkpoints import _load_outcome, _save_native_checkpoint
from test_native_parallel_1_sources_scopes import _config, _source, FACT_TRACE
from test_native_result_stream import without_probe_timings
from test_r13_startup_evidence import raw as startup_trace


def mode_request(tmp_path, kind):
    config=_config(startup=dict(application='com.example.app',stop_at_first_frame=True,synthetic=False))
    path=startup_trace(tmp_path/'startup.ftrace') if kind=='startup' else FACT_TRACE
    source=_source('owned-mode-source',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    rows=([dict(source_id=source['source_id'],kind=kind,start_ns=1040000000,
                end_ns=1080000000,row=1)] if kind=='fence-gap' else [])
    manifest=dict(run_id='owned-mode',config=config,sources=[source],metrics=[],local_scopes=[])
    request=execution._request(manifest,'owned-unit','owned-fingerprint',
                               native_unit.implementation_identity(),kind=kind,rows=rows)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return request


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_owned_mode_checkpoint_preserves_complete_business_result(tmp_path,kind):
    request=mode_request(tmp_path,kind)
    expected=native_unit.execute(deepcopy(request))
    with native_unit.execute_owned(deepcopy(request)) as owned:
        assert owned['receipt']['kind']==kind
        reference,_=_save_native_checkpoint(tmp_path/'saved',request,nullcontext,
                                            lambda:False,producer=owned.write_checkpoint)
    actual=_load_outcome(reference)
    # Checkpoints intentionally omit per-call diagnostic timing.
    actual.pop('diagnostics',None);expected.pop('diagnostics',None)
    assert without_probe_timings(actual)==without_probe_timings(expected)
    assert not list((tmp_path/'saved').glob('*.tmp'))


@pytest.mark.parametrize('kind',['fence-gap','startup'])
def test_production_mode_writer_and_resume_reuse_owned_outcome(tmp_path,monkeypatch,kind):
    request=mode_request(tmp_path,kind)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:(request['input_assets'],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a,**k:None)
    job=dict(batch=dict(sources=request['manifest']['sources']),request=request)
    callbacks=[]
    def completed(job,reference):callbacks.append(_load_outcome(reference))
    references=execution._execute_jobs(tmp_path,[job],request['manifest']['config'],2,
        nullcontext,lambda:False,resume=False,checkpoint_stream=True,on_checkpoint=completed)
    assert len(references)==len(callbacks)==1
    assert callbacks[0]['receipt']['kind']==kind
    def unexpected(*a,**k):pytest.fail('mode recovery must reuse its verified source assets')
    calls=[];execute=native_unit.execute_owned
    def continued(value,**options):
        calls.append(value)
        return execute(value,**options)
    if references[0]['reusable']:
        monkeypatch.setattr(native_unit,'execute_owned',unexpected)
    else:
        # This Fence fixture has a partial investigation. It must continue,
        # never be promoted to a complete cache hit by the transport repair.
        assert kind=='fence-gap' and callbacks[0]['analysis']['execution_status']=='partial'
        monkeypatch.setattr(native_unit,'execute_owned',continued)
    monkeypatch.setattr(execution,'prepare_sources',unexpected)
    replay=execution._execute_jobs(tmp_path,[job],request['manifest']['config'],2,
        nullcontext,lambda:False,resume=True,checkpoint_stream=True,on_checkpoint=completed)
    assert len(replay)==1 and len(callbacks)==2
    if references[0]['reusable']:
        assert replay==references and callbacks[0]==callbacks[1] and not calls
    else:
        assert len(calls)==1 and calls[0]['continuation']['previous']['assets']
        assert callbacks[1]['receipt']['source_identities']==callbacks[0]['receipt']['source_identities']


def test_owned_mode_keeps_kernel_kind_validation(tmp_path):
    request=mode_request(tmp_path,'trace');request['kind']='unsupported-mode'
    with pytest.raises(native_unit.NativeUnitRejected,match='unsupported native unit kind'):
        native_unit.execute_owned(request)


@pytest.mark.parametrize('mode',['fragment_inventory','startup_ranges'])
def test_owned_mode_keeps_planning_excluded(tmp_path,mode):
    request=mode_request(tmp_path,'startup' if mode=='startup_ranges' else 'trace')
    request['planning_mode']=mode
    with pytest.raises(native_unit.NativeUnitRejected,match='invalid owned analysis request'):
        native_unit.execute_owned(request)


@pytest.mark.parametrize('scenario',['fence_window','version_target','version_comparison'])
def test_deployment_service_scenario_uses_real_owned_kernel(tmp_path_factory,scenario):
    import json
    from pathlib import Path
    from perfsage.vnext import configuration
    from release_probe import ACCEPTANCE_TRACE
    from release_probe_service import probe_service_scenarios, synthetic_agent
    # Leave room for the version report's content-addressed frame files on Windows.
    tmp_path=tmp_path_factory.mktemp('svc')
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf8'))
    config.update(workers=1,backend='python',llm={'enabled':False},history_runs=[])
    config['jank_detection']['mode']='frame_duration'
    config['thresholds']['frame_duration_ms']=33.3
    config['codrax'],calls=synthetic_agent(tmp_path)
    completed=[]
    def selected(name,action):
        if name==scenario:completed.append(action())
    # Reuse the deployment's actual upload/task/checkpoint/reduce/report and
    # loopback model path. This is a focused scenario, not a sealed release.
    probe_service_scenarios(tmp_path/'s',config,ACCEPTANCE_TRACE,selected,calls)
    assert len(completed)==1
