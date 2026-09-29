from perfsage.vnext import llm_runner
from perfsage.vnext.codrax_runner import _delegation_eligibility


def _finding(number):
    return dict(observation_id='frame-%s' % number,side='target',metric_kind='jank',
        analysis_purpose='frame_root_cause',analysis_depth='deep',
        selection=dict(selected=True),thread_id=123,start_ns=10_000_000,
        end_ns=110_000_000,count=1,scope=dict(threshold_ms=16.7),
        result=dict(states_ns=dict(running=20_000_000),functions=[dict(name='measure')]),
        hypotheses=[])


def test_generic_frame_llm_runs_before_codrax_and_multiple_endpoints_share_queue(monkeypatch):
    monkeypatch.setenv('TEST_LLM_KEY_1','secret')
    monkeypatch.setenv('TEST_LLM_KEY_2','secret')
    findings=[_finding(number) for number in range(4)]
    seen=[]
    def ask(endpoint,subject,facts,timeout):
        seen.append((endpoint['id'],subject['thread_id']))
        return dict(conclusion='measure高负载',evidence_status='candidate',source='llm',
            evidence_ids=['function_0'],reason='measure',endpoint_id=endpoint['id'])
    monkeypatch.setattr(llm_runner,'ask',ask)
    config=dict(enabled=True,max_tasks_per_run=4,timeout_seconds=5,
        endpoints=[dict(id='llm-1',url='https://example.com/api',model='m1',
            api_key_env='TEST_LLM_KEY_1'),dict(id='llm-2',url='https://example.com/api',
            model='m2',api_key_env='TEST_LLM_KEY_2')])
    summary=llm_runner.resolve_frames(findings,config)
    assert summary['submitted']==4 and summary['answered']==4
    assert len(seen)==4
    assert all(finding['llm_resolution']['conclusion']=='measure高负载' for finding in findings)
    assert _delegation_eligibility(findings[0],dict(max_deterministic_explained_ratio=.3,
        min_residual_duration_ms=5))['eligible'] is True
