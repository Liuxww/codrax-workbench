"""Entry selection tests; synthetic data checks routing, not analysis quality."""
import importlib.util
import json
import logging
import os
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SELECTED = '列表 浏览[1]'


@pytest.fixture
def entry():
    spec = importlib.util.spec_from_file_location('case_filter_entry', ROOT/'scripts/run_live_case_analysis.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Provider:
    def __init__(self):
        self.calls = []
        self.names = [SELECTED, SELECTED+'扩展', '其他用例']

    def list_applications(self):
        return [{'application_name': 'app-a'}, {'application_name': 'app-b'}]

    def list_operations(self):
        return {side: pd.DataFrame([
            dict(test_case_name=name, test_case_execution_id=execution,
                 operation_id=f'{name}-{execution}', operation_name='click', operation_index=1,
                 operation_start_time_us=0, operation_duration_s=1)
            for name in self.names for execution in ('1', '2')]) for side in ('target', 'baseline')}

    def _frames(self, method, args):
        self.calls.append((method, args))
        name = args['test_case_name']
        return pd.DataFrame([
            dict(trace_id=f'{args["side"]}-{execution}', frame_id='100',
                 application_name=app, test_case_name=name, test_case_execution_id=execution,
                 operation_id=f'{name}-{execution}', process_name=app, thread_id=10,
                 frame_start_time_us=1000, frame_duration_ms=120, running_time_ms=80,
                 is_display=True, oss_cause='未知')
            for execution, app in zip(args['test_case_execution_ids'], ('app-a', 'app-b'))])

    def load_jank_frames(self, **args):
        return self._frames('jank', args)

    def load_frames(self, **args):
        return self._frames('frames', args)

    def load_events(self, **args):
        self.calls.append(('events', args))
        return pd.DataFrame(columns=['test_case_name', 'test_case_execution_id', 'operation_id',
            'thread_name', 'thread_id', 'event_type', 'event_start_time_us'])


def capture_loading(entry, monkeypatch):
    loaded = []

    def analyze(name, *, session, mode, **kwargs):
        loaded.append(session.fork_catalogs().load_case(name, mode=mode))
        return dict(test_case_name=name, status='SKIPPED', reason='routing test'), []

    monkeypatch.setattr(entry, 'analyze_case', analyze)
    return loaded


def test_selection_precedes_frame_queries_and_keeps_baseline_executions(entry, tmp_path, monkeypatch, caplog):
    provider = Provider()
    loaded = capture_loading(entry, monkeypatch)
    monkeypatch.setattr(logging.getLogger('perfsage.pipeline'), 'propagate', True)
    caplog.set_level(logging.INFO, logger='perfsage.pipeline')
    result = entry.run(provider, tmp_path/'out', test_case_name=SELECTED, stage='first', case_workers=8)
    assert [item['test_case_name'] for item in result['results']] == [SELECTED]
    assert len(loaded) == 1
    assert set(loaded[0]) == {'target', 'baseline'}
    assert len(provider.calls) == 6
    for _, args in provider.calls:
        assert args['test_case_name'] == SELECTED
        assert args['test_case_execution_ids'] == ['1', '2']
    for side in ('target', 'baseline'):
        assert {row['application_name'] for row in loaded[0][side]['frames']} == {'app-a', 'app-b'}
    assert 'cases=1 case_workers=1' in caplog.text
    assert 'available_cases=3' in caplog.text
    assert 'completed=1 total=1' in caplog.text
    assert Path(result['report_path']).is_file()
    index = json.loads(Path(result['index_path']).with_suffix('.json').read_text(encoding='utf-8'))
    assert [item['test_case_name'] for item in index] == [SELECTED]


def test_omitted_selection_keeps_all_cases(entry, tmp_path, monkeypatch):
    provider = Provider()
    loaded = capture_loading(entry, monkeypatch)
    result = entry.run(provider, tmp_path, stage='first')
    assert [item['test_case_name'] for item in result['results']] == sorted(provider.names)
    assert len(loaded) == 3
    assert {args['test_case_name'] for _, args in provider.calls} == set(provider.names)


def test_unknown_name_never_falls_back_to_all_or_creates_report(entry, tmp_path):
    provider = Provider()
    output = tmp_path/'out'
    with pytest.raises(ValueError, match='no cases scheduled') as error:
        entry.run(provider, output, test_case_name='列表')
    assert "test_case_name='列表'" in str(error.value)
    assert SELECTED in str(error.value)
    assert provider.calls == []
    assert not output.exists()


@pytest.mark.parametrize('name', ['', '  ', [], 1])
def test_invalid_selection_rejected_before_provider_calls(entry, tmp_path, name):
    with pytest.raises(ValueError, match='test_case_name'):
        entry.run(object(), tmp_path, test_case_name=name)


@pytest.mark.parametrize('executor', ['thread', 'process'])
def test_cli_selection_runs_real_pipeline_in_both_executor_modes(tmp_path, executor):
    env = dict(os.environ, PYTHONPATH=str(ROOT/'src'))
    # The existing fixture's two-worker barrier is only for isolation tests.
    env.pop('PERFSAGE_TEST_PROCESS_LOG', None)
    result = subprocess.run([sys.executable, str(ROOT/'scripts/run_live_case_analysis.py'),
        '--module', 'process_case_provider', '--provider-root', str(ROOT/'tests/fixtures'),
        '--output', str(tmp_path/'out'), '--stage', 'first', '--test-case-name', 'case-b',
        '--case-executor', executor, '--case-workers', '2', '--workers', '2'],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
    assert result.returncode == 0, result.stderr + result.stdout
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload['status'] == 'PASS'
    assert [item['test_case_name'] for item in payload['results']] == ['case-b']
    assert payload['results'][0]['status'] == 'PASS'
    assert Path(payload['report_path']).is_file()
    assert 'cases=1 case_workers=1' in result.stderr
    assert 'available_cases=2' in result.stderr


def test_entry_rerun_with_same_version_date_reuses_raw_facts_instead_of_results(entry, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('reuse_case_provider', ROOT/'tests/fixtures/process_case_provider.py')
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    monkeypatch.delenv('PERFSAGE_TEST_PROCESS_LOG', raising=False)
    provider = fixture.create_provider()
    calls = []
    original = provider.extract_frame_facts_batch

    def extract(**request):
        calls.append(request)
        return original(**request)

    provider.extract_frame_facts_batch = extract
    config = {'target': {'test_version': 'v1', 'test_date': '2026-09-22'}}
    first = entry.run(provider, tmp_path, stage='first', test_case_name='case-b', trace_cache_config=config)
    assert first['status'] == 'PASS' and calls
    before = len(calls)
    second = entry.run(provider, tmp_path, stage='all', test_case_name='case-b', trace_cache_config=config)
    assert second['status'] == 'PASS'
    assert len(calls) == before
    assert first['report_path'] != second['report_path']
    assert Path(first['report_path']).is_file() and Path(second['report_path']).is_file()
    assert first['trace_cache'] == second['trace_cache']
