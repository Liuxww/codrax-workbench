"""Project vNext lineage into the established six-page report contract.

The analysis model stays vNext-native.  This module is deliberately only a
presentation adapter so the existing product navigation, cards, filters,
tables and timelines remain the single visual language.
"""
from collections import defaultdict
from math import isfinite
import logging
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit
from statistics import median
from typing import Optional
from .report_models import (FrameExplanationSource, ReportTotals, GroupCases,
                            FrameCauseSummary, ReportAccounting)
from ..analysis.rules import normalize_caller_symbol, normalize_thread_name
from ..analysis.results import _hypothesis_title, _display_hypothesis
from ..analysis.model_candidates import is_llm_candidate, llm_candidates, separate_llm_candidates
from .experience_impact import normalize_experience
from .trace_display_names import resolve_frame_trace_names,recover_application_labels
from ..analysis.lock_owners import JAVA_LOCK_KINDS, java_lock_owners

LOG=logging.getLogger(__name__)


def _scope(finding):
    raw=finding.get('scope') or {}
    def take(*names):
        return next((str(raw[name]) for name in names if raw.get(name) not in (None,'')), '')
    return dict(app_name=take('application','app','app_name'),
                test_scene_name=take('test_case','case','test_scene_name','case_name','test_case_name'),
                atom_scene_operation=take('operation','operation_name','atom_scene_operation'),
                operation_ordinal=raw.get('operation_ordinal',raw.get('operation_index')))


def _number(value,default=0):
    return value if isinstance(value,(int,float)) else default


def _trace_url(finding):
    value=(finding.get('evidence_refs') or [None])[0]
    if not isinstance(value,str) or not value:return None
    if urlsplit(value).scheme in ('http','https'):
        return value
    try:return Path(value).resolve().as_uri()
    except (OSError,ValueError):return value


def _overall(result, metric_kind=None):
    by_kind=result.get('ledgers',{}).get('by_metric_kind',{})
    if metric_kind in by_kind:
        row=by_kind[metric_kind]
        return _number(row.get('target')),_number(row.get('baseline'))
    if metric_kind=='jank':return 0,0
    ledger=result.get('ledgers',{}).get('overall',{})
    if 'target' in ledger:return _number(ledger.get('target')),_number(ledger.get('baseline'))
    return 0,0


def _comparison_summary(result,metric_kind):
    if result.get('analysis_mode')=='single_dataset':return {}
    contract=result.get('comparison_contract') or {}
    if contract.get('method')=='multiple_metric_kinds':
        contract=(contract.get('by_metric_kind') or {}).get(metric_kind,{})
    ledger=(result.get('ledgers',{}).get('by_metric_kind',{}).get(metric_kind) or {})
    ledgers=result.get('ledgers',{})
    normalized=(ledgers.get('normalized_by_metric_kind',{}).get(metric_kind)
                if contract.get('method') is not None and
                   result.get('comparison_contract',{}).get('method')=='multiple_metric_kinds'
                else ledgers.get('normalized'))
    exposure=contract.get('exposure') or {}
    labels={'paired':'可信配对','stratified_normalized':'分层规范化',
            'raw_counts_only':'仅原始计数','not_comparable':'不可比较',
            'multiple_metric_kinds':'多指标分别比较'}
    def side(name):
        distribution=ledger.get(name+'_distribution') or {}
        declared=(exposure.get(name) or {}).get('execution_count')
        samples=ledger.get(name+'_samples',distribution.get('samples'))
        return dict(execution_count=declared if declared is not None else samples,
            execution_count_source='declared_exposure' if declared is not None else 'metric_records',
            raw=ledger.get(name),median=distribution.get('median'),q1=distribution.get('q1'),
            q3=distribution.get('q3'),minimum=distribution.get('minimum'),maximum=distribution.get('maximum'))
    return dict(id=contract.get('id'),method=contract.get('method','not_comparable'),
        method_label=labels.get(contract.get('method'),str(contract.get('method') or '未声明')),
        qualified=contract.get('method') in ('paired','stratified_normalized'),
        reasons=list(contract.get('reasons') or []),limitations=list(contract.get('limitations') or []),
        target=side('target'),baseline=side('baseline'),normalized=normalized,
        exposure_basis=contract.get('exposure_basis'),matched_pairs=len(contract.get('matched_pairs') or []),
        excluded_target=len((contract.get('excluded') or {}).get('target',[])),
        excluded_baseline=len((contract.get('excluded') or {}).get('baseline',[])),
        matching_rule_version=contract.get('matching_rule_version'))


def _report_profile(result, findings):
    """Describe report semantics without changing the established UI style."""
    from .paired_frame_report import project_comparison_measurements, index_work_comparisons
    work_measurements = project_comparison_measurements(result)
    extras = ({'_saved_work_comparison_lookup': index_work_comparisons(work_measurements),
               '_saved_work_measurements': work_measurements} if work_measurements is not None else {})
    # Prepared frames and direct publication must share the saved overview
    # contract before projecting each frame's compact problem measurements.
    extras['overview_conclusion_basis']=result.get('overview_conclusion_basis')
    if result.get('problem_aggregation_version')=='supported-mechanism-overview/1':
        extras['problem_overview_enabled']=True
    kinds={str(row.get('metric_kind')) for row in result.get('metrics',[]) if row.get('metric_kind')}
    detection=result.get('jank_detection') or {}
    if detection.get('mode') and detection['mode']!='external':kinds.add('jank')
    # Page availability is an input-data property, not an anomaly-selection
    # property.  A supplied case/operation dimension must remain navigable even
    # when pruning selects no finding from that scope.
    scopes=[_scope(row) for row in findings]
    scopes.extend(_scope(dict(scope=row.get('scope') or {})) for row in result.get('metrics',[]))
    has_application=any(row['app_name'] for row in scopes)
    has_test_case=any(row['test_scene_name'] for row in scopes)
    has_operation=any(row['atom_scene_operation'] for row in scopes)
    pages=['overview','root-cause']
    if has_application:pages.append('application')
    if has_test_case:pages.append('test-case')
    if has_operation:pages.append('operation')
    if 'jank' in kinds:pages.append('frame')
    has_baseline=result.get('analysis_mode')!='single_dataset'
    if kinds=={'startup'}:
        metric=result.get('ledgers',{}).get('by_metric_kind',{}).get('startup',{})
        return dict(**extras,pages=pages,metric_kind='startup',metric_kinds=['startup'],has_baseline=has_baseline,
            report_name='codrax分析报告',report_subtitle='应用启动性能分析',target_metric_label='启动耗时中位数' if not has_baseline else '目标启动耗时中位数',
            baseline_metric_label='基线启动耗时中位数',delta_metric_label='启动耗时变化',
            metric_unit=metric.get('unit',''),metric_digits=2,impact_unit='次启动',
            impact_total=metric.get('target_samples',0),
            show_application_distribution=has_application,show_case_distribution=False)
    return dict(**extras,pages=pages,metric_kind='jank' if 'jank' in kinds else 'generic',metric_kinds=sorted(kinds),
        has_baseline=has_baseline,report_name='codrax分析报告',
        report_subtitle='目标版本与基线版本对比' if has_baseline else '单组性能数据分析',
        target_metric_label='目标版本丢帧' if has_baseline else '丢帧总数',baseline_metric_label='基线版本丢帧',
        delta_metric_label='丢帧变化',metric_unit='',metric_digits=0,impact_unit='帧',
        impact_total=None,
        show_application_distribution=has_application,show_case_distribution=has_test_case)


