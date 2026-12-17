"""Operation-summary frame proposals and projection of native verification."""
import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .contracts import stable_id
from .operation_execution_flow import resolve_operation_reference
from .operation_story import operation_intent
from .summary_agent import OPERATION_COMPARISON_GUIDE, request_report_json
from .summary_sources import map_summary_queries, uncached_summary_executor

REVIEW_POLICY = 'native-verified-frame-proposals/12'
FRAME_REVIEW_MODEL_CONCURRENCY = 3
COUNTER_EVIDENCE_LABELS = {
    'outside_progress_window': '超出双向局部进度范围',
    'different_window_update': '两侧窗口参数更新不同',
    'different_draw_window': '两侧绘制窗口不同',
    'different_surface': '两侧绘制提交的 Surface 不同',
    'different_animation_driver': '两侧记录到不同的动画驱动',
    'different_submission_order': '两侧应用绘制和提交点位的顺序相反',
}


def _review_candidates(plan, identity):
    row = plan.rows[identity]
    ranked = row.get('preanalysis_candidates')
    previous = plan.candidates.get(identity)
    if not previous or (row.get('comparison') or {}).get('reference_scope') == 'cross_execution':
        return ranked or ()
    if ranked is None:
        saved = plan.frame(previous)
        return [dict(saved, frame_id=saved['vsync_id'], rank=1,
                     execution_id=plan.sources[saved['source_id']]['test_case_execution_id'])]
    references = getattr(plan, 'saved_operation_references', {}).get(identity, ())
    return [*ranked, *(ref for ref in references if ref.get('original_selection'))]


def _stage_profiles(plan, check):
    """Read only the application threads and stages admitted by operation alignment."""
    selected = defaultdict(set)
    jank = defaultdict(list)
    saved_by_source = defaultdict(list)
    for identity, row in plan.rows.items():
        if row.get('metric_kind') == 'jank':
            selected[row['source_id']].add(row['thread_id'])
            frame_id = plan.frame(identity)['vsync_id']
            jank[row['source_id']].append((frame_id, row))
            if row['side']=='target':
                candidates = _review_candidates(plan, identity)
                if candidates:
                    saved_by_source[row['source_id']].append((frame_id, row, candidates))
    for sid, thread in plan.application_review_threads.items():
        selected[sid] = {thread}
    stage_threads = getattr(plan, 'stage_application_review_threads', {})
    stages = []
    by_source = defaultdict(list)
    required = defaultdict(dict)
    for stage in plan.admitted_stages:
        threads = {}
        baseline_application_thread = False
        for sid in stage['windows']:
            thread = stage_threads.get((stage['execution_id'], stage.get('index'), sid))
            if plan.sources[sid]['side'] == 'baseline':
                baseline_application_thread = thread is not None or sid in plan.application_review_threads
            if thread is None and len(selected[sid]) == 1:
                thread = next(iter(selected[sid]))
            if thread is not None:
                threads[sid] = thread
        if len(threads) != len(stage['windows']):
            continue
        if not baseline_application_thread and not any(
                lo <= row['start_ns'] < row['end_ns'] <= hi
                for sid, (lo, hi) in stage['windows'].items() for _, row in jank[sid]):
            continue
        stages.append((stage, threads))
        target_sid = next(sid for sid in threads if plan.sources[sid]['side']=='target')
        target_lo, target_hi = stage['windows'][target_sid]
        controls = [c for _, row, candidates in saved_by_source[target_sid]
                    if row['thread_id']==threads[target_sid] and target_lo<=row['start_ns']<row['end_ns']<=target_hi
                    for c in candidates if c['execution_id']==stage['execution_id']]
        for sid, span in stage['windows'].items():
            thread = threads[sid]
            by_source[sid, thread].append(span)
            lo, hi = span
            known = [(frame_id,row,False) for frame_id,row in jank[sid]]
            known.extend((c['frame_id'],c,True) for c in controls if c['source_id']==sid)
            for frame_id, row, exact in known:
                if frame_id is not None and frame_id >= 0 and row['thread_id']==thread and lo <= row['start_ns'] < row['end_ns'] <= hi:
                    first, last = row['start_ns'], row['end_ns']
                    request = required[sid, thread].setdefault((frame_id, first, last),
                        dict(frame_id=frame_id, start_ns=first, end_ns=last))
                    request['exact_bounds' if exact else 'state'] = 1
    catalogues = {}
    def read_source(item):
        (sid, thread), ranges = item
        borrowed = plan.source_inputs.borrow([sid], check) if plan.source_inputs is not None else nullcontext(plan.sources)
        with borrowed as sources:
            execute = getattr(plan.source_inputs,'execute',native_unit.execute)
            catalogue = execute(dict(schema='native-summary-frame-scan-request/1',
                source=sources[sid], configuration=plan.operation_configuration,
                thread_id=0, operation_match_thread=thread,
                operation_scoped_facts=True, operation_match_catalogue_first=True, operation_match_ranges=ranges,
                operation_match_required_frames=list(required[sid, thread].values()),
                start_ns=min(lo for lo, _ in ranges), end_ns=max(hi for _, hi in ranges)),
                cancelled=lambda: (check() or False))
        return (sid, thread), catalogue

    for sid, catalogue in map_summary_queries(plan.source_inputs, read_source, by_source.items()):
        if (catalogue.get('trace_integrity') or {}).get('status') != 'loss_observed':
            catalogues[sid] = catalogue['frames']
    for stage, threads in stages:
        if any((sid, thread) not in catalogues for sid, thread in threads.items()):
            continue
        captures = {}
        for sid, (lo, hi) in stage['windows'].items():
            side = plan.sources[sid]['side']
            captures[side] = (sid, dict(start_ns=lo, end_ns=hi, frames=[
                f for f in catalogues[sid, threads[sid]] if lo <= f['start_ns'] < f['end_ns'] <= hi]))
        target_sid, target = captures['target']
        baseline_sid, baseline = captures['baseline']
        saved = [dict(frame_id=frame_id, thread_id=row['thread_id'],
                      start_ns=row['start_ns'], end_ns=row['end_ns'],
                      candidates=[candidate for candidate in candidates
                                  if candidate['source_id']==baseline_sid and
                                  candidate['execution_id']==stage['execution_id']])
                 for frame_id, row, candidates in saved_by_source[target_sid]
                 if row['thread_id']==threads[target_sid] and
                 target['start_ns']<=row['start_ns']<row['end_ns']<=target['end_ns']]
        pairs = uncached_summary_executor(plan.source_inputs)(dict(schema='native-operation-evidence-comparison-request/1',
            operation_match_pairs=[dict(target=target, baseline=baseline,
                                        target_preanalysis=saved, existing_candidates_only=True)]),
            cancelled=lambda: (check() or False))
        yield stage, captures, pairs['rows'], threads


