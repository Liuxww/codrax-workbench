"""Bounded dossiers for existing native problem groups, from saved fields only.

This is report projection: no grouping, ranking, negative inference, causal
decision or impact accounting. Missing checks and missing totals remain unknown.
"""
from .report_units import duration_text_ms
from collections import defaultdict
import json
import logging
from math import isfinite
import re

LOG = logging.getLogger(__name__)

SCHEMA = 'root-cause-evidence/1'
MAX_CASES = 200
MAX_SAMPLES = 6
MAX_CHECKS = 12
MAX_CAUSES = 6
MAX_OBJECTS = 8
MAX_TEXT = 600
MAX_SCOPES = 200
MAX_SAMPLE_DETAILS = 4096
MAX_DIAGNOSTICS = 24

STATUS_LABELS = {
    'supported': '证据支持', 'refuted': '有反证', 'not_applicable': '不适用',
    'insufficient': '证据不足', 'unassessed': '未检查', 'unchecked': '未检查',
}
# These describe the saved gap, not a new diagnosis or a predicted mechanism.
GAPS = {
    'scheduler_coverage_incomplete': ('该区间部分调度状态未覆盖', '只对下列线程与区间保留未知时段，不扩大到其他已确认的部分。'),
    'application_frame_association_unproven': ('应用与帧的关联未获证明', '补齐应用、线程身份及帧关联证据后再判断。'),
    'deep_analysis_not_completed': ('深入调查尚未完成', '检查任务停止原因，继续调查该样本。'),
    'time_range_complete_unproven': ('时间范围完整性未获证明', '核对采集首尾、分析区间及完整性记录。'),
    'thread_scope_complete_unproven': ('相关线程覆盖未获证明', '核对相关线程是否均被采集并纳入调查。'),
    'event_families_complete_unproven': ('部分所需证据暂未取得', '这项判断仍受证据范围限制，不能仅凭未见事件排除该原因。'),
    'trace_quality_gap': ('部分所需证据暂未取得', '此限制只适用于下面的判断范围，不表示整个 Trace 损坏。'),
    'partial_investigation': ('这段调查尚未完成', '当前只展示已确认的部分，其余部分继续保留未知。'),
    'budget_exhausted': ('这段调查尚未完成', '当前只展示已确认的部分，其余部分继续保留未知。'),
    'no_complete_signature_check': ('尚不能完整判断这一原因', '这项原因仍需进一步核查，其他原因成立不代表它已被排除。'),
    'mechanism_not_checked': ('尚未检查该机制', '执行对应机制检查后再判断。'),
    'candidate_signature_missing': ('这项判断的具体对象尚不明确', '现有信息不足以进一步细分，不影响其他已支持的结论。'),
    'conflicting_mechanism_receipts': ('这项判断存在相互矛盾的证据', '当前不能确认或排除这一原因。'),
    'required_state_absent': ('完整检查中未出现所需调度状态', '仅对当前样本不适用，不作为其他样本的排除证明。'),
    'complete_signature_check': ('这一具体原因有反证', '反证仅适用于此样本、原因和检查范围。'),
    'matching_positive_evidence': ('存在与该机制匹配的正向证据', '查看该样本的具体依据和影响时长。'),
}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return value if isinstance(value, (list, tuple)) else ()


def _text(value):
    return value[:MAX_TEXT] if isinstance(value, str) else ''


def _number(value):
    if type(value) is int:
        return value if 0 <= value < (1 << 63) else None
    return value if type(value) is float and isfinite(value) and value >= 0 else None


def _gap(code):
    code = _text(code)
    label, action = GAPS.get(code, ('部分所需证据暂未取得', '仅展示已确认的事实，不推断尚未取得的部分。'))
    return dict(reason=label, next_step=action)


