"""Bounded dossiers for existing native problem groups, from saved fields only.

This is report projection: no grouping, ranking, negative inference, causal
decision or impact accounting. Missing checks and missing totals remain unknown.
"""
from collections import defaultdict
from math import isfinite

SCHEMA = 'root-cause-evidence/1'
MAX_CASES = 200
MAX_SAMPLES = 6
MAX_CHECKS = 12
MAX_CAUSES = 6
MAX_OBJECTS = 8
MAX_TEXT = 600
MAX_SCOPES = 200
MAX_SAMPLE_DETAILS = 4096

STATUS_LABELS = {
    'supported': '证据支持', 'refuted': '有反证', 'not_applicable': '不适用',
    'insufficient': '证据不足', 'unassessed': '未检查', 'unchecked': '未检查',
}
# These describe the saved gap, not a new diagnosis or a predicted mechanism.
GAPS = {
    'scheduler_coverage_incomplete': ('调度状态覆盖不完整', '核对当前线程、区间的采集覆盖与丢事件记录；缺失部分仍无法判断。'),
    'application_frame_association_unproven': ('应用与帧的关联未获证明', '补齐应用、线程身份及帧关联证据后再判断。'),
    'deep_analysis_not_completed': ('深入调查尚未完成', '检查任务停止原因，继续调查该样本。'),
    'time_range_complete_unproven': ('时间范围完整性未获证明', '核对采集首尾、分析区间及完整性记录。'),
    'thread_scope_complete_unproven': ('相关线程覆盖未获证明', '核对相关线程是否均被采集并纳入调查。'),
    'event_families_complete_unproven': ('所需事件覆盖未获证明', '核对事件采集配置与解析支持；不能仅凭未见事件判断机制不存在。'),
    'trace_quality_gap': ('Trace存在质量缺口', '核对丢事件与损坏记录；必要时重新采集受影响区间。'),
    'partial_investigation': ('调查尚未完成', '核对保存的停止原因；若额度或取消导致中断，继续调查。'),
    'budget_exhausted': ('取证额度已耗尽', '继续取证后再判断未完成部分。'),
    'no_complete_signature_check': ('尚无针对该具体机制的完整检查', '对该机制及对象继续核查；其他机制成立不代表它已被排除。'),
    'mechanism_not_checked': ('尚未检查该机制', '执行对应机制检查后再判断。'),
    'candidate_signature_missing': ('证据尚未绑定到具体机制对象', '补齐对象与证据关联，再进行逐样本验证。'),
    'conflicting_mechanism_receipts': ('机制检查记录冲突', '核对同一样本的检查范围与记录，当前不能确认或排除。'),
    'required_state_absent': ('完整检查中未出现所需调度状态', '仅对当前样本不适用，不作为其他样本的排除证明。'),
    'complete_signature_check': ('针对该具体机制的完整检查提供反证', '反证仅适用于此样本、机制和检查范围。'),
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
    label, action = GAPS.get(code, ('未记录可解释的检查原因', '查看原始证据并补充检查记录；当前不推断缺失原因。'))
    return dict(reason_code=code, reason=label, next_step=action)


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
        causes.append(dict(title=_text(cause.get('root_cause')), evidence=_text(cause.get('evidence')),
            status=_text(cause.get('status')) or 'not_recorded',
            mechanism=_text(cause.get('root_cause_id')),
            impact_duration_ns=_number(cause.get('impact_duration_ns'))))
    # A sample absent from the frame page still has its saved native hypotheses.
    if not causes:
        for hypothesis in _rows(finding.get('hypotheses'))[:MAX_CAUSES]:
            hypothesis = _dict(hypothesis)
            causes.append(dict(title=_text(hypothesis.get('cause') or hypothesis.get('mechanism')),
                evidence=_text(hypothesis.get('reason')), mechanism=_text(hypothesis.get('mechanism')),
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
            **_gap(check.get('reason_code') or check.get('reason'))))
    return dict(observation_id=identity, frame_key=frame.get('frame_key'),
        label=_text(target.get('frame_display_name')) or str(target.get('vsync_id') or metric_scope.get('do_frame_vsync_id') or identity),
        app_name=_text(frame.get('app_name') or display_scope.get('app_name') or finding.get('process_name')),
        test_scene_name=_text(frame.get('test_scene_name') or display_scope.get('test_scene_name')),
        operation=_text(frame.get('atom_scene_operation') or display_scope.get('atom_scene_operation')),
        source_id=_text(finding.get('source_id')), execution_id=_text(scope.get('test_case_execution_id')),
        objects=_objects(finding), causes=causes,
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
                scope_views[level][parts] = dict(label=' / '.join(str(x) for x in parts if x is not None),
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
        item['gaps'] = [_gap(row.get('reason_code') or row.get('reason')) for row in gaps[identity][:MAX_CHECKS]]
        item['gaps_omitted'] = max(0, len(gaps[identity])-MAX_CHECKS)
        item['responsibility'] = responsibilities[identity][:MAX_CHECKS]
        item['proposal_states'] = proposals[identity][:MAX_CAUSES]
        return item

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
            samples_omitted=max(0, len(members)-MAX_SAMPLES)))
    coverage = _dict(result.get('coverage'))
    attribution = _dict(result.get('impact_attribution'))
    return dict(schema=SCHEMA, cases=cases, cases_omitted=max(0, len(groups)-MAX_CASES),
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


def attach_to_report(report, result, *, frame_items=()):
    report['root_cause_evidence'] = project_root_cause_evidence(result, report, frame_items=frame_items)
