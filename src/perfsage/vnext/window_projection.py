"""Pure window result and evidence projection, independent of query and root rules."""
from typing import Any, Dict, List

from ..analysis.results import _hypothesis_title, _display_hypothesis
from .window_pipeline import (WindowSelection, RankedCandidates, WindowExperience,
                              WindowRequest, IntervalEvidence, AnalyzedCandidates, IntervalChartPlan,
                              overlap_ns as _overlap)


def project_frame_detail(frame, fact, hypothesis, observation, mark_chart):
    original=hypothesis
    hypothesis=_display_hypothesis(dict(hypotheses=[hypothesis]))
    label=_hypothesis_title(hypothesis)
    observed_unresolved=(label=='D状态增加' or
                         label.endswith('阻塞线程根因待确认'))
    title = label if hypothesis.get('status') == 'supported' or observed_unresolved else '原因待确认'
    chart = mark_chart(observation, hypothesis)
    impact_ns = int(hypothesis.get('candidate_impact_ns') or 0)
    if hypothesis.get('mechanism') == 'function_load':
        impact_ns = max(impact_ns, int((hypothesis.get('function_detail') or {}).get(
            'exclusive_running_ns') or 0))
    if hypothesis.get('mechanism') == 'cpu_supply':
        impact_ns = max(impact_ns, int((hypothesis.get('supply_counterfactual') or {}).get(
            'impact_duration_ns') or 0))
    if hypothesis.get('mechanism') == 'io_blocking':
        from ..analysis.results import wait_impact_ns
        impact_ns=max(impact_ns,wait_impact_ns(hypothesis))
    return dict(frame=frame, conclusion=title,
                **({'original_hypothesis':original} if hypothesis is not original else {}),
                evidence_status=hypothesis.get('status', 'insufficient'),
                mechanism=hypothesis.get('mechanism'),
                hypothesis=hypothesis, result=fact,
                impact_ms=round(impact_ns / 1e6, 3),
                states_ms={key: round(value / 1e6, 3)
                           for key, value in (fact.get('states_ns') or {}).items()},
                function=hypothesis.get('function'),
                reason=hypothesis.get('reason'), trace_evidence=(
                    dict(title='Trace缩略图', target=chart)
                    if chart else None))


def merge_thread_evidence(main_detail, primary, details, post_wait, post_wait_pattern, swap_pattern):
    chart = (primary.get('trace_evidence') or {}).get('target')
    main_chart = (main_detail.get('trace_evidence') or {}).get('target')
    if chart and main_chart and primary is not main_detail:
        chart['tracks'] = [track for track in main_chart.get('tracks') or []
                           if track.get('thread_key') == str(main_detail['frame']['thread_id'])]+[
            track for track in chart.get('tracks') or []
            if track.get('thread_key') != str(main_detail['frame']['thread_id'])]
        chart['main_thread_key'] = str(main_detail['frame']['thread_id'])
    elif chart:
        render_detail = next((item for item in details
                              if item['frame'].get('role') == 'render_thread'), None)
        render_chart = (render_detail.get('trace_evidence') or {}
                        ).get('target') if render_detail else None
        if render_chart:
            existing = {(track.get('thread_key'), track.get('kind'))
                        for track in chart.get('tracks') or []}
            chart['tracks'].extend(track for track in render_chart.get('tracks') or []
                                   if track.get('thread_key') == str(render_detail['frame']['thread_id'])
                                   and (track.get('thread_key'), track.get('kind')) not in existing)
    if chart and post_wait:
        for track in chart.get('tracks') or []:
            if track.get('kind') != 'slice':
                continue
            for event in track.get('events') or []:
                if (post_wait_pattern.search(event['name']) and
                        track['thread_key'] == str(main_detail['frame']['thread_id'])):
                    chart.setdefault('evidence_events', []).append(dict(
                        id=event['id'], label='主线程 postAndWait', rank=1))
                elif (swap_pattern.search(event['name']) and
                      track['thread_key'] != str(main_detail['frame']['thread_id'])):
                    chart.setdefault('evidence_events', []).append(dict(
                        id=event['id'], label='RenderThread Buffer 提交', rank=1))


