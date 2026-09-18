import pytest
from perfsage.analysis_state import AnalysisState
from perfsage.blocking_statistics import BlockingStatisticsReader,validate_blocking_statistics
from perfsage.function_statistics import FunctionStatisticsReader

KEY={'trace_path_id':'t','function_name':'f'}


def payload():
    return dict(frame_key=KEY,status='available',blocking_threads=[dict(thread_name='worker',cost=50,runnable_time=20,priority=-10)])


def test_cumulative_stats_preserved_without_inventing_edges():
    value=payload()
    assert validate_blocking_statistics(value,KEY)==value
    value['blocking_threads'][0]['children']=[]
    with pytest.raises(ValueError,match='relationship'):validate_blocking_statistics(value,KEY)


def test_function_and_blocking_caches_cannot_collide(tmp_path):
    class Provider:
        def __init__(self):self.calls=[]
        def load_frame_blocking_stats(self,**kwargs):self.calls.append('blocking');return [payload()]
        def load_frame_function_stats(self,**kwargs):
            self.calls.append('functions');return [dict(frame_key=KEY,status='empty',frame_func_info=[])]
        def query_batch(self,*_):raise AssertionError('must not use tree method for statistics')
    provider=Provider();state=AnalysisState(tmp_path/'s.db','dataset')
    readers=[BlockingStatisticsReader(provider,state),FunctionStatisticsReader(provider,state)]
    for _ in range(2):
        for reader in readers:reader.read('target',KEY,{})
    assert provider.calls==['blocking','functions']


def test_statistics_failure_does_not_prevent_raw_tree_query(tmp_path,monkeypatch):
    from perfsage.unified_case_analysis import PersistentFactAnalyzer
    from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
    class Provider:
        def load_frame_blocking_stats(self,**kwargs):raise RuntimeError('database offline')
    calls=[]
    def raw(self,side,key,fact_type,data):
        calls.append(fact_type);return {'status':'empty','raw_facts':[]}
    monkeypatch.setattr(ActiveDiagnosisOrchestrator,'_query',raw)
    reader=PersistentFactAnalyzer(None,AnalysisState(tmp_path/'s.db','dataset'),'1',blocking_statistics_provider=Provider())
    output=reader._query('target','t::f','frame_wakeup_tree',{'target_by_key':{'t::f':KEY}})
    assert calls==['frame_wakeup_tree'] and output['status']=='empty'
    assert reader.blocking_statistics.results[('target','t::f')]['status']=='error'


def test_missing_cost_is_an_error_not_zero():
    value=payload();del value['blocking_threads'][0]['cost']
    with pytest.raises(ValueError,match='cost'):validate_blocking_statistics(value,KEY)
