"""A key event's one-second boundary must not abruptly reverse correspondence."""
import pytest
from perfsage import native_unit
from test_native_frame_matching_m02 import actual_m02_candidate,isolated_marker_history
from test_native_cleanup_matching_sync import execute,frame,match_for

@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_last_callback_before_paired_event_uses_drawing_clock(tmp_path,platform):
    family='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if family=='harmony' else 'MSG_WINDOW_FOCUS_CHANGED'
    def sequence(nav,target):
        rows=[frame(1000+i,nav-1.+i*.02,.005,platform=family) for i in range(44)]
        if not target:
            rows.append(frame(90,nav-.09,.006,platform=family))
        rows.append(frame(41 if target else 91,nav-(.09 if target else .025),
                          .06 if target else .005,platform=family))
        rows.extend(frame(2000+i,nav+.04+i*.02,.005,platform=family) for i in range(65))
        return rows
    result=execute(tmp_path,sequence(11.,True),sequence(2.,False),
                   target_calls=[(100,event,11.,11.001)],baseline_calls=[(100,event,2.,2.001)],
                   operation_windows=[(1,0,14000000)],selected_platform=platform,application_name='com.example.app')
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==91
    evidence=row['selection_evidence']
    assert evidence['same_ordinal_before']==1
    for side in ('target','baseline'):
        assert evidence[side+'_event_position']['reverse_frame_ordinal']==1
    progress=evidence['drawing_progress']
    assert abs(progress['target']-progress['baseline'])<.04


@pytest.mark.parametrize('platform',['aosp','guest'])
@pytest.mark.parametrize('shared_work',['none','partial','full'])
def test_navigation_adjacency_can_outweigh_distant_previous_resume(tmp_path,platform,shared_work):
    def sequence(nav,target):
        times=[1.+.02*i for i in range(100)]
        times+=([nav-1.98+.02*i for i in range(94)] if target else [3.+.02*i for i in range(145)])
        rows=[frame(1000+i,t,.005) for i,t in enumerate(times)]
        if not target:
            rows.append(frame(90,nav-.09,.006))
        markers=('BusinessPaint',)
        if shared_work=='partial':
            markers=('PaintCart','TargetOnly' if target else 'BaselineOnly')
        elif shared_work=='full':
            markers=('PaintCart','LayoutCart','BindCart')
        rows.append(frame(41 if target else 91,nav-(.09 if target else .025),.06 if target else .005,markers))
        rows.extend(frame(2000+i,nav+.04+.02*i,.005) for i in range(30))
        resume=nav-(1.8 if target else .22)
        return rows,[(100,'ActivityResume',resume,resume+.001),(100,'MSG_WINDOW_FOCUS_CHANGED',nav,nav+.001)]
    target,x=sequence(9.,True)
    baseline,y=sequence(6.,False)
    result=execute(tmp_path,target,baseline,target_calls=x,baseline_calls=y,selected_platform=platform,
                   operation_windows={'target':[(1,800000,16000000)],'baseline':[(1,0,16000000)]})
    matching=result['analysis']['comparison_contract']['frame_matching']
    lane,=matching['drawing_stages']
    assert (len(lane['target']),len(lane['baseline']))==(3,2)
    assert lane['missing'][0]['side']=='target'
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==91
    assert row['selection_evidence']['same_ordinal_before']==1
    assert row['correspondence_use']=='matched'
    if shared_work=='partial':
        assert 0 < row['similarity_components']['identity_score'] < .45



