"""Exercise filemap identity selection through the production native ABI."""
from copy import deepcopy
import json

import pytest

from perfsage import native_unit
from perfsage.vnext.io_converter import _directory_map_records
from perfsage.vnext.report_io_projection import project_io_files
from perfsage.vnext.window_tasks import _terminal_status
from test_native_unit_sources_production import execute


TRACE = '''app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
app-10 ( 10) [000] .... 1.001000000: tracing_mark_write: B|10|Choreographer#doFrame 42
app-10 ( 10) [000] .... 1.020000000: mm_filemap_add_to_page_cache: dev 511:0 ino 0x2a page=000 pfn=1 ofs=0
other-11 ( 11) [000] .... 1.020000000: mm_filemap_add_to_page_cache: dev 511:0 ino 0x2c page=000 pfn=3 ofs=0
app-10 ( 10) [000] .... 1.040000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=D ==> next_pid=20 next_prio=120
worker-20 ( 20) [000] .... 1.040100000: sched_blocked_reason: pid=10 io_wait=1 caller=io_schedule
worker-20 ( 20) [000] .... 1.100000000: sched_wakeup: pid=10 prio=120 success=1 target_cpu=000
worker-20 ( 20) [000] .... 1.100000000: sched_switch: prev_pid=20 prev_prio=120 prev_state=S ==> next_pid=10 next_prio=120
app-10 ( 10) [000] .... 1.121000000: tracing_mark_write: E
app-10 ( 10) [000] .... 1.121000000: mm_filemap_add_to_page_cache: dev 511:0 ino 0x2b page=000 pfn=2 ofs=0
app-10 ( 10) [000] .... 1.122000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
'''


def tools(action, outcome, **fields):
    return native_unit.tools(dict(schema='native-analysis-tools-request/1',
                                  action=action, outcome=outcome, **fields))


def configured(config):
    config['io_conversion'] = dict(enabled=True)


def run_trace(tmp_path, text):
    text = text.replace('Choreographer#doFrame 42', 'IOFrame')
    text = '\n'.join(sorted(text.splitlines(), key=lambda row: row.split(' .... ')[1].split(': ')[0])) + '\n'
    metric = dict(source_id='s', metric_id='io-scope', record_id='io-record', side='target',
                  metric_kind='jank', metric_definition_id='external', definition_revision='1',
                  count=1, scope={}, locations=[dict(trace_id='actual.ftrace', unit='ns',
                  start=1001000000, end=1121000000, thread_id=10)])
    return execute(tmp_path, text, metrics=[metric], configure=configured)


