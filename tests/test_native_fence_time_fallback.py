"""Explicit user policy: proven frame associations first, temporal fallback second."""
import hashlib
import re
from copy import deepcopy
import pytest
from test_native_parallel_1_sources_scopes import _execute,_source
from test_native_frame_report_parity import joint_trace
from test_native_content_paths import guest_fence_trace
from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload


def run(tmp_path,path,start=1180,end=1251,**extra):
    source=_source('s',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='s',kind='fence-gap',start_ms=start,end_ms=end,
             application_name='com.example.app',platform='guest',refresh_hz=30,**extra)
    return _execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']


def test_absent_fence_markers_use_original_time_matching_and_existing_report(tmp_path):
    path=joint_trace(tmp_path/'no-fence.ftrace')
    analysis=run(tmp_path,path,start=1095,end=1105)
    window=project_previews(analysis['window_calculations'][0]);decision=window['frame_decision']
    assert decision['frame_search_status']=='found'
    assert decision['frame_search_source']=='fixed_lookback'
    assert decision['matching_method']=='time_window' and decision['time_fallback_used'] is True
    assert decision['association_status']=='unresolved'
    assert decision['candidate_frames'][0]['frame_identity']==42
    assert decision['candidate_frames'][0]['start_ns']==1000000000
    assert not decision.get('content_paths')
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    assert len(payload['frame']['items'])==1
    assert any(c.get('status')=='supported' and c['root_cause'] not in ('原因未明确','原因待确认')
               for c in payload['frame']['items'][0]['target']['analysis_results'])
    assert payload['frame']['items'][0]['target']['root_cause']=='shader_compile高负载'
    assert any(c['root_cause']=='shader_compile高负载' and '67.00 ms' in c['evidence']
               for c in payload['frame']['items'][0]['target']['analysis_results'])
    assert any('时间匹配不证明' in c.get('evidence','')
               for c in payload['frame']['items'][0]['target']['analysis_results'])


@pytest.mark.parametrize('field',['thread_id','tid','main_thread_id'])
def test_explicit_application_thread_uses_prior_frame_without_wakeup_link(tmp_path,field):
    path=joint_trace(tmp_path/'no-wakeup.ftrace')
    path.write_text(''.join(line for line in path.read_text('utf8').splitlines(True)
        if 'sched_wakeup:' not in line),encoding='utf8')
    analysis=run(tmp_path,path,start=1105,end=1120,**{field:100})
    window=project_previews(analysis['window_calculations'][0])
    decision=window['frame_decision']
    assert decision['frame_search_status']=='found'
    assert decision['matching_method']=='time_window' and decision['time_fallback_used'] is True
    assert decision['association_status']=='unresolved'
    assert {frame['thread_id'] for frame in decision['candidate_frames']}=={100}
    assert decision['analysis_frame_range']['start_ns']==1000000000
    assert decision['analysis_frame_range']['end_ns']==1100000000
    detail=next(d for d in window['details'] if d['thread_id']==100)
    assert (detail['start_ns'],detail['end_ns'])==(1000000000,1100000000)
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    causes=payload['frame']['items'][0]['target']['analysis_results']
    assert any(c.get('status')=='supported' and c['root_cause'] not in ('原因未明确','原因待确认') for c in causes)
    assert any('时间匹配不证明' in c.get('evidence','') for c in causes)


def test_explicit_application_thread_never_borrows_another_threads_prior_frame(tmp_path):
    path=joint_trace(tmp_path/'other-thread.ftrace')
    decision=run(tmp_path,path,start=1105,end=1120,thread_id=999)['window_calculations'][0]['frame_decision']
    assert decision['time_fallback_used'] is True
    assert decision['frame_search_status']=='not_found'
    assert decision['candidate_frames']==[]


