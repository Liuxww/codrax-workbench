"""Freeze explicitly supplied auxiliary metadata; never infer analysis facts.

The existing source_contexts acquisition boundary supplies either an inline
optimization_evidence object or optimization_evidence_ref={path, sha256}.
There is no discovery, network access, Trace read, source research or rule here.
"""
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .contracts import stable_id
from .execution_control import check_cancelled

MAX_DOCUMENT = 2 * 1024 * 1024
MAX_SOURCE = 1024 * 1024
MAX_SITES = 16
MAX_SOURCE_TOTAL = 16 * 1024 * 1024


class EvidenceInputError(ValueError):
    pass


def _publish_bytes(path, data):
    # Source bytes must remain exact on Windows too: a text writer would
    # translate LF to CRLF and invalidate the supplied source digest.
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        try: os.unlink(temporary)
        except FileNotFoundError: pass


def _hex(value):
    return (isinstance(value, str) and len(value) == 64 and
            all(c in '0123456789abcdef' for c in value))


def _bounded_shape(value):
    pending = [(value, 0)]; nodes = 0; characters = 0
    while pending:
        item, depth = pending.pop(); nodes += 1
        if depth > 64 or nodes > 65536: raise EvidenceInputError('evidence_document_shape_limit')
        if isinstance(item, str): characters += len(item)
        elif isinstance(item, (dict, list)):
            if len(item) > 65536 - nodes: raise EvidenceInputError('evidence_document_shape_limit')
            if isinstance(item, dict):
                if any(not isinstance(key, str) for key in item): raise EvidenceInputError('evidence_document_invalid_key')
                characters += sum(len(key) for key in item)
                pending.extend((x, depth + 1) for x in item.values())
            else: pending.extend((x, depth + 1) for x in item)
        elif type(item) is int and item.bit_length() > 512: raise EvidenceInputError('evidence_integer_size_limit')
        elif type(item) not in (int, float, bool, type(None)): raise EvidenceInputError('evidence_document_invalid_type')
        if characters > MAX_DOCUMENT: raise EvidenceInputError('evidence_document_oversized')


def _encode(value):
    _bounded_shape(value)
    result = json.dumps(value, sort_keys=True, ensure_ascii=False,
                        allow_nan=False, separators=(',', ':')).encode('utf8')
    if len(result) > MAX_DOCUMENT: raise EvidenceInputError('evidence_document_oversized')
    return result


