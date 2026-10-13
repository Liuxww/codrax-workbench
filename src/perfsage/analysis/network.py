"""Evidence-based network phases shared by frame, interval and startup analysis.

Public contracts: OpenHarmony 5 HttpResponse.performanceTiming and Android
Cronet RequestFinishedInfo.Metrics. A request's lifetime alone is not a cause.
"""
import math
import re
from copy import deepcopy
from .impact import mechanism_impact_threshold
from ..trace_markers import is_counter_event, is_non_stack_marker

HARMONY_SOURCE='https://github.com/openharmony/communication_netstack/blob/OpenHarmony-5.0.0-Release/frameworks/js/napi/http/http_exec/src/http_exec.cpp'
CRONET_SOURCE='https://developer.android.com/develop/connectivity/cronet/reference/org/chromium/net/RequestFinishedInfo.Metrics'
LABELS={'network_dns':'DNS解析耗时','network_connect':'网络连接建立耗时',
        'network_tls':'TLS握手耗时','network_response_wait':'网络响应等待',
        'network_transfer':'网络响应接收耗时','network_processing':'网络响应处理耗时',
        'network_wait':'网络等待阻塞关键路径'}
# Deliberately exclude generic read/recv/poll/connect: these can be local IPC.
_FUNCTIONS=[('network_dns',re.compile(r'(?:^|[ :.#])(?:getaddrinfo|android_getaddrinfofornet|InetAddress[.#]getAllByName)(?:\b|[ (])')),
    ('network_connect',re.compile(r'(?:tcp_v[46]_connect|Socket[.#]connect)(?:\b|[ (])')),
    ('network_tls',re.compile(r'(?:SSL_connect|SSL_do_handshake|ConscryptEngine[.#]beginHandshake)(?:\b|[ (])')),
    ('network_response_wait',re.compile(r'(?:tcp_recvmsg|SocketInputStream[.#](?:read|socketRead0)|SSL_read)(?:\b|[ (])')),
    ('network_processing',re.compile(r'HttpExec::(?:BuildRequestCallback|RequestCallback)(?:\b|[ (])'))]


def network_function_kind(name):
    return next((kind for kind,pattern in _FUNCTIONS if pattern.search(str(name or ''))),None)


def network_state_intervals(states,start_ns,end_ns,kind):
    selected={'running'} if kind=='network_processing' else {'sleep','io','d'}
    return [dict(start_ns=max(start_ns,row[0]),end_ns=min(end_ns,row[1]))
        for row in states if row[2] in selected and min(end_ns,row[1])>max(start_ns,row[0])]


def _union(intervals):
    from .interval_set_kernel import union_values
    numeric=union_values(intervals)
    if numeric is not None:return numeric
    merged=[]
    for a,b in sorted(intervals):
        if b<=a:continue
        if merged and a<=merged[-1][1]:merged[-1][1]=max(b,merged[-1][1])
        else:merged.append([a,b])
    return merged


def _intersections(left,right):
    if (not isinstance(left,(list,tuple)) or not isinstance(right,(list,tuple)) or
            min(len(left),len(right))<2 or len(left)*len(right)<=128):
        return _union([(max(a,c),min(b,d)) for a,b in left for c,d in right if min(b,d)>max(a,c)])
    left,right=_union(left),_union(right)
    first=second=0;result=[]
    while first<len(left) and second<len(right):
        a,b=left[first];c,d=right[second]
        start,end=max(a,c),min(b,d)
        if end>start:result.append((start,end))
        if b<=d:first+=1
        else:second+=1
    return _union(result)


def _number(value):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
        raise ValueError('network timing must be a finite number')
    if value<0:raise ValueError('network timing must be nonnegative')
    return value


