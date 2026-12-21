"""Generic stage occupancy is evidence; concrete frame work remains causal input."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.analysis.public_mechanisms import explain,measure
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config,_source
from test_public_mechanisms import finding,function
from perfsage.analysis.impact import mechanism_impact_threshold


@pytest.mark.parametrize('duration,expected',[(33_000_000,1_650_000),(300_000_000,15_000_000),
    # Nanosecond ABI, 5% rounded up to a whole microsecond.
    (9,1000),(20,1000),(21,1000),(101,1000),(20_000,1000),(20_001,2000),
    (9_007_199_254_740_891,450_359_962_738_000)])
def test_impact_gate_is_exactly_five_percent_without_a_millisecond_floor(duration,expected):
    assert mechanism_impact_threshold(100,100+duration)==expected


@pytest.mark.parametrize('start,end',[(-1,100),(100,100),(101,100),(0,9_007_199_254_740_992)])
def test_five_percent_gate_retains_scope_validation(start,end):
    with pytest.raises(ValueError,match='Invalid conclusion impact scope'):
        mechanism_impact_threshold(start,end)


@pytest.mark.parametrize('marker,context,linked',[
    ('postAndWait',None,True),
    ('syncFrameState',None,True),
    ('FlushLayoutTask','UITaskScheduler::FlushTask',False),
    ('FlushRenderTask','UITaskScheduler::FlushTask',False),
    ('RSMainThread::ProcessCommandUni [1,2]',None,False),
    ('CommitLayers rate:60',None,False),
    ('FFRTex_task|1',None,False),
])
def test_stage_measurement_is_retained_but_never_a_standalone_cause(marker,context,linked):
    row=function(marker,tid=20 if marker=='syncFrameState' else 10,
        state='sleep' if marker=='postAndWait' else 'running')
    value=finding(([function(context)] if context else [])+[row],linked=linked)
    measured=measure(value)
    assert len(measured)==1
    assert measured[0]['evidence_kind']=='stage_measurement'
    assert measured[0]['causal_status']=='not_established'
    assert measured[0]['impact_duration_ms']==20
    assert explain(value)==[]


def _run(tmp_path,child=None):
    events=[]
    def event(stamp,body):
        events.append((stamp,'com.example.app-100 (100) [000] .... %.9f: %s\n'%(stamp,body)))
    event(.99,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    event(1,'print: B|100|Choreographer#doFrame 1')
    event(1,'print: B|100|Choreographer#onVsync 1')
    event(1.0001,'print: E')
    event(1.001,'print: B|100|UITaskScheduler::FlushTask')
    event(1.002,'print: B|100|FlushLayoutTask')
    if child=='two_mechanisms':
        event(1.01,'print: B|100|glCompileShader');event(1.05,'print: E')
        event(1.05,'print: B|100|SkCodec::getPixels');event(1.09,'print: E')
    elif child in ('small_shader','below_threshold_shader','threshold_shader','above_threshold_shader'):
        event(1.01,'print: B|100|glCompileShader')
        event(dict(small_shader=1.013,below_threshold_shader=1.014999999,
                   threshold_shader=1.015,above_threshold_shader=1.015000001)[child],'print: E')
    elif child:
        event(1.01,'print: B|100|'+child)
        event(1.09,'print: E')
    event(1.098,'print: E');event(1.099,'print: E');event(1.1,'print: E')
    event(1.11,'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path=tmp_path/'stages.ftrace'
    path.write_text(''.join(line for _,line in sorted(events,key=lambda row:row[0])),encoding='utf-8')
    source=_source('stages',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='aosp'
    request=_request(dict(run_id='stage-audit',config=config,sources=[source],metrics=[],
        local_scopes=[],comparison_context={}),'stage-audit','stage-audit',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return native_unit.execute(request)['analysis']


@pytest.mark.parametrize('child',[None,'BusinessPaint','glCompileShader'])
def test_actual_abi_stage_does_not_repeat_the_unchanged_coarse_primary(tmp_path,child):
    analysis=_run(tmp_path,child)
    assert len(analysis['metrics'])==1 and analysis['metrics'][0]['count']==1
    frame=analysis['findings'][0]
    stages=[row for row in frame['evidence']['public_mechanisms'] if row['mechanism']=='oh_ui_layout_execution']
    assert len(stages)==1 and stages[0]['impact_ns']==96_000_000
    assert stages[0]['evidence_kind']=='stage_measurement'
    assert all(row['mechanism']!='oh_ui_layout_execution' for row in frame['hypotheses'])
    assert all(row.get('root_cause_id')!='oh_ui_layout_execution' for row in analysis['decisions'])
    assert all(row.get('mechanism')!='oh_ui_layout_execution' for row in analysis['groups'])
    assert all(row.get('root_cause_id')!='oh_ui_layout_execution' for row in frame['native_frame_explanations'])
    primary=frame['primary_conclusion']
    if child:
        assert primary['status']=='supported'
        assert primary['function']==child
        assert primary['function_detail']['exclusive_running_ns']==80_000_000
    else:
        assert primary['status']=='supported'
        assert primary['mechanism']=='function_load'
        assert primary['function']=='FlushLayoutTask'
    assert frame['hypotheses'][0]==primary
    assert all(row.get('mechanism')!='oh_ui_layout_execution'
               for row in analysis['impact_attribution']['problems'])


def test_independent_specific_work_is_not_removed_merely_for_sharing_a_parent(tmp_path):
    frame=_run(tmp_path,'two_mechanisms')['findings'][0]
    work={row['root_cause_id']:row for row in frame['native_frame_explanations']}
    primary=frame['primary_conclusion']
    represented=set(work)
    # An exact duplicate may be represented by the preserved coarse primary;
    # the other independent mechanism must still survive as a refinement.
    identity={'glCompileShader':'shader_compile','SkCodec::getPixels':'image_decode'}
    assert primary['function'] in identity
    assert primary['function_detail']['exclusive_running_ns']==40_000_000
    represented.add(identity[primary['function']])
    assert {'shader_compile','image_decode'}<=represented
    assert work
    for cause in work.values():assert cause['impact_duration_ms']==40
    assert 'oh_ui_layout_execution' not in work


@pytest.mark.parametrize('child,admitted',[('small_shader',False),('below_threshold_shader',False),
    ('threshold_shader',True),('above_threshold_shader',True)])
def test_actual_unit_applies_gate_to_all_supplementary_exit_paths(tmp_path,child,admitted):
    analysis=_run(tmp_path,child)
    frame=analysis['findings'][0]
    assert analysis['metrics'][0]['count']==1
    assert any(row.get('root_cause_id')=='shader_compile' for row in frame['native_frame_explanations'])==admitted
    from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions
    displayed=_saved_frame_conclusions(frame,frame['native_frame_explanations'])
    assert any(row.get('root_cause_id')=='shader_compile' for row in displayed)==admitted
    for row in frame['native_frame_explanations']:
        assert row['impact_admission']=='admitted'
        assert row['impact_ratio']>=.05
        assert row['impact_threshold_ns']==5_000_000
    assert not any(row.get('mechanism')=='shader_compile' and row.get('status')=='supported'
                   for row in frame['hypotheses']) or admitted
