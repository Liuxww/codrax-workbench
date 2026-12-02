from pathlib import Path

import pytest

from perfsage import native_unit
from test_native_parallel_1_sources_scopes import _config


def replay_request(tmp_path, platform, *, overlapping_migration=False):
    app = 'com.example.app'
    lines = []

    def event(ms, payload, cpu=0):
        lines.append(f'{app}-100 (100) [{cpu:03d}] .... 1.{ms:03d}000000: {payload}\n')

    def callback(ms, frame_id):
        marker = (f'H:ReceiveVsync name:WM_app dataCount: 24bytes now:{ms} vsyncId:{frame_id}, fd:17'
                  if platform == 'harmony' else f'Choreographer#doFrame {frame_id}')
        event(ms, f'print: B|100|{marker}')

    def switch(ms, previous, following, state, cpu=0):
        names = {0: 'idle', 100: app, 200: 'worker'}
        event(ms, f'sched_switch: prev_comm={names[previous]} prev_pid={previous} prev_prio=120 '
                  f'prev_state={state} ==> next_comm={names[following]} next_pid={following} next_prio=120', cpu)

    event(0, 'print: B|100|setup')
    event(1, 'print: E')
    callback(10, 1)
    event(12, 'print: E')
    switch(20, 0, 100, 'R')
    callback(30, 4)
    switch(32, 100, 200, 'R')
    switch(36, 200, 100, 'S')
    event(40, 'print: E')
    if overlapping_migration:
        switch(42, 100, 200, 'R')
        switch(46, 200, 100, 'S')
    callback(50, 5)
    if overlapping_migration:
        switch(53, 0, 100, 'R', cpu=1)
    switch(54, 100, 200, 'R')
    if overlapping_migration:
        switch(59, 100, 0, 'S', cpu=1)
        event(60, f'sched_wakeup: comm={app} pid=100 prio=120 target_cpu=0 success=1')
    switch(60 if overlapping_migration else 59, 200, 100, 'S')
    event(62, 'print: E')
    callback(70, 6)
    switch(72, 100, 200, 'D')
    event(73, 'sched_blocked_reason: pid=100 iowait=1 caller=io_schedule')
    event(75, f'sched_wakeup: comm={app} pid=100 prio=120 target_cpu=0 success=1')
    switch(75, 200, 100, 'S')
    event(77, 'print: E')
    callback(113, 8)
    event(119, 'print: E')
    switch(130, 100, 0, 'S')
    path = tmp_path / 'callbacks.ftrace'
    path.write_text(''.join(lines), encoding='utf8')
    configuration = _config('jank_event_sync')
    configuration['frame_platform'] = platform
    return dict(schema='native-summary-frame-scan-request/1', thread_id=0,
                configuration=configuration, start_ns=1_000_000_000, end_ns=1_117_000_000,
                source=dict(source_id='one', side='target', path=str(path), format='text_ftrace', platform=platform),
                frame_issue_replay=dict(kind='frame_thread_runnable_at_least', threshold_ns=4_000_000,
                    seed=dict(frame_id=4, thread_id=100, start_ns=1_030_000_000, end_ns=1_040_000_000)))


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_replays_observed_callbacks_in_one_thread(tmp_path, platform):
    result = native_unit.execute(replay_request(tmp_path, platform))
    assert result['status'] == 'ok' and result['catalogue_complete']
    assert result['scope']['scheduler_domain'] == ('host_or_guest_unresolved' if platform == 'guest' else 'observed_thread')
    assert result['seed']['runnable_intervals_ns'] == [[1_032_000_000, 1_036_000_000]]
    assert result['seed']['callback_source_lines'][0] < result['seed']['callback_source_lines'][1]
    assert result['seed']['status'] == 'confirmed'
    assert (result['confirmed'], result['excluded'], result['insufficient']) == (1, 1, 2)
    assert [(row['frame_id'], row['status']) for row in result['frames']] == [
        (1, 'insufficient'), (5, 'confirmed'), (6, 'excluded'), (8, 'insufficient')]
    assert result['frames'][0]['reason'] == 'scheduler_coverage_incomplete'
    assert result['frames'][1]['measured_ns'] == 5_000_000
    assert result['frames'][2]['measured_ns'] == 0
    assert result['frames'][3]['reason'] == 'callback_outside_scan_end'


@pytest.mark.parametrize('change,expected', [('end_ns', 'closed_anchor_not_found'), ('threshold_ns', 'excluded')])
def test_unverified_seed_has_no_batch_counts(tmp_path, change, expected):
    request = replay_request(tmp_path, 'aosp')
    rule = request['frame_issue_replay']
    if change == 'end_ns':
        rule['seed']['end_ns'] += 1
    else:
        rule['threshold_ns'] += 1
    result = native_unit.execute(request)
    assert result['status'] == 'seed_unverified'
    assert result['seed'].get('reason', result['seed']['status']) == expected
    assert 'confirmed' not in result and 'frames' not in result


def test_capture_loss_blocks_seed_and_outside_time_bounds_catalogue(tmp_path):
    request = replay_request(tmp_path, 'aosp')
    request['start_ns'] -= 1
    result = native_unit.execute(request)
    assert result['status'] == 'ok' and not result['catalogue_complete']
    assert not result['scope']['request_inside_capture']
    source = Path(request['source']['path'])
    source.write_text('# LOST 2 EVENTS\n' + source.read_text(encoding='utf8'), encoding='utf8')
    result = native_unit.execute(request)
    assert result['status'] == 'seed_unverified' and not result['catalogue_complete']
    assert result['seed']['reason'] == 'trace_capture_integrity_incomplete'


