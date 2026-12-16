"""Read Codrax interval artifacts and project ranked evidence for summaries."""
import json
import math
from html import escape
from pathlib import Path

from .contracts import stable_id


def read_frame_selections(attempt, clips, targets):
    '''Bind Codrax's selected doFrame windows to the original request.'''
    sides = {clip['side']: clip for clip in clips}
    if set(sides) != {'target', 'baseline'} or not targets:
        return {}
    selections = {}
    for path in attempt.glob('.codrax/blob/*/trace-frame-selection-*.json'):
        try:
            payload = json.loads(path.read_text('utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict) or payload.get('status') != 'reference_only':
            continue
        selected_id, candidates = payload.get('selected_id'), payload.get('candidates')
        if not isinstance(selected_id, str) or not selected_id or not isinstance(candidates, list):
            continue
        selected = [row['frame'] for row in candidates if isinstance(row, dict)
                    and isinstance(row.get('frame'), dict) and row['frame'].get('id') == selected_id]
        if len(selected) != 1:
            continue
        investigation = payload.get('investigation')
        comparison = investigation.get('comparison') if isinstance(investigation, dict) else None
        if not isinstance(comparison, dict):
            continue
        anchors = {}
        for side, key, frame in (('target', 'current', payload.get('target')),
                                 ('baseline', 'baseline', selected[0])):
            clip, query = sides[side], comparison.get(key)
            if not isinstance(frame, dict) or not isinstance(query, dict):
                break
            vsync, tid, lo, hi = (frame.get(name) for name in ('vsync', 'tid', 'start_ns', 'end_ns'))
            start, end = query.get('time_start'), query.get('time_end')
            export = clip.get('export_receipt') or {}
            if (not all(type(value) is int for value in (vsync, tid, lo, hi))
                    or not export.get('complete')
                    or not max(clip['export_start_ns'], export['start_ns']) <= lo < hi <= min(clip['export_end_ns'], export['end_ns'])
                    or not isinstance(query.get('path'), str) or Path(query['path']) != Path(clip['path'])
                    or query.get('pid') != tid or query.get('view') != 'window_stats'
                    or not all(type(value) in (int, float) and math.isfinite(value) for value in (start, end))
                    or round(start * 1e9) != lo or round(end * 1e9) != hi):
                break
            anchors[side] = dict(vsync_id=vsync, thread_id=tid, start_ns=lo, end_ns=hi,
                                 source_id=clip['source_id'])
        if len(anchors) != 2:
            continue
        anchor = anchors['target']
        matches = [frame for frame in targets
                   if all(frame.get(key) == anchor[key] for key in ('source_id', 'thread_id', 'vsync_id', 'end_ns'))
                   and frame['start_ns'] <= anchor['start_ns']]
        if len(matches) != 1:
            continue
        identity = matches[0]['observation_id']
        value = dict(status=payload['status'], **anchors)
        if identity not in selections:
            selections[identity] = value
        elif selections[identity] != value:
            selections[identity] = None
    return {identity: value for identity, value in selections.items() if value is not None}


def read_investigation(path, clips, *, frame_scope=None):
    from .codrax_runner import _normalize_result

    try:
        payload = json.loads(path.read_text('utf-8-sig'))
        if not isinstance(payload, dict) or (payload.get('artifact_schema_version') != 1
                                              and payload.get('schema_version') != 2):
            raise ValueError('unsupported Codrax investigation artifact schema')
    except (OSError, ValueError) as error:
        return dict(status='unavailable', reason_code=type(error).__name__, roots=[], comparisons=[])

    sides = {clip['side']: clip for clip in clips}
    labels = {Path(clip['path']).name: clip for clip in clips}
    rejected = []
    try:
        normalized = _normalize_result(payload, on_rejection=lambda index, reason: rejected.append(
            dict(rank=index+1, reason=reason)))
        roots = []
        for root in normalized['conclusions']:
            label, scope = root['artifact_label'], root['window_scope']
            clip = labels.get(label) if isinstance(label, str) and label else clips[0] if not label and len(clips) == 1 else None
            if clip is None:
                rejected.append(dict(rank=root['rank'], reason='trace_identity_unverified'))
                continue
            if scope is not None and not isinstance(scope, dict):
                rejected.append(dict(rank=root['rank'], reason='invalid_query_window'))
                continue
            if scope and scope.get('role') != 'unknown_query_window':
                left, right = scope.get('query_window_start_ts', 0), scope.get('query_window_end_ts')
                if (not all(type(value) in (int, float) and math.isfinite(value) for value in (left, right))
                        or not clip['export_start_ns'] <= round(left*1e9) < round(right*1e9) <= clip['export_end_ns']):
                    rejected.append(dict(rank=root['rank'], reason='invalid_query_window'))
                    continue
                root = dict(root, window_scope=dict(scope, query_window_start_ts=left))
            subject = root.get('query_subject_scope')
            if subject is not None and (not isinstance(subject, dict) or
                    not isinstance(subject.get('query_target'), dict)):
                rejected.append(dict(rank=root['rank'], reason='invalid_query_subject'))
                continue
            roots.append(dict(root, source_id=clip['source_id'], side=clip['side']))
        root_status = payload.get('status')
        reason = normalized.get('reason_code')
        if rejected:
            root_status, reason = ('partial' if roots else 'invalid'), 'root_records_rejected'
    except (TypeError, ValueError) as error:
        roots, root_status, reason = [], 'invalid', str(error)

    comparison = payload.get('comparison_report')
    comparisons = []
    comparison_rejections = 0
    anchors = None
    if len(sides) == 2 and isinstance(comparison, dict) and comparison.get('schema_version') == 1:
        if frame_scope is not None:
            anchors = _comparison_anchors(comparison, sides, frame_scope)
        records = comparison.get('comparisons')
        if isinstance(records, list) and (frame_scope is None or anchors):
            for record in records:
                if not isinstance(record, dict) or record.get('status') != 'available':
                    continue
                comparison_rejections += 1
                if (record.get('quantity_kind'), record.get('operation'), record.get('unit')) != (
                        'measured_duration', 'current_minus_baseline', 'ns'):
                    continue
                operands = []
                for key, side in (('baseline', 'baseline'), ('current', 'target')):
                    measurement = record.get(key)
                    clip = sides[side]
                    if (not isinstance(measurement, dict) or measurement.get('status') != 'available'
                            or not isinstance(measurement.get('source_ref'), str)
                            or Path(measurement['source_ref']) != Path(clip['path'])
                            or not all(isinstance(measurement.get(field), str) and measurement[field]
                                       for field in ('measurement_id','source_generation','caliber','coverage','query_ref','metric'))
                            or not all(type(measurement.get(field)) is int for field in ('thread_id','start_ns','end_ns','value'))
                            or not clip['export_start_ns'] <= measurement['start_ns'] < measurement['end_ns'] <= clip['export_end_ns']
                            or measurement['value'] < 0):
                        break
                    if anchors:
                        anchor = anchors[key]
                        if (measurement['thread_id'] != anchor['tid']
                                or not anchor['start_ns'] <= measurement['start_ns'] < measurement['end_ns'] <= anchor['end_ns']):
                            break
                    operands.append(dict(measurement, source_id=clip['source_id']))
                if len(operands) != 2:
                    continue
                baseline, current = operands
                delta = record.get('delta')
                if (baseline['metric'] != current['metric'] or current['metric'] != record.get('metric')
                        or baseline['caliber'] != current['caliber'] or type(delta) is not int
                        or delta != current['value'] - baseline['value']):
                    continue
                comparisons.append(dict(record, baseline=baseline, current=current))
                comparison_rejections -= 1
    comparison_status = comparison.get('status') if isinstance(comparison, dict) else None
    if frame_scope is not None and not comparisons and comparison_status in ('available', 'partial'):
        comparison_status = 'unavailable'
    elif comparison_rejections:
        comparison_status = 'partial' if comparisons else 'unavailable'
    result = dict(status=root_status, reason_code=reason, roots=roots, comparisons=comparisons,
                  comparison_status=comparison_status)
    if 'assessment_status' in payload:
        result['assessment_status'] = payload['assessment_status']
    if rejected:
        result['rejected_roots'] = rejected
    if comparison_rejections:
        result['rejected_comparisons'] = comparison_rejections
    if anchors:
        verified = comparison.get('verified_evidence')
        result.update(frame_pair=anchors,
                      selection_grade=verified.get('selection_grade') if isinstance(verified, dict) else None)
    if set(sides) == {'baseline', 'target'} and isinstance(comparison, dict) and comparison.get('schema_version') == 1:
        from .summary_lock_work import read_lock_work
        result['lock_work'] = read_lock_work(comparison, sides) if frame_scope is None or anchors else []
    return result


def _comparison_anchors(comparison, sides, requested):
    """Check the native pair against the one target and its authorized baseline."""
    verified = comparison.get('verified_evidence')
    pair = verified.get('frame_pair') if isinstance(verified, dict) else None
    if pair is None and 'baseline' in requested:
        pair = requested
    if not isinstance(pair, dict):
        return None
    for key, side in (('current', 'target'), ('baseline', 'baseline')):
        clip = sides[side]
        anchor = pair.get(key)
        if not isinstance(anchor, dict):
            return None
        frame_id, tid, lo, hi = (anchor.get(field) for field in ('frame_id','tid','start_ns','end_ns'))
        if not all(type(value) is int for value in (frame_id, tid, lo, hi)) or tid <= 0:
            return None
        receipt = clip['export_receipt']
        if not max(clip['export_start_ns'], receipt['start_ns']) <= lo < hi <= min(clip['export_end_ns'], receipt['end_ns']):
            return None
        expected = requested.get(key)
        if expected is not None:
            if frame_id != expected['frame_id'] or tid != expected['tid']:
                return None
            if 'baseline' in requested:
                if (lo, hi) != (expected['start_ns'], expected['end_ns']):
                    return None
            elif not expected['start_ns'] <= lo < hi <= expected['end_ns']:
                return None
        elif not clip['start_ns'] <= lo < hi <= clip['end_ns']:
            return None
    return pair


def root_proves_frame_cause(frame_record, root):
    scope = root.get('window_scope') or {}
    subject = root.get('query_subject_scope') or {}
    if (frame_record.get('frame_binding_error')
            or (frame_record.get('investigation_json') or {}).get('frame_binding_status') == 'invalid'
            or frame_record.get('context_basis') in ('operation_reference', 'original_traces') or root['side'] != 'target'
            or root['causal_qualifier'] != 'proven' or scope.get('role') != 'requested_scope_principal'
            or len(frame_record.get('investigation_target_ids') or ()) != 1):
        return False
    frame = frame_record['target_frame']
    return (frame['source_id'] == root['source_id']
            and subject.get('request_binding') == 'requested_thread_id'
            and (subject.get('query_target') or {}).get('tid') == frame['thread_id']
            and round(scope['query_window_start_ts']*1e9) == frame['start_ns']
            and round(scope['query_window_end_ts']*1e9) == frame['end_ns'])


def rank_investigations(frames, *, compare):
    by_interval = {}
    for frame in frames:
        if frame.get('investigation_json') and frame.get('status') in ('succeeded', 'partial'):
            by_interval.setdefault(frame['investigation_id'], frame)
    grouped = {}
    for identity, frame_record in by_interval.items():
        receipt = frame_record['investigation_json']
        if compare:
            workbench = receipt.get('workbench_frame')
            facts = workbench_comparisons(workbench) if workbench else receipt['comparisons']
            for fact in facts:
                baseline, current = fact['baseline'], fact['current']
                basis = ('paired_frame' if workbench['comparison_status'] == 'attribution_allowed'
                         and workbench['selection']['selection_grade'] == 'matched' else
                         'operation_reference') if workbench else frame_record.get('context_basis')
                key = (fact['metric'], current['caliber'], baseline['coverage'], current['coverage'],
                       (fact['delta'] > 0) - (fact['delta'] < 0), basis)
                group = grouped.setdefault(key, dict(samples=set(), example=fact, context_basis=basis))
                pair = tuple((side['source_id'], side['start_ns'], side['end_ns'], side['value'], side.get('thread_id'))
                             for side in (baseline,current))
                group['samples'].add(pair)
                if abs(fact['delta']) > abs(group['example']['delta']):
                    group['example'] = fact
        else:
            basis = frame_record.get('context_basis')
            reference = basis in ('operation_reference', 'original_traces')
            for root in receipt['roots']:
                if root['side'] != 'target':
                    continue
                key = (root['mechanism'], root['thread_name'], root['resource_name'], root['phase_name'],
                       root['impact_caliber'], root['causal_qualifier'], root.get('mechanism_qualifier'), reference)
                group = grouped.setdefault(key, dict(intervals=set(), frames=set(), example=root,
                                                     reference=reference))
                group['intervals'].add(identity)
                if root_proves_frame_cause(frame_record, root):
                    frame = frame_record['target_frame']
                    group['frames'].add((frame['source_id'],frame['thread_id'],frame['start_ns'],frame['end_ns']))
                if root['impact_ms'] > group['example']['impact_ms']:
                    group['example'] = root
    ranked = ([dict(example=group['example'], sample_count=len(group['samples']), context_basis=group['context_basis'])
               for group in grouped.values()]
              if compare else [dict(example=group['example'], frame_count=len(group['frames']),
                                    sample_count=len(group['intervals']),
                                    **({'reference': True} if group['reference'] else {})) for group in grouped.values()])
    return sorted(ranked, key=lambda row: _ranking_key(row, compare))


def _paired_annotation(witness):
    left, right = witness['target'], witness['baseline']
    if witness['mechanism'] == 'priority_insufficiency':
        note = (f"代表帧等待调度期间占时最长的优先级分别为 {left['selected_priority']} 和 "
                f"{right['selected_priority']}，仅说明优先级与等待时间同时有差异。")
    elif witness['baseline_status'] != 'measured':
        # Go uses zero operands to bound the local amount. They are not baseline observations.
        if witness['impact_kind'] == 'counterfactual_estimate':
            note = "代表帧的 CPU 供给影响为目标侧反事实估算，未做双侧实测。"
        else:
            note = f"仅目标侧观察到 {left['identity']}，基线缺少同一对象的证据，无法确认该项差值。"
        return dict(mechanism=witness['mechanism'], target=left, baseline_status=witness['baseline_status'],
                    interpretation=note)
    else:
        note = (f"代表帧中 {left['identity']} 在状态增量内的相关时长为 {witness['impact_duration_ns']/1e6:.3f} ms，"
                "不能重复相加或据此推算优化收益。")
    return dict(witness, interpretation=note)


def workbench_comparisons(workbench, *, deltas=None):
    from .paired_frame_evidence import pair_target

    # A target-only frame handoff can omit comparison status entirely.
    if workbench.get('comparison_status') not in ('attribution_allowed', 'descriptive'):
        return
    windows = workbench['windows']
    selection = workbench['selection']
    annotations = {}
    if workbench['comparison_status'] == 'attribution_allowed' and selection['selection_grade'] == 'matched':
        for witness in workbench.get('paired_differences', ()):
            annotations['main.' + witness['scheduler_state']] = witness
        if priority := workbench.get('paired_priority'):
            annotations['main.runnable'] = priority
    if deltas is None:
        deltas = workbench.get('deltas') or {}
    for name, delta in deltas.items():
        target = selection['target']
        baseline = selection['baseline']
        yield dict(metric=name, delta=delta['delta_ns'], baseline_reason=delta.get('baseline_reason'),
            **({'paired_evidence': _paired_annotation(annotations[name])} if name in annotations else {}),
            current=dict(windows[pair_target(windows)], source_id=target['source_id'],
                value=delta['target_ns'], caliber=delta['caliber'], coverage='complete',
                thread_id=target['frame']['tid']),
            baseline=dict(windows['baseline'], source_id=baseline['source_id'],
                value=delta['baseline_ns'], caliber=delta['caliber'], coverage=delta['baseline_status'],
                thread_id=baseline['frame']['tid']))


def _ranking_key(row, compare):
    value = row['example']
    if compare:
        return (value['delta'] <= 0, -row['sample_count'], -abs(value['delta']))
    return (-row['frame_count'], value['impact_caliber'] != 'effective_attribution', -value['impact_ms'])


def refresh_investigation_html(evidence, field, batches, settings, check, *, compare, section, operation_notes=()):
    from .summary_editor import edit, fact_html, section_html

    if not batches and not operation_notes:
        return evidence
    marker = '<!-- codrax-investigation-summary -->'
    identity = stable_id('codrax-investigation-summary', (batches,operation_notes) if operation_notes else batches)
    if (evidence.get('investigation_editor_receipt') or {}).get('identity') == identity and marker in evidence[field]:
        return evidence
    facts = []
    ordered = [(label,row,compare and 'baseline' in row['example']) for label,rows in batches for row in rows]
    ordered.sort(key=lambda item: (not item[2], _ranking_key(item[1], item[2])))
    for index, (label, row, measured_pair) in enumerate(ordered):
        value = row['example']
        if measured_pair:
            baseline, current = value['baseline'], value['current']
            scope = ('共同阶段' if row.get('context_basis') in ('comparable_stage', 'paired_key_events')
                     else '已匹配帧调查区间' if row.get('context_basis') == 'paired_frame' else '双侧样本参考')
            baseline_qualifier = ('（缺测按零计，' + (value.get('baseline_reason') or '未提供原因') + '）'
                if baseline.get('coverage') == 'assumed_zero' else '（实测零）' if baseline.get('coverage') == 'measured_zero'
                else '（覆盖未知）' if not baseline.get('coverage') else '')
            text = (f"{scope}内的 {value['metric']}，目标 {current['value']/1e6:.3f} ms，基线 {baseline['value']/1e6:.3f} ms{baseline_qualifier}，"
                    f"代表差值 {value['delta']/1e6:+.3f} ms，{row['sample_count']} 组测量，口径 {current['caliber']}，丢帧因果待核实。")
            if witness := value.get('paired_evidence'):
                text += witness['interpretation']
        else:
            bound = f"已核实关联 {row['frame_count']} 帧，" if row['frame_count'] else ''
            caliber = '有效归因' if value['impact_caliber']=='effective_attribution' else '窗口投影'
            if row.get('reference'):
                text = (f"目标侧参考窗口观察：{value['summary']}。{row['sample_count']} 个调查区间，"
                        f"代表参考值 {value['impact_ms']:.3f} ms（{caliber}），未证实帧级因果。")
            else:
                text = (f"{'目标侧观测：' if compare else ''}{value['summary']}。{bound}{row['sample_count']} 个调查区间，"
                        f"代表影响 {value['impact_ms']:.3f} ms（{caliber}）。")
        facts.append(fact_html(f'<li>{escape(label+text)}</li>', f'codrax-investigation-conclusion-{index}'))
    for index,note in enumerate(operation_notes):
        facts.append(fact_html('<li>'+escape(note)+'</li>',f'operation-planning-{index}'))
    check()
    body, receipt = edit(settings, section_html(section, facts), check,
                         prompt_prefix='使用结构化调查证据组织补充说明，保留已有排序及测量和因果限定。')
    html = evidence[field].partition(marker)[0]
    html = html.partition('<!-- single-version-investigation-summary -->')[0]
    html += marker+'<section><h3>codrax agent 调查补充</h3>'+body+'</section>'
    return dict(evidence, investigation_editor_receipt=dict(receipt, identity=identity), **{field:html})
