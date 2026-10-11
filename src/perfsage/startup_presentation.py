"""Correlate Harmony surface draws to presentation using recorded identifiers.

The boundary is the observed fence wait end, not a fabricated hardware signal
timestamp. No nearest-time fence substitution is permitted.
"""
import re
from bisect import bisect_left


class HarmonyPresentationIndex:
    def __init__(self, facts):
        slices = facts.get('slices') or []
        self.by_id = {str(s['id']): s for s in slices if s.get('id') is not None}
        self.nodes = {}
        self.draws = {}
        self.commits = {}
        self.fences = {}
        self.waits = {}
        self.receives = {}
        self.transactions = {}
        self.commands = {}
        self.renders = {}
        for s in slices:
            name = s['name']
            received=re.search(r'ReceiveVsync name:WM_.*?vsyncId:(\d+)',name)
            if received:
                self.receives.setdefault(s.get('process_id',s['thread_id']),[]).append(s)
            transaction=re.search(r'MarshRSTransactionData\b.*?transactionFlag:\[(\d+),(\d+)\]',name)
            if transaction:self.transactions.setdefault(tuple(transaction.groups()),[]).append(s)
            if 'RSMainThread::ProcessCommand' in name:
                for flag in re.findall(r'\[(\d+),(\d+)\]',name):self.commands.setdefault(flag,[]).append(s)
            rendered=re.search(r'\bRender vsyncId:(\d+)',name)
            if rendered:self.renders.setdefault(rendered[1],[]).append(s)
            owner = re.search(r'QuickPrepare:.*?nodeId\[(\d+)\].*?pid\[(\d+)\]', name)
            if owner:
                self.nodes.setdefault(int(owner[2]), set()).add(owner[1])
            draw = re.search(r'RSSurfaceRenderNodeDrawable::OnDraw\[.*?\].*?\bid:(\d+)', name)
            if draw:
                self.draws.setdefault(draw[1], []).append(s)
            commit = re.search(r'CommitLayers\b.*?vsyncId:(\d+)', name)
            if commit:
                self.commits.setdefault(commit[1], []).append(s)
            fence = re.search(r'(?:^|:)PresentFence_(\d+)\s+(\d+)\b', name)
            if fence:
                self.fences.setdefault((fence[1], fence[2]), []).append(s)
            wait = re.search(r'Waiting for PresentFence_(\d+)\s+(\d+)\b', name)
            if wait:
                self.waits.setdefault((wait[1], wait[2]), []).append(s)
        self.commit_fences = {}
        for key, spans in self.fences.items():
            for span in spans:
                commit = next((p for p in self.ancestors(span) if 'CommitLayers' in p['name']), None)
                if commit is not None:
                    self.commit_fences.setdefault(str(commit.get('id')), []).append((key, span))
        for rows in self.draws.values():
            rows.sort(key=lambda s: s['start_us'])
        self.draw_starts = {node: [s['start_us'] for s in rows] for node, rows in self.draws.items()}

    def ancestors(self, span):
        seen = set()
        while span.get('parent_id') is not None:
            key = str(span['parent_id'])
            if key in seen or key not in self.by_id:
                break
            seen.add(key)
            parent = self.by_id[key]
            if parent['start_us'] > span['start_us'] or parent['end_us'] < span['end_us']:
                break
            yield parent
            span = parent

    def first(self, pid, start, end):
        candidates = []
        for node in self.nodes.get(pid, ()):
            rows = self.draws.get(node, [])
            offset = bisect_left(self.draw_starts.get(node, []), start)
            for draw in rows[offset:]:
                if draw['start_us'] >= end:
                    break
                if draw.get('incomplete'):
                    continue
                render = next((p for p in self.ancestors(draw)
                               if re.search(r'\bRender vsyncId:', p['name'])), None)
                if render is None:
                    continue
                vsync = re.search(r'vsyncId:(\d+)', render['name'])[1]
                for commit in self.commits.get(vsync, []):
                    if commit.get('incomplete') or commit['start_us'] < render['start_us'] or commit['start_us'] >= end:
                        continue
                    for key, fence in self.commit_fences.get(str(commit.get('id')), []):
                        waits = [w for w in self.waits.get(key, [])
                                 if not w.get('incomplete') and not fence.get('incomplete')
                                 and fence['start_us'] <= w['start_us'] and w['end_us'] <= end]
                        if not waits:
                            continue
                        wait = min(waits, key=lambda s: s['start_us'])
                        candidates.append(dict(presentation_us=wait['end_us'],
                            timestamp_source='present_fence_wait_end', node_id=node, process_id=pid,
                            vsync_id=vsync, fence_display=key[0], fence_serial=key[1],
                            draw=draw, render=render, commit=commit, fence=fence, wait=wait))
        # Several surfaces can belong to the same composition/fence. Preserve
        # the presentation boundary, but never let set/hash order pick evidence.
        return min(candidates, key=lambda c: (c['presentation_us'],c['draw']['start_us'],
                   str(c['draw'].get('id')),c['node_id'])) if candidates else None

    def desktop_first(self, pid, start, end):
        """Follow the first post-click desktop callback's exact transaction to RS."""
        callbacks=sorted((s for s in self.receives.get(pid,[]) if
            start<=s['start_us']<end and not s.get('incomplete')),key=lambda s:(s['start_us'],str(s['id'])))
        if not callbacks:return None
        callback=callbacks[0];candidates=[]
        for flag,transactions in self.transactions.items():
            if int(flag[0])!=pid:continue
            for transaction in transactions:
                if transaction.get('incomplete') or not any(str(p['id'])==str(callback['id']) for p in self.ancestors(transaction)):continue
                for command in self.commands.get(flag,[]):
                    if command.get('incomplete') or command['start_us']<transaction['end_us']:continue
                    rs=next((p for p in self.ancestors(command) if re.search(r'ReceiveVsync name:rs\b.*?vsyncId:(\d+)',p['name'])),None)
                    if rs is None:continue
                    vsync=re.search(r'vsyncId:(\d+)',rs['name'])[1]
                    for render in self.renders.get(vsync,[]):
                        if render.get('incomplete') or render['start_us']<command['end_us']:continue
                        draws=[d for node in self.nodes.get(pid,()) for d in self.draws.get(node,[]) if
                            not d.get('incomplete') and any(str(p['id'])==str(render['id']) for p in self.ancestors(d))]
                        if not draws:continue
                        draw=min(draws,key=lambda d:(d['start_us'],str(d['id'])))
                        for commit in self.commits.get(vsync,[]):
                            if commit.get('incomplete') or not render['start_us']<=commit['start_us']<end:continue
                            for key,fence in self.commit_fences.get(str(commit['id']),[]):
                                if fence.get('incomplete'):continue
                                waits=[w for w in self.waits.get(key,[]) if not w.get('incomplete') and
                                    fence['start_us']<=w['start_us']<w['end_us']<=end]
                                if not waits:continue
                                wait=min(waits,key=lambda w:w['start_us'])
                                candidates.append(dict(presentation_us=wait['end_us'],timestamp_source='present_fence_wait_end',
                                    process_id=pid,node_id=re.search(r'\bid:(\d+)',draw['name'])[1],vsync_id=vsync,
                                    application_vsync_id=re.search(r'vsyncId:(\d+)',callback['name'])[1],
                                    fence_display=key[0],fence_serial=key[1],draw=draw,render=render,commit=commit,
                                    fence=fence,wait=wait,application_frame=callback,transaction=transaction,rs_command=command))
        return min(candidates,key=lambda c:(c['presentation_us'],c['draw']['start_us'],str(c['draw']['id']))) if candidates else None


