"""Compact native grouping inputs from finalized cards, without Trace reads."""
from contextlib import nullcontext
from collections import Counter, defaultdict
from heapq import nsmallest

from perfsage import native_unit
from .execution_control import check_cancelled
from .platform_scope import source_platform
from .contracts import stable_id
from .operation_count_projection import application_aliases, operation_key


def version_problem_groups(index, rows, comparison=None):
    """Join native memberships to this report partition before discarding the row index."""
    aliases = application_aliases(comparison)
    owners = {}
    def owner(identity):
        if identity not in owners:
            owners[identity] = stable_id('operation', operation_key(rows[identity], aliases))
        return owners[identity]

    # Keep the complete member sets in frame_problem_index only. Never group
    # by report text, an operation name, a VSync or a representative.
    operations = defaultdict(dict)
    groups = {}
    statistics = {}
    assigned = set()
    for level in ('groups', 'issues'):
        for group in index[level]:
            sides = [[i for i in group[k] if i in rows] for k in ('members', 'baseline_members')]
            if not any(sides):
                continue
            key = group['id']
            signature = group['signature']
            counts = [Counter(map(owner, ids)) for ids in sides]
            keys = counts[0].keys() | counts[1].keys()
            for op in sorted(keys):
                operations[op].setdefault('memberships', {})[key] = [side[op] for side in counts]
            for ids in sides:
                assigned.update(ids)
            groups[key] = dict(revision=group['revision'], mechanism=group['mechanism'],
                               environment=signature['environment'], operations=len(keys),
                               observations=list(map(len, sides)),
                               membership_id=stable_id('members', sides))
            # A report partition may omit observations. Only the native kernel
            # knows which of them are the same logical frame.
            if (group.get('statistics') and len(sides[0]) == len(group['members'])
                    and len(sides[1]) == len(group['baseline_members'])):
                statistics[key] = {side: dict(group['statistics'][side], operations=len(count))
                                   for side, count in zip(('target', 'baseline'), counts)}
            subject = signature['subject']
            if path := signature.get('call_path'):
                groups[key]['label'] = ' → '.join(path[-3:])
            elif name := (subject.get('function') or subject.get('caller') or subject.get('blocker')
                          or subject.get('thread_role') or subject.get('file')):
                groups[key]['label'] = name

    missing = {i for reason in ('environment_unknown', 'application_unknown', 'unassigned')
               for i in index['gaps'].get(reason, ()) if i in rows}
    for op, count in sorted(Counter(map(owner, missing)).items()):
        operations[op]['unassigned'] = count
    directory = dict(schema='version-problem-groups/1', groups=groups, operations=dict(operations),
                     assigned=len(assigned), unassigned=len(missing))
    directory['id'] = stable_id('group-directory', (directory, owners))
    if statistics:
        directory['statistics'] = statistics
        directory['statistics_id'] = stable_id('group-statistics', statistics)
    return directory


def group_context(directory, operation_id, *, include_raw=True):
    """Bound the model view per operation. Full ownership stays in the saved directory."""
    entry = directory['operations'].get(operation_id, {})
    memberships = entry.get('memberships', {})
    groups = directory['groups']
    sample = []
    for revision in ('frame-mechanism/1', 'frame-call-path/1'):
        candidates = (key for key in memberships if groups[key]['revision'] == revision)
        for key in sorted(candidates, key=lambda k: (-groups[k]['operations'], -sum(memberships[k]), k))[:3]:
            meta = groups[key]
            item=dict(id=key, mechanism=meta['mechanism'], environment=meta['environment'],
                      operations=meta['operations'])
            if include_raw:
                item.update(target_observations=memberships[key][0],baseline_observations=memberships[key][1])
            sample.append(item)
    return dict(total=len(memberships), unassigned=entry.get('unassigned', 0), sample=sample)


