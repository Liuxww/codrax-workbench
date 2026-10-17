"""R02/R03 source-backed behavior on the real C++ analysis path."""
from copy import deepcopy
import pytest
from perfsage.analysis.public_mechanisms import measure,needs_states
from perfsage.analysis import explanations, rules
from test_public_mechanisms import finding,function,MS
from test_scenario_kernel import record


def ipc(flags=None):
    row=record('ipc',sent_ns=0,received_ns=3*MS,start_ns=7*MS,end_ns=15*MS,
        reply_received_ns=19*MS,reply_to='request',worker_tid=20,
        worker_results=[dict(unknown_ns=0,thread_identity={'status':'resolved'},start_time_us=0,end_time_us=20_000)],
        worker_states=[dict(state='running',start_ns=7*MS,end_ns=15*MS)])
    if flags is not None:row['flags']=flags
    return dict(observation_id='public-ipc',thread_id=10,start_ns=0,end_ns=20*MS,
        result={'states_ns':{'sleep':20*MS},'scenario_evidence':{'records':[row]}})










def test_native_ipc_contract_failure_does_not_bypass_oneway_guard():
    current=ipc(1)
    current['result']['scenario_evidence']['records'][0]['relationship']['intervals'][0]['end_ns']=1<<54
    with pytest.raises(ValueError,match='integer contract'):
        explanations.investigate(current,include_existing=False)




def test_ffrt_executor_measures_exact_running_not_wall_time():
    row=function('FFRTex_task|18446744073709551615')
    row['state_intervals_ns']={'running':[[0,4*MS],[10*MS,14*MS]],'sleep':[[4*MS,10*MS],[14*MS,20*MS]]}
    result=measure(finding([row]))
    assert needs_states(row['name']) and len(result)==1
    assert result[0]['root_cause_id']=='oh_ffrt_executor_cpu' and result[0]['impact_duration_ms']==8
    assert result[0]['code_guidance']['implementation_locations'][0]['line']==229
    assert '缺点位不代表未执行' in result[0]['evidence']


@pytest.mark.parametrize('name',['P[sq_4]|3','P 3','FFWK|3','FFRTex_task|','FFRTex_task|-1',
    'FFRTex_task|1junk','FFRTex_task|18446744073709551616','notFFRTex_task|1'])
def test_submit_wake_and_malformed_markers_are_not_task_execution(name):
    assert not needs_states(name)
    assert measure(finding([function(name)]))==[]


def test_ffrt_executor_requires_complete_synchronous_same_thread_evidence():
    for changes in ({'marker_complete':False},{'complete':False},{'async_marker':True},{'thread_id':20},
                    {'state_intervals_ns':{'sleep':[[0,20*MS]]}}):
        row=function('H:FFRTex_task|1');row.update(changes)
        assert measure(finding([row]))==[]


def test_ffrt_duplicate_intervals_permutation_and_shared_query_entry():
    rows=[function('FFRTex_task|1',b=15*MS),function('FFRTex_task|2',a=10*MS)]
    assert measure(finding(rows))==measure(finding(rows[::-1]))
    assert measure(finding(rows))[0]['impact_duration_ms']==20
    from test_deterministic_explanations import fixture,finding as queried
    _,_,raw=fixture('FFRTex_task|1')
    result=explanations.investigate(queried(raw))
    assert not any(row['root_cause_id']=='oh_ffrt_executor_cpu' for row in result['causes'])