@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('offset_us',[100000,100001])
def test_adjacent_event_exception_needs_both_callbacks_within_100ms(tmp_path,platform,offset_us):
    lane='harmony' if platform=='harmony' else 'aosp'
    resume,focus=(('H:JsUIAbility::OnForeground','H:JsUIAbility::OnBackground') if lane=='harmony'
                  else ('ActivityResume','MSG_WINDOW_FOCUS_CHANGED'))
    result=execute(tmp_path,
        [frame(41,3.-offset_us/1e6,.06,platform=lane),frame(42,3.02,.005,platform=lane)],
        [frame(91,2.975,.005,platform=lane),frame(92,3.02,.005,platform=lane)],
        target_calls=[(100,resume,1.2,1.201),(100,focus,3.,3.001)],
        baseline_calls=[(100,resume,2.78,2.781),(100,focus,3.,3.001)],
        selected_platform=platform,application_name='com.example.app')
    _,row,ref=match_for(result,41)
    if offset_us==100000:
        assert ref['frame_identity']==91
        assert row['selection_evidence']['same_ordinal_before']==1
    else:
        assert ref is None and row['status']=='unmatched'


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_paired_event_prefers_second_callback_over_closer_third(tmp_path,platform):
    kind='harmony' if platform=='harmony' else 'aosp'
    calls=[(100,'H:JsUIAbility::OnForeground' if kind=='harmony' else 'ActivityResume',1.,1.001)]
    result=execute(tmp_path,
        [frame(40,1.01,.005,platform=kind),frame(41,1.07,.06,platform=kind)],
        [frame(89,1.01,.005,platform=kind),frame(90,1.04,.005,platform=kind),
         frame(91,1.07,.005,platform=kind)],
        target_calls=calls,baseline_calls=calls,selected_platform=platform,application_name='com.example.app')
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==90
    for side in ('target','baseline'):
        assert row['selection_evidence'][side+'_event_position']['frame_ordinal']==2


@pytest.mark.parametrize('count,offset,expected',[(12,.3,12),(13,.3,None),(3,.300001,None)])
def test_callback_ordinal_stops_at_either_limit(tmp_path,count,offset,expected):
    calls=[(100,'ActivityResume',1.,1.001)]
    prefix=[frame(i,1.+i*.01,.004) for i in range(1,count)]
    result=execute(tmp_path,prefix+[frame(41,1.+offset,.06)],prefix+[frame(91,1.+offset,.005)],
                   target_calls=calls,baseline_calls=calls)
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==91
    for side in ('target','baseline'):
        assert row['selection_evidence'][side+'_event_position'].get('frame_ordinal')==expected


@pytest.mark.parametrize('count,priority',[(1,'radar_normal'),(9,'jank')])
def test_click_ordinal_preserves_baseline_priority(tmp_path,count,priority):
    calls=[(100,'ACTION_DOWN',.99,.991),(100,'ACTION_UP',1.,1.001)]
    target=frame(41,1.04,.01,('BusinessPaint','jank_event_sync: jank_frames=9'))
    radar=frame(91,1.07,.01,('BusinessPaint',f'jank_event_sync: jank_frames={count}'))
    result=execute(tmp_path,[frame(40,1.01,.005),target],
                   [frame(89,1.01,.005),frame(90,1.04,.005),radar],
                   mode='jank_event_sync',target_calls=calls,baseline_calls=calls,selected_platform='aosp')
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==91
    assert row['baseline_priority']==priority
    assert row['selection_evidence']['target_event_position']['frame_ordinal']==2
    assert row['selection_evidence']['baseline_event_position']['frame_ordinal']==3


def test_callback_ordinal_restarts_after_next_click(tmp_path):
    calls=[(100,'ActivityResume',.95,.951),(100,'ACTION_DOWN',1.04,1.041),(100,'ACTION_UP',1.05,1.051)]
    prefix=[frame(10,1.,.004),frame(11,1.03,.004),frame(12,1.06,.004)]
    result=execute(tmp_path,prefix+[frame(41,1.09,.06)],prefix+[frame(91,1.09,.005)],
                   target_calls=calls,baseline_calls=calls)
    _,row,_=match_for(result,41)
    for side in ('target','baseline'):
        assert row['selection_evidence'][side+'_event_position']['frame_ordinal']==2


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('before',[False,True])
@pytest.mark.parametrize('reverse',[False,True])
def test_near_far_pair_is_rejected_even_when_only_candidate(tmp_path,platform,before,reverse):
    harmony=platform=='harmony'
    event='H:JsUIAbility::OnForeground' if harmony else 'ActivityResume'
    direction=-1 if before else 1
    target,baseline=(.85,.04) if reverse else (.04,.85)
    kind='harmony' if harmony else 'aosp'
    result=execute(tmp_path,
        [frame(41,2.2+direction*target,.06,platform=kind)],
        [frame(91,2.+direction*baseline,.06,platform=kind)],
        target_calls=[(100,event,2.2,2.201)],baseline_calls=[(100,event,2.,2.001)],
        selected_platform=platform,application_name='com.example.app')
    matching=result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts']['unmatched']==1
    assert not matching['baseline_references']