def sampled_statistics(directory, operations, *, single):
    """One version-wide entry per sampled group plus a bounded page-wide supplement."""
    statistics = directory.get('statistics', {})
    if not statistics:
        return {}
    keys = dict.fromkeys(item['id'] for op in operations.values()
                         for item in op.get('problem_groups', {}).get('sample', ()))
    # The same popular groups can fill every operation's three sample slots.
    # Include other groups once per page with a real operation to investigate.
    examples = {}
    for identity, op in operations.items():
        for key in directory['operations'].get(identity, {}).get('memberships', {}):
            if key not in keys and key in statistics:
                examples.setdefault(key, op.get('index', identity))
    groups = directory['groups']
    extra = nsmallest(10, examples, key=lambda k: (-groups[k]['operations'], -sum(groups[k]['observations']), k))
    sides = ('target',) if single else ('target', 'baseline')
    fields = ('frames', 'sources', 'executions', 'operations', 'measured_frames', 'p95_impact_ns')
    result = {key: {side: {field: statistics[key][side][field] for field in fields}
                    for side in sides} for key in (*keys, *extra) if key in statistics}
    for key in extra:
        result[key].update(example_operation=examples[key], mechanism=groups[key]['mechanism'],
                           environment=groups[key]['environment'])
    return result


def observation_group_bindings(directory, index, evidence):
    """Join cited target observations, never aggregate causes, names or VSync numbers."""
    from .finding_evidence import operation_key as row_key

    pairs = {}
    cited = defaultdict(list)
    for ref, row, fact in evidence:
        if not fact or fact.get('side') == 'baseline':
            continue
        op = row_key(row)
        frames = fact.get('frames')
        if fact.get('source') in ('native_frame_difference', 'paired_state_deltas'):
            if fact.get('scope') != 'paired_frame' or fact.get('kind') != 'measurement':
                continue
            # The pair ledger is scoped to one operation and contains verified pairs only.
            if op not in pairs:
                saved = row.get('operation_evidence') or {}
                pairs[op] = set()
                for pair in saved.get('preanalysis_pair_differences', ()):
                    ids = pair['target_frame'], pair['baseline_frame']
                    if 'delta_ns' in pair:
                        pairs[op].add((*ids, 'native_frame_difference', pair.get('function')))
                    if pair.get('state_deltas_ns'):
                        pairs[op].add((*ids, 'paired_state_deltas', None))
            identity = fact.get('target_frame')
            if (identity, fact.get('baseline_frame'), fact['source'], fact.get('function')) not in pairs[op]:
                continue
        else:
            if fact.get('kind') == 'saved_frame_observation' and fact.get('side') == 'target':
                frames = fact.get('preanalysis_groups_by_frame')
            if not isinstance(frames, dict) or len(frames) != 1:
                continue
            identity = next(iter(frames))
        cited[identity].append((op, ref, fact))
    bindings = {}
    if not cited:
        return bindings
    for level in ('groups', 'issues'):
        for group in index[level]:
            gid = group['id']
            if gid not in directory['groups']:
                continue
            for identity in group['members']:
                for op, ref, fact in cited.get(identity, ()):
                    counts = directory['operations'].get(op, {}).get('memberships', {}).get(gid)
                    if not counts or not counts[0]:
                        continue
                    link = bindings.setdefault(ref, dict(observation_id=identity, group_ids=[]))
                    link['group_ids'].append(gid)
                    # Same-frame locks or CPU pressure do not explain a measured function delta.
                    if (level == 'groups' and fact.get('source') == 'native_frame_difference'
                            and group['mechanism'] == 'function_load'
                            and fact.get('function') and fact['function'] == group['signature']['subject'].get('function')):
                        link.setdefault('function_group_ids', []).append(gid)
    return bindings


def _cause(cause):
    # Keep the structured dependency chain. Never send marker arrays, timeline
    # evidence, report prose or model answers through this boundary.
    item = {k: cause[k] for k in (
        'root_cause_id', 'mechanism', 'root_cause_scope', 'source', 'status',
        'impact_admission', 'causal_claim', 'thread_role', 'function',
        'primary_function', 'lock_group', 'impact_duration_ns', 'impact_threshold_ns',
        'thread_id', 'root_cause_thread_id') if k in cause}
    for name, fields in (
        ('function_detail', ('name', 'measured_call_path', 'call_path_gap', 'exclusive_running_ns',
                             'equivalent_exclusive_running_ns', 'uncovered_exclusive_running_ns')),
        ('io_detail', ('file', 'file_identity_kind', 'thread_name', 'estimated')),
        ('wait_detail', ('caller',)),
        ('sleep_detail', ('blocked_function', 'blocker_thread_name')),
    ):
        if detail := cause.get(name):
            item[name] = {key: detail[key] for key in fields if key in detail}
    if sleep := cause.get('sleep_detail'):
        if subject := sleep.get('blocked_subject'):
            item['sleep_detail']['blocked_subject'] = {k: subject[k] for k in ('kind', 'name') if k in subject}
        if root := sleep.get('root_cause'):
            item['sleep_detail']['root_cause'] = _cause(root)
    return item


