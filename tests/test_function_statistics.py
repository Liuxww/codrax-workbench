import pytest
from perfsage.function_statistics import FunctionStatisticsReader,validate_statistics_result
from perfsage.analysis_state import AnalysisState

KEY={'trace_path_id':'t','function_name':'f'}


def result():
    return dict(frame_key=KEY,status='available',frame_func_info=[{'function_name':'measure','cnt':4,'running_time':3.2,'total_time':8}])


def test_stats_cannot_be_tree():
    payload=result();payload['frame_func_info'][0]['children']=[]
    with pytest.raises(ValueError,match='tree'):validate_statistics_result(payload,KEY)


def test_stats_identity_must_match():
    with pytest.raises(ValueError,match='frame_key'):validate_statistics_result(result(),dict(KEY,function_name='other'))


def test_database_api_and_cache_are_separate(tmp_path):
    class Database:
        def __init__(self): self.calls=[]
        def load_frame_function_stats(self,**query): self.calls.append(query);return [result()]
        def query_batch(self,*_): raise AssertionError('statistics must not use tree API')
    provider=Database();reader=FunctionStatisticsReader(provider,AnalysisState(tmp_path/'state.db','dataset'))
    reader.read('target',KEY,{})
    reader.read('target',KEY,{})
    assert len(provider.calls)==1 and provider.calls[0]['side']=='target'
    reader.read('baseline',KEY,{})
    assert len(provider.calls)==2


def test_missing_statistics_never_becomes_empty_success(tmp_path):
    class Database:
        def load_frame_function_stats(self,**query): return []
    reader=FunctionStatisticsReader(Database(),AnalysisState(tmp_path/'state.db','dataset'))
    assert reader.read('target',KEY,{})['status']=='error'


@pytest.mark.parametrize('kind',['function','blocking'])
def test_direct_dataframe_with_nulls_and_cache(tmp_path,kind):
    pd=pytest.importorskip('pandas')
    from perfsage.blocking_statistics import BlockingStatisticsReader
    frame=pd.DataFrame([{'function_name':'measure','cnt':4,'running_time':None}] if kind=='function'
                       else [{'thread_name':'worker','cost':10,'running_time':float('nan')}])
    class Provider:
        calls=0
        def load_frame_function_stats(self,**kwargs):self.calls+=1;return frame
        def load_frame_blocking_stats(self,**kwargs):self.calls+=1;return frame
    provider=Provider()
    cls=FunctionStatisticsReader if kind=='function' else BlockingStatisticsReader
    reader=cls(provider,AnalysisState(tmp_path/'s.db',kind))
    output=reader.read('target',KEY,{})
    assert output['status']=='available'
    assert output[reader.payload_field][0]['running_time'] is None
    assert reader.read('target',KEY,{})==output and provider.calls==1
    assert len(frame)==1  # Provider-owned input stays untouched.


def test_empty_dataframe_is_empty_not_missing_result(tmp_path):
    pd=pytest.importorskip('pandas')
    class Provider:
        def load_frame_function_stats(self,**kwargs):return pd.DataFrame()
    reader=FunctionStatisticsReader(Provider(),AnalysisState(tmp_path/'s.db','dataset'))
    assert reader.read('target',KEY,{})['status']=='empty'


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_single_invalid_result_does_not_discard_valid_batch_members(tmp_path, kind):
    from perfsage.blocking_statistics import BlockingStatisticsReader
    cls = FunctionStatisticsReader if kind == 'function' else BlockingStatisticsReader
    calls = []
    class Provider:
        def load(self, *, side, frame_keys):
            calls.append([key['function_name'] for key in frame_keys])
            output = []
            for key in frame_keys:
                row = (dict(function_name='measure', cnt=4) if kind == 'function'
                       else dict(thread_name='worker', cost=10))
                if key['function_name'] == 'bad':
                    row = {}  # one malformed source result, not an empty query
                output.append(dict(frame_key=key, status='available', **{cls.payload_field: [row]}))
            return output
        load_frame_function_stats = load
        load_frame_blocking_stats = load
    reader = cls(Provider(), AnalysisState(tmp_path/'s.db', 'malformed-result'))
    items = [(dict(KEY, function_name=name), {}) for name in ('before', 'bad', 'after')]
    assert [r['status'] for r in reader.read_many('target', items)] == ['available', 'error', 'available']
    assert [r['status'] for r in reader.read_many('target', items)] == ['available', 'error', 'available']
    assert calls == [['before', 'bad', 'after'], ['bad']]