def _marked_sleep_wakeup_chain(window,finding,hypothesis):
    """Project observed wakeup edges, not a call stack, onto the frame chart."""
    from decimal import Decimal, InvalidOperation
    from .native_preview_projection import preview_window
    if window.get('schema')=='native-frame-preview-facts/1':
        # Reuse event formatting, but preserve typed relation fields until the
        # explicit validation below. The general formatter assumes both ns
        # endpoints exist and removes them after conversion.
        original_relations=window.get('relations') or []
        window=deepcopy(preview_window(dict(window,relations=[])))
        window['relations']=deepcopy(original_relations)
    else:window=deepcopy(window)
    source_id=str(window.get('source_id') or finding.get('source_id') or '')
    if (window.get('source_id') and finding.get('source_id') and
            str(window['source_id'])!=str(finding['source_id'])):return None
    analysis=(finding.get('result') or {}).get('sleep_investigation') or {}
    detail=hypothesis.get('sleep_detail') or {}
    blocker=detail.get('blocker_thread_id')
    main=detail.get('waiting_thread_id',finding.get('thread_id'))
    if blocker is None or main is None:return None
    try:main=int(main);blocker=int(blocker)
    except (TypeError,ValueError):return None
    frame_start=int(finding.get('start_ns') or 0)
    frame_end=int(finding.get('end_ns') or frame_start)
    frame_start,frame_end=(finding.get('result') or {}).get('frame_analysis_interval_ns') or (frame_start,frame_end)
    # A composed/window chart can start before the analyzed frame. Its saved
    # origin, rather than the finding's start, owns all relative event times.
    frame_start=int(window.get('start_ns',frame_start))
    frame_end=int(window.get('end_ns',frame_end))
    if frame_end<=frame_start:return None
    duration=(frame_end-frame_start)/1e6
    available_tracks=window.get('tracks') or []
    if not any(track.get('kind')=='state' and str(track.get('thread_key'))==str(main)
               for track in available_tracks):return None
    tracks=[]
    main_track=next(track for track in available_tracks if track.get('kind')=='state' and
                    str(track.get('thread_key'))==str(main))
    thread_names={str(main):main_track.get('thread_name') or str(main),
                  str(blocker):detail.get('blocker_thread_name') or str(blocker)}
    extra_tracks={};marked=[];relations=[];seen_edges=set();seen_states=set();seen_marks=set()
    wake_facts={}
    for relation in window.get('relations') or []:
        if relation.get('kind')=='wakeup' and relation.get('source_lines'):
            if source_id and relation.get('source_id') and str(relation['source_id'])!=source_id:continue
            key=(str(relation['source_thread']),str(relation['target_thread']),
                 tuple(relation['source_lines']))
            wake_facts[key]=relation

    def saved_stamp(relation,endpoint):
        if relation is None:return None
        if endpoint+'_ns' in relation:
            value=relation[endpoint+'_ns']
            return value if isinstance(value,int) and not isinstance(value,bool) else None
        value=relation.get(endpoint+'_ms')
        if value is None or isinstance(value,bool):return None
        try:
            relative=Decimal(str(value))
            return frame_start+int(round(relative*1_000_000)) if relative.is_finite() else None
        except (InvalidOperation,ValueError,OverflowError):return None

    def ms(stamp):return min(duration,max(0,(int(stamp)-frame_start)/1e6))
    def add_event(tid,kind,event,name):
        key=(str(tid),kind)
        track=extra_tracks.setdefault(key,dict(thread_key=str(tid),
            thread_name=thread_names.get(str(tid)) or '线程%s' % tid,kind=kind,events=[]))
        if not any(row['id']==event['id'] for row in track['events']):track['events'].append(event)
        mark(event['id'],name)

    def mark(event_id,label):
        if event_id not in seen_marks:
            seen_marks.add(event_id);marked.append(dict(id=event_id,label=label))

    def overlaps(event,intervals):
        left=frame_start+int(float(event.get('start_ms') or 0)*1e6)
        right=frame_start+int(float(event.get('end_ms') or 0)*1e6)
        return any(min(right,int(row['end_ns']))>max(left,int(row['start_ns']))
                   for row in intervals)

    def state_anchor(tid,stamp,*,wait_state=None):
        events=[event for track in tracks if track.get('kind')=='state' and
                str(track.get('thread_key'))==str(tid)
                for event in track.get('events') or []]
        if wait_state is not None:
            # A wake points to the end of its recorded wait, never to an
            # arbitrary nearby wait or to the following Runnable interval.
            return next((event for event in events
                if str(event.get('name') or '').lower()==wait_state and
                abs(frame_start+round(float(event['end_ms'])*1e6)-stamp)<=1),None)
        return next((event for event in events
            if str(event.get('name') or '').lower()=='running' and
               frame_start+round(float(event['start_ms'])*1e6)<=stamp<=
               frame_start+round(float(event['end_ms'])*1e6)),None)

    def supporting_state_names(mechanism):
        if mechanism.startswith('network_'):
            return {'running'} if mechanism=='network_processing' else {'sleep','io','d'}
        return {'function_load':{'running'},'cpu_supply':{'running'},
                'priority_insufficiency':{'runnable'},'priority_inversion':{'runnable'},'cpu_scheduling_delay':{'runnable'},'lock_contention':{'d','sleep'},
                'io_blocking':{'io'}}.get(mechanism,set())

    for segment_index,segment in enumerate(analysis.get('segments') or []):
        if not any(int(row.get('thread_id') or -1)==blocker and
                   int(row.get('contribution_ns') or 0)>0
                   for row in segment.get('blocker_ranking') or []):continue
        graph=segment.get('wakeup_source_graph') or {}
        nodes=graph.get('nodes') or []
        thread_names.update({str(row['thread_id']):row.get('thread_name') or str(row['thread_id'])
                             for row in nodes if row.get('thread_id') is not None})
        by_wakee={}
        for edge in graph.get('edges') or []:
            by_wakee.setdefault(int(edge['wakee_tid']),[]).append(edge)
        queue=[(main,[])];visited={main};path=None
        while queue:
            tid,prior=queue.pop(0)
            if tid==blocker:path=prior;break
            for edge in sorted(by_wakee.get(tid,[]),key=lambda row:int(row.get('end_ns') or 0)):
                waker=int(edge['waker_tid'])
                if waker not in visited:
                    visited.add(waker);queue.append((waker,prior+[edge]))
        if not path:continue
        path_threads={main,blocker}|{int(edge['wakee_tid']) for edge in path}|{int(edge['waker_tid']) for edge in path}
        for track in available_tracks:
            if track not in tracks and str(track.get('thread_key')) in {str(value) for value in path_threads}:
                if track.get('kind') in ('state','slice'):
                    tracks.append(track)
        # The waiting function is a main-thread fact, not part of the wakeup
        # chain. Show and mark its observed slice without projecting the whole
        # main-thread call stack into the focused chart.
        blocked_name=str(segment.get('blocked_function') or detail.get('blocked_function') or '')
        blocked_id=segment.get('blocked_function_id')
        main_slices=[track for track in tracks if track.get('kind')=='slice' and
                     str(track.get('thread_key'))==str(main)]
        matched_function=False
        for track in main_slices:
            for event in track.get('events') or []:
                if ((blocked_id is not None and str(event.get('id'))=='function:%s' % blocked_id) or
                    (blocked_name and event.get('name')==blocked_name)) and overlaps(event,[segment]):
                    mark(event['id'],'主线程被阻塞函数：'+blocked_name)
                    matched_function=True
        if blocked_name and not matched_function:
            # The leaf can be absent from a bounded preview. This annotation
            # covers only the observed Sleep episode; it is not a fabricated
            # complete function-call duration.
            left=ms(segment['start_ns']);right=ms(segment['end_ns'])
            if right>left:
                add_event(main,'slice',dict(id='blocked-function:%d' % segment_index,
                    name=blocked_name+'（Sleep 时被阻塞）',start_ms=left,end_ms=right,
                    depth=0,annotation_only=True), '主线程被阻塞函数：'+blocked_name)
        # Preserve every relevant main-thread Sleep, not only the longest one.
        for track in tracks:
            if str(track.get('thread_key'))!=str(main):continue
            for event in track.get('events') or []:
                if str(event.get('name') or '').lower()!='sleep':continue
                left=frame_start+int(float(event.get('start_ms') or 0)*1e6)
                right=frame_start+int(float(event.get('end_ms') or 0)*1e6)
                if min(right,int(segment['end_ns']))>max(left,int(segment['start_ns'])):
                    if event['id'] not in seen_states:
                        seen_states.add(event['id']);mark(event['id'],'主线程 Sleep 等待')
        for edge_index,edge in enumerate(path):
            wakee=int(edge['wakee_tid']);waker=int(edge['waker_tid'])
            native_wake=wake_facts.get((str(waker),str(wakee),tuple(edge.get('source_lines') or [])))
            # Native typed relations save absolute ns. Legacy relative ms is
            # accepted only when explicitly present; a cropped graph boundary
            # cannot supply a missing wake timestamp.
            stamp=saved_stamp(native_wake,'target')
            if stamp is None:continue
            source_stamp=saved_stamp(native_wake,'source')
            if any(name in native_wake for name in ('source_ns','source_ms')) and source_stamp is None:continue
            # Cropping an edge is not evidence of a wake at the crop boundary.
            if stamp<frame_start or stamp>=frame_end:continue
            if source_stamp is not None and not frame_start<=source_stamp<frame_end:continue
            left=ms(edge['start_ns']);right=ms(stamp)
            if right<=left:continue
            identity=(wakee,waker,int(edge['start_ns']),stamp)
            if identity in seen_edges:continue
            seen_edges.add(identity)
            wait_id='sleep-wait:%d:%d' % (segment_index,edge_index)
            wait_state=str(edge.get('wait_state') or 'sleep').lower()
            target=state_anchor(wakee,stamp,wait_state=wait_state)
            if target is not None:
                mark(target['id'],'主线程 Sleep 等待' if wakee==main else '关联线程等待区间')
            else:
                # Older bounded previews may lack the actual state row. Keep
                # this graph-proven wait separate from scheduler-state facts.
                target=dict(id=wait_id,name='等待唤醒（关系区间）',start_ms=left,
                    end_ms=right,depth=0,annotation_only=True,
                    clipped=int(edge['start_ns'])<frame_start)
                add_event(wakee,'dependency',target,'已观测等待关系（非完整调度轨道）')
            wake_id='sleep-wake:%d:%d' % (segment_index,edge_index)
            add_event(waker,'wakeup',dict(id=wake_id,name='发出唤醒',
                start_ms=right,end_ms=right,depth=0), '唤醒事件')
            source=state_anchor(waker,stamp)
            relation=dict(native_wake)
            relation.setdefault('id','sleep-relation:%d:%d' % (segment_index,edge_index))
            relation.setdefault('source_event_id',source['id'] if source is not None else wake_id)
            relation.setdefault('target_event_id',target['id'])
            relation.setdefault('source_id',source_id)
            relation.setdefault('evidence_id',','.join(str(value) for value in edge.get('source_lines') or []))
            relation.update(source_ms=(source_stamp-frame_start)/1e6 if source_stamp is not None else right,
                target_ms=right,
                label='%s 唤醒 %s' % (thread_names.get(str(waker),waker),thread_names.get(str(wakee),wakee)))
            relations.append(relation)
    if relations:
        nested=detail.get('root_cause') or {}
        mechanism=nested.get('mechanism')
        top=analysis.get('top_blocker') or {}
        blocker_intervals=detail.get('intervals') or (
            top.get('intervals') if top.get('thread_id')==blocker else None) or [
            dict(start_ns=segment['start_ns'],end_ns=segment['end_ns'])
            for segment in analysis.get('segments') or []
            if any(int(row.get('thread_id') or -1)==blocker for row in segment.get('blocker_ranking') or [])]
        state_names=supporting_state_names(mechanism)
        cause_label=_hypothesis_title(nested)
        if mechanism=='io_blocking':
            file_name=(nested.get('io_detail') or {}).get('file')
            if file_name:cause_label+=' · '+str(file_name)
        for track in tracks:
            if str(track.get('thread_key'))!=str(blocker):continue
            for event in track.get('events') or []:
                if not overlaps(event,blocker_intervals):continue
                if track.get('kind')=='state' and str(event.get('name') or '').lower() in state_names:
                    mark(event['id'],cause_label+'：'+str(event['name']))
                    # Keep the full state as context, but outline only its
                    # intersection with native-attributed contribution spans.
                    marker=next(row for row in marked if row['id']==event['id'])
                    marker['ranges']=[dict(start_ms=max(float(event['start_ms']),ms(row['start_ns'])),
                        end_ms=min(float(event['end_ms']),ms(row['end_ns'])))
                        for row in blocker_intervals
                        if min(float(event['end_ms']),ms(row['end_ns']))>
                           max(float(event['start_ms']),ms(row['start_ns']))]
                elif track.get('kind')=='slice' and mechanism=='function_load':
                    function=str(nested.get('function') or (nested.get('function_detail') or {}).get('name') or '')
                    if function and event.get('name')==function:
                        mark(event['id'],'阻塞线程高负载函数：'+function)
    if not relations:return None
    window['tracks']=tracks+list(extra_tracks.values())
    window['main_thread_key']=str(main)
    window['relations']=relations
    window['evidence_relations']=[row['id'] for row in relations]
    window['evidence_events']=marked
    window['evidence_kind']='wakeup_chain'
    window['evidence_cause']=_hypothesis_title(hypothesis)
    window['event_count']=sum(len(track.get('events') or []) for track in window['tracks'])
    from ..analysis.network import add_network_tracks
    return add_network_tracks(window,frame_start,frame_end,[hypothesis])


def _bind_display_main_key(window,finding):
    if finding.get('thread_id') is not None:
        window['main_thread_key']=str(finding['thread_id'])
    elif not window.get('main_thread_key'):
        # Legacy display assets may omit the outer TID. A single recorded
        # track identity can be restored for marking; never choose among peers.
        keys={str(track['thread_key']) for track in window.get('tracks') or [] if track.get('thread_key') is not None}
        if len(keys)==1:window['main_thread_key']=next(iter(keys))


def _marked_frame_trace_window(finding,hypothesis):
    """Mark only evidence that can be located in the existing frame timeline."""
    original=(finding.get('result') or {}).get('frame_trace_window')
    if not original:return None
    if hypothesis.get('status')!='supported' or _hypothesis_title(hypothesis)=='原因待确认':
        return None
    window=deepcopy(original)
    _bind_display_main_key(window,finding)
    from .native_preview_projection import native_preview_selection,mark_raw_preview
    if native_preview_selection(window) is not None:
        return mark_raw_preview(window,finding,hypothesis,[dict(root_cause=_hypothesis_title(hypothesis),state_hypothesis=hypothesis,rank=1)])
    if hypothesis.get('mechanism')=='sleep_dependency':
        # A single Sleep block or a call stack is not wakeup-chain evidence.
        # Omit this chart when the observed relation path is unavailable.
        return _marked_sleep_wakeup_chain(window,finding,hypothesis)
    tracks=window.get('tracks') or []
    marked=[];mechanism=hypothesis.get('mechanism')
    frame_start=int(finding.get('start_ns') or 0)
    frame_end=int(finding.get('end_ns') or frame_start)

    if mechanism=='function_load':
        name=str(hypothesis.get('function') or (hypothesis.get('function_detail') or {}).get('name') or '')
        all_functions=(finding.get('result') or {}).get('functions') or []
        by_id={str(row.get('id')):row for row in all_functions if row.get('id') is not None}
        main_key=str(window.get('main_thread_key') or '')
        slice_track=next((track for track in tracks if track.get('kind')=='slice'
                          and str(track.get('thread_key'))==main_key),None)
        composition_tids={str(row['thread_id']) for row in
            (finding.get('result') or {}).get('frame_composition_scopes') or []}
        composition_function=any(row.get('name')==name and str(row.get('thread_id')) in composition_tids
                                 for row in all_functions)
        if composition_function:
            for track in tracks:
                if track.get('kind')!='slice':continue
                matching=[row for row in all_functions if row.get('name')==name and
                    str(row.get('thread_id',finding.get('thread_id')))==str(track.get('thread_key'))]
                origin=window.get('start_ns',frame_start)
                for event in track.get('events') or []:
                    if event.get('name')!=name:continue
                    left=origin+round(float(event.get('start_ms',0))*1e6)
                    right=origin+round(float(event.get('end_ms',0))*1e6)
                    if any(min(right,row['end_ns'])>max(left,row['start_ns']) for row in matching):
                        marked.append(dict(id=event['id'],label=name+' 调用区间'))
        if slice_track and name and not composition_function:
            # Native function summaries keep call IDs, not per-call bounds.
            # Bind only those recorded IDs to the saved preview; a name alone
            # cannot identify another thread's or another frame's call.
            call_ids={str(call_id) for row in all_functions if row.get('name')==name and
                      str(row.get('thread_id',finding.get('thread_id')))==main_key
                      for call_id in row.get('source_call_ids') or []}
            native_event_ids={prefix+call_id for call_id in call_ids for prefix in
                              ('function:','function:'+main_key+':')}
            for event in slice_track.get('events') or []:
                if len(marked)>=12:break
                if event.get('name')==name and str(event.get('id')) in native_event_ids:
                    marked.append(dict(id=event['id'],label=name+' 调用区间'))
            existing={str(event.get('id')) for event in slice_track.get('events') or []}
            matches=[row for row in all_functions if row.get('name')==name and
                     int(row.get('end_ns') or 0)>frame_start and
                     int(row.get('start_ns') or frame_end)<frame_end]
            matches=sorted(matches,key=lambda row:(int(row.get('start_ns') or 0),str(row.get('id'))))[:12]
            for row in matches:
                event_id='function:%s' % row.get('id')
                if event_id not in existing:
                    left=max(frame_start,int(row['start_ns']))
                    right=min(frame_end,int(row['end_ns']))
                    if right<=left:continue
                    depth=0;parent=row.get('parent_id');seen=set()
                    while parent is not None and str(parent) in by_id and str(parent) not in seen:
                        seen.add(str(parent));depth+=1;parent=by_id[str(parent)].get('parent_id')
                    slice_track.setdefault('events',[]).append(dict(id=event_id,name=name,
                        start_ms=(left-frame_start)/1e6,end_ms=(right-frame_start)/1e6,
                        depth=min(depth,12),clipped=left!=row['start_ns'] or right!=row['end_ns']))
                    existing.add(event_id)
                marked.append(dict(id=event_id,label=name+' 调用区间'))
            slice_track['events'].sort(key=lambda row:(row.get('start_ms',0),row.get('depth',0)))
    else:
        intervals=[];state_names=set();label=''
        if mechanism=='lock_contention':
            detail=hypothesis.get('wait_detail') or {}
            intervals=detail.get('intervals') or []
            state_names=set() if detail.get('lock_kind')=='java_monitor' else {'d'}
            label=str(detail.get('caller') or '锁等待')+' 阻塞区间'
            if detail.get('lock_kind')=='java_monitor' and intervals:
                marker=str(detail.get('marker') or '').casefold()
                main_key=str(window.get('main_thread_key') or '')
                main_slices=next((track for track in tracks if track.get('kind')=='slice' and
                                  str(track.get('thread_key'))==main_key),None)
                for row in (finding.get('result') or {}).get('functions') or []:
                    name=str(row.get('name') or '')
                    if not (('monitor contention' in name.casefold() or
                             'lock contention' in name.casefold()) and
                            (not marker or name.casefold()==marker)):
                        continue
                    left=max(frame_start,int(row.get('start_ns') or 0))
                    right=min(frame_end,int(row.get('end_ns') or 0))
                    if right<=left or not any(min(right,int(span['end_ns']))>
                                              max(left,int(span['start_ns'])) for span in intervals):
                        continue
                    if main_slices is None:
                        main_slices=dict(thread_key=main_key,
                            thread_name=next((track.get('thread_name') for track in tracks
                                              if str(track.get('thread_key'))==main_key),main_key),
                            kind='slice',events=[])
                        tracks.append(main_slices)
                    event_id='function:%s' % row.get('id')
                    if not any(str(event.get('id'))==event_id for event in main_slices['events']):
                        main_slices['events'].append(dict(id=event_id,name=name,
                            start_ms=(left-frame_start)/1e6,end_ms=(right-frame_start)/1e6,
                            depth=0,clipped=left!=row['start_ns'] or right!=row['end_ns']))
                for track in tracks:
                    if track.get('kind')!='slice':continue
                    if str(track.get('thread_key'))!=main_key:continue
                    for event in track.get('events') or []:
                        name=str(event.get('name') or '').casefold()
                        if not (('monitor contention' in name or 'lock contention' in name) and
                                (not marker or name==marker)):
                            continue
                        left=frame_start+int(float(event.get('start_ms') or 0)*1e6)
                        right=frame_start+int(float(event.get('end_ms') or 0)*1e6)
                        if any(min(right,int(row['end_ns']))>max(left,int(row['start_ns']))
                               for row in intervals):
                            marked.append(dict(id=event['id'],label=label))
        elif mechanism=='io_blocking':
            detail=hypothesis.get('io_detail') or {}
            intervals=detail.get('intervals') or [];state_names={'io'}
            label=str(detail.get('file') or 'IO')+' 等待区间'
        elif mechanism=='priority_insufficiency':
            intervals=((finding.get('result') or {}).get('resource_context') or {}).get('target_runnable_intervals') or []
            state_names={'runnable'};label='Runnable 等待区间（优先级按帧统计）'
        elif mechanism=='cpu_supply':
            resource=((finding.get('result') or {}).get('resource_context') or {})
            reference=float((hypothesis.get('supply_counterfactual') or {}).get('max_observed_cpu_frequency') or 0)
            if reference:
                intervals=[row for row in resource.get('cpu_frequency_intervals') or []
                           if 0<float(row.get('frequency') or 0)<reference]
            state_names={'running'};label='低于最高频点的 Running 区间'
        if intervals and state_names:
            scored=[]
            for track in tracks:
                if track.get('kind')!='state':continue
                if mechanism=='lock_contention' and str(track.get('thread_key'))!=str(
                        window.get('main_thread_key')):continue
                for event in track.get('events') or []:
                    if str(event.get('name') or '').lower() not in state_names:continue
                    left=frame_start+int(float(event.get('start_ms') or 0)*1e6)
                    right=frame_start+int(float(event.get('end_ms') or 0)*1e6)
                    overlap=sum(max(0,min(right,int(interval.get('end_ns') or 0))-
                                      max(left,int(interval.get('start_ns') or 0)))
                                for interval in intervals)
                    if overlap>0:scored.append((overlap,event.get('id')))
            for _,event_id in sorted(scored,reverse=True)[:12]:
                marked.append(dict(id=event_id,label=label))
    window['evidence_events']=marked
    window['evidence_cause']=_hypothesis_title(hypothesis) if marked else None
    return window


