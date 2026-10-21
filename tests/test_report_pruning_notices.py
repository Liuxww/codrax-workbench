# coding: utf-8
"""The generic detection banner is quiet; saved statuses remain unchanged."""
from copy import deepcopy
import json
from pathlib import Path
import pytest

from perfsage.vnext.report import _render_projected


@pytest.mark.parametrize('unconfirmed',[0,2])
@pytest.mark.parametrize('has_jank',[False,True])
def test_generic_detection_notice_is_not_added(monkeypatch,unconfirmed,has_jank):
    import perfsage.reporting
    from perfsage.vnext import operation_report
    monkeypatch.setattr(operation_report,'previews',lambda *args,**kwargs:[])
    class Renderer:
        def chunks(self,data,**kwargs):
            html='<html><body>report</body></html>'
            yield kwargs['transform'](html) if kwargs['transform'] is not None else html
    monkeypatch.setattr(perfsage.reporting,'ReportRenderer',Renderer)
    result=dict(analysis_pruning=dict(baseline_statistics_scope='admitted_target_problem_scopes',
        targets_detection_unconfirmed=unconfirmed,target_traces_without_jank=3,
        baseline_traces_not_analyzed=3),findings=[{'id':'jank'}] if has_jank else [])
    before=deepcopy(result)
    html=''.join(_render_projected({},result,None))
    assert html=='<html><body>report</body></html>'
    assert '<aside' not in html and '未分析的基线范围' not in html
    assert '检测证据不足' not in html and '不能据此判定无丢帧' not in html
    assert result==before


@pytest.mark.parametrize('has_transform',[False,True])
def test_transform_and_specific_failure_details_remain(monkeypatch,has_transform):
    import perfsage.reporting
    from perfsage.vnext import operation_report
    monkeypatch.setattr(operation_report,'previews',lambda *args,**kwargs:[])
    data=dict(source_details=[dict(source_id='unmeasured',status='unconfirmed',count=None),
                             dict(source_id='failed',status='failed',error_code='trace_import_failed')])
    result=dict(analysis_pruning=dict(targets_detection_unconfirmed=2),
                sources=deepcopy(data['source_details']))
    before=deepcopy(result);details=deepcopy(data['source_details']);calls=[]
    def transform(html):calls.append(html);return html.replace('specific failure','transformed specific failure')
    supplied=transform if has_transform else None
    class Renderer:
        def chunks(self,received,**kwargs):
            assert received['source_details']==details
            assert kwargs['transform'] is supplied
            html='<html><body>specific failure: trace_import_failed</body></html>'
            yield supplied(html) if supplied is not None else html
    monkeypatch.setattr(perfsage.reporting,'ReportRenderer',Renderer)
    html=''.join(_render_projected(data,result,supplied))
    assert 'trace_import_failed' in html and '<aside' not in html
    assert len(calls)==int(has_transform)
    assert ('transformed specific failure' in html)==has_transform
    assert result==before and data['source_details']==details


def test_real_shared_renderer_omits_only_generic_banner(tmp_path):
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'sample_report_data.json').read_text(encoding='utf-8'))
    result=dict(analysis_pruning=dict(targets_detection_unconfirmed=2),
                sources=[dict(source_id='specific-source',status='failed',error_code='trace_import_failed')])
    before=deepcopy(result)
    html=''.join(_render_projected(data,result,None,scratch_dir=tmp_path))
    assert '<html' in html and 'const REPORT_DATA =' in html
    assert '份目标 Trace 的检测证据不足' not in html
    assert '不能据此判定无丢帧' not in html
    assert result==before
