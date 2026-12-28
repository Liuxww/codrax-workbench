"""Trace navigation from saved operation membership, independent of frame matching."""
from collections import defaultdict

from .case_identity import from_source
from .legacy_report_adapter import _scope, _trace_url
from .local_tools import _index_scope_records
from .summary_trace_intervals import _source_bounds


def save_source_operations(sources, manifest):
    """Persist compact catalogue membership even for captures with no frame findings."""
    descriptors = {s['source_id']: s for s in manifest.get('sources', ())}
    identities = {}
    for sid, source in descriptors.items():
        identity = from_source(source)
        if not identity and source.get('test_case_name') and source.get('test_case_execution_id'):
            identity = dict(test_case_name=source['test_case_name'],
                            test_case_execution_id=str(source['test_case_execution_id']))
        identities[sid] = identity
    scopes, _ = _index_scope_records(descriptors, manifest.get('local_scopes', ()), identities=identities)
    for source in sources:
        descriptor = descriptors.get(source['source_id'], {})
        for field in ('test_case_name', 'test_case_execution_id'):
            if descriptor.get(field):
                source.setdefault(field, descriptor[field])
        names = set()
        for scope in scopes.get(source['source_id'], ()):
            if not all(scope.get(k) for k in ('test_case_name','test_case_execution_id','operation_name')):
                continue
            if not scope.get('source_id'):
                # A case-wide catalogue also lists operations in other segmented captures.
                try:
                    first, last = _source_bounds(source)
                except ValueError:
                    continue
                clock = source.get('clock_alignment') or {}
                offset = 0
                if scope.get('time_domain') == 'unix':
                    if clock.get('status') != 'aligned':
                        continue
                    offset = clock['offset_ns']
                if scope['end_us'] * 1000 <= first + offset or scope['start_us'] * 1000 >= last + offset:
                    continue
            names.add((scope['test_case_name'], str(scope['test_case_execution_id']), scope['operation_name'].rstrip()))
        if names:
            source['report_operations'] = sorted(names)


class BaselineTraceLinks:
    """Index captures separately for each side of a case execution and operation."""

    def __init__(self, result):
        self.sources = {s['source_id']: s for s in result.get('sources', ())}
        self.source_urls = {sid: _trace_url(dict(evidence_refs=[s['path']])) for sid, s in self.sources.items()
                            if s.get('side') in ('target', 'baseline') and s.get('path')}
        self.urls = defaultdict(dict)
        self.target_urls = defaultdict(dict)
        self.operations = defaultdict(set)
        self.uncatalogued_executions = defaultdict(set)
        self.starts = {}
        self.wall_starts = {}
        for sid, source in self.sources.items():
            if source.get('side') in ('target','baseline') and not source.get('report_operations'):
                identity = from_source(source) or source
                case = identity.get('test_case_name')
                execution = identity.get('test_case_execution_id')
                self.uncatalogued_executions[source['side']].add((case, str(execution)) if case and execution else None)
            try:
                start, _ = _source_bounds(source)
            except ValueError:
                pass  # Older reports may have links without recorded capture times.
            else:
                self.starts[sid] = start
                clock = source.get('clock_alignment') or {}
                if clock.get('status') == 'aligned':
                    self.wall_starts[sid] = start + clock['offset_ns']
            for key in source.get('report_operations', ()):
                self.add(tuple(key), sid)
        for operation in (result.get('overview', {}).get('operation_comparison') or {}).get('rows', ()):
            flow = (operation.get('operation_evidence') or {}).get('execution_flow') or {}
            for execution in flow.get('executions', ()):
                for sid in execution.get('observed_windows', {}):
                    self.add((operation['test_scene_name'], str(execution['execution_id']),
                              operation['atom_scene_operation']), sid)

    def key(self, row):
        scope = row.get('scope') or {}
        source = self.sources.get(row.get('source_id'), {})
        execution = scope.get('test_case_execution_id') or source.get('test_case_execution_id')
        case = scope.get('test_case_name') or source.get('test_case_name')
        operation = scope.get('operation_name')
        if not case or not operation:
            display = _scope(row)
            card = row.get('frame_card') or {}
            case = case or display['test_scene_name'] or card.get('test_scene_name')
            operation = operation or display['atom_scene_operation'] or card.get('atom_scene_operation')
        operation = operation.rstrip() if operation else None
        return (None if case == '未提供用例' else case, str(execution or ''),
                None if operation == '未提供操作' else operation)

    def add(self, key, sid):
        if key[2]:
            key = (key[0], key[1], key[2].rstrip())
        if side := self.sources.get(sid, {}).get('side'):
            self.operations[side].add(key)
        if all(key) and (url := self.source_urls.get(sid)):
            links = self.target_urls if self.sources[sid]['side'] == 'target' else self.urls
            links[key][sid] = url

    def aligned_source(self, card, row, key):
        # The context uses current/control slots. Check the physical source role.
        peer = 'target' if card.get('comparison_direction') == 'baseline_to_target' else 'baseline'
        context = (card.get('baseline_match') or {}).get('codrax_context') or {}
        sid = (context.get('baseline') or {}).get('source_id')
        verified = (context.get('basis') in ('same_execution_operation', 'paired_key_events')
                    or context.get('source_pair_basis') == 'same_execution_operation_identity')
        if (verified and context.get('operation_key') and all(key)
                and str(context.get('execution_id')) == key[1]
                and (context.get('target') or {}).get('source_id') == row.get('source_id')
                and self.sources.get(sid, {}).get('side') == peer):
            return sid

    def project(self, card, row):
        key = self.key(row)
        reverse = card.get('comparison_direction') == 'baseline_to_target'
        if row.get('side') == 'baseline' and not reverse:
            return card
        aligned = self.aligned_source(card, row, key)
        fields = {}
        current, control = (self.urls, self.target_urls) if reverse else (self.target_urls, self.urls)
        for side, links in (('target', current), ('baseline', control)):
            urls = links.get(key)
            if side == 'baseline' and aligned in self.source_urls and aligned not in (urls or {}):
                urls = {**(urls or {}), aligned: self.source_urls[aligned]}
            if not urls:
                continue
            starts = self.wall_starts if all(sid in self.wall_starts for sid in urls) else self.starts
            ordered = sorted(urls, key=lambda sid: starts.get(sid, float('inf')))
            fields[side + '_traces'] = [dict(source_id=sid, trace_url=urls[sid]) for sid in ordered]
        peer = 'target' if reverse else 'baseline'
        operations, unknown = self.operations[peer], self.uncatalogued_executions[peer]
        if (all(key) and not aligned and key not in operations
                and None not in unknown and key[:2] not in unknown and (operations or unknown)
                and not (card.get('baseline_match') or {}).get('matched') and not card.get('baseline')):
            fields['baseline_trace_missing'] = True
        if 'target_traces' in fields and row.get('source_id') and card.get('target') is not None:
            fields['target'] = dict(card['target'], source_id=row['source_id'])
        return dict(card, **fields) if fields else card
