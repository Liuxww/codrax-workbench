import json
from pathlib import Path

from perfsage.reporting import ReportRenderer


def test_published_report_keeps_playback_without_review_or_background_audit():
    root = Path(__file__).resolve().parents[1]
    renderer = ReportRenderer(project_root=root)
    names = [path.name for path in renderer.asset_paths()]
    assert 'user_operation_replay.js' in names
    assert {'replay_quality.js', 'replay_review.js'}.isdisjoint(names)
    data = json.loads((root / 'sample_report_data.json').read_text(encoding='utf8'))
    assert 'PerfSageReplayReview' not in renderer.render(data)
    data['frame']['user_operation_replays'] = [dict(
        source_id='A', test_scene_name='QA', atom_scene_operation='查看', start_ns=0, end_ns=2000000,
        platform='android', thread_id=1, side='target', operation_index=1, execution_id=3,
        events=[], gestures=[], frames='0,1000;')]
    html = renderer.render(data)
    assert 'globalThis.PerfSageReplay=' in html and '用户操作回放' in html
    assert 'PerfSageReplayQuality' not in html and 'PerfSageReplayReview' not in html
    assert '回放验收' not in html and '导出复核结果' not in html