def project_ranked_thread_evidence(ranked, post_wait_pattern, swap_pattern):
    """Combine charts after ranking; the ranking stage only selects candidates."""
    if not ranked.thread_interaction:
        return
    primary = ranked.details[0]
    main_detail = next(detail for detail in ranked.details
                       if detail['frame']['thread_id'] == ranked.thread_interaction['main_thread_id'])
    merge_thread_evidence(main_detail, primary, ranked.details,
                          primary['post_and_wait_observed'], post_wait_pattern, swap_pattern)


def project_window_result(selection: WindowSelection, ranked: RankedCandidates, experience_info: WindowExperience, request: WindowRequest, interval: IntervalEvidence, findings: List[Dict[str, Any]], present_signal_capability: bool, analyzed: AnalyzedCandidates):
    candidates = selection.candidates
    details = [detail for detail in ranked.details
               if detail['frame'].get('role') != 'presentation_service']
    service_details = [detail for detail in ranked.details
                       if detail['frame'].get('role') == 'presentation_service']
    draw_sequence = experience_info.draw_sequence
    end_ns = request.end_ns
    experience = experience_info.experience
    explanation_diagnostics = interval.explanation_diagnostics
    explanations = interval.explanations
    fence_markers = selection.fence_markers
    frame_decision = selection.frame_decision
    frame_ids = ranked.frame_ids
    frames = selection.frames
    gap_analysis = interval.gap_analysis
    in_window_count = interval.in_window_count
    interval_trace_evidence = interval.interval_trace_evidence
    interval_work = interval.interval_work
    kind = request.kind
    lookback_ns = selection.lookback_ns
    preceding_count = interval.preceding_count
    present_signals = selection.present_signals
    start_ns = request.start_ns
    submission_sequence = selection.submission_sequence
    swaps = selection.swaps
    thread_interaction = ranked.thread_interaction
    truncated = selection.truncated
    unresolved_diagnostics = analyzed.unresolved_diagnostics
    window = request.window
    observations = []
    if kind == 'fence-gap':
        gap = frame_decision.get('present_fence_gap')
        if gap:
            observations.append(dict(title='PresentFence间隔',
                                     status=frame_decision.get('presentation_status', 'candidate'),
                                     evidence='%.2f ms；应用关联：%s' % (
                                         gap['duration_ns']/1e6,
                                         frame_decision.get('association_status', 'unverified'))))
        if fence_markers:
            wait_ns = sum(_overlap(marker['start_ns'], marker['end_ns'], start_ns, end_ns)
                          for marker in fence_markers)
            observations.append(dict(title='PresentFence等待', status='observed',
                                     evidence='%d 个等待片段，区间内累计 %.2f ms' % (
                                         len(fence_markers), wait_ns/1_000_000)))
        if in_window_count == 0:
            observations.append(dict(title='应用未绘帧（待核实）', status='candidate',
                                     evidence='区间内无 doFrame；前序候选 %d 帧，尚无应用线程身份对应关系' % preceding_count))
        if frame_decision['kind'] == 'long_frame':
            selected = frame_decision['representative']
            duration = frame_decision['interval']['interval_ns']/1e6
            interval_basis = frame_decision.get('basis') == 'frame_interval'
            conclusion = (details[0]['conclusion'] if details and
                          (details[0]['evidence_status'] == 'supported' or
                           details[0]['conclusion']=='D状态增加' or
                           details[0]['conclusion'].endswith('阻塞线程根因待确认')) else
                          '帧间隔原因待确认' if interval_basis else '长帧原因待确认')
            if frame_decision.get('basis')=='delivery_cycles':
                delivery=frame_decision['delivery_cycles'];cycle=delivery['frames'][delivery['selected_frame']]
                observations.append(dict(title='鸿蒙VSync交付周期',status='observed',
                    evidence='链路就绪前错过 %d 个已观测鸿蒙VSync；依据：%s。' %
                    (cycle['missed_cycles'],'信号时间戳' if cycle['clock_source']=='rs_signal_timestamp' else '接收回调时刻（信号时间戳缺失）')))
            else:observations.append(dict(title='绘帧间隔' if interval_basis else '绘帧耗时',
                                     status='observed',
                                     evidence='%.2f ms；阈值 %.2f ms；%s' % (duration,
                                                                         frame_decision['threshold_ns']/1e6,
                                                                         '区间内' if selected.get('relation') == 'overlap' else '紧邻区间前')))
            if frame_decision['kind'] == 'fence_frame':
                gap = frame_decision['present_fence_gap']
                observations.append(dict(title='PresentFence长间隔关联帧', status='candidate',
                                         evidence='Fence 间隔 %.2f ms；候选应用帧 %s，耗时 %.2f ms；默认关联应用帧后的下一个PresentFence' % (
                                             gap['duration_ns']/1e6, selected.get('do_frame_vsync_id') or
                                             selected.get('frame_id') or selected['start_ns'], duration)))
                if not findings:
                    conclusion = (experience['conclusion'] if experience.get('code') == 'click_first_frame'
                                  else 'Fence关联帧原因待确认')
        elif frame_decision['kind'] in ('short_frames', 'fence_frame'):
            if frame_decision.get('present_fence_gap'):
                observations.append(dict(title='PresentFence长间隔关联帧', status='candidate',
                                         evidence='Fence 间隔 %.2f ms；短帧按帧序列核对绘制和送显' % (
                                             frame_decision['present_fence_gap']['duration_ns']/1e6)))
            if frame_decision.get('basis') == 'frame_interval':
                observations.append(dict(title='绘帧间隔', status='observed',
                                         evidence='%.2f ms；阈值 %.2f ms；应用帧自身均未超过两帧耗时，按帧序列核对绘制和送显' % (
                                             frame_decision['interval']['interval_ns']/1e6,
                                             frame_decision['threshold_ns']/1e6)))
            count = len(swaps['markers'])
            unique_render = swaps.get('attribution') == 'same_process'
            if draw_sequence:
                conclusion = '应用未绘制'
                observations.append(dict(title='前序绘帧', status='observed',
                                         evidence='%s 的 doFrame 无绘制节点，且无对应 RenderThread drawFrame；%s 首次观察到绘制' % (
                                             '、'.join(draw_sequence['frame_ids']),
                                             draw_sequence['first_drawn_frame_id'])))
            elif submission_sequence:
                conclusion = '前序帧未送显'
                observations.append(dict(title='前序帧送显', status='observed',
                                         evidence='前序帧 %s 未见对应 swapBuffers；末帧 %s 已观察到对应的同进程 RenderThread swapBuffers' % (
                                             '、'.join(submission_sequence['frame_ids']),
                                             submission_sequence.get('last_submitted_frame_id',submission_sequence['first_submitted_frame_id']))))
            elif frame_decision.get('submission_classification')=='application_not_submitted':
                conclusion = '应用未送显'
            elif count:
                # Buffer submission is evidence, not a fence-gap cause.
                conclusion = '应用已提交Buffer，送显状态待确认'
            elif swaps.get('association') == 'frame_vsync_id' and \
                    not swaps.get('frame_id_link_available') and swaps.get('window_markers'):
                conclusion = '候选帧提交状态待确认（RenderThread缺少帧号）'
            elif any(item.get('status')=='render_identity_ambiguous'
                     for item in swaps.get('frame_submissions') or []):
                conclusion = '应用帧渲染归属待确认，提交状态待确认'
            elif unique_render:
                conclusion = '应用未送显'
            elif swaps.get('status')=='no_matching_render_thread' and all(
                    frame.get('platform')=='android' for frame in selection.ownership_frames):
                conclusion = '应用未送显'
            else:
                conclusion = '多帧已绘制，提交状态待确认'
            if findings:
                conclusion=findings[0]['conclusion']
            observations.append(dict(title='RenderThread swapBuffers',
                                     status='observed' if count else 'candidate',
                                     evidence='%d 次；%s' % (count,
                                                           '同进程 RenderThread' if unique_render else
                                                           '多线程归属不明' if swaps['thread_ids'] else '未识别 RenderThread')))
            if swaps.get('association') == 'frame_vsync_id':
                observations.append(dict(title='按帧号核对Buffer提交', status='observed',
                                         evidence='；'.join('%s：%d 次（%s）' % (
                                             item['frame_id'], item['submission_count'], item['status'])
                                             for item in swaps.get('frame_submissions') or [])))
        else:
            conclusion = '未找到应用帧'
        if present_signal_capability and not present_signals:
            observations.append(dict(title='区间无 PresentFence 信号', status='candidate',
                                     evidence='仅能说明此 Trace 区间无信号，不能代替应用 buffer 关联'))
    else:
        conclusion = (('候选耗时来源：' + findings[0]['conclusion'] + '；应用线程归属未确认') if findings else
                      '区间内尚未确认导致启动耗时的具体线程或函数')
    if kind == 'fence-gap' and experience.get('code') == 'click_first_frame' and not findings and \
            conclusion in ('原因未明确', '原因待确认', '长帧原因待确认',
                           '帧间隔原因待确认', 'Fence关联帧原因待确认'):
        conclusion = experience['conclusion']
    no_application_frame=(kind=='fence-gap' and frame_decision['kind'] not in
                          ('long_frame','short_frames','fence_frame'))
    if interval_work and not no_application_frame:
        conclusion = interval_work[0]['root_cause']
        findings = [dict(conclusion=conclusion, affected_frames=0,
                         impact_ms=interval_work[0]['impact_duration_ms'])]
    if no_application_frame:
        conclusion='未找到应用帧'
        findings=[]
    if frame_decision and 'reverse_chains' in frame_decision:
        chains=frame_decision['reverse_chains']
        diagnostic_conclusions=[item['conclusion'] for item in frame_decision['chain_diagnostics'] if item.get('conclusion')]
        conclusion=findings[0]['conclusion'] if findings else ('链路根因待确认' if chains else
            diagnostic_conclusions[0] if diagnostic_conclusions else '未找到可关联的合成帧')
        observations=[dict(title='合成帧倒序关联',status='observed' if chains else 'candidate',
            evidence='%d 个 CompThread_ 合成帧已关联应用；%d 个链路未完整关联'%(len(chains),len(frame_decision['chain_diagnostics'])))]
        observations.extend(dict(title='应用绘制与送显核对',status='candidate',evidence=value) for value in diagnostic_conclusions)
        observations.append(dict(title='Fence 异常间隔',
            status='observed' if frame_decision.get('anomalous_gap_count') else 'insufficient',
            evidence='%d 个间隔超过两帧阈值 %.2f ms，异常间隔并集 %.2f ms；等待结束为返回时刻上界，非硬件完成时刻。' % (
                frame_decision.get('anomalous_gap_count',0),frame_decision['threshold_ns']/1e6,
                frame_decision.get('gap_duration_ns',0)/1e6)))
    if frame_decision and frame_decision.get('frame_search_status')=='found':
        observations.append(dict(title='窗口找帧',status='observed',evidence=(
            '已找到应用分析帧' if frame_decision.get('frame_search_source')=='application_frames' else
            '已找到分析帧（原有帧查找）' if frame_decision.get('frame_search_source')=='application_marker_fallback'
            else '已找到分析帧（合成链路查找）')))
    projected = dict(window=window, status='analyzed', conclusion=conclusion,
                frame_count=in_window_count if kind == 'fence-gap' else len(frames),
                preceding_frame_count=preceding_count,
                lookback_ms=lookback_ns/1_000_000 if kind == 'fence-gap' else 0,
                frames_truncated=truncated,
                candidate_thread_count=len({item['thread_id'] for item in candidates}),
                application_attribution=('same_process' if swaps and
                                         swaps.get('attribution') == 'same_process' else 'unverified'),
                details=details, findings=findings, unresolved_diagnostics=unresolved_diagnostics,
                frame_decision=frame_decision, renderthread_submission=swaps,
                submission_sequence=submission_sequence,
                draw_sequence=draw_sequence,
                multi_frame_analysis=(dict(conclusion=conclusion,
                                           evidence_kind=('frame_vsync_buffer_submission' if
                                                          swaps.get('association') == 'frame_vsync_id' else
                                                          'same_process_buffer_submission'))
                                      if kind == 'fence-gap' and frame_decision['kind'] == 'short_frames'
                                      and swaps.get('attribution') == 'same_process'
                                      and swaps.get('markers') and not draw_sequence
                                      and not submission_sequence else None),
                thread_interaction=thread_interaction,
                frame_ids=frame_ids,
                submission_gap_analysis=gap_analysis,
                interval_trace_evidence=interval_trace_evidence,
                interval_work=interval_work,
                explanations=explanations, explanation_diagnostics=explanation_diagnostics,
                observations=observations, present_signal_count=len(present_signals),
                experience_impact=experience,
                present_signal_capability=bool(present_signal_capability),
                fence_markers=fence_markers)
    if frame_decision and 'reverse_chains' in frame_decision:
        projected['frame_count']=len(frame_decision.get('composition_inventory') or [])
        projected['explanation_coverage']=frame_decision.get('explanation_coverage')
        if frame_decision['selection_mode']=='multi_frame':
            projected['multi_frame_analysis']=dict(conclusion=conclusion,evidence_kind='fence_gap_frame_sequence',
                frame_ids=frame_ids,frame_count=projected['frame_count'],explanation_coverage=frame_decision.get('explanation_coverage'))
    if service_details:
        projected['presentation_service_details'] = service_details
    if selection.application_selection is not None:
        projected['application_selection']=selection.application_selection
        if selection.application_selection['status']=='unresolved':
            projected['conclusion']='目标应用待确认'
            projected['findings']=[]
    if frame_decision and 'associated_chains' in frame_decision:
        from .legacy_report_adapter import _hypothesis_detail
        related=analyzed.related_details
        projected['related_thread_analysis']=related
        for item in related:
            if item['evidence_status']!='supported':continue
            scope=item['frame']
            projected['explanations'].append(dict(root_cause=item['conclusion'],
                root_cause_id='associated_thread:%s:%s:%s'%(scope['role'],scope['thread_id'],scope['start_ns']),
                source='associated_thread',supplementary=True,thread_id=scope['thread_id'],
                start_ns=scope['start_ns'],end_ns=scope['end_ns'],
                evidence=_hypothesis_detail(item['hypothesis'])))
    return projected


