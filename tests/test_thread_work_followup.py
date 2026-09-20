from types import SimpleNamespace
from perfsage.thread_work_followup import inspect_thread_work

def inputs(provider):
    node=dict(thread_id=7,thread_name='Worker',start_time_us=1000,end_time_us=11000)
    member=dict(frame_key='f',wait_explanation={'code':'dependency_running_load'},
                wait_change={'target':{'node_profiles':[node]}})
    findings=[dict(evidence=[member]),dict(evidence=[member])]
    return findings,SimpleNamespace(trace_provider=provider),{'target_by_key':{'f':{'trace_path_id':'trace'}}}

def test_thread_work_uses_existing_interface_exact_window_and_deduplicates():
    class Provider:
        calls=[]
        def extract_thread(self,**request):
            self.calls.append(request)
            return {'function_trees':[dict(function_name='decodeImage',start_time_us=1000,
                duration_us=9000,running_time_ms=8,children=[])]}
    provider=Provider()
    result=inspect_thread_work(*inputs(provider))
    assert provider.calls==[dict(side='target',trace_id='trace',thread_id=7,start_time_us=1000,end_time_us=11000)]
    assert all('decodeImage' in item['action'] for item in result)
    assert result[0]['thread_work_evidence'][0]['functions'][0]['duration_ms']==9

def test_thread_work_failure_retains_existing_findings():
    class Provider:
        def extract_thread(self,**request): raise RuntimeError('offline')
    result=inspect_thread_work(*inputs(Provider()))
    assert len(result)==2
    assert all(item['thread_work_evidence'][0]['status']=='failed' for item in result)
    assert all('action' not in item for item in result)

def test_public_provider_bridge_supports_thread_work_fixture():
    from examples.full_analysis_provider import FullAnalysisProvider
    from perfsage.provider_v2 import ProviderSession
    from perfsage.provider_v2_bridge import ProviderV2Bridge
    source=FullAnalysisProvider()
    bridge=ProviderV2Bridge(ProviderSession(source))
    result=inspect_thread_work(*inputs(bridge))
    assert source.calls['extract_thread_interval_facts']==1
    assert result[0]['thread_work_evidence'][0]['status']=='available'
    assert 'prepareTile' in result[0]['action']
