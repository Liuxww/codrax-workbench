"""Loadable libraries must satisfy the production transport before publication."""
from pathlib import Path
import ctypes
import sys
import pytest
import native_deployment as deployment
from source_deployment_fixture import native_candidate


class Function:
    def __init__(self,value=1):self.value=value
    def __call__(self):return self.value


class Library:
    def __init__(self,bad):self.bad=bad
    def __getattr__(self,name):
        if name==self.bad:
            if name.endswith('_abi'):return Function(2)
            raise AttributeError(name)
        return Function()


@pytest.mark.parametrize('bad',[
    'perfsage_interval_abi','perfsage_analysis_unit_abi','perfsage_analysis_unit_transport_abi',
    'perfsage_analysis_unit_stream_abi','perfsage_analysis_unit_stream64_abi',
    'perfsage_analysis_unit_tool_pipeline_abi',
    'perfsage_sys_text_export_abi','perfsage_ftrace_text_export_abi',
    'perfsage_sys_export_text','perfsage_ftrace_export_text',
    'perfsage_sys_text_export_error','perfsage_ftrace_text_export_error',
    'perfsage_native_outcome_checkpoint','perfsage_native_outcome_checkpoint64',
    'perfsage_execute_analysis_unit_consume_sources','perfsage_execute_analysis_unit_read_files',
    'perfsage_execute_analysis_unit_read_snapshots',
    'perfsage_snapshot_create','perfsage_snapshot_append','perfsage_snapshot_free',
    'perfsage_snapshot_storage_bytes',
    'perfsage_execute_analysis_unit_stream64','perfsage_reduce_analysis_units_stream64'])
def test_loadable_incompatible_candidate_keeps_old_library(tmp_path,monkeypatch,bad):
    target=tmp_path/'build/libperfsage_vnext.so'
    target.parent.mkdir();target.write_bytes(b'old')
    stage=tmp_path/'stage';stage.mkdir()
    monkeypatch.setattr(ctypes,'CDLL',lambda path:Library(bad))
    def runner(args,env):
        if 'perfsage.vnext.build_native' in args:native_candidate(tmp_path,args[-1],b'candidate')
        else:
            monkeypatch.setattr(sys,'argv',['-c',*map(str,args[3:])])
            exec(args[2],{})
    with pytest.raises(RuntimeError,match=bad):
        deployment.build_native(tmp_path,stage,Path(sys.executable),{},runner)
    assert target.read_bytes()==b'old'
    assert (stage/'libperfsage_vnext.so').read_bytes()==b'candidate'


def test_deployment_gate_accepts_actual_configured_native_library(tmp_path):
    import subprocess
    from perfsage.native_library import discover_native_library
    library=discover_native_library()
    assert library is not None
    repo=Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable,'-c',deployment.NATIVE_CHECK,str(library),str(repo)],cwd=tmp_path,check=True)


def test_release_requires_file_and_snapshot_window_inputs(tmp_path):
    from release_probe import REQUIRED_SCENARIOS,probe_large_window_inputs
    from perfsage.vnext.configuration import load_configuration
    assert 'large_window_inputs' in REQUIRED_SCENARIOS
    config=load_configuration()
    config['jank_detection']['mode']='frame_duration'
    evidence=probe_large_window_inputs(config,tmp_path)
    assert evidence['bytes']>8*1024*1024
    assert evidence['readers']==['BlockInput','Snapshot']
    assert evidence['frame_duration_ms']==90.0
