"""Initial, pinned source coverage. No delta or trace-marker prerequisite.

The manifest accounts for every selected file and every source line. Inventory
coverage is deliberately separate from research, implementation and acceptance.
"""
import fnmatch
import hashlib
import json
from pathlib import Path
import re
import subprocess

from .scanner import git, TRACE
from .store import digest
from .pipeline import _write_owned
from .review import source_path


def build(store, settings):
    plan = settings.get('baseline') or {}
    if plan.get('schema') != 'codrax-lock-baseline-plan/1':
        raise ValueError('explicit initial lock baseline plan required')
    chunk_lines = plan.get('chunk_lines', 80)
    if type(chunk_lines) is not int or not 10 <= chunk_lines <= 160:
        raise ValueError('chunk_lines must be 10..160')
    sources = {row['id']: row for row in settings['repositories']}
    components = []
    packets = []
    queued = []
    for item in plan['components']:
        source = sources.get(item['repository_id'])
        if source is None:
            components.append(dict(component=item['component'], state='source_missing', files=[],
                                   reason='repository_not_configured'))
            continue
        if source.get('access_domain') != 'public':
            raise ValueError('public baseline cannot export internal source')
        revision = source['ref']
        if not re.fullmatch('[0-9a-f]{40}(?:[0-9a-f]{24})?', revision):
            raise ValueError('baseline requires an exact component commit, not HEAD/latest')
        globs = item['paths']
        if not globs or any(not source_path(p) for p in globs):
            raise ValueError('safe explicit source patterns required')
        repo = Path(source['path']).resolve()
        files = []
        matched = set()
        try:
            entries = git(repo, 'ls-tree', '-r', '-z', revision).split(b'\0')
        except (OSError, ValueError, subprocess.SubprocessError):
            components.append(dict(component=item['component'], commit=revision,
                state='source_unavailable', files=[]))
            continue
        for entry in entries:
            if not entry:
                continue
            metadata, raw_path = entry.split(b'\t', 1)
            path = raw_path.decode('utf8')
            patterns = [p for p in globs if fnmatch.fnmatchcase(path, p)]
            if not patterns:
                continue
            matched.update(patterns)
            mode, kind, blob = metadata.decode().split()
            record = dict(path=path, blob=blob, packets=[], research='not_started',
                          implementation='not_started', verification='not_started')
            files.append(record)
            if kind != 'blob' or mode not in ('100644', '100755'):
                record.update(state='unsupported_source_entry')
                continue
            try:
                maximum = settings.get('max_verification_file_bytes', 2*1024*1024)
                if int(git(repo, 'cat-file', '-s', blob))>maximum:
                    raise ValueError('baseline file exceeds configured limit')
                raw = git(repo, 'cat-file', 'blob', blob, maximum=maximum)
                text = raw.decode('utf8').replace('\r\n', '\n')
            except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
                record.update(state='source_body_unavailable')
                continue
            lines = text.splitlines()
            record.update(state='inventoried', lines=len(lines), sha256=hashlib.sha256(raw).hexdigest())
            for start in range(0, len(lines), chunk_lines):
                end = min(start+chunk_lines, len(lines))
                excerpt = '\n'.join(lines[start:end])
                evidence = dict(repository=source['url'], commit=revision, path=path, blob=blob,
                    line_range='%d-%d' % (start+1, end), exact_excerpt=excerpt)
                change = dict(mode='initial_baseline', topic='lock_wait',
                    source_ref=dict(repository=source['id'], revision=revision, path=path, blob=blob,
                                    line_range=evidence['line_range']), access_domain='public',
                    delta=excerpt, truncated=False, source_evidence=[evidence],
                    component_scope=[dict(component=item['component'], repository=source['url'],
                        commits=[revision], capture=item['capture'])],
                    available_handlers=['requires_native_implementation'],
                    markers=TRACE.findall(excerpt)[:8],
                    questions=['Identify lock acquisition, waiting, release and wake semantics, or explicitly report no mechanism in this chunk.',
                        'Separate owner thread IDs, task IDs, lock object IDs and conditional compilation.',
                        'Specify observable Trace evidence and what cannot be inferred; request other pinned chunks when needed.',
                        'Do not treat a condition-variable wait as continuous mutex ownership or infer ownership from a futex wake alone.'])
                identity = digest(change)
                queued.append((identity,json.dumps(change,ensure_ascii=False)))
                record['packets'].append(identity)
                packets.append(dict(packet_id=identity, component=item['component'], path=path,
                                    line_range=evidence['line_range']))
        absent = sorted(set(globs)-matched)
        complete = not absent and all(f['state']=='inventoried' for f in files)
        components.append(dict(component=item['component'], repository=source['url'], commit=revision,
            state='inventory_complete' if complete else 'inventory_incomplete', unmatched_patterns=absent, files=files,
            mechanism_coverage='not_yet_accepted'))
    manifest = dict(schema='codrax-lock-source-baseline/1', plan_digest=digest(plan),
        components=components, packets=packets,
        inventory_complete=all(c['state']=='inventory_complete' for c in components),
        mechanism_baseline_complete=False,
        completion_boundary='All selected upstream source lines inventoried is not all mechanisms researched, implemented or verified.')
    with store.db(write=True) as db:
        db.executemany("INSERT INTO pending VALUES(?,?,'pending',0) ON CONFLICT(id) DO NOTHING",queued)
    identity = digest(manifest)
    path = _write_owned(store, 'source-baselines', identity, manifest)
    return dict(baseline_id=identity, manifest=path, files=sum(len(c['files']) for c in components),
        packets=len(packets), inventory_complete=manifest['inventory_complete'], mechanism_baseline_complete=False,
        gaps=[dict(component=c['component'], state=c['state'], unmatched_patterns=c.get('unmatched_patterns',[]))
              for c in components if c['state']!='inventory_complete'])