def _read(path, limit, cancelled):
    """Validate the same opened regular file; reject links and special files."""
    check_cancelled(cancelled)
    before = path.lstat()
    if (stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode) or
            getattr(before, 'st_file_attributes', 0) & 0x400):
        raise EvidenceInputError('evidence_file_not_regular')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(str(path), flags)
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > limit:
            raise EvidenceInputError('evidence_file_oversized_or_special')
        if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
            raise EvidenceInputError('evidence_file_changed')
        chunks = []; size = 0
        while True:
            check_cancelled(cancelled)
            chunk = stream.read(min(16384, limit + 1 - size))
            if not chunk: break
            chunks.append(chunk); size += len(chunk)
            if size > limit: raise EvidenceInputError('evidence_file_oversized_or_special')
        after = os.fstat(stream.fileno())
        if (opened.st_size, opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise EvidenceInputError('evidence_file_changed')
    return b''.join(chunks)


def _inside(root, name):
    if not isinstance(name, str) or not name or '\x00' in name:
        raise EvidenceInputError('evidence_path_invalid')
    raw = Path(name)
    # Explicit metadata can name an absolute file, but it still has to be
    # contained by the authorized data directory; no parent-directory search.
    path = raw if raw.is_absolute() else root / raw
    try: relative = path.absolute().relative_to(root)
    except ValueError: raise EvidenceInputError('evidence_path_outside_input')
    cursor = root
    for part in relative.parts:
        if part in ('.', '..'): raise EvidenceInputError('evidence_path_outside_input')
        cursor = cursor / part
        info = cursor.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise EvidenceInputError('evidence_path_link_rejected')
    resolved = path.resolve()
    try: resolved.relative_to(root)
    except ValueError: raise EvidenceInputError('evidence_path_outside_input')
    return resolved


def _document(data):
    # Bounded metadata, not a Trace/fact projection. Reject pathological JSON
    # shape before allocating its object graph.
    if len(data) > MAX_DOCUMENT: raise EvidenceInputError('evidence_document_oversized')
    depth = 0; nodes = 0; digits = 0; quoted = False; escaped = False
    for x in data:
        if quoted:
            if escaped: escaped = False
            elif x == 92: escaped = True
            elif x == 34: quoted = False
        elif x == 34: quoted = True; digits = 0
        elif x in (91, 123):
            depth += 1; nodes += 1
            if depth > 64: raise EvidenceInputError('evidence_document_shape_limit')
        elif x in (93, 125): depth -= 1
        elif x == 44: nodes += 1
        if not quoted:
            digits = digits + 1 if 48 <= x <= 57 else 0
            if digits > 128: raise EvidenceInputError('evidence_integer_size_limit')
        if nodes > 65536: raise EvidenceInputError('evidence_document_shape_limit')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise EvidenceInputError('evidence_duplicate_json_key')
            result[key] = value
        return result
    def constant(_): raise EvidenceInputError('evidence_nonfinite_number')
    return json.loads(data.decode('utf8'), object_pairs_hook=unique, parse_constant=constant)


def _semantic(value):
    """Location-independent binding identity, not a business decision."""
    if isinstance(value, dict):
        return {key: _semantic(item) for key, item in value.items() if key != 'snapshot_path'}
    if isinstance(value, list): return [_semantic(item) for item in value]
    return value


def evidence_identities(sources):
    """Conditional addition: tasks without evidence retain their old identity."""
    result = []
    for source in sources:
        if not any(key in source for key in ('optimization_evidence', 'optimization_evidence_asset', 'optimization_evidence_intake')): continue
        result.append(dict(source_id=source.get('source_id'),
            evidence=_semantic(source.get('optimization_evidence')),
            asset={key: value for key, value in (source.get('optimization_evidence_asset') or {}).items() if key != 'path'},
            intake=_semantic(source.get('optimization_evidence_intake'))))
    return result


def _sites(context):
    for key in ('change_site', 'enablement_site'):
        if key in context:
            if not isinstance(context[key], dict): raise EvidenceInputError('evidence_source_site_invalid')
            yield context[key]
    # Reserved for native strategies with multiple actual modification sites;
    # importing them does not itself make a strategy support multi-site edits.
    if 'change_sites' in context:
        sites = context['change_sites']
        if not isinstance(sites, dict): raise EvidenceInputError('evidence_source_site_invalid')
        for site in sites.values():
            if not isinstance(site, dict): raise EvidenceInputError('evidence_source_site_invalid')
            yield site


def _source_context(source, contexts, aliases):
    keys = [source['path']] + list((aliases or {}).get(source['path'], []))
    candidates = []
    for key in dict.fromkeys(keys):
        value = contexts.get(key)
        if isinstance(value, dict) and any(name in value for name in ('optimization_evidence', 'optimization_evidence_ref')):
            candidates.append(value)
    if not candidates: return {}
    if any(value != candidates[0] for value in candidates[1:]):
        raise EvidenceInputError('evidence_source_context_ambiguous')
    return candidates[0]


def freeze_sources(run, sources, contexts=None, *, cancelled=lambda: False, aliases=None):
    """Bind explicit metadata to source identities before native job creation.

    Failures remain optional intake diagnostics. Cancellation still propagates.
    Frozen receipts are reused on resume, never silently reread from originals.
    """
    run = Path(run).resolve(); contexts = contexts if isinstance(contexts, dict) else {}; receipts = {}
    frozen_blobs = {}; retained_source_bytes = 0
    for source in sources:
        check_cancelled(cancelled)
        try:
            context = _source_context(source, contexts, aliases)
            inline = context.get('optimization_evidence', source.get('optimization_evidence'))
            reference = context.get('optimization_evidence_ref', source.get('optimization_evidence_ref'))
            if inline is None and reference is None: continue
            source.pop('optimization_evidence', None)
            if inline is not None and reference is not None:
                raise EvidenceInputError('evidence_inputs_ambiguous')
            root = Path(context.get('data_directory') or source.get('data_directory') or Path(source['path']).parent).resolve()
            binding = dict(source_id=source['source_id'], trace_sha256=source['sha256'])
            if not _hex(binding['trace_sha256']): raise EvidenceInputError('evidence_source_identity_invalid')
            if inline is not None: _bounded_shape(inline)
            descriptor = reference if reference is not None else _semantic(inline)
            identity = stable_id('optimization-evidence-input', [binding, descriptor])
            receipt_path = run / 'optimization-evidence' / (identity + '.json')
            if receipt_path.is_file():
                saved_bytes = _read(receipt_path, MAX_DOCUMENT, cancelled)
                saved = _document(saved_bytes)
                if (not isinstance(saved, dict) or saved.get('schema') != 'optimization-evidence-input/1' or
                        saved.get('binding') != binding or saved.get('input_identity') != identity or
                        not isinstance(saved.get('context'), dict) or not _hex(saved.get('input_sha256'))):
                    raise EvidenceInputError('evidence_frozen_receipt_identity_mismatch')
                # The resulting canonical digest is recomputed below, so a
                # changed receipt cannot quietly retain a previous fingerprint.
                frozen = saved['context']; input_hash = saved['input_sha256']
            else:
                if reference is not None:
                    if (not isinstance(reference, dict) or set(reference) != {'path', 'sha256'} or
                            not _hex(reference['sha256'])):
                        raise EvidenceInputError('evidence_reference_invalid')
                    data = _read(_inside(root, reference['path']), MAX_DOCUMENT, cancelled)
                    input_hash = hashlib.sha256(data).hexdigest()
                    if input_hash != reference['sha256']: raise EvidenceInputError('evidence_document_hash_mismatch')
                    bundle = _document(data)
                    if (not isinstance(bundle, dict) or bundle.get('schema') != 'optimization-evidence-bundle/1' or
                            bundle.get('trace_sha256') != binding['trace_sha256']):
                        raise EvidenceInputError('evidence_bundle_source_mismatch')
                    frozen = bundle.get('evidence')
                else:
                    data = _encode(inline); input_hash = hashlib.sha256(_encode(_semantic(inline))).hexdigest()
                    frozen = _document(data)
                if not isinstance(frozen, dict): raise EvidenceInputError('evidence_document_not_object')
                # These are input bindings, not fabricated build/run semantics.
                for key, value in binding.items():
                    if key in frozen and frozen[key] != value: raise EvidenceInputError('evidence_binding_conflict')
                    frozen[key] = value
                sites = list(_sites(frozen))
                if len(sites) > MAX_SITES: raise EvidenceInputError('evidence_source_count_limit')
                for site in sites:
                    check_cancelled(cancelled)
                    expected = site.get('sha256')
                    if not _hex(expected): raise EvidenceInputError('evidence_source_hash_invalid')
                    original = _inside(root, site.get('snapshot_path'))
                    if expected not in frozen_blobs:
                        data = _read(original, MAX_SOURCE, cancelled)
                        if hashlib.sha256(data).hexdigest() != expected: raise EvidenceInputError('evidence_source_hash_mismatch')
                        data.decode('utf8')
                        retained_source_bytes += len(data)
                        if retained_source_bytes > MAX_SOURCE_TOTAL: raise EvidenceInputError('evidence_source_bytes_limit')
                        target = run / 'optimization-evidence' / 'blobs' / (expected + '.source')
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if target.exists():
                            if hashlib.sha256(_read(target, MAX_SOURCE, cancelled)).hexdigest() != expected:
                                raise EvidenceInputError('evidence_frozen_source_corrupt')
                        else: _publish_bytes(target, data)
                        frozen_blobs[expected] = str(target)
                    site['snapshot_path'] = frozen_blobs[expected]
                saved = dict(schema='optimization-evidence-input/1', binding=binding,
                    input_identity=identity, input_sha256=input_hash, context=frozen)
                # Mechanical capability hint from an already decoded document.
                # Persist only for newly frozen assets. Existing receipts are
                # immutable and must not be upgraded/re-read on resume.
                extension = frozen.get('cross_frame_observations')
                if (isinstance(extension, dict) and isinstance(extension.get('schema'), str)
                        and len(extension['schema']) <= 128):
                    saved['intake_sections'] = {'cross_frame_observations': extension['schema']}
                receipt_path.parent.mkdir(parents=True, exist_ok=True)
                saved_bytes = _encode(saved)
                _publish_bytes(receipt_path, saved_bytes)
            digest = hashlib.sha256(_encode(_semantic(frozen))).hexdigest()
            source['optimization_evidence_asset'] = dict(schema='optimization-evidence-asset/1',
                path=str(receipt_path), sha256=hashlib.sha256(saved_bytes).hexdigest(), bytes=len(saved_bytes))
            source['optimization_evidence_intake'] = dict(schema='optimization-evidence-intake/1',
                status='frozen', input_identity=identity, input_sha256=input_hash, evidence_sha256=digest)
            # The hint grants no facts, causal support or completeness. Native
            # consumers still verify the SAME asset and every bound call.
            sections = saved.get('intake_sections')
            if (isinstance(sections, dict) and set(sections) == {'cross_frame_observations'}
                    and isinstance(sections['cross_frame_observations'], str)
                    and len(sections['cross_frame_observations']) <= 128):
                source['optimization_evidence_intake']['sections'] = dict(sections)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            check_cancelled(cancelled)
            source.pop('optimization_evidence', None)
            source.pop('optimization_evidence_asset', None)
            source['optimization_evidence_intake'] = dict(schema='optimization-evidence-intake/1',
                status='unavailable', reason=str(exc) if isinstance(exc, EvidenceInputError) else 'evidence_input_unavailable_or_invalid')
        receipts[source['source_id']] = source['optimization_evidence_intake']
    return receipts
