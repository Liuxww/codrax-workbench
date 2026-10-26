"""Resolve the native display directory by exact saved references only.

No canonicalization, grouping, causality, root selection or impact accounting.
"""
import logging
from collections import Counter, defaultdict
from math import isfinite
from .report_units import duration_text_ms
from ..analysis.model_candidates import is_llm_candidate

SCHEMA = 'native-root-cause-categories/1'
COUNT_BASIS = 'target_source_observation_id_union_not_function_calls'
WINDOW_COUNT_BASIS = 'target_source_window_id_union_not_scope_count'
LOG = logging.getLogger(__name__)


def _rows(value):
    return value if isinstance(value, list) else []


def _obj(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value[:600] if isinstance(value, str) else ''


def _display_text(value):
    return duration_text_ms(_text(value))


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) else None


def _mechanism(cause):
    return cause.get('mechanism') or cause.get('root_cause_id')


def _admitted(cause, field):
    return (not is_llm_candidate(cause) and cause.get('impact_admission') not in ('below_threshold', 'not_quantified') and
            (cause.get('status') == 'supported' or
             (field == 'native_frame_explanations' and cause.get('impact_admission') == 'admitted')))


def resolve_cause(member, category, index, *, application_context=None):
    """Return one outer/root/chain tuple or a bounded diagnostic token."""
    member, category = _obj(member), _obj(category)
    key = (member.get('source_id'), member.get('observation_id'))
    if any(not isinstance(value, str) or not value for value in key):
        return None, 'finding_identity_missing_or_ambiguous'
    findings = index.get(key, ())
    if not key[0] or not key[1] or len(findings) != 1:
        return None, 'finding_identity_missing_or_ambiguous'
    finding = findings[0]
    ref = _obj(member.get('cause_ref'))
    field, position = ref.get('field'), ref.get('index')
    if (field not in ('hypotheses', 'native_frame_explanations') or
            type(position) is not int or position < 0 or
            any(name not in ref for name in ('id', 'signature_key', 'mechanism', 'path', 'role'))):
        return None, 'cause_reference_incomplete'
    causes = _rows(finding.get(field))
    if position >= len(causes) or not isinstance(causes[position], dict):
        return None, 'cause_reference_missing'
    outer = causes[position]
    if outer.get('id') != ref['id'] or outer.get('signature_key') != ref['signature_key']:
        return None, 'cause_reference_conflict'
    if (outer.get('source_id') not in (None, '', key[0]) or
            outer.get('observation_id') not in (None, '', key[1])):
        return None, 'cause_scope_conflict'
    roles = ('independent_native_explanation',) if field == 'native_frame_explanations' else ('primary_hypothesis', 'core_hypothesis')
    if ref['role'] not in roles or not _admitted(outer, field):
        return None, 'cause_admission_conflict'
    path = ref['path']
    parts = path.split('/') if isinstance(path, str) and path else []
    if not isinstance(path, str) or len(parts) > 16 or parts != ['sleep_detail', 'root_cause'] * (len(parts)//2):
        return None, 'cause_path_invalid'
    root, chain, visited = outer, [], {id(outer)}
    thread = outer.get('root_cause_thread_id') or outer.get('thread_id') or finding.get('thread_id')
    for _ in range(len(parts)//2):
        detail = _obj(root.get('sleep_detail'))
        child = detail.get('root_cause')
        if (not isinstance(child, dict) or id(child) in visited or child.get('status') != 'supported' or
                child.get('source_id') not in (None, '', key[0]) or
                child.get('observation_id') not in (None, '', key[1])):
            return None, 'cause_path_missing_or_conflicting'
        visited.add(id(child));chain.append(detail);root = child;thread = detail.get('blocker_thread_id')
    if (_mechanism(root) != ref['mechanism'] or ref['mechanism'] != category.get('mechanism') or
            not _admitted(root, field) or (thread is not None and thread != member.get('thread_id'))):
        return None, 'terminal_cause_conflict'
    app = application_context if application_context is not None else (_obj(finding.get('scope')).get('application') or _obj(finding.get('scope')).get('application_name'))
    if member.get('application') and app and member['application'] != app:
        return None, 'application_identity_conflict'
    return (finding, outer, root, chain), None


def _detail(cause):
    # Dependency recursion follows only the already-validated explicit path.
    if _mechanism(cause) in ('sleep_dependency', 'synchronous_wait'):
        return duration_text_ms(_text(cause.get('reason')))
    from .legacy_report_adapter import _hypothesis_detail
    return duration_text_ms(_hypothesis_detail(cause))


def _sample(finding, member, category, resolved, frame, unique_observation, *, display_identity=None):
    from .root_cause_report import _sample as saved_sample
    from .legacy_report_adapter import _hypothesis_title
    _, outer, root, chain = resolved
    scoped = dict(finding, hypotheses=[outer])
    # The saved outer title retains this member's full wait chain only.
    display = _obj(outer.get('root_cause_display'))
    title = (_text(display.get('title')) if display.get('schema') == 'native-root-cause-display/1'
             and display.get('mechanism') == _mechanism(outer) else '')
    if not title:
        title = (_text(outer.get('cause')) or category['title']) if chain or _mechanism(outer) in ('sleep_dependency', 'synchronous_wait') else _hypothesis_title(outer)
    evidence = []
    for detail in chain:
        amount = _number(detail.get('contribution_ns'))
        evidence.append('%s被%s阻塞%s' % (detail.get('blocked_function') or '已记录线程',
            detail.get('blocker_thread_name') or '已记录阻塞线程',
            '，贡献 %.2f ms' % (amount/1e6) if amount is not None else ''))
    detail = _detail(root)
    if detail:
        evidence.append(detail)
    target = dict(_obj(frame.get('target')), analysis_results=[dict(root_cause=title,
        root_cause_id=_mechanism(outer), status=outer.get('status') or 'supported',
        evidence='；'.join(evidence), impact_duration_ns=_number(member.get('impact_duration_ns')))])
    local_frame = dict(frame, frame_key=display_identity if display_identity is not None else finding['observation_id'] if unique_observation else None, target=target)
    view = saved_sample(scoped, local_frame, [], {})
    view['category_member'] = True
    view['app_name'] = _text(member.get('application')) or view['app_name']
    view['gaps'] = [];view['responsibility'] = []
    view['cause_ref'] = dict(member['cause_ref'])
    view['root_thread_id'] = member.get('thread_id')
    intervals = _rows(_obj(root.get('investigation_detail')).get('intervals'))
    view['cause_intervals'] = [dict(start_ns=row.get('start_ns'), end_ns=row.get('end_ns'))
                              for row in intervals[:16] if isinstance(row, dict)
                              and _number(row.get('start_ns')) is not None
                              and _number(row.get('end_ns')) is not None
                              and row['end_ns'] > row['start_ns']]
    view['cause_intervals_omitted'] = max(0, len(intervals)-16)
    return view


def _window_lookup(result):
    index = defaultdict(list)
    for row in _rows(result.get('windows') or result.get('window_calculations')):
        if not isinstance(row, dict) or not isinstance(row.get('window_id'), str):
            continue
        source = row.get('window_source_id') or _obj(row.get('raw_trace_window')).get('source_id')
        if source is None or isinstance(source, str):
            index[(source, row['window_id'])].append(row)
    return index


def _window_member(member, index):
    """Resolve a native window/detail locator, never a synthetic frame index."""
    window_ref, finding_ref = _obj(member.get('window_ref')), _obj(member.get('finding_ref'))
    source, identity = member.get('source_id'), window_ref.get('window_id')
    if not isinstance(source, str) or window_ref.get('source_id') != source or not isinstance(identity, str):
        return None, 'window_reference_incomplete'
    windows = index.get((source, identity), ())
    if len(windows) != 1:
        return None, 'window_reference_missing_or_ambiguous'
    window = windows[0]
    if window_ref.get('input_row') != _obj(window.get('window')).get('row'):
        return None, 'window_input_reference_conflict'
    position = finding_ref.get('index')
    details = _rows(window.get('details'))
    if finding_ref.get('field') != 'details' or type(position) is not int or not 0 <= position < len(details):
        return None, 'window_detail_reference_missing'
    finding = _obj(details[position])
    observation = member.get('observation_id')
    if finding.get('source_id') != source or finding.get('observation_id') != observation:
        return None, 'window_detail_identity_conflict'
    scope = finding.get('scope_identity')
    if not isinstance(scope, dict) or sum(isinstance(row, dict) and row.get('source_id') == source and
            row.get('observation_id') == observation and row.get('scope_identity') == scope
            for row in _rows(window.get('observations'))) != 1:
        return None, 'window_scope_identity_missing_or_ambiguous'
    bindings = [row for row in _rows(window.get('category_scope_refs')) if isinstance(row, dict) and
        row.get('source_id') == source and row.get('observation_id') == observation and
        row.get('scope_identity_id') == finding_ref.get('scope_identity_id') and
        row.get('admission') in ('selected_long_frame', 'supported_gap_primary')]
    cause_ref = _obj(member.get('cause_ref'))
    if not any(row.get('admission') == 'selected_long_frame' or all(
            _obj(row.get('cause_ref')).get(key) == cause_ref.get(key)
            for key in ('field', 'index', 'id', 'signature_key')) for row in bindings):
        return None, 'window_native_admission_reference_missing'
    return (finding, window), None


def project_categories(result, frames, *, max_cases=None, max_samples=6, window_frames=None):
    """Use the native directory; absent/unknown schemas keep the old report."""
    directory = _obj(result.get('root_cause_categories'))
    if directory.get('schema') != SCHEMA:
        return None
    window_domain = directory.get('observation_domain') == 'fence_window'
    if window_domain and window_frames is None:
        return None
    windows = _window_lookup(result) if window_domain else {}
    expected_basis = WINDOW_COUNT_BASIS if window_domain else COUNT_BASIS
    findings = [row for row in _rows(result.get('findings')) if isinstance(row, dict) and row.get('side') == 'target']
    index, observations = defaultdict(list), Counter()
    for finding in findings:
        index[(finding.get('source_id'), finding.get('observation_id'))].append(finding)
        observations[finding.get('observation_id')] += 1
    cases, samples, diagnostics = [], {}, Counter()
    # Compact references, not another copy of each frame's evidence. The viewer
    # resolves these IDs against the very same cases used on the root page.
    frame_roots = ({frame['frame_key']: [] for frame in (window_frames or {}).values()
                    if frame.get('frame_key') is not None} if window_domain else
                   {identity: [] for identity, count in observations.items() if count == 1})
    category_ids = Counter(row.get('id') for row in _rows(directory.get('categories'))
                           if isinstance(row, dict) and isinstance(row.get('id'), str))
    for category_index, category in enumerate(_rows(directory.get('categories'))[:max_cases]):
        if (not isinstance(category, dict) or not isinstance(category.get('id'), str) or not category['id'] or category_ids[category['id']] != 1 or
                category.get('count_basis') != expected_basis or
                type(category.get('observation_count')) is not int or category['observation_count'] < 0):
            diagnostics['category_invalid'] += 1;continue
        resolved, display_windows, unresolved = {}, {}, 0
        members = _rows(category.get('members'))
        for position, member in enumerate(members):
            if window_domain:
                located, error = _window_member(_obj(member), windows)
                if located:
                    finding, window = located
                    scoped_index = {(member.get('source_id'), member.get('observation_id')): [finding]}
                    bound, error = resolve_cause(member, category, scoped_index,
                        application_context=_obj(window.get('window')).get('application_name'))
                    display_windows[position] = window
                else:
                    bound = None
            else:
                bound, error = resolve_cause(member, category, index)
            if error:
                diagnostics[error] += 1;unresolved += 1
            else:
                resolved[position] = bound
        chosen = []
        for app in _rows(category.get('application_distribution')):
            if not isinstance(app, dict):
                continue
            for position in _rows(app.get('representative_member_indices')):
                if (type(position) is int and position in resolved and position not in chosen and
                        members[position].get('application') == app.get('application')):
                    chosen.append(position)
                elif type(position) is not int or position not in resolved or members[position].get('application') != app.get('application'):
                    diagnostics['representative_reference_unavailable'] += 1
                    unresolved += 1
                if len(chosen) >= max_samples:
                    break
            if len(chosen) >= max_samples:
                break
        # Representative refs are producer-owned. Never pick an arbitrary member.
        ids = []
        for position in chosen:
            member = members[position];finding = resolved[position][0]
            identity = 'category-%d-member-%d' % (category_index, position)
            if window_domain:
                window = display_windows[position]
                frame = window_frames.get((member['source_id'], window['window_id']), {})
                view = _sample(finding, member, category, resolved[position], frame, False,
                               display_identity=frame.get('frame_key'))
                view['window_ref'] = dict(member['window_ref'])
            else:
                frame = frames.get(finding['observation_id'], {}) if observations[finding['observation_id']] == 1 else {}
                view = _sample(finding, member, category, resolved[position], frame, observations[finding['observation_id']] == 1)
            samples[identity] = view;ids.append(identity)
        applications = [dict(app_name=_text(row.get('application')), observation_count=_number(row.get('observation_count')),
            source_count=_number(row.get('source_count'))) for row in _rows(category.get('application_distribution')) if isinstance(row, dict)]
        from .root_distribution_projection import distributions
        bound_members=[]
        for position,bound in resolved.items():
            finding=bound[0];member=members[position]
            scope=dict(_obj(finding.get('scope')))
            if member.get('application'):scope['application']=member['application']
            identity=_obj(member.get('window_ref')).get('window_id') if window_domain else member.get('observation_id')
            bound_members.append(dict(source_id=member.get('source_id'),observation_id=identity,scope=scope))
            frame_key = (_obj(window_frames.get((member.get('source_id'), identity))).get('frame_key')
                         if window_domain else member.get('observation_id'))
            if frame_key in frame_roots and category['id'] not in frame_roots[frame_key]:
                frame_roots[frame_key].append(category['id'])
        distribution=distributions(bound_members)
        # Overview locations are display labels, not exact operation identities.
        # Keep partial saved locations visible using the same native counting.
        locations=distributions(bound_members, include_partial_operations=True)
        cases.append(dict(id=_text(category.get('id')), native_category=True, category_index=category_index,
            title=_text(category.get('title')), mechanism=_text(category.get('mechanism')),
            observation_unit='window' if window_domain else 'target_observation',
            status='partial' if unresolved else 'supported', binding_incomplete=bool(unresolved),
            member_count=_number(category.get('observation_count')), source_count=_number(category.get('source_count')),
            sample_ids=ids, samples_omitted=max(0, len(members)-len(ids)),
            application_distribution=applications, operation_distribution=distribution['operation_distribution'],
            overview_locations=locations['operation_distribution'],
            distribution_status=distribution.get('distribution_status'),count_basis=category.get('count_basis'),
            contribution_union_ns=_number(category.get('contribution_union_ns')),
            contribution_union_status=category.get('contribution_union_status'),
            original_group_metric_counts=_rows(category.get('original_group_metric_counts')),
            evidence=_detail(resolved[chosen[0]][2]) if chosen else ''))
    if diagnostics:
        LOG.info('stage=root_category_projection diagnostics=%s', dict(diagnostics))
    return dict(cases=cases, samples=samples, schema=SCHEMA, frame_roots=frame_roots,
        cases_omitted=0 if max_cases is None else max(0, len(_rows(directory.get('categories')))-max_cases),
        unresolved_refs=sum(diagnostics.values()))


def attach_overview_roots(report):
    """Reuse saved category counts and locations, without regrouping frames."""
    view = _obj(report.get('root_cause_evidence'))
    if view.get('category_schema') != SCHEMA:
        return
    overview = report.get('overview')
    if not isinstance(overview, dict):
        return
    total = _obj(overview.get('version_comparison')).get('target_frame_count')
    issues = []
    for case in view['cases']:
        if case.get('comparison_only') or not case.get('member_count'):
            continue
        count = case['member_count']
        issues.append(dict(root_category_id=case['id'], root_cause=case['title'],
            affected_frames=count, total_frame_ratio=round(count/total*100, 1) if total else 0,
            main_atom_operations=[dict(app_name=row['app_name'],
                test_scene_name=row.get('test_case_name') or '未提供用例',
                atom_scene_operation=row.get('operation_name') or '未提供操作',
                affected_frames=row['observation_count']) for row in case.get('overview_locations', case.get('operation_distribution', []))]))
    overview['core_issues'] = issues
    overview['root_cause_distribution'] = [dict(root_cause=row['root_cause'],
        affected_frames=row['affected_frames'], total_frame_ratio=row['total_frame_ratio'],
        aggregation_basis='native_root_categories') for row in issues]
    overview['problem_aggregation_basis'] = 'native_root_categories'


def attach_window_categories(report, result, window_frames, *, max_cases=None):
    """Reuse category rendering over explicitly native-bound window facts."""
    directory = _obj(result.get('root_cause_categories'))
    if directory.get('schema') != SCHEMA or directory.get('observation_domain') != 'fence_window':
        return
    projected = project_categories(result, {}, max_cases=max_cases, window_frames=window_frames)
    if projected is None:
        return
    view = report['root_cause_evidence']
    cases = list(projected['cases'])
    samples = projected['samples']
    windows = _window_lookup(result)
    # These are saved, uncategorized window results, not newly inferred roots.
    for position, entry in enumerate(_rows(directory.get('unclassified_window_refs'))[:max_cases]):
        entry = _obj(entry);ref = _obj(entry.get('window_ref'))
        source, identity = ref.get('source_id'), ref.get('window_id')
        if not isinstance(identity, str) or source is not None and not isinstance(source, str):
            continue
        candidates = windows.get((source, identity), ())
        if len(candidates) != 1:
            continue
        window = candidates[0]
        if ref.get('input_row') != _obj(window.get('window')).get('row'):
            continue
        frame = _obj(window_frames.get((source, identity)))
        sample = dict(_obj(view['samples'].get(frame.get('frame_key'))))
        if not sample:
            continue
        saved = _obj(window.get('native_window_conclusion'))
        direct = _obj(entry.get('conclusion_ref')).get('field') == 'native_window_conclusion' and bool(saved)
        if direct:
            from .legacy_report_adapter import _hypothesis_title
            causes = [dict(title=_display_text(_hypothesis_title(saved)), evidence=_detail(saved),
                mechanism=_mechanism(saved), status=saved.get('status') or 'not_recorded',
                impact_duration_ns=None if saved.get('causal_claim') is False else _number(saved.get('impact_duration_ns')))]
        else:
            # Older native outputs retain their already-projected first result;
            # no other frame mechanisms are copied under this window result.
            causes = _rows(sample.get('causes'))[:1]
        sample.update(causes=causes, category_member=True, window_outcome=True,
            window_ref=dict(ref), objects=[], dependencies=[], checks=[], gaps=[], responsibility=[],
            causes_omitted=0, checks_omitted=0, gaps_omitted=0)
        if source:
            sample['source_id'] = source
        key = 'window-result-sample-%d' % position
        samples[key] = sample
        cases.append(dict(id='window-result-'+identity, native_window_outcome=True,
            title=causes[0].get('title') if causes else '窗口结果尚未完整保存',
            status=causes[0].get('status') if causes else 'not_recorded',
            observation_unit='window', member_count=1, source_count=1 if source else None,
            sample_ids=[key], causal_claim=saved.get('causal_claim') if direct else entry.get('causal_claim')))
        if frame.get('frame_key') in projected['frame_roots']:
            projected['frame_roots'][frame['frame_key']].append('window-result-'+identity)
    view['cases'] = cases[:max_cases]
    view['cases_omitted'] = (projected['cases_omitted'] + max(0, len(cases)-max_cases) + max(0, len(_rows(directory.get('unclassified_window_refs')))-max_cases)) if max_cases is not None else 0
    view['frame_roots'] = projected['frame_roots']
    view['samples'].update(samples)
    view['category_schema'] = SCHEMA
    view['category_domain'] = 'fence_window'
    attach_overview_roots(report)
