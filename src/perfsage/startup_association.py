"""Conservative desktop-UP to guest Android launch association on one clock."""
import json
import re
from pathlib import Path

DEFAULT_CONFIG=Path(__file__).resolve().parents[2]/'config'/'startup-association.json'


def load_association_config(path=None):
    source=Path(path) if path else DEFAULT_CONFIG
    if path and not source.is_file():raise FileNotFoundError(source)
    value=json.loads(source.read_text(encoding='utf-8')) if source.exists() else {}
    cfg=dict(value.get('startup_association',value))
    delay=cfg.get('max_click_to_launch_ms',5000)
    if isinstance(delay,bool) or not isinstance(delay,(int,float)) or not 0<delay<=60000:
        raise ValueError('startup_association.max_click_to_launch_ms must be in (0, 60000]')
    exclusions=cfg.get('guest_desktop_names',[])
    if not isinstance(exclusions,list) or any(not isinstance(item,str) for item in exclusions):
        raise ValueError('startup_association.guest_desktop_names must be a list of names')
    return dict(max_click_to_launch_ms=delay,guest_desktop_names=exclusions)


def desktop_clicks(facts):
    names=facts.get('thread_names') or {}
    pids=facts.get('thread_process_ids') or {}
    slices=facts.get('slices') or []
    icons=[s for s in slices if 'startSceneFromIcon' in s['name']]
    desktop_pids={pids.get(s['thread_id'],s['thread_id']) for s in icons}
    clicks=[]
    for s in slices:
        tid=s['thread_id'];pid=pids.get(tid,tid)
        name=str(names.get(tid,names.get(str(tid),s.get('thread_name',''))))
        if pid not in desktop_pids and not re.search(r'SceneBoard',name,re.I):continue
        if 'DispatchTouchEvent' not in s['name'] or not re.search(r'\btype\s*[=:]\s*1\b',s['name']):continue
        contained=[i for i in icons if i['thread_id']==tid and
                   s['start_us']<=i['start_us'] and i['end_us']<=s['end_us']]
        packages={m[1] for i in contained for m in [re.search(r'bundleName:\s*([^\s,]+)',i['name'])] if m}
        clicks.append(dict(time_us=s['start_us'],thread_id=tid,process_id=pid,
            source='harmony_desktop_UP',package=next(iter(packages)) if len(packages)==1 else None,
            evidence_id=s.get('id')))
    return clicks


def associate_desktop_clicks(records,clicks,config=None):
    """Only accept unique edges in BOTH directions; no closest-time guessing.

    Process creation/bind can precede UP (prewarming); activity activation
    anchors guest launches. Caller supplies one Trace/side at a time.
    """
    delay=(config or load_association_config())['max_click_to_launch_ms']*1000
    # Forwarded Android input is not another physical click when Harmony UP
    # evidence exists in this capture.
    harmony=[c for c in clicks if c.get('source')=='harmony_desktop_UP']
    selected=harmony or clicks
    unique={ (c['time_us'],c.get('process_id'),c.get('thread_id')):c for c in selected }
    selected=sorted(unique.values(),key=lambda c:c['time_us'])
    edges={};explicit=set()
    for i,c in enumerate(selected):
        temporal=[j for j,r in enumerate(records) if
            c['time_us']<=r.get('activation_us',r['start_us'])<=c['time_us']+delay and
            (r.get('first_frame_us') is None or c['time_us']<r['first_frame_us'])]
        exact=[j for j in temporal if c.get('package')==records[j].get('application_name')]
        edges[i]=exact or temporal
        if exact:explicit.add(i)
    reverse={j:[i for i,js in edges.items() if j in js] for j in range(len(records))}
    result=[]
    for j,raw in enumerate(records):
        row=dict(raw);choices=reverse[j]
        exact=[i for i in choices if i in explicit]
        if exact:choices=exact
        accepted=len(choices)==1 and len(edges[choices[0]])==1
        status='matched' if accepted else 'ambiguous' if choices else 'unmatched'
        row['desktop_association']=dict(status=status,candidate_clicks=len(choices),
            method='explicit_package' if accepted and choices[0] in explicit else
                   'unique_temporal_candidate' if accepted else 'none',
            max_click_to_launch_ms=delay/1000,clock_basis='same_trace',
            candidate_times_us=[selected[i]['time_us'] for i in choices])
        if accepted:
            click=selected[choices[0]]
            row['application_start_us']=row['start_us']
            if click.get('source')=='harmony_desktop_UP':
                row['desktop_platform']='harmony'
                row['application_environment']='guest'
                row['desktop_application_process_id']=click.get('process_id')
            row['start_us']=click['time_us']
            row['desktop_click_thread_id']=click.get('thread_id')
            if click.get('desktop_package'):
                row['desktop_application_name']=click['desktop_package']
            row['desktop_association']['evidence_id']=click.get('evidence_id')
            row['milestone_evidence']=dict(row.get('milestone_evidence') or {},
                start='harmony_desktop_UP_to_AOSP_launch' if harmony else 'launcher_publishMotionEvent_ACTION_UP')
        result.append(row)
    return result
