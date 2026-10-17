

def node(name,states,children=()):
    return dict(thread_name=name,thread_id=name,start_time_us=0,end_time_us=10000,
                duration_ms=10,states_ms=states,children=list(children))












