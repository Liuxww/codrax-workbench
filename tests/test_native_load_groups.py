"""Exercise native exclusive accounting and the shared report projection together."""
import json

import pytest
import quickjs

from perfsage.vnext.ledger_overview import _projection_source
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.operation_behavior_report import issue_deltas, issue_operands
from test_native_frame_difference import pair


def frame(platform, names, durations, length):
    return dict(platform=platform, duration=length, work=[
        (1.002 + i * .011, 1.002 + i * .011 + ms / 1000, name)
        for i, (name, ms) in enumerate(zip(names, durations))
    ])


def projected(result):
    card = adapt(result)['frame']['items'][0]
    show = quickjs.Context().eval(_projection_source() + """
        (s => {
          const card = JSON.parse(s);
          return JSON.stringify([frameAttributionRows(card.target),displayedFrameRows(card)]
            .map(rows => rows.map(row => [row.root_cause,row.impact_us])));
        })""")
    return [dict(rows) for rows in json.loads(show(json.dumps(card)))]


@pytest.mark.parametrize('platform,names,title', [
    ('guest', ['Lcom/app/A;', 'lcom/app/B;', 'LCom/app/C;'], 'lcom'),
    ('aosp', ['LX/a;', 'lx/b;', 'Lx/c;'], 'lx'),
    ('guest', ['Load/Item101', 'Load/Item102', 'Load/Item103'], 'Load/Item'),
    ('aosp', ['MediaCodec::configure', 'OMXNodeInstance::emptyBuffer', 'CCodec::queue'], '音视频编解码'),
    ('guest', ['glDrawArrays', 'glDrawElements', 'vkQueueSubmit2'], '图形接口'),
    ('guest', ['requestBuffer', 'flushBuffer', 'AHardwareBuffer_allocate'], '图形缓冲区处理'),
    ('aosp', ['doDecode', 'OH_ImageDecoder_DecodeToPixelmap', 'SkCodec::getPixels'], '图片解码'),
    ('aosp', ['texImage', 'texture_upload', 'HardwareBitmapUploader::upload'], '纹理上传'),
    ('harmony', ['H:OH_AudioRenderer_Start', 'H:OH_AudioCapturer_Read',
                 'H:OH_AudioStreamBuilder_Create'], '音频处理'),
    ('harmony', ['H:CustomNode:BuildItem[A]', 'H:Builder:BuildLazyItem', 'H:Build'], 'UI组件构建'),
    ('aosp', ['ProcessMarkStack', 'ScanImmuneSpaces', 'VisitConcurrentRoots'], 'GC'),
])
def test_small_calls_enter_once_before_ranking(tmp_path, platform, names, title):
    result, finding = pair(tmp_path, frame(platform, names, [3, 3, 3], .08),
                           frame(platform, names, [1, 1, 1], .04))
    book = finding['frame_attribution']
    row, = [x for x in book['functions'] if x['load_us'] == 9000]
    assert row['calls'] == len(set(row['execution_call_indices'])) == 3
    assert sum(r - l for l, r in row['execution_windows_us']) == row['running_us'] == 9000
    assert sum(book['totals_us'].values()) == book['duration_us']
    change, = [x for x in finding['frame_attribution_difference']['function_changes']
               if x['name'] == row['name']]
    assert (change['target_us'], change['baseline_us'], change['delta_us']) == (9000, 3000, 6000)
    single, paired = projected(result)
    assert single['高负载·' + title] == 9000
    assert paired['高负载·' + title + '负载增加'] == 6000
    if title in ('lcom', 'lx'):
        assert {m['name'] for m in row['load_members']} == set(names)


def worker_frame(platform, names, ms, duration, state='S'):
    points = []
    for i, name in enumerate(names):
        start = 1.005 + i * .004
        points.extend([(start, 'print: B|100|' + name, 200),
                       (start + ms / 1000, 'print: E', 200)])
    return dict(platform=platform, duration=duration, points=points,
                switches=[(1.004, 100, 200, state, 120), (1.014 + ms / 1000, 200, 100, 'S', 120)])