@pytest.mark.parametrize('reverse',[False,True])
def test_long_ordinary_cannot_displace_event_aligned_frame(tmp_path,reverse):
    target,far=(.344477,.111275) if reverse else (.111275,.344477)
    close=target+.007
    calls=[(100,'ActivityResume',1.,1.001)]
    result=execute(tmp_path,[frame(41,1.+target,.08)],
        [frame(90,1.+far,.005),frame(91,1.+close,.005)],
        target_calls=calls,baseline_calls=calls)
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==91
    assert row['baseline_priority']==('long_ordinary' if reverse else 'ordinary')


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('paint',[('PaintCart',),('BuildCart','BindCart','PaintCart')])
def test_distinctive_work_before_ordinal_or_event_time(tmp_path,platform,paint):
    lane='harmony' if platform=='harmony' else 'aosp'
    calls=[(100,'H:JsUIAbility::OnForeground' if lane=='harmony' else 'ActivityResume',1.1,1.101)]
    result=execute(tmp_path,
        [frame(40,1.11,.005,platform=lane),frame(41,1.16,.08,paint,platform=lane)],
        [frame(89,1.11,.005,platform=lane),frame(90,1.16,.08,('DifferentWork',),platform=lane),
         frame(91,1.35,.08,paint,platform=lane)],
        target_calls=calls,baseline_calls=calls,selected_platform=platform,application_name='com.example.app')
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==91
    assert row['similarity_components']['identity_score']>=.60


def test_weak_work_uses_nearby_callback_number(tmp_path):
    calls=[(100,'ActivityResume',1.,1.001)]
    result=execute(tmp_path,
        [frame(40,1.01,.005),frame(41,1.07,.06,('TargetWork',))],
        [frame(89,1.01,.005),frame(90,1.04,.005,('PeerA',)),frame(91,1.07,.005,('PeerB',))],
        target_calls=calls,baseline_calls=calls)
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==90
    assert row['selection_evidence']['baseline_event_position']['frame_ordinal']==2


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_strong_frame_keeps_capacity_against_later_event_neighbor(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    calls=[(100,'H:JsUIAbility::OnForeground' if lane=='harmony' else 'ActivityResume',1.3,1.301)]
    shared=('PaintCart','PaintPrice','LayoutCart')
    result=execute(tmp_path,
        [frame(40,1.15,.06,shared,platform=lane),
         frame(41,1.23,.06,('PaintBadge',),platform=lane),
         frame(42,1.4,.005,platform=lane)],
        [frame(90,1.23,.06,shared,platform=lane),frame(91,1.4,.005,platform=lane)],
        target_calls=calls,baseline_calls=calls,selected_platform=platform,application_name='com.example.app')
    _, owner, baseline = match_for(result,40)
    _, neighbor, shared_ref = match_for(result,41)
    assert baseline['frame_identity'] == shared_ref['frame_identity'] == 90
    assert owner['correspondence_use'] == 'matched'
    assert neighbor['correspondence_use'] == 'matched'
    assert neighbor['route_reason'] == 'confirmed_baseline_reused'
    assert neighbor['baseline_observation_id'] == owner['baseline_observation_id']
    assert neighbor['selection_evidence']['same_ordinal_before'] == 1


def test_preanalysis_keeps_anchor_before_current_operation(tmp_path):
    result = execute(tmp_path,
        [frame(40, 1.15, .06), frame(41, 1.42, .004)],
        [frame(90, 1.15, .004), frame(91, 1.42, .004)],
        target_calls=[(100, 'ActivityResume', 1.09, 1.091)],
        baseline_calls=[(100, 'ActivityResume', 1.09, 1.091)],
        operation_windows=[(1, 850000, 1100000), (2, 1100000, 1500000)],
        application_name='com.example.app')
    _, row, reference = match_for(result, 40)
    assert reference['scope']['operation_index'] == 2
    assert row['selection_tier'] == 'key_event_first_frame'


@pytest.mark.parametrize('stamp',[1.999,2.001])
def test_one_second_boundary_does_not_displace_closer_candidate(tmp_path,stamp):
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),
         frame(41,stamp,.08,('TargetOnly',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,1.75,.01,('EarlyOnly',)),frame(902,2.001,.01,('AlignedOnly',))])
    matching,row,reference=match_for(result,41)
    assert matching['counts']['unmatched']==0
    assert reference['frame_identity']==902
    assert 0<row['similarity_components']['key_event_priority_weight']<1