def test_switch_in_on_second_cpu_before_first_switch_out_is_insufficient(tmp_path):
    result = native_unit.execute(replay_request(tmp_path, 'aosp', overlapping_migration=True))
    assert result['seed']['status'] == 'confirmed'
    frame = next(row for row in result['frames'] if row['frame_id'] == 5)
    assert frame['reason'] == 'scheduler_coverage_incomplete'
    assert frame['status'] == 'insufficient' and result['confirmed'] == 0


def test_replay_rejects_scope_over_30_seconds_before_loading_source(tmp_path):
    request = replay_request(tmp_path, 'aosp')
    request['end_ns'] = request['start_ns'] + 30_000_000_001
    request['source']['path'] = str(tmp_path / 'unopened.ftrace')
    with pytest.raises(native_unit.NativeUnitRejected, match='replay window exceeds 30 seconds'):
        native_unit.execute(request)


def selected_request(tmp_path,platform='aosp',*,migration=False):
    request=replay_request(tmp_path,platform,overlapping_migration=migration)
    rule=request.pop('frame_issue_replay')
    request['frame_issue_sample']=dict(kind=rule['kind'],threshold_ns=rule['threshold_ns'],
        evidence_input='exported_clip',source_integrity_status='not_reported',
        frames=[dict(frame_id=6,thread_id=100,start_ns=1_070_000_000,end_ns=1_077_000_000),
                dict(frame_id=5,thread_id=100,start_ns=1_050_000_000,end_ns=1_062_000_000)])
    return request


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_only_two_requested_callback_anchors_are_measured(tmp_path,platform):
    result=native_unit.execute(selected_request(tmp_path,platform))
    assert result['schema']=='native-frame-issue-sample/1'
    assert [(row['frame_id'],row['status'],row['measured_ns']) for row in result['frames']]==[
        (6,'excluded',0),(5,'confirmed',5_000_000)]
    assert result['frames'][1]['runnable_intervals_ns']==[[1_054_000_000,1_059_000_000]]
    assert result['frames'][1]['callback_clip_lines'][1]>result['frames'][1]['callback_clip_lines'][0]


def test_selected_callback_evidence_depends_on_same_source_integrity_and_clip_coverage(tmp_path):
    request=selected_request(tmp_path,migration=True)
    frames=native_unit.execute(request)['frames']
    assert frames[1]['reason']=='scheduler_coverage_incomplete' and frames[1]['status']=='insufficient'
    request['frame_issue_sample']['source_integrity_status']=None
    assert native_unit.execute(request)['frames'][0]['reason']=='source_integrity_unavailable'
    request['frame_issue_sample']['source_integrity_status']='loss_observed'
    assert native_unit.execute(request)['frames'][0]['reason']=='trace_capture_integrity_incomplete'
    request['frame_issue_sample']['source_integrity_status']='not_reported'
    path=Path(request['source']['path'])
    path.write_text('# LOST 2 EVENTS\n'+path.read_text('utf8'),encoding='utf8')
    assert native_unit.execute(request)['frames'][0]['reason']=='trace_capture_integrity_incomplete'


def test_selected_callback_requires_exact_identity_and_does_not_expand_the_sample(tmp_path):
    request=selected_request(tmp_path)
    sample=request['frame_issue_sample']
    sample['frames'][0]['end_ns']+=1
    sample['frames'][1]['thread_id']+=1
    assert [row['reason'] for row in native_unit.execute(request)['frames']]==['closed_anchor_not_found']*2
    request['source']['path']=str(tmp_path/'unopened.ftrace')
    sample['frames'].append(sample['frames'][0])
    with pytest.raises(native_unit.NativeUnitRejected,match='one or two selected callbacks'):
        native_unit.execute(request)
    sample['frames'].pop()
    sample['evidence_input']='original_trace'
    with pytest.raises(native_unit.NativeUnitRejected,match='bounded exported clip'):
        native_unit.execute(request)


def test_classifies_exact_saved_measurements_without_a_trace_path(tmp_path):
    request=selected_request(tmp_path)
    sample=request['frame_issue_sample']
    sample['evidence_input']='saved_callback_measurement'
    request['source']={'source_id':'one','side':'target','platform':'aosp'}
    request.pop('configuration')
    request['end_ns']+=40_000_000_000
    for row,measured in zip(sample['frames'],(3_999_999,4_000_000)):
        row['measured_ns']=measured
    frames=native_unit.execute(request)['frames']
    assert [row['status'] for row in frames]==['excluded','confirmed']
    assert [row['covered_ns'] for row in frames]==[7_000_000,12_000_000]
    sample['source_integrity_status']='loss_observed'
    assert all(row['status']=='insufficient' for row in native_unit.execute(request)['frames'])
    sample['source_integrity_status']='not_reported'
    sample['frames'][0]['measured_ns']=7_000_001
    with pytest.raises(native_unit.NativeUnitRejected,match='measurement exceeds'):
        native_unit.execute(request)
