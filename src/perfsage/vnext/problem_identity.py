"""Persistent local issue revisions; signatures are retrieval keys, never IDs."""
import json
from time import time
from uuid import uuid4
from .contracts import stable_id

VERSION='problem-match/1'
SCHEMA='''
CREATE TABLE IF NOT EXISTS problem(problem_id TEXT PRIMARY KEY,created REAL);
CREATE TABLE IF NOT EXISTS problem_revision(revision_id TEXT PRIMARY KEY,problem_id TEXT,
 sequence INTEGER,run_id TEXT,group_id TEXT,signature TEXT,payload TEXT,created REAL,
 UNIQUE(problem_id,sequence));
CREATE INDEX IF NOT EXISTS problem_revision_run ON problem_revision(run_id,group_id);
CREATE TABLE IF NOT EXISTS problem_review(request_id TEXT PRIMARY KEY,revision_id TEXT,
 dataset_id TEXT,context TEXT,status TEXT,payload TEXT,created REAL);
CREATE TABLE IF NOT EXISTS problem_lineage(event_id TEXT PRIMARY KEY,kind TEXT,
 parents TEXT,children TEXT,undo_of TEXT,payload TEXT,created REAL);
'''


def signature(group):
    identity=group.get('history_identity') or {}
    return dict(platform=identity.get('platform'),application=identity.get('application'),
                metric_definition=identity.get('metric_definition'),mechanism=group.get('mechanism'),
                object=identity.get('object') or group.get('function'),
                rule_version=identity.get('rule_version') or group.get('revision'),
                normalization=VERSION)


def comparable(left,right):
    required=('platform','application','metric_definition','mechanism','object','rule_version')
    if any(not left.get(key) or not right.get(key) for key in required):return 'insufficient'
    for sig in (left,right):
        metric=sig['metric_definition']
        if isinstance(metric,dict) and (not metric.get('id') or not metric.get('revision')):return 'insufficient'
    if any(left[key]!=right[key] for key in required[:-1]):return 'incompatible'
    return 'exact' if left['rule_version']==right['rule_version'] and left.get('normalization')==right.get('normalization') else 'compatible'


def active_aliases(db):
    events=db.execute('SELECT event_id,kind,parents,children,undo_of FROM problem_lineage ORDER BY created,rowid').fetchall()
    undone={row[4] for row in events if row[1]=='undo_merge'};aliases={}
    for eid,kind,parents,children,_ in events:
        if kind=='merge' and eid not in undone:
            aliases.update({pid:json.loads(children)[0] for pid in json.loads(parents)})
    return aliases


def canonical(pid,aliases):
    seen=set()
    while pid in aliases and pid not in seen:
        seen.add(pid);pid=aliases[pid]
    return pid


def migrate(db):
    """Idempotent additive migration; old weak identities never become exact."""
    for run,gid,payload,created in db.execute('SELECT h.run_id,h.group_id,h.payload,h.created FROM finding_history h '
            'WHERE NOT EXISTS (SELECT 1 FROM problem_revision r WHERE r.run_id=h.run_id AND r.group_id=h.group_id)').fetchall():
        group=json.loads(payload);pid=stable_id('legacy-problem',[run,gid])
        rid=stable_id('problem-revision',[pid,payload])
        db.execute('INSERT OR IGNORE INTO problem VALUES(?,?)',(pid,created))
        db.execute('INSERT OR IGNORE INTO problem_revision VALUES(?,?,?,?,?,?,?,?)',
                   (rid,pid,1,run,gid,json.dumps(signature(group),sort_keys=True),payload,created))


