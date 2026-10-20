import json
from pathlib import Path
import subprocess
import pytest
from perfsage.evolution.baseline import build,research_baseline
from perfsage.evolution.store import EvolutionStore,digest


def configured(tmp_path):
    repo=tmp_path/'source';repo.mkdir()
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
    git('init');git('config','user.email','test@example.invalid');git('config','user.name','Fixture')
    # No Trace emitter: previous marker-only scanner would never research it.
    text='\n'.join('mutex_wait_step_%d();' % n if n!=63 else '' for n in range(137))+'\n'
    (repo/'mutex.cc').write_text(text,encoding='utf8')
    git('add','.');git('commit','-m','initial existing source')
    revision=git('rev-parse','HEAD')
    source=dict(id='fixture',path=str(repo),url='https://example.invalid/source',ref=revision,
                access_domain='public',include=['mutex.cc'])
    component=dict(repository_id='fixture',component='fixture.locks',paths=['mutex.cc'],
                   capture={'tid_namespace':'linux_tid'})
    settings=dict(repositories=[source],baseline=dict(schema='codrax-lock-baseline-plan/1',
        chunk_lines=64,components=[component]),llm={'enabled':False})
    return EvolutionStore(tmp_path/'state'),settings,text


def test_initial_baseline_covers_existing_non_trace_code_and_every_line(tmp_path):
    store,settings,text=configured(tmp_path)
    result=build(store,settings)
    assert result['inventory_complete'] and not result['mechanism_baseline_complete']
    assert result['files']==1 and result['packets']==3
    manifest=json.loads(Path(result['manifest']).read_text())
    assert manifest['components'][0]['files'][0]['research']=='not_started'
    with store.db() as db:rows=list(db.execute('SELECT payload FROM pending'))
    changes=[json.loads(row[0]) for row in rows]
    assert all(c['mode']=='initial_baseline' and not c['truncated'] and not c['markers'] for c in changes)
    changes.sort(key=lambda c:int(c['source_ref']['line_range'].split('-')[0]))
    assert '\n'.join(c['source_evidence'][0]['exact_excerpt'] for c in changes)==text.rstrip('\n')
    assert build(store,settings)==result
    with store.db() as db:assert db.execute('SELECT count(*) FROM pending').fetchone()[0]==3


def test_unavailable_components_and_unmatched_paths_never_complete(tmp_path):
    store,settings,_=configured(tmp_path)
    settings['baseline']['components'][0]['paths'].append('missing*.h')
    settings['baseline']['components'].append(dict(repository_id='absent',component='kernel'))
    result=build(store,settings)
    assert not result['inventory_complete'] and len(result['gaps'])==2


@pytest.mark.parametrize('value',['HEAD','latest','refs/heads/main'])
def test_only_explicit_source_versions_allowed(tmp_path,value):
    store,settings,_=configured(tmp_path);settings['repositories'][0]['ref']=value
    with pytest.raises(ValueError,match='exact component commit'):build(store,settings)


def test_research_disabled_is_not_a_successful_baseline(tmp_path):
    store,settings,_=configured(tmp_path);result=build(store,settings)
    receipt=research_baseline(store,settings,result['baseline_id'])
    assert receipt['outcomes'][0]['status']=='disabled'
    assert not receipt['implementation_complete'] and receipt['candidates']==[]


def test_model_result_uses_same_source_gate_and_agent_gets_real_proposal(tmp_path,monkeypatch):
    from perfsage.evolution import research
    store,settings,_=configured(tmp_path);result=build(store,settings)
    def model(store,change,config):
        proposal=dict(schema='codrax-mechanism-proposal/2',mechanism_id='fixture_lock',
            handler='requires_native_implementation',claims=['fixture source mechanism'],
            required_facts=['owner identity'],counterexamples=['unknown owner'],tests=['negative case'],
            source_refs=[change['source_ref']],source_evidence=change['source_evidence'],
            applicability=change['component_scope'])
        key=digest(change)
        if store.reserve(key,1,daily_tokens=20,daily_calls=20):
            store.finish(key,'candidate',dict(candidate=proposal));return 'candidate'
        return 'recorded_candidate'
    monkeypatch.setattr(research,'research',model)
    receipt=research_baseline(store,settings,result['baseline_id'],limit=1)
    assert len(receipt['candidates'])==1
    assert receipt['candidates'][0]['status']=='source_verified_pending_behavior_review'
    assert not receipt['implementation_complete']