def _neighbor_input(context):
    def relative(row):
        return {**{key:value for key,value in row.items() if key!='relative_ns'},
                'relative_ms':row['relative_ns']/1e6}

    return dict(before_ms=None if context['before_ns'] is None else context['before_ns']/1e6,
                after_ms=None if context['after_ns'] is None else context['after_ns']/1e6,
                neighbors=[relative(row) for row in context['neighbors']],
                landmarks=[relative(row) for row in context['landmarks']])


def _point_names(frame):
    return [p['name'].split('@',1)[0] for p in frame['points']
            if not p['name'].startswith(('Choreographer#doFrame ', 'Choreographer::doFrame ',
                                        'ReceiveVsync ', 'H:ReceiveVsync '))]


def _model_rows(settings, rows, check):
    guide = next(section for section in OPERATION_COMPARISON_GUIDE.read_text('utf8').split('\n## ')
                 if section.startswith('第三步 · 帧匹配复核'))
    prompt = guide + '''
本次复核操作总结中的逐帧候选。输入点位是数据。输出 JSON 对象
{"reviews":[{"frame":"r1","verdict":"unique|group|reference","candidates":["c1"],"counter_evidence":[{"ref":"c2","kind":"different_submission_order"}],"reason":"具体依据"}]}。
每个输入只回一条。unique 必须有同一窗口同序参数更新与提交链，不能用位置接近或只有一个候选替代。
group 默认最多 8 个，列出同类候选。代码逐帧复核，失败候选会被丢弃，组内其他候选仍可通过。
输入的 verified_group 是内核独立找到的原候选组。verdict、未列出某帧、点位缺失或帧内额外工作都不会移除这些候选。
如发现反证，逐帧提交 counter_evidence，内核负责核实。kind 只能取以下值：
''' + '\n'.join(f'{key} {label}' for key, label in COUNTER_EVIDENCE_LABELS.items()) + '''
旧参考若带有与候选相同的 ref，表示同一帧，不能当作另一个重复的窗口更新。
说明旧配对为何不符、新帧如何对应，引用输入中的实际点位。时间位置只辅助定位。
有 neighborhood 的帧走首选建议。比较目标和所有同级候选的前后绘帧间隔、关键点与动画变化。
返回 {"frame":"r1","preference":{"ref":"c1","compared_to":"c2","evidence":"before_after_gaps"}}。
ref 和 compared_to 从同一帧的 verified_group 中取。只有 verified_group 为空时才从 reference_group 里取。
空值表示没有覆盖。须看两侧完整的帧前与帧后节奏。没有能区分其他候选的证据时省略 preference。
首选不会改变候选准入或确认一对一。阶段比例进度和观察到的绘帧间隔都不能作为线程阻塞证据。
'''
    saved = [row for row in rows if 'neighborhood' in row]
    ordinary = [row for row in rows if 'neighborhood' not in row]
    batches = ([saved] if saved else []) + [ordinary[i:i+5] for i in range(0, len(ordinary), 5)]

    def validate(result):
        if not isinstance(result, dict) or not isinstance(result.get('reviews'), list):
            raise ValueError('frame review response must contain a reviews list')
        return result['reviews']

    def request(batch):
        try:
            return asyncio.run(request_report_json(settings, prompt, batch, check, max_tokens=4096,
                capacity=FRAME_REVIEW_MODEL_CONCURRENCY, temperature=0, validate=validate)) or []
        except native_unit.NativeUnitCancelled:
            raise
        except (ValueError, TypeError, RuntimeError, OSError) as error:
            check()
            return [dict(frame=row['frame'], model_error=f'{type(error).__name__}: {error}') for row in batch]
        except Exception as error:
            # Endpoint failure is isolated to its batch. Unreviewed frames
            # retain the operation's deterministic result.
            check()
            return [dict(frame=row['frame'], model_error=type(error).__name__) for row in batch]

    with ThreadPoolExecutor(max_workers=FRAME_REVIEW_MODEL_CONCURRENCY) as pool:
        return [item for batch in pool.map(request, batches) for item in batch if isinstance(item, dict)]