@pytest.mark.parametrize('event_time', ['1.020000000', '1.060000000'])
def test_filemap_before_or_during_wait_reaches_conversion_and_report(tmp_path, event_time):
    outcome = run_trace(tmp_path, TRACE.replace('1.020000000', event_time))
    finding = outcome['analysis']['findings'][0]
    assert finding['states_ns']['io'] == 60_000_000
    # Both evidence projection and conversion must see the same in-scope inode.
    assert 'dev 511:0 ino 0x2a' in json.dumps(finding, ensure_ascii=False)
    requests = finding['kernel_wait_context']['io_requests']
    assert len(requests) == 1  # half-open end excludes inode 0x2b
    assert requests[0]['dev'] == '511:0'
    assert requests[0]['ino_text'] == '0x2a'

    planned = tools('plan', outcome, state={})
    plan = planned['plan']
    assert len(plan['io']['records']) == 1
    assert tools('plan', outcome, state=planned['state']) == planned
    map_path = tmp_path / 'inode.json'
    map_path.write_text(json.dumps({'511:0': {'42': '/data/catalog.db'}}), encoding='utf8')
    request = deepcopy(plan['io'])
    request['records'][0].update(data_directory=str(tmp_path), io_map_file=str(map_path),
                                  io_map_prepared=True)
    converted, audit = _directory_map_records(tmp_path, request,
                                              dict(semantic_version='prepared-directory-map/1'))
    assert audit['maps_reused'] == 1
    updated = tools('apply', outcome, plan=plan, replies=dict(
        plan_identity=plan['plan_identity'], codrax=[], io=list(converted.values())))
    resolved = updated['analysis']['findings'][0]
    assert updated['analysis']['io_conversion']['mapped'] == 1
    assert resolved['primary_conclusion'] == finding['primary_conclusion']
    assert resolved['states_ns'] == finding['states_ns']
    assert '/data/catalog.db' in json.dumps(project_io_files(resolved, resolved))
    for status in ('unresolved', 'ambiguous', 'failed'):
        replies = [dict(conversion_id=request['records'][0]['conversion_id'],
                        status=status, reason='controlled_missing_map')]
        incomplete = tools('apply', outcome, plan=plan, replies=dict(
            plan_identity=plan['plan_identity'], codrax=[], io=replies))['analysis']
        assert incomplete['io_conversion'][status] == 1
        assert incomplete['io_conversion']['status'] == 'partial'
        assert incomplete['status'] == outcome['analysis']['status'] == 'succeeded'
        assert _terminal_status(incomplete, 'trace') == 'completed'
        assert _terminal_status(incomplete, 'fence-gap') == 'completed'
        assert incomplete['findings'][0]['primary_conclusion'] == finding['primary_conclusion']
        for prior_status in ('partial', 'failed'):
            prior = deepcopy(outcome)
            if prior_status == 'partial':
                prior['analysis']['sources'].append(dict(source_id='missing', status='failed'))
            else:
                for source in prior['analysis']['sources']:
                    source['status'] = 'failed'
            retained = tools('apply', prior, plan=plan, replies=dict(
                plan_identity=plan['plan_identity'], codrax=[], io=replies))['analysis']
            assert retained['status'] == prior_status


def test_repeated_identity_generates_one_conversion_with_all_occurrences(tmp_path):
    text = TRACE + ('app-10 ( 10) [000] .... 1.021000000: mm_filemap_add_to_page_cache: '
                    'dev 511:0 ino 0x2a page=000 pfn=4 ofs=0\n')
    outcome = run_trace(tmp_path, text)
    assert len(outcome['analysis']['findings'][0]['kernel_wait_context']['io_requests']) == 2
    records = tools('plan', outcome, state={})['plan']['io']['records']
    assert len(records) == 1
    assert len(records[0]['occurrences']) == 2


def test_scope_without_io_wait_keeps_identity_conversion_inapplicable(tmp_path):
    from test_native_unit_sources_production import TRACE as RUNNING_TRACE
    # Use the same measured scope as the IO-positive cases, independent of frame admission.
    finding = run_trace(tmp_path, RUNNING_TRACE)['analysis']['findings'][0]
    assert finding['states_ns']['running'] == 120_000_000
    assert finding['states_ns']['io'] == 0
    assert finding['kernel_wait_context']['io_requests'] == []


def test_prepared_map_requires_both_device_major_and_minor(tmp_path):
    path = tmp_path / 'inode.json'
    path.write_text(json.dumps({'511:0': {'42': '/data/catalog.db'}}), encoding='utf8')
    request = dict(records=[dict(conversion_id=dev, raw_identity=dict(dev=dev, ino='0x2a'),
        data_directory=str(tmp_path), io_map_file=str(path), io_map_prepared=True)
        for dev in ('511:0', '510:0', '511:1')])
    converted, _ = _directory_map_records(tmp_path, request,
                                         dict(semantic_version='prepared-directory-map/1'))
    assert converted['511:0']['status'] == 'mapped'
    assert converted['510:0']['status'] == converted['511:1']['status'] == 'unresolved'


def test_binary_filemap_device_is_decimal_major_minor(tmp_path):
    import struct
    from perfsage.sys_filemap import extract
    from test_sys_filemap import capture

    path = capture(tmp_path / 'device.sys')
    payload = path.read_bytes()
    old_device = struct.pack('<Q', (260 << 20) | 132)
    assert payload.count(old_device) == 2
    path.write_bytes(payload.replace(old_device, struct.pack('<Q', 511 << 20)))
    rows, _ = extract(path)
    assert len(rows) == 2
    assert all(row[4] == '511:0' for row in rows)
