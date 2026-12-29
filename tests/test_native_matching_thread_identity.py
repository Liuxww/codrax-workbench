"""Multi-thread matching through the production ABI and official SQLite import."""
import hashlib
import copy
import json
import sqlite3

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, _make_official_export


def thread(tid, pid, process='com.example.real', frames=None, comm='com.example.app'):
    return dict(tid=tid, pid=pid, process=process, comm=comm,
                frames=frames or [(41, 1.5, .08, ('BusinessPaint',))])


def database(path, threads):
    _make_official_export(path)
    with sqlite3.connect(path) as db:
        for table in ('thread', 'process', 'callstack', 'thread_state'):
            db.execute('DELETE FROM '+table)
        db.execute('UPDATE trace_range SET start_ts=800000000,end_ts=4000000000')
        pids = {}
        call_id = 0
        for itid, row in enumerate(threads, 1):
            pid = row['pid']
            if pid is not None and pid not in pids:
                pids[pid] = len(pids)+1
                db.execute('INSERT INTO process VALUES(?,?,?)', (pids[pid], pid, row['process']))
            db.execute('INSERT INTO thread VALUES(?,?,?,?)',
                       (itid, row['tid'], row['comm'], pids.get(pid)))
            db.execute('INSERT INTO thread_state VALUES(?,800000000,3200000000,?,0,?,NULL)',
                       (itid, row['tid'], 'Running'))
            for identity, start, duration, markers in row['frames']:
                call_id += 1
                parent = call_id
                db.execute('INSERT INTO callstack VALUES(?,4294967295,?,?,?,?,NULL,NULL,NULL)',
                           (parent, f'Choreographer#doFrame {identity}', round(start*1e9),
                            round(duration*1e9), itid))
                for index, marker in enumerate(markers):
                    call_id += 1
                    db.execute('INSERT INTO callstack VALUES(?,?,?,?,?,?,NULL,NULL,NULL)',
                               (call_id, parent, marker, round((start+.0001*(index+1))*1e9),
                                50000, itid))
            for marker, start, end in row.get('calls', ()):
                call_id += 1
                db.execute('INSERT INTO callstack VALUES(?,4294967295,?,?,?,?,NULL,NULL,NULL)',
                           (call_id, marker, round(start*1e9), round((end-start)*1e9), itid))


