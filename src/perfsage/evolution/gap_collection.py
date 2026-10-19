"""Bounded saved-native audit ingestion into the existing offline gap ledger.

Routes are explicitly reviewed, immutable assets. No Trace access, root-cause
decision, model call, live source selection, or capability activation occurs here.
"""
import json
import logging
from pathlib import Path
import re
import sqlite3

from . import gaps
from .pipeline import _write_owned
from .review import read_json
from .store import digest

LOG = logging.getLogger(__name__)
SCHEMA = 'analysis-gap-collection-binding/1'
RECEIPT = 'analysis-gap-collection-receipt/1'
PRODUCER = 'native/unit_optimization_advisor.cpp::project_optimization_advice'
MAX_ROUTES = 128
MAX_FINDINGS = 128
MAX_GAPS_PER_FINDING = 32
MAX_REFS = 64
MAX_BINDING_BYTES = 256 * 1024


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('exact SHA256 identity required')
    return value


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode('utf8')) > 512:
        raise ValueError('bounded nonempty metadata string required')
    return value


def register_binding(store, binding):
    """Publish a caller-authorized routing revision, never infer its semantics.

    Deployment owns selection of the returned ID. Research review and routing
    approval references are evidence links, not production capability approval.
    """
    if not isinstance(binding, dict) or binding.get('schema') != SCHEMA:
        raise ValueError('explicit collection binding schema required')
    if len(json.dumps(binding, ensure_ascii=False, allow_nan=False).encode('utf8')) > MAX_BINDING_BYTES:
        raise ValueError('collection binding exceeds metadata bound')
    _text(binding.get('routing_revision'))
    if binding.get('objective') not in ('jank', 'startup', 'interaction_latency'):
        raise ValueError('unsupported analysis objective')
    gaps._source(store, binding.get('source_snapshot'))
    routes = binding.get('routes')
    if not isinstance(routes, list) or not 1 <= len(routes) <= MAX_ROUTES:
        raise ValueError('bounded explicit routes required')
    seen = set()
    for route in routes:
        if not isinstance(route, dict) or route.get('producer') != PRODUCER:
            raise ValueError('unsupported native audit producer')
        key = (_text(route.get('root_cause_id')), _text(route.get('reason')))
        if key in seen:
            raise ValueError('ambiguous native audit route')
        seen.add(key)
        if route.get('kind') not in gaps.KINDS or route['kind'] == 'evaluation_counterexample':
            raise ValueError('native audit requires explicit non-evaluation kind')
        for field in ('topic', 'implementation_target', 'research_question', 'review_ref'):
            _text(route.get(field))
        gaps._strings(route.get('version_domain'), 'version_domain', True)
        gaps._strings(route.get('fact_capabilities'), 'fact_capabilities')
        refs = gaps._strings(route.get('source_evidence_refs'), 'source_evidence_refs', True)
        if len(refs) > MAX_REFS or any(len(ref.encode('utf8')) > 512 for ref in refs):
            raise ValueError('route evidence references exceed metadata bound')
    identity = digest(binding)
    _write_owned(store, 'gap-collection-bindings', identity, binding)
    return identity


def _binding(store, identity):
    identity = _sha(identity)
    directory = store.root / 'gap-collection-bindings'
    path = directory / (identity + '.json')
    if directory.is_symlink() or path.is_symlink():
        raise ValueError('collection binding link forbidden')
    value = read_json(path)
    if digest(value) != identity:
        raise ValueError('collection binding changed')
    # Revalidate the original pinned source and route contract on recovery.
    if register_binding(store, value) != identity:
        raise ValueError('collection binding identity changed')
    return value


