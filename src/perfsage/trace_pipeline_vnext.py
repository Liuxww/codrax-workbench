"""PerfSage-owned vNext Trace pipeline, independent from provider_v2.

The isolated vNext entry imports this module directly.  Legacy production
entry points remain unchanged and do not depend on it.
"""
from collections import defaultdict, deque
from copy import copy
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from bisect import bisect_right
import heapq
import hashlib
import json
from pathlib import Path
from time import perf_counter

from . import native_trace
from .interval_ops import StateDurationOperator,interval_pairs
from .fact_query_index import FactQueryIndex
from .compact_windows import CompactWindowRecords
from .scheduler_episodes import ClosedEpisodeIndex
from .fact_query import (QueryRuntime, ThreadMeasurements, QueryWindow, EvidencePolicy,
                         CollectedEvidence, EvidenceCollector, IntervalQuery, CompactFactsReader,
                         HydrationPlan, FunctionWindowBatch, CompetitorWindows,
                         WakeupGraphRequest, WakeupGraphQuery)
from typing import Tuple, Callable, Optional
from .local_trace import build_trace_window, attach_relations
from .trace_markers import is_non_stack_marker
from .trace_clock import realtime_sync_point, remember_clock_sync
from .trace_events import relevant_marker_name
from .platform_knowledge import frame_marker_meaning
from .stage_cache_vnext import StageCache
from .analysis.network import network_function_kind, network_state_intervals
from .analysis.explanations import needs_state_intervals, state_rows_in_window
from .analysis.scheduler_patterns import scheduler_transitions

TRACE_FACT_VERSION='trace-facts/18-function-process-identity'
TRACE_QUERY_VERSION='trace-query/24-thread-business-context'
STATES=tuple(native_trace.STATES)
FRAME_TOKENS=('frame','timeline','expected','actual','jank','deadline','vsync','choreographer',
              'render','draw','traversal','measure','layout','present','gpu','surface','compose',
              'uitaskscheduler::flushtask',
              'rsmainthread::processcommand','rsmainthread::docomposition',
              'rsmainthread::calcocclusion')
DEFAULT_FUNCTION_CANDIDATE_POLICY=dict(semantic_version='android-frame-names/1',
    match='contains_any',tokens=list(FRAME_TOKENS))


def validate_function_candidate_policy(value=None):
    policy=dict(DEFAULT_FUNCTION_CANDIDATE_POLICY if value is None else value)
    if policy.get('match')!='contains_any':
        raise ValueError('function candidate policy match must be contains_any')
    version=policy.get('semantic_version')
    tokens=policy.get('tokens')
    if not isinstance(version,str) or not version.strip():
        raise ValueError('function candidate policy semantic_version is required')
    if not isinstance(tokens,list) or not tokens or any(not isinstance(token,str) or not token.strip()
                                                        for token in tokens):
        raise ValueError('function candidate policy tokens must be a nonempty string array')
    policy['semantic_version']=version.strip()
    policy['tokens']=list(dict.fromkeys(token.strip().lower() for token in tokens))
    return policy


def select_function_catalog(catalog,policy=None):
    """Apply an extensible semantic policy to a native numeric/name catalog."""
    policy=validate_function_candidate_policy(policy);tokens=tuple(policy['tokens'])
    return [row['name_offset'] for row in catalog
            if any(token in str(row.get('name') or '').lower() for token in tokens)]


def _reference_competitor_supply(state_rows,windows,frequencies,maximum):
    """Compatibility implementation for small or non-native numeric inputs."""
    covered=0;equivalent=0.0
    by_cpu=defaultdict(list)
    for frequency in frequencies:by_cpu[frequency['cpu']].append(frequency)
    for state in state_rows:
        if state[2]!='running' or len(state)<6:continue
        for window in windows:
            left=max(state[0],window['start_ns']);right=min(state[1],window['end_ns'])
            if right<=left:continue
            for frequency in by_cpu.get(state[5],[]):
                overlap=max(0,min(right,frequency['end_ns'])-max(left,frequency['start_ns']))
                if not overlap or not maximum:continue
                covered+=overlap
                equivalent+=overlap*min(1,max(0,float(frequency['frequency'])/maximum))
    return equivalent,covered


def _project_supply(row,equivalent,covered,maximum):
    running=int(row['running_ns'])
    estimated=int(round(equivalent+max(0,running-covered)))
    return dict(row,equivalent_running_ns=estimated,cpu_load=estimated/1e6,
                frequency_covered_running_ns=covered,frequency_reference=maximum,
                cpu_load_estimation='frequency_ratio_uncovered_unchanged')


def is_frame_like_span(name):
    if frame_marker_meaning(name) is not None:return True
    lower=str(name or '').lower()
    return any(token in lower for token in FRAME_TOKENS)


def frame_phase(name):
    """Classify only a measured pipeline role; never infer frame causality."""
    official=frame_marker_meaning(name)
    if official is not None:return official.phase
    lower=str(name or '').lower()
    if any(token in lower for token in ('vsync','choreographer','doframe')):return 'frame_schedule'
    if any(token in lower for token in ('measure','layout','traversal')):return 'ui_traversal'
    if any(token in lower for token in ('render','draw')):return 'render'
    if any(token in lower for token in ('present','surface','compose')):return 'composition'
    if 'gpu' in lower:return 'gpu'
    return 'frame_related'


def frame_role(name,phase=None):
    lower=(str(name or '')+' '+str(phase or frame_phase(name))).lower()
    if 'expected' in lower:return 'expected'
    if 'actual' in lower:return 'actual'
    if any(token in lower for token in ('jank','miss','deadline')):return 'jank'
    if 'gpu' in lower:return 'gpu'
    if any(token in lower for token in ('render_service','rsuni','rs ','h:render')):return 'render_service'
    if any(token in lower for token in ('choreographer','doframe','traversal','measure','layout')):return 'ui'
    if any(token in lower for token in ('present','surface','compose')):return 'composition'
    return str(phase or 'frame')


def frame_timeline(functions,thread_id,thread_name=''):
    """Build a measured span view; adjacency is explicitly not causality.

    This mirrors the conservative boundary used by Codrax FrameTimeline: only
    complete frame-like spans are included and neighboring spans create a
    temporal-sequence edge, never a dependency claim.
    """
    items=[]
    for row in functions:
        name=str(row.get('name',''))
        # Marker closure and scheduler-state coverage are independent facts.
        # A closed DrawFrame span remains a valid measured stage even when a
        # missing wakeup leaves part of that span's scheduler state unknown.
        if not row.get('marker_complete',row.get('complete')) or not is_frame_like_span(name):continue
        official=frame_marker_meaning(name)
        phase=frame_phase(name)
        role=('render_service' if official and official.subsystem=='render_service'
              else frame_role(name,phase))
        items.append(dict(index=0,thread_id=thread_id,thread_name=thread_name,name=name,role=role,phase=phase,
                          role_authority=dict(kind=('frame_marker_role' if role in ('expected','actual','jank')
                                                   else 'pipeline_stage_role'),
                                              source=('official_marker_semantics' if official else 'trace_span_name_semantics'),
                                              evidence=name,reference=(official.source if official else None)),
                          start_ns=row['start_ns'],end_ns=row['end_ns'],duration_ns=row['end_ns']-row['start_ns'],
                          source_lines=row.get('source_lines',[]),identity_status='partial_no_official_frame_id'))
    items.sort(key=lambda x:(x['start_ns'],x['end_ns'],x['name']))
    flows=[]
    for index,item in enumerate(items,1):item['index']=index
    for left,right in zip(items,items[1:]):
        flows.append(dict(from_index=left['index'],to_index=right['index'],
                          latency_ns=max(0,right['start_ns']-left['end_ns']),
                          relation_kind='temporal_sequence',relation_source='sorted_complete_span_adjacency',
                          causality_conclusion='unproven'))
    return dict(status='observed' if items else 'unsupported',items=items,flows=flows,
                caveats=['frame_deadline_authority_not_provided','refresh_rate_authority_not_provided',
                         'temporal_sequence_does_not_prove_causality'])


def frame_trace_window(raw, thread_id, start_ns, end_ns, functions, *, max_states=180, max_functions=80,
                       dependency_thread_ids=()):
    """Adapt already extracted frame facts to the existing Perfetto-style view.

    No Trace is reopened here.  A bounded selection keeps reports usable for
    large batches; omitted slices are explicitly marked as truncated.
    """
    thread_key=str(thread_id)
    thread_name=raw.get('thread_names',{}).get(thread_key) or thread_key
    states=[]
    for index,row in enumerate(raw.get('states',{}).get(thread_key,[])):
        left,right,state=row[:3]
        if left>=end_ns or right<=start_ns or right<=left:continue
        states.append(dict(id='state:%d' % index,thread_key=thread_key,thread_name=thread_name,
            ts_us=left/1000,dur_us=(right-left)/1000,kind='state',name=str(state).capitalize()))
    states.sort(key=lambda row:row['ts_us'])
    state_count=len(states)
    if state_count>max_states:
        positions=sorted({round(index*(state_count-1)/max(1,max_states-1)) for index in range(max_states)})
        states=[states[index] for index in positions]

    def nested_selection(rows, limit):
        """Keep a visible slice only with its containing parent chain."""
        eligible=[row for row in rows if row.get('end_ns',0)>row.get('start_ns',0)]
        by_id={str(row['id']):row for row in eligible if row.get('id') is not None}
        ranked=sorted(eligible,key=lambda row:(
            -(min(end_ns,row['end_ns'])-max(start_ns,row['start_ns'])),row['start_ns']))
        selected={}
        for row in ranked:
            chain=[];current=row;seen=set();valid=True
            while current is not None:
                identity=str(current.get('id'))
                if identity in seen:
                    valid=False;break
                seen.add(identity);chain.append(current)
                parent=by_id.get(str(current.get('parent_id')))
                if parent is None:break
                if parent['start_ns']>current['start_ns'] or parent['end_ns']<current['end_ns']:
                    # Inconsistent source nesting is not visualized as a child.
                    break
                current=parent
            if not valid:continue
            if len(set(selected).union(str(item.get('id')) for item in chain))>limit:continue
            for item in reversed(chain):selected[str(item.get('id'))]=item
        return list(selected.values())

    candidates=[row for row in functions if row.get('end_ns',0)>row.get('start_ns',0)
                and not is_non_stack_marker(row)]
    function_count=len(candidates)
    if function_count>max_functions:
        candidates=nested_selection(candidates,max_functions)
    by_id={str(row.get('id')):row for row in candidates if row.get('id') is not None}
    def parent_of(row, lookup):
        parent=lookup.get(str(row.get('parent_id')))
        return parent if parent is not None and parent['start_ns']<=row['start_ns'] and parent['end_ns']>=row['end_ns'] else None
    def depth(row):
        result=0;seen=set();parent=parent_of(row,by_id)
        while parent is not None and str(parent.get('id')) not in seen:
            seen.add(str(parent.get('id')));result+=1;parent=parent_of(parent,by_id)
        return min(result,12)
    slices=[dict(id='function:%s' % row.get('id',index),thread_key=thread_key,
        thread_name=thread_name,ts_us=row['start_ns']/1000,
        dur_us=(row['end_ns']-row['start_ns'])/1000,kind='slice',
        name=str(row.get('name') or '未知函数'),depth=depth(row),
        parent_event_id=('function:%s' % parent_of(row,by_id)['id']) if parent_of(row,by_id) else None)
        for index,row in enumerate(candidates)]
    dependency_events=[];dependency_truncated=False
    for dependency_tid in list(dict.fromkeys(str(value) for value in dependency_thread_ids))[:8]:
        if dependency_tid==thread_key:continue
        dependency_name=raw.get('thread_names',{}).get(dependency_tid) or dependency_tid
        state_rows=[row for row in raw.get('states',{}).get(dependency_tid,[])
                    if row[0]<end_ns and row[1]>start_ns and row[1]>row[0]]
        call_rows=[row for row in raw.get('functions',{}).get(dependency_tid,[])
                   if row.get('start_ns',0)<end_ns and row.get('end_ns',0)>start_ns
                   and not is_non_stack_marker(row)]
        dependency_truncated|=len(state_rows)>max_states or len(call_rows)>max_functions
        for index,row in enumerate(state_rows[:max_states]):
            dependency_events.append(dict(id='state:%s:%d' % (dependency_tid,index),
                thread_key=dependency_tid,thread_name=dependency_name,ts_us=row[0]/1000,
                dur_us=(row[1]-row[0])/1000,kind='state',name=str(row[2]).capitalize()))
        selected=nested_selection(call_rows,max_functions)
        by_dependency_id={str(row.get('id')):row for row in selected if row.get('id') is not None}
        for index,row in enumerate(selected):
            child_depth=0;parent=parent_of(row,by_dependency_id);seen=set()
            while parent is not None and str(parent.get('id')) not in seen:
                seen.add(str(parent.get('id')));child_depth+=1;parent=parent_of(parent,by_dependency_id)
            dependency_events.append(dict(id='function:%s:%s' % (dependency_tid,row.get('id',index)),
                thread_key=dependency_tid,thread_name=dependency_name,
                ts_us=row['start_ns']/1000,dur_us=(row['end_ns']-row['start_ns'])/1000,
                kind='slice',name=str(row.get('name') or '未知函数'),depth=min(child_depth,12),
                parent_event_id=('function:%s:%s' % (dependency_tid,parent_of(row,by_dependency_id)['id']))
                    if parent_of(row,by_dependency_id) else None))
    window=build_trace_window(states+slices+dependency_events,start_us=start_ns/1000,end_us=end_ns/1000,
        title=thread_name+'完整一帧',source_kind='vnext_frame_facts',
        max_events=max_states+max_functions+len(dependency_events))
    window['main_thread_key']=thread_key
    # Preserve observed scheduler links even when the primary conclusion is
    # Running/high load. The sleep-specific projector may later select a chain.
    visible={track['thread_key'] for track in window['tracks']}
    relations=[];seen_wakes=set()
    fact_index=raw.get('_fact_query_index')
    for wakee in sorted(visible):
        rows=raw.get('wakes',{}).get(wakee,[])
        if fact_index is not None:
            rows=fact_index.span_rows(('chart_wakes',wakee),rows,int(wakee),start_ns,end_ns,
                threads=lambda row:(int(wakee),),
                bounds=lambda row:(row['timestamp_ns'],row['timestamp_ns']+1)
                    if row.get('timestamp_ns') is not None else None)
        for row in rows:
            stamp=row.get('timestamp_ns');waker=str(row.get('waker_tid'))
            if stamp is None or not start_ns<=stamp<end_ns or waker not in visible:continue
            identity=(waker,wakee,stamp,row.get('source_line'))
            if identity in seen_wakes:continue
            seen_wakes.add(identity)
            relations.append(dict(kind='wakeup',label='sched_wakeup：观测到的唤醒',
                source_thread=waker,target_thread=wakee,source_us=stamp/1000,
                target_us=stamp/1000,evidence_id='sched_wakeup:%s:%s:%s:%s' % identity))
    relations.sort(key=lambda row:(row['source_us'],row['source_thread'],row['target_thread']))
    attach_relations(window,relations,start_us=start_ns/1000,end_us=end_ns/1000,max_relations=64)
    for row in window['relations']:row['id']=row['evidence_id']
    window['truncated']=state_count>len(states) or function_count>len(candidates) or dependency_truncated
    return window if window['tracks'] else None


