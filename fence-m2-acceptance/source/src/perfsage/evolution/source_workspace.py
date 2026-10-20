"""Resumable, commit-pinned whole-source research; never modifies source trees.

Git objects, not mutable checkout contents, are the authority. SQLite stores the
coverage inventory so a large repo workspace does not become a giant JSON task.
Research and provenance verification reuse the existing offline pipeline.
"""
import json
import hashlib
import os
from pathlib import Path, PurePosixPath
import subprocess
import re
from urllib.parse import urlsplit

from .scanner import git
from .store import EvolutionStore, digest
from .pipeline import _write_owned

SOURCE_SUFFIXES=frozenset(('.c','.cc','.cpp','.cxx','.h','.hh','.hpp','.hxx',
    '.java','.kt','.rs','.go','.py','.js','.jsx','.ts','.tsx','.ets','.m','.mm',
    '.s','.asm','.md','.rst','.txt','.xml','.json','.yaml','.yml','.gn','.gni',
    '.cmake','.gradle','.sh','.aidl','.idl','.proto','.toml','.cfg','.ini',
    '.inl','.inc','.def','.ipp','.tpp','.ixx','.cu','.cuh','.swift','.dart',
    '.html','.htm','.css','.scss','.less','.vue','.svelte','.qml','.qrc',
    '.qss','.lua','.rb','.php','.cs','.zig','.mk','.bp','.bzl','.bazel','.ps1','.bat'))
EXCLUDED_DIRS=frozenset(('.git','.repo','node_modules','vendor-cache','build','out',
    'dist','.venv','venv','__pycache__','.cache'))
POLICY='whole-source/1-utf8-64-lines'


def discover(root):
    root=Path(root).resolve()
    if not root.is_dir():raise ValueError('source root must be an existing directory')
    candidates=[]
    if (root/'.repo').is_dir():
        listing=root/'.repo/project.list'
        if listing.is_file():
            for value in listing.read_text(encoding='utf8').splitlines():
                path=(root/value).resolve()
                if not value or (path!=root and root not in path.parents):raise ValueError('repo project escapes source root')
                candidates.append(path)
        else:
            for location,dirs,_ in os.walk(str(root),followlinks=False):
                path=Path(location)
                if (path/'.git').exists():candidates.append(path);dirs[:]=[]
                else:dirs[:]=[d for d in dirs if d not in ('.git','.repo') and not (path/d).is_symlink()]
    elif (root/'.git').exists():candidates=[root]
    elif (root/'HEAD').is_file() and (root/'objects').is_dir():candidates=[root]
    else:raise ValueError('expected a Git checkout or repo workspace (.repo)')
    sources=[]
    for path in sorted(set(candidates)):
        if not path.is_dir() or (path!=root and root not in path.parents):raise ValueError('invalid source project')
        bare=git(path,'rev-parse','--is-bare-repository').decode().strip()=='true'
        actual=Path(git(path,'rev-parse','--absolute-git-dir' if bare else '--show-toplevel').decode().strip()).resolve()
        if actual!=path:raise ValueError('project is not a Git worktree root')
        commit=git(path,'rev-parse','--verify','HEAD^{commit}').decode().strip()
        relative=path.relative_to(root).as_posix();identity='source_'+digest(relative)[:20]
        try:url=git(path,'remote','get-url','origin').decode().strip()
        except subprocess.CalledProcessError:url=identity
        if '@' in url or urlsplit(url).username or urlsplit(url).password or '?' in url or '#' in url:url=identity
        dirty=b'' if bare else git(path,'-c','core.fsmonitor=false','status','--porcelain=v1','--ignore-submodules=all','-z',maximum=32*1024*1024)
        sources.append(dict(id=identity,path=str(path),relative_path=relative,url=url,ref=commit,
            access_domain='internal',bare=bare,dirty=bool(dirty),dirty_status_sha256=hashlib.sha256(dirty).hexdigest()))
    if not sources:raise ValueError('no Git projects discovered')
    return sources