def request_phases(request):
    """Normalize public timing semantics; unavailable stages stay unavailable.

    A simple cumulative breakdown requires one attempt without redirects.
    Cronet connect includes TLS, so TCP ends at SSL start when available.
    """
    start=int(_number(request['start_ns']));end=int(_number(request['end_ns']))
    if end<=start:raise ValueError('network request end must exceed start')
    kind=request.get('timing_kind');timing=request.get('timings') or {}
    phases=[]
    def add(identity,a,b):
        if a is None or b is None:return
        a=int(_number(a));b=int(_number(b))
        if b<a:raise ValueError('network timing order is invalid')
        if a<start or b>end:raise ValueError('network phase outside request')
        if b>a:phases.append(dict(mechanism=identity,start_ns=a,end_ns=b))
    if kind=='phase_intervals_ns':
        for phase in request.get('phases') or []:
            if phase.get('mechanism') not in LABELS:raise ValueError('unknown network phase')
            add(phase['mechanism'],phase.get('start_ns'),phase.get('end_ns'))
    elif kind=='harmony_cumulative_ms':
        if request.get('redirect_count',0) or _number(timing.get('redirectTiming',0))>0:return []
        def stamp(key):
            value=timing.get(key)
            return None if value is None else start+int(round(_number(value)*1e6))
        dns,tcp,tls,send,receive,finish=[stamp(key) for key in (
            'dnsTiming','tcpTiming','tlsTiming','firstSendTiming','firstReceiveTiming','totalFinishTiming')]
        milestones=[value for index,value in enumerate((dns,tcp,tls,send,receive,finish,stamp('totalTiming')))
            if value is not None and not (index in (1,2) and value==start)]
        if any(value<start or value>end for value in milestones) or milestones!=sorted(milestones):
            raise ValueError('network cumulative milestones are invalid')
        # Zero connect/TLS on reused sockets denotes an absent stage.
        if not request.get('socket_reused'):
            add('network_dns',start,dns)
            add('network_connect',dns,tcp if tcp!=start else None)
            add('network_tls',tcp,tls if tls!=start else None)
        add('network_response_wait',send,receive)
        add('network_transfer',receive,finish)
        add('network_processing',finish,stamp('totalTiming'))
    elif kind=='cronet_timestamps_ns':
        if request.get('redirect_count',0):return []
        stamps=[int(_number(value)) for key,value in timing.items()
            if key.endswith('_ns') and value is not None]
        if any(value<start or value>end for value in stamps):
            raise ValueError('network timestamps outside request')
        stamp=lambda key:timing.get(key)
        if not request.get('socket_reused'):
            add('network_dns',stamp('dns_start_ns'),stamp('dns_end_ns'))
            add('network_connect',stamp('connect_start_ns'),
                stamp('ssl_start_ns') if stamp('ssl_start_ns') is not None else stamp('connect_end_ns'))
            add('network_tls',stamp('ssl_start_ns'),stamp('ssl_end_ns'))
        # Cronet response_start is completion of response headers, not an
        # independently measured server processing duration.
        add('network_response_wait',stamp('sending_end_ns'),stamp('response_start_ns'))
        add('network_transfer',stamp('response_start_ns'),stamp('request_end_ns'))
    elif kind is not None:raise ValueError('unknown network timing kind')
    return phases


def network_analysis(observation,result,policy=None):
    from .mechanism_kernel import analyze
    native=analyze(observation,result,policy,component='network')
    return native if native is not None else _network_analysis_oracle(observation,result,policy)


