"""Time-first Fence frame discovery, via real ftrace and the production ABI.

These are intentionally changed frame-discovery expectations. Missing pipeline
proof must not erase an observed application frame or become presentation proof.
Collection is not native validation; execution requires a matching new DLL.
"""
import hashlib
import re
from copy import deepcopy

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_fence_window_boundaries import trace
from test_native_parallel_1_sources_scopes import _config, _execute, _source
from test_native_same_trace_window_rows import _assert_recovered_equal


STAMP = re.compile(r' (\d+\.\d+):')
THREAD = re.compile(r'-(\d+) \(\d+\) \[\d+\]')


def _make(directory, *, source_id='forward', fault='missing_composition',
          app=(1055000000, 1105000000), render=None, no_frame=False, harmony=False,
          second_long=False):
    directory.mkdir(parents=True, exist_ok=True)
    path = trace(directory/'forward.ftrace', harmony=harmony,
                 ipc=fault=='broken_next_cycle', decoy=fault=='broken_next_cycle',
                 rs_id=777 if fault=='broken_next_cycle' else 99)
    events = []
    for position, line in enumerate(path.read_text(encoding='utf8').splitlines(True)):
        tid = int(THREAD.search(line).group(1))
        if fault=='missing_composition' and tid==302: continue
        if fault=='missing_draw' and tid==101: continue
        if fault=='no_waits' and tid==303: continue
        if no_frame and tid==100 and ('print: B|100|' in line or 'print: E' in line):
            continue  # Remove the complete app root and all its nested calls.
        match = STAMP.search(line); stamp = round(float(match.group(1))*1e9)
        old_start,old_end = (1055000000,1105000000) if tid==100 else (1060000000,1090000000)
        span = app if tid==100 else render if tid==101 else None
        if span is not None and old_start-10000<=stamp<=old_end+10000:
            stamp = span[0] + (stamp-old_start)*(span[1]-span[0])//(old_end-old_start)
            line = line[:match.start(1)] + '%.9f'%(stamp/1e9) + line[match.end(1):]
        events.append((stamp,position,line))
    if second_long:
        second_name='H:OnVsyncEvent now:1072000000' if harmony else 'Choreographer#doFrame 43'
        extra = [(1071990000,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'),
                 (1072000000,'print: B|100|'+second_name),
                 (1073000000,'print: B|100|KnownLongWork'),
                 (1139000000,'print: E'),(1140000000,'print: E'),
                 (1140010000,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]
        events += [(stamp,len(events)+i,'com.example.app-100 (100) [100] .... %.9f: %s\n'%(stamp/1e9,body))
                   for i,(stamp,body) in enumerate(extra)]
    path.write_text(''.join(line for _,_,line in sorted(events)),encoding='utf8')
    return _source(source_id,path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _row(source_id='forward', number=2, **extra):
    return dict(dict(row=number,source_id=source_id,kind='fence-gap',start_ms=1060,end_ms=1160,
                     thread_id=100,application_name='com.example.app',platform='guest',refresh_hz=60),**extra)


def _window(tmp_path, source, row=None, *, sources=None):
    analysis = _execute(tmp_path,sources or [source],kind='fence-gap',rows=[row or _row(source['source_id'])])['analysis']
    return analysis,analysis['window_calculations'][0]


def _main_bounds(window):
    return {(d['start_ns'],d['end_ns']) for d in window['details'] if d['thread_id']==100}


def _assert_time_frame(window, bounds, *, boundary=True):
    decision=window['frame_decision']
    assert decision['frame_search_status']=='found'
    assert decision['matching_method']=='time_window' and decision['time_fallback_used'] is True
    assert decision['association_status']=='unresolved'
    assert {(f['start_ns'],f['end_ns']) for f in decision['candidate_frames'] if f['thread_id']==100}=={bounds}
    assert _main_bounds(window)=={bounds}  # Query the whole real frame, never the clipped user interval.
    assert decision.get('frame_match_paths',[])==[]
    assert decision.get('content_paths',[])==[]
    if boundary:
        assert (decision['fence_boundary']['start_ns'],decision['fence_boundary']['end_ns'])==(1050000000,1153000000)


def test_time_long_frame_is_not_dropped_when_another_short_frame_has_the_pipeline(tmp_path):
    source=_make(tmp_path,fault=None,app=(1055000000,1070000000),
                 render=(1060000000,1065000000),second_long=True)
    analysis,window=_window(tmp_path,source)
    decision=window['frame_decision']
    assert [(f['frame_identity'],f['start_ns'],f['end_ns']) for f in decision['candidate_frames']]==[
        (42,1055000000,1070000000),(43,1072000000,1140000000)]
    assert decision['kind']=='long_frame' and decision['representative']['frame_identity']==43
    assert (decision['representative']['start_ns'],decision['representative']['end_ns'])==(1072000000,1140000000)
    # Candidate discovery retains both frames. Existing long-frame admission
    # queries only the representative and its own proven pipeline, not every
    # short candidate; restoring discovery must not expand that query budget.
    assert _main_bounds(window)=={(1072000000,1140000000)}
    assert not any(d['thread_id'] in (101,302) for d in window['details'])
    paths=decision['frame_match_paths']
    assert len(paths)==1 and paths[0]['application_frame']['frame_identity']==42
    assert (paths[0]['render']['start_ns'],paths[0]['render']['end_ns'])==(1060000000,1065000000)
    assert paths[0]['composition']['start_ns']==1120000000
    assert all(path['application_frame']['frame_identity']!=43 for path in paths)
    assert all(path['presentation_claim'] is False for path in paths)
    assert (decision['fence_boundary']['start_ns'],decision['fence_boundary']['end_ns'])==(1050000000,1153000000)
    main=next(d for d in analysis['scope_findings'] if d['thread_id']==100 and d['start_ns']==1072000000)
    assert main['end_ns']==1140000000 and main['source_id']=='forward'
    assert main['scope_identity']['observation']['frame_identity']==43


@pytest.mark.parametrize('fault,bounds,kind',[
    ('missing_composition',(1055000000,1105000000),'long_frame'),
    ('missing_draw',(1055000000,1065000000),'short_frames'),
    ('broken_next_cycle',(1055000000,1105000000),'long_frame'),
    ('no_waits',(1055000000,1105000000),'long_frame'),
])
def test_incomplete_chain_does_not_erase_the_real_temporal_frame(tmp_path,fault,bounds,kind):
    source=_make(tmp_path,fault=fault,app=bounds)
    _,window=_window(tmp_path,source)
    _assert_time_frame(window,bounds,boundary=fault!='no_waits')
    assert window['frame_decision']['kind']==kind
    if fault=='missing_draw':
        assert not any(stage['role']=='render' for stage in window['frame_decision']['pipeline_stages'])


def test_prior_frame_within_original_three_periods_is_queried_in_full(tmp_path):
    source=_make(tmp_path,app=(1030000000,1040000000))
    _,window=_window(tmp_path,source)
    _assert_time_frame(window,(1030000000,1040000000))


@pytest.mark.parametrize('platform',['guest','harmony'])
@pytest.mark.parametrize('end_offset_ns',[0,1])
def test_frame_must_complete_no_later_than_requested_window_end(tmp_path,platform,end_offset_ns):
    bounds=(1055000000,1160000000+end_offset_ns)
    source=_make(tmp_path,app=bounds,harmony=platform=='harmony')
    source['platform']=platform
    _,window=_window(tmp_path,source,_row(platform=platform))
    decision=window['frame_decision']
    # The observed complete function is retained or excluded, never clipped
    # into an invented frame ending at the user's boundary.
    if end_offset_ns==0:
        _assert_time_frame(window,bounds)
        assert decision['kind']=='long_frame'
    else:
        assert decision['candidate_frames']==[] and decision['kind']=='no_frame'
        assert _main_bounds(window)==set()
        assert decision['frame_match_paths']==[]
    assert (decision['fence_boundary']['start_ns'],decision['fence_boundary']['end_ns'])==(1050000000,1153000000)


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_cross_window_long_frame_does_not_replace_completed_short_candidate(tmp_path,platform):
    source=_make(tmp_path,app=(1055000000,1065000000),second_long=True,
                 harmony=platform=='harmony')
    source['platform']=platform
    _,window=_window(tmp_path,source,_row(end_ms=1100,platform=platform))
    decision=window['frame_decision']
    assert [(frame['start_ns'],frame['end_ns']) for frame in decision['candidate_frames']]==[
        (1055000000,1065000000)]
    assert decision['kind']=='short_frames'
    assert _main_bounds(window)=={(1055000000,1065000000)}
    assert decision['frame_match_paths']==[]


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_same_trace_window_rows_filter_by_each_own_end_boundary(tmp_path,platform):
    source=_make(tmp_path,app=(1055000000,1065000000),second_long=True,
                 harmony=platform=='harmony')
    source['platform']=platform
    rows=[_row(number=2,end_ms=1100,platform=platform),
          _row(number=130,end_ms=1140,platform=platform)]
    before=deepcopy(rows)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=rows)['analysis']
    early,late=analysis['window_calculations']
    assert [window['window']['row'] for window in (early,late)]==[2,130]
    assert [(frame['start_ns'],frame['end_ns']) for frame in early['frame_decision']['candidate_frames']]==[
        (1055000000,1065000000)]
    assert early['frame_decision']['kind']=='short_frames'
    assert _main_bounds(early)=={(1055000000,1065000000)}
    assert [(frame['start_ns'],frame['end_ns']) for frame in late['frame_decision']['candidate_frames']]==[
        (1055000000,1065000000),(1072000000,1140000000)]
    assert late['frame_decision']['kind']=='long_frame'
    representative=late['frame_decision']['representative']
    assert (representative['start_ns'],representative['end_ns'])==(1072000000,1140000000)
    assert _main_bounds(late)=={(1072000000,1140000000)}
    assert rows==before


@pytest.mark.parametrize('end_offset_ns',[0,1])
def test_trace_typed_local_fence_scope_cannot_bypass_completed_frame_boundary(tmp_path,end_offset_ns):
    bounds=(1055000000,1160000000+end_offset_ns)
    source=_make(tmp_path,app=bounds)
    row=_row()
    manifest=dict(run_id='typed-local-fence',config=_config(),sources=[source],metrics=[],
        local_scopes=[row],comparison_context={})
    request=_request(manifest,'typed-local-fence','typed-local-fence-fp',
        native_unit.implementation_identity(),kind='trace')
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/'forward'))]
    before=deepcopy(request)
    outcome=native_unit.execute(request)
    assert request==before
    # A trace request can also admit ordinary frame scopes. Only the explicit
    # typed-Fence scope is constrained by this local row's end; do not confuse
    # ordinary full-Trace findings with a bypass of the Fence boundary.
    fence_main=[finding for finding in outcome['analysis']['findings']
        if finding['thread_id']==100 and
        finding.get('analysis_purpose','').startswith('fence_')]
    if end_offset_ns==0:
        assert fence_main  # The positive ABI case must exercise this admission route.
    assert {(finding['start_ns'],finding['end_ns']) for finding in fence_main}==(
        {bounds} if end_offset_ns==0 else set())


