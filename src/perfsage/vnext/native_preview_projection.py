"""Report formatting of bounded native facts; no queries or causal decisions."""
from copy import deepcopy
from .external_rows import JsonRows


SELECTION_SCHEMA='native-preview-selection/1'


def shift_preview_event(event,offset):
    """Rebase a copied event and its display-only priority ranges together."""
    event['start_ms']+=offset;event['end_ms']+=offset
    for span in event.get('priority_segments') or []:
        span['start_ms']+=offset;span['end_ms']+=offset


def native_preview_selection(view):
    """Read native membership, without deriving causal threads or relations."""
    if not view or view.get('preview_selection') is None:return None
    selection=view['preview_selection']
    if (not isinstance(selection,dict) or selection.get('schema')!=SELECTION_SCHEMA or
            selection.get('authoritative') is not True or not isinstance(selection.get('source_id'),str) or
            not selection['source_id'] or view.get('source_id') not in (None,'',selection['source_id'])):
        raise ValueError('invalid native preview selection identity')
    for field in ('fixed_thread_ids','causal_thread_ids'):
        if not isinstance(selection.get(field),list) or any(type(tid) is not int or tid<0 for tid in selection[field]):
            raise ValueError('invalid native preview selection threads')
    if not isinstance(selection.get('relation_ids'),list) or any(not isinstance(key,str) or not key for key in selection['relation_ids']):
        raise ValueError('invalid native preview selection relations')
    return selection


def merge_preview_selections(*views,union=False):
    """Keep final-view authority; union only explicitly displayed entries."""
    selections=[selection for view in views if (selection:=native_preview_selection(view)) is not None]
    if not selections:return None
    if not union:return selections[0]
    source=selections[0]['source_id']
    if any(selection['source_id']!=source for selection in selections):
        raise ValueError('cannot merge native preview selections from different sources')
    return dict(schema=SELECTION_SCHEMA,source_id=source,authoritative=True,**{
        field:list(dict.fromkeys(value for selection in selections for value in selection[field]))
        for field in ('fixed_thread_ids','causal_thread_ids','relation_ids')})


def selection_source_matches(view,selection):
    """Uncontracted saved input must prove its own source before merging."""
    if selection is None:return True
    if not view:return False
    own=native_preview_selection(view)
    return (own['source_id'] if own is not None else view.get('source_id'))==selection['source_id']


def _optional_preview_list(view,field,*,objects=False):
    """Null optional display lists are empty; malformed shapes stay errors."""
    rows=view.get(field)
    if rows is None:return []
    if not isinstance(rows,list) or (objects and any(not isinstance(row,dict) for row in rows)):
        raise ValueError('invalid native preview '+field)
    return rows


def enforce_preview_selection(view):
    """Project a new native allowlist; old saved views retain their behavior."""
    selection=native_preview_selection(view)
    if selection is None:return view
    source=selection['source_id']
    allowed={str(tid) for field in ('fixed_thread_ids','causal_thread_ids') for tid in selection[field]}
    relation_ids=set(selection['relation_ids']);tracks=[];event_ids=set()
    for track in view.get('tracks') or []:
        tid=str(track.get('thread_id',track.get('thread_key')))
        if tid not in allowed or str(track.get('source_id') or source)!=source:continue
        events=[event for event in track.get('events') or [] if
            str(event.get('source_id') or source)==source and str(event.get('thread_id',tid))==tid]
        tracks.append(dict(track,events=events));event_ids.update(str(event.get('id')) for event in events)
    relations=[edge for edge in view.get('relations') or [] if str(edge.get('id')) in relation_ids and
        str(edge.get('source_id') or source)==source and
        str(edge.get('source_thread')) in allowed and str(edge.get('target_thread')) in allowed]
    result=dict(view,preview_selection=selection,source_id=source,tracks=tracks,relations=relations,
        relation_display='native_selection_only',event_count=sum(len(track['events']) for track in tracks),
        evidence_relations=[edge['id'] for edge in relations])
    for field in ('evidence_events','selection_events'):
        if field in view:result[field]=[mark for mark in _optional_preview_list(view,field,objects=True) if str(mark.get('id')) in event_ids and
            str(mark.get('source_id') or source)==source and
            (mark.get('thread_id') is None or str(mark['thread_id']) in allowed)]
    if 'selection_relations' in view:
        result['selection_relations']=[key for key in _optional_preview_list(view,'selection_relations') if str(key) in relation_ids]
    if 'evidence_relation_marks' in view:
        result['evidence_relation_marks']=[mark for mark in _optional_preview_list(view,'evidence_relation_marks',objects=True) if
            str(mark.get('id')) in relation_ids and str(mark.get('source_id') or source)==source]
    if 'thread_order' in view:
        keys={str(track.get('thread_key')) for track in tracks}
        result['thread_order']=[key for key in _optional_preview_list(view,'thread_order') if str(key) in keys]
    return result


