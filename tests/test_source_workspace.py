import json
import subprocess
import shutil
from pathlib import Path

import pytest

from perfsage.evolution.source_workspace import discover,run
from perfsage.evolution.store import EvolutionStore


def git(root,*args):
    return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.PIPE).decode().strip()


def repository(path,files):
    path.mkdir(parents=True);git(path,'init');git(path,'config','user.name','fixture');git(path,'config','user.email','fixture@example.invalid')
    for name,body in files.items():
        target=path/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body,encoding='utf8')
    git(path,'add','.');git(path,'commit','-m','initial')
    return path


@pytest.fixture
def configured(tmp_path,monkeypatch):
    root=repository(tmp_path/'source',{'main.cpp':'\n'.join('int value_%d;'%i for i in range(130)),
        'README.md':'Performance behavior documentation','binary.bin':'not source','out/generated.cpp':'excluded output'})
    private=tmp_path/'private';private.mkdir()
    settings=dict(source_root=str(root),workspace=str(tmp_path/'state'),private_workspace=str(private),
        llm=dict(enabled=True,endpoint='https://model.invalid/chat/completions',model='fixture',
            daily_calls=None,daily_token_reservations=None,max_request_reservation=32000,max_output_tokens=1000,
            allowed_domains=['internal']))
    calls=[]
    monkeypatch.setenv('CODRAX_RESEARCH_API_KEY','fixture-secret')
    class Response:
        def __init__(self,payload):self.payload=payload
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):return json.dumps(self.payload).encode()
    class Opener:
        def open(self,request,**kwargs):
            prompt=json.loads(json.loads(request.data)['messages'][0]['content']);calls.append(prompt['change'])
            proposal=dict(schema='codrax-lock-research/3',mechanism_id='source_mechanism',claims=['No observable causal rule in this fixture.'],
                required_facts=['Real capture required.'],counterexamples=['Names alone are insufficient.'],tests=['Validate actual capture.'],evidence_ids=['source_0'])
            return Response(dict(choices=[dict(message=dict(content=json.dumps(proposal)))]))
    monkeypatch.setattr('urllib.request.build_opener',lambda *a:Opener())
    monkeypatch.setattr('perfsage.evolution.implementation.snapshot',lambda root:'a'*64)
    # A separate fake core preserves the real private/core isolation guard even
    # when pytest's artifact directory happens to live under the working tree.
    core=tmp_path/'core';core.mkdir()
    monkeypatch.setattr('perfsage.evolution.implementation.core_root',lambda:core)
    return root,settings,calls


def test_full_baseline_resume_freezes_commit_then_incremental(configured):
    root,settings,calls=configured;first=git(root,'rev-parse','HEAD')
    part=run(settings,limit=1)
    assert not part['research_complete'] and len(calls)==1
    assert part['chunks']['complete']==1
    (root/'main.cpp').write_text('int replacement;',encoding='utf8');git(root,'add','.');git(root,'commit','-m','changed during baseline')
    second=git(root,'rev-parse','HEAD')
    finished=run(settings)
    assert finished['research_complete'] and finished['generation']==part['generation']
    assert len(calls)==4 and {c['source_ref']['revision'] for c in calls}=={first}
    assert all(c['truncated'] is False and c['access_domain']=='internal' for c in calls)
    tasks=list((Path(settings['private_workspace'])/'agent-tasks').glob('*.json'))
    assert len(tasks)==4 and all(json.loads(p.read_text(encoding='utf8'))['runtime_extension_loader']=='not_implemented' for p in tasks)
    delta=run(settings)
    assert delta['mode']=='incremental' and delta['research_complete']
    assert len(calls)==5 and calls[-1]['source_ref']['revision']==second
    unchanged=run(settings)
    assert unchanged['generation']==delta['generation'] and len(calls)==5


