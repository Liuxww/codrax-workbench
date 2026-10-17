from copy import deepcopy
import pytest
from perfsage.startup_function_load import project_function_load,merge_function_load_causes,project_startup_function_loads
from test_startup_wait_analysis import fixture


def load(name,a,b,running,calls=1):
    h=dict(mechanism='function_load',status='supported',function=name,
        function_detail=dict(name=name,calls=calls,exclusive_running_ns=running*1e6,
                             inclusive_running_ns=running*1e6,exclusive_wall_ns=(b-a)*1000,
                             inclusive_wall_ns=(b-a)*1000))
    return dict(thread_name='主线程',function_name='outer',path=['outer'],state='Running',
        title=name+'高负载',duration_ms=(b-a)/1000,count=1,intervals_us=[[a,b]],wait_root_causes=[h])


def test_projection_uses_shared_leaf_running_not_outer_wall_time():
    cost=load('decode',0,20000,8,2);before=deepcopy(cost)
    projected=project_function_load(cost,dict(thread_id=10,slices=[
        dict(id=2,name='decode',thread_id=10,start_us=1000,end_us=5000,path=['outer','decode']),
        dict(id=3,name='decode',thread_id=10,start_us=9000,end_us=13000,path=['outer','decode'])]))
    assert projected['function_name']=='decode' and projected['path']==['outer','decode']
    assert projected['duration_ms']==projected['impact_ms']==8 and projected['count']==2
    assert projected['intervals_us']==[[1000,5000],[9000,13000]]
    assert cost==before






def test_saved_startup_replay_is_immutable_and_idempotent():
    cost=load('decode',0,20000,8,2)
    row=dict(thread_id=10,startup_causes=[cost],flow_analysis=dict(stages=[
        dict(stage='Application',start_us=0,end_us=20000,causes=[cost])]))
    before=deepcopy(row)
    result=project_startup_function_loads(row)
    assert row==before
    assert result['startup_causes'][0]['duration_ms']==8
    assert result['flow_analysis']['stages'][0]['causes'][0]['function_name']=='decode'
    assert project_startup_function_loads(result) is result
