"""Real model / real upstream source corpus acceptance, NOT whole-OS coverage.

Local test repositories contain a deliberately small selected source tree whose blobs are
identical to pinned upstream objects. Test-only commits never modify mirrors.
Credentials stay in the parent/child environment and never enter artifacts.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.evolution.store import EvolutionStore,digest
from perfsage.evolution.pipeline import _write_owned
from perfsage.config import Settings


def git(path,*args,input=None):
    env=dict(os.environ,GIT_NO_LAZY_FETCH='1',GIT_NO_REPLACE_OBJECTS='1',GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git','-C',str(path),*args],input=input,stderr=subprocess.PIPE,env=env).decode().strip()


def clone_corpus(destination,mirror,paths):
    subprocess.run(['git','init',destination.as_posix()],check=True,
        stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    upstream=git(mirror,'rev-parse','HEAD');proof=[]
    git(destination,'config','user.name','Codrax validation');git(destination,'config','user.email','validation@example.invalid')
    git(destination,'config','commit.gpgsign','false')
    git(destination,'remote','add','origin',git(mirror,'remote','get-url','origin'))
    git(destination,'read-tree','--empty')
    for name in paths:
        blob=git(mirror,'rev-parse',upstream+':'+name)
        raw=subprocess.check_output(['git','-C',str(mirror),'cat-file','blob',blob],
            env=dict(os.environ,GIT_NO_LAZY_FETCH='1'),stderr=subprocess.PIPE)
        assert git(destination,'hash-object','-w','--stdin',input=raw)==blob
        git(destination,'update-index','--add','--cacheinfo','100644,'+blob+','+name)
        proof.append(dict(upstream_commit=upstream,upstream_repository=git(mirror,'remote','get-url','origin'),
            path=name,blob=blob,selection='complete file, not truncated'))
    tree=git(destination,'write-tree')
    commit=git(destination,'commit-tree',tree,input=b'Isolated selected-source validation corpus, not an upstream release\n')
    git(destination,'update-ref','refs/heads/codrax-live-corpus',commit)
    git(destination,'symbolic-ref','HEAD','refs/heads/codrax-live-corpus');git(destination,'checkout-index','-a')
    for row in proof:assert git(destination,'rev-parse','HEAD:'+row['path'])==row['blob']
    return dict(corpus_commit=commit,upstream_provenance=proof)


def call(store,config,phase,*flags):
    command=[sys.executable,str(ROOT/'scripts/research_source_workspace.py'),'--config',str(config)]+list(flags)
    print(json.dumps(dict(phase=phase,command_entry=Path(command[1]).name)),flush=True)
    # stderr contains only structured progress, never credentials/model payloads.
    process=subprocess.run(command,stdout=subprocess.PIPE,text=True)
    if process.returncode not in (0,2):raise RuntimeError('live entry failed: '+phase)
    result=json.loads(process.stdout)
    _write_owned(store,'phases',digest(dict(phase=phase,result=result)),dict(phase=phase,result=result))
    print(json.dumps(dict(phase=phase,result=result),ensure_ascii=False),flush=True)
    return result


def stats(workspace):
    store=EvolutionStore(workspace)
    with store.db() as db:
        usages=[json.loads(r[0]).get('usage') for r in db.execute("SELECT payload FROM research WHERE payload IS NOT NULL")]
        return dict(calls=db.execute('SELECT COUNT(*) FROM research').fetchone()[0],
            outcomes={r[0]:r[1] for r in db.execute('SELECT status,COUNT(*) FROM research GROUP BY status')},
            reported_total_tokens=sum(u for u in usages if type(u) is int),
            tasks=db.execute('SELECT COUNT(*) FROM implementation_tasks').fetchone()[0])


def validate_tasks(workspace):
    store=EvolutionStore(workspace)
    with store.db() as db:rows=list(db.execute("SELECT task,candidate FROM source_chunks WHERE state='complete'"))
    for row in rows:
        task=json.loads(Path(row['task']).read_text(encoding='utf8'))
        assert task['candidate_id']==row['candidate'] and not task['release_approved']
        assert all(e['status']=='source_verified' for e in task['source_review']['evidence'])
        assert task['runtime_extension_loader']=='not_implemented'
    return len(rows)


def verify_content_increment(root,output,config):
    """Controlled comment-only edit in owned fixture, not an upstream release."""
    project=root/'multi/oh-runtime';path='ecmascript/runtime_lock.h'
    before=git(project,'rev-parse','HEAD');aosp=git(root/'multi/aosp-bionic','rev-parse','HEAD')
    assert git(project,'symbolic-ref','--short','HEAD')=='codrax-live-corpus'
    assert not git(project,'status','--porcelain')
    original=git(project,'show','HEAD:'+path)
    marker='#define ECMASCRIPT_RUNTIME_LOCK_H'
    assert marker in original
    changed=original.replace(marker,marker+' // controlled acceptance delta, not upstream',1)+'\n'
    blob=git(project,'hash-object','-w','--stdin',input=changed.encode())
    git(project,'update-index','--cacheinfo','100644,'+blob+','+path)
    tree=git(project,'write-tree');commit=git(project,'commit-tree',tree,'-p',before,
        input=b'Controlled comment-only content increment for live acceptance\n')
    git(project,'update-ref','HEAD',commit);git(project,'checkout-index','-f','--',path)
    count=stats(root/'multi-state')['calls']
    result=call(output,config,'repo_changed_oh_body_unchanged_aosp')
    assert result['mode']=='incremental' and result['research_complete']
    assert result['files']=={'inventoried':1} and result['chunks']=={'complete':1}
    assert stats(root/'multi-state')['calls']==count+1
    assert git(root/'multi/aosp-bionic','rev-parse','HEAD')==aosp
    count=stats(root/'multi-state')['calls'];call(output,config,'repo_content_increment_repeat_no_call')
    assert stats(root/'multi-state')['calls']==count
    return dict(before=before,after=commit,changed_path=path,new_blob=blob,
        change_kind='controlled non-functional comment in isolated fixture; NOT an upstream change',
        aosp_commit_unchanged=aosp,extra_model_calls=1)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',required=True,type=Path)
    args=parser.parse_args();root=args.root.resolve()
    root.mkdir(exist_ok=True,parents=True)
    if any(root.iterdir()):raise ValueError('fresh isolated root required')
    configured=Settings.from_file(ROOT/'config/perfsage.local.json')
    if not configured.model_endpoint or not configured.model_api_key:raise ValueError('current model is not configured')
    endpoint=configured.model_endpoint.rstrip('/')
    if not endpoint.endswith('/chat/completions'):endpoint+='/chat/completions'
    os.environ['CODRAX_LIVE_RESEARCH_KEY']=configured.model_api_key
    model=dict(endpoint=endpoint,model=configured.model_name,api_key_env='CODRAX_LIVE_RESEARCH_KEY',
        thinking=configured.model_thinking,timeout_seconds=configured.model_timeout_seconds)
    output=EvolutionStore(root/'receipts')
    oh_mirror=ROOT/'outputs/lock-baseline-sources-20261016/oh-runtime.git'
    aosp_mirror=ROOT/'outputs/lock-baseline-sources-20261016/aosp-bionic.git'
    oh_paths=['ecmascript/runtime_lock.h','ecmascript/runtime_lock.cpp']
    single=root/'single';proof=clone_corpus(single,oh_mirror,oh_paths)
    workspace=root/'single-state'
    config=_write_owned(output,'configs',digest('single'),dict(source_root=str(single),workspace=str(workspace),llm=model))
    partial=call(output,config,'single_initial_pause','--limit','1')
    assert not partial['research_complete'] and partial['chunks'].get('complete')==1
    before=stats(workspace)['calls']
    # A controlled Git rename while the old baseline is incomplete tests pinning.
    git(single,'mv',oh_paths[1],'ecmascript/runtime_lock_review.cpp');git(single,'commit','-m','Controlled rename for incremental acceptance; source bytes unchanged')
    resumed=call(output,config,'single_resume_frozen_commit')
    assert resumed['research_complete'] and resumed['generation']==partial['generation']
    assert stats(workspace)['calls']==before+1
    incremental=call(output,config,'single_git_incremental_rename')
    assert incremental['mode']=='incremental' and incremental['research_complete']
    assert incremental['files']['deleted']==1
    before=stats(workspace)['calls'];unchanged=call(output,config,'single_no_change_no_model_call')
    assert unchanged['research_complete'] and stats(workspace)['calls']==before
    multi=root/'multi';(multi/'.repo').mkdir(parents=True)
    oh_proof=clone_corpus(multi/'oh-runtime',oh_mirror,oh_paths)
    aosp_proof=clone_corpus(multi/'aosp-bionic',aosp_mirror,['libc/bionic/pthread_mutex.cpp'])
    (multi/'.repo/project.list').write_text('aosp-bionic\noh-runtime\n',encoding='utf8')
    multi_workspace=root/'multi-state'
    config2=_write_owned(output,'configs',digest('multi'),dict(source_root=str(multi),workspace=str(multi_workspace),llm=model))
    multi_partial=call(output,config2,'repo_initial_pause','--limit','1')
    assert not multi_partial['research_complete']
    completed=call(output,config2,'repo_resume_to_full_selected_corpus')
    if not completed['research_complete']:
        completed=call(output,config2,'repo_explicit_retry_recorded_failures','--retry-failed')
    assert completed['research_complete'] and len(completed['commits'])==2
    before=stats(multi_workspace)['calls'];call(output,config2,'repo_no_change_no_model_call')
    assert stats(multi_workspace)['calls']==before
    content_increment=verify_content_increment(root,output,config2)
    report=dict(schema='codrax-source-live-acceptance/1',scope='selected complete real upstream files; NOT full AOSP/OpenHarmony repositories',
        single_provenance=proof,multi_provenance=[oh_proof,aosp_proof],single=stats(workspace),multi=stats(multi_workspace),
        content_increment=content_increment,
        verified_task_files=validate_tasks(workspace)+validate_tasks(multi_workspace),
        checks=['single Git baseline/pause/resume','commit pin across controlled HEAD rename','Git rename increment with deletion record',
            'repo multi-project baseline/resume','unchanged commits cost no additional calls','source-verified Agent task files'],
        model=configured.model_name,model_responses='real, not mocked',runtime_implementation_or_release=False)
    path=_write_owned(output,'report',digest(report),report)
    print(json.dumps(dict(report=path,result=report),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
