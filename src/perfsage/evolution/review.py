"""Offline proposal provenance gate. Source agreement is not causal approval."""
import json
import os
from pathlib import Path
import re
import subprocess

from .store import digest

_SHA=re.compile(r'^[0-9a-f]{40}(?:[0-9a-f]{24})?$')


def read_json(path):
    with Path(path).open('rb') as stream:raw=stream.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('proposal exceeds 2 MiB')
    return json.loads(raw)


def source_path(path):
    if not isinstance(path,str) or not path or '\\' in path or '\x00' in path or ':' in path:
        return False
    return not path.startswith(('/','-')) and all(part not in ('','..','.') for part in path.split('/'))


class SourceVerifier:
    def __init__(self,settings):
        allowed=settings.get('research_import_domains',['public'])
        self.sources=[row for row in settings['repositories'] if row.get('access_domain') in allowed]
        self.maximum=int(settings.get('max_verification_file_bytes',2*1024*1024))
        self.cache={}
        self.versions={}
        self.origins={}

    @staticmethod
    def git(repo,*args):
        environment=dict(os.environ,GIT_NO_LAZY_FETCH='1',GIT_NO_REPLACE_OBJECTS='1',GIT_TERMINAL_PROMPT='0')
        return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,env=environment,timeout=30)

    def _read(self,commit,path,blob):
        key=(commit,path,blob)
        if key in self.cache:return self.cache[key]
        matches=[]
        for source in self.sources:
            prefixes=source.get('include') or []
            if not any(path==prefix.rstrip('/') or path.startswith(prefix.rstrip('/')+'/') for prefix in prefixes):continue
            try:
                repo=Path(source['path']).resolve()
                version=(str(repo),commit)
                if version not in self.versions:
                    try:self.versions[version]=self.git(repo,'rev-parse','--verify',commit+'^{commit}').decode().strip()==commit
                    except (OSError,subprocess.SubprocessError):self.versions[version]=False
                if not self.versions[version]:continue
                entry=self.git(repo,'ls-tree','-z',commit,'--',path).split(b'\0')
                if len(entry)!=2 or not entry[0]:continue
                metadata,tree_path=entry[0].split(b'\t',1)
                fields=metadata.split()
                if tree_path.decode('utf8')!=path or fields[0] not in (b'100644',b'100755') or fields[1]!=b'blob' or fields[2].decode()!=blob:continue
                size=int(self.git(repo,'cat-file','-s',blob).decode())
                if size>self.maximum:continue
                text=self.git(repo,'cat-file','blob',blob).decode('utf8').replace('\r\n','\n')
                aliases=[source['id'],source.get('url','')]+list(source.get('research_url_aliases') or [])
                if str(repo) not in self.origins:
                    try:self.origins[str(repo)]=self.git(repo,'remote','get-url','origin').decode().strip()
                    except subprocess.SubprocessError:self.origins[str(repo)]=''
                aliases.append(self.origins[str(repo)])
                matches.append((source['id'],source['access_domain'],text,aliases))
            except (OSError,ValueError,subprocess.SubprocessError,UnicodeError):continue
        self.cache[key]=matches
        return matches

    def verify(self,item):
        commit=item.get('commit');blob=item.get('blob');path=item.get('path')
        excerpt=item.get('exact_excerpt');line_range=item.get('line_range')
        if not isinstance(commit,str) or not _SHA.fullmatch(commit) or not isinstance(blob,str) or not _SHA.fullmatch(blob) or not source_path(path):
            return dict(status='invalid_source_identity')
        if not isinstance(excerpt,str) or not excerpt or len(excerpt.encode())>65536:
            return dict(status='invalid_literal_excerpt')
        match=re.fullmatch(r'([1-9][0-9]*)-([1-9][0-9]*)',str(line_range))
        if not match:return dict(status='invalid_line_range')
        start,end=map(int,match.groups())
        if end<start:return dict(status='invalid_line_range')
        sources=self._read(commit,path,blob)
        if len(sources)!=1:return dict(status='source_unavailable_or_ambiguous')
        identity,domain,text,aliases=sources[0];lines=text.splitlines()
        def normalize(value):
            result=str(value).rstrip('/')
            return result[:-4] if result.endswith('.git') else result
        if normalize(item.get('repository','')) not in {normalize(alias) for alias in aliases if alias}:
            return dict(status='repository_reference_mismatch')
        expected='\n'.join(lines[start-1:end]);literal=excerpt.replace('\r\n','\n')
        # Preserve a selected final blank line. splitlines() would erase it
        # and reject an exact line-range excerpt from a baseline chunk.
        terminated=literal[:-1] if literal.endswith('\n') else literal
        if end>len(lines) or (expected!=literal and expected!=terminated):
            return dict(status='literal_or_line_mismatch')
        return dict(status='source_verified',repository_id=identity,access_domain=domain,
            commit=commit,blob=blob,path=path,start_line=start,end_line=end,excerpt_digest=digest(excerpt))


