"""Application attribution on the real native operation and matching paths."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for


def producer(name, tid=100, platform='aosp', *, input_event=True, count=4, slow=True):
    event = 'H:DispatchTouchEvent type=2 id=1' if platform == 'harmony' else 'deliverInputEvent src=0x1002 eventTimeNano=123 id=0x1'
    return [frame(tid+i, 1+i*.2, .08 if i == 1 and slow else .01,
                  (event, 'BusinessPaint') if i == 0 and input_event else ('BusinessPaint',),
                  name=name, tid=tid, platform=platform) for i in range(count)]


def owner(result, tid=100):
    rows = [f for f in result['analysis']['findings'] if f['side']=='target' and f['thread_id']==tid]
    assert len(rows)==1
    return rows[0]['scope']['frame_application']


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
def test_main_uses_only_surviving_case_jank_names(tmp_path, platform):
    family='harmony' if platform=='harmony' else 'aosp'
    target=producer('main',platform=family,input_event=False)
    target+=producer('com.real.shop',200,family)
    target+=producer('com.normal.only',300,family,slow=False)
    target+=producer('ll.splashscreen',400,family)
    result=execute(tmp_path,target,None,selected_platform=platform,frame_cards=True)
    evidence=owner(result)
    assert evidence['recorded_name']=='main'
    assert evidence['application']=='com.real.shop'
    assert evidence['name_source']=='same_case_jank'
    assert {f['thread_id'] for f in result['analysis']['findings']}=={100,200}
    from perfsage.vnext.frame_card_records import prepare
    rows=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
    page=next(f['frame_card'] for f in rows if f['thread_id']==100)
    from perfsage.vnext.external_report import _frame_summary
    assert _frame_summary(page)['app_name']=='com.real.shop'
    assert page['frame_application_label']=='com.real.shop（推断）'
    chart=(page.get('trace_evidence') or {}).get('target') or {}
    for track in chart.get('tracks',[]):
        if str(track['thread_key'])=='100':
            assert track['thread_name']=='com.real.shop'


def test_main_cannot_borrow_from_normal_filtered_or_other_platform_frames(tmp_path):
    target=producer('main',input_event=False)+producer('com.normal',200,slow=False)
    target+=producer('wmshell.splashscreen',300)+producer('com.host',400,'harmony')
    result=execute(tmp_path,target,producer('com.baseline',500,slow=False))
    assert owner(result)['status']=='unknown'


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
def test_main_uses_unique_baseline_jank_as_fallback(tmp_path, platform):
    family='harmony' if platform=='harmony' else 'aosp'
    result=execute(tmp_path,producer('main',platform=family,input_event=False),
                   producer('com.shop',300,family)+producer('com.fast',400,family,slow=False),
                   selected_platform=platform,frame_cards=True)
    evidence=owner(result)
    assert evidence['name_source']=='baseline_case_jank'
    assert evidence['recorded_name']=='main'
    assert evidence['application']=='com.shop'
    assert evidence['status']=='inferred'
    from perfsage.vnext.frame_card_records import prepare
    rows=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
    page=next(f['frame_card'] for f in rows if f['thread_id']==100)
    assert page['frame_application_label']=='com.shop（推断）'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_inferred_main_joins_package_group_without_declared_app(tmp_path, platform):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    event = 'H:JsUIAbility::OnForeground' if family == 'harmony' else 'ActivityResume'
    result = execute(tmp_path, producer('main', platform=family, input_event=False),
                     producer('com.shop', 300, family), application_name='',
                     selected_platform=platform, frame_cards=True,
                     target_calls=[(100, event, .95, .96)], baseline_calls=[(300, event, .95, .96)])
    assert owner(result)['application'] == 'com.shop'
    _, row, baseline = match_for(result, 101)
    assert row['correspondence_use'] == 'matched'
    assert (baseline['thread_id'], baseline['frame_identity']) == (300, 301)
    assert row['target_thread_identity']['thread_name'] == 'main'
    profile = next(p for p in result['analysis']['operation_frame_profiles'] if p['side'] == 'target')
    assert profile['observed_application'] == ''
    assert profile['app_name'] == 'com.shop'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('app', ['com.shop', 'com.other'])
def test_inferred_main_with_normal_baseline_and_no_declared_app(tmp_path, platform, app):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    event = 'H:JsUIAbility::OnForeground' if family == 'harmony' else 'ActivityResume'
    target = producer('main', platform=family, input_event=False) + producer('com.shop', 200, family)
    result = execute(tmp_path, target, producer(app, 300, family, slow=False),
                     application_name='', selected_platform=platform, frame_cards=True,
                     target_calls=[(100, event, .95, .96)], baseline_calls=[(300, event, .95, .96)])
    assert owner(result)['application'] == 'com.shop'
    _, row, baseline = match_for(result, 101)
    if app == 'com.shop':
        assert row['status'] == 'baseline_normal'
        assert row['correspondence_use'] == 'matched'
        assert baseline['thread_id'] == 300
    else:
        assert baseline is None
        assert row['status'] == 'unmatched'


def test_baseline_jank_cannot_override_local_or_resolve_ambiguity(tmp_path):
    target=producer('main',input_event=False)
    baseline=producer('com.other',400)
    assert owner(execute(tmp_path/'many',target,baseline+producer('com.two',500)))['status']=='unknown'
    assert owner(execute(tmp_path/'host',target,producer('com.host',400,'harmony')))['status']=='unknown'
    target+=producer('com.local',200)
    assert owner(execute(tmp_path/'local',target,baseline))['application']=='com.local'
    assert owner(execute(tmp_path/'conflict',target+producer('com.two',300),baseline))['status']=='unknown'


def test_conflicting_case_jank_names_do_not_replace_main(tmp_path):
    result=execute(tmp_path,producer('main',input_event=False)+producer('com.one',200)+
                   producer('com.two',300),None)
    assert owner(result)['status']=='unknown'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('name', ['main', 'renamed42', 'com.real.shop'])
def test_owner_uses_all_frames_and_preserves_actual_names(tmp_path, platform, name):
    family = 'harmony' if platform=='harmony' else 'aosp'
    result = execute(tmp_path, producer(name, platform=family),
                     producer('com.real.shop', 300, family, slow=False),
                     application_name='com.real.shop', selected_platform=platform)
    if name == 'com.real.shop':
        target, = (f for f in result['analysis']['findings'] if f['side'] == 'target')
        assert 'frame_application' not in target['scope']
    else:
        evidence = owner(result)
        assert evidence['status'] == 'inferred'
        assert evidence['application'] == 'com.real.shop'
        assert evidence['thread_frames'] == evidence['operation_frames'] == 4
    _, row, reference = match_for(result, 101)
    assert row['target_thread_identity']['thread_name'] == name
    # The short drawing window limits confidence, regardless of the name source.
    assert row['correspondence_use'] == 'matched'
    assert row['quality'] == 'low'
    assert '出帧应用为推断' not in row['reason_summary']
    assert (reference['thread_id'], reference['frame_identity']) == (300, 301)
    assert 'frame_application' not in reference['scope']


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
def test_recorded_package_is_not_an_alias_for_the_requested_app(tmp_path, platform):
    family='harmony' if platform=='harmony' else 'aosp'
    result=execute(tmp_path,producer('bad.recording',platform=family),
                   producer('com.real.shop',300,family,slow=False),
                   application_name='com.real.shop',selected_platform=platform)
    _,row,reference=match_for(result,101)
    assert reference is None
    assert '应用名不一致' in row['reason_summary']


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
@pytest.mark.parametrize('target,baseline', [
    ('com.real.shop','com.real.shop'), ('main','com.real.shop'),
    ('com.real.shop','main'), ('main','main')])
def test_paired_events_confirm_same_application_regardless_of_name_source(tmp_path,platform,target,baseline):
    family='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if family=='harmony' else 'ActivityResume'
    result=execute(tmp_path,producer(target,platform=family),producer(baseline,300,family,slow=False),
                   application_name='com.real.shop',selected_platform=platform,
                   target_calls=[(100,event,.95,.96)],baseline_calls=[(300,event,.95,.96)])
    _,row,reference=match_for(result,101)
    if target=='main':
        assert owner(result)['status']=='inferred'
    if baseline=='main':
        assert reference['scope']['frame_application']['status']=='inferred'
    assert reference['frame_identity']==301
    assert row['correspondence_use']=='matched'


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
@pytest.mark.parametrize('app', ['com.real.shop','com.other.app'])
def test_inferred_case_name_matches_only_compatible_app(tmp_path,platform,app):
    family='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if family=='harmony' else 'ActivityResume'
    target=producer('main',platform=family,input_event=False)+producer('com.real.shop',200,family)
    result=execute(tmp_path,target,producer(app,300,family,slow=False,input_event=False),
                   selected_platform=platform,target_calls=[(100,event,.95,.96)],baseline_calls=[(300,event,.95,.96)],frame_cards=True)
    assert owner(result)['name_source']=='same_case_jank'
    _,row,reference=match_for(result,101)
    if app=='com.real.shop':
        assert row['correspondence_use']=='matched'
        assert reference['frame_identity']==301
    else:
        assert reference is None
        evidence=row['matching_conditions']
        target_info=evidence['target']
        baseline_info,=evidence['baselines']
        assert target_info['recorded_application'] is None
        assert target_info['thread_name']=='main'
        assert target_info['inferred_application']=='com.real.shop'
        assert baseline_info['recorded_application']==baseline_info['thread_name']==app
        assert baseline_info['inferred_application'] is None
        assert target_info['thread_role']==baseline_info['thread_role']=='main'
        assert target_info['platform']==baseline_info['platform']==platform
        assert '应用名不一致' in baseline_info['rejection']==row['reason_summary']
        from perfsage.vnext.frame_card_records import prepare
        findings=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
        card=next(r['frame_card'] for r in findings if r['observation_id']==row['target_observation_id'])
        assert card['baseline_match']['matching_conditions']==evidence
        assert card['baseline_match']['reason']==row['reason_summary']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('target_name,baseline_name',[
    ('com.real.shop','com.real.shop'),('main','com.real.shop'),
    ('com.real.shop','main'),('main','main')])
def test_normal_peer_of_current_app_beats_other_app_jank(tmp_path,platform,target_name,baseline_name):
    family='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if family=='harmony' else 'ActivityResume'
    # The application's only baseline frames are normal. The other app has
    # both a jank and the same event timing, but belongs to another package.
    baseline=producer(baseline_name,300,family,slow=False)+producer(
        'com.other.app',400,family,input_event=False,count=2)
    result=execute(tmp_path,producer(target_name,100,family),baseline,
                   application_name='com.real.shop',selected_platform=platform,
                   target_calls=[(100,event,.95,.96)],baseline_calls=[(300,event,.95,.96),(400,event,.95,.96)])
    _,row,ref=match_for(result,101)
    assert row['status']=='baseline_normal'
    assert row['correspondence_use']=='matched'
    assert ref['thread_id']==300
    assert {c['thread_id'] for c in row['preanalysis_candidates']}=={300}
    if baseline_name=='main':
        assert ref['scope']['frame_application']['application']=='com.real.shop'


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('present',[False,True])
def test_named_input_owner_cannot_borrow_requested_app(tmp_path,platform,present):
    family='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if family=='harmony' else 'ActivityResume'
    baseline=producer('com.other.app',300,family,slow=False)+producer(
        'com.real.shop' if present else 'com.third.app',400,family,slow=False,input_event=False,count=2)
    result=execute(tmp_path,producer('com.real.shop',100,family),baseline,
                   application_name='com.real.shop',requested_application='com.real.shop',
                   selected_platform=platform,target_calls=[(100,event,1.15,1.151)],
                   baseline_calls=[(300,event,1.15,1.151)])
    _,row,ref=match_for(result,101)
    if present:
        assert row['status']=='baseline_normal'
        assert ref['thread_id']==400
        assert {c['thread_id'] for c in row['preanalysis_candidates']}=={400}
    else:
        assert ref is None and not row.get('preanalysis_candidates')
        assert '应用名不一致' in row['reason_summary']
        assert all(not p['inferred_application'] for p in row['matching_conditions']['baselines'])


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_each_target_uses_its_own_app_in_shared_operation(tmp_path,platform):
    family='harmony' if platform=='harmony' else 'aosp'
    target=producer('com.one.app',100,family)+producer('com.two.app',200,family,input_event=False,count=2)
    baseline=producer('com.two.app',300,family,slow=False)+producer('com.one.app',400,family,slow=False)
    result=execute(tmp_path,target,baseline,selected_platform=platform,application_name='com.shared.operation')
    for frame_id,tid in [(101,400),(201,300)]:
        _,row,ref=match_for(result,frame_id)
        assert ref['thread_id']==tid
        assert {c['thread_id'] for c in row['preanalysis_candidates']}=={tid}


@pytest.mark.parametrize('competitor', [False, True])
def test_name_or_count_alone_cannot_claim_an_application(tmp_path, competitor):
    target = producer('opaque', input_event=competitor)
    if competitor:
        target += producer('opaque', 200, slow=False)
    result = execute(tmp_path, target, producer('opaque', 300, slow=False),
                     application_name='com.real.shop')
    assert owner(result)['status']=='unknown'
    assert match_for(result, 101)[2] is None


def test_single_version_counts_normal_frames_and_separates_other_producers(tmp_path):
    target = producer('opaque') + producer('hidden', 200, input_event=False, count=2)
    result = execute(tmp_path, target, None, application_name='com.real.shop')
    assert owner(result)['operation_frames']==6
    assert owner(result)['thread_frames']==4
    assert owner(result)['status']=='inferred'
    assert owner(result, 200)['status']=='unknown'


def test_near_tie_does_not_promote_the_larger_producer(tmp_path):
    result = execute(tmp_path, producer('unknown') + producer('second', 200, count=3, slow=False, input_event=False),
                     None, application_name='com.real.shop')
    assert owner(result)['status']=='unknown'


def test_input_is_local_to_operation_and_platform(tmp_path):
    result = execute(tmp_path, producer('unknown', input_event=False) +
                     producer('host', 200, 'harmony', slow=False), None,
                     target_calls=[(100, 'deliverInputEvent src=0x1002 eventTimeNano=123 id=0x1', .85, .86)],
                     operation_windows=[(1, 1000000, 2000000)], application_name='com.real.shop')
    assert owner(result)['status']=='unknown'
    assert owner(result)['operation_frames']==4


@pytest.mark.parametrize('windowed', [False, True])
def test_owner_survives_checkpoint_and_does_not_change_operation_key(tmp_path,windowed):
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.external_report import _frame_summary
    result=execute(tmp_path,producer('broken'),None,frame_cards=True,windowed=windowed,
                   application_name='com.real.shop')
    prepared=prepare(result,dict(run_id='matching-sync'))['analysis']
    finding,=prepared['findings']
    assert finding['scope']['application']=='com.real.shop'
    assert finding['scope']['frame_application']['status']=='inferred'
    assert _frame_summary(finding['frame_card'])['frame_application_label']=='com.real.shop（推断）'
    if windowed:
        assert prepared['frame_count_summary'][0]['frame_application']['status']=='inferred'


@pytest.mark.parametrize('original,case,expected', [
    ('opaque','case',None),('main','case','com.real.shop'),('main','other',None)])
def test_case_name_recovery_across_traces(tmp_path,original,case,expected):
    from test_native_operation_binding import execute as run
    from test_native_parallel_1_sources_scopes import _source
    from test_native_cleanup_matching_sync import write_trace
    import hashlib
    sources, operations = [], []
    for source, execution, name in [('A','1',original),('B','2','com.real.shop'),('C','2','com.real.shop')]:
        test_case=case if source=='A' else 'case'
        path=tmp_path/(source+'.ftrace')
        write_trace(path,producer(name,input_event=False))
        sources.append(_source(source,path,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                               test_case_name=test_case,test_case_execution_id=execution))
        operations.append(dict(source_id=source,side='target',application_name='com.real.shop',
            test_case_name=test_case,test_case_execution_id=execution,operation_name='open',operation_index=1,
            start_us=800000,end_us=4000000,time_domain='trace'))
    result=run(tmp_path,sources,operations)
    f=next(f for f in result['analysis']['findings'] if f['source_id']=='A')
    evidence=f['scope']['frame_application']
    assert evidence['status']==('inferred' if expected else 'unknown')
    assert evidence['application']==expected
    assert evidence.get('other_named_executions',0)==(1 if case=='case' else 0)


def test_known_peer_prevents_assigning_its_application_to_another_producer(tmp_path):
    result=execute(tmp_path,producer('opaque')+producer('com.real.shop',200,count=1,slow=False,input_event=False),
                   None,application_name='com.real.shop')
    assert owner(result)['status']=='unknown'


def test_inferred_frame_uses_same_application_as_named_peer():
    from perfsage.vnext.legacy_report_adapter import _aggregate_applications
    from perfsage.vnext.trace_display_names import recover_application_labels
    owner=dict(status='inferred',application='com.real.shop')
    rows=[dict(side='target',metric_kind='jank',observation_id=i,thread_id=i,scope=scope)
          for i,scope in enumerate([dict(frame_application=owner),dict(application='com.real.shop')])]
    projected=recover_application_labels(rows,[],allow_recovery=False)
    assert projected[0]['scope']['application']=='com.real.shop'
    assert _aggregate_applications([],projected,'jank',{})==[
        dict(app_name='com.real.shop',target_count=2,baseline_count=0)]


def test_report_distribution_keeps_unknown_and_inferred_frames_separate(tmp_path):
    from perfsage.vnext.legacy_report_adapter import _aggregate_applications
    result=execute(tmp_path,producer('opaque')+producer('hidden',200,count=2,input_event=False),None,
                   application_name='com.real.shop')['analysis']
    distribution=_aggregate_applications(result['metrics'],result['findings'],'jank',{})
    assert {r['app_name'].split(' · ')[-1]:r['target_count'] for r in distribution}=={
        'com.real.shop':1, '应用未识别':1}
