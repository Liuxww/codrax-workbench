"""Scheduler gaps remain card facts while known work uses the production ABI."""
import hashlib
import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture, sw


def analyze(directory, format, *, nested=False, unclosed=False):
    directory.mkdir()
    rows = [(0, 'sched_switch', 20, sw(0, 20)),
            (.5, 'print', 10, dict(buf='B|10|Choreographer#onVsync 42')),
            (.7, 'print', 10, dict(buf='E')),
            (1, 'print', 10, dict(buf='B|10|Choreographer#doFrame 42')),
            (2, 'print', 10, dict(buf='B|10|measure')),
            (20, 'sched_switch', 20, sw(20, 10, 'S')),
            (101, 'print', 10, dict(buf='E')),
            (121, 'print', 10, dict(buf='E')),
            (122, 'sched_switch', 10, sw(10, 0, 'S')),
            (200, 'sched_switch', 11, sw(0, 11))]
    if nested:
        rows += [(40, 'print', 10, dict(buf='B|10|childWork')),
                 (50, 'print', 10, dict(buf='E'))]
    if unclosed:
        # A separate unterminated call must not become eligible just because
        # the scheduler-gap policy changed. The actual frame remains closed.
        rows += [(130, 'print', 10, dict(buf='B|10|unfinishedWork'))]
    rows = [(round(t * 1_000_000), kind, tid, fields)
            for t, kind, tid, fields in sorted(rows)]
    path = directory / ('trace.sys' if format == 'openharmony_sys' else 'trace.ftrace')
    if format == 'openharmony_sys':
        capture(path, rows, names={10: 'com.demo.app', 20: 'worker', 11: 'other'},
                processes={10: 10, 20: 20, 11: 11})
    else:
        text = []
        for stamp, kind, tid, fields in rows:
            body = fields['buf'] if kind == 'print' else ' '.join('%s=%s' % x for x in fields.items())
            text.append('com.demo.app-%d (%d) [000] .... %.9f: %s: %s\n' %
                        (tid, tid, 1 + stamp / 1e9, kind, body))
        path.write_text(''.join(text), encoding='utf8')
    source = _source('observed', path, format=format,
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='observed', config=config, sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'observed', 'observed', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(directory / 'facts'))]
    result = native_unit.execute(request)['analysis']
    assert result['status'] == 'succeeded'
    return next(f for f in result['findings'] if f['metric_kind'] == 'jank' and f['thread_id'] == 10)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('nested', [False, True])
def test_known_measure_work_survives_unknown_scheduler(tmp_path, monkeypatch, format, nested):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    frame = analyze(tmp_path / 'case', format, nested=nested)
    assert frame['unknown_ns'] > 0
    assert frame['query_coverage']['complete'] is False
    work = next(f for f in frame['functions'] if f['name'] == 'measure')
    assert work['eligible_calls'] == 1
    assert work['exclusive_running_ns'] > 50_000_000
    assert work['exclusive_running_ns'] <= work['inclusive_running_ns']
    if nested:
        child = next(f for f in frame['functions'] if f['name'] == 'childWork')
        assert work['inclusive_running_ns'] - work['exclusive_running_ns'] == child['inclusive_running_ns']
    causes = frame.get('frame_work_measurements') or frame['hypotheses']
    assert any(c['mechanism'] == 'function_load' and c['status'] == 'supported'
               and c.get('function') == 'measure' for c in causes)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
def test_unclosed_marker_stays_a_separate_evidence_problem(tmp_path, monkeypatch, format):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    frame = analyze(tmp_path / 'case', format, unclosed=True)
    assert not any(c.get('function') == 'unfinishedWork' and c['status'] == 'supported'
                   for c in frame['hypotheses'])