def _mark_supplementary_frame_causes(window,finding,causes,primary_rank=1):
    """Locate each displayed mechanism root in the same frame evidence view."""
    if not window:return None
    frame_start=int(finding.get('start_ns') or 0)
    frame_end=int(finding.get('end_ns') or frame_start)
    if frame_end<=frame_start:return window
    tracks=window.setdefault('tracks',[])
    marked=window.setdefault('evidence_events',[])
    names={str(finding.get('thread_id')):str((finding.get('result') or {}).get('thread_name') or '')}
    result=finding.get('result') or {}
    for row in result.get('causal_dependency_functions') or []:
        names[str(row.get('thread_id'))]=str(row.get('thread_name') or '')
    for row in result.get('associated_render_functions') or []:
        names[str(row.get('thread_id'))]=str(row.get('thread_name') or '')
    causes_with_marks=[]
    if window.get('evidence_events') or window.get('evidence_relations'):
        causes_with_marks.append(dict(rank=primary_rank,title=window.get('evidence_cause') or '确定性根因'))
    for cause in causes:
        rank=int(cause.get('rank') or 0)
        matched=False
        for index,marker in enumerate(cause.get('trace_markers') or []):
            tid=str(marker.get('thread_id') or finding.get('thread_id') or '')
            start=max(frame_start,int(marker.get('start_ns') or 0))
            end=min(frame_end,int(marker.get('end_ns') or 0))
            if not tid or end<=start:continue
            name=str(marker.get('name') or '')
            candidates=[track for track in tracks if track.get('kind')=='slice' and
                        str(track.get('thread_key'))==tid]
            track=candidates[0] if candidates else None
            if track is None:
                track=dict(thread_key=tid,thread_name=names.get(tid) or tid,
                           kind='slice',events=[])
                tracks.append(track)
            events=[event for event in track.get('events') or []
                    if str(event.get('name') or '').replace('H:','',1)==name and
                    min(frame_start+int(float(event.get('end_ms') or 0)*1e6),end)>
                    max(frame_start+int(float(event.get('start_ms') or 0)*1e6),start)]
            if not events:
                event=dict(id='mechanism:%d:%d:%s' % (rank,index,tid),name=name,
                    start_ms=(start-frame_start)/1e6,end_ms=(end-frame_start)/1e6,
                    depth=0,clipped=bool(start!=marker.get('start_ns') or
                                         end!=marker.get('end_ns')))
                track['events'].append(event)
                events=[event]
            for event in events:
                existing_mark=next((mark for mark in marked if mark.get('id')==event['id'] and
                    int(mark.get('rank') or primary_rank)==rank),None)
                if existing_mark is None:
                    marked.append(dict(id=event['id'],rank=rank,label='%d. %s：%s' % (
                        rank,cause.get('root_cause') or '补充根因',name)))
                else:existing_mark.setdefault('rank',rank)
                matched=True
        entry=dict(rank=rank,title=cause.get('root_cause') or '')
        if matched and entry not in causes_with_marks:causes_with_marks.append(entry)
    if causes_with_marks:
        window['evidence_causes']=causes_with_marks
    return window


def _hypothesis_detail(hypothesis, *, impact_override_ns=None):
    from .report_units import duration_text_ms
    if hypothesis.get('network_detail'):return duration_text_ms(hypothesis.get('reason'))
    if hypothesis.get('source') in ('window_observation','window_execution'):
        return duration_text_ms(hypothesis.get('reason'))
    if hypothesis.get('source')=='llm':
        return '待核实线索：%s；%s' % (hypothesis.get('summary') or '未形成具体结论',
                                   duration_text_ms(hypothesis.get('reason')) or '仅有模型推断')
    if hypothesis.get('source')=='codrax':
        return hypothesis.get('cause') or '证据不足'
    if hypothesis.get('status')!='supported':return ''
    if hypothesis.get('mechanism')=='sleep_dependency':
        detail=hypothesis.get('sleep_detail') or {}
        nested=detail.get('root_cause') or {}
        text = '%s：累计阻塞贡献 %.2f ms，覆盖 %d 段 Sleep；%s' % (
            detail.get('blocker_thread_name') or '未知线程',
            _number(detail.get('contribution_ns'))/1e6,
            int(_number(detail.get('sleep_segment_count'))),_hypothesis_detail(nested))
        for row in hypothesis.get('dependency_supply_evidence') or []:
            text += '；TID %s：%s' % (row.get('thread_id'), row.get('evidence') or row.get('root_cause'))
        return text
    if hypothesis.get('mechanism')=='lock_contention':
        detail=hypothesis.get('wait_detail') or {}
        from ..analysis.result_formatting import impact_text
        impact=(dict(impact_duration_ns=impact_override_ns) if impact_override_ns is not None else detail)
        if detail.get('lock_kind')=='java_monitor':
            return 'Java锁等待：%s，影响时长 %s' % (
                detail.get('caller') or '位置未知',impact_text(impact,hypothesis))
        return '%s：影响时长 %s' % (
            normalize_caller_symbol(detail.get('caller')) or '未知caller',impact_text(impact,hypothesis))
    if hypothesis.get('mechanism')=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        from ..analysis.result_formatting import impact_text,io_object_label
        impact=(dict(impact_duration_ns=impact_override_ns) if impact_override_ns is not None else detail)
        return 'IO对象：%s；%s；影响时长 %s' % (
            io_object_label(detail) or '未记录文件路径或 dev/ino',
            '%s次'%detail['count'] if detail.get('count') is not None else '次数未记录',
            impact_text(impact,hypothesis))
    if hypothesis.get('mechanism')=='priority_insufficiency':
        detail=hypothesis.get('priority_detail') or {}
        durations=detail.get('durations') or []
        if durations:
            return '；'.join('优先级 %s：%.2f ms' % (
                row.get('scheduler_priority'),_number(row.get('duration_ns'))/1e6) for row in durations)
    if hypothesis.get('mechanism')=='priority_inversion':
        detail=hypothesis.get('priority_detail') or {}
        relation=hypothesis.get('priority_relation')
        # Parent witnesses own these priorities; priority_detail describes the child.
        if relation is not None:
            waiting=relation.get('waiting_priority')
            blocker=relation.get('blocker_priority')
        else:
            waiting=detail.get('waiting_thread_priority')
            blocker=detail.get('blocker_thread_priority')
        runnable=hypothesis.get('observed_ns')
        if runnable is None:runnable=detail.get('runnable_ns')
        runnable_text=('Runnable %.2f ms' % (runnable/1e6)
                       if isinstance(runnable,(int,float)) and not isinstance(runnable,bool)
                       else 'Runnable 时长未记录')
        return '等待线程优先级 %s；阻塞线程优先级 %s；%s' % (
            waiting if waiting is not None else '未记录',
            blocker if blocker is not None else '未记录',runnable_text)
    if hypothesis.get('mechanism')=='cpu_scheduling_delay':
        parts=[]
        observed=hypothesis.get('observed_ns')
        impact=hypothesis.get('impact_duration_ns')
        candidate=hypothesis.get('candidate_impact_ns')
        if isinstance(observed,(int,float)) and not isinstance(observed,bool):
            parts.append('Runnable 状态时长 %.2f ms' % (observed/1e6))
        if isinstance(impact,(int,float)) and not isinstance(impact,bool):
            parts.append('影响时长 %.2f ms' % (impact/1e6))
        if isinstance(candidate,(int,float)) and not isinstance(candidate,bool) and candidate!=impact:
            parts.append('候选影响时长 %.2f ms' % (candidate/1e6))
        return '；'.join(parts) or duration_text_ms(hypothesis.get('reason')) or '已观察到 Runnable 等待调度'
    if hypothesis.get('mechanism')=='cpu_supply':
        supply=hypothesis.get('supply_counterfactual') or {}
        ratio=supply.get('supply_ratio')
        impact_ns=max(0,_number(supply.get('impact_duration_ns')))
        if ratio is not None:
            if supply.get('compute_scale_basis')=='heuristic_not_measured':
                return '供给 %.1f%%，影响时长（估算） %.2f ms；核簇算力系数按 Trace 频率范围推定' % (
                    max(0,min(1,_number(ratio)))*100,impact_ns/1e6)
            return '供给 %.1f%%，影响时长 %.2f ms' % (max(0,min(1,_number(ratio)))*100,
                                                     impact_ns/1e6)
    detail=hypothesis.get('function_detail') or {}
    if hypothesis.get('mechanism')=='function_load' and detail:
        exclusive_ms=_number(detail.get('exclusive_running_ns'))/1e6
        impact_ms=exclusive_ms if impact_override_ns is None else _number(impact_override_ns)/1e6
        return ('%s：Running %.2f ms，调用 %d 次，影响时长 %.2f ms' % (
            detail.get('name') or hypothesis.get('function') or '线程',
            exclusive_ms,
            int(_number(detail.get('calls'))),impact_ms))
    return duration_text_ms(hypothesis.get('reason')) or '证据不足'