def test_deletion_rename_and_dirty_are_explicit(configured):
    root,settings,calls=configured;run(settings)
    git(root,'mv','README.md','RENAMED.md');git(root,'rm','main.cpp');git(root,'commit','-m','remove and rename')
    (root/'RENAMED.md').write_text('uncommitted secret not research input',encoding='utf8')
    result=run(settings)
    assert result['research_complete'] and result['dirty_projects']==['.']
    assert all('uncommitted secret' not in c['delta'] for c in calls)
    handoff=json.loads(Path(result['handoff']).read_text(encoding='utf8'))
    assert {r['path'] for r in handoff['removed']}=={'README.md','main.cpp'}
    assert result['files']['deleted']==2


def test_failed_research_blocks_baseline_until_explicit_retry(configured,monkeypatch):
    root,settings,calls=configured
    from perfsage.evolution.research import validate_proposal
    def fail(*args,**kwargs):raise ValueError('invalid response')
    monkeypatch.setattr('perfsage.evolution.research.validate_proposal',fail)
    result=run(settings)
    assert not result['research_complete'] and result['chunks']['failed']==4
    assert len(calls)==4
    run(settings);assert len(calls)==4
    monkeypatch.setattr('perfsage.evolution.research.validate_proposal',validate_proposal)
    assert run(settings,retry_failed=True)['research_complete']
    assert len(calls)==8


def test_repo_project_list_worktree_gitfile_and_removal(tmp_path,monkeypatch):
    core=tmp_path/'core';core.mkdir()
    monkeypatch.setattr('perfsage.evolution.implementation.core_root',lambda:core)
    root=tmp_path/'repo';(root/'.repo').mkdir(parents=True)
    one=repository(root/'first',{'a.cpp':'int a;'});base=repository(tmp_path/'external',{'b.cpp':'int b;'})
    git(base,'worktree','add',str(root/'second'),'-b','worktree')
    (root/'.repo/project.list').write_text('first\nsecond\n',encoding='utf8')
    sources=discover(root)
    assert {s['relative_path'] for s in sources}=={'first','second'} and (root/'second/.git').is_file()
    settings=dict(source_root=str(root),workspace=str(tmp_path/'state'),private_workspace=str(tmp_path/'private'),llm={})
    Path(settings['private_workspace']).mkdir()
    from perfsage.evolution.source_workspace import _initialize,_generation
    store=EvolutionStore(settings['workspace']);_initialize(store);identity,_=_generation(store,root.resolve())
    with store.db(write=True) as db:db.execute("UPDATE source_generations SET state='complete' WHERE id=?",(identity,))
    (root/'.repo/project.list').write_text('first\n',encoding='utf8')
    removed=run(settings)
    assert removed['research_complete'] and removed['files']['deleted']==1
    (root/'.repo/project.list').write_text('../external\n',encoding='utf8')
    with pytest.raises(ValueError,match='escapes'):discover(root)


def test_source_error_is_not_exclusion_or_success(configured):
    root,settings,calls=configured
    (root/'invalid.cpp').write_bytes(b'\xff\xfe');git(root,'add','.');git(root,'commit','-m','non utf8')
    result=run(settings)
    assert result['state']=='inventory' and result['files']['error']==1 and not calls


def test_repo_discovery_without_project_list_and_agent_isolation(tmp_path,configured):
    root=tmp_path/'multi';(root/'.repo').mkdir(parents=True)
    repository(root/'nested'/'component',{'plain.py':'pass'})
    assert len(discover(root))==1
    source,settings,calls=configured
    settings['private_workspace']=str(source/'private');Path(settings['private_workspace']).mkdir()
    with pytest.raises(ValueError,match='separate from the source'):run(settings)
    assert not calls


