"""Removing the page stops its producers, including legacy saved reports."""
from copy import deepcopy
import pytest

from perfsage.vnext.report import _render_projected
from perfsage.vnext.application_trace_projection import special_jank


@pytest.mark.parametrize('legacy',[False,True])
def test_single_render_never_calls_operation_producers(monkeypatch,legacy):
    from perfsage import reporting
    from perfsage.vnext import operation_report,report_operation_statistics,report_scope_projection
    from perfsage.vnext import saved_core_evidence_report,root_cause_report,report_version_comparison
    def reject(*args,**kwargs):raise AssertionError('operation-page producer called')
    monkeypatch.setattr(operation_report,'previews',reject)
    monkeypatch.setattr(report_operation_statistics,'project',reject)
    monkeypatch.setattr(report_scope_projection,'prepare',reject)
    monkeypatch.setattr(saved_core_evidence_report,'attach_to_report',lambda *a,**k:None)
    monkeypatch.setattr(root_cause_report,'attach_to_report',lambda *a,**k:None)
    monkeypatch.setattr(report_version_comparison,'project',lambda *a,**k:{})
    seen={}
    def chunks(self,data,**kwargs):seen.update(deepcopy(data));yield 'rendered'
    monkeypatch.setattr(reporting.ReportRenderer,'chunks',chunks)
    result=dict(analysis_mode='single_dataset',operation_frame_inventory={},operation_frame_observations={})
    if not legacy:result['operation_page_enabled']=False
    data=dict(report_layout={'pages':['overview','application','operation','frame']},frame={'items':[]},
              overview={'operation_distribution':[{}]},application_operation_comparison=[{}],
              unified_scope_previews={'pages':{'operation':'old page'}},
              progressive_diagnosis={'scope_views':{'operation':[{}]}})
    assert ''.join(_render_projected(data,result,None))=='rendered'
    assert seen['operation_page_enabled'] is False
    assert 'operation' not in seen['report_layout']['pages']
    assert seen['report_layout']['show_operation_distribution'] is False
    assert 'operation_distribution' not in seen['overview']
    assert 'application_operation_comparison' not in seen
    assert 'operation' not in seen['unified_scope_previews']['pages']
    assert 'operation' not in seen['progressive_diagnosis']['scope_views']


def test_application_special_jank_reads_saved_findings_without_operation_inventory(monkeypatch):
    from perfsage.vnext import application_trace_projection
    monkeypatch.setattr(application_trace_projection,'project_counts',lambda *a:[1,0,1])
    result=dict(operation_page_enabled=False,findings=[dict(metric_kind='jank',count=1,side='target',
        source_id='trace',thread_id=1,start_ns=10,end_ns=20,
        scope={'application':'app','frame_types':['click_frame']})])
    assert special_jank(result)['app'][0]['target_count']==1
