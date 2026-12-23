"""Bounded native Trace queries shared by operation summaries and interactive investigation."""


def frame_scan_tools(source_inputs, application, eligible, publish, check, *, admitted, nested_load,
                     single=False, paired_frames=None, scan_cache=None, companion=()):
    def scan_page(side, offset, mode, functions=()):
        from .operation_resources import _measure_windows
        sides = ['target'] if single else ['target','baseline']
        if side not in sides or offset < 0:
            return dict(status='invalid_arguments', supported_sides=sides, minimum_offset=0)
        selected=[(key,frame) for key,frame in eligible.items() if frame['side']==side]
        page=selected[offset:offset+12]
        peers=[]
        if paired_frames and side=='target' and not functions:
            for key,_ in page:
                peer=key+'/baseline'
                saved=paired_frames.get(peer)
                if saved and not saved.get('fallback_match') and all(saved.get(k) is not None for k in
                        ('source_id','thread_id','start_ns','end_ns')):
                    peers.append((peer,dict(saved,frame_id=saved['vsync'])))
        windows={}
        receipts={}
        reused=0
        for key,frame in page+peers:
            names=[name for name in functions if admitted(frame,name)]
            if functions and not names:continue
            sid=frame['source_id']
            bounds=(frame['thread_id'],frame['start_ns'],frame['end_ns'])
            saved=scan_cache[sid].setdefault(bounds,{}) if scan_cache is not None else {}
            receipts[key]=saved
            missing=[name for name in names if name not in saved] if functions else ([] if None in saved else [None])
            if not missing:
                reused+=1
                continue
            # Companion is another authorized tool call for the same selection in
            # this model response. Keep its projection separate from this one.
            missing.extend(name for name in companion if name not in saved and (name is None or admitted(frame,name)))
            query=dict(observation_id=key, thread_id=frame['thread_id'], start_ns=frame['start_ns'],
                       end_ns=frame['end_ns'])
            queries=[dict(query,scheduler_only=1)] if None in missing else []
            if points:=[n for n in missing if n is not None]:
                queries.append(dict(query,scan_functions=points))
            windows.setdefault(sid,[]).append(dict(id=key,start_ns=query['start_ns'],
                end_ns=query['end_ns'],evidence_only=1,frames=queries))
        measured,coverage=_measure_windows(source_inputs,application,windows,check) if windows else ({},{})
        gaps={}
        for sid,batch in windows.items():
            for window in batch:
                key=window['id']
                samples=measured.get(sid,{}).get(key,{}).get('frames',[])
                if not samples or (coverage[sid].get('trace_integrity') or {}).get('status')=='loss_observed':
                    gaps[key]=coverage[sid].get('reason') or 'no_usable_frame_receipt'
                    continue
                for sample in samples:
                    if 'points' in sample:
                        receipts[key].update(sample['points'])
                    else:
                        receipts[key][None]=sample['scheduler']
        results=[]
        for key,frame in page+peers:
            if functions and not any(admitted(frame,name) for name in functions):continue
            sid=frame['source_id']
            identity=dict(observation_id=key,side=frame['side'],source_id=sid,vsync=frame.get('frame_id'),
                          thread_id=frame['thread_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'])
            if key in gaps:
                results.append(dict(**identity,status='unavailable',reason=gaps[key]))
                continue
            sample=receipts[key]
            if functions:
                for name in functions:
                    if not admitted(frame,name):continue
                    point=sample.get(name)
                    if not point or not point['scan_complete'] and not point['observed_calls']:
                        results.append(dict(**identity,function=name,status='coverage_unknown'))
                        continue
                    values=dict(function=name,complete=point['scan_complete'],observed_calls=point['observed_calls'],
                                summed_clipped_wall_ns=point['summed_wall_ns'],
                                summed_clipped_wall=f"{point['summed_wall_ns']/1e6:.3f} ms")
                    if 'exclusive_running_ns' in point:
                        values.update(exclusive_running_ns=point['exclusive_running_ns'],
                                      load=f"{point['exclusive_running_ns']/1e6:.3f} ms")
                        nested_load[key,name]=point['nested_load']
                    results.append(publish((mode,key,name),dict(kind='measurement',scope='single_side',**identity,**values)))
            else:
                values={k:v for k,v in sample[None].items() if k.endswith('_ns')}
                if not values['covered_ns']:
                    results.append(dict(**identity,status='coverage_unknown'))
                    continue
                values['complete']=values['covered_ns']==frame['end_ns']-frame['start_ns']
                values['durations']={k[:-3]:f'{v/1e6:.3f} ms' for k,v in values.items() if k.endswith('_ns')}
                results.append(publish((mode,key),dict(kind='measurement',scope='single_side',**identity,**values)))
        if peers:
            paired={key:result for (key,_),result in zip(peers,results[len(page):],strict=True)}
            results=results[:len(page)]
            for (key,_),result in zip(page,results,strict=True):
                if key+'/baseline' in paired:
                    result['paired_baseline']=paired[key+'/baseline']
        observations=[item['evidence'] for item in results if 'evidence' in item]
        page_scope={}
        if functions:
            for name in functions:
                rows=[fact for fact in observations if fact['function']==name]
                hits=[fact for fact in rows if fact['observed_calls']]
                largest=max(hits,key=lambda fact:fact['summed_clipped_wall_ns'],default={})
                page_scope[name]=dict(observed_frames=len(hits),confirmed_zero_frames=sum(
                    not fact['observed_calls'] and fact['complete'] for fact in rows),
                    scanned=sum(admitted(f,name) for _,f in page),
                    eligible=sum(admitted(f,name) for _,f in selected),
                    incomplete_frames=sum(admitted(f,name) for _,f in page)-sum(fact['complete'] for fact in rows),
                    largest_recorded_wall_frame=largest.get('observation_id'))
        else:
            for state in ('running_ns','runnable_ns','sleep_ns','blocked_ns','io_wait_ns'):
                largest=max((fact for fact in observations if fact.get(state)),key=lambda fact:fact[state],default={})
                if largest:
                    page_scope[state]=dict(largest_recorded_frame=largest['observation_id'],vsync=largest['vsync'])
        return dict(saved_frame_count=len(selected),page_frame_count=len(page),page_scope=page_scope,results=results,
                    **(dict(reused_windows=reused,requested_sources=len(windows)) if scan_cache is not None else {}),
                    next_offset=offset+12 if offset+12<len(selected) else None)

    def scan_frame_functions(side: str, functions: list[str], offset: int = 0):
        """Batch one to eight exact synchronous marker names over saved frames. Page both sides. Wall sums include nesting."""
        names=list(dict.fromkeys(functions))
        if not 1<=len(names)<=8 or any(not name.strip() for name in names):
            return dict(status='invalid_arguments', reason='select one to eight exact recorded function names')
        return scan_page(side,offset,'function',names)

    def scan_frame_states(side: str, offset: int = 0):
        """Locate representative saved frames by Running, Runnable, Sleep, blocked and I/O wait time."""
        return scan_page(side,offset,'scheduler')

    return scan_frame_functions, scan_frame_states