@pytest.mark.parametrize('platform,names,title', [
    ('guest', ['Lcom/a;', 'lcom/b;', 'LCom/c;'], 'lcom'),
    ('aosp', ['doDecode', 'SkCodec::getPixels', 'OH_ImageDecoder_DecodeToPixelmap'], '图片解码'),
    ('harmony', ['H:OH_AudioRenderer_Start', 'H:OH_AudioCapturer_Read',
                 'H:OH_AudioStreamBuilder_Create'], '音频处理'),
])
def test_worker_uses_shared_groups_and_signed_deltas(tmp_path, platform, names, title):
    result, finding = pair(tmp_path, worker_frame(platform, names, 3, .08),
                           worker_frame(platform, names, 1, .04))
    book = finding['frame_attribution']
    row, = [r for r in book['wait_rows']['sleep'] if r['part'] == 'blocker_load']
    group, = row['functions']
    assert group['thread_id'] == 200 and group['role'] == 'blocker'
    assert group['load_label'] == title
    assert (group['calls'], group['load_us'], row['impact_us']) == (3, 9000, 13000)
    assert len(group['load_members']) == len(set(group['execution_call_indices'])) == 3
    assert row['other_functions'][0]['function_name'] == title
    diff = finding['frame_attribution_difference']
    delta, = [r for r in diff['wait_rows']['sleep'] if r['part'] == 'blocker_load']
    change, = delta['function_changes']
    assert (change['target_us'], change['baseline_us'], change['delta_us']) == (9000, 3000, 6000)
    assert delta['impact_us'] == 2000
    single, paired = projected(result)
    assert any(name.endswith('被Worker阻塞，' + title + '高负载') and us == 9000 for name, us in single.items())
    assert any(name.endswith('被Worker阻塞，' + title + '负载增加') and us == 6000 for name, us in paired.items())
    assert delta['load_remainders']['blocker']['delta_us'] == -4000


def test_worker_sparse_load_and_named_work_rank_separately(tmp_path):
    def spec(length, end, name, ms):
        return dict(duration=length, switches=[(1.002, 100, 200, 'S', 120), (end, 200, 100, 'S', 120)],
                    points=[(1.003, 'print: B|100|' + name, 200), (1.003 + ms/1000, 'print: E', 200)])
    result, finding = pair(tmp_path, spec(.120, 1.064, 'Lcom/a;', 8), spec(.04, 1.024, 'Lcom/b;', 1))
    row, = finding['frame_attribution']['wait_rows']['sleep']
    assert 'work_specialty' not in row and 'work_label' not in row
    assert row['load_remainders']['blocker']['load_us'] == 54000
    delta = finding['frame_attribution_difference']
    operands = issue_operands(finding['frame_attribution'], {}, delta)
    wait = {o['key'][-1]: o for o in operands if o['key'][0] == 'sleep'}
    assert set(wait) == {'lcom', 'unknown_cpu_execution'}
    assert wait['lcom']['title'].endswith('被Worker阻塞，lcom高负载')
    assert wait['unknown_cpu_execution']['title'].endswith('未知CPU执行耗时(函数覆盖不足)')
    assert (wait['lcom']['target_us'], wait['lcom']['baseline_us']) == (8000, 1000)
    assert sum(o['target_us'] - o['baseline_us'] for o in wait.values()) == 40000
    heads = adapt(result)['frame']['items'][0]['ledger_heads']
    assert {k[-1] for k in heads['difference_keys'] if k[0] == 'sleep'} == set(wait)
    single, paired = projected(result)
    for panel, unknown, named in [(single, 54000, 8000), (paired, 33000, 7000)]:
        shown = [(k, v) for k, v in panel.items() if '被Worker阻塞' in k]
        assert len(shown) == 2
        assert '未知CPU执行耗时(函数覆盖不足)' in shown[0][0] and shown[0][1] == unknown
        assert 'lcom' in shown[1][0] and shown[1][1] == named


