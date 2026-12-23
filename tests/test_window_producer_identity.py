"""Real native producer selection across operations and window changes."""
import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history, run_raw
from test_native_cleanup_matching_sync import execute
from test_operation_frame_owner import producer


@pytest.mark.parametrize('platform', ['guest','aosp','harmony'])
def test_input_producer_beats_background_volume(tmp_path,platform):
    family='harmony' if platform=='harmony' else 'aosp'
    out=execute(tmp_path,producer('org.news.viewer',100,family,count=4)+
                producer('org.other.worker',200,family,input_event=False,count=6),None,
                selected_platform=platform,application_name='',frame_cards=True)
    row,=prepare(out,dict(run_id='matching-sync'))['analysis']['user_operation_replays']
    assert row['thread_id']==100
    assert row['application_identity']['name']=='org.news.viewer'


def test_guest_stale_mapping_cannot_replace_current_focus_and_resume(tmp_path,monkeypatch):
    original=native_unit.execute
    def supply(request,**kwargs):
        if 'manifest' in request:
            request['manifest']['sources'][0]['guest_process_names']={'100':'bad.com.example.app'}
        return original(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',supply)
    markers=('performResume:org.com.example.app.feature.Reader',
             'publishFocusEvent(inputChannel=ae03 org.com.example.app/org.com.example.app.feature.Reader, hasFocus=true)')
    out,m,_=run_raw(tmp_path,[('main','target',[(21,1.,.08,markers)])],operations=True,
                    frame_cards=True,overrides={'frame_platform':'guest'})
    row,=prepare(out,m)['analysis']['user_operation_replays']
    assert row['application_identity']['name']=='org.com.example.app'


@pytest.mark.parametrize('platform', ['guest','aosp'])
def test_child_surface_cannot_invalidate_window_owner(tmp_path,platform):
    names=['notifyContentCapture(START) for {org.com.example.app/org.shared.Page}',
           'DrawFrames setSurfaceName org.other.library/org.other.library.Panel']
    out,m,_=run_raw(tmp_path,[('main','target',[(21,1.,.08,names)])],operations=True,
                    frame_cards=True,overrides={'frame_platform':platform})
    row,=prepare(out,m)['analysis']['user_operation_replays']
    assert row['application_identity']['name']=='org.com.example.app'


@pytest.mark.parametrize('platform',['guest','aosp'])
def test_colliding_suffixes_are_local_to_the_operation(tmp_path,platform):
    calls=[(100,'notifyContentCapture(START) for {'+pkg+'/org.shared.Page}',t,t+.001)
           for pkg,t in [('org.com.example.app',.92),('net.com.example.app',1.4)]]
    out=execute(tmp_path,producer('com.example.app'),None,selected_platform=platform,application_name='',
                frame_cards=True,target_calls=calls,operation_windows=[(1,800000,1400000),(2,1400000,2000000)])
    rows=prepare(out,dict(run_id='matching-sync'))['analysis']['user_operation_replays']
    assert [r['application_identity']['name'] for r in sorted(rows,key=lambda r:r['start_ns'])]==[
        'org.com.example.app','net.com.example.app']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('case',['focus','different_window','declaration'])
def test_window_ownership_selects_primary_without_purging_other_frames(tmp_path,platform,case):
    from test_native_cleanup_matching_sync import match_for
    family='harmony' if platform=='harmony' else 'aosp'
    def frames():
        series=producer('org.service.viewer',100,family,input_event=False,count=4)
        series+=producer('org.extra.worker',200,family,input_event=False,count=6)
        if platform=='harmony':
            series+=producer('render_service',600,family,input_event=False,count=1,slow=False)
        return series
    if platform=='harmony':
        focus='H:RSUniDirtyOcclusionUtil::IsParticipateInOcclusion:[viewer0] isFocus:[1]'
        pid=200 if case=='different_window' else 100
        draw=f'H:RSSurfaceRenderNodeDrawable::OnDraw[viewer0](0, 0, 400, 900), id:{(pid<<32)+7}, alpha:[1.0]'
        calls=[(600,focus,.91,.92),(600,draw,.93,.94)]
    else:
        pkg='org.unrelated.viewer' if case=='different_window' else 'org.service.viewer'
        calls=[(200,f'publishFocusEvent(inputChannel=123a {pkg}/Main, hasFocus=true)',.91,.92)]
    declared='org.service.viewer' if case=='declaration' else ''
    if declared:calls=[]
    out=execute(tmp_path,frames(),frames(),selected_platform=platform,application_name=declared,
                frame_cards=True,target_calls=calls,baseline_calls=calls)
    analysis=prepare(out,dict(run_id='matching-sync'))['analysis']
    rows=analysis['user_operation_replays']
    primary=[r for r in rows if r.get('producer_basis')]
    assert {r['side'] for r in primary}=={'target','baseline'}
    assert {r['thread_id'] for r in primary}=={200 if case=='different_window' else 100}
    basis={'different_window':'volume','focus':'focus','declaration':'declared'}[case]
    assert {r['producer_basis'] for r in primary}=={basis}
    assert {r['thread_id'] for r in analysis['findings'] if r['side']=='target'} >= {100,200}
    for f in (101,201):
        _,_,ref=match_for(out,f)
        if ref:assert ref['thread_id']==f-1


def test_later_window_is_not_used_as_earlier_owner(tmp_path):
    pkg='org.com.example.app'
    out=execute(tmp_path,producer(pkg[-15:]),None,selected_platform='guest',
                application_name='',frame_cards=True,operation_windows=[(1,800000,1400000),(2,1400000,2000000)],
                target_calls=[(100,'notifyContentCapture(START) for {'+pkg+'/org.shared.Page}',1.4,1.401)])
    rows=prepare(out,dict(run_id='matching-sync'))['analysis']['user_operation_replays']
    before,after=sorted(rows,key=lambda r:r['start_ns'])
    assert before['application_identity']['basis']=='short_name'
    assert after['application_identity']['name']==pkg
