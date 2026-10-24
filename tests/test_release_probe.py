"""Candidate probe checks real owned native tools without external model calls."""
import pytest

from release_probe import probe_owned_tools,tool_request


def test_probe_imports_current_workbench_before_release_verification(tmp_path,monkeypatch):
    import release_runtime
    from release_probe import probe

    class ReachedReleaseVerification(Exception):
        pass

    def verify_release(root):
        raise ReachedReleaseVerification

    monkeypatch.setattr(release_runtime,'verify_release',verify_release)
    with pytest.raises(ReachedReleaseVerification):
        probe(tmp_path)


def test_probe_runs_service_cancel_resume_and_owned_native_checks(tmp_path,monkeypatch):
    import native_deployment
    import release_runtime
    from release_probe import probe

    # Source-tree execution has no sealed Linux release. Only its packaging
    # gates are replaced; all service, task and native operations remain real.
    monkeypatch.setattr(release_runtime,'verify_release',lambda root:None)
    monkeypatch.setattr(native_deployment,'verify_runtime',lambda library,root:None)
    report=probe(tmp_path)
    assert report['status']=='passed'
    assert 'cancel_explicit_resume_identity' in report['checks']
    assert (tmp_path/'acceptance.json').is_file()


def test_nonempty_owned_probe_matches_json_transport_and_keeps_primary_conclusion(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    config=load_configuration();config['jank_detection']['mode']='frame_duration'
    request=tool_request(config,tmp_path)
    original=native_unit.execute(request)
    restored=probe_owned_tools(request,tmp_path/'checkpoint')
    assert restored['analysis']['findings']
    assert restored['analysis']['impact_attribution']==original['analysis']['impact_attribution']


def test_owned_probe_rejects_empty_tool_plan(tmp_path):
    from test_native_result_stream import execution_request
    with pytest.raises(ValueError,match='nonempty synthetic codrax'):
        probe_owned_tools(execution_request(tmp_path),tmp_path/'checkpoint')
    assert not (tmp_path/'checkpoint').exists()


def test_empty_owned_probe_reads_records_in_io_plan_envelope(tmp_path):
    from test_native_result_stream import execution_request
    restored=probe_owned_tools(execution_request(tmp_path),tmp_path/'checkpoint',require_nonempty=False)
    assert restored['analysis']['findings']


@pytest.mark.parametrize('fault',[None,'numeric_type','unknown_field','primary','impact','io_tasks','owned_plan'])
def test_probe_orchestration_rejects_differences_without_relaxing_comparison(tmp_path,monkeypatch,fault):
    from copy import deepcopy
    from perfsage import native_unit
    from perfsage.vnext import native_checkpoints
    original={'analysis':{'findings':[{'primary_conclusion':{'cause':'saved'}}],
        'impact_attribution':{'duration':10},'count':1}}
    expected=deepcopy(original)
    if fault=='primary':expected['analysis']['findings'][0]['primary_conclusion']['cause']='changed'
    if fault=='impact':expected['analysis']['impact_attribution']['duration']=11
    restored=deepcopy(expected)
    if fault=='numeric_type':restored['analysis']['count']=1.0
    if fault=='unknown_field':restored['analysis']['new_field']=True
    planned={'plan':{'plan_identity':'p','codrax':[{'id':'o'}],
        'io':{'records':[{'id':'io'}] if fault=='io_tasks' else []}},'state':{}}
    monkeypatch.setattr(native_unit,'execute',lambda _:deepcopy(original))
    def tools(request):return deepcopy(planned if request['action']=='plan' else expected)
    monkeypatch.setattr(native_unit,'tools',tools)
    class Owned:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def plan_tools(self,*args):return {} if fault=='owned_plan' else deepcopy(planned)
        def apply_tools(self,*args):return self
        def write_checkpoint(self,*args,**kwargs):raise AssertionError('mock checkpoint writer must not be called')
    monkeypatch.setattr(native_unit,'execute_owned',lambda _:Owned())
    monkeypatch.setattr(native_checkpoints,'_save_native_checkpoint',lambda *a,**k:({}, {'streamed_bytes':1}))
    monkeypatch.setattr(native_checkpoints,'_load_outcome',lambda _:deepcopy(restored))
    if fault is None:assert probe_owned_tools({},tmp_path)==original
    else:
        with pytest.raises((ValueError,AssertionError)):probe_owned_tools({},tmp_path)