@pytest.mark.parametrize('us', [3999, 4000])
def test_worker_uses_frame_threshold_and_strict_sparse_boundary(tmp_path, us):
    def spec(duration, name, length):
        return dict(duration=duration, switches=[(1.002, 100, 200, 'S', 120), (1.010, 200, 100, 'S', 120)],
                    points=[(1.003, 'print: B|100|' + name, 200), (1.003 + length/1e6, 'print: E', 200)])
    result, finding = pair(tmp_path, spec(.08, 'Lcom/a;', us), spec(.04, 'glCompileShader', 4000))
    worker, = finding['frame_attribution']['wait_rows']['sleep']
    rest = worker['load_remainders']['blocker']
    assert rest['load_us'] == 8000 - us
    assert ('root_cause_id' in rest) == (us < 4000)
    single, paired = projected(result)
    # The single frame is 80 ms, the positive difference only 40 ms.
    assert [v for k, v in single.items() if '被Worker阻塞，lcom' in k] == ([4000] if us == 4000 else [])
    assert [v for k, v in paired.items() if '被Worker阻塞，lcom' in k] == [us]
    assert [v for k, v in single.items() if '被Worker阻塞，未知CPU' in k] == ([4001] if us < 4000 else [])


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('unknown_us', [15999, 16000])
def test_worker_unknown_threshold_with_another_load(tmp_path, platform, unknown_us):
    target = dict(platform=platform, duration=.08,
                  switches=[(1.002, 100, 200, 'S', 120), (1.010 + unknown_us/1e6, 200, 100, 'S', 120)],
                  points=[(1.003, 'print: B|100|Lcom/a;', 200), (1.011, 'print: E', 200)])
    result, finding = pair(tmp_path, target, dict(platform=platform, duration=.04))
    worker, = finding['frame_attribution']['wait_rows']['sleep']
    assert worker['load_remainders']['blocker']['load_us'] == unknown_us
    heads = adapt(result)['frame']['items'][0]['ledger_heads']
    for key in ('single_keys', 'qualified_keys'):
        wait = {k[-1] for k in heads[key] if k[0] == 'sleep'}
        assert wait == ({'lcom', 'unknown_cpu_execution'} if unknown_us == 16000 else {'lcom'})
    single, _ = projected(result)
    assert [v for k, v in single.items() if '被Worker阻塞，未知CPU' in k] == ([16000] if unknown_us == 16000 else [])


def test_worker_zero_net_does_not_hide_regression(tmp_path):
    def spec(duration, a, b):
        return dict(duration=duration, switches=[(1.002, 100, 200, 'S', 120), (1.032, 200, 100, 'S', 120)],
                    points=[(1.003, 'print: B|100|glCompileShader', 200), (1.003+a/1000, 'print: E', 200),
                            (1.017, 'print: B|100|Lcom/a;', 200), (1.017+b/1000, 'print: E', 200)])
    result, f = pair(tmp_path, spec(.08, 12, 2), spec(.04, 2, 12))
    row, = f['frame_attribution_difference']['wait_rows']['sleep']
    assert row['impact_us'] == 0
    assert sorted(c['delta_us'] for c in row['function_changes']) == [-10000, 10000]
    paired = projected(result)[1]
    assert any(title.endswith('被Worker阻塞，Shader编译负载增加') and us == 10000 for title, us in paired.items())
    assert not any('lcom' in title for title in paired)