def test_temporally_located_short_frames_keep_saved_native_frame_evidence(tmp_path,monkeypatch):
    from perfsage import native_unit
    path=joint_trace(tmp_path/'two-short-frames.ftrace')
    original=path.read_text('utf8').splitlines(True);events=[]
    for index,offset in enumerate((0,.04)):
        for line in original:
            if 'sched_wakeup:' in line:continue
            stamp=float(re.search(r'(\d+\.\d+):',line)[1])
            stamp=1+(stamp-1)*.3+offset
            line=re.sub(r'\d+\.\d+:','%.9f:'%stamp,line,count=1)
            line=line.replace('Frame 42','Frame '+str(42+index))
            events.append((stamp,line))
    path.write_text(''.join(line for _,line in sorted(events))+
        'com.example.app-100 (100) [000] .... 1.150000000: print: C|100|tail|1\n',encoding='utf8')
    source=_source('s',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='s',kind='fence-gap',start_ms=1075,end_ms=1110,
        application_name='com.example.app',platform='guest',refresh_hz=60)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    window=project_previews(analysis['window_calculations'][0])
    assert window['frame_decision']['kind']=='short_frames'
    assert [f['frame_identity'] for f in window['frame_decision']['candidate_frames']]==[42,43]
    before=deepcopy(window)
    def forbidden(*args,**kwargs):raise AssertionError('saved report must not reinvestigate')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    target=payload['frame']['items'][0]['target']
    assert 'application_frame_evidence' not in target
    causes=target['analysis_results']
    assert not any(c.get('root_cause')=='shader_compile高负载' for c in causes)
    assert all(not detail.get('hypotheses') and not detail.get('validation_hypotheses')
               for detail in window['details'])
    # Both complete candidates precede the requested raw display range. Keep
    # their saved main-thread calls without deep-investigating RenderThread
    # just to manufacture an out-of-window high-load explanation.
    for detail in window['details']:
        view=(detail.get('trace_evidence') or {}).get('target') or detail.get('frame_trace_window') or {}
        names={event.get('name') for track in view.get('tracks',[]) for event in track.get('events',[])}
        assert {'measureWork','postAndWait'}<=names
        assert any(name.startswith('Choreographer#doFrame ') for name in names if name)
    raw=payload['frame']['items'][0]['trace_evidence']['target']
    assert (raw['start_ns'],raw['end_ns'])==(1075000000,1110000000)
    assert raw['preview_selection']['fixed_thread_ids']==[100,101]
    from perfsage.analysis.impact import measured_impact_order
    assert causes==measured_impact_order(causes)
    assert [c['rank'] for c in causes]==list(range(1,len(causes)+1))
    assert payload['frame']['overview']['target_frame_count']==1
    assert window==before



def test_saved_long_frame_explanations_keep_stable_mixed_unit_order(tmp_path,monkeypatch):
    """Saved-packet sorting only; short windows must never supply these roots."""
    from perfsage import native_unit
    analysis=run(tmp_path,joint_trace(tmp_path/'saved-long-order.ftrace'),start=1095,end=1105)
    saved=project_previews(analysis['window_calculations'][0])
    assert saved['frame_decision']['kind']=='long_frame'
    def forbidden(*args,**kwargs):raise AssertionError('saved report must not reinvestigate')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    known=[('先到同量','json_parse',dict(impact_duration_ns=20000000)),
           ('较小影响','data_sort',dict(impact_duration_ms=7))]
    later=[('后到同量','crypto',dict(impact_duration_ms=20)),
           ('未知影响','compression',{})]
    selected=next(detail for detail in saved['details'] if detail['thread_id']==100)
    selected['native_frame_explanations']=[dict(root_cause=name,root_cause_id=identity,
        status='supported',evidence='saved native evidence',**impact)
        for name,identity,impact in known+later]
    saved_before=deepcopy(saved)
    unified=build_fence_window_payload(dict(analysis,windows=[saved],trace_count=1))
    rows=unified['frame']['items'][0]['target']['analysis_results']
    titles={name for name,_,_ in known+later}
    assert [c['root_cause'] for c in rows if c['root_cause'] in titles]==[
        '先到同量','后到同量','较小影响','未知影响']
    assert 'application_frame_evidence' not in unified['frame']['items'][0]['target']
    assert saved==saved_before


