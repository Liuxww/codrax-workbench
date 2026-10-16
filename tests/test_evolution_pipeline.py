import json
from pathlib import Path
import subprocess
from copy import deepcopy
import pytest
from perfsage.evolution.store import EvolutionStore,digest
from perfsage.evolution import pipeline,packages
from perfsage.evolution.applicability import matches,CapabilityBinding

REPO='https://android.googlesource.com/platform/art'


def test_component_label_does_not_turn_art_source_into_oh_ffrt_capability(tmp_path,monkeypatch):
    store,settings,path,proposal,_,_=setup(tmp_path,monkeypatch)
    proposal['handler']='oh_ffrt_lock_context_v1'
    proposal['applicability'][0].update(component='oh.ffrt',capture={'tid_namespace':'linux_tid','task_identity':'process_scoped_gid'})
    path.write_text(json.dumps(dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])),encoding='utf8')
    with pytest.raises(ValueError,match='producer repository'):pipeline.stage(store,settings,path)


def test_oh_ffrt_package_requires_full_gid_capture_and_versions_remain_exact(tmp_path,monkeypatch):
    store,settings,path,proposal,_,_=setup(tmp_path,monkeypatch)
    repository='https://github.com/openharmony/resourceschedule_ffrt.git'
    settings['repositories'][0]['url']=repository
    proposal['source_evidence'][0]['repository']=repository
    proposal['handler']='oh_ffrt_lock_context_v1'
    proposal['applicability'][0].update(component='oh.ffrt',repository=repository,
        capture={'tid_namespace':'linux_tid','task_identity':'process_scoped_gid'})
    path.write_text(json.dumps(dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])),encoding='utf8')
    staged=pipeline.stage(store,settings,path)['stages'][0]
    package=packages.get(store,'capability_packages',staged['package_id'])
    assert package['abi']=={'public_lifecycle_task_lock_context':1}
    scope=proposal['applicability'][0]
    build=dict(schema='codrax-component-build/1',components=[dict(component='oh.ffrt',repository=repository,
        commit=scope['commits'][0],capture=scope['capture'],mapping_evidence='fixture-only-build')])
    assert matches(package['applicability'],build)['eligible']
    build['components'][0]['capture']={'tid_namespace':'linux_tid'}
    assert not matches(package['applicability'],build)['eligible']
    build['components'][0]['capture']=scope['capture'];build['components'][0]['commit']='0'*40
    assert not matches(package['applicability'],build)['eligible']


def setup(tmp_path,monkeypatch):
    repo=tmp_path/'repo';repo.mkdir()
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,text=True).strip()
    git('init');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
    (repo/'monitor.cc').write_text('void wait(){ ATraceBegin("monitor contention"); }\n',encoding='utf8')
    git('add','.');git('commit','-m','frozen source fixture');git('remote','add','origin',REPO)
    commit=git('rev-parse','HEAD');blob=git('rev-parse','HEAD:monitor.cc')
    core=tmp_path/'core';(core/'src').mkdir(parents=True);(core/'native').mkdir()
    monkeypatch.setattr(pipeline,'core_root',lambda:core)
    binary=tmp_path/'kernel.dll';binary.write_bytes(b'fixture native bytes, not an executable')
    acceptance=tmp_path/'acceptance.py';acceptance.write_text('frozen expectations',encoding='utf8')
    checks=[dict(role=role,argv=['trusted-check','{kernel}','{result}',role],inputs=[str(acceptance)])
            for role in ('behavior','counterexample','performance')]
    settings=dict(repositories=[dict(id='aosp-art',url=REPO,path=str(repo),ref=commit,include=['monitor.cc'],access_domain='public')],
        public_pipeline=dict(native_library=str(binary),checks=checks),release_approvers=['operator'])
    proposal=dict(mechanism_id='public.art.lock',handler=pipeline.HANDLER,
        source_evidence=[dict(repository=REPO,commit=commit,blob=blob,path='monitor.cc',line_range='1-1',exact_excerpt=(repo/'monitor.cc').read_text().strip())],
        claims=['fixture claim'],required_facts=['actual_wait_intervals'],
        applicability=[dict(component='aosp.art',repository=REPO,commits=[commit],capture=dict(tid_namespace='linux_tid'))])
    path=tmp_path/'proposal.json';path.write_text(json.dumps(dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])),encoding='utf8')
    store=EvolutionStore(tmp_path/'state');calls=[]
    def check(argv,cwd,log,timeout):
        calls.append(argv);kernel,result,role=argv[1:]
        log.write_bytes(b'operator command fixture')
        Path(result).write_text(json.dumps(dict(schema='codrax-lock-capability-check/1',role=role,
            kernel_digest=pipeline.file_digest(Path(kernel)),status='passed')),encoding='utf8')
        return dict(exit_code=0,resource_limit_hit=False,log_digest=pipeline.file_digest(log))
    monkeypatch.setattr(pipeline,'_check',check)
    return store,settings,path,proposal,calls,acceptance