def test_worker_comparison_uses_full_baseline_before_ranking(tmp_path):
    def spec(duration, ms):
        points = []
        for i, name in enumerate(['Alpha', 'Beta', 'Gamma', 'Delta', 'Epsilon', 'Lcom/app/A;']):
            a = 1.005 + i * .003
            points.extend([(a, 'print: B|100|' + name, 200),
                           (a + (ms if i == 5 else 2) / 1000, 'print: E', 200)])
        return dict(duration=duration, points=points,
                    switches=[(1.004, 100, 200, 'S', 120), (1.021 + ms / 1000, 200, 100, 'S', 120)])
    result, f = pair(tmp_path, spec(.08, 12), spec(.04, 1))
    worker, = f['frame_attribution_difference']['wait_rows']['sleep']
    assert len(worker['function_changes']) == 6
    assert worker['function_changes'][0]['delta_us'] == worker['impact_us'] == 11000
    for side, ms in [('baseline', 1.0), ('target', 12.0)]:
        first = worker[side + '_other_functions'][0]
        assert (first['function_name'], first['running_time']) == ('lcom', ms)
    assert any('被Worker阻塞，lcom' in name and us == 11000 for name, us in projected(result)[1].items())


def test_worker_clips_disjoint_running_and_keeps_one_source_call(tmp_path):
    target = dict(duration=.08, switches=[
        (1.005, 100, 200, 'S', 120), (1.015, 200, 100, 'R', 120),
        (1.020, 100, 200, 'S', 120), (1.030, 200, 100, 'S', 120)],
        points=[(1.002, 'print: B|100|glCompileShader', 200),
                (1.006, 'print: B|100|Lcom/inner;', 200), (1.014, 'print: E', 200),
                (1.032, 'print: E', 200)])
    _, f = pair(tmp_path, target, worker_frame('aosp', [], 1, .04))
    row, = f['frame_attribution']['wait_rows']['sleep']
    group, = row['functions']
    assert group['specialty'] == 'shader_compile'
    assert group['calls'] == group['clipped_calls'] == 1
    assert group['execution_windows_us'] == [[1005000, 1015000], [1020000, 1030000]]
    assert group['load_us'] == row['impact_us'] == 20000
    delta, = f['frame_attribution_difference']['wait_rows']['sleep']
    assert not delta['function_changes'] and 'work_specialty' not in delta


@pytest.mark.parametrize('entry', ['sleep', 'd', 'lock'])
def test_worker_parts_preserve_both_operands_and_wait_total(tmp_path, entry):
    def spec(duration, lengths):
        end = 1.004 + sum(lengths)/1000 + .003
        points = []
        a = 1.005
        for ms, name in zip(lengths, ['glDrawArrays', 'glDrawElements', 'vkQueueSubmit2']):
            points.extend([(a, 'print: B|100|' + name, 200), (a + ms/1000, 'print: E', 200)])
            a += ms/1000 + .0001
        work = [(1.003, end + .001, 'Lock contention on InternTable lock (owner tid: 200)')] if entry == 'lock' else []
        if entry == 'd':
            points.append((1.0041, 'sched_blocked_reason: pid=100 io_wait=0 caller=wait_for_completion'))
        return dict(duration=duration, work=work, points=points, frequency=[(.9, 2000), (1.12, 2000)],
                    switches=[(1.004, 100, 200, 'D' if entry == 'd' else 'S', 120),
                              (end, 200, 100, 'S', 120)])
    _, f = pair(tmp_path, spec(.08, [9, 3, 3]), spec(.04, [1, 4, 4]))
    book, diff = f['frame_attribution'], f['frame_attribution_difference']
    if entry == 'lock':
        row = book['lock_groups'][0]['leader']
        delta, = diff['lock_changes']
    else:
        row, = [r for r in book['wait_rows'][entry] if r['part'] == 'blocker_load']
        delta, = [r for r in diff['wait_rows'][entry] if r['part'] == 'blocker_load']
    assert [r['function_name'] for r in row['other_functions']] == ['glDrawArrays', '其他图形接口']
    assert [r['cpu_load'] for r in row['other_functions']] == [9, 6]
    assert [r['running_time'] for r in delta['baseline_other_functions']] == [1, 8]
    assert [r['cpu_load'] for r in delta['target_other_functions']] == [9, 6]
    change, = delta['function_changes']
    assert sorted(r['delta_us'] for r in change['load_parts']) == [-2000, 8000]
    assert change['delta_us'] == 6000