def test_one_second_boundary_before_next_event_is_also_smooth(tmp_path):
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),
         frame(41,2.001,.08,('TargetOnly',)),frame(42,3.,.001,('ActivityPause',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,1.999,.01,('AlignedOnly',)),frame(902,2.25,.01,('LateOnly',)),
         frame(903,3.,.001,('ActivityPause',))])
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert 0<row['similarity_components']['key_event_priority_weight']<1


def test_quarter_second_offset_boundary_for_position_only_matching(tmp_path):
    for index,stamp in enumerate((1.649999,1.650001)):
        result=execute(tmp_path/str(index),
            [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),frame(41,1.4,.08)],
            [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),frame(901,stamp,.01)])
        _,row,reference=match_for(result,41)
        if index:
            assert reference is None and row['status']=='unmatched'
            assert row['sub_reason']=='event_position_mismatch'
            continue
        assert reference['frame_identity']==901
        for field in ('key_event_priority_weight','key_event_time_similarity'):
            assert 0<row['similarity_components'][field]<1


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('click,after_click,baseline_click_frame', [
    (1.094, 1.12, 91), (1.106, 1.145, 92),
])
def test_repeated_click_ambiguity_ends_at_next_paired_event(
        tmp_path, platform, click, after_click, baseline_click_frame):
    harmony = platform == 'harmony'
    frame_platform = 'harmony' if harmony else 'aosp'
    start = 'H:JsUIAbility::OnStart' if harmony else 'ActivityStart'
    resume = 'H:JsUIAbility::OnForeground' if harmony else 'ActivityResume'
    down, up = ('DispatchTouchEvent type:0', 'DispatchTouchEvent type:1') if harmony else ('ACTION_DOWN', 'ACTION_UP')

    def calls(clicks):
        events = [(100, start, .94, .941), (100, resume, 1.32, 1.321)]
        for stamp in clicks:
            events.extend([(100, down, stamp-.006, stamp-.005), (100, up, stamp, stamp+.001)])
        return events

    result = execute(tmp_path,
        [frame(40, .92, .004, (), platform=frame_platform),
         frame(41, after_click, .06, ('ClickWork',), platform=frame_platform),
         frame(42, 1.34, .08, ('AfterResumeWork',), platform=frame_platform)],
        [frame(90, .92, .004, (), platform=frame_platform),
         frame(91, 1.035, .004, ('ClickWork',), platform=frame_platform),
         frame(92, 1.235, .004, ('ClickWork',), platform=frame_platform),
         frame(93, 1.34, .004, ('AfterResumeWork',), platform=frame_platform)],
        target_calls=calls([click]), baseline_calls=calls([1., 1.2]),
        selected_platform=platform, application_name='com.example.app')

    _, after_b, b_ref = match_for(result, 41)
    _, after_c, c_ref = match_for(result, 42)
    assert b_ref['frame_identity'] == baseline_click_frame
    assert c_ref['frame_identity'] == 93
    assert after_b['matching_route'] == after_c['matching_route'] == 'aligned'
    assert after_b['correspondence_use'] == 'matched'
    assert after_c['correspondence_use'] == 'matched'
    for row in (after_b, after_c):
        ranked = row['preanalysis_candidates']
        assert 1 <= len(ranked) <= 5
        assert [item['rank'] for item in ranked] == list(range(1, len(ranked) + 1))
        assert all(item['side'] == 'baseline' and item['thread_id'] == 100 for item in ranked)
    for side in ('target', 'baseline'):
        field = side + '_event_position'
        assert after_b['selection_evidence'][field]['before_id'] == 2
        assert after_b['selection_evidence'][field]['before_ambiguous']
        assert after_c['selection_evidence'][field]['before_id'] == 3
        assert after_c['selection_evidence'][field]['elapsed_us'] == 20_000
        assert 'before_ambiguous' not in after_c['selection_evidence'][field]


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('distinct_intervals,missing_target,marker_only', [
    (False, None, False), (True, None, False), (True, 7, False), (True, 7, True),
])
def test_missing_swipe_with_start_delay_does_not_confirm_shifted_frames(
        tmp_path, platform, distinct_intervals, missing_target, marker_only):
    harmony = platform == 'harmony'
    lifecycle = ('H:JsUIAbility::OnStart', 'H:JsUIAbility::OnForeground') if harmony else (
        'ActivityStart', 'ActivityResume')
    inputs = ('DispatchTouchEvent type:0', 'DispatchTouchEvent type:2', 'DispatchTouchEvent type:1') if harmony else (
        'ACTION_DOWN', 'ACTION_MOVE', 'ACTION_UP')

    def capture(baseline):
        domain = 'harmony' if harmony else 'aosp'
        frames = [frame(701 if baseline else 31, .9, .004, ('Init',), platform=domain)]
        calls = [(100, lifecycle[0], .856, .857)]
        for index in range(1, 11):
            missing = index == (4 if baseline else missing_target)
            if missing and not marker_only:
                continue
            stamp = .84 + index * .22 + (.165 if baseline else 0.)
            if distinct_intervals and index == 2:
                stamp -= .055
            if not missing:
                for name, offset in zip(inputs, (-.04, -.022, 0.)):
                    calls.append((100, name, stamp + offset, stamp + offset + .001))
            frames.append(frame((800 if baseline else 40) + index, stamp + .022,
                                .006 if baseline else .064, ('ListDraw',), platform=domain))
        calls.append((100, lifecycle[1], 3.5, 3.501))
        frames.append(frame(890 if baseline else 90, 3.54, .006 if baseline else .065,
                            ('ResumeDraw',), platform=domain))
        return frames, calls

    targets, target_calls = capture(False)
    baselines, baseline_calls = capture(True)
    result = execute(tmp_path, targets, baselines, target_calls=target_calls,
                     baseline_calls=baseline_calls, selected_platform=platform, application_name='com.example.app')
    if distinct_intervals:
        for vsync, expected in [(41, 801), (42, 802)]:
            _, row, reference = match_for(result, vsync)
            assert row['correspondence_use'] == 'matched'
            assert reference['frame_identity'] == expected
        _, row, reference = match_for(result, 44)
        if not marker_only:
            assert row['sub_reason']=='event_position_mismatch' and not row.get('preanalysis_candidates')
        if marker_only:
            for vsync, expected in [(44, 804), (47, 807)]:
                _, row, reference = match_for(result, vsync)
                assert row['correspondence_use'] == 'matched'
                assert reference['frame_identity'] == expected
        else:
            assert row['status'] == 'unmatched'
            assert reference is None
        if missing_target:
            # Each side captured nine swipes, but they lost different inputs.
            # The extra baseline frame cannot displace the next common swipe.
            for vsync, expected in [(46, 806), (48, 808)]:
                _, row, reference = match_for(result, vsync)
                assert row['correspondence_use'] == 'matched'
                assert reference['frame_identity'] == expected
    else:
        for vsync in (42, 43, 44):
            _, row, _ = match_for(result, vsync)
            assert row['correspondence_use'] == 'matched'
            assert row['selection_evidence']['target_event_position']['before_ambiguous']
            assert row['preanalysis_candidates']
    for vsync, expected in [(45, 805), (50, 810), (90, 890)]:
        _, row, reference = match_for(result, vsync)
        assert row['correspondence_use'] == 'matched'
        assert reference['frame_identity'] == expected
        assert 'before_ambiguous' not in row['selection_evidence']['target_event_position']


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('work', ['in_frame', 'preceding', 'weak_path', 'periodic', 'one_callback', 'inverted'])
def test_two_callbacks_can_disambiguate_only_with_shared_rhythm(tmp_path, platform, work):
    harmony = platform == 'harmony'
    start, resume = ('H:JsUIAbility::OnStart', 'H:JsUIAbility::OnForeground') if harmony else (
        'ActivityStart', 'ActivityResume')
    down, up = ('DispatchTouchEvent type:0', 'DispatchTouchEvent type:1') if harmony else (
        'ACTION_DOWN', 'ACTION_UP')
    deviations = (0., .006, .012, .008, 0., -.006, -.012, -.008, 0., .006)
    if work == 'weak_path':
        # Only one feasible start, but the stage offsets do not follow the taps.
        deviations = (0., 0., .012, -.002, -.012, .001, .013, 0., 0., 0.)

    def capture(baseline):
        domain = 'harmony' if harmony else 'aosp'
        frames = [frame(701 if baseline else 31, .9, .004, ('Init',), platform=domain)]
        calls = [(100, start, .856, .857)]
        for index, deviation in enumerate(deviations, 1):
            if baseline and index in (1, 10):
                continue
            stamp = 1. + index * .2 + (.15 if baseline else 0.)
            if work != 'periodic':
                stamp += deviation
            calls.extend([(100, down, stamp - .04, stamp - .039), (100, up, stamp, stamp + .001)])
            children = ['ListDraw']
            if index in (3, 7):
                name = 'bindHeader' if (index == 3) != (baseline and work == 'inverted') else 'showFooter'
                if work == 'preceding':
                    calls.append((100, name, stamp + .01, stamp + .014))
                elif work == 'one_callback':
                    if index == 3:
                        children.extend(['bindHeader', 'showFooter'])
                else:
                    children.append(name)
            frames.append(frame((800 if baseline else 40) + index, stamp + .022,
                                .006 if baseline else .064, tuple(children), platform=domain))
        calls.append((100, resume, 3.5, 3.501))
        frames.append(frame(890 if baseline else 90, 3.54, .006 if baseline else .065,
                            ('ResumeDraw',), platform=domain))
        return frames, calls

    targets, target_calls = capture(False)
    baselines, baseline_calls = capture(True)
    result = execute(tmp_path, targets, baselines, target_calls=target_calls, baseline_calls=baseline_calls,
                     selected_platform=platform, application_name='com.example.app')
    for index in range(1, 11):
        _, row, reference = match_for(result, 40 + index)
        if work in ('in_frame', 'preceding', 'weak_path'):
            if index in (1, 10):
                assert reference is None
                assert row['status']=='unmatched'
                if index == 1:
                    assert row['sub_reason']=='event_position_mismatch'
                    assert not row.get('preanalysis_candidates')
                else:
                    assert row['sub_reason']=='insufficient_identity_or_position_evidence'
                    assert row['preanalysis_candidates']
                continue
            assert row['correspondence_use'] == 'matched'
            assert reference['frame_identity'] == 800 + index
            for side in ('target', 'baseline'):
                assert row['selection_evidence'][f'{side}_event_position']['before_work_aligned']
        else:
            position = row.get('selection_evidence', {}).get('target_event_position', {})
            assert 'before_work_aligned' not in position
            if work == 'periodic':
                assert (row.get('correspondence_use') == 'matched') == (reference is not None)
    _, row, reference = match_for(result, 90)
    assert row['correspondence_use'] == 'matched'
    assert reference['frame_identity'] == 890
    assert 'before_work_aligned' not in row['selection_evidence']['target_event_position']