def _network_analysis_oracle(observation,result,policy=None):
    """Return supported causes and auditable rejected network evidence."""
    policy=policy or {};minimum=max(1,int(_number(policy.get('network_min_duration_ms',1))*1e6))
    tid=observation.get('thread_id');start=int(observation.get('start_ns') or 0)
    end=int(observation.get('end_ns') or 0)
    if end<=start or observation.get('supply_judgment_scope')=='sleep_blocker':
        start=int(result.get('start_time_us',0)*1000);end=int(result.get('end_time_us',0)*1000)
        if result.get('network_scope_ns'):start,end=result['network_scope_ns']
    if end<=start:return [],[]
    causes=[];diagnostics=[]
    def cause(identity,intervals,request_id,source,marker=None,phases=None,budget=None):
        intervals=_union(intervals);duration=sum(b-a for a,b in intervals) if budget is None else budget
        if duration<minimum:return
        detail=dict(request_id=str(request_id),impact_duration_ns=duration,
            intervals=[dict(start_ns=a,end_ns=b) for a,b in intervals],phases=phases or [],
            marker=marker,source_url=source)
        causes.append(dict(mechanism=identity,status='supported',candidate_impact_ns=duration,
            reason='%s；调用或依赖区间内影响 %.2f ms；请求 %s' % (LABELS[identity],duration/1e6,request_id),
            network_detail=detail))
        return causes[-1]
    for index,request in enumerate(result.get('network_requests') or []):
        if not isinstance(request,dict):
            diagnostics.append(dict(request_id=index,reason='network_timing_invalid',detail='request must be an object'));continue
        identity=request.get('request_id',index)
        try:
            if request.get('request_id') is None:raise ValueError('network request identity missing')
            phases=request_phases(request)
            relation=request.get('relationship') or {}
            if relation.get('kind') not in ('synchronous_call','await_result') or relation.get('waiting_thread_id')!=tid:
                diagnostics.append(dict(request_id=identity,reason='network_critical_path_link_missing'));continue
            if relation.get('kind')=='synchronous_call' and request.get('thread_id')!=tid:
                diagnostics.append(dict(request_id=identity,reason='network_synchronous_thread_mismatch'));continue
            links=[]
            for interval in relation.get('intervals') or []:
                a=int(_number(interval['start_ns']));b=int(_number(interval['end_ns']))
                if b<=a:raise ValueError('network dependency interval is invalid')
                links.append((max(a,start,int(request['start_ns'])),min(b,end,int(request['end_ns']))))
            links=_union(links)
            if not links:
                diagnostics.append(dict(request_id=identity,reason='network_dependency_intervals_missing'));continue
            source=HARMONY_SOURCE if request.get('timing_kind')=='harmony_cumulative_ms' else CRONET_SOURCE
            stage_spans={}
            for phase in phases:
                spans=_intersections(links,[(phase['start_ns'],phase['end_ns'])])
                stage_spans.setdefault(phase['mechanism'],[]).extend(spans)
            ranked=[]
            for mechanism,spans in stage_spans.items():
                spans=_union(spans)
                ranked.append((sum(b-a for a,b in spans),mechanism,spans))
            if ranked and max(ranked)[0]>=minimum:
                _,mechanism,spans=max(ranked)
                cause(mechanism,spans,identity,source,phases=phases)
            else:
                cause('network_wait',links,identity,source,phases=phases)
                if not phases:diagnostics.append(dict(request_id=identity,reason='network_phase_timing_unavailable'))
        except (ValueError,KeyError,TypeError,OverflowError,AttributeError) as exc:
            diagnostics.append(dict(request_id=identity,reason='network_timing_invalid',detail=str(exc)))
    # A synchronous function plus measured waiting is stronger than a name
    # alone. Async HttpRequest markers are observations, never stack waits.
    for function in result.get('functions') or []:
        if is_counter_event(function):continue
        name=str(function.get('name') or '');kind=network_function_kind(name)
        if not kind:
            if function.get('async_marker') and re.match(r'^(?:H:)?HttpRequest_',name):
                diagnostics.append(dict(request_id=function.get('cookie'),reason='network_critical_path_link_missing'))
            continue
        if is_non_stack_marker(function):
            diagnostics.append(dict(request_id=function.get('cookie'),reason='network_critical_path_link_missing'));continue
        if function.get('marker_complete') is False:
            diagnostics.append(dict(request_id=function.get('id'),reason='network_function_marker_incomplete'));continue
        if function.get('thread_id') is not None and function['thread_id']!=tid:continue
        if not function.get('scheduler_coverage_complete',function.get('complete',False)):
            diagnostics.append(dict(request_id=function.get('id'),reason='network_scheduler_evidence_incomplete'));continue
        a=max(start,int(function.get('start_ns') or 0));b=min(end,int(function.get('end_ns') or 0))
        if b<=a:continue
        states=function.get('states_ns') or {}
        measured=(int(states.get('running') or 0) if kind=='network_processing' else
                  sum(int(states.get(state) or 0) for state in ('sleep','io','d')))
        measured=min(b-a,measured)
        if measured<minimum:continue
        spans=_intersections([(a,b)],[(row['start_ns'],row['end_ns'])
            for row in function.get('network_state_intervals') or []])
        # A budget without exact state intervals cannot locate the wait.
        item=cause(kind,spans,'%s:%s'%(tid,function.get('id',name)),
            HARMONY_SOURCE if kind=='network_processing' else CRONET_SOURCE,marker=name,
            budget=None if spans else measured)
        if item:
            item['network_detail']['trace_markers']=[dict(thread_id=tid,name=name,start_ns=a,end_ns=b)]
    # Nested callbacks can describe the same state interval. Aggregate exact
    # spans once; retain only the largest budget when their positions are unknown.
    grouped={};requests=[]
    for item in causes:
        detail=item['network_detail']
        if not detail.get('marker'):
            requests.append(item);continue
        grouped.setdefault(item['mechanism'],[]).append(item)
    causes=requests
    for kind,items in grouped.items():
        item=deepcopy(max(items,key=lambda row:row['candidate_impact_ns']))
        exact=all(row['network_detail']['intervals'] for row in items)
        spans=_union([(span['start_ns'],span['end_ns']) for row in items
            for span in row['network_detail']['intervals']]) if exact else []
        if exact:
            duration=sum(b-a for a,b in spans)
            item['candidate_impact_ns']=duration
            item['network_detail']['impact_duration_ns']=duration
            item['network_detail']['intervals']=[dict(start_ns=a,end_ns=b) for a,b in spans]
            item['reason']='%s；调用区间内影响 %.2f ms'%(LABELS[kind],duration/1e6)
        item['network_detail']['trace_markers']=[marker for row in items
            for marker in row['network_detail']['trace_markers']]
        causes.append(item)
    causes.sort(key=lambda item:(-item['candidate_impact_ns'],item['mechanism']))
    explanations={
        'network_critical_path_link_missing':'网络请求缺少与当前线程关键路径的明确依赖关联',
        'network_synchronous_thread_mismatch':'同步网络调用与等待线程不一致',
        'network_dependency_intervals_missing':'缺少与当前分析区间相交的网络依赖区间',
        'network_phase_timing_unavailable':'已确认网络等待，但缺少可拆分阶段的计时信息',
        'network_function_marker_incomplete':'网络调用标记不完整，无法确认调用区间',
        'network_scheduler_evidence_incomplete':'网络调用区间的调度覆盖不完整，无法确认等待或执行时长',
        'network_timing_invalid':'网络计时字段缺失、无效或不属于同一时间轴'}
    for item in diagnostics:item['explanation']=explanations[item['reason']]
    return causes,diagnostics