def _recorded_relation_matches(view,references):
    source=str(view.get('source_id') or '');selected=[];unlocated=0
    for reference in references:
        if str(reference.get('source_id') or source)!=source:continue
        lines=reference.get('source_lines')
        if not lines:
            text=str(reference.get('evidence_id') or '')
            lines=[int(item) for item in text.split(',')] if text and all(
                item.isdigit() for item in text.split(',')) else []
        matches=[edge for edge in view.get('relations') or [] if
            str(edge.get('source_id') or '')==source and edge.get('kind') in ('wakeup','lock_owner','ipc') and
            edge.get('kind')==reference.get('kind') and
            str(edge.get('source_thread'))==str(reference.get('source_thread')) and
            str(edge.get('target_thread'))==str(reference.get('target_thread')) and
            (reference.get('id') is not None and str(edge.get('id'))==str(reference['id']) or
             bool(lines) and tuple(edge.get('source_lines') or [])==tuple(lines))]
        if len(matches)==1:
            if matches[0] not in selected:selected.append(matches[0])
        else:unlocated+=1
    return selected,unlocated


def _saved_root_relations(view,finding,hypothesis):
    if hypothesis.get('status')!='supported' or hypothesis.get('mechanism')!='sleep_dependency':return []
    # Native membership limits which saved edges may be annotated; it does
    # not replace the saved blocker path's ownership by a particular cause.
    view=enforce_preview_selection(view)
    from .legacy_report_adapter import _marked_sleep_wakeup_chain
    # The established projector locates the saved root graph. Never copy its
    # annotation tracks into the original timeline or create a new relation.
    marked=_marked_sleep_wakeup_chain(dict(view,tracks=[track for track in view.get('tracks') or []
        if track.get('kind')=='state']),finding,hypothesis)
    return (marked or {}).get('relations') or []


def select_root_relations(view,details):
    """Select only existing edges referenced by saved supported native roots."""
    if native_preview_selection(view) is not None:
        selected=enforce_preview_selection(view);view.clear();view.update(selected);return
    source=str(view.get('source_id') or '');selected=set();unlocated=0
    for finding in details:
        if not source or str(finding.get('source_id') or '')!=source:continue
        hypotheses=list(finding.get('hypotheses') or [])
        primary=finding.get('primary_conclusion')
        if isinstance(primary,dict) and primary not in hypotheses:hypotheses.insert(0,primary)
        saved=(finding.get('trace_evidence') or {}).get('target') or finding.get('frame_trace_window') or {}
        if str(saved.get('source_id') or source)!=source:saved={}
        for hypothesis in hypotheses:
            if hypothesis.get('status')!='supported':continue
            ids={str(value) for field in ('evidence_relations','selection_relations')
                 for value in saved.get(field) or []}
            references=[edge for edge in saved.get('relations') or [] if str(edge.get('id')) in ids]
            references.extend(_saved_root_relations(view,finding,hypothesis))
            matches,missing=_recorded_relation_matches(view,references)
            selected.update(str(edge['id']) for edge in matches);unlocated+=missing
    view['relation_display']='root_evidence_only'
    view['evidence_relations']=sorted(selected)
    view['unlocated_root_relations']=unlocated


def combine_saved_context(base,supplement):
    """Compose only two already saved same-source intervals; never extend a call."""
    if not supplement:return enforce_preview_selection(base)
    source=str(base.get('source_id') or '')
    if not source or str(supplement.get('source_id') or '')!=source:return enforce_preview_selection(base)
    view=deepcopy(base)
    start=min(base['start_ns'],supplement['start_ns']);end=max(base['end_ns'],supplement['end_ns'])
    tracks={};clips={};relations=[];marks={'evidence_events':[],'selection_events':[]};milestones=[]
    for saved in (supplement,base):
        offset=(saved['start_ns']-start)/1e6
        for original in saved.get('tracks') or []:
            sid=str(original.get('source_id') or saved.get('source_id') or '')
            if sid!=source:continue
            tid=original.get('thread_id',original.get('thread_key'))
            key=(sid,str(tid),original['kind'])
            track=tracks.setdefault(key,dict(original,events=[]))
            for original_event in original.get('events') or []:
                event=deepcopy(original_event)
                shift_preview_event(event,offset)
                for span in event.get('clip_windows') or []:
                    span['start_ms']+=offset;span['end_ms']+=offset
                # Identity and observed clip, not optional provenance fields,
                # determine whether two saved copies draw the same call.
                if original['kind']=='slice' and event.get('id'):
                    namespace=event.get('refkind') or original.get('refkind') or (
                        'thread_function_index' if str(event['id']).startswith('function:') else '')
                    bounds=lambda span:tuple(round(span[field]*1e6) for field in ('start_ms','end_ms'))
                    identity=(key,str(event.get('source_id') or sid),str(event.get('thread_id',tid)),
                        namespace,str(event['id']),bounds(event),
                        tuple(bounds(span) for span in event.get('clip_windows') or []))
                    previous=clips.get(identity)
                    if previous is not None:
                        previous.update({field:value for field,value in event.items()
                                         if value is not None or field not in previous})
                        continue
                    clips[identity]=event
                # Disjoint clips stay separate; never fill an unobserved gap.
                if event not in track['events']:track['events'].append(event)
        for original in saved.get('relations') or []:
            if str(original.get('source_id') or saved.get('source_id') or '')!=source:continue
            edge=dict(original,source_ms=original['source_ms']+offset,target_ms=original['target_ms']+offset)
            if edge not in relations:relations.append(edge)
        for field in marks:
            for original in saved.get(field) or []:
                mark=deepcopy(original)
                for span in mark.get('ranges') or []:
                    span['start_ms']+=offset;span['end_ms']+=offset
                if mark not in marks[field]:marks[field].append(mark)
        for original in saved.get('milestones') or []:
            mark=dict(original,time_ms=original['time_ms']+offset)
            if mark not in milestones:milestones.append(mark)
    view.update(marks);view['milestones']=milestones
    if 'axis_origin_ms' in view:view['axis_origin_ms']=start/1e6
    view.update(start_ns=start,end_ns=end,duration_ms=(end-start)/1e6,
        tracks=list(tracks.values()),relations=relations,
        event_count=sum(len(track['events']) for track in tracks.values()),
        truncated=bool(base.get('truncated') or supplement.get('truncated')))
    if (start,end)!=(base['start_ns'],base['end_ns']):
        view['display_range']=dict(start_ns=start,end_ns=end,basis='composed_saved_context')
    selection=merge_preview_selections(base,supplement)
    if selection is not None:view['preview_selection']=selection
    return enforce_preview_selection(view)


