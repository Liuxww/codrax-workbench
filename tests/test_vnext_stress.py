from pathlib import Path

import pytest

from perfsage.vnext.stress import run_stress


def test_stress_uses_distinct_sources_and_commits_complete_artifacts(tmp_path):
    result=run_stress(tmp_path/'stress',trace_count=3,cycles=2,workers=1,warm_repeats=1)
    assert result['input']['trace_count']==3
    assert result['input']['unique_content_hashes']==3
    assert result['status']=='succeeded'
    run=Path(result['run_dir'])
    for name in ('analysis.json','reconciliation.json','report.html','stress.json'):
        assert (run/name).is_file()
    assert result['warm_samples'][0]['status']=='succeeded'


def test_stress_rejects_invalid_resource_controls(tmp_path):
    with pytest.raises(ValueError,match='trace_count'):
        run_stress(tmp_path,trace_count=0)
    with pytest.raises(ValueError,match='workers'):
        run_stress(tmp_path,workers=65)