def _saved_receipt(path, identity):
    if not path.exists():
        return dict(schema=RECEIPT, collection_identity=identity, cursor=0,
                    matched=0, unrouted=0, invalid=0, omitted=0, not_recorded=0, references=[], route_requests={})
    value = read_json(path)
    checksum = value.pop('receipt_digest', None)
    if digest(value) != checksum:
        raise ValueError('collection receipt content changed')
    if value.get('schema') != RECEIPT or value.get('collection_identity') != identity:
        raise ValueError('collection receipt identity changed')
    for field in ('cursor', 'matched', 'unrouted', 'invalid', 'omitted', 'not_recorded'):
        if type(value.get(field)) is not int or value[field] < 0:
            raise ValueError('collection receipt counter invalid')
    if not isinstance(value.get('route_requests'), dict) or len(value['route_requests']) > MAX_ROUTES:
        raise ValueError('collection route cache exceeds metadata bound')
    return value


def _audit_view(finding):
    """Resolve the current top-level field and explicit legacy nested field.

    Native project_optimization_advice writes directly on the finding, even
    when a separate base-analysis result object exists. Two recorded containers
    must agree in full; malformed or conflicting copies cannot select a winner.
    """
    name = 'native_optimization_audit'
    paths = []
    values = []
    if name in finding:
        paths.append('/' + name)
        values.append(finding[name])
    if 'result' in finding and not isinstance(finding['result'], dict):
        return None, paths + ['/result'], 'invalid_legacy_result_container'
    result = finding.get('result', {})
    if name in result:
        paths.append('/result/' + name)
        values.append(result[name])
    if not values:
        return None, paths, 'not_recorded'
    if any(not isinstance(value, dict) or not isinstance(value.get('gaps'), list) for value in values):
        return None, paths, 'invalid_audit_container'
    if len(values) == 2 and values[0] != values[1]:
        return None, paths, 'conflicting_audit_containers'
    return values[0], paths, None