def _log_diagnostics(findings, checks, gaps, wanted, report_limits=()):
    """One bounded log record; no payload, call stack, URL or free-form reason."""
    if not LOG.isEnabledFor(logging.INFO):
        return
    def token(value):
        return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,96}', value) else None
    output = []
    total = 0
    for code in _rows(report_limits):
        total += 1
        if len(output) < MAX_DIAGNOSTICS:
            output.append(dict(kind='report_contract', reason_code=token(code)))
    for identity, finding in findings.items():
        if identity not in wanted:
            continue
        continuation = _dict(finding.get('continuation') or _dict(finding.get('result')).get('continuation'))
        families = [('check', checks[identity]), ('unkeyed', gaps[identity]),
                    ('source_quality', _rows(continuation.get('quality_gaps'))),
                    ('continuation', _rows(continuation.get('partial_reasons')))]
        for family, records in families:
            total += len(records)
            for record in records[:max(0, MAX_DIAGNOSTICS-len(output))]:
                scope = _evidence_scope(record, finding)
                output.append(dict(kind=family, observation_id=token(identity),
                    reason_code=token(record.get('reason_code') or record.get('reason') or record.get('code')),
                    mechanism=token(record.get('mechanism')),
                    status=token(record.get('status')), source_status=token(record.get('source_status')),
                    source_id=token(scope.get('source_id')), thread_id=scope.get('thread_id'),
                    start_ns=scope.get('start_ns'), end_ns=scope.get('end_ns'),
                    coverage=_coverage(record.get('coverage') or scope.get('coverage')),
                    count=_number(record.get('count'))))
    if total:
        LOG.info('stage=root_evidence_diagnostics records=%s omitted=%d',
                 json.dumps(output, ensure_ascii=True, separators=(',', ':')), max(0, total-len(output)))


def _coverage(value):
    value = _dict(value)
    return {key: value[key] for key in ('complete', 'requested_ns', 'known_ns',
        'unknown_ns', 'state_observed_ns') if key in value and
        (type(value[key]) is bool if key == 'complete' else _number(value[key]) is not None)}


def _evidence_scope(record, finding):
    """Keep an explicit check scope; otherwise label the owning observation.

    An observation-keyed check without its own interval does not identify the
    blocker interval. Never borrow that interval from a supported dependency.
    """
    scope = _dict(record.get('scope')) or _dict(record.get('scope_identity'))
    explicit = {key: record.get(key) if record.get(key) is not None else scope.get(key) for key in
                ('source_id', 'thread_id', 'start_ns', 'end_ns')}
    supplied = any(value is not None and value != '' for value in explicit.values())
    owner = explicit if supplied else finding
    output = dict(basis='saved_check_scope' if supplied else 'observation_scope',
                  source_id=_text(owner.get('source_id')),
                  thread_id=_number(owner.get('thread_id')),
                  start_ns=_number(owner.get('start_ns')), end_ns=_number(owner.get('end_ns')))
    if not supplied:
        result = _dict(finding.get('result')) or finding
        output['coverage'] = _coverage(finding.get('query_coverage') or result.get('query_coverage'))
    return output


def _check_context(record, finding):
    return dict(source_status=_text(record.get('source_status')),
                coverage=_coverage(record.get('coverage')),
                scope=_evidence_scope(record, finding))


