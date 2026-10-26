"""Present one observed fence window as one established frame-report item."""
from pathlib import Path
from collections import Counter

from perfsage.reporting import ReportRenderer
from .legacy_report_adapter import adapt
from .experience_impact import normalize_experience


def _interval_label(window):
    def number(value):
        return ('%.6f' % float(value)).rstrip('0').rstrip('.')
    return '%s～%s ms' % (number(window['start_ms']),number(window['end_ms']))


def _selected_frame_detail(details, frame, reverse_chain):
    """Locate saved evidence for the selected frame, without choosing a cause."""
    if not frame:return None
    for item in details:
        saved_frame=item.get('frame')
        if saved_frame is None and item.get('thread_id')==frame.get('thread_id'):
            parent=((item.get('scope_identity') or {}).get('observation') or {}).get('pipeline_parent_frame')
            if parent and all(parent.get(key)==frame.get(key) for key in ('thread_id','start_ns','end_ns')):
                return item
        if saved_frame is not None:
            # Keep the established stage-envelope compatibility path.
            if (saved_frame is frame or
                (reverse_chain and saved_frame.get('role')=='application') or
                (saved_frame.get('thread_id')==frame.get('thread_id') and
                 saved_frame.get('start_ns')==frame.get('start_ns'))):
                return item
        elif all(frame.get(key) is not None and item.get(key)==frame[key]
                 for key in ('thread_id','start_ns','end_ns')):
            # Native findings carry the selected half-open scope directly.
            return item
    return None


