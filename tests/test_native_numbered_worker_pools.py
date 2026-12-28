"""Fresh native single-frame and paired attribution for grouped blockers."""

import pytest

from perfsage.vnext.operation_behavior_report import issue_operands
from test_native_business_workers import compare, workers
from test_native_frame_difference import _native, trace
from test_native_load_groups import projected


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_pooled_worker_preview_preserves_member_stacks_and_wake_anchors(tmp_path, platform):
    target, baseline = tmp_path / 't.ftrace', tmp_path / 'b.ftrace'
    for path, duration, counts in [(target, .08, [96, 1, 0]), (baseline, .03, [1])]:
        switches, points = [], []
        for tid, count in enumerate(counts, 200):
            start = 1.002 + (tid - 200) * .005
            switches.extend([(start, 100, tid, 'S', 120), (start + .004, tid, 100, 'S', 120)])
            if not count:
                continue
            points.append((start + .0001, 'print: B|100|dispatch', tid))
            for i in range(count):
                left = start + .0002 + i * .003 / count
                points.extend([(left, 'print: B|100|Lcom/app/Request;', tid),
                               (left + .0029 / count, 'print: E', tid)])
            points.append((start + .0038, 'print: E', tid))
        trace(path, platform=platform, duration=duration, switches=switches, points=points,
              frequency=[(.9, 2000), (1.12, 2000)])
    results = _native(tmp_path, target, baseline, raw=True, config_overrides={'frame_platform': platform})
    findings = results['analysis']['findings']
    left = next(f for f in findings if f['side'] == 'target' and f['metric_kind'] == 'jank')
    match = left['comparison']['frame_match']['baseline_observation_id']
    right = next(f for f in findings if f['observation_id'] == match)
    for frame, tids in [(left, {200, 201, 202}), (right, {200})]:
        window = frame['frame_trace_window']
        tracks = window['tracks']
        assert window['event_count'] == sum(len(track['events']) for track in tracks)
        assert set(window['preview_selection']['causal_thread_ids']) == tids
        assert {int(edge['source_thread']) for edge in window['relations']} == tids
        assert all(edge['source_anchor_status'] == edge['target_anchor_status'] == 'observed'
                   for edge in window['relations'])
        slices = [t for t in tracks if t['kind'] == 'slice' and t['thread_id'] in tids]
        assert sorted(t['thread_id'] for t in slices) == sorted(tids - {202})
        row, = frame['frame_attribution']['wait_rows']['sleep']
        for worker in row.get('members', [row]):
            tid = worker['thread_id']
            if tid == 202:
                assert not worker['functions']
                continue
            track, = [t for t in slices if t['thread_id'] == tid]
            events = track['events']
            assert 2 <= len(events) <= 80
            parent, = [e for e in events if e['name'] == 'dispatch']
            leaves = [e for e in events if e['name'] == 'Lcom/app/Request;']
            family = 'lcom' if platform == 'harmony' else 'art_class_definition'
            indices = {i for fn in worker['functions'] if fn['name'] == family
                       for i in fn['execution_call_indices']}
            assert leaves and {e['source_call_index'] for e in leaves} <= indices
            assert all(e['parent_event_id'] == parent['id'] and e['source_id'] == frame['source_id']
                       and e['thread_id'] == tid for e in leaves)


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_priority_inversion_compares_all_members_not_only_the_largest(tmp_path, platform):
    a, b = tmp_path / 't.ftrace', tmp_path / 'b.ftrace'
    target = [(1081, 18611), (1086, 8165), (1087, 1903), (1082, 392)]
    baseline = [(1138, 47921), (1142, 95)]
    for path, duration, members in ((a, .08, target), (b, .06, baseline)):
        workers(path, platform, duration, [
            (f'#tp-fixed-{suffix}', 3, 0, us / 1000, 100) for suffix, us in members])
        if platform != 'aosp':
            # In these captures the lower-priority worker has a smaller priority number.
            raw = path.read_text(encoding='utf8')
            path.write_text(raw.replace('prev_prio=120 prev_state=R+', 'prev_prio=20 prev_state=R+'),
                            encoding='utf8')

    result = _native(tmp_path, a, b, config_overrides={'frame_platform': platform})
    frame = next(f for f in result['findings'] if f.get('side') == 'target' and f['metric_kind'] == 'jank')
    ledger = frame['frame_attribution']
    rows = ledger['wait_rows']['sleep']
    inversion, = [r for r in rows if r['part'] == 'blocker_priority_inversion']
    load, = [r for r in rows if r['part'] == 'blocker_load']
    assert len(ledger['entry_blockers']['sleep']) == 4
    assert all(m['wake_paths'] for m in ledger['entry_blockers']['sleep'])
    assert inversion['worker_key'] == inversion['display_thread_name'] == '#tp-fixed'
    assert inversion['impact_us'] == 29071 and load['impact_us'] == 12000
    assert {p['blocker_tid'] for p in inversion['priority_pairs']} == {200, 201, 202, 203}
    assert sum(ledger['totals_us'].values()) == ledger['duration_us']
    changes = frame['frame_attribution_difference']['wait_rows']['sleep']
    diff, = [r for r in changes if r['part'] == 'blocker_priority_inversion']
    assert (diff['target_us'], diff['baseline_us'], diff['impact_us']) == (29071, 48016, -18945)
    assert diff['members'] == inversion['members']
    for raw, expected in ((diff['members'], target), (diff['baseline_members'], baseline)):
        assert sorted((m['thread_id'], m['thread_name'], m['impact_us']) for m in raw) == [
            (tid, f'#tp-fixed-{suffix}', us) for tid, (suffix, us) in enumerate(expected, 200)]
    single, paired = projected(result)
    assert any('#tp-fixed' in name and '优先级反转' in name and us == 29071 for name, us in single.items())
    assert not any('#tp-fixed' in name and '优先级反转' in name and '新增' in name for name in paired)


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('prefix,group', [
    ('Name-', 'Name'), ('Name_', 'Name'), ('Name#', 'Name'), ('Name', 'Name'),
    ('#tp-default-', '#tp-default')])
