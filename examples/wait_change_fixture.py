"""Synthetic raw dependency intervals with different scheduling histories."""
def record(states, *, count=1, complete=True, present=True):
    children=[]
    cursor=0
    for i in range(count):
        start=cursor
        slices=[]
        for state,ms in states:
            slices.append(dict(state=state,start_time_us=cursor,duration_us=ms*1000))
            cursor+=ms*1000
        children.append(dict(node_id='worker-'+str(i),thread_id=2,thread_name='RenderWorker',
            dependency_start_time_us=start,dependency_end_time_us=cursor,scheduler_slices=slices,children=[]))
    return dict(status='available',complete=complete,raw_facts=[dict(schema_version='frame_wakeup_tree/0.1',
        direction='blocked_thread_to_upstream_dependency',roots=[dict(node_id='main',thread_id=1,
            thread_name='main',dependency_start_time_us=0,dependency_end_time_us=cursor,
            scheduler_slices=[],children=children if present else [])])])


def scenarios():
    baseline=record([('running',4)])
    return [dict(name='依赖线程执行增加',target=record([('running',8)]),baseline=baseline),
            dict(name='依赖线程等待CPU增加',target=record([('running',4),('runnable',4)]),baseline=baseline),
            dict(name='依赖线程IO增加',target=record([('running',4),('io',4)]),baseline=baseline),
            dict(name='重复等待增加',target=record([('running',4)],count=2),baseline=baseline),
            dict(name='新增等待对象',target=record([('running',8)]),baseline=record([('running',4)],present=False)),
            dict(name='明细不完整',target=record([('running',8)],complete=False),baseline=baseline)]