def _window_finding(row):
    window=row['window'];number=window['row']
    decision=row.get('frame_decision') or {}
    experience=normalize_experience(row.get('experience_impact') or {})
    coverage=row.get('explanation_coverage') or decision.get('explanation_coverage') or {}
    gap_supported=('reverse_chains' not in decision or
                   (coverage.get('ratio') is not None and coverage.get('explained_ns',0)>0))
    reverse_chain=bool(decision.get('reverse_chains'))
    long_frame=decision.get('kind')=='long_frame'
    details=row.get('details') or []
    detail=(next((item for item in details if item.get('evidence_status')=='supported' and
                 ('reverse_chains' not in decision or item.get('impact_ms',0)>0)),
                 next(iter(details),None)) if long_frame else None)
    selected_frame=decision.get('representative') if long_frame else None
    selected_detail=_selected_frame_detail(details,selected_frame,reverse_chain)
    native_primary=(selected_detail or {}).get('primary_conclusion') or {}
    frame_explanations=list((selected_detail or {}).get('native_frame_explanations') or [])
    if decision.get('kind')=='long_frame':
        # Keep the common frame kernel's saved participant verdict ahead of
        # descriptive mechanism annotations when the main verdict is unknown.
        frame_explanations.sort(key=lambda cause:cause.get('source')!='native_participant_verdict')
    # Ordinary short-frame windows cannot inherit single-frame causes from
    # older gap investigations or external fallback results.
    fallback=(row.get('fallback') or {}) if decision.get('kind') not in ('short_frames','fence_frame') else {}
    representative=selected_frame
    identity_frame=selected_frame or decision.get('representative') or {}
    if row.get('status') in ('failed','cancelled'):
        status='unchecked'
        hypothesis=dict(source='window_execution',mechanism='window_investigation',status=status,
            summary='区间分析失败' if row['status']=='failed' else '区间分析已取消',
            reason='未取得有效帧和线程数据，不能把缺失计为0或判定应用未绘制。'+
                ('错误类型：'+row['error_type'] if row.get('error_type') else ''))
    elif row.get('status')=='outside_trace':
        status='unchecked'
        bounds=row.get('trace_bounds_ms')
        reason='给定区间未与 Trace 时间范围重叠，未执行长帧取证；开始和结束时间须填写 Trace 内毫秒。'
        if bounds:
            reason+='Trace 范围：%s～%s ms。' % tuple(bounds)
        hypothesis=dict(source='window_execution',mechanism='window_investigation',status=status,
            summary='时间区间不在 Trace 内',reason=reason)
    elif row.get('native_window_conclusion'):
        hypothesis=dict(row['native_window_conclusion'])
        status=hypothesis['status']
    elif 'reverse_chains' in decision and not reverse_chain:
        status='insufficient'
        hypothesis=dict(source='window_observation',mechanism='window_presentation',status=status,
            summary=row.get('conclusion') or '未找到可关联的合成帧',
            reason='CompThread_、同 vsync 的 RS 链或应用关联证据缺失；不能判定为无丢帧。')
    elif native_primary.get('status') and 'reverse_chains' not in decision:
        # The kernel has already decided this selected long frame.  Project its
        # first conclusion unchanged; this is not evidence for a Fence gap.
        hypothesis=dict(native_primary)
        status=hypothesis['status']
    elif detail and gap_supported and detail.get('evidence_status')=='supported' and ('reverse_chains' not in decision or detail.get('impact_ms',0)>0):
        hypothesis=(dict(detail['hypothesis'],candidate_impact_ns=int(round(detail['impact_ms']*1e6)))
                    if 'reverse_chains' in decision else detail['hypothesis']);status='supported'
    elif row.get('conclusion')=='未找到应用帧':
        status='insufficient'
        hypothesis=dict(source='window_observation',mechanism='window_presentation',
            status=status,summary='未找到应用帧',
            reason='在观测区间及前序搜索范围内未找到可关联的应用帧')
    elif row.get('interval_work') and 'reverse_chains' not in decision:
        work=row['interval_work'][0];status='supported'
        hypothesis=dict(source='window_observation',mechanism='window_investigation',status=status,
            summary=work['root_cause'],reason=work['evidence'],
            candidate_impact_ns=int(work['impact_duration_ms']*1e6))
    elif fallback:
        status=fallback['evidence_status']
        hypothesis=dict(source=fallback['source'],mechanism='window_investigation',
            status=status,summary=fallback['conclusion'],reason=fallback.get('reason'),
            candidate_impact_ns=int((fallback.get('impact_ms') or 0)*1e6))
    elif experience.get('code')=='click_first_frame':
        status='insufficient'
        hypothesis=dict(source='window_observation',mechanism='window_presentation',
            status=status,summary=experience['conclusion'],reason=experience.get('evidence'))
    elif detail and gap_supported and (detail.get('conclusion')=='D状态增加' or
                    detail.get('conclusion','').endswith('阻塞线程根因待确认')):
        hypothesis=detail['hypothesis'];status=detail['evidence_status']
    elif long_frame:
        status='insufficient'
        reasons=[item.get('reason') or (item.get('hypothesis') or {}).get('reason')
                 for item in details]
        reasons.extend(item.get('reason') for item in row.get('unresolved_diagnostics') or [])
        reasons=list(dict.fromkeys(reason for reason in reasons if reason))
        reason='；'.join(reasons) or ('长帧分析未返回具体未确认原因' if details else '未提取到长帧线程分析事实')
        hypothesis=dict(source='window_observation',mechanism='window_investigation',
            status=status,summary='长帧原因待确认',reason=reason)
    else:
        submission=row.get('renderthread_submission') or {}
        draw_sequence=row.get('draw_sequence') or {}
        sequence=row.get('submission_sequence') or {}
        evidence=('候选绘帧 %d 帧；RenderThread swapBuffers %d 次；%s' % (
            row.get('frame_count',0),len(submission.get('markers') or []),
            '应用同进程 RenderThread' if submission.get('attribution')=='same_process'
            else '线程归属未确认'))
        markers=submission.get('markers') or []
        if markers:
            evidence+='；'+', '.join('%s（TID %s，%.3f ms）' % (
                marker['name'],marker['thread_id'],marker['start_ns']/1e6)
                for marker in markers[:5])
        no_swap=decision.get('submission_classification')=='application_not_submitted' or (submission.get('attribution')=='same_process' and
                 bool(submission.get('thread_ids')) and not markers and not (
                     submission.get('association')=='frame_vsync_id' and
                     not submission.get('frame_id_link_available') and submission.get('window_markers')))
        deterministic=bool(draw_sequence.get('count') or sequence.get('count') or no_swap)
        status='supported' if deterministic else 'insufficient'
        hypothesis=dict(source='window_observation',mechanism='window_presentation',
            status=status,summary=('应用未绘制' if draw_sequence.get('count') else
                                   '前序帧未送显' if sequence.get('count')
                                   else '应用未送显' if no_swap else
                                   '候选帧提交状态待确认（RenderThread缺少帧号）' if (
                                       submission.get('association')=='frame_vsync_id' and
                                       not submission.get('frame_id_link_available')) else
                                   '原因未明确'),
            reason=evidence)
    interval=((decision.get('analysis_interval') if decision.get('gap_scope') or reverse_chain else
               decision.get('interval')) or {}) if long_frame else {}
    start=(int(interval['start_ns']) if interval else
           int(representative['start_ns']) if representative else
           int(round(window['start_ms']*1e6)))
    end=(int(interval['end_ns']) if interval else
         int(representative['end_ns']) if representative else
         int(round(window['end_ms']*1e6)))
    if 'reverse_chains' in decision:
        start=int(round(window['start_ms']*1e6));end=int(round(window['end_ms']*1e6))
    if end<=start:end=start+1
    identifier='window-%s' % number
    if row.get('_chain_index') is not None:identifier+='-chain-%s'%row['_chain_index']
    raw=row.get('raw_trace_window') or {}
    saved_window_primary=row.get('native_window_conclusion') or {}
    # The native packet already distinguishes the whole-window progress
    # observation from individual frame causes. Preserve that explicit role;
    # do not infer a new submission/presentation verdict from report fields.
    window_primary=(saved_window_primary==hypothesis and
        saved_window_primary.get('mechanism')=='window_presentation' and
        saved_window_primary.get('status')=='supported' and
        saved_window_primary.get('causal_claim') is False)
    return dict(observation_id=identifier,source_id=str(raw.get('source_id') or window.get('local_trace') or ''),
        trace_id=Path(window.get('local_trace') or 'trace').stem,side='target',
        thread_id=(int(selected_frame['thread_id']) if selected_frame else
                   int(representative['thread_id']) if representative else 0),
        metric_id=identifier,metric_kind='jank',count=1,
        scope=dict(application=window['application_name'],
                   test_case=window.get('test_case_name') or '',
                   operation=window.get('operation_name') or '',
                   platform=identity_frame.get('platform') or decision.get('frame_platform'),
                   do_frame_vsync_id=identity_frame.get('do_frame_vsync_id',identity_frame.get('frame_identity')),
                   observation_start_ms=window['start_ms'],observation_end_ms=window['end_ms']),
        start_ns=start,end_ns=end,top_function=(representative['name'] if representative else
            '观测区间 '+_interval_label(window)),
        # Scheduler values in the frame card belong to the selected main-frame
        # interval only.  A RenderThread hypothesis can be the cause without
        # replacing that frame's scheduler evidence.  Short-frame cohorts have
        # no selected long frame and therefore no per-frame scheduler card.
        result=((selected_detail or {}).get('result') or {}),
        native_frame_work_facts=(selected_detail or {}).get('native_frame_work_facts') or {},
        hypotheses=[hypothesis]+[item for item in (selected_detail or {}).get('hypotheses') or []
                                 if item!=native_primary and item!=hypothesis],
        native_frame_explanation_evidence=(selected_detail or {}).get('native_frame_explanation_evidence') or [],
        comparison=dict(status='single_dataset'),
        content_paths=decision.get('content_paths') or [],
        content_path_validation=decision.get('content_path_validation') or {},
        # Whole-window progress summaries may include independent producers.
        # They remain saved observations, outside a selected long frame's list.
        content_submission_summaries=[] if long_frame else decision.get('content_submission_summaries') or [],
        presentation_validation=((selected_detail or {}).get('presentation_validation') or
                                 ((selected_detail or {}).get('result') or {}).get('presentation_validation') or {}),
        evidence_refs=[window.get('trace_url') or window.get('local_trace'),
                       window.get('local_trace')],
        analysis_depth='deep' if long_frame and selected_detail else 'window',
        window_evidence=dict(status=row['status'],frame_count=(None if row['status'] in ('failed','cancelled','outside_trace')
                                                            else row.get('frame_count',0)),
            frame_search_status=decision.get('frame_search_status'),frame_search_source=decision.get('frame_search_source'),
            matching_method=decision.get('matching_method'),time_fallback_used=decision.get('time_fallback_used'),
            matching_note=decision.get('matching_note'),fallback_reason=decision.get('fallback_reason'),
            frame_location_source=decision.get('frame_location_source'),associated_chains=decision.get('associated_chains'),
            explanation_coverage=row.get('explanation_coverage'),selection_mode=decision.get('selection_mode'),
            pre_frame_scope=decision.get('pre_frame_scope'),pre_frame_scopes=decision.get('pre_frame_scopes') or [],
            composition_inventory=decision.get('composition_inventory'),
            interval_label=_interval_label(window),frame_ids=row.get('frame_ids') or list(dict.fromkeys(
                f.get('frame_identity',f.get('do_frame_vsync_id')) for f in decision.get('candidate_frames') or []
                if f.get('frame_identity',f.get('do_frame_vsync_id')) is not None)),
            interval_measurement=(decision.get('basis') if decision.get('kind')=='long_frame'
                                  else 'observation_window'),
            present_fence_gap=decision.get('present_fence_gap'),
            pipeline_selection=decision.get('pipeline_selection'),
            pipeline_stages=decision.get('pipeline_stages') or [],
            pipeline_stage_resolution=decision.get('pipeline_stage_resolution'),
            analysis_interval=decision.get('analysis_interval'),
            delivery_cycles=decision.get('delivery_cycles'),
            interval_work=row.get('interval_work') or [],
            explanations=[cause for cause in row.get('explanations') or [] if cause.get('context')!='pre_frame']+frame_explanations+
                _application_frame_conclusions(details,decision,(row.get('interval_trace_evidence') or {}).get('target')),
            conclusion_order=('native_window_conclusion_before_frame_details' if window_primary
                              else 'impact_descending'),
            explanation_diagnostics=row.get('explanation_diagnostics') or [],
            frame_association=decision.get('association',decision.get('basis')),
            reverse_chains=decision.get('reverse_chains'),chain_diagnostics=decision.get('chain_diagnostics'),
            frame_association_status=decision.get('association_status'),
            candidate_frames=decision.get('candidate_frames') or [],
            thread_interaction=row.get('thread_interaction'),
            trace_evidence=row.get('interval_trace_evidence'),
            renderthread_submission=row.get('renderthread_submission'),
            submission_sequence=row.get('submission_sequence'),
            draw_sequence=row.get('draw_sequence'),
            unresolved_diagnostics=row.get('unresolved_diagnostics') or [],
            experience_impact=experience,
            **({'drawing_duration_ms':decision['drawing_duration_ns']/1e6} if decision.get('gap_scope') else {}))),status


