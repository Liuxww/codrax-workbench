"""Real Trace admission through native analysis and single/paired publication."""
from hashlib import sha256

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_scheduler_only_frame_classification import external_context
from test_sys_native_facts import capture, sw
from test_unknown_cpu_production_flow import LOAD_TITLE, TITLE, publish_html


def context(tmp_path, format, paired, shape):
    ctx = external_context(tmp_path, format, paired, True, mixed=False)
    duration = 100_000_000 if shape == 'multi_state' else 144_000_000
    for source in ctx.manifest['sources']:
        path = tmp_path / (source['side'] + ('.sys' if format == 'openharmony_sys' else '.ftrace'))
        events = [(0, 'sched_switch', 100, sw(0, 100))]
        if shape == 'multi_state':
            gaps = [(20_000_000, 45_000_000, 'S', False)]
        else:
            gaps = [(60_000_000, 7_500_000, 'S', False),
                    (80_000_000, 500_000, 'R', False),
                    (90_000_000, 500_000, 'D', False),
                    (100_000_000, 500_000, 'D', True)]
            if shape == 'open_marker':
                events.append((25_000_000, 'print', 100, dict(buf='B|100|unfinishedOuter')))
            for i in range(10):
                start = 30_000_000 + i * 2_000_000
                events.extend([(start, 'print', 100, dict(buf='B|100|smallWork%d' % i)),
                               (start + 1_000_000, 'print', 100, dict(buf='E'))])
        for start, length, state, io in gaps:
            events.append((start, 'sched_switch', 100, sw(100, 200, state)))
            if io:
                events.append((start + 100_000, 'sched_blocked_reason', 100,
                               dict(pid=100, iowait=1, caller='io_schedule')))
            # A timer/idle wakeup supplies a state boundary, not a fabricated blocker.
            events.append((start + length, 'sched_wakeup', 0,
                           dict(pid=100, prio=120, success=1, target_cpu=0)))
            events.append((start + length, 'sched_switch', 200, sw(200, 100, 'S')))
        events.append((duration + 10_000_000, 'sched_switch', 100, sw(100, 0, 'S')))
        events.sort(key=lambda row: row[0])
        if format == 'openharmony_sys':
            capture(path, events, names={100: 'app', 200: 'worker'}, processes={100: 100, 200: 200})
        else:
            rows = []
            for stamp, kind, tid, fields in events:
                body = fields['buf'] if kind == 'print' else ' '.join('%s=%s' % item for item in fields.items())
                rows.append('app-%d (%d) [000] .... %.9f: %s: %s\n' %
                            (tid, tid, 1 + stamp / 1e9, kind, body))
            path.write_text(''.join(rows), encoding='utf8')
        source['sha256'] = sha256(path.read_bytes()).hexdigest()
    for metric in ctx.manifest['metrics']:
        metric['locations'][0]['end'] = 1_000_000_000 + duration
    return ctx


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('paired', [False, True])
@pytest.mark.parametrize('shape', ['reported', 'multi_state', 'open_marker'])
def test_relaxed_admission_full_flow(tmp_path, monkeypatch, format, paired, shape):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = context(tmp_path, format, paired, shape)
    request = _request(ctx.manifest, 'relaxed', 'relaxed', native_unit.implementation_identity())
    request['input_assets'] = [dict(s, cache_directory=str(tmp_path / 'facts' / s['source_id']))
                               for s in ctx.manifest['sources']]
    finding = next(f for f in native_unit.execute(request)['analysis']['findings'] if f['side'] == 'target')
    assert finding['unknown_ns'] == 0
    assert finding['states_ns']['running'] == (55_000_000 if shape == 'multi_state' else 135_000_000)
    assert not any(h.get('status') == 'supported' for h in finding['hypotheses']), finding['hypotheses']
    local = finding['frame_local_conclusion']
    assert local['eligible'] is True, local
    assert local['conclusion']['root_cause_id'] == 'unknown_cpu_execution'
    assert local['conclusion']['covered_running_ns'] == (0 if shape == 'multi_state' else 10_000_000)
    assert local['causal_claim'] is False and local['regression_impact_ns'] is None
    result, data = publish_html(ctx)
    try:
        card = data['frame']['items'][0]
        assert card['target']['frame_local_observation']['root_cause'] == TITLE
        roots = data['overview']['root_cause_distribution']
        assert next(r for r in roots if r['root_cause'] == LOAD_TITLE)['affected_frames'] == 1
        assert sum(r['affected_frames'] for r in roots) == 1
        if paired:
            assert next(r for r in roots if r['root_cause'] == LOAD_TITLE)['baseline_count'] == 1
    finally:
        result['findings'].close()
