"""Same named function and same total delta, three different raw event histories."""


def call_record(count, duration_ms, complete=True):
    children=[dict(node_id='call-'+str(i),event_name='UI_Measure',start_time_us=i*duration_ms*1000,
                   duration_us=duration_ms*1000,children=[]) for i in range(count)]
    tree=dict(schema_version='frame_call_tree/0.1',threads=[dict(thread_role='main',thread_id=1,
        thread_name='main',roots=[dict(node_id='root',event_name='doFrame',start_time_us=0,
                                      duration_us=count*duration_ms*1000,children=children)])])
    return dict(status='available',complete=complete,raw_facts=[tree])


def wake_record(count, duration_ms, wait_ms=0, partial=False):
    slices=[]
    for i in range(count):
        start=i*duration_ms*1000
        run=duration_ms-wait_ms
        slices.append(dict(state='running',start_time_us=start,duration_us=run*1000))
        if wait_ms and not partial:
            slices.append(dict(state='sleep',start_time_us=start+run*1000,duration_us=wait_ms*1000))
    tree=dict(schema_version='frame_wakeup_tree/0.1',direction='blocked_thread_to_upstream_dependency',
        roots=[dict(node_id='thread',thread_id=1,thread_name='main',dependency_start_time_us=0,
                    dependency_end_time_us=count*duration_ms*1000,scheduler_slices=slices,children=[])])
    return dict(status='available',complete=not partial,raw_facts=[tree])


def scenarios():
    base=call_record(2,2)
    return [dict(name='调用次数增加',target=call_record(4,2),baseline=base,wake_target=None,wake_baseline=None),
            dict(name='单次耗时增加',target=call_record(2,4),baseline=base,wake_target=None,wake_baseline=None),
            dict(name='函数内等待增加',target=call_record(2,4),baseline=base,
                 wake_target=wake_record(2,4,2),wake_baseline=wake_record(2,2)),
            dict(name='树不完整',target=call_record(2,4,False),baseline=base,wake_target=None,wake_baseline=None)]


def child_scenarios():
    def make(parent_ms, first_ms, second_ms):
        record=call_record(2,parent_ms)
        for i,node in enumerate(record['raw_facts'][0]['threads'][0]['roots'][0]['children']):
            start=node['start_time_us']
            node['children']=[dict(node_id='text-'+str(i),event_name='measureText',start_time_us=start,
                duration_us=first_ms*1000,children=[]),
                dict(node_id='layout-'+str(i),event_name='calculateChildBounds',
                start_time_us=start+first_ms*1000,duration_us=second_ms*1000,children=[])]
        return record
    baseline=make(2,0.5,0.5)
    return [dict(name='measure增加集中在文本测量',target=make(4,1.5,0.5),baseline=baseline,wake_target=None,wake_baseline=None),
            dict(name='measure增加集中在子布局计算',target=make(4,0.5,1.5),baseline=baseline,wake_target=None,wake_baseline=None)]
