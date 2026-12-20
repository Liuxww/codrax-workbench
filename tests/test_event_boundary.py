"""Native paired-event fixtures. Ground truth is assigned before trace generation."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for


def event_case(tmp_path, platform, scene, *, cards=False):
    lane='harmony' if platform=='harmony' else 'aosp'
    lifecycle='H:JsUIAbility::OnForeground' if lane=='harmony' else 'ActivityResume'
    focus='H:JsUIAbility::OnForeground' if lane=='harmony' else 'MSG_WINDOW_FOCUS_CHANGED'
    base_delay={'cold':5.36,'missing':1.7,'identity':.3,'repeat':.6}.get(scene,.03)
    windows=[(1,1000000,14500000)]
    if scene=='repeat':
        windows={'target':windows,'baseline':[(1,1000000,6500000),(2,6500000,14500000)]}

    def sequence(target):
        tid=100 if target else 300
        origin=1. if target else 1.+base_delay
        app='com.example.shop' if target or scene!='foreign' else 'com.other.video'
        if scene=='identity' and not target:
            app='main'
        rows=[]
        calls=[]

        def draw(n,t,marker='DrawContent',slow=False):
            rows.append(frame(n,origin+t,.061 if slow else .005,(marker,),
                              tid=tid,platform=lane,name=app))

        def tap(t,move=False):
            for offset,kind in [(0,'DOWN'),(.03,'MOVE'),(.06,'UP')]:
                if kind=='MOVE' and not move:
                    continue
                if lane=='harmony':
                    code={'DOWN':0,'UP':1,'MOVE':2}[kind]
                    name=f'H:DispatchTouchEvent type={code} id=1'
                else:
                    name='ACTION_'+kind
                calls.append((tid,name,origin+t+offset,origin+t+offset+.0001))

        if scene in ('boundary','reverse'):
            # Equal event times, but a later transition to sparse drawing on one side.
            early=target==(scene=='boundary')
            for i in range(20):
                draw(1000+i,.04*i)
            calls.append((tid,focus,origin+.61,origin+.611))
            if not early:
                for i in range(10):
                    draw(1100+i,.83+.042*i)
            draw(41 if target else 91,1.29,'ProductDetail',target)
            if not early:
                for i in range(6):
                    draw(1200+i,1.4+i*.055)
            draw(42 if target else 92,2.55 if early else 2.85,'PricePanel',target)
            draw(43 if target else 93,2.63 if early else 2.93,'Flush')
        elif scene in ('tail','counterpart','late_extra','no_anchor','truncated'):
            for i in range(18):
                draw(1000+i,i*.03)
            tap(.12)
            if scene!='no_anchor':
                calls.append((tid,focus,origin+.62,origin+.621))
            else:
                calls.clear()
            draw(40 if target else 90,.635,'Ready',target)
            draw(1100,.725)
            if not target:
                draw(1099,.90,'Background')
            if target or scene in ('counterpart','late_extra'):
                draw(41 if target else 91,1.40 if target else 1.52,'PricePanel',target)
                draw(1110,1.49 if target else 1.61)
                if target or scene=='counterpart':
                    draw(42 if target else 92,2.84 if target else 3.13,'Refresh',target)
                    draw(1111,2.94 if target else 3.23)
        elif scene.startswith('cascade_'):
            # List -> detail -> asynchronous image -> refresh. Mixed sampling,
            # a gesture absent on one side and an unrelated foreground thread.
            if (scene == 'cascade_reverse') == target:
                origin += 5.15
            calls.append((tid,lifecycle,origin+.01,origin+.011))
            tap(.21)
            if target:
                tap(.76,True)
            tap(1.35)
            for i in range(35):
                draw(1000+i,.03+i*.045,'List')
            for i in range(5 if target else 12):
                draw(1500+i,1.62+i*(.06 if target else .025),'Progress')
            calls.append((tid,focus,origin+2.,origin+2.001))
            draw(41 if target else 91,1.93,'ClosingList',target)
            draw(42 if target else 92,2.03,'ProductDetail',target)
            draw(1550,2.14)
            if target or scene != 'cascade_tail':
                draw(43 if target else 93,3.10 if target else 3.22,'ImageReady',target)
                draw(1551,3.33)
            if target or scene in ('cascade_shared','cascade_reverse','cascade_shifted','cascade_cut'):
                draw(44 if target else 94,4.62 if target else (5.23 if scene=='cascade_shifted' else 4.77),'Refresh',target)
                draw(1552,5.40)
            if not target:
                for i,t in enumerate([1.93,2.03,3.10,4.62]):
                    rows.append(frame(3000+i,origin+t,.065,('Refresh',),tid=400,
                                      name='com.news.other',platform=lane))
        elif scene=='competition':
            tap(.10)
            draw(1000,.03)
            for i in range(3 if target else 2):
                draw((41 if target else 91)+i,.19+.1*i,'ItemContent',target)
        else:
            if scene=='repeat' and not target:
                for i in range(30):
                    draw(1500+i,.05*i,'AnotherPage',i==10)
                origin=7.
            calls.append((tid,lifecycle,origin+.01,origin+.011))
            tap(.33)
            if target or scene!='missing':
                tap(.88,True)
            tap(1.43)
            calls.append((tid,focus,origin+2.01,origin+2.011))
            for i in range(35):
                draw(1000+i,.04+i*.05,'TileList')
            draw(41 if target else 91,1.92,'ClosingList',target)
            draw(42 if target else 92,2.04,'OpeningPage',target)
            for i in range(25):
                draw(1200+i,2.15+i*.045,'ImageGrid')
            if scene in ('identity','noise','foreign') and not target:
                for i in range(18):
                    rows.append(frame(3000+i,origin+.04+i*.11,.067 if i==17 else .006,
                                      ('ClosingList',),tid=400,name='com.news.other',platform=lane))
        return rows,calls

    if scene=='truncated':
        windows={'target':windows,'baseline':[(1,1000000,2100000)]}
    if scene=='cascade_cut':
        windows={'target':windows,'baseline':[(1,1000000,10000000)]}
    target,tc=sequence(True)
    baseline,bc=sequence(False)
    return execute(tmp_path,target,baseline,target_calls=tc,baseline_calls=bc,
                   selected_platform=platform,application_name='com.example.shop',
                   operation_windows=windows,frame_cards=cards)


@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
@pytest.mark.parametrize('scene',['boundary','reverse'])
def test_event_time_allows_adjacent_phase_across_density_boundary(tmp_path,platform,scene):
    result=event_case(tmp_path,platform,scene)
    doc,_,ref=match_for(result,41)
    span=doc['drawing_stages'][0]
    assert span['target'][0][1]!=span['baseline'][0][1]
    assert ref['frame_identity']==91
    assert match_for(result,42)[2]['frame_identity']==92


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('scene', ['no_event', 'with_event', 'weak_jank'])
def test_distinctive_frame_survives_offset_density_cuts(tmp_path, platform, reverse, scene):
    lane = 'harmony' if platform == 'harmony' else 'aosp'
    detail = ('ProductDetail', 'HeroImage', 'PaymentPanel')

    def sequence(target):
        early = target != reverse
        decoy = not target and scene == 'weak_jank'
        rows = [frame(1000+i, 1.04+i*.04, .005, ('DrawContent',), platform=lane)
                for i in range(20 if early else 30)]
        # A longer background burst moves the density cut across the callback.
        # In the decoy case only the next normal frame draws the detail page.
        work = ('ProductDetail', 'AccountBadge', 'NetworkStatus', 'Dialog') if decoy else detail
        rows.append(frame(41 if target else 91, 2.29, .061 if target or decoy else .005,
                          work, platform=lane))
        if not early:
            rows.extend(frame(1200+i, 2.4+i*.055, .005, ('DrawContent',), platform=lane)
                        for i in range(6))
        rows.append(frame(42 if target else 92, 3.55 if early else 3.85, .005,
                          detail if decoy else ('Footer',), platform=lane))
        rows.append(frame(43 if target else 93, 3.63 if early else 3.93, .005, ('Flush',), platform=lane))
        return rows

    event = 'H:JsUIAbility::OnForeground' if lane == 'harmony' else 'ActivityResume'
    calls = [(100, event, 1.11, 1.111)] if scene == 'with_event' else []
    result = execute(tmp_path, sequence(True), sequence(False), target_calls=calls, baseline_calls=calls,
                     operation_windows=[(1, 1000000, 5000000)], selected_platform=platform,
                     application_name='com.example.app')
    doc, row, ref = match_for(result, 41)
    span = doc['drawing_stages'][0]
    cuts = sorted(span[side][0][1] for side in ('target', 'baseline'))
    assert cuts[0] < 1290000 < cuts[1]
    assert ref['frame_identity'] == (92 if scene == 'weak_jank' else 91)
    assert row['correspondence_use'] == 'reference_only'


@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
@pytest.mark.parametrize('scene',['tail','counterpart','no_anchor','truncated','late_extra'])
def test_restart_after_aligned_event_requires_observed_coverage(tmp_path,platform,scene):
    result=event_case(tmp_path,platform,scene)
    assert match_for(result,40)[2] is not None
    for n in [41,42]:
        _,row,ref=match_for(result,n)
        if scene=='tail' or (scene=='late_extra' and n==42):
            assert ref is None
            assert row['operation_behavior']['signal']=='event_tail'
        elif scene in ('counterpart','late_extra'):
            assert ref['frame_identity']==n+50
        else:
            assert (row.get('operation_behavior') or {}).get('signal')!='event_tail'



@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
@pytest.mark.parametrize('scene',[
    'cascade_shared','cascade_reverse','cascade_tail',
    'cascade_extra','cascade_cut','cascade_shifted',
])
def test_page_transition_with_background_app_and_async_refresh(tmp_path,platform,scene):
    result=event_case(tmp_path,platform,scene)
    for n in (41,42,43,44):
        _,row,ref=match_for(result,n)
        if (n>=43 and scene=='cascade_tail') or (n==44 and scene=='cascade_extra'):
            assert ref is None
        elif n==44 and scene=='cascade_cut':
            assert row.get('correspondence_use')!='matched'
            assert (row.get('operation_behavior') or {}).get('signal')!='event_tail'
        else:
            assert ref['frame_identity']==n+50
            assert ref['thread_id']==300
            if n<=42:
                assert row['correspondence_use']=='matched'


@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
@pytest.mark.parametrize('scene',['cold','missing','identity','noise','repeat','foreign','competition'])
def test_event_alignment_preserves_owner_and_unique_assignment(tmp_path,platform,scene):
    result=event_case(tmp_path,platform,scene)
    for n in (41,42):
        _,_,ref=match_for(result,n)
        if scene=='foreign' or (scene=='identity' and platform!='harmony'):
            assert ref is None
        else:
            assert ref['frame_identity']==n+50
            assert ref['thread_id']==300
    if scene=='competition':
        assert match_for(result,43)[2] is None


@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
@pytest.mark.parametrize('reverse',[False,True])
@pytest.mark.parametrize('paired',[True,False])
def test_joint_boundary_uses_shared_response_gap_before_long_pause(tmp_path,platform,reverse,paired):
    lane='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if lane=='harmony' else 'MSG_WINDOW_FOCUS_CHANGED'

    def sequence(target):
        early=target!=reverse
        shift=0 if early else .03
        end=.96 if early else 1.04
        resume=1.30 if early else 1.29
        draws=[.08*i for i in range(13 if early else 14)]
        rows=[frame(1000+i,1+t,.004,platform=lane) for i,t in enumerate(draws)]
        rows.append(frame(41 if target else 91,1+resume,.07 if target else .006,
                          ('Detail',),platform=lane))
        rows.extend(frame(2000+i,1+t,.004,platform=lane)
                    for i,t in enumerate([1.41,1.53,2.74,2.78]))
        calls=[(100,event,1.62+shift,1.621+shift)] if target or paired else []
        return rows,calls,round((end+resume)*500000)

    left,tc,ta=sequence(True)
    right,bc,ba=sequence(False)
    result=execute(tmp_path,left,right,target_calls=tc,baseline_calls=bc,
                   selected_platform=platform,operation_windows=[(1,1000000,4200000)])
    doc,_,ref=match_for(result,41)
    span,=doc['drawing_stages']
    if paired:
        assert [piece[1] for piece in span['target'][:-1]]==[ta]
        assert [piece[1] for piece in span['baseline'][:-1]]==[ba]
        assert span['target'][1][3]==span['baseline'][1][3]>0
        assert ref['frame_identity']==91
    else:
        assert all(piece[1]!=ta for piece in span['target'])
        assert all(piece[1]!=ba for piece in span['baseline'])


@pytest.mark.parametrize('windowed',[True,False])
@pytest.mark.parametrize('duration',[.5,.8])
def test_animation_progress_before_jank_priority(tmp_path,windowed,duration):
    def events(start,length):
        return [(100,f'H:Animation {edge} and current sceneId=APP_LIST_FLING',t,t+.001)
                for edge,t in [('start',start),('end',start+length)]]

    def draw(n,t,slow=False):
        return frame(n,t,.060 if slow else .006,('List',),platform='harmony')

    result=execute(tmp_path,[draw(40,.91),draw(41,1.35,True),draw(42,1.65)],
                   [draw(90,.91),draw(91,1.05+duration*.13,True),
                    draw(92,1.05+duration*.5),draw(93,2.)],
                   target_calls=events(1.1,.5),baseline_calls=events(1.05,duration),
                   selected_platform='harmony',windowed=windowed,frame_cards=True)
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==92
    assert all(c['frame_id']!=91 for c in row['preanalysis_candidates'])


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('target_time',[1.90,2.80])
def test_single_event_rejects_distant_same_side_frame(tmp_path,platform,target_time):
    lane='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if lane=='harmony' else 'MSG_WINDOW_FOCUS_CHANGED'
    calls=[(100,event,1.2,1.201)]
    def sequence(target):
        return [frame(10,.99,.004,platform=lane),
                frame(41 if target else 91,target_time if target else 1.25,.06,('Detail',),platform=lane)]
    result=execute(tmp_path,sequence(True),sequence(False),target_calls=calls,baseline_calls=calls,
                   selected_platform=platform)
    _,row,ref=match_for(result,41)
    assert ref is None
    assert row['sub_reason']=='event_position_mismatch'


def test_animation_end_keeps_last_callback_within_jitter(tmp_path):
    def draw(n,t,slow=False):
        return frame(n,t,.060 if slow else .006,('Detail',),platform='harmony')
    calls=[(100,'H:Animation start and current sceneId=APP_LIST_FLING',1.,1.001),
           (100,'H:Animation end and current sceneId=APP_LIST_FLING',1.5,1.501)]
    result=execute(tmp_path,[draw(40,.91),draw(41,1.42,True),draw(42,1.7)],
                   [draw(90,.91),draw(91,1.415),draw(92,1.475,True),draw(93,1.7)],
                   target_calls=calls,baseline_calls=calls,selected_platform='harmony')
    _,row,ref=match_for(result,41)
    assert 92 in {c['frame_id'] for c in row['preanalysis_candidates']}
    assert ref['frame_identity']==92