def _application_frame_conclusions(details,decision,chart=None):
    """Feed saved frame verdicts to the established, shared conclusion list."""
    # The native decision owns the branch. Older saved short-window packets
    # may contain individual-frame investigations; those are display context,
    # not additional conclusions beside the window submission/draw verdict.
    if decision.get('kind')=='short_frames':
        return []
    from ..analysis.results import _hypothesis_title,wait_evidence_text
    frames=decision.get('candidate_frames') or []
    output=[];selected=[]
    long_frame=decision.get('kind')=='long_frame'
    representative=decision.get('representative') or {}
    if len(frames)>1 and not long_frame:
        selected=[_selected_frame_detail(details,frame,False) for frame in frames]
    for detail in details:
        observation=(detail.get('scope_identity') or {}).get('observation') or {}
        role=(observation.get('pipeline_stage') or {}).get('role')
        if long_frame and any((observation.get('pipeline_parent_frame') or {}).get(key)!=representative.get(key)
                              for key in ('thread_id','start_ns','end_ns')):
            continue
        if (detail.get('analysis_purpose')=='fence_pipeline_stage' or role in ('rs_main','rs_render','composition')):
            if not any(detail is previous for previous in selected):selected.append(detail)
    from .native_preview_projection import bind_raw_cause_refs,raw_preview_index
    preview_index=raw_preview_index(chart) if selected and chart and chart.get('context_kind')=='requested_window_raw_facts' else None
    for detail in selected:
        causes=[]
        if detail:
            primary=detail.get('primary_conclusion') or {}
            if primary:
                causes.append(dict(primary,root_cause=_hypothesis_title(primary),
                    root_cause_id=primary.get('root_cause_id') or primary.get('mechanism'),
                    status=primary.get('status'),evidence=wait_evidence_text(primary),
                    state_hypothesis=primary))
            # These are already produced by the native common frame rules.
            # Preserve names/status; do not turn frame-local evidence
            # into a supported cause of a temporally matched Fence gap.
            causes.extend(dict(cause) for cause in detail.get('native_frame_explanations') or [])
        output.extend(dict(bind_raw_cause_refs(chart,detail,cause,preview_index),
                           evidence_scope='pipeline_stage',fence_causal_claim=False)
                      for cause in causes)
    return output


