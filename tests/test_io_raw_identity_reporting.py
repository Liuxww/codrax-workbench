"""Missing path mappings retain traced file identities through native IO attribution."""
from copy import deepcopy

import pytest

from perfsage.analysis.rules import analyze_observation
from perfsage.vnext.legacy_report_adapter import _hypothesis_detail, _io_other_files


def io_hypothesis(requests):
    observation=dict(observation_id='raw-io',thread_id=10,evidence_refs=[],
                     comparison={'status':'single_dataset'})
    result=dict(states_ns={'io':8_000_000,'d':0},unknown_ns=0,
        thread_identity={'status':'single_incarnation'},
        kernel_wait_context=dict(blocked_reasons=[],io_requests=requests))
    return analyze_observation(observation,result)[0][0]


def request(dev='123:456',ino=0x123,**fields):
    return dict(dev=dev,ino=ino,ino_text='0x123',issuer_tid=10,
        io_state_intervals=[dict(start_ns=0,end_ns=8_000_000)],**fields)


@pytest.mark.parametrize('conversion',[None,{'status':'unresolved'},
    {'status':'failed'},{'status':'mapped','mapped':{}}])
def test_unmapped_file_keeps_original_dev_ino_in_shared_native_root_and_report(conversion):
    row=request()
    if conversion is not None:row['conversion']=conversion
    before=deepcopy(row)
    root=io_hypothesis([row])
    assert root['mechanism']=='io_blocking' and root['status']=='supported'
    assert root['io_detail']['file']=='dev 123:456 ino 0x123'
    assert root['io_detail']['file_identity_kind']=='raw_dev_ino'
    assert root['io_detail']['impact_duration_ns']==8_000_000
    assert 'dev 123:456 ino 0x123' in _hypothesis_detail(root)
    assert 'dev 123:456 ino 0x123' in _hypothesis_detail(dict(mechanism='sleep_dependency',status='supported',
        sleep_detail=dict(root_cause=root)))
    assert row==before


def test_trace_inode_text_is_preserved_without_radix_conversion():
    row=request(ino=123);row['ino_text']='123'
    root=io_hypothesis([row])
    assert root['io_detail']['file']=='dev 123:456 ino 123'


def test_other_io_identities_use_the_same_report_fallback():
    first=request();second=request(dev='123:789',ino=0x456);second['ino_text']='0x456'
    root=io_hypothesis([first,second])
    assert root['io_detail']['impact_duration_ns']==4_000_000
    assert _io_other_files(root)[0]['path']=='dev 123:789 ino 0x456'
    assert _io_other_files(dict(mechanism='sleep_dependency',sleep_detail=dict(root_cause=root)))[0]['path']=='dev 123:789 ino 0x456'


def test_missing_request_identity_is_explicit_instead_of_reporting_mapping_failure():
    root=io_hypothesis([])
    assert root['status']=='supported' and root.get('io_detail') is None
    assert 'dev/ino' in root['reason'] and '没有完成文件映射' not in root['reason']












def test_unselected_small_state_and_model_candidates_cannot_replace_primary_gap():
    from perfsage.analysis.results import _display_hypothesis
    primary=dict(mechanism='unknown',status='insufficient',state_analysis=dict(selected_states=['running'],branches=[
        dict(state='io',mechanism='io_blocking',status='supported',io_detail={'file':'dev 1:2 ino 3'}),
        dict(state='running',mechanism='function_load',status='supported',function='modelGuess',source='llm')]))
    assert _display_hypothesis({'hypotheses':[primary]}) is primary








def test_native_running_fallback_remains_bounded_and_rejects_invalid_facts():
    from perfsage.analysis.decision_kernel import running_fallback_states
    assert running_fallback_states([61,13,12,11,3],100)==[0,1,2]
    assert running_fallback_states([90,2,0,0,8],100)==[0]
    with pytest.raises(ValueError):running_fallback_states([90,-1,0,0,11],100)


