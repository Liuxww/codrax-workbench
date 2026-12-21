"""Capture metadata and integrity through the production C++ unit ABI."""
import hashlib
import struct
import sqlite3
import ctypes
import json
import os

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_cpu_frequency_domains import _trace
from test_native_parallel_1_sources_scopes import _config, _source, _make_official_export, _execute
from test_sys_native_facts import capture
from test_native_startup_deep_details import branch


@pytest.fixture(autouse=True)
def isolated_marker_statistics(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


def execute(tmp_path, path, kind='trace', format='text_ftrace'):
    source = _source('capture', path, format=format,
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['thresholds']['supply_threshold_ms'] = 100
    config['thresholds']['frame_duration_ms'] = 100
    config['jank_detection']['frame_duration_ms'] = 100
    rows = [dict(source_id='capture', kind='startup', thread_id=100,
                 start_ns=1_000_000_000, end_ns=1_150_000_000,
                 first_frame_us=1_150_000, application_name='com.example.app')] if kind == 'startup' else []
    request = _request(dict(run_id='integrity', config=config, sources=[source], metrics=[],
                            local_scopes=[], comparison_context={}),
                       'integrity', 'integrity', native_unit.implementation_identity(), kind=kind, rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    analysis = native_unit.execute(request)['analysis']
    return analysis['startup_calculations']['findings'] if kind == 'startup' else analysis['findings']


def exported_outcome(tmp_path, path, source_id, assets=None):
    # The shared export fixture is an inventory fixture, not a slow-startup
    # fixture. Give this behavioral test a fully measured, qualifying workload.
    with sqlite3.connect(path) as db:
        db.execute('UPDATE trace_range SET end_ts=1700000000')
        db.execute('UPDATE callstack SET dur=700000000 WHERE id=11')
        db.execute('UPDATE callstack SET dur=600000000 WHERE id=12')
        db.execute('DELETE FROM thread_state')
        db.execute("INSERT INTO thread_state VALUES(1,1000000000,700000000,1000,0,'Running',NULL)")
    source = _source(source_id, path, format='trace_streamer_db',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if assets is not None:
        for asset in assets:
            asset['sha256'] = source['sha256']
            if 'source_supplement' in asset:
                asset['source_supplement']['sha256'] = source['sha256']
    scope = dict(source_id=source_id, kind='startup', thread_id=1000,
                 start_ns=1_000_000_000, end_ns=1_700_000_000,
                 first_frame_us=1_700_000, application_name='com.example.app')
    outcome = _execute(tmp_path, [source], kind='startup', rows=[scope], input_assets=assets)
    assert outcome['analysis']['startup_calculations']['findings'], json.dumps(dict(
        sources=[dict(status=s.get('status'), error=s.get('error')) for s in outcome['analysis']['sources']],
        scope_plan=outcome.get('diagnostics', {}).get('scope_plan'),
        startup_errors=outcome['analysis']['startup_calculations'].get('errors')), ensure_ascii=False)
    return outcome


POLICY = ('# /sys/devices/system/cpu/cpufreq/policy0/related_cpus: 0-1\n'
          '# /sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq: 4000000\n'
          '# /sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq: 1000000\n')


def test_dependency_priority_witness_does_not_overwrite_supported_worker_cause(tmp_path):
    outcome, _ = branch(tmp_path, 'sleep_priority')
    finding = outcome['analysis']['startup_calculations']['findings'][0]
    nested = finding['primary_conclusion']['sleep_detail']['root_cause']
    assert nested['mechanism'] == 'priority_inversion'
    assert nested['priority_relation']['kernel_branch'] == 1
    nested = nested['local_root_cause']
    assert nested['mechanism'] == 'priority_insufficiency'
    assert nested['status'] == 'supported'
    assert nested['priority_detail']['competitors']
    assert nested['dependency_priority_relation']['kernel_branch'] == 1
    worker = finding['sleep_investigation']['top_blocker']['result']['primary_conclusion']
    assert worker['mechanism'] == 'priority_insufficiency'


@pytest.mark.parametrize('kind', ['trace', 'startup'])
def test_captured_policy_is_used_instead_of_frequency_correlation(tmp_path, kind):
    path = tmp_path / 'captured.ftrace'
    _trace(path)
    path.write_text(POLICY + path.read_text('utf8'), encoding='utf8')
    finding = execute(tmp_path, path, kind)[0]
    counterfactual = finding['primary_conclusion']['supply_counterfactual']
    domain = next(d for d in counterfactual['frequency_domains'] if d['representative_cpu'] == 0)
    assert domain['cpus'] == [0, 1]
    assert domain['confidence'] == 'confirmed'
    assert domain['reference_kind'] == 'hardware_max'
    assert domain['reference_frequency'] == 4_000_000
    assert counterfactual['frequency_total_saved_ns'] == 75_000_000
    assert counterfactual['counterfactual_estimate_ns'] == 150_000_000 - counterfactual['compute_saved_ns']
    assert finding['primary_conclusion']['status'] == 'supported'


@pytest.mark.parametrize('kind', ['trace', 'startup'])
@pytest.mark.parametrize('notice', ['# CPU: 1 [LOST 4 EVENTS]\n',
                                  '# entries-in-buffer/entries-written: 20/25   #P:2\n'])
def test_capture_loss_blocks_causes_even_with_complete_scheduler_intervals(tmp_path, kind, notice):
    path = tmp_path / 'loss.ftrace'
    _trace(path)
    path.write_text(notice + path.read_text('utf8'), encoding='utf8')
    finding = execute(tmp_path, path, kind)[0]
    assert sum(finding['states_ns'].values()) == 150_000_000
    assert finding['query_coverage']['complete'] is False
    assert finding['query_coverage']['trace_integrity']['status'] == 'loss_observed'
    assert finding['primary_conclusion']['status'] == 'insufficient'
    for key in ('hypotheses', 'native_frame_explanations', 'supplementary_explanations'):
        supported = [(row.get('mechanism'), row.get('root_cause_id'), row.get('reason'))
                     for row in finding.get(key, []) if row.get('status') == 'supported']
        assert not supported, (key, supported)


@pytest.mark.parametrize('notice', ['', '# LOST 4 EVENTS\n',
                                    '# entries-in-buffer/entries-written: 20/25   #P:2\n',
                                    'broken event line\n'])
def test_sys_text_export_metadata_preserves_real_integrity_signals(tmp_path, notice):
    path = tmp_path / 'export.ftrace'
    _trace(path)
    path.write_text('# tracer: nop\n'
                    '# codrax native SYS text export; strict event-time windows [start_ns,end_ns)\n'
                    '# window_ns 0 9007199254740991\n' + notice + path.read_text('utf8') +
                    '# selected_unknown_event_ids 573812\n', encoding='utf8')
    finding = execute(tmp_path, path)[0]
    integrity = finding['query_coverage']['trace_integrity']
    assert integrity['status'] == ('loss_observed' if notice else 'not_reported')
    assert [issue['line'] for issue in integrity.get('issues', [])] == ([4] if notice else [])
    assert finding['primary_conclusion']['status'] == ('insufficient' if notice else 'supported')


def test_no_loss_report_does_not_claim_capture_is_lossless(tmp_path):
    path = tmp_path / 'unreported.ftrace'
    _trace(path)
    finding = execute(tmp_path, path)[0]
    assert finding['query_coverage']['complete'] is True
    assert finding['query_coverage']['trace_integrity']['status'] == 'not_reported'
    assert finding['primary_conclusion']['status'] == 'supported'


def test_skipped_frequency_payload_cannot_leave_a_supported_cause(tmp_path):
    path = tmp_path / 'malformed-frequency.ftrace'
    _trace(path)
    lines = path.read_text('utf8').splitlines(True)
    lines.append('com.example.app-100 (100) [001] .... 1.020000000: cpu_frequency: state=broken cpu_id=1\n')
    lines.sort(key=lambda line: float(line.split(' .... ')[1].split(':')[0]))
    path.write_text(''.join(lines), encoding='utf8')
    finding = execute(tmp_path, path)[0]
    assert sum(finding['states_ns'].values()) == 150_000_000
    assert finding['query_coverage']['complete'] is False
    assert finding['primary_conclusion']['status'] == 'insufficient'


@pytest.mark.parametrize('loss', [0, 3])
def test_exported_capture_loss_and_policy_metadata_reach_native_facts(tmp_path, loss):
    path = tmp_path / 'export.db'
    _make_official_export(path)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM thread_state')
        db.execute("INSERT INTO thread_state VALUES(1,1000000000,100000000,1000,0,'Running',NULL)")
        db.execute("UPDATE stat SET count=? WHERE stat_type='data_lost'", (loss,))
        db.execute('CREATE TABLE metadata(name TEXT,str_value TEXT)')
        db.executemany('INSERT INTO metadata VALUES(?,?)', [
            ('/sys/devices/system/cpu/cpufreq/policy0/related_cpus', '0 1'),
            ('/sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq', '4000000')])
    outcome = exported_outcome(tmp_path, path, 'exported')
    finding = outcome['analysis']['startup_calculations']['findings'][0]
    assert finding['query_coverage']['complete'] is (loss == 0)
    if loss:
        assert finding['primary_conclusion']['status'] == 'insufficient'
    # The actual parser's persisted facts carry policy authority, independently
    # of whether this particular frame qualifies for a frequency root cause.
    asset = outcome['continuation']['assets'][0]
    library = native_unit.available_library()
    library.perfsage_facts_open.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    library.perfsage_facts_project.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                              ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_size_t)]
    library.perfsage_facts_free.argtypes = [ctypes.c_void_p]
    owner = ctypes.c_void_p()
    assert library.perfsage_facts_open(os.fsencode(asset['path']), ctypes.byref(owner)) == 0
    try:
        output, size = ctypes.c_char_p(), ctypes.c_size_t()
        assert library.perfsage_facts_project(owner, None, 0, ctypes.byref(output), ctypes.byref(size)) == 0
        metadata = json.loads(ctypes.string_at(output, size.value))
    finally:
        library.perfsage_facts_free(owner)
    assert metadata['cpu_frequency_domains'][0]['reference_frequency'] == 4_000_000


@pytest.mark.parametrize('delta', [0, 4])
def test_cumulative_capture_loss_counts_use_end_minus_begin(tmp_path, delta):
    path = tmp_path / 'stats.db'
    _make_official_export(path)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM thread_state')
        db.execute("INSERT INTO thread_state VALUES(1,1000000000,100000000,1000,0,'Running',NULL)")
        db.execute('CREATE TABLE stats(name,idx,severity,value)')
        db.executemany('INSERT INTO stats VALUES(?,?,?,?)', [
            ('ftrace_cpu_overrun_begin', 0, 'data_loss', 7),
            ('ftrace_cpu_overrun_end', 0, 'data_loss', 7 + delta)])
    outcome = exported_outcome(tmp_path, path, 'stats')
    finding = outcome['analysis']['startup_calculations']['findings'][0]
    assert finding['query_coverage']['complete'] is (delta == 0)


def test_raw_supplement_cannot_clear_export_capture_loss(tmp_path):
    path, raw = tmp_path / 'export.db', tmp_path / 'original.sys'
    _make_official_export(path)
    capture(raw, [(0, 'cpu_idle', 1000, dict(cpu_id=1, state=0)),
                  (700_000_000, 'cpu_idle', 1000, dict(cpu_id=1, state=-1))],
            names={1000: 'com.example.app'}, processes={1000: 1000})
    with sqlite3.connect(path) as db:
        db.execute("UPDATE stat SET count=3 WHERE stat_type='data_lost'")
    source = _source('supplement', path, format='trace_streamer_db')
    asset = dict(source, cache_directory=str(tmp_path / 'facts'), source_supplement=dict(
        source_id=source['source_id'], sha256=source['sha256'], path=str(raw), format='openharmony_sys'))
    outcome = exported_outcome(tmp_path, path, 'supplement', [asset])
    finding = outcome['analysis']['startup_calculations']['findings'][0]
    assert finding['query_coverage']['trace_integrity']['status'] == 'loss_observed'
    assert finding['primary_conclusion']['status'] == 'insufficient'


@pytest.mark.parametrize('partial_page', [False, True])
def test_binary_header_policy_is_consumed_by_the_same_native_rule(tmp_path, partial_page):
    path = tmp_path / 'header.sys'
    events = [
        (0, 'cpu_frequency', 100, dict(cpu_id=0, state=1_000_000)),
        (1, 'cpu_frequency_limits', 100, dict(cpu_id=0, min=300000, max=1_000_000)),
        (2, 'sched_switch', 100, dict(prev_pid=0, prev_prio=120, prev_state='R', next_pid=100, next_prio=120)),
        (100_000, 'print', 100, dict(buf='B|100|Choreographer#doFrame 40')),
        (200_000, 'print', 100, dict(buf='E')),
        (1_000_000, 'print', 100, dict(buf='B|100|Choreographer#doFrame 41')),
        (149_999_999, 'print', 100, dict(buf='B|100|KnownWork')),
        (150_000_000, 'print', 100, dict(buf='E')),
        (151_000_000, 'print', 100, dict(buf='E')),
        (152_000_000, 'sched_switch', 100, dict(prev_pid=100, prev_prio=120, prev_state='S', next_pid=0, next_prio=120)),
    ]
    capture(path, events, names={100: 'com.example.app'}, processes={100: 100})
    data = path.read_bytes(); payload = POLICY.encode()
    data = bytearray(data[:12] + struct.pack('<II', 33, len(payload)) + payload + data[12:])
    if partial_page:
        struct.pack_into('<I', data, len(data) - 4096 - 4, 4097)
        data += b'\0'
    path.write_bytes(data)
    findings = execute(tmp_path, path, format='openharmony_sys')
    finding = next(f for f in findings if f.get('primary_conclusion'))
    domains = finding['primary_conclusion']['supply_counterfactual']['frequency_domains']
    domain = next(d for d in domains if 0 in d['cpus'])
    assert domain['reference_frequency'] == 4_000_000
    assert domain['confidence'] == 'confirmed'
    assert finding['query_coverage']['complete'] is (not partial_page)
    if partial_page:
        assert finding['primary_conclusion']['status'] == 'insufficient'