def _raw_report_windows(windows):
    """One observation window owns one report entry and one conclusion list."""
    from .window_chain_projection import window_chart,causes
    for row in windows:
        decision=row.get('frame_decision') or {}
        pre_frame_explanations=(row.get('pre_frame_analysis') or {}).get('explanations') or []
        if ((row.get('interval_trace_evidence') or {}).get('target') or {}).get('source_kind')=='fence_window_cohort':
            yield dict(row,explanations=causes(row.get('details') or [])+list(pre_frame_explanations)) if 'reverse_chains' in decision else row
            continue
        if decision.get('associated_chains'):
            chains=decision['associated_chains'];views=list(row.get('related_thread_analysis') or [])
            for index,chain in enumerate(chains):
                index=chain['application']['chain_index']
                for item in row.get('details') or []:
                    if item['frame']['thread_id']!=chain['application']['thread_id']:continue
                    view=(item.get('trace_evidence') or {}).get('target') or item['result'].get('frame_trace_window') or {}
                    extent=decision.get('analysis_interval') or item['frame']
                    views.append(dict(item,frame=dict(item['frame'],chain_index=index,
                        start_ns=view.get('start_ns',extent['start_ns']),end_ns=view.get('end_ns',extent['end_ns']))))
                if not row.get('details') and row.get('interval_trace_evidence'):
                    view=row['interval_trace_evidence']['target']
                    views.append(dict(frame=dict(chain['application'],chain_index=index,
                        start_ns=view['start_ns'],end_ns=view['end_ns']),result=dict(frame_trace_window=view),chart_only=True))
            trace_chart=window_chart(chains,views)
            if trace_chart:
                left=row['window']['start_ms']-trace_chart['start_ns']/1e6
                right=row['window']['end_ms']-trace_chart['start_ns']/1e6
                trace_chart['focus']=dict(start_ms=left,end_ms=right)
                trace_chart['interval_regions']=[dict(label='观测区间',start_ms=left,end_ms=right)]
                yield dict(row,interval_trace_evidence=dict(title='应用帧及关联线程',target=trace_chart))
            else:yield row
            continue
        if 'reverse_chains' not in decision:
            # Native application-first windows already carry bounded previews.
            # Combine those display facts without invoking a query or deriving
            # a dependency merely because another thread overlaps the window.
            views=[]
            for detail in row.get('details') or []:
                view=(detail.get('trace_evidence') or {}).get('target') or (detail.get('result') or {}).get('frame_trace_window')
                if not view:continue
                # Native details are finding envelopes, while the explicit
                # oracle stores a nested frame. Both expose observed identity.
                identity=detail.get('frame') or {key:detail[key] for key in
                    ('thread_id','start_ns','end_ns') if key in detail}
                if 'thread_id' not in identity:continue
                frame=dict(identity,chain_index=-1,
                    start_ns=view['start_ns'],end_ns=view['end_ns'])
                views.append(dict(detail,frame=frame))
                # Native frame context may contain the remaining RenderThread
                # submission after UI ownership ended. Display the saved facts
                # as context; never turn that scope into additional ownership.
                from .native_preview_projection import preview_window
                for component in detail.get('aosp_frame_context_components') or []:
                    saved=component.get('finding') or {}
                    context=saved.get('frame_trace_window') or (saved.get('result') or {}).get('frame_trace_window')
                    if not context:continue
                    context=preview_window(context)
                    context=dict(context,tracks=[dict(track,thread_role=component['thread_role'])
                        if str(track['thread_key'])==str(component.get('thread_id')) and component.get('thread_role')
                        else track for track in context['tracks']])
                    views.append(dict(result=dict(frame_trace_window=context),frame=dict(
                        thread_id=component['thread_id'],start_ns=context['start_ns'],
                        end_ns=context['end_ns'],chain_index=-1)))
            trace_chart=window_chart([],views) if views else None
            if trace_chart:
                application=decision.get('representative') or next(iter(decision.get('candidate_frames') or []),None)
                trace_chart.update(source_kind='fence_window_cohort',title='应用帧及关联线程',
                    main_thread_key=str(application['thread_id']) if application else '')
                left=row['window']['start_ms']-trace_chart['start_ns']/1e6
                right=row['window']['end_ms']-trace_chart['start_ns']/1e6
                trace_chart['focus']=dict(start_ms=left,end_ms=right)
                trace_chart['interval_regions']=[dict(label='观测区间',start_ms=left,end_ms=right)]
                yield dict(row,interval_trace_evidence=dict(title='应用帧及关联线程',target=trace_chart))
            else:yield row
            continue
        details=row.get('details') or []
        coverage=decision.get('explanation_coverage') or dict(status='insufficient',ratio=None)
        trace_chart=window_chart(decision.get('reverse_chains') or [],details+(decision.get('chart_evidence') or []))
        if trace_chart:
            left=row['window']['start_ms']-trace_chart['start_ns']/1e6
            right=row['window']['end_ms']-trace_chart['start_ns']/1e6
            trace_chart['focus']=dict(start_ms=left,end_ms=right)
            trace_chart['interval_regions']=[dict(label='观测区间',start_ms=left,end_ms=right)]
        yield dict(row,explanations=causes(details)+list(pre_frame_explanations),explanation_coverage=coverage,
            interval_trace_evidence=dict(title='应用至Fence完整链路',target=trace_chart) if trace_chart else None)