def pair_binder_events(events):
    """Pair typed endpoints while allowing non-overlapping ID reuse.

    A receive is paired only when exactly one send with the same typed identity
    is pending at that instant. Concurrent reuse remains ambiguous.
    """
    pending=defaultdict(list);pairs=[];ambiguous=[]
    ordered=sorted((row for row in events if row.get('event') in
                    ('binder_transaction','binder_transaction_received') and row.get('transaction') is not None),
                   key=lambda row:(row['timestamp_ns'],0 if row['event']=='binder_transaction' else 1,
                                   row.get('source_line') or 0))
    for event in ordered:
        identity=event['transaction']
        if event['event']=='binder_transaction':
            pending[identity].append(event);continue
        candidates=[row for row in pending[identity] if row['timestamp_ns']<=event['timestamp_ns']]
        if len(candidates)==1:
            sent=candidates[0];pending[identity].remove(sent)
            pairs.append(dict(transaction=identity,start_ns=sent['timestamp_ns'],end_ns=event['timestamp_ns'],
                sender_tid=sent.get('emitter_tid'),receiver_tid=event.get('emitter_tid'),
                dest_proc=sent.get('dest_proc'),dest_thread=sent.get('dest_thread'),reply=sent.get('reply'),
                evidence_lines=[sent.get('source_line'),event.get('source_line')],
                relation_kind='typed_binder_endpoint_pair',wait_owner_claim=False))
        else:
            ambiguous.append(dict(transaction=identity,sends=len(candidates),receives=1,
                                  reason='no_unique_pending_binder_send_for_receive',
                                  receive_line=event.get('source_line')))
    for identity,rows in sorted(pending.items(),key=lambda item:str(item[0])):
        if rows:
            ambiguous.append(dict(transaction=identity,sends=len(rows),receives=0,
                                  reason='binder_send_without_receive',
                                  send_lines=[row.get('source_line') for row in rows]))
    return dict(pairs=pairs,ambiguous=ambiguous,status='observed' if pairs else 'partial' if ambiguous else 'unavailable')


def wakeup_graph(raw,thread_id,start_ns,end_ns,max_depth=8,max_nodes=256,prior=None,backend='numpy',operators=None,
                 latest_root_only=False):
    """Build a bounded multi-hop graph of observed wake sources.

    Edges prove only that one execution context emitted a wakeup after the
    wakee left the CPU.  They do not prove lock ownership or full wait cause.
    """
    index=raw.get('_fact_query_index')
    if index is not None and backend in ('numpy','cpp'):
        context=index.wait_graph(raw)
        native=context.query(int(thread_id),int(start_ns),int(end_ns),max_depth,max_nodes,prior,latest_root_only) if context is not None else None
        if native is not None:return native
    if prior:
        nodes=[dict(row) for row in prior.get('nodes',[])]
        edges=[dict(row) for row in prior.get('edges',[])]
        queue=deque((int(row['thread_id']),int(row['start_ns']),int(row['end_ns']),int(row['depth']))
                    for row in prior.get('frontier',[]))
        seen={(int(row['thread_id']),int(row['start_ns']),int(row['end_ns'])) for row in nodes}
    else:
        queue=deque([(int(thread_id),int(start_ns),int(end_ns),0)]);seen=set();nodes=[];edges=[]
    truncated=False;operators={} if operators is None else operators
    while queue:
        tid,a,b,depth=queue.popleft();identity=(tid,a,b)
        if identity in seen:continue
        if len(nodes)>=max_nodes:
            queue.appendleft((tid,a,b,depth));truncated=True;break
        seen.add(identity)
        operator_key=str(tid)
        if operator_key not in operators:
            state_rows=raw.get('states',{}).get(operator_key,[])
            fact_index=raw.get('_fact_query_index')
            operators[operator_key]=(fact_index.state_operator(operator_key,state_rows,STATES,StateDurationOperator)
                if fact_index is not None else StateDurationOperator(state_rows,STATES))
        measured=operators[operator_key].query([(a,b)],backend)[0]
        totals={state:int(measured[index]) for index,state in enumerate(STATES)}
        nodes.append(dict(thread_id=tid,thread_name=raw.get('thread_names',{}).get(str(tid),''),
                          start_ns=a,end_ns=b,depth=depth,states_ns=totals))
        if depth>=max_depth:continue
        events=[]
        wake_rows=raw.get('wakes',{}).get(str(tid),[])
        fact_index=raw.get('_fact_query_index')
        if fact_index is not None:
            wake_rows=fact_index.span_rows(('wakes',str(tid)),wake_rows,tid,a,b,
                threads=lambda row:(tid,),bounds=lambda row:(row['wait_start_ns'],row['timestamp_ns'])
                if row.get('wait_start_ns') is not None and row.get('timestamp_ns') is not None
                and row.get('waker_tid') is not None else None)
        for event in wake_rows:
            low=event.get('wait_start_ns');high=event.get('timestamp_ns');waker=event.get('waker_tid')
            if low is None or high is None or waker is None or low>=b or high<=a:continue
            events.append(event)
        # A concrete Sleep episode ends at one wakeup.  Start its dependency
        # search from that final wakeup rather than treating earlier wakeups
        # of the main thread as parallel causes.  Descendants may still have
        # several blocking episodes, so their branches remain intact.
        if latest_root_only and depth==0 and events:
            events=[max(events,key=lambda row:(int(row.get('timestamp_ns',0)),
                                               int(row.get('source_line') or 0)))]
        for event in events:
            low=event.get('wait_start_ns');high=event.get('timestamp_ns');waker=event.get('waker_tid')
            low=max(a,low);high=min(b,high)
            edge=dict(wakee_tid=tid,waker_tid=waker,start_ns=low,end_ns=high,
                      depth=depth+1,
                      wait_state=event.get('exited_state'),relation='observed_wakeup_source',
                      causal_claim=False,source_lines=[event.get('wait_start_line'),event.get('source_line')])
            edges.append(edge);queue.append((int(waker),low,high,depth+1))
    frontier=[dict(thread_id=tid,start_ns=a,end_ns=b,depth=depth) for tid,a,b,depth in queue]
    return dict(nodes=nodes,edges=edges,truncated=truncated,frontier=frontier,
                status='budget_exhausted' if truncated else 'observed_sources' if edges else 'no_observed_wakeup_source',
                causal_claim=False)


def _merged_intervals(intervals):
    merged=[]
    for left,right in sorted((int(left),int(right)) for left,right in intervals if int(right)>int(left)):
        if not merged or left>merged[-1][1]:merged.append([left,right])
        else:merged[-1][1]=max(merged[-1][1],right)
    return merged


def _subtract_intervals(base,excluded):
    remaining=[];excluded=_merged_intervals(excluded)
    for left,right in _merged_intervals(base):
        cursor=left
        for cut_left,cut_right in excluded:
            if cut_right<=cursor:continue
            if cut_left>=right:break
            if cut_left>cursor:remaining.append([cursor,min(cut_left,right)])
            cursor=max(cursor,cut_right)
            if cursor>=right:break
        if cursor<right:remaining.append([cursor,right])
    return remaining


def _rank_wakeup_blockers(graph,root_tid,thread_names):
    from .analysis.wait_graph_kernel import rank
    native=rank(graph,root_tid,thread_names)
    if native is not None:return native
    grouped={};delegated=defaultdict(list)
    for edge in graph.get('edges',[]):
        tid=int(edge['waker_tid'])
        if tid==int(root_tid):continue
        item=grouped.setdefault(tid,dict(thread_id=tid,
            thread_name=thread_names.get(str(tid),''),intervals=[],depth=int(edge.get('depth',1)),
            direct=False))
        item['intervals'].append((int(edge['start_ns']),int(edge['end_ns'])))
        item['depth']=min(item['depth'],int(edge.get('depth',1)))
        item['direct']=item['direct'] or int(edge['wakee_tid'])==int(root_tid)
        # When this wakee slept waiting for another thread, that portion is
        # owned by the descendant, not by this parent.  Subtract it just like
        # child Running is removed from a function's exclusive cost.
        wakee=int(edge['wakee_tid'])
        if wakee!=int(root_tid) and str(edge.get('wait_state','')).lower()=='sleep':
            delegated[wakee].append((int(edge['start_ns']),int(edge['end_ns'])))
    ranked=[]
    for item in grouped.values():
        responsibility=_merged_intervals(item.pop('intervals'))
        exclusive=_subtract_intervals(responsibility,delegated.get(item['thread_id'],[]))
        item['responsibility_ns']=sum(right-left for left,right in responsibility)
        item['delegated_ns']=item['responsibility_ns']-sum(right-left for left,right in exclusive)
        item['intervals']=[dict(start_ns=left,end_ns=right) for left,right in exclusive]
        item['contribution_ns']=sum(right-left for left,right in exclusive)
        if exclusive:
            left,right=max(exclusive,key=lambda pair:(pair[1]-pair[0],pair[1]))
            item['analysis_start_ns']=left;item['analysis_end_ns']=right
        if item['contribution_ns']>0:ranked.append(item)
    ranked.sort(key=lambda row:(-row['contribution_ns'],row['depth'],row['thread_id']))
    return ranked


def _blocked_leaf(functions,start_ns,end_ns):
    """Select the function active as a temporal leaf during this Sleep.

    Children elsewhere in the frame must not disqualify their parent. A
    function contributes only time not covered by its children in this episode.
    """
    from .analysis.function_load import canonical_node_key as node_key
    by_id={node_key(row.get('id')):row for row in functions}
    children=defaultdict(list)
    for row in functions:
        if is_non_stack_marker(row):continue
        parent=node_key(row.get('parent_id'));seen=set()
        while parent in by_id and is_non_stack_marker(by_id[parent]) and parent not in seen:
            seen.add(parent);parent=node_key(by_id[parent].get('parent_id'))
        if parent is not None:
            children[parent].append((int(row.get('start_ns',0)),int(row.get('end_ns',0))))
    candidates=[]
    for row in functions:
        if not str(row.get('name') or '').strip():continue
        if is_non_stack_marker(row):continue
        left=max(int(row.get('start_ns',0)),start_ns)
        right=min(int(row.get('end_ns',0)),end_ns)
        if right<=left:continue
        exclusive=_subtract_intervals([(left,right)],children.get(node_key(row.get('id')),[]))
        overlap=sum(b-a for a,b in exclusive)
        if not overlap:continue
        depth=0;parent=node_key(row.get('parent_id'));seen=set()
        while parent is not None and parent not in seen:
            seen.add(parent);depth+=1;parent=node_key((by_id.get(parent) or {}).get('parent_id'))
        candidates.append((overlap,depth,int(row.get('start_ns',0)),str(row.get('name') or ''),row))
    return max(candidates,key=lambda item:(item[0],item[1],item[2],item[3]))[-1] if candidates else None


def _merge_interval_results(results,*,prepared_functions=None):
    if not results:return None
    from .analysis.fact_aggregation import merge_numbers
    numeric=merge_numbers(results,STATES)
    if numeric is None:numeric=_reference_merge_interval_numbers(results)
    merged=dict(results[0]);merged['states_ns']=numeric['states_ns'];merged['unknown_ns']=numeric['unknown_ns']
    from .analysis.thread_business import merge_contexts
    context=merge_contexts(results)
    if context is not None:merged['thread_business_context']=context
    merged['functions']=[] if prepared_functions is None else prepared_functions
    resource=dict(merged.get('resource_context') or {})
    for key in ('top_running_threads','target_runnable_intervals','target_runnable_priority_durations',
                'runnable_running_threads','target_running_intervals','cpu_frequency_points',
                'cpu_frequency_intervals','cpu_frequency_limit_intervals','interrupt_intervals',
                'cpu_idle_intervals'):
        resource[key]=[]
    resource['interrupt_totals_ns']={};resource['cpu_idle_totals_ns']={}
    kernel=dict(blocked_reasons=[],io_requests=[],d_intervals=[],io_intervals=[])
    for batch,result in enumerate(results):
        if prepared_functions is None:
            id_map={row.get('id'):(batch,row.get('id')) for row in result.get('functions',[])}
            for row in result.get('functions',[]):
                copy=dict(row);copy['id']=id_map.get(row.get('id'))
                copy['parent_id']=id_map.get(row.get('parent_id'))
                merged['functions'].append(copy)
        context=result.get('resource_context') or {}
        for key in ('top_running_threads','target_runnable_intervals',
                    'target_running_intervals','cpu_frequency_points',
                    'cpu_frequency_intervals','cpu_frequency_limit_intervals','interrupt_intervals',
                    'cpu_idle_intervals'):
            resource[key].extend(context.get(key) or [])
        for key in ('blocked_reasons','io_requests','d_intervals','io_intervals'):
            kernel[key].extend((result.get('kernel_wait_context') or {}).get(key) or [])
    merged['resource_context']=resource;merged['kernel_wait_context']=kernel
    if any(result.get('scenario_evidence') for result in results):
        from .analysis.explanations import merge_evidence
        merged['scenario_evidence']=merge_evidence(results)
    if any(result.get('network_requests') or any(network_function_kind(row.get('name'))
        for row in result.get('functions') or []) for result in results):
        merged['network_scope_ns']=[min(int(result.get('start_time_us',0)*1000) for result in results),
            max(int(result.get('end_time_us',0)*1000) for result in results)]
        requests={}
        for result in results:
            for request in result.get('network_requests') or []:
                key=str(request.get('request_id'))
                if key not in requests:
                    requests[key]=dict(request,relationship=dict(request.get('relationship') or {},intervals=[]))
                requests[key]['relationship']['intervals'].extend((request.get('relationship') or {}).get('intervals') or [])
        if requests:merged['network_requests']=list(requests.values())
    for key in ('interrupt_totals_ns','cpu_idle_totals_ns','max_observed_cpu_frequency',
                'target_runnable_priority_durations','runnable_running_threads'):resource[key]=numeric[key]
    merged['aggregation']='disjoint_sleep_blocker_intervals'
    return merged


def _reference_merge_interval_numbers(results):
    """Exact unsupported-number domain; native scopes do not use this arithmetic."""
    output=dict(states_ns=dict.fromkeys(STATES,0),unknown_ns=0,interrupt_totals_ns={},cpu_idle_totals_ns={},
        max_observed_cpu_frequency=int((results[0].get('resource_context') or {}).get('max_observed_cpu_frequency') or 0))
    priorities=defaultdict(int);competitors={}
    for result in results:
        for state,value in (result.get('states_ns') or {}).items():
            output['states_ns'][state]=output['states_ns'].get(state,0)+int(value or 0)
        output['unknown_ns']+=int(result.get('unknown_ns') or 0)
        context=result.get('resource_context') or {}
        for field in ('interrupt_totals_ns','cpu_idle_totals_ns'):
            for name,value in (context.get(field) or {}).items():output[field][name]=output[field].get(name,0)+int(value or 0)
        output['max_observed_cpu_frequency']=max(output['max_observed_cpu_frequency'],int(context.get('max_observed_cpu_frequency') or 0))
        for row in context.get('target_runnable_priority_durations') or []:priorities[row.get('scheduler_priority')]+=int(row.get('duration_ns') or 0)
        for row in context.get('runnable_running_threads') or []:
            item=competitors.setdefault(row.get('thread_id'),dict(row,running_ns=0,equivalent_running_ns=0,frequency_covered_running_ns=0))
            item['running_ns']+=int(row.get('running_ns') or 0)
            item['equivalent_running_ns']+=int(row.get('equivalent_running_ns',row.get('running_ns')) or 0)
            item['frequency_covered_running_ns']+=int(row.get('frequency_covered_running_ns') or 0)
            item['cpu_load']=item['equivalent_running_ns']/1e6
    output['target_runnable_priority_durations']=[dict(scheduler_priority=priority,duration_ns=duration)
        for priority,duration in sorted(priorities.items(),key=lambda item:(-item[1],str(item[0])))]
    output['runnable_running_threads']=sorted(competitors.values(),key=lambda row:(-row['running_ns'],row.get('thread_id') or 0))
    return output