def raw_preview_index(chart):
    """Build one bounded saved-identity index, shared by a window's causes."""
    by_index={};by_call={};by_event={}
    for track in chart.get('tracks') or []:
        if track.get('kind') not in ('slice','state'):continue
        for event in track.get('events') or []:
            namespace=event.get('refkind') or track.get('refkind')
            sid=str(event.get('source_id') or track.get('source_id') or chart.get('source_id') or '')
            tid=event.get('thread_id',track.get('thread_id',track.get('thread_key')))
            # The original native codec used function:<Store index>. Bind its
            # recorded index to source_call_ids only; it is not a SQLite row ID
            # or a scoped work-fact ordinal. Never recover identity by name.
            identity=str(event.get('id') or '')
            legacy=identity[len('function:'):] if identity.startswith('function:') else identity
            if (chart.get('schema') in ('native-frame-trace-window/1','native-frame-preview-facts/1')
                    and not namespace and sid and tid is not None and identity.startswith('function:') and 0<len(legacy)<=19
                    and legacy.isascii() and legacy.isdecimal() and str(int(legacy))==legacy
                    and event.get('source_call_index') is None):
                by_index.setdefault((sid,str(tid),legacy),[]).append(event)
                continue
            if not sid or tid is None or namespace not in ('thread_function_index','sqlite_row_id','state_index'):continue
            by_event.setdefault((sid,str(tid),namespace,str(event.get('id'))),[]).append(event)
            if track.get('kind')!='slice':continue
            if event.get('source_call_index') is not None:
                by_index.setdefault((sid,str(tid),str(event['source_call_index'])),[]).append(event)
            call=event.get('source_row_id') if namespace=='sqlite_row_id' else event.get('source_call_index')
            if call is not None:by_call.setdefault((sid,str(tid),namespace,str(call)),[]).append(event)
    return by_index,by_call,by_event


def mark_raw_preview(chart,finding,hypothesis,causes,primary_rank=1):
    # Marking appends annotations and replaces relation selections. Display
    # naming edits track headers. The projected event facts stay read-only.
    view=dict(chart)
    if chart.get('tracks'):
        view['tracks']=[dict(track) for track in chart['tracks']]
    for field in ('evidence_events','evidence_relation_marks','evidence_relations','evidence_causes'):
        if field in chart:view[field]=list(chart[field])
    view=_mark_raw_view(view,finding,hypothesis,causes,primary_rank)
    return enforce_preview_selection(_final_relation_selection(view,causes))


