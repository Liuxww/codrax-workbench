

def frame(time,events=(),lifecycle=None):
    row={'_operation_offset_us':time,'kernel_time':time,'_event_anchors':tuple((name,time-start) for name,start in events)}
    if lifecycle:
        row['_lifecycle_anchor']=lifecycle[0]
        row['_lifecycle_offset_us']=time-lifecycle[1]
        row['_lifecycle_semantic_identity']='MainActivity'
    return row










