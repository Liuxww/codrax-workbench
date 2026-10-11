"""Locate Harmony launches from recorded app lifecycle and RS submissions.

Lifecycle names follow OpenHarmony's appfreeze and common Trace guides.
No ordinary VSYNC is promoted to a launch, and RS transaction submission is
not labelled as display presentation or completed content loading.
"""
import hashlib
import re
from pathlib import Path

from .startup_flow import lifecycle_label
from .startup_identity import is_shell_assistant,is_binder_worker
from .startup_presentation import HarmonyPresentationIndex


def locate_startups(facts,path,side='target',application=None):
    names=facts.get('thread_names') or {}
    processes=facts.get('thread_process_ids') or {}
    by_thread={}
    for span in facts.get('slices') or []:
        by_thread.setdefault(span['thread_id'],[]).append(span)
    records=[]
    presentation_index=HarmonyPresentationIndex(facts)
    trace_id=hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()[:12]
    for tid,items in by_thread.items():
        # Lifecycle evidence belongs to the app main thread, not a similarly
        # named system AbilityManager IPC or a background worker.
        if processes.get(tid,tid)!=tid:continue
        name=str(names.get(tid,items[0].get('thread_name',tid)))
        if is_shell_assistant(name) or is_binder_worker(name):continue
        if application and application.lower() not in name.lower():continue
        lifecycle=sorted([s for s in items if lifecycle_label(s['name'],'harmony')],
                         key=lambda s:s['start_us'])
        seeds=[s for s in lifecycle if 'JsUIAbility::OnStart' in s['name']]
        if not seeds:
            seeds=[s for s in lifecycle if 'JsUIAbility::OnForeground' in s['name']]
        for index,seed in enumerate(seeds):
            upper=seeds[index+1]['start_us'] if index+1<len(seeds) else facts['end_us']
            prior=[s for s in lifecycle if seed['start_us']-3_000_000<=s['start_us']<=seed['start_us']
                   and ('HandleLaunchApplication' in s['name'] or 'JsAbilityStage::OnCreate' in s['name'])]
            start=min([seed['start_us']]+[s['start_us'] for s in prior])
            # Associate the launcher gesture by the explicit bundle in the
            # icon-launch marker, not by whichever UP happens to be nearest.
            bundles=[s for s in items if 'HandleLaunchAbility' in s['name'] and
                     '##' in s['name'] and start<=s['start_us']<=seed['end_us']]
            package=bundles[0]['name'].split('##')[-1].strip() if bundles else name
            if is_shell_assistant(package):continue
            icons=[s for rows in by_thread.values() for s in rows
                   if 'startSceneFromIcon' in s['name'] and 'bundleName:'+package in s['name']
                   and start-3_000_000<=s['start_us']<=seed['start_us']]
            icon=max(icons,key=lambda s:s['start_us']) if icons else None
            ups=[s for s in by_thread.get(icon['thread_id'],[]) if
                 'DispatchTouchEvent' in s['name'] and re.search(r'\btype\s*[=:]\s*1\b',s['name'])
                 and s['start_us']<=icon['start_us'] and s['end_us']>=icon['end_us']] if icon else []
            up=min(ups,key=lambda s:s['end_us']-s['start_us']) if ups else None
            lifecycle_start=start
            if up:start=up['start_us']
            launcher_pid=processes.get(icon['thread_id'],icon['thread_id']) if icon else None
            desktop=[s for other_tid,rows in by_thread.items()
                     if launcher_pid is not None and processes.get(other_tid,other_tid)==launcher_pid
                     for s in rows if start<=s['start_us'] and s['end_us']<=seed['start_us']
                     and re.search(r'swapBuffers|SwapBuffers',s['name'])]
            desktop_submission=min((s['end_us'] for s in desktop),default=None)
            # Use app-owned RS transactions only. Global RS SwapBuffers or
            # another application's transaction cannot establish this first frame.
            submits=sorted([s for other_tid,rows in by_thread.items()
                if other_tid==tid or processes.get(other_tid)==tid
                for s in rows if seed['start_us']<=s['start_us']<upper and s['end_us']<=upper
                and ('MarshRSTransactionData' in s['name'] or 'FlushMessages' in s['name'])],
                key=lambda s:s['end_us'])
            first=submits[0]['end_us'] if submits else None
            app_presentation=presentation_index.first(tid, seed['start_us'], upper)
            if app_presentation:first=app_presentation['presentation_us']
            desktop_presentation=(presentation_index.desktop_first(launcher_pid,start,
                min(upper,app_presentation['draw']['start_us'] if app_presentation else seed['start_us']))
                if up and launcher_pid is not None else None)
            response=desktop_presentation['presentation_us'] if desktop_presentation else None
            if response is not None and first is not None and response>first:
                desktop_presentation=None;response=None
            stop=first or min(upper,start+10_000_000)
            if stop<=start:continue
            records.append(dict(side=side,platform='harmony',trace_id=trace_id,
                startup_id='%s-%s-%d'%(trace_id,tid,index+1),trace_path=str(Path(path).resolve()),
                thread_id=tid,application_name=package,
                render_thread_ids=sorted({s['thread_id'] for s in submits if s['thread_id']!=tid}),
                start_us=start,response_us=response,response_anchor_us=lifecycle_start,
                desktop_click_thread_id=icon['thread_id'] if icon else None,
                presentation_links=dict(desktop=desktop_presentation,application=app_presentation),
                desktop_submission_us=desktop_submission,first_frame_us=first,
                complete_us=None if first else stop,
                milestone_evidence=dict(start='launcher_DispatchTouchEvent_UP_bundle_link' if up else 'application_lifecycle_start_not_input_up',
                    response='desktop_correlated_present_fence_wait_end' if desktop_presentation else 'desktop_presentation_not_observed',
                    first_frame='application_correlated_present_fence_wait_end' if app_presentation else 'application_RS_transaction_not_present_fence' if first else 'not_observed',
                    complete='not_observed' if first else 'startup_observation_end')))
    return records