def collect_published(store, result_path, *, binding_id, artifact_sha256, run_id,
                      receipt_dir, max_findings=MAX_FINDINGS):
    """Collect one resumable batch after the registered result was published.

    The caller must supply its already-authorized artifact path and registered
    digest, and a server-selected immutable binding ID; this is not an HTTP input
    validator. ResultReader guards file identity while reading. The registered
    digest is a publication reference, not a claim that this module rehashed it.
    Ordinary ingestion failures are returned and logged separately from analysis.
    Cancellation, MemoryError and process termination are deliberately propagated.
    """
    from perfsage.report_recovery import atomic_json
    from perfsage.vnext.result_store import ResultFindings
    _sha(artifact_sha256)
    _text(run_id)
    if type(max_findings) is not int or not 1 <= max_findings <= MAX_FINDINGS:
        raise ValueError('collection batch exceeds metadata bound')
    reference = dict(run_id=run_id, artifact_sha256=artifact_sha256, binding_id=binding_id)
    identity = digest(reference)
    receipt_path = Path(receipt_dir) / (identity + '.json')
    receipt = dict(schema=RECEIPT, collection_identity=identity, reference=reference,
                   coverage='finding_native_optimization_audit_only', cursor=0,
                   matched=0, unrouted=0, invalid=0, omitted=0, not_recorded=0, references=[], route_requests={})
    try:
        receipt = dict(_saved_receipt(receipt_path, identity), reference=reference,
                       coverage='finding_native_optimization_audit_only')
        if binding_id is None or store is None:
            receipt.update(status='not_configured', reason='frozen_source_and_routing_binding_missing')
        else:
            binding = _binding(store, binding_id)
            routes = {(row['root_cause_id'], row['reason']): row for row in binding['routes']}
            findings = ResultFindings(result_path)
            total = len(findings)
            if receipt['cursor'] > total:
                raise ValueError('collection cursor exceeds saved population')
            stop = min(total, receipt['cursor'] + max_findings)
            for position in range(receipt['cursor'], stop):
                finding = findings[position]
                if not isinstance(finding, dict):
                    raise ValueError('saved finding must be an object')
                audit, containers, audit_issue = _audit_view(finding)
                prefix = 'artifact:' + artifact_sha256 + '#findings/' + str(position)
                if audit_issue == 'not_recorded':
                    receipt['not_recorded'] += 1
                audit_rows = audit['gaps'] if audit is not None else []
                matched = unrouted = 0
                invalid = int(audit_issue not in (None, 'not_recorded'))
                refs = []
                if invalid:
                    refs.append(dict(status='invalid_audit', reason=audit_issue,
                                     evidence_refs=[prefix + path for path in containers]))
                for offset, row in enumerate(audit_rows[:MAX_GAPS_PER_FINDING]):
                    locations = [prefix + path + '/gaps/' + str(offset) for path in containers]
                    if not isinstance(row, dict):
                        invalid += 1
                        refs.append(dict(status='invalid_gap', reason='gap_must_be_object', evidence_refs=locations))
                        continue
                    reason, mechanism = row.get('reason'), row.get('root_cause_id')
                    if not isinstance(reason, str) or not isinstance(mechanism, str):
                        invalid += 1
                        refs.append(dict(status='invalid_gap', reason='gap_identity_must_be_text', evidence_refs=locations))
                        continue
                    location = locations[0]
                    route = routes.get((mechanism, reason))
                    if route is None:
                        unrouted += 1
                        refs.append(dict(status='unrouted', reason=reason[:256], mechanism_id=mechanism[:256],
                                         evidence_ref=location, evidence_refs=locations))
                        continue
                    observation = dict(objective=binding['objective'], kind=route['kind'],
                        mechanism_id=mechanism, missing_condition=reason,
                        topic=route['topic'], version_domain=route['version_domain'],
                        fact_capabilities=route['fact_capabilities'], source_snapshot=binding['source_snapshot'],
                        source_evidence_refs=route['source_evidence_refs'] + locations + [route['review_ref']],
                        implementation_target=route['implementation_target'],
                        research_question=route['research_question'])
                    if route.get('gap_ref'):
                        observation['gap_ref'] = route['gap_ref']
                    route_key = digest([mechanism, reason])
                    observed = receipt['route_requests'].get(route_key)
                    if observed is None:
                        observed = gaps.observe(store, observation)
                        receipt['route_requests'][route_key] = dict(observed, created=False)
                    refs.append(dict(status='associated', evidence_ref=location, evidence_refs=locations, **observed))
                    matched += 1
                # An interruption before this checkpoint can replay observe;
                # its existing SQLite/immutable-asset idempotency is authoritative.
                receipt['matched'] += matched
                receipt['unrouted'] += unrouted
                receipt['invalid'] += invalid
                receipt['omitted'] += max(0, len(audit_rows) - MAX_GAPS_PER_FINDING)
                retained = receipt['references'] + refs
                receipt['references'] = retained[:MAX_REFS]
                receipt['reference_omitted'] = receipt.get('reference_omitted', 0) + max(0, len(retained) - MAX_REFS)
                receipt['cursor'] = position + 1
            receipt['total_findings'] = total
            receipt['status'] = ('not_recorded' if total == 0 else 'pending' if receipt['cursor'] < total else
                'partial' if any(receipt[key] for key in ('unrouted', 'invalid', 'omitted', 'not_recorded')) else 'collected')
            receipt['reason'] = 'bounded_saved_audit_ingestion_only'
            receipt.pop('error', None)
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
        receipt.update(status='failed', error=type(exc).__name__, reason=str(exc)[:512])
        LOG.warning('stage=evolution_gap_collection status=failed run_id=%s error=%s', run_id, type(exc).__name__)
    try:
        atomic_json(receipt_path, dict(receipt, receipt_digest=digest(receipt)), ensure_ascii=False, allow_nan=False)
    except OSError as exc:
        LOG.error('stage=evolution_gap_collection status=receipt_write_failed run_id=%s error=%s', run_id, type(exc).__name__)
        return dict(receipt, receipt_persisted=False, receipt_error=type(exc).__name__)
    return dict(receipt, receipt_persisted=True, receipt_path=str(receipt_path))