def _frame_vsync(finding):
    """Return the trace-authoritative VSYNC id used as the report frame id."""
    scope=finding.get('scope') or {}
    for key in ('do_frame_vsync_id','vsync_id','frame_vsync_id'):
        value=scope.get(key)
        if value is None:
            value=finding.get(key)
        if value not in (None,''):
            return value
    return None


def _frame_display_name(finding, identities=None):
    """Presentation only: display ReceiveVsync identity, not the UI callback timestamp."""
    name=finding.get('top_function') or ''
    import re
    platform=(finding.get('scope') or {}).get('platform')
    harmony=platform in ('harmony','openharmony') or bool(re.match(r'\s*(?:H:)?(?:OnVsyncEvent|ReceiveVsync)\b',name,re.I))
    if identities is None:
        if not harmony:
            # The expensive child is a cause, not the application frame identity.
            vsync=_frame_vsync(finding)
            if vsync not in (None,''):return 'doFrame '+str(vsync)
            if re.search(r'\bdoFrame\b',name,re.I):return name
            candidates=[]
            for row in (finding.get('result') or {}).get('functions') or []:
                if not re.search(r'\bdoFrame\b',str(row.get('name') or ''),re.I):continue
                if row.get('thread_id') not in (None,finding.get('thread_id')):continue
                if (row.get('start_ns',float('inf'))<=finding.get('start_ns',0) and
                        row.get('end_ns',-1)>=finding.get('end_ns',0)):
                    candidates.append(row)
            if candidates:return min(candidates,key=lambda row:row['end_ns']-row['start_ns'])['name']
            return 'doFrame（帧号未关联）'
        vsync=_frame_vsync(finding)
        return 'ReceiveVsync '+str(vsync) if vsync not in (None,'') else 'ReceiveVsync（帧号未关联）'
    if not identities:return None
    labels=[]
    for value in identities:
        value=str(value)
        if re.fullmatch(r'\d+',value) and (re.search(r'\bdoFrame\b',name,re.I) or platform in ('aosp','android')):
            value='doFrame '+value
        elif harmony:
            value='ReceiveVsync '+value if value.isdigit() else 'ReceiveVsync（帧号未关联，'+value+'）'
        labels.append(value)
    return '、'.join(labels)


def _runnable_high_load_threads(hypothesis):
    """Expose Runnable CPU occupants through the existing thread table contract."""
    if hypothesis.get('mechanism')=='sleep_dependency':
        hypothesis=(hypothesis.get('sleep_detail') or {}).get('root_cause') or {}
    rows=(hypothesis.get('priority_detail') or {}).get('competitors') or []
    rows=sorted((dict(row,thread_name=normalize_thread_name(row.get('thread_name'))) for row in rows
                 if _number(row.get('running_ns'))>0),
                key=lambda row:(-_number(row.get('running_ns')),str(row.get('thread_id'))))[:5]
    return [dict(row,**({'cpu_load':row['equivalent_running_ns']/1e6}
                 if type(row.get('equivalent_running_ns')) in (int,float) and isfinite(row['equivalent_running_ns']) else {}),
                 running_time=_number(row.get('running_ns'))/1e6,
                 measurement_scope='runnable_intervals',measurement_kind='cpu_load') for row in rows]


def _io_other_files(hypothesis):
    """Expose non-TOP1 IO identities through the existing evidence table."""
    if hypothesis.get('mechanism')=='sleep_dependency':
        hypothesis=(hypothesis.get('sleep_detail') or {}).get('root_cause') or {}
    rows=(hypothesis.get('io_detail') or {}).get('other_files') or []
    return [dict(path=row.get('file') or '未知文件',count=int(_number(row.get('count'))),
                 impact_duration_ms=_number(row.get('impact_duration_ns'))/1e6,
                 file_identity_kind=row.get('file_identity_kind')) for row in rows[:5]]


def _other_running_functions(hypothesis):
    """Expose TOP1 and remaining functions supporting a high-load conclusion."""
    if hypothesis.get('mechanism')=='sleep_dependency':
        hypothesis=(hypothesis.get('sleep_detail') or {}).get('root_cause') or {}
    if hypothesis.get('mechanism')!='function_load':return []
    top=hypothesis.get('function_detail') or {}
    rows=([dict(name=top.get('name') or hypothesis.get('function'),
                calls=top.get('calls'),exclusive_running_ns=top.get('exclusive_running_ns'))]
          if top else [])+list(hypothesis.get('other_function_details') or [])
    return [dict(function_name=row.get('name') or '未知函数',
                 running_time=_number(row.get('exclusive_running_ns'))/1e6,
                 cnt=int(_number(row.get('calls')))) for row in rows[:5]]


def _pattern_detail(pattern,attribution=None,has_baseline=False):
    affected=int(_number(pattern.get('affected_frames')))
    evidence=pattern.get('evidence') or {};delta=pattern.get('delta') or {}
    characteristic=str(evidence.get('characteristic_range') or '')

    def concentration_detail():
        result='涉及%d帧' % affected
        if characteristic:result+='；集中在%s' % characteristic
        return result

    if pattern.get('kind')=='repeated_root_cause':
        typical=_number(evidence.get('median_impact_ns'))/1e6
        detail='影响%d帧' % affected
        if typical>0:detail+='，典型影响时长 %.2f ms' % typical
    elif pattern.get('kind')=='function_change_pattern':
        detail='涉及%d帧%s' % (affected,('，集中在%s' % characteristic) if characteristic else '')
    elif pattern.get('kind')=='resource_change_pattern':
        detail='涉及%d帧%s' % (affected,('，集中在%s' % characteristic) if characteristic else '')
    elif pattern.get('kind')=='function_concentration_pattern':
        detail=concentration_detail()
    elif pattern.get('kind')=='resource_concentration_pattern':
        detail=concentration_detail()
    elif pattern.get('kind')=='repeated_function':
        detail='影响%d帧，典型影响时长 %.2f ms' % (
            affected,_number(evidence.get('median_running_ns'))/1e6)
    elif pattern.get('kind')=='repeated_state':
        detail='影响%d帧，以%s为主要调度状态' % (
            affected,str(evidence.get('dominant_state') or '').upper())
    elif pattern.get('kind')=='duration_shift':
        detail='影响%d帧，典型影响时长 %.2f ms' % (
            affected,_number(delta.get('median_duration_ns'))/1e6)
    elif pattern.get('kind')=='state_shift':
        detail='影响%d帧，典型影响时长 %.2f ms' % (
            affected,_number(delta.get('median_state_ns'))/1e6)
    else:detail='影响%d帧' % affected
    explanation=pattern.get('explanation') or {}
    if explanation.get('hypothesis'):
        detail+='；代表帧取证：'+_hypothesis_title(explanation['hypothesis'])+'（%d帧）' % int(
            _number(explanation.get('supported_frames')))
    if attribution and not attribution.get('pattern_id'):
        if has_baseline:
            detail+='；目标影响%d帧，基线影响%d帧，新增影响%d帧' % (
                int(_number(attribution.get('target_affected_frames'))),
                int(_number(attribution.get('baseline_affected_frames'))),
                int(_number(attribution.get('new_frames'))))
            if attribution.get('unknown_transition_frames'):
                detail+='；配对证据不足%d帧' % int(attribution['unknown_transition_frames'])
        else:
            detail+='；影响目标丢帧%d帧' % int(_number(attribution.get('target_affected_frames')))
    return detail


def _pattern_title(pattern,has_baseline=True):
    """Project old cached titles into the current report vocabulary."""
    title=str(pattern.get('title') or '跨帧规律')
    exact={
        'IO等待在部分丢帧集中偏高':'IO等待时长分布',
        'IO等待时长异常升高':'IO等待时长分布',
        '供给比例在部分丢帧集中偏低':'供给比例分布',
        '供给比例异常偏低':'供给比例分布',
    }
    if title in exact:title=exact[title]
    replacements=(
        ('线程CPU竞争在部分丢帧集中偏高','线程CPU竞争时长分布'),
        ('线程CPU竞争时长异常升高','线程CPU竞争时长分布'),
        ('锁等待在部分丢帧集中偏高','锁等待时长分布'),
        ('锁等待时长异常升高','锁等待时长分布'),
        ('中断占用在部分丢帧集中偏高','中断占用时长分布'),
        ('中断占用时长异常升高','中断占用时长分布'),
        ('的Runnable在部分丢帧集中偏高','的Runnable时长分布'),
        ('的Runnable时长异常升高','的Runnable时长分布'),
        (' IO次数在部分丢帧集中偏高',' IO次数分布'),
        (' IO次数异常升高',' IO次数分布'),
        ('阻塞贡献在部分丢帧集中偏高','阻塞贡献时长分布'),
        ('阻塞贡献时长异常升高','阻塞贡献时长分布'),
        ('调用次数在部分帧集中偏高','调用次数分布'),
        ('调用次数异常升高','调用次数分布'),
        ('Running在部分帧集中偏高','Running时长分布'),
        ('Running时长异常升高','Running时长分布'),
    )
    for old,new in replacements:title=title.replace(old,new)
    if pattern.get('kind') in {'function_change_pattern','resource_change_pattern',
                               'function_concentration_pattern','resource_concentration_pattern'}:
        delta=pattern.get('delta') or {};value=abs(_number(delta.get('median_value')))
        unit=str(delta.get('unit') or '')
        within_group=not has_baseline and pattern.get('kind') in {
            'function_concentration_pattern','resource_concentration_pattern'}
        direction=('低于同组中位数' if (pattern.get('evidence') or {}).get('direction')=='low'
                   else '高于同组中位数') if within_group else (
                   '减少' if (pattern.get('evidence') or {}).get('direction')=='low' else '增加')
        if title.endswith('分布'):title=title[:-2]
        if not within_group and title.endswith(('增加','降低','减少')):
            direction=''
        if unit in {'ms','ms/帧','毫秒','毫秒/帧'}:unit='ms'
        elif unit in {'次','次/帧'}:unit='次'
        elif unit=='比例':value*=100;unit='个百分点'
        rendered=('%.2f' % value).rstrip('0').rstrip('.')
        title='%s%s%s%s' % (title,direction,rendered,unit)
    return title




def _stamp_base_evidence_rank(window,rank):
    """Number the deterministic primary's own marks like its list position."""
    if rank==1:return window
    for mark in (window or {}).get('evidence_events') or []:
        if mark.get('rank') is None:mark['rank']=rank
    return window


def _project_frame_trace(finding, hypothesis, target, baseline, interval, primary_rank=1):
    """Project existing conclusions onto frame and interval charts."""
    saved_interval=interval.get('trace_evidence') if interval else None
    raw=(saved_interval or {}).get('target') or {}
    from .native_preview_projection import native_preview_selection,preview_window,mark_raw_preview
    original=(finding.get('result') or {}).get('frame_trace_window')
    selected=raw if native_preview_selection(raw) is not None else original if native_preview_selection(original) is not None else None
    if selected is not None:
        chart=mark_raw_preview(preview_window(selected),finding,hypothesis,target['analysis_results'],primary_rank)
        base=(baseline.get('result') or {}).get('frame_trace_window') if baseline else None
        return dict(title='Trace缩略图',target=chart,baseline=preview_window(base) if base else None)
    if raw.get('context_kind')=='requested_window_raw_facts':
        from .native_preview_projection import mark_raw_preview
        trace_evidence=dict(saved_interval,target=mark_raw_preview(
            raw,finding,hypothesis,target['analysis_results'],primary_rank))
        if baseline and (baseline.get('result') or {}).get('frame_trace_window'):
            trace_evidence['baseline']=deepcopy(baseline['result']['frame_trace_window'])
        return trace_evidence
    from ..analysis.explanations import mark_explanations
    target_window = _marked_frame_trace_window(finding, hypothesis)
    results=target['analysis_results']
    primary=next((row for row in results if row.get('rank')==primary_rank),None)
    if primary is None:primary=results[0] if results and primary_rank else {}
    extra_causes=[row for row in results if row is not primary]
    original=(finding.get('result') or {}).get('frame_trace_window')
    if target_window is None and original and any(track.get('events') for track in original.get('tracks') or []):
        target_window = deepcopy(original)
        _bind_display_main_key(target_window,finding)
    target_window = _mark_supplementary_frame_causes(target_window, finding, extra_causes, primary_rank)
    if target_window and primary.get('trace_markers'):
        target_window = _mark_supplementary_frame_causes(target_window, finding, [primary], primary_rank)
    if target_window and extra_causes:
        target_window = mark_explanations(target_window, int(
            finding['start_ns']), int(finding['end_ns']), extra_causes)
    if hypothesis.get('network_detail') and target_window:
        from ..analysis.network import add_network_tracks
        target_window = _mark_supplementary_frame_causes(
            target_window, finding, [primary], primary_rank)
        target_window = add_network_tracks(target_window, int(
            finding['start_ns']), int(finding['end_ns']), [hypothesis])
    baseline_window = (baseline.get('result', {}).get('frame_trace_window') if baseline else None)
    trace_evidence = (dict(title='Trace缩略图', target=target_window,
                           baseline=deepcopy(baseline_window)) if target_window or baseline_window else None)
    interval_trace_evidence = interval.get('trace_evidence') if interval else None
    if interval_trace_evidence:
        marked_frame=target_window
        trace_evidence = deepcopy(interval_trace_evidence)
        if baseline_window:
            trace_evidence['baseline'] = deepcopy(baseline_window)
        chart = trace_evidence.get('target')
        if chart:
            chart_start = chart.get('start_ns')
            if chart_start is None:
                chart_start = int(finding['start_ns']) - \
                    int(float((chart.get('focus') or {}).get('start_ms') or 0)*1e6)
            chart_end = chart.get('end_ns') or chart_start + \
                int(float(chart.get('duration_ms') or 0)*1e6)
            if marked_frame:
                from .native_preview_projection import merge_preview_marks
                chart.setdefault('start_ns',chart_start)
                merge_preview_marks(chart,dict(marked_frame,start_ns=marked_frame.get('start_ns',finding['start_ns'])))
            chart_causes=[dict(cause,trace_markers=cause.get('trace_markers') or cause.get('primary_function_markers') or []) for cause in results]
            _mark_supplementary_frame_causes(chart, dict(finding, start_ns=chart_start, end_ns=chart_end),
                                             [cause for cause in chart_causes if cause.get('trace_markers')], primary_rank)
            trace_evidence['target'] = mark_explanations(
                chart, chart_start, chart_end, chart_causes)
    _stamp_base_evidence_rank(trace_evidence.get('target') if trace_evidence else None, primary_rank)
    return trace_evidence


