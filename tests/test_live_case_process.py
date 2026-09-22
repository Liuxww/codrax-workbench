import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_spawn_case_workers_use_independent_providers_and_publish_report(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT/'src'), PERFSAGE_TEST_PROCESS_LOG=str(tmp_path/'owners'))
    result = subprocess.run([sys.executable, str(ROOT/'scripts/run_live_case_analysis.py'),
        '--module', 'process_case_provider', '--provider-root', str(ROOT/'tests/fixtures'),
        '--output', str(tmp_path/'out'), '--stage', 'first',
        '--case-executor', 'process', '--case-workers', '2', '--workers', '2'],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
    assert result.returncode == 0, result.stderr + result.stdout
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload['status'] == 'PASS'
    assert [item['test_case_name'] for item in payload['results']] == ['case-a', 'case-b']
    assert all(item['status'] == 'PASS' and item['timings']['total_seconds'] >= 0 for item in payload['results'])
    pids = {(tmp_path/'owners'/name).read_text() for name in ('case-a.txt','case-b.txt')}
    assert len(pids) == 2
    assert str(os.getpid()) not in pids
    assert Path(payload['report_path']).is_file()
    assert 'executor=process' in result.stderr
    assert 'global_evidence_workers=2' in result.stderr


def test_process_mode_requires_recreatable_provider_factory(tmp_path):
    spec = importlib.util.spec_from_file_location('process_entry_test', ROOT/'scripts/run_live_case_analysis.py')
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    with pytest.raises(ValueError, match='provider_module'):
        entry.run(object(), tmp_path, case_executor='process')


def test_submission_failure_still_collects_previous_results_and_publishes(tmp_path, monkeypatch):
    from concurrent.futures import Future
    import pandas as pd
    spec = importlib.util.spec_from_file_location('submit_failure_entry', ROOT/'scripts/run_live_case_analysis.py')
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    class Provider:
        def list_applications(self):
            return [{'application_name':'sample'}]
        def list_operations(self):
            return {'target':pd.DataFrame([dict(test_case_name=name,test_case_execution_id=1,
                operation_id=name,operation_name='click',operation_index=1,
                operation_start_time_us=0,operation_duration_s=1) for name in ('a','b','c')])}
    class FailingPool:
        def __init__(self, **kwargs):
            self.calls=0
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def submit(self, function, name):
            self.calls+=1
            if self.calls>1:
                raise RuntimeError('worker pool unavailable')
            future=Future()
            future.set_result((dict(test_case_name=name,status='SKIPPED',reason='目标无丢帧'),[]))
            return future
    monkeypatch.setattr(entry,'ThreadPoolExecutor',FailingPool)
    result=entry.run(Provider(),tmp_path,stage='first')
    assert result['status']=='FAIL'
    assert [item['status'] for item in result['results']]==['SKIPPED','FAIL','FAIL']
    assert Path(result['report_path']).is_file()