def test_source_to_package_evaluation_approval_resolution_and_rollback(tmp_path,monkeypatch):
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    staged=pipeline.stage(store,settings,path)['stages'][0];identity=staged['package_id']
    result=pipeline.evaluate(store,settings,identity)
    assert result['status']=='passed' and not result['production_quality_accepted']
    assert len(calls)==3
    assert pipeline.evaluate(store,settings,identity)['reused'] and len(calls)==3
    assert pipeline.stage(store,settings,path)['stages'][0]['package_id']==identity
    with pytest.raises(ValueError,match='not approved'):packages.activate(store,settings,identity,'operator','staging',0)
    with pytest.raises(ValueError,match='authorized'):packages.approve(store,settings,identity,result['evaluation_id'],'model','staging')
    with pytest.raises(ValueError,match='independent'):packages.approve(store,settings,identity,result['evaluation_id'],'operator','production')
    packages.approve(store,settings,identity,result['evaluation_id'],'operator','staging')
    assert packages.activate(store,settings,identity,'operator','staging',0)['generation']==1
    component=proposal['applicability'][0]
    build=dict(schema='codrax-component-build/1',components=[dict(component='aosp.art',repository=REPO,
        commit=component['commits'][0],capture=dict(tid_namespace='linux_tid'),mapping_evidence='fixture-build-manifest')])
    assert packages.resolve(store,'staging',build)['eligible']
    unknown=deepcopy(build);unknown['components'][0]['commit']='f'*40
    assert not packages.resolve(store,'staging',unknown)['eligible']
    assert not packages.resolve(store,'staging',None)['eligible']
    with pytest.raises(ValueError,match='changed'):packages.activate(store,settings,None,'operator','staging',0)
    packages.activate(store,settings,None,'operator','staging',1)
    assert packages.resolve(store,'staging',build)['reason']=='no_approved_package'
    readonly=EvolutionStore(store.root,readonly=True)
    assert packages.head(readonly,'staging')['generation']==2
    with pytest.raises(ValueError,match='read-only'):
        with readonly.db(write=True):pass


@pytest.mark.parametrize('change',['acceptance','command','core','artifact'])
def test_modified_inputs_invalidate_evaluation_not_regenerate_expectations(tmp_path,monkeypatch,change):
    store,settings,path,proposal,calls,acceptance=setup(tmp_path,monkeypatch)
    identity=pipeline.stage(store,settings,path)['stages'][0]['package_id']
    if change=='acceptance':acceptance.write_text('different answer')
    elif change=='command':settings['public_pipeline']['checks'][0]['argv'][0]='different-command'
    elif change=='core':
        package=packages.get(store,'capability_packages',identity)
        directory=store.root/package['candidate_root']/'src';directory.mkdir(exist_ok=True)
        (directory/'changed.py').write_text('changed')
    else:
        package=packages.get(store,'capability_packages',identity)
        (store.root/package['artifacts'][0]['object_key']).write_bytes(b'tampered')
    with pytest.raises(ValueError):pipeline.evaluate(store,settings,identity)
    assert calls==[]


def test_concurrent_live_checkout_change_does_not_change_frozen_candidate(tmp_path,monkeypatch):
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    identity=pipeline.stage(store,settings,path)['stages'][0]['package_id']
    (pipeline.core_root()/'src'/'other_window.py').write_text('unrelated live development')
    assert pipeline.evaluate(store,settings,identity)['status']=='passed'


def test_unknown_handler_is_handoff_not_executed_code(tmp_path,monkeypatch):
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    proposal['handler']='new_unimplemented_mechanism'
    path.write_text(json.dumps(dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])))
    value=pipeline.stage(store,settings,path)['stages'][0]
    assert value['state']=='requires_reviewed_native_handler' and 'package_id' not in value and not calls


@pytest.mark.parametrize('variation',['missing','wrong_repo','new_commit','missing_proof','guest','duplicate'])
def test_component_scope_never_assumes_latest_or_guest_tid_compatibility(variation):
    scope=[dict(component='aosp.art',repository=REPO,commits=['a'*40],capture=dict(tid_namespace='linux_tid'))]
    row=dict(component='aosp.art',repository=REPO,commit='a'*40,capture=dict(tid_namespace='linux_tid'),mapping_evidence='fixture')
    rows=[row]
    if variation=='missing':rows=[]
    elif variation=='wrong_repo':row['repository']='vendor/repo'
    elif variation=='new_commit':row['commit']='b'*40
    elif variation=='missing_proof':row.pop('mapping_evidence')
    elif variation=='guest':row['capture']['tid_namespace']='guest_tid_unmapped'
    else:rows.append(dict(row))
    assert not matches(scope,dict(schema='codrax-component-build/1',components=rows))['eligible']


