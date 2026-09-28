from pathlib import Path
import importlib.util

_SCRIPT=Path(__file__).resolve().parents[1]/'scripts'/'verify_donghu_root_cause_corpus.py'
_SPEC=importlib.util.spec_from_file_location('verify_donghu_root_cause_corpus',_SCRIPT)
_MODULE=importlib.util.module_from_spec(_SPEC);_SPEC.loader.exec_module(_MODULE)
verify=_MODULE.verify


def test_donghu_derived_corpus_reaches_every_expected_root_cause_branch():
    manifest=Path(__file__).parent/'fixtures'/'donghu_root_cause_branches'/'manifest.json'
    results=verify(manifest);by_name={row['name']:row for row in results}
    assert len(results)==14 and all(row['ok'] for row in results)
    assert by_name['sleep_indirect_exclusive']['actual_nested']=='function_load'
    assert 'StorageWorker' in by_name['sleep_indirect_exclusive']['title']
    assert by_name['sleep_multi_aggregate']['sleep_segment_count']==3
    assert by_name['sleep_multi_aggregate']['actual_nested']=='function_load'
    assert by_name['sleep_short_ignored']['sleep_segment_count']==0
    assert by_name['sleep_short_ignored']['skipped_short_sleep_count']==1
    assert by_name['sleep_missing_wakeup']['status']=='insufficient'