def _initialize(store):
    with store.db(write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS source_generations(id TEXT PRIMARY KEY,payload TEXT,state TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS source_files(generation TEXT,repo TEXT,path TEXT,blob TEXT,state TEXT,reason TEXT,PRIMARY KEY(generation,repo,path))')
        db.execute('CREATE TABLE IF NOT EXISTS source_chunks(generation TEXT,id TEXT,payload TEXT,state TEXT,candidate TEXT,task TEXT,PRIMARY KEY(generation,id))')


def _generation(store,root):
    with store.db() as db:
        active=db.execute("SELECT id,payload FROM source_generations WHERE state!='complete' ORDER BY rowid LIMIT 1").fetchone()
        previous=db.execute("SELECT id,payload FROM source_generations WHERE state='complete' ORDER BY rowid DESC LIMIT 1").fetchone()
    if active:
        payload=json.loads(active['payload'])
        if payload['root']!=str(root):raise ValueError('workspace belongs to another source root')
        return active['id'],payload
    sources=discover(root)
    prior=json.loads(previous['payload']) if previous else None
    if prior and prior['root']!=str(root):raise ValueError('workspace belongs to another source root')
    commits={s['id']:s['ref'] for s in sources}
    if prior and prior['commits']==commits and prior['policy']==POLICY:return previous['id'],None
    incremental=prior is not None and prior['policy']==POLICY
    value=dict(schema='codrax-source-generation/1',root=str(root),policy=POLICY,
        mode='incremental' if incremental else 'initial',parent=previous['id'] if previous else None,
        sources=sources,commits=commits,previous_sources=prior['sources'] if incremental else [])
    identity=digest(value)
    with store.db(write=True) as db:db.execute('INSERT INTO source_generations VALUES(?,?,?)',
        (identity,json.dumps(value,ensure_ascii=False),'inventory'))
    return identity,value


def _tree(source,revision):
    entries={}
    for item in git(source['path'],'ls-tree','-r','-z',revision,maximum=256*1024*1024).split(b'\0'):
        if not item:continue
        meta,name=item.split(b'\t',1);mode,kind,blob=meta.decode().split()
        entries[name.decode('utf8')]=(mode,kind,blob)
    return entries


def _selected(path):
    parts=PurePosixPath(path).parts
    if any(p in EXCLUDED_DIRS for p in parts[:-1]):return False
    return PurePosixPath(path).suffix.lower() in SOURCE_SUFFIXES or parts[-1] in ('Makefile','CMakeLists.txt','BUILD','Kconfig')


def _inventory(store,identity,value,progress):
    old={s['id']:s for s in value['previous_sources']}
    present={s['id'] for s in value['sources']}
    for source in value['sources']:
        progress(dict(stage='inventory',repository=source['id'],commit=source['ref']))
        entries=_tree(source,source['ref']);prior=old.get(source['id']);before={}
        if prior and value['mode']=='incremental':
            # Explicit Git diff works across non-ancestor/rebased commits too.
            names=git(source['path'],'diff','--name-only','-z','--no-renames',prior['ref'],source['ref'],'--',maximum=256*1024*1024)
            changed={n.decode('utf8') for n in names.split(b'\0') if n}
            before=_tree(source,prior['ref']);entries={p:r for p,r in entries.items() if p in changed}
            for path in sorted(changed-set(entries)):
                with store.db(write=True) as db:db.execute('INSERT OR IGNORE INTO source_files VALUES(?,?,?,?,?,?)',
                    (identity,source['id'],path,before[path][2],'deleted','no current source body; agent must assess removed mechanism'))
        for file_index,(path,(mode,kind,blob)) in enumerate(sorted(entries.items())):
            if file_index%100==0:progress(dict(stage='inventory_files',repository=source['id'],checked=file_index,total=len(entries)))
            with store.db() as db:
                known=db.execute('SELECT state FROM source_files WHERE generation=? AND repo=? AND path=?',(identity,source['id'],path)).fetchone()
            if known and known['state']!='error':continue
            reason='';state='inventoried';chunks=[]
            if mode not in ('100644','100755') or kind!='blob':state='excluded';reason='symlink or submodule, not followed'
            elif not _selected(path):state='excluded';reason='outside documented source/document policy'
            else:
                try:
                    raw=git(source['path'],'cat-file','blob',blob,maximum=2*1024*1024)
                    if b'\0' in raw:state='excluded';reason='binary content'
                    else:
                        text=raw.decode('utf8').replace('\r\n','\n');lines=text.splitlines()
                        for start in range(0,len(lines),64):
                            excerpt='\n'.join(lines[start:start+64])
                            if not excerpt.strip():continue
                            evidence=dict(repository=source['url'],commit=source['ref'],path=path,blob=blob,
                                line_range='%d-%d'%(start+1,min(start+64,len(lines))),exact_excerpt=excerpt)
                            change=dict(mode='source_baseline',topic='performance_mechanisms',
                                source_ref=dict(repository=source['id'],revision=source['ref'],path=path,blob=blob,line_range=evidence['line_range']),
                                access_domain='internal',delta=excerpt,truncated=False,source_evidence=[evidence],
                                component_scope=[dict(component=source['id'],repository=source['url'],commits=[source['ref']],capture={})],
                                available_handlers=['requires_native_implementation'],markers=[],
                                questions=['Explain deterministic performance behavior, preconditions, observable evidence and counterexamples; no mechanism is a valid result.',
                                    'Request exact related files/functions when this excerpt is insufficient. Do not infer causality from names or invent capture facts.'])
                            chunks.append((identity,digest(change),json.dumps(change,ensure_ascii=False),'pending',None,None))
                except UnicodeError:state='error';reason='non-UTF8 source requires explicit decoding support'
                except (ValueError,OSError,subprocess.SubprocessError) as exc:state='error';reason=type(exc).__name__+' reading pinned Git blob'
            with store.db(write=True) as db:
                db.execute('INSERT OR REPLACE INTO source_files VALUES(?,?,?,?,?,?)',(identity,source['id'],path,blob,state,reason))
                db.executemany('INSERT OR IGNORE INTO source_chunks VALUES(?,?,?,?,?,?)',chunks)
    for key in sorted(set(old)-present):
        with store.db(write=True) as db:db.execute('INSERT OR IGNORE INTO source_files VALUES(?,?,?,?,?,?)',
            (identity,key,'@removed-project','','deleted','component removed from current workspace'))
    with store.db(write=True) as db:
        errors=db.execute("SELECT COUNT(*) FROM source_files WHERE generation=? AND state='error'",(identity,)).fetchone()[0]
        if not errors:db.execute("UPDATE source_generations SET state='research' WHERE id=?",(identity,))
    return errors


def run(settings,*,limit=None,retry_failed=False,progress=None):
    from .research import research
    from .review import import_proposals
    from .implementation import prepare_many
    root=Path(settings['source_root']).resolve();store=EvolutionStore(settings['workspace']);_initialize(store)
    progress=progress or (lambda event:None)
    from .implementation import private_root,core_root
    private=private_root(settings['private_workspace'],core_root())
    if private==root or root in private.parents or private in root.parents:
        raise ValueError('private Agent workspace must be separate from the source tree')
    if limit is not None and (type(limit) is not int or limit<1):raise ValueError('positive research limit required')
    identity,value=_generation(store,root)
    if value is None:return status(store,identity)
    progress(dict(stage='resume_generation',generation=identity,mode=value['mode']))
    with store.db() as db:phase=db.execute('SELECT state FROM source_generations WHERE id=?',(identity,)).fetchone()[0]
    if phase=='inventory' and _inventory(store,identity,value,progress):return status(store,identity)
    sources=[]
    for row in value['sources']:
        # The verifier uses explicit path prefixes, including root-level files.
        source=dict(row)
        source['include']=sorted({p.split('/')[0] for p in _tree(row,row['ref'])})
        sources.append(source)
    configured=dict(settings,repositories=sources,research_import_domains=['internal'])
    processed=0;outcomes={}
    for row in _pending(store,identity):
        if limit is not None and processed>=limit:break
        if row['state']=='failed' and not retry_failed:continue
        change=json.loads(row['payload'])
        progress(dict(stage='research',packet=row['id'],processed_this_run=processed))
        if retry_failed:
            change['explicit_retry']=change.get('explicit_retry',0)+1
            with store.db(write=True) as db:db.execute('UPDATE source_chunks SET payload=? WHERE generation=? AND id=?',
                (json.dumps(change,ensure_ascii=False),identity,row['id']))
        outcome=research(store,change,settings['llm']);processed+=1
        progress(dict(stage='research_outcome',packet=row['id'],outcome=outcome,processed_this_run=processed))
        outcomes[outcome]=outcomes.get(outcome,0)+1
        if outcome in ('candidate','recorded_candidate'):
            # Reuse the research identity, including the provider/model pin.
            template='source-baseline-research/1'
            request=digest(dict(template=template,change=change,model=settings['llm']['model'],endpoint=settings['llm']['endpoint']))
            with store.db() as db:record=db.execute('SELECT payload FROM research WHERE id=?',(request,)).fetchone()
            proposal=json.loads(record[0])['candidate']
            envelope=dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])
            path=_write_owned(store,'source-proposals',digest(envelope),envelope)
            verifier_settings=dict(configured,repositories=[s for s in sources if s['id']==change['source_ref']['repository']])
            accepted=import_proposals(store,verifier_settings,path)['candidates'][0]
            if accepted['status']=='source_verified_pending_behavior_review':
                with store.db(write=True) as db:db.execute("UPDATE source_chunks SET state='verified',candidate=?,payload=? WHERE generation=? AND id=?",
                    (accepted['id'],json.dumps(change,ensure_ascii=False),identity,row['id']))
            else:outcome='source_rejected'
        if outcome not in ('candidate','recorded_candidate'):
            failed=outcome in ('failed','recorded_failed','source_rejected','budget_overrun','recorded_budget_overrun')
            with store.db(write=True) as db:db.execute('UPDATE source_chunks SET state=?,payload=? WHERE generation=? AND id=?',
                ('failed' if failed else 'pending',json.dumps(change,ensure_ascii=False),identity,row['id']))
            if not failed:break
    with store.db() as db:verified=list(db.execute("SELECT id,candidate FROM source_chunks WHERE generation=? AND state='verified' ORDER BY id",(identity,)))
    for start in range(0,len(verified),32):
        batch=verified[start:start+32]
        deliveries=prepare_many(store,configured,[r['candidate'] for r in batch])
        with store.db(write=True) as db:
            for row,task in zip(batch,deliveries):db.execute("UPDATE source_chunks SET state='complete',task=? WHERE generation=? AND id=?",(task['path'],identity,row['id']))
    with store.db() as db:
        removed=[dict(r) for r in db.execute("SELECT repo,path,reason FROM source_files WHERE generation=? AND state='deleted' ORDER BY repo,path",(identity,))]
    handoff=dict(schema='codrax-source-generation-handoff/1',generation=identity,
        mode=value['mode'],commits=value['commits'],parent=value['parent'],removed=removed,
        ledger=str(store.path),instruction='Review verified per-chunk tasks and removed mechanisms; follow cross-file dependency requests. Do not claim implementation or publication from research completion.',
        implementation_complete=False,release_approved=False)
    summary=_write_owned(store,'source-handoffs',digest(handoff),handoff)
    with store.db(write=True) as db:
        left=db.execute("SELECT COUNT(*) FROM source_chunks WHERE generation=? AND state!='complete'",(identity,)).fetchone()[0]
        if not left:db.execute("UPDATE source_generations SET state='complete' WHERE id=?",(identity,))
    result=status(store,identity);result.update(outcomes=outcomes,handoff=summary,private_workspace=str(settings['private_workspace']))
    _write_owned(store,'source-progress',digest(result),result)
    return result


