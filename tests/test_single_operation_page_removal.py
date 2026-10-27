"""Removing the page stops its producers, including legacy saved reports."""
from copy import deepcopy
import pytest

from perfsage.vnext.report import _render_projected


@pytest.mark.parametrize('mode',['single_dataset','comparison'])
def test_both_modes_never_publish_operation_page(monkeypatch,mode):
    from perfsage import reporting
    seen={}
    def chunks(self,data,**kwargs):seen.update(deepcopy(data));yield 'rendered'
    monkeypatch.setattr(reporting.ReportRenderer,'chunks',chunks)
    result=dict(analysis_mode=mode,operation_frame_inventory={},operation_frame_observations={})
    data=dict(report_layout={'pages':['overview','application','operation','frame']},frame={'items':[]},
              overview={'operation_distribution':[{}]},application_operation_comparison=[{}],
              unified_scope_previews={'pages':{'operation':'old page'}},
              progressive_diagnosis={'scope_views':{'operation':[{}]}})
    assert ''.join(_render_projected(data,result,None))=='rendered'
    assert 'operation_page_enabled' not in seen
    assert 'operation' not in seen['report_layout']['pages']
    assert 'operation_distribution' not in seen['overview']
    assert 'application_operation_comparison' not in seen
    assert 'unified_scope_previews' not in seen
    assert 'progressive_diagnosis' not in seen




def test_page_only_modules_and_assets_are_physically_absent():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    for name in ('native/unit_cross_frame_opportunities.cpp','src/perfsage/operation_timeline.py',
                 'src/perfsage/vnext/operation_report.py','src/perfsage/vnext/report_operation_statistics.py',
                 'static/operation_evidence.js','templates/pages/operation.html'):
        assert not (root/name).exists()