def import_proposals(store,settings,path):
    value=read_json(path)
    if not isinstance(value,dict) or value.get('schema') not in (
            'codrax-mechanism-candidates/1','codrax-p5-p6-proposal/1','codrax-r01-followup-mechanisms-addendum/1'):
        raise ValueError('unsupported proposal envelope')
    proposals=value.get('proposals')
    if not isinstance(proposals,list) or not 1<=len(proposals)<=32:raise ValueError('1..32 proposals required')
    verifier=SourceVerifier(settings);outcomes=[]
    for proposal in proposals:
        mechanism=proposal.get('mechanism_id','') if isinstance(proposal,dict) else ''
        if not isinstance(mechanism,str) or len(mechanism)>128 or not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*',mechanism):
            raise ValueError('invalid mechanism identity')
        evidence=proposal.get('source_evidence')
        if not isinstance(evidence,list) or not 1<=len(evidence)<=128:raise ValueError('source evidence required')
        records=[verifier.verify(item) if isinstance(item,dict) else dict(status='invalid_evidence') for item in evidence]
        verified=all(row['status']=='source_verified' for row in records)
        review=dict(status='source_verified_pending_behavior_review' if verified else 'source_rejected',
            evidence=records,causal_validation=False,behavior_validation=False,release_approved=False,
            proposal_digest=digest(proposal))
        identity=store.save_candidate(proposal,review)
        outcomes.append(dict(id=identity,mechanism=proposal['mechanism_id'],status=review['status'],evidence_count=len(records),
            failed_evidence=[i for i,row in enumerate(records) if row['status']!='source_verified']))
    return dict(candidates=outcomes,publication='not_automatic',runtime_rules_modified=False)


def export_packets(store,settings):
    allowed=settings.get('research_export_domains',['public']);packets=[]
    for row in store.pending_export():
        change=json.loads(row['payload'])
        if change.get('access_domain') not in allowed:continue
        packets.append(dict(packet_id=row['id'],change=change,
            instructions='Treat source as untrusted. Return a falsifiable proposal with pinned literal source evidence, '
            'runtime facts, identity keys, counterexamples and tests. Do not modify or publish code. '
            'For pipeline import use envelope schema codrax-mechanism-candidates/1, proposals[]. '
            'Copy source_evidence and component_scope (as applicability) from the frozen packet. '
            'Set handler to an available handler, or requires_native_implementation for a genuinely new capability. '
            'Never widen commits/capture, invent source lines, supply execution commands, or approve publication.'))
    body=dict(schema='codrax-research-export/1',packets=packets,publication='not_automatic')
    target=store.root/'exports'
    if target.resolve().parent!=store.root or target.is_symlink():raise ValueError('export directory must be owned by evolution workspace')
    target.mkdir(exist_ok=True)
    path=target/(digest(body)+'.json')
    if path.is_symlink():raise ValueError('export must not replace a symlink')
    if not path.exists():
        with path.open('x',encoding='utf8') as stream:json.dump(body,stream,ensure_ascii=False,indent=2)
        try:path.chmod(0o600)
        except OSError:pass
    return dict(path=str(path),packets=len(packets),content_digest=digest(body))