def status(store,identity):
    with store.db() as db:
        row=db.execute('SELECT payload,state FROM source_generations WHERE id=?',(identity,)).fetchone();value=json.loads(row['payload'])
        chunks={r[0]:r[1] for r in db.execute('SELECT state,COUNT(*) FROM source_chunks WHERE generation=? GROUP BY state',(identity,))}
        files={r[0]:r[1] for r in db.execute('SELECT state,COUNT(*) FROM source_files WHERE generation=? GROUP BY state',(identity,))}
        errors=[dict(r) for r in db.execute("SELECT repo,path,reason FROM source_files WHERE generation=? AND state='error' ORDER BY repo,path LIMIT 20",(identity,))]
    return dict(schema='codrax-source-progress/1',generation=identity,mode=value['mode'],state=row['state'],
        commits=value['commits'],files=files,chunks=chunks,file_errors=errors,
        handoff_directory=str(store.root/'source-handoffs'),
        dirty_projects=[s['relative_path'] for s in value['sources'] if s['dirty']],
        dirty_policy='recorded but not read; committed Git objects only',
        agent_tasks='see source_chunks.task and configured private_workspace/agent-tasks',
        research_complete=row['state']=='complete',implementation_complete=False,release_approved=False)


def _pending(store,identity):
    cursor=''
    while True:
        with store.db() as db:rows=list(db.execute("SELECT * FROM source_chunks WHERE generation=? AND id>? AND state IN ('pending','failed') ORDER BY id LIMIT 16",(identity,cursor)))
        if not rows:return
        for row in rows:cursor=row['id'];yield row