def _final_relation_selection(view,causes):
    """Consume native edge ownership after the final conclusion list is folded.

    Native membership remains the upper bound. Thread/function facts stay intact;
    no wake search, root decision or title/name matching happens here.
    """
    covered=[edge for edge in view.get('relations') or [] if 'root_decision_ids' in edge]
    if not covered:return view  # Saved previews without ownership retain their contract.
    for edge in covered:
        ids=edge['root_decision_ids']
        if not isinstance(ids,list) or not ids or any(not isinstance(v,str) or not v for v in ids):
            raise ValueError('invalid native relation root identities')
    source=view.get('source_id');decision_ids=set();references=[];pending=list(causes);seen=set()
    while pending:
        row=pending.pop()
        if not isinstance(row,dict) or id(row) in seen:continue
        seen.add(id(row))
        if row.get('source_id') not in (None,'',source):continue
        for key in ('native_decision_id','id'):
            if isinstance(row.get(key),str) and row[key]:decision_ids.add(row[key])
        references.extend(row.get('trace_relation_refs') or [])
        pending.extend(row.get('merged_explanations') or [])
        native=row.get('state_hypothesis')
        if isinstance(native,dict):pending.append(native)
        child=(row.get('sleep_detail') or {}).get('root_cause')
        if isinstance(child,dict):pending.append(child)
        for chain in row.get('blocking_chain') or []:
            pending.append(chain.get('root_cause'))
            saved=chain.get('result') or {}
            pending.extend(root for root in [saved.get('primary_conclusion')]+list(saved.get('hypotheses') or [])
                           if isinstance(root,dict) and root.get('status')=='supported')
    explicit,_=_recorded_relation_matches(view,references)
    referenced={str(edge['id']) for edge in explicit}
    retained=[edge for edge in view.get('relations') or [] if 'root_decision_ids' not in edge or
              decision_ids.intersection(edge['root_decision_ids']) or str(edge['id']) in referenced]
    ids={str(edge['id']) for edge in retained}
    view['relations']=retained
    for field in ('evidence_relations','selection_relations'):
        if field in view:view[field]=[key for key in view[field] if str(key) in ids]
    if 'evidence_relation_marks' in view:
        view['evidence_relation_marks']=[mark for mark in view['evidence_relation_marks'] if str(mark.get('id')) in ids]
    selection=native_preview_selection(view)
    if selection is not None:
        view['preview_selection']=dict(selection,relation_ids=[key for key in selection['relation_ids'] if str(key) in ids])
    return view


def matches_content_call(event,proof):
    """Check the saved record at a local position, never search by time or name."""
    if (proof.get('identity_status','recorded_function')!='recorded_function' or
            type(proof.get('source_call_index')) is not int or proof['source_call_index']<0 or
            proof.get('refkind') not in ('thread_function_index','sqlite_row_id') or
            event.get('refkind')!=proof['refkind'] or
            event.get('source_call_index')!=proof.get('source_call_index')):
        return False
    line=event.get('source_line')
    if proof.get('refkind')=='sqlite_row_id':
        row=event.get('source_row_id')
        # Older window observations encode the SQLite row in source_line.
        if row is None or proof.get('source_row_id',proof.get('source_line'))!=row:return False
        if event.get('source_line',row)!=row:return False
        line=row
    if proof.get('source_line') is not None and proof['source_line']!=line:return False
    if proof.get('source_end_line') is not None and proof['source_end_line']!=event.get('source_end_line'):return False
    if proof.get('closed') is not None and event.get('closed')!=proof['closed']:return False
    for field in ('start_ns','end_ns'):
        original=event.get('original_'+field)
        if original is not None and original!=proof.get(field):return False
    return True


def _saved_cause_calls(source,finding,cause,by_index,by_call):
    """Resolve saved native identities only; names/times never select a call."""
    matches=[]
    for marker in cause.get('trace_markers') or []:
        ref=marker.get('source_function_ref') or {}
        if not isinstance(ref,dict):continue
        if (ref.get('schema')!='native-work-function-ref/1' or
                ref.get('field')!='native_frame_work_facts.functions' or
                ref.get('source_id')!=source or marker.get('source_id',source)!=source or
                marker.get('thread_id',ref.get('thread_id'))!=ref.get('thread_id') or
                type(ref.get('id')) is not int):continue
        tid=str(ref.get('thread_id'))
        identity=str(ref['id'])
        lines=ref.get('source_lines')
        if lines is None:
            # Older references carry only a Store position, also for SQLite.
            saved=by_index.get((source,tid,identity),[])
        else:
            # unit_frame_work_facts uses row IDs for SQL and Store positions
            # for ftrace/SYS. A coincident local position cannot prove a row.
            if len(lines)!=2:continue
            saved=by_call.get((source,tid,'thread_function_index',identity),[])
            if ref['id']==lines[0]:
                saved=saved+by_call.get((source,tid,'sqlite_row_id',identity),[])
            if len(saved)!=1:continue
            event=saved[0]
            if event.get('source_line',event.get('source_row_id'))!=lines[0]:continue
            if event.get('source_end_line') is not None and event['source_end_line']!=lines[1]:continue
        if len(saved)==1:matches.extend(saved)
    if (cause.get('schema')!='content-submission-summary/1' or
            cause.get('root_cause_id')!='content_submission_observed'):return matches
    if cause.get('presentation_claim') is True:
        for ref in cause.get('presentation_refs') or []:
            if ref.get('source_context')!='containing_native_source' or ref.get('source_id',source)!=source:continue
            saved=by_index.get((source,str(ref.get('thread_id')),str(ref.get('source_call_index'))),[])
            if len(saved)!=1:continue
            event=saved[0]
            if (not matches_content_call(event,ref) or event.get('source_line')!=ref.get('source_line') or
                    event.get('original_start_ns') is None or event.get('original_end_ns') is None):continue
            matches.append(event)
        return matches
    validation=finding.get('content_path_validation') or {}
    if validation.get('schema')!='content-path-validation/1':return matches
    left=cause.get('start_ns');right=cause.get('end_ns')
    if type(left) is not int or type(right) is not int or right<=left:return matches
    for path in validation.get('paths') or []:
        if (path.get('process_id')!=cause.get('process_id') or path.get('path')!=cause.get('path') or
                path.get('source_id',source)!=source or validation.get('source_id',source)!=source):continue
        producer=path.get('producer') or {}
        sid=producer.get('source_id') or (source if producer.get('source_context')=='containing_native_source' else None)
        stamp=producer.get('start_ns');call=producer.get('source_call_index')
        if (sid!=source or producer.get('thread_id')!=cause.get('thread_id') or
                producer.get('identity_status')!='recorded_function' or type(call) is not int or
                type(stamp) is not int or not left<=stamp<right):continue
        if producer.get('refkind')=='sqlite_row_id' and producer.get('source_row_id') is None:continue
        saved=by_index.get((source,str(producer['thread_id']),str(call)),[])
        if len(saved)!=1 or not matches_content_call(saved[0],producer):continue
        matches.extend(saved)
    return matches