def research_baseline(store, settings, baseline_id, limit=4, paths=()):
    """Only this baseline's packets, regardless of earlier delta inventories."""
    from .research import research
    from .review import import_proposals
    manifest_path = store.root/'source-baselines'/(baseline_id+'.json')
    if not re.fullmatch('[0-9a-f]{64}', baseline_id) or manifest_path.is_symlink():
        raise ValueError('invalid baseline identity')
    manifest = json.loads(manifest_path.read_text(encoding='utf8'))
    if digest(manifest)!=baseline_id:
        raise ValueError('baseline manifest changed')
    if type(limit) is not int or not 1 <= limit <= 32:
        raise ValueError('research limit must be 1..32')
    results = []
    # Trace-producing chunks first reduces initial token cost, but other chunks
    # stay in the manifest and are never marked researched by this priority.
    pending=[]
    with store.db() as db:
        for packet in manifest['packets']:
            row=db.execute('SELECT payload FROM pending WHERE id=?',(packet['packet_id'],)).fetchone()
            if row is None:raise ValueError('baseline packet missing')
            change=json.loads(row[0]);pending.append((not bool(change['markers']), packet['packet_id'], change))
    selected=[row for row in pending if not paths or any(fnmatch.fnmatchcase(row[2]['source_ref']['path'],p) for p in paths)]
    # The owner-emitting implementation and synchronization bodies are useful
    # starting points, not a declaration that the other chunks are irrelevant.
    def priority(row):
        text=row[2]['delta']
        rank=0 if 'owned by tid:' in text else 1 if 'FFRT_BLOCK_TRACER' in text else 2 if 'owner tid:' in text else 3
        return rank,row[0],row[1]
    selected.sort(key=priority)
    for _, identity, change in selected:
        if len(results)>=limit:break
        status=research(store,change,settings.get('llm') or {})
        if status.startswith('recorded_'):continue
        results.append(dict(packet_id=identity,status=status))
        if status in ('budget_exhausted','credential_missing','disabled','budget_overrun'):break
    # Reuse the existing source gate, not model self-approval. This also yields
    # concrete review tasks for the external code Agent (Codex).
    imported=[]
    with store.db() as db:rows=list(db.execute("SELECT payload FROM research WHERE status='candidate' ORDER BY id"))
    refs={digest(c['source_ref']) for _,_,c in pending}
    for row in rows:
        proposal=json.loads(row[0])['candidate']
        if not proposal.get('source_refs') or digest(proposal['source_refs'][0]) not in refs:continue
        body=dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])
        path=_write_owned(store,'baseline-proposals',digest(body),body)
        imported.extend(import_proposals(store,settings,path)['candidates'])
    receipt=dict(schema='codrax-baseline-research-receipt/1',baseline_id=baseline_id,
        outcomes=results,candidates=imported,implementation_agent='external_codex',
        implementation_complete=False,release_approved=False)
    path=_write_owned(store,'baseline-research',digest(receipt),receipt)
    return dict(receipt=path,**receipt)