class SourceMaterializationError(RuntimeError):
    def __init__(self,receipt,path):
        self.receipt=dict(receipt,receipt=path)
        super().__init__(receipt['diagnostic'])


def _fetch_blobs(repo,blobs):
    # Match Git's promisor direct-object fetch: bypass commit negotiation (the
    # requested roots are blobs, not commit revisions) and pass wants on stdin.
    environment=dict(os.environ,GIT_NO_LAZY_FETCH='1',GIT_NO_REPLACE_OBJECTS='1',GIT_TERMINAL_PROMPT='0')
    return subprocess.run(['git','-C',str(repo),'-c','gc.auto=0','-c','fetch.negotiationAlgorithm=noop',
        'fetch','--no-tags','--no-write-fetch-head','--recurse-submodules=no','--filter=blob:none',
        'origin','--stdin'],input=('\n'.join(blobs)+'\n').encode('ascii'),stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,timeout=120,check=True,env=environment)


def _safe_git_diagnostic(error):
    if isinstance(error,subprocess.TimeoutExpired):return 'Git source download timed out after 120 seconds; rerun to resume cached objects.'
    text=(error.stderr or b'').decode('utf8','replace') if isinstance(error.stderr,bytes) else str(error.stderr or '')
    text=re.sub(r'(?:https?|ssh)://\S+','[remote]',text)
    text=re.sub(r'(?im)(authorization|token|password|passwd|secret|api[_-]?key)\s*[:=].*',r'\1=[redacted]',text)
    return '\n'.join(text.splitlines()[-12:])[:2000] or 'Git source download failed without diagnostic output.'


