from copy import deepcopy


def finding(identity,wrapper=False):
    nodes=[dict(thread_id=10,thread_name='UI',states_ns={'sleep':20}),
           dict(thread_id=20,thread_name='arbitrary-service',states_ns={'running':20})]
    edges=[dict(wakee_tid=10,waker_tid=20,start_ns=0,end_ns=20,depth=1,
        relation='observed_wakeup_source',wait_state='sleep',source_lines=[1,2])]
    if wrapper:
        nodes.append(dict(thread_id=30,thread_name='wrapper',states_ns={'sleep':20}))
        edges[0]['waker_tid']=30
        edges.append(dict(edges[0],wakee_tid=30,waker_tid=20,depth=2,source_lines=[3,4]))
    return dict(observation_id=identity,source_id=identity,thread_id=10,
        scope={'platform':'aosp','application':'app'},result={'wakeup_source_graph':dict(nodes=nodes,edges=edges)})