def test_actual_native_composition_respects_binding_and_generation():
    from test_lock_wait_chain import raw_lock
    from perfsage.analysis.public_lifecycle import context
    from perfsage.fact_query_index import FactQueryIndex
    from perfsage.interval_ops import native_library
    raw=raw_lock();raw['_fact_query_index']=FactQueryIndex()
    denied=CapabilityBinding('package',pipeline.HANDLER,'',False,'component_unknown',1)
    raw['_evolution_binding']=denied
    assert not context(raw).query(10,0,20_000_000)['records']
    allowed=CapabilityBinding('package',pipeline.HANDLER,native_library()._codrax_artifact_digest,True,'exact_component_revision_and_capture',2)
    raw['_evolution_binding']=allowed
    assert context(raw).query(10,0,20_000_000)['records'][0]['family']=='lock'
    raw['_evolution_binding']=CapabilityBinding('package',pipeline.HANDLER,'0'*64,True,'exact',3)
    assert not context(raw).query(10,0,20_000_000)['records']
    raw['_evolution_binding']={'eligible':True}
    with pytest.raises(ValueError,match='trusted'):context(raw)


def test_watch_cycle_consumes_frozen_model_proposal_without_second_manual_import(tmp_path,monkeypatch):
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    proposal['schema']='codrax-mechanism-proposal/2'
    assert store.reserve('model-result',1,daily_calls=1,daily_tokens=1)
    store.finish('model-result','candidate',{'candidate':proposal})
    value=pipeline.cycle(store,settings)
    assert value['evaluated'][0]['status']=='passed' and len(calls)==3
    assert pipeline.cycle(store,settings)['state']=='awaiting_structured_proposal'


def test_runtime_snapshot_is_frozen_and_cache_identity_follows_it(tmp_path,monkeypatch):
    from perfsage.evolution.runtime import for_source,analysis_identity,query_identity
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    identity=pipeline.stage(store,settings,path)['stages'][0]['package_id']
    evaluation=pipeline.evaluate(store,settings,identity)
    packages.approve(store,settings,identity,evaluation['evaluation_id'],'operator','staging')
    packages.activate(store,settings,identity,'operator','staging',0)
    build=dict(schema='codrax-component-build/1',components=[dict(component='aosp.art',repository=REPO,
        commit=proposal['applicability'][0]['commits'][0],mapping_evidence='fixture build manifest',capture=dict(tid_namespace='linux_tid'))])
    settings.update(component_builds={'weekly-1':build},source_builds={'a'*64:'weekly-1'})
    frozen=packages.freeze(store,settings,'staging')
    monkeypatch.setenv('PERFSAGE_EVOLUTION_SNAPSHOT',frozen['path'])
    assert for_source({'_evolution_source_key':'a'*64}) is not None
    assert for_source({'_evolution_source_key':'a'*64}).eligible
    assert not for_source({'build_id':'weekly-1'}).eligible # no user JSON compatibility override
    version=query_identity(['query/1'])
    packages.activate(store,settings,None,'operator','staging',1)
    assert for_source({'_evolution_source_key':'a'*64}).eligible # running jobs retain old approved view
    rollback=packages.freeze(store,settings,'staging')
    monkeypatch.setenv('PERFSAGE_EVOLUTION_SNAPSHOT',rollback['path'])
    assert not for_source({'_evolution_source_key':'a'*64}).eligible
    assert query_identity(['query/1'])!=version
    monkeypatch.delenv('PERFSAGE_EVOLUTION_SNAPSHOT')
    monkeypatch.delenv('PERFSAGE_EVOLUTION_CONFIG',raising=False)
    assert analysis_identity() is None and query_identity(['query/1'])==['query/1']


def test_model_version_two_cannot_widen_host_scope():
    from perfsage.evolution.research import validate_proposal
    change=dict(source_ref={'repository':'aosp-art'},source_evidence=[{'literal':'frozen'}],
        component_scope=[{'component':'aosp.art','commits':['a'*40]}],available_handlers=[pipeline.HANDLER])
    proposal=dict(schema='codrax-mechanism-proposal/2',mechanism_id='lock_wait',claims=['candidate'],
        required_facts=['fact'],counterexamples=['negative'],tests=['test'],source_refs=[change['source_ref']],
        source_evidence=change['source_evidence'],applicability=change['component_scope'],handler=pipeline.HANDLER)
    assert validate_proposal(proposal,change)==proposal
    for field,value in [('applicability',[]),('source_evidence',[]),('handler','execute_shell')]:
        with pytest.raises(ValueError):validate_proposal(dict(proposal,**{field:value}),change)