@pytest.mark.parametrize('state,entry', [('S', 'sleep'), ('D', 'd')])
def test_pool_groups_before_function_ranking(tmp_path, platform, prefix, group, state, entry):
    result, ledger, diff = compare(
        tmp_path, [(prefix + '123', 4, 3, 0, 100), (prefix + '456', 4, 3, 0, 100)],
        [(prefix + '789', 2, 1, 0, 100)], platform, state)
    row, = ledger['wait_rows'][entry]
    assert row['worker_key'] == row['display_thread_name'] == group
    assert {m['thread_name'] for m in row['members']} == {prefix + '123', prefix + '456'}
    assert row['impact_us'] == 8000
    fn, = row['functions']
    assert fn['load_us'] == 6000 and fn['calls'] == 2
    change, = diff['wait_rows'][entry]
    assert change['worker_key'] == group
    assert (change['target_us'], change['baseline_us'], change['impact_us']) == (8000, 2000, 6000)
    prior, = change['baseline_members']
    assert (prior['thread_name'], prior['thread_id']) == (prefix + '789', 200)
    work, = change['function_changes']
    assert (work['target_us'], work['baseline_us'], work['delta_us']) == (6000, 1000, 5000)
    assert {m['thread_id']: m['impact_us'] for m in work['member_contributions']} == {200: 3000, 201: 3000}
    assert [(m['thread_id'], m['impact_us']) for m in work['baseline_member_contributions']] == [(200, 1000)]
    for panel, expected in zip(projected(result), (6000, 5000)):
        label = 'lcom' if platform == 'harmony' else '类加载与链接'
        assert any(group in name and label in name and us == expected for name, us in panel.items())


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('names', [('Decode', 'Decode-2'), ('Decode-2', 'Decode')])
def test_plain_and_numbered_members_share_the_comparison_key(tmp_path, platform, names):
    _, ledger, diff = compare(
        tmp_path, [(name, 4, 3, 0, 100) for name in names],
        [('Decode', 9, 7, 0, 100)], platform)
    single, = ledger['wait_rows']['sleep']
    change, = diff['wait_rows']['sleep']
    assert single['worker_key'] == change['worker_key'] == 'Decode'
    assert single['impact_us'] == change['target_us'] == 8000
    assert (change['baseline_us'], change['impact_us']) == (9000, -1000)
    assert {m['thread_id']: m['thread_name'] for m in change['members']} == dict(enumerate(names, 200))
    assert [m['thread_id'] for m in change['baseline_members']] == [200]


