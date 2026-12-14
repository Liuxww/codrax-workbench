"""Project native frame catalogues and exact marker measurements for comparison."""
from collections import defaultdict

from .operation_resources import _measure_windows
from .summary_sources import load_frame_catalogues


def series_tool(inputs, application, saved, publish, check, *, stages=None, windows=None, require_scan=False):
    groups = defaultdict(list)
    for frame in saved.values():
        if frame.get('source_id') and frame.get('thread_id') and frame.get('execution') is not None:
            groups[frame['side'], frame['source_id'], frame['execution'], frame.get('platform'),
                   frame['thread_id']].append(frame)
    if not groups and not stages:
        return None
    catalogues = {}

    def compare_frame_series(functions: list[str], side: str = 'both', vsyncs: list[int] | None = None,
                             execution_id: str = '', stage_index: int | None = None):
        """Compare 1-8 exact markers across application frames including non-jank frames, unrestricted by root labels.
        Use both, target or baseline. Optional vsyncs restricts the native catalogue. Statistics cover only the
        observed interval between saved frames by default. Supply BOTH execution_id and stage_index from
        comparable_stages to search the verified stage even without saved anchors. These are independent
        local samples, never matched frames. Use example observation_id with inspect_frame_window.
        load is exclusive CPU. Compare frame counts, occurrence order, peaks and distribution, not raw totals across unequal spans."""
        names = list(dict.fromkeys(functions))
        if side not in ('both', 'target', 'baseline') or not 1 <= len(names) <= 8 or any(not n.strip() for n in names):
            return dict(status='invalid_arguments')
        results = []
        ranges = {}
        stage = (stages or {}).get((execution_id,stage_index))
        if (execution_id or stage_index is not None) and not stage:
            return dict(status='unverified_stage')
        if not stage and not groups:
            return dict(status='select_comparable_stage')
        if stage:
            from .platform_scope import source_platform
            bounds_by_side = {label:bounds for label,bounds in stage.items() if side in ('both',label)}
            load_frame_catalogues(inputs, application, bounds_by_side.values(), catalogues, check)
            for label,bounds in bounds_by_side.items():
                sid, lo, hi = bounds
                source = inputs.sources[sid]
                guest = source_platform(inputs.configuration,source)=='guest' or source.get('platform')=='guest'
                for seq in catalogues[bounds].get('sequences',()):
                    for code in {r[6] for r in seq['frames'] if lo<=r[1]<r[2]<=hi}:
                        if code not in (1,2) or guest and code!=1:
                            continue
                        platform = 'guest' if guest else 'aosp' if code==1 else 'harmony'
                        ranges[label,sid,execution_id,platform,seq['thread_id']]=bounds
                if not any(k[0]==label for k in ranges):
                    results.append(dict(side=label,status='catalogue_unavailable'))
        else:
            for key, anchors in groups.items():
                label, sid, execution, platform, tid = key
                if side not in ('both', label):
                    continue
                check()
                lo = min(f.get('marker_start') or f['start_ns'] for f in anchors)
                hi = max(f.get('marker_end') or f['end_ns'] for f in anchors)
                ranges[key] = (sid, lo, hi)
            load_frame_catalogues(inputs, application, ranges.values(), catalogues, check)
        for key, bounds in ranges.items():
            check()
            label, sid, execution, platform, tid = key
            anchors = groups.get(key,())
            _, lo, hi = bounds
            catalogue = catalogues[bounds]
            frames = [r for seq in catalogue.get('sequences', ()) if seq['thread_id'] == tid
                      for r in seq['frames'] if lo <= r[1] < r[2] <= hi]
            if stage:
                anchors=[f for k,group in groups.items() if k[0]==label and k[1]==sid and str(k[2])==execution
                         and k[4]==tid and (not k[3] or k[3]==platform) for f in group]
            anchor_ids = {f['vsync'] for f in anchors}
            jank_ids = {f['vsync'] for f in anchors if f.get('metric_kind') == 'jank'}
            platforms = {2 if platform=='harmony' else 1} if stage else {r[6] for r in frames if r[0] in anchor_ids}
            if (len(platforms) != 1 or not catalogue.get('scan_complete')
                    or catalogue.get('trace_integrity', {}).get('status') == 'loss_observed'):
                results.append(dict(side=label, status='catalogue_unavailable'))
                continue
            selected = [r for r in frames if r[6] in platforms and (vsyncs is None or r[0] in vsyncs)]
            if not selected:
                results.append(dict(side=label, status='no_selected_frames'))
                continue
            queries = [dict(id=str(i), start_ns=r[1], end_ns=r[2], evidence_only=1,
                            frames=[dict(observation_id=str(i), thread_id=tid, start_ns=r[1],
                                         end_ns=r[2], scan_functions=names)]) for i,r in enumerate(selected)]
            measured, coverage = _measure_windows(inputs, application, {sid: queries}, check)
            if sid not in measured or coverage[sid].get('trace_integrity', {}).get('status') == 'loss_observed':
                results.append(dict(side=label, status='measurements_unavailable'))
                continue
            records = measured[sid]
            for name in names:
                complete, hits = 0, []
                for i, r in enumerate(selected):
                    samples = records.get(str(i), {}).get('frames', [])
                    point = samples[0]['points'].get(name) if samples else None
                    if not point or not point['scan_complete']:
                        continue
                    complete += 1
                    if point['observed_calls']:
                        hits.append(dict(vsync=r[0], ordinal=i+1, saved_jank=r[0] in jank_ids,
                                         calls=point['observed_calls'], load_ns=point.get('exclusive_running_ns')))
                if require_scan and not complete:
                    continue
                known = [h for h in hits if h['load_ns'] is not None]
                examples = sorted(known, key=lambda h: -h['load_ns'])[:5]
                jank_hits = [h for h in hits if h['saved_jank']]
                fact = dict(kind='measurement', scope='observed_frame_series', side=label, source_id=sid,
                    execution=execution, thread_id=tid, platform=platform, function=name,
                    interval_ms=round((hi-lo)/1e6, 3), selected=f'{len(selected)} 帧', complete=f'{complete} 帧',
                    observed=f'{len(hits)} 帧', saved_jank_hits=len(jank_hits),
                    jank_overlap=f'{len(jank_hits)} 帧', jank_vsyncs=[h['vsync'] for h in jank_hits[:24]],
                    jank_vsyncs_complete=len(jank_hits)<=24,
                    calls=sum(h['calls'] for h in hits), first_vsync=hits[0]['vsync'] if hits else None,
                    last_vsync=hits[-1]['vsync'] if hits else None,
                    load=f"{sum(h['load_ns'] for h in known)/1e6:.3f} ms" if len(known)==len(hits) and complete else None,
                    examples=[dict(h, load=f"{h['load_ns']/1e6:.3f} ms") for h in examples])
                if vsyncs is not None:
                    fact['vsync_filter']=True
                if stage:
                    fact.update(scope='stage_frame_series',stage_index=stage_index,stage_window_ns=[lo,hi],
                                comparison='independent',vsync_filter=vsyncs is not None)
                    # A recorded marker can still be a useful control when CPU samples are absent.
                    examples = sorted(hits,key=lambda h:-(h['load_ns'] or 0))[:5]
                    normal = next((h for h in hits if selected[h['ordinal']-1][3]==0),None)
                    if normal and normal not in examples:
                        examples.append(normal)
                    fact['examples']=[dict(hit) for hit in examples]
                if windows is not None:
                    for hit in fact['examples']:
                        r = selected[hit['ordinal']-1]
                        identity=f'series/{label}/{execution}/{stage_index}/{sid}/{tid}/{r[1]}/{r[2]}'
                        windows[identity]=dict(side=label,source_id=sid,execution=execution,platform=platform,
                            thread_id=tid,frame_id=r[0],start_ns=r[1],end_ns=r[2],comparison='independent')
                        if stage:
                            windows[identity]['stage_index']=stage_index
                        hit.update(observation_id=identity,detection_state=r[3])
                results.append(publish(('series', key, stage_index, name, tuple(vsyncs or ())), fact))
        return dict(results=results)

    return compare_frame_series
