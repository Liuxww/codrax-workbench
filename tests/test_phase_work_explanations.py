from copy import deepcopy

from perfsage.analysis.explanations import append_explanations


def finding(identity, children, *, count=0, app='test.app', operation='scroll'):
    functions=[dict(id=1,name='performTraversals',thread_id=7,start_ns=0,end_ns=50_000_000,
                    complete=True,states_ns={'running':50_000_000})]
    stamp=0
    for index,(name,duration) in enumerate(children,2):
        functions.append(dict(id=index,parent_id=1,name=name,thread_id=7,start_ns=stamp,
            end_ns=stamp+duration,complete=True,marker_complete=True,states_ns={'running':duration}))
        stamp+=duration
    return dict(observation_id=identity,metric_id='metric-'+identity,metric_kind='jank',side='target',count=count,
        start_ns=0,end_ns=60_000_000,thread_id=7,
        scope=dict(platform='aosp',application=app,operation=operation),
        hypotheses=[dict(status='supported',mechanism='function_load',function='performTraversals',
            function_detail=dict(name='performTraversals',exclusive_running_ns=30_000_000,calls=1))],
        result=dict(functions=functions,states_ns={'running':60_000_000}))


def normals(children):
    return [finding('normal-%d' % i,children) for i in range(3)]
