def _aosp_desktop_swap(row,facts,upper):
    """Owned launcher swap fallback, never the input dispatcher's swap.

    Excel may not include an UP marker. In that case only a unique recorded
    launcher process is accepted; a display application name proves nothing.
    """
    pids=facts.get('thread_process_ids') or {}
    names=facts.get('thread_names') or {}
    owner=row.get('desktop_application_process_id')
    if owner is None:
        owners={pid for tid,pid in pids.items() if re.search(r'(?:^|[.])launcher(?:\d|[._]|$)',
            str(names.get(tid,names.get(str(tid),''))),re.I)}
        if len(owners)!=1:return None
        owner=next(iter(owners))
    first=row.get('first_frame_us')
    end=min(upper,first) if first is not None else upper
    swaps=[s for s in facts.get('slices') or [] if
        pids.get(s['thread_id'],pids.get(str(s['thread_id'])))==owner and
        not s.get('incomplete') and not s.get('async_marker') and
        row['start_us']<=s['start_us']<s['end_us']<=end and
        re.search(r'\bswapBuffers\b|eglSwapBuffers',s['name'],re.I)]
    if not swaps:return None
    return dict(process_id=owner,swap=min(swaps,key=lambda s:(s['end_us'],s['start_us'],str(s.get('id')))))