def _ordered_difference_causes(finding,profile):
    """Order measured pair differences by impact for the frame's conclusion list."""
    if not profile.get('problem_overview_enabled'):return None
    from ..analysis.impact import measured_impact_order
    upstream=(finding.get('comparison') or {}).get('investigation') or {}
    if upstream.get('schema') == 'native-frame-difference/1':
        return upstream.get('causes') or []
    return [dict(cause,rank=index+1) for index,cause in
            enumerate(measured_impact_order(upstream.get('causes') or []))]


def _scheduler_threads(finding):
    """Project each participant's existing attributed facts without mixing threads."""
    result=finding.get('result') or {}
    scope = result.get('android_frame_scope') or result.get('joint_frame_scope') or {}
    rows = scope.get('thread_states') or []
    projected = []
    participants=[(role,scope.get(role+'_thread_id')) for role in ('main','render')]
    participants.extend(('composition',row['thread_id']) for row in result.get('frame_composition_scopes') or [])
    for role,tid in participants:
        parts = [row for row in rows if tid is not None and row.get('thread_id') == tid]
        states = {}
        for part in parts:
            for name, duration in (part.get('states_ns') or {}).items():
                states[name] = states.get(name, 0) + duration
        unknown = sum(part.get('unknown_ns') or 0 for part in parts)
        if unknown: states['Unknown'] = states.get('Unknown', 0) + unknown
        projected.append(dict(role=role, thread_id=tid, available=bool(parts),
            metrics=[dict(name=name, value=value/1e6, unit=' ms') for name, value in states.items()]))
    return projected


def _saved_frame_conclusions(finding, explanations=()):
    """Format an already investigated matched frame; never query Trace facts."""
    from ..analysis.results import project_native_cause_titles
    from ..analysis.explanations import append_explanations
    from .native_supplementary_projection import (
        append_native_supplementary, append_content_submission_summaries,
        append_native_investigation_evidence,
    )
    from .report_conclusions import finalize_conclusions
    primary = _display_hypothesis(finding)
    rows = []
    if primary:
        row = dict(root_cause=_hypothesis_title(primary),
                   root_cause_id=primary.get('mechanism', 'unknown'), rank=1,
                   evidence=_hypothesis_detail(primary))
        for field in ('status', 'impact_duration_ns', 'root_cause_display', 'scheduler_state',
                      'impact_threshold_ns', 'impact_admission', 'io_detail', 'lock_events',
                      'merged_explanations', 'code_guidance', 'supply_output_rule'):
            if field in primary:
                row[field] = primary[field]
        rows.append(row)
    rows = append_explanations(rows, list(explanations) + list(
        (finding.get('window_evidence') or {}).get('explanations') or []), context=finding)
    rows = append_native_supplementary(rows, finding)
    rows = append_content_submission_summaries(rows, finding)
    rows = append_native_investigation_evidence(rows, finding)
    return finalize_conclusions(project_native_cause_titles(rows),
        impact_order=finding.get('conclusion_order')=='impact_descending')[0]


def _project_frames(findings, by_id, frame_members, profile, unmatched_frame_reasons, mechanism_results, explanation_audit):
    """Project eligible target frames, their comparisons and supplied explanations."""
    frames = []
    for finding in findings:
        if (finding.get('side') != 'target' or finding['observation_id'] not in frame_members or
                finding.get('metric_kind') != 'jank'):
            continue
        from .report_io_projection import project_io_files
        finding = project_io_files(finding, finding)
        hypothesis = _display_hypothesis(finding)
        scope = _scope(finding)
        from .paired_frame_report import frame_comparison
        comparison = frame_comparison(finding.get('comparison'))
        baseline = by_id.get(comparison.get('baseline_observation_id'))
        cause = _hypothesis_title(hypothesis)
        cause_detail = _hypothesis_detail(hypothesis)
        high_load_threads = _runnable_high_load_threads(hypothesis)
        io_other_files = _io_other_files(hypothesis)
        other_functions = _other_running_functions(hypothesis)
        result = finding.get('result') or {}
        target_states = result.get('frame_display_states_ns', result.get('states_ns', {}))
        target = dict(vsync_id=_frame_vsync(finding),
                      function_name=finding.get('top_function') or (
            'thread '+str(finding.get('thread_id') or 'unknown')),
            root_cause=cause, frame_duration_ms=(finding.get(
                'end_ns', 0)-finding.get('start_ns', 0))/1e6,
            metrics=[dict(name=name, value=value/1e6, unit=' ms')
                          for name, value in target_states.items()],
            scheduler_states=[dict(name=name, duration_ms=value/1e6)
                              for name, value in target_states.items()],
            trace_url=_trace_url(finding),
            analysis_results=[dict(root_cause=cause, root_cause_id=hypothesis.get('mechanism', 'unknown'),
                                   rank=1, evidence=cause_detail,
                                   high_load_threads=high_load_threads,
                                   priority_competitors=[])])
        if (finding.get('scope') or {}).get('platform'):
            target['platform']=(finding.get('scope') or {})['platform']
        target['frame_display_name']=_frame_display_name(finding)
        from .frame_local_projection import frame_local_observation
        local_observation=frame_local_observation(finding)
        if local_observation:target['frame_local_observation']=local_observation
        # Presentation only: causal admission and measurement belong to C++.
        for field in ('status','impact_duration_ns','scheduler_state','impact_threshold_ns','impact_admission','supply_output_rule'):
            if field in hypothesis:target['analysis_results'][0][field]=hypothesis[field]
        if result.get('android_frame_scope') or result.get('joint_frame_scope'):
            target['scheduler_accounting']=('main_thread_time' if 'frame_display_states_ns' in result
                                            else 'joint_thread_time')
            target['scheduler_threads']=_scheduler_threads(finding)
        from ..analysis.evidence_dedup import primary_function_evidence
        target['analysis_results'][0].update(primary_function_evidence(finding,hypothesis))
        if hypothesis.get('io_detail'):
            target['analysis_results'][0]['io_detail']=hypothesis['io_detail']
        from ..analysis.result_formatting import saved_io_objects
        io_objects=saved_io_objects(hypothesis)
        if io_objects:target['analysis_results'][0]['io_objects']=io_objects
        interval = (finding.get('window_evidence') or {})
        if interval.get('explanation_coverage'):
            coverage=interval['explanation_coverage']
            target['fence_explanation_coverage']=coverage
            if coverage.get('ratio') is not None:
                target['analysis_results'][0]['evidence']+='；Fence 异常间隔解释覆盖 %.1f%%，未解释 %.2f ms' % (
                    coverage['ratio']*100,coverage['unexplained_ns']/1e6)
            else:
                target.setdefault('analysis_limitations',[]).append('Fence 间隔覆盖证据不足，不能视为无丢帧或已充分解释。')
        if hypothesis.get('mechanism')=='lock_contention' and (hypothesis.get('wait_detail') or {}).get('lock_kind')=='java_monitor':
            target['analysis_results'][0]['lock_kind']='java_monitor'
            selected_marker=(hypothesis.get('wait_detail') or {}).get('marker')
            target['analysis_results'][0]['trace_markers']=[dict(name=selected_marker,thread_id=row.get('thread_id',finding.get('thread_id')),
                start_ns=max(finding['start_ns'],row['start_ns']),end_ns=min(finding['end_ns'],row['end_ns']))
                for row in (finding.get('result') or {}).get('functions') or [] if row.get('name')==selected_marker]
            from ..analysis.lock_owners import classify_java_lock_cause
            target['analysis_results'][0]=classify_java_lock_cause(target['analysis_results'][0])
        candidates=llm_candidates(finding)
        if candidates:target['llm_candidates']=candidates
        audit = list(explanation_audit.get(finding['observation_id']) or [
        ])+list(interval.get('explanation_diagnostics') or [])
        if audit:
            target['explanation_audit'] = audit
        if hypothesis.get('network_detail'):
            target['analysis_results'][0]['network_detail'] = hypothesis['network_detail']
            target['analysis_results'][0]['trace_markers'] = hypothesis['network_detail'].get('trace_markers') or [
            ]
        limitations = interval.get('unresolved_diagnostics') or []
        if hypothesis.get('status') != 'supported':
            if limitations:
                target['analysis_limitations'] = ['TID %s：%s' % (item.get('thread_id'), item['reason'])
                                                  for item in limitations if item.get('reason')]
            elif hypothesis.get('reason'):
                target['analysis_limitations'] = [hypothesis['reason']]
            for diagnostic in hypothesis.get('network_diagnostics') or []:
                if diagnostic.get('explanation'):
                    target.setdefault('analysis_limitations', []).append(diagnostic['explanation'])
        if interval:
            if interval.get('pipeline_stages'):
                target['pipeline_stages']=interval['pipeline_stages']
                target['pipeline_stage_resolution']=interval.get('pipeline_stage_resolution')
            pipeline=interval.get('pipeline_selection') or {}
            if pipeline.get('duration_ns') is not None:
                target['pipeline_selection']=pipeline
                if pipeline.get('basis')=='pipeline_stage_duration' and pipeline.get('trigger_duration_ns') is not None:
                    target.setdefault('analysis_limitations',[]).append(
                        '同帧关联的单个绘制或合成阶段时长 %.3f ms，超过长帧阈值 %.3f ms，进入长帧分析；主线程帧时长保留原值。'%(
                            pipeline['trigger_duration_ns']/1e6,pipeline['threshold_ns']/1e6))
                else:
                    target.setdefault('analysis_limitations',[]).append(
                        '同帧线程阶段有效时长 %.3f ms，按%s进入长帧分析；并行重叠时间已去重，主线程帧时长保留原值。'%(
                            pipeline['duration_ns']/1e6,'相对周边帧异常' if pipeline.get('basis')=='pipeline_relative_outlier' else '线程流水线固定阈值'))
            frame_ids = interval.get('frame_ids') or []
            if interval.get('pre_frame_scope'):
                target['pre_frame_scope']=interval['pre_frame_scope']
                target['observation_window']=dict(start_ms=(finding.get('scope') or {}).get('observation_start_ms'),
                    end_ms=(finding.get('scope') or {}).get('observation_end_ms'))
            target['vsync_id'] = '、'.join(str(value) for value in frame_ids) if frame_ids else None
            target['frame_display_name']=_frame_display_name(finding,frame_ids) or '未找到应用帧'
            target['duration_label'] = ('主线程帧时长' if pipeline.get('duration_ns') is not None
                                        else '帧时长' if interval.get('drawing_duration_ms') is not None
                                        else '绘帧间隔' if interval.get('interval_measurement') == 'frame_interval'
                                        else '帧时长' if interval.get('interval_measurement') == 'frame_duration'
                                        else '观测区间')
            if interval.get('drawing_duration_ms') is not None:
                target.setdefault('analysis_limitations',[]).append('同一帧的全部已观测工作统一分析；未知和未归属 Sleep 不作为长帧准入耗时。')
        experience = normalize_experience(
            (finding.get('window_evidence') or {}).get('experience_impact') or {})
        if experience.get('code') in ('first_frame_after_event', 'initial_touch_moves', 'click_first_frame'):
            conclusion = experience.get('conclusion')
            if conclusion:
                placeholders = {'原因未明确', '原因待确认', '长帧原因待确认', '帧间隔原因待确认', 'Fence关联帧原因待确认'}

                def replaced(value):
                    return value in placeholders or (experience['code'] == 'click_first_frame' and
                                                     str(value or '').startswith(('刚按下后的前', '点击首帧')))
                target['analysis_results'] = [item for item in target['analysis_results']
                                              if not replaced(item.get('root_cause'))]
                if replaced(target.get('root_cause')):
                    target['root_cause'] = conclusion
            if conclusion and not any(item.get('root_cause') == conclusion
                                      for item in target['analysis_results']):
                target['analysis_results'].append(dict(
                    root_cause=conclusion, root_cause_id=experience['code'],
                    rank=len(target['analysis_results'])+1,
                    evidence=experience.get('evidence') or '',
                    high_load_threads=[], priority_competitors=[]))
        for work in interval.get('interval_work') or []:
            target['analysis_results'].append(dict(work, rank=len(target['analysis_results'])+1,
                                                   high_load_threads=[], priority_competitors=[]))
        from ..analysis.explanations import append_explanations
        target['analysis_results'] = append_explanations(target['analysis_results'],
            project_io_files(list(mechanism_results.get(finding['observation_id'], [])),finding)+list(interval.get('explanations') or []),
            context=dict(finding,hypotheses=[hypothesis]))
        primary=target['analysis_results'][0]
        from ..analysis.explanations import is_unresolved_placeholder
        if is_unresolved_placeholder(target.get('root_cause')):
            target['root_cause']=primary['root_cause']
        for lock_cause in target['analysis_results']:
            if lock_cause.get('lock_kind') not in JAVA_LOCK_KINDS:continue
            markers=lock_cause.get('trace_markers') or [dict(name=(hypothesis.get('wait_detail') or {}).get('marker') or '')]
            lock_cause['lock_owners']=java_lock_owners(finding,markers)
        primary_rank = 1
        if profile.get('problem_overview_enabled'):
            from .problem_overview import cause_summary,normalize_supplementary,order_frame_conclusions
            target['problem_causes']=cause_summary(finding,target,hypothesis)
            target['analysis_results'],primary_rank=order_frame_conclusions(
                normalize_supplementary(target['analysis_results']),target['problem_causes'])
        # Native verdicts are already computed. Project missing supplementary
        # rows after overview accounting, without another causal investigation.
        from .native_supplementary_projection import append_native_supplementary,append_content_submission_summaries
        target['analysis_results']=append_native_supplementary(target['analysis_results'],finding)
        target['analysis_results']=append_content_submission_summaries(target['analysis_results'],finding)
        from .native_supplementary_projection import append_native_investigation_evidence
        target['analysis_results']=append_native_investigation_evidence(target['analysis_results'],finding)
        # Merge identity/overview accounting above use their original raw labels.
        # Only these final display rows consume the native title envelope.
        from ..analysis.results import project_native_cause_titles
        original_titles=target['analysis_results']
        target['analysis_results']=project_native_cause_titles(original_titles)
        if original_titles and target.get('root_cause') and target['root_cause']==original_titles[0].get('root_cause'):
            target['root_cause']=target['analysis_results'][0]['root_cause']
        if interval.get('matching_note'):
            target['analysis_results'][0]['evidence']='；'.join(filter(None,[
                target['analysis_results'][0].get('evidence'),interval['matching_note']]))
        from .report_conclusions import finalize_conclusions
        target['analysis_results'],primary_rank,omitted=finalize_conclusions(
            target['analysis_results'],primary_rank,
            impact_order=finding.get('conclusion_order')=='impact_descending' or interval.get('conclusion_order') in (
                'impact_descending','native_window_conclusion_before_frame_details'),
            primary_first=interval.get('conclusion_order')=='native_window_conclusion_before_frame_details')
        if omitted:target['analysis_results_omitted']=omitted
        if profile.get('overview_conclusion_basis')=='displayed_first_conclusion':
            from .problem_overview import displayed_problem
            target['displayed_primary_problem']=displayed_problem(target)
        baseline_data = None
        if baseline:
            baseline_result = baseline.get('result') or {}
            baseline_states = baseline_result.get('frame_display_states_ns', baseline_result.get('states_ns', {}))
            match_status = comparison.get('frame_match_status')
            match_reasons = comparison.get('frame_match_reasons') or []
            from ..frame_match_reason import match_reason
            short_reason = match_reason(dict(reason_summary=comparison.get('frame_match_reason_summary'),
                                            reasons=match_reasons))
            baseline_data = dict(vsync_id=_frame_vsync(baseline),
                                 frame_display_name=_frame_display_name(baseline),
                                 function_name=baseline.get('top_function') or (
                                     'thread '+str(baseline.get('thread_id') or 'unknown')),
                                 frame_duration_ms=(baseline.get('end_ns', 0) -
                                                    baseline.get('start_ns', 0))/1e6,
                                 frame_status=('jank' if match_status == 'baseline_jank' else 'normal'
                                               if match_status == 'baseline_normal' else
                                               'jank' if _number(baseline.get('count')) > 0 else 'normal'),
                                 match_reason=short_reason,
                                 trace_url=_trace_url(baseline),
                                 metrics=[dict(name=name, value=value/1e6, unit=' ms')
                                          for name, value in baseline_states.items()],
                                 scheduler_states=[dict(name=name, duration_ms=value/1e6) for name, value in baseline_states.items()])
            if (baseline.get('result') or {}).get('android_frame_scope'):
                baseline_data['scheduler_accounting']=('main_thread_time' if 'frame_display_states_ns' in baseline_result
                                                       else 'joint_thread_time')
                baseline_data['scheduler_threads']=_scheduler_threads(baseline)
            if (baseline.get('scope') or {}).get('platform'):
                baseline_data['platform']=(baseline.get('scope') or {})['platform']
        trace_evidence = _project_frame_trace(finding, hypothesis, target, baseline, interval, primary_rank)
        if trace_evidence:
            from .supply_preview_projection import project_supply_bands
            trace_evidence=dict(trace_evidence,target=project_supply_bands(
                trace_evidence.get('target'),finding,target['analysis_results']))
        from .paired_frame_report import project_difference, project_causes, conclusion_mode
        measurements = project_difference(finding, baseline, trace_evidence) if baseline else []
        differences = project_causes(finding, trace_evidence,
                                     _ordered_difference_causes(finding, profile)) if baseline else []
        mode = conclusion_mode(differences)
        if baseline_data is not None and mode != 'difference':
            baseline_data['analysis_results'] = _saved_frame_conclusions(
                baseline, mechanism_results.get(baseline['observation_id'], []))
        if trace_evidence and baseline and baseline_data:
            trace_evidence['baseline']=project_supply_bands(trace_evidence.get('baseline'),baseline,
                baseline_data.get('analysis_results',[]))
        frames.append(dict(frame_key=finding['observation_id'], **scope, target=target, baseline=baseline_data,
                           **({'oh_frame_diagnosis':finding['oh_frame_diagnosis']}
                              if isinstance(finding.get('oh_frame_diagnosis'),dict) else {}),
                           interval_label=interval.get('interval_label') if interval else None,
                           baseline_match=(dict(matched=bool(baseline),
                                                reason=short_reason if baseline else
                                                ('基线 Trace 采集未覆盖该时段'
                                                 if unmatched_frame_reasons.get(finding['observation_id']) == 'baseline_capture_not_covered'
                                                 else '无可信逐样本配对'),
                                                score=comparison.get('frame_match_score'))
                                           if profile['has_baseline'] else dict(not_applicable=True)),
                           difference_results=differences if mode == 'difference' else [],
                           comparison_measurements=measurements,
                           difference_investigation=(comparison.get('investigation') or {}),
                           conclusion_mode=mode,
                           key_evidence=([dict(rank=primary_rank, root_cause_id=primary.get('root_cause_id','unknown'),
                                               root_cause_scope=primary.get('root_cause_scope','unresolved'),
                                               high_load_threads=high_load_threads, io_file=io_other_files,
                                               other_functions=other_functions)]
                                         if primary_rank and (high_load_threads or io_other_files or other_functions) else []),
                           trace_evidence=trace_evidence,
                           content_path_validation=finding.get('content_path_validation') or {},
                           content_paths=finding.get('content_paths') or [],
                           presentation_validation=finding.get('presentation_validation') or {},
                           comparison_summary='', comparison_evidence=[]))
        if 'work_measurement_comparison' in comparison or '_saved_work_comparison_lookup' in profile:
            from .paired_frame_report import saved_frame_work_comparison
            frames[-1]['work_measurement_comparison']=saved_frame_work_comparison(
                finding, comparison, profile.get('_saved_work_comparison_lookup'), baseline=baseline)
        if finding.get('operation_alignment'):
            frames[-1]['operation_alignment']=dict(finding['operation_alignment'])
        if baseline and baseline.get('operation_alignment'):
            frames[-1]['baseline_operation_alignment']=dict(baseline['operation_alignment'])

    present=sum(bool(frame.get('atom_scene_operation')) for frame in frames)
    reasons=defaultdict(int)
    for frame in frames:
        if not frame.get('atom_scene_operation'):
            reasons[(frame.get('operation_alignment') or {}).get('reason','alignment_diagnostic_unavailable')]+=1
    LOG.warning('stage=operation_report frames=%d operation_frames=%d missing_operations=%d reasons=%s',
                len(frames),present,len(frames)-present,dict(reasons))
    return frames