def record_agent_review(store, baseline_id, candidate_id, review):
    """Link the real external code Agent's delivery to its source research.

The Agent does not approve production. Implemented status requires an evaluated
native package, not an assertion or an attached model-generated test result.
"""
    from . import packages
    manifest_path=store.root/'source-baselines'/(baseline_id+'.json')
    if not re.fullmatch('[0-9a-f]{64}',baseline_id) or manifest_path.is_symlink():raise ValueError('invalid baseline')
    manifest=json.loads(manifest_path.read_text(encoding='utf8'))
    if digest(manifest)!=baseline_id:raise ValueError('baseline changed')
    candidate=store.candidate(candidate_id)
    if candidate['status']!='source_verified_pending_behavior_review':raise ValueError('source gate has not passed')
    proposal=json.loads(candidate['payload'])
    packets={r['packet_id'] for r in manifest['packets']}
    with store.db() as db:
        found=False
        for identity in packets:
            row=db.execute('SELECT payload FROM pending WHERE id=?',(identity,)).fetchone()
            if row and json.loads(row[0])['source_ref'] in proposal.get('source_refs',[]):found=True;break
    if not found:raise ValueError('candidate does not belong to this source baseline')
    disposition=review.get('disposition')
    if disposition not in ('implemented','no_observable_rule','needs_context','rejected_claims'):
        raise ValueError('explicit mechanism disposition required')
    if review.get('agent')!='external_codex' or not isinstance(review.get('reason'),str) or not review['reason'].strip():
        raise ValueError('external Agent review and reasoning required')
    if disposition=='implemented':
        packages.initialize(store)
        package=packages.get(store,'capability_packages',review['package_id'])
        evaluation=packages.get(store,'capability_evaluations',review['evaluation_id'])
        derived=json.loads(store.candidate(package['candidate_id'])['payload'])
        if derived.get('reviewed_from')!=candidate_id or evaluation['package_id']!=review['package_id'] or evaluation['status']!='passed':
            raise ValueError('native delivery is not bound to accepted research and evaluation')
        packages.check_artifacts(store,package);packages.check_candidate(store,package)
    result=dict(schema='codrax-baseline-agent-review/1',baseline_id=baseline_id,candidate_id=candidate_id,
        review=review,implementation_verified=disposition=='implemented',release_approved=False)
    identity=digest(result);path=_write_owned(store,'baseline-agent-reviews',identity,result)
    return dict(review_id=identity,path=path,**result)


def research_context(store, settings, baseline_id, packet_ids, question):
    """Close cross-chunk questions with exact existing baseline evidence.

    No new source, scope widening, or automatic code execution. The source
    anchor remains a member of the original baseline; all context is pinned.
    """
    from .research import research
    from .review import import_proposals
    if not re.fullmatch('[0-9a-f]{64}',baseline_id):raise ValueError('invalid baseline identity')
    manifest_path=store.root/'source-baselines'/(baseline_id+'.json')
    if manifest_path.is_symlink():raise ValueError('invalid baseline source link')
    manifest=json.loads(manifest_path.read_text(encoding='utf8'))
    if digest(manifest)!=baseline_id:raise ValueError('baseline changed')
    allowed={row['packet_id'] for row in manifest['packets']}
    if not isinstance(packet_ids,list) or not 1<=len(packet_ids)<=16 or any(not isinstance(p,str) or p not in allowed for p in packet_ids) or len(set(packet_ids))!=len(packet_ids):
        raise ValueError('context must reference 1..16 distinct baseline packets')
    if not isinstance(question,str) or not question.strip() or len(question)>4000:raise ValueError('bounded context question required')
    changes=[]
    with store.db() as db:
        for identity in packet_ids:
            row=db.execute('SELECT payload FROM pending WHERE id=?',(identity,)).fetchone()
            if row is None:raise ValueError('baseline packet missing')
            changes.append(json.loads(row[0]))
    scopes={}
    for change in changes:
        if change['access_domain']!='public':raise ValueError('only public source context allowed')
        for scope in change['component_scope']:
            prior=scopes.setdefault(scope['component'],scope)
            if prior!=scope:raise ValueError('mixed component versions in a context')
    change=dict(changes[0],source_evidence=[e for c in changes for e in c['source_evidence']],
        delta='See the complete pinned source_evidence sections; this is a follow-up context, not a source diff.',
        component_scope=list(scopes.values()),questions=[question],context_packet_ids=packet_ids,
        context_baseline_id=baseline_id,markers=[m for c in changes for m in c['markers']][:8])
    identity=digest(change);store.enqueue(change)
    status=research(store,change,settings.get('llm') or {})
    matches=[]
    with store.db() as db:rows=list(db.execute("SELECT payload FROM research WHERE status='candidate' ORDER BY id"))
    for row in rows:
        proposal=json.loads(row[0])['candidate']
        if proposal.get('source_evidence')!=change['source_evidence']:continue
        body=dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])
        path=_write_owned(store,'baseline-proposals',digest(body),body)
        matches.extend(import_proposals(store,settings,path)['candidates'])
    receipt=dict(schema='codrax-baseline-context-research/1',baseline_id=baseline_id,
        context_id=identity,packet_ids=packet_ids,status=status,candidates=matches,
        implementation_complete=False,release_approved=False)
    return dict(receipt=_write_owned(store,'baseline-research',digest(receipt),receipt),**receipt)