def _report_windows(windows):
    from .window_preview import project_window_preview
    from .window_chain_projection import window_chart
    from .native_preview_projection import preview_window,combine_saved_context
    for row in _raw_report_windows(windows):
        raw=row.get('raw_trace_window')
        current=preview_window(raw) if raw else (row.get('interval_trace_evidence') or {}).get('target')
        supplement=((row.get('pre_frame_analysis') or {}).get('trace_evidence') or {}).get('frame_trace_window')
        if supplement and raw:
            current=combine_saved_context(current,preview_window(supplement))
        elif supplement:
            supplement=preview_window(supplement)
            views=[]
            for saved in (current,supplement):
                if not saved:continue
                key=saved.get('main_thread_key')
                if key is None or not str(key).isdigit():continue
                views.append(dict(chart_only=True,result=dict(frame_trace_window=saved),
                    frame=dict(thread_id=int(key),start_ns=saved['start_ns'],end_ns=saved['end_ns'],chain_index=-1)))
            merged=window_chart([],views) if views else None
            if merged:
                merged.update(source_kind='fence_window_cohort',title='应用帧及帧前线程活动',
                    main_thread_key=supplement['main_thread_key'])
                left=row['window']['start_ms']-merged['start_ns']/1e6
                right=row['window']['end_ms']-merged['start_ns']/1e6
                merged['focus']=dict(start_ms=left,end_ms=right)
                merged['interval_regions']=[dict(label='观测区间',start_ms=left,end_ms=right)]
                current=merged
        chart=project_window_preview(row,current)
        if chart:
            yield dict(row,interval_trace_evidence=dict(title=chart.get('title') or '应用帧及关联线程',target=chart))
        else:yield row


