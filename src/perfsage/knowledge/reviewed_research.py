"""Bounded, immutable research-admission receipts, never online rule activation.

The first-round research pool remains frozen.  New reviews append to an explicit
previous snapshot; concurrent branches have distinct identities and are never
silently merged.  Only trusted coordination code registers these metadata.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile

SCHEMA = 'reviewed-research-intake/1'
QUERY_SCHEMA = 'reviewed-research-query/1'
ASSET = 'reviewed_research_intake.json'
MAX_BYTES = 1024 * 1024
MAX_RECORDS = 256
DECISIONS = ('accepted', 'revise', 'needs_evidence', 'rejected')
AXES = ('mechanism', 'missing_condition', 'version_domain', 'fact_capability')


class ReviewIntakeError(ValueError):
    """Malformed, conflicting or corrupt immutable admission metadata."""


def _canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True,
                      separators=(',', ':'), allow_nan=False).encode('utf8')


def _digest(data):
    return hashlib.sha256(_canonical(data)).hexdigest()


def dedupe_key(axes):
    """Exact four-axis identity; shared labels alone cannot merge mechanisms."""
    if not isinstance(axes, dict) or set(axes) != set(AXES):
        raise ReviewIntakeError('dedupe axes must be exactly %s' % (AXES,))
    if any(not axes[key] for key in AXES):
        raise ReviewIntakeError('empty dedupe axis')
    return _digest(axes)


def _sha(value):
    return (isinstance(value, str) and len(value) == 64
            and all(char in '0123456789abcdef' for char in value))


def _binding(binding):
    relative = binding.get('path')
    if (not isinstance(relative, str) or not relative or '\\' in relative
            or ':' in relative or relative.startswith('/')
            or '..' in relative.split('/') or not _sha(binding.get('sha256'))):
        raise ReviewIntakeError('invalid relative artifact binding')


def _validate_batch(batch):
    if not isinstance(batch, dict) or not batch.get('batch_id'):
        raise ReviewIntakeError('review batch id missing')
    if type(batch.get('revision')) is not int or batch['revision'] < 1:
        raise ReviewIntakeError('review revision must be positive integer')
    if not batch.get('review_group') or not batch.get('review_bindings'):
        raise ReviewIntakeError('review provenance missing')
    for binding in batch['review_bindings']:
        _binding(binding)
    rows = batch.get('decisions')
    if not isinstance(rows, list) or not rows or len(rows) > MAX_RECORDS:
        raise ReviewIntakeError('invalid review decision count')
    seen = set()
    for row in rows:
        key = row.get('proposal_key')
        if not key or key in seen:
            raise ReviewIntakeError('missing/duplicate proposal key')
        seen.add(key)
        if row.get('decision') not in DECISIONS:
            raise ReviewIntakeError('unknown research decision')
        expected = ('research_accepted' if row['decision'] == 'accepted'
                    else row['decision'])
        if row.get('research_state') != expected:
            raise ReviewIntakeError('research and implementation states conflated')
        if row.get('implementation_state') != 'not_assessed':
            raise ReviewIntakeError('research receipt cannot approve implementation')
        if row.get('native_validation') != 'not_run':
            raise ReviewIntakeError('research receipt cannot attest native validation')
        if row.get('release_approved') is not False or row.get('benefit') is not None:
            raise ReviewIntakeError('research receipt cannot approve release or benefit')
        if 'accepted_scope' not in row or (row['decision'] == 'accepted'
                                           and not row['accepted_scope']):
            raise ReviewIntakeError('accepted proposal needs explicit admitted scope')
        for field in ('owner', 'not_admitted', 'missing_evidence',
                      'consumer_refs', 'author_bindings', 'next_action'):
            if not row.get(field):
                raise ReviewIntakeError('proposal %s missing %s' % (key, field))
        if row.get('dedupe_key') != dedupe_key(row.get('dedupe_axes')):
            raise ReviewIntakeError('proposal dedupe identity mismatch')
        for binding in row['author_bindings']:
            _binding(binding)


def _seal(data):
    result = copy.deepcopy(data)
    result.pop('snapshot_id', None)
    result['snapshot_id'] = _digest(result)
    return result


def validate(data):
    """Raise on invalid shape, content identity or contradictory admissions."""
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise ReviewIntakeError('unexpected review intake schema')
    if type(data.get('revision')) is not int or data['revision'] < 0:
        raise ReviewIntakeError('invalid snapshot revision')
    batches = data.get('batches')
    if not isinstance(batches, list) or len(batches) != data['revision']:
        raise ReviewIntakeError('snapshot revision does not match append count')
    seen = set()
    count = 0
    for batch in batches:
        _validate_batch(batch)
        key = (batch['batch_id'], batch['revision'])
        if key in seen:
            raise ReviewIntakeError('duplicate batch revision')
        seen.add(key)
        count += len(batch['decisions'])
    if count > MAX_RECORDS or len(_canonical(data)) > MAX_BYTES:
        raise ReviewIntakeError('review snapshot exceeds bounded metadata size')
    if data.get('snapshot_id') != _seal(data)['snapshot_id']:
        raise ReviewIntakeError('review snapshot identity mismatch')
    return data


def load(path=None):
    """Read a fixed path, packaged default, or exact packaged-prefix content ID.

    Only a lowercase 64-character SHA256 string selects a content ID. ``Path``
    keeps explicit path semantics. IDs outside the packaged append-only lineage
    require their explicit saved path; no branch discovery or latest lookup.
    """
    if isinstance(path, str) and _sha(path):
        data = load()
        # Borrow existing batches while hashing; clone only the matching prefix.
        # The input is already bounded/validated, including its original fields.
        prefix = {key: value for key, value in data.items()
                  if key not in ('snapshot_id', 'revision', 'batches')}
        prefix['batches'] = []
        for revision in range(data['revision'] + 1):
            if revision:
                prefix['batches'].append(data['batches'][revision - 1])
            prefix['revision'] = revision
            if _digest(prefix) == path:
                return dict(copy.deepcopy(prefix), snapshot_id=path)
        raise ReviewIntakeError('unknown fixed review snapshot id: %s' % path)
    target = Path(path) if path is not None else Path(__file__).with_name(ASSET)
    try:
        with target.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ReviewIntakeError('review snapshot exceeds read bound')
        data = json.loads(raw.decode('utf8'))
    except (OSError, UnicodeError, ValueError) as error:
        raise ReviewIntakeError('review snapshot unreadable: %s' % error) from error
    return validate(data)


def append_batch(previous, batch):
    """Pure append/replay. Conflicts fail before touching any saved object."""
    data = (load(previous) if isinstance(previous, (str, Path)) else
            validate(previous) if previous is not None else
            _seal(dict(schema=SCHEMA, revision=0, batches=[])))
    _validate_batch(batch)
    key = (batch['batch_id'], batch['revision'])
    for existing in data['batches']:
        if (existing['batch_id'], existing['revision']) == key:
            if _canonical(existing) != _canonical(batch):
                raise ReviewIntakeError('batch revision already bound to another digest')
            return copy.deepcopy(data)
        if existing['batch_id'] == batch['batch_id'] and existing['revision'] > batch['revision']:
            raise ReviewIntakeError('cannot append an older batch revision')
    result = copy.deepcopy(data)
    result['batches'].append(copy.deepcopy(batch))
    result['revision'] += 1
    return validate(_seal(result))


def register_batch(directory, batch, previous=None):
    """Atomically publish a content-addressed snapshot, returning its explicit path.

    There is no mutable latest pointer: parallel registrations branch from their
    explicit previous input. A complete temp file is linked exclusively into the
    same directory; a crash cannot expose a partially written snapshot.
    """
    data = append_batch(previous, batch)
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (data['snapshot_id'] + '.json')
    raw = _canonical(data) + b'\n'
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix='.review-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(str(temporary), str(target))
        except FileExistsError:
            if target.read_bytes() != raw:
                raise ReviewIntakeError('content-addressed snapshot collision')
    finally:
        if temporary is not None:
            temporary.unlink()
    return target


def query(snapshot=None, *, owner=None, decision=None, latest=True):
    """Bounded projection retaining snapshot identity and complete receipt history."""
    if decision is not None and decision not in DECISIONS:
        raise ReviewIntakeError('unknown decision filter')
    if type(latest) is not bool:
        raise ReviewIntakeError('latest must be boolean')
    data = (validate(snapshot) if isinstance(snapshot, dict) else load(snapshot))
    rows = []
    for batch in data['batches']:
        rows.extend(dict(copy.deepcopy(row), batch_id=batch['batch_id'],
                         review_revision=batch['revision'],
                         review_group=batch['review_group'],
                         review_bindings=copy.deepcopy(batch['review_bindings']))
                    for row in batch['decisions'])
    if latest:
        # Explicit append order is knowledge revision order, not wall-clock time.
        last = {row['proposal_key']: row for row in rows}
        rows = list(last.values())
    rows = [row for row in rows if (owner is None or row['owner'] == owner)
            and (decision is None or row['decision'] == decision)]
    return dict(schema=QUERY_SCHEMA, snapshot_id=data['snapshot_id'],
                revision=data['revision'], filters=dict(owner=owner, decision=decision,
                                                       latest=latest),
                total=len(rows), decisions=rows)


def verify_bindings(snapshot, root):
    """Explicit current-checkout check; drift never rewrites historical receipts."""
    data = validate(snapshot) if isinstance(snapshot, dict) else load(snapshot)
    records = {}
    for batch in data['batches']:
        for binding in batch['review_bindings']:
            records[(binding['path'], binding['sha256'])] = binding
        for row in batch['decisions']:
            for binding in row['author_bindings']:
                records[(binding['path'], binding['sha256'])] = binding
    result = []
    base = Path(root).resolve()
    for binding in records.values():
        path = base / binding['path']
        # Symlinks must not turn a declared repository artifact into host access.
        if base not in path.resolve().parents:
            raise ReviewIntakeError('artifact escapes repository')
        try:
            with path.open('rb') as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ReviewIntakeError('bound artifact exceeds metadata read limit')
            actual = hashlib.sha256(raw).hexdigest()
            state = 'matches' if actual == binding['sha256'] else 'historical_or_changed'
        except FileNotFoundError:
            actual, state = None, 'unavailable'
        result.append(dict(binding, actual_sha256=actual, state=state))
    return dict(snapshot_id=data['snapshot_id'], bindings=result)