def project_interval_chart(plan: IntervalChartPlan, tracks, truncated, long_fences, highlights):
    """Project queried tracks and supplied fence gaps without collecting evidence."""
    beginning, start_ns, end_ns = plan.beginning, plan.start_ns, plan.end_ns
    main_tid, tids = plan.main_tid, plan.tids
    boundary = (start_ns-beginning)/1e6
    duration = (end_ns-beginning)/1e6
    evidence_events = []
    for tid, pattern, label in highlights:
        if tid is None:
            continue
        found = 0
        for track in tracks:
            if track['thread_key'] != str(tid) or track['kind'] != 'slice':
                continue
            for event in track['events']:
                if not pattern.search(event['name']):
                    continue
                if event['end_ms'] <= boundary and label != 'PresentFence 等待':
                    continue
                event_label = label
                if label == 'PresentFence 等待':
                    key = (event['name'], round(event['start_ms']*1e6), round(event['end_ms']*1e6))
                    gap_ns = long_fences.get(key)
                    if gap_ns is None:
                        continue
                    event_label = 'PresentFence 间隔超过2帧（%.2f ms）' % (gap_ns/1e6)
                evidence_events.append(dict(id=event['id'], label=event_label))
                found += 1
    return dict(source_kind='fence_window_cohort', title='区间及前序关键线程时序',
                start_ns=beginning, end_ns=end_ns,
                duration_ms=duration, main_thread_key=str(main_tid or tids[0]), tracks=tracks,
                focus=dict(start_ms=boundary, end_ms=duration),
                selection_events=evidence_events, evidence_events=[],
                interval_regions=[dict(label='前序区间', start_ms=0, end_ms=boundary),
                                  dict(label='观测区间', start_ms=boundary, end_ms=duration)],
                truncated=truncated)