def _dependency_contexts(finding):
    """Project bounded, already supported links and their saved scoped facts."""
    output = []
    result = _dict(finding.get('result')) or finding
    # External report streams retain finding-level facts while deliberately
    # narrowing the duplicate result envelope. Do not rehydrate raw previews.
    investigation = _dict(finding.get('sleep_investigation') or result.get('sleep_investigation'))
    blockers = [_dict(investigation.get('top_blocker'))] + list(
        _rows(investigation.get('blocker_ranking'))[:MAX_OBJECTS])
    seen = set()
    for hypothesis in _rows(finding.get('hypotheses'))[:MAX_CAUSES]:
        current = _dict(hypothesis)
        for _ in range(4):
            detail = _dict(current.get('sleep_detail'))
            nested = _dict(detail.get('root_cause'))
            tid = _number(detail.get('blocker_thread_id'))
            if current.get('status') != 'supported' or detail.get('status') != 'supported' or tid is None:
                break
            key = (tid, current.get('id'), nested.get('mechanism'))
            if key not in seen and len(output) < MAX_CAUSES:
                seen.add(key)
                # The result belongs to this saved blocker, not to the main
                # thread's complete bounding interval or another candidate.
                saved = next((_dict(row.get('result')) for row in blockers
                    if row.get('thread_id') == tid and
                    _dict(row.get('result')).get('thread_id') == tid and
                    (not _dict(row.get('result')).get('source_id') or
                     _dict(row.get('result')).get('source_id') == finding.get('source_id'))), {})
                scope = _evidence_scope(saved, {}) if saved else {}
                if saved:
                    scope['source_id'] = _text(saved.get('source_id') or finding.get('source_id'))
                functions = saved.get('functions')
                output.append(dict(thread_id=tid, thread_name=_text(detail.get('blocker_thread_name')),
                    status=_text(current.get('status')), mechanism=_text(current.get('mechanism')),
                    nested_mechanism=_text(nested.get('mechanism')), nested_status=_text(nested.get('status')),
                    contribution_ns=_number(detail.get('contribution_ns')),
                    sleep_segment_count=_number(detail.get('sleep_segment_count')),
                    scope=scope, coverage=_coverage(saved.get('query_coverage')),
                    states_ns={key: value for key, value in _dict(saved.get('states_ns')).items()
                               if key in ('running', 'runnable', 'sleep', 'io', 'd') and _number(value) is not None},
                    function_count=len(functions) if isinstance(functions, list) else None))
            current = nested
            if not current:
                break
    return output


def frame_evidence_summary(frame):
    """Dedicated display view, never widen the existing statistics summary."""
    row = {key: frame[key] for key in ('frame_key', 'app_name', 'test_scene_name',
        'operation_ordinal', 'atom_scene_operation', 'baseline_match', 'conclusion_mode',
        'work_measurement_comparison') if key in frame}
    target = _dict(frame.get('target'))
    row['target'] = {key: target[key] for key in ('frame_display_name', 'vsync_id', 'frame_duration_ms') if key in target}
    row['target']['analysis_results'] = [{key: cause[key] for key in
        ('root_cause', 'root_cause_id', 'evidence', 'status', 'impact_duration_ns') if key in cause}
        for cause in _rows(target.get('analysis_results'))[:MAX_CAUSES]]
    return row


def _objects(finding):
    output = []
    seen = set()

    def add(kind, name, tid=None):
        name = _text(name)
        if not name and tid is not None:
            name = 'TID ' + str(tid)
        key = (kind, name, str(tid))
        if name and key not in seen and len(output) < MAX_OBJECTS:
            seen.add(key)
            output.append(dict(kind=kind, name=name, thread_id=tid))

    for hypothesis in _rows(finding.get('hypotheses'))[:MAX_CAUSES]:
        current = _dict(hypothesis)
        for _ in range(4):
            add('函数', _dict(current.get('function_detail')).get('name') or current.get('function'))
            wait = _dict(current.get('wait_detail'))
            add('等待点位', wait.get('marker'))
            add('已记录的持有线程', wait.get('owner_thread_name'), wait.get('owner_thread_id'))
            io = _dict(current.get('io_detail'))
            add('IO文件', io.get('file_path') or io.get('file'))
            sleep = _dict(current.get('sleep_detail'))
            add('阻塞线程', sleep.get('blocker_thread_name'), sleep.get('blocker_thread_id'))
            current = _dict(sleep.get('root_cause'))
            if not current:
                break
    return output


