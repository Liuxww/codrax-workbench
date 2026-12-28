"""Named blocker relationships through the actual native frame and comparison entry points."""
import pytest

from perfsage.vnext.operation_behavior_report import issue_operands
from test_native_frame_difference import _native, trace
from test_native_load_groups import projected


def workers(path, platform, duration, rows, state='S'):
    switches, points = [], []
    start = 1.002
    for i, (name, ms, work, delay, pid) in enumerate(rows):
        tid = 200 + i
        end = start + (ms + delay) / 1000
        switches.append((start, 100, tid, state, 80 if delay else 120))
        if state == 'D':
            points.append((start + .00005, 'sched_blocked_reason: pid=100 io_wait=0 caller=wait_for_completion'))
        if delay:
            switches.extend([(start + .001, tid, 300, 'R+', 120),
                             (start + .001 + delay/1000, 300, tid, 'S', 90)])
        if work:
            points.extend([(start + .0001, f'print: B|{pid}|Lcom/app/Request;', tid),
                           (start + .0001 + work/1000, 'print: E', tid)])
        switches.append((end, tid, 100, 'S', 120))
        start = end + .001
    trace(path, duration=duration, platform=platform, switches=switches, points=points,
          frequency=[(.9, 2000), (1.12, 2000)])
    raw = path.read_text(encoding='utf8')
    for tid, (name, _, _, _, pid) in enumerate(rows, 200):
        raw = raw.replace(f'Worker-{tid} (100)', f'{name}-{tid} ({pid})')
        for side in ('prev', 'next'):
            raw = raw.replace(f'Worker {side}_pid={tid}', f'{name} {side}_pid={tid}')
    path.write_text(raw, encoding='utf8')


def compare(tmp_path, target, baseline=(), platform='aosp', state='S'):
    a, b = tmp_path / 't.ftrace', tmp_path / 'b.ftrace'
    workers(a, platform, .08, target, state)
    workers(b, platform, .03, baseline, state)
    result = _native(tmp_path, a, b, config_overrides={'frame_platform': platform})
    finding = next(f for f in result['findings'] if f.get('side') == 'target' and f['metric_kind'] == 'jank')
    return result, finding['frame_attribution'], finding['frame_attribution_difference']


@pytest.mark.parametrize('platform', ['harmony', 'aosp', 'guest'])
@pytest.mark.parametrize('state,entry', [('S', 'sleep'), ('D', 'd')])
def test_group_without_function_points(tmp_path, platform, state, entry):
    result, ledger, diff = compare(tmp_path, [('image-loader-0', 3, 0, 0, 100),
                                            ('image-loader-1', 3, 0, 0, 100)],
                                   [('image-loader-9', 1, 0, 0, 100)], platform, state)
    row, = ledger['wait_rows'][entry]
    assert len(ledger['entry_blockers'][entry]) == 2
    assert row['impact_us'] == 6000 and row['functions'] == []
    assert row['display_thread_name'] == '图片处理线程（image-loader-0）'
    assert {m['thread_id'] for m in row['members']} == {200, 201}
    change, = diff['wait_rows'][entry]
    assert (change['target_us'], change['baseline_us'], change['impact_us']) == (6000, 1000, 5000)
    for panel, expected in zip(projected(result), (6000, 5000)):
        assert any('被图片处理线程（image-loader-0）阻塞' in title and value == expected
                   for title, value in panel.items())


def test_network_selects_representative_by_cause_and_signed_increase(tmp_path):
    result, ledger, diff = compare(tmp_path,
        [('TTNet-Fg-W', 16, 10, 0, 100), ('OkHttp', 12, 9, 0, 100)],
        [('OkHttp', 4, 1, 0, 100), ('TTNet-Fg-W', 12, 9, 0, 100)])
    row, = ledger['wait_rows']['sleep']
    assert row['impact_us'] == 28000
    assert row['functions'][0]['load_us'] == 19000
    change, = diff['wait_rows']['sleep']
    assert change['worker_key'] == row['worker_key']
    assert change['impact_us'] == 12000
    single, paired = projected(result)
    assert single['同步等待·主线程被网络线程（TTNet-Fg-W）阻塞，类加载与链接高负载'] == 19000
    assert any('被网络线程（OkHttp）阻塞，类加载与链接负载增加' in n and t == 9000 for n,t in paired.items())
    fn, = [o for o in issue_operands(ledger, {}, diff) if o['key'][-1]=='art_class_definition']
    assert '主线程被网络线程（OkHttp）' in fn['title']
    assert fn['key'][-3] == row['worker_key']