def match(db,group,selected):
    result=dict(status='not_requested',selected_runs=selected,previous_runs=[],previous_impacts=[],
                match_version=VERSION,candidates=[])
    if not selected:return result
    # The frame mechanism directory has a fixed, versioned key. Use the
    # (run_id, group_id) index instead of scanning every member of every run
    # for each mechanism. The full signature below still decides the match.
    fixed = group.get('revision') in ('frame-mechanism/1','frame-call-path/1')
    condition = 'AND r.group_id=? ' if fixed else ''
    parameters = [*selected, group['id']] if fixed else selected
    rows=db.execute('SELECT r.revision_id,r.problem_id,r.run_id,r.signature,r.payload FROM problem_revision r '
                    'WHERE r.run_id IN ('+','.join('?' for _ in selected)+') '+condition+'AND NOT EXISTS '
                    '(SELECT 1 FROM problem_revision n WHERE n.run_id=r.run_id AND n.group_id=r.group_id '
                    'AND (n.created>r.created OR (n.created=r.created AND n.rowid>r.rowid))) ORDER BY r.created',parameters).fetchall()
    sig=signature(group);exact={};statuses=[];aliases=active_aliases(db)
    for rid,pid,run,encoded,payload in rows:
        previous=json.loads(encoded)
        # Indexed batches are selected by the human; keep contradictory mechanisms
        # only for explanatory incompatibility, never fuzzy name matching.
        status=comparable(sig,previous);statuses.append(status)
        if status=='incompatible':continue
        resolved=canonical(pid,aliases)
        item=dict(problem_id=resolved,source_problem_id=pid,revision_id=rid,run_id=run,status=status)
        result['candidates'].append(item)
        if status=='exact':exact.setdefault(resolved,{})[run]=json.loads(payload).get('affected_metric_count',0)
    if len(exact)>1:result['status']='ambiguous'
    elif exact:
        pid,runs=next(iter(exact.items()));ordered=[run for run in selected if run in runs]
        result.update(status='known',match_status='exact',problem_id=pid,previous_runs=ordered,
                      previous_impacts=[runs[run] for run in ordered])
    elif 'compatible' in statuses:result['status']='compatible'
    elif 'insufficient' in statuses:result['status']='insufficient'
    else:result['status']='incompatible' if rows else 'new'
    return result


def save(db,run_id,groups):
    for group in groups:
        payload=json.dumps({k:v for k,v in group.items() if k not in ('problem_id','problem_revision_id')},
                           sort_keys=True,ensure_ascii=False)
        prior=db.execute('SELECT problem_id,revision_id,payload,signature FROM problem_revision '
                         'WHERE run_id=? AND group_id=? ORDER BY created DESC,rowid DESC LIMIT 1',(run_id,group['id'])).fetchone()
        if prior and prior[2]==payload:
            group.update(problem_id=prior[0],problem_revision_id=prior[1]);continue
        history=group.get('history') or {}
        relation=comparable(json.loads(prior[3]),signature(group)) if prior else None
        pid=prior[0] if prior and relation=='exact' else (history.get('problem_id') if history.get('match_status')=='exact' else None)
        if pid and (not prior or pid!=prior[0]):
            saved=db.execute('SELECT signature FROM problem_revision WHERE problem_id=? ORDER BY sequence DESC LIMIT 1',(pid,)).fetchone()
            if not saved or comparable(json.loads(saved[0]),signature(group))!='exact':pid=None
        if prior and relation!='exact':
            group.update(previous_problem_revision_id=prior[1],identity_relation=relation)
            payload=json.dumps({k:v for k,v in group.items() if k not in ('problem_id','problem_revision_id')},
                               sort_keys=True,ensure_ascii=False)
        pid=pid or 'problem-'+uuid4().hex
        db.execute('INSERT OR IGNORE INTO problem VALUES(?,?)',(pid,time()))
        seq=db.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM problem_revision WHERE problem_id=?',(pid,)).fetchone()[0]
        rid=stable_id('problem-revision',[pid,seq,payload])
        db.execute('INSERT OR IGNORE INTO problem_revision VALUES(?,?,?,?,?,?,?,?)',
                   (rid,pid,seq,run_id,group['id'],json.dumps(signature(group),sort_keys=True),payload,time()))
        group.update(problem_id=pid,problem_revision_id=rid)


