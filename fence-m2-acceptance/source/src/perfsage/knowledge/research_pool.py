"""Frozen concurrent research pool: loader, cross-check and dispatch view.

A17/R00. The pool is *data* (``research_pool_index.json``). This module only
loads it, checks that every registered topic/review group/source still matches
the K01 coverage matrix and the declared source catalog, and projects the
per-topic package a research agent needs.

It never classifies root causes, never queries a Trace and never writes product
state. Reads are bounded to the pool itself, the K01 matrix and the declared
local mirrors.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import coverage_matrix as k01

SCHEMA = 'research-pool-index/1'
INDEX_FILE = 'research_pool_index.json'
MAX_READ_BYTES = 4 * 1024 * 1024

TOPIC_IDS = tuple('RP%02d' % index for index in range(1, 33))
GROUP_IDS = tuple('RG%d' % index for index in range(1, 9))
OBJECTIVES = ('jank', 'startup', 'interaction_latency')
PIN_KINDS = ('commit', 'tag', 'branch', 'baseline_inventory', 'mirror', 'doc_url')
DISPOSITIONS = ('needs_context', 'no_observable_rule', 'rejected_claims', 'implemented')
DELIVERY_DIR = 'docs/agent-tasks/implementation-v2/research-deliveries'
REVIEW_DIR = 'docs/agent-tasks/implementation-v2/research-reviews'
RECEPTION_SCHEMA = 'review-reception/1'
DECISIONS = ('accepted', 'revise', 'needs_evidence')
EVIDENCE_TYPES = ('existing_capability', 'source_evidence', 'native_behavior',
                  'action_conditions', 'cross_frame', 'boundary_registration',
                  'facts_reuse', 'rejected_claims', 'evidence_checklist')
ACCEPTANCE_FORMS = ('legacy', 'limited_scope')
STAGE_KEYS = ('research_admission', 'code_implementation', 'native_validation',
              'release_approval', 'business_benefit')
STAGE_VALUES = {
    'research_admission': ('limited', 'not_admitted'),
    'code_implementation': ('none', 'unchanged'),
    'native_validation': ('not_run',),
    'release_approval': ('none',),
    'business_benefit': ('none',),
}
INTAKE_ASSET = 'src/perfsage/knowledge/reviewed_research_intake.json'
HANDOFF_STATUS = ('awaiting_owner_ack', 'acknowledged')
HEX40 = re.compile(r'^[0-9a-f]{40}$')
TOPIC_ID = re.compile(r'^RP\d{2}$')
GROUP_ID = re.compile(r'^RG[1-8]$')
HEX64 = re.compile(r'^[0-9a-f]{64}$')
REQUIRED_RULES = ('who_writes_what', 'forbidden_writes', 'read_rule', 'source_rule',
                  'no_re_read_rule', 'dedup_rule', 'merge_rule', 'rolling_rule',
                  'missing_source_rule', 'device_fact_rule')


class PoolError(RuntimeError):
    """Raised when the pool data itself cannot be loaded."""


def repo_root(start=None):
    """Return the repository root (the directory that owns ``native/``)."""
    path = Path(start) if start else Path(__file__).resolve()
    for candidate in [path, *path.parents]:
        if (candidate / 'native' / 'unit_optimization_knowledge.cpp').is_file():
            return candidate
    raise PoolError('repository root with native/ not found')


def index_path(root=None):
    """Path of the frozen pool for a repository root (defaults to this checkout)."""
    base = Path(root) if root else repo_root()
    return base / 'src/perfsage/knowledge' / INDEX_FILE


def load(root=None):
    """Load the frozen pool. Raises PoolError on unreadable/invalid JSON."""
    path = index_path(root)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise PoolError('research pool index unreadable: %s (%s)' % (path, error))
    if len(raw) > MAX_READ_BYTES:
        raise PoolError('research pool index exceeds the metadata read bound')
    try:
        data = json.loads(raw.decode('utf-8'))
    except ValueError as error:
        raise PoolError('research pool index is not valid JSON: %s' % error)
    if data.get('schema') != SCHEMA:
        raise PoolError('unexpected schema: %r' % data.get('schema'))
    return data


def _read(root, relative):
    path = Path(root) / relative
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise PoolError('metadata file unreadable: %s (%s)' % (relative, error))
    if len(raw) > MAX_READ_BYTES:
        raise PoolError('metadata file exceeds the read bound: %s' % relative)
    return raw.decode('utf-8', 'replace')


def topic(index, topic_id):
    for row in index.get('topics') or []:
        if row.get('id') == topic_id:
            return row
    raise PoolError('topic not in pool: %s' % topic_id)


def group_of(index, topic_id):
    for row in index.get('review_groups') or []:
        if topic_id in (row.get('topics') or []):
            return row
    raise PoolError('topic has no review group: %s' % topic_id)


def source(index, source_id):
    for row in index.get('source_catalog') or []:
        if row.get('id') == source_id:
            return row
    raise PoolError('source not in catalog: %s' % source_id)


def subquestions(index, matrix, topic_id):
    """One research sub-question per K01 gap of the topic, with expected disposition.

    The gap id is the stable sub-topic identity; K02 may append gaps without
    renumbering. ``disposition_expected`` uses the D06 vocabulary.
    """
    gaps = {gap['id']: gap for gap in matrix.get('gaps') or []}
    row = topic(index, topic_id)
    out = []
    for gap_id in row.get('gaps') or []:
        gap = gaps[gap_id]
        out.append(dict(
            gap=gap_id,
            question=gap.get('missing'),
            required_facts=list(gap.get('required_facts') or []),
            kind=gap.get('kind'),
            state=gap.get('state'),
            disposition_expected=list(DISPOSITIONS) if gap.get('kind') != 'unobservable_private'
            else ['needs_context', 'no_observable_rule'],
            next_task=gap.get('next'),
        ))
    return out


def boundary_for(index, topic_id):
    """Read/write/forbidden boundary of one research package."""
    row = topic(index, topic_id)
    rules = index.get('dispatch_rules') or {}
    deliverable = row.get('deliverable') or {}
    return dict(
        read=[source_id for source_id in row.get('sources') or []]
        + list(row.get('project_refs') or [])
        + list(row.get('documents') or []),
        read_rule=rules.get('read_rule'),
        write=[deliverable.get('md'), deliverable.get('json')],
        forbidden=list(rules.get('forbidden_writes') or []),
        write_rule=rules.get('who_writes_what'),
    )


def dispatch_view(index, matrix, topic_id):
    """Complete frozen package a research agent receives for one topic."""
    row = topic(index, topic_id)
    review = group_of(index, topic_id)
    return dict(
        package_id='R00-%s' % topic_id,
        revision=index.get('revision'),
        topic=row.get('id'),
        name=row.get('name'),
        question=row.get('question'),
        objectives=list(row.get('objectives') or []),
        objective_labels={key: index['business_objective_labels'][key] for key in row.get('objectives') or []},
        sources=[source(index, source_id) for source_id in row.get('sources') or []],
        documents=list(row.get('documents') or []),
        project_refs=list(row.get('project_refs') or []),
        existing=row.get('existing'),
        subquestions=subquestions(index, matrix, topic_id),
        boundary=boundary_for(index, topic_id),
        reviewer=dict(id=review.get('id'), name=review.get('name'), scope=review.get('scope')),
        owner=row.get('owner'),
        deliverable=row.get('deliverable'),
        checklist_anchor=row.get('checklist_anchor'),
    )


def _k01_ids(matrix):
    axes = matrix.get('axes') or {}
    ids = set(axes.get('canonical_mechanisms') or [])
    for row in axes.get('stage_mechanisms') or []:
        ids.add(row.get('id'))
    for row in axes.get('uncovered_mechanisms') or []:
        ids.add(row.get('id'))
    for row in axes.get('code_emitted_extra_ids') or []:
        ids.add(row.get('id'))
    for row in axes.get('recipes') or []:
        ids.add(row.get('id'))
        ids |= set(row.get('mechanisms') or [])
    for row in matrix.get('topics') or []:
        ids |= set(row.get('mechanisms') or [])
        ids |= set(row.get('rules') or [])
    return ids


def receipts(index):
    """Received review batches (registration only, never an approval)."""
    return list((index.get('review_reception') or {}).get('batches') or [])


def reviewed_decisions(root=None, owner=None, decision=None, latest=True, snapshot=None):
    """Query separately versioned admissions without mutating frozen RP packages.

    Returns a bounded envelope with fixed snapshot identity. ``latest`` selects
    the last explicit revision *inside* that snapshot, never a live latest file.
    Historical ``receipt_decisions`` remains the original reception projection.
    """
    from . import reviewed_research
    if root is not None and snapshot is None:
        snapshot = Path(root) / 'src/perfsage/knowledge' / reviewed_research.ASSET
    return reviewed_research.query(snapshot, owner=owner, decision=decision, latest=latest)


def receipt_decisions(index, topic=None, decision=None, batch_id=None, round='first'):
    """Decisions of the received review batches.

    The default keeps the first-round projection frozen at its original size
    (K02 pinned it as a compatibility baseline); later append-only receptions
    are queried with ``round='all'`` or an explicit ``batch_id``.
    """
    batches = receipts(index)
    if batch_id:
        batches = [batch for batch in batches if batch.get('batch_id') == batch_id]
    elif round == 'first':
        batches = batches[:1]
    out = []
    for batch in batches:
        for row in batch.get('decisions') or []:
            if topic and row.get('topic') != topic:
                continue
            if decision and row.get('decision') != decision:
                continue
            out.append(dict(row, batch_id=batch.get('batch_id'), review_group=batch.get('review_group')))
    return out


def all_receipt_decisions(index, topic=None, decision=None):
    """Every registered reception decision, including append-only later rounds."""
    return receipt_decisions(index, topic=topic, decision=decision, round='all')


def dedupe_groups(index):
    out = []
    for batch in receipts(index):
        out.extend(batch.get('dedupe_groups') or [])
    return out


def revision_requests(index):
    out = []
    for batch in receipts(index):
        out.extend(batch.get('revision_requests') or [])
    return out


def priority_handoffs(index):
    out = []
    for batch in receipts(index):
        if batch.get('priority_handoff'):
            out.append(dict(batch['priority_handoff'], batch_id=batch.get('batch_id')))
    return out


def _author_keys(root, topic_id):
    path = Path(root) / DELIVERY_DIR / ('%s.json' % topic_id)
    if not path.is_file():
        raise PoolError('author bundle missing: %s' % path)
    data = json.loads(_read(root, '%s/%s.json' % (DELIVERY_DIR, topic_id)))
    keys = set()
    for proposal in data.get('proposals') or []:
        key = proposal.get('proposal_key') or proposal.get('key')
        if key:
            keys.add(key)
    return keys


def _intake_batch_ids(root):
    """Batch ids of the versioned K02 intake asset (empty when absent)."""
    path = Path(root) / INTAKE_ASSET
    if not path.is_file():
        return set()
    data = json.loads(_read(root, INTAKE_ASSET))
    return {batch.get('batch_id') for batch in data.get('batches') or []}


def _validate_reception(root, data, problems, groups_in_pool):
    reception = data.get('review_reception')
    if not reception:
        return
    intake_ids = _intake_batch_ids(root)
    if reception.get('schema') != RECEPTION_SCHEMA:
        problems.append('reception schema is not %s' % RECEPTION_SCHEMA)
    if not reception.get('revision'):
        problems.append('reception revision missing')
    boundaries = reception.get('boundaries') or {}
    for key in ('accepted_meaning', 'k01_gap_state', 'ledger', 'artifacts'):
        if not boundaries.get(key):
            problems.append('reception boundary missing: %s' % key)
    for key in ('no_code_change', 'no_product_approval', 'no_publish'):
        if boundaries.get(key) is not True:
            problems.append('reception boundary %s must be true' % key)

    seen_batches = set()
    for batch in reception.get('batches') or []:
        batch_id = batch.get('batch_id')
        if batch_id in seen_batches:
            problems.append('reception batch declared twice: %s' % batch_id)
        seen_batches.add(batch_id)
        group_id = batch.get('review_group')
        if group_id not in groups_in_pool:
            problems.append('reception batch %s references unknown review group %s' % (batch_id, group_id))
        topics = list(batch.get('reviewed_topics') or [])
        if not topics or any(topic_id not in TOPIC_IDS for topic_id in topics):
            problems.append('reception batch %s has invalid reviewed_topics %s' % (batch_id, topics))
        for artifact in batch.get('review_artifacts') or []:
            if not (Path(root) / artifact).is_file():
                problems.append('reception artifact missing: %s' % artifact)
        for relative, recorded in (batch.get('review_artifact_sha256') or {}).items():
            if not (Path(root) / relative).is_file():
                problems.append('review artifact missing: %s' % relative)
            elif hashlib.sha256((Path(root) / relative).read_bytes()).hexdigest() != recorded:
                problems.append('review artifact %s no longer matches its pinned digest' % relative)
        if batch.get('acceptance_form') and batch.get('acceptance_form') not in ACCEPTANCE_FORMS:
            problems.append('reception batch %s has unknown acceptance_form %r'
                            % (batch_id, batch.get('acceptance_form')))
        history = batch.get('review_history')
        if history:
            for field in ('historical_revision', 'final_revision', 'note'):
                if history.get(field) in (None, ''):
                    problems.append('review history of %s lacks %s' % (batch_id, field))
            if isinstance(history.get('historical_revision'), int) and isinstance(history.get('final_revision'), int):
                if history['final_revision'] <= history['historical_revision']:
                    problems.append('review history of %s must advance past revision %s'
                                    % (batch_id, history['historical_revision']))
            if history.get('final_counts') and dict(history['final_counts']) != dict(batch.get('counts') or {}):
                problems.append('review history final_counts of %s differ from the registered counts' % batch_id)
        if batch.get('default_stages'):
            for stage in STAGE_KEYS:
                if batch['default_stages'].get(stage) not in STAGE_VALUES[stage]:
                    problems.append('reception batch %s default stage %s is invalid' % (batch_id, stage))
        prior = batch.get('prior_intake')
        if prior and prior.get('batch_id') not in intake_ids:
            problems.append('reception batch %s prior_intake is not a known intake batch' % batch_id)
        for item in batch.get('precision_corrections') or []:
            if not isinstance(item, str) or not item:
                problems.append('reception batch %s has an invalid precision correction' % batch_id)
        artifacts = batch.get('author_artifacts') or {}
        for topic_id in topics:
            entry = artifacts.get(topic_id)
            if not entry:
                problems.append('reception lost the reviewed author artifact of %s' % topic_id)
                continue
            if not entry.get('reviewed_revision'):
                problems.append('author artifact %s has no reviewed_revision' % topic_id)
            for kind in ('json', 'md'):
                recorded = entry.get('%s_sha256' % kind)
                relative = '%s/%s.%s' % (DELIVERY_DIR, topic_id, kind)
                if not recorded:
                    problems.append('author artifact %s has no %s_sha256' % (topic_id, kind))
                elif hashlib.sha256((Path(root) / relative).read_bytes()).hexdigest() != recorded:
                    problems.append('author artifact %s.%s changed since reception; RG re-review required'
                                    % (topic_id, kind))
            if entry.get('observed_revision') != entry.get('reviewed_revision') and not entry.get('drift_note'):
                problems.append('author artifact %s was revised after review without a drift_note' % topic_id)
        decisions = batch.get('decisions') or []
        keys = {}
        for row in decisions:
            key = row.get('proposal_key')
            if key in keys:
                problems.append('reception decision declared twice: %s' % key)
            keys[key] = row
            if row.get('decision') not in DECISIONS:
                problems.append('decision %s has unknown value %r' % (key, row.get('decision')))
            if row.get('topic') not in topics:
                problems.append('decision %s topic %r is not in the batch' % (key, row.get('topic')))
            if row.get('evidence_type') not in EVIDENCE_TYPES:
                problems.append('decision %s has unknown evidence_type %r' % (key, row.get('evidence_type')))
            if row.get('product_approved') is not False:
                problems.append('decision %s must not approve the product' % key)
            if row.get('benefit_validated') is not False:
                problems.append('decision %s must not validate a benefit' % key)
            if not row.get('primary_owner'):
                problems.append('decision %s has no primary owner' % key)
            outstanding = row.get('engineering_evidence_outstanding') or []
            if not outstanding:
                problems.append('decision %s lists no outstanding engineering evidence' % key)
            if row.get('decision') == 'accepted':
                if not row.get('duplicate_of'):
                    problems.append('accepted %s must record duplicate_of existing knowledge' % key)
                if row.get('reception') in ('implemented', 'verified'):
                    problems.append('accepted %s must not claim implementation or verification' % key)
                if batch.get('acceptance_form') == 'limited_scope':
                    if not row.get('acceptance_scope'):
                        problems.append('accepted %s needs an explicit acceptance_scope' % key)
                    if not row.get('not_closing'):
                        problems.append('accepted %s must list what it does not close' % key)
            if row.get('decision') == 'needs_evidence':
                if not (row.get('kb_links') or row.get('candidate_gap')):
                    problems.append('needs_evidence %s needs kb_links or a candidate_gap' % key)
            for link in row.get('kb_links') or []:
                if not str(link).startswith(('GAP.', 'K01:', 'BR1:', 'RS2:', 'D14', 'D15', 'R00:', 'existing:')):
                    problems.append('decision %s has an unrecognised knowledge link %r' % (key, link))
            for merged in row.get('merge_with') or []:
                if not isinstance(merged, str) or '.' not in merged:
                    problems.append('decision %s has an invalid merge_with entry %r' % (key, merged))
            stages = dict(batch.get('default_stages') or {})
            stages.update(row.get('stages') or {})
            if batch.get('stage_tracking'):
                if not stages:
                    problems.append('decision %s has no five-stage record' % key)
                else:
                    for stage in STAGE_KEYS:
                        if stages.get(stage) not in STAGE_VALUES[stage]:
                            problems.append('decision %s stage %s is %r' % (key, stage, stages.get(stage)))
            entry = row.get('prior_intake')
            if entry:
                if not isinstance(entry, dict) or entry.get('batch_id') not in intake_ids:
                    problems.append('decision %s prior_intake is not a known intake batch' % key)
                if entry.get('dedupe_key') and not HEX64.match(str(entry['dedupe_key'])):
                    problems.append('decision %s prior_intake dedupe_key is not 64 hex' % key)

        counts = batch.get('counts') or {}
        actual = {name: sum(1 for row in decisions if row.get('decision') == name)
                  for name in DECISIONS}
        actual['total'] = len(decisions)
        if dict(counts) != actual:
            problems.append('reception batch %s counts %s differ from decisions %s' % (batch_id, counts, actual))

        author_keys = set()
        for topic_id in topics:
            author_keys |= _author_keys(root, topic_id)
        if set(keys) != author_keys:
            problems.append('reception batch %s keys differ from author proposals: missing=%s extra=%s'
                            % (batch_id, sorted(author_keys - set(keys)), sorted(set(keys) - author_keys)))

        needs = [key for key, row in keys.items() if row.get('decision') == 'needs_evidence']
        grouped = []
        for group in batch.get('dedupe_groups') or []:
            group_id = group.get('group_id')
            members = list(group.get('members') or [])
            grouped.extend(members)
            for field in ('mechanism', 'missing_condition', 'version_domain', 'fact_capability', 'primary_owner'):
                if not group.get(field):
                    problems.append('dedupe group %s missing %s' % (group_id, field))
            if group.get('evidence_type') not in EVIDENCE_TYPES:
                problems.append('dedupe group %s has unknown evidence_type' % group_id)
            for member in members:
                row = keys.get(member)
                if not row:
                    problems.append('dedupe group %s references unknown decision %s' % (group_id, member))
                elif row.get('decision') != 'needs_evidence':
                    problems.append('dedupe group %s includes non needs_evidence %s' % (group_id, member))
                elif row.get('primary_owner') != group.get('primary_owner'):
                    problems.append('dedupe group %s owner differs from %s' % (group_id, member))
        if sorted(grouped) != sorted(set(grouped)):
            problems.append('reception batch %s dedupe groups overlap' % batch_id)
        if set(needs) != set(grouped):
            problems.append('reception batch %s dedupe groups do not cover needs_evidence exactly: %s'
                            % (batch_id, sorted(set(needs) - set(grouped))))

        revise = {key for key, row in keys.items() if row.get('decision') == 'revise'}
        requests = {}
        for request in batch.get('revision_requests') or []:
            key = request.get('proposal_key')
            if key in requests:
                problems.append('revision request declared twice: %s' % key)
            requests[key] = request
            if key not in revise:
                problems.append('revision request %s is not a revise decision' % key)
            if not request.get('requirements') or not request.get('close_when') or not request.get('must_not'):
                problems.append('revision request %s needs requirements/close_when/must_not' % key)
            if request.get('status') != 'returned_for_revision':
                problems.append('revision request %s status must be returned_for_revision' % key)
        if set(requests) != revise:
            problems.append('revision requests do not match revise decisions: %s' % sorted(revise ^ set(requests)))

        handoff = batch.get('priority_handoff')
        if handoff:
            key = handoff.get('proposal_key')
            row = keys.get(key)
            if not row or row.get('decision') != 'needs_evidence':
                problems.append('priority handoff must target a needs_evidence decision')
            elif handoff.get('primary_owner') != row.get('primary_owner'):
                problems.append('priority handoff owner differs from the decision owner')
            if handoff.get('status') not in HANDOFF_STATUS:
                problems.append('priority handoff status must be %s' % (HANDOFF_STATUS,))
            if len(handoff.get('required_verification') or []) < 4:
                problems.append('priority handoff needs at least four verification steps')
            if not handoff.get('do_not'):
                problems.append('priority handoff needs explicit do_not limits')
            if not handoff.get('acceptance'):
                problems.append('priority handoff needs an acceptance statement')

        candidates = {}
        for key, row in keys.items():
            if row.get('candidate_gap'):
                candidates.setdefault(row['candidate_gap'], set()).add(row.get('topic'))
        for gap in batch.get('candidate_gaps') or []:
            if not str(gap.get('id') or '').startswith('GAP.'):
                problems.append('candidate gap id is not stable: %r' % gap.get('id'))
            if not gap.get('reason') or not gap.get('evidence'):
                problems.append('candidate gap %s needs reason and evidence' % gap.get('id'))
            owners = candidates.get(gap.get('id')) or set()
            if not owners:
                problems.append('candidate gap %s is not referenced by any decision' % gap.get('id'))
            elif gap.get('topic') not in owners:
                problems.append('candidate gap %s topic %r is not the topic of its decision %s'
                                % (gap.get('id'), gap.get('topic'), sorted(owners)))


def validate(root=None, index=None):
    """Return a list of pool problems. Empty list means the pool is consistent."""
    root = repo_root(root)
    data = index if index is not None else load(root)
    matrix = k01.load(root)
    problems = []

    if data.get('schema') != SCHEMA:
        problems.append('schema is not %s' % SCHEMA)
    if not data.get('revision'):
        problems.append('revision missing')
    if data.get('owner') != 'A17':
        problems.append('pool owner must be A17')
    if list(data.get('business_objectives') or []) != list(OBJECTIVES):
        problems.append('business objectives must be exactly %s' % (OBJECTIVES,))
    labels = data.get('business_objective_labels') or {}
    for objective in OBJECTIVES:
        if not labels.get(objective):
            problems.append('missing objective label for %s' % objective)

    # --- frozen prerequisite binding -----------------------------------------
    frozen = data.get('frozen_at') or {}
    matrix_file = Path(root) / 'src/perfsage/knowledge' / k01.MATRIX_FILE
    digest = hashlib.sha256(matrix_file.read_bytes()).hexdigest()
    if frozen.get('k01_matrix_sha256') != digest:
        problems.append('frozen K01 matrix digest changed: %s' % digest)
    prerequisites = data.get('prerequisites') or {}
    for key, value in prerequisites.items():
        if key == 'note' or not isinstance(value, str):
            continue
        path = value.split('#')[0]
        # Only file-like prerequisites are checked; version strings are not paths.
        if not path.endswith(('.md', '.json')):
            continue
        if not (Path(root) / path).is_file():
            problems.append('prerequisite %s points at a missing file: %s' % (key, path))

    # --- sources --------------------------------------------------------------
    catalog = {}
    for row in data.get('source_catalog') or []:
        source_id = row.get('id')
        if source_id in catalog:
            problems.append('source declared twice: %s' % source_id)
        catalog[source_id] = row
        for field in ('repository', 'pin', 'pin_kind'):
            if not row.get(field):
                problems.append('source %s missing %s' % (source_id, field))
        if row.get('pin_kind') not in PIN_KINDS:
            problems.append('source %s has unknown pin_kind %r' % (source_id, row.get('pin_kind')))
        if row.get('pin_kind') == 'commit' and not HEX40.match(str(row.get('pin'))):
            problems.append('source %s commit pin is not 40 hex' % source_id)
        mirror = row.get('mirror') or ''
        if mirror and not mirror.startswith('mirror:') and not (Path(root) / mirror).exists():
            problems.append('source %s mirror missing: %s' % (source_id, mirror))
    documents = {}
    for row in data.get('document_sources') or []:
        if row.get('id') in documents:
            problems.append('document declared twice: %s' % row.get('id'))
        documents[row.get('id')] = row
        if not str(row.get('url') or '').startswith(('https://', 'http://')):
            problems.append('document %s has no http(s) url' % row.get('id'))

    source_gaps = data.get('source_gaps') or {}
    if isinstance(source_gaps, list):
        source_gaps = {row.get('id'): row for row in source_gaps}
    for gap_id, row in source_gaps.items():
        if not row.get('missing') or not row.get('required_input'):
            problems.append('source gap %s lacks missing/required_input' % gap_id)
        for blocked in row.get('blocks') or []:
            if blocked not in TOPIC_IDS:
                problems.append('source gap %s blocks unknown topic %s' % (gap_id, blocked))

    # --- topics ---------------------------------------------------------------
    rows = data.get('topics') or []
    seen = set()
    deliverables = set()
    k01_ids = _k01_ids(matrix)
    matrix_topics = {row.get('id'): row for row in matrix.get('topics') or []}
    matrix_gaps = {gap.get('id'): gap for gap in matrix.get('gaps') or []}
    groups_of = {}
    for row in data.get('review_groups') or []:
        for topic_id in row.get('topics') or []:
            groups_of.setdefault(topic_id, []).append(row.get('id'))
    for row in rows:
        topic_id = row.get('id', '')
        if topic_id in seen:
            problems.append('topic declared twice: %s' % topic_id)
        seen.add(topic_id)
        if not TOPIC_ID.match(topic_id):
            problems.append('topic id is not stable: %r' % topic_id)
        if row.get('k01_topic') != topic_id:
            problems.append('topic %s does not bind its K01 row' % topic_id)
        if not matrix_topics.get(topic_id):
            problems.append('topic %s missing from the K01 matrix' % topic_id)
        if not row.get('name'):
            problems.append('topic %s has no name' % topic_id)
        question = row.get('question') or ''
        if len(question) < 12:
            problems.append('topic %s has no usable question' % topic_id)
        objectives = list(row.get('objectives') or [])
        if not objectives or any(value not in OBJECTIVES for value in objectives):
            problems.append('topic %s objectives invalid: %s' % (topic_id, objectives))
        if not row.get('owner'):
            problems.append('topic %s has no implementation owner' % topic_id)
        expected_group = groups_of.get(topic_id) or []
        if len(expected_group) != 1:
            problems.append('topic %s must belong to exactly one review group, got %s'
                            % (topic_id, expected_group))
        elif row.get('reviewer') != expected_group[0]:
            problems.append('topic %s reviewer %r is not its group %s'
                            % (topic_id, row.get('reviewer'), expected_group[0]))
        deliverable = row.get('deliverable') or {}
        expected_md = '%s/%s.md' % (DELIVERY_DIR, topic_id)
        expected_json = '%s/%s.json' % (DELIVERY_DIR, topic_id)
        if deliverable.get('md') != expected_md or deliverable.get('json') != expected_json:
            problems.append('topic %s deliverable paths are not canonical' % topic_id)
        for path in (deliverable.get('md'), deliverable.get('json')):
            if path in deliverables:
                problems.append('deliverable path reused: %s' % path)
            deliverables.add(path)
        anchor = row.get('checklist_anchor') or ''
        if not anchor.endswith(topic_id.lower().replace('rp', '#rp')):
            problems.append('topic %s checklist anchor does not match %s' % (topic_id, anchor))
        for source_id in row.get('sources') or []:
            if source_id not in catalog:
                problems.append('topic %s references unknown source %s' % (topic_id, source_id))
        for document_id in row.get('documents') or []:
            if document_id not in documents:
                problems.append('topic %s references unknown document %s' % (topic_id, document_id))
        if not row.get('sources') and not row.get('no_upstream_source'):
            problems.append('topic %s has neither sources nor an explicit no_upstream_source' % topic_id)
        for relative in row.get('project_refs') or []:
            if not (Path(root) / relative).exists():
                problems.append('topic %s project_ref missing: %s' % (topic_id, relative))
        existing = row.get('existing') or {}
        for reference in existing.get('k01_refs') or []:
            if reference not in k01_ids:
                problems.append('topic %s reuses unknown K01 id %s' % (topic_id, reference))
        if not existing.get('conclusion'):
            problems.append('topic %s has no existing-conclusion note' % topic_id)
        gaps = list(row.get('gaps') or [])
        if not gaps:
            problems.append('topic %s dispatches no gap' % topic_id)
        for gap_id in gaps:
            if gap_id not in matrix_gaps:
                problems.append('topic %s references unknown K01 gap %s' % (topic_id, gap_id))
            elif matrix_gaps[gap_id].get('topic') != topic_id:
                problems.append('gap %s belongs to %s' % (gap_id, matrix_gaps[gap_id].get('topic')))
        open_gaps = {gap_id for gap_id, gap in matrix_gaps.items()
                     if gap.get('topic') == topic_id and gap.get('state') == 'open'}
        if not open_gaps.issubset(set(gaps)):
            problems.append('topic %s leaves open K01 gaps undispatched: %s'
                            % (topic_id, sorted(open_gaps - set(gaps))))
    for missing in [topic_id for topic_id in TOPIC_IDS if topic_id not in seen]:
        problems.append('research topic missing from pool: %s' % missing)

    # --- review groups --------------------------------------------------------
    groups = {}
    for row in data.get('review_groups') or []:
        group_id = row.get('id')
        if group_id in groups:
            problems.append('review group declared twice: %s' % group_id)
        groups[group_id] = row
        if not GROUP_ID.match(str(group_id)):
            problems.append('review group id is not stable: %r' % group_id)
        topics = list(row.get('topics') or [])
        if len(topics) != 4:
            problems.append('review group %s must cover 4 topics' % group_id)
        deliverable = row.get('deliverable') or {}
        if deliverable.get('md') != '%s/%s.md' % (REVIEW_DIR, group_id) or \
                deliverable.get('json') != '%s/%s.json' % (REVIEW_DIR, group_id):
            problems.append('review group %s deliverable paths are not canonical' % group_id)
        if not row.get('name') or not row.get('scope'):
            problems.append('review group %s lacks name/scope' % group_id)
    for missing in [group_id for group_id in GROUP_IDS if group_id not in groups]:
        problems.append('review group missing from pool: %s' % missing)
    covered = [topic_id for row in groups.values() for topic_id in row.get('topics') or []]
    if sorted(covered) != sorted(TOPIC_IDS):
        problems.append('review groups must cover every topic exactly once: %s' % sorted(covered))

    # --- dispatch rules -------------------------------------------------------
    rules = data.get('dispatch_rules') or {}
    for key in REQUIRED_RULES:
        value = rules.get(key)
        if isinstance(value, str) and value.strip():
            continue
        if isinstance(value, list) and value:
            continue
        problems.append('dispatch rule missing or empty: %s' % key)
    handoff = data.get('handoff_rules') or {}
    if list(handoff.get('disposition_vocabulary') or []) != list(DISPOSITIONS):
        problems.append('handoff disposition vocabulary must be %s' % (DISPOSITIONS,))
    if not handoff.get('to_implementer') or not handoff.get('implementation_requires'):
        problems.append('handoff rules incomplete')

    # --- review reception -----------------------------------------------------
    _validate_reception(root, data, problems, set(groups))
    return problems


def summary(index=None, root=None):
    """Small deterministic summary used by tests and the handoff."""
    data = index if index is not None else load(root)
    rows = data.get('topics') or []
    by_objective = {objective: 0 for objective in OBJECTIVES}
    for row in rows:
        for objective in row.get('objectives') or []:
            by_objective[objective] = by_objective.get(objective, 0) + 1
    source_ids = [row.get('id') for row in data.get('source_catalog') or []]
    pins = {}
    for row in data.get('source_catalog') or []:
        pins[row.get('pin_kind')] = pins.get(row.get('pin_kind'), 0) + 1
    decisions = all_receipt_decisions(data)
    decision_counts = {name: sum(1 for row in decisions if row.get('decision') == name)
                       for name in DECISIONS}
    return dict(
        revision=data.get('revision'),
        topics=len(rows),
        review_groups=len(data.get('review_groups') or []),
        sources=len(source_ids),
        source_pins=pins,
        documents=len(data.get('document_sources') or []),
        source_gaps=len(data.get('source_gaps') or []),
        dispatchable_gaps=sum(len(row.get('gaps') or []) for row in rows),
        topics_without_upstream=sum(1 for row in rows if not row.get('sources')),
        by_objective=by_objective,
        review_batches=len(receipts(data)),
        review_decisions=len(decisions),
        decision_counts=decision_counts,
        dedupe_groups=len(dedupe_groups(data)),
        revision_requests=len(revision_requests(data)),
        priority_handoffs=len(priority_handoffs(data)),
    )