def test_priority_groups_independently_of_load(tmp_path):
    result, ledger, diff = compare(tmp_path,
        [('TTNet-Fg-W', 9, 0, 3, 100), ('NetworkWorker', 3, 0, 7, 100)],
        [('OkHttp', 3, 0, 2, 100)])
    rows = {r['part']:r for r in ledger['wait_rows']['sleep']}
    assert rows['blocker_load']['display_thread_name'] == '网络线程（TTNet-Fg-W）'
    inv = rows['blocker_priority_inversion']
    assert inv['impact_us'] == 10000
    assert {p['blocker_tid'] for p in inv['priority_pairs']} == {200,201}
    for panel, t in zip(projected(result),(10000,8000)):
        assert any('网络线程（NetworkWorker）阻塞，优先级反转' in n and us == t for n,us in panel.items())


@pytest.mark.parametrize('a,b,pid', [
    ('image-loader-0','image-loader-1',101), ('Dns_1_12','Dns_1_13',100),
    ('OS_FFRT_5_1','OS_FFRT_5_2',100), ('Worker','Worker',101),
    ('RenderThread','RenderThread',101), ('business-defaul','business-defaul',101),
    ('image-loader-1','TTNet-Fg-W',100)])
def test_unrelated_workers_stay_separate(tmp_path,a,b,pid):
    _, ledger, _ = compare(tmp_path, [(a, 8, 6, 0, 100),(b, 8, 6, 0, pid)])
    assert [r['impact_us'] for r in ledger['wait_rows']['sleep']] == [8000,8000]
    assert all('members' not in r for r in ledger['wait_rows']['sleep'])
    operands = issue_operands(ledger, {}, {'status': 'new_frame'})
    assert sorted(x['target_us'] for x in operands if x['key'][-1] == 'art_class_definition') == [6000, 6000]


def test_choose_member_for_each_function_and_remainder(tmp_path):
    result, ledger, diff = compare(tmp_path,
        [('TTNet-Fg-W', 20, 2, 0, 100), ('OkHttp', 14, 12, 0, 100)],
        [('TTNet-Fg-W', 3, 1, 0, 100)])
    row, = ledger['wait_rows']['sleep']
    assert row['representative_tid'] == 200
    assert row['functions'][0]['representative_tid'] == 201
    assert row['load_remainders']['blocker']['representative_tid'] == 200
    change, = diff['wait_rows']['sleep']
    assert change['function_changes'][0]['representative_basis'] == 'target'
    for panel in projected(result):
        assert any('网络线程（OkHttp）阻塞，类加载与链接' in title for title in panel)
        assert any('网络线程（TTNet-Fg-W）阻塞，未知CPU' in title for title in panel)
    fn, = [o for o in issue_operands(ledger, {}, diff) if o['key'][-1] == 'art_class_definition']
    assert '网络线程（OkHttp）' in fn['title']


def test_singleton_keeps_name_when_baseline_is_grouped(tmp_path):
    result, ledger, diff = compare(tmp_path, [('image-loader-5', 22, 18, 0, 100)],
        [('image-loader-0', 4, 2, 0, 100), ('image-loader-1', 4, 3, 0, 100)])
    row, = ledger['wait_rows']['sleep']
    assert 'members' not in row
    change, = diff['wait_rows']['sleep']
    assert change['impact_us'] == 14000 and len(change['baseline_members']) == 2
    single, paired = projected(result)
    assert any('被image-loader-5阻塞，类加载与链接' in title for title in single)
    assert any('被图片处理线程（image-loader-5）阻塞，类加载与链接' in title for title in paired)


def test_grouped_graphics_uses_distinct_members_for_parts(tmp_path):
    a, b = tmp_path / 't.ftrace', tmp_path / 'b.ftrace'
    for path, duration, times in ((a, .08, (9, 7)), (b, .03, (2, 1))):
        workers(path, 'aosp', duration, [('ShaderCompiler-0', times[0]+1, times[0], 0, 100),
                                          ('ShaderCompiler-1', times[1]+1, times[1], 0, 100)])
        data = path.read_text(encoding='utf8').replace('Lcom/app/Request;', 'glDrawArrays', 1)
        path.write_text(data.replace('Lcom/app/Request;', 'glDrawElements'), encoding='utf8')
    single, paired = projected(_native(tmp_path, a, b, config_overrides={'frame_platform': 'aosp'}))
    for panel, times in ((single, (9000, 7000)), (paired, (7000, 6000))):
        for i, name in enumerate(('glDrawArrays', 'glDrawElements')):
            assert any(f'图形编译线程（ShaderCompiler-{i}）阻塞，{name}' in title
                       and us == times[i] for title, us in panel.items())
