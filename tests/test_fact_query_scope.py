"""One source validation per invocation, without cross-query stale signatures."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pickle
import pytest
from perfsage.fact_query_index import FactQueryIndex


class SourceRows(dict):
    def __init__(self,*args):super().__init__(*args);self.reads=0
    def items(self):self.reads+=1;return super().items()


def test_source_signatures_are_shared_only_inside_query_scope():
    source=SourceRows({'7':[[0,10,'running']]});index=FactQueryIndex()
    with index.query_scope():
        first=index._source_signature(source)
        assert index._source_signature(source) is first and source.reads==1
    source['7'].append([10,20,'sleep'])
    with index.query_scope():
        second=index._source_signature(source)
        assert second!=first and second[0][2]==2 and source.reads==2
    assert index._source_signature(source)==second and source.reads==3


def test_nested_query_scopes_and_exceptions_restore_the_outer_scope():
    index=FactQueryIndex();source=SourceRows({'7':[]})
    with index.query_scope():
        first=index._source_signature(source)
        with pytest.raises(RuntimeError):
            with index.query_scope():
                assert index._source_signature(source)==first
                raise RuntimeError('cancelled')
        assert index._source_signature(source) is first
    assert not hasattr(index._query_scope,'signatures')
    restored=pickle.loads(pickle.dumps(index))
    with restored.query_scope():assert restored._source_signature(source)==first


def test_concurrent_scope_owners_do_not_clear_each_others_validation():
    index=FactQueryIndex();barrier=Barrier(2)
    def query(tid):
        source=SourceRows({tid:[]})
        with index.query_scope():
            value=index._source_signature(source);barrier.wait(timeout=5)
            assert index._source_signature(source) is value
            assert source.reads==1
        assert not hasattr(index._query_scope,'signatures')
        return value[0][0]
    with ThreadPoolExecutor(2) as pool:assert set(pool.map(query,['7','8']))=={'7','8'}


def test_actual_query_consumers_enter_the_same_source_validation_scope(monkeypatch):
    from perfsage import trace_pipeline_vnext as pipeline
    from test_upstream_sleep_investigation import raw_chain
    raw=raw_chain();source=SourceRows(raw['states']);raw['states']=source
    index=FactQueryIndex();raw['_fact_query_index']=index
    expected=pipeline.query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':50000,
        'investigation_profile':'sleep'}],'numpy')
    assert expected[0]['sleep_investigation']['top_blocker']
    assert not hasattr(index._query_scope,'signatures')


@pytest.mark.parametrize('backend',['python','numpy'])
def test_complete_fact_output_equals_uncached_source_validation(monkeypatch,backend):
    from contextlib import nullcontext
    from copy import deepcopy
    from perfsage import trace_pipeline_vnext as pipeline
    from test_fact_query_contracts import facts,requests
    raw=facts();queries=requests()
    expected=pipeline.query_snapshot(deepcopy(raw),queries,backend)
    monkeypatch.setattr(FactQueryIndex,'query_scope',lambda self:nullcontext())
    actual=pipeline.query_snapshot(deepcopy(raw),queries,backend)
    assert actual==expected