def test_worker_delegation_does_not_duplicate_nested_load(tmp_path):
    _, f = pair(tmp_path, dict(duration=.08, switches=[
        (1.005, 100, 200, 'S', 120), (1.010, 200, 300, 'S', 120),
        (1.022, 300, 200, 'S', 120), (1.035, 200, 100, 'S', 120)],
        points=[(1.003, 'print: B|100|Lcom/parent;', 200), (1.036, 'print: E', 200),
                (1.010, 'print: B|100|Lcom/child;', 300), (1.022, 'print: E', 300),
                (1.02199, 'sched_wakeup: comm=Worker pid=200 prio=120 success=1 target_cpu=0', 300)]),
        dict(duration=.04))
    workers = {w['thread_id']: w for w in f['frame_attribution']['wait_rows']['sleep']
               if w['part'] == 'blocker_load'}
    assert workers[200]['delegated_us'] == 11990
    for tid, us in [(200, 18000), (300, 11990)]:
        fn, = workers[tid]['functions']
        assert fn['thread_id'] == tid and fn['calls'] == 1
        assert fn['load_us'] == workers[tid]['impact_us'] == us


def test_specific_and_remaining_work_are_disjoint(tmp_path):
    names = ['glDrawArrays', 'glDrawElements', 'vkQueueSubmit2']
    result, finding = pair(tmp_path, frame('aosp', names, [9, 3, 3], .08),
                           frame('aosp', names, [1, 1, 1], .04))
    target = finding['frame_attribution']
    diff = finding['frame_attribution_difference']
    group, = [r for r in target['functions'] if 'load_parts' in r]
    assert sum(r['load_us'] for r in group['load_parts']) == group['load_us'] == 15000
    assert group['execution_member_names'] == names
    single, paired = projected(result)
    assert single['高负载·glDrawArrays'] == 9000
    assert single['高负载·其他图形接口'] == 6000
    assert '高负载·图形接口' not in single
    assert paired['高负载·glDrawArrays负载增加'] == 8000
    assert paired['高负载·其他图形接口负载增加'] == 4000
    assert sum(v[-1] for v in issue_deltas(diff, False) if v[0] == 'load') == 12000
    operands = issue_operands(target, {}, diff)
    assert sum(x['target_us']-x['baseline_us'] for x in operands if x['key'][0]=='load') == 12000


def test_signed_offsets_do_not_disappear(tmp_path):
    names = ['glDrawArrays', 'glDrawElements', 'vkQueueSubmit2']
    _, finding = pair(tmp_path, frame('aosp', names, [9, 1, 1], .08),
                      frame('aosp', names, [1, 5, 4], .04))
    change, = [x for x in finding['frame_attribution_difference']['function_changes'] if 'load_parts' in x]
    assert sorted(p['delta_us'] for p in change['load_parts']) == [-7000, 8000]
    assert change['delta_us'] == 1000


def test_ordinary_stage_changes_and_nested_ownership(tmp_path):
    def spec(duration, stages):
        work = []
        for i, stage in enumerate(stages):
            start = 1.002 + i * .006
            work.extend([(start, start + .0032, stage), (start+.0001, start+.0031, 'RefreshItem')])
        return dict(platform='aosp', duration=duration, work=work)
    result, f = pair(tmp_path, spec(.08, ['BusinessLayout','BusinessDraw','BusinessUpload']),
                     spec(.04, ['BusinessDraw']))
    item, = [x for x in f['frame_attribution']['functions'] if x['name'] == 'RefreshItem']
    assert sum(item['stage_load_us'].values()) == item['load_us'] == 9000
    assert projected(result)[1]['高负载·RefreshItem负载增加'] == 6000
    _, f = pair(tmp_path, spec(.08, ['measure','layout','draw']), spec(.04, ['draw']))
    assert not any(x['name']=='RefreshItem' for x in f['frame_attribution']['functions'])
    assert sum(x.get('exclusive_leaves_us', {}).get('RefreshItem', 0)
               for x in f['frame_attribution']['functions']) == 9000