def _sleep_investigations(raw,tid,start_ns,end_ns,functions,backend,operators,query):
    from .analysis.sleep_source import drive
    native=drive(raw,tid,start_ns,end_ns,functions,backend,operators,query,_sleep_scope_facts,query_snapshot)
    return native if native is not None else _sleep_scope_facts(raw,tid,start_ns,end_ns,functions,backend,operators,query)


def _sleep_scope_facts(raw,tid,start_ns,end_ns,functions,backend,operators,query):
    minimum_ns=int(float(query.get('sleep_wakeup_min_duration_us',100))*1000)
    path=tuple(query.get('_sleep_investigation_path',()))
    depth_limit=max(0,int(query.get('max_wakeup_depth',8)))
    budget=query.get('_sleep_investigation_budget')
    if budget is None:budget={'remaining':max(0,int(query.get('max_wakeup_nodes',256)))}
    stop=(None if query.get('_native_sleep_delivery') else 'dependency_cycle' if tid in path else 'depth_budget_exhausted'
          if len(path)>=depth_limit else 'node_budget_exhausted' if budget['remaining']<=0 else None)
    if stop:
        return dict(minimum_duration_us=minimum_ns/1000,segments=[],blocker_ranking=[],
                    top_blocker=None,status=stop,skipped_short_sleep_count=0)
    if not query.get('_native_sleep_delivery'):budget['remaining']-=1
    path=path+(tid,)
    segments=[];skipped=0
    prepared=query.get('_sleep_source_plan')
    state_rows=[] if prepared is not None else raw.get('states',{}).get(str(tid),[])
    fact_index=raw.get('_fact_query_index')
    if fact_index is not None and prepared is None:
        state_rows=fact_index.span_rows(('scheduler',str(tid)),state_rows,str(tid),start_ns,end_ns,
            threads=lambda row:(str(tid),),bounds=lambda row:(row[0],row[1]))
    scope=query.get('_sleep_scope_intervals') or [(start_ns,end_ns)]
    episodes=((state,max(start_ns,int(state[0]),a),min(end_ns,int(state[1]),b))
              for state in state_rows if state[2]=='sleep' and state[0]<end_ns and state[1]>start_ns
              for a,b in scope if state[0]<b and state[1]>a)
    selected=[]
    for state,left,right in episodes:
        if right-left<minimum_ns:skipped+=1
        else:selected.append((state,left,right))
    from .analysis.sleep_kernel import blocked_leaves_many
    leaves=blocked_leaves_many(functions,[(left,right) for _,left,right in selected])
    for (state,left,right),native_leaf in zip(selected,leaves):
        graph=wakeup_graph(raw,int(tid),left,right,
            max_depth=int(query.get('max_wakeup_depth',8)),
            max_nodes=int(query.get('max_wakeup_nodes',256)),backend=backend,
            operators=operators,latest_root_only=True)
        ranking=_rank_wakeup_blockers(graph,tid,raw.get('thread_names',{}))
        top=ranking[0] if ranking else None
        leaf=(functions[int(native_leaf[0])] if native_leaf[0]>=0 else None) if native_leaf is not None else _blocked_leaf(functions,left,right)
        from .analysis.frame_scope import blocked_call
        blocked=((functions[int(native_leaf[1])] if native_leaf[1]>=0 else None) if native_leaf is not None else blocked_call(functions,leaf))
        segment=dict(start_ns=left,end_ns=right,duration_ns=right-left,
            source_lines=[state[3],state[4]],blocked_function=(blocked or {}).get('name'),
            blocked_function_id=(blocked or {}).get('id'),
            blocked_evidence_function=(leaf or {}).get('name'),
            blocked_evidence_function_id=(leaf or {}).get('id'),wakeup_source_graph=graph,
            blocker_ranking=ranking,top_blocker=top)
        segments.append(segment)
    from .analysis.sleep_source import aggregate as aggregate_sleep
    if prepared is not None:
        from .analysis.sleep_source import project_segments
        from .analysis.sleep_source import project_aggregate
        segments,skipped=project_segments(raw,functions,prepared,_blocked_leaf)
        native_aggregate=project_aggregate(segments,prepared['aggregate'])
    else:
        native_aggregate=aggregate_sleep(segments) if backend in ('numpy','cpp') else None
    if native_aggregate is None:
        ranking,segments=_aggregate_sleep_segments(segments)
    else:ranking,segments=native_aggregate
    top=ranking[0] if ranking else None
    if top and top['intervals']:
        if prepared is not None:
            state_values=prepared['states']
        else:
            operator_key=str(top['thread_id'])
            if operator_key not in operators:
                operators[operator_key]=StateDurationOperator(raw.get('states',{}).get(operator_key,[]),STATES)
            operator=operators[operator_key]
            stats=operator.query([(row['start_ns'],row['end_ns']) for row in top['intervals']],backend)
            state_values={name:sum(int(values[index]) for values in stats)
                          for index,name in enumerate(STATES)}
        blocker_state=(prepared['dominant_state'] if prepared is not None else
                       max(state_values,key=state_values.get) if any(state_values.values()) else None)
        top['states_ns']=state_values;top['dominant_state']=blocker_state
        if blocker_state in ('running','runnable','d','io','sleep'):
            nested=query.get('_sleep_source_facts')
            if nested is None:
                from .analysis.sleep_source import fact_requests
                intervals=[(row['start_ns'],row['end_ns']) for row in top['intervals']]
                nested_queries=fact_requests(top['thread_id'],intervals,
                    'all' if state_values.get('sleep',0)>0 else blocker_state,depth_limit,
                    query.get('max_wakeup_nodes',256),query.get('sleep_wakeup_min_duration_us',100))
                nested=query_snapshot(raw,nested_queries,backend)
            # A terminal Running blocker has only the measured identity view.
            # Do not allocate a complete intermediate function tree which is
            # overwritten below. Sleep descendants still need their original
            # pre-presentation identities for the next native request.
            measured_functions=(_prepare_blocker_functions(nested,top['thread_id'])
                if state_values.get('running',0)>0 and not state_values.get('sleep',0) else None)
            top['result']=_merge_interval_results(nested,prepared_functions=measured_functions)
            if query.get('_native_sleep_delivery') and state_values.get('sleep',0)>0:
                # Borrow the pre-presentation identity view for the next node.
                # Running labels are namespaced later; upstream Sleep evidence
                # must retain the same IDs as recursive reference delivery.
                query['_sleep_source_child_functions']=top['result'].get('functions',[])
            if state_values.get('sleep',0)>0 and not query.get('_native_sleep_delivery'):
                intervals=[(row['start_ns'],row['end_ns']) for row in top['intervals']]
                upstream_query=dict(query,_sleep_investigation_path=path,
                    _sleep_investigation_budget=budget,_sleep_scope_intervals=intervals)
                upstream=_sleep_investigations(raw,top['thread_id'],intervals[0][0],intervals[-1][1],
                    top['result'].get('functions',[]),backend,operators,upstream_query)
                top['result']['sleep_investigation']=upstream
            if state_values.get('running',0)>0 and measured_functions is None:
                top['result']['functions']=_prepare_blocker_functions(nested,top['thread_id'])
    return dict(minimum_duration_us=minimum_ns/1000,segments=segments,skipped_short_sleep_count=skipped,
                blocker_ranking=ranking,top_blocker=top,
                status='ready' if top and top.get('result') else 'dependency_unresolved')


def _prepare_blocker_functions(parts,thread_id):
    """Restore display/call identities once; numeric columns remain shared."""
    measured=[]
    for interval_index,part in enumerate(parts):
        functions=part.get('functions') or []
        present_ids={function.get('id') for function in functions}
        for function in functions:
            parent=function.get('parent_id')
            measured.append(dict(function,id=('sleep-blocker',interval_index,function.get('id')),
                call_identity=('sleep-blocker-call',function.get('id')),
                parent_id=(('sleep-blocker',interval_index,parent) if parent in present_ids else None)))
    from .analysis.columns import combine
    return combine(parts,measured,[thread_id]*len(parts),
        lambda index,tid,value:('sleep-blocker',index,value),identity_from_node=True)


def _aggregate_sleep_segments(segments):
    """Independent compatibility oracle for unsupported native scopes."""
    segments=sorted(segments,key=lambda row:(-row['duration_ns'],row['start_ns']))
    aggregate={}
    for segment in segments:
        for blocker in segment['blocker_ranking']:
            item=aggregate.setdefault(blocker['thread_id'],dict(thread_id=blocker['thread_id'],
                thread_name=blocker.get('thread_name',''),depth=blocker.get('depth',1),direct=False,
                intervals=[],segment_contributions=[],responsibility_ns=0,delegated_ns=0))
            item['depth']=min(item['depth'],blocker.get('depth',1));item['direct']|=blocker.get('direct',False)
            item['responsibility_ns']+=int(blocker.get('responsibility_ns') or 0)
            item['delegated_ns']+=int(blocker.get('delegated_ns') or 0)
            item['intervals'].extend((row['start_ns'],row['end_ns']) for row in blocker.get('intervals',[]))
            item['segment_contributions'].append(dict(start_ns=segment['start_ns'],end_ns=segment['end_ns'],
                contribution_ns=blocker['contribution_ns'],blocked_function=segment.get('blocked_function'),
                blocked_function_id=segment.get('blocked_function_id')))
    ranking=[]
    for item in aggregate.values():
        merged_intervals=_merged_intervals(item.pop('intervals'))
        item['intervals']=[dict(start_ns=left,end_ns=right) for left,right in merged_intervals]
        item['contribution_ns']=sum(right-left for left,right in merged_intervals)
        item['representative_segment']=max(item['segment_contributions'],
            key=lambda row:(row['contribution_ns'],row['end_ns']))
        ranking.append(item)
    ranking.sort(key=lambda row:(-row['contribution_ns'],row['depth'],row['thread_id']))
    return ranking,segments