def test_pool_number_inside_name_stays_distinct(tmp_path):
    _, ledger, diff = compare(
        tmp_path, [('pool-1-thread-1', 5, 4, 0, 100), ('pool-1-thread-2', 4, 2, 0, 100),
                   ('pool-2-thread-1', 3, 1, 0, 100)],
        [('pool-2-thread-3', 5, 4, 0, 100), ('pool-1-thread-9', 2, 1, 0, 100)])
    assert sorted(r['impact_us'] for r in ledger['wait_rows']['sleep']) == [3000, 9000]
    assert sorted((r['worker_key'], r['impact_us']) for r in diff['wait_rows']['sleep']) == [
        ('pool-1-thread', 7000), ('pool-2-thread', -2000)]


def test_numbered_blockers_do_not_cross_process_boundaries(tmp_path):
    _, ledger, diff = compare(
        tmp_path, [('Name-1', 5, 3, 2, 100), ('Name-2', 4, 2, 3, 300)],
        [('Name-8', 3, 1, 2, 300), ('Name-9', 2, 1, 1, 100)])
    for rows in (ledger['wait_rows']['sleep'], diff['wait_rows']['sleep']):
        assert len(rows) == 4
        for row in rows:
            assert {m['process_id'] for m in row['members']} == {row['process_id']}
    assert sorted((r['process_id'], r['impact_us']) for r in diff['wait_rows']['sleep']
                  if r['part'] == 'blocker_load') == [(100, 3000), (300, 1000)]


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_same_name_pool_stays_within_process_and_mechanism(tmp_path, platform):
    _, ledger, diff = compare(
        tmp_path, [('Queue', 5, 3, 2, 100), ('Queue', 4, 2, 3, 100), ('Queue', 3, 1, 2, 300)],
        [('Queue', 4, 1, 2, 300), ('Queue', 2, 1, 1, 100)], platform)
    delay = 'blocker_priority_inversion' if platform == 'aosp' else 'blocker_cpu_competition'
    for book, expected in [(ledger, [9000, 5000, 3000, 2000]), (diff, [7000, 4000, -1000, 0])]:
        rows = book['wait_rows']['sleep']
        assert len(rows) == 4
        by_key = {(r['process_id'], r['part']): r for r in rows}
        assert [by_key[pid, part]['impact_us'] for pid in (100, 300)
                for part in ('blocker_load', delay)] == expected
        for part in ('blocker_load', delay):
            assert {m['thread_id'] for m in by_key[100, part]['members']} == {200, 201}
            assert by_key[300, part]['thread_id'] == 202


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('state,entry', [('S', 'sleep'), ('D', 'd')])
@pytest.mark.parametrize('name,target,baseline', [
    ('Worker', [3, 3], [1]),  # Each call is below the single-frame threshold.
    ('RenderThread', [10], [2, 3]),
    ('business-defaul', [4, 6], [1, 2]),
])
def test_same_name_workers_compared_by_total(tmp_path, platform, state, entry, name, target, baseline):
    result, ledger, diff = compare(
        tmp_path, [(name, ms + 1, ms, 0, 100) for ms in target],
        [(name, ms + 1, ms, 0, 100) for ms in baseline], platform, state)
    row, = ledger['wait_rows'][entry]
    change, = diff['wait_rows'][entry]
    assert change['worker_key'] == name
    a, b = ((sum(side) + len(side)) * 1000 for side in (target, baseline))
    assert row['impact_us'] == a
    assert (change['target_us'], change['baseline_us'], change['impact_us']) == (a, b, a - b)
    for key, side in [('members', target), ('baseline_members', baseline)]:
        assert sorted((m['thread_id'], m['thread_name'], m['impact_us']) for m in change[key]) == [
            (tid, name, (ms + 1) * 1000) for tid, ms in enumerate(side, 200)]
    if len(target) > 1:
        assert row['members'] == change['members']
    else:
        assert 'members' not in row
    blockers = ledger['entry_blockers'][entry]
    assert {m['thread_id'] for m in blockers} == set(range(200, 200 + len(target)))
    assert all(m['wake_paths'][0][2][:2] == [100, m['thread_id']] for m in blockers)
    work, = change['function_changes']
    assert work['delta_us'] == (sum(target) - sum(baseline)) * 1000
    single, paired = projected(result)
    label = 'lcom' if platform == 'harmony' else '类加载与链接'
    assert [us for title, us in single.items() if label in title] == [sum(target) * 1000]
    assert [us for title, us in paired.items() if label in title] == [work['delta_us']]
    operands = issue_operands(ledger, {}, {'status': 'new_frame'})
    family = 'lcom' if platform == 'harmony' else 'art_class_definition'
    assert [o['target_us'] for o in operands if o['key'][-1] == family] == [sum(target) * 1000]


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('first,second', [('DecodePacket', 'lcom'), ('glDrawArrays', 'glDrawElements')])
def test_same_name_workers_pool_only_matching_functions(tmp_path, platform, first, second):
    a, b = tmp_path / 't.ftrace', tmp_path / 'b.ftrace'
    for path, duration, times in ((a, .08, (9, 3, 3)), (b, .03, (2, 1, 1))):
        workers(path, platform, duration, [('Queue', ms + 1, ms, 0, 100) for ms in times])
        # TID 200 handles both functions. TID 202 contributes only to the second.
        text = path.read_text(encoding='utf8').replace('Lcom/app/Request;', first, 1)
        if second != 'lcom':
            text = text.replace('Lcom/app/Request;', second)
        path.write_text(text.replace('Queue-201 ', 'Queue-200 ').replace('_pid=201 ', '_pid=200 '),
                        encoding='utf8')
    result = _native(tmp_path, a, b, config_overrides={'frame_platform': platform})
    frame = next(f for f in result['findings'] if f.get('side') == 'target' and f['metric_kind'] == 'jank')
    row, = frame['frame_attribution']['wait_rows']['sleep']
    change, = frame['frame_attribution_difference']['wait_rows']['sleep']

    def shares(node, field):
        return sorted((m['thread_id'], m['thread_name'], m['incarnation'], m['impact_us']) for m in node[field])

    single, paired = row['functions'], change['function_changes']
    if second == 'lcom' and platform != 'harmony':
        second = 'art_class_definition'
    if second != 'glDrawElements':
        assert sorted((m['thread_id'], f['name'], f['load_us'])
                      for m in row['members'] for f in m['functions']) == [
            (200, first, 9000), (200, second, 3000), (202, second, 3000)]
    for parent, functions, field, x, y in [
        (row, single, 'member_contributions', 9000, 3000),
        (change, paired, 'member_contributions', 9000, 3000),
        (change, paired, 'baseline_member_contributions', 2000, 1000),
    ]:
        if second == 'glDrawElements':
            family, = functions
            assert shares(family, field) == [(200, 'Queue', 1, x + y), (202, 'Queue', 1, y)]
            assert family['load_label'] == '图形接口' and 'load_parts' not in family
            side = '' if parent is row else 'baseline_' if field.startswith('baseline_') else 'target_'
            assert sorted((m['name'], tid, load) for m in family[side + 'load_members']
                          for _, tid, _, load in m['call_details']) == [
                (first, 200, x), (second, 200, y), (second, 202, y)]
        else:
            assert {fn['name']: shares(fn, field) for fn in functions} == {
                first: [(200, 'Queue', 1, x)],
                second: [(200, 'Queue', 1, y), (202, 'Queue', 1, y)]}
        assert shares(parent['load_remainders']['blocker'], field) == [
            (200, 'Queue', 1, 2000), (202, 'Queue', 1, 1000)]
    if second == 'glDrawElements':
        assert (single[0]['calls'], single[0]['load_us']) == (3, 15000)
        assert (paired[0]['target_us'], paired[0]['baseline_us'], paired[0]['delta_us']) == (15000, 4000, 11000)
        for panel, expected in zip(projected(result), (15000, 11000)):
            assert [(us, '图形接口' in title) for title, us in panel.items() if 'Queue' in title] == [(expected, True)]
        return
    assert sorted((f['name'], f['calls'], f['load_us']) for f in single) == [
        (first, 1, 9000), (second, 2, 6000)]
    assert sorted((f['name'], f['target_us'], f['baseline_us'], f['delta_us']) for f in paired) == [
        (first, 9000, 2000, 7000), (second, 6000, 2000, 4000)]
    second_label = '类加载与链接' if second == 'art_class_definition' else second
    for panel, expected in zip(projected(result), ([9000, 6000], [7000, 4000])):
        assert [us for title, us in panel.items() if 'Queue' in title] == expected
        assert all(any(fn in title and us == value for title, us in panel.items())
                   for fn, value in zip((first, second_label), expected))


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_unnumbered_blocker_keeps_its_existing_identity(tmp_path, platform):
    _, ledger, diff = compare(tmp_path, [('Worker', 8, 6, 0, 100)], [('Worker', 3, 1, 0, 100)], platform)
    row, = ledger['wait_rows']['sleep']
    assert row['thread_name'] == 'Worker' and 'members' not in row
    change, = diff['wait_rows']['sleep']
    assert change['worker_key'] == 'Worker' and change['impact_us'] == 5000
    assert 'members' not in change and 'baseline_members' not in change


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_missing_process_name_does_not_turn_a_peer_into_an_addition(tmp_path, platform):
    _, ledger, diff = compare(tmp_path,
        [('Upload-1', 8, 6, 0, 100), ('Decode-2', 4, 2, 0, 100)],
        [('Upload-9', 3, 2, 0, 999)], platform)
    assert len(ledger['wait_rows']['sleep']) == 2
    remaining, = diff['wait_rows']['sleep']
    assert remaining['worker_key'] == 'Decode' and remaining['impact_us'] == 4000