def _saved_state_events(view,source,tid,state,intervals):
    """Clip only recorded scheduler states to the verdict's own intervals."""
    matches=[];counts={}
    for track in view.get('tracks') or []:
        if track.get('kind')!='state' or str(track.get('thread_id',track.get('thread_key')))!=str(tid):continue
        for event in track.get('events') or []:
            sid=str(event.get('source_id') or track.get('source_id') or source)
            if sid!=source or str(event.get('thread_id',tid))!=str(tid):continue
            if str(event.get('name') or '').lower()!=state:continue
            key=str(event['id']);counts[key]=counts.get(key,0)+1
            ranges=[]
            for left,right in intervals:
                a=max(event['start_ms'],(left-view['start_ns'])/1e6)
                b=min(event['end_ms'],(right-view['start_ns'])/1e6)
                if a<b:ranges.append(dict(start_ms=a,end_ms=b))
            if ranges:matches.append((dict(event,thread_id=tid),ranges))
    return [(event,ranges) for event,ranges in matches if counts[str(event['id'])]==1]


def _saved_wait_events(view,finding,native,source,by_index):
    """Bind a saved wait verdict to its recorded calls/states, never rerun a rule."""
    if native.get('source_id',source)!=source:return []
    mechanism=native.get('mechanism')
    scope=native.get('scope_identity') or {}
    tid=native.get('thread_id',scope.get('thread_id',finding.get('thread_id')))
    if tid is None:return []
    if mechanism in ('cpu_scheduling_delay','priority_insufficiency','io_blocking'):
        left=scope.get('start_ns',finding.get('start_ns'));right=scope.get('end_ns',finding.get('end_ns'))
        if type(left) is not int or type(right) is not int or right<=left:return []
        state='io' if mechanism=='io_blocking' else 'runnable'
        return _saved_state_events(view,source,tid,state,[(left,right)])
    if mechanism!='lock_contention' or native.get('scheduler_state')!='sleep':return []
    detail=native.get('wait_detail') or {}
    ids=detail.get('source_call_ids')
    if ids is not None:
        return [(events[0],None) for identity in ids
                if len(events:=by_index.get((source,str(tid),str(identity)),[]))==1]
    call=detail.get('source_call') or {}
    if 'source_call_id' in call:
        if call.get('source_id',source)!=source or call.get('thread_id')!=tid:return []
        events=by_index.get((source,str(tid),str(call['source_call_id'])),[])
        if len(events)!=1:return []
        ranges=[dict(start_ms=(span['start_ns']-view['start_ns'])/1e6,
                     end_ms=(span['end_ns']-view['start_ns'])/1e6)
                for span in detail.get('intervals') or []]
        return [(events[0],ranges or None)]
    # Older saved verdicts record a caller and exact wait intervals instead of
    # call IDs. Decode saved native function facts using the existing C++ ART
    # decoder, then bind their Store IDs; never select a rendered call by name.
    caller=detail.get('caller');intervals=detail.get('intervals') or []
    if not caller or caller=='Java' or not intervals:return []
    calls=[row for row in (finding.get('native_frame_work_facts') or {}).get('functions') or []
           if type(row.get('id')) is int and str(row.get('thread_id',tid))==str(tid)
           and row.get('source_id',source)==source and type(row.get('start_ns')) is int
           and type(row.get('end_ns')) is int and any(
               type(span.get('start_ns')) is int and type(span.get('end_ns')) is int
               and min(row['end_ns'],span['end_ns'])>max(row['start_ns'],span['start_ns'])
               for span in intervals)]
    from ..analysis.lock_owners import java_lock_events
    matches=[]
    for call in calls:
        decoded=java_lock_events([call])
        if not decoded or decoded[0]['lock_kind']!='java_monitor':continue
        if '('+caller+')' not in (decoded[0].get('blocking_from') or ''):continue
        events=by_index.get((source,str(tid),str(call['id'])),[])
        if len(events)==1:matches.append((events[0],None))
    return matches