def file_digest(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot(path,expected_digest,limits=None,*,immutable_identity=None):
    if immutable_identity is not None:
        from .source_identity import validate_identity
        if validate_identity(path,immutable_identity)!=expected_digest:
            raise ValueError('immutable identity key mismatch')
    session=native_trace.TextTraceSession(path,**(limits or {}))
    # The serialized stage cache needs raw interval rows, not the secondary
    # bisect/prefix indices held by StateIndex. Transfer ownership of the row
    # lists first and release those packed query indices before flattening the
    # marker forest; otherwise snapshot construction temporarily retains two
    # complete representations of a large Trace.
    state_rows={str(t):index.rows for t,index in session.states.items()}
    session.states.clear()
    functions={}
    for tid in list(session.spans):
        roots=session.spans.pop(tid)
        rows=[]; stack=[(root,None) for root in reversed(roots)]
        while stack:
            node,parent=stack.pop(); identity=len(rows)
            rows.append(dict(id=identity,parent_id=parent,name=node['function_name'],
                start_ns=node['start_ns'],end_ns=node['end_ns'],
                source_lines=[node['begin_line'],node['end_line']],
                process_id=node.get('process_id'),
                marker_complete=True,
                async_marker=bool(node.get('async_marker')),cookie=node.get('cookie'),
                finish_tid=node.get('finish_tid')))
            stack.extend((child,identity) for child in reversed(node['children']))
        functions[str(tid)]=rows
        session.span_ends.pop(tid,None)
    roots=None
    if immutable_identity is not None:
        observed_digest=validate_identity(path,immutable_identity)
    else:observed_digest=getattr(session,'source_sha256',None) or file_digest(path)
    if observed_digest!=expected_digest:
        raise ValueError('source changed while parsing; refusing to cache')
    binder=pair_binder_events(session.binder_events)
    return dict(states=state_rows,functions=functions,
        thread_names={str(t):name for t,name in session.names.items()},
        thread_process_ids={str(t):pid for t,pid in session.thread_process_ids.items()},
        priorities={str(t):rows for t,rows in session.priorities.items()},
        next_info={str(t):rows for t,rows in session.next_info.items()},
        cpu_frequencies={str(cpu):rows for cpu,rows in session.cpu_frequencies.items()},
        cpu_frequency_limits={str(cpu):rows for cpu,rows in session.cpu_frequency_limits.items()},
        blocked_reasons={str(t):rows for t,rows in session.blocked_reasons.items()},
        binder_events=session.binder_events,binder_pairs=binder,io_intervals=session.io_intervals,
        filemap_events=session.filemap_events,
        present_signals=session.present_signals,present_fence_adapter=session.present_fence_adapter,
        interrupt_intervals=session.interrupt_intervals,cpu_idle_intervals=session.cpu_idle_intervals,
        thread_lifecycles={str(t):rows for t,rows in session.thread_lifecycles.items()},
        wakes={str(t):rows for t,rows in session.wakes.items()},event_count=session.event_count,
        quality=session.quality,quality_issue_count=session.quality_issue_count,
        open_markers=getattr(session,'open_marker_count',0),first_ns=session.first_ns,last_ns=session.last_ns,
        clock_sync_points=session.clock_sync_points,
        source_format=session.source_format,archive_member=getattr(session,'archive_member',None),
        adapter_caveats=(['evidence_line_numbers_reference_extracted_trace_payload']
                         if session.source_format in ('html_systrace','zip_text_ftrace','zip_html_systrace') else []),
        extractor_backend=session.lexer_backend,scheduler_backend=session.scheduler_backend,
        marker_backend=session.marker_backend)


def compact_snapshot(index,source_format='text_ftrace',windows=None,*,retain_resource_context=False):
    """Materialize the existing fact model from a ``psidx/2`` mmap.

    Only compact records are visited; the source Trace is not reopened.  This
    keeps every downstream query/root-cause rule unchanged while replacing
    the expensive Python physical-line scan.

    Startup first-frame execution can retain the original full resource
    context while selecting only overlapping scheduler/function records.
    Priority carry-in, frequency maxima and crossing resource pairs then keep
    the same evidence as the former whole-source materialization.
    """
    merged_windows=_merged_intervals(windows or []) if windows else None
    window_starts=[row[0] for row in merged_windows] if merged_windows else []
    window_ends=[row[1] for row in merged_windows] if merged_windows else []
    metadata=(index.projection_metadata(merged_windows)
              if not retain_resource_context and hasattr(index,'projection_metadata') else None)
    def overlaps(left,right):
        if merged_windows is None:return True
        position=bisect_right(window_ends,left)
        return position<len(window_starts) and window_starts[position]<right
    def contains(stamp):return overlaps(stamp,stamp+1)
    states=defaultdict(list)
    observed_first=(metadata['observed'] if metadata is not None else
                    index.observed_threads() if hasattr(index,'observed_threads') else {})
    def observe_thread(tid,stamp,line):
        if not tid:return
        observed_first[tid]=min(observed_first.get(tid,(stamp,line)),(stamp,line))
    # Read fixed records directly once to retain O(N), not O(T*N).
    for row in (metadata['states'] if metadata is not None else index.iter_state_records()):
        left,right,tid,cpu,state,first,last=row
        if metadata is None:
            observe_thread(tid,left,first)
            if not overlaps(left,right):continue
        state_name=(index.state_name(state) if hasattr(index,'state_name') else
                    native_trace._COMPACT_STATES.get(state,'unknown'))
        owner=str(tid)
        states[owner].append([left,right,state_name,
                                 first,last,None if cpu<0 else cpu])
    wakes=defaultdict(list)
    for row in (metadata['wakes'] if metadata is not None else index.iter_wakes()):
        wait_start=row.get('wait_start_ns')
        if metadata is None and not (contains(row['timestamp_ns']) or
                (wait_start is not None and overlaps(wait_start,row['timestamp_ns']))):continue
        wakes[str(row['wakee_tid'])].append(row)
    functions=defaultdict(list)
    thread_process_ids=index.thread_process_ids()
    for row in (metadata['functions'] if metadata is not None else index.iter_functions()):
        if metadata is None:
            observe_thread(row['owner_tid'],row['start_ns'],row['begin_line'])
            if not overlaps(row['start_ns'],row['end_ns']):continue
        owner=str(row.pop('owner_tid'));name=row.pop('function_name')
        if not row.get('process_id'):row['_process_identity_fallback']=True
        row.update(name=name,source_lines=[row.pop('begin_line'),row.pop('end_line')],
                   marker_complete=True,cookie=None,
                   process_id=row.get('process_id') or thread_process_ids.get(owner))
        functions[owner].append(row)
    for rows in functions.values():
        identities={row['id']:position for position,row in enumerate(rows)}
        for position,row in enumerate(rows):
            parent=row.get('parent_id');row['id']=position
            row['parent_id']=identities.get(parent) if parent is not None else None
    thread_names=index.thread_names();quality=[];quality_count=int(index.quality_issues)
    priorities=defaultdict(list);next_info=defaultdict(list)
    cpu_frequencies=defaultdict(list);cpu_frequency_limits=defaultdict(list)
    blocked_reasons=defaultdict(list);binder_events=[];filemap_events=[];io_intervals=[]
    thread_lifecycles=defaultdict(list);lifecycle_live={};lifecycle_sequence=defaultdict(int)
    cpu_idle_active={};cpu_idle_intervals=[];pending_io=defaultdict(list)
    interrupt_stacks=defaultdict(list);interrupt_intervals=[]
    def issue(line,reason):
        nonlocal quality_count
        quality_count+=1
        if len(quality)<20:quality.append(dict(line=line,reason=reason))
    def optional(body,name,fields):return native_trace.optional_integer_field(body,name,fields)
    def required(body,name,fields):return native_trace.integer_field(body,name,fields)
    decoded_fields={}
    def fields_for(body):
        # Projection-local, read-only parsed fields. Cache only identical
        # short bodies; no record, identity or source-line evidence is cached.
        fields=decoded_fields.get(body)
        if fields is not None:return fields
        fields=native_trace.parsed_fields(body)
        if len(body)<=128:
            if len(decoded_fields)>=8192:decoded_fields.clear()
            decoded_fields[body]=fields
        return fields
    def observe_lifecycle(target,stamp,line,authority):
        if not target:return
        if target in lifecycle_live:issue(line,'thread_lifecycle_duplicate_birth');return
        lifecycle_sequence[target]+=1
        item=dict(thread_id=target,incarnation=lifecycle_sequence[target],start_ns=stamp,end_ns=None,
                  start_line=line,start_authority=authority,end_line=None,end_authority=None)
        lifecycle_live[target]=item;thread_lifecycles[target].append(item)
    def close_lifecycle(target,stamp,line,authority):
        item=lifecycle_live.pop(target,None)
        if item is None:issue(line,'thread_lifecycle_end_without_observed_start');return
        if stamp<item['start_ns']:issue(line,'thread_lifecycle_clock_regression');return
        item.update(end_ns=stamp,end_line=line,end_authority=authority)
    first_ns=metadata['first_ns'] if metadata is not None else None
    last_ns=metadata['last_ns'] if metadata is not None else None
    clock_sync_points=[]
    def observe_time(stamp):
        nonlocal first_ns,last_ns
        first_ns=stamp if first_ns is None else min(first_ns,stamp)
        last_ns=stamp if last_ns is None else max(last_ns,stamp)
    if metadata is None:
        for rows in states.values():
            for row in rows:observe_time(row[0]);observe_time(row[1])
        for rows in functions.values():
            for row in rows:observe_time(row['start_ns']);observe_time(row['end_ns'])
    events=(metadata['events'] if metadata is not None else
            getattr(index,'iter_fact_events',index.iter_resource_events)())
    for event in events:
        stamp=int(event['timestamp_ns']);tid=int(event['emitter_tid']);cpu=int(event['cpu'])
        if event['event']=='trace_event_clock_sync':
            remember_clock_sync(clock_sync_points,realtime_sync_point(stamp,event['body']))
            continue
        if metadata is None:observe_thread(tid,stamp,event['source_line'])
        if event['event'] in ('sched_switch','__sched_next_info'):
            policy_fields=fields_for(event['body'])
            owners=policy_fields.get('next_pid',[])
            owner=tid if event['event']=='__sched_next_info' else (int(owners[0]) if len(owners)==1 and owners[0].isdigit() else 0)
            info=policy_fields.get('next_info',[])
            if owner:next_info[owner].append((stamp,info[0] if len(info)==1 else '',int(event['source_line'])))
            # Both bracketing snapshots may be outside the selected window.
            # Keep their identity, without widening scheduler/function scope.
            continue
        if metadata is None:
            if not retain_resource_context and not contains(stamp):continue
            observe_time(stamp)
        kind=event['event'];line=int(event['source_line'])
        supply=event.get('_supply_row')
        if supply is not None:
            names=('cpu_id','state') if kind=='cpu_frequency' else ('cpu_id','min','max')
            mapping=cpu_frequencies if kind=='cpu_frequency' else cpu_frequency_limits
            # Original defaultdict subscription occurs after CPU validation,
            # before value validation, retaining an empty key on bad values.
            if supply[0]>=0:rows=mapping[str(supply[0])]
            invalid=next((name for name,value in zip(names,supply) if value<0),None)
            if invalid is not None:
                issue(line,'missing, duplicate or invalid '+invalid)
                continue
            rows.append((stamp,*supply[1:],line))
            continue
        body=event['body']
        fields=fields_for(body)
        try:
            if kind=='__sched_priority':
                if tid:
                    values=fields.get('priority',[])
                    if len(values)!=1:raise native_trace.TraceExtractionError('missing, duplicate or invalid priority')
                    priorities[tid].append((stamp,int(values[0]),line,'sched_switch'))
            elif kind=='cpu_frequency':
                cpu_frequencies[required(body,'cpu_id',fields)].append(
                    (stamp,required(body,'state',fields),line))
            elif kind=='cpu_frequency_limits':
                cpu_frequency_limits[required(body,'cpu_id',fields)].append(
                    (stamp,required(body,'min',fields),required(body,'max',fields),line))
            elif kind=='cpu_idle':
                values=fields.get('state',[]);target=required(body,'cpu_id',fields)
                if len(values)!=1:raise native_trace.TraceExtractionError('missing, duplicate or invalid state')
                idle_state=int(values[0]);is_exit=idle_state in (-1,4294967295,18446744073709551615)
                if is_exit:
                    entry=cpu_idle_active.pop(target,None)
                    if entry is None:issue(line,'cpu_idle_exit_without_entry')
                    elif stamp<=entry['start_ns']:issue(line,'cpu_idle_nonpositive_interval')
                    else:cpu_idle_intervals.append(dict(cpu=target,idle_state=entry['idle_state'],
                        start_ns=entry['start_ns'],end_ns=stamp,entry_line=entry['entry_line'],exit_line=line,
                        relation_kind='typed_cpu_idle_entry_exit'))
                else:
                    if target in cpu_idle_active:issue(line,'cpu_idle_duplicate_entry')
                    cpu_idle_active[target]=dict(start_ns=stamp,idle_state=idle_state,entry_line=line)
            elif kind=='sched_pi_setprio':
                target=required(body,'pid',fields);priorities[target].append(
                    (stamp,required(body,'newprio',fields),line,'sched_pi_setprio'))
            elif kind in ('sched_process_fork','task_newtask'):
                child=optional(body,'child_pid',fields)
                if child is None:child=optional(body,'pid',fields)
                if child is None:issue(line,kind+'_missing_child_identity')
                else:observe_lifecycle(child,stamp,line,kind)
            elif kind in ('sched_process_exit','sched_process_free'):
                target=optional(body,'pid',fields);close_lifecycle(tid if target is None else target,stamp,line,kind)
            elif kind=='sched_blocked_reason':
                target=optional(body,'pid',fields)
                if target is None:issue(line,'sched_blocked_reason_missing_pid')
                else:
                    io_wait=optional(body,'io_wait',fields)
                    if io_wait is None:io_wait=optional(body,'iowait',fields)
                    blocked_reasons[target].append(dict(timestamp_ns=stamp,
                        caller=(fields.get('caller') or [None])[0],io_wait=io_wait,source_line=line,raw=body))
            elif kind in ('binder_transaction','binder_transaction_received'):
                transaction=optional(body,'transaction',fields)
                if transaction is None:transaction=optional(body,'debug_id',fields)
                if transaction is None:issue(line,'binder_transaction_missing_identity')
                else:binder_events.append(dict(timestamp_ns=stamp,event=kind,transaction=transaction,
                    emitter_tid=tid,dest_proc=optional(body,'dest_proc',fields),
                    dest_thread=optional(body,'dest_thread',fields),reply=optional(body,'reply',fields),
                    flags=native_trace.optional_integer_field_auto(body,'flags',fields),
                    source_line=line))
            elif kind in ('block_rq_issue','block_rq_insert','block_rq_complete'):
                import re
                dev=re.search(r'(?:^|\s)dev=(\S+)',body);sector=re.search(r'(?:^|\s)sector=(\d+)',body)
                if dev and sector:
                    count=optional(body,'nr_sector',fields);key=(dev.group(1),int(sector.group(1)),count)
                    if kind=='block_rq_issue':pending_io[key].append(dict(start_ns=stamp,issuer_tid=tid,
                        dev=key[0],sector=key[1],nr_sector=count,source_line=line,event=kind))
                    elif kind=='block_rq_complete':
                        candidates=pending_io[key]
                        if len(candidates)==1:
                            request=candidates.pop();request.update(end_ns=stamp,complete_tid=tid,
                                complete_line=line,relation_kind='typed_block_issue_complete');io_intervals.append(request)
                        elif candidates:issue(line,'block_rq_complete_ambiguous_pending_identity');candidates.clear()
                        else:issue(line,'block_rq_complete_without_unique_issue')
            elif kind=='mm_filemap_add_to_page_cache':
                import re
                dev=re.search(r'(?:^|\s)(?:dev|s_dev)(?:=|\s+)(\S+)',body)
                ino=re.search(r'(?:^|\s)(?:ino|i_ino)(?:=|\s+)((?:0x)?[0-9A-Fa-f]+)',body)
                if not dev or not ino:issue(line,'mm_filemap_add_to_page_cache_missing_dev_or_ino')
                else:
                    value=ino.group(1);order=optional(body,'order',fields)
                    if order is None:
                        match=re.search(r'(?:^|\s)order\s+(\d+)(?:\s|$)',body);order=int(match.group(1)) if match else None
                    item=dict(timestamp_ns=stamp,issuer_tid=tid,dev=dev.group(1),
                        ino=int(value,16 if value.lower().startswith('0x') else 10),ino_text=value,source_line=line,event=kind)
                    if order is not None and 0<=order<=30:item.update(folio_order=order,page_count=1<<order)
                    filemap_events.append(item)
            elif kind in ('irq_handler_entry','irq_handler_exit','softirq_entry','softirq_exit','ipi_entry','ipi_exit'):
                import re
                if kind.startswith('irq_handler_'):family='irq';vector=optional(body,'irq',fields)
                elif kind.startswith('softirq_'):family='softirq';vector=optional(body,'vec',fields)
                else:
                    family='ipi';match=re.search(r'(?:^|\s)(?:reason|name)=(.+?)(?=\s+\w+=|$)',body)
                    vector=(match.group(1).strip().lower() if match else body.strip().lower()) or None
                if vector is None:issue(line,kind+'_missing_typed_identity')
                else:
                    key=(family,cpu,vector)
                    if kind.endswith('_entry'):interrupt_stacks[key].append(dict(family=family,cpu=cpu,
                        vector=vector,start_ns=stamp,entry_tid=tid,entry_line=line))
                    elif interrupt_stacks[key]:
                        interval=interrupt_stacks[key].pop();interval.update(end_ns=stamp,exit_tid=tid,
                            exit_line=line,relation_kind='typed_interrupt_entry_exit');interrupt_intervals.append(interval)
                    else:issue(line,kind+'_without_matching_entry')
        except (ValueError,native_trace.TraceExtractionError) as exc:issue(line,str(exc))
    if cpu_idle_active:issue(index.parsed_lines,'unclosed_cpu_idle_endpoints_at_eof')
    if any(interrupt_stacks.values()):issue(index.parsed_lines,'unclosed_interrupt_endpoints_at_eof')
    for tid,(stamp,line) in observed_first.items():
        if tid not in thread_lifecycles:
            thread_lifecycles[tid].append(dict(thread_id=tid,incarnation=1,start_ns=stamp,end_ns=None,
                start_line=line,
                start_authority='first_observed_event',end_line=None,end_authority=None))
    # Apply platform IO reclassification to exactly the same scheduler rows.
    for wakee,events in wakes.items():
        rows=states.get(wakee,[]);available={i for i,row in enumerate(rows) if row[2]=='sleep'}
        episode_index=ClosedEpisodeIndex(rows,'sleep')
        for event in sorted(events,key=lambda row:(row['timestamp_ns'],row['source_line'])):
            waker_name=str(thread_names.get(str(event.get('waker_tid')),'')).strip().lower()
            import re
            if not re.fullmatch(r'udk-irq-\d+',waker_name) or event.get('exited_state')!='sleep':continue
            a=event.get('wait_start_ns');b=event.get('timestamp_ns')
            match=episode_index.take_exact(available,a,b) if a is not None else None
            if match is not None:rows[match][2]='io';event['exited_state']='io'
    for tid,reasons in blocked_reasons.items():
        rows=states.get(str(tid),[]);available={i for i,row in enumerate(rows) if row[2]=='d'}
        episode_index=ClosedEpisodeIndex(rows,'d')
        for reason in sorted(reasons,key=lambda row:(row['timestamp_ns'],row['source_line'])):
            stamp=reason['timestamp_ns'];candidates=[]
            for i in episode_index.candidates(available,stamp,1_000_000):
                row=rows[i];contained=row[0]<=stamp<row[1];near=abs(stamp-row[0])<=1_000_000
                if contained or near:candidates.append((0 if contained else 1,abs(stamp-row[0]),
                    abs(reason['source_line']-row[3]),i))
            if not candidates:continue
            i=min(candidates)[-1];available.remove(i);row=rows[i]
            reason.update(wait_start_ns=row[0],wait_end_ns=row[1],wait_duration_ns=row[1]-row[0],
                          resolved_wait_state='io' if reason.get('io_wait')==1 else 'd')
            if reason.get('io_wait')==1:row[2]='io'
    return dict(states=dict(states),functions=dict(functions),thread_names=thread_names,
        priorities={str(k):sorted(v) for k,v in priorities.items()},
        next_info={str(k):sorted(v) for k,v in next_info.items()},
        cpu_frequencies={str(k):sorted(v) for k,v in cpu_frequencies.items()},
        cpu_frequency_limits={str(k):sorted(v) for k,v in cpu_frequency_limits.items()},
        blocked_reasons={str(k):sorted(v,key=lambda row:row['timestamp_ns']) for k,v in blocked_reasons.items()},
        binder_events=sorted(binder_events,key=lambda row:row['timestamp_ns']),
        binder_pairs=pair_binder_events(binder_events),io_intervals=sorted(io_intervals,key=lambda row:row['start_ns']),
        filemap_events=sorted(filemap_events,key=lambda row:row['timestamp_ns']),present_signals=[],
        present_fence_adapter=dict(enabled=False,event_names=[]),
        interrupt_intervals=sorted(interrupt_intervals,key=lambda row:row['start_ns']),
        cpu_idle_intervals=sorted(cpu_idle_intervals,key=lambda row:row['start_ns']),
        thread_lifecycles={str(k):v for k,v in thread_lifecycles.items()},wakes=dict(wakes),
        event_count=index.parsed_events,quality=quality,quality_issue_count=quality_count,open_markers=0,
        first_ns=first_ns,last_ns=last_ns,clock_sync_points=clock_sync_points,
        source_format=source_format,archive_member=None,adapter_caveats=[],extractor_backend='cpp_compact_index',
        scheduler_backend='cpp_compact_index',marker_backend='cpp_compact_index',
        thread_process_ids=index.thread_process_ids(),
        process_names=(index.process_names() if hasattr(index,'process_names') else {}),
        _thread_process_aliases=(index.thread_process_candidates() if hasattr(index,'thread_process_candidates') else {}))


def compact_discovery_snapshot(index,source_format='text_ftrace',fallback_functions=20,
                               candidate_policy=None):
    """Return bounded facts used only to choose deep-analysis windows.

    C++ performs numeric cataloging and batch filtering.  Python owns the
    extensible semantic predicate that decides which names are frame-like.
    """
    functions=defaultdict(list);catalog=index.function_catalog()
    thread_process_ids=index.thread_process_ids()
    first_ns=min((row['first_start_ns'] for row in catalog),default=None)
    last_ns=max((row['last_end_ns'] for row in catalog),default=None)
    policy=validate_function_candidate_policy(candidate_policy)
    selected_offsets=select_function_catalog(catalog,policy)
    event_catalog=[row for row in catalog if relevant_marker_name(row.get('name'))]
    # Event anchors are optional matching hints.  Never materialize an
    # unbounded population of touch spans in a large discovery snapshot.
    event_markers_selected=sum(int(row['count']) for row in event_catalog)<=50000
    if event_markers_selected:
        selected_offsets=list(set(selected_offsets)|
                              {row['name_offset'] for row in event_catalog})
    selected=index.select_functions(selected_offsets,
        fallback_limit=(fallback_functions if not selected_offsets else 0))
    for row in selected:
        functions[str(row['owner_tid'])].append(dict(id=row['id'],parent_id=row['parent_id'],
            name=row['function_name'],start_ns=row['start_ns'],end_ns=row['end_ns'],
            source_lines=[row['begin_line'],row['end_line']],marker_complete=True,
            process_id=row.get('process_id') or thread_process_ids.get(str(row['owner_tid'])),
            async_marker=row['async_marker'],cookie=None,finish_tid=row['finish_tid']))
    aggregate_facts=index.global_summary()
    clock_sync_points=[]
    # Discovery must retain the source clock, not the first selected function.
    # Numeric state bounds and first-observed thread metadata are compact facts
    # and do not materialize the whole Trace or selected analysis windows.
    for state in index.iter_state_records():
        first_ns=state[1] if first_ns is None else min(first_ns,state[1])
        last_ns=state[2] if last_ns is None else max(last_ns,state[2])
    for event in index.iter_resource_events(kinds=['trace_event_clock_sync','__thread_process']):
        stamp=event['timestamp_ns']
        first_ns=stamp if first_ns is None else min(first_ns,stamp)
        last_ns=stamp if last_ns is None else max(last_ns,stamp)
        if event['event']=='trace_event_clock_sync':
            remember_clock_sync(clock_sync_points,realtime_sync_point(stamp,event['body']))
    return dict(states={},functions=dict(functions),thread_names=index.thread_names(),priorities={},
        thread_process_ids=thread_process_ids,
        cpu_frequencies={},cpu_frequency_limits={},blocked_reasons={},binder_events=[],
        binder_pairs={'pairs':[],'ambiguous':[],'status':'unavailable'},io_intervals=[],filemap_events=[],
        present_signals=[],present_fence_adapter=dict(enabled=False,event_names=[]),interrupt_intervals=[],
        cpu_idle_intervals=[],thread_lifecycles={},wakes={},event_count=index.parsed_events,
        quality=[],quality_issue_count=index.quality_issues,open_markers=0,first_ns=first_ns,last_ns=last_ns,
        clock_sync_points=clock_sync_points,
        source_format=source_format,archive_member=None,adapter_caveats=['details_loaded_by_selected_window'],
        extractor_backend='cpp_compact_discovery',scheduler_backend='cpp_compact_windowed',
        marker_backend='cpp_compact_windowed',aggregate_facts=aggregate_facts,
        function_candidate_policy=policy,
        interaction_marker_coverage=('selected' if event_markers_selected else 'budget_skipped'),
        _compact_index_path=str(index.path),_compact_hydrated=False)


def intersecting_pairs(functions,windows):
    """Sweep nonempty half-open intervals, O((F+Q) log(F+Q) + output)."""
    events=[]
    for i,node in enumerate(functions):
        if node['end_ns']>node['start_ns']:
            events.extend(((node['start_ns'],1,0,i),(node['end_ns'],0,0,i)))
    for i,(a,b) in enumerate(windows):
        events.extend(((a,1,1,i),(b,0,1,i)))
    active=[{},{}]
    for _,start,kind,i in sorted(events):
        if not start:
            active[kind].pop(i,None)
        else:
            for other in active[1-kind]:
                yield (other,i) if kind==0 else (i,other)
            active[kind][i]=None


def _plan_query_hydration(windows, cached) -> HydrationPlan:
    """Reuse covered windows or expand their exact union, without materializing facts."""
    # Shallow, representative and population-validation queries frequently
    # revisit the same frame windows. Hydrating the compact index for each
    # batch scanned every fixed record again (O(rounds * trace_size)).
    # Reuse the materialized fact model when its covered windows contain
    # this batch. A query outside that coverage expands the union exactly;
    # it never silently uses incomplete facts.
    if cached:
        coverage=cached['windows']
        ordered=all(left[0]<=right[0] and left[1]<=right[0]
                    for left,right in zip(coverage,coverage[1:]))
        if ordered:
            starts=[left for left,_ in coverage]
            covered=True
            for a,b in windows:
                position=bisect_right(starts,a)-1
                if position<0 or b>coverage[position][1]:
                    covered=False;break
        else:
            # Preserve compatibility for caller-supplied overlapping or
            # unordered coverage; normal materialized coverage is merged.
            covered=all(any(left<=a and b<=right for left,right in coverage) for a,b in windows)
        if covered and cached.get('facts') is not None:
            return HydrationPlan(coverage,cached['facts'],True)
    coverage = _merged_intervals((cached['windows'] if cached else [])+windows)
    return HydrationPlan(coverage)


def _read_compact_query_facts(raw, coverage):
    """Default adapter owns the compact index lifetime, not the coverage policy."""
    from .trace_streamer import open_fact_index
    with open_fact_index(raw, coverage,reuse_supply=True) as index:
        from .prepared_states import StateColumnsBuilder
        columns=StateColumnsBuilder.create() if raw.get('_prepare_state_columns') else None
        def typed_generation(result,identity):
            from .fact_generation import AdapterFacts
            value=AdapterFacts(result,(identity,raw.get('_fact_index_kind'),result.get('source_format')))
            value.state_columns=columns
            return value
        def materialize(view,source_format):
            return compact_snapshot(view,source_format,windows=coverage)
        if raw.get('_fact_index_kind') == 'trace_streamer':
            result=materialize(index,raw.get('source_format','openharmony_sys'))
            result['adapter_caveats']=list(raw.get('adapter_caveats',[]))
            result['fact_capabilities']=dict(raw.get('fact_capabilities',{}))
            result['cpu_frequencies'],result['cpu_frequency_limits']=index.supply_context()
            result['extractor_backend']='official_trace_streamer'
            stat=index.path.stat()
            return typed_generation(result,(str(index.path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
        # Caller-provided test/read adapters retain their original narrow contract.
        if not coverage or not hasattr(index,'iter_state_records'):
            return compact_snapshot(index,raw.get('source_format','text_ftrace'),windows=coverage)
        stat=index.path.stat()
        identity=(str(index.path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        records=raw.get('_compact_query_records')
        if records is None or records.identity!=identity:
            records=CompactWindowRecords(identity)
            metadata=raw.get('_compact_source_metadata')
            if metadata is not None and metadata[0]==identity:
                records.metadata=metadata[1]
            raw['_compact_query_records']=records
        view=records.view(index,coverage)
        return typed_generation(materialize(view,raw.get('source_format','text_ftrace')),identity)


def _query_bounds_ns(query):
    """Validate public microseconds, then narrow internal dependency queries exactly."""
    a=native_trace.microseconds(query['start_time_us'])
    b=native_trace.microseconds(query['end_time_us'])
    exact=query.get('_attributed_interval_ns')
    if exact is not None:
        left,right=exact
        if (any(isinstance(value,bool) or not isinstance(value,int) for value in exact)
                or not a<=left<right<=b):
            raise ValueError('attributed interval must narrow the query window')
        return left,right
    return a,b


def _hydrate_query_facts(raw, queries, *, reader: Optional[CompactFactsReader] = None,prepare_states=False):
    windows = []
    for query in queries:
        a,b = _query_bounds_ns(query)
        if b <= a:
            raise ValueError('end must exceed start')
        windows.append((a, b))
    windows=list(dict.fromkeys(windows))
    cached=raw.get('_query_hydration')
    if cached is None and raw.get('_query_coverage'):
        # Residency eviction releases columns, not the source's ordered query
        # history. Reconstruct the same union that an unevicted source would
        # use, including parent identities and paired resource endpoints.
        cached=dict(windows=raw['_query_coverage'])
    plan = _plan_query_hydration(windows, cached)
    requested=prepare_states and any(EvidencePolicy.for_query(query).need_idle for query in queries)
    if plan.reuse:
        if raw.get('_analysis_platform'):plan.cached_facts['_analysis_platform']=raw['_analysis_platform']
        if requested:
            from .prepared_states import prepare_existing
            prepare_existing(plan.cached_facts)
        return plan.cached_facts
    read = _read_compact_query_facts if reader is None else reader
    if requested:raw['_prepare_state_columns']=True
    try:selected=read(raw,plan.coverage)
    finally:raw.pop('_prepare_state_columns',None)
    if raw.get('process_names') and not selected.get('process_names'):selected['process_names']=raw['process_names']
    if raw.get('_thread_process_aliases') and not selected.get('_thread_process_aliases'):
        selected['_thread_process_aliases']=raw['_thread_process_aliases']
    if raw.get('_analysis_platform'):selected['_analysis_platform']=raw['_analysis_platform']
    selected['_compact_hydrated'] = True
    from .fact_generation import reuse_generation
    cached=raw.get('_query_hydration') or {}
    selected['_fact_query_index'] = reuse_generation(selected,cached.get('facts'))
    columns=getattr(selected,'state_columns',None)
    if columns is not None:
        try:
            columns.finish(selected['states'],selected['_fact_query_index']);selected.state_columns_prepared=True
        finally:selected.state_columns=None
    if raw.get('network_requests'):
        selected['network_requests'] = raw['network_requests']
    if raw.get('scenario_records'):
        selected['scenario_records'] = raw['scenario_records']
    raw['_query_hydration'] = dict(windows=plan.coverage, facts=selected)
    raw['_query_coverage'] = plan.coverage
    return selected


def _group_query_windows(queries):
    grouped = defaultdict(list)
    for position,query in enumerate(queries):
        tid=query['thread_id']
        if isinstance(tid,bool) or not isinstance(tid,int) or tid<=0:
            raise ValueError('thread_id must be a positive integer')
        a,b=_query_bounds_ns(query)
        if b<=a: raise ValueError('end must exceed start')
        if int(query.get('max_wakeup_depth',8))<0 or int(query.get('max_wakeup_nodes',256))<1:
            raise ValueError('wakeup depth must be nonnegative and node budget positive')
        grouped[str(tid)].append((position,a,b))
    return grouped


def _plan_function_windows(functions, windows, backend, *, fact_index=None, tid=None) -> FunctionWindowBatch:
    """Plan only positive marker intersections, retaining local/index ordering."""
    # Keep adjacency lists only for intersections actually requested.
    selected = defaultdict(list)
    # Equal windows occur for references and overlapping metric identities.
    # Enumerate their function intersections once, but retain every owner.
    owners=defaultdict(list);unique=[]
    for local,window in enumerate(windows):
        key=tuple(window)
        if key not in owners:unique.append(window)
        owners[key].append(local)
    if fact_index is not None and len(functions)>=512 and backend in ('numpy','python'):
        from .interval_ops import integer
        def bounds(row):
            if row['end_ns']<=row['start_ns']:return None
            return integer(row['start_ns']),integer(row['end_ns'])
        for q,(a,b) in enumerate(unique):
            a,b=integer(a),integer(b)
            if b<a:raise ValueError('query interval end precedes start at index %d: start=%d end=%d'%(q,a,b))
            positions=fact_index.span_rows(('function_windows',tid),functions,tid,a,b,
                threads=lambda row:(tid,),bounds=bounds,return_positions=True)
            if b==a:positions=[]
            for local in owners[tuple(unique[q])]:selected[local].extend(positions)
    else:
        function_intervals=[(row['start_ns'],row['end_ns']) for row in functions if row['end_ns']>row['start_ns']]
        function_ids=[index for index,row in enumerate(functions) if row['end_ns']>row['start_ns']]
        for q,compact_f in interval_pairs(function_intervals,unique,backend):
            for local in owners[tuple(unique[q])]:selected[local].append(function_ids[compact_f])
    # A marker may span several frames.  Measure the intersection with
    # each requested window, never the marker's entire lifetime; otherwise
    # one frame can inherit hundreds of milliseconds from another frame.
    function_windows = []
    function_keys = []
    for local, (a, b) in enumerate(windows):
        for f in sorted(selected[local]):
            left = max(a, functions[f]['start_ns'])
            right = min(b, functions[f]['end_ns'])
            if right > left:
                function_keys.append((local, f))
                function_windows.append((left, right))
    return FunctionWindowBatch(selected, function_keys, function_windows)


def _plan_competitor_windows(queries, items, windows, target_state_rows, fact_index=None, tid=None) -> CompetitorWindows:
    """Select the original deep profiles and clip target Runnable responsibility windows."""
    deep_locals = [local for local, (position, _, _) in enumerate(items)
                   if EvidencePolicy.for_query(queries[position]).need_idle]
    if not deep_locals:
        return CompetitorWindows([], [], [], [])
    deep_windows = [windows[local] for local in deep_locals]
    runnable_windows = []
    runnable_window_owners = []
    for local in deep_locals:
        left, right = windows[local]
        overlapping = target_state_rows if fact_index is None else fact_index.span_rows(
            ('competitor_states',tid),target_state_rows,tid,left,right,
            threads=lambda row:(tid,),bounds=lambda row:(row[0],row[1]))
        for state_row in overlapping:
            if state_row[2] != 'runnable' or state_row[0] >= right or state_row[1] <= left:
                continue
            clipped = (max(left, state_row[0]), min(right, state_row[1]))
            if clipped[1] > clipped[0]:
                runnable_windows.append(clipped)
                runnable_window_owners.append(local)
    return CompetitorWindows(deep_locals, deep_windows, runnable_windows, runnable_window_owners)


def _measure_competitors(raw, tid, plan: CompetitorWindows, windows, backend,
                         state_operator: Callable[[str], IntervalQuery], fact_index=None):
    """Batch each other thread once per scope and preserve the existing priority snapshot."""
    competing_by_local = defaultdict(list)
    runnable_competing_by_local = defaultdict(dict)
    deep_locals, deep_windows = plan.locals, plan.windows
    runnable_windows, runnable_window_owners = plan.runnable_windows, plan.runnable_owners
    if not deep_locals:
        return competing_by_local, runnable_competing_by_local
    others=[key for key in raw['states'] if key!=tid]
    if not others:return competing_by_local,runnable_competing_by_local
    all_windows=deep_windows+runnable_windows
    first_operator=state_operator(others[0])
    first_values=_query_interval_batch(first_operator,all_windows,backend,state='running')
    from .analysis.state_batch_kernel import eligible
    index=fact_index or FactQueryIndex()
    source=(index.running_source(raw['states'],state_operator,backend)
            if eligible(first_operator,backend) else None)
    contributions=source.query(tid,plan) if source is not None else None
    if contributions is not None:
        return _project_competitor_rows(raw,source,windows,index,contributions)
    measurements=((index,first_values if index==0 else
        _query_interval_batch(state_operator(key),all_windows,backend,state='running'))
        for index,key in enumerate(others))
    for index,measured in measurements:
        other_tid=others[index]
        other_values = measured[:len(deep_windows)]
        points = raw.get('priorities', {}).get(other_tid, [])
        def priority_at(right):
            if fact_index is None:
                return next((point[1] for point in reversed(points) if point[0] <= right),None)
            point=fact_index.last_point(('priority',other_tid),points,right,timestamp=lambda row:row[0])
            return point[1] if point is not None else None
        for offset, stats in enumerate(other_values):
            running = int(stats)
            if not running:
                continue
            local = deep_locals[offset]
            _, right = windows[local]
            priority = priority_at(right)
            competing_by_local[local].append(dict(thread_id=int(other_tid),
                                                  thread_name=raw.get('thread_names', {}).get(other_tid, ''), running_ns=running,
                                                  scheduler_priority=priority))
        if runnable_windows:
            runnable_values = measured[len(deep_windows):]
            totals_by_local = defaultdict(int)
            for owner, stats in zip(runnable_window_owners, runnable_values):
                totals_by_local[owner] += int(stats)
            for local, running in totals_by_local.items():
                if not running:
                    continue
                _, right = windows[local]
                priority = priority_at(right)
                runnable_competing_by_local[local][int(other_tid)] = dict(
                    thread_id=int(other_tid), thread_name=raw.get('thread_names', {}).get(other_tid, ''),
                    running_ns=running, scheduler_priority=priority)
    for rows in competing_by_local.values():
        rows.sort(key=lambda x: (-x['running_ns'], x['thread_id']))
    return competing_by_local, runnable_competing_by_local


def _project_competitor_rows(raw,source,windows,index,contributions):
    """Project original identities and priorities; no numerical decisions."""
    competing=defaultdict(list);runnable=defaultdict(dict)
    for other,kind,local,running in contributions:
        other_tid=source.threads[int(other)];local=int(local)
        points=raw.get('priorities',{}).get(other_tid,[])
        point=index.last_point(('priority',other_tid),points,windows[local][1],timestamp=lambda row:row[0])
        contribution=dict(thread_id=int(other_tid),thread_name=raw.get('thread_names',{}).get(other_tid,''),
            running_ns=int(running),scheduler_priority=point[1] if point is not None else None)
        if kind==0:competing[local].append(contribution)
        else:runnable[local][int(other_tid)]=contribution
    for rows in competing.values():rows.sort(key=lambda row:(-row['running_ns'],row['thread_id']))
    return competing,runnable


def _query_interval_batch(operator, windows, backend, *, state=None):
    """Measure repeated intervals once; restore the original numeric row order."""
    positions={};unique=[];inverse=[]
    for window in windows:
        key=tuple(window)
        if key not in positions:
            positions[key]=len(unique);unique.append(window)
        inverse.append(positions[key])
    if state is None:
        values=operator.query(unique,backend)
    elif hasattr(operator,'query_state'):
        values=operator.query_state(unique,state,backend)
    else:
        # Narrow query implementations remain replaceable; callers needing
        # only one state do not require every adapter to expose acceleration.
        measured=operator.query(unique,backend)
        code=STATES.index(state)
        values=[row[code] for row in measured]
    if len(unique)==len(windows):return values
    if isinstance(values,(list,tuple)):
        return type(values)(copy(values[index]) for index in inverse)
    return values[inverse]


def _measure_source_queries(runtime,grouped):
    """Transport the complete source batch; C++ selects and measures its scopes."""
    if runtime.backend not in ('cpp','numpy'):return {}
    contexts=[];requests=[];metadata=[]
    raw=runtime.raw
    source=None
    for tid,items in grouped.items():
        functions=raw['functions'].get(tid,[])
        context=runtime.fact_index.native_thread(tid,functions,runtime.state_operator(tid))
        windows=[(a,b) for _,a,b in items]
        if context is None or not context.accepts(windows):continue
        flags=[EvidencePolicy.for_query(runtime.queries[position]).need_idle for position,_,_ in items]
        others=[key for key in raw['states'] if key!=tid] if any(flags) else []
        selected_source=None
        if others:
            from .analysis.state_batch_kernel import eligible
            if not eligible(runtime.state_operator(others[0]),runtime.backend):continue
            if source is None:
                source=runtime.fact_index.running_source(raw['states'],runtime.state_operator,runtime.backend)
            if source is None:continue
            selected_source=source
        requests.append((len(contexts),windows,selected_source,tid,flags))
        contexts.append(context);metadata.append((tid,items,functions,windows,selected_source))
    if not contexts:return {}
    from .analysis.decision_kernel import _bound
    if not hasattr(contexts[0].library,'perfsage_query_session_abi') or _bound(
            contexts[0].library,'perfsage_query_session_abi',())()!=1:
        raise RuntimeError('source query session ABI mismatch; rebuild the native kernel')
    batches=runtime.fact_index.query_session(contexts).query(requests)
    measured={}
    for (tid,items,functions,windows,selected_source),native in zip(metadata,batches):
        competing,runnable=(_project_competitor_rows(raw,selected_source,windows,runtime.fact_index,native.competitors)
            if selected_source is not None else (defaultdict(list),defaultdict(dict)))
        measured[tid]=ThreadMeasurements(tid,items,native.totals,functions,native.selected,native.values,
            competing,runnable,native)
    return measured


def _measure_thread_queries(runtime: QueryRuntime, tid, items) -> ThreadMeasurements:
    """Compose target/function batches and competing-thread measurements."""
    raw, queries, backend = runtime.raw, runtime.queries, runtime.backend
    operator = runtime.state_operator(tid)
    windows = [(a, b) for _, a, b in items]
    functions = raw['functions'].get(tid, [])
    context = runtime.fact_index.native_thread(tid, functions, operator) if backend in ('cpp','numpy') else None
    native = context.query(windows) if context is not None else None
    if native is not None:
        totals, selected, values = native.totals, native.selected, native.values
    else:
        totals = _query_interval_batch(operator, windows, backend)
        batch = _plan_function_windows(functions, windows, backend,fact_index=runtime.fact_index,tid=tid)
        measured = _query_interval_batch(operator, batch.windows, backend) if batch.windows else []
        selected = batch.selected
        values = {key: row for key, row in zip(batch.keys, measured)}
    plan = _plan_competitor_windows(queries, items, windows, raw.get('states', {}).get(tid, []),runtime.fact_index,tid)
    competing, runnable_competing = _measure_competitors(
        raw, tid, plan, windows, backend, runtime.state_operator,runtime.fact_index)
    return ThreadMeasurements(tid, items, totals, functions, selected, values,
                              competing, runnable_competing, native)


def _query_function_calls(window: QueryWindow):
    raw = window.runtime.raw
    tid = window.thread.tid
    functions = window.thread.functions
    selected = window.thread.selected
    values = window.thread.values
    local = window.local
    a, b = window.start_ns, window.end_ns
    calls=[]
    for f in sorted(selected[local]):
        stats=values.get((local,f))
        if stats is None:continue
        scheduler_complete=int(stats[-1])==0
        left=max(a,functions[f]['start_ns'])
        right=min(b,functions[f]['end_ns'])
        calls.append(dict(functions[f],start_ns=left,end_ns=right,
            states_ns={s:int(v) for s,v in zip(STATES,stats)},
            unknown_ns=int(stats[-1]),complete=scheduler_complete,
            scheduler_coverage_complete=scheduler_complete,
            marker_complete=bool(functions[f].get('marker_complete',True))))
        network_kind=network_function_kind(functions[f].get('name'))
        include_states=needs_state_intervals(functions[f].get('name'))
        state_rows=(state_rows_in_window(raw,tid,left,right)
                    if network_kind or include_states else ())
        if network_kind:
            calls[-1]['network_state_intervals']=network_state_intervals(
                state_rows,left,right,network_kind)
        if include_states:
            calls[-1]['state_intervals_ns']={state:[
                [max(left,row[0]),min(right,row[1])]
                for row in state_rows if row[2]==state and
                min(right,row[1])>max(left,row[0])] for state in STATES}
    return window.thread.native_batch.attach(calls, local) if window.thread.native_batch is not None else calls


def _resume_wakeup_graph(raw, request: WakeupGraphRequest, backend, operators,
                         graph_query: WakeupGraphQuery):
    """Continue the supplied frontier with its original scope and bounded graph capability."""
    return graph_query(raw, request.thread_id, request.start_ns, request.end_ns,
                       max_depth=request.max_depth, max_nodes=request.max_nodes, prior=request.prior,
                       backend=backend, operators=operators)


def _collect_sleep_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    backend = window.runtime.backend
    calls = evidence.functions
    need_wakeup = window.policy.need_wakeup and not window.query.get('_skip_sleep_investigation',False)
    profile = window.policy.profile
    query = window.query
    raw = window.runtime.raw
    state_operators = window.runtime.state_operators
    tid = window.thread.tid
    sleep_analysis = (_sleep_investigations(raw, int(tid), a, b, calls, backend, state_operators,
                                            query) if need_wakeup else
                      dict(minimum_duration_us=query.get('sleep_wakeup_min_duration_us', 100),
                           segments=[], skipped_short_sleep_count=0, blocker_ranking=[], top_blocker=None,
                           status='not_requested_'+profile))
    if need_wakeup and query.get('resume_wakeup_graph'):
        request = WakeupGraphRequest(int(tid), a, b, int(query.get('max_wakeup_depth', 8)),
                                     int(query.get('max_wakeup_nodes', 256)), query.get('resume_wakeup_graph'))
        wake_graph = _resume_wakeup_graph(raw, request, backend, state_operators, wakeup_graph)
    elif need_wakeup and sleep_analysis.get('segments'):
        wake_graph = sleep_analysis['segments'][0]['wakeup_source_graph']
    else:
        wake_graph = dict(nodes=[], edges=[], truncated=False, frontier=[],
                          status=(
                              'below_minimum_sleep_duration' if need_wakeup else 'not_requested_'+profile),
                          causal_claim=False)
    evidence.sleep_analysis = sleep_analysis
    evidence.wakeup_source_graph = wake_graph


def _collect_priority_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    need_priority = window.policy.need_priority
    raw = window.runtime.raw
    tid = window.thread.tid
    own_points=raw.get('priorities',{}).get(tid,[])
    index=getattr(window.runtime,'fact_index',None) or FactQueryIndex()
    family=('priority-timeline',tid)
    own_prior=index.timeline_prior(family,own_points,b) if need_priority else None
    own_priority=own_prior[1] if own_prior is not None else None
    runnable_priority_durations={}
    target_runnable_intervals=[]
    if need_priority:
        for state_row in _state_window_rows(window):
            if state_row[2]!='runnable' or state_row[0]>=b or state_row[1]<=a:continue
            left=max(a,state_row[0]);right=min(b,state_row[1])
            if right<=left:continue
            target_runnable_intervals.append(dict(start_ns=left,end_ns=right,
                                                  source_lines=[state_row[3],state_row[4]]))
            prior=index.timeline_prior(family,own_points,left)
            anchors=[]
            if prior:anchors.append((left,prior[1]))
            anchors.extend((point[0],point[1]) for point in
                index.timeline_rows(family,own_points,left,right) if point[0]>left)
            for position,(segment_start,priority) in enumerate(anchors):
                segment_end=anchors[position+1][0] if position+1<len(anchors) else right
                if segment_end>segment_start:
                    runnable_priority_durations[priority]=(
                        runnable_priority_durations.get(priority,0)+segment_end-segment_start)
    evidence.resource_context.update(
        target_scheduler_priority=own_priority,
        target_runnable_intervals=target_runnable_intervals,
        target_runnable_priority_durations=[
            dict(scheduler_priority=priority,duration_ns=duration)
            for priority,duration in sorted(runnable_priority_durations.items(),
                                            key=lambda item:(-item[1],item[0]))])


def _collect_frequency_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    need_supply = window.policy.need_supply
    raw = window.runtime.raw
    index=getattr(window.runtime,'fact_index',None) or FactQueryIndex()
    if need_supply:
        timelines=index.frequency_timelines(raw.get('cpu_frequencies',{}),raw.get('cpu_frequency_limits',{}),window.runtime.backend)
        native=timelines.query([(a,b)]) if timelines is not None else None
        if native is not None:
            evidence.resource_context.update(native[0])
            return
    frequency_points=[]
    frequency_intervals=[]
    for cpu,points in (raw.get('cpu_frequencies',{}).items() if need_supply else []):
        family=('frequency-timeline',cpu)
        selected=index.timeline_rows(family,points,a,b)
        selected_points=[dict(cpu=int(cpu),timestamp_ns=p[0],frequency=p[1],source_line=p[2])
                         for p in selected]
        frequency_points.extend(selected_points)
        prior=index.timeline_prior(family,points,a)
        anchors=[]
        if prior:anchors.append((a,prior[1],prior[2],prior[0]<a))
        anchors.extend((point[0],point[1],point[2],False) for point in selected if point[0]>a)
        # The value is persistent until the next event on the same CPU.
        for position,(left,frequency,source_line,carried) in enumerate(anchors):
            right=anchors[position+1][0] if position+1<len(anchors) else b
            if right>left:
                frequency_intervals.append(dict(cpu=int(cpu),start_ns=left,end_ns=right,
                    frequency=frequency,source_line=source_line,carried_from_before_window=carried))
    frequency_limit_intervals=[]
    for cpu,points in (raw.get('cpu_frequency_limits',{}).items() if need_supply else []):
        family=('frequency-limit-timeline',cpu)
        prior=index.timeline_prior(family,points,a)
        anchors=[]
        if prior:anchors.append((a,prior[1],prior[2],prior[3],prior[0]<a))
        anchors.extend((point[0],point[1],point[2],point[3],False) for point in
            index.timeline_rows(family,points,a,b) if point[0]>a)
        for position,(left,minimum,maximum,source_line,carried) in enumerate(anchors):
            right=anchors[position+1][0] if position+1<len(anchors) else b
            if right>left:
                frequency_limit_intervals.append(dict(cpu=int(cpu),start_ns=left,end_ns=right,
                    min_frequency=minimum,max_frequency=maximum,source_line=source_line,
                    carried_from_before_window=carried))
    evidence.resource_context.update(
        cpu_frequency_points=frequency_points,
        cpu_frequency_intervals=frequency_intervals,
        cpu_frequency_limit_intervals=frequency_limit_intervals)


def _state_window_rows(window: QueryWindow):
    """Borrow exactly intersecting scheduler rows in their original order."""
    tid=window.thread.tid
    index=getattr(window.runtime,'fact_index',None) or FactQueryIndex()
    return index.span_rows(('scheduler',tid),window.runtime.raw.get('states',{}).get(tid,[]),
        tid,window.start_ns,window.end_ns,threads=lambda row:(tid,),bounds=lambda row:(row[0],row[1]))


def _collect_kernel_wait_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    need_filemap = window.policy.need_filemap
    need_kernel = window.policy.need_kernel
    raw = window.runtime.raw
    tid = window.thread.tid
    target_wait_intervals={'d':[],'io':[]}
    if need_kernel:
        for state_row in _state_window_rows(window):
            state=state_row[2]
            if state not in target_wait_intervals or state_row[0]>=b or state_row[1]<=a:continue
            left=max(a,int(state_row[0]));right=min(b,int(state_row[1]))
            if right>left:
                target_wait_intervals[state].append(dict(
                    start_ns=left,end_ns=right,source_lines=[state_row[3],state_row[4]]))
    blocked=[]
    if need_kernel:
        for event in raw.get('blocked_reasons',{}).get(tid,[]):
            wait_start=event.get('wait_start_ns');wait_end=event.get('wait_end_ns')
            event_in_window=a<=event['timestamp_ns']<b
            interval_in_window=(wait_start is not None and wait_end is not None and
                                int(wait_start)<b and int(wait_end)>a)
            if event_in_window or interval_in_window:blocked.append(dict(event))
    io_requests=[]
    if need_filemap:
        io_bounds=[(row['start_ns'],row['end_ns']) for row in target_wait_intervals['io']]
        # File identity comes only from filemap events in this first
        # version. Block request issue/complete pairs do not identify
        # a file and therefore must not participate in attribution.
        fact_index=getattr(window.runtime,'fact_index',None) or FactQueryIndex()
        events=fact_index.point_rows('filemap',raw.get('filemap_events',[]),int(tid),a,b,
            threads=lambda row:(row.get('issuer_tid'),),timestamp=lambda row:int(row['timestamp_ns']))
        for event in events:
            stamp=int(event['timestamp_ns'])
            if event.get('issuer_tid')!=int(tid) or not a<=stamp<b:continue
            matched_io_intervals=[]
            for left,right in io_bounds:
                if left<=stamp<right:matched_io_intervals.append((left,right))
            if not matched_io_intervals:continue
            request_row=dict(event,
                io_state_intervals=[dict(start_ns=left,end_ns=right)
                                    for left,right in matched_io_intervals],
                io_state_match=True)
            io_requests.append(request_row)
    evidence.kernel_wait_context.update(
        blocked_reasons=blocked,io_requests=io_requests,
        d_intervals=target_wait_intervals['d'],io_intervals=target_wait_intervals['io'])


def _collect_binder_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    need_binder = window.policy.need_binder
    raw = window.runtime.raw
    tid = window.thread.tid
    fact_index=getattr(window.runtime,'fact_index',None) or FactQueryIndex()
    binder=(fact_index.point_rows('binder',raw.get('binder_events',[]),int(tid),a,b,
        threads=lambda row:(row.get('emitter_tid'),row.get('dest_thread')),
        timestamp=lambda row:row['timestamp_ns']) if need_binder else [])
    binder_pairs=(fact_index.span_rows('binder_pairs',raw.get('binder_pairs',{}).get('pairs',[]),
        int(tid),a,b,threads=lambda row:(row.get('sender_tid'),row.get('receiver_tid'),row.get('dest_thread')),
        bounds=lambda row:(row['start_ns'],row['end_ns']),include_end=True) if need_binder else [])
    ambiguous=raw.get('binder_pairs',{}).get('ambiguous',[]) if need_binder else []
    if not isinstance(ambiguous,(list,tuple)):
        ambiguous=list(ambiguous)
    evidence.binder_context.update(
        events=binder,pairs=binder_pairs,
        ambiguous=ambiguous,
        pairing_claim=bool(binder_pairs),wait_owner_claim=False)


def _collect_cpu_activity_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    need_idle = window.policy.need_idle
    need_interrupts = window.policy.need_interrupts
    raw = window.runtime.raw
    tid = window.thread.tid
    # Keep target CPU residency as a first-class fact. Running supply
    # must be judged on the CPUs/time slices where this thread ran.
    target_running=[row for row in _state_window_rows(window)
                    if row[2]=='running' and len(row)>5 and row[5] is not None and row[0]<b and row[1]>a]
    target_running_intervals=[dict(start_ns=max(a,row[0]),end_ns=min(b,row[1]),
                                   cpu=int(row[5]),source_lines=[row[3],row[4]])
                              for row in target_running if min(b,row[1])>max(a,row[0])]
    interrupts=[]
    interrupt_events=raw.get('interrupt_intervals',[]) if need_interrupts else []
    fact_index=getattr(window.runtime,'fact_index',None)
    if fact_index is not None and target_running:
        interrupt_events=fact_index.span_rows('cpu_interrupts',interrupt_events,'all',a,b,
            threads=lambda row:('all',),bounds=lambda row:(row['start_ns'],row['end_ns']))
    from .analysis.cpu_activity_kernel import interrupt_overlaps
    measured=interrupt_overlaps(interrupt_events,target_running,a,b)
    for position,event in enumerate(interrupt_events):
        overlap=(measured[position] if measured is not None else sum(
            max(0,min(b,event['end_ns'],row[1])-max(a,event['start_ns'],row[0]))
            for row in target_running if row[5]==event['cpu']))
        if overlap:
            interrupts.append(dict(event,target_running_overlap_ns=overlap,
                                   attribution='same_cpu_inside_target_running_slice'))
    interrupt_totals={}
    for event in interrupts:
        key='%s:%s' % (event['family'],event['vector'])
        interrupt_totals[key]=interrupt_totals.get(key,0)+event['target_running_overlap_ns']
    idle_intervals=[]
    idle_totals={}
    idle_events=raw.get('cpu_idle_intervals',[]) if need_idle else []
    if fact_index is not None:
        idle_events=fact_index.span_rows('cpu_idle',idle_events,'all',a,b,
            threads=lambda row:('all',),bounds=lambda row:(row['start_ns'],row['end_ns']))
    for event in idle_events:
        overlap=max(0,min(b,event['end_ns'])-max(a,event['start_ns']))
        if overlap:
            idle_intervals.append(dict(event,overlap_ns=overlap))
            cpu=str(event['cpu']);idle_totals[cpu]=idle_totals.get(cpu,0)+overlap
    evidence.resource_context.update(
        target_running_intervals=target_running_intervals,
        interrupt_intervals=interrupts,
        interrupt_totals_ns=dict(sorted(interrupt_totals.items(),key=lambda item:(-item[1],item[0]))),
        cpu_idle_intervals=idle_intervals,
        cpu_idle_totals_ns=dict(sorted(idle_totals.items(),key=lambda item:(-item[1],item[0]))))


def _collect_thread_identity(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    raw = window.runtime.raw
    tid = window.thread.tid
    lifecycles=[]
    for life in raw.get('thread_lifecycles',{}).get(tid,[]):
        right=life.get('end_ns') if life.get('end_ns') is not None else raw.get('last_ns',b)
        if life.get('start_ns',0)<b and right>a:lifecycles.append(life)
    identity_status=('single_incarnation' if len(lifecycles)==1 else
                     'multiple_incarnations' if len(lifecycles)>1 else 'lifecycle_unavailable')
    evidence.thread_identity.update(status=identity_status,incarnations=lifecycles)
    from .analysis.thread_business import scope_context
    context=scope_context(raw,tid,evidence.functions,evidence.thread_identity)
    if context is not None:evidence.additional['thread_business_context']=context


def _collect_scheduler_constraints(window: QueryWindow, evidence: CollectedEvidence) -> None:
    from .next_info import constraint_context
    if window.runtime.raw.get('_analysis_platform')=='aosp':return
    evidence.resource_context.update(constraint_context(window.runtime.raw,window.thread.tid,
                                                        window.start_ns,window.end_ns))


def _collect_runnable_supply(window: QueryWindow, evidence: CollectedEvidence) -> None:
    frequency_intervals = evidence.resource_context['cpu_frequency_intervals']
    local = window.local
    raw = window.runtime.raw
    runnable_competing_by_local = window.thread.runnable_competing_by_local
    target_runnable_intervals = evidence.resource_context['target_runnable_intervals']
    index=window.runtime.fact_index
    maximum_frequency=index.maximum_frequency(raw.get('cpu_frequencies',{}),raw.get('cpu_frequency_limits',{}))
    runnable_threads=sorted(runnable_competing_by_local.get(local,{}).values(),
        key=lambda item:(-item['running_ns'],item['thread_id']))[:20]
    from .analysis.frequency_kernel import competitor_supplies
    states=[state_rows_in_window(raw,item['thread_id'],window.start_ns,window.end_ns) for item in runnable_threads]
    numeric=competitor_supplies(states,target_runnable_intervals,frequency_intervals,maximum_frequency)
    runnable_threads=[_project_supply(item,*(value if value is not None else
        _reference_competitor_supply(rows,target_runnable_intervals,frequency_intervals,maximum_frequency)),maximum_frequency)
        for item,rows,value in zip(runnable_threads,states,numeric)]
    evidence.resource_context.update(
        runnable_running_threads=runnable_threads,max_observed_cpu_frequency=maximum_frequency)


def _collect_network_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    raw = window.runtime.raw
    tid = window.thread.tid
    requests=[request for request in raw.get('network_requests') or []
        if ((request.get('relationship') or {}).get('waiting_thread_id')==int(tid)
            or request.get('thread_id')==int(tid))
        and request.get('start_ns',b)<b and request.get('end_ns',a)>a]
    if requests:
        projected=[]
        for request in requests:
            relation=request.get('relationship') or {}
            links=[dict(start_ns=max(a,span['start_ns']),end_ns=min(b,span['end_ns']))
                for span in relation.get('intervals') or []
                if min(b,span['end_ns'])>max(a,span['start_ns'])]
            projected.append(dict(request,relationship=dict(relation,intervals=links)))
        evidence.additional['network_requests']=projected


def _collect_scenario_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    a = window.start_ns
    b = window.end_ns
    backend = window.runtime.backend
    calls = evidence.functions
    query = window.query
    raw = window.runtime.raw
    tid = window.thread.tid
    if query.get('_skip_scenario_evidence'):return
    from .analysis.explanations import collect_evidence,frequency_limit_records
    limits=frequency_limit_records(raw,int(tid),a,b) if raw.get('cpu_frequency_limits') else []
    if raw.get('scenario_records') or limits or any(needs_state_intervals(call.get('name')) for call in calls):
        scenario=collect_evidence(raw,int(tid),a,b,query,backend,query_snapshot,limit_records=limits)
        if scenario['records'] or scenario['audit'] or scenario['endpoint_pairs']:
            evidence.additional['scenario_evidence']=scenario


def _collect_causal_frame_functions(raw, sleep_analysis, backend,
                                    state_operator: Callable[[str], IntervalQuery]):
    """Collect only ranked wakeup-chain contributions within attributed intervals."""
    # Wakeup-chain ranking supplies the causal association and
    # exclusive responsibility intervals. Inspect the leading
    # contributors instead of projecting arbitrary overlapping
    # worker activity onto the frame.
    causal_threads = []
    for blocker in (sleep_analysis.get('blocker_ranking') or [])[:4]:
        blocker_tid = str(blocker.get('thread_id') or '')
        contribution = int(blocker.get('contribution_ns') or 0)
        if contribution < 2_000_000 or not blocker_tid:
            continue
        if blocker.get('result'):
            blocker_functions = (blocker['result'].get('functions') or [])
        else:
            blocker_functions = []
            intervals = [(int(item['start_ns']), int(item['end_ns']))
                         for item in blocker.get('intervals') or []]
            source_functions = raw.get('functions', {}).get(blocker_tid, [])
            ranges = [(item['start_ns'], item['end_ns']) for item in source_functions]
            pairs = interval_pairs(ranges, intervals, backend) if intervals and ranges else []
            spans = []
            for interval_index, function_index in pairs:
                left = max(intervals[interval_index][0], ranges[function_index][0])
                right = min(intervals[interval_index][1], ranges[function_index][1])
                if right > left:
                    spans.append((function_index, left, right))
            state_values = state_operator(blocker_tid).query(
                [(left, right) for _, left, right in spans], backend) if spans else []
            for (function_index, left, right), stats in zip(spans, state_values):
                item = source_functions[function_index]
                blocker_functions.append(dict(item, start_ns=left, end_ns=right,
                                              thread_id=int(blocker_tid),
                                              states_ns={state: int(value)
                                                         for state, value in zip(STATES, stats)},
                                              complete=int(stats[-1]) == 0,
                                              marker_complete=bool(item.get('marker_complete', True))))
        causal_threads.append(dict(thread_id=int(blocker_tid),
                                   thread_name=blocker.get('thread_name') or '',
                                   contribution_ns=contribution, functions=blocker_functions))
    return causal_threads


def _collect_linked_render_functions(raw, tid, frame_vsync, a, b, backend,
                                     state_operator: Callable[[str], IntervalQuery]):
    """Measure only an unambiguous matching RenderThread frame in the same process."""
    # RenderThread belongs to the same application process, unlike
    # nearby RenderService work. Keep its evidence separate from
    # the selected thread's deterministic scheduler facts.
    process_id = raw.get('thread_process_ids', {}).get(tid)
    render_functions = []
    fact_index=raw.get('_fact_query_index') or FactQueryIndex()
    functions=raw.get('functions', {})
    frame_functions=fact_index.frame_functions(functions)
    if process_id is not None:
        for related_tid in raw.get('functions', {}):
            related_name=raw.get('thread_names', {}).get(related_tid,'<...>')
            if (related_tid == tid or
                    raw.get('thread_process_ids', {}).get(related_tid) != process_id):
                continue
            related_rows = raw.get('functions', {}).get(related_tid, [])
            candidates=(frame_functions.thread_draws(related_tid).get(int(frame_vsync),())
                        if frame_vsync is not None else ())
            linked_frames = [item for item in candidates
                             if item.get('marker_complete', True) and
                             item['start_ns'] < b and item['end_ns'] > a]
            if len(linked_frames) != 1:
                continue
            linked = linked_frames[0]
            selected=fact_index.span_rows(('render-functions',related_tid),related_rows,
                related_tid,a,b,threads=lambda row:(related_tid,),
                bounds=lambda row:(row['start_ns'],row['end_ns']))
            clipped = []
            for item in selected:
                left = max(a, item['start_ns'])
                right = min(b, item['end_ns'])
                if (right > left and item['start_ns'] >= linked['start_ns'] and
                        item['end_ns'] <= linked['end_ns']):
                    clipped.append((item, left, right))
            related_stats = state_operator(related_tid).query(
                [(left, right) for _, left, right in clipped], backend) if clipped else []
            for (item, left, right), stats in zip(clipped, related_stats):
                complete = int(stats[-1]) == 0
                render_functions.append(dict(item, start_ns=left, end_ns=right,
                                             thread_id=int(related_tid), thread_name=related_name,
                                             association='vsync_linked_render_thread',
                                             states_ns={state: int(value)
                                                        for state, value in zip(STATES, stats)},
                                             complete=complete, marker_complete=bool(item.get('marker_complete', True))))
    return render_functions


def _frame_dependency_ids(render_functions, causal_threads, sleep_analysis):
    """Project the existing dependency order without inferring additional relationships."""
    dependency_ids = []
    dependency_ids.extend(row['thread_id'] for row in render_functions)
    dependency_ids.extend(row['thread_id'] for row in causal_threads)
    top_blocker = (sleep_analysis.get('top_blocker') or {}).get('thread_id')
    if top_blocker is not None:
        dependency_ids.append(top_blocker)
    for segment in sleep_analysis.get('segments') or []:
        for node in (segment.get('wakeup_source_graph') or {}).get('nodes') or []:
            if node.get('thread_id') is not None:
                dependency_ids.append(node['thread_id'])
    return dependency_ids


def _collect_frame_evidence(window: QueryWindow, evidence: CollectedEvidence) -> None:
    """Compose causal and frame-linked facts before the existing chart projection."""
    query = window.query
    if not query.get('include_frame_trace'):
        return
    raw, backend = window.runtime.raw, window.runtime.backend
    a, b = window.start_ns, window.end_ns
    tid = window.thread.tid
    causal_threads = _collect_causal_frame_functions(raw, evidence.sleep_analysis, backend,
                                                     window.runtime.state_operator)
    evidence.additional['causal_dependency_functions'] = causal_threads
    render_functions = _collect_linked_render_functions(raw, tid, query.get('frame_vsync_id'), a, b,
                                                        backend, window.runtime.state_operator)
    evidence.additional['associated_render_functions'] = render_functions
def _assemble_query_result(window: QueryWindow, evidence: CollectedEvidence):
    raw = window.runtime.raw
    tid = window.thread.tid
    row = window.thread.totals[window.local]
    # Projection retains the established public field order and schema.
    resource_keys = (
        'top_running_threads', 'target_scheduler_priority', 'cpu_frequency_points',
        'target_runnable_intervals', 'target_runnable_priority_durations',
        'runnable_running_threads', 'priority_semantics', 'target_running_intervals',
        'max_observed_cpu_frequency', 'cpu_frequency_intervals',
        'cpu_frequency_limit_intervals', 'interrupt_intervals', 'interrupt_totals_ns',
        'cpu_idle_intervals', 'cpu_idle_totals_ns')
    result = dict(window.runtime.queries[window.position],
                  states_ns={state: int(value) for state, value in zip(STATES, row)},
                  unknown_ns=int(row[-1]), functions=evidence.functions, quality=raw['quality'],
                  thread_name=raw.get('thread_names', {}).get(tid, ''),
                  thread_identity=evidence.thread_identity, investigation_profile=window.policy.profile,
                  frame_timeline=frame_timeline(evidence.functions, int(
                      tid), raw.get('thread_names', {}).get(tid, '')),
                  resource_context={key: evidence.resource_context[key] for key in resource_keys},
                  kernel_wait_context=evidence.kernel_wait_context, binder_context=evidence.binder_context,
                  wakeup_source_graph=evidence.wakeup_source_graph, sleep_investigation=evidence.sleep_analysis,
                  causal_claim=False)
    result.update(evidence.additional)
    # Only annotate the already selected top competitors, never scan/label the
    # whole Trace or change their numeric contribution/ranking.
    from .analysis.thread_business import scope_context
    contexts={}
    for family in ('top_running_threads','runnable_running_threads'):
        rows=[]
        for item in result['resource_context'].get(family) or []:
            competitor=item['thread_id']
            if competitor not in contexts:
                lives=[life for life in raw.get('thread_lifecycles',{}).get(str(competitor),[])
                       if life.get('start_ns',0)<window.end_ns and
                       (life.get('end_ns') if life.get('end_ns') is not None else raw.get('last_ns',window.end_ns))>window.start_ns]
                identity={'status':'multiple_incarnations'} if len(lives)>1 else {}
                contexts[competitor]=scope_context(raw,competitor,[],identity)
            context=contexts[competitor]
            rows.append(dict(item,thread_business_context=context) if context else item)
        result['resource_context'][family]=rows
    if 'investigation_profiles' in window.query:
        result['investigation_profiles']=list(window.query['investigation_profiles'])
    for key in ('_sleep_investigation_path','_sleep_investigation_budget','_attributed_interval_ns',
                '_skip_sleep_investigation','_sleep_scope_intervals','_single_thread_scope'):
        result.pop(key,None)
    for key in ('next_info_epochs','constraint_cpu_running','constraint_runnable_intervals','constraint_cpu_idle'):
        if key in evidence.resource_context:result['resource_context'][key]=evidence.resource_context[key]
    if window.query.get('include_scheduler_transitions'):
        result['scheduler_transitions']=scheduler_transitions(
            state_rows_in_window(raw,tid,window.start_ns,window.end_ns),window.start_ns,window.end_ns)
    return result


_WINDOW_EVIDENCE_COLLECTORS: Tuple[EvidenceCollector, ...] = (
    _collect_sleep_evidence,
    _collect_priority_evidence,
    _collect_frequency_evidence,
    _collect_kernel_wait_evidence,
    _collect_binder_evidence,
    _collect_cpu_activity_evidence,
    _collect_thread_identity,
    _collect_scheduler_constraints,
    _collect_runnable_supply,
    _collect_network_evidence,
    _collect_scenario_evidence,
    _collect_frame_evidence,
)


def query_snapshot(raw, queries, backend):
    """Shared query facade: hydrate once, batch intervals, collect and project facts."""
    # A frame participant can have a different dominant state. Collect the
    # existing shared evidence families for both, not just the main's branch.
    if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
        if not queries:
            return []
        return query_snapshot(_hydrate_query_facts(raw, queries,prepare_states=backend in ('cpp','numpy')), queries, backend)
    from .aosp_frame_identity import frame_id
    def android_frame_query(query):
        if (not (query.get('include_frame_trace') or query.get('frame_vsync_id') is not None)
                or query.get('_single_thread_scope') or query.get('analysis_depth','deep')=='shallow'
                or raw.get('_analysis_platform') in ('harmony','openharmony')): return False
        if query.get('frame_vsync_id') is not None: return True
        a,b=_query_bounds_ns(query)
        return any(frame_id(row.get('name')) is not None and row['start_ns']<b and row['end_ns']>a
                   for row in raw.get('functions',{}).get(str(query['thread_id']),[]))
    queries=[dict(query,investigation_profile='all',investigation_profiles=['all'])
             if android_frame_query(query) else query for query in queries]
    grouped = _group_query_windows(queries)
    fact_index = raw.get('_fact_query_index')
    if fact_index is None:
        # Caller-owned mutable facts get a fresh index on every batch. Only
        # hydration-owned immutable generations retain runtime accelerators.
        fact_index = FactQueryIndex()
        # Borrow lists into a fresh generation header; caller-owned mutable
        # inputs still receive a fresh index on every facade invocation.
        raw=dict(raw,_fact_query_index=fact_index)

    with fact_index.query_scope():
        return _query_registered_snapshot(raw,queries,backend,grouped,fact_index)


def _query_registered_snapshot(raw,queries,backend,grouped,fact_index):
    """Query consumers borrow the same validated source within this invocation."""
    results=[None]*len(queries);state_operators={}

    def state_operator(tid):
        key = str(tid)
        if key not in state_operators:
            state_operators[key] = fact_index.state_operator(
                key,raw['states'].get(key,[]),STATES,StateDurationOperator)
        return state_operators[key]

    runtime = QueryRuntime(raw, queries, backend, state_operators, state_operator, fact_index)
    source_measurements=_measure_source_queries(runtime,grouped)
    for tid, items in grouped.items():
        measured = source_measurements.get(tid)
        if measured is None:measured = _measure_thread_queries(runtime, tid, items)
        for local, (position, a, b) in enumerate(items):
            window = QueryWindow(runtime, measured, local, position, a, b,
                                 EvidencePolicy.for_query(queries[position]))
            evidence = CollectedEvidence(_query_function_calls(window))
            from .analysis.priority import scheduler_semantics
            evidence.resource_context.update(
                top_running_threads=measured.competing_by_local.get(local, [])[:20],
                priority_semantics=scheduler_semantics(raw))
            for collect in _WINDOW_EVIDENCE_COLLECTORS:
                collect(window, evidence)
            result = _assemble_query_result(window, evidence)
            from .analysis.frame_scope import compose_frame_scope
            results[position] = compose_frame_scope(
                raw, window.query, result, a, b,
                lambda facts, requests: query_snapshot(facts, requests, backend),
                _merge_interval_results, _subtract_intervals)
            if window.query.get('include_frame_trace'):
                result = results[position]
                if result.get('android_frame_scope'):
                    result['causal_dependency_functions'] = _collect_causal_frame_functions(
                        raw,result['sleep_investigation'],backend,window.runtime.state_operator)
                dependency_ids = _frame_dependency_ids(
                    result.get('associated_render_functions') or [],
                    result.get('causal_dependency_functions') or [],result.get('sleep_investigation') or {})
                if result.get('android_frame_scope'):
                    render_tid = result['android_frame_scope']['render_thread_id']
                    top = (result.get('sleep_investigation') or {}).get('top_blocker') or {}
                    priority = [render_tid]+([top['thread_id']] if top.get('thread_id') is not None else [])
                    dependency_ids = list(dict.fromkeys(priority+dependency_ids))
                result['frame_trace_window'] = frame_trace_window(raw,int(tid),
                    int(window.query.get('frame_start_ns',a)),int(window.query.get('frame_end_ns',b)),
                    evidence.functions,dependency_thread_ids=dependency_ids
                    ) if window.query.get('include_trace_window',True) else None
    return results


def run_trace(entry,cache_path,backend='numpy',analysis_version='interval-states/1'):
    started=perf_counter(); path=Path(entry['path']).resolve()
    digest=file_digest(path)
    source_ms=(perf_counter()-started)*1000
    cache=StageCache(cache_path)
    # Actual parser code changes invalidate facts, independently of downstream rules.
    parser_version=['snapshot/2',file_digest(native_trace.__file__),file_digest(__file__)]
    parsed=cache.run('parse',parser_version,dict(path=str(path),sha256=digest),lambda:snapshot(path,digest))
    from . import interval_ops
    queried=cache.run('query',[analysis_version,backend,file_digest(__file__),file_digest(interval_ops.__file__)],
        dict(side=entry['side'],trace_id=entry['trace_id'],queries=entry['queries']),
        lambda:query_snapshot(parsed.value,entry['queries'],backend),dependencies=[parsed.key])
    return dict(side=entry['side'],trace_id=entry['trace_id'],path=str(path),
        source_sha256=digest,parse_key=parsed.key,query_key=queried.key,results=queried.value,
        metrics=[dict(stage='source_hash',cache_hit=False,elapsed_ms=round(source_ms,3))]+cache.metrics)


def _worker(args):
    entry,cache_path,backend,version=args
    try:
        return dict(status='available',**run_trace(entry,cache_path,backend,version))
    except Exception as exc:
        return dict(status='failed',side=entry.get('side'),trace_id=entry.get('trace_id'),
                    error_type=type(exc).__name__,error=str(exc))


def run_manifest(manifest,cache_path,backend='numpy',workers=1,analysis_version='interval-states/1'):
    if isinstance(workers,bool) or not isinstance(workers,int) or not 1<=workers<=8:
        raise ValueError('workers must be between 1 and 8; size for available memory')
    manifest=Path(manifest).resolve()
    data=json.loads(manifest.read_text(encoding='utf-8'))
    entries=data['traces']; tasks=[]; identities=set()
    for raw in entries:
        entry=dict(raw); identity=(entry['side'],entry['trace_id'])
        if entry['side'] not in ('baseline','target') or identity in identities:
            raise ValueError('invalid side or duplicate trace identity')
        identities.add(identity)
        path=Path(entry['path'])
        entry['path']=str(path if path.is_absolute() else manifest.parent/path)
        tasks.append((entry,str(Path(cache_path).resolve()),backend,analysis_version))
    started=perf_counter()
    if workers==1:
        result=list(map(_worker,tasks))
    else:
        # One Trace per process task: preserve ordering within each Trace.
        with ProcessPoolExecutor(max_workers=workers,mp_context=get_context('spawn')) as pool:
            result=list(pool.map(_worker,tasks,chunksize=1))
    return dict(schema='trace-vnext-results/1',synthetic=data.get('synthetic',False),
        backend=backend,workers=workers,elapsed_ms=round((perf_counter()-started)*1000,3),
        traces=result,capabilities=['text_trace','state_intersections','marker_functions'],
        unsupported=['frame_identification','jank_root_cause','binder_owner','io_file_attribution',
                     'cross_scenario_reasoning','production_report'])