def _sample(finding, frame, checks, catalogue):
    from .legacy_report_adapter import _scope
    identity = finding.get('observation_id')
    frame = _dict(frame)
    target = _dict(frame.get('target'))
    scope = _dict(finding.get('scope'))
    display_scope = _scope(finding)
    metric_scope = _dict(_dict(finding.get('metric')).get('scope'))
    causes = []
    for cause in _rows(target.get('analysis_results'))[:MAX_CAUSES]:
        cause = _dict(cause)
        causes.append(dict(title=_text(cause.get('root_cause')), evidence=duration_text_ms(_text(cause.get('evidence'))),
            status=_text(cause.get('status')) or 'not_recorded',
            mechanism=_text(cause.get('root_cause_id')),
            impact_duration_ns=_number(cause.get('impact_duration_ns'))))
    # A sample absent from the frame page still has its saved native hypotheses.
    if not causes:
        for hypothesis in _rows(finding.get('hypotheses'))[:MAX_CAUSES]:
            hypothesis = _dict(hypothesis)
            causes.append(dict(title=_text(hypothesis.get('cause') or hypothesis.get('mechanism')),
                evidence=duration_text_ms(_text(hypothesis.get('reason'))), mechanism=_text(hypothesis.get('mechanism')),
                status=_text(hypothesis.get('status')) or 'not_recorded',
                impact_duration_ns=_number(hypothesis.get('impact_duration_ns'))))
    checked = []
    for check in checks[:MAX_CHECKS]:
        hypothesis = catalogue.get(check.get('hypothesis_id'), {})
        status = _text(check.get('status'))
        checked.append(dict(hypothesis_id=_text(check.get('hypothesis_id')),
            mechanism=_text(check.get('mechanism') or hypothesis.get('mechanism')),
            title=_text(hypothesis.get('title') or check.get('mechanism')) or '未记录机制名称',
            status=status, status_label=STATUS_LABELS.get(status, '状态未记录/无法识别'),
            impact_duration_ns=_number(check.get('impact_duration_ns')),
            **_check_context(check, finding),
            **_gap(check.get('reason_code') or check.get('reason'))))
    return dict(observation_id=identity, frame_key=frame.get('frame_key'),
        label=_text(target.get('frame_display_name')) or str(target.get('vsync_id') or metric_scope.get('do_frame_vsync_id') or finding.get('top_function') or '当前观测'),
        app_name=_text(frame.get('app_name') or display_scope.get('app_name') or finding.get('process_name')),
        test_scene_name=_text(frame.get('test_scene_name') or display_scope.get('test_scene_name')),
        operation=_text(frame.get('atom_scene_operation') or display_scope.get('atom_scene_operation')),
        source_id=_text(finding.get('source_id')), execution_id=_text(scope.get('test_case_execution_id')),
        objects=_objects(finding), causes=causes, dependencies=_dependency_contexts(finding),
        causes_omitted=max(0, len(_rows(target.get('analysis_results')))-MAX_CAUSES),
        checks=checked, checks_omitted=max(0, len(checks)-MAX_CHECKS),
        baseline_matched=_dict(frame.get('baseline_match')).get('matched'),
        comparison_mode=_text(frame.get('conclusion_mode')),
        # Display only a saved duration; do not reconstruct or union intervals.
        frame_duration_ms=_number(target.get('frame_duration_ms')))


