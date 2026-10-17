"""Saved-result labels and presentation only; analysis decisions belong to C++."""

from copy import deepcopy

LABELS={'network_dns':'DNS解析耗时','network_connect':'网络连接建立耗时',
        'network_tls':'TLS握手耗时','network_response_wait':'网络响应等待',
        'network_transfer':'网络响应接收耗时','network_processing':'网络响应处理耗时',
        'network_wait':'网络等待阻塞关键路径'}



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