def review(db,request_id,revision_id,dataset_id,context,status,payload):
    if status not in ('unreviewed','supported','refuted','insufficient','stale'):raise ValueError('invalid review status')
    encoded=json.dumps(context,sort_keys=True)
    previous=db.execute('SELECT revision_id,dataset_id,context,status,payload FROM problem_review WHERE request_id=?',(request_id,)).fetchone()
    if previous:
        if previous[:3]!=(revision_id,dataset_id,encoded):raise ValueError('review idempotency conflict')
        return dict(status=previous[3],payload=json.loads(previous[4]),replayed=True)
    parent=db.execute('SELECT problem_id FROM problem_revision WHERE revision_id=?',(revision_id,)).fetchone()
    current=db.execute('SELECT revision_id FROM problem_revision WHERE problem_id=? ORDER BY sequence DESC LIMIT 1',
                       (canonical(parent[0],active_aliases(db)),)).fetchone() if parent else None
    if not current:raise ValueError('unknown problem revision')
    effective=status if current[0]==revision_id else 'stale'
    required=('evidence_snapshot','metric_definition','scope','constraints','rule_version','query_version','budgets')
    if effective in ('supported','refuted'):
        if any(key not in context for key in required):effective='insufficient'
        if effective=='refuted':
            check=payload.get('mechanism_check') or {}
            sig=json.loads(db.execute('SELECT signature FROM problem_revision WHERE revision_id=?',(revision_id,)).fetchone()[0])
            if (check.get('complete') is not True or check.get('status')!='refuted' or
                    check.get('mechanism')!=sig.get('mechanism') or not check.get('evidence_refs')):
                effective='insufficient'
    db.execute('INSERT INTO problem_review VALUES(?,?,?,?,?,?,?)',
               (request_id,revision_id,dataset_id,encoded,effective,json.dumps(payload),time()))
    return dict(status=effective,payload=payload,replayed=False)


def lineage(db,event_id,kind,parents,children,payload,undo_of=None):
    if kind not in ('merge','split','undo_merge'):raise ValueError('invalid lineage kind')
    if not parents or not children:raise ValueError('lineage requires both sides')
    for pid in set(parents+children):
        if not db.execute('SELECT 1 FROM problem WHERE problem_id=?',(pid,)).fetchone():raise ValueError('unknown problem')
    if kind=='merge':
        if len(children)!=1 or children[0] in parents:raise ValueError('merge needs a distinct canonical child')
        signatures=[json.loads(db.execute('SELECT signature FROM problem_revision WHERE problem_id=? '
                    'ORDER BY sequence DESC LIMIT 1',(pid,)).fetchone()[0]) for pid in parents+children]
        if any(comparable(signatures[0],sig)!='exact' for sig in signatures[1:]):
            raise ValueError('merge lacks complete exact identity proof')
        events=db.execute('SELECT event_id,kind,parents,children,undo_of FROM problem_lineage ORDER BY created').fetchall()
        undone={row[4] for row in events if row[1]=='undo_merge'};aliases={}
        for eid,operation,old,new,_ in events:
            if operation=='merge' and eid not in undone:
                aliases.update({pid:json.loads(new)[0] for pid in json.loads(old)})
        current=children[0];seen=set()
        while current not in seen:
            if current in parents:raise ValueError('merge would create a lineage cycle')
            seen.add(current)
            if current not in aliases:break
            current=aliases[current]
    if kind=='undo_merge':
        prior=db.execute('SELECT kind,parents,children FROM problem_lineage WHERE event_id=?',(undo_of,)).fetchone()
        if not prior or prior[0]!='merge' or json.loads(prior[1])!=children or json.loads(prior[2])!=parents:
            raise ValueError('undo must reverse an existing merge')
    values=(kind,json.dumps(parents),json.dumps(children),undo_of,json.dumps(payload,sort_keys=True))
    prior=db.execute('SELECT kind,parents,children,undo_of,payload FROM problem_lineage WHERE event_id=?',(event_id,)).fetchone()
    if prior and prior!=values:raise ValueError('lineage idempotency conflict')
    db.execute('INSERT OR IGNORE INTO problem_lineage VALUES(?,?,?,?,?,?,?)',(event_id,)+values+(time(),))
    return dict(event_id=event_id,kind=kind,parents=parents,children=children,undo_of=undo_of)
