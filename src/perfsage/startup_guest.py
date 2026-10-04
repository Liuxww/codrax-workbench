"""Locate AOSP startup work embedded in Harmony Trace facts (no provider)."""
import hashlib
from pathlib import Path
from .startup_association import associate_desktop_clicks,desktop_clicks
from .startup_identity import is_shell_assistant


def locate_guest_startups(facts,path,side='target',application=None,association_config=None):
    names=facts.get('thread_names') or {}
    pids=facts.get('thread_process_ids') or {}
    by_thread={}
    for s in facts.get('slices') or []:by_thread.setdefault(s['thread_id'],[]).append(s)
    records=[]
    trace_id=hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()[:12]
    for tid,rows in by_thread.items():
        if pids.get(tid,tid)!=tid:continue
        if is_shell_assistant(names.get(tid,'')):continue
        stages=sorted([s for s in rows if s['name'] in ('bindApplication','activityStart','activityResume')],key=lambda s:s['start_us'])
        starts=[s for s in stages if s['name']=='activityStart']
        if not starts:starts=[s for s in stages if s['name']=='activityResume']
        for index,started in enumerate(starts):
            upper=starts[index+1]['start_us'] if index+1<len(starts) else facts['end_us']
            resume=next((s for s in stages if s['name']=='activityResume' and started['start_us']<=s['start_us']<upper),None)
            if resume is None:continue
            # Bind may be early because the container prewarms processes.
            binds=[s for s in stages if s['name']=='bindApplication' and s['start_us']<=started['start_us']]
            origin=binds[-1]['start_us'] if binds and index==0 else started['start_us']
            render_ids=[t for t,n in names.items() if n=='RenderThread' and pids.get(t)==tid]
            owned={tid,*render_ids}
            submits=[s for t in owned for s in by_thread.get(t,[]) if
                     resume['start_us']<=s['start_us'] and s['end_us']<=upper and
                     ('swapbuffers' in s['name'].lower() or s['name'].startswith('QueuedBuffer - '))]
            first=min((s['end_us'] for s in submits),default=None)
            stop=first or min(upper,started['start_us']+10_000_000)
            if stop<=origin:continue
            records.append(dict(platform='aosp',side=side,trace_id=trace_id,
                startup_id='%s-%s-guest-%d'%(trace_id,tid,index+1),trace_path=str(Path(path).resolve()),
                thread_id=tid,application_name=str(names.get(tid,tid)),render_thread_ids=render_ids,
                start_us=origin,activation_us=started['start_us'],response_us=None,
                response_anchor_us=origin,first_frame_us=first,complete_us=None if first else stop,
                milestone_evidence=dict(start='application_lifecycle_start_not_input_up',
                    response='desktop_presentation_not_observed',
                    first_frame='application_QueuedBuffer_not_present_fence' if first else 'not_observed',
                    complete='not_observed' if first else 'startup_observation_end')))
    rows=associate_desktop_clicks(records,desktop_clicks(facts),association_config)
    for row in rows:row['response_anchor_us']=max(row['start_us'],row['response_anchor_us'])
    return [r for r in rows if not application or application.lower() in r['application_name'].lower()]
