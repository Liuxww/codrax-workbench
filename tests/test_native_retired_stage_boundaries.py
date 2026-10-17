"""Public tasks must not enter any retired Python solver or parser stage."""
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import engine, tasks, window_analysis, startup_windows
from test_workbench_execution import explicit_configuration, synthetic_trace


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
def test_complete_task_and_resume_use_native_units_without_python_stages(tmp_path, monkeypatch, kind):
    def forbidden(*args, **kwargs):
        pytest.fail('retired Python analysis stage was invoked')
    for module, names in (
        (engine, ('_parse_source', '_parse_run_sources', '_prepare_run_facts',
                  '_calculate_run_roots', '_investigate_run_evidence',
                  '_validate_population_findings', '_rebuild_continuation_aggregates')),
        (window_analysis, ('_load_window_trace', '_select_window_scope',
                           '_analyze_window_candidates', '_rank_window_candidates')),
        (startup_windows, ('_prepare_source', '_discover_in_window', '_locate_window')),
    ):
        for name in names:
            monkeypatch.setattr(module, name, forbidden, raising=False)
    calls=[]
    for name in ('execute', 'reduce'):
        original=getattr(native_unit, name)
        def invoke(request, _name=name, _original=original, **options):
            calls.append(_name)
            return _original(request, **options)
        monkeypatch.setattr(native_unit, name, invoke)
    trace=tmp_path/'input.ftrace'
    trace.write_bytes(synthetic_trace(kind))
    config=explicit_configuration()
    workspace=tmp_path/'tasks'
    if kind=='trace':
        task=tasks.submit_trace_task(workspace, 'native-stage-retirement', [str(trace)], configuration=config)
    else:
        rows=[dict(row=1, trace=str(trace), application_name='com.example.app',
                   start_ms=1000, end_ms=1500 if kind=='startup' else 1185)]
        task=tasks.submit_window_task(workspace, 'native-stage-retirement', rows,
                                      kind=kind, configuration=config)
    result=tasks.execute_task(workspace, task['run_id'])
    assert result['status']==('partial' if kind=='startup' else 'completed')
    assert 'execute' in calls and 'reduce' in calls
    assert Path(result['artifacts']['report.html']).is_file()
    key='analysis.json' if kind=='trace' else 'result.json'
    payload=json.loads(Path(result['artifacts'][key]).read_text(encoding='utf-8'))
    if kind=='trace':
        assert payload['metrics'] and payload['findings']
        assert payload['analysis_execution_contract']=='native-complete-unit/1'
    elif kind=='startup':
        assert len(payload['startups'])==1
        assert payload['startups'][0]['start_us']==1000000
        assert payload['startups'][0]['complete_us']==1500000
        assert payload['startups'][0]['first_frame_endpoint']['presentation_claim'] is False
    else:
        assert len(payload['windows'])==1
        assert payload['windows'][0]['frame_count']>0
    monkeypatch.setattr(native_unit, 'execute', forbidden)
    resumed=tasks.execute_task(workspace, task['run_id'], resume=True)
    assert resumed['run_id']==task['run_id'] and resumed['status']==result['status']


def test_provider_only_solver_is_rejected_without_publication(tmp_path):
    from perfsage.startup_pipeline import run_startup_analysis
    output=tmp_path/'old-provider'
    with pytest.raises(ValueError, match='provider-only Python startup analysis is retired'):
        run_startup_analysis(object(), output)
    assert not output.exists()