def _mark_raw_view(view,finding,hypothesis,causes,primary_rank=1,index=None):
    """Highlight saved native call identities; the raw timeline stays intact.

    source_call_ids are Store indices, including SQLite. Native raw function
    rows use their declared refkind (SQLite row IDs or thread-local indices).
    Never match names/times to choose an individual call or copy scoped events.
    """
    source=str(finding.get('source_id') or '')
    if not source or str(view.get('source_id') or source)!=source:return view
    by_index,by_call,by_event=index or raw_preview_index(view)
    groups=(finding.get('result') or {}).get('functions') or []
    raw=(finding.get('native_frame_work_facts') or {}).get('functions') or []
    for cause in causes:
        rank=cause.get('rank',1);title=cause.get('root_cause') or ''
        if not title:continue
        native=cause.get('state_hypothesis') or (hypothesis if rank==primary_rank else {})
        name=cause.get('primary_function') or native.get('function')
        matches=[];ref_ranges={}
        aliases=[row for row in cause.get('merged_explanations') or [] if row.get('lock_group')]
        explicit=[ref for row in (cause,*aliases) for ref in row.get('trace_event_refs') or []]
        saved_refs=any('source_function_ref' in marker for marker in cause.get('trace_markers') or []) or cause.get('schema')=='content-submission-summary/1'
        # Grouped function names need not match any raw slice. Each source
        # reference owns only its own clipped span, including renderer calls.
        if not explicit and not saved_refs:
            for marker in cause.get('primary_function_markers') or []:
                if 'source_call_id' not in marker:continue
                saved_refs=True
                if marker.get('source_id')!=source or type(marker['source_call_id']) is not int:continue
                tid=marker.get('thread_id')
                saved=by_index.get((source,str(tid),str(marker['source_call_id'])),[])
                if len(saved)!=1:continue
                event=saved[0]
                key=(source,str(tid),event.get('refkind'),str(event['id']))
                if key not in ref_ranges:
                    matches.append(event)
                    ref_ranges[key]=[]
                ref_ranges[key].append(dict(start_ms=(marker['start_ns']-view['start_ns'])/1e6,
                                            end_ms=(marker['end_ns']-view['start_ns'])/1e6))
        for ref in explicit:
            if str(ref.get('source_id') or '')!=source:continue
            key=(str(ref.get('source_id') or ''),str(ref.get('thread_id')),
                 ref.get('refkind'),str(ref.get('id')))
            saved=by_event.get(key,[])
            if len(saved)!=1:continue
            matches.extend(saved)
            if ref.get('start_ns') is not None and ref.get('end_ns') is not None:
                a=max(view['start_ns'],ref['start_ns']);b=min(view['end_ns'],ref['end_ns'])
                if a<b:
                    span=dict(start_ms=(a-view['start_ns'])/1e6,end_ms=(b-view['start_ns'])/1e6,
                              thread_id=ref['thread_id'],source_id=source)
                    if span not in ref_ranges.setdefault(key,[]):ref_ranges[key].append(span)
            if 'ranges' in ref:
                ranges=ref_ranges.setdefault(key,[])
                for span in ref['ranges']:
                    if span not in ranges:ranges.append(deepcopy(span))
        if not explicit:matches.extend(_saved_cause_calls(source,finding,cause,by_index,by_call))
        if not explicit and not saved_refs:
            states={}
            for marker in cause.get('trace_markers') or []:
                if marker.get('marker_type')!='state' or marker.get('source_id',source)!=source:continue
                key=marker['thread_id'],marker['name'].lower()
                states.setdefault(key,[]).append((marker['start_ns'],marker['end_ns']))
            saved_refs=bool(states)
            witnesses=([pair for (tid,state),intervals in states.items()
                        for pair in _saved_state_events(view,source,tid,state,intervals)]
                       if states else _saved_wait_events(view,finding,native,source,by_index))
            for event,ranges in witnesses:
                matches.append(event)
                if ranges is not None:
                    key=(source,str(event.get('thread_id')),event.get('refkind'),str(event['id']))
                    ref_ranges[key]=ranges
        if name and not explicit and not saved_refs:
            # Names select a saved native aggregate; IDs alone locate calls.
            for group in groups:
                if group.get('name')!=name:continue
                tid=group.get('thread_id',finding.get('thread_id'))
                for index in group.get('source_call_ids') or []:
                    saved=by_index.get((source,str(tid),str(index)),[])
                    if len(saved)==1:matches.extend(saved)
            for call in raw:
                if call.get('name')!=name or call.get('id') is None:continue
                tid=call.get('thread_id',finding.get('thread_id'))
                for namespace in ('thread_function_index','sqlite_row_id'):
                    saved=by_call.get((source,str(tid),namespace,str(call['id'])),[])
                    if len(saved)==1:matches.extend(saved)
        spans=[]
        for marker in cause.get('trace_markers') or []:
            if str(marker.get('source_id') or source)!=source:continue
            if marker.get('start_ns') is None or marker.get('end_ns') is None:continue
            left=max(view['start_ns'],marker['start_ns']);right=min(view['end_ns'],marker['end_ns'])
            if right<=left:continue
            span=dict(start_ms=(left-view['start_ns'])/1e6,end_ms=(right-view['start_ns'])/1e6,
                thread_id=marker.get('thread_id',finding.get('thread_id')),source_id=source)
            if span not in spans:spans.append(span)
        observation=(native.get('source')=='window_observation' and
                     native.get('mechanism')=='window_presentation' and
                     native.get('start_ns') is not None and native.get('end_ns') is not None)
        if observation:
            left=max(view['start_ns'],native['start_ns']);right=min(view['end_ns'],native['end_ns'])
            if right>left:
                spans.append(dict(start_ms=(left-view['start_ns'])/1e6,end_ms=(right-view['start_ns'])/1e6,
                    thread_id=native.get('thread_id',view.get('main_thread_key')),source_id=source))
        located=False
        for event in matches:
            marker=dict(id=event['id'],source_id=source,thread_id=event.get('thread_id'),
                refkind=event.get('refkind'),rank=rank,label=title)
            event_key=(source,str(event.get('thread_id')),event.get('refkind'),str(event['id']))
            if event_key in ref_ranges:
                ranges=[dict(start_ms=max(event['start_ms'],span['start_ms']),
                             end_ms=min(event['end_ms'],span['end_ms'])) for span in ref_ranges[event_key]
                        if min(event['end_ms'],span['end_ms'])>max(event['start_ms'],span['start_ms'])]
                if not ranges:continue
                marker['ranges']=ranges
            elif spans:
                ranges=[dict(start_ms=max(event['start_ms'],span['start_ms']),
                             end_ms=min(event['end_ms'],span['end_ms'])) for span in spans
                        if str(span['thread_id'])==str(event.get('thread_id')) and
                        min(event['end_ms'],span['end_ms'])>max(event['start_ms'],span['start_ms'])]
                if not ranges:continue
                marker['ranges']=ranges
            if marker not in view.setdefault('evidence_events',[]):view['evidence_events'].append(marker)
            located=True
        # An existing selected edge is not automatically owned by every cause.
        references=list(cause.get('trace_relation_refs') or _saved_root_relations(view,finding,native))
        for row in aliases:
            references.extend(row.get('trace_relation_refs') or [])
        edges,_=_recorded_relation_matches(view,references)
        for edge in edges:
            marker=dict(id=edge['id'],source_id=source,kind=edge['kind'],
                source_thread=edge['source_thread'],target_thread=edge['target_thread'],rank=rank,label=title)
            if marker not in view.setdefault('evidence_relation_marks',[]):view['evidence_relation_marks'].append(marker)
            if edge['id'] not in view.setdefault('evidence_relations',[]):view['evidence_relations'].append(edge['id'])
            located=True
        entry=dict(rank=rank,title=title)
        if not located:
            if observation and spans:
                entry.update(range_only=True,ranges=spans)
            else:
                entry['unlocated']=True
        causes_view=view.setdefault('evidence_causes',[])
        if entry not in causes_view:causes_view.append(entry)
    return view