def _window_resource_previews(rows):
    """Bind only the selected frame's saved measurement, without operation admission."""
    from collections import defaultdict
    from .application_trace_projection import resource_previews
    applications=defaultdict(list)
    for row in rows:
        if row.get('skipped_invalid'):continue
        app=(row.get('window') or {}).get('application_name')
        if not app:continue
        samples=applications[app]
        decision=row.get('frame_decision') or {}
        if row.get('status')!='analyzed' or decision.get('kind')!='long_frame':continue
        frame=decision.get('representative')
        detail=_selected_frame_detail(row.get('details') or [],frame,bool(decision.get('reverse_chains')))
        if not detail:continue
        resource=(detail.get('resource_context') or
                  (detail.get('result') or {}).get('resource_context') or {}).get('resource_measurements')
        if not isinstance(resource,dict) or resource.get('schema')!='native-resource-measurements/1':continue
        source=detail.get('source_id');identity=detail.get('observation_id')
        if not source or not identity:continue
        samples.append(dict(target=dict(source_id=source,observation_id=identity,
            resource_measurements=resource),baselines=[]))
    previews=resource_previews({app:samples for app,samples in applications.items() if samples})
    for app in applications:
        if app in previews:
            previews[app]=previews[app].replace('多帧样本中位数','已选帧保存测量区间的样本中位数')
        else:
            previews[app]='<h4>应用帧样本资源对比</h4><p class="muted">当前窗口未保存可用于此表的已选帧资源汇总；线程状态与窗口回退测量不能替代帧资源样本。</p>'
    return previews


