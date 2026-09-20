import logging
from perfsage.analysis_progress import AnalysisProgress


def test_counts_failures_and_estimated_remaining(caplog):
    with caplog.at_level(logging.INFO,logger='perfsage.pipeline'):
        p=AnalysisProgress('test_progress',4)
        p.advance()
        p.advance(failed=True)
        p.advance(pending=True)
        p.emit()
        p.advance()
    assert 'total=4 processed=0' in caplog.text
    assert '已处理 3/4（75.0%）' in caplog.text
    assert '已处理 4/4（100.0%）' in caplog.text
    assert 'processed=3 succeeded=1 failed=1 pending=1 remaining=1 progress_pct=75.0' in caplog.text
    assert 'processed=4 succeeded=2 failed=1 pending=1 remaining=0 progress_pct=100.0' in caplog.text
    assert 'eta_estimate_s=0.0' in caplog.text