def test_compact_hydration_preserves_and_removes_host_binding():
    from perfsage.trace_pipeline_vnext import _hydrate_query_facts
    raw={'_evolution_source_key':'a'*64,'_evolution_binding':CapabilityBinding('p',pipeline.HANDLER,'',False,'unknown',1)}
    queries=[dict(thread_id=10,start_time_us=0,end_time_us=1)]
    reader=lambda raw,coverage:dict(states={},functions={})
    first=_hydrate_query_facts(raw,queries,reader=reader)
    assert first['_evolution_source_key']=='a'*64 and first['_evolution_binding']==raw['_evolution_binding']
    raw.pop('_evolution_binding');raw.pop('_evolution_source_key')
    reused=_hydrate_query_facts(raw,queries,reader=reader)
    assert '_evolution_binding' not in reused and '_evolution_source_key' not in reused


def test_task_and_window_identities_include_frozen_view(tmp_path,monkeypatch):
    from perfsage.vnext.engine import _analysis_fingerprint
    from perfsage.vnext.window_tasks import _engine_revision
    monkeypatch.delenv('PERFSAGE_EVOLUTION_SNAPSHOT',raising=False)
    monkeypatch.delenv('PERFSAGE_EVOLUTION_CONFIG',raising=False)
    manifest=dict(sources=[],config={})
    plain=_analysis_fingerprint(manifest,'cpp');window=_engine_revision()
    store=EvolutionStore(tmp_path/'registry')
    frozen=packages.freeze(store,{},'staging')
    monkeypatch.setenv('PERFSAGE_EVOLUTION_SNAPSHOT',frozen['path'])
    assert _analysis_fingerprint(manifest,'cpp')!=plain
    assert _engine_revision()!=window


def test_art_cc_files_and_atrace_produce_frozen_evidence_packets(tmp_path,monkeypatch):
    from perfsage.evolution.scanner import scan
    from perfsage.evolution.review import SourceVerifier
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    source=settings['repositories'][0]
    source.update(component='aosp.art',capture_requirements={'tid_namespace':'linux_tid'},available_handlers=[pipeline.HANDLER])
    first=scan(store,source,{})
    assert first['indexed']==1 and first['research']=={'queued':1}
    change=json.loads(store.pending_export()[0]['payload'])
    assert change['component_scope'][0]['commits']==[source['ref']]
    assert SourceVerifier(settings).verify(change['source_evidence'][0])['status']=='source_verified'
    assert scan(store,source,{})['indexed']==0


def test_external_quality_gate_is_authorized_and_bound_not_a_model_pass_flag(tmp_path,monkeypatch):
    store,settings,path,proposal,calls,_=setup(tmp_path,monkeypatch)
    identity=pipeline.stage(store,settings,path)['stages'][0]['package_id'];evaluation=pipeline.evaluate(store,settings,identity)
    package=packages.get(store,'capability_packages',identity)
    report=dict(schema='codrax-independent-quality/1',package_id=identity,evaluation_id=evaluation['evaluation_id'],
        kernel_digest=package['artifacts'][0]['sha256'],core_snapshot=package['core_snapshot'],
        holdout_manifest_sha256='1'*64,ground_truth_sha256='2'*64,developer_corpus_sha256='3'*64,
        disjointness_evidence_sha256='4'*64,verdict='accepted',limitations=['synthetic fixture, not actual independent device ground truth'])
    with pytest.raises(ValueError,match='unauthorized'):packages.record_quality(store,settings,identity,evaluation['evaluation_id'],'model',report)
    settings['quality_reviewers']=['quality-operator']
    with pytest.raises(ValueError,match='bound'):packages.record_quality(store,settings,identity,evaluation['evaluation_id'],'quality-operator',dict(report,kernel_digest='0'*64))
    with pytest.raises(ValueError,match='independent'):packages.record_quality(store,settings,identity,evaluation['evaluation_id'],'quality-operator',dict(report,holdout_manifest_sha256='3'*64))
    accepted=packages.record_quality(store,settings,identity,evaluation['evaluation_id'],'quality-operator',report)
    assert not accepted['automatic_truth_validation']
    packages.approve(store,settings,identity,evaluation['evaluation_id'],'operator','production')
    assert packages.activate(store,settings,identity,'operator','production',0)['generation']==1