def build_fence_window_payload(result):
    """Project interval findings onto the established report data contract."""
    findings=[];groups=[];metrics=[];window_keys={};seen_display_ids=set()
    row_counts=Counter((row.get('window') or {}).get('row') for row in result['windows'] if not row.get('skipped_invalid'))
    for row in _report_windows(result['windows']):
        if row.get('skipped_invalid'):continue
        finding,status=_window_finding(row)
        identity=finding['observation_id']
        if row_counts[row['window']['row']]>1:
            if not isinstance(row.get('window_id'),str):
                raise ValueError('duplicate window display row requires an explicit native window identity')
            identity+='@'+row['window_id']
            finding=dict(finding,observation_id=identity,metric_id=identity)
        if identity in seen_display_ids:raise ValueError('ambiguous native window display identity')
        seen_display_ids.add(identity);findings.append(finding)
        if isinstance(row.get('window_id'),str):
            source=row.get('window_source_id') or (row.get('raw_trace_window') or {}).get('source_id')
            window_keys[(source,row['window_id'])]=identity
        groups.append(dict(id='group-'+identity,status=status,members=[identity],
            mechanism=finding['hypotheses'][0]['mechanism'],independent_observations=1,
            independent_sources=1,affected_metric_count=finding['count']))
        metrics.append(dict(metric_id=identity,metric_kind='jank',count=finding['count'],
            side='target',scope=finding['scope']))
    count=sum(finding['count'] for finding in findings)
    native=dict(schema='perfsage-vnext-analysis/1',analysis_mode='single_dataset',problem_aggregation_version='supported-mechanism-overview/1',
        overview_conclusion_basis='displayed_first_conclusion',
        findings=findings,groups=groups,metrics=metrics,
        sources=[dict(source_id=str(index),side='target',status='observed')
                 for index in range(result.get('trace_count',0))],
        coverage=dict(sources=result.get('trace_count',0),
            analyzed=sum(row.get('status')=='analyzed' for row in result['windows']),
            failed=sum(row.get('status')=='failed' for row in result['windows']),
            outside_trace=sum(row.get('status')=='outside_trace' for row in result['windows'])),
        ledgers=dict(overall=dict(target=count,baseline=0),
            by_metric_kind=dict(jank=dict(target=count,baseline=0))),
        comparison_contract=dict(method='single_dataset',reasons=[]))
    # Native execution already saved its primary and supplementary conclusions.
    # _project_frames consumes them through hypotheses/window_evidence; report
    # generation must not send native result packets back to legacy analysis.
    saved_explanations=(lambda findings,**kwargs:{}) if result.get('schema')=='native-analysis-unit-analysis/1' else None
    payload=adapt(native,explanation_source=saved_explanations)
    chain_mode=any('reverse_chains' in (row.get('frame_decision') or {}) for row in result['windows'])
    # The window entry is explicit: case/operation fields remain contextual
    # facts on each item, not separate window-analysis pages.
    payload['report_layout'].update(target_metric_label='观测区间',impact_unit='个区间',
        report_subtitle='PresentFence 观测区间分析',report_kind='fence_window')
    payload['report_layout']['pages']=[page for page in payload['report_layout']['pages']
                                      if page not in ('test-case','operation')]
    # Reuse the ordinary report's saved evidence components; never rerun a
    # doFrame or root query for a window with no selected frame.
    from .saved_core_evidence_report import attach_to_report as attach_saved
    from .root_cause_report import attach_to_report as attach_roots
    frames=payload.get('frame',{}).get('items',[])
    attach_saved(payload,native,frame_items=frames)
    attach_roots(payload,native,frame_items=frames)
    payload['application_resource_previews'].update(_window_resource_previews(_report_windows(result['windows'])))
    # coverage.analyzed in this window envelope counts windows, while the
    # shared card explicitly counts Trace sources. Keep the former untouched.
    from .root_category_projection import attach_window_categories
    frame_index={frame['frame_key']:frame for frame in frames}
    attach_window_categories(payload,result,{key:frame_index[identity] for key,identity in window_keys.items() if identity in frame_index})
    payload['root_cause_evidence']['summary']['analyzed_window_count']=native['coverage']['analyzed']
    traces=result.get('trace_count')
    payload['root_cause_evidence']['summary']['analyzed']=(traces
        if isinstance(traces,int) and not isinstance(traces,bool) and traces>=0 else None)
    return payload


def render_fence_window_report(result):
    """Reuse the production report renderer, navigation and frame details."""
    payload=build_fence_window_payload(result)
    return ReportRenderer().render(payload,report_title='codrax分析报告')
