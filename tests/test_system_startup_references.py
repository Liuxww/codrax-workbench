"""System splash callbacks are summary references, never application frames."""
import pytest

from perfsage import native_unit
from perfsage.vnext.operation_behavior_report import system_startup_notes
from perfsage.vnext.operation_ledger import render_sections
from perfsage.vnext.operation_radar import align_operation_events
from perfsage.vnext.summary_sources import SummarySourceInputs


def capture(tmp_path, side, platform, *, package='org.example.reader', repeated=False,
            surface=True, worker='ll.splashscreen', window='reader'):
    path = tmp_path / f'{side}.ftrace'
    tid, frame = (501, 71) if side == 'target' else (601, 81)
    events = []

    def marker(us, body):
        events.append(f'{worker}-{tid} (  300) [000] .... 1.{us:06d}: tracing_mark_write: {body}\n')

    marker(100, f'B|300|Choreographer#doFrame {frame}')
    marker(200, f'B|300|VRI[{window}]-relayoutWindow#first=true/vis=false')
    marker(300, 'E')
    if repeated:
        marker(320, f'B|300|VRI[{window}]-relayoutWindow#first=true/vis=false')
        marker(350, 'E')
    if surface:
        marker(400, f'B|300|DrawFrames setSurfaceName Splash Screen {package}')
        marker(450, 'E')
    marker(45100 if side == 'target' else 5100, 'E')
    marker(50000, f'B|300|Choreographer#doFrame {frame+1}')
    marker(50050, 'B|300|animation')
    marker(50100, 'E')
    marker(52000, 'E')
    marker(60000, f'B|300|Choreographer#doFrame {frame+2}')
    marker(60100, f'B|300|VRI[{window}]-relayoutWindow#first=false/vis=true')
    marker(60200, 'E')
    marker(63000, 'E')
    path.write_text(''.join(events), encoding='utf8')
    return dict(source_id=side, side=side, path=str(path), platform=platform,
                status='observed', format='text_ftrace')


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
def test_startup_references_share_summary_windows_and_keep_counts(tmp_path, platform):
    sources = [capture(tmp_path, side, platform) for side in ('target','baseline')]
    inputs = SummarySourceInputs(tmp_path, dict(sources=sources, config={}))
    bounds = {x['side']:(1_000_000_000,1_063_000_000) for x in sources}
    saved = {}
    with inputs.cached():
        for sid, (start, end) in bounds.items():
            items = inputs.operation_behavior_batch(sid, [
                dict(id='whole', start_ns=start, end_ns=end),
                dict(id='partial', start_ns=start, end_ns=start+1_000_000)], lambda:None)
            assert 'system_startup' not in items['partial']
            saved[sid, start, end] = items['whole']
        behavior = align_operation_events(inputs, 'target', 'baseline', bounds, 'org.example.reader',
                                          lambda:None, behavior=True, behavior_receipts=saved)
    assert not behavior['segments'] and not behavior['matched_events']
    if platform == 'harmony':
        assert 'system_startup_references' not in behavior
        return
    if platform == 'guest':
        assert all(x['host_guest_association']=='unverified' for x in behavior['captures'])
    first, visibility = behavior['system_startup_references']
    assert first['status']=='reference_only' and first['phase']=='first_layout'
    assert first['target']['source_id']=='target' and first['baseline']['thread_id']==601
    assert first['target']['frame_id']==71 and first['baseline']['frame_id']==81
    assert first['target']['end_ns']==1_045_100_000
    assert first['baseline']['end_ns']==1_005_100_000
    assert visibility['phase']=='visibility_change' and visibility['baseline']['frame_id']==83
    execution = dict(execution_id='e1', counts=dict(target=0,baseline=0), behavior=behavior,
                     status='unverified', reason='operation_trace_coverage',
                     source_ids=dict(target=[],baseline=[]))
    flow = dict(basis='operation_behavior/1', windows={}, executions=[execution])
    _, details = render_sections(operation=dict(target_count=0,baseline_count=0,
        count_comparison_available=True), execution_flow=flow)
    assert '仅供参考' in details and '系统启动画面首次布局' in details
    assert '45.00 ms' in details and '5.00 ms' in details
    assert execution['counts']==dict(target=0,baseline=0)
    assert not list(system_startup_notes([dict(execution,reason='application_mismatch')]))


@pytest.mark.parametrize('change', [dict(repeated=True),dict(package='org.other.reader'),
    dict(window='another'),dict(surface=False),dict(worker='com.example.app')])
def test_no_system_reference_from_unverified_work(tmp_path, change):
    captures = []
    for side in ('target','baseline'):
        source = capture(tmp_path,side,'aosp',**(change if side=='baseline' else {}))
        result = native_unit.execute(dict(schema='native-summary-frame-scan-request/1', source=source,
            configuration={}, thread_id=0, start_ns=1_000_000_000, end_ns=1_064_000_000,
            operation_behavior_only=True))
        captures.append(dict(result, side=side, source_id=side))
    assert 'system_startup' in captures[0]
    comparison = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                         operation_behavior=captures, operation_application=''))
    assert 'system_startup_references' not in comparison
