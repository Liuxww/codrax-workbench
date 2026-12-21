"""Production regressions for the 59949604 and 2ba27644 report chains."""
from copy import deepcopy
from pathlib import Path
import hashlib
import pytest

from perfsage.vnext.paired_frame_report import frame_comparison
from perfsage.vnext.window_preview import project_window_preview
from perfsage.vnext.window_report import build_fence_window_payload
from perfsage.vnext.native_result_projection import mode_result
from perfsage.vnext.legacy_report_adapter import adapt
from test_native_parallel_1_sources_scopes import _execute, _source
from test_native_frame_report_parity import joint_trace
from test_native_frame_render_scope import execute
from test_native_content_paths import guest_fence_trace
from test_report_adapter_contracts import input_cases


@pytest.mark.parametrize('status',['baseline_jank','baseline_normal'])
def test_native_correspondence_reaches_existing_report_without_selecting_a_new_pair(status):
    value=deepcopy(input_cases()['comparison']);target=value['findings'][0]
    target['comparison']=dict(status='paired',basis='frame_correspondence',baseline_observation_ids=['baseline'],
        frame_match=dict(status=status,baseline_observation_id='baseline',score=.8458,
            reasons=['saved native match'],reason_summary='native correspondence'))
    before=deepcopy(value)
    frame=adapt(value,explanation_source=lambda *a,**k:{})['frame']['items'][0]
    assert frame['baseline_match']['matched'] and frame['baseline_match']['score']==.8458
    assert frame['baseline']['frame_status']==('jank' if status=='baseline_jank' else 'normal')
    assert frame['baseline']['match_reason']=='native correspondence'
    assert value==before


def test_correspondence_rejects_conflict_and_does_not_choose_a_cohort_member():
    value=dict(status='cohort',baseline_observation_ids=['a','b'])
    assert 'baseline_observation_id' not in frame_comparison(value)
    value['frame_match']=dict(status='baseline_jank',baseline_observation_id='a')
    with pytest.raises(ValueError,match='conflicting'):frame_comparison(value)


def test_existing_conclusion_merger_preserves_native_blocking_chain():
    from perfsage.analysis.explanations import append_explanations
    first=dict(root_cause_id='bufferqueue_wait',root_cause='BufferQueue 等待',evidence='原证据',impact_duration_ms=4.97)
    extra=dict(first,evidence='阻塞线程证据',blocking_chain=[dict(thread_id=202,root_status='supported')],blocking_status='dependency_observed')
    result=append_explanations([first],[extra])
    assert len(result)==1 and result[0]['blocking_chain']==extra['blocking_chain']
    assert result[0]['impact_duration_ms']==4.97


def test_rejected_wait_evidence_is_visible_without_promoting_a_cause():
    from perfsage.vnext.native_supplementary_projection import append_native_investigation_evidence
    first=dict(root_cause='原因待确认',status='insufficient',evidence='')
    row=dict(root_cause_id='bufferqueue_wait',blocking_status='dependency_observed',
             evidence='TID 202：原生子调查',impact_admission='below_threshold',
             impact_duration_ns=5000000,impact_threshold_ns=6000000)
    result=append_native_investigation_evidence([first],dict(native_frame_explanation_evidence=[row]))
    assert len(result)==1 and result[0]['root_cause']==first['root_cause']
    assert result[0]['status']=='insufficient' and 'TID 202' in result[0]['evidence']
    assert '低于原生准入门槛' in result[0]['evidence'] and first['evidence']==''


@pytest.mark.parametrize('measurements,expected',[
    (dict(impact_duration_ms=5,impact_threshold_ns=6000000),'实测影响 5.00 ms'),
    (dict(impact_duration_ns=5000000),'门槛值未保存'),
    ({},'影响时长未保存'),
    (dict(impact_duration_ns=None,impact_duration_ms=float('nan')),'影响时长未保存'),
    (dict(impact_duration_ns=True,impact_duration_ms=-1),'影响时长未保存'),
])
def test_rejected_wait_projection_handles_saved_ms_and_missing_measurements(measurements,expected):
    from perfsage.vnext.native_supplementary_projection import append_native_investigation_evidence
    row=dict(blocking_status='blocker_unresolved',evidence='原生等待证据',
             impact_admission='below_threshold',**measurements)
    first=dict(root_cause='原因待确认',status='insufficient',evidence='')
    result=append_native_investigation_evidence([first],dict(native_frame_explanation_evidence=[row]))
    assert expected in result[0]['evidence']
    assert result[0]['status']=='insufficient' and result[0]['root_cause']=='原因待确认'
    assert first['evidence']==''


def test_frame_envelope_is_measured_but_never_becomes_a_specific_load_cause(tmp_path):
    path=joint_trace(tmp_path/'wrapper.ftrace')
    # Remove the concrete shader: the uninstrumented envelope must stay unknown,
    # rather than being published as DrawFrame-high-load or as GPU work.
    text=path.read_text(encoding='utf8').replace('1.013000000: print: B|100|shader_compile','1.013000000: print: C|100|counter')
    text=''.join(line for line in text.splitlines(keepends=True) if '1.080000000: print: E' not in line)
    path.write_text(text,encoding='utf8')
    analysis=execute(tmp_path,[_source('s',path,platform='all')],'guest')
    findings=[f for f in analysis['findings'] if f['side']=='target']
    assert findings
    for finding in findings:
        for h in finding.get('hypotheses') or []:
            assert not (h.get('status')=='supported' and h.get('mechanism')=='function_load' and
                str(h.get('function','')).startswith(('DrawFrame','Choreographer#doFrame')))
        assert all(not c.get('root_cause','').startswith(('DrawFrame','Choreographer#doFrame'))
                   for c in finding.get('native_frame_explanations') or [])
    assert any('DrawFrame' in str(c.get('name')) for f in findings
        for component in f.get('frame_components') or []
        for c in component['finding']['native_frame_work_facts']['functions'])


