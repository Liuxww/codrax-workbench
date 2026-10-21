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


def resolve_cause(member, category, index):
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
    app = _obj(finding.get('scope')).get('application') or _obj(finding.get('scope')).get('application_name')
    if member.get('application') and app and member['application'] != app:
        return None, 'application_identity_conflict'
    return (finding, outer, root, chain), None


def _detail(cause):
    # Dependency recursion follows only the already-validated explicit path.
    if _mechanism(cause) in ('sleep_dependency', 'synchronous_wait'):
        return duration_text_ms(_text(cause.get('reason')))
    from .legacy_report_adapter import _hypothesis_detail
    return duration_text_ms(_hypothesis_detail(cause))


def _proposals(finding, member, root):
    ref = member['cause_ref']
    path = '%s/%d' % (ref['field'], ref['index']) + ('/'+ref['path'] if ref['path'] else '')
    output = []
    for proposal in _rows(finding.get('native_optimization_proposals')):
        if not isinstance(proposal, dict) or path not in _rows(proposal.get('diagnosis_refs')):
            continue
        if (proposal.get('root_cause_id') != _mechanism(root) or
                proposal.get('diagnosis_thread_id') not in (None, member.get('thread_id')) or
                _obj(proposal.get('root_cause_scope')).get('source_id') not in (None, '', member.get('source_id'))):
            continue
        output.append(dict(proposal_id=_text(proposal.get('proposal_id')),
            recipe_id=_text(proposal.get('recipe_id')), title=_display_text(proposal.get('title')),
            goal=_display_text(proposal.get('goal')), strategy=_display_text(proposal.get('strategy')),
            readiness=_text(proposal.get('readiness')), status=_text(proposal.get('status')),
            presentation_note=_display_text(_obj(proposal.get('presentation')).get('note')),
            verification_plan=[_display_text(row) for row in _rows(proposal.get('verification_plan'))[:4]],
            risks=[_display_text(row) for row in _rows(proposal.get('risks'))[:4]],
            estimated_gain_ns=_number(_obj(proposal.get('expected_effect')).get('estimated_gain_ns')),
            benefit_verified=_obj(proposal.get('expected_effect')).get('validated'),
            implemented='not_recorded', application=_text(member.get('application')),
            diagnosis_ref=path))
        if len(output) == 4:
            break
    return output


def _sample(finding, member, category, resolved, frame, unique_observation):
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
    local_frame = dict(frame, frame_key=finding['observation_id'] if unique_observation else None, target=target)
    view = saved_sample(scoped, local_frame, [], {})
    view['category_member'] = True
    view['app_name'] = _text(member.get('application')) or view['app_name']
    view['gaps'] = [];view['responsibility'] = [];view['proposal_states'] = []
    view['cause_ref'] = dict(member['cause_ref'])
    view['root_thread_id'] = member.get('thread_id')
    intervals = _rows(_obj(root.get('investigation_detail')).get('intervals'))
    view['cause_intervals'] = [dict(start_ns=row.get('start_ns'), end_ns=row.get('end_ns'))
                              for row in intervals[:16] if isinstance(row, dict)
                              and _number(row.get('start_ns')) is not None
                              and _number(row.get('end_ns')) is not None
                              and row['end_ns'] > row['start_ns']]
    view['cause_intervals_omitted'] = max(0, len(intervals)-16)
    view['proposals'] = _proposals(finding, member, root)
    return view


def project_categories(result, frames, *, max_cases=200, max_samples=6):
    """Use the native directory; absent/unknown schemas keep the old report."""
    directory = _obj(result.get('root_cause_categories'))
    if directory.get('schema') != SCHEMA:
        return None
    findings = [row for row in _rows(result.get('findings')) if isinstance(row, dict) and row.get('side') == 'target']
    index, observations = defaultdict(list), Counter()
    for finding in findings:
        index[(finding.get('source_id'), finding.get('observation_id'))].append(finding)
        observations[finding.get('observation_id')] += 1
    cases, samples, diagnostics = [], {}, Counter()
    category_ids = Counter(row.get('id') for row in _rows(directory.get('categories'))
                           if isinstance(row, dict) and isinstance(row.get('id'), str))
    for category_index, category in enumerate(_rows(directory.get('categories'))[:max_cases]):
        if (not isinstance(category, dict) or not isinstance(category.get('id'), str) or not category['id'] or category_ids[category['id']] != 1 or
                category.get('count_basis') != COUNT_BASIS or
                type(category.get('observation_count')) is not int or category['observation_count'] < 0):
            diagnostics['category_invalid'] += 1;continue
        resolved, unresolved = {}, 0
        members = _rows(category.get('members'))
        for position, member in enumerate(members):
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
        ids, proposals = [], []
        for position in chosen:
            member = members[position];finding = resolved[position][0]
            identity = 'category-%d-member-%d' % (category_index, position)
            frame = frames.get(finding['observation_id'], {}) if observations[finding['observation_id']] == 1 else {}
            view = _sample(finding, member, category, resolved[position], frame, observations[finding['observation_id']] == 1)
            samples[identity] = view;ids.append(identity)
            proposals.extend(view['proposals'])
        applications = [dict(app_name=_text(row.get('application')), observation_count=_number(row.get('observation_count')),
            source_count=_number(row.get('source_count'))) for row in _rows(category.get('application_distribution')) if isinstance(row, dict)]
        cases.append(dict(id=_text(category.get('id')), native_category=True, category_index=category_index,
            title=_text(category.get('title')), mechanism=_text(category.get('mechanism')),
            status='partial' if unresolved else 'supported', binding_incomplete=bool(unresolved),
            member_count=_number(category.get('observation_count')), source_count=_number(category.get('source_count')),
            sample_ids=ids, samples_omitted=max(0, len(members)-len(ids)),
            application_distribution=applications, count_basis=category.get('count_basis'),
            contribution_union_ns=_number(category.get('contribution_union_ns')),
            contribution_union_status=category.get('contribution_union_status'),
            original_group_metric_counts=_rows(category.get('original_group_metric_counts')),
            proposals=proposals[:6], evidence=_detail(resolved[chosen[0]][2]) if chosen else ''))
    if diagnostics:
        LOG.info('stage=root_category_projection diagnostics=%s', dict(diagnostics))
    return dict(cases=cases, samples=samples, schema=SCHEMA,
        cases_omitted=max(0, len(_rows(directory.get('categories')))-max_cases),
        unresolved_refs=sum(diagnostics.values()))