def project_root_cause_evidence(result, report, *, frame_items=()):
    """Join existing group membership to saved sample/check records once."""
    findings = {}
    for row in _rows(result.get('findings')):
        if (isinstance(row, dict) and row.get('side') == 'target' and row.get('observation_id')
                and row.get('metric_kind') in ('jank', 'startup')
                and _dict(row.get('selection')).get('selected') is not False
                and _dict(row.get('metric')).get('is_anomalous') is not False
                and not (row.get('metric_kind') == 'jank' and row.get('count') == 0)):
            findings.setdefault(row['observation_id'], row)
    groups = _rows(result.get('groups'))
    # Restrict the additional frame index to samples actually shown on this page.
    wanted = set()
    grouped = set()
    for index, group in enumerate(groups):
        members = list(dict.fromkeys(identity for identity in _rows(_dict(group).get('members')) if identity in findings))
        grouped.update(identity for identity in members if identity in findings)
        if index < MAX_CASES:
            wanted.update(identity for identity in members[:MAX_SAMPLES] if identity in findings)
    ungrouped = [identity for identity in findings if identity not in grouped]
    wanted.update(ungrouped[:MAX_SAMPLES])
    # Native representative references are already selected by the producer.
    # Keep only these additional frame summaries; no new grouping or selection.
    directory = _dict(result.get('root_cause_categories'))
    if directory.get('schema') == 'native-root-cause-categories/1':
        for category in _rows(directory.get('categories'))[:MAX_CASES]:
            members = _rows(_dict(category).get('members'))
            for app in _rows(_dict(category).get('application_distribution')):
                for position in _rows(_dict(app).get('representative_member_indices'))[:MAX_SAMPLES]:
                    if type(position) is int and 0 <= position < len(members):
                        identity = _dict(members[position]).get('observation_id')
                        if identity in findings and len(wanted) < MAX_SAMPLE_DETAILS:
                            wanted.add(identity)
    compact = frame_items.iter_summaries if hasattr(frame_items, 'iter_summaries') else lambda: iter(frame_items)
    frames = {}
    rich_frames = {row.get('frame_key'): row for row in _rows(result.get('_report_frame_evidence'))}
    scope_views = {name: {} for name in ('application', 'test-case', 'operation')}
    scope_omitted = {name: 0 for name in scope_views}
    # Filter by explicit scope identity only. This is a display directory, not a
    # new problem group or an estimate of complete normal/anomaly populations.
    visited_frames = set()
    def with_startup_scopes():
        from .legacy_report_adapter import _scope
        for frame in compact():
            visited_frames.add(frame.get('frame_key'))
            yield frame
        for identity, finding in findings.items():
            if identity not in visited_frames and finding.get('metric_kind') == 'startup':
                # Directory identity is not a fabricated frame-page reference.
                yield dict(_scope(finding), frame_key=identity, _scope_only=True)
    for frame in with_startup_scopes():
        identity = frame.get('frame_key')
        if identity not in findings:
            continue
        app, case, operation = (frame.get(key) for key in ('app_name', 'test_scene_name', 'atom_scene_operation'))
        for level, parts in (('application', (app,)), ('test-case', (app, case)),
                             ('operation', (app, case, frame.get('operation_ordinal'), operation))):
            if not app or (level != 'application' and not case) or (level == 'operation' and not operation):
                continue
            if parts not in scope_views[level]:
                if len(scope_views[level]) >= MAX_SCOPES:
                    scope_omitted[level] += 1
                    continue
                scope_views[level][parts] = dict(app_name=app, label=' / '.join(str(x) for x in parts if x is not None),
                    sample_ids=[], sample_count=0)
            view = scope_views[level][parts]
            view['sample_count'] += 1
            if len(view['sample_ids']) < MAX_SAMPLES and len(wanted) < MAX_SAMPLE_DETAILS:
                view['sample_ids'].append(identity)
                wanted.add(identity)
        if identity in wanted:
            frames[identity] = rich_frames.get(identity, {} if frame.get('_scope_only') else frame)
    validation = _dict(result.get('hypothesis_validation'))
    catalogue = {row.get('id'): row for row in _rows(validation.get('hypotheses')) if isinstance(row, dict)}
    checks = defaultdict(list)
    for row in _rows(validation.get('matrix')):
        if isinstance(row, dict) and row.get('side') == 'target' and row.get('observation_id') in wanted:
            checks[row['observation_id']].append(row)
    # Unkeyed receipts explain a gap; they are not counted as checked signatures.
    gaps = defaultdict(list)
    for row in _rows(validation.get('unkeyed_receipts')):
        if isinstance(row, dict) and row.get('observation_id') in wanted:
            gaps[row['observation_id']].append(row)
    _log_diagnostics(findings, checks, gaps, wanted,
                     _dict(report.get('saved_core_evidence')).get('limitations'))
    existing = _dict(_dict(report.get('progressive_diagnosis')).get('scope_views'))
    descriptions = {row.get('id'): row for row in _rows(existing.get('root_cause')) if isinstance(row, dict)}
    core = _dict(report.get('saved_core_evidence'))
    responsibilities = defaultdict(list)
    for row in _rows(_dict(core.get('responsibility')).get('scopes')):
        if isinstance(row, dict) and row.get('side') != 'baseline':
            responsibilities[row.get('observation_id')].append(row)
    proposals = defaultdict(list)
    for row in _rows(_dict(core.get('solutions')).get('rows')):
        if isinstance(row, dict):
            proposals[row.get('frame_key')].append(row)

    def sample(identity):
        item = _sample(findings[identity], frames.get(identity), checks[identity], catalogue)
        item['gaps'] = [dict(_gap(row.get('reason_code') or row.get('reason')),
            mechanism=_text(row.get('mechanism')), status=_text(row.get('status')),
            hypothesis_id=_text(row.get('hypothesis_id')),
            **_check_context(row, findings[identity])) for row in gaps[identity][:MAX_CHECKS]]
        item['gaps_omitted'] = max(0, len(gaps[identity])-MAX_CHECKS)
        item['responsibility'] = responsibilities[identity][:MAX_CHECKS]
        item['proposal_states'] = proposals[identity][:MAX_CAUSES]
        return item

    from .root_distribution_projection import distributions
    cases = []
    for group in groups[:MAX_CASES]:
        group = _dict(group)
        members = list(dict.fromkeys(identity for identity in _rows(group.get('members')) if identity in findings))
        description = descriptions.get(group.get('id'), {})
        cases.append(dict(id=_text(group.get('id')), title=_text(description.get('title') or group.get('cause')) or '原因尚未明确',
            status=_text(group.get('status')) or 'not_recorded', mechanism=_text(group.get('mechanism')),
            evidence=_text(description.get('why')), action=_text(description.get('action')),
            validation_status=_text(group.get('validation_status')),
            saved_affected_metric_count=_number(group.get('affected_metric_count')),
            member_count=len(members), sample_ids=members[:MAX_SAMPLES],
            samples_omitted=max(0, len(members)-MAX_SAMPLES),
            **distributions(findings[identity] for identity in members)))
    coverage = _dict(result.get('coverage'))
    attribution = _dict(result.get('impact_attribution'))
    view = dict(schema=SCHEMA, cases=cases, cases_omitted=max(0, len(groups)-MAX_CASES),
        samples={identity: sample(identity) for identity in findings if identity in wanted},
        scope_views={level: list(views.values()) for level, views in scope_views.items()},
        scope_omitted_observations=scope_omitted,
        summary=dict(analyzed=_number(coverage.get('analyzed')), coverage_status=_text(coverage.get('status')),
            target_jank_frames=_number(attribution.get('target_jank_frames')),
            explained_union_frames=_number(attribution.get('explained_union_frames')),
            unexplained_frames=_number(attribution.get('unexplained_frames')),
            overlap_frames=_number(attribution.get('overlap_frames')),
            accounting_complete=attribution.get('accounting_complete'),
            validation_status=_text(validation.get('status')),
            signature_catalogue_complete=validation.get('signature_catalogue_complete')),
        ungrouped=dict(count=len(ungrouped), sample_ids=ungrouped[:MAX_SAMPLES],
            samples_omitted=max(0, len(ungrouped)-MAX_SAMPLES)))
    from .root_category_projection import project_categories
    categories = project_categories(result, frames, max_cases=MAX_CASES, max_samples=MAX_SAMPLES)
    if categories is not None:
        view['cases'] = categories['cases']
        view['cases_omitted'] = categories['cases_omitted']
        view['samples'].update(categories['samples'])
        view['category_schema'] = categories['schema']
    return view


def attach_to_report(report, result, *, frame_items=()):
    comparison=report.get('root_version_comparison') or {}
    # Reuse the native directory and its exact saved cause references when an
    # older result lacks the current directory; never bind by a display name.
    root_result=dict(result,root_cause_categories=comparison['target_categories']) if comparison.get('target_categories') else result
    report['root_cause_evidence'] = project_root_cause_evidence(root_result, report, frame_items=frame_items)
    from .report_version_comparison import attach_cases
    report['root_version_comparison']=attach_cases(report['root_cause_evidence'],comparison)
    from .application_trace_projection import attach as attach_application_trace
    attach_application_trace(report,result)
    from .root_distribution_projection import distributions
    report['application_operation_distribution']=distributions(row for row in _rows(result.get('findings')) if row.get('side')=='target' and row.get('metric_kind')=='jank')['operation_distribution']