def request_for(tmp_path, target, baseline, windowed=False):
    sources, scopes = [], []
    for side, threads in [('target', target), ('baseline', baseline)]:
        path = tmp_path/(side+'.db')
        database(path, threads)
        sources.append(_source(side, path, side=side, format='openharmony_sys_export',
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        scopes.append(dict(source_id=side, side=side, application_name='shared.app',
            test_case_name='case', test_case_execution_id='A', operation_name='open',
            operation_index=1, start_us=800000, end_us=4000000, time_domain='trace'))
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config['jank_detection']['frame_duration_ms'] = 50
    if windowed:
        config['frame_fact_window_ms'] = 500
    manifest = dict(run_id='thread-identity', config=config, sources=sources,
                    local_scopes=scopes, metrics=[], comparison_context={})
    request = _request(manifest, 'thread-identity', 'thread-identity', native_unit.implementation_identity())
    request['input_assets'] = [dict(s, cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    return request


def run(tmp_path, target, baseline, windowed=False):
    result = native_unit.execute(request_for(tmp_path, target, baseline, windowed))
    (tmp_path/'outcome.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
    assert result['analysis']['status'] == 'succeeded'
    return result['analysis']['comparison_contract']['frame_matching']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('headers,expected', [
    ((' (101)', ' (101)'), 101),
    (('', ''), 999),
    ((' (101)', ' (200)'), None),
])
def test_text_tgid_precedes_fork_parent(tmp_path, headers, expected, platform):
    marker = 'H:ReceiveVsync name:WM_101 now:41 vsyncId:41' if platform=='harmony' else 'Choreographer#doFrame 41'
    target = tmp_path/'target.ftrace'
    target.write_text(
        'zygote-999 (999) [000] .... 1.000000000: sched_process_fork: '
        'parent_comm=zygote parent_pid=999 child_comm=com.example.app child_pid=101\n'
        f'com.example.app-101{headers[0]} [000] .... 1.100000000: tracing_mark_write: B|101|{marker}\n'
        f'com.example.app-101{headers[1]} [000] .... 1.180000000: tracing_mark_write: E\n',
        encoding='utf8',
    )
    baseline = tmp_path/'baseline.ftrace'
    baseline_marker = 'H:ReceiveVsync name:WM_400 now:42 vsyncId:42' if platform=='harmony' else 'Choreographer#doFrame 42'
    baseline.write_text(
        f'com.example.app-400 (400) [000] .... 1.100000000: tracing_mark_write: B|400|{baseline_marker}\n'
        'com.example.app-400 (400) [000] .... 1.110000000: tracing_mark_write: E\n',
        encoding='utf8',
    )
    sources = [_source(side, path, side=side, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
               for side,path in [('target',target),('baseline',baseline)]]
    scopes = [dict(source_id=side,side=side,application_name='com.example.app',test_case_name='case',
        test_case_execution_id='A',operation_name='open',operation_index=1,start_us=1_000_000,
        end_us=1_181_000,time_domain='trace') for side in ('target','baseline')]
    configuration = _config('frame_duration')
    configuration['frame_platform'] = platform
    configuration['jank_detection']['frame_duration_ms'] = 50
    manifest = dict(run_id='text-tgid',config=configuration,sources=sources,local_scopes=scopes,
        metrics=[],comparison_context={})
    request = _request(manifest,'text-tgid','text-tgid',native_unit.implementation_identity())
    request['input_assets'] = [dict(source,cache_directory=str(tmp_path/'facts'/source['source_id']))
                               for source in sources]

    outcome = native_unit.execute(request)
    rows = outcome['analysis']['comparison_contract']['frame_matching']['rows']
    if platform=='harmony' and expected is None:
        # Harmony requires an application process before admitting this frame.
        assert not rows
    else:
        row, = rows
        assert row['target_thread_identity']['process_id'] == expected

    if platform=='aosp' and expected==101:
        asset = next(asset for asset in outcome['continuation']['assets'] if asset['source_id']=='target')
        assert asset['identity']['parser']['text_process_ownership']=='explicit-tgid-first/1'
        assert asset['identity']['parser']['text_private_process_header']=='unique-main-comm-suffix/1'
        recovery = copy.deepcopy(request)
        recovery['input_assets'][0] = copy.deepcopy(asset)
        recovered = native_unit.execute(recovery)
        stored, = recovered['analysis']['comparison_contract']['frame_matching']['rows']
        assert stored['target_thread_identity']['process_id'] == 101

        for field in ('text_process_ownership', 'text_private_process_header'):
            recovery['input_assets'][0] = copy.deepcopy(asset)
            del recovery['input_assets'][0]['identity']['parser'][field]
            rejected = native_unit.execute(recovery)
            target_source = next(source for source in rejected['analysis']['sources'] if source['source_id']=='target')
            assert target_source['status']=='failed'
            assert 'identity does not match' in target_source['error']


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('windowed', [False, True])
def test_full_main_header_corroborates_private_comm(tmp_path, monkeypatch, platform, windowed):
    import test_native_cleanup_matching_sync as sync
    from test_operation_frame_owner import producer
    full = 'org.example.viewer:canvas'
    short = full[-15:]
    write = sync.write_trace

    def trace(path, frames, *args, **kwargs):
        write(path, frames, *args, **kwargs)
        # The scheduler records the same short comm on both context switches.
        path.write_text(path.read_text('utf8').replace(short + '-', full + '-'), 'utf8')

    monkeypatch.setattr(sync, 'write_trace', trace)
    family = 'harmony' if platform == 'harmony' else 'aosp'
    result = sync.execute(tmp_path, producer(short, 100, family), producer(short, 300, family),
                          selected_platform=platform, application_name='', frame_cards=True, windowed=windowed)
    profiles = result['analysis']['operation_frame_profiles']
    assert {p['side']: (p['observed_application'], p['resolved_process']) for p in profiles} == {
        'target': (short, full), 'baseline': (short, full)}
    assert sync.match_for(result, 101)[1]['correspondence_use'] == 'matched'


@pytest.mark.parametrize('case', ['no_tgid', 'worker', 'other_suffix', 'collision', 'reused_tid'])
def test_private_comm_rejects_unverified_header(tmp_path, monkeypatch, case):
    import test_native_cleanup_matching_sync as sync
    from test_operation_frame_owner import owner, producer
    full = 'org.example.viewer:canvas'
    short = full[-15:]
    write = sync.write_trace

    def trace(path, *args, **kwargs):
        write(path, *args, **kwargs)
        lines = path.read_text('utf8').splitlines(keepends=True)
        tid = 101 if case == 'worker' else 100
        tgid = '' if case == 'no_tgid' else ' (100)'
        name = full + '1' if case == 'other_suffix' else full
        end = 'net.example.viewer:canvas' if case == 'collision' else name
        lines[1:1] = [
            f'{name}-{tid}{tgid} [000] .... 0.910000: print: B|100|work\n',
            f'{end}-{tid}{tgid} [000] .... 0.920000: print: E\n',
        ]
        if case == 'reused_tid':
            lines.insert(3, f'{short}-100 (100) [000] .... 0.930000: sched_process_exit: pid=100\n')
        path.write_text(''.join(lines), 'utf8')

    monkeypatch.setattr(sync, 'write_trace', trace)
    result = sync.execute(tmp_path, producer(short), None, selected_platform='aosp',
                          application_name='', frame_cards=True)
    assert owner(result)['status'] == 'unknown'

@pytest.mark.parametrize('windowed', [False, True])
def test_same_comm_process_identity_precedes_main_thread_and_frame_count(tmp_path, windowed):
    matching = run(tmp_path, [thread(101, 100)], [
        thread(300, 300, 'com.example.other', [(901, 1.5, .01, ('BusinessPaint',)),
                                             (902, 1.8, .01, ('BusinessPaint',))]),
        thread(401, 400, frames=[(901, 1.5, .01, ('BusinessPaint',))]),
    ], windowed)
    row, = matching['rows']
    assert row['status'] == 'baseline_normal'
    assert row['baseline_thread_identity']['thread_id'] == 401
    assert row['baseline_thread_identity']['process_id'] == 400
    assert row['baseline_thread_identity']['process_name'] == 'com.example.real'


def test_matching_main_role_precedes_longer_worker(tmp_path):
    matching = run(tmp_path, [thread(100, 100)], [
        thread(301, 300, frames=[(901, 1.5, .2, ('BusinessPaint',))]),
        thread(400, 400, frames=[(901, 1.5, .01, ('BusinessPaint',))]),
    ])
    row, = matching['rows']
    assert row['baseline_thread_identity']['thread_id'] == 400
    assert row['baseline_thread_identity']['thread_role'] == 'main'


def test_equal_process_role_and_behavior_prefers_more_operation_frames(tmp_path):
    matching = run(tmp_path, [thread(100, 100)], [
        thread(300, 300, frames=[(901, 1.5, .01, ('BusinessPaint',))]),
        thread(400, 400, frames=[(900, 1., .01, ('BusinessPaint',)),
                                (901, 1.5, .01, ('BusinessPaint',))]),
    ])
    row, = matching['rows']
    assert row['baseline_thread_identity']['thread_id'] == 400


@pytest.mark.parametrize('windowed', [False, True])
def test_event_sequences_do_not_mix_threads(tmp_path, windowed):
    matching = run(tmp_path, [thread(100, 100, frames=[
        (39, 1., .001, ('ActivityResume',)), (41, 1.01, .15, ('BusinessPaint',))])], [
        thread(300, 300, frames=[(899, 1., .001, ('ActivityResume',)),
                                (901, 1.01, .005, ('BusinessPaint',))]),
        # Keep both 901s in the ordinary tier so identity, not P3, decides.
        thread(400, 400, frames=[(899, .995, .001, ('OtherPaint',)),
                                (901, 1.005, .001, ('OtherPaint',))]),
    ], windowed)
    row, = matching['rows']
    assert row['status'] == 'baseline_normal'
    assert row['matching_route'] == 'aligned'
    assert row['baseline_thread_identity']['thread_id'] == 300
    assert row['sequence_coverage']['baseline']['prior_frame_count'] == 1
    algorithm = matching['matching_audit']['groups'][0]['algorithm_detail']
    assert algorithm['baseline_sequence_count'] == 2


def test_equal_frame_names_in_two_processes_keep_distinct_frame_keys(tmp_path):
    matching = run(tmp_path, [thread(100, 100, 'com.example.first'),
                              thread(200, 200, 'com.example.second')], [
        thread(300, 300, 'com.example.first', [(901, 1.5, .01, ('BusinessPaint',))]),
        thread(400, 400, 'com.example.second', [(901, 1.5, .01, ('BusinessPaint',))]),
    ])
    assert matching['counts'] == dict(baseline_normal=2, baseline_jank=0, unmatched=0)
    pairs = {(r['target_thread_identity']['process_name'], r['baseline_thread_identity']['process_name'])
             for r in matching['rows']}
    assert pairs == {('com.example.first', 'com.example.first'), ('com.example.second', 'com.example.second')}
    assert len({r['baseline_observation_id'] for r in matching['rows']}) == 2


def test_unknown_pid_and_process_name_do_not_remove_all_same_comm_candidates(tmp_path):
    matching = run(tmp_path, [thread(100, None)], [
        thread(300, None, frames=[(901, 1.5, .01, ('BusinessPaint',))]),
        thread(400, None, frames=[(901, 1.5, .01, ('OtherPaint',))]),
    ])
    row, = matching['rows']
    assert row['status'] == 'baseline_normal'
    assert row['baseline_thread_identity']['process_id'] is None
    assert row['baseline_thread_identity']['process_name'] is None


def test_precancel_then_same_inputs_can_execute(tmp_path):
    request = request_for(tmp_path, [thread(100, 100)], [thread(300, 300), thread(400, 400)])
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
    result = native_unit.execute(request)
    assert result['analysis']['status'] == 'succeeded'
    assert result['analysis']['comparison_contract']['frame_matching']['counts']['unmatched'] == 0


def test_exact_process_and_role_can_match_different_thread_comms(tmp_path):
    matching = run(tmp_path, [thread(100, 100)], [
        thread(300, 300, frames=[(901, 1.5, .01, ('BusinessPaint',))], comm='example.app.alt'),
        thread(400, 400, 'com.example.other', [(901, 1.5, .01, ('BusinessPaint',))], comm='example.other'),
    ])
    row, = matching['rows']
    assert row['status'] == 'baseline_normal'
    assert row['baseline_thread_identity']['thread_name'] == 'example.app.alt'
    assert matching['matching_audit']['population']['matching_feature_scope']['candidate_frames'] == 2


def test_strict_baseline_frame_is_not_reused_by_another_target_thread(tmp_path):
    frames = [(39, 1., .001, ('ActivityResume',)), (41, 1.01, .15, ('BusinessPaint',))]
    baseline = thread(300, 300, frames=[(901, 1.01, .005, ('BusinessPaint',))])
    baseline['calls'] = [('ActivityResume', 1., 1.001)]
    matching = run(tmp_path, [thread(100, 100, frames=frames), thread(101, 100, frames=frames)], [baseline])
    assert matching['counts'] == dict(baseline_normal=1, baseline_jank=0, unmatched=1)
    assert matching['route_counts'] == dict(aligned=1, unmatched=1)


def test_aligned_group_selects_one_thread_with_complete_ordered_coverage(tmp_path):
    strict = thread(300, 300, frames=[(901, 1.01, .005, ('BusinessPaint',))])
    strict['calls'] = [('ActivityResume', 1., 1.001)]
    matching = run(tmp_path, [thread(100, 100, frames=[
        (39, 1., .001, ('ActivityResume',)), (41, 1.01, .08, ('BusinessPaint',)),
        (42, 1.1, .08, ('BusinessPaint',)), (43, 1.19, .08, ('BusinessPaint',))])], [
        thread(200, 200, frames=[(801, 1.01, .005, ('BusinessPaint',)),
                                (802, 1.1, .005, ('BusinessPaint',)), (803, 1.19, .005, ('BusinessPaint',))]), strict,
    ])
    assert matching['counts'] == dict(baseline_normal=3, baseline_jank=0, unmatched=0)
    assert matching['route_counts'] == dict(aligned=3, unmatched=0)
    assert {row['baseline_thread_identity']['thread_id'] for row in matching['rows']} == {200}
    assert all(row['correspondence_use'] == 'matched' for row in matching['rows'])


def test_native_process_identity_survives_report_projection(tmp_path):
    from perfsage.vnext.legacy_report_adapter import adapt
    result = native_unit.execute(request_for(tmp_path, [thread(100, 100)], [
        thread(300, 300, 'com.example.other', [(901, 1.5, .01, ('BusinessPaint',))]),
        thread(400, 400, frames=[(901, 1.5, .01, ('BusinessPaint',))]),
    ]))
    matching = result['analysis']['comparison_contract']['frame_matching']
    row, = matching['rows']
    report = adapt(result['analysis'])
    card, = report['frame']['items']
    assert card['baseline_match']['target_thread_identity'] == row['target_thread_identity']
    assert card['baseline_match']['baseline_thread_identity'] == row['baseline_thread_identity']


def test_independent_trace_sequences_use_their_own_operation_origin(tmp_path):
    request = request_for(tmp_path, [thread(100, 100)], [thread(300, 300, frames=[
        # Both alternatives need a preceding callback to compete in P3.
        (900, 1., .001, ('OtherPaint',)),
        (901, 1.5, .01, ('BusinessPaint',)), (902, 2.5, .01, ('BusinessPaint',))])])
    path = tmp_path/'target-shifted.db'
    database(path, [thread(200, 200, frames=[(41, 101.5, .08, ('BusinessPaint',))])])
    with sqlite3.connect(path) as db:
        db.execute('UPDATE trace_range SET start_ts=start_ts+100000000000,end_ts=end_ts+100000000000')
        db.execute('UPDATE thread_state SET ts=ts+100000000000')
    source = dict(request['manifest']['sources'][0], source_id='target-shifted', path=str(path),
                  sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    request['manifest']['sources'].append(source)
    scope = copy.deepcopy(request['manifest']['local_scopes'][0])
    scope.update(source_id='target-shifted', start_us=100800000, end_us=104000000)
    request['manifest']['local_scopes'].append(scope)
    request['input_assets'].append(dict(source, cache_directory=str(tmp_path/'facts'/'target-shifted')))
    result = native_unit.execute(request)
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts'] == dict(baseline_normal=2, baseline_jank=0, unmatched=0)
    references = {r['observation_id']:r for r in matching['baseline_references']}
    # Independent origins do not grant separate capacity for the same physical
    # baseline frame. The combined request must retain both ordered references.
    assert {references[r['baseline_observation_id']]['frame_identity'] for r in matching['rows']} == {901, 902}
    assert len({r['baseline_observation_id'] for r in matching['rows']}) == 2
    # With no competitor, each capture's own operation origin selects 901.
    for selected_source in ('target', 'target-shifted'):
        single = copy.deepcopy(request)
        single['manifest']['sources'] = [s for s in single['manifest']['sources']
                                         if s['side'] == 'baseline' or s['source_id'] == selected_source]
        single['manifest']['local_scopes'] = [s for s in single['manifest']['local_scopes']
                                             if s['side'] == 'baseline' or s['source_id'] == selected_source]
        single['input_assets'] = [s for s in single['input_assets']
                                  if s['side'] == 'baseline' or s['source_id'] == selected_source]
        own = native_unit.execute(single)['analysis']['comparison_contract']['frame_matching']
        assert [r['frame_identity'] for r in own['baseline_references']] == [901]


def test_large_thread_population_keeps_business_identity_when_audit_is_clipped(tmp_path):
    count = 96
    target = [(41+i, 1.+i*.025, .002, ('BusinessPaint',)) for i in range(count)]
    baseline = [(901+i, 1.+i*.025, .0005, ('BusinessPaint',)) for i in range(count)]
    request = request_for(tmp_path, [thread(100, 100, frames=target)], [
        thread(300, 300, frames=baseline), thread(400, 400, frames=baseline)])
    request['manifest']['config']['jank_detection']['frame_duration_ms'] = 1
    result = native_unit.execute(request)
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts'] == dict(baseline_normal=count, baseline_jank=0, unmatched=0)
    assert all(row['baseline_thread_identity']['process_name'] == 'com.example.real' for row in matching['rows'])
    assert matching['matching_audit']['truncated'] is True
