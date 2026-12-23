import json
from pathlib import Path

from perfsage.reporting import ReportRenderer


def test_quality_audit_is_part_of_the_published_assets_and_only_runs_with_replay_rows():
    root = Path(__file__).resolve().parents[1]
    renderer = ReportRenderer(project_root=root)
    names = [path.name for path in renderer.asset_paths()]
    assert names.index('user_operation_replay.js') < names.index('replay_quality.js') < names.index('replay_review.js')
    data = json.loads((root / 'sample_report_data.json').read_text(encoding='utf8'))
    assert 'PerfSageReplayReview.attach(' not in renderer.render(data)
    data['frame']['user_operation_replays'] = [dict(
        source_id='A', test_scene_name='QA', atom_scene_operation='查看', start_ns=0, end_ns=2000000,
        platform='android', thread_id=1, side='target', operation_index=1, execution_id=3,
        events=[], gestures=[], frames='0,1000;')]
    html = renderer.render(data)
    assert html.count('PerfSageReplayReview.attach(') == 1
    assert html.index('globalThis.PerfSageReplay=') < html.index('globalThis.PerfSageReplayQuality=')
    assert html.index('globalThis.PerfSageReplayQuality=') < html.index('PerfSageReplayReview.attach(')