def bind_raw_cause_refs(chart,finding,cause,index=None):
    """Carry only located original identities across final window row ordering."""
    if not chart or chart.get('context_kind')!='requested_window_raw_facts':return cause
    clean=dict(chart,evidence_events=[],evidence_relation_marks=[],evidence_causes=[],
               evidence_relations=list(chart.get('evidence_relations') or []))
    hypothesis=cause.get('state_hypothesis') or cause
    marked=_mark_raw_view(clean,finding,hypothesis,[dict(cause,rank=1)],primary_rank=1,index=index)
    result=dict(cause)
    events=[{key:value for key,value in mark.items() if key not in ('rank','label')}
            for mark in marked.get('evidence_events') or []]
    relations=[{key:value for key,value in mark.items() if key not in ('rank','label')}
               for mark in marked.get('evidence_relation_marks') or []]
    if events:result['trace_event_refs']=events
    if relations:result['trace_relation_refs']=relations
    return result


def merge_preview_marks(target, source):
    """Carry recorded evidence into a combined window using its own origin."""
    if not source:return
    selection=merge_preview_selections(target,source)
    if selection is not None and not selection_source_matches(source,selection):return
    if selection is not None and not selection_source_matches(target,selection):
        target.update(tracks=[],relations=[],evidence_events=[],selection_events=[],evidence_relations=[])
    if selection is not None:
        for field in ('evidence_events','evidence_relations'):
            if field in target:target[field]=_optional_preview_list(target,field,objects=field=='evidence_events')
        marks=_optional_preview_list(source,'evidence_events',objects=True)
    else:marks=source.get('evidence_events') or []
    ids={str(mark['id']) for mark in marks}
    offset=(source['start_ns']-target['start_ns'])/1e6
    tracks={(str(t['thread_key']),t['kind']):t for t in target.get('tracks') or []}
    located=set()
    for original in source.get('tracks') or []:
        events=[event for event in original.get('events') or [] if str(event['id']) in ids]
        if not events:continue
        key=(str(original['thread_key']),original['kind'])
        if key not in tracks:
            tracks[key]=dict(original,events=[])
            target.setdefault('tracks',[]).append(tracks[key])
        track=tracks[key]
        for original_event in events:
            event=deepcopy(original_event)
            shift_preview_event(event,offset)
            matches=[saved for saved in track['events'] if saved['id']==event['id'] and
                     abs(saved['start_ms']-event['start_ms'])<1e-6 and
                     abs(saved['end_ms']-event['end_ms'])<1e-6]
            if not matches:track['events'].append(event)
            located.add(str(event['id']))
    for original in marks:
        if str(original['id']) not in located:continue
        mark=deepcopy(original)
        for span in mark.get('ranges') or []:
            span['start_ms']+=offset;span['end_ms']+=offset
        if mark not in target.setdefault('evidence_events',[]):target['evidence_events'].append(mark)
    relations={str(edge.get('id')) for edge in target.get('relations') or []}
    for identity in source.get('evidence_relations') or []:
        if str(identity) in relations and identity not in target.setdefault('evidence_relations',[]):
            target['evidence_relations'].append(identity)
    target['event_count']=sum(len(t.get('events') or []) for t in target.get('tracks') or [])
    selection=merge_preview_selections(target,source)
    if selection is not None:
        target['preview_selection']=selection
        selected=enforce_preview_selection(target);target.clear();target.update(selected)


