"""Git-object delta scan; unchanged blobs consume neither model calls nor tokens."""
from pathlib import Path,PurePosixPath
import re
import subprocess
from .research import research

TRACE=re.compile(r'\b(?:ATRACE\w*|RS_TRACE\w*|ACE_\w*TRACE\w*|HITRACE\w*|FFRT_TRACE\w*)\s*\([^;\n]{0,300}')


def git(repo,*arguments,maximum=8*1024*1024):
    result=subprocess.run(['git','-C',str(repo),*arguments],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,check=True)
    if len(result.stdout)>maximum:raise ValueError('Git output exceeds scan limit')
    return result.stdout


def scan(store,source,settings):
    repo=Path(source['path']).resolve()
    if not repo.is_dir():raise ValueError('source repository unavailable')
    reference=source.get('ref','HEAD')
    if not isinstance(reference,str) or reference.startswith('-') or '\x00' in reference:raise ValueError('invalid source reference')
    revision=git(repo,'rev-parse','--verify',reference+'^{commit}').decode().strip()
    if not re.fullmatch('[0-9a-f]{40,64}',revision):raise ValueError('invalid source revision')
    prefixes=source.get('include',[])
    if not prefixes or any(not isinstance(path,str) or path.startswith(('/','-')) or '..' in PurePosixPath(path).parts for path in prefixes):
        raise ValueError('explicit safe source prefixes required')
    known=store.known(source['id']);entries=git(repo,'ls-tree','-r','-z',revision,'--',*prefixes).split(b'\0')
    changed=0;indexed=0;statuses={};limit=int(settings.get('files_per_cycle',24))
    for entry in entries:
        if not entry:continue
        metadata,path=entry.split(b'\t',1);mode,kind,blob=metadata.decode().split();path=path.decode('utf8')
        if kind!='blob' or mode=='120000' or PurePosixPath(path).suffix.lower() not in ('.cpp','.h','.c','.java','.kt','.md','.rst'):continue
        prior=known.get(path)
        if prior and prior['blob']==blob:continue
        changed+=1
        if indexed>=limit:continue
        size=int(git(repo,'cat-file','-s',blob).decode())
        if size>int(settings.get('max_file_bytes',512*1024)):
            store.record_source(source['id'],path,revision,blob,dict(status='oversize',bytes=size));indexed+=1;continue
        text=git(repo,'show',revision+':'+path,maximum=int(settings.get('max_file_bytes',512*1024))).decode('utf8','replace')
        markers=TRACE.findall(text)[:128]
        inventory=dict(status='indexed',markers=markers,claim='syntactic trace sites, not verified control flow')
        document=PurePosixPath(path).suffix.lower() in ('.md','.rst') and re.search(r'performance|render|trace|binder|latency|性能|渲染|调度',path+' '+text[:2000],re.I)
        if markers or document:
            if prior:
                delta=git(repo,'diff','--no-ext-diff','--no-textconv','--unified=4',prior['revision'],revision,'--',path).decode('utf8','replace')
            else:delta=text
            maximum=int(settings.get('research_input_bytes',6000));raw=delta.encode()
            change=dict(source_ref=dict(repository=source['id'],revision=revision,path=path,blob=blob),
                access_domain=source.get('access_domain','internal'),markers=[marker[:120] for marker in markers[:8]],
                delta=raw[:maximum].decode('utf8','ignore'),truncated=len(raw)>maximum)
            store.enqueue(change);statuses['queued']=statuses.get('queued',0)+1
        store.record_source(source['id'],path,revision,blob,inventory);indexed+=1
    return dict(repository=source['id'],revision=revision,changed=changed,indexed=indexed,research=statuses)


def drain_research(store,settings):
    statuses={}
    for row in store.pending():
        import json
        status=research(store,json.loads(row['payload']),settings)
        retry=status in ('disabled','credential_missing','domain_denied','request_budget_exceeded','budget_exhausted')
        store.queue_outcome(row['id'],status,retry=retry);statuses[status]=statuses.get(status,0)+1
    return statuses
