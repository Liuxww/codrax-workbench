"""Deferred source identity and auxiliary snapshots remain immutable."""
import pytest
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.source_lifecycle import validate_plan
from perfsage.vnext import window_tasks as tasks


def plan(tmp_path):
    row=dict(source_id='one',side='target',path=str(tmp_path/'absent.ftrace'),
             acquisition_ref='frozen-object',size_bytes=10,sha256='a'*64)
    row['plan_identity']=stable_id('source-plan',row)
    return [row]


@pytest.mark.parametrize('field,value',[('path','changed.ftrace'),('side','baseline'),('size_bytes',11),('acquisition_ref','other')])
def test_plan_mutation_is_rejected(tmp_path,field,value):
    sources=plan(tmp_path);sources[0][field]=value
    with pytest.raises(ValueError,match='identity changed'):validate_plan(sources)


def test_plan_submission_needs_no_raw_and_keeps_idempotency(tmp_path):
    sources=plan(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_source_plan(workspace,'request',sources,configuration={})
    assert tasks.submit_source_plan(workspace,'request',sources,configuration={})['run_id']==task['run_id']
    with pytest.raises(ValueError,match='idempotency conflict'):
        tasks.submit_source_plan(workspace,'request',sources,configuration={'workers':3})


def test_single_io_map_is_frozen_even_without_list_form(tmp_path):
    io_map=tmp_path/'io.json';io_map.write_text('{}')
    sources=plan(tmp_path)
    task=tasks.submit_source_plan(tmp_path/'tasks','request',sources,
        configuration={'source_contexts':{sources[0]['path']:{'io_map_file':str(io_map)}}})
    io_map.write_text('{"changed":true}')
    with pytest.raises(ValueError,match='input content changed'):
        tasks.execute_window_task(tmp_path/'tasks',task['run_id'])


def test_optional_metrics_are_frozen_with_plan(tmp_path):
    metrics=tmp_path/'metrics.json';metrics.write_text('[]')
    task=tasks.submit_source_plan(tmp_path/'tasks','request',plan(tmp_path),configuration={},metrics=metrics)
    metrics.write_text('[{"changed":true}]')
    with pytest.raises(ValueError,match='input content changed'):
        tasks.execute_window_task(tmp_path/'tasks',task['run_id'])


def test_mixed_local_source_keeps_immutable_identity_and_side(tmp_path):
    from perfsage.source_identity import immutable_identity,fingerprint
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    trace=tmp_path/'sample.ftrace';trace.write_text('synthetic')
    identity=immutable_identity(trace,['asset','revision'],fingerprint(trace.stat()))
    owner=VersionSourceLifecycle.__new__(VersionSourceLifecycle)
    owner.request={'configuration':{}}
    row=owner._scan(trace,'baseline',identity,'text_ftrace')
    assert row['sha256']==identity['key'] and row['file_identity']==identity and row['side']=='baseline'