def test_concurrent_baseline_artifact_publish_is_atomic(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from perfsage.evolution.pipeline import _write_owned
    store=EvolutionStore(tmp_path/'state');value={'large':['source'*1000]*100}
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths=list(pool.map(lambda _: _write_owned(store,'source-baselines',digest(value),value),range(8)))
    assert len(set(paths))==1 and json.loads(Path(paths[0]).read_text())==value


def test_baseline_model_cannot_assign_compatibility_or_native_handler(tmp_path):
    from perfsage.evolution.research import validate_proposal
    store,settings,_=configured(tmp_path);build(store,settings)
    with store.db() as db:change=json.loads(db.execute('SELECT payload FROM pending LIMIT 1').fetchone()[0])
    response=dict(schema='codrax-lock-research/3',mechanism_id='wait_test',claims=['claim'],
        required_facts=['fact'],counterexamples=['counterexample'],tests=['test'],evidence_ids=['source_0'])
    value=validate_proposal(response,change)
    assert value['handler']=='requires_native_implementation' and value['applicability']==change['component_scope']
    assert value['source_evidence']==change['source_evidence']
    with pytest.raises(ValueError):validate_proposal(dict(response,handler='bionic_pi_owner_wait_chain_v1'),change)
    with pytest.raises(ValueError):validate_proposal(dict(response,evidence_ids=['invented']),change)
    with pytest.raises(ValueError):validate_proposal(dict(response,claims=[{'text':'unsupported shape'}]),change)


def test_initial_cycle_never_uses_delta_scanner(tmp_path,monkeypatch):
    from perfsage.evolution import cli
    store,settings,_=configured(tmp_path);settings['workspace']=str(store.root)
    monkeypatch.setattr(cli,'scan',lambda *a:pytest.fail('initial coverage must not run delta scan'))
    result=cli.cycle(settings)
    assert result['mode']=='initial_baseline' and result['inventory']['inventory_complete']


def test_implemented_agent_claim_without_bound_native_evaluation_rejected(tmp_path,monkeypatch):
    from perfsage.evolution import research
    from perfsage.evolution.baseline import record_agent_review
    store,settings,_=configured(tmp_path);result=build(store,settings)
    with store.db() as db:change=json.loads(db.execute('SELECT payload FROM pending LIMIT 1').fetchone()[0])
    value=dict(schema='codrax-lock-research/3',mechanism_id='wait_test',claims=['claim'],
        required_facts=['fact'],counterexamples=['counterexample'],tests=['test'],evidence_ids=['source_0'])
    proposal=research.validate_proposal(value,change)
    from perfsage.evolution.pipeline import _write_owned
    from perfsage.evolution.review import import_proposals
    path=_write_owned(store,'proposal',digest(proposal),dict(schema='codrax-mechanism-candidates/1',proposals=[proposal]))
    candidate=import_proposals(store,settings,path)['candidates'][0]['id']
    review=dict(agent='external_codex',disposition='implemented',reason='not actually validated',
                package_id='0'*64,evaluation_id='1'*64)
    with pytest.raises(ValueError):
        record_agent_review(store,result['baseline_id'],candidate,review)


def test_followup_context_uses_existing_pinned_chunks_not_new_paths(tmp_path,monkeypatch):
    from perfsage.evolution import research
    from perfsage.evolution.baseline import research_context
    store,settings,_=configured(tmp_path);result=build(store,settings)
    manifest=json.loads(Path(result['manifest']).read_text());ids=[p['packet_id'] for p in manifest['packets']]
    seen=[]
    monkeypatch.setattr(research,'research',lambda store,change,config:seen.append(change) or 'disabled')
    receipt=research_context(store,settings,result['baseline_id'],ids,'Check release and reacquire, without guessing owner.')
    assert receipt['status']=='disabled' and not receipt['implementation_complete']
    assert len(seen[0]['source_evidence'])==3 and seen[0]['component_scope'][0]['commits']==[settings['repositories'][0]['ref']]
    with pytest.raises(ValueError):research_context(store,settings,result['baseline_id'],['0'*64],'invented file')
    with pytest.raises(ValueError):research_context(store,settings,result['baseline_id'],[ids[0],ids[0]],'duplicate')
