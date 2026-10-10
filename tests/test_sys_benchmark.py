"""A successful tool exit is not a verified decoding/comparison result."""
import importlib.util
from pathlib import Path
import sqlite3
import json

spec=importlib.util.spec_from_file_location('sys_benchmark',Path(__file__).parents[1]/'scripts/benchmark_sys_decoders.py')
benchmark=importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_official_database_requires_decoded_rows(tmp_path):
    output=tmp_path/'official.db'
    assert not benchmark.inspect_official(output)['database_valid']
    with sqlite3.connect(output) as connection:
        connection.execute('create table sched_slice(id integer)')
    assert benchmark.inspect_official(output)['decoded_records'] is False
    with sqlite3.connect(output) as connection:
        connection.execute('insert into sched_slice values (1)')
    assert benchmark.inspect_official(output)['table_rows']=={'sched_slice':1}
    assert benchmark.inspect_official(output)['decoded_records'] is True


def test_equivalence_requires_success_and_identical_facts():
    python=dict(source='sample.sys',mode='facts',backend='python',exit_code=0,events=10,facts_sha256='abc')
    cpp=dict(python,backend='cpp')
    assert benchmark.equivalence([python,cpp])[-1]['status']=='matched'
    cpp['facts_sha256']='different'
    assert benchmark.equivalence([python,cpp])[-1]['status']=='mismatch'
    cpp['exit_code']=1
    assert benchmark.equivalence([python,cpp])[-1]['status']=='not_verified'


def test_audit_preserves_failed_trials_without_counting_them(tmp_path):
    passed=dict(source='sample.sys',mode='facts',backend='python',exit_code=0,events=10,facts_sha256='abc')
    failed=dict(passed,backend='cpp',exit_code=1)
    path=tmp_path/'comparison.json'
    path.write_text(json.dumps(dict(samples=[passed,failed])),encoding='utf-8')
    benchmark.audit_existing(path)
    result=json.loads((tmp_path/'validated-comparison.json').read_text(encoding='utf-8'))
    assert result['samples']==[passed]
    assert result['failed_trials']==[failed]
    assert result['equivalence'][-1]['status']=='not_verified'
