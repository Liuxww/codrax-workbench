from perfsage.analysis_fact_access import PreferredFactProvider
from perfsage.trace_context import TraceQuery, TraceQueryResult
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import PersistentFactAnalyzer
from examples.progressive_trace_provider import DemoProgressiveTraceProvider


class Provider:
    def __init__(self, status):
        self.status, self.calls = status, []

    def capabilities(self):
        return ['frame_call_tree']

    def query_batch(self, queries):
        self.calls.extend(queries)
        return [TraceQueryResult(q.query_id,self.status) for q in queries]


def query():
    return TraceQuery('q',{'trace_path_id':'t','function_name':'f'},'frame_call_tree','traverse')


def test_empty_saved_facts_are_not_missing():
    saved, extracted = Provider('empty'), Provider('empty')
    result = PreferredFactProvider(extracted,saved).query_batch([query()])[0]
    assert result.status == 'empty' and not extracted.calls
    assert result.source['access_path'] == 'saved_facts'


def test_only_missing_falls_back_and_no_top_filter():
    saved, extracted = Provider('not_extracted'), Provider('empty')
    result = PreferredFactProvider(extracted,saved).query_batch([query()])[0]
    assert len(saved.calls) == len(extracted.calls) == 1
    assert extracted.calls[0].parameters['min_duration_us'] == 0
    assert result.source['access_path'] == 'trace_provider'


def test_saved_error_not_hidden():
    extracted = Provider('empty')
    assert PreferredFactProvider(extracted,Provider('error')).query_batch([query()])[0].status == 'error'
    assert not extracted.calls


def test_raw_tree_persisted_and_saved_provider_reused(tmp_path):
    row = dict(trace_path_id='t',function_name='f',kernel_time=0,function_cost=10)
    saved = DemoProgressiveTraceProvider({'target':{'frames':[row]}})
    extracted = Provider('error')
    state = AnalysisState(tmp_path/'s.db','test')
    data = {'target_by_key':{'t::f':row}}
    reader = PersistentFactAnalyzer(extracted,state,'v1',saved)
    reader._cache, reader._events, reader._query_count = {}, [], 0
    reader._timeline = reader._capabilities = reader._retrieval = None
    first = reader._query('target','t::f','frame_call_tree',data)
    assert first['raw_facts'][0]['threads'][0]['roots']
    assert first['source']['access_path'] == 'saved_facts'
    assert not extracted.calls
    reader2 = PersistentFactAnalyzer(None,state,'v1')
    assert reader2._query('target','t::f','frame_call_tree',data) == first
