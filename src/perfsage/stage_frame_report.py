"""Map raw provider frames to the existing frame-report input, without inference."""


def stage_frame_rows(tables, analyses):
    def records(value):
        return value.to_dict('records') if hasattr(value,'to_dict') else list(value)
    def key(row): return str(row['trace_id'])+'::'+str(row.get('analysis_frame_id',row['frame_id']))
    targets=records(tables['target']['jank'])
    baseline={key(r):r for r in records(tables.get('baseline',{}).get('frames',[]))}
    base_janks={key(r) for r in records(tables.get('baseline',{}).get('jank',[]))}
    operations={str(r['operation_id']):r for r in records(tables['target']['operations'])}
    pairs={r['target_frame_key']:r.get('baseline_frame_key') for a in analyses
           for r in (a.get('jank_delta') or {}).get('rows',[])}
    matching={r['target_frame_key']:r for a in analyses for r in (a.get('frame_matching') or {}).get('rows',[])}
    pairs.update({k:r.get('baseline_frame_key') for k,r in matching.items()})
    states={'running_time_ms':'running_time','runnable_time_ms':'runnable_time',
        'sleep_time_ms':'sleep_time','uninterruptible_sleep_time_ms':'interrupt_sleep_time','io_wait_time_ms':'io_cost'}
    output=[]
    for frame in targets:
        row=dict(trace_path_id=frame['trace_id'],function_name=frame['frame_id'],
            function_cost=frame['frame_duration_ms'],app_name=frame['application_name'],
            test_scene_name=frame['test_case_name'],
            atom_scene_operation=operations[str(frame['operation_id'])]['operation_name'],
            trace_url=frame.get('trace_url',''))
        row.update({dst:frame[src] for src,dst in states.items() if src in frame})
        b=baseline.get(pairs.get(key(frame)))
        match=matching.get(key(frame))
        if match:
            row['matched_status']='未匹配'
            row['match_reason']={'ambiguous_reference':'存在多个相似候选，无法确认唯一基线帧',
                'baseline_frames_missing':'基线无帧数据',
                'no_reliable_semantic_reference':'未找到符合事件与操作范围的相似基线帧'}.get(match.get('reason'),'')
        if b:
            row.update(matched_trace_path_id=b['trace_id'],matched_function_name=b['frame_id'],
                matched_function_cost=b['frame_duration_ms'],base_trace_url=b.get('trace_url',''),
                matched_status='基线丢帧' if key(b) in base_janks else '基线未丢帧')
            if match:
                from .frame_match_reason import match_reason
                row['match_reason']=match_reason(match)
            # Optional context is consumed by the existing scheduler comparison.
            row['baseline_metrics']={dst:b[src] for src,dst in states.items() if src in b}
        output.append(row)
    return output
