import importlib.util
from pathlib import Path


def timing_module():
    path = Path(__file__).resolve().parents[1] / 'scripts/summarize_comparison_timing.py'
    spec = importlib.util.spec_from_file_location('comparison_timing', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_scheduling_summary_separates_inventory_and_final_and_keeps_partial_window():
    module=timing_module()
    lines=[
        'stage=analysis_progress status=started run_id=r execution_pass=fragment_inventory total_traces=4',
        'stage=analysis_progress status=completed run_id=r execution_pass=fragment_inventory',
        'stage=analysis_progress status=started run_id=r execution_pass=native_unit total_traces=4',
        'stage=case_admission status=started run_id=r capacity=8 parallel=True jobs=1 main_ceiling=4 unassigned_sources=4',
        'stage=case_admission_wait status=ended run_id=r reason=memory_headroom elapsed_s=1.25',
        'stage=unit_phase status=running run_id=r phase=native_execute workers=3',
        'stage=execution_window run_id=r allocated_workers=6 wall_s=4 cpu_s=6 peak_granted=3 '
        'granted_slot_s=8 wait_slot_s=2 max_wait_s=1 tail_s=2 tail_slot_s=6 tail_cpu_s=5',
        'stage=analysis_progress status=completed run_id=r execution_pass=native_unit',
        'stage=analysis_progress status=started run_id=r execution_pass=native_unit total_traces=3',
    ]
    runs=module.summarize(lines)['scheduling']
    assert module.summarize(iter(lines),scheduling_only=True)==runs
    inventory,final,partial=runs
    assert inventory['execution_pass']=='fragment_inventory' and 'mean_granted' not in inventory
    assert final['before_tail_mean_granted']==1 and final['tail_mean_granted']==3
    assert final['before_tail_mean_cpu_cores']==.5 and final['tail_mean_cpu_cores']==2.5
    assert final['mean_cpu_cores']==1.5 and final['mean_granted']==2
    assert final['capacity']==8 and final['allocated_workers']==6 and final['main_ceiling']==4
    assert final['admission_wait_seconds']=={'memory_headroom':1.25}
    assert final['native_grants']=={'3':1} and final['unassigned_sources']==4
    assert partial['status']=='incomplete' and not partial['native_grants']


def test_overlapping_work_is_not_reported_as_wall_time():
    module = timing_module()
    result = module.summarize([
        '[native_phase] unit="a" phase=plan_comparisons status=completed elapsed_ms=2000\n',
        '[native_phase] unit="b" phase=plan_comparisons status=failed elapsed_ms=3000\n',
        'stage=unit_phase phase=native_execute status=running workers=4\n',
        'stage=unit_phase phase=native_execute status=completed elapsed_s=4 workers=4\n',
        'stage=execution_window wall_s=4 allocated_workers=8\n',
        'stage=native_reduce status=phase_completed phase=receipt_validation phase_elapsed_s=2\n',
        'stage=case_admission_wait status=ended reason=memory_headroom elapsed_s=1.5\n'])
    assert result['execution_windows_seconds'] == [4.]
    assert result['phases']['native.plan_comparisons'] == dict(
        calls=2, failed=1, work_seconds=5., max_call_seconds=3.)
    assert result['phases']['unit.native_execute']['calls'] == 1
    assert result['phases']['reduce.receipt_validation']['work_seconds'] == 2.
    assert result['admission_wait_seconds'] == {'memory_headroom': 1.5}
    assert result['native_phase_logs_present']
    assert not module.summarize([])['native_phase_logs_present']


def test_publication_and_summary_timings_are_separate_and_legacy_hits_have_no_assumed_latency():
    result=timing_module().summarize([
        'stage=analysis_persistence terminal=False bytes=100 device=12 findings=2 read_s=1 encode_write_s=3 total_s=4',
        'stage=analysis_persistence terminal=True bytes=120 findings=2 total_s=5',
        'stage=result_encoding evidence_pack_s=1 payload_write_s=0.5 pool_records=10',
        'stage=analysis_render terminal=True elapsed_s=1',
        'stage=artifact_publication terminal=True copy_s=2 index_s=3 total_s=6',
        'stage=result_writer device=12 unit=None wait_s=1 write_s=7',
        'stage=result_writer device=12 unit=a wait_s=2 write_s=4',
        '[native_summary_shared_store_build] source=A wall_ms=2000 thread_cpu_ms=900',
        '[native_summary_shared_store_build] source=A wall_ms=1000 thread_cpu_ms=-1',
        '[native_summary_preanalysis_facts] source=B wall_ms=250',
        '[native_summary_fact_cache] status=resident source=A bytes=34 total_bytes=48',
        '[native_summary_fact_cache] status=saved source=A bytes=21 wall_ms=500',
        '[native_summary_fact_cache] status=hit source=A',
        '[native_summary_fact_cache] status=hit source=A storage=disk wall_ms=20',
        'stage=summary_native_query source=A permit_wait_s=0.2 execute_s=3.6'])
    assert result['publication']['analysis_persistence.intermediate']['bytes']==100
    assert result['publication']['analysis_persistence.terminal']['total_s']==5
    assert result['publication']['artifact_publication.terminal']['index_s']==3
    assert result['publication']['analysis_persistence.intermediate']['bytes_by_device']=={'12':100}
    assert result['writers_by_device']['12.unscoped']['write_s']==7
    assert result['writers_by_device']['12.unit']['wait_s']==2
    assert result['shared_store_sources']==dict(distinct=1,repeated=1,additional_builds=1)
    summary=result['summary']
    assert summary['shared_store_build']==dict(calls=2,work_seconds=3,thread_cpu_seconds=.9)
    assert summary['cache_hit_unspecified']==dict(calls=1)
    assert summary['cache_hit_disk']['work_seconds']==.02
    assert summary['cache_resident']['peak_resident_bytes']==48
    assert summary['cache_saved']['bytes']==21
    assert summary['summary_native_query']['permit_wait_s']==.2
