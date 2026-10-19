"""Offline gap association and targeted research; never an analysis rule engine."""
import json
import re

from .store import digest
from .pipeline import _write_owned
from .review import read_json
from perfsage.knowledge import research_pool, coverage_matrix


KINDS = ('unresolved', 'missing_fact', 'missing_rule', 'no_action', 'evaluation_counterexample')


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('nonempty ' + field + ' required')
    return value.strip()


def _strings(value, field, required=False):
    if not isinstance(value, list):
        raise ValueError(field + ' must be a list')
    result = sorted({_text(item, field) for item in value})
    if required and not result:
        raise ValueError('nonempty ' + field + ' required')
    return result


def _id(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('content digest required')
    return value


def _initialize(store):
    if store.readonly:
        return
    with store.db(write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS evolution_gaps(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS gap_observations(id TEXT PRIMARY KEY,gap TEXT,payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS gap_research(id TEXT PRIMARY KEY,gap TEXT,source TEXT,payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS gap_links(id TEXT PRIMARY KEY,gap TEXT,request TEXT,payload TEXT NOT NULL)')


def _source(store, reference):
    """Resolve existing pinned inventory; never resolve a mutable source HEAD."""
    if not isinstance(reference, dict) or set(reference) != {'kind', 'id'}:
        raise ValueError('source_snapshot kind/id required')
    identity = _id(reference['id'])
    if reference['kind'] == 'baseline':
        path = store.root / 'source-baselines' / (identity + '.json')
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError('source baseline link forbidden')
        value = read_json(path)
    elif reference['kind'] == 'source_workspace':
        with store.db() as db:
            row = db.execute('SELECT payload FROM source_generations WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise ValueError('unknown source generation')
        value = json.loads(row[0])
    else:
        raise ValueError('unsupported source snapshot')
    if digest(value) != identity:
        raise ValueError('source snapshot changed')
    return value


def _get(store, table, identity):
    _id(identity)
    if table not in ('evolution_gaps', 'gap_research', 'gap_links'):
        raise ValueError('invalid gap asset table')
    with store.db() as db:
        row = db.execute('SELECT payload FROM ' + table + ' WHERE id=?', (identity,)).fetchone()
    if row is None:
        raise ValueError('unknown gap asset')
    value = json.loads(row[0])
    if digest(value) != identity:
        raise ValueError('gap asset changed')
    return value


def observe(store, observation):
    """Merge occurrences, queue only a new source/condition/counterexample revision.

    The producer identifies missing conditions. This function only associates
    those identifiers with the existing K01/R00 contracts and pinned inventory.
    """
    if observation.get('objective') not in research_pool.OBJECTIVES:
        raise ValueError('only jank/startup/interaction_latency supported')
    if observation.get('kind') not in KINDS:
        raise ValueError('explicit gap kind required')
    identity_fields = dict(
        mechanism_id=_text(observation.get('mechanism_id'), 'mechanism_id'),
        missing_condition=_text(observation.get('missing_condition'), 'missing_condition'),
        version_domain=_strings(observation.get('version_domain'), 'version_domain', True),
        fact_capabilities=_strings(observation.get('fact_capabilities'), 'fact_capabilities'))
    gap_id = digest(identity_fields)
    topic_id = _text(observation.get('topic'), 'topic')
    index, matrix = research_pool.load(), coverage_matrix.load()
    package = research_pool.dispatch_view(index, matrix, topic_id)
    if observation['objective'] not in package['objectives']:
        raise ValueError('objective outside research topic')
    gap_ref = observation.get('gap_ref')
    if gap_ref and gap_ref not in {item['gap'] for item in package['subquestions']}:
        raise ValueError('gap_ref outside research topic')
    if gap_ref:
        original = next(row for row in matrix['gaps'] if row['id'] == gap_ref)
        if original['kind'] == 'design_boundary':
            raise ValueError('design boundary is not a research gap')
    source = observation.get('source_snapshot')
    snapshot = _source(store, source)
    refs = _strings(observation.get('source_evidence_refs'), 'source_evidence_refs', True)
    counterexamples = _strings(observation.get('counterexample_refs', []), 'counterexample_refs')
    if observation['kind'] == 'evaluation_counterexample' and not counterexamples:
        raise ValueError('evaluation counterexample reference required')
    evaluation_id = observation.get('evaluation_id')
    if evaluation_id:
        from . import packages
        evaluation = packages.get(store, 'capability_evaluations', _id(evaluation_id))
        if evaluation['status'] != 'failed' or observation['kind'] != 'evaluation_counterexample':
            raise ValueError('counterexample feedback requires a failed evaluation')
        counterexamples = sorted(set(counterexamples + ['evaluation:' + evaluation_id]))
    question = _text(observation.get('research_question'), 'research_question')
    target = _text(observation.get('implementation_target'), 'implementation_target')
    record = dict(schema='gap-observation/1', gap_ref=gap_id, topic=topic_id,
                  origin_gap_ref=gap_ref, identity=identity_fields, objective=observation['objective'],
                  kind=observation['kind'], source_snapshot=source, source_evidence_refs=refs,
                  counterexample_refs=counterexamples, research_question=question,
                  implementation_target=target)
    _initialize(store)
    with store.db(write=True) as db:
        prior = db.execute('SELECT payload FROM gap_observations WHERE gap=? ORDER BY id', (gap_id,)).fetchall()
        previous = [json.loads(row[0]) for row in prior]
        if any(row['topic'] != topic_id or row['implementation_target'] != target for row in previous):
            raise ValueError('gap routing changed; align owner before reassociation')
        same_source = [row for row in previous if row['source_snapshot'] == source]
        known = set(value for row in same_source for value in row['counterexample_refs'])
        combined = sorted(known | set(counterexamples))
        # Occurrence locations and wording cannot cause duplicate research.
        revisions = db.execute('SELECT id,payload FROM gap_research WHERE gap=? AND source=? ORDER BY rowid DESC',
                               (gap_id, digest(source))).fetchall()
        reuse = revisions and set(counterexamples).issubset(known)
        if reuse:
            request_id, request = revisions[0]['id'], json.loads(revisions[0]['payload'])
        else:
            package['subquestions'] = [dict(gap=gap_ref or gap_id, question=question,
                                            required_facts=identity_fields['fact_capabilities'],
                                            missing_condition=identity_fields['missing_condition'])]
            # Replace topic-wide source pins with the actual fixed inventory.
            request = dict(schema='gap-research-request/1', gap_ref=gap_id,
                           source_snapshot=source, source_inventory=snapshot,
                           counterexample_refs=combined, identity=identity_fields,
                           source_evidence_refs=sorted(set(refs + [v for row in same_source for v in row['source_evidence_refs']])),
                           implementation_target=target, package=package,
                           parent_request_id=revisions[0]['id'] if revisions else None)
            request_id = digest(request)
            _write_owned(store, 'gap-research', request_id, request)
            db.execute('INSERT INTO gap_research VALUES(?,?,?,?)',
                       (request_id, gap_id, digest(source), json.dumps(request, ensure_ascii=False)))
        _write_owned(store, 'gap-observations', digest(record), record)
        db.execute('INSERT INTO evolution_gaps VALUES(?,?) ON CONFLICT DO NOTHING',
                   (gap_id, json.dumps(identity_fields, ensure_ascii=False)))
        db.execute('INSERT INTO gap_observations VALUES(?,?,?) ON CONFLICT DO NOTHING',
                   (digest(record), gap_id, json.dumps(record, ensure_ascii=False)))
    return dict(gap_ref=gap_id, request_id=request_id, created=not bool(reuse))


def research_requests(store, gap_ref=None):
    """Consumer view of immutable targeted R00 packages, without starting agents."""
    _initialize(store)
    if gap_ref is not None:
        _id(gap_ref)
    with store.db() as db:
        rows = db.execute('SELECT id FROM gap_research' + (' WHERE gap=?' if gap_ref else '') +
                          ' ORDER BY rowid', (gap_ref,) if gap_ref else ()).fetchall()
    return [dict(request_id=row[0], **_get(store, 'gap_research', row[0])) for row in rows]


def _code_references(store, package, target, consumers):
    """Require real code/consumer anchors in the already verified code snapshot."""
    from .implementation import file_digest
    root = (store.root / package['candidate_root']).resolve()
    def resolve(relative):
        path = (root / _text(relative, 'code path')).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise ValueError('code reference escapes snapshot')
        if not path.is_file() or path.suffix not in ('.cpp', '.h', '.py'):
            raise ValueError('implementation/consumer code unavailable')
        return path
    target_path = resolve(target)
    if not isinstance(consumers, list) or not consumers:
        raise ValueError('implemented requires actual consumer references')
    refs = []
    for row in consumers:
        path = resolve(row['path'])
        symbol = _text(row.get('symbol'), 'consumer symbol')
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError('consumer source exceeds metadata read bound')
        if symbol not in path.read_text(encoding='utf8'):
            raise ValueError('consumer symbol unavailable')
        refs.append(dict(path=path.relative_to(root).as_posix(), symbol=symbol, sha256=file_digest(path)))
    return dict(core_snapshot=package['core_snapshot'], implementation_target=target,
                implementation_sha256=file_digest(target_path), consumer_refs=refs,
                artifact_refs=package['artifacts'])


def link(store, request_id, delivery):
    """Associate a candidate/review with one frozen research revision.

    A delivery assertion cannot bypass baseline's native implementation gate.
    No approval/channel writes are performed here.
    """
    _initialize(store)
    request = _get(store, 'gap_research', request_id)
    _source(store, request['source_snapshot'])
    disposition = delivery.get('disposition')
    if disposition not in research_pool.DISPOSITIONS:
        raise ValueError('explicit disposition required')
    if disposition == 'implemented' and request['counterexample_refs']:
        # Existing baseline evaluations have no binding to a new gap's feedback
        # corpus. E04 owns that adapter; do not accept an older passed evaluation.
        raise ValueError('counterexample revision needs an E04 evaluation binding; old baseline review is insufficient')
    reason = _text(delivery.get('reason'), 'reason')
    candidate_id = delivery.get('candidate_id')
    source_verified = False
    research_complete = False
    if candidate_id:
        candidate = store.candidate(_id(candidate_id))
        if digest(json.loads(candidate['payload'])) != candidate_id:
            raise ValueError('candidate changed')
        if candidate['mechanism'] != request['identity']['mechanism_id']:
            raise ValueError('candidate mechanism differs from gap')
        source = request['source_snapshot']
        with store.db() as db:
            if source['kind'] == 'source_workspace':
                chunks = db.execute('SELECT state FROM source_chunks WHERE generation=? AND candidate=?',
                                    (source['id'], candidate_id)).fetchall()
                if not chunks:
                    raise ValueError('candidate not in source generation')
                research_complete = all(row[0] == 'complete' for row in chunks)
            else:
                manifest = _source(store, source)
                refs = json.loads(candidate['payload']).get('source_refs', [])
                associated = False
                for packet in manifest['packets']:
                    row = db.execute('SELECT payload FROM pending WHERE id=?', (packet['packet_id'],)).fetchone()
                    if row and json.loads(row[0])['source_ref'] in refs:
                        associated = True
                if not associated:
                    raise ValueError('candidate not in source baseline')
        source_verified = candidate['status'] == 'source_verified_pending_behavior_review'
    review_id = delivery.get('baseline_review_id')
    review = None
    if review_id:
        from .baseline import record_agent_review
        receipt = read_json(store.root / 'baseline-agent-reviews' / (_id(review_id) + '.json'))
        if digest(receipt) != review_id or receipt['candidate_id'] != candidate_id:
            raise ValueError('baseline review binding changed')
        if request['source_snapshot'] != dict(kind='baseline', id=receipt['baseline_id']):
            raise ValueError('review belongs to another source snapshot')
        review = receipt['review']
        if review['disposition'] != disposition:
            raise ValueError('review disposition differs')
        record_agent_review(store, receipt['baseline_id'], candidate_id, review)
    if disposition == 'implemented' and (not review or not source_verified):
        raise ValueError('implemented requires verified native baseline delivery and evaluation')
    code = None
    if disposition == 'implemented':
        from . import packages
        package = packages.get(store, 'capability_packages', review['package_id'])
        code = _code_references(store, package, request['implementation_target'], delivery.get('consumer_refs'))
    unresolved = _strings(delivery.get('unresolved_gaps', []), 'unresolved_gaps')
    value = dict(schema='gap-delivery-link/1', gap_ref=request['gap_ref'], request_id=request_id,
                 research_question=request['package']['subquestions'][0]['question'],
                 source_evidence_refs=request['source_evidence_refs'], candidate_id=candidate_id,
                 implementation_target=request['implementation_target'], disposition=disposition,
                 reason=reason, package_id=review.get('package_id') if review else None,
                 evaluation_id=review.get('evaluation_id') if review else None,
                 delivery_ref=review_id, unresolved_gaps=unresolved,
                 implementation_evidence=code,
                 source_verified=source_verified, research_complete=bool(review) or research_complete,
                 implementation_complete=disposition == 'implemented',
                 evaluation_passed=True if disposition == 'implemented' else None)
    identity = digest(value)
    _write_owned(store, 'gap-delivery-links', identity, value)
    with store.db(write=True) as db:
        db.execute('INSERT INTO gap_links VALUES(?,?,?,?) ON CONFLICT DO NOTHING',
                   (identity, request['gap_ref'], request_id, json.dumps(value, ensure_ascii=False)))
    return dict(link_id=identity, **value)


def links(store, gap_ref):
    """Read audit history; independent quality/approval/activation live in packages."""
    _initialize(store)
    _id(gap_ref)
    with store.db() as db:
        rows = db.execute('SELECT id FROM gap_links WHERE gap=? ORDER BY rowid', (gap_ref,)).fetchall()
    return [dict(link_id=row[0], **_get(store, 'gap_links', row[0])) for row in rows]