@pytest.mark.parametrize('reverse', [False, True])
def test_bilateral_gaps_stay_in_their_own_business_interval(reverse):
    def capture(shift, missing):
        rows = []
        for origin, page in [(0, 'feed'), (3000, 'details')]:
            rows.append(('start', page, origin))
            rows.extend(('click', '', origin + stamp + shift) for i, stamp in enumerate(
                (300, 510, 740, 960, 1190, 1400, 1610, 1860, 2120), 1) if i not in missing)
            rows.append(('resume', page, origin + 2490))
        return [dict(kind=kind, name=name, timestamp_ns=ms * 1_000_000) for kind, name, ms in rows]

    captures = [capture(0, {3, 4}), capture(65, {7})]
    if reverse:
        captures.reverse()
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                      operation_landmarks=captures))
    pairs = [(m['baseline' if reverse else 'target']['timestamp_ns'] // 1_000_000,
              m['target' if reverse else 'baseline']['timestamp_ns'] // 1_000_000)
             for m in result['matched_events']]
    expected = []
    for origin in (0, 3000):
        expected.append((origin, origin))
        expected.extend((origin + stamp, origin + stamp + 65) for stamp in (300, 510, 1190, 1400, 1860, 2120))
        expected.append((origin + 2490, origin + 2490))
    assert pairs == expected


def test_temporary_pause_is_not_a_pair_of_missing_clicks():
    def capture(pause):
        rows = [('start', 0)] + [('click', i * 210 + (pause if 4 <= i <= 6 else 0))
                                 for i in range(1, 10)] + [('resume', 2200)]
        return [dict(kind=kind, name='', timestamp_ns=ms * 1_000_000) for kind, ms in rows]

    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                      operation_landmarks=[capture(0), capture(75)]))
    assert len(result['matched_events']) == 11