def _project_rs_frame_cards(rs):
    """Reuse saved single-frame projections; RS frames never join UI accounting."""
    # The shared projector selects target rows. These shallow display copies
    # leave saved version sides intact and never establish a comparison.
    rows=[dict(finding,side='target') for frame in rs.get('frames') or []
          for finding in frame.get('findings') or []]
    by_id={row['observation_id']:row for row in rows}
    audit={}
    explanations=_saved_frame_explanations(rows,eligible_ids=set(by_id),audit_out=audit)
    projected_by_id={card['frame_key']:card for card in _project_frames(
        rows,by_id,set(by_id),dict(has_baseline=False),{},explanations,audit)} if rows else {}
    cards=[]
    for frame in rs.get('frames') or []:
        stages=[]
        for finding in frame.get('findings') or []:
            projected=projected_by_id[finding['observation_id']]
            role=finding.get('frame_role') or (finding.get('scope') or {}).get('frame_role')
            projected['stage_label']='RS 主线程' if role=='rs_main' else 'RS 渲染'
            projected['target']['duration_label']='阶段耗时'
            cycle=frame.get('vsync_id')
            projected['target']['frame_display_name']='RS 帧 '+(str(cycle) if cycle is not None else '身份未知')
            projected['target']['scheduler_threads']=[dict(role=role,thread_id=finding.get('thread_id'),
                available=bool(projected['target'].get('metrics')),metrics=projected['target'].get('metrics') or [])]
            trace_window=(projected.get('trace_evidence') or {}).get('target')
            if isinstance(trace_window,dict):
                projected['trace_evidence']=dict(projected['trace_evidence'],target=dict(trace_window,
                    main_thread_label='RS 主线程' if role=='rs_main' else 'RS 渲染线程'))
            stages.append(projected)
        investigated={(f.get('thread_id'),f.get('start_ns'),f.get('end_ns')) for f in frame.get('findings') or []}
        # Preserve every observed abnormal stage, including a partly investigated frame.
        stages.extend(dict(stage_label='RS 主线程' if stage.get('role')=='rs_main' else 'RS 渲染',
                target=dict(function_name=stage.get('stage_name'),
                    frame_duration_ms=(stage.get('duration_ns') or 0)/1e6,duration_label='阶段耗时',
                    analysis_results=[dict(root_cause='取证未完成',evidence='保留已检测到的 RS 丢帧。')]))
                for stage in frame.get('stages') or [] if stage.get('anomaly') and
                (stage.get('thread_id'),stage.get('start_ns'),stage.get('end_ns')) not in investigated)
        if not stages:
            stages=[dict(stage_label='RS 帧',target=dict(analysis_results=[dict(root_cause='取证未完成')]))]
        longest=max(stages,key=lambda s:s['target'].get('frame_duration_ms',0))
        target=dict(longest['target'])
        target['analysis_results']=[cause for stage in stages for cause in stage['target'].get('analysis_results',[])]
        cycle=frame.get('vsync_id')
        target['frame_display_name']='RS 帧 '+(str(cycle) if cycle is not None else '身份未知')
        cards.append(dict(frame_key=frame.get('frame_id'),frame_domain='rs',
            source_id=frame.get('source_id'),side=frame.get('side'),app_name='RenderService',
            test_scene_name=longest.get('test_scene_name',''),
            atom_scene_operation=longest.get('atom_scene_operation',''),target=target,rs_stages=stages,
            version_label='基线版本' if frame.get('side')=='baseline' else '目标版本',
            baseline_match=dict(not_applicable=True),
            # Outer card only needs a presence flag for filtering and its badge;
            # each stage owns its bounded evidence instead of serializing it twice.
            trace_evidence=any(s.get('trace_evidence') for s in stages)))
    return cards


