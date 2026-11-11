"""Raw scheduler snapshots persist independently of final report projection.

The scope-query epoch/platform checks live in native_parallel_2_investigation.cpp.
"""
import pytest

from test_native_unit_sources_production import execute
from test_native_io_solution_rs2 import facts_path,read_facts


@pytest.mark.parametrize('platform,info',[
    ('guest','1,100,1,0,0'),
    ('all','1,100,1,0,0'),
    ('aosp','1,100,1,0,0'),
    ('guest','1,100,1,0'),
])
def test_raw_snapshots_are_preserved_without_inventing_affinity_wait(tmp_path,platform,info):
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
    facts=read_facts(facts_path(tmp_path))
    assert facts['next_info']['10']==[[990000000,info,1],[1130000000,info,4]]
    assert not any(row['root_cause_id']=='cpu_affinity_wait' for row in finding['native_frame_explanations'])
