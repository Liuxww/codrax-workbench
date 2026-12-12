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


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('name', ['main', 'renamed42', 'bad.recording'])
def test_owner_uses_all_frames_and_preserves_actual_names(tmp_path, platform, name):
    family = 'harmony' if platform=='harmony' else 'aosp'
    result = execute(tmp_path, producer(name, platform=family),
                     producer('com.real.shop', 300, family, slow=False),
                     application_name='com.real.shop', selected_platform=platform)
    evidence = owner(result)
    assert evidence['status']=='inferred'
    assert evidence['application']=='com.real.shop'
    assert evidence['thread_frames']==evidence['operation_frames']==4
    _, row, reference = match_for(result, 101)
    assert row['target_thread_identity']['thread_name']==name
    assert row['correspondence_use']=='reference_only'
    assert reference['thread_id']==300
    assert 'frame_application' not in reference['scope']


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


def test_other_runs_only_corroborate_and_do_not_fill_an_unknown(tmp_path):
    from test_native_operation_binding import execute as run
    from test_native_parallel_1_sources_scopes import _source
    from test_native_cleanup_matching_sync import write_trace
    import hashlib
    sources, operations = [], []
    for source, execution, name in [('A','1','opaque'),('B','2','com.real.shop'),('C','2','com.real.shop')]:
        path=tmp_path/(source+'.ftrace')
        write_trace(path,producer(name,input_event=False))
        sources.append(_source(source,path,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                               test_case_name='case',test_case_execution_id=execution))
        operations.append(dict(source_id=source,side='target',application_name='com.real.shop',
            test_case_name='case',test_case_execution_id=execution,operation_name='open',operation_index=1,
            start_us=800000,end_us=4000000,time_domain='trace'))
    result=run(tmp_path,sources,operations)
    f=next(f for f in result['analysis']['findings'] if f['source_id']=='A')
    evidence=f['scope']['frame_application']
    assert evidence['status']=='unknown'
    assert evidence['other_named_executions']==1


def test_known_peer_prevents_assigning_its_application_to_another_producer(tmp_path):
    result=execute(tmp_path,producer('opaque')+producer('com.real.shop',200,count=1,slow=False,input_event=False),
                   None,application_name='com.real.shop')
    assert owner(result)['status']=='unknown'


def test_report_distribution_keeps_unknown_and_inferred_frames_separate(tmp_path):
    from perfsage.vnext.legacy_report_adapter import _aggregate_applications
    result=execute(tmp_path,producer('opaque')+producer('hidden',200,count=2,input_event=False),None,
                   application_name='com.real.shop')['analysis']
    distribution=_aggregate_applications(result['metrics'],result['findings'],'jank',{})
    assert {r['app_name'].split(' · ')[-1]:r['target_count'] for r in distribution}=={
        'com.real.shop（推断）':1, '应用未识别':1}