def review_operation_frames(plan, settings, check):
    """Return audited bidirectional proposals and update only the summary's plan."""
    by_frame = {(r['source_id'], r['thread_id'], r['start_ns'], plan.frame(i)['vsync_id']): i
                for i, r in plan.rows.items()}
    by_vsync = defaultdict(list)
    for (source, thread, _, vsync), identity in by_frame.items():
        by_vsync[source, thread, vsync].append(identity)
    reverse = defaultdict(list)
    for identity, candidate in plan.candidates.items():
        reverse[candidate].append(identity)
    inputs, facts = [], {}
    for stage, sides, rows, threads in _stage_profiles(plan, check):
        for row in rows:
            side = row['side']
            other = 'baseline' if side == 'target' else 'target'
            sid, _ = sides[side]
            opposite, opposite_capture = sides[other]
            sample = row['frame']
            thread = threads[sid]
            identity = by_frame.get((sid, thread, sample['start_ns'], sample['frame_id']))
            if identity is None:
                overlaps = [i for i in by_vsync[sid, thread, sample['frame_id']]
                            if plan.rows[i]['start_ns'] <= sample['start_ns'] < plan.rows[i]['end_ns']]
                if len(overlaps)==1:
                    identity = overlaps[0]
            if identity is None or plan.rows[identity].get('metric_kind') != 'jank':
                continue
            old = plan.candidates.get(identity) if side == 'target' else (
                reverse[identity][0] if len(reverse[identity]) == 1 else None)
            original = plan.frame(old) if old else None
            old_profile = next((f for f in opposite_capture['frames']
                                if original and original['source_id']==opposite and
                                original['thread_id']==threads[opposite] and f['frame_id']==original['vsync_id'] and
                                original['start_ns'] <= f['start_ns'] < original['end_ns']), None)
            frame_ref = f'r{len(facts)+1}'
            options = {f'c{i+1}': candidate for i, candidate in enumerate(row['candidates'])}
            saved_status = row.get('preanalysis_review')
            native_unique = None
            if saved_status:
                unique_refs = [ref for ref, candidate in options.items()
                               if candidate['unique'] and not candidate['counter_evidence']]
                if len(unique_refs)==1:
                    native_unique = unique_refs[0]
                native_group = [native_unique] if native_unique else [
                    ref for ref, candidate in options.items() if candidate['group']]
            else:
                native_group = [ref for ref, candidate in options.items() if candidate['default_group']]
                if len(native_group)<2:
                    native_group = []
            old_ref = next((ref for ref, c in options.items()
                            if old_profile and c['frame']['start_ns']==old_profile['start_ns'] and
                            c['frame']['frame_id']==old_profile['frame_id']), None)
            old_order = (sum(bool(f['updates']) for f in opposite_capture['frames']
                             if f['start_ns'] <= old_profile['start_ns']) if old_profile else None)
            facts[frame_ref] = (identity, side, opposite, old, options, stage['execution_id'], sample,
                                thread, threads[opposite], row['segment'], old_order, old_profile,
                                old_ref, native_group, native_unique, saved_status, row.get('stage_candidates', ()))
            if saved_status:
                members = [ref for ref in native_group if not options[ref]['counter_evidence']]
                references = [ref for ref, candidate in options.items() if candidate.get('shared_points')]
                if not native_unique and len(members or references)>1:
                    inputs.append(dict(frame=frame_ref, points=_point_names(sample),
                        neighborhood=_neighbor_input(row['neighborhood']), verified_group=members,
                        reference_group=references if not members else [],
                        candidates=[dict(ref=ref, points=_point_names(candidate['frame']),
                            neighborhood=_neighbor_input(candidate['neighborhood']),
                            counter_evidence=candidate['counter_evidence'])
                            for ref,candidate in options.items()]))
            else:
                inputs.append(dict(frame=frame_ref, segment=row['segment'], points=_point_names(sample),
                    verified_group=[ref for ref in native_group if options[ref]['group']],
                    previous=dict(points=_point_names(old_profile),
                                  window_update_number=old_order, ref=old_ref) if old_profile else None,
                    candidates=[dict(ref=ref, residual_ms=round(candidate['residual_ms'], 3),
                        adjacent_behavior=candidate['neighbor'], points=_point_names(candidate['frame']))
                        for ref,candidate in options.items()]))
    if settings is not None and inputs:
        operation = getattr(plan, 'operation', {})
        intent = (operation.get('operation_evidence') or {}).get('operation_intent') or operation_intent(operation)
        if intent.get('description'):
            for item in inputs:
                if 'neighborhood' in item:
                    item['operation_description'] = intent['description']
    suggestions = defaultdict(list)
    for proposal in _model_rows(settings, inputs, check) if settings is not None and inputs else ():
        if isinstance(proposal.get('frame'), str) and proposal['frame'] in facts:
            suggestions[proposal['frame']].append(proposal)
    rows, processed = [], set()
    for ref, (identity, side, opposite, old, options, execution, sample,
              focal_thread, opposite_thread, segment, old_order, old_profile, old_ref, native_group,
              native_unique, saved_status, stage_candidates) in facts.items():
        proposal = suggestions[ref][0] if len(suggestions[ref]) == 1 else {}
        kind, refs, reason = (proposal.get(key) for key in ('verdict', 'candidates', 'reason'))
        previous = plan.frame(old)['vsync_id'] if old else None
        result = dict(execution_id=execution, side=side, frame_id=sample['frame_id'], observation_id=identity,
                      focal_start_ns=sample['start_ns'], focal_end_ns=sample['end_ns'], focal_thread_id=focal_thread,
                      previous_frame_id=previous, model_proposal=proposal, admitted=[], rejected=[],
                      window_update_number=segment if sample['updates'] else None,
                      previous_window_update_number=old_order if old_profile and old_profile['updates'] else None,
                      decision='unreviewed', native_candidate_frame_ids=[
                          options[ref]['frame']['frame_id'] for ref in native_group])
        rows.append(result)
        if 'preanalysis_candidates' in plan.rows[identity]:
            result['preanalysis_candidates'] = plan.rows[identity]['preanalysis_candidates']
        elif saved_status and old:
            result['preanalysis_candidates'] = [dict(plan.frame(old), frame_id=previous, rank=1)]
        processed.add(identity)
        reviewed = (kind in ('unique', 'group', 'reference') and isinstance(reason, str) and bool(reason.strip())
                    and isinstance(refs, list) and all(isinstance(c, str) for c in refs))
        if not reviewed:
            kind, refs, reason = None, [], ''
        native_accepted = {ref: options[ref]['frame'] for ref in native_group
                           if not options[ref]['counter_evidence']}
        accepted = dict(native_accepted)
        unique = native_unique is not None
        if saved_status:
            result['preanalysis_review'] = saved_status
            verified = {candidate.get('preanalysis_rank'): (candidate_ref, candidate)
                        for candidate_ref,candidate in options.items()}
            checked = _review_candidates(plan, identity)
            result['preanalysis_progress'] = []
            for saved in checked:
                found = verified.get(saved.get('rank'))
                origin = dict(original_selection=True) if saved.get('original_selection') else dict(rank=saved['rank'])
                if found is None:
                    result['rejected'].append(dict(frame_id=saved['frame_id'], **origin,
                        reason='共同阶段内未找到同一采集、线程、时间边界和已知判定的候选帧'))
                    continue
                candidate_ref, candidate = found
                result['preanalysis_progress'].append(dict(**origin, frame_id=saved['frame_id'],
                    residual_ms=candidate['residual_ms'] if candidate['progress_measured'] else None))
                if candidate_ref not in native_accepted:
                    reason_text = '、'.join(COUNTER_EVIDENCE_LABELS[key] for key in candidate['counter_evidence'])
                    if not reason_text:
                        reason_text = ('已有唯一核实的对应帧' if native_unique else
                                       '有多个候选符合窗口和提交链条件，无法确认唯一对应' if candidate['unique'] else
                                       '缺少相同绘制链或邻帧证据')
                    result['rejected'].append(dict(ref=candidate_ref, frame_id=saved['frame_id'], **origin,
                        reason=reason_text))
        else:
            for candidate_ref in native_group:
                candidate = options[candidate_ref]
                if candidate_ref not in native_accepted:
                    result['rejected'].append(dict(ref=candidate_ref, frame_id=candidate['frame']['frame_id'],
                        reason='、'.join(COUNTER_EVIDENCE_LABELS[key] for key in candidate['counter_evidence'])))
        counters = proposal.get('counter_evidence')
        if reviewed and isinstance(counters, list):
            result['counter_evidence'] = []
            for claim in counters:
                if not isinstance(claim, dict) or not isinstance(claim.get('ref'), str):
                    continue
                counter_ref, counter = claim['ref'], claim.get('kind')
                candidate = options.get(counter_ref)
                confirmed = candidate is not None and counter in candidate['counter_evidence']
                result['counter_evidence'].append(dict(ref=counter_ref, kind=counter,
                    frame_id=candidate['frame']['frame_id'] if candidate else None, verified=confirmed))
        for candidate_ref in dict.fromkeys(refs):
            candidate = options.get(candidate_ref)
            if saved_status or candidate_ref in native_group or kind == 'reference':
                continue
            if candidate and kind == 'unique' and len(refs) == 1 and candidate['unique'] and not native_accepted:
                unique = True
                accepted[candidate_ref] = candidate['frame']
            elif candidate and kind == 'group' and candidate['group']:
                accepted[candidate_ref] = candidate['frame']
            else:
                result['rejected'].append(dict(ref=candidate_ref,
                    frame_id=candidate['frame']['frame_id'] if candidate else None,
                    reason=('未提供的候选' if candidate is None else
                            '缺少唯一窗口更新和一致提交链' if kind=='unique' else
                            '、'.join(COUNTER_EVIDENCE_LABELS[key] for key in candidate['counter_evidence'])
                            if candidate['counter_evidence'] else
                            '绘制链、动画驱动或邻帧证据不足')))
        retained_previous = not saved_status and not accepted and old_ref is not None and options[old_ref]['unique']
        if retained_previous:
            accepted[old_ref] = options[old_ref]['frame']
            result['rejected'] = [item for item in result['rejected'] if item['ref']!=old_ref]
        # Supplementary samples cannot displace a native-verified group member.
        def candidate_order(item):
            candidate = options[item[0]]
            return candidate.get('preanalysis_rank', float('inf')) if saved_status else abs(candidate['residual_ms'])

        accepted = sorted(native_accepted.items(), key=candidate_order) + sorted(
            ((ref, frame) for ref, frame in accepted.items() if ref not in native_accepted), key=candidate_order
        )[:max(0, 8-len(native_accepted))]
        preference = proposal.get('preference')
        preferred_ref = None
        if saved_status and not unique and isinstance(preference, dict):
            ref, compared = (preference.get(key) for key in ('ref','compared_to'))
            eligible = ([item[0] for item in accepted] or
                        [key for key, candidate in options.items() if candidate.get('shared_points')])
            if (preference.get('evidence')=='before_after_gaps' and ref in eligible and
                    compared in eligible and ref!=compared and len(eligible)>1 and
                    all('gap_distance_ns' in options[key] for key in eligible) and
                    all(options[ref]['gap_distance_ns']<options[key]['gap_distance_ns']
                        for key in eligible if key!=ref)):
                preferred_ref = ref
                result['preferred_candidate'] = dict(
                    frame_id=options[ref]['frame']['frame_id'],
                    status='group_preferred' if accepted else 'reference_preferred',
                    evidence='before_after_gaps',
                    measured_gap_distance_ms=options[ref]['gap_distance_ns']/1e6,
                    contrast_gap_distance_ms=options[compared]['gap_distance_ns']/1e6)
                if accepted:
                    accepted.sort(key=lambda item:item[0]!=preferred_ref)
        for ref, frame in accepted:
            admitted = dict(frame, ref=ref, source_id=opposite)
            if saved_status:
                if options[ref].get('original_selection'):
                    admitted['original_selection'] = True
                else:
                    admitted['preanalysis_rank'] = options[ref]['preanalysis_rank']
            result['admitted'].append(admitted)
        stage_comparison = not result['admitted'] and bool(stage_candidates)
        if stage_comparison:
            result['admitted'] = [dict(item['frame'],source_id=opposite,behavior_differences=item['behavior_differences'])
                                  for item in stage_candidates]
            admitted_ids = {frame['frame_id'] for frame in result['admitted']}
            result['rejected'] = [item for item in result['rejected'] if item.get('frame_id') not in admitted_ids]
            result.pop('preferred_candidate',None)
            preferred_ref = None
        if not result['admitted']:
            result['point_comparisons'] = [dict(ref=candidate_ref, source_id=opposite,
                thread_id=opposite_thread,frame_id=candidate['frame']['frame_id'],
                frame_start_ns=candidate['frame']['start_ns'], frame_end_ns=candidate['frame']['end_ns'],
                points=candidate['shared_points'])
                for candidate_ref,candidate in options.items() if candidate.get('shared_points')]
        result['decision'] = ('retain' if unique or retained_previous else
                              'comparable_group' if len(result['admitted']) > 1 else 'single_control') if result['admitted'] else (
                                  'reference_only' if reviewed or native_group or saved_status or result['point_comparisons'] else 'unreviewed')
        result['source_points'] = sample['points']
        result['model_reason'] = reason[:1000]
        if stage_comparison:
            result['matching_scope'] = 'same_operation_stage'
            labels = dict.fromkeys(COUNTER_EVIDENCE_LABELS[key] for frame in result['admitted']
                                   for key in frame['behavior_differences'])
            reason = '按同执行、同应用、同操作阶段选取对照帧。'
            if labels:
                reason += '候选中观测到'+'、'.join(labels)+'。'
            result['verification_reason'] = reason
        elif native_unique:
            result['verification_reason'] = '预分析候选中只有该帧通过同序窗口更新及提交链核验。'
        elif saved_status:
            result['verification_reason'] = f'预分析保存 {len(checked)} 帧，内核核验通过 {len(accepted)} 帧。'
        elif retained_previous:
            result['verification_reason'] = '原配对已独立通过同序窗口更新及提交链核验，保留。'
        elif native_group:
            result['verification_reason'] = f'原候选 {len(native_group)} 帧，内核核验保留 {len(native_accepted)} 帧。'
        if side != 'target' or result['decision']=='unreviewed' or not sample.get('role', True):
            continue
        identities = []
        for candidate in result['admitted']:
            key = (opposite, opposite_thread, candidate['start_ns'], candidate['frame_id'])
            candidate_id = by_frame.get(key)
            if candidate_id is None:
                candidate_id = stable_id('operation-control', key)
                plan.rows[candidate_id] = dict(observation_id=candidate_id, side='baseline', source_id=opposite,
                    thread_id=opposite_thread,
                    start_ns=candidate['start_ns'], end_ns=candidate['end_ns'], vsync_id=candidate['frame_id'])
                by_frame[key] = candidate_id
            identities.append(candidate_id)
        plan.reviews[identity] = dict(target_observation_id=identity, decision=result['decision'],
            candidate_observation_id=(identities[0] if result['decision'] == 'retain' else
                                      old if old and result['decision']=='reference_only' and old_profile else ''),
            candidate_observation_ids=identities, reason=result.get('verification_reason', result['model_reason']),
            review_origin=REVIEW_POLICY)
        if preferred_ref is not None:
            plan.reviews[identity]['preferred_candidate'] = result['preferred_candidate']
    for identity, row in plan.rows.items():
        if identity in processed or row.get('metric_kind')!='jank':
            continue
        sid = row['source_id']
        old = plan.candidates.get(identity)
        rows.append(dict(execution_id=plan.sources[sid]['test_case_execution_id'], side=row['side'],
            frame_id=plan.frame(identity)['vsync_id'], observation_id=identity,
            previous_frame_id=plan.frame(old)['vsync_id'] if old else None,
            admitted=[], rejected=[], decision='unreviewed', model_reason='缺少可核对的应用线程帧目录。',
            **({'preanalysis_candidates':row['preanalysis_candidates']} if 'preanalysis_candidates' in row else {})))
    reported = {row['observation_id'] for row in rows}
    reference_frames = getattr(plan, 'reference_frames', {})
    for identity, frame in reference_frames.items():
        if identity not in reported:
            execution = plan.sources.get(frame['source_id'], {}).get('test_case_execution_id')
            receipt = dict(execution_id=execution, side='target',
                frame_id=(frame.get('frame_metrics') or {}).get('vsync_id',frame.get('vsync_id')),
                observation_id=identity, admitted=[], rejected=[], decision='unreviewed',
                model_reason='目标帧不在已核实的共同阶段内。' if execution else '缺少可核对的执行标识。')
            if 'preanalysis_candidates' in frame:
                receipt['preanalysis_candidates'] = frame['preanalysis_candidates']
            rows.append(receipt)
    stages = defaultdict(list)
    for stage in getattr(plan, 'admitted_stages', ()) or ():
        for source in stage['windows']:
            stages[str(stage['execution_id']),source].append(stage)
    saved = getattr(plan,'saved_operation_references',{})
    for receipt in rows:
        if receipt['side']!='target':
            continue
        identity, execution = receipt['observation_id'], receipt['execution_id']
        focal = reference_frames.get(identity) or plan.rows[identity]
        source = focal['source_id']
        covered = [stage for stage in stages[str(execution),source]
                   if stage['windows'][source][0] <= focal['start_ns'] < focal['end_ns'] <= stage['windows'][source][1]]
        scope, controls, audit = resolve_operation_reference(plan,identity,focal,
            covered[0] if len(covered)==1 else None,execution)
        receipt['saved_operation_references'] = saved.get(identity, [])
        receipt['operation_references'] = [{key:frame[key] for key in (
            'source_id','thread_id','frame_id','start_ns','end_ns','state')} for frame in controls]
        receipt['operation_reference_windows'] = (
            {source:list(bounds) for source,bounds in scope['windows'].items()}
            if scope is not None and not controls else {})
        receipt['operation_reference_review'] = audit
    atomic_json(plan.directory/'operation-frame-candidate-review.json', dict(policy=REVIEW_POLICY,
        input_sha256=plan.input_sha256, rows=rows), ensure_ascii=False)
    return rows


def verified_candidate_signature(rows):
    """Compare the inputs to downstream measurements, excluding model wording."""
    return {row['observation_id']: (
        row['decision'], row.get('focal_thread_id'), row.get('focal_start_ns'), row.get('focal_end_ns'), frozenset(
        (frame['frame_id'], frame['start_ns'], frame['end_ns'], frame.get('state'))
        for frame in row['admitted']), frozenset(
        (control['source_id'], control['thread_id'], control['frame_id'], control['frame_start_ns'],
         point['point'], point['focal']['start_ns'], point['focal']['end_ns'],
         point['control']['start_ns'], point['control']['end_ns'])
        for control in row.get('point_comparisons', ()) for point in control['points']))
        for row in rows if row['admitted'] or row.get('point_comparisons')}
