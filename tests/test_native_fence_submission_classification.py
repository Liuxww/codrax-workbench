"""Submission-domain regressions: actual ftrace -> execute -> receipt -> reduce.

Only the explicitly marked saved-projection test is synthetic report input; it
does not claim to validate native decisions. Native cases await a matching DLL.
"""
from copy import deepcopy
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.window_report import build_fence_window_payload
from test_native_fence_independent_producer_label import _asset as producer_asset, _row, _run, _payload
from test_native_window_drawing_observation import _asset as short_asset, _window


SHORT_TITLES={'应用未送显','前序帧未送显','应用未绘制','应用长时间未绘制'}


def _short(directory, submitted=(), *, unlinked=False):
    source=short_asset(directory,mode='none',count=3)
    path=directory/'short.ftrace'
    lines=path.read_text(encoding='utf8').splitlines(True)
    if unlinked:
        lines=[line.replace('1.046000000: sched_switch: prev_pid=101',
                            '1.048000000: sched_switch: prev_pid=101') for line in lines]
    times=[(1.010+.015*(identity-1)+.002,1.010+.015*(identity-1)+.003)
           for identity in submitted]
    if unlinked:times.append((1.046,1.047))
    for start,end in times:
        lines += ['RenderThread-101 (100) [001] .... %.9f: print: B|100|eglSwapBuffersWithDamageKHR\n'%start,
                  'RenderThread-101 (100) [001] .... %.9f: print: E\n'%end]
    lines.sort(key=lambda line:float(re.search(r' (\d+\.\d+):',line).group(1)))
    path.write_text(''.join(lines),encoding='utf8')
    return dict(source,sha256=hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.mark.parametrize('submitted,classification,title,earlier',[
    ((),'application_not_submitted','应用未送显',None),
    ((3,),'preceding_not_submitted','前序帧未送显',['1','2']),
    ((2,),'submitted','应用未送显',None),
    ((1,),'submitted','应用未送显',None),
    ((1,3),'preceding_not_submitted','前序帧未送显',['2']),
    ((1,2,3),'submitted','应用未送显',None),
],ids=['none-000','terminal-only-001','middle-only-010','first-only-100','middle-missing-101','all-submitted-111'])
def test_real_submission_sequence_uses_any_positive_and_terminal_frame_rule(tmp_path,submitted,classification,title,earlier):
    analysis,_=_run(tmp_path,[_short(tmp_path,submitted)],[_window(end=1050)])
    window=analysis['window_calculations'][0]
    assert window['frame_decision']['kind']=='short_frames'
    assert window['frame_decision']['submission_classification']==classification
    evidence=window['renderthread_submission']
    assert evidence['application_pid']==100 and evidence['thread_ids']==[101]
    assert [(row['frame_id'],row['submission_count']) for row in evidence['frame_submissions']]==[
        (str(identity),int(identity in submitted)) for identity in (1,2,3)]
    assert len(evidence['markers'])==len(submitted)
    assert window['conclusion']==title
    if classification=='submitted':
        assert not window['frame_decision'].get('frame_match_paths')
        primary=window['native_window_conclusion']
        assert primary['summary']=='应用未送显' and primary['status']=='supported'
        assert '未关联到本窗口 Fence' in primary['reason']
        assert primary['causal_claim'] is primary['presentation_claim'] is False
    assert evidence.get('presentation_claim',False) is False
    sequence=window['submission_sequence']
    if earlier is None:assert sequence is None
    else:
        assert sequence['frame_ids']==earlier
        assert sequence['last_submitted_frame_id']=='3'
    if not submitted:
        assert evidence['window_markers']==[]
        assert window['native_window_conclusion']['causal_claim'] is False


@pytest.mark.parametrize('submitted,expected',[((),'unknown'),((2,),'submitted')],
                         ids=['only-unlinked-window-swap','linked-positive-plus-unlinked-swap'])
def test_owned_unlinked_swap_blocks_absence_but_cannot_erase_linked_positive(tmp_path,monkeypatch,submitted,expected):
    analysis,manifest=_run(tmp_path,[_short(tmp_path,submitted,unlinked=True)],[_window(end=1050)])
    window=analysis['window_calculations'][0]
    assert window['frame_decision']['submission_classification']==expected
    evidence=window['renderthread_submission']
    assert evidence['frame_id_link_available'] is True
    assert len(evidence['window_markers'])==1+len(submitted)
    assert len(evidence['markers'])==len(submitted)
    assert [(row['frame_id'],row['submission_count']) for row in evidence['frame_submissions']]==[
        (str(identity),int(identity in submitted)) for identity in (1,2,3)]
    if submitted:assert window['conclusion']=='应用未送显'
    else:assert window['conclusion'] not in ('应用未送显','前序帧未送显')
    actual=[event for track in window['raw_trace_window']['tracks'] for event in track.get('events',[])
            if event.get('name')=='eglSwapBuffersWithDamageKHR']
    assert any(event['original_start_ns']==1046000000 and event['original_end_ns']==1047000000 for event in actual)
    target=_payload(analysis,manifest,monkeypatch)['frame']['items'][0]['target']
    if expected=='unknown':
        assert target['root_cause'] not in ('应用未送显','前序帧未送显')
        assert target['root_cause']==window['native_window_conclusion']['summary']
    else:
        assert target['root_cause']==window['conclusion']=='应用未送显'
        primary=window['native_window_conclusion']
        assert primary['status']=='supported' and primary['submission_classification']=='submitted'
        assert 'Buffer 提交' in primary['reason'] and '未关联到本窗口 Fence' in primary['reason']
        assert primary['causal_claim'] is primary['presentation_claim'] is False


def test_terminal_submission_keeps_preceding_label_and_original_draw_absence_facts(tmp_path):
    analysis,_=_run(tmp_path,[short_asset(tmp_path,mode='drawn-last')],[_window(end=1050)])
    window=analysis['window_calculations'][0]
    assert window['frame_decision']['submission_classification']=='preceding_not_submitted'
    assert window['submission_sequence']['frame_ids']==['1','2']
    assert window['draw_sequence']['frame_ids']==['1','2']
    assert window['draw_sequence']['first_drawn_frame_id']=='3'
    assert window['conclusion']=='前序帧未送显'


@pytest.mark.parametrize('supported',[False,True],ids=['unknown-selected-long','supported-selected-long'])
def test_long_frame_keeps_selected_primary_and_independent_producer_facts(tmp_path,monkeypatch,supported):
    source=producer_asset(tmp_path,supported=supported)
    analysis,manifest=_run(tmp_path,[source],[_row()])
    window=analysis['window_calculations'][0]
    assert window['frame_decision']['kind']=='long_frame'
    summary=window['frame_decision']['content_submission_summaries'][0]
    assert summary['thread_id']==102 and summary['thread_name']=='VideoOutput'
    assert summary['submitted_frame_count']==summary['fence_linked_frame_count']==1
    assert summary['presentation_claim'] is False
    assert window['conclusion'] not in SHORT_TITLES
    if supported:
        assert window['native_window_conclusion']['function']=='KnownCompile'
        assert window['native_window_conclusion']['status']=='supported'
    else:
        assert all(detail['primary_conclusion']['status']!='supported' for detail in window['details'])
        assert not window.get('native_window_conclusion') or window['native_window_conclusion'].get('status')!='supported'
    target=_payload(analysis,manifest,monkeypatch)['frame']['items'][0]['target']
    assert target['root_cause'] not in SHORT_TITLES
    if supported:assert target['root_cause']=='KnownCompile高负载'


@pytest.mark.parametrize('stale_classification',[
    'application_not_submitted','preceding_not_submitted','application_not_drawn'])
def test_saved_long_primary_ignores_stale_short_submission_fields_without_native(stale_classification,monkeypatch):
    """Pure saved-packet projection contract; no native fact/decision oracle."""
    def forbidden(*args,**kwargs):raise AssertionError('Pure saved report must not execute native analysis')
    monkeypatch.setattr(native_unit,'execute',forbidden);monkeypatch.setattr(native_unit,'reduce',forbidden)
    primary=dict(source='window_execution',mechanism='function_load',status='supported',
        function='KnownLongWork',impact_duration_ns=40000000,
        root_cause_display=dict(schema='native-root-cause-display/1',mechanism='function_load',
                               title='KnownLongWork高负载',raw_function_name_preserved=True))
    frame=dict(thread_id=100,frame_identity=42,name='Choreographer#doFrame 42',platform='aosp',
               start_ns=1000000000,end_ns=1050000000,duration_ns=50000000)
    saved=dict(status='analyzed',window=dict(row=2,source_id='saved-long',start_ms=1010,end_ms=1060,
        application_name='saved.app'),frame_count=1,conclusion='KnownLongWork高负载',
        native_window_conclusion=primary,details=[],findings=[],
        frame_decision=dict(kind='long_frame',representative=frame,candidate_frames=[frame],
                            submission_classification=stale_classification),
        candidate_submission_classification=stale_classification,
        submission_sequence=dict(frame_ids=['41'],last_submitted_frame_id='42'),
        draw_sequence=dict(frame_ids=['41'],first_drawn_frame_id='42'),
        renderthread_submission=dict(status='not_observed',markers=[],window_markers=[],frame_submissions=[]))
    result=dict(kind='fence-gap',trace_count=1,windows=[saved]);before=deepcopy(result)
    view=build_fence_window_payload(result)
    target=view['frame']['items'][0]['target']
    assert target['root_cause']==target['analysis_results'][0]['root_cause']=='KnownLongWork高负载'
    assert not any(row['root_cause'] in SHORT_TITLES for row in target['analysis_results'])
    assert all(case['title'] not in SHORT_TITLES for case in view['root_cause_evidence']['cases'])
    assert result==before


def test_saved_short_unknown_with_owned_unlinked_marker_cannot_fall_back_to_absence(monkeypatch):
    """Pure legacy-report closure; explicit saved native unknown stays unknown."""
    def forbidden(*args,**kwargs):raise AssertionError('Saved projection must not query native facts')
    monkeypatch.setattr(native_unit,'execute',forbidden);monkeypatch.setattr(native_unit,'reduce',forbidden)
    title='候选帧提交状态待确认'
    primary=dict(source='window_observation',mechanism='window_presentation',status='insufficient',
        summary=title,causal_claim=False,presentation_claim=False,
        root_cause_display=dict(schema='native-root-cause-display/1',mechanism='window_presentation',
                               title=title,raw_function_name_preserved=True))
    frames=[dict(thread_id=100,frame_identity=i,name='Choreographer#doFrame %d'%i,platform='aosp',
                 start_ns=1000000000+i*10000000,
                 end_ns=1005000000+i*10000000,duration_ns=5000000) for i in (1,2)]
    saved=dict(status='analyzed',window=dict(row=2,source_id='saved-short',start_ms=1010,end_ms=1060,
        application_name='saved.app'),frame_count=2,conclusion=title,native_window_conclusion=primary,
        details=[],findings=[],frame_decision=dict(kind='short_frames',candidate_frames=frames,
                                                  submission_classification='unknown'),
        candidate_submission_classification='unknown',
        renderthread_submission=dict(status='not_observed',frame_id_link_available=True,
            application_pid=100,thread_ids=[101],markers=[],
            window_markers=[dict(thread_id=101,start_ns=1046000000,end_ns=1047000000,
                                 name='eglSwapBuffersWithDamageKHR')],
            frame_submissions=[dict(frame_id=str(i),submission_count=0,status='no_buffer_submission_observed')
                               for i in (1,2)]))
    result=dict(kind='fence-gap',trace_count=1,windows=[saved]);before=deepcopy(result)
    view=build_fence_window_payload(result);target=view['frame']['items'][0]['target']
    assert target['root_cause']==title
    assert not any(row['root_cause'] in ('应用未送显','前序帧未送显') for row in target['analysis_results'])
    assert result==before
