"""Expected target-driven pruning is quiet; missing detection remains visible."""
from copy import deepcopy
import pytest

from perfsage.vnext.report import _render_projected


@pytest.mark.parametrize('unconfirmed',[0,2])
@pytest.mark.parametrize('has_jank',[False,True])
def test_only_detection_gaps_produce_top_notice(monkeypatch,unconfirmed,has_jank):
    import perfsage.reporting
    from perfsage.vnext import operation_report
    monkeypatch.setattr(operation_report,'previews',lambda *args,**kwargs:[])
    class Renderer:
        def chunks(self,data,**kwargs):
            yield kwargs['transform']('<html><body>report</body></html>')
    monkeypatch.setattr(perfsage.reporting,'ReportRenderer',Renderer)
    result=dict(analysis_pruning=dict(baseline_statistics_scope='admitted_target_problem_scopes',
        targets_detection_unconfirmed=unconfirmed,target_traces_without_jank=3,
        baseline_traces_not_analyzed=3),findings=[{'id':'jank'}] if has_jank else [])
    before=deepcopy(result)
    html=''.join(_render_projected({},result,None))
    assert ('<aside' in html)==bool(unconfirmed)
    assert '未分析的基线范围' not in html
    assert ('检测证据不足' in html)==bool(unconfirmed)
    assert result==before