def _project_group_cases(groups, by_id, formal_ids, ledgers, impact_total, comparison_summary):
    """Project saved validation groups without the paused advice payload."""
    issues = []
    issue_entries = []
    progressive = []
    applications = defaultdict(lambda: [0, 0])
    for group in groups:
        rows = [by_id[x] for x in group.get('members', []) if x in by_id]
        if not rows:
            continue
        representative = rows[0]
        scope = _scope(representative)
        phase = representative.get('startup_phase') if representative.get(
            'metric_kind') == 'startup' else None
        hypothesis = _display_hypothesis(representative)
        title = (_hypothesis_title(hypothesis) if not phase else
                 str(phase)+' · '+_hypothesis_title(hypothesis))
        group_kinds = {row.get('metric_kind') for row in rows}
        group_kind = next(iter(group_kinds)) if len(group_kinds) == 1 else 'mixed'
        affected = int(round(group.get('affected_metric_count')
                             or group.get('independent_observations') or 0))
        if affected < 1:
            affected = group.get('independent_observations', 1)
        kind_ledger = ledgers.get('by_metric_kind', {}).get(group_kind, {})
        group_total = (kind_ledger.get('target_samples', 0) if group_kind == 'startup' else
                       kind_ledger.get('target', impact_total) if group_kind == 'jank' else impact_total)
        ratio = round(affected/max(1, _number(group_total, impact_total))*100, 1)
        location = dict(app_name=scope['app_name'] or '全部数据', test_scene_name=scope['test_scene_name'] or '未提供用例',
                        atom_scene_operation=scope['atom_scene_operation'] or '未提供操作', affected_frames=affected)
        detail = _hypothesis_detail(hypothesis)
        issue_id = group['id']
        representatives = group.get('members', [])[:3]
        issues.append(dict(issue_id=issue_id, app_name=location['app_name'], test_scene_name=location['test_scene_name'],
                           atom_scene_operation=location['atom_scene_operation'], root_cause=title, owner_domain='待确认',
                           affected_frames=affected, total_frame_ratio=ratio, evidence_summary=detail,
                           representative_frame_keys=representatives))
        issue_entries.append((issues[-1],rows,_number(group_total,impact_total)))
        status = ('confirmed' if group.get('id') in formal_ids else 'suspected')
        # Mechanism support proves affected membership, not intervention yield.
        impact = (dict(affected_samples=affected, expected_benefit_samples=None,
                       exact=status == 'confirmed', unit_label='次启动')
                  if group_kind == 'startup' else
                  dict(affected_jank_frames=affected, affected_frames=affected,
                       expected_benefit_frames=None, exact=status == 'confirmed',
                       unit_label='帧' if group_kind == 'jank' else '个观测'))
        progressive.append(dict(id=group['id'], title=title, status=status, scope=scope,
                                what=title, why=detail,
                                action='',
                                impact=impact,
                                comparison=comparison_summary,
                                reproduction=dict(label='%d 个独立来源' % group.get('independent_sources', 0))))
        applications[location['app_name']][0] += affected
    from .report_issue_projection import merge_named_issues
    return GroupCases(merge_named_issues(issue_entries), progressive, applications)


def _aggregate_frame_causes(frames, by_id, target_total, eligible_ids=None):
    """Count supported conclusions, ignoring volatile numbers in identity."""
    from ..report_cause_identity import cause_cluster_key
    core = []
    root_distribution = []
    # Numeric instance values do not identify separate root mechanisms.
    # Retain the first original title and count unique actual frame members;
    # group-level extrapolation must not change the denominator.
    frame_causes = {}
    for frame in frames.iter_summaries() if hasattr(frames,'iter_summaries') else frames:
        finding = by_id.get(frame['frame_key'])
        if eligible_ids is not None and frame['frame_key'] not in eligible_ids:continue
        if not finding:
            continue
        hypothesis = _display_hypothesis(finding)
        title = frame['target']['root_cause']
        if hypothesis.get('status') != 'supported' or title == '原因待确认':
            continue
        bucket = frame_causes.setdefault(cause_cluster_key(title), dict(title=title, frames=set(), locations=[], categories=set(),
                                                     summary=_hypothesis_detail(hypothesis)))
        if frame['frame_key'] in bucket['frames']:
            continue
        bucket['frames'].add(frame['frame_key'])
        scope = _scope(finding)
        bucket['locations'].append(dict(app_name=scope['app_name'] or '全部数据',
                                        test_scene_name=scope['test_scene_name'] or '未提供用例',
                                        atom_scene_operation=scope['atom_scene_operation'] or '未提供操作', affected_frames=1))
        bucket['categories'].add(hypothesis.get('mechanism', 'unknown'))
    for bucket in frame_causes.values():
        title = bucket['title']
        affected = len(bucket['frames'])
        location = bucket['locations'][0]
        ratio = round(affected/max(1, _number(target_total))*100, 1)
        core.append(dict(root_cause=title, perfsage_categories=sorted(bucket['categories']),
                         summary=bucket['summary'], main_app_name=location['app_name'],
                         main_test_scene_name=location['test_scene_name'],
                         main_atom_scene_operation=location['atom_scene_operation'], affected_frames=affected,
                         total_frame_ratio=ratio, main_atom_operations=bucket['locations']))
        root_distribution.append(
            dict(root_cause=title, affected_frames=affected, total_frame_ratio=ratio))
    return FrameCauseSummary(core, root_distribution)


def _project_pattern_cases(patterns, impact_attribution, pattern_impact_attribution, has_baseline, comparison_summary):
    """Project population phenomena with stable ordering and scope deduplication."""
    pattern_cases = []
    seen_patterns = set()
    attribution_by_signature = {row.get('signature_key'): row
                                for row in impact_attribution.get('problems', []) if row.get('signature_key')}
    pattern_attribution = {row.get('pattern_id'): row
                           for row in pattern_impact_attribution.get('patterns', []) if row.get('pattern_id')}
    for pattern in sorted(patterns,
                          key=lambda row: -_number(row.get('affected_frames'))):
        if pattern.get('reportable') is not True or pattern.get('kind') == 'repeated_root_cause':
            continue
        scope = _scope(dict(scope=pattern.get('scope') or {}))
        affected = int(_number(pattern.get('affected_frames')))
        population = max(1, int(_number(pattern.get('population_frames'), affected)))
        attribution = (pattern_attribution.get(pattern.get('id')) or
                       attribution_by_signature.get((pattern.get('evidence') or {}).get('signature_key')))
        detail = _pattern_detail(pattern, attribution, has_baseline)
        location = dict(
            app_name=scope['app_name'] or '全部数据', test_scene_name=scope['test_scene_name'] or '未提供用例',
            atom_scene_operation=scope['atom_scene_operation'] or '未提供操作', affected_frames=affected)
        ratio = round(affected/population*100, 1)
        title = _pattern_title(pattern, has_baseline)
        # Distinct frame-phase buckets may produce the same user-facing finding.
        # Show the strongest validated instance once, retaining full candidates
        # in the native analysis result for audit.
        pattern_key = (tuple(sorted(scope.items())), title)
        if pattern_key in seen_patterns:
            continue
        seen_patterns.add(pattern_key)
        case = dict(id=pattern['id'], title=title, status='observation', scope=scope, what=title, why=detail, action='',
                    result_type='phenomenon', pattern_kind=pattern.get('kind'),
                    impact=dict(affected_jank_frames=affected, affected_frames=affected,
                                expected_benefit_frames=None, exact=False, unit_label='帧'),
                    comparison=comparison_summary,
                    reproduction=dict(label='%d/%d帧' % (affected, population)))
        pattern_cases.append(case)
    return pattern_cases


def _aggregate_applications(metrics, findings, metric_kind, applications):
    """Aggregate metric counts, retaining the legacy finding fallback."""
    application_metrics = defaultdict(lambda: [0, 0])
    inferred_metric_apps = {}
    for finding in findings:
        if finding.get('metric_id') and _scope(finding)['app_name']:
            inferred_metric_apps.setdefault(finding['metric_id'], _scope(finding)['app_name'])
    for metric in metrics:
        scope = _scope(dict(scope=metric.get('scope', {})))
        app_name = scope['app_name'] or inferred_metric_apps.get(metric.get('metric_id'))
        if not app_name:
            continue
        if metric.get('metric_kind') != metric_kind:
            continue
        value = (1 if metric.get('metric_kind') == 'startup' else _number(metric.get('count')))
        application_metrics[app_name][0 if metric.get('side') == 'target' else 1] += value
    if not application_metrics:
        seen = set()
        for finding in findings:
            if finding.get('metric_kind') != metric_kind:
                continue
            app_name = _scope(finding)['app_name']
            identity = finding.get('metric_id') or finding.get('observation_id')
            key = (finding.get('side'), app_name, identity)
            if not app_name or key in seen:
                continue
            seen.add(key)
            value = 1 if metric_kind == 'startup' else _number(finding.get('count'), 1)
            application_metrics[app_name][0 if finding.get('side') == 'target' else 1] += value
    distribution_source = application_metrics or applications
    application_distribution = [dict(app_name=name, target_count=values[0], baseline_count=values[1])
                                for name, values in sorted(distribution_source.items(), key=lambda item:(-item[1][0], item[0]))]
    return application_distribution


def _count_explained_jank(groups, by_id):
    """Count each supported target metric once across selected groups."""
    explained_metrics = {}
    for group in groups:
        for identity in group.get('members', []):
            finding = by_id.get(identity)
            if (finding and finding.get('side') == 'target' and finding.get('metric_kind') == 'jank' and
                    finding.get('metric_id')):
                explained_metrics[finding['metric_id']] = _number(finding.get('count'))
    explained_jank = sum(explained_metrics.values())
    return explained_jank


def _project_global_attribution(impact_attribution, validation, target_total, has_baseline):
    """Project attribution accounting and validated median impacts."""
    attribution = dict(impact_attribution)
    attribution_total = int(_number(attribution.get('target_jank_frames'), target_total))
    attribution_explained = int(_number(attribution.get('explained_union_frames')))
    attribution_unexplained = int(_number(attribution.get('unexplained_frames'),
                                          max(0, attribution_total-attribution_explained)))
    supported_impacts = defaultdict(list)
    for row in validation.get('matrix', []):
        if row.get('status') == 'supported' and _number(row.get('impact_duration_ns')) > 0:
            supported_impacts[row.get('hypothesis_id')].append(
                _number(row.get('impact_duration_ns')))

    def attribution_impact_ms(row):
        value = _number(row.get('median_impact_ns'))
        if value <= 0 and supported_impacts.get(row.get('hypothesis_id')):
            value = median(supported_impacts[row.get('hypothesis_id')])
        return round(value/1e6, 2)

    global_attribution = dict(
        target_jank_frames=attribution_total,
        explained_union_frames=attribution_explained,
        unexplained_frames=attribution_unexplained,
        coverage_ratio=round(attribution_explained/max(1, attribution_total)*100, 1),
        accounting_complete=bool(attribution.get('accounting_complete')),
        has_baseline=has_baseline,
        problems=[dict(
            title=row.get('title') or row.get('mechanism') or '未命名问题',
            mechanism=row.get('mechanism') or '',
            target_affected_frames=int(_number(row.get('target_affected_frames'))),
            baseline_affected_frames=int(_number(row.get('baseline_affected_frames'))),
            new_frames=int(_number(row.get('new_frames'))),
            persistent_frames=int(_number(row.get('persistent_frames'))),
            improved_frames=int(_number(row.get('improved_frames'))),
            unmatched_frames=int(_number(row.get('unmatched_frames'))),
            typical_impact_ms=attribution_impact_ms(row),
            **{key:row[key] for key in ('unknown_transition_frames','unknown_improvement_frames')
               if key in row},
        ) for row in attribution.get('problems', [])],
    )
    return global_attribution


def _aggregate_application_validation(findings):
    """Count each target observation once for application coverage."""
    from ..analysis.statistical_projection import project_integer_groups
    def records():
        for finding in findings:
            if finding.get('side') != 'target' or finding.get('metric_kind') != 'jank':
                continue
            app_name = _scope(finding).get('app_name') or '全部数据'
            count = int(_number(finding.get('count'), 1))
            hypothesis = _display_hypothesis(finding)
            located = hypothesis.get('status') == 'supported' and _hypothesis_title(hypothesis) != '原因待确认'
            yield app_name, finding.get('observation_id'), (count, count if located else 0, 0 if located else count)
    return {name:dict(zip(('target_jank_frames','explained_target_frames','unexplained_target_frames'), values))
            for name, values in project_integer_groups(records(), dedup_scope=1)}


def _project_pending_cases(all_groups, groups, by_id):
    """Retain unpresented unresolved groups in the compatibility view."""
    pending_compat = []
    presented = {identity for group in groups for identity in group.get('members', [])}
    for group in all_groups:
        pending = [identity for identity in group.get('members', [])
                   if identity not in presented and identity in by_id and
                   _display_hypothesis(by_id[identity]).get('status') != 'supported']
        if not pending:
            continue
        scope = _scope(by_id[pending[0]])
        pending_compat.append(dict(id=group.get('id'), title='原因待确认', status='observation', scope=scope,
                                   what='原因待确认', why='', action='', impact=dict(affected_jank_frames=0, affected_frames=0,
                                                                                expected_benefit_frames=None, exact=False, unit_label='帧'), comparison={}, reproduction={}))
    return pending_compat


