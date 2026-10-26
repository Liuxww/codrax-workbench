"""Frame-before-window admission through the complete production native ABI."""
import hashlib
import pytest
from test_native_parallel_1_sources_scopes import _execute,_source
from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload


def run_window(tmp_path,mode):
    rows=[]
    def event(ms,body):
        rows.append((ms,len(rows),f'com.demo.app-100 (100) [000] .... {ms/1000:.9f}: {body}\n'))
    def call(a,b,name):
        event(a,'print: B|100|'+name);event(b,'print: E')
    def switch(ms,running):
        event(ms,('sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'
            if running else 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'))
    switch(999,True)
    if mode not in ('missing_previous','partial_busy'):call(1000,1005,'Choreographer#doFrame 1')
    if mode in ('busy','missing_previous'):call(1005,1045,'BeforeFrameWork')
    if mode in ('fragmented','partial_busy','partial_gap_busy'):
        call(1005,1025,'BeforeFrameWork')
        switch(1025,False)
        if mode!='partial_gap_busy':event(1035,'sched_wakeup: comm=com.demo.app pid=100 prio=120 target_cpu=0')
        switch(1035,True)
        call(1035,1045,'BeforeFrameTail')
    if mode=='early_tiny':
        call(1005,1006,'TinyBeforeIdle');switch(1006,False)
        event(1045,'sched_wakeup: comm=com.demo.app pid=100 prio=120 target_cpu=0');switch(1045,True)
    if mode in ('idle','blocked','mixed','gap'):
        switch(1005,False)
        resume=1045 if mode!='mixed' else 1040
        if mode!='gap':event(resume,'sched_wakeup: comm=com.demo.app pid=100 prio=120 target_cpu=0')
        switch(resume,True)
    if mode=='blocked':call(1005,1045,'monitor contention with owner 200')
    call(1045,1050,'Choreographer#doFrame 2')
    switch(1051,False);event(1052,'print: C|100|tail|1')
    path=tmp_path/'pre-frame.ftrace';path.write_text(''.join(x[2] for x in sorted(rows)),encoding='utf8')
    source=_source('s',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='s',platform='guest',thread_id=100,kind='fence-gap',
        application_name='com.demo.app',start_ms=1048,end_ms=1051,refresh_hz=60)
    result=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return result,project_previews(result['window_calculations'][0])


@pytest.mark.parametrize('mode',['busy','blocked'])
def test_pre_frame_work_outside_input_window_enters_shared_root_engine(tmp_path,mode):
    analysis,window=run_window(tmp_path,mode);decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    pre=decision['pre_frame_scope']
    assert pre['complete'] and pre['promoted']
    assert pre['start_ns']==1_005_000_000
    assert pre['pre_frame_included_ns']==40_000_000
    assert pre['combined_duration_ns']==45_000_000
    main=next(x for x in window['details'] if x['thread_id']==100)
    assert (main['start_ns'],main['end_ns'])==(1_005_000_000,1_050_000_000)
    assert main['primary_conclusion'] and main['analysis_depth']!='window'
    report=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    target=report['frame']['items'][0]['target']
    assert target['pre_frame_scope']['promoted']
    assert target['duration_label']=='帧时长' and target['frame_duration_ms']==45
    assert 'pre_frame_analysis' not in target and 'pre_frame_results' not in target
    assert not analysis.get('window_pre_frame_analyses')


@pytest.mark.parametrize('mode,tail',[('idle',0),('mixed',5_000_000)])
def test_unattributed_sleep_does_not_extend_short_frame(tmp_path,mode,tail):
    _,window=run_window(tmp_path,mode);decision=window['frame_decision']
    pre=decision['pre_frame_scope']
    assert decision['kind']=='short_frames' and pre['complete'] and not pre['promoted']
    assert pre['pre_frame_included_ns']==tail
    assert pre['unattributed_sleep_ns']==40_000_000-tail


def test_missing_previous_frame_is_explicitly_incomplete_not_a_negative_result(tmp_path):
    analysis,window=run_window(tmp_path,'missing_previous');pre=window['frame_decision']['pre_frame_scope']
    assert not pre['complete'] and pre['status']=='incomplete'
    assert pre['reason']=='previous_frame_not_observed_within_bound'
    assert pre['promoted'] and pre['lookback_limit_ns']==1_000_000_000
    assert window['frame_decision']['kind']=='long_frame'
    main=next(x for x in window['details'] if x['thread_id']==100)
    assert main['start_ns']==pre['included_start_ns']<pre['frame']['start_ns']
    assert main['primary_conclusion']['mechanism']=='function_load'
    assert main['primary_conclusion']['function']=='BeforeFrameWork'
    assert not window.get('pre_frame_analysis') and not analysis.get('window_pre_frame_analyses')


def test_missing_scheduler_evidence_does_not_become_sleep_or_long_work(tmp_path):
    _,window=run_window(tmp_path,'gap');pre=window['frame_decision']['pre_frame_scope']
    assert not pre['complete'] and not pre['promoted']
    assert pre['unknown_ns']==40_000_000
    assert pre['unattributed_sleep_ns']==0
    assert 'scheduler_coverage_incomplete' in pre['coverage_gaps']


@pytest.mark.parametrize('mode',['fragmented','partial_busy','partial_gap_busy'])
def test_work_before_sleep_and_doframe_is_one_long_frame(tmp_path,mode):
    analysis,window=run_window(tmp_path,mode)
    decision=window['frame_decision'];pre=decision['pre_frame_scope']
    assert decision['kind']=='long_frame' and pre['promoted']
    assert pre['accounted_duration_ns']>=35_000_000
    assert pre['unattributed_sleep_ns']==(0 if mode=='partial_gap_busy' else 10_000_000)
    if mode=='partial_gap_busy':assert not pre['complete'] and pre['unknown_ns']==10_000_000
    main=next(x for x in window['details'] if x['thread_id']==100)
    assert main['start_ns']<=1_005_000_000 and main['end_ns']==1_050_000_000
    assert main['primary_conclusion']['function']=='BeforeFrameWork'
    assert main['analysis_depth']!='window'
    assert not analysis.get('window_pre_frame_analyses') and not window.get('pre_frame_analysis')
    report=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    target=report['frame']['items'][0]['target']
    assert target['analysis_results'] and 'BeforeFrameWork' in target['analysis_results'][0]['root_cause']
    assert 'pre_frame_analysis' not in target
    assert sum(x['affected_frames'] for x in report['overview']['core_issues'])==1


def test_small_running_before_unattributed_sleep_does_not_make_entire_gap_long(tmp_path):
    _,window=run_window(tmp_path,'early_tiny');pre=window['frame_decision']['pre_frame_scope']
    assert pre['combined_duration_ns']==45_000_000
    assert pre['accounted_duration_ns']==6_000_000
    assert not pre['promoted'] and window['frame_decision']['kind']=='short_frames'