def interval_network_hypotheses(finding,policy=None):
    causes,_=network_analysis(finding,finding.get('result') or {},policy)
    return [dict(root_cause=LABELS[h['mechanism']],root_cause_id=h['mechanism'],
        evidence=h['reason'],impact_duration_ms=h['candidate_impact_ns']/1e6,
        source='trace_network',source_url=h['network_detail']['source_url'],
        thread_id=finding.get('thread_id'),start_ns=finding['start_ns'],end_ns=finding['end_ns'],
        network_detail=h['network_detail'],trace_markers=h['network_detail'].get('trace_markers') or []) for h in causes
        if h['candidate_impact_ns']>=mechanism_impact_threshold(finding['start_ns'],finding['end_ns'],policy)]


def add_network_tracks(chart,start_ns,end_ns,causes):
    """Keep asynchronous request phases on independent semantic tracks."""
    chart=deepcopy(chart)
    if chart is None:return None
    pending=list(causes)
    while pending:
        cause=pending.pop(0)
        nested=(cause.get('sleep_detail') or {}).get('root_cause')
        if nested:pending.append(nested)
        detail=cause.get('network_detail') or {};identity=detail.get('request_id')
        if detail.get('marker'):continue
        phases=detail.get('phases') or [dict(mechanism='network_wait',**row)
            for row in detail.get('intervals') or []]
        if not phases:continue
        key='network:'+str(identity)
        if any(track.get('thread_key')==key for track in chart.get('tracks') or []):continue
        events=[]
        for index,phase in enumerate(phases):
            a=max(start_ns,phase['start_ns']);b=min(end_ns,phase['end_ns'])
            if b<=a:continue
            event_id='%s:%s'%(key,index)
            events.append(dict(id=event_id,name=LABELS[phase['mechanism']],start_ms=(a-start_ns)/1e6,
                end_ms=(b-start_ns)/1e6,depth=0,clipped=a!=phase['start_ns'] or b!=phase['end_ns']))
            if any(min(b,row['end_ns'])>max(a,row['start_ns']) for row in detail.get('intervals') or []):
                chart.setdefault('evidence_events',[]).append(dict(id=event_id,label=LABELS[phase['mechanism']]))
        if events:chart.setdefault('tracks',[]).append(dict(thread_key=key,thread_name='网络请求',kind='slice',events=events))
    return chart
