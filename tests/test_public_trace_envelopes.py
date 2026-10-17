"""Pinned HiTrace producer grammar through actual native mechanism queries."""
import pytest

from perfsage.analysis.public_mechanisms import measure, needs_states
from test_public_mechanisms import finding, function, MS


@pytest.mark.parametrize('level', ['D', 'I', 'C', 'M'])
@pytest.mark.parametrize('chain', ['', '[123abc,ffffffffffffffff,0]#'])
def test_producer_envelope_preserves_ffrt_identity_and_raw_name(level, chain):
    name = 'H:'+chain+'FFRTex_task|18446744073709551615|'+level+'0538|args=x'
    assert needs_states(name)
    result = measure(finding([function(name)]))
    assert [row['root_cause_id'] for row in result] == ['oh_ffrt_executor_cpu']
    assert result[0]['impact_duration_ms'] == 20
    assert result[0]['trace_markers'][0]['name'] == name


def test_layout_context_and_cpu_measurement_share_same_name_view():
    prefix = 'H:[a,0,ff]#'
    rows = [function(prefix+'UITaskScheduler::FlushTask|D38'),
            function(prefix+'FlushLayoutTask|M0538', a=2*MS, b=18*MS)]
    result = measure(finding(rows))
    assert result[0]['root_cause_id'] == 'oh_ui_layout_execution'
    assert result[0]['impact_duration_ms'] == 16
    assert measure(finding(rows[1:])) == []


@pytest.mark.parametrize('bad', ['[,0,0]#', '[1,0]#', '[1,0,0,0]#',
    '[10000000000000000,0,0]#', '[0x1,0,0]#', '[1,0,0]', '[G,0,0]#',
    '[1,0,0#', '[1,0,0]junk#'])
def test_malformed_chain_does_not_fall_through_to_unqualified_rule(bad):
    name = 'H:'+bad+'FFRTex_task|1|M0538'
    assert not needs_states(name)
    assert measure(finding([function(name)])) == []


@pytest.mark.parametrize('tag', ['W0538', 'M', 'M5', 'M053', 'M05380', 'M99', 'M05x8'])
def test_unreviewed_suffix_is_not_stripped_to_invent_a_task_id(tag):
    name = 'H:[1,0,0]#FFRTex_task|1|'+tag
    assert not needs_states(name)
    assert measure(finding([function(name)])) == []


@pytest.mark.parametrize('name', ['H:[1,2,0]#FFRTtag|D38|1|M0538',
                                 'H:FFRTex_task|1|M0538|C38'])
def test_ambiguous_custom_fields_do_not_change_task_identity(name):
    assert not needs_states(name)
    assert measure(finding([function(name)])) == []


@pytest.mark.parametrize('change', [dict(async_marker=True), dict(complete=False),
    dict(thread_id=20), dict(state_intervals_ns={})])
def test_envelope_is_not_a_substitute_for_execution_evidence(change):
    row = function('H:[1,2,0]#FFRTex_task|1|C38')
    row.update(change)
    assert measure(finding([row])) == []


def test_sys_native_production_evidence_keeps_original_marker(tmp_path):
    from test_native_session_evidence import run
    from test_sys_native_facts import capture, sw
    name = 'H:[1,2,0]#FFRTex_task|1|C38'
    rows = [(0,'sched_switch',1,sw(0,1)), (1,'print',1,dict(buf='B|1|'+name)),
            (99,'print',1,dict(buf='E|1|C38')), (100,'sched_switch',1,sw(1,0))]
    path = capture(tmp_path/'envelope.sys', [(t*MS,k,tid,f) for t,k,tid,f in rows])
    result = run(path)
    stage = result['evidence']['public_mechanisms'][0]
    assert stage['mechanism'] == 'oh_ffrt_executor_cpu'
    assert stage['impact_ns'] == 98*MS and stage['markers'][0]['name'] == name


def test_task_join_uses_same_view_without_turning_chain_ids_into_dependencies():
    from perfsage.analysis.public_lifecycle import Source
    from test_public_lifecycle import ffrt_source
    raw = ffrt_source()
    for rows in raw['functions'].values():
        for row in rows:
            row['name'] = 'H:[1,2,0]#'+row['name']+'|C38|custom=retained'
    tasks = Source(raw).query(20, 0, 20*MS)['task_lifecycles']
    assert len(tasks) == 2
    assert tasks[0]['identity'] == tasks[1]['identity']
    assert all(task['readiness'] == 'unobserved' and task['completion'] == 'unobserved' for task in tasks)
    raw['thread_process_ids']['20'] = 20
    assert Source(raw).query(20, 0, 20*MS)['task_lifecycles'] == []


def test_complete_production_unit_keeps_primary_and_appends_enveloped_task(tmp_path):
    import hashlib
    from pathlib import Path
    from perfsage import native_unit
    from test_native_unit_error_context import request
    data = request(tmp_path)
    path = Path(data['input_assets'][0]['path'])
    name = 'H:[1,2,0]#FFRT任务|1|C38'
    text = path.read_text(encoding='utf8').replace(
        'com.demo.app-10 ( 10) [000] .... 1.101000000: print: E',
        'com.demo.app-10 ( 10) [000] .... 1.010000000: print: B|10|'+name+'\n'
        'com.demo.app-10 ( 10) [000] .... 1.030000000: print: E|10|C38\n'
        'com.demo.app-10 ( 10) [000] .... 1.101000000: print: E')
    path.write_text(text, encoding='utf8')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    data['input_assets'][0]['sha256'] = digest
    data['manifest']['sources'][0]['sha256'] = digest
    findings = native_unit.execute(data)['analysis']['findings']
    assert findings
    frame = findings[0]
    assert not frame['hypotheses'][0].get('supplementary', False)
    assert not any(row['mechanism']=='oh_ffrt_executor_cpu' for row in frame['hypotheses'])
    stage=next(row for row in frame['evidence']['public_mechanisms'] if row['mechanism']=='oh_ffrt_executor_cpu')
    assert stage['evidence_kind']=='stage_measurement' and stage['impact_ns']==20*MS
    assert stage['markers'][0]['name']==name


def test_native_transport_mask_is_atomic_and_does_not_validate_task_identity():
    import ctypes
    from perfsage.interval_ops import native_library
    call = native_library().perfsage_public_lifecycle_function_mask
    call.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint8)]
    selected = (ctypes.c_uint8*3)(7, 7, 7)
    bad = (ctypes.c_char_p*3)(b'FFRTwork|1', None, b'unrelated')
    assert call(bad, 3, selected) == 2 and list(selected) == [7, 7, 7]
    assert call(None, 0, None) == 0
    names = (ctypes.c_char_p*3)(b'FFRTbad|-1', b'H:[1,2,0]#P 1|C38', b'unrelated')
    assert call(names, 3, selected) == 0 and list(selected) == [1, 1, 0]
    assert measure(finding([function('FFRTbad|-1')])) == []
