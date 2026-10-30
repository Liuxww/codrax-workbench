import json
import subprocess
from copy import deepcopy
import pytest
from perfsage.evolution.store import EvolutionStore,digest
from perfsage.evolution.scanner import scan,drain_research
from perfsage.evolution.research import research,validate_proposal
from perfsage.evolution.cli import initialize,load
from perfsage.evolution.service import render


def test_inventory_is_incremental_and_disabled_model_uses_no_budget(tmp_path):
    repo=tmp_path/'repo';repo.mkdir()
    def git(*args):subprocess.run(['git','-C',str(repo),*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    git('init');git('config','user.email','test@example.invalid');git('config','user.name','fixture')
    (repo/'render.cpp').write_text('void draw(){RS_TRACE_NAME("RSMainThread::ProcessCommandUni");}',encoding='utf8')
    git('add','.');git('commit','-m','fixture')
    source=dict(id='fixture',path=str(repo),include=['render.cpp'],access_domain='public')
    store=EvolutionStore(tmp_path/'state')
    assert scan(store,source,{})['indexed']==1
    assert scan(store,source,{})['indexed']==0
    assert len(store.pending())==1
    assert drain_research(store,{})=={'disabled':1}
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM research').fetchone()[0]==0


def test_budget_is_persistent_at_most_once_and_failures_keep_reservation(tmp_path):
    store=EvolutionStore(tmp_path)
    assert store.reserve('one',60,daily_tokens=100,daily_calls=2)
    store.finish('one','failed',{})
    assert not EvolutionStore(tmp_path).reserve('one',1,daily_tokens=100,daily_calls=2)
    assert not store.reserve('two',50,daily_tokens=100,daily_calls=2)
    assert store.reserve('three',40,daily_tokens=100,daily_calls=2)
    store.finish('three','budget_overrun',{})
    assert not store.reserve('four',1,daily_tokens=1000,daily_calls=100)


def test_explicit_unlimited_daily_research_keeps_request_and_identity_checks(tmp_path):
    store=EvolutionStore(tmp_path/'state')
    for i in range(20):assert store.reserve(str(i),100000,daily_tokens=None,daily_calls=None)
    assert not store.reserve('0',1,daily_tokens=None,daily_calls=None)
    assert not store.reserve('calls_only',1,daily_tokens=None,daily_calls=20)
    assert not store.reserve('tokens_only',1,daily_tokens=2000000,daily_calls=None)
    store.finish('0','budget_overrun',{})
    assert not store.reserve('usage_anomaly',1,daily_tokens=None,daily_calls=None)
    for invalid in (0,-1,True,'unlimited'):
        with pytest.raises(ValueError):store.reserve('bad',1,daily_tokens=invalid,daily_calls=None)
        with pytest.raises(ValueError):store.reserve('bad',1,daily_tokens=None,daily_calls=invalid)
    with pytest.raises(ValueError):store.reserve('bad',0,daily_tokens=None,daily_calls=None)
    config=initialize(tmp_path/'config.json');value=json.loads(config.read_text(encoding='utf8'))
    value['llm'].update(daily_calls=None,daily_token_reservations=None)
    config.write_text(json.dumps(value),encoding='utf8')
    assert load(config)['llm']['daily_calls'] is None
    value['llm']['max_request_reservation']=None
    config.write_text(json.dumps(value),encoding='utf8')
    with pytest.raises(ValueError):load(config)


def change():
    return dict(source_ref=dict(repository='fixture',revision='a'*40,path='render.cpp',blob='b'*40),access_domain='public',delta='RS_TRACE_NAME("test")')


def test_model_proposal_is_untrusted_and_source_bound(tmp_path,monkeypatch):
    value=change();store=EvolutionStore(tmp_path)
    assert research(store,value,{})=='disabled'
    assert research(store,dict(value,access_domain='internal'),dict(enabled=True))=='domain_denied'
    proposal=dict(schema='codrax-mechanism-proposal/1',mechanism_id='render_test',claims=['claim'],
        required_facts=['fact'],counterexamples=['counterexample'],tests=['test'],source_refs=[value['source_ref']])
    assert validate_proposal(proposal,value)==proposal
    with pytest.raises(ValueError):validate_proposal(dict(proposal,patch='execute me'),value)
    with pytest.raises(ValueError):validate_proposal(dict(proposal,source_refs=[]),value)
    monkeypatch.setenv('CODRAX_RESEARCH_API_KEY','fixture-secret')
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(proposal)))])).encode()
    class Opener:
        calls=0
        def open(self,request,**kwargs):
            self.calls+=1
            assert 'fixture-secret' not in request.full_url
            return Response()
    opener=Opener();monkeypatch.setattr('urllib.request.build_opener',lambda *args:opener)
    settings=dict(enabled=True,endpoint='https://model.invalid/chat/completions',model='fixture',daily_calls=None,daily_token_reservations=None)
    assert research(store,value,settings)=='candidate'
    assert research(store,value,settings)=='recorded_candidate'
    assert opener.calls==1


def test_release_record_cannot_modify_running_kernel_and_binds_evaluation(tmp_path):
    store=EvolutionStore(tmp_path);candidate={'mechanism':'fixture'};artifacts={'kernel':'a'*64}
    evaluation=dict(candidate_digest=digest(candidate),status='passed',independent_corpus='b'*64,
        counterexample_tests='c'*64,artifact_digests=artifacts)
    with pytest.raises(ValueError):store.publish(candidate,artifacts,dict(evaluation,independent_corpus=None),'reviewer')
    assert store.publish(candidate,artifacts,evaluation,'reviewer')==store.publish(candidate,artifacts,evaluation,'reviewer')


def test_config_and_supervisor_are_separate_from_console(tmp_path):
    config=initialize(tmp_path/'config.json');settings=load(config)
    assert settings['llm']['enabled'] is False
    with pytest.raises(FileExistsError):initialize(config)
    body=render(config,settings)
    assert '-m perfsage.evolution.cli watch' in body
    assert 'CPUQuota=100%' in body and 'ProtectSystem=strict' in body
    assert 'perfsage.service' not in body


def test_new_admission_policy_does_not_mutate_profile_or_intensity():
    from perfsage.analysis_execution_policy import deterministic_configuration
    from perfsage.analysis_intensity import apply_intensity
    original=dict(codrax=dict(enabled=True),llm=dict(enabled=True),workers=16)
    saved=deepcopy(original);frozen=deterministic_configuration(original)
    assert original==saved and frozen['workers']==16
    for level in ('low','medium','high'):
        value=apply_intensity(frozen,level)
        assert value['codrax']['enabled']==(level!='low') and not value['llm']['enabled']