def test_reserved_interrupted_call_requires_explicit_retry(configured,monkeypatch):
    root,settings,calls=configured
    original=__import__('perfsage.evolution.research',fromlist=['research']).research
    # Simulate interruption after durable reservation and before a response.
    def interrupt(store,change,model):
        from perfsage.evolution.store import digest
        identity=digest(dict(template='source-baseline-research/1',change=change,model=model['model'],endpoint=model['endpoint']))
        store.reserve(identity,100,daily_tokens=None,daily_calls=None)
        raise KeyboardInterrupt
    monkeypatch.setattr('perfsage.evolution.research.research',interrupt)
    with pytest.raises(KeyboardInterrupt):run(settings,limit=1)
    monkeypatch.setattr('perfsage.evolution.research.research',original)
    blocked=run(settings,limit=1)
    assert not blocked['research_complete'] and not calls
    finished=run(settings,retry_failed=True)
    assert finished['research_complete'] and len(calls)==4


def test_bare_mirror_full_research_and_cached_materialization(configured,tmp_path):
    root,settings,calls=configured;bare=tmp_path/'mirror.git'
    # Construct a genuine bare object store without Windows/MSYS file transport;
    # the test concerns native Git bare discovery, not Git clone's shell helper.
    shutil.copytree(root/'.git',bare);git(bare,'config','core.bare','true')
    settings['source_root']=str(bare)
    from perfsage.evolution.source_workspace import materialize
    assert discover(bare)[0]['bare'] is True
    head=git(bare,'rev-parse','HEAD')
    receipt=materialize(settings)
    assert receipt['downloaded_blobs']==0 and receipt['source_refs_updated'] is False
    result=run(settings)
    assert result['research_complete'] and len(calls)==4
    assert git(bare,'rev-parse','HEAD')==head


def test_opt_in_materialization_requests_only_missing_selected_blobs(configured,monkeypatch):
    root,settings,calls=configured
    from perfsage.evolution import source_workspace as module
    original=module.git;blob=git(root,'rev-parse','HEAD:main.cpp');fetches=[]
    def controlled(repo,*args,**kwargs):
        value=original(repo,*args,**kwargs)
        if '--batch-all-objects' in args and not fetches:
            return b'\n'.join(line for line in value.splitlines() if not line.startswith(blob.encode()))+b'\n'
        return value
    monkeypatch.setattr(module,'git',controlled)
    monkeypatch.setattr(module,'_fetch_blobs',lambda repo,blobs:fetches.append(list(blobs)))
    receipt=module.materialize(settings)
    assert receipt['downloaded_blobs']==1 and len(fetches)==1
    assert fetches[0]==[blob]
    assert not calls


def test_promisor_fetch_uses_stdin_and_no_commit_negotiation(monkeypatch):
    from perfsage.evolution.source_workspace import _fetch_blobs
    seen=[]
    monkeypatch.setattr(subprocess,'run',lambda argv,**kw:seen.append((argv,kw)))
    _fetch_blobs('/fixture',['a'*40,'b'*40])
    args,kw=seen[0]
    assert 'fetch.negotiationAlgorithm=noop' in args and '--stdin' in args and '--filter=blob:none' in args
    assert '--no-write-fetch-head' in args and '--no-tags' in args
    assert 'a'*40 not in args and kw['input']==('a'*40+'\n'+'b'*40+'\n').encode()


def test_download_failure_is_persisted_redacted_and_resumable(configured,monkeypatch):
    from perfsage.evolution import source_workspace as module
    root,settings,calls=configured
    monkeypatch.setattr(module,'_local_blobs',lambda repo:set())
    def fail(repo,blobs):raise subprocess.CalledProcessError(1,['git'],stderr=b'fatal: bad revision\nhttps://user:secret@example.invalid/repo?token=secret\nAuthorization: Bearer secret')
    monkeypatch.setattr(module,'_fetch_blobs',fail)
    with pytest.raises(module.SourceMaterializationError) as caught:module.materialize(settings)
    error=caught.value.receipt
    assert error['state']=='source_materialization_failed' and 'bad revision' in error['diagnostic']
    assert 'secret' not in error['diagnostic'] and Path(error['receipt']).is_file() and not calls
    store=EvolutionStore(settings['workspace'])
    with store.db() as db:assert db.execute('SELECT state FROM source_generations').fetchone()[0]=='inventory'
