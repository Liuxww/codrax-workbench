from perfsage.vnext import llm_runner
from perfsage.vnext.codrax_runner import _delegation_eligibility
from copy import deepcopy
import json
import pytest


@pytest.mark.parametrize('url',['http://7.12.34.56:8000/v1/chat/completions','http://model.internal/v1/chat/completions','https://model.internal/v1/chat/completions'])
def test_http_and_https_model_endpoints(url,monkeypatch):
    from perfsage.vnext.llm_runner import validate_config
    monkeypatch.setenv('SYNTHETIC_HTTP_MODEL_KEY','synthetic')
    config={'enabled':True,'endpoints':[{'id':'model','url':url,'model':'test','api_key_env':'SYNTHETIC_HTTP_MODEL_KEY'}]}
    assert validate_config(config)['endpoints'][0]['url']==url


@pytest.mark.parametrize('url',['ftp://host/api','http:///api','http://host:bad/api','http://user:pass@host/api','http://host/api#fragment','http://host:70000/api','http://host/\napi'])
def test_malformed_model_endpoints_rejected(url,monkeypatch):
    from perfsage.vnext.llm_runner import validate_config
    monkeypatch.setenv('SYNTHETIC_HTTP_MODEL_KEY','synthetic')
    with pytest.raises(ValueError,match='valid http or https'):
        validate_config({'enabled':True,'endpoints':[{'id':'model','url':url,'model':'test','api_key_env':'SYNTHETIC_HTTP_MODEL_KEY'}]})

from perfsage.analysis.model_candidates import llm_candidates, separate_llm_candidates
from perfsage.analysis.results import _display_hypothesis
from perfsage.vnext.codrax_runner import _deterministic_impact_ns
from perfsage.vnext.cross_frame import hypothesis_signature
from perfsage.vnext.investigation import group_findings
from perfsage.vnext.metrics import mechanism_ledger
from perfsage.vnext.reconciliation import _fact_rows
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.hypothesis_validation import validate
from perfsage.vnext.impact_attribution import build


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


def _answer(conclusion='模型推测'):
    return dict(conclusion=conclusion,evidence_ids=['function_0'],reason='引用函数事实',
                source='llm',evidence_status='candidate',endpoint_id='test')


def _config(monkeypatch):
    monkeypatch.setenv('TEST_LLM_KEY_1','synthetic')
    return dict(enabled=True,max_deterministic_explained_ratio=1,
                endpoints=[dict(id='test',url='https://example.com/api',model='test',
                                api_key_env='TEST_LLM_KEY_1')])


@pytest.mark.parametrize('original',[
    [],[dict(mechanism='unknown',status='insufficient',reason='待取证')],
    [dict(mechanism='function_load',status='supported',function='measure',observed_ns=5),
     dict(mechanism='cpu_supply',status='supported',supply_counterfactual={'impact_duration_ns':3})]])
def test_candidates_preserve_roots_and_all_confirmed_accounting(monkeypatch,original):
    finding=_finding(1);finding['hypotheses']=deepcopy(original)
    finding.update(metric_id='m',source_id='s')
    transition={'status':'observed','W':[{'target_metric_id':'m'}]}
    before=deepcopy(finding)
    groups=group_findings([finding]);ledger=mechanism_ledger([finding],transition)
    impact=_deterministic_impact_ns(finding)
    monkeypatch.setattr(llm_runner,'ask',lambda *args:_answer())
    config=_config(monkeypatch)
    for _ in range(3):
        assert llm_runner.resolve_frames([finding],config)['answered']==1
    assert finding['hypotheses']==before['hypotheses']
    assert len(finding['llm_candidates'])==1
    assert group_findings([finding])==groups
    assert mechanism_ledger([finding],transition)==ledger
    assert _deterministic_impact_ns(finding)==impact
    assert _fact_rows({'findings':[finding]})[0]['hypothesis']==_fact_rows({'findings':[before]})[0]['hypothesis']
    plan={'representative_observation_ids':[finding['observation_id']]}
    validated=validate([finding],plan)
    expected=validate([before],plan)
    assert validated==expected
    assert build([finding],validated)==build([before],expected)


def test_distinct_candidates_are_saved_once_in_first_seen_order(monkeypatch):
    finding=_finding(1);config=_config(monkeypatch)
    for cause in ('候选一','候选二','候选一'):
        monkeypatch.setattr(llm_runner,'ask',lambda *args:_answer(cause))
        llm_runner.resolve_frames([finding],config)
    assert [row['conclusion'] for row in finding['llm_candidates']]==['候选一','候选二']
    assert finding['llm_resolution']['conclusion']=='候选一'
    assert finding['hypotheses']==[]
    monkeypatch.setattr(llm_runner,'ask',lambda *args:None)
    assert llm_runner.resolve_frames([finding],config)['unresolved']==1
    assert len(finding['llm_candidates'])==2


