"""Declared display metadata survives intake without becoming an identity key."""
import copy
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.run_admission import create_run
from perfsage.vnext.run_identity import _analysis_fingerprint
from test_workbench_app import service


DISPLAY=dict(display_execution_id='real-execution-17',execution_label='capture / execution 17',
    execution_display_name='Original capture 17',execution_display_kind='declared')


@pytest.mark.parametrize('provided',[False,True])
def test_run_admission_freezes_only_provided_display_metadata_and_keeps_source_identity(tmp_path,provided):
    trace=tmp_path/'case_internal-key'/'hitrace'/'input.ftrace';trace.parent.mkdir(parents=True)
    trace.write_text('app-10 (10) [000] .... 1.000000000: print: B|10|Choreographer#doFrame 17\n'
        'app-10 (10) [000] .... 1.060000000: print: E\n','utf8')
    configuration=load_configuration()
    configuration['source_contexts']={str(trace.resolve()):dict(DISPLAY) if provided else {}}
    run=create_run([str(trace)],tmp_path/'workspace',workers=1,analysis_config=configuration)
    manifest=json.loads((run/'import.json').read_text('utf8'));source=manifest['sources'][0]
    for key,value in DISPLAY.items():
        assert source.get(key)==(value if provided else None)
    before=_analysis_fingerprint(manifest,manifest['config']['backend'])
    without_display=copy.deepcopy(manifest)
    for key in DISPLAY:without_display['sources'][0].pop(key,None)
    assert _analysis_fingerprint(without_display,manifest['config']['backend'])==before
    assert source['test_case_execution_id']=='internal-key'


@pytest.mark.parametrize('planned',[False,True])
def test_worker_keeps_registered_prepared_context_display_fields(service,tmp_path,monkeypatch,planned):
    from perfsage.workbench import worker
    from test_workbench_artifacts import registered
    store,_=registered(service)
    with store.db() as db:job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
    job['engine_request_id']='request'
    path=tmp_path/'input.ftrace';path.write_text('registered input','utf8')
    entry=dict(kind='trace',side='target',path=str(path),name=path.name,asset_id='a',prepared_context=dict(DISPLAY))
    monkeypatch.setattr(worker,'frozen_inputs',lambda *a,**k:[] if planned else [entry])
    monkeypatch.setattr('perfsage.workbench.trace_links.save_download_links',lambda *a,**k:None)
    monkeypatch.setattr('perfsage.workbench.prepared_metadata.for_analysis',lambda *a,**k:None)
    received=[]
    def submit(*a,**k):received.append(k['configuration']);return dict(run_id='saved')
    monkeypatch.setattr(worker.tasks,'submit_trace_task',submit)
    monkeypatch.setattr(worker.tasks,'submit_source_plan',submit)
    request=dict(kind='trace',dataset_ids=[],configuration=load_configuration(),analysis_intensity='low')
    sources=[dict(source_id='source-a',path=str(path),side='target',**DISPLAY)] if planned else None
    worker.submit_analysis(store,job,request,planned_sources=sources)
    assert all(received[0]['source_contexts'][str(path)][key]==value for key,value in DISPLAY.items())


def test_native_production_abi_accepts_display_fields_without_changing_business_source_key(tmp_path):
    from test_native_parallel_1_sources_scopes import _config,_source
    from perfsage.vnext.native_execution import _request
    trace=tmp_path/'input.ftrace'
    trace.write_text('app-10 (10) [000] .... 0.900000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120\n'
        'app-10 (10) [000] .... 1.000000000: print: B|10|Choreographer#doFrame 17\n'
        'app-10 (10) [000] .... 1.060000000: print: E\n','utf8')
    source=_source('source-a',trace,**DISPLAY)
    manifest=dict(run_id='display-abi',config=_config(),sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'display-abi','fixed',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    result=native_unit.execute(request)
    assert result['analysis']['sources'][0]['source_id']=='source-a'
    assert result['analysis']['sources'][0]['side']=='target'


def test_native_request_omits_only_source_display_fields_and_keeps_python_manifest_for_reports():
    from perfsage.runtime_storage import analysis_manifest
    from perfsage.vnext.native_checkpoints import _request_identity
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.summary_framewise import _execution_display_label
    source=dict(source_id='source-a',sha256='a'*64,side='target',path='/saved/input.ftrace',
        test_case_execution_id='internal-key',unknown_extension=dict(retained=True))
    original=dict(run_id='run',config=dict(frozen='unchanged'),sources=[source],other_metadata=dict(retained=True))
    displayed=copy.deepcopy(original);displayed['sources'][0].update(DISPLAY)
    before=copy.deepcopy(displayed)
    clean=_request(original,'unit','fingerprint',dict(abi=1))
    projected=_request(displayed,'unit','fingerprint',dict(abi=1))
    assert projected['manifest']==clean['manifest']==original
    assert _request_identity(projected)==_request_identity(clean)
    assert displayed==before
    assert _execution_display_label(displayed['sources'][0])=='real-execution-17'
    assert analysis_manifest(original)==original