def preview_window(facts):
    if not isinstance(facts,dict) or facts.get('schema')!='native-frame-preview-facts/1':
        return enforce_preview_selection(facts) if isinstance(facts,dict) else facts
    start=facts['start_ns'];end=facts['end_ns']
    tracks=[]
    for row in facts['tracks']:
        track=dict(row);events=[]
        for item in row['events']:
            event={key:value for key,value in item.items()
                   if key not in ('start_ns','end_ns','duration_ns')}
            event.update(start_ms=(item['start_ns']-start)/1e6,
                         end_ms=(item['end_ns']-start)/1e6,
                         duration_ms=None if item['duration_ns'] is None else item['duration_ns']/1e6)
            if row['kind']=='state':event['name']=event['name'].capitalize()
            if 'priority_segments' in item:
                event['priority_segments']=[dict(segment,
                    start_ms=(segment['start_ns']-start)/1e6,
                    end_ms=(segment['end_ns']-start)/1e6)
                    for segment in item['priority_segments']]
            events.append(event)
        track['events']=events
        if 'omitted_state_ranges' in row:
            track['omitted_state_ranges']=[dict(start_ms=(span['start_ns']-start)/1e6,
                end_ms=(span['end_ns']-start)/1e6) for span in row['omitted_state_ranges']]
        tracks.append(track)
    relations=[]
    for row in facts.get('relations') or []:
        relation={key:value for key,value in row.items() if key not in ('source_ns','target_ns')}
        relation.update(label='sched_wakeup：观测到的唤醒',
                        source_ms=(row['source_ns']-start)/1e6,target_ms=(row['target_ns']-start)/1e6)
        relations.append(relation)
    raw=facts.get('context_kind')=='requested_window_raw_facts'
    return enforce_preview_selection(dict(facts,schema='native-frame-trace-window/1',schema_version='1.0',
        title='所选原始 Trace 区间' if raw else '完整一帧',
        source_kind='fence_window_cohort' if raw else 'vnext_frame_facts',duration_ms=(end-start)/1e6,
        tracks=tracks,relations=relations,
        missing_tracks=[kind for kind in ('slice','state') if not any(t['kind']==kind for t in tracks)]))


class PreviewRows(JsonRows):
    """Invocation-owned findings with previews projected once before spilling.

    Embedded callers may retain this collection and explicitly close it when
    done. Each read decodes an independent mutable row, without pooled aliases.
    """
    def __init__(self,directory=None):
        super().__init__(summary=self._workflow_summary,directory=directory)

    @staticmethod
    def _workflow_summary(row):
        # These four workflow fields are all task_graph/native_limitations
        # consume. Never retain previews, facts or the native cause payload.
        return dict(analysis_depth=row.get('analysis_depth'),
            investigation_plan={'profile':(row.get('investigation_plan') or {}).get('profile')},
            thread_selection={'truncated':row.get('thread_selection',{}).get('truncated')},
            result={'wakeup_source_graph':{'status':row.get('result',{}).get('wakeup_source_graph',{}).get('status')}})

    def workflow_rows(self):
        """Reusable bounded summaries for workflow projection, never evidence."""
        return self._summaries

    def append_row(self,row):
        super().append_row(project_previews(row))


def project_previews(value):
    """Copy only result envelopes that own a preview, leaving facts untouched."""
    if isinstance(value,PreviewRows):return value
    if isinstance(value,list):return [project_previews(row) for row in value]
    if not isinstance(value,dict):return value
    result=dict(value)
    if 'frame_trace_window' in result:
        result['frame_trace_window']=preview_window(result['frame_trace_window'])
    if 'raw_trace_window' in result:
        result['raw_trace_window']=preview_window(result['raw_trace_window'])
    for field in ('result','findings','validation_findings','windows','window_calculations',
                  'details','frame_components','finding'):
        if field in result:result[field]=project_previews(result[field])
    return result