def window_tool(source_inputs, application, scan_frames, publish, check, *, window_details,
                saved_frames=None, include_pairs=False, include_frequency_totals=False):
    def inspect_frame_window(observation_id: str, family: str, offset: int = 0):
        """Inspect one saved or stage example window. family=lock reads peer identity, state and priority.
        Reliable pairs include their baseline. Stage examples are independent, query each side separately."""
        result = inspect_side(observation_id,family,offset)
        peer = observation_id+'/baseline'
        baseline = (saved_frames or {}).get(peer)
        if include_pairs and not offset and 'window' in result and baseline and not baseline.get('fallback_match'):
            check()
            other = inspect_side(peer,family,0)
            result['paired_baseline'] = other.get('window',{'status':'unavailable'})
            if family=='lock':
                result['baseline_observations']=other.get('results',[])
        return result

    def inspect_side(observation_id, family, offset):
        from .operation_resources import _measure_windows
        frame=scan_frames.get(observation_id)
        if frame is None:
            saved=(saved_frames or {}).get(observation_id) or {}
            if all(saved.get(k) is not None for k in ('source_id','thread_id','start_ns','end_ns')):
                frame=dict(saved,frame_id=saved.get('vsync'))
        if not frame:
            return dict(status='not_admitted')
        families = ('system_cpu','frequency_thermal','storage_io','memory','ipc','lock')
        if offset<0 or family not in families:
            return dict(status='invalid_arguments', supported_families=families, minimum_offset=0)
        sid=frame['source_id']
        key=(observation_id,family)
        if key not in window_details:
            query=dict(observation_id=observation_id,thread_id=frame['thread_id'],start_ns=frame['start_ns'],
                       end_ns=frame['end_ns'],file_storage=int(family=='storage_io'),runnable_detail=int(family=='system_cpu'))
            if family=='lock':
                query['lock_detail']=1
            measured,coverage=_measure_windows(source_inputs,application,{sid:[dict(id=observation_id,
                start_ns=query['start_ns'],end_ns=query['end_ns'],evidence_only=1,frames=[query])]},check)
            samples=measured.get(sid,{}).get(observation_id,{}).get('frames',[])
            if not samples or (coverage[sid].get('trace_integrity') or {}).get('status')=='loss_observed':
                return dict(status='unavailable')
            sample=samples[0]
            if family=='lock' and 'lock_observations' not in sample:
                return dict(status='lock_query_unavailable')
            details=list(sample['families'].get(family,()))
            if family=='lock':
                details=sorted(sample['lock_observations'],key=lambda event:event['wait_ns'],reverse=True)
            for field in ('file_storage','io_wait_callers','runnable_detail'):
                extra=sample.get(field)
                if isinstance(extra,dict):
                    details.extend({field:{name:value}} for name,values in extra.items()
                                   for value in (values if isinstance(values,list) else [values]))
                elif isinstance(extra,list):
                    details.extend({field:value} for value in extra)
            scheduler=sample['scheduler']
            window_details[key]=details,dict(covered_ns=scheduler['covered_ns'],
                window_ns=frame['end_ns']-frame['start_ns'],
                start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                **{k:frame[k] for k in ('execution','platform','stage_index','comparison') if k in frame},
                durations={k[:-3]:f'{v/1e6:.3f} ms' for k,v in scheduler.items() if k.endswith('_ns')},
                family_total_count=len(details) if family=='lock' else len(sample.get('totals',{}).get(family,[])))
            if include_frequency_totals and family=='frequency_thermal':
                # The kernel already unions these intervals over the entire window.
                # A detail page alone is not evidence for the rest of the frame.
                window_details[key][1]['frequency_totals']=sample.get('totals',{}).get(family,[])
        details,measurement=window_details[key]
        receipt=publish(('window_summary',*key),dict(kind='measurement',scope='single_side',
            observation_id=observation_id,side=frame['side'],source_id=sid,thread_id=frame['thread_id'],
            vsync=frame.get('frame_id'),family=family,**measurement))
        return dict(window=receipt,results=[publish(('window',*key,i),dict(kind='measurement',scope='single_side',
            observation_id=observation_id,vsync=frame.get('frame_id'),side=frame['side'],source_id=sid,
            thread_id=frame['thread_id'],family=family,detail=details[i],
            **{k:frame[k] for k in ('execution','platform','stage_index','comparison') if k in frame}))
            for i in range(offset,min(offset+6,len(details)))],next_offset=offset+6 if offset+6<len(details) else None)

    return inspect_frame_window
