"""Shared startup milestone semantics: submission is not presentation."""

RESPONSE_PROXIES={
    'startActivityInner_system_request_proxy',
    'startActivity_proxy',
    'first_application_startup_work_proxy',
    'launcher_swapBuffers',
    'desktop_presentation_not_observed',
}


def first_frame_label(row):
    # Render the producer's recorded endpoint; never infer presentation from
    # a submission, a wait ending, or the presence of a timestamp.
    endpoint=row.get('first_frame_endpoint')
    if endpoint is not None:
        if endpoint.get('status')!='observed':return '首帧未观测'
        source=endpoint.get('kind')
    else:
        # Saved reports predating endpoint objects retain their evidence kind.
        source=(row.get('milestone_evidence') or {}).get('first_frame')
    if source=='application_draw_completed_fallback':return '首帧绘制完成'
    if source=='application_window_focus':return '首帧完成（应用获焦）'
    if source in ('application_QueuedBuffer_not_present_fence','application_RS_transaction_not_present_fence',
                  'application_buffer_submission_not_present_fence','application_swapBuffers_fallback'):
        return '首帧提交'
    if source=='application_correlated_present_fence_wait_end':return '首帧关联Fence等待结束'
    # No current startup producer certifies presentation. New or missing kinds
    # require an explicit producer/consumer contract before gaining that label.
    return '首帧未观测'


def response_observed(row):
    evidence=row.get('milestone_evidence') or {}
    return (row.get('response_us') is not None and
            evidence.get('response') not in RESPONSE_PROXIES and
            evidence.get('start')!='application_lifecycle_start_not_input_up')


def phase_before_first_frame(row,ts):
    if not response_observed(row):return 'startup_work'
    return 'response' if ts<row['response_us'] else 'present'


def response_anchor(row):
    return row['response_us'] if response_observed(row) else row.get('response_anchor_us',row['start_us'])


def startup_display_end(row):
    """No invented tail after the last supplied/observed startup boundary."""
    return row.get('complete_us') or row.get('first_frame_us') or row['evidence_end_us']


def startup_phase_data(row, end=None):
    """One phase model shared by analysis charts and saved-result rendering."""
    start=row['start_us'];evidence=row.get('milestone_evidence') or {}
    response=row.get('response_us') if response_observed(row) else None
    first=row.get('first_frame_us') if evidence.get('first_frame') not in (
        'application_QueuedBuffer_not_present_fence','application_RS_transaction_not_present_fence','not_observed') else None
    complete=row.get('complete_us') if evidence.get('complete') not in ('not_observed','startup_observation_end') else None
    endpoint='应用'+first_frame_label(row)
    response_boundary={'desktop_owned_swapBuffers_fallback':'桌面 swapBuffers 完成（兜底，非物理送显）',
        'desktop_receive_transaction_rs_fence_wait_end':'桌面关联 Fence 等待结束'}.get(
            evidence.get('response'),'桌面首帧送显')
    phases=[('响应',start,response,'点击抬手至'+response_boundary),
            ('首帧',response,first,response_boundary+'至'+endpoint),
            ('完成',first,complete,endpoint+'至分析结束')]
    overview=[dict(label=label,start_ms=(a-start)/1000,end_ms=((min(b,end) if end is not None else b)-start)/1000)
        for label,a,b,_ in phases if a is not None and b is not None and (min(b,end) if end is not None else b)>a]
    stop=startup_display_end(row) if end is None else end
    # Missing milestones are one measured range, not invented phase boundaries.
    cursor=0.;filled=[]
    for item in overview:
        if item['start_ms']>cursor:
            filled.append(dict(label='%.2fms～%.2fms'%(cursor,item['start_ms']),
                start_ms=cursor,end_ms=item['start_ms'],status='boundary_not_observed'))
        filled.append(item);cursor=item['end_ms']
    stop_ms=max(0.,(stop-start)/1000)
    if stop_ms>cursor:
        filled.append(dict(label='%.2fms～%.2fms'%(cursor,stop_ms),start_ms=cursor,
            end_ms=stop_ms,status='boundary_not_observed'))
    statuses=[dict(label=label,duration_ms=(b-a)/1000 if a is not None and b is not None else None,
        definition=definition,status='observed' if a is not None and b is not None else 'not_observed')
        for label,a,b,definition in phases]
    # The inter-phase duration requires the desktop response boundary, but
    # losing it does not erase an independently recorded application endpoint.
    # Keep the timeline gaps unchanged and identify this different time origin.
    label=first_frame_label(row)
    known_first=row.get('first_frame_us')
    if response is None and known_first is not None and known_first>=start and label!='首帧未观测':
        statuses[1].update(label=label,duration_ms=(known_first-start)/1000,
            definition='自启动开始至应用'+label+'；桌面首帧送显边界未观测，无法拆分响应与首帧阶段',
            status='observed_from_start',time_origin='自启动开始')
    if response is None:
        statuses[0]['reason']='缺少点击抬手或桌面首帧送显边界证据'
    if statuses[1]['duration_ms'] is None:
        statuses[1]['reason']='缺少桌面首帧送显或应用首帧边界证据'
    if complete is None:
        statuses[2]['reason']='缺少启动完成边界证据'
    elif first is None:
        statuses[2]['reason']='缺少应用首帧边界，无法计算首帧至完成耗时'
    return dict(phase_status=statuses,
        overview_phases=filled)
