"""Independent workload invariants, plus a small real controlled-process run."""
import importlib.util
from pathlib import Path
import json
import pytest


def benchmark_module():
    path=Path(__file__).resolve().parents[1]/'scripts'/'workbench_benchmark.py'
    spec=importlib.util.spec_from_file_location('workbench_benchmark',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def test_generated_traces_differ_in_content_and_real_frame_scale():
    module=benchmark_module()
    small=module.synthetic_trace(3,0);different=module.synthetic_trace(3,1);large=module.synthetic_trace(7,0)
    assert small!=different and len(large)>len(small)
    assert small.count(b'Choreographer#doFrame')==3
    assert large.count(b'Choreographer#doFrame')==7
    assert b'measure_variant_0' in small and b'measure_variant_1' in different


def test_threshold_registration_precedes_fixture_and_preserves_existing_store(tmp_path):
    module=benchmark_module();workspace=tmp_path/'workspace';workspace.mkdir()
    (workspace/'service.sqlite').write_bytes(b'do not overwrite')
    with pytest.raises(ValueError,match='new workspace'):
        module.run_benchmark(workspace,tmp_path/'result.json',directory_files=1,sizes=(1,))
    assert (workspace/'service.sqlite').read_bytes()==b'do not overwrite'
    assert not (tmp_path/'result.json').exists()


def test_small_real_http_and_scheduler_benchmark(tmp_path):
    pytest.importorskip('fastapi');pytest.importorskip('psutil')
    module=benchmark_module()
    # Keep cache lease paths short on Windows even with pytest's node names.
    root=tmp_path.parent/'b'
    result=module.run_benchmark(root,root.parent/'benchmark.json',directory_files=3,sizes=(2,),trace_files=2,
                                timeout_seconds=90,source=True)
    assert result['status']=='passed',[name for name,passed in result.get('checks',{}).items() if not passed]
    assert result['checks']['directory_count'] and result['checks']['directory_deferred']
    analyses=[item for item in result['measurements'] if item['kind']=='trace_analysis']
    reuses=[item for item in result['measurements'] if item['kind']=='result_reuse']
    assert len(analyses)==len(reuses)==1 and all(item['observed_metrics']==4 for item in analyses+reuses)
    assert reuses[0]['cache']=='repeat' and reuses[0]['cache_hits']==0
    assert reuses[0]['frames_per_second'] is None and reuses[0]['bytes_per_second'] is None
    assert reuses[0]['resources']=={} and reuses[0]['process_peaks']==[]
    assert result['checks']['repeated_result_reuse']
    assert result['checks']['results_only']
    assert all(not item['retained_work'] and item['retention']['status']=='completed' for item in analyses+reuses)
    assert all(item['resources']['peak_rss_bytes']>0 for item in analyses)
    assert all(item['process_peaks'] for item in analyses)
    import os
    if os.name=='nt':
        assert all(row['os_peak_working_set_bytes']>=row['sampled_peak_rss_bytes']>0
                   for item in analyses for row in item['process_peaks'])
    assert result['foreground_sample_count']>0
    saved=json.loads((root.parent/'benchmark.json').read_text(encoding='utf-8'))
    assert saved['thresholds']['all_selected_traces_must_complete']
    assert 'password' not in json.dumps(saved).lower()
    import sqlite3
    with sqlite3.connect(root/'service.sqlite') as db:
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE status!='completed' OR cancel_requested!=0").fetchone()[0]==0