@pytest.mark.parametrize('reverse', [False, True])
def test_trimmed_clicks_with_gradual_drift_require_a_shared_rhythm(reverse):
    # The interior intervals vary by only 24 ms. The retained clicks have
    # an additional 4 ms of drift per input in the second capture.
    stamps = [172, 400, 588, 778, 988, 1200, 1412, 1622, 1812, 2000, 2228]
    shorter = [stamp + 150 + 4 * i for i, stamp in enumerate(stamps[1:-1])]

    def capture(times, start=80, end=2700):
        return [dict(kind=kind, name=name, timestamp_ns=ms * 1_000_000)
                for kind, name, ms in [('bind', 'app', 0), ('start', 'catalog', start),
                                       *(('click', '', t) for t in times), ('resume', 'details', end)]]

    # Independent stage boundaries corroborate both the offset and its drift.
    captures = [capture(stamps), capture(shorter, 230, 2882)]
    expected = [capture(stamps[1:-1]), captures[1]]
    if reverse:
        captures.reverse()
        expected.reverse()
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                      operation_landmarks=captures))
    assert [(m['target'], m['baseline']) for m in result['matched_events']] == list(zip(*expected))


def test_similar_accumulated_offsets_do_not_override_conflicting_local_intervals():
    def capture(stamps, shift=0):
        events = [('bind', 0), ('start', 80 + shift), *(('click', t) for t in stamps), ('resume', 2700 + shift)]
        return [dict(kind=k, name='', timestamp_ns=t * 1_000_000) for k, t in events]

    # The first two clicks were not observed in the second capture. Shifting
    # by one click instead gives similar cumulative offsets but poor agreement
    # between the successive accelerations and slowdowns.
    stamps = [172, 400, 588, 778, 988, 1200, 1412, 1622, 1812, 2000, 2228]
    observed = [550, 751, 933, 1146, 1344, 1570, 1765, 1964, 2150]
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                      operation_landmarks=[capture(stamps), capture(observed, 150)]))
    assert [pair['target'] for pair in result['matched_events']] == capture(stamps[2:])