@pytest.mark.parametrize('negative',['truly_absent','end_equals_fallback_lower','guest_cannot_use_oh'])
def test_temporal_restoration_keeps_real_absence_and_half_open_platform_guards(tmp_path,negative):
    options=dict(no_frame=negative=='truly_absent',harmony=negative=='guest_cannot_use_oh')
    if negative=='end_equals_fallback_lower':options['app']=(980000000,1000000000)
    source=_make(tmp_path,**options)
    row=_row(refresh_hz=50) if negative=='end_equals_fallback_lower' else _row()
    _,window=_window(tmp_path,source,row)
    decision=window['frame_decision']
    assert decision['candidate_frames']==[] and decision['kind']=='no_frame'
    assert window['details']==[]
    assert decision['frame_match_paths']==[]
    assert (decision['fence_boundary']['start_ns'],decision['fence_boundary']['end_ns'])==(1050000000,1153000000)


def test_time_discovery_never_borrows_same_tid_from_another_source(tmp_path):
    selected=_make(tmp_path/'selected',source_id='selected')
    other=_make(tmp_path/'other',source_id='other',app=(1040000000,1090000000))
    analysis,window=_window(tmp_path,selected,sources=[other,selected])
    _assert_time_frame(window,(1055000000,1105000000))
    assert all(finding['source_id']=='selected' for finding in analysis['scope_findings'])
    assert all(detail['scope']['source_id']=='selected' for detail in window['details'])


