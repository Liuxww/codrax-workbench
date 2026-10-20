import json
import subprocess
from copy import deepcopy
from pathlib import Path
import pytest
from perfsage.evolution.review import import_proposals,export_packets,SourceVerifier
from perfsage.evolution.store import EvolutionStore
from perfsage.evolution.cli import main


@pytest.fixture
def research_case(tmp_path):
    repo=tmp_path/'repo';repo.mkdir()
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL).decode().strip()
    git('init');git('config','user.email','fixture@example.invalid');git('config','user.name','fixture')
    (repo/'render.cpp').write_text('void Draw() {\n  TRACE("draw");\n}\n',encoding='utf8')
    git('add','.');git('commit','-m','fixture')
    commit=git('rev-parse','HEAD');blob=git('rev-parse',commit+':render.cpp')
    proposal=dict(mechanism_id='render_work',source_evidence=[dict(repository='fixture',commit=commit,
        path='render.cpp',blob=blob,line_range='2-2',exact_excerpt='  TRACE("draw");')],
        decision_conditions=['required facts'],counterexamples=['not a present signal'])
    settings=dict(workspace=str(tmp_path/'state'),repositories=[dict(id='fixture',path=str(repo),include=['render.cpp'],access_domain='public')])
    return settings,proposal


def put(tmp_path,proposal):
    path=tmp_path/'proposal.json';path.write_text(json.dumps(dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])),encoding='utf8')
    return path


def test_import_is_idempotent_and_source_verification_cannot_approve_release(tmp_path,research_case):
    settings,proposal=research_case;store=EvolutionStore(settings['workspace']);path=put(tmp_path,proposal)
    first=import_proposals(store,settings,path);second=import_proposals(store,settings,path)
    assert first==second and len(store.candidate_summaries())==1
    assert first['candidates'][0]['status']=='source_verified_pending_behavior_review'
    assert not first['runtime_rules_modified']
    review=json.loads(store.candidate_summaries()[0]['review'])
    assert not review['causal_validation'] and not review['behavior_validation'] and not review['release_approved']
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM releases').fetchone()[0]==0


def test_namespaced_mechanism_can_pass_the_same_provenance_gate(tmp_path,research_case):
    settings,proposal=research_case;proposal['mechanism_id']='public.ipc.oneway_completion'
    result=import_proposals(EvolutionStore(settings['workspace']),settings,put(tmp_path,proposal))
    assert result['candidates'][0]['status']=='source_verified_pending_behavior_review'


@pytest.mark.parametrize('identity',['public..ipc','.private','private.','a/b','x'*129])
def test_invalid_namespace_is_not_a_candidate(tmp_path,research_case,identity):
    settings,proposal=research_case;proposal['mechanism_id']=identity
    with pytest.raises(ValueError,match='identity'):
        import_proposals(EvolutionStore(settings['workspace']),settings,put(tmp_path,proposal))


@pytest.mark.parametrize('key,value',[
    ('exact_excerpt','TRACE("invented");'),('line_range','1-1'),('blob','a'*40),('path','../private.cpp'),
    ('path','C:/private.cpp'),('repository','https://invented.invalid/repo'),('commit','--help')])
def test_bad_evidence_is_quarantined_not_published(tmp_path,research_case,key,value):
    settings,proposal=research_case;proposal=deepcopy(proposal);proposal['source_evidence'][0][key]=value
    result=import_proposals(EvolutionStore(settings['workspace']),settings,put(tmp_path,proposal))
    assert result['candidates'][0]['status']=='source_rejected'
    assert result['candidates'][0]['failed_evidence']==[0]


def test_internal_repository_is_not_read_without_explicit_domain_permission(tmp_path,research_case):
    settings,proposal=research_case;settings['repositories'][0]['access_domain']='internal'
    path=put(tmp_path,proposal);store=EvolutionStore(settings['workspace'])
    assert import_proposals(store,settings,path)['candidates'][0]['status']=='source_rejected'
    settings['research_import_domains']=['internal']
    assert import_proposals(store,settings,path)['candidates'][0]['status']=='source_verified_pending_behavior_review'


def test_export_includes_budget_delayed_work_but_not_internal_sources(tmp_path):
    store=EvolutionStore(tmp_path/'state')
    public=dict(source_ref={'path':'public.cpp'},access_domain='public',delta='public')
    private=dict(source_ref={'path':'private.cpp'},access_domain='internal',delta='secret')
    store.enqueue(public);store.enqueue(private)
    for row in store.pending():store.queue_outcome(row['id'],'budget_exhausted',retry=True)
    first=export_packets(store,{});second=export_packets(store,{})
    assert first==second and first['packets']==1
    assert 'secret' not in Path(first['path']).read_text(encoding='utf8')
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM research').fetchone()[0]==0


def test_cli_import_and_review_use_same_gate(tmp_path,research_case,capsys):
    settings,proposal=research_case;settings['schema']='codrax-capability-evolution/1'
    config=tmp_path/'config.json';config.write_text(json.dumps(settings),encoding='utf8')
    main(['import-proposals','--config',str(config),'--proposal',str(put(tmp_path,proposal))])
    imported=json.loads(capsys.readouterr().out)
    assert imported['candidates'][0]['status']=='source_verified_pending_behavior_review'
    main(['review-candidates','--config',str(config)])
    reviewed=json.loads(capsys.readouterr().out)
    assert reviewed['candidates'][0]['id']==imported['candidates'][0]['id']


def test_literal_verification_preserves_explicit_blank_last_line(monkeypatch):
    verifier=SourceVerifier(dict(repositories=[]))
    monkeypatch.setattr(verifier,'_read',lambda *args:[('fixture','public','a\nb\n\n',['fixture'])])
    item=dict(repository='fixture',commit='a'*40,blob='b'*40,path='render.cpp',line_range='2-3',exact_excerpt='b\r\n\r\n')
    assert verifier.verify(item)['status']=='source_verified'