def test_old_prepended_candidates_are_separated_even_when_disabled():
    finding=_finding(1)
    root=dict(status='supported',mechanism='function_load',function='measure',observed_ns=5)
    legacy=dict(status='candidate',mechanism='llm_candidate',source='llm',summary='候选',
                reason='函数事实',evidence_ids=['function_0'])
    finding['hypotheses']=[legacy,root,dict(legacy)]
    before=deepcopy(finding)
    projection=separate_llm_candidates(finding)
    assert finding==before
    assert projection['result'] is finding['result']
    assert projection['hypotheses']==[root]
    llm_runner.resolve_frames([finding],{'enabled':False})
    assert finding['hypotheses']==[root] and len(finding['llm_candidates'])==1


def test_model_claiming_supported_cannot_enter_deterministic_statistics():
    finding=_finding(1);finding['metric_id']='m'
    claim=dict(source='llm',status='supported',mechanism='function_load',function='invented',
               summary='模型声明',candidate_impact_ns=90_000_000,observed_ns=90_000_000)
    finding['hypotheses']=[claim]
    assert hypothesis_signature(claim) is None
    assert _display_hypothesis(finding)=={}
    assert group_findings([finding])==[]
    assert _deterministic_impact_ns(finding)==0
    entries,coverage=mechanism_ledger([finding],{'status':'observed','W':[{'target_metric_id':'m'}]})
    assert entries==[] and coverage['numerator']==0
    assert llm_candidates(finding)[0]['status']=='candidate'


def test_legal_citations_still_only_produce_a_candidate(monkeypatch):
    endpoint=_config(monkeypatch)['endpoints'][0]
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):
            return json.dumps({'choices':[{'message':{'content':json.dumps(dict(
                status='explained',cause='模型结论',evidence_ids=['function_0']))}}]}).encode()
    monkeypatch.setattr(llm_runner,'urlopen',lambda *args,**kwargs:Reply())
    answer=llm_runner.ask(endpoint,{},[dict(id='function_0',text='function measure')],5)
    assert answer['evidence_status']=='candidate'
    assert hypothesis_signature(answer) is None


@pytest.mark.parametrize('supported',[False,True])
def test_report_keeps_candidate_separate_from_first_root_and_rollups(supported):
    finding=_finding(1);finding.update(metric_id='m',source_id='s',scope={'application':'reader'})
    root=(dict(mechanism='function_load',status='supported',function='measure',
               function_detail={'name':'measure','calls':1,'exclusive_running_ns':5}) if supported else
          dict(mechanism='unknown',status='insufficient',reason='待取证'))
    finding['hypotheses']=[root]
    result=dict(analysis_mode='single_dataset',findings=[finding],groups=group_findings([finding]),
                ledgers={'overall':{'target':1,'baseline':0}})
    before=adapt(deepcopy(result),explanation_source=lambda *args,**kwargs:{})
    finding['llm_candidates']=[_answer('<候选>')]
    original=deepcopy(result)
    report=adapt(result,explanation_source=lambda *args,**kwargs:{})
    assert result==original
    assert report['overview']==before['overview']
    frame=report['frame']['items'][0]['target'];prior=before['frame']['items'][0]['target']
    assert frame['root_cause']==prior['root_cause']
    assert frame['analysis_results']==prior['analysis_results']
    assert frame['llm_candidates'][0]['status']=='candidate'


def test_candidate_only_frame_stays_unknown_in_report():
    finding=_finding(1);finding['llm_candidates']=[_answer()]
    result=dict(analysis_mode='single_dataset',findings=[finding],groups=[],
                ledgers={'overall':{'target':1,'baseline':0}})
    report=adapt(result,explanation_source=lambda *args,**kwargs:{})
    assert report['frame']['items'][0]['target']['root_cause']=='原因待确认'
    assert report['overview']['core_issues']==[]
    assert report['overview']['root_cause_distribution']==[]


def test_legacy_report_and_reconciliation_preserve_original_root_without_mutating_saved_data():
    finding=_finding(1);finding.update(metric_id='m',source_id='s')
    root=dict(mechanism='function_load',status='supported',function='measure',
              function_detail={'name':'measure','calls':1,'exclusive_running_ns':5})
    finding['hypotheses']=[root]
    result=dict(analysis_mode='single_dataset',findings=[finding],groups=group_findings([finding]),
                ledgers={'overall':{'target':1,'baseline':0}})
    expected=adapt(deepcopy(result),explanation_source=lambda *args,**kwargs:{})
    finding['hypotheses'].insert(0,dict(mechanism='llm_candidate',status='candidate',source='llm',
                                       summary='旧候选',evidence_ids=['function_0']))
    original=deepcopy(result)
    report=adapt(result,explanation_source=lambda *args,**kwargs:{})
    assert result==original
    assert report['overview']==expected['overview']
    assert report['frame']['items'][0]['target']['analysis_results']==expected['frame']['items'][0]['target']['analysis_results']
    facts=_fact_rows(result)
    assert facts[0]['hypothesis']['mechanism']=='function_load'
    assert facts[0]['llm_candidates'][0]['conclusion']=='旧候选'
