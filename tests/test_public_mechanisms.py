from copy import deepcopy
import pytest
from perfsage.analysis.public_mechanisms import measure

MS=1_000_000
def function(name,tid=10,a=0,b=20*MS,state='running',complete=True):
    return dict(name=name,thread_id=tid,start_ns=a,end_ns=b,marker_complete=complete,state_intervals_ns={state:[[a,b]]})

def finding(functions,linked=False):
    result=dict(functions=functions)
    if linked:result['android_frame_scope']=dict(frame_vsync_id=100,main_thread_id=10,render_thread_id=20)
    return dict(thread_id=10,start_ns=0,end_ns=20*MS,result=result)


def test_aosp_wait_requires_same_frame_context_and_measured_sleep():
    value=finding([function('postAndWait',state='sleep')],linked=True)
    result=measure(value)
    assert result[0]['root_cause_id']=='aosp_render_sync_wait' and result[0]['impact_duration_ms']==20
    assert result[0]['code_provenance']['applicability']=='upstream_reference_not_vendor_build_mapping'
    assert measure(finding([function('postAndWait',state='sleep')]))==[]
    assert measure(finding([function('postAndWait')],linked=True))==[]
    assert measure(finding([function('postAndWait',state='sleep',complete=False)],linked=True))==[]


def test_arkui_layout_requires_enclosing_same_thread_context():
    layout=function('H:FlushLayoutTask',a=2*MS,b=18*MS)
    scope=function('H:UITaskScheduler::FlushTask')
    assert measure(finding([layout]))==[]
    assert measure(finding([function('H:UITaskScheduler::FlushTask',tid=11),layout]))==[]
    assert measure(finding([function('H:UITaskScheduler::FlushTask',b=MS),layout]))==[]
    result=measure(finding([scope,layout]))
    assert result[0]['root_cause_id']=='oh_ui_layout_execution' and result[0]['impact_duration_ms']==16


def test_rs_command_is_execution_not_unmarshalling_and_needs_running():
    result=measure(finding([function('H:RSMainThread::ProcessCommandUni [15255,6]|M0538')]))
    assert result[0]['root_cause_id']=='oh_rs_command_execution'
    assert '事务命令处理' in result[0]['root_cause'] and '反序列化' not in result[0]['root_cause']
    assert measure(finding([function('H:RSMainThread::ProcessCommandUni [15255,6]',state='sleep')]))==[]


def test_overlap_union_and_permutation_are_deterministic():
    functions=[function('UITaskScheduler::FlushTask'),function('FlushLayoutTask',a=0,b=12*MS),function('FlushLayoutTask',a=8*MS,b=20*MS)]
    first=measure(finding(functions));second=measure(finding(list(reversed(functions))))
    assert first==second and first[0]['impact_duration_ms']==20
    for _ in range(20):assert measure(finding(deepcopy(functions)))==first


def test_subthreshold_and_invalid_intervals_are_not_claimed():
    assert measure(finding([function('RSMainThread::ProcessCommandUni',b=100)]))==[]
    bad=function('RSMainThread::ProcessCommandUni');bad['state_intervals_ns']={'running':[[10,5]]}
    with pytest.raises(ValueError):measure(finding([bad]))


@pytest.mark.parametrize('name', ['H:JIT::Compiler frontend', 'H:JIT::Compiler backend'])
def test_ark_jit_uses_existing_identity_with_ark_source(name):
    result = measure(finding([function(name)]))
    assert len(result) == 1 and result[0]['root_cause_id'] == 'jit_compile'
    assert result[0]['code_provenance']['path'] == 'ecmascript/jit/jit_task.cpp'
    assert measure(finding([function(name, tid=11)])) == []
    assert measure(finding([function(name, state='sleep')])) == []
    assert measure(finding([function(name, complete=False)])) == []


def test_ark_jit_compile_wrapper_is_not_execution_alias():
    assert measure(finding([function('H:JIT::Compile:businessMethod')])) == []