def representative_targets(result):
    """Native selection is advisory within the already admitted investigations."""
    return frozenset(item['observation_id'] for item in
                     result.get('frame_problem_index', {}).get('representatives', ()))


def single_version_checks(manifest, result):
    """Only medium, unpaired version investigations may discharge a request."""
    from .single_version_summary import eligible
    if (manifest['config'].get('analysis_intensity', 'medium') != 'medium'
            or not eligible(manifest, result)):
        return {}
    return {member['observation_id']: (check, member)
            for check in result.get('frame_problem_index', {}).get('member_checks', ())
            for member in check['members'] if member['eligible']}


def group_measurement_text(check):
    """Old receipts lack the source field. A duration alone cannot distinguish the two."""
    label = {'equivalent_exclusive_running_ns': '等效大核排他 Running',
             'exclusive_running_ns': '实际排他 Running'}.get(check.get('measurement_field'), '函数负载（未记录折算口径）')
    text = f"{label} {check['measured_ns']/1e6:.3f} ms"
    if uncovered := check.get('uncovered_exclusive_running_ns'):
        text += f"（其中 {uncovered/1e6:.3f} ms 缺频点未折算）"
    return text


def bound_receipt(record, target, source):
    """Require one successful investigation of this exact frame and source version."""
    evidence = record.get('investigation_json') or {}
    binding = evidence.get('contract_evaluation') or {}
    selection = (evidence.get('workbench_frame') or {}).get('selection') or {}
    selected = selection.get('target') or {}
    identity = target['observation_id']
    if (record.get('status') != 'succeeded' or record.get('investigation_target_ids') != [identity]
            or record.get('target_observation_id') != identity or not binding.get('receipt_id')
            or binding.get('investigation_id') != record.get('investigation_id')
            or binding['receipt_id'] != selection.get('receipt_id') or binding.get('observation_id') != identity
            or not selected.get('verified') or selected.get('source_id') != target['source_id']
            or not source.get('sha256') or selected.get('source_version') != source['sha256']
            or any(record['target_frame'].get(k) != target.get(k)
                   for k in ('source_id','thread_id','start_ns','end_ns','vsync_id'))):
        return None
    return binding['receipt_id']


def verified_seed(record, check, target, source):
    """Accept only a bound, proven phase on this exact representative."""
    from .summary_investigation_json import root_proves_frame_cause
    if target['observation_id'] != check['seed'] or not (receipt := bound_receipt(record, target, source)):
        return None
    for root in record['investigation_json'].get('roots', ()):
        if (root.get('rank') == 1 and root.get('mechanism') == 'phase_high_load'
                and root.get('phase_name') == check['function'] and root_proves_frame_cause(record, root)):
            return receipt
    return None


def problem_record(row):
    scope = row.get('scope') or {}
    frame = row['frame_card']['target']
    return dict(observation_id=row['observation_id'], source_id=row['source_id'], side=row['side'],
                thread_id=row.get('thread_id'),
                application=scope.get('application'),
                application_environment=scope.get('application_environment') or scope.get('report_platform'),
                vsync_id=frame.get('vsync_id', scope.get('vsync_id')),
                causes=[_cause(cause) for cause in frame.get('analysis_results') or ()])


def project_index(records, manifest, cancelled, compute_admission=None):
    environments = {}
    executions = {}
    for source in manifest['sources']:
        selected = source_platform(manifest.get('config', {}), source)
        environments[source['source_id']] = (selected if selected not in ('all', 'auto') else
                                              source.get('platform'))
        if source.get('test_case_name') and source.get('test_case_execution_id'):
            executions[source['source_id']] = stable_id('execution', (
                source['test_case_name'], str(source['test_case_execution_id'])))
    for record in records:
        if execution := executions.get(record['source_id']):
            record['execution_id'] = execution
    permit = (compute_admission.acquire(1, lambda: check_cancelled(cancelled))
              if compute_admission else nullcontext())
    with permit:
        return native_unit.execute(dict(schema='native-frame-problem-index-request/1',
                                        records=records, environments=environments), cancelled=cancelled)
