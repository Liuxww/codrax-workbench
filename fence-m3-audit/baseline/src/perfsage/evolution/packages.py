"""Immutable packages, operator approval and compare-and-swap channel heads."""
import json
import time
from pathlib import Path
from .store import digest
from .implementation import file_digest
from .applicability import matches,CapabilityBinding


def initialize(store):
    if store.readonly:return
    with store.db(write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS capability_packages(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS capability_evaluations(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS capability_latest_evaluation(package TEXT PRIMARY KEY,evaluation TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS capability_approvals(package TEXT,evaluation TEXT,actor TEXT,channel TEXT,PRIMARY KEY(package,evaluation,channel))')
        db.execute('CREATE TABLE IF NOT EXISTS capability_quality(package TEXT,evaluation TEXT,receipt TEXT,actor TEXT,payload TEXT,PRIMARY KEY(package,evaluation))')
        db.execute('CREATE TABLE IF NOT EXISTS capability_channels(channel TEXT PRIMARY KEY,generation INTEGER,package TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS capability_channel_events(id INTEGER PRIMARY KEY,channel TEXT,generation INTEGER,previous TEXT,current TEXT,actor TEXT,created REAL)')


def put(store,table,value):
    if table not in ('capability_packages','capability_evaluations'):raise ValueError('invalid table')
    initialize(store);identity=digest(value)
    with store.db(write=True) as db:db.execute('INSERT INTO '+table+' VALUES(?,?) ON CONFLICT(id) DO NOTHING',
        (identity,json.dumps(value,ensure_ascii=False)))
    if table=='capability_evaluations':
        with store.db(write=True) as db:db.execute('INSERT INTO capability_latest_evaluation VALUES(?,?) ON CONFLICT(package) DO UPDATE SET evaluation=excluded.evaluation',
            (value['package_id'],identity))
    return identity


def get(store,table,identity):
    if table not in ('capability_packages','capability_evaluations'):raise ValueError('invalid table')
    initialize(store)
    with store.db() as db:row=db.execute('SELECT payload FROM '+table+' WHERE id=?',(identity,)).fetchone()
    if row is None:raise ValueError('unknown immutable asset')
    value=json.loads(row[0])
    if digest(value)!=identity:raise ValueError('asset digest mismatch')
    return value


def check_artifacts(store,package):
    for row in package['artifacts']:
        path=store.root/row['object_key']
        if path.resolve().parent!=store.root/'artifacts':raise ValueError('artifact escapes content store')
        if not path.is_file() or path.is_symlink() or file_digest(path)!=row['sha256']:
            raise ValueError('evaluated artifact changed or unavailable')


def check_candidate(store,package):
    from .implementation import snapshot
    from .review import read_json
    root=(store.root/package['candidate_root']).resolve()
    if root.parent!=store.root/'code-snapshots' or root.is_symlink() or snapshot(root)!=package['core_snapshot']:
        raise ValueError('evaluated candidate source changed or unavailable')
    manifest=read_json(store.root/'code-manifests'/(root.name+'.json'))
    if digest(manifest.get('files'))!=root.name:raise ValueError('candidate manifest changed')
    for relative,sha in manifest['files']:
        path=root/relative
        try:path.resolve().relative_to(root)
        except ValueError:raise ValueError('candidate file escapes snapshot')
        if path.is_symlink() or not path.is_file() or file_digest(path)!=sha:
            raise ValueError('candidate dependency changed')
    if any(not Path(p).is_file() or file_digest(Path(p))!=sha for p,sha in package['frozen_check_inputs'].items()):
        raise ValueError('frozen acceptance inputs changed or unavailable')


def approve(store,settings,package_id,evaluation_id,actor,channel):
    if actor not in settings.get('release_approvers',[]):raise ValueError('operator is not an authorized release approver')
    package=get(store,'capability_packages',package_id);evaluation=get(store,'capability_evaluations',evaluation_id)
    if evaluation.get('status')!='passed' or evaluation.get('package_id')!=package_id:
        raise ValueError('approval requires an accepted evaluation bound to this package')
    if channel not in ('staging','production'):raise ValueError('invalid channel')
    if channel=='production':
        with store.db() as db:quality=db.execute('SELECT receipt FROM capability_quality WHERE package=? AND evaluation=?',(package_id,evaluation_id)).fetchone()
        if not quality:raise ValueError('production requires independent quality acceptance; regression is not quality proof')
    check_artifacts(store,package)
    check_candidate(store,package)
    with store.db(write=True) as db:db.execute('INSERT INTO capability_approvals VALUES(?,?,?,?) ON CONFLICT DO NOTHING',
        (package_id,evaluation_id,actor,channel))
    return dict(status='approved',package_id=package_id,evaluation_id=evaluation_id,channel=channel,actor=actor)


def record_quality(store,settings,package_id,evaluation_id,actor,report):
    """Human-attested external QA, not programmatically fabricated ground truth."""
    import re
    if actor not in settings.get('quality_reviewers',[]):raise ValueError('unauthorized quality reviewer')
    package=get(store,'capability_packages',package_id);evaluation=get(store,'capability_evaluations',evaluation_id)
    if evaluation['status']!='passed' or evaluation['package_id']!=package_id:raise ValueError('quality report evaluation mismatch')
    required={'schema','package_id','evaluation_id','kernel_digest','core_snapshot','holdout_manifest_sha256',
        'ground_truth_sha256','developer_corpus_sha256','disjointness_evidence_sha256','verdict','limitations'}
    if not isinstance(report,dict) or set(report)!=required or report['schema']!='codrax-independent-quality/1' or report['verdict']!='accepted':
        raise ValueError('explicit accepted external quality report required')
    if (report['package_id']!=package_id or report['evaluation_id']!=evaluation_id or
        report['kernel_digest']!=package['artifacts'][0]['sha256'] or report['core_snapshot']!=package['core_snapshot']):
        raise ValueError('quality report is not bound to evaluated code/artifacts')
    for key in ('holdout_manifest_sha256','ground_truth_sha256','developer_corpus_sha256','disjointness_evidence_sha256'):
        if not isinstance(report[key],str) or not re.fullmatch('[0-9a-f]{64}',report[key]):raise ValueError('quality evidence digests required')
    if report['holdout_manifest_sha256']==report['developer_corpus_sha256']:raise ValueError('development corpus is not independent acceptance')
    if not isinstance(report['limitations'],list) or any(not isinstance(v,str) for v in report['limitations']):raise ValueError('quality limitations required')
    check_artifacts(store,package);check_candidate(store,package)
    receipt=digest(dict(report=report,actor=actor))
    with store.db(write=True) as db:
        existing=db.execute('SELECT receipt FROM capability_quality WHERE package=? AND evaluation=?',(package_id,evaluation_id)).fetchone()
        if existing and existing[0]!=receipt:raise ValueError('quality acceptance already frozen; new assessment needs a new evaluation')
        db.execute('INSERT INTO capability_quality VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING',
            (package_id,evaluation_id,receipt,actor,json.dumps(report,ensure_ascii=False)))
    return dict(receipt=receipt,status='human_attested_external_quality_accepted',automatic_truth_validation=False)


def head(store,channel):
    initialize(store)
    with store.db() as db:row=db.execute('SELECT generation,package FROM capability_channels WHERE channel=?',(channel,)).fetchone()
    return dict(generation=row['generation'],package_id=row['package']) if row else dict(generation=0,package_id=None)


def activate(store,settings,package_id,actor,channel,expected):
    if actor not in settings.get('release_approvers',[]):raise ValueError('unauthorized operator')
    if channel not in ('staging','production') or type(expected) is not int or expected<0:raise ValueError('invalid channel revision')
    initialize(store)
    if package_id:
        candidate=get(store,'capability_packages',package_id)
        check_artifacts(store,candidate);check_candidate(store,candidate)
    with store.db(write=True) as db:
        if package_id and not db.execute('SELECT 1 FROM capability_approvals WHERE package=? AND channel=?',(package_id,channel)).fetchone():
            raise ValueError('package is not approved for this channel')
        row=db.execute('SELECT generation,package FROM capability_channels WHERE channel=?',(channel,)).fetchone()
        generation=row['generation'] if row else 0;previous=row['package'] if row else None
        if generation!=expected:raise ValueError('channel changed; reload before activation/rollback')
        db.execute('INSERT INTO capability_channels VALUES(?,?,?) ON CONFLICT(channel) DO UPDATE SET generation=excluded.generation,package=excluded.package',
            (channel,generation+1,package_id))
        db.execute('INSERT INTO capability_channel_events(channel,generation,previous,current,actor,created) VALUES(?,?,?,?,?,?)',
            (channel,generation+1,previous,package_id,actor,time.time()))
    return head(store,channel)


def resolve(store,channel,build,*,verify_artifacts=True):
    current=head(store,channel)
    if not current['package_id']:return dict(current,eligible=False,reason='no_approved_package')
    package=get(store,'capability_packages',current['package_id'])
    if verify_artifacts:check_artifacts(store,package)
    return dict(current,handler=package['handler'],artifacts=package['artifacts'],core_snapshot=package['core_snapshot'],
        **matches(package['applicability'],build))


def binding(store,channel,build):
    selected=resolve(store,channel,build,verify_artifacts=False)
    return CapabilityBinding(selected.get('package_id') or '',selected.get('handler') or '',
        selected.get('artifacts',[{}])[0].get('sha256',''),selected['eligible'],selected['reason'],selected['generation'],selected.get('core_snapshot',''))


def freeze(store,settings,channel):
    """Freeze one deployable read-only knowledge view; never changes live jobs."""
    current=head(store,channel)
    package=get(store,'capability_packages',current['package_id']) if current['package_id'] else None
    if package:
        check_artifacts(store,package);check_candidate(store,package)
    body=dict(schema='codrax-capability-snapshot/1',channel=channel,**current,package=package,
        component_builds=settings.get('component_builds') or {},source_builds=settings.get('source_builds') or {})
    identity=digest(body)
    from .pipeline import _write_owned
    path=_write_owned(store,'runtime-snapshots',identity,dict(body,snapshot_id=identity))
    return dict(snapshot_id=identity,path=path,generation=current['generation'],package_id=current['package_id'])