def _local_blobs(repo):
    raw=git(repo,'cat-file','--batch-all-objects','--batch-check=%(objectname) %(objecttype)',maximum=256*1024*1024)
    return {line.split()[0].decode() for line in raw.splitlines() if line.endswith(b' blob')}


def materialize(settings,progress=None):
    """Explicitly download missing selected blobs; never move source refs.

The same generation pin is reused by research. Git's local object enumeration
does not lazy-fetch; only this opt-in step may contact configured remotes.
"""
    import shutil
    progress=progress or (lambda event:None)
    store=EvolutionStore(settings['workspace']);_initialize(store)
    identity,value=_generation(store,Path(settings['source_root']).resolve())
    if value is None:return dict(generation=identity,downloaded_blobs=0)
    count=0
    for source in value['sources']:
        available=_local_blobs(source['path'])
        entries=_tree(source,source['ref'])
        needed=sorted({blob for path,(mode,kind,blob) in entries.items()
            if mode in ('100644','100755') and kind=='blob' and _selected(path) and blob not in available})
        for start in range(0,len(needed),32):
            if shutil.disk_usage(source['path']).free<5*1024**3:raise ValueError('source materialization paused: less than 5 GiB free disk')
            batch=needed[start:start+32]
            progress(dict(stage='materialize',repository=source['id'],commit=source['ref'],missing=len(needed),batch_start=start,batch_size=len(batch)))
            try:
                _fetch_blobs(source['path'],batch)
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as error:
                failed=dict(schema='codrax-source-materialization-failure/1',generation=identity,
                    repository=source['id'],commit=source['ref'],state='source_materialization_failed',
                    batch_start=start,batch_size=len(batch),downloaded_blobs_before_batch=count,
                    exit_code=getattr(error,'returncode',None),diagnostic=_safe_git_diagnostic(error),
                    recovery='Rerun the same command; cached blobs and research ledger are preserved.',research_started=False)
                path=_write_owned(store,'source-materialization-failures',digest(failed),failed)
                raise SourceMaterializationError(failed,path) from None
            missing=set(batch)-_local_blobs(source['path'])
            if missing:raise ValueError('Git reported success but %d requested source blobs are still absent; rerun materialization'%len(missing))
            count+=len(batch)
        if git(source['path'],'rev-parse','HEAD').decode().strip()!=source['ref']:
            progress(dict(stage='head_changed_during_materialization',repository=source['id'],research_remains_pinned=True))
    receipt=dict(generation=identity,downloaded_blobs=count,source_refs_updated=False)
    _write_owned(store,'source-materializations',digest(receipt),receipt)
    return receipt
