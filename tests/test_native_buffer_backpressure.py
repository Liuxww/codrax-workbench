"""Shared producer-wait investigation through the complete native ABI."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, STARTUP_TRACE


QUEUE = '18446744073709551614'


def trace(path, *, platform='guest', release_queue=QUEUE, wake=True, endpoint=True,
          release_end=1.145, release_start=1.135, render=False, running=False, async_marker=False, short_wait=False):
    events = []
    names = {100: 'com.example.app', 101: 'RenderThread', 200: 'OS_IPC_0_200',
             300: 'CompThread_0' if platform == 'guest' else 'surfaceflinger'}
    pids = {100: 100, 101: 100, 200: 200, 300: 200}
    def emit(t, tid, body, cpu=None):
        if cpu is None: cpu = 0 if tid in (100, 101) else 1 if tid == 200 else 2
        events.append((t, f'{names[tid]}-{tid} ({pids[tid]}) [{cpu:03}] .... {t:.9f}: {body}\n'))
    def call(a, b, tid, name):
        emit(a, tid, f'print: B|{pids[tid]}|{name}')
        emit(b, tid, f'print: E|{pids[tid]}')
    call(.80, .805, 100, 'Choreographer#doFrame 41')
    call(1., 1.160, 100, 'Choreographer#doFrame 42')
    producer = 101 if render else 100
    if render:
        call(1.005, 1.159, 101, 'DrawFrames 42')
        call(1.006, 1.159, 100, 'postAndWait')
        emit(.99, 100, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120', 3)
        emit(1.006, 100, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120', 3)
        emit(1.159, 101, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=003')
        emit(1.1595, 100, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120', 3)
        emit(1.170, 100, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120', 3)
    marker = 'ProducerSurfaceDelegator::DequeueBuffer slot 0' if platform == 'guest' else 'dequeueBuffer - appSurface'
    if async_marker:
        emit(1.01, producer, f'print: S|100|{marker}|7')
        emit(1.158, producer, f'print: F|100|{marker}|7')
    else:
        call(1.010, 1.158, producer, marker)
    request = f'H:RequestBuffer name: appSurface queueId: {QUEUE} queueSize: 3 reserveSlotNum: 0'
    call(1.015, 1.155, 200, request if platform == 'guest' else 'dequeueBuffer')
    call(1.005, 1.149, 300, 'H:CommitLayers rate:60,now:999,vsyncId:44,size:1,Names:appSurface,zorder:0,')
    if endpoint:
        call(release_start, release_end, 300, f'H:ReleaseBuffer name: appSurface queueId: {release_queue} seq: 7'
             if platform == 'guest' else 'releaseBuffer')
    for tid in (producer, 200, 300):
        emit(.99, tid, f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
    if not running:
        emit(1.148 if short_wait else 1.020, producer, f'sched_switch: prev_pid={producer} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
        emit(1.030, 200, 'sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
        if wake:
            emit(1.140, 300, 'sched_wakeup: comm=OS_IPC_0_200 pid=200 prio=120 target_cpu=001')
            emit(1.150, 200, f'sched_wakeup: comm={names[producer]} pid={producer} prio=120 target_cpu=000')
        emit(1.141, 200, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120')
        emit(1.151, producer, f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={producer} next_prio=120')
    for tid in (producer, 200, 300):
        emit(1.170, tid, f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    call(1.18, 1.181, 100, 'endOfTrace')
    events.sort(key=lambda row: row[0])
    path.write_text(''.join(row[1] for row in events), encoding='utf8')
    return path


def execute(root, path, *, platform='guest', kind='trace', constraints=None, budget=None):
    source = _source('buffer', path, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('frame_duration')
    if constraints is not None: config['constraints'] = constraints
    if budget is not None: config['budgets'].update(budget)
    if kind == 'startup':
        config['_native_startup_execution'] = dict(application='com.example.app', synthetic=False, stop_at_first_frame=True)
    rows = [dict(row=2, source_id='buffer', kind='fence-gap', start_ns=1_000_000_000,
                 end_ns=1_161_000_000, platform=platform, application_name='com.example.app', threshold_ms=33.3)] if kind == 'fence-gap' else []
    manifest = dict(run_id='buffer', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'buffer', 'buffer', native_unit.implementation_identity(), kind=kind, rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(root / 'facts'))]
    return native_unit.execute(request)['analysis']


def packet(analysis):
    findings = analysis.get('findings')
    if findings is None:
        findings = [finding for window in analysis.get('window_calculations', []) for finding in window.get('details', [])]
    for finding in findings:
        raw = finding.get('native_frame_work_facts', {})
        if raw.get('buffer_backpressure'): return finding, raw['buffer_backpressure']
        for component in finding.get('frame_components', []):
            raw = component.get('finding', {}).get('native_frame_work_facts', {})
            if raw.get('buffer_backpressure'): return finding, raw['buffer_backpressure']
    raise AssertionError('no producer-wait packet')


def links(value):
    return [link for episode in value['episodes'] for link in episode['release_links']]


def buffer_causes(finding):
    return [c for c in finding.get('native_frame_explanations', []) if c['root_cause_id'] == 'bufferqueue_wait']


@pytest.mark.parametrize('kind', ['trace', 'fence-gap'])
def test_same_queue_release_is_connected_through_multiple_wakeup_levels(tmp_path, kind):
    analysis = execute(tmp_path, trace(tmp_path / 'queue.ftrace'), kind=kind)
    finding, value = packet(analysis)
    assert value['wait_ns'] == 130_000_000
    strong = [link for link in links(value) if link['queue_identity_confirmed']]
    assert len(strong) == 1 and strong[0]['queue_id'] == QUEUE
    assert strong[0]['buffer_sequence'] == '7'
    assert strong[0]['release']['thread_id'] == 300
    assert strong[0]['release_thread_name'] == 'CompThread_0'
    [linked] = value['linked_producer_waits']
    assert linked['resource_id'] == f'queue:200:{QUEUE}'
    assert linked['impact_ns'] == 110_000_000
    assert linked['producer_wait_ranges'] == [dict(start_ns=1_030_000_000, end_ns=1_140_000_000)]
    assert linked['start_evidence_ref'] != linked['end_evidence_ref']
    assert linked['contribution_id'] and linked['mechanism'] == 'bufferqueue_wait'
    assert value['presentation_claim'] is False and value['delay_owner_claim'] is False
    path = value['episodes'][0]['path']
    assert {(e['wakee_tid'], e['waker_tid']) for e in path} >= {(100, 200), (200, 300)}
    causes = buffer_causes(finding)
    assert len(causes) == 1
    assert causes[0]['impact_duration_ns'] == 130_000_000
    assert '同队列' in causes[0]['evidence']
    assert 'code_guidance' in causes[0] and 'code_provenance' in causes[0]
    assert causes[0]['code_guidance']['implementation_locations']


def test_aosp_bare_slot_release_is_an_observation_not_same_queue_proof(tmp_path):
    analysis = execute(tmp_path, trace(tmp_path / 'aosp.ftrace', platform='aosp'), platform='aosp')
    finding, value = packet(analysis)
    assert links(value) and all(not link['queue_identity_confirmed'] for link in links(value))
    assert all(link['relationship'] == 'observed_release_wakeup' for link in links(value))
    assert not value.get('linked_producer_waits')
    assert value['delay_owner_claim'] is False
    assert len(buffer_causes(finding)) == 1


@pytest.mark.parametrize('options', [dict(release_queue='123'), dict(release_queue=QUEUE+'.0'),
                                   dict(wake=False), dict(endpoint=False), dict(release_end=1.140)])
def test_unrelated_or_missing_release_is_not_promoted(tmp_path, options):
    analysis = execute(tmp_path, trace(tmp_path / 'negative.ftrace', **options))
    if options.get('wake') is False:
        # A missing wake may leave scheduler coverage unavailable; it must not
        # manufacture a release witness just to keep the packet populated.
        findings = analysis.get('findings', [])
        assert not any(link['queue_identity_confirmed'] for f in findings
                       for link in links(f.get('native_frame_work_facts', {}).get('buffer_backpressure', {'episodes': []})))
        return
    _, value = packet(analysis)
    assert not any(link['queue_identity_confirmed'] for link in links(value))
    assert value['delay_owner_claim'] is False


@pytest.mark.parametrize('options', [dict(running=True), dict(async_marker=True)])
def test_long_or_async_marker_without_measured_wait_is_not_backpressure(tmp_path, options):
    analysis = execute(tmp_path, trace(tmp_path / 'not-wait.ftrace', **options))
    assert not any(f.get('native_frame_work_facts', {}).get('buffer_backpressure') for f in analysis['findings'])


def test_render_work_uses_same_id_and_does_not_add_main_wait(tmp_path):
    analysis = execute(tmp_path, trace(tmp_path / 'render.ftrace', render=True))
    finding, value = packet(analysis)
    assert value['thread_id'] == 101
    assert value['wait_ns'] == 130_000_000
    causes = buffer_causes(finding)
    assert len(causes) == 1 and causes[0]['impact_duration_ns'] == 130_000_000


def test_excluded_worker_does_not_leak_into_release_proof(tmp_path):
    _, value = packet(execute(tmp_path, trace(tmp_path / 'allowed.ftrace'),
        constraints=dict(allowed_thread_ids=[100, 200])))
    assert not any(link['release']['thread_id'] == 300 for link in links(value))


def test_existing_depth_budget_does_not_start_an_extra_resource_traversal(tmp_path):
    _, value = packet(execute(tmp_path, trace(tmp_path / 'budget.ftrace'), budget=dict(max_wakeup_depth=0)))
    assert not any(link['queue_identity_confirmed'] for link in links(value))
    assert value['delay_owner_claim'] is False


def test_small_wait_cannot_borrow_large_call_wall_time_to_pass_threshold(tmp_path):
    finding, value = packet(execute(tmp_path, trace(tmp_path / 'short-wait.ftrace', short_wait=True)))
    assert value['wait_ns'] == 2_000_000
    assert not buffer_causes(finding)


def test_invalid_release_sequence_keeps_identity_unknown(tmp_path):
    path = trace(tmp_path / 'bad-sequence.ftrace')
    path.write_text(path.read_text(encoding='utf8').replace('seq: 7', 'seq: 4294967296'), encoding='utf8')
    _, value = packet(execute(tmp_path, path))
    assert not any(link['queue_identity_confirmed'] for link in links(value))


@pytest.mark.parametrize('after_wake', [False, True])
def test_equal_timestamp_retains_raw_event_order(tmp_path, after_wake):
    path = trace(tmp_path / 'same-time.ftrace', release_start=1.140)
    if after_wake:
        lines = path.read_text(encoding='utf8').splitlines(keepends=True)
        position = next(i for i, line in enumerate(lines) if 'B|200|H:ReleaseBuffer' in line)
        marker = lines.pop(position)
        position = next(i for i, line in enumerate(lines) if 'sched_wakeup:' in line and 'pid=200 ' in line)
        lines.insert(position + 1, marker)
        path.write_text(''.join(lines), encoding='utf8')
    _, value = packet(execute(tmp_path, path))
    assert any(link['queue_identity_confirmed'] for link in links(value)) is (not after_wake)


def test_reopened_fact_asset_rebuilds_the_same_borrowed_resource_index(tmp_path):
    path = trace(tmp_path / 'reopen.ftrace')
    first, a = packet(execute(tmp_path, path))
    second, b = packet(execute(tmp_path, path))
    assert a == b
    assert first['primary_conclusion'] == second['primary_conclusion']


@pytest.mark.parametrize('kind', ['trace', 'fence-gap'])
def test_supplementary_admission_cannot_change_primary_statistics_or_budget(tmp_path, kind):
    path = trace(tmp_path / 'same-kernel.ftrace')
    enabled = execute(tmp_path / 'enabled', path, kind=kind)
    excluded = execute(tmp_path / 'excluded', path, kind=kind,
                       constraints=dict(exclude_mechanisms=['bufferqueue_wait']))
    first, _ = packet(enabled)
    control, _ = packet(excluded)
    for key in ('root_cause_id', 'mechanism', 'status', 'state', 'reason', 'function',
                'impact_ns', 'impact_duration_ns', 'candidate_impact_ns', 'observed_ns'):
        assert first['primary_conclusion'].get(key) == control['primary_conclusion'].get(key)
    assert first['primary_conclusion']['decision_audit']['budget'] == control['primary_conclusion']['decision_audit']['budget']
    assert enabled['metrics'] == excluded['metrics']
    assert enabled.get('ledgers') == excluded.get('ledgers')
    assert [w.get('frame_catalog') for w in enabled.get('window_calculations', [])] == [
        w.get('frame_catalog') for w in excluded.get('window_calculations', [])]
    assert buffer_causes(first) and not buffer_causes(control)


def test_startup_retains_wait_witness_below_absolute_admission_threshold(tmp_path):
    path = tmp_path / 'startup.ftrace'
    lines = STARTUP_TRACE.read_text(encoding='utf8').splitlines(keepends=True)
    names = {100: 'com.example.app', 200: 'OS_IPC_0_200', 300: 'surfaceflinger'}
    events = [(1.99, tid, f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
              for tid in names]
    events += [
        (2.0112, 100, 'print: B|100|dequeueBuffer - appSurface'),
        (2.01125, 200, 'print: B|200|dequeueBuffer'),
        (2.0113, 100, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'),
        (2.0115, 200, 'sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'),
        (2.0192, 300, 'print: B|200|releaseBuffer'),
        (2.0193, 300, 'sched_wakeup: comm=OS_IPC_0_200 pid=200 prio=120 target_cpu=001'),
        (2.01935, 200, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120'),
        (2.0194, 300, 'print: E'),
        (2.0195, 200, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=000'),
        (2.0196, 100, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'),
        (2.0197, 200, 'print: E'), (2.0199, 100, 'print: E'),
    ]
    events += [(2.05, tid, f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
               for tid in names]
    for stamp, tid, body in events:
        pid = 100 if tid == 100 else 200
        cpu = 0 if tid == 100 else 1 if tid == 200 else 2
        lines.append(f'{names[tid]}-{tid} ({pid}) [{cpu:03}] .... {stamp:.9f}: {body}\n')
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+): ', line)[1]))
    path.write_text(''.join(lines), encoding='utf8')
    analysis = execute(tmp_path, path, platform='aosp', kind='startup')
    findings=analysis['startup_calculations']['findings']
    assert not any(buffer_causes(f) for f in findings)
    packets=[f.get('native_frame_work_facts',{}).get('buffer_backpressure') for f in findings]
    assert any(packet and packet['wait_ns']==8_200_000 for packet in packets)