def resolve_startup_presentation(original, facts):
    """Use the same presentation resolver for automatic and Excel launches.

    Container applications require an application-owned RS node. When that
    cross-system link is absent, an owned AOSP swapBuffers is the explicitly
    labelled fallback; a random RS fence is never assigned to the app.
    """
    from .startup_association import desktop_clicks
    row=dict(original)
    evidence=dict(row.get('milestone_evidence') or {})
    links=dict(row.get('presentation_links') or {})
    pids=facts.get('thread_process_ids') or {}
    main=row.get('thread_id',row.get('process_id'))
    pid=row.get('application_process_id')
    if pid is None:pid=pids.get(main,pids.get(str(main)))
    upper=row.get('complete_us') or min(facts['end_us'],
        (row.get('first_frame_us') or row['start_us']+10_000_000)+2_000_000)
    anchor=max(row['start_us'],row.get('activation_us',row.get('response_anchor_us',row['start_us'])))
    index=facts.get('_startup_presentation_index')
    if index is None:
        index=HarmonyPresentationIndex(facts)
        facts['_startup_presentation_index']=index
    app=links.get('application') or (index.first(pid,anchor,upper) if pid is not None else None)
    if app:
        row.setdefault('application_submission_us',row.get('first_frame_us'))
        row['first_frame_us']=app['presentation_us']
        evidence['first_frame']='application_correlated_present_fence_wait_end'
        links['application']=app
    elif row.get('platform')=='aosp':
        from .startup_first_draw import first_completed_draw, owned_render_threads, linked_render_draws
        row['render_thread_ids']=sorted(owned_render_threads(row,facts),key=str)
        owned={main,*row['render_thread_ids']}
        linked_draws=linked_render_draws(row,facts,anchor,upper)
        swaps=[s for s in facts.get('slices',[]) if s['thread_id'] in owned
                 and anchor<=s['start_us']<s['end_us']<=upper and not s.get('incomplete') and not s.get('async_marker')
                 and any(s['thread_id']==d['thread_id'] and d['start_us']<=s['start_us'] and s['end_us']<=d['end_us'] for d in linked_draws)
                and re.search(r'\bswapBuffers\b|eglSwapBuffers',s['name'],re.I)]
        if swaps:
            swap=min(swaps,key=lambda s:s['end_us'])
            row['first_frame_us']=swap['end_us']
            evidence['first_frame']='application_swapBuffers_fallback'
            row['first_frame_evidence']=dict(event_id=swap.get('id'),thread_id=swap['thread_id'],
                timestamp_source='AOSP_swapBuffers_end_RS_link_unavailable')
        elif (row.get('first_frame_us') is None or evidence.get('first_frame') in (
                'not_observed', 'application_QueuedBuffer_not_present_fence', 'application_draw_completed_fallback')):
            draw=first_completed_draw(row,facts,anchor,upper)
            if draw:
                row['first_frame_us']=draw['end_us']
                row['first_frame_evidence']=draw
                evidence['first_frame']='application_draw_completed_fallback'
                if evidence.get('complete')=='startup_observation_end':
                    row['complete_us']=None
                    evidence['complete']='not_observed'
    harmony_desktop=row.get('platform')=='harmony' or row.get('desktop_platform')=='harmony'
    desktop=None if harmony_desktop else links.get('desktop')
    if harmony_desktop:
        links.pop('desktop',None);row['response_us']=None
        evidence['response']='desktop_presentation_not_observed'
    click_tid=row.get('desktop_click_thread_id')
    if click_tid is None:
        clicks=[c for c in desktop_clicks(facts) if row['start_us']<=c['time_us']<=anchor]
        if len(clicks)==1:
            click_tid=clicks[0]['thread_id']
            row['desktop_click_thread_id']=click_tid
    # Android publishes the input from system_server, not from the launcher.
    # Its owned Buffer marker supplies the explicit desktop process identity.
    desktop_pid=row.get('desktop_application_process_id')
    if desktop_pid is None and evidence.get('start')!='launcher_publishMotionEvent_ACTION_UP':
        desktop_pid=pids.get(click_tid) if click_tid is not None else None
    if desktop is None and desktop_pid is not None:
        desktop=(index.desktop_first(desktop_pid,row['start_us'],upper) if harmony_desktop
                 else index.first(desktop_pid,row['start_us'],upper))
    if desktop and (row.get('first_frame_us') is None or desktop['presentation_us']<=row['first_frame_us']):
        row['response_us']=desktop['presentation_us']
        evidence['response']='desktop_correlated_present_fence_wait_end'
        links['desktop']=desktop
    elif row.get('platform')=='aosp' and not harmony_desktop and row.get('response_us') is None:
        fallback=_aosp_desktop_swap(row,facts,upper)
        if fallback:
            swap=fallback['swap'];desktop_pid=fallback['process_id']
            row['desktop_application_process_id']=desktop_pid
            row['response_us']=swap['end_us']
            evidence['response']='desktop_owned_swapBuffers_fallback'
            row['response_evidence']=dict(event_id=swap.get('id'),thread_id=swap['thread_id'],
                process_id=desktop_pid,timestamp_source='AOSP_launcher_swapBuffers_end_RS_link_unavailable')
    row['milestone_evidence']=evidence
    row['presentation_links']=links
    row['boundary_diagnostics']=dict(response=evidence.get('response'),
        first_frame=evidence.get('first_frame'),complete=evidence.get('complete'),
        application_process_id=pid,desktop_process_id=desktop_pid)
    return row
