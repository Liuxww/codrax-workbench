"""Read-only presentation of the native startup process and execution flow."""

PHASE_LABELS={
    'launch_dispatch':'拉起前置区间','process_initialization':'进程准备与初始化',
    'application_ability_load':'Application／Ability 加载','business_initialization':'应用业务初始化',
    'page_load_first_draw':'页面加载与首轮绘帧','before_first_frame_report':'首帧上报前后续区间',
    'unassigned':'未归属区间',
}


def process_of(row):
    value=(row.get('startup_evidence') or {}).get('harmony_process') or {}
    return value if value.get('schema')=='harmony-startup-process/1' else None


def process_stages(row):
    """Convert saved units and labels; phase boundaries belong to C++."""
    value=process_of(row)
    if value is None:return None
    return [dict(group='启动过程',stage=PHASE_LABELS.get(p['id'],p['id']),
                 start_us=p['start_ns']/1000,end_us=p['end_ns']/1000,
                 duration_ms=p['duration_ns']/1e6,causes=[],render_work=[],
                 scheduler=p.get('scheduler'),native_phase_id=p['id'])
            for p in value.get('phases',[])]


def process_view(row,view):
    """Rebase saved preview facts onto the native process axis, without queries."""
    value=process_of(row)
    if value is None or view is None:return view
    origin=value['start_ns'];end=value['end_ns']
    offset=(view.get('start_ns',row['start_ns'])-origin)/1e6
    def shift(item):
        return dict(item,start_ms=item['start_ms']+offset,end_ms=item['end_ms']+offset)
    def marker(item):
        return dict(item,ranges=[shift(r) for r in item['ranges']]) if 'ranges' in item else item
    def focus(item):
        return dict(shift(item),ranges=[shift(r) for r in item.get('ranges',[])],
                    evidence_events=[marker(e) for e in item.get('evidence_events',[])])
    phases=[dict(label=PHASE_LABELS.get(p['id'],p['id']),start_ms=(p['start_ns']-origin)/1e6,
                 end_ms=(p['end_ns']-origin)/1e6,scheduler=p.get('scheduler'),native_phase_id=p['id'])
            for p in value.get('phases',[])]
    flow=value.get('execution_flow') or {}
    return dict(view,start_ns=origin,end_ns=end,duration_ms=(end-origin)/1e6,
        preview_origin_shift_ms=offset,process_phase_model='harmony-startup-process/1',
        execution_flow_schema=flow.get('schema'),execution_flow_complete=flow.get('complete',False),
        tracks=[dict(t,events=[shift(e) for e in t.get('events',[])]) for t in view.get('tracks',[])],
        relations=[dict(r,source_ms=r['source_ms']+offset,target_ms=r['target_ms']+offset) for r in view.get('relations',[])],
        milestones=[dict(m,time_ms=m['time_ms']+offset) for m in view.get('milestones',[])],
        evidence_events=[marker(e) for e in view.get('evidence_events',[])],
        focus_regions=[focus(r) for r in view.get('focus_regions',[])],
        supply_bands=[dict(b,segments=[shift(s) for s in b.get('segments',[])],
                           unknown=[shift(s) for s in b.get('unknown',[])]) for b in view.get('supply_bands',[])],
        overview_stages=phases)