def test_complete_pipeline_keeps_original_positive_association(tmp_path):
    source=_make(tmp_path,fault=None)
    _,window=_window(tmp_path,source)
    decision=window['frame_decision']
    assert decision['matching_method']=='fence_frame_pipeline' and decision['time_fallback_used'] is False
    assert decision['frame_match_paths'][0]['application_frame']['frame_identity']==42
    assert decision['frame_match_paths'][0]['matching_method']=='first_composition_after_draw_end'
    assert {stage['role'] for stage in decision['pipeline_stages']}=={'application','render','composition'}
    assert _main_bounds(window)=={(1055000000,1105000000)}


def test_same_trace_rows_cancel_then_recover_without_losing_original_frames(tmp_path):
    source=_make(tmp_path)
    rows=[_row(number=2),_row(number=130,start_ms=1061,end_ms=1159)]
    manifest=dict(run_id='forward-recovery',config=_config(),sources=[source],metrics=[],
                  local_scopes=[],window_rows=rows,comparison_context={})
    request=_request(manifest,'forward-recovery','forward-recovery-fp',native_unit.implementation_identity(),
                     kind='fence-gap',rows=rows)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/'forward'))]
    before=deepcopy(request)
    with pytest.raises(native_unit.NativeUnitCancelled):native_unit.execute(request,cancelled=lambda:True)
    first=native_unit.execute(request)
    assert request==before
    calculations=first['analysis']['window_calculations']
    assert [w['window']['row'] for w in calculations]==[2,130]
    for window in calculations:_assert_time_frame(window,(1055000000,1105000000))
    restored=native_unit.execute(dict(request,input_assets=first['continuation']['assets']))
    for initial,cached in zip(calculations,restored['analysis']['window_calculations']):
        for field in ('window','frame_decision','details','observations','native_window_conclusion'):
            _assert_recovered_equal(initial.get(field),cached.get(field),(initial['window']['row'],field))