@pytest.mark.parametrize('names', [('#tp-fixed-1138', '#tp-fixed-1142'), ('binder:100_1', 'binder:100_2')])
def test_baseline_only_pool_has_no_target_members(tmp_path, names):
    _, _, diff = compare(tmp_path, [('Decode-2', 8, 6, 0, 100)],
                         [(name, 3, 2, 0, 100) for name in names])
    prior, = [r for r in diff['wait_rows']['sleep'] if not r['target_us']]
    assert (prior['baseline_us'], prior['impact_us']) == (6000, -6000)
    assert 'members' not in prior
    assert {m['thread_name'] for m in prior['baseline_members']} == set(names)
    fn, = prior['function_changes']
    assert 'member_contributions' not in fn
    assert {m['thread_name'] for m in fn['baseline_member_contributions']} == set(names)


@pytest.mark.parametrize('split', [False, True])
def test_operation_keeps_distinct_worker_function_paths(split):
    functions = []
    for path, load in [('A', 4000), ('B', 3000)]:
        item = dict(name='Decode', load_us=load)
        fn = dict(name='graphics_api_work', load_parts=[item]) if split else item
        functions.append(dict(fn, role='blocker', path=path))
    worker = dict(role='main', waiter='UI', process_name='app', thread_name='Queue',
                  part='blocker_load', functions=functions, load_remainders={'blocker': {'load_us': 0}})
    operands = issue_operands({'wait_rows': {'sleep': [worker]}}, {}, {'status': 'new_frame'})
    assert [(o['key'][-2:], o['target_us']) for o in operands if o['target_us']] == [
        (['Decode', 'A'], 4000), (['Decode', 'B'], 3000)]
