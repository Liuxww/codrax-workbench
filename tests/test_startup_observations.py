from copy import deepcopy
import pytest

from perfsage.startup_observations import startup_call_observations,assign_startup_causes
from perfsage.startup_wait_analysis import explain_startup_waits
from test_startup_wait_analysis import fixture


def complete_call_fixture():
    row,facts=fixture()
    row.update(start_us=0,first_frame_us=20000,complete_us=None,evidence_end_us=20000,
        slices=[dict(id=0,thread_id=10,name='postAndWait',path=['postAndWait'],start_us=0,end_us=20000)])
    row['flow_analysis']['stages']=[dict(stage='Application',start_us=0,end_us=10000,causes=[]),
        dict(stage='Activity',start_us=10000,end_us=20000,causes=[])]
    base=row['time_budget'][0]
    row['time_budget']=[dict(base,start_us=i*100,end_us=(i+1)*100,duration_ms=.1) for i in range(200)]
    return row,facts


def test_scheduler_fragments_and_phases_do_not_split_root_query():
    row,facts=complete_call_fixture()
    explain_startup_waits(row,facts)
    assert row['wait_analysis']['queries']==1
    assert len(row['startup_causes'])==1
    cause=row['startup_causes'][0]
    assert cause['title']=='postAndWait被RenderThread阻塞，decodeImage高负载'
    assert cause['intervals_us']==[[0,20000]]
    assert cause['impact_ms']==20
    assert cause['affected_stages']==['Application','Activity']
    attached=[p['causes'][0] for p in row['flow_analysis']['stages']]
    assert attached[0]['cause_id']==attached[1]['cause_id']
    assert all(c['intervals_us']==[[0,20000]] for c in attached)
    assert [c['stage_overlap_ms'] for c in attached]==[10,10]


def test_complete_calls_are_distinct_and_selection_does_not_mutate_facts():
    row,_=complete_call_fixture()
    row['slices']=[dict(row['slices'][0],end_us=10000),dict(row['slices'][0],id=1,start_us=10000)]
    before=deepcopy(row)
    costs=startup_call_observations(row)
    assert len(costs)==2
    assert [c['duration_ms'] for c in costs]==pytest.approx([10,10])
    assert row==before


def test_half_open_phase_boundaries_do_not_attach_touching_cause():
    phases=[dict(stage='A',start_us=0,end_us=10),dict(stage='B',start_us=10,end_us=20)]
    cause=dict(intervals_us=[[10,20]])
    assign_startup_causes(phases,[cause])
    assert phases[0]['causes']==[]
    assert cause['affected_stages']==['B']
