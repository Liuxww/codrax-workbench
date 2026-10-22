"""Exact saved scope/enum projection; no scene inference from names or timings."""
from .saved_report_inputs import source_applications


def private_object_identities(result):
    """Preserve opaque IO identity before online display redacts file paths."""
    import hashlib
    def hypothesis(value,depth=0):
        if not isinstance(value,dict) or depth>4:return value
        output=dict(value);io=value.get('io_detail')
        if isinstance(io,dict):
            def file_row(row):
                row=dict(row);path=row.get('file_path') or row.get('file')
                if isinstance(path,str) and path:row['report_file_identity']=hashlib.sha256(path.encode('utf-8')).hexdigest()
                return row
            output['io_detail']=file_row(io)
            if isinstance(io.get('other_files'),list):output['io_detail']['other_files']=[file_row(row) for row in io['other_files'] if isinstance(row,dict)]
        sleep=value.get('sleep_detail')
        if isinstance(sleep,dict) and isinstance(sleep.get('root_cause'),dict):
            output['sleep_detail']=dict(sleep,root_cause=hypothesis(sleep['root_cause'],depth+1))
        return output
    return dict(result,findings=[dict(row,hypotheses=[hypothesis(h) for h in row.get('hypotheses',[])]) for row in result.get('findings',[])])


def prepare(result):
    apps=source_applications(result);annotations={}
    for finding in result.get('findings',[]):
        key=tuple(finding.get(field) for field in ('source_id','thread_id','start_ns','end_ns'))
        if any(value is None for value in key):continue
        scope=finding.get('scope') or {};extra={field:scope[field] for field in ('frame_type','frame_types','startup_type') if field in scope}
        code=((finding.get('window_evidence') or {}).get('experience_impact') or {}).get('code')
        # Map already-published native classifications only on the exact frame.
        kinds={'first_window_draw':['first_frame'],'first_frame_after_event':['first_frame'],
               'click_first_frame':['first_frame','click_frame'],'initial_touch_moves':['first_frame','click_frame']}.get(code)
        if kinds and 'frame_type' not in extra and 'frame_types' not in extra:extra['frame_types']=kinds
        annotations[key]=None if key in annotations and annotations[key]!=extra else extra
    payload=result.get('operation_frame_observations')
    if not isinstance(payload,dict):return result
    # Older receipts retain count-only baseline frames in the compact operation
    # inventory but omit them from the timeline rows. Project those saved facts
    # only; no Trace access, duration detector, matching or root investigation.
    frame_fields=('source_id','thread_id','frame_identity','source_call','start_ns','end_ns')
    saved_rows=list(payload.get('rows',[]))
    present={tuple(row.get(field) for field in frame_fields) for row in saved_rows}
    for operation in (result.get('operation_frame_inventory') or {}).get('operations',[]):
        if operation.get('status') not in ('observed','truncated'):continue
        source=operation.get('source_id');side=operation.get('side')
        if side not in ('target','baseline') or not source:continue
        for frame in operation.get('frames',[]):
            key=(source,*(frame.get(field) for field in frame_fields[1:]))
            if key in present:continue
            if (any(type(frame.get(field)) is not int for field in ('start_ns','end_ns'))
                    or frame['end_ns']<=frame['start_ns']):continue
            state=frame.get('detection_state')
            if type(state) is not int:continue
            row=dict(frame,source_id=source,side=side)
            row.update(scope=operation.get('scope') or {},name=frame.get('name'),
                       is_jank=None if state<0 else state>0)
            saved_rows.append(row);present.add(key)
    rows=[];coverage=[]
    for name,destination in (('rows',rows),('coverage',coverage)):
        for row in saved_rows if name=='rows' else payload.get(name,[]):
            scope=dict(row.get('scope') or {})
            app=scope.get('application_name') or scope.get('application') or apps.get(row.get('source_id'))
            if app:scope.update(application_name=app,application=app)
            key=tuple(row.get(field) for field in ('source_id','thread_id','start_ns','end_ns'))
            for field,value in (annotations.get(key) or {}).items():scope.setdefault(field,value)
            destination.append(dict(row,scope=scope))
    return dict(result,operation_frame_observations=dict(payload,rows=rows,coverage=coverage))