def _assemble_report(*, result, profile, comparison_summary, totals: ReportTotals,
                     frames, group_cases: GroupCases, roots: FrameCauseSummary,
                     pattern_cases, accounting: ReportAccounting, pending_compat, work_measurements=None):
    """Assemble the established pages from already projected sections."""
    progressive = group_cases.progressive
    has_baseline = profile['has_baseline']
    delta = totals.target - totals.baseline if has_baseline else None
    compact=frames.iter_summaries if hasattr(frames,'iter_summaries') else lambda:iter(frames)
    matched = sum(bool(row['baseline_match'].get('matched')) for row in compact()) if has_baseline else 0
    unmatched = sum(not row['baseline_match'].get('matched') for row in compact()) if has_baseline else 0
    frame_overview = dict(
        comparison_enabled=has_baseline, target_frame_count=len(frames),
        matched_frame_count=matched, unmatched_frame_count=unmatched,
        match_ratio=round(matched / max(1, len(frames)) * 100, 1) if has_baseline else 0,
        unmatched_ratio=round(unmatched / max(1, len(frames)) * 100, 1) if has_baseline else 0)
    if (result.get('jank_detection') or {}).get('mode')=='jank_event_sync':
        frame_overview['observed_jank_count']=totals.target
    version_comparison = dict(
        target_version_name='目标版本' if has_baseline else '当前数据', baseline_version_name='基线版本',
        target_frame_count=totals.target, baseline_frame_count=totals.baseline,
        frame_count_delta=delta,
        frame_count_delta_ratio=round(delta / max(1, totals.baseline) * 100, 1) if delta is not None else None)
    # Concrete roots appear once; population phenomena belong to the application view.
    views = dict(
        overview=[], root_cause=[row for row in progressive if row.get('result_type') != 'phenomenon'],
        application=[row for row in pattern_cases if row['scope'].get('app_name')
                     and row.get('pattern_kind') != 'repeated_root_cause'],
        test_case=[row for row in progressive if row['scope'].get('test_scene_name')],
        operation=[row for row in progressive if row['scope'].get('atom_scene_operation')] if has_baseline else [])
    validation = result.get('hypothesis_validation') or {}
    coverage = dict(
        result.get('coverage') or {}, fragment_inventory=result.get('fragment_inventory') or {},
        population_discovery=result.get('population_discovery') or {},
        frame_diagnosis_by_application=dict(accounting.validation_by_application),
        hypothesis_validation=dict(
            target_jank_frames=validation.get('target_jank_frames', 0),
            explained_target_frames=validation.get('explained_target_frames', 0),
            unexplained_target_frames=len(validation.get('unexplained_target_observation_ids') or []),
            coverage_ratio=validation.get('coverage_ratio', 0)))
    summary = dict(
        case_count=len(result.get('scope_views', [])), problem_count=totals.group_count,
        metric_kind=profile['metric_kind'],
        target_jank_count=totals.target if profile['metric_kind'] == 'jank' else None,
        target_sample_count=totals.impact, explained_jank_count=accounting.explained_jank,
        unresolved_jank_count=max(0, totals.target - accounting.explained_jank)
        if profile['metric_kind'] == 'jank' else None)
    from .paired_frame_report import project_comparison_measurements
    if work_measurements is None:
        work_measurements = project_comparison_measurements(result)
    return dict(
        **({'comparison_work_measurements': work_measurements} if work_measurements is not None else {}),
        report_layout={key:value for key,value in profile.items() if key not in
            ('_saved_work_comparison_lookup','_saved_work_measurements')}, comparison_audit=comparison_summary,
        cross_scope_mining=dict(
            quality_gate={}, insights=[], frame_insights={}, thresholds={},
            global_attribution=accounting.global_attribution,
            lenses_by_scope=dict(version=[], application=list(result.get('application_resource_lenses') or []),
                                 test_case=[], operation=[])),
        overview=dict(version_comparison=version_comparison, core_issues=roots.core,
                      root_cause_distribution=roots.distribution,
                      application_distribution=accounting.application_distribution,
                      issue_list=group_cases.issues),
        frame=dict(overview=frame_overview, items=frames),
        solutions=dict(overview=[], root_cause=[], application=[], test_case=[], operation=[], frame={}),
        progressive_diagnosis=dict(
            schema_version='progressive_diagnosis/0.1', mode='unified',
            issue_cases=progressive + pending_compat, scope_views=views,
            cross_frame_patterns=pattern_cases, analysis_coverage=coverage, summary=summary))


def _saved_frame_explanations(findings,*,eligible_ids,audit_out,native_required=False):
    """Read persisted decisions; missing legacy supplements are not new causes."""
    causes={}
    for row in findings:
        identity=row['observation_id']
        if identity not in eligible_ids:continue
        saved=row.get('native_frame_explanations')
        if not isinstance(saved,list):
            if native_required:raise ValueError('native result omitted saved frame explanations: '+identity)
            causes[identity]=[]
            if not isinstance((row.get('window_evidence') or {}).get('explanations'),list):
                audit_out[identity]=[dict(status='not_checked',reason='saved_supplementary_explanations_unavailable',
                    explanation='旧结果未保存补充解释；仅展示已保存结论，未重新调查。')]
        else:
            causes[identity]=saved
            audit_out[identity]=row.get('native_frame_explanation_audit') or []
    return causes


def adapt(result, *, explanation_source: Optional[FrameExplanationSource] = None, frame_projector=None):
    """Compose report projections without changing the native analysis."""
    from .report_io_projection import project_io_files
    findings = result.get('findings', [])
    io_findings = [project_io_files(row,row) for row in findings]
    if any(projected is not original for projected,original in zip(io_findings,findings)):
        findings = io_findings
    if any(is_llm_candidate(h) for row in findings for key in ('hypotheses','validation_hypotheses')
           for h in row.get(key) or []):
        findings = [separate_llm_candidates(row) for row in findings]
    analysis_findings=findings
    findings = recover_application_labels(findings,result.get('sources') or [],allow_recovery=False)
    by_id = {row['observation_id']: row for row in findings}
    profile = _report_profile(result, findings)
    work_measurements = profile.get('_saved_work_measurements')
    formal_groups = result.get('formal_groups') or []
    groups = formal_groups or [group for group in result.get('groups', [])
                               if group.get('status') == 'supported' and group.get('members')]
    formal_ids = {group.get('id') for group in formal_groups}
    target_total, baseline_total = _overall(result, profile['metric_kind'])
    if profile['metric_kind'] != 'startup':
        target_total = int(round(target_total))
        baseline_total = int(round(baseline_total))
    impact_total = profile.get('impact_total') or target_total
    comparison_summary = _comparison_summary(result, profile['metric_kind'])
    frame_members = {identity for group in result.get(
        'groups', []) for identity in group.get('members', [])}
    frame_members.update(row['observation_id'] for row in findings if row.get('llm_candidates')
                         and (row.get('selection') or {}).get('selected'))
    # Problem-group membership controls explanation/impact admission, not the
    # existence of a detected frame. Keep unknown and ungrouped observations.
    display_members=set(frame_members)
    for row in findings:
        if row.get('side')!='target' or row.get('metric_kind')!='jank':continue
        scope=row.get('scope') or {}
        timeline=(row.get('result') or {}).get('frame_timeline') or row.get('frame_timeline') or {}
        linked=(timeline.get('status')=='frame_linked' and any(
            link.get('thread_id')==row.get('thread_id') and
            min(link.get('end_ns',0),row.get('end_ns',0))>
            max(link.get('start_ns',0),row.get('start_ns',0))
            for link in timeline.get('frame_links') or []))
        if (scope.get('do_frame_vsync_id') is not None or
                (scope.get('platform') in ('harmony','openharmony') and _frame_vsync(row) is not None) or
                scope.get('frame_association') in
                ('do_frame_ancestor','unique_same_thread_containing_do_frame','receive_vsync_ancestor') or linked):
            display_members.add(row['observation_id'])
    unmatched_frame_reasons = {row['target_observation_id']: row.get('reason')
                               for row in ((result.get('comparison_contract') or {}).get('frame_matching') or {}).get('rows', [])
                               if row.get('status') == 'unmatched' and row.get('target_observation_id')}
    explanation_audit = {}
    native_decisions=(result.get('analysis_execution_contract')=='native-complete-unit/1'
        or result.get('schema')=='native-analysis-unit-analysis/1'
        or ('unit_count' in result and 'receipt_index' in result))
    if explanation_source is None:
        def saved_explanations(rows, *, eligible_ids, audit_out):
            return _saved_frame_explanations(rows,eligible_ids=eligible_ids,audit_out=audit_out,
                native_required=native_decisions)
        source=saved_explanations
    else:source=explanation_source
    kwargs=dict(eligible_ids=frame_members,audit_out=explanation_audit)
    if frame_projector is None:
        mechanism_results = source(analysis_findings, **kwargs)
        frames = _project_frames(findings, by_id, display_members, profile, unmatched_frame_reasons,
                                mechanism_results, explanation_audit)
        from ..trace_thread_names import display_thread_name
        from .trace_display_names import pending_name_refs
        names={}
        for path,refs in pending_name_refs(frames,by_id,result.get('sources') or []).items():
            names[path]={tid:display_thread_name(None,tid) for tid,_ in refs}
        resolve_frame_trace_names(frames, by_id, result.get('sources') or [],names,allow_recovery=False)
    else:
        frames=frame_projector(findings,by_id,display_members,profile,unmatched_frame_reasons,kwargs.get('marker_history'))
    group_cases = _project_group_cases(
        groups, by_id, formal_ids, result.get('ledgers', {}), impact_total, comparison_summary)
    roots = _aggregate_frame_causes(frames, by_id, target_total, eligible_ids=frame_members)
    pattern_cases = _project_pattern_cases(result.get('cross_frame_patterns', []),
                                           result.get('impact_attribution') or {}, result.get(
                                               'pattern_impact_attribution') or {},
                                           profile['has_baseline'], comparison_summary)
    group_cases.progressive.sort(key=lambda row: (-_number((row.get('impact') or {}).get('affected_jank_frames'),
                                                           (row.get('impact') or {}).get('affected_samples', 0)), row.get('title', '')))
    roots.core.sort(key=lambda row: (-_number(row.get('affected_frames')),
                                     row.get('root_cause', '')))
    group_cases.issues.sort(
        key=lambda row: (-_number(row.get('affected_frames')), row.get('root_cause', '')))
    application_distribution = _aggregate_applications(
        result.get('metrics', []), findings, profile['metric_kind'], group_cases.applications)
    if profile['metric_kind']=='jank':
        application_distribution=[row for row in application_distribution
                                  if row['target_count']>0 or row['baseline_count']>0]
    explained_jank = _count_explained_jank(groups, by_id)
    global_attribution = _project_global_attribution(result.get('impact_attribution') or {},
                                                     result.get('hypothesis_validation') or {}, target_total, profile['has_baseline'])
    validation_by_application = _aggregate_application_validation(findings)
    pending_compat = _project_pending_cases(result.get('groups', []), groups, by_id)
    totals = ReportTotals(target_total, baseline_total, impact_total, len(groups))
    accounting = ReportAccounting(application_distribution, explained_jank,
                                  global_attribution, validation_by_application)
    report = _assemble_report(result=result, profile=profile, comparison_summary=comparison_summary,
                            totals=totals, frames=frames, group_cases=group_cases, roots=roots, pattern_cases=pattern_cases,
                            accounting=accounting, pending_compat=pending_compat, work_measurements=work_measurements)
    if profile['metric_kind']=='jank' and profile.get('problem_overview_enabled'):
        from .problem_overview import aggregate
        displayed_first=profile.get('overview_conclusion_basis')=='displayed_first_conclusion'
        core,distribution=aggregate(frames,by_id,target_total,displayed_first=displayed_first)
        report['overview']['primary_core_issues']=report['overview']['core_issues']
        report['overview']['primary_root_cause_distribution']=report['overview']['root_cause_distribution']
        report['overview']['core_issues']=core
        report['overview']['root_cause_distribution']=distribution
        report['overview']['problem_aggregation_basis']='displayed_first_conclusion' if displayed_first else 'frame_primary_conclusion'
        report['overview']['problem_aggregation_version']='supported-mechanism-overview/1'
    if profile['metric_kind']=='jank':
        from .page_distribution import page_distribution
        pages=page_distribution(result.get('metrics') or [],findings)
        if pages:
            report['overview']['page_distribution']=pages
            report['overview']['page_coverage']=dict(
                target_count=sum(row['target_count'] for row in pages),
                baseline_count=sum(row['baseline_count'] for row in pages))
    pruning=result.get('analysis_pruning') or {}
    if pruning.get('baseline_statistics_scope')=='admitted_target_problem_scopes':
        comparison=report['overview']['version_comparison']
        comparison.update(count_comparison_available=False,
            baseline_statistics_complete=False,
            baseline_analyzed=any(s.get('side')=='baseline' and s.get('status')=='observed' for s in result.get('sources',[])),
            frame_count_delta=None,frame_count_delta_ratio=None)
        report['comparison_audit'].update(qualified=False,normalized=None,
            method_label='目标问题范围内对比',statistics_scope='target_problem_scopes')
    from .application_checks import application_checks
    checks=application_checks(result)
    if checks:report['overview']['application_checks']=checks
    rs=result.get('oh_rs_analysis')
    if isinstance(rs,dict) and rs.get('frames'):
        # Project saved native results only; keep the original UI population.
        report['oh_rs_analysis']=dict(inventory=rs.get('inventory') or {},
            cards=_project_rs_frame_cards(rs))
    if result.get('analysis_mode')=='single_dataset' or result.get('operation_page_enabled') is False:
        report['operation_page_enabled']=False
        report['report_layout']['pages']=[page for page in report['report_layout']['pages'] if page!='operation']
        report['report_layout']['show_operation_distribution']=False
    return report