def _blocking_trace(path,wakeup=True):
    events=[]
    names={100:'com.example.app',101:'RenderThread',202:'ResourceWorker'}
    def event(t,tid,body):
        events.append((t,'%s-%d (100) [000] .... %.9f: %s\n'%(names.get(tid,'swapper'),tid,t,body)))
    def call(a,b,tid,name):event(a,tid,'print: B|100|'+name);event(b,tid,'print: E')
    event(.99,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    call(1,1.110,100,'Choreographer#doFrame 42');call(1.001,1.006,100,'measure')
    call(1.010,1.095,100,'postAndWait')
    event(1.011,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=101 next_prio=120')
    call(1.012,1.085,101,'DrawFrames 42');call(1.013,1.075,101,'dequeueBuffer')
    event(1.014,101,'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=202 next_prio=120')
    call(1.015,1.070,202,'slowResourceRead')
    if wakeup:event(1.071,202,'sched_wakeup: comm=RenderThread pid=101 prio=120 target_cpu=0')
    event(1.072,202,'sched_switch: prev_pid=202 prev_prio=120 prev_state=S ==> next_pid=101 next_prio=120')
    event(1.090,101,'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
    event(1.091,101,'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=100 next_prio=120')
    event(1.120,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    path.write_text(''.join(line for _,line in sorted(events)),encoding='utf8');return path


@pytest.mark.parametrize('wakeup',[True,False])
def test_buffer_wait_tracks_native_dependency_worker_and_its_actual_root(tmp_path,wakeup):
    from test_native_post_wait_sleep import analyze_wait
    outcome, _ = analyze_wait(tmp_path, wakeup, True, platform='guest')
    analysis = outcome['analysis']
    causes=[c for f in analysis['findings'] if f.get('side')=='target'
            for c in f.get('native_frame_explanations') or [] if c['root_cause_id']=='bufferqueue_wait']
    chain=[entry for c in causes for entry in c.get('blocking_chain') or [] if entry['thread_id']==202]
    if wakeup:
        assert causes
        assert chain and any(e['root_cause'].get('function')=='slowResourceRead' and e['root_status']=='supported' for e in chain)
        assert any('TID 202' in c['evidence'] and 'slowResourceRead' in c['evidence'] for c in causes)
    else:
        # A switch-in without a wake event cannot delimit the preceding Sleep
        # contribution. Retain the unknown span; do not manufacture a wait root.
        assert not chain
        assert any((p['finding'].get('native_frame_work_facts') or {}).get('unknown_ns',0)>0
                   for f in analysis['findings'] for p in f.get('frame_components') or [])


def test_window_preview_keeps_scope_and_observed_submission_but_cannot_invent_a_ui_flow():
    producer=dict(thread_id=19050,start_ns=130000,end_ns=140000,name='submitBuffer',source_line=17)
    path=dict(producer_tid=19050,thread_name='Reade2-V17',producer=producer,path='surfaceview_blast')
    row=dict(window=dict(start_ms=.12,end_ms=.15),frame_decision=dict(
        observed_content_paths=[path],analysis_frame_range=dict(start_ns=100000,end_ns=160000)))
    before=deepcopy(row);view=project_window_preview(row,None)
    assert row==before and view['start_ns']==100000 and view['end_ns']==160000
    assert {r['label'] for r in view['interval_regions']}=={'观测区间','实际分析帧范围'}
    assert len(view['milestones'])==6
    assert [m['time_ms'] for m in view['milestones'] if '实际分析' in m['label']]==[0,.06]
    assert view['tracks']==[]  # no saved stack: a proof is only an axis range
    assert len([m for m in view['milestones'] if 'submitBuffer' in m['label']])==2
    assert view['relations']==[]


def test_native_fence_reports_real_frame_ids_and_producer_fragments_without_changing_template(tmp_path):
    path=guest_fence_trace(tmp_path/'window.ftrace')
    source=_source('s',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='s',kind='fence-gap',thread_id=100,start_ms=1180,end_ms=1251,
        platform='guest',application_name='应用显示名',refresh_hz=30)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    calculation=analysis['window_calculations'][0];decision=calculation['frame_decision']
    assert decision.get('content_paths') and all(p['presentation_claim'] is False for p in decision['content_paths'])
    assert decision.get('observed_content_paths')
    projected=mode_result(analysis,dict(window_rows=[calculation['window']]),'fence-gap')
    payload=build_fence_window_payload(dict(projected,trace_count=1));frame=payload['frame']['items'][0]
    assert str(frame['target']['vsync_id'])=='42'
    view=frame['trace_evidence']['target']
    assert not any(e['id'].startswith('content:') for t in view['tracks'] for e in t['events'])
    # Producer observations without a saved call identity do not create a
    # second function lane. The real native frame stack is still projected.
    assert any(t['kind']=='slice' and t['events'] for t in view['tracks'])
    assert any('TID 102' in m['label'] for m in view['milestones'])