def test_window_report_keeps_saved_secondary_causes_and_ms_only_rejected_evidence(tmp_path,monkeypatch):
    from perfsage import native_unit
    path=joint_trace(tmp_path/'saved.ftrace')
    analysis=run(tmp_path,path,start=1095,end=1105)
    window=project_previews(analysis['window_calculations'][0])
    detail=next(d for d in window['details'] if d['thread_id']==100)
    primary=dict(mechanism='unknown',status='insufficient',reason='primary not confirmed')
    detail['primary_conclusion']=primary
    detail['hypotheses']=[primary,dict(mechanism='json_parse',status='supported',
        supplementary=True,impact_duration_ns=20000000,evidence={})]
    detail['native_frame_explanations']=[dict(root_cause='已保存的具体工作',root_cause_id='measure',
        status='supported',impact_duration_ns=20000000,evidence='native saved detail')]
    detail['native_frame_explanation_evidence']=[dict(root_cause_id='bufferqueue_wait',
        blocking_status='blocker_unresolved',impact_admission='below_threshold',
        impact_duration_ms=1,impact_threshold_ns=10000000,evidence='native rejected wait')]
    window.pop('native_window_conclusion',None)
    before=deepcopy(window)
    def forbidden(*a,**k):raise AssertionError('report must not reanalyse')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    causes=payload['frame']['items'][0]['target']['analysis_results']
    assert any(c['root_cause']=='已保存的具体工作' for c in causes)
    assert any(c.get('root_cause_id')=='json_parse' for c in causes)
    assert any('时间匹配不证明' in c.get('evidence','') for c in causes)
    assert any('native rejected wait' in c.get('evidence','') and '1.00 ms' in c['evidence'] for c in causes)
    assert window==before


def test_incomplete_buffer_identity_falls_back_without_fabricating_association(tmp_path):
    path=guest_fence_trace(tmp_path/'broken.ftrace')
    text=path.read_text(encoding='utf8').replace('AcquireBuffer name: first queueId: 123',
        'AcquireBuffer name: first queueId: 999').replace('AcquireBuffer name: second queueId: 124',
        'AcquireBuffer name: second queueId: 998')
    path.write_text(text,encoding='utf8')
    decision=run(tmp_path,path)['window_calculations'][0]['frame_decision']
    assert decision['time_fallback_used'] is True and decision['frame_search_status']=='found'
    assert not decision.get('content_paths') and decision['association_status']=='unresolved'
    assert decision['content_link_diagnostics']['presentation_claim'] is False


def test_proven_application_association_excludes_unrelated_time_only_frames(tmp_path):
    path=guest_fence_trace(tmp_path/'linked.ftrace')
    lines=path.read_text(encoding='utf8').splitlines(keepends=True)+[
        'other.app-400 (400) [003] .... 1.110000000: print: B|400|Choreographer#doFrame 77\n',
        'other.app-400 (400) [003] .... 1.160000000: print: E\n']
    path.write_text(''.join(sorted(lines,key=lambda line:float(re.search(r'(\d+\.\d+):',line)[1]))),encoding='utf8')
    analysis=run(tmp_path,path);decision=analysis['window_calculations'][0]['frame_decision']
    assert decision['matching_method']=='buffer_association'
    assert decision['frame_search_source']=='buffer_producer_reverse' and decision['time_fallback_used'] is False
    assert {f['thread_id'] for f in decision['candidate_frames']}=={100}
    assert 400 not in {f['thread_id'] for f in analysis['scope_findings']}
    assert decision['kind']=='long_frame'
    assert not any(f['thread_id']==102 for f in analysis['scope_findings'])
    assert any(p.get('producer_tid')==102 for p in decision['content_paths'])


@pytest.mark.parametrize('start,found',[(1159.999,True),(1160,False)])
def test_original_three_period_lookback_is_half_open(tmp_path,start,found):
    path=joint_trace(tmp_path/'bounds.ftrace')
    path.write_text(path.read_text(encoding='utf8')+
        'com.example.app-100 (100) [000] .... 1.200000000: print: C|100|end|1\n',encoding='utf8')
    source=_source('s',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='s',kind='fence-gap',start_ms=start,end_ms=1170,
             application_name='com.example.app',platform='guest',refresh_hz=50)
    decision=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']['window_calculations'][0]['frame_decision']
    assert decision['time_fallback_used'] is True
    assert (decision['frame_search_status']=='found') is found
    if not found:assert decision['kind']=='no_frame'
