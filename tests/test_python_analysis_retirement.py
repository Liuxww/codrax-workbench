"""Retirement guards exercise the production ABI, never a Python fallback."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from perfsage import native_unit
from perfsage.vnext import engine


RETIRED=(
    '_analyze_run_oracle_context','_prepare_case_execution','_close_case_execution',
    '_analyze_case_batches','_publish_case_receipts_oracle','_plan_deep_investigation',
    '_extract_run_evidence','_assemble_run_analysis','_validate_run_findings',
    '_persist_continuation','_continue_investigation_oracle',
    '_parse_run_sources','_parse_problem_sources','_parse_pipelined_sources',
    '_parse_source_batch','_parse_staged_source_batch','_resolve_run_metric_authority',
    '_prepare_source_fact_inventory','_plan_run_fragments','_plan_shallow_query_jobs',
    '_coalesce_compact_query_jobs','_query_run_shallow_facts','_attach_baseline_frame_references',
    '_prepare_run_facts','_query_deep_source','_expand_deep_investigation',
    '_calculate_run_roots','_investigate_run_evidence','_validate_population_findings',
    '_group_validated_findings','_assess_run_status','_project_run_coverage',
    '_select_continuation_candidates','_resume_investigation_frontiers',
    '_apply_investigation_decisions','_recompute_continuation_findings',
    '_rebuild_continuation_aggregates',
)


@pytest.mark.parametrize('name',RETIRED)
def test_retired_python_controller_is_not_shipped_as_a_callable(name):
    assert not hasattr(engine,name)


@pytest.mark.parametrize('module,name',[
    ('perfsage.startup_auto','_run_startup_traces_oracle'),
    ('perfsage.vnext.startup_windows','_run_startup_rows_oracle'),
    ('perfsage.vnext.window_analysis','_run_window_rows_oracle'),
])
def test_retired_mode_controller_is_not_shipped_as_a_callable(module,name):
    from importlib import import_module
    assert not hasattr(import_module(module),name)


def test_native_failure_is_durable_without_falling_back_to_python(tmp_path,monkeypatch):
    from test_run_pipeline import make_run
    run=make_run(tmp_path)
    def fail(*args,**kwargs):raise native_unit.NativeUnitRejected('retirement-rejected')
    monkeypatch.setattr(native_unit,'execute',fail)
    with pytest.raises(native_unit.NativeUnitRejected,match='retirement-rejected'):
        engine.analyze_run(run,workers=1)
    assert not (run/'analysis.json').exists()
    assert any(row['stage']=='analyze' and row['status']=='failed' and 'retirement-rejected' in row['error']
               for row in engine.run_status(run)['stages'])


def test_benchmark_runs_only_native_and_does_not_claim_unmeasured_equivalence(tmp_path):
    from perfsage.interval_ops import native_library
    from test_native_frame_matching_parity import _trace
    trace=tmp_path/'target.ftrace'
    _trace(trace,[(41,1.,.08,['BusinessPaint'])])
    root=Path(__file__).resolve().parents[1]
    output=tmp_path/'benchmark'
    from test_native_parallel_1_sources_scopes import _config
    config=tmp_path/'config.json';config.write_text(json.dumps(_config('frame_duration')),encoding='utf-8')
    command=[sys.executable,str(root/'scripts/verify_native_unit_production.py'),str(trace),
             '--library',str(native_library()._name),'--output',str(output),'--workers','1','--config',str(config)]
    result=subprocess.run(command,cwd=root,env=dict(os.environ),capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr+(output/'native/console.log').read_text(encoding='utf-8')
    audit=json.loads((output/'audit.json').read_text(encoding='utf-8'))
    assert audit['equivalent'] is None
    assert [row['mode'] for row in audit['runs']]==['native']
    calls=audit['runs'][0]['calls']
    assert any(row['operation']=='execute' for row in calls)
    assert any(row['operation']=='reduce' for row in calls)
    saved=json.loads(Path(audit['runs'][0]['result']).read_text(encoding='utf-8'))
    assert saved['analysis_execution_contract']=='native-complete-unit/1'
    assert any(row.get('count',0)>0 for row in saved['findings'])
