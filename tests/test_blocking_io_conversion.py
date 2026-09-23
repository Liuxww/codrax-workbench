import json
from types import SimpleNamespace

import pandas as pd
import pytest

from perfsage.analysis_state import AnalysisState
from perfsage.blocking_statistics import BlockingStatisticsReader, validate_blocking_statistics
from perfsage.provider_v2 import ProviderSession
from perfsage.provider_v2_bridge import ProviderV2Bridge
from perfsage.wait_change import _system_frame, _wait_explanation
from perfsage.statistics_first import _blocking_explanation

KEY={'trace_path_id':'t','function_name':'f'}


class Opaque:
    def __deepcopy__(self, memo):
        raise AssertionError('raw payload must reach converter unchanged')


class Provider:
    def __init__(self):
        self.payloads=[Opaque(),Opaque()]
        self.conversions=[]
        self.reads=0
        self.fail=False

    def load_blocking_thread_statistics(self, **kwargs):
        self.reads+=1
        return pd.DataFrame([dict(trace_id='t',frame_id='f',thread_name='worker'+str(i),thread_id=i+2,
            blocked_time_ms=50,running_time_ms=0,runnable_time_ms=0,sleep_time_ms=0,
            uninterruptible_sleep_time_ms=50,io_wait_time_ms=50,io_file_data=raw)
            for i,raw in enumerate(self.payloads)])

    def convert_io_file_data(self, raw_value):
        index=next(i for i,p in enumerate(self.payloads) if p is raw_value)
        self.conversions.append(index)
        if self.fail and index==0: raise RuntimeError('converter failed')
        return pd.DataFrame([dict(file_name='/converted/worker%d.db' % index,access_count=3+index)])


def test_blocker_files_converted_once_and_preserve_owner():
    provider=Provider()
    bridge=ProviderV2Bridge(ProviderSession(provider))
    result=bridge.load_frame_blocking_stats(side='target',frame_keys=[KEY])[0]
    validate_blocking_statistics(result,KEY)
    again=bridge.load_frame_blocking_stats(side='target',frame_keys=[KEY])[0]
    assert again==result and provider.reads==1 and provider.conversions==[0,1]
    assert 'io_file_data' not in json.dumps(result)
    assert result['blocking_threads'][0]['io_files']==[dict(file_name='/converted/worker0.db',access_count=3)]
    reader=SimpleNamespace(blocking_statistics=SimpleNamespace(results={('target','t::f'):result}))
    data={'system_observations':[dict(side='target',frame_key='t::f',
            values=[dict(kind='io',name='/main-only.db',value=999)])]}
    observation=_system_frame(data,'target','t::f',reader)
    explanation=_wait_explanation('io_increase',{'thread_names':['worker0']},observation)
    assert explanation['io_files']==['/converted/worker0.db']
    assert len(data['system_observations'][0]['values'])==1  # no global double counting
    single=dict(result,blocking_threads=result['blocking_threads'][:1])
    measured,_=_blocking_explanation({'sleep_time':50,'rt_sleep_time':0},single,'sleep_time',1)
    assert measured['profile']['io_files']==result['blocking_threads'][0]['io_files']


def test_failed_conversion_keeps_stats_and_retries_without_poisoning_disk_cache(tmp_path,caplog):
    provider=Provider(); provider.fail=True
    bridge=ProviderV2Bridge(ProviderSession(provider))
    state=AnalysisState(tmp_path/'state.db','test')
    first=BlockingStatisticsReader(bridge,state).read('target',KEY,{})
    assert first['status']=='available' and first['cacheable'] is False
    assert first['blocking_threads'][0]['cost']==50
    assert first['blocking_threads'][0]['io_files_status']=='error'
    assert first['blocking_threads'][1]['io_files_status']=='available'
    assert 'thread_name=worker0' in caplog.text and 'frame_id=f' in caplog.text
    provider.fail=False
    second=BlockingStatisticsReader(bridge,state).read('target',KEY,{})
    assert second['blocking_threads'][0]['io_files_status']=='available'
    assert provider.conversions==[0,1,0]
    assert BlockingStatisticsReader(bridge,state).read('target',KEY,{})==second
    assert provider.conversions==[0,1,0]


def test_missing_payload_does_not_call_converter():
    provider=Provider(); provider.payloads=[None]
    result=ProviderV2Bridge(ProviderSession(provider)).load_frame_blocking_stats(side='target',frame_keys=[KEY])[0]
    assert provider.conversions==[] and result['status']=='available'
    assert 'io_files' not in result['blocking_threads'][0]


def test_analysis_boundary_rejects_unconverted_blocker_payload():
    result=dict(frame_key=KEY,status='available',blocking_threads=[dict(thread_name='worker',cost=1,io_file_data='opaque')])
    with pytest.raises(ValueError,match='must be converted'):
        validate_blocking_statistics(result,KEY)
