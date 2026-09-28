"""Adapt provider-owned jank frame identities to vNext external metrics."""
from .contracts import stable_id,validate_metric


def metrics(rows):
    output=[]
    for index,row in enumerate(rows):
        provider_trace_id=str(row['trace_id'])
        trace_hint=row.get('trace_path') or row.get('trace_file') or provider_trace_id
        frame_id=str(row['frame_id'])
        start_us=float(row['frame_start_time_us'])
        duration_ms=float(row['frame_duration_ms'])
        scope={key:row.get(key) for key in (
            'application_name','process_name','thread_name','test_case_name','test_case_execution_id',
            'operation_id','operation_name','operation_index','operation_type') if row.get(key) is not None}
        scope.update(provider_trace_id=provider_trace_id,frame_id=frame_id,
                     frame_id_kind='external_frame_id',provider_frame_start_time_us=start_us,
                     provider_frame_duration_ms=duration_ms,provider_thread_id=int(row['thread_id']),
                     authority='provider_load_jank_frames')
        identity=[row['side'],provider_trace_id,frame_id,int(row['thread_id']),start_us,
                  scope.get('test_case_name'),scope.get('test_case_execution_id'),scope.get('operation_id')]
        record=dict(record_id=stable_id('provider-jank',identity),metric_kind='jank',
            metric_definition_id='provider_jank_frame',definition_revision='1',side=row['side'],
            count=1,count_unit='affected_frames',is_anomalous=True,scope=scope,
            locations=[dict(trace_id=str(trace_hint),frame_id_kind='external_frame_id',
                            frame_id=frame_id,provider_frame_start_time_us=start_us,
                            provider_thread_id=int(row['thread_id']))],
            quality_status='observed',calculation='one provider jank row equals one affected frame')
        output.append(validate_metric(record,index))
    return output
