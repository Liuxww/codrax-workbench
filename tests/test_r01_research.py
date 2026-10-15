"""Executable R01 guardrails on the actual native path, not model answers."""
from copy import deepcopy
import pytest
from perfsage.analysis.public_mechanisms import explain,transaction_members,needs_states
from test_public_mechanisms import finding,function,MS


def test_all_uint64_transaction_members_are_preserved_without_partial_edges():
    values=transaction_members(['H:RSMainThread::ProcessCommandUni [15255,6] [7,18446744073709551615]|M0538',
        'ProcessCommandUni [15255,6] [7,', 'ProcessCommandUni [1,2] [1,2]',
        'ProcessCommandUni [-1,2]', 'ProcessCommandUni [2147483648,2]',
        'ProcessCommandUni [1,18446744073709551616]', 'ProcessCommandUni [1,2x]',
        'ProcessCommandUni', 'ProcessCommandUni [ 1 , 0 ]'])
    assert values[0]==dict(status='valid',members=[dict(sender_pid=15255,transaction_index='6'),
        dict(sender_pid=7,transaction_index='18446744073709551615')])
    assert all(value==dict(status='malformed',members=[]) for value in values[1:7])
    assert values[7]==dict(status='valid',members=[])
    assert values[8]['members']==[dict(sender_pid=1,transaction_index='0')]


def test_command_explanation_carries_native_batch_and_pinned_offline_guidance():
    value=finding([function('H:RSMainThread::ProcessCommandUni [15255,6] [7,8]')])
    result=explain(value)[0]
    assert len(result['transaction_batches'][0]['members'])==2
    guide=result['code_guidance'];location=guide['implementation_locations'][0]
    assert guide['status']=='investigation_direction' and not guide['code_change_approved']
    assert not guide['device_source_location_verified']
    assert location['commit']=='0fa4396a14a9717472a45ca45f184338760f720a'
    assert '#L1372' in location['url']
    value['result']['functions'][0]['name']='RSMainThread::ProcessCommandUni [1,2] [7,'
    assert explain(value)[0]['transaction_batches']==[dict(status='malformed',members=[])]


def test_commit_marker_measures_cpu_not_present_or_queue_wait():
    name='H:CommitLayers rate:60,now:100,vsyncId:7,size:3,surface'
    assert needs_states(name)
    result=explain(finding([function(name)]))[0]
    assert result['root_cause_id']=='oh_hardware_commit_execution'
    assert result['impact_duration_ms']==20
    assert '不证明Repaint' in result['evidence']
    assert not result['code_guidance']['code_change_approved']
    assert explain(finding([function(name,state='sleep')]))==[]
    assert explain(finding([function(name,complete=False)]))==[]


def test_early_ui_release_remains_synchronization_not_gpu_completion():
    wait=function('postAndWait',state='sleep',b=10*MS)
    render=function('syncFrameState',tid=20,a=5*MS,b=20*MS)
    value=finding([wait,render],linked=True)
    result=explain(value)
    assert [row['root_cause_id'] for row in result]==['aosp_render_sync_wait','aosp_render_state_sync']
    assert [row['impact_duration_ms'] for row in result]==[10,15]
    assert all(row['code_guidance']['status']=='investigation_direction' for row in result)
    assert all(not row['code_guidance']['code_change_approved'] for row in result)
    assert explain(deepcopy(value))==result


def test_code_guidance_survives_common_conclusion_projection():
    from perfsage.analysis.explanations import append_explanations
    from perfsage.vnext.external_report import _frame_summary
    causes=explain(finding([function('RSMainThread::ProcessCommandUni [1,2]')]))
    primary=dict(root_cause='既有根因',root_cause_id='existing',rank=1,evidence='original')
    merged=append_explanations([primary],causes)
    assert merged[0]['root_cause']=='既有根因'
    projected=_frame_summary(dict(target=dict(analysis_results=merged)))
    assert any(row.get('code_guidance') for row in projected['target']['analysis_results'])


@pytest.mark.parametrize('flags',['[10,6] [7,','[10,6] [10,6]','[10,6] [8,18446744073709551616]'])
def test_real_fence_entry_does_not_use_a_valid_prefix_of_bad_batch(flags):
    from test_reverse_fence_chain import fixture
    from perfsage.analysis.fence_chain import resolve
    raw=fixture('harmony')
    raw['functions']['30'][1]['name']='H:RSMainThread::ProcessCommandUni '+flags
    assert resolve(raw,220,231,'harmony')['chains']==[]


def test_real_fence_entry_supports_uint64_identity_without_overflow():
    from test_reverse_fence_chain import fixture
    from perfsage.analysis.fence_chain import resolve
    raw=fixture('harmony');large='18446744073709551615'
    raw['functions']['10'][1]['name']='H:MarshRSTransactionData transactionFlag:[10,'+large+']'
    raw['functions']['30'][1]['name']='H:RSMainThread::ProcessCommandUni [10,'+large+']'
    assert resolve(raw,220,231,'harmony')['chains'][0]['application']['frame_id']=='45'