@pytest.mark.parametrize('before,after', [(0, 182), (150, 0), (0, 0)])
def test_weak_rhythm_needs_both_stage_offsets_for_an_edge_shift(before, after):
    def capture(stamps, start_offset=0, end_offset=0):
        events = [('bind', 0), ('start', 80 + start_offset), *(('click', t) for t in stamps),
                  ('resume', 2700 + end_offset)]
        return [dict(kind=k, name='', timestamp_ns=t * 1_000_000) for k, t in events]

    stamps = [172, 400, 588, 778, 988, 1200, 1412, 1622, 1812, 2000, 2228]
    observed = [t + 150 + i * 4 for i, t in enumerate(stamps[1:-1])]
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                      operation_landmarks=[capture(stamps), capture(observed, before, after)]))
    assert [pair['target'] for pair in result['matched_events']] == capture(stamps[2:])


@pytest.mark.parametrize('reverse', [False, True])
def test_repeated_tap_gap_is_local_and_independent_of_missing_side(reverse):
    def events(shift, missing):
        sequence = [('start', 0)]
        sequence += [('click', stamp + shift) for i, stamp in enumerate((400, 650, 900, 1150, 1400, 1650))
                     if i not in missing]
        sequence += [('resume', 2100)]
        return [dict(kind=kind, name='', timestamp_ns=ms*1_000_000) for kind,ms in sequence]

    def pairs(shift, missing):
        captures = [events(0, ()), events(shift, missing)]
        if reverse:
            captures.reverse()
        result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                          operation_landmarks=captures))
        return [(m['baseline' if reverse else 'target']['timestamp_ns']//1_000_000,
                 m['target' if reverse else 'baseline']['timestamp_ns']//1_000_000)
                for m in result['matched_events']]

    assert len(pairs(180, ())) == 8
    assert len(pairs(0, (2,))) == 7
    assert pairs(180, (2,)) == [(0, 0), (1150, 1330), (1400, 1580), (1650, 1830), (2100, 2100)]
    assert pairs(180, (2, 4)) == [(0, 0), (1650, 1830), (2100, 2100)]


@pytest.mark.parametrize('reverse', [False, True])
def test_distinct_click_intervals_identify_an_edge_gap_but_a_repeated_pattern_cannot(reverse):
    def matched(stamps):
        def capture(times):
            return [dict(kind=kind, name='', timestamp_ns=ms * 1_000_000)
                    for kind, ms in [('start', 0), *(('click', t) for t in times), ('resume', 3000)]]

        # The shorter run starts one click later, with an independent clock offset.
        captures = [capture(stamps), capture([t - 170 for t in stamps[1:]])]
        if reverse:
            captures.reverse()
        result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                          operation_landmarks=captures))
        return [(m['baseline' if reverse else 'target']['timestamp_ns'] // 1_000_000,
                 m['target' if reverse else 'baseline']['timestamp_ns'] // 1_000_000)
                for m in result['matched_events']]

    clicks = [400, 600, 890, 1050, 1290, 1510]
    pairs = matched(clicks)
    assert (400, 430) not in pairs
    assert (890, 720) in pairs and (1510, 1340) in pairs
    assert (3000, 3000) in pairs
    # Two copies of the same rhythm are indistinguishable after trimming either edge.
    repeated = matched([400, 600, 800, 1000, 1200, 1400])
    assert (800, 630) not in repeated
