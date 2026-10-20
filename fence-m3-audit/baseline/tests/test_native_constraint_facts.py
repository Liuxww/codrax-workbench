"""Version-gated scheduler snapshot facts through the production unit ABI."""
import pytest

from test_native_unit_sources_production import execute


@pytest.mark.parametrize('platform,info,expected',[
    ('guest','1,100,1,0,0',True),
    ('all','1,100,1,0,0',True),
    ('aosp','1,100,1,0,0',False),
    ('guest','1,100,1,0',False),
])
def test_snapshot_brackets_and_platform_do_not_extrapolate_or_guess(tmp_path,platform,info,expected):
    text='\n'.join([
        'com.demo.app-10 (10) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.demo.app next_pid=10 next_prio=120 next_info='+info,
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        'com.demo.app-10 (10) [000] .... 1.121000000: print: E',
        'com.demo.app-10 (10) [000] .... 1.130000000: sched_switch: prev_comm=com.demo.app prev_pid=10 prev_prio=120 prev_state=R ==> next_comm=com.demo.app next_pid=10 next_prio=120 next_info='+info,
        'com.demo.app-10 (10) [000] .... 1.150000000: sched_switch: prev_comm=com.demo.app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120',
    ])+'\n'
    metric=dict(source_id='external',metric_id='snapshot',record_id='snapshot',side='target',
        metric_kind='jank',metric_definition_id='external',definition_revision='1',count=1,scope={},
        locations=[dict(trace_id='actual.ftrace',unit='ns',start=1001000000,end=1121000000,thread_id=10)])
    result=execute(tmp_path,text=text,metrics=[metric],configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in result['findings'] if row['metric_id']=='snapshot')
    facts=finding['native_frame_work_facts']['resource_context']
    epochs=facts.get('next_info_epochs',[])
    assert bool(epochs) is expected
    if expected:
        assert epochs==[dict(raw=info,format='harmony_next_info_5_6',allowed_cpus=[0],load=100,
            sched_group=1,ices_boost=False,smt_expel=0,cgroup_id=None,
            start_ns=1001000000,end_ns=1121000000,source_lines=[1,4])]
        assert facts['constraint_cpu_running']==[dict(cpu=0,thread_id=10,start_ns=1001000000,end_ns=1121000000)]
        assert facts['constraint_runnable_intervals']==[]
    assert not any(row['root_cause_id']=='cpu_affinity_wait' for row in finding['native_frame_explanations'])
